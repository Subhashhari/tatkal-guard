# Open questions raised during implementation

Questions that came up while building, with the conservative default chosen (plan rule 4).
Plan-level open questions live in plan.md §9.3.

| # | Raised in | Question | Default taken |
|---|---|---|---|
| OQ1 | M0 | The development PC gives Docker Desktop / WSL2 about 7.3 GB of RAM (no `memory=` in `.wslconfig`); plan §0.1 asks for ≥ 12 GB. | `doctor.sh` reports it as a failure with the `.wslconfig` fix. Compose-level milestones proceed; the full ELK + kind stack needs the bump. |
| OQ2 | M0 | ingress-nginx was retired by Kubernetes SIG Network in 2026; the last controller release is pinned. | Keep ingress-nginx (plan D16/§0.2) at the pinned final release; it still works on kind. |
