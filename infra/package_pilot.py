"""Package only the pilot public shell, runtime, and reviewed source metadata."""

import argparse
import json
import zipfile
from pathlib import Path

from prepare_hosting import ROOT, WEB


class ReleaseZip(zipfile.ZipFile):
    """Normalize timestamps and permissions so identical inputs produce the same release."""

    def writestr(self, name, data):
        item = zipfile.ZipInfo(str(name).replace(chr(92), "/"))
        item.create_system = 3
        item.external_attr = 0o100644 << 16
        super().writestr(item, data, compress_type=zipfile.ZIP_DEFLATED)

    def write(self, file, name):
        self.writestr(name, Path(file).read_bytes())


def build(deps=None):
    deps = deps or ROOT / ".localdeps/pilot-runtime"
    if not list(deps.glob("pydantic_core/*cpython-312-x86_64-linux-gnu.so")):
        raise RuntimeError("Build the Linux Python 3.12 dependencies first")
    destfile = ROOT / ".localdeps/farm-api.zip"
    temp = destfile.with_suffix(".partial")
    with ReleaseZip(temp, "w") as z:
        for file in sorted(deps.rglob("*")):
            if file.is_file() and file.suffix in (".py", ".so") and "__pycache__" not in file.parts:
                if file.relative_to(deps).parts[0] not in {
                    "pydantic",
                    "pydantic_core",
                    "annotated_types",
                    "typing_extensions.py",
                    "typing_inspection",
                }:
                    raise ValueError("Unexpected dependency in pilot runtime")
                z.write(file, file.relative_to(deps))
        for file in [
            "agent/__init__.py",
            "agent/contracts.py",
            "agent/commands.py",
            "frontend/understand.py",
            "frontend/pilot_api.py",
        ]:
            z.write(ROOT / file, file)
        app = ROOT / "frontend/app"
        for name in WEB:
            dest = "frontend/web/" + name
            if name == "app.js":
                z.writestr(
                    dest,
                    (app / "pilot.js").read_text(encoding="utf-8-sig")
                    + "\n"
                    + (app / name).read_text(encoding="utf8"),
                )
            elif name == "sw.js":
                z.writestr(
                    dest,
                    (app / name)
                    .read_text()
                    .replace("'/farm.bundle.js'", "'/farm.bundle.js','/sources.json'")
                    .replace("shell-v5", "shell-v6"),
                )
            else:
                z.write(app / name, dest)
        for name in ["farm.bundle.js", "farm.webp"]:
            z.write(ROOT / "frontend/design" / name, "frontend/web/" + name)
        kb = ROOT / "agentic-intelligence/intelligence/knowledge_base"
        src = json.loads((kb / "frost_sources.json").read_text(encoding="utf8"))
        records = json.loads((kb / "frost_records.json").read_text(encoding="utf8"))
        if not all(src[r["source"]]["url"].startswith("https://") for r in records):
            raise ValueError("Unsupported evidence link")
        z.writestr(
            "frontend/web/sources.json",
            json.dumps(
                dict(
                    sources={
                        k: {key: v[key] for key in ["issuer", "title", "url"]}
                        for k, v in src.items()
                    },
                    records=[dict(crop=r["crop"], source=r["source"]) for r in records],
                )
            ),
        )
    with zipfile.ZipFile(temp) as archive:
        if archive.testzip() or len(set(archive.namelist())) != len(archive.namelist()):
            raise ValueError("Corrupt or duplicate package entries")
    temp.replace(destfile)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--deps", type=Path)
    build(parser.parse_args().deps)
