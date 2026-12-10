# ADR 0004: Idempotent Atomic Stock Reservation Lifecycle

## Status
Accepted

## Context
Two pharmacists or coordinators clicking "Approve" concurrently on the same donor batch must never double-reserve stock, and network retries must not double-deduct inventory.

## Decision
Use an atomic conditional `UPDATE batches SET quantity_reserved = quantity_reserved + qty WHERE id = :id AND status = 'active' AND (quantity_on_hand - quantity_reserved) >= qty` inside a DB transaction, paired with unique `idempotency_key` checks and a strict state machine (`Proposed -> Approved/Reserved -> In Transit -> Received`).

## Consequences
Concurrent approvals result in exactly one `200 OK` and one `409 Conflict`, proven by multi-threaded tests.
