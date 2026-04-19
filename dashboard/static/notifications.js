/**
 * Real-time Notification System
 * Provides desktop notifications, in-app toasts, and sound alerts
 */

class NotificationSystem {
        /**
         * Notify about high scoring stock in Top Stocks
         */
        notifyHighScoreStock(symbol, score, name) {
            const message = `${symbol} (${name}): Top Score ${score}`;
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
            notifyFileIssues: false   // off by default — too noisy
        };
        
        this.notificationQueue = [];
        this.lastCheckTime = Date.now();
        this.checkInterval = 5000; // Check every 5 seconds
        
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
    notifyNewSignal(symbol, signal, score) {
        const scoreStr = typeof score === 'number' ? score.toFixed(1) : score;
        const message = `${symbol}: ${signal} (Score: ${scoreStr})`;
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

        // Wire up config toggle checkboxes
        ['notifyBuySignals', 'notifyTopStocks', 'notifyFileIssues'].forEach(key => {
            const el = document.getElementById(`pref_${key}`);
            if (el) {
                el.checked = this.permissions[key];
                el.addEventListener('change', () => {
                    this.permissions[key] = el.checked;
                    this.savePreferences();
                });
            }
        });

        // Clear history button
        const clearBtn = document.getElementById('notifClearHistoryBtn');
        if (clearBtn) {
            clearBtn.addEventListener('click', () => {
                this.notificationHistory = [];
                localStorage.removeItem('notificationHistory');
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

        // Sync checkboxes to current prefs
        ['notifyBuySignals', 'notifyTopStocks', 'notifyFileIssues'].forEach(key => {
            const el = document.getElementById(`pref_${key}`);
            if (el) el.checked = this.permissions[key];
        });
        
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
     * Restore history from localStorage
     */
    restoreFromLocalStorage() {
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
     * Uses rating_score (filing-based) from /api/top-stocks
     */
    async checkForHighScoreStocks() {
        try {
            const response = await fetch('/api/top-stocks?page=1&per_page=10');
            const data = await response.json();
            if (!data.data || data.data.length === 0) return;
            data.data.forEach(stock => {
                const score = stock.rating_score;
                if (typeof score === 'number' && score > 80) {
                    const key = `topscore-notified-${stock.symbol}`;
                    const lastNotified = parseInt(localStorage.getItem(key) || '0');
                    const currentTime = Date.now();
                    // Re-notify at most once every 5 minutes per symbol
                    if (currentTime - lastNotified > 5 * 60 * 1000) {
                        this.notifyHighScoreStock(stock.symbol, Math.round(score), stock.name || '');
                        localStorage.setItem(key, currentTime.toString());
                    }
                }
            });
        } catch (e) {
            console.error('Error checking top stocks:', e);
        }
    }

    /**
     * Check for new signals via API — only notify for BUY/BUY_STRONG with score >= 75
     */
    async checkForNewSignals() {
        try {
            const response = await fetch('/api/signal-scores?page=1&per_page=50');
            const data = await response.json();
            
            if (!data.data || data.data.length === 0) return;
            
            data.data.forEach(signal => {
                const signalType = signal.signal_type;
                const score = signal.total_score;
                // Only notify for strong/buy signals with score >= 75
                const isImportant = (signalType === 'BUY' || signalType === 'BUY_STRONG') && score >= 75;
                if (!isImportant) return;

                const key = `signal-notified-${signal.symbol}`;
                const lastNotified = parseInt(localStorage.getItem(key) || '0');
                const currentTime = Date.now();
                // Re-notify at most once every 5 minutes per symbol
                if (currentTime - lastNotified > 5 * 60 * 1000) {
                    this.notifyNewSignal(signal.symbol, signalType, score || 0);
                    localStorage.setItem(key, currentTime.toString());
                }
            });
        } catch (e) {
            console.error('Error checking signals:', e);
        }
    }
    
    /**
     * Check for new file issues via API
     * Tracks by URL of the most recent issue (avoids timestamp parsing)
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
