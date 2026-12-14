#!/usr/bin/env python3
"""Install the verified direct callback without replacing any other address."""
import argparse
import asyncio
import os
from pathlib import Path
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tenant_moizvonki_crm import operator_secret,pilot
from tenant_moizvonki_media import provider_action
from tenant_moizvonki_provider import finish_subscription_plan, verify_callback, ExistingSubscriptionError

_PATH='/api/platform/integrations/moizvonki/direct-finish'
_ACTIONS={'call.start','call.answer','call.finish','sms.message'}


def verified_hooks(result):
    if not isinstance(result,dict) or any(
            k not in _ACTIONS or not isinstance(v,str) or not v.startswith(('https://','http://'))
            for k,v in result.items()):
        raise ValueError('unrecognized_hook_list')
    return result


async def run(origin, register=False, api=provider_action):
    if not re.fullmatch(r'https://[a-z0-9-]+(?:\.[a-z0-9-]+)+',origin):
        raise ValueError('invalid_public_origin')
    cfg=pilot()
    secret=operator_secret()
    if not cfg or not secret or not secret.get('proof'):
        raise ValueError('not_configured')
    proof=secret['proof']
    verify_callback(cfg.digest,proof)
    current=verified_hooks(await api(cfg,{'action':'webhook.list'}))
    callback=origin+_PATH+'?proof='+proof
    payload=finish_subscription_plan(current,callback)
    if payload is None:
        return 'already_registered'
    if not register:
        return 'available'
    if os.environ.get('BEINONE_MOIZVONKI_DIRECT')!='1':
        raise ValueError('receiver_disabled')
    await api(cfg,payload)
    actual=verified_hooks(await api(cfg,{'action':'webhook.list'}))
    if actual.get('call.finish')!=callback:
        raise ValueError('readback_mismatch')
    if {k:v for k,v in actual.items() if k!='call.finish'}!=current:
        raise ValueError('other_subscriptions_changed')
    return 'registration_verified'


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--origin',required=True)
    parser.add_argument('--register',action='store_true')
    args=parser.parse_args()
    try:
        print(asyncio.run(run(args.origin,args.register)))
    except ExistingSubscriptionError:
        print('existing_subscription_unchanged')
        raise SystemExit(2)
    except Exception:
        print('configuration_or_provider_check_failed')
        raise SystemExit(1)
