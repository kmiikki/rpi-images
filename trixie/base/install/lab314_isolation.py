"""Reconcile and verify Python startup policy inside the selected lab314 prefix."""

import argparse
import importlib
from importlib.util import find_spec
import json
import os
from pathlib import Path
import site
import stat
import subprocess
import sys
import tempfile


ENV = {
    'PYTHONNOUSERSITE': '1',
    'PYTHONPATH': '',
    'PYTHONHOME': '',
    'PYTHONUSERBASE': '',
    'JUPYTER_PREFER_ENV_PATH': '1',
}
ENV_FILE = Path('etc/conda/env_vars.d/rpi-images-lab314.json')
FILES = {
    Path('pyvenv.cfg'): b'# rpi-images lab314 Python isolation\ninclude-system-site-packages = false\n',
    ENV_FILE: (json.dumps(ENV, indent=2) + '\n').encode(),
}


def isolation_files(prefix):
    """Return absent policy files, preserving foreign settings and symlinks."""
    prefix = prefix.absolute()
    metadata = prefix/'conda-meta'
    if prefix != prefix.resolve() or metadata.is_symlink() or not metadata.is_dir():
        raise ValueError(f'Expected a canonical Conda prefix: {prefix}')
    missing = {}
    for relative, content in FILES.items():
        path = prefix/relative
        for parent in path.parents:
            if not parent.is_relative_to(prefix):
                break
            if parent.is_symlink() or (parent.exists() and not parent.is_dir()):
                raise ValueError(f'Unsafe lab314 isolation directory: {parent}')
        if path.is_symlink() or (path.exists() and
                                 (not stat.S_ISREG(path.stat().st_mode) or path.read_bytes() != content)):
            raise ValueError(f'Existing lab314 isolation file requires review: {path}')
        if not path.exists():
            missing[path] = content

    def check_variables(path, variables):
        if not isinstance(variables, dict):
            raise ValueError(f'Expected an object with lab314 activation variables in {path}')
        conflicts = {key for key, value in variables.items() if key in ENV and value != ENV[key]}
        if conflicts:
            raise ValueError(f'Conflicting lab314 variables in {path}: {", ".join(sorted(conflicts))}')

    for path in (prefix/ENV_FILE.parent).glob('*.json'):
        if path.name != ENV_FILE.name:
            check_variables(path, json.loads(path.read_text()))
    state = metadata/'state'
    if state.is_file():
        data = json.loads(state.read_text())
        if not isinstance(data, dict):
            raise ValueError(f'Invalid Conda state file: {state}')
        check_variables(state, data.get('env_vars', {}))
    return missing


def install_isolation(prefix):
    missing = isolation_files(prefix)
    for path, content in missing.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            candidate = Path(tmp)/path.name
            candidate.write_bytes(content)
            candidate.chmod(0o644)
            try:
                os.link(candidate, path)
            except FileExistsError:
                # Another reconciliation may have completed while staging the file.
                isolation_files(prefix)
    return bool(missing)


def check_python_isolation(prefix):
    user_site = site.getusersitepackages()
    paths = [Path(path).resolve() for path in sys.path]
    if site.ENABLE_USER_SITE is not False or (user_site and Path(user_site).resolve() in paths):
        raise ValueError('User site-packages enabled in lab314')
    for path in paths:
        if not path.is_relative_to(prefix) and {'site-packages', 'dist-packages'}.intersection(path.parts):
            raise ValueError(f'External package directory in lab314: {path}')


def import_origins(spec):
    if spec is None:
        return []
    paths = list(spec.submodule_search_locations or ())
    if spec.origin not in (None, 'built-in', 'frozen'):
        paths.append(spec.origin)
    return paths


def managed_import(name, prefix):
    """Reject external import candidates and check the module loaded at runtime."""
    def checked(paths):
        origins = sorted({Path(path).resolve() for path in paths})
        if not origins or any(not path.is_relative_to(prefix) for path in origins):
            raise ValueError(f'{name} has missing or external import origin: {origins}')
        return origins

    checked(import_origins(find_spec(name)))
    module = importlib.import_module(name)
    paths = import_origins(module.__spec__) + list(getattr(module, '__path__', ()))
    if getattr(module, '__file__', None):
        paths.append(module.__file__)
    # OpenCV's package loader exposes the compiled module separately.
    if name == 'cv2' and getattr(module, '_native', None) is not None:
        paths.append(module._native.__file__)
    return module, checked(paths)


def probe_python_startup(root, prefix):
    """Exercise direct Python startup against a synthetic user site and Python path."""
    userbase = root/'userbase'
    shadow = root/'pythonpath'
    fake_home = root/'pythonhome'
    shadow.mkdir()
    fake_home.mkdir()
    (shadow/'lab314_external_probe.py').touch()
    (shadow/'h5py.py').write_text('raise RuntimeError("PYTHONPATH shadow executed")\n')
    version = f'python{sys.version_info.major}.{sys.version_info.minor}'
    usersite = userbase/'lib'/version/'site-packages'
    usersite.mkdir(parents=True)
    marker = root/'user-site-executed'
    (usersite/'lab314-probe.pth').write_text(f'import pathlib; pathlib.Path({str(marker)!r}).touch()\n')
    (usersite/'numpy.py').write_text('raise RuntimeError("user-site shadow executed")\n')
    env = dict(os.environ, PYTHONUSERBASE=str(userbase))
    for key in ('PYTHONNOUSERSITE', 'PYTHONPATH', 'PYTHONHOME'):
        env.pop(key, None)
    code = (
        'import sys; from pathlib import Path; '
        f'sys.path.insert(0, {str(Path(__file__).parent)!r}); '
        'from lab314_isolation import check_python_isolation, managed_import, find_spec; '
        f'prefix=Path({str(prefix)!r}); assert Path(sys.prefix).resolve()==prefix; '
        'check_python_isolation(prefix); '
        'assert find_spec("lab314_external_probe") is None; '
        'managed_import("numpy", prefix); managed_import("h5py", prefix)'
    )
    subprocess.run([sys.executable, '-B', '-c', code], env=env, cwd=root, check=True, timeout=60)
    env.update(PYTHONPATH=str(shadow), PYTHONHOME=str(fake_home))
    subprocess.run([sys.executable, '-EsB', '-c', code], env=env, cwd=root, check=True, timeout=60)
    if marker.exists():
        raise ValueError('A user-site .pth file executed during interpreter startup')
    print('PASS direct Python user-site isolation and -Es with inherited Python overrides', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('prefix', type=Path)
    args = parser.parse_args()
    try:
        install_isolation(args.prefix)
    except (OSError, ValueError) as error:
        sys.exit(f'lab314 isolation: {error}')
