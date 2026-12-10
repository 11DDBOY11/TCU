import { useEffect, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  ArrowRightLeft,
  CheckCircle2,
  ClipboardCheck,
  History,
  RefreshCw,
  ShieldAlert,
  Truck,
} from 'lucide-react';
import { api, RoleContext } from './api';

type Tab = 'dashboard' | 'timeline' | 'review' | 'evaluation';

export default function App() {
  const [tab, setTab] = useState<Tab>('dashboard');
  const [scenario, setScenario] = useState<string>('worked_ending_1');
  const [ctx, setCtx] = useState<RoleContext>({
    role: 'central_coordinator',
    facility: 'NETWORK',
  });

  const [overview, setOverview] = useState<any>(null);
  const [alerts, setAlerts] = useState<any[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [replay, setReplay] = useState<any>(null);
  const [backtest, setBacktest] = useState<any>(null);
  const [audit, setAudit] = useState<any[]>([]);

  const [stressMult, setStressMult] = useState<number>(1.0);
  const [supplierDelay, setSupplierDelay] = useState<number>(0);
  const [rejectReason, setRejectReason] = useState<string>('');
  const [revisedQty, setRevisedQty] = useState<string>('');
  const [csvTemplate, setCsvTemplate] = useState<string>('batches');
  const [csvFile, setCsvFile] = useState<File | null>(null);
  const [csvResult, setCsvResult] = useState<any>(null);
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
      setAlerts(al.alerts || []);
      if (al.alerts?.length > 0 && !al.alerts.some((x: any) => x.id === selectedId)) {
        const medX = al.alerts.find((x: any) => x.medicine_sku === 'MED-X');
        setSelectedId((medX || al.alerts[0]).id);
      }
    } catch (e: any) {
      setBannerMsg({ type: 'danger', text: e.message || 'Failed to load data' });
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
    } catch (e: any) {
      setBannerMsg({ type: 'danger', text: e.message || 'Failed to load evaluation data' });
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
    } catch (e: any) {
      setBannerMsg({ type: 'danger', text: e.message });
    } finally {
      setBusy(false);
    }
  }

  async function handleAction(fn: () => Promise<any>, successText: string) {
    setBusy(true);
    setBannerMsg(null);
    try {
      await fn();
      await loadCore();
      if (tab === 'evaluation') {
        await loadEvaluation();
      }
      setBannerMsg({ type: 'ok', text: successText });
    } catch (e: any) {
      setBannerMsg({ type: 'danger', text: e.message });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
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
          role="tab"
          aria-selected={tab === 'dashboard'}
          className={`tab-btn ${tab === 'dashboard' ? 'active' : ''}`}
          onClick={() => setTab('dashboard')}
        >
          <Activity size={14} style={{ marginRight: 6, verticalAlign: -2 }} />
          Network Risk Dashboard
        </button>
        <button
          role="tab"
          aria-selected={tab === 'timeline'}
          className={`tab-btn ${tab === 'timeline' ? 'active' : ''}`}
          onClick={() => setTab('timeline')}
        >
          <AlertTriangle size={14} style={{ marginRight: 6, verticalAlign: -2 }} />
          Shortage Detail & Replay
        </button>
        <button
          role="tab"
          aria-selected={tab === 'review'}
          className={`tab-btn ${tab === 'review' ? 'active' : ''}`}
          onClick={() => setTab('review')}
        >
          <ArrowRightLeft size={14} style={{ marginRight: 6, verticalAlign: -2 }} />
          Transfer & Procurement Review
        </button>
        <button
          role="tab"
          aria-selected={tab === 'evaluation'}
          className={`tab-btn ${tab === 'evaluation' ? 'active' : ''}`}
          onClick={() => setTab('evaluation')}
        >
          <History size={14} style={{ marginRight: 6, verticalAlign: -2 }} />
          Policy Replay, Backtest & Audit
        </button>
      </nav>

      <main className="container">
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
          <>
            <div className="grid-4">
              <div className="card">
                <div className="kpi-label">Active Proposals / Alerts</div>
                <div className="kpi-val">{alerts.length}</div>
                <div style={{ fontSize: 12, color: 'var(--muted)' }}>Scenario: {scenario}</div>
              </div>
              <div className="card">
                <div className="kpi-label">Critical SKUs at Risk</div>
                <div className="kpi-val" style={{ color: 'var(--danger)' }}>
                  {alerts.filter((a) => a.criticality === 'critical').length}
                </div>
                <div style={{ fontSize: 12, color: 'var(--muted)' }}>Prioritized in rules engine</div>
              </div>
              <div className="card">
                <div className="kpi-label">Expiring Units Saved</div>
                <div className="kpi-val" style={{ color: 'var(--ok)' }}>
                  {alerts.reduce((acc, a) => acc + (a.expiry_saved_units || 0), 0)}
                </div>
                <div style={{ fontSize: 12, color: 'var(--muted)' }}>FEFO at-risk batch recovery</div>
              </div>
              <div className="card">
                <div className="kpi-label">Network Facilities</div>
                <div className="kpi-val">{overview?.facilities?.length || 3}</div>
                <div style={{ fontSize: 12, color: 'var(--muted)' }}>12 SKUs · 180d history</div>
              </div>
            </div>

            <div className="card">
              <h2>Actionable Alerts & Proposals</h2>
              {alerts.length === 0 ? (
                <p style={{ color: 'var(--muted)' }}>No alerts for current role/facility scope.</p>
              ) : (
                <table>
                  <thead>
                    <tr>
                      <th>Code</th>
                      <th>Medicine</th>
                      <th>Criticality</th>
                      <th>Recipient</th>
                      <th>First Shortage</th>
                      <th>Action</th>
                      <th>Status</th>
                      <th></th>
                    </tr>
                  </thead>
                  <tbody>
                    {alerts.map((a) => (
                      <tr key={a.id}>
                        <td><code>{a.proposal_code}</code></td>
                        <td><strong>{a.medicine_name}</strong></td>
                        <td><span className={`badge badge-${a.criticality}`}>{a.criticality}</span></td>
                        <td>{a.to_facility_code}</td>
                        <td>Day {a.first_shortage_day} (gap {a.uncovered_gap_units}u)</td>
                        <td>
                          {a.action_type === 'transfer'
                            ? `Transfer ${a.proposed_qty}u from ${a.from_facility_code} (${a.batch_code}), ETA Day ${a.eta_day}`
                            : `Escalate Procurement (${a.procurement_qty}u)`}
                        </td>
                        <td>
                          <span className={`badge ${a.status === 'Escalated/Procurement' ? 'badge-warn' : 'badge-ok'}`}>
                            {a.status}
                          </span>
                        </td>
                        <td>
                          <button
                            className="btn"
                            onClick={() => {
                              setSelectedId(a.id);
                              setTab('timeline');
                            }}
                          >
                            Inspect
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>

            <div className="card">
              <h2>Network Inventory Snapshot (All 12 SKUs × 3 Facilities)</h2>
              <table>
                <thead>
                  <tr>
                    <th>SKU</th>
                    <th>Medicine</th>
                    <th>Criticality</th>
                    <th>Storage</th>
                    <th>FAC-A (Avail / PO)</th>
                    <th>FAC-B (Avail / Exp≤14d)</th>
                    <th>FAC-C (Avail)</th>
                    <th>Clinical Status & Recovery</th>
                  </tr>
                </thead>
                <tbody>
                  {(overview?.stock_matrix || []).map((row: any) => {
                    const medAlert = alerts.find((a) => a.medicine_sku === row.sku_code);
                    const canEditCrit = ctx.role === 'doctor' || ctx.role === 'central_coordinator';
                    return (
                      <tr key={row.sku_code}>
                        <td><code>{row.sku_code}</code></td>
                        <td>{row.display_name}</td>
                        <td>
                          {canEditCrit ? (
                            <select
                              value={row.criticality}
                              onChange={(e) =>
                                handleAction(
                                  () => api.updateCriticality(ctx, row.medicine_id, e.target.value),
                                  `Updated ${row.sku_code} criticality to ${e.target.value}.`
                                )
                              }
                            >
                              <option value="critical">critical</option>
                              <option value="essential">essential</option>
                              <option value="standard">standard</option>
                            </select>
                          ) : (
                            <span className={`badge badge-${row.criticality}`}>{row.criticality}</span>
                          )}
                        </td>
                        <td>{row.storage_type}</td>
                        <td>
                          <strong>{row.facilities['FAC-A']?.available ?? 0}</strong>u
                          {row.facilities['FAC-A']?.inbound_pos?.length > 0 && (
                            <span style={{ fontSize: 11, color: 'var(--primary)', marginLeft: 6 }}>
                              (+{row.facilities['FAC-A'].inbound_pos[0].quantity}u PO day {row.facilities['FAC-A'].inbound_pos[0].arrival_day})
                            </span>
                          )}
                        </td>
                        <td>
                          <strong>{row.facilities['FAC-B']?.available ?? 0}</strong>u
                          {(row.facilities['FAC-B']?.expiring_within_14d ?? 0) > 0 && (
                            <span style={{ fontSize: 11, color: 'var(--warn)', marginLeft: 6 }}>
                              ({row.facilities['FAC-B'].expiring_within_14d}u exp≤14d)
                            </span>
                          )}
                        </td>
                        <td><strong>{row.facilities['FAC-C']?.available ?? 0}</strong>u</td>
                        <td style={{ fontSize: 12 }}>
                          {medAlert ? (
                            medAlert.action_type === 'transfer' ? (
                              <span className="badge badge-warn">
                                Recovery ETA Day {medAlert.eta_day} ({medAlert.status})
                              </span>
                            ) : (
                              <span className="badge badge-critical">
                                Shortage Day {medAlert.first_shortage_day} (Escalated)
                              </span>
                            )
                          ) : (
                            <span className="badge badge-ok">Available</span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </>
        )}

        {tab === 'timeline' && selectedProposal && (
          <>
            <div className="card">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10 }}>
                <div>
                  <h2 style={{ marginBottom: 4 }}>
                    {selectedProposal.medicine_name} at {selectedProposal.to_facility_name}
                  </h2>
                  <div style={{ fontSize: 13, color: 'var(--muted)' }}>
                    Proposal <code>{selectedProposal.proposal_code}</code> · Forecast Confidence:{' '}
                    <strong>{selectedProposal.confidence.toUpperCase()}</strong> · Rule Version:{' '}
                    <code>{selectedProposal.rule_version}</code>
                  </div>
                </div>
                <button className="btn btn-primary" onClick={() => setTab('review')}>
                  Proceed to Review & Approval →
                </button>
              </div>
            </div>

            <div className="grid-2">
              <div className="card">
                <h3>Without Action (Baseline Projection)</h3>
                <div className="alert-box alert-danger">
                  First unmet demand on <strong>Day {selectedProposal.first_shortage_day}</strong> · Total gap before PO:{' '}
                  <strong>{selectedProposal.uncovered_gap_units} units</strong>
                </div>
                <div className="timeline-bars">
                  {(selectedProposal.timeline_before || []).slice(0, 10).map((d: any) => (
                    <div key={d.day} className="bar-col" title={`Day ${d.day}: End=${d.ending_stock}, Unmet=${d.unmet}`}>
                      <div
                        className="bar-fill"
                        style={{
                          height: `${Math.min(100, Math.max(6, d.ending_stock * 2.2))}px`,
                          background: d.unmet > 0 ? 'var(--danger)' : '#94a3b8',
                        }}
                      />
                      <span className="bar-label">D{d.day}</span>
                    </div>
                  ))}
                </div>
              </div>

              <div className="card">
                <h3>With Recommended Action (Replay)</h3>
                {selectedProposal.action_type === 'transfer' ? (
                  <div className="alert-box alert-ok">
                    Transfer <strong>{selectedProposal.proposed_qty}u</strong> of batch{' '}
                    <code>{selectedProposal.batch_code}</code> from {selectedProposal.from_facility_code} (ETA Day{' '}
                    {selectedProposal.eta_day}) → <strong>0 unmet units</strong> before PO.
                  </div>
                ) : (
                  <div className="alert-box alert-warn">
                    Unsafe transfers refused. Escalated to procurement ({selectedProposal.procurement_qty}u); immediate Day{' '}
                    {selectedProposal.first_shortage_day} gap remains uncovered.
                  </div>
                )}
                <div className="timeline-bars">
                  {(selectedProposal.timeline_after || []).slice(0, 10).map((d: any) => (
                    <div key={d.day} className="bar-col" title={`Day ${d.day}: End=${d.ending_stock}, Unmet=${d.unmet}`}>
                      <div
                        className="bar-fill"
                        style={{
                          height: `${Math.min(100, Math.max(6, d.ending_stock * 2.2))}px`,
                          background: d.unmet > 0 ? 'var(--danger)' : 'var(--ok)',
                        }}
                      />
                      <span className="bar-label">D{d.day}</span>
                    </div>
                  ))}
                </div>
              </div>
            </div>

            <div className="card">
              <h3>Day-by-Day FEFO Stock Ledger ({selectedProposal.to_facility_code})</h3>
              <table>
                <thead>
                  <tr>
                    <th>Day</th>
                    <th>Opening</th>
                    <th>Confirmed Receipts</th>
                    <th>Demand</th>
                    <th>Before: Ending / Unmet</th>
                    <th>After: Ending / Unmet</th>
                  </tr>
                </thead>
                <tbody>
                  {(selectedProposal.timeline_before || []).slice(0, 10).map((b: any, i: number) => {
                    const a = (selectedProposal.timeline_after || [])[i] || b;
                    return (
                      <tr key={b.day}>
                        <td><strong>Day {b.day}</strong></td>
                        <td>{b.opening_stock}</td>
                        <td>{a.receipts > 0 ? `+${a.receipts}` : '0'}</td>
                        <td>{b.demand}</td>
                        <td style={{ color: b.unmet > 0 ? 'var(--danger)' : 'inherit' }}>
                          {b.ending_stock}u {b.unmet > 0 ? `(Missed ${b.unmet}u)` : ''}
                        </td>
                        <td style={{ color: a.unmet > 0 ? 'var(--danger)' : 'var(--ok)', fontWeight: 600 }}>
                          {a.ending_stock}u {a.unmet > 0 ? `(Missed ${a.unmet}u)` : '(Covered)'}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </>
        )}

        {tab === 'review' && selectedProposal && (
          <div className="grid-2">
            <div className="card">
              <h2>
                {selectedProposal.action_type === 'transfer' ? (
                  <>
                    <CheckCircle2 size={16} style={{ color: 'var(--ok)', marginRight: 6, verticalAlign: -3 }} />
                    Transfer Proposal Review
                  </>
                ) : (
                  <>
                    <ShieldAlert size={16} style={{ color: 'var(--warn)', marginRight: 6, verticalAlign: -3 }} />
                    Procurement Escalation (Unsafe Transfers Refused)
                  </>
                )}
              </h2>

              <p style={{ fontSize: 13.5 }}>{selectedProposal.explanation_text}</p>

              <div style={{ marginBottom: 12 }}>
                <div className="kpi-label" style={{ marginBottom: 4 }}>Reason Codes</div>
                {(selectedProposal.reason_codes || []).map((rc: string) => (
                  <span key={rc} className="reason-chip">{rc}</span>
                ))}
              </div>

              <div className="alert-box alert-warn">
                <strong>What would change this recommendation:</strong> {selectedProposal.what_would_change}
              </div>

              <div className="kpi-label" style={{ marginBottom: 6 }}>Rejected Alternatives</div>
              {(selectedProposal.rejected_alternatives || []).length === 0 ? (
                <p style={{ fontSize: 13, color: 'var(--muted)' }}>None.</p>
              ) : (
                (selectedProposal.rejected_alternatives || []).map((alt: any, idx: number) => (
                  <div key={idx} style={{ border: '1px solid var(--border)', borderRadius: 6, padding: 10, marginBottom: 8, fontSize: 12.5 }}>
                    <strong>{alt.facility_code}</strong> (Batch <code>{alt.batch_code}</code>) —{' '}
                    {(alt.reason_codes || []).map((c: string) => (
                      <span key={c} className="reason-chip">{c}</span>
                    ))}
                    <div style={{ marginTop: 4, color: 'var(--muted)' }}>{alt.reason_text}</div>
                  </div>
                ))
              )}
            </div>

            <div className="card">
              <h2>Authorization & Stock Integrity Lifecycle</h2>
              <p style={{ fontSize: 13, color: 'var(--muted)' }}>
                Current Status: <strong>{selectedProposal.status}</strong> · Acting as{' '}
                <code>{ctx.role}</code> ({ctx.facility})
              </p>

              {selectedProposal.status === 'Proposed' && ctx.role !== 'doctor' && ctx.role !== 'viewer' && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 10, marginTop: 12 }}>
                  {selectedProposal.action_type === 'transfer' && (
                    <label style={{ fontSize: 12.5 }}>
                      Revise Quantity (Pack multiple of {selectedProposal.pack_size}, optional):{' '}
                      <input
                        type="number"
                        placeholder={String(selectedProposal.proposed_qty)}
                        value={revisedQty}
                        onChange={(e) => setRevisedQty(e.target.value)}
                        style={{ width: 90, marginLeft: 8 }}
                      />
                    </label>
                  )}
                  <button
                    className="btn btn-ok"
                    disabled={busy}
                    onClick={() =>
                      handleAction(
                        () =>
                          api.approveProposal(
                            ctx,
                            selectedProposal.id,
                            revisedQty ? Number(revisedQty) : undefined
                          ),
                        'Proposal approved & donor stock atomically reserved.'
                      )
                    }
                  >
                    <ClipboardCheck size={15} /> Approve & Reserve Stock
                  </button>

                  <div style={{ display: 'flex', gap: 8, marginTop: 8 }}>
                    <input
                      type="text"
                      placeholder="Rejection reason (required)..."
                      value={rejectReason}
                      onChange={(e) => setRejectReason(e.target.value)}
                      style={{ flex: 1 }}
                    />
                    <button
                      className="btn btn-danger"
                      disabled={busy || rejectReason.trim().length < 3}
                      onClick={() =>
                        handleAction(
                          () => api.rejectProposal(ctx, selectedProposal.id, rejectReason),
                          'Proposal rejected & reason logged.'
                        )
                      }
                    >
                      Reject
                    </button>
                  </div>
                </div>
              )}

              {selectedProposal.status === 'Approved/Reserved' && (
                <div style={{ display: 'flex', gap: 10, marginTop: 12 }}>
                  <button
                    className="btn btn-primary"
                    disabled={busy}
                    onClick={() =>
                      handleAction(
                        () => api.dispatchProposal(ctx, selectedProposal.id),
                        'Simulated dispatch recorded: donor stock deducted, shipment In Transit.'
                      )
                    }
                  >
                    <Truck size={15} /> Simulated Dispatch (In Transit)
                  </button>
                  <button
                    className="btn"
                    disabled={busy}
                    onClick={() =>
                      handleAction(
                        () => api.cancelProposal(ctx, selectedProposal.id, 'Cancelled before dispatch'),
                        'Proposal cancelled & reservation released.'
                      )
                    }
                  >
                    Cancel & Release Reserve
                  </button>
                </div>
              )}

              {selectedProposal.status === 'In Transit' && (
                <div style={{ marginTop: 12 }}>
                  <button
                    className="btn btn-ok"
                    disabled={busy}
                    onClick={() =>
                      handleAction(
                        () => api.receiveProposal(ctx, selectedProposal.id),
                        'Simulated receipt confirmed: recipient inventory updated.'
                      )
                    }
                  >
                    <CheckCircle2 size={15} /> Confirm Simulated Receipt
                  </button>
                </div>
              )}

              {selectedProposal.status === 'Escalated/Procurement' && (
                <div className="alert-box alert-warn" style={{ marginTop: 12 }}>
                  Escalated to Procurement Manager: proposed pack-rounded order of{' '}
                  <strong>{selectedProposal.procurement_qty} units</strong>. Standard lead time does not prevent the
                  immediate Day-{selectedProposal.first_shortage_day} shortage.
                </div>
              )}
            </div>
          </div>
        )}

        {tab === 'evaluation' && (
          <>
            {evalLoading && (
              <div className="alert-box alert-warn">Loading policy replay, backtest, and audit metrics...</div>
            )}
            <div className="card">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
                <div>
                  <h2>3-Policy Simulation Replay (All Improvements Simulated)</h2>
                  <p style={{ margin: 0, fontSize: 12.5, color: 'var(--muted)' }}>
                    Identical underlying demand, opening stock, and disruptions across all 3 policies.
                  </p>
                </div>
                <div style={{ display: 'flex', gap: 12, alignItems: 'center' }}>
                  <label style={{ fontSize: 12 }}>
                    Demand Spike: <strong>{stressMult}x</strong>{' '}
                    <input
                      type="range"
                      aria-label="Demand spike multiplier"
                      min="1.0"
                      max="2.0"
                      step="0.25"
                      value={stressMult}
                      onChange={(e) => setStressMult(Number(e.target.value))}
                    />
                  </label>
                  <label style={{ fontSize: 12 }}>
                    Supplier Delay: <strong>+{supplierDelay}d</strong>{' '}
                    <input
                      type="range"
                      aria-label="Supplier delay in days"
                      min="0"
                      max="5"
                      step="1"
                      value={supplierDelay}
                      onChange={(e) => setSupplierDelay(Number(e.target.value))}
                    />
                  </label>
                  <button className="btn" onClick={() => loadEvaluation()} disabled={evalLoading}>
                    Re-run Replay
                  </button>
                </div>
              </div>

              <table style={{ marginTop: 12 }}>
                <thead>
                  <tr>
                    <th>Policy</th>
                    <th>Unmet Units</th>
                    <th>Stockout Days (Critical)</th>
                    <th>Expired Units</th>
                    <th>Emergency Orders</th>
                    <th>Transfers / Cost</th>
                    <th>Hard Rule Breaches</th>
                  </tr>
                </thead>
                <tbody>
                  {(replay?.policies || []).map((p: any) => (
                    <tr key={p.policy_name}>
                      <td><strong>{p.label}</strong></td>
                      <td>{p.unmet_units}</td>
                      <td>{p.stockout_days_total} ({p.stockout_days_critical})</td>
                      <td>{p.expired_units}</td>
                      <td>{p.emergency_orders}</td>
                      <td>{p.transfer_count} (${p.transfer_cost})</td>
                      <td>
                        <span className="badge badge-ok">{p.donor_reserve_breaches}</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="card">
              <h2>Rolling-Origin Forecast Backtest (Horizon: {backtest?.horizon_days || 7} Days)</h2>
              <table>
                <thead>
                  <tr>
                    <th>Model</th>
                    <th>MAE (Units)</th>
                    <th>RMSE (Units)</th>
                    <th>Missed Stockouts</th>
                    <th>False Alerts</th>
                    <th>Avg Warning (Days)</th>
                  </tr>
                </thead>
                <tbody>
                  {(backtest?.models || []).map((m: any) => (
                    <tr key={m.model_name}>
                      <td><code>{m.model_name}</code></td>
                      <td>{m.mae_units}</td>
                      <td>{m.rmse_units}</td>
                      <td>{m.missed_stockouts}</td>
                      <td>{m.false_alerts}</td>
                      <td>{m.avg_warning_days}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="card">
              <h2>CSV Data Ingestion & Validation (Pilot Readiness)</h2>
              <p style={{ fontSize: 12.5, color: 'var(--muted)', marginTop: 0 }}>
                Validates canonical SKU matching (identity, strength, dosage form, unit), duplicate rows, dates, and snapshot freshness.
              </p>
              <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
                <select value={csvTemplate} onChange={(e) => setCsvTemplate(e.target.value)}>
                  <option value="batches">batches</option>
                  <option value="medicines">medicines</option>
                  <option value="routes">routes</option>
                </select>
                <input
                  type="file"
                  accept=".csv,text/csv"
                  onChange={(e) => setCsvFile(e.target.files?.[0] || null)}
                />
                <button
                  className="btn btn-primary"
                  disabled={!csvFile || busy}
                  onClick={async () => {
                    if (!csvFile) return;
                    setBusy(true);
                    try {
                      const res = await api.uploadCsv(ctx, csvTemplate, csvFile);
                      setCsvResult(res);
                      await loadCore();
                      await loadEvaluation();
                    } catch (e: any) {
                      setBannerMsg({ type: 'danger', text: e.message });
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  Validate & Import CSV
                </button>
              </div>
              {csvResult && (
                <div className={`alert-box ${csvResult.errors?.length ? 'alert-danger' : 'alert-ok'}`} style={{ marginTop: 12 }}>
                  Processed: {csvResult.rows_processed} · Inserted: {csvResult.rows_inserted} · Updated: {csvResult.rows_updated} · Fresh: {String(csvResult.snapshot_fresh)}
                  {csvResult.errors?.length > 0 && <div>Errors: {csvResult.errors.join(' | ')}</div>}
                  {csvResult.warnings?.length > 0 && <div>Warnings: {csvResult.warnings.join(' | ')}</div>}
                </div>
              )}
            </div>

            <div className="card">
              <h2>Immutable Audit History</h2>
              <table>
                <thead>
                  <tr>
                    <th>Timestamp</th>
                    <th>Action</th>
                    <th>Entity</th>
                    <th>Actor</th>
                    <th>Reason / Details</th>
                  </tr>
                </thead>
                <tbody>
                  {audit.slice(0, 20).map((e: any) => (
                    <tr key={e.id}>
                      <td style={{ fontSize: 12 }}>
                        {e.created_at
                          ? new Date(e.created_at).toLocaleString('en-IN', {
                              timeZone: 'Asia/Kolkata',
                              dateStyle: 'medium',
                              timeStyle: 'short',
                            }) + ' IST'
                          : '—'}
                      </td>
                      <td><code>{e.action}</code></td>
                      <td>{e.entity_type} #{e.entity_id}</td>
                      <td>{e.actor_role} ({e.actor_facility})</td>
                      <td>{e.reason}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </main>
    </div>
  );
}
