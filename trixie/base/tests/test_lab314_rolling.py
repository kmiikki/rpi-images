"""Isolated lifecycle plans and ownership checks; no real package operations."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

BASE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BASE/'install'))
import lab314_policy as policy
import update_lab314 as update
ORIGINAL_SPYDER=policy.spyder_requirement
CHANNEL_VERSIONS=policy.stable_spyder_versions
KERNEL='spyder-kernels>=3.0.3,<3.1.0'
ADDED_DEFAULTS={
    'structlog':'26.1.0', 'reportlab':'5.1.0', 'pypdf':'7.2.0',
    'shap':'0.51.0', 'pywavelets':'1.9.0', 'optuna':'4.8.0', 'plotly':'6.8.0',
    'hypothesis':'6.150.0', 'polars':'1.41.0', 'xgboost':'3.2.0',
}


def rolling_versions():
    snapshot=json.loads((BASE/'config/lab314/packages.json').read_text())['packages']
    return snapshot | ADDED_DEFAULTS


class RollingTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(dir='/tmp');self.addCleanup(temp.cleanup)
        self.root=Path(temp.name);self.prefix=self.root/'env';(self.prefix/'conda-meta').mkdir(parents=True)
        self.spy=patch.object(policy,'spyder_requirement',return_value=KERNEL);self.spy_mock=self.spy.start();self.addCleanup(self.spy.stop)
        releases=patch.object(policy,'stable_spyder_versions',return_value=[policy.Version('6.1.9')])
        releases.start();self.addCleanup(releases.stop)

    def test_optional_torch_solver_preserves_opencv_version_and_binds_approval(self):
        cv=dict(name='opencv',version='5.1.0',build='qt6_test')
        (self.prefix/'conda-meta/opencv-5.1.0-qt6_test.json').write_text(json.dumps(cv))
        record=dict(name='pytorch',version='2.14.1',build_string='cpu_generic_py314_test',platform='linux-aarch64')
        plan={'success':True,'actions':{'LINK':[record]}}
        argv=['update','--prefix',str(self.prefix),'--package','pytorch','--requested','pytorch','--select-mode','update']
        owners=({'opencv':'5.1.0','python':'3.14.10'}, {}, {})
        with (patch.object(sys,'prefix',str(self.prefix)),patch.object(sys,'argv',argv),
              patch.object(update.platform,'python_version',return_value='3.14.10'),
              patch.object(update,'ownership',return_value=owners),patch.object(update,'prefix_distributions',return_value=[]),
              patch.object(update,'missing_scientific_defaults',return_value=[]),
              patch.object(update.subprocess,'check_output',return_value=json.dumps(plan)) as solve,
              patch.object(update.os,'geteuid',return_value=0),patch.object(update.subprocess,'run') as apply,
              contextlib.redirect_stdout(io.StringIO()) as log):
            update.main()
            self.assertIn('CONDA PLAN TOKEN ',log.getvalue())
            command=solve.call_args.args[0]
            self.assertIn("pytorch[build='cpu_*']",command)
            self.assertIn("opencv[version='==5.1.0',build='qt6*']",command)
            self.assertNotIn('opencv=5.1.0=qt6_test',command)
            self.assertNotIn('--freeze-installed',command)
            argv.extend(['--apply','--record-dir',str(self.root/'operation'),'--approved-conda-plan','0'*64])
            with self.assertRaisesRegex(ValueError,'Review this optional'):
                update.main()
            apply.assert_not_called()
            self.assertFalse((self.root/'operation').exists())

    def test_spyder_tries_newest_stable_first_and_reports_real_constraint(self):
        rows={'spyder':[dict(subdir='noarch',version=v) for v in ('6.1.8','6.1.9','6.2.0rc1')]}
        versions=CHANNEL_VERSIONS(lambda argv: rows)
        self.assertEqual(list(map(str,versions)),['6.1.9','6.1.8'])
        solves=[]
        def solve(specs):
            solves.append(specs)
            if 'spyder==6.1.9' in specs:
                raise ValueError('incompatible: spyder-kernels needs a different Python ABI')
            return {'success':True,'actions':{}}
        with patch.object(policy,'stable_spyder_versions',return_value=versions), contextlib.redirect_stdout(io.StringIO()) as log:
            policy.prefer_stable_spyder(['python=3.14','spyder-kernels','spyder>=6.1.8,<7'],solve,None,'6.1.8')
        self.assertEqual([s[-1] for s in solves],['spyder==6.1.9','spyder==6.1.8'])
        self.assertIn('different Python ABI',log.getvalue())

    def test_integrated_update_uses_its_managed_shortcut_through_the_offline_apply(self):
        item=dict(name='spyder',version='6.1.9',build_string='h_test')
        plan={'success':True,'actions':{'LINK':[item]}}
        argv=['update','--prefix',str(self.prefix),'--package','numpy','--apply','--record-dir',str(self.root/'operation')]
        owners=({'opencv':'5.1.0','spyder':'6.1.8','numpy':'2.5.5'}, {}, {})
        def run(command,**kwargs):
            if '--offline' in command:
                (self.prefix/'conda-meta/spyder-6.1.9-h_test.json').write_text(json.dumps(dict(item,build='h_test')))
        with (patch.object(sys,'prefix',str(self.prefix)),patch.object(sys,'argv',argv),
              patch.object(update.platform,'python_version',return_value='3.14.10'),
              patch.object(update,'ownership',return_value=owners),patch.object(update,'check_conda_files'),
              patch.object(update.subprocess,'check_output',side_effect=[json.dumps(plan),'','',json.dumps(plan)]) as solve,
              patch.object(update.subprocess,'run',side_effect=run) as commands,contextlib.redirect_stdout(io.StringIO())):
            update.main()
        phases=[solve.call_args_list[0],solve.call_args_list[-1]]+[e for e in commands.call_args_list if update.CONDA in e.args[0]]
        for event in phases:
            self.assertIn('--no-shortcuts',event.args[0])
            self.assertNotIn('--clobber',event.args[0])
            self.assertEqual(event.kwargs['env']['CONDA_PATH_CONFLICT'],'prevent')

    def test_optional_policy_rejects_wrong_arch_cuda_core_and_channel_arguments(self):
        for arch,build in [('linux-64','cpu_x'),('linux-aarch64','cuda_129')]:
            with self.assertRaisesRegex(ValueError,'CPU build'):
                policy.check_cpu_plan({'actions':{'LINK':[dict(name='pytorch',platform=arch,build=build)]}},self.prefix)
        with self.assertRaisesRegex(ValueError,'CUDA dependencies'):
            policy.check_cpu_plan({'actions':{'LINK':[dict(name='cuda-version')]}},self.prefix)
        for name in ('--dry-run','other::package','https://invalid','opencv','python','numpy'):
            with self.assertRaises(ValueError):
                policy.optional_names([name])

    def test_compatible_dependency_upgrades_and_provider_changes_without_downgrades(self):
        tx={'UNLINK':{'_openmp_mutex':('4.5','20_gnu')},'LINK':{
            '_openmp_mutex':('4.5','21_llvm'),'pytorch':('2.15.0','cpu_generic_py314')}}
        update.validate_optional_changes(tx,{'pytorch'},{})
        tx['UNLINK']['libopenblas']=('0.3.34','pthreads_1')
        tx['LINK']['libopenblas']=('0.3.35','openmp_1')
        update.validate_optional_changes(tx,{'pytorch'},{})
        tx['LINK']['libopenblas']=('0.3.33','openmp_1')
        with self.assertRaisesRegex(ValueError,'downgrade'):
            update.validate_optional_changes(tx,{'pytorch'},{})
        del tx['LINK']['libopenblas']
        with self.assertRaisesRegex(ValueError,'without replacement'):
            update.validate_optional_changes(tx,{'pytorch'},{})

    def test_optional_noop_apply_does_not_create_backup_or_record_directory(self):
        record=self.root/'operation'
        owners=({'opencv':'5.1.0','simplejson':'3.20.2'}, {}, {})
        empty={'success':True,'actions':{}}
        token=update.conda_plan_token([str(self.prefix),['simplejson'],update.conda_transaction(empty)])
        argv=['update','--prefix',str(self.prefix),'--package','simplejson','--requested','simplejson',
              '--select-mode','add','--apply','--approved-conda-plan',token,'--record-dir',str(record)]
        with (patch.object(sys,'prefix',str(self.prefix)),patch.object(sys,'argv',argv),
              patch.object(update.platform,'python_version',return_value='3.14.10'),
              patch.object(update,'ownership',return_value=owners),patch.object(update,'prefix_distributions',return_value=[]),
              patch.object(update,'missing_scientific_defaults',return_value=[]),
              patch.object(update.subprocess,'check_output',return_value=json.dumps(empty)),
              patch.object(update.os,'geteuid',return_value=0),patch.object(update.subprocess,'run') as commands,
              contextlib.redirect_stdout(io.StringIO())):
            update.main()
            self.assertFalse(record.exists())
            self.assertFalse(any('--offline' in call.args[0] for call in commands.call_args_list))

    def test_adopting_existing_torch_adds_new_release_defaults_in_same_review(self):
        torch=dict(name='pytorch',version='2.15.0',build='cpu_generic_py314_2',subdir='linux-aarch64')
        (self.prefix/'conda-meta/pytorch-2.15.0-cpu_generic_py314_2.json').write_text(json.dumps(torch))
        structlog=dict(name='structlog',version='26.1.0',build_string='py_test')
        owners=({'opencv':'5.1.0','pytorch':'2.15.0'}, {}, {})
        argv=['update','--prefix',str(self.prefix),'--package','pytorch','--requested','pytorch','--select-mode','add']
        with (patch.object(sys,'prefix',str(self.prefix)),patch.object(sys,'argv',argv),
              patch.object(update.platform,'python_version',return_value='3.14.10'),
              patch.object(update,'ownership',return_value=owners),patch.object(update,'prefix_distributions',return_value=[]),
              patch.object(update,'missing_scientific_defaults',return_value=['structlog']),
              patch.object(update.subprocess,'check_output',return_value=json.dumps({'actions':{'LINK':[structlog]}})) as solve,
              patch.object(update.subprocess,'run') as apply,contextlib.redirect_stdout(io.StringIO()) as log):
            update.main()
            self.assertNotIn('pytorch=2.15.0=cpu_generic_py314_2',solve.call_args.args[0])
            self.assertIn('structlog',solve.call_args.args[0])
            self.assertIn('install        structlog',log.getvalue())
            solve.return_value=json.dumps({'actions':{}})
            with self.assertRaisesRegex(ValueError,'omitted missing scientific defaults: structlog'):
                update.main()
            apply.assert_not_called()

    def test_optional_reconciliation_restores_only_missing_direct_requests(self):
        argv=['update','--prefix',str(self.prefix),'--add-defaults','--requested','simplejson']
        record=dict(name='simplejson',version='3.20.2',build_string='py314_test')
        plan={'success':True,'actions':{'LINK':[record]}}
        owners=({'opencv':'5.1.0'}, {}, {})
        with (patch.object(sys,'prefix',str(self.prefix)),patch.object(sys,'argv',argv),
              patch.object(update.platform,'python_version',return_value='3.14.10'),
              patch.object(update,'ownership',return_value=owners),patch.object(update,'prefix_distributions',return_value=[]),
              patch.object(update,'missing_scientific_defaults',side_effect=lambda prefix: []),
              patch.object(update.subprocess,'check_output',return_value=json.dumps(plan)) as solve,
              contextlib.redirect_stdout(io.StringIO())):
            update.main()
            self.assertIn('simplejson',solve.call_args.args[0])
            self.assertIn('--freeze-installed',solve.call_args.args[0])
            (self.prefix/'conda-meta/simplejson-3.20.2-py314_test.json').write_text(json.dumps(record))
            solve.reset_mock()
            update.main()
            solve.assert_not_called()

    def test_optional_removal_checks_conda_dependents_and_pip_aliases(self):
        path=self.prefix/'conda-meta/other-1-a.json'
        path.write_text(json.dumps(dict(name='other',depends=['pytorch >=2'])))
        with self.assertRaisesRegex(ValueError,'other depends'):
            policy.check_removal(self.prefix,{'pytorch'})
        path.unlink()
        (self.prefix/'conda-meta/pytorch-2-a.json').write_text(json.dumps(dict(name='pytorch',
            files=['lib/python3.14/site-packages/torch-2.0.dist-info/METADATA'])))
        dep=unittest.mock.Mock(metadata={'Name':'analysis'},requires=['torch>=2'])
        with patch.object(policy,'prefix_distributions',return_value=[dep]), self.assertRaisesRegex(ValueError,'analysis declares torch'):
            policy.check_removal(self.prefix,{'pytorch'})
        from email.message import Message
        meta=Message()
        meta['Name']='windows-tool'
        meta['Provides-Extra']='gui'
        dep=unittest.mock.Mock(metadata=meta,requires=['torch; extra == "gui" and sys_platform == "win32"'])
        with patch.object(policy,'prefix_distributions',return_value=[dep]):
            policy.check_removal(self.prefix,{'pytorch'})

    def test_normal_accepts_updated_distribution_snapshot_rejects(self):
        versions=rolling_versions()
        versions['numpy']='2.5.5'
        self.assertEqual(policy.version_errors(versions,'3.14.11'),[])
        self.assertTrue(policy.version_errors(versions,'3.14.11',snapshot=True))

    def test_python_minor_and_kernel_incompatibility_rejected(self):
        versions=json.loads((BASE/'config/lab314/packages.json').read_text())['packages']
        versions['spyder-kernels']='3.1.0'
        errors=policy.version_errors(versions,'3.15.0')
        self.assertTrue(any('Python' in e for e in errors));self.assertTrue(any('spyder-kernels' in e for e in errors))
        with self.assertRaisesRegex(ValueError,'compatibility'):
            update.validate_pip_plan({'install':[{'metadata':{'name':'spyder-kernels','version':'3.1.0'}}]}, {},{})

    def test_pip_targeted_strategy_and_frozen_conda(self):
        args=update.pip_plan_args('python',['urllib3>=2.8.1'],self.root/'constraints',self.root/'report')
        self.assertIn('only-if-needed',args);self.assertNotIn('--no-deps',args)
        self.assertEqual(args[-1],'urllib3>=2.8.1');self.assertNotIn('--all',args)
        with self.assertRaisesRegex(ValueError,'Conda-owned'):
            update.validate_pip_plan({'install':[{'metadata':{'name':'pip','version':'26.3'}}]}, {'pip':'26.2.2'},{'pip':'26.2.2'})

    def test_conda_plan_guards(self):
        known={'python':'3.14.10','pip':'26.2.2','openssl':'3.6.5'}
        update.validate_conda_plan({'actions':{'LINK':[{'name':'openssl','version':'3.6.6'}]}},known,{'numpy':'2.5.4'})
        for record in [{'name':'python','version':'3.15.0'},{'name':'numpy','version':'2.5.5'}]:
            with self.assertRaises(ValueError):update.validate_conda_plan({'actions':{'LINK':[record]}},known,{'numpy':'2.5.4'})
        with self.assertRaises(ValueError):update.validate_conda_plan({'actions':{'UNLINK':[{'name':'pip','version':'26.2.2'}]}},known,{})

    def test_targeted_repair_drops_reinstalls_of_unchanged_solver_constraints(self):
        requested=dict(name='reportlab',version='5.1.2',build_string='a')
        constraint=dict(name='python',version='3.14.10',build_string='b')
        dependency=dict(name='pycairo',version='1.29.1',build_string='c')
        updated=dict(dependency,version='1.29.2',build_string='d')
        plan={'actions':{'UNLINK':[requested,constraint,dependency],
                         'LINK':[requested,constraint,updated],
                         'FETCH':[requested,constraint,updated]}}
        update.limit_conda_reinstalls(plan,{'reportlab'})
        self.assertEqual(plan['actions'],{'UNLINK':[requested,dependency],
                                         'LINK':[requested,updated],
                                         'FETCH':[requested,updated]})

    def test_conda_new_dependency_files_are_checked_before_link(self):
        update.validate_conda_plan({'actions':{'LINK':[{'name':'new-native-dependency','version':'1'}]}},{'python':'3.14.10'},{})
        cache=self.root/'cache';package=cache/'alias-1-0/info';package.mkdir(parents=True)
        (package/'files').write_text('site-packages/numpy/__init__.py\n')
        class Dist:
            metadata={'Name':'numpy'};files=['numpy/__init__.py']
            def locate_file(d,f):return self.prefix/'lib/python3.14/site-packages'/str(f)
        with patch.object(update.md,'distributions',return_value=[Dist()]),self.assertRaisesRegex(ValueError,'overwrite'):
            update.check_conda_files(cache,[dict(name='alias',version='1',build_string='0')],self.prefix,{'numpy':'2.5.4'})

    def test_conda_file_ownership_overrides_installer_label(self):
        meta=self.prefix/'conda-meta'
        (meta/'pip.json').write_text(json.dumps(dict(name='pip',version='26.2.2',files=['site/fake.dist-info/METADATA'])))
        class Dist:
            metadata={'Name':'alias'};version='1';files=['fake.dist-info/METADATA']
            def locate_file(d,f):return self.prefix/'site'/str(f)
            def read_text(d,n):return 'pip'
        with patch.object(policy.md,'distributions',return_value=[Dist()]):
            conda,pip,frozen=policy.ownership(self.prefix)
        self.assertFalse(pip);self.assertEqual(frozen,{'alias':'1'})

    def run_manager(self,package,version,conda=False,all_packages=False,current=False):
        calls=[];records=self.root/'records'
        def run(args,**kwargs):
            calls.append(args)
            if '--report' in args:
                Path(args[args.index('--report')+1]).write_text(json.dumps({'install':[] if current else [{'metadata':dict(name=package,version=version)}]}))
            return None
        def output(args,**kwargs):
            calls.append(args)
            if '--dry-run' in args:return json.dumps({'success':True,'actions':{'LINK':[] if current else [dict(name='pip' if all_packages else package,version='26.2.3' if all_packages else version,build_string='0')]}})
            return 'fixture before state\n'
        ownership=({'python':'3.14.10','pip':'26.2.2'}, {'urllib3':'2.8.0','spyder-kernels':'3.0.5','numpy':'2.5.4','scipy':'1.18.1','opencv-python':'5.0.0.93','shapely':'2.2.0'}, {'pip':'26.2.2'})
        argv=['update','--prefix',str(self.prefix),*(['--all'] if all_packages else ['--package',package]),
              '--allow-legacy-wheels','--apply','--record-dir',str(records)]
        with patch.object(sys,'argv',argv),patch.object(sys,'prefix',str(self.prefix)),patch.object(update.platform,'python_version',return_value='3.14.10'),patch.object(update,'ownership',return_value=ownership),patch.object(update.subprocess,'run',side_effect=run),patch.object(update.subprocess,'check_output',side_effect=output),patch.object(update,'check_conda_files'),patch.object(update,'reverse_constraints',return_value=[]),contextlib.redirect_stdout(io.StringIO()):
            update.main()
        self.assertEqual((records/'before.json').is_file(),not current)
        self.assertTrue(any('check_lab314.py' in ' '.join(c) for c in calls))
        return calls

    def test_security_update_is_planned_applied_and_verified(self):
        calls=self.run_manager('urllib3','2.8.1')
        apply=[c for c in calls if 'install' in c and '--dry-run' not in c]
        self.assertEqual(len(apply),1);self.assertIn('urllib3==2.8.1',apply[0]);self.assertIn('--no-deps',apply[0])
        self.assertNotIn('numpy',' '.join(apply[0]))

    def test_spyder_kernel_update_does_not_update_scientific_stack(self):
        calls=self.run_manager('spyder-kernels','3.0.6')
        apply=[c for c in calls if 'install' in c and '--dry-run' not in c][0]
        self.assertIn('spyder-kernels==3.0.6',apply)
        self.assertNotIn('numpy',' '.join(apply));self.assertFalse(any('apt' in c for c in calls))

    def test_spyder_605_to_618_compatibility_transition(self):
        versions=rolling_versions()
        self.assertFalse(policy.version_errors(versions,'3.14.10'))
        self.spy_mock.return_value='spyder-kernels>=3.1.0,<3.2.0'
        self.assertTrue(any('spyder-kernels' in e for e in policy.version_errors(versions,'3.14.10')))
        calls=self.run_manager('spyder-kernels','3.1.7')
        self.assertTrue(any('spyder-kernels==3.1.7' in c for c in calls))
        versions['spyder-kernels']='3.1.7'
        self.assertEqual(policy.version_errors(versions,'3.14.11'),[])
        versions['spyder-kernels']='3.2.0'
        self.assertTrue(policy.version_errors(versions,'3.14.11'))

    def test_conda_selected_update_is_not_update_all(self):
        calls=self.run_manager('pip','26.2.3',conda=True)
        plan=next(c for c in calls if '--dry-run' in c)
        self.assertIn('--freeze-installed',plan);self.assertIn('python=3.14',plan)
        self.assertNotIn('--all',plan);self.assertNotIn('numpy',' '.join(plan))

    def test_reverse_dependency_ranges_are_not_permanent_version_pins(self):
        class Dist:
            def __init__(d,name,requires):d.metadata={'Name':name};d.requires=requires
        with patch.object(update.md,'distributions',return_value=[Dist('numpy',[]),Dist('numba',['numpy<3'])]):
            self.assertEqual(update.reverse_constraints(['numpy']),['numpy<3'])
            self.assertEqual(update.reverse_constraints(['numpy','numba']),[])

    def test_current_environment_does_not_reinstall_packages(self):
        calls=self.run_manager('numpy','2.5.4',all_packages=True,current=True)
        self.assertFalse(any('install' in c and '--dry-run' not in c for c in calls))

    def test_explicit_ide_selection_is_saved_and_reused(self):
        ide=str(self.root/'ide/bin/python')
        with patch.dict(os.environ,LAB314_SPYDER_PYTHON=ide):self.run_manager('spyder-kernels','3.0.6')
        self.assertEqual(json.loads((self.prefix/'.lab314-ide.json').read_text()),{'interpreter':ide})
        with patch.object(policy,'spyder_requirement',ORIGINAL_SPYDER),patch.object(sys,'prefix',str(self.prefix)),patch.dict(os.environ,{},clear=True),patch.object(policy.subprocess,'run') as run:
            run.return_value.returncode=0;run.return_value.stdout=json.dumps([KERNEL])
            policy.spyder_requirement()
            self.assertEqual(run.call_args.args[0][0],ide)

    def test_selected_scientific_library_is_not_frozen(self):
        calls=self.run_manager('numpy','2.5.5')
        apply=[c for c in calls if 'install' in c and '--dry-run' not in c][0]
        self.assertIn('numpy==2.5.5',apply)
        self.assertNotIn('scipy',' '.join(apply))

    def test_explicit_all_requests_all_scientific_roots(self):
        calls=self.run_manager('numpy','2.5.5',all_packages=True)
        conda_plan=next(c for c in calls if '--dry-run' in c)
        self.assertIn('--update-all',conda_plan)
        pip_plan=next(c for c in calls if '--report' in c)
        for name in ('numpy','scipy','opencv-python','shapely'):self.assertIn(name,pip_plan)

    def test_separate_ide_plan_and_apply_do_not_touch_lab314(self):
        ide=self.root/'chosen-ide';records=self.root/'ide-records';calls=[]
        plan={'success':True,'actions':{'LINK':[dict(name='spyder',version='6.1.8',build_string='0')]}}
        def output(args,**kwargs):
            calls.append(args)
            if '--dry-run' in args:return json.dumps(plan)
            return json.dumps({'version':'6.1.8','requires':['spyder-kernels>=3.1.0,<3.2.0']})
        def run(args,**kwargs):calls.append(args)
        with patch.object(sys,'argv',['update','--ide-prefix',str(ide),'--apply','--record-dir',str(records)]),patch.object(update.subprocess,'check_output',side_effect=output),patch.object(update.subprocess,'run',side_effect=run),contextlib.redirect_stdout(io.StringIO()):
            update.main()
        self.assertTrue((records/'ide-plan.json').exists())
        self.assertTrue(any('spyder=6.1.8=0' in c for c in calls))
        self.assertFalse(any('/opt/lab314' in c or '/opt/rpi' in c for c in calls))

    def test_selected_ide_metadata_is_used(self):
        # Undo the fixture's metadata override for this isolated interpreter test.
        with patch.object(policy,'spyder_requirement',ORIGINAL_SPYDER),patch.dict(os.environ,LAB314_SPYDER_PYTHON='/administrator/chosen/bin/python'),patch.object(policy.subprocess,'run') as run:
            run.return_value.returncode=0
            run.return_value.stdout=json.dumps(['spyder-kernels>=3.1.0,<3.2.0'])
            self.assertIn('3.1.0',policy.spyder_requirement())
            self.assertEqual(run.call_args.args[0][0],'/administrator/chosen/bin/python')

    def test_normal_and_snapshot_install_command_paths(self):
        for snapshot in (False,True):
            with self.subTest(snapshot=snapshot),tempfile.TemporaryDirectory(dir=self.root) as tmp:
                root=Path(tmp);install=root/'install';install.mkdir();shutil.copytree(BASE/'config',root/'config')
                log=root/'calls';prefix=root/'prefix'
                conda=root/'conda';conda.write_text('#!/bin/bash\nprintf "%s\\n" "$*" >> "'+str(log)+'"\n'
                    'if [[ " $* " == *" --dry-run "* ]]; then echo \'{"actions":{"LINK":[{"name":"spyder","version":"6.1.8"}]}}\'; exit 0; fi\n'
                    'mkdir -p "'+str(prefix)+'/bin" "'+str(prefix)+'/conda-meta"\ncp "'+str(root/'python')+'" "'+str(prefix)+'/bin/python"\n')
                conda.chmod(0o755)
                (root/'python').write_text('#!/bin/bash\nprintf "%s\\n" "$*" >> "'+str(log)+'"\n');(root/'python').chmod(0o755)
                fake=root/'bin';fake.mkdir();(fake/'uname').write_text('#!/bin/sh\necho aarch64\n');(fake/'uname').chmod(0o755)
                for module in ('lab314_policy.py','lab314_selection.py'):
                    shutil.copy(BASE/'install'/module,install)
                shutil.copy(BASE/'install/lab314_isolation.py',install)
                source=(BASE/'install/create_lab314_env.sh').read_text().replace('/opt/conda/bin/conda',str(conda)).replace('/opt/conda/bin/python',sys.executable)
                (install/'create.sh').write_text(source)
                result=subprocess.run(['bash',str(install/'create.sh'),'--prefix',str(prefix),*(['--snapshot'] if snapshot else [])],env=dict(os.environ,PATH=str(fake)+':/usr/bin:/bin'),capture_output=True,text=True)
                self.assertEqual(result.returncode,0,result.stderr)
                text=log.read_text()
                self.assertEqual('--file' in text,snapshot);self.assertEqual('--require-hashes' in text,snapshot)
                self.assertNotIn('--initialize',text)
                if not snapshot:
                    for expected in ('python=3.14',policy.opencv_specs()[0],'hdf5','--dry-run',
                                     'spyder==6.1.8','--require-spyder','--require-opencv-target'):
                        self.assertIn(expected,text)

    def test_creation_preserves_failure_code_and_identifies_subphase(self):
        cases = (
            ('solver', 17, 'resolving ARM64', 'solver diagnostic'),
            ('download', 18, 'downloading and installing', 'download diagnostic'),
            ('verify', 19, 'checking installed packages', 'verification diagnostic'),
        )
        install = self.root/'install'
        install.mkdir()
        shutil.copytree(BASE/'config', self.root/'config')
        for module in ('lab314_policy.py','lab314_selection.py'):
            shutil.copy(BASE/'install'/module,install)
        shutil.copy(BASE/'install/lab314_isolation.py', install)
        fake = self.root/'bin'
        fake.mkdir()
        uname = fake/'uname'
        uname.write_text('#!/bin/sh\necho aarch64\n')
        uname.chmod(0o755)
        conda = fake/'conda'
        conda.write_text('''#!/bin/bash
if [[ " $* " == *" --dry-run "* ]]; then
    if [[ $FAILED_PHASE == solver ]]; then echo 'solver diagnostic'; exit 17; fi
    echo '{"actions":{"LINK":[{"name":"spyder","version":"6.1.8"}]}}'
else
    mkdir -p "$TEST_PREFIX/bin" "$TEST_PREFIX/conda-meta"
    if [[ $FAILED_PHASE == download ]]; then echo 'download diagnostic' >&2; exit 18; fi
    printf '#!/bin/bash\necho "verification diagnostic" >&2\nexit 19\n' > "$TEST_PREFIX/bin/python"
    chmod +x "$TEST_PREFIX/bin/python"
fi
''')
        conda.chmod(0o755)
        script = install/'create.sh'
        script.write_text((BASE/'install/create_lab314_env.sh').read_text()
                          .replace('/opt/conda/bin/conda',str(conda))
                          .replace('/opt/conda/bin/python',sys.executable))
        for phase, code, heading, diagnostic in cases:
            with self.subTest(phase=phase):
                prefix = self.root/phase
                result = subprocess.run(['bash',script,'--prefix',prefix],capture_output=True,text=True,
                                        env=dict(os.environ,PATH=f'{fake}:/usr/bin:/bin',
                                                 FAILED_PHASE=phase,TEST_PREFIX=str(prefix)))
                self.assertEqual(result.returncode,code,result.stderr)
                self.assertIn(heading,result.stderr)
                self.assertIn(diagnostic,result.stderr)
                self.assertEqual(prefix.exists(),phase!='solver')
                self.assertEqual(list(self.root.glob('.lab314-build.*')),[])

    def test_native_spyder_and_kernel_compatibility_without_system_ide(self):
        versions=rolling_versions()
        versions.update(spyder='6.1.8', **{'spyder-kernels':'3.1.7'})
        with patch.object(policy.md,'requires',return_value=['spyder-kernels>=3.1,<3.2']):
            self.assertEqual(policy.version_errors(versions,'3.14.10',native=True),[])
            versions['spyder-kernels']='3.2.0'
            self.assertTrue(policy.version_errors(versions,'3.14.10',native=True))
        self.spy_mock.assert_not_called()
        self.assertIn(policy.opencv_specs()[0],policy.native_conda_specs())
        self.assertIn('hdf5',policy.native_conda_specs())
        self.assertIn('spyder>=6.1.8,<7',policy.native_conda_specs())
        self.assertNotIn('spyder>=6.1.8,<7',policy.native_conda_specs(with_spyder=False))
        with self.assertRaisesRegex(ValueError,'non-stable'):
            policy.solved_spyder({'actions':{'LINK':[{'name':'spyder','version':'6.2.0a1'}]}})

    def test_approved_defaults_are_required_in_each_native_install(self):
        prior=json.loads((BASE/'config/lab314/packages.json').read_text())['packages']
        self.assertEqual(policy.version_errors(prior,'3.14.10',native=True),
                         [f'{name}: installed None' for name in ADDED_DEFAULTS])
        for include_spyder in (False,True):
            self.assertLessEqual(set(ADDED_DEFAULTS),set(policy.native_conda_specs(include_spyder)))
            self.assertIn('jinja2',policy.native_conda_specs(include_spyder))
        self.assertEqual(policy.policy()['imports']['pywavelets'],'pywt')

    def test_legacy_default_reconciliation_reuses_existing_dependencies(self):
        report = {'install': [
            {'metadata': {'name': name, 'version': '1'},
             'download_info': {'url': f'https://files.pythonhosted.org/packages/{name}-1-py3-none-any.whl',
                               'archive_info': {'hashes': {'sha256': 'a'*64}}}}
            for name in ('reportlab', 'pypdf')
        ]}
        inventory=({'python':'3.14.10'}, {'jinja2':'3.1.6','pillow':'13.0.0'}, {})
        records=self.root/'records'
        argv=['update','--prefix',str(self.prefix),'--add-defaults','--allow-legacy-wheels','--apply','--record-dir',str(records)]
        def run(command, **kwargs):
            if '--report' in command:
                Path(command[command.index('--report')+1]).write_text(json.dumps(report))
                constraints=Path(command[command.index('--constraint')+1]).read_text().splitlines()
                self.assertIn('pillow==13.0.0',constraints)
                self.assertIn('jinja2==3.1.6',constraints)
                self.assertNotIn('--upgrade',command)
            if '--require-hashes' in command:
                wheels=Path(command[-1]).read_text().splitlines()
                self.assertEqual(len(wheels),2)
                self.assertTrue(all(url.endswith('--hash=sha256:'+'a'*64) for url in wheels))
                self.assertIn('--no-index',command)
        distributions=[type('Dist', (), {'metadata': {'Name': name}, 'version': version})
                       for name,version in inventory[1].items()]
        with (patch.object(sys,'prefix',str(self.prefix)),patch.object(sys,'argv',argv),
              patch.object(update.platform,'python_version',return_value='3.14.10'),
              patch.object(update,'missing_scientific_defaults',return_value=['reportlab','pypdf']),
              patch.object(update,'ownership',return_value=inventory),
              patch.object(update.md,'distributions',return_value=distributions),
              patch.object(update,'reverse_constraints',return_value=[]),
              patch.object(update.subprocess,'check_output',return_value=''),
              patch.object(update.subprocess,'run',side_effect=run) as commands,
              contextlib.redirect_stdout(io.StringIO())):
            update.main()
        install = commands.call_args_list[1].args[0]
        self.assertIn('--require-hashes',install)
        self.assertIn('--no-deps',install)
        self.assertIn('--functional',commands.call_args.args[0])
        with self.assertRaisesRegex(ValueError,'replace an installed package'):
            update.pip_additions(report, {'reportlab'}, ['reportlab','pypdf'])
        with self.assertRaisesRegex(ValueError,'required packages: jinja2'):
            update.pip_additions(report, set(), ['reportlab','pypdf','jinja2'])
        report['install'][0]['download_info']['archive_info']['hashes'].clear()
        with self.assertRaisesRegex(ValueError,'SHA-256'):
            update.pip_additions(report, set(), ['reportlab','pypdf'])

    def test_default_reconciliation_without_missing_packages_does_no_package_work(self):
        records=self.root/'record'
        arguments=['update','--prefix',str(self.prefix),'--add-defaults','--apply','--record-dir',str(records)]
        with (patch.object(sys,'prefix',str(self.prefix)),patch.object(sys,'argv',arguments),
              patch.object(update.platform,'python_version',return_value='3.14.10'),
              patch.object(update,'missing_scientific_defaults',return_value=[]),
              patch.object(update,'ownership') as ownership,
              patch.object(update.subprocess,'run') as run,contextlib.redirect_stdout(io.StringIO())):
            update.main()
            first = (self.prefix/'pyvenv.cfg').stat().st_mtime_ns
            update.main()
        ownership.assert_not_called()
        run.assert_not_called()
        self.assertFalse(records.exists())
        self.assertEqual((self.prefix/'pyvenv.cfg').stat().st_mtime_ns,first)

    def test_mixed_prefix_adds_structlog_via_conda_without_pip_fallback(self):
        argv=['update','--prefix',str(self.prefix),'--add-defaults','--allow-legacy-wheels']
        plan={'success':True,'actions':{'LINK':[dict(name='structlog',version='26.1.0',build_string='0')]}}
        with (patch.object(sys,'prefix',str(self.prefix)),patch.object(sys,'argv',argv),
              patch.object(update.platform,'python_version',return_value='3.14.10'),
              patch.object(update,'missing_scientific_defaults',return_value=['structlog']),
              patch.object(update,'ownership',return_value=({'python':'3.14.10'},{'numpy':'2.5.5'},{})),
              patch.object(update.subprocess,'check_output',return_value=json.dumps(plan)) as solver,
              patch.object(update.subprocess,'run') as apply,contextlib.redirect_stdout(io.StringIO())):
            update.main()
        self.assertIn('structlog',solver.call_args.args[0])
        self.assertIn('--freeze-installed',solver.call_args.args[0])
        apply.assert_not_called()

    def test_normal_rolling_plan_refuses_graphics_downgrade(self):
        before={'hdf5':('2.2.0','new')}
        after={'hdf5':('1.14.6','legacy')}
        with self.assertRaisesRegex(ValueError,'hdf5 would downgrade'):
            policy.protect_graphics_versions({'UNLINK':before,'LINK':after})

    def test_default_reconciliation_freezes_existing_builds_and_requires_requested_links(self):
        records=self.root/'record'
        args=['update','--prefix',str(self.prefix),'--add-defaults','--apply','--record-dir',str(records)]
        plan={'success':True,'actions':{'LINK':[dict(name='plotly',version='6.8.0',build_string='build')]}}
        inventory=({'python':'3.14.10','opencv':'5.1.0','numpy':'2.5.5'}, {}, {})
        with (patch.object(sys,'prefix',str(self.prefix)),patch.object(sys,'argv',args),
              patch.object(update.platform,'python_version',return_value='3.14.10'),
              patch.object(update,'missing_scientific_defaults',return_value=['plotly']),
              patch.object(update,'ownership',return_value=inventory),patch.dict(os.environ,{},clear=True),
              patch.object(update,'check_conda_files'),patch.object(update.subprocess,'run') as run,
              patch.object(update.subprocess,'check_output',side_effect=[json.dumps(plan),'','',json.dumps(plan)]) as solver,
              contextlib.redirect_stdout(io.StringIO())):
            update.main()
        commands=[entry.args[0] for entry in solver.call_args_list]
        self.assertIn('--freeze-installed',commands[0])
        self.assertIn('plotly',commands[0])
        self.assertIn('--offline',commands[3])
        self.assertNotIn('numpy',commands[0])
        self.assertNotIn('shap',commands[0])
        self.assertTrue(any('--offline' in entry.args[0] for entry in run.call_args_list))
        with self.assertRaisesRegex(ValueError,'replace installed'):
            update.validate_additions({'actions':{'LINK':[{'name':'numpy'}]}},inventory[0],['plotly'])
        with self.assertRaisesRegex(ValueError,'required packages: plotly'):
            update.validate_additions({'actions':{}},inventory[0],['plotly'])

    def test_native_update_keeps_python_and_graphical_opencv_in_conda(self):
        inventory=({'python':'3.14.10','opencv':'5.0.0','spyder':'6.1.8'}, {}, {})
        solved=json.dumps({'success':True,'actions':{'LINK':[dict(name='spyder',version='6.1.9',build_string='noarch')]}})
        with patch.object(sys,'prefix',str(self.prefix)),patch.object(sys,'argv',['update','--prefix',str(self.prefix),'--all']), \
                patch.object(update.platform,'python_version',return_value='3.14.10'), \
                patch.object(update,'ownership',return_value=inventory),patch.dict(os.environ,{},clear=True), \
                patch.object(update.subprocess,'check_output',return_value=solved) as solver, \
                patch.object(update.subprocess,'run') as apply,contextlib.redirect_stdout(io.StringIO()):
            update.main()
        for spec in ('--dry-run','--update-all','python=3.14','python-gil',policy.opencv_specs()[0],
                     'hdf5','spyder==6.1.9','spyder-kernels'):
            self.assertIn(spec,solver.call_args.args[0])
        self.spy_mock.assert_not_called()
        apply.assert_not_called()

    def test_opencv_upgrade_can_replace_hdf5_dependents_and_displays_the_downgrade(self):
        inventory=({'python':'3.14.10','opencv':'5.0.0','hdf5':'2.2.0','spyder':'6.1.8'}, {}, {})
        unlink=[dict(name='hdf5',version='2.2.0',build_string='new')]
        link=[dict(name='hdf5',version='1.14.6',build_string='old'),dict(name='spyder',version='6.1.9',build_string='noarch')]
        plan={'success':True,'actions':{'UNLINK':unlink,'LINK':link}}
        args=['update','--prefix',str(self.prefix),'--package','opencv']
        with (patch.object(sys,'prefix',str(self.prefix)), patch.object(sys,'argv',args),
              patch.object(update.platform,'python_version',return_value='3.14.10'),
              patch.object(update,'ownership',return_value=inventory), patch.dict(os.environ,{},clear=True),
              patch.object(update.subprocess,'check_output',return_value=json.dumps(plan)) as solver,
              contextlib.redirect_stdout(io.StringIO()) as output):
            update.main()
        command=solver.call_args.args[0]
        for spec in (policy.opencv_specs()[0],'h5py','netcdf4','spyder==6.1.9','spyder-kernels'):
            self.assertIn(spec,command)
        self.assertNotIn('--freeze-installed',command)
        self.assertIn('downgrade      hdf5: 2.2.0 new -> 1.14.6 old',output.getvalue())
        self.assertIn(update.conda_plan_token(update.conda_transaction(plan)),output.getvalue())

    def test_opencv_upgrade_refuses_a_changed_transaction_before_installing(self):
        inventory=({'python':'3.14.10','opencv':'5.0.0','spyder':'6.1.8'}, {}, {})
        plan={'success':True,'actions':{'LINK':[dict(name='opencv',version='5.1.0',build_string='qt6_build'),
                                              dict(name='spyder',version='6.1.9',build_string='noarch')]}}
        args=['update','--prefix',str(self.prefix),'--package','opencv','--apply','--record-dir',
              str(self.root/'record'),'--approved-conda-plan','0'*64]
        with (patch.object(sys,'prefix',str(self.prefix)), patch.object(sys,'argv',args),
              patch.object(update.platform,'python_version',return_value='3.14.10'),
              patch.object(update,'ownership',return_value=inventory), patch.dict(os.environ,{},clear=True),
              patch.object(update.subprocess,'check_output',return_value=json.dumps(plan)),
              patch.object(update.subprocess,'run') as apply,
              contextlib.redirect_stdout(io.StringIO())):
            with self.assertRaisesRegex(ValueError,'Review this OpenCV transaction'):
                update.main()
        apply.assert_not_called()
        self.assertFalse((self.root/'record').exists())


if __name__=='__main__':unittest.main()
