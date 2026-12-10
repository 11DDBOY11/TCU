import { useEffect, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  ArrowRightLeft,
  History,
  RefreshCw,
} from 'lucide-react';
import { api, RoleContext } from './api';
import { DashboardTab } from './components/DashboardTab';
import { EvaluationTab } from './components/EvaluationTab';
import { ReviewTab } from './components/ReviewTab';
import { TimelineTab } from './components/TimelineTab';
import {
  AuditEventItem,
  BacktestResponse,
  NetworkOverview,
  PolicyReplayResponse,
  Proposal,
} from './types';

type Tab = 'dashboard' | 'timeline' | 'review' | 'evaluation';

export default function App() {
  const [tab, setTab] = useState<Tab>('dashboard');
  const [scenario, setScenario] = useState<string>('worked_ending_1');
  const [ctx, setCtx] = useState<RoleContext>({
    role: 'central_coordinator',
    facility: 'NETWORK',
  });

  const [overview, setOverview] = useState<NetworkOverview | null>(null);
  const [alerts, setAlerts] = useState<Proposal[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [replay, setReplay] = useState<PolicyReplayResponse | null>(null);
  const [backtest, setBacktest] = useState<BacktestResponse | null>(null);
  const [audit, setAudit] = useState<AuditEventItem[]>([]);

  const [stressMult, setStressMult] = useState<number>(1.0);
  const [supplierDelay, setSupplierDelay] = useState<number>(0);
  const [evalLoading, setEvalLoading] = useState<boolean>(false);
  const [busy, setBusy] = useState<boolean>(false);
  const [bannerMsg, setBannerMsg] = useState<{ type: 'ok' | 'danger' | 'warn'; text: string } | null>(null);

  const selectedProposal = alerts.find((a) => a.id === selectedId) || alerts[0] || null;

  async function loadCore(activeScenario = scenario) {
    try {
      const [ov, al] = await Promise.all([
        api.getOverview(ctx),
        api.getAlerts(ctx, activeScenario),
      ]);
      setOverview(ov);
      const alertList = al.alerts || [];
      setAlerts(alertList);
      if (alertList.length > 0 && !alertList.some((x) => x.id === selectedId)) {
        const medX = alertList.find((x) => x.medicine_sku === 'MED-X');
        setSelectedId((medX || alertList[0]).id);
      }
    } catch (e) {
      setBannerMsg({ type: 'danger', text: e instanceof Error ? e.message : 'Failed to load data' });
    }
  }

  async function loadEvaluation() {
    setEvalLoading(true);
    try {
      const [rp, bt, au] = await Promise.all([
        api.getPolicyReplay(ctx, stressMult, supplierDelay),
        api.getBacktest(ctx, 7),
        api.getAudit(ctx),
      ]);
      setReplay(rp);
      setBacktest(bt);
      setAudit(au.events || []);
    } catch (e) {
      setBannerMsg({ type: 'danger', text: e instanceof Error ? e.message : 'Failed to load evaluation data' });
    } finally {
      setEvalLoading(false);
    }
  }

  useEffect(() => {
    loadCore();
  }, [ctx.role, ctx.facility, scenario]);

  useEffect(() => {
    if (tab === 'evaluation') {
      loadEvaluation();
    }
  }, [tab]);

  async function handleScenarioSwitch(newScenario: string) {
    setScenario(newScenario);
    setBusy(true);
    setBannerMsg(null);
    try {
      const canRunSim = ctx.role === 'central_coordinator' || ctx.role === 'procurement_manager';
      if (canRunSim) {
        await api.runSimulation(ctx, newScenario, 14);
      }
      await loadCore(newScenario);
      setBannerMsg({
        type: newScenario === 'worked_ending_2' ? 'warn' : 'ok',
        text:
          newScenario === 'worked_ending_1'
            ? 'Ending 1 loaded: Safe 6-unit transfer from Facility B closes Facility A gap before day-7 PO.'
            : newScenario === 'worked_ending_2'
            ? 'Ending 2 loaded: Route B->A delayed past shortage; unsafe transfer refused & escalated to procurement.'
            : 'Network 180-day pooled GBM forecast scenario loaded.',
      });
    } catch (e) {
      setBannerMsg({ type: 'danger', text: e instanceof Error ? e.message : 'Scenario switch failed' });
    } finally {
      setBusy(false);
    }
  }

  async function handleAction(fn: () => Promise<unknown>, successText: string) {
    setBusy(true);
    setBannerMsg(null);
    try {
      await fn();
      await loadCore();
      if (tab === 'evaluation') {
        await loadEvaluation();
      }
      setBannerMsg({ type: 'ok', text: successText });
    } catch (e) {
      setBannerMsg({ type: 'danger', text: e instanceof Error ? e.message : 'Action failed' });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <a href="#main-content" className="skip-link">
        Skip to main content
      </a>

      <div className="sim-banner">
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <span className="sim-pill">SIMULATED MVP</span>
          <span>
            Synthetic 3-facility network (180 days history). No patient identifiers or live ordering systems connected.
          </span>
        </div>
        <div>
          Snapshot:{' '}
          <strong>
            {overview?.snapshot_timestamp
              ? new Date(overview.snapshot_timestamp).toLocaleString('en-IN', {
                  timeZone: 'Asia/Kolkata',
                  dateStyle: 'medium',
                  timeStyle: 'short',
                }) + ' IST'
              : '—'}
          </strong>
        </div>
      </div>

      <header className="topbar">
        <div className="brand">
          <h1>Last-Mile Pharmacy Decision Support</h1>
          <p>Predictive Stockout Intelligence · FEFO Expiry · Constrained Redistribution</p>
        </div>

        <div className="controls">
          <label htmlFor="demo-scenario-select" style={{ fontSize: 12, color: 'var(--muted)' }}>
            Demo Scenario:{' '}
            <select
              id="demo-scenario-select"
              name="demo_scenario"
              value={scenario}
              onChange={(e) => handleScenarioSwitch(e.target.value)}
              disabled={busy}
            >
              <option value="worked_ending_1">Ending 1: Safe Transfer (6u B→A)</option>
              <option value="worked_ending_2">Ending 2: Unsafe Transfer Refused</option>
              <option value="network_forecast">Network 180d Pooled Forecast</option>
            </select>
          </label>

          <label htmlFor="demo-role-select" style={{ fontSize: 12, color: 'var(--muted)' }}>
            Role:{' '}
            <select
              id="demo-role-select"
              name="demo_role"
              value={ctx.role}
              onChange={(e) => {
                const role = e.target.value as RoleContext['role'];
                setCtx({
                  role,
                  facility: role === 'pharmacist' ? 'FAC-B' : 'NETWORK',
                });
              }}
            >
              <option value="central_coordinator">Central Coordinator</option>
              <option value="pharmacist">Site Pharmacist</option>
              <option value="doctor">Doctor / Clinical Lead</option>
              <option value="procurement_manager">Procurement Manager</option>
              <option value="viewer">Viewer (Read-only)</option>
            </select>
          </label>

          {ctx.role === 'pharmacist' && (
            <select
              id="demo-facility-select"
              name="demo_facility"
              aria-label="Pharmacist facility"
              value={ctx.facility}
              onChange={(e) => setCtx({ ...ctx, facility: e.target.value as RoleContext['facility'] })}
            >
              <option value="FAC-A">FAC-A (Recipient)</option>
              <option value="FAC-B">FAC-B (Donor)</option>
              <option value="FAC-C">FAC-C (Constrained)</option>
            </select>
          )}

          {(ctx.role === 'central_coordinator' || ctx.role === 'procurement_manager') && (
            <button
              type="button"
              className="btn"
              disabled={busy}
              onClick={() => handleAction(() => api.resetDemo(ctx, scenario), 'Demo database reset & re-simulated.')}
            >
              <RefreshCw size={14} /> Reset Demo
            </button>
          )}
        </div>
      </header>

      <nav className="nav-tabs" role="tablist" aria-label="Pharmacy decision-support views">
        <button
          id="tab-dashboard"
          type="button"
          role="tab"
          aria-selected={tab === 'dashboard'}
          aria-controls="panel-dashboard"
          className={`tab-btn ${tab === 'dashboard' ? 'active' : ''}`}
          onClick={() => setTab('dashboard')}
        >
          <Activity size={14} style={{ marginRight: 6, verticalAlign: -2 }} />
          Network Risk Dashboard
        </button>
        <button
          id="tab-timeline"
          type="button"
          role="tab"
          aria-selected={tab === 'timeline'}
          aria-controls="panel-timeline"
          className={`tab-btn ${tab === 'timeline' ? 'active' : ''}`}
          onClick={() => setTab('timeline')}
        >
          <AlertTriangle size={14} style={{ marginRight: 6, verticalAlign: -2 }} />
          Shortage Detail & Replay
        </button>
        <button
          id="tab-review"
          type="button"
          role="tab"
          aria-selected={tab === 'review'}
          aria-controls="panel-review"
          className={`tab-btn ${tab === 'review' ? 'active' : ''}`}
          onClick={() => setTab('review')}
        >
          <ArrowRightLeft size={14} style={{ marginRight: 6, verticalAlign: -2 }} />
          Transfer & Procurement Review
        </button>
        <button
          id="tab-evaluation"
          type="button"
          role="tab"
          aria-selected={tab === 'evaluation'}
          aria-controls="panel-evaluation"
          className={`tab-btn ${tab === 'evaluation' ? 'active' : ''}`}
          onClick={() => setTab('evaluation')}
        >
          <History size={14} style={{ marginRight: 6, verticalAlign: -2 }} />
          Policy Replay, Backtest & Audit
        </button>
      </nav>

      <main id="main-content" className="container">
        {bannerMsg && (
          <div className={`alert-box alert-${bannerMsg.type}`} role="status" aria-live="polite">
            <strong>{bannerMsg.type === 'danger' ? 'Blocked / Error: ' : ''}</strong>
            {bannerMsg.text}
          </div>
        )}

        {ctx.role === 'doctor' && (
          <div className="alert-box alert-warn">
            <strong>Clinical Availability View (Doctor / Clinical Lead):</strong> Shows stock status, expected recovery,
            and last update timestamp. Authorized clinical leads may set medicine criticality below.{' '}
            <em>No treatment substitutions are recommended by this system.</em>
          </div>
        )}

        {tab === 'dashboard' && (
          <DashboardTab
            ctx={ctx}
            scenario={scenario}
            overview={overview}
            alerts={alerts}
            onInspect={(id) => {
              setSelectedId(id);
              setTab('timeline');
            }}
            onUpdateCriticality={(medicineId, skuCode, criticality) =>
              handleAction(
                () => api.updateCriticality(ctx, medicineId, criticality),
                `Updated ${skuCode} criticality to ${criticality}.`
              )
            }
          />
        )}

        {tab === 'timeline' && (
          <TimelineTab proposal={selectedProposal} onProceedToReview={() => setTab('review')} />
        )}

        {tab === 'review' && (
          <ReviewTab
            ctx={ctx}
            proposal={selectedProposal}
            busy={busy}
            onApprove={(id, revisedQty) =>
              handleAction(
                () => api.approveProposal(ctx, id, revisedQty),
                'Proposal approved & donor stock atomically reserved.'
              )
            }
            onReject={(id, reason) =>
              handleAction(() => api.rejectProposal(ctx, id, reason), 'Proposal rejected & reason logged.')
            }
            onDispatch={(id) =>
              handleAction(
                () => api.dispatchProposal(ctx, id),
                'Simulated dispatch recorded: donor stock deducted, shipment In Transit.'
              )
            }
            onReceive={(id) =>
              handleAction(
                () => api.receiveProposal(ctx, id),
                'Simulated receipt confirmed: recipient inventory updated.'
              )
            }
            onCancel={(id) =>
              handleAction(
                () => api.cancelProposal(ctx, id, 'Cancelled before dispatch'),
                'Proposal cancelled & reservation released.'
              )
            }
          />
        )}

        {tab === 'evaluation' && (
          <EvaluationTab
            ctx={ctx}
            replay={replay}
            backtest={backtest}
            audit={audit}
            evalLoading={evalLoading}
            busy={busy}
            stressMult={stressMult}
            supplierDelay={supplierDelay}
            onStressChange={setStressMult}
            onDelayChange={setSupplierDelay}
            onRerunReplay={loadEvaluation}
            onCsvImported={async () => {
              await loadCore();
              await loadEvaluation();
            }}
            onError={(msg) => setBannerMsg({ type: 'danger', text: msg })}
          />
        )}
      </main>
    </div>
  );
}
