"""Renderizado del informe del Eval Gate a Markdown y HTML (T6).

Solo stdlib. La entrada es un `GateReport`, que no contiene texto libre del modelo ni del prompt.
Todo valor dinámico se escapa: Markdown (`_md`) y HTML (`html.escape`, `quote=True`).
"""

from __future__ import annotations

import html
from dataclasses import dataclass

from llmgate.gate.domain.report import AdversarialSummary, CanarySummary, Comparison, GateReport
from llmgate.gate.domain.verdict import Verdict

MARKER = "<!-- llmgate-eval-gate -->"

_EMOJI = {Verdict.PASS: "✅", Verdict.FAIL: "❌", Verdict.INCONCLUSIVE: "⚠️"}
_NO_VALUE = "—"
_CSS = (
    "body{font-family:system-ui,sans-serif;margin:2rem;color:#1f2933}"
    "table{border-collapse:collapse;margin:.5rem 0}"
    "th,td{border:1px solid #cbd2d9;padding:.3rem .6rem;text-align:left}"
    "th{background:#f0f4f8}"
)


@dataclass(frozen=True)
class _Heading:
    level: int
    text: str


@dataclass(frozen=True)
class _Para:
    text: str


@dataclass(frozen=True)
class _List:
    items: tuple[str, ...]


@dataclass(frozen=True)
class _Table:
    headers: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]


_Block = _Heading | _Para | _List | _Table


def _num(value: float, decimals: int) -> str:
    rounded = round(value, decimals) + 0.0  # + 0.0 evita "-0,000"
    return f"{rounded:.{decimals}f}".replace(".", ",")


def _delta(value: float) -> str:
    rounded = round(value, 3) + 0.0
    sign = "+" if rounded >= 0 else "\u2212"
    return f"{sign}{abs(rounded):.3f}".replace(".", ",") + " pp"


def _join(items: list[str]) -> str:
    return ", ".join(items) if items else "ninguno"


def _pii_block(report: GateReport) -> list[_Block]:
    blocks: list[_Block] = [_Heading(3, "PII en test")]
    if not report.pii_metrics:
        return [*blocks, _Para("sin métricas PII: el split test no se evaluó")]
    comparison = report.comparison
    show_delta = comparison is not None and not comparison.absolute_only
    headers = ("Métrica", "Valor", "Δ frente a main") if show_delta else ("Métrica", "Valor")
    deltas = comparison.metric_deltas if show_delta and comparison is not None else {}
    rows: list[tuple[str, ...]] = []
    for name in sorted(report.pii_metrics):
        row: tuple[str, ...] = (name, _num(report.pii_metrics[name], 3))
        if show_delta:
            row = (*row, _delta(deltas[name]) if name in deltas else _NO_VALUE)
        rows.append(row)
    return [*blocks, _Table(headers, tuple(rows))]


def _adversarial_block(adv: AdversarialSummary) -> list[_Block]:
    blocks: list[_Block] = [
        _Heading(3, "Adversarial"),
        _Para(
            f"Falsos amigos con FP: {adv.false_friend_fp}. Bloquea el gate si supera "
            "el umbral de policies/gate.yaml."
        ),
    ]
    if adv.variant_recall:
        rows = tuple((name, _num(value, 3)) for name, value in sorted(adv.variant_recall.items()))
        blocks.append(_Para("Recall por entidad, informativo: no bloquea el gate."))
        blocks.append(_Table(("Entidad o variante", "Recall (informativo)"), rows))
    return blocks


def _state(passed: bool, status: str) -> str:
    return f"{'pasa' if passed else 'falla'} ({status})"


def _canary_block(canary: CanarySummary, worst_case_usd: float) -> list[_Block]:
    blocks: list[_Block] = [
        _Heading(3, "Canary"),
        _Para(f"Casos que pasan: {canary.passed_count} de {len(canary.results)}."),
    ]
    if canary.results:
        rows = tuple(
            (
                result.case_id,
                _state(result.passed, result.status),
                ", ".join(result.failed_assertions) or _NO_VALUE,
            )
            for result in canary.results
        )
        blocks.append(_Table(("Caso", "Estado", "Aserciones fallidas"), rows))
    critical = [
        f"{result.case_id} ({', '.join(result.critical_failures)})"
        for result in canary.results
        if result.critical_failures
    ]
    if critical:
        blocks.append(
            _Para(f"Fallos críticos, suspenden el gate por sí solos: {'; '.join(critical)}.")
        )
    blocks.append(
        _Para(
            f"Coste: {_num(canary.charged_usd, 6)} USD cargados frente a "
            f"{_num(worst_case_usd, 6)} USD en el peor caso reservado."
        )
    )
    if canary.aborted_reason is not None:
        blocks.append(_Para(f"Motivo de corte: {canary.aborted_reason}."))
    return blocks


def _comparison_block(comparison: Comparison) -> list[_Block]:
    blocks: list[_Block] = [_Heading(3, "Comparación con main")]
    if comparison.absolute_only:
        return [*blocks, _Para("sin línea base: solo umbrales absolutos")]
    return [
        *blocks,
        _Para(f"Casos que empiezan a fallar: {_join(comparison.newly_failing_cases)}."),
        _Para(f"Regresiones de métricas: {_join(comparison.metric_regressions)}."),
        _Para(f"Dentro de tolerancia: {'sí' if comparison.within_tolerance else 'no'}."),
    ]


def _blocks(report: GateReport) -> list[_Block]:
    verdict = report.verdict
    blocks: list[_Block] = [
        _Heading(
            2,
            f"Eval Gate de LLMGate: {_EMOJI[verdict]} {verdict.value} · "
            f"código de salida {report.exit_code}",
        ),
        _Heading(3, "Gate determinista"),
    ]
    if report.deterministic_failures:
        blocks.append(_List(tuple(report.deterministic_failures)))
    else:
        blocks.append(_Para("sin fallos"))
    blocks.extend(_pii_block(report))
    if report.adversarial is not None:
        blocks.extend(_adversarial_block(report.adversarial))
    if report.canary is not None:
        blocks.extend(_canary_block(report.canary, report.cost_worst_case_usd))
    if report.comparison is not None:
        blocks.extend(_comparison_block(report.comparison))
    if report.reasons:
        blocks.append(_Heading(3, "Motivos"))
        blocks.append(_List(tuple(report.reasons)))
    blocks.append(_Heading(3, "Versiones de prompts"))
    if report.prompt_versions:
        versions = tuple(sorted(report.prompt_versions.items()))
        blocks.append(_Table(("Prompt", "Versión"), versions))
    else:
        blocks.append(_Para("sin prompts"))
    return blocks


def _md(text: object) -> str:
    """Escapa un valor para Markdown: también neutraliza `|`, comillas invertidas y saltos."""
    escaped = html.escape(str(text), quote=True)
    return (
        escaped.replace("|", "&#124;").replace("`", "&#96;").replace("\r", " ").replace("\n", " ")
    )


def _md_block(block: _Block) -> str:
    if isinstance(block, _Heading):
        return f"{'#' * block.level} {_md(block.text)}"
    if isinstance(block, _Para):
        return _md(block.text)
    if isinstance(block, _List):
        return "\n".join(f"- {_md(item)}" for item in block.items)
    header = "| " + " | ".join(_md(h) for h in block.headers) + " |"
    separator = "|" + "---|" * len(block.headers)
    body = ["| " + " | ".join(_md(c) for c in row) + " |" for row in block.rows]
    return "\n".join([header, separator, *body])


def _h(text: object) -> str:
    return html.escape(str(text), quote=True)


def _html_block(block: _Block) -> str:
    if isinstance(block, _Heading):
        return f"<h{block.level}>{_h(block.text)}</h{block.level}>"
    if isinstance(block, _Para):
        return f"<p>{_h(block.text)}</p>"
    if isinstance(block, _List):
        items = "".join(f"<li>{_h(item)}</li>" for item in block.items)
        return f"<ul>{items}</ul>"
    head = "".join(f"<th>{_h(h)}</th>" for h in block.headers)
    rows = "".join(
        "<tr>" + "".join(f"<td>{_h(c)}</td>" for c in row) + "</tr>" for row in block.rows
    )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table>"


def render_markdown(report: GateReport) -> str:
    """Comentario Markdown del PR. Empieza por `MARKER` para actualizarlo de forma idempotente."""
    parts = [MARKER, *(_md_block(block) for block in _blocks(report))]
    return "\n\n".join(parts) + "\n"


def render_html(report: GateReport) -> str:
    """Informe HTML5 autocontenido: sin JS, sin recursos externos y con CSS inline mínimo."""
    body = "\n".join(_html_block(block) for block in _blocks(report))
    return (
        '<!DOCTYPE html>\n<html lang="es">\n<head>\n<meta charset="utf-8">\n'
        f"<title>Eval Gate de LLMGate</title>\n<style>{_CSS}</style>\n</head>\n"
        f"<body>\n{body}\n</body>\n</html>\n"
    )
