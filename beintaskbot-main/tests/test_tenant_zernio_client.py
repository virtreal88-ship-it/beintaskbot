"""Synthetic Zernio transport contracts; no external network is accessed."""
import json
import hmac
from hashlib import sha256
import unittest

import tenant_zernio_client as z

SECRET = b"s" * 32
ACCOUNT = "account-123"
STAMP = "2026-12-05T12:00:01.234Z"


def message(kind="message.received"):
    return {"id":"event-1", "event":kind, "timestamp":STAMP,
        "account":{"accountId":ACCOUNT,"platform":"tiktok"},
        "conversation":{"id":"opaque:thread","participantId":"native-user"},
        "message":{"id":"z-id","conversationId":"opaque:thread","platformMessageId":"native-id",
          "platform":"tiktok","direction":"incoming" if kind=="message.received" else "outgoing",
          "sentAt":STAMP,"text":"synthetic customer text", "attachments":[], "sender":{"id":"native-user"}}}


def read(event, **overrides):
    raw=json.dumps(event,ensure_ascii=False).encode()
    args={"secret":SECRET,"signature":hmac.new(SECRET,raw,sha256).hexdigest(),
          "header_id":event["id"],"header_event":event["event"],"account_id":ACCOUNT}
    args.update(overrides)
    return z.verify_webhook(raw,**args)


class Protocol(unittest.TestCase):
    def test_raw_signature_account_direction_and_bound_route(self):
        event=message()
        incoming=read(event)
        self.assertEqual(incoming.item.platform_message_id,"native-id")
        self.assertEqual(incoming.item.participant_id,"native-user")
        self.assertNotIn("synthetic customer text",repr(incoming))
        for invalid in ({"signature":"0"*64},{"account_id":"foreign"},{"header_id":"other"},{"header_event":"message.sent"}):
            with self.subTest(invalid=invalid),self.assertRaises(z.ProtocolError):
                read(event,**invalid)
        event["conversation"]["id"]="another"
        with self.assertRaises(z.ProtocolError):
            read(event)

    def test_no_unsupported_delivery_receipt_or_assumed_staff(self):
        evt=message("message.sent")
        evt["message"]["sender"]["id"]=ACCOUNT
        self.assertIsNone(read(evt).item.sent_via)
        evt["message"]["sentVia"]="api"
        self.assertEqual(read(evt).item.sent_via,"api")
        evt["event"]="message.delivered"
        with self.assertRaises(z.ProtocolError):
            read(evt)

    def test_sparse_tiktok_comments_and_test_samples(self):
        event={"id":"event-c","event":"comment.received","timestamp":STAMP,
            "account":{"id":ACCOUNT,"platform":"tiktok"},
            "comment":{"id":"778","platformPostId":"123","postId":None,"platform":"tiktok",
                       "author":{"id":"44"},"text":"synthetic","createdAt":STAMP,"isReply":False,"parentCommentId":None},
            "post":{"id":None,"platformPostId":"123"}}
        item=read(event).item
        self.assertEqual((item.post_id,item.comment_id,item.author_id),("123","778","44"))
        self.assertIsNone(item.own)
        event["comment"]["author"]["isOwnAccount"]=True
        self.assertIs(read(event).item.own,True)
        event["post"]["platformPostId"]="wrong"
        with self.assertRaises(z.ProtocolError):
            read(event)
        self.assertIsNone(read({**event,"test":True}).item)

    def test_unsupported_attachment_not_labeled_voice(self):
        event=message()
        event["message"]["attachments"]=[{"type":"unsupported_type","url":"https://example.invalid/backing"}]
        self.assertEqual(read(event).item.attachments[0].kind,"unsupported")

    def test_duplicate_keys_rejected_after_signature(self):
        raw=b'{"id":"event-1","id":"other"}'
        signature=hmac.new(SECRET,raw,sha256).hexdigest()
        with self.assertRaises(z.ProtocolError):
            z.verify_webhook(raw,secret=SECRET,signature=signature,header_id="other",header_event="message.received",account_id=ACCOUNT)


class Response:
    def __init__(self,status=200,body=b"{}",headers=None):
        self.status,self.body,self.headers,self.content=status,body,headers or {},self

    async def __aenter__(self):
        return self

    async def __aexit__(self,*args):
        return False

    async def iter_chunked(self,size):
        for part in range(0,len(self.body),size):
            yield self.body[part:part+size]


class Session:
    def __init__(self,result=None):
        self.calls=[]
        self.result=result or Response()

    def request(self,*args,**kwargs):
        self.calls.append((args,kwargs))
        if isinstance(self.result,Exception):
            raise self.result
        return self.result


class Transport(unittest.IsolatedAsyncioTestCase):
    async def test_exact_route_no_redirect_and_stable_idempotency(self):
        s=Session()
        client=z.ZernioClient(s,"fixture-secret-12345",ACCOUNT)
        await client.list_messages("opaque:thread",cursor="opaque==+/")
        await client.send_message("opaque:thread",key="internal-request-1",text="synthetic")
        method,kwargs=s.calls[-1]
        self.assertEqual(method,("POST","https://zernio.com/api/v1/inbox/conversations/opaque%3Athread/messages"))
        self.assertFalse(kwargs["allow_redirects"])
        self.assertEqual(kwargs["headers"]["Idempotency-Key"],"internal-request-1")
        self.assertEqual(kwargs["json"],{"accountId":ACCOUNT,"message":"synthetic"})
        self.assertEqual(s.calls[0][1]["params"]["cursor"],"opaque==+/")
        with self.assertRaises(z.ProtocolError):
            await client.send_message("../elsewhere",key="1",text="synthetic")
        with self.assertRaises(z.ProtocolError):
            await client.send_message("dialog",key="1",text="synthetic",image=b"\xff\xd8\xff")
        with self.assertRaises(z.ProtocolError):
            await client.comment_action("123","90","delete")
        self.assertEqual(len(s.calls),2)

    async def test_uncertain_writes_are_not_retried(self):
        for response in (TimeoutError(),Response(503,b'{"code":"busy"}'),Response(200,b"invalid")):
            s=Session(response)
            client=z.ZernioClient(s,"fixture-secret-12345",ACCOUNT)
            with self.subTest(response=response),self.assertRaises(z.APIError) as error:
                await client.reply_comment("123","90",text="synthetic",key="req")
            self.assertTrue(error.exception.uncertain)
            self.assertEqual(len(s.calls),1)
