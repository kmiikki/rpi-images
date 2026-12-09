"""Linux ownership and POSIX ACL policy for a shared Python prefix."""

from collections import deque
import errno
import grp
import os
from pathlib import Path
import pwd
import stat
import struct


def root_group_is_private():
    """Only trust group zero when the local NSS identity set can be checked."""
    databases = {}
    for line in Path('/etc/nsswitch.conf').read_text().splitlines():
        name, sep, sources = line.partition('#')[0].partition(':')
        if sep:
            databases[name.strip()] = set(sources.split())
    local = {'files', 'systemd'}
    for db in ('passwd', 'group', 'initgroups'):
        sources = databases.get(db, databases.get('group') if db == 'initgroups' else None)
        if not sources or 'files' not in sources or sources - local:
            return False
    accounts = pwd.getpwall()
    # Split group entries and primary or initgroups memberships all matter.
    groups = [g for g in grp.getgrall() if g.gr_gid == 0]
    if not groups or not any(p.pw_uid == p.pw_gid == 0 for p in accounts):
        return False
    root_names = {p.pw_name for p in accounts if p.pw_uid == 0}
    if any(set(g.gr_mem) - root_names for g in groups):
        return False
    return all(p.pw_uid == 0 or (p.pw_gid != 0 and 0 not in os.getgrouplist(p.pw_name, p.pw_gid))
               for p in accounts)


def acl_entries(path, kind):
    try:
        data = os.getxattr(path, 'system.posix_acl_' + kind, follow_symlinks=False)
    except OSError as error:
        if error.errno in (errno.ENODATA, errno.ENOTSUP):
            return ()
        raise
    # Linux UAPI posix_acl_xattr_header followed by posix_acl_xattr_entry[].
    if data[:4] != b'\x02\x00\x00\x00' or len(data) < 28 or (len(data) - 4) % 8:
        raise ValueError(f'Cannot verify {kind} POSIX ACL: {path}')
    return tuple(struct.iter_unpack('<HHI', data[4:]))


class PrefixAccess:
    def __init__(self, root, boundary):
        self.root = root
        self.boundary = boundary
        self.operator = os.geteuid()
        self.private_root_group = None
        self.checked_dirs = set()

    def check_group(self, gid, path):
        if self.operator == 0 and gid == 0:
            if self.private_root_group is None:
                self.private_root_group = root_group_is_private()
            if self.private_root_group:
                return
            raise ValueError(f'Cannot establish root-only membership for writable group 0: {path}')
        raise ValueError(f'Write permission for untrusted group {gid}: {path}')

    def check_acl(self, entries, gid, path, kind):
        mask = next((perm for tag, perm, _ in entries if tag == 16), 7)
        for tag, perm, identity in entries:
            if not perm & 2:
                continue
            if tag == 32:
                raise ValueError(f'World-write permission in {kind} ACL: {path}')
            if not mask & 2:
                continue
            if tag == 2 and identity != self.operator:
                raise ValueError(f'Write permission for UID {identity} in {kind} ACL: {path}')
            if tag in (4, 8):
                self.check_group(gid if tag == 4 else identity, path)

    def check(self, path, info):
        if path in self.checked_dirs:
            return
        if info.st_uid != self.operator:
            raise ValueError(f'Environment path owned by UID {info.st_uid}, expected {self.operator}: {path}')
        mode = info.st_mode
        if stat.S_ISLNK(mode):
            return  # Linux ignores the permission bits on symbolic links.
        if mode & 0o002:
            raise ValueError(f'World-writable environment path: {path}')
        if mode & 0o020:
            # With an extended ACL the group bits encode its mask, not group::.
            acl = acl_entries(path, 'access')
            if acl:
                self.check_acl(acl, info.st_gid, path, 'access')
            else:
                self.check_group(info.st_gid, path)
        if stat.S_ISDIR(mode):
            self.check_acl(acl_entries(path, 'default'), info.st_gid, path, 'default')
            self.checked_dirs.add(path)

    def check_ancestors(self):
        if not self.root.is_absolute() or not self.root.is_relative_to(self.boundary):
            raise ValueError(f'Invalid environment path: {self.root}')
        for path in reversed((self.root, *self.root.parents)):
            if not path.is_relative_to(self.boundary):
                continue
            info = path.lstat()
            if not stat.S_ISDIR(info.st_mode):
                raise ValueError(f'Expected an actual directory: {path}')
            self.check(path, info)

    def check_target(self, link, target, ignored_cache=None):
        # Resolve one component at a time: normpath/resolve loses mutable
        # intermediate directories, including those traversed before "..".
        parent = link.parent
        parts = deque(Path(target).parts)
        links = 0
        while parts:
            part = parts.popleft()
            if part == '/':
                parent = Path('/')
                continue
            if part == '..':
                parent = parent.parent
                continue
            path = parent / part
            if not path.is_relative_to(self.boundary):
                # Absolute links may name the test boundary through its parents.
                if self.boundary.is_relative_to(path):
                    parent = path
                    continue
                raise ValueError(f'Symbolic link leaves filesystem boundary: {link}')
            if path in self.checked_dirs:
                parent = path
                continue
            try:
                info = path.lstat()
            except FileNotFoundError:
                # The nearest existing parent was checked. Only an operator
                # could create the missing name or change this dangling link.
                return
            self.check(path, info)
            if stat.S_ISLNK(info.st_mode):
                links += 1
                if links > 40:
                    raise ValueError(f'Cannot resolve symbolic link: {link}')
                parts.extendleft(reversed(Path(os.readlink(path)).parts))
            elif stat.S_ISDIR(info.st_mode):
                parent = path
            elif stat.S_ISREG(info.st_mode) and not parts:
                return
            else:
                raise ValueError(f'Unsupported symbolic link target: {link} -> {path}')
        # A directory link exposes its entire tree. Trust only directories
        # included in this same recursive audit.
        if (not parent.is_relative_to(self.root)
                or ignored_cache is not None and parent.is_relative_to(ignored_cache)):
            raise ValueError(f'Symbolic link exposes an unaudited directory: {link} -> {parent}')
