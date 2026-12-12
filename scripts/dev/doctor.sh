#!/usr/bin/env bash
set -euo pipefail
# Prerequisite checker for macOS / WSL2 / Linux (plan §0.1).
# Prints one line per check and a remediation for every failure. Exits 1 if any check fails.
# Bash 3.2 compatible: no associative arrays, mapfile, ${var,,}, GNU-only flags.

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FAILS=0
WARNS=0

ok()   { printf '  [ok]   %s\n' "$1"; }
fail() { printf '  [FAIL] %s\n         fix: %s\n' "$1" "$2"; FAILS=$((FAILS + 1)); }
warn() { printf '  [warn] %s\n         hint: %s\n' "$1" "$2"; WARNS=$((WARNS + 1)); }

pinned() { grep "^$1=" "$ROOT/deploy/versions.env" | head -1 | cut -d= -f2-; }

# ---------------------------------------------------------------- platform
OS="$(uname -s)"
PLATFORM="linux"
if [ "$OS" = "Darwin" ]; then
  PLATFORM="macos"
elif [ -r /proc/version ] && grep -qi microsoft /proc/version; then
  PLATFORM="wsl2"
fi
echo "TatkalGuard doctor: platform=$PLATFORM arch=$(uname -m)"

install_hint() {
  case "$PLATFORM" in
    macos) printf 'brew install %s' "$1" ;;
    *) printf '%s' "$2" ;;
  esac
}

# ---------------------------------------------------------------- tools
echo "Tools:"
check_tool() {
  # $1 tool, $2 remediation
  if command -v "$1" >/dev/null 2>&1; then ok "$1 found"; else fail "$1 not found" "$2"; fi
}
check_tool git "$(install_hint git 'sudo apt install git')"
check_tool make "$(install_hint make 'sudo apt install make')"
check_tool docker "install Docker Desktop >= 4.30 (macOS/Windows; enable WSL integration for Ubuntu) or Docker Engine (Linux)"
check_tool uv "curl -LsSf https://astral.sh/uv/$(pinned UV_VERSION)/install.sh | sh"
check_tool shellcheck "$(install_hint shellcheck 'sudo apt install shellcheck')"
check_tool kind "$(install_hint kind "curl -Lo ~/.local/bin/kind https://kind.sigs.k8s.io/dl/$(pinned KIND_VERSION)/kind-linux-amd64 && chmod +x ~/.local/bin/kind")"
check_tool kubectl "$(install_hint kubectl "curl -Lo ~/.local/bin/kubectl https://dl.k8s.io/release/$(pinned KUBECTL_VERSION)/bin/linux/amd64/kubectl && chmod +x ~/.local/bin/kubectl")"
check_tool hadolint "$(install_hint hadolint 'download hadolint from https://github.com/hadolint/hadolint/releases into ~/.local/bin')"
check_tool kubeconform "$(install_hint kubeconform 'download kubeconform from https://github.com/yannh/kubeconform/releases into ~/.local/bin')"
check_tool gitleaks "$(install_hint gitleaks 'download gitleaks from https://github.com/gitleaks/gitleaks/releases into ~/.local/bin')"
# ngrok runs as a container (scripts/dev/tunnel.sh); only its authtoken is needed on the host.
if [ -f "${TG_SECRETS_DIR:-$HOME/.tatkalguard}/ngrok.env" ]; then
  ok "ngrok authtoken saved"
else
  warn "ngrok authtoken not saved (needed for the GitHub webhook)" "NGROK_AUTHTOKEN=<token> bash scripts/dev/tunnel.sh (see docs/runbook.md section 4)"
fi

if command -v kind >/dev/null 2>&1; then
  want="$(pinned KIND_VERSION)"
  have="$(kind version 2>/dev/null | awk '{print $2}')"
  if [ "$have" = "$want" ]; then ok "kind version $have"; else warn "kind version $have (pinned $want)" "install kind $want"; fi
fi

# ---------------------------------------------------------------- docker
echo "Docker:"
if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
  ok "docker daemon reachable"
  mem_bytes="$(docker info --format '{{.MemTotal}}' 2>/dev/null || echo 0)"
  mem_gb=$((mem_bytes / 1024 / 1024 / 1024))
  if [ "$mem_gb" -ge 10 ]; then
    ok "docker memory ${mem_gb} GiB"
  else
    case "$PLATFORM" in
      wsl2) hint='set memory=12GB and processors=6 under [wsl2] in %UserProfile%\.wslconfig, then run "wsl --shutdown"' ;;
      macos) hint='Docker Desktop -> Settings -> Resources: memory >= 12 GB' ;;
      *) hint='give the Docker host >= 12 GB RAM' ;;
    esac
    fail "docker memory ${mem_gb} GiB (< 10 GiB)" "$hint"
  fi
  if docker compose version >/dev/null 2>&1; then ok "docker compose v2"; else fail "docker compose v2 missing" "update Docker Desktop / install the compose plugin"; fi
  if docker buildx ls 2>/dev/null | grep -q 'linux/arm64' && docker buildx ls 2>/dev/null | grep -q 'linux/amd64'; then
    ok "buildx can build linux/amd64 and linux/arm64"
  else
    fail "buildx cannot build both linux/amd64 and linux/arm64" "docker run --privileged --rm tonistiigi/binfmt --install all"
  fi
else
  fail "docker daemon not reachable" "start Docker Desktop (Windows: enable Settings -> Resources -> WSL integration -> Ubuntu)"
fi

# ---------------------------------------------------------------- repo location and line endings
echo "Repository:"
case "$ROOT" in
  /mnt/*) fail "repo is under $ROOT (Windows drive mount)" "clone inside the WSL filesystem, e.g. ~/projects/tatkal-guard" ;;
  *) ok "repo location $ROOT" ;;
esac
if grep -q 'eol=lf' "$ROOT/.gitattributes" 2>/dev/null; then ok ".gitattributes enforces LF"; else fail ".gitattributes missing eol=lf" "restore .gitattributes from git"; fi
if [ -n "$(cd "$ROOT" && git ls-files --eol 2>/dev/null | grep 'w/crlf' || true)" ]; then
  fail "working tree has CRLF files" "git config core.autocrlf false && git rm --cached -r -q . && git reset --hard"
else
  ok "working tree uses LF line endings"
fi

# ---------------------------------------------------------------- ports
echo "Ports:"
port_busy() {
  if command -v lsof >/dev/null 2>&1; then
    lsof -nP -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1
  elif command -v ss >/dev/null 2>&1; then
    ss -ltn 2>/dev/null | awk '{print $4}' | grep -q "[:.]$1\$"
  else
    return 1
  fi
}
for p in 8080 18000 55432 56379 5601 9200 8088 16443 8090 8200; do
  if port_busy "$p"; then
    if docker ps --format '{{.Ports}}' 2>/dev/null | grep -q ":$p->"; then
      ok "port $p used by a TatkalGuard/Docker container"
    else
      warn "port $p is in use by another process" "stop the process listening on $p (see plan §0.3)"
    fi
  else
    ok "port $p free"
  fi
done

echo
if [ "$FAILS" -gt 0 ]; then
  echo "doctor: $FAILS check(s) failed, $WARNS warning(s)."
  exit 1
fi
echo "doctor: all checks passed ($WARNS warning(s))."
