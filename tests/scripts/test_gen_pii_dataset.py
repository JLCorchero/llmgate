"""Tests del generador determinista del dataset PII (CA2.1 a CA2.4).

Fase 1 · T2 · ETAPA 1 · ROJO: los stubs devuelven valores neutros, por lo que
todos los tests de aceptación fallan por aserción (nunca por ImportError).
"""

import hashlib
import importlib.util
import json
import re
import sys
from collections import Counter
from pathlib import Path

from llmgate.pii.validators import (
    is_valid_cif,
    is_valid_dni,
    is_valid_es_iban,
    is_valid_es_phone,
    is_valid_nie,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "gen_pii_dataset.py"


def _load_gen_module():
    """Carga ``scripts/gen_pii_dataset.py`` mediante ``importlib.util``."""
    spec = importlib.util.spec_from_file_location("gen_pii_dataset", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


gen = _load_gen_module()

VALID_ENTITIES = frozenset({"ES_DNI", "ES_NIE", "ES_IBAN", "ES_CIF", "ES_PHONE", "EMAIL_ADDRESS"})
VALID_DOMAINS = frozenset({"banca", "marketing"})
RESERVED_EMAIL_DOMAINS = ("@example.com", "@example.es", "@ejemplo.test")

PHONE_PREFIX_RE = re.compile(r"^(?:\+34|0034|\(\+34\))")
PHONE_CONTEXT_RE = re.compile(
    r"(?:m[oó]vil|tel[eé]fono|tel\.?|llamar|llamada|contacto|whatsapp|tfno\.?)",
    re.IGNORECASE,
)

# Patrones amplios para detectar posible PII oculta en hard negatives.
CANDIDATE_DNI_RE = re.compile(r"\b[0-9]{8}[- ]?[A-Za-z]\b")
CANDIDATE_NIE_RE = re.compile(r"\b[XYZxyz][0-9]{7}[- ]?[A-Za-z]\b")
CANDIDATE_IBAN_RE = re.compile(r"\bES[0-9]{2}(?: ?[0-9]{4}){5}\b", re.IGNORECASE)
CANDIDATE_CIF_RE = re.compile(r"\b[A-Za-z][0-9]{7}[0-9A-Ja-j]\b")
CANDIDATE_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
CANDIDATE_PREFIXED_PHONE_RE = re.compile(r"(?:\+34|0034|\(\+34\)) ?[6-9][0-9 .-]{8,12}")

# Señuelos esperados en hard negatives según ADR-002.
HARD_NEGATIVE_DECOY_RE = re.compile(
    r"(?:"
    r"UE 2024/1689"
    r"|Reglamento \(UE\) 2016/679"
    r"|BOE-A-\d{4}-\d+"
    r"|CMP-\d{4}-\d{6}"
    r"|\b\d{9}\b"
    r"|\d{1,3}(?:\.\d{3})*,\d{2}\s*€"
    r"|\b\d{2}/\d{2}/\d{4}\b"
    r"|\b(?:DNI|IBAN)\b"
    r"|\b90[02][ .-]*\d{3}[ .-]*\d{3}\b"
    r")"
)


def _validate_entity_value(entity: str, value: str, full_text: str, start: int, end: int) -> None:
    """Comprueba que el valor extraído de un span cumple las reglas de su entidad."""
    if entity == "ES_DNI":
        assert is_valid_dni(value), f"DNI inválido en span: {value!r}"
    elif entity == "ES_NIE":
        assert is_valid_nie(value), f"NIE inválido en span: {value!r}"
    elif entity == "ES_IBAN":
        assert is_valid_es_iban(value), f"IBAN inválido en span: {value!r}"
    elif entity == "ES_CIF":
        assert is_valid_cif(value), f"CIF inválido en span: {value!r}"
    elif entity == "ES_PHONE":
        assert is_valid_es_phone(value), f"Teléfono inválido en span: {value!r}"
        has_prefix = PHONE_PREFIX_RE.match(value) is not None
        window = full_text[max(0, start - 60) : min(len(full_text), end + 30)]
        has_context = PHONE_CONTEXT_RE.search(window) is not None
        assert has_prefix or has_context, (
            f"Teléfono sin prefijo ni contexto: {value!r} en {window!r}"
        )
    elif entity == "EMAIL_ADDRESS":
        assert "@" in value and " " not in value, f"Email malformado: {value!r}"
        assert value.lower().endswith(RESERVED_EMAIL_DOMAINS), (
            f"Email fuera de dominios reservados: {value!r}"
        )


# ---------------------------------------------------------------------------
# CA2.1 · Tamaño, balance de dominios, hard negatives y validez de entidades
# ---------------------------------------------------------------------------


def test_generate_size_domains_and_hard_negatives() -> None:
    """Entre 80 y 100 registros, ids ``pii-NNN``, 50/50 por dominio y ≥ 25 % hard negatives."""
    records = gen.generate()
    assert 80 <= len(records) <= 100

    ids = [r.id for r in records]
    assert len(set(ids)) == len(records)
    for record_id in ids:
        assert re.fullmatch(r"pii-\d{3}", record_id), f"ID con formato inválido: {record_id!r}"

    domain_counts = Counter(r.domain for r in records)
    assert set(domain_counts.keys()) == VALID_DOMAINS
    for domain in VALID_DOMAINS:
        ratio = domain_counts[domain] / len(records)
        assert 0.40 <= ratio <= 0.60, f"Dominio {domain} desbalanceado: {ratio:.2%}"

    hard_negatives = [r for r in records if r.hard_negative]
    positives = [r for r in records if not r.hard_negative]
    assert len(hard_negatives) >= 0.25 * len(records)
    assert all(r.spans == () for r in hard_negatives)
    assert all(len(r.spans) >= 1 for r in positives)


def test_generate_all_spans_valid() -> None:
    """Todo span tiene entidad válida y supera la validación T1 o de formato reservado."""
    records = gen.generate()
    assert len(records) >= 80
    for r in records:
        for span in r.spans:
            assert span.entity in VALID_ENTITIES
            value = r.text[span.start : span.end]
            _validate_entity_value(span.entity, value, r.text, span.start, span.end)


# ---------------------------------------------------------------------------
# CA2.2 · Soporte mínimo en el split ``test``
# ---------------------------------------------------------------------------


def test_split_test_minimum_entity_support() -> None:
    """El split ``test`` alcanza ≥ 20 en DNI/NIE/IBAN y ≥ 10 en CIF/PHONE/EMAIL."""
    records = gen.generate()
    assert len(records) >= 80
    splits = gen.split(records)
    test_ids = set(splits["test"])

    counts: Counter[str] = Counter()
    for r in records:
        if r.id in test_ids:
            for span in r.spans:
                counts[span.entity] += 1

    for entity in ("ES_DNI", "ES_NIE", "ES_IBAN"):
        assert counts[entity] >= 20, f"Soporte insuficiente de {entity} en test: {counts[entity]}"
    for entity in ("ES_CIF", "ES_PHONE", "EMAIL_ADDRESS"):
        assert counts[entity] >= 10, f"Soporte insuficiente de {entity} en test: {counts[entity]}"


# ---------------------------------------------------------------------------
# CA2.3 · Integridad de offsets y hard negatives sin PII oculta
# ---------------------------------------------------------------------------


def test_span_offsets_ordered_non_overlapping_and_exact() -> None:
    """Offsets dentro de rango, ordenados, sin solapes y sin espacios ni puntuación extra."""
    records = gen.generate()
    assert len(records) >= 80
    for r in records:
        prev_end = 0
        for span in r.spans:
            assert 0 <= span.start < span.end <= len(r.text)
            assert span.start >= prev_end, f"Spans solapados o desordenados en {r.id}"
            value = r.text[span.start : span.end]
            assert value == value.strip(), f"Espacios extra en span {value!r} ({r.id})"
            assert value[-1] not in ".,;:)]", f"Puntuación final en span {value!r} ({r.id})"
            prev_end = span.end


def test_hard_negatives_have_decoys_and_no_hidden_pii() -> None:
    """Cada hard negative incluye al menos un señuelo y ninguna PII válida oculta."""
    records = gen.generate()
    hard_negatives = [r for r in records if r.hard_negative]
    assert len(hard_negatives) >= 20

    for r in hard_negatives:
        assert HARD_NEGATIVE_DECOY_RE.search(r.text) is not None, (
            f"Hard negative sin señuelo reconocido en {r.id}: {r.text!r}"
        )
        for match in CANDIDATE_DNI_RE.findall(r.text):
            assert not is_valid_dni(match), f"DNI válido oculto en {r.id}: {match!r}"
        for match in CANDIDATE_NIE_RE.findall(r.text):
            assert not is_valid_nie(match), f"NIE válido oculto en {r.id}: {match!r}"
        for match in CANDIDATE_IBAN_RE.findall(r.text):
            assert not is_valid_es_iban(match), f"IBAN válido oculto en {r.id}: {match!r}"
        for match in CANDIDATE_CIF_RE.findall(r.text):
            assert not is_valid_cif(match), f"CIF válido oculto en {r.id}: {match!r}"
        assert CANDIDATE_EMAIL_RE.search(r.text) is None, f"Email oculto en {r.id}: {r.text!r}"
        for match in CANDIDATE_PREFIXED_PHONE_RE.findall(r.text):
            assert not is_valid_es_phone(match), f"Teléfono con prefijo en {r.id}: {match!r}"


# ---------------------------------------------------------------------------
# CA2.4 · Split estratificado 40/60, reproducibilidad, JSONL y CLI
# ---------------------------------------------------------------------------


def test_split_stratified_ratios_and_disjoint() -> None:
    """Split 40/60 (±1), sin solapes, cubre todos los ids y estratificado por dominio y HN."""
    records = gen.generate()
    assert len(records) >= 80
    splits = gen.split(records)
    assert set(splits.keys()) == {"calibration", "test"}

    cal = splits["calibration"]
    test = splits["test"]
    assert cal == sorted(cal)
    assert test == sorted(test)
    assert set(cal).isdisjoint(set(test))
    assert set(cal) | set(test) == {r.id for r in records}

    expected_cal = round(0.4 * len(records))
    assert abs(len(cal) - expected_cal) <= 1

    by_id = {r.id: r for r in records}
    cal_strata = {(by_id[i].domain, by_id[i].hard_negative) for i in cal}
    test_strata = {(by_id[i].domain, by_id[i].hard_negative) for i in test}
    all_strata = {(r.domain, r.hard_negative) for r in records}
    assert cal_strata == all_strata
    assert test_strata == all_strata


def test_reproducibility_and_seed_sensitivity() -> None:
    """Misma semilla produce idéntico SHA-256; distinta semilla produce otro dataset."""
    records_a = gen.generate(gen.DEFAULT_SEED)
    records_b = gen.generate(gen.DEFAULT_SEED)
    assert len(records_a) >= 80
    assert records_a == records_b

    jsonl_a = gen.to_jsonl(records_a)
    jsonl_b = gen.to_jsonl(records_b)
    assert len(jsonl_a) > 0
    sha_a = hashlib.sha256(jsonl_a.encode("utf-8")).hexdigest()
    sha_b = hashlib.sha256(jsonl_b.encode("utf-8")).hexdigest()
    assert sha_a == sha_b

    assert gen.split(records_a, gen.DEFAULT_SEED) == gen.split(records_b, gen.DEFAULT_SEED)

    records_other = gen.generate(gen.DEFAULT_SEED + 1)
    assert records_other != records_a


def test_to_jsonl_format_sorted_keys_and_utf8() -> None:
    """Cada línea JSON tiene claves ordenadas y UTF-8 sin escapar."""
    sample = [
        gen.Record(
            id="pii-001",
            domain="banca",
            text="Importe de 1.234,56 € para verificación.",
            spans=(gen.Span(start=0, end=7, entity="ES_DNI"),),
            hard_negative=False,
        )
    ]
    output = gen.to_jsonl(sample)
    lines = output.splitlines()
    assert len(lines) == 1

    raw_line = lines[0]
    assert "€" in raw_line
    assert "verificación" in raw_line
    assert "\\u" not in raw_line

    parsed = json.loads(raw_line)
    assert list(parsed.keys()) == sorted(parsed.keys())
    assert parsed == {
        "domain": "banca",
        "hard_negative": False,
        "id": "pii-001",
        "spans": [{"end": 7, "entity": "ES_DNI", "start": 0}],
        "text": "Importe de 1.234,56 € para verificación.",
    }


def test_main_writes_dataset_and_split_files(tmp_path: Path) -> None:
    """``main`` escribe ``dataset.jsonl`` y ``split.json`` coherentes y devuelve 0."""
    rc = gen.main(["--out", str(tmp_path), "--seed", str(gen.DEFAULT_SEED)])
    assert rc == 0

    dataset_path = tmp_path / "dataset.jsonl"
    split_path = tmp_path / "split.json"
    assert dataset_path.exists()
    assert split_path.exists()

    expected_records = gen.generate(gen.DEFAULT_SEED)
    expected_jsonl = gen.to_jsonl(expected_records)
    assert dataset_path.read_text(encoding="utf-8") == expected_jsonl

    split_data = json.loads(split_path.read_text(encoding="utf-8"))
    expected_split = gen.split(expected_records, gen.DEFAULT_SEED)
    assert split_data == {"seed": gen.DEFAULT_SEED, **expected_split}


# ---------------------------------------------------------------------------
# CA2.3 (añadido en revisión) · Ninguna PII sin etiquetar en ningún registro
# ---------------------------------------------------------------------------

# Número nacional de 9 dígitos (con separadores admitidos) y prefijo opcional.
CANDIDATE_PHONE_RE = re.compile(
    r"(?:(?:\+34|0034|\(\+34\)) ?)?\b[6-9][0-9]{2}(?:[ .-]?[0-9]{2,3}){2,3}\b"
)

_CANDIDATES = (
    ("ES_DNI", CANDIDATE_DNI_RE, is_valid_dni),
    ("ES_NIE", CANDIDATE_NIE_RE, is_valid_nie),
    ("ES_IBAN", CANDIDATE_IBAN_RE, is_valid_es_iban),
    ("ES_CIF", CANDIDATE_CIF_RE, is_valid_cif),
)


def test_no_unlabeled_valid_identifiers_in_any_record() -> None:
    """Todo DNI/NIE/IBAN/CIF válido o email del texto coincide con un span de su entidad.

    Una PII real sin etiquetar contaría como falso positivo del detector y falsearía
    la precisión medida.
    """
    records = gen.generate()
    assert len(records) >= 80
    for r in records:
        labeled = {(s.start, s.end, s.entity) for s in r.spans}
        for entity, pattern, validator in _CANDIDATES:
            for match in pattern.finditer(r.text):
                if validator(match.group(0)):
                    assert (match.start(), match.end(), entity) in labeled, (
                        f"{entity} válido sin etiquetar en {r.id}: {match.group(0)!r}"
                    )
        for match in CANDIDATE_EMAIL_RE.finditer(r.text):
            assert (match.start(), match.end(), "EMAIL_ADDRESS") in labeled, (
                f"Email sin etiquetar en {r.id}: {match.group(0)!r}"
            )


def test_phones_with_prefix_or_context_are_always_labeled() -> None:
    """Un teléfono válido con prefijo o con palabra de contexto cercana es siempre un span.

    Cubre también los hard negatives: un señuelo de 9 dígitos que empiece por 6-9 solo
    es admisible si no lleva prefijo ni contexto telefónico cerca.
    """
    records = gen.generate()
    assert len(records) >= 80
    for r in records:
        labeled = {(s.start, s.end) for s in r.spans if s.entity == "ES_PHONE"}
        for match in CANDIDATE_PHONE_RE.finditer(r.text):
            value = match.group(0)
            if not is_valid_es_phone(value):
                continue
            window = r.text[max(0, match.start() - 60) : match.end() + 30]
            if PHONE_PREFIX_RE.match(value) or PHONE_CONTEXT_RE.search(window):
                assert (match.start(), match.end()) in labeled, (
                    f"Teléfono detectable sin etiquetar en {r.id}: {value!r}"
                )
