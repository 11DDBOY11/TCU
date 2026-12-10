/** Format a UTC ISO timestamp in Asia/Kolkata (IST). */
export function formatIstTimestamp(iso: string | null | undefined): string {
  if (!iso) return '—';
  return (
    new Date(iso).toLocaleString('en-IN', {
      timeZone: 'Asia/Kolkata',
      dateStyle: 'medium',
      timeStyle: 'short',
    }) + ' IST'
  );
}

/** Human-readable labels for deterministic rules-engine reason codes. */
export const REASON_CODE_LABELS: Record<string, string> = {
  SAFE_TRANSFER_APPROVED_RULES: 'Cleared all safety, reserve, expiry, and ETA rules',
  ETA_BEFORE_SHORTAGE: 'Route arrives before projected stockout day',
  DONOR_RESERVE_INTACT: 'Donor facility reserve remains protected',
  SHELF_LIFE_CLEARED: 'Remaining shelf life satisfies recipient policy',
  EXPIRY_WASTE_REDUCED: 'Puts expiring donor batch units to clinical use',
  NO_ADDITIONAL_PO_NEEDED: 'Confirmed inbound PO restores long-term coverage',
  ROUTE_DELAYED_PAST_SHORTAGE: 'Route delayed past first shortage day',
  INSUFFICIENT_DONOR_RESERVE: 'Donor cannot release a full pack without breaching reserve',
  NO_SAFE_TRANSFER_EXISTS: 'No safe cross-facility transfer available',
  ESCALATED_TO_PROCUREMENT: 'Escalated to procurement for authorized order review',
};
