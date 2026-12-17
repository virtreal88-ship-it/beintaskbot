"""Existing sealed sender shape and no-redirection production transport; mock all I/O."""
import json
from uuid import uuid4

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
import requests

import tenant_mobile_a01_push_binding as binding
import tenant_mobile_a01_push_runtime as runtime
from tenant_mobile_a01_push_notices import provider_payload


def test_worker_uses_existing_sealed_fcm_contract_without_leaking_tokens_or_enabling_by_default(monkeypatch):
    monkeypatch.setenv('BEINONE_A01_LOGIN_ENABLED','true')
    monkeypatch.setenv('BEINONE_A01_LOGIN_GENERATION',str(uuid4()))
    monkeypatch.setenv('TENANT_ENCRYPTION_KEY',Fernet.generate_key().decode('ascii'))
    monkeypatch.delenv(binding.ENABLED_ENV,raising=False)
    monkeypatch.delenv(binding.KEY_ENV,raising=False)
    monkeypatch.delenv(runtime.FILE_KEY,raising=False)
    monkeypatch.setenv(runtime.PROJECT_KEY,runtime.PROJECT)
    pair=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    pem=pair.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption())
    packet={'type':'service_account','project_id':runtime.PROJECT,'private_key':pem.decode(),
            'client_email':'fixture@'+runtime.PROJECT+'.iam.gserviceaccount.com','token_uri':runtime.TOKEN_URI}
    monkeypatch.setenv(runtime.JSON_KEY,json.dumps(packet))
    assert not runtime.usable()
    monkeypatch.setenv(binding.ENABLED_ENV,'true')
    assert runtime.usable()
    old=binding.settings()
    from base64 import urlsafe_b64decode
    from os import environ
    assert old.key!=urlsafe_b64decode(environ['TENANT_ENCRYPTION_KEY'])
    assert binding.settings().key==old.key
    monkeypatch.setenv('TENANT_ENCRYPTION_KEY',Fernet.generate_key().decode('ascii'))
    assert binding.settings().key!=old.key
    monkeypatch.setenv(runtime.JSON_KEY,json.dumps({**packet,'token_uri':'https://wrong.invalid/token'}))
    assert not runtime.usable()
    monkeypatch.setenv(runtime.JSON_KEY,json.dumps(packet))
    calls=[]
    class Reply:
        def __init__(self,status,body):
            self.status_code=status
            self.content=json.dumps(body).encode()
            self.headers={'Content-Type':'application/json'}
            self.body=body
        def __enter__(self):return self
        def __exit__(self,*_):return False
        def json(self):return self.body
    result=[Reply(200,{'name':'synthetic-provider-receipt'}),
            Reply(404,{'error':{'details':[{'@type':'type.googleapis.com/google.firebase.fcm.v1.FcmError',
                                              'errorCode':'UNREGISTERED'}]}}),
            Reply(302,{'redirect':'https://wrong.invalid'})]
    class Session:
        trust_env=True
        def __enter__(self):return self
        def __exit__(self,*_):return False
        def close(self):pass
        def request(self,method,url,**opts):
            assert self.trust_env is False and opts['allow_redirects'] is False
            assert (method,url)==('POST',runtime.TOKEN_URI)
            calls.append('token')
            return Reply(200,{'access_token':'synthetic-token','expires_in':3600,'token_type':'Bearer'})
        def post(self,url,**opts):
            assert self.trust_env is False and opts['allow_redirects'] is False and opts['timeout']==(3,5)
            assert url=='https://fcm.googleapis.com/v1/projects/'+runtime.PROJECT+'/messages:send'
            assert opts['headers']['Authorization']=='Bearer synthetic-token'
            message=opts['json']['message']
            assert set(message)=={'token','data','android'}
            assert set(message['data'])=={'notice','native_preview'}
            assert message['token']=='synthetic-installation'
            calls.append('send')
            return result.pop(0)
    monkeypatch.setattr(requests,'Session',Session)
    transport=runtime.FcmTransport(runtime.provider_config())
    assert calls==[]
    payload=provider_payload('Y'*32)
    assert transport('synthetic-installation',payload)=='accepted'
    assert transport('synthetic-installation',payload)=='unregistered'
    assert transport('synthetic-installation',payload)=='unknown'
    assert calls==['token','send','send','send']
