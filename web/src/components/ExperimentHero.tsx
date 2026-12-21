import type { ExperimentModel, ExperimentResult } from "../contract";
import {
  decimalToScaleNumber,
  formatCount,
  formatDateTime,
  formatPercent,
  formatUsd,
  shortCommit,
} from "../lib/format";
import { ERROR_CATEGORY_LABELS } from "../lib/labels";
import { OriginBadge, ProvenanceBadge, VerdictBadge } from "./Badges";
import { FailedCaseIcon } from "./Icons";
import { ModelName } from "./ModelName";

function buildHeadline(exp: ExperimentResult): string {
  const passed = exp.small.cases_passed;
  const total = exp.small.cases_total;
  const failed = Math.max(0, total - passed);
  const ratio = exp.savings_ratio;

  if (exp.verdict === "INCONCLUSIVE") {
    if (ratio !== null && ratio > 0) {
      return `El experimento no es concluyente: el modelo pequeño cuesta un ${formatPercent(ratio)} menos y supera ${formatCount(passed)} de ${formatCount(total)} casos.`;
    }
    return `El experimento no es concluyente con los datos registrados (${formatCount(passed)} de ${formatCount(total)} casos superados por el modelo pequeño).`;
  }

  if (ratio === null) {
    return `No se pudo calcular el ahorro; el modelo pequeño supera ${formatCount(passed)} de ${formatCount(total)} casos.`;
  }

  if (ratio === 0) {
    return `El modelo pequeño cuesta lo mismo que el de referencia y supera ${formatCount(passed)} de ${formatCount(total)} casos.`;
  }

  if (ratio < 0) {
    const more = formatPercent(Math.abs(ratio));
    if (exp.verdict === "FAIL" && failed > 0) {
      return `El modelo pequeño cuesta un ${more} más y falla ${formatCount(failed)} de ${formatCount(total)} casos.`;
    }
    return `El modelo pequeño cuesta un ${more} más y supera ${formatCount(passed)} de ${formatCount(total)} casos.`;
  }

  const savings = formatPercent(ratio);
  if (exp.verdict === "FAIL" && failed > 0) {
    return `El modelo pequeño cuesta un ${savings} menos, pero falla ${formatCount(failed)} de ${formatCount(total)} casos.`;
  }
  return `El modelo pequeño cuesta un ${savings} menos y supera ${formatCount(passed)} de ${formatCount(total)} casos.`;
}

interface CaseSquaresProps {
  passed: number;
  total: number;
  model: string;
}

function CaseSquares({ passed, total, model }: CaseSquaresProps) {
  const safeTotal = Math.max(0, total);
  const safePassed = Math.min(Math.max(0, passed), safeTotal);
  const failed = safeTotal - safePassed;
  const squares = Array.from({ length: safeTotal }, (_, index) => index < safePassed);
  const summaryText = `${model}: ${formatCount(safePassed)} casos superados y ${formatCount(failed)} fallidos de ${formatCount(safeTotal)}.`;

  return (
    <div>
      <span className="sr-only">{summaryText}</span>
      <div className="grid w-full max-w-[25rem] grid-cols-20 gap-0.5 sm:gap-1" aria-hidden="true">
        {squares.map((ok, index) => (
          <span
            key={index}
            className={
              ok
                ? "case-square-passed block aspect-square w-full rounded-[2px]"
                : "case-square-failed block aspect-square w-full rounded-[2px]"
            }
          >
            {!ok && <FailedCaseIcon />}
          </span>
        ))}
      </div>
      <p className="tabular mt-2 text-note text-muted">
        {formatCount(safePassed)} superados, {formatCount(failed)} fallidos
      </p>
    </div>
  );
}

interface ModelRowProps {
  roleLabel: string;
  model: ExperimentModel;
  maxCostScale: number;
  isReference: boolean;
}

function ModelRow({ roleLabel, model, maxCostScale, isReference }: ModelRowProps) {
  const costScale = decimalToScaleNumber(model.known_cost_usd);
  const widthPct = maxCostScale > 0 && costScale > 0 ? (costScale / maxCostScale) * 100 : 0;
  const barSummary = `Coste conocido de ${model.model}: ${formatUsd(model.known_cost_usd)}, a escala respecto al modelo más caro.`;

  return (
    <div className="grid gap-5 border-t border-line py-5 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)] lg:items-start">
      <div className="min-w-0">
        <div className="mb-2.5 flex flex-wrap items-baseline justify-between gap-2">
          <p className="text-base font-semibold text-ink">
            <ModelName name={model.model} />{" "}
            <span className="text-note font-normal text-muted">({roleLabel})</span>
          </p>
          <p className="tabular text-note text-muted whitespace-nowrap">
            {formatCount(model.cases_passed)} de {formatCount(model.cases_total)} casos
          </p>
        </div>

        <CaseSquares
          passed={model.cases_passed}
          total={model.cases_total}
          model={model.model}
        />

        <p className="tabular mt-2 text-note text-muted">
          Intervalo del 95 %: {formatPercent(model.case_rate_low)} a{" "}
          {formatPercent(model.case_rate_high)}. Respuestas correctas:{" "}
          {formatCount(model.responses_correct)} de {formatCount(model.responses_total)}.
        </p>
      </div>

      <div className="min-w-0">
        <div className="flex items-baseline justify-between gap-3">
          <span className="text-note text-muted">Coste conocido</span>
          <span className="tabular text-lg font-semibold text-ink">
            {formatUsd(model.known_cost_usd)}
          </span>
        </div>

        <span className="sr-only">{barSummary}</span>
        <div
          className="mt-2 h-5 w-full overflow-hidden rounded-sm border border-line bg-track"
          aria-hidden="true"
        >
          <svg
            className="block h-full w-full"
            viewBox="0 0 100 10"
            preserveAspectRatio="none"
            focusable="false"
          >
            <rect
              x="0"
              y="0"
              width={widthPct}
              height="10"
              fill={isReference ? "var(--color-bar-ref)" : "var(--color-bar-small)"}
            />
          </svg>
        </div>

        <dl className="tabular mt-3 grid grid-cols-1 gap-x-6 gap-y-1.5 text-note sm:grid-cols-2">
          <div className="flex justify-between gap-2">
            <dt className="text-muted">Por caso resuelto</dt>
            <dd className="font-medium text-ink">{formatUsd(model.cost_per_solved_case_usd)}</dd>
          </div>
          <div className="flex justify-between gap-2">
            <dt className="text-muted">Por caso</dt>
            <dd className="font-medium text-ink">{formatUsd(model.cost_per_case_usd)}</dd>
          </div>
          <div className="flex justify-between gap-2">
            <dt className="text-muted">Intentos</dt>
            <dd className="text-ink">{formatCount(model.attempts)}</dd>
          </div>
          <div className="flex justify-between gap-2">
            <dt className="text-muted">Relanzados</dt>
            <dd className="text-ink">{formatCount(model.relaunched)}</dd>
          </div>
        </dl>

        {model.unknown_costs.length > 0 && (
          <p className="mt-2 text-note text-warn">
            Intentos sin coste conocido:{" "}
            {model.unknown_costs
              .map(
                (entry) => `${ERROR_CATEGORY_LABELS[entry.reason]} (${formatCount(entry.attempts)})`,
              )
              .join(", ")}
            .
          </p>
        )}
      </div>
    </div>
  );
}

interface ExperimentHeroProps {
  experiment: ExperimentResult | null;
  hasProjectFilter?: boolean;
}

export function ExperimentHero({ experiment, hasProjectFilter = false }: ExperimentHeroProps) {
  if (experiment === null) {
    return (
      <div className="glass-panel rounded-lg p-6">
        <p className="text-lg font-medium text-ink">
          Todavía no hay ningún experimento registrado.
        </p>
      </div>
    );
  }

  const maxCostScale = Math.max(
    decimalToScaleNumber(experiment.small.known_cost_usd),
    decimalToScaleNumber(experiment.reference.known_cost_usd),
  );

  return (
    <article
      aria-label="Comparación del experimento"
      className="glass-panel rounded-lg border-t-2 border-t-accent px-5 py-6 sm:px-7"
    >
      <div className="mb-4 flex flex-wrap items-center gap-2.5">
        <VerdictBadge verdict={experiment.verdict} large />
        <OriginBadge origin={experiment.origin} />
        <ProvenanceBadge provenance="experiment" />
        {hasProjectFilter && (
          <span className="text-note text-muted">Totales de todos los proyectos</span>
        )}
      </div>

      <h3 className="max-w-3xl text-2xl font-semibold leading-[1.18] tracking-tight text-ink sm:text-[2rem]">
        {buildHeadline(experiment)}
      </h3>

      <p className="mt-3 max-w-3xl text-body text-muted">
        Comparación del {formatDateTime(experiment.occurred_at)} sobre commit{" "}
        <code className="font-commit text-note text-ink">{shortCommit(experiment.commit_sha)}</code>.
        Cada cuadrado es un caso; los fallidos van al final porque el informe no dice cuáles fueron.
        Las dos barras de coste usan la misma escala.
      </p>

      <div className="mt-6">
        <ModelRow
          roleLabel="modelo pequeño"
          model={experiment.small}
          maxCostScale={maxCostScale}
          isReference={false}
        />
        <ModelRow
          roleLabel="referencia"
          model={experiment.reference}
          maxCostScale={maxCostScale}
          isReference
        />
      </div>
    </article>
  );
}
