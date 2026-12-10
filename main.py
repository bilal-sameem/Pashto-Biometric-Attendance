"""Task 1: basic read-only device connection test (kept available)."""
from zk import ZK
from config import DEVICE_IP, DEVICE_PORT, DEVICE_PASSWORD, TIMEOUT_SECONDS

def main():
    conn = None
    zk = ZK(
        DEVICE_IP,
        port=DEVICE_PORT,
        timeout=TIMEOUT_SECONDS,
        password=DEVICE_PASSWORD,
        force_udp=False,
        ommit_ping=False,
    )

    print(f"Connecting to {DEVICE_IP}:{DEVICE_PORT} ...")
    try:
        conn = zk.connect()
        print("Connection successful.")

        read_methods = {
            "Device name": "get_device_name",
            "Serial number": "get_serialnumber",
            "Firmware version": "get_firmware_version",
            "Platform": "get_platform",
            "Device time": "get_time",
        }
        for label, method_name in read_methods.items():
            method = getattr(conn, method_name, None)
            if not callable(method):
                print(f"{label}: not supported")
                continue
            try:
                print(f"{label}: {method()}")
            except Exception as exc:
                print(f"{label}: unable to read ({exc})")

        records = conn.get_attendance()
        print(f"Attendance records retrieved: {len(records)}")
        for record in records:
            print(record)
    except Exception as exc:
        print(f"Connection/test failed: {exc}")
        raise
    finally:
        if conn is not None:
            try:
                conn.disconnect()
                print("Disconnected safely.")
            except Exception as exc:
                print(f"Disconnect warning: {exc}")

if __name__ == "__main__":
    main()
