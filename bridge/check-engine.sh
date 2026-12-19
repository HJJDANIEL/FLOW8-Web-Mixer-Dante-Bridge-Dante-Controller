#!/bin/sh
# This never opens ALSA or accepts a host address. The lab peer exists only on lo.
set -eu
export FLOW8_HOST_NETNS=$(readlink /proc/self/ns/net)
export RUST_LOG=warn MALLOC_ARENA_MAX=2
exe=$HOME/flow8-build/inferno/native-staged
if [ "${SHORT_PACKETS:-0}" = 1 ]; then exe=$HOME/flow8-build/inferno/native-short; fi
test -x "$exe"
if [ "${1:-}" = "--rr" ]; then
    test "$(id -u)" != 0
    echo 1 > /proc/self/timerslack_ns
    exec chrt -r 6 sh "$0"
fi
exec unshare -Urnm sh -ec '
mount -t tmpfs tmpfs /tmp
ip link set lo up
export HOME=/tmp XDG_STATE_HOME=/tmp/state XDG_RUNTIME_DIR=/tmp
# Capture both streams in order. A skipped packet can coincide with an
# intentional mute and escape a sample-only comparison. Ignore send failures
# only after the measurement has ended, when the two sockets are torn down.
result=0
timeout 510 "$1" --lab >/tmp/lab.log 2>&1 || result=$?
cat /tmp/lab.log
test "$result" = 0 || exit "$result"
grep -q "^NATIVE frames=" /tmp/lab.log
grep -q "^RX .*incomplete=0 " /tmp/lab.log
grep -q "^TX .*short_packets=0 " /tmp/lab.log
if sed "/^NATIVE frames=/q" /tmp/lab.log | grep -Eq "tx lag of |send returned error|flow socket receive error|media clock jumped|dropout occurs"; then
    echo "Transport fault before end of measurement" >&2
    exit 1
fi' sh "$exe"
