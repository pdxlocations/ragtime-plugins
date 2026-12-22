"""A single optional Globus layer. All network work runs off the plugin thread."""

import json
from pathlib import Path
import threading
import time

from ragtime_plugin import Plugin
from lightning import fetch, MAX_AGE

META = json.loads(Path(__file__).with_name('plugin.json').read_text())
LAYER = 'lightning'


def launch(fn):
    threading.Thread(target=fn, daemon=True, name='noaa-lightning').start()


def make_plugin(download=fetch, clock=time.time, start=launch):
    plugin = Plugin(app=META['app'], name=META['name'], version=META['version'])
    stamp = None

    def show(title, marks=()):
        plugin.globus_layer(LAYER, 'Lightning · ' + title, marks)

    def expire(observation):
        if stamp == observation:
            show('data expired')

    def finish(result, error):
        nonlocal stamp
        if error:
            plugin.log('Lightning refresh failed:', error)
            if stamp is None:
                show('unavailable')
        elif result:
            stamp, marks = result
            remaining = stamp.timestamp() + MAX_AGE - clock()
            if remaining > 0:
                show(stamp.strftime('%H:%M UTC'), marks)
                plugin.after(remaining, expire, stamp)
            else:
                expire(stamp)
        plugin.after(300, refresh)

    def refresh():
        def worker():
            try:
                result = download(stamp, clock)
            except Exception as exc:
                plugin.call_soon(finish, None, str(exc)[:150])
            else:
                plugin.call_soon(finish, result, '')

        start(worker)

    @plugin.on_ready
    def ready():
        if plugin.has_globus:
            show('loading')
            refresh()
        else:
            plugin.log('Globus is unavailable')

    return plugin


if __name__ == '__main__':
    raise SystemExit(make_plugin().run())
