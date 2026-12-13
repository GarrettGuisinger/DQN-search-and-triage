"""DQN vs BA*(tile=6) across city size x style x seed, on the fake (headless, no-Gazebo) AAS stand-in.

Grid: size in {40, 60, 80} m x style in {hood, downtown} x seed in {0..4}  ->  30 layouts
Each layout is flown by both controllers (DQN, BA* tile=6)                 ->  60 runs, 500 sim-s each

Writes:
  <outdir>/layouts/*.json              generated city layouts (kept for reproducibility)
  <outdir>/raw/*.log                   full stdout of every run
  <outdir>/results.npz                 per-run resampled series (coverage/identified/triaged per second) + metadata
  <outdir>/summary.txt                 numeric summary table (style of BA_Star_Data/bastar_numerical_analysis.txt)
  <outdir>/compare_sizes_curves_fakeaas.png   3x3 curves plot, same layout as compare_sizes_curves.png
"""
import argparse
import json
import math
import os
import re
import subprocess
import sys
import time

import numpy as np

START_HERE = os.path.join(os.path.expanduser(os.environ.get("AAS_REPO", "~/aerial-autonomy-stack")), "start_here")
MODEL = os.path.expanduser("~/models/h256_triage_action_stage3.pth")

LINE_RE = re.compile(r"id=(\d+) triaged=(\d+) cov=([\d.]+).*?left=(-?[\d.]+)s")
DONE_RE = re.compile(r"identified (\d+)/(\d+) triaged (\d+) coverage ([\d.]+)")


def gen_layout(seed, style, size, people, out_path):
    from aas_gym import city_layout as cl
    L = cl.make_layout(seed, style, size, people)
    with open(out_path, "w", newline="") as f:
        f.write(cl.layout_json(L))
    return len(L["people"])


def parse_run(text, time_limit):
    times, cov, ident, triaged = [0.0], [0.0], [0.0], [0.0]
    n_people = None
    for line in text.splitlines():
        m = LINE_RE.search(line)
        if m:
            i, tr, c, left = int(m.group(1)), int(m.group(2)), float(m.group(3)), float(m.group(4))
            times.append(time_limit - left)
            cov.append(c); ident.append(float(i)); triaged.append(float(tr))
            continue
        d = DONE_RE.search(line)
        if d:
            n_people = int(d.group(2))
    return np.array(times), np.array(cov), np.array(ident), np.array(triaged), n_people


def resample(times, vals, T):
    grid = np.arange(T + 1, dtype=float)
    idx = np.clip(np.searchsorted(times, grid, side="right") - 1, 0, len(vals) - 1)
    return vals[idx]


def run_one(args_list, cwd, logfile):
    t0 = time.time()
    r = subprocess.run(args_list, cwd=cwd, capture_output=True, text=True, timeout=600)
    out = r.stdout + "\n" + r.stderr
    with open(logfile, "w") as f:
        f.write(out)
    return out, time.time() - t0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--sizes", type=int, nargs="+", default=[40, 60, 80])
    ap.add_argument("--styles", nargs="+", default=["hood", "downtown"])
    ap.add_argument("--seeds", type=int, nargs="+", default=[0, 1, 2, 3, 4])
    ap.add_argument("--people", type=int, default=9)
    ap.add_argument("--tile", type=int, default=6)
    ap.add_argument("--time", type=float, default=500.0)
    a = ap.parse_args()

    lay_dir = os.path.join(a.outdir, "layouts")
    raw_dir = os.path.join(a.outdir, "raw")
    os.makedirs(lay_dir, exist_ok=True)
    os.makedirs(raw_dir, exist_ok=True)

    T = int(a.time)
    results = {}   # (size, alg) -> list of dict(cov, ident, triaged: (T+1,) arrays; n_people)
    t_start = time.time()
    total = len(a.sizes) * len(a.styles) * len(a.seeds) * 2
    done = 0

    for size in a.sizes:
        for alg in ("dqn", "bastar"):
            results[(size, alg)] = []
        for style in a.styles:
            for seed in a.seeds:
                tag = f"{size}_{style}_{seed}"
                lay_path = os.path.join(lay_dir, f"{tag}.json")
                n_people_layout = gen_layout(seed, style, size, a.people, lay_path)

                for alg in ("dqn", "bastar"):
                    if alg == "dqn":
                        cmd = [sys.executable, "dqn_run.py", "--fake", "--model", MODEL,
                               "--time", str(a.time), "--seed", str(seed), "--layout", lay_path]
                    else:
                        cmd = [sys.executable, "bastar_run.py", "--fake", "--tile", str(a.tile),
                               "--time", str(a.time), "--seed", str(seed), "--layout", lay_path]
                    logfile = os.path.join(raw_dir, f"{alg}_{tag}.log")
                    out, dt = run_one(cmd, START_HERE, logfile)
                    times, cov, ident, triaged, n_people = parse_run(out, a.time)
                    if n_people is None:
                        n_people = n_people_layout
                    rcov = resample(times, cov, T)
                    rid = resample(times, ident, T)
                    rtr = resample(times, triaged, T)
                    results[(size, alg)].append(dict(cov=rcov, ident=rid, triaged=rtr, n_people=n_people,
                                                      style=style, seed=seed))
                    done += 1
                    print(f"[{done:2d}/{total}] {alg:7s} {tag:14s} {dt:5.1f}s wall | "
                          f"final cov={rcov[-1]:.2f} id={rid[-1]:.0f}/{n_people} triaged={rtr[-1]:.0f}", flush=True)

    np.savez_compressed(
        os.path.join(a.outdir, "results.npz"),
        meta=json.dumps(dict(sizes=a.sizes, styles=a.styles, seeds=a.seeds, tile=a.tile, time=a.time, people=a.people)),
        **{f"{size}|{alg}|{i}|{k}": v
           for size in a.sizes for alg in ("dqn", "bastar")
           for i, row in enumerate(results[(size, alg)])
           for k, v in row.items() if k in ("cov", "ident", "triaged")},
        **{f"{size}|{alg}|{i}|n_people": np.array([row["n_people"]])
           for size in a.sizes for alg in ("dqn", "bastar")
           for i, row in enumerate(results[(size, alg)])},
    )

    with open(os.path.join(a.outdir, "summary.txt"), "w") as f:
        f.write(f"DQN (h256_triage_action_stage3) vs BA* tile={a.tile}, fake/no-Gazebo stand-in, "
                f"{len(a.styles) * len(a.seeds)} layouts/size ({a.styles} x seeds {a.seeds}), {a.time:.0f} s/run\n\n")
        for size in a.sizes:
            f.write(f"-- {size} m x {size} m --\n")
            for alg in ("dqn", "bastar"):
                rows = results[(size, alg)]
                mean_people = np.mean([r["n_people"] for r in rows])
                final_cov = np.mean([r["cov"][-1] for r in rows])
                final_id = np.mean([r["ident"][-1] for r in rows])
                final_tr = np.mean([r["triaged"][-1] for r in rows])
                frac_id = np.mean([r["ident"][-1] / max(r["n_people"], 1) for r in rows])
                frac_tr = np.mean([r["triaged"][-1] / max(r["n_people"], 1) for r in rows])
                f.write(f"  {alg:7s}: mean people {mean_people:5.2f}, final coverage {final_cov:.3f}, "
                        f"final identified {final_id:5.2f} ({100*frac_id:5.1f}%), "
                        f"final triaged {final_tr:5.2f} ({100*frac_tr:5.1f}%)\n")
            f.write("\n")

    print(f"\nall {total} runs done in {time.time() - t_start:.0f}s wall. results -> {a.outdir}")


if __name__ == "__main__":
    main()
