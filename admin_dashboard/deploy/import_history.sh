#!/bin/bash
# Update only the collector and import site-scoped access logs. No web-server reload.
set -Eeuo pipefail
umask 027
[[ $EUID -eq 0 ]] || { echo "Run as root." >&2; exit 1; }
[[ $# -eq 1 ]] || { echo "Usage: bash import_history.sh EXACT_VIRTUAL_HOST" >&2; exit 1; }
history_vhost="$1"
[[ "$history_vhost" =~ ^[A-Za-z0-9.-]+$ ]] || exit 1
history_source="$(cd -- "$(dirname -- "$0")/.." && pwd)"
history_release="$(readlink -f /opt/jimzpage-dashboard/current)"
case "$history_release" in /opt/jimzpage-dashboard/releases/*) ;; *) echo "Unexpected installation directory." >&2; exit 1 ;; esac
[[ -f "$history_release/admin_dashboard/collect.py" ]] || exit 1
[[ -f /etc/jimzpage-dashboard/settings.env ]] || exit 1
(cd "$history_source/.." && "$history_release/.venv/bin/python" -m unittest discover -s admin_dashboard/tests -q)
history_backup="/opt/jimzpage-dashboard/backups/history-$(date -u +%Y%m%dT%H%M%SZ)-$$"
install -d -o root -g root -m 0700 "$history_backup"
for history_file in traffic.py collect.py; do
    cp -a "$history_release/admin_dashboard/$history_file" "$history_backup/$history_file"
done
for history_file in traffic-history.json traffic.json; do
    if [[ -f "/var/lib/jimzpage-dashboard/$history_file" ]]; then
        cp -a "/var/lib/jimzpage-dashboard/$history_file" "$history_backup/$history_file"
    fi
done
history_timer_active=0
if systemctl is-active --quiet jimzpage-traffic.timer; then history_timer_active=1; fi
restore_history_timer() {
    if [[ "$history_timer_active" == 1 ]]; then systemctl start jimzpage-traffic.timer; fi
}
rollback_history() {
    local history_result=$?
    trap - ERR
    echo "Import failed. Restoring collector and snapshots from $history_backup." >&2
    for history_file in traffic.py collect.py; do
        cp -a "$history_backup/$history_file" "$history_release/admin_dashboard/$history_file"
    done
    for history_file in traffic-history.json traffic.json; do
        if [[ -f "$history_backup/$history_file" ]]; then
            cp -a "$history_backup/$history_file" "/var/lib/jimzpage-dashboard/$history_file"
        elif [[ "$history_file" == traffic-history.json ]]; then
            rm -f -- /var/lib/jimzpage-dashboard/traffic-history.json
        fi
    done
    restore_history_timer || true
    exit "$history_result"
}
trap rollback_history ERR
systemctl stop jimzpage-traffic.timer jimzpage-collection@traffic.service
for history_file in traffic.py collect.py; do
    install -o root -g root -m 0644 "$history_source/$history_file" "$history_release/admin_dashboard/$history_file"
done
cd "$history_release"
set -a
. /etc/jimzpage-dashboard/settings.env
set +a
"$history_release/.venv/bin/python" -m admin_dashboard.collect history --vhost "$history_vhost"
chown root:jimzpage-dashboard /var/lib/jimzpage-dashboard/traffic-history.json
chmod 0640 /var/lib/jimzpage-dashboard/traffic-history.json
systemctl start jimzpage-collection@traffic.service
# A second refresh verifies the imported history remains available.
systemctl start jimzpage-collection@traffic.service
restore_history_timer
trap - ERR
"$history_release/.venv/bin/python" - <<'PY'
import json
from pathlib import Path
payload = json.loads(Path('/var/lib/jimzpage-dashboard/traffic.json').read_text())
print('Dashboard requests:', len(payload['events']))
print('Estimated visits:', len(payload['visits']))
print('Earliest retained request:', payload.get('earliest_event_at'))
PY
echo "History import completed. Refresh Visitor Traffic with Last 30 days selected."
echo "Protected rollback backup: $history_backup"
