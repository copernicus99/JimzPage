#!/bin/bash
# Add the CY column and its offline database without touching traffic snapshots.
set -Eeuo pipefail
umask 027
[[ $EUID -eq 0 ]] || { echo "Run as root." >&2; exit 1; }
country_source="$(cd -- "$(dirname -- "$0")/.." && pwd)"
country_release="$(readlink -f /opt/jimzpage-dashboard/current)"
case "$country_release" in /opt/jimzpage-dashboard/releases/*) ;; *) echo "Unexpected installation directory." >&2; exit 1 ;; esac
"$country_release/.venv/bin/python" -m pip install 'maxminddb>=2.6,<4'
# pip inherits umask 027. Give the service account read/search access to the
# newly installed code; credentials and snapshots live outside this environment.
while IFS= read -r country_site; do
    case "$country_site" in "$country_release/.venv/"*) ;; *) echo "Unexpected package directory." >&2; exit 1 ;; esac
    find "$country_site" -mindepth 1 -maxdepth 1 -type d -name 'maxminddb*' -exec chgrp -R jimzpage-dashboard -- {} +
    find "$country_site" -mindepth 1 -maxdepth 1 -type d -name 'maxminddb*' -exec chmod -R g+rX -- {} +
done < <("$country_release/.venv/bin/python" - <<'PY'
import os
import sysconfig
for path in sorted({os.path.realpath(sysconfig.get_path(key)) for key in ('purelib', 'platlib')}):
    print(path)
PY
)
(cd "$country_source/.." && "$country_release/.venv/bin/python" -m unittest discover -s admin_dashboard/tests -q)
country_backup="/opt/jimzpage-dashboard/backups/countries-$(date -u +%Y%m%dT%H%M%SZ)-$$"
install -d -o root -g root -m 0700 "$country_backup"
country_files=(app.py country.py requirements.txt templates/traffic.html static/dashboard.css)
country_units=(jimzpage-countries.service jimzpage-countries.timer)
for country_file in "${country_files[@]}"; do
    install -d -m 0700 "$country_backup/$(dirname "$country_file")"
    if [[ -f "$country_release/admin_dashboard/$country_file" ]]; then
        cp -a "$country_release/admin_dashboard/$country_file" "$country_backup/$country_file"
    fi
done
install -d -m 0700 "$country_backup/units"
for country_unit in "${country_units[@]}"; do
    [[ ! -f "/etc/systemd/system/$country_unit" ]] || cp -a "/etc/systemd/system/$country_unit" "$country_backup/units/"
done
country_timer_active=0
if systemctl is-active --quiet jimzpage-countries.timer; then country_timer_active=1; fi
rollback_countries() {
    local country_result=$?
    trap - ERR
    echo "Country update failed. Restoring dashboard files from $country_backup." >&2
    systemctl stop jimzpage-countries.timer jimzpage-countries.service || true
    if [[ "$country_timer_active" == 0 ]]; then systemctl disable jimzpage-countries.timer || true; fi
    for country_file in "${country_files[@]}"; do
        if [[ -f "$country_backup/$country_file" ]]; then
            cp -a "$country_backup/$country_file" "$country_release/admin_dashboard/$country_file"
        else
            rm -f -- "$country_release/admin_dashboard/$country_file"
        fi
    done
    for country_unit in "${country_units[@]}"; do
        if [[ -f "$country_backup/units/$country_unit" ]]; then
            cp -a "$country_backup/units/$country_unit" /etc/systemd/system/
        else
            rm -f -- "/etc/systemd/system/$country_unit"
        fi
    done
    systemctl daemon-reload || true
    systemctl restart jimzpage-dashboard || true
    if [[ "$country_timer_active" == 1 ]]; then systemctl start jimzpage-countries.timer || true; fi
    exit "$country_result"
}
trap rollback_countries ERR
for country_file in "${country_files[@]}"; do
    install -o root -g root -m 0644 "$country_source/$country_file" "$country_release/admin_dashboard/$country_file"
done
for country_unit in "${country_units[@]}"; do
    install -o root -g root -m 0644 "$country_source/deploy/$country_unit" /etc/systemd/system/
done
systemctl daemon-reload
systemctl start jimzpage-countries.service
# Render the real snapshot as the real service user. A root-only test or an
# unauthenticated 401 check cannot reveal unreadable packages/database files.
(cd "$country_release" && runuser -u jimzpage-dashboard -- "$country_release/.venv/bin/python" - <<'PY'
from admin_dashboard.app import create_app
from admin_dashboard.country import lookup_countries
app = create_app()
countries, available = lookup_countries({'8.8.8.8'}, app.config['COUNTRY_DB'])
assert available and countries['8.8.8.8']['code'] != '--', 'Country lookup failed under the service account'
with app.test_request_context('/admin/traffic?days=30'):
    html = app.view_functions['admin_visitor_traffic']()
    assert '>CY</abbr>' in html, 'Country header missing'
    assert 'country database unavailable' not in html.lower(), 'Country data unavailable'
print('Service-account country lookup and traffic-page render passed.')
PY
)
systemctl restart jimzpage-dashboard
country_status=""
for country_attempt in {1..15}; do
    country_status="$(curl --silent --output /dev/null --write-out '%{http_code}' http://127.0.0.1:8765/admin/ || true)"
    [[ "$country_status" != 401 ]] || break
    sleep 1
done
[[ "$country_status" == 401 ]] || { echo "Expected dashboard sign-in challenge was not returned." >&2; false; }
systemctl enable --now jimzpage-countries.timer
trap - ERR
echo "CY country column installed. Refresh Visitor Traffic. Hover over a country code for its name."
echo "Traffic history and administrator credentials were preserved. Apache and PHP were not reloaded."
echo "Protected dashboard-file backup: $country_backup"
