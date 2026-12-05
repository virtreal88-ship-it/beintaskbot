# Sales Stage 3.3: Follow-ups and loss evidence

This branch is a policy-only start. It must not be merged or presented as an
active workflow until an authorized producer, an employee-facing configuration,
exact read guards and native integration tests are in place. No settings are
enabled by installing this code.

## Follow-up path

Use the existing Follow-up scenario store and worker. Add an explicit optional
sales event to an existing owner-configured scenario. Keep unbound scenarios and
their manual use unchanged. The initial automatic sales binding only allows one
internal task step and never invokes a model or sends a message. The current
worker exposes only ordinary manual-start scenarios; a sales binding cannot
silently run via that endpoint.

| Event | Required evidence |
| --- | --- |
| Manager did not reach customer | First committed completion of the native sales task with outcome `no_answer`. |
| Customer asked for later contact | Current confirmed sales task completion with outcome `callback`, or separately recorded explicit contact time. |
| Customer stopped replying | The exact current outgoing message remains unanswered through the configured delay. A dialogue-wide last activity counter is not enough. |
| Proposal sent | Explicit staff-recorded receipt bound to the actual outgoing message, not a keyword classifier or draft. |
| After demo | Explicit demo-completed receipt. The existing `demo` outcome means an appointment, not a completed demo. |

On the worker side, reuse checked context and source locks and existing task
grants. Hold route, tenant, scenario version and evidence identity; retries
must converge. Before materializing the approval/task, re-read source generation,
current history, relevant deal/task state, scope and current responsible employee.
If a customer replies, the context changes, a policy is turned off, access is
lost or the evidence is unavailable, no task or outbound action should result.
This is independent of the old auto-send path and must not relax employee
takeover or provider authorization to make a synthetic scenario pass.

## Missing opportunities

Use the existing staff notification center. Draw evidence from exact committed
records; keep evidence references and timestamps, not transcripts, phones or
model text. A native overdue task proves itself through the still-open task and
its recorded deadline. Other cases require an explicit callback request
without an open/processed obligation, an interested/repeat incoming message
without a later qualifying response, a linked deal without work through the
owner's configured interval, or a missed promised callback. Incomplete history
and delayed sync do not count as missing responses.

Do not enable notices retrospectively on old tasks. Use a server-recorded opt-in
activation time. Stable event/evidence identities prevent repeated notices;
recheck task and source access when reading the notice, not only on emission.
Use existing exact task/deal/chat URLs and the existing bell. Do not add a
standalone dashboard or modify technical-support behavior.
