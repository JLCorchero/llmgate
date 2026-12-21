import type { ReactNode } from "react";

import { formatDateTime } from "../lib/format";

interface SectionFrameProps {
  id: string;
  title: string;
  dataUntil: string | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  active: boolean;
  children: ReactNode;
}

export function SectionFrame({
  id,
  title,
  dataUntil,
  loading,
  error,
  onRetry,
  active,
  children,
}: SectionFrameProps) {
  const headingId = `${id}-heading`;
  const tabId = `tab-${id}`;

  return (
    <section
      id={id}
      role="tabpanel"
      aria-labelledby={tabId}
      tabIndex={0}
      hidden={!active}
      aria-busy={loading}
      className="py-7"
    >
      <div className="mb-5 flex flex-col gap-1 sm:flex-row sm:items-baseline sm:justify-between">
        <h2 id={headingId} className="text-2xl font-semibold tracking-tight text-ink">
          {title}
        </h2>
        {!loading && error === null && (
          <p className="tabular text-note text-muted">
            {dataUntil !== null ? `Datos hasta ${formatDateTime(dataUntil)}` : "Sin datos todavía"}
          </p>
        )}
      </div>

      {loading && (
        <p role="status" className="py-4 text-body text-muted">
          Cargando {title}…
        </p>
      )}

      {!loading && error !== null && (
        <div
          role="alert"
          className="glass-panel rounded-md border-l-4 border-l-fail px-4 py-3.5 text-body text-ink"
        >
          <p className="font-medium text-fail">{error}</p>
          <button
            type="button"
            onClick={onRetry}
            className="mt-3 cursor-pointer rounded-md border border-line-strong bg-elevated px-3.5 py-1.5 text-note font-medium text-accent hover:bg-accent-soft"
          >
            Reintentar
          </button>
        </div>
      )}

      {!loading && error === null && children}
    </section>
  );
}
