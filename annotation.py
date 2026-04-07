"""
annotation.py
Parses QEP and AQP data and generates annotations that map query plan operators
back to SQL query components.
"""

import json


def extract_plan_info(plan_json):
    """
    Extract key information from a plan JSON returned by EXPLAIN (FORMAT JSON).
    Returns a flat list of node dicts with: node_type, total_cost, relation_name,
    alias, join_type, filter, index_name, sort_key, etc.
    """
    nodes = []
    if not plan_json:
        return nodes

    # EXPLAIN (FORMAT JSON) returns a list with one element containing "Plan"
    root = plan_json[0]["Plan"]
    _walk_plan(root, nodes)
    return nodes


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
        "sort_key": node.get("Sort Key", []),
        "group_key": node.get("Group Key", []),
        "output": node.get("Output", []),
    }
    nodes.append(info)

    # Recurse into child plans
    for child in node.get("Plans", []):
        _walk_plan(child, nodes)


def get_total_cost(plan_json):
    """Get the total cost of a plan from its JSON."""
    if not plan_json:
        return float("inf")
    return plan_json[0]["Plan"]["Total Cost"]


def generate_annotations(qep, aqps):
    """
    Generate annotations by comparing the QEP with AQPs.

    Returns a list of annotation dicts:
    [
        {
            "target": "scan" | "join" | "sort" | "aggregate" | ...,
            "relation": <table or alias>,
            "description": <annotation text>,
        },
        ...
    ]
    """
    annotations = []
    qep_nodes = extract_plan_info(qep)
    qep_cost = get_total_cost(qep)

    # --- Scan annotations ---
    scan_types = {"Seq Scan", "Index Scan", "Index Only Scan", "Bitmap Heap Scan", "Bitmap Index Scan"}
    for node in qep_nodes:
        if node["node_type"] in scan_types:
            relation = node["relation_name"]
            alias = node["alias"]
            scan_type = node["node_type"]
            label = f"{relation} (alias: {alias})" if alias and alias != relation else relation

            annotation = f'Table "{label}" is accessed using {scan_type} (cost: {node["total_cost"]:.1f}).'

            # Check if filter is applied
            if node["filter"]:
                annotation += f' Filter applied: {node["filter"]}.'
            if node["index_name"]:
                annotation += f' Using index: {node["index_name"]}.'

            # Compare with AQPs for scan alternatives
            alt_info = _get_scan_alternatives(relation, aqps, scan_type)
            if alt_info:
                annotation += " " + alt_info

            annotations.append({
                "target": "scan",
                "relation": relation,
                "alias": alias,
                "description": annotation,
            })

    # --- Join annotations ---
    join_types = {"Hash Join", "Merge Join", "Nested Loop"}
    for node in qep_nodes:
        if node["node_type"] in join_types:
            join_type = node["node_type"]
            condition = node["hash_cond"] or node["merge_cond"] or node["filter"] or ""

            annotation = f"Join is implemented using {join_type} (cost: {node['total_cost']:.1f})."
            if condition:
                annotation += f" Condition: {condition}."

            # Compare with AQPs for join alternatives
            alt_info = _get_join_alternatives(aqps, join_type, qep_cost)
            if alt_info:
                annotation += " " + alt_info

            annotations.append({
                "target": "join",
                "relation": "",
                "alias": "",
                "join_condition": condition,
                "description": annotation,
            })

    # --- Sort annotations ---
    for node in qep_nodes:
        if node["node_type"] == "Sort":
            sort_keys = ", ".join(node["sort_key"]) if node["sort_key"] else "N/A"
            annotation = f"Sort operation on keys: [{sort_keys}] (cost: {node['total_cost']:.1f})."
            annotations.append({
                "target": "sort",
                "relation": "",
                "description": annotation,
            })

    # --- Aggregate annotations ---
    for node in qep_nodes:
        if node["node_type"] in {"Aggregate", "HashAggregate", "GroupAggregate"}:
            group_keys = ", ".join(node["group_key"]) if node["group_key"] else "N/A"
            annotation = f"Aggregation using {node['node_type']} on keys: [{group_keys}] (cost: {node['total_cost']:.1f})."
            annotations.append({
                "target": "aggregate",
                "relation": "",
                "description": annotation,
            })

    return annotations


def _get_scan_alternatives(relation, aqps, current_scan_type):
    """Build a string describing alternative scan methods for a relation from AQPs."""
    alternatives = []
    for aqp in aqps:
        if aqp.get("plan") is None:
            continue
        aqp_nodes = extract_plan_info(aqp["plan"])
        for node in aqp_nodes:
            if node["relation_name"] == relation and node["node_type"] != current_scan_type:
                scan_types_seen = {"Seq Scan", "Index Scan", "Index Only Scan", "Bitmap Heap Scan", "Bitmap Index Scan"}
                if node["node_type"] in scan_types_seen:
                    alternatives.append(f'{node["node_type"]} (cost: {node["total_cost"]:.1f})')

    if alternatives:
        # Deduplicate
        unique_alts = list(dict.fromkeys(alternatives))
        return "Alternatives: " + "; ".join(unique_alts) + "."
    return ""


def _get_join_alternatives(aqps, current_join_type, qep_cost):
    """Build a string describing alternative join methods from AQPs."""
    alternatives = []
    join_types = {"Hash Join", "Merge Join", "Nested Loop"}

    for aqp in aqps:
        if aqp.get("plan") is None:
            continue
        aqp_cost = get_total_cost(aqp["plan"])
        aqp_nodes = extract_plan_info(aqp["plan"])

        for node in aqp_nodes:
            if node["node_type"] in join_types and node["node_type"] != current_join_type:
                if qep_cost > 0:
                    ratio = aqp_cost / qep_cost
                    alternatives.append(
                        f'{node["node_type"]} (plan cost: {aqp_cost:.1f}, {ratio:.1f}x of QEP)'
                    )
                else:
                    alternatives.append(f'{node["node_type"]} (plan cost: {aqp_cost:.1f})')

    if alternatives:
        unique_alts = list(dict.fromkeys(alternatives))
        return "Alternatives: " + "; ".join(unique_alts) + "."
    return ""
