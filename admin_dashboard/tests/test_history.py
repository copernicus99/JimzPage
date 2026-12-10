"""Historical imports survive refreshes without inflating counts or crossing sites."""
import gzip
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from admin_dashboard.collect import atomic_snapshot, collect_traffic, historical_log_paths, import_history
from admin_dashboard.traffic import merge_events, parse_line, read_log_files, read_snapshot


def record(path='/', days=0):
    stamp = (datetime.now(timezone.utc) - timedelta(days=days)).strftime('%d/%b/%Y:%H:%M:%S %z')
    return f'203.0.113.10 - - [{stamp}] "GET {path} HTTP/1.1" 200 123 "-" "Mozilla/5.0"\n'


class HistoryTests(unittest.TestCase):
    def test_overlapping_files_preserve_request_multiplicity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            line = record()
            (root / 'one.log').write_text(line + line)
            (root / 'two.log').write_text(line)
            events, _ = read_log_files([root / 'one.log', root / 'two.log', root / 'one.log'])
            self.assertEqual(len(events), 2)
            self.assertEqual(len(merge_events(events, events)), 2)

    def test_discovery_excludes_other_sites_and_byte_logs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            domlogs = root / 'domlogs'
            archives = root / 'archives'
            (domlogs / 'testuser').mkdir(parents=True)
            archives.mkdir()
            for name in ('target.example', 'target.example-ssl_log', 'target.example-bytes_log', 'other.example'):
                (domlogs / 'testuser' / name).write_text('')
            for name in ('target.example-Nov-2026.gz', 'target.example-ssl_log-Dec-2026.gz', 'other.example-Nov-2026.gz', 'target.example-bytes_log-Nov-2026.gz'):
                (archives / name).write_text('')
            paths = historical_log_paths(Path('/home/testuser/public_html/target.example'), 'target.example', domlogs_root=domlogs, archive_dir=archives)
            self.assertEqual(len(paths), 4)
            self.assertTrue(all('other' not in path.name and 'bytes' not in path.name for path in paths))
            with self.assertRaises(ValueError):
                historical_log_paths(Path('/home/testuser/public_html/target.example'), '../other', domlogs_root=domlogs, archive_dir=archives)

    def test_compressed_history_survives_repeated_current_log_refreshes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            live = root / 'live'
            live.mkdir()
            old = record(days=12)
            current = record('/assets/resume.docx')
            archive = root / 'archive.gz'
            with gzip.open(archive, 'wt') as stream:
                stream.write(record(days=40) + old + current)
            (live / 'access.log').write_text(current)
            with patch('admin_dashboard.collect.historical_log_paths', return_value=[archive]):
                import_history(Path('/home/testuser/public_html/target.example'), 'target.example', root)
                import_history(Path('/home/testuser/public_html/target.example'), 'target.example', root)
            for _ in range(2):
                history = read_snapshot(root / 'traffic-history.json')
                payload = collect_traffic(live, history['events'])
                atomic_snapshot(root / 'traffic.json', payload)
                self.assertEqual(len(payload['events']), 2)
                self.assertEqual(len(payload['visits']), 2)
            self.assertEqual(payload['events'][0]['occurred_at'], parse_line(old)['occurred_at'])

    def test_unparseable_import_preserves_previous_history(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            history = root / 'traffic-history.json'
            history.write_text('previous protected snapshot')
            bad = root / 'bad.log'
            bad.write_text('not an access record\n')
            with patch('admin_dashboard.collect.historical_log_paths', return_value=[bad]):
                with self.assertRaises(ValueError):
                    import_history(Path('/home/testuser/public_html/target.example'), 'target.example', root)
            self.assertEqual(history.read_text(), 'previous protected snapshot')


if __name__ == '__main__':
    unittest.main()
