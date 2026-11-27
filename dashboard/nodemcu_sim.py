# Stand-in for the NodeMCU: serves a saved recording at /samples so wireless.py can be tested without hardware
import argparse, csv, threading, time
from collections import deque
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path

FILES = Path(__file__).resolve().parents[1] / 'recordings'
UNO = ['sequence', 'scan_start_ms', 'thumb_start_ms', 'thumb_end_ms', 'thumb_pf', 'index_start_ms', 'index_end_ms',
       'index_pf', 'middle_start_ms', 'middle_end_ms', 'middle_pf', 'ring_start_ms', 'ring_end_ms', 'ring_pf']
BUFFER = deque(maxlen=128)  # same size as the firmware buffer
LOCK = threading.Lock()


def replay(name, speed):
    with (FILES / name / 'capacitive.csv').open(newline='') as f:
        rows = list(csv.DictReader(f))
    t0, w0 = int(rows[0]['scan_start_ms']), time.monotonic()
    for r in rows:  # lines missing from the recording stay missing here too
        delay = w0 + (int(r['scan_start_ms']) - t0) / 1000 / speed - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        with LOCK:
            BUFFER.append(','.join(r[k] for k in UNO))
    print('Replay finished:', len(rows), 'lines', flush=True)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path != '/samples':
            self.send_response(404); self.end_headers(); return
        with LOCK:
            body = ''.join(l + '\n' for l in BUFFER).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'text/plain')
        self.send_header('X-Glove-Session', 'simulated-0')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description='Serve a saved recording the way the NodeMCU does.')
    p.add_argument('recording'); p.add_argument('--port', type=int, default=8081)
    p.add_argument('--speed', type=float, default=1.0)
    a = p.parse_args()
    threading.Thread(target=replay, args=(a.recording, a.speed), daemon=True).start()
    print(f'Simulated NodeMCU on 127.0.0.1:{a.port} replaying {a.recording}', flush=True)
    ThreadingHTTPServer(('127.0.0.1', a.port), Handler).serve_forever()
