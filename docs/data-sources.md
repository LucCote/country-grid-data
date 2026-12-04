# Data sources

Every external dataset the toolkit reads is listed in
[`cgd/sources/registry.yaml`](../cgd/sources/registry.yaml): its URL, licence, citation and
how it is fetched. Builds read only pinned copies, so a dataset that changes upstream (Ember
publishes monthly; OpenStreetMap changes daily) never changes a build silently.

<!-- generated:data-sources -->
| Source id | Dataset | Fetched | Licence | Used for |
| --- | --- | --- | --- | --- |
| `ember_yearly` | Ember yearly electricity data (global) | url | CC BY 4.0 | capacity by fuel (plants, renewables); annual demand and generation (checks); net imports |
| `ember_monthly` | Ember monthly electricity data (global) | url | CC BY 4.0 | monthly hydro generation (hydro) |
| `irena_statistics` | IRENA Renewable Energy Statistics, 2025H2 extract | local | IRENA terms: non-commercial use (as stated in PyPSA-Earth's code) | renewable capacity estimate; hydro magnitudes before monthly scaling |
| `demandcast` | DemandCast hourly electricity demand (forecasts on the historical period) | local | to be confirmed before release | hourly national demand |
| `technology_data` | PyPSA technology-data cost assumptions v0.13.2 | url | CC BY 4.0 (data), GPL-3.0 (code) | marginal costs; efficiencies |
| `gadm` | GADM administrative areas, version 4.1 | workspace | GADM licence: non-commercial; no redistribution without permission | demand split over nodes; country shape |
| `worldpop` | WorldPop population counts 2020, UN-adjusted, constrained | workspace | CC BY 4.0 | demand split over nodes; check C-DM-03 |
| `osm` | OpenStreetMap power infrastructure extract (via earth-osm) | workspace | ODbL 1.0 | transmission grid |
| `powerplantmatching_inputs` | powerplantmatching input databases (GEM trackers, GEO, GPD, CARMA, ...) | local | CC BY 4.0 (GEM trackers); others per database | power plant list |
| `ncar_era5` | ERA5 hourly reanalysis on single levels (NSF NCAR copy, ds633.0) | none | Copernicus licence (attribution) | weather cutouts (wind, solar, runoff, temperature) |
| `national_statistics` | National statistics entered by hand (peaks, pumped storage, inflows, capacity) | manual | per row | checks C-DM-02 and C-PL-04; options scale_to_national, national_monthly, cap_to_reference |
| `worldbank_pink_sheet` | World Bank Commodity Price Data (The Pink Sheet), monthly prices | url | CC BY 4.0 | monthly fuel prices (D-DS-05 market_monthly): Natural gas Europe, Coal South African, Crude oil Brent |
| `ecb_usd_per_eur` | ECB euro reference exchange rate, US dollar, monthly average | url | ECB statistics: free reuse with source acknowledged | converting Pink Sheet USD prices to EUR (D-DS-05) |
| `eex_eua_auctions` | EEX Emission Spot Primary Market Auction Reports 2012-2025 (EU allowance auctions) | url | EEX public market data: to be confirmed before release | monthly EU ETS allowance price (D-DS-05 eu_ets_monthly) |
<!-- /generated:data-sources -->

## How pinning works

* `cgd sources fetch SOURCE [--key KEY]` copies the dataset once into the snapshots folder
  (content-addressed by SHA-256) and records it in [`cgd/sources/lock.json`](../cgd/sources/lock.json):
  files, hashes, retrieval date and URL. Keep `lock.json` in version control; it is what
  replay and the report cite.
* A snapshot is never replaced silently: `fetch` keeps the current one. `--update` takes a
  new one, which becomes current; the old entry stays in the lock file. Updating a source is a
  deliberate step: rebuild and say so in the log.
* Reading a snapshot verifies its hash; a changed file stops the build.
* Fetch methods: `url` (download), `local` (copy a file or folder, e.g. from PyPSA-Earth's
  data bundle), `workspace` (archive what PyPSA-Earth downloaded during the grid stage:
  OpenStreetMap, GADM, WorldPop), `manual` (a table a human maintains), `none` (too large to
  snapshot: ERA5 cutouts are hashed in each manifest instead).
* Keys: country-scoped sources (GADM, WorldPop, OSM) are pinned per ISO3; the cost table per
  cost year (`--key 2020`); the rest once (`global`).

`cgd sources status ISO3` lists what is pinned and the coverage gaps of the sources (for
example, DemandCast ending in 2024) together with the decisions they trigger.

## National statistics

Numbers no registered dataset provides (a national peak, pumped storage capacity, monthly
inflows) are entered by hand in
[`cgd/sources/manual/national_statistics.csv`](../cgd/sources/manual/national_statistics.csv),
one row per number with its own source. The format and the quantities checks and options use
are in [its README](../cgd/sources/manual/README.md). Adding rows is adding data: a human
approves them, then `cgd sources fetch national_statistics --update` pins the new version.

## Adding a source

A new source is a new entry in `registry.yaml` with its licence and citation, reviewed by a
human (it changes what results depend on). Then add its reader to `cgd/references.py` (or the
stage that uses it), a test with a small fixture, and its row appears in the table above the
next time `python -m cgd.docgen` runs.

## Licences and redistribution

The report writes a licence table for the sources a country used (`report/licences.md`).
Two need care when publishing a dataset:

* **GADM** forbids redistribution without permission: releases include node loads derived
  from it, never the shapes. `cgd release` leaves the shapes out.
* **IRENA statistics** are for non-commercial use, as stated in PyPSA-Earth's code.

Confirm the licences the registry marks "to be confirmed" (DemandCast, EEX auction data)
before a public release.
