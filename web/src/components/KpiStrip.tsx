import { useEffect, useRef } from "react";

import type {
  BudgetRow,
  BudgetsSection,
  CostsSection,
  EvalRunsSection,
  PiiRow,
  PiiSection,
} from "../contract";
import { formatCount, formatDateTime, formatPercent } from "../lib/format";
import { PII_ACTION_LABELS } from "../lib/labels";
import { VerdictBadge } from "./Badges";
import { BudgetStatusIcon } from "./Icons";

interface SliceState<T> {
  data: T | null;
  loading: boolean;
  error: string | null;
}

interface KpiStripProps {
  evalRuns: SliceState<EvalRunsSection>;
  costs: SliceState<CostsSection>;
  budgets: SliceState<BudgetsSection>;
  pii: SliceState<PiiSection>;
  hasProjectFilter: boolean;
}

const BUDGET_STATUS_ORDER: Array<BudgetRow["status"]> = ["ok", "warning", "exceeded", null];

const BUDGET_SHORT_PHRASES: Record<NonNullable<BudgetRow["status"]> | "null", string> = {
  ok: "en margen",
  warning: "cerca del límite",
  exceeded: "con el límite alcanzado",
  null: "sin dato",
};

const BUDGET_TEXT_CLASSES: Record<NonNullable<BudgetRow["status"]> | "null", string> = {
  ok: "text-pass",
  warning: "text-warn",
  exceeded: "text-fail",
  null: "text-muted",
};

const PII_ACTION_ORDER: Array<PiiRow["action"]> = ["mask", "block", "reject"];

const PII_ACTION_PHRASES: Record<PiiRow["action"], { singular: string; plural: string }> = {
  mask: { singular: "evento enmascarado", plural: "eventos enmascarados" },
  block: { singular: "evento bloqueado", plural: "eventos bloqueados" },
  reject: { singular: "evento rechazado", plural: "eventos rechazados" },
};

function TileStateMessage({ loading, error }: { loading: boolean; error: string | null }) {
  if (loading) {
    return <p className="text-note text-muted">Cargando…</p>;
  }
  if (error !== null) {
    return <p className="text-note text-fail">Error al cargar</p>;
  }
  return null;
}

function EvalGateTile({ state }: { state: SliceState<EvalRunsSection> }) {
  const latestGate = state.data
    ? [...state.data.items]
        .filter((row) => row.kind === "eval_gate")
        .sort((a, b) => new Date(b.occurred_at).getTime() - new Date(a.occurred_at).getTime())[0] ??
      null
    : null;

  return (
    <div className="kpi-card glass-panel flex min-w-0 flex-col justify-start gap-2 rounded-lg px-4 py-3.5">
      <p className="text-note font-medium text-muted">Último Eval Gate</p>
      {state.loading || state.error !== null ? (
        <TileStateMessage loading={state.loading} error={state.error} />
      ) : latestGate === null ? (
        <p className="text-body text-muted">Sin ejecuciones</p>
      ) : (
        <div className="space-y-1.5">
          <div className="flex flex-wrap items-center gap-2">
            <VerdictBadge verdict={latestGate.verdict} />
            <span className="tabular text-body font-semibold text-ink">
              {formatCount(latestGate.cases_passed)} de {formatCount(latestGate.cases_total)}
            </span>
          </div>
          <p className="tabular text-note text-muted">{formatDateTime(latestGate.occurred_at)}</p>
        </div>
      )}
    </div>
  );
}

function ExperimentTile({ state }: { state: SliceState<CostsSection> }) {
  const exp = state.data?.experiment ?? null;

  return (
    <div className="kpi-card glass-panel flex min-w-0 flex-col justify-start gap-2 rounded-lg px-4 py-3.5">
      <p className="text-note font-medium text-muted">Experimento</p>
      {state.loading || state.error !== null ? (
        <TileStateMessage loading={state.loading} error={state.error} />
      ) : exp === null ? (
        <p className="text-body text-muted">Sin experimento</p>
      ) : (
        <div className="space-y-1.5">
          <div className="flex flex-wrap items-center gap-2">
            <span className="tabular text-xl font-semibold tracking-tight text-ink">
              {exp.savings_ratio === null ? "Sin dato" : formatPercent(exp.savings_ratio)}
            </span>
            <VerdictBadge verdict={exp.verdict} />
          </div>
          <p className="text-note text-muted">Ahorro del modelo pequeño</p>
        </div>
      )}
    </div>
  );
}

function BudgetsTile({ state }: { state: SliceState<BudgetsSection> }) {
  const counts = new Map<BudgetRow["status"], number>();
  if (state.data) {
    for (const row of state.data.items) {
      counts.set(row.status, (counts.get(row.status) ?? 0) + 1);
    }
  }
  const activeStatuses = BUDGET_STATUS_ORDER.filter((status) => (counts.get(status) ?? 0) > 0);

  return (
    <div className="kpi-card glass-panel flex min-w-0 flex-col justify-start gap-2 rounded-lg px-4 py-3.5">
      <p className="text-note font-medium text-muted">Presupuesto</p>
      {state.loading || state.error !== null ? (
        <TileStateMessage loading={state.loading} error={state.error} />
      ) : activeStatuses.length === 0 ? (
        <p className="text-body text-muted">Sin presupuestos</p>
      ) : (
        <ul className="space-y-1">
          {activeStatuses.map((status) => {
            const count = counts.get(status) ?? 0;
            const key = status === null ? "null" : status;
            return (
              <li
                key={key}
                className={`tabular flex items-center gap-1.5 text-note font-medium ${BUDGET_TEXT_CLASSES[key]}`}
              >
                <BudgetStatusIcon status={status} />
                <span>
                  {formatCount(count)} {BUDGET_SHORT_PHRASES[key]}
                </span>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

function PiiTile({ state }: { state: SliceState<PiiSection> }) {
  const byAction = new Map<PiiRow["action"], { events: number; entities: number }>();
  if (state.data) {
    for (const row of state.data.items) {
      const current = byAction.get(row.action) ?? { events: 0, entities: 0 };
      const entityTotal = row.entities.reduce((acc, entry) => acc + entry.count, 0);
      byAction.set(row.action, {
        events: current.events + row.events,
        entities: current.entities + entityTotal,
      });
    }
  }
  const activeActions = PII_ACTION_ORDER.filter((action) => byAction.has(action));
  const sortedActions = [...activeActions].sort(
    (a, b) => (byAction.get(b)?.events ?? 0) - (byAction.get(a)?.events ?? 0),
  );
  const primaryAction = sortedActions[0] ?? null;
  const primaryStats = primaryAction ? (byAction.get(primaryAction) ?? null) : null;
  const secondaryActions = sortedActions.slice(1);

  return (
    <div className="kpi-card glass-panel flex min-w-0 flex-col justify-start gap-2 rounded-lg px-4 py-3.5">
      <p className="text-note font-medium text-muted">Datos personales</p>
      {state.loading || state.error !== null ? (
        <TileStateMessage loading={state.loading} error={state.error} />
      ) : primaryAction === null || primaryStats === null ? (
        <p className="text-body text-muted">Sin detecciones</p>
      ) : (
        <div className="space-y-1.5">
          <div className="tabular text-xl font-semibold tracking-tight text-ink">
            {formatCount(primaryStats.events)}
          </div>
          <p className="tabular text-note text-muted">
            {primaryStats.events === 1
              ? PII_ACTION_PHRASES[primaryAction].singular
              : PII_ACTION_PHRASES[primaryAction].plural}{" "}
            · {formatCount(primaryStats.entities)}{" "}
            {primaryStats.entities === 1 ? "entidad" : "entidades"}
          </p>
          {secondaryActions.length > 0 && (
            <ul className="space-y-0.5 pt-0.5">
              {secondaryActions.map((action) => {
                const stats = byAction.get(action) ?? { events: 0, entities: 0 };
                return (
                  <li key={action} className="tabular text-note text-muted">
                    {PII_ACTION_LABELS[action]}: {formatCount(stats.events)}{" "}
                    {stats.events === 1 ? "evento" : "eventos"} · {formatCount(stats.entities)}{" "}
                    {stats.entities === 1 ? "entidad" : "entidades"}
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

/** Franja compacta de cifras construida exclusivamente con los datos ya cargados. */
export function KpiStrip({ evalRuns, costs, budgets, pii, hasProjectFilter }: KpiStripProps) {
  const regionRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const region = regionRef.current;
    if (!region) return;

    const handlePointerMove = (event: PointerEvent) => {
      if (!(event.target instanceof Element)) return;
      const card = event.target.closest<HTMLElement>(".kpi-card");
      if (!card || !region.contains(card)) return;
      const rect = card.getBoundingClientRect();
      card.style.setProperty("--x", `${event.clientX - rect.left}px`);
      card.style.setProperty("--y", `${event.clientY - rect.top}px`);
    };

    region.addEventListener("pointermove", handlePointerMove);
    return () => region.removeEventListener("pointermove", handlePointerMove);
  }, []);

  return (
    <div ref={regionRef} aria-label="Resumen de cifras del panel" role="region" className="mt-5">
      {hasProjectFilter && (
        <p className="mb-2 text-note text-muted">Totales de todos los proyectos</p>
      )}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <EvalGateTile state={evalRuns} />
        <ExperimentTile state={costs} />
        <BudgetsTile state={budgets} />
        <PiiTile state={pii} />
      </div>
    </div>
  );
}
