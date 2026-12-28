
# ZKTeco Attendance 

A local web application (Flask + SQLite, Pashto right-to-left interface) that reads employees and
punches from a **ZKTeco uFace800** over Ethernet, decides each employee's status every day from
their shift, and lets an administrator correct mistakes and record official letters.

It is **read-only towards the device**: it only reads time, users and punches. It never enrols,
edits, clears or deletes anything on the device.

**Login Screen**
<img width="1600" height="754" alt="WhatsApp Image 2026-12-28 at 3 55 18 PM (1)" src="https://github.com/user-attachments/assets/e91e061d-f786-4a4c-81f1-efec98c6e3f5" />


**Dashboard**
<img width="1600" height="755" alt="Dashboard" src="https://github.com/user-attachments/assets/7e4bd57a-8e48-4987-8deb-42a6fb56496d" />





Monthly Payment Report of Specific Employee
<img width="1523" height="829" alt="WhatsApp Image 2026-12-28 at 3 55 18 PM (3)" src="https://github.com/user-attachments/assets/81976006-997a-4aef-9441-29395f06e8bc" />


**Shifts and Selecting Employees to Apply Shifts**
<img width="1532" height="779" alt="WhatsApp Image 2026-12-28 at 3 55 18 PM (4)" src="https://github.com/user-attachments/assets/21381de1-f6f5-4da8-b69d-08b4f8b26ad7" />

## Installation

```bash
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Open `http://127.0.0.1:5000` and create the administrator account on first visit.

The application runs locally only. Device settings are in `config.py`. Run `python device_check.py` to test the connection.

**Problematic Days**
<img width="1501" height="778" alt="WhatsApp Image 2026-12-28 at 3 55 17 PM (2)" src="https://github.com/user-attachments/assets/98f80cae-9b8a-4c85-ad41-051676c7f2fd" />
## Features

- Daily dashboard and attendance synchronization.
- Employee and shift management.
- Attendance records and authorized corrections.
- Official letters and leave registration.
- Daily and monthly reports with print and CSV export.
- Public holiday management.

## Attendance Rules

| Condition | Status |
|---|---|
| Friday or public holiday | رخصتي |
| No assigned shift | شیفت نه لري |
| Punches in both shift halves | حاضر or ناوخته حاضر |
| Punch in one half only | روان or نیمګړی |
| No punches after shift ends | غیر حاضر |
| Approved document | د مکتوب له مخې حاضر |

Only approved documents affect attendance. Complete punch records always take priority. Today's attendance is finalized after the shift ends.

## Security and Data

- Original device punches are never modified or deleted.
- Corrections and manual punches are recorded separately with user and reason.
- Automatic backups are created after successful synchronization. The latest 30 are kept.
- Passwords are hashed and forms use CSRF protection.
- Uploaded documents are validated and accessible only to administrators.
- Editing, voiding, restoring and adding punches require a separate security code.

Set the correction code using:

```bash
python set_elevated_password.py
```

Access remains active for 20 minutes or until logout or manual locking.

## Limitations

- Local use only, with one administrator account.
- Overnight shifts are not supported.
- Attendance is based on punches in both halves of a shift, not worked hours.
- The computer clock determines attendance status.
- Changing a shift can affect previous reports.

## Tests

```bash
python -m unittest discover -s tests -t .
```
