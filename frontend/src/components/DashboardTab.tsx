import { RoleContext } from '../api';
import { NetworkOverview, Proposal } from '../types';

interface Props {
  ctx: RoleContext;
  scenario: string;
  overview: NetworkOverview | null;
  alerts: Proposal[];
  onInspect: (id: number) => void;
  onUpdateCriticality: (medicineId: number, skuCode: string, criticality: string) => void;
}

export function DashboardTab({
  ctx,
  scenario,
  overview,
  alerts,
  onInspect,
  onUpdateCriticality,
}: Props) {
  const canEditCrit = ctx.role === 'doctor' || ctx.role === 'central_coordinator';

  return (
    <div role="tabpanel" id="panel-dashboard" aria-labelledby="tab-dashboard">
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

      {overview?.expiring_batches && overview.expiring_batches.length > 0 && (
        <div className="card">
          <h2>Expiry Intelligence (Batches Approaching Expiry ≤ 21 Days)</h2>
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
            {overview.expiring_batches.map((b) => (
              <div
                key={`${b.facility_code}-${b.batch_code}`}
                style={{
                  border: '1px solid var(--border)',
                  borderRadius: 8,
                  padding: '8px 12px',
                  fontSize: 12.5,
                  background: 'var(--warn-soft)',
                }}
              >
                <strong>{b.facility_code}</strong> · Batch <code>{b.batch_code}</code> ({b.medicine_name}):{' '}
                <strong>{b.available_units}u</strong> expiring on <strong>Day {b.expiry_day}</strong>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="card">
        <h2>Actionable Alerts & Proposals</h2>
        {alerts.length === 0 ? (
          <p style={{ color: 'var(--muted)' }}>No alerts for current role/facility scope.</p>
        ) : (
          <table>
            <thead>
              <tr>
                <th scope="col">Code</th>
                <th scope="col">Medicine</th>
                <th scope="col">Criticality</th>
                <th scope="col">Recipient</th>
                <th scope="col">First Shortage</th>
                <th scope="col">Action</th>
                <th scope="col">Status</th>
                <th scope="col">Inspect</th>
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
                      type="button"
                      className="btn"
                      aria-label={`Inspect ${a.medicine_name} at ${a.to_facility_code}`}
                      onClick={() => onInspect(a.id)}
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
              <th scope="col">SKU</th>
              <th scope="col">Medicine</th>
              <th scope="col">Criticality</th>
              <th scope="col">Storage</th>
              <th scope="col">FAC-A (Avail / PO)</th>
              <th scope="col">FAC-B (Avail / Exp≤14d)</th>
              <th scope="col">FAC-C (Avail)</th>
              <th scope="col">Clinical Status & Recovery</th>
            </tr>
          </thead>
          <tbody>
            {(overview?.stock_matrix || []).map((row) => {
              const medAlert = alerts.find((a) => a.medicine_sku === row.sku_code);
              return (
                <tr key={row.sku_code}>
                  <td><code>{row.sku_code}</code></td>
                  <td>{row.display_name}</td>
                  <td>
                    {canEditCrit ? (
                      <select
                        id={`crit-${row.sku_code}`}
                        name={`crit_${row.sku_code}`}
                        aria-label={`Criticality for ${row.display_name}`}
                        value={row.criticality}
                        onChange={(e) => onUpdateCriticality(row.medicine_id, row.sku_code, e.target.value)}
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
                    {(row.facilities['FAC-A']?.inbound_pos?.length ?? 0) > 0 && (
                      <span style={{ fontSize: 11, color: 'var(--primary)', marginLeft: 6 }}>
                        (+{row.facilities['FAC-A'].inbound_pos[0].quantity}u PO day{' '}
                        {row.facilities['FAC-A'].inbound_pos[0].arrival_day})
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
    </div>
  );
}
