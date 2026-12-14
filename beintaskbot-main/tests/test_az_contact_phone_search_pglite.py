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
    db.execute("UPDATE saas_crm_native_contacts SET updated_at=now()-interval '1 day' WHERE id=%s::uuid", (ident,))
    db.commit()
    assert directory.directory(PROFILE,source='all',limit=1)['data'][0]['id'] != ident
    assert [row['id'] for row in directory.directory(PROFILE,source='all',search='stomER a',limit=1)['data']]==[ident]
    for term in FORMATS:
        assert [row['id'] for row in directory.directory(PROFILE,source='all',search=term,limit=1)['data']]==[ident]
        assert normalize(term)=='+994505054455'
        assert [str(r['id']) for r in contacts.list_contacts(A,term,actor_id=11)]==[ident]
        assert [str(r['id']) for r in directory.directory(PROFILE,source='native',search=term)['data']]==[ident]
        clause,params=_task_customer_search(term)
        rows=db.query(f"SELECT c.id::text FROM saas_crm_native_contacts c WHERE c.tenant_id=%s::uuid AND ({clause})",(A,*params))
        assert rows==[{'id':ident}]
    assert directory.directory(PROFILE,source='native',search='Customer A')['data'][0]['id']==ident
    with pytest.raises(TenantLinearError):
        normalize('2025550149')


def test_memberships_are_idempotent_and_keep_the_other_company(db, monkeypatch):
    monkeypatch.setattr(contacts, '_connect', lambda: db)
    contact, first, second, private = [str(uuid.uuid4()) for _ in range(4)]
    db.execute("INSERT INTO saas_crm_native_contacts(tenant_id,id,display_name) VALUES(%s,%s,'Buyer')", (A,contact))
    for tenant,key,name in [(A,first,'First'),(A,second,'Second'),(B,private,'Private')]:
        db.execute("INSERT INTO saas_crm_native_companies(tenant_id,id,name) VALUES(%s,%s,%s)", (tenant,key,name))
    db.commit()

    def change(company, unlink=False):
        return contacts.change_contact_company_membership(A, contact, company, unlink=unlink, actor_id=11)

    assert change(private) is None
    assert change(first)['company_id'] == first
    assert change(second)['company_id'] == first
    assert [row['id'] for row in change(second)['companies']] == [first,second]
    assert [row['id'] for row in change(first,True)['companies']] == [second]
    assert contacts.get_contact(A, contact, actor_id=11, section='main')['company_id'] == second
    assert db.query("SELECT count(*) AS total FROM saas_crm_native_companies WHERE id=%s", (first,))[0]['total'] == 1
