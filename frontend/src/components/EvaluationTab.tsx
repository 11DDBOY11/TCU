import { useState } from 'react';
import { Download, Printer } from 'lucide-react';
import { api, RoleContext } from '../api';
import { AuditEventItem, BacktestResponse, CSVImportResult, PolicyReplayResponse } from '../types';
import { formatIstTimestamp } from '../utils/format';

interface Props {
  ctx: RoleContext;
  scenario: string;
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

/** Policy Replay, Impact/ROI, Forecast Backtest, CSV Validation, Exports, and Audit History. */
export function EvaluationTab({
  ctx,
  scenario,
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

  const reactive = replay?.policies.find((p) => p.policy_name === 'reactive_procurement');
  const redistrib = replay?.policies.find(
    (p) => p.policy_name === 'predictive_plus_redistribution',
  );
  const stockoutDaysAvoided =
    reactive && redistrib
      ? Math.max(0, reactive.stockout_days_total - redistrib.stockout_days_total)
      : 0;
  const unmetAvoided =
    reactive && redistrib ? Math.max(0, reactive.unmet_units - redistrib.unmet_units) : 0;
  const expiredSaved =
    reactive && redistrib ? Math.max(0, reactive.expired_units - redistrib.expired_units) : 0;

  return (
    <div
      role="tabpanel"
      id="panel-evaluation"
      aria-labelledby="tab-evaluation"
      aria-busy={evalLoading}
    >
      {evalLoading && (
        <div className="alert-box alert-warn" role="status" aria-live="polite">
          Loading policy replay, backtest, and audit metrics...
        </div>
      )}

      {reactive && redistrib && (
        <section className="card" aria-label="Simulated Impact and ROI Summary">
          <div
            style={{
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              flexWrap: 'wrap',
              gap: 8,
            }}
          >
            <h2>Simulated Impact &amp; ROI (Policy 3 vs. Reactive Baseline)</h2>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <a className="btn" href={`/api/exports/proposals.csv?scenario=${scenario}`} download>
                <Download size={14} /> Export Proposals CSV
              </a>
              <a className="btn" href="/api/exports/audit.csv" download>
                <Download size={14} /> Export Audit CSV
              </a>
              <button type="button" className="btn" onClick={() => window.print()}>
                <Printer size={14} /> Print Summary
              </button>
            </div>
          </div>
          <div className="grid-4" style={{ marginTop: 10, marginBottom: 0 }}>
            <div className="card" style={{ marginBottom: 0 }}>
              <div className="kpi-label">Unmet Units Avoided</div>
              <div className="kpi-val" style={{ color: 'var(--ok)' }}>
                {unmetAvoided}u
              </div>
              <div style={{ fontSize: '0.75rem', color: 'var(--muted)' }}>
                Simulated over 30d horizon
              </div>
            </div>
            <div className="card" style={{ marginBottom: 0 }}>
              <div className="kpi-label">Stockout Days Avoided</div>
              <div className="kpi-val" style={{ color: 'var(--ok)' }}>
                {stockoutDaysAvoided}d
              </div>
              <div style={{ fontSize: '0.75rem', color: 'var(--muted)' }}>
                Across critical &amp; essential SKUs
              </div>
            </div>
            <div className="card" style={{ marginBottom: 0 }}>
              <div className="kpi-label">Expiry Waste Prevented</div>
              <div className="kpi-val" style={{ color: 'var(--ok)' }}>
                {expiredSaved}u
              </div>
              <div style={{ fontSize: '0.75rem', color: 'var(--muted)' }}>
                At-risk batches redeployed
              </div>
            </div>
            <div className="card" style={{ marginBottom: 0 }}>
              <div className="kpi-label">Transfer Cost vs. Emergency</div>
              <div className="kpi-val">${redistrib.transfer_cost}</div>
              <div style={{ fontSize: '0.75rem', color: 'var(--muted)' }}>
                {redistrib.donor_reserve_breaches} donor reserve breaches
              </div>
            </div>
          </div>
        </section>
      )}

      <section className="card" aria-label="3-Policy Simulation Replay">
        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            flexWrap: 'wrap',
            gap: 12,
          }}
        >
          <div>
            <h2>3-Policy Simulation Replay (All Improvements Simulated)</h2>
            <p style={{ margin: 0, fontSize: '0.8rem', color: 'var(--muted)' }}>
              Identical underlying demand, opening stock, and disruptions across all 3 policies.
            </p>
          </div>
          <div style={{ display: 'flex', gap: 12, alignItems: 'center', flexWrap: 'wrap' }}>
            <label htmlFor="stress-mult-range" style={{ fontSize: '0.78rem' }}>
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
            <label htmlFor="supplier-delay-range" style={{ fontSize: '0.78rem' }}>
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

        <div className="table-scroll" style={{ marginTop: 12 }}>
          <table>
            <caption>
              Comparison of Reactive, Predictive-Only, and Constrained Redistribution policies
            </caption>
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
                  <td>
                    <strong>{p.label}</strong>
                  </td>
                  <td>{p.unmet_units}</td>
                  <td>
                    {p.stockout_days_total} ({p.stockout_days_critical})
                  </td>
                  <td>{p.expired_units}</td>
                  <td>{p.emergency_orders}</td>
                  <td>
                    {p.transfer_count} (${p.transfer_cost})
                  </td>
                  <td>
                    <span className="badge badge-ok">{p.donor_reserve_breaches}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="card" aria-label="Rolling-Origin Forecast Backtest">
        <h2>Rolling-Origin Forecast Backtest (Horizon: {backtest?.horizon_days || 7} Days)</h2>
        <div className="table-scroll">
          <table>
            <caption>
              Operational and error metrics across trailing average, weekday baseline, and pooled
              GBM
            </caption>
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
                  <td>
                    <code>{m.model_name}</code>
                  </td>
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
      </section>

      <section className="card" aria-label="CSV Data Ingestion and Validation">
        <h2>CSV Data Ingestion &amp; Validation (Pilot Readiness)</h2>
        <p style={{ fontSize: '0.8rem', color: 'var(--muted)', marginTop: 0 }}>
          Validates canonical SKU matching (identity, strength, dosage form, unit), duplicate rows,
          dates, and snapshot freshness.
        </p>
        <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
          <label htmlFor="csv-template-select" style={{ fontSize: '0.8rem' }}>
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
            Validate &amp; Import CSV
          </button>
        </div>
        {csvResult && (
          <div
            role={csvResult.errors?.length ? 'alert' : 'status'}
            aria-live={csvResult.errors?.length ? 'assertive' : 'polite'}
            className={`alert-box ${csvResult.errors?.length ? 'alert-danger' : 'alert-ok'}`}
            style={{ marginTop: 12 }}
          >
            Processed: {csvResult.rows_processed} · Inserted: {csvResult.rows_inserted} · Updated:{' '}
            {csvResult.rows_updated} · Fresh: {String(csvResult.snapshot_fresh)}
            {csvResult.errors?.length > 0 && <div>Errors: {csvResult.errors.join(' | ')}</div>}
            {csvResult.warnings?.length > 0 && (
              <div>Warnings: {csvResult.warnings.join(' | ')}</div>
            )}
          </div>
        )}
      </section>

      <section className="card" aria-label="Immutable Audit History">
        <h2>Immutable Audit History</h2>
        <div className="table-scroll">
          <table>
            <caption>Append-only operational and clinical audit log</caption>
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
                  <td style={{ fontSize: '0.78rem' }}>{formatIstTimestamp(e.created_at)}</td>
                  <td>
                    <code>{e.action}</code>
                  </td>
                  <td>
                    {e.entity_type} #{e.entity_id}
                  </td>
                  <td>
                    {e.actor_role} ({e.actor_facility})
                  </td>
                  <td>{e.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
