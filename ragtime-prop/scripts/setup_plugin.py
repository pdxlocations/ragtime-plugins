#!/usr/bin/env python3
"""Bundle a renderer compatible with CPython 3.10+ on this OS/architecture."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
if __name__ == '__main__':
    if sys.version_info < (3, 10):
        raise SystemExit('Setup requires Python 3.10 or newer.')
    parent = ROOT / 'integrations/ragtime'
    with tempfile.TemporaryDirectory(dir=parent) as temporary:
        vendor = Path(temporary) / 'vendor'
        # New Python versions may otherwise select a wheel that older plugin
        # launchers cannot load. Select the renderer's stable 3.10 ABI instead.
        subprocess.run([sys.executable, '-m', 'pip', 'install',
                        '--only-binary=:all:', '--python-version', '3.10',
                        '--implementation', 'cp', '--abi', 'abi3',
                        '--target', str(vendor),
                        '-r', str(ROOT / 'requirements.txt')], check=True)
        subprocess.run([sys.executable, '-c',
                        'import sys; sys.path.insert(0, sys.argv[1]); import resvg_py; '
                        'resvg_py.svg_to_bytes(svg_string=\'<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>\')',
                        str(vendor)], check=True)
        destination = parent / 'vendor'
        if destination.exists():
            shutil.rmtree(destination)
        shutil.move(str(vendor), destination)
    print('Ready: Ragtime > Settings > Plugins > Install plugin...')
    print(parent / 'plugin.json')
    print('Ragtime must launch the plugin with CPython 3.10 or newer.')
