# First WhatsApp list: repeated history scans

The All sources screen starts its native WhatsApp list independently of TikTok
and Instagram. The native first page waits for its authorized revision, full
route projection, lifecycle/ACL checks, logical grouping and counters. The
existing final page limit is 20. Applying a physical SQL limit before those
checks would underfill pages and lose accessible chats; this change does not
move pagination or alter any filter.

Two redundant history operations were reproduced against main `59765c3f`:

* `ListSnapshot` checked conflict-marked message JSON once per unassigned direct
  route. It now materializes only the same conflict identifiers once per exact
  tenant and candidate source set. A positive candidate still passes the
  existing `conflicted()` reconciliation; source/tenant/alias rules are intact.
* `_unread_counts` looked up the latest message and attempted an insertion even
  when an exact actor/route read cursor already existed. The missing-cursor
  relation now precedes that lookup. The initial cursor rule and concurrent
  `ON CONFLICT DO NOTHING` guard remain; existing cursors never advance here.

The deployed UI, archive order, drafts, source adapters, global counters and
revision/watch subscription are unchanged. No new polling, cache, DDL, provider
call or production data operation is introduced. Existing selected-page phone,
company and operator enrichment stays bounded to the selected rows.

## Controlled measurement

The fixture uses a disposable localhost PostgreSQL 16 database, the actual
listing function, an HTTP bridge and the shipped Chromium renderer at 390px.
Each sample uses a fresh browser page. The entry timestamp is the authorized
profile/view activation after scripts load; a MutationObserver records the
first 20 cards and two animation frames record paint. This excludes bundle
download, real login and mobile WAN latency. Five retained samples per role and
variant alternate before/after order, after one warm-up pair. Database history
and read cursors are retained, as for a returning operator's first page visit.
All browser traffic is intercepted; real provider/customer endpoints are absent.

Local verified run (milliseconds, medians):

| Stage | Owner before | Owner after | Staff before | Staff after |
| --- | ---: | ---: | ---: | ---: |
| Entry to first 20 painted cards | 1009.8 | 857.8 | 1064.0 | 960.0 |
| HTTP list request | 894.2 | 750.2 | 964.0 | 854.5 |
| Listing work | 880.7 | 741.5 | 953.7 | 840.7 |
| Remaining SQL, including route projection | 573.1 | 616.9 | 542.4 | 531.1 |
| ACL SQL | 8.2 | 10.0 | 10.8 | 10.4 |
| Revision SQL | 4.8 | 3.7 | 4.8 | 6.5 |
| Assignment enrichment SQL | 174.2 | 15.8 | 167.2 | 14.7 |
| Unread SQL | 41.4 | 27.1 | 135.0 | 156.4 |
| Logical grouping | 1.7 | 1.8 | 1.4 | 1.8 |
| HTTP/fixture overhead outside listing | 13.1 | 10.7 | 7.9 | 13.4 |
| Response ready to paint | 51.5 | 55.4 | 45.9 | 45.1 |

First paint improved **15.1% owner / 9.8% staff** in this run. Individual SQL
timings vary with the shared runner; independent medians do not sum to total
latency. ACL figures measure SQL issued by access/policy helpers, not every
Python authorization operation. Grouping includes its existing SQL, so it is
not another additive SQL bucket.

Native `EXPLAIN (ANALYZE, FORMAT JSON, TIMING OFF)` verifies the stable work
reduction: conflict-message scan loops **646 → 1**; already-initialized cursor
history scan loops **647 → 0**. CI asserts these work invariants and full payload
equality, not a fragile millisecond threshold. Fresh missing cursors retain
their history lookup and initial-state semantics.

The supplied production sample (88 successful native API GETs, p50 683ms,
p95 5883ms) measures a different path/window and is not this browser benchmark.
No claim is made that these changes explain its entire tail latency. Production
first-paint acceptance for an authenticated owner and staff remains outstanding.

## Regression coverage and reproduction

The synthetic list fixture places 75 routes owned by another operator and 60
routes on an unavailable staff source ahead of 45 accessible chats. It includes
closed routes and a group on two physical sources. Before/after comparisons
include every returned field, nested group sources, channels, agents, counts,
revision, search, source/state/lifecycle filters, the New-company filter, source
revocation, and all subsequent pages without duplicate or missing logical rows.
Conflict tests cover conversation ID/LID/JID and cross-source/cross-tenant
collisions. Existing unread tests cover insertion-order cursors, late arrivals,
read marking, linked routes and group copies. Existing browser tests cover
20→30→35 More, retained focus/scroll, independent source lists and drafts.

From `beintaskbot-main`, with the repository Python requirements, pytest,
PGlite 0.5.11 and Playwright 1.62.1 installed under `.support-test-deps`:

```sh
DATABASE_URL=postgresql://invalid.invalid/disabled PYTHONPATH=.:tests \
  python -m pytest -q tests/test_whatsapp_list_first_page.py tests/test_dialog_list_page_size.py
BEINTASKBOT_TEST_POSTGRES_DSN='host=127.0.0.1 port=55442 user=postgres password=local-dialog-fixture dbname=postgres' \
  DATABASE_URL=postgresql://invalid.invalid/disabled PYTHONPATH=.:tests \
  python -m pytest -q -s tests/test_whatsapp_list_first_paint_postgres.py
```

The native fixture refuses non-localhost DSNs and creates/drops its own `test_*`
database. `.github/workflows/whatsapp-first-list.yml` runs both parity and native
browser checks and uploads `benchmark.json` with every sample. Optional
`CHROMIUM_PATH` selects an already installed Chromium executable.
