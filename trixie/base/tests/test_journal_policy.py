"""Check journald precedence, on-disk boot identity and idempotent reconciliation."""
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'install'))
import journal_policy as journal
import lifecycle
from installation_state import Store


class JournalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.store = Store(root/'records', root)
        with self.store.locked():
            self.store.start({}, {})
        self.vendor = '# /usr/lib/systemd/journald.conf.d/40-rpi.conf\n[Journal]\nStorage=volatile\n'
        self.admin = ''
        self.disk_boot = 'a'*32
        self.host = Mock()
        self.host.probe.side_effect = self.probe
        for name, value in (('/etc/machine-id', 'b'*32), ('/proc/sys/kernel/random/boot_id', 'a'*32)):
            path = self.store.path(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(value)

    def probe(self, argv):
        if argv[0] == 'systemctl':
            return SimpleNamespace(returncode=0)
        if argv[0] == 'journalctl':
            self.assertIn('/var/log/journal/' + 'b'*32, argv)
            output = '{"_BOOT_ID":"' + self.disk_boot + '"}'
        else:
            path = self.store.path(journal.DROP_IN)
            managed = '# ' + journal.DROP_IN + '\n' + path.read_text() if path.exists() else ''
            output = self.vendor + managed + self.admin
        return SimpleNamespace(returncode=0, stdout=output)

    def test_rpi_vendor_default_repaired_once_and_read_from_correct_boot(self):
        self.assertIn('LIMITED', journal.verify(self.host, self.store))
        lifecycle.reconcile_journal(self.store, self.host)
        self.assertEqual(self.host.run.call_count, 2)
        path = self.store.path(journal.DROP_IN)
        before = path.stat().st_mtime_ns
        lifecycle.reconcile_journal(self.store, self.host)
        self.assertEqual(self.host.run.call_count, 2)
        self.assertEqual(before, path.stat().st_mtime_ns)
        self.disk_boot = 'c'*32
        self.assertTrue(journal.verify(self.host, self.store).startswith('FAIL'))

    def test_admin_overrides_are_preserved_and_reported(self):
        self.admin = '# /etc/systemd/journald.conf.d/90-local.conf\n[Journal]\nStorage=volatile\nSystemMaxUse=75M\n'
        self.assertEqual(journal.definition(self.host), b'[Journal]\n')
        message = lifecycle.reconcile_journal(self.store, self.host)
        self.assertIn('LIMITED', message)
        self.assertIn('SystemMaxUse=75M', message)
        self.assertFalse(self.store.path(journal.DROP_IN).exists())
        self.host.run.assert_not_called()
        self.assertEqual(self.store.data['components']['journal']['status'], 'deferred')

    def test_superseded_managed_defaults_retire_without_deleting_local_changes(self):
        lifecycle.reconcile_journal(self.store, self.host)
        self.admin = '# /etc/systemd/journald.conf.d/90-local.conf\n[Journal]\nStorage=persistent\nSystemMaxUse=50M\n'
        lifecycle.reconcile_journal(self.store, self.host)
        path = self.store.path(journal.DROP_IN)
        self.assertFalse(path.exists())
        path.write_text('[Journal]\nCompress=no\n')
        lifecycle.reconcile_journal(self.store, self.host)
        self.assertIn('Compress=no', path.read_text())

    def test_preexisting_drop_in_at_managed_name_is_preserved_across_runs(self):
        path = self.store.path(journal.DROP_IN)
        path.parent.mkdir(parents=True, exist_ok=True)
        local = '[Journal]\nStorage=volatile\nSystemMaxUse=75M\nCompress=no\n'
        path.write_text(local)
        before = path.stat().st_mtime_ns
        for _ in range(2):
            message = lifecycle.reconcile_journal(self.store, self.host)
            self.assertTrue(message.startswith('LIMITED'), message)
            self.assertEqual(path.read_text(), local)
            self.assertEqual(path.stat().st_mtime_ns, before)
            self.store.load()
        self.host.run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
