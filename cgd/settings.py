"""Site settings: where outputs, snapshots, PyPSA-Earth and the country folders live. These
are facts about the machine, not modelling choices, so they need no decision record.

Resolution order, later wins:

1. built-in defaults (everything under ``~/cgd_runs``);
2. a site file: ``$CGD_SITE`` if set, else ``site.yaml`` in the toolkit folder if it exists
   (``sites/example.yaml`` is a template); ``~`` and ``$VARS`` in its paths are expanded;
3. environment variables ``CGD_OUT``, ``CGD_SNAPSHOTS``, ``CGD_PYPSA_EARTH``, ``CGD_COUNTRIES``.

``snapshots`` and ``pypsa_earth`` default to folders inside ``out``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent  # cgd/
TOOLKIT = PACKAGE.parent  # the toolkit folder (docs/, countries/, templates/, ...)
DEFAULT_OUT = Path.home() / "cgd_runs"
PATH_FIELDS = ("out", "snapshots", "pypsa_earth", "countries")
ENVIRONMENT = {
    "out": "CGD_OUT",
    "snapshots": "CGD_SNAPSHOTS",
    "pypsa_earth": "CGD_PYPSA_EARTH",
    "countries": "CGD_COUNTRIES",
}


@dataclass
class Settings:
    """Where things are on this machine. Build with :func:`load_settings`."""

    out: Path = DEFAULT_OUT  # networks, workspaces, logs, reports
    snapshots: Path | None = None  # pinned copies of every input (default: <out>/snapshots)
    pypsa_earth: Path | None = None  # clean clone made by get_pypsa_earth.sh (default: <out>/pypsa-earth)
    countries: Path = TOOLKIT / "countries"  # profiles and decision records (keep in version control)
    source: str = "defaults"  # where the settings came from (for `cgd doctor`)
    extra: dict = field(default_factory=dict)

    def __post_init__(self):
        for name in PATH_FIELDS:
            value = getattr(self, name)
            if value is not None:
                setattr(self, name, Path(os.path.expandvars(str(value))).expanduser())
        self.snapshots = self.snapshots or self.out / "snapshots"
        self.pypsa_earth = self.pypsa_earth or self.out / "pypsa-earth"

    @property
    def python(self) -> Path:
        """The PyPSA-Earth environment's interpreter (the toolkit runs with it)."""
        return self.pypsa_earth / ".pixi/envs/default/bin/python"


def site_file(path: str | Path | None = None) -> Path | None:
    """The site file in force: the given path, ``$CGD_SITE``, or ``site.yaml`` if present."""
    if path:
        return Path(path).expanduser()
    if os.getenv("CGD_SITE"):
        return Path(os.environ["CGD_SITE"]).expanduser()
    local = TOOLKIT / "site.yaml"
    return local if local.exists() else None


def load_settings(path: str | Path | None = None) -> Settings:
    """Settings from the defaults, the site file and the environment, in that order."""
    values: dict = {}
    sources = []
    site = site_file(path)
    if site is not None:
        if not site.exists():
            raise FileNotFoundError(f"Site file {site} does not exist (CGD_SITE or --site)")
        import yaml

        known = set(Settings.__dataclass_fields__) - {"source", "extra"}
        for key, value in (yaml.safe_load(site.read_text()) or {}).items():
            if key not in known:
                raise ValueError(f"{site}: unknown setting {key!r} (known: {', '.join(sorted(known))})")
            values[key] = value
        sources.append(str(site))
    for key, var in ENVIRONMENT.items():
        if os.getenv(var):
            values[key] = os.environ[var]
            sources.append(var)
    return Settings(**values, source=", ".join(sources) or "defaults")
