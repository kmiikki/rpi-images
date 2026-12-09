"""Shared, small requirement/ownership helpers for lab314 lifecycle commands."""
import importlib.metadata as md
import json
import os
import sys
from pathlib import Path
import re
import subprocess
import tempfile
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name as canonical
from packaging.specifiers import SpecifierSet
from packaging.version import Version

sys.path.insert(0,str(Path(__file__).resolve().parent))
from lab314_selection import (CONFIG, check_cpu_plan, conda_spec_name, missing_optional, native_conda_specs,
                              opencv_specs, optional_names, optional_spec, policy, saved_packages)


def protect_graphics_versions(transaction):
    protected = {'opencv', 'libopencv', 'py-opencv', 'hdf5', 'spyder', 'qt6-main', 'pyqt', 'qt-main', 'qt-webengine'}
    before, after = transaction['UNLINK'], transaction['LINK']
    for name in sorted(protected & before.keys() & after.keys()):
        if Version(after[name][0]) < Version(before[name][0]):
            raise ValueError(f'{name} would downgrade from {before[name][0]} to {after[name][0]}; '
                             'review the affected packages in targeted maintenance.')


def reject_downgrades(transaction):
    for name,(old,_) in transaction['UNLINK'].items():
        if name in transaction['LINK']:
            new=transaction['LINK'][name][0]
            if new!=old and Version(new)<Version(old):
                raise ValueError(f'The plan would downgrade {name} from {old} to {new}.')


def native_layout(prefix):
    return any(path for name in ('opencv','py-opencv','spyder')
               for path in (Path(prefix)/'conda-meta').glob(f'{name}-[0-9]*.json'))


def prefix_distributions(prefix):
    root=prefix.resolve()
    return (dist for dist in md.distributions()
            if Path(dist.locate_file('')).resolve().is_relative_to(root))


def missing_scientific_defaults(prefix):
    """Find absent direct defaults. OpenCV has its own layout-specific installer."""
    installed={canonical(dist.metadata['Name']) for dist in prefix_distributions(prefix)}
    return [canonical(name) for name in policy()['imports']
            if name!='opencv-python' and canonical(name) not in installed]


def solved_spyder(plan):
    for record in plan.get('actions', {}).get('LINK', []):
        if record['name'] == 'spyder':
            version = Version(record['version'])
            if not (version.is_prerelease or version.is_devrelease):
                return record['version']
            raise ValueError(f'The conda-forge solve selected a non-stable Spyder version: {version}')
    raise ValueError('The conda-forge solve did not select a Spyder package')


def stable_spyder_versions(query):
    rows=query(['search','--override-channels','-c','conda-forge','--subdir','linux-aarch64','--json','spyder'])
    versions={Version(r['version']) for r in rows.get('spyder',[]) if r.get('subdir') in ('noarch','linux-aarch64')}
    stable=sorted((v for v in versions if not v.is_prerelease and not v.is_devrelease),reverse=True)
    if not stable:
        raise ValueError('Conda-forge returned no stable ARM64/noarch Spyder candidates. Check channel availability.')
    return stable


def prefer_stable_spyder(specs,solve,query,current):
    """Try released channel versions in order. Exact candidates live only in this solve."""
    candidates=stable_spyder_versions(query)
    requirement=Requirement(policy()['native']['spyder'])
    baseline=Version(current)
    roots=[s for s in specs if conda_spec_name(s)!='spyder']
    if candidates[0] not in requirement.specifier:
        print(f'Latest stable conda-forge Spyder {candidates[0]} is outside {requirement}.',flush=True)
    reasons=[]
    for version in candidates:
        if version < baseline or version not in requirement.specifier:
            continue
        try:
            result=solve([*roots,'spyder=='+str(version)])
            if result.get('success') is False:
                raise ValueError(str(result.get('message') or result))
        except (ValueError,subprocess.CalledProcessError) as error:
            detail=str(error)
            if isinstance(error,subprocess.CalledProcessError):
                detail=error.stdout or error.stderr or detail
            if not any(term in detail.lower() for term in ('unsatisfiable','incompatible','could not solve','packagesnotfound',
                                                           'would downgrade','ownership boundary','without replacement')):
                raise
            reasons.append(f'Spyder {version}: {detail.strip()}')
            print(reasons[-1],flush=True)
            continue
        solved=next((r['version'] for r in result.get('actions',{}).get('LINK',[]) if r['name']=='spyder'),current)
        if Version(solved)!=version:
            raise ValueError(f'Conda returned Spyder {solved} while resolving {version}. Review the plan.')
        print(f'Conda-forge latest stable: {candidates[0]}. Compatible Spyder: {version}.',flush=True)
        return result
    raise ValueError(f'No compatible stable Spyder at or above {current} satisfies {requirement}.\n'+'\n'.join(reasons))


def selected_ide(prefix):
    selected = prefix/'.lab314-ide.json'
    if selected.is_symlink():
        raise ValueError('Symlinked IDE selection refused')
    saved = json.loads(selected.read_text())['interpreter'] if selected.is_file() else None
    return os.environ.get('LAB314_SPYDER_PYTHON', saved)


def record_ide(prefix):
    exe = os.environ.get('LAB314_SPYDER_PYTHON')
    if not exe:
        return
    path = prefix/'.lab314-ide.json'
    selected_ide(prefix)
    data = json.dumps({'interpreter': exe})+'\n'
    if path.exists() and path.read_text() == data:
        return
    with tempfile.TemporaryDirectory(dir=prefix) as tmp:
        candidate = Path(tmp)/path.name
        candidate.write_text(data)
        candidate.chmod(0o644)
        candidate.replace(path)


def spyder_requirement(prefix=None):
    # Read the selected external IDE's metadata in its interpreter, never import it here.
    code = "import importlib.metadata as m,json; print(json.dumps(m.requires('spyder')))"
    prefix = Path(sys.prefix) if prefix is None else prefix
    exe = selected_ide(prefix) or policy()['spyder_python']
    if not Path(exe).is_absolute():raise ValueError('Select an absolute IDE interpreter')
    if any(Path(exe).resolve().is_relative_to(p) for p in (prefix, Path('/opt/lab314'), Path('/opt/rpi'))):
        raise ValueError('The IDE must be separate from scientific/hardware environments')
    result = subprocess.run([exe,'-IB','-c',code],capture_output=True,text=True)
    if result.returncode:
        raise ValueError('Selected Spyder IDE metadata unavailable: '+exe)
    for text in json.loads(result.stdout):
        req = Requirement(text)
        if canonical(req.name)=='spyder-kernels':
            return str(req)
    raise ValueError('Installed Spyder does not declare a spyder-kernels requirement')


def requirements():
    return [*policy()['imports'], spyder_requirement()]


def version_errors(versions, python, snapshot=False, native=False):
    config = json.loads((CONFIG/'packages.json').read_text()) if snapshot else policy()
    expected = '=='+config['python']
    errors=[]
    if not SpecifierSet(expected).contains(python):errors.append('Unsupported Python '+python+'; required '+expected)
    versions={canonical(k):v for k,v in versions.items()}
    if snapshot:
        specs=[k+'=='+v for k,v in config['packages'].items()]
    elif native:
        specs=list(config['imports'])
        # Conda OpenCV exports the opencv-python distribution metadata. Read
        # Spyder's actual kernel constraint from the installed IDE in this prefix.
        if 'spyder' in versions:
            kernel_specs = [text for text in md.requires('spyder') or []
                            if canonical(Requirement(text).name)=='spyder-kernels']
            if not kernel_specs:errors.append('Integrated Spyder does not declare a kernel requirement')
            if Version(versions['spyder']).is_prerelease:errors.append('Integrated Spyder must be a stable release')
            specs.extend(kernel_specs)
        elif selected_ide(Path(sys.prefix)):
            specs.append(spyder_requirement())
    else:
        specs=requirements()
    for text in specs:
        req=Requirement(text);found=versions.get(canonical(req.name))
        if found is None or not req.specifier.contains(found,prereleases=True):
            errors.append(str(req)+': installed '+str(found))
    if not snapshot:
        for name in ('opencv-python-headless','opencv-contrib-python','opencv-contrib-python-headless'):
            if name not in versions:continue
            # Conda-forge's Qt build publishes same-version headless metadata
            # to satisfy dependency declarations; it ships only one cv2 module.
            if native and name=='opencv-python-headless' and versions[name]==versions.get('opencv-python'):continue
            errors.append('Conflicting OpenCV distribution: '+name)
    return errors


def ownership(prefix):
    """Conda records take precedence over INSTALLER labels, including file overlap."""
    conda={};owned=set()
    for f in (prefix/'conda-meta').glob('*.json'):
        record=json.loads(f.read_text());conda[record['name']]=record['version']
        owned.update(str((prefix/n).resolve()) for n in record.get('files',[]))
    pip={};frozen={}
    for dist in prefix_distributions(prefix):
        name=canonical(dist.metadata['Name'])
        overlap=any(str(Path(dist.locate_file(f)).resolve()) in owned for f in dist.files or [])
        if name in {canonical(n) for n in conda} or overlap:frozen[name]=dist.version
        elif (dist.read_text('INSTALLER') or '').strip()=='pip':pip[name]=dist.version
    return conda,pip,frozen


def check_removal(prefix, names):
    """Conda removal cannot see PyPI distribution aliases or wheel requirements."""
    aliases = {canonical(n) for n in names}
    for path in (prefix/'conda-meta').glob('*.json'):
        record = json.loads(path.read_text())
        if record['name'] not in names:
            if any(re.split(r'[\s<>=!\[]', dep, maxsplit=1)[0] in names for dep in record.get('depends', [])):
                raise ValueError(f"{record['name']} depends on a selected package. Keep it installed or forget the request.")
            continue
        for relative in record.get('files', []):
            file = Path(relative)
            if file.name == 'METADATA' and file.parent.name.endswith('.dist-info'):
                aliases.add(canonical(file.parent.name.removesuffix('.dist-info').rsplit('-',1)[0]))
    for dist in prefix_distributions(prefix):
        if canonical(dist.metadata['Name']) in aliases:
            continue
        for text in dist.requires or []:
            req = Requirement(text)
            if canonical(req.name) not in aliases:
                continue
            owner=dist.metadata['Name']
            if not req.marker or req.marker.evaluate({'extra':''}):
                raise ValueError(f"{owner} declares {req}. Keep the dependency or forget the request.")
            extras=dist.metadata.get_all('Provides-Extra', [])
            if any(req.marker.evaluate({'extra':extra}) for extra in extras):
                raise ValueError(f"{owner} can require {req} via an extra. Its active extras are unrecorded; "
                                 "forget the direct request to retain the installed dependency.")


if __name__=='__main__':
    if sys.argv[1:3] in (['--conda-specs','integrated'], ['--conda-specs','none']):
        print('\n'.join([*(optional_spec(n) for n in optional_names(sys.argv[3:])),
                          *native_conda_specs(sys.argv[2]=='integrated')]))
    elif sys.argv[1:2] == ['--check-removal']:
        try:check_removal(Path(sys.prefix),set(optional_names(sys.argv[2:])))
        except ValueError as error:sys.exit(f'ERROR: {error}')
    elif sys.argv[1:2] == ['--check-requests']:
        if missing:=missing_optional(Path(sys.prefix),optional_names(sys.argv[2:])):
            sys.exit('Missing requested Conda packages: '+', '.join(missing))
    elif sys.argv[1:] == ['--solved-spyder']:
        try:print(solved_spyder(json.load(sys.stdin)))
        except ValueError as error:sys.exit(f'ERROR: {error}')
    else:
        print('\n'.join(requirements()))
