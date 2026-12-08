#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一致性备份：用 SQLite 的 backup API 在线复制，再校验文件可读。

用法： python backup.py [目标目录]
说明： 直接 copy resort.db 在写入压力下可能拿到损坏副本；backup API 会拿到一致快照。
"""
import os, sqlite3, sys, time

BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(BASE, 'resort.db')
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(BASE, 'backups')
os.makedirs(OUT, exist_ok=True)


def main():
    if not os.path.exists(DB):
        print('没有 resort.db 可备份')
        return 2
    stamp = time.strftime('%Y%m%d-%H%M%S')
    dst_path = os.path.join(OUT, 'resort-%s.db' % stamp)
    src = sqlite3.connect(DB, timeout=10)
    dst = sqlite3.connect(dst_path)
    try:
        src.backup(dst)
    finally:
        dst.close(); src.close()
    # 校验：完整性 + 关键表行数
    chk = sqlite3.connect(dst_path)
    try:
        ok = chk.execute('PRAGMA integrity_check').fetchone()[0]
        users = chk.execute('SELECT COUNT(*) FROM users').fetchone()[0]
        bookings = chk.execute('SELECT COUNT(*) FROM booking').fetchone()[0]
    finally:
        chk.close()
    size = os.path.getsize(dst_path)
    print('%s  integrity=%s  users=%d bookings=%d  %.1f KB' % (dst_path, ok, users, bookings, size / 1024.0))
    return 0 if ok == 'ok' else 1


if __name__ == '__main__':
    sys.exit(main())
