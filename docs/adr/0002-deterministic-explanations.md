# ADR 0002: Deterministic Explanations Over Generative LLM Calls

## Status
Accepted

## Context
Pharmacy staff need trustworthy, auditable reasons why a donor was selected or rejected, without hallucinated quantities or non-deterministic text.

## Decision
Generate all `reason_codes` (`ReasonCode` `StrEnum`), `explanation_text`, `rejected_alternatives`, and `what_would_change` deterministically from stored simulation facts in `rules.py`.

## Consequences
Zero LLM latency or API-key dependency in the critical decision path, 100% reproducible explanations, and plain-language mappings in the UI.
