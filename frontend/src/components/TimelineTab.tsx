import { useState } from 'react';
import { Proposal } from '../types';
import { REASON_CODE_LABELS } from '../utils/format';

interface Props {
  proposal: Proposal | null;
  onProceedToReview: () => void;
}

/** Shortage Detail & Replay view comparing Baseline vs Recommended Action timelines. */
export function TimelineTab({ proposal, onProceedToReview }: Props) {
  const [showPlainReasons, setShowPlainReasons] = useState(true);

  if (!proposal) {
    return (
      <div role="tabpanel" id="panel-timeline" aria-labelledby="tab-timeline" className="card">
        <p style={{ color: 'var(--muted)' }}>
          Select an alert from the Network Risk Dashboard to inspect its timeline.
        </p>
      </div>
    );
  }

  return (
    <div role="tabpanel" id="panel-timeline" aria-labelledby="tab-timeline">
      <div className="card">
        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            flexWrap: 'wrap',
            gap: 10,
          }}
        >
          <div>
            <h2 style={{ marginBottom: 4 }}>
              {proposal.medicine_name} at {proposal.to_facility_name}
            </h2>
            <div style={{ fontSize: '0.82rem', color: 'var(--muted)' }}>
              Proposal <code>{proposal.proposal_code}</code> · Forecast Confidence:{' '}
              <strong>{proposal.confidence.toUpperCase()}</strong> · Rule Version:{' '}
              <code>{proposal.rule_version}</code>
            </div>
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            <button type="button" className="btn" onClick={() => setShowPlainReasons((v) => !v)}>
              {showPlainReasons ? 'Show Raw Reason Codes' : 'Show Plain Language'}
            </button>
            <button type="button" className="btn btn-primary" onClick={onProceedToReview}>
              Proceed to Review &amp; Approval →
            </button>
          </div>
        </div>
        <div style={{ marginTop: 10 }}>
          {(proposal.reason_codes || []).map((rc) => (
            <span key={rc} className="reason-chip">
              {showPlainReasons ? REASON_CODE_LABELS[rc] || rc : rc}
            </span>
          ))}
        </div>
      </div>

      <div className="grid-2">
        <div className="card">
          <h3>Without Action (Baseline Projection)</h3>
          <div className="alert-box alert-danger">
            First unmet demand on <strong>Day {proposal.first_shortage_day}</strong> · Total gap
            before PO: <strong>{proposal.uncovered_gap_units} units</strong>
          </div>
          <div
            className="timeline-bars"
            role="img"
            aria-label={`Baseline stock projection without action: first shortage day ${proposal.first_shortage_day}, gap ${proposal.uncovered_gap_units} units`}
          >
            {(proposal.timeline_before || []).slice(0, 10).map((d) => (
              <div
                key={d.day}
                className="bar-col"
                title={`Day ${d.day}: End=${d.ending_stock}, Unmet=${d.unmet}`}
              >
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
          {proposal.action_type === 'transfer' ? (
            <div className="alert-box alert-ok">
              Transfer <strong>{proposal.proposed_qty}u</strong> of batch{' '}
              <code>{proposal.batch_code}</code> from {proposal.from_facility_code} (ETA Day{' '}
              {proposal.eta_day}) → <strong>0 unmet units</strong> before PO.
            </div>
          ) : (
            <div className="alert-box alert-warn">
              Unsafe transfers refused. Escalated to procurement ({proposal.procurement_qty}u);
              immediate Day {proposal.first_shortage_day} gap remains uncovered.
            </div>
          )}
          <div
            className="timeline-bars"
            role="img"
            aria-label={`Action replay stock projection: ${proposal.action_type === 'transfer' ? 'covered with 0 unmet units' : 'escalated to procurement'}`}
          >
            {(proposal.timeline_after || []).slice(0, 10).map((d) => (
              <div
                key={d.day}
                className="bar-col"
                title={`Day ${d.day}: End=${d.ending_stock}, Unmet=${d.unmet}`}
              >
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
        <h3>Day-by-Day FEFO Stock Ledger ({proposal.to_facility_code})</h3>
        <div className="table-scroll">
          <table>
            <caption>
              Accessible tabular equivalent of the Before vs After stock projection charts
            </caption>
            <thead>
              <tr>
                <th scope="col">Day</th>
                <th scope="col">Opening</th>
                <th scope="col">Confirmed Receipts</th>
                <th scope="col">Demand</th>
                <th scope="col">Before: Ending / Unmet</th>
                <th scope="col">After: Ending / Unmet</th>
              </tr>
            </thead>
            <tbody>
              {(proposal.timeline_before || []).slice(0, 10).map((b, i) => {
                const a = (proposal.timeline_after || [])[i] || b;
                return (
                  <tr key={b.day}>
                    <td>
                      <strong>Day {b.day}</strong>
                    </td>
                    <td>{b.opening_stock}</td>
                    <td>{a.receipts > 0 ? `+${a.receipts}` : '0'}</td>
                    <td>{b.demand}</td>
                    <td style={{ color: b.unmet > 0 ? 'var(--danger)' : 'inherit' }}>
                      {b.ending_stock}u {b.unmet > 0 ? `(Missed ${b.unmet}u)` : ''}
                    </td>
                    <td
                      style={{
                        color: a.unmet > 0 ? 'var(--danger)' : 'var(--ok)',
                        fontWeight: 600,
                      }}
                    >
                      {a.ending_stock}u {a.unmet > 0 ? `(Missed ${a.unmet}u)` : '(Covered)'}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
