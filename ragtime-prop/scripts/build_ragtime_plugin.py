#!/usr/bin/env python3
"""Build an installable plugin ZIP with the vendored SDK and optional renderer."""
import argparse
import json
from pathlib import Path
import platform
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / 'integrations/ragtime'

def build(output=None, windows=False):
    manifest = json.loads((PLUGIN / 'plugin.json').read_text())
    if windows:
        manifest['run'] = ['py', '-3', 'main.py']
    # Binary renderer wheels are tied to the build machine's OS/architecture.
    bundled = (PLUGIN / 'vendor/resvg_py').exists()
    suffix = platform.system().lower() + '-' + platform.machine().lower() if bundled else 'source'
    if bundled and windows != (platform.system() == 'Windows'):
        raise ValueError('Build a bundled Windows plugin on Windows; Unix plugin on Unix.')
    out = output or ROOT / 'dist' / ('ragtime-prop-' + manifest['version'] + '-' + suffix + '.zip')
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        readme = zipfile.ZipInfo('ragtime-prop/README.md', (2026, 1, 1, 0, 0, 0))
        readme.external_attr = 0o100644 << 16
        readme_text = (ROOT / 'README.md').read_text().replace('(../LICENSE)', '(LICENSE)')
        readme_text = readme_text.replace('(integrations/ragtime/THIRD_PARTY_NOTICES.md)', '(THIRD_PARTY_NOTICES.md)')
        archive.writestr(readme, readme_text.encode(), compress_type=zipfile.ZIP_DEFLATED)
        for path in sorted(PLUGIN.rglob('*')):
            relative = path.relative_to(PLUGIN)
            if path.is_symlink():
                raise ValueError('Refusing symlink: ' + str(path))
            if not path.is_file() or any(p.startswith('.') or p == '__pycache__' for p in relative.parts):
                continue
            if path.suffix in {'.pyc', '.pyo'}:
                continue
            data = (json.dumps(manifest, indent=2) + '\n').encode() if relative.as_posix() == 'plugin.json' else path.read_bytes()
            info = zipfile.ZipInfo('ragtime-prop/' + relative.as_posix(), (2026, 1, 1, 0, 0, 0))
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(out) as archive:
        if archive.testzip():
            raise ValueError('ZIP integrity check failed')
    print(out)
    if not bundled:
        print('Source archive: resvg-py must be installed in the Python used by Ragtime.')
    return out

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--windows', action='store_true')
    args = parser.parse_args()
    build(args.output, args.windows)
