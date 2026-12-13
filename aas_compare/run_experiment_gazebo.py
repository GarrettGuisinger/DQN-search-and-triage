"""DQN vs BA*(tile=6) across city size x style x seed, on the REAL Gazebo simulation (aas_env.AASEnv), headless.

Unlike run_experiment.py (the --fake kinematic stand-in), each distinct layout needs its own Gazebo world baked
into simulation-image (city_arena.sdf is COPYed into the image, not read at runtime), so this script, per layout:
  1. generates city_arena.sdf + city_arena_layout.json (aas_gym.city_layout) at the fixed repo path
  2. rebuilds simulation-image (only the last few Dockerfile layers actually re-run -- the heavy PX4/ArduPilot/ROS
     build stages hit Docker's layer cache untouched, so this is ~30-40s, not a full rebuild)
  3. runs BA* tile=6 then the DQN, each in the real Gazebo/PX4/ROS2 stack, each wrapped in `timeout` and followed by
     a forced container/network cleanup (so a hung run can never block the next one)

This is MUCH slower than --fake (measured ~5.7 wall-seconds per simulated second on this machine, i.e. a single
500-simulated-second run takes ~45-50 real minutes), so the whole requested grid (3 sizes x 2 styles x 5 seeds x
2 controllers = 60 runs) would take on the order of two days, not one night. Given an overnight window, this script
instead:
  * runs ONE replicate (seed 0) of every (size, style, controller) combo = 12 runs, ordered so that completed WORK
    is always a full size group (all of 40 m done before starting 60 m, etc.) -- if it has to stop early, whatever
    finished is still a clean, complete comparison for the sizes it reached.
  * enforces a wall-clock DEADLINE (default 9 h from start): it will not START a new run past the deadline, lets
    whatever is in flight finish (or be killed by its own per-run cap), then builds the figure/summary from
    whatever completed and exits. Results are also flushed to disk after EVERY single run, so even a hard kill of
    this script (or the host) never loses more than the one run in flight.
  * if time is left after a full seed-0 pass, it starts seed 1, seed 2, ... for extra replicates (tighter CIs),
    same ordering logic, same deadline.
"""
import argparse
import json
import math
import os
import subprocess
import sys
import time

import numpy as np

REPO = os.path.expanduser(os.environ.get("AAS_REPO", "~/aerial-autonomy-stack"))   # AAS fork clone; override with AAS_REPO
START_HERE = os.path.join(REPO, "start_here")
MODEL = os.path.expanduser("~/models/h256_triage_action_stage3.pth")   # default; override with --model
CONTAINER_NAMES = ["simulation-container-inst0", "aircraft-container-inst0_1"]
NETWORK_NAME = "aas-sim-network-inst0"

LINE_RE = __import__("re").compile(r"id=(\d+) triaged=(\d+) cov=([\d.]+).*?left=(-?[\d.]+)s")
DONE_RE = __import__("re").compile(r"identified (\d+)/(\d+) triaged (\d+) coverage ([\d.]+)")


def log(msg, logpath):
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    with open(logpath, "a") as f:
        f.write(line + "\n")


def cleanup_containers():
    for name in CONTAINER_NAMES:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)
    subprocess.run(["docker", "network", "rm", NETWORK_NAME], capture_output=True)


def gen_and_build_layout(seed, style, size, people, progress_log):
    t0 = time.time()
    r = subprocess.run([sys.executable, "make_city_world.py", "--seed", str(seed), "--style", style,
                        "--size", str(size), "--people", str(people)],
                       cwd=START_HERE, capture_output=True, text=True, timeout=120)
    gen_out = (r.stdout + r.stderr).strip()
    r2 = subprocess.run(["docker", "build", "--provenance=false", "-t", "simulation-image",
                         "-f", os.path.join(START_HERE, "docker", "simulation.dockerfile"), REPO],
                        capture_output=True, text=True, timeout=1800)
    dt = time.time() - t0
    ok = r2.returncode == 0
    log(f"  layout {style}_{size}_{seed}: {gen_out}  | image rebuild {'OK' if ok else 'FAILED'} in {dt:.0f}s",
        progress_log)
    if not ok:
        log(f"  docker build stderr tail: {r2.stderr[-2000:]}", progress_log)
    return ok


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


def run_one_gazebo(cmd, logfile, cap_seconds, progress_log):
    t0 = time.time()
    full_cmd = ["timeout", str(cap_seconds)] + cmd
    r = subprocess.run(full_cmd, cwd=START_HERE, capture_output=True, text=True, timeout=cap_seconds + 60)
    out = r.stdout + "\n" + r.stderr
    with open(logfile, "w") as f:
        f.write(out)
    dt = time.time() - t0
    timed_out = r.returncode in (124, 137)
    cleanup_containers()
    if timed_out:
        log(f"  ! run hit the {cap_seconds}s cap and was killed (kept whatever it printed up to then)",
            progress_log)
    return out, dt, timed_out


def save_results(outdir, results, meta):
    np.savez_compressed(
        os.path.join(outdir, "results.npz"),
        meta=json.dumps(meta),
        **{f"{size}|{alg}|{i}|{k}": v
           for (size, alg), rows in results.items()
           for i, row in enumerate(rows) for k, v in row.items() if k in ("cov", "ident", "triaged")},
        **{f"{size}|{alg}|{i}|n_people": np.array([row["n_people"]])
           for (size, alg), rows in results.items() for i, row in enumerate(rows)},
    )
    with open(os.path.join(outdir, "summary.txt"), "w") as f:
        f.write(f"DQN ({meta.get('label', 'h256_triage_action_stage3')}) vs BA* tile={meta['tile']}, REAL Gazebo, headless, "
                f"{meta['time']:.0f} s/run -- PARTIAL/incremental, updated after every run\n\n")
        for size in meta["sizes"]:
            f.write(f"-- {size} m x {size} m --\n")
            for alg in ("dqn", "bastar"):
                rows = results.get((size, alg), [])
                if not rows:
                    f.write(f"  {alg:7s}: (no completed runs yet)\n")
                    continue
                mean_people = np.mean([r["n_people"] for r in rows])
                final_cov = np.mean([r["cov"][-1] for r in rows])
                final_id = np.mean([r["ident"][-1] for r in rows])
                final_tr = np.mean([r["triaged"][-1] for r in rows])
                f.write(f"  {alg:7s}: n={len(rows)}, mean people {mean_people:5.2f}, final coverage {final_cov:.3f}, "
                        f"final identified {final_id:5.2f}, final triaged {final_tr:5.2f}\n")
            f.write("\n")


def make_plot(outdir, out_png, results, meta):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    sizes, T, tile = meta["sizes"], int(meta["time"]), meta["tile"]
    t = np.arange(T + 1)
    colors = {"dqn": "red", "bastar": "tab:blue"}
    labels = {"dqn": "DQN", "bastar": f"BA* tile {tile}"}
    usable_sizes = [s for s in sizes if results.get((s, "dqn")) and results.get((s, "bastar"))]
    if not usable_sizes:
        print("no size has data for both controllers yet -- skipping plot")
        return
    fig, axs = plt.subplots(len(usable_sizes), 3, figsize=(20, 5.5 * len(usable_sizes)), squeeze=False)
    for r, size in enumerate(usable_sizes):
        mean_people = np.mean([row["n_people"] for row in results[(size, "dqn")]])
        for c, (key, ylab, ttl) in enumerate((
                ("cov", "fraction of free area explored", "Mean coverage"),
                ("ident", "people", "Mean people identified"),
                ("triaged", "people", "Mean people triaged"))):
            ax = axs[r][c]
            for alg in ("bastar", "dqn"):
                arr = np.stack([row[key] for row in results[(size, alg)]])
                m = arr.mean(0)
                ax.plot(t, m, color=colors[alg], lw=2.5 if alg == "dqn" else 1.5,
                        label=f"{labels[alg]} (n={arr.shape[0]})")
                if arr.shape[0] > 1:
                    h = 1.96 * arr.std(0, ddof=1) / math.sqrt(arr.shape[0])
                    ax.fill_between(t, m - h, m + h, color=colors[alg], alpha=0.2)
            if c > 0:
                ax.axhline(mean_people, color="k", ls=":", lw=1)
            ax.set_xlabel("time (s)"); ax.set_ylabel(ylab)
            ax.set_title(ttl)
            ax.set_xlim(0, T); ax.grid(alpha=0.3)
            if r == 0 and c == 2:
                ax.legend(loc="center left", bbox_to_anchor=(1.01, 0.5), fontsize=9)
        axs[r][0].annotate(f"{size} m x {size} m\n({mean_people:.1f} people avg)", xy=(-0.22, 0.5),
                            xycoords="axes fraction", fontsize=12, fontweight="bold", ha="center", va="center",
                            rotation=90)
    fig.suptitle(f"DQN (triage action, masked) vs BA* tile {tile}; REAL Gazebo, headless; shaded = 95% CI "
                 f"(n=1 runs show no band); dotted = mean people/size", fontsize=11)
    fig.subplots_adjust(wspace=0.28, left=0.09, right=0.92, top=0.93, bottom=0.05, hspace=0.3)
    fig.savefig(out_png, dpi=100)
    print(f"wrote {out_png}")


TAG_RE = __import__("re").compile(r"\[\s*\d+\]\s+(\d+)_([a-z]+)_(\d+)_(bastar|dqn)")


def load_existing(outdir, sizes):
    """Resume support: reload already-completed runs from a prior (interrupted) invocation's results.npz, and the
    exact set of (size, style, seed, alg) tags already done from progress.log, so main() can skip redoing them."""
    results = {}
    for size in sizes:
        for alg in ("dqn", "bastar"):
            results[(size, alg)] = []
    npz_path = os.path.join(outdir, "results.npz")
    if os.path.exists(npz_path):
        z = np.load(npz_path, allow_pickle=True)
        for size in sizes:
            for alg in ("dqn", "bastar"):
                i = 0
                while f"{size}|{alg}|{i}|cov" in z:
                    results[(size, alg)].append(dict(
                        cov=z[f"{size}|{alg}|{i}|cov"], ident=z[f"{size}|{alg}|{i}|ident"],
                        triaged=z[f"{size}|{alg}|{i}|triaged"], n_people=int(z[f"{size}|{alg}|{i}|n_people"][0])))
                    i += 1
    done = set()
    progress_log = os.path.join(outdir, "progress.log")
    if os.path.exists(progress_log):
        for line in open(progress_log):
            m = TAG_RE.search(line)
            if m:
                done.add((int(m.group(1)), m.group(2), int(m.group(3)), m.group(4)))
    return results, done


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--out-png", required=True)
    ap.add_argument("--sizes", type=int, nargs="+", default=[40, 60, 80])
    ap.add_argument("--styles", nargs="+", default=["hood", "downtown"])
    ap.add_argument("--max-seeds", type=int, default=5, help="keep adding replicate seeds (0,1,2,...) until out of time")
    ap.add_argument("--people", type=int, default=9)
    ap.add_argument("--tile", type=int, default=6)
    ap.add_argument("--time", type=float, default=500.0)
    ap.add_argument("--deadline-hours", type=float, default=9.0)
    ap.add_argument("--per-run-cap-s", type=int, default=None,
                    help="hard kill a single run after this many seconds (default 4200, or 12600 with --gui)")
    ap.add_argument("--gui", action="store_true",
                    help="open the Gazebo / QGC / rviz windows for every run (much slower on WSL2; for watching, not for the full grid)")
    ap.add_argument("--model", default=MODEL, help="DQN checkpoint (.pth) to fly")
    ap.add_argument("--algs", nargs="+", default=["bastar", "dqn"], choices=["bastar", "dqn"],
                    help="controllers to run on every layout (e.g. just `dqn` to reuse an earlier BA* grid)")
    ap.add_argument("--label", default=None, help="name of the DQN model in the summary (default: the model file name)")
    a = ap.parse_args()
    a.model = os.path.expanduser(a.model)
    if a.per_run_cap_s is None:
        a.per_run_cap_s = 12600 if a.gui else 4200
    if not os.path.exists(a.model):
        sys.exit(f"model not found: {a.model}")
    label = a.label or os.path.splitext(os.path.basename(a.model))[0]

    os.makedirs(a.outdir, exist_ok=True)
    raw_dir = os.path.join(a.outdir, "raw")
    os.makedirs(raw_dir, exist_ok=True)
    progress_log = os.path.join(a.outdir, "progress.log")

    meta = dict(sizes=a.sizes, styles=a.styles, tile=a.tile, time=a.time, people=a.people,
                model=a.model, label=label, algs=a.algs)
    results, done = load_existing(a.outdir, a.sizes)
    n_done = sum(len(v) for v in results.values())

    deadline = time.time() + a.deadline_hours * 3600
    log(f"=== {'resuming' if done else 'overnight'} Gazebo run ({n_done} runs already done, now with --no-lidar)"
        f" -- controllers {a.algs}, model {a.model}"
        f" -- deadline in {a.deadline_hours:.1f} h ({time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(deadline))}) ===",
        progress_log)

    cleanup_containers()
    stopped_early = False
    for seed in range(a.max_seeds):
        for size in a.sizes:
            for style in a.styles:
                if time.time() > deadline:
                    stopped_early = True; break
                if all((size, style, seed, alg) in done for alg in a.algs):
                    continue  # resumed: this whole layout was already finished before restart
                if not gen_and_build_layout(seed, style, size, a.people, progress_log):
                    continue  # skip this layout on build failure, keep going
                for alg in a.algs:
                    if time.time() > deadline:
                        stopped_early = True; break
                    tag = f"{size}_{style}_{seed}_{alg}"
                    if (size, style, seed, alg) in done:
                        continue  # resumed: this run was already completed before restart
                    if alg == "dqn":
                        cmd = [sys.executable, "dqn_run.py", "--model", a.model, "--time", str(a.time),
                               "--seed", str(seed), "--takeoff-wait", "150", "--no-lidar"]
                    else:
                        cmd = [sys.executable, "bastar_run.py", "--tile", str(a.tile), "--time", str(a.time),
                               "--seed", str(seed), "--takeoff-wait", "150", "--no-lidar"]
                    if a.gui:
                        cmd.append("--gui")
                    logfile = os.path.join(raw_dir, f"{tag}.log")
                    out, dt, timed_out = run_one_gazebo(cmd, logfile, a.per_run_cap_s, progress_log)
                    times, cov, ident, triaged, n_people = parse_run(out, a.time)
                    if n_people is None:
                        n_people = a.people
                    rcov = resample(times, cov, int(a.time))
                    rid = resample(times, ident, int(a.time))
                    rtr = resample(times, triaged, int(a.time))
                    results[(size, alg)].append(dict(cov=rcov, ident=rid, triaged=rtr, n_people=n_people))
                    n_done += 1
                    save_results(a.outdir, results, meta)
                    log(f"[{n_done:3d}] {tag:28s} {dt:6.0f}s wall{' (TIMED OUT)' if timed_out else ''} | "
                        f"final cov={rcov[-1]:.2f} id={rid[-1]:.0f}/{n_people} triaged={rtr[-1]:.0f}", progress_log)
                if stopped_early:
                    break
            if stopped_early:
                break
        if stopped_early:
            break
        log(f"=== seed {seed} pass complete ===", progress_log)

    try:
        make_plot(a.outdir, a.out_png, results, meta)
    except Exception as e:
        log(f"plotting failed: {e}", progress_log)

    log(f"=== done. {n_done} runs completed{' (stopped at deadline)' if stopped_early else ' (full requested grid)'} "
        f"-> {a.outdir} ===", progress_log)


if __name__ == "__main__":
    main()
