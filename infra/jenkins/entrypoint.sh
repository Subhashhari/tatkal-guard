#!/usr/bin/env bash
set -euo pipefail
# Jenkins entrypoint (plan M12): the docker.sock group id differs between macOS, Windows
# (Docker Desktop) and Linux, so align a group with the socket's gid at start-up, add the jenkins
# user to it, then drop privileges and start Jenkins as usual.
SOCK=/var/run/docker.sock
if [ -S "$SOCK" ]; then
  gid="$(stat -c '%g' "$SOCK")"
  if [ "$gid" = "0" ]; then
    # Docker Desktop exposes the socket as root:root; give jenkins access via a dedicated group.
    groupadd -f docker-host
    chgrp docker-host "$SOCK" 2>/dev/null || true
    chmod g+rw "$SOCK" 2>/dev/null || true
    usermod -aG docker-host jenkins
  else
    group="$(getent group "$gid" | cut -d: -f1 || true)"
    if [ -z "$group" ]; then
      group=docker-host
      groupadd -g "$gid" "$group"
    fi
    usermod -aG "$group" jenkins
  fi
fi
exec gosu jenkins /usr/bin/tini -- /usr/local/bin/jenkins.sh "$@"
