# Instructions to Run the Software

## Prerequisites

- Python 3.10 or above installed on Windows
- PostgreSQL 12 or above running and accessible
- TPC-H database loaded into PostgreSQL (see Appendix in the report for setup steps)

## Steps

1. Open a command prompt or PowerShell and navigate to the project folder:
   ```
   cd SC3020_Group7_25S2
   ```

2. (Optional) Create and activate a virtual environment:
   ```
   python -m venv .venv
   .venv\Scripts\activate
   ```

3. Install dependencies:
   ```
   pip install -r requirements.txt
   ```

4. Run the application:
   ```
   python project.py
   ```

5. The default web browser will open automatically at `http://127.0.0.1:5000`.

6. In the header bar, enter your PostgreSQL connection details (host, port, database name, user, password) and click **Connect**. The status dot turns green on success.

7. Enter an SQL query in the query panel and click **Analyze** to view the annotated results.
