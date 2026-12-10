# Project Handover

## Purpose
Minimal local Pashto attendance management web application for a ZKTeco uFace800.

## Hardware connection
- Direct Ethernet cable from PC to device.
- uFace800 IP: `192.168.0.50`; port `4370`; password `0` by default.
- Example PC Ethernet IPv4: `192.168.0.10`, subnet mask `255.255.255.0`.
- Sync retrieves employees and punch records only. It does not change device settings or erase punches.

## Current UI
- Reference-inspired clean blue/white layout, responsive RTL Pashto, left navigation sidebar on desktop.
- Login screen has username and password only; no Teacher/Admin selector.
- First launch creates the single administrator account; no public registration.
- Dashboard, punch records/search, daily/monthly reports, shift creation and employee shift assignment.
- Solar Hijri date display with Afghan Pashto month names and Pashto numerals.

## Security and data
- Password hashes stored in local SQLite `app_users` table.
- Existing employee/attendance tables retained; shifts and app user tables are added automatically.
- Change `SECRET_KEY` in `config.py` before use on a shared network.

## Attendance caveats
- Odd daily punch count is provisionally ongoing; even count is provisionally present; no punches is provisionally absent.
- These are preliminary indicators only. Official attendance requires configured workdays, holidays, leave and shift rules.
- Monthly report counts days with punches and total punches, not official working days.
- Shift setup and employee assignment are implemented, but automated late arrival, overtime and worked-hour calculations are not.

## Run on Windows
`py -m venv .venv`, `.venv\\Scripts\\activate`, `pip install -r requirements.txt`, `python app.py`; open `http://127.0.0.1:5000`.

## Verification
- Python syntax compilation: passed.
- Existing SQLite unit tests: 3 passed.
- Flask/browser and live uFace800 tests must be completed on the user's Windows PC after dependency installation.

Calendar: date selection and date display use the Afghan Solar Hijri calendar with Afghan month names and Pashto numerals. SQLite attendance timestamps remain stored in Gregorian ISO format; conversion is performed for display and reports.

Attendance status rules: with an assigned shift, a day is حاضر when there is a punch in the first half and a punch in the second half of the shift; punches on only one side are نیمګړی; no punches are غیر حاضر. Without an assigned shift, 2 or more even-numbered punches are treated as حاضر; otherwise punches are نیمګړی. Employee monthly detail lists every calendar day. Configure working days/holidays before using absent totals as official payroll figures.
