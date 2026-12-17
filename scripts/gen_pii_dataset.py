"""Generador determinista del dataset sintético de PII española.

Produce registros sintéticos multi-entidad en español para los dominios
``banca`` y ``marketing``, junto con *hard negatives* y un split estratificado
``calibration`` / ``test``.
"""

import argparse
import json
import random
import re
from dataclasses import dataclass
from pathlib import Path

from llmgate.pii.validators import (
    CIF_CONTROL_LETTERS,
    CIF_DIGIT_ONLY_ORGANIZATIONS,
    CIF_LETTER_ONLY_ORGANIZATIONS,
    CIF_ORGANIZATIONS,
    DNI_LETTERS,
    NIE_PREFIX_DIGITS,
    is_valid_cif,
    is_valid_dni,
    is_valid_es_iban,
    is_valid_es_phone,
    is_valid_nie,
)

DEFAULT_SEED: int = 20261217

RESERVED_EMAIL_DOMAINS = ("example.com", "example.es", "ejemplo.test")
SLOT_RE = re.compile(r"\{([A-Z_]+)\}")


@dataclass(frozen=True)
class Span:
    """Rango de caracteres etiquetado con una entidad PII dentro de un texto."""

    start: int
    end: int
    entity: str


@dataclass(frozen=True)
class Record:
    """Registro del dataset PII con texto, dominio, spans y marca de hard negative."""

    id: str
    domain: str
    text: str
    spans: tuple[Span, ...]
    hard_negative: bool


def _gen_dni(rng: random.Random) -> str:
    """Genera un DNI sintético válido con formato opcional de separador y caso."""
    num = rng.randint(10_000_000, 99_999_999)
    letter = DNI_LETTERS[num % 23]
    if rng.random() < 0.25:
        letter = letter.lower()
    sep = rng.choice(["", "", "-", " "])
    value = f"{num:08d}{sep}{letter}"
    assert is_valid_dni(value)  # noqa: S101
    return value


def _gen_nie(rng: random.Random) -> str:
    """Genera un NIE sintético válido (X/Y/Z + 7 dígitos + letra de control)."""
    prefix = rng.choice(["X", "Y", "Z"])
    body = rng.randint(0, 9_999_999)
    num = int(NIE_PREFIX_DIGITS[prefix] + f"{body:07d}")
    letter = DNI_LETTERS[num % 23]
    if rng.random() < 0.25:
        prefix = prefix.lower()
        letter = letter.lower()
    sep = rng.choice(["", "", "-", " "])
    value = f"{prefix}{body:07d}{sep}{letter}"
    assert is_valid_nie(value)  # noqa: S101
    return value


def _gen_iban(rng: random.Random) -> str:
    """Genera un IBAN español sintético válido según ISO 13616 (mod 97 == 1)."""
    bban = f"{rng.randint(0, 10**20 - 1):020d}"
    # ES -> 14 28, seguido de 00 para calcular el dígito de control.
    check = 98 - (int(bban + "142800") % 97)
    compact = f"ES{check:02d}{bban}"
    spaced = " ".join(compact[i : i + 4] for i in range(0, 24, 4))
    value = spaced if rng.random() < 0.65 else compact
    assert is_valid_es_iban(value)  # noqa: S101
    return value


def _gen_cif(rng: random.Random) -> str:
    """Genera un CIF sintético válido respetando las reglas AEAT de control."""
    org = rng.choice(CIF_ORGANIZATIONS)
    if rng.random() < 0.15:
        body = f"00{rng.randint(0, 99_999):05d}"
    else:
        body = f"{rng.randint(1, 99):02d}{rng.randint(0, 99_999):05d}"
    even_sum = sum(int(d) for d in body[1::2])
    odd_sum = sum(sum(divmod(2 * int(d), 10)) for d in body[0::2])
    digit = (10 - (even_sum + odd_sum) % 10) % 10
    letter = CIF_CONTROL_LETTERS[digit]
    if body[:2] == "00" or org in CIF_LETTER_ONLY_ORGANIZATIONS:
        control = letter
    elif org in CIF_DIGIT_ONLY_ORGANIZATIONS:
        control = str(digit)
    else:
        control = rng.choice([str(digit), letter])
    value = f"{org}{body}{control}"
    assert is_valid_cif(value)  # noqa: S101
    return value


def _gen_phone(rng: random.Random, *, require_prefix: bool) -> str:
    """Genera un teléfono español válido (móvil o fijo), con o sin prefijo."""
    head = rng.choice(["6", "7", "91", "93", "95", "96", "98"])
    tail_len = 9 - len(head)
    digits = head + f"{rng.randint(0, 10**tail_len - 1):0{tail_len}d}"
    fmt = rng.choice(["compact", "3-3-3", "3-2-2-2"])
    if fmt == "compact":
        national = digits
    elif fmt == "3-3-3":
        sep = rng.choice([" ", "-", "."])
        national = f"{digits[:3]}{sep}{digits[3:6]}{sep}{digits[6:]}"
    else:
        sep = rng.choice([" ", "-", "."])
        national = f"{digits[:3]}{sep}{digits[3:5]}{sep}{digits[5:7]}{sep}{digits[7:]}"

    if require_prefix or rng.random() < 0.55:
        prefix = rng.choice(["+34 ", "0034 ", "(+34) "])
        value = f"{prefix}{national}"
    else:
        value = national
    assert is_valid_es_phone(value)  # noqa: S101
    return value


def _gen_email(rng: random.Random) -> str:
    """Genera un correo sintético sin nombres propios en dominios reservados."""
    local_prefix = rng.choice(
        ["cliente", "soporte", "avisos", "facturacion", "gestion", "usuario", "cuenta", "info"]
    )
    suffix = rng.randint(100, 9999)
    domain = rng.choice(RESERVED_EMAIL_DOMAINS)
    return f"{local_prefix}.{suffix}@{domain}"


# Plantillas positivas por dominio. Los huecos de teléfono sin prefijo llevan
# palabra de contexto en los 60 caracteres previos.
BANCA_POSITIVE_TEMPLATES: tuple[str, ...] = (
    "Titular con DNI {ES_DNI} solicita transferencia desde el IBAN {ES_IBAN}.",
    "Verificación KYC: NIE {ES_NIE}, cuenta {ES_IBAN} y correo {EMAIL_ADDRESS}.",
    "La sociedad con CIF {ES_CIF} autoriza adeudo en {ES_IBAN}; contacto móvil {ES_PHONE_CTX}.",
    "Alta de expediente: DNI {ES_DNI}, NIE {ES_NIE} y teléfono {ES_PHONE_CTX}.",
    "Certificado de titularidad del IBAN {ES_IBAN} emitido para el NIE {ES_NIE} ({EMAIL_ADDRESS}).",
    "Reclamación SEPA: DNI {ES_DNI}, cuenta afectada {ES_IBAN} y tel. {ES_PHONE_CTX}.",
    "Actualización fiscal: CIF {ES_CIF}, representante DNI {ES_DNI} y NIE {ES_NIE}.",
    "Domiciliación en {ES_IBAN}; llamar al {ES_PHONE_CTX} o escribir a {EMAIL_ADDRESS}.",
    "Apertura de depósito: DNI {ES_DNI}, NIE {ES_NIE} e IBAN inicial {ES_IBAN}.",
    (
        "Confirmación de préstamo: DNI {ES_DNI}, NIE del avalista {ES_NIE} "
        "y teléfono {ES_PHONE_PREFIX}."
    ),
)

MARKETING_POSITIVE_TEMPLATES: tuple[str, ...] = (
    "Pedido confirmado para DNI {ES_DNI} e IBAN {ES_IBAN}; factura a {EMAIL_ADDRESS}.",
    "Suscripción activa: NIE {ES_NIE}, WhatsApp {ES_PHONE_CTX} y correo {EMAIL_ADDRESS}.",
    "Facturación B2B a empresa con CIF {ES_CIF}, DNI {ES_DNI} y cuenta {ES_IBAN}.",
    "Devolución tramitada al IBAN {ES_IBAN} para el cliente con DNI {ES_DNI} y NIE {ES_NIE}.",
    "Incidencia en envío: NIE {ES_NIE}, llamar a {ES_PHONE_CTX} o escribir a {EMAIL_ADDRESS}.",
    "Cupón asignado al DNI {ES_DNI}; IBAN {ES_IBAN} y teléfono en {ES_PHONE_PREFIX}.",
    "Patrocinio con entidad CIF {ES_CIF}: contacto {EMAIL_ADDRESS} y móvil {ES_PHONE_CTX}.",
    "Cambio de método de pago a {ES_IBAN} solicitado por NIE {ES_NIE} y DNI {ES_DNI}.",
    "Recordatorio de carrito para {EMAIL_ADDRESS}; NIE {ES_NIE} y teléfono {ES_PHONE_PREFIX}.",
    "Validación de garantía: DNI {ES_DNI}, NIE {ES_NIE} y correo {EMAIL_ADDRESS}.",
)


def _gen_invalid_dni(rng: random.Random) -> str:
    """Genera un DNI con letra de control deliberadamente errónea."""
    num = rng.randint(10_000_000, 99_999_999)
    valid_letter = DNI_LETTERS[num % 23]
    wrong_letter = DNI_LETTERS[(DNI_LETTERS.index(valid_letter) + 1) % len(DNI_LETTERS)]
    value = f"{num:08d}{wrong_letter}"
    assert not is_valid_dni(value)  # noqa: S101
    return value


def _gen_invalid_iban(rng: random.Random) -> str:
    """Genera un IBAN español con dígitos de control inválidos."""
    bban = f"{rng.randint(0, 10**20 - 1):020d}"
    valid_check = 98 - (int(bban + "142800") % 97)
    wrong_check = (valid_check + 1) % 97
    compact = f"ES{wrong_check:02d}{bban}"
    value = " ".join(compact[i : i + 4] for i in range(0, 24, 4))
    assert not is_valid_es_iban(value)  # noqa: S101
    return value


def _render_hard_negative(domain: str, idx: int, rng: random.Random) -> str:
    """Genera un texto *hard negative* variado con señuelos y cero PII válida."""
    amount = f"{rng.randint(1, 9)}.{rng.randint(100, 999)},{rng.randint(10, 99)} €"
    date = f"{rng.randint(10, 28):02d}/{rng.randint(1, 12):02d}/2025"
    sku_high = f"{rng.choice(['6', '7', '8', '9'])}{rng.randint(0, 99_999_999):08d}"
    boe_num = rng.randint(10_000, 29_999)
    cmp_num = rng.randint(100_000, 999_999)
    corp_num = rng.choice(["900 123 456", "902 450 120", "900 810 230"])

    if domain == "banca":
        variants = (
            f"Según el Reglamento (UE) 2016/679 y la normativa UE 2024/1689, "
            f"la operación del {date} por {amount} queda archivada.",
            f"Referencia BOE-A-2024-{boe_num}: liquidación de {amount} registrada el {date}.",
            f"El documento DNI {_gen_invalid_dni(rng)} no superó la validación de control.",
            f"El código IBAN {_gen_invalid_iban(rng)} presenta dígito de control incorrecto.",
            f"Asistencia automatizada en la línea gratuita {corp_num} (BOE-A-2024-{boe_num}).",
            f"Expediente regulatorio UE 2024/1689 con importe retenido de {amount} desde {date}.",
        )
    else:
        variants = (
            f"Campaña CMP-2024-{cmp_num} lanzada el {date} con presupuesto de {amount}.",
            f"Catálogo actualizado: referencia de artículo {sku_high} con precio {amount}.",
            f"Lote de almacén {sku_high} vinculado a la promoción CMP-2024-{cmp_num} del {date}.",
            f"Atención comercial en el número {corp_num} para campaña CMP-2024-{cmp_num}.",
            f"Cumplimiento del Reglamento (UE) 2016/679 desde {date} (SKU {sku_high}).",
            f"Validación rechazada: el supuesto DNI {_gen_invalid_dni(rng)} es incorrecto.",
        )
    return variants[idx % len(variants)]


def _render_positive(template: str, rng: random.Random) -> tuple[str, tuple[Span, ...]]:
    """Rellena una plantilla positiva y devuelve el texto con sus spans exactos."""
    parts: list[str] = []
    spans: list[Span] = []
    cursor = 0
    pos = 0
    for match in SLOT_RE.finditer(template):
        literal = template[pos : match.start()]
        parts.append(literal)
        cursor += len(literal)

        slot = match.group(1)
        if slot == "ES_DNI":
            entity, value = "ES_DNI", _gen_dni(rng)
        elif slot == "ES_NIE":
            entity, value = "ES_NIE", _gen_nie(rng)
        elif slot == "ES_IBAN":
            entity, value = "ES_IBAN", _gen_iban(rng)
        elif slot == "ES_CIF":
            entity, value = "ES_CIF", _gen_cif(rng)
        elif slot == "ES_PHONE_CTX":
            entity, value = "ES_PHONE", _gen_phone(rng, require_prefix=False)
        elif slot == "ES_PHONE_PREFIX":
            entity, value = "ES_PHONE", _gen_phone(rng, require_prefix=True)
        else:
            entity, value = "EMAIL_ADDRESS", _gen_email(rng)

        parts.append(value)
        spans.append(Span(start=cursor, end=cursor + len(value), entity=entity))
        cursor += len(value)
        pos = match.end()

    parts.append(template[pos:])
    return "".join(parts), tuple(spans)


def generate(seed: int = DEFAULT_SEED) -> list[Record]:
    """Genera 96 registros sintéticos (48 por dominio) de forma determinista."""
    rng = random.Random(seed)  # noqa: S311
    raw_items: list[tuple[str, str, tuple[Span, ...], bool]] = []

    for domain, pos_templates in (
        ("banca", BANCA_POSITIVE_TEMPLATES),
        ("marketing", MARKETING_POSITIVE_TEMPLATES),
    ):
        # 35 positivos + 13 hard negatives por dominio = 48 por dominio (96 en total).
        for idx in range(35):
            template = pos_templates[idx % len(pos_templates)]
            text, spans = _render_positive(template, rng)
            raw_items.append((domain, text, spans, False))
        for idx in range(13):
            text = _render_hard_negative(domain, idx, rng)
            raw_items.append((domain, text, (), True))

    rng.shuffle(raw_items)
    return [
        Record(
            id=f"pii-{idx:03d}",
            domain=domain,
            text=text,
            spans=spans,
            hard_negative=hard_negative,
        )
        for idx, (domain, text, spans, hard_negative) in enumerate(raw_items, start=1)
    ]


def split(records: list[Record], seed: int = DEFAULT_SEED) -> dict[str, list[str]]:
    """Divide los registros en ``calibration`` (40 %) y ``test`` (60 %) estratificados."""
    rng = random.Random(seed)  # noqa: S311
    strata: dict[tuple[str, bool], list[str]] = {}
    for record in records:
        strata.setdefault((record.domain, record.hard_negative), []).append(record.id)

    calibration: list[str] = []
    test: list[str] = []
    for key in sorted(strata):
        ids = list(strata[key])
        rng.shuffle(ids)
        cal_count = round(0.4 * len(ids))
        calibration.extend(ids[:cal_count])
        test.extend(ids[cal_count:])

    return {"calibration": sorted(calibration), "test": sorted(test)}


def to_jsonl(records: list[Record]) -> str:
    """Serializa los registros a JSONL con claves ordenadas y UTF-8 sin escapar."""
    lines = [
        json.dumps(
            {
                "domain": r.domain,
                "hard_negative": r.hard_negative,
                "id": r.id,
                "spans": [{"end": s.end, "entity": s.entity, "start": s.start} for s in r.spans],
                "text": r.text,
            },
            sort_keys=True,
            ensure_ascii=False,
        )
        for r in records
    ]
    return "\n".join(lines) + ("\n" if lines else "")


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada CLI: genera ``dataset.jsonl`` y ``split.json`` en ``--out``."""
    parser = argparse.ArgumentParser(description="Generador determinista de dataset PII España")
    parser.add_argument("--out", type=Path, required=True, help="Directorio de salida")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="Semilla determinista")
    args = parser.parse_args(argv)

    records = generate(args.seed)
    splits = split(records, args.seed)

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "dataset.jsonl").write_text(to_jsonl(records), encoding="utf-8")
    (args.out / "split.json").write_text(
        json.dumps({"seed": args.seed, **splits}, sort_keys=True, ensure_ascii=False, indent=2)
        + "\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
