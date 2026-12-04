# Workflow: building one country, step by step

Commands are written `cgd ...`; run them as `<PyPSA-Earth env python> -m cgd ...` from the
toolkit folder (`cgd doctor` prints both). `ISO3` is the country code, `YEAR` one year of
the profile. Stages run for hours; each uses at most the profile's compute budget
(`resources`), capped by the machine, and resumes where it stopped if interrupted.

## 0. Set up

1. `cgd doctor`: must say `ready: true`. Report failing checks and their fixes; stop if any.
2. `cgd new ISO3 --years 2020-2025` if `countries/ISO3/profile.yaml` does not exist.
3. `cgd sources status ISO3`. Pin each missing source once:
   `cgd sources fetch ember_yearly`, `ember_monthly`, `irena_statistics`, `demandcast`,
   `powerplantmatching_inputs`, `technology_data --key 2020`. OSM, GADM and WorldPop are
   pinned automatically when the grid stage downloads them.
4. Read `coverage_gaps`: each names the decision it triggers (DemandCast's last year →
   D-DM-04; IRENA's last hydro year → D-HY-02). Tell the human.

## 1. Survey

`cgd survey ISO3` writes the country-dependent defaults (weather box, renewable carriers)
and sizes the compute budget. From its output:

* **Node count (D-GR-01).** `suggested_nodes` scales with demand; 50 is the default. Large
  countries lose meaning at 50 (check C-GR-03 later). Full resolution (`grid.nodes: all`)
  keeps every simplified bus: thousands of buses for a large country, far more memory
  and time, above all for dispatch. Say which you choose and why; write the record if it is
  not the default.
* **`attention`** lists what will likely need a decision: large hydro, offshore wind,
  big net imports, a large "other fossil" fleet, no registered national peak.

## 2. Weather

`cgd weather ISO3 YEAR` for every year. Downloads
from NCAR's ERA5 copy resume where they stopped. Read C-WX-01 (complete cutout).

## 3. The anchor year, stage by stage

The anchor (first) year builds the grid and its clustering; the other years reuse them.
Run one stage at a time and read its checks before going on:

```bash
cgd build ISO3 YEAR --until grid        # then --until demand, plants, network, renewables, hydro, assemble
cgd checks ISO3 YEAR --stage <stage>
```

A build stops at a failed check that no record answers; answer it, then run the same
command again. What to look at in each stage:

| Stage | Checks | Look for |
| --- | --- | --- |
| grid | C-WX-02 | the weather box covers every bus region (and the offshore EEZ if offshore wind is modelled) |
| demand | C-DM-01, C-DM-02, C-DM-04 | annual level vs Ember (D-DM-05); years after the demand source ends (D-DM-04); no empty hours |
| plants | C-PL-01, C-PL-02, C-PL-06 | C-PL-01 is judged **before** the Ember scaling, so it exposes mislabelled fleets. Open `<out>/ISO3/YEAR/stages/plants/plant_cleanup.json` and read the largest relabels and duplicates, not only totals. C-PL-06: plants whose commissioning year was made up are flagged `DateIn_imputed` (D-PL-08); tell the human that anything using vintages must treat them as undated |
| network | C-GR-01..04, C-DM-03, C-PL-03, C-WX-02 | converter buses (D-GR-02), islands (D-GR-03), load piled on remote nodes (D-DM-02), plants lost to unknown carriers (D-PL-02) |
| renewables | C-RE-01, C-RE-02 | a capacity factor far from Ember's needs D-RE-02 |
| hydro | C-HY-01..03 | water every month; the summary's `inflow_placement` shows how much inflow moved to reservoirs with turbine room (D-HY-04) |
| assemble | C-PL-04, C-PL-05 | pumped storage vs statistics (D-PL-06); a firm margin above 60% means no shedding can ever happen (D-PL-07) |

Then give the human one table for the anchor year: demand, peak, capacity by fuel and
energy by source, each next to its reference.

## 4. The other years

`cgd build ISO3 YEAR` for each remaining year. They
reuse the anchor's grid and clustering; C-GR-04 confirms the grid is identical. Read every
year's checks: references change between years (a hydro gap, a demand source ending).

## 5. Dispatch

`cgd dispatch ISO3 YEAR` for each year (one at a time if solver licences are scarce). It solves the full year hourly, raising the line
limits that force load shedding until the grid sheds nothing. Read per year:

* **C-DS-01** generation by fuel vs Ember, and **C-DS-05** fossil CO2: the mix can pass fuel
  by fuel while CO2 is off. Coal running where Ember has gas (or the reverse) is a cost
  question: in a country with a carbon price, or in years when fuel prices moved, consider
  D-DS-05 (`dispatch.fuel_prices: market_monthly`, `dispatch.carbon_price: eu_ets_monthly`;
  pin `worldbank_pink_sheet`, `ecb_usd_per_eur`, `eex_eua_auctions` first). Bioenergy running
  flat out above Ember's figure: D-PL-09. Large net imports or exports: D-GR-07.
* **C-DS-06** share of reservoir inflow spilled: above 5% the water is where turbines
  cannot use it (D-HY-04) or storage is too short (D-HY-03).
* **C-DS-02** shedding left and the `stop` reason. `shedding_not_caused_by_lines` means a
  generation shortfall, not the grid: look at the fleet, outages, demand level and hydro.
  Accepting shedding above 1% of demand needs the human.
* **C-DS-03** the largest raise: five times or more into a remote node usually points back
  to demand placement (D-DM-02).
* **C-DS-04** memory and time against the compute budget: raise `resources` in the profile
  (not a decision) before the next run if near them.

## 6. Report and hand over

`cgd report ISO3` writes `report/methods.md` (generated from the profile and records),
validation tables, BibTeX and the licence table. Hand the human: every non-default decision
with its evidence, the open warnings and failures, what is uncertain, and the records
awaiting approval. They approve (`cgd approve`), fill in `countries/ISO3/citation.yaml`,
and run `cgd release` themselves.

## Resuming and replaying

* `cgd status ISO3` shows, per year and stage: done or not, open failures and warnings,
  and results made stale by a later decision. Rerun stale stages in order.
* `cgd replay ISO3 --root DIR` rebuilds everything from the profile, approved records and
  pinned snapshots, without an agent; `--compare` checks it against the original.
