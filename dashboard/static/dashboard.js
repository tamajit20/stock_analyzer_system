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
    'upcoming-events': null, // handled separately by loadUpcomingEvents()
    'export-events': null,
    'export-feed': null,
};

let activeTab = 'entries';  // matches the default active tab-btn in HTML
const DASHBOARD_VIEW_STATE_KEY = 'stockAnalyzer.dashboard.viewState.v1';
const PIPELINE_UI = window.PIPELINE_UI || { features: {} };

function isFeatureEnabled(tabId) {
    const cfg = PIPELINE_UI.features && PIPELINE_UI.features[tabId];
    return !cfg || cfg.enabled !== false;
}

function featureDisabledReason(tabId) {
    const cfg = PIPELINE_UI.features && PIPELINE_UI.features[tabId];
    return (cfg && cfg.reason) || 'This feature is disabled in pipeline configuration.';
}

function featureEnabledNote(tabId) {
    const cfg = PIPELINE_UI.features && PIPELINE_UI.features[tabId];
    return (cfg && cfg.note) || '';
}

function renderFeatureDisabledHtml(title, reason) {
    return `<div class="feature-disabled-panel">
        <h3>${escapeHtml(title)} — disabled</h3>
        <p>${escapeHtml(reason)}</p>
        <p class="feature-disabled-footnote">Historical data is hidden while disabled so stale information is not shown.</p>
    </div>`;
}

function applyPipelineUiState() {
    if (!PIPELINE_UI.features) return;
    Object.entries(PIPELINE_UI.features).forEach(([tabId, cfg]) => {
        const btn = document.querySelector(`.tab-btn[data-tab="${tabId}"]`);
        if (!btn) return;
        if (cfg.enabled === false) {
            btn.classList.add('feature-disabled-tab');
            btn.title = cfg.reason || 'Disabled in pipeline config';
        } else {
            btn.classList.remove('feature-disabled-tab');
        }
    });
    const actionsNote = document.getElementById('actionsTabNote');
    if (actionsNote) {
        const note = featureEnabledNote('actions');
        actionsNote.style.display = note ? '' : 'none';
        if (note) actionsNote.textContent = note;
    }
}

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
    upcomingEvents: '/api/upcoming-events',
    exportEvents: '/api/exports/upcoming-events',
    exportEventsCsv: '/api/exports/upcoming-events.csv',
    exportFeedDigest: '/api/exports/feed-digest',
    exportFeedDigestCsv: '/api/exports/feed-digest.csv',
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

// Signal Scores filter state
const signalActiveFilters = new Set();

// Watchlist filter state for Signal Scores tab
const watchlist = new Set();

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
    else if (activeTab === 'upcoming-events') loadUpcomingEvents();
    else if (activeTab === 'export-events') loadExportEvents();
    else if (activeTab === 'export-feed') loadExportFeedDigest();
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
// Global delegated listener — clicking any .cdm-open-cell opens the CDM popup
document.addEventListener('click', e => {
    const cell = e.target.closest('.cdm-open-cell');
    if (cell && cell.dataset.symbol) {
        e.stopPropagation();
        openCompanyDetailModal(cell.dataset.symbol);
    }
});

document.addEventListener('DOMContentLoaded', () => {
    applyPipelineUiState();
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
        if (table === 'signalScores' && !isFeatureEnabled('signal-scores')) {
            const tbody = document.getElementById('signalScoresTableBody');
            if (tbody) {
                tbody.innerHTML = `<tr><td colspan="12">${renderFeatureDisabledHtml('Scores', featureDisabledReason('signal-scores'))}</td></tr>`;
            }
            return;
        }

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
        if (table === 'signalScores') {
            if (signalActiveFilters.size > 0) extraParams += `&filter=${encodeURIComponent([...signalActiveFilters].join(','))}`;
            if (watchlist.size > 0) extraParams += `&watchlist=${encodeURIComponent([...watchlist].join(','))}`;
        }
        const url = `${API[table]}?page=${state.page}&per_page=${state.per_page}${searchParam}${extraParams}`;
        const response = await fetch(url);
        let data = await response.json();

        if (table === 'signalScores' && data.disabled) {
            const tbody = document.getElementById('signalScoresTableBody');
            if (tbody) {
                tbody.innerHTML = `<tr><td colspan="12">${renderFeatureDisabledHtml('Scores', data.reason || featureDisabledReason('signal-scores'))}</td></tr>`;
            }
            return;
        }
        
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
        const tabRefresh = [];
        if (activeTableKey && !searchState[activeTableKey]) {
            tabRefresh.push(updateTableData(activeTableKey));
        } else if (activeTab === 'alerts') {
            tabRefresh.push(updateAlerts());
        } else if (activeTab === 'jobs') {
            tabRefresh.push(loadJobStatus());
        } else if (activeTab === 'active-signals') {
            tabRefresh.push(loadActiveSignals());
        } else if (activeTab === 'upcoming-events') {
            tabRefresh.push(loadUpcomingEvents());
        } else if (activeTab === 'export-events') {
            tabRefresh.push(loadExportEvents());
        } else if (activeTab === 'export-feed') {
            tabRefresh.push(loadExportFeedDigest());
        }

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

    // Group entries by source then by category, maintaining expandable row structure
    const grouped = _fgGroupEntries(entries);
    let rows = '';

    for (const srcBlock of grouped) {
        const t = srcBlock.theme;
        const srcCount = srcBlock.groups.reduce((sum, g) => sum + g.entries.length, 0);
        // Source section header row
        rows += `<tr class="fg-tbl-src-hdr" style="background:${t.hdrBg};border-left:4px solid ${t.border}">
            <td colspan="8" style="padding:5px 10px">
                <span style="display:inline-block;padding:1px 9px;border-radius:3px;background:${t.badgeBg};color:${t.badgeFg};font-size:0.75rem;font-weight:700;letter-spacing:0.04em;margin-right:8px">${escapeHtml(srcBlock.source)}</span>
                <span style="font-size:0.78rem;color:#94a3b8">${srcCount} filing${srcCount !== 1 ? 's' : ''}</span>
            </td>
        </tr>`;

        for (const grp of srcBlock.groups) {
            // Category sub-header row
            rows += `<tr class="fg-tbl-cat-hdr" style="background:#1e293b;border-left:4px solid ${t.border}">
                <td colspan="8" style="padding:3px 10px 3px 22px">
                    <span style="font-size:0.84rem;margin-right:5px">${grp.meta.icon}</span>
                    <span style="font-size:0.74rem;font-weight:700;color:#cbd5e1">${escapeHtml(grp.meta.label)}</span>
                    <span style="font-size:0.7rem;color:#475569;margin-left:6px">(${grp.entries.length})</span>
                </td>
            </tr>`;

            for (const e of grp.entries) {
                const hasDetail = e.title || e.link || e.description;
                const detailId = 'detail-' + e.id;
                const isOpen = expandedDetails.has(detailId);
                rows += `
                <tr class="entry-row ${hasDetail ? 'expandable' : ''}" data-detail="${detailId}" onclick="toggleDetail('${detailId}')" style="border-left:4px solid ${t.border}40">
                    <td class="expand-icon">${hasDetail ? (isOpen ? '&#9660;' : '&#9654;') : ''}</td>
                    <td><span class="symbol-cell cdm-open-cell" data-symbol="${escapeHtml(e.symbol)}" style="cursor:pointer" title="Open details">${escapeHtml(e.symbol)}</span></td>
                    <td class="title-cell cdm-open-cell" data-symbol="${escapeHtml(e.symbol)}" style="cursor:pointer" title="Open details">${escapeHtml(e.title || e.company)}</td>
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
            }
        }
    }
    tbody.innerHTML = rows;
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
            <td><span class="symbol-cell cdm-open-cell" data-symbol="${escapeHtml(c.symbol)}" style="cursor:pointer" title="Open details">${escapeHtml(c.symbol)}</span></td>
            <td class="cdm-open-cell" data-symbol="${escapeHtml(c.symbol)}" style="cursor:pointer" title="Open details">${escapeHtml(c.name)}</td>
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
            <td><span class="symbol-cell cdm-open-cell" data-symbol="${escapeHtml(s.symbol)}" style="cursor:pointer" title="Open details">${escapeHtml(s.symbol)}</span></td>
            <td class="cdm-open-cell" data-symbol="${escapeHtml(s.symbol)}" style="cursor:pointer" title="Open details">${escapeHtml(s.name || '')}</td>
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
            <td><span class="symbol-cell cdm-open-cell" data-symbol="${escapeHtml(s.symbol)}" style="cursor:pointer" title="Open details">${escapeHtml(s.symbol)}</span></td>
            <td class="cdm-open-cell" data-symbol="${escapeHtml(s.symbol)}" style="cursor:pointer" title="Open details">${escapeHtml(s.name || '')}${boosterBadgesHtml(s.boosters || [])}</td>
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
        const html = breakdownHtml + _renderGroupedFilings(entries, 'compact');
        container.innerHTML = html;
        stockEntriesCache[symbol] = html;
    } catch (error) {
        container.innerHTML = '<div class="loading">Error loading entries</div>';
    }
}
// ─────────────────────────────────────────────────────────────────────────────

// Shared helper: render one filing sub-row with order win highlighting
function _entryRowHtml(e) {
    const catLower = (e.filing_category || '').toLowerCase();
    const owCls = catLower.includes('order win')
        ? ' class="order-win-row"'
        : catLower.includes('acquisition')
            ? ' class="acquisition-row"'
            : '';
    const linkCell = e.link ? `<a href="${escapeHtml(e.link)}" target="_blank" rel="noopener noreferrer">View Filing</a>` : '-';
    return `<tr${owCls}>
        <td>${filingBadge(e.filing_category, e.filing_score)}</td>
        <td>${sourceBadge(e.source)}</td>
        <td><small>${escapeHtml(e.source_file || '')}</small></td>
        <td>${escapeHtml(e.title)}</td>
        <td class="desc-cell" title="${escapeHtml(e.description)}">${escapeHtml(e.description)}</td>
        <td>${linkCell}</td>
        <td class="date-cell">${formatDate(e.pub_date || e.fetch_time)}</td>
    </tr>`;
}

// ─── Grouped Filings Helpers ──────────────────────────────────────────────────
// Dynamic source color themes: NSE=blue, BSE=amber, others auto-assigned
const _FG_SOURCE_THEMES = {
    'NSE': { border: '#38bdf8', bg: '#0c1a2e', badgeBg: '#0369a1', badgeFg: '#fff', hdrBg: '#0f2744' },
    'BSE': { border: '#fb923c', bg: '#1e140a', badgeBg: '#9a3412', badgeFg: '#fff', hdrBg: '#2d1a08' },
};
const _FG_EXTRA_PALETTE = [
    { border: '#34d399', bg: '#071a12', badgeBg: '#065f46', badgeFg: '#fff', hdrBg: '#0c2a1e' },
    { border: '#c084fc', bg: '#170d26', badgeBg: '#6b21a8', badgeFg: '#fff', hdrBg: '#22103c' },
    { border: '#22d3ee', bg: '#061b1e', badgeBg: '#0e7490', badgeFg: '#fff', hdrBg: '#0b272c' },
    { border: '#f472b6', bg: '#1e0a14', badgeBg: '#9d174d', badgeFg: '#fff', hdrBg: '#2d0f1e' },
];
const _fgDynThemes = {};
let _fgDynIdx = 0;

function _fgSourceTheme(source) {
    const s = (source || 'OTHER').toUpperCase();
    if (_FG_SOURCE_THEMES[s]) return _FG_SOURCE_THEMES[s];
    if (!_fgDynThemes[s]) { _fgDynThemes[s] = _FG_EXTRA_PALETTE[_fgDynIdx++ % _FG_EXTRA_PALETTE.length]; }
    return _fgDynThemes[s];
}

// Category groups with priority ordering (high importance first)
const _FG_CAT_GROUPS = [
    { key: 'insider',    label: 'Insider Trading',              icon: '👤', priority: 1,  match: /insider.?trad|promoter.?buy/i },
    { key: 'acq',        label: 'Acquisition / M&A',            icon: '🤝', priority: 2,  match: /acqui|merger|open.?offer|takeover|sast/i },
    { key: 'financial',  label: 'Financial Results',            icon: '📊', priority: 3,  match: /financial.?result|quarterly|earnings|profit.*loss/i },
    { key: 'dividend',   label: 'Dividend',                     icon: '💰', priority: 4,  match: /dividend/i },
    { key: 'order',      label: 'Order Win / Contract',         icon: '📋', priority: 5,  match: /order.?win|work.?order|contract/i },
    { key: 'pledge',     label: 'Promoter Pledge',              icon: '🔒', priority: 6,  match: /pledge|encumber/i },
    { key: 'buyback',    label: 'Buyback',                      icon: '🔄', priority: 7,  match: /buyback/i },
    { key: 'rating',     label: 'Credit Rating',                icon: '⭐', priority: 8,  match: /credit.?rating/i },
    { key: 'corporate',  label: 'Corporate Action',             icon: '🏢', priority: 9,  match: /split|bonus.?share|rights.?issue|corporate.?action/i },
    { key: 'subsidiary', label: 'Subsidiary / Incorporation',   icon: '🏗️', priority: 10, match: /subsidiary|incorporat/i },
    { key: 'annual',     label: 'Annual Report',                icon: '📄', priority: 11, match: /annual.?report/i },
    { key: 'board',      label: 'Board Meeting',                icon: '🗓', priority: 12, match: /board.?meet|agm|egm/i },
    { key: 'director',   label: 'Director Change',              icon: '👔', priority: 13, match: /director/i },
    { key: 'voting',     label: 'Voting Results',               icon: '🗳️', priority: 14, match: /voting.?result/i },
    { key: 'regulatory', label: 'Regulatory / Compliance',      icon: '⚖️', priority: 15, match: /sebi|regulat|compliance|lodr/i },
];

function _fgCategoryGroup(filingCategory) {
    const cat = (filingCategory || '').toLowerCase();
    for (const g of _FG_CAT_GROUPS) {
        if (g.match.test(cat)) return g;
    }
    return { key: 'other', label: 'Other', icon: '📌', priority: 99 };
}

// Group entries → [{ source, theme, groups: [{ meta, entries[] }] }]
function _fgGroupEntries(entries) {
    const srcMap = {};
    const srcPriority = { 'NSE': 0, 'BSE': 1 };
    for (const e of entries) {
        const src = (e.source || 'OTHER').toUpperCase();
        if (!srcMap[src]) srcMap[src] = {};
        const grp = _fgCategoryGroup(e.filing_category);
        if (!srcMap[src][grp.key]) srcMap[src][grp.key] = { meta: grp, entries: [] };
        srcMap[src][grp.key].entries.push(e);
    }
    return Object.keys(srcMap)
        .sort((a, b) => ((srcPriority[a] ?? 99) - (srcPriority[b] ?? 99)) || a.localeCompare(b))
        .map(src => ({
            source: src,
            theme: _fgSourceTheme(src),
            groups: Object.values(srcMap[src]).sort((a, b) => a.meta.priority - b.meta.priority),
        }));
}

// Render grouped filings HTML.  mode='card' for popup, 'compact' for expand rows.
function _renderGroupedFilings(entries, mode) {
    if (!entries || !entries.length) return '<div class="cdm-no-data">No filings found.</div>';
    const grouped = _fgGroupEntries(entries);
    const totalCount = entries.length;
    let html = `<div class="fg-wrap"><div class="fg-total">Total: <b>${totalCount}</b> filing${totalCount !== 1 ? 's' : ''} across <b>${grouped.length}</b> source${grouped.length !== 1 ? 's' : ''}</div>`;

    for (const srcBlock of grouped) {
        const t = srcBlock.theme;
        const srcCount = srcBlock.groups.reduce((sum, g) => sum + g.entries.length, 0);
        html += `<div class="fg-source" style="border-left:3px solid ${t.border};background:${t.bg};margin:5px 0;border-radius:4px;overflow:hidden">`;
        html += `<div class="fg-src-hdr" style="display:flex;align-items:center;gap:8px;padding:5px 10px;background:${t.hdrBg}">`;
        html += `<span style="display:inline-block;padding:2px 9px;border-radius:3px;background:${t.badgeBg};color:${t.badgeFg};font-size:0.75rem;font-weight:700;letter-spacing:0.04em">${escapeHtml(srcBlock.source)}</span>`;
        html += `<span style="font-size:0.78rem;color:#94a3b8">${srcCount} filing${srcCount !== 1 ? 's' : ''}</span>`;
        html += `</div>`;

        for (const grp of srcBlock.groups) {
            html += `<div class="fg-cat-grp" style="padding:4px 8px 6px 10px;margin-top:2px">`;
            html += `<div style="display:flex;align-items:center;gap:5px;padding:2px 0 4px 0;border-bottom:1px solid #1e293b">`;
            html += `<span>${grp.meta.icon}</span>`;
            html += `<span style="font-size:0.76rem;font-weight:700;color:#cbd5e1">${escapeHtml(grp.meta.label)}</span>`;
            html += `<span style="font-size:0.7rem;color:#475569;margin-left:auto">${grp.entries.length}</span>`;
            html += `</div>`;

            for (const e of grp.entries) {
                const scoreColor = (e.filing_score || 0) >= 5 ? '#34d399' : (e.filing_score || 0) >= 2 ? '#f59e0b' : '#64748b';
                const rawDesc = e.description ? e.description.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim() : '';
                const displayText = escapeHtml(rawDesc || e.filing_category || e.title || 'Filing');
                const dateStr = escapeHtml(e.pub_date || e.fetch_time || '');
                html += `<div style="padding:3px 2px 3px 6px;border-bottom:1px solid #0f172a;display:flex;flex-direction:column;gap:2px">`;
                if (mode === 'card') {
                    html += `<div style="font-size:0.8rem;line-height:1.35;color:#e2e8f0">`;
                    html += e.link
                        ? `<a href="${escapeHtml(e.link)}" target="_blank" rel="noopener noreferrer" style="color:#60a5fa;text-decoration:none">${displayText}</a>`
                        : displayText;
                    html += `</div>`;
                    html += `<div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:0.7rem;color:#94a3b8">`;
                    if (dateStr) html += `<span>${dateStr}</span>`;
                    if (e.filing_category) html += `<span style="color:#64748b">${escapeHtml(e.filing_category)}</span>`;
                    if (e.filing_score) html += `<span style="color:${scoreColor}">Score:${e.filing_score}</span>`;
                    if (e.corporate_action) html += `<span style="color:#a78bfa">${escapeHtml(e.corporate_action)}</span>`;
                    html += `</div>`;
                } else {
                    // compact: single line with date prefix
                    html += `<div style="display:flex;gap:8px;align-items:baseline;flex-wrap:wrap">`;
                    html += `<span style="font-size:0.68rem;color:#64748b;white-space:nowrap">${dateStr}</span>`;
                    html += `<span style="font-size:0.78rem;color:#e2e8f0;flex:1;min-width:0">`;
                    html += e.link
                        ? `<a href="${escapeHtml(e.link)}" target="_blank" rel="noopener noreferrer" style="color:#60a5fa;text-decoration:none">${displayText}</a>`
                        : displayText;
                    html += `</span>`;
                    if (e.filing_score) html += `<span style="font-size:0.68rem;color:${scoreColor};white-space:nowrap">Score:${e.filing_score}</span>`;
                    html += `</div>`;
                }
                html += `</div>`;
            }
            html += `</div>`; // fg-cat-grp
        }
        html += `</div>`; // fg-source
    }
    html += `</div>`; // fg-wrap
    return html;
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

        const html = breakdownHtml + _renderGroupedFilings(entries, 'compact');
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
        rows += `<tr class="signal-row" data-row="${rowId}" data-symbol="${escapeHtml(s.symbol)}" title="Click to expand business reasons">
            <td class="count-cell">${i + 1} <span class="expand-arrow">▶</span></td>
            <td class="symbol-cell cdm-open-cell" data-symbol="${escapeHtml(s.symbol)}" style="cursor:pointer" title="Open details">${escapeHtml(s.symbol)}</td>
            <td class="cdm-open-cell" data-symbol="${escapeHtml(s.symbol)}" style="cursor:pointer" title="Open details"><div class="stock-name-cell">${escapeHtml(s.name)}</div>${signalHighlights(s)}${boosterBadgesHtml(s.boosters || [])}</td>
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

    // Attach click handlers for row expand (CDM handled by global delegated listener)
    tbody.querySelectorAll('.signal-row').forEach(row => {
        row.addEventListener('click', (e) => {
            if (e.target.closest('.cdm-open-cell')) return; // handled globally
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

// ── Booster badges ────────────────────────────────────────────────────────────
// Renders coloured pulsing pills for special scoring conditions (M&A floor,
// catalyst floor, strong earnings exception, order wins, etc.).
function boosterBadgesHtml(boosters) {
    if (!boosters || !boosters.length) return '';
    const typeConfig = {
        'MA':               { cls: 'booster-ma',          icon: '🏢' },
        'earnings':         { cls: 'booster-earnings',    icon: '📊' },
        'catalyst':         { cls: 'booster-catalyst',    icon: '⚡' },
        'order_win':        { cls: 'booster-order',       icon: '📦' },
        'buyback':          { cls: 'booster-buyback',     icon: '🔄' },
        'sast_acquisition': { cls: 'booster-ma',          icon: '🏢' },
        'open_offer':       { cls: 'booster-ma',          icon: '🏢' },
        'pledge_release':   { cls: 'booster-pledge',      icon: '🔓' },
        'credit_upgrade':   { cls: 'booster-credit-up',   icon: '⬆' },
        'credit_downgrade': { cls: 'booster-penalty',     icon: '⚠' },
    };
    const pills = boosters.map(b => {
        const isPenalty = b.penalty === true;
        const cfg = typeConfig[b.type] || { cls: 'booster-catalyst', icon: '★' };
        const scoreStr = b.score ? ` · ${b.score}` : '';
        const extraCls = isPenalty ? ' booster-is-penalty' : '';
        return `<span class="booster-badge ${cfg.cls}${extraCls}">${cfg.icon} ${escapeHtml(b.label)}${scoreStr}</span>`;
    });
    return `<div class="booster-badges">${pills.join('')}</div>`;
}
// ─────────────────────────────────────────────────────────────────────────────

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

    // ── Order Wins ────────────────────────────────────────────────────────────
    const ows = r.order_wins || [];
    if (ows.length > 0) {
        const best = ows[0];
        chips.push(`<span class="sh-chip sh-order-win">&#x1F4E6; ${escapeHtml(best.category)}</span>`);
    }

    // ── Acquisitions / M&A ───────────────────────────────────────────────────
    const acqs = r.acquisitions || [];
    if (acqs.length > 0) {
        chips.push(`<span class="sh-chip sh-acquisition">&#x1F3E2; ${escapeHtml(acqs[0].category)}</span>`);
    }

    // ── Catalyst (high-value filing not already shown by a specific chip) ────
    if ((r.flags || {}).has_catalyst && !(r.flags || {}).has_acquisition && !(r.flags || {}).has_order_win) {
        chips.push(`<span class="sh-chip sh-catalyst">&#x26A1; Catalyst</span>`);
    }

    if (!chips.length) return '';
    return `<div class="signal-highlights">${chips.join('')}</div>`;
}

function renderOrderWinsTable(orderWins) {
    if (!orderWins || orderWins.length === 0) return '';
    const rows = orderWins.map(ow => {
        const desc = ow.description
            ? escapeHtml(ow.description).substring(0, 140) + (ow.description.length > 140 ? '\u2026' : '')
            : '\u2014';
        const linkCell = ow.link
            ? `<a href="${escapeHtml(ow.link)}" target="_blank" rel="noopener noreferrer" class="it-link">View Filing</a>`
            : '\u2014';
        return `<tr>
            <td class="it-date">${escapeHtml(ow.date || '')}</td>
            <td>${filingBadge(ow.category, ow.score)}</td>
            <td class="it-title">${desc}</td>
            <td>${linkCell}</td>
        </tr>`;
    }).join('');
    return `<div class="it-wrap">
        <div class="it-section-label">Order Wins detected</div>
        <table class="it-table">
            <thead><tr><th>Date</th><th>Category</th><th>Description</th><th>Filing</th></tr></thead>
            <tbody>${rows}</tbody>
        </table>
    </div>`;
}

function renderAcquisitionsTable(acquisitions) {
    if (!acquisitions || acquisitions.length === 0) return '';
    const rows = acquisitions.map(acq => {
        const desc = acq.description
            ? escapeHtml(acq.description).substring(0, 140) + (acq.description.length > 140 ? '\u2026' : '')
            : '\u2014';
        const linkCell = acq.link
            ? `<a href="${escapeHtml(acq.link)}" target="_blank" rel="noopener noreferrer" class="it-link">View Filing</a>`
            : '\u2014';
        return `<tr>
            <td class="it-date">${escapeHtml(acq.date || '')}</td>
            <td>${filingBadge(acq.category, acq.score)}</td>
            <td class="it-title">${desc}</td>
            <td>${linkCell}</td>
        </tr>`;
    }).join('');
    return `<div class="it-wrap">
        <div class="it-section-label">Acquisitions / M&amp;A detected</div>
        <table class="it-table">
            <thead><tr><th>Date</th><th>Category</th><th>Description</th><th>Filing</th></tr></thead>
            <tbody>${rows}</tbody>
        </table>
    </div>`;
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
    const maBooster = (s.boosters || []).find(b => b.type === 'MA');
    const acqScore = maBooster ? Math.min(100, maBooster.score || 0) : 0;
    const comps = [
        { key: 'insider',         label: 'Insider Trading',   color: '#6366f1', score: s.insider },
        { key: 'financial',       label: 'Financial Metrics', color: '#10b981', score: s.financial },
        { key: 'fii',             label: 'FII Activity',      color: '#f59e0b', score: s.fii },
        { key: 'shareholding',    label: 'Shareholding',      color: '#06b6d4', score: s.shareholding ?? null },
        { key: 'governance',      label: 'Governance',        color: '#8b5cf6', score: s.governance },
        { key: 'filing',          label: 'Filings',           color: '#3b82f6', score: s.filing },
        { key: 'price_momentum',  label: 'Price Momentum',    color: '#ef4444', score: s.price_momentum ?? null },
        { key: '_acq',            label: 'Acquisition / M&A', color: '#f97316', score: acqScore > 0 ? acqScore : null },
        { key: 'historical',      label: 'Historical Trend',  color: '#6b7280', score: null },
    ];
    const cards = comps.map(c => {
        const text = c.key === '_acq'
            ? (maBooster ? `${maBooster.label || 'M&A filing'} (filing score: ${maBooster.score || 0})` : 'No M&A activity detected')
            : (r[c.key] || 'No data available');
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
            : (c.key === 'filing')
                ? renderOrderWinsTable(r.order_wins)
                : (c.key === '_acq')
                    ? renderAcquisitionsTable(r.acquisitions)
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

// Single source-of-truth for all component bar definitions.
// Used by componentBars() (tile cards), _renderCdmOverview() (CDM modal),
// and renderSignalReasons() (Scores breakdown) — add/remove here once.
const SCORE_COMPONENT_DEFS = [
    { key: 'insider',        short: 'INS', full: 'Insider Activity',  color: '#6366f1' },
    { key: 'financial',      short: 'FIN', full: 'Financial Health',   color: '#10b981' },
    { key: 'fii',            short: 'FII', full: 'FII / DII Flow',     color: '#f59e0b' },
    { key: 'shareholding',   short: 'SHP', full: 'Shareholding',       color: '#06b6d4' },
    { key: 'governance',     short: 'GOV', full: 'Governance',         color: '#8b5cf6' },
    { key: 'filing',         short: 'FIL', full: 'Filing Score',       color: '#3b82f6' },
    { key: 'price_momentum', short: 'MOM', full: 'Price Momentum',     color: '#ef4444' },
    { key: '_acq',           short: 'ACQ', full: 'Acquisition / M&A',  color: '#f97316' },
];

function componentBars(s) {
    const maBooster = (s.boosters || []).find(b => b.type === 'MA');
    const acqScore = maBooster ? Math.min(100, maBooster.score || 0) : 0;
    const wt = s.weights || {};
    return `<div class="component-bars">${SCORE_COMPONENT_DEFS.map(c => {
        const raw = c.key === '_acq' ? acqScore : (s[c.key] || 0);
        const weight = wt[c.key] || 0;
        const pct = Math.min(100, Math.max(0, raw));
        const hasError = (s.errors||[]).some(e => e.component === c.key && e.severity === 'error');
        const barCls = hasError ? 'comp-bar-error' : '';
        return `<div class="comp-bar-row" title="${c.full}: ${raw.toFixed(1)}, weight=${weight}">
            <span class="comp-bar-label">${c.short}</span>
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

// ── Notification Preferences ─────────────────────────────────────────────────
const NOTIF_PREFS_KEY = 'notif_prefs_v1';

// All known pref keys with defaults
const NOTIF_PREF_DEFAULTS = {
    event_board_meeting: true,
    event_financial_results: true,
    event_dividend: true,
    event_investor_meet: true,
    event_corporate_action: true,
    event_proximity: true,
    signal_strong_buy: true,
    signal_buy: true,
    signal_hold: true,
    signal_watch: true,
    signal_sell: true,
    // Signal Score bands — filter "📈 BUY Signal" notifications by total_score
    score_90plus:  true,
    score_80plus:  true,
    score_70plus:  true,
    score_60plus:  false,
    score_below60: false,
    // Recent Mover Rating — filter "🌟 High Scoring Stock" notifications by rating_score
    rating_very_high: true,
    rating_high:      true,
    rating_medium:    false,
    rating_low:       false,
};

function loadNotifPrefs() {
    try {
        const raw = localStorage.getItem(NOTIF_PREFS_KEY);
        if (!raw) return { ...NOTIF_PREF_DEFAULTS };
        return { ...NOTIF_PREF_DEFAULTS, ...JSON.parse(raw) };
    } catch (e) { return { ...NOTIF_PREF_DEFAULTS }; }
}

function saveNotifPrefs(prefs) {
    try { localStorage.setItem(NOTIF_PREFS_KEY, JSON.stringify(prefs)); } catch (e) {}
}

// Maps notification title patterns → pref key
function notifMatchesPref(n, prefs) {
    const title = (n.title || '').toLowerCase();
    const type  = (n.type  || '').toLowerCase();

    // 🌟 High Scoring Stock → Recent Mover Rating filter
    if (title.includes('high scoring stock')) {
        const m = (n.message || '').match(/rating\s+(\d+)/i);
        if (m) {
            const r = parseInt(m[1], 10);
            if (r >= 80) return prefs.rating_very_high;
            if (r >= 60) return prefs.rating_high;
            if (r >= 40) return prefs.rating_medium;
            return prefs.rating_low;
        }
        return prefs.rating_very_high;  // fallback: use Very High pref
    }

    // 📈 BUY Signal → Signal Score filter
    if (title.includes('buy signal')) {
        const m = (n.message || '').match(/score:\s*([\d.]+)/i);
        if (m) {
            const sc = parseFloat(m[1]);
            if (sc >= 90) return prefs.score_90plus;
            if (sc >= 80) return prefs.score_80plus;
            if (sc >= 70) return prefs.score_70plus;
            if (sc >= 60) return prefs.score_60plus;
            return prefs.score_below60;
        }
        return prefs.score_70plus;  // fallback: use Score 70+ pref
    }

    // Signal alerts (inserted by signal scorer with notif_type = signal)
    if (type === 'signal' || title.includes('strong buy'))  { return prefs.signal_strong_buy; }
    if (title.includes('buy'))                              { return prefs.signal_buy; }
    if (title.includes('hold'))                             { return prefs.signal_hold; }
    if (title.includes('watch'))                            { return prefs.signal_watch; }
    if (title.includes('sell') || title.includes('exit'))   { return prefs.signal_sell; }

    // Proximity alerts (⏰ prefix)
    if (title.startsWith('⏰') || title.includes('⏰'))     { return prefs.event_proximity; }

    // Event alerts by category keyword in title
    if (title.includes('board meeting'))                    { return prefs.event_board_meeting; }
    if (title.includes('financial results'))                { return prefs.event_financial_results; }
    if (title.includes('dividend'))                         { return prefs.event_dividend; }
    if (title.includes('investor meet'))                    { return prefs.event_investor_meet; }
    if (title.includes('corporate action') || title.includes('stock split') || title.includes('buyback')) {
        return prefs.event_corporate_action;
    }

    // Default: show everything not matched above
    return true;
}

function initNotifPrefsPanel() {
    const toggleBtn = document.getElementById('notifPrefsToggleBtn');
    const panel     = document.getElementById('notifPrefsPanel');
    if (!toggleBtn || !panel) return;

    // Load current prefs into checkboxes
    const prefs = loadNotifPrefs();
    panel.querySelectorAll('.notif-pref-cb').forEach(cb => {
        const key = cb.dataset.pref;
        if (key in prefs) cb.checked = prefs[key];
    });

    // Toggle panel open/close
    toggleBtn.addEventListener('click', () => {
        const isOpen = panel.style.display !== 'none';
        panel.style.display = isOpen ? 'none' : 'block';
        toggleBtn.classList.toggle('active', !isOpen);
    });

    // Save on change & re-render; also sync modal checkboxes
    panel.addEventListener('change', (e) => {
        if (!e.target.classList.contains('notif-pref-cb')) return;
        const prefs = loadNotifPrefs();
        prefs[e.target.dataset.pref] = e.target.checked;
        saveNotifPrefs(prefs);
        // Sync matching checkbox in modal
        const sibling = document.querySelector(
            `#notificationModal .notif-pref-cb[data-pref="${e.target.dataset.pref}"]`);
        if (sibling) sibling.checked = e.target.checked;
        updateAlerts();  // re-render with new filter
    });
}

async function updateAlerts() {
    try {
        const container = document.getElementById('alertsContainer');
        if (!isFeatureEnabled('alerts')) {
            if (container) {
                container.innerHTML = renderFeatureDisabledHtml('Alerts', featureDisabledReason('alerts'));
            }
            return;
        }
        const response = await fetch(API.alerts + '?limit=200');
        const data = await response.json();
        if (data.disabled) {
            if (container) {
                container.innerHTML = renderFeatureDisabledHtml('Alerts', data.reason || featureDisabledReason('alerts'));
            }
            return;
        }
        if (!container) return;
        if (!data.notifications || data.notifications.length === 0) {
            container.innerHTML = '<div class="loading">No notifications yet</div>';
            return;
        }
        const prefs = loadNotifPrefs();
        const filtered = data.notifications.filter(n => notifMatchesPref(n, prefs));
        if (filtered.length === 0) {
            container.innerHTML = '<div class="loading">No notifications match your current preferences.</div>';
            return;
        }
        container.innerHTML = filtered.map(n => {
            const typeIcon = {success:'✓', error:'✕', warning:'⚠', info:'ℹ', signal:'📈', issue:'🔴', alert:'🔔'}[n.type] || '●';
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

    if (!isFeatureEnabled('active-signals')) {
        const html = renderFeatureDisabledHtml('Signals', featureDisabledReason('active-signals'));
        if (summEl) summEl.innerHTML = html;
        buyEl.innerHTML = '';
        holdEl.innerHTML = '';
        watchEl.innerHTML = '';
        exitEl.innerHTML = '';
        return;
    }

    buyEl.innerHTML = '<div class="as-loading">Loading signals...</div>';
    holdEl.innerHTML = '';
    watchEl.innerHTML = '';
    exitEl.innerHTML = '';
    try {
        const resp = await fetch('/api/active-signals');
        const data = await resp.json();
        if (data.disabled) {
            if (summEl) summEl.innerHTML = renderFeatureDisabledHtml('Signals', data.reason || featureDisabledReason('active-signals'));
            buyEl.innerHTML = '';
            holdEl.innerHTML = '';
            watchEl.innerHTML = '';
            exitEl.innerHTML = '';
            return;
        }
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

    const predHtml = s.prediction ? `<div class="as-prediction">${escapeHtml(s.prediction)}</div>` : '';
    const tlHtml   = s.timeline   ? `<div class="as-timeline">${escapeHtml(s.timeline)}</div>` : '';
    const scoreColor = s.score >= 22 ? '#059669' : s.score >= 18 ? '#10b981' : s.score >= 12 ? '#92400e' : '#374151';
    const boosterHtml = boosterBadgesHtml(s.boosters || []);
    const newBadge = s.is_new_entrant ? '<span class="new-entrant-badge">NEW</span>' : '';

    return `<div class="as-card as-clickable" onclick="openCompanyDetailModal('${escapeHtml(s.symbol)}')">
        <div class="as-card-header">
            <span class="as-symbol">${escapeHtml(s.symbol)}</span>
            ${newBadge}
            <span class="signal-type-badge ${typeCls}">${escapeHtml(s.signal_type.replace('_',' '))}</span>
        </div>
        ${boosterHtml}
        <div class="as-score" style="color:${scoreColor}">${s.score.toFixed(1)} <span class="as-score-label">/ 100</span></div>
        ${predHtml}${tlHtml}
        ${componentBars(s)}
        <div class="as-card-footer">${escapeHtml(s.signal_time || '')}</div>
    </div>`;
}

function asExitCard(s) {
    return `<div class="as-card as-card-exit as-clickable" onclick="openCompanyDetailModal('${escapeHtml(s.symbol)}')">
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
// ─────────────────────────────────────────────────────────────────────────────
// COMPANY DETAIL MODAL
// ─────────────────────────────────────────────────────────────────────────────

// Session cache so we don't re-fetch the same symbol within one page load
const _cdmCache = {};

// Track Chart.js instances so we can destroy them before re-creating
const _cdmCharts = {};

function _destroyCdmChart(id) {
    if (_cdmCharts[id]) {
        try { _cdmCharts[id].destroy(); } catch(e) {}
        delete _cdmCharts[id];
    }
}

function _cdmFmt(v, digits=1) {
    if (v === null || v === undefined) return '—';
    const n = parseFloat(v);
    if (isNaN(n)) return '—';
    return n.toFixed(digits);
}

function _cdmFmtCr(v) {
    if (v === null || v === undefined) return '—';
    const n = parseFloat(v);
    if (isNaN(n) || n === 0) return '—';
    return '₹' + (n >= 10000 ? (n/10000).toFixed(2) + 'L Cr' : n.toFixed(2) + ' Cr');
}

function _cdmColor(v) {
    if (v === null || v === undefined) return '';
    return parseFloat(v) >= 0 ? 'cdm-pos' : 'cdm-neg';
}

function _cdmPct(v) {
    if (v === null || v === undefined) return '—';
    const n = parseFloat(v);
    if (isNaN(n)) return '—';
    return (n >= 0 ? '+' : '') + n.toFixed(1) + '%';
}

function openCompanyDetailModal(symbol) {
    const overlay = document.getElementById('companyDetailModal');
    overlay.style.display = 'flex';
    document.body.style.overflow = 'hidden';

    // Reset header
    document.getElementById('cdmSymbol').textContent = symbol;
    document.getElementById('cdmName').textContent = '';
    document.getElementById('cdmBadge').textContent = '';
    document.getElementById('cdmBadge').className = 'cdm-signal-badge';
    document.getElementById('cdmScore').textContent = '';

    // Reset to Overview tab
    document.querySelectorAll('.cdm-tab-btn').forEach(b => b.classList.remove('active'));
    document.querySelector('.cdm-tab-btn[data-tab="overview"]').classList.add('active');
    document.querySelectorAll('.cdm-section').forEach(s => s.classList.remove('active'));
    document.getElementById('cdm-overview').classList.add('active');
    document.getElementById('cdm-overview').innerHTML = '<div class="cdm-loading">Loading…</div>';
    ['financials','holdings','dividends','filings','price'].forEach(t => {
        document.getElementById('cdm-' + t).innerHTML = '';
    });

    // Destroy stale charts
    Object.keys(_cdmCharts).forEach(k => _destroyCdmChart(k));

    if (_cdmCache[symbol]) {
        _renderCdmModal(symbol, _cdmCache[symbol]);
        return;
    }

    fetch('/api/company-detail/' + encodeURIComponent(symbol))
        .then(r => r.json())
        .then(data => {
            _cdmCache[symbol] = data;
            _renderCdmModal(symbol, data);
        })
        .catch(err => {
            document.getElementById('cdm-overview').innerHTML =
                '<div class="cdm-no-data">Failed to load company data: ' + escapeHtml(String(err)) + '</div>';
        });
}

function closeCompanyDetailModal() {
    document.getElementById('companyDetailModal').style.display = 'none';
    document.body.style.overflow = '';
}

function _renderCdmModal(symbol, data) {
    const profile = data.profile || {};
    const sig = data.latest_signal;

    // Header
    document.getElementById('cdmSymbol').textContent = symbol;
    document.getElementById('cdmName').textContent = profile.company_name || '';
    if (sig) {
        const badgeEl = document.getElementById('cdmBadge');
        badgeEl.textContent = (sig.signal_type || '').replace(/_/g,' ');
        const clsMap = { 'STRONG_BUY': 'cdm-buy-strong', 'BUY': 'cdm-buy', 'HOLD': 'cdm-hold', 'WATCH': 'cdm-watch', 'SELL': 'cdm-sell' };
        badgeEl.className = 'cdm-signal-badge ' + (clsMap[sig.signal_type] || '');
        document.getElementById('cdmScore').textContent = sig.score.toFixed(1) + ' pts';
    }

    _renderCdmOverview(symbol, data);
}

// ── Overview tab ─────────────────────────────────────────────────────────────
function _renderCdmOverview(symbol, data) {
    const el = document.getElementById('cdm-overview');
    const profile = data.profile || {};
    const sig = data.latest_signal;
    const trend = (data.signal_trend || []).slice().reverse(); // oldest first for chart

    let html = '';

    // Profile row
    const pItems = [
        ['Sector',      profile.sector],
        ['Industry',    profile.industry],
        ['Market Cap',  profile.market_cap_crores ? '₹' + parseFloat(profile.market_cap_crores).toFixed(0) + ' Cr' : null],
        ['Exchange',    profile.exchange],
        ['BSE Code',    profile.bse_code],
        ['NSE Symbol',  profile.nse_code],
        ['ISIN',        profile.isin],
        ['Face Value',  profile.face_value ? '₹' + profile.face_value : null],
    ].filter(([,v]) => v);

    if (pItems.length) {
        html += '<div class="cdm-profile-grid">' +
            pItems.map(([l,v]) =>
                `<div class="cdm-profile-item"><div class="cdm-profile-label">${l}</div><div class="cdm-profile-value">${escapeHtml(String(v))}</div></div>`
            ).join('') + '</div>';
    }

    // Signal details
    if (sig) {
        const boosters = (sig.triggers_detail || {}).boosters || [];
        if (boosters.length) {
            html += boosterBadgesHtml(boosters);
        }
        html += '<div class="cdm-section-title">Signal Components</div>';
        // Enrich sig with any fields that only live in triggers_detail
        // (so componentBars() sees shareholding, price_momentum, boosters, errors)
        const _td = sig.triggers_detail || {};
        const sigEnriched = Object.assign({}, sig, {
            shareholding:   sig.shareholding   !== undefined ? sig.shareholding   : (_td.shareholding   || 0),
            price_momentum: sig.price_momentum !== undefined ? sig.price_momentum : (_td.price_momentum || 0),
            boosters:       sig.boosters       !== undefined ? sig.boosters       : (_td.boosters       || []),
            errors:         sig.errors         !== undefined ? sig.errors         : (_td.errors         || []),
        });
        html += componentBars(sigEnriched);

        if (sig.prediction || sig.timeline) {
            html += `<div class="cdm-profile-grid">`;
            if (sig.prediction) html += `<div class="cdm-profile-item"><div class="cdm-profile-label">Prediction</div><div class="cdm-profile-value">${escapeHtml(sig.prediction)}</div></div>`;
            if (sig.timeline)   html += `<div class="cdm-profile-item"><div class="cdm-profile-label">Timeline</div><div class="cdm-profile-value">${escapeHtml(sig.timeline)}</div></div>`;
            html += '</div>';
        }

        // Triggers
        const td = sig.triggers_detail || {};
        const triggersList = (td.reasons || td.triggered_rules || []);
        if (triggersList.length) {
            html += '<div class="cdm-section-title">Trigger Reasons</div>' +
                '<div class="cdm-triggers-list">' +
                triggersList.map(t => `<span class="cdm-trigger-pill">${escapeHtml(String(t))}</span>`).join('') +
                '</div>';
        }
    } else {
        html += '<div class="cdm-no-data">No signal data available for this symbol.</div>';
    }

    el.innerHTML = html;

    // Score trend chart
    if (trend.length > 1) {
        const chartWrap = document.createElement('div');
        chartWrap.className = 'cdm-chart-wrap';
        chartWrap.innerHTML = '<div class="cdm-chart-title">Signal Score Trend (last 30)</div><canvas id="cdmScoreTrendChart"></canvas>';
        el.appendChild(chartWrap);

        const canvas = document.getElementById('cdmScoreTrendChart');
        _destroyCdmChart('scoreTrend');
        _cdmCharts['scoreTrend'] = new Chart(canvas.getContext('2d'), {
            type: 'line',
            data: {
                labels: trend.map(r => r.signal_time ? r.signal_time.slice(0,11) : ''),
                datasets: [{
                    label: 'Score',
                    data: trend.map(r => r.score),
                    borderColor: '#3b82f6',
                    backgroundColor: 'rgba(59,130,246,0.1)',
                    borderWidth: 2,
                    pointRadius: 3,
                    fill: true,
                    tension: 0.3,
                }]
            },
            options: {
                responsive: true,
                plugins: { legend: { display: false } },
                scales: {
                    x: { ticks: { color: '#64748b', maxRotation: 45, font: { size: 10 } }, grid: { color: '#1e293b' } },
                    y: { ticks: { color: '#64748b', font: { size: 10 } }, grid: { color: '#1e293b' }, min: 0, max: 100 },
                }
            }
        });
    }
}

// ── Financials tab ────────────────────────────────────────────────────────────
function _renderCdmFinancials(symbol, data) {
    const el = document.getElementById('cdm-financials');
    const allFinancialRows = data.financials || [];
    const quarterlyRows = allFinancialRows.filter(r => {
        const quarter = (r.quarter || '').trim();
        const reportingType = (r.reporting_type || '').toLowerCase();
        return quarter || reportingType.includes('quarter');
    });
    const financialRows = quarterlyRows.length ? quarterlyRows : allFinancialRows;

    if (!financialRows.length) {
        el.innerHTML = '<div class="cdm-no-data">No financial results data available yet.</div>';
        return;
    }
    el.innerHTML = '';

    const defaultRange = financialRows.length > 12 ? '12' : financialRows.length > 8 ? '8' : 'all';
    const toolbar = document.createElement('div');
    toolbar.className = 'cdm-financial-toolbar';
    toolbar.innerHTML = `
        <div class="cdm-section-title">Quarterly Details</div>
        <div class="cdm-range-toggle" role="tablist" aria-label="Financial history range">
            <button type="button" class="cdm-range-btn" data-range="8">8Q</button>
            <button type="button" class="cdm-range-btn" data-range="12">12Q</button>
            <button type="button" class="cdm-range-btn" data-range="all">All</button>
        </div>`;
    el.appendChild(toolbar);

    const chartsHost = document.createElement('div');
    const tableHost = document.createElement('div');
    el.appendChild(chartsHost);
    el.appendChild(tableHost);

    function getVisibleRows(range) {
        if (range === 'all') return financialRows.slice();
        const maxRows = parseInt(range, 10);
        if (Number.isNaN(maxRows)) return financialRows.slice();
        return financialRows.slice(0, maxRows);
    }

    function renderRange(range) {
        const visibleRows = getVisibleRows(range);
        const chartRows = visibleRows.slice().reverse();
        const labels = chartRows.map(r => (r.quarter || '') + ' ' + (r.fiscal_year || r.period_end || ''));
        const revenues = chartRows.map(r => r.revenue);
        const profits = chartRows.map(r => r.net_profit);
        const epsList = chartRows.map(r => r.eps);

        toolbar.querySelectorAll('.cdm-range-btn').forEach(btn => {
            btn.classList.toggle('active', btn.dataset.range === range);
        });

        chartsHost.innerHTML = `
            <div class="cdm-charts-row">
                <div class="cdm-chart-wrap">
                    <div class="cdm-chart-title">Revenue &amp; Net Profit (${range === 'all' ? visibleRows.length : range})</div>
                    <canvas id="cdmFinRevChart"></canvas>
                </div>
                <div class="cdm-chart-wrap">
                    <div class="cdm-chart-title">EPS Trend (${range === 'all' ? visibleRows.length : range})</div>
                    <canvas id="cdmFinEpsChart"></canvas>
                </div>
            </div>`;

        _destroyCdmChart('finRev');
        _cdmCharts['finRev'] = new Chart(document.getElementById('cdmFinRevChart').getContext('2d'), {
            type: 'bar',
            data: {
                labels,
                datasets: [
                    { label: 'Revenue', data: revenues, backgroundColor: 'rgba(59,130,246,0.6)', borderColor: '#3b82f6', borderWidth: 1 },
                    { label: 'Net Profit', data: profits, backgroundColor: 'rgba(16,185,129,0.6)', borderColor: '#10b981', borderWidth: 1 },
                ]
            },
            options: {
                responsive: true,
                plugins: { legend: { labels: { color: '#94a3b8', font: { size: 11 } } } },
                scales: {
                    x: { ticks: { color: '#64748b', font: { size: 10 } }, grid: { color: '#1e293b' } },
                    y: { ticks: { color: '#64748b', font: { size: 10 } }, grid: { color: '#1e293b' } },
                }
            }
        });

        _destroyCdmChart('finEps');
        _cdmCharts['finEps'] = new Chart(document.getElementById('cdmFinEpsChart').getContext('2d'), {
            type: 'line',
            data: {
                labels,
                datasets: [{
                    label: 'EPS', data: epsList, borderColor: '#f59e0b',
                    backgroundColor: 'rgba(245,158,11,0.1)', borderWidth: 2,
                    pointRadius: 4, fill: true, tension: 0.3,
                }]
            },
            options: {
                responsive: true,
                plugins: { legend: { labels: { color: '#94a3b8', font: { size: 11 } } } },
                scales: {
                    x: { ticks: { color: '#64748b', font: { size: 10 } }, grid: { color: '#1e293b' } },
                    y: { ticks: { color: '#64748b', font: { size: 10 } }, grid: { color: '#1e293b' } },
                }
            }
        });

        tableHost.innerHTML = `<div class="cdm-table-wrap"><table class="cdm-table">
            <thead><tr>
                <th>Period</th><th>Type</th>
                <th class="cdm-num">Revenue (Cr)</th><th class="cdm-num">Net Profit (Cr)</th>
                <th class="cdm-num">EPS</th><th class="cdm-num">Op Margin%</th>
                <th class="cdm-num">Net Margin%</th><th class="cdm-num">ROE%</th>
                <th class="cdm-num">D/E</th>
            </tr></thead>
            <tbody>${visibleRows.map(r => `<tr>
                <td>${escapeHtml(r.period_end || '')}</td>
                <td>${escapeHtml((r.quarter || '') + ' ' + (r.reporting_type || ''))}</td>
                <td class="cdm-num">${_cdmFmt(r.revenue, 2)}</td>
                <td class="cdm-num ${r.net_profit >= 0 ? 'cdm-pos' : 'cdm-neg'}">${_cdmFmt(r.net_profit, 2)}</td>
                <td class="cdm-num">${_cdmFmt(r.eps, 2)}</td>
                <td class="cdm-num">${_cdmFmt(r.operating_margin)}%</td>
                <td class="cdm-num">${_cdmFmt(r.net_margin)}%</td>
                <td class="cdm-num">${_cdmFmt(r.roe)}%</td>
                <td class="cdm-num">${_cdmFmt(r.debt_to_equity, 2)}</td>
            </tr>`).join('')}</tbody>
        </table></div>`;
    }

    toolbar.querySelectorAll('.cdm-range-btn').forEach(btn => {
        btn.addEventListener('click', () => renderRange(btn.dataset.range || 'all'));
    });

    renderRange(defaultRange);

    // Annual CAGR data if available
    const annual = data.annual || [];
    if (annual.length) {
        const annDiv = document.createElement('div');
        annDiv.innerHTML = `<div class="cdm-section-title">Annual Performance</div>
        <div class="cdm-table-wrap"><table class="cdm-table">
            <thead><tr>
                <th>FY</th>
                <th class="cdm-num">Revenue (Cr)</th><th class="cdm-num">Rev CAGR 3yr%</th>
                <th class="cdm-num">Profit (Cr)</th><th class="cdm-num">Profit CAGR 3yr%</th>
                <th class="cdm-num">EPS</th><th class="cdm-num">Div/Share</th>
            </tr></thead>
            <tbody>${annual.map(r => `<tr>
                <td>${escapeHtml(String(r.fiscal_year || ''))}</td>
                <td class="cdm-num">${_cdmFmt(r.revenue, 2)}</td>
                <td class="cdm-num ${_cdmColor(r.revenue_cagr_3yr)}">${_cdmPct(r.revenue_cagr_3yr)}</td>
                <td class="cdm-num">${_cdmFmt(r.profit, 2)}</td>
                <td class="cdm-num ${_cdmColor(r.profit_cagr_3yr)}">${_cdmPct(r.profit_cagr_3yr)}</td>
                <td class="cdm-num">${_cdmFmt(r.eps, 2)}</td>
                <td class="cdm-num">${r.dividend_per_share ? '₹' + _cdmFmt(r.dividend_per_share, 2) : '—'}</td>
            </tr>`).join('')}</tbody>
        </table></div>`;
        el.appendChild(annDiv);
    }
}

// ── Holdings & Insider tab ────────────────────────────────────────────────────
function _renderCdmHoldings(symbol, data) {
    const el = document.getElementById('cdm-holdings');
    el.innerHTML = '';

    const snap = data.holdings_snapshot;
    const history = data.holdings_history || [];
    const insiders = data.insider_recent || [];

    // Holdings snapshot donut
    const holdingDiv = document.createElement('div');
    holdingDiv.className = 'cdm-holdings-row';

    const donutWrap = document.createElement('div');
    donutWrap.className = 'cdm-holdings-chart-wrap';

    if (snap && (snap.fii !== null || snap.dii !== null || snap.promoter !== null)) {
        const fii = snap.fii || 0, dii = snap.dii || 0, promo = snap.promoter || 0;
        const pub = Math.max(0, 100 - fii - dii - promo);
        donutWrap.innerHTML = `<div class="cdm-chart-title">Current Shareholding Pattern</div>
            <canvas id="cdmHoldDonut"></canvas>
            <div class="cdm-holdings-legend">
                <div class="cdm-legend-item"><span class="cdm-legend-dot" style="background:#3b82f6"></span>Promoter: ${_cdmFmt(promo)}%</div>
                <div class="cdm-legend-item"><span class="cdm-legend-dot" style="background:#10b981"></span>FII: ${_cdmFmt(fii)}%</div>
                <div class="cdm-legend-item"><span class="cdm-legend-dot" style="background:#f59e0b"></span>DII: ${_cdmFmt(dii)}%</div>
                <div class="cdm-legend-item"><span class="cdm-legend-dot" style="background:#64748b"></span>Public: ${_cdmFmt(pub)}%</div>
            </div>
            <div style="font-size:0.7rem;color:#64748b;margin-top:6px">As of: ${escapeHtml(snap.as_of || '')}</div>`;
        holdingDiv.appendChild(donutWrap);
        el.appendChild(holdingDiv);

        _destroyCdmChart('holdDonut');
        _cdmCharts['holdDonut'] = new Chart(document.getElementById('cdmHoldDonut').getContext('2d'), {
            type: 'doughnut',
            data: {
                labels: ['Promoter', 'FII', 'DII', 'Public'],
                datasets: [{ data: [promo, fii, dii, pub], backgroundColor: ['#3b82f6','#10b981','#f59e0b','#475569'], borderWidth: 0 }]
            },
            options: {
                responsive: true,
                plugins: {
                    legend: { display: false },
                    tooltip: { callbacks: { label: ctx => ctx.label + ': ' + ctx.parsed.toFixed(1) + '%' } },
                }
            }
        });
    } else {
        donutWrap.innerHTML = '<div class="cdm-no-data">No shareholding data available.</div>';
        holdingDiv.appendChild(donutWrap);
        el.appendChild(holdingDiv);
    }

    // Shareholding history multi-line chart (Promoter / FII / DII / Public)
    if (history.length > 0) {
        const trendWrap = document.createElement('div');
        trendWrap.className = 'cdm-chart-wrap';
        trendWrap.style.marginTop = '14px';

        // Build change summary if we have >= 2 data points
        let changeSummary = '';
        if (history.length >= 2) {
            const first = history[0], last = history[history.length - 1];
            const _delta = (key) => {
                const v1 = first[key], v2 = last[key];
                if (v1 == null || v2 == null) return null;
                return (v2 - v1).toFixed(2);
            };
            const _deltaHtml = (label, d) => {
                if (d === null) return '';
                const num = parseFloat(d);
                const cls = num > 0 ? 'cdm-pos' : num < 0 ? 'cdm-neg' : '';
                const sign = num > 0 ? '+' : '';
                return `<span style="margin-right:12px"><b>${label}:</b> <span class="${cls}">${sign}${d}%</span></span>`;
            };
            changeSummary = `<div style="font-size:0.72rem;color:#94a3b8;margin-bottom:6px">
                Change (${escapeHtml(first.date ? first.date.slice(0,10) : '')} → ${escapeHtml(last.date ? last.date.slice(0,10) : '')}):
                ${_deltaHtml('Promoter', _delta('promoter'))}
                ${_deltaHtml('FII', _delta('fii'))}
                ${_deltaHtml('DII', _delta('dii'))}
            </div>`;
        }

        const titleSuffix = history.length === 1 ? ' (single filing)' : ` (${history.length} filings)`;
        trendWrap.innerHTML = `<div class="cdm-chart-title">Shareholding History${titleSuffix}</div>${changeSummary}<canvas id="cdmShpTrend"></canvas>`;
        el.appendChild(trendWrap);

        const labels = history.map(r => r.date ? r.date.slice(0, 10) : '');
        const mkDs = (label, key, color, fill) => ({
            label,
            data: history.map(r => r[key]),
            borderColor: color,
            backgroundColor: fill,
            borderWidth: 2,
            pointRadius: history.length <= 6 ? 4 : 2,
            spanGaps: true,
            tension: 0.3,
            fill: false,
        });

        _destroyCdmChart('shpTrend');
        _cdmCharts['shpTrend'] = new Chart(document.getElementById('cdmShpTrend').getContext('2d'), {
            type: 'line',
            data: {
                labels,
                datasets: [
                    mkDs('Promoter', 'promoter', '#3b82f6', 'rgba(59,130,246,0.07)'),
                    mkDs('FII',      'fii',      '#10b981', 'rgba(16,185,129,0.07)'),
                    mkDs('DII',      'dii',      '#f59e0b', 'rgba(245,158,11,0.07)'),
                    mkDs('Public',   'public',   '#64748b', 'rgba(100,116,139,0.07)'),
                ]
            },
            options: {
                responsive: true,
                interaction: { mode: 'index', intersect: false },
                plugins: {
                    legend: {
                        display: true,
                        labels: { color: '#94a3b8', font: { size: 11 }, boxWidth: 12 }
                    },
                    tooltip: {
                        callbacks: {
                            label: ctx => ctx.dataset.label + ': ' + (ctx.parsed.y != null ? ctx.parsed.y.toFixed(2) + '%' : '—')
                        }
                    }
                },
                scales: {
                    x: { ticks: { color: '#64748b', font: { size: 10 }, maxRotation: 45 }, grid: { color: '#1e293b' } },
                    y: {
                        ticks: { color: '#64748b', font: { size: 10 }, callback: v => v + '%' },
                        grid: { color: '#1e293b' },
                        min: 0, max: 100,
                    },
                }
            }
        });
    }

    // Insider trades table
    const insiderDiv = document.createElement('div');
    if (insiders.length) {
        insiderDiv.innerHTML = `<div class="cdm-section-title">Recent Insider Activity</div>
        <div class="cdm-table-wrap"><table class="cdm-table">
            <thead><tr>
                <th>Date</th><th>Title</th>
                <th class="cdm-num">Buys</th><th class="cdm-num">Buy Value</th>
                <th class="cdm-num">Sells</th><th class="cdm-num">Sell Value</th>
            </tr></thead>
            <tbody>${insiders.map(r => `<tr>
                <td style="white-space:nowrap">${escapeHtml(r.date || '')}</td>
                <td style="max-width:300px;overflow:hidden;text-overflow:ellipsis">${escapeHtml(r.title || '')}</td>
                <td class="cdm-num cdm-pos">${r.buys || 0}</td>
                <td class="cdm-num">${r.buy_value ? _cdmFmtCr(r.buy_value) : '—'}</td>
                <td class="cdm-num cdm-neg">${r.sells || 0}</td>
                <td class="cdm-num">${r.sell_value ? _cdmFmtCr(r.sell_value) : '—'}</td>
            </tr>`).join('')}</tbody>
        </table></div>`;
    } else {
        insiderDiv.innerHTML = '<div class="cdm-section-title">Insider Activity</div><div class="cdm-no-data">No insider trading activity recorded.</div>';
    }
    el.appendChild(insiderDiv);
}

// ── Dividends tab ─────────────────────────────────────────────────────────────
function _renderCdmDividends(symbol, data) {
    const el = document.getElementById('cdm-dividends');
    el.innerHTML = '';

    const divAnnual = data.dividends_annual || [];
    const divSnap   = data.dividends || [];

    if (!divAnnual.length && !divSnap.length) {
        el.innerHTML = '<div class="cdm-no-data">No dividend data recorded for this company.</div>';
        return;
    }

    // Annual DPS chart
    if (divAnnual.length > 1) {
        const annRev = divAnnual.slice().reverse();
        const chartWrap = document.createElement('div');
        chartWrap.className = 'cdm-chart-wrap';
        chartWrap.innerHTML = '<div class="cdm-chart-title">Dividend Per Share History (Annual)</div><canvas id="cdmDivChart"></canvas>';
        el.appendChild(chartWrap);

        _destroyCdmChart('divChart');
        _cdmCharts['divChart'] = new Chart(document.getElementById('cdmDivChart').getContext('2d'), {
            type: 'bar',
            data: {
                labels: annRev.map(r => 'FY' + r.fiscal_year),
                datasets: [{ label: '₹ per share', data: annRev.map(r => r.dps), backgroundColor: 'rgba(139,92,246,0.6)', borderColor: '#8b5cf6', borderWidth: 1 }]
            },
            options: {
                responsive: true,
                plugins: { legend: { labels: { color: '#94a3b8' } } },
                scales: {
                    x: { ticks: { color: '#64748b', font: { size: 10 } }, grid: { color: '#1e293b' } },
                    y: { ticks: { color: '#64748b', font: { size: 10 } }, grid: { color: '#1e293b' } },
                }
            }
        });
    }

    if (divAnnual.length) {
        const annDiv = document.createElement('div');
        annDiv.innerHTML = `<div class="cdm-section-title">Annual Dividend Per Share</div>
        <div class="cdm-table-wrap"><table class="cdm-table">
            <thead><tr><th>Fiscal Year</th><th class="cdm-num">DPS (₹)</th></tr></thead>
            <tbody>${divAnnual.map(r => `<tr><td>FY${r.fiscal_year}</td><td class="cdm-num">₹${_cdmFmt(r.dps, 2)}</td></tr>`).join('')}</tbody>
        </table></div>`;
        el.appendChild(annDiv);
    }

    if (divSnap.length) {
        const snapDiv = document.createElement('div');
        snapDiv.innerHTML = `<div class="cdm-section-title">Dividend Announcements</div>
        <div class="cdm-table-wrap"><table class="cdm-table">
            <thead><tr><th>Date</th><th>Title</th><th class="cdm-num">Amount</th><th>Ex-Date</th></tr></thead>
            <tbody>${divSnap.map(r => `<tr>
                <td style="white-space:nowrap">${escapeHtml(r.date || '')}</td>
                <td>
                    <div>${escapeHtml(r.title || '')}</div>
                    ${r.corporate_action ? `<div class="cdm-inline-subnote">${escapeHtml(r.corporate_action)}</div>` : ''}
                </td>
                <td class="cdm-num">${(r.amount && r.amount > 0) ? '₹' + _cdmFmt(r.amount, 2) : '—'}</td>
                <td>
                    <div>${escapeHtml(r.ex_date || '—')}</div>
                    ${r.ex_date_added_later ? '<div class="cdm-inline-note">Ex-date added later</div>' : ''}
                </td>
            </tr>`).join('')}</tbody>
        </table></div>`;
        el.appendChild(snapDiv);
    }
}

// ── Filings tab ───────────────────────────────────────────────────────────────
function _renderCdmFilings(symbol, data) {
    const el = document.getElementById('cdm-filings');
    el.innerHTML = '<div class="cdm-loading">Loading filings…</div>';

    fetch('/api/entries/' + encodeURIComponent(symbol))
        .then(r => r.json())
        .then(entries => {
            if (!Array.isArray(entries) || !entries.length) {
                el.innerHTML = '<div class="cdm-no-data">No filings found for this symbol.</div>';
                return;
            }
            el.innerHTML = _renderGroupedFilings(entries, 'card');
        })
        .catch(() => {
            el.innerHTML = '<div class="cdm-no-data">Could not load filings.</div>';
        });
}

// ── Price Chart tab ───────────────────────────────────────────────────────────
const _priceCache = {};

function _loadCdmPrice(symbol) {
    const el = document.getElementById('cdm-price');
    if (_priceCache[symbol]) { _renderCdmPrice(symbol, _priceCache[symbol]); return; }
    el.innerHTML = '<div class="cdm-loading">Loading price data\u2026</div>';
    fetch('/api/price-history/' + encodeURIComponent(symbol))
        .then(r => r.json())
        .then(data => { _priceCache[symbol] = data; _renderCdmPrice(symbol, data); })
        .catch(() => { el.innerHTML = '<div class="cdm-no-data">Failed to load price data.</div>'; });
}

function _fmtVol(v) {
    if (!v) return '\u2014';
    if (v >= 1e7) return (v / 1e7).toFixed(2) + '\u00a0Cr';
    if (v >= 1e5) return (v / 1e5).toFixed(1) + '\u00a0L';
    return v.toLocaleString();
}

function _renderCdmPrice(symbol, data) {
    const el = document.getElementById('cdm-price');
    const allRows = (data.rows || []).filter(r => r.close !== null);
    if (!allRows.length) {
        el.innerHTML = '<div class="cdm-no-data">No EOD price data yet. Data is collected daily after 18:30\u00a0IST.</div>';
        return;
    }

    const PERIODS = [
        { label: '1D', n: 1 },   { label: '2D', n: 2 },
        { label: '3D', n: 3 },   { label: '4D', n: 4 },
        { label: '5D', n: 5 },   { label: '1W', n: 7 },
        { label: '15D', n: 15 }, { label: '1M', n: 22 },
        { label: '2M', n: 44 },  { label: '3M', n: 66 },
        { label: '6M', n: 130 }, { label: '1Y', n: 252 },
        { label: '2Y', n: 504 }, { label: '3Y', n: 756 },
        { label: '5Y', n: 1260 },
    ];

    const latest = allRows[allRows.length - 1];
    const isUp = (latest.pct_change || 0) >= 0;
    const cc = isUp ? '#10b981' : '#ef4444';
    const sign = isUp ? '+' : '';
    const hiArr = allRows.map(r => r.high).filter(v => v != null);
    const loArr = allRows.map(r => r.low).filter(v => v > 0);
    const w52h = hiArr.length ? Math.max(...hiArr) : null;
    const w52l = loArr.length ? Math.min(...loArr) : null;
    const delivTitle = latest.delivery_pct != null
        ? (latest.delivery_pct >= 50 ? 'Long-term buying dominant' : 'Mostly intraday trading') : '';

    el.innerHTML = `<div class="cdm-price-header">
  <div class="cdm-price-current">
    <span class="cdm-price-value">\u20b9${_cdmFmt(latest.close, 2)}</span>
    <span class="cdm-price-change" style="color:${cc}">${sign}${_cdmFmt(latest.pct_change, 2)}%</span>
    <span class="cdm-price-date">${latest.date}</span>
  </div>
  <div class="cdm-price-stats-grid">
    <div class="cdm-price-stat"><span class="cdm-price-stat-l">Open</span><span class="cdm-price-stat-v">\u20b9${_cdmFmt(latest.open,2)}</span></div>
    <div class="cdm-price-stat"><span class="cdm-price-stat-l">High</span><span class="cdm-price-stat-v cdm-pos">\u20b9${_cdmFmt(latest.high,2)}</span></div>
    <div class="cdm-price-stat"><span class="cdm-price-stat-l">Low</span><span class="cdm-price-stat-v cdm-neg">\u20b9${_cdmFmt(latest.low,2)}</span></div>
    <div class="cdm-price-stat"><span class="cdm-price-stat-l">Prev Close</span><span class="cdm-price-stat-v">\u20b9${_cdmFmt(latest.prev_close,2)}</span></div>
    <div class="cdm-price-stat"><span class="cdm-price-stat-l">Volume</span><span class="cdm-price-stat-v">${_fmtVol(latest.volume)}</span></div>
    <div class="cdm-price-stat"><span class="cdm-price-stat-l">Delivery %</span><span class="cdm-price-stat-v" title="${delivTitle}">${latest.delivery_pct != null ? _cdmFmt(latest.delivery_pct,1)+'%' : '\u2014'}</span></div>
    <div class="cdm-price-stat"><span class="cdm-price-stat-l">Turnover</span><span class="cdm-price-stat-v">${latest.turnover_crores ? '\u20b9'+_cdmFmt(latest.turnover_crores,1)+'\u00a0Cr' : '\u2014'}</span></div>
    <div class="cdm-price-stat"><span class="cdm-price-stat-l">52W High*</span><span class="cdm-price-stat-v cdm-pos">${w52h ? '\u20b9'+_cdmFmt(w52h,2) : '\u2014'}</span></div>
    <div class="cdm-price-stat"><span class="cdm-price-stat-l">52W Low*</span><span class="cdm-price-stat-v cdm-neg">${w52l ? '\u20b9'+_cdmFmt(w52l,2) : '\u2014'}</span></div>
  </div>
  <div style="font-size:0.65rem;color:#94a3b8;margin-top:8px">* Based on available data (${allRows.length} trading days)</div>
</div>
<div class="cdm-price-period-bar" id="cdmPricePeriodBar"></div>
<div class="cdm-chart-wrap cdm-price-chart-wrap" style="margin-top:10px"><canvas id="cdmPriceChart"></canvas></div>
<div style="margin-top:8px;margin-bottom:2px;display:flex;align-items:center;gap:12px;font-size:0.68rem;color:#94a3b8;flex-wrap:wrap">
  <span style="font-weight:600;color:#cbd5e1">Volume</span>
  <span style="display:flex;align-items:center;gap:4px"><span style="display:inline-block;width:10px;height:10px;border-radius:2px;background:rgba(16,185,129,0.7)"></span>Price up day</span>
  <span style="display:flex;align-items:center;gap:4px"><span style="display:inline-block;width:10px;height:10px;border-radius:2px;background:rgba(239,68,68,0.7)"></span>Price down day</span>
  <span style="color:#475569;font-style:italic">(bar color = price direction, not volume)</span>
</div>
<div class="cdm-chart-wrap cdm-vol-chart-wrap" style="margin-top:2px"><canvas id="cdmVolChart"></canvas></div>
<div id="cdmPriceTableWrap" style="margin-top:12px"></div>`;

    // Period buttons
    const periodBar = document.getElementById('cdmPricePeriodBar');
    PERIODS.forEach(p => {
        const ok = allRows.length >= p.n;
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'cdm-price-period-btn';
        btn.textContent = p.label;
        btn.disabled = !ok;
        btn.dataset.n = p.n;
        periodBar.appendChild(btn);
    });

    function renderPeriod(n) {
        const subset = allRows.slice(-n);
        const labels = subset.map(r => r.date);
        const closes = subset.map(r => r.close);
        const volumes = subset.map(r => r.volume || 0);
        const upOverall = closes.length < 2 || closes[closes.length - 1] >= closes[0];
        const lc = upOverall ? '#10b981' : '#ef4444';
        const fc = upOverall ? 'rgba(16,185,129,0.12)' : 'rgba(239,68,68,0.12)';
        const pts = subset.length <= 7 ? 5 : subset.length <= 20 ? 3 : 0;

        _destroyCdmChart('priceChart');
        _cdmCharts['priceChart'] = new Chart(document.getElementById('cdmPriceChart').getContext('2d'), {
            type: 'line',
            data: {
                labels,
                datasets: [{ label: '\u20b9 Close', data: closes, borderColor: lc, backgroundColor: fc,
                    borderWidth: 2.5, pointRadius: pts, fill: true, tension: 0.2 }]
            },
            options: {
                responsive: true,
                interaction: { mode: 'index', intersect: false },
                plugins: {
                    legend: { display: false },
                    tooltip: { callbacks: { label: ctx => '\u20b9' + ctx.parsed.y.toFixed(2) } }
                },
                scales: {
                    x: { ticks: { color: '#64748b', font: { size: 10 }, maxRotation: 45, maxTicksLimit: 12 }, grid: { color: '#1e293b' } },
                    y: { ticks: { color: '#64748b', font: { size: 10 }, callback: v => '\u20b9' + v.toLocaleString() }, grid: { color: '#1e293b' } },
                }
            }
        });

        _destroyCdmChart('volChart');
        _cdmCharts['volChart'] = new Chart(document.getElementById('cdmVolChart').getContext('2d'), {
            type: 'bar',
            data: {
                labels,
                datasets: [{ label: 'Volume', data: volumes,
                    backgroundColor: subset.map(r => (r.pct_change || 0) >= 0 ? 'rgba(16,185,129,0.55)' : 'rgba(239,68,68,0.55)'),
                    borderWidth: 0 }]
            },
            options: {
                responsive: true,
                interaction: { mode: 'index', intersect: false },
                plugins: {
                    legend: { display: false },
                    tooltip: { callbacks: {
                        title: items => items[0].label,
                        label: ctx => {
                            const v = ctx.parsed.y;
                            const r = subset[ctx.dataIndex];
                            const dir = (r.pct_change || 0) >= 0 ? '\u25b2' : '\u25bc';
                            const pct = r.pct_change != null ? ' (price ' + dir + ' ' + Math.abs(r.pct_change).toFixed(2) + '%)' : '';
                            return 'Vol: ' + (v >= 1e7 ? (v/1e7).toFixed(2)+'Cr' : v >= 1e5 ? (v/1e5).toFixed(2)+'L' : v) + pct;
                        }
                    }}
                },
                scales: {
                    x: { display: true, ticks: { color: '#64748b', font: { size: 9 }, maxRotation: 45, maxTicksLimit: 10 }, grid: { display: false } },
                    y: { grid: { color: '#1e293b' } }
                }
            }
        });

        // OHLCV table for short periods
        const tw = document.getElementById('cdmPriceTableWrap');
        if (subset.length <= 30) {
            const rev = subset.slice().reverse();
            tw.innerHTML = `<div class="cdm-section-title">OHLCV Details</div>
            <div class="cdm-table-wrap"><table class="cdm-table">
              <thead><tr>
                <th>Date</th><th class="cdm-num">Open</th><th class="cdm-num">High</th>
                <th class="cdm-num">Low</th><th class="cdm-num">Close</th>
                <th class="cdm-num">Chg%</th><th class="cdm-num">Volume</th>
                <th class="cdm-num">Delivery%</th>
              </tr></thead>
              <tbody>${rev.map(r => {
                const up = (r.pct_change || 0) >= 0;
                const dh = r.delivery_pct != null ? (r.delivery_pct >= 50 ? 'Long-term buying' : 'Mostly intraday') : '';
                return `<tr>
                  <td style="white-space:nowrap">${r.date}</td>
                  <td class="cdm-num">\u20b9${_cdmFmt(r.open,2)}</td>
                  <td class="cdm-num cdm-pos">\u20b9${_cdmFmt(r.high,2)}</td>
                  <td class="cdm-num cdm-neg">\u20b9${_cdmFmt(r.low,2)}</td>
                  <td class="cdm-num" style="font-weight:600">\u20b9${_cdmFmt(r.close,2)}</td>
                  <td class="cdm-num ${up ? 'cdm-pos' : 'cdm-neg'}">${r.pct_change != null ? (up?'+':'') + _cdmFmt(r.pct_change,2)+'%' : '\u2014'}</td>
                  <td class="cdm-num">${_fmtVol(r.volume)}</td>
                  <td class="cdm-num" title="${dh}">${r.delivery_pct != null ? _cdmFmt(r.delivery_pct,1)+'%' : '\u2014'}</td>
                </tr>`;
              }).join('')}</tbody>
            </table></div>`;
        } else {
            tw.innerHTML = '';
        }

        periodBar.querySelectorAll('.cdm-price-period-btn').forEach(b => {
            b.classList.toggle('active', parseInt(b.dataset.n) === n);
        });
    }

    periodBar.addEventListener('click', e => {
        const btn = e.target.closest('.cdm-price-period-btn');
        if (!btn || btn.disabled) return;
        renderPeriod(parseInt(btn.dataset.n));
    });

    // Default: largest period ≤ 1M that has enough data, else whatever is available
    const defN = [...PERIODS].reverse().find(p => allRows.length >= p.n && p.n <= 22)?.n
        || PERIODS.find(p => allRows.length >= p.n)?.n || 1;
    renderPeriod(defN);
}

// ── Wire up CDM sub-tabs and close handlers (after DOM ready) ─────────────────
document.addEventListener('DOMContentLoaded', () => {
    const overlay = document.getElementById('companyDetailModal');

    // Close button
    document.getElementById('cdmClose').addEventListener('click', closeCompanyDetailModal);

    // Click outside modal box closes it
    overlay.addEventListener('click', e => {
        if (e.target === overlay) closeCompanyDetailModal();
    });

    // Escape key
    document.addEventListener('keydown', e => {
        if (e.key === 'Escape' && overlay.style.display !== 'none') closeCompanyDetailModal();
    });

    // Sub-tab switching
    document.getElementById('cdmTabs').addEventListener('click', e => {
        const btn = e.target.closest('.cdm-tab-btn');
        if (!btn) return;
        const tab = btn.dataset.tab;

        document.querySelectorAll('.cdm-tab-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        document.querySelectorAll('.cdm-section').forEach(s => s.classList.remove('active'));
        document.getElementById('cdm-' + tab).classList.add('active');

        // Lazy-render tab content
        const symbol = document.getElementById('cdmSymbol').textContent;
        const cached = _cdmCache[symbol];

        const sectionEl = document.getElementById('cdm-' + tab);
        if (sectionEl.innerHTML.trim() === '') {
            if (tab === 'price') {
                _loadCdmPrice(symbol);
            } else if (cached) {
                if (tab === 'financials') _renderCdmFinancials(symbol, cached);
                else if (tab === 'holdings') _renderCdmHoldings(symbol, cached);
                else if (tab === 'dividends') _renderCdmDividends(symbol, cached);
                else if (tab === 'filings') _renderCdmFilings(symbol, cached);
            }
        }
    });
});

// ─────────────────────────────────────────────────────────────────────────────
// Wire clear button for Alerts tab
document.addEventListener('DOMContentLoaded', () => {
    initNotifPrefsPanel();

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

    // ── Signal Scores: filter chips ───────────────────────────────────────────
    document.querySelectorAll('.sig-filter-chip').forEach(btn => {
        btn.addEventListener('click', () => {
            document.querySelectorAll('.sig-filter-chip').forEach(b => b.classList.remove('active'));
            const f = btn.dataset.filter;
            signalActiveFilters.clear();
            if (f) signalActiveFilters.add(f);
            btn.classList.add('active');
            paginationState.signalScores.page = 1;
            updateTableData('signalScores');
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
        if (btn.dataset.tab === 'upcoming-events') {
            btn.addEventListener('click', () => loadUpcomingEvents());
        }
    });

    // Refresh button inside Active Signals tab pane
    const asSection = document.getElementById('tab-active-signals');
    if (asSection) {
        const asRefresh = asSection.querySelector('.tab-refresh-btn');
        if (asRefresh) asRefresh.addEventListener('click', () => loadActiveSignals());
    }

    // Refresh button and days-input inside Upcoming Events tab pane
    const ueSection = document.getElementById('tab-upcoming-events');
    if (ueSection) {
        const ueRefresh = document.getElementById('upcomingEventsRefreshBtn');
        if (ueRefresh) ueRefresh.addEventListener('click', () => loadUpcomingEvents());
        const ueDays = document.getElementById('upcomingEventsDays');
        if (ueDays) ueDays.addEventListener('change', () => loadUpcomingEvents());

        const ueFilterType = document.getElementById('ueFilterType');
        if (ueFilterType) ueFilterType.addEventListener('change', () => {
            if (_lastUpcomingEventsData) renderUpcomingEvents(_lastUpcomingEventsData);
        });
        const ueFilterCompany = document.getElementById('ueFilterCompany');
        if (ueFilterCompany) ueFilterCompany.addEventListener('input', () => {
            if (_lastUpcomingEventsData) renderUpcomingEvents(_lastUpcomingEventsData);
        });
        const ueClearBtn = document.getElementById('ueClearFiltersBtn');
        if (ueClearBtn) ueClearBtn.addEventListener('click', () => {
            if (ueFilterType) ueFilterType.value = '';
            if (ueFilterCompany) ueFilterCompany.value = '';
            if (_lastUpcomingEventsData) renderUpcomingEvents(_lastUpcomingEventsData);
        });
    }

    const exportEventsRefresh = document.getElementById('exportEventsRefreshBtn');
    if (exportEventsRefresh) exportEventsRefresh.addEventListener('click', () => loadExportEvents());

    const exportFeedRefresh = document.getElementById('exportFeedRefreshBtn');
    if (exportFeedRefresh) exportFeedRefresh.addEventListener('click', () => loadExportFeedDigest());

    const exportFeedFrom = document.getElementById('exportFeedFromDate');
    const exportFeedTo = document.getElementById('exportFeedToDate');
    const today = todayIsoDate();
    if (exportFeedFrom && !exportFeedFrom.value) exportFeedFrom.value = today;
    if (exportFeedTo && !exportFeedTo.value) exportFeedTo.value = today;
    updateExportFeedCsvLink();
});

// ============================================================================
// UPCOMING EVENTS
// ============================================================================

let _lastUpcomingEventsData = null;

async function loadUpcomingEvents() {
    const container = document.getElementById('upcomingEventsContainer');
    const badge = document.getElementById('upcomingEventsTotalBadge');
    const lastRefEl = document.getElementById('upcomingEventsLastRefreshed');
    if (!container) return;

    const daysInput = document.getElementById('upcomingEventsDays');
    const days = Math.min(Math.max(parseInt((daysInput && daysInput.value) || '30', 10) || 30, 1), 60);

    container.innerHTML = '<div class="loading">Loading upcoming events\u2026</div>';
    if (badge) badge.textContent = '';

    try {
        const resp = await fetch(`${API.upcomingEvents}?days=${days}`);
        const data = await resp.json();
        if (data.error) throw new Error(data.error);
        if (lastRefEl) lastRefEl.textContent = 'Updated ' + new Date().toLocaleTimeString();
        _lastUpcomingEventsData = data;
        renderUpcomingEvents(data);
    } catch (e) {
        container.innerHTML = `<div class="as-empty">Error loading events: ${escapeHtml(e.message)}</div>`;
    }
}

function renderUpcomingEvents(data) {
    const container = document.getElementById('upcomingEventsContainer');
    const badge = document.getElementById('upcomingEventsTotalBadge');
    const clearBtn = document.getElementById('ueClearFiltersBtn');
    if (!container) return;

    const filterType    = (document.getElementById('ueFilterType')?.value || '').toLowerCase();
    const filterCompany = (document.getElementById('ueFilterCompany')?.value || '').toLowerCase().trim();
    const hasFilter = filterType || filterCompany;
    if (clearBtn) clearBtn.style.display = hasFilter ? 'inline-block' : 'none';

    const groups = (data.groups || []).map(group => {
        const filtered = group.events.filter(ev => {
            if (filterType && (ev.event_type || '').toLowerCase() !== filterType) return false;
            if (filterCompany) {
                const inCompany = (ev.company || '').toLowerCase().includes(filterCompany);
                const inSymbol  = (ev.symbol  || '').toLowerCase().includes(filterCompany);
                if (!inCompany && !inSymbol) return false;
            }
            return true;
        });
        return { ...group, events: filtered };
    }).filter(g => g.events.length > 0);

    const totalShown = groups.reduce((s, g) => s + g.events.length, 0);
    if (badge) {
        if (hasFilter)
            badge.textContent = `${totalShown} of ${data.total_events} event${data.total_events !== 1 ? 's' : ''} shown`;
        else
            badge.textContent = data.total_events + ' event' + (data.total_events !== 1 ? 's' : '') + ' found';
    }

    if (groups.length === 0) {
        container.innerHTML = hasFilter
            ? '<div class="as-empty">No events match the current filters.</div>'
            : '<div class="as-empty">No upcoming corporate events found in the selected window.</div>';
        return;
    }

    const TYPE_COLOR = {
        'Board Meeting':     '#3b82f6',
        'Financial Results': '#10b981',
        'Dividend':          '#f59e0b',
        'Dividend Ex-Date':  '#f59e0b',
        'Investor Meet':     '#8b5cf6',
        'Corporate Action':  '#ef4444',
        'General Meeting':   '#6b7280',
    };

    let rows = '';
    groups.forEach(group => {
        const isToday    = group.days_away === 0;
        const isTomorrow = group.days_away === 1;
        const dayCls = isToday ? 'ue-day-row ue-day-today'
                     : isTomorrow ? 'ue-day-row ue-day-tomorrow'
                     : 'ue-day-row';
        rows += `<tr class="${dayCls}">
            <td colspan="9">${escapeHtml(group.label)}<span class="ue-count-chip">${group.events.length}</span></td>
        </tr>`;
        group.events.forEach(ev => {
            const color    = TYPE_COLOR[ev.event_type] || '#6b7280';
            const rowCls   = ev.is_today ? 'ue-event-row ue-row-today' : 'ue-event-row';
            const dateDisp = ev.event_date ? ev.event_date.replace(/(\d{4})-(\d{2})-(\d{2})/, (_, y, m, d) => {
                const MONTHS = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
                return d + ' ' + (MONTHS[parseInt(m,10)-1] || m) + ' ' + y;
            }) : '—';
            const startTimeDisp = ev.event_time ? escapeHtml(ev.event_time) : '—';
            const endTimeDisp   = ev.event_end_time ? escapeHtml(ev.event_end_time) : '—';
            const linkHtml = ev.link
                ? `<a href="${escapeHtml(ev.link)}" target="_blank" rel="noopener" class="ue-link" title="View filing">&#8599;</a>`
                : '';
            rows += `<tr class="${rowCls}">
                <td class="ue-td-date">${dateDisp}</td>
                <td class="ue-td-time">${startTimeDisp}</td>
                <td class="ue-td-time">${endTimeDisp}</td>
                <td class="ue-td-symbol">${escapeHtml(ev.symbol)}</td>
                <td class="ue-td-company" title="${escapeHtml(ev.company)}">${escapeHtml(ev.company)}</td>
                <td><span class="ue-type-badge" style="background:${color}20;color:${color}">${escapeHtml(ev.event_type)}</span></td>
                <td class="ue-td-agenda">${escapeHtml(ev.agenda)}</td>
                <td class="ue-td-announced">${escapeHtml(ev.announced_date)}</td>
                <td>${linkHtml}</td>
            </tr>`;
        });
    });

    container.innerHTML = `<div class="ue-scroll-wrap"><table class="ue-table">
        <thead><tr>
            <th>Event Date</th><th>Start Time</th><th>End Time</th><th>Symbol</th><th>Company</th>
            <th>Type</th><th>Details</th><th>Announced</th><th></th>
        </tr></thead>
        <tbody>${rows}</tbody>
    </table></div>`;
}

function todayIsoDate() {
    const d = new Date();
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, '0');
    const day = String(d.getDate()).padStart(2, '0');
    return `${y}-${m}-${day}`;
}

function buildExportFeedQueryString() {
    const from = document.getElementById('exportFeedFromDate')?.value || todayIsoDate();
    const to = document.getElementById('exportFeedToDate')?.value || todayIsoDate();
    const fromTime = document.getElementById('exportFeedFromTime')?.value || '';
    const toTime = document.getElementById('exportFeedToTime')?.value || '';
    const params = new URLSearchParams({ from, to, limit: '50' });
    if (fromTime) params.set('from_time', fromTime.length === 5 ? fromTime + ':00' : fromTime);
    if (toTime) params.set('to_time', toTime.length === 5 ? toTime + ':00' : toTime);
    return params.toString();
}

function updateExportFeedCsvLink() {
    const link = document.getElementById('exportFeedCsvBtn');
    if (link) link.href = `${API.exportFeedDigestCsv}?${buildExportFeedQueryString()}`;
}

async function loadExportEvents() {
    const container = document.getElementById('exportEventsContainer');
    const badge = document.getElementById('exportEventsTotalBadge');
    const lastRefEl = document.getElementById('exportEventsLastRefreshed');
    if (!container) return;

    container.innerHTML = '<div class="loading">Loading export events\u2026</div>';
    if (badge) badge.textContent = '';

    try {
        const resp = await fetch(API.exportEvents);
        const data = await resp.json();
        if (data.error) throw new Error(data.error);
        if (lastRefEl) lastRefEl.textContent = 'Updated ' + new Date().toLocaleTimeString();
        renderExportEvents(data);
    } catch (e) {
        container.innerHTML = `<div class="as-empty">Error loading export: ${escapeHtml(e.message)}</div>`;
    }
}

function exportLinkIconCell(item) {
    const url = (item.pdf_link || item.link || '').trim();
    if (!url) return '';
    return `<a href="${escapeHtml(url)}" target="_blank" rel="noopener" onclick="event.stopPropagation()">&#8599;</a>`;
}

function exportDescriptionCell(text, maxLen = 140) {
    const t = (text || '').trim();
    if (!t) return '';
    const short = t.length > maxLen ? `${t.substring(0, maxLen)}…` : t;
    return `<span class="export-desc-cell" title="${escapeHtml(t)}">${escapeHtml(short)}</span>`;
}

function exportDetailText(item) {
    return (item.description || item.filing_content || '').trim();
}

function renderExportEvents(data) {
    const container = document.getElementById('exportEventsContainer');
    const badge = document.getElementById('exportEventsTotalBadge');
    if (!container) return;

    const groups = data.groups || [];
    const total = data.total_events || 0;
    if (badge) badge.textContent = `${total} event${total !== 1 ? 's' : ''} (today & tomorrow)`;

    if (total === 0) {
        container.innerHTML = '<div class="as-empty">No events scheduled for today or tomorrow.</div>';
        return;
    }

    const colCount = 10;
    let rows = '';
    groups.forEach(group => {
        const dayCls = group.days_away === 0 ? 'ue-day-row ue-day-today'
                     : group.days_away === 1 ? 'ue-day-row ue-day-tomorrow' : 'ue-day-row';
        rows += `<tr class="${dayCls}"><td colspan="${colCount}">${escapeHtml(group.label)}<span class="ue-count-chip">${group.events.length}</span></td></tr>`;
        group.events.forEach((ev, idx) => {
            const rowId = `exp-ev-${group.date}-${idx}`;
            const detailText = exportDetailText(ev);
            const hasDetail = !!detailText;
            const canExpand = detailText.length > 280;
            rows += `<tr class="ue-event-row${canExpand ? ' export-expand-row' : ''}" data-target="${rowId}" style="${canExpand ? 'cursor:pointer' : ''}">
                <td>${escapeHtml(ev.event_date || '')}</td>
                <td>${escapeHtml(ev.event_time || '—')}</td>
                <td>${escapeHtml(ev.symbol || '')}</td>
                <td title="${escapeHtml(ev.company || '')}">${escapeHtml(ev.company || '')}</td>
                <td>${escapeHtml(ev.event_type || '')}</td>
                <td>${escapeHtml(ev.agenda || '')}</td>
                <td>${escapeHtml(ev.announced_date || '')}</td>
                <td class="export-desc-col">${exportDescriptionCell(detailText)}</td>
                <td>${hasDetail ? '&#128196;' : '—'}</td>
                <td>${exportLinkIconCell(ev)}</td>
            </tr>`;
            if (canExpand) {
                rows += `<tr id="${rowId}" class="export-detail-row" style="display:none"><td colspan="${colCount}"><pre class="export-filing-content">${escapeHtml(detailText)}</pre></td></tr>`;
            }
        });
    });

    container.innerHTML = `<div class="ue-scroll-wrap"><table class="ue-table">
        <thead><tr>
            <th>Date</th><th>Time</th><th>Symbol</th><th>Company</th><th>Type</th>
            <th>Details</th><th>Announced</th><th>Description</th><th>PDF</th><th></th>
        </tr></thead><tbody>${rows}</tbody></table></div>`;

    container.querySelectorAll('.export-expand-row[data-target]').forEach(row => {
        row.addEventListener('click', () => {
            const target = document.getElementById(row.dataset.target);
            if (target) target.style.display = target.style.display === 'none' ? 'table-row' : 'none';
        });
    });
}

async function loadExportFeedDigest() {
    const container = document.getElementById('exportFeedContainer');
    const badge = document.getElementById('exportFeedTotalBadge');
    const lastRefEl = document.getElementById('exportFeedLastRefreshed');
    if (!container) return;

    updateExportFeedCsvLink();
    container.innerHTML = '<div class="loading">Loading feed digest\u2026</div>';
    if (badge) badge.textContent = '';

    try {
        const resp = await fetch(`${API.exportFeedDigest}?${buildExportFeedQueryString()}`);
        const data = await resp.json();
        if (data.error) throw new Error(data.error);
        if (lastRefEl) lastRefEl.textContent = 'Updated ' + new Date().toLocaleTimeString();
        renderExportFeedDigest(data);
    } catch (e) {
        container.innerHTML = `<div class="as-empty">Error loading feed digest: ${escapeHtml(e.message)}</div>`;
    }
}

function renderExportFeedDigest(data) {
    const container = document.getElementById('exportFeedContainer');
    const badge = document.getElementById('exportFeedTotalBadge');
    if (!container) return;

    const items = data.items || [];
    if (badge) badge.textContent = `${items.length} item${items.length !== 1 ? 's' : ''} (${data.from_date} to ${data.to_date})`;

    if (items.length === 0) {
        container.innerHTML = '<div class="as-empty">No matching feed items in this date range.</div>';
        return;
    }

    const colCount = 9;
    let rows = '';
    items.forEach((item, idx) => {
        const rowId = `exp-feed-${idx}`;
        const detailText = exportDetailText(item);
        const hasDetail = !!detailText;
        const canExpand = detailText.length > 280;
        rows += `<tr class="${canExpand ? 'export-expand-row' : ''}" data-target="${rowId}" style="${canExpand ? 'cursor:pointer' : ''}">
            <td>${escapeHtml(item.pub_date || '')}</td>
            <td>${escapeHtml(item.symbol || '')}</td>
            <td title="${escapeHtml(item.company_name || '')}">${escapeHtml(item.company_name || '')}</td>
            <td>${escapeHtml(item.filing_category || '')}</td>
            <td>${item.filing_score ?? ''}</td>
            <td title="${escapeHtml(item.title || '')}">${escapeHtml((item.title || '').substring(0, 80))}${(item.title || '').length > 80 ? '…' : ''}</td>
            <td class="export-desc-col">${exportDescriptionCell(detailText)}</td>
            <td>${hasDetail ? '&#128196;' : '—'}</td>
            <td>${exportLinkIconCell(item)}</td>
        </tr>`;
        if (canExpand) {
            rows += `<tr id="${rowId}" class="export-detail-row" style="display:none"><td colspan="${colCount}"><pre class="export-filing-content">${escapeHtml(detailText)}</pre></td></tr>`;
        }
    });

    container.innerHTML = `<div class="ue-scroll-wrap"><table class="ue-table">
        <thead><tr>
            <th>Pub Date</th><th>Symbol</th><th>Company</th><th>Category</th>
            <th>Score</th><th>Title</th><th>Description</th><th>PDF</th><th></th>
        </tr></thead><tbody>${rows}</tbody></table></div>`;

    container.querySelectorAll('.export-expand-row[data-target]').forEach(row => {
        row.addEventListener('click', () => {
            const target = document.getElementById(row.dataset.target);
            if (target) target.style.display = target.style.display === 'none' ? 'table-row' : 'none';
        });
    });
}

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
    'Acquisition / M&A':       { bg: 'rgba(5,150,105,0.13)',  color: '#059669' },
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

    if (!isFeatureEnabled('actions')) {
        tbody.innerHTML = `<tr><td colspan="7">${renderFeatureDisabledHtml('Actions', featureDisabledReason('actions'))}</td></tr>`;
        return;
    }

    tbody.innerHTML = '<tr><td colspan="7" class="loading">Loading...</td></tr>';
    try {
        const state = paginationState.actions;
        const search = searchState.actions || '';
        const searchParam = search ? `&search=${encodeURIComponent(search)}` : '';
        const catParam = actionFeedState.category ? `&categories=${encodeURIComponent(actionFeedState.category)}` : '';
        const url = `${API.actionFeed}?page=${state.page}&per_page=${state.per_page}&days=${actionFeedState.days}${catParam}${searchParam}`;
        const resp = await fetch(url);
        const data = await resp.json();
        if (data.disabled) {
            tbody.innerHTML = `<tr><td colspan="7">${renderFeatureDisabledHtml('Actions', data.reason || featureDisabledReason('actions'))}</td></tr>`;
            return;
        }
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
            <td><span class="symbol-cell cdm-open-cell" data-symbol="${escapeHtml(r.symbol)}" style="cursor:pointer" title="Open details">${escapeHtml(r.symbol)}</span></td>
            <td class="cdm-open-cell" data-symbol="${escapeHtml(r.symbol)}" style="cursor:pointer" title="Open details">${escapeHtml(r.company_name || '')}</td>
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

