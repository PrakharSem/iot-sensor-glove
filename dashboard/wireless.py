# Polls the NodeMCU buffer over Wi-Fi, saves named recordings and serves the dashboard
import argparse
import csv
import io
import json
import queue
import re
import threading
import time
from datetime import datetime, timezone
from urllib.request import urlopen
import server
import cloud_sync

FIELDS = ['sequence', 'scan_start_ms', 'thumb_start_ms', 'thumb_end_ms', 'thumb_pf', 'index_start_ms', 'index_end_ms', 'index_pf', 'middle_start_ms', 'middle_end_ms', 'middle_pf', 'ring_start_ms', 'ring_end_ms', 'ring_pf']
HEADER = ['host_received_utc', 'device_elapsed_ms'] + FIELDS
STATUS = {'message': 'Waiting for NodeMCU', 'file': None, 'last_received': None, 'recording': False, 'saved_samples': 0, 'notice': '',
          'cloud': None, 'cloud_batches': 0, 'cloud_errors': 0}
CONTROL = threading.RLock()


class CloudForwarder:
    # uploads run on their own thread so a slow request never holds up polling
    def __init__(self):
        self.jobs = queue.Queue()
        self.name = None
        self.batch = 0
        self.lines = 0
        threading.Thread(target=self.run, daemon=True).start()

    def begin(self, name):
        self.name, self.batch, self.lines = name, 0, 0
        STATUS.update(cloud_batches=0, cloud_errors=0)
        self.jobs.put(('begin', name, None, None))

    def send(self, rows):
        if self.name is None:
            return
        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator='\n')
        writer.writerows(rows)
        self.jobs.put(('batch', self.name, self.batch, buf.getvalue().splitlines()))
        self.batch += 1
        self.lines += len(rows)

    def end(self):
        if self.name is not None:
            self.jobs.put(('end', self.name, self.batch, self.lines))
        self.name = None

    def run(self):
        while True:
            kind, name, k, payload = self.jobs.get()
            db = server.CLOUD
            if not db:
                continue
            try:
                if kind == 'begin':
                    cloud_sync.put_meta(db, name, ','.join(HEADER), 0, 0, 'live')
                elif kind == 'batch':
                    cloud_sync.call(db, f'recordings/{name}/batches/{k:05d}', 'PUT', {'sent_s': time.time(), 'rows': payload})
                    STATUS['cloud_batches'] += 1
                else:
                    cloud_sync.put_meta(db, name, ','.join(HEADER), payload, k, 'live')
            except Exception as error:
                STATUS['cloud_errors'] += 1
                STATUS['notice'] = 'Cloud upload error: ' + str(error)[:120]


CLOUD_FORWARDER = CloudForwarder()

class Recorder:
    def __init__(self):
        self.session = None
        self.last_seq = -1
        self.file = None
        self.origin = None
        self.save_origin = None
        self.last_stamp = None

    def stop(self):
        if self.file:
            self.file.flush()
            self.file.close()
            CLOUD_FORWARDER.end()
        self.file = None
        STATUS['recording'] = False

    def start(self, name):
        if STATUS['recording']:
            raise ValueError('Stop the current recording first')
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 _-]{0,59}', name):
            raise ValueError('Use 1–60 letters, numbers, spaces, underscores or hyphens')
        folder = server.FILES / (name.strip() + '_' + datetime.now().strftime('%Y-%m-%d_%H-%M-%S_%f'))
        folder.mkdir(parents=True)
        self.file = (folder / 'capacitive.csv').open('x', newline='')
        self.writer = csv.writer(self.file)
        self.writer.writerow(HEADER)
        self.file.flush()
        self.save_origin = None
        STATUS.update(recording=True, saved_samples=0, file=str(folder / 'capacitive.csv'), notice='')
        if server.CLOUD:
            CLOUD_FORWARDER.begin(folder.name)

    def ingest(self, session, lines):
        parsed = []
        for line in lines:
            row = next(csv.reader([line]))
            if len(row) != 14:
                continue
            try:
                seq, stamp = int(row[0]), int(row[1])
                if seq < 0 or stamp < 0:
                    continue
                values = [float(row[i]) for i in [4, 7, 10, 13]]
                for i in [2, 3, 5, 6, 8, 9, 11, 12]:
                    int(row[i])
            except ValueError:
                continue
            timings = [stamp] + [int(row[i]) for i in [2, 3, 5, 6, 8, 9, 11, 12]]
            if any(b < a for a, b in zip(timings, timings[1:])) or timings[-1]-stamp > 1000:
                continue
            parsed.append((seq, stamp, values, row))
        if not parsed:
            return 0
        # a changed session header alone isn't a reset; damaged sequence fields can cause it too
        if self.session is not None and session != self.session and self.last_stamp is not None:
            tail = parsed[-3:]
            reset = (len(tail) == 3 and all(s < self.last_seq and t < self.last_stamp for s,t,_,_ in tail)
                     and all(b[0] > a[0] and b[1] > a[1] for a,b in zip(tail,tail[1:])))
            if reset:
                self.stop()
                STATUS['notice'] = 'Acquisition timestamps and sequence restarted. Recording stopped; start a new trial.'
                self.last_seq, self.last_stamp, self.origin = -1, None, None
                with server.LOCK:
                    server.LIVE.clear()
        if self.session is None or self.last_seq == -1 or any(s > self.last_seq and (self.last_stamp is None or t > self.last_stamp) for s,t,_,_ in parsed):
            self.session = session
        accepted = 0
        saved = []
        for seq, stamp, values, row in parsed:
            if seq <= self.last_seq:  # already received in an earlier poll
                continue
            if self.last_stamp is not None and stamp <= self.last_stamp:
                continue
            if self.origin is None:
                self.origin = stamp
            elapsed = (stamp - self.origin) % (2**32)
            if self.file:
                if self.save_origin is None:
                    self.save_origin = stamp
                out = [datetime.now(timezone.utc).isoformat(), (stamp-self.save_origin) % (2**32)] + row
                self.writer.writerow(out)
                saved.append(out)
                STATUS['saved_samples'] += 1
            self.last_seq = seq
            self.last_stamp = stamp
            accepted += 1
            with server.LOCK:
                server.LIVE.append({'t': elapsed, 'seq': seq, 'values': [server.number(v) for v in values]})
                del server.LIVE[:-12000]
            STATUS['last_received'] = time.time()
        if accepted and self.file:
            self.file.flush()
        if saved and server.CLOUD:
            CLOUD_FORWARDER.send(saved)
        return accepted

RECORDER = Recorder()

def poll(address):
    while True:
        try:
            with urlopen('http://' + address + '/samples', timeout=3) as response:
                session = response.headers.get('X-Glove-Session')
                body = response.read(65536).decode('ascii')
            if not session:
                raise ValueError('Upload nodemcu_live firmware first')
            with CONTROL:
                count = RECORDER.ingest(session, body.splitlines())
            STATUS['message'] = 'Receiving from NodeMCU' if count else 'Connected; waiting for new Uno readings'
        except Exception as error:
            STATUS['message'] = 'NodeMCU unavailable: ' + str(error)
        time.sleep(0.5)

class Handler(server.Handler):
    def do_GET(self):
        if self.path == '/api/live':
            with server.LOCK:
                data = {'samples': list(server.LIVE), 'status': dict(STATUS)}
            return self.send(data)
        super().do_GET()

    def do_POST(self):
        try:
            if self.path not in ['/api/record/start', '/api/record/stop']:
                return self.send({'error': 'Not found'}, 404)
            size = int(self.headers.get('Content-Length', 0))
            if not 0 < size <= 1024:
                raise ValueError('Invalid request size')
            data = json.loads(self.rfile.read(size))
            with CONTROL:
                if self.path.endswith('/start'):
                    if STATUS['last_received'] is None or time.time()-STATUS['last_received'] > 5:
                        raise ValueError('Wait for a current live feed before starting')
                    RECORDER.start(str(data.get('name', '')).strip())
                else:
                    RECORDER.stop()
                status = dict(STATUS)
            self.send(status)
        except (ValueError, TypeError) as error:
            self.send({'error': str(error)}, 400)
        except OSError as error:
            self.send({'error': 'Could not save: '+str(error)}, 500)

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--node', required=True, help='NodeMCU address on the local network, e.g. 192.168.1.50')
    parser.add_argument('--cloud', default=server.CLOUD, help='Firebase Realtime Database URL; saved recordings are also copied there')
    parser.add_argument('--port', type=int, default=8765, help='Dashboard port on this laptop')
    args = parser.parse_args()
    server.CLOUD = args.cloud
    STATUS['cloud'] = args.cloud
    threading.Thread(target=poll, args=(args.node,), daemon=True).start()
    print(f'Dashboard: http://localhost:{args.port}/#live | NodeMCU: ' + args.node + (' | Cloud: ' + args.cloud if args.cloud else ''), flush=True)
    server.ThreadingHTTPServer(('127.0.0.1', args.port), Handler).serve_forever()
