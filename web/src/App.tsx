import { useCallback, useEffect, useState } from "react";

import { BudgetsSection } from "./components/BudgetsSection";
import { CostsSection } from "./components/CostsSection";
import { EvalRunsSection } from "./components/EvalRunsSection";
import { FallbacksSection } from "./components/FallbacksSection";
import { PiiSection } from "./components/PiiSection";
import {
  DATA_SOURCE,
  DataLoadError,
  loadSection,
  resetStaticExportCache,
  type SectionKey,
  type SectionMap,
} from "./lib/dataSource";

interface SectionState<T> {
  data: T | null;
  loading: boolean;
  error: string | null;
}

const SECTION_LINKS = [
  { href: "#coste", label: "Coste" },
  { href: "#presupuesto", label: "Presupuesto" },
  { href: "#fallback", label: "Fallback" },
  { href: "#eval-gate", label: "Eval Gate" },
  { href: "#datos-personales", label: "Datos personales" },
] as const;

function useSectionData<K extends SectionKey>(key: K) {
  const [state, setState] = useState<SectionState<SectionMap[K]>>({
    data: null,
    loading: true,
    error: null,
  });
  const [reloadToken, setReloadToken] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    loadSection(key, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setState({ data, loading: false, error: null });
        }
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        const message =
          err instanceof DataLoadError
            ? err.message
            : "No se pudieron cargar los datos. Vuelve a intentarlo.";
        setState({ data: null, loading: false, error: message });
      });
    return () => controller.abort();
  }, [key, reloadToken]);

  const retry = useCallback(() => {
    if (DATA_SOURCE === "static") {
      resetStaticExportCache();
    }
    setState({ data: null, loading: true, error: null });
    setReloadToken((n) => n + 1);
  }, []);

  return { ...state, retry };
}

export function App() {
  const costs = useSectionData("costs");
  const budgets = useSectionData("budgets");
  const fallbacks = useSectionData("fallbacks");
  const evalRuns = useSectionData("eval_runs");
  const pii = useSectionData("pii");

  return (
    <div className="min-h-screen bg-[#eef2f5] text-[#12283c]">
      <a href="#contenido" className="skip-link">
        Saltar al contenido
      </a>

      <header className="mx-auto max-w-6xl px-4 pt-8 pb-6 sm:px-6">
        <h1 className="text-3xl font-semibold tracking-tight text-[#12283c]">LLMGate</h1>
        <p className="mt-1.5 max-w-2xl text-sm text-[#4a6072]">
          Coste, presupuestos, calidad y protección de datos de las llamadas a modelos. Cada fila
          dice si es real o simulada y de dónde procede.
        </p>

        <nav aria-label="Secciones del panel" className="mt-5">
          <ul className="flex flex-wrap gap-x-5 gap-y-2 text-sm font-medium">
            {SECTION_LINKS.map((link) => (
              <li key={link.href}>
                <a href={link.href} className="hover:underline">
                  {link.label}
                </a>
              </li>
            ))}
          </ul>
        </nav>
      </header>

      <main id="contenido" className="mx-auto max-w-6xl px-4 pb-12 sm:px-6">
        <CostsSection
          data={costs.data}
          loading={costs.loading}
          error={costs.error}
          onRetry={costs.retry}
        />
        <BudgetsSection
          data={budgets.data}
          loading={budgets.loading}
          error={budgets.error}
          onRetry={budgets.retry}
        />
        <FallbacksSection
          data={fallbacks.data}
          loading={fallbacks.loading}
          error={fallbacks.error}
          onRetry={fallbacks.retry}
        />
        <EvalRunsSection
          data={evalRuns.data}
          loading={evalRuns.loading}
          error={evalRuns.error}
          onRetry={evalRuns.retry}
        />
        <PiiSection
          data={pii.data}
          loading={pii.loading}
          error={pii.error}
          onRetry={pii.retry}
        />
      </main>

      <footer className="mx-auto max-w-6xl px-4 pb-10 text-sm text-[#4a6072] sm:px-6">
        <p className="border-t border-[#c9d5de] pt-6">
          Las pérdidas de eventos solo constan en los logs del proxy, así que el panel puede
          quedarse corto.
        </p>
      </footer>
    </div>
  );
}
