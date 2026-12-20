import type { BudgetsSection as BudgetsSectionData } from "../contract";
import { formatCount, formatDateTime, formatUsd } from "../lib/format";
import { PERIOD_LABELS, PROJECT_LABELS } from "../lib/labels";
import { BudgetStatusBadge, OriginBadge, ProvenanceBadge } from "./Badges";
import { SectionFrame } from "./SectionFrame";
import { TableFrame } from "./TableFrame";

interface BudgetsSectionProps {
  data: BudgetsSectionData | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
}

export function BudgetsSection({ data, loading, error, onRetry }: BudgetsSectionProps) {
  return (
    <SectionFrame
      id="presupuesto"
      title="Presupuesto"
      dataUntil={data?.data_until ?? null}
      loading={loading}
      error={error}
      onRetry={onRetry}
    >
      {data && (
        <div className="space-y-4">
          <p className="max-w-3xl text-sm text-[#4a6072]">
            Quien corta es el proxy, que reserva el peor caso de cada petición antes de enviarla y
            puede rechazar antes de llegar al límite. Un presupuesto sin actividad es normal, no un
            error.
          </p>

          {data.items.length === 0 ? (
            <p className="text-sm text-[#4a6072]">No hay presupuestos registrados todavía.</p>
          ) : (
            <TableFrame label="Tabla de presupuestos">
              <table className="w-full min-w-[740px] border-collapse text-left text-sm">
                <caption className="sr-only">
                  Presupuestos configurados por proyecto, gasto conocido y peticiones rechazadas.
                </caption>
                <thead>
                  <tr className="border-b border-[#c9d5de] bg-[#eef2f5] text-xs font-semibold text-[#12283c]">
                    <th scope="col" className="px-3 py-2.5">Proyecto</th>
                    <th scope="col" className="px-3 py-2.5">Origen</th>
                    <th scope="col" className="px-3 py-2.5">Procedencia</th>
                    <th scope="col" className="px-3 py-2.5">Periodo</th>
                    <th scope="col" className="px-3 py-2.5 text-right">Gasto conocido</th>
                    <th scope="col" className="px-3 py-2.5 text-right">Límite</th>
                    <th scope="col" className="px-3 py-2.5">Estado</th>
                    <th scope="col" className="px-3 py-2.5 text-right">Rechazadas</th>
                    <th scope="col" className="px-3 py-2.5">Creado</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#c9d5de]">
                  {data.items.map((row, idx) => (
                    <tr
                      key={`${row.project}-${row.origin}-${row.provenance ?? "none"}-${row.created_at}-${idx}`}
                      className={row.origin === "simulated" ? "pattern-simulated" : ""}
                    >
                      <th scope="row" className="px-3 py-2.5 font-medium text-[#12283c]">
                        {PROJECT_LABELS[row.project]}
                      </th>
                      <td className="px-3 py-2.5">
                        <OriginBadge origin={row.origin} />
                      </td>
                      <td className="px-3 py-2.5">
                        <ProvenanceBadge provenance={row.provenance} />
                      </td>
                      <td className="px-3 py-2.5 text-[#4a6072]">
                        {PERIOD_LABELS[row.period]}
                      </td>
                      <td className="tabular px-3 py-2.5 text-right whitespace-nowrap text-[#12283c]">
                        <div>{formatUsd(row.known_spent_usd)}</div>
                        {row.unknown_cost_count > 0 && (
                          <div className="text-xs text-[#4a6072]">
                            Sin coste: {formatCount(row.unknown_cost_count)}
                          </div>
                        )}
                      </td>
                      <td className="tabular px-3 py-2.5 text-right whitespace-nowrap text-[#12283c]">
                        {formatUsd(row.max_budget_usd)}
                      </td>
                      <td className="px-3 py-2.5">
                        <BudgetStatusBadge status={row.status} />
                      </td>
                      <td className="tabular px-3 py-2.5 text-right whitespace-nowrap text-[#12283c]">
                        {formatCount(row.rejected_requests)}
                      </td>
                      <td className="tabular px-3 py-2.5 text-[#4a6072] whitespace-nowrap">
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
