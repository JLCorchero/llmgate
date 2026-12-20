import type { PiiSection as PiiSectionData } from "../contract";
import { formatCount, formatDateTime } from "../lib/format";
import { PII_ACTION_LABELS, PII_ENTITY_LABELS, PROJECT_LABELS } from "../lib/labels";
import { OriginBadge, ProvenanceBadge } from "./Badges";
import { SectionFrame } from "./SectionFrame";
import { TableFrame } from "./TableFrame";

interface PiiSectionProps {
  data: PiiSectionData | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
}

export function PiiSection({ data, loading, error, onRetry }: PiiSectionProps) {
  return (
    <SectionFrame
      id="datos-personales"
      title="Datos personales"
      dataUntil={data?.data_until ?? null}
      loading={loading}
      error={error}
      onRetry={onRetry}
    >
      {data && (
        <div className="space-y-4">
          <p className="max-w-3xl text-sm text-[#4a6072]">
            El valor original nunca se guarda en los registros, en las trazas ni en la base de
            datos. Solo quedan el tipo de dato, el recuento y la acción aplicada.
          </p>

          {data.items.length === 0 ? (
            <p className="text-sm text-[#4a6072]">
              No hay detecciones de datos personales en los datos registrados.
            </p>
          ) : (
            <TableFrame label="Tabla de datos personales">
              <table className="w-full min-w-[700px] border-collapse text-left text-sm">
                <caption className="sr-only">
                  Recuentos de datos personales detectados por proyecto, acción y tipo.
                </caption>
                <thead>
                  <tr className="border-b border-[#c9d5de] bg-[#eef2f5] text-xs font-semibold text-[#12283c]">
                    <th scope="col" className="px-3 py-2.5">Proyecto</th>
                    <th scope="col" className="px-3 py-2.5">Acción</th>
                    <th scope="col" className="px-3 py-2.5">Tipos y recuentos</th>
                    <th scope="col" className="px-3 py-2.5 text-right">Eventos</th>
                    <th scope="col" className="px-3 py-2.5">Origen</th>
                    <th scope="col" className="px-3 py-2.5">Procedencia</th>
                    <th scope="col" className="px-3 py-2.5">Último dato</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#c9d5de]">
                  {data.items.map((row, idx) => (
                    <tr
                      key={`${row.project}-${row.action}-${row.origin}-${row.provenance ?? "none"}-${idx}`}
                      className={row.origin === "simulated" ? "pattern-simulated" : ""}
                    >
                      <th scope="row" className="px-3 py-2.5 font-medium text-[#12283c]">
                        {PROJECT_LABELS[row.project]}
                      </th>
                      <td className="px-3 py-2.5 font-medium text-[#12283c]">
                        {PII_ACTION_LABELS[row.action]}
                      </td>
                      <td className="px-3 py-2.5 text-[#12283c]">
                        <ul className="flex flex-wrap gap-x-4 gap-y-1">
                          {row.entities.map((entry) => (
                            <li key={entry.entity} className="tabular whitespace-nowrap">
                              {PII_ENTITY_LABELS[entry.entity]}: {formatCount(entry.count)}
                            </li>
                          ))}
                        </ul>
                      </td>
                      <td className="tabular px-3 py-2.5 text-right text-[#12283c]">
                        {formatCount(row.events)}
                      </td>
                      <td className="px-3 py-2.5">
                        <OriginBadge origin={row.origin} />
                      </td>
                      <td className="px-3 py-2.5">
                        <ProvenanceBadge provenance={row.provenance} />
                      </td>
                      <td className="tabular px-3 py-2.5 text-[#4a6072] whitespace-nowrap">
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
