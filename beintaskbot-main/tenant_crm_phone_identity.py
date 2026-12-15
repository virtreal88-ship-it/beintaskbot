"""Tenant-wide phone identity for native contact writers."""
import re

from tenant_phone_format import az_national_number


def phone_variants(value):
    value = str(value or '').strip()
    if not re.fullmatch(r'\+?[0-9() .-]+', value):
        return ()
    digits = re.sub(r'[^0-9]', '', value)
    if not digits:
        return ()
    explicit = value.startswith(('+', '00'))
    if value.startswith('00'):
        digits = digits[2:]
    if not explicit and (national := az_national_number(value)):
        digits = '994' + national
    if not re.fullmatch(r'[1-9][0-9]{6,14}', digits):
        return ()
    variants = [digits, '00' + digits]
    if re.fullmatch(r'994[1-9][0-9]{8}', digits):
        variants += ['0' + digits[3:], digits[3:]]
    return tuple(variants)


def lock_phone_identity(cur, tenant, value):
    variants = phone_variants(value)
    if variants:
        # Shared with authenticated WhatsApp and call-contact writers.
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                    (str(tenant) + ':wa:' + variants[0],))
    return variants


def phone_used_by_other(cur, tenant, variants, except_contact=None):
    if not variants:
        return False
    cur.execute("""SELECT EXISTS(SELECT 1 FROM saas_crm_native_contacts
        WHERE tenant_id=%s::uuid AND archived_at IS NULL AND phone<>''
        AND (%s::uuid IS NULL OR id<>%s::uuid)
        AND regexp_replace(phone,'[^0-9]','','g')=ANY(%s::text[])) AS used""",
                (tenant, except_contact, except_contact, list(variants)))
    return bool(cur.fetchone()['used'])


def require_phone_available(cur, tenant, variants, except_contact=None):
    from tenant_crm_native_access import CRMAccessError

    if phone_used_by_other(cur, tenant, variants, except_contact):
        # Do not disclose an inaccessible contact's ID, name or company.
        raise CRMAccessError('duplicate_contact_phone', 409)
