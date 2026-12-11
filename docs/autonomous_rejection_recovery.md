# Autonomous Operations 5.0 — Phase 08: Telegram rejection recovery

Provider contract in docs/Telegramads-API-INFORMATION.md: status declined,
decline_reason.text and decline_reason.description_html; editAd accepts text,
and normally triggers review automatically if ad budget is nonempty. The separate
submitAdForReview is only for ready_for_review. editAd has no documented
idempotency key. The new lane never creates an ad or retries a write.

Display the short original reason and sanitized plain-text detail, along with
conservative Persian category/guidance; no claim to have translated every reason.
Unknown, contradictory, prohibited, destination or targeting reasons do not enter
the text-only lane. For recognized editorial headings, suggest whitespace and
repeated-punctuation cleanup only if local text checks pass. User must actually
review and confirm changed content; no paid AI. The heading allowlist is a local
heuristic, not an official complete list of provider codes.

Text-only existing-ad correction is gated OFF by default. Require single
tenant-bound linked ad, exact observed decline and creative, channel/bot
destination, no media/schedule, settled managed order with matching funding receipt
or customer-owned account without IRR order, no open/uncertain operation or transfer,
current policy version, explicit signed customer confirmation and strict policy
evaluation of proposed text (temporary savepoint rolled back). Existing local
creative is updated only after a separate authenticated account/ad read matches.
Positive live remaining budget required; user consent explicitly covers resumption
of consumption of existing credit after review. No new allocation, wallet debit,
refund or new campaign. No second write if response remains ready_for_review:
show the existing management route for separate review request.

Use RemoteAdOperation uniqueness, marker rejection_recovery_v1, one job per tick
every 120 seconds, soft 240s/hard 300s, 30-minute queue/stale limit. Commit the
write barrier before edit; timeout remains uncertain. Up to five read-only
checks at least five minutes apart compare the same ad, text, currency, destination
and unchanged settings; no replay. Late/stale responses fenced by status/timestamp.
The manager cannot use generic execute/reconcile on this marker; only its specific
read-only reconciliation. Existing notifications are specialized on decline transition
including settlement. UI, health and alerts expose exceptions. The main status sync
still respects financial locks; no bypass for pending allocation. No automatic
IRR refund after remote rejection: evidence and refund terms in Phase 07 remain
required. Internal rejection refund path unchanged.

Default GRAMADS_REJECTION_RECOVERY_ENABLED=False. No migration or new paid API.
Run setup_beat and restart web/worker/beat after deployment. Read-only:
    python manage.py rejection_recovery_status
Offline tests on isolated DB:
    python -m pytest -q tests/test_rejection_recovery.py tests/test_telegram_sync.py tests/test_allocation_settlement.py
Provider contract and concurrent behavior must be validated in staging; no live
ad edit or financial operation performed during implementation. No CI changes.
