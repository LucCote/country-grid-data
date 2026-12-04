"""Source registry and pinned snapshots.

registry.yaml describes each external dataset (URL, licence, citation). lock.json, in git,
records each snapshot actually used: its files, SHA-256s, retrieval date and URL. The
bytes live under the snapshots folder (site setting), content-addressed, so replay finds
exactly the files a build used. A snapshot is never replaced silently: `fetch` keeps the
current one unless asked to update, and an update is a new, recorded entry.
"""

import glob
import shutil
import urllib.request
from pathlib import Path

from ..settings import TOOLKIT
from ..util import digest, load_json, save_json, stamp

HERE = Path(__file__).resolve().parent
LOCK = HERE / "lock.json"


class SourceError(RuntimeError):
    """A source is unknown, not pinned, or its snapshot changed."""


def registry():
    """The source registry (registry.yaml)."""
    import yaml

    return yaml.safe_load((HERE / "registry.yaml").read_text())


def spec(source):
    """One source's registry entry; adding a source needs a human."""
    reg = registry()
    if source not in reg:
        raise SourceError(f"{source} is not in the source registry (adding one needs a human's approval)")
    return reg[source]


def read_lock(lock=None):
    """The lock file: every snapshot taken, per source and key."""
    return load_json(lock or LOCK, {})


def current(source, key="global", lock=None):
    """The snapshot in force for a source (and country or variant key), or None."""
    entries = read_lock(lock).get(source, {}).get(key, [])
    live = [e for e in entries if e.get("current")]
    return live[-1] if live else None


def expand(text, settings, **context):
    """Expand {pypsa_earth}, {home}, {toolkit} and context placeholders in a registry string."""
    values = {"pypsa_earth": settings.pypsa_earth, "home": Path.home(), "toolkit": TOOLKIT, **context}
    return str(text).format(**values)


def snapshot_files(settings, source, key, files, url=None, note=None, lock=None):
    """Copy files into the content-addressed store and record them as the current snapshot."""
    lock_path = lock or LOCK
    store = Path(settings.snapshots) / source / key
    recorded = []
    for name, path in files:
        sha = digest(path)
        target = store / sha[:16] / name
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
        recorded.append({"name": name, "sha256": sha, "bytes": Path(path).stat().st_size, "stored": str(target)})
    data = read_lock(lock_path)
    entries = data.setdefault(source, {}).setdefault(key, [])
    same = entries and [f["sha256"] for f in entries[-1]["files"]] == [f["sha256"] for f in recorded]
    if same and entries[-1].get("current"):
        return entries[-1]
    for e in entries:
        e["current"] = False
    entry = {"retrieved_utc": stamp(), "url": url, "files": recorded, "current": True, "note": note}
    entries.append(entry)
    save_json(lock_path, data)
    return entry


def _files_under(path):
    """(name relative to path, file) for a file or every file in a folder."""
    path = Path(path)
    if path.is_file():
        return [(path.name, path)]
    return [(str(f.relative_to(path)), f) for f in sorted(path.rglob("*")) if f.is_file()]


def fetch(settings, source, key="global", update=False, workspace=None, context=None, lock=None):
    """Fetch a source once and pin it. Returns the snapshot entry.

    An existing snapshot is kept unless update=True (updating is a deliberate, recorded step).
    """
    s, context = spec(source), dict(context or {})
    have = current(source, key, lock)
    if have and not update:
        return have
    method = s["fetch"]
    if method == "url":
        url = expand(s["url"], settings, **context)
        tmp = Path(settings.snapshots) / "_incoming" / Path(url.split("?")[0]).name  # no query string
        tmp.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(url, tmp.with_suffix(".part"))
        tmp.with_suffix(".part").replace(tmp)
        entry = snapshot_files(settings, source, key, [(tmp.name, tmp)], url=url, lock=lock)
        tmp.unlink()
        return entry
    if method in ("local", "manual"):
        path = Path(expand(s["path"], settings, **context))
        if not path.exists():
            raise SourceError(f"{source}: {path} does not exist")
        return snapshot_files(settings, source, key, _files_under(path), url=s.get("url"), lock=lock)
    if method == "workspace" and workspace is None and s.get("url"):
        # before any build (e.g. the survey needs GADM): download it under its workspace path
        url = expand(s["url"], settings, **context)
        name = expand(s["files"][0], settings, **context)
        tmp = Path(settings.snapshots) / "_incoming" / Path(name).name
        tmp.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(url, tmp.with_suffix(".part"))
        tmp.with_suffix(".part").replace(tmp)
        entry = snapshot_files(settings, source, key, [(name, tmp)], url=url, lock=lock)
        tmp.unlink()
        return entry
    if method == "workspace":
        if workspace is None:
            raise SourceError(f"{source} is archived from a build workspace after the {s['after_stage']} stage")
        found = []
        for pattern in s["files"]:
            for f in sorted(glob.glob(str(Path(workspace) / expand(pattern, settings, **context)))):
                found.append((str(Path(f).relative_to(workspace)), Path(f)))
        if not found:
            raise SourceError(f"{source}: nothing matching {s['files']} in {workspace}")
        return snapshot_files(settings, source, key, found, url=s.get("url"), lock=lock)
    raise SourceError(f"{source} is not fetched ({method}); its files are hashed in the manifests")


def path_of(source, key="global", lock=None, verify=True):
    """The pinned file of a single-file source (verified against its hash)."""
    entry = current(source, key, lock)
    if entry is None:
        raise SourceError(f"No snapshot of {source} ({key}); run `cgd sources fetch {source}`")
    if len(entry["files"]) != 1:
        raise SourceError(f"{source} has {len(entry['files'])} files; use files_of()")
    f = entry["files"][0]
    if verify and digest(f["stored"]) != f["sha256"]:
        raise SourceError(f"Snapshot of {source} changed on disk: {f['stored']}")
    return Path(f["stored"])


def files_of(source, key="global", lock=None):
    """[(name, stored path)] of a snapshot."""
    entry = current(source, key, lock)
    if entry is None:
        raise SourceError(f"No snapshot of {source} ({key})")
    return [(f["name"], Path(f["stored"])) for f in entry["files"]]


def link_into(source, key, target_root, lock=None, rename=None):
    """Link a snapshot's files into a workspace (replaces nothing that exists). True if linked."""
    entry = current(source, key, lock)
    if entry is None:
        return False
    for f in entry["files"]:
        target = Path(target_root) / (rename(f["name"]) if rename else f["name"])
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists() and not target.is_symlink():
            target.symlink_to(f["stored"])
    return True


def key_for(source, iso3=None, variant=None):
    """The lock key: the ISO3 for country-scoped sources, a variant (e.g. cost year), else global."""
    if spec(source)["scope"] == "country":
        return iso3
    return str(variant) if variant is not None else "global"
