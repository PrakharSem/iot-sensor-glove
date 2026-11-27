# Upload, stream and verify saved recordings against a Firebase Realtime Database
import argparse, csv, json, os, statistics as st, threading, time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
FILES = ROOT / 'recordings'
LOGS = ROOT / 'analysis' / 'output' / 'cloud'
BATCH_SPLIT_S = 0.02  # rows received closer together than this came in the same poll


def call(db, path, method='GET', body=None, timeout=15):
    data = None if body is None else json.dumps(body, separators=(',', ':')).encode()
    req = Request(db.rstrip('/') + '/glove/' + path + '.json' + ('?print=silent' if method != 'GET' else ''),
                  data=data, method=method, headers={'Content-Type': 'application/json'})
    t0 = time.perf_counter()
    with urlopen(req, timeout=timeout) as r:
        payload = r.read()
        status = r.status
    return status, (time.perf_counter() - t0) * 1000, len(data or b''), (json.loads(payload) if payload else None)


def read_lines(name):
    path = FILES / name / 'capacitive.csv'
    if not path.is_file():
        raise SystemExit('Recording not found: ' + str(path))
    text = path.read_text(encoding='utf-8').splitlines()
    return text[0], [l for l in text[1:] if l]


def poll_batches(header, lines):
    # rebuild the original poll batches from the laptop receipt times
    cols = header.split(',')
    if 'host_elapsed_ms' in cols:  # USB file, one line at a time
        k = cols.index('host_elapsed_ms'); times = [float(l.split(',')[k]) / 1000 for l in lines]
    else:
        times = [datetime.fromisoformat(l.split(',', 1)[0]).timestamp() for l in lines]
    groups, start = [], 0
    for i in range(1, len(lines) + 1):
        if i == len(lines) or times[i] - times[i - 1] > BATCH_SPLIT_S:
            groups.append((times[start], lines[start:i])); start = i
    return groups


def put_meta(db, name, header, n_lines, n_batches, mode):
    call(db, f'recordings/{name}/meta', 'PUT', {'header': header, 'lines': n_lines, 'batches': n_batches,
                                                'mode': mode, 'uploaded_utc': datetime.now(timezone.utc).isoformat()})
    call(db, f'index/{name}', 'PUT', {'lines': n_lines, 'batches': n_batches, 'mode': mode})


def listen(db, name, arrivals, ready, stop):
    # subscribe to the batches node and note when each new batch shows up
    req = Request(db.rstrip('/') + f'/glove/recordings/{name}/batches.json',
                  headers={'Accept': 'text/event-stream'})
    with urlopen(req, timeout=60) as r:
        event = None
        ready.set()
        while not stop.is_set():
            line = r.readline()
            if not line:
                break
            line = line.decode().strip()
            if line.startswith('event:'):
                event = line[6:].strip()
            elif line.startswith('data:') and event in ('put', 'patch'):
                now = time.time()
                msg = json.loads(line[5:])
                if msg and msg.get('path', '/') != '/' and msg.get('data'):
                    key = msg['path'].strip('/').split('/')[0]
                    arrivals.setdefault(key, now)


def stream(db, name, speed):
    header, lines = read_lines(name)
    groups = poll_batches(header, lines)
    call(db, f'recordings/{name}', 'DELETE')
    put_meta(db, name, header, len(lines), len(groups), 'stream')
    arrivals, ready, stop = {}, threading.Event(), threading.Event()
    threading.Thread(target=listen, args=(db, name, arrivals, ready, stop), daemon=True).start()
    ready.wait(15); time.sleep(1)
    LOGS.mkdir(parents=True, exist_ok=True)
    log, t_first, wall0 = [], groups[0][0], time.time()
    print(f'Streaming {len(lines)} lines in {len(groups)} batches ({(groups[-1][0] - t_first) / speed:.0f} s)')
    for k, (t_orig, chunk) in enumerate(groups):
        delay = wall0 + (t_orig - t_first) / speed - time.time()
        if delay > 0:
            time.sleep(delay)
        sent = time.time()
        try:
            status, rtt, size, _ = call(db, f'recordings/{name}/batches/{k:05d}', 'PUT', {'sent_s': sent, 'rows': chunk})
        except Exception as e:  # count it as a failed write and carry on
            status, rtt, size = 'error: ' + str(e)[:80], None, 0
        log.append({'batch': k, 'lines': len(chunk), 'bytes': size, 'sent_s': sent, 'status': status, 'write_rtt_ms': rtt})
        if k % 50 == 0:
            print(f'  batch {k}/{len(groups)}  write {rtt and round(rtt)} ms')
    deadline = time.time() + 10
    while len(arrivals) < len(groups) and time.time() < deadline:
        time.sleep(0.2)
    stop.set()
    for row in log:
        got = arrivals.get(f"{row['batch']:05d}")
        row['delivery_ms'] = (got - row['sent_s']) * 1000 if got else None
    path = LOGS / f'{name}_stream_log.csv'
    with path.open('w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(log[0])); w.writeheader(); w.writerows(log)
    summary = summarise(name, log, len(lines), speed)
    save_summary(summary)
    print(json.dumps(summary, indent=1))


def summarise(name, log, n_lines, speed):
    ok = [r for r in log if r['status'] in (200, 204)]
    rtt = sorted(r['write_rtt_ms'] for r in ok)
    dl = sorted(r['delivery_ms'] for r in log if r['delivery_ms'] is not None)
    q = lambda a, p: a[min(len(a) - 1, int(p * len(a)))] if a else None
    return {'recording': name, 'mode': 'stream', 'speed': speed, 'lines': n_lines, 'batches': len(log),
            'successful_writes': len(ok), 'failed_writes': len(log) - len(ok),
            'bytes_sent': sum(r['bytes'] for r in log),
            'write_rtt_ms': {'median': st.median(rtt) if rtt else None, 'p95': q(rtt, .95), 'max': rtt[-1] if rtt else None},
            'deliveries_observed': len(dl),
            'delivery_ms': {'median': st.median(dl) if dl else None, 'p95': q(dl, .95), 'max': dl[-1] if dl else None},
            'finished_utc': datetime.now(timezone.utc).isoformat()}


def save_summary(summary):
    LOGS.mkdir(parents=True, exist_ok=True)
    path = LOGS / 'cloud_metrics.json'
    data = json.loads(path.read_text()) if path.exists() else []
    data = [d for d in data if not (d['recording'] == summary['recording'] and d['mode'] == summary['mode'])]
    data.append(summary)
    path.write_text(json.dumps(data, indent=2))


def upload(db, names):
    for name in names:
        header, lines = read_lines(name)
        chunks = [lines[i:i + 500] for i in range(0, len(lines), 500)]
        call(db, f'recordings/{name}', 'DELETE')
        put_meta(db, name, header, len(lines), len(chunks), 'upload')
        rtts, sent = [], 0
        for k, chunk in enumerate(chunks):
            status, rtt, size, _ = call(db, f'recordings/{name}/batches/{k:05d}', 'PUT',
                                        {'sent_s': time.time(), 'rows': chunk}, timeout=60)
            rtts.append(rtt); sent += size
        summary = {'recording': name, 'mode': 'upload', 'lines': len(lines), 'requests': len(chunks),
                   'bytes_sent': sent, 'total_ms': sum(rtts), 'throughput_kB_s': sent / sum(rtts),
                   'finished_utc': datetime.now(timezone.utc).isoformat()}
        save_summary(summary)
        print(f'{name}: {len(lines)} lines, {sent / 1024:.0f} KiB in {sum(rtts) / 1000:.1f} s')


def fetch(db, name):
    _, _, _, meta = call(db, f'recordings/{name}/meta')
    _, _, _, batches = call(db, f'recordings/{name}/batches', timeout=60)
    if not meta or not batches:
        return None, []
    items = batches.items() if isinstance(batches, dict) else enumerate(batches)
    lines = [l for _, b in sorted(items, key=lambda kv: int(kv[0])) if b for l in b['rows']]
    return meta['header'], lines


def verify(db, names):
    results = []
    for name in names:
        header, local = read_lines(name)
        t0 = time.perf_counter()
        cloud_header, cloud = fetch(db, name)
        ms = (time.perf_counter() - t0) * 1000
        same = sum(a == b for a, b in zip(local, cloud))
        res = {'recording': name, 'mode': 'verify', 'local_lines': len(local), 'cloud_lines': len(cloud),
               'identical_lines': same, 'header_match': cloud_header == header,
               'complete_match': cloud_header == header and same == len(local) == len(cloud),
               'download_ms': ms, 'finished_utc': datetime.now(timezone.utc).isoformat()}
        save_summary(res); results.append(res)
        print(f"{name}: {same}/{len(local)} identical lines, header {'ok' if res['header_match'] else 'DIFFERENT'}, "
              f"download {ms / 1000:.1f} s")
    return results


if __name__ == '__main__':
    p = argparse.ArgumentParser(description='Send saved glove recordings to Firebase and check them. '
                                            'The database URL can also come from GLOVE_CLOUD_DB.')
    p.add_argument('--db', default=os.environ.get('GLOVE_CLOUD_DB'))
    sub = p.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('stream', help='replay a recording at its original batch timing and time each delivery')
    s.add_argument('recording'); s.add_argument('--speed', type=float, default=1.0)
    u = sub.add_parser('upload', help='upload whole recordings in 500-line requests')
    u.add_argument('recordings', nargs='+')
    v = sub.add_parser('verify', help='download recordings and compare them line by line with the local CSV')
    v.add_argument('recordings', nargs='+')
    a = p.parse_args()
    if not a.db or not a.db.startswith('https://'):
        raise SystemExit('Give the Firebase Realtime Database URL with --db or GLOVE_CLOUD_DB')
    if a.cmd == 'stream':
        stream(a.db, a.recording, a.speed)
    elif a.cmd == 'upload':
        upload(a.db, a.recordings)
    else:
        verify(a.db, a.recordings)
