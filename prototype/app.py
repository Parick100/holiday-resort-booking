#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Holiday Resort Booking System — Stage 2 prototype (v2)
客人端 + 员工控制台，角色彻底分离。
运行：  python app.py    →  http://127.0.0.1:8765
"""
import http.server, socketserver, sqlite3, os, secrets, csv, io, re, re, smtplib
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from urllib.parse import parse_qs, urlparse
from html import escape

BASE = os.path.dirname(os.path.abspath(__file__))


def _load_env_file():
    """Local .env beside app.py: SMTP_HOST/PORT/USER/PASS/FROM, HOTEL_EMAIL (never committed)."""
    path = os.path.join(BASE, '.env')
    if not os.path.exists(path):
        return
    try:
        for raw in open(path, encoding='utf-8'):
            line = raw.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            k, v = line.split('=', 1)
            k, v = k.strip(), v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in ('"', "'"):
                v = v[1:-1]
            if k and k not in os.environ:
                os.environ[k] = v
    except Exception:
        pass


_load_env_file()
DB = os.environ.get('RESORT_DB', os.path.join(BASE, 'resort.db'))
PORT = int(os.environ.get('PORT', os.environ.get('RESORT_PORT', '8765')))
HOST = os.environ.get('HOST', '127.0.0.1')
SESSIONS = {}          # sid -> (user_id, last_seen_ts)
ACCOUNTS = {
    'guest@demo':   ('林小雨', '13812345678', 'GUEST',        'demo'),
    'front@demo':   ('前台·小王', '13900001111', 'FRONT_DESK',  'demo'),
    'manager@demo': ('经理·陈',  '13700002222', 'MANAGER',     'demo'),
    'house@demo':   ('客房·李',  '13600003333', 'HOUSEKEEPING','demo'),
}
ROOM_TYPES = [
    ('标准双床房', 2, 380, '两张单人床，落地窗，含双人早餐', '/static/img/room-standard.svg'),
    ('豪华大床房', 2, 520, '一张大床，独立浴缸，面向湖面', '/static/img/room-deluxe.svg'),
    ('家庭套房',   4, 780, '一室一厅，可加婴儿床，带小厨房，含双人早餐', '/static/img/room-suite.svg'),
    ('湖景大床房', 2, 680, '正对湖面的大床房，带观景阳台，含双人早餐', '/static/img/room-deluxe.svg'),
    ('亲子主题房', 3, 720, '儿童帐篷与绘本角，一张大床加一张儿童床，含三人早餐', '/static/img/room-suite.svg'),
    ('湖景套房',   4, 980, '一室一厅湖景套房，独立浴缸，含四人早餐', '/static/img/room-suite.svg'),
    ('独栋湖景木屋', 4, 1280, '独立木屋，临湖露台与壁炉，含四人早餐', '/static/img/room-suite.svg'),
]
ROOMS = [('101', 1), ('102', 1), ('201', 2), ('202', 2), ('301', 3), ('302', 3),
         ('401', 4), ('402', 4), ('601', 5), ('602', 5), ('701', 6), ('702', 6),
         ('801', 7), ('802', 7)]
EXPERIENCES = [
    ('早餐送到房间', '每天 7:00–10:30，本地食材', '/static/img/exp-breakfast.svg'),
    ('无边泳池', '开放至 21:00，含儿童浅水区', '/static/img/exp-pool.svg'),
]
AMENITIES = ['免费停车', '含早餐', '独立卫浴', '空调与地暖', '智能门锁', '行李寄存',
             '免费 Wi-Fi', '24 小时前台']
REVIEWS = [
    ('陈', '深圳', '房间比照片还干净，早上拉开窗帘就是湖面。', 5),
    ('李', '成都', '前台帮忙换了高楼层，退房只用了两分钟。', 5),
    ('王', '上海', '带娃住套房很合适，小厨房真的能做饭。', 4),
]
MEMBERSHIP_FEE = 200
MEMBER_DISCOUNT = 0.10
STATUS_PILL = {'PENDING': 'pill-warn', 'PAID': 'pill-info', 'CONFIRMED': 'pill-ok',
               'CHECKED_IN': 'pill-info', 'COMPLETED': 'pill-muted', 'CANCELLED': 'pill-muted',
               'EXPIRED': 'pill-muted'}
STATUS_CN = {'PENDING': '待支付', 'PAID': '已付款', 'CONFIRMED': '已确认',
             'CHECKED_IN': '在住', 'COMPLETED': '已完成', 'CANCELLED': '已取消',
             'EXPIRED': '已超时'}


# ------------------------------------------------------------------ db
PHOTO_DIR = os.path.join(BASE, 'static', 'img', 'photos')


def photo(name, fallback):
    """优先用 static/img/photos/<name>.(jpg|jpeg|webp|png)，没有就回退到手绘 SVG。"""
    for ext in ('.jpg', '.jpeg', '.webp', '.png'):
        if os.path.exists(os.path.join(PHOTO_DIR, name + ext)):
            return '/static/img/photos/' + name + ext
    return fallback


def db():
    c = sqlite3.connect(DB, timeout=10)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA foreign_keys = ON')
    c.execute('PRAGMA busy_timeout = 5000')
    return c


def init_db():
    fresh = not os.path.exists(DB)
    c = db()
    c.executescript('''
    CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, email TEXT UNIQUE, name TEXT, phone TEXT,
        role TEXT, is_member INTEGER DEFAULT 0, fee_paid_at TEXT, status TEXT DEFAULT 'ACTIVE',
        password_hash TEXT, failed_attempts INTEGER DEFAULT 0, locked_until TEXT);
    CREATE TABLE IF NOT EXISTS room_type(id INTEGER PRIMARY KEY, name TEXT, capacity INTEGER,
        nightly_rate INTEGER, description TEXT, photo TEXT);
    CREATE TABLE IF NOT EXISTS room(id INTEGER PRIMARY KEY, room_no TEXT UNIQUE,
        type_id INTEGER REFERENCES room_type(id), status TEXT DEFAULT 'AVAILABLE');
    CREATE TABLE IF NOT EXISTS room_inventory(id INTEGER PRIMARY KEY, room_id INTEGER REFERENCES room(id),
        date TEXT, status TEXT DEFAULT 'AVAILABLE', version INTEGER DEFAULT 1, UNIQUE(room_id, date));
    CREATE TABLE IF NOT EXISTS booking(id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES users(id),
        check_in TEXT, check_out TEXT, rooms INTEGER, amount INTEGER, status TEXT DEFAULT 'PENDING', created_at TEXT);
    CREATE TABLE IF NOT EXISTS booking_item(booking_id INTEGER, inventory_id INTEGER UNIQUE,
        PRIMARY KEY(booking_id, inventory_id));
    CREATE TABLE IF NOT EXISTS payment(id INTEGER PRIMARY KEY, booking_id INTEGER, kind TEXT, amount INTEGER,
        status TEXT, txn_id TEXT, idempotency_key TEXT UNIQUE, created_at TEXT);
    CREATE TABLE IF NOT EXISTS reminder_job(id INTEGER PRIMARY KEY, booking_id INTEGER UNIQUE,
        send_at TEXT, state TEXT DEFAULT 'QUEUED', retries INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS access_log(id INTEGER PRIMARY KEY, actor_id INTEGER, target_type TEXT,
        target_id INTEGER, field TEXT, purpose TEXT, at TEXT);
    CREATE TABLE IF NOT EXISTS waitlist(id INTEGER PRIMARY KEY, user_id INTEGER, type_id INTEGER,
        from_date TEXT, to_date TEXT, created_at TEXT, notified INTEGER DEFAULT 0,
        UNIQUE(user_id, type_id, from_date, to_date));
    CREATE TABLE IF NOT EXISTS review(id INTEGER PRIMARY KEY, booking_id INTEGER, user_id INTEGER,
        score INTEGER, text TEXT, created_at TEXT, visible INTEGER DEFAULT 1);
    CREATE TABLE IF NOT EXISTS booking_event(id INTEGER PRIMARY KEY, booking_id INTEGER,
        from_status TEXT, to_status TEXT, actor TEXT, at TEXT);
    CREATE TABLE IF NOT EXISTS room_closure(id INTEGER PRIMARY KEY, room_id INTEGER,
        from_date TEXT, to_date TEXT, reason TEXT, created_by INTEGER, created_at TEXT, released_at TEXT);
    CREATE TABLE IF NOT EXISTS feedback(id INTEGER PRIMARY KEY, user_id INTEGER, name TEXT, email TEXT,
        topic TEXT, order_no TEXT, message TEXT, created_at TEXT, mail_status TEXT DEFAULT 'PENDING',
        mail_error TEXT DEFAULT '');
    ''')
    if fresh:
        for i, (n, cap, rate, desc, ph) in enumerate(ROOM_TYPES, 1):
            c.execute('INSERT INTO room_type(id,name,capacity,nightly_rate,description,photo) VALUES(?,?,?,?,?,?)',
                      (i, n, cap, rate, desc, ph))
        for no, tid in ROOMS:
            c.execute('INSERT INTO room(room_no,type_id) VALUES(?,?)', (no, tid))
        for e, (name, phone, role, _) in ACCOUNTS.items():
            c.execute('INSERT INTO users(email,name,phone,role) VALUES(?,?,?,?)', (e, name, phone, role))
        for i, (n, city, text, score) in enumerate(REVIEWS, 1):
            c.execute('INSERT INTO review(booking_id,user_id,score,text,created_at) VALUES(?,?,?,?,?)',
                      (-i, 0, score, f'{n}（{city}）：{text}', date.today().isoformat()))
        today = date.today()
        rooms = [r['id'] for r in c.execute('SELECT id FROM room')]
        for d in range(90):
            day = (today + timedelta(days=d)).isoformat()
            for rid in rooms:
                c.execute('INSERT OR IGNORE INTO room_inventory(room_id,date) VALUES(?,?)', (rid, day))
    # 迁移：支付方式 / 订单时间戳 / 占用到期
    pcols = [r['name'] for r in c.execute('PRAGMA table_info(payment)')]
    if 'method' not in pcols:
        c.execute("ALTER TABLE payment ADD COLUMN method TEXT DEFAULT 'NONE'")
    bcols0 = [r['name'] for r in c.execute('PRAGMA table_info(booking)')]
    for col, ddl in [('paid_at', 'ALTER TABLE booking ADD COLUMN paid_at TEXT'),
                     ('confirmed_at', 'ALTER TABLE booking ADD COLUMN confirmed_at TEXT'),
                     ('expires_at', 'ALTER TABLE booking ADD COLUMN expires_at TEXT'),
                     ('cancel_reason', 'ALTER TABLE booking ADD COLUMN cancel_reason TEXT')]:
        if col not in bcols0:
            c.execute(ddl)

    # 迁移：订单补房型列
    bcols = [r['name'] for r in c.execute('PRAGMA table_info(booking)')]
    if 'type_id' not in bcols:
        c.execute('ALTER TABLE booking ADD COLUMN type_id INTEGER')

    # 迁移：折扣固化（下单时的会员状态决定金额，之后不受会员变化影响）
    bcols1 = [r['name'] for r in c.execute('PRAGMA table_info(booking)')]
    if 'discount' not in bcols1:
        c.execute('ALTER TABLE booking ADD COLUMN discount INTEGER DEFAULT 0')
    if 'rate' not in bcols1:
        c.execute('ALTER TABLE booking ADD COLUMN rate INTEGER')

    # 迁移：候补闭环（state: WAITING/NOTIFIED/EXPIRED）
    wcols = [r['name'] for r in c.execute('PRAGMA table_info(waitlist)')]
    for col, ddl in [('state', "ALTER TABLE waitlist ADD COLUMN state TEXT DEFAULT 'WAITING'"),
                     ('notified_at', 'ALTER TABLE waitlist ADD COLUMN notified_at TEXT')]:
        if col not in wcols:
            c.execute(ddl)

    # 索引：搜索按日期 + 状态过滤
    c.execute('CREATE INDEX IF NOT EXISTS idx_inv_date ON room_inventory(date,status)')

    # 评价：一单只能评一次（先去重老数据）
    dups = c.execute('SELECT booking_id FROM review GROUP BY booking_id HAVING COUNT(*)>1').fetchall()
    for d in dups:
        c.execute('DELETE FROM review WHERE booking_id=? AND id NOT IN '
                  '(SELECT MIN(id) FROM review WHERE booking_id=?)', (d['booking_id'], d['booking_id']))
    c.execute('CREATE UNIQUE INDEX IF NOT EXISTS ux_review_booking ON review(booking_id)')

    # 审计日志：只允许追加
    c.execute('''CREATE TRIGGER IF NOT EXISTS access_log_no_update BEFORE UPDATE ON access_log
                 BEGIN SELECT RAISE(ABORT, 'access_log is append-only'); END''')
    c.execute('''CREATE TRIGGER IF NOT EXISTS access_log_no_delete BEFORE DELETE ON access_log
                 BEGIN SELECT RAISE(ABORT, 'access_log is append-only'); END''')
    c.commit()

    # 迁移：补登录相关列（老库可能没有）
    cols = [r['name'] for r in c.execute('PRAGMA table_info(users)')]
    for col, ddl in [('password_hash', 'ALTER TABLE users ADD COLUMN password_hash TEXT'),
                     ('failed_attempts', 'ALTER TABLE users ADD COLUMN failed_attempts INTEGER DEFAULT 0'),
                     ('locked_until', 'ALTER TABLE users ADD COLUMN locked_until TEXT')]:
        if col not in cols:
            c.execute(ddl)
    # 演示账号：明文密码只在这里用一次，入库的是 scrypt 哈希
    for email, (name, phone, role, plain) in ACCOUNTS.items():
        row = c.execute('SELECT password_hash FROM users WHERE email=?', (email,)).fetchone()
        if row is None:
            c.execute('INSERT INTO users(email,name,phone,role,password_hash) VALUES(?,?,?,?,?)',
                      (email, name, phone, role, hash_password(plain)))
        elif not (row['password_hash'] or '').startswith('scrypt$'):
            c.execute('UPDATE users SET password_hash=? WHERE email=?', (hash_password(plain), email))

    # 迁移：旧库可能没有 photo 列；有列但值是渐变类名的，换成图片路径
    rcols = [r['name'] for r in c.execute('PRAGMA table_info(room_type)')]
    if 'photo' not in rcols:
        c.execute('ALTER TABLE room_type ADD COLUMN photo TEXT')
    for i, (n, cap, rate, desc, pic) in enumerate(ROOM_TYPES, 1):
        cur = c.execute('SELECT photo FROM room_type WHERE id=?', (i,)).fetchone()
        if cur and not (cur['photo'] or '').startswith('/static/'):
            c.execute('UPDATE room_type SET photo=? WHERE id=?', (pic, i))

    # 迁移：新增房型与房间（老库补齐；已有房型保留经理改过的房价）
    for i, (n, cap, rate, desc, pic) in enumerate(ROOM_TYPES, 1):
        if not c.execute('SELECT 1 FROM room_type WHERE id=?', (i,)).fetchone():
            c.execute('INSERT INTO room_type(id,name,capacity,nightly_rate,description,photo) '
                      'VALUES(?,?,?,?,?,?)', (i, n, cap, rate, desc, pic))
    for no, tid in ROOMS:
        if not c.execute('SELECT 1 FROM room WHERE room_no=?', (no,)).fetchone():
            c.execute('INSERT INTO room(room_no,type_id) VALUES(?,?)', (no, tid))
            rid = c.execute('SELECT id FROM room WHERE room_no=?', (no,)).fetchone()['id']
            for d in range(90):
                day = (date.today() + timedelta(days=d)).isoformat()
                c.execute('INSERT OR IGNORE INTO room_inventory(room_id,date) VALUES(?,?)', (rid, day))
    c.commit(); c.close()


# ------------------------------------------------------------------ password
import hashlib, hmac, time

_PW_N, _PW_R, _PW_P = 2 ** 14, 8, 1          # scrypt 参数：内存约 16MB，单次约 60ms


def hash_password(pw: str) -> str:
    """生成 scrypt$N$r$p$salt$hash，盐随机 16 字节，不可逆。"""
    salt = os.urandom(16)
    dk = hashlib.scrypt(pw.encode('utf-8'), salt=salt, n=_PW_N, r=_PW_R, p=_PW_P, dklen=32)
    return f'scrypt${_PW_N}${_PW_R}${_PW_P}${salt.hex()}${dk.hex()}'


def verify_password(pw: str, stored: str) -> bool:
    """常数时间比较，避免时序侧信道。"""
    try:
        algo, n, r, pp, salt_hex, hash_hex = stored.split('$')
        if algo != 'scrypt':
            return False
        dk = hashlib.scrypt(pw.encode('utf-8'), salt=bytes.fromhex(salt_hex),
                            n=int(n), r=int(r), p=int(pp), dklen=len(hash_hex) // 2)
        return hmac.compare_digest(dk.hex(), hash_hex)
    except Exception:
        return False


MAX_FAILS = 5
# 合法格式的占位哈希：只用于登录失败路径，让不存在的账号也付出一次 scrypt 代价（SEC-06）
DUMMY_HASH = 'scrypt$16384$8$1$' + '00' * 16 + '$' + '00' * 32
LOCK_MINUTES = 15


# ------------------------------------------------------------------ utils
def cn_date(iso):
    """界面上的日期统一写 12月20日；ISO 只留在 input 和数据库里。"""
    try:
        d = date.fromisoformat(str(iso))
    except (TypeError, ValueError):
        return str(iso or '')
    return '%d月%d日' % (d.month, d.day)


def fmt(n):
    return f'¥{int(n):,}'


def mask_phone(p):
    return '***' + p[-4:] if p and len(p) >= 7 else '—'


MEMBER_MONTHS = 12


def member_until(fee_paid_at):
    """会员到期日：开通日 + 12 个月。"""
    if not fee_paid_at:
        return None
    try:
        d = date.fromisoformat(fee_paid_at[:10])
    except ValueError:
        return None
    y = d.year + MEMBER_MONTHS // 12
    m = d.month
    day = d.day
    while True:
        try:
            return date(y, m, day)
        except ValueError:
            day -= 1


def is_active_member(u):
    """只有未过期才算会员；过期后价格恢复原价。"""
    if not u:
        return False
    if not u['is_member']:
        return False
    until = member_until(u['fee_paid_at'])
    return bool(until and until >= date.today())


def nights_between(a, b):
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def log_access(uid, ttype, tid, field, purpose):
    c = db()
    c.execute('INSERT INTO access_log(actor_id,target_type,target_id,field,purpose,at) VALUES(?,?,?,?,?,?)',
              (uid, ttype, tid, field, purpose, datetime.now().strftime('%Y-%m-%d %H:%M')))
    c.commit(); c.close()


# ------------------------------------------------------------------ logic
def max_inventory_date():
    c = db()
    row = c.execute('SELECT MAX(date) d FROM room_inventory').fetchone()
    c.close()
    return (row['d'] or '') if row else ''


def search_rooms(f, t, want):
    c = db()
    nights = nights_between(f, t)
    out = []
    for tp in c.execute('SELECT * FROM room_type ORDER BY id'):
        n = c.execute('''SELECT COUNT(*) n FROM (
                SELECT i.room_id FROM room_inventory i JOIN room r ON r.id=i.room_id
                WHERE r.type_id=? AND i.status='AVAILABLE' AND i.date>=? AND i.date<?
                  AND r.status='AVAILABLE'
                GROUP BY i.room_id HAVING COUNT(*)=?)''', (tp['id'], f, t, nights)).fetchone()['n']
        out.append({'tp': tp, 'avail': n, 'nights': nights,
                    'total': tp['nightly_rate'] * nights * want})
    c.close()
    return out, nights


def create_booking(uid, type_id, f, t, want, expected=None):
    try:
        want = int(want)
    except (TypeError, ValueError):
        return None, '房间数不合法。'
    if not (1 <= want <= 5):
        return None, '每单可订 1–5 间房。'
    try:
        f = date.fromisoformat(f).isoformat()
        t = date.fromisoformat(t).isoformat()
    except (TypeError, ValueError):
        return None, '日期格式不对。'
    nights = nights_between(f, t)
    if nights < 1:
        return None, '离店日期必须晚于入住日期。'
    if nights > 30:
        return None, '单次预订最长 30 晚。'
    if f < date.today().isoformat():
        return None, '不能预订过去的日期。'
    c = db()
    try:
        c.execute('BEGIN IMMEDIATE')
        rooms = c.execute('''SELECT i.room_id FROM room_inventory i JOIN room r ON r.id=i.room_id
              WHERE r.type_id=? AND i.status='AVAILABLE' AND i.date>=? AND i.date<? AND r.status='AVAILABLE'
              GROUP BY i.room_id HAVING COUNT(*)=? ORDER BY i.room_id LIMIT ?''',
                          (type_id, f, t, nights, want)).fetchall()
        if len(rooms) < want:
            c.rollback(); return None, '这段时间该房型已经订满。'
        ids = []
        for rm in rooms:
            ids += [x['id'] for x in c.execute(
                '''SELECT id FROM room_inventory WHERE room_id=? AND date>=? AND date<? AND status='AVAILABLE' ''',
                (rm['room_id'], f, t))]
        rows = [{'id': i} for i in ids]
        need = nights * want
        for r in rows[:need]:
            c.execute("UPDATE room_inventory SET status='HELD', version=version+1 WHERE id=?", (r['id'],))
        rate = c.execute('SELECT nightly_rate FROM room_type WHERE id=?', (type_id,)).fetchone()['nightly_rate']
        mr = c.execute('SELECT is_member, fee_paid_at FROM users WHERE id=?', (uid,)).fetchone()
        member = is_active_member(mr)
        # 折扣在下单时固化，之后会员开通/到期都不再改变这张订单的应付金额
        disc = int(round(MEMBER_DISCOUNT * 100)) if member else 0
        amount = rate * nights * want
        if disc:
            amount = int(round(amount * (1 - disc / 100.0)))
        if expected not in (None, '') and str(expected).strip() != '':
            try:
                if int(str(expected).strip()) != int(amount):
                    c.rollback()
                    return None, '价格已更新，请返回搜索结果重新确认。'
            except ValueError:
                c.rollback()
                return None, '价格参数不正确。'
        now0 = datetime.now()
        bid = c.execute('INSERT INTO booking(user_id,type_id,check_in,check_out,rooms,amount,status,'
                        'created_at,expires_at,discount,rate) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                        (uid, type_id, f, t, want, amount, 'PENDING',
                         now0.isoformat(timespec='seconds'),
                         (now0 + timedelta(minutes=10)).isoformat(timespec='seconds'), disc, rate)).lastrowid
        try:
            c.execute('INSERT INTO booking_event(booking_id,from_status,to_status,actor,at) VALUES(?,?,?,?,?)',
                      (bid, None, 'PENDING', 'guest', now0.isoformat(timespec='seconds')))
        except Exception:
            pass
        for r in rows[:need]:
            c.execute('INSERT INTO booking_item(booking_id,inventory_id) VALUES(?,?)', (bid, r['id']))
        c.commit(); return bid, None
    except Exception as e:
        c.rollback(); return None, f'预订失败：{e}'
    finally:
        c.close()


def pay_booking(uid, bid, method='', amount_posted=None):
    """模拟支付：方式白名单 + 金额契约 + 服务端重算 + PAID -> CONFIRMED + 事件留痕。"""
    method = (method or '').strip().upper()
    if method not in ('ALIPAY', 'WECHAT'):
        return None, '请选择支付宝或微信支付。'
    c = db()
    try:
        c.execute('BEGIN IMMEDIATE')
        b = c.execute('SELECT * FROM booking WHERE id=? AND user_id=?', (bid, uid)).fetchone()
        if not b:
            c.rollback(); return None, '订单不存在。'
        if b['status'] != 'PENDING':
            c.rollback(); return None, '这笔订单不需要再付款。'
        # 服务端重算应付金额：用下单时固化的折扣，会员后续开通/到期都不影响这张单
        nights = nights_between(b['check_in'], b['check_out'])
        row = c.execute('SELECT nightly_rate FROM room_type WHERE id=?', (b['type_id'],)).fetchone()
        # 用下单时冻结的房价；经理之后调价不影响已存在的订单
        rate_now = b['rate'] if b['rate'] is not None else (row['nightly_rate'] if row else 0)
        disc = b['discount'] if b['discount'] is not None else 0
        expect = rate_now * nights * b['rooms']
        if disc:
            expect = int(round(expect * (1 - disc / 100.0)))
        if expect != b['amount']:
            return None, '订单金额已变动，请返回订单页确认后再支付。'
        if amount_posted is not None and str(amount_posted).strip() != '':
            try:
                posted = int(str(amount_posted).strip())
            except ValueError:
                return None, '支付金额格式不正确。'
            if posted != expect:
                return None, '支付金额与应付金额不一致（ERR-PAY-001）。'
        key = 'BK%d-ROOM' % bid
        old = c.execute('SELECT * FROM payment WHERE idempotency_key=?', (key,)).fetchone()
        if old:
            return old['txn_id'], None
        txn = 'TXN' + secrets.token_hex(6).upper()
        now = datetime.now().isoformat(timespec='seconds')
        c.execute('INSERT INTO payment(booking_id,kind,amount,status,txn_id,idempotency_key,created_at,method) '
                  'VALUES(?,?,?,?,?,?,?,?)', (bid, 'ROOM', b['amount'], 'PAID', txn, key, now, method))
        moved = c.execute("UPDATE booking SET status='PAID', paid_at=?, expires_at=NULL "
                          "WHERE id=? AND status='PENDING'", (now, bid))
        if moved.rowcount == 0:
            c.rollback(); return None, '订单状态已变化，请刷新后再试。'
        c.execute('INSERT INTO booking_event(booking_id,from_status,to_status,actor,at) VALUES(?,?,?,?,?)',
                  (bid, 'PENDING', 'PAID', 'guest', now))
        c.execute("UPDATE booking SET status='CONFIRMED', confirmed_at=? WHERE id=?", (now, bid))
        c.execute('INSERT INTO booking_event(booking_id,from_status,to_status,actor,at) VALUES(?,?,?,?,?)',
                  (bid, 'PAID', 'CONFIRMED', 'system', now))
        c.execute("UPDATE room_inventory SET status='BOOKED' WHERE id IN "
                  "(SELECT inventory_id FROM booking_item WHERE booking_id=?)", (bid,))
        # 到店提醒：入住当天 14:00 前 24 小时（SRS FR-BKG-002）
        checkin_dt = datetime.fromisoformat(b['check_in']).replace(hour=14, minute=0)
        send = checkin_dt - timedelta(hours=24)
        c.execute('INSERT OR REPLACE INTO reminder_job(booking_id,send_at,state) VALUES(?,?,?)',
                  (bid, send.isoformat(timespec='minutes'), 'QUEUED'))
        c.commit()
        return txn, None
    except Exception as e:
        c.rollback()
        return None, '支付失败：%s' % e
    finally:
        c.close()


def cancel_booking(uid, bid):
    c = db()
    try:
        c.execute('BEGIN IMMEDIATE')
        b = c.execute('SELECT * FROM booking WHERE id=? AND user_id=?', (bid, uid)).fetchone()
        if not b:
            c.rollback(); return False, '订单不存在。'
        if b['status'] not in ('PENDING', 'CONFIRMED'):
            c.rollback(); return False, '这个状态不能取消。'
        if b['check_in'] <= date.today().isoformat(): return False, '入住当天及以后不能在线取消。'
        now = datetime.now().isoformat(timespec='seconds')
        go = c.execute("UPDATE booking SET status='CANCELLED', cancel_reason=? "
                       "WHERE id=? AND status IN ('PENDING','CONFIRMED')", ('客人自助取消', bid))
        if go.rowcount == 0:
            c.rollback(); return False, '这个状态不能取消。'
        c.execute("UPDATE room_inventory SET status='AVAILABLE' WHERE id IN "
                  "(SELECT inventory_id FROM booking_item WHERE booking_id=?)", (bid,))
        # 释放出来的房晚必须解除与原订单的绑定，否则唯一键会让它永远无法再被预订
        c.execute('DELETE FROM booking_item WHERE booking_id=?', (bid,))
        c.execute('DELETE FROM reminder_job WHERE booking_id=?', (bid,))
        # 退款：写一条负数支付记录，账目可直接相加为 0（幂等键防重复）
        paid = c.execute("SELECT COALESCE(SUM(amount),0) s FROM payment WHERE booking_id=? AND status='PAID' "
                         "AND kind='ROOM'", (bid,)).fetchone()['s']
        if paid:
            c.execute("INSERT OR IGNORE INTO payment(booking_id,kind,amount,status,txn_id,idempotency_key,created_at,method) "
                      "VALUES(?,?,?,?,?,?,?,?)",
                      (bid, 'REFUND', -paid, 'REFUNDED', 'RFD%d' % bid,
                       'BK%d-REFUND' % bid, now, 'ORIGINAL'))
        try:
            c.execute('INSERT INTO booking_event(booking_id,from_status,to_status,actor,at) VALUES(?,?,?,?,?)',
                      (bid, b['status'], 'CANCELLED', 'guest', now))
        except Exception:
            pass
        c.commit()
        notify_waitlist(b['type_id'], b['check_in'], b['check_out'])
        return True, None
    finally:
        c.close()


def release_expired():
    """超过 10 分钟未付款：置 EXPIRED 并释放库存。整段在一个写事务里，且用条件更新保证只执行一次。"""
    c = db()
    now = datetime.now().isoformat(timespec='seconds')
    released = []
    try:
        c.execute('BEGIN IMMEDIATE')
        rows = c.execute("SELECT id FROM booking WHERE status='PENDING' AND expires_at IS NOT NULL AND expires_at<=?",
                         (now,)).fetchall()
        for r in rows:
            moved = c.execute("UPDATE booking SET status='EXPIRED', cancel_reason='超时未支付' "
                              "WHERE id=? AND status='PENDING'", (r['id'],))
            if moved.rowcount == 0:
                continue
            c.execute("UPDATE room_inventory SET status='AVAILABLE' WHERE id IN "
                      "(SELECT inventory_id FROM booking_item WHERE booking_id=?)", (r['id'],))
            c.execute('DELETE FROM booking_item WHERE booking_id=?', (r['id'],))
            c.execute('INSERT INTO booking_event(booking_id,from_status,to_status,actor,at) VALUES(?,?,?,?,?)',
                      (r['id'], 'PENDING', 'EXPIRED', 'system', now))
            info = c.execute('SELECT type_id, check_in, check_out FROM booking WHERE id=?', (r['id'],)).fetchone()
            released.append((info['type_id'], info['check_in'], info['check_out']))
        c.commit()
    except Exception:
        c.rollback()
    finally:
        c.close()
    for tid, f, t in released:
        notify_waitlist(tid, f, t)
    return len(released)


def notify_waitlist(type_id, from_date, to_date):
    """房晚重新可售时，把同房型、日期有重叠的候补置为「已通知」。"""
    if not type_id:
        return 0
    c = db()
    try:
        now = datetime.now().isoformat(timespec='seconds')
        rows = c.execute("SELECT id FROM waitlist WHERE type_id=? AND state='WAITING' "
                         "AND from_date<? AND to_date>?", (type_id, to_date, from_date)).fetchall()
        for r in rows:
            c.execute("UPDATE waitlist SET state='NOTIFIED', notified=1, notified_at=? WHERE id=?",
                      (now, r['id']))
        if rows:
            c.commit()
        return len(rows)
    finally:
        c.close()


def expire_waitlist():
    """出发日期已过的候补归档，避免队列里堆历史。"""
    c = db()
    try:
        n = c.execute("UPDATE waitlist SET state='EXPIRED' "
                      "WHERE state IN ('WAITING','NOTIFIED') AND to_date<?",
                      (date.today().isoformat(),)).rowcount
        c.commit()
    finally:
        c.close()
    return n


def run_reminders():
    """发送到店提醒。REMINDER_FAIL=1 时模拟通道故障，用于演示重试与告警。"""
    fail = os.environ.get('REMINDER_FAIL') == '1'
    c = db()
    rows = c.execute("SELECT * FROM reminder_job WHERE state='QUEUED' AND send_at<=?",
                     (datetime.now().isoformat(timespec='minutes'),)).fetchall()
    for r in rows:
        if fail:
            n = (r['retries'] or 0) + 1
            state = 'FAILED' if n >= 3 else 'QUEUED'
            c.execute('UPDATE reminder_job SET retries=?, state=? WHERE id=?', (n, state, r['id']))
            if state == 'FAILED':
                c.execute('INSERT INTO access_log(actor_id,target_type,target_id,field,purpose,at) '
                          'VALUES(?,?,?,?,?,?)',
                          (0, 'reminder', r['booking_id'], 'reminder_alert',
                           '连续三次发送失败，需人工电话联系', datetime.now().isoformat(timespec='seconds')))
        else:
            c.execute("UPDATE reminder_job SET state='SENT', retries=0 WHERE id=?", (r['id'],))
    c.commit(); c.close()
    return len(rows)


# ------------------------------------------------------------------ shells
CSS = '<link rel="stylesheet" href="/static/app.css?v=20261209h"><script src="/static/app.js?v=20261209h" defer></script>'


SESSION_TTL = 30 * 60


def session_drop_user(uid):
    """吊销某个账号的所有会话（重新登录、登出、停用时调用）。"""
    for sid, rec in list(SESSIONS.items()):
        if rec[0] == uid:
            SESSIONS.pop(sid, None)


def cookie_user(handler):
    sid = handler.cookies.get('sid')
    rec = SESSIONS.get(sid)
    if not rec: return None
    uid, seen = rec
    import time as _t
    if _t.time() - seen > SESSION_TTL:
        SESSIONS.pop(sid, None)
        return None
    SESSIONS[sid] = (uid, _t.time())
    c = db(); u = c.execute('SELECT * FROM users WHERE id=?', (uid,)).fetchone(); c.close()
    # 停用账号立刻失效：不等会话过期，也不要求对方先退出
    if u and (u['status'] or 'ACTIVE') != 'ACTIVE':
        SESSIONS.pop(sid, None)
        return None
    return u


def guest_shell(handler, title, body, active=''):
    u = cookie_user(handler)
    if u and u['role'] != 'GUEST':
        handler.redirect(f'/console/{u["role"].lower()}')
        return ''
    nav = [('/', '首页', 'home'), ('/my', '我的行程', 'my'),
           ('/facilities', '设施', 'fac'), ('/faq', '常见问题', 'faq'),
           ('/member', '会员', 'member'), ('/feedback', '意见反馈', 'feedback')]
    links = ''.join(f'<a href="{h}" class="{"active" if active==k else ""}"'
        + (' aria-current="page"' if active==k else '') + f'>{t}</a>' for h, t, k in nav)
    if u:
        right = (f'<div class="user-menu"><span class="avatar">{escape(u["name"][:1])}</span>'
                 f'<span class="muted">{escape(u["name"])}</span>'
                 f'<form method="post" action="/logout" style="margin:0">'
                 f'<button class="btn btn-ghost btn-sm">退出</button></form></div>')
    else:
        right = '<a href="/login" class="btn btn-ghost btn-sm">登录</a>'
    return f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>{escape(title)} · 湖畔度假村</title>{CSS}</head><body>
<header class="site-header"><div class="hwrap wrap">
  <a class="brand" href="/"><b>湖畔度假村</b><span>Holiday Resort</span></a>
  <nav class="site-nav" aria-label="主导航">{links}</nav>{right}
</div></header><main id="main">{body}</main>
<footer class="site-footer"><div class="wrap">
  <div><b>湖畔度假村</b>
    <div class="muted">湖景路 88 号 · 距高铁站 12 分钟车程</div>
    <div class="muted">客服 400-000-0000（8:00–22:00）</div></div>
  <div><b>了解</b>
    <div><a href="/facilities">设施与服务</a></div>
    <div><a href="/location">位置与交通</a></div>
    <div><a href="/policy">入住与取消政策</a></div>
    <div><a href="/privacy">隐私说明</a></div></div>
  <div><b>帮助</b>
    <div><a href="/faq">常见问题</a></div>
    <div><a href="/my">我的行程</a></div>
    <div><a href="/member">会员权益</a></div>
    <div><a href="/feedback">意见反馈</a></div></div>
  <div><b>预订</b>
    <div class="muted">支付宝 / 微信支付</div>
    <div class="muted">入住 14:00 · 退房 12:00</div>
    <div class="muted">© 2026 CS1530 Group 7</div></div>
</div></footer></body></html>'''


SIDE = {
    'FRONT_DESK': [('今日到店', '/console/front_desk', 'arr'),
                   ('今日退房', '/console/front_desk?tab=dep', 'dep'),
                   ('预订管理', '/console/bookings', 'bk'),
                   ('房态日历', '/console/rooms', 'cal'),
                   ('客人资料', '/console/front_desk/guests', 'guests'),
                   ('候补名单', '/console/waitlist', 'wait')],
    'HOUSEKEEPING': [('今日房态', '/console/housekeeping', 'rooms'),
                     ('房态日历', '/console/rooms', 'cal')],
    'MANAGER': [('经营看板', '/console/manager', 'dash'),
                ('预订管理', '/console/bookings', 'bk'),
                ('候补名单', '/console/waitlist', 'wait'),
                ('房态日历', '/console/rooms', 'cal'),
                ('房量管理', '/console/rooms/manage', 'rooms'),
                ('房价管理', '/console/manager/rates', 'rates'),
                ('访问日志', '/console/manager/audit', 'audit'),
                ('提醒任务', '/console/manager/reminders', 'rem'),
                ('客人反馈', '/console/manager/feedback', 'feedback'),
                ('员工账号', '/console/staff', 'staff'),
                ('前台工作台', '/console/front_desk', 'fd')],
}
ROLE_CN = {'FRONT_DESK': '前台', 'HOUSEKEEPING': '客房', 'MANAGER': '经理', 'GUEST': '客人'}


def console_shell(handler, title, body, active=''):
    u = cookie_user(handler)
    if not u or u['role'] == 'GUEST':
        handler.redirect('/login?err=staff')
        return ''
    items = SIDE.get(u['role'], [])
    side = ''.join(f'<a class="side-link {"active" if k==active else ""}" href="{h}">{t}</a>' for t, h, k in items)
    return f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>{escape(title)} · 员工控制台</title>{CSS}</head><body class="console-body">
<header class="site-header console-header"><div class="hwrap wrap">
  <a class="brand" href="/console/{u["role"].lower()}"><b>湖畔度假村</b><span>员工控制台</span></a>
  <div class="console-top">
    <span class="console-role">{ROLE_CN[u["role"]]} · {escape(u["name"])}</span>
    <form method="post" action="/logout" style="margin:0"><button class="btn btn-ghost btn-sm">退出</button></form>
  </div>
</div></header>
<div class="console"><aside class="console-side"><div class="side-title">工作台</div>{side}
  <form method="post" action="/logout" class="side-logout" style="margin:0">
    <button class="btn btn-ghost btn-sm">退出登录</button></form></aside>
<main id="main" class="console-main">{body}</main></div></body></html>'''


def error_page(title, text, href='/', label='回到首页'):
    """404 / 400 / 405 / 500 共用：带品牌头尾的一页说明。"""
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>' + escape(title) + ' · 湖畔度假村</title>' + CSS + '</head>'
            '<body class="guest"><header class="site-header"><div class="hwrap wrap">'
            '<a class="brand" href="/"><b>湖畔度假村</b><span>HOLIDAY RESORT</span></a>'
            '<nav class="site-nav"><a href="/">首页</a><a href="/my">我的行程</a>'
            '<a href="/faq">常见问题</a></nav></div></header>'
            '<main id="main"><div class="wrap error-page"><p class="micro">'
            'HOLIDAY RESORT</p><h1>' + escape(title) + '</h1>'
            '<p class="muted">' + escape(text) + '</p>'
            '<p><a class="btn btn-primary" href="' + href + '">' + escape(label) + '</a>'
            '<a class="btn btn-ghost" href="/faq">看看常见问题</a></p></div></main>'
            '<footer class="site-footer"><div class="wrap"><div><b>湖畔度假村</b>'
            '<div class="muted">湖景路 88 号 · 客服 400-000-0000（8:00–22:00）</div></div></div>'
            '</footer></body></html>')


def alert(kind, text):
    return f'<div class="alert alert-{kind}">{text}</div>' if text else ''


def pill(status):
    return f'<span class="pill {STATUS_PILL.get(status,"pill-muted")}">{STATUS_CN.get(status,status)}</span>'


# ------------------------------------------------------------------ guest pages

# ------------------------------------------------------------------ feedback -> hotel e-mail
FEEDBACK_TOPICS = ('建议', '投诉', '咨询', '其他')
FEEDBACK_MAIL_CN = {'SENT': '已发送', 'FAILED': '发送失败', 'NOT_CONFIGURED': '邮件未配置', 'PENDING': '发送中'}


SMTP_PRESETS = {
    'qq.com': ('smtp.qq.com', 465, 'ssl'),
    'foxmail.com': ('smtp.qq.com', 465, 'ssl'),
    '163.com': ('smtp.163.com', 465, 'ssl'),
    '126.com': ('smtp.126.com', 465, 'ssl'),
    'gmail.com': ('smtp.gmail.com', 587, 'starttls'),
    'outlook.com': ('smtp.office365.com', 587, 'starttls'),
    'hotmail.com': ('smtp.office365.com', 587, 'starttls'),
    'live.com': ('smtp.office365.com', 587, 'starttls'),
    'sina.com': ('smtp.sina.com', 465, 'ssl'),
}


def smtp_settings():
    user = (os.environ.get('SMTP_USER') or '').strip()
    host = (os.environ.get('SMTP_HOST') or '').strip()
    port_raw = (os.environ.get('SMTP_PORT') or '').strip()
    domain = user.rsplit('@', 1)[-1].lower() if '@' in user else ''
    preset = SMTP_PRESETS.get(domain)
    if not host and preset:
        host = preset[0]
    if port_raw:
        try:
            port = int(port_raw)
        except ValueError:
            port = 465
    else:
        port = preset[1] if preset else 465
    pwd = os.environ.get('SMTP_PASS') or ''
    sender = (os.environ.get('SMTP_FROM') or user).strip()
    hotel = (os.environ.get('HOTEL_EMAIL') or user).strip()
    security = (os.environ.get('SMTP_SECURITY') or '').strip().lower()
    if not security:
        if preset and not port_raw:
            security = preset[2]
        else:
            security = 'ssl' if port == 465 else ('starttls' if port in (587, 25) else 'none')
    return {'host': host, 'port': port, 'user': user, 'password': pwd,
            'sender': sender, 'hotel': hotel, 'security': security}


def smtp_configured():
    c = smtp_settings()
    return bool(c['host'] and c['sender'] and c['hotel'] and (not c['user'] or c['password']))


def _one_line(v, limit=80):
    return re.sub(r'[\r\n\t]+', ' ', str(v or '')).strip()[:limit]


def send_feedback_mail(fid, name, email, topic, order_no, message, created_at):
    """Send one feedback message from the feedback mailbox to the hotel mailbox."""
    cfg = smtp_settings()
    if not smtp_configured():
        return False, 'SMTP 未配置：请在 .env 填写 SMTP_HOST / SMTP_USER / SMTP_PASS / HOTEL_EMAIL'
    msg = EmailMessage()
    msg['Subject'] = '[湖畔度假村·客人反馈] %s · %s' % (_one_line(topic, 20), _one_line(name, 40))
    msg['From'] = cfg['sender']
    msg['To'] = cfg['hotel']
    if email and re.match(r'^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$', email):
        msg['Reply-To'] = _one_line(email, 120)
    msg['Date'] = formatdate(localtime=True)
    msg['Message-ID'] = make_msgid(domain='holidayresort.local')
    body = ('湖畔度假村 · 客人反馈 #%s\n'
            '----------------------------------------\n'
            '类型：%s\n姓名：%s\n邮箱：%s\n订单号：%s\n提交时间：%s\n'
            '----------------------------------------\n%s\n'
            '----------------------------------------\n'
            '此邮件由网站反馈表单自动发送；直接回复会发到客人邮箱。\n'
            % (fid, topic, name, email, order_no or '（未填写）', created_at, message))
    msg.set_content(body)
    server = None
    try:
        if cfg['security'] == 'ssl':
            server = smtplib.SMTP_SSL(cfg['host'], cfg['port'], timeout=15)
        else:
            server = smtplib.SMTP(cfg['host'], cfg['port'], timeout=15)
            server.ehlo()
            if cfg['security'] == 'starttls':
                server.starttls()
                server.ehlo()
        if cfg['user']:
            server.login(cfg['user'], cfg['password'])
        server.send_message(msg)
        return True, ''
    except Exception as exc:
        return False, (str(exc) or exc.__class__.__name__)[:240]
    finally:
        try:
            if server:
                server.quit()
        except Exception:
            pass


def page_feedback(handler, q, form=None):
    u = cookie_user(handler)
    def qv(name):
        v = q.get(name)
        return (v[0] if isinstance(v, list) and v else v) or ''
    msg, kind = '', 'warn'
    vals = {'name': (u['name'] if u else ''), 'email': (u['email'] if u else ''),
            'topic': '建议', 'order_no': '', 'message': ''}
    if form:
        vals['name'] = (form.get('name', [''])[0] or '').strip()
        vals['email'] = (form.get('email', [''])[0] or '').strip().lower()
        vals['topic'] = (form.get('topic', [''])[0] or '建议').strip()
        vals['order_no'] = (form.get('order_no', [''])[0] or '').strip()
        vals['message'] = (form.get('message', [''])[0] or '').strip()
        name, email, topic = vals['name'], vals['email'], vals['topic']
        order_no, message = vals['order_no'], vals['message']
        if not name or len(name) > 60:
            msg = '请填写姓名（1–60 字）。'
        elif not re.match(r'^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$', email) or len(email) > 120:
            msg = '请填写有效的邮箱地址，方便酒店回复你。'
        elif topic not in FEEDBACK_TOPICS:
            msg = '请选择反馈类型。'
        elif order_no and not re.match(r'^[A-Za-z0-9#\-]{1,40}$', order_no):
            msg = '订单号只能包含字母、数字、# 或 -。'
        elif len(message) < 5:
            msg = '留言至少写 5 个字，方便我们理解你的问题。'
        elif len(message) > 1500:
            msg = '留言最多 1500 字，请精简后重试。'
        else:
            c = db()
            cutoff = (datetime.now() - timedelta(minutes=10)).isoformat(timespec='seconds')
            cnt = c.execute('SELECT COUNT(*) n FROM feedback WHERE email=? AND created_at>=?',
                            (email, cutoff)).fetchone()['n']
            if cnt >= 5:
                c.close(); msg = '提交过于频繁，请 10 分钟后再试。'
            else:
                now = datetime.now().isoformat(timespec='seconds')
                cur = c.execute('INSERT INTO feedback(user_id,name,email,topic,order_no,message,created_at,mail_status) '
                                'VALUES(?,?,?,?,?,?,?,?)',
                                (u['id'] if u else None, name, email, topic, order_no, message, now, 'PENDING'))
                fid = cur.lastrowid
                c.commit(); c.close()
                ok, err = send_feedback_mail(fid, name, email, topic, order_no, message, now)
                c = db()
                if ok:
                    c.execute("UPDATE feedback SET mail_status='SENT', mail_error='' WHERE id=?", (fid,))
                    status = 'sent'
                elif not smtp_configured():
                    c.execute("UPDATE feedback SET mail_status='NOT_CONFIGURED', mail_error=? WHERE id=?", (err[:240], fid))
                    status = 'saved'
                else:
                    c.execute("UPDATE feedback SET mail_status='FAILED', mail_error=? WHERE id=?", (err[:240], fid))
                    status = 'saved'
                c.commit(); c.close()
                handler.redirect('/feedback?ok=%s&id=%d' % (status, fid))
                return ''
    elif qv('ok') == 'sent':
        msg, kind = '已发送给酒店，感谢你的反馈。我们通常会在 1 个工作日内回复到你的邮箱。', 'ok'
    elif qv('ok') == 'saved':
        msg = '留言已保存到后台，但邮件暂时没有发出；酒店前台会在反馈列表中看到它。'
    opts = ''.join('<option value="%s"%s>%s</option>' % (
        t, ' selected' if vals['topic'] == t else '', t) for t in FEEDBACK_TOPICS)
    cfg = smtp_settings()
    mail_state = ('已连接 SMTP，提交后直接发送到酒店邮箱 %s。' % escape(cfg['hotel'])) if smtp_configured() else \
                 '当前邮件通道尚未配置：留言会保存到后台，配置 SMTP 后可直接发送。'
    body = ('<div class="wrap" style="padding-top:28px;max-width:1080px">'
            '<div class="crumb"><a href="/">首页</a> / <span>意见反馈</span></div>'
            '<style>@media(max-width:820px){.feedback-grid{grid-template-columns:1fr!important}.feedback-head{display:block!important}.feedback-head .muted{margin-top:10px}}</style>'
            '<div class="page-head feedback-head"><h1>给酒店留言</h1>'
            '<p class="muted">建议、投诉或咨询都可以写在这里。提交后会直接发送到酒店邮箱，我们通常会在 1 个工作日内回复。</p></div>'
            + alert(kind, msg) +
            '<div class="split-2 feedback-grid" style="margin-top:24px"><div class="panel">'
            '<form method="post" action="/feedback">'
            '<div class="field"><label for="fb-name">姓名</label>'
            '<input id="fb-name" name="name" maxlength="60" required value="%s"></div>'
            '<div class="field"><label for="fb-email">邮箱</label>'
            '<input id="fb-email" name="email" type="email" maxlength="120" required value="%s">'
            '<p class="muted small">回复会发送到这个邮箱</p></div>'
            '<div class="field"><label for="fb-topic">反馈类型</label>'
            '<select id="fb-topic" name="topic">%s</select></div>'
            '<div class="field"><label for="fb-order">订单号（可选）</label>'
            '<input id="fb-order" name="order_no" maxlength="40" placeholder="例如 13" value="%s"></div>'
            '<div class="field"><label for="fb-msg">留言内容</label>'
            '<textarea id="fb-msg" name="message" rows="7" maxlength="1500" required '
            'placeholder="请写下你的建议、遇到的问题或想咨询的事项（5–1500 字）">%s</textarea></div>'
            '<button class="btn btn-primary btn-block">发送给酒店</button>'
            '</form></div><div>'
            '<div class="panel"><h2 style="margin-top:0">其他联系方式</h2>'
            '<dl class="kv"><dt>客服电话</dt><dd>400-000-0000（8:00–22:00）</dd>'
            '<dt>酒店邮箱</dt><dd>%s</dd>'
            '<dt>地址</dt><dd>湖景路 88 号，湖畔度假村</dd></dl></div>'
            '<div class="panel"><h2>邮件通道</h2><p class="muted">%s</p>'
            '<p class="muted small">提醒：请勿在留言中填写银行卡号、密码等敏感信息。</p></div>'
            '<div class="panel"><h2>隐私说明</h2><p class="muted">你的姓名、邮箱和留言仅用于处理本次反馈；'
            '如需删除，请在留言中说明，或拨打客服电话。详见 <a href="/privacy">隐私说明</a>。</p></div>'
            '</div></div></div>') % (
            escape(vals['name'], quote=True), escape(vals['email'], quote=True), opts,
            escape(vals['order_no'], quote=True), escape(vals['message']),
            escape(cfg['hotel'] or '提交后由酒店前台查收'), mail_state)
    return guest_shell(handler, '意见反馈', body, 'feedback')


def page_manager_feedback(handler, q):
    u = cookie_user(handler)
    if not u or u['role'] != 'MANAGER':
        handler.redirect('/login?err=staff'); return ''
    c = db()
    rows = c.execute('SELECT * FROM feedback ORDER BY id DESC LIMIT 100').fetchall()
    total = c.execute('SELECT COUNT(*) n FROM feedback').fetchone()['n']
    sent = c.execute("SELECT COUNT(*) n FROM feedback WHERE mail_status='SENT'").fetchone()['n']
    open_n = c.execute("SELECT COUNT(*) n FROM feedback WHERE mail_status!='SENT'").fetchone()['n']
    c.close()
    def qv(name):
        v = q.get(name)
        return (v[0] if isinstance(v, list) and v else v) or ''
    msg = ('<div class="alert alert-ok">邮件已重新发送。</div>' if qv('ok') == 'resent' else
           '<div class="alert alert-warn">重新发送失败，请检查 SMTP 配置或稍后再试。</div>' if qv('err') == 'send' else
           '<div class="alert alert-warn">找不到这条反馈。</div>' if qv('err') == 'missing' else '')
    cards = ''
    pill_cls = {'SENT': 'pill-ok', 'FAILED': 'pill-warn', 'NOT_CONFIGURED': 'pill-warn', 'PENDING': 'pill-info'}
    for r in rows:
        status = r['mail_status'] or 'PENDING'
        resend = ''
        if status != 'SENT':
            resend = ('<form method="post" action="/console/manager/feedback/resend/%d" style="margin:8px 0 0">'
                      '<button class="btn btn-ghost btn-sm">重新发送邮件</button></form>') % r['id']
        err = ('<p class="muted small">邮件错误：%s</p>' % escape(r['mail_error'])) if r['mail_error'] else ''
        cards += ('<div class="panel" style="margin-bottom:14px">'
                  '<div style="display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap">'
                  '<div><b>#%d · %s</b> <span class="pill %s">%s</span> '
                  '<span class="muted">%s</span></div>'
                  '<div class="muted">%s · %s</div></div>'
                  '<p style="white-space:pre-wrap;margin:12px 0 6px">%s</p>'
                  '<div class="muted small">订单号：%s</div>%s%s</div>') % (
            r['id'], escape(r['topic'] or '其他'), pill_cls.get(status, 'pill-muted'),
            FEEDBACK_MAIL_CN.get(status, status), escape(r['created_at'] or ''),
            escape(r['name'] or ''), escape(r['email'] or ''), escape(r['message'] or ''),
            escape(r['order_no'] or '（未填写）'), err, resend)
    body = ('<div class="page-head"><div><h1>客人反馈</h1>'
            '<p class="muted">从网站「意见反馈」提交上来的留言；SENT 表示邮件已送达酒店邮箱。</p></div></div>'
            + msg + '<div class="stat-grid">'
            '<div class="stat"><div class="n">%d</div><div class="t">留言总数</div></div>'
            '<div class="stat"><div class="n">%d</div><div class="t">邮件已发送</div></div>'
            '<div class="stat"><div class="n">%d</div><div class="t">待处理 / 未发出</div></div></div>' % (total, sent, open_n)
            + (cards or '<div class="empty">还没有客人反馈</div>'))
    return console_shell(handler, '客人反馈', body, 'feedback')


def page_feedback_resend(handler, fid):
    u = cookie_user(handler)
    if not u or u['role'] != 'MANAGER':
        handler.redirect('/login?err=staff'); return ''
    c = db()
    r = c.execute('SELECT * FROM feedback WHERE id=?', (fid,)).fetchone()
    c.close()
    if not r:
        handler.redirect('/console/manager/feedback?err=missing'); return ''
    ok, err = send_feedback_mail(r['id'], r['name'], r['email'], r['topic'], r['order_no'],
                                 r['message'], r['created_at'])
    c = db()
    if ok:
        c.execute("UPDATE feedback SET mail_status='SENT', mail_error='' WHERE id=?", (fid,))
    else:
        st = 'NOT_CONFIGURED' if not smtp_configured() else 'FAILED'
        c.execute('UPDATE feedback SET mail_status=?, mail_error=? WHERE id=?', (st, err[:240], fid))
    c.commit(); c.close()
    handler.redirect('/console/manager/feedback?ok=resent' if ok else '/console/manager/feedback?err=send')
    return ''


def page_home(handler, q):
    today = date.today().isoformat()
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    err = q.get('err', [''])[0]
    tip = {'price': '房价刚刚有调整，请重新搜索并确认新的总价。',
           'range': '这段时间超出在线可预订范围（最多提前 90 天），请选择更近的日期。',
           'full': '这段时间该房型已经订满，可以换个日期或加入候补。',
           'bad': '预订没有成功，请重新选择日期。',
           'past': '不能预订过去的日期，请重新选择入住日期。',
           'range': '离店日期必须晚于入住日期。'}.get(err, '')
    tip_html = ('<div class="alert alert-warn" style="margin:0 0 16px">%s</div>' % tip) if tip else ''

    # ---- 今日余量与未来 7 天 ----
    cdb = db()
    avail_rows = cdb.execute("""SELECT t.id, t.name, t.nightly_rate, t.capacity, t.description, t.photo,
                                    (SELECT COUNT(*) FROM room_inventory i JOIN room r ON r.id=i.room_id
                                     WHERE r.type_id=t.id AND i.date=? AND i.status='AVAILABLE') AS today_left
                                 FROM room_type t ORDER BY t.id""", (today,)).fetchall()
    week = []
    for k in range(7):
        d = date.today() + timedelta(days=k)
        row = cdb.execute("""SELECT COUNT(*) n, MIN(t.nightly_rate) price
                             FROM room_inventory i JOIN room r ON r.id=i.room_id
                             JOIN room_type t ON t.id=r.type_id
                             WHERE i.date=? AND i.status='AVAILABLE'""", (d.isoformat(),)).fetchone()
        week.append((d, row['n'] or 0, row['price'] or 0))
    cdb.close()

    cards = ''
    for i, r in enumerate(avail_rows, 1):
        pic = photo('room-%d' % i, r['photo'])
        left = r['today_left'] or 0
        stock = ('<span class="badge badge-muted">今天剩 %d 间</span>' % left if 0 < left <= 2
                 else '<span class="badge badge-ok">今天有房</span>' if left > 2
                 else '<span class="badge badge-muted">今天已满</span>')
        cards += ('<a class="listing-card" href="/room/%d">'
                  '<div class="listing-photo"><img src="%s" alt="%s" width="1200" height="800" loading="lazy"></div>'
                  '<div class="listing-body"><div class="listing-title">%s %s</div>'
                  '<div class="listing-meta">%s · 可住 %d 人</div>'
                  '<div class="listing-foot"><span class="price">%s <small>/ 晚</small></span>'
                  '</div></div></a>') % (
                  i, pic, escape(r['name']), escape(r['name']), stock,
                  escape(r['description']), r['capacity'], fmt(r['nightly_rate']))

    week_cells = ''
    for d, n, price in week:
        cls = 'cal-day is-full' if n == 0 else ('cal-day is-few' if n <= 2 else 'cal-day is-available')
        week_cells += ('<a class="%s" href="/search?from=%s&to=%s&rooms=1"><b>%d/%d</b><span>%s</span></a>') % (
            cls, d.isoformat(), (d + timedelta(days=1)).isoformat(), d.month, d.day,
            ('满' if n == 0 else '%d 间' % n))

    exp = ''
    for i, (t, d, svg) in enumerate(EXPERIENCES, 1):
        exp += ('<div class="feature-card"><div class="feature-photo">'
                '<img src="%s" alt="%s" width="1200" height="675" loading="lazy"></div>'
                '<div class="feature-body"><b>%s</b><div class="muted">%s</div></div></div>') % (
                photo(['exp-breakfast', 'exp-pool'][i-1] if i <= 2 else 'exp-%d' % i, svg), escape(t), escape(t), escape(d))

    amen = ''.join('<li>%s</li>' % escape(a) for a in AMENITIES)

    cdb = db()
    rv = cdb.execute('SELECT score, text FROM review WHERE visible=1 ORDER BY id DESC LIMIT 3').fetchall()
    agg = cdb.execute('SELECT COUNT(*) n, AVG(score) s FROM review WHERE visible=1').fetchone()
    cdb.close()
    rev = ''
    for r in rv:
        head, sep, rest = r['text'].partition('：')
        if not sep:
            head, rest = '匿名客人', r['text']
        rev += ('<div class="review"><div class="review-head"><span class="avatar">%s</span>'
                '<div><b>%s</b></div><span class="review-stars"><b>%d</b> 分'
                '<i aria-hidden="true">%s%s</i></span></div>'
                '<p>%s</p></div>') % (escape(head[:1]), escape(head), r['score'],
                                       '★' * r['score'], '☆' * (5 - r['score']), escape(rest))
    avg = ('%.1f' % (agg['s'] or 0)) if agg['n'] else '—'

    faq3 = ''.join('<details class="faq-item"><summary>%s</summary><p>%s</p></details>' % (
        escape(a), escape(b)) for a, b in FAQ[:3])

    hero_pics = [photo('hero', '/static/img/hero.svg'),
                 photo('room-2', '/static/img/room-deluxe.svg'),
                 photo('exp-pool', '/static/img/exp-pool.svg')]
    hero_attr = '|'.join(hero_pics[1:])
    body = f'''<section class="hero hero-photo" style="background-image:url('{hero_pics[0]}')">
  <div class="hero-slides" data-hero-images="{hero_attr}" aria-hidden="true"></div>
  <div class="wrap hero-inner"><h1>在湖畔，住进一个周末</h1>
  <p class="hero-sub">含早餐 · 入住日前免费取消 · 下单锁房 10 分钟</p></div></section>
<div class="wrap">{tip_html}
  <form class="search-card" method="get" action="/search">
    <div class="field"><label for="q-from">入住</label>
      <input id="q-from" type="date" name="from" value="{today}" min="{today}" required></div>
    <div class="field"><label for="q-to">离店</label>
      <input id="q-to" type="date" name="to" value="{tomorrow}" min="{tomorrow}" required></div>
    <div class="field"><label for="q-rooms">房间数</label>
      <input id="q-rooms" type="number" name="rooms" value="1" min="1" max="5"></div>
    <button class="btn btn-primary">查询空房</button></form></div>

<div class="wrap section">
  <div class="section-head"><h2>房型与今日余量</h2>
    <span class="muted">价格含早餐，入住日前可免费取消</span></div>
  <div class="listing-grid">{cards}</div></div>

<div class="wrap section">
  <div class="section-head"><h2>未来 7 天余量</h2>
    <span class="muted">数字是当天可订房间数，点一天直接查价</span></div>
  <div class="avail-cal">{week_cells}</div></div>

<div class="wrap section">
  <div class="section-head"><h2>住客须知</h2></div>
  <div class="facts-strip">
    <div><b>14:00</b><span>入住</span></div>
    <div><b>12:00</b><span>退房</span></div>
    <div><b>入住日前</b><span>免费取消</span></div>
    <div><b>10 分钟</b><span>下单锁房</span></div>
    <div><b>¥0</b><span>停车费</span></div>
  </div></div>

<div class="wrap section">
  <div class="section-head"><h2>含什么 · 不含什么</h2>
    <span class="muted">价格里已经包含的项目</span></div>
  <div class="split-2">
    <div class="panel"><h3 class="mini-head ok">已包含</h3><ul class="amenities">
      <li>早餐（按房型 2–4 人，7:00–10:30）</li><li>税费与服务费</li><li>独立卫浴、空调与地暖</li>
      <li>免费 Wi-Fi、免费停车</li><li>泳池与健身房</li></ul></div>
    <div class="panel"><h3 class="mini-head">需另付</h3><dl class="kv">
      <dt>家庭套房第 3、4 位早餐</dt><dd>68 元 / 位</dd>
      <dt>接送站（单程）</dt><dd>80 元 / 次</dd>
      <dt>洗衣与熨烫</dt><dd>按件计价</dd>
      <dt>加成人床</dt><dd>150 元 / 晚</dd>
      <dt>婴儿床</dt><dd>免费，需提前一天</dd></dl></div></div></div>

<div class="wrap section">
  <div class="section-head"><h2>入住与取消要点</h2>
    <span class="muted"><a href="/policy">完整政策</a></span></div>
  <div class="panel"><dl class="kv kv-2">
    <dt>入住 / 退房</dt><dd>14:00 之后 / 12:00 之前</dd>
    <dt>取消</dt><dd>入住日之前可自助取消，房费全额退回</dd>
    <dt>退款到账</dt><dd>支付宝 / 微信 1–3 个工作日</dd>
    <dt>锁房时间</dt><dd>下单后 10 分钟未付款自动释放</dd></dl></div></div>

<div class="wrap section">
  <div class="section-head"><h2>能做什么 · 房间设施</h2></div>
  <div class="split-compact">
    <div class="feature-grid">{exp}</div>
    <div class="panel"><ul class="amenities two-col">{amen}</ul></div></div></div>

<div class="wrap section">
  <div class="section-head"><h2>怎么来</h2><span class="muted"><a href="/location">位置与交通</a></span></div>
  <div class="panel"><dl class="kv">
    <dt>地址</dt><dd>湖景路 88 号（沪昆高速湖出口 3 公里）</dd>
    <dt>高铁站</dt><dd>12 分钟车程，可预约接送 80 元/次</dd>
    <dt>停车</dt><dd>院内免费，不预留车位</dd></dl></div></div>

<div class="wrap section">
  <div class="section-head"><h2>客人怎么说</h2>
    <span class="muted">平均 {avg} 分 · 共 {agg['n']} 条评价</span></div>
  <div class="review-grid">{rev}</div></div>

<div class="wrap section">
  <div class="section-head"><h2>常见问题</h2><span class="muted"><a href="/faq">全部问题</a></span></div>
  <div class="panel faq">{faq3}</div></div>
'''
    return guest_shell(handler, '首页', body, 'home')


def page_room(handler, tid):
    c = db()
    tp = c.execute('SELECT * FROM room_type WHERE id=?', (tid,)).fetchone()
    c.close()
    if not tp:
        return guest_shell(handler, '房型', '<div class="wrap"><div class="alert alert-warn">房型不存在。</div></div>')
    today = date.today().isoformat()
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    amen = ''.join(f'<li>{escape(a)}</li>' for a in AMENITIES)
    cdb = db()
    inv = cdb.execute('''SELECT i.date, COUNT(*) n FROM room_inventory i
        JOIN room r ON r.id=i.room_id
        WHERE r.type_id=? AND i.status='AVAILABLE' AND i.date>=? AND i.date<?
        GROUP BY i.date''', (tid, today, (date.today() + timedelta(days=30)).isoformat())).fetchall()
    cdb.close()
    have = {r['date']: r['n'] for r in inv}
    cal = ''
    for k in range(28):
        d = date.today() + timedelta(days=k)
        n = have.get(d.isoformat(), 0)
        cls = 'is-full' if n == 0 else ('is-few' if n <= 1 else 'is-available')
        nxt = (d + timedelta(days=1)).isoformat()
        cal += ('<a class="cal-day ' + cls + '" href="/search?from=' + d.isoformat() +
                '&to=' + nxt + '&rooms=1"><b>' + str(d.day) + '</b><span>' +
                (('%d月' % d.month) if d.day == 1 else ('满' if n == 0 else str(n))) + '</span></a>')
    main_pic = photo('room-%d' % tid, tp['photo'])
    hero_pic = photo('hero', '/static/img/hero.svg')
    bf_pic = photo('exp-breakfast', '/static/img/exp-breakfast.svg')
    pool_pic = photo('exp-pool', '/static/img/exp-pool.svg')
    others = ''
    for i, (n, cap, rate, desc, svg) in enumerate(ROOM_TYPES, 1):
        if i == tid: continue
        others += f'''<a class="listing-card" href="/room/{i}">
  <div class="listing-photo"><img src="{photo('room-%d' % i, svg)}" alt="{escape(n)}" loading="lazy"></div>
  <div class="listing-body"><div class="listing-title">{escape(n)}</div>
  <div class="listing-meta">{escape(desc)}</div>
  <div class="listing-foot"><span class="price">{fmt(rate)} <small>/ 晚</small></span></div></div></a>'''
    body = f'''<div class="wrap" style="padding-top:24px">
  <div class="crumb"><a href="/">首页</a> / <span>{escape(tp["name"])}</span></div>
  <div class="gallery">
    <div class="gallery-main"><img src="{main_pic}" alt="{escape(tp["name"])}"></div>
    <div class="gallery-side">
      <div><img src="{hero_pic}" alt="湖景"></div>
      <div><img src="{bf_pic}" alt="早餐"></div>
    </div>
  </div>
  <div class="gallery-thumbs">
    <img src="{main_pic}" data-full="{main_pic}" alt="房间">
    <img src="{hero_pic}" data-full="{hero_pic}" alt="湖景">
    <img src="{bf_pic}" data-full="{bf_pic}" alt="早餐">
    <img src="{pool_pic}" data-full="{pool_pic}" alt="泳池">
  </div>
  <div class="detail-grid">
    <div>
      <h1>{escape(tp["name"])}</h1>
      <p class="muted">可住 {tp["capacity"]} 人 · {escape(tp["description"])}</p>
      <div class="divider"></div>
      <h2>设施</h2><ul class="amenities">{amen}</ul>
      <h2>未来 4 周可订情况</h2>
      <div class="avail-cal">{cal}</div>
      <p class="muted small">数字是当天可订房间数，「满」表示当天已订完；点一天直接查价。</p>
      <div class="divider"></div>
      <h2>入住须知</h2>
      <ul class="rules"><li>入住 14:00 之后，退房 12:00 之前</li>
        <li>入住日之前可在「我的行程」自助取消，房费原路退回；当天及以后请联系前台</li>
        <li>未付款订单 10 分钟后自动释放房间</li>
        <li>禁止吸烟，不可携带宠物</li></ul>
    </div>
    <aside class="book-box">
      <div class="book-price">{fmt(tp["nightly_rate"])} <small>/ 晚</small></div>
      <form method="get" action="/search">
        <div class="field"><label for="b-from">入住</label>
          <input id="b-from" type="date" name="from" value="{today}" min="{today}" required></div>
        <div class="field"><label for="b-to">离店</label>
          <input id="b-to" type="date" name="to" value="{tomorrow}" min="{tomorrow}" required></div>
        <div class="field"><label for="b-rooms">房间数</label>
          <input id="b-rooms" type="number" name="rooms" value="1" min="1" max="5"></div>
        <button class="btn btn-primary btn-block">查看这段时间的价格</button>
      </form>
      <p class="muted small">现在不会扣款，下一步才确认。</p>
      <ul class="book-trust"><li>入住日之前可自助免费取消</li><li>价格已含税与服务费</li></ul>
    </aside>
  </div>
  <div class="sticky-bar"><div class="sticky-inner"><div><b>{fmt(tp["nightly_rate"])}</b> <span class="muted">/ 晚</span></div>
    <form method="get" action="/search"><input type="hidden" name="from" value="{today}">
    <input type="hidden" name="to" value="{tomorrow}"><input type="hidden" name="rooms" value="1">
    <button class="btn btn-primary">查看价格</button></form></div></div>
  <div class="section"><div class="section-head"><h2>其他房型</h2></div>
  <div class="listing-grid two-up">{others}</div></div>
</div>'''
    return guest_shell(handler, tp['name'], body, 'home')


def page_search(handler, q):
    f = q.get('from', [''])[0]; t = q.get('to', [''])[0]
    try:
        want = int(q.get('rooms', ['1'])[0] or 1)
    except ValueError:
        want = 1
    want = max(1, min(5, want))
    cap_min = int(q.get('cap', ['0'])[0] or 0)
    if not f or not t or nights_between(f, t) <= 0:
        handler.redirect('/?err=range'); return ''
    if date.fromisoformat(f) < date.today():
        handler.redirect('/?err=past'); return ''
    res, nights = search_rooms(f, t, want)
    u = cookie_user(handler)
    cards = ''
    for r in res:
        tp = r['tp']; price = r['total']; badge = ''
        if cap_min and tp['capacity'] < cap_min:
            continue
        if u and is_active_member(u):
            price = int(round(price * (1 - MEMBER_DISCOUNT))); badge = '<span class="badge badge-ok">会员 9 折</span>'
        if r['avail'] >= want:
            action = f'''<form method="post" action="/book"><input type="hidden" name="type" value="{tp["id"]}">
<input type="hidden" name="from" value="{f}"><input type="hidden" name="to" value="{t}">
<input type="hidden" name="rooms" value="{want}">
<input type="hidden" name="amount" value="{price}"><button class="btn btn-primary btn-sm">预订</button></form>'''
        else:
            action = ('<form method="post" action="/waitlist" style="margin:0">'
                      '<input type="hidden" name="type" value="%s">'
                      '<input type="hidden" name="from" value="%s">'
                      '<input type="hidden" name="to" value="%s">'
                      '<button class="btn btn-ghost btn-sm">加入候补</button></form>'
                      '<span class="muted" style="margin-left:8px">已订满</span>') % (
                      tp['id'], f, t)
        cards += f'''<div class="listing-card" data-price="{price}" data-cap="{tp["capacity"]}"><a href="/room/{tp["id"]}"><div class="listing-photo">
  <img src="{photo('room-%d' % tp['id'], tp['photo'] or '/static/img/room-standard.svg')}"
      alt="{escape(tp['name'])}" width="1200" height="800" loading="lazy"></div></a>
  <div class="listing-body"><div class="listing-title"><a href="/room/{tp["id"]}">{escape(tp["name"])}</a> {badge}</div>
    <div class="listing-meta">{escape(tp["description"])}</div>
    <div class="listing-meta">剩 {r["avail"]} 间 · {nights} 晚 × {want} 间</div>
    <div class="listing-foot"><span class="price">{fmt(price)} <small>总价</small></span>{action}</div></div></div>'''
    base_q = '?from=%s&to=%s&rooms=%d' % (f, t, want)
    chips = ('<a class="chip %s" href="%s">全部房型</a>'
             '<a class="chip %s" href="%s&cap=2">适合 2 人</a>'
             '<a class="chip %s" href="%s&cap=4">适合 4 人</a>') % (
             'active' if not cap_min else '', base_q,
             'active' if cap_min == 2 else '', base_q,
             'active' if cap_min == 4 else '', base_q)
    any_avail = any(r['avail'] >= want and (not cap_min or r['tp']['capacity'] >= cap_min) for r in res)
    sold_out = ('' if any_avail else
                '<div class="alert alert-warn">这段时间全部房型都已订满。可以换个日期，'
                '或在下方点“加入候补”，有房间释放我们会通知你。</div>')
    shown = len([r for r in res if not cap_min or r['tp']['capacity'] >= cap_min])
    horizon = max_inventory_date()
    out_of_range = bool(horizon) and t > horizon
    empty = ('<div class="empty">这段时间没有符合条件的房型<br>'
             '<span class="muted">换个人数或日期试试，或联系客服 400-000-0000</span><br>'
             '<a class="btn btn-ghost" href="/" style="margin-top:16px">重新搜索</a></div>')
    body = f'''<div class="wrap" style="padding-top:28px">
  <div class="page-head"><div><h1>可订房型</h1>
    <p class="muted">{cn_date(f)} → {cn_date(t)} · {nights} 晚 · {want} 间 · 共 {shown} 种房型</p></div>
    <div class="row"><label class="sort-label">排序
      <select id="sort-select"><option value="default">默认</option>
      <option value="price-asc">价格从低到高</option>
      <option value="price-desc">价格从高到低</option>
      <option value="capacity">可住人数</option></select></label>
    <a class="btn btn-ghost" href="/">修改搜索</a></div></div>
  <div class="chips">{chips}</div>
  {('<div class="alert alert-warn">这段时间超出在线可预订范围（最多提前 90 天），请选择更近的日期。</div>') if out_of_range else ''}
  {'' if out_of_range else sold_out}
  <div class="listing-grid" data-sortable style="margin-top:16px">{cards or empty}</div></div>'''
    return guest_shell(handler, '搜索结果', body, 'home')


def page_book(handler, form):
    u = cookie_user(handler)
    if not u or u['role'] != 'GUEST':
        handler.redirect('/login'); return ''
    try:
        type_id = int(form['type'][0]); f = form['from'][0]; t = form['to'][0]; rooms = int(form['rooms'][0])
    except (KeyError, ValueError, IndexError):
        handler.redirect('/?err=bad'); return ''
    bid, err = create_booking(u['id'], type_id, f, t, rooms, form.get('amount', [''])[0] if 'amount' in form else '')
    if not err:
        handler.redirect(f'/pay/{bid}'); return ''
    code = 'full' if '满' in (err or '') else ('price' if '价格' in (err or '') else 'bad')
    handler.redirect('/?err=' + code); return ''
    return ''


def page_pay(handler, bid, q=None):
    q = q or {}
    u = cookie_user(handler)
    if not u or u['role'] != 'GUEST':
        handler.redirect('/login'); return ''
    c = db()
    b = c.execute('SELECT * FROM booking WHERE id=? AND user_id=?', (bid, u['id'])).fetchone()
    tp = None
    if b:
        tp = c.execute('SELECT name FROM room_type WHERE id=?', (b['type_id'],)).fetchone()
    c.close()
    if not b:
        return guest_shell(handler, '订单', '<div class="wrap"><div class="alert alert-warn">订单不存在。</div></div>')

    if is_active_member(u):
        gross = int(round(b['amount'] / (1 - MEMBER_DISCOUNT)))
        disc = gross - b['amount']
        lines = ('<ul class="price-lines"><li><span>房费</span><span>%s</span></li>'
                 '<li class="disc"><span>会员 9 折</span><span>-%s</span></li>'
                 '<li><span>税费与服务费</span><span>已包含</span></li>'
                 '<li class="total"><span>应付总额</span><span>%s</span></li></ul>') % (
                 fmt(gross), fmt(disc), fmt(b['amount']))
    else:
        lines = ('<ul class="price-lines"><li><span>房费</span><span>%s</span></li>'
                 '<li><span>税费与服务费</span><span>已包含</span></li>'
                 '<li class="total"><span>应付总额</span><span>%s</span></li></ul>') % (
                 fmt(b['amount']), fmt(b['amount']))

    if b['status'] == 'PENDING':
        left = 10
        if b['expires_at']:
            try:
                left = max(1, int((datetime.fromisoformat(b['expires_at']) - datetime.now()).total_seconds() // 60))
            except ValueError:
                left = 10
        pay_form = f'''<form method="post" action="/pay/{b["id"]}" id="pay-form" data-manual style="margin-top:20px">
      <input type="hidden" name="amount" value="{b['amount']}">
          <div class="pay-methods">
            <label class="pay-method"><input type="radio" name="method" value="ALIPAY" checked>
              <span><b>支付宝</b><small>推荐</small></span></label>
            <label class="pay-method"><input type="radio" name="method" value="WECHAT">
              <span><b>微信支付</b><small>同样支持</small></span></label>
          </div>
          <button type="submit" id="pay-open-qr" class="btn btn-primary btn-block" style="margin-top:16px">确认支付 {fmt(b["amount"])}</button>
          <p class="muted small" style="margin-top:10px">点击后出示付款二维码；请在第 {left} 分钟内完成支付，超时订单将自动取消，房间重新开放预订。</p>
        </form>
        <div style="display:flex;gap:12px;margin-top:10px"><a class="btn btn-ghost" href="/my">稍后再付</a></div>'''
        notice = ''
        qr_modal = f'''<div class="pay-modal" id="pay-qr" hidden>
  <div class="pay-modal-backdrop" data-pay-close></div>
  <div class="pay-modal-card" role="dialog" aria-modal="true" aria-labelledby="pay-qr-title">
    <button type="button" class="pay-modal-x" data-pay-close aria-label="关闭支付二维码">×</button>
    <p class="micro">SCAN TO PAY</p>
    <h2 id="pay-qr-title">扫码支付</h2>
    <div class="pay-qr-amount">{fmt(b["amount"])}</div>
    <p class="muted small" style="margin:0 0 4px">订单 #{b["id"]} · <span id="pay-qr-method">支付宝</span></p>
    <div class="pay-qr-box"><img id="pay-qr-img" src="/static/img/pay-qr-alipay.png" alt="支付二维码" width="240" height="240"></div>
    <p class="muted small" id="pay-qr-hint" style="margin:0 0 16px">请打开支付宝「扫一扫」扫描二维码</p>
    <button type="submit" id="pay-confirm-btn" form="pay-form" class="btn btn-primary btn-block">我已完成付款</button>
    <button type="button" class="btn btn-ghost btn-block" data-pay-close style="margin-top:8px">暂不支付</button>
    <p class="muted small" style="margin:12px 0 0">演示环境 · 模拟支付网关，不会真实扣款</p>
  </div>
</div>'''
    else:
        pay_form = ''
        qr_modal = ''
        notice = ('<div class="alert alert-%s">这笔订单当前状态是「%s」，不需要再支付。'
                  '<a href="/bookings/%d">查看入住凭证</a></div>') % (
                  'ok' if b['status'] in ('CONFIRMED', 'CHECKED_IN', 'COMPLETED') else 'warn',
                  STATUS_CN.get(b['status'], b['status']), b['id'])

    body = f'''<div class="wrap pay-wrap" style="padding-top:28px">
  <ol class="steps"><li class="done">选房</li><li class="done">确认</li><li class="{'now' if b['status']=='PENDING' else 'done'}">支付</li><li class="{'now' if b['status']!='PENDING' else ''}">完成</li></ol>
<div class="page-head bare"><h1>确认并支付</h1><span class="muted">订单号 #{b["id"]}</span></div>
  {notice}
  <div class="panel"><dl class="kv">
    <dt>房型</dt><dd>{escape(tp["name"]) if tp else "房型信息待补充"}</dd>
    <dt>入住 / 离店</dt><dd>{cn_date(b["check_in"])} → {cn_date(b["check_out"])}</dd>
    <dt>房间</dt><dd>{b["rooms"]} 间</dd>
    <dt>状态</dt><dd>{pill(b["status"])}</dd></dl>
    {lines}
    {pay_form}
    <p class="muted small" style="margin-top:16px">支付过程加密传输，本页不会保存你的银行卡信息。
    支付成功后可在「我的行程」查看入住凭证。</p>
  </div></div>{qr_modal}'''
    err_code = (q.get('err') or [''])[0]
    err_text = {
        'amount': '订单金额与应付金额不一致，支付已被阻止。请返回「我的行程」重新确认订单。',
        'method': '只支持支付宝或微信支付，请重新选择支付方式。',
        'status': '这笔订单当前不需要支付（可能已支付、已取消或已超时）。',
        'other': '支付没有完成，请稍后重试或联系前台。',
    }.get(err_code, '')
    if err_text:
        body = ('<div class="wrap pay-wrap" style="padding-top:28px">'
                '<div class="alert alert-warn">' + escape(err_text) + '</div>'
                '<p><a class="btn btn-ghost" href="/my">返回我的行程</a></p></div>')
        return guest_shell(handler, '确认并支付', body)
    return guest_shell(handler, '确认并支付', body)


def page_pay_post(handler, bid, form):
    u = cookie_user(handler)
    if not u or u['role'] != 'GUEST':
        handler.redirect('/login'); return ''
    txn, err = pay_booking(u['id'], bid,
                           (form.get('method', [''])[0] or ''),
                           (form.get('amount', [''])[0] or ''))
    if err:
        if '金额' in err:
            code = 'amount'
        elif '支付宝' in err or '方式' in err:
            code = 'method'
        elif '不需要' in err:
            code = 'status'
        else:
            code = 'other'
        handler.redirect('/pay/%d?err=%s' % (bid, code)); return ''
    body = f'''<div class="wrap" style="padding-top:36px;max-width:680px">
  <div class="alert alert-ok">支付成功 · 交易号 {escape(txn)}</div>
  <div class="panel" style="margin-top:18px"><h2 style="margin-top:0">接下来</h2>
  <p>入住前一天，系统会在「我的行程」里为你生成到店提醒；如需电话确认，请联系前台 400-000-0000。</p>
  <a class="btn btn-primary" href="/my">查看我的行程</a></div></div>'''
    return guest_shell(handler, '支付成功', body)


def page_my(handler, q=None):
    q = q or {}
    u = cookie_user(handler)
    if not u or u['role'] != 'GUEST':
        handler.redirect('/login'); return ''
    expire_waitlist()
    c = db()
    rows = c.execute('''SELECT b.*, t.name AS type_name FROM booking b
        LEFT JOIN room_type t ON t.id=b.type_id WHERE b.user_id=? ORDER BY b.check_in ASC, b.id DESC''', (u['id'],)).fetchall()
    c.close()
    items = ''
    for b in rows:
        can_cancel = b['status'] in ('PENDING', 'CONFIRMED') and b['check_in'] > date.today().isoformat()
        act = ''
        act += f'<a class="btn btn-ghost btn-sm" href="/bookings/{b["id"]}">查看凭证</a>'
        if b['status'] == 'PENDING':
            act += f'<a class="btn btn-primary btn-sm" href="/pay/{b["id"]}">去支付</a>'
        if can_cancel:
            act += (f'<form method="post" action="/cancel/{b["id"]}" style="margin:0" '
                    f'data-confirm="确定取消订单 #{b["id"]}？取消后房间会释放，房费原路退回。">'
                    f'<button class="btn btn-ghost btn-sm">取消订单</button></form>')
        items += f'''<div class="panel" style="margin-bottom:14px">
  <div style="display:flex;justify-content:space-between;gap:16px;flex-wrap:wrap">
    <div><b>订单 #{b["id"]}</b> {pill(b["status"])}
      <div class="muted">{escape(b["type_name"] or "房型待确认")} · {cn_date(b["check_in"])} → {cn_date(b["check_out"])} · {b["rooms"]} 间</div></div>
    <div class="panel-actions"><div class="price">{fmt(b["amount"])}</div>
      <div style="display:flex;gap:8px;margin-top:8px">{act}</div></div></div></div>'''
    def qv(name):
        v = q.get(name)
        return (v[0] if isinstance(v, list) and v else v) or ''
    warn = ('<div class="alert alert-ok">订单已取消，房费已生成退款记录，按原支付渠道 1–3 个工作日到账。</div>'
            if qv('ok') == 'cancelled' else
            '<div class="alert alert-ok">评价已提交，感谢你的入住反馈。</div>'
            if qv('ok') == 'reviewed' else
            '<div class="alert alert-ok">已加入候补名单，有房间释放时我们会通知你。</div>'
            if q.get('waitlisted') else
            '<div class="alert alert-warn">这个房型这段时间还有房，可以直接下单，不必候补。</div>'
            if qv('err') == 'waitlist_free' else
            '<div class="alert alert-warn">候补登记失败，请重新选择日期。</div>'
            if qv('err') == 'waitlist' else
            '<div class="alert alert-warn">只有已完成的订单可以评价，且每单只能评一次。</div>'
            if qv('err') in ('review', 'review_done') else
            '<div class="alert alert-warn">这笔订单当前不能取消（可能已入住，或已过可取消时间）。</div>'
            if qv('err') == 'cancel' else '')

    # 候补：让客人看到自己排的队与是否已释放出房
    wl_rows = []
    c3 = db()
    wl_rows = c3.execute('''SELECT w.*, t.name AS type_name FROM waitlist w
                            LEFT JOIN room_type t ON t.id=w.type_id
                            WHERE w.user_id=? ORDER BY w.id DESC LIMIT 5''', (u['id'],)).fetchall()
    c3.close()
    state_cn = {'WAITING': '排队中', 'NOTIFIED': '有房了，可去预订', 'EXPIRED': '已过期'}
    wl = ''
    for w in wl_rows:
        hint = ('<a class="btn btn-primary btn-sm" href="/search?from=%s&to=%s&rooms=1">去预订</a>'
                % (w['from_date'], w['to_date'])) if (w['state'] or '') == 'NOTIFIED' else ''
        wl += ('<div class="panel" style="margin-bottom:14px"><div style="display:flex;'
               'justify-content:space-between;gap:16px;flex-wrap:wrap"><div>'
               '<b>%s</b> <span class="muted">%s → %s</span>'
               '<div class="muted">%s</div></div><div>%s</div></div></div>') % (
            escape(w['type_name'] or '房型已删'), w['from_date'], w['to_date'],
            state_cn.get(w['state'] or 'WAITING', w['state']), hint)
    reviews = ''
    c2 = db()
    done = c2.execute("SELECT id FROM booking WHERE user_id=? AND status='COMPLETED' ORDER BY id DESC LIMIT 3", (u['id'],)).fetchall()
    c2.close()
    for d in done:
        reviews += ('<div class="panel review-form"><b>评价订单 #%d</b>'
                    '<form method="post" action="/review/%d">'
                    '<div class="field"><label>评分</label><select name="score" aria-label="评分">'
                    '<option value="5">5 分 · 很好</option><option value="4">4 分 · 不错</option>'
                    '<option value="3">3 分 · 一般</option><option value="2">2 分 · 较差</option>'
                    '<option value="1">1 分 · 很差</option></select></div>'
                    '<div class="field"><label>说说你的入住体验</label>'
                    '<input name="text" maxlength="120" aria-label="入住体验" placeholder="例如：阳台直接看湖，早餐很新鲜"></div>'
                    '<button class="btn btn-primary btn-sm">提交评价</button></form></div>') % (d['id'], d['id'])
    body = f'''<div class="wrap" style="padding-top:28px">
  <div class="page-head"><h1>我的行程</h1></div>
  {warn}
  {items or '<div class="empty">还没有订单<br><a class="btn btn-primary" href="/" style="margin-top:16px">去找房间</a></div>'}
  {(('<div class="section-head" style="margin-top:48px"><h2>我的候补</h2></div>' + wl) if wl else '')}
  {reviews}
</div>'''
    return guest_shell(handler, '我的行程', body, 'my')


def page_cancel(handler, bid):
    u = cookie_user(handler)
    if not u or u['role'] != 'GUEST':
        handler.redirect('/login'); return ''
    ok, err = cancel_booking(u['id'], bid)
    if ok:
        log_access(u['id'], 'booking', bid, 'cancel', '客人自助取消')
    handler.redirect('/my?ok=cancelled' if ok else '/my?err=cancel'); return ''


def page_member(handler, q=None):
    q = q or {}
    u = cookie_user(handler)
    if not u or u['role'] != 'GUEST':
        handler.redirect('/login'); return ''
    c = db()
    saved = c.execute("""SELECT COUNT(*) n, COALESCE(SUM(amount),0) s FROM booking
                         WHERE user_id=? AND status IN ('CONFIRMED','CHECKED_IN','COMPLETED')""",
                      (u['id'],)).fetchone()
    c.close()
    gross = int(round(saved['s'] / (1 - MEMBER_DISCOUNT))) if saved['s'] else 0
    saved_amt = gross - saved['s']

    benefit = ('<div class="member-card"><div class="member-card-top">'
               '<span class="member-tag">会员</span><b>%s</b>'
               '<span class="muted">开通于 %s</span></div>'
               '<div class="member-card-body"><div><span class="muted">已为你省下</span>'
               '<div class="member-saved">%s</div></div>'
               '<div><span class="muted">完成订单</span><div class="member-num">%d 笔</div></div>'
               '<div><span class="muted">权益</span><div class="member-num">全房型 9 折</div></div></div>'
               '<p class="muted small">折扣在下单时自动计算，无需出示。会员费 ¥200 不退款。</p></div>') % (
               escape(u['name']), u['fee_paid_at'] or '—', fmt(saved_amt), saved['n'])

    def rows(pairs):
        return '<dl class="kv">' + ''.join('<dt>%s</dt><dd>%s</dd>' % (a, b) for a, b in pairs) + '</dl>'

    pricing_rows = ''.join(
        '<li><span>%s %s / 晚</span><span>会员 %s</span></li>' % (
            escape(n), fmt(rate), fmt(int(round(rate * (1 - MEMBER_DISCOUNT)))))
        for n, cap, rate, desc, pic in ROOM_TYPES)
    pricing = ('<ul class="price-lines">' + pricing_rows +
               '<li class="total"><span>住 6 晚标准房即可省回会费</span><span>省 ¥228 / 6 晚</span></li>'
               '</ul>')

    until = member_until(u['fee_paid_at'])
    active = is_active_member(u)
    if active:
        benefit += '' if not until else ('<p class="muted small">到期日 %s，剩余 %d 天</p>' % (
            until.isoformat(), (until - date.today()).days))
        inner = benefit + (
            '<div class="panel" style="margin-top:16px"><h2 style="margin-top:0">你的权益</h2>'
            '<ul class="amenities two-col"><li>全房型 9 折，下单自动生效</li>'
            '<li>满房可登记候补，房间释放优先联系</li><li>会员价在所有日期可用</li>'
            '<li>权益仅限本人订单</li></ul>'
            '<p class="muted small">会员费一经支付不退款；如需发票，退房时在前台登记。</p></div>'
            '<div class="panel" style="margin-top:16px"><h2 style="margin-top:0">会员价对照</h2>'
            + pricing + '</div>'
            '<div style="display:flex;gap:12px;margin-top:18px">'
            '<a class="btn btn-primary" href="/">去预订</a>'
            '<a class="btn btn-ghost" href="/my">我的订单</a></div>')
    else:
        if u['is_member']:
            inner = ('<div class="alert alert-warn">你的会员已于 %s 到期，'
                     '折扣已暂停。续费后立即恢复全部权益。</div>' % (until or '—')) + benefit
            inner += ('<div class="member-hero" style="margin-top:16px"><div>'
                      '<h1 style="margin:0 0 6px">续费 ¥200，再享 12 个月 9 折</h1>'
                      '<p class="muted" style="margin:0">续费后从今天起重新计算 12 个月。</p></div>'
                      '<div class="member-cta"><div class="member-price">¥200'
                      '<span class="muted"> / 12 个月</span></div>'
                      '<form method="post" action="/member">'
                      '<button class="btn btn-primary">立即续费</button></form></div></div>')
        else:
            inner = (
            '<div class="member-hero"><div><h1 style="margin:0 0 6px">花 ¥200，全年 9 折</h1>'
            '<p class="muted" style="margin:0">住 6 晚标准房就能省回来，之后每晚都在省。</p></div>'
            '<div class="member-cta"><div class="member-price">¥200<span class="muted"> / 12 个月</span></div>'
            '<form method="post" action="/member">'
            '<button class="btn btn-primary">立即开通</button></form>'
            '<p class="muted small" style="margin:8px 0 0">开通后立即生效，费用不退</p></div></div>'
            '<div class="panel" style="margin-top:18px"><h2 style="margin-top:0">会员价对照</h2>'
            + pricing +
            '<p class="muted small">以标准双床房 ¥380 为例：会员 ¥342，每晚省 ¥38；住 2 晚省 ¥76，'
            '住 6 晚即可省回 ¥200 会费。</p></div>'
            '<div class="panel" style="margin-top:16px"><h2 style="margin-top:0">会员能得到什么</h2>'
            '<ul class="amenities two-col"><li>全房型 9 折，下单自动计算</li>'
            '<li>满房可登记候补，房间释放优先电话联系</li><li>会员价与所有日期通用</li>'
            '<li>权益仅限本人订单，不可转让</li></ul></div>'
            '<div class="panel" style="margin-top:16px"><h2 style="margin-top:0">怎么开通</h2>'
            '<ol class="steps"><li>点「立即开通」，支付 ¥200 会员费</li>'
            '<li>回到首页搜索房型，价格自动显示为会员价</li>'
            '<li>下单时按会员价结算，无需出示任何凭证</li></ol></div>'
            '<div class="panel" style="margin-top:16px"><h2 style="margin-top:0">常见问题</h2>'
            '<details class="faq-item"><summary>会员费可以退吗？</summary>'
            '<p>不可以。会员费一经支付不退款，但折扣在开通后立即生效。</p></details>'
            '<details class="faq-item"><summary>折扣能和其他优惠一起用吗？</summary>'
            '<p>不能叠加。系统按会员价直接结算，不再参与其它促销。</p></details>'
            '<details class="faq-item"><summary>帮朋友订房能用会员价吗？</summary>'
            '<p>可以，只要订单由你本人的账号下单即可。</p></details></div>')

    dup = ('<div class="alert alert-ok">你已经是会员，本次未重复扣费。</div>'
           if q.get('already') else '')
    body = ('<div class="wrap" style="padding-top:28px">'
            '<div class="crumb"><a href="/">首页</a> / <span>会员</span></div>'
            '<div class="page-head"><h1>会员权益</h1></div>' + dup + inner + '</div>')
    return guest_shell(handler, '会员', body, 'member')


def page_member_post(handler):
    u = cookie_user(handler)
    if not u or u['role'] != 'GUEST':
        handler.redirect('/login'); return ''
    if is_active_member(u):
        handler.redirect('/member?already=1'); return ''
    c = db()
    try:
        c.execute('BEGIN IMMEDIATE')
        cutoff = (date.today() - timedelta(days=365)).isoformat()
        today = date.today().isoformat()
        # 只有“还不是会员 / 已过期”才允许扣费；并发时只有一个请求能改到这行（P0 修复）
        cur = c.execute("UPDATE users SET is_member=1, fee_paid_at=? WHERE id=? AND "
                        "(COALESCE(is_member,0)=0 OR fee_paid_at IS NULL OR fee_paid_at<=?)",
                        (today, u['id'], cutoff))
        if cur.rowcount == 0:
            c.rollback()
            handler.redirect('/member?already=1'); return ''
        c.execute('INSERT OR IGNORE INTO payment(booking_id,kind,amount,status,txn_id,idempotency_key,created_at) '
                  'VALUES(?,?,?,?,?,?,?)',
                  (0, 'MEMBERSHIP', MEMBERSHIP_FEE, 'PAID', 'TXN' + secrets.token_hex(6).upper(),
                   'MEM%d-%s' % (u['id'], today), datetime.now().isoformat(timespec='seconds')))
        c.commit()
    except Exception:
        c.rollback()
    finally:
        c.close()
    handler.redirect('/member'); return ''


# ------------------------------------------------------------------ staff pages
def page_frontdesk(handler, q):
    u = cookie_user(handler)
    if not u or u['role'] not in ('FRONT_DESK', 'MANAGER'):
        handler.redirect('/login?err=staff'); return ''
    today = date.today().isoformat()
    c = db()
    arr = c.execute("SELECT b.*, u.name, u.phone, u.email, t.name AS type_name FROM booking b "
                    "JOIN users u ON u.id=b.user_id LEFT JOIN room_type t ON t.id=b.type_id "
                    "WHERE b.check_in=? AND b.status='CONFIRMED' ORDER BY b.id", (today,)).fetchall()
    dep = c.execute("SELECT b.*, u.name FROM booking b JOIN users u ON u.id=b.user_id "
                    "WHERE b.check_out=? AND b.status='CHECKED_IN' ORDER BY b.id", (today,)).fetchall()
    tab = q.get('tab', ['arr'])[0]
    pm_cn = {'ALIPAY': '支付宝', 'WECHAT': '微信支付'}
    trs = ''
    if tab != 'dep':
        for b in arr:
            rnos = [r['room_no'] for r in c.execute(
                "SELECT DISTINCT r.room_no FROM booking_item bi JOIN room_inventory i ON i.id=bi.inventory_id "
                "JOIN room r ON r.id=i.room_id WHERE bi.booking_id=? ORDER BY r.room_no", (b['id'],))]
            pay = c.execute("SELECT status, method, amount FROM payment "
                            "WHERE booking_id=? AND kind='ROOM' ORDER BY id DESC LIMIT 1", (b['id'],)).fetchone()
            if pay and pay['status'] == 'PAID':
                pay_txt = '已支付 %s · %s' % (fmt(pay['amount']), pm_cn.get(pay['method'] or '', '在线支付'))
            else:
                pay_txt = '未支付' if not pay else pay['status']
            nights = nights_between(b['check_in'], b['check_out'])
            attrs = ' '.join('data-%s="%s"' % (k, escape(str(v), quote=True)) for k, v in [
                ('bid', b['id']), ('guest', b['name']), ('phone', mask_phone(b['phone'])),
                ('type', b['type_name'] or '房型待确认'), ('roomnos', '、'.join(rnos) or '待分配'),
                ('dates', '%s → %s' % (b['check_in'], b['check_out'])),
                ('nights', '%d 晚 · %d 间' % (nights, b['rooms'])),
                ('amount', fmt(b['amount'])), ('pay', pay_txt)])
            trs += ('<tr><td>#%d</td><td>%s</td><td>%s → %s</td><td>%d</td><td>%s</td>'
                    '<td><form method="post" action="/console/front_desk/checkin/%d" '
                    'class="checkin-row-form" data-manual %s style="margin:0">'
                    '<button type="submit" class="btn btn-ghost btn-sm">办理入住</button></form></td></tr>') % (
                    b['id'], escape(b['name']), cn_date(b['check_in']), cn_date(b['check_out']),
                    b['rooms'], fmt(b['amount']), b['id'], attrs)
        empty = '今天没有到店记录；有预订后会自动出现在这里。'
    else:
        for b in dep:
            trs += ('<tr><td>#%d</td><td>%s</td><td>%s → %s</td><td>%d</td><td>%s</td>'
                    '<td><form method="post" action="/console/front_desk/checkout/%d" style="margin:0">'
                    '<button class="btn btn-ghost btn-sm">办理退房</button></form></td></tr>') % (
                    b['id'], escape(b['name']), cn_date(b['check_in']), cn_date(b['check_out']),
                    b['rooms'], fmt(b['amount']), b['id'])
        empty = '今天没有退房记录。'
    c.close()
    okmsg = ('<div class="alert alert-ok">%s</div>' % escape(q['ok'][0])) if q.get('ok') else ''
    modal = '''<div class="pay-modal" id="checkin-modal" hidden>
  <div class="pay-modal-backdrop" data-ci-close></div>
  <div class="pay-modal-card confirm-card" role="dialog" aria-modal="true" aria-labelledby="ci-title">
    <button type="button" class="pay-modal-x" data-ci-close aria-label="关闭入住确认">×</button>
    <p class="micro">CHECK-IN CONFIRMATION</p>
    <h2 id="ci-title">办理入住</h2>
    <p class="muted small" style="margin:0 0 4px">订单 <b id="ci-bid">#</b> · 今日到店</p>
    <dl class="ci-kv">
      <dt>客人</dt><dd id="ci-guest"></dd>
      <dt>手机</dt><dd id="ci-phone"></dd>
      <dt>房型</dt><dd id="ci-type"></dd>
      <dt>房号</dt><dd id="ci-room"></dd>
      <dt>入住 / 离店</dt><dd id="ci-dates"></dd>
      <dt>晚数 / 间数</dt><dd id="ci-nights"></dd>
      <dt>金额</dt><dd id="ci-amount"></dd>
      <dt>支付</dt><dd id="ci-pay"></dd>
    </dl>
    <div class="alert alert-warn">请核对客人证件姓名与预订一致；确认后订单将变为「在住」，房间标记为占用，并写入操作日志。</div>
    <label class="ci-ack"><input type="checkbox" id="ci-ack"> 我已核对客人证件，并确认办理入住</label>
    <button type="button" id="ci-confirm" class="btn btn-primary btn-block" disabled>确认办理入住</button>
    <button type="button" class="btn btn-ghost btn-block" data-ci-close style="margin-top:8px">取消，返回列表</button>
  </div>
</div>'''
    body = f'''<div class="page-head"><div><h1>前台工作台</h1><p class="muted">{today}</p></div></div>{okmsg}
<div class="stat-grid">
  <div class="stat"><div class="n">{len(arr)}</div><div class="t">今日到店</div></div>
  <div class="stat"><div class="n">{len(dep)}</div><div class="t">今日退房</div></div></div>
<div class="panel"><div class="tabs" style="margin-bottom:12px">
  <a class="tab {"active" if tab!="dep" else ""}" href="/console/front_desk">今日到店</a>
  <a class="tab {"active" if tab=="dep" else ""}" href="/console/front_desk?tab=dep">今日退房</a></div>
<div class="table-wrap"><table class="table"><thead><tr><th>订单</th><th>客人</th><th>日期</th><th>间数</th><th>金额</th><th>操作</th></tr></thead>
<tbody>{trs or '<tr><td colspan="6" class="empty-cell">' + empty + '</td></tr>'}</tbody></table></div></div>{modal if tab != 'dep' else ''}'''
    return console_shell(handler, '前台工作台', body, 'arr' if tab != 'dep' else 'dep')


def page_checkin(handler, bid):
    u = cookie_user(handler)
    if not u or u['role'] not in ('FRONT_DESK', 'MANAGER'):
        handler.redirect('/login?err=staff'); return ''
    c = db()
    b = c.execute('SELECT status, check_in FROM booking WHERE id=?', (bid,)).fetchone()
    if not b or b['status'] != 'CONFIRMED' or b['check_in'] != date.today().isoformat():
        c.close()
        return console_shell(handler, '入住', '<div class="alert alert-warn">只有已确认、且是今天到店的订单才能办理入住。</div>', 'arr')
    moved = c.execute("UPDATE booking SET status='CHECKED_IN' WHERE id=? AND status='CONFIRMED'", (bid,))
    if moved.rowcount == 0:
        c.close()
        return console_shell(handler, '入住', '<div class="alert alert-warn">这单已经被办理过入住。</div>', 'arr')
    c.execute("UPDATE room_inventory SET status='OCCUPIED' WHERE id IN (SELECT inventory_id FROM booking_item WHERE booking_id=?)", (bid,))
    c.execute('INSERT INTO booking_event(booking_id,from_status,to_status,actor,at) VALUES(?,?,?,?,?)',
              (bid, 'CONFIRMED', 'CHECKED_IN', 'front_desk', datetime.now().isoformat(timespec='seconds')))
    rooms = [r['room_no'] for r in c.execute(
        '''SELECT DISTINCT r.room_no FROM booking_item bi JOIN room_inventory i ON i.id=bi.inventory_id
           JOIN room r ON r.id=i.room_id WHERE bi.booking_id=? ORDER BY r.room_no''', (bid,))]
    c.commit(); c.close()
    from urllib.parse import quote as _q
    msg = '已办理入住 · 房号 ' + ('、'.join(rooms) if rooms else '待分配')
    log_access(u['id'], 'booking', bid, 'checkin', msg)
    handler.redirect('/console/front_desk?ok=' + _q(msg)); return ''


def page_checkout(handler, bid):
    u = cookie_user(handler)
    if not u or u['role'] not in ('FRONT_DESK', 'MANAGER'):
        handler.redirect('/login?err=staff'); return ''
    c = db()
    b = c.execute('SELECT status, check_out FROM booking WHERE id=?', (bid,)).fetchone()
    if not b or b['status'] != 'CHECKED_IN':
        c.close()
        return console_shell(handler, '退房', '<div class="alert alert-warn">只有已办理入住的订单才能退房。</div>', 'dep')
    done = c.execute("UPDATE booking SET status='COMPLETED' WHERE id=? AND status='CHECKED_IN'", (bid,))
    if done.rowcount == 0:
        c.close()
        return console_shell(handler, '退房', '<div class="alert alert-warn">只有已办理入住的订单才能退房。</div>', 'dep')
    today = date.today().isoformat()
    # 今晚：待打扫；未来房晚：直接回到可售，并解除与原订单的绑定（否则唯一键会让它永远卖不出去）
    c.execute("UPDATE room_inventory SET status='CLEANING' WHERE date=? AND id IN "
              "(SELECT inventory_id FROM booking_item WHERE booking_id=?)", (today, bid))
    c.execute("UPDATE room_inventory SET status='AVAILABLE' WHERE id IN "
              "(SELECT inventory_id FROM booking_item WHERE booking_id=?)", (bid,))
    c.execute("UPDATE room_inventory SET status='CLEANING' WHERE date=? AND id IN "
              "(SELECT inventory_id FROM booking_item WHERE booking_id=?)", (today, bid))
    c.execute("DELETE FROM booking_item WHERE booking_id=?", (bid,))
    c.execute('INSERT INTO booking_event(booking_id,from_status,to_status,actor,at) VALUES(?,?,?,?,?)',
              (bid, 'CHECKED_IN', 'COMPLETED', 'front_desk', datetime.now().isoformat(timespec='seconds')))
    c.commit(); c.close()
    log_access(u['id'], 'booking', bid, 'checkout', '办理退房')
    handler.redirect('/console/front_desk?tab=dep'); return ''


def page_guests(handler, q):
    u = cookie_user(handler)
    if not u or u['role'] not in ('FRONT_DESK', 'MANAGER'):
        handler.redirect('/login?err=staff'); return ''
    c = db()
    if u['role'] == 'FRONT_DESK':
        rows = c.execute('''SELECT b.id, b.check_in, u.name, u.phone FROM booking b
            JOIN users u ON u.id=b.user_id WHERE b.check_in=? AND b.status IN ('CONFIRMED','CHECKED_IN')
            ORDER BY b.id DESC''', (date.today().isoformat(),)).fetchall()
    else:
        rows = c.execute('''SELECT b.id, b.check_in, u.name, u.phone FROM booking b
            JOIN users u ON u.id=b.user_id ORDER BY b.id DESC LIMIT 50''').fetchall()
    c.close()
    trs = ''.join(f'''<tr><td>#{r["id"]}</td><td>{escape(r["name"])}</td><td>{r["check_in"]}</td>
      <td>{mask_phone(r["phone"])}</td>
      <td><form method="post" action="/reveal" style="margin:0;display:flex;gap:8px">
      <input type="hidden" name="bid" value="{r["id"]}">
      <input name="reason" placeholder="查看理由" style="min-width:150px">
      <button class="btn btn-ghost btn-sm">查看完整号码</button></form></td></tr>''' for r in rows)
    body = f'''<div class="page-head"><div><h1>客人资料</h1>
  <p class="muted">只显示今天到店的客人；手机号默认打码，揭示需要填理由并写入访问日志。</p></div></div>
<div class="panel"><div class="table-wrap"><table class="table"><thead><tr><th>订单</th><th>姓名</th><th>入住</th><th>手机</th><th>查看完整号码</th></tr></thead>
<tbody>{trs or '<tr><td colspan="5" class="muted">暂无</td></tr>'}</tbody></table></div></div>'''
    return console_shell(handler, '客人资料', body, 'guests')


def page_reveal(handler, form):
    u = cookie_user(handler)
    if not u or u['role'] not in ('FRONT_DESK', 'MANAGER'):
        handler.redirect('/login?err=staff'); return ''
    try:
        bid = int(form['bid'][0])
    except (KeyError, ValueError, IndexError):
        return console_shell(handler, '揭示', '<div class="alert alert-warn">订单号不正确。</div>', 'guests')
    reason = (form.get('reason', [''])[0] or '').strip()[:120]
    if not reason:
        return console_shell(handler, '揭示', '<div class="alert alert-warn">请填写查看理由（会记入访问日志）。</div>', 'guests')
    c = db()
    r = c.execute('SELECT u.name, u.phone, b.check_in, b.check_out FROM booking b '
                  'JOIN users u ON u.id=b.user_id WHERE b.id=?', (bid,)).fetchone()
    c.close()
    if not r:
        return console_shell(handler, '揭示', '<div class="alert alert-warn">订单不存在。</div>', 'guests')
    # 前台只能看今日到店/今日退房的订单；经理可看全部。防止用自增 id 批量枚举。
    if u['role'] == 'FRONT_DESK':
        today = date.today().isoformat()
        if r['check_in'] != today and r['check_out'] != today:
            return console_shell(handler, '揭示',
                                 '<div class="alert alert-warn">只能查看今日到店或今日退房客人的联系方式。</div>',
                                 'guests')
    log_access(u['id'], 'booking', bid, 'phone', reason)
    body = f'''<div class="page-head"><h1>查看结果</h1></div>
<div class="alert alert-ok">订单 #{bid} · {escape(r["name"])} · <b>{escape(r["phone"])}</b></div>
<div class="panel" style="margin-top:16px"><p class="muted">本次查看已记录：{escape(u["name"])} 查看了订单
#{bid} 的手机号，理由"{escape(reason)}"。</p>
<a class="btn btn-ghost" href="/console/front_desk/guests">返回</a></div>'''
    return console_shell(handler, '揭示', body, 'guests')


def page_housekeeping(handler, q):
    u = cookie_user(handler)
    if not u or u['role'] not in ('HOUSEKEEPING', 'MANAGER'):
        handler.redirect('/login?err=staff'); return ''
    c = db()
    rows = c.execute('''SELECT i.id, r.room_no, i.status FROM room_inventory i JOIN room r ON r.id=i.room_id
        WHERE i.date=? AND i.status IN ('CLEANING','OCCUPIED','AVAILABLE') ORDER BY r.room_no''',
                     (date.today().isoformat(),)).fetchall()
    c.close()
    cards = ''
    for r in rows:
        label = {'CLEANING': '待打扫', 'OCCUPIED': '在住', 'AVAILABLE': '干净可售'}[r['status']]
        cls = {'CLEANING': 'pill-warn', 'OCCUPIED': 'pill-ok', 'AVAILABLE': 'pill-muted'}[r['status']]
        btn = (f'<form method="post" action="/console/housekeeping/done/{r["id"]}" style="margin:0">'
               f'<button class="btn btn-primary btn-sm">打扫完成</button></form>') if r['status'] == 'CLEANING' \
              else '<span class="muted">无需操作</span>'
        cards += f'''<div class="panel"><div style="display:flex;justify-content:space-between;align-items:center">
  <div><b style="font-size:18px">{r["room_no"]}</b> <span class="pill {cls}">{label}</span></div>
  <div>{btn}</div></div></div>'''
    body = f'''<div class="page-head"><div><h1>客房房态</h1>
  <p class="muted">只显示房号与房态，不显示客人姓名</p></div></div>
<div class="listing-grid">{cards or '<div class="empty">今天没有任务</div>'}</div>'''
    return console_shell(handler, '客房房态', body, 'rooms')


def page_hk_done(handler, iid):
    u = cookie_user(handler)
    if not u or u['role'] not in ('HOUSEKEEPING', 'MANAGER'):
        handler.redirect('/login?err=staff'); return ''
    c = db()
    row = c.execute('SELECT status, date FROM room_inventory WHERE id=?', (iid,)).fetchone()
    if not row or row['status'] != 'CLEANING' or row['date'] != date.today().isoformat():
        c.close()
        return console_shell(handler, '房态', '<div class="alert alert-warn">只有今天、且状态是“待打扫”的房间才能标记完成。</div>', 'rooms')
    c.execute("UPDATE room_inventory SET status='AVAILABLE' WHERE id=?", (iid,))
    c.commit(); c.close()
    log_access(u['id'], 'room', iid, 'clean_done', '打扫完成')
    handler.redirect('/console/housekeeping'); return ''


def page_manager(handler):
    u = cookie_user(handler)
    if not u or u['role'] != 'MANAGER':
        handler.redirect('/login?err=staff'); return ''
    c = db()
    total = c.execute('SELECT COUNT(*) n FROM booking').fetchone()['n']
    confirmed = c.execute("SELECT COUNT(*) n FROM booking WHERE status='CONFIRMED'").fetchone()['n']
    revenue = c.execute("SELECT COALESCE(SUM(amount),0) s FROM booking WHERE status IN ('CONFIRMED','COMPLETED')").fetchone()['s']
    members = c.execute('SELECT COUNT(*) n FROM users WHERE is_member=1').fetchone()['n']
    recent = c.execute('''SELECT b.id,b.check_in,b.status,b.amount,u.name FROM booking b
        JOIN users u ON u.id=b.user_id ORDER BY b.id DESC LIMIT 8''').fetchall()
    c.close()
    trs = ''.join(f'<tr><td>#{b["id"]}</td><td>{escape(b["name"])}</td><td>{cn_date(b["check_in"])}</td>'
                  f'<td>{fmt(b["amount"])}</td><td>{pill(b["status"])}</td></tr>' for b in recent)
    body = f'''<div class="page-head"><div><h1>经营看板</h1><p class="muted">今天 {date.today().isoformat()}</p></div></div>
<div class="stat-grid">
  <div class="stat"><div class="n">{total}</div><div class="t">订单总数</div></div>
  <div class="stat"><div class="n">{confirmed}</div><div class="t">已确认</div></div>
  <div class="stat"><div class="n">{fmt(revenue)}</div><div class="t">已实现收入（含已完成）</div></div>
  <div class="stat"><div class="n">{members}</div><div class="t">会员数</div></div></div>
<div class="panel"><h2 style="margin-top:0">最近订单</h2>
<div class="table-wrap"><table class="table"><thead><tr><th>订单</th><th>客人</th><th>入住</th><th>金额</th><th>状态</th></tr></thead>
<tbody>{trs or '<tr><td colspan="5" class="muted">暂无</td></tr>'}</tbody></table></div></div>'''
    return console_shell(handler, '经营看板', body, 'dash')


def page_rates(handler, q, form=None):
    u = cookie_user(handler)
    if not u or u['role'] != 'MANAGER':
        handler.redirect('/login?err=staff'); return ''
    if form:
        try:
            tid = int(form['type'][0])
            rate_in = int(float(form['rate'][0]))
        except (KeyError, ValueError, OverflowError):
            return console_shell(handler, '房价管理',
                                 '<div class="page-head"><h1>房价管理</h1></div>'
                                 '<div class="alert alert-warn">价格必须是数字。</div>', 'rates')
        if not (100 <= rate_in <= 100000):
            return console_shell(handler, '房价管理',
                                 '<div class="page-head"><h1>房价管理</h1></div>'
                                 '<div class="alert alert-warn">房价需在 100–100000 元之间。</div>', 'rates')
        c = db()
        old = c.execute('SELECT nightly_rate FROM room_type WHERE id=?', (tid,)).fetchone()
        c.execute('UPDATE room_type SET nightly_rate=? WHERE id=?', (rate_in, tid))
        c.commit(); c.close()
        log_access(u['id'], 'room_type', tid, 'rate',
                   '改价 %s -> %s' % (old['nightly_rate'] if old else '?', rate_in))
        handler.redirect('/console/manager/rates'); return ''
    c = db(); types = c.execute('SELECT * FROM room_type ORDER BY id').fetchall(); c.close()
    trs = ''.join(f'''<tr><td>{escape(t["name"])}</td><td>{fmt(t["nightly_rate"])}</td>
      <td><form method="post" action="/console/manager/rates" style="display:flex;gap:8px;margin:0">
      <input type="hidden" name="type" value="{t["id"]}">
      <input type="number" name="rate" value="{t["nightly_rate"]}" style="width:110px">
      <button class="btn btn-ghost btn-sm">保存</button></form></td></tr>''' for t in types)
    body = f'''<div class="page-head"><div><h1>房价管理</h1>
  <p class="muted">改价只影响之后的搜索，已有订单金额不变。</p></div></div>
<div class="panel"><div class="table-wrap"><table class="table"><thead><tr><th>房型</th><th>当前价格</th><th>调整</th></tr></thead>
<tbody>{trs}</tbody></table></div></div>'''
    return console_shell(handler, '房价管理', body, 'rates')


def page_audit(handler):
    u = cookie_user(handler)
    if not u or u['role'] != 'MANAGER':
        handler.redirect('/login?err=staff'); return ''
    c = db()
    rows = c.execute('''SELECT a.*, u.name FROM access_log a LEFT JOIN users u ON u.id=a.actor_id
        ORDER BY a.id DESC LIMIT 50''').fetchall()
    c.close()
    ACT = {'checkin': '办理入住', 'checkout': '办理退房', 'phone': '查看完整号码',
           'rate': '调整房价', 'ooo': '关房停售', 'ooo_release': '恢复可售',
           'status': '变更账号状态', 'password_reset': '解除登录锁定',
           'export': '导出订单', 'clean_done': '打扫完成', 'add_room': '新增房间',
           'cancel': '取消订单'}
    trs = ''.join(f'<tr><td>{escape(r["at"] or "")}</td><td>{escape(r["name"] or "—")}</td>'
                  f'<td>{ACT.get(r["field"], "其他操作")}</td><td>{escape(r["purpose"] or "")}</td></tr>'
                  for r in rows)
    body = f'''<div class="page-head"><div><h1>访问日志</h1>
  <p class="muted">只追加、不可修改。经理自己的操作同样记录在案。</p></div></div>
<div class="panel"><div class="table-wrap"><table class="table"><thead><tr><th>时间</th><th>谁</th><th>做了什么</th><th>理由</th></tr></thead>
<tbody>{trs or '<tr><td colspan="4" class="muted">暂无记录</td></tr>'}</tbody></table></div></div>'''
    return console_shell(handler, '访问日志', body, 'audit')


def page_reminders(handler, form=None):
    u = cookie_user(handler)
    if not u or u['role'] != 'MANAGER':
        handler.redirect('/login?err=staff'); return ''
    sent = None
    if form is not None:
        sent = run_reminders()
    c = db()
    rows = c.execute('''SELECT r.*, b.check_in FROM reminder_job r JOIN booking b ON b.id=r.booking_id
        ORDER BY r.id DESC LIMIT 40''').fetchall()
    c.close()
    label = {'SENT': ('已发送', 'pill-ok'), 'FAILED': ('失败 · 已告警', 'pill-warn'),
             'QUEUED': ('待发送', 'pill-warn')}
    trs = ''.join(f'<tr><td>#{r["booking_id"]}</td><td>{r["check_in"]}</td><td>{escape(r["send_at"])}</td>'
                  f'<td><span class="pill {label.get(r["state"], ("未知", "pill-warn"))[1]}">'
                  f'{label.get(r["state"], ("未知", "pill-warn"))[0]}</span>'
                  f'{" · 重试 %d 次" % r["retries"] if r["state"] == "FAILED" and r["retries"] else ""}</td></tr>'
                  for r in rows)
    body = f'''<div class="page-head"><div><h1>提醒任务</h1>
  <p class="muted">入住前一天 10:00 发送；真实系统在这里调用 SMTP。打开本页不会发送，点按钮才会执行。</p>
  <form method="post" action="/console/manager/reminders" style="margin:0">
    <button class="btn btn-primary btn-sm">立即执行到期提醒</button></form></div></div>
<div class="panel"><div class="table-wrap"><table class="table"><thead><tr><th>订单</th><th>入住</th><th>计划发送</th><th>状态</th></tr></thead>
<tbody>{trs or '<tr><td colspan="4" class="muted">暂无</td></tr>'}</tbody></table></div></div>'''
    return console_shell(handler, '提醒任务', body, 'rem')


def page_export(handler, q=None):
    u = cookie_user(handler)
    if not u or u['role'] != 'MANAGER':
        handler.redirect('/login?err=staff'); return ''
    q = q or {}
    reason = (q.get('reason', [''])[0] or '').strip()[:120]
    if len(reason) < 2:
        body = ('<div class="page-head"><div><h1>导出订单</h1>'
                '<p class="muted">导出会写进访问日志，请说明用途（至少 2 个字）。</p></div></div>'
                '<form class="panel" method="post" action="/export">'
                '<div class="field"><label for="ex-reason">导出理由</label>'
                '<input id="ex-reason" name="reason" aria-label="导出理由" placeholder="例如：月度经营复盘" required></div>'
                '<button class="btn btn-primary btn-sm">导出 CSV</button></form>')
        return console_shell(handler, '导出订单', body, 'bk')
    c = db()
    rows = c.execute('''SELECT b.id,b.check_in,b.check_out,b.rooms,b.amount,b.status,u.name,u.phone
        FROM booking b JOIN users u ON u.id=b.user_id ORDER BY b.id LIMIT 5000''').fetchall()
    c.close()
    def cell(v):
        # Excel 会把 = + - @ 开头的单元格当公式执行，前置单引号（SEC-05）
        t = '' if v is None else str(v)
        return "'" + t if t[:1] in ('=', '+', '-', '@') else t

    buf = io.StringIO(); w = csv.writer(buf)
    w.writerow(['# 导出人', cell(u['name']), '时间', datetime.now().strftime('%Y-%m-%d %H:%M'), '理由', cell(reason)])
    w.writerow(['订单', '入住', '离店', '间数', '金额', '状态', '客人', '手机（打码）'])
    for r in rows:
        w.writerow([r['id'], r['check_in'], r['check_out'], r['rooms'], r['amount'], r['status'],
                    cell(r['name']), mask_phone(r['phone'])])
    log_access(u['id'], 'booking', 0, 'export', '导出 %d 行，理由：%s' % (len(rows), reason))
    handler.send_bytes(200, ('\ufeff' + buf.getvalue()).encode('utf-8'), 'text/csv; charset=utf-8',
                       {'Content-Disposition': 'attachment; filename="bookings.csv"'})


def page_bookings(handler, q):
    u = cookie_user(handler)
    if not u or u['role'] not in ('FRONT_DESK', 'MANAGER'):
        handler.redirect('/login?err=staff'); return ''
    status = q.get('status', [''])[0]
    kw = (q.get('q', [''])[0] or '').strip()
    sql = "SELECT b.*, u.name FROM booking b JOIN users u ON u.id=b.user_id WHERE 1=1"
    args = []
    if status:
        sql += " AND b.status=?"; args.append(status)
    if kw:
        sql += " AND (u.name LIKE ? OR b.id = ?)"
        args += ['%' + kw + '%', int(kw) if kw.isdigit() else -1]
    sql += " ORDER BY b.id DESC LIMIT 200"
    c = db(); rows = c.execute(sql, args).fetchall(); c.close()
    opts = ''.join('<option value="%s" %s>%s</option>' % (k, 'selected' if status == k else '', v)
                   for k, v in STATUS_CN.items())
    trs = ''
    for b in rows:
        act = ''
        if b['status'] in ('PENDING', 'CONFIRMED') and u['role'] == 'MANAGER':
            act = ('<form method="post" action="/console/bookings/cancel/%d" style="margin:0">'
                   '<button class="btn btn-ghost btn-sm">取消</button></form>') % b['id']
        trs += ('<tr><td>#%d</td><td>%s</td><td>%s → %s</td><td>%d</td><td>%s</td>'
                '<td>%s</td><td>%s</td></tr>') % (b['id'], escape(b['name']), b['check_in'],
                b['check_out'], b['rooms'], fmt(b['amount']), pill(b['status']), act)
    body = ('<div class="page-head"><div><h1>预订管理</h1>'
            '<p class="muted">共 %d 条 · 经理可取消订单</p></div></div>'
            '<form class="filter-bar" method="get" action="/console/bookings">'
            '<div class="field"><label>状态</label><select name="status">'
            '<option value="">全部</option>%s</select></div>'
            '<div class="field"><label>客人姓名或订单号</label><input name="q" value="%s">'
            '</div><button class="btn btn-primary btn-sm">筛选</button>'
            '<a class="btn btn-ghost btn-sm" href="/console/bookings">重置</a></form>'
            '<div class="panel"><div class="table-wrap"><table class="table"><thead><tr><th>订单</th><th>客人</th>'
            '<th>日期</th><th>间数</th><th>金额</th><th>状态</th><th></th></tr></thead><tbody>%s</tbody>'
            '</table></div></div>') % (len(rows), opts, escape(kw),
                                 trs or '<tr><td colspan="7" class="muted">没有符合条件的订单</td></tr>')
    if u['role'] == 'MANAGER':
        body = body.replace('</div></div><form class="filter-bar"',
                            '<a class="btn btn-ghost btn-sm" href="/export">导出 CSV（脱敏）</a>'
                            '</div></div><form class="filter-bar"', 1)
    return console_shell(handler, '预订管理', body, 'bk')


def page_waitlist_staff(handler):
    """员工端候补名单：前台与经理可见，按登记时间排队，并提示当下是否已可订。"""
    u = cookie_user(handler)
    if not u or u['role'] not in ('FRONT_DESK', 'MANAGER'):
        handler.redirect('/login?err=staff'); return ''
    expire_waitlist()
    c = db()
    rows = c.execute('''SELECT w.*, t.name AS type_name, us.name AS guest_name
                        FROM waitlist w
                        LEFT JOIN room_type t ON t.id=w.type_id
                        LEFT JOIN users us ON us.id=w.user_id
                        ORDER BY CASE w.state WHEN 'WAITING' THEN 0 WHEN 'NOTIFIED' THEN 1 ELSE 2 END,
                                 w.created_at''').fetchall()
    state_cn = {'WAITING': '排队中', 'NOTIFIED': '已通知', 'EXPIRED': '已过期'}
    trs = []
    waiting = 0
    for w in rows:
        nights = nights_between(w['from_date'], w['to_date'])
        avail = c.execute('''SELECT COUNT(*) n FROM (
                SELECT i.room_id FROM room_inventory i JOIN room r ON r.id=i.room_id
                WHERE i.status='AVAILABLE' AND r.type_id=? AND i.date>=? AND i.date<?
                GROUP BY i.room_id HAVING COUNT(*)=?)''',
                          (w['type_id'], w['from_date'], w['to_date'], nights)).fetchone()['n']
        if w['state'] == 'WAITING':
            waiting += 1
        if w['state'] == 'WAITING' and avail:
            w_state = '可转预订'
        else:
            w_state = state_cn.get(w['state'] or 'WAITING', w['state'])
        flag = ('<span class="ok">现在可订 %d 间</span>' % avail) if avail else '<span class="muted">仍满</span>'
        trs.append('<tr><td>%s</td><td>%s → %s</td><td>%d 晚</td><td>%s</td><td>%s</td><td>%s</td></tr>' % (
            escape(w['type_name'] or '房型已删'), w['from_date'], w['to_date'], nights,
            escape(w['guest_name'] or '—'), w_state, flag))
    c.close()
    body = f'''<div class="page-head"><div><h1>候补名单</h1>
  <p class="muted">排队中 {waiting} 条。房晚释放后系统自动置为「已通知」，客人可在「我的行程」看到。</p></div></div>
<div class="panel"><div class="table-wrap"><table class="table">
<thead><tr><th>房型</th><th>期望日期</th><th>晚数</th><th>客人</th><th>状态</th><th>当前可订</th></tr></thead>
<tbody>{''.join(trs) or '<tr><td colspan="6" class="empty-cell">还没有候补登记；满房时客人可以在房型页加入。</td></tr>'}</tbody></table></div></div>'''
    return console_shell(handler, '候补名单', body, 'wait')


def page_cancel_staff(handler, bid):
    u = cookie_user(handler)
    if not u or u['role'] != 'MANAGER':
        handler.redirect('/login?err=staff'); return ''
    c = db()
    try:
        return _cancel_staff_inner(handler, u, c, bid)
    finally:
        c.close()


def _cancel_staff_inner(handler, u, c, bid):
    b = c.execute('SELECT * FROM booking WHERE id=?', (bid,)).fetchone()
    if b and b['status'] in ('PENDING', 'CONFIRMED'):
        now = datetime.now().isoformat(timespec='seconds')
        c.execute("UPDATE booking SET status='CANCELLED', cancel_reason=? WHERE id=?", ('员工取消', bid))
        c.execute("UPDATE room_inventory SET status='AVAILABLE' WHERE id IN "
                  "(SELECT inventory_id FROM booking_item WHERE booking_id=?)", (bid,))
        c.execute('DELETE FROM booking_item WHERE booking_id=?', (bid,))
        c.execute('DELETE FROM reminder_job WHERE booking_id=?', (bid,))
        paid = c.execute("SELECT COALESCE(SUM(amount),0) s FROM payment WHERE booking_id=? "
                         "AND status='PAID' AND kind='ROOM'", (bid,)).fetchone()['s']
        if paid:
            c.execute("INSERT OR IGNORE INTO payment(booking_id,kind,amount,status,txn_id,idempotency_key,"
                      "created_at,method) VALUES(?,?,?,?,?,?,?,?)",
                      (bid, 'REFUND', -paid, 'REFUNDED', 'RFD%d' % bid, 'BK%d-REFUND' % bid, now, 'ORIGINAL'))
        try:
            c.execute('INSERT INTO booking_event(booking_id,from_status,to_status,actor,at) VALUES(?,?,?,?,?)',
                      (bid, b['status'], 'CANCELLED', 'manager', now))
        except Exception:
            pass
        c.commit()
        log_access(u['id'], 'booking', bid, 'cancel', '员工取消订单')
        notify_waitlist(b['type_id'], b['check_in'], b['check_out'])
    c.close()
    handler.redirect('/console/bookings'); return ''


def page_rooms_calendar(handler, q):
    u = cookie_user(handler)
    if not u or u['role'] not in ('FRONT_DESK', 'MANAGER', 'HOUSEKEEPING'):
        handler.redirect('/login?err=staff'); return ''
    days = [date.today() + timedelta(days=i) for i in range(7)]
    c = db()
    rooms = c.execute('SELECT r.id, r.room_no, t.name AS type FROM room r '
                      'JOIN room_type t ON t.id=r.type_id ORDER BY r.room_no').fetchall()
    inv = c.execute('SELECT room_id, date, status FROM room_inventory WHERE date>=? AND date<=?',
                    (days[0].isoformat(), days[-1].isoformat())).fetchall()
    c.close()
    m = {(r['room_id'], r['date']): r['status'] for r in inv}
    cn = {'AVAILABLE': '空', 'HELD': '待付', 'BOOKED': '已订', 'OCCUPIED': '在住', 'CLEANING': '待扫'}
    cls = {'AVAILABLE': 'c-free', 'HELD': 'c-held', 'BOOKED': 'c-booked',
           'OCCUPIED': 'c-occ', 'CLEANING': 'c-clean'}
    head = ''.join('<th>%d/%d<br><span class="muted">%s</span></th>'
                   % (d.month, d.day, '一二三四五六日'[d.weekday()]) for d in days)
    rows_html = ''
    for r in rooms:
        tds = ''
        for d in days:
            st = m.get((r['id'], d.isoformat()), 'AVAILABLE')
            tds += '<td class="cal-cell %s">%s</td>' % (cls.get(st, ''), cn.get(st, ''))
        rows_html += ('<tr><td class="cal-room">%s<span class="muted">%s</span></td>%s</tr>'
                      % (r['room_no'], escape(r['type']), tds))
    body = ('<div class="page-head"><div><h1>房态日历</h1>'
            '<p class="muted">未来 7 天 · 每格是一间房的一晚</p></div></div>'
            '<div class="panel"><div class="cal-wrap"><table class="cal"><thead><tr><th></th>%s</tr></thead>'
            '<tbody>%s</tbody></table></div><div class="cal-legend">'
            '<span class="lg c-free">空</span><span class="lg c-held">待支付</span>'
            '<span class="lg c-booked">已订</span><span class="lg c-occ">在住</span>'
            '<span class="lg c-clean">待打扫</span></div></div>') % (head, rows_html)
    return console_shell(handler, '房态日历', body, 'cal')


def page_staff_accounts(handler, q):
    u = cookie_user(handler)
    if not u or u['role'] != 'MANAGER':
        handler.redirect('/login?err=staff'); return ''
    c = db()
    rows = c.execute("SELECT * FROM users WHERE role<>'GUEST' ORDER BY id").fetchall()
    c.close()
    role_cn = {'FRONT_DESK': '前台', 'HOUSEKEEPING': '客房', 'MANAGER': '经理'}
    trs = ''
    for r in rows:
        active = (r['status'] or 'ACTIVE') == 'ACTIVE'
        act = ('<form method="post" action="/console/staff/toggle/%d" style="margin:0">'
               '<button class="btn btn-ghost btn-sm">%s</button></form>'
               '<form method="post" action="/console/staff/reset/%d" style="margin:0 0 0 6px">'
               '<button class="btn btn-ghost btn-sm">解除登录锁定</button></form>') % (
               r['id'], '停用' if active else '恢复', r['id'])
        trs += ('<tr><td>%s</td><td class="muted">%s</td><td>%s</td><td>%s</td>'
                '<td><div style="display:flex">%s</div></td></tr>') % (
                escape(r['name']), escape(r['email']), role_cn.get(r['role'], r['role']),
                '<span class="pill pill-ok">在用</span>' if active else '<span class="pill pill-muted">已停用</span>',
                act)
    body = ('<div class="page-head"><div><h1>员工账号</h1>'
            '<p class="muted">只能停用或触发重置，任何人都看不到他人密码</p></div></div>'
            '<div class="panel"><div class="table-wrap"><table class="table"><thead><tr><th>姓名</th><th>登录邮箱</th>'
            '<th>角色</th><th>状态</th><th>操作</th></tr></thead><tbody>%s</tbody></table></div></div>'
            '<div class="notice">解除锁定只清除登录失败次数，不会生成新密码；'
            '停用后该账号将无法再次登录。</div>') % trs
    return console_shell(handler, '员工账号', body, 'staff')


def page_staff_toggle(handler, uid):
    u0 = cookie_user(handler)
    if u0 and u0['role'] == 'MANAGER' and u0['id'] == uid:
        handler.redirect('/console/staff?err=self'); return ''

    u = cookie_user(handler)
    if not u or u['role'] != 'MANAGER':
        handler.redirect('/login?err=staff'); return ''
    c = db()
    r = c.execute('SELECT status, role, name FROM users WHERE id=?', (uid,)).fetchone()
    if r:
        new = 'DISABLED' if (r['status'] or 'ACTIVE') == 'ACTIVE' else 'ACTIVE'
        if r['role'] == 'GUEST':
            c.close(); handler.redirect('/console/staff?err=guest'); return ''
        if new == 'DISABLED' and r['role'] == 'MANAGER':
            left = c.execute("SELECT COUNT(*) n FROM users WHERE role='MANAGER' "
                             "AND COALESCE(status,'ACTIVE')='ACTIVE'").fetchone()['n']
            if left <= 1:
                c.close(); handler.redirect('/console/staff?err=last'); return ''
        c.execute('UPDATE users SET status=? WHERE id=?', (new, uid))
        c.commit()
        if new == 'DISABLED':
            session_drop_user(uid)            # 停用即踢出所有会话（SEC-04）
        log_access(u['id'], 'user', uid, 'status', '账号状态改为 ' + new)
    c.close()
    handler.redirect('/console/staff'); return ''


def page_staff_reset(handler, uid):
    u = cookie_user(handler)
    if not u or u['role'] != 'MANAGER':
        handler.redirect('/login?err=staff'); return ''
    c = db()
    c.execute('UPDATE users SET failed_attempts=0, locked_until=NULL WHERE id=?', (uid,))
    c.commit(); c.close()
    log_access(u['id'], 'user', uid, 'password_reset', '经理触发密码重置（不发新密码）')
    handler.redirect('/console/staff'); return ''


def page_receipt(handler, bid):
    u = cookie_user(handler)
    if not u or u['role'] != 'GUEST':
        handler.redirect('/login'); return ''
    c = db()
    b = c.execute('SELECT * FROM booking WHERE id=? AND user_id=?', (bid, u['id'])).fetchone()
    pays = c.execute('SELECT * FROM payment WHERE booking_id=? ORDER BY id', (bid,)).fetchall()
    c.close()
    if not b:
        return guest_shell(handler, '订单', '<div class="wrap"><div class="alert alert-warn">订单不存在。</div></div>')
    steps = ['PENDING', 'CONFIRMED', 'CHECKED_IN', 'COMPLETED']
    cur = steps.index(b['status']) if b['status'] in steps else -1
    timeline = ''
    names = {'PENDING': '已创建', 'CONFIRMED': '已确认', 'CHECKED_IN': '已入住', 'COMPLETED': '已完成'}
    refund_row = ''
    c_ref = db()
    has_refund = c_ref.execute("SELECT 1 FROM payment WHERE booking_id=? AND kind='REFUND'", (bid,)).fetchone()
    c_ref.close()
    if b['status'] == 'CANCELLED' and has_refund:
        refund_row = ('<dt>退款</dt><dd>房费已按原支付渠道退回，支付宝/微信一般 1–3 个工作日到账；会员费不退款</dd>')
    for i, st in enumerate(steps):
        cls = 'done' if 0 <= i <= cur else ''
        timeline += '<li class="%s"><span>%s</span></li>' % (cls, names[st])
    trs = ''.join('<tr><td>%s</td><td>%s</td><td>%s</td></tr>'
                  % (escape(p['txn_id'] or '—'),
                     {'ROOM': '房费', 'MEMBERSHIP': '会员费', 'REFUND': '退款'}.get(p['kind'], '其他'),
                     fmt(p['amount'])) for p in pays)
    body = ('<div class="wrap" style="padding-top:28px">'
            '<div class="crumb"><a href="/my">我的行程</a> / <span>订单 #%d</span></div>'
            '<div class="panel receipt"><div class="receipt-head"><div><h1>入住凭证</h1>'
            '<p class="muted">湖畔度假村 · 订单 #%d</p></div><div class="receipt-code">%s</div></div>'
            '<dl class="kv"><dt>入住 / 离店</dt><dd>%s → %s</dd><dt>房间</dt><dd>%d 间</dd>'
            '<dt>金额</dt><dd class="price">%s</dd><dt>状态</dt><dd>%s</dd>%s</dl>'
            '<ol class="timeline">%s</ol>'
            '<h2>支付记录</h2><div class="table-wrap"><table class="table"><thead><tr><th>交易号</th><th>类型</th><th>金额</th>'
            '</tr></thead><tbody>%s</tbody></table></div>'
            '<div class="receipt-actions"><button class="btn btn-ghost" onclick="window.print()">打印 / 存为 PDF</button>'
            '<a class="btn btn-ghost" href="/my">返回</a></div></div></div>') % (
            b['id'], b['id'], 'RES-%05d' % b['id'], b['check_in'], b['check_out'], b['rooms'],
            fmt(b['amount']), pill(b['status']), refund_row, timeline,
            trs or '<tr><td colspan="3" class="muted">暂无支付记录</td></tr>')
    return guest_shell(handler, '订单详情', body, 'my')


def page_waitlist_post(handler, form):
    u = cookie_user(handler)
    if not u or u['role'] != 'GUEST':
        handler.redirect('/login'); return ''
    try:
        tid = int(form['type'][0])
        f, t = form['from'][0], form['to'][0]
        fd, td = date.fromisoformat(f), date.fromisoformat(t)
    except (KeyError, ValueError):
        handler.redirect('/my?err=waitlist'); return ''
    if td <= fd or fd < date.today():
        handler.redirect('/my?err=waitlist'); return ''
    horizon = max_inventory_date()
    if horizon and t > horizon:
        handler.redirect('/my?err=waitlist_range'); return ''
    c0 = db()
    if not c0.execute('SELECT id FROM room_type WHERE id=?', (tid,)).fetchone():
        c0.close(); handler.redirect('/my?err=waitlist'); return ''
    c0.close()
    # 候补只在真正满房时受理：还有房就直接去订，不要制造无意义的排队
    rows, _nights = search_rooms(f, t, 1)
    avail = next((x['avail'] for x in rows if x['tp']['id'] == tid), 0)
    if avail > 0:
        handler.redirect('/my?err=waitlist_free'); return ''
    c = db()
    try:
        c.execute('INSERT OR IGNORE INTO waitlist(user_id,type_id,from_date,to_date,created_at,state) '
                  'VALUES(?,?,?,?,?,?)',
                  (u['id'], tid, f, t,
                   datetime.now().isoformat(timespec='seconds'), 'WAITING'))
        c.commit()
    finally:
        c.close()
    handler.redirect('/my?waitlisted=1'); return ''


def page_review_post(handler, bid, form):
    u = cookie_user(handler)
    if not u or u['role'] != 'GUEST':
        handler.redirect('/login'); return ''
    try:
        score = int(form.get('score', ['5'])[0])
    except (KeyError, ValueError):
        handler.redirect('/my?err=review'); return ''
    if not (1 <= score <= 5):
        handler.redirect('/my?err=review'); return ''
    text = (form.get('text', [''])[0] or '').strip()[:300]
    c = db()
    try:
        b = c.execute('SELECT status FROM booking WHERE id=? AND user_id=?', (bid, u['id'])).fetchone()
        if not b or b['status'] != 'COMPLETED' or not text:
            handler.redirect('/my?err=review'); return ''
        already = c.execute('SELECT id FROM review WHERE booking_id=?', (bid,)).fetchone()
        if already:
            handler.redirect('/my?err=review_done'); return ''
        name = c.execute('SELECT name FROM users WHERE id=?', (u['id'],)).fetchone()['name']
        try:
            c.execute('INSERT INTO review(booking_id,user_id,score,text,created_at) VALUES(?,?,?,?,?)',
                      (bid, u['id'], score, '%s：%s' % (name, text), date.today().isoformat()))
            c.commit()
        except sqlite3.IntegrityError:
            c.rollback()
    finally:
        c.close()
    handler.redirect('/my?ok=reviewed'); return ''


def page_rooms_manage(handler, q, form=None):
    u = cookie_user(handler)
    if not u or u['role'] != 'MANAGER':
        handler.redirect('/login?err=staff'); return ''
    msg = ''
    today = date.today().isoformat()
    if form:
        act = form.get('act', [''])[0]
        if act == 'add':
            no = (form.get('room_no', [''])[0] or '').strip()
            try:
                tid = int(form.get('type', ['1'])[0])
            except ValueError:
                tid = 0
            if no and not re.match(r'^[A-Za-z0-9-]{1,12}$', no):
                return console_shell(handler, '房量管理',
                    '<div class="page-head"><h1>房量管理</h1></div>'
                    '<div class="alert alert-warn">房号只能是 1–12 位字母、数字或短横线。</div>', 'rooms')
            c = db()
            if not c.execute('SELECT id FROM room_type WHERE id=?', (tid,)).fetchone():
                msg = '房型不存在。'
            elif not no:
                msg = '房号不能为空。'
            elif c.execute('SELECT id FROM room WHERE room_no=?', (no,)).fetchone():
                msg = '房号 %s 已存在。' % no
            else:
                rid = c.execute('INSERT INTO room(room_no,type_id) VALUES(?,?)', (no, tid)).lastrowid
                for d in range(90):
                    day = (date.today() + timedelta(days=d)).isoformat()
                    c.execute('INSERT OR IGNORE INTO room_inventory(room_id,date) VALUES(?,?)', (rid, day))
                c.commit()
                log_access(u['id'], 'room', rid, 'add_room', '新增房间 %s' % no)
                msg = '已新增房间 %s，库存已排到 90 天。' % no
            c.close()
        elif act == 'ooo':
            rid = int(form.get('room_id', ['0'])[0])
            f = form.get('from', [today])[0]; t = form.get('to', [today])[0]
            reason = (form.get('reason', [''])[0] or '').strip()
            c = db()
            if not reason:
                msg = '停售必须写原因。'
            elif t < f:
                msg = '结束日期不能早于开始日期。'
            else:
                busy = c.execute("SELECT COUNT(*) n FROM room_inventory WHERE room_id=? AND date>=? AND date<=? "
                                 "AND status IN ('HELD','BOOKED','OCCUPIED')", (rid, f, t)).fetchone()['n']
                if busy:
                    msg = '这几天已有 %d 晚被占用，不能停售；请先换房或取消订单。' % busy
                else:
                    c.execute("UPDATE room_inventory SET status='OUT_OF_SERVICE' "
                              "WHERE room_id=? AND date>=? AND date<=? AND status='AVAILABLE'", (rid, f, t))
                    c.execute('INSERT INTO room_closure(room_id,from_date,to_date,reason,created_by,created_at) '
                              'VALUES(?,?,?,?,?,?)', (rid, f, t, reason, u['id'], today))
                    c.commit()
                    log_access(u['id'], 'room', rid, 'ooo', '停售 %s~%s：%s' % (f, t, reason))
                    msg = '已停售。'
            c.close()
        elif act == 'release':
            rid = int(form.get('room_id', ['0'])[0])
            c = db()
            c.execute("UPDATE room_inventory SET status='AVAILABLE' WHERE room_id=? AND status='OUT_OF_SERVICE'", (rid,))
            c.execute('UPDATE room_closure SET released_at=? WHERE room_id=? AND released_at IS NULL', (today, rid))
            c.commit(); c.close()
            log_access(u['id'], 'room', rid, 'ooo_release', '恢复可售')
            msg = '已恢复可售。'
    c = db()
    rows = c.execute("SELECT r.id, r.room_no, t.name AS type, "
                     "(SELECT status FROM room_inventory WHERE room_id=r.id AND date=?) AS today_status, "
                     "(SELECT COUNT(*) FROM room_inventory WHERE room_id=r.id AND status='OUT_OF_SERVICE') AS ooo "
                     "FROM room r JOIN room_type t ON t.id=r.type_id ORDER BY r.room_no", (today,)).fetchall()
    types = c.execute('SELECT id, name FROM room_type ORDER BY id').fetchall()
    c.close()
    cn = {'AVAILABLE': ('可售', 'pill-ok'), 'HELD': ('待支付', 'pill-warn'), 'BOOKED': ('已订', 'pill-info'),
          'OCCUPIED': ('在住', 'pill-info'), 'CLEANING': ('待打扫', 'pill-warn'),
          'OUT_OF_SERVICE': ('停售', 'pill-muted')}
    trs = ''
    for r in rows:
        label, cls = cn.get(r['today_status'] or 'AVAILABLE', ('未知', 'pill-muted'))
        trs += ('<tr><td><b>%s</b></td><td>%s</td><td><span class="pill %s">%s</span></td><td>%d</td><td>'
                '<form method="post" action="/console/rooms/manage" style="display:flex;gap:6px;margin:0;flex-wrap:wrap">'
                '<input type="hidden" name="act" value="ooo"><input type="hidden" name="room_id" value="%d">'
                '<input type="date" name="from" value="%s" style="width:150px">'
                '<input type="date" name="to" value="%s" style="width:150px">'
                '<input name="reason" placeholder="停售原因" style="width:150px">'
                '<button class="btn btn-ghost btn-sm">停售</button></form>'
                '<form method="post" action="/console/rooms/manage" style="margin:6px 0 0">'
                '<input type="hidden" name="act" value="release"><input type="hidden" name="room_id" value="%d">'
                '<button class="btn btn-ghost btn-sm">恢复可售</button></form></td></tr>') % (
            r['room_no'], escape(r['type']), cls, label, r['ooo'], r['id'], today, today, r['id'])
    opts = ''.join('<option value="%d">%s</option>' % (t['id'], escape(t['name'])) for t in types)
    body = ('<div class="page-head"><div><h1>房量管理</h1>'
            '<p class="muted">新增房间、按日期停售与恢复；停售会写审计</p></div></div>' + alert('ok', msg) +
            '<div class="panel" style="margin-bottom:18px"><h2 style="margin-top:0">新增房间</h2>'
            '<form method="post" action="/console/rooms/manage" '
            'style="display:flex;gap:10px;align-items:flex-end;flex-wrap:wrap">'
            '<input type="hidden" name="act" value="add">'
            '<div class="field" style="margin:0"><label for="rn">房号</label>'
            '<input id="rn" name="room_no" placeholder="例如 401"></div>'
            '<div class="field" style="margin:0"><label for="rt">房型</label><select id="rt" name="type">' + opts +
            '</select></div><button class="btn btn-primary btn-sm">新增</button></form></div>'
            '<div class="panel"><div class="table-wrap"><table class="table"><thead><tr><th>房号</th><th>房型</th><th>今天</th>'
            '<th>停售天数</th><th>操作</th></tr></thead><tbody>' + trs + '</tbody></table></div></div>')
    return console_shell(handler, '房量管理', body, 'rooms')


FAQ = [
    ('可以提前入住或延迟退房吗？', '入住时间 14:00 之后，退房 12:00 之前。提前入住与延迟退房视当天房态，可在到店时向前台申请，不额外收费。'),
    ('房间含早餐吗？', '所有房型都含早餐，供应时间 7:00–10:30，可在餐厅用餐或送到房间；标准/豪华/湖景大床房含双人，亲子主题房含三人，家庭套房含双人（第 3、4 位 68 元/位），湖景套房与独栋木屋含四人。'),
    ('可以带孩子入住吗？', '可以。家庭套房可加婴儿床（免费，需提前一天告知）。标准双床房与豪华大床房建议不超过两位成人加一位儿童。'),
    ('怎么取消订单？', '入住日之前可以在「我的行程」里直接取消，不收费。入住当天及以后请拨打客服电话，由前台协助处理。'),
    ('未付款的订单会保留多久？', '下单后房间会为你保留 10 分钟，超时未支付会自动释放，其他人可以预订。'),
    ('停车方便吗？', '院内免费停车，车位不预留；节假日建议提前一天告知到店时间。'),
    ('可以开发票吗？', '可以。退房时在前台登记抬头与税号，纸质发票当场开具；电子发票请留下邮箱，三个工作日内发送。'),
    ('会员有什么权益？', '会员所有房型 9 折，折扣在下单时自动生效；满房时可登记候补，有房间释放会优先通知。'),
]

FACILITIES = [
    ('客房', ['所有房型均含早餐（按房型 2–4 人；家庭套房第 3、4 位 68 元/位）', '独立卫浴、空调与地暖', '智能门锁，密码或手机开锁，另配实体房卡', '免费 Wi-Fi 覆盖全馆']),
    ('餐饮', ['早餐 7:00–10:30', '湖景餐厅，可送到房间', '大堂吧 14:00–22:00']),
    ('休闲', ['无边泳池 8:00–21:00（含儿童浅水区）', '健身房 24 小时', '环湖步道，可租自行车']),
    ('服务', ['免费停车', '行李寄存', '24 小时前台', '洗衣与熨烫（收费）']),
]


def page_faq(handler, q):
    items = ''.join(('<details class="faq-item" open><summary>%s</summary><p>%s</p></details>' if i == 0
                     else '<details class="faq-item"><summary>%s</summary><p>%s</p></details>') % (escape(a), escape(b))
                    for i, (a, b) in enumerate(FAQ))
    body = ('<div class="wrap" style="padding-top:28px">'
            '<div class="crumb"><a href="/">首页</a> / <span>常见问题</span></div>'
            '<h1>常见问题</h1><p class="muted">还有疑问？拨打 400-000-0000，8:00–22:00 有人接听。</p>'
            '<div class="panel faq">' + items + '</div>'
            '<div class="panel"><h2>没有找到答案？</h2>'
            '<p class="muted">直接给酒店留言，你的问题会发送到前台邮箱，通常 1 个工作日内回复。</p>'
            '<p><a class="btn btn-primary" href="/feedback">给酒店留言</a></p></div></div>')
    return guest_shell(handler, '常见问题', body, '')


def page_facilities(handler, q):
    blocks = ''
    for name, items in FACILITIES:
        li = ''.join('<li>%s</li>' % escape(i) for i in items)
        blocks += ('<div class="panel"><h2 style="margin-top:0">%s</h2>'
                   '<ul class="amenities">%s</ul></div>') % (escape(name), li)
    body = ('<div class="wrap" style="padding-top:28px">'
            '<div class="crumb"><a href="/">首页</a> / <span>设施与服务</span></div>'
            '<h1>设施与服务</h1><p class="muted">除洗衣熨烫、接送站等标注收费的项目外，住客免费使用；泳池与健身房凭房卡或报房号进入。</p>'
            + blocks + '</div>')
    return guest_shell(handler, '设施与服务', body, '')


def page_location(handler, q):
    body = ('<div class="wrap" style="padding-top:28px">'
            '<div class="crumb"><a href="/">首页</a> / <span>位置与交通</span></div>'
            '<h1>位置与交通</h1>'
            '<div class="panel"><dl class="kv">'
            '<dt>地址</dt><dd>湖景路 88 号，湖畔度假村</dd>'
            '<dt>高铁站</dt><dd>12 分钟车程，可预约接送（80 元/次）</dd>'
            '<dt>机场</dt><dd>55 分钟车程</dd>'
            '<dt>自驾</dt><dd>沪昆高速湖出口下，沿湖景路直行 3 公里</dd>'
            '<dt>停车</dt><dd>院内免费，不预留车位</dd></dl></div>'
            '<div class="panel"><h2 style="margin-top:0">周边</h2><ul class="amenities">'
            '<li>环湖步道 0 米</li><li>古镇老街 8 公里</li><li>湿地公园 5 公里</li>'
            '<li>高尔夫练习场 6 公里</li></ul></div></div>')
    return guest_shell(handler, '位置与交通', body, '')


def page_policy(handler, q):
    rows = [
        ('入住 / 退房', '入住 14:00 之后，退房 12:00 之前。提前入住与延迟退房视房态而定。'),
        ('取消', '入住日之前可在「我的行程」自助取消，房费全额退回；入住当天及以后请联系前台协商。'),
        ('退款', '房费按原支付渠道退回，支付宝/微信一般 1–3 个工作日到账；会员费一经开通不退款。'),
        ('付款', '支持支付宝与微信支付，下单后 10 分钟内完成支付，超时房间自动释放。'),
        ('儿童', '12 岁以下儿童与成人同住不额外收费；加婴儿床需提前一天告知。'),
        ('宠物', '暂不接待宠物，导盲犬除外。'),
        ('吸烟', '全馆禁烟，包括阳台；违者收取清洁费 300 元。'),
    ]
    trs = ''.join('<tr><th style="width:150px">%s</th><td>%s</td></tr>' % (escape(a), escape(b)) for a, b in rows)
    body = ('<div class="wrap" style="padding-top:28px">'
            '<div class="crumb"><a href="/">首页</a> / <span>入住与取消政策</span></div>'
            '<h1>入住与取消政策</h1>'
            '<div class="panel"><table class="table rules-table">' + trs + '</table></div></div>')
    return guest_shell(handler, '入住与取消政策', body, '')


def page_privacy(handler, q):
    items = [
        ('我们收集什么', '只收集预订必需的信息：姓名、手机号、邮箱，以及你的订单与支付记录。不收集证件号码，不保存银行卡信息。'),
        ('谁能看到你的手机号', '员工端默认掩码显示（如 ***5678）。前台查看完整号码必须填写理由，且该理由会写入不可修改的访问日志。'),
        ('会不会给第三方', '不会出售或共享你的信息。仅在支付、开票、法律要求时，向对应机构提供必要信息。'),
        ('保存多久', '订单与支付记录依法保存 3 年，到期后匿名化处理；营销邮件可随时退订。'),
        ('你的权利', '可致电 400-000-0000 申请查询、更正或删除个人信息，我们会在 15 个工作日内答复。'),
    ]
    rows = ''.join('<div class="panel"><h2 style="margin-top:0">%s</h2><p>%s</p></div>' % (
        escape(a), escape(b)) for a, b in items)
    body = ('<div class="wrap" style="padding-top:28px">'
            '<div class="crumb"><a href="/">首页</a> / <span>隐私说明</span></div>'
            '<h1>隐私说明</h1><p class="muted">最后更新：2026 年 11 月</p>' + rows + '</div>')
    return guest_shell(handler, '隐私说明', body, '')


# ------------------------------------------------------------------ auth
def page_register(handler, q, form=None):
    msg = ''
    if form:
        email = (form.get('email', [''])[0] or '').strip().lower()
        pwd = form.get('password', [''])[0] or ''
        name = (form.get('name', [''])[0] or '').strip()
        phone = (form.get('phone', [''])[0] or '').strip()
        if not re.match(r'^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$', email):
            msg = '邮箱格式不正确。'
        elif len(pwd) < 8 or not re.search(r'[A-Za-z]', pwd) or not re.search(r'\d', pwd):
            msg = '密码至少 8 位，且同时包含字母和数字。'
        elif not name:
            msg = '请填写姓名。'
        else:
            c = db()
            if c.execute('SELECT id FROM users WHERE lower(email)=?', (email,)).fetchone():
                c.close()
                msg = '这个邮箱已经注册过了。'
            else:
                c.execute('INSERT INTO users(email,name,phone,role,password_hash) VALUES(?,?,?,?,?)',
                          (email, name, phone, 'GUEST', hash_password(pwd)))
                c.commit()
                u = c.execute('SELECT * FROM users WHERE email=?', (email,)).fetchone()
                c.close()
                sid = secrets.token_urlsafe(16)
                SESSIONS[sid] = (u['id'], time.time())
                handler.set_cookie('sid', sid)
                handler.redirect('/')
                return ''
    msg_html = alert('warn', msg) if msg else ''
    body = ('<div class="wrap auth">'
            '<div class="auth-intro"><p class="kicker">湖畔度假村 · Holiday Resort</p>'
            '<h1>注册账号，先订下房间。</h1>'
            '<p class="muted">注册后即可下单；订单、凭证与取消都在「我的行程」里自助完成。</p>'
            '<p class="muted small"><a href="/">← 返回首页</a></p></div>'
            '<div class="auth-form"><h2>注册</h2>' + msg_html +
            '<form method="post" action="/register">'
            '<div class="field"><label for="r-name">姓名</label><input id="r-name" name="name" required></div>'
            '<div class="field"><label for="r-mail">邮箱</label><input id="r-mail" name="email" type="email" required></div>'
            '<div class="field"><label for="r-phone">手机（可选）</label><input id="r-phone" name="phone"></div>'
            '<div class="field"><label for="r-pwd">密码</label><input id="r-pwd" name="password" type="password" required>'
            '<p class="muted small">至少 8 位，含字母与数字</p></div>'
            '<button class="btn btn-primary btn-block">注册并登录</button></form>'
            '<p class="muted small"><a href="/login">已有账号，去登录</a></p></div></div>')
    return guest_shell(handler, '注册', body, '')


def page_login(handler, q):
    err = q.get('err', [''])[0]
    msg = alert('warn', '账号或密码不正确。' if err == '1' else
                '尝试次数过多，请 15 分钟后再试。' if err == 'locked' else
                '请先用员工账号登录。' if err == 'staff' else
                '这个账号已停用，请联系管理员。' if err == 'disabled' else '')
    opts = ''.join(f'<option value="{e}">{e} · {ROLE_CN.get(v[2], v[2])}</option>'
                   for e, v in ACCOUNTS.items())
    body = f'''<div class="wrap auth">
  <div class="auth-intro">
    <p class="kicker">湖畔度假村 · Holiday Resort</p>
    <h1>回到湖畔，房间已经留好。</h1>
    <p class="muted">演示账号密码统一为 <b>demo</b>；数据库里存的是 scrypt 哈希，不是明文。</p>
    <p class="muted small"><a href="/">← 返回首页</a></p>
  </div>
  <div class="auth-form">
    <h2>登录</h2>
    {msg}
    <form method="post" action="/login">
      <div class="field"><label for="lg-email">账号</label>
        <input id="lg-email" name="email" list="demo-accounts" autocomplete="username"
               placeholder="guest@demo 或你注册的邮箱" required>
        <datalist id="demo-accounts">{opts}</datalist></div>
      <div class="field"><label for="lg-pwd">密码</label>
        <input id="lg-pwd" name="password" type="password" autocomplete="current-password" required></div>
      <button class="btn btn-primary btn-block">登录</button></form>
    <p class="muted small">还没有账号？<a href="/register">注册新账号</a></p>
  </div></div>'''
    return guest_shell(handler, '登录', body, '')


def page_login_post(handler, form):
    email = form.get('email', [''])[0]
    pwd = form.get('password', [''])[0]
    c = db()
    u = c.execute('SELECT * FROM users WHERE email=?', (email,)).fetchone()
    now = datetime.now()
    if not u:
        # 不存在的账号也执行一次同等代价的哈希，避免用响应时间枚举账号（SEC-06）
        verify_password(pwd or 'x', DUMMY_HASH)
        c.close()
        handler.redirect('/login?err=1'); return ''
    if u['locked_until']:
        try:
            if datetime.fromisoformat(u['locked_until']) > now:
                c.close()
                handler.redirect('/login?err=locked'); return ''
        except ValueError:
            pass
    if (u['status'] or 'ACTIVE') != 'ACTIVE':
        c.close()
        handler.redirect('/login?err=disabled'); return ''
    if not verify_password(pwd, u['password_hash'] or ''):
        fails = (u['failed_attempts'] or 0) + 1
        locked = None
        if fails >= MAX_FAILS:
            locked = (now + timedelta(minutes=LOCK_MINUTES)).isoformat(timespec='seconds')
            fails = 0
        c.execute('UPDATE users SET failed_attempts=?, locked_until=? WHERE id=?', (fails, locked, u['id']))
        c.commit(); c.close()
        handler.redirect('/login?err=1'); return ''
    c.execute('UPDATE users SET failed_attempts=0, locked_until=NULL WHERE id=?', (u['id'],))
    c.commit(); c.close()
    old_sid = handler.cookies.get('sid')     # 重新登录：丢弃这个浏览器原来的会话（SEC-04）
    if old_sid:
        SESSIONS.pop(old_sid, None)
    sid = secrets.token_urlsafe(16)          # 每次登录都换新会话号
    SESSIONS[sid] = (u['id'], time.time())
    if len(SESSIONS) > 2000:                 # 兜底：防止会话表无限增长
        for old in list(SESSIONS)[:len(SESSIONS) - 2000]:
            SESSIONS.pop(old, None)
    handler.set_cookie('sid', sid)
    handler.redirect('/' if u['role'] == 'GUEST' else f'/console/{u["role"].lower()}')
    return ''




# ------------------------------------------------------------------ server
class App(http.server.BaseHTTPRequestHandler):
    server_version = 'Resort/2.0'

    def log_message(self, *a): pass

    @property
    def cookies(self):
        out = {}
        for part in self.headers.get('Cookie', '').split(';'):
            if '=' in part:
                k, v = part.strip().split('=', 1); out[k] = v
        return out

    def send_bytes(self, code, data, ctype='text/html; charset=utf-8', extra=None):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Referrer-Policy', 'same-origin')
        self.send_header('Content-Security-Policy',
                         "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                         "script-src 'self'; form-action 'self'; frame-ancestors 'none'")
        if ctype.split(';')[0] in ('text/css', 'image/svg+xml', 'application/javascript'):
            self.send_header('Cache-Control', 'public, max-age=300')
        for k, v in (extra or {}).items(): self.send_header(k, v)
        if self._cookie: self.send_header('Set-Cookie', self._cookie)
        self.end_headers(); self.wfile.write(data)

    def redirect(self, url):
        self._redirected = True
        self.send_response(302); self.send_header('Location', url)
        if self._cookie: self.send_header('Set-Cookie', self._cookie)
        self.end_headers()

    def set_cookie(self, k, v):
        self._cookie = f'{k}={v}; Path=/; HttpOnly; SameSite=Lax'

    def do_GET(self):
        self._cookie = None
        self._redirected = False
        self.dispatch('GET')

    def do_POST(self):
        self._cookie = None
        self._redirected = False
        self.dispatch('POST')

    def dispatch(self, method):
        p = urlparse(self.path); path, q = p.path, parse_qs(p.query)
        # SEC-03：跨站 POST 一律拒绝。浏览器会带 Origin/Referer；同源不带时放行（curl/测试）。
        if method == 'POST':
            origin = self.headers.get('Origin') or ''
            referer = self.headers.get('Referer') or ''
            site = self.headers.get('Sec-Fetch-Site') or ''
            host = self.headers.get('Host') or ''
            def same(origin_like):
                try:
                    return urlparse(origin_like).netloc == host
                except Exception:
                    return False
            if site == 'cross-site':
                self.send_bytes(403, b'cross-site POST is not allowed', 'text/plain'); return ''
            if origin and not same(origin):
                self.send_bytes(403, b'cross-site POST is not allowed', 'text/plain'); return ''
            if (not origin) and referer and not same(referer):
                self.send_bytes(403, b'cross-site POST is not allowed', 'text/plain'); return ''
            # 请求体上限 1 MiB（SEC-08）
            try:
                length = int(self.headers.get('Content-Length', 0))
            except ValueError:
                length = 0
            if length > 1024 * 1024:
                self.close_connection = True
                self.send_bytes(413, b'request body too large', 'text/plain'); return ''
        form = {}
        if method == 'POST':
            n = int(self.headers.get('Content-Length', 0))
            form = parse_qs(self.rfile.read(n).decode('utf-8'), keep_blank_values=True)
        # 会改状态的路径不接受 GET：避免一个链接或预取就把订单办了入住
        mutating = ('/cancel/', '/console/front_desk/checkin/', '/console/front_desk/checkout/',
                    '/console/housekeeping/done/', '/console/bookings/cancel/',
                    '/console/staff/toggle/', '/console/staff/reset/')
        if method == 'GET' and path.startswith(mutating):
            html = error_page('这个操作需要提交表单',
                              '请回到控制台页面，用页面上的按钮完成操作。',
                              '/console/front_desk', '返回工作台')
            self.send_bytes(405, html.encode('utf-8')); return ''
        try:
            release_expired()
            html = self.route(method, path, q, form)
        except (ValueError, TypeError) as e:
            html = error_page('参数不正确',
                              '链接里的日期、房号或房型无法识别，请从首页重新搜索。',
                              '/', '回到首页')
            self.send_bytes(400, html.encode('utf-8')); return ''
        except OverflowError:
            html = error_page('参数不正确', '链接里的编号超出范围。', '/', '回到首页')
            self.send_bytes(400, html.encode('utf-8')); return ''
        except Exception as e:
            try:
                import logging
                logging.basicConfig(filename=os.path.join(BASE, 'app.log'),
                                    level=logging.ERROR,
                                    format='%(asctime)s %(levelname)s %(message)s')
                logging.exception('request failed: %s %s', method, path)
            except Exception:
                pass
            page = error_page('这页暂时打不开',
                              '订单与库存没有受到影响，请稍后重试。', '/', '回到首页')
            self.send_bytes(500, page.encode('utf-8')); return
        if html is not None and not getattr(self, '_redirected', False):
            self.send_bytes(200, html.encode('utf-8'))

    def route(self, m, path, q, form):
        if path.startswith('/static/'):
            rel = path[len('/static/'):]
            # 只允许 static 目录内的普通文件：拒绝绝对路径、盘符、反斜杠、穿越与 NUL
            if (not rel or rel.startswith('/') or rel.startswith('\\') or ':' in rel
                    or '\\' in rel or '\x00' in rel or rel.startswith('..')):
                self.send_bytes(404, b'not found', 'text/plain'); return None
            base = os.path.realpath(os.path.join(BASE, 'static'))
            f = os.path.realpath(os.path.join(base, rel.replace('/', os.sep)))
            if not (f == base or f.startswith(base + os.sep)) or not os.path.isfile(f):
                self.send_bytes(404, b'not found', 'text/plain'); return None
            if not os.path.exists(f) and rel in ('app.css', 'style.css'):
                f = os.path.join(BASE, 'static', 'app.css')
            if not os.path.exists(f):
                self.send_bytes(404, b'not found', 'text/plain'); return None
            ext = os.path.splitext(f)[1].lower()
            ctype = {'.css': 'text/css; charset=utf-8', '.html': 'text/html; charset=utf-8', '.svg': 'image/svg+xml',
                     '.jpg': 'image/jpeg', '.png': 'image/png', '.webp': 'image/webp',
                     '.js': 'application/javascript; charset=utf-8'}.get(ext, 'application/octet-stream')
            self.send_bytes(200, open(f, 'rb').read(), ctype); return None
        if path in ('/static/app.css', '/static/style.css'):
            name = 'app.css' if path.endswith('app.css') else 'style.css'
            f = os.path.join(BASE, 'static', name)
            if not os.path.exists(f):
                f = os.path.join(BASE, 'static', 'app.css')
            self.send_bytes(200, open(f, 'rb').read(), 'text/css; charset=utf-8'); return None
        if path == '/health':
            try:
                cc = db(); cc.execute('SELECT 1').fetchone(); cc.close()
                ok = True
            except Exception:
                ok = False
            self.send_bytes(200 if ok else 503,
                            ('{"status":"ok"}' if ok else '{"status":"down"}').encode(),
                            'application/json'); return None
        if path == '/': return page_home(self, q)
        if path == '/search': return page_search(self, q)
        if path.startswith('/room/'): return page_room(self, int(path.split('/')[2]))
        if path == '/book' and m == 'POST': return page_book(self, form)
        if path.startswith('/pay/') and m == 'GET': return page_pay(self, int(path.split('/')[2]), q)
        if path.startswith('/pay/') and m == 'POST': return page_pay_post(self, int(path.split('/')[2]), form)
        if path == '/my': return page_my(self, q)
        if path.startswith('/bookings/') and m == 'GET': return page_receipt(self, int(path.split('/')[2]))
        if path == '/waitlist' and m == 'POST': return page_waitlist_post(self, form)
        if path.startswith('/review/') and m == 'POST': return page_review_post(self, int(path.split('/')[2]), form)
        if path.startswith('/cancel/') and m == 'POST': return page_cancel(self, int(path.split('/')[2]))
        if path == '/member' and m == 'GET': return page_member(self, q)
        if path == '/member' and m == 'POST': return page_member_post(self)
        if path == '/feedback' and m == 'GET': return page_feedback(self, q)
        if path == '/feedback' and m == 'POST': return page_feedback(self, q, form)
        if path == '/faq': return page_faq(self, q)
        if path == '/facilities': return page_facilities(self, q)
        if path == '/location': return page_location(self, q)
        if path == '/policy': return page_policy(self, q)
        if path == '/privacy': return page_privacy(self, q)
        if path == '/register' and m == 'GET': return page_register(self, q)
        if path == '/register' and m == 'POST': return page_register(self, q, form)
        if path == '/login' and m == 'GET': return page_login(self, q)
        if path == '/login' and m == 'POST': return page_login_post(self, form)
        if path == '/logout':
            if m != 'POST':
                self.send_bytes(405, b'logout requires POST', 'text/plain'); return None
            sid = self.cookies.get('sid')
            SESSIONS.pop(sid, None)          # 只结束当前会话；其他设备不受影响
            self.set_cookie('sid', ''); self.redirect('/'); return None
        if path == '/console/front_desk': return page_frontdesk(self, q)
        if path.startswith('/console/front_desk/checkin/'): return page_checkin(self, int(path.split('/')[4]))
        if path.startswith('/console/front_desk/checkout/'): return page_checkout(self, int(path.split('/')[4]))
        if path == '/console/front_desk/guests': return page_guests(self, q)
        if path == '/reveal' and m == 'POST': return page_reveal(self, form)
        if path == '/console/housekeeping': return page_housekeeping(self, q)
        if path.startswith('/console/housekeeping/done/'): return page_hk_done(self, int(path.split('/')[4]))
        if path == '/console/bookings': return page_bookings(self, q)
        if path == '/console/waitlist': return page_waitlist_staff(self)
        if path.startswith('/console/bookings/cancel/'): return page_cancel_staff(self, int(path.split('/')[4]))
        if path == '/console/rooms': return page_rooms_calendar(self, q)
        if path == '/console/rooms/manage':
            return page_rooms_manage(self, q, form if m == 'POST' else None)
        if path == '/console/staff': return page_staff_accounts(self, q)
        if path.startswith('/console/staff/toggle/'): return page_staff_toggle(self, int(path.split('/')[4]))
        if path.startswith('/console/staff/reset/'): return page_staff_reset(self, int(path.split('/')[4]))
        if path == '/console/manager': return page_manager(self)
        if path == '/console/manager/rates': return page_rates(self, q, form if m == 'POST' else None)
        if path == '/console/manager/audit': return page_audit(self)
        if path == '/console/manager/reminders':
            return page_reminders(self, form if m == 'POST' else None)
        if path == '/console/manager/feedback': return page_manager_feedback(self, q)
        if path.startswith('/console/manager/feedback/resend/') and m == 'POST':
            return page_feedback_resend(self, int(path.split('/')[5]))
        if path == '/export':
            if m != 'POST':
                self.send_bytes(405, b'export requires POST', 'text/plain'); return None
            return page_export(self, form)
        page = error_page('404 · 页面不存在',
                          '这个地址不存在，可能是链接过期了。', '/', '回到首页')
        self.send_bytes(404, page.encode('utf-8')); return None


def main():
    init_db()
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    with socketserver.ThreadingTCPServer((HOST, PORT), App) as s:
        print(f'http://{HOST}:{PORT}')
        s.serve_forever()


if __name__ == '__main__':
    main()
