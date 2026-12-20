import type { BudgetRow, ExperimentResult } from "../contract";
import {
  ORIGIN_LABELS,
  VERDICT_LABELS,
  budgetStatusLabel,
  provenanceLabel,
} from "../lib/labels";

interface OriginBadgeProps {
  origin: BudgetRow["origin"];
}

export function OriginBadge({ origin }: OriginBadgeProps) {
  if (origin === "simulated") {
    return (
      <span className="pattern-simulated inline-block border border-[#12283c] bg-white px-2 py-0.5 text-xs font-semibold text-[#12283c] whitespace-nowrap">
        {ORIGIN_LABELS.simulated}
      </span>
    );
  }
  return (
    <span className="inline-block border border-[#c9d5de] bg-[#eef2f5] px-2 py-0.5 text-xs font-medium text-[#12283c] whitespace-nowrap">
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
          ? "inline-block border border-[#805300] bg-white px-2 py-0.5 text-xs font-semibold text-[#805300] whitespace-nowrap"
          : "inline-block border border-transparent text-xs text-[#4a6072] whitespace-nowrap"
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
  PASS: "border-[#1f6b45] text-[#1f6b45] bg-white",
  FAIL: "border-[#a62b1f] text-[#a62b1f] bg-white",
  INCONCLUSIVE: "border-[#805300] text-[#805300] bg-white",
};

export function VerdictBadge({ verdict, large = false }: VerdictBadgeProps) {
  const size = large ? "px-2.5 py-1 text-sm" : "px-2 py-0.5 text-xs";
  return (
    <span
      className={`inline-block border font-semibold whitespace-nowrap ${size} ${VERDICT_COLORS[verdict]}`}
    >
      {VERDICT_LABELS[verdict]}
    </span>
  );
}

interface BudgetStatusBadgeProps {
  status: BudgetRow["status"];
}

const BUDGET_COLORS: Record<NonNullable<BudgetRow["status"]>, string> = {
  ok: "border-[#1f6b45] text-[#1f6b45] bg-white",
  warning: "border-[#805300] text-[#805300] bg-white",
  exceeded: "border-[#a62b1f] text-[#a62b1f] bg-white",
};

export function BudgetStatusBadge({ status }: BudgetStatusBadgeProps) {
  const color =
    status === null ? "border-[#c9d5de] text-[#4a6072] bg-white" : BUDGET_COLORS[status];
  return (
    <span className={`inline-block border px-2 py-0.5 text-xs font-semibold whitespace-nowrap ${color}`}>
      {budgetStatusLabel(status)}
    </span>
  );
}
