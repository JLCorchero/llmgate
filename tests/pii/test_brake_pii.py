"""Huecos del filtro de PII: datos partidos, `block` frente a solapes y claves que colisionan."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from llmgate.pii.audit import hash_value
from llmgate.pii.engine import EntityPolicy, PiiEngine, load_policy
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
