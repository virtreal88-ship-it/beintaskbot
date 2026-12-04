"""Convert official Graph message attachments into scoped, non-secret history entries."""
import hashlib
import re
from urllib.parse import urlsplit

MIB = 1024 * 1024
IMAGE_SIGNATURES = {'image/png': b'\x89PNG\r\n\x1a\n', 'image/jpeg': b'\xff\xd8\xff'}
FORMATS = {
    'image': set(IMAGE_SIGNATURES),
    'video': {'video/mp4','video/ogg','video/x-msvideo','video/quicktime','video/webm'},
    'audio': {'audio/aac','audio/mp4','audio/x-m4a','audio/wav','audio/x-wav'},
    'file': {'application/pdf'},
}


def approved_url(value):
    if not isinstance(value,str) or len(value)>16384 or any(ord(c)<33 for c in value):
        return ''
    try:
        url = urlsplit(value)
        host = (url.hostname or '').lower()
        if (url.scheme!='https' or url.username is not None or url.password is not None or
                url.port not in (None,443) or url.fragment or not url.path or
                not (host in ('lookaside.fbsbx.com','lookaside.facebook.com') or
                     host.endswith(('.cdninstagram.com','.fbcdn.net')))):
            return ''
    except ValueError:
        return ''
    return value


def attachment(record, position):
    if not isinstance(record,dict):
        return None
    mime = str(record.get('mime_type') or '').partition(';')[0].lower().strip()
    kind = next((kind for kind,types in FORMATS.items() if mime in types),None)
    raw_url = record.get('file_url')
    for candidate, field in (('image','image_data'),('video','video_data'),('audio','audio_data')):
        details = record.get(field)
        if isinstance(details,dict):
            kind = kind or candidate
            raw_url = details.get('url') or details.get('preview_url') or raw_url
            break
    if kind is None:
        kind = record.get('type') if record.get('type') in FORMATS else 'unsupported'
        # An official attachment can consist solely of file_url. This is a
        # downloadable file candidate; the CDN response must still prove PDF.
        if not mime and not record.get('type') and approved_url(record.get('file_url')):
            kind = 'file'
    payload = record.get('payload')
    if isinstance(payload,dict):
        raw_url = raw_url or payload.get('url')
    key = str(record.get('id') or f'position:{position}:{kind}')
    size = record.get('size')
    return (hashlib.sha256(key.encode()).hexdigest()[:32], kind, str(record.get('name') or '')[:255],
            size if type(size) is int and 0<size<=2**63-1 else None, approved_url(raw_url))


def provision(db):
    db.execute("""CREATE TABLE IF NOT EXISTS direct_attachments (
        thread TEXT NOT NULL,message TEXT NOT NULL, key TEXT NOT NULL, ordinal INTEGER NOT NULL,
        kind TEXT NOT NULL, name TEXT NOT NULL, size INTEGER, url TEXT NOT NULL,
        PRIMARY KEY(thread,message,key))""")
    db.execute("""CREATE TABLE IF NOT EXISTS direct_reply_to (
        thread TEXT NOT NULL,message TEXT NOT NULL, target TEXT NOT NULL, PRIMARY KEY(thread,message))""")


def save(db, thread, item):
    message = item['id']
    attachments = item.get('attachments')
    records = attachments.get('data') if isinstance(attachments,dict) else attachments
    if isinstance(records,list):
        db.execute("DELETE FROM direct_attachments WHERE thread=? AND message=?", (thread,message))
        for position, raw in enumerate(records):
            record = attachment(raw,position)
            if record:
                key, kind, name, size, url = record
                db.execute("""INSERT OR REPLACE INTO direct_attachments VALUES(?,?,?,?,?,?,?,?)""",
                           (thread,message,key,position,kind,name,size,url))
    if 'reply_to' in item:
        reply = item['reply_to']
        target = str(reply.get('mid') or reply.get('id') or '') if isinstance(reply,dict) else ''
        if target and len(target)<=1024:
            db.execute("INSERT OR REPLACE INTO direct_reply_to VALUES(?,?,?)", (thread,message,target))


def decorate(db, thread, messages):
    if not messages:
        return messages
    by_id = {item['id']:item for item in messages}
    placeholders = ','.join('?' for _ in by_id)
    args = (thread,*by_id)
    for row in db.execute(f"""SELECT message,key,kind,name,size,(url<>'') AS available
            FROM direct_attachments WHERE thread=? AND message IN ({placeholders}) ORDER BY message,ordinal""", args):
        entry = dict(row)
        message = by_id[entry.pop('message')]
        entry['available'] = bool(entry['available']) and entry['kind']!='unsupported'
        message.setdefault('attachments',[]).append(entry)
    for row in db.execute(f"""SELECT message,target FROM direct_reply_to WHERE thread=?
            AND message IN ({placeholders})""", args):
        by_id[row['message']]['reply_to'] = row['target']
    return messages

def media_limits(kind):
    return (8 if kind=='image' else 25) * MIB


def _downloaded_pdf(blob):
    if not re.match(rb'%PDF-(?:1\.[0-7]|2\.0)[\r\n]', blob):
        return False
    trailer = re.search(rb'(?:^|[\r\n])startxref\s+([0-9]{1,12})\s+%%EOF\s*\Z', blob[-4096:])
    if not trailer:
        return False
    offset = int(trailer[1])
    section = blob[offset:offset+8192]
    if re.match(rb'xref\s+[0-9]+\s+[0-9]+\s',section):
        return True
    # PDF 1.5+ can use an indirect cross-reference stream instead of a table.
    header, separator, _ = section.partition(b'stream')
    return bool(separator and re.match(rb'[0-9]+\s+[0-9]+\s+obj\s*<<',header)
                and re.search(rb'/Type\s*/XRef\b',header))


def verify_bytes(content, mime):
    kind = next((key for key,types in FORMATS.items() if mime in types),None)
    if not kind or not content or len(content)>media_limits(kind):
        raise ValueError('invalid_attachment')
    if mime in IMAGE_SIGNATURES:
        ok = content.startswith(IMAGE_SIGNATURES[mime])
    elif mime=='application/pdf':
        ok = content.startswith(b'%PDF-')
    elif mime in {'video/mp4','video/quicktime','audio/mp4','audio/x-m4a'}:
        ok = content[4:8]==b'ftyp' or (mime=='video/quicktime' and content[4:8] in {b'moov',b'mdat'})
    elif mime=='video/webm':
        ok = content.startswith(b'\x1aE\xdf\xa3')
    elif mime=='video/ogg':
        ok = content.startswith(b'OggS')
    elif mime=='audio/aac':
        ok = content.startswith(b'ADIF') or len(content)>=2 and content[0]==255 and content[1]&246==240
    else:
        ok = content.startswith(b'RIFF') and content[8:12]==(b'AVI ' if mime=='video/x-msvideo' else b'WAVE')
    if not ok:
        raise ValueError('invalid_attachment_type')
    return kind


async def fetch_cdn(url, kind):
    import aiohttp
    if not approved_url(url) or kind not in FORMATS:
        raise ValueError('attachment_unavailable')
    # Only Meta-owned HTTPS hostnames from the account API, no redirects, proxies,
    # authentication headers, decompression or client-supplied URLs.
    timeout = aiohttp.ClientTimeout(total=35,connect=8)
    cap = media_limits(kind)
    async with aiohttp.ClientSession(timeout=timeout,trust_env=False,auto_decompress=False) as session:
        async with session.get(url,allow_redirects=False,headers={'Accept-Encoding':'identity'}) as response:
            if response.status!=200 or response.headers.get('Content-Encoding','identity')!='identity':
                raise ValueError('attachment_unavailable')
            mime = response.content_type.lower()
            if mime not in FORMATS[kind] or response.content_length is not None and response.content_length>cap:
                raise ValueError('invalid_attachment_type')
            blob = bytearray()
            async for chunk in response.content.iter_chunked(65536):
                if len(blob)+len(chunk)>cap:
                    raise ValueError('invalid_attachment_size')
                blob.extend(chunk)
            if kind == 'image':
                # Meta can label PNG bytes as JPEG. The header has already been
                # restricted to supported images; serve the verified format.
                mime = next((image_type for image_type, signature in IMAGE_SIGNATURES.items()
                             if blob.startswith(signature)), None)
            if kind == 'file' and not _downloaded_pdf(blob):
                raise ValueError('invalid_attachment_type')
            verify_bytes(blob,mime)
            return bytes(blob),mime
