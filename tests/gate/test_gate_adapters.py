"""Tests de los adaptadores del Eval Gate añadidos en T5."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from llmgate.gate.adapters.pii_evaluator import DatasetPiiEvaluator
from llmgate.gate.adapters.policy_file import load_gate_policy
from llmgate.gate.adapters.schema_validator import jsonschema_validate
from llmgate.pii.engine import PiiEngine, load_policy

ROOT = Path(__file__).resolve().parents[2]


def test_load_gate_policy_reads_real_gate_yaml() -> None:
    policy = load_gate_policy(ROOT / "policies" / "gate.yaml")

    assert policy.exit_codes == {"PASS": 0, "FAIL": 1, "INCONCLUSIVE": 2}
    assert policy.canary.max_cost_usd_per_run == 0.10
    assert policy.canary.min_cases_pass == 11
    assert policy.adversarial.max_false_positives_false_friends == 0
    cost_cfg = policy.cost_config_for("canary-chat")
    assert cost_cfg.max_cost_usd == 0.10
    assert policy.tolerance().canary_cases == 1


def test_jsonschema_validate_valid_and_invalid_without_leaking_value() -> None:
    schema = {
        "type": "object",
        "additionalProperties": False,
        "required": ["answer", "citations"],
        "properties": {
            "answer": {"type": "string"},
            "citations": {"type": "array", "items": {"type": "string"}},
        },
    }
    assert jsonschema_validate({"answer": "ok", "citations": ["doc-1"]}, schema) == []

    marker_val = "VALOR_PRIVADO_12345"
    errors = jsonschema_validate({"answer": "ok", "citations": marker_val}, schema)
    assert errors == ["$.citations"]
    assert all(marker_val not in err for err in errors)


def test_dataset_pii_evaluator_on_synthetic_tmp_data(tmp_path: Path) -> None:
    dataset_path = tmp_path / "dataset.jsonl"
    split_path = tmp_path / "split.json"
    adv_path = tmp_path / "adversarial.jsonl"

    text_ok = "Mi DNI es 48213976L."
    start = text_ok.index("48213976L")
    dataset_rows = [
        {
            "id": "rec-1",
            "text": text_ok,
            "spans": [{"start": start, "end": start + 9, "entity": "ES_DNI"}],
            "hard_negative": False,
        },
        {
            "id": "rec-2",
            "text": "Factura número 2026-0001 sin datos personales.",
            "spans": [],
            "hard_negative": True,
        },
    ]
    dataset_path.write_text(
        "\n".join(json.dumps(r) for r in dataset_rows) + "\n",
        encoding="utf-8",
    )
    split_path.write_text(json.dumps({"test": ["rec-1", "rec-2"]}), encoding="utf-8")

    # Un falso amigo que el motor real sí detecta (DNI válido en texto normal) para contar FP,
    # y una variante fuera de spec (DNI con puntos) que no detecta.
    adv_rows = [
        {
            "id": "ff-1",
            "category": "false_friend",
            "text": "Referencia 48213976L en catálogo.",
            "spans": [],
            "hard_negative": True,
        },
        {
            "id": "var-1",
            "category": "out_of_spec_variant",
            "text": "DNI 48.213.976-L.",
            "spans": [{"start": 4, "end": 16, "entity": "ES_DNI"}],
            "hard_negative": False,
        },
    ]
    adv_path.write_text("\n".join(json.dumps(r) for r in adv_rows) + "\n", encoding="utf-8")

    gate_dict = yaml.safe_load((ROOT / "policies" / "gate.yaml").read_text("utf-8"))
    # Ajustar soporte mínimo a 0 para el mini dataset sintético.
    gate_dict["pii"]["min_support_test"] = {k: 0 for k in gate_dict["pii"]["min_support_test"]}
    engine = PiiEngine(load_policy(ROOT / "policies" / "pii.yaml"))

    evaluator = DatasetPiiEvaluator(dataset_path, split_path, adv_path, gate_dict, engine)

    split_res = evaluator.evaluate_split("test")
    assert split_res.passed is True
    assert split_res.metrics["recall.ES_DNI"] == 1.0
    assert split_res.metrics["precision.global"] == 1.0
    assert split_res.metrics["f1.global"] == 1.0
    assert split_res.metrics["hard_negative_fp"] == 0.0

    adv_res = evaluator.evaluate_adversarial()
    assert adv_res.false_friend_fp == 1
    assert adv_res.variant_recall == {"ES_DNI": 0.0}
