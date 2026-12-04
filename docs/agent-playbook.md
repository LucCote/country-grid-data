# The agent's role, and why its rules exist

An agent (Claude Code with the skill, or `run_agent.py`) can run the whole pipeline. This
page explains what it is allowed to do and why. The procedure itself, with exact commands,
lives in one place only: the [country-grid-data skill](../skill/country-grid-data/SKILL.md)
and its [workflow reference](../skill/country-grid-data/references/workflow.md).

The agent's job is not only to run tools but to make every judgement visible: what it ran,
what the numbers showed, what it decided, and why. A human can then review a build the way a
co-author reviews a methods section.

## The rules, with their reasons

| Rule | Why |
| --- | --- |
| **1. Tools only; no code edits during a build.** A missing option becomes a proposal (`cgd propose`) and the agent stops. | Every transformation must be reviewed and tested once, then reused. Code written mid-run is neither, and it cannot be replayed. |
| **2. Every choice goes through a decision record.** | The record is the evidence a reviewer reads, and the methods text is generated from records. A profile edit without one would be an undocumented choice. The runner refuses to run without one. |
| **3. Answer every warning and failure; never rerun hoping a check passes.** | Each problem found in India, China and Brazil (phantom oil plants, converter buses taking clusters, hydro removed by a data gap) was visible only as a check deviation. Ignored warnings are how those problems would have shipped. |
| **4. Narrate each step** (`cgd log`, and to the human). | A build takes days; the log is how a human follows it, and how the next session picks it up. |
| **5. Read summaries, not networks.** | Networks are gigabytes; loading them to answer a question wastes memory and time, and the summaries hold what a decision needs. |
| **6. Pin data with `cgd sources fetch`; never update a pinned source silently.** | A dataset that changes upstream must not change a build. Updating a source is a decision with consequences for every year. |
| **7. Stop for a human** before adding a data source or national statistic, changing code or a default, waiving a failure, accepting shedding above 1% of demand, and releasing. | These change what the results rest on or what is published. They are the human's calls; the agent prepares them with the evidence. |

## What the code enforces

The rules are not only instructions. The toolkit refuses:

* a stage whose profile has a non-default value without a record (`cgd validate`);
* a stage after a failed check that no record answers, unless a human approved a waiver;
* replay and release while any record is unapproved;
* release while a check is unanswered, a result is stale, the report is out of date or the
  citation is unfilled;
* a PyPSA-Earth checkout that is not the pinned, unmodified commit.

`run_agent.py` adds hard limits on the agent itself. Its `cgd` tool runs only an allowlist
(never `approve`, `release`, `replay` or `new`; records go through its own `decide` tool), it
reads files only inside the toolkit and the country's outputs, and approvals happen only at
the console. See [agent.md](agent.md).

## What to tell the human, every time

* the step and the command;
* the numbers that matter, next to their references;
* the checks that warned or failed, and what was done about each;
* the decisions made, with one-line reasons, and what awaits approval;
* what is running or waiting, and roughly how long.
