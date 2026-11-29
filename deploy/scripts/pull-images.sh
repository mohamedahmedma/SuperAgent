#!/usr/bin/env bash
# Pull release images on the server over IPv4.
#
# This host's IPv6 connections to ghcr.io have repeatedly been reset 20-45s into the
# ~600MB backend layer, restarting it from zero on every attempt. Docker's resolver
# honours /etc/hosts, so for the duration of the pull the registry hosts are pinned
# to their current IPv4 addresses in a marked block that is always removed afterwards.
#
# Usage: pull-images.sh IMAGE [IMAGE...]   (two attempts per image, 7 minutes each)
set -euo pipefail
[ "$#" -gt 0 ] || { echo 'usage: pull-images.sh IMAGE...' >&2; exit 2; }

marker='# superagent-ipv4-pull'
hosts_file=/etc/hosts
registry_hosts=(ghcr.io pkg-containers.githubusercontent.com)

unpin() { sed -i "/$marker\$/d" "$hosts_file"; }
trap unpin EXIT
unpin
for host in "${registry_hosts[@]}"; do
  address="$(getent ahostsv4 "$host" | awk 'NR == 1 {print $1}')"
  if [ -n "$address" ]; then
    printf '%s %s %s\n' "$address" "$host" "$marker" >> "$hosts_file"
  fi
done

for image in "$@"; do
  for attempt in 1 2; do
    if timeout 420 docker pull -q "$image"; then continue 2; fi
    echo "Pull of $image failed (attempt $attempt of 2)" >&2
    sleep $((attempt * 5))
  done
  exit 1
done
