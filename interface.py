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
    <title>SC3020 - SQL Query Annotation Tool</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }

        body {
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            background: #f0f2f5;
            color: #333;
            min-height: 100vh;
        }

        header {
            background: linear-gradient(135deg, #1a1a2e, #16213e);
            color: white;
            padding: 16px 32px;
            font-size: 20px;
            font-weight: 600;
            letter-spacing: 0.5px;
        }

        .container {
            max-width: 1400px;
            margin: 0 auto;
            padding: 20px;
        }

        .panel {
            background: white;
            border-radius: 10px;
            padding: 20px;
            margin-bottom: 16px;
            box-shadow: 0 2px 8px rgba(0,0,0,0.08);
        }

        .panel-title {
            font-size: 14px;
            font-weight: 600;
            text-transform: uppercase;
            color: #666;
            margin-bottom: 12px;
            letter-spacing: 0.5px;
        }

        .conn-grid {
            display: flex;
            gap: 12px;
            align-items: end;
            flex-wrap: wrap;
        }

        .conn-field {
            display: flex;
            flex-direction: column;
            gap: 4px;
        }

        .conn-field label {
            font-size: 12px;
            color: #888;
            font-weight: 500;
        }

        .conn-field input {
            padding: 8px 12px;
            border: 1px solid #ddd;
            border-radius: 6px;
            font-size: 14px;
            width: 150px;
            transition: border-color 0.2s;
        }

        .conn-field input:focus {
            outline: none;
            border-color: #4a90d9;
            box-shadow: 0 0 0 3px rgba(74, 144, 217, 0.1);
        }

        .btn {
            padding: 8px 20px;
            border: none;
            border-radius: 6px;
            font-size: 14px;
            font-weight: 500;
            cursor: pointer;
            transition: all 0.2s;
        }

        .btn-primary { background: #4a90d9; color: white; }
        .btn-primary:hover { background: #3a7bc8; }
        .btn-success { background: #27ae60; color: white; }
        .btn-success:hover { background: #219a52; }
        .btn-secondary { background: #e0e0e0; color: #555; }
        .btn-secondary:hover { background: #d0d0d0; }
        .btn:disabled { opacity: 0.5; cursor: not-allowed; }

        .status-badge {
            display: inline-block;
            padding: 6px 14px;
            border-radius: 20px;
            font-size: 13px;
            font-weight: 500;
        }

        .status-disconnected { background: #fde8e8; color: #c0392b; }
        .status-connected { background: #e8f8f0; color: #27ae60; }

        .query-area {
            width: 100%;
            min-height: 120px;
            padding: 14px;
            border: 1px solid #ddd;
            border-radius: 8px;
            font-family: 'Consolas', 'Courier New', monospace;
            font-size: 14px;
            line-height: 1.5;
            resize: vertical;
            transition: border-color 0.2s;
        }

        .query-area:focus {
            outline: none;
            border-color: #4a90d9;
            box-shadow: 0 0 0 3px rgba(74, 144, 217, 0.1);
        }

        .btn-row { display: flex; gap: 10px; margin-top: 12px; }

        .tabs {
            display: flex;
            border-bottom: 2px solid #e0e0e0;
            margin-bottom: 0;
        }

        .tab-btn {
            padding: 10px 24px;
            background: none;
            border: none;
            font-size: 14px;
            font-weight: 500;
            color: #888;
            cursor: pointer;
            border-bottom: 2px solid transparent;
            margin-bottom: -2px;
            transition: all 0.2s;
        }

        .tab-btn:hover { color: #555; }
        .tab-btn.active { color: #4a90d9; border-bottom-color: #4a90d9; }

        .tab-content { display: none; padding: 20px 0; }
        .tab-content.active { display: block; }

        .annotation-list { list-style: none; }

        .annotation-item {
            padding: 14px 18px;
            margin-bottom: 10px;
            border-radius: 8px;
            border-left: 4px solid;
            font-size: 14px;
            line-height: 1.6;
            cursor: pointer;
            transition: box-shadow 0.2s, transform 0.15s;
        }

        .annotation-item:hover {
            transform: translateX(4px);
        }

        .annotation-item.ann-active {
            box-shadow: 0 0 0 2px rgba(74,144,217,0.5);
        }

        .ann-scan { background: #e8f6f7; border-color: #0d7377; }
        .ann-join { background: #e8f8f0; border-color: #14a76c; }
        .ann-sort { background: #fef3e8; border-color: #e8630a; }
        .ann-aggregate { background: #f3edf8; border-color: #6c3483; }
        .ann-limit, .ann-unique, .ann-materialize, .ann-subquery, .ann-cte { background: #f5f5f5; border-color: #7f8c8d; }

        .ann-type {
            font-weight: 700;
            text-transform: uppercase;
            font-size: 11px;
            letter-spacing: 0.5px;
            margin-bottom: 4px;
        }

        /* SQL keyword highlights */
        .sql-highlight {
            padding: 1px 3px;
            border-radius: 3px;
            cursor: pointer;
            border-bottom: 2px solid;
            transition: background 0.2s;
            font-weight: 600;
        }
        .sql-highlight:hover {
            filter: brightness(0.92);
        }
        .sql-highlight.hl-scan { background: #d0eeef; border-color: #0d7377; color: #0d7377; }
        .sql-highlight.hl-join { background: #cef2e2; border-color: #14a76c; color: #14a76c; }
        .sql-highlight.hl-sort { background: #fde8d2; border-color: #e8630a; color: #e8630a; }
        .sql-highlight.hl-aggregate { background: #e8daf0; border-color: #6c3483; color: #6c3483; }
        .sql-highlight.hl-active {
            filter: brightness(0.85);
            box-shadow: 0 0 0 2px currentColor;
        }

        .ann-scan .ann-type { color: #0d7377; }
        .ann-join .ann-type { color: #14a76c; }
        .ann-sort .ann-type { color: #e8630a; }
        .ann-aggregate .ann-type { color: #6c3483; }

        .json-display {
            background: #1e1e2e;
            color: #cdd6f4;
            padding: 20px;
            border-radius: 8px;
            font-family: 'Consolas', 'Courier New', monospace;
            font-size: 13px;
            line-height: 1.5;
            overflow-x: auto;
            white-space: pre-wrap;
            max-height: 500px;
            overflow-y: auto;
        }

        .qep-cost {
            font-size: 20px;
            font-weight: 700;
            margin-bottom: 14px;
            color: #1a1a2e;
            display: flex;
            align-items: center;
            gap: 10px;
        }
        .qep-cost .cost-value {
            font-size: 24px;
            font-weight: 800;
            color: #4a90d9;
        }
        .aqp-section { margin-bottom: 20px; }
        .aqp-header { font-weight: 600; font-size: 15px; color: #16213e; margin-bottom: 4px; }
        .aqp-meta { font-size: 13px; color: #888; margin-bottom: 8px; }

        .sql-display {
            background: #f8f9fa;
            padding: 16px;
            border-radius: 8px;
            font-family: 'Consolas', 'Courier New', monospace;
            font-size: 14px;
            line-height: 1.6;
            border: 1px solid #e0e0e0;
            margin-bottom: 16px;
            white-space: pre-wrap;
        }

        .loading { text-align: center; padding: 40px; color: #888; }

        .spinner {
            display: inline-block;
            width: 24px; height: 24px;
            border: 3px solid #e0e0e0;
            border-top-color: #4a90d9;
            border-radius: 50%;
            animation: spin 0.8s linear infinite;
            margin-right: 8px;
            vertical-align: middle;
        }

        @keyframes spin { to { transform: rotate(360deg); } }

        .empty-state { text-align: center; padding: 60px 20px; color: #aaa; font-size: 15px; }

        /* --- Tree Visualization (CSS-connector based) --- */
        .tree-container {
            overflow-x: auto;
            padding: 30px 20px;
            display: flex;
            justify-content: center;
        }

        .tree,
        .tree ul {
            padding: 0;
            margin: 0;
            list-style: none;
            position: relative;
            display: flex;
            justify-content: center;
        }

        .tree ul {
            padding-top: 40px;
        }

        /* Vertical stem from parent box down to the children horizontal bar */
        .tree ul::before {
            content: '';
            position: absolute;
            top: 0;
            left: 50%;
            width: 0;
            height: 40px;
            border-left: 2px solid #b0bec5;
        }

        .tree li {
            display: flex;
            flex-direction: column;
            align-items: center;
            position: relative;
            padding-top: 40px;
            padding-left: 12px;
            padding-right: 12px;
        }

        /* Root li: no top padding, no connectors */
        .tree > li {
            padding-top: 0;
        }

        .tree > li::before,
        .tree > li::after {
            display: none;
        }

        /* Vertical line up from each child node to the horizontal bar */
        .tree li::before {
            content: '';
            position: absolute;
            top: 0;
            left: 50%;
            width: 0;
            height: 40px;
            border-left: 2px solid #b0bec5;
        }

        /* Horizontal bar connecting siblings */
        .tree li::after {
            content: '';
            position: absolute;
            top: 0;
            left: 0;
            width: 100%;
            height: 0;
            border-top: 2px solid #b0bec5;
        }

        /* First child: horizontal bar only right half */
        .tree li:first-child::after {
            left: 50%;
            width: 50%;
        }

        /* Last child: horizontal bar only left half */
        .tree li:last-child::after {
            left: 0;
            width: 50%;
        }

        /* Only child: no horizontal bar at all */
        .tree li:only-child::after {
            display: none;
        }

        .tree-node-box {
            background: white;
            border: 2px solid #4a90d9;
            border-radius: 10px;
            padding: 0;
            min-width: 160px;
            max-width: 260px;
            text-align: center;
            position: relative;
            cursor: default;
            transition: box-shadow 0.2s;
            z-index: 1;
            overflow: hidden;
            display: flex;
            flex-direction: column;
        }

        .tree-node-box:hover {
            box-shadow: 0 4px 12px rgba(74, 144, 217, 0.25);
        }

        .tree-node-type {
            font-weight: 700;
            font-size: 14px;
            color: white;
            background: #4a90d9;
            padding: 6px 14px;
            order: 3;
        }

        .tree-node-content {
            padding: 10px 14px;
            order: 1;
        }

        .tree-node-detail {
            font-size: 13px;
            font-weight: 500;
            color: #333;
            line-height: 1.5;
            margin-bottom: 4px;
        }

        .tree-node-cost {
            font-size: 10px;
            color: #888;
            font-weight: 500;
        }

        /* Color variants for node types */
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

        .view-toggle {
            display: inline-flex;
            gap: 0;
            margin-bottom: 14px;
            border-radius: 6px;
            overflow: hidden;
            border: 1px solid #ddd;
        }

        .view-toggle button {
            padding: 6px 16px;
            border: none;
            background: #f5f5f5;
            font-size: 13px;
            cursor: pointer;
            color: #666;
            transition: all 0.2s;
        }

        .view-toggle button.active {
            background: #4a90d9;
            color: white;
        }
    </style>
</head>
<body>

<header>SC3020 &mdash; SQL Query Annotation Tool</header>

<div class="container">

    <!-- Connection Panel -->
    <div class="panel">
        <div class="panel-title">Database Connection</div>
        <div class="conn-grid">
            <div class="conn-field">
                <label>Host</label>
                <input type="text" id="inp-host" value="127.0.0.1">
            </div>
            <div class="conn-field">
                <label>Port</label>
                <input type="text" id="inp-port" value="5432">
            </div>
            <div class="conn-field">
                <label>Database</label>
                <input type="text" id="inp-dbname" value="TPC-H">
            </div>
            <div class="conn-field">
                <label>User</label>
                <input type="text" id="inp-user" value="postgres">
            </div>
            <div class="conn-field">
                <label>Password</label>
                <input type="password" id="inp-password" value="">
            </div>
            <button class="btn btn-primary" id="btn-connect" onclick="doConnect()">Connect</button>
            <span class="status-badge status-disconnected" id="conn-status">Not connected</span>
        </div>
    </div>

    <!-- Query Panel -->
    <div class="panel">
        <div class="panel-title">SQL Query</div>
        <textarea class="query-area" id="query-input" placeholder="Enter your SQL query here..."></textarea>
        <div class="btn-row">
            <button class="btn btn-success" id="btn-execute" onclick="doExecute()" disabled>Analyze Query</button>
            <button class="btn btn-secondary" onclick="doClear()">Clear</button>
        </div>
    </div>

    <!-- Results Panel -->
    <div class="panel" id="results-panel" style="display: none;">
        <div class="tabs">
            <button class="tab-btn active" onclick="switchTab('annotations', this)">Annotations</button>
            <button class="tab-btn" onclick="switchTab('qep', this)">QEP</button>
            <button class="tab-btn" onclick="switchTab('aqps', this)">AQPs</button>
        </div>

        <div class="tab-content active" id="tab-annotations">
            <div class="empty-state">Run a query to see annotations.</div>
        </div>
        <div class="tab-content" id="tab-qep">
            <div class="empty-state">Run a query to see the QEP.</div>
        </div>
        <div class="tab-content" id="tab-aqps">
            <div class="empty-state">Run a query to see AQPs.</div>
        </div>
    </div>

</div>

<script>
    let connected = false;

    function switchTab(tabId, btn) {
        document.querySelectorAll('.tab-content').forEach(t => t.classList.remove('active'));
        document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
        document.getElementById('tab-' + tabId).classList.add('active');
        btn.classList.add('active');
    }

    async function doConnect() {
        const btn = document.getElementById('btn-connect');
        const status = document.getElementById('conn-status');
        btn.disabled = true;
        btn.textContent = 'Connecting...';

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
                status.textContent = data.message;
                status.className = 'status-badge status-connected';
                document.getElementById('btn-execute').disabled = false;
            } else {
                throw new Error(data.message);
            }
        } catch (e) {
            status.textContent = 'Connection failed';
            status.className = 'status-badge status-disconnected';
            alert('Connection Error: ' + e.message);
        } finally {
            btn.disabled = false;
            btn.textContent = 'Connect';
        }
    }

    async function doExecute() {
        const query = document.getElementById('query-input').value.trim();
        if (!query) { alert('Please enter an SQL query.'); return; }

        const btn = document.getElementById('btn-execute');
        btn.disabled = true;
        btn.textContent = 'Analyzing...';

        document.getElementById('results-panel').style.display = 'block';
        document.getElementById('tab-annotations').innerHTML =
            '<div class="loading"><span class="spinner"></span>Analyzing query...</div>';

        try {
            const resp = await fetch('/api/execute', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ query })
            });
            const result = await resp.json();

            if (result.status === 'ok') {
                renderAnnotations(query, result.data.annotations);
                renderQEP(result.data.qep);
                renderAQPs(result.data.aqps);
                switchTab('annotations', document.querySelector('.tab-btn'));
            } else {
                throw new Error(result.message);
            }
        } catch (e) {
            document.getElementById('tab-annotations').innerHTML =
                '<div class="empty-state" style="color:#c0392b;">Error: ' + escapeHtml(e.message) + '</div>';
            alert('Execution Error: ' + e.message);
        } finally {
            btn.disabled = false;
            btn.textContent = 'Analyze Query';
        }
    }

    function doClear() {
        document.getElementById('query-input').value = '';
        document.getElementById('tab-annotations').innerHTML = '<div class="empty-state">Run a query to see annotations.</div>';
        document.getElementById('tab-qep').innerHTML = '<div class="empty-state">Run a query to see the QEP.</div>';
        document.getElementById('tab-aqps').innerHTML = '<div class="empty-state">Run a query to see AQPs.</div>';
    }

    function renderAnnotations(query, annotations) {
        const container = document.getElementById('tab-annotations');

        if (!annotations || annotations.length === 0) {
            container.innerHTML = '<div class="sql-display">' + escapeHtml(query) + '</div>' +
                '<div class="empty-state">No annotations generated.</div>';
            return;
        }

        // Build highlighted SQL
        let sqlHtml = escapeHtml(query);

        // Collect all highlights: {text, annIdx, target}
        const highlights = [];
        annotations.forEach((ann, idx) => {
            if (!ann.sql_keywords) return;
            ann.sql_keywords.forEach(kw => {
                if (kw && kw.trim() && kw.trim().length > 1) {
                    highlights.push({ text: kw.trim(), idx: idx, target: ann.target });
                }
            });
        });

        // Sort by length descending so longer matches are replaced first
        highlights.sort((a, b) => b.text.length - a.text.length);

        // Replace each keyword (case-insensitive, first match only per keyword)
        const used = new Set();
        for (const hl of highlights) {
            const escaped = escapeHtml(hl.text);
            const safePattern = escaped.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
            const regex = new RegExp('(?!<[^>]*?)(' + safePattern + ')(?![^<]*?>)', 'i');
            const key = hl.text.toLowerCase();
            if (used.has(key)) continue;
            if (regex.test(sqlHtml)) {
                sqlHtml = sqlHtml.replace(regex,
                    '<span class="sql-highlight hl-' + hl.target + '" data-ann="' + hl.idx + '">$1</span>');
                used.add(key);
            }
        }

        let html = '<div class="sql-display">' + sqlHtml + '</div>';

        // Annotation cards
        html += '<ul class="annotation-list">';
        annotations.forEach((ann, idx) => {
            const cls = 'ann-' + ann.target;
            html += '<li class="annotation-item ' + cls + '" data-ann="' + idx + '">';
            html += '<div class="ann-type">' + escapeHtml(ann.target) + '</div>';
            html += '<div>' + escapeHtml(ann.description) + '</div>';
            html += '</li>';
        });
        html += '</ul>';

        container.innerHTML = html;

        // Wire up hover/click interactions between SQL highlights and annotation cards
        container.querySelectorAll('.sql-highlight').forEach(span => {
            const annIdx = span.getAttribute('data-ann');
            span.addEventListener('mouseenter', () => highlightPair(container, annIdx, true));
            span.addEventListener('mouseleave', () => highlightPair(container, annIdx, false));
            span.addEventListener('click', () => {
                const card = container.querySelector('.annotation-item[data-ann="' + annIdx + '"]');
                if (card) card.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
            });
        });

        container.querySelectorAll('.annotation-item').forEach(card => {
            const annIdx = card.getAttribute('data-ann');
            card.addEventListener('mouseenter', () => highlightPair(container, annIdx, true));
            card.addEventListener('mouseleave', () => highlightPair(container, annIdx, false));
        });
    }

    function highlightPair(container, annIdx, active) {
        container.querySelectorAll('.sql-highlight[data-ann="' + annIdx + '"]').forEach(el => {
            el.classList.toggle('hl-active', active);
        });
        container.querySelectorAll('.annotation-item[data-ann="' + annIdx + '"]').forEach(el => {
            el.classList.toggle('ann-active', active);
        });
    }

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

        let html = '<div class="tree-node-box ' + cls + '">';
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

    function renderPlanWithToggle(containerId, plan, label) {
        const cost = plan[0].Plan['Total Cost'];
        let html = '<div class="qep-cost">' + escapeHtml(label) + ' Total Cost: <span class="cost-value">' + cost.toFixed(1) + '</span></div>';
        html += '<div class="view-toggle">';
        html += '<button class="active" onclick="showView(this, \'' + containerId + '\', \'tree\')">Tree</button>';
        html += '<button onclick="showView(this, \'' + containerId + '\', \'json\')">JSON</button>';
        html += '</div>';
        html += '<div id="' + containerId + '-tree" class="tree-container">';
        html += '<ul class="tree"><li>' + buildTreeHtml(plan[0].Plan) + '</li></ul>';
        html += '</div>';
        html += '<div id="' + containerId + '-json" style="display:none;">';
        html += '<div class="json-display">' + escapeHtml(JSON.stringify(plan, null, 2)) + '</div>';
        html += '</div>';
        return html;
    }

    function showView(btn, containerId, view) {
        btn.parentElement.querySelectorAll('button').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        document.getElementById(containerId + '-tree').style.display = view === 'tree' ? 'block' : 'none';
        document.getElementById(containerId + '-json').style.display = view === 'json' ? 'block' : 'none';
    }

    function renderQEP(qep) {
        const container = document.getElementById('tab-qep');
        if (!qep || qep.length === 0) {
            container.innerHTML = '<div class="empty-state">No QEP data.</div>';
            return;
        }
        container.innerHTML = renderPlanWithToggle('qep-view', qep, 'QEP');
    }

    function renderAQPs(aqps) {
        const container = document.getElementById('tab-aqps');
        if (!aqps || aqps.length === 0) {
            container.innerHTML = '<div class="empty-state">No AQPs generated.</div>';
            return;
        }

        let html = '';
        for (let i = 0; i < aqps.length; i++) {
            const aqp = aqps[i];
            html += '<div class="aqp-section">';
            html += '<div class="aqp-header">' + escapeHtml(aqp.name) + '</div>';
            html += '<div class="aqp-meta">Disabled: ' + escapeHtml(aqp.disabled.join(', ')) + '</div>';

            if (aqp.plan) {
                html += renderPlanWithToggle('aqp-view-' + i, aqp.plan, aqp.name);
            } else if (aqp.error) {
                html += '<div class="aqp-meta" style="color:#c0392b;">Error: ' + escapeHtml(aqp.error) + '</div>';
            }
            html += '</div>';
        }
        container.innerHTML = html;
    }

    function escapeHtml(text) {
        const div = document.createElement('div');
        div.appendChild(document.createTextNode(text));
        return div.innerHTML;
    }
</script>

</body>
</html>"""


# ------------------------------------------------------------------ Routes
@app.route("/")
def index():
    """Serve the main HTML page from the embedded string."""
    return _INDEX_HTML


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
