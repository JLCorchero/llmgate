"""Higiene de publicación, sin red: términos internos y enlaces Markdown relativos rotos.

Revisa los ficheros de texto versionados (`git ls-files`). Sale con 1 si encuentra algo.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SELF = "scripts/check_public_docs.py"
# Nombres de herramientas y agentes del flujo interno, rutas locales y notas privadas.
INTERNAL = re.compile(
    r"Orquestador|(?-i:Prompt [A-D])\b|\bNeon\b|\bHelium\b|\bHaiku\b|\bHydrogen\b|Antigravity"
    r"|\bOrca\b|Obsidian|/Users/|/home/|C:\\Users|LLMOps liger|wesk|MEMORY\.md|Gemini 4|Opus 5"
    r"|\bCodex\b|\bCarbon\b",
    re.IGNORECASE,
)
SKIP = {SELF, "tests/infra/test_public_docs.py", "uv.lock", "web/package-lock.json", ".gitignore"}
TEXT_SUFFIXES = {
    ".md",
    ".py",
    ".sh",
    ".yml",
    ".yaml",
    ".toml",
    ".json",
    ".ts",
    ".tsx",
    ".js",
    ".css",
    ".html",
    ".conf",
    ".txt",
    ".cfg",
    ".ini",
    ".example",
    "",
    ".Dockerfile",
    ".sql",
    ".jsonl",
    ".mako",
}
# Enlaces Markdown relativos (ficheros o carpetas); se ignoran URLs, anclas y correos.
MD_LINK = re.compile(r"\]\((?!https?://|mailto:|#)([^)\s#]+)(?:#[^)]*)?\)")


def tracked() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files"],  # noqa: S607
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return [line for line in out.stdout.splitlines() if line]


def check(files: list[str], root: Path = ROOT) -> list[str]:
    problems: list[str] = []
    for rel in files:
        path = root / rel
        if rel in SKIP or path.suffix not in TEXT_SUFFIXES or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for number, line in enumerate(text.splitlines(), start=1):
            if INTERNAL.search(line):
                problems.append(f"{rel}:{number}: término interno")
        if path.suffix == ".md":
            for target in MD_LINK.findall(text):
                if "://" in target:
                    continue
                if not (path.parent / target).resolve().exists():
                    problems.append(f"{rel}: enlace roto a {target}")
    return problems


def main() -> int:
    problems = check(tracked())
    for problem in problems:
        print(problem, file=sys.stderr)
    if problems:
        print(f"check_public_docs: {len(problems)} problemas", file=sys.stderr)
        return 1
    print("OK: documentación publicable")
    return 0


if __name__ == "__main__":
    sys.exit(main())
