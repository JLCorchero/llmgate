import type {
  BudgetRow,
  CauseCount,
  EntityCount,
  EvalRunRow,
  ExperimentResult,
  PiiRow,
} from "../contract";

export const ORIGIN_LABELS: Record<BudgetRow["origin"], string> = {
  real: "Real",
  simulated: "Simulado",
};

export const PROVENANCE_LABELS: Record<NonNullable<BudgetRow["provenance"]>, string> = {
  eval_gate: "Eval Gate",
  experiment: "Experimento",
  test_session: "Sesión de prueba",
  smoke: "Prueba automática",
};

export function provenanceLabel(value: BudgetRow["provenance"]): string {
  return value === null ? "Sin procedencia" : PROVENANCE_LABELS[value];
}

export const PROJECT_LABELS: Record<BudgetRow["project"], string> = {
  finrag: "FinRAG",
  campaignpilot: "CampaignPilot",
  llmgate: "LLMGate",
  unassigned: "Sin asignar",
};

export const VERDICT_LABELS: Record<ExperimentResult["verdict"], string> = {
  PASS: "Superado",
  FAIL: "No superado",
  INCONCLUSIVE: "No concluyente",
};

export const BUDGET_STATUS_LABELS: Record<NonNullable<BudgetRow["status"]>, string> = {
  ok: "En margen",
  warning: "Cerca del límite",
  exceeded: "Límite alcanzado",
};

export function budgetStatusLabel(value: BudgetRow["status"]): string {
  return value === null ? "Sin dato" : BUDGET_STATUS_LABELS[value];
}

export const PERIOD_LABELS: Record<BudgetRow["period"], string> = {
  total: "Total",
  "1d": "1 día",
  "7d": "7 días",
  "30d": "30 días",
};

export const EVAL_KIND_LABELS: Record<EvalRunRow["kind"], string> = {
  eval_gate: "Eval Gate",
  experiment: "Experimento",
};

export const PII_ENTITY_LABELS: Record<EntityCount["entity"], string> = {
  ES_DNI: "DNI",
  ES_NIE: "NIE",
  ES_IBAN: "IBAN",
  ES_CIF: "CIF",
  ES_PHONE: "Teléfono",
  EMAIL_ADDRESS: "Correo",
};

export const PII_ACTION_LABELS: Record<PiiRow["action"], string> = {
  mask: "Enmascarado",
  block: "Bloqueado",
  reject: "Rechazado",
};

export const ERROR_CATEGORY_LABELS: Record<CauseCount["cause"], string> = {
  unavailable: "No disponible",
  timeout: "Tiempo agotado",
  connection: "Error de conexión",
  rate_limited: "Límite de peticiones",
  other: "Otro",
};
