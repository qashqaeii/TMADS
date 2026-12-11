# Phase 09 — Intelligent Support

Deterministic local evidence, no LLM or paid API. Before submitting a ticket,
select a topic and request guidance. The form remains optional and human support
is always available. Existing campaign support links pass campaign context;
payment-result support links pass the exact payment UUID. Ten recent own top-ups
can be selected. No credential or bank reference is passed into the guide.
No provider calls, new payment, financial correction, ad mutation or automatic
ticket closure. Current DB data is distinguished from live Telegram data.
Unknown/mixed topics remain general; explicit categories take precedence.

New tickets record category, linked validated payment/campaign/order, triage code
and server-derived priority. High priority is evidence-based (missing deposit
receipt, wallet mismatch, unresolved transfer/reconciliation, exhausted payment,
uncertain account); not a keyword claiming urgency. A UUID form key and digest
plus tenant-row lock and unique constraint prevent identical form replay.
Old clients without a form key remain supported, but their repeated submissions
are not deduplicated. Existing matching open tickets are suggested, not forced.
Historical tickets default to general; no historical backfill. Owner can explicitly
resolve or reopen with an explanation. Browser reply/resolve/reopen uses version
fencing; older reply clients without a version remain supported.

Manager gets category filter, related context, and a fresh deterministic draft.
No system response is counted as staff reply or automatically sent. Manager
must review and send a real reply; existing SLA queue remains authoritative.
Health snapshot reports waiting, overdue, high-priority and category totals;
no additional Celery task. No new external dependency.

Migration support.0002_intelligent_support. Run isolated database tests:
    python -m pytest -q tests/test_intelligent_support.py tests/test_support_center.py
Read-only operational report:
    python manage.py intelligent_support_status
No claim of verified UI/browser or database runtime until tests/deploy complete.
