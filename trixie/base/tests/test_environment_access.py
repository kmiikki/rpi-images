"""Shared-prefix policy against synthetic accounts, inodes and real Linux ACLs."""

import os
from pathlib import Path
import stat
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'install'))
from environment_access import PrefixAccess, acl_entries, root_group_is_private
from installation_state import Store, tree_fingerprint


class AccessTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(os.umask, os.umask(0o022))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / 'opt' / 'lab314'
        self.root.mkdir(parents=True)
        self.file = self.root / 'spyder-menu.json.bak'
        self.file.write_bytes(b'package menu backup')
        self.other = 65534 if os.getuid() != 65534 else 1000

    def audit(self, **kw):
        return tree_fingerprint(self.root, boundary=self.base, **kw)

    def set_acl(self, path, kind, entries):
        undefined = 0xffffffff
        entries = [(tag, perm, undefined if identity is None else identity)
                   for tag, perm, identity in entries]
        data = struct.pack('<I', 2) + b''.join(struct.pack('<HHI', *entry) for entry in entries)
        os.setxattr(path, 'system.posix_acl_' + kind, data)

    def test_root_only_group_vs_untrusted_group_and_owner(self):
        policy = PrefixAccess(self.root, self.base)
        policy.operator = 0
        info = SimpleNamespace(st_mode=stat.S_IFREG | 0o664, st_uid=0, st_gid=0)
        policy.private_root_group = True
        policy.check(self.file, info)
        policy.private_root_group = False
        with self.assertRaisesRegex(ValueError, 'root-only'):
            policy.check(self.file, info)
        info.st_gid = self.other
        with self.assertRaisesRegex(ValueError, 'untrusted group'):
            policy.check(self.file, info)
        info.st_mode = stat.S_IFREG | 0o444
        info.st_uid = self.other
        with self.assertRaisesRegex(ValueError, 'owned by UID'):
            policy.check(self.file, info)

    def test_root_membership_primary_supplementary_and_nss(self):
        root = SimpleNamespace(pw_name='root', pw_uid=0, pw_gid=0)
        user = SimpleNamespace(pw_name='sample', pw_uid=1001, pw_gid=1001)
        group = SimpleNamespace(gr_gid=0, gr_mem=['root'])
        local = 'passwd: files systemd\ngroup: files systemd'
        with (patch.object(Path, 'read_text', return_value=local) as nss,
              patch('environment_access.grp.getgrall', return_value=[group]),
              patch('environment_access.pwd.getpwall', return_value=[root, user]),
              patch('environment_access.os.getgrouplist', return_value=[1001]) as memberships):
            self.assertTrue(root_group_is_private())
            group.gr_mem.append('sample')
            self.assertFalse(root_group_is_private())
            group.gr_mem.pop()
            user.pw_gid = 0
            self.assertFalse(root_group_is_private())
            user.pw_gid = 1001
            memberships.return_value = [1001, 0]
            self.assertFalse(root_group_is_private())
            memberships.return_value = [1001]
            nss.return_value = local + '\ninitgroups: files sss'
            self.assertFalse(root_group_is_private())

    def test_access_and_default_acl_with_effective_mask(self):
        # Sandboxed build hosts may map just the operator's UID. The ACL is
        # real in both cases; model root's decision for that UID on such hosts.
        user = self.other if os.getuid() == 0 else os.getuid()
        entries = [(1, 7, None), (2, 6, user), (4, 4, None), (16, 4, None), (32, 0, None)]
        for kind, path in [('access', self.file), ('default', self.root)]:
            with self.subTest(kind=kind):
                self.set_acl(path, kind, entries)
                self.audit()
                self.set_acl(path, kind, [*entries[:3], (16, 6, None), entries[4]])
                if user == os.getuid():
                    self.audit()  # A named entry for the operator is safe.
                    policy = PrefixAccess(self.root, self.base)
                    policy.operator = 0
                    with self.assertRaisesRegex(ValueError, f'UID {user} in {kind} ACL'):
                        policy.check_acl(acl_entries(path, kind), os.getgid(), path, kind)
                else:
                    with self.assertRaisesRegex(ValueError, f'UID {user} in {kind} ACL'):
                        self.audit()
                os.removexattr(path, 'system.posix_acl_' + kind)
                path.chmod(0o755 if kind == 'default' else 0o644)

    def test_named_group_acl_does_not_inherit_owner_group_trust(self):
        group = self.other if os.getgid() == 0 else os.getgid()
        self.set_acl(self.file, 'access', [(1, 6, None), (4, 4, None), (8, 6, group),
                                          (16, 6, None), (32, 4, None)])
        with self.assertRaisesRegex(ValueError, f'untrusted group {group}'):
            self.audit()

    def test_world_writable_and_replaceable_ancestor(self):
        self.file.chmod(0o666)
        with self.assertRaisesRegex(ValueError, 'World-writable'):
            self.audit()
        self.file.chmod(0o444)
        self.root.parent.chmod(0o777)
        with self.assertRaisesRegex(ValueError, 'World-writable.*opt'):
            self.audit()

    def test_symlink_chain_external_target_and_replaceable_intermediate(self):
        trusted = self.base / 'system'
        trusted.mkdir()
        target = trusted / 'font'
        target.touch()
        jump = self.base / 'redirect'
        jump.symlink_to(trusted)
        (self.root / 'font').symlink_to('../../redirect/font')
        self.audit()
        target.chmod(0o666)
        with self.assertRaisesRegex(ValueError, 'World-writable'):
            self.audit()
        target.chmod(0o444)
        trusted.chmod(0o777)
        with self.assertRaisesRegex(ValueError, 'World-writable'):
            self.audit()
        trusted.chmod(0o755)
        (self.root / 'external-directory').symlink_to(trusted)
        with self.assertRaisesRegex(ValueError, 'unaudited directory'):
            self.audit()

    def test_cache_aliases_and_dangling_links(self):
        pkgs = self.root / 'pkgs'
        pkgs.mkdir()
        cache_file = pkgs / 'payload'
        os.link(self.file, cache_file)
        (self.root / 'link').symlink_to('absent')
        before = self.audit(ignore_package_cache=True)
        after = self.audit(ignore_package_cache=True)
        self.assertEqual(before, after)
        cache_file.chmod(0o666)
        with self.assertRaisesRegex(ValueError, 'World-writable'):
            self.audit(ignore_package_cache=True)
        cache_file.chmod(0o644)
        (self.root / 'cache-link').symlink_to('pkgs')
        with self.assertRaisesRegex(ValueError, 'unaudited directory'):
            self.audit(ignore_package_cache=True)

    @unittest.skipUnless(os.geteuid() == 0, 'requires root to create synthetic ownership')
    def test_real_root_owned_and_ordinary_owned_inodes(self):
        self.file.chmod(0o664)
        if root_group_is_private():
            self.assertEqual(self.audit(), Store(self.base/'state', self.base).snapshot('/opt/lab314', True))
        else:
            with self.assertRaisesRegex(ValueError, 'root-only'):
                self.audit()
        os.chown(self.file, 0, self.other)
        with self.assertRaisesRegex(ValueError, 'untrusted group'):
            self.audit()
        os.chown(self.file, self.other, 0)
        self.file.chmod(0o444)
        with self.assertRaisesRegex(ValueError, 'owned by UID'):
            self.audit()


if __name__ == '__main__':
    unittest.main()
