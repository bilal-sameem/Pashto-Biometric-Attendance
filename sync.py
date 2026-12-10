"""Synchronise employees and punches from the uFace800 into SQLite.

READ-ONLY towards the device: it only calls get_time(), get_users() and get_attendance().
Nothing is enrolled, changed, cleared or deleted on the device.
"""
import logging
import threading

import clock
import config
from db import backup_if_due, db_session, save_attendance, save_employees

log = logging.getLogger(__name__)
_lock = threading.Lock()


class SyncBusy(RuntimeError):
    """Another synchronisation is already running."""


class SyncFailed(RuntimeError):
    """Synchronisation failed; the message is safe to show to the user."""


def _default_device_factory():
    from zk import ZK  # imported lazily so the web app also starts without the device library
    return ZK(config.DEVICE_IP, port=config.DEVICE_PORT, timeout=config.TIMEOUT_SECONDS,
              password=config.DEVICE_PASSWORD, force_udp=False, ommit_ping=False)


def _log_start(database_path):
    with db_session(database_path) as db:
        return db.execute('INSERT INTO sync_log (started_at) VALUES (?)',
                          (clock.now().strftime('%Y-%m-%d %H:%M:%S'),)).lastrowid


def _log_finish(database_path, log_id, **fields):
    with db_session(database_path) as db:
        db.execute('''UPDATE sync_log SET finished_at = ?, ok = ?, employees = ?, new_punches = ?,
                      received = ?, device_time = ?, drift_seconds = ?, message = ? WHERE id = ?''',
                   (clock.now().strftime('%Y-%m-%d %H:%M:%S'), fields.get('ok', 0),
                    fields.get('employees'), fields.get('new_punches'), fields.get('received'),
                    fields.get('device_time'), fields.get('drift_seconds'),
                    fields.get('message', ''), log_id))


def last_sync(conn):
    return conn.execute('SELECT * FROM sync_log ORDER BY id DESC LIMIT 1').fetchone()


def synchronize(database_path=None, device_factory=None, backup_dir=None):
    """Run one synchronisation. Returns a dict; raises SyncBusy / SyncFailed."""
    database_path = database_path or config.DATABASE_PATH
    device_factory = device_factory or _default_device_factory
    if not _lock.acquire(blocking=False):
        raise SyncBusy('همغږي لا روانه ده.')
    connection = None
    try:
        log_id = _log_start(database_path)   # inside try: the lock is always released
        try:
            device = device_factory()
            connection = device.connect()

            device_time, drift = None, None
            try:  # drift check is informational; some firmware does not answer it
                reported = connection.get_time()
                device_time = reported.strftime('%Y-%m-%d %H:%M:%S')
                drift = int((reported - clock.now()).total_seconds())
            except Exception:  # noqa: BLE001
                log.info('Device time not available', exc_info=True)

            users = connection.get_users()
            records = connection.get_attendance()
            with db_session(database_path) as db:      # one transaction: all or nothing
                employee_count = save_employees(db, users)
                new_punches = save_attendance(db, records)
        except Exception as exc:  # noqa: BLE001
            log.exception('Synchronisation failed')
            message = f'{type(exc).__name__}: {exc}'[:300]
            _log_finish(database_path, log_id, ok=0, message=message)
            raise SyncFailed(message) from exc

        result = {'employees': employee_count, 'new_punches': new_punches,
                  'received': len(records), 'device_time': device_time, 'drift_seconds': drift}
        _log_finish(database_path, log_id, ok=1, message='OK', **result)
        try:
            backup_if_due(database_path, backup_dir or config.BACKUP_DIR, keep=config.BACKUP_KEEP)
        except Exception:  # noqa: BLE001  (a failed backup must never fail the sync)
            log.exception('Automatic backup failed')
        return result
    finally:
        if connection is not None:
            try:
                connection.disconnect()
            except Exception:  # noqa: BLE001
                log.warning('Device disconnect warning', exc_info=True)
        _lock.release()


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO)
    from db import init_db
    init_db(config.DATABASE_PATH, config.BACKUP_DIR)
    print(synchronize())
