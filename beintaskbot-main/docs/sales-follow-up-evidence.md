# Sales Stage 3.3: Follow-ups and loss evidence

This draft adds one complete opt-in overdue alert and prepares deterministic
Follow-up policy. Do not merge it as the completed Stage 3.3. No setting is
enabled by installing this code. A narrow Connect task-backed appointment path
is implemented in the draft API; other channels and UI are not yet wired.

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

### Native overdue proof now wired in the draft

The owner can opt into overdue sales notifications in the existing company
workflow settings. No history before activation is alerted. The existing
notification worker creates only an internal bell entry for each exact unresolved
sales task/deadline; no push or Telegram payload is produced. All reads, unread
counts and read mutations recheck the active company owner and task authority.
Completion, archive, a changed deadline or switch-off hides the stale event.

A separate bell entry identifies a missed deadline for an approved
callback Follow-up task. It requires the exact first `callback` completion
and applied staff approval linked to the new task, plus an actual recorded
deadline. A pending approval, a generic sales task, a `no_answer` sequence,
or a callback without a deadline is not proof. This means the task is
overdue; it does not claim the employee never placed a call.

### Connect task-backed Follow-up now wired in the draft API

`list_sales` / `start_sales` operate on an employee's exact completed native
sales task in an authorized Connect conversation. An owner-enabled scenario
must match the recorded no-answer or callback outcome. One approval-only
task uses the existing worker, grant checks, and approval API. The original
completion event and last message remain pinned until approval. A newer reply,
task reopen, different responsible employee, permission loss, agent or policy
change prevents the follow-up. No customer message is produced. The draft
also carries exact Instagram, native TikTok and website widget source proofs.
Existing manually started sequences are unchanged.

### Website widget: proof of a repeated unanswered sales contact

The draft uses the existing internal bell and a separate default-off workflow setting.
It requires a first completed sales callback task, current exact widget
connection and assignment, an up-to-date gap-free history, and two later
customer messages witnessed in the current revision/generation. Both
must follow the company activation and the original task completion.
Any intervening staff message, a matching obligation, unavailable source
or unproved history suppresses the finding. Only the employee who currently
owns both the task and the accepted dialog is notified. The bell rechecks
that evidence and permissions at read time. The notice contains no customer
or message text and links to the existing task. No Telegram or push is sent.

### Callback marked by staff but no follow-up task yet

The read-only hook checks an actual first completion with the callback
outcome and a current, staff-started Follow-up whose due approval is still
pending after the grace period. It rechecks the original route, active
assignment, unchanged inbound and scenario, and absence of an open or
already-created matching task. Connect and the website widget have local
attestation paths; unproved remote sources do not participate. This does
not infer a customer promise from model prose or claim that calls outside
the CRM never happened. An internal notification for this case is not
wired yet.
