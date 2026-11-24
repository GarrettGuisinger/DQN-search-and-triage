# Aerial Autonomy Stack (AAS) Setup Guide

Setup notes for running 
[JacopoPan/aerial-autonomy-stack](https://github.com/JacopoPan/aerial-autonomy-stack)
on Windows via WSL2 with NVIDIA GPU
Requires an NVIDIA GPU for Gazebo rendering and perception models.

# 1. Create a dedicated WSL2 distro

Keep AAS on its own distro rather than reusing an existing WSL setup — it
guarantees the exact Ubuntu version AAS expects, avoids dependency conflicts
with anything else you have in WSL, and is easy to delete and redo if setup
goes wrong.

```powershell
wsl --install Ubuntu-24.04
```

If your `C:` drive is low on space (20GB+ free recommended), install it on
another drive instead:

```powershell
wsl --install Ubuntu-24.04 --location D:\WSL\Ubuntu-24.04
```

# 2. Tune resource limits 

Edit or create `%UserProfile%\.wslconfig`. As a starting point, allocate
roughly half your system RAM and most of your CPU cores, leaving headroom for
Windows itself — adjust to fit your machine:

```ini
[wsl2]
memory=16GB
processors=6
swap=8GB
localhostForwarding=true
```

If your main drive is tight on space, you can point the swap file at another
drive instead:

```ini
swapfile=D:\WSL\wsl-swap.vhdx
```

Restart WSL for the config to take effect, then start back up:

```powershell
wsl --shutdown
wsl -d Ubuntu-24.04
cd ~
```

# 3. Verify WSLg (GUI) and GPU passthrough

Inside the distro:

```bash
sudo apt update && sudo apt install -y x11-apps
xclock          # confirms GUI forwarding works — a clock window should appear
nvidia-smi      # confirms GPU passthrough — no driver install needed inside WSL,
                # it uses the Windows host's NVIDIA driver
```

# 4. Install Docker Engine natively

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

# 5. Install the NVIDIA Container Toolkit

Needed so Docker containers can see the GPU.

```bash
curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey | sudo gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg
curl -s -L https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list | sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' | sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list
sudo apt-get update
sudo apt-get install -y nvidia-container-toolkit
sudo nvidia-ctk runtime configure --runtime=docker
sudo service docker restart
```

Verify:

```bash
docker run --rm --gpus all nvidia/cuda:12.2.0-base-ubuntu22.04 nvidia-smi
```

# 6. Clone AAS and validate the environment

```bash
git clone https://github.com/JacopoPan/aerial-autonomy-stack.git
cd aerial-autonomy-stack
bash start_here/check_requirements.sh
```

All checks should report PASS.

# 7. Build and run the simulation

```bash
bash start_here/sim_run.sh
```

This launches three tmux-based containers:
**Simulation** (Gazebo + PX4 SITL
windows), 
**Ground**, and 
**QUAD1** (per-drone aircraft interface). Each
container has multiple tmux windows (`Ctrl+b w` to list/switch).

# 8. Bugfix!

There's an error related to multiple package versions in use with the simulator

In order to temporarily patch it on sim start up, find the Simulation terminal, hit ctrl+b w to
view all tabs, and select the px4_sitl tab using arrow keys and enter
in this tab, run
```bash
export LD_LIBRARY_PATH=/usr/lib/x86_64-linux-gnu:$LD_LIBRARY_PATH
```
then press up arrow to pull up the px4 launch command that ran just before the export, and run it again


here is claude's analysis of the issue and any further instructions, but the export and rerun fix it for now.
#############################################################################
Symptom: the `px4_sitl_<N>` window in the Simulation container hangs on
`Timed out waiting for Gazebo world` / `Startup script returned with return
value: 256`, even though Gazebo itself is running fine and its topics are
discoverable via `gz topic -l`.

**Root cause:** the container has two different builds of
`libgz-transport13` installed:

- System/apt package (`libgz-transport13`): version **13.7.0**, used by
  `gz sim` and the `gz` CLI tools.
- ROS2 Jazzy vendor package (`ros-jazzy-gz-transport-vendor`): version
  **13.6.0**, at `/opt/ros/jazzy/opt/gz_transport_vendor/lib/`.

Both share the same SONAME (`libgz-transport13.so.13`), so the dynamic
linker treats them as interchangeable, but the minor-version skew breaks
the Gazebo Transport discovery handshake between PX4 and `gz sim`. The
`px4_sitl_<N>` shell inherits a `LD_LIBRARY_PATH` that prioritizes the ROS2
vendor path (needed by other panes running `ros2 run ...`), so PX4's
dynamic linker resolves to the wrong (older) copy.

**Fix:** in the `px4_sitl_<N>` tmux window, before the PX4 launch command
runs, force the system library path first using:
```bash
export LD_LIBRARY_PATH=/usr/lib/x86_64-linux-gnu:$LD_LIBRARY_PATH
```
Verify it resolves correctly:

```bash
ldd /aas/github_apps/PX4-Autopilot/build/px4_sitl_default/bin/px4 | grep -i transport
# should show /usr/lib/x86_64-linux-gnu/libgz-transport13.so.13
```

Then run the PX4 launch command as normal in that same shell. This only
persists for the current shell — it needs to be re-exported if that window
restarts.

Once fixed, PX4 should report `Gazebo world is ready` and connect
successfully. Two `Preflight Fail` warnings are expected and not errors:

- `ekf2 missing data` — clears after a few seconds once sensor data streams.
- `No connection to the GCS` — refers to a MAVLink ground-control-station
  link (e.g. QGroundControl); unrelated to the ROS2 action interface.
#############################################################################




# 9. Startup

1. Open a WSL terminal (Windows Terminal "Ubuntu-24.04" profile, or `wsl -d Ubuntu-24.04`).
2. Start Docker — WSL doesn't auto-start it without systemd:
   ```bash
   sudo service docker start
   ```
3. Launch the simulation (one command starts the Simulation, Ground, and
   aircraft/QUAD containers, each with its own tmux session already running):
   ```bash
   cd aerial-autonomy-stack/start_here/
   NUM_QUADS=1 WORLD=swiss_town RTF=3 PLOT=true ./sim_run.sh


   # Other options: AUTOPILOT=px4|ardupilot|betaflight, HEADLESS=true,
   # NUM_VTOLS/NUM_TAILS=0,1,..., WORLD=apple_orchard|shibuya_crossing|
   # swiss_town|waterworld|crematoria|impalpable_greyness, RTF=0,1,2,...
   ```

4. If the `px4_sitl_<N>` window hits the Gazebo timeout, apply the fix from
   step 8 above in that window before/with the PX4 launch command.

5. To send controls to the drone, use the QUAD 1 terminal, ctrl+b w to the ap_interface
and send commands like 

```bash
ros2 action send_goal /Drone1/takeoff_action autopilot_interface_msgs/action/Takeoff '{takeoff_altitude: 30.0}'
```

```bash
ros2 action send_goal /Drone1/land_action autopilot_interface_msgs/action/Land '{landing_altitude: 0.0}'
```

To shut everything down:
hit any key in the terminal you started the sim with to shut down gracefully.


```bash
tmux kill-server && pkill -f gz     # run in each container terminal, or:
docker ps -q | xargs -r docker stop # from the WSL host shell
```

## Notes

- Steps 4 and 5 are the standard official Docker Engine / NVIDIA Container
  Toolkit install sequences, matching what AAS's own
  `start_here/docs/REQUIREMENTS_WSL.md` documents.
- This stack requires an NVIDIA GPU with passthrough configured as above;
  there is currently no CPU-only path that was tested.
