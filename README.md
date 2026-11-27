# IoT-Enabled Sensor Glove

Source code and recordings for the CSD493 project *IoT-Enabled Sensor Glove for Hand Movement and Fingertip Contact Monitoring* (Shiv Nadar Institution of Eminence, Monsoon 2026).

Four 3D-printed, CNT-coated capacitive sensors sit on the thumb, index, middle and ring fingertips. An Arduino Uno reads them 40 times a second and sends CSV lines to a NodeMCU (ESP8266), which buffers them and serves them over Wi-Fi. A Python service on the laptop polls the NodeMCU, saves named recordings, shows a live dashboard and can copy recordings to a Firebase cloud database.

```
Uno (4 sensors) --UART--> NodeMCU ESP8266 --Wi-Fi/HTTP--> laptop (wireless.py) --> CSV + dashboard
                                                                              \--> Firebase (optional)
```

## Folders

| Folder | Contents |
|---|---|
| `firmware/uno_usb` | Uno sketch for USB recording (waits for `S` from `record_glove.py`) |
| `firmware/uno_wireless` | Uno sketch for the Wi-Fi setup (starts on power-up) |
| `firmware/nodemcu_live` | NodeMCU sketch: receives the Uno lines on D7, keeps the last 128, serves `/samples` |
| `recording/record_glove.py` | USB recorder |
| `dashboard/` | Live and replay dashboard (`wireless.py`, `server.py`, `index.html`), cloud tools (`cloud_sync.py`) and a NodeMCU simulator (`nodemcu_sim.py`) |
| `analysis/` | `final_analysis.py` (all extra results in Chapter 5 of the report), plus two quick review scripts |
| `analysis/output/` | Metrics produced for the report, including the cloud transfer logs |
| `recordings/` | Every capacitive recording, one folder per trial with its `capacitive.csv` |
| `exploratory/` | Early processing code for the lab's resistive mudra data (the data itself is not included) |

## Setup

Python 3.10 or later.

```
pip install -r requirements.txt
```

Arduino IDE: install the `Capacitor` library ([codewrite/arduino-capacitor](https://github.com/codewrite/arduino-capacitor)) for the Uno and the ESP8266 board package for the NodeMCU (board: NodeMCU 1.0 (ESP-12E Module)).

## Wiring

| Finger | Digital | Analog |
|---|---|---|
| Thumb | D2 | A0 |
| Index | D3 | A1 |
| Middle | D4 | A2 |
| Ring | D5 | A3 |

Uno TX (pin 1) goes through 10 kΩ to NodeMCU D7, and D7 goes to ground through two 10 kΩ in series (about 3.3 V at D7). Connect the two grounds and leave D8 unconnected. Both boards were powered over USB.

## Running

**USB recording:** upload `firmware/uno_usb`, set `PORT` and `SESSION_NAME` in `recording/record_glove.py`, close the Serial Monitor, then

```
python recording/record_glove.py
```

**Wi-Fi:** put your network name and password into `firmware/nodemcu_live/nodemcu_live.ino` (don't commit them), upload it to the NodeMCU, upload `firmware/uno_wireless` to the Uno, then

```
python dashboard/wireless.py --node NODEMCU_IP
```

and open http://localhost:8765/#live. Type a name and press *Start saving locally*; recordings go to `recordings/NAME_DATE_TIME/capacitive.csv`.

**Replay saved files only:** `python dashboard/server.py`, then open http://localhost:8765/#saved.

**Cloud (Firebase Realtime Database):**

```
python dashboard/wireless.py --node NODEMCU_IP --cloud DATABASE_URL     # live recordings are copied too
python dashboard/cloud_sync.py --db DATABASE_URL upload RECORDING          # or stream / verify
python dashboard/server.py --cloud DATABASE_URL                            # cloud recordings show as [Cloud]
```

`DATABASE_URL` can also be set in the `GLOVE_CLOUD_DB` environment variable. Both servers take `--port` if 8765 is busy.

**Without hardware:** `python dashboard/nodemcu_sim.py RECORDING --port 8081` serves a saved recording like the NodeMCU does, then run `wireless.py --node 127.0.0.1:8081`. This only tests the software side.

**Analysis:**

```
python analysis/final_analysis.py
```

Reads the recordings (without changing them), writes `analysis/output/final_metrics.json` and the figures in `analysis/figures/`.

## Notes on the data

- Each CSV keeps the Uno's sequence number, scan time and per-finger start/end times next to the laptop's receipt time. Missing scans are left as gaps, never filled in.
- Values are the capacitance estimates from the Capacitor library in pF. They are not calibrated to force.
- Recordings from 3 to 19 November were made over USB, and those from 26 November over Wi-Fi. `thumb_press_2026-11-26_16-48-12_479681` is an aborted start with only a header.
- The trials used in the report are listed in its appendix.

## Acknowledgements

Supervised by Dr. Karnish Tapadar (CSE) and Dr. Debarun Sengupta (EE). The earlier resistive glove recordings used in `exploratory/` came from students in Dr. Sengupta's lab and are not redistributed here.
