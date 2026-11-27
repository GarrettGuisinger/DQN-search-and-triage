# Aerial Autonomy Stack (AAS) Setup Guide

Setup for [JacopoPan/aerial-autonomy-stack](https://github.com/JacopoPan/aerial-autonomy-stack) on Windows via WSL2 with NVIDIA GPU passthrough.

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

## 6. Clone AAS

```bash
cd ~
git clone https://github.com/JacopoPan/aerial-autonomy-stack.git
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

Faster: pull pre-built images instead:
```bash
for name in aircraft ground simulation; do
  docker pull ghcr.io/jacopopan/${name}-image:latest
  docker tag ghcr.io/jacopopan/${name}-image:latest ${name}-image:latest
done
```

## 8. Run the simulation

```bash
cd ~/aerial-autonomy-stack/start_here/
NUM_QUADS=1 WORLD=swiss_town RTF=3 PLOT=true ./sim_run.sh
# AUTOPILOT=px4|ardupilot|betaflight  HEADLESS=true
# NUM_VTOLS/NUM_TAILS=0,1,...  WORLD=apple_orchard|shibuya_crossing|swiss_town|waterworld|crematoria|impalpable_greyness  RTF=0,1,2,...
```

Opens 3 windows: **Simulation**, **Ground**, **QUAD1**. Don't close them.

## 9. Bugfix

In the Simulation window, `Ctrl+b w` → `px4_sitl` tab:

```bash
export LD_LIBRARY_PATH=/usr/lib/x86_64-linux-gnu:$LD_LIBRARY_PATH
```

Press ↑ to recall the px4 launch command, run it again.

<details>
<summary>Why (click to expand)</summary>

PX4 links against the ROS2 Jazzy vendor copy of `libgz-transport13`
(13.6.0) instead of the system copy (13.7.0) that `gz sim` uses. Same
SONAME, different minor version — breaks Gazebo's discovery handshake, so
PX4 hangs on "waiting for Gazebo world." The export forces the correct
library first.

Verify: `ldd /aas/github_apps/PX4-Autopilot/build/px4_sitl_default/bin/px4 | grep -i transport` should show `/usr/lib/x86_64-linux-gnu/...`.

Expected after the fix: `Gazebo world is ready`, plus two harmless
warnings (`ekf2 missing data` clears in seconds; `No connection to the
GCS` is unrelated to the ROS2 control path).

</details>

## 10. Daily startup

```bash
sudo service docker start
cd ~/aerial-autonomy-stack/start_here/
NUM_QUADS=1 WORLD=swiss_town RTF=3 PLOT=true ./sim_run.sh
```

Apply step 9's fix if `px4_sitl` times out.

Fly (QUAD1 window → `Ctrl+b w` → `ap_interface`):
```bash
ros2 action send_goal /Drone1/takeoff_action autopilot_interface_msgs/action/Takeoff '{takeoff_altitude: 30.0}'
ros2 action send_goal /Drone1/land_action autopilot_interface_msgs/action/Land '{landing_altitude: 0.0}'
```

Shut down: hit any key in the sim-launch terminal, or:
```bash
tmux kill-server && pkill -f gz
docker ps -q | xargs -r docker stop
```
