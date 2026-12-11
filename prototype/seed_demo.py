#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成一套可现场演示的数据：今日到店、在住、已完成、候补、会员到期。

用法（服务已启动过一次、resort.db 已存在时执行）：
    python seed_demo.py

脚本只追加演示数据，不动已有订单；重复执行会先清掉自己上次插入的
DEMO 标记数据，因此可以反复跑。
"""
import hashlib, os, sqlite3, sys
from datetime import date, datetime, timedelta

BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(BASE, 'resort.db')
PW_N, PW_R, PW_P = 2 ** 14, 8, 1
MARK = '[DEMO]'


def hash_password(pw):
    salt = os.urandom(16)
    dk = hashlib.scrypt(pw.encode('utf-8'), salt=salt, n=PW_N, r=PW_R, p=PW_P, dklen=32)
    return 'scrypt$%d$%d$%d$%s$%s' % (PW_N, PW_R, PW_P, salt.hex(), dk.hex())


def iso(d):
    return d.isoformat()


def main():
    if not os.path.exists(DB):
        print('找不到 resort.db，请先运行一次 python app.py 再执行本脚本。')
        return 1
    c = sqlite3.connect(DB, timeout=20)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA foreign_keys = ON')
    today = date.today()

    # ---- 0. 清理上次的演示数据 ----
    old = c.execute("SELECT id FROM booking WHERE cancel_reason LIKE ?", (MARK + '%',)).fetchall()
    for r in old:
        c.execute('DELETE FROM booking_item WHERE booking_id=?', (r['id'],))
        c.execute('DELETE FROM booking_event WHERE booking_id=?', (r['id'],))
        c.execute('DELETE FROM payment WHERE booking_id=?', (r['id'],))
        c.execute('DELETE FROM reminder_job WHERE booking_id=?', (r['id'],))
        c.execute('DELETE FROM review WHERE booking_id=?', (r['id'],))
        c.execute('DELETE FROM booking WHERE id=?', (r['id'],))
    c.execute("DELETE FROM waitlist WHERE user_id IN "
              "(SELECT id FROM users WHERE email IN ('guest@demo','member@demo','expired@demo'))")
    # bench.py 被强杀时可能留下 200 间基准房，清掉
    c.execute("DELETE FROM room_inventory WHERE room_id IN (SELECT id FROM room WHERE type_id=9900)")
    c.execute("DELETE FROM room WHERE type_id=9900")
    c.execute("DELETE FROM room_type WHERE id=9900")

    # ---- 1. 演示账号：会员到期与在会 ----
    guest = c.execute("SELECT * FROM users WHERE email='guest@demo'").fetchone()
    if not guest:
        print('缺少 guest@demo，数据库不完整。')
        return 1
    for email, name, days_ago in [('member@demo', '会员·周', 60), ('expired@demo', '过期·吴', 400)]:
        row = c.execute('SELECT id FROM users WHERE email=?', (email,)).fetchone()
        paid = iso(today - timedelta(days=days_ago))
        if row:
            c.execute("UPDATE users SET is_member=1, fee_paid_at=?, password_hash=? WHERE id=?",
                      (paid, hash_password('demo'), row['id']))
        else:
            c.execute("INSERT INTO users(email,name,phone,role,is_member,fee_paid_at,password_hash) "
                      "VALUES(?,?,?,?,?,?,?)",
                      (email, name, '1350000%04d' % (days_ago % 10000), 'GUEST', 1, paid, hash_password('demo')))
    member = c.execute("SELECT * FROM users WHERE email='member@demo'").fetchone()

    # ---- 2. 房型与房间 ----
    types = {r['id']: r for r in c.execute('SELECT * FROM room_type')}
    rooms = c.execute('SELECT * FROM room ORDER BY id').fetchall()
    if not rooms or not types:
        print('房型或房间为空，请先运行 app.py 完成初始化。')
        return 1

    def take_room(room_id, f, t, status):
        """占用 room_id 在 [f,t) 每晚的库存，返回 inventory id 列表。"""
        ids = []
        d = date.fromisoformat(f)
        while d < date.fromisoformat(t):
            row = c.execute('SELECT id,status FROM room_inventory WHERE room_id=? AND date=?',
                            (room_id, iso(d))).fetchone()
            if not row:
                c.execute('INSERT INTO room_inventory(room_id,date,status) VALUES(?,?,?)',
                          (room_id, iso(d), status))
                ids.append(c.execute('SELECT id FROM room_inventory WHERE room_id=? AND date=?',
                                     (room_id, iso(d))).fetchone()['id'])
            else:
                if row['status'] == 'AVAILABLE':
                    c.execute('UPDATE room_inventory SET status=? WHERE id=?', (status, row['id']))
                ids.append(row['id'])
            d += timedelta(days=1)
        return ids

    def make_booking(uid, room_id, tid, f, t, status, amount, disc=0, pay=True, note='', inv='BOOKED'):
        bid = c.execute(
            'INSERT INTO booking(user_id,type_id,check_in,check_out,rooms,amount,status,created_at,'
            'paid_at,confirmed_at,discount,cancel_reason) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
            (uid, tid, f, t, 1, amount, status, datetime.now().isoformat(timespec='seconds'),
             datetime.now().isoformat(timespec='seconds'), datetime.now().isoformat(timespec='seconds'),
             disc, MARK + note)).lastrowid
        for inv_id in take_room(room_id, f, t, inv):
            c.execute('INSERT OR IGNORE INTO booking_item(booking_id,inventory_id) VALUES(?,?)', (bid, inv_id))
        c.execute('INSERT INTO booking_event(booking_id,from_status,to_status,actor,at) VALUES(?,?,?,?,?)',
                  (bid, None, 'PENDING', 'guest', datetime.now().isoformat(timespec='seconds')))
        c.execute('INSERT INTO booking_event(booking_id,from_status,to_status,actor,at) VALUES(?,?,?,?,?)',
                  (bid, 'PENDING', 'CONFIRMED', 'system', datetime.now().isoformat(timespec='seconds')))
        if pay:
            c.execute('INSERT OR IGNORE INTO payment(booking_id,kind,amount,status,txn_id,idempotency_key,'
                      'created_at,method) VALUES(?,?,?,?,?,?,?,?)',
                      (bid, 'ROOM', amount, 'PAID', 'TXN%d' % bid, 'BK%d-ROOM' % bid,
                       datetime.now().isoformat(timespec='seconds'), 'ALIPAY'))
        return bid

    # 今日到店 2 单（前台可直接办入住）
    b1 = make_booking(guest['id'], rooms[0]['id'], rooms[0]['type_id'],
                      iso(today), iso(today + timedelta(days=2)), 'CONFIRMED',
                      types[rooms[0]['type_id']]['nightly_rate'] * 2, note='arrival-1')
    b2 = make_booking(member['id'], rooms[2]['id'], rooms[2]['type_id'],
                      iso(today), iso(today + timedelta(days=1)), 'CONFIRMED',
                      int(round(types[rooms[2]['type_id']]['nightly_rate'] * 0.9)), 10, note='arrival-2')
    # 在住 1 单
    b3 = make_booking(guest['id'], rooms[1]['id'], rooms[1]['type_id'],
                      iso(today - timedelta(days=1)), iso(today + timedelta(days=1)), 'CHECKED_IN',
                      types[rooms[1]['type_id']]['nightly_rate'] * 2, note='inhouse', inv='OCCUPIED')
    # 已完成 1 单（可现场评价）
    b4 = make_booking(guest['id'], rooms[4]['id'], rooms[4]['type_id'],
                      iso(today - timedelta(days=6)), iso(today - timedelta(days=4)), 'COMPLETED',
                      types[rooms[4]['type_id']]['nightly_rate'] * 2, note='completed')

    # ---- 3. 候补：把家庭套房某三天占满，再挂一条候补 ----
    suite_id = 3 if 3 in types else list(types)[-1]
    suite_rooms = [r['id'] for r in rooms if r['type_id'] == suite_id]
    wf = today + timedelta(days=20)
    wt = wf + timedelta(days=2)
    for rid in suite_rooms:
        take_room(rid, iso(wf), iso(wt), 'BOOKED')
    c.execute('INSERT OR IGNORE INTO waitlist(user_id,type_id,from_date,to_date,created_at,state) '
              'VALUES(?,?,?,?,?,?)',
              (guest['id'], suite_id, iso(wf), iso(wt),
               datetime.now().isoformat(timespec='seconds'), 'WAITING'))

    # 在住 / 已完成的状态事件，以及每笔已付款订单的提醒任务
    now_iso = datetime.now().isoformat(timespec='seconds')
    for bid, frm, to in ((b3, 'CONFIRMED', 'CHECKED_IN'), (b4, 'CHECKED_IN', 'COMPLETED')):
        c.execute('INSERT INTO booking_event(booking_id,from_status,to_status,actor,at) VALUES(?,?,?,?,?)',
                  (bid, frm, to, 'front_desk', now_iso))
    for b in c.execute("SELECT id, check_in FROM booking WHERE cancel_reason LIKE ?", (MARK + '%',)).fetchall():
        send = (datetime.fromisoformat(b['check_in']).replace(hour=14, minute=0)) - timedelta(hours=24)
        c.execute('INSERT OR REPLACE INTO reminder_job(booking_id,send_at,state) VALUES(?,?,?)',
                  (b['id'], send.isoformat(timespec='minutes'), 'QUEUED'))

    c.commit()
    # ---- 4. 汇总 ----
    print('演示数据已写入：')
    for label, bid, f, st in [('今日到店（客人）', b1, iso(today), 'CONFIRMED'),
                              ('今日到店（会员）', b2, iso(today), 'CONFIRMED'),
                              ('在住', b3, iso(today - timedelta(days=1)), 'CHECKED_IN'),
                              ('已完成（可评价）', b4, iso(today - timedelta(days=6)), 'COMPLETED')]:
        print('  %-18s 订单 #%-3d %s  %s' % (label, bid, f, st))
    print('  候补              房型 %d  %s → %s  WAITING' % (suite_id, iso(wf), iso(wt)))
    print('  账号 member@demo（在会）/ expired@demo（会员已过期），密码 demo')
    c.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
