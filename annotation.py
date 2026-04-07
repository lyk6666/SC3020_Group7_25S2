"""
annotation.py
Parses QEP and AQP data and generates natural-language annotations that map
query plan operators back to SQL query components.
"""


# ------------------------------------------------------------------ Helpers

def get_total_cost(plan_json):
    """Get the total cost of a plan from its JSON."""
    if not plan_json:
        return float("inf")
    return plan_json[0]["Plan"]["Total Cost"]


def _walk_plan(node, nodes):
    """Recursively walk the plan tree and collect node information."""
    info = {
        "node_type": node.get("Node Type", ""),
        "total_cost": node.get("Total Cost", 0),
        "startup_cost": node.get("Startup Cost", 0),
        "plan_rows": node.get("Plan Rows", 0),
        "plan_width": node.get("Plan Width", 0),
        "relation_name": node.get("Relation Name", ""),
        "alias": node.get("Alias", ""),
        "join_type": node.get("Join Type", ""),
        "filter": node.get("Filter", ""),
        "index_name": node.get("Index Name", ""),
        "index_cond": node.get("Index Cond", ""),
        "hash_cond": node.get("Hash Cond", ""),
        "merge_cond": node.get("Merge Cond", ""),
        "join_filter": node.get("Join Filter", ""),
        "sort_key": node.get("Sort Key", []),
        "sort_method": node.get("Sort Method", ""),
        "group_key": node.get("Group Key", []),
        "output": node.get("Output", []),
        "parent_relationship": node.get("Parent Relationship", ""),
        "strategy": node.get("Strategy", ""),
        "partial_mode": node.get("Partial Mode", ""),
        "subplan_name": node.get("Subplan Name", ""),
    }
    nodes.append(info)
    for child in node.get("Plans", []):
        _walk_plan(child, nodes)


def extract_plan_info(plan_json):
    """Flatten the plan tree into a list of node dicts."""
    nodes = []
    if not plan_json:
        return nodes
    _walk_plan(plan_json[0]["Plan"], nodes)
    return nodes


def _label(relation, alias):
    """Format a table label like 'customer (C)' or just 'customer'."""
    if alias and alias != relation:
        return f"{relation} ({alias})"
    return relation


def _cost_str(cost):
    """Format cost as a readable string."""
    if cost >= 1_000_000:
        return f"{cost / 1_000_000:.2f}M"
    if cost >= 10_000:
        return f"{cost / 1_000:.1f}K"
    return f"{cost:.1f}"


def _ratio_phrase(alt_cost, qep_cost):
    """Return a phrase like '3.2x more expensive'."""
    if qep_cost <= 0:
        return ""
    ratio = alt_cost / qep_cost
    if ratio > 100:
        return f"~{ratio:.0f}x more expensive"
    if ratio > 10:
        return f"~{ratio:.0f}x more expensive"
    return f"{ratio:.1f}x more expensive"


# ---------------------------------------- Scan-related helpers

SCAN_TYPES = {"Seq Scan", "Index Scan", "Index Only Scan",
              "Bitmap Heap Scan", "Bitmap Index Scan"}

SCAN_EXPLANATIONS = {
    "Seq Scan": "reads every row in the table sequentially",
    "Index Scan": "uses an index to locate matching rows and then fetches them from the table",
    "Index Only Scan": "retrieves data directly from the index without accessing the table",
    "Bitmap Heap Scan": "first builds a bitmap of matching pages via an index, then reads those pages",
    "Bitmap Index Scan": "scans the index to build a bitmap of matching pages",
}


def _scan_reason(scan_type, node, alternatives):
    """Brief reason for why this scan type was chosen."""
    if scan_type == "Seq Scan":
        index_alts = [a for a in alternatives if a["type"] in ("Index Scan", "Index Only Scan")]
        if not index_alts:
            return "No suitable index exists on the accessed columns."
        # Check if all index alternatives have higher plan cost
        all_costlier = all(a["plan_cost"] >= node["total_cost"] for a in index_alts)
        if all_costlier:
            # Also check if the node-level costs are lower (misleading case)
            has_low_node_cost = any(a["cost"] < node["total_cost"] for a in index_alts)
            if has_low_node_cost:
                cheapest = min(index_alts, key=lambda a: a["plan_cost"])
                return (
                    f"The {cheapest['type']} node cost ({_cost_str(cheapest['cost'])}) appears low, "
                    f"but the overall plan using it costs {_cost_str(cheapest['plan_cost'])} because "
                    f"operators cannot be swapped in isolation — an index scan typically forces a "
                    f"Nested Loop that invokes the scan once per outer row."
                )
            else:
                return "A large portion of the table is read, making a sequential pass more efficient than index lookups."
        else:
            cheapest = min(index_alts, key=lambda a: a["plan_cost"])
            return f"An alternative plan using {cheapest['type']} costs {_cost_str(cheapest['plan_cost'])} overall."

    if scan_type in ("Index Scan", "Index Only Scan"):
        return "The index efficiently locates only the relevant rows without scanning the entire table."

    if scan_type == "Bitmap Heap Scan":
        return "Bitmap scan batches page accesses for a moderate number of matching rows."

    return ""


def _build_scan_annotations(qep_nodes, aqps):
    """Generate annotations for table scans."""
    annotations = []

    for node in qep_nodes:
        if node["node_type"] not in SCAN_TYPES:
            continue

        relation = node["relation_name"]
        alias = node["alias"]
        scan_type = node["node_type"]
        label = _label(relation, alias)
        cost = node["total_cost"]
        rows = node["plan_rows"]

        # Collect alternative scan types from AQPs
        alternatives = _collect_scan_alternatives(relation, scan_type, aqps)

        # Build description
        explanation = SCAN_EXPLANATIONS.get(scan_type, "")
        desc = f'{scan_type} on "{label}" ({explanation}). {rows:,} rows, cost {_cost_str(cost)}.'

        if node["filter"]:
            desc += f' Filter: {node["filter"]}.'
        if node["index_name"]:
            desc += f' Index: {node["index_name"]}.'
        if node["index_cond"]:
            desc += f' Condition: {node["index_cond"]}.'

        # Why this scan?
        reason = _scan_reason(scan_type, node, alternatives)
        if reason:
            desc += f" {reason}"

        # Alternatives
        if alternatives:
            alt_parts = [f"{a['type']} (node: {_cost_str(a['cost'])}, plan: {_cost_str(a['plan_cost'])})" for a in alternatives]
            desc += " Alternatives: " + "; ".join(alt_parts) + "."

        # Keywords to highlight in SQL (table name only, skip single-char aliases)
        sql_keywords = []
        if relation and len(relation) > 1:
            sql_keywords.append(relation)

        annotations.append({
            "target": "scan",
            "relation": relation,
            "alias": alias or "",
            "description": desc,
            "sql_keywords": sql_keywords,
        })

    return annotations


def _collect_scan_alternatives(relation, current_type, aqps):
    """Collect alternative scan types for a given table from AQPs.
    Stores both the individual node cost and the overall plan cost."""
    seen = set()
    alternatives = []
    for aqp in aqps:
        if not aqp.get("plan"):
            continue
        plan_cost = get_total_cost(aqp["plan"])
        for node in extract_plan_info(aqp["plan"]):
            if node["relation_name"] == relation and node["node_type"] in SCAN_TYPES:
                if node["node_type"] != current_type and node["node_type"] not in seen:
                    seen.add(node["node_type"])
                    alternatives.append({
                        "type": node["node_type"],
                        "cost": node["total_cost"],
                        "plan_cost": plan_cost,
                    })
    return alternatives


# ---------------------------------------- Join-related helpers

JOIN_TYPES = {"Hash Join", "Merge Join", "Nested Loop"}

JOIN_EXPLANATIONS = {
    "Hash Join": "builds a hash table on the smaller input and probes it with the larger input. It is efficient for large unsorted datasets with equality join conditions",
    "Merge Join": "sorts both inputs on the join key and merges them. It is efficient when inputs are already sorted or when the result needs to be sorted",
    "Nested Loop": "iterates over each row of the outer table and scans the inner table for matches. It is efficient for small tables or when an index is available on the inner table",
}


def _build_join_annotations(qep_nodes, aqps, qep_cost):
    """Generate annotations for joins."""
    annotations = []

    for node in qep_nodes:
        if node["node_type"] not in JOIN_TYPES:
            continue

        join_type = node["node_type"]
        join_kind = node["join_type"]  # Inner, Left, Right, etc.
        condition = node["hash_cond"] or node["merge_cond"] or node["join_filter"] or node["filter"] or ""
        cost = node["total_cost"]
        rows = node["plan_rows"]

        explanation = JOIN_EXPLANATIONS.get(join_type, "")

        # Build description
        if join_kind:
            desc = f"{join_type} ({join_kind}) on {condition}." if condition else f"{join_type} ({join_kind})."
        else:
            desc = f"{join_type} on {condition}." if condition else f"{join_type}."

        desc += f" {explanation}. {rows:,} rows, cost {_cost_str(cost)}."

        # Compare with AQP alternatives
        alt_info = _collect_join_alternatives(join_type, aqps, qep_cost)
        if alt_info:
            desc += " " + alt_info

        # Keywords to highlight in SQL: use exact condition from QEP
        sql_keywords = []
        if condition:
            # Strip outer parens: (o.o_custkey = c.c_custkey) -> o.o_custkey = c.c_custkey
            clean = condition.strip()
            while clean.startswith('(') and clean.endswith(')'):
                clean = clean[1:-1].strip()
            if len(clean) > 1:
                sql_keywords.append(clean)
                # Also add swapped version for "a = b" -> "b = a"
                if ' = ' in clean:
                    parts = clean.split(' = ', 1)
                    sql_keywords.append(parts[1].strip() + ' = ' + parts[0].strip())

        annotations.append({
            "target": "join",
            "relation": "",
            "alias": "",
            "description": desc,
            "sql_keywords": sql_keywords,
        })

    return annotations


def _collect_join_alternatives(current_join, aqps, qep_cost):
    """Build a comparison string for alternative join strategies from AQPs."""
    # Group by join type: find the best (lowest) cost AQP for each alternative join type
    best_by_type = {}

    for aqp in aqps:
        if not aqp.get("plan"):
            continue
        aqp_cost = get_total_cost(aqp["plan"])
        aqp_nodes = extract_plan_info(aqp["plan"])

        for node in aqp_nodes:
            jt = node["node_type"]
            if jt in JOIN_TYPES and jt != current_join:
                if jt not in best_by_type or aqp_cost < best_by_type[jt]:
                    best_by_type[jt] = aqp_cost

    if not best_by_type:
        return ""

    parts = []
    for jt, alt_cost in sorted(best_by_type.items(), key=lambda x: x[1]):
        ratio = _ratio_phrase(alt_cost, qep_cost)
        if ratio:
            parts.append(f"{jt} would cost {_cost_str(alt_cost)} ({ratio})")
        else:
            parts.append(f"{jt} would cost {_cost_str(alt_cost)}")

    return f"Chosen over alternatives: " + "; ".join(parts) + "."


# ---------------------------------------- Sort-related

def _build_sort_annotations(qep_nodes, aqps, qep_cost):
    """Generate annotations for sort operations."""
    annotations = []

    for node in qep_nodes:
        if node["node_type"] != "Sort":
            continue

        sort_keys = ", ".join(node["sort_key"]) if node["sort_key"] else "N/A"
        cost = node["total_cost"]
        rows = node["plan_rows"]

        desc = f"Sort on [{sort_keys}]. {rows:,} rows, cost {_cost_str(cost)}."
        desc += " Typically required by ORDER BY, MERGE JOIN, or DISTINCT."

        # Check if any AQP avoids the sort
        avoided = False
        for aqp in aqps:
            if not aqp.get("plan"):
                continue
            has_sort = any(n["node_type"] == "Sort" for n in extract_plan_info(aqp["plan"]))
            if not has_sort:
                aqp_cost = get_total_cost(aqp["plan"])
                ratio = _ratio_phrase(aqp_cost, qep_cost)
                desc += f" Alternative avoiding sort costs {_cost_str(aqp_cost)} ({ratio})."
                avoided = True
                break

        if not avoided:
            desc += " No alternative avoids this sort."

        # Keywords to highlight in SQL
        sql_keywords = []
        if node["sort_key"]:
            for sk in node["sort_key"]:
                sql_keywords.append(sk)

        annotations.append({
            "target": "sort",
            "relation": "",
            "description": desc,
            "sql_keywords": sql_keywords,
        })

    return annotations


# ---------------------------------------- Aggregate-related

AGGREGATE_TYPES = {"Aggregate", "HashAggregate", "GroupAggregate"}

AGGREGATE_EXPLANATIONS = {
    "Aggregate": "computes a single aggregate result over all input rows (e.g., COUNT, SUM)",
    "HashAggregate": "uses a hash table to group rows and compute aggregates, which is efficient when the number of groups is moderate",
    "GroupAggregate": "requires sorted input and computes aggregates by scanning each group sequentially, which is efficient if the data is already sorted",
}


def _build_aggregate_annotations(qep_nodes, aqps, qep_cost):
    """Generate annotations for aggregation operations."""
    annotations = []

    for node in qep_nodes:
        if node["node_type"] not in AGGREGATE_TYPES:
            continue

        agg_type = node["node_type"]
        group_keys = ", ".join(node["group_key"]) if node["group_key"] else ""
        cost = node["total_cost"]
        rows = node["plan_rows"]
        explanation = AGGREGATE_EXPLANATIONS.get(agg_type, "")

        if group_keys:
            desc = f"{agg_type} on [{group_keys}] — {explanation}."
        else:
            desc = f"{agg_type} — {explanation}."

        desc += f" {rows:,} rows, cost {_cost_str(cost)}."

        # Check for alternative aggregation strategy in AQPs
        for aqp in aqps:
            if not aqp.get("plan"):
                continue
            for aqp_node in extract_plan_info(aqp["plan"]):
                if aqp_node["node_type"] in AGGREGATE_TYPES and aqp_node["node_type"] != agg_type:
                    aqp_cost = get_total_cost(aqp["plan"])
                    ratio = _ratio_phrase(aqp_cost, qep_cost)
                    desc += f" Alternative: {aqp_node['node_type']} costs {_cost_str(aqp_cost)} ({ratio})."
                    break
            else:
                continue
            break

        # Keywords to highlight in SQL
        sql_keywords = []
        if node["group_key"]:
            for gk in node["group_key"]:
                sql_keywords.append(gk)

        annotations.append({
            "target": "aggregate",
            "relation": "",
            "description": desc,
            "sql_keywords": sql_keywords,
        })

    return annotations


# ---------------------------------------- Limit / Misc

def _build_misc_annotations(qep_nodes):
    """Generate annotations for Limit, Unique, Materialize, etc."""
    annotations = []

    for node in qep_nodes:
        nt = node["node_type"]

        if nt == "Limit":
            desc = f"A Limit operation restricts the output to at most {node['plan_rows']:,} rows (cost: {_cost_str(node['total_cost'])})."
            annotations.append({"target": "limit", "relation": "", "description": desc})

        elif nt == "Unique":
            desc = f"A Unique operation removes duplicate rows from the sorted input (cost: {_cost_str(node['total_cost'])})."
            annotations.append({"target": "unique", "relation": "", "description": desc})

        elif nt == "Materialize":
            desc = f"A Materialize node stores intermediate results in memory to avoid recomputation (cost: {_cost_str(node['total_cost'])})."
            annotations.append({"target": "materialize", "relation": "", "description": desc})

        elif nt == "Subquery Scan":
            name = node["alias"] or "subquery"
            desc = f'A subquery "{name}" is evaluated and its results are scanned (cost: {_cost_str(node["total_cost"])}).'
            annotations.append({"target": "subquery", "relation": "", "description": desc})

        elif nt == "CTE Scan":
            name = node["relation_name"] or node["alias"] or "CTE"
            desc = f'Common Table Expression (CTE) "{name}" is scanned (cost: {_cost_str(node["total_cost"])}).'
            annotations.append({"target": "cte", "relation": "", "description": desc})

    return annotations


# ------------------------------------------------------------------ Main

def generate_annotations(qep, aqps):
    """
    Generate natural-language annotations by comparing the QEP with AQPs.

    Returns a list of annotation dicts:
    [
        {
            "target": "scan" | "join" | "sort" | "aggregate" | ...,
            "relation": <table name>,
            "description": <annotation text>,
        },
        ...
    ]
    """
    qep_nodes = extract_plan_info(qep)
    qep_cost = get_total_cost(qep)

    annotations = []

    # Generate annotations for each operator category
    annotations.extend(_build_scan_annotations(qep_nodes, aqps))
    annotations.extend(_build_join_annotations(qep_nodes, aqps, qep_cost))
    annotations.extend(_build_sort_annotations(qep_nodes, aqps, qep_cost))
    annotations.extend(_build_aggregate_annotations(qep_nodes, aqps, qep_cost))
    annotations.extend(_build_misc_annotations(qep_nodes))

    return annotations
