"""Whole-installation lifecycle tests using only temporary state and mocked commands."""

from contextlib import redirect_stdout, nullcontext
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'install'))
from installation_state import Store, ABSENT, tree_fingerprint
import lifecycle
import os_upgrade
import update_all as update


class UpdateAllTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)/'host'
        self.root.mkdir(mode=0o755)
        self.store=Store(Path(tmp.name)/'state',self.root)
        with self.store.locked():
            self.store.start({}, {})
            self.store.data['selected']={'lab314':True,'spyder':True,'hardware':True,'wolfram':False,'imaging':False}
            self.store.save()
        self.host=SimpleNamespace(env={'TMPDIR':tmp.name},log=None)

    def test_update_includes_untracked_additional_user_and_respects_component_removal(self):
        primary={'name':'chem','uid':1000,'home':'/home/chem'}
        additional={'name':'chem-it','uid':1001,'home':'/home/chem-it'}
        self.store.data['terminal_shortcuts']={'chem':{**primary,'layout':'fi'}}
        with (patch.object(lifecycle,'saved_desktop_targets',return_value=[primary,additional]) as targets,
              patch.object(lifecycle,'terminal_shortcuts',side_effect=['managed','changed']) as prepare,
              patch.object(lifecycle,'terminal_template',return_value='changed'), redirect_stdout(io.StringIO())):
            self.assertEqual(update.terminal_plan(self.store,self.host,'fi'),{'users':[additional],'template':True})
            self.assertEqual([call.kwargs['tracked'] for call in prepare.call_args_list],[True,False])
            self.store.data['terminal_shortcuts']={}
            self.assertIsNone(update.terminal_plan(self.store,self.host,'fi'))
            targets.assert_called_once()

    def test_update_all_cli_dispatches_without_a_component(self):
        argv=['--manage','--action','update','--all','--plan']
        with patch.object(lifecycle,'require_root'),patch.object(update,'run',return_value=0) as run:
            self.assertEqual(lifecycle.main(argv,self.host,self.store),0)
        self.assertTrue(run.call_args.args[-1].plan)
        self.assertIsNone(run.call_args.args[-1].component)

    def test_noninteractive_update_requires_the_previously_reviewed_plan_id(self):
        args=['--manage','--action','update','--all','--yes']
        with self.assertRaises(SystemExit),patch('sys.stderr',new=io.StringIO()):
            lifecycle.main(args,self.host,self.store)

    def test_managed_update_leaves_a_locally_changed_file_intact(self):
        name='/etc/test.conf'
        path=self.store.path(name)
        path.parent.mkdir(mode=0o755)
        with self.store.stage('system',[(name,False)]):
            path.write_text('old installed')
        path.write_text('user settings')
        changes=[]
        with redirect_stdout(io.StringIO()) as output:
            update.add_file(self.store,changes,'system',name,b'new default')
        self.assertEqual(changes,[])
        self.assertIn('PRESERVE',output.getvalue())
        self.assertEqual(path.read_text(),'user settings')

    def test_missing_launcher_and_managed_asset_update_without_touching_other_files(self):
        name='/etc/launcher'
        path=self.store.path(name)
        path.parent.mkdir(mode=0o755)
        (path.parent/'user-preferences').write_text('custom')
        changes=[]
        with redirect_stdout(io.StringIO()):
            update.add_file(self.store,changes,'spyder-desktop',name,b'new',0o755)
            self.assertEqual(changes[0].current,ABSENT)
            with self.store.stage('spyder-desktop',[(name,False)]):
                update.install_file(self.store,changes[0])
        self.assertEqual(path.read_bytes(),b'new')
        self.assertTrue(os.access(path,os.X_OK))
        self.assertEqual((path.parent/'user-preferences').read_text(),'custom')
        self.assertEqual(self.store.snapshot(name),self.store.data['paths'][name]['installed'])

    def legacy_keyboard_fixture(self):
        self.addCleanup(os.umask,os.umask(0o022))
        name=str(update.preboot.KEYBOARD)
        path=self.store.path(name)
        path.parent.mkdir(parents=True)
        old=b'released keyboard fixture'
        path.write_bytes(old)
        path.chmod(0o755)
        return name,path,old

    def test_receiptless_102_keyboard_update_and_reset(self):
        name,path,old=self.legacy_keyboard_fixture()
        original=self.store.snapshot(name)
        receipt=self.store.file.read_bytes()
        with patch.dict(update.KEYBOARD_102,original), redirect_stdout(io.StringIO()):
            change,=update.file_plan(self.store,self.host,{},'fi')
            self.assertEqual((change.current,path.read_bytes()),(original,old))
            self.assertEqual(self.store.file.read_bytes(),receipt)
            self.assertNotIn(name,self.store.data['paths'])
            with self.store.stage('keyboard',[(name,False)],repair_missing=True):
                update.install_file(self.store,change)
            self.assertEqual(path.read_bytes(),update.preboot.SOURCE.read_bytes())
            self.assertEqual(self.store.data['paths'][name]['original'],original)
            self.assertEqual((self.store.directory/'original'/original['sha256']).read_bytes(),old)
            self.assertEqual(update.file_plan(self.store,self.host,{},'fi'),[])
        with patch.object(lifecycle,'apt_inventory',return_value={}):
            self.assertEqual(lifecycle.removal_plan(self.store,self.host),([],[]))

    def test_untracked_keyboard_preserves_edits_permissions_and_extra_links(self):
        name,path,_=self.legacy_keyboard_fixture()
        with patch.dict(update.KEYBOARD_102,self.store.snapshot(name)), redirect_stdout(io.StringIO()):
            change,=update.file_plan(self.store,self.host,{},'fi')
            alias=path.with_name('another-name')
            alias.hardlink_to(path)
            self.assertEqual(update.file_plan(self.store,self.host,{},'fi'),[])
            with self.assertRaisesRegex(ValueError,'metadata changed'):
                update.install_file(self.store,change)
            alias.unlink()
            os.setxattr(path,'user.fixture',b'custom')
            self.assertEqual(update.file_plan(self.store,self.host,{},'fi'),[])
            os.removexattr(path,'user.fixture')
            path.chmod(0o750)
            self.assertEqual(update.file_plan(self.store,self.host,{},'fi'),[])
            path.chmod(0o755)
            path.write_bytes(b'local edits')
            self.assertEqual(update.file_plan(self.store,self.host,{},'fi'),[])
            self.assertEqual(path.read_bytes(),b'local edits')

    def test_apt_dependencies_follow_the_saved_selection(self):
        required=update.required_apt({'system':True,'hardware':False})
        self.assertLessEqual({'libreoffice-calc','libreoffice-writer','libreoffice-gtk3',
                              'libreoffice-l10n-en-gb','libreoffice-voikko','voikko-fi'},required)
        self.assertNotIn('spyder',required)
        self.assertNotIn('python3-picamera2',required)
        self.assertNotIn('wolfram-engine',required)

    def test_unchanged_apt_transaction_still_checks_installed_calc(self):
        current={'libreoffice-calc':'test'}
        self.store.data['primary']='alice'
        self.host.run=lambda *args,**kwargs: subprocess.CompletedProcess(args,0,'','')
        with patch.object(lifecycle,'apt_inventory',return_value=current), \
                patch('libreoffice_health.ensure',side_effect=ValueError('Calc failed')) as check, \
                self.assertRaisesRegex(ValueError,'Calc failed'):
            update.apply_apt(self.store,self.host,(current,(),[],(),set(),'arm64'))
        check.assert_called_once_with(self.host,'alice',self.store)
        self.assertEqual(self.store.load()['os_upgrade']['status'],'completed')

    def test_update_all_requests_reporting_for_the_existing_native_prefix(self):
        (self.store.path('/opt/lab314')/'conda-meta').mkdir(parents=True)
        self.store.path('/opt/conda').mkdir()
        self.store.data['lab314_packages']=['pytorch','simplejson']
        self.host.native_lab314=lambda path: True
        self.host.exists=lambda path: True
        with patch.object(update,'conda_plan') as plan:
            update.conda_plans(self.host,self.store,{'lab314':True,'spyder':True})
        self.assertEqual(plan.call_args.args[2:4],('lab314','/opt/lab314'))
        self.assertIn("pytorch[build='cpu_*']",plan.call_args.args[-1])
        self.assertIn('simplejson',plan.call_args.args[-1])
        self.assertLessEqual({'reportlab','pypdf','jinja2','structlog','h5py','hdf5','pyserial','spyder>=6.1.8,<7'},set(plan.call_args.args[-1]))
        self.assertIn('python3-picamera2',update.required_apt({'hardware':True}))

    def test_update_all_checks_base_before_any_solve_without_optional_requests(self):
        with (patch.object(lifecycle, 'audit_conda_runtime', side_effect=ValueError('unsafe base')) as audit,
              patch.object(update, 'conda_plan') as plan,
              self.assertRaisesRegex(ValueError, 'unsafe base')):
            update.conda_plans(self.host, self.store, {'spyder': True, 'lab314': True})
        audit.assert_called_once_with(self.store)
        plan.assert_not_called()

    def test_update_all_reuses_base_fingerprint_for_base_plan(self):
        self.store.path('/opt/conda').mkdir(parents=True)
        fingerprint = {'kind': 'tree'}
        with (patch.object(update, 'prefix_fingerprint', return_value=fingerprint) as audit,
              patch.object(lifecycle, 'audit_conda_runtime') as extra,
              patch.object(lifecycle, 'environment_versions', return_value={'python':'3.13.5'}),
              patch.object(update, 'conda_plan') as plan):
            update.conda_plans(self.host, self.store, {'conda': True})
        audit.assert_called_once_with(self.store, '/opt/conda')
        extra.assert_not_called()
        self.assertIs(plan.call_args.kwargs['fingerprint'], fingerprint)

    def test_scientific_update_does_not_restore_stale_whole_prefix_removal_authority(self):
        prefix=self.store.path('/opt/lab314')
        (prefix/'conda-meta').mkdir(parents=True)
        for directory in (prefix.parent,prefix,prefix/'conda-meta'):
            directory.chmod(0o755)
        name='/opt/lab314'
        self.store.data['paths'][name]={'tree':True,'conflict':'Historical drift','installed':{'kind':'tree'}}
        self.host.environment=lambda target:True
        result={'success':True,'actions':{}}
        with (patch.object(update,'records',return_value={'python':{'name':'python','version':'3.14.10'}}),
              patch.object(update,'conda_command',side_effect=[{},result]),redirect_stdout(io.StringIO())):
            step=update.conda_plan(self.host,self.store,'lab314',name,['python=3.14'])
        self.assertEqual(step.transaction,{'LINK':{},'UNLINK':{}})
        self.assertEqual(self.store.data['paths'][name]['conflict'],'Historical drift')

    def test_apt_update_disables_system_hooks_and_keeps_lists_private(self):
        work=self.root/'apt'
        self.host.run=lambda *a,**k:subprocess.CompletedProcess([],0,'','')
        with patch.object(os_upgrade,'repository_release') as check,patch.object(self.host,'run',wraps=self.host.run) as run:
            options=os_upgrade.isolated_lists(self.host,work)
        argv=run.call_args.args[0]
        self.assertIn(f'Dir::State::lists={work}/lists',argv)
        self.assertIn(f'Dir::Cache::archives={work}/archives',argv)
        self.assertIn('#clear APT::Update::Post-Invoke-Success;', (work/'update.conf').read_text())
        check.assert_called_once_with(self.host,options)

    def test_recheck_rejects_an_unapproved_conda_transaction(self):
        path=self.store.path('/opt/lab314')
        path.mkdir(parents=True)
        plan={'UNLINK':{},'LINK':{'opencv':('5.1.0','qt6_build')}}
        step=update.CondaChange('lab314','/opt/lab314',{},plan,{})
        self.host.run=lambda *a,**k:None
        different={'success':True,'actions':{'LINK':[{'name':'opencv','version':'5.1.0','build':'other'}]}}
        with patch.object(update,'tree_fingerprint',return_value={}),patch.object(update,'conda_command',return_value=different), \
                patch.object(self.host,'run',wraps=self.host.run) as run,self.assertRaisesRegex(ValueError,'differs'):
            update.verify_conda_transaction(self.host,self.store,step)
        self.assertIn('--download-only',run.call_args.args[0])

    def test_package_cache_exception_does_not_authorize_writable_installed_files(self):
        prefix=self.root/'prefix'
        prefix.mkdir(mode=0o755)
        cache=prefix/'pkgs'
        cache.mkdir(mode=0o755)
        recipe=cache/'recipe'
        recipe.write_text('cache only')
        recipe.chmod(0o666)
        with self.assertRaises(ValueError):
            tree_fingerprint(prefix,boundary=self.root)
        tree_fingerprint(prefix,boundary=self.root,ignore_package_cache=True)
        other=prefix/'installed'
        other.write_text('installed')
        other.chmod(0o666)
        with self.assertRaisesRegex(ValueError,'installed'):
            tree_fingerprint(prefix,boundary=self.root,ignore_package_cache=True)

    def test_update_all_plan_and_cancel_never_apply_or_write_receipt(self):
        args=SimpleNamespace(plan=True,expect_plan=None,yes=False)
        audit=self.store.file.read_bytes()
        apt=({},(),[],(),set(),'arm64')
        with (patch.object(lifecycle,'inspection',return_value=nullcontext()),
              patch.object(update,'apt_plan',return_value=apt),patch.object(update,'conda_plans',return_value=[]),
              patch.object(update,'file_plan',return_value=[]),patch.object(update,'terminal_plan',return_value=None),
              patch.object(update.preboot,'active_layout',return_value='fi'),
              patch.object(lifecycle,'confirm',return_value=False) as confirm,
              patch.object(update,'apply_apt') as apply,redirect_stdout(io.StringIO())):
            self.assertEqual(update.run(self.host,self.store,args),0)
            confirm.assert_not_called()
            args.plan=False
            self.assertEqual(update.run(self.host,self.store,args),1)
            apply.assert_not_called()
        self.assertEqual(self.store.file.read_bytes(),audit)

    def test_spyder_activation_preserves_paths_added_by_the_user(self):
        config=update.BASE/'config/lab314'
        activate=config/'spyder-activate.sh'
        deactivate=config/'spyder-deactivate.sh'
        shim='/usr/local/lib/rpi-images/lab314-bin'
        shell='''
set -eu
PATH=/opt/lab314/bin:/usr/bin
. "$1"
. "$1"
[[ $PATH == "$3:/opt/lab314/bin:/usr/bin" ]]
PATH="/home/user/custom:$PATH"
. "$2"
[[ $PATH == /home/user/custom:/opt/lab314/bin:/usr/bin ]]
PATH="/home/user/custom:$3:/usr/bin"
. "$1"
. "$2"
[[ $PATH == "/home/user/custom:$3:/usr/bin" ]]
'''
        subprocess.run(['bash','-c',shell,'bash',activate,deactivate,shim],check=True)


if __name__=='__main__':
    unittest.main()
