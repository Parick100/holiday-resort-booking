#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""性能基线：把数据库临时扩到 200 间房 × 90 天，量测搜索接口的响应时间。

用法：
    python bench.py                 # 默认 http://127.0.0.1:8765
    python bench.py --base http://127.0.0.1:8765 --rounds 30

做法：直接往运行中的 resort.db 插入一个临时房型 + 200 间房 + 90 天库存，
量完在 finally 里删干净，不影响演示数据。SRS 的目标是「200 间房、90 天、
≤2 秒」，这里给出 p50 / p95 / max 三个数。
"""
import argparse, os, sqlite3, statistics, sys, time, urllib.request
from datetime import date, timedelta

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(BASE_DIR, 'resort.db')
BENCH_TYPE = 9900
ROOMS = 200
DAYS = 90


def seed():
    c = sqlite3.connect(DB, timeout=20)
    c.execute('PRAGMA foreign_keys = ON')
    c.execute("DELETE FROM room_type WHERE id=?", (BENCH_TYPE,))
    c.execute("INSERT INTO room_type(id,name,capacity,nightly_rate,description,photo) "
              "VALUES(?,?,?,?,?,?)", (BENCH_TYPE, '性能测试房型', 2, 400, 'bench', '/static/img/room-standard.svg'))
    first_inv = None
    for i in range(1, ROOMS + 1):
        rid = 900000 + i
        c.execute("INSERT INTO room(id,room_no,type_id,status) VALUES(?,?,?,?)",
                  (rid, 'B%03d' % i, BENCH_TYPE, 'AVAILABLE'))
        for k in range(DAYS):
            d = (date.today() + timedelta(days=k)).isoformat()
            cur = c.execute("INSERT INTO room_inventory(room_id,date,status) VALUES(?,?,?)",
                            (rid, d, 'AVAILABLE'))
            if first_inv is None:
                first_inv = cur.lastrowid
    c.commit()
    n = c.execute("SELECT COUNT(*) FROM room_inventory i JOIN room r ON r.id=i.room_id "
                  "WHERE r.type_id=?", (BENCH_TYPE,)).fetchone()[0]
    c.close()
    return n


def cleanup():
    c = sqlite3.connect(DB, timeout=20)
    c.execute('PRAGMA foreign_keys = ON')
    c.execute("DELETE FROM room_inventory WHERE room_id IN (SELECT id FROM room WHERE type_id=?)", (BENCH_TYPE,))
    c.execute("DELETE FROM room WHERE type_id=?", (BENCH_TYPE,))
    c.execute("DELETE FROM room_type WHERE id=?", (BENCH_TYPE,))
    c.commit()
    left = c.execute("SELECT COUNT(*) FROM room WHERE type_id=?", (BENCH_TYPE,)).fetchone()[0]
    c.close()
    return left


def timed(url, timeout=30):
    t0 = time.perf_counter()
    with urllib.request.urlopen(url, timeout=timeout) as r:
        body = r.read()
        code = r.status
    return (time.perf_counter() - t0) * 1000.0, code, len(body)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--base', default='http://127.0.0.1:8765')
    ap.add_argument('--rounds', type=int, default=30)
    args = ap.parse_args()

    f = (date.today() + timedelta(days=7)).isoformat()
    t = (date.today() + timedelta(days=10)).isoformat()
    url = '%s/search?from=%s&to=%s&rooms=1&type=%d' % (args.base, f, t, BENCH_TYPE)

    print('清理上次残留并插入基准数据：%d 间房 × %d 天 …' % (ROOMS, DAYS))
    cleanup()
    n = seed()
    print('库存行数：%d' % n)
    try:
        ms0, code, size = timed(url)
        print('预热请求：%d %.0f ms %d bytes' % (code, ms0, size))
        samples = []
        for _ in range(args.rounds):
            ms, code, _ = timed(url)
            if code != 200:
                print('非 200 响应：%s，终止' % code)
                return 2
            samples.append(ms)
        p50 = statistics.median(samples)
        srt = sorted(samples)
        p95 = srt[max(0, int(round(0.95 * len(srt))) - 1)]
        print('')
        print('搜索接口，200 间房 / 90 天库存：')
        print('  样本数      %d' % len(samples))
        print('  p50         %.0f ms' % p50)
        print('  p95         %.0f ms' % p95)
        print('  max         %.0f ms' % max(samples))
        print('  SRS 目标    ≤ 2000 ms  ->  %s' % ('PASS' if p95 <= 2000 else 'FAIL'))
        return 0 if p95 <= 2000 else 1
    finally:
        left = cleanup()
        print('清理完成，残留基准房间：%d' % left)


if __name__ == '__main__':
    sys.exit(main())
