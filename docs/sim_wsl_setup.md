# Aerial Autonomy Stack (AAS) Setup Guide

Setup for our fork of the Aerial Autonomy Stack, [GarrettGuisinger/aerial-autonomy-stack](https://github.com/GarrettGuisinger/aerial-autonomy-stack)
(based on [JacopoPan/aerial-autonomy-stack](https://github.com/JacopoPan/aerial-autonomy-stack)), on Windows via WSL2 with NVIDIA GPU
passthrough, and for running the 3D DQN vs BA* evaluation (steps 8-11).

The fork must be cloned to `~/aerial-autonomy-stack` (the path the evaluation scripts in `aas_compare/` expect;
to use another location, set `AAS_REPO` to it).

## Prerequisites

- Windows 11 (or Windows 10 2004+), NVIDIA GPU
- NVIDIA driver installed on the **Windows host** (not WSL): nvidia.com/drivers
- 40GB+ free disk space
- ~45 min for the first build

## 1. Create a WSL2 distro

```powershell
wsl --install Ubuntu-24.04
```

First boot asks for a username/password — that becomes your `sudo` password.

- WSL2 not set up yet? `wsl --install`, reboot, retry.
- Low on `C:` space? Add `--location D:\WSL\Ubuntu-24.04`.

## 2. Tune resource limits

```powershell
notepad $env:UserProfile\.wslconfig
```
```ini
[wsl2]
memory=16GB
processors=6
swap=8GB
localhostForwarding=true
```
Adjust to your machine (roughly half your RAM, most cores). Low on space? Add `swapfile=D:\WSL\wsl-swap.vhdx`.

```powershell
wsl --shutdown
wsl -d Ubuntu-24.04
cd ~
```

## 3. Verify GUI + GPU

```bash
sudo apt update && sudo apt install -y git xterm xfonts-base wget unzip x11-apps
xclock
xterm
nvidia-smi
```

Prompt not showing `~`? Run `cd ~` — some WSL terminal profiles default elsewhere.

- `xclock`/`xterm` show no window → need Windows 11 (or updated Windows 10) for WSLg.
- `nvidia-smi` fails → update the NVIDIA driver on the Windows host, or run `wsl --update` from PowerShell.

## 4. Install Docker Engine

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl gnupg
sudo install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
sudo chmod a+r /etc/apt/keyrings/docker.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo usermod -aG docker $USER
sudo service docker start
```

Run `newgrp docker` (or reopen the WSL window), then verify: `docker run hello-world`

## 5. Install NVIDIA Container Toolkit

```bash
curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey | sudo gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg
curl -s -L https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list | sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' | sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list
sudo apt-get update
sudo apt-get install -y nvidia-container-toolkit
sudo nvidia-ctk runtime configure --runtime=docker
sudo service docker restart
```

Verify: `docker run --rm --gpus all nvidia/cuda:12.2.0-base-ubuntu22.04 nvidia-smi`

## 6. Clone the AAS fork

```bash
cd ~
git clone https://github.com/GarrettGuisinger/aerial-autonomy-stack.git ~/aerial-autonomy-stack
cd ~/aerial-autonomy-stack/start_here/
./tests/check_requirements.sh
```

All checks should PASS.

## 7. Build (one-time, ~45 min)

```bash
cd ~/aerial-autonomy-stack/start_here/
./sim_build.sh
```

Stalls? `Ctrl+C` and re-run — cached layers persist.

Build from the fork as above. Do **not** use the pre-built upstream images (`ghcr.io/jacopopan/...`): they lack the
fork's changes (drone lidars, offboard control, ZMQ bridge, city world), and the DQN/BA* runs will not work with them.

## 8. Python environment for the evaluation

The DQN/BA* runners and the evaluation driver run in a Python 3.12 virtual environment at `~/aas-venv`
(the path the `aas_compare/*.sh` scripts activate).

```bash
sudo apt install -y python3-pip python3-venv python3-dev build-essential git libzmq3-dev
python3 -m venv ~/aas-venv
source ~/aas-venv/bin/activate
pip install --upgrade pip
cd ~/aerial-autonomy-stack
pip install -e aas-gym/
pip install torch
```

Versions used for the report: Python 3.12.3, torch 2.15.0, gymnasium 1.4.0, numpy 2.5.5.

## 9. Trained model

Copy the seed 1 checkpoint from this repository to `~/models/` (the evaluation's default `--model`):

```bash
mkdir -p ~/models
cp /mnt/c/<path-to>/DQN-search-and-triage/h256_triage_action_stage3.pth ~/models/
```

## 10. Test: fly the DQN on one world

Generate one city world, bake it into the simulation image, and fly the DQN on it with the GUI open. This is the same
thing the evaluation script does for each world (step 11), so if it works here the full evaluation will too.

```bash
sudo service docker start
source ~/aas-venv/bin/activate
cd ~/aerial-autonomy-stack/start_here

# 1. generate the world (writes simulation_worlds/city_arena.sdf + city_arena_layout.json)
python3 make_city_world.py --seed 0 --style downtown --size 60 --people 9

# 2. rebuild simulation-image with that world (~30-40 s; the world is copied into the image, not read at runtime)
docker build --provenance=false -t simulation-image -f docker/simulation.dockerfile ..

# 3. fly the DQN for 500 s of sim time, with the Gazebo / QGC / rviz windows open
python3 dqn_run.py --model ~/models/h256_triage_action_stage3.pth --time 500 --seed 0 --takeoff-wait 150 --no-lidar --gui
```

Don't close the windows during the run. The terminal prints one line per decision (action, position, people
identified/triaged, coverage) and ends with a `DONE ... identified X/Y triaged Z coverage C` summary. For BA* on the
same world, replace step 3 with
`python3 bastar_run.py --tile 6 --time 500 --seed 0 --takeoff-wait 150 --no-lidar --gui`.
Other worlds: `--style hood|downtown`, `--size 40|60|80`, `--seed 0-4` (the evaluation uses all 30 combinations).
Drop `--gui` to run headless (much faster on WSL2).

## 11. Run the 3D evaluation

Make sure Docker is running (`sudo service docker start`) and no simulation is open, then from Windows:

```powershell
wsl -d Ubuntu-24.04 -- bash /mnt/c/<path-to>/DQN-search-and-triage/aas_compare/compare_sizes_gazebo.sh
```

The script runs headless. For each of the 30 worlds (40/60/80 m x hood/downtown x seeds 0-4) it generates the world,
rebuilds `simulation-image` (about 30-40 s, cached layers), then flies BA* (tile 6 m) and the DQN for 500 s of sim
time each, with the unused 3D Livox sensor disabled (`--no-lidar`). Raw logs, `results.npz`, and `summary.txt` go to
`~/aas_experiments/size_tile6_gazebo`. It stops starting new runs after 9 h; run it again to resume from the
completed runs. Our results are in `aas_compare/gazebo_results/`.

To watch the evaluation runs, call the driver directly with `--gui` (much slower; each run's time limit is raised
to 12,600 s). For example, one 60 m downtown world:

```bash
source ~/aas-venv/bin/activate
python3 /mnt/c/<path-to>/DQN-search-and-triage/aas_compare/run_experiment_gazebo.py --gui \
    --outdir ~/aas_experiments/gui_test --out-png ~/aas_experiments/gui_test/curves.png \
    --sizes 60 --styles downtown --max-seeds 1
```
