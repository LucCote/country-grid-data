"""`cgd report`: a paper's methods section and validation tables, generated from the records.

Writes <out>/<ISO3>/report/:
  methods.md           data sources and versions, a paragraph per stage, every decision (default
                       or not) with the evidence of the non-default ones, validation, limitations
  validation_*.csv     model vs reference by year: demand, capacity, generation, capacity factors
  checks.csv           every check of every year with its answer
  references.bib       BibTeX for every source used
  licences.md          the licence table, with what each licence means for redistribution
  CITATION.cff         from countries/<ISO3>/citation.yaml (a template is written if missing)
Every number comes from a stage result whose manifest records its inputs.
"""

from . import decisions, runner, sources
from .profile import FIELDS
from .settings import TOOLKIT
from .types import STAGES
from .util import load_json, stamp

STAGE_TEXT = {
    "weather": "Hourly weather is ERA5 ({weather.source}) for the box {weather.box}, on a 0.3-degree grid, "
    "converted to atlite cutout features.",
    "grid": "The transmission grid is today's OpenStreetMap grid, built by PyPSA-Earth, for every year "
    "(no historical topology). The grid and its clustering are built once, for {anchor_year}, and shared "
    "by all years.",
    "network": "The grid is simplified and {nodes_text}. HVDC converter buses are "
    "{merge_text}. Isolated grids below {grid.merge_isolated_below_load_share:.0%} of national load "
    "are handled by '{grid.isolated_grids}'. Lines may load to {grid.line_s_max_pu:.0%} of their rating.",
    "demand": "Hourly national demand ({demand.source}) is split over nodes by the population (40%) and GDP "
    "(60%) of GADM level-{demand.gadm_level} units. Gaps of up to {demand.max_tail_gap_hours} h at the "
    "end of the source are filled from the same hours of the three previous years; years after the "
    "source use '{demand.beyond_source}'; the annual level is '{demand.annual_level}'.",
    "plants": "Power plants come from powerplantmatching (GEM trackers and older databases), filtered to those "
    "in service in each year. {bio_text} {name_text} Plants listed only in GEO, GPD or CARMA within "
    "{plants.duplicate_km:g} km of a GEM plant of the same fuel are dropped as duplicates. Each fuel's "
    "total is scaled to {plants.totals_reference} capacity, upward by at most "
    "{plants.max_scale_up:g}x. Plant outages: {plants.outages}.",
    "renewables": "Solar and wind capacity is PyPSA-Earth's IRENA-based estimate scaled to "
    "{renewables.capacity_reference} national totals; capacity factors are "
    "'{renewables.capacity_factors}'. Carriers: {carriers_text}.",
    "hydro": "Hydro energy (reservoir inflow and run-of-river availability; pumped storage excluded) follows the "
    "weather year's runoff, scaled each month to '{hydro.energy_reference}'.",
    "dispatch": "Each year is solved as a full-year hourly least-cost dispatch ({dispatch.solver}, interior "
    "point) with load shedding at {dispatch.voll:,.0f} per MWh. Lines whose capacity price reaches "
    "{dispatch.line_raising.price_share:.0%} of that value in hours with shedding are raised (first by "
    "{dispatch.line_raising.first_step:.0%}, doubling, at most {dispatch.line_raising.max_rounds} "
    "rounds) until no shedding is caused by the grid. Costs: technology-data {dispatch.cost_year} "
    "(VOM, efficiencies); fuel prices: {dispatch.fuel_prices}; carbon price: {dispatch.carbon_price}.",
}


def stage_paragraphs(profile):
    """One paragraph per stage, with the profile's values filled in."""
    values = {k.replace(".", "__"): profile.get(k) for k in FIELDS}
    nodes = profile.get("grid.nodes")
    values.update(
        anchor_year=profile.anchor,
        nodes_text="kept at full resolution (every simplified bus is a node)"
        if nodes == "all"
        else f"clustered to {nodes} nodes",
        merge_text="merged into the AC buses they connect to"
        if profile.get("grid.merge_converter_buses")
        else "kept as separate buses",
        bio_text="Bio fuel types are relabelled as bioenergy so PyPSA-Earth keeps them."
        if profile.get("plants.relabel_bio")
        else "",
        name_text="A thermal plant whose name states its fuel gets that fuel."
        if profile.get("plants.fuel_from_name")
        else "",
        carriers_text=", ".join(profile.get("renewables.carriers") or []),
    )
    out = []
    for stage, text in STAGE_TEXT.items():
        for path in sorted(FIELDS, key=len, reverse=True):  # dotted paths -> format keys
            text = text.replace("{" + path, "{" + path.replace(".", "__"))
        out.append(f"**{stage.capitalize()}.** " + text.format(**values))
    return out


def md_table(frame):
    """A DataFrame as a Markdown table (no extra dependency)."""

    def cell(value):
        """A table cell: floats to three significant digits."""
        return f"{value:,.3g}" if isinstance(value, float) else str(value)

    rows = ["| " + " | ".join(map(str, frame.columns)) + " |", "|" + " --- |" * len(frame.columns)]
    rows += ["| " + " | ".join(cell(v) for v in row) + " |" for row in frame.itertuples(index=False)]
    return "\n".join(rows)


def in_force(profile, path):
    """A profile value as it applies (the anchor year resolved)."""
    return profile.anchor if path == "anchor_year" else profile.get(path)


def decision_table(profile, records):
    """Every catalogue decision: what is in force and why."""
    by_id = {}
    for r in records:
        for d in decisions.decision_ids(r) if r.get("kind", "decision") == "decision" else []:
            by_id.setdefault(d, []).append(r)
    rows = ["| Decision | In force | Record |", "| --- | --- | --- |"]
    for did, entry in decisions.catalogue().items():
        fields = [f.path for f in FIELDS.values() if f.decision == did]
        values = ", ".join(f"`{p}={in_force(profile, p)!r}`" for p in fields) or entry["default"]
        recs = by_id.get(did, [])
        label = ", ".join(f"{r['id']}{'' if decisions.approved(r) else ' (awaiting approval)'}" for r in recs)
        rows.append(f"| {did} {entry['title']} | {values} | {label or 'default'} |")
    return rows


def record_text(r):
    """A non-default decision as a methods paragraph."""
    ev = "; ".join(
        e.get("note") or f"{e.get('check')}: {e.get('value')} vs {e.get('reference', '-')} ({e.get('status')})"
        for e in r.get("evidence", [])
    )
    rejected = "; ".join(
        f"{o['option']} (rejected: {o['rejected_because']})"
        for o in r.get("options_considered", [])
        if o.get("rejected_because")
    )
    approval = f"approved by {r['approved_by']}" if r.get("approved_by") else "awaiting approval"
    return (
        f"**{r['id']}** ({', '.join(map(str, r.get('years', []))) or 'all years'}; {approval}). {r['question']} "
        f"Evidence: {ev}. Choice: {r.get('choice') or r.get('answers')}. "
        + (f"Alternatives: {rejected}. " if rejected else "")
        + f"Reason: {r['rationale']} "
        + (f"Result: {r['result']} " if r.get("result") else "")
        + f"Sources: {'; '.join(r.get('sources', []))}."
    )


def validation_tables(paths, profile):
    """DataFrames of model vs reference by year, from the stage results."""
    import pandas as pd

    demand, capacity, cf, generation = [], [], [], []
    for y in profile.years:
        yp = paths.for_year(y)
        d = runner.stage_state(yp, "demand").get("summary", {})
        if d:
            demand.append(
                {
                    "year": y,
                    "model_twh": d.get("annual_twh"),
                    "ember_twh": d.get("ember_twh"),
                    "peak_gw": d.get("peak_gw"),
                }
            )
        p = runner.stage_state(yp, "plants")
        for c in p.get("checks", []):
            if c["id"] == "C-PL-01":
                for group, row in c.get("detail", {}).items():
                    capacity.append(
                        {
                            "year": y,
                            "category": group,
                            "model_gw_before_scaling": row["value"],
                            "ember_gw": row["reference"],
                            "status": row["status"],
                        }
                    )
        r = runner.stage_state(yp, "renewables").get("summary", {})
        for tech in r.get("capacity_factor") or {}:
            cf.append(
                {
                    "year": y,
                    "technology": tech,
                    "model": r["capacity_factor"][tech],
                    "as_weather": r.get("capacity_factor_as_weather", {}).get(tech),
                    "ember": (r.get("ember_capacity_factor") or {}).get(tech),
                }
            )
        for c in runner.stage_state(yp, "dispatch").get("checks", []):
            if c["id"] == "C-DS-01":
                for group, row in c.get("detail", {}).items():
                    generation.append(
                        {
                            "year": y,
                            "category": group,
                            "model_twh": row["value"],
                            "ember_twh": row["reference"],
                            "status": row["status"],
                        }
                    )
    return {
        name: pd.DataFrame(rows)
        for name, rows in [
            ("demand", demand),
            ("capacity", capacity),
            ("capacity_factors", cf),
            ("generation", generation),
        ]
    }


def checks_table(paths, profile, records):
    """Every check of every year with the record that answers it."""
    import pandas as pd

    rows = []
    for y in profile.years:
        for stage in STAGES:
            for c in runner.stage_state(paths.for_year(y), stage).get("checks", []):
                answer = decisions.answer_for(c, y, records) if c["status"] != "pass" else None
                rows.append(
                    {
                        "year": y,
                        "stage": stage,
                        "check": c["id"],
                        "status": c["status"],
                        "value": c["value"],
                        "reference": c["reference"],
                        "threshold": c["threshold"],
                        "message": c["message"],
                        "answered_by": answer and answer["id"],
                    }
                )
    return pd.DataFrame(rows)


def used_sources(paths, profile):
    """Registry ids of every source any stage's manifest recorded, plus the always-used ones."""
    used = {
        "ember_yearly",
        "ember_monthly",
        "ncar_era5",
        "osm",
        "gadm",
        "worldpop",
        "powerplantmatching_inputs",
        "irena_statistics",
        "demandcast",
        "technology_data",
    }
    for y in profile.years:
        for stage in STAGES:
            used |= set(load_json(paths.for_year(y).stage(stage) / "manifest.json", {}).get("sources", {}))
    return sorted(s for s in used if s in sources.registry())


def bibtex(source_ids):
    """BibTeX entries for the given sources, from the registry."""
    reg, out = sources.registry(), []
    for sid in source_ids:
        s = reg[sid]
        entry = sources.current(sid)
        note = s["citation"].replace("{retrieved}", entry["retrieved_utc"][:10] if entry else "n.d.")
        out.append(
            f"@misc{{{s.get('bibtex_key', sid)},\n  title = {{{s['title']}}},\n  author = {{{s['publisher']}}},\n"
            f"  howpublished = {{{s.get('url', '')}}},\n  note = {{{note}}}\n}}\n"
        )
    return "\n".join(out)


def licence_table(source_ids):
    """The licence table, with what each licence means for redistribution."""
    reg = sources.registry()
    rows = ["| Source | Licence | Consequence |", "| --- | --- | --- |"]
    for sid in source_ids:
        s = reg[sid]
        consequence = (
            "do not redistribute; publish derived values only"
            if s.get("redistribute") is False
            else "attribution; share-alike for the database"
            if "ODbL" in s["licence"]
            else "check before release"
            if "confirm" in s["licence"]
            else "attribution"
        )
        rows.append(f"| {s['title']} | {s['licence']} | {consequence} |")
    return rows


def limitations(profile, records, open_items):
    """The limitations section: fixed caveats, accepted and waived checks, open items."""
    notes = [
        "Every year uses today's OpenStreetMap grid; historical grids are not reconstructed (D-GR-05).",
        f"Demand is {profile.get('demand.source')} (modelled unless national hourly data were used)."
        + (
            " DemandCast has no public-holiday dip and repeats exact values, so peak hours can tie and fall on "
            "a holiday (Brazil's Jan-Mar 2020 maximum is 1 January, tied with 27 January); read peak timing "
            "from it with care."
            if "demandcast" in str(profile.get("demand.source")).lower()
            else ""
        ),
        "Plant capacities are scaled to reference totals by fuel, so individual unit sizes are approximate.",
    ]
    if profile.get("grid.cross_border") == "none":
        notes.append("No cross-border trade (D-GR-07).")
    else:
        notes.append("Net trade is Ember's annual figure as a flat, price-blind flow (D-GR-07).")
    if profile.get("dispatch.fuel_prices") == "technology_data":
        notes.append("Fuel costs are technology-data's single price in every year, with no carbon price (D-DS-05).")
    notes.append("Every plant of a fuel has the same efficiency and cost, so the merit order within a fuel is flat.")
    if profile.get("plants.outages") == "none":
        notes.append("No plant outages: shedding from generation failures is not represented (D-PL-07).")
    if profile.get("hydro.energy_reference") == "ember_monthly":
        notes.append(
            "Hydro energy follows Ember's monthly generation, a stand-in for inflow "
            "(generation = inflow - spill - storage change)."
        )
    notes += [
        f"Accepted: {r['id']} ({', '.join(r['answers'])}): {r['rationale']}"
        for r in records
        if r.get("kind") == "acceptance"
    ]
    notes += [
        f"Waived: {r['id']} ({', '.join(r['answers'])}): {r['rationale']}"
        for r in records
        if r.get("kind") == "waiver" and decisions.approved(r)
    ]
    notes += [f"Open: {item}" for item in open_items]
    notes += [f"Awaiting approval: {r['id']}" for r in records if not decisions.approved(r)]
    return notes


def citation(paths, profile):
    """CITATION.cff text from countries/<ISO3>/citation.yaml, or a template to fill in."""
    import yaml

    meta_file = paths.country / "citation.yaml"
    if not meta_file.exists():
        meta_file.write_text(
            yaml.safe_dump(
                {
                    "title": f"{profile.name}: hourly dispatchable power-system networks "
                    f"{profile.years[0]}-{profile.years[-1]}",
                    "authors": [{"family-names": "TO FILL IN", "given-names": "TO FILL IN"}],
                    "license": "CC-BY-4.0",
                    "version": "draft",
                    "doi": None,
                },
                sort_keys=False,
            )
        )
    meta = yaml.safe_load(meta_file.read_text())
    cff = {
        "cff-version": "1.2.0",
        "message": "If you use this dataset, please cite it as below.",
        "type": "dataset",
        **{k: v for k, v in meta.items() if v is not None},
        "date-released": stamp()[:10],
    }
    return yaml.safe_dump(cff, sort_keys=False), "TO FILL IN" not in meta_file.read_text()


def run(settings, iso3):
    """Write the report folder; returns a summary."""
    paths, profile, records = runner.context(settings, iso3)
    paths.report.mkdir(parents=True, exist_ok=True)
    open_items = []
    for y in profile.years:
        for stage in STAGES:
            state = runner.stage_state(paths.for_year(y), stage)
            fails, warns = decisions.open_items(state.get("checks", []), y, records)
            open_items += [f"{y} {c['id']} ({c['status']}): {c['message']}" for c in fails + warns]
    tables = validation_tables(paths, profile)
    for name, frame in tables.items():
        frame.to_csv(paths.report / f"validation_{name}.csv", index=False)
    checks_table(paths, profile, records).to_csv(paths.report / "checks.csv", index=False)
    ids = used_sources(paths, profile)
    (paths.report / "references.bib").write_text(bibtex(ids))
    (paths.report / "licences.md").write_text("# Licences\n\n" + "\n".join(licence_table(ids)) + "\n")
    cff, citation_ready = citation(paths, profile)
    (paths.report / "CITATION.cff").write_text(cff)
    lines = methods(paths, profile, records, tables, ids, limitations(profile, records, open_items))
    (paths.report / "methods.md").write_text("\n".join(lines) + "\n")
    return {
        "report": str(paths.report),
        "open_items": len(open_items),
        "citation_ready": citation_ready,
        "non_default_decisions": [r["id"] for r in records if r.get("kind", "decision") == "decision"],
        "files": sorted(p.name for p in paths.report.iterdir()),
    }


def methods(paths, profile, records, tables, ids, notes):
    """The methods document as lines of Markdown."""
    reg = sources.registry()
    manifest = load_json(paths.for_year(profile.anchor).stage("grid") / "manifest.json", {})
    code = manifest.get("code", {})
    lines = [
        f"# {profile.name} ({profile.iso3}): methods",
        "",
        f"Hourly, dispatchable power-system networks for {profile.years[0]}-{profile.years[-1]}, built with the "
        f"country_grid_data toolkit (code {code.get('toolkit_commit') or code.get('toolkit_code_hash', '?')}) on "
        f"an unmodified PyPSA-Earth at commit {code.get('pypsa_earth_commit') or 'unknown'}. "
        f"Generated {stamp()[:10]} from the profile and decision records; do not edit by hand.",
        "",
        "## Data",
        "",
        "| Source | Version used | Licence |",
        "| --- | --- | --- |",
    ]
    for sid in ids:
        entry = sources.current(sid) or (sources.current(sid, profile.iso3) if reg[sid]["scope"] == "country" else None)
        version = (
            f"retrieved {entry['retrieved_utc'][:10]}, sha256 {entry['files'][0]['sha256'][:12]}"
            if entry
            else "hashed in each manifest"
            if reg[sid]["fetch"] == "none"
            else "not pinned"
        )
        lines.append(f"| {reg[sid]['title']} [{reg[sid].get('bibtex_key', sid)}] | {version} | {reg[sid]['licence']} |")
    lines += ["", "## Method", ""] + [p + "\n" for p in stage_paragraphs(profile)]
    lines += [
        "## Decisions",
        "",
        "Every calibration decision, with the value in force. Defaults are described in "
        "docs/decisions.md; non-default choices follow with their evidence.",
        "",
    ] + decision_table(profile, records)
    lines += [""] + [record_text(r) + "\n" for r in records if r.get("kind", "decision") == "decision"]
    lines += ["## Validation", ""]
    for name, frame in tables.items():
        if len(frame):
            lines += [f"### {name.replace('_', ' ').capitalize()}", "", md_table(frame), ""]
    lines += ["## Limitations", ""] + [f"* {n}" for n in notes]
    lines += ["", f"Licences: see licences.md. Toolkit documentation: {TOOLKIT.name}/README.md."]
    return lines
