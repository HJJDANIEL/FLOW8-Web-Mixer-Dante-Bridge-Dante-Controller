#!/bin/bash
# Only recover a hung active unit. Explicit stops are left to the operator.
set -u
declare -A previous failures cooldown
healthy() {
    if [[ $1 == flow8-audio ]]; then
        local stamp
        stamp=$(stat -c %Y "$XDG_RUNTIME_DIR/flow8-aes67/status.json") || return 1
        (( $(date +%s) - stamp < 10 ))
    else
        # A missing management link cannot be repaired by restarting the web app.
        local host=${FLOW8_HOST:-127.0.0.1}
        [[ $host == 0.0.0.0 ]] && host=127.0.0.1
        ip -4 -o addr show | awk '{print $4}' | cut -d/ -f1 | grep -Fxq "$host" || return 0
        curl --noproxy '*' --max-time 3 -fsS -o /dev/null "http://$host:${FLOW8_HTTP:-8080}/login"
    fi
}
check() {
    local unit=$1 pid
    pid=$(systemctl --user show "$unit" -p MainPID --value) || return
    if [[ $pid != "${previous[$unit]:-}" ]]; then
        previous[$unit]=$pid
        failures[$unit]=0
        return
    fi
    [[ $pid =~ ^[1-9][0-9]*$ ]] || return
    if healthy "$unit"; then failures[$unit]=0; return; fi
    failures[$unit]=$(( ${failures[$unit]:-0} + 1 ))
    (( failures[$unit] >= 3 && SECONDS >= ${cooldown[$unit]:-0} )) || return
    systemctl --user is-active --quiet "$unit" || return
    [[ $pid == "$(systemctl --user show "$unit" -p MainPID --value)" ]] || return
    echo "$unit pid=$pid failed three health checks, requesting recovery"
    systemctl --user --no-block try-restart "$unit"
    cooldown[$unit]=$((SECONDS+120))
    failures[$unit]=0
}
if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    while sleep 10; do
        check flow8-audio
        check flow8-console
    done
fi
