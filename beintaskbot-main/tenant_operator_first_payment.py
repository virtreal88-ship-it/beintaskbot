"""Evaluate first payment only from an authorized, complete Operator ledger."""
from dataclasses import dataclass
from datetime import datetime
from typing import Literal


@dataclass(frozen=True)
class SettledEntry:
    transaction_id: str
    company_id: str
    kind: Literal['initial', 'renewal', 'refund']
    amount_minor: int
    currency: str
    settled_at: datetime
    original_id: str | None = None


def first_payment(company_id, entries, *, history_complete):
    """Return the earliest initial payment still net positive, or None.

    The adapter must supply settled entries and establish complete coverage.
    A malformed or conflicting ledger cannot produce a payment claim.
    """
    if history_complete is not True:
        return None
    unique = {}
    for entry in entries:
        if (
            not entry.transaction_id or not company_id or entry.company_id != company_id
            or type(entry.amount_minor) is not int or entry.amount_minor <= 0
            or entry.kind not in {'initial', 'renewal', 'refund'}
            or not entry.currency or entry.settled_at.utcoffset() is None
            or bool(entry.original_id) != (entry.kind == 'refund')
        ):
            raise ValueError('Invalid settled entry')
        if unique.setdefault(entry.transaction_id, entry) != entry:
            raise ValueError('Conflicting transaction replay')

    refunded = {}
    for entry in unique.values():
        if entry.kind != 'refund':
            continue
        original = unique.get(entry.original_id)
        if (
            original is None or original.kind == 'refund' or original.currency != entry.currency
            or original.settled_at > entry.settled_at
        ):
            raise ValueError('Unmatched refund')
        total = refunded.get(original.transaction_id, 0) + entry.amount_minor
        if total > original.amount_minor:
            raise ValueError('Refund exceeds original settlement')
        refunded[original.transaction_id] = total

    return min(
        (entry for entry in unique.values()
         if entry.kind == 'initial' and refunded.get(entry.transaction_id, 0) < entry.amount_minor),
        key=lambda entry: (entry.settled_at, entry.transaction_id),
        default=None,
    )
