// Stock Analyzer Dashboard JavaScript

const UPDATE_INTERVAL = 10000;

const API = {
    stats: '/api/stats',
    signals: '/api/signals',
    topStocks: '/api/top-stocks',
    entries: '/api/entries',
    companies: '/api/companies',
    files: '/api/files',
    alerts: '/api/alerts',
    health: '/api/health'
};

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

    updateAll();
    setInterval(updateAll, UPDATE_INTERVAL);
});

async function updateAll() {
    try {
        await Promise.all([
            updateHealth(),
            updateStats(),
            updateEntries(),
            updateCompanies(),
            updateTopStocks(),
            updateFiles(),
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

async function updateEntries() {
    try {
        const response = await fetch(API.entries + '?limit=100');
        const entries = await response.json();
        const tbody = document.getElementById('entriesTableBody');
        if (!entries || entries.length === 0) {
            tbody.innerHTML = '<tr><td colspan="7" class="loading">No data snapshots yet</td></tr>';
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
                <td class="date-cell">${formatDate(e.fetch_time)}</td>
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
                        <div class="detail-field"><span class="detail-label">Fetch Time:</span> ${formatDate(e.fetch_time)}</div>
                        <div class="detail-field"><span class="detail-label">Created:</span> ${formatDate(e.created_at)}</div>
                    </div>
                </td>
            </tr>` : ''}`;
        }).join('');
    } catch (error) {
        console.error('Entries error:', error);
    }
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

async function updateCompanies() {
    try {
        const response = await fetch(API.companies);
        const companies = await response.json();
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
    } catch (error) {
        console.error('Companies error:', error);
    }
}

// Track expanded top-stock rows
const expandedStocks = new Set();
const stockEntriesCache = {};
let stocksData = {};  // store rating details per symbol

async function updateTopStocks() {
    try {
        const response = await fetch(API.topStocks);
        const stocks = await response.json();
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
    } catch (error) {
        console.error('Top stocks error:', error);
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
                <td class="desc-cell">${escapeHtml(e.description)}</td>
                <td>${e.link ? `<a href="${escapeHtml(e.link)}" target="_blank" rel="noopener noreferrer">View Filing</a>` : '-'}</td>
                <td class="date-cell">${formatDate(e.fetch_time)}</td>
            </tr>`).join('')}</tbody></table>`;
        container.innerHTML = html;
        stockEntriesCache[symbol] = html;
    } catch (error) {
        container.innerHTML = '<div class="loading">Error loading entries</div>';
    }
}

async function updateFiles() {
    try {
        const response = await fetch(API.files);
        const files = await response.json();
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
    } catch (error) {
        console.error('Files error:', error);
    }
}

async function updateAlerts() {
    try {
        const response = await fetch(API.alerts);
        const data = await response.json();
        const container = document.getElementById('alertsContainer');
        if (!data.alerts || data.alerts.length === 0) {
            container.innerHTML = '<div class="loading">No alerts yet</div>';
            return;
        }
        container.innerHTML = data.alerts.map(alert => `
            <div class="alert-item">${escapeHtml(alert)}</div>
        `).join('');
    } catch (error) {
        console.error('Alerts error:', error);
    }
}

function updateLastUpdate() {
    document.getElementById('lastUpdate').textContent = new Date().toLocaleTimeString();
}

function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text || '';
    return div.innerHTML;
}

function formatDate(dateStr) {
    if (!dateStr) return '-';
    try {
        const d = new Date(dateStr);
        if (isNaN(d.getTime())) return dateStr.substring(0, 19);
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
