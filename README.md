### 1. Environment setup

• 2D: install Python 3.14 and the packages in requirements.txt (python -m pip install -r
requirements.txt), then open training.ipynb.
• 3D: requires Windows with an NVIDIA GPU. Follow steps 1–9 of docs/sim_wsl_setup.md,
which set up WSL2, Docker, the fork above, its simulation images, the Python environment, and
the seed 1 checkpoint.

### 2. Training 

In training.ipynb, run the environment cell (cell 0) and the setup and DQN cells
(cells 2–9), then the training cell (cell 10), which trains the three stages of Table 2 in sequence
and saves one checkpoint per stage. For seed 1, the three train_dqn calls use seed=1_000_000,
1_004_000, and 1_044_000, with checkpoint names ending in _seed1.pth. One seed takes around
16 hours on a CPU. The evaluated seed 1 checkpoint, h256_triage_action_stage3.pth, came
from the longer pipeline described in Section 3 and is included, so training can be skipped.

### 3. 2D evaluation

Run cells 0 and 2–10 in the same kernel, skipping the train_dqn calls at
the end of cell 10, then run cell 17. With CMP_MODEL_PATH = "h256_triage_action_stage3.pth"
(seed 1), it runs the DQN and BA∗ (tile sizes 1–9 m) on 1,000 test layouts per map size for 1,500 s,
prints the values in Tables 4 and 5, and draws Figure 3. It runs in parallel and took about 16 minutes
on 31 worker processes.

### 4. 3D evaluation

Follow steps 10 and 11 of docs/sim_wsl_setup.md. Step 10 is a test
that generates one world and flies seed 1 on it with the Gazebo GUI open; step 11 runs
aas_compare/compare_sizes_gazebo.sh, which flies seed 1 and BA∗ (tile size 6 m) on the 30
worlds for 500 s each. The full evaluation takes about 20 hours. Our raw logs and per-second results
are in aas_compare/gazebo_results/, so the 3D table and Figure 4 can be regenerated without
rerunning Gazebo.