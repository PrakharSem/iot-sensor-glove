# Extra evaluation of the saved recordings: delay, loss pattern, conditioning, data volume
from pathlib import Path
from datetime import datetime
from collections import Counter
import csv, json, math, statistics as st

import numpy as np
from scipy.ndimage import median_filter, uniform_filter1d
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]
REC = ROOT / 'recordings'
OUT = ROOT / 'analysis' / 'output'
FIG = ROOT / 'analysis' / 'figures'
FINGERS = ['thumb', 'index', 'middle', 'ring']
UNO_FIELDS = ['sequence', 'scan_start_ms', 'thumb_start_ms', 'thumb_end_ms', 'thumb_pf',
              'index_start_ms', 'index_end_ms', 'index_pf', 'middle_start_ms', 'middle_end_ms',
              'middle_pf', 'ring_start_ms', 'ring_end_ms', 'ring_pf']
SELECTED = {  # wireless trials used in the report
    'thumb': 'thumb_press_retry_2026-11-26_17-09-48_690455',
    'index': 'index_press_2026-11-26_16-49-16_582006',
    'middle': 'middle_press_2026-11-26_16-50-24_020866',
    'ring': 'ring_press_retry2_2026-11-26_17-13-16_907328',
    'idle': 'wireless_5min_retry_2026-11-26_17-02-29_955760',
}
NOMINAL_MS = 25
BUFFER_LINES = 128
POLL_SLEEP_S = 0.5
BATCH_SPLIT_S = 0.02  # host receipt times further apart than this start a new poll batch

plt.rcParams.update({'font.family': 'serif', 'font.serif': ['Times New Roman', 'DejaVu Serif'],
                     'font.size': 10, 'axes.spines.top': False, 'axes.spines.right': False,
                     'figure.dpi': 150})
COLORS = {'thumb': '#1f77b4', 'index': '#d62728', 'middle': '#2ca02c', 'ring': '#9467bd'}


def load(folder):
    path = REC / folder / 'capacitive.csv'
    with path.open(newline='') as f:
        rows = list(csv.DictReader(f))
    usb = 'host_elapsed_ms' in rows[0]
    if usb:  # monotonic laptop clock, ms
        host = np.array([float(r['host_elapsed_ms']) / 1000 for r in rows])
    else:
        host = np.array([datetime.fromisoformat(r['host_received_utc']).timestamp() for r in rows])
    dev = np.array([int(r['scan_start_ms']) / 1000 for r in rows])
    seq = np.array([int(r['sequence']) for r in rows])
    vals = np.array([[float(r[f + '_pf']) for f in FINGERS] for r in rows])
    t = (dev - dev[0])
    line_bytes = np.array([len(','.join(r[k] for k in UNO_FIELDS)) + 2 for r in rows])  # println adds CR LF
    return dict(name=folder, usb=usb, host=host, dev=dev, t=t, seq=seq, vals=vals, line_bytes=line_bytes)


def batches(host):
    starts = [0] + [i for i in range(1, len(host)) if host[i] - host[i - 1] > BATCH_SPLIT_S]
    ids = np.zeros(len(host), int)
    for k, s in enumerate(starts):
        ids[s:] = k
    return np.array(starts), ids


def pct(a, q):
    return float(np.percentile(a, q))


# 1. delivery delay
def delivery_delay(r):
    # clocks aren't synced, so fit a line under the fastest arrivals and measure everything above it
    off = r['host'] - r['dev']
    if r['usb']:
        env_x, env_y = r['dev'], off
    else:
        starts, ids = batches(r['host'])
        last = np.r_[starts[1:] - 1, len(off) - 1]
        env_x, env_y = r['dev'][last], off[last]
    a, b = np.polyfit(env_x, env_y, 1)
    resid = env_y - (a * env_x + b)
    b += np.percentile(resid, 1)  # line under the lower envelope
    age = off - (a * r['dev'] + b)
    age -= age.min()
    out = dict(file=r['name'], link='USB' if r['usb'] else 'Wi-Fi', scans=len(age),
               drift_ppm=float(a * 1e6), age_median_ms=pct(age, 50) * 1000,
               age_p95_ms=pct(age, 95) * 1000, age_max_ms=float(age.max()) * 1000)
    if not r['usb']:
        starts, ids = batches(r['host'])
        poll = np.diff(r['host'][starts])
        out.update(polls=len(starts), scans_per_poll=len(age) / len(starts),
                   poll_median_s=pct(poll, 50), poll_p95_s=pct(poll, 95), poll_max_s=float(poll.max()),
                   http_fetch_median_s=pct(poll, 50) - POLL_SLEEP_S)
    return out, age


# 2. where the missing scans are
def loss_pattern(r):
    seq = r['seq']
    d = np.diff(seq)
    gap_idx = np.where(d > 1)[0]
    sizes = d[gap_idx] - 1
    n, m = len(seq), int(sizes.sum())
    out = dict(file=r['name'], link='USB' if r['usb'] else 'Wi-Fi', scans=n, missing=m,
               loss_pct=100 * m / (n + m) if n + m else 0.0, gaps=int(len(sizes)),
               single_scan_gaps=int((sizes == 1).sum()),
               missing_in_gaps_le3=int(sizes[sizes <= 3].sum()),
               largest_gap_scans=int(sizes.max()) if len(sizes) else 0,
               histogram={str(k): v for k, v in sorted(Counter(sizes.tolist()).items())})
    if not r['usb'] and len(sizes):
        starts, ids = batches(r['host'])
        poll = np.diff(r['host'][starts])
        within = ids[gap_idx] == ids[gap_idx + 1]
        # a boundary gap can only be buffer overflow if that poll took longer than the buffer holds
        boundary = ~within
        long_poll = np.zeros(len(gap_idx), bool)
        for j, g in enumerate(gap_idx):
            if boundary[j]:
                k = ids[g + 1]
                long_poll[j] = poll[k - 1] > BUFFER_LINES * NOMINAL_MS / 1000
        out.update(poll_boundaries=int(len(starts) - 1),
                   boundary_share_of_positions_pct=100 * (len(starts) - 1) / (len(seq) - 1),
                   gaps_at_boundary=int(boundary.sum()),
                   missing_within_poll=int(sizes[within].sum()),
                   missing_at_poll_boundary=int(sizes[boundary].sum()),
                   missing_possible_buffer_overwrite=int(sizes[long_poll].sum()))
    return out


# 3. signal conditioning
def condition(x, med=5, avg=5):
    return uniform_filter1d(median_filter(x, size=med, mode='nearest'), size=avg, mode='nearest')


def detrend(t, x, window_s=20.0):
    # slow rolling median removes baseline drift
    n = max(3, int(round(window_s * 1000 / NOMINAL_MS)) | 1)
    return x - median_filter(x, size=n, mode='nearest')


def detect_events(t, x, min_s=1.0, merge_s=0.5):  # intended presses last about 3 s
    # threshold halfway between rest (P20) and pressed (P90) level, same rule for every finger
    base, top = np.percentile(x, 20), np.percentile(x, 90)
    thr = base + 0.5 * (top - base)
    on = x > thr
    events, start = [], None
    for i, v in enumerate(on):
        if v and start is None:
            start = i
        if (not v or i == len(on) - 1) and start is not None:
            end = i
            events.append([t[start], t[end]])
            start = None
    merged = []
    for e in events:
        if merged and e[0] - merged[-1][1] < merge_s:
            merged[-1][1] = e[1]
        else:
            merged.append(e)
    return [e for e in merged if e[1] - e[0] >= min_s], float(thr)


# 4. send-on-change
def send_on_change(t, vals, thr, heartbeat_s=1.0):
    sent = [0]
    last = vals[0].copy(); last_t = t[0]
    recon = np.empty_like(vals); recon[0] = last
    for i in range(1, len(t)):
        if np.any(np.abs(vals[i] - last) > thr) or t[i] - last_t >= heartbeat_s:
            last = vals[i].copy(); last_t = t[i]; sent.append(i)
        recon[i] = last
    return len(sent), recon


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    folders = sorted(p.parent.name for p in REC.glob('*/capacitive.csv'))
    data = {}
    for f in folders:
        with (REC / f / 'capacitive.csv').open() as fh:
            if sum(1 for _ in fh) < 3:  # header-only files from aborted starts
                continue
        data[f] = load(f)
    usb = [f for f in data if data[f]['usb'] and len(data[f]['seq']) > 200]
    sel = {k: data[v] for k, v in SELECTED.items()}
    M = {}

    # 1. delay
    delays, ages = [], {}
    for f in usb + list(SELECTED.values()):
        o, age = delivery_delay(data[f]); delays.append(o); ages[f] = age
    M['delivery_delay'] = delays
    usb_age = np.concatenate([ages[f] for f in usb])
    wifi_age = np.concatenate([ages[v] for v in SELECTED.values()])
    M['delivery_delay_pooled'] = {
        'usb': dict(files=len(usb), scans=len(usb_age), median_ms=pct(usb_age, 50) * 1000,
                    p95_ms=pct(usb_age, 95) * 1000, max_ms=float(usb_age.max()) * 1000),
        'wifi': dict(files=len(SELECTED), scans=len(wifi_age), median_ms=pct(wifi_age, 50) * 1000,
                     p95_ms=pct(wifi_age, 95) * 1000, max_ms=float(wifi_age.max()) * 1000)}

    # 2. loss
    M['loss'] = [loss_pattern(data[f]) for f in usb + list(SELECTED.values())]
    u = [x for x in M['loss'] if x['link'] == 'USB']
    w = [x for x in M['loss'] if x['link'] == 'Wi-Fi']
    def pool(group):
        n = sum(x['scans'] for x in group); m = sum(x['missing'] for x in group)
        return dict(files=len(group), scans=n, missing=m, loss_pct=100 * m / (n + m),
                    gaps=sum(x['gaps'] for x in group), single_scan_gaps=sum(x['single_scan_gaps'] for x in group),
                    missing_in_gaps_le3=sum(x['missing_in_gaps_le3'] for x in group),
                    poll_boundaries=sum(x.get('poll_boundaries', 0) for x in group),
                    gaps_at_boundary=sum(x.get('gaps_at_boundary', 0) for x in group),
                    missing_within_poll=sum(x.get('missing_within_poll', 0) for x in group),
                    missing_at_poll_boundary=sum(x.get('missing_at_poll_boundary', 0) for x in group),
                    missing_possible_buffer_overwrite=sum(x.get('missing_possible_buffer_overwrite', 0) for x in group))
    M['loss_pooled'] = {'usb': pool(u), 'wifi': pool(w)}

    # 3. conditioning: idle noise and drift
    idle = sel['idle']; t, V = idle['t'], idle['vals']
    win = (t >= 10) & (t < 70)
    cond = {}
    for j, f in enumerate(FINGERS):
        raw = V[:, j]; c = condition(raw); dt = detrend(t, c)
        first, last = t < 30, t > t[-1] - 30
        cond[f] = dict(raw_sd=float(np.std(raw[win], ddof=1)), filtered_sd=float(np.std(c[win], ddof=1)),
                       sd_reduction_pct=100 * (1 - np.std(c[win], ddof=1) / np.std(raw[win], ddof=1)),
                       raw_drift=float(np.median(raw[last]) - np.median(raw[first])),
                       detrended_drift=float(np.median(dt[last]) - np.median(dt[first])))
    M['conditioning_idle'] = cond

    # 3b. press trials; noise comes from the long resting run
    press = {}
    for f in FINGERS:
        r = sel[f]; j = FINGERS.index(f); t2 = r['t']; raw = r['vals'][:, j]; c = condition(raw)
        res = {}
        for label, x, noise in [('raw', raw, cond[f]['raw_sd']), ('filtered', c, cond[f]['filtered_sd'])]:
            base = pct(x, 20); amp = pct(x, 95) - base
            ev, thr = detect_events(t2, x)
            res[label] = dict(rest_level_p20=base, response_p95_minus_p20=amp, idle_sd=noise,
                              snr=amp / noise, events=len(ev), threshold=thr,
                              event_times=[[round(float(a), 2), round(float(b), 2)] for a, b in ev])
        res['peak_retained_pct'] = 100 * (pct(c, 99) - pct(c, 20)) / (pct(raw, 99) - pct(raw, 20))
        press[f] = res
    M['conditioning_press'] = press

    # 4. data volume and send-on-change
    lb = idle['line_bytes']
    starts, ids = batches(idle['host'])
    new_per_poll = len(idle['seq']) / len(starts)
    poll_med = M['delivery_delay'][-1]['poll_median_s']
    M['data_volume'] = dict(
        mean_line_bytes=float(lb.mean()),
        serial_bytes_per_s_nominal=float(lb.mean() * 1000 / NOMINAL_MS),
        serial_link_utilisation_pct=float(100 * lb.mean() * 10 * (1000 / NOMINAL_MS) / 115200),
        http_body_bytes_per_poll_full_buffer=float(lb.mean() - 1) * BUFFER_LINES,  # NodeMCU stores without CR
        new_scans_per_poll=new_per_poll,
        redundant_lines_pct=100 * (1 - new_per_poll / BUFFER_LINES),
        http_bytes_per_s=float((lb.mean() - 1) * BUFFER_LINES / poll_med),
        useful_bytes_per_s=float((lb.mean() - 1) * len(idle['seq']) / (idle['t'][-1])))
    soc = []
    for thr in [0.0, 0.05, 0.1, 0.2, 0.3, 0.5]:
        rows = {}
        for key in ['idle'] + FINGERS:
            r = sel[key]
            n, rec = send_on_change(r['t'], r['vals'], thr)
            rmse = float(np.sqrt(np.mean((rec - r['vals']) ** 2)))
            entry = dict(packets=n, scans=len(r['t']), reduction_pct=100 * (1 - n / len(r['t'])), rmse_pf=rmse)
            if key in FINGERS:
                ev, _ = detect_events(r['t'], condition(rec[:, FINGERS.index(key)]))
                entry['events_after_reconstruction'] = len(ev)
            rows[key] = entry
        soc.append(dict(threshold_pf=thr, **rows))
    M['send_on_change'] = soc

    # radio power from the ESP8266EX datasheet v7.1 (typical values at 3.3 V), not measured
    v = 3.3
    M['radio_power_estimate'] = dict(
        source='ESP8266EX Datasheet v7.1, Table 5-3 (typical, 3.3 V) and Table 3-4',
        modem_sleep_mW=15 * v, rx_mW=56 * v, tx_11n_mW=120 * v, tx_11b_mW=170 * v)

    (OUT / 'final_metrics.json').write_text(json.dumps(M, indent=2))
    figures(data, usb, sel, ages, press, soc)
    print(json.dumps({k: M[k] for k in ['delivery_delay_pooled', 'loss_pooled', 'conditioning_idle',
                                         'data_volume']}, indent=1))
    for f in FINGERS:
        p = press[f]
        print(f, 'events raw/filt', p['raw']['events'], p['filtered']['events'],
              'snr raw/filt %.1f/%.1f' % (p['raw']['snr'], p['filtered']['snr']),
              'peak kept %.1f%%' % p['peak_retained_pct'], p['filtered']['event_times'])
    for s in soc:
        print(s['threshold_pf'], {k: (round(s[k]['reduction_pct'], 1), round(s[k]['rmse_pf'], 3),
                                      s[k].get('events_after_reconstruction')) for k in ['idle'] + FINGERS})


def figures(data, usb, sel, ages, press, soc):
    FIG.mkdir(parents=True, exist_ok=True)
    # Delivery delay distributions
    fig, ax = plt.subplots(1, 2, figsize=(6.3, 2.6))
    usb_age = np.concatenate([ages[f] for f in usb]) * 1000
    wifi_age = np.concatenate([ages[v] for v in SELECTED.values()]) * 1000
    ax[0].hist(usb_age, bins=np.arange(0, 60, 1), color='#555555')
    ax[0].set(title='USB serial (3-19 Nov)', xlabel='Additional delay on arrival (ms)', ylabel='Scans')
    ax[1].hist(wifi_age, bins=np.arange(0, 1600, 25), color='#1f77b4')
    ax[1].set(title='Wi-Fi via NodeMCU (26 Nov)', xlabel='Additional delay on arrival (ms)')
    for a, x in [(ax[0], usb_age), (ax[1], wifi_age)]:
        a.axvline(np.median(x), color='k', ls='--', lw=1)
    fig.tight_layout(); fig.savefig(FIG / 'delivery_delay.pdf'); plt.close(fig)

    # Loss pattern: gap size histogram Wi-Fi
    gaps = Counter()
    for v in SELECTED.values():
        d = np.diff(data[v]['seq']); gaps.update((d[d > 1] - 1).tolist())
    labels = ['1', '2', '3', '4-10', '>10']
    counts = [gaps[1], gaps[2], gaps[3], sum(c for k, c in gaps.items() if 4 <= k <= 10),
              sum(c for k, c in gaps.items() if k > 10)]
    fig, (ax, bx) = plt.subplots(1, 2, figsize=(6.3, 2.6), gridspec_kw={'width_ratios': [1.3, 1]})
    ax.bar(labels, counts, color='#1f77b4')
    for i, c in enumerate(counts):
        ax.text(i, c, str(c), ha='center', va='bottom', fontsize=9)
    ax.set(xlabel='Consecutive missing scans in one gap', ylabel='Number of gaps', title='Gap sizes (Wi-Fi trials)')
    lw = [loss_pattern(data[v]) for v in SELECTED.values()]
    gaps_total = sum(x['gaps'] for x in lw); at_b = sum(x['gaps_at_boundary'] for x in lw)
    expected = 100 * sum(x['poll_boundaries'] for x in lw) / sum(x['scans'] - 1 for x in lw)
    vals = [expected, 100 * at_b / gaps_total]
    bx.bar(['Expected if\nrandom', 'Observed'], vals, color=['#bbbbbb', '#1f77b4'])
    for i, c in enumerate(vals):
        bx.text(i, c, f'{c:.1f}%', ha='center', va='bottom', fontsize=9)
    bx.set(ylabel='Gaps at a poll boundary (%)', ylim=(0, 100), title='Gap position')
    fig.tight_layout(); fig.savefig(FIG / 'gap_sizes.pdf'); plt.close(fig)

    # Conditioning: idle ring raw/filtered/detrended and index press raw/filtered with events
    idle = sel['idle']; t = idle['t']; ring = idle['vals'][:, 3]; c = condition(ring)
    fig, ax = plt.subplots(3, 1, figsize=(6.3, 6.6))
    m = (t >= 10) & (t < 20)
    ax[0].plot(t[m], ring[m], color='#bbbbbb', lw=.8, label='Raw')
    ax[0].plot(t[m], c[m], color=COLORS['ring'], lw=1.2, label='Median + moving average')
    ax[0].set(title='Idle ring channel, 10-20 s', ylabel='pF'); ax[0].legend(frameon=False, fontsize=8)
    base = median_filter(c, size=int(20000 / NOMINAL_MS) | 1, mode='nearest')
    ax[1].plot(t, c, color=COLORS['ring'], lw=.6, label='Filtered')
    ax[1].plot(t, base, color='k', lw=1.2, label='20 s rolling median baseline')
    ax[1].set(title='Ring baseline drift over the long idle recording', ylabel='pF')
    ax[1].legend(frameon=False, fontsize=8)
    r = sel['index']; ti = r['t']; x = r['vals'][:, 1]; ci = condition(x); p = press['index']['filtered']
    ax[2].plot(ti, x, color='#bbbbbb', lw=.8, label='Raw')
    ax[2].plot(ti, ci, color=COLORS['index'], lw=1.1, label='Filtered')
    ax[2].axhline(p['threshold'], color='k', ls=':', lw=1, label='Detection threshold')
    for a, b in p['event_times']:
        ax[2].axvspan(a, b, color=COLORS['index'], alpha=.12, lw=0)
    ax[2].set(title='Index press trial with detected response periods', xlabel='Time (s)', ylabel='pF')
    ax[2].legend(frameon=False, fontsize=8, loc='upper right')
    fig.tight_layout(); fig.savefig(FIG / 'conditioning.pdf'); plt.close(fig)

    # Send-on-change trade-off
    fig, ax1 = plt.subplots(figsize=(5.2, 2.6))
    th = [s['threshold_pf'] for s in soc]
    for key, col in [('idle', 'k')] + [(f, COLORS[f]) for f in FINGERS]:
        ax1.plot(th, [s[key]['reduction_pct'] for s in soc], marker='o', ms=3, color=col,
                 label='Idle (long run)' if key == 'idle' else key.capitalize() + ' trial')
    ax1.set(xlabel='Send threshold (pF)', ylabel='Fewer transmissions (%)', ylim=(0, 100))
    ax1.legend(frameon=False, fontsize=7, ncol=2)
    fig.tight_layout(); fig.savefig(FIG / 'send_on_change.pdf'); plt.close(fig)


if __name__ == '__main__':
    main()
