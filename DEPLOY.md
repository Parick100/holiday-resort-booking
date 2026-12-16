# Deploying the prototype for a permanent public URL

The course demo ran behind a **quick tunnel** (random `trycloudflare.com` / `lhr.life`
address, no uptime guarantee). That is fine for a live demo, but not a permanent site.
This repository is ready to deploy as a normal web service.

## What was changed for hosting

`prototype/app.py` now reads three optional environment variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `HOST` | `127.0.0.1` | Bind address; set `0.0.0.0` on a platform or server |
| `PORT` | `8765` | Port; most platforms set this automatically |
| `RESORT_DB` | `prototype/resort.db` | SQLite file; point at a persistent disk to keep data |

`Dockerfile`, `render.yaml`, `requirements.txt` (empty, stdlib only) and the
`start_public.bat` launcher are in the repository root / prototype folder.

## Option A — Render (easiest, free to start)

1. Create a Render account, **New → Web Service**, connect
   `Parick100/holiday-resort-booking`.
2. Runtime: **Docker** (it reads `Dockerfile`); plan: **Free**.
3. Deploy. Render gives an HTTPS URL such as `https://holiday-resort-booking.onrender.com`
   and runs the app at `0.0.0.0:$PORT`; the container initialises the schema and
   runs `seed_demo.py` on every boot.
4. Custom domain: **Settings → Custom Domains**, add `demo.yourdomain.com` and
   point a CNAME at Render. TLS is automatic.

Caveats of the free plan: the service sleeps after ~15 minutes of inactivity
(first request takes ~30–60 s), and the filesystem is ephemeral, so data resets on
restart/deploy (the demo data is re-seeded). For persistent SQLite data, use a paid
instance plus a disk mounted at `/data`, set `RESORT_DB=/data/resort.db`, and keep
the disk.

## Option B — Railway / Fly.io (paid or trial; persistent volume)

- **Railway**: deploy from the GitHub repo, add a volume at `/data`, set
  `RESORT_DB=/data/resort.db`, expose port `$PORT`; a generated HTTPS domain and
  custom domains are supported.
- **Fly.io**: `fly launch` (detects the Dockerfile), `fly volumes create resort_data`,
  mount it at `/data`, set `RESORT_DB=/data/resort.db`; `fly deploy`; add a domain
  with `fly certs add`.

## Option C — VPS (most control, truly persistent)

A small Linux VPS (any region; use Hong Kong/Singapore if the audience is in
mainland China and you do not want ICP filing on a mainland host):

1. Install Python 3.12. Copy the repository (or just `prototype/`).
2. Run it under systemd:
   ```ini
   [Service]
   WorkingDirectory=/opt/resort/prototype
   Environment=HOST=0.0.0.0
   Environment=PORT=8765
   Environment=RESORT_DB=/var/lib/resort/resort.db
   ExecStart=/usr/bin/python3 /opt/resort/prototype/app.py
   Restart=always
   ```
3. Put Caddy in front for automatic HTTPS and your domain:
   ```
   demo.yourdomain.com {
       reverse_proxy 127.0.0.1:8765
   }
   ```
4. Point the domain's A/AAAA record at the server; open ports 80/443 only.

This keeps `resort.db` on the server's disk and has no cold start. A domain costs
roughly $10/year; a 1 GB VPS is roughly $4–8/month.

## Option D — keep the current PC online

A **named** Cloudflare Tunnel (requires a Cloudflare-managed domain) gives a stable
hostname to a machine you control, but the site is only online while that machine
and the tunnel process are running. This is not a substitute for real hosting.

## What stays simulated

Real payment settlement is deliberately not implemented: the prototype uses a simulated
gateway, and the report lists it as an open gap. Real Alipay/WeChat needs merchant/sandbox
credentials and signed callbacks.

E-mail: the **feedback form** (`/feedback`) sends a real message through SMTP when the
`SMTP_USER`, `SMTP_PASS` and `HOTEL_EMAIL` variables (or `prototype/.env`) are set; host/port are
auto-detected for QQ, 163/126, Gmail and Outlook. See `prototype/.env.example`.
Automated reminder / waitlist e-mail is still simulated in-app, as stated in the report.
On Render, add the same SMTP variables under Environment.
