"""Verify the managed lab314 files and startup with synthetic Python paths."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import venv

INSTALL = Path(__file__).resolve().parents[1]/'install'
sys.path.insert(0, str(INSTALL))
from lab314_isolation import ENV, ENV_FILE, install_isolation, isolation_files, managed_import


class IsolationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.prefix = self.root/'prefix'
        (self.prefix/'conda-meta').mkdir(parents=True)

    def test_foreign_files_variables_and_symlinks_are_preserved(self):
        path = self.prefix/ENV_FILE
        path.parent.mkdir(parents=True)
        foreign = path.with_name('operator.json')
        foreign.write_text('{"PYTHONPATH":"/operator"}\n')
        with self.assertRaisesRegex(ValueError, 'Conflicting lab314 variables'):
            install_isolation(self.prefix)
        self.assertFalse((self.prefix/'pyvenv.cfg').exists())
        foreign.unlink()
        (self.prefix/'pyvenv.cfg').symlink_to(self.root/'foreign')
        with self.assertRaisesRegex(ValueError, 'requires review'):
            install_isolation(self.prefix)
        self.assertTrue((self.prefix/'pyvenv.cfg').is_symlink())
        self.assertFalse(path.exists())

    def test_origin_guard_refuses_to_execute_shadow_module(self):
        module = 'lab314_provenance_fixture'
        (self.root/f'{module}.py').write_text('raise RuntimeError("shadow executed")\n')
        sys.path.insert(0, str(self.root))
        self.addCleanup(sys.path.remove, str(self.root))
        with self.assertRaisesRegex(ValueError, 'external import origin'):
            managed_import(module, self.prefix)

    def test_plain_python_disables_the_user_site_before_processing_pth(self):
        venv.EnvBuilder(with_pip=False).create(self.prefix)
        (self.prefix/'pyvenv.cfg').unlink()
        self.assertTrue(install_isolation(self.prefix))
        self.assertFalse(install_isolation(self.prefix))
        self.assertEqual(isolation_files(self.prefix), {})
        env = dict(os.environ, PYTHONUSERBASE=str(self.root/'userbase'))
        for name in ('PYTHONNOUSERSITE', 'PYTHONPATH', 'PYTHONHOME'):
            env.pop(name, None)
        python = self.prefix/'bin/python'
        user_site = Path(subprocess.check_output(
            [python, '-B', '-c', 'import site; print(site.getusersitepackages())'], env=env, text=True).strip())
        self.assertTrue(user_site.is_relative_to(self.root))
        user_site.mkdir(parents=True)
        marker = self.root/'executed'
        (user_site/'shadow.pth').write_text(f'import pathlib; pathlib.Path({str(marker)!r}).touch()\n')
        subprocess.run([python, '-B', '-c', 'import site; assert site.ENABLE_USER_SITE is False'],
                       env=env, check=True)
        self.assertFalse(marker.exists())

    @unittest.skipUnless(shutil.which('micromamba'), 'Micromamba unavailable for activation test')
    def test_activation_clears_and_restores_python_variables(self):
        install_isolation(self.prefix)
        (self.prefix/'conda-meta/history').touch()
        cmd = '''
eval "$("$1" shell hook --shell bash --root-prefix "$2")"
export PYTHONPATH=/synthetic/path PYTHONHOME=/synthetic/home PYTHONUSERBASE=/synthetic/userbase
micromamba activate "$3"
[[ $PYTHONNOUSERSITE == 1 && $JUPYTER_PREFER_ENV_PATH == 1 ]]
[[ -z $PYTHONPATH && -z $PYTHONHOME && -z $PYTHONUSERBASE ]]
micromamba deactivate
[[ $PYTHONPATH == /synthetic/path && $PYTHONHOME == /synthetic/home && $PYTHONUSERBASE == /synthetic/userbase ]]
'''
        subprocess.run(['bash', '-ec', cmd, 'fixture', shutil.which('micromamba'),
                        self.root/'mamba', self.prefix], check=True, timeout=30)
        self.assertEqual(ENV['JUPYTER_PREFER_ENV_PATH'], '1')
