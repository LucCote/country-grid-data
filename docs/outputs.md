# Outputs

`<out>` is the output folder (`cgd doctor` → `paths.out`); `countries/` is in the toolkit
unless the site settings move it.

## In version control: `countries/ISO3/`

| File | Content |
| --- | --- |
| `profile.yaml` | every parameter of the build, commented; changed only by `cgd decide` |
| `decisions/<id>.json` | decision records, acceptances and waivers; `superseded/` keeps replaced versions |
| `proposals/*.md` | options the toolkit lacks, for a human to review |
| `LOG.md` | the narrative of the build, one dated entry per step |
| `citation.yaml` | citation metadata for the dataset (`cgd report` writes a template) |

## Per year: `<out>/ISO3/YEAR/`

| File | Content |
| --- | --- |
| `network_pypsa_earth.nc` | the built network (PyPSA netCDF): buses, lines, links, generators, storage, hourly demand and availability |
| `powerplants.csv`, `powerplants_raw.csv` | the plant list after and before the cleanup (`DateIn_imputed` flags made-up commissioning years) |
| `demand_profiles.csv` | hourly demand per bus |
| `pypsa_earth_config.yaml`, `busmap_elec_s_<nodes>.csv` | the PyPSA-Earth settings used; which simplified bus went to which node |
| `checks.json` | every stage's checks |
| `manifest.json` | every stage's manifest |
| `stages/<stage>/result.json` | the stage's status, summary, checks and outputs |
| `stages/<stage>/manifest.json` | its inputs and outputs with SHA-256, the profile hash, decisions in force, code and package versions |
| `stages/<stage>/network.nc` | the intermediate network of network-editing stages (network, renewables, hydro) |
| `stages/plants/plant_cleanup.json` | every plant relabelled or dropped, and the scaling to the reference |
| `stages/demand/demand_record.json` | filled hours, relabelled years, scale factors |
| `dispatch/dispatch_solved.nc` | the solved hourly dispatch |
| `dispatch/network_dispatch.nc` | the network with raised line limits and the shedding generators, unsolved |
| `dispatch/line_adjustments.csv` | each raised or added line: limit before and after, times raised, MW·km, peak use |
| `dispatch/dispatch_status.json` | shedding per solve and per bus, the raising rounds, why raising stopped |

## Per country: `<out>/ISO3/`

| Path | Content |
| --- | --- |
| `weather/cutouts/ISO3-YEAR-era5.nc`, `weather/status_YEAR.json` | ERA5 cutouts and their download status and hash |
| `workspaces/YEAR/` | PyPSA-Earth's run folder for the year (its own copy of the code, links to the data) |
| `reference/survey.json` | the survey's output |
| `report/` | `methods.md`, `validation_*.csv`, `checks.csv`, `references.bib`, `licences.md`, `CITATION.cff` |
| `release/VERSION/` | a frozen release: networks, tables, checks, manifests, report, profile and records, source lock, `SHA256SUMS`, `release.json` |
| `agent/` | `run_agent.py` sessions: `session.json`, one log per tool call (`calls/`), drafted records |

## Reading a network

```python
import pypsa
n = pypsa.Network("network_pypsa_earth.nc")          # load on a compute node: large countries are GBs
solved = pypsa.Network("dispatch/dispatch_solved.nc")
solved.generators_t.p.sum().groupby(solved.generators.carrier).sum() / 1e6   # TWh by carrier
```

Shedding generators have carrier `load shedding`; net imports, when modelled (D-GR-07), have
carrier `imports`.
