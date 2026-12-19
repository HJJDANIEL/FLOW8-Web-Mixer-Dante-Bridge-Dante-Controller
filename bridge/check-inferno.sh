#!/bin/sh
# Run as the desktop user, in a private network and mount namespace.
set -eu
cd "$(dirname "$0")"
export FLOW8_HOST_NETNS=$(readlink /proc/self/ns/net)
exec unshare -Urnm sh -ec '
mount -t tmpfs tmpfs /tmp
ip link set lo up
ip -br addr
timeout 90 sh ./local.sh python3 -Bu check_inferno.py "$@"
' sh "$@"
