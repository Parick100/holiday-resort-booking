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

    def request(self, path, data=None):
        url = 'http://127.0.0.1:%d%s' % (PORT, path)
        body = urllib.parse.urlencode(data).encode() if data is not None else None
        req = urllib.request.Request(url, data=body)
        try:
            r = self.opener.open(req, timeout=10)
            return r.status, r.headers.get('Location'), r.read().decode('utf-8', 'ignore')
        except urllib.error.HTTPError as e:
            return e.code, e.headers.get('Location'), e.read().decode('utf-8', 'ignore')

    def get(self, p):
        return self.request(p)

    def post(self, p, data):
        return self.request(p, data)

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
    con = sqlite3.connect(TMPDB)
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

    con = sqlite3.connect(TMPDB); con.row_factory = sqlite3.Row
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
    con = sqlite3.connect(TMPDB)
    n_pay = con.execute('SELECT COUNT(*) FROM payment WHERE booking_id=?', (bid,)).fetchone()[0]
    st1 = con.execute('SELECT status FROM booking WHERE id=?', (bid,)).fetchone()[0]
    con.close()
    case(g, 'C1 非法支付方式被拒且不产生支付', '请选择支付宝或微信支付' in body(cash) and n_pay == 0 and st1 == 'PENDING',
         '支付 %d 条 / 状态 %s' % (n_pay, st1))

    con = sqlite3.connect(TMPDB)
    con.execute('UPDATE booking SET amount=amount-100 WHERE id=?', (bid,))
    con.commit(); con.close()
    tamper = c.post('/pay/%s' % bid, {'method': 'ALIPAY'})
    con = sqlite3.connect(TMPDB)
    n2 = con.execute('SELECT COUNT(*) FROM payment WHERE booking_id=?', (bid,)).fetchone()[0]
    st2 = con.execute('SELECT status FROM booking WHERE id=?', (bid,)).fetchone()[0]
    con.close()
    case(g, 'C2 金额被篡改时拒付且订单仍待支付', '订单金额已变动' in body(tamper) and n2 == 0 and st2 == 'PENDING',
         '支付 %d 条 / 状态 %s' % (n2, st2))

    con = sqlite3.connect(TMPDB)
    con.execute('UPDATE booking SET amount=amount+100 WHERE id=?', (bid,))
    con.commit(); con.close()
    first = c.post('/pay/%s' % bid, {'method': 'WECHAT'})
    second = c.post('/pay/%s' % bid, {'method': 'WECHAT'})
    con = sqlite3.connect(TMPDB)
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
    case(g, 'D8 经理可访问导出拦截页', mgr.get('/export')[0] == 200, '')
    case(g, 'D9 前台不可访问导出', expect_redirect(staff.get('/export'), '/login'), '')


def test_privacy():
    g = 'E 隐私'
    con0 = sqlite3.connect(TMPDB)
    con0.execute("INSERT INTO booking(user_id,type_id,check_in,check_out,rooms,amount,status,created_at) "
                 "VALUES(1,1,?,?,1,760,'CONFIRMED','2026-01-01T00:00:00')",
                 (time.strftime('%Y-%m-%d'), time.strftime('%Y-%m-%d', time.localtime(time.time() + 86400))))
    con0.commit(); con0.close()
    f = Client(); f.login('front@demo')
    page = body(f.get('/console/front_desk/guests'))
    case(g, 'E1 客人手机号默认打码', '***' in page and '13812345678' not in page, '')
    no_reason = f.post('/reveal', {'bid': 1, 'reason': ''})
    case(g, 'E2 揭示不填理由被拒', '填写查看理由' in body(no_reason), '')
    con = sqlite3.connect(TMPDB)
    before = con.execute("SELECT COUNT(*) FROM access_log WHERE field='phone'").fetchone()[0]
    con.close()
    f.post('/reveal', {'bid': 1, 'reason': '客人电话确认到店时间'})
    con = sqlite3.connect(TMPDB)
    after = con.execute("SELECT COUNT(*) FROM access_log WHERE field='phone'").fetchone()[0]
    con.close()
    case(g, 'E3 揭示写入访问日志', after == before + 1, '%d -> %d' % (before, after))

    h = Client(); h.login('house@demo')
    hk = body(h.get('/console/housekeeping'))
    case(g, 'E4 客房页面无客人姓名', '林小雨' not in hk and '手机' not in hk, '')

    m = Client(); m.login('manager@demo')
    case(g, 'E5 导出必须填理由', '导出理由' in body(m.get('/export')), '')
    csv = body(m.get('/export?reason=monthly-review'))
    case(g, 'E6 导出带水印且手机打码', '导出人' in csv and '13812345678' not in csv, '')


def test_inventory():
    g = 'F 库存与并发'
    con = sqlite3.connect(TMPDB)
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

    con = sqlite3.connect(TMPDB)
    bid_ok = (success[0] if success else '').rstrip('/').split('/')[-1]
    n_items = con.execute("SELECT COUNT(*) FROM booking_item WHERE booking_id=?", (bid_ok,)).fetchone()[0] if bid_ok else 0
    con.close()
    case(g, 'F3 成功订单只占 4 个房晚', n_items == 4, '订单 %s 占 %d 行' % (bid_ok, n_items))


def test_expiry():
    g = 'G 超时释放'
    c = Client(); c.login('guest@demo')
    b = c.post('/book', {'type': 3, 'from': D(30), 'to': D(32), 'rooms': 1})
    bid = (b[1] or '').rstrip('/').split('/')[-1]
    con = sqlite3.connect(TMPDB)
    con.execute("UPDATE booking SET expires_at='2020-01-01T00:00:00' WHERE id=?", (bid,))
    con.commit(); con.close()
    c.get('/')  # 任意请求触发清理
    con = sqlite3.connect(TMPDB)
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
    case(g, 'H3 房型页含 30 天日历', room.count('cal-day') == 30, '格子 %d' % room.count('cal-day'))
    case(g, 'H4 房型页含预订框与设施', 'book-box' in room and 'amenities' in room, '')
    search = body(c.get('/search?from=%s&to=%s&rooms=1' % (D(24), D(26))))
    case(g, 'H5 搜索页含排序与人数筛选', 'sort-select' in search and 'chips' in search, '')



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
    con = sqlite3.connect(TMPDB)
    rid = con.execute("SELECT id FROM room WHERE room_no='501'").fetchone()[0]
    con.close()
    mgr.post('/console/rooms/manage', {'act': 'ooo', 'room_id': rid,
                                       'from': D(7), 'to': D(9), 'reason': '维修'})
    con = sqlite3.connect(TMPDB)
    ooo = con.execute("SELECT COUNT(*) FROM room_inventory WHERE room_id=? AND status='OUT_OF_SERVICE'", (rid,)).fetchone()[0]
    con.close()
    case(g, 'I3 停售后库存标记为停售', ooo >= 3, '停售 %d 晚' % ooo)
    mgr.post('/console/rooms/manage', {'act': 'release', 'room_id': rid})

    # I4 有占用的日期不能停售
    con = sqlite3.connect(TMPDB)
    busy = con.execute("SELECT room_id, date FROM room_inventory WHERE status IN ('BOOKED','OCCUPIED') LIMIT 1").fetchone()
    con.close()
    if busy:
        res = mgr.post('/console/rooms/manage', {'act': 'ooo', 'room_id': busy[0],
                                                 'from': busy[1], 'to': busy[1], 'reason': '测试'})
        case(g, 'I4 有占用的日期拒绝停售', '不能停售' in body(res), '')
    else:
        case(g, 'I4 有占用的日期拒绝停售', False, '没有占用数据')

    # I5/I6 办理入住与退房
    con = sqlite3.connect(TMPDB)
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
    con = sqlite3.connect(TMPDB)
    st = con.execute('SELECT status FROM booking WHERE id=?', (bid,)).fetchone()[0]
    con.close()
    case(g, 'I5 办理入住后状态为 CHECKED_IN', st == 'CHECKED_IN', st)
    front.post('/console/front_desk/checkout/%d' % bid, {})
    con = sqlite3.connect(TMPDB)
    st2 = con.execute('SELECT status FROM booking WHERE id=?', (bid,)).fetchone()[0]
    con.close()
    case(g, 'I6 办理退房后状态为 COMPLETED', st2 == 'COMPLETED', st2)

    # I7 经理取消订单释放库存
    con = sqlite3.connect(TMPDB)
    b2 = con.execute("INSERT INTO booking(user_id,type_id,check_in,check_out,rooms,amount,status,created_at) "
                     "VALUES(1,1,?,?,1,760,'CONFIRMED','2026-01-01')", (D(34), D(36))).lastrowid
    i2 = con.execute("SELECT id FROM room_inventory WHERE room_id=2 AND date=?", (D(34),)).fetchone()
    if i2:
        con.execute("UPDATE room_inventory SET status='BOOKED' WHERE id=?", (i2[0],))
        con.execute("INSERT INTO booking_item(booking_id,inventory_id) VALUES(?,?)", (b2, i2[0]))
    con.commit(); con.close()
    mgr.post('/console/bookings/cancel/%d' % b2, {})
    con = sqlite3.connect(TMPDB)
    st3 = con.execute('SELECT status FROM booking WHERE id=?', (b2,)).fetchone()[0]
    free = con.execute("SELECT status FROM room_inventory WHERE id=?", (i2[0],)).fetchone()[0] if i2 else 'NA'
    con.close()
    case(g, 'I7 经理取消订单并释放库存', st3 == 'CANCELLED' and free == 'AVAILABLE', '%s / %s' % (st3, free))

    # I8 开通会员后自动 9 折
    r_mem = guest.post('/member', {})
    con = sqlite3.connect(TMPDB)
    ismem = con.execute("SELECT is_member FROM users WHERE email='guest@demo'").fetchone()[0]
    con.close()
    b = guest.post('/book', {'type': 1, 'from': D(40), 'to': D(42), 'rooms': 1})
    bid2 = (b[1] or '').rstrip('/').split('/')[-1]
    con = sqlite3.connect(TMPDB)
    amt = con.execute('SELECT amount FROM booking WHERE id=?', (bid2,)).fetchone()[0]
    con.close()
    case(g, 'I8 会员价自动 9 折', amt == int(round(380 * 2 * 0.9)),
         '金额 %s / is_member=%s / resp=%s %s' % (amt, ismem, r_mem[0], body(r_mem)[:160]))

    # I9 候补登记
    guest.post('/waitlist', {'type': 3, 'from': D(33), 'to': D(34)})
    con = sqlite3.connect(TMPDB)
    n = con.execute('SELECT COUNT(*) FROM waitlist').fetchone()[0]
    con.close()
    case(g, 'I9 候补登记写入数据库', n >= 1, '%d 条' % n)
def main():
    verbose = '--verbose' in sys.argv
    start_server()
    for fn in (test_auth, test_booking_flow, test_payment_guards, test_permissions,
               test_privacy, test_inventory, test_expiry, test_ui_blocks, test_staff_ops):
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
