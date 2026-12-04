"""Contact details scoped to the attested conversation, separate from identity."""
import re

from tenant_linear_policy import TenantLinearError


def normalize(value):
    if not isinstance(value,str) or len(value)>35 or not re.fullmatch(r'[+0-9 ().-]*',value):
        raise TenantLinearError('invalid_phone',400)
    raw = re.sub(r'[ ().-]','',value)
    if not raw or re.fullmatch(r'\+[1-9][0-9]{6,14}',raw):
        return raw
    if re.fullmatch(r'0[1-9][0-9]{8}',raw):
        return '+994'+raw[1:]
    if re.fullmatch(r'994[1-9][0-9]{8}',raw):
        return '+'+raw
    raise TenantLinearError('invalid_phone',400)


def phone_info(cur,tenant,actor,route_id,proof,data):
    candidates=proof.get('phone_candidates')
    if not isinstance(candidates,list):
        raise TenantLinearError('phone_evidence_unavailable',503)
    cur.execute('''SELECT phone,origin,source_message,revision FROM saas_external_dialog_phones
        WHERE tenant_id=%s AND route_id=%s FOR UPDATE''',(tenant,route_id))
    saved=cur.fetchone()
    previous=saved['revision'] if saved else 0
    if data['action']=='set_phone':
        fields=data.get('fields')
        if not isinstance(fields,dict) or set(fields)-{'previous_revision','phone','source_message'}:
            raise TenantLinearError('invalid_phone',400)
        number=normalize(fields.get('phone'))
        message=fields.get('source_message')
        if message is not None and {'phone':number,'message_id':message} not in candidates:
            raise TenantLinearError('phone_evidence_changed',409)
        origin='customer_message' if message is not None else 'staff'
        unchanged=saved and (saved['phone'],saved['origin'],saved['source_message'])==(number,origin,message)
        if type(fields.get('previous_revision')) is not int:
            raise TenantLinearError('invalid_phone_revision',400)
        if not unchanged and fields['previous_revision']!=previous:
            raise TenantLinearError('phone_changed',409)
        write=not unchanged
    elif not saved and len(candidates)==1 and not proof['phones_truncated']:
        candidate=candidates[0]
        number,origin,message=candidate['phone'],'customer_message',candidate['message_id']
        write=True
    else:
        write=False
    if write:
        cur.execute('''INSERT INTO saas_external_dialog_phones
            (tenant_id,route_id,phone,origin,source_message,updated_by) VALUES(%s,%s,%s,%s,%s,%s)
            ON CONFLICT(tenant_id,route_id) DO UPDATE SET phone=EXCLUDED.phone,
              origin=EXCLUDED.origin,source_message=EXCLUDED.source_message,updated_by=EXCLUDED.updated_by,
              revision=saas_external_dialog_phones.revision+1 RETURNING phone,origin,source_message,revision''',
            (tenant,route_id,number,origin,message,actor if data['action']=='set_phone' else None))
        saved=cur.fetchone()
        if data['action']=='set_phone':
            from tenant_ai_agents_store import _audit
            _audit(cur,tenant,actor,'external_phone_updated','external_dialog',route_id,{'origin':origin})
    return {'phone':dict(saved) if saved else {'phone':'','revision':0},'candidates':candidates,
            'truncated':proof['phones_truncated'],'route_revision':proof['source_revision']}
