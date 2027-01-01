"""Huecos del filtro de PII: datos partidos, `block` frente a solapes y claves que colisionan."""

from __future__ import annotations

import contextlib
import json
import re
import time
from pathlib import Path
from typing import Any

import pytest

from llmgate.pii.audit import hash_value
from llmgate.pii.engine import DetectedSpan, EntityPolicy, PiiEngine, load_policy
from llmgate.pii.guardrail import BLOCK_ERROR_CODE, PiiBlockedError, redact_request

ROOT = Path(__file__).resolve().parents[2]
SALT = "unit-test-salt-value"
SPLITS = {
    "ES_DNI": ("48213", "976L"),
    "ES_NIE": ("Y4829", "173S"),
    "ES_IBAN": ("ES91210004184", "50200051332"),
    "ES_CIF": ("A5881", "8501"),
    "ES_PHONE": ("+34 612 3", "98 457"),
    "EMAIL_ADDRESS": ("cliente.4821", "@example.com"),
}


@pytest.fixture(scope="module")
def engine() -> PiiEngine:
    return PiiEngine(load_policy(ROOT / "policies" / "pii.yaml"))


@pytest.fixture(scope="module")
def block_email_engine() -> PiiEngine:
    policy = load_policy(ROOT / "policies" / "pii.yaml")
    email = EntityPolicy(action="block", score_threshold=0.5, placeholder="<EMAIL_ADDRESS>")
    return PiiEngine(
        policy.model_copy(update={"entities": {**policy.entities, "EMAIL_ADDRESS": email}})
    )


def _parts(*texts: str) -> dict[str, Any]:
    content = [{"type": "text", "text": text} for text in texts]
    return {"model": "mock-chat", "messages": [{"role": "user", "content": content}]}


def _texts(engine: PiiEngine, *texts: str) -> list[str]:
    outcome = redact_request(_parts(*texts), "completion", engine, SALT)
    return [part["text"] for part in outcome.data["messages"][0]["content"]]


@pytest.mark.parametrize("entity", SPLITS)
def test_entity_split_between_parts_is_rejected(engine: PiiEngine, entity: str) -> None:
    left, right = SPLITS[entity]
    assert [s.entity for s in engine.analyze(f"Dato: {left}{right} fin")] == [entity]
    with pytest.raises(PiiBlockedError) as exc:
        redact_request(_parts(f"Dato: {left}", f"{right} fin"), "completion", engine, SALT)
    assert (exc.value.code, exc.value.entities) == (BLOCK_ERROR_CODE, (entity,))
    event = exc.value.event
    assert event is not None
    assert (event.action, event.counts) == ("block", {entity: 1})
    assert event.value_hashes == (hash_value(left + right, SALT),)


def test_entity_split_across_three_parts_is_rejected(engine: PiiEngine) -> None:
    with pytest.raises(PiiBlockedError):
        redact_request(_parts("DNI 482", "139", "76L"), "completion", engine, SALT)


@pytest.mark.parametrize(
    "parts",
    [
        ("+34 612 34 56 00", "34699888777"),
        ("Mi movil es 612 34 56 78", "9012345"),
        ("Mi movil es 612 634 656", " 67 68 69"),
        ("X0000006-Y", "4829173S"),
    ],
)
def test_a_part_that_looks_complete_does_not_hide_a_split_entity(
    engine: PiiEngine, parts: tuple[str, ...]
) -> None:
    with pytest.raises(PiiBlockedError):
        redact_request(_parts(*parts), "completion", engine, SALT)


@pytest.mark.parametrize(
    "parts",
    [
        ("DNI", "48213", "976L"),
        ("cliente.4821", "@example.com", "123"),
        ("a@b.es", "juan", "@example.com"),
        ("DNI 48213", "", "976L"),
    ],
)
def test_split_entity_glued_to_other_parts_is_rejected(
    engine: PiiEngine, parts: tuple[str, ...]
) -> None:
    with pytest.raises(PiiBlockedError):
        redact_request(_parts(*parts), "completion", engine, SALT)


def test_normal_parts_are_untouched(engine: PiiEngine) -> None:
    assert _texts(engine, "Pedido 4821", "3976 unidades") == ["Pedido 4821", "3976 unidades"]


@pytest.mark.parametrize(
    ("parts", "expected"),
    [
        (("DNI 48213976L", " y ya está"), ["DNI <ES_DNI>", " y ya está"]),
        (("Hola ", "48213976L"), ["Hola ", "<ES_DNI>"]),
        (
            ("Escribe a", "ana@example.com", "por favor"),
            ["Escribe a", "<EMAIL_ADDRESS>", "por favor"],
        ),
        # Pegados, los dos textos forman otro email más largo: el dato completo ya estaba en uno.
        (("Escribe a ana@example.com", "Gracias"), ["Escribe a <EMAIL_ADDRESS>", "Gracias"]),
    ],
)
def test_complete_entity_inside_a_part_is_masked_not_rejected(
    engine: PiiEngine, parts: tuple[str, ...], expected: list[str]
) -> None:
    assert _texts(engine, *parts) == expected


def test_phone_with_its_context_in_another_part_is_masked(engine: PiiEngine) -> None:
    assert _texts(engine, "Mi móvil es ", "612345678") == ["Mi móvil es ", "<ES_PHONE>"]
    assert _texts(engine, "Mi movil", "612345678") == ["Mi movil", "<ES_PHONE>"]
    assert _texts(engine, "Mi movil es 612345678", "699888777") == [
        "Mi movil es <ES_PHONE>",
        "<ES_PHONE>",
    ]


def test_known_limit_half_an_email_that_is_already_valid(engine: PiiEngine) -> None:
    # Límite aceptado en ADR-006, C.1: no se distingue de «Hola» + «ana@example.com».
    assert _texts(engine, "juan.garcia.", "a@example.com") == ["juan.garcia.", "<EMAIL_ADDRESS>"]


@pytest.mark.parametrize(
    "parts", [("ana.48213976L", "@example.com"), ("a@example.com y b@exam", "ple.com")]
)
def test_split_email_next_to_another_entity_is_rejected(
    engine: PiiEngine, parts: tuple[str, ...]
) -> None:
    with pytest.raises(PiiBlockedError):
        redact_request(_parts(*parts), "completion", engine, SALT)


def test_guardrail_blocks_an_overlapped_entity(block_email_engine: PiiEngine) -> None:
    data = _parts("ana.48213976L@example.com")
    with pytest.raises(PiiBlockedError) as exc:
        redact_request(data, "completion", block_email_engine, SALT)
    assert exc.value.entities == ("EMAIL_ADDRESS",)


def test_guardrail_masks_the_whole_overlap(engine: PiiEngine) -> None:
    assert _texts(engine, "Escribe a ana.48213976L@example.com hoy") == ["Escribe a <ES_DNI> hoy"]


def test_block_wins_over_an_overlapping_mask(block_email_engine: PiiEngine) -> None:
    result = block_email_engine.redact("ana.48213976L@example.com")
    assert (result.action, result.text) == ("block", None)


def test_masking_overlaps_leaves_no_fragment_visible(engine: PiiEngine) -> None:
    result = engine.redact("Escribe a ana.48213976L@example.com hoy")
    assert result.action == "mask"
    assert result.text is not None
    assert "ana" not in result.text
    assert "example.com" not in result.text
    assert result.text.startswith("Escribe a <")
    assert result.text.endswith("> hoy")


def _tool_call(arguments: str) -> dict[str, Any]:
    call = {"id": "c1", "type": "function", "function": {"name": "f", "arguments": arguments}}
    return {"model": "mock-chat", "messages": [{"role": "assistant", "tool_calls": [call]}]}


COLLIDING = {"uno@example.com": 1, "dos@example.com": 2}


@pytest.mark.parametrize(
    "request_data",
    [
        _tool_call(json.dumps(COLLIDING)),
        {**_parts("hola"), "tools": [{"type": "function", "x": COLLIDING}]},
        {**_parts("hola"), "tool_choice": {"type": "function", "x": COLLIDING}},
        {**_parts("hola"), "response_format": {"type": "json_schema", "x": COLLIDING}},
        {**_parts("hola"), "metadata": COLLIDING},
        {**_parts("hola"), "metadata": {"requester_metadata": COLLIDING}},
        _tool_call(json.dumps({"<EMAIL_ADDRESS>": 1, "dos@example.com": 2})),
    ],
    ids=[
        "arguments",
        "tools",
        "tool_choice",
        "response_format",
        "metadata",
        "requester_metadata",
        "placeholder-literal",
    ],
)
def test_colliding_keys_are_rejected(engine: PiiEngine, request_data: dict[str, Any]) -> None:
    with pytest.raises(PiiBlockedError):
        redact_request(request_data, "completion", engine, SALT)


def test_single_masked_key_still_passes(engine: PiiEngine) -> None:
    data = _tool_call(json.dumps({"uno@example.com": 1, "otra": 2}))
    outcome = redact_request(data, "completion", engine, SALT)
    call = outcome.data["messages"][0]["tool_calls"][0]
    assert json.loads(call["function"]["arguments"]) == {"<EMAIL_ADDRESS>": 1, "otra": 2}


@pytest.mark.parametrize("entity", SPLITS)
def test_every_two_part_split_is_rejected(engine: PiiEngine, entity: str) -> None:
    value = "".join(SPLITS[entity])
    for cut in range(1, len(value)):
        left, right = f"Dato: {value[:cut]}", f"{value[cut:]} fin"
        try:
            redact_request(_parts(left, right), "completion", engine, SALT)
        except PiiBlockedError as exc:
            assert (exc.code, exc.entities) == (BLOCK_ERROR_CODE, (entity,)), cut
            continue
        # Única salida admitida (ADR-006, C.1): una mitad del email ya era un email válido.
        assert entity == "EMAIL_ADDRESS", cut
        assert any(engine.analyze(half) for half in (left, right)), cut


class _RecordingEngine(PiiEngine):
    """Motor real que apunta cada texto analizado."""

    def __init__(self, inner: PiiEngine) -> None:
        self.__dict__.update(inner.__dict__)
        self.analyzed: list[str] = []

    def candidates(self, text: str) -> list[DetectedSpan]:
        self.analyzed.append(text)
        return super().candidates(text)


@pytest.mark.parametrize(
    ("interiors", "joined"),
    [((320,), True), ((321,), False), ((160, 160), True), ((160, 161), False)],
)
def test_run_is_skipped_only_above_320_interior_characters(
    engine: PiiEngine, interiors: tuple[int, ...], joined: bool
) -> None:
    middle = ["x" * length for length in interiors]
    run = ["1234567", *middle, "7654321"]
    parts = [*run, "fin"]  # la parte extra evita que el tramo sea el `content` entero
    spy = _RecordingEngine(engine)
    redact_request(_parts(*parts), "completion", spy, SALT)
    assert ("".join(run) in spy.analyzed) is joined
    assert (" ".join(run) in spy.analyzed) is joined
    # El `content` completo se analiza siempre.
    assert "".join(parts) in spy.analyzed


# IBAN en trozos, pegado a otros textos: solo se ve en el tramo exacto, no en el `content` entero.
IBAN_PIECES = ("ES91", "2100", "0418", "4502", "0005", "1332")


def test_a_value_split_in_six_parts_is_rejected(engine: PiiEngine) -> None:
    with pytest.raises(PiiBlockedError):
        redact_request(_parts("Hola", *IBAN_PIECES, "gracias"), "completion", engine, SALT)


def test_known_limit_a_value_split_in_seven_parts(engine: PiiEngine) -> None:
    # Límite aceptado en ADR-006, C.1: se unen como mucho 6 partes seguidas.
    pieces = (*IBAN_PIECES[:-1], "13", "32")
    assert _texts(engine, "Hola", *pieces, "gracias") == ["Hola", *pieces, "gracias"]
    # Sin textos pegados, el `content` completo sí lo ve.
    with pytest.raises(PiiBlockedError):
        redact_request(_parts(*pieces), "completion", engine, SALT)


def test_many_short_parts_cost_a_linear_number_of_analyses(engine: PiiEngine) -> None:
    spy = _RecordingEngine(engine)
    redact_request(_parts(*["4821"] * 40), "completion", spy, SALT)
    assert len(spy.analyzed) <= 40 * 2 * 5 + 2


def test_joined_text_that_cannot_contain_pii_is_not_analyzed(engine: PiiEngine) -> None:
    spy = _RecordingEngine(engine)
    redact_request(_parts("hola", "que tal"), "completion", spy, SALT)
    assert spy.analyzed == []


def _blocking(engine: PiiEngine, entity: str) -> PiiEngine:
    policy = engine.policy
    blocked = policy.entities[entity].model_copy(update={"action": "block"})
    return PiiEngine(policy.model_copy(update={"entities": {**policy.entities, entity: blocked}}))


def test_context_from_another_part_can_block(engine: PiiEngine) -> None:
    with pytest.raises(PiiBlockedError) as exc:
        redact_request(
            _parts("Mi movil", "612345678"), "completion", _blocking(engine, "ES_PHONE"), SALT
        )
    assert exc.value.entities == ("ES_PHONE",)
    assert exc.value.event is not None
    assert exc.value.event.counts == {"ES_PHONE": 1}
    assert exc.value.event.value_hashes == (hash_value("612345678", SALT),)


def test_context_from_another_part_joins_the_overlap(engine: PiiEngine) -> None:
    # El teléfono solo aparece con el contexto y queda dentro del email de la segunda parte.
    parts = ("Mi movil", "612345678@example.com")
    assert _texts(engine, *parts) == ["Mi movil", "<EMAIL_ADDRESS>"]
    with pytest.raises(PiiBlockedError) as exc:
        redact_request(_parts(*parts), "completion", _blocking(engine, "ES_PHONE"), SALT)
    event = exc.value.event
    assert event is not None
    assert event.counts == {"EMAIL_ADDRESS": 1, "ES_PHONE": 1}
    assert len(event.value_hashes) == 2


def test_audit_counts_a_losing_entity_only_when_it_blocks(
    engine: PiiEngine, block_email_engine: PiiEngine
) -> None:
    data = _parts("ana.48213976L@example.com")
    masked = redact_request(data, "completion", engine, SALT).event
    assert masked is not None
    assert masked.counts == {"ES_DNI": 1}
    assert masked.value_hashes == (hash_value("48213976L", SALT),)
    with pytest.raises(PiiBlockedError) as exc:
        redact_request(data, "completion", block_email_engine, SALT)
    assert exc.value.event is not None
    assert exc.value.event.counts == {"ES_DNI": 1, "EMAIL_ADDRESS": 1}
    assert set(exc.value.event.value_hashes) == {
        hash_value("48213976L", SALT),
        hash_value("ana.48213976L@example.com", SALT),
    }


@pytest.mark.parametrize(
    ("parts", "entity", "value"),
    [
        (("Hola", "48213", "976L", "adios"), "ES_DNI", "48213976L"),
        (("ES91210004184", "50200051332"), "ES_IBAN", "ES9121000418450200051332"),
        (("+34 612 3", "98 457", "gracias"), "ES_PHONE", "+34 612 398 457"),
    ],
)
def test_split_value_seen_in_several_runs_is_audited_once(
    engine: PiiEngine, parts: tuple[str, ...], entity: str, value: str
) -> None:
    with pytest.raises(PiiBlockedError) as exc:
        redact_request(_parts(*parts), "completion", engine, SALT)
    assert exc.value.event is not None
    assert exc.value.event.counts == {entity: 1}
    assert exc.value.event.value_hashes == (hash_value(value, SALT),)
    assert value not in str(exc.value)


@pytest.mark.parametrize(
    "parts",
    [("48213", "", "976L"), ("", "48213", "976L", "")],
)
def test_empty_parts_do_not_separate_a_split_value(
    engine: PiiEngine, parts: tuple[str, ...]
) -> None:
    with pytest.raises(PiiBlockedError):
        redact_request(_parts(*parts), "completion", engine, SALT)


def test_blank_parts_count_as_text(engine: PiiEngine) -> None:
    # La parte de espacios cuenta: separa las dos mitades y ya no forman un DNI.
    assert _texts(engine, "48213", "   ", "976L") == ["48213", "   ", "976L"]


def test_different_messages_are_not_joined(engine: PiiEngine) -> None:
    data = {
        "model": "mock-chat",
        "messages": [
            {"role": "user", "content": [{"type": "text", "text": "DNI 48213"}]},
            {"role": "user", "content": [{"type": "text", "text": "976L"}]},
        ],
    }
    assert redact_request(data, "completion", engine, SALT).data == data


@pytest.mark.parametrize("entity", SPLITS)
def test_losing_candidates_do_not_change_a_single_value(engine: PiiEngine, entity: str) -> None:
    value = "".join(SPLITS[entity])
    assert _texts(engine, f"Dato: {value} fin") == [f"Dato: <{entity}> fin"]


def test_a_split_phone_is_not_counted_again_by_its_context(engine: PiiEngine) -> None:
    # Con espacio cruza con el prefijo; sin él, la segunda parte ya es un teléfono por contexto.
    with pytest.raises(PiiBlockedError) as exc:
        redact_request(_parts("Mi móvil +34 ", "612345678"), "completion", engine, SALT)
    assert exc.value.event is not None
    assert exc.value.event.counts == {"ES_PHONE": 1}
    assert exc.value.event.value_hashes == (hash_value("+34 612345678", SALT),)


class _LinearEngine(PiiEngine):
    """Detector trivial de DNI: aísla el coste del código que combina los candidatos."""

    def __init__(self, inner: PiiEngine) -> None:
        self.__dict__.update(inner.__dict__)

    def candidates(self, text: str) -> list[DetectedSpan]:
        found = re.finditer(r"\b\d{8}L\b", text)
        return [DetectedSpan(m.start(), m.end(), "ES_DNI", 1.0) for m in found]


@pytest.mark.parametrize("parts", [(" 48213976L ",), (" 48213", "976L ")], ids=["whole", "split"])
def test_combining_candidates_is_not_quadratic(engine: PiiEngine, parts: tuple[str, ...]) -> None:
    linear = _LinearEngine(engine)

    def cost(pairs: int) -> float:
        data = _parts(*parts * pairs)
        start = time.process_time()
        with contextlib.suppress(PiiBlockedError):
            redact_request(data, "completion", linear, SALT)
        return time.process_time() - start

    # Con coste proporcional, 4 veces más partes cuestan unas 4 veces más; cuadrático, 16.
    assert min(cost(2000) for _ in range(2)) < 9 * min(cost(500) for _ in range(3))


def test_a_phone_that_only_touches_a_split_value_keeps_its_own_hash(engine: PiiEngine) -> None:
    # El partido «678 15 01 26» comparte solo «678» con el teléfono completo: se registran los dos.
    with pytest.raises(PiiBlockedError) as exc:
        redact_request(_parts("Tel.", "612 345 678", "15 01 26"), "completion", engine, SALT)
    assert exc.value.event is not None
    assert hash_value("612 345 678", SALT) in exc.value.event.value_hashes
