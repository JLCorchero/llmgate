"""Verificación previa a publicar el panel estático (`make release-check`), sin red ni gasto.

Comprueba que `dist/release/` coincide byte a byte con `dist/release.sha256` (sin ficheros de
más ni de menos), que la huella nombra el commit de origen, que `vercel.json` es el de `deploy/`,
que el export cumple el contrato y, con `--built`, que una compilación limpia del código actual
reproduce exactamente el artefacto. Sale con 1 si encuentra cualquier problema.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

import jsonschema

from llmgate.readmodels.domain.views import PanelExport

ROOT = Path(__file__).resolve().parents[1]
SUM_LINE = re.compile(r"^([0-9a-f]{64})  \./(\S+)$")
COMMIT_LINE = re.compile(r"^# commit ([0-9a-f]{40})$")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _files(folder: Path) -> dict[str, Path]:
    return {p.relative_to(folder).as_posix(): p for p in sorted(folder.rglob("*")) if p.is_file()}


def _read_sums(sums: Path, problems: list[str]) -> dict[str, str]:
    expected: dict[str, str] = {}
    commits = 0
    for number, line in enumerate(sums.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        if line.startswith("#"):
            if COMMIT_LINE.match(line):
                commits += 1
            else:
                problems.append(f"{sums.name}:{number}: comentario de commit mal formado")
            continue
        match = SUM_LINE.match(line)
        if match is None:
            problems.append(f"{sums.name}:{number}: línea con formato no válido")
            continue
        expected[match.group(2)] = match.group(1)
    if commits != 1:
        problems.append(f"{sums.name}: debe tener exactamente una línea «# commit <sha de 40>»")
    return expected


def check(
    release: Path, sums: Path, vercel: Path, schema: Path, built: Path | None = None
) -> list[str]:
    problems: list[str] = []
    if not release.is_dir() or not sums.is_file():
        return [f"falta {release} o {sums}"]
    expected = _read_sums(sums, problems)
    actual = _files(release)
    for name, digest in expected.items():
        if name not in actual:
            problems.append(f"falta {name} en {release.name}/")
        elif _sha256(actual[name]) != digest:
            problems.append(f"huella distinta: {name}")
    problems += [f"{name} no está en las huellas" for name in actual if name not in expected]

    served = actual.get("vercel.json")
    if served is None or served.read_bytes() != vercel.read_bytes():
        problems.append("vercel.json del artefacto distinto de deploy/vercel.json")

    export = actual.get("panel-export.json")
    if export is None:
        problems.append("falta panel-export.json")
    else:
        try:
            data = json.loads(export.read_text(encoding="utf-8"))
            jsonschema.validate(instance=data, schema=json.loads(schema.read_text("utf-8")))
            PanelExport.model_validate(data)
        except (ValueError, jsonschema.ValidationError) as exc:  # JSON, esquema o modelo
            problems.append(f"panel-export.json no cumple el contrato ({type(exc).__name__})")

    if built is not None:
        fresh = _files(built)
        for name in sorted(set(fresh) | set(expected)):
            if name not in fresh or name not in expected or _sha256(fresh[name]) != expected[name]:
                problems.append(f"la compilación limpia no reproduce el artefacto: {name}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, default=ROOT / "dist" / "release")
    parser.add_argument("--sums", type=Path, default=ROOT / "dist" / "release.sha256")
    parser.add_argument("--vercel", type=Path, default=ROOT / "deploy" / "vercel.json")
    parser.add_argument(
        "--schema", type=Path, default=ROOT / "contracts" / "panel-export.schema.json"
    )
    parser.add_argument("--built", type=Path, default=None, help="salida de una compilación limpia")
    args = parser.parse_args(argv)
    problems = check(args.release, args.sums, args.vercel, args.schema, args.built)
    for problem in problems:
        print(f"release-check: {problem}", file=sys.stderr)
    if problems:
        return 1
    print(
        f"release-check OK: {args.release} coincide con sus huellas, el contrato y la compilación"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
