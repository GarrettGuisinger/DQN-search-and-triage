# DQN-search-and-triage
UAV Search and Triage System utilizing a Deep Q Network to optimize search patterns.

# 11/8/2026
Best run is h256x_stage3.pth, parameters are 

REWARDS = RewardConfig(identify=25, confidence_gain=5, new_cell=0.50, triage_step=0.3,
                       triage_complete=20, all_triaged_bonus=30, revisit_penalty=0.15,
                       no_new_cell_penalty=0.15, outside_penalty=2.5, collision=1000, time_step=0.01,
                       dwell_penalty=5, dwell_grace=6, dwell_max=30, visit_penalty=2, visit_shape="linear", visit_max=10.0)

old = torch.load("h256_stage3_best.pth", map_location=device, weights_only=True)
init = QNetwork(STATE_DIM, ACTION_DIM, hidden_dim=HIDDEN).to(device)
sd = init.state_dict()
for k, v in old.items():
    if k == "net.0.weight":
        sd[k] = torch.cat([v, torch.zeros(v.shape[0], STATE_DIM - v.shape[1], device=v.device)], dim=1)
    else:
        sd[k] = v
init.load_state_dict(sd)

# ---- stage 3 continued: walls, SKIP 3, with explore features ----
net3x, ret3x, loss3x = train_dqn(num_episodes=100000, walls=True, skip=3, init_net=init,
                                 epsilon_start=0.5, epsilon_decay_steps=5_250_000,
                                 save_path="h256x_stage3.pth")

# 11/9/2026
Added anti collision "shield" feature + turn limiter which runs during training and evaluation. Best model is h256_lidar_stage3.pth. with parameters: 

REWARDS = RewardConfig(identify=25, confidence_gain=5, new_cell=0.5, triage_step=0.3,
                       triage_complete=20, all_triaged_bonus=30, revisit_penalty=0.15,
                       no_new_cell_penalty=0.15, outside_penalty=2.5, collision=250, time_step=0.01,
                       dwell_penalty=5, dwell_grace=6, dwell_max=30, visit_penalty=2, visit_shape="linear", visit_max=10.0)

# ---- continue from your best model (already 288 inputs), with the lidar shield on ----
init = QNetwork(STATE_DIM, ACTION_DIM, hidden_dim=HIDDEN).to(device)
init.load_state_dict(torch.load("h256x_stage3.pth", map_location=device))

net_s, ret_s, loss_s = train_dqn(num_episodes=80000, walls=True, skip=3, init_net=init,
                                 epsilon_start=0.45, epsilon_decay_steps=7_000_000,
                                 save_path="h256_lidar_stage3.pth")

