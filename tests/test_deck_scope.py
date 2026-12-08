import json,time,tempfile,unittest
from pathlib import Path
from datetime import datetime,timezone
from agent_monitor import LocalMonitor
from usb_bridge import compact_snapshot

class ScopeTests(unittest.TestCase):
    def test_current_turn_never_reuses_previous_tool_and_keeps_subagent_identity(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);now=time.time();folder=root/'sessions'/datetime.fromtimestamp(now,timezone.utc).strftime('%Y/%m/%d');folder.mkdir(parents=True)
            def event(kind,payload,at):return json.dumps({'type':kind,'payload':payload,'timestamp':datetime.fromtimestamp(at,timezone.utc).isoformat()})+'\n'
            path=folder/'rollout-test.jsonl';path.write_text(event('session_meta',{'id':'child','cwd':'/tmp/deck','source':{'subagent':{'thread_spawn':{'parent_thread_id':'parent','agent_path':'/root/visual_review','agent_nickname':'Ramanujan'}}}},now-100)
                +event('event_msg',{'type':'task_started','turn_id':'old'},now-100)+event('response_item',{'type':'function_call','name':'exec_command','call_id':'old-op','arguments':'{"cmd":"npm test"}'},now-90)
                +event('event_msg',{'type':'task_complete','turn_id':'old'},now-80)+event('event_msg',{'type':'task_started','turn_id':'new'},now))
            monitor=LocalMonitor(root);session=monitor.poll()[0]
            self.assertEqual(session['timeline'],[]);self.assertEqual(session['parent_thread_id'],'app:parent');self.assertEqual(session['title'],'Visual review');self.assertEqual(session['agent_nickname'],'Ramanujan')
            with path.open('a') as f:f.write(event('response_item',{'type':'function_call','name':'exec_command','call_id':'new-op','arguments':'{"cmd":"npm test"}'},now+1))
            session=monitor.poll()[0];self.assertEqual(len(session['timeline']),1);self.assertEqual(session['timeline'][0]['turn_id'],'new');self.assertNotIn('arguments',json.dumps(session))

    def test_home_omits_unrelated_detail_but_preserves_hermes_and_job_summary(self):
        base={'connected':True,'sessions':[{'id':'h','provider':'hermes-remote','is_agent':True,'title':'Hermes job','timeline':[]},{'id':'c','provider':'chatgpt','is_agent':True,'timeline':[]}],
              'favorites':[],'counts':{},'machines':[],'notices':[],'stats':{},'device':{'view':'home'},
              'launchpad':{'apps':[{'id':'large'}],'shortcuts':[{'label':'private shortcut'}],'job':None},
              'hermes':{'connected':True,'observed_at':time.time(),'jobs':[{'id':'j'}],'actions':[{'target':'opaque'}],'sessions':[{'messages':'private'}]},
              'homelab':{'hosts':[{'id':'hermes-host'}],'containers':[{'id':'big'}]}}
        packet=compact_snapshot(base)
        self.assertEqual([s['id'] for s in packet['sessions']],['h']);self.assertNotIn('containers',packet['homelab']);self.assertNotIn('shortcuts',packet['launchpad']);self.assertNotIn('sessions',packet['hermes']);self.assertEqual(packet['hermes']['actions'],[])
        first=packet['hermes']['content_hash'];base['hermes']['observed_at']+=1;self.assertEqual(first,compact_snapshot(base)['hermes']['content_hash'])
        base['sessions'][0]['phase']='Running tests';self.assertNotEqual(first,compact_snapshot(base)['hermes']['content_hash'])
        base['device']['view']='agents';self.assertEqual(len(compact_snapshot(base)['sessions']),2)
        base['device']['selected_source']='hermes-remote';self.assertEqual([s['id'] for s in compact_snapshot(base)['sessions']],['h'])
        base['device']['view']='apps';self.assertTrue(compact_snapshot(base)['hermes']['actions'])

