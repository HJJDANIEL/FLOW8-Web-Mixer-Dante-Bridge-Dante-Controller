#!/bin/sh
# Run diagnostic devices only. No changes to services, network interfaces or USB.
set -eu
base=$(cd "$(dirname "$0")" && pwd)
work=$HOME/flow8-build/inferno
. "$work/toolenv"
export CARGO_TARGET_DIR="$work/target"
cd "$work/src"
test "$(git rev-parse HEAD)" = 9767558e0905c9e9c960f5a60e050fbdc38300b7
if [ "${1:-}" = "--build" ]; then
    testfile=inferno_aoip/tests/flow8_probe.rs
    (set -C; cat "$base/native_probe.rs" > "$testfile")
    trap 'rm -f "$testfile"' EXIT
    cargo test --release --offline --locked -p inferno_aoip --test flow8_probe --no-run --message-format=json |
        python3 -c '
import json,sys
bins = [o["executable"] for o in map(json.loads,sys.stdin)
        if o.get("executable") and o["target"]["name"]=="flow8_probe"]
if len(bins)!=1: sys.exit("native probe build failed")
print(bins[0])' > "$work/probe.path"
    exit
fi
exe=$(cat "$work/probe.path")
test -x "$exe"
export SECONDS_TEST=${SECONDS_TEST:-20} LEAD=${LEAD:-96} BLOCK=${BLOCK:-24} PROBE_US=${PROBE_US:-2000}
case "$SECONDS_TEST" in *[!0-9]*) exit 2;; esac
test "$SECONDS_TEST" -ge 1 && test "$SECONDS_TEST" -le 600
export FLOW8_HOST_NETNS=$(readlink /proc/self/ns/net)
export RUST_LOG=warn
if [ "${1:-}" = "--rr" ]; then
    # Only for a user granted bounded RT priority in a temporary test service.
    test "$(id -u)" != 0
    echo 1 > /proc/self/timerslack_ns
    exec chrt -r 6 sh "$base/check-native.sh" --child
fi
exec unshare -Urnm sh -ec '
mount -t tmpfs tmpfs /tmp
ip link set lo up
export HOME=/tmp XDG_STATE_HOME=/tmp/state XDG_RUNTIME_DIR=/tmp
timeout "$((SECONDS_TEST+22))" "$1" --nocapture' sh "$exe"
