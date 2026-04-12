# SC3020 — SQL Query Annotation Tool  
**Group 7 · AY2025/2026 Semester 2**

Automatically annotates SQL queries by analysing their PostgreSQL Query Execution Plan (QEP) and Alternative Query Plans (AQPs).  
Each component of the query (table scans, joins, sorts, aggregates, …) is explained in plain English, including *why* a particular operator was chosen over the alternatives.

---

## Requirements

| Dependency | Minimum version | Notes |
|---|---|---|
| Python | 3.10+ | Tested on 3.13.1 |
| PostgreSQL | 12+ | Must be running and accessible |
| Flask | 3.1.0+ | Web server for the GUI |
| psycopg2-binary | 2.9.0+ | PostgreSQL driver |

---

## Installation

### 1 · Clone the repository
```bash
git clone https://github.com/lyk6666/SC3020_Group7_25S2.git
cd SC3020_Group7_25S2
```

### 2 · Create a virtual environment (recommended)
```bash
python -m venv .venv

# macOS / Linux
source .venv/bin/activate

# Windows (Command Prompt)
.venv\Scripts\activate.bat

# Windows (PowerShell)
.venv\Scripts\Activate.ps1
```

### 3 · Install dependencies
```bash
pip install -r requirements.txt
```

---

## Database Setup (TPC-H)

1. Start PostgreSQL and create a database named **`TPC-H`**:
   ```sql
   CREATE DATABASE "TPC-H";
   ```

2. Generate TPC-H data using the official TPC-H `dbgen` tool and load the resulting `.tbl` (or `.csv`) files into PostgreSQL.  
   Refer to the Appendix in the project specification for detailed table schemas and SQL `CREATE TABLE` statements.

3. Verify that all eight tables exist:  
   `region`, `nation`, `part`, `supplier`, `partsupp`, `customer`, `orders`, `lineitem`

> **Tip:** Any other PostgreSQL schema works equally well — the tool is schema-independent.

---

## Running the Application

```bash
python project.py
```

A browser tab will open automatically at **http://127.0.0.1:5000**.  
If it does not open, navigate there manually.

---

## Using the GUI

### Step 1 — Connect to PostgreSQL
Fill in the connection fields in the top-right header:

| Field | Default | Description |
|---|---|---|
| Localhost | `127.0.0.1` | PostgreSQL host |
| Port | `5432` | PostgreSQL port |
| Database | `TPC-H` | Database name |
| User | `postgres` | PostgreSQL username |
| Password | *(empty)* | PostgreSQL password |

Click **Connect**. The status dot turns green when the connection succeeds.

### Step 2 — Enter a SQL Query
Paste or type a query in the **SQL Query** panel.  
Trailing semicolons are stripped automatically, so you can paste directly from any SQL client.

```sql
SELECT *
FROM customer C, orders O
WHERE C.c_custkey = O.o_custkey;
```

Click **Analyze**.

### Step 3 — Read the Annotations
The left panel shows the annotated SQL query:
- **Highlighted tokens** in the query are colour-coded by operator type (scan / join / sort / aggregate).
- Numbered badges link each token to its annotation card below.
- Three view modes are available via the toggle: **List**, **Popover**, **Margin**.

### Step 4 — Explore the QEP and AQPs
- The **QEP Detail** panel displays the execution plan tree (pan, zoom, or switch to raw JSON).
- The **AQP Selection** grid shows all alternative plans with their relative costs.  
  Click any AQP card to load its plan tree in the **AQP Detail** panel.
- Hovering over an annotation or a highlighted SQL token also highlights the corresponding node(s) in the QEP tree.

---

## Project Structure

```
SC3020_Group7_25S2/
├── project.py          # Main entry point — run this file
├── interface.py        # Flask web server + embedded HTML/JS GUI
├── annotation.py       # QEP/AQP analysis → natural-language annotations
├── preprocessing.py    # DB connection, QEP retrieval, AQP generation
├── requirements.txt    # Python dependencies
└── README.md           # This file
```

### Module responsibilities

| File | Responsibility |
|---|---|
| `project.py` | Wires the three modules together and launches the app |
| `preprocessing.py` | Connects to PostgreSQL; fetches QEP with `EXPLAIN (FORMAT JSON)`; generates AQPs by toggling planner GUCs (`enable_hashjoin`, `enable_seqscan`, …) |
| `annotation.py` | Walks the plan tree; generates one annotation per operator (scan, join, sort, aggregate, window, limit, …); compares costs against AQPs to explain *why* an operator was chosen |
| `interface.py` | Serves the single-page web app; exposes `/api/connect` and `/api/execute` REST endpoints |

---

## Annotation Types

| Colour | Type | Covers |
|---|---|---|
| Teal | **Scan** | Seq Scan, Index Scan, Index Only Scan, Bitmap Heap Scan, Tid Scan |
| Green | **Join** | Hash Join, Merge Join, Nested Loop |
| Orange | **Sort** | Sort (ORDER BY, Merge Join, DISTINCT, GROUP BY) |
| Purple | **Aggregate** | Aggregate, HashAggregate, GroupAggregate, Partial/Finalize Aggregate, WindowAgg |
| Grey | **Misc** | Limit, Unique, Materialize, CTE Scan, Subquery Scan, Append, MergeAppend |

---

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| "Connection is no longer active" | PostgreSQL session timed out | Click **Connect** again |
| "syntax error at or near ';'" | Should no longer occur — semicolons are stripped automatically | Update to the latest code |
| AQP cards all say "Same as QEP" | The planner has no alternative (e.g. single-table query, no indexes) | Normal; annotations are still generated |
| Browser tab doesn't open | Port 5000 already in use | Edit the `port` argument in `launch_app()` inside `interface.py` |
| `ModuleNotFoundError: psycopg2` | Dependency not installed | Run `pip install -r requirements.txt` inside your virtual environment |

---

## Limitations

- DML statements (`INSERT`, `UPDATE`, `DELETE`) and DDL are not supported — only `SELECT` queries can be explained.
- `EXPLAIN ANALYZE` (actual runtime statistics) is not used; all costs are the planner's *estimates*.
- The tool connects to one database at a time; switching databases requires a new Connect action.
- Very large plan trees (hundreds of nodes) may be slow to render in the browser.
