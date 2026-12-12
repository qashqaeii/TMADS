# Phase 13.5 — Production performance optimization

Baseline 2b12874. Prior production health showed no incidents, all 21 monitored
tasks observed and a zero default queue. HTTP routes empty because existing
diagnostics only recorded slow requests and server errors; no latency baseline.

## Changes
- Dashboard uses existing lifetime metrics and 30-day chart; skips unused
  sparkline history and creative prefetch (two fewer queries on a nonempty
  portfolio), derives linked count from rows, resolves latest linked ad once.
- Request-scoped UI rate memoization, no cross-user data cache.
- Live stats worker reuses its loaded ads rather than issuing a second query.
- Command center skips redundant alert categories before SQL aggregation,
  shares health/maintenance reads, combines order counts. No financial
  authorization cache, provider write or scheduling change.
- Existing private diagnostic file receives uniformly sampled successful
  named GET requests (1 in 10); original slow/error events unchanged.
  Bounded tail 256 KiB / one hour, up to 100 sampled route buckets, top 20
  by observed max, p95 only with >=20 samples. No raw paths, user IDs,
  query strings, request content or credentials. Not browser/network latency.
  Sampling can be disabled with GRAMADS_HTTP_SAMPLING_ENABLED=false.
  Existing external log rotation remains required.

## Verification
Run tests/test_production_performance.py independently in isolated test
environment. Actual MySQL query plans and wall-time improvements not yet
measured. Do not infer load capacity from a healthy idle snapshot.
Production after deploy: inspect gramads_health --local, open normal
customer and manager pages, repeat report with representative traffic.
Compare sample count/p50/p95 by route, same workload and sample window.
Use systemctl show gramads-web.service gramads-worker.service
with MemoryCurrent, CPUUsageNSec, TasksCurrent; inspect free -h and df -h.
No migrations, new dependencies or gates. Do not alter DB indexes, workers,
Redis limits or polling cadence without measured evidence. GitHub Actions
not used as acceptance criterion per operator.
