# Quick look at every recording: per-file stats printed, all traces plotted on a symlog scale
from pathlib import Path
import csv

import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]
FINGERS = ['thumb', 'index', 'middle', 'ring']
rec_dir = ROOT / 'recordings'
out = ROOT / 'analysis' / 'output' / 'recording_review'
out.mkdir(parents=True, exist_ok=True)


def read(path):
    rows = list(csv.DictReader(path.open()))
    t = np.array([float(r['device_elapsed_ms']) / 1000 for r in rows])
    seq = np.array([int(r['sequence']) for r in rows])
    y = np.array([[float(r[f + '_pf']) for f in FINGERS] for r in rows])
    return t, seq, y


files = [p for p in sorted(rec_dir.glob('*/capacitive.csv'))
         if p.parent.name != 'first_test' and sum(1 for _ in p.open()) > 2]

fig, axs = plt.subplots(len(files), 1, figsize=(16, len(files) * 2.5), layout='constrained')
for path, ax in zip(files, axs):
    t, seq, y = read(path)
    dt = np.diff(t)
    print(path.parent.name, 'N', len(t), 'seconds', round(t[-1], 2),
          'dt_ms', np.round(np.percentile(dt * 1000, [0, 50, 100]), 1), 'seqgaps', sum(np.diff(seq) != 1))
    for j, f in enumerate(FINGERS):
        z = y[:, j]
        print(' ', f, 'p5/median/p95/max', np.round(np.percentile(z, [5, 50, 95, 100]), 2), 'zeros', sum(z == 0),
              'first5median', round(np.median(z[t < 5]), 2), 'last5median', round(np.median(z[t > t[-1] - 5]), 2))
        ax.plot(t, z, label=f, lw=.6)
    ax.set_title(path.parent.name, fontsize=9)
    ax.set_ylabel('pF')
    ax.set_yscale('symlog', linthresh=5)  # keeps both small idle values and big peaks visible
    ax.grid(alpha=.2)
axs[0].legend(ncol=4)
axs[-1].set_xlabel('Elapsed seconds (device clock)')
fig.savefig(out / 'all_recordings.png', dpi=100)
plt.close(fig)

# same plots in groups of four, easier to read
for start in range(0, len(files), 4):
    group = files[start:start + 4]
    fig, axs = plt.subplots(len(group), 1, figsize=(14, 10), layout='constrained')
    for path, ax in zip(group, np.atleast_1d(axs)):
        t, _, y = read(path)
        for j, f in enumerate(FINGERS):
            ax.plot(t, y[:, j], label=f, lw=.7)
        ax.set_title(path.parent.name, fontsize=10)
        ax.set_yscale('symlog', linthresh=5)
        ax.set_ylabel('pF (symlog)')
        ax.grid(alpha=.2)
        ax.legend(ncol=4, fontsize=8)
    fig.savefig(out / f'group{start}.png', dpi=100)
    plt.close(fig)
