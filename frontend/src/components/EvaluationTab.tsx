import { useState } from 'react';
import { api, RoleContext } from '../api';
import {
  AuditEventItem,
  BacktestResponse,
  CSVImportResult,
  PolicyReplayResponse,
} from '../types';

interface Props {
  ctx: RoleContext;
  replay: PolicyReplayResponse | null;
  backtest: BacktestResponse | null;
  audit: AuditEventItem[];
  evalLoading: boolean;
  busy: boolean;
  stressMult: number;
  supplierDelay: number;
  onStressChange: (val: number) => void;
  onDelayChange: (val: number) => void;
  onRerunReplay: () => void;
  onCsvImported: () => Promise<void>;
  onError: (msg: string) => void;
}

export function EvaluationTab({
  ctx,
  replay,
  backtest,
  audit,
  evalLoading,
  busy,
  stressMult,
  supplierDelay,
  onStressChange,
  onDelayChange,
  onRerunReplay,
  onCsvImported,
  onError,
}: Props) {
  const [csvTemplate, setCsvTemplate] = useState('batches');
  const [csvFile, setCsvFile] = useState<File | null>(null);
  const [csvResult, setCsvResult] = useState<CSVImportResult | null>(null);

  return (
    <div role="tabpanel" id="panel-evaluation" aria-labelledby="tab-evaluation">
      {evalLoading && (
        <div className="alert-box alert-warn" role="status" aria-live="polite">
          Loading policy replay, backtest, and audit metrics...
        </div>
      )}

      <div className="card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
          <div>
            <h2>3-Policy Simulation Replay (All Improvements Simulated)</h2>
            <p style={{ margin: 0, fontSize: 12.5, color: 'var(--muted)' }}>
              Identical underlying demand, opening stock, and disruptions across all 3 policies.
            </p>
          </div>
          <div style={{ display: 'flex', gap: 12, alignItems: 'center', flexWrap: 'wrap' }}>
            <label htmlFor="stress-mult-range" style={{ fontSize: 12 }}>
              Demand Spike: <strong>{stressMult}x</strong>{' '}
              <input
                id="stress-mult-range"
                name="stress_multiplier"
                type="range"
                aria-label="Demand spike multiplier"
                min="1.0"
                max="2.0"
                step="0.25"
                value={stressMult}
                onChange={(e) => onStressChange(Number(e.target.value))}
              />
            </label>
            <label htmlFor="supplier-delay-range" style={{ fontSize: 12 }}>
              Supplier Delay: <strong>+{supplierDelay}d</strong>{' '}
              <input
                id="supplier-delay-range"
                name="supplier_delay"
                type="range"
                aria-label="Supplier delay in days"
                min="0"
                max="5"
                step="1"
                value={supplierDelay}
                onChange={(e) => onDelayChange(Number(e.target.value))}
              />
            </label>
            <button type="button" className="btn" onClick={onRerunReplay} disabled={evalLoading}>
              Re-run Replay
            </button>
          </div>
        </div>

        <table style={{ marginTop: 12 }}>
          <thead>
            <tr>
              <th scope="col">Policy</th>
              <th scope="col">Unmet Units</th>
              <th scope="col">Stockout Days (Critical)</th>
              <th scope="col">Expired Units</th>
              <th scope="col">Emergency Orders</th>
              <th scope="col">Transfers / Cost</th>
              <th scope="col">Hard Rule Breaches</th>
            </tr>
          </thead>
          <tbody>
            {(replay?.policies || []).map((p) => (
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
              <th scope="col">Model</th>
              <th scope="col">MAE (Units)</th>
              <th scope="col">RMSE (Units)</th>
              <th scope="col">Missed Stockouts</th>
              <th scope="col">False Alerts</th>
              <th scope="col">Avg Warning (Days)</th>
            </tr>
          </thead>
          <tbody>
            {(backtest?.models || []).map((m) => (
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
          <label htmlFor="csv-template-select" style={{ fontSize: 12.5 }}>
            Template:{' '}
            <select
              id="csv-template-select"
              name="csv_template"
              value={csvTemplate}
              onChange={(e) => setCsvTemplate(e.target.value)}
            >
              <option value="batches">batches</option>
              <option value="medicines">medicines</option>
              <option value="routes">routes</option>
            </select>
          </label>
          <input
            id="csv-file-input"
            name="csv_file"
            type="file"
            aria-label="Choose CSV file to validate and import"
            accept=".csv,text/csv"
            onChange={(e) => setCsvFile(e.target.files?.[0] || null)}
          />
          <button
            type="button"
            className="btn btn-primary"
            disabled={!csvFile || busy}
            onClick={async () => {
              if (!csvFile) return;
              try {
                const res = await api.uploadCsv(ctx, csvTemplate, csvFile);
                setCsvResult(res);
                await onCsvImported();
              } catch (e) {
                onError(e instanceof Error ? e.message : 'CSV import failed');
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
              <th scope="col">Timestamp (IST)</th>
              <th scope="col">Action</th>
              <th scope="col">Entity</th>
              <th scope="col">Actor</th>
              <th scope="col">Reason / Details</th>
            </tr>
          </thead>
          <tbody>
            {audit.slice(0, 20).map((e) => (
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
    </div>
  );
}
