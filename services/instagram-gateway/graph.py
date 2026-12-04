"""Bounded requests to the official Instagram API with Instagram Login."""
import http.client
import json
import secrets
from urllib.parse import quote,urlencode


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
    message_fields='id,created_time,from,to,message,attachments,reply_to'
    def __init__(self, token):
        self.token = token

    def request(self, path, params=None, payload=None, *, encoded=None, content_type='application/json',method=None):
        # Never follow a response URL or retry a POST with an ambiguous outcome.
        conn = http.client.HTTPSConnection('graph.instagram.com', timeout=12)
        query = '?' + urlencode(params) if params else ''
        headers = {'Authorization': 'Bearer ' + self.token, 'Content-Type': content_type}
        try:
            body = encoded if encoded is not None else None if payload is None else json.dumps(payload).encode()
            conn.request(method or ('GET' if body is None else 'POST'), path + query, body=body, headers=headers)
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
        fields = 'id,updated_time,participants,messages.limit(20){'+self.message_fields+'}'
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

    def for_peer(self,peer):
        result=self.request('/v27.0/me/conversations',{'platform':'instagram','user_id':peer,
            'fields':'id,updated_time,participants','limit':2})
        rows=result.get('data')
        if not isinstance(rows,list) or len(rows)!=1 or (result.get('paging') or {}).get('next'):return None
        return rows[0]

    def earlier(self,thread,after):
        return self.request('/v27.0/'+quote(thread,safe='')+'/messages',
                            {'fields':self.message_fields,'limit':20,'after':after})

    def upload(self, account, kind, mime, blob):
        boundary = 'crm-' + secrets.token_hex(20)
        description = json.dumps({'attachment':{'type':kind,'payload':{'is_reusable':True}}})
        parts = ['--'+boundary, 'Content-Disposition: form-data; name="message"', '', description,
                 '--'+boundary, 'Content-Disposition: form-data; name="platform"', '', 'instagram',
                 '--'+boundary, 'Content-Disposition: form-data; name="filedata"; filename="attachment"',
                 'Content-Type: '+mime, '', '']
        encoded = b'\r\n'.join(part.encode() for part in parts) + blob + ('\r\n--'+boundary+'--\r\n').encode()
        result = self.request('/v27.0/'+account+'/message_attachments', encoded=encoded,
                              content_type='multipart/form-data; boundary='+boundary)
        attachment_id = str(result.get('attachment_id') or '')
        if not attachment_id.isascii() or not attachment_id.isdecimal():
            raise ValueError('unverified_attachment')
        return attachment_id

    def send_message(self, recipient, message, reply_to=None):
        payload = {'recipient': {'id': recipient}, 'message': message}
        if reply_to:
            payload['reply_to'] = {'mid':reply_to}
        result = self.request('/v27.0/me/messages', payload=payload)
        if not isinstance(result.get('message_id'), str) or not result['message_id'] or str(result.get('recipient_id')) != recipient:
            raise ValueError('unverified_receipt')
        return result['message_id']

    def reply(self, recipient, text, reply_to=None):
        return self.send_message(recipient, {'text':text}, reply_to)

    def sender_action(self, recipient, action, message=None, reaction=None):
        payload = {'recipient':{'id':recipient}, 'sender_action':action}
        if action in ('react','unreact'):
            payload['payload'] = {'message_id':message}
            if action=='react':
                payload['payload']['reaction'] = reaction
        result = self.request('/v27.0/me/messages', payload=payload)
        if not (str(result.get('recipient_id') or '')==recipient or result.get('success') is True):
            raise ValueError('unverified_receipt')

    def refresh(self):
        result = self.request('/refresh_access_token', {'grant_type': 'ig_refresh_token', 'access_token': self.token})
        if not isinstance(result.get('access_token'), str) or not result['access_token']:
            raise ValueError('invalid_refresh')
        return result['access_token']
