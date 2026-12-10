import {
  AuditEventItem,
  BacktestResponse,
  CSVImportResult,
  NetworkOverview,
  PolicyReplayResponse,
  Proposal,
} from './types';

export interface RoleContext {
  role: 'central_coordinator' | 'pharmacist' | 'procurement_manager' | 'doctor' | 'viewer';
  facility: 'NETWORK' | 'FAC-A' | 'FAC-B' | 'FAC-C';
}

const API_BASE = '/api';
const tokenCache = new Map<string, string>();

async function request<T>(path: string, ctx: RoleContext, options: RequestInit = {}): Promise<T> {
  const token = tokenCache.get(`${ctx.role}:${ctx.facility}`);
  const authHeader: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      'X-Demo-Role': ctx.role,
      'X-Demo-Facility': ctx.facility,
      ...authHeader,
      ...(options.headers || {}),
    },
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `HTTP ${res.status}`);
  }
  const ct = res.headers.get('content-type') || '';
  if (!ct.includes('application/json')) {
    throw new Error(
      'Backend server is starting up or unreachable — please refresh in a few seconds.',
    );
  }
  return res.json() as Promise<T>;
}

export const api = {
  ensureToken: async (ctx: RoleContext): Promise<void> => {
    const key = `${ctx.role}:${ctx.facility}`;
    if (tokenCache.has(key)) return;
    const res = await fetch(`${API_BASE}/auth/demo-login`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ role: ctx.role, facility: ctx.facility }),
    });
    if (res.ok) {
      const data = (await res.json()) as { access_token?: string };
      if (data.access_token) tokenCache.set(key, data.access_token);
    }
  },
  getOverview: (ctx: RoleContext) => request<NetworkOverview>('/network/overview', ctx),
  getAlerts: (ctx: RoleContext, scenario?: string) =>
    request<{ is_simulated: boolean; count: number; alerts: Proposal[] }>(
      `/alerts${scenario ? `?scenario=${scenario}` : ''}`,
      ctx,
    ),
  runSimulation: (ctx: RoleContext, scenario: string, horizon_days = 14) =>
    request<{ snapshot_id: string; proposals_generated: number }>('/simulation/runs', ctx, {
      method: 'POST',
      body: JSON.stringify({ scenario, horizon_days }),
    }),
  resetDemo: (ctx: RoleContext, scenario: string) =>
    request<{ reset: boolean }>(`/demo/reset?scenario=${scenario}`, ctx, { method: 'POST' }),
  approveProposal: (ctx: RoleContext, id: number, revised_qty?: number, note?: string) =>
    request<Proposal>(`/proposals/${id}/approve`, ctx, {
      method: 'POST',
      body: JSON.stringify({
        revised_qty: revised_qty ?? null,
        idempotency_key: `ui-${id}-${Date.now()}`,
        note,
      }),
    }),
  rejectProposal: (ctx: RoleContext, id: number, reason: string) =>
    request<Proposal>(`/proposals/${id}/reject`, ctx, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    }),
  dispatchProposal: (ctx: RoleContext, id: number) =>
    request<Proposal>(`/proposals/${id}/dispatch`, ctx, {
      method: 'POST',
      body: JSON.stringify({}),
    }),
  receiveProposal: (ctx: RoleContext, id: number) =>
    request<Proposal>(`/proposals/${id}/receive`, ctx, {
      method: 'POST',
      body: JSON.stringify({}),
    }),
  cancelProposal: (ctx: RoleContext, id: number, note?: string) =>
    request<Proposal>(`/proposals/${id}/cancel`, ctx, {
      method: 'POST',
      body: JSON.stringify({ note }),
    }),
  getPolicyReplay: (ctx: RoleContext, stressMultiplier = 1.0, supplierDelay = 0) =>
    request<PolicyReplayResponse>(
      `/evaluation/replay?stress_demand_multiplier=${stressMultiplier}&supplier_delay_days=${supplierDelay}`,
      ctx,
    ),
  getBacktest: (ctx: RoleContext, horizon = 7) =>
    request<BacktestResponse>(`/evaluation/backtest?horizon_days=${horizon}`, ctx),
  getAudit: (ctx: RoleContext) =>
    request<{ is_simulated: boolean; events: AuditEventItem[] }>('/audit', ctx),
  updateCriticality: (ctx: RoleContext, medicineId: number, criticality: string, reason?: string) =>
    request<{ id: number; sku_code: string; criticality: string }>(
      `/medicines/${medicineId}/criticality`,
      ctx,
      {
        method: 'PATCH',
        body: JSON.stringify({ criticality, reason }),
      },
    ),
  uploadCsv: async (
    ctx: RoleContext,
    templateType: string,
    file: File,
  ): Promise<CSVImportResult> => {
    const form = new FormData();
    form.append('template_type', templateType);
    form.append('file', file);
    const res = await fetch(`${API_BASE}/imports`, {
      method: 'POST',
      headers: {
        'X-Demo-Role': ctx.role,
        'X-Demo-Facility': ctx.facility,
      },
      body: form,
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || `HTTP ${res.status}`);
    }
    return res.json() as Promise<CSVImportResult>;
  },
};
