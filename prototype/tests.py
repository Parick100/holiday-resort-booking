#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Stage 3 自动化测试（纯标准库，无第三方依赖）
运行：  python tests.py            # 全部
        python tests.py --verbose  # 打印每条用例
说明：
  - 起一个真实的 HTTP 服务（随机端口）对真实 SQLite 临时库做测试；
  - 覆盖：功能主链路 / 支付与金额守卫 / 权限矩阵 / 隐私 / 库存并发 / 超时释放。
"""
import os, sys, time, json, tempfile, threading, sqlite3, re
import http.client
from datetime import date, timedelta
from http.cookiejar import CookieJar


def D(n):
    """相对今天的日期，避免硬编码导致时间炸弹。"""
    return (date.today() + timedelta(days=n)).isoformat()
import urllib.request, urllib.parse, urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

TMPDB = os.path.join(tempfile.gettempdir(), 'resort_test_%d.db' % os.getpid())
if os.path.exists(TMPDB):
    os.remove(TMPDB)

import app as A
A.DB = TMPDB
A.init_db()

PORT = 0          # 交给操作系统分配空闲端口
SRV = None


def start_server():
    global SRV, PORT
    A.socketserver.ThreadingTCPServer.allow_reuse_address = True
    SRV = A.socketserver.ThreadingTCPServer(('127.0.0.1', 0), A.App)
    PORT = SRV.server_address[1]
    A.PORT = PORT
    t = threading.Thread(target=SRV.serve_forever, daemon=True)
    t.start()
    time.sleep(0.4)
    return PORT


# ---------------------------------------------------------------- http 客户端
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Client:
    def __init__(self):
        self.jar = CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar), NoRedirect)

    def request(self, path, data=None, headers=None):
        url = 'http://127.0.0.1:%d%s' % (PORT, path)
        body = urllib.parse.urlencode(data).encode() if data is not None else None
        req = urllib.request.Request(url, data=body, headers=headers or {})
        try:
            r = self.opener.open(req, timeout=10)
            return r.status, r.headers.get('Location'), r.read().decode('utf-8', 'ignore')
        except urllib.error.HTTPError as e:
            return e.code, e.headers.get('Location'), e.read().decode('utf-8', 'ignore')

    def get(self, p):
        return self.request(p)

    def post(self, p, data, headers=None):
        return self.request(p, data, headers)

    def login(self, email, pwd='demo'):
        return self.post('/login', {'email': email, 'password': pwd})


# ---------------------------------------------------------------- 断言框架
RESULTS = []


def case(group, name, cond, detail=''):
    RESULTS.append((group, name, bool(cond), detail))
    return bool(cond)


def expect_redirect(res, target=None):
    code, loc, _ = res
    return code == 302 and (target is None or target in (loc or ''))


def body(res):
    return res[2]


# ---------------------------------------------------------------- 用例
def test_auth():
    g = 'A 认证'
    c = Client()
    ok = c.post('/register', {'name': '张三', 'email': 'zhangsan@example.com', 'password': 'abc12345'})
    case(g, 'A1 注册成功并自动登录', expect_redirect(ok, '/'), str(ok[0]))
    c2 = Client()
    weak = c2.post('/register', {'name': '李四', 'email': 'lisi@example.com', 'password': 'abcdefgh'})
    case(g, 'A2 弱密码被拒', '字母和数字' in body(weak), '')
    c3 = Client()
    dup = c3.post('/register', {'name': '王五', 'email': 'zhangsan@example.com', 'password': 'abc12345'})
    case(g, 'A3 重复邮箱被拒', '已经注册过' in body(dup), '')
    c4 = Client()
    case(g, 'A4 正确密码登录', expect_redirect(c4.login('guest@demo'), '/'), '')
    c5 = Client()
    case(g, 'A5 错误密码被拒', expect_redirect(c5.login('guest@demo', 'wrong'), '/login'), '')

    lock = Client()
    for _ in range(5):
        lock.login('house@demo', 'bad')
    res = lock.login('house@demo', 'demo')
    case(g, 'A6 连错 5 次锁定', 'err=locked' in (res[1] or ''), res[1] or '')
    # 解锁，避免影响后续用例
    con = sqlite3.connect(TMPDB, timeout=10)
    con.execute("UPDATE users SET failed_attempts=0, locked_until=NULL WHERE email='house@demo'")
    con.commit(); con.close()


def test_booking_flow():
    g = 'B 预订主链路'
    g1 = Client(); g1.login('guest@demo')
    s = g1.get('/search?from=%s&to=%s&rooms=1' % (D(24), D(26)))
    case(g, 'B1 搜索返回可订房型', s[0] == 200 and '预订' in body(s), '')

    b = g1.post('/book', {'type': 1, 'from': D(24), 'to': D(26), 'rooms': 1})
    bid = (b[1] or '').rstrip('/').split('/')[-1] if b[1] else ''
    case(g, 'B2 下单跳转支付页', expect_redirect(b, '/pay/'), b[1] or '')

    pay = g1.post('/pay/%s' % bid, {'method': 'ALIPAY'})
    case(g, 'B3 支付成功', '支付成功' in body(pay), '')

    con = sqlite3.connect(TMPDB, timeout=10); con.row_factory = sqlite3.Row
    row = con.execute('SELECT status, paid_at FROM booking WHERE id=?', (bid,)).fetchone()
    case(g, 'B4 订单状态为 CONFIRMED 且有付款时间', row['status'] == 'CONFIRMED' and row['paid_at'], str(row['status']))
    ev = con.execute('SELECT from_status,to_status FROM booking_event WHERE booking_id=? ORDER BY id', (bid,)).fetchall()
    case(g, 'B5 状态事件链 PENDING→PAID→CONFIRMED', len(ev) >= 3 and ev[1]['to_status'] == 'PAID', str([dict(e) for e in ev]))
    con.close()

    rc = g1.get('/bookings/%s' % bid)
    case(g, 'B6 入住凭证页可访问', rc[0] == 200 and '入住凭证' in body(rc), '')

    my = g1.get('/my')
    case(g, 'B7 我的行程显示房型', '标准双床房' in body(my), '')


def test_payment_guards():
    g = 'C 支付守卫'
    c = Client(); c.login('guest@demo')
    b = c.post('/book', {'type': 2, 'from': D(10), 'to': D(12), 'rooms': 1})
    bid = (b[1] or '').rstrip('/').split('/')[-1]
    cash = c.post('/pay/%s' % bid, {'method': 'CASH'})
    con = sqlite3.connect(TMPDB, timeout=10)
    n_pay = con.execute('SELECT COUNT(*) FROM payment WHERE booking_id=?', (bid,)).fetchone()[0]
    st1 = con.execute('SELECT status FROM booking WHERE id=?', (bid,)).fetchone()[0]
    con.close()
    case(g, 'C1 非法支付方式被拒且不产生支付', 'err=method' in (cash[1] or '') and n_pay == 0 and st1 == 'PENDING',
         '支付 %d 条 / 状态 %s' % (n_pay, st1))

    con = sqlite3.connect(TMPDB, timeout=10)
    con.execute('UPDATE booking SET amount=amount-100 WHERE id=?', (bid,))
    con.commit(); con.close()
    tamper = c.post('/pay/%s' % bid, {'method': 'ALIPAY'})
    con = sqlite3.connect(TMPDB, timeout=10)
    n2 = con.execute('SELECT COUNT(*) FROM payment WHERE booking_id=?', (bid,)).fetchone()[0]
    st2 = con.execute('SELECT status FROM booking WHERE id=?', (bid,)).fetchone()[0]
    con.close()
    case(g, 'C2 金额被篡改时拒付且订单仍待支付', 'err=amount' in (tamper[1] or '') and n2 == 0 and st2 == 'PENDING',
         '支付 %d 条 / 状态 %s' % (n2, st2))

    con = sqlite3.connect(TMPDB, timeout=10)
    con.execute('UPDATE booking SET amount=amount+100 WHERE id=?', (bid,))
    con.commit(); con.close()
    first = c.post('/pay/%s' % bid, {'method': 'WECHAT'})
    second = c.post('/pay/%s' % bid, {'method': 'WECHAT'})
    con = sqlite3.connect(TMPDB, timeout=10)
    n = con.execute('SELECT COUNT(*) FROM payment WHERE booking_id=?', (bid,)).fetchone()[0]
    con.close()
    case(g, 'C3 重复支付只留一条支付记录', n == 1 and '支付成功' in body(first), '支付记录 %d 条' % n)


def test_permissions():
    g = 'D 权限矩阵'
    guest = Client(); guest.login('guest@demo')
    staff = Client(); staff.login('front@demo')
    house = Client(); house.login('house@demo')
    mgr = Client(); mgr.login('manager@demo')

    case(g, 'D1 客人访问经理台被拦', expect_redirect(guest.get('/console/manager'), '/login'), '')
    case(g, 'D2 员工访问首页被送回控制台', expect_redirect(staff.get('/'), '/console/'), '')
    case(g, 'D3 员工提交下单被拒', expect_redirect(staff.post('/book', {'type': 1, 'from': '2027-03-01', 'to': '2027-03-02', 'rooms': 1}), '/login'), '')
    case(g, 'D4 客房访问员工账号页被拦', expect_redirect(house.get('/console/staff'), '/login'), '')
    case(g, 'D5 前台访问员工账号页被拦', expect_redirect(staff.get('/console/staff'), '/login'), '')
    case(g, 'D6 前台可访问预订管理', staff.get('/console/bookings')[0] == 200, '')
    case(g, 'D7 客房不可访问预订管理', expect_redirect(house.get('/console/bookings'), '/login'), '')
    case(g, 'D8 经理可访问导出拦截页', mgr.post('/export', {'reason': 'd8-check'})[0] == 200, '')
    case(g, 'D9 前台不可访问导出', expect_redirect(staff.post('/export', {'reason': 'd9-check'}), '/login'), '')


def test_privacy():
    g = 'E 隐私'
    con0 = sqlite3.connect(TMPDB, timeout=10)
    cur = con0.execute("INSERT INTO booking(user_id,type_id,check_in,check_out,rooms,amount,status,created_at) "
                 "VALUES(1,1,?,?,1,760,'CONFIRMED','2026-01-01T00:00:00')",
                 (time.strftime('%Y-%m-%d'), time.strftime('%Y-%m-%d', time.localtime(time.time() + 86400))))
    audit_bid = cur.lastrowid
    con0.commit(); con0.close()
    f = Client(); f.login('front@demo')
    page = body(f.get('/console/front_desk/guests'))
    case(g, 'E1 客人手机号默认打码', '***5678' in page and '13812345678' not in page, '')
    no_reason = f.post('/reveal', {'bid': audit_bid, 'reason': ''})
    case(g, 'E2 揭示不填理由被拒', '填写查看理由' in body(no_reason), '')
    con = sqlite3.connect(TMPDB, timeout=10)
    before = con.execute("SELECT COUNT(*) FROM access_log WHERE field='phone'").fetchone()[0]
    con.close()
    f.post('/reveal', {'bid': audit_bid, 'reason': '客人电话确认到店时间'})
    con = sqlite3.connect(TMPDB, timeout=10)
    after = con.execute("SELECT COUNT(*) FROM access_log WHERE field='phone'").fetchone()[0]
    con.close()
    case(g, 'E3 揭示写入访问日志', after == before + 1, '%d -> %d' % (before, after))

    h = Client(); h.login('house@demo')
    hk = body(h.get('/console/housekeeping'))
    case(g, 'E4 客房页面无客人姓名', '林小雨' not in hk and '手机' not in hk, '')

    m = Client(); m.login('manager@demo')
    case(g, 'E5 导出必须填理由', '导出理由' in body(m.post('/export', {})), '')
    csv = body(m.post('/export', {'reason': 'monthly-review'}))
    case(g, 'E6 导出带水印且手机打码', '导出人' in csv and '13812345678' not in csv, '')


def test_inventory():
    g = 'F 库存与并发'
    con = sqlite3.connect(TMPDB, timeout=10)
    total = con.execute("SELECT COUNT(*) FROM room_inventory WHERE date=? AND status='AVAILABLE'",
                        (D(5),)).fetchone()[0]
    con.close()
    case(g, 'F1 库存按天预生成', total >= 6, '当天可用 %d 行' % total)

    # 并发抢最后两间：type 2 共 2 间，每单要 2 间 -> 只能成功 1 单
    results = []

    def grab(i):
        c = Client()
        c.login('guest@demo')
        r = c.post('/book', {'type': 2, 'from': D(6), 'to': D(8), 'rooms': 2})
        results.append(r[1] or '')

    threads = [threading.Thread(target=grab, args=(i,)) for i in range(12)]
    for t in threads: t.start()
    for t in threads: t.join()
    success = [r for r in results if '/pay/' in r]
    case(g, 'F2 并发抢房只有一个成功', len(success) == 1, '成功 %d / 请求 %d' % (len(success), len(results)))

    con = sqlite3.connect(TMPDB, timeout=10)
    bid_ok = (success[0] if success else '').rstrip('/').split('/')[-1]
    n_items = con.execute("SELECT COUNT(*) FROM booking_item WHERE booking_id=?", (bid_ok,)).fetchone()[0] if bid_ok else 0
    con.close()
    case(g, 'F3 成功订单只占 4 个房晚', n_items == 4, '订单 %s 占 %d 行' % (bid_ok, n_items))


def test_expiry():
    g = 'G 超时释放'
    c = Client(); c.login('guest@demo')
    b = c.post('/book', {'type': 3, 'from': D(30), 'to': D(32), 'rooms': 1})
    bid = (b[1] or '').rstrip('/').split('/')[-1]
    con = sqlite3.connect(TMPDB, timeout=10)
    con.execute("UPDATE booking SET expires_at='2020-01-01T00:00:00' WHERE id=?", (bid,))
    con.commit(); con.close()
    c.get('/')  # 任意请求触发清理
    con = sqlite3.connect(TMPDB, timeout=10)
    st = con.execute('SELECT status FROM booking WHERE id=?', (bid,)).fetchone()[0]
    free = con.execute("SELECT COUNT(*) FROM room_inventory WHERE date>=? AND date<? "
                       "AND status='AVAILABLE'", (D(30), D(32))).fetchone()[0]
    con.close()
    case(g, 'G1 超时订单置为 EXPIRED', st == 'EXPIRED', st)
    case(g, 'G2 超时后库存释放', free >= 2, '释放后可用 %d 行' % free)


def test_ui_blocks():
    g = 'H 页面要素'
    c = Client()
    home = body(c.get('/'))
    case(g, 'H1 首页含搜索卡与房型图', 'search-card' in home and '/static/img/' in home, '')
    case(g, 'H2 首页含评价区', 'review-grid' in home, '')
    room = body(c.get('/room/1'))
    case(g, 'H3 房型页含 4 周日历', room.count('cal-day') == 28, '格子 %d' % room.count('cal-day'))
    case(g, 'H4 房型页含预订框与设施', 'book-box' in room and 'amenities' in room, '')
    search = body(c.get('/search?from=%s&to=%s&rooms=1' % (D(24), D(26))))
    case(g, 'H5 搜索页含排序与人数筛选', 'sort-select' in search and 'chips' in search, '')
    faq = Client().get('/faq')
    case(g, 'H6 常见问题页可访问', faq[0] == 200 and '常见问题' in body(faq), '%s' % faq[0])



def test_staff_ops():
    g = 'I 员工操作'
    mgr = Client(); mgr.login('manager@demo')
    guest = Client(); guest.login('guest@demo')

    # I1 改房价影响下一次搜索
    mgr.post('/console/manager/rates', {'type': 1, 'rate': 999})
    s = body(Client().get('/search?from=%s&to=%s&rooms=1' % (D(24), D(26))))
    case(g, 'I1 改价后搜索显示新价格', '1,998' in s or '1998' in s, '')
    mgr.post('/console/manager/rates', {'type': 1, 'rate': 380})

    # I2 新增房间出现在房态日历
    mgr.post('/console/rooms/manage', {'act': 'add', 'room_no': '501', 'type': 3})
    case(g, 'I2 新增房间出现在房态日历', '501' in body(mgr.get('/console/rooms')), '')

    # I3 停售让房间退出可订
    con = sqlite3.connect(TMPDB, timeout=10)
    rid = con.execute("SELECT id FROM room WHERE room_no='501'").fetchone()[0]
    con.close()
    mgr.post('/console/rooms/manage', {'act': 'ooo', 'room_id': rid,
                                       'from': D(7), 'to': D(9), 'reason': '维修'})
    con = sqlite3.connect(TMPDB, timeout=10)
    ooo = con.execute("SELECT COUNT(*) FROM room_inventory WHERE room_id=? AND status='OUT_OF_SERVICE'", (rid,)).fetchone()[0]
    con.close()
    case(g, 'I3 停售后库存标记为停售', ooo >= 3, '停售 %d 晚' % ooo)
    mgr.post('/console/rooms/manage', {'act': 'release', 'room_id': rid})

    # I4 有占用的日期不能停售
    con = sqlite3.connect(TMPDB, timeout=10)
    busy = con.execute("SELECT room_id, date FROM room_inventory WHERE status IN ('BOOKED','OCCUPIED') LIMIT 1").fetchone()
    con.close()
    if busy:
        res = mgr.post('/console/rooms/manage', {'act': 'ooo', 'room_id': busy[0],
                                                 'from': busy[1], 'to': busy[1], 'reason': '测试'})
        case(g, 'I4 有占用的日期拒绝停售', '不能停售' in body(res), '')
    else:
        case(g, 'I4 有占用的日期拒绝停售', False, '没有占用数据')

    # I5/I6 办理入住与退房
    con = sqlite3.connect(TMPDB, timeout=10)
    today = time.strftime('%Y-%m-%d')
    tom = time.strftime('%Y-%m-%d', time.localtime(time.time() + 86400))
    bid = con.execute("INSERT INTO booking(user_id,type_id,check_in,check_out,rooms,amount,status,created_at) "
                      "VALUES(1,1,?,?,1,380,'CONFIRMED',?)", (today, tom, today)).lastrowid
    inv = con.execute("SELECT id FROM room_inventory WHERE room_id=1 AND date=?", (today,)).fetchone()
    if inv:
        con.execute("UPDATE room_inventory SET status='BOOKED' WHERE id=?", (inv[0],))
        con.execute("INSERT INTO booking_item(booking_id,inventory_id) VALUES(?,?)", (bid, inv[0]))
    con.commit(); con.close()
    front = Client(); front.login('front@demo')
    front.post('/console/front_desk/checkin/%d' % bid, {})
    con = sqlite3.connect(TMPDB, timeout=10)
    st = con.execute('SELECT status FROM booking WHERE id=?', (bid,)).fetchone()[0]
    con.close()
    case(g, 'I5 办理入住后状态为 CHECKED_IN', st == 'CHECKED_IN', st)
    front.post('/console/front_desk/checkout/%d' % bid, {})
    con = sqlite3.connect(TMPDB, timeout=10)
    st2 = con.execute('SELECT status FROM booking WHERE id=?', (bid,)).fetchone()[0]
    con.close()
    case(g, 'I6 办理退房后状态为 COMPLETED', st2 == 'COMPLETED', st2)

    # I7 经理取消订单释放库存
    con = sqlite3.connect(TMPDB, timeout=10)
    b2 = con.execute("INSERT INTO booking(user_id,type_id,check_in,check_out,rooms,amount,status,created_at) "
                     "VALUES(1,1,?,?,1,760,'CONFIRMED','2026-01-01')", (D(34), D(36))).lastrowid
    i2 = con.execute("SELECT id FROM room_inventory WHERE room_id=2 AND date=?", (D(34),)).fetchone()
    if i2:
        con.execute("UPDATE room_inventory SET status='BOOKED' WHERE id=?", (i2[0],))
        con.execute("INSERT INTO booking_item(booking_id,inventory_id) VALUES(?,?)", (b2, i2[0]))
    con.commit(); con.close()
    mgr.post('/console/bookings/cancel/%d' % b2, {})
    con = sqlite3.connect(TMPDB, timeout=10)
    st3 = con.execute('SELECT status FROM booking WHERE id=?', (b2,)).fetchone()[0]
    free = con.execute("SELECT status FROM room_inventory WHERE id=?", (i2[0],)).fetchone()[0] if i2 else 'NA'
    con.close()
    case(g, 'I7 经理取消订单并释放库存', st3 == 'CANCELLED' and free == 'AVAILABLE', '%s / %s' % (st3, free))

    # I8 开通会员后自动 9 折
    r_mem = guest.post('/member', {})
    con = sqlite3.connect(TMPDB, timeout=10)
    ismem = con.execute("SELECT is_member FROM users WHERE email='guest@demo'").fetchone()[0]
    con.close()
    b = guest.post('/book', {'type': 1, 'from': D(40), 'to': D(42), 'rooms': 1})
    bid2 = (b[1] or '').rstrip('/').split('/')[-1]
    con = sqlite3.connect(TMPDB, timeout=10)
    amt = con.execute('SELECT amount FROM booking WHERE id=?', (bid2,)).fetchone()[0]
    con.close()
    case(g, 'I8 会员价自动 9 折', amt == int(round(380 * 2 * 0.9)),
         '金额 %s / is_member=%s / resp=%s %s' % (amt, ismem, r_mem[0], body(r_mem)[:160]))

    # I9 候补登记（先把家庭套房那两晚占满，候补只在真正满房时受理）
    con = sqlite3.connect(TMPDB, timeout=10)
    suite_rooms = [r[0] for r in con.execute("SELECT id FROM room WHERE type_id=3")]
    for rid in suite_rooms:
        for d_ in (D(33), D(34)):
            con.execute("UPDATE room_inventory SET status='BOOKED' WHERE room_id=? AND date=?", (rid, d_))
    con.commit(); con.close()
    guest.post('/waitlist', {'type': 3, 'from': D(33), 'to': D(34)})
    con = sqlite3.connect(TMPDB, timeout=10)
    n = con.execute('SELECT COUNT(*) FROM waitlist').fetchone()[0]
    con.close()
    case(g, 'I9 满房时受理候补登记', n == 1, '%d 条' % n)
    guest.post('/waitlist', {'type': 3, 'from': D(33), 'to': D(34)})
    con = sqlite3.connect(TMPDB, timeout=10)
    n2 = con.execute('SELECT COUNT(*) FROM waitlist').fetchone()[0]
    con.close()
    case(g, 'I10 重复候补只保留一条', n2 == 1, '%d 条' % n2)


def test_release_and_guards():
    """J 组：退款、评价、会话、边界与审计。"""
    g = 'J 退款与边界'
    guest = Client()
    guest.login('guest@demo')

    # J1/J2 已付款订单取消：负数退款 + 取消事件，账目相加为 0
    guest.post('/book', {'type': 1, 'from': D(80), 'to': D(82), 'rooms': 1})
    con = sqlite3.connect(TMPDB, timeout=10)
    bid = con.execute('SELECT id FROM booking ORDER BY id DESC LIMIT 1').fetchone()[0]
    amt = con.execute('SELECT amount FROM booking WHERE id=?', (bid,)).fetchone()[0]
    con.close()
    guest.post('/pay/%d' % bid, {'method': 'ALIPAY'})
    guest.post('/cancel/%d' % bid, {})
    con = sqlite3.connect(TMPDB, timeout=10)
    pays = con.execute('SELECT kind,amount,status FROM payment WHERE booking_id=?', (bid,)).fetchall()
    ev = con.execute('SELECT from_status,to_status FROM booking_event WHERE booking_id=? '
                     'ORDER BY id DESC LIMIT 1', (bid,)).fetchone()
    con.close()
    refund = [p for p in pays if p[0] == 'REFUND']
    case(g, 'J1 取消生成退款记录', len(refund) == 1 and refund[0][1] == -amt and refund[0][2] == 'REFUNDED',
         '%s' % (pays,))
    case(g, 'J2 退款后账目相加为 0', sum(p[1] for p in pays) == 0, '%s' % (pays,))
    case(g, 'J3 取消写入状态事件', ev == ('CONFIRMED', 'CANCELLED'), '%s' % (ev,))

    # J4/J5/J6 评价：仅已完成、仅一次、分数校验
    guest.post('/book', {'type': 1, 'from': D(84), 'to': D(85), 'rooms': 1})
    con = sqlite3.connect(TMPDB, timeout=10)
    bid2 = con.execute('SELECT id FROM booking ORDER BY id DESC LIMIT 1').fetchone()[0]
    con.close()
    guest.post('/pay/%d' % bid2, {'method': 'ALIPAY'})
    guest.post('/review/%d' % bid2, {'score': 4, 'text': '还没退房就评价'})
    con = sqlite3.connect(TMPDB, timeout=10)
    early = con.execute('SELECT COUNT(*) FROM review WHERE booking_id=?', (bid2,)).fetchone()[0]
    con.execute("UPDATE booking SET status='COMPLETED' WHERE id=?", (bid2,))
    con.commit(); con.close()
    case(g, 'J4 未完成订单不能评价', early == 0, '%d 条' % early)
    guest.post('/review/%d' % bid2, {'score': 4, 'text': '阳台看湖，早餐新鲜'})
    con = sqlite3.connect(TMPDB, timeout=10)
    row = con.execute('SELECT score,text,visible FROM review WHERE booking_id=?', (bid2,)).fetchone()
    con.close()
    case(g, 'J5 评价写入并可展示', row is not None and row[0] == 4 and row[2] == 1, '%s' % (row,))
    guest.post('/review/%d' % bid2, {'score': 1, 'text': '再评一次'})
    con = sqlite3.connect(TMPDB, timeout=10)
    again = con.execute('SELECT COUNT(*) FROM review WHERE booking_id=?', (bid2,)).fetchone()[0]
    con.close()
    case(g, 'J6 同一订单只能评价一次', again == 1, '%d 条' % again)

    # J7 会话闲置超时
    c2 = Client()
    c2.login('guest@demo')
    sid = None
    for ck in c2.jar:
        if ck.name == 'sid':
            sid = ck.value
    exp = False
    if sid and sid in A.SESSIONS:
        uid0 = A.SESSIONS[sid][0]
        A.SESSIONS[sid] = (uid0, time.time() - A.SESSION_TTL - 5)
        code, loc, _ = c2.get('/my')
        exp = code == 302 and '/login' in (loc or '') and sid not in A.SESSIONS
    case(g, 'J7 会话闲置 30 分钟后失效', exp, 'sid=%s' % bool(sid))

    # J8 房间数边界 1–5
    con = sqlite3.connect(TMPDB, timeout=10)
    before = con.execute('SELECT COUNT(*) FROM booking').fetchone()[0]
    con.close()
    for bad in (0, 6, -1):
        guest.post('/book', {'type': 1, 'from': D(86), 'to': D(88), 'rooms': bad})
    con = sqlite3.connect(TMPDB, timeout=10)
    after = con.execute('SELECT COUNT(*) FROM booking').fetchone()[0]
    con.close()
    case(g, 'J8 房间数越界不建单', after == before, '新增 %d 单' % (after - before))

    # J9 房晚释放后候补置为已通知
    guest.post('/book', {'type': 1, 'from': D(70), 'to': D(71), 'rooms': 1})
    con = sqlite3.connect(TMPDB, timeout=10)
    holder = con.execute('SELECT id FROM booking ORDER BY id DESC LIMIT 1').fetchone()[0]
    span = [r[0] for r in con.execute("SELECT id FROM room WHERE type_id=1")]
    for rid in span:
        con.execute("UPDATE room_inventory SET status='BOOKED' WHERE room_id=? AND date=?", (rid, D(70)))
    con.commit(); con.close()
    guest.post('/waitlist', {'type': 1, 'from': D(70), 'to': D(71)})
    guest.post('/cancel/%d' % holder, {})
    con = sqlite3.connect(TMPDB, timeout=10)
    st = con.execute("SELECT state,notified,notified_at FROM waitlist WHERE type_id=1 AND from_date=?",
                     (D(70),)).fetchone()
    con.close()
    case(g, 'J9 释放房晚后候补被标记已通知',
         bool(st) and st[0] == 'NOTIFIED' and st[1] == 1 and st[2], '%s' % (st,))

    # J10 审计日志只允许追加
    blocked = False
    con = sqlite3.connect(TMPDB, timeout=10)
    try:
        con.execute("UPDATE access_log SET purpose='篡改'")
        con.commit()
    except sqlite3.DatabaseError:
        blocked = True
    finally:
        con.close()
    case(g, 'J10 审计日志不可修改', blocked, '')

    # J11 停用账号立即失去访问
    fm = Client()
    fm.login('front@demo')
    con = sqlite3.connect(TMPDB, timeout=10)
    con.execute("UPDATE users SET status='DISABLED' WHERE email='front@demo'")
    con.commit(); con.close()
    code, loc, _ = fm.get('/console/bookings')
    con = sqlite3.connect(TMPDB, timeout=10)
    con.execute("UPDATE users SET status='ACTIVE' WHERE email='front@demo'")
    con.commit(); con.close()
    case(g, 'J11 停用账号立即失去会话', code == 302 and '/login' in (loc or ''), '%s %s' % (code, loc))

    # J12 到店提醒在入住前 24 小时
    guest.post('/book', {'type': 1, 'from': D(62), 'to': D(64), 'rooms': 1})
    con = sqlite3.connect(TMPDB, timeout=10)
    bid3 = con.execute('SELECT id FROM booking ORDER BY id DESC LIMIT 1').fetchone()[0]
    con.close()
    guest.post('/pay/%d' % bid3, {'method': 'ALIPAY'})
    con = sqlite3.connect(TMPDB, timeout=10)
    send_at = con.execute('SELECT send_at FROM reminder_job WHERE booking_id=?', (bid3,)).fetchone()
    con.close()
    delta_h = None
    if send_at:
        from datetime import datetime as _dt
        checkin = _dt.fromisoformat(D(62)).replace(hour=14, minute=0)
        delta_h = (checkin - _dt.fromisoformat(send_at[0])).total_seconds() / 3600.0
    case(g, 'J12 提醒在入住前 24 小时', delta_h is not None and 23.9 <= delta_h <= 24.1,
         '%.2f 小时' % delta_h if delta_h is not None else '无提醒')

    # J13 退出登录后会话失效
    c3 = Client()
    c3.login('guest@demo')
    c3.post('/logout', {})
    code, loc, _ = c3.get('/my')
    case(g, 'J13 退出登录后会话失效', code == 302 and '/login' in (loc or ''), '%s %s' % (code, loc))

    # J14 重复房号被拒
    mg = Client(); mg.login('manager@demo')
    con = sqlite3.connect(TMPDB, timeout=10)
    nbefore = con.execute('SELECT COUNT(*) FROM room').fetchone()[0]
    con.close()
    res = mg.post('/console/rooms/manage', {'act': 'add', 'room_no': '101', 'type': 1})
    con = sqlite3.connect(TMPDB, timeout=10)
    nafter = con.execute('SELECT COUNT(*) FROM room').fetchone()[0]
    con.close()
    case(g, 'J14 重复房号被拒', nafter == nbefore and '已存在' in body(res), '%d -> %d' % (nbefore, nafter))

    # J15 会员费单独记一条支付
    g5 = Client(); g5.login('guest@demo')
    g5.post('/member', {})
    con = sqlite3.connect(TMPDB, timeout=10)
    mem = con.execute("SELECT COUNT(*) FROM payment WHERE kind='MEMBERSHIP' AND amount=200").fetchone()[0]
    con.close()
    case(g, 'J15 会员费单独记账', mem >= 1, '%d 条' % mem)

    # J16 支付方式大小写不敏感
    g6 = Client(); g6.login('guest@demo')
    g6.post('/book', {'type': 2, 'from': D(65), 'to': D(66), 'rooms': 1})
    con = sqlite3.connect(TMPDB, timeout=10)
    bid4 = con.execute('SELECT id FROM booking ORDER BY id DESC LIMIT 1').fetchone()[0]
    con.close()
    g6.post('/pay/%d' % bid4, {'method': 'alipay'})
    con = sqlite3.connect(TMPDB, timeout=10)
    paid = con.execute("SELECT COUNT(*) FROM payment WHERE booking_id=? AND kind='ROOM'", (bid4,)).fetchone()[0]
    con.close()
    case(g, 'J16 支付方式大小写不敏感', paid == 1, '%d 条' % paid)

    # J17 提醒连续失败三次后告警
    os.environ['REMINDER_FAIL'] = '1'
    con = sqlite3.connect(TMPDB, timeout=10)
    con.execute("UPDATE reminder_job SET send_at=?, state='QUEUED', retries=0", (D(-1),))
    con.commit(); con.close()
    for _ in range(3):
        A.run_reminders()
    con = sqlite3.connect(TMPDB, timeout=10)
    failed = con.execute("SELECT COUNT(*) FROM reminder_job WHERE state='FAILED' AND retries>=3").fetchone()[0]
    alert = con.execute("SELECT COUNT(*) FROM access_log WHERE field='reminder_alert'").fetchone()[0]
    con.close()
    os.environ.pop('REMINDER_FAIL', None)
    case(g, 'J17 提醒三次失败后告警', failed >= 1 and alert >= 1, 'failed=%d alert=%d' % (failed, alert))

    # J18 我的行程按入住日期升序
    g7 = Client(); g7.login('guest@demo')
    g7.post('/book', {'type': 1, 'from': D(78), 'to': D(80), 'rooms': 1})
    con = sqlite3.connect(TMPDB, timeout=10)
    far = con.execute('SELECT id FROM booking ORDER BY id DESC LIMIT 1').fetchone()[0]
    con.close()
    g7.post('/book', {'type': 1, 'from': D(72), 'to': D(74), 'rooms': 1})
    con = sqlite3.connect(TMPDB, timeout=10)
    near = con.execute('SELECT id FROM booking ORDER BY id DESC LIMIT 1').fetchone()[0]
    con.close()
    html = body(g7.get('/my'))
    case(g, 'J18 我的行程按入住日期排序',
         ('订单 #%d' % near) in html and ('订单 #%d' % far) in html
         and html.index('订单 #%d' % near) < html.index('订单 #%d' % far),
         'near=%d far=%d' % (near, far))

    # J19 入住写入状态事件
    g8 = Client(); g8.login('guest@demo')
    g8.post('/book', {'type': 1, 'from': D(0), 'to': D(1), 'rooms': 1})
    con = sqlite3.connect(TMPDB, timeout=10)
    bid5 = con.execute('SELECT id FROM booking ORDER BY id DESC LIMIT 1').fetchone()[0]
    con.close()
    g8.post('/pay/%d' % bid5, {'method': 'ALIPAY'})
    fd = Client(); fd.login('front@demo')
    fd.post('/console/front_desk/checkin/%d' % bid5, {})
    con = sqlite3.connect(TMPDB, timeout=10)
    ev = con.execute('SELECT from_status,to_status FROM booking_event WHERE booking_id=? '
                     'ORDER BY id DESC LIMIT 1', (bid5,)).fetchone()
    st = con.execute('SELECT status FROM booking WHERE id=?', (bid5,)).fetchone()[0]
    con.close()
    case(g, 'J19 入住写入状态事件', st == 'CHECKED_IN' and ev == ('CONFIRMED', 'CHECKED_IN'), '%s %s' % (st, ev))


def test_regressions():
    """K 组：第二轮对抗测试发现并修复的 11 个缺陷，逐条钉住。"""
    g = 'K 回归'
    guest = Client(); guest.login('guest@demo')
    mg = Client(); mg.login('manager@demo')

    # K1 取消后房晚可以再次预订（booking_item 必须解绑）
    guest.post('/book', {'type': 1, 'from': D(30), 'to': D(32), 'rooms': 1})
    con = sqlite3.connect(TMPDB, timeout=10)
    b1 = con.execute('SELECT id FROM booking ORDER BY id DESC LIMIT 1').fetchone()[0]
    con.close()
    guest.post('/pay/%d' % b1, {'method': 'ALIPAY'})
    guest.post('/cancel/%d' % b1, {})
    again = guest.post('/book', {'type': 1, 'from': D(30), 'to': D(32), 'rooms': 1})
    case(g, 'K1 取消后同一房晚可再次预订', '/pay/' in (again[1] or ''), '%s %s' % (again[0], again[1]))

    # K2 取消后支付被拒，且没有支付记录
    con = sqlite3.connect(TMPDB, timeout=10)
    b2 = con.execute('SELECT id FROM booking ORDER BY id DESC LIMIT 1').fetchone()[0]
    con.close()
    guest.post('/cancel/%d' % b2, {})
    pay_after = guest.post('/pay/%d' % b2, {'method': 'ALIPAY'})
    con = sqlite3.connect(TMPDB, timeout=10)
    n_pay = con.execute('SELECT COUNT(*) FROM payment WHERE booking_id=?', (b2,)).fetchone()[0]
    con.close()
    case(g, 'K2 取消后支付被拒', n_pay == 0 and 'err=status' in (pay_after[1] or ''), '%d 条支付' % n_pay)

    # K3 缺字段的预订请求不再 500
    bad = guest.post('/book', {'from': D(38), 'to': D(39), 'rooms': 1})
    case(g, 'K3 缺字段返回跳转而非 500', bad[0] == 302 and 'err=bad' in (bad[1] or ''), 'status=%s %s' % (bad[0], bad[1]))

    # K4 rate=inf 被拒
    r = mg.post('/console/manager/rates', {'type': 1, 'rate': 'inf'})
    con = sqlite3.connect(TMPDB, timeout=10)
    rate = con.execute('SELECT nightly_rate FROM room_type WHERE id=1').fetchone()[0]
    con.close()
    case(g, 'K4 非法房价不 500', r[0] != 500 and rate == 380, 'status=%s rate=%s' % (r[0], rate))

    # K5 未知房型加房不 500
    con = sqlite3.connect(TMPDB, timeout=10)
    nb = con.execute('SELECT COUNT(*) FROM room').fetchone()[0]
    con.close()
    rr = mg.post('/console/rooms/manage', {'act': 'add', 'room_no': 'K5-999', 'type': 999})
    con = sqlite3.connect(TMPDB, timeout=10)
    na = con.execute('SELECT COUNT(*) FROM room').fetchone()[0]
    con.close()
    case(g, 'K5 未知房型加房被拒', rr[0] != 500 and na == nb, 'status=%s %d->%d' % (rr[0], nb, na))

    # K6 候补拒绝倒序/过去/未知房型
    con = sqlite3.connect(TMPDB, timeout=10)
    w0 = con.execute('SELECT COUNT(*) FROM waitlist').fetchone()[0]
    con.close()
    for params in ({'type': 3, 'from': D(40), 'to': D(39)},
                   {'type': 3, 'from': D(-3), 'to': D(-2)},
                   {'type': 999, 'from': D(40), 'to': D(42)}):
        guest.post('/waitlist', params)
    con = sqlite3.connect(TMPDB, timeout=10)
    w1 = con.execute('SELECT COUNT(*) FROM waitlist').fetchone()[0]
    con.close()
    case(g, 'K6 非法候补不被受理', w1 == w0, '%d -> %d' % (w0, w1))

    # K7 闪条能显示（取消后的提示）
    html = body(guest.get('/my?ok=cancelled'))
    case(g, 'K7 取消后的提示可见', '退款记录' in html, '')

    # K8 调价后旧订单仍可按冻结价支付
    guest.post('/book', {'type': 2, 'from': D(42), 'to': D(44), 'rooms': 1})
    con = sqlite3.connect(TMPDB, timeout=10)
    b8 = con.execute('SELECT id,rate FROM booking ORDER BY id DESC LIMIT 1').fetchone()
    con.close()
    mg.post('/console/manager/rates', {'type': 2, 'rate': '521'})
    guest.post('/pay/%d' % b8[0], {'method': 'ALIPAY'})
    con = sqlite3.connect(TMPDB, timeout=10)
    paid = con.execute("SELECT COUNT(*) FROM payment WHERE booking_id=? AND kind='ROOM'", (b8[0],)).fetchone()[0]
    con.close()
    mg.post('/console/manager/rates', {'type': 2, 'rate': '520'})
    case(g, 'K8 调价后旧订单仍可支付', paid == 1, 'rate_at_booking=%s paid=%d' % (b8[1], paid))

    # K9 未付款取消不声称已退款
    guest.post('/book', {'type': 1, 'from': D(46), 'to': D(47), 'rooms': 1})
    con = sqlite3.connect(TMPDB, timeout=10)
    b9 = con.execute('SELECT id FROM booking ORDER BY id DESC LIMIT 1').fetchone()[0]
    con.close()
    guest.post('/cancel/%d' % b9, {})
    rc = body(guest.get('/bookings/%d' % b9))
    case(g, 'K9 未付款取消不显示退款', '原支付渠道退回' not in rc, '')

    # K10 种子评价三条都在
    con = sqlite3.connect(TMPDB, timeout=10)
    nrev = con.execute('SELECT COUNT(*) FROM review WHERE booking_id<0').fetchone()[0]
    con.close()
    case(g, 'K10 种子评价保留三条', nrev == 3, '%d 条' % nrev)

    # K11 搜索页房间数夹紧
    html = body(guest.get('/search?from=%s&to=%s&rooms=-1' % (D(48), D(49))))
    case(g, 'K11 负房间数被夹紧', '¥-' not in html, '')


def test_security_regressions():
    """L 组：安全审计修复的回归（路径、授权、CSRF、会话、CSV、DoS、GET、房号）。"""
    g = 'L 安全'
    import socket

    # L1/L2 静态路径穿越与盘符
    leak = Client().get('/static/C:/Windows/win.ini')
    case(g, 'L1 盘符绝对路径被拒', leak[0] == 404 and '[fonts]' not in body(leak), '%s' % leak[0])
    leak2 = Client().get('/static//Windows/win.ini')
    case(g, 'L2 绝对路径穿越被拒', leak2[0] == 404, '%s' % leak2[0])

    # L3 /reveal 越界：前台揭示一个未来订单
    guest = Client(); guest.login('guest@demo')
    guest.post('/book', {'type': 1, 'from': D(9), 'to': D(10), 'rooms': 1})
    con = sqlite3.connect(TMPDB, timeout=10)
    future = con.execute('SELECT MAX(id) FROM booking').fetchone()[0]
    con.close()
    fd = Client(); fd.login('front@demo')
    scoped = fd.post('/reveal', {'bid': future, 'reason': 'scope check'})
    case(g, 'L3 前台不能揭示非今日订单', '13812345678' not in body(scoped) and '只能查看今日' in body(scoped), '')

    # L4 CSRF：跨源 POST 被拒
    mgr = Client(); mgr.login('manager@demo')
    crossed = mgr.post('/console/manager/rates', {'type': 1, 'rate': '381'},
                       headers={'Origin': 'https://evil.example'})
    con = sqlite3.connect(TMPDB, timeout=10)
    rate = con.execute('SELECT nightly_rate FROM room_type WHERE id=1').fetchone()[0]
    con.close()
    case(g, 'L4 跨源 POST 被拒', crossed[0] == 403 and rate == 380, '%s rate=%s' % (crossed[0], rate))

    # L5 Cookie SameSite（从真实响应头读）
    import http.client
    c5 = http.client.HTTPConnection('127.0.0.1', PORT, timeout=5)
    c5.request('POST', '/login', body=urllib.parse.urlencode({'email': 'guest@demo', 'password': 'demo'}),
               headers={'Content-Type': 'application/x-www-form-urlencoded'})
    r5 = c5.getresponse(); set_cookie = r5.getheader('Set-Cookie') or ''
    r5.read(); c5.close()
    case(g, 'L5 会话 Cookie 带 SameSite', 'SameSite=Lax' in set_cookie and 'HttpOnly' in set_cookie, set_cookie[:60])

    # L6 重新登录使旧会话失效
    c6 = Client(); c6.login('guest@demo')
    old_sid = None
    for ck in c6.jar:
        if ck.name == 'sid':
            old_sid = ck.value
    c6.login('guest@demo')
    stale = A.SESSIONS.get(old_sid)
    case(g, 'L6 重新登录轮换会话', stale is None, 'old sid alive=%s' % bool(stale))

    # L7 CSV 公式注入被转义
    reg = Client()
    reg.post('/register', {'name': '=cmd|calc', 'email': 'csv.test@example.com', 'password': 'abc12345'})
    reg.post('/book', {'type': 3, 'from': D(85), 'to': D(86), 'rooms': 1})
    m7 = Client(); m7.login('manager@demo')
    csv_text = body(m7.post('/export', {'reason': 'csv check'}))
    case(g, 'L7 CSV 公式被前置单引号', "'=cmd|calc" in csv_text, '')

    # L8 员工停用保护
    con = sqlite3.connect(TMPDB, timeout=10)
    mgr_id = con.execute("SELECT id FROM users WHERE email='manager@demo'").fetchone()[0]
    guest_id = con.execute("SELECT id FROM users WHERE email='guest@demo'").fetchone()[0]
    con.close()
    self_try = mgr.post('/console/staff/toggle/%d' % mgr_id, {})
    guest_try = mgr.post('/console/staff/toggle/%d' % guest_id, {})
    con = sqlite3.connect(TMPDB, timeout=10)
    gstat = con.execute('SELECT status FROM users WHERE id=?', (guest_id,)).fetchone()[0]
    con.close()
    case(g, 'L8 不能停用自己或客人', 'err=self' in (self_try[1] or '') and 'err=guest' in (guest_try[1] or '')
         and (gstat or 'ACTIVE') == 'ACTIVE', '%s %s' % (self_try[1], guest_try[1]))

    # L9 请求体上限 413
    ok413 = False
    try:
        so = socket.create_connection(('127.0.0.1', PORT), timeout=5)
        so.sendall(b'POST /login HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 2000000\r\nConnection: close\r\n\r\n')
        data = so.recv(200); so.close()
        ok413 = b'413' in data
    except Exception:
        pass
    case(g, 'L9 超大请求体被拒', ok413, '')

    # L10 GET 不能导出或登出
    case(g, 'L10 GET /export 与 /logout 被拒',
         Client().get('/export')[0] == 405 and Client().get('/logout')[0] == 405, '')

    # L11 房号注入被拒
    bad_room = mgr.post('/console/rooms/manage', {'act': 'add', 'room_no': '<b>x</b>', 'type': 1})
    con = sqlite3.connect(TMPDB, timeout=10)
    injected = con.execute("SELECT COUNT(*) FROM room WHERE room_no LIKE '%<%'").fetchone()[0]
    con.close()
    case(g, 'L11 非法房号被拒', injected == 0 and '只能是' in body(bad_room), '')

    # L12 安全响应头
    c12 = http.client.HTTPConnection('127.0.0.1', PORT, timeout=5)
    c12.request('GET', '/')
    r12 = c12.getresponse(); hdrs = {k.lower(): v for k, v in r12.getheaders()}
    r12.read(); c12.close()
    case(g, 'L12 安全响应头存在',
         hdrs.get('x-frame-options') == 'DENY' and 'default-src' in (hdrs.get('content-security-policy') or ''),
         str({k: hdrs.get(k) for k in ('x-frame-options', 'referrer-policy')}))


def test_p0_regressions():
    """M 组：测试审计的 3 个 P0（会员并发、金额契约、method 缺省）。"""
    g = 'M P0'
    import concurrent.futures

    # M1 并发开通会员只扣一次费
    reg = Client()
    reg.post('/register', {'name': '并发会员', 'email': 'member.race@example.com', 'password': 'abc12345'})
    con = sqlite3.connect(TMPDB, timeout=10)
    uid = con.execute("SELECT id FROM users WHERE email='member.race@example.com'").fetchone()[0]
    con.close()

    def hit(_):
        c = Client(); c.login('member.race@example.com', 'abc12345')
        return c.post('/member', {})[0]

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        list(ex.map(hit, range(8)))
    con = sqlite3.connect(TMPDB, timeout=10)
    n = con.execute("SELECT COUNT(*) FROM payment WHERE kind='MEMBERSHIP' AND idempotency_key LIKE ?",
                    ('MEM%d-%%' % uid,)).fetchone()[0]
    con.close()
    case(g, 'M1 并发开通会员只扣一次费', n == 1, '%d 条会员支付' % n)

    # M2 前端改价被拒（接口层可触发 FR-PAY-003）
    g2 = Client(); g2.login('guest@demo')
    g2.post('/book', {'type': 1, 'from': D(50), 'to': D(51), 'rooms': 1})
    con = sqlite3.connect(TMPDB, timeout=10)
    bid = con.execute('SELECT MAX(id) FROM booking').fetchone()[0]
    con.close()
    bad_amount = g2.post('/pay/%d' % bid, {'method': 'ALIPAY', 'amount': '1'})
    con = sqlite3.connect(TMPDB, timeout=10)
    paid = con.execute("SELECT COUNT(*) FROM payment WHERE booking_id=? AND kind='ROOM'", (bid,)).fetchone()[0]
    con.close()
    case(g, 'M2 篡改金额被拒', 'err=amount' in (bad_amount[1] or '') and paid == 0,
         '%s / %d 条' % (bad_amount[1], paid))

    # M3 不传 method 不再默认成功
    no_method = g2.post('/pay/%d' % bid, {})
    con = sqlite3.connect(TMPDB, timeout=10)
    paid3 = con.execute("SELECT COUNT(*) FROM payment WHERE booking_id=? AND kind='ROOM'", (bid,)).fetchone()[0]
    con.close()
    case(g, 'M3 缺少支付方式被拒', 'err=method' in (no_method[1] or '') and paid3 == 0,
         '%s / %d 条' % (no_method[1], paid3))


def main():
    verbose = '--verbose' in sys.argv
    start_server()
    for fn in (test_auth, test_booking_flow, test_payment_guards, test_permissions,
               test_privacy, test_inventory, test_expiry, test_ui_blocks, test_staff_ops,
               test_release_and_guards, test_regressions, test_security_regressions,
               test_p0_regressions):
        try:
            fn()
        except Exception as e:
            case(fn.__name__, '用例执行异常', False, repr(e))
    passed = sum(1 for r in RESULTS if r[2])
    total = len(RESULTS)
    last = None
    for grp, name, ok, detail in RESULTS:
        if grp != last:
            print('\n%s' % grp)
            last = grp
        mark = 'PASS' if ok else 'FAIL'
        line = '  [%s] %s' % (mark, name)
        if detail and (verbose or not ok):
            line += '   -> %s' % detail
        print(line)
    print('\n' + '=' * 58)
    print('通过 %d / %d   失败 %d   通过率 %.1f%%' % (passed, total, total - passed, 100.0 * passed / total))
    print('=' * 58)
    if SRV:
        SRV.shutdown()
    try:
        if os.path.exists(TMPDB):
            os.remove(TMPDB)
    except Exception:
        pass
    return 0 if passed == total else 1


if __name__ == '__main__':
    sys.exit(main())
