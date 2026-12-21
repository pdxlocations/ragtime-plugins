# Ragtime Prop

A native propagation chart plugin for Ragtime. It displays KC2G's live **MUF
(3000 km)** and **foF2 / NVIS** world maps inside a Propagation tab, retaining
the original map labels, contours, station readings, timestamp and greyline.

Ragtime Prop uses KC2G’s published charts and short-path predictions. It does not run its
own ionospheric model. Internet access is required. Chart interpretation and
upstream details: https://prop.kc2g.com/about/.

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

- Choose **MUF** for 3000 km long-hop propagation, or **foF2** for
  vertical-incidence critical frequency. Both charts use MHz.
- **Refresh** retrieves the selected chart. Automatic refresh runs every
  15 minutes while the tab is open and the checkbox is enabled.
- The map starts zoomed to fill its canvas, centered on your configured
  station locator, with your callsign marked. Use the **mouse wheel** to zoom
  around the pointer and **drag with the left button** to pan. The map wraps
  horizontally across the dateline. **+ / −** zoom around the canvas centre.
- **Home** (or a double-click on the map) restores the station-centered view.
  **Full map** shows the complete original chart, including its title, axes
  and colour legend. Zoomed views crop those margins to fill the canvas with
  the geographic map. Wheel zoom works from Full map too.
- Your view survives chart refreshes, switching MUF/foF2 and reopening the
  tab. Changing your station locator returns to its Home view. Without a
  valid home locator the initial view is centered at 0° latitude/longitude.
- **Open KC2G** opens the selected map on its original website.
- A failed download keeps the previous chart visible with a warning. The
  status bar shows retrieval time; the map itself shows its model timestamp.

Charts are interpolated estimates, not a guarantee of a working path.
Read the upstream explanation for measurement age and uncertainty. The
plugin does not transmit, tune the radio, or exchange charts over the air.

## 24-hour forecast

Enter a destination with **Grid…** or select one on a map or in Globus, then
choose **Forecast**. The existing KC2G path request supplies up to 25 hourly
samples. Blue shows maximum usable frequency (MUF), pink shows lowest usable
frequency (LUF), and a dashed line marks the selected frequency when on scale.
Click a cell or drag **Hours ahead** to inspect the time and MHz values. Each column represents
one sample. Gaps stay empty.

The grid checks one representative frequency per band, independent of the dial.
Use the band menu → **Set frequency…** for an exact value from 1.8 to 30 MHz.
This adds a Custom row and applies the frequency to planning and alerts.
The frequency is session-only. **More → Local time** uses the computer's
time zone for forecast hours, windows, greyline times and history. The map
and NOAA products retain UTC.
The selected row's frequency appears below the grid. Green is within range,
amber is within range and within 10% of either limit, slate is outside, and
a dot marks missing data. These estimates do not account for your antenna,
power or noise level.

- **More → Contact windows** lists consecutive in-range samples, longest
  first. Times are the first and last samples, not exact opening times.
- **Alert** shows a Ragtime dialog when a refresh changes the selected band
  from outside to in range. It starts off and resets when you change the
  band or path or close the tab. Path refresh runs every 15 minutes
  independently of map auto refresh.
- **More → NOAA three-day outlook** fetches [NOAA SWPC's forecast](https://www.swpc.noaa.gov/products/3-day-forecast)
  on demand. Daily peak Kp and radio blackout probabilities are global.
  The request includes no station information.
- **More → Clear path** removes the selection from both views and Globus.

## Plan contacts

Open **Plan** on either map, or **More** on Forecast. On a planning page
the page name is the same menu. Select MUF, foF2 or Forecast to return.

- **Save selected path** saves the destination under its current name.
  **Add favorite…** accepts a name and Maidenhead grid. Reusing a name
  replaces that entry. Up to 20 destinations are compared from your
  current home grid. Use **Remove** to delete one.
- **Band planner** shows the current range, MUF and its change over the
  next hour in MHz. Each strip runs from the nearest sample to +24 hours.
  Click the row to select the station in Globus and open its forecast.
  The planner refreshes every 15 minutes while displayed.
- **Next** counts down to the first sampled change. **Span** estimates
  remaining time in range or the length of the next opening. A dash means
  the available samples do not establish the transition. The countdown
  updates every minute. A sample can be nearly an hour from real time.
- **Forecast → More → Hourly path details** compares the hourly MUF
  trend and lowest available reference segment. Scrub the slider to see
  the lowest sample on wider panels. Segment values are independent
  estimates and do not establish the actual reflection points.
- **Greyline** lists the next 24 hours of approximate sunrise, sunset and
  shared twilight at the two grid centers. It samples the [NOAA solar
  equations](https://www.gml.noaa.gov/grad/solcalc/solareqns.PDF) every
  two minutes. Shared twilight uses solar elevations from −6° through
  +3° at both ends. Terrain and local obstructions are excluded.
- **History** compares recorded KC2G model samples for the selected grid
  pair with the same hour a day earlier, when available. Recording is on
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

On either map, **Layers** toggles one NOAA overlay at a time. **Aurora**
uses [OVATION](https://services.swpc.noaa.gov/json/ovation_aurora_latest.json)
values from 5 in violet and 40 in pink. **D-layer absorption** uses
[D-RAP](https://services.swpc.noaa.gov/text/drap_global_frequencies.txt)
affected frequencies above zero in orange and at least 10 MHz in red.
The status bar gives the layer's valid time. These layers follow map
zoom and pan, independently of the forecast slider. They give regional
context and do not adjust KC2G's prediction.

## Stations and Path MUF in the Propagation tab

Click the propagation map to select a destination. A station dot selects its
stored grid square; empty map selects the grid square under the pointer. The
tab draws the great-circle path over the chart, with Path MUF at the midpoint
or reference-segment values on longer paths. The summary shows the Path MUF,
prediction time, approximate distance and initial bearing. Shift-click the
map or choose **Layers → Clear path** to clear it. Dragging still pans.

**Layers** toggles station dots, station labels and the selected path. The
adjacent age menu filters stations to **15 minutes**, **1 hour**, or **24 hours**.
Green dots are receptions less than 15 minutes old; gold dots are older.
Purple dots are stations selected on Globus or entered manually, with no known reception time.
Selecting a globe dot does not mark it as recently heard. Selecting a station
on this map also shows its known last-heard age in the summary.

This uses only Ragtime's existing plugin API. It cannot read Ragtime's full
heard list, ordinary chat traffic, or historical station positions. It learns
locations from station dots clicked on Globus (including the Path MUF context
menu) and from located messages delivered to this plugin's own application ID.
Because this plugin does not transmit, those messages will normally be absent;
globe selections are the primary way to populate the map. Globe locations are
the clicked grid square, not a precise station position. All locations are
shown at grid-square centres. The list is held in memory for this plugin run,
limited to 500 stations and 24 hours; no callsign locations are guessed.
Age filters refresh once per minute while the plugin runs.

In **Recent work** or **Heard stations**, right-click a callsign and choose
**Ragtime Prop → Show path MUF**. This opens the Propagation tab using the
station's location already known to the plugin. If no location is known, a
side panel lets you enter its 4- or 6-character grid; alternatively, select
the station's dot on Globus. Entered grids are kept for this plugin run and
do not count as receptions. Cancel clears the unresolved selection.
The existing callsign menu supplies only the callsign, with no locator or
reception time. Ordinary row selections are not exposed to plugins, so this
uses the existing right-click menu without changing Ragtime.

The background **MUF · 3000 km** chart and the selected **Path MUF** are
different model predictions. The station overlay also works over foF2.

## Path MUF on Globus

Click any point or station dot on Globus to draw a cyan great-circle path from your
configured station locator. Short routes show **Path MUF in MHz** at the
midpoint; longer routes show reference-segment readings as described below.
**Shift-click** the globe to clear it. You can also right-click and choose
**Ragtime Prop → Show path MUF here** or **Clear MUF path**.
This uses Ragtime's existing Globus API;
no Ragtime host changes are required. Contact-list selection is not exposed
by that API, so it does not trigger this feature.

The plugin queries KC2G's `/api/ptp.json` short-path prediction for the two
locations, chooses the prediction hour nearest the current UTC time and
shows that time in the path's tooltip. This is a point-to-point model value,
not a MUF(3000 km) chart reading or a guarantee that the path is usable.
The destination is the centre of the six-character grid square at the clicked
point. When selecting a station, click near its dot's centre, especially when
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
prediction displays **MUF unavailable**, never an old value as current.
This makes HTTPS requests only; it does not send anything over radio.

The Propagation tab shares this selection and has a white-on-dark path summary that stays readable
regardless of globe lighting. It labels the end-to-end prediction **Path MUF**.
Ragtime's existing Globus API fixes globe label text to dark blue and does not
offer text colour, outlines or background plates; the tab summary avoids that
contrast limitation without changing Ragtime.

For routes longer than 3000 km, the plugin also queries independent **reference
segment MUFs**: approximately 3000 km segments along the same great circle,
with centres inside the selected route. Up to seven samples are shown as
**S1**, **S2**, etc., in order from home to destination. The lowest available
sample has an orange dot and **LOW** label. Longer routes get more samples;
near-3000 km routes get just one to avoid overlapping labels. These are
point-to-point predictions for reference segments, **not local MUF chart
readings or the actual reflection hops used by the whole-path model**. Their
minimum is labelled **Lowest sampled segment**, not a replacement Path MUF.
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
