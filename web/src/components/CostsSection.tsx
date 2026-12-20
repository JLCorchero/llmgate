import type { CostsSection as CostsSectionData } from "../contract";
import { formatCount, formatDateTime, formatLatencyMs, formatUsd } from "../lib/format";
import { PROJECT_LABELS } from "../lib/labels";
import { OriginBadge, ProvenanceBadge } from "./Badges";
import { ExperimentHero } from "./ExperimentHero";
import { SectionFrame } from "./SectionFrame";
import { TableFrame } from "./TableFrame";

interface CostsSectionProps {
  data: CostsSectionData | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
}

export function CostsSection({ data, loading, error, onRetry }: CostsSectionProps) {
  return (
    <SectionFrame
      id="coste"
      title="Coste"
      dataUntil={data?.data_until ?? null}
      loading={loading}
      error={error}
      onRetry={onRetry}
    >
      {data && (
        <div className="space-y-8">
          <ExperimentHero experiment={data.experiment} />

          <div>
            <h3 className="mb-3 text-base font-semibold text-[#12283c]">Totales por origen</h3>
            {data.totals.length === 0 ? (
              <p className="text-sm text-[#4a6072]">No hay totales de coste registrados.</p>
            ) : (
              <div className="flex flex-wrap gap-6">
                {data.totals.map((total) => (
                  <div
                    key={total.origin}
                    className={`min-w-[200px] border border-[#c9d5de] bg-white px-4 py-3 ${
                      total.origin === "simulated" ? "pattern-simulated" : ""
                    }`}
                  >
                    <OriginBadge origin={total.origin} />
                    <p className="tabular mt-1 text-2xl font-semibold text-[#12283c]">
                      {formatUsd(total.known_cost_usd)}
                    </p>
                    <p className="tabular mt-1 text-xs text-[#4a6072]">
                      Sin coste conocido: {formatCount(total.unknown_cost_count)}
                    </p>
                  </div>
                ))}
              </div>
            )}
            <p className="mt-2 text-xs text-[#4a6072]">
              Los datos reales y simulados nunca se suman entre sí.
            </p>
          </div>

          <div>
            <h3 className="mb-3 text-base font-semibold text-[#12283c]">
              Detalle por proyecto y modelo
            </h3>
            {data.items.length === 0 ? (
              <p className="text-sm text-[#4a6072]">No hay filas de coste registradas.</p>
            ) : (
              <TableFrame label="Tabla de coste por proyecto y modelo">
                <table className="w-full min-w-[960px] border-collapse text-left text-sm">
                  <caption className="sr-only">
                    Gasto conocido agrupado por proyecto, modelo, origen y procedencia.
                  </caption>
                  <thead>
                    <tr className="border-b border-[#c9d5de] bg-[#eef2f5] text-xs font-semibold text-[#12283c]">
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
                  <tbody className="divide-y divide-[#c9d5de]">
                    {data.items.map((row, idx) => (
                      <tr
                        key={`${row.project}-${row.origin}-${row.provenance ?? "none"}-${row.source}-${idx}`}
                        className={row.origin === "simulated" ? "pattern-simulated" : ""}
                      >
                        <th scope="row" className="px-2.5 py-2.5 font-medium text-[#12283c]">
                          {PROJECT_LABELS[row.project]}
                        </th>
                        <td className="px-2.5 py-2.5 text-[#12283c] break-words">
                          {row.models.join(", ")}
                        </td>
                        <td className="px-2.5 py-2.5">
                          <OriginBadge origin={row.origin} />
                        </td>
                        <td className="px-2.5 py-2.5">
                          <ProvenanceBadge provenance={row.provenance} />
                        </td>
                        <td className="tabular px-2.5 py-2.5 text-right whitespace-nowrap text-[#12283c]">
                          {formatCount(row.records)}
                        </td>
                        <td className="tabular px-2.5 py-2.5 text-right whitespace-nowrap text-[#12283c]">
                          <div>{formatUsd(row.known_cost_usd)}</div>
                          {row.upper_bound && (
                            <div className="text-xs font-normal text-[#805300]">
                              Cota máxima, no factura
                            </div>
                          )}
                          {row.unknown_cost_count > 0 && (
                            <div className="text-xs text-[#4a6072]">
                              Sin coste: {formatCount(row.unknown_cost_count)}
                            </div>
                          )}
                        </td>
                        <td className="tabular px-2.5 py-2.5 text-right whitespace-nowrap text-[#4a6072]">
                          {row.input_tokens === null && row.output_tokens === null
                            ? "Sin dato"
                            : `${formatCount(row.input_tokens)} / ${formatCount(row.output_tokens)}`}
                        </td>
                        <td className="tabular px-2.5 py-2.5 text-right whitespace-nowrap text-[#4a6072]">
                          {formatLatencyMs(row.median_latency_ms)}
                        </td>
                        <td className="tabular px-2.5 py-2.5 text-[#4a6072] whitespace-nowrap">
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
