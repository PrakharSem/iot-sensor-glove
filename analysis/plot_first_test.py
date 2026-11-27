# Plots for the first USB test (each fingertip pressed in turn)
from pathlib import Path
import csv

import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]
FINGERS = ['thumb', 'index', 'middle', 'ring']
COLORS = ['#1976b8', '#dd7823', '#289269', '#9359ad']

path = ROOT / 'recordings' / 'first_test' / 'capacitive.csv'
out = ROOT / 'analysis' / 'output' / 'first_test'
out.mkdir(parents=True, exist_ok=True)

rows = list(csv.DictReader(path.open()))
t = np.array([float(r['device_elapsed_ms']) / 1000 for r in rows])
seq = np.array([int(r['sequence']) for r in rows])
t0 = float(rows[0]['scan_start_ms'])
base = {}

fig, ax = plt.subplots(4, 1, figsize=(13, 10), sharex=True, layout='constrained')
for a, f, c in zip(ax, FINGERS, COLORS):
    y = np.array([float(r[f + '_pf']) for r in rows])
    # plot each finger at the middle of its own measurement window
    tt = (np.array([(float(r[f + '_start_ms']) + float(r[f + '_end_ms'])) / 2 for r in rows]) - t0) / 1000
    assert np.isfinite(y).all()
    base[f] = np.median(y[(t >= 1) & (t < 5)])
    a.plot(tt, y, color=c, lw=.8)
    a.set_ylabel(f.title() + ' (pF)')
    a.grid(alpha=.2)
    a.set_ylim(bottom=min(0, y.min()))
    print(f, 'range', y.min(), y.max(), 'reference', base[f])
ax[-1].set_xlabel('Time from first scan (s)')
fig.suptitle('First glove recording: raw capacitance estimates (separate vertical scales)', fontsize=15)
fig.savefig(out / 'raw_fingers.png', dpi=160)
plt.close(fig)

fig, a = plt.subplots(figsize=(13, 5), layout='constrained')
for f, c in zip(FINGERS, COLORS):
    y = np.array([float(r[f + '_pf']) for r in rows])
    a.plot(t, y - base[f], label=f.title(), color=c, lw=.85)
a.axhline(0, color='gray', lw=.6)
a.set(xlabel='Time from first scan (s)', ylabel='Change from reference (pF)',
      title='Each channel minus its median from 1-5 s')
a.legend(ncol=4)
a.grid(alpha=.2)
fig.savefig(out / 'relative_fingers.png', dpi=160)
plt.close(fig)

print('rows', len(rows), 'duration', t[-1], 'median interval ms', np.median(np.diff(t)) * 1000,
      'missing sequence', sum(np.diff(seq) != 1), 'max gap', max(np.diff(t)))
