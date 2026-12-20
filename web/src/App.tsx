import type { PanelExport } from "./contract";

const SCHEMA_VERSION: PanelExport["schema_version"] = "1.0";

/** Esqueleto de T7. Las cinco secciones llegan en T11. */
export function App() {
  return (
    <main className="mx-auto max-w-5xl p-6">
      <h1 className="text-2xl font-semibold">LLMGate</h1>
      <p>Contrato de datos {SCHEMA_VERSION}</p>
    </main>
  );
}
