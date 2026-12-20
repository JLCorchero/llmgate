import type { EvalRunsSection as EvalRunsSectionData } from "../contract";
import { formatCount, formatDateTime, formatUsd, shortCommit } from "../lib/format";
import { EVAL_KIND_LABELS } from "../lib/labels";
import { OriginBadge, ProvenanceBadge, VerdictBadge } from "./Badges";
import { SectionFrame } from "./SectionFrame";
import { TableFrame } from "./TableFrame";

interface EvalRunsSectionProps {
  data: EvalRunsSectionData | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
}

export function EvalRunsSection({ data, loading, error, onRetry }: EvalRunsSectionProps) {
  const sortedItems = data
    ? [...data.items].sort(
        (a, b) => new Date(b.occurred_at).getTime() - new Date(a.occurred_at).getTime(),
      )
    : [];

  return (
    <SectionFrame
      id="eval-gate"
      title="Eval Gate"
      dataUntil={data?.data_until ?? null}
      loading={loading}
      error={error}
      onRetry={onRetry}
    >
      {data &&
        (sortedItems.length === 0 ? (
          <p className="text-body text-muted">No hay ejecuciones de evaluación registradas.</p>
        ) : (
          <TableFrame label="Tabla de ejecuciones">
            <table className="w-full min-w-[760px] border-collapse text-left text-sm lg:min-w-0">
              <caption className="sr-only">
                Ejecuciones de Eval Gate y experimentos, ordenadas de la más reciente a la más
                antigua.
              </caption>
              <thead>
                <tr className="glass-elevated border-b border-line text-note font-semibold text-ink">
                  <th scope="col" className="px-2.5 py-2.5">Fecha</th>
                  <th scope="col" className="px-2.5 py-2.5">Tipo</th>
                  <th scope="col" className="px-2.5 py-2.5">Veredicto</th>
                  <th scope="col" className="px-2.5 py-2.5 text-right">Casos</th>
                  <th scope="col" className="px-2.5 py-2.5">Modelo</th>
                  <th scope="col" className="px-2.5 py-2.5">Commit</th>
                  <th scope="col" className="px-2.5 py-2.5 text-right">Coste</th>
                  <th scope="col" className="px-2.5 py-2.5">Origen</th>
                  <th scope="col" className="px-2.5 py-2.5">Procedencia</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {sortedItems.map((row) => (
                  <tr
                    key={`${row.kind}-${row.run_number}`}
                    className={row.origin === "simulated" ? "pattern-simulated" : ""}
                  >
                    <td className="tabular px-2.5 py-2.5 text-note text-muted">
                      {formatDateTime(row.occurred_at)}
                    </td>
                    <th scope="row" className="px-2.5 py-2.5 font-medium text-ink whitespace-nowrap">
                      {EVAL_KIND_LABELS[row.kind]}
                    </th>
                    <td className="px-2.5 py-2.5">
                      <VerdictBadge verdict={row.verdict} />
                    </td>
                    <td className="tabular px-2.5 py-2.5 text-right whitespace-nowrap text-ink">
                      {formatCount(row.cases_passed)} de {formatCount(row.cases_total)}
                    </td>
                    <td className="min-w-[11rem] max-w-[260px] px-2.5 py-2.5 text-ink wrap-anywhere">
                      {row.models.join(", ")}
                    </td>
                    <td className="px-2.5 py-2.5 whitespace-nowrap">
                      <code className="font-commit text-note text-ink">
                        {shortCommit(row.commit_sha)}
                      </code>
                    </td>
                    <td className="tabular px-2.5 py-2.5 text-right whitespace-nowrap text-ink">
                      {formatUsd(row.cost_usd)}
                    </td>
                    <td className="px-2.5 py-2.5">
                      <OriginBadge origin={row.origin} />
                    </td>
                    <td className="px-2.5 py-2.5">
                      <ProvenanceBadge provenance={row.provenance} />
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
