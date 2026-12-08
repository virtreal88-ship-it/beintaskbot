"""Content-free receipts for exact overlap with a separately applied task purge."""
from hashlib import sha256
import hmac
import json
from tenant_lead_purge_marker import marker as lead_marker
from tenant_task_purge_marker import marker as task_marker


def _encode(data):
    return json.dumps(data, sort_keys=True, separators=(',',':')).encode()


def _mac(key, data):
    if not isinstance(key,str) or len(key)<32:
        raise ValueError('receipt_key_unavailable')
    return hmac.new(key.encode(),_encode(data),sha256).hexdigest()


def task_facts(tenant, account, tasks):
    return sorted([task_marker(tenant,account,k['id'])[1],
                   lead_marker(tenant,account,k['deal_id'])[1],k['completed'],
                   k['source_revision']] for k in tasks)


def make(key, tenant, actor, account, pipeline, lead_digest, deals, tasks):
    scope=sha256(_encode([tenant,actor,account,pipeline])).hexdigest()
    data={'schema':1,'scope':scope,'lead_digest':lead_digest,
          'lead_markers':sorted(lead_marker(tenant,account,d['id'])[1] for d in deals),'task_facts':task_facts(tenant,account,tasks)}
    return {'data':data,'mac':_mac(key,data)}


def validate(key, receipt, tenant, actor, account, pipeline, lead_digest, deals, tasks,
             *, expected_total, expected_open, marker_exists):
    data=receipt.get('data')
    if not isinstance(data,dict) or not isinstance(receipt.get('mac'),str) or not hmac.compare_digest(
            _mac(key,data),receipt['mac']):
        raise ValueError('receipt_authentication_failed')
    scope=sha256(_encode([tenant,actor,account,pipeline])).hexdigest()
    if any(data.get(k)!=v for k,v in {'schema':1,'scope':scope,'lead_digest':lead_digest}.items()):
        raise ValueError('receipt_scope_changed')
    if data.get('lead_markers')!=sorted(lead_marker(tenant,account,d['id'])[1] for d in deals):
        raise ValueError('receipt_lead_scope_changed')
    facts=data.get('task_facts')
    if (not isinstance(facts,list) or len(facts)!=expected_total
            or any(not isinstance(f,list) or len(f)!=4 or type(f[2]) is not bool for f in facts)
            or sum(not f[2] for f in facts)!=expected_open):
        raise ValueError('receipt_task_count_changed')
    old={f[0]:f for f in facts}
    now={f[0]:f for f in task_facts(tenant,account,tasks)}
    if len(old)!=len(facts) or len(now)!=len(tasks) or any(old.get(k)!=f for k,f in now.items()):
        raise ValueError('receipt_task_scope_changed')
    missing=set(old)-set(now)
    if any(not old[k][2] for k in missing) or (missing and marker_exists(missing)!=missing):
        raise ValueError('receipt_overlap_unverified')
    return len(missing)
