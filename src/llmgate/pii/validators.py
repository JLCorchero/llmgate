"""Validadores de identificadores españoles (DNI, NIE, IBAN ES, CIF, teléfono).

Funciones puras y sin estado. Las expresiones regulares se compilan a nivel de
módulo y solo se usa la biblioteca estándar.
"""

import re

# Tabla de letras del DNI y NIE: el residuo módulo 23 indexa esta cadena.
DNI_LETTERS = "TRWAGMYFPDXBNJZSQVHLCKE"

# Sustitución del prefijo del NIE por su dígito equivalente antes del cálculo.
NIE_PREFIX_DIGITS = {"X": "0", "Y": "1", "Z": "2"}

# Organizaciones admitidas en el CIF y reglas de control según el tipo.
CIF_ORGANIZATIONS = "ABCDEFGHJNPQRSUVW"
CIF_LETTER_ONLY_ORGANIZATIONS = "NPQRSW"
CIF_DIGIT_ONLY_ORGANIZATIONS = "ABEH"
# Letra de control del CIF, indexada por el dígito de control calculado.
CIF_CONTROL_LETTERS = "JABCDEFGHI"

# Prefijos corporativos: no son teléfonos de particulares.
PHONE_CORPORATE_PREFIXES = ("800", "900", "901", "902", "905")

# DNI: 8 dígitos, separador opcional (guion o espacio) y letra.
DNI_PATTERN = re.compile(r"([0-9]{8})[- ]?([A-Za-z])")

# NIE: prefijo X/Y/Z, 7 dígitos, separador opcional y letra.
NIE_PATTERN = re.compile(r"([XYZxyz])([0-9]{7})[- ]?([A-Za-z])")

# IBAN español: forma compacta (24 caracteres) o grupos de 4 separados por un espacio.
IBAN_PATTERN = re.compile(r"ES[0-9]{22}|ES[0-9]{2}(?: [0-9]{4}){5}", re.IGNORECASE)

# CIF: letra de organización, 7 dígitos y control (dígito o letra, en mayúscula o minúscula).
CIF_PATTERN = re.compile(r"([A-Za-z])([0-9]{7})([0-9A-Ja-j])")

# Prefijo internacional opcional, seguido de como mucho un espacio.
PHONE_PREFIX_PATTERN = re.compile(r"^(?:\+34|0034|\(\+34\)) ?")

# Número nacional: 9 dígitos seguidos, o agrupado 3-3-3 / 3-2-2-2 con un único separador.
PHONE_NUMBER_PATTERN = re.compile(
    r"[6-9][0-9]{8}"
    r"|[6-9][0-9]{2}([ .-])[0-9]{3}\1[0-9]{3}"
    r"|[6-9][0-9]{2}([ .-])[0-9]{2}\2[0-9]{2}\2[0-9]{2}"
)

PHONE_SEPARATORS_PATTERN = re.compile(r"[ .-]")


def is_valid_dni(value: str) -> bool:
    """DNI: 8 dígitos + letra de control (módulo 23), separador opcional guion o espacio."""
    match = DNI_PATTERN.fullmatch(value)
    if match is None:
        return False
    number = int(match.group(1))
    if number == 0:
        return False
    return match.group(2).upper() == DNI_LETTERS[number % 23]


def is_valid_nie(value: str) -> bool:
    """NIE: prefijo X/Y/Z + 7 dígitos + letra de control (módulo 23 tras sustituir el prefijo)."""
    match = NIE_PATTERN.fullmatch(value)
    if match is None:
        return False
    prefix = match.group(1).upper()
    number = int(NIE_PREFIX_DIGITS[prefix] + match.group(2))
    return match.group(3).upper() == DNI_LETTERS[number % 23]


def is_valid_es_iban(value: str) -> bool:
    """IBAN español: ES + 2 dígitos de control + 20 dígitos, validación ISO 13616 (mod 97)."""
    if IBAN_PATTERN.fullmatch(value) is None:
        return False
    compact = value.replace(" ", "").upper()
    # Se mueven los 4 primeros caracteres al final y las letras pasan a números (A=10..Z=35).
    rearranged = compact[4:] + compact[:4]
    numeric = "".join(str(int(char, 36)) for char in rearranged)
    return int(numeric) % 97 == 1


def _cif_digit_control(body: str) -> int:
    """Dígito de control del CIF a partir de los 7 dígitos del cuerpo."""
    even_positions_sum = sum(int(digit) for digit in body[1::2])  # 2.ª, 4.ª y 6.ª posición
    # 1.ª, 3.ª, 5.ª y 7.ª posición: suma de las cifras del doble de cada dígito.
    doubled_sum = sum(sum(divmod(2 * int(digit), 10)) for digit in body[0::2])
    return (10 - (even_positions_sum + doubled_sum) % 10) % 10


def is_valid_cif(value: str) -> bool:
    """CIF: letra de organización + 7 dígitos + control (dígito, letra o ambos según el tipo)."""
    match = CIF_PATTERN.fullmatch(value)
    if match is None:
        return False
    organization = match.group(1).upper()
    body = match.group(2)
    control = match.group(3).upper()
    if organization not in CIF_ORGANIZATIONS:
        return False
    digit = _cif_digit_control(body)
    letter = CIF_CONTROL_LETTERS[digit]
    # La regla "00" (solo letra) prevalece sobre el tipo de organización (ADR-002).
    if body[:2] == "00" or organization in CIF_LETTER_ONLY_ORGANIZATIONS:
        return control == letter
    if organization in CIF_DIGIT_ONLY_ORGANIZATIONS:
        return control == str(digit)
    return control in (str(digit), letter)


def normalize_es_phone(value: str) -> str | None:
    """Devuelve los 9 dígitos nacionales sin prefijo ni separadores, o None si no es válido."""
    national = PHONE_PREFIX_PATTERN.sub("", value, count=1)
    if PHONE_NUMBER_PATTERN.fullmatch(national) is None:
        return None
    digits = PHONE_SEPARATORS_PATTERN.sub("", national)
    if digits.startswith(PHONE_CORPORATE_PREFIXES):
        return None
    return digits


def is_valid_es_phone(value: str) -> bool:
    """Teléfono móvil o fijo español de 9 dígitos, con prefijo +34 opcional."""
    return normalize_es_phone(value) is not None
