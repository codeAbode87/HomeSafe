"""Bind the benchmarkRelease import to this checkout's exact debug model and tooling."""
import hashlib
import json
from pathlib import Path
import re
import stat

if __package__:
    from . import tandoor_startup_model as model, tandoor_startup_snapshot as snapshot
else:
    import tandoor_startup_model as model
    import tandoor_startup_snapshot as snapshot


ROOT = "ci/benchmarkRelease"
ENGINE_SHA = "2f0e06d958e520fa68a50af846f1b04b5dbe5c55"
OVERRIDES = ("tandoor.xdl", "androidApp/tandoor.xdl", "baselineprofile/tandoor.xdl")
LOCK = "tandoor.lock"
LIMIT = 8 << 20


def require(ok):
    if not ok:
        raise ValueError("Invalid or stale benchmark model overlay")


def _debug(project, env, *, base=False):
    # The benchmark checkout helper removes working-tree models. Read only
    # the reviewed regular blobs from its checked-out revision.
    paths = snapshot._locations(project)
    require(set(OVERRIDES) <= set(paths))
    config = model.configuration(project, env, "HEAD")
    require(base is True or config == model.CONFIG_SHA256)
    debug = {name: model._git(project, env, "cat-file", "blob", "HEAD:" + name) for name in (*paths, LOCK)}
    return debug, config


def _hashes(files):
    return {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}


def _encode(debug, config, captured, engine):
    require(isinstance(captured, snapshot.Snapshot) and type(captured.fixture_digest) is bytes
            and len(captured.fixture_digest) == 32)
    require(tuple(name for name, _ in captured.files) == tuple(sorted(set(debug) - {LOCK})))
    effective = dict(captured.files)
    lock = effective[LOCK] = captured.lock
    require({name for name in debug if debug[name] != effective[name]} == {*OVERRIDES, LOCK})
    for name, data in effective.items():
        require(type(data) is bytes and 0 < len(data) <= LIMIT and data.strip() and b"\0" not in data)
        checked = data
        if name in (*OVERRIDES, LOCK):
            require(b"../" not in data and b"\\" not in data and b"://" not in data
                    and b"\r" not in data)
            data.decode("utf-8")
        if name == "androidApp/tandoor.xdl":
            for exclusion in (b"{AL2.0,LGPL2.1}", b"INDEX.LIST", b"io.netty.versions.properties"):
                checked = checked.replace(b'"/META-INF/' + exclusion + b'"', b'""')
            # Fixture fields can only name themselves or be literal empty strings.
            for field in (b"TEST_USERNAME", b"TEST_PASSWORD", b"TEST_SERVER_URL"):
                pattern = field + rb': (?:\{ localProperty "' + field + rb'" \}|""(?=[, \]]))'
                require(len(re.findall(pattern, data)) == data.count(field + b":"))
        require(not re.search(rb"""(?:^|[\s"'=,\[(])(?:/|[a-z]:[\\/]|\\\\|~/)|file:/""",
                              checked, re.I | re.M))
    require(b'defaultVariant "benchmarkRelease"' in effective["tandoor.xdl"]
            and all(b"benchmarkRelease:" in effective[name] for name in OVERRIDES[1:]))
    require(lock.count(b"[import]") == lock.count(b"[import scope]") == 1
            and re.search(rb"^\[import\]\nbenchmarkRelease\n[0-9a-f]{32}\n(?:\n|\Z)", lock, re.M)
            and re.search(rb"^\[import scope\]\nandroid\n(?:\n|\Z)", lock, re.M)
            and b"[gaps]" not in lock)
    # Offline imports with an engine lacking repository provenance record "?".
    # CI resolves online, so such a lock can never match its strict import.
    require(not re.search(rb"^library .* \?(?: |$)", lock, re.M))
    manifest = {"schema": 1, "engine": engine, "configuration": config,
                "fixture": captured.fixture_digest.hex(), "debug": _hashes(debug),
                "benchmarkRelease": _hashes(effective)}
    files = {name + ".snapshot": effective[name] for name in (*OVERRIDES, LOCK)}
    files["manifest.json"] = (json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode()
    return files


def encode(project: Path, env: dict, captured: snapshot.Snapshot) -> dict[str, bytes]:
    """Generate only fixed relative names below ROOT from an independently checked import."""
    debug, config = _debug(project, env)
    return _encode(debug, config, captured, ENGINE_SHA)


class EngineMismatch(ValueError):
    """A strict import under the new engine changed the committed base model."""


def _base_engine(project, env):
    # Read only a literal pin in the known job-level env block from Git.
    # Do not evaluate YAML expressions or load any code from the old revision.
    path = ".github/workflows/ci.yml"
    entry = model._git(project, env, "ls-tree", "HEAD", "--", path)
    require(entry.startswith(b"100644 blob "))
    blob = "HEAD:" + path
    require(0 < int(model._git(project, env, "cat-file", "-s", blob)) <= LIMIT)
    lines = model._git(project, env, "cat-file", "blob", blob).decode().splitlines()
    lines = [line for line in lines if line.strip() and not line.lstrip().startswith("#")]
    for indent, key in (("", "jobs"), ("  ", "startup-perf"), ("    ", "env")):
        header = re.compile(indent + r"""['"]?""" + key + r"""['"]?[ \t]*:""")
        matches = [i for i, line in enumerate(lines) if header.match(line)]
        require(len(matches) == 1 and lines[matches[0]] == indent + key + ":")
        lines = lines[matches[0] + 1:]
        end = next((i for i, line in enumerate(lines) if not line.startswith(indent + "  ")), len(lines))
        lines = lines[:end]
    require(all(re.match(r"      [A-Za-z_][A-Za-z_0-9]*: ", line) for line in lines))
    pins = [line for line in lines if line.startswith("      ENGINE_SHA: ")]
    require(len(pins) == 1 and re.fullmatch(r"      ENGINE_SHA: [0-9a-f]{40}", pins[0]))
    pin = pins[0].split()[-1]
    require(pin != "0" * 40)
    return pin


def load(project: Path, env: dict, fixture: dict, *, base: bool = False, reimport=None) -> snapshot.Snapshot:
    """A prior engine pin also needs an identical independent import under the current engine."""
    debug, config = _debug(project, env, base=base)
    root = project / ROOT
    require(root.resolve(strict=True) == root and root.is_dir())
    names = {name + ".snapshot" for name in (*OVERRIDES, LOCK)} | {"manifest.json"}
    # Treat the manifest as opaque. Never follow a path supplied in it.
    tracked = model._git(project, env, "ls-tree", "-rz", "HEAD", "--", ROOT)
    require(len(tracked.split(b"\0")) == len(names) + 1)
    blobs = {}
    for row in tracked.split(b"\0")[:-1]:
        meta, raw = row.split(b"\t", 1)
        require(meta.startswith(b"100644 blob ") and raw.startswith((ROOT + "/").encode()))
        name = raw[len(ROOT) + 1:].decode("ascii")
        require(name in names and name not in blobs)
        path = root / name
        info = path.lstat()
        require(path.resolve(strict=True) == path and stat.S_ISREG(info.st_mode)
                and not info.st_mode & 0o111 and info.st_nlink == 1 and 0 < info.st_size <= LIMIT)
        blobs[name] = path.read_bytes()
        require(blobs[name] == model._git(project, env, "cat-file", "blob", "HEAD:" + raw.decode("ascii")))
    require({p.name for p in root.iterdir()} == {name.split("/")[0] for name in names})
    for name in OVERRIDES[1:]:
        require([p.name for p in (root / name).parent.iterdir()] == ["tandoor.xdl.snapshot"])
    files = tuple((name, blobs.get(name + ".snapshot", debug[name])) for name in sorted(set(debug) - {LOCK}))
    captured = snapshot.Snapshot(files, blobs[LOCK + ".snapshot"], snapshot._fixture(fixture))
    if _encode(debug, config, captured, ENGINE_SHA) != blobs:
        require(base is True and reimport is not None)
        pin = _base_engine(project, env)
        require(pin != ENGINE_SHA and _encode(debug, config, captured, pin) == blobs)
        if reimport() != captured:
            raise EngineMismatch
    return captured
