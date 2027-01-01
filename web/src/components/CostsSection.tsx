import type { BudgetRow, CostsSection as CostsSectionData } from "../contract";
import { formatCount, formatDateTime, formatLatencyMs, formatUsd } from "../lib/format";
import { PROJECT_LABELS } from "../lib/labels";
import { OriginBadge, ProvenanceBadge } from "./Badges";
import { ExperimentHero } from "./ExperimentHero";
import { ModelList } from "./ModelName";
import { SectionFrame } from "./SectionFrame";
import { TableFrame } from "./TableFrame";

type ProjectId = BudgetRow["project"];

interface CostsSectionProps {
  data: CostsSectionData | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  active: boolean;
  selectedProject: ProjectId | null;
}

export function CostsSection({
  data,
  loading,
  error,
  onRetry,
  active,
  selectedProject,
}: CostsSectionProps) {
  const hasFilter = selectedProject !== null;
  const allItems = data?.items ?? [];
  const visibleItems = hasFilter
    ? allItems.filter((row) => row.project === selectedProject)
    : allItems;

  return (
    <SectionFrame
      id="coste"
      title="Coste"
      dataUntil={data?.data_until ?? null}
      loading={loading}
      error={error}
      onRetry={onRetry}
      active={active}
    >
      {data && (
        <div className="space-y-8">
          <ExperimentHero experiment={data.experiment} hasProjectFilter={hasFilter} />

          <div>
            <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
              <h3 className="text-base font-semibold text-ink">Totales por origen</h3>
              {hasFilter && (
                <p className="text-note text-muted">Totales de todos los proyectos</p>
              )}
            </div>
            {data.totals.length === 0 ? (
              <p className="text-body text-muted">
                {allItems.length > 0
                  ? "No hay gasto registrado por petición. Las cotas del Eval Gate están en el detalle."
                  : "No hay totales de coste registrados."}
              </p>
            ) : (
              <div
                className={
                  data.totals.length === 1
                    ? "grid grid-cols-1"
                    : "grid grid-cols-1 gap-3 sm:grid-cols-2"
                }
              >
                {data.totals.map((total) => (
                  <div
                    key={total.origin}
                    className={`glass-panel flex flex-wrap items-center justify-between gap-x-6 gap-y-2 rounded-lg px-4 py-3 ${
                      total.origin === "simulated" ? "pattern-simulated" : ""
                    }`}
                  >
                    <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5">
                      <OriginBadge origin={total.origin} />
                      <span className="tabular text-xl font-semibold text-ink">
                        {formatUsd(total.known_cost_usd)}
                      </span>
                    </div>
                    <p className="tabular text-note text-muted whitespace-nowrap">
                      Sin coste conocido: {formatCount(total.unknown_cost_count)}
                    </p>
                  </div>
                ))}
              </div>
            )}
            <p className="mt-2.5 text-note text-muted">
              Gasto registrado por petición. Las ejecuciones del Eval Gate van aparte, en el
              detalle, como cota máxima. Los datos reales y simulados nunca se suman entre sí.
            </p>
          </div>

          <div>
            <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
              <h3 className="text-base font-semibold text-ink">
                Detalle por proyecto y modelo
              </h3>
              {hasFilter && allItems.length > 0 && (
                <p className="tabular text-note text-muted">
                  {formatCount(visibleItems.length)} de {formatCount(allItems.length)}{" "}
                  {allItems.length === 1 ? "fila" : "filas"}
                </p>
              )}
            </div>
            {allItems.length === 0 ? (
              <p className="text-body text-muted">No hay filas de coste registradas.</p>
            ) : visibleItems.length === 0 && hasFilter ? (
              <p className="glass-panel rounded-lg px-4 py-4 text-body text-muted">
                Sin filas de {PROJECT_LABELS[selectedProject]} en esta tabla.
              </p>
            ) : (
              <TableFrame label="Tabla de coste por proyecto y modelo">
                <table className="w-full min-w-[920px] border-collapse text-left text-sm">
                  <caption className="sr-only">
                    Gasto conocido agrupado por proyecto, modelo, origen y procedencia.
                  </caption>
                  <thead>
                    <tr className="glass-elevated border-b border-line text-note font-semibold text-ink">
                      <th scope="col" className="px-2.5 py-2.5">Proyecto</th>
                      <th scope="col" className="px-2.5 py-2.5">Modelo</th>
                      <th scope="col" className="px-2.5 py-2.5">Origen</th>
                      <th scope="col" className="px-2.5 py-2.5">Procedencia</th>
                      <th scope="col" className="px-2.5 py-2.5 text-right">Registros</th>
                      <th scope="col" className="px-2.5 py-2.5 text-right">Coste conocido</th>
                      <th scope="col" className="px-2.5 py-2.5 text-right">Tokens entrada / salida</th>
                      <th scope="col" className="px-2.5 py-2.5 text-right">Latencia mediana</th>
                      <th scope="col" className="px-2.5 py-2.5">Último dato</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {visibleItems.map((row, idx) => (
                      <tr
                        key={`${row.project}-${row.origin}-${row.provenance ?? "none"}-${row.source}-${idx}`}
                        className={row.origin === "simulated" ? "pattern-simulated" : ""}
                      >
                        <th scope="row" className="px-2.5 py-2.5 font-medium text-ink whitespace-nowrap">
                          {PROJECT_LABELS[row.project]}
                        </th>
                        <td className="px-2.5 py-2.5 text-ink">
                          <ModelList names={row.models} />
                        </td>
                        <td className="px-2.5 py-2.5">
                          <OriginBadge origin={row.origin} />
                        </td>
                        <td className="px-2.5 py-2.5">
                          <ProvenanceBadge provenance={row.provenance} />
                        </td>
                        <td className="tabular px-2.5 py-2.5 text-right whitespace-nowrap text-ink">
                          {formatCount(row.records)}
                        </td>
                        <td className="tabular px-2.5 py-2.5 text-right whitespace-nowrap text-ink">
                          <div>{formatUsd(row.known_cost_usd)}</div>
                          {row.upper_bound && (
                            <div className="text-note font-normal text-warn">
                              Cota máxima, no factura
                            </div>
                          )}
                          {row.unknown_cost_count > 0 && (
                            <div className="text-note text-muted">
                              Sin coste: {formatCount(row.unknown_cost_count)}
                            </div>
                          )}
                        </td>
                        <td className="tabular px-2.5 py-2.5 text-right whitespace-nowrap text-muted">
                          {row.input_tokens === null && row.output_tokens === null
                            ? "Sin dato"
                            : `${formatCount(row.input_tokens)} / ${formatCount(row.output_tokens)}`}
                        </td>
                        <td className="tabular px-2.5 py-2.5 text-right whitespace-nowrap text-muted">
                          {formatLatencyMs(row.median_latency_ms)}
                        </td>
                        <td className="tabular px-2.5 py-2.5 text-note text-muted whitespace-nowrap">
                          {formatDateTime(row.last_at)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </TableFrame>
            )}
          </div>
        </div>
      )}
    </SectionFrame>
  );
}
