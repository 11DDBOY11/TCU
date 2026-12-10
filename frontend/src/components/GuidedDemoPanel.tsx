interface Props {
  scenario: string;
  onSelectScenario: (scenario: string) => void;
  onInspectMedicineX: () => void;
}

/** Interactive walkthrough comparing Ending 1 (Safe Transfer) and Ending 2 (Unsafe Transfer Refused). */
export function GuidedDemoPanel({ scenario, onSelectScenario, onInspectMedicineX }: Props) {
  const isEnding1 = scenario === 'worked_ending_1';
  const isEnding2 = scenario === 'worked_ending_2';

  return (
    <section className="card" aria-label="Guided Scenario Walkthrough">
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
          <h2 style={{ marginBottom: 4 }}>Guided Demo: Canonical Medicine X Walkthrough</h2>
          <p style={{ margin: 0, fontSize: '0.82rem', color: 'var(--muted)' }}>
            Compare how the engine acts on one early shortage vs. refusing an unsafe transfer when
            route ETA slips.
          </p>
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <button
            type="button"
            className={`btn ${isEnding1 ? 'btn-primary' : ''}`}
            aria-pressed={isEnding1}
            onClick={() => onSelectScenario('worked_ending_1')}
          >
            Step 1: Ending 1 (Safe 6u B→A)
          </button>
          <button
            type="button"
            className={`btn ${isEnding2 ? 'btn-primary' : ''}`}
            aria-pressed={isEnding2}
            onClick={() => onSelectScenario('worked_ending_2')}
          >
            Step 2: Ending 2 (Delay Route to Day 5)
          </button>
          <button type="button" className="btn" onClick={onInspectMedicineX}>
            Inspect Replay &amp; Rules →
          </button>
        </div>
      </div>

      <div className="grid-2" style={{ marginTop: 12 }}>
        <div
          className={`alert-box ${isEnding1 ? 'alert-ok' : ''}`}
          style={{ marginBottom: 0, border: '1px solid var(--border)' }}
        >
          <strong>Ending 1 — Safe Transfer (Route ETA Day 1):</strong> FAC-A runs short on Day 4 (5u
          gap before Day-7 PO). FAC-B has 100u (min 84 vs 60 reserve) and 20u in expiring Batch{' '}
          <code>B-17</code>. Engine proposes <strong>6u from B→A</strong>, reducing unmet demand
          from <strong>5 → 0</strong>. FAC-C is rejected (<code>DONOR_RESERVE_BREACH</code>).
        </div>
        <div
          className={`alert-box ${isEnding2 ? 'alert-warn' : ''}`}
          style={{ marginBottom: 0, border: '1px solid var(--border)' }}
        >
          <strong>Ending 2 — Unsafe Transfer Refused (Route ETA Day 5):</strong> When route B→A is
          delayed past Day 4, the engine <strong>refuses</strong> the transfer (
          <code>ROUTE_DELAYED_PAST_SHORTAGE</code>) and escalates to{' '}
          <code>Escalated/Procurement</code> without falsely claiming a late order prevents the
          shortage.
        </div>
      </div>
    </section>
  );
}
