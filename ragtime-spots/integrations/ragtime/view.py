"""Responsive, newest-first spot table."""

import time


def utc(ts):
    return time.strftime('%H:%M:%S', time.gmtime(ts))


def dial_mhz(signal_hz):
    # Public and log-derived spots both store DATA2G signal frequency.
    dial = signal_hz - 1500
    if dial <= 0:
        return '—'
    return f'{dial / 1e6:.6f}' if dial % 10 else f'{dial / 1e6:.5f}'


def age(seconds):
    minutes = max(0, int(seconds // 60))
    return f'{minutes}m' if minutes < 60 else f'{minutes // 60}h {minutes % 60:02}m'


INK, MUTED, CYAN, GOLD = '#edf5ff', '#a4bcd4', '#65dcf3', '#ffc66b'


def count(n, noun):
    return f'{n:,} {noun}' + ('' if n == 1 else 's')


def paint(browser, c):
    w, h = c.width, c.height
    now = browser.clock()
    rows = browser.visible
    browser.hits = []
    c.pen(None)

    def box(x, y, width, height, colour):
        c.brush(colour)
        c.rect(x, y, width, height)

    def text(x, y, value, colour=INK, size=12, bold=False, anchor='w'):
        c.font(size, bold=bold)
        c.text_colour(colour)
        c.text(x, y, str(value), anchor)

    box(0, 0, w, h, '#101b29')
    if w < 310 or h < 190:
        text(10, 22, 'Enlarge the spots panel', MUTED)
        return
    box(0, 0, w, 48, '#16283b')
    text(14, 24, count(len(rows), 'spot'), CYAN, 16, True)
    if browser.error:
        text(w - 14, 24, 'History refresh failed', GOLD, anchor='e')
    elif rows:
        tx = len({r.tx for r in rows})
        rx = len({r.rx for r in rows})
        summary = f'{tx} TX   ·   {rx} RX'
        if w >= 520:
            summary = '    ·    '.join(
                (count(tx, 'sender'), count(rx, 'receiver'), count(len({r.band for r in rows}), 'band'))
            )
        text(w - 14, 24, summary, MUTED, anchor='e')

    if not rows:
        if browser.error and browser.updated is None:
            title, tip = 'History unavailable', browser.live_status + ' · See status for details'
        elif browser.updated is None:
            title, tip = 'Checking PSK Reporter…', 'Looking for DATA2G activity worldwide'
        elif browser.rows or browser.logged:
            title, tip = 'No matching spots', 'Try 24h, All bands or Reset.'
        else:
            title, tip = (
                'No spots returned yet',
                'Listening for DATA2G reports…'
                if browser.live_status == 'Live'
                else browser.live_status,
            )
        text(w / 2, h / 2, title, INK, 15, True, 'c')
        text(w / 2, h / 2 + 25, tip, MUTED, 12, False, 'c')
        return

    # Allocate the remaining width to the callsigns after fitting numeric columns.
    fields = [('Age', 62)]
    if w >= 760:
        fields.append(('UTC', 76))
    fields += [('TX', 0), ('RX', 0)]
    if w >= 420:
        fields.append(('Dial MHz', 90))
    else:
        fields.append(('Band', 48))
    if w >= 520:
        fields.append(('Band', 56))
    fields.append(('dB', 44))
    if w >= 620:
        fields.append(('km', 64))
    if w >= 920:
        fields.insert(fields.index(('RX', 0)), ('TX grid', 74))
        fields.insert(fields.index(('Dial MHz', 90)), ('RX grid', 74))
    call_width = (w - 24 - sum(width for _, width in fields)) / 2
    cols = []
    left = 12
    for name, width in fields:
        width = width or call_width
        cols.append((name, left, width))
        left += width
    box(0, 48, w, 30, '#1c324a')
    for name, x, width in cols:
        text(x, 63, name, MUTED, 11, True)

    browser.page = max(1, min(60, int((h - 148) // 34)))
    browser.offset = min(browser.offset, max(0, len(rows) - browser.page))
    start = browser.offset
    visible = rows[start : start + browser.page]
    for i, s in enumerate(visible):
        y = 78 + i * 34
        browser.hits.append((y, s))
        selected = s == browser.selected
        box(0, y, w, 33, '#244862' if selected else ('#132235' if i % 2 else '#17283b'))
        if selected:
            box(0, y, 3, 33, CYAN)
        values = {
            'Age': age(now - s.time),
            'UTC': utc(s.time),
            'TX': s.tx,
            'RX': s.rx,
            'TX grid': s.tx_grid or '—',
            'RX grid': s.rx_grid or '—',
            'Dial MHz': dial_mhz(s.hz),
            'Band': s.band,
            'dB': s.snr,
            'km': s.distance if s.distance is not None else '—',
        }
        for name, x, width in cols:
            colour = {'TX': CYAN, 'RX': GOLD, 'Age': MUTED, 'UTC': MUTED}.get(name, INK)
            value = str(values[name])
            if name in ('TX', 'RX') and len(value) > int(width / 10):
                value = value[: int(width / 10) - 1] + '…'
            with c.saved():
                c.clip(x, y, width - 3, 34)
                text(x, y + 17, value, colour, 12, name in ('TX', 'RX'))

    box(0, h - 66, w, 66, '#192f45')
    s = browser.selected
    if s:
        text(12, h - 46, f'{s.tx}  {s.tx_grid or "—"}   →   {s.rx}  {s.rx_grid or "—"}', INK, 12, True)
        detail = f'{utc(s.time)} UTC · Signal {s.hz:,} Hz · {s.snr} dB'
        if w < 420:
            detail = f'Dial {dial_mhz(s.hz)} MHz · Signal {s.hz:,} Hz'
        if s.tx == 'LOCAL' and w >= 430:
            detail += '   ·   Ragtime log'
        elif w >= 430:
            detail += f'   ·   {s.distance:,} km' if s.distance is not None else '   ·   Grid missing'
        text(12, h - 21, detail, MUTED)
    else:
        text(
            12,
            h - 46,
            f'{start + 1}–{start + len(visible)} of {len(rows)}   ·   Newest first',
            INK,
            12,
            True,
        )
        tip = 'Select a spot for details'
        if browser.plugin.has_globus and w >= 420:
            tip += ' and its available locations on Globus'
        text(12, h - 21, tip, MUTED)
