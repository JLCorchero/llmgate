"""Paso 11 del smoke: logs grandes sin SIGPIPE ni fail-open (cierre público, C1).

Con `set -euo pipefail`, `echo "$LOGS" | grep -q` falla cuando el log supera el búfer del pipe:
`grep -q` cierra la entrada y `echo` recibe SIGPIPE. Una fuga de PII al principio del log quedaba
oculta, y el evento esperado al principio daba un falso rojo.
"""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SMOKE_SH = ROOT / "scripts" / "smoke.sh"
CHECK_LOGS = ROOT / "scripts" / "smoke_logs.sh"
PADDING = "x" * 99 + "\n"
BIG = PADDING * 2000  # unos 200 KB, muy por encima del búfer de un pipe
AUDIT = '{"event": "pii", "entities": {"ES_DNI": 1}, "action": "mask"}\n'
BLOCK = '{"event": "pii", "action": "block"}\n'


def _run(tmp_path: Path, all_logs: str, litellm: str, block: str) -> subprocess.CompletedProcess:
    files = []
    for name, text in (("all.log", all_logs), ("litellm.log", litellm), ("block.log", block)):
        path = tmp_path / name
        path.write_text(text, encoding="utf-8")
        files.append(str(path))
    return subprocess.run(  # noqa: S603
        ["bash", str(CHECK_LOGS), *files],  # noqa: S607
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_smoke_never_pipes_logs_into_grep() -> None:
    text = SMOKE_SH.read_text(encoding="utf-8")
    assert re.search(r'echo\s+"\$LOGS[^"]*"\s*\|\s*grep', text) is None
    assert "scripts/smoke_logs.sh" in text


def test_clean_big_logs_pass(tmp_path) -> None:
    proc = _run(tmp_path, AUDIT + BIG, AUDIT + BIG, BLOCK + BIG)
    assert proc.returncode == 0, proc.stderr
    assert "SMOKE LOGS OK" in proc.stdout


@pytest.mark.parametrize("pii", ["12345678Z", "ES9121000418450200051332", "71460352L"])
@pytest.mark.parametrize("where", ["start", "end"])
def test_pii_anywhere_in_a_big_log_fails(tmp_path, pii, where) -> None:
    leak = f"texto {pii} filtrado\n"
    all_logs = leak + BIG if where == "start" else BIG + leak
    proc = _run(tmp_path, all_logs, AUDIT + BIG, BLOCK + BIG)
    assert proc.returncode == 1
    assert "PII original" in proc.stderr
    assert pii not in proc.stdout + proc.stderr


@pytest.mark.parametrize(
    ("litellm", "block", "message"),
    [
        (BIG, BLOCK + BIG, "auditoría"),
        (AUDIT + BIG, BIG, "action=block"),
    ],
)
def test_missing_audit_events_fail(tmp_path, litellm, block, message) -> None:
    proc = _run(tmp_path, BIG, litellm, block)
    assert proc.returncode == 1
    assert message in proc.stderr


def test_missing_or_empty_log_file_fails_closed(tmp_path) -> None:
    proc = _run(tmp_path, "", AUDIT, BLOCK)
    assert proc.returncode == 1
    missing = subprocess.run(  # noqa: S603
        ["bash", str(CHECK_LOGS), str(tmp_path / "no.log"), str(tmp_path / "no2.log"), "x"],  # noqa: S607
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert missing.returncode == 1
