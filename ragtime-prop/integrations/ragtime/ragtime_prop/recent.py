"""Read station locations and activity from Ragtime's local Recent Work log."""
from datetime import datetime
from pathlib import Path
import re

from ragtime_plugin import globus

SPAN = 14 * 86400
MAX_BYTES = 8 * 1024 * 1024


def log_path(folder):
    if folder:
        path = Path(folder)
        if path.name == 'ragtime-prop' and path.parent.name == 'plugin-data':
            return path.parent.parent / 'paths.log'


def read(path, now):
    # Bound memory and read only complete records, including during an append.
    if path.is_symlink() or not path.is_file():
        return {}
    with path.open('rb') as stream:
        size = stream.seek(0, 2)
        stream.seek(max(0, size - MAX_BYTES))
        if size > MAX_BYTES:
            stream.readline(MAX_BYTES)
        lines = stream.read(MAX_BYTES).split(b'\n')[:-1]
    stations = {}
    for line in lines:
        fields = line.rstrip(b'\r').decode('utf-8', 'replace').split('\t')
        if len(fields) < 8 or fields[7] not in ('D2G', 'session', 'work', 'heardby', 'locator'):
            continue
        call = fields[1].strip().upper()
        if not re.fullmatch(r'[A-Z0-9./-]{1,32}', call):
            continue
        try:
            ts = datetime.fromisoformat(fields[0].replace('Z', '+00:00'))
            if ts.tzinfo is None:
                continue
            stamp = ts.timestamp()
        except (ValueError, OSError, OverflowError):
            continue
        if not now - SPAN <= stamp <= now:
            continue
        row = stations.setdefault(call, dict(call=call, source='recent', heard=None, seen=0,
                                             locator='', located=0))
        grid = globus.tidy_locator(fields[8].strip()) if len(fields) > 8 else ''
        if grid and stamp >= row['located']:
            row.update(locator=grid, located=stamp)
        if fields[7] != 'locator':
            row['seen'] = max(row['seen'], stamp)
        if fields[7] in ('D2G', 'session'):
            row['heard'] = max(row['heard'] or 0, stamp)
    return {call: row for call, row in stations.items() if row['locator'] and row['seen']}
