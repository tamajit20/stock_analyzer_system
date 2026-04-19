// Stock Analyzer Dashboard JavaScript

const UPDATE_INTERVAL = 10000;

const API = {
    stats: '/api/stats',
    signals: '/api/signals',
    topStocks: '/api/top-stocks',
    signalScores: '/api/signal-scores',
    entries: '/api/entries',
    companies: '/api/companies',
    files: '/api/files',
    alerts: '/api/notifications',
    health: '/api/health',
    fileIssues: '/api/file-issues'
};

// Pagination state for each table
const paginationState = {
    entries: { page: 1, per_page: 50, total: 0, total_pages: 0 },
    companies: { page: 1, per_page: 50, total: 0, total_pages: 0 },
    topStocks: { page: 1, per_page: 50, total: 0, total_pages: 0 },
    signalScores: { page: 1, per_page: 50, total: 0, total_pages: 0 },
    files: { page: 1, per_page: 50, total: 0, total_pages: 0 },
    fileIssues: { page: 1, per_page: 50, total: 0, total_pages: 0 }
};

// Search state for each table
const searchState = {
    entries: '',
    companies: '',
    topStocks: '',
    signalScores: '',
    files: '',
    fileIssues: ''
};

// Pagination helpers
function updatePaginationState(table, state) {
    paginationState[table] = state;
    renderPaginationControls(table);
}

function renderPaginationControls(table) {
    const state = paginationState[table];
    const pageInfo = document.getElementById(`${table}PageInfo`);
    const prevBtn = document.getElementById(`${table}PrevBtn`);
    const nextBtn = document.getElementById(`${table}NextBtn`);
    const pageNumbers = document.getElementById(`${table}PageNumbers`);
    const perPageSelect = document.getElementById(`${table}PerPage`);
    
    if (!pageInfo) return; // Skip if pagination controls don't exist for this table
    
    // Update page info
    pageInfo.textContent = `Page ${state.page} of ${state.total_pages || 1} (${state.total} total)`;
    
    // Update buttons
    prevBtn.disabled = state.page <= 1;
    nextBtn.disabled = state.page >= state.total_pages;
    
    // Update per-page selector
    if (perPageSelect) {
        perPageSelect.value = state.per_page;
    }
    
    // Generate page numbers (show max 5 pages)
    if (pageNumbers && state.total_pages > 1) {
        let start = Math.max(1, state.page - 2);
        let end = Math.min(state.total_pages, start + 4);
        if (end - start < 4) {
            start = Math.max(1, end - 4);
        }
        
        let html = '';
        for (let i = start; i <= end; i++) {
            html += `<span class="page-number ${i === state.page ? 'active' : ''}" data-page="${i}" data-table="${table}">${i}</span>`;
        }
        pageNumbers.innerHTML = html;
    }
}

// Tab navigation
document.addEventListener('DOMContentLoaded', () => {
    // Tab switching
    document.querySelectorAll('.tab-btn').forEach(btn => {
        btn.addEventListener('click', () => {
            document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
            document.querySelectorAll('.tab-pane').forEach(p => p.classList.remove('active'));
            btn.classList.add('active');
            document.getElementById('tab-' + btn.dataset.tab).classList.add('active');
        });
    });

    // Pagination button event listeners
    setupPaginationListeners();

    // Search input event listeners
    setupSearchListeners();

    updateAll();
    setInterval(updateAll, UPDATE_INTERVAL);
});

function setupPaginationListeners() {
    // Previous/Next buttons
    document.querySelectorAll('.pagination-btn').forEach(btn => {
        btn.addEventListener('click', async (e) => {
            const btnId = e.target.id;
            let tableKey = null;
            let direction = null;
            
            if (btnId.endsWith('PrevBtn')) {
                tableKey = btnId.replace('PrevBtn', '');
                direction = 'prev';
            } else if (btnId.endsWith('NextBtn')) {
                tableKey = btnId.replace('NextBtn', '');
                direction = 'next';
            }
            
            if (tableKey && direction) {
                const state = paginationState[tableKey];
                if (direction === 'prev' && state.page > 1) {
                    state.page--;
                } else if (direction === 'next' && state.page < state.total_pages) {
                    state.page++;
                }
                await updateTableData(tableKey);
            }
        });
    });
    
    // Per-page selector
    document.querySelectorAll('.page-size-select').forEach(select => {
        select.addEventListener('change', async (e) => {
            const selectId = e.target.id;
            const tableKey = selectId.replace('PerPage', '');
            const newPerPage = parseInt(e.target.value);
            
            if (paginationState[tableKey]) {
                paginationState[tableKey].per_page = newPerPage;
                paginationState[tableKey].page = 1; // Reset to page 1
                await updateTableData(tableKey);
            }
        });
    });
    
    // Page number links
    document.addEventListener('click', async (e) => {
        if (e.target.classList.contains('page-number')) {
            const page = parseInt(e.target.dataset.page);
            const table = e.target.dataset.table;
            if (paginationState[table]) {
                paginationState[table].page = page;
                await updateTableData(table);
            }
        }
    });
}

// Search input debounce timer
let searchDebounceTimers = {};

function setupSearchListeners() {
    const tables = ['entries', 'companies', 'topStocks', 'signalScores', 'files', 'fileIssues'];
    tables.forEach(tableKey => {
        const input = document.getElementById(`${tableKey}Search`);
        const clearBtn = document.getElementById(`${tableKey}SearchClear`);
        if (!input) return;

        input.addEventListener('input', () => {
            const val = input.value.trim();
            searchState[tableKey] = val;
            input.classList.toggle('has-value', val.length > 0);
            if (clearBtn) clearBtn.classList.toggle('visible', val.length > 0);

            // Debounce: wait 350ms after user stops typing
            clearTimeout(searchDebounceTimers[tableKey]);
            searchDebounceTimers[tableKey] = setTimeout(() => {
                paginationState[tableKey].page = 1; // reset to page 1 on new search
                updateTableData(tableKey);
            }, 350);
        });

        if (clearBtn) {
            clearBtn.addEventListener('click', () => {
                input.value = '';
                searchState[tableKey] = '';
                input.classList.remove('has-value');
                clearBtn.classList.remove('visible');
                paginationState[tableKey].page = 1;
                updateTableData(tableKey);
                input.focus();
            });
        }
    });
}

async function updateTableData(table) {
    try {
        const state = paginationState[table];
        const search = searchState[table] || '';
        const searchParam = search ? `&search=${encodeURIComponent(search)}` : '';
        const url = `${API[table]}?page=${state.page}&per_page=${state.per_page}${searchParam}`;
        const response = await fetch(url);
        const data = await response.json();
        
        // Handle both old array format and new paginated format
        if (Array.isArray(data)) {
            // Old format, convert to new format
            data = { data: data, total: data.length, page: 1, per_page: data.length, total_pages: 1 };
        }
        
        updatePaginationState(table, {
            page: data.page || 1,
            per_page: data.per_page || 50,
            total: data.total || 0,
            total_pages: data.total_pages || 1
        });
        
        // Update table content based on table type
        if (table === 'entries') {
            updateEntriesTable(data.data || []);
        } else if (table === 'companies') {
            updateCompaniesTable(data.data || []);
        } else if (table === 'topStocks') {
            updateTopStocksTable(data.data || []);
        } else if (table === 'signalScores') {
            updateSignalScoresTable(data.data || []);
        } else if (table === 'files') {
            updateFilesTable(data.data || []);
        } else if (table === 'fileIssues') {
            updateFileIssuesTable(data.data || []);
        }
    } catch (error) {
        console.error(`Error updating ${table}:`, error);
    }
}

async function updateAll() {
    try {
        await Promise.all([
            updateHealth(),
            updateStats(),
            updateTableData('entries'),
            updateTableData('companies'),
            updateTableData('topStocks'),
            updateTableData('signalScores'),
            updateTableData('files'),
            updateTableData('fileIssues'),
            updateAlerts()
        ]);
        updateLastUpdate();
    } catch (error) {
        console.error('Update error:', error);
    }
}

async function updateHealth() {
    try {
        const response = await fetch(API.health);
        const data = await response.json();
        const statusLight = document.getElementById('statusLight');
        const statusText = document.getElementById('statusText');
        if (data.status === 'healthy' && data.database) {
            statusLight.style.background = '#10b981';
            statusText.textContent = 'Connected';
        } else {
            statusLight.style.background = '#ef4444';
            statusText.textContent = 'Disconnected';
        }
    } catch (error) {
        document.getElementById('statusLight').style.background = '#ef4444';
        document.getElementById('statusText').textContent = 'Error';
    }
}

async function updateStats() {
    try {
        const response = await fetch(API.stats);
        const stats = await response.json();
        document.getElementById('totalEntries').textContent = stats.total_entries.toLocaleString();
        document.getElementById('totalCompanies').textContent = stats.total_companies.toLocaleString();
        document.getElementById('totalFiles').textContent = stats.total_files.toLocaleString();
        document.getElementById('entriesWithSymbols').textContent = stats.entries_with_symbols.toLocaleString();
    } catch (error) {
        console.error('Stats error:', error);
    }
}

// Track which detail rows are expanded so auto-refresh preserves them
const expandedDetails = new Set();

function updateEntriesTable(entries) {
    const tbody = document.getElementById('entriesTableBody');
    if (!entries || entries.length === 0) {
        tbody.innerHTML = '<tr><td colspan="8" class="loading">No data snapshots yet</td></tr>';
        return;
    }
    tbody.innerHTML = entries.map(e => {
        const hasDetail = e.title || e.link || e.description;
        const detailId = 'detail-' + e.id;
        const isOpen = expandedDetails.has(detailId);
        const descShort = e.description ? (e.description.length > 30 ? e.description.substring(0, 30) + '...' : e.description) : '';
        return `
        <tr class="entry-row ${hasDetail ? 'expandable' : ''}" data-detail="${detailId}" onclick="toggleDetail('${detailId}')">
            <td class="expand-icon">${hasDetail ? (isOpen ? '&#9660;' : '&#9654;') : ''}</td>
            <td><span class="symbol-cell">${escapeHtml(e.symbol)}</span></td>
            <td class="title-cell">${escapeHtml(e.title || e.company)}</td>
            <td>${filingBadge(e.filing_category || 'N/A', e.filing_score || 0)}</td>
            <td>${sourceBadge(e.source)}</td>
            <td><small>${escapeHtml(e.source_file || '')}</small></td>
            <td class="date-cell">${formatDate(e.pub_date || e.fetch_time)}</td>
            <td class="date-cell">${formatDate(e.created_at)}</td>
        </tr>
        ${hasDetail ? `<tr class="detail-row" id="${detailId}" style="display:${isOpen ? 'table-row' : 'none'}">
            <td colspan="8">
                <div class="entry-detail">
                    <div class="detail-field"><span class="detail-label">Symbol:</span> ${escapeHtml(e.symbol)}</div>
                    <div class="detail-field"><span class="detail-label">Company:</span> ${escapeHtml(e.company || e.title)}</div>
                    <div class="detail-field"><span class="detail-label">Filing Type:</span> ${filingBadge(e.filing_category || 'N/A', e.filing_score || 0)} <small>(value score: ${e.filing_score || 0}/100)</small></div>
                    <div class="detail-field"><span class="detail-label">Source:</span> ${sourceBadge(e.source)}${e.source_file ? ` &mdash; <code>${escapeHtml(e.source_file)}</code>` : ''}</div>
                    ${e.title ? `<div class="detail-field"><span class="detail-label">Title:</span> ${escapeHtml(e.title)}</div>` : ''}
                    ${e.description ? `<div class="detail-field"><span class="detail-label">Description:</span> ${escapeHtml(e.description)}</div>` : ''}
                    ${e.link ? `<div class="detail-field"><span class="detail-label">Link:</span> <a href="${escapeHtml(e.link)}" target="_blank" rel="noopener noreferrer">${escapeHtml(e.link)}</a></div>` : ''}
                    ${e.corporate_action ? `<div class="detail-field"><span class="detail-label">Corporate Action:</span> ${escapeHtml(e.corporate_action)}</div>` : ''}
                    <div class="detail-field"><span class="detail-label">Pub Date:</span> ${formatDate(e.pub_date || e.fetch_time)}</div>
                    <div class="detail-field"><span class="detail-label">Created:</span> ${formatDate(e.created_at)}</div>
                </div>
            </td>
        </tr>` : ''}`;
    }).join('');
}

function toggleDetail(id) {
    const row = document.getElementById(id);
    if (!row) return;
    const isOpen = expandedDetails.has(id);
    if (isOpen) {
        row.style.display = 'none';
        expandedDetails.delete(id);
    } else {
        row.style.display = 'table-row';
        expandedDetails.add(id);
    }
    // Toggle arrow icon
    const parentRow = row.previousElementSibling;
    if (parentRow) {
        const icon = parentRow.querySelector('.expand-icon');
        if (icon) icon.innerHTML = expandedDetails.has(id) ? '&#9660;' : '&#9654;';
    }
}

function updateCompaniesTable(companies) {
    const tbody = document.getElementById('companiesTableBody');
    if (!companies || companies.length === 0) {
        tbody.innerHTML = '<tr><td colspan="7" class="loading">No companies tracked yet</td></tr>';
        return;
    }
    tbody.innerHTML = companies.map(c => `
        <tr>
            <td><span class="symbol-cell">${escapeHtml(c.symbol)}</span></td>
            <td>${escapeHtml(c.name)}</td>
            <td>${escapeHtml(c.sector)}</td>
            <td>${sourceBadge(c.exchange)}</td>
            <td><code style="font-size:0.82em">${escapeHtml(c.isin)}</code></td>
            <td>${c.bse_code || '-'}</td>
            <td class="count-cell">${c.entry_count}</td>
        </tr>
    `).join('');
}

// Track expanded top-stock rows
const expandedStocks = new Set();
const stockEntriesCache = {};
let stocksData = {};  // store rating details per symbol

function updateTopStocksTable(stocks) {
    const tbody = document.getElementById('topStocksTableBody');
    if (!stocks || stocks.length === 0) {
        tbody.innerHTML = '<tr><td colspan="9" class="loading">No data</td></tr>';
        return;
    }
    // Store stock metadata for rating breakdowns
    stocks.forEach(s => { stocksData[s.symbol] = s; });
    tbody.innerHTML = stocks.map((s, i) => {
        const detailId = 'stock-' + s.symbol;
        const isOpen = expandedStocks.has(detailId);
        const cached = stockEntriesCache[s.symbol];
        return `
        <tr class="entry-row expandable" onclick="toggleStockDetail('${escapeHtml(s.symbol)}')">
            <td class="expand-icon">${isOpen ? '&#9660;' : '&#9654;'}</td>
            <td>${i + 1}</td>
            <td><span class="symbol-cell">${escapeHtml(s.symbol)}</span></td>
            <td>${escapeHtml(s.name || '')}</td>
            <td class="rating-cell">${ratingBadge(s.rating_score || 0, s.rating_label || 'N/A')}</td>
            <td class="count-cell">${s.count} <small>(${s.high_value_count || 0} hi)</small></td>
            <td>${sourceBadge(s.source)}</td>
            <td>${escapeHtml(s.top_category || '-')}</td>
            <td>${escapeHtml(s.activity_level || '-')}</td>
        </tr>
        <tr class="detail-row" id="stock-${escapeHtml(s.symbol)}" style="display:${isOpen ? 'table-row' : 'none'}">
            <td colspan="9">
                <div class="entry-detail stock-entries" id="stock-entries-${escapeHtml(s.symbol)}">
                    ${isOpen && cached ? cached : '<div class="loading">Loading entries...</div>'}
                </div>
            </td>
        </tr>`;
    }).join('');
    // Re-load entries for any expanded stocks
    for (const key of expandedStocks) {
        const sym = key.replace('stock-', '');
        if (!stockEntriesCache[sym]) loadStockEntries(sym);
    }
}

async function toggleStockDetail(symbol) {
    const detailId = 'stock-' + symbol;
    const row = document.getElementById(detailId);
    if (!row) return;
    const isOpen = expandedStocks.has(detailId);
    if (isOpen) {
        row.style.display = 'none';
        expandedStocks.delete(detailId);
    } else {
        row.style.display = 'table-row';
        expandedStocks.add(detailId);
        await loadStockEntries(symbol);
    }
    const parentRow = row.previousElementSibling;
    if (parentRow) {
        const icon = parentRow.querySelector('.expand-icon');
        if (icon) icon.innerHTML = expandedStocks.has(detailId) ? '&#9660;' : '&#9654;';
    }
}

async function loadStockEntries(symbol) {
    const container = document.getElementById('stock-entries-' + symbol);
    if (!container) return;
    try {
        const response = await fetch('/api/entries/' + encodeURIComponent(symbol));
        const entries = await response.json();
        if (!entries || entries.length === 0) {
            const html = '<div class="loading">No entries found</div>';
            container.innerHTML = html;
            stockEntriesCache[symbol] = html;
            return;
        }
        // Rating breakdown
        const s = stocksData[symbol] || {};
        const breakdown = s.category_breakdown || {};
        const catPills = Object.entries(breakdown).map(([cat, cnt]) => 
            `<span class="filing-badge filing-medium">${escapeHtml(cat)}: ${cnt}</span>`
        ).join(' ');
        const topScores = (s.top_scores || []).map(v => v).join(', ');

        const breakdownHtml = s.rating_score != null ? `
        <div class="rating-breakdown">
            <div class="rb-title">Rating Breakdown for <b>${escapeHtml(symbol)}</b>: ${ratingBadge(s.rating_score, s.rating_label)}</div>
            <div class="rb-formula">
                <span class="rb-item">Weighted Avg (top scores × time decay): <b>${s.weighted_avg}</b></span>
                <span class="rb-item">+ Diversity Bonus: <b>${s.diversity_bonus}</b></span>
                <span class="rb-item">+ Volume Bonus (recent only): <b>${s.volume_bonus}</b></span>
                <span class="rb-item">= Final: <b>${s.rating_score}</b> (cap 100)</span>
            </div>
            <div class="rb-detail">Top effective scores: [${topScores}] &nbsp;|&nbsp; Categories: ${catPills}</div>
            <div class="rb-detail" style="font-size:0.85em;color:#94a3b8;margin-top:2px">Scores decay by age: &lt;3mo=100%, 3-6mo=75%, 6-12mo=50%, 1-2yr=25%, &gt;2yr=5%</div>
        </div>` : '';

        const html = breakdownHtml + `<table class="data-table sub-table">
            <thead><tr>
                <th>Category</th><th>Source</th><th>File</th><th>Title</th><th>Description</th><th>Link</th><th>Pub Date</th>
            </tr></thead>
            <tbody>${entries.map(e => `<tr>
                <td>${filingBadge(e.filing_category, e.filing_score)}</td>
                <td>${sourceBadge(e.source)}</td>
                <td><small>${escapeHtml(e.source_file || '')}</small></td>
                <td>${escapeHtml(e.title)}</td>
                <td class="desc-cell" title="${escapeHtml(e.description)}">${escapeHtml(e.description)}</td>
                <td>${e.link ? `<a href="${escapeHtml(e.link)}" target="_blank" rel="noopener noreferrer">View Filing</a>` : '-'}</td>
                <td class="date-cell">${formatDate(e.pub_date || e.fetch_time)}</td>
            </tr>`).join('')}</tbody></table>`;
        container.innerHTML = html;
        stockEntriesCache[symbol] = html;
    } catch (error) {
        container.innerHTML = '<div class="loading">Error loading entries</div>';
    }
}

function updateFilesTable(files) {
    const tbody = document.getElementById('filesTableBody');
    if (!files || files.length === 0) {
        tbody.innerHTML = '<tr><td colspan="3" class="loading">No files processed yet</td></tr>';
        return;
    }
    tbody.innerHTML = files.map(f => `
        <tr>
            <td class="file-cell">${escapeHtml(f.file)}</td>
            <td><span class="status-badge ${f.status.toLowerCase()}">${escapeHtml(f.status)}</span></td>
            <td class="date-cell">${formatDate(f.last_modified)}</td>
        </tr>
    `).join('');
}

function updateSignalScoresTable(stocks) {
    const tbody = document.getElementById('signalScoresTableBody');
    if (!stocks || stocks.length === 0) {
        tbody.innerHTML = '<tr><td colspan="8" class="loading">No signal scores available yet</td></tr>';
        return;
    }

    // Remember which symbols are currently expanded so we can restore after re-render
    const expandedSymbols = new Set();
    tbody.querySelectorAll('.signal-detail-row.signal-detail-open').forEach(row => {
        expandedSymbols.add(row.dataset.symbol);
    });

    let rows = '';
    stocks.forEach((s, i) => {
        const errorCount = (s.errors || []).filter(e => e.severity === 'error').length;
        const warnCount = (s.errors || []).filter(e => e.severity === 'warning').length;
        const issueHtml = errorCount > 0
            ? `<span class="signal-issue signal-issue-error" title="${escapeHtml((s.errors||[]).filter(e=>e.severity==='error').map(e=>e.component+': '+e.reason).join('; '))}">${errorCount} err</span>`
            : warnCount > 0
                ? `<span class="signal-issue signal-issue-warn" title="${escapeHtml((s.errors||[]).filter(e=>e.severity==='warning').map(e=>e.component+': '+e.reason).join('; '))}">${warnCount} warn</span>`
                : '<span class="signal-issue signal-issue-ok">OK</span>';
        const adj = s.historical_adj || 0;
        const adjHtml = adj === 0 ? '<span style="color:#9ca3af">0</span>'
            : adj > 0 ? `<span style="color:#10b981;font-weight:600">+${adj.toFixed(1)}</span>`
            : `<span style="color:#ef4444;font-weight:600">${adj.toFixed(1)}</span>`;
        const rowId = `sr_${i}`;
        rows += `<tr class="signal-row" data-row="${rowId}" title="Click to expand business reasons">
            <td class="count-cell">${i + 1} <span class="expand-arrow">▶</span></td>
            <td class="symbol-cell">${escapeHtml(s.symbol)}</td>
            <td>${escapeHtml(s.name)}</td>
            <td class="rating-cell">${signalScoreBadge(s.total_score)}</td>
            <td class="rating-cell">${signalTypeBadge(s.signal_type)}</td>
            <td>${componentBars(s)}</td>
            <td class="rating-cell">${adjHtml}</td>
            <td class="rating-cell">${issueHtml}</td>
        </tr>
        <tr class="signal-detail-row" id="detail_${rowId}" data-symbol="${escapeHtml(s.symbol)}">
            <td colspan="8">${renderSignalReasons(s)}</td>
        </tr>`;
    });
    tbody.innerHTML = rows;

    // Restore previously expanded rows
    if (expandedSymbols.size > 0) {
        tbody.querySelectorAll('.signal-detail-row').forEach(detailRow => {
            if (expandedSymbols.has(detailRow.dataset.symbol)) {
                detailRow.classList.add('signal-detail-open');
                const mainRow = detailRow.previousElementSibling;
                if (mainRow) {
                    mainRow.classList.add('signal-row-expanded');
                    const arrow = mainRow.querySelector('.expand-arrow');
                    if (arrow) arrow.textContent = '▼';
                }
            }
        });
    }

    // Attach click handlers
    tbody.querySelectorAll('.signal-row').forEach(row => {
        row.addEventListener('click', () => {
            const detailRow = document.getElementById('detail_' + row.dataset.row);
            if (!detailRow) return;
            const expanded = detailRow.classList.toggle('signal-detail-open');
            row.classList.toggle('signal-row-expanded', expanded);
            const arrow = row.querySelector('.expand-arrow');
            if (arrow) arrow.textContent = expanded ? '▼' : '▶';
        });
    });
}

function renderSignalReasons(s) {
    const r = s.reasons || {};
    const comps = [
        { key: 'insider',    label: 'Insider Trading',   color: '#6366f1', score: s.insider },
        { key: 'financial',  label: 'Financial Metrics', color: '#10b981', score: s.financial },
        { key: 'fii',        label: 'FII Activity',      color: '#f59e0b', score: s.fii },
        { key: 'governance', label: 'Governance',        color: '#8b5cf6', score: s.governance },
        { key: 'filing',     label: 'Filings',           color: '#3b82f6', score: s.filing },
        { key: 'historical', label: 'Historical Trend',  color: '#6b7280', score: null },
    ];
    const cards = comps.map(c => {
        const text = r[c.key] || 'No data available';
        const scoreHtml = c.score !== null
            ? `<span class="reason-score" style="background:${c.color}22;color:${c.color}">${Math.round(c.score)}/100</span>`
            : '';
        // Split on "; " so each sentence is a bullet
        const bullets = text.split('; ').map(t => `<li>${escapeHtml(t)}</li>`).join('');
        return `<div class="signal-reason-card">
            <div class="reason-header">
                <span class="reason-label" style="color:${c.color}">${c.label}</span>
                ${scoreHtml}
            </div>
            <ul class="reason-list">${bullets}</ul>
        </div>`;
    }).join('');
    return `<div class="signal-reasons-panel"><div class="signal-reasons-grid">${cards}</div></div>`;
}


function updateFileIssuesTable(issues) {
    const tbody = document.getElementById('fileIssuesTableBody');
    if (!issues || issues.length === 0) {
        tbody.innerHTML = '<tr><td colspan="6" class="loading">No file issues found</td></tr>';
        return;
    }
    tbody.innerHTML = issues.map(issue => `
        <tr>
            <td class="date-cell">${escapeHtml(issue.timestamp)}</td>
            <td><a href="${escapeHtml(issue.url)}" target="_blank">${escapeHtml(issue.url)}</a></td>
            <td>${escapeHtml(issue.file_type)}</td>
            <td>${escapeHtml(issue.issue_type)}</td>
            <td>${escapeHtml(issue.message)}</td>
            <td>${escapeHtml(issue.sample)}</td>
        </tr>
    `).join('');
}

function signalScoreBadge(score) {
    let cls = 'signal-score-low';
    if (score >= 80) cls = 'signal-score-very-high';
    else if (score >= 60) cls = 'signal-score-high';
    else if (score >= 40) cls = 'signal-score-medium';
    return `<span class="signal-score-badge ${cls}">${Math.round(score)}</span>`;
}

function signalTypeBadge(type) {
    const map = {
        'BUY_STRONG': { cls: 'signal-buy-strong', label: 'STRONG BUY' },
        'BUY': { cls: 'signal-buy', label: 'BUY' },
        'HOLD': { cls: 'signal-hold', label: 'HOLD' },
        'WATCH': { cls: 'signal-watch', label: 'WATCH' },
        'SELL': { cls: 'signal-sell', label: 'SELL' },
        'ERROR': { cls: 'signal-error', label: 'ERROR' },
    };
    const m = map[type] || { cls: 'signal-hold', label: type };
    return `<span class="signal-type-badge ${m.cls}">${m.label}</span>`;
}

function componentBars(s) {
    const comps = [
        { key: 'insider', label: 'INS', color: '#6366f1' },
        { key: 'financial', label: 'FIN', color: '#10b981' },
        { key: 'fii', label: 'FII', color: '#f59e0b' },
        { key: 'governance', label: 'GOV', color: '#8b5cf6' },
        { key: 'filing', label: 'FIL', color: '#3b82f6' },
    ];
    const wt = s.weights || {};
    return `<div class="component-bars">${comps.map(c => {
        const raw = s[c.key] || 0;
        const weight = wt[c.key] || 0;
        const pct = Math.min(100, Math.max(0, raw));
        const hasError = (s.errors||[]).some(e => e.component === c.key && e.severity === 'error');
        const barCls = hasError ? 'comp-bar-error' : '';
        return `<div class="comp-bar-row" title="${c.label}: raw=${raw.toFixed(1)}, weight=${weight}">
            <span class="comp-bar-label">${c.label}</span>
            <div class="comp-bar-track">
                <div class="comp-bar-fill ${barCls}" style="width:${pct}%;background:${c.color}"></div>
            </div>
            <span class="comp-bar-val">${Math.round(raw)}</span>
        </div>`;
    }).join('')}</div>`;
}

function updateLastUpdate() {
    document.getElementById('lastUpdate').textContent = new Date().toLocaleTimeString();
}

async function updateAlerts() {
    try {
        const response = await fetch(API.alerts + '?limit=100');
        const data = await response.json();
        const container = document.getElementById('alertsContainer');
        if (!data.notifications || data.notifications.length === 0) {
            container.innerHTML = '<div class="loading">No notifications yet</div>';
            return;
        }
        container.innerHTML = data.notifications.map(n => {
            const typeIcon = {success:'✓', error:'✕', warning:'⚠', info:'ℹ', signal:'📈', issue:'🔴'}[n.type] || '●';
            const typeClass = n.type || 'info';
            return `<div class="notif-history-item notif-type-${escapeHtml(typeClass)}">
                <span class="notif-history-icon">${typeIcon}</span>
                <div class="notif-history-body">
                    <span class="notif-history-title">${escapeHtml(n.title)}</span>
                    <span class="notif-history-msg">${escapeHtml(n.message)}</span>
                </div>
                <span class="notif-history-time">${escapeHtml(n.time)}</span>
            </div>`;
        }).join('');
    } catch (error) {
        console.error('Notifications error:', error);
    }
}

// Wire clear button for Alerts tab
document.addEventListener('DOMContentLoaded', () => {
    const clearBtn = document.getElementById('clearNotifHistoryBtn');
    if (clearBtn) {
        clearBtn.addEventListener('click', async () => {
            if (!confirm('Clear all notification history?')) return;
            try {
                await fetch('/api/notifications', { method: 'DELETE' });
                updateAlerts();
            } catch (e) { console.error('Clear error:', e); }
        });
    }
});

function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text || '';
    return div.innerHTML;
}

function formatDate(dateStr) {
    if (!dateStr) return '-';
    try {
        // Server sends 'DD-Mon-YYYY HH:MM:SS IST' — parse manually to avoid browser timezone shifts
        const m = dateStr.match(/(\d{2})-(\w{3})-(\d{4}) (\d{2}):(\d{2})/);
        if (m) return `${m[1]}-${m[2]}-${m[3]} ${m[4]}:${m[5]}`;
        const d = new Date(dateStr);
        if (isNaN(d.getTime())) return dateStr.substring(0, 16);
        return d.toLocaleDateString() + ' ' + d.toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'});
    } catch (e) {
        return dateStr;
    }
}

console.log('Dashboard initialized - updating every 10 seconds');

// Rating badge helper
function ratingBadge(score, label) {
    let cls = 'rating-low';
    if (score >= 80) cls = 'rating-very-high';
    else if (score >= 60) cls = 'rating-high';
    else if (score >= 40) cls = 'rating-medium';
    const short = {'Very High':'VHigh','High':'High','Medium':'Med','Low':'Low','Very Low':'VLow'};
    return `<span class="rating-badge ${cls}">${Math.round(score)} ${short[label] || label}</span>`;
}

// Filing category badge helper
function filingBadge(category, score) {
    let cls = 'filing-low';
    if (score >= 80) cls = 'filing-very-high';
    else if (score >= 60) cls = 'filing-high';
    else if (score >= 40) cls = 'filing-medium';
    return `<span class="filing-badge ${cls}">${escapeHtml(category)}</span>`;
}

function sourceBadge(source) {
    const s = (source || 'RSS').toUpperCase();
    const nseBadge = '<span class="filing-badge" style="background:rgba(56,189,248,0.15);color:#38bdf8;font-size:0.78rem">NSE</span>';
    const bseBadge = '<span class="filing-badge" style="background:rgba(251,146,60,0.15);color:#fb923c;font-size:0.78rem">BSE</span>';
    if (s === 'NSE') return nseBadge;
    if (s === 'BSE') return bseBadge;
    if (s === 'NSE,BSE' || s === 'BSE,NSE') return nseBadge + ' ' + bseBadge;
    return `<span class="filing-badge" style="font-size:0.78rem">${escapeHtml(s)}</span>`;
}
