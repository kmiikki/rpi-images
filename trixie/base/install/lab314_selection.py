"""Scientific package roots and direct optional requests, shared with system Python."""
import json
from pathlib import Path
import re

CONFIG = Path(__file__).resolve().parents[1]/'config/lab314'


def policy():
    return json.loads((CONFIG/'requirements.json').read_text())


def opencv_specs():
    return [f"opencv[version='{policy()['native']['opencv_version']}',build='qt6*']"]


def native_conda_specs(with_spyder=True):
    config = policy()
    specs = [*config['conda'], *config['native']['conda'], *opencv_specs()]
    specs.extend(name.lower() for name in config['imports'] if name != 'opencv-python')
    if with_spyder:
        specs.append(config['native']['spyder'])
    return specs


def conda_spec_name(spec):
    return re.split(r'[\[<>=!]', spec, maxsplit=1)[0]


def optional_names(names):
    """Direct Conda requests only. Never accept channels, URLs or options here."""
    roots = {conda_spec_name(spec) for spec in native_conda_specs()}
    result = set()
    for name in names:
        if not isinstance(name, str) or not re.fullmatch(r'[a-z0-9][a-z0-9_.-]*', name):
            raise ValueError(f'Use a lowercase conda-forge package name: {name!r}')
        if name in roots:
            raise ValueError(f'{name} is a required scientific package, managed through Update or Repair.')
        result.add(name)
    return sorted(result)


def optional_spec(name):
    return "pytorch[build='cpu_*']" if name == 'pytorch' else name


def saved_packages(data):
    names = (data or {}).get('lab314_packages', [])
    if not isinstance(names, list):
        raise ValueError('Invalid saved Scientific Python package selection')
    return optional_names(names)


def check_cpu_plan(plan, prefix):
    links = {item['name']: item for item in plan.get('actions', {}).get('LINK', [])}
    for name in ('pytorch', 'libtorch'):
        record = links.get(name)
        if record is None:
            record = next((json.loads(p.read_text()) for p in (prefix/'conda-meta').glob(f'{name}-[0-9]*.json')), None)
        if record and (not (record.get('build_string') or record['build']).startswith('cpu_')
                       or (record.get('subdir') or record.get('platform')) != 'linux-aarch64'):
            raise ValueError(f'{name} must use a linux-aarch64 CPU build.')
    if any(n.startswith(('cuda-', 'libcublas', 'libcudnn', 'libcufft', 'libcusolver', 'libcusparse'))
           or n in ('cuda', 'cudatoolkit', 'cudnn', 'nccl') for n in links):
        raise ValueError('The CPU PyTorch plan contains CUDA dependencies.')


def missing_optional(prefix, names):
    missing=[]
    for name in names:
        if not any(json.loads(path.read_text()).get('name') == name
                   for path in (prefix/'conda-meta').glob(f'{name}-[0-9]*.json')):
            missing.append(name)
    if 'pytorch' in names and 'pytorch' not in missing:
        check_cpu_plan({},prefix)
    return missing
