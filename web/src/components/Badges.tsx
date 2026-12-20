import type { BudgetRow, ExperimentResult } from "../contract";
import {
  ORIGIN_LABELS,
  VERDICT_LABELS,
  budgetStatusLabel,
  provenanceLabel,
} from "../lib/labels";
import { BudgetStatusIcon, VerdictIcon } from "./Icons";

interface OriginBadgeProps {
  origin: BudgetRow["origin"];
}

export function OriginBadge({ origin }: OriginBadgeProps) {
  if (origin === "simulated") {
    return (
      <span className="pattern-simulated inline-flex items-center rounded-sm border border-line-strong bg-elevated px-2 py-0.5 text-note font-semibold text-ink whitespace-nowrap">
        {ORIGIN_LABELS.simulated}
      </span>
    );
  }
  return (
    <span className="inline-flex items-center rounded-sm border border-line bg-elevated px-2 py-0.5 text-note font-medium text-ink whitespace-nowrap">
      {ORIGIN_LABELS.real}
    </span>
  );
}

interface ProvenanceBadgeProps {
  provenance: BudgetRow["provenance"];
}

export function ProvenanceBadge({ provenance }: ProvenanceBadgeProps) {
  const isTestSession = provenance === "test_session";
  return (
    <span
      className={
        isTestSession
          ? "inline-flex items-center rounded-sm border border-warn bg-warn-bg px-2 py-0.5 text-note font-semibold text-warn whitespace-nowrap"
          : "inline-flex items-center text-note text-muted whitespace-nowrap"
      }
    >
      {provenanceLabel(provenance)}
    </span>
  );
}

interface VerdictBadgeProps {
  verdict: ExperimentResult["verdict"];
  large?: boolean;
}

const VERDICT_COLORS: Record<ExperimentResult["verdict"], string> = {
  PASS: "border-pass text-pass bg-pass-bg",
  FAIL: "border-fail text-fail bg-fail-bg",
  INCONCLUSIVE: "border-warn text-warn bg-warn-bg",
};

export function VerdictBadge({ verdict, large = false }: VerdictBadgeProps) {
  const size = large ? "px-2.5 py-1 text-sm" : "px-2 py-0.5 text-note";
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-sm border font-semibold whitespace-nowrap ${size} ${VERDICT_COLORS[verdict]}`}
    >
      <VerdictIcon verdict={verdict} />
      <span>{VERDICT_LABELS[verdict]}</span>
    </span>
  );
}

interface BudgetStatusBadgeProps {
  status: BudgetRow["status"];
}

const BUDGET_COLORS: Record<NonNullable<BudgetRow["status"]>, string> = {
  ok: "border-pass text-pass bg-pass-bg",
  warning: "border-warn text-warn bg-warn-bg",
  exceeded: "border-fail text-fail bg-fail-bg",
};

export function BudgetStatusBadge({ status }: BudgetStatusBadgeProps) {
  const color =
    status === null ? "border-line-strong text-muted bg-elevated" : BUDGET_COLORS[status];
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-sm border px-2 py-0.5 text-note font-semibold whitespace-nowrap ${color}`}
    >
      <BudgetStatusIcon status={status} />
      <span>{budgetStatusLabel(status)}</span>
    </span>
  );
}
