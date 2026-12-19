#!/bin/sh
# Build a separate opt-in test engine. Does not change the service or its mode.
set -eu
base=$(cd "$(dirname "$0")" && pwd)
work=$HOME/flow8-build/inferno
. "$work/toolenv"
export CARGO_TARGET_DIR="$work/target"
cd "$work/src"
test "$(git rev-parse HEAD)" = 9767558e0905c9e9c960f5a60e050fbdc38300b7
# The candidate may be serving real subscriptions. Never overwrite it in a build.
variant=native-staged
copy=$(mktemp -d "$work/guard.XXXXXXXX")
trap 'rm -rf -- "$copy"' EXIT
cp -R "$work/src/." "$copy/"
cd "$copy"
git apply --check "$base/inferno-tx.patch"
git apply "$base/inferno-tx.patch"
# Like the observed DVS heartbeat, put RX timing before variable-sized peaks.
# Preserve flow IDs and the original timing values. Advertise the crate version.
python3 - <<'PY'
from pathlib import Path
p = Path("inferno_aoip/src/device_server/info_mcast_server.rs")
s = p.read_text()
i = s.index("      let (rx_peaks, tx_peaks)")
j = s.index("      // rx latency:", i)
k = s.index("      /* bytes.write_bytes", j)
s = s[:i] + s[j:k] + s[i:j] + s[k:]
s = s.replace("//content[0x12c..0x130]", "content[0x12c..0x130]")
s = s.replace("// 0x18..0x1b - software version", "content[0x18..0x1c].copy_from_slice(&self.product_version_bytes);")
p.write_text(s)
PY
if [ "${1:-}" = "--short" ]; then
    variant=native-short
    tx=inferno_aoip/src/device_server/flows_tx.rs
    sed -i 's/FPP_MAX_ADVERTISED: u16 = 32;/FPP_MAX_ADVERTISED: u16 = 16;/' "$tx"
    grep -q 'FPP_MAX_ADVERTISED: u16 = 16;' "$tx"
fi
ex=inferno_aoip/examples/flow8_native
mkdir -p inferno_aoip/examples
mkdir "$ex"
cp "$base/flow_native.rs" "$ex/main.rs"
cp "$base/flow_dsp.rs" "$ex/flow_dsp.rs"
rustc --edition 2021 --test "$ex/flow_dsp.rs" -o "$ex/unit"
"$ex/unit"
gcc -O2 -fPIC -Wall -Werror -I"$HOME/flow8-build/deps/usr/include" -c "$base/flow_pcm.c" -o "$ex/pcm.o"
cargo rustc --locked --offline --release -p inferno_aoip --example flow8_native -- -C link-arg="$PWD/$ex/pcm.o" -C link-arg=-lasound
install -m 755 "$CARGO_TARGET_DIR/release/examples/flow8_native" "$work/$variant"
echo "Built $work/$variant"
