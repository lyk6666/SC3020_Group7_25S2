"""
interface.py
Flask-based web interface for the SQL Query Annotation tool.
This file contains ONLY the web server, route definitions, and embedded HTML/JS.
All business logic (DB connection, plan retrieval, annotation) is handled
via callbacks set by project.py.
"""

import json
import webbrowser
import threading
from flask import Flask, request, jsonify


# Flask app instance
app = Flask(__name__)

# Callbacks to be set by the orchestrator (project.py)
_on_connect_callback = None   # (host, port, dbname, user, password) -> conn
_on_execute_callback = None   # (conn, query) -> dict

# Active DB connection
_conn = None


def set_callbacks(on_connect, on_execute):
    """Set the callback functions used by routes. Called by project.py."""
    global _on_connect_callback, _on_execute_callback
    _on_connect_callback = on_connect
    _on_execute_callback = on_execute


# ------------------------------------------------------------------ HTML
# The entire frontend is embedded here so no extra files are needed.
_INDEX_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>SC3020 Group7 25S2 - SQL Query Annotation Tool</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }

        html, body {
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            background: #f0f2f5;
            color: #333;
            height: 100vh;
            overflow: hidden;
        }

        /* ===== Overall Grid ===== */
        .app-layout {
            display: grid;
            grid-template-rows: auto auto 1fr;
            height: 100vh;
            overflow: hidden;
        }

        /* Row 0: header */
        header {
            background: linear-gradient(135deg, #1a1a2e, #16213e);
            color: white;
            padding: 10px 24px;
            font-size: 18px;
            font-weight: 600;
            display: flex;
            align-items: center;
            gap: 24px;
        }

        .header-conn {
            display: flex;
            align-items: center;
            gap: 8px;
            margin-left: auto;
            font-size: 13px;
        }

        .conn-label {
            display: flex;
            align-items: center;
            gap: 4px;
            font-size: 11px;
            color: rgba(255,255,255,0.7);
            white-space: nowrap;
        }

        .header-conn input {
            padding: 4px 8px;
            border: 1px solid rgba(255,255,255,0.3);
            border-radius: 4px;
            font-size: 12px;
            background: rgba(255,255,255,0.1);
            color: white;
            width: 110px;
        }
        .header-conn input::placeholder { color: rgba(255,255,255,0.5); }
        .header-conn input:focus { outline: none; border-color: #4a90d9; background: rgba(255,255,255,0.15); }

        .btn-sm {
            padding: 4px 14px;
            border: none;
            border-radius: 4px;
            font-size: 12px;
            font-weight: 500;
            cursor: pointer;
            transition: all 0.2s;
        }
        .btn-sm-primary { background: #4a90d9; color: white; }
        .btn-sm-primary:hover { background: #3a7bc8; }
        .btn-sm:disabled { opacity: 0.5; cursor: not-allowed; }

        .status-dot {
            width: 8px; height: 8px; border-radius: 50%; display: inline-block;
        }
        .status-dot.off { background: #e74c3c; }
        .status-dot.on { background: #27ae60; }

        /* Row 1: query input + AQP selection */
        .top-row {
            display: grid;
            grid-template-columns: 1fr 2fr;
            gap: 8px;
            padding: 8px;
            max-height: 200px;
        }

        .panel {
            background: white;
            border-radius: 8px;
            padding: 12px;
            box-shadow: 0 1px 4px rgba(0,0,0,0.08);
            overflow: auto;
        }

        .panel-title {
            font-size: 11px;
            font-weight: 600;
            text-transform: uppercase;
            color: #888;
            margin-bottom: 8px;
            letter-spacing: 0.5px;
        }

        .query-area {
            width: 100%;
            min-height: 60px;
            height: 80px;
            padding: 8px;
            border: 1px solid #ddd;
            border-radius: 6px;
            font-family: 'Consolas', 'Courier New', monospace;
            font-size: 13px;
            line-height: 1.4;
            resize: none;
        }
        .query-area:focus { outline: none; border-color: #4a90d9; }

        .btn-row { display: flex; gap: 8px; margin-top: 8px; }

        .btn {
            padding: 6px 16px;
            border: none;
            border-radius: 5px;
            font-size: 13px;
            font-weight: 500;
            cursor: pointer;
            transition: all 0.2s;
        }
        .btn-success { background: #27ae60; color: white; }
        .btn-success:hover { background: #219a52; }
        .btn-secondary { background: #e0e0e0; color: #555; }
        .btn-secondary:hover { background: #d0d0d0; }
        .btn:disabled { opacity: 0.5; cursor: not-allowed; }

        /* AQP selection grid */
        .aqp-grid {
            display: grid;
            grid-template-columns: repeat(auto-fill, minmax(160px, 1fr));
            gap: 6px;
        }

        .aqp-cell {
            background: #f8f9fa;
            border: 2px solid #e0e0e0;
            border-radius: 6px;
            padding: 8px 10px;
            cursor: pointer;
            transition: all 0.15s;
            font-size: 12px;
        }
        .aqp-cell:hover { border-color: #4a90d9; background: #eef5fc; }
        .aqp-cell.aqp-selected { border-color: #4a90d9; background: #dbeafe; box-shadow: 0 0 0 1px #4a90d9; }
        .aqp-cell.aqp-same { border-color: #bbb; opacity: 0.5; }

        .aqp-cell-name { font-weight: 600; font-size: 11px; color: #333; margin-bottom: 3px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
        .aqp-cell-cost { font-size: 11px; color: #4a90d9; font-weight: 600; }
        .aqp-cell-diff { font-size: 10px; color: #888; }

        /* Row 2: annotation + QEP + AQP detail */
        .bottom-row {
            display: flex;
            gap: 0;
            padding: 0 8px 8px;
            min-height: 0;
            overflow: hidden;
        }

        .bottom-row .detail-panel {
            flex: 1;
            min-width: 120px;
        }

        #col-0, #col-1 { flex: 1.5; }

        .col-resize-handle {
            width: 6px;
            cursor: col-resize;
            background: transparent;
            flex-shrink: 0;
            position: relative;
            z-index: 5;
        }
        .col-resize-handle:hover,
        .col-resize-handle.active {
            background: #4a90d9;
            border-radius: 3px;
        }

        .detail-panel {
            background: white;
            border-radius: 8px;
            box-shadow: 0 1px 4px rgba(0,0,0,0.08);
            display: flex;
            flex-direction: column;
            overflow: hidden;
        }

        .detail-panel-header {
            padding: 8px 12px;
            font-size: 11px;
            font-weight: 600;
            text-transform: uppercase;
            color: #888;
            letter-spacing: 0.5px;
            border-bottom: 1px solid #eee;
            flex-shrink: 0;
            display: flex;
            align-items: center;
            gap: 10px;
        }

        .detail-panel-body {
            flex: 1;
            overflow: auto;
            padding: 12px;
        }

        /* Draggable + zoomable viewport for plan trees */
        .plan-viewport {
            flex: 1;
            overflow: hidden;
            position: relative;
            cursor: grab;
        }
        .plan-viewport:active { cursor: grabbing; }

        .plan-canvas {
            transform-origin: 0 0;
            position: absolute;
            top: 0; left: 0;
            padding: 20px;
        }

        .zoom-controls {
            position: absolute;
            bottom: 8px;
            right: 8px;
            display: flex;
            gap: 4px;
            z-index: 10;
        }
        .zoom-btn {
            width: 28px; height: 28px;
            border: 1px solid #ddd;
            border-radius: 4px;
            background: white;
            font-size: 16px;
            cursor: pointer;
            display: flex;
            align-items: center;
            justify-content: center;
            color: #555;
        }
        .zoom-btn:hover { background: #f0f0f0; }

        /* ===== Annotations ===== */
        .sql-display {
            background: #f8f9fa;
            padding: 12px;
            border-radius: 6px;
            font-family: 'Consolas', 'Courier New', monospace;
            font-size: 13px;
            line-height: 1.6;
            border: 1px solid #e0e0e0;
            margin-bottom: 10px;
            white-space: pre-wrap;
        }

        .annotation-list { list-style: none; }

        .annotation-item {
            padding: 10px 14px;
            margin-bottom: 8px;
            border-radius: 6px;
            border-left: 4px solid;
            font-size: 12px;
            line-height: 1.5;
            cursor: pointer;
            transition: box-shadow 0.2s, transform 0.15s;
        }
        .annotation-item:hover { transform: translateX(3px); }
        .annotation-item.ann-active { box-shadow: 0 0 0 2px rgba(74,144,217,0.5); }

        .ann-scan { background: #e8f6f7; border-color: #0d7377; }
        .ann-join { background: #e8f8f0; border-color: #14a76c; }
        .ann-sort { background: #fef3e8; border-color: #e8630a; }
        .ann-aggregate { background: #f3edf8; border-color: #6c3483; }
        .ann-limit, .ann-unique, .ann-materialize, .ann-subquery, .ann-cte { background: #f5f5f5; border-color: #7f8c8d; }

        .ann-type {
            font-weight: 700;
            text-transform: uppercase;
            font-size: 10px;
            letter-spacing: 0.5px;
            margin-bottom: 3px;
        }
        .ann-scan .ann-type { color: #0d7377; }
        .ann-join .ann-type { color: #14a76c; }
        .ann-sort .ann-type { color: #e8630a; }
        .ann-aggregate .ann-type { color: #6c3483; }

        .sql-highlight {
            padding: 1px 3px;
            border-radius: 3px;
            cursor: pointer;
            border-bottom: 2px solid;
            transition: background 0.2s;
            font-weight: 600;
        }
        .sql-highlight:hover { filter: brightness(0.92); }
        .sql-highlight.hl-scan { background: #d0eeef; border-color: #0d7377; color: #0d7377; }
        .sql-highlight.hl-join { background: #cef2e2; border-color: #14a76c; color: #14a76c; }
        .sql-highlight.hl-sort { background: #fde8d2; border-color: #e8630a; color: #e8630a; }
        .sql-highlight.hl-aggregate { background: #e8daf0; border-color: #6c3483; color: #6c3483; }
        .sql-highlight.hl-active { filter: brightness(0.85); box-shadow: 0 0 0 2px currentColor; }

        /* ===== Annotation index badges ===== */
        .ann-badge {
            display: inline-flex; align-items: center; justify-content: center;
            width: 16px; height: 16px; border-radius: 50%; font-size: 9px; font-weight: 700;
            color: white; margin-left: 2px; vertical-align: super; line-height: 1;
            position: relative; top: -2px;
        }
        .sql-highlight .ann-badge { font-family: system-ui, sans-serif; }
        .ann-badge.badge-scan { background: #0d7377; }
        .ann-badge.badge-join { background: #14a76c; }
        .ann-badge.badge-sort { background: #e8630a; }
        .ann-badge.badge-aggregate { background: #6c3483; }
        .ann-badge.badge-other { background: #7f8c8d; }
        .annotation-item .ann-badge { margin-right: 5px; margin-left: 0; vertical-align: middle; top: 0; display: inline-flex; }

        /* ===== Annotation view toggle ===== */
        .ann-view-toggle {
            display: inline-flex; border-radius: 5px; overflow: hidden; border: 1px solid #ddd;
            margin-left: auto;
        }
        .ann-view-toggle button {
            padding: 3px 10px; border: none; background: #f5f5f5;
            font-size: 10px; cursor: pointer; color: #666; transition: all 0.2s;
        }
        .ann-view-toggle button.active { background: #4a90d9; color: white; }

        /* ===== Popover view ===== */
        .ann-popover {
            position: absolute; z-index: 100; background: white;
            border-radius: 8px; box-shadow: 0 4px 20px rgba(0,0,0,0.18);
            padding: 10px 14px; max-width: 380px; min-width: 220px;
            border-left: 4px solid; font-size: 12px; line-height: 1.5;
            pointer-events: auto;
        }
        .ann-popover .ann-type { font-weight: 700; text-transform: uppercase; font-size: 10px; letter-spacing: 0.5px; margin-bottom: 3px; }
        .ann-popover.pop-scan { border-color: #0d7377; }
        .ann-popover.pop-join { border-color: #14a76c; }
        .ann-popover.pop-sort { border-color: #e8630a; }
        .ann-popover.pop-aggregate { border-color: #6c3483; }
        .ann-popover .pop-close {
            position: absolute; top: 4px; right: 8px; cursor: pointer;
            font-size: 14px; color: #999; background: none; border: none;
        }
        .ann-popover .pop-close:hover { color: #333; }

        /* ===== Margin view ===== */
        .ann-margin-wrap {
            display: flex; position: relative; gap: 0;
        }
        .ann-margin-sql {
            flex: 1; min-width: 0;
        }
        .ann-margin-svg {
            width: 60px; flex-shrink: 0; position: relative; z-index: 10;
        }
        .ann-margin-svg svg { width: 100%; height: 100%; overflow: visible; position: absolute; top: 0; left: 0; pointer-events: none; }
        .ann-margin-svg polyline { fill: none; stroke-width: 1.5; stroke-linejoin: round; stroke-linecap: round; pointer-events: auto; }
        .ann-margin-cards {
            flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 6px;
        }
        .ann-margin-cards .annotation-item { margin-bottom: 0; font-size: 11px; padding: 8px 10px; }

        /* ===== Tree nodes ===== */
        .tree-container { display: flex; justify-content: center; }

        .tree, .tree ul {
            padding: 0; margin: 0; list-style: none;
            position: relative; display: flex; justify-content: center;
        }
        .tree ul { padding-top: 40px; }

        .tree ul::before {
            content: ''; position: absolute; top: 0; left: 50%;
            width: 0; height: 40px; border-left: 2px solid #b0bec5;
        }

        .tree li {
            display: flex; flex-direction: column; align-items: center;
            position: relative; padding-top: 40px; padding-left: 12px; padding-right: 12px;
        }
        .tree > li { padding-top: 0; }
        .tree > li::before, .tree > li::after { display: none; }

        .tree li::before {
            content: ''; position: absolute; top: 0; left: 50%;
            width: 0; height: 40px; border-left: 2px solid #b0bec5;
        }
        .tree li::after {
            content: ''; position: absolute; top: 0; left: 0;
            width: 100%; height: 0; border-top: 2px solid #b0bec5;
        }
        .tree li:first-child::after { left: 50%; width: 50%; }
        .tree li:last-child::after { left: 0; width: 50%; }
        .tree li:only-child::after { display: none; }

        .tree-node-box {
            background: white; border: 2px solid #4a90d9; border-radius: 8px;
            padding: 0; min-width: 140px; max-width: 240px; text-align: center;
            cursor: default; transition: box-shadow 0.2s; z-index: 1;
            overflow: hidden; display: flex; flex-direction: column;
        }
        .tree-node-box:hover { box-shadow: 0 4px 12px rgba(74,144,217,0.25); }
        .tree-node-box.node-highlighted { box-shadow: 0 0 0 3px #f39c12, 0 4px 16px rgba(243,156,18,0.4); transform: scale(1.05); transition: all 0.15s; }

        .tree-node-type {
            font-weight: 700; font-size: 12px; color: white;
            background: #4a90d9; padding: 4px 10px; order: 3;
        }
        .tree-node-content { padding: 8px 10px; order: 1; }
        .tree-node-detail { font-size: 11px; font-weight: 500; color: #333; line-height: 1.4; margin-bottom: 2px; }
        .tree-node-cost { font-size: 9px; color: #888; font-weight: 500; }

        .tree-node-box.node-scan { border-color: #0d7377; }
        .tree-node-box.node-scan .tree-node-type { background: #0d7377; }
        .tree-node-box.node-join { border-color: #14a76c; }
        .tree-node-box.node-join .tree-node-type { background: #14a76c; }
        .tree-node-box.node-sort { border-color: #e8630a; }
        .tree-node-box.node-sort .tree-node-type { background: #e8630a; }
        .tree-node-box.node-aggregate { border-color: #6c3483; }
        .tree-node-box.node-aggregate .tree-node-type { background: #6c3483; }
        .tree-node-box.node-other { border-color: #7f8c8d; }
        .tree-node-box.node-other .tree-node-type { background: #7f8c8d; }

        .qep-cost {
            font-size: 16px; font-weight: 700; margin-bottom: 10px; color: #1a1a2e;
            display: flex; align-items: center; gap: 8px;
        }
        .qep-cost .cost-value { font-size: 20px; font-weight: 800; color: #4a90d9; }

        .view-toggle {
            display: inline-flex; gap: 0; margin-bottom: 10px;
            border-radius: 5px; overflow: hidden; border: 1px solid #ddd;
        }
        .view-toggle button {
            padding: 4px 14px; border: none; background: #f5f5f5;
            font-size: 12px; cursor: pointer; color: #666; transition: all 0.2s;
        }
        .view-toggle button.active { background: #4a90d9; color: white; }

        .json-display {
            background: #1e1e2e; color: #cdd6f4; padding: 14px;
            border-radius: 6px; font-family: 'Consolas', 'Courier New', monospace;
            font-size: 12px; line-height: 1.4; white-space: pre-wrap;
            max-height: 100%; overflow: auto;
        }

        .loading { text-align: center; padding: 40px; color: #888; }
        .spinner {
            display: inline-block; width: 20px; height: 20px;
            border: 3px solid #e0e0e0; border-top-color: #4a90d9;
            border-radius: 50%; animation: spin 0.8s linear infinite;
            margin-right: 8px; vertical-align: middle;
        }
        @keyframes spin { to { transform: rotate(360deg); } }
        .empty-state { text-align: center; padding: 40px 16px; color: #aaa; font-size: 13px; }
    </style>
</head>
<body>

<div class="app-layout">

    <!-- Row 0: Header + DB Connection -->
    <header>
        <span>SC3020 &mdash; SQL Query Annotation Tool</span>
        <div class="header-conn">
            <label class="conn-label">Localhost:<input type="text" id="inp-host" value="127.0.0.1" placeholder="Host"></label>
            <label class="conn-label">Port:<input type="text" id="inp-port" value="5432" placeholder="Port" style="width:55px;"></label>
            <label class="conn-label">Database:<input type="text" id="inp-dbname" value="TPC-H" placeholder="Database"></label>
            <label class="conn-label">User:<input type="text" id="inp-user" value="postgres" placeholder="User"></label>
            <label class="conn-label">Password:<input type="password" id="inp-password" value="" placeholder="Password"></label>
            <button class="btn-sm btn-sm-primary" id="btn-connect" onclick="doConnect()">Connect</button>
            <span class="status-dot off" id="conn-dot"></span>
        </div>
    </header>

    <!-- Row 1: Query Input + AQP Selection -->
    <div class="top-row">
        <div class="panel">
            <div class="panel-title">SQL Query</div>
            <textarea class="query-area" id="query-input" placeholder="Enter your SQL query here..."></textarea>
            <div class="btn-row">
                <button class="btn btn-success" id="btn-execute" onclick="doExecute()" disabled>Analyze</button>
                <button class="btn btn-secondary" onclick="doClear()">Clear</button>
            </div>
        </div>
        <div class="panel">
            <div class="panel-title">AQP Selection <span id="aqp-count" style="color:#4a90d9;"></span></div>
            <div class="aqp-grid" id="aqp-grid">
                <div class="empty-state" style="grid-column:1/-1;padding:20px;">Run a query to see AQPs.</div>
            </div>
        </div>
    </div>

    <!-- Row 2: Annotation | QEP Detail | AQP Detail -->
    <div class="bottom-row" id="bottom-row">
        <!-- Left: Query + Annotations -->
        <div class="detail-panel" id="col-0">
            <div class="detail-panel-header">Query + Annotations
                <div class="ann-view-toggle" id="ann-view-toggle">
                    <button class="active" onclick="setAnnView('list',this)">List</button>
                    <button onclick="setAnnView('popover',this)">Popover</button>
                    <button onclick="setAnnView('margin',this)">Margin</button>
                </div>
            </div>
            <div class="detail-panel-body" id="panel-annotations">
                <div class="empty-state">Run a query to see annotations.</div>
            </div>
        </div>

        <div class="col-resize-handle" data-col="0"></div>

        <!-- Middle: QEP Detail -->
        <div class="detail-panel" id="col-1">
            <div class="detail-panel-header">
                QEP Detail
                <div class="view-toggle" id="qep-toggle" style="margin:0;margin-left:auto;"></div>
            </div>
            <div class="plan-viewport" id="qep-viewport">
                <div class="plan-canvas" id="qep-canvas">
                    <div class="empty-state">Run a query to see the QEP.</div>
                </div>
                <div class="zoom-controls">
                    <button class="zoom-btn" onclick="zoomPanel('qep', -0.1)">-</button>
                    <button class="zoom-btn" onclick="zoomPanel('qep', 0)">R</button>
                    <button class="zoom-btn" onclick="zoomPanel('qep', 0.1)">+</button>
                </div>
            </div>
        </div>

        <div class="col-resize-handle" data-col="1"></div>

        <!-- Right: AQP Detail -->
        <div class="detail-panel" id="col-2">
            <div class="detail-panel-header">
                AQP Detail
                <span id="aqp-detail-name" style="color:#4a90d9;font-size:12px;font-weight:600;text-transform:none;"></span>
                <div class="view-toggle" id="aqp-toggle" style="margin:0;margin-left:auto;"></div>
            </div>
            <div class="plan-viewport" id="aqp-viewport">
                <div class="plan-canvas" id="aqp-canvas">
                    <div class="empty-state">Select an AQP from the grid above.</div>
                </div>
                <div class="zoom-controls">
                    <button class="zoom-btn" onclick="zoomPanel('aqp', -0.1)">-</button>
                    <button class="zoom-btn" onclick="zoomPanel('aqp', 0)">R</button>
                    <button class="zoom-btn" onclick="zoomPanel('aqp', 0.1)">+</button>
                </div>
            </div>
        </div>
    </div>

</div>

<script>
    let connected = false;
    let currentAqps = [];
    let currentQep = null;
    let currentAnnotations = [];
    let annNodeMap = {};  // annotation index -> [node-id, ...]
    let annViewMode = 'list';  // 'list' | 'popover' | 'margin'
    let lastQuery = '';
    let nodeIdCounter = 0;
    let nodeMetadata = {};  // node-id -> {nodeType, relation, condition, sortKey, groupKey}

    // Pan & zoom state per panel
    const panelState = {
        qep: { scale: 1, x: 0, y: 0, dragging: false, startX: 0, startY: 0 },
        aqp: { scale: 1, x: 0, y: 0, dragging: false, startX: 0, startY: 0 },
    };

    /* ---- Connection ---- */
    async function doConnect() {
        const btn = document.getElementById('btn-connect');
        const dot = document.getElementById('conn-dot');
        btn.disabled = true;
        try {
            const resp = await fetch('/api/connect', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    host: document.getElementById('inp-host').value,
                    port: document.getElementById('inp-port').value,
                    dbname: document.getElementById('inp-dbname').value,
                    user: document.getElementById('inp-user').value,
                    password: document.getElementById('inp-password').value,
                })
            });
            const data = await resp.json();
            if (data.status === 'ok') {
                connected = true;
                dot.className = 'status-dot on';
                document.getElementById('btn-execute').disabled = false;
            } else {
                throw new Error(data.message);
            }
        } catch (e) {
            dot.className = 'status-dot off';
            alert('Connection Error: ' + e.message);
        } finally {
            btn.disabled = false;
        }
    }

    /* ---- Execute ---- */
    async function doExecute() {
        const query = document.getElementById('query-input').value.trim();
        if (!query) { alert('Please enter an SQL query.'); return; }

        const btn = document.getElementById('btn-execute');
        btn.disabled = true;
        btn.textContent = 'Analyzing...';

        document.getElementById('panel-annotations').innerHTML =
            '<div class="loading"><span class="spinner"></span>Analyzing...</div>';

        try {
            const resp = await fetch('/api/execute', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ query })
            });
            const result = await resp.json();

            if (result.status === 'ok') {
                currentQep = result.data.qep;
                currentAqps = result.data.aqps;
                currentAnnotations = result.data.annotations || [];
                renderAnnotations(query, currentAnnotations);
                lastQuery = query;
                renderQEPDetail(result.data.qep);
                renderAQPGrid(result.data.aqps, result.data.qep);
                buildAnnNodeMap();
                // Clear AQP detail
                document.getElementById('aqp-canvas').innerHTML = '<div class="empty-state">Select an AQP from the grid above.</div>';
                document.getElementById('aqp-detail-name').textContent = '';
                document.getElementById('aqp-toggle').innerHTML = '';
            } else {
                throw new Error(result.message);
            }
        } catch (e) {
            document.getElementById('panel-annotations').innerHTML =
                '<div class="empty-state" style="color:#c0392b;">Error: ' + escapeHtml(e.message) + '</div>';
            alert('Execution Error: ' + e.message);
        } finally {
            btn.disabled = false;
            btn.textContent = 'Analyze';
        }
    }

    function doClear() {
        document.getElementById('query-input').value = '';
        document.getElementById('panel-annotations').innerHTML = '<div class="empty-state">Run a query to see annotations.</div>';
        document.getElementById('qep-canvas').innerHTML = '<div class="empty-state">Run a query to see the QEP.</div>';
        document.getElementById('qep-toggle').innerHTML = '';
        document.getElementById('aqp-grid').innerHTML = '<div class="empty-state" style="grid-column:1/-1;padding:20px;">Run a query to see AQPs.</div>';
        document.getElementById('aqp-canvas').innerHTML = '<div class="empty-state">Select an AQP from the grid above.</div>';
        document.getElementById('aqp-detail-name').textContent = '';
        document.getElementById('aqp-toggle').innerHTML = '';
        document.getElementById('aqp-count').textContent = '';
        currentAqps = []; currentQep = null;
    }

    /* ---- Annotations ---- */
    function setAnnView(mode, btn) {
        annViewMode = mode;
        document.querySelectorAll('.ann-view-toggle button').forEach(b => b.classList.remove('active'));
        if (btn) btn.classList.add('active');
        if (lastQuery && currentAnnotations && currentAnnotations.length > 0)
            renderAnnotations(lastQuery, currentAnnotations);
    }

    function badgeClass(target) {
        if (['scan','join','sort','aggregate'].includes(target)) return 'badge-' + target;
        return 'badge-other';
    }

    function buildHighlightedSql(query, annotations) {
        let sqlHtml = escapeHtml(query);
        let selectPart = '';
        let restPart = sqlHtml;
        const fromMatch = sqlHtml.match(/\bFROM\b/i);
        if (fromMatch) {
            selectPart = sqlHtml.substring(0, fromMatch.index);
            restPart = sqlHtml.substring(fromMatch.index);
        }
        const highlights = [];
        annotations.forEach((ann, idx) => {
            if (!ann.sql_keywords) return;
            ann.sql_keywords.forEach(kw => {
                if (kw && kw.trim() && kw.trim().length > 1)
                    highlights.push({ text: kw.trim(), idx: idx, target: ann.target });
            });
        });
        highlights.sort((a, b) => b.text.length - a.text.length);
        const used = new Set();
        for (const hl of highlights) {
            const escaped = escapeHtml(hl.text);
            const safePattern = escaped.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
            const regex = new RegExp('(?!<[^>]*?)(' + safePattern + ')(?![^<]*?>)', 'i');
            const key = hl.text.toLowerCase();
            if (used.has(key)) continue;
            if (regex.test(restPart)) {
                const badge = '<span class="ann-badge ' + badgeClass(hl.target) + '">' + (hl.idx + 1) + '</span>';
                restPart = restPart.replace(regex,
                    '<span class="sql-highlight hl-' + hl.target + '" data-ann="' + hl.idx + '">$1' + badge + '</span>');
                used.add(key);
            }
        }
        return selectPart + restPart;
    }

    function renderAnnotations(query, annotations) {
        const container = document.getElementById('panel-annotations');
        if (!annotations || annotations.length === 0) {
            container.innerHTML = '<div class="sql-display">' + escapeHtml(query) + '</div>' +
                '<div class="empty-state">No annotations generated.</div>';
            return;
        }

        const sqlHtml = buildHighlightedSql(query, annotations);

        if (annViewMode === 'list') renderAnnList(container, sqlHtml, annotations);
        else if (annViewMode === 'popover') renderAnnPopover(container, sqlHtml, annotations);
        else if (annViewMode === 'margin') renderAnnMargin(container, sqlHtml, annotations);
    }

    /* -- List view (original + index badges) -- */
    function renderAnnList(container, sqlHtml, annotations) {
        let html = '<div class="sql-display">' + sqlHtml + '</div>';
        html += '<ul class="annotation-list">';
        annotations.forEach((ann, idx) => {
            const cls = 'ann-' + ann.target;
            html += '<li class="annotation-item ' + cls + '" data-ann="' + idx + '">';
            html += '<div class="ann-type"><span class="ann-badge ' + badgeClass(ann.target) + '">' + (idx + 1) + '</span> ' + escapeHtml(ann.target) + '</div>';
            html += '<div>' + escapeHtml(ann.description) + '</div>';
            html += '</li>';
        });
        html += '</ul>';
        container.innerHTML = html;
        attachAnnListeners(container, 'list');
    }

    /* -- Popover view -- */
    function renderAnnPopover(container, sqlHtml, annotations) {
        container.innerHTML = '<div class="sql-display" style="position:relative;">' + sqlHtml + '</div>';
        attachAnnListeners(container, 'popover');
    }

    let activePopoverAnn = null;  // track which annotation popover is open

    function showPopover(container, span, annotations) {
        const annIdx = parseInt(span.getAttribute('data-ann'));

        // Toggle: if clicking the same keyword, close it
        if (activePopoverAnn === annIdx) {
            closePopover();
            return;
        }
        closePopover();

        const ann = annotations[annIdx];
        if (!ann) return;

        activePopoverAnn = annIdx;
        const pop = document.createElement('div');
        pop.className = 'ann-popover pop-' + ann.target;
        pop.id = 'active-popover';
        pop.innerHTML = '<button class="pop-close" onclick="closePopover()">&times;</button>' +
            '<div class="ann-type" style="color:inherit;"><span class="ann-badge ' + badgeClass(ann.target) + '">' + (annIdx + 1) + '</span> ' + escapeHtml(ann.target).toUpperCase() + '</div>' +
            '<div style="margin-top:4px;">' + escapeHtml(ann.description) + '</div>';

        const sqlDisplay = container.querySelector('.sql-display');
        sqlDisplay.style.position = 'relative';
        sqlDisplay.appendChild(pop);

        // Position near the keyword
        const spanRect = span.getBoundingClientRect();
        const parentRect = sqlDisplay.getBoundingClientRect();
        pop.style.position = 'absolute';
        pop.style.left = Math.max(0, Math.min(spanRect.left - parentRect.left, parentRect.width - 250)) + 'px';
        pop.style.top = (spanRect.bottom - parentRect.top + 6) + 'px';
    }

    function closePopover() {
        activePopoverAnn = null;
        const existing = document.getElementById('active-popover');
        if (existing) existing.remove();
    }

    /* -- Margin view (side-by-side with connecting lines) -- */
    function renderAnnMargin(container, sqlHtml, annotations) {
        let html = '<div class="ann-margin-wrap">';
        html += '<div class="ann-margin-sql"><div class="sql-display">' + sqlHtml + '</div></div>';
        html += '<div class="ann-margin-svg"><svg id="ann-margin-lines"></svg></div>';
        html += '<div class="ann-margin-cards">';
        annotations.forEach((ann, idx) => {
            const cls = 'ann-' + ann.target;
            html += '<div class="annotation-item ' + cls + '" data-ann="' + idx + '">';
            html += '<div class="ann-type"><span class="ann-badge ' + badgeClass(ann.target) + '">' + (idx + 1) + '</span> ' + escapeHtml(ann.target) + '</div>';
            html += '<div>' + escapeHtml(ann.description) + '</div>';
            html += '</div>';
        });
        html += '</div></div>';
        container.innerHTML = html;
        attachAnnListeners(container, 'margin');
        setTimeout(() => drawMarginLines(container), 60);
    }

    function drawMarginLines(container) {
        const svg = container.querySelector('#ann-margin-lines');
        if (!svg) return;
        const wrap = container.querySelector('.ann-margin-wrap');
        const wrapRect = wrap.getBoundingClientRect();
        const svgCol = container.querySelector('.ann-margin-svg');
        const svgRect = svgCol.getBoundingClientRect();
        const W = svgRect.width;
        const H = Math.max(wrapRect.height, svgRect.height);
        svg.setAttribute('width', W);
        svg.setAttribute('height', H);
        svg.style.height = H + 'px';
        svg.innerHTML = '';

        const colorMap = { scan: '#0d7377', join: '#14a76c', sort: '#e8630a', aggregate: '#6c3483' };

        // Collect all connection data
        const conns = [];
        container.querySelectorAll('.sql-highlight').forEach(span => {
            const annIdx = span.getAttribute('data-ann');
            const card = container.querySelector('.ann-margin-cards .annotation-item[data-ann="' + annIdx + '"]');
            if (!card) return;
            const spanRect = span.getBoundingClientRect();
            const cardRect = card.getBoundingClientRect();
            const y1 = spanRect.top + spanRect.height / 2 - wrapRect.top;
            const y2 = cardRect.top + 14 - wrapRect.top;
            const ann = currentAnnotations[parseInt(annIdx)];
            const color = (ann && colorMap[ann.target]) || '#7f8c8d';
            conns.push({ annIdx, y1, y2, color });
        });

        // Assign staggered X offsets to avoid overlapping vertical segments
        // Sort by vertical midpoint, then spread offsets evenly across the gutter
        const n = conns.length;
        if (n === 0) return;
        const sorted = conns.map((c, i) => ({ ...c, origIdx: i }));
        sorted.sort((a, b) => ((a.y1 + a.y2) / 2) - ((b.y1 + b.y2) / 2));
        const pad = 6;
        const step = n > 1 ? (W - 2 * pad) / (n - 1) : 0;
        sorted.forEach((c, rank) => {
            conns[c.origIdx].xMid = pad + rank * step;
        });

        // Draw elbow polylines: left → xMid at y1 → xMid at y2 → right
        conns.forEach(c => {
            const pts = [
                '0,' + c.y1,
                c.xMid + ',' + c.y1,
                c.xMid + ',' + c.y2,
                W + ',' + c.y2
            ].join(' ');
            const poly = document.createElementNS('http://www.w3.org/2000/svg', 'polyline');
            poly.setAttribute('points', pts);
            poly.setAttribute('stroke', c.color);
            poly.setAttribute('stroke-width', '1.5');
            poly.setAttribute('fill', 'none');
            poly.setAttribute('opacity', '0.5');
            poly.setAttribute('data-ann', c.annIdx);
            svg.appendChild(poly);
        });
    }

    /* -- Shared event attachment -- */
    function attachAnnListeners(container, mode) {
        container.querySelectorAll('.sql-highlight').forEach(span => {
            const annIdx = span.getAttribute('data-ann');
            span.addEventListener('mouseenter', () => highlightPair(container, annIdx, true));
            span.addEventListener('mouseleave', () => highlightPair(container, annIdx, false));
            span.addEventListener('click', () => {
                if (mode === 'popover') {
                    showPopover(container, span, currentAnnotations);
                } else {
                    const card = container.querySelector('.annotation-item[data-ann="' + annIdx + '"]');
                    if (card) card.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
                }
            });
        });
        container.querySelectorAll('.annotation-item').forEach(card => {
            const annIdx = card.getAttribute('data-ann');
            card.addEventListener('mouseenter', () => highlightPair(container, annIdx, true));
            card.addEventListener('mouseleave', () => highlightPair(container, annIdx, false));
        });
    }

    function highlightPair(container, annIdx, active) {
        container.querySelectorAll('.sql-highlight[data-ann="' + annIdx + '"]').forEach(el => el.classList.toggle('hl-active', active));
        container.querySelectorAll('.annotation-item[data-ann="' + annIdx + '"]').forEach(el => el.classList.toggle('ann-active', active));
        // Highlight SVG lines in margin mode
        container.querySelectorAll('polyline[data-ann="' + annIdx + '"]').forEach(el => {
            el.setAttribute('opacity', active ? '1' : '0.5');
            el.setAttribute('stroke-width', active ? '2.5' : '1.5');
        });
        // Cross-panel: highlight corresponding QEP tree nodes
        const nodeIds = annNodeMap[annIdx] || [];
        nodeIds.forEach(nid => {
            const nodeEl = document.querySelector('.tree-node-box[data-node-id="' + nid + '"]');
            if (nodeEl) nodeEl.classList.toggle('node-highlighted', active);
        });
    }

    /* ---- QEP Detail ---- */
    function renderQEPDetail(qep) {
        const canvas = document.getElementById('qep-canvas');
        const toggle = document.getElementById('qep-toggle');
        if (!qep || qep.length === 0) {
            canvas.innerHTML = '<div class="empty-state">No QEP data.</div>';
            toggle.innerHTML = '';
            return;
        }
        resetPanZoom('qep');
        nodeIdCounter = 0;
        nodeMetadata = {};

        const cost = qep[0].Plan['Total Cost'];
        let html = '<div class="qep-cost">Total Cost: <span class="cost-value">' + cost.toFixed(1) + '</span></div>';
        html += '<div id="qep-tree-view" class="tree-container">';
        html += '<ul class="tree"><li>' + buildTreeHtml(qep[0].Plan) + '</li></ul>';
        html += '</div>';
        html += '<div id="qep-json-view" style="display:none;">';
        html += '<div class="json-display">' + escapeHtml(JSON.stringify(qep, null, 2)) + '</div>';
        html += '</div>';
        canvas.innerHTML = html;

        toggle.innerHTML = '<button class="active" onclick="toggleView(\'qep\',\'tree\',this)">Tree</button>' +
            '<button onclick="toggleView(\'qep\',\'json\',this)">JSON</button>';

        // Auto-fit after DOM renders (use timeout for stable layout)
        setTimeout(() => { fitToViewport('qep'); }, 80);
    }

    /* ---- AQP Grid ---- */
    function renderAQPGrid(aqps, qep) {
        const grid = document.getElementById('aqp-grid');
        const countEl = document.getElementById('aqp-count');
        if (!aqps || aqps.length === 0) {
            grid.innerHTML = '<div class="empty-state" style="grid-column:1/-1;">No AQPs generated.</div>';
            countEl.textContent = '';
            return;
        }

        const qepCost = qep[0].Plan['Total Cost'];
        let uniqueCount = 0;

        let html = '';
        aqps.forEach((aqp, idx) => {
            if (!aqp.plan) return;
            const aqpCost = aqp.plan[0].Plan['Total Cost'];
            const ratio = (aqpCost / qepCost).toFixed(1);
            const isSame = Math.abs(aqpCost - qepCost) < 0.01;
            if (!isSame) uniqueCount++;

            html += '<div class="aqp-cell' + (isSame ? ' aqp-same' : '') + '" data-aqp="' + idx + '" onclick="selectAQP(' + idx + ')">';
            html += '<div class="aqp-cell-name">' + escapeHtml(aqp.name) + '</div>';
            html += '<div class="aqp-cell-cost">Cost: ' + aqpCost.toFixed(1) + '</div>';
            html += '<div class="aqp-cell-diff">' + (isSame ? 'Same as QEP' : ratio + 'x of QEP') + '</div>';
            html += '</div>';
        });
        grid.innerHTML = html;
        countEl.textContent = '(' + uniqueCount + ' different)';
    }

    function selectAQP(idx) {
        // Highlight selected cell
        document.querySelectorAll('.aqp-cell').forEach(c => c.classList.remove('aqp-selected'));
        const cell = document.querySelector('.aqp-cell[data-aqp="' + idx + '"]');
        if (cell) cell.classList.add('aqp-selected');

        const aqp = currentAqps[idx];
        const canvas = document.getElementById('aqp-canvas');
        const toggle = document.getElementById('aqp-toggle');
        const nameEl = document.getElementById('aqp-detail-name');

        if (!aqp || !aqp.plan) {
            canvas.innerHTML = '<div class="empty-state">No plan data for this AQP.</div>';
            nameEl.textContent = aqp ? aqp.name : '';
            toggle.innerHTML = '';
            return;
        }

        resetPanZoom('aqp');
        nameEl.textContent = aqp.name;

        const cost = aqp.plan[0].Plan['Total Cost'];
        let html = '<div class="qep-cost">Cost: <span class="cost-value">' + cost.toFixed(1) + '</span></div>';
        html += '<div id="aqp-tree-view" class="tree-container">';
        html += '<ul class="tree"><li>' + buildTreeHtml(aqp.plan[0].Plan) + '</li></ul>';
        html += '</div>';
        html += '<div id="aqp-json-view" style="display:none;">';
        html += '<div class="json-display">' + escapeHtml(JSON.stringify(aqp.plan, null, 2)) + '</div>';
        html += '</div>';
        canvas.innerHTML = html;

        toggle.innerHTML = '<button class="active" onclick="toggleView(\'aqp\',\'tree\',this)">Tree</button>' +
            '<button onclick="toggleView(\'aqp\',\'json\',this)">JSON</button>';

        // Auto-fit after DOM renders (use timeout for stable layout)
        setTimeout(() => { fitToViewport('aqp'); }, 80);
    }

    function toggleView(panel, view, btn) {
        btn.parentElement.querySelectorAll('button').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        document.getElementById(panel + '-tree-view').style.display = view === 'tree' ? 'flex' : 'none';
        document.getElementById(panel + '-json-view').style.display = view === 'json' ? 'block' : 'none';
    }

    /* ---- Pan & Zoom ---- */
    function resetPanZoom(panel) {
        panelState[panel] = { scale: 1, x: 0, y: 0, dragging: false, startX: 0, startY: 0 };
        applyTransform(panel);
    }

    function applyTransform(panel) {
        const canvas = document.getElementById(panel + '-canvas');
        const s = panelState[panel];
        canvas.style.transform = 'translate(' + s.x + 'px,' + s.y + 'px) scale(' + s.scale + ')';
    }

    function fitToViewport(panel) {
        const vp = document.getElementById(panel + '-viewport');
        const canvas = document.getElementById(panel + '-canvas');
        if (!vp || !canvas) return;
        // Temporarily reset transform to measure natural size
        canvas.style.transform = 'translate(0,0) scale(1)';
        // Force reflow
        void canvas.offsetHeight;
        const cw = canvas.scrollWidth;
        const ch = canvas.scrollHeight;
        const vw = vp.clientWidth;
        const vh = vp.clientHeight;
        if (cw === 0 || ch === 0 || vw === 0 || vh === 0) { resetPanZoom(panel); return; }
        const scaleX = vw / cw;
        const scaleY = vh / ch;
        const scale = Math.min(scaleX, scaleY, 1); // don't enlarge beyond 1
        // Position at top-left corner
        panelState[panel] = { scale: scale, x: 0, y: 0, dragging: false, startX: 0, startY: 0 };
        applyTransform(panel);
    }

    function zoomPanel(panel, delta) {
        const s = panelState[panel];
        if (delta === 0) { fitToViewport(panel); return; }
        s.scale = Math.max(0.2, Math.min(3, s.scale + delta));
        applyTransform(panel);
    }

    // Wire up drag and scroll-zoom for each viewport
    ['qep', 'aqp'].forEach(panel => {
        const vp = document.getElementById(panel + '-viewport');

        vp.addEventListener('mousedown', e => {
            if (e.button !== 0) return;
            const s = panelState[panel];
            s.dragging = true;
            s.startX = e.clientX - s.x;
            s.startY = e.clientY - s.y;
            e.preventDefault();
        });

        vp.addEventListener('mousemove', e => {
            const s = panelState[panel];
            if (!s.dragging) return;
            s.x = e.clientX - s.startX;
            s.y = e.clientY - s.startY;
            applyTransform(panel);
        });

        vp.addEventListener('mouseup', () => { panelState[panel].dragging = false; });
        vp.addEventListener('mouseleave', () => { panelState[panel].dragging = false; });

        vp.addEventListener('wheel', e => {
            e.preventDefault();
            const s = panelState[panel];
            const delta = e.deltaY > 0 ? -0.08 : 0.08;
            s.scale = Math.max(0.2, Math.min(3, s.scale + delta));
            applyTransform(panel);
        }, { passive: false });
    });

    /* ---- Tree builder ---- */
    function getNodeClass(nodeType) {
        const t = nodeType.toLowerCase();
        if (t.includes('scan')) return 'node-scan';
        if (t.includes('join') || t.includes('nested loop')) return 'node-join';
        if (t.includes('sort')) return 'node-sort';
        if (t.includes('aggregate') || t.includes('group')) return 'node-aggregate';
        return 'node-other';
    }

    function buildTreeHtml(node) {
        if (!node) return '';
        const cls = getNodeClass(node['Node Type'] || '');
        const nodeType = escapeHtml(node['Node Type'] || 'Unknown');
        const cost = (node['Total Cost'] || 0).toFixed(1);
        const rows = node['Plan Rows'] || 0;
        const nid = nodeIdCounter++;

        // Store metadata for annotation matching
        const condition = node['Hash Cond'] || node['Merge Cond'] || node['Join Filter'] || '';
        nodeMetadata[nid] = {
            nodeType: node['Node Type'] || '',
            relation: (node['Relation Name'] || '').toLowerCase(),
            condition: condition.replace(/^\(|\)$/g, '').toLowerCase(),
            sortKey: (node['Sort Key'] || []).join(', ').toLowerCase(),
            groupKey: (node['Group Key'] || []).join(', ').toLowerCase()
        };

        let detailParts = [];
        if (node['Relation Name']) {
            let r = escapeHtml(node['Relation Name']);
            if (node['Alias'] && node['Alias'] !== node['Relation Name']) r += ' (' + escapeHtml(node['Alias']) + ')';
            detailParts.push(r);
        }
        if (node['Index Name']) detailParts.push('Index: ' + escapeHtml(node['Index Name']));
        if (node['Hash Cond']) detailParts.push(escapeHtml(node['Hash Cond']));
        if (node['Merge Cond']) detailParts.push(escapeHtml(node['Merge Cond']));
        if (node['Join Type']) detailParts.push('Join: ' + escapeHtml(node['Join Type']));
        if (node['Filter']) detailParts.push('Filter: ' + escapeHtml(node['Filter']));
        if (node['Sort Key']) detailParts.push('Sort: ' + escapeHtml(node['Sort Key'].join(', ')));
        if (node['Group Key']) detailParts.push('Group: ' + escapeHtml(node['Group Key'].join(', ')));
        const detail = detailParts.join('<br>');

        let html = '<div class="tree-node-box ' + cls + '" data-node-id="' + nid + '">';
        html += '<div class="tree-node-type">' + nodeType + '</div>';
        html += '<div class="tree-node-content">';
        if (detail) html += '<div class="tree-node-detail">' + detail + '</div>';
        html += '<div class="tree-node-cost">Cost: ' + cost + ' | Rows: ' + rows + '</div>';
        html += '</div>';
        html += '</div>';

        const children = node['Plans'] || [];
        if (children.length > 0) {
            html += '<ul>';
            for (const child of children) {
                html += '<li>' + buildTreeHtml(child) + '</li>';
            }
            html += '</ul>';
        }
        return html;
    }

    function escapeHtml(text) {
        const div = document.createElement('div');
        div.appendChild(document.createTextNode(text));
        return div.innerHTML;
    }

    /* ---- Annotation-to-Node mapping ---- */
    function buildAnnNodeMap() {
        annNodeMap = {};
        if (!currentAnnotations || !currentAnnotations.length) return;

        currentAnnotations.forEach((ann, idx) => {
            const matches = [];
            const target = ann.target;
            const relation = (ann.relation || '').toLowerCase();
            const keywords = (ann.sql_keywords || []).map(k => k.toLowerCase().replace(/^\(|\)$/g, ''));

            for (const [nid, meta] of Object.entries(nodeMetadata)) {
                const nt = meta.nodeType.toLowerCase();

                if (target === 'scan' && nt.includes('scan') && relation && meta.relation === relation) {
                    matches.push(nid);
                } else if (target === 'join' && (nt.includes('join') || nt.includes('nested loop'))) {
                    // Match by condition
                    if (meta.condition && keywords.length > 0) {
                        const cond = meta.condition.replace(/^\(|\)$/g, '');
                        for (const kw of keywords) {
                            if (cond === kw || cond.replace(/\s/g,'') === kw.replace(/\s/g,'')) {
                                matches.push(nid);
                                break;
                            }
                        }
                    } else if (!meta.condition && keywords.length === 0) {
                        matches.push(nid);
                    }
                } else if (target === 'sort' && nt.includes('sort')) {
                    if (meta.sortKey && keywords.length > 0) {
                        for (const kw of keywords) {
                            if (meta.sortKey.includes(kw)) { matches.push(nid); break; }
                        }
                    } else if (!meta.sortKey) {
                        matches.push(nid);
                    }
                } else if (target === 'aggregate' && (nt.includes('aggregate') || nt.includes('group'))) {
                    if (meta.groupKey && keywords.length > 0) {
                        for (const kw of keywords) {
                            if (meta.groupKey.includes(kw)) { matches.push(nid); break; }
                        }
                    } else if (!meta.groupKey && keywords.length === 0) {
                        matches.push(nid);
                    }
                }
            }
            if (matches.length > 0) annNodeMap[idx] = matches;
        });
    }

    /* ---- Column resize handles ---- */
    (function() {
        const row = document.getElementById('bottom-row');
        const handles = row.querySelectorAll('.col-resize-handle');
        const cols = [document.getElementById('col-0'), document.getElementById('col-1'), document.getElementById('col-2')];

        handles.forEach(handle => {
            let startX, leftW, rightW, leftCol, rightCol;

            handle.addEventListener('mousedown', e => {
                e.preventDefault();
                const idx = parseInt(handle.getAttribute('data-col'));
                leftCol = cols[idx];
                rightCol = cols[idx + 1];
                startX = e.clientX;
                leftW = leftCol.getBoundingClientRect().width;
                rightW = rightCol.getBoundingClientRect().width;
                handle.classList.add('active');

                function onMove(ev) {
                    const dx = ev.clientX - startX;
                    const newLeft = Math.max(120, leftW + dx);
                    const newRight = Math.max(120, rightW - dx);
                    leftCol.style.flex = '0 0 ' + newLeft + 'px';
                    rightCol.style.flex = '0 0 ' + newRight + 'px';
                    redrawMarginIfActive();
                }
                function onUp() {
                    handle.classList.remove('active');
                    document.removeEventListener('mousemove', onMove);
                    document.removeEventListener('mouseup', onUp);
                    redrawMarginIfActive();
                }
                document.addEventListener('mousemove', onMove);
                document.addEventListener('mouseup', onUp);
            });
        });
    })();

    /* ---- Redraw margin lines on resize ---- */
    function redrawMarginIfActive() {
        if (annViewMode !== 'margin') return;
        const container = document.getElementById('panel-annotations');
        if (container) drawMarginLines(container);
    }
    window.addEventListener('resize', redrawMarginIfActive);
</script>

</body>
</html>"""


# ------------------------------------------------------------------ Routes
@app.route("/")
def index():
    """Serve the main HTML page from the embedded string."""
    from flask import make_response
    resp = make_response(_INDEX_HTML)
    resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    resp.headers["Pragma"] = "no-cache"
    resp.headers["Expires"] = "0"
    return resp


@app.route("/api/connect", methods=["POST"])
def api_connect():
    """Handle DB connection request from the frontend."""
    global _conn
    try:
        data = request.get_json()
        host = data.get("host", "localhost")
        port = data.get("port", "5432")
        dbname = data.get("dbname", "TPC-H")
        user = data.get("user", "postgres")
        password = data.get("password", "")

        if _conn:
            try:
                _conn.close()
            except Exception:
                pass

        _conn = _on_connect_callback(host, port, dbname, user, password)
        return jsonify({"status": "ok", "message": f"Connected to {dbname}"})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 400


@app.route("/api/execute", methods=["POST"])
def api_execute():
    """Handle query analysis request from the frontend."""
    global _conn
    try:
        if not _conn:
            return jsonify({"status": "error", "message": "Not connected to database."}), 400

        data = request.get_json()
        query = data.get("query", "").strip()

        if not query:
            return jsonify({"status": "error", "message": "Query is empty."}), 400

        result = _on_execute_callback(_conn, query)
        return jsonify({"status": "ok", "data": result})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 400


def launch_app(host="127.0.0.1", port=5000):
    """Launch the Flask web server and open the browser."""
    url = f"http://{host}:{port}"
    threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    print(f"Starting server at {url}")
    app.run(host=host, port=port, debug=False)
