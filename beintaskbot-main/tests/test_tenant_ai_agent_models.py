from unittest.mock import Mock

from cryptography.fernet import Fernet

import tenant_ai_agent_models as catalog


def test_catalog_filters_and_caches_per_company_and_credential(monkeypatch):
    cipher = Fernet(Fernet.generate_key())
    monkeypatch.setattr(catalog, '_fernet', lambda: cipher)
    models = Mock(return_value=['gpt-4o','gpt-4o-mini','gpt-6.2-astra','gpt-6.1-terra',
                                'gpt-6.2-sol','gpt-6-luna','gpt-5.9','gpt-6-cyber'])
    monkeypatch.setattr(catalog, 'list_models', models)
    key = cipher.encrypt(b'{"tenant_id":"first","provider":"chat_ai","api_key":"synthetic"}')
    integration = {'secrets':key,'metadata':{'enabled':True,'consent':True}}
    assert {row['id'] for row in catalog.company_catalog('first', integration)} == {
        'gpt-6.2-astra','gpt-6.1-terra','gpt-6.2-sol','gpt-6-luna','gpt-5.9'}
    assert catalog.company_catalog('first', integration)[0]['label'] == 'GPT-6.2 Astra'
    assert catalog.validate_cached('first', integration, 'gpt-6.2-astra')
    assert not catalog.validate_cached('second', integration, 'gpt-6.2-astra')
    assert not catalog.company_catalog('second', integration)
    assert not catalog.company_catalog('first', {**integration,'metadata':{'enabled':True}})
    models.assert_called_once_with('synthetic')
