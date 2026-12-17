"""Fixed per-service AZN rewards; absent/zero means no automatic accrual."""
from decimal import Decimal, InvalidOperation
import re


def reward_amount(value: object = '0.00') -> int:
    if not isinstance(value, str):
        raise ValueError('Xidmət haqqını mətn kimi yazın, məsələn 25.00.')
    try:
        amount = Decimal(value.strip())
        if not amount.is_finite() or amount < 0 or amount > Decimal('999999999.99') or amount != amount.quantize(Decimal('0.01')):
            raise ValueError()
        return int(amount * 100)
    except (InvalidOperation, ValueError, OverflowError):
        raise ValueError('Xidmət haqqı sıfır və ya müsbət AZN məbləği olmalıdır (iki qəpik rəqəmi).') from None


def installation_amount(value: object) -> int:
    if not isinstance(value, str) or re.fullmatch(r'[0-9]{1,9}(?:\.[0-9]{1,2})?', value) is None:
        raise ValueError('Montaj haqqını AZN ilə yazın, məsələn 25.00.')
    return reward_amount(value)


MAX_REWARD_MINOR = 99_999_999_999


def delivery_reward_minor(value: object) -> int | None:
    if value is None or value == '':
        return None
    if not isinstance(value, str) or re.fullmatch(r'[0-9]{1,9}(?:\.[0-9]{1,2})?', value) is None:
        raise ValueError('Çatdırılma haqqını AZN ilə yazın, məsələn 25.00.')
    return reward_amount(value)


def combined_reward_minor(base: int, delivery: int | None) -> int:
    total = base + (delivery or 0)
    if not 0 <= total <= MAX_REWARD_MINOR:
        raise ValueError('Xidmət və çatdırılma haqqının cəmi icazə verilən həddi keçir.')
    return total


def format_reward(minor: int) -> str:
    return format(Decimal(minor) / 100, '.2f')


def service_reward(settings: dict, service_id: str) -> int:
    service = next((row for row in settings.get('services', []) if row['id'] == service_id), {})
    return reward_amount(service.get('reward_amount', '0.00'))
