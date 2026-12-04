# Decision records

A record is a JSON file in `countries/ISO3/decisions/<id>.json`. It is the only way a
profile value changes, and the only way a warning or failure is answered. Records generate
the methods section of the report, so write them for a reader of the paper.

## Three kinds

| Kind | Does | `id` | Needs | Counts when |
| --- | --- | --- | --- | --- |
| `decision` | changes profile values (`choice`) | the catalogue ids it concerns, e.g. `D-RE-02` or `D-PL-03+D-PL-04` | `choice`, `options_considered` | stored (a build may run); replay and release need it approved |
| `acceptance` | answers warnings, changes nothing | any, e.g. `A-C-DM-02-2020-2025` | `answers`: check ids | stored |
| `waiver` | answers failures, changes nothing | any | `answers`: check ids | **a human has approved it** |

Store a decision with `cgd decide ISO3 record.json`: it validates the record, saves it
(an earlier record with the same id moves to `decisions/superseded/`), applies `choice` to
`profile.yaml` and lists the id there. For acceptances and waivers, `cgd accept` writes the
record for you. Approval is always a human's: `cgd approve ISO3 ID --by NAME`.

## Fields

| Field | Content |
| --- | --- |
| `id` | see above |
| `kind` | `decision` (default), `acceptance` or `waiver` |
| `country` | ISO3 |
| `years` | the years it applies to; empty means every year |
| `question` | one sentence: what had to be decided |
| `evidence` | list of `{check, value, reference, status}` and/or `{note}`: the numbers that motivated it |
| `options_considered` | list of `{option, rejected_because}` and one `{option, chosen: true}` |
| `choice` | profile path → value, e.g. `{"renewables.capacity_factors": "scale_to_ember"}`; every path must belong to a decision named in `id` |
| `answers` | check ids this record answers (acceptances and waivers; optional on decisions) |
| `result` | what happened after the change, with numbers (fill in after the rerun) |
| `rationale` | why this option, in a sentence or two |
| `sources` | citations for every reference number used |
| `made_by` | who wrote it (an agent says so) |
| `approved_by` | left empty: only `cgd approve` sets it |
| `recorded_utc` | ISO time; `cgd decide` fills it if missing |

## Example

```json
{
  "id": "D-PL-03+D-PL-04",
  "kind": "decision",
  "country": "IND",
  "years": [2020, 2021, 2022, 2023, 2024, 2025],
  "question": "GEO lists large coal stations as oil, next to the same plants from GEM. What should be done with them?",
  "evidence": [
    {"check": "C-PL-01", "value": "oil 61.0 GW", "reference": "Ember other fossil 17.1 GW (2020)", "status": "fail"},
    {"check": "C-PL-02", "value": "most oil capacity, including every large record, is only in GEO", "status": "fail"},
    {"note": "The largest 'oil' records are named '... Coal India' and sit at the coordinates of GEM coal plants (0.1 km)"}
  ],
  "options_considered": [
    {"option": "keep GEO records", "rejected_because": "counts about 60 GW twice; no shedding is possible"},
    {"option": "drop all GEO records", "rejected_because": "GEO also holds plants GEM lacks"},
    {"option": "relabel by name, then drop GEO-only plants within 5 km of a GEM plant of the same fuel", "chosen": true}
  ],
  "choice": {"plants.fuel_from_name": true, "plants.duplicate_km": 5.0},
  "result": "189 plants relabelled, 271 duplicates (82 GW) dropped; coal 226 GW = Ember (C-PL-01 pass)",
  "rationale": "GEM trackers are maintained and plant-level; GEO is a superseded database with known fuel errors.",
  "sources": ["GEM Global Coal Plant Tracker, July 2025", "Ember yearly electricity data, 2025 release"],
  "made_by": "agent"
}
```

An acceptance, written by `cgd accept`:

```bash
cgd accept BRA --checks C-DM-02 --years 2020-2025 \
  --reason "No national peak is published for these years; annual demand passes C-DM-01" \
  --evidence "peak 96.1 GW (2020) with no reference registered"
```

## Writing them well

* **Short and specific.** Numbers, check ids, sources; no general discussion.
* **Evidence before the choice.** Quote the model value and the reference next to each other.
* **Say what you rejected and why.** A reviewer should see that the default was considered.
* **One question per record.** Two decisions that only make sense together share one record
  (`D-PL-03+D-PL-04`); unrelated ones do not.
* **Fill in `result` after the rerun**, by storing the record again with the same id.
