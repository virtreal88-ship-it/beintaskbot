"""Transport-neutral classification of material transitions for new-company alerts."""
from tenant_dialog_company_status import classify_company_dates


# Snapshot adapters must supply only fields read with current authority.
_FIELDS = {
    "task": (("status", "status"), ("responsible_id", "responsible")),
    "order": (("status", "status"), ("responsible_id", "responsible")),
    "deal": (("pipeline_id", "stage"), ("stage_id", "stage"),
             ("responsible_id", "responsible")),
    "support": (("status", "status"), ("assigned_to", "responsible")),
    # The observer adapter supplies the IDs from Linear assignee and state
    # objects; do not compare translated names or absent provider fields.
    "linear": (("state_id", "status"), ("assignee_id", "responsible")),
}


def material_changes(kind, before, after, *, created=False, completed=False, baseline=False):
    """Explicit creation and trusted post-commit snapshots only.

    Missing fields are not equivalent to an empty value. Replays and same-
    version writes are deduplicated by the event ledger, not by text hashes.
    """
    if kind not in _FIELDS or baseline:
        return ()
    if created:
        return ("created",)
    if before is None or after is None:
        return ()
    changes = []
    for key, event in _FIELDS[kind]:
        if key not in before or key not in after or before[key] == after[key]:
            continue
        if event == "status" and completed:
            event = "completed"
        if event not in changes:
            changes.append(event)
    return tuple(changes)


def qualifies(company_dates, *, selected_company_id=None, today, days):
    """Use exact confirmed company IDs; the explicit company always wins."""
    if selected_company_id is not None:
        dates = (company_dates.get(selected_company_id),)
    else:
        dates = company_dates.values()
    return classify_company_dates(dates, today=today, days=days) == "new"
