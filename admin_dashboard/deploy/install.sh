#!/bin/bash
# Run through PuTTY as root, from a reviewed checkout/package.
set -Eeuo pipefail
umask 027
[[ $EUID -eq 0 ]] || { echo "Run as root." >&2; exit 1; }
dashboard_source="$(cd -- "$(dirname -- "$0")/../.." && pwd)"
dashboard_site_root=${JIMZPAGE_SITE_ROOT:-/home/cpjsirwin/public_html/jimzpage.com}
dashboard_user=${JIMZPAGE_CPANEL_USER:-cpjsirwin}
dashboard_vhost=${JIMZPAGE_VHOST:-jimzpage.smile-emi.com}
dashboard_base=/opt/jimzpage-dashboard
dashboard_stamp="$(date -u +%Y%m%dT%H%M%SZ)-$$"
dashboard_release="$dashboard_base/releases/$dashboard_stamp"
dashboard_backup="$dashboard_base/backups/$dashboard_stamp"
dashboard_std="/etc/apache2/conf.d/userdata/std/2_4/$dashboard_user/$dashboard_vhost/jimzpage-dashboard.conf"
dashboard_ssl="/etc/apache2/conf.d/userdata/ssl/2_4/$dashboard_user/$dashboard_vhost/jimzpage-dashboard.conf"
[[ "$dashboard_site_root" =~ ^/home/[A-Za-z0-9_.-]+/public_html/[A-Za-z0-9_.-]+$ ]] || exit 1
[[ "$dashboard_user" =~ ^[A-Za-z0-9_-]+$ && "$dashboard_vhost" =~ ^[A-Za-z0-9_.-]+$ ]] || exit 1
[[ -s "$dashboard_site_root/index.html" ]] || { echo "Homepage missing at $dashboard_site_root; stop and verify the path." >&2; exit 1; }
[[ -x /usr/local/cpanel/scripts/rebuildhttpdconf ]] || { echo "Expected Apache configuration tools missing." >&2; exit 1; }
[[ -x /usr/sbin/httpd ]] || { echo "Expected Apache executable missing." >&2; exit 1; }
for dashboard_command in python3 apachectl systemctl curl ss tar; do command -v "$dashboard_command" >/dev/null; done
python3 -c 'import sys; assert sys.version_info >= (3,9), "Python 3.9+ required"'
apachectl -t
dashboard_modules="$(apachectl -M 2>&1)"
for dashboard_module in proxy_module proxy_http_module ssl_module alias_module; do
    grep -q "$dashboard_module" <<< "$dashboard_modules" || { echo "Missing Apache module: $dashboard_module" >&2; exit 1; }
done
if ss -ltnH 'sport = :8765' | grep -q . && ! systemctl is-active --quiet jimzpage-dashboard; then
    echo "Port 8765 is occupied; stop and review." >&2; exit 1
fi
echo "Preparing JimzPage dashboards. Public website files will not be copied."
getent group jimzpage-dashboard >/dev/null || groupadd --system jimzpage-dashboard
id jimzpage-dashboard >/dev/null 2>&1 || useradd --system --gid jimzpage-dashboard --no-create-home --home-dir /nonexistent --shell /sbin/nologin jimzpage-dashboard
install -d -m 0755 "$dashboard_base" "$dashboard_base/releases" "$dashboard_release"
install -d -m 0700 "$dashboard_base/backups" "$dashboard_backup"
install -d -o root -g jimzpage-dashboard -m 2750 /etc/jimzpage-dashboard /var/lib/jimzpage-dashboard
install -d -o root -g root -m 0750 /var/log/jimzpage
tar --exclude=__pycache__ -C "$dashboard_source" -cf - admin_dashboard | tar -C "$dashboard_release" -xf -
python3 -m venv "$dashboard_release/.venv"
"$dashboard_release/.venv/bin/python" -m pip install -r "$dashboard_release/admin_dashboard/requirements.txt"
(cd "$dashboard_release" && .venv/bin/python -m unittest discover -s admin_dashboard/tests -v)
# All release code is root-owned and readable; secrets are kept separately.
chmod -R a+rX "$dashboard_release"
if [[ ! -f /etc/jimzpage-dashboard/settings.env ]]; then
    printf 'JIMZPAGE_SITE_ROOT=%s\nJIMZPAGE_PUBLIC_URL=https://jamesirwin.tech/\nJIMZPAGE_HOST_ID=jimzpage-vps\n' "$dashboard_site_root" > /etc/jimzpage-dashboard/settings.env
fi
chown root:jimzpage-dashboard /etc/jimzpage-dashboard/settings.env
chmod 0640 /etc/jimzpage-dashboard/settings.env
if [[ ! -s /etc/jimzpage-dashboard/admin.json ]]; then
    echo "Create the administrator account. Password input is hidden."
    read -r -p "Administrator username: " dashboard_admin
    (cd "$dashboard_release" && .venv/bin/python -m admin_dashboard.manage_user "$dashboard_admin")
fi
chown root:jimzpage-dashboard /etc/jimzpage-dashboard/admin.json
chmod 0640 /etc/jimzpage-dashboard/admin.json
touch /var/log/jimzpage/access.log
chmod 0640 /var/log/jimzpage/access.log

# Capture existing feature files for rollback. No unrelated site settings are edited.
cp -a /etc/apache2/conf/httpd.conf "$dashboard_backup/httpd.conf"
[[ ! -L "$dashboard_base/current" ]] || readlink "$dashboard_base/current" > "$dashboard_backup/previous-release"
dashboard_files=("$dashboard_std" "$dashboard_ssl" /etc/logrotate.d/jimzpage-dashboard
    /etc/systemd/system/jimzpage-dashboard.service /etc/systemd/system/jimzpage-collection@.service
    /etc/systemd/system/jimzpage-maintenance.timer /etc/systemd/system/jimzpage-traffic.timer
    /etc/systemd/system/jimzpage-countries.service /etc/systemd/system/jimzpage-countries.timer)
for dashboard_file in "${dashboard_files[@]}"; do
    [[ ! -f "$dashboard_file" ]] || cp --parents -a "$dashboard_file" "$dashboard_backup/"
done
rollback_dashboard() {
    local dashboard_result=$?
    trap - ERR
    echo "Installation failed. Restoring feature configuration from $dashboard_backup." >&2
    if [[ ! -f "$dashboard_backup/previous-release" ]]; then
        systemctl disable --now jimzpage-maintenance.timer jimzpage-traffic.timer jimzpage-countries.timer jimzpage-dashboard.service || true
    fi
    for dashboard_file in "${dashboard_files[@]}"; do
        if [[ -f "$dashboard_backup$dashboard_file" ]]; then
            cp -a "$dashboard_backup$dashboard_file" "$dashboard_file"
        else
            rm -f -- "$dashboard_file"
        fi
    done
    if [[ -f "$dashboard_backup/previous-release" ]]; then
        ln -sfn "$(cat "$dashboard_backup/previous-release")" "$dashboard_base/current"
    fi
    if ! /usr/local/cpanel/scripts/rebuildhttpdconf || ! apachectl -t; then
        cp -a "$dashboard_backup/httpd.conf" /etc/apache2/conf/httpd.conf
    fi
    if /usr/sbin/httpd -t; then /usr/sbin/httpd -k graceful || true; fi
    systemctl daemon-reload || true
    if [[ -f "$dashboard_backup/previous-release" ]]; then systemctl restart jimzpage-dashboard || true; fi
    exit "$dashboard_result"
}
trap rollback_dashboard ERR
ln -sfn "$dashboard_release" "$dashboard_base/current"
for dashboard_unit in jimzpage-dashboard.service jimzpage-collection@.service jimzpage-maintenance.timer jimzpage-traffic.timer jimzpage-countries.service jimzpage-countries.timer; do
    install -o root -g root -m 0644 "$dashboard_release/admin_dashboard/deploy/$dashboard_unit" /etc/systemd/system/
done
systemctl daemon-reload
systemctl restart jimzpage-dashboard
dashboard_status=""
for dashboard_attempt in {1..15}; do
    dashboard_status="$(curl --silent --output /dev/null --write-out '%{http_code}' http://127.0.0.1:8765/admin/ || true)"
    [[ "$dashboard_status" != 401 ]] || break
    sleep 1
done
[[ "$dashboard_status" == 401 ]] || { echo "Expected sign-in challenge was not returned." >&2; false; }
install -d -m 0755 "$(dirname "$dashboard_std")" "$(dirname "$dashboard_ssl")"
install -o root -g root -m 0644 "$dashboard_release/admin_dashboard/deploy/apache-http.conf" "$dashboard_std"
install -o root -g root -m 0644 "$dashboard_release/admin_dashboard/deploy/apache-https.conf" "$dashboard_ssl"
install -o root -g root -m 0644 "$dashboard_release/admin_dashboard/deploy/logrotate.conf" /etc/logrotate.d/jimzpage-dashboard
/usr/local/cpanel/scripts/rebuildhttpdconf
apachectl -t
grep -E '^[[:space:]]*Include(Optional)?[[:space:]]' /etc/apache2/conf/httpd.conf | grep -Fq "$(dirname "$dashboard_std")/"
grep -E '^[[:space:]]*Include(Optional)?[[:space:]]' /etc/apache2/conf/httpd.conf | grep -Fq "$(dirname "$dashboard_ssl")/"
# Reload Apache itself. The hosting wrapper also restarts unrelated PHP-FPM pools.
/usr/sbin/httpd -t
/usr/sbin/httpd -k graceful
systemctl enable jimzpage-dashboard.service
systemctl enable --now jimzpage-maintenance.timer jimzpage-traffic.timer jimzpage-countries.timer
systemctl start jimzpage-collection@maintenance.service jimzpage-collection@traffic.service
if ! systemctl start jimzpage-countries.service; then
    echo "Country database download unavailable; CY will show -- until a successful refresh."
fi
trap - ERR
echo "Installed. Open https://jamesirwin.tech/admin/ and sign in."
echo "Configuration backup: $dashboard_backup"
echo "Verify: systemctl status jimzpage-dashboard jimzpage-maintenance.timer jimzpage-traffic.timer --no-pager"
