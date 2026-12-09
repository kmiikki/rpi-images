"""Configure bounded persistent storage for the default system journal."""
import json
import re

DROP_IN = '/etc/systemd/journald.conf.d/60-rpi-images.conf'
DEFAULTS = {'Storage': 'persistent', 'SystemMaxUse': '200M'}


def settings(host):
    result = host.probe(['systemd-analyze', 'cat-config', '--tldr', 'systemd/journald.conf'])
    if result.returncode:
        raise ValueError('Cannot read the effective journald configuration')
    values = {}
    local = set()
    source = section = ''
    for line in result.stdout.splitlines():
        line = line.strip()
        if line.startswith('# /'):
            source, section = line[2:], ''
        elif line.startswith('['):
            section = line
        elif section == '[Journal]' and '=' in line:
            key, value = (part.strip() for part in line.split('=', 1))
            if key in DEFAULTS:
                values[key] = value
                if source != DROP_IN and source.startswith(('/etc/', '/run/', '/usr/local/')):
                    local.add(key)
    return values, local


def definition(host):
    _, local = settings(host)
    return ('[Journal]\n' + ''.join(f'{key}={value}\n' for key, value in DEFAULTS.items()
                                    if key not in local)).encode()


def current_boot_on_disk(host, store):
    machine = store.path('/etc/machine-id').read_text().strip()
    if not re.fullmatch('[a-f0-9]{32}', machine):
        raise ValueError('Invalid machine ID for the system journal')
    result = host.probe(['journalctl', '--directory', f'/var/log/journal/{machine}', '--boot=0',
                         '--lines=1', '--output=json', '--no-pager', '--output-fields=_BOOT_ID'])
    boot = store.path('/proc/sys/kernel/random/boot_id').read_text().strip().replace('-', '')
    return result.returncode == 0 and any(json.loads(row).get('_BOOT_ID') == boot
                                          for row in result.stdout.splitlines() if row.startswith('{'))


def verify(host, store):
    values, _ = settings(host)
    storage = values.get('Storage') or 'auto'
    limit = values.get('SystemMaxUse') or 'systemd default'
    detail = f'Storage={storage}, SystemMaxUse={limit}'
    if host.probe(['systemctl', 'is-active', '--quiet', 'systemd-journald.service']).returncode:
        return f'FAIL journal: systemd-journald is inactive ({detail})'
    if storage in ('none', 'volatile'):
        return f'LIMITED journal: active configuration selects {detail}'
    if not current_boot_on_disk(host, store):
        return f'FAIL journal: no current-boot entry readable on disk ({detail})'
    return f'PASS journal: current-boot entry read from persistent storage ({detail})'
