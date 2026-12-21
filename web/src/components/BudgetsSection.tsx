import type { BudgetRow, BudgetsSection as BudgetsSectionData } from "../contract";
import { formatCount, formatDateTime, formatUsd } from "../lib/format";
import { PERIOD_LABELS, PROJECT_LABELS } from "../lib/labels";
import { BudgetStatusBadge, OriginBadge, ProvenanceBadge } from "./Badges";
import { SectionFrame } from "./SectionFrame";
import { TableFrame } from "./TableFrame";

type ProjectId = BudgetRow["project"];

interface BudgetsSectionProps {
  data: BudgetsSectionData | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  active: boolean;
  selectedProject: ProjectId | null;
}

export function BudgetsSection({
  data,
  loading,
  error,
  onRetry,
  active,
  selectedProject,
}: BudgetsSectionProps) {
  const hasFilter = selectedProject !== null;
  const allItems = data?.items ?? [];
  const visibleItems = hasFilter
    ? allItems.filter((row) => row.project === selectedProject)
    : allItems;

  return (
    <SectionFrame
      id="presupuesto"
      title="Presupuesto"
      dataUntil={data?.data_until ?? null}
      loading={loading}
      error={error}
      onRetry={onRetry}
      active={active}
    >
      {data && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <p className="max-w-3xl text-body text-muted">
              Quien corta es el proxy, que reserva el peor caso de cada petición antes de enviarla y
              puede rechazar antes de llegar al límite. Un presupuesto sin actividad es normal, no un
              error.
            </p>
            {hasFilter && allItems.length > 0 && (
              <p className="tabular text-note text-muted">
                {formatCount(visibleItems.length)} de {formatCount(allItems.length)}{" "}
                {allItems.length === 1 ? "fila" : "filas"}
              </p>
            )}
          </div>

          {allItems.length === 0 ? (
            <p className="text-body text-muted">No hay presupuestos registrados todavía.</p>
          ) : visibleItems.length === 0 && hasFilter ? (
            <p className="glass-panel rounded-lg px-4 py-4 text-body text-muted">
              Sin filas de {PROJECT_LABELS[selectedProject]} en esta tabla.
            </p>
          ) : (
            <TableFrame label="Tabla de presupuestos">
              <table className="w-full min-w-[820px] border-collapse text-left text-sm">
                <caption className="sr-only">
                  Presupuestos configurados por proyecto, gasto conocido y peticiones rechazadas.
                </caption>
                <thead>
                  <tr className="glass-elevated border-b border-line text-note font-semibold text-ink">
                    <th scope="col" className="px-2.5 py-2.5">Proyecto</th>
                    <th scope="col" className="px-2.5 py-2.5">Origen</th>
                    <th scope="col" className="px-2.5 py-2.5">Procedencia</th>
                    <th scope="col" className="px-2.5 py-2.5">Periodo</th>
                    <th scope="col" className="px-2.5 py-2.5 text-right">Gasto conocido</th>
                    <th scope="col" className="px-2.5 py-2.5 text-right">Límite</th>
                    <th scope="col" className="px-2.5 py-2.5">Estado</th>
                    <th scope="col" className="px-2.5 py-2.5 text-right">Rechazadas</th>
                    <th scope="col" className="px-2.5 py-2.5">Creado</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {visibleItems.map((row, idx) => (
                    <tr
                      key={`${row.project}-${row.origin}-${row.provenance ?? "none"}-${row.created_at}-${idx}`}
                      className={row.origin === "simulated" ? "pattern-simulated" : ""}
                    >
                      <th scope="row" className="px-2.5 py-2.5 font-medium text-ink whitespace-nowrap">
                        {PROJECT_LABELS[row.project]}
                      </th>
                      <td className="px-2.5 py-2.5">
                        <OriginBadge origin={row.origin} />
                      </td>
                      <td className="px-2.5 py-2.5">
                        <ProvenanceBadge provenance={row.provenance} />
                      </td>
                      <td className="px-2.5 py-2.5 text-muted whitespace-nowrap">
                        {PERIOD_LABELS[row.period]}
                      </td>
                      <td className="tabular px-2.5 py-2.5 text-right whitespace-nowrap text-ink">
                        <div>{formatUsd(row.known_spent_usd)}</div>
                        {row.unknown_cost_count > 0 && (
                          <div className="text-note text-muted">
                            Sin coste: {formatCount(row.unknown_cost_count)}
                          </div>
                        )}
                      </td>
                      <td className="tabular px-2.5 py-2.5 text-right whitespace-nowrap text-ink">
                        {formatUsd(row.max_budget_usd)}
                      </td>
                      <td className="px-2.5 py-2.5">
                        <BudgetStatusBadge status={row.status} />
                      </td>
                      <td className="tabular px-2.5 py-2.5 text-right whitespace-nowrap text-ink">
                        {formatCount(row.rejected_requests)}
                      </td>
                      <td className="tabular px-2.5 py-2.5 text-note text-muted whitespace-nowrap">
                        {formatDateTime(row.created_at)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </TableFrame>
          )}
        </div>
      )}
    </SectionFrame>
  );
}
