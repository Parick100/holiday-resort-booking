# Holiday Resort Booking System

CS1530 Software Engineering group project (SCUPI, 2026/2027 Semester 1), Group 7.
A working prototype of a resort booking system plus the four stage deliverables.

**Status:** 97 automated cases (97/97 passing), 31 functional defects and 15 security findings closed,
search p95 14 ms on 200 rooms / 18 000 inventory rows, verified at 1440 / 1024 / 390 px.

## Live demo (public HTTPS)

```bat
cd prototype
start_public.bat
```

This starts the site on `http://127.0.0.1:8765` and opens a Cloudflare quick tunnel; look for the
`https://<name>.trycloudflare.com` line in the window. The quick-tunnel hostname is issued per start, so it
changes every time; the host machine must stay on while the link is used. For a fixed production address,
run a named Cloudflare tunnel with your own domain instead.

## Repository layout

```
prototype/            runnable application and its automated test suite
  app.py              single-file server: routes, domain logic, SQLite (about 2 600 lines)
  tests.py            97 automated cases (standard library only)
  bench.py            performance baseline: 200 rooms x 90 days, cleans up after itself
  seed_demo.py        builds today's demo data (arrivals, in-house, completed, waitlist)
  backup.py           online consistent snapshot + integrity check
  start_public.bat    local server + public HTTPS quick tunnel (Windows)
  static/             hand-written CSS and JS, SVG art, real photographs
docs/                 final deliverables (PDF) + mobile screenshots
  Stage1-Requirements.pdf
  Stage2-Design.pdf
  Stage3-Test-Report.pdf
  Stage4-Final-Report.pdf        final report, 18 pages (within the 18-page limit)
  Stage4-Slides.pdf              12-slide final presentation (PDF export)
  Final-Report-Materials-CN.pdf
  mobile/                        screenshots at 390 px (home, search, console)
evidence/test_run.log raw output of the last full test run
```

## Quick start (local only)

```bash
cd prototype
python app.py                 # serves http://127.0.0.1:8765
python seed_demo.py           # optional: today's arrivals, in-house guest, waitlist entry
```

Demo accounts, password `demo` for all:

| Account | Role | Lands on |
| --- | --- | --- |
| `guest@demo` | guest | booking site |
| `front@demo` | front desk | arrivals / departures |
| `house@demo` | housekeeping | room status |
| `manager@demo` | manager | dashboard, rates, export, waitlist |
| `member@demo` | member (active) | member price everywhere |
| `expired@demo` | member (expired) | price reverts to list |

## Mobile

The booking site is single-column below 640 px with a scrolling photo strip, a full-width search card and a
sticky price bar. The staff console turns its sidebar into a horizontal navigation strip (退出登录 first),
stacks the filter form, and keeps wide tables in their own scroll container with a "左右滑动查看全部列"
hint. Layouts were checked at 1440, 1024 and 390 px; screenshots are in `docs/mobile/`.

## Presenting the deck

docs/Stage4-Slides.pdf (12 pages) and docs/Stage4-Slides-Editable.pptx   native, editable 12-slide deck are the static exports.
docs/Website-Demo-Runbook.pdf is the 3-minute / 5-minute live walkthrough, including the feedback-to-e-mail step.
The interactive version lives in Stage4/slides-html/index.html: open it in a browser, use ←/→ or the
scroll wheel to page, P for presenter mode (notes, timer, next-slide preview), ESC for the grid,
B for low-power mode. Total planned speaking time is 13.1 minutes.

## Room catalogue, payment QR and check-in confirmation

The resort now offers **seven room types** (from ¥380 to ¥1,280 per night, 14 rooms in total):
standard twin, deluxe king, family suite, lake-view king, family-themed room, lake-view suite and a
detached lake-view cabin. Types 1–3 keep their original IDs because the automated suite and the demo seed
depend on them; the four new types (4–7) are added by a migration that also creates their rooms and ninety
days of inventory. Photographs are in `prototype/static/img/photos/room-4..7.jpg`; they are free-licence
Pexels photos (IDs 28347470, 4713254, 40756965, 35194569).

**Payment QR.** On `/pay/<id>` the primary button opens a payment dialog with an Alipay or WeChat QR image
(`static/img/pay-qr-alipay.png` / `pay-qr-wechat.png`; these are demo codes, not scannable). The guest shows
it, then clicks **我已完成付款**, which submits the existing server-side payment handler; the amount,
idempotency, payment row, status transition and receipt logic are unchanged and still covered by the suite.

**Check-in confirmation.** On the front-desk console, **办理入住** now opens a confirmation card with the
guest, masked phone, room type and room numbers, stay dates, nights/rooms, amount and payment state. The
clerk must tick *我已核对客人证件，并确认办理入住* before the confirm button enables; only then does the
existing check-in endpoint run and move the booking to `CHECKED_IN`, occupy the room and log the action.
Check-out keeps its original single-click flow.

## Guest feedback -> hotel e-mail

`/feedback` (also in the header and footer, and at the bottom of `/faq`) lets a guest send a suggestion,
complaint or enquiry straight to the hotel mailbox. Each submission is stored in the `feedback` table and,
when SMTP is configured, sent as a real e-mail with the guest's address in `Reply-To`. The manager console
(`/console/manager/feedback`) lists every message and its delivery status (`已发送 / 发送失败 / 邮件未配置`)
and can retry a failed message.

Configure SMTP locally by copying `prototype/.env.example` to `prototype/.env` and filling in three values:
`SMTP_USER`, `SMTP_PASS` (the mailbox SMTP **authorization code**, not the login password) and `HOTEL_EMAIL`
(the receiving inbox; it can be the same mailbox for a one-person demo). Host/port/security are auto-detected
for QQ, 163/126, Gmail and Outlook; any other provider can be set with `SMTP_HOST` / `SMTP_PORT` /
`SMTP_SECURITY`. The server reads `.env` on start. Without `.env` the form still stores the message, marks
it `NOT_CONFIGURED`, and shows it in the manager console.

## Testing and benchmarking

```bash
python tests.py               # 97 cases, exits non-zero on failure
python bench.py --rounds 20   # 200 rooms x 90 days, prints p50/p95, cleans up
python backup.py              # online snapshot + integrity_check
```

## Security posture

scrypt with per-user salt, lockout, session rotation and revocation, role-guarded consoles, masked phone
numbers with audited reveal, watermarked export with a row cap, append-only audit log, parameterised SQL,
HTML escaping, request-body cap, `SameSite=Lax` plus Origin/`Sec-Fetch-Site` checks on POST, confined
`/static/` resolution, CSV formula escaping, `/health`. Groups L (12) and M (3) guard these.

Not implemented and stated as gaps: real payment settlement, automated reminder / waitlist e-mail
(reminders and waitlist notices are in-app; the new feedback form does send real e-mail through SMTP when
configured), a per-form CSRF token, multi-language, load beyond 200 rooms, CR2.

## Team

Parick He · Silas He · Porter Wang · Steven Zhang — Group 7, Section 2.

