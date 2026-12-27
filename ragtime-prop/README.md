# Ragtime Prop

Ragtime Prop adds a native **Propagation** tab with hourly color maps and
path forecasts from [KC2G Next](https://prop.kc2g.com/next/). It renders
the published model grids locally using the existing Ragtime plugin API.
Internet access is required.

![MUF map with a 20 m path across North America and station markers](docs/screenshots/map.png)

*The map, Signals view and forecast below use mock data.*

## Install from this checkout

Requires Python 3.10+ with pip and a Ragtime build supporting native plugin
tabs (the same API used by Radio Arcade and PixelQSO).

```sh
python3 scripts/setup_plugin.py
```

Then open **Ragtime → Settings → Plugins → Install plugin…** and select
`integrations/ragtime/plugin.json`. Enable **Ragtime Prop**. The Propagation
tab opens when the plugin starts; **Show Ragtime Prop** reopens a closed tab.

Setup installs the pinned `resvg-py` wheel into the plugin's `vendor/` folder,
so Ragtime copies it along with the plugin. Setup selects the stable CPython 3.10 ABI so newer build interpreters do not
bundle a renderer that fails in older launchers. Run setup using the same
OS and architecture as Ragtime's launcher. If a GUI launch resolves to an older
Python, the entry point checks Python on PATH and the standard macOS install
locations for a compatible renderer, then restarts under that interpreter.
A compatible CPython 3.10+ installation must be present. Windows users
should build with `--windows` below and install that ZIP; its launcher uses
`py -3`. Ragtime's plugin logs explain a missing renderer if setup was skipped.
The renderer's package metadata and license are included in bundled archives.

## Use

Select **Grid…** in the Propagation toolbar, enter a four- or six-character
Maidenhead destination such as `CN85` or `CN85pm`, then choose **Show path**.
This uses your configured home grid and updates the selected path across
the maps, Globus and Forecast. No callsign or favorite is required.
Cancel leaves the previous selection unchanged.

### Live reception and station controls

![Signals table and an hour of received SNR for K1BBB alongside a KC2G forecast](docs/screenshots/signals.png)

In Ragtime open **Settings → Plugins → Ragtime Prop → Permissions** and
enable **May read the station**. Open **Propagation → Plan → Signals**.
This requires a host with `state.get`. Without permission or on an older
host the maps, forecasts and local Recent Work lookup still work.

Prop reads stations, rig, gear and session every 10 seconds while its tab
is open. The station list is a snapshot. Short bursts between reads may be
missed. Each callsign, band and reception second contributes at most one
sample. A dash indicates missing data, including unreported SNR.

- Select a station row to plot up to 24 hours of measured SNR. On a supported
  band with a known grid, selection also requests a KC2G forecast and shows
  current modeled BCR and operational MUF. The model time and reception time
  can differ. These estimates use the configured model, not measured SNR.
- **Δ30m** compares the latest reading with the earliest available reading
  within the preceding 30 minutes on that band. Changes under 2 dB show a
  level arrow. The graph leaves gaps longer than 30 minutes. The separate
  Auto path reading and source come directly from Ragtime's gear section.
- **By band** shows unique calls, median SNR across measured samples and
  greatest grid-centre distance from the current home grid. Missing grids
  do not contribute to distance.
- **Options → Follow radio band** follows supported rig bands. Choosing a
  band manually turns following off. **Follow session path** selects the
  active peer once a grid is available. This can send the home and peer
  grids to KC2G automatically. Neither option tunes or transmits.
- **Layers → Color by SNR** uses green for 0 dB or better, gold down to
  −10 dB, red below that and grey for missing readings. Switch it off for
  age colors. The Signals options menu has the same toggle.
- **Reception alerts** reports a Maidenhead field (first two grid letters)
  newly heard on a band after an hour of absence in the collected data, or
  an improvement of 6 dB or more since the previous same-band reading within
  30 minutes. Initial snapshots are silent. Notifications are grouped and
  limited to one per five minutes.

Live history holds up to 5,000 samples for 24 hours in memory. **Save 24h
locally** optionally retains calls, grid, frequency, band, SNR and UTC times
in `signals.json` in Prop's data directory. Switching it off deletes the
saved file. Old samples are pruned on load and while polling. Closing the
tab or revoking permission stops polling and clears in-memory observations.
Only the save option carries over on reopening. The existing Recent Work
log and modeled path history are separate.

### Color maps

Choose **Maps** in the toolbar. The **MUF** and **foF2** buttons also
open the two global maps directly. The legend stays visible as you zoom.
Use **Map hours ahead** to move from the run time to +24 hours. The UTC
time above the legend identifies the displayed map. The station path
summary and optional NOAA overlays retain their own current times.

| Map | Colors |
| --- | --- |
| MUF (3000 km) | Amateur band thresholds for the global 3000 km MUF |
| foF2 | Critical frequency in MHz |
| OPMUF | Operational MUF from your home grid, by band threshold |
| Reliability | Basic circuit reliability by 10% steps on the chosen band |
| Signal | Predicted signal on the chosen band in S units |
| Best band | Band with highest reliability, fading between 50% and 10% BCR |

The last four maps send the home grid and modeling parameters to KC2G.
Use the band menu on Reliability and Signal, and **Plan → Model power**
for power. The lowest MUF color includes values below 160m. Dark areas
may also indicate missing data. The maps use Next’s discrete color scales,
Natural Earth geography, UTC night shading and a white day/night boundary.

MUF, OPMUF and foF2 show numeric MHz readings for the selected map hour.
**Layers → MHz labels** toggles these readings. On MUF, foF2 and OPMUF maps,
path markers marked **OP** show current segment OPMUF when available.
Orange still identifies the segment with the lowest current reliability.

**Maps → Classic MUF** and **Classic foF2** retain the original SVG charts,
including their station readings.

- **Refresh** reloads the selected view. Related layers and hours reuse
  downloaded grids for the same run. Automatic refresh runs every
  15 minutes while a map is open and **Auto** is checked. Manual **Refresh**
  buttons share a five-minute cooldown across views, even after a failed
  request. Scheduled updates continue independently.
- The map starts zoomed to fill its canvas, centered on your configured
  station locator, with your callsign marked. Use the **mouse wheel** to zoom
  around the pointer and **drag with the left button** to pan. The map wraps
  horizontally across the dateline. **+ / −** zoom around the canvas centre.
- **Home** (or a double-click on the map) restores the station-centered view.
  **Full map** shows the world. Classic charts also show their original
  margins, titles and axes in this view. Wheel zoom works from Full map too.
- Your view survives chart refreshes, switching MUF/foF2 and reopening the
  tab. Changing your station locator returns to its Home view. Without a
  valid home locator the initial view is centered at 0° latitude/longitude.
- **Open KC2G** opens [KC2G Next](https://prop.kc2g.com/next/).
- A failed refresh keeps the previous chart for matching settings with a
  warning. A different hour or station configuration requires a new map.

Charts are interpolated estimates, not a guarantee of a working path.
Read the upstream explanation for measurement age and uncertainty. The
plugin does not transmit, tune the radio, or exchange charts over the air.

## 24-hour forecast

![24-hour forecast with 20 m reliability and MUF probability above the hourly band grid](docs/screenshots/forecast.png)

Enter a destination with **Grid…** or select one on a map or in Globus, then
choose **Forecast**. [KC2G Next](https://prop.kc2g.com/next/) supplies
hourly estimates for ten amateur bands from 160m to 10m, including 60m.
Click a cell or drag **Hours ahead** to inspect an hour. Blue shows
basic circuit reliability (BCR), pink shows MUF probability and the
dashed line shows the BCR threshold. Predicted signal power is in dBW.

- **OPMUF** shows KC2G’s operational maximum usable frequency for the
  selected path in MHz. The map summary uses the current sample. Forecast
  follows the hour slider. **More → Path MUF graph (MHz)** switches the
  graph between percentages and the four planner curves (OPMUF, MUF10,
  MUF50 and MUF90). Missing values leave gaps. The band grid, windows,
  lowest qualifying band and alerts continue to use BCR.
- **More → Model power** sets the modeled transmit power for the session.
  The default is 100 W with Next’s usable SSB profile (3 kHz bandwidth,
  6 dB required SNR), isotropic antennas and residential receiver noise.
  These are modeling assumptions. The plugin never changes the radio.
- **More → BCR threshold** sets the plugin’s session cutoff. A band qualifies
  when BCR is strictly above the cutoff (default 50%). Qualifying cells are
  green at 90% or higher and amber otherwise. Blue cells brighten as BCR rises
  up to the cutoff. A dot means missing data. When space permits, the selected
  band and hour show rounded BCR percentages. Select a cell for its precise value.
- **Lowest qualifying band** is the lowest sampled band above the cutoff
  at the selected hour. A dash means no qualifying sample. It cannot
  establish the continuous lowest usable frequency (LUF).
- **Find band by MHz…** selects the matching band. The display gives the
  actual representative frequency modeled by KC2G. There is no interpolation
  to an exact dial frequency. **More → Local time** switches planning times
  to the computer’s time zone. NOAA and map timestamps remain UTC.
- **More → Contact windows** ranks consecutive qualifying samples by length.
  Times are the first and last samples, not exact opening times.
- **Alert** shows a dialog on a transition above the cutoff. Changing
  power or cutoff resets the baseline. Changing band or destination or
  closing the tab turns alerts off. Path refresh runs every 15 minutes
  independently of map auto refresh.
- **More → NOAA three-day outlook** fetches [NOAA SWPC's forecast](https://www.swpc.noaa.gov/products/3-day-forecast)
  on demand. Daily peak Kp and radio blackout probabilities are global.
  The request includes no station information.
- **More → Clear path** removes the selection from both views and Globus.

## Plan contacts

Open **Plan** on any map, or **More** on Forecast. On a planning page
the page name is the same menu. Select MUF, foF2 or Forecast to return.

- **Save selected path** saves the destination under its current name.
  **Add favorite…** accepts a name and Maidenhead grid. Reusing a name
  replaces that entry. Up to 20 destinations are compared from your
  current home grid. Use **Remove** to delete one.
- **Band planner** shows BCR and the next hour’s change in percentage
  points. Each strip runs from the nearest sample to +24 hours.
  Click the row to select the station in Globus and open its forecast.
  The planner refreshes every 15 minutes while displayed.
- **Next** counts down to the first sampled change. **Span** estimates
  remaining time in range or the length of the next opening. A dash means
  the available samples do not establish the transition. The countdown
  updates every minute. A sample can be nearly an hour from real time.
- **Forecast → More → Hourly path details** compares the hourly BCR
  trend and lowest available reference segment. Scrub the slider to see
  the lowest sample on wider panels. Segment values are independent
  estimates and do not establish the actual reflection points.
- **Greyline** lists the next 24 hours of approximate sunrise, sunset and
  shared twilight at the two grid centers. It samples the [NOAA solar
  equations](https://www.gml.noaa.gov/grad/solcalc/solareqns.PDF) every
  two minutes. Shared twilight uses solar elevations from −6° through
  +3° at both ends. Terrain and local obstructions are excluded.
- **History** compares recorded KC2G model samples for the selected grid
  pair, band and modeled power with the same hour a day earlier. The delta
  is in percentage points. Older MHz records are kept separate until expiry. Recording is on
  by default. Only the nearest sample from each path lookup is kept,
  including favorites queried by the planner. **Record** pauses storage,
  and **Clear…** deletes all recorded samples after confirmation.
  The plugin prunes samples older than 30 days at startup and on writes.
  Favorites, recording preference and history use `propagation.sqlite3`
  in Ragtime's plugin data directory. Without that directory they last
  for the session only.

### Observations and space weather

**Reports** requests recent public spots from [WSPR Live](https://wspr.live/)
and [PSK Reporter](https://pskreporter.info/pskdev.html) using only the
first four characters of the home grid. Open the page or refresh it to
query. Each service is limited to one request per five minutes. Counts
show home-grid reports / reports also matching the destination grid,
in either direction, for the past hour. Requests ask for up to 5,000
WSPR and 500 PSK Reporter records. Reports can overlap between services.
Missing locators, sampling and receiver coverage affect the totals.
Zero reports cannot establish that a band is closed. KC2G uses the
representative frequency for each band.

**Solar** shows NOAA SWPC's daily F10.7 flux, sunspot count, estimated
planetary A, Kp and GOES 0.1–0.8 nm X-ray class with their individual
dates or timestamps. Missing values are omitted. It refreshes every 15
minutes while open.

On any map, **Layers** toggles one NOAA overlay at a time. **Aurora**
uses [OVATION](https://services.swpc.noaa.gov/json/ovation_aurora_latest.json)
values from 5 in violet and 40 in pink. **D-layer absorption** uses
[D-RAP](https://services.swpc.noaa.gov/text/drap_global_frequencies.txt)
affected frequencies above zero in orange and at least 10 MHz in red.
The status bar gives the layer's valid time. These layers follow map
zoom and pan, independently of the forecast slider. They give regional
context and do not adjust KC2G's prediction.

## Stations and path forecasts in the Propagation tab

Click the propagation map to select a destination. A station dot selects its
stored grid square; empty map selects the grid square under the pointer. The
tab draws the great-circle path over the chart, with path BCR at the midpoint
or reference-segment values on longer paths. The summary shows the path BCR,
prediction time, approximate distance and initial bearing. Shift-click the
map or choose **Layers → Clear path** to clear it. Dragging still pans.

**Layers** toggles station dots, station labels and the selected path.
Prop reads the last 14 days of Recent Work from the local Ragtime `paths.log`
on standard installations. It checks for changes every minute, on map
refresh and when looking up a callsign. The log is read-only. Prop uses up to
the last 8 MiB and displays up to 500 located stations. The age menu defaults
to **14 days** and also offers **15 minutes**, **1 hour** and **24 hours**.

Green dots indicate local receptions under 15 minutes old and gold dots
indicate older receptions. Purple means no local reception time is known.
A grid update, contact or report of another station hearing you does not
count as a local reception. Locations are shown at grid centres. Loading
markers does not request forecasts for the list.

In **Recent work** or **Heard stations**, right-click a callsign and choose
**Ragtime Prop → Show path forecast**. This opens the Propagation tab using the
latest known grid even if the marker is filtered out. If no location is known, a
side panel lets you enter its 4- or 6-character grid; alternatively, select
the station's dot on Globus. Entered grids are kept for this plugin run and
do not count as receptions. Cancel clears the unresolved selection.
The existing callsign menu supplies only the callsign, with no locator or
reception time. Ordinary row selections are not exposed to plugins, so this
uses the existing right-click menu without changing Ragtime.

The background **MUF · 3000 km** chart and the selected **path BCR** are
different model predictions. The station overlay also works over foF2.

## Path MUF and reliability on Globus

Click any point or station dot on Globus to draw a cyan great-circle path from your
configured station locator. A single midpoint label shows **whole-path OPMUF** in MHz
or band BCR when OPMUF is unavailable. Hover over the route for BCR and
time, the endpoints for station details, or a sample for segment predictions.
**Shift-click** the globe to clear it. You can also right-click and choose
**Ragtime Prop → Show path forecast here** or **Clear forecast path**.
This uses Ragtime's existing Globus API;
no Ragtime host changes are required. Contact-list selection is not exposed
by that API, so it does not trigger this feature.

The plugin reads KC2G’s `/api/latest_run.json` and queries
`/hfprop/planner.json` with the run ID, transmit and receive grids and
modeled station settings. The planner table and its parallel `muf` array use UTC hour indices 0–23
and a separate slot 24 for the last sample. The first sample uses the
run target time. The original MUF(3000 km) and foF2 map images are separate.
Globus station selections use a known grid when available. Otherwise the
destination is the centre of the grid square at the clicked point. When selecting a station, click near its dot's centre, especially when
the globe is zoomed out. Your station needs a valid configured grid locator.
No callsign location is guessed.

Ragtime identifies the nearest station dot within its existing hit radius
(currently 6 display pixels). A station hit takes priority over this plugin's
overlapping marks. The plugin API supplies the station's callsign and the
clicked grid square, but no station-position list or exact station coordinate;
the plugin therefore cannot widen the radius or snap to the true dot centre.

The selected path refreshes every 15 minutes, including when the Propagation
tab is closed. Recent predictions are cached for 15 minutes. Switching
stations or clearing the path discards late replies. An unavailable or stale
prediction displays **BCR unavailable**, never an old value as current.
This makes HTTPS requests only; it does not send anything over radio.

The Propagation tab shares this selection and has a white-on-dark path summary that stays readable
regardless of globe lighting. It labels the end-to-end prediction **path BCR**.
Ragtime's existing Globus API fixes globe label text to dark blue and does not
offer text colour, outlines or background plates; the tab summary avoids that
contrast limitation without changing Ragtime.

For routes longer than 3000 km, the plugin also queries independent **reference
segment BCR estimates**: approximately 3000 km segments along the same great circle,
with centres inside the selected route. The summary lists up to seven samples as
**S1**, **S2**, etc., in order from home to destination. The lowest available
sample has an orange dot and **LOW** in its tooltip. Longer routes get more samples;
near-3000 km routes get just one to avoid overlapping labels. These are
point-to-point predictions for reference segments, **not local MUF chart
readings or the actual reflection hops used by the whole-path model**. Their
minimum is labelled **Lowest sampled segment**, not a replacement path BCR.
The summary lists all values and flags partial data. Hover a sample for its
prediction time. Endpoints are quantized to six-character grid squares, so
segment lengths are approximate. Predictions use at most three simultaneous
HTTPS requests, with a 15-minute cache and refresh interval.

## Build an installable ZIP

```sh
python3 scripts/build_ragtime_plugin.py
# On Windows:
py -3 scripts/build_ragtime_plugin.py --windows
```

Output goes into `dist/`. Run setup first to include the binary renderer;
build on each target platform for a platform-specific archive. Without
`vendor/`, the ZIP is source-only and requires `resvg-py` installed in the
Python that launches the plugin. The SDK is included in either case.

## Development

```sh
python3 -m unittest discover -s tests -v
```

Tests use Ragtime's FakeRagtime host to exercise map centering, pan and zoom,
dateline wrapping, native tab painting, chart
selection during downloads, offline retention, refresh deduplication and tab
lifecycle. No radio or network is needed for these tests.

Source layout follows the sibling `tcarwash/radio_arcade` and
`tcarwash/pixelqso` projects: `integrations/ragtime/` is the complete
installable plugin and `scripts/` contains setup and packaging tools.

App ID `0xF102` is experimental and local to this plugin; it has no on-air
protocol. Change it if another locally installed plugin uses the same ID. This is a
local prototype; obtain an assigned application ID before public release,
as required by Ragtime’s protocol documentation.

## Attribution

Maps are served by **Andrew KC2G** at https://prop.kc2g.com/. Upstream credits
funding from **WWROF** and ionosonde data distributed through **GIRO** and
**INGV**: https://prop.kc2g.com/acknowledgments/. This is an independent
Ragtime integration. Charts are downloaded at runtime, not redistributed
with the plugin. The upstream model source is https://github.com/arodland/prop.

The vendored Ragtime Python SDK retains its upstream MIT license in
`integrations/ragtime/LICENSE-RAGTIME-SDK`. SVG rasterization uses
`resvg-py`: https://pypi.org/project/resvg_py/.

## License

Original Ragtime Prop code and documentation are licensed under the
[MIT License](../LICENSE), copyright 2026 Ben Lipsey (pdxlocations).
An identical license is included in `integrations/ragtime/LICENSE` for
standalone plugin installs.

Third-party components retain their original licenses. See
[third-party notices](integrations/ragtime/THIRD_PARTY_NOTICES.md) for the
Ragtime SDK, resvg-py and the renderer's Rust dependencies. These notices
and license texts are included in installable ZIPs. KC2G charts, predictions
and upstream data are external resources and are not covered by this
repository's MIT license.
