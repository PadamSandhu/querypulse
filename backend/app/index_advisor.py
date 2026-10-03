import re
from dataclasses import dataclass, field
from typing import Optional

from backend.app.models import ExistingIndexDef, IndexRecommendation, PlanNode

_TABLE_REF_RE = re.compile(
    r"\b(?:FROM|JOIN)\s+([a-zA-Z_][a-zA-Z0-9_]*)(?:\s+(?:AS\s+)?([a-zA-Z_][a-zA-Z0-9_]*))?",
    re.IGNORECASE,
)
_SELECT_RE = re.compile(r"\bSELECT\s+(.*?)\s+\bFROM\b", re.IGNORECASE | re.DOTALL)
_WHERE_RE = re.compile(
    r"\bWHERE\s+(.*?)(?:\bGROUP\s+BY\b|\bORDER\s+BY\b|\bLIMIT\b|\bHAVING\b|$)",
    re.IGNORECASE | re.DOTALL,
)
_ORDER_BY_RE = re.compile(
    r"\bORDER\s+BY\s+(.*?)(?:\bLIMIT\b|\bOFFSET\b|\bFETCH\b|$)",
    re.IGNORECASE | re.DOTALL,
)
_GROUP_BY_RE = re.compile(
    r"\bGROUP\s+BY\s+(.*?)(?:\bHAVING\b|\bORDER\s+BY\b|\bLIMIT\b|$)",
    re.IGNORECASE | re.DOTALL,
)
_EQ_PRED_RE = re.compile(
    r"(?:([a-zA-Z_][a-zA-Z0-9_]*)\.)?([a-zA-Z_][a-zA-Z0-9_]*)\s*(?:=|IS\s+NULL\b|IN\s*\()",
    re.IGNORECASE,
)
_RANGE_PRED_RE = re.compile(
    r"(?:([a-zA-Z_][a-zA-Z0-9_]*)\.)?([a-zA-Z_][a-zA-Z0-9_]*)\s*(?:>=|<=|<>|!=|>|<|\bBETWEEN\b)",
    re.IGNORECASE,
)
_QUALIFIED_COL_RE = re.compile(r"(?:([a-zA-Z_][a-zA-Z0-9_]*)\.)?([a-zA-Z_][a-zA-Z0-9_]*)")
_SQL_KEYWORDS = {
    "and",
    "or",
    "not",
    "null",
    "true",
    "false",
    "asc",
    "desc",
    "nulls",
    "first",
    "last",
    "distinct",
    "as",
    "case",
    "when",
    "then",
    "else",
    "end",
    "now",
    "current_timestamp",
    "count",
    "sum",
    "avg",
    "min",
    "max",
    "coalesce",
}


@dataclass
class _TableAccessProfile:
    table: str
    aliases: set[str] = field(default_factory=set)
    equality: list[str] = field(default_factory=list)
    sort: list[str] = field(default_factory=list)
    range_cols: list[str] = field(default_factory=list)
    include: list[str] = field(default_factory=list)
    impact_score: int = 0
    reasons: list[str] = field(default_factory=list)


def _append_unique(target: list[str], value: str) -> None:
    clean = value.strip().strip('"').strip("`")
    if not clean or clean.lower() in _SQL_KEYWORDS:
        return
    if clean not in target:
        target.append(clean)


def _strip_string_literals(expr: str) -> str:
    return re.sub(r"'[^']*'", "''", expr)


def _extract_predicates_from_expr(
    expr: str,
    alias_to_table: dict[str, str],
    default_table: Optional[str],
    profiles: dict[str, _TableAccessProfile],
) -> None:
    cleaned = _strip_string_literals(expr)

    for qualifier, col in _RANGE_PRED_RE.findall(cleaned):
        if col.lower() in _SQL_KEYWORDS:
            continue
        tbl = alias_to_table.get(qualifier, qualifier) if qualifier else default_table
        if tbl and tbl in profiles:
            _append_unique(profiles[tbl].range_cols, col)

    masked = _RANGE_PRED_RE.sub(" ", cleaned)
    for qualifier, col in _EQ_PRED_RE.findall(masked):
        if col.lower() in _SQL_KEYWORDS:
            continue
        tbl = alias_to_table.get(qualifier, qualifier) if qualifier else default_table
        if tbl and tbl in profiles:
            _append_unique(profiles[tbl].equality, col)


def _extract_sql_signals(
    sql: str,
    alias_to_table: dict[str, str],
    profiles: dict[str, _TableAccessProfile],
) -> None:
    tables_in_sql: list[str] = []
    for table_name, alias in _TABLE_REF_RE.findall(sql):
        if table_name not in profiles:
            profiles[table_name] = _TableAccessProfile(table=table_name, aliases={table_name})
        if table_name not in tables_in_sql:
            tables_in_sql.append(table_name)
        alias_to_table[table_name] = table_name
        if alias and alias.upper() not in ("WHERE", "ON", "JOIN", "INNER", "LEFT", "RIGHT", "GROUP", "ORDER", "LIMIT"):
            alias_to_table[alias] = table_name
            profiles[table_name].aliases.add(alias)

    default_table = tables_in_sql[0] if len(tables_in_sql) == 1 else (tables_in_sql[0] if tables_in_sql else None)

    where_match = _WHERE_RE.search(sql)
    if where_match:
        _extract_predicates_from_expr(where_match.group(1), alias_to_table, default_table, profiles)

    group_match = _GROUP_BY_RE.search(sql)
    if group_match:
        for item in group_match.group(1).split(","):
            m = _QUALIFIED_COL_RE.search(item.strip())
            if m:
                qualifier, col = m.groups()
                tbl = alias_to_table.get(qualifier, qualifier) if qualifier else default_table
                if tbl and tbl in profiles:
                    _append_unique(profiles[tbl].sort, col)

    order_match = _ORDER_BY_RE.search(sql)
    if order_match:
        for item in order_match.group(1).split(","):
            token = re.sub(r"\b(ASC|DESC|NULLS\s+FIRST|NULLS\s+LAST)\b", "", item, flags=re.IGNORECASE).strip()
            m = _QUALIFIED_COL_RE.search(token)
            if m:
                qualifier, col = m.groups()
                tbl = alias_to_table.get(qualifier, qualifier) if qualifier else default_table
                if tbl and tbl in profiles:
                    _append_unique(profiles[tbl].sort, col)

    select_match = _SELECT_RE.search(sql)
    if select_match:
        proj = select_match.group(1).strip()
        if proj != "*":
            for part in proj.split(","):
                expr = re.split(r"\bAS\b", part, flags=re.IGNORECASE)[0].strip()
                if "(" in expr or "*" in expr:
                    continue
                m = _QUALIFIED_COL_RE.match(expr)
                if m:
                    qualifier, col = m.groups()
                    tbl = alias_to_table.get(qualifier, qualifier) if qualifier else (
                        tables_in_sql[0] if len(tables_in_sql) == 1 else None
                    )
                    if tbl and tbl in profiles:
                        _append_unique(profiles[tbl].include, col)


def is_prefix_covered(
    key_columns: list[str],
    include_columns: list[str],
    existing_indexes: list[ExistingIndexDef],
    table: str,
) -> tuple[bool, Optional[str]]:
    if not key_columns:
        return False, None
    key_lower = [c.lower() for c in key_columns]
    inc_lower = {c.lower() for c in include_columns}

    for idx in existing_indexes:
        if idx.table.lower() != table.lower():
            continue
        idx_cols = [c.lower() for c in idx.columns]
        if len(idx_cols) < len(key_lower):
            continue
        if idx_cols[: len(key_lower)] == key_lower:
            idx_all = set(idx_cols) | {c.lower() for c in idx.include_columns}
            if not inc_lower or inc_lower.issubset(idx_all):
                return True, idx.name
    return False, None


def recommend_indexes(
    root: PlanNode,
    sql: Optional[str] = None,
    existing_indexes: Optional[list[ExistingIndexDef]] = None,
) -> list[IndexRecommendation]:
    existing = existing_indexes or []
    profiles: dict[str, _TableAccessProfile] = {}
    alias_to_table: dict[str, str] = {}

    def register_nodes(node: PlanNode) -> None:
        if node.relation:
            prof = profiles.setdefault(node.relation, _TableAccessProfile(table=node.relation, aliases={node.relation}))
            alias_to_table[node.relation] = node.relation
            if node.alias:
                alias_to_table[node.alias] = node.relation
                prof.aliases.add(node.alias)
        for child in node.children:
            register_nodes(child)

    register_nodes(root)

    def collect_node_signals(node: PlanNode, parent_sort_keys: list[str], parent_is_disk_sort: bool) -> None:
        if node.relation and node.relation in profiles:
            prof = profiles[node.relation]
            if node.filter_expr:
                _extract_predicates_from_expr(node.filter_expr, alias_to_table, node.relation, profiles)
            if node.index_cond:
                _extract_predicates_from_expr(node.index_cond, alias_to_table, node.relation, profiles)
            for out_col in node.output_columns:
                m = _QUALIFIED_COL_RE.match(out_col.strip())
                if m:
                    qual, col = m.groups()
                    if not qual or alias_to_table.get(qual, qual) == node.relation:
                        _append_unique(prof.include, col)

            for sk in parent_sort_keys:
                clean_sk = re.sub(r"\b(ASC|DESC|NULLS\s+FIRST|NULLS\s+LAST)\b", "", sk, flags=re.IGNORECASE).strip()
                m = _QUALIFIED_COL_RE.search(clean_sk)
                if m:
                    qual, col = m.groups()
                    if not qual or alias_to_table.get(qual, qual) == node.relation:
                        _append_unique(prof.sort, col)

            if node.node_type == "Seq Scan":
                prof.impact_score += 45 + min(30, node.rows_removed_by_filter // 200)
                if node.filter_expr:
                    prof.reasons.append("eliminates sequential table scan")
            elif node.node_type == "Index Scan" and node.rows_removed_by_filter > 100:
                prof.impact_score += 25
                prof.reasons.append("reduces post-index filter discards")
            elif node.node_type == "Index Only Scan" and node.heap_fetches > 100:
                prof.impact_score += 20
                prof.reasons.append("covers projection to cut heap fetches")

            if parent_is_disk_sort:
                prof.impact_score += 25
                prof.reasons.append("removes external disk sort")

        if node.hash_cond:
            for qual, col in _QUALIFIED_COL_RE.findall(_strip_string_literals(node.hash_cond)):
                if qual and qual in alias_to_table:
                    tbl = alias_to_table[qual]
                    if tbl in profiles:
                        _append_unique(profiles[tbl].equality, col)

        is_sort = node.node_type == "Sort"
        is_disk = is_sort and bool(
            (node.sort_method and "external" in node.sort_method.lower())
            or (node.sort_space_type and node.sort_space_type.lower() == "disk")
        )
        next_sort_keys = node.sort_key if is_sort else parent_sort_keys
        for child in node.children:
            collect_node_signals(child, next_sort_keys, is_disk or parent_is_disk_sort)

    collect_node_signals(root, [], False)

    if sql and sql.strip():
        _extract_sql_signals(sql, alias_to_table, profiles)

    recommendations: list[IndexRecommendation] = []
    seen_signatures: set[tuple[str, tuple[str, ...]]] = set()

    for table, prof in profiles.items():
        eq_cols = list(prof.equality)
        sort_cols = [c for c in prof.sort if c not in eq_cols]
        range_cols = [c for c in prof.range_cols if c not in eq_cols and c not in sort_cols]

        key_columns = eq_cols + sort_cols + range_cols
        if not key_columns:
            continue

        sig = (table.lower(), tuple(c.lower() for c in key_columns))
        if sig in seen_signatures:
            continue
        seen_signatures.add(sig)

        include_cols = [c for c in prof.include if c not in key_columns][:4]
        covered, covering_name = is_prefix_covered(key_columns, include_cols, existing, table)
        if covered:
            continue

        idx_suffix = "_".join(key_columns[:4])
        idx_name = f"idx_{table}_{idx_suffix}"[:63]
        key_sql = ", ".join(key_columns)
        ddl = f"CREATE INDEX CONCURRENTLY {idx_name} ON {table} ({key_sql})"
        if include_cols:
            ddl += f" INCLUDE ({', '.join(include_cols)})"
        ddl += ";"

        esr_parts: list[str] = []
        if eq_cols:
            esr_parts.append(f"Equality ({', '.join(eq_cols)})")
        if sort_cols:
            esr_parts.append(f"Sort ({', '.join(sort_cols)})")
        if range_cols:
            esr_parts.append(f"Range ({', '.join(range_cols)})")
        if include_cols:
            esr_parts.append(f"Include ({', '.join(include_cols)})")

        base_score = prof.impact_score if prof.impact_score > 0 else 40
        score = min(99, base_score + len(eq_cols) * 5 + (5 if sort_cols else 0) + (5 if include_cols else 0))
        impact = "High" if score >= 70 else ("Medium" if score >= 45 else "Low")
        reason_detail = "; ".join(dict.fromkeys(prof.reasons)) if prof.reasons else "matches query access path"

        recommendations.append(
            IndexRecommendation(
                id=f"rec-{table}-{len(recommendations) + 1}",
                table=table,
                equality_columns=eq_cols,
                sort_columns=sort_cols,
                range_columns=range_cols,
                include_columns=include_cols,
                key_columns=key_columns,
                ddl=ddl,
                rationale=f"ESR order: {' -> '.join(esr_parts)}; {reason_detail}.",
                estimated_impact=impact,
                score=score,
                covered_by_existing=False,
                covering_index_name=covering_name,
            )
        )

    recommendations.sort(key=lambda r: r.score, reverse=True)
    return recommendations
