"""Fuentes del servidor MCP: export validado y PostgreSQL sin pool (Fase 4 · T1). En rojo."""

from contextlib import contextmanager
from pathlib import Path

import pytest
from sqlalchemy.pool import NullPool

from llmgate.mcp.sources import (
    MAX_EXPORT_BYTES,
    InvalidExport,
    build_mcp_engine,
    load_export_file,
    postgres_loader,
)
from llmgate.readmodels.application.export import build_export
from tests.mcp.fixtures import NOW, make_store

SENTINEL = "centinela-ruta-9b1c"


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / SENTINEL / "export.json"
    path.parent.mkdir()
    path.write_text(text, encoding="utf-8")
    return path


def _export_json() -> str:
    return build_export(make_store(), now=NOW).model_dump_json()


def test_valid_export_round_trips(tmp_path) -> None:
    path = _write(tmp_path, _export_json())
    assert load_export_file(path) == build_export(make_store(), now=NOW)


def test_max_size_is_five_mebibytes() -> None:
    assert MAX_EXPORT_BYTES == 5 * 1024 * 1024


def test_size_limit_is_inclusive(tmp_path) -> None:
    text = _export_json()
    path = _write(tmp_path, text)
    size = path.stat().st_size
    assert load_export_file(path, max_bytes=size).generated_at == NOW
    with pytest.raises(InvalidExport) as error:
        load_export_file(path, max_bytes=size - 1)
    assert SENTINEL not in str(error.value)


@pytest.mark.parametrize(
    "text",
    [
        "{no es json",
        '{"schema_version": "1.0"}',
        _export_json().replace('"schema_version":"1.0"', '"schema_version":"1.0","x":1'),
        _export_json().replace('"schema_version":"1.0"', '"schema_version":"2.0"'),
    ],
)
def test_invalid_exports_raise_without_path_or_content(tmp_path, text) -> None:
    with pytest.raises(InvalidExport) as error:
        load_export_file(_write(tmp_path, text))
    assert SENTINEL not in str(error.value)
    assert error.value.__cause__ is None
    assert error.value.__suppress_context__ is True


def test_missing_file_raises_without_path(tmp_path) -> None:
    with pytest.raises(InvalidExport) as error:
        load_export_file(tmp_path / SENTINEL / "no-existe.json")
    assert SENTINEL not in str(error.value)


def test_engine_is_reader_without_pool_and_hides_the_password() -> None:
    engine = build_mcp_engine(host="postgres", password=SENTINEL)
    assert isinstance(engine.pool, NullPool)
    assert engine.url.username == "llmgate_reader"
    assert engine.url.database == "llmgate"
    assert SENTINEL not in repr(engine.url) + str(engine.url)
    assert engine.hide_parameters is True


class _CountingStore:
    """Envuelve el almacén en memoria y cuenta las instantáneas abiertas."""

    def __init__(self) -> None:
        self.inner = make_store()
        self.snapshots = 0

    @contextmanager
    def snapshot(self):
        self.snapshots += 1
        with self.inner.snapshot() as store:
            yield store

    def __getattr__(self, name):
        raise AssertionError(f"lectura fuera de la instantánea: {name}")


def test_each_load_reads_inside_one_snapshot_with_the_clock() -> None:
    store = _CountingStore()
    load = postgres_loader(store, clock=lambda: NOW)
    assert load() == build_export(make_store(), now=NOW)
    assert load().generated_at == NOW
    assert store.snapshots == 2
