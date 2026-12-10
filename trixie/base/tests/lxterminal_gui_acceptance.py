"""Measure LXTerminal zoom in a private labwc session as an ordinary user.

Run with Raspberry Pi OS /usr/bin/python3 -IB. The optional argument is the
path to libreoffice_gui_acceptance.py for a combined additional-account test.
"""

import array
import configparser
import os
from pathlib import Path
import pwd
import shlex
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time

PYTHON = '/usr/bin/python3'


class SeatKeyboard:
    """Send evdev codes through the private compositor using its actual seat keymap."""

    def __init__(self):
        self.socket = socket.socket(socket.AF_UNIX)
        self.socket.settimeout(4)
        self.socket.connect(os.path.join(os.environ['XDG_RUNTIME_DIR'], os.environ['WAYLAND_DISPLAY']))
        self.fds = []
        self.request(1, 1, self.words(2))  # wl_display.get_registry
        self.request(1, 0, self.words(3))  # wl_display.sync
        interfaces = {}
        while True:
            obj, opcode, body = self.event()
            if obj == 3:
                break
            if obj == 2 and opcode == 0:  # wl_registry.global
                name, length = struct.unpack_from('=II', body)
                interfaces[body[8:8+length-1].decode()] = name

        for obj, interface in [(4, 'wl_seat'), (5, 'zwp_virtual_keyboard_manager_v1')]:
            encoded = interface.encode() + b'\0'
            padded = encoded.ljust((len(encoded)+3)//4*4, b'\0')
            self.request(2, 0, self.words(interfaces[interface], len(encoded)) + padded + self.words(1, obj))
        self.request(4, 1, self.words(6))  # wl_seat.get_keyboard
        while True:
            obj, opcode, body = self.event()
            if obj == 6 and opcode == 0:  # wl_keyboard.keymap(format, fd, size)
                if len(self.fds) != 1 or struct.unpack_from('=I', body)[0] != 1:
                    raise RuntimeError('Expected an XKB seat keymap')
                self.request(5, 0, self.words(4, 7))  # create_virtual_keyboard(seat, id)
                self.request(7, 0, body, self.fds)  # zwp_virtual_keyboard_v1.keymap
                os.close(self.fds.pop())
                return

    @staticmethod
    def words(*values):
        return struct.pack(f'={len(values)}I', *values)

    def request(self, obj, opcode, body, fds=()):
        msg = self.words(obj, ((len(body)+8)<<16) | opcode) + body
        control = [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array('i', fds))] if fds else []
        if self.socket.sendmsg([msg], control) != len(msg):
            raise RuntimeError('Incomplete Wayland request')

    def receive(self, size):
        if not size:
            return b''
        data, control, _, _ = self.socket.recvmsg(size, socket.CMSG_SPACE(4), socket.MSG_WAITALL)
        for level, kind, value in control:
            if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
                self.fds.extend(array.array('i', value))
        if len(data) != size:
            raise RuntimeError('Incomplete Wayland event')
        return data

    def event(self):
        obj, size_opcode = struct.unpack('=II', self.receive(8))
        opcode = size_opcode & 0xffff
        data = self.receive((size_opcode>>16)-8)
        if obj == 1 and opcode == 0:
            raise RuntimeError(f'Wayland display error: {data!r}')
        return obj, opcode, data

    def shortcut(self, code):
        def key(code, pressed):
            timestamp = int(time.monotonic()*1000) & 0xffffffff
            self.request(7, 1, self.words(timestamp, code, pressed))

        key(29, 1)  # Linux KEY_LEFTCTRL
        self.request(7, 2, self.words(4, 0, 0, 0))  # depressed Control
        key(code, 1)
        key(code, 0)
        key(29, 0)
        self.request(7, 2, self.words(0, 0, 0, 0))


def measure(root):
    import fcntl
    import termios

    with open('/dev/tty', 'rb') as device:
        for _ in range(300):
            rows, columns, _, _ = struct.unpack('HHHH', fcntl.ioctl(device, termios.TIOCGWINSZ, bytes(8)))
            path = root/'cells.tmp'
            path.write_text(f'{rows} {columns}')
            path.replace(root/'cells')
            time.sleep(0.1)


def in_session(root, office=None):
    if os.environ.get('XDG_RUNTIME_DIR') != str(root/'runtime'):
        raise RuntimeError('Expected a private compositor')
    keyboard = Path(__file__).with_name('labwc_keyboard_acceptance.py')
    subprocess.run([PYTHON, '-IB', keyboard], check=True, timeout=15)
    if office:
        subprocess.run([PYTHON, '-IB', office], check=True, timeout=100)
    child = shlex.join([PYTHON,'-IB',str(Path(__file__).resolve()),'--measure',str(root)])
    proc = subprocess.Popen(['lxterminal', '--no-remote', '-e', child],
                            env=dict(os.environ, GDK_BACKEND='wayland', SHELL='/bin/bash'))
    def cells():
        return tuple(map(int, (root/'cells').read_text().split()))

    def wait_for(predicate):
        result = None
        for _ in range(50):
            if proc.poll() is not None:
                raise RuntimeError(f'LXTerminal exited early ({proc.returncode})')
            if (root/'cells').is_file():
                result = cells()
                if predicate(result):
                    return result
            time.sleep(0.1)
        raise RuntimeError(f'LXTerminal rows/columns did not change as expected: {result}')

    # Reuse the compositor's physical-seat keymap so GTK resolves the same
    # hardware keycodes as the Finnish keyboard under test.
    keyboard = SeatKeyboard()

    try:
        wait_for(lambda size: size[0] > 5)
        time.sleep(0.6)
        base = cells()
        keyboard.shortcut(12)
        zoomed = wait_for(lambda size: size[0]<base[0] or size[1]<base[1])
        keyboard.shortcut(53)
        wait_for(lambda size: size == base)
        keyboard.shortcut(53)
        small = wait_for(lambda size: size[0]>base[0] or size[1]>base[1])
        keyboard.shortcut(11)
        wait_for(lambda size: size == base)
        print(f'PASS LXTerminal rows/columns base={base}, Ctrl+plus={zoomed}, Ctrl+minus={small}, Ctrl+0={base}', flush=True)
        (root/'passed').touch()
    finally:
        keyboard.socket.close()
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=5)


def session(office=None):
    if os.geteuid() == 0:
        raise ValueError('Run as the ordinary account whose settings are being checked.')
    home = Path(pwd.getpwuid(os.geteuid()).pw_dir)
    with tempfile.TemporaryDirectory(prefix='rpi-terminal-gui-') as name:
        root = Path(name)
        config = root/'config'
        for part in ('runtime', 'home', 'config/labwc', 'config/lxterminal'):
            (root/part).mkdir(mode=0o700, parents=True)
        # Exclude desktop startup applications and never edit a user's actual preferences.
        (config/'labwc/autostart').write_text('#!/bin/sh\n')
        (config/'labwc/rc.xml').write_text(
            '<labwc_config><windowRules><windowRule identifier="*lxterminal*">'
            '<action name="Maximize"/></windowRule></windowRules></labwc_config>')
        labwc = home/'.config/labwc'
        for src in [labwc/'environment', *sorted((labwc/'environment.d').glob('*.env'))]:
            if src.is_file():
                dest = config/'labwc'/src.relative_to(labwc)
                dest.parent.mkdir(exist_ok=True)
                lines = [line for line in src.read_text().splitlines() if line.startswith('XKB_DEFAULT_')]
                dest.write_text(''.join(line+'\n' for line in lines))
        # Keep the effective bindings and font for measurement, excluding unrelated settings.
        terminal = configparser.ConfigParser(interpolation=None, strict=False)
        terminal.read(home/'.config/lxterminal/lxterminal.conf')
        isolated = configparser.ConfigParser(interpolation=None)
        isolated['shortcut'] = {key:terminal.get('shortcut', key) for key in
                                ('zoom_in_accel','zoom_out_accel','zoom_reset_accel')}
        if terminal.has_option('general','fontname'):
            isolated['general'] = {'fontname':terminal.get('general','fontname')}
        with (config/'lxterminal/lxterminal.conf').open('w') as stream:
            isolated.write(stream, space_around_delimiters=False)
        env = dict(PATH='/usr/bin:/bin', HOME=str(root/'home'), XDG_CONFIG_HOME=str(config),
                   XDG_RUNTIME_DIR=str(root/'runtime'), LANG='en_GB.UTF-8', XDG_CACHE_HOME=str(root/'cache'),
                   WLR_BACKENDS='headless', WLR_HEADLESS_OUTPUTS='1', WLR_RENDERER='pixman',
                   WLR_LIBINPUT_NO_DEVICES='1', LABWC_UPDATE_ACTIVATION_ENV='0',
                   GIO_USE_VFS='local', GIO_USE_VOLUME_MONITOR='unix', GVFS_DISABLE_FUSE='1')
        argv = [PYTHON, '-IB', str(Path(__file__).resolve()), '--nest', str(root)]
        if office:
            argv.append(office)
        proc = subprocess.Popen(['dbus-run-session', '--', 'labwc', '-S', shlex.join(argv)],
                                env=env, cwd=root/'home', start_new_session=True)
        try:
            status = proc.wait(timeout=130)
            if status or not (root/'passed').is_file():
                raise RuntimeError(f'Private desktop test failed (compositor status {status})')
        finally:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            proc.wait(timeout=5)


if __name__ == '__main__':
    if sys.argv[1:2] == ['--measure']:
        measure(Path(sys.argv[2]))
        sys.exit(0)
    if sys.argv[1:2] == ['--nest']:
        # The X11 backend supplies a keyboard seat. The outer renderer isolates X input.
        env = dict(os.environ, WLR_BACKENDS='headless,x11', WLR_X11_OUTPUTS='1')
        argv = [PYTHON, '-IB', str(Path(__file__).resolve()), '--worker', *sys.argv[2:]]
        sys.exit(subprocess.run(['labwc', '-S', shlex.join(argv)], env=env, timeout=120).returncode)
    if sys.argv[1:2] == ['--worker']:
        in_session(Path(sys.argv[2]), *sys.argv[3:])
    else:
        session(*sys.argv[1:])
