"""Check Calc as an ordinary user and recover the verified Trixie UCF regression."""

import hashlib
import os
from pathlib import Path
import pwd
import resource
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile

ACTIVE = Path('/etc/libreoffice/registry/main.xcd')
DISTRIBUTED = Path('/usr/lib/libreoffice/share/.registry/main.xcd')
# The unchanged registry from the supported Full image, confirmed by its old UCF hash.
OLD_SHA256 = 'df0c5e83a021384e50f845cab31acdd019c82eb8a79ed8a8f2e5f8d65da1217b'
UNO_ABORT = 65
MARKER = 'RPi-Calc-314'


def check_calc(roundtrip=False):
    """Run only as an unprivileged user, including initial profile creation."""
    if os.geteuid() == 0:
        raise ValueError('The Calc check requires an ordinary account.')
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    with tempfile.TemporaryDirectory(prefix='rpi-calc-', dir='/tmp') as tmp:
        work = Path(tmp)
        env = dict(PATH='/usr/bin:/bin', HOME=tmp, XDG_RUNTIME_DIR=tmp, LANG='C.UTF-8',
                   SAL_USE_VCLPLUGIN='svp', GSETTINGS_BACKEND='memory')
        cmd = ['/usr/bin/timeout', '--kill-after=3s', '35s', '/usr/bin/libreoffice',
               '-env:UserInstallation=' + (work/'profile').as_uri(), '--headless',
               '--norestore', '--nodefault', '--nofirststartwizard']

        def run(*args):
            result = subprocess.run([*cmd, *args], cwd=work, env=env, stdin=subprocess.DEVNULL,
                                    capture_output=True, text=True, errors='replace')
            if result.returncode:
                message = (result.stdout + result.stderr).strip()
                if (args == ('--version',) and result.returncode in (-6, 134)
                        and 'com::sun::star::uno::RuntimeException' in message):
                    print(f'LibreOffice --version aborted: {message}', file=sys.stderr)
                    raise SystemExit(UNO_ABORT)
                raise ValueError(f'LibreOffice {args[0]} exited {result.returncode}: {message}')
            return result.stdout.strip()

        version = run('--version')
        if not version.startswith('LibreOffice '):
            raise ValueError(f'Unexpected LibreOffice version response: {version!r}')
        source = work/'check.csv'
        source.write_text(MARKER + '\n', encoding='utf-8')
        run('--convert-to', 'ods', '--outdir', tmp, str(source))
        sheet = work/'check.ods'
        with zipfile.ZipFile(sheet) as saved:
            if saved.read('mimetype') != b'application/vnd.oasis.opendocument.spreadsheet':
                raise ValueError('Calc wrote an unexpected document type.')
            content = ET.fromstring(saved.read('content.xml'))
            if MARKER not in content.itertext():
                raise ValueError('The saved ODS does not contain the test cell.')
        if roundtrip:
            out = work/'readback'
            out.mkdir()
            run('--convert-to', 'csv', '--outdir', str(out), str(sheet))
            if (out/'check.csv').read_text(encoding='utf-8-sig').splitlines() != [MARKER]:
                raise ValueError('Calc could not read back the saved test cell.')
        print(version, '— Calc ODS readback passed')


def probe_user(selected):
    for name in (selected, os.environ.get('SUDO_USER'), 'nobody'):
        if name:
            try:
                entry = pwd.getpwnam(name)
            except KeyError:
                continue
            if entry.pw_uid > 0:
                return entry.pw_name
    raise ValueError('An unprivileged account is required to verify LibreOffice.')


def verify(host, username):
    if os.geteuid() == 0:
        user = probe_user(username)
        prefix = ['/usr/sbin/runuser', '-u', user, '--']
    else:
        user = pwd.getpwuid(os.geteuid()).pw_name
        prefix = []
    # Pass a root-opened source descriptor. The checkout can be in a private home.
    with Path(__file__).open('rb') as program:
        host.run([*prefix, '/usr/bin/python3', '-IB', '-'],
                 stdin=program, cwd='/', capture=True)
    print(f'LibreOffice Calc: PASS ({user}, headless ODS save/read)', flush=True)


def approved_replacement(old, new, checksums):
    if hashlib.sha256(old).hexdigest() != OLD_SHA256:
        raise ValueError(f'LibreOffice failed to start. Review {ACTIVE} against {DISTRIBUTED}; '
                         'the active registry differs from the verified original image.')
    # Compare against the installed package's own manifest, including future updates.
    expected = f'{hashlib.md5(new, usedforsecurity=False).hexdigest()}  {str(DISTRIBUTED).lstrip("/")}'
    if old == new or expected not in checksums.splitlines():
        raise ValueError('The installed libreoffice-common package registry could not be verified.')


def recover(host, username, store):
    from installation_state import atomic_write, private_read

    target = store.trusted_parents(str(ACTIVE))
    packaged = store.trusted_parents(str(DISTRIBUTED))
    snapshot = store.snapshot(str(ACTIVE))
    if (snapshot['kind'] != 'file' or snapshot['uid'] != 0 or snapshot['mode'] & 0o022
            or target.stat().st_nlink != 1 or os.listxattr(target)
            or packaged.is_symlink() or not packaged.is_file()):
        raise ValueError('Review the type, ownership and permissions of the LibreOffice registry.')
    old, new = target.read_bytes(), packaged.read_bytes()
    checksums = host.run(['dpkg-query', '--control-show', 'libreoffice-common', 'md5sums'],
                         capture=True).stdout
    approved_replacement(old, new, checksums)
    if store.snapshot(str(ACTIVE), backup=True) != snapshot:
        raise ValueError('The LibreOffice registry changed during inspection.')
    backup = store.directory/'original'/snapshot['sha256']
    if private_read(backup) != old:
        raise ValueError(f'Could not verify the original LibreOffice registry backup: {backup}')
    print(f'Updating the retained LibreOffice system registry. Original: {backup}', flush=True)
    owner = (snapshot['uid'], snapshot['gid'])
    atomic_write(target, new, snapshot['mode'], owner)
    try:
        verify(host, username)
    except BaseException:
        if target.read_bytes() != new:
            raise ValueError(f'The LibreOffice registry changed during recovery. Original: {backup}')
        atomic_write(target, old, snapshot['mode'], owner)
        raise


def ensure(host, username, store):
    try:
        verify(host, username)
    except subprocess.CalledProcessError as error:
        if error.returncode != UNO_ABORT:
            raise
        recover(host, username, store)


if __name__ == '__main__':
    try:
        check_calc(roundtrip='--roundtrip' in sys.argv[1:])
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, ET.ParseError) as error:
        sys.exit(f'LibreOffice Calc check failed: {error}')
