"""Generated parts of the documentation, kept in step with the code.

Blocks between ``<!-- generated:NAME -->`` and ``<!-- /generated:NAME -->`` markers in the
docs are produced here. ``python -m cgd.docgen`` rewrites them; the test suite fails when
a block is out of date, so the docs cannot drift from the schema, checks and registry.
"""

from __future__ import annotations

import re
from pathlib import Path

from .settings import TOOLKIT


def _cell(text: object) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def profile_fields() -> str:
    """Every profile field: default, allowed values, governing decision, meaning."""
    from .profile import DERIVED, REQUIRED, SCHEMA

    def allowed(field):
        if field.choices:
            return " \\| ".join(f"`{c}`" for c in field.choices)
        if field.kind in ("int", "float", "nodes"):
            span = f"{field.lo:g}–{field.hi:g}"
            return span + (" or `all`" if field.kind == "nodes" else "")
        return field.kind

    def default(field):
        if field.default == REQUIRED:
            return "required"
        if field.default == DERIVED:
            return "computed by `cgd survey`"
        return f"`{field.default!r}`".replace("'", "")

    rows = ["| Field | Default | Allowed | Decision | Meaning |", "| --- | --- | --- | --- | --- |"]
    rows += [f"| `{f.path}` | {default(f)} | {allowed(f)} | {f.decision or '—'} | {_cell(f.doc)} |" for f in SCHEMA]
    return "\n".join(rows)


def check_thresholds() -> str:
    """Every check's default thresholds and the decisions that address it, as the code has them."""
    from .checks import ADDRESSED_BY, THRESHOLDS

    rows = ["| Check | Warn | Fail | Addressed by |", "| --- | --- | --- | --- |"]
    for check, limits in THRESHOLDS.items():
        rows.append(
            f"| {check} | {_cell(limits.get('warn', '—'))} | {_cell(limits.get('fail', '—'))} "
            f"| {', '.join(ADDRESSED_BY[check]) or '—'} |"
        )
    return "\n".join(rows)


def data_sources() -> str:
    """Every registered source: how it is fetched, its licence and what it is used for."""
    from . import sources

    rows = ["| Source id | Dataset | Fetched | Licence | Used for |", "| --- | --- | --- | --- | --- |"]
    for sid, spec in sources.registry().items():
        used = "; ".join(spec.get("used_for", []))
        rows.append(
            f"| `{sid}` | {_cell(spec['title'])} | {spec['fetch']} | {_cell(spec['licence'])} | {_cell(used)} |"
        )
    return "\n".join(rows)


BLOCKS = {
    "profile-fields": ("docs/configuration.md", profile_fields),
    "check-thresholds": ("docs/checks.md", check_thresholds),
    "data-sources": ("docs/data-sources.md", data_sources),
}


def _pattern(name: str) -> re.Pattern:
    return re.compile(rf"(<!-- generated:{name} -->\n)(.*?)(\n<!-- /generated:{name} -->)", re.S)


def stale(toolkit: Path = TOOLKIT) -> list[str]:
    """Names of generated blocks that are missing or out of date."""
    found = []
    for name, (file, make) in BLOCKS.items():
        match = _pattern(name).search((toolkit / file).read_text())
        if not match or match.group(2) != make():
            found.append(f"{file}: {name}")
    return found


def update(toolkit: Path = TOOLKIT) -> list[str]:
    """Rewrite every generated block; returns the files changed."""
    changed = []
    for name, (file, make) in BLOCKS.items():
        path = toolkit / file
        text = path.read_text()
        body = make()
        new, count = _pattern(name).subn(lambda m, body=body: m.group(1) + body + m.group(3), text)
        if count != 1:
            raise ValueError(f"{file}: expected one <!-- generated:{name} --> block, found {count}")
        if new != text:
            path.write_text(new)
            changed.append(file)
    return changed


if __name__ == "__main__":
    print("\n".join(update()) or "documentation is up to date")
