"""Tests del motor de PII: análisis, solapes, política y aplicación (ADR-002, CA3.1 a CA3.5).

Fase 1 · T3 · ETAPA 1 · ROJO: los stubs de `engine.py` devuelven neutros (`[]`, `allow`
con el texto intacto), así que estos tests fallan por aserción. El motor se construye una
sola vez por módulo mediante el fixture `motor`.
"""

from pathlib import Path

import pytest

from llmgate.pii import recognizers
from llmgate.pii.engine import (
    ENTITIES,
    DetectedSpan,
    EntityPolicy,
    PiiEngine,
    PiiPolicy,
    load_policy,
)

ROOT = Path(__file__).resolve().parents[2]
POLICY_PATH = ROOT / "policies" / "pii.yaml"

# Anclas válidas según los validadores de T1 (checksum correcto).
DNI = "12345678Z"
NIE = "X1234567L"
IBAN = "ES91 2100 0418 4502 0005 1332"
CIF = "B12345674"
EMAIL = "cliente.1234@example.com"
TELEFONO = "612345678"


# ---------------------------------------------------------------------------
# Fixtures y utilidades
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def policy() -> PiiPolicy:
    return load_policy(POLICY_PATH)


@pytest.fixture(scope="module")
def motor(policy: PiiPolicy) -> PiiEngine:
    """Motor único del módulo: el analizador de Presidio se construye una sola vez."""
    return PiiEngine(policy)


@pytest.fixture(scope="module")
def motor_bloquea_iban(policy: PiiPolicy) -> PiiEngine:
    """Misma política, pero ES_IBAN con acción `block` (CA3.4)."""
    return PiiEngine(_con_accion(policy, "ES_IBAN", "block"))


def _con_accion(policy: PiiPolicy, entidad: str, accion: str) -> PiiPolicy:
    """Copia la política cambiando solo la acción de una entidad."""
    entidades = {
        **policy.entities,
        entidad: EntityPolicy(action=accion, score_threshold=0.5, placeholder=f"<{entidad}>"),
    }
    return policy.model_copy(update={"entities": entidades})


def _span(texto: str, valor: str, entidad: str) -> tuple[str, int, int]:
    """Tupla (entidad, inicio, fin) del `valor` tal como aparece en `texto`."""
    inicio = texto.index(valor)
    return (entidad, inicio, inicio + len(valor))


def _tuplas(spans: list[DetectedSpan]) -> list[tuple[str, int, int]]:
    return [(s.entity, s.start, s.end) for s in spans]


# ---------------------------------------------------------------------------
# Política: carga del YAML versionado (ADR-002)
# ---------------------------------------------------------------------------


def test_load_policy_carga_las_seis_entidades_con_placeholder_del_nombre(
    policy: PiiPolicy,
) -> None:
    assert sorted(policy.entities) == sorted(ENTITIES)
    for entidad in ENTITIES:
        assert policy.entities[entidad].placeholder == f"<{entidad}>"
        assert policy.entities[entidad].score_threshold == 0.5


# ---------------------------------------------------------------------------
# CA3.1 · Detección de cada entidad con un ejemplo válido
# ---------------------------------------------------------------------------

EJEMPLOS_VALIDOS = [
    (f"Titular con DNI {DNI} en el expediente.", "ES_DNI", DNI),
    (f"El NIE del solicitante es {NIE}.", "ES_NIE", NIE),
    (f"Domiciliar en {IBAN} este mes.", "ES_IBAN", IBAN),
    (f"Factura emitida por {CIF} este mes.", "ES_CIF", CIF),
    (f"Escribe a {EMAIL} para dudas.", "EMAIL_ADDRESS", EMAIL),
]


@pytest.mark.parametrize(
    ("texto", "entidad", "valor"),
    EJEMPLOS_VALIDOS,
    ids=["dni", "nie", "iban", "cif", "email"],
)
def test_detecta_cada_entidad_con_su_ejemplo_valido(
    motor: PiiEngine, texto: str, entidad: str, valor: str
) -> None:
    assert _tuplas(motor.analyze(texto)) == [_span(texto, valor, entidad)]


@pytest.mark.parametrize(
    ("texto", "entidad", "valor"),
    [ejemplo for ejemplo in EJEMPLOS_VALIDOS if ejemplo[1] != "EMAIL_ADDRESS"],
    ids=["dni", "nie", "iban", "cif"],
)
def test_entidades_con_checksum_tienen_score_uno(
    motor: PiiEngine, texto: str, entidad: str, valor: str
) -> None:
    spans = motor.analyze(texto)
    assert [s.score for s in spans] == [1.0]


@pytest.mark.parametrize(
    "texto",
    [
        "Mi DNI es 12345678A.",
        "Cuenta ES9221000418450200051332 para pagos.",
        "Proveedor con CIF B12345675 registrado.",
    ],
    ids=["dni_letra_erronea", "iban_control_erroneo", "cif_control_erroneo"],
)
def test_candidato_con_checksum_invalido_no_se_detecta(motor: PiiEngine, texto: str) -> None:
    assert motor.analyze(texto) == []


# ---------------------------------------------------------------------------
# CA3.2 · Teléfono: contexto y prefijo (solo ES_PHONE depende del contexto)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("texto", "valor"),
    [
        ("Mi móvil es 612345678", "612345678"),
        ("llamar al 612 345 678", "612 345 678"),
        ("WhatsApp 605112550", "605112550"),
        ("y tel. 612345678", "612345678"),
    ],
    ids=["movil", "llamar", "whatsapp", "tel_abreviado"],
)
def test_telefono_con_palabra_de_contexto_se_detecta(
    motor: PiiEngine, texto: str, valor: str
) -> None:
    assert _tuplas(motor.analyze(texto)) == [_span(texto, valor, "ES_PHONE")]


def test_telefono_sin_contexto_ni_prefijo_no_se_detecta(motor: PiiEngine) -> None:
    assert motor.analyze("Pedido 612345678 enviado") == []


def test_telefono_con_prefijo_se_detecta_sin_contexto(motor: PiiEngine) -> None:
    texto = "+34 612 345 678"
    assert _tuplas(motor.analyze(texto)) == [("ES_PHONE", 0, len(texto))]


def test_contexto_por_palabra_completa_no_casa_con_hotel(motor: PiiEngine) -> None:
    # "hotel" contiene "tel": con whole_word no es contexto.
    assert motor.analyze("hotel 612345678") == []


def test_telefono_corporativo_no_se_detecta_aunque_haya_contexto(motor: PiiEngine) -> None:
    assert motor.analyze("móvil 900123456") == []


def test_dni_invalido_junto_a_contexto_no_se_detecta(motor: PiiEngine) -> None:
    assert motor.analyze("Mi DNI es 12345678A") == []


def test_umbral_por_entidad_descarta_el_teléfono_con_prefijo(
    policy: PiiPolicy, motor: PiiEngine
) -> None:
    # Control positivo: con el umbral de 0,5 el prefijo sí se detecta (score 0,6).
    assert len(motor.analyze("+34 612 345 678")) == 1
    # Con prefijo el score es 0,6: un umbral de 0,7 para ES_PHONE lo descarta.
    motor_exigente = PiiEngine(
        policy.model_copy(
            update={
                "entities": {
                    **policy.entities,
                    "ES_PHONE": EntityPolicy(
                        action="mask", score_threshold=0.7, placeholder="<ES_PHONE>"
                    ),
                }
            }
        )
    )
    assert motor_exigente.analyze("+34 612 345 678") == []


# ---------------------------------------------------------------------------
# CA3.3 · Determinismo, orden de salida y solapes
# ---------------------------------------------------------------------------


def test_analyze_devuelve_spans_ordenados_por_inicio_fin_y_entidad(motor: PiiEngine) -> None:
    texto = f"Titular {DNI}, IBAN {IBAN}, tel. {TELEFONO}."
    spans = motor.analyze(texto)
    assert _tuplas(spans) == [
        _span(texto, DNI, "ES_DNI"),
        _span(texto, IBAN, "ES_IBAN"),
        _span(texto, TELEFONO, "ES_PHONE"),
    ]
    assert spans == sorted(spans)


def test_iban_no_se_parte_en_otras_entidades(motor: PiiEngine) -> None:
    texto = f"IBAN {IBAN}"
    assert _tuplas(motor.analyze(texto)) == [_span(texto, IBAN, "ES_IBAN")]


def test_dos_llamadas_identicas_dan_el_mismo_resultado(motor: PiiEngine) -> None:
    texto = f"DNI {DNI} y móvil {TELEFONO}"
    primera = motor.analyze(texto)
    segunda = motor.analyze(texto)
    assert primera == segunda
    assert _tuplas(primera) == [
        _span(texto, DNI, "ES_DNI"),
        _span(texto, TELEFONO, "ES_PHONE"),
    ]


def test_el_analizador_se_construye_una_sola_vez(
    policy: PiiPolicy, monkeypatch: pytest.MonkeyPatch
) -> None:
    llamadas: list[PiiPolicy] = []
    original = recognizers.build_analyzer

    def contador(politica: PiiPolicy):
        llamadas.append(politica)
        return original(politica)

    monkeypatch.setattr(recognizers, "build_analyzer", contador)
    motor_nuevo = PiiEngine(policy)
    assert len(llamadas) == 1
    motor_nuevo.analyze(f"DNI {DNI}")
    motor_nuevo.analyze(f"DNI {DNI}")
    assert len(llamadas) == 1


# ---------------------------------------------------------------------------
# CA3.4 · Aplicación de la política: enmascarado, bloqueo, recuentos y offsets
# ---------------------------------------------------------------------------


def test_varias_entidades_se_enmascaran_con_offsets_correctos(motor: PiiEngine) -> None:
    texto = f"Titular {DNI}, IBAN {IBAN}, mail {EMAIL}."
    resultado = motor.redact(texto)
    assert resultado.action == "mask"
    assert resultado.text == "Titular <ES_DNI>, IBAN <ES_IBAN>, mail <EMAIL_ADDRESS>."
    assert resultado.counts == {"ES_DNI": 1, "ES_IBAN": 1, "EMAIL_ADDRESS": 1}


def test_dos_ocurrencias_de_la_misma_entidad_se_sustituyen_ambas(motor: PiiEngine) -> None:
    texto = "DNI 12345678Z y 87654321X"
    spans = motor.analyze(texto)
    resultado = motor.apply_policy(texto, spans)
    assert resultado.text == "DNI <ES_DNI> y <ES_DNI>"
    assert resultado.counts == {"ES_DNI": 2}


def test_bloqueo_de_iban_con_dni_y_iban_devuelve_block_sin_texto(
    motor_bloquea_iban: PiiEngine,
) -> None:
    texto = f"DNI {DNI}, cuenta {IBAN}."
    resultado = motor_bloquea_iban.redact(texto)
    assert resultado.action == "block"
    assert resultado.text is None
    assert DNI not in (resultado.text or "")
    assert IBAN not in (resultado.text or "")


def test_block_es_por_entidad_y_sin_ella_solo_hay_mascara(
    motor_bloquea_iban: PiiEngine,
) -> None:
    resultado = motor_bloquea_iban.redact(f"Titular {DNI} sin cuenta.")
    assert resultado.action == "mask"
    assert resultado.text == "Titular <ES_DNI> sin cuenta."


def test_valor_original_nunca_aparece_en_el_texto_resultante(motor: PiiEngine) -> None:
    texto = f"DNI {DNI}, NIE {NIE}, CIF {CIF}, mail {EMAIL}, tel. {TELEFONO}."
    resultado = motor.redact(texto)
    assert resultado.action == "mask"
    for valor in (DNI, NIE, CIF, EMAIL, TELEFONO):
        assert valor not in (resultado.text or "")


def test_texto_sin_pii_pasa_intacto_con_allow(motor: PiiEngine) -> None:
    texto = "Reunión mañana a las 10:00 en la sala 3."
    resultado = motor.redact(texto)
    assert resultado.action == "allow"
    assert resultado.text == texto
    assert resultado.counts == {}


def test_apply_policy_sin_spans_devuelve_allow_con_texto_intacto(motor: PiiEngine) -> None:
    texto = "Pedido enviado ayer."
    resultado = motor.apply_policy(texto, [])
    assert (resultado.action, resultado.text, resultado.counts) == ("allow", texto, {})


# ---------------------------------------------------------------------------
# CA3.5 · Límites de palabra y hard negatives (0 detecciones)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "texto",
    [
        "REFX1234567L",
        "UE 2024/1689",
        "Reglamento (UE) 2016/679",
        "CMP-2024-000123",
        "1.234,56 €",
        "BOE-A-2024-12345",
        "referencia de artículo 669042735",
    ],
    ids=[
        "ref_con_nie",
        "ue_2024_1689",
        "reglamento_ue",
        "cmp_id",
        "importe",
        "boe_id",
        "sku_nueve_digitos",
    ],
)
def test_hard_negatives_no_producen_detecciones(motor: PiiEngine, texto: str) -> None:
    assert motor.analyze(texto) == []


def test_entidades_ajenas_a_la_politica_no_se_detectan(motor: PiiEngine) -> None:
    # URL, fecha e IP los detectarían reconocedores predefinidos de Presidio, no los nuestros.
    texto = "Visita https://example.com el 12/03/2025 desde 192.168.1.10."
    assert motor.analyze(texto) == []


def test_solape_con_contexto_gana_el_telefono_con_prefijo_completo(motor: PiiEngine) -> None:
    # Con contexto pasan el umbral dos candidatos solapados: el número con prefijo (mayor
    # score) y el número nacional interior. Debe ganar el de mayor score, que lo cubre entero.
    texto = "móvil +34 612 345 678"
    assert _tuplas(motor.analyze(texto)) == [("ES_PHONE", texto.index("+34"), len(texto))]


def test_regla_de_solapes_del_adr_entre_entidades_distintas() -> None:
    # Presidio ya deduplica solapes de una misma entidad; entre entidades distintas decide
    # nuestra regla (-score, -longitud, inicio, fin, entidad) de ADR-002.
    from llmgate.pii.engine import _resolve_overlaps

    alto = DetectedSpan(start=0, end=9, entity="ES_PHONE", score=0.95)
    bajo_largo = DetectedSpan(start=0, end=12, entity="ES_CIF", score=0.6)
    assert _resolve_overlaps([bajo_largo, alto]) == [alto]

    largo = DetectedSpan(start=0, end=12, entity="ES_CIF", score=1.0)
    corto = DetectedSpan(start=3, end=9, entity="ES_PHONE", score=1.0)
    assert _resolve_overlaps([corto, largo]) == [largo]

    empate_a = DetectedSpan(start=0, end=9, entity="ES_DNI", score=1.0)
    empate_b = DetectedSpan(start=0, end=9, entity="ES_NIE", score=1.0)
    assert _resolve_overlaps([empate_b, empate_a]) == [empate_a]

    contiguo = DetectedSpan(start=9, end=15, entity="ES_PHONE", score=0.6)
    assert _resolve_overlaps([contiguo, empate_a]) == [empate_a, contiguo]


# ---------------------------------------------------------------------------
# Regresión: email sin lista de sufijos públicos (0 red) y con dominios reservados
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "email",
    [
        "usuario.8711@ejemplo.test",
        "soporte@intranet.empresa.local",
        "ana_b+avisos@servicio.internal",
        "cliente.1234@example.es",
    ],
)
def test_email_con_cualquier_dominio_con_punto_se_detecta(motor: PiiEngine, email: str) -> None:
    texto = f"Escribe a {email}."
    assert _tuplas(motor.analyze(texto)) == [_span(texto, email, "EMAIL_ADDRESS")]


@pytest.mark.parametrize(
    "texto",
    ["Usuario root@localhost sin dominio.", "Síguenos en @llmgate_es.", "Ratio 3@ 5 en tabla."],
)
def test_cadenas_con_arroba_que_no_son_email_no_se_detectan(motor: PiiEngine, texto: str) -> None:
    assert motor.analyze(texto) == []


def test_email_no_consulta_la_lista_de_sufijos_publicos(
    monkeypatch: pytest.MonkeyPatch, policy: PiiPolicy
) -> None:
    """tldextract descarga la Public Suffix List de internet: el motor no debe depender de ella."""
    import tldextract

    def _prohibido(*_args, **_kwargs):
        raise AssertionError("el reconocedor de email no debe usar tldextract (red)")

    monkeypatch.setattr(tldextract, "extract", _prohibido)
    monkeypatch.setattr(tldextract.TLDExtract, "__call__", _prohibido)
    texto = f"Escribe a {EMAIL}."
    assert _tuplas(PiiEngine(policy).analyze(texto)) == [_span(texto, EMAIL, "EMAIL_ADDRESS")]


# ---------------------------------------------------------------------------
# Ronda 2 de auditoría (P1) · CIF con letra de control en minúscula
# ---------------------------------------------------------------------------


def test_audit_r2_cif_con_control_en_minuscula_se_detecta(motor: PiiEngine) -> None:
    texto = "CIF p0012345e"
    assert _tuplas(motor.analyze(texto)) == [_span(texto, "p0012345e", "ES_CIF")]
