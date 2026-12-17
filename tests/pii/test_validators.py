"""Tests de los validadores de PII española (CA1.1 a CA1.7).

Fase 1 · T1 · ETAPA 1 · ROJO: los stubs devuelven valores neutros, así que los tests
de aceptación fallan por aserción. Los tests de rechazo pueden pasar en verde ya.

Los oráculos de las propiedades (`dni_control`, `cif_digit_control`, etc.) son funciones
independientes escritas aquí para generar identificadores válidos; no importan nada del
módulo bajo prueba.
"""

import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

from llmgate.pii.validators import (
    is_valid_cif,
    is_valid_dni,
    is_valid_es_iban,
    is_valid_es_phone,
    is_valid_nie,
    normalize_es_phone,
)

# ---------------------------------------------------------------------------
# Oráculos independientes (solo para generar casos en las propiedades)
# ---------------------------------------------------------------------------

DNI_LETTERS = "TRWAGMYFPDXBNJZSQVHLCKE"
CIF_LETTER_ORGS = "NPQRSW"
CIF_DIGIT_ORGS = "ABEH"
CIF_BOTH_ORGS = "CDFGJUV"
CIF_ORGS = CIF_LETTER_ORGS + CIF_DIGIT_ORGS + CIF_BOTH_ORGS
CIF_CONTROL_LETTERS = "JABCDEFGHI"
CIF_CONTROL_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
PHONE_CORPORATE_PREFIXES = ("800", "900", "901", "902", "905")


def dni_control(number: int) -> str:
    """Letra de control del DNI: tabla TRWAGMYFPDXBNJZSQVHLCKE indexada por número % 23."""
    return DNI_LETTERS[number % 23]


def other_letter(letters: str, correct: str, step: int) -> str:
    """Letra distinta de `correct` dentro de `letters`, desplazando `step` (1..len-1)."""
    return letters[(letters.index(correct) + step) % len(letters)]


def nie_control(prefix: str, digits: str) -> str:
    """Letra de control del NIE: X/Y/Z se sustituyen por 0/1/2 y se aplica el DNI."""
    return dni_control(int({"X": "0", "Y": "1", "Z": "2"}[prefix] + digits))


def cif_digit_control(body: str) -> int:
    """Dígito de control del CIF: suma de posiciones pares (A) e impares (B, doblando)."""
    odd_positions_sum = sum(int(c) for c in body[1::2])  # 2.ª, 4.ª y 6.ª posición
    doubled_sum = sum(sum(int(x) for x in str(int(c) * 2)) for c in body[0::2])
    total = odd_positions_sum + doubled_sum  # 1.ª, 3.ª, 5.ª y 7.ª posición
    return (10 - total % 10) % 10


def cif_allowed_controls(org: str, body: str) -> set[str]:
    """Caracteres de control válidos para una organización y un cuerpo de 7 dígitos."""
    digit = cif_digit_control(body)
    letter = CIF_CONTROL_LETTERS[digit]
    if org in CIF_LETTER_ORGS or body[:2] == "00":
        return {letter}
    if org in CIF_DIGIT_ORGS:
        return {str(digit)}
    return {str(digit), letter}


def iban_check_digits(bban: str) -> str:
    """Dígitos de control ISO 13616 para ES: 98 - (BBAN + 'ES00' como número, mod 97)."""
    return f"{98 - int(bban + '142800') % 97:02d}"


def phone_group(national: str, grouping: str, sep: str) -> str:
    """Agrupa los 9 dígitos nacionales según el patrón indicado."""
    if grouping == "3-3-3":
        return f"{national[:3]}{sep}{national[3:6]}{sep}{national[6:]}"
    if grouping == "3-2-2-2":
        return f"{national[:3]}{sep}{national[3:5]}{sep}{national[5:7]}{sep}{national[7:]}"
    return national


# ---------------------------------------------------------------------------
# Estrategias de hypothesis
# ---------------------------------------------------------------------------


@st.composite
def valid_cif(draw: st.DrawFn) -> tuple[str, str, str]:
    """CIF válido generado: (organización con caso aleatorio, cuerpo de 7 dígitos, control)."""
    org = draw(st.sampled_from(CIF_ORGS))
    body = "".join(str(d) for d in draw(st.lists(st.integers(0, 9), min_size=7, max_size=7)))
    # La regla '00' (solo letra) prevalece sobre el tipo de organización (ADR-002).
    control = draw(st.sampled_from(sorted(cif_allowed_controls(org, body))))
    org_cased = org.lower() if draw(st.booleans()) else org
    return org_cased, body, control


@st.composite
def valid_es_iban(draw: st.DrawFn) -> str:
    """IBAN español válido generado (formato compacto, 24 caracteres)."""
    bban = "".join(str(d) for d in draw(st.lists(st.integers(0, 9), min_size=20, max_size=20)))
    return f"ES{iban_check_digits(bban)}{bban}"


# ---------------------------------------------------------------------------
# CA1.1 · DNI
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "value",
    [
        "12345678Z",  # ancla válida
        "12345678z",  # minúscula
        "12345678-Z",  # separador guion
        "12345678 Z",  # separador espacio
        "00000001R",  # número 1 -> R
        "00000022E",  # residuo 22 (borde superior de la tabla de 23 letras)
        "00000023T",  # número 23 -> residuo 0 -> T
    ],
)
def test_ca1_1_dni_valid_formats(value: str) -> None:
    assert is_valid_dni(value) is True


@pytest.mark.parametrize(
    "value",
    [
        "12345678A",  # letra errónea
        "00000022T",  # letra correcta de otro residuo (borde del módulo 23)
        "1234567Z",  # 7 dígitos
        "123456789Z",  # 9 dígitos
        "12345678",  # sin letra de control
        "1234A678Z",  # carácter no numérico en el número
        "00000000T",  # número prohibido (con letra que sería la correcta)
        "00000000A",  # número prohibido (con cualquier letra)
        " 12345678Z",  # espacio al principio
        "12345678Z ",  # espacio al final
        "12345678--Z",  # más de un separador
        "12345678.Z",  # separador no admitido
        "",  # cadena vacía
    ],
)
def test_ca1_1_dni_rejects(value: str) -> None:
    assert is_valid_dni(value) is False


# ---------------------------------------------------------------------------
# CA1.2 · NIE
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "value",
    [
        "X1234567L",  # ancla válida (prefijo X -> 0)
        "Y1234567X",  # prefijo Y -> 1
        "Z1234567R",  # prefijo Z -> 2
        "x1234567l",  # minúsculas
        "X1234567-L",  # separador guion
        "X1234567 L",  # separador espacio
    ],
)
def test_ca1_2_nie_valid_formats(value: str) -> None:
    assert is_valid_nie(value) is True


@pytest.mark.parametrize(
    "value",
    [
        "A1234567L",  # prefijo no admitido
        "K1234567L",  # prefijo no admitido
        "1234567L",  # sin prefijo
        "X1234567A",  # letra errónea
        "Y1234567L",  # letra de X aplicada a Y
        "Z1234567L",  # letra errónea para Z
        "X123456L",  # 6 dígitos
        "X12345678L",  # 8 dígitos
        "X1234567",  # sin letra
        "X12A4567L",  # carácter no numérico
        " X1234567L",  # espacio al principio
        "X1234567L ",  # espacio al final
    ],
)
def test_ca1_2_nie_rejects(value: str) -> None:
    assert is_valid_nie(value) is False


# ---------------------------------------------------------------------------
# CA1.3 · IBAN español
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "value",
    [
        "ES9121000418450200051332",  # ancla sin espacios
        "ES91 2100 0418 4502 0005 1332",  # grupos de 4
        "es9121000418450200051332",  # minúsculas
        "es91 2100 0418 4502 0005 1332",  # minúsculas con grupos
    ],
)
def test_ca1_3_iban_valid_formats(value: str) -> None:
    assert is_valid_es_iban(value) is True


@pytest.mark.parametrize(
    "value",
    [
        "DE89370400440532013000",  # IBAN alemán válido: país distinto de ES
        "ES9221000418450200051332",  # dígito de control incorrecto
        "ES91 2100 0418 4502 0005 1333",  # último dígito alterado
        "ES912100041845020005133",  # 23 caracteres
        "ES91210004184502000513320",  # 25 caracteres
        "ES912100041845020005133A",  # letra en el BBAN
        "ESA121000418450200051332",  # letra en los dígitos de control
        "ES91 21000418 4502 0005 1332",  # agrupación irregular
        "ES91  2100 0418 4502 0005 1332",  # doble espacio
        "ES91 2100 0418 4502 00051332",  # agrupación irregular final
    ],
)
def test_ca1_3_iban_rejects(value: str) -> None:
    assert is_valid_es_iban(value) is False


# ---------------------------------------------------------------------------
# CA1.4 · CIF
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "value",
    [
        "B12345674",  # solo dígito (B), d = 4
        "A12345674",  # solo dígito (A)
        "E12345674",  # solo dígito (E)
        "H12345674",  # solo dígito (H)
        "P1234567D",  # solo letra (P), d = 4 -> D
        "N1234567D",  # solo letra (N)
        "W1234567D",  # solo letra (W)
        "G12345674",  # cualquiera: con dígito
        "G1234567D",  # cualquiera: con letra
        "C12345674",  # cualquiera (C) con dígito
        "U1234567D",  # cualquiera (U) con letra
        "G0012345E",  # prefijo 00: el control es letra (d = 5 -> E)
        "N0012345E",  # solo letra con prefijo 00
        "B0012345E",  # la regla 00 prevalece sobre "solo dígito" (ADR-002)
        "b12345674",  # organización en minúscula
    ],
)
def test_ca1_4_cif_valid_formats(value: str) -> None:
    assert is_valid_cif(value) is True


@pytest.mark.parametrize(
    "value",
    [
        "K12345674",  # organización no admitida
        "L12345674",  # organización no admitida
        "M1234567D",  # organización no admitida
        "X1234567D",  # organización no admitida
        "I12345674",  # organización no admitida
        "B12345675",  # dígito de control incorrecto (solo dígito)
        "P1234567E",  # letra de control incorrecta (solo letra)
        "G12345670",  # dígito incorrecto (cualquiera)
        "G1234567A",  # letra incorrecta (cualquiera)
        "B1234567D",  # tipo solo dígito con letra
        "A1234567D",  # tipo solo dígito con letra
        "H1234567D",  # tipo solo dígito con letra
        "P12345674",  # tipo solo letra con dígito
        "N12345674",  # tipo solo letra con dígito
        "G00123455",  # prefijo 00: el control debe ser letra, no dígito
        "B00123455",  # prefijo 00 con organización "solo dígito": también exige letra
        "B1234567",  # 8 caracteres
        "B123456744",  # 10 caracteres
        "B12A45674",  # carácter no numérico en el cuerpo
    ],
)
def test_ca1_4_cif_rejects(value: str) -> None:
    assert is_valid_cif(value) is False


# ---------------------------------------------------------------------------
# CA1.5 · Teléfono español
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "value",
    [
        "612345678",  # sin separadores
        "712345678",  # primer dígito 7
        "812345678",  # primer dígito 8 (no corporativo)
        "912345678",  # primer dígito 9 (no corporativo)
        "612 345 678",  # agrupación 3-3-3, espacio
        "612-345-678",  # agrupación 3-3-3, guion
        "612.345.678",  # agrupación 3-3-3, punto
        "612 34 56 78",  # agrupación 3-2-2-2, espacio
        "612-34-56-78",  # agrupación 3-2-2-2, guion
        "612.34.56.78",  # agrupación 3-2-2-2, punto
        "+34 612 34 56 78",  # prefijo +34 con espacio
        "+34612345678",  # prefijo +34 sin espacio
        "+34 612345678",  # prefijo +34 y número sin separadores
        "0034 612 345 678",  # prefijo 0034
        "(+34) 612 345 678",  # prefijo (+34) con espacio
        "(+34)612345678",  # prefijo (+34) sin espacio
        "801123456",  # borde: 8 no corporativo
        "903123456",  # borde: 903 no está en la lista corporativa
        "906123456",  # borde: 906 no está en la lista corporativa
    ],
)
def test_ca1_5_phone_valid_formats(value: str) -> None:
    assert is_valid_es_phone(value) is True


@pytest.mark.parametrize(
    "value",
    [
        "612-345 678",  # separadores mezclados (guion y espacio)
        "612 345.678",  # separadores mezclados (espacio y punto)
        "612.34-56 78",  # separadores mezclados en 3 tipos
        "61234567",  # 8 dígitos
        "6123456789",  # 10 dígitos
        "+34 61234567",  # 8 dígitos con prefijo
        "112345678",  # primer dígito 1
        "212345678",  # primer dígito 2
        "312345678",  # primer dígito 3
        "412345678",  # primer dígito 4
        "512345678",  # primer dígito 5
        "800123456",  # prefijo corporativo 800
        "900123456",  # prefijo corporativo 900
        "901123456",  # prefijo corporativo 901
        "902123456",  # prefijo corporativo 902
        "905123456",  # prefijo corporativo 905
        "+34 900 123 456",  # corporativo con prefijo y separadores
        "+33 612345678",  # prefijo internacional no español
        "61234567A",  # carácter no numérico
        "",  # cadena vacía
    ],
)
def test_ca1_5_phone_rejects(value: str) -> None:
    assert is_valid_es_phone(value) is False


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("+34 612 34 56 78", "612345678"),  # ejemplo de la especificación
        ("612-345-678", "612345678"),
        ("(+34) 612.34.56.78", "612345678"),
        ("912345678", "912345678"),  # sin prefijo ni separadores
    ],
)
def test_ca1_5_normalize_returns_national_digits(value: str, expected: str) -> None:
    assert normalize_es_phone(value) == expected


@pytest.mark.parametrize("value", ["612-345 678", "+33 612345678", "900123456", ""])
def test_ca1_5_normalize_returns_none_when_invalid(value: str) -> None:
    assert normalize_es_phone(value) is None


# ---------------------------------------------------------------------------
# CA1.6 · Propiedades DNI, NIE, IBAN y CIF (hypothesis, semilla fija)
# ---------------------------------------------------------------------------


@settings(derandomize=True, max_examples=200)
@given(
    number=st.integers(min_value=1, max_value=99_999_999),
    separator=st.sampled_from(["", "-", " "]),
    lowercase=st.booleans(),
)
def test_ca1_6_generated_dni_is_valid(number: int, separator: str, lowercase: bool) -> None:
    letter = dni_control(number)
    letter = letter.lower() if lowercase else letter
    assert is_valid_dni(f"{number:08d}{separator}{letter}") is True


@settings(derandomize=True, max_examples=200)
@given(
    number=st.integers(min_value=1, max_value=99_999_999),
    position=st.integers(min_value=0, max_value=7),
    offset=st.integers(min_value=1, max_value=9),
    letter_step=st.integers(min_value=1, max_value=22),
)
def test_ca1_6_dni_mutations_invalidate(
    number: int, position: int, offset: int, letter_step: int
) -> None:
    digits = f"{number:08d}"
    correct = dni_control(number)
    mutated_digit = digits[:position] + str((int(digits[position]) + offset) % 10)
    mutated_digit += digits[position + 1 :]
    assert is_valid_dni(f"{mutated_digit}{correct}") is False
    wrong_letter = other_letter(DNI_LETTERS, correct, letter_step)
    assert is_valid_dni(f"{digits}{wrong_letter}") is False


@settings(derandomize=True, max_examples=200)
@given(
    prefix=st.sampled_from(["X", "Y", "Z"]),
    number=st.integers(min_value=1, max_value=9_999_999),
    separator=st.sampled_from(["", "-", " "]),
)
def test_ca1_6_generated_nie_is_valid(prefix: str, number: int, separator: str) -> None:
    digits = f"{number:07d}"
    assert is_valid_nie(f"{prefix}{digits}{separator}{nie_control(prefix, digits)}") is True


@settings(derandomize=True, max_examples=200)
@given(
    prefix=st.sampled_from(["X", "Y", "Z"]),
    number=st.integers(min_value=1, max_value=9_999_999),
    position=st.integers(min_value=0, max_value=6),
    offset=st.integers(min_value=1, max_value=9),
)
def test_ca1_6_nie_digit_mutation_invalidates(
    prefix: str, number: int, position: int, offset: int
) -> None:
    digits = f"{number:07d}"
    correct = nie_control(prefix, digits)
    mutated = digits[:position] + str((int(digits[position]) + offset) % 10)
    mutated += digits[position + 1 :]
    assert is_valid_nie(f"{prefix}{mutated}{correct}") is False


@settings(derandomize=True, max_examples=200)
@given(
    prefix=st.sampled_from(["X", "Y", "Z"]),
    number=st.integers(min_value=1, max_value=9_999_999),
    letter_step=st.integers(min_value=1, max_value=22),
)
def test_ca1_6_nie_letter_mutation_invalidates(prefix: str, number: int, letter_step: int) -> None:
    digits = f"{number:07d}"
    wrong_letter = other_letter(DNI_LETTERS, nie_control(prefix, digits), letter_step)
    assert is_valid_nie(f"{prefix}{digits}{wrong_letter}") is False


@settings(derandomize=True, max_examples=200)
@given(valid=valid_es_iban())
def test_ca1_6_generated_iban_is_valid(valid: str) -> None:
    assert is_valid_es_iban(valid) is True


@settings(derandomize=True, max_examples=200)
@given(
    valid=valid_es_iban(),
    position=st.integers(min_value=2, max_value=23),
    offset=st.integers(min_value=1, max_value=9),
)
def test_ca1_6_iban_digit_mutation_invalidates(valid: str, position: int, offset: int) -> None:
    new_digit = str((int(valid[position]) + offset) % 10)
    assert is_valid_es_iban(valid[:position] + new_digit + valid[position + 1 :]) is False


@settings(derandomize=True, max_examples=200)
@given(parts=valid_cif())
def test_ca1_6_generated_cif_is_valid(parts: tuple[str, str, str]) -> None:
    org, body, control = parts
    assert is_valid_cif(f"{org}{body}{control}") is True


@settings(derandomize=True, max_examples=200)
@given(
    parts=valid_cif(),
    position=st.integers(min_value=0, max_value=6),
    offset=st.integers(min_value=1, max_value=9),
)
def test_ca1_6_cif_body_mutation_invalidates(
    parts: tuple[str, str, str], position: int, offset: int
) -> None:
    org, body, control = parts
    new_digit = str((int(body[position]) + offset) % 10)
    mutated_body = body[:position] + new_digit + body[position + 1 :]
    assert is_valid_cif(f"{org}{mutated_body}{control}") is False


@settings(derandomize=True, max_examples=200)
@given(parts=valid_cif(), choice=st.integers(min_value=0, max_value=100))
def test_ca1_6_cif_control_mutation_invalidates(parts: tuple[str, str, str], choice: int) -> None:
    org, body, _ = parts
    # El control incorrecto nunca es el dígito ni la letra aceptados (en tipo "cualquiera"
    # el dígito y su letra equivalente son ambos válidos).
    allowed = cif_allowed_controls(org.upper(), body)
    candidates = [c for c in CIF_CONTROL_CHARS if c not in allowed]
    wrong_control = candidates[choice % len(candidates)]
    assert is_valid_cif(f"{org}{body}{wrong_control}") is False


# ---------------------------------------------------------------------------
# CA1.7 · Propiedades del teléfono (hypothesis, semilla fija)
# ---------------------------------------------------------------------------


@settings(derandomize=True, max_examples=200)
@given(
    first=st.sampled_from(["6", "7", "8", "9"]),
    rest=st.lists(st.integers(min_value=0, max_value=9), min_size=8, max_size=8),
    prefix=st.sampled_from(["", "+34", "0034", "(+34)"]),
    space_after_prefix=st.booleans(),
    grouping=st.sampled_from(["plain", "3-3-3", "3-2-2-2"]),
    separator=st.sampled_from([" ", "-", "."]),
)
def test_ca1_7_all_accepted_formats_normalize_to_same_digits(
    first: str,
    rest: list[int],
    prefix: str,
    space_after_prefix: bool,
    grouping: str,
    separator: str,
) -> None:
    national = first + "".join(str(d) for d in rest)
    assume(not national.startswith(PHONE_CORPORATE_PREFIXES))
    formatted = phone_group(national, grouping, separator)
    value = f"{prefix} {formatted}" if prefix and space_after_prefix else f"{prefix}{formatted}"
    assert normalize_es_phone(value) == national
    assert is_valid_es_phone(value) is True


@settings(derandomize=True, max_examples=200)
@given(digits=st.text(alphabet="0123456789", min_size=0, max_size=20))
def test_ca1_7_digit_strings_of_other_length_are_rejected(digits: str) -> None:
    assume(len(digits) != 9)
    # Una cadena que empieza por 0034 contiene un prefijo internacional, no es "sin prefijo".
    assume(not digits.startswith("0034"))
    assert normalize_es_phone(digits) is None


# ---------------------------------------------------------------------------
# Ronda 2 de auditoría (P1) · CIF con letra de control en minúscula
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "value",
    [
        "P0012345e",  # control letra en minúscula (organización en mayúscula)
        "p0012345e",  # todo en minúscula
        "p0012345E",  # organización en minúscula con control en mayúscula
        "b12345674",  # organización en minúscula con control dígito (tipo A/B)
    ],
)
def test_audit_r2_cif_lowercase_forms_are_valid(value: str) -> None:
    assert is_valid_cif(value) is True


@pytest.mark.parametrize(
    "value",
    [
        "p0012345a",  # letra en minúscula incorrecta (control esperado E)
        "p0012345f",  # letra en minúscula de otro residuo
        "b12345675",  # dígito en control incorrecto con organización en minúscula
    ],
)
def test_audit_r2_cif_lowercase_wrong_control_is_rejected(value: str) -> None:
    assert is_valid_cif(value) is False
