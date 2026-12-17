"""Reconocedores Presidio para PII española y motor NLP mínimo (ADR-002, Decisión A y Anexo T0).

Fase 1 · T3 · ETAPA 1 · ROJO: stubs con las firmas finales. Devuelven neutros
(`None`, `[]`) y los tests de `tests/pii/test_recognizers.py` fallan por aserción.
"""

from presidio_analyzer import AnalyzerEngine, EntityRecognizer
from presidio_analyzer.nlp_engine import SpacyNlpEngine

from llmgate.pii.engine import PiiPolicy


def build_nlp_engine() -> SpacyNlpEngine:
    """Stub: devuelve None. La versión final es spacy.blank("es") + componente lower_lemma."""
    return None  # type: ignore[return-value]


def build_recognizers(policy: PiiPolicy) -> list[EntityRecognizer]:
    """Stub: sin reconocedores."""
    return []


def build_analyzer(policy: PiiPolicy) -> AnalyzerEngine:
    """Stub: sin analizador. La versión final lo construye una vez con whole_word."""
    return None  # type: ignore[return-value]
