# -*- coding: utf-8 -*-
"""下载酒店图片：优先直连，失败再走 127.0.0.1:7897 代理。"""
import os, ssl, sys, urllib.request, json

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, 'static', 'img', 'photos')
os.makedirs(OUT, exist_ok=True)

TARGETS = [
    ('hero.jpg', 'https://images.unsplash.com/photo-1571896349842-33c89424de2d?w=1800&q=80'),
    ('room-1.jpg', 'https://images.unsplash.com/photo-1611892440504-42a792e24d32?w=1400&q=80'),
    ('room-2.jpg', 'https://images.unsplash.com/photo-1590490360182-c33d57733427?w=1400&q=80'),
    ('room-3.jpg', 'https://images.unsplash.com/photo-1560448204-e02f11c3d0e2?w=1400&q=80'),
    ('exp-breakfast.jpg', 'https://images.unsplash.com/photo-1533089860892-a7c6f0a88666?w=1200&q=80'),
    ('exp-pool.jpg', 'https://images.unsplash.com/photo-1571003123894-1f0594d2b5d9?w=1200&q=80'),
]

ctx = ssl.create_default_context()
proxy = 'http://127.0.0.1:7897'


def fetch(url):
    req = urllib.request.Request(url, headers={
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)',
        'Accept': 'image/avif,image/webp,image/jpeg,*/*'})
    for opener, label in [
        (urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx)), 'direct'),
        (urllib.request.build_opener(urllib.request.ProxyHandler({'http': proxy, 'https': proxy}),
                                     urllib.request.HTTPSHandler(context=ctx)), 'proxy'),
    ]:
        try:
            with opener.open(req, timeout=25) as r:
                data = r.read()
                if len(data) > 20000 and data[:2] in (b'\xff\xd8', b'\x89P'):
                    return data, label, r.headers.get('Content-Type', '')
        except Exception as e:
            last = '%s: %s' % (type(e).__name__, str(e)[:70])
    return None, 'fail', last if 'last' in dir() else ''


ok = 0
for name, url in TARGETS:
    data, how, info = fetch(url)
    if data:
        with open(os.path.join(OUT, name), 'wb') as f:
            f.write(data)
        print('OK  %-20s %6.1f KB  via %s' % (name, len(data) / 1024, how))
        ok += 1
    else:
        print('FAIL %-19s %s' % (name, info))
print('成功 %d / %d' % (ok, len(TARGETS)))
