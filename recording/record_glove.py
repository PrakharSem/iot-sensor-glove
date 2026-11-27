# USB recorder for the Uno sketch in firmware/uno_usb
from pathlib import Path
from datetime import datetime, timezone
import csv
import time

import serial

PORT = "COM3"                 # check Tools > Port in the Arduino IDE
SESSION_NAME = "test_session"  # folder prefix for this recording
DURATION_SECONDS = None        # None = record until Ctrl+C

BAUD = 115200
OUTPUT_DIR = Path(__file__).resolve().parents[1] / "recordings"

ARDUINO_COLUMNS = [
    "sequence", "scan_start_ms",
    "thumb_start_ms", "thumb_end_ms", "thumb_pf",
    "index_start_ms", "index_end_ms", "index_pf",
    "middle_start_ms", "middle_end_ms", "middle_pf",
    "ring_start_ms", "ring_end_ms", "ring_pf",
]


def main():
    if not SESSION_NAME or any(char in SESSION_NAME for char in '<>:"/\\|?*'):
        raise ValueError("SESSION_NAME contains invalid folder characters.")

    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S_%f")
    folder = OUTPUT_DIR / f"{SESSION_NAME}_{timestamp}"

    with serial.Serial(PORT, BAUD, timeout=1) as board:
        time.sleep(2)  # opening the port resets the Uno
        board.reset_input_buffer()

        folder.mkdir(parents=True, exist_ok=False)
        csv_path = folder / "capacitive.csv"

        with csv_path.open("w", newline="", encoding="utf-8") as file:
            writer = csv.writer(file)
            writer.writerow(["host_received_utc", "host_elapsed_ms", "device_elapsed_ms", *ARDUINO_COLUMNS])
            file.flush()

            start = time.monotonic()
            first_device_ms = None
            rows = 0

            board.write(b"S")
            board.flush()

            print(f"Saving to: {csv_path}")
            print("Press Ctrl+C to stop.")

            try:
                while True:
                    if DURATION_SECONDS is not None and time.monotonic() - start >= DURATION_SECONDS:
                        break

                    raw = board.readline()
                    received = datetime.now(timezone.utc)
                    host_elapsed_ms = (time.monotonic() - start) * 1000

                    if not raw:
                        if rows == 0 and host_elapsed_ms > 10000:
                            raise RuntimeError("No readings received. Check the sketch and port.")
                        continue

                    line = raw.decode("ascii", errors="replace").strip()
                    if not line or line.startswith("sequence,"):
                        continue

                    fields = line.split(",")
                    try:
                        if len(fields) != len(ARDUINO_COLUMNS):
                            raise ValueError("Unexpected column count")
                        device_ms = int(fields[1])
                        for value in fields:
                            float(value)
                    except ValueError:
                        print(f"Skipped invalid line: {line}")
                        continue

                    if first_device_ms is None:
                        first_device_ms = device_ms

                    # modulo handles the millis() rollover (sessions under 49.7 days)
                    device_elapsed_ms = (device_ms - first_device_ms) % (2**32)

                    writer.writerow([
                        received.isoformat(timespec="milliseconds"),
                        round(host_elapsed_ms, 3),
                        device_elapsed_ms,
                        *fields,
                    ])
                    file.flush()
                    rows += 1

                    if rows % 20 == 0:
                        print(f"{rows} rows saved | {device_elapsed_ms / 1000:.1f} s")

            except KeyboardInterrupt:
                print("\nRecording stopped.")

            finally:
                print(f"Saved {rows} rows to {csv_path}")


if __name__ == "__main__":
    main()
