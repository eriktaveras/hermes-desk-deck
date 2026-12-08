import asyncio,contextlib,copy,io,json,sqlite3,tempfile,time,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock,Mock,patch
from hermes_bridge import Hermes,normalize_session
from tools.hermes_probe import collect,cron_execution_rows,job_metadata,live_lease,owner_live,perform,safe_run,session_rows

def metadata():
    job,actions=job_metadata({'id':'job1','profile':'default','name':'Daily summary','enabled':True,'paused':False,'next_run_at':time.time()+3600,'last_run_at':time.time()-3600,'last_status':'ok'})
    return {'connected':True,'observed_at':time.time(),'version':'0.23.6','jobs':[job],'actions':actions,
            'model':{'name':'test-model','provider':'local','context':120000},'sessions':[],
            'errors':[],'capabilities':{'cron':True,'stop':True,'approval':False}}

class HermesMetadataTests(unittest.TestCase):
    def test_desktop_turn_lease_checks_expiry_pid_namespace_and_identity(self):
        now=time.time()
        with tempfile.TemporaryDirectory() as directory:
            proc=Path(directory);p=proc/'42';(p/'ns').mkdir(parents=True)
            (p/'ns/pid').symlink_to('pid:[123]');(proc/'stat').write_text('btime '+str(int(now-60))+'\n')
            fields=['S']+['0']*19;fields[19]='100'
            (p/'stat').write_text('42 (hermes) '+' '.join(fields))
            row={'conversation_id':'one','holder':'pid=42:pidns=123:turn=one:platform=desktop','acquired_at':now-10,'expires_at':now+60}
            lease=live_lease(row,now,proc);self.assertTrue(lease['active']);self.assertEqual(lease['platform'],'desktop')
            self.assertIsNone(live_lease({**row,'expires_at':now-1},now,proc))
            self.assertIsNone(live_lease({**row,'holder':row['holder'].replace('pidns=123','pidns=456')},now,proc))
            fields[19]='9999999999';(p/'stat').write_text('42 (hermes) '+' '.join(fields))
            self.assertIsNone(live_lease(row,now,proc))
            fields[0]='Z';fields[19]='100';(p/'stat').write_text('42 (hermes) '+' '.join(fields))
            self.assertIsNone(live_lease(row,now,proc))

    def test_live_desktop_lease_is_active_without_fabricated_api_stop(self):
        now=time.time();row={'id':'one','profile':'default','source':'desktop','started_at':now-1000,
            'last_activity_at':now-5,'lease':{'active':True,'platform':'desktop','acquired_at':now-20,'expires_at':now+60,'turn_key':'turn1'}}
        normalized=normalize_session(row,now)
        self.assertEqual(normalized['state'],'working');self.assertEqual(normalized['phase'],'Active desktop turn')
        self.assertEqual(normalized['started_at'],now-20);self.assertIsNone(normalized['run_id'])
        prior={'id':'old-api','origin':'api','state':'completed','at':now-200,'started_at':now-400}
        current=normalize_session({**row,'run':prior},now)
        self.assertEqual(current['state'],'working');self.assertEqual(current['phase'],'Active desktop turn')
        self.assertIsNone(current['run_id']);self.assertEqual(current['timeline'][0]['label'],'Turn owner verified')
        context=SimpleNamespace(settings=SimpleNamespace(hermes_profiles=['default']))
        def request(method,path,**kwargs):return {'hermes':'ok'} if path=='/api/health' else [] if path=='/api/cron' else {}
        context.request=request
        with patch('tools.hermes_probe.session_rows',return_value=([row],{})),patch('tools.hermes_probe.cron_execution_rows',return_value=([],True,0)):
            data=collect(context)
        self.assertEqual(data['actions'],[])
        self.assertEqual(normalize_session(data['sessions'][0],now)['state'],'working')

    def test_cron_ledger_requires_live_owner_and_never_exposes_output_or_api_stop(self):
        now=time.time()
        with tempfile.TemporaryDirectory() as directory:
            home=Path(directory);(home/'cron').mkdir();db=sqlite3.connect(home/'cron/executions.db')
            db.execute('CREATE TABLE executions(id TEXT,job_id TEXT,pid INTEGER,process_started_at INTEGER,status TEXT,claimed_at REAL,started_at REAL,progress_at REAL,error TEXT,output TEXT)')
            db.execute("INSERT INTO executions VALUES('exec1','job1',42,100,'running',?,?,?,'PRIVATE ERROR','PRIVATE OUTPUT')",(now-20,now-15,now-2))
            db.execute("INSERT INTO executions VALUES('old','job1',99,50,'claimed',?,?,?,'PRIVATE','PRIVATE')",(now-30,None,None));db.commit();db.close()
            context=SimpleNamespace(settings=SimpleNamespace(hermes_profiles=['default'],profile_home=lambda p:home))
            jobs=[{'id':'job1','name':'Scheduled test','profile':'default'}]
            with patch('tools.hermes_probe.owner_live',side_effect=lambda pid,**kwargs:pid==42) as owner:
                sessions,verified,unknown=cron_execution_rows(context,jobs)
            self.assertTrue(verified);self.assertEqual(unknown,1);self.assertEqual(len(sessions),1)
            owner.assert_any_call(42,start_ticks=100)
            self.assertNotIn('PRIVATE',json.dumps(sessions))
            normalized=normalize_session(sessions[0],now)
            self.assertEqual(normalized['state'],'working');self.assertEqual(normalized['activity_source'],'cron');self.assertIsNone(normalized['run_id'])

    def test_no_admission_or_lease_is_unconfirmed_not_idle(self):
        s=normalize_session({'id':'old','profile':'default','started_at':time.time()-2000},time.time())
        self.assertEqual(s['state'],'unknown');self.assertEqual(s['phase'],'API activity unconfirmed')

    def test_private_run_content_is_not_retained(self):
        raw={'status':'waiting_for_approval','updated_at':time.time(),'model':'local',
             'output':'PRIVATE OUTPUT','reasoning':'PRIVATE REASONING','approval':{'command':'PRIVATE COMMAND'}}
        result=safe_run(raw,{'request_id':'run1','generation':3})
        self.assertNotIn('PRIVATE',json.dumps(result));self.assertTrue(result['needs_review'])
        self.assertEqual(result['state'],'waiting_for_approval')

    def test_settings_validation_errors_cannot_expose_credentials(self):
        from tools.hermes_probe import main
        output=io.StringIO()
        with patch('tools.hermes_probe.Context',side_effect=ValueError('PRIVATE SECRET VALUE')),contextlib.redirect_stdout(output):main()
        self.assertNotIn('PRIVATE',output.getvalue());self.assertFalse(json.loads(output.getvalue())['ok'])

    def test_current_run_state_and_elapsed_are_separate_from_session_history(self):
        now=time.time();row={'id':'session1','profile':'default','title':'Task','started_at':now-86400,
            'last_activity_at':now-100,'input_tokens':100,'output_tokens':10,
            'run':{'id':'run2','state':'running','at':now,'started_at':now-20,'generation':2}}
        result=normalize_session(row,now)
        self.assertEqual(result['provider'],'hermes-remote');self.assertEqual(result['state'],'working')
        self.assertEqual(result['started_at'],now-20);self.assertEqual(result['tokens'],110)
        self.assertEqual(result['usage_scope'],'session');self.assertIsNone(result['progress'])
        self.assertIsNone(result['context_percent']);self.assertEqual(result['capabilities'],['open_client'])
        result=normalize_session({**row,'run':{'id':'run2','state':'interrupted','at':now}},now)
        self.assertEqual(result['state'],'idle')
        result=normalize_session({**row,'run':None,'run_unconfirmed':True},now)
        self.assertEqual(result['state'],'unknown');self.assertEqual(result['timeline'],[])

    def test_sql_reads_only_whitelisted_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'state.db';db=sqlite3.connect(path)
            db.execute('CREATE TABLE sessions(id TEXT,title TEXT,source TEXT,model TEXT,billing_provider TEXT,parent_session_id TEXT,started_at REAL,ended_at REAL,end_reason TEXT,last_activity_at REAL,message_count INTEGER,tool_call_count INTEGER,input_tokens INTEGER,output_tokens INTEGER,cwd TEXT,hidden INTEGER,archived INTEGER,system_prompt TEXT)')
            db.execute('CREATE TABLE session_admissions(seq INTEGER,target_session_id TEXT,request_id TEXT,status TEXT,generation INTEGER,payload_json TEXT)')
            db.execute("INSERT INTO sessions(id,title,started_at,last_activity_at,hidden,archived,system_prompt) VALUES('one','Task',?,?,0,0,'PRIVATE PROMPT')",(time.time()-20,time.time()))
            db.execute("INSERT INTO session_admissions VALUES(1,'one','run1','started',2,'PRIVATE PAYLOAD')");db.commit();db.close()
            settings=SimpleNamespace(hermes_profiles=['default'],profile_key=lambda profile:'not-output',profile_home=lambda profile:Path(directory))
            rows,admissions=session_rows(SimpleNamespace(settings=settings))
            self.assertEqual(len(rows),1);self.assertEqual(admissions[('default','one')]['request_id'],'run1')
            self.assertNotIn('PRIVATE',json.dumps([rows,list(admissions.values())]))
            self.assertNotIn('system_prompt',rows[0]);self.assertNotIn('payload_json',list(admissions.values())[0])

    def test_job_controls_are_specific_to_current_state(self):
        job,actions=job_metadata({'id':'one','profile':'default','name':'Task','enabled':True})
        self.assertEqual([a['kind'] for a in actions],['cron_run','cron_pause'])
        self.assertTrue(all(len(a['target'])==20 and a['entity_id']==job['id'] for a in actions))
        _,paused=job_metadata({'id':'one','profile':'default','name':'Task','enabled':True,'paused':True})
        self.assertEqual([a['kind'] for a in paused],['cron_resume'])
        self.assertNotEqual(actions[0]['target'],paused[0]['target'])
        _,disabled=job_metadata({'id':'one','profile':'default','name':'Task','enabled':False})
        self.assertEqual(disabled,[])

    def test_remote_confirmation_revalidates_before_post_and_rejects_changes(self):
        data=metadata();context=Mock();action=data['actions'][0]['_remote']
        with patch('tools.hermes_probe.collect',return_value=data):
            result=perform(context,{'action':action})
        self.assertTrue(result['ok']);context.request.assert_called_once_with('POST','/api/cron/default/job1/run',timeout=10)
        context.reset_mock();changed=copy.deepcopy(action);changed['expected']='stale'
        with patch('tools.hermes_probe.collect',return_value=data):
            with self.assertRaisesRegex(ValueError,'State changed'):perform(context,{'action':changed})
        context.request.assert_not_called()

class HermesBridgeTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_metadata_refresh_and_failure_disable_controls(self):
        h=Hermes();data=metadata();h._request=AsyncMock(return_value={'ok':True,'data':data})
        await h.refresh();self.assertTrue(h.snapshot()['connected']);self.assertEqual(h.snapshot()['counts']['cron_total'],1)
        h._request.side_effect=RuntimeError('DO NOT LEAK PRIVATE ERROR')
        await h.refresh();snapshot=h.snapshot();self.assertFalse(snapshot['connected']);self.assertEqual(snapshot['actions'],[])
        self.assertNotIn('PRIVATE',json.dumps(snapshot));self.assertEqual(snapshot['jobs'][0]['actions'],[])

    async def test_prepare_is_read_only_and_confirm_is_single_use(self):
        h=Hermes();h.data=metadata();h._request=AsyncMock(return_value={'ok':True,'message':'Run requested'})
        target=h.snapshot()['actions'][0]['target'];prepared=h.prepare(target)
        h._request.assert_not_called();self.assertEqual(prepared['confirmation_kind'],'cron_run')
        self.assertEqual(await h.confirm(prepared['confirmation']),'Run requested')
        h._request.assert_awaited_once();self.assertTrue(h.wakeup.is_set())
        with self.assertRaisesRegex(ValueError,'expired'):await h.confirm(prepared['confirmation'])
        h._request.assert_awaited_once()

    async def test_expiry_disconnect_and_transport_uncertainty_never_auto_retry(self):
        h=Hermes();h.data=metadata();h._request=AsyncMock(side_effect=RuntimeError('network'))
        token=h.prepare(h.snapshot()['actions'][0]['target'])['confirmation'];h.challenges[token]['expires']=time.time()-1
        with self.assertRaisesRegex(ValueError,'expired'):await h.confirm(token)
        h._request.assert_not_called()
        token=h.prepare(h.snapshot()['actions'][0]['target'])['confirmation']
        with self.assertRaisesRegex(ValueError,'Check Hermes'):await h.confirm(token)
        with self.assertRaisesRegex(ValueError,'expired'):await h.confirm(token)
        h._request.assert_awaited_once()
        h.data['observed_at']=time.time()-31
        with self.assertRaisesRegex(ValueError,'Reconnect'):h.prepare('anything')

    async def test_job_paging_and_next_job_have_independent_scope(self):
        h=Hermes();h.data=metadata();h.data['jobs']=[];h.data['actions']=[]
        for i in range(14):
            job,actions=job_metadata({'id':str(i),'profile':'default','name':'Job '+str(i),'enabled':True,'next_run_at':time.time()+1000-i})
            h.data['jobs'].append(job);h.data['actions'].extend(actions)
        h.paginate('1');s=h.snapshot();self.assertEqual(len(s['jobs']),6);self.assertEqual(s['job_pages'],3)
        self.assertEqual(s['next_job']['name'],'Job 13');self.assertNotIn(s['next_job']['id'],[j['id'] for j in s['jobs']])
        self.assertTrue(all(a['entity_id'] in {j['id'] for j in s['jobs']} for a in s['actions']))
        h.paginate('2');self.assertEqual(len(h.snapshot()['jobs']),2)
        with self.assertRaises(ValueError):h.paginate('-1')

    async def test_open_is_client_only_not_fake_exact_focus(self):
        h=Hermes();h.data=metadata();h.data['sessions']=[{'id':'one','profile':'default'}]
        self.assertEqual(h.open_url('hermes:default:one'),'http://192.0.2.10:8152/')
        with self.assertRaises(ValueError):h.open_url('hermes:default:other')
