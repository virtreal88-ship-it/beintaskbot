# CRM navigation without repeated loads

Page and panel controllers own one in-memory snapshot for their current authenticated workspace, filters, and source. Do not add general response caching to fetch. A read that depends on a different record, query, workspace, employee, or authorization still requires the appropriate current proof.

- The first visit loads the section. Rapid visits reuse a successful snapshot, not an error or an incomplete request. Lists that can refresh in place revalidate an aging snapshot without blanking it.
- Manual refresh, an actual save or Delete, sync completion, paging and filter changes remain independent of the navigation freshness window. Background failure does not establish a new empty list; authorization denial clears or conceals private content.
- In Support, returning to the case's history keeps the server-pinned history and loaded pages. The developer pane retains its DOM and draft; it reads on first visit and revalidates if stale. Active reply polling remains active only in the relevant visible pane. Access changes clear both the queue and all case data.
- Deals, tasks, contacts and companies make the warm navigation decision before issuing list reads. They retain rows, query and page rather than restarting at page one. Knowledge Center, AI agents, case library, Linear, orders and ledger controllers also reuse warm views, while their explicit operations keep existing routes.
- Dialogues already have a separate recent-list reuse window and live message refresh. Settings already have scoped warm loads; checking credentials, logout, and runtime rights changes are not navigation-cache hits. Sensitive drafts and data are not persisted by this change.

Regression tests use the real application controllers and fixture responses (no live customer writes). The repeat test includes developer tabs, delayed responses, authority change, and preserved list nodes and draft input. Browser checks cover repeated navigation on Deals and Tasks.
