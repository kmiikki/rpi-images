"""Run with /usr/bin/python3 in an ordinary user's graphical desktop session."""

import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import uuid


def graphical_check(root):
    import uno
    from com.sun.star.connection import NoConnectException
    from com.sun.star.lang import Locale
    from gi.repository import Gio

    pipe = 'pipe,name=rpi_images_' + uuid.uuid4().hex + ';urp;'
    pidfile = root / 'soffice.pid'
    process = subprocess.Popen([
        '/usr/bin/libreoffice', '-env:UserInstallation=' + (root / 'profile').as_uri(),
        '--norestore', '--nologo', '--nofirststartwizard', '--nodefault',
        '--pidfile=' + str(pidfile), '--accept=' + pipe,
    ])
    local = uno.getComponentContext()
    resolver = local.ServiceManager.createInstanceWithContext('com.sun.star.bridge.UnoUrlResolver', local)
    while True:
        if process.poll() is not None:
            raise RuntimeError(f'LibreOffice exited before opening a window (status {process.returncode})')
        try:
            context = resolver.resolve('uno:' + pipe + 'StarOffice.ComponentContext')
            break
        except NoConnectException:
            time.sleep(0.2)

    def service(name):
        return context.ServiceManager.createInstanceWithContext(name, context)

    desktop = service('com.sun.star.frame.Desktop')
    sample = 'Finnish test: ääkköset 123'
    # Closing the last document may exit LibreOffice. Open both target windows
    # first, then retain their reopened files until all UNO checks finish.
    targets = []
    for kind, factory, suffix in [('Calc', 'scalc', 'ods'), ('Writer', 'swriter', 'odt')]:
        entry = Gio.DesktopAppInfo.new('libreoffice-' + kind.lower() + '.desktop')
        if not entry or not entry.should_show():
            raise RuntimeError(f'{kind} desktop menu entry unavailable')
        document = desktop.loadComponentFromURL('private:factory/' + factory, '_blank', 0, ())
        if not document or not document.CurrentController.Frame.ContainerWindow.isVisible():
            raise RuntimeError(f'{kind} did not open a visible document window')
        targets.append((kind, suffix, document))

    for kind, suffix, document in targets:
        if kind == 'Calc':
            document.Sheets[0].getCellRangeByName('A1').String = sample
        else:
            document.Text.String = sample
        url = (root / ('sample.' + suffix)).as_uri()
        document.storeAsURL(url, ())
        document.close(True)
        reopened = desktop.loadComponentFromURL(url, '_blank', 0, ())
        observed = reopened.Sheets[0].getCellRangeByName('A1').String if kind == 'Calc' else reopened.Text.String
        if observed != sample:
            raise RuntimeError(f'{kind} reopened different document content')
        print(f'PASS {kind} menu entry, visible window, save and reopen ({suffix})', flush=True)

    maps = Path('/proc', str(int(pidfile.read_text())), 'maps').read_text()
    if '/libvclplug_gtk3lo.so' not in maps:
        raise RuntimeError('GTK3 VCL plugin was not loaded by the graphical process')
    print('PASS GTK3 VCL plugin loaded', flush=True)
    provider = service('com.sun.star.configuration.ConfigurationProvider')
    language = provider.Locale.Language
    if language != 'en':
        raise RuntimeError(f'Expected an English UI, observed {language!r}')
    print('PASS English UI locale', flush=True)
    linguistics = service('com.sun.star.linguistic2.LinguServiceManager')
    finnish = Locale('fi', 'FI', '')
    checkers = linguistics.getConfiguredServices('com.sun.star.linguistic2.SpellChecker', finnish)
    voikko = next((name for name in checkers if 'voikko' in name.lower()), None)
    if not voikko:
        raise RuntimeError(f'Voikko unavailable for Finnish: {checkers}')
    spell = service(voikko)
    if not spell.isValid('kissa', finnish, ()) or spell.isValid('kizzzsa', finnish, ()):
        raise RuntimeError('Finnish spellchecking gave an unexpected result')
    print('PASS Finnish Voikko spellchecking', flush=True)
    if not desktop.terminate():
        raise RuntimeError('LibreOffice did not close its saved test documents and exit')
    return process.wait(timeout=10)


def main():
    if os.geteuid() == 0 or not (os.environ.get('WAYLAND_DISPLAY') or os.environ.get('DISPLAY')):
        sys.exit('Run from a non-root graphical desktop with python3-uno installed.')
    if len(sys.argv) == 3 and sys.argv[1] == '--worker':
        return graphical_check(Path(sys.argv[2]))
    with tempfile.TemporaryDirectory(prefix='rpi-office-gui-') as name:
        root = Path(name)
        env = dict(os.environ, TMPDIR=name, XDG_CONFIG_HOME=name + '/config',
                   XDG_CACHE_HOME=name + '/cache', XDG_DATA_HOME=name + '/data', GSETTINGS_BACKEND='memory')
        worker = subprocess.Popen([sys.executable, '-IB', __file__, '--worker', name],
                                  env=env, start_new_session=True)
        try:
            return worker.wait(timeout=90)
        finally:
            # Only processes started for this private test profile share its group.
            try:
                os.killpg(worker.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            worker.wait()


if __name__ == '__main__':
    sys.exit(main())
