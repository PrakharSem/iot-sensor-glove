# Exploratory processing of the lab's four-channel resistive mudra recordings (standard library only)
import argparse
import csv
import hashlib
import html
import json
import math
from pathlib import Path
import statistics as st

CHANNELS = [f"S{i}_Raw" for i in range(1, 5)]
EXPECTED = ["Time_ms"] + [f"S{i}_{kind}" for i in range(1, 5) for kind in ("Raw", "Volts")]


def phase_at(elapsed_ms, rest_ms, hold_ms):
    if elapsed_ms < rest_ms:
        return "rest"
    return "mudra" if elapsed_ms < rest_ms + hold_ms else "unannotated"


def label_windows(windows, label, baseline, rest_ms, hold_ms):
    kept, excluded = [], 0
    for window in windows:
        start, end = window["window_start_ms"], window["window_end_ms"]
        phase = phase_at(start, rest_ms, hold_ms)
        if phase == "unannotated" or any(start < b < end for b in (rest_ms, rest_ms + hold_ms)):
            excluded += 1
            continue
        kept.append({**window, "phase": phase, "label": "rest" if phase == "rest" else label,
                     **{f"{k}_mean_delta": window[f"{k}_mean"]-baseline[k] for k in CHANNELS}})
    return kept, excluded


def write_csv(path, rows):
    if not rows:
        raise ValueError(f"No rows generated for {path}")
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def read_recording(path):
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != EXPECTED:
            raise ValueError(f"{path}: unexpected columns: {reader.fieldnames}")
        rows = []
        for line, row in enumerate(reader, 2):
            try:
                if None in row or any(v is None for v in row.values()):
                    raise ValueError("incorrect field count")
                values = {k: float(v) for k, v in row.items()}
                if not all(math.isfinite(v) for v in values.values()):
                    raise ValueError("non-finite value")
                if any(values[k] != int(values[k]) for k in ["Time_ms"] + CHANNELS):
                    raise ValueError("timestamps and raw counts must be integers")
                if values["Time_ms"] < 0 or any(values[k] < 0 for k in CHANNELS):
                    raise ValueError("negative timestamp or ADC count")
                if rows and values["Time_ms"] <= rows[-1]["Time_ms"]:
                    raise ValueError("timestamp is not strictly increasing")
            except (ValueError, TypeError) as e:
                raise ValueError(f"{path}:{line}: {e}") from e
            rows.append(values)
    if len(rows) < 2:
        raise ValueError(f"{path}: need at least two samples")
    return rows


def event_simulation(rows, threshold, heartbeat_ms):
    # one packet carries all four channels; the receiver holds the last values it got
    last = [rows[0][k] for k in CHANNELS]
    last_time = rows[0]["Time_ms"]
    packets, squared, worst = 1, 0.0, 0.0
    for row in rows[1:]:
        current = [row[k] for k in CHANNELS]
        if (max(abs(a-b) for a, b in zip(current, last)) > threshold
                or row["Time_ms"] - last_time >= heartbeat_ms):
            last, last_time = current, row["Time_ms"]
            packets += 1
        errors = [abs(a-b) for a, b in zip(current, last)]
        squared += sum(e*e for e in errors)
        worst = max(worst, *errors)
    return {"threshold_counts": threshold, "heartbeat_ms": heartbeat_ms,
            "samples": len(rows), "packets": packets,
            "packet_reduction_percent": 100*(1-packets/len(rows)),
            "compression_ratio": len(rows)/packets,
            "rmse_counts": math.sqrt(squared/(len(rows)*len(CHANNELS))),
            "max_error_counts": worst}


def window_features(rows, window_ms, stride_ms, gap_factor):
    times = [r["Time_ms"] for r in rows]
    interval = st.median(b-a for a, b in zip(times, times[1:]))
    result, skipped = [], 0
    start, left, right = times[0], 0, 0
    # half-open windows, with one sample interval of slack for the last sample
    while start + window_ms <= times[-1] + interval:
        end = start + window_ms
        while left < len(rows) and times[left] < start:
            left += 1
        right = max(right, left)
        while right < len(rows) and times[right] < end:
            right += 1
        block = rows[left:right]
        if (len(block) < 2 or times[left] - start > gap_factor*interval
                or end - times[right-1] > gap_factor*interval
                or any(b["Time_ms"]-a["Time_ms"] > gap_factor*interval
                       for a, b in zip(block, block[1:]))):
            skipped += 1
        else:
            item = {"window_start_ms": start-times[0], "window_end_ms": end-times[0],
                    "first_sample_index": left, "last_sample_index": right-1,
                    "sample_count": len(block)}
            for k in CHANNELS:
                x = [r[k] for r in block]
                for name, value in {"mean": st.mean(x), "std": st.pstdev(x),
                                    "min": min(x), "max": max(x),
                                    "range": max(x)-min(x),
                                    "rms": math.sqrt(st.mean(v*v for v in x))}.items():
                    item[f"{k}_{name}"] = value
            result.append(item)
        start += stride_ms
    return result, skipped


def trace_svg(rows, rest_ms, hold_ms):
    colors = ["#2563eb", "#dc2626", "#059669", "#9333ea"]
    # every point is drawn, all channels share one ADC scale
    lo = min(r[k] for r in rows for k in CHANNELS)
    hi = max(r[k] for r in rows for k in CHANNELS)
    duration = rows[-1]["Time_ms"]-rows[0]["Time_ms"]
    parts = ['<svg viewBox="0 0 1000 260" role="img" aria-label="Raw sensor traces">']
    for value in [lo, (lo+hi)/2, hi]:
        y = 215-(value-lo)/max(hi-lo, 1)*190
        parts.append(f'<path d="M55 {y}H980" stroke="#ddd"/><text x="4" y="{y+4}">{value:g}</text>')
    for k, color in zip(CHANNELS, colors):
        points = " ".join(f'{55+(r["Time_ms"]-rows[0]["Time_ms"])/duration*925:.2f},{215-(r[k]-lo)/max(hi-lo,1)*190:.2f}' for r in rows)
        parts.append(f'<polyline fill="none" stroke="{color}" stroke-width="1" points="{points}"/>')
    for boundary, name in [(rest_ms, "Mudra begins"), (rest_ms+hold_ms, "Protocol ends")]:
        if boundary <= duration:
            x = 55+boundary/duration*925
            parts.append(f'<path d="M{x} 25V215" stroke="#111" stroke-dasharray="5 4"/><text x="{x-5}" y="16" text-anchor="end">{name}</text>')
    parts.append(f'<text x="55" y="245">0 s</text><text x="890" y="245">{duration/1000:.2f} s</text></svg>')
    return "".join(parts)


def main():
    parser = argparse.ArgumentParser(description="Audit and window the lab mudra recordings.")
    parser.add_argument("--input", type=Path, default=Path("data"))
    parser.add_argument("--output", type=Path, default=Path("output/processing"))
    parser.add_argument("--window-ms", type=int, default=1000)
    parser.add_argument("--stride-ms", type=int, default=500)
    parser.add_argument("--heartbeat-ms", type=int, default=1000)
    parser.add_argument("--rest-ms", type=int, default=30000)
    parser.add_argument("--hold-ms", type=int, default=30000)
    args = parser.parse_args()
    if min(args.window_ms, args.stride_ms, args.heartbeat_ms, args.rest_ms, args.hold_ms) <= 0:
        parser.error("window, stride, heartbeat, rest and hold must be positive")
    if args.input.resolve() == args.output.resolve():
        parser.error("output must differ from raw input directory")
    paths = sorted(args.input.glob("*.csv"))
    if not paths:
        parser.error("no input CSV files found")
    labels = {"aadi2": "aadi", "chin3": "chin", "chinnmay2": "chinnmay", "merudand2": "merudand"}
    samples, features, events, audit, sections, comparisons = [], [], [], [], [], []
    for path in paths:
        rows = read_recording(path)
        label = labels.get(path.stem, path.stem)
        meta = {"recording_id": path.stem, "recording_label": label, "source_file": path.name}
        times = [r["Time_ms"] for r in rows]
        phases = {p: [r for r in rows if phase_at(r["Time_ms"]-times[0], args.rest_ms, args.hold_ms) == p]
                  for p in ("rest", "mudra", "unannotated")}
        if not phases["rest"] or not phases["mudra"]:
            raise ValueError(f"{path}: protocol must include both rest and mudra samples")
        baseline = {k: st.mean(r[k] for r in phases["rest"]) for k in CHANNELS}
        comparison = []
        for k in CHANNELS:
            rest_values = [r[k] for r in phases["rest"]]
            hold_values = [r[k] for r in phases["mudra"]]
            comparison.append({**meta, "channel": k, "rest_samples": len(rest_values),
                "mudra_samples": len(hold_values), "rest_mean": baseline[k],
                "rest_std": st.pstdev(rest_values), "mudra_mean": st.mean(hold_values),
                "mudra_std": st.pstdev(hold_values), "mean_delta_counts": st.mean(hold_values)-baseline[k]})
        comparisons.extend(comparison)
        dt = [b-a for a, b in zip(times, times[1:])]
        info = {**meta, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "sample_count": len(rows), "duration_s": (times[-1]-times[0])/1000,
                "effective_hz": (len(rows)-1)*1000/(times[-1]-times[0]),
                "interval_ms_min": min(dt), "interval_ms_median": st.median(dt),
                "interval_ms_max": max(dt), "gaps_over_3x_median": sum(d>3*st.median(dt) for d in dt),
                "channels": {}}
        for i, k in enumerate(CHANNELS, 1):
            x = [r[k] for r in rows]
            info["channels"][k] = {"min": min(x), "max": max(x), "mean": st.mean(x),
                "std": st.pstdev(x), "constant": len(set(x)) == 1,
                "max_volts_residual_for_5_over_1023": max(abs(r[f"S{i}_Volts"]-r[k]*5/1023) for r in rows)}
        for index, row in enumerate(rows):
            elapsed = row["Time_ms"]-times[0]
            phase = phase_at(elapsed, args.rest_ms, args.hold_ms)
            samples.append({**meta, "phase": phase, "label": label if phase == "mudra" else phase,
                            "sample_index": index, "elapsed_ms": elapsed, **row,
                            **{f"{k}_delta": row[k]-baseline[k] for k in CHANNELS}})
        windows, skipped = window_features(rows, args.window_ms, args.stride_ms, 3)
        windows, excluded = label_windows(windows, label, baseline, args.rest_ms, args.hold_ms)
        features.extend({**meta, **w} for w in windows)
        info.update(feature_windows=len(windows), skipped_gap_windows=skipped,
                    excluded_protocol_windows=excluded, phase_sample_counts={p: len(v) for p, v in phases.items()},
                    rest_baseline_counts=baseline)
        audit.append(info)
        trial = [{**meta, **event_simulation(rows, t, args.heartbeat_ms)} for t in [0, 1, 2, 5, 10, 20, 50]]
        events.extend(trial)
        table = "".join(f'<tr><td>{e["threshold_counts"]}</td><td>{e["packets"]}</td><td>{e["packet_reduction_percent"]:.1f}%</td><td>{e["rmse_counts"]:.3f}</td><td>{e["max_error_counts"]:g}</td></tr>' for e in trial)
        phase_table = "".join(f'<tr><td>{c["channel"]}</td><td>{c["rest_mean"]:.2f}</td><td>{c["mudra_mean"]:.2f}</td><td>{c["mean_delta_counts"]:+.2f}</td><td>{c["rest_std"]:.2f}</td><td>{c["mudra_std"]:.2f}</td></tr>' for c in comparison)
        sections.append(f'<section><h2>{html.escape(label)} <small>({html.escape(path.name)})</small></h2><p>{len(rows):,} samples · {info["duration_s"]:.3f} s · {info["effective_hz"]:.2f} Hz · intervals {min(dt):g}–{max(dt):g} ms · {len(windows)} windows</p>{trace_svg(rows, args.rest_ms, args.hold_ms)}<p class="legend">S1: blue · S2: red · S3: green · S4: purple. Vertical axis: raw ADC counts.</p><h3>Rest versus mudra (raw counts)</h3><table><tr><th>Channel</th><th>Rest mean</th><th>Mudra mean</th><th>Change</th><th>Rest SD</th><th>Mudra SD</th></tr>{phase_table}</table><h3>Whole-recording event simulation</h3><table><tr><th>Threshold (counts)</th><th>Packets</th><th>Packet reduction</th><th>RMSE (counts)</th><th>Max error (counts)</th></tr>{table}</table></section>')
    args.output.mkdir(parents=True, exist_ok=True)
    write_csv(args.output/"samples.csv", samples)
    write_csv(args.output/"window_features.csv", features)
    write_csv(args.output/"event_tradeoff.csv", events)
    write_csv(args.output/"phase_comparison.csv", comparisons)
    report = {"config": {"window_ms": args.window_ms, "stride_ms": args.stride_ms,
                        "heartbeat_ms": args.heartbeat_ms, "gap_factor": 3,
                        "rest_ms": args.rest_ms, "hold_ms": args.hold_ms,
                        "time_origin": "first recorded sample"}, "recordings": audit}
    (args.output/"quality_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    document = '''<!doctype html><html lang="en"><meta charset="utf-8"><title>Glove signal audit</title>
<style>body{font:16px system-ui;margin:40px auto;max-width:1100px;padding:0 24px;color:#172033;background:#f5f7fa}section{background:white;padding:24px;margin:24px 0;border-radius:12px}svg{width:100%;font-size:14px}table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:9px;border-bottom:1px solid #ddd}small,.legend{color:#566070}h1{margin-bottom:8px}</style>
<h1>Glove signal audit</h1><p>Four-channel recordings: raw traces, timing and event-transmission simulation.</p>
<p>Each recording is 30 s of rest followed by 30 s holding the mudra. Timing is relative to the first recorded sample (not device boot). Samples beyond the configured rest + hold duration are unannotated and excluded from features. Windows crossing protocol boundaries are excluded; movement settling inside the hold interval has not been manually annotated. Raw readings are preserved, with additional deltas relative to each channel's mean over the rest interval. No force or capacitance conversion, reference subtraction, smoothing or normalization is applied. Voltage columns closely follow raw counts × 5/1023; this is a numerical check, not hardware calibration.</p>
<p>Features use half-open time windows with population standard deviation. Windows crossing gaps above three median intervals are skipped. A final incomplete window is excluded. Overlapping windows are exploratory and must not be randomly split for model evaluation.</p>
<p>Simulation sends all four channels when any differs from the last packet by more than the threshold, or a heartbeat is due. Receiver holds the last packet. Errors are sample-weighted over all four channels, assuming instantaneous lossless delivery; packet savings are not measured energy savings. No hysteresis is simulated.</p>'''
    timing = f'<p>Protocol: rest 0–{args.rest_ms/1000:g} s; mudra {args.rest_ms/1000:g}–{(args.rest_ms+args.hold_ms)/1000:g} s. Baseline uses rest samples only.</p>'
    (args.output/"report.html").write_text(document+timing+"".join(sections)+"</html>", encoding="utf-8")
    print(f"Processed {len(paths)} recordings, {len(samples)} samples, {len(features)} windows -> {args.output}")


if __name__ == "__main__":
    main()
