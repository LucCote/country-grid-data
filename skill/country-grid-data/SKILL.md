---
name: country-grid-data
description: Build, check and document a country's hourly, dispatchable PyPSA-Earth power-system dataset with the cgd toolkit - run its stages, compare every result with Ember, IRENA, WorldPop and national statistics, answer each warning or failure with a decision record, and write the methods report. Use when asked to build or extend a country grid model or network, check or debug a cgd build, answer a cgd check (C-XX-NN) or decision (D-XX-NN), or report on one.
---

# Building a country with cgd

`cgd` turns PyPSA-Earth into a citable dataset: every stage ends with checks against an
independent reference, and every choice that departs from a default is a written decision
record. Your job is to run the tools, read their numbers, and make each judgement visible
and reviewable. You never edit the toolkit's code or PyPSA-Earth during a build.

## Before anything: find the toolkit and check the machine

```bash
cgd doctor        # alias for: <PyPSA-Earth env python> -m cgd doctor, run from the toolkit folder
```

It prints `ready`, a list of checks with fixes, and the `paths` of the toolkit, its docs and
this skill. If `ready` is false, report the failing checks and their fixes to the human and
stop. If `cgd` is not found at all, the toolkit is not installed (installing this skill does
not install it): ask the human where their clone is, or point them to the repository's
`docs/getting-started.md` (https://github.mit.edu/luccote/country-grid-data), and stop. Every `cgd` command prints compact JSON; exit code 0 = done, 2 = done with open
failures, 1 = error or blocked (the JSON says why).

## Rules

1. **Tools only.** Use `cgd` commands. If no catalogued option fits, write a proposal
   (`cgd propose ISO3 --title ... --problem ... --evidence ... --suggestion ...`) and stop.
2. **Every profile change goes through a decision record** (`cgd decide ISO3 record.json`),
   never an edit of `profile.yaml`. See [references/decision-records.md](references/decision-records.md).
3. **Answer every warning and failure**: fix it with a decision and rerun, or record it as
   accepted (`cgd accept`). A failure can only be waived with a human's approval.
   Never rerun hoping a check passes.
4. **Narrate.** After each step, `cgd log ISO3 "..."` and tell the human what ran, the key
   numbers against their references, the checks, any decision, any assumption.
5. **Read summaries, not networks.** Decide from `cgd checks` and stage JSON. Network files
   are gigabytes; never load them to answer a question.
6. **Pin data only with `cgd sources fetch`.** Never `--update` a pinned source without the human.
7. **Stop for a human before:** adding a data source or a national statistic, changing code
   or a default, waiving a failure, accepting shedding above 1% of demand, and `cgd release`.

## The procedure

| Step | Commands | Read |
| --- | --- | --- |
| 0. Set up | `cgd new ISO3 --years 2020-2025`, `cgd sources status ISO3`, `cgd sources fetch ...` | coverage gaps and the decisions they trigger |
| 1. Survey | `cgd survey ISO3` | `attention`, `suggested_nodes`; decide the node count (D-GR-01) |
| 2. Weather | `cgd weather ISO3 YEAR` for every year | C-WX-01 |
| 3. Anchor year | `cgd build ISO3 YEAR --until grid`, then `demand`, `plants`, ... | every check after each stage |
| 4. Other years | `cgd build ISO3 YEAR` for each | every year's checks again |
| 5. Dispatch | `cgd dispatch ISO3 YEAR` for each year | C-DS-01..06 |
| 6. Report | `cgd report ISO3` | hand the human the open items and decisions to approve |

A stage can take hours; completed stages are kept, and an interrupted stage resumes when
run again. The full procedure,
with what to look for at each stage, is in [references/workflow.md](references/workflow.md).

## Answering a check

`cgd checks ISO3 YEAR` lists every check with its status, numbers, and the decisions that
address it. For each warn or fail, look it up in
[references/checks-and-remedies.md](references/checks-and-remedies.md): it says what the
check compares and which profile options fix it. Then either

* **change an option**: write a `decision` record with the evidence (check ids, model and
  reference numbers), the options considered and why each was rejected, and rerun the
  affected stages (`cgd status` marks them stale); or
* **accept it**: `cgd accept ISO3 --checks C-XX-NN --years ... --reason "..." --evidence "..."`
  (add `--waive` for a failure, then ask the human to approve it).

## What to tell the human, every time

* the step and the command;
* the numbers that matter next to their references (one table for the anchor year: demand,
  peak, capacity by fuel, energy by source);
* checks that warned or failed, and what was done about each;
* decisions made, with one-line reasons, and what awaits their approval;
* what is running or waiting, and roughly how long.

## More

* [references/commands.md](references/commands.md): every command, its output, where files go.
* `cgd doctor` → `paths.docs`: the full catalogues (`decisions.md`, `checks.md`), the
  configuration guide and troubleshooting.
