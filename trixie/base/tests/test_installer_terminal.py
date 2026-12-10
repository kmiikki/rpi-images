"""Exercise the logger with shared terminal input/output and piped child output."""
import errno
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import pty
import subprocess
import sys
import tempfile
import termios
import unittest

INSTALL = Path(__file__).resolve().parents[1]/'install'

DRIVER = """
from pathlib import Path
import os, sys
from diagnostics import CommandFailure, Log
log = Log(Path(sys.argv[1]))
try:
    log.run([sys.argv[2], sys.argv[3]], os.environ)
except CommandFailure as error:
    sys.exit(error.returncode)
except KeyboardInterrupt:
    sys.exit(130)
finally:
    log.close()
"""

CHILD = """#!/usr/bin/python3
import os, signal, sys, termios, time
assert sys.argv[1:5] == ['-o', 'Dpkg::Use-Pty=0', '-o', 'Dpkg::Progress-Fancy=0']
assert os.isatty(0) and not os.isatty(1) and not os.isatty(2)
attrs = termios.tcgetattr(0)
attrs[1] &= ~termios.OPOST
termios.tcsetattr(0, termios.TCSANOW, attrs)
os.write(1, b'Unpacking example\\r\\n')
os.write(2, b'Setting up example\\rprocessed trigger\\n')
if sys.argv[-1] == 'interrupt':
    time.sleep(.1)
    os.kill(os.getppid(), signal.SIGINT)
    time.sleep(10)
sys.exit(int(sys.argv[-1]))
"""


class TerminalTests(unittest.TestCase):
    def test_large_apt_transaction_keeps_warnings_visible_and_complete_log(self):
        sys.path.insert(0,str(INSTALL))
        self.addCleanup(sys.path.remove,str(INSTALL))
        from diagnostics import CommandFailure, Log
        with tempfile.TemporaryDirectory() as tmp:
            apt=Path(tmp)/'apt-get'
            apt.write_text('#!/bin/sh\nfor n in 1 2 3 4 5 6 7 8 9 10 11; do\n'
                           '  echo "Selecting previously unselected package p$n."\n'
                           '  echo "Unpacking p$n (1.0) ..."\n'
                           'done\necho "dpkg: warning: test warning" >&2\nexit 17\n')
            apt.chmod(0o700)
            log=Log(Path(tmp))
            self.addCleanup(log.close)
            with redirect_stdout(io.StringIO()) as output,self.assertRaises(CommandFailure) as failure:
                log.run([apt,'install','p1'],os.environ)
            self.assertEqual(failure.exception.returncode,17)
            self.assertIn('Unpacking package 10: p10',output.getvalue())
            self.assertIn('dpkg: warning: test warning',output.getvalue())
            self.assertNotIn('p11',output.getvalue())
            self.assertIn('Unpacking p11 (1.0) ...',log.path.read_text())

    def test_scientific_import_evidence_stays_in_log_and_failures_stay_visible(self):
        sys.path.insert(0,str(INSTALL))
        self.addCleanup(sys.path.remove,str(INSTALL))
        from diagnostics import Log
        with tempfile.TemporaryDirectory() as tmp:
            log=Log(Path(tmp))
            self.addCleanup(log.close)
            with redirect_stdout(io.StringIO()) as output:
                log.run(['printf','%s\n','IMPORT numpy: /opt/lab314/numpy','IMPORT cv2: failed'],os.environ)
            self.assertEqual(output.getvalue().strip(),'IMPORT cv2: failed')
            self.assertIn('IMPORT numpy: /opt/lab314/numpy\n',log.path.read_text())

    def test_alignment_logging_exit_and_restoration(self):
        for mode,expected in [('0',0),('17',17),('interrupt',130)]:
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                apt=Path(tmp)/'apt-get'
                apt.write_text(CHILD)
                apt.chmod(0o700)
                master,slave=pty.openpty()
                try:
                    before=termios.tcgetattr(slave)
                    result=subprocess.run([sys.executable,'-B','-c',DRIVER,tmp,str(apt),mode],
                                          cwd=INSTALL,stdin=slave,stdout=slave,stderr=slave,timeout=8)
                    self.assertEqual(termios.tcgetattr(slave),before)
                    self.assertEqual(result.returncode,expected)
                    os.close(slave)
                    slave=None
                    output=bytearray()
                    try:
                        while chunk:=os.read(master,4096):
                            output.extend(chunk)
                    except OSError as error:
                        if error.errno!=errno.EIO:
                            raise
                finally:
                    os.close(master)
                    if slave is not None:
                        os.close(slave)
                lines=['Unpacking example','Setting up example','processed trigger']
                self.assertEqual(output, ('\r\n'.join(lines)+'\r\n').encode())
                log,=(Path(tmp)/'logs').glob('*.log')
                records=log.read_text().splitlines()
                for line in lines:
                    self.assertEqual(records.count(line),1)
                self.assertIn('interrupted' if mode=='interrupt' else f'exit {expected}', records[-1])
