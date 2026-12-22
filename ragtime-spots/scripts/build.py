"""Make a self-contained ZIP using the same unmodified Python SDK as Ragtime Prop."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / 'integrations/ragtime'
SDK = ROOT.parent / 'ragtime-prop/integrations/ragtime'


def mqtt_wheel():
    wheel = ROOT / 'dist/paho_mqtt-2.1.0-py3-none-any.whl'
    if not wheel.exists():
        subprocess.run(
            [
                sys.executable,
                '-m',
                'pip',
                'download',
                '--no-deps',
                '--only-binary=:all:',
                '--dest',
                str(wheel.parent),
                'paho-mqtt==2.1.0',
            ],
            check=True,
        )
    if (
        hashlib.sha256(wheel.read_bytes()).hexdigest()
        != '6db9ba9b34ed5bc6b6e3812718c7e06e2fd7444540df2455d2c51bd58808feee'
    ):
        raise ValueError('Unexpected Paho wheel checksum')
    return wheel


def build(windows=False):
    meta = json.loads((PLUGIN / 'plugin.json').read_text())
    if windows:
        meta['run'] = ['py', '-3', 'main.py']
    name = meta['id']
    filename = f'{name}-{meta["version"]}' + ('-windows' if windows else '') + '.zip'
    out = ROOT / 'dist' / filename
    out.parent.mkdir(exist_ok=True)
    files = {p.name: p for p in PLUGIN.glob('*.py')}
    files.update(
        {
            'README.md': ROOT / 'README.md',
            'LICENSE': ROOT.parent / 'LICENSE',
            'LICENSE-PAHO': ROOT / 'LICENSE-PAHO',
            'LICENSE-RAGTIME-SDK': SDK / 'LICENSE-RAGTIME-SDK',
        }
    )
    files.update({f'ragtime_plugin/{p.name}': p for p in (SDK / 'ragtime_plugin').glob('*.py')})
    with zipfile.ZipFile(out, 'w') as z:
        with zipfile.ZipFile(mqtt_wheel()) as dep:
            for entry in dep.namelist():
                if entry.startswith('paho/') and entry.endswith('.py'):
                    info = zipfile.ZipInfo(f'{name}/{entry}')
                    info.external_attr = 0o100644 << 16
                    z.writestr(info, dep.read(entry), compress_type=zipfile.ZIP_DEFLATED)
        for key, path in sorted({**files, 'plugin.json': None}.items()):
            info = zipfile.ZipInfo(f'{name}/{key}')
            info.external_attr = 0o100644 << 16
            data = path.read_bytes() if path else (json.dumps(meta, indent=2) + '\n').encode()
            z.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(out) as z:
        if z.testzip() or f'{name}/ragtime_plugin/__init__.py' not in z.namelist():
            raise ValueError('Incomplete plugin archive')
    return out


if __name__ == '__main__':
    print(build())
    print(build(windows=True))
