"""KC2G short-path forecast using hourly samples, without interpolation."""

import math
from datetime import datetime, timezone

# Representative frequencies in MHz, independent of the radio dial.
BANDS = {
    '10m': 28.2,
    '12m': 24.93,
    '15m': 21.2,
    '17m': 18.1,
    '20m': 14.1,
    '30m': 10.12,
    '40m': 7.1,
    '80m': 3.6,
    '160m': 1.9,
}
COLOURS = {'inside': '#44cd9b', 'edge': '#ffc469', 'outside': '#354960', 'unknown': '#192940'}
MUF, LUF = '#67caff', '#f6a5cb'


def utc(ts, fmt='%H:%M'):
    return datetime.fromtimestamp(ts, timezone.utc).strftime(fmt)


def state(sample, freq):
    if sample is None or sample.luf is None:
        return 'unknown'
    if not sample.luf <= freq <= sample.muf:
        return 'outside'
    if freq <= sample.luf * 1.1 or freq >= sample.muf * 0.9:
        return 'edge'
    return 'inside'


def windows(hours, freq):
    """Rank consecutive in-range samples by count, breaking ties by earliest."""
    runs = []
    for hour in hours:
        if state(hour, freq) in ('inside', 'edge'):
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

    if width < 330 or height < (326 if planner.custom else 310):
        label(10, 20, 'Enlarge the panel to see the forecast.')
        return
    if not overlay.remote or not overlay.plugin.locator:
        label(14, 25, 'Select a path', size=16, bold=True)
        label(14, 54, 'Use Grid… or select a point on a map or Globus.')
        label(14, 76, 'Both stations need a valid grid locator.')
        return
    home, call, remote = overlay.key
    title = f'{home} → {call[:16]}' + (f' · {remote}' if call != remote else '')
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
    left, right = 54 if planner.custom else 44, width - 10
    step = (right - left) / len(slots)

    def x(i):
        return left + (i + 0.5) * step

    label(12, 40, stamp(first + index * 3600, local) + ' ' + planner.zone, '#b8cee9')
    muf = f'{sample.muf:.1f}' if sample else '—'
    luf = f'{sample.luf:.1f}' if sample and sample.luf is not None else '—'
    label(width - (155 if compact else 205), 40, 'MUF ' + muf, MUF, bold=True)
    label(width - (80 if compact else 110), 40, 'LUF ' + luf, LUF, bold=True)
    top = 63
    row = min(32, max(13, (height - 146) * 0.065))
    grid = height - 59 - row * len(bands)
    base = grid - 24
    ceiling = max(5, math.ceil(max(max(h.muf, h.luf or 0) for h in hours) / 5) * 5)

    def y(value):
        return base - (base - top) * value / ceiling

    if not compact:
        label(width - 10, 17, '24 h · MHz', '#99b1cc', 11, anchor='e')
    ticks = 4 if base - top > 92 else 2
    for j in range(ticks + 1):
        value = ceiling * j / ticks
        canvas.pen('#2c4059')
        canvas.line(left, y(value), right, y(value))
        label(left - 6, y(value), f'{value:g}', '#99b1cc', 10, anchor='e')
    if freq <= ceiling:
        canvas.pen('#8a9db5', 1, dash=(4, 4))
        canvas.line(left, y(freq), right, y(freq))
    for field, colour in [('muf', MUF), ('luf', LUF)]:
        previous = None
        for i, hour in enumerate(slots):
            value = getattr(hour, field, None)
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
            status = state(hour, mhz)
            canvas.brush(COLOURS[status])
            canvas.rect(left + i * step + 1, yy + 1, step - 2, row - 2, 2)
            if status == 'unknown':
                label(x(i), yy + row / 2, '·', '#adc6dd', 12, anchor='c')
    canvas.brush(None)
    canvas.pen('#ffffff', 1)
    canvas.rect(left, grid + row * list(bands).index(band), right - left, row)
    canvas.rect(left + index * step, grid, step, row * len(bands))
    canvas.line(x(index), top, x(index), base)
    runs = windows(hours, freq)
    best = window_label(runs[0], local) if runs else 'No in-range samples'
    label(
        10,
        height - 40,
        f'{band} · {freq:.6f}'.rstrip('0').rstrip('.') + f' MHz · {state(sample, freq)}',
        bold=True,
    )
    label(10, height - 18, 'Best ' + planner.zone + ' · ' + best, '#b8cee9', 11 if compact else 12)
    event, _ = transition(hours, freq, overlay.clock())
    if width >= 490:
        label(
            width - 10,
            height - 40,
            'MUF/h ' + trend(slots, index) + ' · ' + event,
            '#b8cee9',
            11,
            anchor='e',
        )
    low = bottleneck(overlay.profile, first + index * 3600)
    if low and width >= 550:
        label(width - 10, height - 18, 'Low sample · ' + low, '#ffc469', 11, anchor='e')
    return left, grid, step, row
