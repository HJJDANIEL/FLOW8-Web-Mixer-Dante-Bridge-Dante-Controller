#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -f "$tmp/pcm-test" "$tmp/log"; rmdir "$tmp"' EXIT
set --
for op in writei prepare state wait readi delay start drop; do
    set -- "$@" "-Wl,--wrap=snd_pcm_$op"
done
gcc -O2 -Wall -Werror -I"$HOME/flow8-build/deps/usr/include" -o "$tmp/pcm-test" \
    tests/pcm_recovery.c bridge/flow_pcm.c "$@" -lasound
"$tmp/pcm-test" 2>"$tmp/log" || { cat "$tmp/log"; exit 1; }
grep -E 'first=wait:-32 try1=prepare-in:-16 .*paired=1 result=local' "$tmp/log"
grep -E 'try3=prepare-in:-16 .*result=supervisor rc=-16' "$tmp/log"
grep -E 'dir=playback .*result=reprime' "$tmp/log" | head -1
