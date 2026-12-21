"""KC2G short-path forecast using hourly samples, without interpolation."""

import math
from bisect import bisect_right
from datetime import datetime, timezone
from .kc2g import BANDS, display

COLOURS = {'inside': '#44cd9b', 'edge': '#ffc469', 'outside': '#354960', 'unknown': '#192940'}
BCR, POP = '#67caff', '#f6a5cb'


def utc(ts, fmt='%H:%M'):
    return datetime.fromtimestamp(ts, timezone.utc).strftime(fmt)


def lowest_band(sample, threshold):
    if sample:
        for name, freq in reversed(BANDS.items()):
            cell = sample.cells.get(freq)
            if cell and cell.bcr > threshold:
                return name
    return '—'


def state(sample, freq, threshold=50):
    cell = sample.cells.get(freq) if sample else None
    if not cell:
        return 'unknown'
    if cell.bcr <= threshold:
        return 'outside'
    return 'inside' if cell.bcr >= 90 else 'edge'


def grid_colour(status, bcr):
    if status != 'outside':
        return COLOURS[status]
    # Distinguish weak openings even when no band qualifies for alerts.
    blues = ('#20334b', '#253f60', '#28537d', '#256899', '#197eb0', '#1597c4', '#40b3d9', '#84d6ed')
    return blues[bisect_right((1, 5, 10, 20, 30, 40, 50), bcr)]


def windows(hours, freq, threshold=50):
    """Rank consecutive in-range samples by count, breaking ties by earliest."""
    runs = []
    for hour in hours:
        if state(hour, freq, threshold) in ('inside', 'edge'):
            if not runs or hour.timestamp - runs[-1][-1] != 3600:
                runs.append([])
            runs[-1].append(hour.timestamp)
    return sorted(runs, key=len, reverse=True)


def window_label(run, local=False):
    if local:
        from .planning import stamp

        return stamp(run[0], True) + ('–' + stamp(run[-1], True) if len(run) > 1 else '')
    label = utc(run[0], '%d %b %H:%M')
    if len(run) > 1:
        label += '–' + utc(run[-1], '%H:%M' if run[0] // 86400 == run[-1] // 86400 else '%d %b %H:%M')
    return label


def paint(canvas, overlay, band, selected, planner):
    from .planning import bottleneck, stamp, transition, trend

    threshold = planner.threshold
    bands = planner.bands
    local = planner.local
    width, height = canvas.width, canvas.height
    canvas.pen(None)
    canvas.brush('#101e31')
    canvas.rect(0, 0, width, height)

    def label(x, y, text, colour='#ebf4ff', size=12, bold=False, anchor='w'):
        canvas.font(size, bold=bold)
        canvas.text_colour(colour)
        canvas.text(x, y, text, anchor)

    if width < 330 or height < 310:
        label(10, 20, 'Enlarge the panel to see the forecast.')
        return
    if not overlay.remote or not overlay.plugin.locator:
        label(14, 25, 'Select a path', size=16, bold=True)
        label(14, 54, 'Use Grid… or select a point on a map or Globus.')
        label(14, 76, 'Both stations need a valid grid locator.')
        return
    home, call, remote = overlay.key
    title = (
        f'{home} → {remote}'
        if width < 490
        else f'{home} → {call[:16]}' + (f' · {remote}' if call != remote else '')
    )
    label(12, 17, title, size=12 if width < 400 else 14, bold=True)
    result = overlay.result
    if not result or not result.forecast or abs(result.timestamp - overlay.clock()) > 3600:
        label(
            12,
            48,
            'Loading path forecast…'
            if not result and not overlay.path_error
            else 'Forecast unavailable. Try Refresh.',
        )
        return

    hours = result.forecast
    first = result.timestamp
    lookup = {h.timestamp: h for h in hours}
    slots = [lookup.get(first + i * 3600) for i in range(25)]
    index = selected if selected is not None else 0
    sample = slots[index]
    freq = bands[band]
    compact = width < 490
    show_muf = planner.tab.muf_graph
    if not show_muf:
        opmuf = sample.mhz() if sample else '—'
        label(
            width - 10, 17, f'OPMUF {opmuf} MHz', '#ffc469', 11 if compact else 13, bold=True, anchor='e'
        )
    left, right = 44, width - 10
    step = (right - left) / len(slots)

    def x(i):
        return left + (i + 0.5) * step

    label(12, 40, stamp(first + index * 3600, local) + ' ' + planner.zone, '#b8cee9')
    cell = sample.cells.get(freq) if sample else None
    label(
        width - (169 if compact else 245),
        40,
        'BCR ' + display(cell.bcr if cell else None),
        BCR,
        11 if compact else 12,
        bold=True,
    )
    label(
        width - 10,
        40,
        'MUF prob. ' + display(cell.pop if cell else None),
        POP,
        11 if compact else 12,
        bold=True,
        anchor='e',
    )
    top = 63
    if show_muf:
        curves = [('muf10', '#67caff'), ('muf50', '#f6a5cb'), ('muf90', '#44cd9b'), ('opmuf', '#ffc469')]
        label(width - 10, 17, 'Path MUF · MHz', '#b8cee9', 11, anchor='e')
        for j, (key, colour) in enumerate(curves):
            value = sample.mhz(key) if sample else '—'
            label(
                (j + 0.5) * width / 4,
                60,
                f'{key.upper()} {value}',
                colour,
                10 if compact else 12,
                True,
                'c',
            )
        top = 77
    else:
        curves = [('bcr', BCR), ('pop', POP)]
    row = min(32, max(13, (height - 146) * 0.065))
    grid = height - 59 - row * len(bands)
    base = grid - 24
    ceiling = 100
    if show_muf:
        peak = max((v for h in hours for v in h.muf.values()), default=0)
        ceiling = max(5, math.ceil(peak / 5) * 5)
        if not peak:
            label(width / 2, (top + base) / 2, 'Path MUF unavailable', '#b8cee9', 12, anchor='c')

    def y(value):
        return base - (base - top) * value / ceiling

    ticks = 4 if base - top > 92 else 2
    for j in range(ticks + 1):
        value = ceiling * j / ticks
        canvas.pen('#2c4059')
        canvas.line(left, y(value), right, y(value))
        label(left - 6, y(value), f'{value:g}' + ('' if show_muf else '%'), '#99b1cc', 10, anchor='e')
    if not show_muf:
        canvas.pen('#8a9db5', 1, dash=(4, 4))
        canvas.line(left, y(threshold), right, y(threshold))
    for field, colour in curves:
        previous = None
        for i, hour in enumerate(slots):
            if show_muf:
                value = hour.muf.get(field) if hour else None
            else:
                value = getattr(hour.cells.get(freq), field, None) if hour else None
            if value is None:
                previous = None
                continue
            point = x(i), y(value)
            canvas.pen(colour, 2)
            if previous:
                canvas.line(*previous, *point)
            canvas.brush(colour)
            canvas.rect(point[0] - 1, point[1] - 1, 2, 2)
            previous = point
    stride = 6 if compact else 3 if width < 820 else 2
    for i in range(0, 25, stride):
        label(
            min(width - 19, x(i)),
            base + 12,
            stamp(first + i * 3600, local, '%H:%M'),
            '#b8cee9',
            10,
            anchor='c',
        )
    label(10, base + 12, planner.zone, '#b8cee9', 10)
    for j, (name, mhz) in enumerate(bands.items()):
        yy = grid + row * j
        label(
            left - 6, yy + row / 2, name, '#ffffff' if name == band else '#aec3df', 11, name == band, 'e'
        )
        canvas.pen(None)
        for i, hour in enumerate(slots):
            status = state(hour, mhz, threshold)
            bcr = hour.cells[mhz].bcr if status != 'unknown' else None
            canvas.brush(grid_colour(status, bcr))
            canvas.rect(left + i * step + 1, yy + 1, step - 2, row - 2, 2)
            if status == 'unknown':
                label(x(i), yy + row / 2, '·', '#adc6dd', 12, anchor='c')
            elif step >= 21 and (i == index or name == band):
                # Keep the rest of the heatmap uncluttered. The header shows exact BCR.
                text = f'{bcr:.0f}' + ('%' if step >= 34 else '')
                ink = '#102238' if status != 'outside' or bcr >= 30 else '#ffffff'
                label(x(i), yy + row / 2, text, ink, 10 if row < 17 or step < 30 else 11, anchor='c')
    canvas.brush(None)
    canvas.pen('#ffffff', 1)
    canvas.rect(left, grid + row * list(bands).index(band), right - left, row)
    canvas.rect(left + index * step, grid, step, row * len(bands))
    canvas.line(x(index), top, x(index), base)
    signal = f'{cell.pr:.1f} dBW' if cell and cell.pr is not None else '—'
    label(10, height - 40, f'{band} · {freq:g} MHz · {signal}', size=11, bold=True)
    lowest = lowest_band(sample, threshold)
    label(10, height - 18, f'Lowest qualifying band · {lowest} (BCR >{threshold}%)', '#b8cee9', 11)
    event, _ = transition(hours, freq, overlay.clock(), threshold)
    if width >= 490:
        label(
            width - 10,
            height - 40,
            'BCR change/h ' + trend(slots, index, freq) + ' pp · ' + event,
            '#b8cee9',
            11,
            anchor='e',
        )
    low = bottleneck(overlay.profile, first + index * 3600, freq)
    if low and width >= 550:
        label(width - 10, height - 18, 'Low sample · ' + low, '#ffc469', 11, anchor='e')
    return left, grid, step, row
