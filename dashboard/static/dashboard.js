// Stock Analyzer Dashboard JavaScript

// Map from HTML data-tab value → JS table key used in updateTableData()
const TAB_TO_TABLE = {
    'entries':        'entries',
    'companies':      'companies',
    'top-stocks':     'topStocks',
    'recent-movers':  'recentMovers',
    'active-signals': null,  // handled separately by loadActiveSignals()
    'signal-scores':  'signalScores',
    'actions':        'actions',
    'files':          'files',
    'file-issues':    'fileIssues',
    'alerts':         null,  // handled separately by updateAlerts()
    'jobs':           null,  // handled separately by loadJobStatus()
};

let activeTab = 'entries';  // matches the default active tab-btn in HTML
const DASHBOARD_VIEW_STATE_KEY = 'stockAnalyzer.dashboard.viewState.v1';

const API = {
    stats: '/api/stats',
    signals: '/api/signals',
    topStocks: '/api/top-stocks',
    recentMovers: '/api/top-stocks',
    signalScores: '/api/signal-scores',
    entries: '/api/entries',
    companies: '/api/companies',
    files: '/api/files',
    alerts: '/api/notifications',
    health: '/api/health',
    fileIssues: '/api/file-issues',
    actionFeed: '/api/action-feed',
    dividendCalendar: '/api/dividend-calendar',
    sectorSummary: '/api/sector-summary',
    jobStatus: '/api/job-status',
    triggerJob: '/api/trigger',
};

// Pagination state for each table
const paginationState = {
    entries: { page: 1, per_page: 50, total: 0, total_pages: 0 },
    companies: { page: 1, per_page: 50, total: 0, total_pages: 0 },
    topStocks: { page: 1, per_page: 50, total: 0, total_pages: 0 },
    recentMovers: { page: 1, per_page: 50, total: 0, total_pages: 0 },
    signalScores: { page: 1, per_page: 50, total: 0, total_pages: 0 },
    files: { page: 1, per_page: 50, total: 0, total_pages: 0 },
    fileIssues: { page: 1, per_page: 50, total: 0, total_pages: 0 },
    actions: { page: 1, per_page: 50, total: 0, total_pages: 0 }
};

// Search state for each table
const searchState = {
    entries: '',
    companies: '',
    topStocks: '',
    recentMovers: '',
    signalScores: '',
    files: '',
    fileIssues: '',
    actions: ''
};

// Action feed state
const actionFeedState = { days: 7, category: '' };

// Recent Movers: user-selected days filter (default 7)
let recentMoversDays = 7;

function persistDashboardViewState() {
    try {
        const pageState = {};
        Object.keys(paginationState).forEach((tableKey) => {
            pageState[tableKey] = {
                page: paginationState[tableKey].page,
                per_page: paginationState[tableKey].per_page
            };
        });

        localStorage.setItem(DASHBOARD_VIEW_STATE_KEY, JSON.stringify({
            activeTab,
            recentMoversDays,
            pagination: pageState
        }));
    } catch (e) {
        // Ignore storage failures (private mode / blocked storage).
    }
}

function restoreDashboardViewState() {
    try {
        const raw = localStorage.getItem(DASHBOARD_VIEW_STATE_KEY);
        if (!raw) return;

        const saved = JSON.parse(raw);
        if (saved && typeof saved === 'object') {
            if (saved.pagination && typeof saved.pagination === 'object') {
                Object.keys(saved.pagination).forEach((tableKey) => {
                    if (!paginationState[tableKey]) return;
                    const state = saved.pagination[tableKey] || {};
                    const page = parseInt(state.page, 10);
                    const perPage = parseInt(state.per_page, 10);
                    if (!Number.isNaN(page) && page > 0) paginationState[tableKey].page = page;
                    if (!Number.isNaN(perPage) && perPage > 0) paginationState[tableKey].per_page = perPage;
                });
            }

            const days = parseInt(saved.recentMoversDays, 10);
            if (!Number.isNaN(days) && days > 0) recentMoversDays = days;

            if (saved.activeTab && document.querySelector(`.tab-btn[data-tab="${saved.activeTab}"]`) && document.getElementById('tab-' + saved.activeTab)) {
                activeTab = saved.activeTab;
            }
        }
    } catch (e) {
        // Ignore malformed/legacy state payload.
    }
}

function setActiveTab(tabName) {
    const btn = document.querySelector(`.tab-btn[data-tab="${tabName}"]`);
    const pane = document.getElementById('tab-' + tabName);
    if (!btn || !pane) return;

    document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
    document.querySelectorAll('.tab-pane').forEach(p => p.classList.remove('active'));
    btn.classList.add('active');
    pane.classList.add('active');
    activeTab = tabName;
}

function refreshActiveTabData() {
    const tableKey = TAB_TO_TABLE[activeTab];
    if (tableKey) updateTableData(tableKey);
    else if (activeTab === 'alerts') updateAlerts();
    else if (activeTab === 'jobs') loadJobStatus();
    else if (activeTab === 'active-signals') loadActiveSignals();
}

// Pagination helpers
function updatePaginationState(table, state) {
    paginationState[table] = state;
    renderPaginationControls(table);
    persistDashboardViewState();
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
    restoreDashboardViewState();
    setActiveTab(activeTab);

    // Tab switching — track active tab and load its data on switch
    document.querySelectorAll('.tab-btn').forEach(btn => {
        btn.addEventListener('click', () => {
            setActiveTab(btn.dataset.tab);
            persistDashboardViewState();
            // Immediately load data for newly selected tab
            refreshActiveTabData();
        });
    });

    // Pagination button event listeners
    setupPaginationListeners();

    // Search input event listeners
    setupSearchListeners();

    // Recent Movers — days input
    const rmDaysInput = document.getElementById('recentMoversDaysInput');
    if (rmDaysInput) {
        rmDaysInput.value = recentMoversDays;
        rmDaysInput.addEventListener('change', () => {
            const val = parseInt(rmDaysInput.value, 10);
            recentMoversDays = (val > 0) ? val : 7;
            rmDaysInput.value = recentMoversDays;
            paginationState.recentMovers.page = 1;
            persistDashboardViewState();
            updateTableData('recentMovers');
        });
    }

    updateAll();

    // Per-tab refresh buttons
    document.querySelectorAll('.tab-refresh-btn').forEach(btn => {
        btn.addEventListener('click', () => {
            refreshActiveTabData();
            updateHealth();
            updateStats();
        });
    });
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
                persistDashboardViewState();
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
                persistDashboardViewState();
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
                persistDashboardViewState();
                await updateTableData(table);
            }
        }
    });
}

// Search input debounce timer
let searchDebounceTimers = {};

// Debounce delay by table — expensive endpoints (signal scores, top stocks,
// actions) get a longer delay so rapid typing doesn't fire many API calls.
const SEARCH_DEBOUNCE_MS = {
    topStocks:    800,
    recentMovers: 800,
    signalScores: 800,
    actions:      700,
    entries:      450,
    companies:    450,
    files:        450,
    fileIssues:   450,
};

// Minimum characters before triggering a search API call.
// (Clear/empty always fires immediately.)
const SEARCH_MIN_CHARS = {
    topStocks:    2,
    recentMovers: 2,
    signalScores: 2,
    actions:      2,
    entries:      1,
    companies:    1,
    files:        1,
    fileIssues:   1,
};

function setupSearchListeners() {
    const tables = ['entries', 'companies', 'topStocks', 'recentMovers', 'signalScores', 'files', 'fileIssues', 'actions'];
    tables.forEach(tableKey => {
        const input = document.getElementById(`${tableKey}Search`);
        const clearBtn = document.getElementById(`${tableKey}SearchClear`);
        if (!input) return;

        input.addEventListener('input', () => {
            const val = input.value.trim();
            searchState[tableKey] = val;
            input.classList.toggle('has-value', val.length > 0);
            if (clearBtn) clearBtn.classList.toggle('visible', val.length > 0);

            clearTimeout(searchDebounceTimers[tableKey]);
            const minChars = SEARCH_MIN_CHARS[tableKey] || 1;
            // Only fire if empty (cleared) OR meets minimum char threshold
            if (val.length > 0 && val.length < minChars) return;
            const delay = SEARCH_DEBOUNCE_MS[tableKey] || 450;
            searchDebounceTimers[tableKey] = setTimeout(() => {
                paginationState[tableKey].page = 1;
                updateTableData(tableKey);
            }, delay);
        });

        if (clearBtn) {
            clearBtn.addEventListener('click', () => {
                input.value = '';
                searchState[tableKey] = '';
                input.classList.remove('has-value');
                clearBtn.classList.remove('visible');
                clearTimeout(searchDebounceTimers[tableKey]);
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

        // Actions table uses its own URL builder
        if (table === 'actions') {
            await updateActionsTable();
            return;
        }

        let extraParams = '';
        if (table === 'recentMovers') {
            extraParams += `&days=${encodeURIComponent(recentMoversDays)}`;
        }
        const url = `${API[table]}?page=${state.page}&per_page=${state.per_page}${searchParam}${extraParams}`;
        const response = await fetch(url);
        let data = await response.json();
        
        // Handle both array format and paginated format
        if (Array.isArray(data)) {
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
        } else if (table === 'recentMovers') {
            updateRecentMoversTable(data.data || []);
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
        // Always refresh lightweight global data
        const always = [
            updateHealth(),
            updateStats(),
            loadDividendCalendar()
        ];

        // Only refresh the active tab's table (skip if user has a search active)
        const activeTableKey = TAB_TO_TABLE[activeTab];
        const tabRefresh = (activeTableKey && !searchState[activeTableKey])
            ? [updateTableData(activeTableKey)]
            : (activeTab === 'alerts' ? [updateAlerts()] : (activeTab === 'jobs' ? [loadJobStatus()] : []));

        await Promise.all([...always, ...tabRefresh]);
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

// ─── Recent Movers tab ────────────────────────────────────────────────────────
const expandedMovers = new Set();
const moversData = {};

function updateRecentMoversTable(stocks) {
    const tbody = document.getElementById('recentMoversTableBody');
    if (!stocks || stocks.length === 0) {
        tbody.innerHTML = '<tr><td colspan="9" class="loading">No data for this period</td></tr>';
        return;
    }
    stocks.forEach(s => { moversData[s.symbol] = s; stocksData[s.symbol] = s; });
    tbody.innerHTML = stocks.map((s, i) => {
        const detailId = 'rmvr-' + s.symbol;
        const isOpen = expandedMovers.has(detailId);
        const cached = stockEntriesCache[s.symbol];
        return `
        <tr class="entry-row expandable" onclick="toggleRecentMoverDetail('${escapeHtml(s.symbol)}')">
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
        <tr class="detail-row" id="rmvr-${escapeHtml(s.symbol)}" style="display:${isOpen ? 'table-row' : 'none'}">
            <td colspan="9">
                <div class="entry-detail stock-entries" id="rmvr-entries-${escapeHtml(s.symbol)}">
                    ${isOpen && cached ? cached : '<div class="loading">Loading entries...</div>'}
                </div>
            </td>
        </tr>`;
    }).join('');
    for (const key of expandedMovers) {
        const sym = key.replace('rmvr-', '');
        if (!stockEntriesCache[sym]) loadRecentMoverEntries(sym);
    }
}

async function toggleRecentMoverDetail(symbol) {
    const detailId = 'rmvr-' + symbol;
    const row = document.getElementById(detailId);
    if (!row) return;
    const isOpen = expandedMovers.has(detailId);
    if (isOpen) {
        row.style.display = 'none';
        expandedMovers.delete(detailId);
    } else {
        row.style.display = 'table-row';
        expandedMovers.add(detailId);
        await loadRecentMoverEntries(symbol);
    }
    const parentRow = row.previousElementSibling;
    if (parentRow) {
        const icon = parentRow.querySelector('.expand-icon');
        if (icon) icon.innerHTML = expandedMovers.has(detailId) ? '&#9660;' : '&#9654;';
    }
}

async function loadRecentMoverEntries(symbol) {
    const container = document.getElementById('rmvr-entries-' + symbol);
    if (!container) return;
    if (stockEntriesCache[symbol]) {
        container.innerHTML = stockEntriesCache[symbol];
        return;
    }
    try {
        const response = await fetch('/api/entries/' + encodeURIComponent(symbol));
        const entries = await response.json();
        if (!entries || entries.length === 0) {
            const html = '<div class="loading">No entries found</div>';
            container.innerHTML = html;
            stockEntriesCache[symbol] = html;
            return;
        }
        const s = moversData[symbol] || {};
        const breakdown = s.category_breakdown || {};
        const catPills = Object.entries(breakdown).map(([cat, cnt]) =>
            `<span class="filing-badge filing-medium">${escapeHtml(cat)}: ${cnt}</span>`
        ).join(' ');
        const topScores = (s.top_scores || []).join(', ');
        const breakdownHtml = s.rating_score != null ? `
        <div class="rating-breakdown">
            <div class="rb-title">Rating Breakdown for <b>${escapeHtml(symbol)}</b>: ${ratingBadge(s.rating_score, s.rating_label)}</div>
            <div class="rb-formula">
                <span class="rb-item">Weighted Avg: <b>${s.weighted_avg}</b></span>
                <span class="rb-item">+ Diversity Bonus: <b>${s.diversity_bonus}</b></span>
                <span class="rb-item">+ Volume Bonus: <b>${s.volume_bonus}</b></span>
                ${s.financial_health_bonus != null && s.financial_health_bonus !== 0 ? `<span class="rb-item">+ Financial Health: <b style="color:${s.financial_health_bonus >= 0 ? '#4ade80' : '#f87171'}">${s.financial_health_bonus >= 0 ? '+' : ''}${s.financial_health_bonus}</b></span>` : ''}
                <span class="rb-item">= Final: <b>${s.rating_score}</b></span>
            </div>
            <div class="rb-detail">Top scores: [${topScores}] &nbsp;|&nbsp; Categories: ${catPills}</div>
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
// ─────────────────────────────────────────────────────────────────────────────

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
                ${s.financial_health_bonus != null && s.financial_health_bonus !== 0 ? `<span class="rb-item">+ Financial Health: <b style="color:${s.financial_health_bonus >= 0 ? '#4ade80' : '#f87171'}">${s.financial_health_bonus >= 0 ? '+' : ''}${s.financial_health_bonus}</b></span>` : ''}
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
            <td><div class="stock-name-cell">${escapeHtml(s.name)}</div>${signalHighlights(s)}</td>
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

    // Attach click handlers for expand
    tbody.querySelectorAll('.signal-row').forEach(row => {
        row.addEventListener('click', (e) => {
            const detailRow = document.getElementById('detail_' + row.dataset.row);
            if (!detailRow) return;
            const expanded = detailRow.classList.toggle('signal-detail-open');
            row.classList.toggle('signal-row-expanded', expanded);
            const arrow = row.querySelector('.expand-arrow');
            if (arrow) arrow.textContent = expanded ? '▼' : '▶';
        });
    });

}

// Highlight ₹ amounts, percentages, trend arrows, and X/100 scores with styled spans.
// Safe to call on already HTML-escaped text.
function highlightNumbers(text) {
    return text
        .replace(/(₹[\d,]+(?:\.\d+)?(?:\s*Cr)?)/g, '<strong class="hn-currency">$1</strong>')
        .replace(/(\d+\.?\d*%)/g, '<strong class="hn-pct">$1</strong>')
        .replace(/([▲▼][^\s<,;]*(?:\s*pts)?)/g, '<strong class="hn-trend">$1</strong>')
        .replace(/(\d+\/100)/g, '<strong class="hn-score">$1</strong>');
}

// Extract key metrics from reasons text as coloured inline chips shown in the main row.
function signalHighlights(s) {
    const r = s.reasons || {};
    const chips = [];

    // ── Insider ───────────────────────────────────────────────────────────────
    const ins = r.insider || '';
    if (!ins.match(/no insider activity/i)) {
        const buyM     = ins.match(/(\d+) insider buy/i);
        const sellM    = ins.match(/(\d+) insider sell/i);
        const buyValM  = ins.match(/buy[^;]*₹([\d.]+)\s*Cr/i);
        const sellValM = ins.match(/sell[^;]*₹([\d.]+)\s*Cr/i);
        const ceo = /CEO|Chairman/i.test(ins);
        if (buyM) {
            const val = buyValM ? ` ₹${buyValM[1]}Cr` : '';
            chips.push(`<span class="sh-chip sh-insider-buy">▲ ${buyM[1]} buy${+buyM[1]!==1?'s':''}${val}${ceo?' · CEO':''}</span>`);
        }
        if (sellM) {
            const val = sellValM ? ` ₹${sellValM[1]}Cr` : '';
            chips.push(`<span class="sh-chip sh-insider-sell">▼ ${sellM[1]} sell${+sellM[1]!==1?'s':''}${val}</span>`);
        }
    }

    // ── Financial — profit + revenue ─────────────────────────────────────────
    const fin      = r.financial || '';
    const profM    = fin.match(/Net profit ₹([\d,]+(?:\.\d+)?)\s*Cr/);
    const growthM  = fin.match(/Profit ([▲▼])(\d+)%/);
    const revenueM = fin.match(/Revenue ₹([\d,]+(?:\.\d+)?)\s*Cr/);
    if (profM) {
        const trend = growthM ? ` ${growthM[1]}${growthM[2]}%` : '';
        chips.push(`<span class="sh-chip sh-fin">P ₹${profM[1]}Cr${trend}</span>`);
    }
    if (revenueM) {
        chips.push(`<span class="sh-chip sh-fin-rev">R ₹${revenueM[1]}Cr</span>`);
    }

    // ── FII ───────────────────────────────────────────────────────────────────
    const fii  = r.fii || '';
    const fiiM = fii.match(/holds ([\d.]+)%/);
    if (fiiM) {
        const chgM = fii.match(/(increased|decreased) by ([\d.]+)%/);
        const dir  = chgM ? (chgM[1]==='increased' ? ' ▲' : ' ▼') + chgM[2] + '%' : '';
        chips.push(`<span class="sh-chip sh-fii">FII ${fiiM[1]}%${dir}</span>`);
    }

    // ── Governance — dividend, BRSR, or corporate action ─────────────────────
    const gov  = r.governance || '';
    const divM = gov.match(/Dividend ₹([\d.]+)\/share(?:\s*\((\d+%[^)]+)\))?/);
    if (divM) {
        const pct = divM[2] ? ` (${divM[2]})` : '';
        chips.push(`<span class="sh-chip sh-gov">Div ₹${divM[1]}${pct}</span>`);
    } else {
        const brsrM = gov.match(/BRSR[^;]*?(\d+)\/100/);
        if (brsrM) chips.push(`<span class="sh-chip sh-gov">BRSR ${brsrM[1]}/100</span>`);
        const caM = gov.match(/Corporate action:\s*([^;]+)/);
        if (caM) chips.push(`<span class="sh-chip sh-gov">${escapeHtml(caM[1].trim().substring(0,30))}</span>`);
    }

    // ── Filing — count + best score ───────────────────────────────────────────
    const fil      = r.filing || '';
    const filBestM = fil.match(/Best score (\d+)/);
    const filCntM  = fil.match(/(\d+) scored/);
    const filAvgM  = fil.match(/Average (\d+)/);
    if (filBestM) {
        const cnt = filCntM ? `${filCntM[1]} ` : '';
        const avg = filAvgM ? `, avg ${filAvgM[1]}` : '';
        chips.push(`<span class="sh-chip sh-filing">${cnt}filings · best ${filBestM[1]}${avg}</span>`);
    }

    if (!chips.length) return '';
    return `<div class="signal-highlights">${chips.join('')}</div>`;
}

function renderInsiderTradesTable(trades) {
    if (!trades || trades.length === 0) return '';
    const rows = trades.map(t => {
        const dirCls  = t.direction === 'BUY' ? 'it-buy' : 'it-sell';
        const dirLbl  = t.direction === 'BUY' ? '▲ BUY' : '▼ SELL';
        const qty     = t.qty  != null ? Number(t.qty).toLocaleString() : '—';
        const valCell = t.value_cr != null
            ? `<span class="hn-currency">₹${t.value_cr.toFixed(2)} Cr</span>`
            : '—';
        const title   = t.title ? escapeHtml(t.title).substring(0, 80) + (t.title.length > 80 ? '…' : '') : '—';
        const titleCell = t.link
            ? `<a href="${escapeHtml(t.link)}" target="_blank" class="it-link">${title}</a>`
            : title;
        return `<tr>
            <td class="it-date">${escapeHtml(t.date || '')}</td>
            <td><span class="it-dir ${dirCls}">${dirLbl}</span></td>
            <td class="it-num">${qty}</td>
            <td class="it-num">${valCell}</td>
            <td class="it-title">${titleCell}</td>
        </tr>`;
    }).join('');
    return `<div class="it-wrap">
        <table class="it-table">
            <thead><tr><th>Date</th><th>Dir</th><th>Qty</th><th>Value</th><th>Filing</th></tr></thead>
            <tbody>${rows}</tbody>
        </table>
    </div>`;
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
        const pct  = c.score !== null ? Math.min(100, Math.max(0, c.score)) : 0;
        const scoreHtml = c.score !== null
            ? `<span class="reason-score" style="background:${c.color}22;color:${c.color}">${Math.round(c.score)}/100</span>`
            : '';
        // Thin filled bar showing component score
        const barHtml = c.score !== null
            ? `<div class="reason-score-bar"><div style="width:${pct}%;background:${c.color}"></div></div>`
            : '';
        // Split on "; " — each part becomes a bullet with numbers highlighted
        const bullets = text.split('; ').map(t =>
            `<li>${highlightNumbers(escapeHtml(t))}</li>`
        ).join('');
        // Extra content per card type
        const extraHtml = (c.key === 'insider')
            ? renderInsiderTradesTable(r.insider_trades)
            : '';
        return `<div class="signal-reason-card">
            <div class="reason-header">
                <span class="reason-label" style="color:${c.color}">${c.label}</span>
                ${scoreHtml}
            </div>
            ${barHtml}
            <ul class="reason-list">${bullets}</ul>
            ${extraHtml}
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

// ── Active Signals tab ───────────────────────────────────────────────────────
async function loadActiveSignals() {
    const buyEl   = document.getElementById('asBuyCards');
    const holdEl  = document.getElementById('asHoldCards');
    const watchEl = document.getElementById('asWatchCards');
    const exitEl  = document.getElementById('asExitCards');
    const summEl  = document.getElementById('activeSignalsSummary');
    if (!buyEl) return;
    buyEl.innerHTML = '<div class="as-loading">Loading signals...</div>';
    holdEl.innerHTML = '';
    watchEl.innerHTML = '';
    exitEl.innerHTML = '';
    try {
        const resp = await fetch('/api/active-signals');
        const data = await resp.json();
        if (data.error) throw new Error(data.error);
        renderActiveSignals(data);
    } catch (e) {
        buyEl.innerHTML = `<div class="as-empty">Error loading signals: ${escapeHtml(e.message)}</div>`;
    }
}

function renderActiveSignals(data) {
    const signals   = data.signals || [];
    const exits     = data.exits   || [];
    const typeCounts = data.type_counts || {};

    // Summary strip
    const summEl = document.getElementById('activeSignalsSummary');
    if (summEl) {
        const parts = [];
        if (typeCounts.STRONG_BUY) parts.push(`<span class="as-sum-pill as-sum-strong">${typeCounts.STRONG_BUY} STRONG BUY</span>`);
        if (typeCounts.BUY)        parts.push(`<span class="as-sum-pill as-sum-buy">${typeCounts.BUY} BUY</span>`);
        if (typeCounts.HOLD)       parts.push(`<span class="as-sum-pill as-sum-hold">${typeCounts.HOLD} HOLD</span>`);
        if (typeCounts.WATCH)      parts.push(`<span class="as-sum-pill as-sum-watch">${typeCounts.WATCH} WATCH</span>`);
        if (typeCounts.NEUTRAL)    parts.push(`<span class="as-sum-pill as-sum-neutral">${typeCounts.NEUTRAL} Neutral</span>`);
        if (exits.length)          parts.push(`<span class="as-sum-pill as-sum-exit">${exits.length} Exit Alert${exits.length!==1?'s':''}</span>`);
        summEl.innerHTML = parts.length ? parts.join('') : '<span style="color:#9ca3af">No signals scored yet. Run will execute at 2:30 AM.</span>';
    }

    const buys   = signals.filter(s => s.signal_type === 'STRONG_BUY' || s.signal_type === 'BUY');
    const holds  = signals.filter(s => s.signal_type === 'HOLD');
    const watchs = signals.filter(s => s.signal_type === 'WATCH').slice(0, 20);

    document.getElementById('asBuyCount').textContent  = buys.length;
    document.getElementById('asHoldCount').textContent = holds.length;
    document.getElementById('asWatchCount').textContent = (typeCounts.WATCH || 0);
    document.getElementById('asExitCount').textContent = exits.length;

    const buyEl   = document.getElementById('asBuyCards');
    const holdEl  = document.getElementById('asHoldCards');
    const watchEl = document.getElementById('asWatchCards');
    const exitEl  = document.getElementById('asExitCards');

    buyEl.innerHTML   = buys.length   ? buys.map(s => asSignalCard(s)).join('') : '<div class="as-empty">No BUY/STRONG BUY signals today.</div>';
    holdEl.innerHTML  = holds.length  ? holds.map(s => asSignalCard(s)).join('') : '<div class="as-empty">No HOLD signals today.</div>';
    watchEl.innerHTML = watchs.length ? watchs.map(s => asSignalCard(s)).join('') : '<div class="as-empty">No WATCH signals.</div>';
    exitEl.innerHTML  = exits.length  ? exits.map(s => asExitCard(s)).join('') : '<div class="as-empty">No exit signals detected.</div>';
}

function asSignalCard(s) {
    const typeCls = {
        'STRONG_BUY': 'signal-buy-strong',
        'BUY':        'signal-buy',
        'HOLD':       'signal-hold',
        'WATCH':      'signal-watch',
        'NEUTRAL':    'signal-error',
    }[s.signal_type] || 'signal-error';

    const components = [
        { label: 'INS', val: s.insider,    color: '#6366f1' },
        { label: 'FIN', val: s.financial,  color: '#10b981' },
        { label: 'FII', val: s.fii,        color: '#f59e0b' },
        { label: 'GOV', val: s.governance, color: '#8b5cf6' },
        { label: 'FIL', val: s.filing,     color: '#0ea5e9' },
    ];
    const barsHtml = components.map(c => {
        const pct = Math.min(100, c.val).toFixed(0);
        return `<div class="as-bar-row">
            <span class="as-bar-label">${c.label}</span>
            <div class="comp-bar-track"><div class="comp-bar-fill" style="width:${pct}%;background:${c.color}"></div></div>
            <span class="as-bar-val">${c.val}</span>
        </div>`;
    }).join('');

    const predHtml = s.prediction ? `<div class="as-prediction">${escapeHtml(s.prediction)}</div>` : '';
    const tlHtml   = s.timeline   ? `<div class="as-timeline">${escapeHtml(s.timeline)}</div>` : '';
    const scoreColor = s.score >= 22 ? '#059669' : s.score >= 18 ? '#10b981' : s.score >= 12 ? '#92400e' : '#374151';

    return `<div class="as-card">
        <div class="as-card-header">
            <span class="as-symbol">${escapeHtml(s.symbol)}</span>
            <span class="signal-type-badge ${typeCls}">${escapeHtml(s.signal_type.replace('_',' '))}</span>
        </div>
        <div class="as-score" style="color:${scoreColor}">${s.score.toFixed(1)} <span class="as-score-label">/ 100</span></div>
        ${predHtml}${tlHtml}
        <div class="as-bars">${barsHtml}</div>
        <div class="as-card-footer">${escapeHtml(s.signal_time || '')}</div>
    </div>`;
}

function asExitCard(s) {
    return `<div class="as-card as-card-exit">
        <div class="as-card-header">
            <span class="as-symbol">${escapeHtml(s.symbol)}</span>
            <span class="signal-type-badge signal-sell">EXIT SIGNAL</span>
        </div>
        <div class="as-score" style="color:#ef4444">${s.score.toFixed(1)} <span class="as-score-label">/ 100</span></div>
        <div class="as-exit-detail">
            30-day peak: <strong>${s.peak_score.toFixed(1)}</strong> &nbsp;&rarr;&nbsp;
            dropped <strong style="color:#ef4444">${s.drop.toFixed(1)} pts</strong>
        </div>
        <div class="as-prediction">Consider booking profits or reviewing position</div>
        <div class="as-card-footer">${escapeHtml(s.signal_time || '')}</div>
    </div>`;
}
// ─────────────────────────────────────────────────────────────────────────────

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

    // ── Action Feed: duration selector ───────────────────────────────────────
    document.querySelectorAll('.dur-btn').forEach(btn => {
        btn.addEventListener('click', () => {
            document.querySelectorAll('.dur-btn').forEach(b => b.classList.remove('active'));
            btn.classList.add('active');
            actionFeedState.days = parseInt(btn.dataset.days);
            paginationState.actions.page = 1;
            updateActionsTable();
        });
    });

    // ── Action Feed: category chips ───────────────────────────────────────────
    document.querySelectorAll('.act-cat-chip').forEach(chip => {
        chip.addEventListener('click', () => {
            document.querySelectorAll('.act-cat-chip').forEach(c => c.classList.remove('active'));
            chip.classList.add('active');
            actionFeedState.category = chip.dataset.cat;
            paginationState.actions.page = 1;
            updateActionsTable();
        });
    });

    // Load action feed when Actions tab is clicked
    document.querySelectorAll('.tab-btn').forEach(btn => {
        if (btn.dataset.tab === 'actions') {
            btn.addEventListener('click', () => updateActionsTable());
        }
        if (btn.dataset.tab === 'active-signals') {
            btn.addEventListener('click', () => loadActiveSignals());
        }
    });

    // Refresh button inside Active Signals tab pane
    const asSection = document.getElementById('tab-active-signals');
    if (asSection) {
        const asRefresh = asSection.querySelector('.tab-refresh-btn');
        if (asRefresh) asRefresh.addEventListener('click', () => loadActiveSignals());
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

// ─────────────────────────────────────────────────────────────────────────────
// JOBS STATUS PAGE
// ─────────────────────────────────────────────────────────────────────────────

let _jobsAutoRefreshTimer = null;

const JOB_STATUS_META = {
    HEALTHY: { label: 'Healthy',  cls: 'job-status-healthy'  },
    WARNING: { label: 'Warning',  cls: 'job-status-warning'  },
    ERROR:   { label: 'Error',    cls: 'job-status-error'    },
    RUNNING: { label: 'Running',  cls: 'job-status-running'  },
    QUEUED:  { label: 'Queued',   cls: 'job-status-queued'   },
    NEVER:   { label: 'Never Run',cls: 'job-status-never'    },
};

async function loadJobStatus() {
    const grid = document.getElementById('jobsGrid');
    if (!grid) return;
    try {
        const resp = await fetch(API.jobStatus);
        const data = await resp.json();
        if (data.error) { grid.innerHTML = `<div class="loading">Error: ${escapeHtml(data.error)}</div>`; return; }

        grid.innerHTML = (data.jobs || []).map(job => {
            const sm = JOB_STATUS_META[job.status] || JOB_STATUS_META.NEVER;
            const isActive = job.status === 'RUNNING' || job.status === 'QUEUED';
            const triggerBtn = `<button class="job-trigger-btn" ${isActive ? 'disabled' : ''}
                onclick="triggerJob('${escapeHtml(job.job_id)}')"
                title="${isActive ? 'Job is already ' + job.status.toLowerCase() : 'Trigger now'}">
                ${job.status === 'RUNNING' ? '<span class="job-spinner"></span> Running...'
                  : job.status === 'QUEUED' ? '&#x23F3; Queued'
                  : '&#x25B6; Trigger'}
            </button>`;

            // Warning/Error reason banner
            const reasonBanner = (job.warning_reason && (job.status === 'WARNING' || job.status === 'ERROR'))
                ? `<div class="job-warning-reason ${job.status === 'ERROR' ? 'job-warning-reason--error' : ''}">\u26A0 ${escapeHtml(job.warning_reason)}</div>` : '';

            const startedRow = job.last_exec_started
                ? `<div class="job-meta-row"><span class="job-meta-label">Started</span><span>${escapeHtml(job.last_exec_started)}</span></div>`
                : '';

            const endedRow = job.last_exec_ended
                ? `<div class="job-meta-row"><span class="job-meta-label">Ended</span><span>${escapeHtml(job.last_exec_ended)}</span></div>`
                : '';

            const durationRow = job.last_exec_duration
                ? `<div class="job-meta-row"><span class="job-meta-label">Duration</span><span class="job-meta-timing"><span class="job-duration-badge">${escapeHtml(job.last_exec_duration)}</span></span></div>`
                : '';

            const metricRow = job.metric
                ? `<div class="job-meta-row"><span class="job-meta-label">Result</span><span>${escapeHtml(job.metric)}</span></div>` : '';

            return `<div class="job-card${job.status === 'ERROR' ? ' job-card--error' : job.status === 'WARNING' ? ' job-card--warning' : ''}">
                <div class="job-card-header">
                    <span class="job-icon">${escapeHtml(job.icon)}</span>
                    <div class="job-title-block">
                        <div class="job-name">${escapeHtml(job.name)}</div>
                        <div class="job-schedule-badge">${escapeHtml(job.schedule)}</div>
                    </div>
                    <span class="job-status-pill ${sm.cls}">${sm.label}</span>
                </div>
                ${reasonBanner}
                <div class="job-description">${escapeHtml(job.description)}</div>
                <div class="job-meta-section">
                    <div class="job-meta-row"><span class="job-meta-label">Last run</span><span>${escapeHtml(job.last_run || '—')}</span></div>
                    ${startedRow}
                    ${endedRow}
                    ${durationRow}
                    ${metricRow}
                    <div class="job-meta-row"><span class="job-meta-label">Next expected</span><span>${escapeHtml(job.next_run || '—')}</span></div>
                </div>
                <div class="job-card-footer">${triggerBtn}</div>
            </div>`;
        }).join('');

        const ts = document.getElementById('jobsLastRefreshed');
        if (ts) ts.textContent = `Updated: ${data.generated_at || ''}`;
    } catch (e) {
        if (grid) grid.innerHTML = `<div class="loading">Failed to load: ${escapeHtml(String(e))}</div>`;
    }
}

async function triggerJob(jobId) {
    try {
        const resp = await fetch(`${API.triggerJob}/${encodeURIComponent(jobId)}`, { method: 'POST' });
        const data = await resp.json();
        if (resp.ok) {
            showToast(`Job queued: ${jobId}`, 'success');
            setTimeout(loadJobStatus, 800);
        } else {
            showToast(data.error || 'Failed to trigger job', 'error');
        }
    } catch (e) {
        showToast('Network error triggering job', 'error');
    }
}

function showToast(msg, type) {
    let container = document.getElementById('toastContainer');
    if (!container) {
        container = document.createElement('div');
        container.id = 'toastContainer';
        container.style.cssText = 'position:fixed;top:20px;right:20px;z-index:9999;display:flex;flex-direction:column;gap:8px;';
        document.body.appendChild(container);
    }
    const toast = document.createElement('div');
    toast.className = `job-toast job-toast-${type}`;
    toast.textContent = msg;
    container.appendChild(toast);
    setTimeout(() => toast.remove(), 3500);
}

// Auto-refresh jobs tab every 15 s when it is active
document.addEventListener('DOMContentLoaded', () => {
    setInterval(() => {
        if (activeTab === 'jobs') loadJobStatus();
    }, 15000);
});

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

// ─────────────────────────────────────────────────────────────────────────────
// Phase 2e — CSV Export for Signal Scores
// ─────────────────────────────────────────────────────────────────────────────
async function exportSignalsCsv() {
    try {
        // Fetch all pages (up to 500 rows)
        let extraParams = '';
        if (signalActiveFilters.size > 0) extraParams += `&filter=${encodeURIComponent([...signalActiveFilters].join(','))}`;
        if (watchlist.size > 0) extraParams += `&watchlist=${encodeURIComponent([...watchlist].join(','))}`;
        const search = searchState.signalScores || '';
        const searchParam = search ? `&search=${encodeURIComponent(search)}` : '';
        const url = `${API.signalScores}?page=1&per_page=500${searchParam}${extraParams}`;
        const resp = await fetch(url);
        const data = await resp.json();
        const rows = data.data || [];
        if (!rows.length) return;
        const headers = ['Symbol', 'Company', 'Score', 'Delta7d', 'Signal', 'Insider', 'Financial', 'FII', 'Governance', 'Filing', 'HistAdj', 'Convergence', 'UnusualActivity'];
        const lines = [headers.join(',')];
        rows.forEach(r => {
            lines.push([
                r.symbol, `"${(r.name||'').replace(/"/g,'""')}"`,
                r.total_score, r.score_delta ?? '',
                r.signal_type,
                r.insider, r.financial, r.fii, r.governance, r.filing,
                r.historical_adj, r.convergence_count, r.unusual_activity ? '1' : '0'
            ].join(','));
        });
        const blob = new Blob([lines.join('\n')], { type: 'text/csv' });
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = `signal_scores_${new Date().toISOString().slice(0,10)}.csv`;
        a.click();
        URL.revokeObjectURL(a.href);
    } catch (e) {
        console.error('CSV export error:', e);
    }
}

// ─────────────────────────────────────────────────────────────────────────────
// Phase 3 — Action Feed
// ─────────────────────────────────────────────────────────────────────────────
const ACTION_CATEGORY_COLORS = {
    'Insider Trading - Buy':   { bg: 'rgba(16,185,129,0.12)', color: '#10b981' },
    'Insider Activity (Weekly)': { bg: 'rgba(16,185,129,0.08)', color: '#34d399' },
    'Insider Trading - Sell':  { bg: 'rgba(239,68,68,0.12)',  color: '#ef4444' },
    'Dividend':                { bg: 'rgba(139,92,246,0.12)', color: '#8b5cf6' },
    'Buyback':                 { bg: 'rgba(245,158,11,0.12)', color: '#f59e0b' },
    'Order Win':               { bg: 'rgba(59,130,246,0.12)', color: '#3b82f6' },
    'Stock Split/Bonus':       { bg: 'rgba(245,158,11,0.12)', color: '#fbbf24' },
    'Financial Results':       { bg: 'rgba(99,102,241,0.10)', color: '#818cf8' },
    'Financial Results (Quarterly)': { bg: 'rgba(99,102,241,0.10)', color: '#818cf8' },
    'Promoter Pledge':         { bg: 'rgba(239,68,68,0.10)', color: '#f87171' },
    'FII Change (Weekly)':     { bg: 'rgba(245,158,11,0.08)', color: '#d97706' },
    'FII Change (Daily)':      { bg: 'rgba(245,158,11,0.10)', color: '#d97706' },
    'FII Holdings':            { bg: 'rgba(245,158,11,0.10)', color: '#f59e0b' },
};

function actionTypeBadge(cat) {
    const c = ACTION_CATEGORY_COLORS[cat] || { bg: 'rgba(107,114,128,0.12)', color: '#9ca3af' };
    return `<span class="action-type-badge" style="background:${c.bg};color:${c.color}">${escapeHtml(cat)}</span>`;
}

function sourceTierBadge(tier) {
    const map = { raw: ['#38bdf8','Live'], daily: ['#94a3b8','Daily'], weekly: ['#64748b','Weekly'], quarterly: ['#475569','Qtrly'] };
    const [color, label] = map[tier] || ['#6b7280', tier];
    return `<span style="font-size:0.7rem;color:${color};padding:1px 5px;border:1px solid ${color};border-radius:3px">${label}</span>`;
}

async function updateActionsTable() {
    const tbody = document.getElementById('actionsTableBody');
    if (!tbody) return;
    tbody.innerHTML = '<tr><td colspan="7" class="loading">Loading...</td></tr>';
    try {
        const state = paginationState.actions;
        const search = searchState.actions || '';
        const searchParam = search ? `&search=${encodeURIComponent(search)}` : '';
        const catParam = actionFeedState.category ? `&categories=${encodeURIComponent(actionFeedState.category)}` : '';
        const url = `${API.actionFeed}?page=${state.page}&per_page=${state.per_page}&days=${actionFeedState.days}${catParam}${searchParam}`;
        const resp = await fetch(url);
        const data = await resp.json();
        updatePaginationState('actions', {
            page: data.page || 1, per_page: data.per_page || 50,
            total: data.total || 0, total_pages: data.total_pages || 1
        });
        const rows = data.data || [];
        if (!rows.length) {
            tbody.innerHTML = '<tr><td colspan="7" class="loading">No actions found for this period</td></tr>';
            return;
        }
        tbody.innerHTML = rows.map(r => `<tr>
            <td class="date-cell">${escapeHtml(r.date || '')}</td>
            <td><span class="symbol-cell">${escapeHtml(r.symbol)}</span></td>
            <td>${escapeHtml(r.company_name || '')}</td>
            <td>${actionTypeBadge(r.action_type || '')}</td>
            <td class="desc-cell">${highlightNumbers(escapeHtml(r.detail || ''))}</td>
            <td class="count-cell">${highlightNumbers(escapeHtml(r.value_label || ''))}</td>
            <td>${sourceTierBadge(r.source_tier || 'raw')}</td>
        </tr>`).join('');
    } catch (e) {
        if (tbody) tbody.innerHTML = '<tr><td colspan="7" class="loading">Error loading actions</td></tr>';
        console.error('Action feed error:', e);
    }
}

// ─────────────────────────────────────────────────────────────────────────────
// Phase 4 — Dividend Calendar
// ─────────────────────────────────────────────────────────────────────────────
async function loadDividendCalendar() {
    const itemsEl = document.getElementById('dividendCalendarItems');
    if (!itemsEl) return;
    try {
        const resp = await fetch(API.dividendCalendar);
        const data = await resp.json();
        const events = (data.events || []).filter(e => (e.days_to ?? 999) >= -7).slice(0, 15);
        if (!events.length) {
            itemsEl.textContent = 'No upcoming ex-dates';
            return;
        }
        itemsEl.innerHTML = events.map(e => {
            const daysLabel = e.days_to === 0 ? 'Today'
                : e.days_to < 0 ? `${Math.abs(e.days_to)}d ago`
                : `${e.days_to}d`;
            const urgent = (e.days_to ?? 99) <= 3 && (e.days_to ?? 99) >= 0;
            const amtLabel = e.amount ? ` — ${escapeHtml(e.amount)}` : '';
            return `<span class="divCal-item${urgent ? ' divCal-urgent' : ''}" title="${escapeHtml(e.company_name)}">
                <b>${escapeHtml(e.symbol)}</b>${amtLabel}
                <span class="divCal-date">${escapeHtml(daysLabel)}</span>
            </span>`;
        }).join('');
    } catch (e) {
        if (itemsEl) itemsEl.textContent = 'Unavailable';
    }
}

// ─────────────────────────────────────────────────────────────────────────────
// Phase 5 — Sector Summary Panel
// ─────────────────────────────────────────────────────────────────────────────
async function loadSectorSummary() {
    const content = document.getElementById('sectorSummaryContent');
    const countBadge = document.getElementById('sectorSummaryCount');
    if (!content) return;
    try {
        const resp = await fetch(API.sectorSummary);
        const data = await resp.json();
        const sectors = data.sectors || [];
        if (countBadge) countBadge.textContent = sectors.length ? `${sectors.length} sectors` : '';
        if (!sectors.length) {
            content.innerHTML = '<span style="color:#9ca3af;font-size:0.82rem">No sector data yet — will populate after sector list download</span>';
            return;
        }
        content.innerHTML = sectors.map(s => {
            const score = s.avg_filing_score || 0;
            const scoreColor = score >= 60 ? '#10b981' : score >= 40 ? '#f59e0b' : '#9ca3af';
            return `<div class="sector-card">
                <div class="sector-name">${escapeHtml(s.sector)}</div>
                <div class="sector-meta">
                    <span title="Companies with recent filings">${s.active_count}/${s.company_count} active</span>
                    <span style="color:${scoreColor}" title="Avg filing score">&#9679; ${score.toFixed(0)}</span>
                    ${s.insider_buys > 0 ? `<span class="sector-stat-buy" title="Insider buys">▲${s.insider_buys}</span>` : ''}
                    ${s.dividends > 0 ? `<span class="sector-stat-div" title="Dividends">Div ${s.dividends}</span>` : ''}
                    ${s.buybacks > 0 ? `<span class="sector-stat-bb" title="Buybacks">BB ${s.buybacks}</span>` : ''}
                </div>
            </div>`;
        }).join('');
    } catch (e) {
        if (content) content.innerHTML = '<span style="color:#9ca3af">Error loading sectors</span>';
    }
}

// ─────────────────────────────────────────────────────────────────────────────
// Phase 6 — Signal History Stats Strip
// ─────────────────────────────────────────────────────────────────────────────
function renderSignalStatsStrip(stats) {
    const strip = document.getElementById('signalStatsStrip');
    if (!strip) return;
    const breakdown = stats.signal_type_breakdown || {};
    const avgScore = stats.signal_avg_score || {};
    const totalSignals = stats.total_signals || 0;
    if (!Object.keys(breakdown).length && !totalSignals) {
        strip.innerHTML = '';
        return;
    }
    const colorMap = {
        'STRONG_BUY': '#10b981', 'BUY': '#34d399', 'HOLD': '#f59e0b',
        'WATCH': '#60a5fa', 'SELL': '#ef4444', 'ERROR': '#9ca3af'
    };
    const items = Object.entries(breakdown).map(([type, cnt]) => {
        const color = colorMap[type] || '#9ca3af';
        const avg = avgScore[type] ? ` (avg ${avgScore[type]})` : '';
        return `<span class="sig-stat-item" style="border-color:${color};color:${color}">${escapeHtml(type)}: ${cnt}${avg}</span>`;
    }).join('');
    strip.innerHTML = `<span class="sig-stat-label">Last 30d signals (${totalSignals.toLocaleString()} total):</span> ${items}`;
}

