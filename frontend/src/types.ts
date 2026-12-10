export type Criticality = 'critical' | 'essential' | 'standard';

export interface DayProjection {
  day: number;
  opening_stock: number;
  receipts: number;
  expired: number;
  demand: number;
  dispensed: number;
  unmet: number;
  ending_stock: number;
}

export interface RejectedAlternative {
  facility_code: string;
  facility_name: string;
  batch_code: string;
  reason_codes: string[];
  reason_text: string;
}

export interface Proposal {
  id: number;
  proposal_code: string;
  scenario_name: string;
  snapshot_id: string;
  rule_version: string;
  forecast_version: string;
  medicine_id: number;
  medicine_sku: string;
  medicine_name: string;
  criticality: Criticality;
  from_facility_code: string | null;
  from_facility_name: string | null;
  to_facility_code: string;
  to_facility_name: string;
  batch_code: string | null;
  batch_expiry_day: number | null;
  proposed_qty: number;
  pack_size: number;
  eta_day: number | null;
  status: string;
  action_type: 'transfer' | 'procurement' | 'none';
  first_shortage_day: number | null;
  uncovered_gap_units: number;
  donor_reserve_units: number;
  donor_min_projected_units: number;
  expiry_saved_units: number;
  procurement_qty: number;
  confidence: string;
  reason_codes: string[];
  explanation_text: string;
  rejected_alternatives: RejectedAlternative[];
  what_would_change: string;
  timeline_before: DayProjection[];
  timeline_after: DayProjection[];
  approved_by: string | null;
  rejection_reason: string | null;
  created_at: string | null;
  updated_at: string | null;
  is_simulated: boolean;
}

export interface InboundPO {
  po_number: string;
  quantity: number;
  arrival_day: number;
}

export interface FacilityStockSummary {
  on_hand: number;
  reserved: number;
  available: number;
  expiring_within_14d: number;
  inbound_pos: InboundPO[];
}

export interface StockMatrixRow {
  medicine_id: number;
  sku_code: string;
  display_name: string;
  criticality: Criticality;
  storage_type: string;
  pack_size: number;
  min_shelf_life_days: number;
  facilities: Record<string, FacilityStockSummary>;
}

export interface ExpiringBatchSummary {
  batch_code: string;
  facility_code: string | null;
  medicine_sku: string | null;
  medicine_name: string | null;
  available_units: number;
  expiry_day: number;
}

export interface NetworkOverview {
  is_simulated: boolean;
  snapshot_timestamp: string;
  facilities: Array<{
    id: number;
    code: string;
    name: string;
    facility_type: string;
    reserve_units_default: number;
  }>;
  routes: Array<{
    from: string;
    to: string;
    transit_days: number;
    transfer_cost_per_pack: number;
    is_active: boolean;
  }>;
  expiring_batches: ExpiringBatchSummary[];
  stock_matrix: StockMatrixRow[];
}

export interface PolicyReplayItem {
  policy_name: string;
  label: string;
  unmet_units: number;
  stockout_days_total: number;
  stockout_days_critical: number;
  expired_units: number;
  emergency_orders: number;
  transfer_count: number;
  transfer_cost: number;
  donor_reserve_breaches: number;
  stress_donor_shortages: number;
}

export interface PolicyReplayResponse {
  is_simulated: boolean;
  note: string;
  policies: PolicyReplayItem[];
}

export interface BacktestModelItem {
  model_name: string;
  horizon_days: number;
  mae_units: number;
  rmse_units: number;
  missed_stockouts: number;
  false_alerts: number;
  avg_warning_days: number;
}

export interface BacktestResponse {
  is_simulated: boolean;
  horizon_days: number;
  models: BacktestModelItem[];
}

export interface AuditEventItem {
  id: number;
  entity_type: string;
  entity_id: string;
  action: string;
  actor_role: string;
  actor_facility: string | null;
  reason: string | null;
  created_at: string | null;
}

export interface CSVImportResult {
  template_type: string;
  rows_processed: number;
  rows_inserted: number;
  rows_updated: number;
  warnings: string[];
  errors: string[];
  snapshot_fresh: boolean;
}
