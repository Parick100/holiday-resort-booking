# Holiday Resort Booking System

CS1530 Software Engineering group project (SCUPI, 2026/2027 Semester 1), Group 7.
A working prototype of a resort booking system plus the four stage deliverables.

**Status at submission:** 97 automated cases (97/97 passing), 31 functional defects and 15 security
findings closed, search p95 14 ms on 200 rooms / 18 000 inventory rows.

## Repository layout

```
prototype/            runnable application and its automated test suite
  app.py              single-file server: routes, domain logic, SQLite (about 2 500 lines)
  tests.py            97 automated cases (standard library only)
  bench.py            performance baseline: 200 rooms x 90 days, cleans up after itself
  seed_demo.py        builds today's demo data (arrivals, in-house, completed, waitlist)
  static/             hand-written CSS and JS, SVG art, real photographs
docs/                 final deliverables (PDF)
  Stage1-Requirements.pdf
  Stage2-Design.pdf
  Stage3-Test-Report.pdf      test report, 7 pages
  Stage4-Final-Report.pdf     final report, 23 pages (Stage 4)
  Stage4-Slides.pdf           12-slide final presentation
  Final-Report-Materials-CN.pdf
evidence/test_run.log raw output of the last full test run
```

## Quick start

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

## Testing and benchmarking

```bash
python tests.py               # 97 cases, exits non-zero on failure
python bench.py --rounds 20   # seeds 200 rooms x 90 days, prints p50/p95, cleans up
```

The suite starts its own server on an OS-assigned port, builds a temporary SQLite database, and deletes
it afterwards, so it never touches `resort.db`.

## Security posture

The prototype implements: scrypt password hashing with per-user salt, account lockout, session rotation
and revocation, role-guarded consoles, masked phone numbers with audited reveal, watermarked export with a
row cap, append-only audit log (SQLite triggers), parameterised SQL, HTML escaping, request-body cap,
`SameSite=Lax` plus Origin/`Sec-Fetch-Site` checks on POST, restricted `/static/` resolution, and CSV
formula escaping. Twelve security regressions (group L) and three P0 regressions (group M) guard them.

Not implemented and stated as gaps: real payment settlement, SMTP delivery, a per-form CSRF token,
multi-language, and load beyond 200 rooms.

## Team

Parick He · Silas He · Porter Wang · Steven Zhang — Group 7, Section 2.
