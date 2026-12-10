# What changed from the first version

Numbers refer to the review points (B = confirmed bug).

## New (what you asked for)
* **Official letters / inquiries / leave** (`مکتوبونه او رخصتۍ`): an approved document makes the employee
  "present by document" for its date range. The old half-removed "documents" feature is finished and wired in.
* **Solid attendance editing**: edit a time, void a wrong punch, restore it, add a forgotten punch. Reason,
  user and time are always stored; originals are never overwritten; the original time is now visible.
* **Correct dashboard**: exclusive categories that add up to the total; "late" now means the same thing everywhere.
* Public holidays, inactive employees, shift edit/delete, last-sync info, clock-drift warning, automatic backups.

## Fixed bugs
* B1  Public default `SECRET_KEY` allowed forged admin logins -> random key in `instance/secret.key`.
* B2  One re-enrolled/duplicated device user aborted the whole sync -> employees keyed by `user_id`, upsert.
* B3  Monthly report reset the month on days 30/31 -> day is clamped, never resets the selection.
* B4  Punches outside start-2h / end+2h were silently dropped -> no punch is ignored.
* B6  Dashboard "late" counted afternoon-only punches -> arrival state uses first-half punches only.
* B7  Dashboard auto-refresh never ran (script outside a template block) -> works.
* B8  Original punch never shown -> shown on the edit page with full history.
* B9  Bad form input gave HTTP 500 -> validated, friendly messages.
* B10 Relative database path created a new empty DB when started from another folder -> absolute paths.
* B11 Orphan `documents.html` / leftover table -> feature implemented.
* B13 No CSRF protection -> token on every form; login throttling added.
* B14 One DB connection per query, never closed; schema re-run on every query -> closed sessions, schema once.
* Duplicate-punch key no longer depends on the device's record number.
* Sync: lock against double-click, atomic save, sync history, raw errors no longer shown on screen.

## Deliberately not done (as you said)
* Overnight shifts and overtime: not supported; the shift form refuses overnight shifts.
* Pashto numerals: not used. Digits are normal 0-9.

## Removed
* `venv/`, `__pycache__/`, the database file, and the outdated `PROJECT_*.md` files (replaced by `README.md`).
* The external Google Fonts import (the PC may be offline).

## Monthly reports per employee (added after v2)
* Monthly summary: added total present, days off, attendance % and a totals row.
* Printable monthly sheet, one page per employee (`/reports/monthly/sheets`, also for a single employee).
* Excel download of the monthly summary (`/reports/monthly.csv`, UTF-8 with BOM; names starting with `=`, `+`, `-`, `@` are escaped).
* 8 new tests (149 in total).

## Dashboard cards and whole-month report (added after v2)
* Dashboard: the late-present and incomplete cards list the employees; every card is clickable and filters today's table.
* Reports: whole-month grid (every employee x every day, with totals) - printable on A4 landscape and downloadable as CSV for Excel.
* 156 tests in total.

## Restricted attendance editing (added after the monthly-report update)
* A second code (separate from the login password, set only via `python set_elevated_password.py`)
  now gates every way to change attendance: edit, void, restore, add a punch, and seeing the
  original record or correction history.
* An ordinary login shows a plain list with no edit link, no add-punch button and no badges
  (manual/voided/corrected) — nothing hints the feature exists. The real original punch and the
  full correction history are never deleted; they're simply not rendered without the code.
* Entering the code unlocks editing for 20 minutes, or until the 🔒 lock link / logout. Repeated
  wrong codes are throttled the same way as wrong login passwords.
* 170 tests in total.

## Dashboard fixes (after a report that a real deployment showed all-zero stats)
* Removed the "شیفت نه لري" (no shift) card from the dashboard.
* Dashboard now shows how many records were received from the device on the last sync, not just how many were new, so "nothing changed" and "nothing came through at all" are no longer indistinguishable.
* A plain notice appears when no employee has any punch yet today, instead of every count silently reading zero.
* The real reason a sync failed (the exception text) is now shown on the dashboard - but only once the extra code has been entered, to keep the exact same information hidden from an ordinary login as everything else behind it.
* 174 tests in total.
