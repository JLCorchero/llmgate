"""Tests de infraestructura de persistencia (Fase 3 · T1 · Entrega 1 ROJO)."""

import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_compose_uses_named_volume_without_fixed_name_for_postgres() -> None:
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    pg_volumes = compose["services"]["postgres"].get("volumes", [])
    named_mounts = [
        str(entry).split(":", 1)[0] for entry in pg_volumes if not str(entry).startswith((".", "/"))
    ]
    assert named_mounts, "postgres debe montar un volumen con nombre para persistir datos"

    top_volumes = compose.get("volumes") or {}
    for vol_name in named_mounts:
        assert vol_name in top_volumes, f"Volumen '{vol_name}' no declarado en volumes:"
        vol_cfg = top_volumes[vol_name]
        if isinstance(vol_cfg, dict):
            assert "name" not in vol_cfg, (
                f"El volumen '{vol_name}' no debe fijar name: para no compartir con smoke"
            )


def test_compose_defines_migrate_service_with_profile_and_ro_mounts() -> None:
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services = compose["services"]
    assert "migrate" in services, "Falta el servicio de un solo uso 'migrate' en compose"

    migrate = services["migrate"]
    assert "migrate" in migrate.get("profiles", []), "migrate debe usar profiles: ['migrate']"

    litellm = services["litellm"]
    assert migrate.get("build") == litellm.get("build") or migrate.get("image") == litellm.get(
        "image"
    ), "migrate debe usar la misma imagen que litellm"

    mounts = [str(v) for v in migrate.get("volumes", [])]
    assert any("migrations" in m and m.endswith(":ro") for m in mounts), (
        "migrate debe montar migrations/ en solo lectura (:ro)"
    )
    assert any("alembic.ini" in m and m.endswith(":ro") for m in mounts), (
        "migrate debe montar alembic.ini en solo lectura (:ro)"
    )

    litellm_deps = litellm.get("depends_on") or {}
    assert "migrate" not in litellm_deps, "litellm NO debe depender de migrate"


def test_roles_script_enforces_limits_and_no_hardcoded_passwords() -> None:
    script_path = ROOT / "docker" / "postgres-init" / "02-roles.sh"
    assert script_path.is_file(), f"Falta {script_path}"
    assert os.access(script_path, os.X_OK), "02-roles.sh debe ser ejecutable"

    content = script_path.read_text(encoding="utf-8")
    assert "LLMGATE_WRITER_PASSWORD" in content
    assert "LLMGATE_READER_PASSWORD" in content
    assert "llmgate_writer" in content
    assert "llmgate_reader" in content
    assert "CONNECTION LIMIT 5" in content
    assert re.search(r"statement_timeout\s*=\s*'?(2s|2000ms)'?", content)
    assert re.search(r"statement_timeout\s*=\s*'?(5s|5000ms)'?", content)
    assert ":'" in content, "Las contraseñas deben pasarse a psql con :'var', nunca interpoladas"
    assert re.search(
        r"REVOKE\s+CONNECT\s+ON\s+DATABASE\s+litellm\s+FROM\s+PUBLIC",
        content,
        re.IGNORECASE,
    ), "Debe revocar CONNECT sobre litellm a PUBLIC"


def _run_roles_script(tmp_path: Path, **passwords: str) -> tuple[int, str, str]:
    """Ejecuta el script con un `psql` falso que anota el SQL recibido por stdin o argumentos."""
    script = ROOT / "docker" / "postgres-init" / "02-roles.sh"
    assert script.is_file(), f"Falta {script}"
    sql_log = tmp_path / "sql.log"
    fake_psql = tmp_path / "psql"
    fake_psql.write_text(
        f'#!/bin/sh\nprintf "%s\\n" "$@" >> "{sql_log}"\n[ -t 0 ] || cat >> "{sql_log}"\n',
        encoding="utf-8",
    )
    fake_psql.chmod(0o755)
    proc = subprocess.run(  # noqa: S603
        ["/bin/bash", str(script)],
        env={
            "PATH": f"{tmp_path}:/usr/bin:/bin",
            "POSTGRES_USER": "owner",
            "POSTGRES_DB": "postgres",
            **passwords,
        },
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
    )
    sql = sql_log.read_text(encoding="utf-8") if sql_log.is_file() else ""
    return proc.returncode, proc.stdout + proc.stderr, sql


def test_roles_script_creates_both_roles_without_printing_passwords(tmp_path: Path) -> None:
    code, output, sql = _run_roles_script(
        tmp_path,
        **{"LLMGATE_WRITER_PASSWORD": "pw-writer", "LLMGATE_READER_PASSWORD": "pw-reader"},
    )
    assert code == 0, output
    assert "CREATE ROLE llmgate_writer" in sql and "CREATE ROLE llmgate_reader" in sql
    assert "PASSWORD 'pw-" not in sql, "la contraseña no puede ir interpolada en el SQL"
    assert "pw-writer" not in output and "pw-reader" not in output


def test_roles_script_without_passwords_warns_and_creates_no_roles(tmp_path: Path) -> None:
    code, output, sql = _run_roles_script(tmp_path)
    assert code == 0, output
    assert "CREATE ROLE" not in sql
    assert "LLMGATE_WRITER_PASSWORD" in output


@pytest.mark.parametrize(
    ("given", "missing"),
    [
        ("LLMGATE_WRITER_PASSWORD", "LLMGATE_READER_PASSWORD"),
        ("LLMGATE_READER_PASSWORD", "LLMGATE_WRITER_PASSWORD"),
    ],
)
def test_roles_script_fails_if_only_one_password(tmp_path: Path, given: str, missing: str) -> None:
    code, output, sql = _run_roles_script(tmp_path, **{given: "pw-only"})
    assert code != 0
    assert missing in output
    assert "CREATE ROLE" not in sql
    assert "pw-only" not in output


def test_env_example_declares_role_passwords_empty() -> None:
    lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    for var in ("LLMGATE_WRITER_PASSWORD", "LLMGATE_READER_PASSWORD"):
        assert f"{var}=" in lines, f"Falta '{var}=' vacío en .env.example"


def test_makefile_defines_migrate_target() -> None:
    content = (ROOT / "Makefile").read_text(encoding="utf-8")
    assert re.search(r"^migrate\s*:", content, re.MULTILINE), "Falta target migrate en Makefile"


def test_smoke_script_runs_migrate_and_smoke_db() -> None:
    smoke_sh = (ROOT / "scripts" / "smoke.sh").read_text(encoding="utf-8")
    assert "migrate" in smoke_sh, "smoke.sh debe ejecutar el servicio migrate"
    assert "smoke_db.py" in smoke_sh, "smoke.sh debe ejecutar scripts/smoke_db.py"
    assert (ROOT / "scripts" / "smoke_db.py").is_file(), "Falta scripts/smoke_db.py"


def test_smoke_ports_do_not_clash_with_local_stack() -> None:
    """El smoke debe poder correr con el entorno local levantado."""
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    local_ports = {
        match.group(1)
        for service in compose["services"].values()
        # Solo se excluye lo exclusivo del smoke; Phoenix también se usa en local.
        if service.get("profiles") != ["smoke"]
        for port in service.get("ports", [])
        if (match := re.search(r":-(\d+)\}", str(port)))
    }
    smoke_sh = (ROOT / "scripts" / "smoke.sh").read_text(encoding="utf-8")
    smoke_ports = re.findall(r'^\w+_PORT="\$\{\w+_PORT:-(\d+)\}"', smoke_sh, re.MULTILINE)

    assert "6006" in local_ports
    assert len(smoke_ports) == 6
    assert len(set(smoke_ports)) == 6
    assert not local_ports & set(smoke_ports), "el smoke comparte puerto con el entorno local"
