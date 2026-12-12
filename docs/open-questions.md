# Open questions raised during implementation

Questions that came up while building, with the conservative default chosen (plan rule 4).
Plan-level open questions live in plan.md §9.3.

| # | Raised in | Question | Default taken |
|---|---|---|---|
| OQ1 | M0 | The development PC gives Docker Desktop / WSL2 about 7.3 GB of RAM (no `memory=` in `.wslconfig`); plan §0.1 asks for ≥ 12 GB. | `doctor.sh` reports it as a failure with the `.wslconfig` fix. Compose-level milestones proceed; the full ELK + kind stack needs the bump. |
| OQ2 | M0 | ingress-nginx was retired by Kubernetes SIG Network in 2026; the last controller release is pinned. | Keep ingress-nginx (plan D16/§0.2) at the pinned final release; it still works on kind. |
| OQ3 | M5 | With the plan's behaviour profiles the synthetic data is almost perfectly separable (test: human FPR 0.008, bot/stealth recall 1.00, AUC 1.00), so the gate only fails when labels are corrupted (`ML_LABEL_NOISE=0.35` → recall 0.02, exit 2). Should stealth bots overlap humans more? | Keep the profiles exactly as specified (plan §4.3); the gate and the UNSTABLE path are still demonstrable via `ML_LABEL_NOISE`. |
| OQ4 | M10 | In the 60 s Locust smoke, 13 of 339 human booking attempts (3.8 %) were blocked as bots, versus 0.8 % on the offline test split; every bot attempt was blocked. Likely cause: live rate signals (several simulated identities per Locust user, retries) sit outside the synthetic training distribution. Should the gate also check live false positives (e.g. from the simulator's `sim_actor` labels)? | No change for now; the dashboard's "Detector accuracy (simulation)" panel (M11) will make it visible. |
| OQ5 | M11 | M11 asks for Kibana dashboard screenshots in `docs/`; the implementing agent has no browser. | Pending human step: run `make elk-up`, generate traffic (`bash scripts/ci/locust-smoke.sh` with `TG_PROJECT=tatkalguard-dev TG_REUSE_STACK=1`), open the dashboard and save screenshots to `docs/screenshots/`. `elk-smoke.sh` already proves every panel has data. |
