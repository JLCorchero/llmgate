import type {
  BudgetsSection,
  CostsSection,
  EvalRunsSection,
  FallbacksSection,
  PanelExport,
  PiiSection,
} from "../contract";

export const EXPECTED_SCHEMA_VERSION: PanelExport["schema_version"] = "1.0";
export const DATA_SOURCE: "api" | "static" =
  import.meta.env.VITE_DATA_SOURCE === "static" ? "static" : "api";

const PAGE_LIMIT = 100;
const STATIC_EXPORT_PATH = "./panel-export.json";

export interface SectionMap {
  costs: CostsSection;
  budgets: BudgetsSection;
  fallbacks: FallbacksSection;
  eval_runs: EvalRunsSection;
  pii: PiiSection;
}

export type SectionKey = keyof SectionMap;

const API_PATHS: Record<SectionKey, string> = {
  costs: "/api/v1/costs",
  budgets: "/api/v1/budgets",
  fallbacks: "/api/v1/fallbacks",
  eval_runs: "/api/v1/eval-runs",
  pii: "/api/v1/pii",
};

export class DataLoadError extends Error {
  readonly status: number | null;

  constructor(message: string, status: number | null = null) {
    super(message);
    this.name = "DataLoadError";
    this.status = status;
  }
}

function errorMessageForStatus(status: number): string {
  if (status === 503) {
    return "La base de datos no responde. Arráncala y vuelve a intentarlo.";
  }
  if (status === 502 || status === 504) {
    return "La API no responde. Arráncala y vuelve a intentarlo.";
  }
  if (status === 404) {
    return "No se encontró el archivo de datos. Comprueba la publicación y vuelve a intentarlo.";
  }
  if (status === 422) {
    return "La petición de datos no es válida. Recarga la página e inténtalo de nuevo.";
  }
  return `No se pudieron cargar los datos (error ${status}). Vuelve a intentarlo en unos segundos.`;
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

let staticExportPromise: Promise<PanelExport> | null = null;

function validateStaticExport(raw: unknown): PanelExport {
  if (!isObject(raw)) {
    throw new DataLoadError("El archivo de datos no tiene un formato válido. Vuelve a generarlo.");
  }
  if (raw.schema_version !== EXPECTED_SCHEMA_VERSION) {
    throw new DataLoadError(
      `La versión del archivo de datos no coincide con la esperada (${EXPECTED_SCHEMA_VERSION}). Regenera el export.`,
    );
  }
  for (const key of Object.keys(API_PATHS) as SectionKey[]) {
    if (!isObject(raw[key]) || !Array.isArray(raw[key].items)) {
      throw new DataLoadError("Al archivo de datos le faltan secciones. Regenera el export.");
    }
  }
  return raw as unknown as PanelExport;
}

async function fetchJson(url: string, signal?: AbortSignal): Promise<unknown> {
  let response: Response;
  try {
    response = await fetch(url, {
      method: "GET",
      headers: { Accept: "application/json" },
      signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw err;
    }
    throw new DataLoadError(
      "No se pudo conectar con el servidor de datos. Comprueba que esté en marcha y vuelve a intentarlo.",
    );
  }
  if (!response.ok) {
    throw new DataLoadError(errorMessageForStatus(response.status), response.status);
  }
  try {
    return await response.json();
  } catch {
    throw new DataLoadError("La respuesta recibida no es JSON válido. Vuelve a intentarlo.");
  }
}

export function resetStaticExportCache(): void {
  staticExportPromise = null;
}

function loadStaticExport(): Promise<PanelExport> {
  if (staticExportPromise === null) {
    staticExportPromise = fetchJson(STATIC_EXPORT_PATH)
      .then(validateStaticExport)
      .catch((err: unknown) => {
        staticExportPromise = null;
        throw err;
      });
  }
  return staticExportPromise;
}

async function loadPaginatedSection<K extends SectionKey>(
  key: K,
  signal?: AbortSignal,
): Promise<SectionMap[K]> {
  const path = API_PATHS[key];
  const firstPage = (await fetchJson(
    `${path}?limit=${PAGE_LIMIT}&offset=0`,
    signal,
  )) as SectionMap[K];
  const items = [...firstPage.items] as SectionMap[K]["items"];

  let offset = firstPage.items.length;
  while (offset < firstPage.total && offset < 1_000_000) {
    const page = (await fetchJson(
      `${path}?limit=${PAGE_LIMIT}&offset=${offset}`,
      signal,
    )) as SectionMap[K];
    if (page.items.length === 0) break;
    for (const item of page.items) {
      (items as unknown[]).push(item);
    }
    offset += page.items.length;
  }

  return {
    ...firstPage,
    items,
  };
}

export async function loadSection<K extends SectionKey>(
  key: K,
  signal?: AbortSignal,
): Promise<SectionMap[K]> {
  if (DATA_SOURCE === "static") {
    const data = await loadStaticExport();
    return data[key];
  }
  return loadPaginatedSection(key, signal);
}
