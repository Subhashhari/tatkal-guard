# TatkalGuard runbook

Windows: run every command in a **WSL2 Ubuntu** shell (or Git Bash for Docker-only steps on this
PC, see the note at the end). macOS: Terminal. All secrets live in `~/.tatkalguard/` (outside
the repo). The full from-zero guide for both OSes is completed in M17; this file grows with each
milestone.

## CI/CD: Vault + Jenkins (M12)

### 1. Start Vault and Jenkins

```bash
# optional on the first run: seed Docker Hub credentials into Vault without a prompt
export DOCKERHUB_USERNAME=<your-docker-hub-user>
export DOCKERHUB_TOKEN=<docker-hub-access-token>     # Docker Hub -> Account settings -> Personal access tokens
export REGISTRY=docker.io/<your-docker-hub-user>     # where Jenkins pushes images
make infra-up                                        # = bash scripts/dev/infra-up.sh
```

`infra-up.sh` builds the Jenkins image, starts Vault and Jenkins on the `tg-infra` network,
initialises and unseals Vault (only the first time), seeds random Postgres/Redis/app secrets,
creates the `jenkins` and `ansible` AppRoles, and starts Jenkins with its job defined in code.

| What | Where |
|---|---|
| Jenkins UI | http://localhost:8090 (user `admin`, password in `~/.tatkalguard/jenkins-admin.env`) |
| Vault UI/API | http://127.0.0.1:8200 (root token and unseal key in `~/.tatkalguard/vault-init.json`) |
| Jenkins AppRole | `~/.tatkalguard/jenkins.env` (injected as Jenkins credentials `vault-role-id` / `vault-secret-id`) |

After a Docker restart run `bash infra/vault/unseal.sh` (or simply `make infra-up` again).
Add Docker Hub credentials later by re-running `make infra-up` with the two variables set.

### 2. Expose Jenkins to GitHub with ngrok

1. Install ngrok — macOS: `brew install ngrok`; WSL2/Ubuntu:
   ```bash
   curl -sSL https://ngrok-agent.s3.amazonaws.com/ngrok.asc | sudo tee /etc/apt/trusted.gpg.d/ngrok.asc >/dev/null
   echo "deb https://ngrok-agent.s3.amazonaws.com bookworm main" | sudo tee /etc/apt/sources.list.d/ngrok.list
   sudo apt update && sudo apt install ngrok
   ```
2. `ngrok config add-authtoken <token>` (token from the ngrok dashboard).
3. `bash scripts/dev/tunnel.sh` — prints `https://<random>.ngrok-free.app/github-webhook/`.
4. GitHub → repository → Settings → Webhooks → **Add webhook**: payload URL = the printed URL,
   content type `application/json`, event "Just the push event".
5. The free-plan URL changes whenever ngrok restarts: update the webhook each time.

### 3. Pipeline behaviour

* Every push to `main` runs: setup → lint/typecheck/infra-lint/secret scan (parallel) → unit →
  ML train & gate → build → integration → E2E + concurrency gate → Trivy → push (multi-arch).
* Build parameter `ML_LABEL_NOISE=0.35` (Build with Parameters) makes the model gate fail: the build
  ends **UNSTABLE**, keeps the current champion model and still ships the app code.
* The first ever build has no champion model. After the first green push, promote it once:
  `docker buildx imagetools create -t $REGISTRY/tatkalguard-bot-model:champion $REGISTRY/tatkalguard-bot-model:<sha>`
  (M16 automates this with `scripts/ci/promote-model.sh`).

## Note for this Windows PC

Docker Desktop's WSL integration for Ubuntu is off, so Docker commands run from Git Bash on
Windows; `make check` runs in WSL. See `docs/open-questions.md` OQ1 for the memory limit.
