# Ragtime Spots

Browse worldwide DATA2G receptions from [PSK Reporter](https://pskreporter.info)
in Ragtime’s **Spots** tab. A row means that RX reported hearing TX at the given
time. It cannot confirm a two-way contact or that a station is still on the air.

![Ten DATA2G reports with sender and receiver grids, USB dial frequencies, SNR and distances](docs/screenshots/spots.png)

*Mock reports. The highlighted row shows the USB dial frequency, with the reported signal frequency below the table.*

## Install

Run `python3 scripts/build.py` in this directory from the full repository.
In Ragtime, choose **Settings → Plugins → Install plugin…** and pick the ZIP
from `dist/`. Use the Windows ZIP for the Python launcher on Windows and the
standard ZIP on macOS or Linux. Enable **Ragtime Spots**. The archives include
the Python SDK and Paho MQTT. Running the plugin requires Python 3.9+
with no extra packages. Building downloads a checksum-pinned Paho wheel
via pip on the first build.

This local prototype uses experimental app ID `0xF103`. Obtain a permanent
app number before publishing. It works independently of Ragtime Prop.

## Explore spots

- Start with the past **12h**. Select 15m, 1h, 2h, 6h, 12h, 24h or 48h. All times are UTC.
- **Heard me** matches your Ragtime callsign as sender. **I heard** matches
  it as receiver. Use **All spots** to return to worldwide reports.
- **Ragtime log** adds PSK Reporter receptions already logged by Ragtime
  on a standard installation. It reads only DATA2G `heardby` entries from
  the last 48 hours of `paths.log`, without modifying it. **LOCAL** in TX means
  your station. The log omits your historical call and grid, so only the
  receiver is mapped. These rows stay out of the public spot cache. Local
  radio decodes alone do not qualify. Uncheck the box for feed-only results.
- Search callsign or Maidenhead grid fragments, or use **Show DATA2G spots**
  on a station menu to search the past day. **Reset** restores the defaults.
- Scroll or page through the newest reports. **Dial MHz** shows the USB dial
  frequency calculated by subtracting the 1,500 Hz DATA2G audio offset
  from the reported signal frequency. SNR is in dB. Distance
  is approximate, between grid centers. A dash means data was unavailable.
- Select a row for exact signal frequency and UTC time. Globus highlights the
  reported locations, cyan for TX and amber for RX. Only reports with both
  grids can draw a path. Select again to clear. Check **Globus** for an
  overview of up to 20 recent distinct paths and 40 locations. Hover for
  details. Closing the tab removes the overlay and pauses updates.

## Data and privacy

With **Auto** enabled, the tab subscribes to the public DATA2G topic on the [raw MQTT feed](https://www.mqtt.pskreporter.info/)
over encrypted WebSockets at `mqtt2.pskreporter.info:1886`. **Live** means
the broker accepted the subscription. New spots arrive as receivers report
them, including reports without locations. On disconnect, the plugin retries with increasing delays.

The plugin also requests up to 2,000 reports from the past day using the
[PSK Reporter query API](https://pskreporter.info/pskdev). Auto refresh
runs every 15 minutes while the tab is open. The countdown shows
when another request is allowed. Reports can arrive late. Failed requests
leave unexpired reports visible with a warning. All filtering is local.
The plugin sends no callsign, grid, search text or reception reports to the
service and never transmits or controls the radio.

History can be incomplete. An empty query does not erase live reports.
The tab caches up to 2,000 public reports in `recent-spots.json` in its
plugin data directory. The **48h** option uses cached spots and any enabled
Ragtime log entries for the older day. PSK Reporter queries cover up to 24 hours.
An active monitor count on the PSK Reporter site is independent of the
historical reports for the selected time range.
Uncheck **Auto** or close the tab to stop live updates and periodic queries.

Data from PSK Reporter by Philip Gladstone.
Live spots from mqtt.pskreporter.info by Tom Fanning M0LTE.

The archive includes [Eclipse Paho MQTT 2.1.0](https://github.com/eclipse-paho/paho.mqtt.python)
under the included Eclipse Distribution License 1.0. It also bundles the
unmodified [Ragtime Python SDK](https://github.com/baitisj/ragtime)
from this repository's Ragtime Prop integration, copyright 2026 Jeffrey
Baitis, under the included MIT license. Original plugin code is MIT licensed.

Run offline tests with `python3 -B -m unittest discover -s tests`.
