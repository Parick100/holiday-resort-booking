# Holiday Resort Booking System

Course project for **CS1530 Software Engineering** (SCUPI, 2026/2027 Semester 1), Group 7.
The deliverable of each stage is a document; the code is the working prototype that the Stage 3 test
report is based on.

| Stage | Deliverable | File |
| --- | --- | --- |
| 1 | Software Requirements Specification | `docs/Stage1-Requirements.pdf` |
| 2 | Object-Oriented Design Report + slides | `docs/Stage2-Design.pdf`, `docs/Stage2-Slides.pdf` |
| 3 | Test Plan & Test Report + slides + walkthrough + speech | `docs/Stage3-*.pdf`, `docs/Stage3-Slides.pptx` |

## Repository layout

```
prototype/            runnable application and its automated test suite
  app.py              single-file server: pages, domain logic, SQLite access
  tests.py            50 automated cases (standard library only)
  static/             app.css (900+ lines), app.js, hand-drawn SVG art, real photos
  run_guide.tex       one-page run guide (source of the PDF beside it)
docs/                 final deliverables (PDF / PPTX)
docs/src/             LaTeX sources for the Stage 3 report and slides, plus deck images
evidence/test_run.log raw output of the last full test run (50 / 50)
```

## Quick start

```bash
cd prototype
python app.py            # serves http://127.0.0.1:8765
```

Windows users can double-click `启动网站.bat` (starts the server and opens the browser).

Demo accounts, password `demo` for all four:

| Account | Role | Lands on |
| --- | --- | --- |
| `guest@demo` | guest | booking site |
| `front@demo` | front desk | arrivals / departures console |
| `house@demo` | housekeeping | room status console |
| `manager@demo` | manager | dashboard, rates, audit, export |

## Running the tests

```bash
cd prototype
python tests.py          # exits non-zero on any failure
```

The suite starts its own server on an OS-assigned port, builds a temporary SQLite database, runs
50 cases and deletes the database afterwards. Dates are computed from today, so the suite does not rot
as the calendar moves.

Current result: **50 / 50 passed, 0 failed, 0 blocked, under five seconds** — see
`evidence/test_run.log`.

| Group | Cases | What it covers |
| --- | --- | --- |
| A Authentication | 6 | registration, password policy, login, lockout |
| B Booking | 7 | search, booking, payment journey, receipt, trips |
| C Payment guards | 3 | method whitelist, amount tamper, duplicate payment |
| D Permissions | 9 | guest / front desk / housekeeping / manager separation |
| E Privacy | 6 | masking, reveal with reason, audit trail, export limits |
| F Inventory | 3 | per-night inventory, 12-client concurrency, room-nights |
| G Hold expiry | 2 | ten-minute hold expiry, room release |
| H Page structure | 5 | booking widgets survive template edits |
| I Staff operations | 9 | rate, room, closure, check-in/out, cancel, member, waitlist |

## Design notes

* **Stack.** Python 3.12 standard library + SQLite + server-rendered HTML/CSS/JS. The design documents
  target Java 17 / Spring Boot / PostgreSQL; the prototype keeps the same layering, transaction
  boundaries and constraints, because no JDK or Maven is available in the grading environment.
* **No double selling.** A booking takes whole rooms whose every night is free, inside one
  `BEGIN IMMEDIATE` transaction, with a unique key on `(room_id, date)` as the last line of defence.
* **Payment guards.** The server recomputes the amount from the room rate, nights and member discount;
  a mismatch or an unsupported method is refused and no payment row is written.
* **Privacy.** Phone numbers are masked by default (`***5678`); viewing the full number requires a
  written reason and appends a row to an audit log; export is manager-only, watermarked and capped.
* **Honest gaps.** Performance, real gateway settlement, SMTP delivery, session expiry and
  multi-language were not tested; each is listed with a risk and a stage in the report.

## Team

Parick He · Silas He · Porter Wang · Steven Zhang — Group 7, Section 2.
