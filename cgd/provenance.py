"""Stage manifests: what went in (hashes), which code and decisions, what came out (hashes).

`cgd replay` rebuilds a country from its profile, records and snapshots and compares the
new manifests with these.
"""

import platform
import subprocess
from functools import lru_cache
from importlib import metadata
from pathlib import Path

from .settings import PACKAGE, TOOLKIT
from .util import digest, digest_text, stamp

PACKAGES = [
    "pypsa",
    "linopy",
    "pandas",
    "numpy",
    "xarray",
    "atlite",
    "powerplantmatching",
    "gurobipy",
    "highspy",
    "snakemake",
]


def git_commit(folder):
    """The folder's git commit (with '+dirty' if it has uncommitted changes), or None."""
    try:
        head = subprocess.run(
            ["git", "-C", str(folder), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=20, check=True
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "-C", str(folder), "status", "--porcelain", "--untracked-files=no"],
            capture_output=True,
            text=True,
            timeout=20,
        ).stdout.strip()
        return head + ("+dirty" if dirty else "")
    except (OSError, subprocess.SubprocessError):
        return None


@lru_cache(maxsize=1)
def toolkit_code_hash():
    """A hash of every cgd source file and the PyPSA-Earth pin: identifies the code even outside git."""
    parts = [f"{p.relative_to(PACKAGE)}:{digest(p)}" for p in sorted(PACKAGE.rglob("*.py"))]
    parts.append(f"pypsa_earth.pin:{digest(TOOLKIT / 'pypsa_earth.pin')}")
    return digest_text("\n".join(parts))[:16]


def package_versions():
    """Installed versions of the packages that shape the results."""
    versions = {}
    for name in PACKAGES:
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            continue
    return versions


def code_versions(settings):
    """Toolkit, PyPSA-Earth and package versions, for a manifest."""
    return {
        "toolkit_commit": git_commit(TOOLKIT),
        "toolkit_code_hash": toolkit_code_hash(),
        "pypsa_earth_commit": git_commit(settings.pypsa_earth),
        "python": platform.python_version(),
        "packages": package_versions(),
    }


def hashed(files):
    """{name: {path, sha256, bytes}} for every existing file; folders get a hash of their file hashes."""
    out = {}
    for name, path in files.items():
        path = Path(path)
        if path.is_file():
            out[name] = {"path": str(path), "sha256": digest(path), "bytes": path.stat().st_size}
        elif path.is_dir():
            inner = sorted(f for f in path.rglob("*") if f.is_file())
            out[name] = {
                "path": str(path),
                "files": len(inner),
                "sha256": digest_text("\n".join(f"{f.relative_to(path)}:{digest(f)}" for f in inner)),
            }
    return out


def manifest(stage, profile, records, year, result, settings):
    """The manifest of one stage run."""
    in_force = sorted(r["id"] for r in records if r["id"] in profile.data.get("decisions", []))
    return {
        "stage": stage,
        "country": profile.iso3,
        "year": year,
        "finished_utc": stamp(),
        "profile_hash": profile.hash(),
        "decisions_in_force": in_force,
        "code": code_versions(settings),
        "inputs": hashed(result.provenance.get("inputs", {})),
        "sources": result.provenance.get("sources", {}),
        "facts": {k: v for k, v in result.provenance.items() if k not in ("inputs", "sources")},
        "outputs": hashed(result.outputs),
    }
