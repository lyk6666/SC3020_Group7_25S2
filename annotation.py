"""
annotation.py
Parses QEP and AQP data and generates natural-language annotations that map
query plan operators back to SQL query components.

Key responsibilities
--------------------
* Walk / flatten the PostgreSQL EXPLAIN JSON plan tree.
* For every significant operator in the QEP generate a human-readable
  annotation that explains *what* it does and *why* it was chosen over
  the alternatives visible in the AQPs.
* Return a list of annotation dicts that the GUI can display and link
  back to specific tokens in the original SQL text.
"""


# ═══════════════════════════════════════════════════════════════════ Helpers

def get_total_cost(plan_json):
    """Return the root-node Total Cost from an EXPLAIN JSON result."""
    if not plan_json:
        return float("inf")
    return plan_json[0]["Plan"]["Total Cost"]


def _walk_plan(node, nodes):
    """
    Depth-first traversal of a plan node tree.
    Appends one processed-info dict per node to *nodes*.
    The raw child list (``"plans"``) is preserved so that callers can
    inspect grandchildren without re-parsing the tree.
    """
    info = {
        "node_type":          node.get("Node Type", ""),
        "total_cost":         node.get("Total Cost", 0),
        "startup_cost":       node.get("Startup Cost", 0),
        "plan_rows":          node.get("Plan Rows", 0),
        "plan_width":         node.get("Plan Width", 0),
        "relation_name":      node.get("Relation Name", ""),
        "alias":              node.get("Alias", ""),
        "join_type":          node.get("Join Type", ""),
        "filter":             node.get("Filter", ""),
        "index_name":         node.get("Index Name", ""),
        "index_cond":         node.get("Index Cond", ""),
        "hash_cond":          node.get("Hash Cond", ""),
        "merge_cond":         node.get("Merge Cond", ""),
        "join_filter":        node.get("Join Filter", ""),
        "sort_key":           node.get("Sort Key", []),
        "sort_method":        node.get("Sort Method", ""),
        "group_key":          node.get("Group Key", []),
        "output":             node.get("Output", []),
        "parent_relationship":node.get("Parent Relationship", ""),
        "strategy":           node.get("Strategy", ""),
        "partial_mode":       node.get("Partial Mode", ""),
        "subplan_name":       node.get("Subplan Name", ""),
        "recheck_cond":       node.get("Recheck Cond", ""),
        # Raw child list kept for NL-join condition extraction and
        # Bitmap Heap Scan → Bitmap Index Scan index-info lookup.
        "plans":              node.get("Plans", []),
    }
    nodes.append(info)
    for child in node.get("Plans", []):
        _walk_plan(child, nodes)


def extract_plan_info(plan_json):
    """Flatten the plan tree into a list of info dicts (DFS order)."""
    nodes = []
    if not plan_json:
        return nodes
    _walk_plan(plan_json[0]["Plan"], nodes)
    return nodes


# ─────────────────────────────────────────── Formatting helpers

def _label(relation, alias):
    """Return ``'customer (C)'`` or just ``'customer'``."""
    if alias and alias != relation:
        return f"{relation} ({alias})"
    return relation


def _cost_str(cost):
    """Human-readable cost: ``'1.2M'``, ``'45.3K'``, or ``'123.4'``."""
    if cost >= 1_000_000:
        return f"{cost / 1_000_000:.2f}M"
    if cost >= 10_000:
        return f"{cost / 1_000:.1f}K"
    return f"{cost:.1f}"


def _ratio_phrase(alt_cost, qep_cost):
    """
    Return e.g. ``'~5x more expensive'`` or ``'1.8x more expensive'``.
    Returns empty string when *qep_cost* is zero.
    """
    if qep_cost <= 0:
        return ""
    ratio = alt_cost / qep_cost
    if ratio > 10:
        return f"~{ratio:.0f}x more expensive"
    return f"{ratio:.1f}x more expensive"


def _strip_parens(s):
    """Remove balanced outer parentheses from a condition string."""
    s = s.strip()
    while s.startswith("(") and s.endswith(")"):
        s = s[1:-1].strip()
    return s


# ═══════════════════════════════════════════════════════════ Scan annotations

# Node types that represent table/index access
SCAN_TYPES = {
    "Seq Scan",
    "Index Scan",
    "Index Only Scan",
    "Bitmap Heap Scan",
    "Bitmap Index Scan",
    "Tid Scan",
}

# Only these types get a top-level scan annotation.
# Bitmap Index Scan is always a child of Bitmap Heap Scan, so it is
# folded into the parent's annotation rather than annotated separately.
PRIMARY_SCAN_TYPES = {
    "Seq Scan",
    "Index Scan",
    "Index Only Scan",
    "Bitmap Heap Scan",
    "Tid Scan",
}

SCAN_EXPLANATIONS = {
    "Seq Scan":         "reads every row in the table sequentially (full table scan)",
    "Index Scan":       "uses an index to locate matching rows, then fetches those rows from the heap",
    "Index Only Scan":  "retrieves all required data directly from the index without visiting the heap",
    "Bitmap Heap Scan": "uses an index to build a bitmap of matching pages, then fetches only those pages — efficient for moderate selectivity",
    "Tid Scan":         "fetches rows directly by physical row-ID (TID); typically produced by WHERE ctid = …",
}


def _get_bitmap_child_info(node):
    """
    Return (index_name, index_cond) from the Bitmap Index Scan child of
    a Bitmap Heap Scan node.  *node* is a processed info dict whose
    ``"plans"`` field holds the raw JSON children.
    """
    for child in node.get("plans", []):
        if child.get("Node Type") == "Bitmap Index Scan":
            return (
                child.get("Index Name", ""),
                child.get("Index Cond", "") or child.get("Recheck Cond", ""),
            )
    return "", ""


def _scan_reason(scan_type, node, alternatives):
    """
    Return a sentence explaining *why* this scan type was chosen.

    *alternatives* – list of dicts from ``_collect_scan_alternatives``:
        {"type": str, "cost": float (node-level), "plan_cost": float (whole plan)}
    """
    node_cost = node["total_cost"]

    if scan_type == "Seq Scan":
        # Separate index-based alternatives from bitmap ones
        index_alts = [
            a for a in alternatives
            if a["type"] in ("Index Scan", "Index Only Scan", "Bitmap Heap Scan")
        ]
        if not index_alts:
            return (
                "No suitable index exists on the accessed column(s), "
                "so a full sequential scan is the only viable option."
            )

        cheapest = min(index_alts, key=lambda a: a["plan_cost"])
        plan_ratio = cheapest["plan_cost"] / node_cost if node_cost > 0 else float("inf")

        if plan_ratio >= 1.0:
            # The alternative plan is at least as expensive — seq scan is correct
            if cheapest["cost"] < node_cost:
                # The index scan node itself looks cheaper, but the full plan is not
                return (
                    f"Although the {cheapest['type']} node alone costs "
                    f"{_cost_str(cheapest['cost'])}, the overall plan using it costs "
                    f"{_cost_str(cheapest['plan_cost'])} "
                    f"({_ratio_phrase(cheapest['plan_cost'], node_cost)}) "
                    f"because index scans are typically paired with a Nested Loop that "
                    f"invokes the scan once per outer row, multiplying the cost."
                )
            return (
                "A large fraction of the table is expected to match, making a single "
                "sequential pass more efficient than repeated index lookups."
            )
        # Alternative plan is cheaper — explain it
        return (
            f"An alternative plan using {cheapest['type']} on this table costs "
            f"{_cost_str(cheapest['plan_cost'])} overall, which is lower."
        )

    if scan_type in ("Index Scan", "Index Only Scan"):
        seq_alts = [a for a in alternatives if a["type"] == "Seq Scan"]
        if seq_alts:
            cheapest_seq = min(seq_alts, key=lambda a: a["plan_cost"])
            return (
                f"The index efficiently locates only the matching rows without reading "
                f"the entire table. A Seq Scan plan would cost "
                f"{_cost_str(cheapest_seq['plan_cost'])} overall."
            )
        return (
            "The index efficiently locates only the relevant rows, "
            "avoiding a full table scan."
        )

    if scan_type == "Bitmap Heap Scan":
        return (
            "Bitmap scan batches page fetches to avoid random I/O; "
            "it is typically chosen when a moderate number of rows match the predicate."
        )

    if scan_type == "Tid Scan":
        return "Direct TID lookup — the query explicitly filters on physical row location."

    return ""


def _build_scan_annotations(qep_nodes, aqps):
    """
    Build one annotation per primary scan node in the QEP.
    Bitmap Index Scan nodes are intentionally skipped here because their
    information is folded into the parent Bitmap Heap Scan annotation.
    """
    annotations = []

    for node in qep_nodes:
        if node["node_type"] not in PRIMARY_SCAN_TYPES:
            continue

        relation  = node["relation_name"]
        alias     = node["alias"]
        scan_type = node["node_type"]
        label     = _label(relation, alias)
        cost      = node["total_cost"]
        rows      = node["plan_rows"]

        explanation = SCAN_EXPLANATIONS.get(scan_type, "")
        desc = (
            f'{scan_type} on "{label}" — {explanation}. '
            f"Estimated {rows:,} rows, cost {_cost_str(cost)}."
        )

        # ── Predicate details ──────────────────────────────────────────────
        if node["filter"]:
            desc += f' Filter: {node["filter"]}.'
        if node["recheck_cond"]:
            desc += f' Recheck condition: {node["recheck_cond"]}.'

        # ── Index details (Index Scan / Index Only Scan) ───────────────────
        if scan_type in ("Index Scan", "Index Only Scan"):
            if node["index_name"]:
                desc += f' Index used: {node["index_name"]}.'
            if node["index_cond"]:
                desc += f' Index condition: {node["index_cond"]}.'

        # ── Index details (Bitmap Heap Scan — from child Bitmap Index Scan) ─
        if scan_type == "Bitmap Heap Scan":
            idx_name, idx_cond = _get_bitmap_child_info(node)
            if idx_name:
                desc += f' Index used: {idx_name}.'
            if idx_cond:
                desc += f' Index condition: {idx_cond}.'

        # ── Why this scan was chosen ───────────────────────────────────────
        alternatives = _collect_scan_alternatives(relation, scan_type, aqps)
        reason = _scan_reason(scan_type, node, alternatives)
        if reason:
            desc += f" {reason}"

        # ── Alternative summary ────────────────────────────────────────────
        if alternatives:
            parts = [
                f"{a['type']} (node cost: {_cost_str(a['cost'])}, "
                f"plan cost: {_cost_str(a['plan_cost'])})"
                for a in alternatives
            ]
            desc += " Alternatives considered: " + "; ".join(parts) + "."

        # ── SQL keywords to highlight ──────────────────────────────────────
        sql_keywords = []
        if relation and len(relation) > 1:
            sql_keywords.append(relation)

        annotations.append({
            "target":       "scan",
            "relation":     relation,
            "alias":        alias or "",
            "description":  desc,
            "sql_keywords": sql_keywords,
        })

    return annotations


def _collect_scan_alternatives(relation, current_type, aqps):
    """
    For a given table, find every *different* scan type that appears in any
    AQP.  For each distinct alternative type keep only the AQP with the
    lowest overall plan cost (so the comparison is maximally charitable to
    the alternative).

    Returns a list of dicts:
        {"type": str, "cost": float (node-level), "plan_cost": float (whole-plan)}
    """
    best_by_type: dict = {}   # type_name -> best dict

    for aqp in aqps:
        if not aqp.get("plan"):
            continue
        plan_cost = get_total_cost(aqp["plan"])
        for nd in extract_plan_info(aqp["plan"]):
            if nd["relation_name"] != relation:
                continue
            alt_type = nd["node_type"]
            if alt_type not in SCAN_TYPES or alt_type == current_type:
                continue
            # Keep the entry whose overall plan cost is lowest
            if alt_type not in best_by_type or plan_cost < best_by_type[alt_type]["plan_cost"]:
                best_by_type[alt_type] = {
                    "type":      alt_type,
                    "cost":      nd["total_cost"],
                    "plan_cost": plan_cost,
                }

    return list(best_by_type.values())


# ═══════════════════════════════════════════════════════════ Join annotations

JOIN_TYPES = {"Hash Join", "Merge Join", "Nested Loop"}

JOIN_EXPLANATIONS = {
    "Hash Join": (
        "builds a hash table on the smaller (inner) input, then probes it with "
        "each row of the outer input. Efficient for large unsorted datasets "
        "with equality join conditions."
    ),
    "Merge Join": (
        "sorts both inputs on the join key and scans them in lock-step. "
        "Efficient when both sides are already sorted or when the output "
        "must be ordered."
    ),
    "Nested Loop": (
        "iterates over every row of the outer input and, for each, scans the "
        "inner input for matching rows. Efficient when the outer side is small "
        "or when an index is available on the inner side's join column."
    ),
}


def _extract_nl_condition(node):
    """
    For a Nested Loop node, attempt to extract an explicit join condition.

    PostgreSQL does not always emit a ``Join Filter`` for index-nested loops.
    We therefore fall back to inspecting the inner child's index condition.
    *node* is a processed info dict; ``node["plans"]`` holds raw JSON children.
    """
    # 1. Explicit join filter
    if node["join_filter"]:
        return node["join_filter"]

    # 2. Walk raw children looking for an index condition on the inner side
    for child in node.get("plans", []):
        ctype = child.get("Node Type", "")
        if ctype in ("Index Scan", "Index Only Scan"):
            cond = child.get("Index Cond", "") or child.get("Recheck Cond", "")
            if cond:
                return cond
        # Bitmap Heap Scan  →  Bitmap Index Scan (one level deeper)
        if ctype == "Bitmap Heap Scan":
            for grandchild in child.get("Plans", []):
                if grandchild.get("Node Type") == "Bitmap Index Scan":
                    cond = grandchild.get("Index Cond", "") or grandchild.get("Recheck Cond", "")
                    if cond:
                        return cond

    return ""


def _build_join_annotations(qep_nodes, aqps, qep_cost):
    """Build one annotation per join node in the QEP."""
    annotations = []

    for node in qep_nodes:
        if node["node_type"] not in JOIN_TYPES:
            continue

        join_type = node["node_type"]
        join_kind = node["join_type"]   # "Inner", "Left", "Right", "Full", "Semi", …
        cost      = node["total_cost"]
        rows      = node["plan_rows"]

        # ── Condition ─────────────────────────────────────────────────────
        condition = (
            node["hash_cond"]
            or node["merge_cond"]
            or node["join_filter"]
            or node["filter"]
            or ""
        )
        # For Nested Loop, the condition is often buried in a child index scan
        if join_type == "Nested Loop" and not condition:
            condition = _extract_nl_condition(node)

        explanation = JOIN_EXPLANATIONS.get(join_type, "")
        kind_str = f" ({join_kind})" if join_kind else ""

        if condition:
            cond_clean = _strip_parens(condition)
            desc = (
                f"{join_type}{kind_str} on {cond_clean} — {explanation} "
                f"Estimated {rows:,} rows, cost {_cost_str(cost)}."
            )
        else:
            desc = (
                f"{join_type}{kind_str} — {explanation} "
                f"Estimated {rows:,} rows, cost {_cost_str(cost)}."
            )

        # ── Comparison with AQP alternatives ──────────────────────────────
        alt_info = _collect_join_alternatives(join_type, aqps, qep_cost)
        if alt_info:
            desc += " " + alt_info

        # ── SQL keywords ──────────────────────────────────────────────────
        sql_keywords = []
        if condition:
            clean = _strip_parens(condition)
            if len(clean) > 1:
                sql_keywords.append(clean)
                # Also register the mirrored form  "b.col = a.col"
                if " = " in clean:
                    lhs, rhs = clean.split(" = ", 1)
                    sql_keywords.append(rhs.strip() + " = " + lhs.strip())

        annotations.append({
            "target":       "join",
            "relation":     "",
            "alias":        "",
            "description":  desc,
            "sql_keywords": sql_keywords,
        })

    return annotations


def _collect_join_alternatives(current_join, aqps, qep_cost):
    """
    Return a prose string listing alternative join strategies seen in AQPs
    and their associated plan costs.  For each alternative type, only the
    cheapest plan is reported.
    """
    best_by_type: dict = {}   # join_type_name -> best plan cost

    for aqp in aqps:
        if not aqp.get("plan"):
            continue
        aqp_cost = get_total_cost(aqp["plan"])
        for nd in extract_plan_info(aqp["plan"]):
            jt = nd["node_type"]
            if jt in JOIN_TYPES and jt != current_join:
                if jt not in best_by_type or aqp_cost < best_by_type[jt]:
                    best_by_type[jt] = aqp_cost

    if not best_by_type:
        return ""

    parts = []
    for jt, alt_cost in sorted(best_by_type.items(), key=lambda x: x[1]):
        ratio = _ratio_phrase(alt_cost, qep_cost)
        cost_s = _cost_str(alt_cost)
        parts.append(f"{jt} would cost {cost_s} ({ratio})" if ratio else f"{jt} would cost {cost_s}")

    return "Chosen over alternatives: " + "; ".join(parts) + "."


# ═══════════════════════════════════════════════════════════ Sort annotations

def _build_sort_annotations(qep_nodes, aqps, qep_cost):
    """Build one annotation per Sort node in the QEP."""
    annotations = []

    for node in qep_nodes:
        if node["node_type"] != "Sort":
            continue

        sort_keys = ", ".join(node["sort_key"]) if node["sort_key"] else "N/A"
        cost      = node["total_cost"]
        rows      = node["plan_rows"]

        desc = (
            f'Sort on [{sort_keys}]. '
            f"Estimated {rows:,} rows, cost {_cost_str(cost)}. "
            f"Typically required by ORDER BY, DISTINCT, Merge Join, or GROUP BY."
        )

        # ── Check whether any AQP avoids the sort ─────────────────────────
        sort_avoided = False
        for aqp in aqps:
            if not aqp.get("plan"):
                continue
            aqp_nodes = extract_plan_info(aqp["plan"])
            if not any(n["node_type"] == "Sort" for n in aqp_nodes):
                aqp_cost = get_total_cost(aqp["plan"])
                ratio    = _ratio_phrase(aqp_cost, qep_cost)
                desc += (
                    f" An alternative plan that avoids this sort costs "
                    f"{_cost_str(aqp_cost)}"
                    + (f" ({ratio})" if ratio else "")
                    + "."
                )
                sort_avoided = True
                break

        if not sort_avoided:
            desc += " No available alternative plan eliminates this sort."

        sql_keywords = list(node["sort_key"]) if node["sort_key"] else []

        annotations.append({
            "target":       "sort",
            "relation":     "",
            "alias":        "",
            "description":  desc,
            "sql_keywords": sql_keywords,
        })

    return annotations


# ═══════════════════════════════════════════════════════ Aggregate annotations

# PostgreSQL may output "Aggregate" with a Strategy field, OR use the
# explicit type names "HashAggregate" / "GroupAggregate" depending on
# version.  We handle both.
AGGREGATE_TYPES = {
    "Aggregate",
    "HashAggregate",
    "GroupAggregate",
    "Partial Aggregate",
    "Finalize Aggregate",
    "MixedAggregate",
}

AGGREGATE_EXPLANATIONS = {
    "Aggregate": (
        "computes a scalar aggregate (e.g. COUNT(*), SUM, AVG) over all input rows"
    ),
    "HashAggregate": (
        "groups rows using a hash table and computes per-group aggregates; "
        "efficient when the number of distinct groups fits in work_mem"
    ),
    "GroupAggregate": (
        "requires sorted input and computes aggregates by scanning each "
        "consecutive group; efficient when data is already sorted on the "
        "GROUP BY key or when memory is limited"
    ),
    "Partial Aggregate": (
        "computes partial aggregates in a parallel worker; results are later "
        "combined by a Finalize Aggregate node"
    ),
    "Finalize Aggregate": (
        "combines partial aggregate results produced by parallel Partial "
        "Aggregate workers into the final result"
    ),
    "MixedAggregate": (
        "uses a hybrid hash/group aggregation strategy"
    ),
}


def _resolve_agg_display_type(node):
    """
    Return a human-readable aggregate type name that correctly reflects
    the Strategy field for nodes reported simply as ``"Aggregate"``.
    """
    raw = node["node_type"]
    if raw == "Aggregate":
        strategy = node.get("strategy", "")
        mapping = {"Hashed": "HashAggregate", "Sorted": "GroupAggregate", "Plain": "Aggregate"}
        return mapping.get(strategy, "Aggregate")
    return raw


def _build_aggregate_annotations(qep_nodes, aqps, qep_cost):
    """Build one annotation per aggregate node in the QEP."""
    annotations = []

    for node in qep_nodes:
        if node["node_type"] not in AGGREGATE_TYPES:
            continue

        display_type = _resolve_agg_display_type(node)
        group_keys   = ", ".join(node["group_key"]) if node["group_key"] else ""
        cost         = node["total_cost"]
        rows         = node["plan_rows"]
        explanation  = AGGREGATE_EXPLANATIONS.get(display_type, "")

        if group_keys:
            desc = f'{display_type} grouped by [{group_keys}] — {explanation}.'
        else:
            desc = f'{display_type} — {explanation}.'
        desc += f" Estimated {rows:,} rows, cost {_cost_str(cost)}."

        # ── Check for alternative aggregation strategy in AQPs ────────────
        for aqp in aqps:
            if not aqp.get("plan"):
                continue
            for aqp_nd in extract_plan_info(aqp["plan"]):
                if (aqp_nd["node_type"] in AGGREGATE_TYPES
                        and aqp_nd["node_type"] != node["node_type"]):
                    alt_display = _resolve_agg_display_type(aqp_nd)
                    aqp_cost    = get_total_cost(aqp["plan"])
                    ratio       = _ratio_phrase(aqp_cost, qep_cost)
                    desc += (
                        f" Alternative: {alt_display} would cost {_cost_str(aqp_cost)}"
                        + (f" ({ratio})" if ratio else "")
                        + "."
                    )
                    break
            else:
                continue
            break

        sql_keywords = list(node["group_key"]) if node["group_key"] else []

        annotations.append({
            "target":       "aggregate",
            "relation":     "",
            "alias":        "",
            "description":  desc,
            "sql_keywords": sql_keywords,
        })

    return annotations


# ═══════════════════════════════════════════════════ Window function annotations

def _build_window_annotations(qep_nodes):
    """
    Build annotations for WindowAgg nodes, which implement SQL window
    functions (RANK, ROW_NUMBER, SUM OVER PARTITION BY …, etc.).
    """
    annotations = []

    for node in qep_nodes:
        if node["node_type"] not in ("WindowAgg", "Window Agg"):
            continue

        cost       = node["total_cost"]
        rows       = node["plan_rows"]
        group_keys = ", ".join(node["group_key"]) if node["group_key"] else ""
        sort_keys  = ", ".join(node["sort_key"])  if node["sort_key"]  else ""

        desc = (
            f"WindowAgg — evaluates window functions (e.g. RANK(), ROW_NUMBER(), "
            f"SUM() OVER (…)) over frames of the input. "
            f"Estimated {rows:,} rows, cost {_cost_str(cost)}."
        )
        if group_keys:
            desc += f" Partition key: [{group_keys}]."
        if sort_keys:
            desc += f" Order key: [{sort_keys}]."
        desc += (
            " Window functions require the input to be sorted on the partition "
            "and order keys; a Sort node typically precedes this operator."
        )

        sql_keywords = []
        if node["group_key"]:
            sql_keywords.extend(node["group_key"])
        if node["sort_key"]:
            sql_keywords.extend(node["sort_key"])

        annotations.append({
            "target":       "aggregate",
            "relation":     "",
            "alias":        "",
            "description":  desc,
            "sql_keywords": sql_keywords,
        })

    return annotations


# ═══════════════════════════════════════════════════════════ Misc annotations

# Node types handled by _build_misc_annotations
_MISC_HANDLED = {
    "Limit", "Unique", "Materialize",
    "Subquery Scan", "CTE Scan",
    "Append", "MergeAppend",
    "Result", "ProjectSet",
    "Hash",    # Hash is the build-side child of Hash Join — skip silently
}


def _build_misc_annotations(qep_nodes):
    """
    Build annotations for auxiliary/miscellaneous plan nodes that do not
    fall into the scan / join / sort / aggregate categories.

    ``Hash`` nodes are intentionally suppressed because they are an
    implementation detail of Hash Join (already annotated above).
    """
    annotations = []

    for node in qep_nodes:
        nt   = node["node_type"]
        cost = node["total_cost"]
        rows = node["plan_rows"]

        # ── LIMIT ─────────────────────────────────────────────────────────
        if nt == "Limit":
            desc = (
                f"LIMIT — restricts the output to at most {rows:,} row(s) "
                f"(cost: {_cost_str(cost)}). "
                "This corresponds to the LIMIT clause in the SQL query."
            )
            annotations.append({
                "target": "limit", "relation": "", "alias": "",
                "description": desc, "sql_keywords": ["LIMIT"],
            })

        # ── UNIQUE ────────────────────────────────────────────────────────
        elif nt == "Unique":
            desc = (
                f"Unique — removes duplicate rows from the (sorted) input "
                f"(cost: {_cost_str(cost)}). "
                "Typically produced by DISTINCT or UNION."
            )
            annotations.append({
                "target": "unique", "relation": "", "alias": "",
                "description": desc, "sql_keywords": ["DISTINCT"],
            })

        # ── MATERIALIZE ───────────────────────────────────────────────────
        elif nt == "Materialize":
            desc = (
                f"Materialize — caches an intermediate result in memory "
                f"(cost: {_cost_str(cost)}) so that a subplan is not "
                "re-executed for every outer row in a Nested Loop."
            )
            annotations.append({
                "target": "materialize", "relation": "", "alias": "",
                "description": desc, "sql_keywords": [],
            })

        # ── SUBQUERY SCAN ─────────────────────────────────────────────────
        elif nt == "Subquery Scan":
            name = node["alias"] or "subquery"
            desc = (
                f'Subquery Scan on "{name}" — evaluates a subquery and exposes '
                f"its rows as a virtual table (cost: {_cost_str(cost)})."
            )
            annotations.append({
                "target": "subquery", "relation": "", "alias": "",
                "description": desc, "sql_keywords": [],
            })

        # ── CTE SCAN ──────────────────────────────────────────────────────
        elif nt == "CTE Scan":
            name = node["relation_name"] or node["alias"] or "CTE"
            desc = (
                f'CTE Scan on "{name}" — scans the materialised result of a '
                f"Common Table Expression (WITH clause) "
                f"(cost: {_cost_str(cost)})."
            )
            annotations.append({
                "target": "cte", "relation": "", "alias": "",
                "description": desc,
                "sql_keywords": [name] if name and len(name) > 1 else [],
            })

        # ── APPEND / MERGE APPEND ─────────────────────────────────────────
        elif nt in ("Append", "MergeAppend"):
            desc = (
                f"{nt} — concatenates rows from multiple child subplans "
                f"(cost: {_cost_str(cost)}). "
                "Typically produced by UNION ALL or by scans over a "
                "partitioned (inherited) table."
            )
            annotations.append({
                "target": "materialize", "relation": "", "alias": "",
                "description": desc, "sql_keywords": [],
            })

        # ── RESULT ────────────────────────────────────────────────────────
        elif nt == "Result":
            desc = (
                f"Result — returns a constant expression or single row "
                f"without accessing any table (cost: {_cost_str(cost)})."
            )
            annotations.append({
                "target": "materialize", "relation": "", "alias": "",
                "description": desc, "sql_keywords": [],
            })

        # ── PROJECT SET ───────────────────────────────────────────────────
        elif nt == "ProjectSet":
            desc = (
                f"ProjectSet — expands set-returning functions (e.g. "
                f"generate_series, unnest) into multiple output rows "
                f"(cost: {_cost_str(cost)})."
            )
            annotations.append({
                "target": "materialize", "relation": "", "alias": "",
                "description": desc, "sql_keywords": [],
            })

        # ── HASH — silently skip ───────────────────────────────────────────
        elif nt == "Hash":
            pass   # Covered by the parent Hash Join annotation

    return annotations


# ═══════════════════════════════════════════════════════════════════════ Main

def generate_annotations(qep, aqps):
    """
    Generate natural-language annotations by comparing the QEP with AQPs.

    Parameters
    ----------
    qep : list
        The EXPLAIN (FORMAT JSON) result for the chosen execution plan.
    aqps : list[dict]
        Each element has keys ``"name"``, ``"disabled"``, and ``"plan"``
        (the EXPLAIN JSON of an alternative plan, or ``None`` on error).

    Returns
    -------
    list[dict]
        Each dict has the shape:
        {
            "target":       "scan" | "join" | "sort" | "aggregate"
                            | "limit" | "unique" | "materialize"
                            | "subquery" | "cte",
            "relation":     <table name, or "">,
            "alias":        <alias, or "">,
            "description":  <annotation text>,
            "sql_keywords": [<tokens to highlight in SQL text>],
        }
    """
    qep_nodes = extract_plan_info(qep)
    qep_cost  = get_total_cost(qep)

    annotations = []

    # ── Table / index access ───────────────────────────────────────────────
    annotations.extend(_build_scan_annotations(qep_nodes, aqps))

    # ── Join operators ─────────────────────────────────────────────────────
    annotations.extend(_build_join_annotations(qep_nodes, aqps, qep_cost))

    # ── Explicit sort ──────────────────────────────────────────────────────
    annotations.extend(_build_sort_annotations(qep_nodes, aqps, qep_cost))

    # ── Aggregation (scalar, grouped, hash, parallel) ──────────────────────
    annotations.extend(_build_aggregate_annotations(qep_nodes, aqps, qep_cost))

    # ── Window functions ───────────────────────────────────────────────────
    annotations.extend(_build_window_annotations(qep_nodes))

    # ── Miscellaneous (Limit, Unique, CTE, Subquery, Append, …) ───────────
    annotations.extend(_build_misc_annotations(qep_nodes))

    return annotations
