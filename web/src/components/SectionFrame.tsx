import type { ReactNode } from "react";

import { formatDateTime } from "../lib/format";

interface SectionFrameProps {
  id: string;
  title: string;
  dataUntil: string | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  children: ReactNode;
}

export function SectionFrame({
  id,
  title,
  dataUntil,
  loading,
  error,
  onRetry,
  children,
}: SectionFrameProps) {
  const headingId = `${id}-heading`;

  return (
    <section
      id={id}
      aria-labelledby={headingId}
      aria-busy={loading}
      className="border-t border-[#c9d5de] py-10 scroll-mt-6"
    >
      <div className="mb-6 flex flex-col gap-1 sm:flex-row sm:items-baseline sm:justify-between">
        <h2 id={headingId} className="text-2xl font-semibold tracking-tight text-[#12283c]">
          {title}
        </h2>
        {!loading && error === null && (
          <p className="text-sm text-[#4a6072]">
            {dataUntil !== null ? `Datos hasta ${formatDateTime(dataUntil)}` : "Sin datos todavía"}
          </p>
        )}
      </div>

      {loading && (
        <p role="status" className="py-4 text-sm text-[#4a6072]">
          Cargando {title}…
        </p>
      )}

      {!loading && error !== null && (
        <div
          role="alert"
          className="border-l-4 border-[#a62b1f] bg-white px-4 py-3 text-sm text-[#12283c]"
        >
          <p className="font-medium text-[#a62b1f]">{error}</p>
          <button
            type="button"
            onClick={onRetry}
            className="mt-3 cursor-pointer border border-[#0b6570] bg-white px-3 py-1.5 text-sm font-medium text-[#0b6570] hover:bg-[#eef2f5]"
          >
            Reintentar
          </button>
        </div>
      )}

      {!loading && error === null && children}
    </section>
  );
}
