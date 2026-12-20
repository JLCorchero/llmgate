import type { FallbacksSection as FallbacksSectionData } from "../contract";
import { formatCount, formatDateTime } from "../lib/format";
import { ERROR_CATEGORY_LABELS, PROJECT_LABELS } from "../lib/labels";
import { OriginBadge, ProvenanceBadge } from "./Badges";
import { SectionFrame } from "./SectionFrame";
import { TableFrame } from "./TableFrame";

interface FallbacksSectionProps {
  data: FallbacksSectionData | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
}

export function FallbacksSection({ data, loading, error, onRetry }: FallbacksSectionProps) {
  return (
    <SectionFrame
      id="fallback"
      title="Fallback"
      dataUntil={data?.data_until ?? null}
      loading={loading}
      error={error}
      onRetry={onRetry}
    >
      {data &&
        (data.items.length === 0 ? (
          <p className="glass-panel rounded-lg px-4 py-4 text-body text-ink">
            Ningún modelo ha fallado en los datos registrados.
          </p>
        ) : (
          <TableFrame label="Tabla de fallback">
            <table className="w-full min-w-[740px] border-collapse text-left text-sm lg:min-w-0">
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
                {data.items.map((row, idx) => (
                  <tr
                    key={`${row.project}-${row.model_requested}-${row.origin}-${idx}`}
                    className={row.origin === "simulated" ? "pattern-simulated" : ""}
                  >
                    <th scope="row" className="px-2.5 py-2.5 font-medium text-ink">
                      {PROJECT_LABELS[row.project]}
                    </th>
                    <td className="max-w-[240px] px-2.5 py-2.5 text-ink wrap-anywhere">
                      {row.model_requested}
                    </td>
                    <td className="px-2.5 py-2.5">
                      <OriginBadge origin={row.origin} />
                    </td>
                    <td className="px-2.5 py-2.5">
                      <ProvenanceBadge provenance={row.provenance} />
                    </td>
                    <td className="tabular px-2.5 py-2.5 text-right text-ink">
                      {formatCount(row.requests)}
                    </td>
                    <td className="tabular px-2.5 py-2.5 text-right text-ink">
                      {formatCount(row.served_by_fallback)}
                    </td>
                    <td className="tabular px-2.5 py-2.5 text-right text-ink">
                      {formatCount(row.failed_requests)}
                    </td>
                    <td className="px-2.5 py-2.5 text-muted">
                      {row.causes
                        .map((c) => `${ERROR_CATEGORY_LABELS[c.cause]} (${formatCount(c.requests)})`)
                        .join(", ")}
                    </td>
                    <td className="tabular px-2.5 py-2.5 text-note text-muted">
                      {formatDateTime(row.last_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableFrame>
        ))}
    </SectionFrame>
  );
}
