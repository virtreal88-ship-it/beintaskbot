"""Phone-format regression for current tenant contact search and task picker."""
import uuid
import pytest
import tenant_crm_native_contacts as contacts
import tenant_crm_contact_listing as directory
from tenant_crm_native_tasks import _task_customer_search
from tenant_external_dialog_phone import normalize
from tenant_linear_policy import TenantLinearError
from test_tenant_support_inbox import A, B, PROFILE, db, database

FORMATS=('+994 50 505 44 55', '994505054455', '505054455', '050 505 44 55')


def test_exact_az_variants_and_spaces_find_only_the_same_contact(db,monkeypatch):
    monkeypatch.setattr(contacts,'_connect',lambda:db)
    monkeypatch.setattr(directory,'_connect',lambda:db)
    ident, other, private=[str(uuid.uuid4()) for _ in range(3)]
    for tenant,key,name,phone in [
        (A,ident,'Customer A','050 (505) 44-55'),
        (A,other,'Customer B','+1 505 054 4550'),
        (B,private,'Private','+994505054455')
    ]:
        db.execute("INSERT INTO saas_crm_native_contacts(tenant_id,id,display_name,phone) VALUES(%s::uuid,%s::uuid,%s,%s)",(tenant,key,name,phone))
    db.commit()
    for term in FORMATS:
        assert normalize(term)=='+994505054455'
        assert [str(r['id']) for r in contacts.list_contacts(A,term,actor_id=11)]==[ident]
        assert [str(r['id']) for r in directory.directory(PROFILE,source='native',search=term)['data']]==[ident]
        clause,params=_task_customer_search(term)
        rows=db.query(f"SELECT c.id::text FROM saas_crm_native_contacts c WHERE c.tenant_id=%s::uuid AND ({clause})",(A,*params))
        assert rows==[{'id':ident}]
    assert directory.directory(PROFILE,source='native',search='Customer A')['data'][0]['id']==ident
    with pytest.raises(TenantLinearError):
        normalize('2025550149')
