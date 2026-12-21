"""Path planning calculations and bounded, plugin-local records."""

import calendar
import math
import sqlite3
import time
import weakref
from datetime import datetime, timezone
from pathlib import Path

from .forecast import state
from .kc2g import reliability
from .path_muf import centre


def stamp(ts, local=False, fmt='%d %b %H:%M'):
    value = datetime.fromtimestamp(ts, timezone.utc)
    return (value.astimezone() if local else value).strftime(fmt)


def trend(hours, index, freq):
    if index + 1 >= len(hours) or not hours[index] or not hours[index + 1]:
        return '—'
    a, b = hours[index : index + 2]
    if b.timestamp - a.timestamp != 3600:
        return '—'
    if freq not in a.cells or freq not in b.cells:
        return '—'
    delta = b.cells[freq].bcr - a.cells[freq].bcr
    return ('↑' if delta > 0 else '↓' if delta < 0 else '=') + f'{abs(delta):.1f}'


def duration(seconds):
    hours, minutes = divmod(max(0, math.ceil(seconds / 60)), 60)
    return f'{hours}h {minutes:02}m'


def transition(hours, freq, now, threshold=50):
    """Only report changes between adjacent, known samples."""
    if not hours or abs(hours[0].timestamp - now) > 3600:
        return '—', '—'
    event = span = '—'
    start = None
    for i, hour in enumerate(hours):
        if i and hour.timestamp - hours[i - 1].timestamp != 3600:
            break
        status = state(hour, freq, threshold)
        if status == 'unknown':
            break
        if status == 'outside':
            if start is not None:
                if event == '—':
                    event = 'Closes ' + duration(hour.timestamp - now)
                span = duration(hour.timestamp - start)
                break
        elif start is None:
            start = max(now, hour.timestamp) if i else now
            if i:
                event = 'Opens ' + duration(hour.timestamp - now)
    return event, span


def bottleneck(profile, ts, freq):
    if not profile or not profile.segments:
        return ''
    samples = []
    for i, segment in enumerate(profile.segments, 1):
        value = reliability(segment.forecast, freq, ts)
        if value is not None:
            samples.append((value, i))
    if not samples:
        return 'Segment data unavailable'
    value, index = min(samples)
    partial = ' (partial)' if len(samples) < len(profile.segments) else ''
    return f'S{index} · {value:.1f}%' + partial


def elevation(ts, lat, lon):
    # NOAA General Solar Position Calculations. UTC, east-positive longitude.
    dt = datetime.fromtimestamp(ts, timezone.utc)
    hour = dt.hour + dt.minute / 60 + dt.second / 3600
    g = (
        math.tau
        * (dt.timetuple().tm_yday - 1 + (hour - 12) / 24)
        / (366 if calendar.isleap(dt.year) else 365)
    )
    c, s = math.cos, math.sin
    eq = 229.18 * (
        0.000075 + 0.001868 * c(g) - 0.032077 * s(g) - 0.014615 * c(2 * g) - 0.040849 * s(2 * g)
    )
    dec = (
        0.006918
        - 0.399912 * c(g)
        + 0.070257 * s(g)
        - 0.006758 * c(2 * g)
        + 0.000907 * s(2 * g)
        - 0.002697 * c(3 * g)
        + 0.00148 * s(3 * g)
    )
    ha = math.radians(hour * 15 + eq / 4 + lon - 180)
    lat = math.radians(lat)
    return math.degrees(math.asin(max(-1, min(1, s(lat) * s(dec) + c(lat) * c(dec) * c(ha)))))


def greyline(home, remote, now, local):
    points = [centre(grid) for grid in (home, remote)]
    events, shared = [], []
    previous = None
    start = int(now // 60) * 60
    for ts in range(start, start + 86401, 120):
        angles = [elevation(ts, *p) for p in points]
        if previous:
            for grid, old, new in zip((home, remote), previous, angles, strict=True):
                if (old < -0.833) != (new < -0.833):
                    events.append(
                        f'{stamp(ts, local)}   {grid}   ' + ('sunrise' if new > old else 'sunset')
                    )
        if all(-6 <= a <= 3 for a in angles):
            if not shared or shared[-1][-1] != ts - 120:
                shared.append([])
            shared[-1].append(ts)
        previous = angles
    overlap = [stamp(run[0], local) + ' – ' + stamp(run[-1], local) for run in shared]
    return '\n'.join(
        (events or ['No sun crossings'])
        + ['', 'Shared twilight (−6° to +3°)']
        + (overlap or ['None in the next 24 h'])
    )


class Records:
    def __init__(self, directory):
        self.warning = ''
        try:
            self.db = self.open(Path(directory) / 'propagation.sqlite3' if directory else ':memory:')
        except sqlite3.Error:
            self.db = self.open(':memory:')
            self.warning = 'Storage unavailable · session only'
        self.close = weakref.finalize(self, self.db.close)
        self.favorites = dict(self.db.execute('SELECT name,grid FROM favorites ORDER BY name'))
        self.enabled = (
            self.db.execute('SELECT 1 FROM settings WHERE key=?', ('history_off',)).fetchone() is None
        )
        self.last = {}
        self.prune()

    def prune(self):
        cutoff = int(time.time()) - 30 * 86400
        self.write('DELETE FROM history WHERE ts < ?', (cutoff,))
        self.write('DELETE FROM circuits WHERE ts < ?', (cutoff,))

    @staticmethod
    def open(path):
        db = sqlite3.connect(path, timeout=0.1, check_same_thread=False)
        try:
            db.executescript("""
        CREATE TABLE IF NOT EXISTS favorites(name TEXT PRIMARY KEY, grid TEXT);
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS circuits(home TEXT, grid TEXT, ts INTEGER, freq REAL, bcr REAL, pop REAL, watts REAL,
                                           PRIMARY KEY(home,grid,ts,freq,watts));
        CREATE TABLE IF NOT EXISTS history(home TEXT, grid TEXT, ts INTEGER, muf REAL, luf REAL,
                                          PRIMARY KEY(home,grid,ts));
        """)
        except sqlite3.Error:
            db.close()
            raise
        return db

    def write(self, sql, args=()):
        try:
            with self.db:
                self.db.execute(sql, args)
            return True
        except sqlite3.Error:
            self.warning = 'Could not save plugin data'
            return False

    def save(self, name, grid):
        if self.write('INSERT OR REPLACE INTO favorites VALUES (?,?)', (name, grid)):
            self.favorites[name] = grid

    def remove(self, name):
        if self.write('DELETE FROM favorites WHERE name=?', (name,)):
            self.favorites.pop(name, None)

    def toggle(self):
        if self.write(
            'INSERT OR REPLACE INTO settings VALUES (?)'
            if self.enabled
            else 'DELETE FROM settings WHERE key=?',
            ('history_off',),
        ):
            self.enabled = not self.enabled

    def remember(self, home, grid, result, power=100):
        if not self.enabled or not result or not result.forecast:
            return
        h = result.forecast[0]
        if self.last.get((home, grid, power)) == h:
            return
        try:
            with self.db:
                self.db.executemany(
                    'INSERT OR REPLACE INTO circuits VALUES (?,?,?,?,?,?,?)',
                    [
                        (home, grid, h.timestamp, freq, c.bcr, c.pop, power)
                        for freq, c in h.cells.items()
                    ],
                )
        except sqlite3.Error:
            self.warning = 'Could not save forecast history'
            return
        self.last[home, grid, power] = h
        if len(self.last) > 64:
            self.last.pop(next(iter(self.last)))
        self.prune()

    def history(self, home, grid, now, freq, power=100):
        try:
            return self.db.execute(
                'SELECT ts,bcr,pop FROM circuits WHERE home=? AND grid=? AND ts>=? AND freq=? AND watts=? ORDER BY ts DESC',
                (home, grid, now - 30 * 86400, freq, power),
            ).fetchall()
        except sqlite3.Error:
            self.warning = 'History unavailable'
            return []
