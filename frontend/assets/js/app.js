/**
 * FinScope Dashboard — Main Application Controller
 * Handles routing, page rendering, and data orchestration.
 */

// ── Chart.js defaults ─────────────────────────────────────────────────────────
Chart.defaults.color = '#94A3B8';
Chart.defaults.borderColor = '#334155';
Chart.defaults.font.family = "'Inter', system-ui, sans-serif";
Chart.defaults.font.size = 12;

// ── Router ────────────────────────────────────────────────────────────────────
const PAGES = ['dashboard', 'costs', 'forecast', 'recommendations', 'budgets', 'alerts', 'tagging'];
let currentPage = 'dashboard';
let charts = {};

function navigate(page) {
  if (!PAGES.includes(page)) page = 'dashboard';
  currentPage = page;

  document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('.nav-item').forEach(n => n.classList.remove('active'));

  const pageEl = document.getElementById(`page-${page}`);
  if (pageEl) pageEl.classList.add('active');

  const navEl = document.querySelector(`[data-page="${page}"]`);
  if (navEl) navEl.classList.add('active');

  window.history.pushState({}, '', `#${page}`);
  loadPage(page);
}

async function loadPage(page) {
  try {
    switch (page) {
      case 'dashboard': await renderDashboard(); break;
      case 'costs': await renderCosts(); break;
      case 'forecast': await renderForecast(); break;
      case 'recommendations': await renderRecommendations(); break;
      case 'budgets': await renderBudgets(); break;
      case 'alerts': await renderAlerts(); break;
      case 'tagging': await renderTagging(); break;
    }
  } catch (err) {
    console.error(`Page load error [${page}]:`, err);
    Utils.toast(`Failed to load ${page}: ${err.message}`, 'error');
  }
}

// ── Dashboard ─────────────────────────────────────────────────────────────────
async function renderDashboard() {
  const [summary, trend, allocation, recSummary] = await Promise.all([
    api.getCostSummary({ start_date: Utils.monthStart(), end_date: Utils.today() }),
    api.getCostTrend({ start_date: Utils.daysAgo(30), end_date: Utils.today() }),
    api.getCostAllocation({ start_date: Utils.monthStart(), end_date: Utils.today() }),
    api.getRecommendationsSummary(),
  ]);

  // Stat cards
  const deltaClass = summary.vs_previous_period_usd > 0 ? 'up' : 'down';
  const deltaIcon = summary.vs_previous_period_usd > 0 ? '↑' : '↓';

  document.getElementById('stat-total').textContent = Utils.formatUSD(summary.total_usd, true);
  document.getElementById('stat-delta').innerHTML = `
    <span class="stat-delta ${deltaClass}">
      ${deltaIcon} ${Math.abs(summary.vs_previous_period_pct).toFixed(1)}% vs last period
    </span>
  `;
  document.getElementById('stat-untagged').textContent = `${summary.untagged_pct}%`;
  document.getElementById('stat-saving').textContent = Utils.formatUSD(recSummary.total_saving_usd, true);
  document.getElementById('stat-recs').textContent = recSummary.total_open;

  // Provider breakdown
  const providerContainer = document.getElementById('provider-breakdown');
  providerContainer.innerHTML = summary.by_provider.map(p => `
    <div class="provider-item">
      <div class="provider-header">
        <span class="provider-name">
          <span class="provider-dot ${p.provider}"></span>
          ${p.provider.toUpperCase()}
        </span>
        <span>${Utils.formatUSD(p.amount_usd, true)} · ${p.pct_of_total.toFixed(1)}%</span>
      </div>
      <div class="progress-bar">
        <div class="progress-fill ${p.provider}" style="width:${p.pct_of_total}%"></div>
      </div>
    </div>
  `).join('');

  // Trend chart
  renderTrendChart('trendChart', trend, false);

  // Top services table
  const tbody = document.querySelector('#top-services-table tbody');
  tbody.innerHTML = summary.top_services.slice(0, 8).map(s => `
    <tr>
      <td>${s.service}</td>
      <td>${Utils.providerBadge(s.provider)}</td>
      <td class="amount">${Utils.formatUSD(s.amount_usd)}</td>
      <td>${s.pct_of_total.toFixed(1)}%</td>
    </tr>
  `).join('');

  // Cost allocation
  const allocContainer = document.getElementById('allocation-chart-container');
  renderAllocationChart(allocContainer, allocation);
}

// ── Costs Page ────────────────────────────────────────────────────────────────
async function renderCosts() {
  const start = document.getElementById('costs-start')?.value || Utils.daysAgo(30);
  const end = document.getElementById('costs-end')?.value || Utils.today();
  const provider = document.getElementById('costs-provider')?.value || null;

  const [summary, trend, breakdown] = await Promise.all([
    api.getCostSummary({ start_date: start, end_date: end, provider }),
    api.getCostTrend({ start_date: start, end_date: end, provider }),
    api.getCostBreakdown({ start_date: start, end_date: end, provider, limit: 200 }),
  ]);

  document.getElementById('costs-total').textContent = Utils.formatUSD(summary.total_usd);
  renderTrendChart('costsChart', trend, true);

  // Breakdown table
  const tbody = document.querySelector('#costs-table tbody');
  tbody.innerHTML = breakdown.slice(0, 100).map(b => `
    <tr>
      <td class="mono">${b.date}</td>
      <td>${Utils.providerBadge(b.provider)}</td>
      <td>${b.service}</td>
      <td>${b.region}</td>
      <td class="amount">${Utils.formatUSD(b.amount_usd)}</td>
      <td>${Object.entries(b.tags || {}).map(([k,v]) => `<span class="badge info">${k}: ${v}</span>`).join(' ') || '<span style="color:var(--text-muted)">—</span>'}</td>
    </tr>
  `).join('');
}

// ── Forecast Page ─────────────────────────────────────────────────────────────
async function renderForecast() {
  const horizon = parseInt(document.getElementById('forecast-horizon')?.value || '30');
  const provider = document.getElementById('forecast-provider')?.value || null;

  const container = document.getElementById('forecast-content');
  Utils.loading(container);

  const forecast = await api.getForecast({ horizon_days: horizon, provider });
  container.innerHTML = ''; // clear loading

  // Metrics
  document.getElementById('forecast-total').textContent = Utils.formatUSD(forecast.total_predicted_usd);
  document.getElementById('forecast-burnrate').textContent = Utils.formatUSD(forecast.burn_rate_daily_usd) + '/day';
  document.getElementById('forecast-confidence').textContent = (forecast.confidence * 100).toFixed(0) + '%';
  document.getElementById('forecast-exhausted').textContent =
    forecast.days_until_budget_exhausted != null
      ? `${forecast.days_until_budget_exhausted} days`
      : 'N/A';

  // Forecast chart
  renderForecastChart('forecastChart', forecast);
}

// ── Recommendations Page ──────────────────────────────────────────────────────
async function renderRecommendations() {
  const [recs, summary] = await Promise.all([
    api.getRecommendations({ status_filter: 'open' }),
    api.getRecommendationsSummary(),
  ]);

  document.getElementById('recs-total-saving').textContent = Utils.formatUSD(summary.total_saving_usd);
  document.getElementById('recs-count').textContent = summary.total_open;

  const container = document.getElementById('recs-grid');
  if (!recs.length) {
    Utils.empty(container, 'No open recommendations — your cloud spend is optimized!');
    return;
  }

  container.innerHTML = recs.map(r => `
    <div class="rec-card">
      <div class="rec-card-header">
        <div>
          <div class="rec-card-title">${r.title}</div>
          <div style="margin-top:6px">
            ${Utils.providerBadge(r.provider)}
            <span class="badge open" style="margin-left:4px">${Utils.recTypeLabel(r.rec_type)}</span>
          </div>
        </div>
        <div style="text-align:right">
          <div class="rec-saving">${Utils.formatUSD(r.estimated_saving_usd, true)}</div>
          <div class="rec-saving-label">/ month</div>
        </div>
      </div>
      <div class="rec-description">${r.description}</div>
      ${r.action ? `<div class="rec-action">💡 ${r.action}</div>` : ''}
      <div class="rec-footer">
        <span style="font-size:11px;color:var(--text-muted)">
          ${r.service} · ${r.region || 'global'} · saves ${r.saving_pct.toFixed(0)}%
        </span>
        <div style="display:flex;gap:6px">
          <button class="btn btn-sm btn-secondary" onclick="dismissRec('${r.id}')">Dismiss</button>
          <button class="btn btn-sm btn-primary" onclick="acceptRec('${r.id}')">Accept</button>
        </div>
      </div>
    </div>
  `).join('');
}

async function acceptRec(id) {
  await api.updateRecommendation(id, { status: 'accepted' });
  Utils.toast('Recommendation accepted!', 'success');
  renderRecommendations();
}

async function dismissRec(id) {
  await api.updateRecommendation(id, { status: 'dismissed' });
  Utils.toast('Recommendation dismissed.', 'info');
  renderRecommendations();
}

// ── Budgets Page ──────────────────────────────────────────────────────────────
async function renderBudgets() {
  const statuses = await api.getAllBudgetsStatus();
  const container = document.getElementById('budgets-list');

  if (!statuses.length) {
    Utils.empty(container, 'No budgets configured yet.');
    return;
  }

  container.innerHTML = statuses.map(s => {
    const fillClass = s.consumed_pct >= 100 ? 'danger' : s.consumed_pct >= 80 ? 'warning' : 'safe';
    const pct = Math.min(s.consumed_pct, 100);
    return `
      <div class="budget-item">
        <div class="budget-header">
          <div>
            <div class="budget-name">${s.name}</div>
            <div class="budget-amounts" style="margin-top:2px">
              ${Utils.formatUSD(s.spent_usd)} of ${Utils.formatUSD(s.amount_usd)} · ${s.period}
            </div>
          </div>
          <div style="text-align:right">
            <div style="font-size:20px;font-weight:700;color:${s.consumed_pct >= 100 ? 'var(--danger)' : s.consumed_pct >= 80 ? 'var(--warning)' : 'var(--accent)'}">${s.consumed_pct.toFixed(1)}%</div>
            <div style="font-size:11px;color:var(--text-muted)">${s.days_remaining} days left</div>
          </div>
        </div>
        <div class="budget-bar">
          <div class="budget-fill ${fillClass}" style="width:${pct}%"></div>
        </div>
        <div class="budget-meta">
          <span>Remaining: ${Utils.formatUSD(s.remaining_usd)}</span>
          ${s.projected_overage_usd ? `<span style="color:var(--danger)">⚠ Projected overage: ${Utils.formatUSD(s.projected_overage_usd)}</span>` : '<span style="color:var(--accent)">On track</span>'}
        </div>
      </div>
    `;
  }).join('');
}

// ── Alerts Page ────────────────────────────────────────────────────────────────
async function renderAlerts() {
  const alerts = await api.getAlerts({ limit: 50 });
  const container = document.getElementById('alerts-list');

  if (!alerts.length) {
    Utils.empty(container, 'No alerts — everything looks normal.');
    return;
  }

  const icons = { anomaly: '📈', budget_50: '💛', budget_80: '🟠', budget_100: '🔴', forecast_overrun: '📊' };
  container.innerHTML = alerts.map(a => `
    <div class="alert-item ${a.is_read ? '' : 'unread'} ${a.severity}" onclick="markRead('${a.id}', this)">
      <div class="alert-icon">${icons[a.alert_type] || '⚡'}</div>
      <div class="alert-content">
        <div class="alert-title">${a.title}</div>
        <div class="alert-desc">${a.description}</div>
        <div class="alert-meta">
          ${Utils.severityBadge(a.severity)}
          ${a.provider ? Utils.providerBadge(a.provider) : ''}
          ${a.service ? `<span style="color:var(--text-muted);margin-left:8px">${a.service}</span>` : ''}
          <span style="color:var(--text-muted);margin-left:8px">${Utils.formatDate(a.triggered_at)}</span>
        </div>
      </div>
      ${!a.is_read ? '<div style="width:8px;height:8px;border-radius:50%;background:var(--primary);flex-shrink:0;margin-top:6px"></div>' : ''}
    </div>
  `).join('');
}

async function markRead(id, el) {
  await api.markAlertRead(id);
  el.classList.remove('unread');
  const dot = el.querySelector('div:last-child');
  if (dot && dot.style.borderRadius) dot.remove();
  await updateAlertBadge();
}

// ── Tagging Compliance ────────────────────────────────────────────────────────
async function renderTagging() {
  const report = await api.getTaggingCompliance({ lookback_days: 30 });

  document.getElementById('tagging-score').textContent =
    `${report.summary.overall_compliance_pct}%`;

  // Score color
  const score = report.summary.overall_compliance_pct;
  const scoreEl = document.getElementById('tagging-score');
  scoreEl.style.color = score >= 80 ? 'var(--accent)' : score >= 60 ? 'var(--warning)' : 'var(--danger)';

  document.getElementById('tagging-untagged-cost').textContent =
    Utils.formatUSD(report.summary.untagged_cost_usd);
  document.getElementById('tagging-resources').textContent = report.summary.total_resources;

  // Per-tag scores
  const tagContainer = document.getElementById('tagging-by-tag');
  tagContainer.innerHTML = Object.entries(report.by_tag).map(([tag, data]) => `
    <div class="provider-item">
      <div class="provider-header">
        <span class="provider-name">
          <code style="font-size:12px;color:var(--primary)">${tag}</code>
        </span>
        <span>${data.compliance_pct}% (${data.compliant_count}/${data.total_count})</span>
      </div>
      <div class="progress-bar">
        <div class="progress-fill" style="width:${data.compliance_pct}%;background:${data.compliance_pct >= 80 ? 'var(--accent)' : data.compliance_pct >= 60 ? 'var(--warning)' : 'var(--danger)'}"></div>
      </div>
    </div>
  `).join('');

  // Non-compliant table
  const tbody = document.querySelector('#tagging-table tbody');
  tbody.innerHTML = report.top_non_compliant.map(r => `
    <tr>
      <td>${Utils.providerBadge(r.provider)}</td>
      <td>${r.service}</td>
      <td>${r.region}</td>
      <td class="amount">${Utils.formatUSD(r.monthly_cost_usd)}</td>
      <td>${r.missing_tags.map(t => `<span class="badge warning">${t}</span>`).join(' ')}</td>
    </tr>
  `).join('');
}

// ── Chart Renderers ──────────────────────────────────────────────────────────
function renderTrendChart(canvasId, trend, multiProvider) {
  if (charts[canvasId]) charts[canvasId].destroy();
  const ctx = document.getElementById(canvasId)?.getContext('2d');
  if (!ctx) return;

  const providers = [...new Set(trend.points.map(p => p.provider).filter(Boolean))];
  const colors = { aws: '#FF9900', azure: '#0078D4', gcp: '#4285F4', null: '#6366F1' };
  const labels = [...new Set(trend.points.map(p => p.date))].sort();

  let datasets;
  if (multiProvider && providers.length > 1) {
    datasets = providers.map(provider => ({
      label: provider.toUpperCase(),
      data: labels.map(date => {
        const p = trend.points.find(pt => pt.date === date && pt.provider === provider);
        return p ? p.amount_usd : 0;
      }),
      borderColor: colors[provider],
      backgroundColor: colors[provider] + '20',
      fill: true,
      tension: 0.4,
      borderWidth: 2,
      pointRadius: 0,
    }));
  } else {
    const dayMap = {};
    trend.points.forEach(p => { dayMap[p.date] = (dayMap[p.date] || 0) + p.amount_usd; });
    datasets = [{
      label: 'Total Spend',
      data: labels.map(d => dayMap[d] || 0),
      borderColor: '#6366F1',
      backgroundColor: 'rgba(99,102,241,0.15)',
      fill: true,
      tension: 0.4,
      borderWidth: 2,
      pointRadius: 0,
    }];
  }

  charts[canvasId] = new Chart(ctx, {
    type: 'line',
    data: { labels, datasets },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: 'index', intersect: false },
      plugins: {
        legend: { display: providers.length > 1 },
        tooltip: {
          callbacks: {
            label: ctx => ` ${ctx.dataset.label}: ${Utils.formatUSD(ctx.parsed.y)}`,
          },
        },
      },
      scales: {
        x: { grid: { display: false }, ticks: { maxTicksLimit: 8 } },
        y: {
          grid: { color: '#334155' },
          ticks: { callback: v => Utils.formatUSD(v, true) },
        },
      },
    },
  });
}

function renderForecastChart(canvasId, forecast) {
  if (charts[canvasId]) charts[canvasId].destroy();
  const ctx = document.getElementById(canvasId)?.getContext('2d');
  if (!ctx || !forecast.points.length) return;

  const labels = forecast.points.map(p => p.date);
  charts[canvasId] = new Chart(ctx, {
    type: 'line',
    data: {
      labels,
      datasets: [
        {
          label: 'Predicted',
          data: forecast.points.map(p => p.predicted_usd),
          borderColor: '#6366F1',
          backgroundColor: 'rgba(99,102,241,0.1)',
          fill: false,
          tension: 0.4,
          borderWidth: 2.5,
          pointRadius: 0,
        },
        {
          label: 'Upper bound (80% CI)',
          data: forecast.points.map(p => p.upper_bound_usd),
          borderColor: 'rgba(99,102,241,0.3)',
          backgroundColor: 'rgba(99,102,241,0.05)',
          fill: '+1',
          tension: 0.4,
          borderWidth: 1,
          borderDash: [4, 4],
          pointRadius: 0,
        },
        {
          label: 'Lower bound (80% CI)',
          data: forecast.points.map(p => p.lower_bound_usd),
          borderColor: 'rgba(99,102,241,0.3)',
          tension: 0.4,
          borderWidth: 1,
          borderDash: [4, 4],
          pointRadius: 0,
          fill: false,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: 'index', intersect: false },
      plugins: {
        tooltip: {
          callbacks: {
            label: ctx => ` ${ctx.dataset.label}: ${Utils.formatUSD(ctx.parsed.y)}`,
          },
        },
      },
      scales: {
        x: { grid: { display: false }, ticks: { maxTicksLimit: 10 } },
        y: {
          grid: { color: '#334155' },
          ticks: { callback: v => Utils.formatUSD(v, true) },
        },
      },
    },
  });
}

function renderAllocationChart(container, allocation) {
  if (!allocation.length) { Utils.empty(container, 'No tagged data for allocation.'); return; }
  const ctx = document.createElement('canvas');
  container.innerHTML = '';
  container.appendChild(ctx);

  if (charts.allocation) charts.allocation.destroy();
  const palette = ['#6366F1','#10B981','#F59E0B','#EF4444','#3B82F6','#8B5CF6','#06B6D4','#EC4899'];
  charts.allocation = new Chart(ctx, {
    type: 'doughnut',
    data: {
      labels: allocation.map(a => a.team),
      datasets: [{
        data: allocation.map(a => a.amount_usd),
        backgroundColor: palette,
        borderWidth: 2,
        borderColor: '#1E293B',
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      cutout: '65%',
      plugins: {
        legend: { position: 'right', labels: { boxWidth: 12, padding: 12 } },
        tooltip: {
          callbacks: {
            label: ctx => ` ${ctx.label}: ${Utils.formatUSD(ctx.parsed)} (${ctx.dataset.data.reduce((a,b)=>a+b,0) ? ((ctx.parsed/ctx.dataset.data.reduce((a,b)=>a+b,0))*100).toFixed(1) : 0}%)`,
          },
        },
      },
    },
  });
}

// ── Alert Bell ────────────────────────────────────────────────────────────────
async function updateAlertBadge() {
  try {
    const { unread } = await api.getUnreadCount();
    const badge = document.getElementById('alert-badge');
    if (badge) {
      badge.textContent = unread;
      badge.style.display = unread > 0 ? 'flex' : 'none';
    }
  } catch (_) {}
}

// ── App Init ──────────────────────────────────────────────────────────────────
async function init() {
  // Render user info
  if (api.currentUser) {
    const name = api.currentUser.full_name || api.currentUser.email;
    document.getElementById('user-name').textContent = name;
    document.getElementById('user-avatar-text').textContent = name[0].toUpperCase();
    document.getElementById('org-name').textContent = api.currentOrg?.name || '';
  }

  // Navigation
  document.querySelectorAll('.nav-item[data-page]').forEach(el => {
    el.addEventListener('click', () => navigate(el.dataset.page));
  });

  // Logout
  document.getElementById('logout-btn')?.addEventListener('click', () => {
    api.logout();
    window.location.reload();
  });

  // Filter change events
  ['costs-start', 'costs-end', 'costs-provider'].forEach(id => {
    document.getElementById(id)?.addEventListener('change', renderCosts);
  });
  ['forecast-horizon', 'forecast-provider'].forEach(id => {
    document.getElementById(id)?.addEventListener('change', renderForecast);
  });

  // Download buttons
  document.getElementById('btn-download-pdf')?.addEventListener('click', async () => {
    const d = new Date();
    await api.downloadMonthlyPdf(d.getFullYear(), d.getMonth() + 1);
  });
  document.getElementById('btn-download-csv')?.addEventListener('click', async () => {
    await api.downloadCostsCsv({ start_date: Utils.daysAgo(30), end_date: Utils.today() });
  });
  document.getElementById('btn-refresh-recs')?.addEventListener('click', async () => {
    Utils.toast('Refreshing recommendations…');
    await api.refreshRecommendations();
    renderRecommendations();
  });

  // Initial alert badge
  updateAlertBadge();
  setInterval(updateAlertBadge, 60000); // refresh every minute

  // Route from hash
  const hash = window.location.hash.replace('#', '');
  navigate(hash || 'dashboard');
}

window.addEventListener('DOMContentLoaded', init);
