# Running with an agent

There are two ways to have an LLM agent build a country. Both follow the same
[skill](../skill/country-grid-data/SKILL.md), and [agent-playbook.md](agent-playbook.md)
explains the rules both work under.

| | Claude Code with the skill | `run_agent.py` |
| --- | --- | --- |
| Where | your Claude Code session | one Python script, on the machine that builds |
| Runs stages | through Claude Code's shell | through its `cgd` tool |
| Tools | Claude Code's own (shell, files), guided by the skill | five fixed tools; nothing else |
| Approvals | you run `cgd approve` yourself | you answer at the console |
| Best for | working alongside the agent, mixed with your own analysis | an unattended or semi-attended build of one country |

## Using the skill in Claude Code

The repository is a Claude Code plugin and its own marketplace, so the simplest way is:

```bash
claude plugin marketplace add LucCote/country-grid-data
claude plugin install country-grid-data@country-grid-data
```

(in a session: `/plugin marketplace add LucCote/country-grid-data`, then `/plugin install
country-grid-data@country-grid-data`). The same repository is mirrored on MIT's GitHub; from
there, add the marketplace with `claude plugin marketplace add https://github.mit.edu/luccote/country-grid-data.git`. Installing needs read
access to whichever copy you use. The plugin installs the skill only;
install the toolkit as in [getting-started.md](getting-started.md) so `cgd` runs.

To use a local clone instead (for example while changing the skill), link the skill folder into
a skills directory:

```bash
# for one project (the folder you start Claude Code in)
mkdir -p .claude/skills && ln -s /path/to/country_grid_data/skill/country-grid-data .claude/skills/
# or for every project
mkdir -p ~/.claude/skills && ln -s /path/to/country_grid_data/skill/country-grid-data ~/.claude/skills/
```

Link the folder, not `SKILL.md` alone: the references are read on demand. Claude Code then
uses the skill whenever you ask it to build, check or report on a country grid dataset, or
to answer a check or decision. It starts with `cgd doctor` and stops if the machine is not
ready.

## `run_agent.py`

```bash
pip install anthropic                                  # any Python >= 3.11; not PyPSA-Earth's environment
cp agent_config.example.toml agent_config.toml && chmod 600 agent_config.toml
python run_agent.py India                              # full resolution
python run_agent.py "South Africa" --buses 50 --years 2020-2022
python run_agent.py IND --resume --note "I approved D-PL-05"
```

| Option | Meaning |
| --- | --- |
| `country` | a name or ISO code (`India`, `South Africa`, `ZAF`) |
| `--buses N\|all` | nodes after clustering; `all` (default) keeps every simplified bus. Recorded as decision D-GR-01, approved by you, since you chose it |
| `--years 2020-2025` | years of a new profile (an existing profile keeps its own) |
| `--config FILE` | default `agent_config.toml` next to the script ([configuration.md](configuration.md#the-local-agent)) |
| `--resume [--note TEXT]` | continue the saved session; the note is passed to the agent |
| `--unattended` | nobody at the console: approvals are refused, questions are logged for later |
| `--max-turns N` | stop after N model turns (default 400) |

### What the agent can do

| Tool | Does | Limits |
| --- | --- | --- |
| `cgd` | runs a `cgd` command here and returns its JSON | allowlist: `doctor validate sources survey status checks build <stage> accept propose log report`; `sources --update` asks you first |
| `decide` | stores a decision record through `cgd decide` | the record's `approved_by` is always cleared |
| `read_file` | reads part of a text file | only inside the toolkit, the countries folder and the country's outputs; no network or raster files |
| `ask_human` | asks you a question at the console | with `--unattended`, answers that nobody is available |
| `request_approval` | asks you to approve a stored record | you answer yes/no; yes runs `cgd approve` with your name |

It cannot edit code, approve records itself or release.

### Sessions, cost and safety

* The session is saved after every step in `<out>/ISO3/agent/`: `session.json` (the
  conversation and token use), `calls/` (one log per tool call), `records/` (drafted records).
  An interrupted run resumes with `--resume`.
* The conversation uses prompt caching, so long builds re-send mostly cached context; token
  use is printed after every turn.
* The agent's reasoning summaries are printed (dimmed) as it works.
* Stages run for hours; the agent waits for each. A full country can take days of wall-clock
  time and many model turns: watch the first stages before leaving it alone.
* Full resolution (the default) means thousands of buses for a large country; the build and
  the dispatch then need far more memory and time. `--buses 50` to `200` is usual.
