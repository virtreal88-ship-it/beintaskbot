"""Native PostgreSQL -> HTTP -> shipped Chromium list benchmark, synthetic only.

Uses the disposable localhost fixture. The browser cannot reach production or
providers. Reported timings describe this controlled fixture, not mobile WAN UX.
"""
import inspect
import json
import os
from pathlib import Path
import subprocess
import threading
import time
from collections import defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs,urlsplit

from test_connect_channel_multiprocess import database
from test_tenant_support_inbox import db, A, CA, PROFILE, Cursor
from test_dialog_lifecycle_pglite import episodes
from test_whatsapp_list_first_page import queue, before
import tenant_operator_dialogs as dialogs


def test_first_paint_before_after(queue,monkeypatch):
    root=Path(__file__).resolve().parents[1]
    queue.execute("""INSERT INTO saas_connect_conversations
      (tenant_id,connect_channel_id,conversation_id,lead_id,contact_name,last_message_at)
      SELECT %s::uuid,%s::uuid,'benchmark-'||n,10000+n,'Benchmark customer '||n,
        '2026-12-06'::timestamptz+n*interval '1 minute' FROM generate_series(1,600) n""",(A,CA))
    queue.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,channel,direction,body,happened_at)
      SELECT gen_random_uuid(),%s::uuid,10000+n,'benchmark-'||n,%s,'incoming','Synthetic preview',
        '2026-12-06'::timestamptz+n*interval '1 minute' FROM generate_series(1,600) n""",(A,'connect:'+CA))
    queue.commit()
    execute=queue.execute
    sql=defaultdict(float);queries={};current_mode=['after']
    def measured(statement,params=()):
        caller=inspect.currentframe().f_back.f_back
        filename=Path(caller.f_code.co_filename).name
        name=caller.f_code.co_name
        phase=('revision' if 'message_revision' in filename else
            'enrichment' if 'list_snapshot' in filename else
            'unread' if name=='_unread_counts' else
            'acl' if any(part in filename for part in ('access','policy')) else 'sql')
        if 'AS identity_conflict' in statement:
            queries[(current_mode[0],'conflicts')]=(statement,params)
        if 'INSERT INTO saas_operator_dialog_reads' in statement:
            queries[(current_mode[0],'cursor_initialization')]=(statement,params)
        start=time.perf_counter()
        try:return execute(statement,params)
        finally:sql[phase]+=(time.perf_counter()-start)*1000
    monkeypatch.setattr(queue,'execute',measured)
    monkeypatch.setattr(queue,'cursor',lambda:Cursor(queue))
    group_time=[0.0]
    for name in ('_fold_group_routes','_fold_verified_splits'):
        original=getattr(dialogs,name)
        def timed(*args,_original=original,**kwargs):
            start=time.perf_counter()
            try:return _original(*args,**kwargs)
            finally:group_time[0]+=(time.perf_counter()-start)*1000
        monkeypatch.setattr(dialogs,name,timed)
    lock=threading.Lock();results=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_GET(self):
            query=parse_qs(urlsplit(self.path).query)
            mode=query['mode'][0];actor=int(query['actor'][0])
            assert actor in (11,33) and mode in ('before','after')
            with lock:
                current_mode[0]=mode
                sql.clear();group_time[0]=0
                start=time.perf_counter()
                options=dict(page_size=20,combine_history=True,include_message_revision=True,defer_busy_groups=True)
                profile={**PROFILE,'telegram_id':actor}
                result=before(monkeypatch,profile,**options) if mode=='before' else dialogs.listing(profile,**options)
                metrics={**sql,'grouping':group_time[0],'work':(time.perf_counter()-start)*1000}
                results.append({'mode':mode,'actor':actor,'metrics':metrics,'result':result})
                body=json.dumps({'success':True,'result':result,'fixture_metrics':metrics},default=str).encode()
            self.send_response(200);self.send_header('Content-Type','application/json')
            self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        # Same data/connection, alternating versions, actual local HTTP response.
        env={**os.environ,'DIALOG_BENCH_URL':f'http://127.0.0.1:{server.server_port}',
             'DIALOG_BENCH_TENANT':A}
        run=subprocess.run(['node','tests/test_whatsapp_list_first_paint_browser.cjs'],cwd=root,
                           env=env,text=True,capture_output=True,timeout=150)
        print(run.stdout)
        assert run.returncode==0,run.stderr+run.stdout
        for actor in (11,33):
            samples=[r for r in results if r['actor']==actor]
            assert {r['mode'] for r in samples}=={'before','after'}
            assert all(r['result']==samples[0]['result'] for r in samples), 'full payload parity, including nested groups/counts/revisions'
            assert all(len(r['result']['dialogs'])==20 for r in samples)
        # The performance invariant is real history scan loops, not a flaky
        # elapsed-time threshold on a shared CI runner.
        def scans(node):
            total=node.get('Actual Loops',0) if node.get('Relation Name')=='saas_crm_messages' else 0
            return total+sum(scans(child) for child in node.get('Plans',[]))
        loops={}
        for (mode,kind),(statement,params) in queries.items():
            plan=execute('EXPLAIN (ANALYZE, FORMAT JSON, TIMING OFF) '+statement,params)[0]['QUERY PLAN'][0]
            loops[(mode,kind)]=scans(plan['Plan'])
        for kind in ('conflicts','cursor_initialization'):
            assert loops[('after',kind)]<loops[('before',kind)],loops
        print('HISTORY_SCAN_LOOPS '+json.dumps({mode+':'+kind:value for (mode,kind),value in loops.items()}))
    finally:
        server.shutdown();server.server_close();thread.join(timeout=5)
