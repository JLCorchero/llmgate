import { type KeyboardEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";

import { BudgetsSection } from "./components/BudgetsSection";
import { CostsSection } from "./components/CostsSection";
import { EvalRunsSection } from "./components/EvalRunsSection";
import { FallbacksSection } from "./components/FallbacksSection";
import { BrandGateIcon, MoonIcon, SunIcon } from "./components/Icons";
import { KpiStrip } from "./components/KpiStrip";
import { PiiSection } from "./components/PiiSection";
import type { BudgetRow } from "./contract";
import {
  DATA_SOURCE,
  DataLoadError,
  loadSection,
  resetStaticExportCache,
  type SectionKey,
  type SectionMap,
} from "./lib/dataSource";
import { PROJECT_LABELS } from "./lib/labels";

interface SectionState<T> {
  data: T | null;
  loading: boolean;
  error: string | null;
}

const SECTION_TABS = [
  { id: "coste", label: "Coste" },
  { id: "presupuesto", label: "Presupuesto" },
  { id: "fallback", label: "Fallback" },
  { id: "eval-gate", label: "Eval Gate" },
  { id: "datos-personales", label: "Datos personales" },
] as const;

type SectionId = (typeof SECTION_TABS)[number]["id"];
type ProjectId = BudgetRow["project"];

function parseSectionHash(hash: string): SectionId | null {
  const cleaned = hash.startsWith("#") ? hash.slice(1) : hash;
  const match = SECTION_TABS.find((tab) => tab.id === cleaned);
  return match ? match.id : null;
}

function getInitialSection(): SectionId {
  if (typeof window === "undefined") return "coste";
  return parseSectionHash(window.location.hash) ?? "coste";
}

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
  const [theme, setTheme] = useState<"dark" | "light">("dark");
  const [activeSection, setActiveSection] = useState<SectionId>(getInitialSection);
  const [selectedProject, setSelectedProject] = useState<ProjectId | null>(null);
  const tabRefs = useRef<Partial<Record<SectionId, HTMLButtonElement | null>>>({});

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

  useEffect(() => {
    const handleHashChange = () => {
      const next = parseSectionHash(window.location.hash);
      if (next !== null) {
        setActiveSection(next);
      }
    };
    window.addEventListener("hashchange", handleHashChange);
    return () => window.removeEventListener("hashchange", handleHashChange);
  }, []);

  const selectTab = useCallback((id: SectionId, shouldFocus = false) => {
    setActiveSection(id);
    if (typeof window !== "undefined") {
      window.history.replaceState(null, "", `#${id}`);
    }
    const tabEl = tabRefs.current[id];
    if (tabEl) {
      if (shouldFocus) {
        tabEl.focus();
      }
      tabEl.scrollIntoView?.({ block: "nearest", inline: "nearest" });
    }
  }, []);

  const handleTabKeyDown = useCallback(
    (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
      const count = SECTION_TABS.length;
      let targetIndex: number | null = null;

      if (event.key === "ArrowRight") {
        targetIndex = (index + 1) % count;
      } else if (event.key === "ArrowLeft") {
        targetIndex = (index - 1 + count) % count;
      } else if (event.key === "Home") {
        targetIndex = 0;
      } else if (event.key === "End") {
        targetIndex = count - 1;
      }

      if (targetIndex === null) return;
      event.preventDefault();
      const targetTab = SECTION_TABS[targetIndex];
      if (targetTab) {
        selectTab(targetTab.id, true);
      }
    },
    [selectTab],
  );

  // Proyectos presentes en los datos ya cargados, en el orden en que aparecen.
  const availableProjects = useMemo(() => {
    const seen = new Set<ProjectId>();
    const ordered: ProjectId[] = [];
    const add = (project: ProjectId) => {
      if (!seen.has(project)) {
        seen.add(project);
        ordered.push(project);
      }
    };
    for (const row of costs.data?.items ?? []) add(row.project);
    for (const row of budgets.data?.items ?? []) add(row.project);
    for (const row of fallbacks.data?.items ?? []) add(row.project);
    for (const row of pii.data?.items ?? []) add(row.project);
    return ordered;
  }, [costs.data, budgets.data, fallbacks.data, pii.data]);

  const toggleTheme = useCallback(() => {
    setTheme((current) => (current === "dark" ? "light" : "dark"));
  }, []);

  const hasProjectFilter = selectedProject !== null;

  return (
    <div className="min-h-screen text-ink">
      <a href={`#${activeSection}`} className="skip-link">
        Saltar al contenido
      </a>

      <header className="mx-auto max-w-7xl px-4 pt-7 pb-3 sm:px-6">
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

        <KpiStrip
          evalRuns={evalRuns}
          costs={costs}
          budgets={budgets}
          pii={pii}
          hasProjectFilter={hasProjectFilter}
        />

        {availableProjects.length > 0 && (
          <div
            role="group"
            aria-label="Filtrar por proyecto"
            className="mt-4 flex flex-wrap items-center gap-2"
          >
            <span className="text-note font-medium text-muted">Proyecto:</span>
            <button
              type="button"
              aria-pressed={selectedProject === null}
              onClick={() => setSelectedProject(null)}
              className="filter-pill"
            >
              Todos
            </button>
            {availableProjects.map((project) => (
              <button
                key={project}
                type="button"
                aria-pressed={selectedProject === project}
                onClick={() => setSelectedProject(project)}
                className="filter-pill"
              >
                {PROJECT_LABELS[project]}
              </button>
            ))}
          </div>
        )}

        <div className="mt-4 border-b border-line pb-4">
          <div
            role="tablist"
            aria-label="Secciones del panel"
            className="tablist-bar glass-panel inline-flex rounded-full p-1"
          >
            {SECTION_TABS.map((tab, index) => {
              const isActive = activeSection === tab.id;
              return (
                <button
                  key={tab.id}
                  ref={(el) => {
                    tabRefs.current[tab.id] = el;
                  }}
                  type="button"
                  role="tab"
                  id={`tab-${tab.id}`}
                  aria-selected={isActive}
                  aria-controls={tab.id}
                  tabIndex={isActive ? 0 : -1}
                  onClick={() => selectTab(tab.id)}
                  onKeyDown={(event) => handleTabKeyDown(event, index)}
                  className="tab-pill"
                >
                  {tab.label}
                </button>
              );
            })}
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-4 pb-12 sm:px-6">
        <CostsSection
          data={costs.data}
          loading={costs.loading}
          error={costs.error}
          onRetry={costs.retry}
          active={activeSection === "coste"}
          selectedProject={selectedProject}
        />
        <BudgetsSection
          data={budgets.data}
          loading={budgets.loading}
          error={budgets.error}
          onRetry={budgets.retry}
          active={activeSection === "presupuesto"}
          selectedProject={selectedProject}
        />
        <FallbacksSection
          data={fallbacks.data}
          loading={fallbacks.loading}
          error={fallbacks.error}
          onRetry={fallbacks.retry}
          active={activeSection === "fallback"}
          selectedProject={selectedProject}
        />
        <EvalRunsSection
          data={evalRuns.data}
          loading={evalRuns.loading}
          error={evalRuns.error}
          onRetry={evalRuns.retry}
          active={activeSection === "eval-gate"}
          hasProjectFilter={hasProjectFilter}
        />
        <PiiSection
          data={pii.data}
          loading={pii.loading}
          error={pii.error}
          onRetry={pii.retry}
          active={activeSection === "datos-personales"}
          selectedProject={selectedProject}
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
