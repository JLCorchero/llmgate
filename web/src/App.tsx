import { useCallback, useEffect, useState } from "react";

import { BudgetsSection } from "./components/BudgetsSection";
import { CostsSection } from "./components/CostsSection";
import { EvalRunsSection } from "./components/EvalRunsSection";
import { FallbacksSection } from "./components/FallbacksSection";
import { BrandGateIcon, MoonIcon, SunIcon } from "./components/Icons";
import { KpiStrip } from "./components/KpiStrip";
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
  { id: "coste", href: "#coste", label: "Coste" },
  { id: "presupuesto", href: "#presupuesto", label: "Presupuesto" },
  { id: "fallback", href: "#fallback", label: "Fallback" },
  { id: "eval-gate", href: "#eval-gate", label: "Eval Gate" },
  { id: "datos-personales", href: "#datos-personales", label: "Datos personales" },
] as const;

type SectionId = (typeof SECTION_LINKS)[number]["id"];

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

function useActiveSection(defaultId: SectionId): [SectionId, (id: SectionId) => void] {
  const [activeId, setActiveId] = useState<SectionId>(defaultId);

  useEffect(() => {
    const elements = SECTION_LINKS.map((link) => document.getElementById(link.id)).filter(
      (el): el is HTMLElement => el !== null,
    );
    if (elements.length === 0 || typeof IntersectionObserver === "undefined") {
      return;
    }

    const visibleRatios = new Map<string, number>();

    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            visibleRatios.set(entry.target.id, entry.intersectionRatio);
          } else {
            visibleRatios.delete(entry.target.id);
          }
        }

        if (visibleRatios.size === 0) return;

        let bestId: SectionId | null = null;
        let bestTop = Number.POSITIVE_INFINITY;
        for (const id of visibleRatios.keys()) {
          const el = document.getElementById(id);
          if (!el) continue;
          const top = Math.abs(el.getBoundingClientRect().top);
          if (top < bestTop) {
            bestTop = top;
            bestId = id as SectionId;
          }
        }
        if (bestId !== null) {
          setActiveId(bestId);
        }
      },
      {
        rootMargin: "-15% 0px -55% 0px",
        threshold: [0, 0.25, 0.5, 0.75, 1],
      },
    );

    for (const el of elements) {
      observer.observe(el);
    }

    return () => observer.disconnect();
  }, []);

  return [activeId, setActiveId];
}

export function App() {
  const [theme, setTheme] = useState<"dark" | "light">("dark");
  const [activeSection, setActiveSection] = useActiveSection("coste");

  const costs = useSectionData("costs");
  const budgets = useSectionData("budgets");
  const fallbacks = useSectionData("fallbacks");
  const evalRuns = useSectionData("eval_runs");
  const pii = useSectionData("pii");

  useEffect(() => {
    if (theme === "light") {
      document.documentElement.setAttribute("data-theme", "light");
    } else {
      document.documentElement.removeAttribute("data-theme");
    }
  }, [theme]);

  const toggleTheme = useCallback(() => {
    setTheme((current) => (current === "dark" ? "light" : "dark"));
  }, []);

  return (
    <div className="min-h-screen text-ink">
      <a href="#contenido" className="skip-link">
        Saltar al contenido
      </a>

      <header className="mx-auto max-w-7xl px-4 pt-7 pb-5 sm:px-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <div className="flex items-center gap-3">
              <BrandGateIcon />
              <h1 className="text-3xl font-semibold tracking-tight text-ink">LLMGate</h1>
            </div>
            <p className="mt-2 max-w-2xl text-body text-muted">
              Coste, presupuestos, calidad y protección de datos de las llamadas a modelos. Cada
              fila dice si es real o simulada y de dónde procede.
            </p>
          </div>

          <button
            type="button"
            onClick={toggleTheme}
            aria-pressed={theme === "light"}
            className="theme-toggle glass-panel inline-flex shrink-0 cursor-pointer items-center gap-2 rounded-full px-3.5 py-2 text-note font-medium text-ink hover:bg-elevated"
          >
            {theme === "light" ? <MoonIcon /> : <SunIcon />}
            <span>Tema claro</span>
          </button>
        </div>

        <nav aria-label="Secciones del panel" className="mt-5">
          <ul className="glass-panel inline-flex max-w-full flex-wrap items-center gap-1 rounded-2xl p-1 sm:rounded-full">
            {SECTION_LINKS.map((link) => {
              const isActive = activeSection === link.id;
              return (
                <li key={link.id}>
                  <a
                    href={link.href}
                    aria-current={isActive ? "true" : undefined}
                    onClick={() => setActiveSection(link.id)}
                    className="nav-pill-link"
                  >
                    {link.label}
                  </a>
                </li>
              );
            })}
          </ul>
        </nav>

        <KpiStrip
          evalRuns={evalRuns}
          costs={costs}
          budgets={budgets}
          pii={pii}
        />
      </header>

      <main id="contenido" className="mx-auto max-w-7xl px-4 pb-12 sm:px-6">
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

      <footer className="mx-auto max-w-7xl px-4 pb-10 text-note text-muted sm:px-6">
        <p className="border-t border-line pt-6">
          Las pérdidas de eventos solo constan en los logs del proxy, así que el panel puede
          quedarse corto.
        </p>
      </footer>
    </div>
  );
}
