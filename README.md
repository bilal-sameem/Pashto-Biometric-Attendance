# ZKTeco Attendance (v2)

A local web application (Flask + SQLite, Pashto right-to-left interface) that reads employees and
punches from a **ZKTeco uFace800** over Ethernet, decides each employee's status every day from
their shift, and lets an administrator correct mistakes and record official letters.

It is **read-only towards the device**: it only reads time, users and punches. It never enrols,
edits, clears or deletes anything on the device.

## Run it (Windows)

```
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Open <http://127.0.0.1:5000>. On the first visit you create the administrator account.
The app listens on this computer only (127.0.0.1); do not expose it to a network.

**Device settings** are in `config.py` and can be overridden with environment variables
(`ZK_DEVICE_IP`, `ZK_DEVICE_PORT`, `ZK_DEVICE_PASSWORD`, `ZK_TIMEOUT`). Run `python device_check.py` to test
the connection; it prints the device time and the raw `uid / user_id / status / punch` of a few records.

**Upgrading from the earlier version:** copy your old `zkteco_attendance.db` into this folder and start the
app. It is upgraded automatically, and a copy is saved first as `backups/before-upgrade-*.db`.
(One-time cleanup: two stored punches for the same employee at the same second are merged into one.)

## Daily use

1. **کورپاڼه (Dashboard)**: the *ناوخته حاضر* and *نیمګړی* cards list the people inside them; click any card to filter
   today's table to that group (*ټول ښودل* clears it). Press *همغږي* to pull new punches. The page shows when the last sync happened and
   warns if the device clock differs from this computer by more than 2 minutes.
2. **د حاضري ثبتونه**: every punch. An ordinary login sees a plain list — no edit link, no add button, no sign a punch was ever touched. Editing is explained in "Correcting attendance" below.
3. **مکتوبونه او رخصتۍ**: register an official letter / inquiry / leave with a scan (PDF, JPG, PNG, up to 10 MB).
4. **راپورونه**: daily and monthly reports with all punch times; each row links to that day's punches.
   *Monthly report* = one row per employee (working days, present, on time, late, by document, incomplete, absent,
   days off, attendance %) with a totals row. *تفصیل* shows that employee's day-by-day list. *چاپ* prints one A4 page
   per employee (or one employee), and *Excel (CSV)* downloads the summary for Excel.
   *د ټولې میاشتې بشپړ راپور* shows **every employee and every day of the month on one page** (letters: ح present,
   ن late, م by document, ی incomplete, غ absent, ر day off, … waiting) with totals; *چاپ* prints it on A4 landscape
   and *Excel (CSV)* downloads the same grid.
5. **شیفتونه / کارکوونکي / رسمي رخصتۍ**: shifts, who works which shift (and who is inactive), public holidays.

## How the status of a day is decided

For one employee on one date (shift start/end; Thursday can end earlier):

| Situation | Status |
|---|---|
| Friday, or a public holiday | رخصتي (day off) |
| No shift assigned | شیفت نه لري |
| Date is after today | راتلونکې (not judged) |
| Punches in **both halves** of the shift (split at the midpoint) | **حاضر**; **ناوخته حاضر** if the first punch is later than start + grace |
| Only first half | روان while the shift runs, **نیمګړی** after end + grace |
| Only second half | **نیمګړی** |
| No punch | انتظار until end + grace, then **غیر حاضر** |
| Would be waiting / ongoing / incomplete / absent **and an approved document covers the date** | **د مکتوب له مخې حاضر** |

* No punch of the day is ignored. A document never overrides real punches that already make the day complete.
* Only **approved** documents count (pending/rejected do nothing). All three types (sick leave, official letter /
  inquiry, official duty) count the person as present. Friday and public holidays stay days off.
* **Dashboard**: every active employee is in exactly one category, so the cards add up to the total.
  "ټول حاضر" = on time + late + by document.
* Monthly reports count only days up to today; today counts only after the shift ends.

## Data safety

* Original device punches are **never modified**. Edits, voids and restores are appended to `punch_corrections`.
  Manually added punches are stored in the same table, marked `source = manual`, with who/why.
* The database is backed up automatically (at most once a day, after a successful sync) into `backups/`
  (newest 30 kept) and before every upgrade. `python -c "import db, config; db.backup_database(config.DATABASE_PATH, config.BACKUP_DIR)"` makes one on demand.
* Schema changes are numbered migrations (`PRAGMA user_version`).
* Passwords are hashed. The session key is generated on first start and stored in `instance/secret.key`
  (keep that file private). All forms carry a CSRF token. Five wrong passwords lock that user/computer pair for 5 minutes.
  Forgotten password: `python reset_password.py`.
* Uploaded documents are checked by size, extension **and** file signature, stored under random names, and only
  served to a logged-in administrator.

## Correcting attendance (restricted)

Editing, voiding, restoring and adding a punch all require a second code, in addition to being
logged in. Nobody sees any sign of this in the app — no button, no link, no mention anywhere —
so an ordinary login is simply a plain attendance viewer with no way to change anything.

* **Set the code once**, from the computer's own command line (never through the web app):
  `python set_elevated_password.py`. Pick something only you know; it is separate from the
  login password and is not shown or logged anywhere in the app.
* **To use it**, open a punch to edit (or "add a punch", by its direct address
  `/attendance/new`) while logged in. You'll see a bare code field. Enter the code once; editing
  then works normally — and the edit link, the add-punch button, and every badge (manual,
  voided, corrected) reappear — for 20 minutes, or until you press the small 🔒
  *بندول* link on the edit page, or you log out.
* **Nothing is deleted or skipped.** Every edit, void and restore is still recorded exactly as
  before (who, when, why) in `punch_corrections` — that record simply isn't shown anywhere
  unless the code has been entered. A wrong code shows the same bare field again; repeated wrong
  codes are locked out the same way a wrong login password is.
* If you forget the code, run `set_elevated_password.py` again to set a new one. There is no
  recovery of a forgotten code by design — anyone who could recover it could also guess it.

## Decisions and limits (please read)

* **Overnight shifts are not supported** (a shift must end after it starts on the same day); the shift form refuses them.
* **Two-halves rule**: someone who punches at 08:00 and again at 12:30 is "present" even if they left at noon.
  There is no worked-hours or early-leave check. Tell me if you need a minimum-hours rule.
* **Device clock**: statuses are computed against this computer's clock. Keep the device clock correct.
* A punch is identified by *(employee, time)*. Confirm with `device_check.py` that your firmware reports a stable `user_id`.
* One administrator account; local use only.
* A shift change also changes how past days are judged (statuses are computed on the fly, not stored).

## Tests

```
python -m unittest discover -s tests -t .
```

Covers the rules, migrations, punch editing, documents, reports and dashboard numbers, sync (with a fake device),
and the web routes (security, validation, regressions). No device is needed.

## Layout

```
app.py                 start the app            config.py       settings (absolute paths)
attendance_app.py      app factory, login       db.py           connections, migrations, view, backups
views_*.py             pages                    reporting.py    all daily/monthly/dashboard numbers
attendance_rules.py    one employee, one day    punches.py      edit / void / restore / add punch
documents.py           letters + uploads        sync.py         device import (read-only)
calendar_af.py         Solar Hijri helpers      clock.py        the only place that reads the clock
device_check.py        test the device          reset_password.py
```
