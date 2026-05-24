/**
 * Real-time Notification System
 * Provides desktop notifications, in-app toasts, and sound alerts
 */

class NotificationSystem {
        /**
         * Notify about high scoring stock in Top Stocks
         */
        notifyHighScoreStock(symbol, score, name, detail) {
            const message = `${symbol} (${name}): Rating ${score} — ${detail}`;
            this.notify(
                '🌟 High Scoring Stock',
                message,
                'success',
                { tag: `topscore-${symbol}` }
            );
        }
    constructor() {
        this.permissions = {
            desktop: 'default',
            sound: true,
            toast: true,
            // Per-type toggles (persisted in localStorage)
            notifyBuySignals: true,
            notifyTopStocks: true,
            topStocksHighOnly: false,  // when true, only notify for rating > 90
            notifyFileIssues: false   // off by default — too noisy
        };
        
        this.notificationQueue = [];
        this.lastCheckTime = Date.now();
        this.checkInterval = 30000; // Check every 30 seconds
        this._firstCheckDone = { signals: false, topstocks: false };
        
        this.notificationHistory = [];
        this.maxHistorySize = 50;
        
        this.soundUrl = '/static/notification.mp3';
        this.audioElement = null;
        
        this.init();
    }
    
    /**
     * Initialize notification system
     */
    init() {
        console.log('🔔 Initializing Notification System...');

        if (window.PIPELINE_UI && window.PIPELINE_UI.notifications === false) {
            console.log('Notification monitoring skipped (disabled in pipeline config)');
            this.setupNotificationCenter();
            this.loadPreferences();
            return;
        }
        
        // Request desktop notification permission
        this.requestDesktopPermission();
        
        // Create audio element for sound alerts
        this.createAudioElement();
        
        // Setup notification center
        this.setupNotificationCenter();
        
        // Start monitoring for new signals and issues
        this.startMonitoring();
        
        // Load preferences from localStorage
        this.loadPreferences();
        
        // Restore notification history from server/localStorage
        this.restoreFromLocalStorage();
        
        console.log('✓ Notification System Ready');
    }
    
    /**
     * Request permission for desktop notifications
     */
    requestDesktopPermission() {
        if ('Notification' in window) {
            if (Notification.permission === 'default') {
                Notification.requestPermission().then(permission => {
                    this.permissions.desktop = permission;
                    console.log('Desktop notification permission:', permission);
                });
            } else {
                this.permissions.desktop = Notification.permission;
            }
        } else {
            console.warn('Desktop notifications not supported');
            this.permissions.desktop = 'denied';
        }
    }
    
    /**
     * Create audio element for sound alerts
     */
    createAudioElement() {
        try {
            this.audioElement = new Audio();
            this.audioElement.src = 'data:audio/wav;base64,UklGRiYAAABXQVZFZm10IBAAAAABAAEAQB8AAAB9AAACABAAZGF0YQIAAAAAAA==';
        } catch (e) {
            console.warn('Audio element creation failed:', e);
        }
    }
    
    /**
     * Play notification sound
     */
    playSound() {
        if (!this.permissions.sound || !this.audioElement) return;
        
        try {
            // Create a beep sound programmatically
            const audioContext = new (window.AudioContext || window.webkitAudioContext)();
            const oscillator = audioContext.createOscillator();
            const gainNode = audioContext.createGain();
            
            oscillator.connect(gainNode);
            gainNode.connect(audioContext.destination);
            
            oscillator.frequency.value = 800; // Frequency in Hz
            oscillator.type = 'sine';
            
            gainNode.gain.setValueAtTime(0.3, audioContext.currentTime);
            gainNode.gain.exponentialRampToValueAtTime(0.01, audioContext.currentTime + 0.5);
            
            oscillator.start(audioContext.currentTime);
            oscillator.stop(audioContext.currentTime + 0.5);
        } catch (e) {
            console.warn('Sound playback failed:', e);
        }
    }
    
    /**
     * Show desktop notification
     */
    showDesktopNotification(title, options = {}) {
        if (this.permissions.desktop !== 'granted') return;
        
        const defaultOptions = {
            icon: '/static/notification-icon.png',
            badge: '/static/notification-badge.png',
            tag: title,
            requireInteraction: false,
            ...options
        };
        
        try {
            const notification = new Notification(title, defaultOptions);
            
            notification.onclick = () => {
                window.focus();
                notification.close();
            };
            
            notification.onclose = () => {
                this.addToHistory(title, options.body);
            };
            
            return notification;
        } catch (e) {
            console.error('Desktop notification failed:', e);
        }
    }
    
    /**
     * Show toast notification in dashboard
     */
    showToast(message, type = 'info', duration = 5000) {
        if (!this.permissions.toast) return;
        
        const toastContainer = document.getElementById('toastContainer');
        if (!toastContainer) {
            console.warn('Toast container not found');
            return;
        }
        
        const toast = document.createElement('div');
        toast.className = `toast toast-${type}`;
        toast.innerHTML = `
            <div class="toast-content">
                <span class="toast-icon">${this.getTypeIcon(type)}</span>
                <span class="toast-message">${message}</span>
                <button class="toast-close" onclick="this.parentElement.parentElement.remove()">×</button>
            </div>
        `;
        
        toastContainer.appendChild(toast);
        
        // Auto-remove after duration
        if (duration > 0) {
            setTimeout(() => {
                if (toast.parentElement) {
                    toast.remove();
                }
            }, duration);
        }
        
        return toast;
    }
    
    /**
     * Get icon for notification type
     */
    getTypeIcon(type) {
        const icons = {
            success: '✓',
            error: '✕',
            warning: '⚠',
            info: 'ℹ',
            signal: '📈',
            issue: '🔴'
        };
        return icons[type] || '●';
    }
    
    /**
     * Send full notification (desktop + toast + sound)
     * type='success' signals are sticky (duration=0 = no auto-dismiss)
     */
    notify(title, message, type = 'info', options = {}) {
        console.log(`📢 Notification [${type.toUpperCase()}]: ${title}`);
        
        // Play sound
        this.playSound();
        
        // BUY signals are sticky; others auto-dismiss after 8s
        const duration = (type === 'success') ? 0 : (options.duration || 8000);
        this.showToast(`${title}: ${message}`, type, duration);
        
        // Show desktop notification
        this.showDesktopNotification(title, {
            body: message,
            tag: type,
            ...options
        });
        
        // Add to history and update badge
        this.addToHistory(title, message, type);
    }
    
    /**
     * Notify about new signal — only BUY/BUY_STRONG reach here
     */
    notifyNewSignal(symbol, signal, score, detail) {
        const scoreStr = typeof score === 'number' ? score.toFixed(1) : score;
        const message = `${symbol}: ${signal} (Score: ${scoreStr}) — ${detail}`;
        const type = 'success'; // always sticky green for BUY signals
        
        this.notify(
            '📈 BUY Signal',
            message,
            type,
            { tag: `signal-${symbol}` }
        );
    }
    
    /**
     * Notify about file issue
     */
    notifyFileIssue(issueType, filename, message) {
        this.notify(
            '⚠ File Processing Issue',
            `${issueType}: ${filename}`,
            'error',
            { tag: `issue-${filename}` }
        );
    }
    
    /**
     * Notify about database error
     */
    notifyError(title, message) {
        this.notify(title, message, 'error', { duration: 0 });
    }
    
    /**
     * Notify about data update
     */
    notifyDataUpdate(dataType, count) {
        this.showToast(`${dataType}: ${count} new records`, 'info', 3000);
    }
    
    /**
     * Setup notification center/history view
     */
    setupNotificationCenter() {
        const centerButton = document.getElementById('notificationCenterBtn');
        const modal = document.getElementById('notificationModal');
        const closeBtn = modal?.querySelector('.modal-close');
        
        if (centerButton && modal) {
            centerButton.addEventListener('click', () => {
                this.openNotificationCenter();
            });
            
            if (closeBtn) {
                closeBtn.addEventListener('click', () => {
                    modal.style.display = 'none';
                });
            }
        }

        // Wire up new unified pref checkboxes inside the modal
        const modalEl = document.getElementById('notificationModal');
        if (modalEl) {
            // Sync initial state from shared prefs
            const prefs = (typeof loadNotifPrefs === 'function') ? loadNotifPrefs() : {};
            modalEl.querySelectorAll('.notif-pref-cb').forEach(cb => {
                if (cb.dataset.pref in prefs) cb.checked = prefs[cb.dataset.pref];
            });

            // Save on change and re-render alerts tab
            modalEl.addEventListener('change', (e) => {
                if (!e.target.classList.contains('notif-pref-cb')) return;
                if (typeof loadNotifPrefs !== 'function') return;
                const p = loadNotifPrefs();
                p[e.target.dataset.pref] = e.target.checked;
                if (typeof saveNotifPrefs === 'function') saveNotifPrefs(p);
                // Also sync matching checkbox in Alerts tab panel if present
                const sibling = document.querySelector(
                    `#notifPrefsPanel .notif-pref-cb[data-pref="${e.target.dataset.pref}"]`);
                if (sibling) sibling.checked = e.target.checked;
                if (typeof updateAlerts === 'function') updateAlerts();
            });
        }

        // Clear history button
        const clearBtn = document.getElementById('notifClearHistoryBtn');
        if (clearBtn) {
            clearBtn.addEventListener('click', async () => {
                this.notificationHistory = [];
                localStorage.removeItem('notificationHistory');
                try { await fetch('/api/notifications', { method: 'DELETE' }); } catch(e) {}
                const badge = document.getElementById('notificationBadge');
                if (badge) { badge.textContent = '0'; badge.style.display = 'none'; }
                this.openNotificationCenter();
            });
        }
    }
    
    /**
     * Open notification center modal
     */
    openNotificationCenter() {
        const modal = document.getElementById('notificationModal');
        const list = document.getElementById('notificationList');
        
        if (!modal || !list) return;

        // Sync checkboxes to current shared prefs
        if (typeof loadNotifPrefs === 'function') {
            const prefs = loadNotifPrefs();
            modal.querySelectorAll('.notif-pref-cb').forEach(cb => {
                if (cb.dataset.pref in prefs) cb.checked = prefs[cb.dataset.pref];
            });
        }

        list.innerHTML = '';
        
        if (this.notificationHistory.length === 0) {
            list.innerHTML = '<p class="no-notifications">No notifications</p>';
        } else {
            this.notificationHistory.forEach(notif => {
                const item = document.createElement('div');
                item.className = 'notification-item';
                item.innerHTML = `
                    <div class="notification-item-header">
                        <span class="notification-item-title">${notif.title}</span>
                        <span class="notification-item-time">${notif.time}</span>
                    </div>
                    <div class="notification-item-body">${notif.message}</div>
                `;
                list.appendChild(item);
            });
        }
        
        modal.style.display = 'block';
    }
    
    /**
     * Add notification to history and update bell badge
     */
    addToHistory(title, message, type = 'info') {
        const now = new Date();
        const timeStr = now.toLocaleTimeString('en-IN', { hour12: true, timeZone: 'Asia/Kolkata' });
        
        this.notificationHistory.unshift({
            title,
            message,
            type,
            time: timeStr,
            timestamp: Date.now()
        });
        
        // Keep only recent notifications
        if (this.notificationHistory.length > this.maxHistorySize) {
            this.notificationHistory.pop();
        }
        
        // Update badge count
        const badge = document.getElementById('notificationBadge');
        if (badge) {
            const count = this.notificationHistory.length;
            badge.textContent = count > 99 ? '99+' : count;
            badge.style.display = count > 0 ? 'inline-block' : 'none';
        }
        
        this.saveToLocalStorage();
        
        // Persist to DB
        this.saveToServer(title, message, type);
    }

    /**
     * Save notification to server DB
     */
    async saveToServer(title, message, type) {
        try {
            await fetch('/api/notifications', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ title, message, type })
            });
        } catch (e) {
            console.warn('Failed to persist notification to server:', e);
        }
    }
    
    /**
     * Save preferences to localStorage
     */
    savePreferences() {
        localStorage.setItem('notificationPrefs', JSON.stringify({
            desktop: this.permissions.desktop,
            sound: this.permissions.sound,
            toast: this.permissions.toast,
            notifyBuySignals: this.permissions.notifyBuySignals,
            notifyTopStocks: this.permissions.notifyTopStocks,
            topStocksHighOnly: this.permissions.topStocksHighOnly,
            notifyFileIssues: this.permissions.notifyFileIssues
        }));
    }
    
    /**
     * Load preferences from localStorage
     */
    loadPreferences() {
        const saved = localStorage.getItem('notificationPrefs');
        if (saved) {
            this.permissions = { ...this.permissions, ...JSON.parse(saved) };
        }
    }
    
    /**
     * Save history to localStorage
     */
    saveToLocalStorage() {
        localStorage.setItem('notificationHistory', JSON.stringify(
            this.notificationHistory.slice(0, 20)
        ));
    }
    
    /**
     * Restore history from server DB (falls back to localStorage)
     */
    async restoreFromLocalStorage() {
        try {
            const response = await fetch('/api/notifications?limit=50');
            const data = await response.json();
            if (data.notifications && data.notifications.length > 0) {
                this.notificationHistory = data.notifications;
                // Update badge
                const badge = document.getElementById('notificationBadge');
                if (badge) {
                    const count = this.notificationHistory.length;
                    badge.textContent = count > 99 ? '99+' : count;
                    badge.style.display = count > 0 ? 'inline-block' : 'none';
                }
                return;
            }
        } catch (e) {
            console.warn('Failed to load notifications from server, falling back to localStorage:', e);
        }
        // Fallback to localStorage
        const saved = localStorage.getItem('notificationHistory');
        if (saved) {
            try {
                this.notificationHistory = JSON.parse(saved);
            } catch (e) {
                console.warn('Failed to restore notification history:', e);
            }
        }
    }
    
    /**
     * Start monitoring for new signals and issues
     */
    startMonitoring() {
        // Check for new signals, file issues, and top stocks every 5 seconds
        setInterval(() => {
            if (this.permissions.notifyBuySignals)  this.checkForNewSignals();
            if (this.permissions.notifyFileIssues)  this.checkForNewIssues();
            if (this.permissions.notifyTopStocks)   this.checkForHighScoreStocks();
        }, this.checkInterval);
    }

    /**
     * Check for high scoring stocks in Top Stocks tab
     * First cycle seeds fingerprints silently; subsequent cycles notify on change
     */
    async checkForHighScoreStocks() {
        try {
            const response = await fetch('/api/top-stocks?page=1&per_page=10');
            const data = await response.json();
            if (!data.data || data.data.length === 0) return;

            const seenKey = 'notif-seen-topstocks';
            let seen = {};
            try { seen = JSON.parse(localStorage.getItem(seenKey) || '{}'); } catch(e) {}
            const isFirstCheck = !this._firstCheckDone.topstocks && Object.keys(seen).length === 0;

            const updated = { ...seen };
            data.data.forEach(stock => {
                const score = stock.rating_score;
                const threshold = this.permissions.topStocksHighOnly ? 90 : 80;
                if (typeof score !== 'number' || score <= threshold) return;

                // Coarse fingerprint: round score to nearest 5, use category + hv count
                const roundedScore = Math.round(score / 5) * 5;
                const fingerprint = `${roundedScore}|${stock.top_category || ''}|${stock.high_value_count || 0}`;
                if (seen[stock.symbol] === fingerprint) return; // no change

                // Only notify if not seeding
                if (!isFirstCheck) {
                    // Check rating-band preference before firing
                    const np = (typeof loadNotifPrefs === 'function') ? loadNotifPrefs() : {};
                    const r  = Math.round(score);
                    let ratingOk;
                    if (r >= 80)      ratingOk = np.rating_very_high !== false;
                    else if (r >= 60) ratingOk = np.rating_high      !== false;
                    else if (r >= 40) ratingOk = np.rating_medium    === true;
                    else              ratingOk = np.rating_low       === true;

                    if (ratingOk) {
                        const parts = [];
                        if (stock.top_category) parts.push(`Top: ${stock.top_category}`);
                        if (stock.high_value_count) parts.push(`${stock.high_value_count} high-value filings`);
                        if (stock.activity_level) parts.push(`Activity: ${stock.activity_level}`);
                        const catBreak = stock.category_breakdown || {};
                        const cats = Object.entries(catBreak).sort((a,b) => b[1]-a[1]).slice(0,3)
                            .map(([k,v]) => `${k}: ${v}`).join(', ');
                        if (cats) parts.push(cats);
                        const detail = parts.join('; ') || 'New high score';
                        this.notifyHighScoreStock(stock.symbol, r, stock.name || '', detail);
                    }
                }
                updated[stock.symbol] = fingerprint;
            });

            localStorage.setItem(seenKey, JSON.stringify(updated));
            this._firstCheckDone.topstocks = true;
        } catch (e) {
            console.error('Error checking top stocks:', e);
        }
    }

    /**
     * Check for new signals via API — only notify for BUY/BUY_STRONG with score >= 75
     * First cycle seeds fingerprints silently; subsequent cycles notify on change
     */
    async checkForNewSignals() {
        try {
            const response = await fetch('/api/signal-scores?page=1&per_page=50');
            const data = await response.json();
            
            if (!data.data || data.data.length === 0) return;

            const seenKey = 'notif-seen-signals';
            let seen = {};
            try { seen = JSON.parse(localStorage.getItem(seenKey) || '{}'); } catch(e) {}
            const isFirstCheck = !this._firstCheckDone.signals && Object.keys(seen).length === 0;

            const updated = { ...seen };
            data.data.forEach(signal => {
                const signalType = signal.signal_type;
                const score = signal.total_score;
                const isImportant = (signalType === 'BUY' || signalType === 'BUY_STRONG') && score >= 75;
                if (!isImportant) return;

                // Coarse fingerprint: round score to nearest 5, round components to integers
                const roundedScore = Math.round(score / 5) * 5;
                const fingerprint = `${signalType}|${roundedScore}|${Math.round(signal.insider || 0)}|${Math.round(signal.financial || 0)}|${Math.round(signal.fii || 0)}`;
                if (seen[signal.symbol] === fingerprint) return;

                if (!isFirstCheck) {
                    // Check score-band preference before firing
                    const np = (typeof loadNotifPrefs === 'function') ? loadNotifPrefs() : {};
                    const sc = score || 0;
                    let scoreOk;
                    if (sc >= 90)      scoreOk = np.score_90plus  !== false;
                    else if (sc >= 80) scoreOk = np.score_80plus  !== false;
                    else if (sc >= 70) scoreOk = np.score_70plus  !== false;
                    else if (sc >= 60) scoreOk = np.score_60plus  === true;
                    else               scoreOk = np.score_below60 === true;

                    if (scoreOk) {
                        const parts = [];
                        if (signal.signal_desc) parts.push(signal.signal_desc);
                        const comps = [];
                        if (signal.insider > 0) comps.push(`Insider: ${Math.round(signal.insider)}`);
                        if (signal.financial > 0) comps.push(`Financial: ${Math.round(signal.financial)}`);
                        if (signal.fii > 0) comps.push(`FII: ${Math.round(signal.fii)}`);
                        if (signal.governance > 0) comps.push(`Governance: ${Math.round(signal.governance)}`);
                        if (signal.filing > 0) comps.push(`Filing: ${Math.round(signal.filing)}`);
                        if (comps.length) parts.push(comps.join(', '));
                        if (signal.historical_adj) parts.push(`Hist adj: ${signal.historical_adj > 0 ? '+' : ''}${Math.round(signal.historical_adj)}`);
                        const detail = parts.join(' | ') || 'New buy signal';
                        this.notifyNewSignal(signal.symbol, signalType, score || 0, detail);
                    }
                }
                updated[signal.symbol] = fingerprint;
            });

            localStorage.setItem(seenKey, JSON.stringify(updated));
            this._firstCheckDone.signals = true;
        } catch (e) {
            console.error('Error checking signals:', e);
        }
    }
    
    /**
     * Check for new file issues via API
     * Uses fingerprint of latest issue URL+type — only notifies on genuinely new issues
     */
    async checkForNewIssues() {
        try {
            const response = await fetch('/api/file-issues?page=1&per_page=5');
            const data = await response.json();
            
            if (!data.data || data.data.length === 0) return;
            
            const firstIssue = data.data[0];
            const key = 'last-issue-url';
            const lastSeenUrl = localStorage.getItem(key) || '';
            const currentUrl = (firstIssue.url || '') + '|' + (firstIssue.issue_type || '');
            
            if (currentUrl && currentUrl !== lastSeenUrl) {
                this.notifyFileIssue(
                    firstIssue.issue_type,
                    firstIssue.url || 'Unknown',
                    firstIssue.message
                );
                localStorage.setItem(key, currentUrl);
            }
        } catch (e) {
            console.error('Error checking issues:', e);
        }
    }
    
    /**
     * Toggle notification setting
     */
    toggleSetting(setting) {
        if (setting in this.permissions) {
            this.permissions[setting] = !this.permissions[setting];
            this.savePreferences();
            console.log(`Notification ${setting}: ${this.permissions[setting]}`);
        }
    }
    
    /**
     * Get notification stats
     */
    getStats() {
        return {
            total: this.notificationHistory.length,
            byType: {
                signal: this.notificationHistory.filter(n => n.type === 'signal').length,
                issue: this.notificationHistory.filter(n => n.type === 'issue').length,
                error: this.notificationHistory.filter(n => n.type === 'error').length
            }
        };
    }
}

// Initialize global notification system
const notificationSystem = new NotificationSystem();

// Export for use in other scripts
if (typeof module !== 'undefined' && module.exports) {
    module.exports = NotificationSystem;
}
