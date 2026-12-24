"""Build the server-free site into web/dist-pages, for any static host.

    pip install -e . && (cd web && npm ci)
    python scripts/build_pages.py

The simulation engine runs in the visitor's browser: CPython compiled to
WebAssembly (Pyodide, from the npm package) plus the same openline wheel the
command line uses. Everything is served from the site itself, so the page
needs no other host at run time. Paths that never change content carry a
version or a content hash, so a cached page never mixes two releases.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
OUT = WEB / "dist-pages"
CACHE = Path(os.environ.get("PYODIDE_WHEELS", ROOT / ".pyodide-wheels"))
CORE = ["pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip"]
NEEDED = ["numpy", "pydantic"]  # with their dependencies, from Pyodide's own builds


def with_dependencies(lock: dict, names: list[str]) -> list[str]:
    found: list[str] = []
    todo = list(names)
    while todo:
        key = todo.pop().lower().replace("_", "-")
        if key not in found:
            found.append(key)
            todo += lock["packages"][key]["depends"]
    return sorted(found)


def fetch(package: dict, version: str) -> Path:
    """A wheel from Pyodide's distribution, checked against the lock file's hash."""
    path = CACHE / package["file_name"]
    if not path.exists():
        url = f"https://cdn.jsdelivr.net/pyodide/v{version}/full/{package['file_name']}"
        with urllib.request.urlopen(url, timeout=120) as r:
            data = r.read()
        CACHE.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    if hashlib.sha256(path.read_bytes()).hexdigest() != package["sha256"]:
        path.unlink()
        raise SystemExit(f"{path.name}: hash does not match pyodide-lock.json")
    return path


def main() -> None:
    from openline.service import examples_list

    npm = WEB / "node_modules" / "pyodide"
    version = json.loads((npm / "package.json").read_text())["version"]
    lock = json.loads((npm / "pyodide-lock.json").read_text())
    names = with_dependencies(lock, NEEDED)
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    simpy = next(d for d in project["dependencies"] if d.startswith("simpy"))

    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(
            [sys.executable, "-m", "pip", "wheel", "-q", "--no-deps", "-w", tmp, str(ROOT), simpy],
            check=True,
        )
        wheels = sorted(Path(tmp).glob("*.whl"))
        examples = json.dumps(examples_list()).encode()
        digest = hashlib.sha256(b"".join(w.read_bytes() for w in wheels) + examples)
        runtime = f"engine/pyodide-{version}/"
        own = f"engine/{digest.hexdigest()[:12]}/"

        config = {
            "runtime": runtime,
            "packages": NEEDED,
            "wheels": [own + w.name for w in wheels],
            "examples": own + "examples.json",
        }
        subprocess.run(
            ["npm", "run", "build", "--", "--base=./", f"--outDir={OUT}", "--emptyOutDir"],
            cwd=WEB,
            env={**os.environ, "VITE_ENGINE": json.dumps(config)},
            check=True,
        )

        (OUT / runtime).mkdir(parents=True)
        (OUT / own).mkdir(parents=True)
        for name in CORE:
            shutil.copy(npm / name, OUT / runtime / name)
        for name in names:
            shutil.copy(fetch(lock["packages"][name], version), OUT / runtime)
        lock["packages"] = {name: lock["packages"][name] for name in names}
        (OUT / runtime / "pyodide-lock.json").write_text(json.dumps(lock))
        for w in wheels:
            shutil.copy(w, OUT / own / w.name)
        (OUT / own / "examples.json").write_bytes(examples)

    size = sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file())
    print(f"{OUT.relative_to(ROOT)}: {size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
