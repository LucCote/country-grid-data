# Troubleshooting

Start with `cgd doctor`: most problems show up there with their fix. Then `cgd status ISO3`
for where a build stands, and the output of the command that ran the stage (for the agent:
`<out>/ISO3/agent/calls/`).

## Setting up

**`pypsa_earth`: "has local changes" or "is at …, not the pinned …".** The toolkit runs only
an unmodified clone at the commit in `pypsa_earth.pin`. Run `./get_pypsa_earth.sh <folder>`
into a clean folder and set `CGD_PYPSA_EARTH` (or `pypsa_earth` in the site file) to it. Do
not point it at a PyPSA-Earth you use for other work.

**`packages`: missing modules.** `cgd` is running with a Python that is not PyPSA-Earth's
environment. Use `$CGD_PYPSA_EARTH/.pixi/envs/default/bin/python -m cgd`.

**`install`: "docs/decisions.md is not next to the package".** The toolkit was installed
from a wheel; it reads its catalogues from `docs/`. Install from a clone (`pip install -e .`).

**GDAL or PROJ errors ("Cannot find proj.db", "GDAL data directory … does not appear to
contain GDAL data files").** Set the data paths of the environment (`run_agent.py` does this itself):
`export GDAL_DATA=$CGD_PYPSA_EARTH/.pixi/envs/default/share/gdal PROJ_DATA=$CGD_PYPSA_EARTH/.pixi/envs/default/share/proj`.

**`sources`: "not pinned yet".** Run the `cgd sources fetch` commands the check lists. The
grid stage refuses to start until the global sources are pinned.

## A stage will not run

**`"status": "blocked"`.** The `blockers` list says why:

| Blocker | Do |
| --- | --- |
| `weather.box is not set: run cgd survey` | run `cgd survey ISO3` |
| `<stage> is not complete for YEAR` | run the earlier stage (or `cgd build ISO3 YEAR`, which starts at the first incomplete one) |
| `<stage>: C-XX-NN failed and is not resolved` | answer the failure: a decision record that fixes it (then rerun that stage), or an approved waiver |
| `the anchor year … has not completed grid/network` | build the anchor year's grid and network stages first |
| `Profile/decisions not in order: …` | a profile value differs from its default without a record, or a record is invalid; `cgd validate ISO3` lists them |

**"Another process holds …/.lock".** Another process is running the same stage of the same year.
Wait for it, or, if it died, delete the lock file.

**A stage's result says `"stale"`.** A decision changed the profile, or an earlier stage
reran, after this stage ran. Rerun it (and the stages after it).

## A stage failed

`result.json` holds `error`; the log holds the traceback.

* **Snakemake rule failed**: look at PyPSA-Earth's log for the rule in
  `<out>/ISO3/workspaces/YEAR/logs/`. Network downloads (OSM, GADM, cost tables) are the
  usual cause; rerun.
* **"Demand gap is not a short end-of-year tail"**: the demand source misses more hours than
  `demand.max_tail_gap_hours`; look at the source before raising the limit (D-DM-03).
* **"cannot scale hydro"**: the hydro energy before scaling is zero in some month (C-HY-01);
  usually the IRENA normalization year has no generation (D-HY-02).
* **"The network is unusable"**: a structural fault (missing hours, buses outside the country,
  non-positive demand). Read the message; it is not something a decision fixes: report it.
* **"Weather file changed since download"**: the cutout was modified; delete it and its
  `status_YEAR.json` and rerun the weather stage.

## Dispatch

* **Out of memory or time (C-DS-04)**: raise `resources.dispatch` in the profile (`mem`,
  `time`; not a decision) if the machine has more, or reduce `grid.nodes` (a decision). Full
  resolution needs far more of both than 50–200 nodes.
* **"no free Gurobi licence; retrying"**: all licence sessions are in use; the stage waits up to
  six hours. Run fewer dispatches at the same time.
* **No Gurobi at all**: choose HiGHS with a decision record for D-DS-04 (`dispatch.solver: highs`).
* **Shedding left with `shedding_not_caused_by_lines`**: the country lacks generation in those
  hours; the grid is not the cause. See C-DS-02 in the skill's checks-and-remedies reference.
* **An interrupted dispatch** resumes after the last completed line-raising round
  (`dispatch/checkpoint.json`) when you run it again.

## The local agent

* **"A saved session exists"**: pass `--resume` to continue it, or move `<out>/ISO3/agent/`
  away to start over.
* **The API rejects the request**: if you use a gateway, set `[llm] fallbacks = false`; check
  `base_url` and the key. The session is saved; rerun with `--resume`.
* **Nothing gets approved**: with `--unattended` nobody is at the console, so approvals are
  refused by design. Approve records yourself (`cgd approve`), then `--resume --note "approved …"`.
