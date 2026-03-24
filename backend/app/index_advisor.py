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


