"""Regression coverage for the UCF registry recovery and isolated Calc probe."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

INSTALL = Path(__file__).resolve().parents[1]/'install'
sys.path.insert(0, str(INSTALL))
import libreoffice_health as office
from installation_state import Store


class OfficeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.store = Store(self.root/'records', root=self.root)
        self.store.directory.mkdir(mode=0o700)
        self.old = b'original image registry'
        self.new = b'updated package registry'
        self.active = self.store.path(str(office.ACTIVE))
        self.vendor = self.store.path(str(office.DISTRIBUTED))
        for path, contents in ((self.active, self.old), (self.vendor, self.new)):
            path.parent.mkdir(parents=True)
            for parent in path.parents:
                if parent == self.root:
                    break
                parent.chmod(0o755)
            path.write_bytes(contents)
            path.chmod(0o644)
        self.host = Mock()
        self.host.run.return_value.stdout = (
            hashlib.md5(self.new).hexdigest()+'  '+str(office.DISTRIBUTED)[1:]+'\n')
        digest = hashlib.sha256(self.old).hexdigest()
        self.enterContext(patch.object(office, 'OLD_SHA256', digest))
        self.failure = subprocess.CalledProcessError(office.UNO_ABORT, ['probe'])

    def test_healthy_installation_does_not_inspect_or_replace_registry(self):
        with patch.object(office, 'verify') as probe:
            office.ensure(self.host, 'ordinary', None)
            probe.assert_called_once_with(self.host, 'ordinary')
        self.host.run.assert_not_called()

    def test_timeout_and_other_failures_do_not_trigger_writes(self):
        for code in (1, 124, 134):
            with self.subTest(code=code), patch.object(office, 'verify', side_effect=
                    subprocess.CalledProcessError(code, ['probe'])):
                with self.assertRaises(subprocess.CalledProcessError):
                    office.ensure(self.host, None, None)
        self.host.run.assert_not_called()

    def test_custom_content_and_bad_package_manifest_require_review(self):
        for active, candidate, manifest in (
                (b'local customization', self.new, self.host.run.return_value.stdout),
                (self.old, b'unexpected vendor bytes', self.host.run.return_value.stdout),
                (self.old, self.old, self.host.run.return_value.stdout)):
            with self.subTest(active=active, candidate=candidate), self.assertRaises(ValueError):
                office.approved_replacement(active, candidate, manifest)

    def simulate_recovery(self, probe_results):
        # The test filesystem is owned by the operator. Supply the root ownership
        # metadata the verified production configuration has, without requiring sudo.
        real_snapshot = self.store.snapshot
        def snapshot(name, **kwargs):
            result = real_snapshot(name, **kwargs)
            return dict(result, uid=0)
        from installation_state import atomic_write
        def local_write(path, data, mode=0o600, owner=None):
            atomic_write(path, data, mode)
        with patch.object(office, 'verify', side_effect=probe_results), \
                patch.object(self.store, 'snapshot', side_effect=snapshot), \
                patch('installation_state.atomic_write', side_effect=local_write):
            office.ensure(self.host, None, self.store)

    def test_original_backed_up_before_verified_repair(self):
        self.simulate_recovery([self.failure, None])
        self.assertEqual(self.active.read_bytes(), self.new)
        self.assertEqual((self.store.directory/'original'/office.OLD_SHA256).read_bytes(), self.old)

    def test_failed_post_repair_probe_restores_original(self):
        with self.assertRaisesRegex(ValueError, 'unrelated error'):
            self.simulate_recovery([self.failure, ValueError('unrelated error')])
        self.assertEqual(self.active.read_bytes(), self.old)
        self.assertEqual(self.active.stat().st_mode & 0o777, 0o644)

    def test_corrupted_existing_backup_preserves_active_registry(self):
        directory = self.store.directory/'original'
        directory.mkdir(mode=0o700)
        backup = directory/office.OLD_SHA256
        backup.write_bytes(b'wrong original')
        backup.chmod(0o600)
        with self.assertRaisesRegex(ValueError, 'verify the original'):
            self.simulate_recovery([self.failure])
        self.assertEqual(self.active.read_bytes(), self.old)

    def test_account_fallback_and_private_checkout(self):
        with patch.dict(os.environ, {'SUDO_USER':'root'}):
            self.assertEqual(office.probe_user('missing-rpi-user-for-tests'), 'nobody')
        def check(argv, **kwargs):
            self.assertEqual(argv[-3:], ['/usr/bin/python3', '-IB', '-'])
            self.assertEqual(kwargs['cwd'], '/')
            self.assertTrue(kwargs['stdin'].read(40).startswith(b'"""Check Calc'))
            self.assertNotIn(str(INSTALL), argv)
        self.host.run.side_effect = check
        office.verify(self.host, None)

    @unittest.skipUnless(Path('/usr/bin/libreoffice').is_file() and os.geteuid() != 0,
                         'requires LibreOffice and an ordinary user')
    def test_actual_ods_reopening_roundtrip(self):
        subprocess.run(['/usr/bin/python3', '-IB', str(INSTALL/'libreoffice_health.py'),
                        '--roundtrip'], check=True, timeout=120)


if __name__ == '__main__':
    unittest.main()
