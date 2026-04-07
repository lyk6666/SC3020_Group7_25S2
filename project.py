"""
project.py
Main entry point for the SC3020 SQL Query Annotation Tool.
This file orchestrates all three modules:
  - preprocessing.py: DB connection, QEP/AQP retrieval
  - annotation.py:    annotation generation from plans
  - interface.py:     Flask web server and routes
"""

from interface import set_callbacks, launch_app
from preprocessing import connect_to_db, get_plans
from annotation import generate_annotations


def handle_connect(host, port, dbname, user, password):
    """Handle DB connection request from the GUI."""
    conn = connect_to_db(host, port, dbname, user, password)
    return conn


def handle_execute(conn, query):
    """Handle query analysis request from the GUI.
    1. Retrieve QEP and AQPs via preprocessing
    2. Generate annotations via annotation module
    3. Return all results to the GUI
    """
    qep, aqps = get_plans(conn, query)
    annotations = generate_annotations(qep, aqps)
    return {
        "qep": qep,
        "aqps": aqps,
        "annotations": annotations,
    }


def main():
    """Wire up callbacks and launch the web interface."""
    set_callbacks(handle_connect, handle_execute)
    launch_app()


if __name__ == "__main__":
    main()
