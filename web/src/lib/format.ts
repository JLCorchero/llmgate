/** Formateo de presentación en español sin aritmética sobre importes del contrato. */

const MISSING = "Sin dato";

const INTEGER_FORMAT = new Intl.NumberFormat("es-ES", {
  maximumFractionDigits: 0,
  // En español, los miles de cuatro cifras no se agrupan solos: 2489 junto a 61.725.
  useGrouping: "always",
});

const DATE_TIME_FORMAT = new Intl.DateTimeFormat("es-ES", {
  day: "2-digit",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

function groupIntegerPart(digits: string): string {
  return digits.replace(/\B(?=(\d{3})+(?!\d))/g, ".");
}

function roundDecimalString(value: string, fractionDigits: number): string {
  const negative = value.startsWith("-");
  const clean = negative ? value.slice(1) : value;
  const [rawInt = "0", rawFrac = ""] = clean.split(".");
  const padded = rawFrac.padEnd(fractionDigits + 1, "0");
  const keep = padded.slice(0, fractionDigits);
  const next = Number(padded[fractionDigits] ?? "0");

  let digits = (rawInt || "0") + keep;
  if (next >= 5) {
    let carry = 1;
    const chars = digits.split("");
    for (let i = chars.length - 1; i >= 0 && carry > 0; i -= 1) {
      const sum = Number(chars[i] ?? "0") + carry;
      chars[i] = String(sum % 10);
      carry = Math.floor(sum / 10);
    }
    digits = carry > 0 ? `${carry}${chars.join("")}` : chars.join("");
  }

  const splitIndex = digits.length - fractionDigits;
  const intPart = fractionDigits > 0 ? digits.slice(0, splitIndex) || "0" : digits;
  const fracPart = fractionDigits > 0 ? digits.slice(splitIndex) : "";
  const formattedInt = groupIntegerPart(intPart.replace(/^0+(?=\d)/, "") || "0");
  const sign = negative && (intPart !== "0" || /[1-9]/.test(fracPart)) ? "-" : "";
  return fracPart ? `${sign}${formattedInt},${fracPart}` : `${sign}${formattedInt}`;
}

/**
 * Formatea un importe decimal exacto en USD conservando precisión cuando es muy pequeño
 * para que un importe distinto de cero nunca se muestre como «0,00 $».
 */
export function formatUsd(value: string | null): string {
  if (value === null) return MISSING;
  const trimmed = value.trim();
  if (!/^-?\d+(?:\.\d+)?$/.test(trimmed)) return MISSING;

  const negative = trimmed.startsWith("-");
  const clean = negative ? trimmed.slice(1) : trimmed;
  const [rawInt = "0", rawFrac = ""] = clean.split(".");

  if (/^0+$/.test(rawInt) && (rawFrac === "" || /^0+$/.test(rawFrac))) {
    return "0,00\u00a0$";
  }

  if (rawInt !== "0" && rawInt !== "") {
    return `${roundDecimalString(trimmed, 2)}\u00a0$`;
  }

  // Para importes menores de 1 $, muestra hasta dos cifras significativas o 4 decimales.
  const firstNonZero = rawFrac.search(/[1-9]/);
  if (firstNonZero === -1) {
    return "0,00\u00a0$";
  }
  const decimals = Math.min(Math.max(4, firstNonZero + 2), 6);
  return `${roundDecimalString(trimmed, decimals)}\u00a0$`;
}

/** Convierte un texto decimal positivo a número únicamente para el ancho visual de una barra. */
export function decimalToScaleNumber(value: string | null): number {
  if (value === null) return 0;
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : 0;
}

export function formatCount(value: number | null): string {
  if (value === null) return MISSING;
  return INTEGER_FORMAT.format(value);
}

export function formatLatencyMs(value: number | null): string {
  if (value === null) return MISSING;
  return `${INTEGER_FORMAT.format(value)}\u00a0ms`;
}

export function formatPercent(ratio: number | null, decimals = 1): string {
  if (ratio === null || !Number.isFinite(ratio)) return MISSING;
  const pct = ratio * 100;
  return `${pct.toLocaleString("es-ES", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  })}\u00a0%`;
}

export function formatDateTime(iso: string | null): string {
  if (iso === null) return MISSING;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return MISSING;
  return DATE_TIME_FORMAT.format(date);
}

export function shortCommit(sha: string): string {
  return sha.slice(0, 7);
}

/**
 * Quita el prefijo de proveedor (p. ej. `openrouter/mistralai/`) para mostrar
 * el nombre del modelo de forma compacta sin perder el valor completo.
 */
export function compactModelName(model: string): string {
  const slashIndex = model.lastIndexOf("/");
  if (slashIndex === -1 || slashIndex === model.length - 1) {
    return model;
  }
  return model.slice(slashIndex + 1);
}
