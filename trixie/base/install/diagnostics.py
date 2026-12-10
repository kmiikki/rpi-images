"""Persistent installer diagnostics without logging the process environment."""

from collections import deque
from datetime import datetime
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import sys
import termios

from installation_state import secure_directory

SECRET = re.compile(r"""(?i)(\b(?:password|passwd|token|api[_-]?key|secret|authorization)["']?\s*[=:]\s*)(?:bearer\s+)?(?:"[^"]*"|'[^']*'|[^\s&;,]+)""")
URL_AUTH = re.compile(r'(?i)([a-z][a-z0-9+.-]*://)[^\s/@]+@')
URL_CONDA_TOKEN = re.compile(r'(?i)(https?://[^\s/]+/t/)[^/\s]+')


def redact(value):
    return SECRET.sub(r'\1[redacted]', URL_CONDA_TOKEN.sub(r'\1[redacted]', URL_AUTH.sub(r'\1[redacted]@', str(value))))


def apt_progress(line, counts):
    """Condense known repetitive dpkg messages. All other output remains visible."""
    if re.fullmatch(r'Selecting previously unselected package [\w.+:-]+\.|Preparing to unpack .+\.deb \.\.\.',line):
        return None
    phase = re.match(r'^(Unpacking|Setting up) ([\w.+:-]+) \(',line)
    if phase:
        key, package = phase.groups()
        counts[key] = counts.get(key,0) + 1
        if counts[key] == 1 or counts[key] % 10 == 0:
            return f'{key} package {counts[key]}: {package}'
        return None
    return line


def import_origin(line):
    return re.match(r'^IMPORT [\w.]+: /',line) is not None


class CommandFailure(subprocess.CalledProcessError):
    def __init__(self, code, command, tail, log):
        super().__init__(code, command)
        self.tail = tail
        self.log = log

    def __str__(self):
        output = '\n'.join(self.tail) or '(No output was received.)'
        return f'Command failed ({self.returncode}): {shlex.join(self.cmd)}\n{output}\nDiagnostic log: {self.log}'


class Log:
    def __init__(self, state_directory):
        directory = state_directory/'logs'
        secure_directory(directory, create=True)
        fd, path = tempfile.mkstemp(prefix='install-'+datetime.now().strftime('%Y%m%d-%H%M%S')+'-', suffix='.log', dir=directory)
        self.path = Path(path)
        self.stream = os.fdopen(fd,'w',encoding='utf-8',buffering=1)
        self.stage = 'startup'

    def close(self):
        try:
            self.flush()
        finally:
            self.stream.close()

    def flush(self):
        self.stream.flush()
        os.fsync(self.stream.fileno())

    def note(self, text):
        self.stream.write(redact(text)+'\n')

    def run(self, command, env, capture=False, **kwargs):
        command = [str(item) for item in command]
        apt = Path(command[0]).name in ('apt','apt-get')
        compact = apt and not capture and bool({'install','full-upgrade'} & set(command)) and '--simulate' not in command
        counts = {}
        if apt:
            command[1:1] = ['-o','Dpkg::Use-Pty=0','-o','Dpkg::Progress-Fancy=0']
        safe = [redact(item) for item in command]
        self.note(f'[{self.stage}] $ {shlex.join(safe)}')
        tail = deque(maxlen=28)
        captured=[]
        log_error=None

        def record(line):
            nonlocal log_error
            if log_error is None:
                try:
                    self.note(line)
                except OSError as error:
                    log_error=error

        tty = termios.tcgetattr(0) if os.isatty(0) else None
        try:
            with subprocess.Popen(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  text=True, errors='replace', **kwargs) as proc:
                try:
                    for line in proc.stdout:
                        clean=redact(line.rstrip('\r\n'))
                        if clean.strip():
                            tail.append(clean[:2000])
                        record(clean)
                        if capture:
                            captured.append(clean+'\n')
                        else:
                            if import_origin(clean):
                                continue
                            if compact:
                                clean=apt_progress(clean,counts)
                                if clean is None:
                                    continue
                            end='\n'
                            if sys.stdout.isatty():
                                flags=termios.tcgetattr(sys.stdout.fileno())[1]
                                if not (flags & termios.OPOST and flags & termios.ONLCR):
                                    end='\r\n'
                            print(clean,end=end,flush=True)
                    code=proc.wait()
                except BaseException:
                    if proc.poll() is None:
                        proc.terminate()
                        try:
                            proc.wait(timeout=3)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                    record(f'[{self.stage}] interrupted while forwarding output')
                    raise
        except OSError as error:
            code=1
            tail.append(redact(error))
            record(f'Unable to run command: {error}')
        finally:
            if tty is not None:
                termios.tcsetattr(0,termios.TCSANOW,tty)
        record(f'[{self.stage}] exit {code}')
        if log_error is None:
            try:
                self.flush()
            except OSError as error:
                log_error=error
        if log_error is not None:
            tail.append(f'Diagnostic log could not be completed: {redact(log_error)}')
        if code:
            raise CommandFailure(code,safe,list(tail),self.path)
        if log_error is not None:
            raise log_error
        return subprocess.CompletedProcess(command,code,''.join(captured) if capture else None,'')
