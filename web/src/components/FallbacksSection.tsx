import type { BudgetRow, FallbacksSection as FallbacksSectionData } from "../contract";
import { formatCount, formatDateTime } from "../lib/format";
import { ERROR_CATEGORY_LABELS, PROJECT_LABELS } from "../lib/labels";
import { OriginBadge, ProvenanceBadge } from "./Badges";
import { ModelName } from "./ModelName";
import { SectionFrame } from "./SectionFrame";
import { TableFrame } from "./TableFrame";

type ProjectId = BudgetRow["project"];

interface FallbacksSectionProps {
  data: FallbacksSectionData | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  active: boolean;
  selectedProject: ProjectId | null;
}

export function FallbacksSection({
  data,
  loading,
  error,
  onRetry,
  active,
  selectedProject,
}: FallbacksSectionProps) {
  const hasFilter = selectedProject !== null;
  const allItems = data?.items ?? [];
  const visibleItems = hasFilter
    ? allItems.filter((row) => row.project === selectedProject)
    : allItems;

  return (
    <SectionFrame
      id="fallback"
      title="Fallback"
      dataUntil={data?.data_until ?? null}
      loading={loading}
      error={error}
      onRetry={onRetry}
      active={active}
    >
      {data &&
        (allItems.length === 0 ? (
          <p className="glass-panel rounded-lg px-4 py-4 text-body text-ink">
            Ningún modelo ha fallado en los datos registrados.
          </p>
        ) : (
          <div className="space-y-3">
            {hasFilter && (
              <div className="flex justify-end">
                <p className="tabular text-note text-muted">
                  {formatCount(visibleItems.length)} de {formatCount(allItems.length)}{" "}
                  {allItems.length === 1 ? "fila" : "filas"}
                </p>
              </div>
            )}
            {visibleItems.length === 0 && hasFilter ? (
              <p className="glass-panel rounded-lg px-4 py-4 text-body text-muted">
                Sin filas de {PROJECT_LABELS[selectedProject]} en esta tabla.
              </p>
            ) : (
              <TableFrame label="Tabla de fallback">
                <table className="w-full min-w-[820px] border-collapse text-left text-sm">
                  <caption className="sr-only">
                    Modelos con fallos del proveedor, peticiones servidas por secundario y causas.
                  </caption>
                  <thead>
                    <tr className="glass-elevated border-b border-line text-note font-semibold text-ink">
                      <th scope="col" className="px-2.5 py-2.5">Proyecto</th>
                      <th scope="col" className="px-2.5 py-2.5">Modelo pedido</th>
                      <th scope="col" className="px-2.5 py-2.5">Origen</th>
                      <th scope="col" className="px-2.5 py-2.5">Procedencia</th>
                      <th scope="col" className="px-2.5 py-2.5 text-right">Peticiones</th>
                      <th scope="col" className="px-2.5 py-2.5 text-right">Servidas por secundario</th>
                      <th scope="col" className="px-2.5 py-2.5 text-right">Fallidas</th>
                      <th scope="col" className="px-2.5 py-2.5">Causas</th>
                      <th scope="col" className="px-2.5 py-2.5">Último dato</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {visibleItems.map((row, idx) => (
                      <tr
                        key={`${row.project}-${row.model_requested}-${row.origin}-${idx}`}
                        className={row.origin === "simulated" ? "pattern-simulated" : ""}
                      >
                        <th scope="row" className="px-2.5 py-2.5 font-medium text-ink whitespace-nowrap">
                          {PROJECT_LABELS[row.project]}
                        </th>
                        <td className="px-2.5 py-2.5 text-ink">
                          <ModelName name={row.model_requested} />
                        </td>
                        <td className="px-2.5 py-2.5">
                          <OriginBadge origin={row.origin} />
                        </td>
                        <td className="px-2.5 py-2.5">
                          <ProvenanceBadge provenance={row.provenance} />
                        </td>
                        <td className="tabular px-2.5 py-2.5 text-right whitespace-nowrap text-ink">
                          {formatCount(row.requests)}
                        </td>
                        <td className="tabular px-2.5 py-2.5 text-right whitespace-nowrap text-ink">
                          {formatCount(row.served_by_fallback)}
                        </td>
                        <td className="tabular px-2.5 py-2.5 text-right whitespace-nowrap text-ink">
                          {formatCount(row.failed_requests)}
                        </td>
                        <td className="px-2.5 py-2.5 text-muted">
                          {row.causes
                            .map((c) => `${ERROR_CATEGORY_LABELS[c.cause]} (${formatCount(c.requests)})`)
                            .join(", ")}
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
        ))}
    </SectionFrame>
  );
}
