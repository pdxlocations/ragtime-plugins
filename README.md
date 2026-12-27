# Ragtime Plugins

Plugins for [Ragtime](https://github.com/baitisj/ragtime), maintained by
[pdxlocations](https://github.com/pdxlocations).

All screenshots use mock data.

## Ragtime Lightning

[Ragtime Lightning](ragtime-lightning/README.md) shows NOAA lightning density
on Globus. Toggle it in **Layers** and hover over a dot for the observation time.
It opens no tab. Build with `cd ragtime-lightning && python3 scripts/build.py`.

![Lightning density on Globus with colored markers across the Americas and nearby oceans](ragtime-lightning/docs/screenshots/lightning.png)

## Ragtime Spots

[Ragtime Spots](ragtime-spots/README.md) adds a **Spots** tab for
worldwide PSK Reporter activity. Filter by time, band, callsign or grid,
check who heard your station and inspect reported paths on Globus.

![Ten DATA2G reports with sender and receiver grids, USB dial frequencies, SNR and distances](ragtime-spots/docs/screenshots/spots.png)

Build both installable ZIPs with `cd ragtime-spots && python3 scripts/build.py`.
The plugin runs independently of Ragtime Prop.

## Ragtime Prop

[Ragtime Prop](ragtime-prop/README.md) adds a native **Propagation** tab with:

- KC2G Next color maps for MUF, foF2, operational MUF, reliability, signal
  and best band, with a 24-hour slider and optional classic charts.
- Great-circle paths, KC2G Next operational MUF, band reliability, distance and initial bearing.
- Reference-segment reliability predictions on paths longer than 3000 km.
- 24-hour path forecasts with selectable MUF and reliability graphs, a band grid, predicted
  contact windows, optional opening alerts and an on-demand NOAA outlook.
- **Plan → Signals** for live SNR graphs, reception trends, band activity,
  rig and session following and reception alerts with station read permission.
- A multi-station band planner, adjustable model power and reliability threshold, greyline predictions,
  hourly segment trends and local path history.
- WSPR and PSK Reporter observations, NOAA solar conditions and switchable
  aurora and D-region absorption layers.
- Station overlays, age filters and layer controls.
- **Ragtime Prop → Show path forecast** in station and Recent work right-click menus.

![MUF map with a 20 m path across North America and station markers](ragtime-prop/docs/screenshots/map.png)

The plugin uses Ragtime's existing plugin API; it requires no host changes.
Prop reads the local Ragtime path log to populate station markers and
resolve callsigns from Recent Work. It also accepts manual grids and
Globus selections.

Charts and predictions require internet access and are estimates of propagation.
The plugin does not transmit, tune the radio or send charts over the air.

## Install Ragtime Prop

Use a ZIP built for your Ragtime launcher's OS and architecture, or prepare a
source checkout with Python 3.10 or newer:

```sh
cd ragtime-prop
python3 scripts/setup_plugin.py
```

In **Ragtime → Settings → Plugins → Install plugin…**, select the prepared
`ragtime-prop/integrations/ragtime/plugin.json` from the repository root, or an
installable ZIP. Enable **Ragtime Prop**.

See the [plugin README](ragtime-prop/README.md) for controls, platform requirements,
station-location limitations and chart attribution.

## Ragtime Prop development

```sh
cd ragtime-prop
python3 -m unittest discover -s tests -v
python3 scripts/build_ragtime_plugin.py
```

ZIPs are written to `ragtime-prop/dist/`. Run setup before packaging to bundle
the native renderer. Build separately on each target OS and architecture.
The tests use a simulated Ragtime host; they do not require a radio or network.

The current plugin uses experimental app ID `0xF102`. Obtain an assigned app ID
before a public release, as described in Ragtime's protocol documentation.

## License and credits

Original code and documentation in this repository are available under the
[MIT License](LICENSE), copyright 2026 Ben Lipsey (pdxlocations).
Third-party code retains its original licenses; see the
[third-party notices](ragtime-prop/integrations/ragtime/THIRD_PARTY_NOTICES.md).

Charts and predictions are provided by [Andrew KC2G](https://prop.kc2g.com/),
with upstream acknowledgments to WWROF, GIRO and INGV. The repository's MIT
license does not grant rights to those external charts, data or services.
