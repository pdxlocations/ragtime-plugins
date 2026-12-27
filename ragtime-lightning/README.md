# Ragtime Lightning

Enable **Ragtime Lightning** in Settings → Plugins. Right-click Globus and
open **Layers** to toggle **Lightning**. The layer title shows the map time
in UTC. Hover over a dot for its density category and timestamp. No tab,
radio controls or station information are needed.

![Lightning density on Globus with colored markers across the Americas and nearby oceans](docs/screenshots/lightning.png)

*Mock lightning density. Each dot represents a region.*

| Dot | Relative lightning density |
| --- | --- |
| Yellow | Light |
| Orange | Moderate |
| Red | High |
| Pink | Very high |

The plugin samples the 15-minute [NOAA nowCOAST lightning density map](https://nowcoast.noaa.gov/geoserver/lightning_detection/wms?service=WMS&request=GetCapabilities).
Each dot represents the strongest sampled density in a region, starting with
3° cells and grouping larger areas on busy maps to keep at most 180 dots.
Colors group the 17 NOAA legend bins into four ranges (1–3, 4–6, 7–10, 11–17).
They describe regional activity. Individual strike positions and radio noise
levels cannot be inferred from the dots.

Coverage runs from 110°E eastward across the Pacific and Americas to 0°,
between 25°S and 80°N. Empty areas can also reflect missing coverage or
sampling. Use official weather alerts for safety decisions.

The plugin checks NOAA's timestamp every five minutes while enabled and
downloads a map only when it changes. Hiding the layer leaves polling enabled.
After a failed update the last good map stays visible until 45 minutes after
its observation time. Expired data clears automatically. Disable the plugin
to stop requests. No station location or callsign is sent.

## Install and develop

Build with `python3 scripts/build.py` from this folder in the full repository.
In Ragtime choose **Settings → Plugins → Install plugin…** and select the
ZIP in `dist/` for your system. The Windows ZIP uses `py -3`. macOS and Linux
use `python3`. Python 3.9+ is sufficient. The ZIP includes the Ragtime Python
SDK from the Prop integration under its MIT license. No additional packages
or API key are required. This development build uses experimental app ID
`0xF104`. Obtain a permanent assignment before publication.

Run `python3 -B -m unittest discover -s tests` for offline tests.

Data from NOAA/NWS Ocean Prediction Center via nowCOAST, derived from
Vaisala NLDN and GLD360 networks.
