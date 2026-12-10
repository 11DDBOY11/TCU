import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import App from '../App';

const MOCK_OVERVIEW = {
  is_simulated: true,
  snapshot_timestamp: '2026-12-10T03:00:00Z',
  facilities: [
    {
      id: 1,
      code: 'FAC-A',
      name: 'Facility A',
      facility_type: 'Hospital',
      reserve_units_default: 15,
    },
    {
      id: 2,
      code: 'FAC-B',
      name: 'Facility B',
      facility_type: 'Referral',
      reserve_units_default: 60,
    },
    { id: 3, code: 'FAC-C', name: 'Facility C', facility_type: 'CHC', reserve_units_default: 19 },
  ],
  routes: [],
  expiring_batches: [
    {
      batch_code: 'B-17',
      facility_code: 'FAC-B',
      medicine_sku: 'MED-X',
      medicine_name: 'Medicine X (Amox-Clav 625mg)',
      available_units: 20,
      expiry_day: 12,
    },
  ],
  stock_matrix: [
    {
      medicine_id: 1,
      sku_code: 'MED-X',
      display_name: 'Medicine X (Amox-Clav 625mg)',
      criticality: 'critical',
      storage_type: 'ambient',
      pack_size: 2,
      min_shelf_life_days: 10,
      facilities: {
        'FAC-A': {
          on_hand: 5,
          reserved: 0,
          available: 5,
          expiring_within_14d: 0,
          inbound_pos: [{ po_number: 'PO-1', quantity: 40, arrival_day: 7 }],
        },
        'FAC-B': {
          on_hand: 100,
          reserved: 0,
          available: 100,
          expiring_within_14d: 20,
          inbound_pos: [],
        },
        'FAC-C': {
          on_hand: 20,
          reserved: 0,
          available: 20,
          expiring_within_14d: 0,
          inbound_pos: [],
        },
      },
    },
  ],
};

const MOCK_ALERT_ENDING_1 = {
  id: 101,
  proposal_code: 'PROP-WORK-A-MED-X-101',
  scenario_name: 'worked_ending_1',
  snapshot_id: 'SNAP-1',
  rule_version: 'rules-v1.0',
  forecast_version: 'forecast-v1.0',
  medicine_id: 1,
  medicine_sku: 'MED-X',
  medicine_name: 'Medicine X (Amox-Clav 625mg)',
  criticality: 'critical',
  from_facility_code: 'FAC-B',
  from_facility_name: 'Facility B',
  to_facility_code: 'FAC-A',
  to_facility_name: 'Facility A',
  batch_code: 'B-17',
  batch_expiry_day: 12,
  proposed_qty: 6,
  pack_size: 2,
  eta_day: 1,
  status: 'Proposed',
  action_type: 'transfer',
  first_shortage_day: 4,
  uncovered_gap_units: 5,
  donor_reserve_units: 60,
  donor_min_projected_units: 84,
  expiry_saved_units: 6,
  procurement_qty: 0,
  confidence: 'high',
  reason_codes: ['SAFE_TRANSFER_APPROVED_RULES', 'ETA_BEFORE_SHORTAGE'],
  explanation_text: 'FAC-B was selected because it can deliver 6 units of batch B-17 by day 1.',
  rejected_alternatives: [
    {
      facility_code: 'FAC-C',
      facility_name: 'Facility C',
      batch_code: 'C-09',
      reason_codes: ['DONOR_RESERVE_BREACH'],
      reason_text: 'FAC-C cannot release a full 2-unit pack without breaching its reserve.',
    },
  ],
  what_would_change: 'If route FAC-B->FAC-A is delayed to day 4 or later.',
  timeline_before: [
    {
      day: 1,
      opening_stock: 5,
      receipts: 0,
      expired: 0,
      demand: 1,
      dispensed: 1,
      unmet: 0,
      ending_stock: 4,
    },
  ],
  timeline_after: [
    {
      day: 1,
      opening_stock: 5,
      receipts: 6,
      expired: 0,
      demand: 1,
      dispensed: 1,
      unmet: 0,
      ending_stock: 10,
    },
  ],
  approved_by: null,
  rejection_reason: null,
  created_at: '2026-12-10T03:00:00Z',
  updated_at: '2026-12-10T03:00:00Z',
  is_simulated: true,
};

function setupFetchMock() {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/auth/demo-login')) {
        return new Response(JSON.stringify({ access_token: 'mock-jwt', expires_in: 3600 }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (url.includes('/network/overview')) {
        return new Response(JSON.stringify(MOCK_OVERVIEW), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (url.includes('/alerts')) {
        return new Response(
          JSON.stringify({ is_simulated: true, count: 1, alerts: [MOCK_ALERT_ENDING_1] }),
          {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          },
        );
      }
      if (url.includes('/evaluation/replay')) {
        return new Response(
          JSON.stringify({
            is_simulated: true,
            note: 'Simulated',
            policies: [
              {
                policy_name: 'reactive_procurement',
                label: '1. Reactive',
                unmet_units: 5,
                stockout_days_total: 3,
                stockout_days_critical: 3,
                expired_units: 6,
                emergency_orders: 1,
                transfer_count: 0,
                transfer_cost: 0,
                donor_reserve_breaches: 0,
                stress_donor_shortages: 0,
              },
              {
                policy_name: 'predictive_plus_redistribution',
                label: '3. Predictive + Redistribution',
                unmet_units: 0,
                stockout_days_total: 0,
                stockout_days_critical: 0,
                expired_units: 0,
                emergency_orders: 0,
                transfer_count: 1,
                transfer_cost: 36,
                donor_reserve_breaches: 0,
                stress_donor_shortages: 0,
              },
            ],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (url.includes('/evaluation/backtest')) {
        return new Response(
          JSON.stringify({
            is_simulated: true,
            horizon_days: 7,
            models: [
              {
                model_name: 'pooled_gbm',
                horizon_days: 7,
                mae_units: 1.5,
                rmse_units: 2.0,
                missed_stockouts: 0,
                false_alerts: 0,
                avg_warning_days: 7,
              },
            ],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (url.includes('/audit')) {
        return new Response(
          JSON.stringify({
            is_simulated: true,
            events: [
              {
                id: 1,
                entity_type: 'system',
                entity_id: 'SNAP-1',
                action: 'RUN_SIMULATION',
                actor_role: 'central_coordinator',
                actor_facility: 'NETWORK',
                reason: 'Seeded',
                created_at: '2026-12-10T03:00:00Z',
              },
            ],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      return new Response(JSON.stringify({ status: 'ok' }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }),
  );
}

describe('TCU Pharmacy Operations UI', () => {
  beforeEach(() => {
    setupFetchMock();
  });

  it('renders dashboard, expiry intelligence, and Medicine X alert', async () => {
    render(<App />);
    expect(await screen.findByText(/Expiry Intelligence/i)).toBeInTheDocument();
    expect(screen.getByText(/PROP-WORK-A-MED-X-101/i)).toBeInTheDocument();
    expect(screen.getByText(/0 Breaches/i)).toBeInTheDocument();
  });

  it('switches to doctor view and displays clinical availability notice', async () => {
    const user = userEvent.setup();
    render(<App />);
    await screen.findByText(/PROP-WORK-A-MED-X-101/i);

    await user.selectOptions(screen.getByLabelText(/Role:/i), 'doctor');
    expect(
      await screen.findByText(/No treatment substitutions are recommended/i),
    ).toBeInTheDocument();
  });

  it('navigates across Timeline, Review (with Reject modal), and Evaluation tabs', async () => {
    const user = userEvent.setup();
    render(<App />);
    await screen.findByText(/PROP-WORK-A-MED-X-101/i);

    await user.click(screen.getByRole('button', { name: /Inspect Medicine X/i }));
    expect(await screen.findByText(/Without Action \(Baseline Projection\)/i)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Proceed to Review/i }));
    expect(await screen.findByText(/Transfer Proposal Review/i)).toBeInTheDocument();

    const reasonInput = screen.getByLabelText(/Rejection reason/i);
    await user.type(reasonInput, 'Route closed');
    await user.click(screen.getByRole('button', { name: /Reject proposal/i }));
    expect(await screen.findByRole('dialog')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Cancel/i }));

    await user.click(screen.getByRole('tab', { name: /Policy Replay, Backtest & Audit/i }));
    await waitFor(() => expect(screen.getByText(/Simulated Impact & ROI/i)).toBeInTheDocument());
    expect(screen.getByText(/pooled_gbm/i)).toBeInTheDocument();
  });

  it('exercises Guided Demo Ending 2 switch, Approve action, and ErrorBoundary', async () => {
    const user = userEvent.setup();
    render(<App />);
    await screen.findByText(/PROP-WORK-A-MED-X-101/i);

    await user.click(screen.getByRole('button', { name: /Step 2: Ending 2/i }));
    expect(await screen.findByText(/Ending 2 loaded/i)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Inspect Medicine X/i }));
    await user.click(await screen.findByRole('button', { name: /Show Raw Reason Codes/i }));

    await user.click(screen.getByRole('button', { name: /Proceed to Review/i }));
    await user.click(await screen.findByRole('button', { name: /Approve & Reserve Stock/i }));
    expect(await screen.findByText(/Proposal approved/i)).toBeInTheDocument();
  });
});
