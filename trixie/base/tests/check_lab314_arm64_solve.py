"""Reproduce the lab314 Conda-forge ARM64 solve and report HDF5 alternatives."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'install'))
from lab314_policy import conda_spec_name, native_conda_specs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--micromamba', default='micromamba')
    parser.add_argument('--cache-root', type=Path, help='reuse an explicitly selected Mamba root')
    parser.add_argument('--offline', action='store_true', help='use a populated repodata cache')
    args = parser.parse_args()
    full = native_conda_specs()
    hdf2 = [spec for spec in full if spec != 'hdf5'] + ['hdf5>=2,<3']
    cases = (
        ('full', full),
        ('full-hdf5-2', hdf2),
        ('hdf5-2-without-spyder', [spec for spec in hdf2 if conda_spec_name(spec) != 'spyder']),
        ('hdf5-2-without-opencv', [spec for spec in hdf2 if conda_spec_name(spec) != 'opencv']),
    )
    with tempfile.TemporaryDirectory(prefix='lab314-arm64-solve-') as tmp:
        root = Path(tmp)
        base = [args.micromamba, '--no-rc', '-r', args.cache_root or root/'mamba', 'create',
                '--platform', 'linux-aarch64', '--override-channels', '-c', 'conda-forge',
                '--strict-channel-priority', '--dry-run', '--json']
        if args.offline:
            base.append('--offline')
        for label, specs in cases:
            result = subprocess.run([*base, '-p', root/label, *specs], capture_output=True, text=True, timeout=600)
            plan = json.loads(result.stdout)
            if not plan.get('success'):
                if label == 'full' or not plan.get('solver_problems'):
                    raise ValueError(f'{label}: {result.stderr}\n{result.stdout}')
                print(label, 'UNSATISFIABLE:', *plan['solver_problems'], flush=True)
                for event in plan.get('log_history', []):
                    if 'incompatible' in event['message']:
                        print(event['message'], flush=True)
                continue
            records = {record['name']: record for record in plan['actions']['LINK']}
            if label == 'full' and (not records.keys() >= {'opencv', 'libopencv', 'spyder', 'hdf5',
                    'h5py', 'netcdf4', 'pyserial', 'structlog', 'python-gil'}
                    or not records['libopencv']['build_string'].startswith('qt6')
                    or any(record['subdir'] not in {'linux-aarch64', 'noarch'} for record in records.values())):
                raise ValueError('The full plan is missing required ARM64 packages or the OpenCV Qt6 build')
            print(label, 'SOLVED', len(records), 'packages', flush=True)
            for name in ('python', 'opencv', 'libopencv', 'qt6-main', 'ffmpeg', 'spyder', 'qt-webengine',
                         'hdf5', 'h5py', 'netcdf4', 'pyserial', 'structlog', 'zstd'):
                if record := records.get(name):
                    print(' ', name, record['version'], record['build_string'],
                          [dep for dep in record['depends'] if dep.startswith('hdf5 ')], flush=True)


if __name__ == '__main__':
    main()
