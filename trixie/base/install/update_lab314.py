"""Plan explicit lab314 updates; apply only on request, preserving package ownership.

Run with the target environment's Python. Updates are NOT transactional.
Stop its consumers and take an external prefix backup before --apply.
"""
import argparse
import hashlib
import importlib.metadata as md
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit
sys.path.insert(0,str(Path(__file__).resolve().parent))
from packaging.version import InvalidVersion, Version
from lab314_isolation import install_isolation, isolation_files
from lab314_policy import (Requirement, canonical, conda_spec_name, missing_scientific_defaults, native_conda_specs,
                           opencv_specs, ownership, policy, record_ide, requirements, selected_ide,
                           solved_spyder, spyder_requirement, protect_graphics_versions,
                           optional_names, optional_spec, prefix_distributions, check_cpu_plan, missing_optional,
                           prefer_stable_spyder, reject_downgrades)

CONDA='/opt/conda/bin/conda'


def solver_json(command,env):
    try:
        output=subprocess.check_output(command,text=True,stderr=subprocess.PIPE,env=env)
    except subprocess.CalledProcessError as error:
        reason=(error.stdout or error.stderr or '').strip()
        try:
            reason=json.loads(reason).get('message') or reason
        except (ValueError,AttributeError):
            pass
        raise ValueError('Conda rejected the request:\n'+reason) from error
    data=json.loads(output)
    if data.get('success') is False:
        raise ValueError('Conda rejected the request: '+str(data.get('message') or data))
    return data


def pip_plan_args(python, targets, constraints, report, no_deps=False, initialize=False, repair=False):
    config=policy()
    args=[python,'-IB','-m','pip','install','--dry-run','--report',str(report),
          '--only-binary=:all:','--index-url',config['pip_index'],
          '--extra-index-url',config['pip_extra_index'],'--constraint',str(constraints)]
    if not initialize:args+=['--upgrade','--upgrade-strategy','only-if-needed']
    if repair:args.append('--force-reinstall')
    if no_deps:args+=['--no-deps']
    return args+targets


def validate_pip_plan(report, conda, frozen, specs=None):
    planned=[]
    if specs is None:specs=requirements()
    for item in report.get('install',[]):
        name=canonical(item['metadata']['name']);version=item['metadata']['version']
        if name in {canonical(n) for n in conda} or name in frozen:raise ValueError('pip plan would replace Conda-owned '+name)
        for text in specs:
            req=Requirement(text)
            if canonical(req.name)==name and not req.specifier.contains(version,prereleases=True):
                raise ValueError('pip plan violates compatibility: '+str(req))
        planned.append(name+'=='+version)
    return planned


def pip_additions(report, installed, requested):
    """Use only the exact, hashed wheels selected by the add-only solve."""
    wheel_hosts = {'files.pythonhosted.org', 'www.piwheels.org', 'archive1.piwheels.org'}
    found = set()
    wheels = []
    for item in report.get('install', []):
        name = canonical(item['metadata']['name'])
        if name in installed or name in found:
            raise ValueError('Adding missing defaults would replace an installed package: '+name)
        download = item['download_info']
        url = urlsplit(download['url'])
        digest = download.get('archive_info', {}).get('hashes', {}).get('sha256', '')
        if (url.scheme != 'https' or url.netloc not in wheel_hosts or not url.path.endswith('.whl')
                or url.fragment or not re.fullmatch(r'[0-9a-f]{64}', digest)):
            raise ValueError('Missing approved wheel URL or SHA-256 in pip plan: '+name)
        found.add(name)
        wheels.append(f"{name} @ {download['url']} --hash=sha256:{digest}")
    if missing := set(requested)-found:
        raise ValueError('pip plan does not add the required packages: '+', '.join(sorted(missing)))
    return wheels


def validate_conda_plan(plan, conda, pip):
    actions=plan.get('actions',{})
    linked={i['name'] for i in actions.get('LINK',[])}
    if any(i['name'] not in linked for i in actions.get('UNLINK',[])):
        raise ValueError('Conda plan removes a package without replacement')
    for action in ('LINK','UNLINK'):
        for item in actions.get(action,[]):
            name=item['name']
            # Names catch direct conflicts; archive file inspection catches aliases.
            if canonical(name) in pip:
                raise ValueError('Conda plan crosses ownership boundary: '+name+'; review in an isolated clone')
            if name in ('python','libpython') and not item['version'].startswith('3.14.'):
                raise ValueError('Conda plan changes Python series')


def conda_transaction(plan):
    actions = plan.get('actions',{})
    return {
        action: {item['name']: (item['version'],item.get('build_string') or item['build'])
                 for item in actions.get(action,[])}
        for action in ('UNLINK','LINK')
    }


def record_before(directory, prefix, env, conda, pip, frozen):
    directory.mkdir(mode=0o700)
    (directory/'before.json').write_text(json.dumps(dict(conda=conda,pip=pip,frozen=frozen),indent=2))
    explicit = subprocess.check_output([CONDA,'list','--explicit','-p',str(prefix)],text=True,env=env)
    (directory/'conda-explicit.txt').write_text(explicit)
    freeze = subprocess.check_output([sys.executable,'-IB','-m','pip','freeze','--all'],text=True)
    (directory/'pip-freeze.txt').write_text(freeze)


def limit_conda_reinstalls(plan, requested):
    """Remove unchanged builds selected only to constrain the repair solve."""
    actions = plan.get('actions', {})
    transaction = conda_transaction(plan)
    before, after = transaction['UNLINK'], transaction['LINK']
    unchanged = {name for name in before.keys()-requested if before[name]==after.get(name)}
    for event in ('UNLINK', 'LINK', 'FETCH'):
        if event in actions:
            actions[event] = [item for item in actions[event] if item['name'] not in unchanged]


def validate_additions(plan, installed, requested):
    actions=plan.get('actions',{})
    additions={canonical(item['name']) for item in actions.get('LINK',[])}
    if actions.get('UNLINK') or additions.intersection(canonical(name) for name in installed):
        raise ValueError('Adding missing packages would replace installed packages. Review through --manage.')
    if missing:=set(requested)-additions:
        raise ValueError('Conda plan does not add the required packages: '+', '.join(sorted(missing)))


def validate_optional_changes(transaction, selecting, installed):
    before, after = transaction['UNLINK'], transaction['LINK']
    for name in before:
        if name not in after:
            raise ValueError(f'Optional package plan would remove {name} without replacement.')
    reject_downgrades(transaction)
    if not selecting <= installed.keys() | after.keys():
        raise ValueError('Conda did not resolve every requested optional package.')


def conda_plan_token(transaction):
    data = json.dumps(transaction,sort_keys=True).encode()
    return hashlib.sha256(data).hexdigest()


def verify_conda_links(prefix,links):
    for package in links:
        identity=(package['name'],package['version'],package.get('build_string') or package['build'])
        record=prefix/'conda-meta'/('-'.join(identity)+'.json')
        if record.is_symlink() or not record.is_file():
            raise ValueError(f'Missing reviewed Conda build after installation: {identity}')
        data=json.loads(record.read_text())
        if (data.get('name'),data.get('version'),data.get('build'))!=identity:
            raise ValueError(f'Installed Conda record differs from reviewed build: {identity}')


def report_conda_transaction(transaction):
    before, after = transaction['UNLINK'], transaction['LINK']
    print('Reviewed Conda transaction',flush=True)
    for name in sorted(before.keys() | after.keys()):
        old, new = before.get(name), after.get(name)
        if old is None:
            operation = 'install'
        elif new is None:
            operation = 'remove'
        else:
            operation = 'replace build'
            try:
                if Version(old[0]) > Version(new[0]):
                    operation = 'downgrade'
                elif Version(old[0]) < Version(new[0]):
                    operation = 'upgrade'
            except InvalidVersion:
                pass
        print(f"{operation:14} {name}: {' '.join(old) if old else 'absent'} -> {' '.join(new) if new else 'absent'}",
              flush=True)
    if not before and not after:
        print('No package changes.',flush=True)


def opencv_migration_targets(targets, conda):
    requested = [item for item in targets if item.split('=',1)[0]!='opencv']
    selected = [*opencv_specs(),'h5py','netcdf4']
    if 'spyder' in conda:
        selected.extend([policy()['native']['spyder'],'spyder-kernels'])
    return [*requested,*selected]


def reverse_constraints(targets):
    """Protect installed dependents without freezing unrelated package versions.

The selected packages' existing forward dependency closure may move. Other
installed packages contribute their declared compatibility ranges, not exact
installed versions. A deliberate --all removes these pip-side restrictions.
"""
    installed={canonical(d.metadata['Name']):d for d in md.distributions()}
    active={}
    for name,dist in installed.items():
        active[name]=[Requirement(s) for s in dist.requires or []
                      if not Requirement(s).marker or Requirement(s).marker.evaluate({'extra':''})]
    movable={canonical(Requirement(s).name) for s in targets}
    previous=set()
    while previous!=movable:
        previous=set(movable)
        movable.update(canonical(q.name) for name in previous for q in active.get(name,[]))
    result=[]
    for name,reqs in active.items():
        if name not in movable:
            for req in reqs:
                if req.url:raise ValueError('Installed dependent uses a URL requirement; review separately: '+name)
                result.append(req.name+str(req.specifier))
    return result


def check_conda_files(cache, links, prefix, pip):
    owned=set()
    for dist in md.distributions():
        if canonical(dist.metadata['Name']) in pip:
            owned.update(str(Path(dist.locate_file(f)).resolve()) for f in dist.files or [])
    for item in links:
        directory=cache/(item['name']+'-'+item['version']+'-'+item['build_string'])
        paths=directory/'info/paths.json'
        if paths.is_file():names=[p['_path'] for p in json.loads(paths.read_text())['paths']]
        elif (directory/'info/files').is_file():names=(directory/'info/files').read_text().splitlines()
        else:raise ValueError('Missing downloaded Conda file manifest for '+item['name'])
        for name in names:
            if name.startswith('site-packages/'):name='lib/python3.14/'+name
            elif name.startswith('python-scripts/'):name='bin/'+name[len('python-scripts/'):]
            if str((prefix/name).resolve()) in owned:
                raise ValueError('Conda package would overwrite pip-owned file: '+name)


def maintain_ide(args):
    """Manage a wholly Conda-owned IDE prefix, independently of lab314."""
    prefix=args.ide_prefix
    protected=[Path('/opt/lab314'),Path('/opt/rpi'),Path('/opt/conda'),Path('/opt/sci')]
    if not prefix.is_absolute() or prefix!=prefix.resolve() or any(prefix.is_relative_to(p) or p.is_relative_to(prefix) for p in protected):
        raise ValueError('Choose a canonical IDE prefix outside existing production prefixes')
    if args.no_deps:raise ValueError('--no-deps does not apply to IDE management')
    existing=prefix.exists()
    if existing:
        if not (prefix/'conda-meta').is_dir() or not (prefix/'bin/python').is_file():
            raise ValueError('Existing IDE prefix is not a managed Conda environment')
        code="import sys,json;from pathlib import Path;sys.path.insert(0,sys.argv[1]);from lab314_policy import ownership;print(json.dumps(ownership(Path(sys.prefix))))"
        state=json.loads(subprocess.check_output([str(prefix/'bin/python'),'-IB','-c',code,str(Path(__file__).parent)],text=True))
        if state[1]:raise ValueError('IDE has pip-owned packages; review ownership separately before Conda updates')
    if args.apply and (not args.record_dir or args.record_dir.exists() or args.record_dir.is_symlink() or args.record_dir.resolve().is_relative_to(prefix) or any(args.record_dir.resolve().is_relative_to(p) for p in protected)):
        raise ValueError('--apply requires a new external record directory')
    base=[CONDA,'install' if existing else 'create','-p',str(prefix),'--override-channels','-c','conda-forge','--json']
    base+=['--update-specs'] if existing else ['--no-default-packages']
    with tempfile.TemporaryDirectory(prefix='spyder-ide-plan-') as tmp:
        env=dict(os.environ,CONDA_PKGS_DIRS=str(Path(tmp)/'cache'))
        print(f'Resolving the Spyder environment at {prefix} ...',flush=True)
        plan=json.loads(subprocess.check_output(base+['--dry-run','spyder'],env=env,text=True))
        if plan.get('success') is False:raise ValueError('IDE solver rejected request: '+str(plan))
        report_conda_transaction(conda_transaction(plan))
        if not args.apply:
            print('PLAN ONLY: IDE and scientific environments unchanged');return
        args.record_dir.mkdir(mode=0o700)
        (args.record_dir/'ide-plan.json').write_text(json.dumps(plan,indent=2))
        if existing:
            (args.record_dir/'ide-before-explicit.txt').write_text(subprocess.check_output([CONDA,'list','--explicit','-p',str(prefix)],text=True,env=env))
        links=plan.get('actions',{}).get('LINK',[])
        linked={i['name'] for i in links}
        if any(i['name'] not in linked for i in plan.get('actions',{}).get('UNLINK',[])):
            raise ValueError('IDE plan removes a package without replacement')
        exact=[i['name']+'='+i['version']+'='+i['build_string'] for i in links]
        if exact:subprocess.run(base+['-y','--no-deps',*exact],env=env,check=True)
        result=subprocess.check_output([str(prefix/'bin/python'),'-IB','-c',
            "import spyder,importlib.metadata as m,json;print(json.dumps({'version':m.version('spyder'),'requires':m.requires('spyder')}))"],text=True)
        (args.record_dir/'ide-after.json').write_text(result)
        print('IDE verified. Launch directly:',prefix/'bin/spyder')
        print('Select LAB314_SPYDER_PYTHON='+str(prefix/'bin/python')+' for lab314 kernel maintenance.')
        print('APT Spyder retained. No lab314 packages changed; no automatic rollback.')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prefix',type=Path,default=Path('/opt/lab314'))
    select=parser.add_mutually_exclusive_group(required=True)
    select.add_argument('--package',action='append',help='installed package requirement, repeat for a selected set')
    select.add_argument('--ide-prefix',type=Path,help='plan/create/update a separate Conda Spyder IDE, at an administrator-selected path')
    select.add_argument('--all',action='store_true',help='explicitly update the whole environment')
    select.add_argument('--initialize',action='store_true',help='installer-only: populate a new Conda prefix')
    select.add_argument('--add-spyder',action='store_true',help='add stable integrated Spyder to native lab314 without replacing packages')
    select.add_argument('--add-defaults',action='store_true',help='add missing scientific manifest defaults without replacing packages')
    select.add_argument('--list-packages', action='store_true', help='show installed package versions and owners')
    parser.add_argument('--requested', action='append', default=[], help='saved direct optional Conda request')
    parser.add_argument('--select-mode', choices=('add','update','repair'), help='maintain optional native packages')
    parser.add_argument('--apply',action='store_true')
    parser.add_argument('--record-dir',type=Path,help='new external directory for before-state and plans; required with --apply')
    parser.add_argument('--no-deps',action='store_true',help='pip only: update selected packages without dependency changes')
    parser.add_argument('--allow-legacy-wheels',action='store_true',
                        help='explicitly authorize a reviewed legacy wheel maintenance plan')
    parser.add_argument('--repair',action='store_true',help='reinstall named packages without recreating the environment')
    parser.add_argument('--approved-conda-plan',help='fingerprint from a reviewed OpenCV transaction')
    args=parser.parse_args();prefix=args.prefix
    if args.repair and not args.package:
        raise ValueError('--repair requires at least one --package')
    if args.add_defaults and args.no_deps:
        raise ValueError('--add-defaults requires dependency resolution')
    if args.ide_prefix:
        maintain_ide(args);return
    if prefix!=prefix.resolve() or prefix.resolve()!=Path(sys.prefix).resolve() or prefix in (Path('/opt/rpi'),Path('/opt/conda'),Path('/usr'),Path('/')):
        raise ValueError('Run with the selected lab314 Python; hardware/base/system prefixes are forbidden')
    if platform.python_version().split('.')[:2]!=['3','14']:raise ValueError('Python 3.14 is required')
    if args.apply and (not args.record_dir or args.record_dir.exists() or args.record_dir.is_symlink() or args.record_dir.resolve().is_relative_to(prefix)):
        raise ValueError('--apply requires a new record directory outside the target prefix')
    isolation_files(prefix)
    requested = set(optional_names(args.requested))
    if args.select_mode and not args.package:
        raise ValueError('Optional package maintenance requires --package NAME')
    if args.select_mode and args.apply and os.geteuid() != 0:
        raise ValueError('Administrator rights are required to change shared optional packages.')
    defaults=missing_scientific_defaults(prefix) if args.add_defaults else []
    if requested and args.add_defaults:
        defaults.extend(missing_optional(prefix,sorted(requested)))
    if args.add_defaults and not defaults:
        if args.apply:
            install_isolation(prefix)
        print('KEEP Scientific Python package defaults: all present.')
        return
    add_only=args.add_spyder or args.add_defaults
    conda,pip,frozen=ownership(prefix)
    if not conda:raise ValueError('Missing Conda ownership records')
    if args.list_packages:
        for owner, packages in (('conda', conda), ('pip', pip)):
            for name, version in sorted(packages.items()):
                print(f'{owner:6} {name:36} {version}' + ('  requested' if name in requested else ''))
        for name in sorted(requested - conda.keys()):
            print(f'MISSING requested {name}')
        return
    selection=prefix/'.lab314-ide.json'
    if selection.is_symlink():raise ValueError('Symlinked IDE selection refused')
    if selection.exists() and set(json.loads(selection.read_text()))!={'interpreter'}:
        raise ValueError('Unexpected existing IDE selection file')
    native=bool({'opencv','py-opencv','spyder'} & conda.keys())
    if requested:
        if not native:
            raise ValueError('Optional conda-forge packages require native Conda Scientific Python.')
        distributions = {canonical(d.metadata['Name']) for d in prefix_distributions(prefix)}
        for name in requested:
            alias = canonical('torch' if name == 'pytorch' else name)
            if name not in conda and (canonical(name) in distributions or alias in distributions):
                raise ValueError(f'{name} overlaps an existing distribution. Preserve its current package owner.')
    selecting = {name.lower() for name in args.package} if args.select_mode else set()
    if selecting and (not selecting & requested or
                      any(not re.fullmatch(r'[a-z0-9][a-z0-9_.-]*',n) for n in selecting) or
                      args.select_mode=='add' and selecting - requested):
        raise ValueError('Select direct optional requests by package name.')
    if selecting-requested-conda.keys():
        raise ValueError('Use --action add for new Conda requests; maintain pip packages through their owner.')
    inherited_defaults = set(missing_scientific_defaults(prefix)) if selecting else set()
    if damaged:=inherited_defaults & conda.keys():
        raise ValueError('Installed Conda packages are missing their Python metadata. Repair these first: '+
                         ', '.join(sorted(damaged)))
    if args.add_spyder and (not native or 'spyder' in conda or 'spyder' in pip or 'spyder' in frozen):
        raise ValueError('Adding Spyder requires native lab314 without an existing Spyder package')
    if 'spyder' in conda and 'LAB314_SPYDER_PYTHON' in os.environ:
        raise ValueError('The integrated Conda environment maintains its own Spyder kernel; use the external IDE independently.')
    specs=[] if native else requirements()
    kernel_spec = spyder_requirement() if native and 'spyder' not in conda and selected_ide(prefix) else None
    declared={canonical(name) for name in policy()['imports']}
    # Keep maintenance of installed legacy wheels. New data defaults use
    # Conda even in a mixed prefix; legacy recovery retains its explicit opt-in.
    conda_data_defaults = {'h5py', 'structlog', 'pyserial'}
    if args.add_defaults:
        targets=defaults
        print('Missing Scientific Python defaults: '+', '.join(defaults),flush=True)
    elif args.add_spyder:
        targets=[policy()['native']['spyder']]
    elif args.initialize:
        if not args.allow_legacy_wheels:
            raise ValueError('Legacy wheel initialization requires --allow-legacy-wheels')
        if pip:raise ValueError('--initialize requires a new prefix without pip-owned distributions')
        targets=[str(Requirement(s)) for s in specs if canonical(Requirement(s).name) not in conda and canonical(Requirement(s).name) not in frozen]
    elif args.all:
        targets=list(conda)+list(pip)+specs
        if native:
            targets.extend(missing_scientific_defaults(prefix))
            targets.extend(sorted(requested - conda.keys()))
    else:
        targets=[*args.package,*sorted(inherited_defaults-set(args.package))]
        if inherited_defaults:
            print('Missing required scientific packages included in the plan: '+', '.join(sorted(inherited_defaults)), flush=True)
    ctargets=[];ptargets=[]
    for text in targets:
        match=re.fullmatch(r'([A-Za-z0-9_][A-Za-z0-9_.-]*)([<>=!0-9A-Za-z.*,+-]*)',text)
        if not match:raise ValueError('Use a simple package name/version requirement')
        if text in requested:
            ctargets.append(optional_spec(text))
            continue
        name=canonical(match[1]);cname=next((n for n in conda if canonical(n)==name),None)
        if cname:
            ctargets.append(cname+match[2]);continue
        if native and (add_only or name in inherited_defaults):
            ctargets.append(text);continue
        if (native and (args.all or args.repair) and name in {'spyder','opencv',*(declared-{'opencv-python'})}
                and name not in pip and name not in frozen):
            ctargets.append(name+match[2]);continue
        req=Requirement(text)
        if name in frozen:raise ValueError('Use the owning Conda package name for '+name)
        if (not native and name in declared-{'opencv-python'} and name not in pip
                and (args.add_defaults or args.all or args.repair or name in conda_data_defaults)
                and (name in conda_data_defaults or not args.allow_legacy_wheels) and not args.initialize):
            ctargets.append(name+match[2]);continue
        if name in pip or args.initialize or (not native and (add_only or args.all or args.repair) and name in declared):
            ptargets.append(str(req))
        else:raise ValueError('Unknown ownership: '+name)
    if ctargets and args.no_deps:raise ValueError('--no-deps is only supported for pip updates')
    if ptargets and args.apply and not args.allow_legacy_wheels:
        raise ValueError('Applying pip package maintenance requires --allow-legacy-wheels after reviewing its plan')
    if args.add_defaults:
        conda_defaults = {conda_spec_name(spec) for spec in ctargets}
        wheel_defaults = set(defaults) - conda_defaults
    repair_targets = {conda_spec_name(item) for item in ctargets} if args.repair else set()
    integrated_update = (native and 'spyder' in conda and
                         (args.all or args.package and not args.repair and args.select_mode!='add'))
    opencv_upgrade = native and args.package and any(item=='opencv' for item in ctargets)
    if opencv_upgrade:
        ctargets = opencv_migration_targets(ctargets,conda)
    if integrated_update:
        ctargets=[t for t in ctargets if conda_spec_name(t) not in ('spyder','spyder-kernels')]
        ctargets.extend([policy()['native']['spyder'],'spyder-kernels'])
    with tempfile.TemporaryDirectory(prefix='lab314-update-') as tmp:
        work=Path(tmp);constraints=work/'constraints.txt';report=work/'pip-plan.json'
        conda_env=dict(os.environ,CONDA_PKGS_DIRS=str(work/'conda-cache'))
        if add_only or selecting or integrated_update:
            conda_env['CONDA_PATH_CONFLICT']='prevent'
        recorded = False
        if ctargets:
            base=[CONDA,'install','-p',str(prefix),'--override-channels','-c','conda-forge','--json']
            if args.all:
                base.append('--update-all')
            elif args.select_mode=='update' or integrated_update:
                base.append('--update-specs')
            elif not opencv_upgrade and not selecting:
                base.append('--freeze-installed')
            if args.repair:base.append('--force-reinstall')
            constraints_for_conda = ['python=3.14']
            if 'pytorch' in requested and optional_spec('pytorch') not in ctargets:
                constraints_for_conda.append(optional_spec('pytorch'))
            if native:
                constraints_for_conda.append('python-gil')
                if args.all:
                    # The policy requests variants, selecting HDF5 via ABI dependencies.
                    roots = native_conda_specs(with_spyder='spyder' in conda)
                    names = {conda_spec_name(spec) for spec in roots}
                    ctargets = [spec for spec in ctargets if spec not in names] + roots
                    if conda.get('opencv','').startswith('5.1.'):
                        ctargets=[spec for spec in ctargets if conda_spec_name(spec)!='opencv']
                        constraints_for_conda.append(f"opencv[version='=={conda['opencv']}',build='qt6*']")
                elif (selecting or integrated_update) and not opencv_upgrade and 'opencv' in conda:
                    constraints_for_conda.append(f"opencv[version='=={conda['opencv']}',build='qt6*']")
                elif not opencv_upgrade:
                    constraints_for_conda.append('opencv=*=qt6*')
                if kernel_spec:
                    ctargets = [spec for spec in ctargets if spec != 'spyder-kernels']
                    constraints_for_conda.append(kernel_spec)
            ide_packages={'spyder','spyder-base'}
            if native and any(conda_spec_name(t) in ide_packages for t in ctargets):
                # The unified installer owns the desktop launcher. Conda otherwise
                # registers Menu/spyder-menu.json both as a file and as a shortcut.
                base.append('--no-shortcuts')
            print('Resolving Scientific Python dependencies with conda-forge ...', flush=True)
            def solve(specs):
                result=solver_json([*base,'--dry-run',*specs],conda_env)
                if integrated_update:
                    validate_conda_plan(result,conda,pip)
                    if not opencv_upgrade or selecting:
                        reject_downgrades(conda_transaction(result))
                return result
            roots=ctargets+constraints_for_conda
            if integrated_update:
                plan=prefer_stable_spyder(roots,solve,lambda argv:solver_json([CONDA,*argv],conda_env),conda['spyder'])
            else:
                plan=solve(roots)
            if args.all and native and 'spyder' not in conda and any(i['name']=='spyder' for i in plan.get('actions',{}).get('LINK',[])):
                raise ValueError('Update would add Spyder to a prefix without an integrated IDE.')
            if args.repair or selecting:
                limit_conda_reinstalls(plan, repair_targets)
            validate_conda_plan(plan,conda,pip)
            if args.all and (missing:=requested-(conda.keys()|conda_transaction(plan)['LINK'].keys())):
                raise ValueError('Conda omitted requested packages: '+', '.join(sorted(missing)))
            if native and not opencv_upgrade:
                protect_graphics_versions(conda_transaction(plan))
            if selecting:
                validate_optional_changes(conda_transaction(plan),selecting,conda)
                if missing:=inherited_defaults-conda_transaction(plan)['LINK'].keys():
                    raise ValueError('Conda omitted missing scientific defaults: '+', '.join(sorted(missing)))
            if 'pytorch' in requested:
                check_cpu_plan(plan,prefix)
            if add_only:
                validate_additions(plan,conda.keys() | pip.keys() | frozen.keys(),
                                   ['spyder'] if args.add_spyder else conda_defaults)
            if native and any(i['name']=='spyder' for i in plan.get('actions',{}).get('LINK',[])):
                solved_spyder(plan)
            transaction = conda_transaction(plan)
            report_conda_transaction(transaction)
            if opencv_upgrade or selecting or integrated_update:
                token = conda_plan_token([str(prefix), sorted(requested), transaction] if selecting else transaction)
                print('CONDA PLAN TOKEN '+token,flush=True)
                if args.apply and (opencv_upgrade or selecting or args.approved_conda_plan) and token!=args.approved_conda_plan:
                    subject='optional package' if selecting else 'OpenCV' if opencv_upgrade else 'integrated Spyder'
                    raise ValueError(f'Review this {subject} transaction and repeat the lifecycle update.')
            links=plan.get('actions',{}).get('LINK',[])
            if args.apply and links:
                record_before(args.record_dir,prefix,conda_env,conda,pip,frozen)
                recorded = True
                (args.record_dir/'conda-plan.json').write_text(json.dumps(plan,indent=2))
                # Download into a temporary cache; use the reviewed versions and
                # --no-deps to prevent a different dependency solve at apply time.
                exact=[str(i['name'])+'='+i['version']+'='+i['build_string'] for i in links]
                apply=[CONDA,'install','-y','-p',str(prefix),'--no-deps','--override-channels','-c','conda-forge',*exact]
                if native and any(i['name'] in ide_packages for i in links):
                    apply.append('--no-shortcuts')
                if args.repair:apply.append('--force-reinstall')
                print(f'Downloading {len(links)} reviewed scientific packages ...',flush=True)
                subprocess.run(apply+['--download-only'],env=conda_env,check=True)
                check_conda_files(work/'conda-cache',links,prefix,pip)
                if add_only or selecting or integrated_update:
                    exact_plan=json.loads(subprocess.check_output(apply+['--dry-run','--offline','--json'],
                                                                  env=conda_env,text=True))
                    if (exact_plan.get('success') is False or
                            conda_transaction(exact_plan)!=conda_transaction(plan)):
                        raise ValueError('Offline Conda transaction differs from the reviewed plan')
                print('Installing the reviewed scientific packages ...',flush=True)
                subprocess.run(apply+['--offline'],env=conda_env,check=True)
                if selecting or integrated_update:
                    verify_conda_links(prefix,links)
                # Re-inventory after Conda: never freeze stale ownership/version data.
                conda,pip,frozen=ownership(prefix)
        if ptargets:
            env=dict(os.environ,PIP_NO_CACHE_DIR='1',TMPDIR=str(work))
            installed = {canonical(d.metadata['Name']):d.version for d in md.distributions()} if args.add_defaults else frozen
            constraints.write_text('\n'.join(specs+reverse_constraints(ptargets)+[n+'=='+v for n,v in installed.items()])+'\n')
            subprocess.run(pip_plan_args(sys.executable,ptargets,constraints,report,args.no_deps,
                                         args.initialize or args.add_defaults,args.repair),env=env,check=True)
            plan=json.loads(report.read_text());exact=validate_pip_plan(plan,conda,frozen,specs)
            if args.add_defaults:
                wheels=pip_additions(plan,installed,wheel_defaults)
            print('PIP PLAN',exact,flush=True)
            if args.apply and exact:
                if not recorded:
                    record_before(args.record_dir,prefix,conda_env,conda,pip,frozen)
                    recorded = True
                (args.record_dir/'pip-plan.json').write_text(json.dumps(plan,indent=2))
                if args.add_defaults:
                    wheel_file=work/'approved-wheels.txt'
                    wheel_file.write_text('\n'.join(wheels)+'\n')
                    subprocess.run([sys.executable,'-IB','-m','pip','install','--no-deps','--only-binary=:all:',
                                    '--no-index','--require-hashes','-r',str(wheel_file)],env=env,check=True)
                else:
                    config=policy()
                    subprocess.run([sys.executable,'-IB','-m','pip','install','--no-deps','--only-binary=:all:',
                                    '--index-url',config['pip_index'],'--extra-index-url',config['pip_extra_index'],
                                    *(['--force-reinstall'] if args.repair else []),*exact],env=env,check=True)
        if args.apply and not args.initialize and not native and not args.add_defaults:
            fonts=prefix/'lib/python3.14/site-packages/cv2/qt/fonts'
            fonts.mkdir(parents=True,exist_ok=True)
            for name in ('DejaVuSans.ttf','DejaVuSans-Bold.ttf'):
                target=fonts/name
                if not target.exists() and not target.is_symlink():
                    source=Path('/usr/share/fonts/truetype/dejavu')/name
                    if not source.is_file():raise ValueError('Missing Qt font '+name)
                    target.symlink_to(source)
        if args.apply:
            install_isolation(prefix)
        if args.apply and not args.initialize:
            verify = [sys.executable,'-IB',str(Path(__file__).with_name('check_lab314.py')),
                      '--prefix',str(prefix),'--functional']
            if opencv_upgrade or (native and args.all):
                verify.append('--require-opencv-target')
            if 'spyder' in conda:
                verify.append('--require-spyder')
            print('Verifying Scientific Python ...',flush=True)
            subprocess.run(verify,check=True)
            if selecting - conda.keys():
                raise ValueError('Optional package verification failed: ' + ', '.join(sorted(selecting-conda.keys())))
        if args.apply and not args.add_defaults and 'spyder' not in conda:
            record_ide(prefix)
        print('APPLIED; see records; no automatic rollback' if recorded else
              'KEEP all packages; no package changes' if args.apply else 'PLAN ONLY: no packages changed')


if __name__=='__main__':
    try:main()
    except (ValueError,OSError,subprocess.SubprocessError) as exc:sys.exit('ERROR: '+str(exc))
