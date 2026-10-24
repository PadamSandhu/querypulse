import re
from typing import Optional

from backend.app.models import (
    ColumnDef,
    ExistingIndexDef,
    SchemaDiffReport,
    SchemaDriftItem,
    SchemaSnapshotInput,
    TableSchema,
)

_VARCHAR_RE = re.compile(r"^(?:var)?char(?:acter\s+varying)?\s*\((\d+)\)$", re.IGNORECASE)
_NUMERIC_RE = re.compile(r"^(?:numeric|decimal)\s*\((\d+)(?:\s*,\s*(\d+))?\)$", re.IGNORECASE)

_INT_WIDTH = {
    "smallint": 2,
    "int2": 2,
    "integer": 4,
    "int": 4,
    "int4": 4,
    "bigint": 8,
    "int8": 8,
}

_FLOAT_WIDTH = {
    "real": 4,
    "float4": 4,
    "double precision": 8,
    "float8": 8,
}


def _classify_type_change(before_type: str, after_type: str) -> Optional[str]:
    b = " ".join(before_type.strip().lower().split())
    a = " ".join(after_type.strip().lower().split())
    if b == a:
        return None

    if b in _INT_WIDTH and a in _INT_WIDTH:
        if _INT_WIDTH[a] < _INT_WIDTH[b]:
            return "column_narrowed"
        if _INT_WIDTH[a] > _INT_WIDTH[b]:
            return "column_widened"

    if b in _FLOAT_WIDTH and a in _FLOAT_WIDTH:
        return "column_narrowed" if _FLOAT_WIDTH[a] < _FLOAT_WIDTH[b] else "column_widened"

    bm = _VARCHAR_RE.match(b)
    am = _VARCHAR_RE.match(a)
    if bm and am:
        blen, alen = int(bm.group(1)), int(am.group(1))
        if alen < blen:
            return "column_narrowed"
        if alen > blen:
            return "column_widened"
    if b == "text" and am:
        return "column_narrowed"
    if bm and a == "text":
        return "column_widened"

    bn = _NUMERIC_RE.match(b)
    an = _NUMERIC_RE.match(a)
    if bn and an:
        bp, bs = int(bn.group(1)), int(bn.group(2) or 0)
        ap, as_ = int(an.group(1)), int(an.group(2) or 0)
        if ap < bp or as_ < bs:
            return "column_narrowed"
        if ap > bp or as_ > bs:
            return "column_widened"

    if "timestamptz" in b and "timestamp" in a and "tz" not in a and "time zone" not in a:
        return "column_narrowed"

    return "column_narrowed"


def _format_index(idx: ExistingIndexDef) -> str:
    cols = ", ".join(idx.columns)
    inc = f" INCLUDE ({', '.join(idx.include_columns)})" if idx.include_columns else ""
    uniq = "UNIQUE " if idx.unique else ""
    pred = f" WHERE {idx.predicate}" if idx.predicate else ""
    return f"{uniq}({cols}){inc}{pred}"


def diff_schemas(
    baseline: SchemaSnapshotInput,
    candidate: SchemaSnapshotInput,
) -> SchemaDiffReport:
    items: list[SchemaDriftItem] = []

    base_tables: dict[str, TableSchema] = {t.name: t for t in baseline.tables}
    cand_tables: dict[str, TableSchema] = {t.name: t for t in candidate.tables}

    for tname, btable in base_tables.items():
        if tname not in cand_tables:
            items.append(
                SchemaDriftItem(
                    category="table_dropped",
                    severity="critical",
                    table=tname,
                    object_name=tname,
                    before_value="present",
                    after_value="dropped",
                    detail=f"Table {tname} was removed in candidate schema.",
                )
            )
            continue

        ctable = cand_tables[tname]
        bcols: dict[str, ColumnDef] = {c.name: c for c in btable.columns}
        ccols: dict[str, ColumnDef] = {c.name: c for c in ctable.columns}

        for cname, bcol in bcols.items():
            if cname not in ccols:
                items.append(
                    SchemaDriftItem(
                        category="column_dropped",
                        severity="critical",
                        table=tname,
                        object_name=cname,
                        before_value=bcol.data_type,
                        after_value="dropped",
                        detail=f"Column {tname}.{cname} was dropped.",
                    )
                )
                continue

            ccol = ccols[cname]
            change_kind = _classify_type_change(bcol.data_type, ccol.data_type)
            if change_kind == "column_narrowed":
                items.append(
                    SchemaDriftItem(
                        category="column_narrowed",
                        severity="critical",
                        table=tname,
                        object_name=cname,
                        before_value=bcol.data_type,
                        after_value=ccol.data_type,
                        detail=f"Column {tname}.{cname} narrowed from {bcol.data_type} to {ccol.data_type}, risking truncation or overflow.",
                    )
                )
            elif change_kind == "column_widened":
                items.append(
                    SchemaDriftItem(
                        category="column_widened",
                        severity="info",
                        table=tname,
                        object_name=cname,
                        before_value=bcol.data_type,
                        after_value=ccol.data_type,
                        detail=f"Column {tname}.{cname} widened from {bcol.data_type} to {ccol.data_type}.",
                    )
                )

            if bcol.nullable != ccol.nullable:
                tightened = bcol.nullable and not ccol.nullable
                items.append(
                    SchemaDriftItem(
                        category="nullable_changed",
                        severity="warning" if tightened else "info",
                        table=tname,
                        object_name=cname,
                        before_value="NULL" if bcol.nullable else "NOT NULL",
                        after_value="NULL" if ccol.nullable else "NOT NULL",
                        detail=(
                            f"Column {tname}.{cname} became NOT NULL (may require table validation scan)."
                            if tightened
                            else f"Column {tname}.{cname} relaxed to allow NULL."
                        ),
                    )
                )

        for cname, ccol in ccols.items():
            if cname not in bcols:
                items.append(
                    SchemaDriftItem(
                        category="column_added",
                        severity="info",
                        table=tname,
                        object_name=cname,
                        before_value=None,
                        after_value=ccol.data_type,
                        detail=f"Added column {tname}.{cname} ({ccol.data_type}).",
                    )
                )

        bidxs: dict[str, ExistingIndexDef] = {i.name: i for i in btable.indexes}
        cidxs: dict[str, ExistingIndexDef] = {i.name: i for i in ctable.indexes}

        for iname, bidx in bidxs.items():
            if iname not in cidxs:
                items.append(
                    SchemaDriftItem(
                        category="index_dropped",
                        severity="critical",
                        table=tname,
                        object_name=iname,
                        before_value=_format_index(bidx),
                        after_value="dropped",
                        detail=f"Index {iname} on {tname} was dropped; queries relying on ({', '.join(bidx.columns)}) may regress to sequential scans.",
                    )
                )
            else:
                cidx = cidxs[iname]
                if (
                    bidx.columns != cidx.columns
                    or bidx.include_columns != cidx.include_columns
                    or bidx.unique != cidx.unique
                    or (bidx.predicate or "") != (cidx.predicate or "")
                ):
                    items.append(
                        SchemaDriftItem(
                            category="index_modified",
                            severity="warning",
                            table=tname,
                            object_name=iname,
                            before_value=_format_index(bidx),
                            after_value=_format_index(cidx),
                            detail=f"Index {iname} definition changed on {tname}.",
                        )
                    )

        for iname, cidx in cidxs.items():
            if iname not in bidxs:
                items.append(
                    SchemaDriftItem(
                        category="index_added",
                        severity="info",
                        table=tname,
                        object_name=iname,
                        before_value=None,
                        after_value=_format_index(cidx),
                        detail=f"Added index {iname} on {tname}.",
                    )
                )

    for tname, ctable in cand_tables.items():
        if tname not in base_tables:
            items.append(
                SchemaDriftItem(
                    category="table_added",
                    severity="info",
                    table=tname,
                    object_name=tname,
                    before_value=None,
                    after_value="created",
                    detail=f"Added table {tname} with {len(ctable.columns)} columns.",
                )
            )

        leading_indexed = {idx.columns[0].lower() for idx in ctable.indexes if idx.columns}
        for col in ctable.columns:
            if col.references_table and col.name.lower() not in leading_indexed:
                items.append(
                    SchemaDriftItem(
                        category="missing_fk_index",
                        severity="warning",
                        table=tname,
                        object_name=col.name,
                        before_value=f"FK -> {col.references_table}.{col.references_column or 'id'}",
                        after_value="unindexed",
                        detail=(
                            f"Foreign key {tname}.{col.name} -> {col.references_table} has no leading B-tree index; "
                            "parent deletes and join lookups may trigger full table scans."
                        ),
                    )
                )

    severity_rank = {"critical": 0, "warning": 1, "info": 2}
    items.sort(key=lambda item: (severity_rank[item.severity], item.table, item.object_name))

    return SchemaDiffReport(
        baseline_label=baseline.label,
        candidate_label=candidate.label,
        breaking_count=sum(1 for i in items if i.severity == "critical"),
        warning_count=sum(1 for i in items if i.severity == "warning"),
        info_count=sum(1 for i in items if i.severity == "info"),
        items=items,
    )
