import csv
from pathlib import Path
import tempfile
import unittest

from process_data import CHANNELS, EXPECTED, event_simulation, read_recording, window_features, phase_at, label_windows


def row(t, value):
    return {"Time_ms": t, **{k: value for k in CHANNELS}}


class ProcessingTests(unittest.TestCase):
    def test_protocol_boundaries_and_baseline(self):
        self.assertEqual([phase_at(t, 1000, 1000) for t in [999, 1000, 1999, 2000]],
                         ["rest", "mudra", "mudra", "unannotated"])
        rows = [row(1999+t, 10 if t < 1000 else 30) for t in range(0, 3000, 100)]
        windows, _ = window_features(rows, 1000, 500, 3)
        kept, excluded = label_windows(windows, "chin", {k: 10 for k in CHANNELS}, 1000, 1000)
        self.assertEqual([w["label"] for w in kept], ["rest", "chin"])
        self.assertEqual([w["S1_Raw_mean_delta"] for w in kept], [0, 20])
        self.assertEqual(excluded, 3)

    def test_event_reconstruction_and_heartbeat(self):
        result = event_simulation([row(0, 0), row(100, 2), row(200, 3), row(1200, 3)], 2, 1000)
        self.assertEqual(result["packets"], 3)
        self.assertEqual(result["rmse_counts"], 1)
        self.assertEqual(result["max_error_counts"], 2)

    def test_half_open_windows(self):
        windows, skipped = window_features([row(t, t) for t in range(0, 2000, 100)], 1000, 500, 3)
        self.assertEqual(len(windows), 3)
        self.assertEqual(windows[0]["last_sample_index"], 9)
        self.assertEqual(windows[0]["S1_Raw_mean"], 450)
        self.assertEqual(skipped, 0)

    def test_gap_is_not_bridged(self):
        windows, skipped = window_features([row(t, 1) for t in [0, 100, 200, 800, 900, 1000]], 1000, 500, 3)
        self.assertEqual(windows, [])
        self.assertEqual(skipped, 1)

    def test_bad_values_and_reversed_time_are_rejected(self):
        for bad in ("nan", "", "inf"):
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as d:
                p = Path(d)/"input.csv"
                with p.open("w", newline="") as f:
                    writer = csv.writer(f)
                    writer.writerow(EXPECTED)
                    writer.writerow([0, bad, 1, 1, 1, 1, 1, 1, 1])
                with self.assertRaises(ValueError):
                    read_recording(p)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/"input.csv"
            with p.open("w", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(EXPECTED)
                writer.writerows([[t] + [1]*8 for t in [100, 50]])
            with self.assertRaises(ValueError):
                read_recording(p)


if __name__ == "__main__":
    unittest.main()
