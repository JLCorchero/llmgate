"""Reconocedores Presidio para PII española y motor NLP mínimo (ADR-002, Decisión A y Anexo T0).

Cada entity de la política tiene su propio recognizer. DNI, NIE, IBAN y CIF validan
con checksum (`llmgate.pii.validators`) y, si pasan, Presidio fija score 1,0. El teléfono
tiene dos patterns (con y sin prefijo): sin prefijo el score base queda por debajo del
umbral y solo el contexto lo sube. El analizador solo conoce las seis entidades de
ADR-002: no carga los reconocedores predefinidos de Presidio.
"""

import spacy
from presidio_analyzer import (
    AnalyzerEngine,
    EntityRecognizer,
    LemmaContextAwareEnhancer,
    Pattern,
    PatternRecognizer,
    RecognizerRegistry,
)
from presidio_analyzer.nlp_engine import SpacyNlpEngine
from spacy.language import Language

from llmgate.pii import validators
from llmgate.pii.engine import PiiPolicy

# Expresiones regulares. Presidio las compila; cada patrón se compila por separado,
# así que los backreferences `\1` solo apuntan a grupos de su propio patrón.
DNI_REGEX = r"(?<![^\W_])[0-9]{8}[- ]?[A-Za-z](?![^\W_])"
NIE_REGEX = r"(?<![^\W_])[XYZxyz][0-9]{7}[- ]?[A-Za-z](?![^\W_])"
IBAN_REGEX = r"(?<![^\W_])ES(?:[0-9]{22}|[0-9]{2}(?: [0-9]{4}){5})(?![^\W_])"
CIF_REGEX = r"(?<![^\W_])[A-Za-z][0-9]{7}[0-9A-Ja-j](?![^\W_])"

# Prefijo internacional: +34, 0034 o (+34), con un espacio opcional.
PHONE_PREFIX_REGEX = r"(?:\+34|0034|\(\+34\)) ?"

# Número nacional de 9 dígitos, o agrupado 3-3-3 / 3-2-2-2 con un único separador.
PHONE_NATIONAL_REGEXES = (
    r"[6-9][0-9]{8}",
    r"[6-9][0-9]{2}([ .-])[0-9]{3}\1[0-9]{3}",
    r"[6-9][0-9]{2}([ .-])[0-9]{2}\1[0-9]{2}\1[0-9]{2}",
)

# Email sin consultar la Public Suffix List (tldextract la descarga de internet): basta un
# dominio con al menos un punto y un TLD alfabético; en un filtro de privacidad prima el recall.
EMAIL_REGEX = (
    r"(?<![\w.+%-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}(?![^\W_]|-)"
)
EMAIL_PATTERN_SCORE = 0.9

# Score de los patrones con checksum: la validación lo fija a 1,0 o lo descarta.
CHECKSUM_PATTERN_SCORE = 0.5


@Language.component("lower_lemma")
def _lower_lemma(doc):
    """Fija el lema de cada token a su forma en minúsculas (spacy.blank no tiene lematizador)."""
    for token in doc:
        token.lemma_ = token.lower_
    return doc


class _LightSpacyNlpEngine(SpacyNlpEngine):
    """Motor NLP sobre `spacy.blank("es")` con `lower_lemma`. No descarga ningún modelo."""

    def load(self) -> None:
        nlp = spacy.blank("es")
        nlp.add_pipe("lower_lemma")
        self.nlp = {"es": nlp}


class _ValidatedPatternRecognizer(PatternRecognizer):
    """PatternRecognizer cuya validación de checksum es una función pura de `validators`."""

    def __init__(self, validator, **kwargs) -> None:
        super().__init__(**kwargs)
        self._validator = validator

    def validate_result(self, pattern_text: str) -> bool | None:
        return self._validator(pattern_text)


def _validate_phone(text: str) -> bool | None:
    """Sin checksum: None conserva el score del patrón; False descarta (corporativos y ruido)."""
    return None if validators.is_valid_es_phone(text) else False


def build_nlp_engine() -> SpacyNlpEngine:
    """Motor NLP ligero: `spacy.blank("es")` con el componente `lower_lemma`, sin cargar modelos."""
    return _LightSpacyNlpEngine(models=[{"lang_code": "es", "model_name": "blank"}])


def _checksum_recognizer(entity: str, regex: str, validator, language: str):
    """Reconocedor de una entidad con checksum: el patrón exige límites de palabra."""
    return _ValidatedPatternRecognizer(
        validator=validator,
        supported_entity=entity,
        supported_language=language,
        patterns=[
            Pattern(name=f"{entity.lower()}_pattern", regex=regex, score=CHECKSUM_PATTERN_SCORE)
        ],
    )


def _phone_recognizer(policy: PiiPolicy) -> _ValidatedPatternRecognizer:
    """Teléfono: patrón sin prefijo (score bajo) y con prefijo (score alto), y contexto."""
    patterns = [
        Pattern(
            name=f"phone_without_prefix_{index}",
            regex=rf"(?<![^\W_+]){national}(?![^\W_])",
            score=policy.phone.base_score_without_prefix,
        )
        for index, national in enumerate(PHONE_NATIONAL_REGEXES)
    ]
    patterns += [
        Pattern(
            name=f"phone_with_prefix_{index}",
            regex=rf"(?<![^\W_+]){PHONE_PREFIX_REGEX}{national}(?![^\W_])",
            score=policy.phone.base_score_with_prefix,
        )
        for index, national in enumerate(PHONE_NATIONAL_REGEXES)
    ]
    return _ValidatedPatternRecognizer(
        validator=_validate_phone,
        supported_entity="ES_PHONE",
        supported_language=policy.language,
        patterns=patterns,
        context=list(policy.phone.context),
    )


def build_recognizers(policy: PiiPolicy) -> list[EntityRecognizer]:
    """Un reconocedor por entidad de ADR-002 (exactamente seis)."""
    language = policy.language
    return [
        _checksum_recognizer("ES_DNI", DNI_REGEX, validators.is_valid_dni, language),
        _checksum_recognizer("ES_NIE", NIE_REGEX, validators.is_valid_nie, language),
        _checksum_recognizer("ES_IBAN", IBAN_REGEX, validators.is_valid_es_iban, language),
        _checksum_recognizer("ES_CIF", CIF_REGEX, validators.is_valid_cif, language),
        _phone_recognizer(policy),
        PatternRecognizer(
            supported_entity="EMAIL_ADDRESS",
            supported_language=language,
            patterns=[Pattern(name="email_pattern", regex=EMAIL_REGEX, score=EMAIL_PATTERN_SCORE)],
        ),
    ]


def build_analyzer(policy: PiiPolicy) -> AnalyzerEngine:
    """Construye el analizador una vez: registro vacío, reconocedores propios y whole_word."""
    nlp_engine = build_nlp_engine()
    nlp_engine.load()
    registry = RecognizerRegistry(supported_languages=[policy.language])
    for recognizer in build_recognizers(policy):
        registry.add_recognizer(recognizer)
    return AnalyzerEngine(
        registry=registry,
        nlp_engine=nlp_engine,
        supported_languages=[policy.language],
        context_aware_enhancer=LemmaContextAwareEnhancer(context_matching_mode="whole_word"),
    )
