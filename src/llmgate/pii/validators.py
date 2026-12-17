"""Validadores de identificadores españoles (DNI, NIE, IBAN ES, CIF, teléfono).

Stubs de la ETAPA 1 · ROJO: mantienen la firma definitiva y devuelven un valor
neutro. La lógica real llega en la ETAPA 2 · VERDE.
"""


def is_valid_dni(value: str) -> bool:
    """DNI: 8 dígitos + letra de control (módulo 23), separador opcional guion o espacio."""
    return False


def is_valid_nie(value: str) -> bool:
    """NIE: prefijo X/Y/Z + 7 dígitos + letra de control (módulo 23 tras sustituir el prefijo)."""
    return False


def is_valid_es_iban(value: str) -> bool:
    """IBAN español: ES + 2 dígitos de control + 20 dígitos, validación ISO 13616 (mod 97)."""
    return False


def is_valid_cif(value: str) -> bool:
    """CIF: letra de organización + 7 dígitos + control (dígito, letra o ambos según el tipo)."""
    return False


def is_valid_es_phone(value: str) -> bool:
    """Teléfono móvil o fijo español de 9 dígitos, con prefijo +34 opcional."""
    return False


def normalize_es_phone(value: str) -> str | None:
    """Devuelve los 9 dígitos nacionales sin prefijo ni separadores, o None si no es válido."""
    return None
