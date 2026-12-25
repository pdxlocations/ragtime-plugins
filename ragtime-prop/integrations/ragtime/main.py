"""Ragtime plugin entry point. stdout is reserved for the SDK's JSON-RPC."""
from pathlib import Path
import os
import shutil
import subprocess
import sys

vendor = Path(__file__).resolve().parent / 'vendor'
if vendor.is_dir():
    sys.path.insert(0, str(vendor))


def ensure_renderer_runtime():
    """Handle GUI hosts whose cached launcher resolves to an older Python."""
    try:
        import resvg_py
        return
    except ImportError:
        pass
    # Probe without writing to the host's protocol stream. exec preserves the
    # host's stdin/stdout pipes and process ID; no background plugin is left.
    candidates = [shutil.which('python3'), '/usr/local/bin/python3',
                  '/opt/homebrew/bin/python3']
    seen = {str(Path(sys.executable).resolve())}
    probe = ('import sys; assert sys.version_info >= (3, 10); '
             'sys.path.insert(0, sys.argv[1]); import resvg_py')
    for candidate in candidates:
        if not candidate or not Path(candidate).is_file():
            continue
        resolved = str(Path(candidate).resolve())
        if resolved in seen:
            continue
        seen.add(resolved)
        try:
            result = subprocess.run([candidate, '-c', probe, str(vendor)],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if result.returncode == 0:
            os.execv(candidate, [candidate] + sys.argv)
    # Keep the tab available so charts.py can show its actionable error.


if __name__ == '__main__':
    ensure_renderer_runtime()
    from ragtime_prop.app import make_plugin
    from ragtime_prop.recent import log_path
    raise SystemExit(make_plugin(log_path=log_path(os.environ.get('RAGTIME_DATA_DIR'))).run())
