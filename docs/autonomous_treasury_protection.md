# Phase 10 — Treasury Protection

## Scope and rollout

Local, read-only coverage is always visible in `treasury_protection_status`
and the existing system health view. No new API provider, periodic job,
migration or service is required. The existing treasury cache is display-only.

Enforcement is **disabled by default**. When enabled on the MySQL writer, a
single session-level named lock serializes central checkout admission,
platform-managed child funding, legacy central ad creation and legacy central
budget increases. Legacy writes acquire the same lock before claim as well as at the debit boundary, preventing simultaneous legacy preflight claims from fencing each other. It is acquired before the wizard atomic transaction, so the
paid reservation is committed before the next checkout obtains the lock.
At a provider debit boundary the guard reads the live central account, checks
currency/identity, excludes the current source exactly once, and checks
remaining capacity before the call. The same lock is used by web and workers.
Never enable against multiple independent writers or a transaction-pooling
proxy that cannot preserve a MySQL session. Direct customer-owned accounts,
existing ad delivery, withdrawals/refunds and budget decreases are not gated.

## Exposure and risk

* Paid/ready/submitting central orders not already allocated and active,
  unfunded managed/legacy increases are counted. Pending proposals are shown
  separately; they are not treated as paid reservations.
* Completed child funding and bound legacy ads are excluded from the central
  commitment total. Executing/uncertain outbound transfers are counted once
  in a separate conservative exposure estimate. Any unresolved debit or
  invalid commitment prevents new central admission until reconciled.
* Free capacity = live remaining TON - max(minimum reserve, balance times
  reserve percent) - outstanding commitments - ambiguous outbound exposure.
  The latter may already be deducted remotely; this is a conservative
  lower-bound estimate, not an asserted double debit. Defaults: 0.5 TON and 5%.
* Fresh cached Nobitex best ask is used for an indicative replacement cost.
  When the rate gate is enabled, new purchases/increases require coverage of
  that cost by the locked advertising amount plus risk buffer. It is not a
  guarantee of executable market depth or future profitability. Existing paid
  campaign submissions are not repriced. Manual display rates are not market
  evidence. The existing quote VWAP and fee rules remain unchanged.
* A fresh snapshot, valid account and sufficient commitments automatically
  restore eligibility; no automatic transfer, purchase, refund or ad pause is
  initiated by this component. AuditLog records authorization/refusal, not
  successful provider movement. A denial before provider I/O after an existing
  claim can still enter the prior conservative reconciliation lane; resolve
  it through existing order/operation recovery rather than retrying blindly.

## Validation and operations

Run the new status command with enforcement off and review the actual reserve,
rate and obligations. Run tests on MySQL and verify two concurrent checkouts,
checkout vs funding, two funding calls, provider timeout/recovery, legacy
receipt persistence, customer-owned bypass, and no movement on a blocked
decision in a controlled environment. A MySQL session lock is not a provider
transaction; external/manual central spending and eventual provider balance
consistency remain operational risks. Other unverified or out-of-band write
paths must be audited before enabling. There is no statistical liquidity
forecast or external alert delivery in this phase; health shows pre-emptive
warnings and current exposure only.

Settings:
```
GRAMADS_TREASURY_PROTECTION_ENABLED=false
GRAMADS_TREASURY_MIN_RESERVE_TON=0.5
GRAMADS_TREASURY_RESERVE_PERCENT=5
GRAMADS_TREASURY_REQUIRE_FRESH_RATE=true
```

With a backup, test results, a fresh market rate and reconciled outstanding
operations, explicitly enable in a controlled deployment; restart web and
worker together. Roll back enforcement by setting the gate false and
restarting them; reporting remains available. Do not remove existing financial
gates or bypass uncertain transfers.
