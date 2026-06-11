/**
 * FinScope API Client
 * Wraps all backend calls with JWT auth, error handling, and loading states.
 */

const API_BASE = '/api/v1';

/**
 * Lee y parsea una clave de localStorage de forma segura.
 *
 * localStorage solo guarda strings: si en algún momento se le pasa
 * `undefined` (por ejemplo, JSON.stringify(undefined) devuelve el valor
 * `undefined`, que al guardarse se convierte en el texto literal "undefined"),
 * la próxima carga de la página intentaría hacer JSON.parse("undefined")
 * y lanzaría una excepción que tira abajo toda la inicialización de la app.
 *
 * Esta función evita ese escenario: ante cualquier valor ausente o corrupto,
 * devuelve `null` en lugar de propagar el error.
 */
function leerJSONSeguro(clave) {
  const crudo = localStorage.getItem(clave);
  if (!crudo || crudo === 'undefined') return null;
  try {
    return JSON.parse(crudo);
  } catch {
    console.warn(`Valor corrupto en localStorage["${clave}"], se ignora.`);
    return null;
  }
}

/** Guarda un valor en localStorage como JSON, sin escribir nunca "undefined". */
function guardarJSONSeguro(clave, valor) {
  if (valor === undefined || valor === null) {
    localStorage.removeItem(clave);
  } else {
    localStorage.setItem(clave, JSON.stringify(valor));
  }
}

class ApiClient {
  constructor() {
    this._token = localStorage.getItem('finscope_token');
    this._org = leerJSONSeguro('finscope_org');
    this._user = leerJSONSeguro('finscope_user');
  }

  get isAuthenticated() { return !!this._token; }
  get currentUser() { return this._user; }
  get currentOrg() { return this._org; }

  setSession(token, user) {
    this._token = token;
    this._user = user;
    this._org = user?.organization ?? null;
    localStorage.setItem('finscope_token', token);
    guardarJSONSeguro('finscope_user', user);
    guardarJSONSeguro('finscope_org', this._org);
  }

  clearSession() {
    this._token = null;
    this._user = null;
    this._org = null;
    localStorage.removeItem('finscope_token');
    localStorage.removeItem('finscope_user');
    localStorage.removeItem('finscope_org');
  }

  async _request(method, path, body = null, params = null) {
    const url = new URL(API_BASE + path, window.location.origin);
    if (params) {
      Object.entries(params).forEach(([k, v]) => {
        if (v !== null && v !== undefined) url.searchParams.set(k, v);
      });
    }

    const headers = { 'Content-Type': 'application/json' };
    if (this._token) headers['Authorization'] = `Bearer ${this._token}`;

    const res = await fetch(url, {
      method,
      headers,
      body: body ? JSON.stringify(body) : null,
    });

    if (res.status === 401) {
      this.clearSession();
      // Show login without reloading to avoid infinite loop
      const app = document.getElementById('app');
      const loginPage = document.getElementById('login-page');
      if (app) app.style.display = 'none';
      if (loginPage) loginPage.style.display = 'flex';
      return null;
    }

    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: 'Unknown error' }));
      throw new Error(err.detail || `HTTP ${res.status}`);
    }

    const ct = res.headers.get('content-type') || '';
    if (ct.includes('application/json')) return res.json();
    return res.blob(); // PDF, CSV
  }

  get = (path, params) => this._request('GET', path, null, params);
  post = (path, body) => this._request('POST', path, body);
  patch = (path, body) => this._request('PATCH', path, body);
  delete = (path) => this._request('DELETE', path);

  // ── Auth ────────────────────────────────────────────────────────────────────
  async login(email, password) {
    const data = await this.post('/auth/login', { email, password });
    this._token = data.access_token; // set token before calling /auth/me
    const user = await this.get('/auth/me');
    this.setSession(data.access_token, user);
    return user;
  }

  async logout() { this.clearSession(); }

  // ── Costs ───────────────────────────────────────────────────────────────────
  getCostSummary = (params) => this.get('/costs/summary', params);
  getCostTrend = (params) => this.get('/costs/trend', params);
  getCostBreakdown = (params) => this.get('/costs/breakdown', params);
  getCostAllocation = (params) => this.get('/costs/allocation', params);

  // ── Forecast ─────────────────────────────────────────────────────────────────
  getForecast = (params) => this.get('/forecast', params);

  // ── Alerts ───────────────────────────────────────────────────────────────────
  getAlerts = (params) => this.get('/alerts', params);
  getUnreadCount = () => this.get('/alerts/unread-count');
  markAlertRead = (id) => this.patch(`/alerts/${id}`, { is_read: true });
  runAnomalyDetection = (date) => this.post('/alerts/detect', null);

  // ── Recommendations ────────────────────────────────────────────────────────
  getRecommendations = (params) => this.get('/recommendations', params);
  getRecommendationsSummary = () => this.get('/recommendations/summary');
  updateRecommendation = (id, data) => this.patch(`/recommendations/${id}`, data);
  refreshRecommendations = () => this.post('/recommendations/refresh');
  getTaggingCompliance = (params) => this.get('/recommendations/tagging-compliance', params);

  // ── Budgets ─────────────────────────────────────────────────────────────────
  getBudgets = () => this.get('/budgets');
  getAllBudgetsStatus = () => this.get('/budgets/status/all');
  getBudgetStatus = (id) => this.get(`/budgets/${id}/status`);
  createBudget = (data) => this.post('/budgets', data);
  updateBudget = (id, data) => this.patch(`/budgets/${id}`, data);
  deleteBudget = (id) => this.delete(`/budgets/${id}`);

  // ── Cloud Accounts ──────────────────────────────────────────────────────────
  getCloudAccounts = () => this.get('/cloud-accounts');
  syncAccount = (id) => this.post(`/cloud-accounts/${id}/sync`);

  // ── Reports ─────────────────────────────────────────────────────────────────
  downloadMonthlyPdf = async (year, month) => {
    const blob = await this.get('/reports/monthly-pdf', { year, month });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `finscope-report-${year}-${String(month).padStart(2, '0')}.pdf`;
    a.click();
    URL.revokeObjectURL(url);
  };

  downloadCostsCsv = async (params) => {
    const blob = await this.get('/reports/costs-csv', params);
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'finscope-costs.csv';
    a.click();
    URL.revokeObjectURL(url);
  };
}

window.api = new ApiClient();
