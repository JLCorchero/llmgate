"""Adaptador `PiiEvaluator` sobre `llmgate.pii.metrics` y datasets JSONL (T5)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from llmgate.gate.ports import AdversarialResult, PiiEvalResult
from llmgate.pii.metrics import SpanKey, evaluate, score_records


class DatasetPiiEvaluator:
    """Implementa `PiiEvaluator` sobre los ficheros de evaluación PII."""

    def __init__(
        self,
        dataset: Path,
        split_file: Path,
        adversarial: Path,
        gate_yaml_dict: Mapping[str, Any],
        engine: Any,
    ) -> None:
        self._dataset = dataset
        self._split_file = split_file
        self._adversarial = adversarial
        self._gate_yaml = dict(gate_yaml_dict)
        self._engine = engine

    def evaluate_split(self, split: str) -> PiiEvalResult:
        """Evalúa un split (`calibration` o `test`) con `score_records` y `evaluate`."""
        split_info = json.loads(self._split_file.read_text(encoding="utf-8"))
        wanted_ids = set(split_info[split])
        items: list[tuple[list[SpanKey], list[SpanKey], bool]] = []
        for line in self._dataset.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            record = json.loads(line)
            if record["id"] not in wanted_ids:
                continue
            predicted: list[SpanKey] = [
                (span.start, span.end, span.entity) for span in self._engine.analyze(record["text"])
            ]
            gold: list[SpanKey] = [
                (span["start"], span["end"], span["entity"]) for span in record["spans"]
            ]
            items.append((gold, predicted, bool(record["hard_negative"])))

        report = score_records(items)
        verdict = evaluate(report, self._gate_yaml, split)

        metrics: dict[str, float] = {}
        for entity, entity_metrics in report.per_entity.items():
            metrics[f"recall.{entity}"] = entity_metrics.recall
            metrics[f"precision.{entity}"] = entity_metrics.precision
        metrics["precision.global"] = report.precision
        metrics["recall.global"] = report.recall
        metrics["f1.global"] = report.f1
        metrics["hard_negative_fp"] = float(report.hard_negative_fp)

        return PiiEvalResult(passed=verdict.passed, failures=verdict.failures, metrics=metrics)

    def evaluate_adversarial(self) -> AdversarialResult:
        """Cuenta FP en `false_friend` y calcula recall informativo en `out_of_spec_variant`."""
        false_friend_fp = 0
        variant_items: list[tuple[list[SpanKey], list[SpanKey], bool]] = []

        for line in self._adversarial.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            category = row["category"]
            if category == "false_friend":
                false_friend_fp += len(self._engine.analyze(row["text"]))
            elif category == "out_of_spec_variant":
                predicted: list[SpanKey] = [
                    (span.start, span.end, span.entity)
                    for span in self._engine.analyze(row["text"])
                ]
                gold: list[SpanKey] = [
                    (span["start"], span["end"], span["entity"]) for span in row["spans"]
                ]
                variant_items.append((gold, predicted, False))

        if variant_items:
            var_report = score_records(variant_items)
            variant_recall = {
                entity: m.recall for entity, m in var_report.per_entity.items() if m.support > 0
            }
        else:
            variant_recall = {}

        return AdversarialResult(false_friend_fp=false_friend_fp, variant_recall=variant_recall)
