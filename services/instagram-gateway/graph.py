"""Bounded requests to the official Instagram API with Instagram Login."""
import http.client
import json
from urllib.parse import urlencode


class GraphError(Exception):
    def __init__(self, status, code, retry=0):
        self.status = status
        self.code = code
        self.retry = retry
        super().__init__('instagram_graph_error')

    @property
    def state(self):
        if self.code == 190 or self.status == 401:
            return 'login_required'
        if self.status == 429 or self.code in (4, 17, 32, 613, 80002):
            return 'restricted'
        if self.status == 403 or self.code in (10, 200):
            return 'permission_required'
        return 'unavailable'


class Graph:
    def __init__(self, token):
        self.token = token

    def request(self, path, params=None, payload=None):
        # Never follow a response URL or retry a POST with an ambiguous outcome.
        conn = http.client.HTTPSConnection('graph.instagram.com', timeout=12)
        query = '?' + urlencode(params) if params else ''
        headers = {'Authorization': 'Bearer ' + self.token, 'Content-Type': 'application/json'}
        try:
            conn.request('GET' if payload is None else 'POST', path + query,
                         body=None if payload is None else json.dumps(payload).encode(), headers=headers)
            response = conn.getresponse()
            raw = response.read(4_000_001)
            if len(raw) > 4_000_000:
                raise ValueError('response_too_large')
            try:
                data = json.loads(raw)
            except (ValueError, UnicodeError):
                raise GraphError(response.status, 0) from None
            if not isinstance(data, dict):
                raise ValueError('invalid_graph_payload')
            if response.status != 200 or 'error' in data:
                retry = response.getheader('Retry-After', '')
                raise GraphError(response.status, (data.get('error') or {}).get('code'),
                                 int(retry) if retry.isdecimal() and len(retry) <= 8 else 0)
            return data
        finally:
            conn.close()

    def identity(self):
        data = self.request('/v27.0/me', {'fields': 'id,user_id,username'})
        if isinstance(data.get('data'), list) and len(data['data']) == 1:
            data = data['data'][0]
        if not str(data.get('user_id', '')).isascii() or not str(data.get('user_id', '')).isdecimal() or not data.get('username'):
            raise ValueError('invalid_account')
        return data

    def conversations(self, cursor=None, probe=False):
        fields = 'id,updated_time,participants,messages.limit(20){id,created_time,from,to,message}'
        params = {'platform': 'instagram', 'fields': fields, 'limit': 1 if probe else 15}
        if cursor:
            params['after'] = cursor
        result = self.request('/v27.0/me/conversations', params)
        if not isinstance(result.get('data'), list):
            raise ValueError('invalid_conversations')
        paging = result.get('paging') or {}
        after = (paging.get('cursors') or {}).get('after') if paging.get('next') else None
        if paging.get('next') and not isinstance(after, str):
            raise ValueError('invalid_cursor')
        return result['data'], after

    def reply(self, recipient, text):
        result = self.request('/v27.0/me/messages', payload={'recipient': {'id': recipient}, 'message': {'text': text}})
        if not isinstance(result.get('message_id'), str) or not result['message_id'] or str(result.get('recipient_id')) != recipient:
            raise ValueError('unverified_receipt')
        return result['message_id']

    def refresh(self):
        result = self.request('/refresh_access_token', {'grant_type': 'ig_refresh_token', 'access_token': self.token})
        if not isinstance(result.get('access_token'), str) or not result['access_token']:
            raise ValueError('invalid_refresh')
        return result['access_token']
