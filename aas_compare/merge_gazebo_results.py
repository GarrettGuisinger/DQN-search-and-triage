"""Merge Gazebo runs from separate grids into one comparison: BA* and the original DQN from the Dec 3 grid, plus a
new DQN flown later on the same layouts (run_experiment_gazebo.py --algs dqn).

Runs are matched by their raw log name, <size>_<style>_<seed>_<alg>.log, so the comparison is per layout and does
not depend on the order runs were saved in. Each log is parsed the same way run_experiment_gazebo.py parses it.

Usage (from Windows or WSL):
  python merge_gazebo_results.py \
      --old-raw aas_compare/gazebo_results/raw \
      --new-raw //wsl.localhost/Ubuntu-24.04/home/kylem/aas_experiments/size_tile6_gazebo_seed3/raw \
      --new-label "DQN seed 3" --outdir aas_compare/gazebo_results_seed3
"""
import argparse
import math
import os
import re
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from run_experiment_gazebo import parse_run, resample  # noqa: E402

NAME_RE = re.compile(r"^(\d+)_([a-z]+)_(\d+)_(bastar|dqn)\.log$")
KEYS = (("cov", "Coverage", "fraction of free area explored"),
        ("ident", "People identified", "people"),
        ("triaged", "People triaged", "people"))


def load_raw(raw_dir, alg, T):
    """{(size, style, seed): dict(cov, ident, triaged, n_people, finished)} for one controller in one raw folder."""
    runs = {}
    for name in sorted(os.listdir(raw_dir)):
        m = NAME_RE.match(name)
        if not m or m.group(4) != alg:
            continue
        text = open(os.path.join(raw_dir, name), encoding="utf-8", errors="replace").read()
        times, cov, ident, triaged, n_people = parse_run(text, T)
        runs[(int(m.group(1)), m.group(2), int(m.group(3)))] = dict(
            cov=resample(times, cov, T), ident=resample(times, ident, T), triaged=resample(times, triaged, T),
            n_people=n_people, finished=n_people is not None)
    return runs


def ci(x):
    return 1.96 * np.std(x, ddof=1) / math.sqrt(len(x)) if len(x) > 1 else float("nan")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--old-raw", required=True, help="raw/ folder of the original grid (BA* + original DQN)")
    ap.add_argument("--new-raw", required=True, help="raw/ folder of the new DQN-only grid")
    ap.add_argument("--old-label", default="DQN original")
    ap.add_argument("--new-label", default="DQN new")
    ap.add_argument("--tile", type=int, default=6)
    ap.add_argument("--time", type=int, default=500)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--no-old-dqn", action="store_true",
                    help="leave the original DQN out (new DQN vs BA* only)")
    ap.add_argument("--png-name", default="compare_curves.png")
    ap.add_argument("--only-complete", action="store_true",
                    help="drop new runs that have no DONE line (still running, or killed by the cap)")
    a = ap.parse_args()
    T = a.time
    os.makedirs(a.outdir, exist_ok=True)

    groups = {f"BA* tile {a.tile}": load_raw(a.old_raw, "bastar", T),
              a.old_label: load_raw(a.old_raw, "dqn", T),
              a.new_label: load_raw(a.new_raw, "dqn", T)}
    if a.no_old_dqn:
        del groups[a.old_label]
    new = groups[a.new_label]
    if a.only_complete:
        new = {k: v for k, v in new.items() if v["finished"]}
        groups[a.new_label] = new
    unfinished = sorted(k for k, v in new.items() if not v["finished"])
    if not new:
        sys.exit(f"no new DQN logs in {a.new_raw}")
    # compare only on layouts every controller has flown
    layouts = sorted(set.intersection(*(set(g) for g in groups.values())))
    sizes = sorted({k[0] for k in layouts})

    lines = [f"Gazebo, headless, {T} s per run, {len(layouts)} layouts flown by all {len(groups)} controllers "
             f"(matched by size/style/seed)."]
    if unfinished:
        lines.append(f"Note: {len(unfinished)} new run(s) have no DONE line (in progress or capped): "
                     + ", ".join(f"{s}_{st}_{sd}" for s, st, sd in unfinished))
    for size in sizes:
        ls = [k for k in layouts if k[0] == size]
        lines.append(f"\n-- {size} m x {size} m (n={len(ls)} layouts) --")
        for name, g in groups.items():
            fin = {key: np.array([g[l][key][T] for l in ls]) for key, _, _ in KEYS}
            people = np.mean([g[l]["n_people"] or 9 for l in ls])
            lines.append(f"  {name:16s}: coverage {fin['cov'].mean():.3f} ±{ci(fin['cov']):.3f}   "
                         f"identified {fin['ident'].mean():5.2f} ±{ci(fin['ident']):.2f}   "
                         f"triaged {fin['triaged'].mean():5.2f} ±{ci(fin['triaged']):.2f}   (people {people:.1f})")
        for ref in [g for g in groups if g != a.new_label]:
            d = {key: np.array([new[l][key][T] - groups[ref][l][key][T] for l in ls]) for key, _, _ in KEYS}
            lines.append(f"  {a.new_label} minus {ref}, same layouts: "
                         + ",  ".join(f"{key} {d[key].mean():+.3f} ±{ci(d[key]):.3f}" for key, _, _ in KEYS))
    lines.append("\n± is a 95% CI over layouts; with only a few layouts per size, treat it as rough.")
    text = "\n".join(lines)
    print(text)
    with open(os.path.join(a.outdir, a.png_name.replace(".png", "_summary.txt")), "w", encoding="utf-8") as f:
        f.write(text + "\n")

    np.savez_compressed(os.path.join(a.outdir, "merged_results.npz"), **{
        f"{size}|{style}|{seed}|{name}|{key}": groups[name][(size, style, seed)][key]
        for (size, style, seed) in layouts for name in groups for key, _, _ in KEYS})

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    colors = {f"BA* tile {a.tile}": "tab:blue", a.old_label: "#9aa5b1", a.new_label: "red"}
    t = np.arange(T + 1)
    fig, axs = plt.subplots(len(sizes), 3, figsize=(20, 5.5 * len(sizes)), squeeze=False)
    for r, size in enumerate(sizes):
        ls = [k for k in layouts if k[0] == size]
        for c, (key, title, ylab) in enumerate(KEYS):
            ax = axs[r][c]
            for name, g in groups.items():
                arr = np.stack([g[l][key] for l in ls])
                m = arr.mean(0)
                ax.plot(t, m, color=colors[name], lw=2.5 if name == a.new_label else 1.5,
                        label=f"{name} (n={len(ls)})")
                if len(ls) > 1:
                    h = 1.96 * arr.std(0, ddof=1) / math.sqrt(len(ls))
                    ax.fill_between(t, m - h, m + h, color=colors[name], alpha=0.15)
            if c > 0:
                ax.axhline(np.mean([groups[a.new_label][l]["n_people"] or 9 for l in ls]), color="k", ls=":", lw=1)
            ax.set_title(title); ax.set_xlabel("time (s)"); ax.set_ylabel(ylab)
            ax.set_xlim(0, T); ax.grid(alpha=0.3)
            if r == 0 and c == 2:
                ax.legend(loc="center left", bbox_to_anchor=(1.01, 0.5), fontsize=9)
        axs[r][0].annotate(f"{size} m x {size} m", xy=(-0.22, 0.5), xycoords="axes fraction", fontsize=12,
                           fontweight="bold", ha="center", va="center", rotation=90)
    fig.suptitle(" vs ".join(reversed(list(groups))) + "; REAL Gazebo, headless, same layouts; "
                 f"shaded = 95% CI; dotted = people on the map", fontsize=11)
    fig.subplots_adjust(wspace=0.28, left=0.09, right=0.88, top=0.93, bottom=0.05, hspace=0.3)
    out_png = os.path.join(a.outdir, a.png_name)
    fig.savefig(out_png, dpi=100)
    print(f"wrote {out_png}")


if __name__ == "__main__":
    main()
