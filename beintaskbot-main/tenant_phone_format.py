"""User-entered Azerbaijani number notation; not provider identity evidence."""
import re

NOTATION = re.compile(r'\+?[0-9() .-]+')
NATIONAL = re.compile(r'[1-9][0-9]{8}')


def az_national_number(value):
    if not isinstance(value,str) or not NOTATION.fullmatch(value.strip()):
        return None
    raw=value.strip()
    digits=re.sub(r'[^0-9]','',raw)
    if digits.startswith('994') and len(digits)==12:
        national=digits[3:]
    elif raw.startswith('+'):
        return None
    elif digits.startswith('0') and len(digits)==10:
        national=digits[1:]
    else:
        national=digits
    return national if NATIONAL.fullmatch(national) else None
