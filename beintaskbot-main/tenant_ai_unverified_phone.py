"""Capture a customer-provided number as unverified dialogue evidence only."""
import hashlib
import re

from tenant_linear_policy import TenantLinearError

_NUMBER=re.compile(r'(?<![\w@])\+?[0-9][0-9 \t().-]{5,30}[0-9](?![\w@])',re.UNICODE)
_LABEL=re.compile(r'(?:телефон|тел\.|номер|phone|telephone|number|nömrə|nomre|əlaqə|elaqe)',re.I)
_NUMBER_ONLY=re.compile(r'^[\s+0-9().-]+$')


def extract(text):
    """Require one unambiguous candidate and never infer identity from it."""
    if not isinstance(text,str) or len(text)>12000:
        return None
    text=text.strip()
    if not text or (not _LABEL.search(text) and not _NUMBER_ONLY.fullmatch(text)):
        return None
    matches=list(_NUMBER.finditer(text))
    if len(matches)!=1:
        return None
    raw=matches[0].group().strip()
    groups=re.findall(r'[0-9]+',raw)
    if len(groups)>1 and any(len(group)>=7 for group in groups):
        return None
    if re.fullmatch(r'[0-9]{4}[-./][0-9]{1,2}[-./][0-9]{1,2}',raw):
        return None
    digits=re.sub(r'[^0-9]','',raw)
    if not 7<=len(digits)<=15:
        return None
    return ('+' if raw.startswith('+') else '')+digits


def incoming_text(cur,tenant,route,message,evidence):
    """Read only the already-admitted incoming event, never another source."""
    if not message or message.get('direction')!='incoming':
        return None
    provider=route['provider']
    if provider in ('tiktok','instagram'):
        text=(evidence or {}).get('incoming_body')
    elif provider=='operator_widget':
        from tenant_operator_widget_sync import KEY
        params=(tenant,route['channel_id'],route['lead_id'],route['conversation_id'],message['id'])
        cur.execute("SELECT body FROM saas_widget_messages WHERE "+KEY+" AND mid=%s AND sender='client'",params)
        row=cur.fetchone()
        text=row['body'] if row else None
    elif provider=='connect':
        cur.execute("""SELECT body FROM saas_crm_messages WHERE tenant_id=%s AND id=%s::uuid
                       AND direction='incoming'""",(tenant,message['id']))
        row=cur.fetchone()
        text=row['body'] if row else None
    else:
        return None
    if not isinstance(text,str) or hashlib.sha256(text.encode()).hexdigest()!=message.get('digest'):
        return None
    return text


def masked(phone):
    if not isinstance(phone,str) or not re.fullmatch(r'\+?[0-9]{7,15}',phone):
        return ''
    digits=phone.lstrip('+')
    return ('+' if phone.startswith('+') else '')+'•'*min(len(digits)-4,8)+digits[-4:]


def note(phone):
    """The candidate is a claim, not a provider-confirmed phone identity."""
    if not isinstance(phone,str) or not re.fullmatch(r'\+?[0-9]{7,15}',phone):
        raise TenantLinearError('ai_tool_phone_unavailable',409)
    return 'Номер со слов клиента (не подтверждён): '+phone
