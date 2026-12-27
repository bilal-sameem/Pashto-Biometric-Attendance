"""Read-only device test. Shows device info and the RAW fields of a few punches.

    python device_check.py

Nothing is written to the device or to the database. Use the printed uid / user_id /
timestamp / status / punch values to confirm what your firmware reports.
"""
from zk import ZK

import config
#

def main():
    conn = None
    zk = ZK(config.DEVICE_IP, port=config.DEVICE_PORT, timeout=config.TIMEOUT_SECONDS,
            password=config.DEVICE_PASSWORD, force_udp=False, ommit_ping=False)
    print(f'Connecting to {config.DEVICE_IP}:{config.DEVICE_PORT} ...')
    try:
        conn = zk.connect()
        print('Connection successful.')
        for label, method in (('Device name', 'get_device_name'), ('Serial number', 'get_serialnumber'),
                              ('Firmware version', 'get_firmware_version'), ('Platform', 'get_platform'),
                              ('Device time', 'get_time')):
            try:
                print(f'{label}: {getattr(conn, method)()}')
            except Exception as exc:  # noqa: BLE001
                print(f'{label}: unable to read ({exc})')
        users = conn.get_users()
        print(f'Users on device: {len(users)}')
        for user in users[:5]:
            print(f'  uid={user.uid!r} user_id={user.user_id!r} name={user.name!r}')
        records = conn.get_attendance()
        print(f'Attendance records: {len(records)}  (first 5 and last 5 shown)')
        for rec in records[:5] + records[-5:]:
            print(f'  uid={rec.uid!r} user_id={rec.user_id!r} time={rec.timestamp} '
                  f'status={rec.status!r} punch={rec.punch!r}')
    finally:
        if conn is not None:
            try:
                conn.disconnect()
                print('Disconnected safely.')
            except Exception as exc:  # noqa: BLE001
                print(f'Disconnect warning: {exc}')

# to run main
if __name__ == '__main__':
    main()
