"""Read PSK Reporter DATA2G spots, including incomplete grids, over secure WebSockets."""

import json
import ssl
import threading
from spots import report

# The map's v2 stream requires all fields. Ragtime spots can lack a grid.
TOPIC = 'pskr/filter/v2raw/+/DATA2G/#'


def decode(payload):
    if len(payload) > 16384:
        return None
    try:
        item = json.loads(payload)
    except (ValueError, RecursionError):
        return None
    if not isinstance(item, dict) or item.get('md') != 'DATA2G':
        return None
    return report(
        {
            key: str(item.get(field) or '')
            for key, field in (
                ('mode', 'md'),
                ('frequency', 'f'),
                ('senderCallsign', 'sc'),
                ('receiverCallsign', 'rc'),
                ('senderLocator', 'sl'),
                ('receiverLocator', 'rl'),
            )
        }
        | {'flowStartSeconds': str(item.get('t_tx') or item.get('t')), 'sNR': str(item.get('rp'))}
    )


def start(deliver):
    """Return a cancellation handle. Only the worker thread touches the socket."""
    stop = threading.Event()

    def run():
        from paho.mqtt import client as mqtt

        delay = 10
        while not stop.is_set():
            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, transport='websockets')
            client.connect_timeout = 10

            def connected(c, userdata, flags, code, properties):
                if code.is_failure:
                    c.disconnect()
                else:
                    c.subscribe(TOPIC)

            def subscribed(c, userdata, mid, codes, properties):
                nonlocal delay
                if not codes or codes[0].is_failure:
                    c.disconnect()
                else:
                    delay = 10
                    deliver('Live', None)

            def message(c, userdata, msg):
                spot = decode(msg.payload)
                if spot:
                    deliver('Live', spot)

            client.on_connect = connected
            client.on_subscribe = subscribed
            client.on_message = message
            try:
                client.tls_set_context(ssl.create_default_context())
                client.connect('mqtt2.pskreporter.info', 1886, keepalive=60)
                while not stop.is_set() and client.loop(timeout=1) == mqtt.MQTT_ERR_SUCCESS:
                    pass
            except (OSError, ValueError, mqtt.WebsocketConnectionError):
                pass
            finally:
                client.disconnect()
            if not stop.is_set():
                deliver('Live feed reconnecting', None)
                stop.wait(delay)
                delay = min(300, delay * 2)

    threading.Thread(target=run, daemon=True, name='data2g-mqtt').start()
    return stop
