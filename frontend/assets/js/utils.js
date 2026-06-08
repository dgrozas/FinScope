/**
 * Utility functions used across the dashboard.
 */

const Utils = {
  /** Format a number as USD currency */
  formatUSD(amount, compact = false) {
    if (compact && Math.abs(amount) >= 1000) {
      return '$' + (amount / 1000).toFixed(1) + 'k';
    }
    return new Intl.NumberFormat('en-US', {
      style: 'currency', currency: 'USD', minimumFractionDigits: 2
    }).format(amount);
  },

  /** Format a percentage */
  formatPct(value, decimals = 1) {
    const sign = value > 0 ? '+' : '';
    return `${sign}${value.toFixed(decimals)}%`;
  },

  /** Format a date to readable string */
  formatDate(d) {
    return new Date(d).toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' });
  },

  /** ISO date N days ago */
  daysAgo(n) {
    const d = new Date();
    d.setDate(d.getDate() - n);
    return d.toISOString().split('T')[0];
  },

  /** Today as ISO string */
  today() { return new Date().toISOString().split('T')[0]; },

  /** First day of current month */
  monthStart() {
    const d = new Date();
    return new Date(d.getFullYear(), d.getMonth(), 1).toISOString().split('T')[0];
  },

  /** Provider badge HTML */
  providerBadge(provider) {
    const labels = { aws: 'AWS', azure: 'Azure', gcp: 'GCP' };
    return `<span class="badge ${provider}">${labels[provider] || provider}</span>`;
  },

  /** Severity badge HTML */
  severityBadge(sev) {
    const icons = { critical: '🔴', warning: '🟡', info: '🔵' };
    return `<span class="badge ${sev}">${icons[sev] || ''} ${sev}</span>`;
  },

  /** Recommendation type label */
  recTypeLabel(type) {
    const labels = {
      rightsizing: 'Rightsizing',
      idle_resource: 'Idle Resource',
      reserved_instance: 'Reserved Instance',
      storage_class: 'Storage Optimization',
      orphaned_resource: 'Orphaned Resource',
      region_optimization: 'Region Optimization',
    };
    return labels[type] || type;
  },

  /** Show a toast notification */
  toast(message, type = 'info') {
    const container = document.getElementById('toast-container') || (() => {
      const el = document.createElement('div');
      el.id = 'toast-container';
      el.style.cssText = 'position:fixed;bottom:20px;right:20px;z-index:9999;display:flex;flex-direction:column;gap:8px;';
      document.body.appendChild(el);
      return el;
    })();

    const colors = { info: '#6366F1', success: '#10B981', error: '#EF4444', warning: '#F59E0B' };
    const toast = document.createElement('div');
    toast.style.cssText = `
      background: #1E293B;
      border: 1px solid #334155;
      border-left: 3px solid ${colors[type] || colors.info};
      color: #F1F5F9;
      padding: 12px 16px;
      border-radius: 8px;
      font-size: 13px;
      max-width: 320px;
      animation: slideIn 0.2s ease;
    `;
    toast.textContent = message;
    container.appendChild(toast);
    setTimeout(() => toast.remove(), 3500);
  },

  /** Render a loading placeholder */
  loading(container) {
    container.innerHTML = `
      <div class="loading-overlay">
        <div class="spinner"></div>
        Loading...
      </div>
    `;
  },

  /** Render an empty state */
  empty(container, message = 'No data available') {
    container.innerHTML = `
      <div class="loading-overlay" style="flex-direction:column;gap:8px;">
        <svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5">
          <circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/>
        </svg>
        <span>${message}</span>
      </div>
    `;
  },
};

window.Utils = Utils;
