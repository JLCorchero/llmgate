"""Tests de los reconocedores Presidio y del motor NLP (ADR-002, CA3.1, CA3.2 y Anexo T0).

Fase 1 · T3 · ETAPA 1 · ROJO: los stubs de `recognizers.py` devuelven neutros, así que
estos tests fallan por aserción. Se prueba el contrato de cada reconocedor directamente
(score base, validación, descarte) sin pasar por el motor, que se prueba en `test_engine.py`.
"""

from pathlib import Path

import pytest
from presidio_analyzer import EntityRecognizer
from presidio_analyzer.nlp_engine import SpacyNlpEngine

from llmgate.pii.engine import ENTITIES, PiiPolicy, load_policy
from llmgate.pii.recognizers import build_analyzer, build_nlp_engine, build_recognizers

ROOT = Path(__file__).resolve().parents[2]
POLICY_PATH = ROOT / "policies" / "pii.yaml"


@pytest.fixture(scope="module")
def policy() -> PiiPolicy:
    return load_policy(POLICY_PATH)


@pytest.fixture(scope="module")
def por_entidad(policy: PiiPolicy) -> dict:
    """Reconocedor indexado por la entidad que soporta (un reconocedor por entidad)."""
    reconocedores = build_recognizers(policy)
    return {r.supported_entities[0]: r for r in reconocedores}


def _reconocedor(por_entidad: dict, entidad: str) -> EntityRecognizer:
    """Devuelve el reconocedor de una entidad comprobando antes que existe (aserción)."""
    assert entidad in por_entidad, f"falta el reconocedor de {entidad}"
    return por_entidad[entidad]


# ---------------------------------------------------------------------------
# Motor NLP (Anexo T0): lemas en blanco sin el componente lower_lemma
# ---------------------------------------------------------------------------


def test_motor_nlp_es_es_un_spacy_nlp_engine() -> None:
    motor = build_nlp_engine()
    assert isinstance(motor, SpacyNlpEngine)


def test_componente_lower_lemma_fija_el_lema_en_minusculas() -> None:
    motor = build_nlp_engine()
    assert isinstance(motor, SpacyNlpEngine)
    motor.load()
    nlp = motor.nlp["es"]
    assert "lower_lemma" in nlp.pipe_names
    # Sin el componente, spacy.blank("es") deja lemma_ vacío y el contexto no funciona.
    assert [token.lemma_ for token in nlp("Móvil TEL")] == ["móvil", "tel"]


# ---------------------------------------------------------------------------
# Composición de reconocedores y analizador
# ---------------------------------------------------------------------------


def test_build_recognizers_cubre_exactamente_las_seis_entidades(policy: PiiPolicy) -> None:
    reconocedores = build_recognizers(policy)
    soportadas = sorted(e for r in reconocedores for e in r.supported_entities)
    assert soportadas == sorted(ENTITIES)
    assert all(r.supported_language == "es" for r in reconocedores)


def test_build_analyzer_usa_contexto_por_palabra_completa(policy: PiiPolicy) -> None:
    analizador = build_analyzer(policy)
    assert analizador is not None
    assert analizador.context_aware_enhancer.context_matching_mode == "whole_word"
    assert "es" in analizador.supported_languages


# ---------------------------------------------------------------------------
# Validación con checksum (CA3.1): score 1,0 o descarte
# ---------------------------------------------------------------------------


def test_dni_valido_sube_el_score_a_uno(por_entidad: dict) -> None:
    resultados = _reconocedor(por_entidad, "ES_DNI").analyze("Mi DNI es 12345678Z.", ["ES_DNI"])
    assert [(r.start, r.end, r.score) for r in resultados] == [(10, 19, 1.0)]


def test_dni_con_letra_erronea_se_descarta(por_entidad: dict) -> None:
    assert _reconocedor(por_entidad, "ES_DNI").analyze("Mi DNI es 12345678A.", ["ES_DNI"]) == []


def test_iban_valido_en_grupos_de_cuatro_sube_el_score_a_uno(por_entidad: dict) -> None:
    texto = "ES91 2100 0418 4502 0005 1332"
    resultados = _reconocedor(por_entidad, "ES_IBAN").analyze(texto, ["ES_IBAN"])
    assert [(r.start, r.end, r.score) for r in resultados] == [(0, len(texto), 1.0)]


def test_iban_con_control_invalido_se_descarta(por_entidad: dict) -> None:
    assert (
        _reconocedor(por_entidad, "ES_IBAN").analyze("ES9221000418450200051332", ["ES_IBAN"]) == []
    )


# ---------------------------------------------------------------------------
# Teléfono (ADR-002): score base sin prefijo, score con prefijo, corporativos
# ---------------------------------------------------------------------------


def test_telefono_sin_prefijo_conserva_el_score_base_de_0_3(por_entidad: dict) -> None:
    resultados = _reconocedor(por_entidad, "ES_PHONE").analyze("612345678", ["ES_PHONE"])
    assert [(r.start, r.end, r.score) for r in resultados] == [(0, 9, 0.3)]


def test_telefono_con_prefijo_cubre_prefijo_y_numero_con_score_0_6(por_entidad: dict) -> None:
    texto = "+34 612 345 678"
    resultados = _reconocedor(por_entidad, "ES_PHONE").analyze(texto, ["ES_PHONE"])
    mejor = max(resultados, key=lambda r: r.score)
    assert (mejor.start, mejor.end, mejor.score) == (0, len(texto), 0.6)


def test_telefono_corporativo_900_se_descarta(por_entidad: dict) -> None:
    assert _reconocedor(por_entidad, "ES_PHONE").analyze("900 123 456", ["ES_PHONE"]) == []


# ---------------------------------------------------------------------------
# Email (reconocedor propio por regex, sin red)
# ---------------------------------------------------------------------------


def test_reconocedor_de_email_detecta_la_direccion_en_es(por_entidad: dict) -> None:
    reconocedor = _reconocedor(por_entidad, "EMAIL_ADDRESS")
    assert reconocedor.supported_language == "es"
    resultados = reconocedor.analyze("Escribe a cliente.1234@example.com.", ["EMAIL_ADDRESS"])
    assert [(r.start, r.end) for r in resultados] == [(10, 34)]


def test_el_analizador_solo_soporta_las_seis_entidades_propias(policy: PiiPolicy) -> None:
    """Sin reconocedores predefinidos de Presidio (ES_NIF, URL, DATE_TIME...) que ensucien
    las métricas: el analizador soporta exactamente las entidades de ADR-002."""
    analizador = build_analyzer(policy)
    assert analizador is not None
    assert sorted(analizador.get_supported_entities(language="es")) == sorted(ENTITIES)


# ---------------------------------------------------------------------------
# T1c · Fronteras Unicode: `_` es separador, letras y dígitos no (ADR-002, anexo)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("entidad", "texto", "inicio", "fin"),
    [
        ("ES_DNI", "nota_12345678Z", 5, 14),
        ("ES_DNI", "_12345678Z_", 1, 10),
        ("ES_DNI", "12345678Z_cliente", 0, 9),
        ("ES_NIE", "nie_X1234567L", 4, 13),
        ("ES_IBAN", "cliente_ES9121000418450200051332", 8, 32),
        ("ES_CIF", "cif_B12345674", 4, 13),
        ("ES_CIF", "B12345674_2026", 0, 9),
    ],
    ids=[
        "dni_tras_guion_bajo",
        "dni_entre_guiones_bajos",
        "dni_antes_de_guion_bajo",
        "nie_tras_guion_bajo",
        "iban_tras_guion_bajo",
        "cif_tras_guion_bajo",
        "cif_antes_de_guion_bajo",
    ],
)
def test_checksum_acepta_guion_bajo_como_frontera(
    por_entidad: dict, entidad: str, texto: str, inicio: int, fin: int
) -> None:
    resultados = _reconocedor(por_entidad, entidad).analyze(texto, [entidad])
    assert [(r.start, r.end, r.score) for r in resultados] == [(inicio, fin, 1.0)]


@pytest.mark.parametrize(
    ("entidad", "texto"),
    [
        ("ES_DNI", "ref12345678Z"),
        ("ES_DNI", "12345678Zñ"),
        ("ES_DNI", "á12345678Z"),
        ("ES_NIE", "REFX1234567L"),
        ("ES_CIF", "PREFIXB12345674"),
        ("ES_IBAN", "NOTES9121000418450200051332"),
    ],
    ids=[
        "dni_pegado_a_letra",
        "dni_seguido_de_enye",
        "dni_precedido_de_a_con_tilde",
        "nie_pegado_a_letras",
        "cif_pegado_a_letras",
        "iban_pegado_a_letras",
    ],
)
def test_checksum_no_relaja_letras_ni_digitos_contiguos(
    por_entidad: dict, entidad: str, texto: str
) -> None:
    assert _reconocedor(por_entidad, entidad).analyze(texto, [entidad]) == []


def test_telefono_con_prefijo_acepta_guion_bajo_como_frontera(por_entidad: dict) -> None:
    texto = "tel_+34612345678"
    resultados = _reconocedor(por_entidad, "ES_PHONE").analyze(texto, ["ES_PHONE"])
    mejor = max(resultados, key=lambda r: r.score)
    assert (mejor.start, mejor.end, mejor.score) == (4, len(texto), 0.6)


def test_email_acepta_guion_bajo_tras_el_dominio(por_entidad: dict) -> None:
    texto = "ana@example.com_extra"
    resultados = _reconocedor(por_entidad, "EMAIL_ADDRESS").analyze(texto, ["EMAIL_ADDRESS"])
    assert [(r.start, r.end) for r in resultados] == [(0, 15)]


def test_email_no_acepta_guion_tras_el_dominio(por_entidad: dict) -> None:
    texto = "ana@example.com-extra"
    assert _reconocedor(por_entidad, "EMAIL_ADDRESS").analyze(texto, ["EMAIL_ADDRESS"]) == []
