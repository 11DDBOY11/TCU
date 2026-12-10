import { KeyboardEvent, Suspense, lazy, useEffect, useRef, useState } from 'react';
import { Activity, AlertTriangle, ArrowRightLeft, History, RefreshCw } from 'lucide-react';
import { api, RoleContext } from './api';
import { ConfirmDialog } from './components/ConfirmDialog';
import { ErrorBoundary } from './components/ErrorBoundary';
import { TabId, usePharmacyData } from './hooks/usePharmacyData';
import { formatIstTimestamp } from './utils/format';

const DashboardTab = lazy(() =>
  import('./components/DashboardTab').then((m) => ({ default: m.DashboardTab })),
);
const TimelineTab = lazy(() =>
  import('./components/TimelineTab').then((m) => ({ default: m.TimelineTab })),
);
const ReviewTab = lazy(() =>
  import('./components/ReviewTab').then((m) => ({ default: m.ReviewTab })),
);
const EvaluationTab = lazy(() =>
  import('./components/EvaluationTab').then((m) => ({ default: m.EvaluationTab })),
);

const TABS: Array<{ id: TabId; label: string }> = [
  { id: 'dashboard', label: 'Network Risk Dashboard' },
  { id: 'timeline', label: 'Shortage Detail & Replay' },
  { id: 'review', label: 'Transfer & Procurement Review' },
  { id: 'evaluation', label: 'Policy Replay, Backtest & Audit' },
];

/** Main application shell coordinating stakeholder roles, scenarios, and lazy-loaded tabs. */
export default function App() {
  const [tab, setTab] = useState<TabId>('dashboard');
  const [scenario, setScenario] = useState<string>('worked_ending_1');
  const [ctx, setCtx] = useState<RoleContext>({
    role: 'central_coordinator',
    facility: 'NETWORK',
  });
  const [busy, setBusy] = useState<boolean>(false);
  const [confirmReset, setConfirmReset] = useState<boolean>(false);
  const [bannerMsg, setBannerMsg] = useState<{
    type: 'ok' | 'danger' | 'warn';
    text: string;
  } | null>(null);
  const tabRefs = useRef<Record<string, HTMLButtonElement | null>>({});

  const {
    overview,
    alerts,
    selectedId,
    setSelectedId,
    replay,
    backtest,
    audit,
    coreLoading,
    evalLoading,
    stressMult,
    setStressMult,
    supplierDelay,
    setSupplierDelay,
    loadCore,
    loadEvaluation,
  } = usePharmacyData(ctx, scenario, tab);

  const selectedProposal = alerts.find((a) => a.id === selectedId) || alerts[0] || null;

  useEffect(() => {
    const active = TABS.find((t) => t.id === tab);
    document.title = `${active?.label ?? 'Dashboard'} — Last-Mile Pharmacy Ops`;
  }, [tab]);

  function handleTabKeyDown(e: KeyboardEvent<HTMLButtonElement>, index: number) {
    let nextIdx: number | null = null;
    if (e.key === 'ArrowRight') nextIdx = (index + 1) % TABS.length;
    else if (e.key === 'ArrowLeft') nextIdx = (index - 1 + TABS.length) % TABS.length;
    else if (e.key === 'Home') nextIdx = 0;
    else if (e.key === 'End') nextIdx = TABS.length - 1;
    if (nextIdx !== null) {
      e.preventDefault();
      const target = TABS[nextIdx];
      if (target) {
        setTab(target.id);
        tabRefs.current[target.id]?.focus();
      }
    }
  }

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
      setBannerMsg({
        type: 'danger',
        text: e instanceof Error ? e.message : 'Scenario switch failed',
      });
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

      <ConfirmDialog
        open={confirmReset}
        title="Reset Simulated Network"
        description="Reset the synthetic 3-facility database and re-seed all 3 demo scenarios?"
        confirmLabel="Reset & Re-seed"
        danger
        onCancel={() => setConfirmReset(false)}
        onConfirm={() => {
          setConfirmReset(false);
          void handleAction(
            () => api.resetDemo(ctx, scenario),
            'Demo database reset & re-simulated.',
          );
        }}
      />

      <div className="sim-banner">
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <span className="sim-pill">SIMULATED MVP</span>
          <span>
            Synthetic 3-facility network (180 days history). No patient identifiers or live ordering
            systems connected.
          </span>
        </div>
        <div>
          Snapshot: <strong>{formatIstTimestamp(overview?.snapshot_timestamp)}</strong>
        </div>
      </div>

      <header className="topbar">
        <div className="brand">
          <h1>Last-Mile Pharmacy Decision Support</h1>
          <p>Predictive Stockout Intelligence · FEFO Expiry · Constrained Redistribution</p>
        </div>

        <div className="controls">
          <label
            htmlFor="demo-scenario-select"
            style={{ fontSize: '0.78rem', color: 'var(--muted)' }}
          >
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

          <label htmlFor="demo-role-select" style={{ fontSize: '0.78rem', color: 'var(--muted)' }}>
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
              onChange={(e) =>
                setCtx({ ...ctx, facility: e.target.value as RoleContext['facility'] })
              }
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
              onClick={() => setConfirmReset(true)}
            >
              <RefreshCw size={14} /> Reset Demo
            </button>
          )}
        </div>
      </header>

      <nav aria-label="Pharmacy decision-support views">
        <div className="nav-tabs" role="tablist">
          {TABS.map((t, idx) => {
            const icon =
              t.id === 'dashboard' ? (
                <Activity size={14} style={{ marginRight: 6, verticalAlign: -2 }} />
              ) : t.id === 'timeline' ? (
                <AlertTriangle size={14} style={{ marginRight: 6, verticalAlign: -2 }} />
              ) : t.id === 'review' ? (
                <ArrowRightLeft size={14} style={{ marginRight: 6, verticalAlign: -2 }} />
              ) : (
                <History size={14} style={{ marginRight: 6, verticalAlign: -2 }} />
              );
            return (
              <button
                key={t.id}
                ref={(el) => {
                  tabRefs.current[t.id] = el;
                }}
                id={`tab-${t.id}`}
                type="button"
                role="tab"
                tabIndex={tab === t.id ? 0 : -1}
                aria-selected={tab === t.id}
                aria-controls={tab === t.id ? `panel-${t.id}` : undefined}
                className={`tab-btn ${tab === t.id ? 'active' : ''}`}
                onClick={() => setTab(t.id)}
                onKeyDown={(e) => handleTabKeyDown(e, idx)}
              >
                {icon}
                {t.label}
              </button>
            );
          })}
        </div>
      </nav>

      <main id="main-content" className="container">
        {bannerMsg && (
          <div
            className={`alert-box alert-${bannerMsg.type}`}
            role={bannerMsg.type === 'danger' ? 'alert' : 'status'}
            aria-live={bannerMsg.type === 'danger' ? 'assertive' : 'polite'}
          >
            <strong>{bannerMsg.type === 'danger' ? 'Blocked / Error: ' : ''}</strong>
            {bannerMsg.text}
          </div>
        )}

        {ctx.role === 'doctor' && (
          <div className="alert-box alert-warn" role="note">
            <strong>Clinical Availability View (Doctor / Clinical Lead):</strong> Shows stock
            status, expected recovery, and last update timestamp. Authorized clinical leads may set
            medicine criticality below.{' '}
            <em>No treatment substitutions are recommended by this system.</em>
          </div>
        )}

        <ErrorBoundary>
          <Suspense
            fallback={
              <div className="card" role="status" aria-busy="true">
                Loading view...
              </div>
            }
          >
            {tab === 'dashboard' && (
              <DashboardTab
                ctx={ctx}
                scenario={scenario}
                overview={overview}
                alerts={alerts}
                loading={coreLoading}
                onSelectScenario={handleScenarioSwitch}
                onInspect={(id) => {
                  setSelectedId(id);
                  setTab('timeline');
                }}
                onUpdateCriticality={(medicineId, skuCode, criticality) =>
                  handleAction(
                    () => api.updateCriticality(ctx, medicineId, criticality),
                    `Updated ${skuCode} criticality to ${criticality}.`,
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
                    'Proposal approved & donor stock atomically reserved.',
                  )
                }
                onReject={(id, reason) =>
                  handleAction(
                    () => api.rejectProposal(ctx, id, reason),
                    'Proposal rejected & reason logged.',
                  )
                }
                onDispatch={(id) =>
                  handleAction(
                    () => api.dispatchProposal(ctx, id),
                    'Simulated dispatch recorded: donor stock deducted, shipment In Transit.',
                  )
                }
                onReceive={(id) =>
                  handleAction(
                    () => api.receiveProposal(ctx, id),
                    'Simulated receipt confirmed: recipient inventory updated.',
                  )
                }
                onCancel={(id) =>
                  handleAction(
                    () => api.cancelProposal(ctx, id, 'Cancelled before dispatch'),
                    'Proposal cancelled & reservation released.',
                  )
                }
              />
            )}

            {tab === 'evaluation' && (
              <EvaluationTab
                ctx={ctx}
                scenario={scenario}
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
          </Suspense>
        </ErrorBoundary>
      </main>

      <footer
        style={{
          textAlign: 'center',
          padding: '1rem',
          fontSize: '0.78rem',
          color: 'var(--muted)',
          borderTop: '1px solid var(--border)',
        }}
      >
        TCU Last-Mile Pharmacy Operations Decision-Support MVP · Simulated Operational Records Only
        · Zero Patient PII
      </footer>
    </div>
  );
}
