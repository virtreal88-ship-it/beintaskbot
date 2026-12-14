"""No provider audio access until a currently authorized user requests it."""
import asyncio
from collections import OrderedDict
from hashlib import sha256
from ipaddress import ip_address
import json
import os
import socket
from time import monotonic

import aiohttp
from aiohttp.abc import AbstractResolver

from tenant_moizvonki_provider import recording_lookup_plan, select_recording_url

_AUDIO_TYPES = {'audio/mpeg', 'audio/mp3', 'audio/ogg', 'audio/wav', 'audio/x-wav',
                'audio/mp4', 'audio/aac', 'audio/webm', 'audio/amr', 'audio/3gpp', 'audio/flac'}
_FILE_LIMIT = 8 * 1024 * 1024
_CACHE_LIMIT = 24 * 1024 * 1024


class MediaUnavailable(Exception):
    pass


class PublicResolver(AbstractResolver):
    async def resolve(self, host, port=443, family=socket.AF_UNSPEC):
        rows = await asyncio.get_running_loop().getaddrinfo(host, port, family=family,
                                                           type=socket.SOCK_STREAM)
        answers = []
        for af, _, proto, _, address in rows:
            ip = ip_address(address[0])
            if not ip.is_global or ip.is_multicast or ip.is_reserved:
                raise MediaUnavailable()
            answers.append({'hostname': host, 'host':str(ip), 'port':port, 'family':af,
                            'proto':proto, 'flags':socket.AI_NUMERICHOST})
        return answers

    async def close(self):
        pass


async def _read(response, limit):
    if (response.headers.get('Content-Encoding','identity') != 'identity'
            or (response.content_length is not None and response.content_length > limit)):
        raise MediaUnavailable()
    data = bytearray()
    async for part in response.content.iter_chunked(65536):
        data.extend(part)
        if len(data) > limit:
            raise MediaUnavailable()
    return bytes(data)


async def provider_action(cfg, payload):
    from tenant_moizvonki_crm import operator_secret
    secret=operator_secret()
    if secret is None:
        raise MediaUnavailable()
    key=secret.get('api_key') or os.environ.get('BEINONE_MOIZVONKI_API_KEY')
    if not key:
        raise MediaUnavailable()
    connector = aiohttp.TCPConnector(resolver=PublicResolver(), use_dns_cache=False)
    async with aiohttp.ClientSession(connector=connector,auto_decompress=False,trust_env=False,
            cookie_jar=aiohttp.DummyCookieJar(),timeout=aiohttp.ClientTimeout(total=8,connect=3)) as client:
        async with client.post(cfg.api_url,headers={'Accept-Encoding':'identity'},allow_redirects=False,
                              json={'user_name':cfg.username,'api_key':key,**payload}) as response:
            if response.status != 200:
                raise MediaUnavailable()
            result=json.loads(await _read(response,128*1024))
            if result==[] and payload.get('action') in {'webhook.list','webhook.subscribe'}:
                return {}
            if not isinstance(result,dict) or result.get('error') or result.get('success') is False:
                raise MediaUnavailable()
            return result


async def fetch_recording(cfg, external_id):
    if not cfg.hosts:
        raise MediaUnavailable()
    provider_row=await provider_action(cfg,recording_lookup_plan(external_id))
    headers={'Accept-Encoding':'identity'}
    connector = aiohttp.TCPConnector(resolver=PublicResolver(), use_dns_cache=False)
    async with aiohttp.ClientSession(connector=connector, auto_decompress=False, trust_env=False,
           cookie_jar=aiohttp.DummyCookieJar(), timeout=aiohttp.ClientTimeout(total=12,connect=3)) as client:
        url = select_recording_url(provider_row, external_id, allowed_hostnames=cfg.hosts)
        if not url:
            return None
        async with client.get(url, headers=headers, allow_redirects=False) as response:
            if response.status in (404,410):
                return None
            mime = response.content_type
            if response.status != 200 or mime not in _AUDIO_TYPES:
                raise MediaUnavailable()
            data = await _read(response,_FILE_LIMIT)
            if not data:
                raise MediaUnavailable()
        return mime,data


class RecordingCache:
    def __init__(self, fetch=fetch_recording):
        self.fetch = fetch
        self.items = OrderedDict()
        self.bytes = 0
        self.locks = [asyncio.Lock() for _ in range(16)]
        self.downloads = asyncio.Semaphore(3)

    async def get(self, cfg, external_id):
        key = cfg,external_id
        async with self.locks[hash(key)%len(self.locks)]:
            item = self.items.pop(key,None)
            if item is not None:
                if item[0] > monotonic():
                    self.items[key]=item
                    return item[1:]
                self.bytes-=len(item[2])
            async with self.downloads:
                result = await self.fetch(cfg,external_id)
            if result is None:
                return None
            mime,data = result
            while self.items and self.bytes+len(data)>_CACHE_LIMIT:
                self.bytes-=len(self.items.popitem(last=False)[1][2])
            item = (monotonic()+900,mime,data,'"' + sha256(data).hexdigest() + '"')
            self.items[key] = item
            self.bytes+=len(data)
            return item[1:]
