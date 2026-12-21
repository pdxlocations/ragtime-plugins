"""On-demand NOAA SWPC three-day forecast. No station information is sent."""

import re
from datetime import datetime, timedelta, timezone
from urllib.request import urlopen

URL = 'https://services.swpc.noaa.gov/text/3-day-forecast.txt'


def parse_outlook(text, now):
    issued = re.search(r'^:Issued:\s*(.+ UTC)$', text, re.M)
    if not issued:
        raise ValueError('Missing NOAA issue time')
    stamp = datetime.strptime(issued[1], '%Y %b %d %H%M UTC').replace(tzinfo=timezone.utc)
    if not -timedelta(minutes=15) <= now - stamp <= timedelta(hours=24):
        raise ValueError('NOAA issue time is out of date')
    kp = re.findall(r'^\d\d-\d\dUT\s+(.+)$', text, re.M)
    rows = [re.findall(r'\d+(?:\.\d+)?', re.sub(r'\(G\d\)', '', line)) for line in kp]
    risks = []
    for label in ('R1-R2', 'R3 or greater'):
        line = re.search('^' + label + r'\s+(.+)$', text, re.M)
        risks.append(re.findall(r'<?\d+%', line[1]) if line else [])
    if len(rows) != 8 or any(len(row) != 3 for row in rows + risks):
        raise ValueError('Incomplete NOAA forecast')
    days = []
    for i in range(3):
        day = (stamp + timedelta(days=i)).strftime('%d %b')
        peak = max(float(row[i]) for row in rows)
        days.append(f'{day}    Kp {peak:g}    R1–R2 {risks[0][i]}    R3+ {risks[1][i]}')
    return (
        'NOAA SWPC · Issued '
        + issued[1]
        + '\n\n'
        + '\n'.join(days)
        + '\n\nDaily peak Kp and radio blackout chances.\nGlobal outlook, independent of the selected path.'
    )


def fetch_outlook():
    with urlopen(URL, timeout=15) as response:
        if response.geturl() != URL:
            raise ValueError('Unexpected NOAA redirect')
        data = response.read(65537)
    if len(data) > 65536:
        raise ValueError('Oversized NOAA response')
    return parse_outlook(data.decode('utf-8').replace('\r', ''), datetime.now(timezone.utc))
