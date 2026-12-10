# Project Status

- Device retrieval with pyzk: existing implementation retained; target `192.168.0.50:4370`.
- Device operations remain read-only: employee retrieval and punch retrieval only. No fingerprint enrollment/deletion/template overwrite or device data-clear operations are present.
- SQLite employee and original device punch storage: retained; duplicate punch prevention retained.
- Pashto RTL web interface and Afghan Solar Hijri calendar: retained.
- Login: first-run single administrator setup and login; no role selector.
- Attendance records: search and administrator punch correction implemented.
- Punch corrections are append-only in `punch_corrections`; original device punch timestamps are not modified. Each correction stores reason, editor and time; latest correction is used for reports.
- Shifts and employee shift assignment: retained; grace minutes are now used for late-arrival and absence rules.
- Working days: Saturday through Thursday; Friday is excluded.
- Status rules: حاضر, ناوخته حاضر, نیمګړی, روان, انتظار, غیر حاضر, شیفت نه لري, رخصتي.
- Absence is shown only after the assigned shift end plus grace period. No-shift employees are not auto-marked absent.
- Daily and monthly reports use effective (corrected where applicable) punch times. Monthly report shows employee-wise present, late, incomplete and absent counts and individual punch times.
- Python syntax compilation passed; all 10 offline database and attendance-rule tests passed; Jinja template syntax checked.
- Flask/browser workflow and live uFace800 sync still require testing on the user's Windows computer because Flask is not installed in this build environment.

Device connection remains direct Ethernet, IP `192.168.0.50`, port `4370`. SQLite timestamps remain Gregorian ISO values; Afghan Solar Hijri conversion is for display and date selection.
