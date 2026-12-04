# Contributing

Thank you for improving `cgd`. The toolkit's value is that every transformation is small,
reviewed and tested, and every choice is a documented option. Contributions keep it that way.

## Set up

```bash
./get_pypsa_earth.sh                                    # once; or point CGD_PYPSA_EARTH at an existing clean clone
PY=$CGD_PYPSA_EARTH/.pixi/envs/default/bin/python
$PY -m pip install -e ".[dev]"
$PY -m pytest
```

The tests need no network and run no PyPSA-Earth workflow: they use small synthetic networks
and a sample of Ember's data (`tests/fixtures/`), and solve dispatches with HiGHS. Tests that
need the original builds' outputs (`tests/test_original_build_regression.py`) run only when
`CGD_REGRESSION_OUT` points at them.

## Standards

* **Style:** `ruff check .` and `ruff format .` (configuration in `pyproject.toml`; line length 120).
* **Functions** are short (under ~40 lines), do one thing, and have a docstring that says what
  and why. Stage modules start with a docstring explaining the stage and its decisions.
* **No hidden choices.** A number or rule that changes results is a profile field with a
  default, bounds and a decision id, not a constant in a stage.
* **Checks are pure** functions of plain numbers, so they test without a network.
* **Generated docs:** run `python -m cgd.docgen` after changing the profile schema, the check
  thresholds or the source registry; the tests fail otherwise.
* **PyPSA-Earth is never patched.** If it needs a change, contribute it upstream, then move the
  pin in `pypsa_earth.pin`.
* **`cgd/ncar_era5.py`** is a verbatim copy of the original weather downloader, kept identical
  for the equivalence tests; it is excluded from linting.

## Adding a decision option

1. Add the option to the decision's row in `docs/decisions.md` (or a new row with a new id).
2. Add or extend the profile field in `cgd/profile.py` (`SCHEMA`): default, kind, bounds or
   choices, decision id, a one-line description the report reuses.
3. Implement it in the stage that owns it, as a small function the stage calls when the
   option is set.
4. If it answers a check, add the decision to `ADDRESSED_BY` in `cgd/checks/__init__.py`, and
   to the skill's `references/checks-and-remedies.md`.
5. Test both the default and the option; run `python -m cgd.docgen`.

## Adding a check

1. Add its row to `docs/checks.md`.
2. Write `check_<name>(..., th)` in `cgd/checks/<family>.py`, returning `make(...)`, and its
   thresholds and decisions in `THRESHOLDS` and `ADDRESSED_BY`.
3. Call it from its stage with numbers computed from the network and `cgd/references.py`, never
   from the network being checked.
4. Test a passing and a failing case in `tests/test_checks.py`; if it would have caught a real
   problem, add that as a fixture.
5. Add it to the skill's `references/checks-and-remedies.md`; run `python -m cgd.docgen`.

## Adding a data source

A new source changes what results rest on; a maintainer reviews it.

1. Add an entry to `cgd/sources/registry.yaml`: title, publisher, URL or path, fetch method,
   scope, licence, citation, what it is used for.
2. Read it in `cgd/references.py` (or the stage that uses it), from the pinned snapshot only.
3. Add a small fixture and a test; run `python -m cgd.docgen`.

## The skill

`skill/country-grid-data/` is the procedure an agent follows. Keep `SKILL.md` short and move
detail into `references/`. When a command, check or option changes, update the reference that
mentions it; `tests/test_docs.py` checks that every check id, profile field, source id and
command the skill names exists.

## Changes

Record user-visible changes under "Unreleased" in `CHANGELOG.md`. A change to a default,
a check threshold or the PyPSA-Earth pin changes results: say so explicitly.
