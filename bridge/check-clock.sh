#!/bin/bash
# Reference machine only. Use the lab binary inside a private network namespace.
set -eu
test "$(id -u)" != 0
base=$(cd "$(dirname "$0")" && pwd)
exe=$HOME/flow8-build/inferno/native-clock-lab
if [[ ${1:-} == --build ]]; then
    # Keep both production and normal native-staged binaries untouched.
    tmp=$(mktemp -d "$HOME/flow8-build/clock-test.XXXXXXXX")
    trap 'rm -rf -- "$tmp"' EXIT
    cp "$base"/{flow_native.rs,flow_dsp.rs,flow_pcm.c,inferno-tx.patch,build-native.sh} "$tmp/"
    sed -i 's/variant=native-staged/variant=native-clock-lab/' "$tmp/build-native.sh"
    sed -i '/let mut srv = usrvclock::Server::new/i\    if std::env::var_os("LAB_EXTERNAL").is_some() { return; }' "$tmp/flow_native.rs"
    sed -i 's|/tmp/native-clock|/tmp/inferno-continuous|g' "$tmp/flow_native.rs"
    exec_build="$tmp/build-native.sh"
    nice -n 16 taskset -c 0,2 sh "$exec_build"
    exit
fi
test -x "$exe"
export FLOW8_HOST_NETNS=$(readlink /proc/self/ns/net)
exec unshare -Urnm sh -ec '
    mount -t tmpfs tmpfs /tmp
    ip link set lo up
    exec taskset -c 0,2 python3 -Bu "$1/clock_lab.py" "$2"
' sh "$base" "$exe"
