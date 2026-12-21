# Third-party notices

The MIT license in `LICENSE` covers the original Ragtime Prop code and
documentation. The components and external services below retain their own
copyrights and license terms.

## Ragtime Python SDK

- Files: `ragtime_plugin/`.
- Copyright: 2026 Jeffrey Baitis.
- License: MIT; original notice reproduced in [LICENSE-RAGTIME-SDK](LICENSE-RAGTIME-SDK).
- Upstream: https://github.com/baitisj/ragtime (Python SDK under `plugins/python/ragtime_plugin/`).

## resvg-py

- Package: `resvg_py` 0.5.0, bundled under `vendor/` in platform archives.
- Copyright: 2024 baseplate-admin.
- License: MIT; the installed wheel's original notice is reproduced in
  [LICENSE-RESVG-PY](LICENSE-RESVG-PY) and retained in its package metadata.
- Source release: https://pypi.org/project/resvg_py/0.5.0/.
- Source repository: https://github.com/baseplate-admin/resvg-py.

The native renderer incorporates Rust dependencies, including resvg, usvg,
tiny-skia and PyO3. Their notices are reproduced in
[LICENSE-RENDERER-DEPENDENCIES.txt](LICENSE-RENDERER-DEPENDENCIES.txt), with a
package/version index and original license texts. That inventory comes from
all registry packages in the published 0.5.0 source distribution's
[Cargo.lock](licenses/resvg-py-0.5.0.Cargo.lock). It includes platform and build
dependencies, rather than claiming that every listed package is linked into
every wheel. Dual-license alternatives are preserved as published; they do
not change the license of Ragtime Prop's original code.

Source-only archives contain the notices but do not bundle the renderer.
Platform archives retain the renderer wheel's own metadata and license files.

## Map geography

- File: `ragtime_prop/countries-50m.json` from [world-atlas 2.0.2](https://github.com/topojson/world-atlas).
- Copyright 2013–2019 Michael Bostock. See [LICENSE-WORLD-ATLAS](LICENSE-WORLD-ATLAS).
- Geography adapted from [Natural Earth](https://www.naturalearthdata.com/about/terms-of-use/) public domain data.

## KC2G charts, predictions and upstream data

- Service: https://prop.kc2g.com/ by Andrew KC2G.
- Hourly data and color scales: [KC2G Next](https://prop.kc2g.com/next/).
- Explanation: https://prop.kc2g.com/about/.
- Acknowledgments: https://prop.kc2g.com/acknowledgments/.
- Upstream model source: https://github.com/arodland/prop.

KC2G acknowledges WWROF support and ionosonde data distributed through GIRO
and INGV. Ragtime Prop downloads charts and predictions at runtime; these
assets and upstream model code are not included in this distribution.
The repository's MIT license does not license those external assets, data,
services, names or trademarks. This is an independent integration.
