"""Decision records: why each non-default profile value was chosen, and answers to checks.

Three kinds of record live in countries/<ISO3>/decisions/<id>.json:

  decision    changes profile values (`choice`: {"plants.duplicate_km": 5.0}); id names the
              catalogue decisions it concerns, e.g. "D-PL-03+D-PL-04".
  acceptance  answers warnings (`answers`: check ids) without changing anything.
  waiver      answers failures; only counts once a human has approved it.

Running a stage needs every non-default value covered by a recorded decision; replay and
release need those decisions approved. The catalogue of decision ids is read from
docs/decisions.md, so the documentation and the code cannot disagree.
"""

import copy
import re
import shutil

from .profile import FIELDS, ProfileError, set_path, validate
from .settings import TOOLKIT
from .util import load_json, save_json, stamp

KINDS = ("decision", "acceptance", "waiver")
REQUIRED = [
    "id",
    "country",
    "years",
    "question",
    "evidence",
    "options_considered",
    "rationale",
    "sources",
    "made_by",
    "recorded_utc",
]
CHECK_ID = re.compile(r"^C-[A-Z]{2}-\d{2}$")


def catalogue(path=None):
    """{decision id: {title, default, options, when, seen_in}} parsed from docs/decisions.md."""
    rows = {}
    for line in (path or TOOLKIT / "docs" / "decisions.md").read_text().splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 6 and re.match(r"^D-[A-Z]{2}-\d{2}$", cells[0]):
            rows[cells[0]] = {
                "title": cells[1],
                "default": cells[2],
                "options": cells[3],
                "when": cells[4],
                "seen_in": cells[5] if len(cells) > 5 else "",
            }
    return rows


def decision_ids(record):
    """The catalogue ids a decision record concerns ("D-PL-03+D-PL-04" -> two)."""
    return [part for part in record["id"].split("+") if part.startswith("D-")]


def validate_record(record, iso3, known=None):
    """Problems with one record, as sentences (empty list: valid)."""
    known = known if known is not None else catalogue()
    kind = record.get("kind", "decision")
    problems = [f"missing {k}" for k in REQUIRED if k not in record]
    if kind not in KINDS:
        problems.append(f"kind {kind!r} not one of {KINDS}")
    if record.get("country") != iso3:
        problems.append(f"country {record.get('country')!r} is not {iso3}")
    if not re.match(r"^[A-Za-z0-9+._-]+$", str(record.get("id", ""))):
        problems.append("id may use letters, digits and + . _ - only")
    if kind == "decision":
        ids = decision_ids(record)
        problems += [f"unknown decision {d}" for d in ids if d not in known]
        if not ids:
            problems.append("a decision record's id must name catalogue decisions (D-XX-NN)")
        for path in record.get("choice", {}):
            field = FIELDS.get(path)
            if path.startswith("thresholds."):
                continue
            if field is None:
                problems.append(f"choice {path}: not a profile field")
            elif field.decision not in ids:
                problems.append(f"choice {path} belongs to {field.decision}, not to {'+'.join(ids)}")
    else:
        if not record.get("answers"):
            problems.append(f"an {kind} record must list the check ids it answers")
        if record.get("choice"):
            problems.append(f"an {kind} record changes nothing; use a decision record")
    problems += [f"answers: {c} is not a check id" for c in record.get("answers", []) if not CHECK_ID.match(c)]
    if not isinstance(record.get("years", []), list):
        problems.append("years must be a list")
    if not record.get("options_considered") and kind == "decision":
        problems.append("a decision must list the options considered")
    return problems


def load_records(paths):
    """Every record of a country, sorted by id (superseded ones excluded)."""
    folder = paths.decisions
    return sorted((load_json(f) for f in folder.glob("*.json")), key=lambda r: r["id"]) if folder.exists() else []


def approved(record):
    """Has a human approved this record?"""
    return bool(record.get("approved_by"))


def coverage(profile, records, require_approval=False):
    """Non-default profile values without a (approved) decision record, as sentences."""
    problems = []
    chosen = {}
    for r in records:
        if r.get("kind", "decision") == "decision" and (approved(r) or not require_approval):
            for path, value in r.get("choice", {}).items():
                chosen[path] = value
    for path, value in profile.non_default().items():
        if path == "thresholds":
            for check, override in value.items():
                if chosen.get(f"thresholds.{check}") != override:
                    problems.append(f"thresholds.{check}={override} has no decision record")
            continue
        if path not in chosen:
            why = "approved " if require_approval else ""
            problems.append(
                f"{path}={value!r} differs from the default but has no {why}decision record ({FIELDS[path].decision})"
            )
        elif chosen[path] != value:
            problems.append(f"{path}={value!r} but its decision record chose {chosen[path]!r}")
    ids = {r["id"] for r in records}
    problems += [
        f"profile lists decision {d} but decisions/{d}.json is missing"
        for d in profile.data.get("decisions", [])
        if d not in ids
    ]
    return problems


def apply(profile, record):
    """A new profile with the record's choices applied and its id listed."""
    data = copy.deepcopy(profile.data)
    for path, value in record.get("choice", {}).items():
        if path.startswith("thresholds."):
            data.setdefault("thresholds", {})[path.split(".", 1)[1]] = value
        else:
            set_path(data, path, value)
    if record["id"] not in data["decisions"]:
        data["decisions"] = sorted(data["decisions"] + [record["id"]])
    problems = validate(data)
    if problems:
        raise ProfileError(f"decision {record['id']} makes the profile invalid: " + "; ".join(problems))
    return type(profile)(data, profile.path)


def store(paths, record):
    """Save a record as decisions/<id>.json; a previous version moves to decisions/superseded/."""
    target = paths.decisions / f"{record['id']}.json"
    if target.exists():
        old = paths.decisions / "superseded" / f"{record['id']}-{stamp().replace(':', '')}.json"
        old.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(target, old)
    record.setdefault("recorded_utc", stamp())
    record.setdefault("approved_by", None)
    save_json(target, record)
    return target


def approve(paths, record_id, by):
    """Mark a record as approved by a named human."""
    target = paths.decisions / f"{record_id}.json"
    record = load_json(target)
    if record is None:
        raise FileNotFoundError(f"No decision record {target}")
    record.update(approved_by=by, approved_utc=stamp())
    save_json(target, record)
    return record


def answer_for(check, year, records):
    """The record that answers a warn/fail check for a year, or None.

    A warning is answered by any record listing the check; a failure only by an approved
    waiver. Records without years apply to every year.
    """
    for r in records:
        if check["id"] not in r.get("answers", []) or (r.get("years") and year not in r["years"]):
            continue
        if check["status"] == "warn":
            return r
        if r.get("kind") == "waiver" and approved(r):
            return r
    return None


def open_items(checks, year, records):
    """Checks of one year that are neither passing nor answered: (blocking fails, open warns)."""
    fails, warns = [], []
    for c in checks:
        if c["status"] == "pass" or answer_for(c, year, records):
            continue
        (fails if c["status"] == "fail" else warns).append(c)
    return fails, warns
