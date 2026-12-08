import json,tempfile,time,unittest,sqlite3
from pathlib import Path
from datetime import datetime,timezone
from unittest.mock import patch
from agent_monitor import LocalMonitor
from server import Companion,Store
from usb_bridge import compact_snapshot

class MonitorTests(unittest.TestCase):
    def test_actual_tool_events_completion_and_stale_work(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);now=time.time();day=datetime.fromtimestamp(now,timezone.utc).strftime('%Y/%m/%d')
            folder=root/'sessions'/day;folder.mkdir(parents=True);path=folder/'rollout-test.jsonl'
            def event(kind,payload,at=now):return {'type':kind,'payload':payload,'timestamp':datetime.fromtimestamp(at,timezone.utc).isoformat()}
            lines=[event('session_meta',{'id':'test-thread','cwd':'/tmp/deck'}),event('event_msg',{'type':'task_started','turn_id':'a'}),event('response_item',{'type':'function_call','name':'exec_command','call_id':'c','arguments':'{"cmd":"npm test"}'})]
            path.write_text(''.join(json.dumps(x)+'\n' for x in lines));m=LocalMonitor(root)
            a=m.poll()[0];self.assertEqual((a['state'],a['phase']),('working','Running tests'));self.assertIsNone(a['progress'])
            with patch('agent_monitor.time.time',return_value=now+181):
                a=m.poll()[0];self.assertEqual(a['state'],'unknown');self.assertEqual(a['phase'],'Activity not confirmed')
            with path.open('a') as f:f.write(json.dumps(event('event_msg',{'type':'task_complete','turn_id':'a'}))+'\n')
            a=m.poll()[0];self.assertEqual(a['state'],'done')
            self.assertNotIn('arguments',json.dumps(a))

    def test_compacted_rollouts_do_not_duplicate_threads(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);now=time.time();folder=root/'sessions'/datetime.fromtimestamp(now,timezone.utc).strftime('%Y/%m/%d');folder.mkdir(parents=True)
            def event(kind,payload,at):return json.dumps({'type':kind,'payload':payload,'timestamp':datetime.fromtimestamp(at,timezone.utc).isoformat()})+'\n'
            header=event('session_meta',{'id':'same-thread','cwd':'/tmp/deck'},now)
            (folder/'rollout-first.jsonl').write_text(header+event('event_msg',{'type':'task_started','turn_id':'a'},now))
            (folder/'rollout-second.jsonl').write_text(header+event('event_msg',{'type':'task_complete','turn_id':'a'},now+1))
            rows=LocalMonitor(root).poll();self.assertEqual(len(rows),1);self.assertEqual(rows[0]['state'],'done')

    def test_title_connections_close_on_success_and_schema_error(self):
        for valid_schema in [True, False]:
            with self.subTest(valid_schema=valid_schema), tempfile.TemporaryDirectory() as d:
                root=Path(d)
                db=sqlite3.connect(root/'state_5.sqlite')
                if valid_schema:db.execute('CREATE TABLE threads(id,name,title,archived,updated_at)')
                db.commit();db.close()
                opened=[];real_connect=sqlite3.connect
                def connect(*args,**kwargs):
                    conn=real_connect(*args,**kwargs);opened.append(conn);return conn
                monitor=LocalMonitor(root)
                try:
                    with patch('agent_monitor.sqlite3.connect',side_effect=connect):
                        for _ in range(6):monitor.last_titles=0;monitor.poll()
                    self.assertEqual(len(opened),6)
                    for conn in opened:
                        with self.assertRaises(sqlite3.ProgrammingError):conn.execute('SELECT 1')
                finally:
                    for conn in opened:conn.close()

    def test_detailed_herdr_metadata_does_not_survive_a_different_turn(self):
        with tempfile.TemporaryDirectory() as d:
            store=Store(Path(d));c=Companion(store)
            c.event_metadata({'address':'t12','turn':1,'status':{'app':'hermes','state':'working','msg':'Searching docs','progress':35}})
            c.ingest({'terminals':[{'address':'t12','turn':1,'agent':'hermes','status':'working'}]})
            a=c.snapshot()['sessions'][0];self.assertEqual(a['phase'],'Searching docs');self.assertEqual(a['progress'],35)
            c.ingest({'terminals':[{'address':'t12','turn':2,'agent':'hermes','status':'working'}]})
            a=c.snapshot()['sessions'][0];self.assertEqual(a['phase'],'Working');self.assertIsNone(a['progress']);store.db.close()

    def test_snapshot_merges_sources_without_mutating_cached_sessions(self):
        with tempfile.TemporaryDirectory() as d:
            store=Store(Path(d));c=Companion(store)
            c.ingest({'terminals':[{'address':'t12','agent':'hermes','status':'working'}]})
            c.local_agents=[{'id':'app:1','provider':'chatgpt','is_agent':True,'state':'working','title':'Local','last_activity':time.time()}];c.local_last_update=time.time()
            for _ in range(5):
                snapshot=c.snapshot();self.assertEqual(len(snapshot['sessions']),2);self.assertEqual(snapshot['counts']['working'],2)
            self.assertEqual(len(c.agents),1);store.db.close()

    def test_rich_utf8_packet_remains_within_device_limit(self):
        a={'id':'test','name':'ChatGPT','agent':'codex','state':'working','is_agent':True,'title':'界'*110,'phase':'界'*100,'where':'界'*150,'cwd':'界'*160,'timeline':[{'label':'界'*70,'state':'working','at':0}]*3}
        s={'connected':True,'sessions':[{**a,'id':str(i)} for i in range(60)],'favorites':[],'counts':{'total':60},'machines':[],'notices':[],'stats':{}}
        packet=compact_snapshot(s);self.assertLess(len(json.dumps(packet,ensure_ascii=False).encode()),32768);self.assertGreater(len(packet['sessions']),0)
