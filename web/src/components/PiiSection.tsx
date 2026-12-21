import type { BudgetRow, PiiSection as PiiSectionData } from "../contract";
import { formatCount, formatDateTime } from "../lib/format";
import { PII_ACTION_LABELS, PII_ENTITY_LABELS, PROJECT_LABELS } from "../lib/labels";
import { OriginBadge, ProvenanceBadge } from "./Badges";
import { SectionFrame } from "./SectionFrame";
import { TableFrame } from "./TableFrame";

type ProjectId = BudgetRow["project"];

interface PiiSectionProps {
  data: PiiSectionData | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  active: boolean;
  selectedProject: ProjectId | null;
}

export function PiiSection({
  data,
  loading,
  error,
  onRetry,
  active,
  selectedProject,
}: PiiSectionProps) {
  const hasFilter = selectedProject !== null;
  const allItems = data?.items ?? [];
  const visibleItems = hasFilter
    ? allItems.filter((row) => row.project === selectedProject)
    : allItems;

  return (
    <SectionFrame
      id="datos-personales"
      title="Datos personales"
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
              El valor original nunca se guarda en los registros, en las trazas ni en la base de
              datos. Solo quedan el tipo de dato, el recuento y la acción aplicada.
            </p>
            {hasFilter && allItems.length > 0 && (
              <p className="tabular text-note text-muted">
                {formatCount(visibleItems.length)} de {formatCount(allItems.length)}{" "}
                {allItems.length === 1 ? "fila" : "filas"}
              </p>
            )}
          </div>

          {allItems.length === 0 ? (
            <p className="text-body text-muted">
              No hay detecciones de datos personales en los datos registrados.
            </p>
          ) : visibleItems.length === 0 && hasFilter ? (
            <p className="glass-panel rounded-lg px-4 py-4 text-body text-muted">
              Sin filas de {PROJECT_LABELS[selectedProject]} en esta tabla.
            </p>
          ) : (
            <TableFrame label="Tabla de datos personales">
              <table className="w-full min-w-[760px] border-collapse text-left text-sm">
                <caption className="sr-only">
                  Recuentos de datos personales detectados por proyecto, acción y tipo.
                </caption>
                <thead>
                  <tr className="glass-elevated border-b border-line text-note font-semibold text-ink">
                    <th scope="col" className="px-2.5 py-2.5">Proyecto</th>
                    <th scope="col" className="px-2.5 py-2.5">Acción</th>
                    <th scope="col" className="px-2.5 py-2.5">Tipos y recuentos</th>
                    <th scope="col" className="px-2.5 py-2.5 text-right">Eventos</th>
                    <th scope="col" className="px-2.5 py-2.5">Origen</th>
                    <th scope="col" className="px-2.5 py-2.5">Procedencia</th>
                    <th scope="col" className="px-2.5 py-2.5">Último dato</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {visibleItems.map((row, idx) => (
                    <tr
                      key={`${row.project}-${row.action}-${row.origin}-${row.provenance ?? "none"}-${idx}`}
                      className={row.origin === "simulated" ? "pattern-simulated" : ""}
                    >
                      <th scope="row" className="px-2.5 py-2.5 font-medium text-ink whitespace-nowrap">
                        {PROJECT_LABELS[row.project]}
                      </th>
                      <td className="px-2.5 py-2.5 font-medium text-ink whitespace-nowrap">
                        {PII_ACTION_LABELS[row.action]}
                      </td>
                      <td className="px-2.5 py-2.5 text-ink">
                        <ul className="flex flex-wrap gap-x-4 gap-y-1">
                          {row.entities.map((entry) => (
                            <li key={entry.entity} className="tabular whitespace-nowrap">
                              {PII_ENTITY_LABELS[entry.entity]}: {formatCount(entry.count)}
                            </li>
                          ))}
                        </ul>
                      </td>
                      <td className="tabular px-2.5 py-2.5 text-right whitespace-nowrap text-ink">
                        {formatCount(row.events)}
                      </td>
                      <td className="px-2.5 py-2.5">
                        <OriginBadge origin={row.origin} />
                      </td>
                      <td className="px-2.5 py-2.5">
                        <ProvenanceBadge provenance={row.provenance} />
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
      )}
    </SectionFrame>
  );
}
