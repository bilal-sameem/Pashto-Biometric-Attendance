# ZKTeco Attendance (v2)

A local web application (Flask + SQLite, Pashto right-to-left interface) that reads employees and
punches from a **ZKTeco uFace800** over Ethernet, decides each employee's status every day from
their shift, and lets an administrator correct mistakes and record official letters.

It is **read-only towards the device**: it only reads time, users and punches. It never enrols,
edits, clears or deletes anything on the device.

## Run it on Windows

```bash
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:5000 and create the administrator account on first visit.

The app runs only on this computer. Do not expose it to a network.

Device settings are in `config.py`. Run `python device_check.py` to test the connection and check device punches.

## Daily use

1. **Dashboard:** View employee attendance status and sync new punches.
2. **Attendance Records:** View all punches. Ordinary users cannot edit records.
3. **Letters and Leave:** Add official letters, inquiries and leave documents.
4. **Reports:** View daily and monthly reports, print them or export to CSV.
5. **Shifts and Employees:** Manage shifts, employee assignments and public holidays.

## Attendance Rules

| Situation | Status |
|---|---|
| Friday or public holiday | رخصتي |
| No assigned shift | شیفت نه لري |
| Punches in both halves of shift | حاضر |
| First punch is late | ناوخته حاضر |
| Punch only in first half | روان or نیمګړی |
| Punch only in second half | نیمګړی |
| No punches after shift ends | غیر حاضر |
| Approved document covers the date | د مکتوب له مخې حاضر |

Approved sick leave, official letters and official duty documents count as present.

Real punches are never overridden by documents. Pending and rejected documents do not affect attendance.

Monthly reports count working days up to the current date. Today's attendance is counted after the shift ends.

## Data Safety

- Original device punches are never changed or deleted.
- All corrections are saved separately with the user, date and reason.
- Database backups are created automatically after successful sync.
- The latest 30 backups are kept.
- Database changes use numbered migrations.
- Passwords are hashed and forms use CSRF protection.
- Five wrong login attempts cause a five-minute lock.
- Uploaded documents are checked and only administrators can access them.

## Correcting Attendance

Editing, deleting through voiding, restoring and adding punches require a separate security code.

Set the code using:

```bash
python set_elevated_password.py
```

The code is entered when opening the editing page. Access remains active for 20 minutes or until logout or manual locking.

All changes are recorded in the database. If you forget the code, run the same script to set a new one.

## Important Notes

- Overnight shifts are not supported.
- Attendance is based on punches in both halves of the shift.
- Worked hours and early departures are not checked.
- The computer clock is used to calculate attendance.
- The device must report a stable employee ID.
- Only one administrator account is supported.
- Changing a shift can also change previous attendance reports.

## Tests

Run the tests with:

```bash
python -m unittest discover -s tests -t .
```
