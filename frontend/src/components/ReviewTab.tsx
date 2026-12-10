import { useState } from 'react';
import { CheckCircle2, ClipboardCheck, ShieldAlert, Truck } from 'lucide-react';
import { RoleContext } from '../api';
import { Proposal } from '../types';

interface Props {
  ctx: RoleContext;
  proposal: Proposal | null;
  busy: boolean;
  onApprove: (id: number, revisedQty?: number) => void;
  onReject: (id: number, reason: string) => void;
  onDispatch: (id: number) => void;
  onReceive: (id: number) => void;
  onCancel: (id: number) => void;
}

export function ReviewTab({
  ctx,
  proposal,
  busy,
  onApprove,
  onReject,
  onDispatch,
  onReceive,
  onCancel,
}: Props) {
  const [revisedQty, setRevisedQty] = useState('');
  const [rejectReason, setRejectReason] = useState('');

  if (!proposal) {
    return (
      <div role="tabpanel" id="panel-review" aria-labelledby="tab-review" className="card">
        <p style={{ color: 'var(--muted)' }}>No proposal selected.</p>
      </div>
    );
  }

  return (
    <div role="tabpanel" id="panel-review" aria-labelledby="tab-review" className="grid-2">
      <div className="card">
        <h2>
          {proposal.action_type === 'transfer' ? (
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

        <p style={{ fontSize: 13.5 }}>{proposal.explanation_text}</p>

        <div style={{ marginBottom: 12 }}>
          <div className="kpi-label" style={{ marginBottom: 4 }}>Reason Codes</div>
          {(proposal.reason_codes || []).map((rc) => (
            <span key={rc} className="reason-chip">{rc}</span>
          ))}
        </div>

        <div className="alert-box alert-warn">
          <strong>What would change this recommendation:</strong> {proposal.what_would_change}
        </div>

        <div className="kpi-label" style={{ marginBottom: 6 }}>Rejected Alternatives</div>
        {(proposal.rejected_alternatives || []).length === 0 ? (
          <p style={{ fontSize: 13, color: 'var(--muted)' }}>None.</p>
        ) : (
          (proposal.rejected_alternatives || []).map((alt, idx) => (
            <div
              key={`${alt.facility_code}-${alt.batch_code}-${idx}`}
              style={{ border: '1px solid var(--border)', borderRadius: 6, padding: 10, marginBottom: 8, fontSize: 12.5 }}
            >
              <strong>{alt.facility_code}</strong> (Batch <code>{alt.batch_code}</code>) —{' '}
              {(alt.reason_codes || []).map((c) => (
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
          Current Status: <strong>{proposal.status}</strong> · Acting as{' '}
          <code>{ctx.role}</code> ({ctx.facility})
        </p>

        {proposal.status === 'Proposed' && ctx.role !== 'doctor' && ctx.role !== 'viewer' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10, marginTop: 12 }}>
            {proposal.action_type === 'transfer' && (
              <label htmlFor="revised-qty-input" style={{ fontSize: 12.5 }}>
                Revise Quantity (Pack multiple of {proposal.pack_size}, optional):{' '}
                <input
                  id="revised-qty-input"
                  name="revised_qty"
                  type="number"
                  min={proposal.pack_size}
                  step={proposal.pack_size}
                  placeholder={String(proposal.proposed_qty)}
                  value={revisedQty}
                  onChange={(e) => setRevisedQty(e.target.value)}
                  style={{ width: 90, marginLeft: 8 }}
                />
              </label>
            )}
            <button
              type="button"
              className="btn btn-ok"
              disabled={busy}
              onClick={() => onApprove(proposal.id, revisedQty ? Number(revisedQty) : undefined)}
            >
              <ClipboardCheck size={15} /> Approve & Reserve Stock
            </button>

            <div style={{ display: 'flex', gap: 8, marginTop: 8 }}>
              <input
                id="reject-reason-input"
                name="reject_reason"
                type="text"
                aria-label="Rejection reason"
                placeholder="Rejection reason (required)..."
                value={rejectReason}
                onChange={(e) => setRejectReason(e.target.value)}
                style={{ flex: 1 }}
              />
              <button
                type="button"
                className="btn btn-danger"
                disabled={busy || rejectReason.trim().length < 3}
                onClick={() => onReject(proposal.id, rejectReason)}
              >
                Reject
              </button>
            </div>
          </div>
        )}

        {proposal.status === 'Approved/Reserved' && (
          <div style={{ display: 'flex', gap: 10, marginTop: 12 }}>
            <button type="button" className="btn btn-primary" disabled={busy} onClick={() => onDispatch(proposal.id)}>
              <Truck size={15} /> Simulated Dispatch (In Transit)
            </button>
            <button type="button" className="btn" disabled={busy} onClick={() => onCancel(proposal.id)}>
              Cancel & Release Reserve
            </button>
          </div>
        )}

        {proposal.status === 'In Transit' && (
          <div style={{ marginTop: 12 }}>
            <button type="button" className="btn btn-ok" disabled={busy} onClick={() => onReceive(proposal.id)}>
              <CheckCircle2 size={15} /> Confirm Simulated Receipt
            </button>
          </div>
        )}

        {proposal.status === 'Escalated/Procurement' && (
          <div className="alert-box alert-warn" style={{ marginTop: 12 }}>
            Escalated to Procurement Manager: proposed pack-rounded order of{' '}
            <strong>{proposal.procurement_qty} units</strong>. Standard lead time does not prevent the
            immediate Day-{proposal.first_shortage_day} shortage.
          </div>
        )}
      </div>
    </div>
  );
}
