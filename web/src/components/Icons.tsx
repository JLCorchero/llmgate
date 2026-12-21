import type { BudgetRow, ExperimentResult } from "../contract";

/** Icono decorativo propio de LLMGate: compuerta geométrica con paso controlado. */
export function BrandGateIcon() {
  return (
    <svg
      width="32"
      height="32"
      viewBox="0 0 32 32"
      fill="none"
      aria-hidden="true"
      focusable="false"
      className="shrink-0"
    >
      <rect
        x="1"
        y="1"
        width="30"
        height="30"
        rx="7"
        stroke="currentColor"
        strokeOpacity="0.35"
        strokeWidth="1.5"
      />
      {/* Pilares laterales de la compuerta */}
      <path
        d="M9 8V24M23 8V24"
        stroke="currentColor"
        strokeWidth="2.2"
        strokeLinecap="round"
      />
      {/* Paso controlado en color de acento */}
      <path
        d="M6.5 16H14.5M17.5 16H25.5"
        stroke="var(--color-accent)"
        strokeWidth="2.2"
        strokeLinecap="round"
      />
      <rect
        x="13.5"
        y="12.5"
        width="5"
        height="7"
        rx="1.5"
        stroke="var(--color-accent)"
        strokeWidth="1.8"
      />
    </svg>
  );
}

export function SunIcon() {
  return (
    <svg
      width="16"
      height="16"
      viewBox="0 0 16 16"
      fill="none"
      aria-hidden="true"
      focusable="false"
      className="shrink-0"
    >
      <circle cx="8" cy="8" r="3" stroke="currentColor" strokeWidth="1.5" />
      <path
        d="M8 1.5V3M8 13V14.5M1.5 8H3M13 8H14.5M3.4 3.4L4.46 4.46M11.54 11.54L12.6 12.6M12.6 3.4L11.54 4.46M4.46 11.54L3.4 12.6"
        stroke="currentColor"
        strokeWidth="1.4"
        strokeLinecap="round"
      />
    </svg>
  );
}

export function MoonIcon() {
  return (
    <svg
      width="16"
      height="16"
      viewBox="0 0 16 16"
      fill="none"
      aria-hidden="true"
      focusable="false"
      className="shrink-0"
    >
      <path
        d="M13.2 9.8A5.5 5.5 0 0 1 6.2 2.8a5.5 5.5 0 1 0 7 7Z"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinejoin="round"
      />
    </svg>
  );
}

interface VerdictIconProps {
  verdict: ExperimentResult["verdict"];
}

/** Forma distinta por veredicto para no depender solo del color. */
export function VerdictIcon({ verdict }: VerdictIconProps) {
  if (verdict === "PASS") {
    return (
      <svg
        width="13"
        height="13"
        viewBox="0 0 12 12"
        fill="none"
        aria-hidden="true"
        focusable="false"
        className="shrink-0"
      >
        <path
          d="M2 6.5L4.8 9.2L10 2.8"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    );
  }
  if (verdict === "FAIL") {
    return (
      <svg
        width="13"
        height="13"
        viewBox="0 0 12 12"
        fill="none"
        aria-hidden="true"
        focusable="false"
        className="shrink-0"
      >
        <path
          d="M2.6 2.6L9.4 9.4M9.4 2.6L2.6 9.4"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
        />
      </svg>
    );
  }
  return (
    <svg
      width="13"
      height="13"
      viewBox="0 0 12 12"
      fill="none"
      aria-hidden="true"
      focusable="false"
      className="shrink-0"
    >
      <path
        d="M6 1.2L10.8 6L6 10.8L1.2 6Z"
        stroke="currentColor"
        strokeWidth="1.4"
        strokeLinejoin="round"
      />
      <path d="M4.2 6H7.8" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
    </svg>
  );
}

interface BudgetStatusIconProps {
  status: BudgetRow["status"];
}

/** Forma distinta por estado de presupuesto para lectura segura con daltonismo. */
export function BudgetStatusIcon({ status }: BudgetStatusIconProps) {
  if (status === "ok") {
    return (
      <svg
        width="12"
        height="12"
        viewBox="0 0 12 12"
        fill="none"
        aria-hidden="true"
        focusable="false"
        className="shrink-0"
      >
        <circle cx="6" cy="6" r="4" fill="currentColor" />
      </svg>
    );
  }
  if (status === "warning") {
    return (
      <svg
        width="12"
        height="12"
        viewBox="0 0 12 12"
        fill="none"
        aria-hidden="true"
        focusable="false"
        className="shrink-0"
      >
        <path
          d="M6 1.6L10.8 10H1.2L6 1.6Z"
          stroke="currentColor"
          strokeWidth="1.5"
          strokeLinejoin="round"
        />
      </svg>
    );
  }
  if (status === "exceeded") {
    return (
      <svg
        width="12"
        height="12"
        viewBox="0 0 12 12"
        fill="none"
        aria-hidden="true"
        focusable="false"
        className="shrink-0"
      >
        <rect x="1.8" y="1.8" width="8.4" height="8.4" rx="1" stroke="currentColor" strokeWidth="1.4" />
        <path
          d="M4.1 4.1L7.9 7.9M7.9 4.1L4.1 7.9"
          stroke="currentColor"
          strokeWidth="1.4"
          strokeLinecap="round"
        />
      </svg>
    );
  }
  return (
    <svg
      width="12"
      height="12"
      viewBox="0 0 12 12"
      fill="none"
      aria-hidden="true"
      focusable="false"
      className="shrink-0"
    >
      <circle cx="6" cy="6" r="4" stroke="currentColor" strokeWidth="1.4" strokeDasharray="2 2" />
    </svg>
  );
}

/** Aspa para los cuadrados fallidos en la cuadrícula de casos del experimento. */
export function FailedCaseIcon() {
  return (
    <svg
      viewBox="0 0 12 12"
      fill="none"
      aria-hidden="true"
      focusable="false"
      className="block h-full w-full"
    >
      <path
        d="M2.5 2.5L9.5 9.5M9.5 2.5L2.5 9.5"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
      />
    </svg>
  );
}
