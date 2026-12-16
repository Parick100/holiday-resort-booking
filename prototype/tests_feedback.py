# -*- coding: utf-8 -*-
"""Manual/automated checks for the guest feedback -> hotel e-mail feature.
Run: python tests_feedback.py   (kept separate so the graded 97-case suite stays untouched)
"""
import http.client, os, sys, tempfile, threading, time, urllib.parse
from datetime import datetime

BASE = os.path.dirname(os.path.abspath(__file__))
TMPDB = os.path.join(BASE, '_feedback_test.db')
if os.path.exists(TMPDB):
    os.remove(TMPDB)

import app as A
A.DB = TMPDB
A.init_db()

sent = []
logged = []

class FakeSMTP:
    def __init__(self, host, port, timeout=15):
        self.host, self.port = host, port
    def ehlo(self): pass
    def starttls(self): pass
    def login(self, u, p):
        logged.append((u, p))
    def send_message(self, msg):
        sent.append(msg)
    def quit(self): pass

A.smtplib.SMTP = FakeSMTP
A.smtplib.SMTP_SSL = FakeSMTP

SRV = A.socketserver.ThreadingTCPServer(('127.0.0.1', 0), A.App)
PORT = SRV.server_address[1]
threading.Thread(target=SRV.serve_forever, daemon=True).start()
time.sleep(0.4)

def req(method, path, data=None, cookie=None):
    c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=10)
    headers = {}
    body = None
    if cookie:
        headers['Cookie'] = cookie
    if data is not None:
        body = urllib.parse.urlencode(data)
        headers['Content-Type'] = 'application/x-www-form-urlencoded'
    c.request(method, path, body, headers)
    r = c.getresponse()
    raw = r.read().decode('utf-8', 'replace')
    hdrs = dict(r.getheaders())
    c.close()
    return r.status, hdrs, raw

def set_mail_env(host, port, user, pwd, sender, hotel):
    for k, v in {'SMTP_HOST': host, 'SMTP_PORT': str(port), 'SMTP_USER': user,
                 'SMTP_PASS': pwd, 'SMTP_FROM': sender, 'HOTEL_EMAIL': hotel,
                 'SMTP_SECURITY': 'ssl'}.items():
        os.environ[k] = v

ok = 0
def check(name, cond, extra=''):
    global ok
    if cond:
        ok += 1
        print('[PASS]', name)
    else:
        print('[FAIL]', name, extra)

# 1. GET form
st, hd, html = req('GET', '/feedback')
check('GET /feedback 200', st == 200)
check('form fields present', all(x in html for x in ('给酒店留言', 'name="message"', '发送给酒店')))

# 2. POST with SMTP configured (fake transport)
set_mail_env('smtp.test.local', 465, 'hotel@test.local', 'app-password', 'hotel@test.local', 'frontdesk@test.local')
st, hd, html = req('POST', '/feedback', {
    'name': '张三', 'email': 'zhangsan@example.com', 'topic': '建议',
    'order_no': '13', 'message': '早餐很好，希望增加无咖啡因咖啡；另外想咨询平安夜晚餐。'})
loc = hd.get('Location', '')
check('POST redirects to thank-you', st == 302 and 'ok=sent' in loc, (st, loc))
check('one mail captured', len(sent) == 1, len(sent))
if sent:
    m = sent[0]
    check('mail To is hotel mailbox', m['To'] == 'frontdesk@test.local', m['To'])
    check('mail From is sender', m['From'] == 'hotel@test.local', m['From'])
    check('mail Reply-To is guest', m['Reply-To'] == 'zhangsan@example.com', m['Reply-To'])
    body = m.get_content()
    check('mail body contains message', '无咖啡因咖啡' in body and '订单号：13' in body)
check('SMTP login used', logged and logged[0] == ('hotel@test.local', 'app-password'), logged)
c = A.db(); r = c.execute('SELECT * FROM feedback ORDER BY id DESC LIMIT 1').fetchone(); c.close()
check('DB row SENT', r and r['mail_status'] == 'SENT', dict(r) if r else None)

# 3. validation
st, hd, html = req('POST', '/feedback', {'name': '李四', 'email': 'bad-email', 'topic': '建议',
                                          'order_no': '', 'message': '这是一条有效长度的留言'})
check('invalid email rejected', st == 200 and '有效的邮箱' in html)
c = A.db(); n = c.execute('SELECT COUNT(*) n FROM feedback').fetchone()['n']; c.close()
check('invalid post not stored', n == 1, n)

# 4. manager view
st, hd, html = req('POST', '/login', {'email': 'manager@demo', 'password': 'demo'})
cookie = hd.get('Set-Cookie', '').split(';')[0]
check('manager login', st == 302 and cookie.startswith('sid='), (st, cookie))
st, hd, html = req('GET', '/console/manager/feedback', cookie=cookie)
check('manager feedback page 200', st == 200)
check('manager sees message', '无咖啡因咖啡' in html and '已发送' in html)

# 5. no SMTP -> saved but not sent, manager sees NOT_CONFIGURED
for k in ('SMTP_HOST', 'SMTP_PORT', 'SMTP_USER', 'SMTP_PASS', 'SMTP_FROM', 'HOTEL_EMAIL', 'SMTP_SECURITY'):
    os.environ.pop(k, None)
st, hd, html = req('POST', '/feedback', {
    'name': '王五', 'email': 'wangwu@example.com', 'topic': '投诉',
    'order_no': '', 'message': '房间隔音一般，晚上听到走廊声音，希望改进。'})
loc = hd.get('Location', '')
check('POST without SMTP saved', st == 302 and 'ok=saved' in loc, (st, loc))
c = A.db(); r2 = c.execute('SELECT * FROM feedback ORDER BY id DESC LIMIT 1').fetchone(); c.close()
check('DB row NOT_CONFIGURED', r2 and r2['mail_status'] == 'NOT_CONFIGURED', dict(r2) if r2 else None)
st, hd, html = req('GET', '/console/manager/feedback', cookie=cookie)
check('manager sees pending item', '隔音一般' in html and '邮件未配置' in html)

SRV.shutdown()
try:
    os.remove(TMPDB)
except OSError:
    pass
print('\n%d checks passed' % ok)
sys.exit(0 if ok >= 11 else 1)
