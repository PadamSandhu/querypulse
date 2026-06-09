import clsx from "clsx";
import { DiagnosticFinding, PlanNode } from "../types";

export interface FlatPlanRow {
  node: PlanNode;
  depth: number;
  hasChildren: boolean;
}

export function flattenPlanTree(root: PlanNode): FlatPlanRow[] {
  const rows: FlatPlanRow[] = [];
  function walk(node: PlanNode, depth: number) {
    rows.push({
      node,
      depth,
      hasChildren: node.children.length > 0,
    });
    for (const child of node.children) {
      walk(child, depth + 1);
    }
  }
  walk(root, 0);
  return rows;
}

export function computeHeatRatio(exclusiveTimeMs: number, totalTimeMs: number): number {
  if (totalTimeMs <= 0) {
    return 0;
  }
  return Math.min(1, Math.max(0, exclusiveTimeMs / totalTimeMs));
}

export function getHeatLevel(ratio: number): "hot" | "warm" | "cool" {
  if (ratio >= 0.35) {
    return "hot";
  }
  if (ratio >= 0.15) {
    return "warm";
  }
  return "cool";
}

export function formatSkewBadge(skew: number): {
  label: string;
  level: "critical" | "warning" | "ok";
} {
  if (skew >= 50 || (skew > 0 && skew <= 0.02)) {
    return { label: `${skew}x skew`, level: "critical" };
  }
  if (skew >= 10 || (skew > 0 && skew <= 0.1)) {
    return { label: `${skew}x skew`, level: "warning" };
  }
  return { label: `${skew}x est`, level: "ok" };
}

export function PlanTreeCanvas() {
  return <section className="panel plan-tree-panel" />;
}
