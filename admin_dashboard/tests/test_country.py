"""Offline country lookup and the CY column must degrade without losing traffic."""
import base64
import gzip
import io
import json
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import maxminddb
from werkzeug.security import generate_password_hash

from admin_dashboard.app import create_app
from admin_dashboard.country import lookup_countries, update_database
from admin_dashboard.traffic import build_snapshot, parse_line
from test_dashboards import log_line


class CountryTests(unittest.TestCase):
    def test_inaccessible_namespace_package_does_not_crash_the_page(self):
        # Linux may expose an unreadable package as an empty namespace module.
        unavailable = types.ModuleType('maxminddb')
        with patch.dict('sys.modules', {'maxminddb': unavailable}):
            result, available = lookup_countries({'8.8.8.8'}, 'local.mmdb')
        self.assertFalse(available)
        self.assertEqual(result['8.8.8.8']['code'], '--')

    def test_offline_ipv4_ipv6_and_private_addresses(self):
        reader = MagicMock()
        reader.get.return_value = {'country': {'iso_code': 'US', 'names': {'en': 'United States'}}}
        with patch('maxminddb.open_database') as opened, patch('admin_dashboard.country.urlopen') as network:
            opened.return_value.__enter__.return_value = reader
            result, available = lookup_countries({'8.8.8.8', '2001:4860:4860::8888', '127.0.0.1'}, 'local.mmdb')
        self.assertTrue(available)
        self.assertEqual(result['8.8.8.8']['code'], 'US')
        self.assertEqual(result['2001:4860:4860::8888']['code'], 'US')
        self.assertEqual(result['127.0.0.1']['code'], '--')
        self.assertEqual(reader.get.call_count, 2)
        network.assert_not_called()

    def test_missing_or_invalid_database_is_not_a_page_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'missing.mmdb'
            for present in (False, True):
                if present:
                    path.write_bytes(b'not a database')
                result, available = lookup_countries({'8.8.8.8'}, path)
                self.assertFalse(available)
                self.assertEqual(result['8.8.8.8']['code'], '--')

    def test_unknown_or_invalid_country_code_has_a_placeholder(self):
        reader = MagicMock()
        with patch('maxminddb.open_database') as opened:
            opened.return_value.__enter__.return_value = reader
            for record in (None, {'country': {'iso_code': 'ZZ'}}, {'country': {'iso_code': '<script>'}}):
                reader.get.return_value = record
                result, _ = lookup_countries({'8.8.8.8'}, 'local.mmdb')
                self.assertEqual(result['8.8.8.8']['code'], '--')

    def test_invalid_download_preserves_the_previous_database(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'country.mmdb'
            path.write_bytes(b'previous database')
            with patch('admin_dashboard.country.urlopen', return_value=io.BytesIO(gzip.compress(b'bad download'))):
                with self.assertRaises(maxminddb.InvalidDatabaseError):
                    update_database(path)
            self.assertEqual(path.read_bytes(), b'previous database')

    def test_oversized_download_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch('admin_dashboard.country.MAX_DOWNLOAD_BYTES', 8), patch('admin_dashboard.country.urlopen', return_value=io.BytesIO(b'x' * 9)):
                with self.assertRaises(ValueError):
                    update_database(Path(directory) / 'country.mmdb')

    def test_cy_is_immediately_after_ip_for_latest_and_expanded_visits(self):
        from datetime import datetime, timedelta, timezone
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'admin.json').write_text(json.dumps({'username': 'tester', 'password_hash': generate_password_hash('test-only-password-1234')}))
            now = datetime.now(timezone.utc)
            events = [parse_line(log_line(when=now - timedelta(hours=2), ip='8.8.8.8')),
                      parse_line(log_line(when=now - timedelta(minutes=5), ip='8.8.8.8'))]
            (root / 'traffic.json').write_text(json.dumps(build_snapshot(events, 0)))
            client = create_app({'TESTING': True, 'AUTH_FILE': str(root / 'admin.json'), 'SNAPSHOT_DIR': str(root)}).test_client()
            headers = {'Authorization': 'Basic ' + base64.b64encode(b'tester:test-only-password-1234').decode()}
            with patch('admin_dashboard.app.lookup_countries', return_value=({'8.8.8.8': {'code': 'US', 'name': 'United States'}}, True)):
                response = client.get('/admin/traffic?days=30', headers=headers)
            html = response.get_data(as_text=True)
            self.assertEqual(response.status_code, 200)
            self.assertIn('<th>IP address</th><th class="country-code"><abbr title="Estimated IP country">CY</abbr></th><th>Classification</th>', html)
            self.assertEqual(html.count('class="country-code" title="United States">US</td>'), 2)
            self.assertIn('IP Geolocation by DB-IP', html)


if __name__ == '__main__':
    unittest.main()
