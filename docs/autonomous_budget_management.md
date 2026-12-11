# Autonomous Operations 5.0 — Phase 06

Reuse the existing signed managed-increase quote, capped wallet reserve, verified
funding receipt, allocation receipt, settlement and risk-buffer release. Recheck
the actor and gate before the ad mutation even after funding. If that check fails,
do not replay or release a possibly funded reservation. Keep financial cases
with incomplete evidence in review. Guard against releasing more than the wallet
actually has reserved.

New native lane: increase/decrease customer-owned ads in their own currency
(TON, EUR, integer XTR). No IRR pricing, wallet, funding or central fallback.
Correct the previous direct-increase proposal path that treated input as toman.
A managed decrease can optionally return credit to its own related account;
explicitly disclose that this is NOT a refund to the IRR wallet. No automatic
related-to-main withdrawal or conversion into IRR: historical purchase lots,
actual remaining cost basis, service fee treatment and verified transfer evidence
are not established by the ad's remaining budget. A wallet refund must not be
inferred from an ad balance. The existing managed increase still returns only
its unused risk buffer after verified allocation, not the advertising principal.

Owner confirms a five-minute signed proposal tied to action, amount, currency,
ad/account/connection/token fingerprint. No mutation at preview or confirmation.
Operations use existing RemoteAdOperation uniqueness and existing financial queue.
Claim checks again before writes; the durable write barrier is committed before
the provider mutation. Require live account identity and balance; decreases require
a recorded paused state at least ten minutes old plus live explicit paused state
and provider acceptance. This local history is conservative evidence, not proof
of uninterrupted external pause. Check exact ad receipt and a separate read;
for decreases also check exact increase in the same account balance. Concurrent
spend or unrelated external activity may prevent exact matching; leave uncertain.
No replay. Five bounded read-only recovery attempts, at least five minutes apart,
only if a matching durable write receipt exists. Prewrite failures require a new
customer confirmation. Stale execution fenced at 30 minutes.

Manager queue defaults to exceptions, normal queued operations remain accessible.
No new migration, Celery schedule, API dependency or GitHub Actions change.
New gates default off:
    GRAMADS_NATIVE_BUDGET_ENABLED=False
    GRAMADS_AUTO_MANAGED_DECREASE_ENABLED=False
Existing managed-increase gate and IRR cap remain unchanged.
Check with python manage.py autonomous_budget_status.
Isolated offline tests:
    python -m pytest -q tests/test_native_budget.py tests/test_automatic_budget.py tests/test_budget_proposals.py tests/test_managed_budget_increase.py
Do not enable until test and authorized limited provider trial succeed.
