#!/bin/bash
# Run as the existing FLOW 8 service account on the Linux host.
set -eu
cd "$(dirname "$0")"
test "$(id -u)" != 0
test -r "$HOME/.config/flow8/console.env"
for tool in curl ip systemctl; do command -v "$tool" >/dev/null; done
test "$(loginctl show-user "$(id -un)" -p Linger --value)" = yes
systemctl is-enabled flow8-performance.service
for unit in flow8-console flow8-audio; do
    systemctl --user cat "$unit" >/dev/null
done
dir=$HOME/.config/systemd/user
install -Dm644 health.sh "$HOME/.local/lib/flow8/health.sh"
install -Dm644 flow8-health.service "$dir/flow8-health.service"
for unit in flow8-console flow8-audio; do
    mkdir -p "$dir/$unit.service.d"
    printf '[Service]\nRestart=always\n' > "$dir/$unit.service.d/flow8-recovery.conf"
done
systemctl --user daemon-reload
systemctl --user enable --now flow8-console.service flow8-audio.service flow8-health.service
systemctl --user show flow8-console flow8-audio flow8-health -p Id -p ActiveState -p Restart
