"""Central configuration.

Every path is absolute (relative to this folder), so the application finds the same
database no matter which folder it is started from.

Device settings can be overridden with environment variables, for example:
    set ZK_DEVICE_IP=192.168.0.60
"""
import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
INSTANCE_DIR = BASE_DIR / "instance"

# --- uFace800 connected directly by Ethernet --------------------------------
DEVICE_IP = os.environ.get("ZK_DEVICE_IP", "192.168.0.50")
DEVICE_PORT = int(os.environ.get("ZK_DEVICE_PORT", "4370"))
DEVICE_PASSWORD = int(os.environ.get("ZK_DEVICE_PASSWORD", "0"))
TIMEOUT_SECONDS = int(os.environ.get("ZK_TIMEOUT", "10"))
# A device clock that differs from this computer by more than this is reported.
CLOCK_DRIFT_WARN_SECONDS = 120

# --- storage -----------------------------------------------------------------
DATABASE_PATH = Path(os.environ.get("ATTENDANCE_DB", BASE_DIR / "zkteco_attendance.db"))
BACKUP_DIR = Path(os.environ.get("ATTENDANCE_BACKUP_DIR", BASE_DIR / "backups"))
BACKUP_KEEP = 30
UPLOAD_DIR = Path(os.environ.get("ATTENDANCE_UPLOAD_DIR", BASE_DIR / "uploads" / "documents"))
MAX_UPLOAD_BYTES = 10 * 1024 * 1024

# --- attendance rules --------------------------------------------------------
# Python weekday numbers: Monday=0 ... Friday=4 ... Sunday=6. Friday is the weekly day off.
WEEKLY_OFF_DAYS = (4,)

# --- sessions / login --------------------------------------------------------
SESSION_HOURS = 12
LOGIN_MAX_FAILURES = 5
LOGIN_LOCK_SECONDS = 300
# How long entering the extra code keeps attendance editing unlocked for.
ELEVATED_SESSION_MINUTES = 20


def load_secret_key():
    """Return the signing key for session cookies.

    Priority: ATTENDANCE_SECRET_KEY environment variable, otherwise a random key that is
    generated once and stored in instance/secret.key. There is deliberately no default
    value in the source code (a published default would let anyone forge a login).
    """
    env = os.environ.get("ATTENDANCE_SECRET_KEY")
    if env:
        return env
    INSTANCE_DIR.mkdir(parents=True, exist_ok=True)
    key_file = INSTANCE_DIR / "secret.key"
    if not key_file.exists():
        key_file.write_text(secrets.token_hex(32), encoding="utf-8")
        try:
            key_file.chmod(0o600)
        except OSError:  # not supported on every Windows filesystem
            pass
    return key_file.read_text(encoding="utf-8").strip()
