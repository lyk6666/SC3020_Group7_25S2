"""
preprocessing.py
Handles database connection, QEP retrieval, and AQP retrieval via
planner configuration toggles.
"""

import psycopg2


# ─────────────────────────────────────────────────────── Connection helpers

def connect_to_db(host, port, dbname, user, password):
    """Establish and return a psycopg2 connection to the PostgreSQL database."""
    conn = psycopg2.connect(
        host=host,
        port=int(port),
        dbname=dbname,
        user=user,
        password=password,
    )
    conn.autocommit = True
    return conn


def _ensure_connection(conn):
    """
    Return *conn* if it is still alive, otherwise raise a clear error.

    A lightweight ``SELECT 1`` ping is used because ``conn.closed`` only
    reflects whether the connection was explicitly closed by Python; it
    does **not** detect a server-side disconnect or network timeout.
    """
    if conn is None:
        raise RuntimeError("Not connected to the database.")
    try:
        cur = conn.cursor()
        cur.execute("SELECT 1")
        cur.close()
    except Exception:
        raise RuntimeError(
            "Database connection is no longer active. "
            "Please reconnect using the Connect button."
        )
    return conn


def _clean_query(query: str) -> str:
    """
    Sanitise a raw SQL string before passing it to EXPLAIN.

    PostgreSQL's EXPLAIN does not accept a trailing semicolon, which is
    present in virtually every query copied from a SQL client or an AI
    tool.  We strip it here so the user never has to think about it.

    Multiple trailing semicolons (e.g. ``SELECT 1;;``) are all removed.
    """
    return query.strip().rstrip(";").strip()


# ─────────────────────────────────────────────────────── Plan retrieval

def get_qep(conn, query):
    """
    Retrieve the Query Execution Plan (QEP) for *query*.

    Returns the raw EXPLAIN JSON list as returned by psycopg2
    (i.e. ``[{"Plan": {...}}]``).
    """
    _ensure_connection(conn)
    clean = _clean_query(query)
    cur = conn.cursor()
    try:
        cur.execute(f"EXPLAIN (FORMAT JSON) {clean}")
        result = cur.fetchone()[0]
    finally:
        cur.close()
    return result


def _reset_planner_settings(cur):
    """Reset all planner method settings to their PostgreSQL defaults (ON)."""
    settings = [
        "enable_hashjoin",
        "enable_mergejoin",
        "enable_nestloop",
        "enable_seqscan",
        "enable_indexscan",
        "enable_indexonlyscan",
        "enable_bitmapscan",
        "enable_sort",
        "enable_material",
    ]
    for setting in settings:
        cur.execute(f"SET {setting} = on")


def get_aqps(conn, query):
    """
    Retrieve Alternative Query Plans (AQPs) by toggling planner settings.

    Each AQP is obtained by disabling one or more planner options so that
    PostgreSQL is forced to choose a different operator combination.  The
    full matrix of single-operator disables and the three two-way join
    combinations are covered.

    Returns a list of dicts::

        [
            {
                "name":     <human-readable label>,
                "disabled": [<setting_name>, ...],
                "plan":     <EXPLAIN JSON list, or None on error>,
                # "error":  <message>   -- only present on failure
            },
            ...
        ]
    """
    # Each entry specifies which planner GUCs to disable
    aqp_configs = [
        # ── Single join alternatives ───────────────────────────────────────
        {"name": "No Hash Join",    "disable": ["enable_hashjoin"]},
        {"name": "No Merge Join",   "disable": ["enable_mergejoin"]},
        {"name": "No Nested Loop",  "disable": ["enable_nestloop"]},
        # ── Forced join alternatives (two disabled → one remaining) ────────
        {"name": "Force Nested Loop  (no Hash + no Merge)",
         "disable": ["enable_hashjoin", "enable_mergejoin"]},
        {"name": "Force Merge Join   (no Hash + no NL)",
         "disable": ["enable_hashjoin", "enable_nestloop"]},
        {"name": "Force Hash Join    (no Merge + no NL)",
         "disable": ["enable_mergejoin", "enable_nestloop"]},
        # ── Scan alternatives ─────────────────────────────────────────────
        {"name": "No Seq Scan",     "disable": ["enable_seqscan"]},
        {"name": "No Index Scan",   "disable": ["enable_indexscan",
                                                "enable_indexonlyscan"]},
        {"name": "No Bitmap Scan",  "disable": ["enable_bitmapscan"]},
        # ── Sort alternative ──────────────────────────────────────────────
        {"name": "No Sort",         "disable": ["enable_sort"]},
    ]

    _ensure_connection(conn)
    clean = _clean_query(query)
    aqps  = []
    cur   = conn.cursor()

    try:
        for config in aqp_configs:
            try:
                # Always start from a clean slate
                _reset_planner_settings(cur)

                # Apply the desired disables
                for setting in config["disable"]:
                    cur.execute(f"SET {setting} = off")

                # Fetch the alternative plan
                cur.execute(f"EXPLAIN (FORMAT JSON) {clean}")
                plan = cur.fetchone()[0]

                aqps.append({
                    "name":     config["name"],
                    "disabled": config["disable"],
                    "plan":     plan,
                })

            except Exception as exc:
                aqps.append({
                    "name":     config["name"],
                    "disabled": config["disable"],
                    "plan":     None,
                    "error":    str(exc),
                })
    finally:
        # Guarantee settings are restored even if something goes wrong
        try:
            _reset_planner_settings(cur)
        except Exception:
            pass
        cur.close()

    return aqps


# ─────────────────────────────────────────────────────── Public entry point

def get_plans(conn, query):
    """
    Retrieve both the QEP and all AQPs for *query*.

    Parameters
    ----------
    conn  : psycopg2 connection object (from ``connect_to_db``)
    query : raw SQL string (trailing semicolons are handled automatically)

    Returns
    -------
    (qep, aqps) where *qep* is the EXPLAIN JSON list and *aqps* is the
    list returned by ``get_aqps``.
    """
    qep  = get_qep(conn, query)
    aqps = get_aqps(conn, query)
    return qep, aqps
