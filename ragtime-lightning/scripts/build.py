"""Make a self-contained ZIP using the same unmodified Python SDK as Ragtime Prop."""

import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / 'integrations/ragtime'
SDK = ROOT.parent / 'ragtime-prop/integrations/ragtime'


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
            'LICENSE-RAGTIME-SDK': SDK / 'LICENSE-RAGTIME-SDK',
        }
    )
    files.update({f'ragtime_plugin/{p.name}': p for p in (SDK / 'ragtime_plugin').glob('*.py')})
    with zipfile.ZipFile(out, 'w') as z:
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
