# Histogram of cloud write and delivery times from the real-time stream log
from pathlib import Path
import csv, statistics as st

import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]
LOG = ROOT / 'analysis' / 'output' / 'cloud' / 'wireless_5min_retry_2026-11-26_17-02-29_955760_stream_log.csv'
FIG = ROOT / 'analysis' / 'figures'

plt.rcParams.update({'font.family': 'serif', 'font.serif': ['Times New Roman', 'DejaVu Serif'],
                     'font.size': 10, 'axes.spines.top': False, 'axes.spines.right': False})

rows = list(csv.DictReader(LOG.open()))
write = np.array([float(r['write_rtt_ms']) for r in rows if r['write_rtt_ms']])
deliver = np.array([float(r['delivery_ms']) for r in rows if r['delivery_ms']])
print('batches', len(rows), 'writes', len(write), 'deliveries', len(deliver),
      'median write/delivery %.0f/%.0f ms' % (st.median(write), st.median(deliver)))

fig, ax = plt.subplots(figsize=(6.3, 2.5))
bins = np.arange(100, 1010, 10)
ax.hist(write, bins=bins, color='#1f77b4', alpha=.65, label='Write to Firebase')
ax.hist(deliver, bins=bins, color='#ff7f0e', alpha=.55, label='Delivery to subscriber')
for x, c in [(np.median(write), '#1f77b4'), (np.median(deliver), '#ff7f0e')]:
    ax.axvline(x, color=c, ls='--', lw=1)
ax.set(xlabel='Time per batch (ms)', ylabel='Batches', xlim=(100, 1000))
ax.legend(frameon=False, fontsize=8)
fig.tight_layout()
FIG.mkdir(parents=True, exist_ok=True)
fig.savefig(FIG / 'cloud_delivery.pdf')
