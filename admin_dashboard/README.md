# JimzPage administration dashboards

Private, read-only maintenance and visitor dashboards extracted from
Tile_Solver_Thingy. See [SOURCE.md](SOURCE.md) for the exact source commit.
The public portfolio continues to be served directly by Apache.

## Confirmed target

- AlmaLinux 9.9; Python 3.9.25; Apache `httpd`.
- Document root: `/home/cpjsirwin/public_html/jimzpage.com`.
- Apache virtual host: `jimzpage.smile-emi.com`.
- Public aliases include `jamesirwin.tech`, `jimzpage.com`, and their `www` aliases.
- Apache reports cPanel-managed configuration paths; all installation is done
  through SSH/PuTTY. No cPanel interface is needed.
- SELinux was reported disabled. This installer does not change SELinux or
  firewall configuration.

The installer uses per-virtual-host include files in the locations printed by
Apache. These follow cPanel's documented persistent configuration mechanism:
https://docs.cpanel.net/ea4/apache/modify-apache-virtual-hosts-with-include-files/

## Install through PuTTY

Review this folder, then run as root from the repository root:

```bash
bash admin_dashboard/deploy/install.sh
```

The installer checks that the existing homepage and required Apache modules
are present. It creates a dedicated service account, installs an isolated
Python environment under `/opt/jimzpage-dashboard/releases/`, and runs the
included tests before changing the service or Apache configuration. If Python
reports missing `pip` or `venv` support, install the distribution's
`python3-pip` package and rerun.

On first installation, enter an administrator username and a password of at
least 16 characters. Password input is hidden and the password is stored only
as a salted scrypt hash outside the website directory. Never paste it into a
chat or a command argument.

The installer backs up Apache's generated configuration and any previous
dashboard include/unit files. It validates Apache configuration before a
graceful reload, and attempts to restore the previous feature configuration
if activation fails. Dependency packages, release folders, account creation,
and snapshot files are retained for diagnosis after a failure.

The public site and other virtual hosts' configuration files are not edited.
Apache's graceful reload is shared by all hosted websites. A private service
listens only on `127.0.0.1:8765`; there is no new public listening port.

Installation and log rotation validate and gracefully reload the Apache binary
directly (`/usr/sbin/httpd -t` followed by `-k graceful`). The hosting provider's
restart wrapper also attempts to restart unrelated PHP-FPM versions; the
observed VPS already had a PHP 8.3 port-9000 conflict before this installation.
These dashboards do not change PHP pools or their listening ports.

Open `https://jamesirwin.tech/admin/` after installation. Browser-managed HTTP
Basic authentication protects every dashboard and its static files, including
requests made directly to the loopback service. Plain HTTP `/admin` requests
return 404 and never request credentials. Use a private browser window and
close it when finished to clear the browser's cached sign-in.

The dashboard configuration uses the source folder name `admin_dashboard`.
If an existing portfolio updater copies that folder into the public document
root, the supplied Apache rules block requests to it. Production Python code
is served from the separate root-owned installation in `/opt`.

## What maintenance measures

- Presence, size, and modification time of JimzPage's published homepage.
- HTTPS availability and expected homepage content at `jamesirwin.tech`.
- JimzPage's TLS certificate validity/expiry.
- The JimzPage dashboard service and the shared Apache service.
- Capacity of the filesystem containing JimzPage, and shared VPS CPU/memory.

Shared resource measurements are explicitly labelled. No other websites'
logs or application data are read. The dashboard does not implement backup
restore testing, OS patch auditing, independent external uptime alerts,
Stripe checks, or email delivery checks. No updates or restarts can be
triggered by a dashboard request.

Checks run in a scheduled collector, not while rendering a page. The web
service reads bounded snapshots from `/var/lib/jimzpage-dashboard`; it cannot
write snapshots or read raw traffic logs. Invalid, mismatched, missing,
expired, and future-dated snapshots are visibly unavailable/stale.

## What traffic measures

Only JimzPage's HTTP and HTTPS virtual hosts write to
`/var/log/jimzpage/access.log`. Existing Apache/cPanel logging is preserved.
The collector reads only `access.log*` in that dedicated directory, including
compressed rotations. All aliases of this virtual host are combined.

The log uses Apache `%a` as the client address. If a CDN or reverse proxy is
introduced, configure Apache's trusted client-address handling separately;
the collector never trusts arbitrary forwarded headers.

- Successful homepage/HTML requests are page views; résumé/PDF downloads are
  visitor actions. Media, static files, admin requests, known bots, and likely
  scanners are classified separately. Redirects are not duplicate page views.
- Visits use IP plus user-agent with a 30-minute inactivity gap. Unique IPs
  are not unique people. A single-request duration is unknown.
- Page section expansions and video viewing time are not browser-instrumented.
  There is no JavaScript tracking beacon added to the public portfolio.
- Queries/fragments are discarded. Referrers retain only their hostname.
- Full IPs remain private to authenticated administrators. Snapshot detail is
  limited to 30 days, 50,000 events, and 8 MB; displayed visit rows are limited
  to the most recent 100 in the selected period. Older detail is filtered from
  stale snapshots at read time, too.
- The scheduled collector reads at most 128 million decoded characters per
  run. Exceeding the scan budget fails collection and leaves the previous
  snapshot, which becomes stale; inspect the service journal if this happens.
- Dedicated raw logs rotate daily with 30 rotations. They remain root-only;
  they contain ordinary full access-log request lines, unlike the sanitized
  snapshots. Rotated files and any backups follow their own retention rules.

Traffic collection begins when the new log is enabled. Available historical
JimzPage logs can be imported explicitly using the procedure below. Missing or
expired source logs cannot be reconstructed.
Both timers refresh every five minutes. Times and date filters use US Eastern
time, including daylight-saving transitions.

## Import available historical traffic

From an updated repository checkout, run as root through PuTTY:

```bash
bash admin_dashboard/deploy/import_history.sh EXACT_VIRTUAL_HOST
```

Replace `EXACT_VIRTUAL_HOST` with the Apache virtual-host name for JimzPage.
The importer reads only that host's HTTP/HTTPS access logs and its matching
monthly gzip archives, using the account derived from the configured document
root. Byte-count logs and other websites' logs are excluded. Source logs are
not modified or copied into the website directory.

The helper runs the tests, backs up the deployed collector and snapshots,
pauses traffic collection, updates only collector code, and writes a protected
sanitized history snapshot. It then collects traffic twice to verify that the
import remains available across refreshes and restores the timer's prior state.
It does not reload Apache, PHP, or the dashboard application, and does not
change the administrator account. An error triggers restoration of the prior
collector and snapshots.

Repeated paths to the same file are read once. Overlapping archives and live
logs are merged using the maximum observed multiplicity of identical sanitized
records. Multiple identical requests in one source file are preserved; duplicate
copies across files do not inflate counts. Requests whose retained fields are
identical within one second cannot be distinguished across sources.

The scheduled collector merges this saved history into future snapshots and
prunes detail beyond 30 days. The normal event/size limits still apply, and the
page reports the earliest retained request. Repeating the import is safe; an
import with no parseable records in the retention window leaves history intact.

## CY country column

The visits table displays a two-letter country code immediately after the IP
address, including expanded older visits. Hover over the code for its country
name. `--` indicates a private/reserved address, an unmatched address, or an
unavailable database. Country describes an approximate network location and
may reflect a VPN/proxy exit instead of the visitor's location.

Lookups use a local DB-IP Country Lite MMDB file. No visitor IP is sent to a
geolocation service, and no network request occurs while loading the page.
The country lookup applies to existing imported visits immediately; it does
not modify traffic snapshots or change visit totals.

To add this feature to an existing installation, update the checkout and run:

```bash
bash admin_dashboard/deploy/add_countries.sh
```

The helper installs a Python-3.9-compatible database reader, runs the tests,
backs up dashboard files, downloads/validates the database, and restarts only
the private dashboard service. History, authentication files, Apache, and PHP
are unchanged. Download or activation errors restore the prior dashboard files.
It grants the service group read/search access to the installed country-reader
package and checks country lookup and rendering of the real traffic snapshot
as the service account before restarting. Root-only tests cannot verify those
permissions. An unavailable or incomplete reader falls back to `--` without
preventing the traffic page from loading.

`jimzpage-countries.timer` checks for an updated database weekly; DB-IP publishes
Lite editions monthly. Downloads use HTTPS and bounded sizes, validate the
database before atomic replacement, and retain the previous version on error.
The database is approximately 8 MB after decompression. The data file is
`/var/lib/jimzpage-dashboard/ip-country.mmdb`; `JIMZPAGE_COUNTRY_DB` may override
the path within the protected snapshot directory. To refresh it manually:

```bash
systemctl start jimzpage-countries.service
```

DB-IP Country Lite is licensed under CC BY 4.0. The traffic page includes the
required attribution link. Provider details and license:
https://db-ip.com/db/download/ip-to-country-lite

## Verify and troubleshoot

```bash
systemctl status jimzpage-dashboard jimzpage-maintenance.timer jimzpage-traffic.timer --no-pager
systemctl status jimzpage-collection@maintenance jimzpage-collection@traffic --no-pager
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8765/admin/
curl -s -o /dev/null -w '%{http_code}\n' https://jamesirwin.tech/admin/
```

Both curl requests should return `401` when unauthenticated. Missing account
configuration returns `503`. Ten failed sign-ins within one minute temporarily
return `429`; the limiter is intentionally shared by the single worker.

Inspect collector/service failures without posting credentials:

```bash
journalctl -u jimzpage-dashboard -u jimzpage-collection@maintenance -u jimzpage-collection@traffic -n 60 --no-pager
```

To rotate the one administrator account:

```bash
cd /opt/jimzpage-dashboard/current
.venv/bin/python -m admin_dashboard.manage_user YOUR_USERNAME
chown root:jimzpage-dashboard /etc/jimzpage-dashboard/admin.json
chmod 0640 /etc/jimzpage-dashboard/admin.json
```

The account file is read on every request; no restart is needed. Replace
`YOUR_USERNAME` with your username; enter the password only at the hidden prompt.

For rollback, the installer prints its backup folder. It contains a
`previous-release` pointer on upgrades, previous feature files with their
absolute paths preserved, and `httpd.conf` for emergency reference. Restore
only this feature's include/unit files, rebuild and validate Apache, then
gracefully reload it. Do not restore an old whole-server `httpd.conf` after
unrelated changes. Disabling this feature requires removing only its two
per-vhost includes, rebuilding/validating Apache, and stopping/disabling its
dashboard service and two timers; retain the protected data until its
retention or removal is decided.

## Local validation

```bash
python -m pip install -r admin_dashboard/requirements.txt
python -m unittest discover -s admin_dashboard/tests -v
```

The unit suite uses temporary fixtures and mocks; it does not administer the
local computer or prove the target VPS's live Apache/systemd behavior. The
installer repeats the tests under the VPS's actual Python before activation.
