from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from tenant_operator_first_payment import SettledEntry, first_payment


def test_refunds_renewals_and_duplicate_replay():
    at = datetime(2026, 12, 1, tzinfo=timezone.utc)
    purchase = SettledEntry('p1', 'company', 'initial', 100, 'AZN', at)
    later = replace(purchase, transaction_id='p2', settled_at=at + timedelta(days=2))
    refund = replace(later, transaction_id='r1', kind='refund', original_id='p1')
    renewal = replace(purchase, transaction_id='renewal', kind='renewal')
    assert first_payment('company', [refund, later, purchase, refund, renewal],
                         history_complete=True) == later
    assert first_payment('company', [purchase, replace(refund, amount_minor=25)],
                         history_complete=True) == purchase
    assert first_payment('company', [renewal], history_complete=True) is None
    assert first_payment('company', [purchase], history_complete=False) is None
    with pytest.raises(ValueError, match='Conflicting'):
        first_payment('company', [purchase, replace(purchase, amount_minor=10)], history_complete=True)
    with pytest.raises(ValueError, match='Unmatched'):
        first_payment('company', [refund], history_complete=True)
    with pytest.raises(ValueError, match='Invalid'):
        first_payment('other-company', [purchase], history_complete=True)
