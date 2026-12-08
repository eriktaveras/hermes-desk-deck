"""Companion integration only; all Hermes controls and app launches are mocked."""
import asyncio,json,tempfile,time,unittest
from pathlib import Path
from unittest.mock import AsyncMock,patch
from fastapi.testclient import TestClient
from server import Action,Companion,Store,create_app

class FakeHermes:
    def __init__(self):
        self.wakeup=asyncio.Event();self.challenges={};self.rows=[];self.connected=False
        self.observed_at=0;self.refresh=AsyncMock();self.confirm=AsyncMock(return_value='Request accepted')
        self.paginate_calls=[]
    def snapshot(self):return {'connected':self.connected,'observed_at':self.observed_at,'error':None,'sessions':self.rows,'jobs':[],'actions':[],'counts':{},'model':None}
    def sessions(self):return list(self.rows)
    def open_url(self,target=None):
        if target and not any(a['id']==target for a in self.rows):raise ValueError('Unknown session')
        return 'http://192.0.2.10:8152/'
    def paginate(self,target):self.paginate_calls.append(target)
    def prepare(self,target):
        if target!='known-control':raise ValueError('Unknown control')
        self.challenges['secret-confirm-token']={'title':'Run nightly check','kind':'cron_run'}
        return {'confirmation':'secret-confirm-token','title':'Run nightly check','description':'Run the existing Hermes host job','host':'Hermes host'}

def session(identifier='hermes:main:session-a',state='working',provider='hermes-remote'):
    return {'id':identifier,'provider':provider,'agent':'hermes' if provider=='hermes-remote' else 'codex','is_agent':True,'state':state,'state_label':state,
            'turn':1,'title':'Public task title','name':'Hermes' if provider=='hermes-remote' else 'ChatGPT','machine':'hermes-host' if provider=='hermes-remote' else 'Mac',
            'last_activity':time.time(),'capabilities':['open_client'] if provider=='hermes-remote' else ['focus'],'message':'private-status-body'}

class HermesIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.store=Store(Path(self.tmp.name));self.fake=FakeHermes()
        with patch('server.Hermes',return_value=self.fake):self.c=Companion(self.store)
    async def asyncTearDown(self):
        await self.c.launchpad.close();self.store.db.close();self.tmp.cleanup()

    async def test_independent_source_freshness_and_stable_merge(self):
        self.c.connected=False;self.c.last_error='Herdr unavailable';self.fake.connected=True;self.fake.observed_at=time.time();self.fake.rows=[session()]
        self.c.local_agents=[session('app:local','done','chatgpt')];self.c.local_last_update=time.time()-20
        for _ in range(3):
            s=self.c.snapshot();self.assertTrue(s['connected']);self.assertIsNone(s['error']);self.assertTrue(s['sources']['hermes']);self.assertFalse(s['sources']['chatgpt'])
            self.assertEqual(len(s['sessions']),2);self.assertEqual(next(a for a in s['sessions'] if a['provider']=='chatgpt')['state'],'disconnected')
            self.assertEqual(s['hermes']['source_label'],'Hermes · Hermes host')
        self.assertEqual(len(self.fake.rows),1);self.assertEqual(len(self.c.local_agents),1)
        self.fake.connected=False;s=self.c.snapshot();self.assertFalse(s['connected']);self.assertEqual(s['sessions'][0]['capabilities'],[])

    async def test_hermes_poll_does_not_wait_for_slow_herdr_refresh(self):
        entered=asyncio.Event();release=asyncio.Event();observed=asyncio.Event()
        async def slow(*args,**kwargs):entered.set();await release.wait();return '{"terminals":[]}'
        async def hermes_refresh():self.fake.connected=True;self.fake.observed_at=time.time();observed.set()
        self.fake.refresh.side_effect=hermes_refresh
        with patch('server.run',side_effect=slow),patch.object(self.c.local_monitor,'poll',return_value=[]):
            local=asyncio.create_task(self.c.refresh());await asyncio.wait_for(entered.wait(),1)
            remote=asyncio.create_task(self.c.hermes_polling())
            try:
                await asyncio.wait_for(observed.wait(),1);self.assertFalse(local.done());self.assertTrue(self.c.snapshot()['sources']['hermes'])
            finally:
                remote.cancel();release.set();await asyncio.gather(remote,local,return_exceptions=True)

    async def test_hermes_adapter_failure_does_not_remove_other_sources_or_leak_exception(self):
        self.c.ingest_local([session('app:local','working','chatgpt')])
        with patch.object(self.fake,'snapshot',side_effect=RuntimeError('private auth cookie')):
            s=self.c.snapshot()
        self.assertTrue(s['connected']);self.assertTrue(s['sources']['chatgpt']);self.assertFalse(s['sources']['hermes'])
        self.assertEqual(len(s['sessions']),1);self.assertNotIn('private auth cookie',json.dumps(s))

    async def test_hermes_desktop_and_codex_app_have_honest_launch_destinations(self):
        with patch('server.run',new_callable=AsyncMock) as command:
            hermes=await self.c.execute(Action(request_id='launch-hermes-url',kind='launch',target='hermes'))
            codex=await self.c.execute(Action(request_id='launch-codex-app',kind='launch',target='codex'))
        self.assertTrue(hermes['ok'] and codex['ok'])
        self.assertEqual(command.await_args_list[0].args,('/usr/bin/open','-b','com.nousresearch.hermes'))
        self.assertEqual(command.await_args_list[1].args,('/usr/bin/open','-b','com.openai.codex'))

    async def test_saved_hermes_favorite_migrates_web_target_and_keeps_user_label(self):
        self.store.db.execute("INSERT INTO settings VALUES ('favorites',?)",(json.dumps([{'id':'hermes','label':'My Hermes','kind':'url','target':'http://192.0.2.10:8152/'}]),));self.store.db.commit()
        favorite=self.store.config()[0]
        self.assertEqual(favorite['label'],'My Hermes');self.assertEqual(favorite['kind'],'app');self.assertEqual(favorite['target'],'com.nousresearch.hermes')

    async def test_hermes_desktop_failure_uses_explicit_web_fallback(self):
        with patch('server.run',new_callable=AsyncMock,side_effect=[RuntimeError('Desktop unavailable'),'']) as command:
            result=await self.c.execute(Action(request_id='hermes-desktop-fallback',kind='hermes_open',target=''))
        self.assertTrue(result['ok']);self.assertIn('web fallback',result['message'])
        self.assertEqual(command.await_args_list[0].args,('/usr/bin/open','-b','com.nousresearch.hermes'))
        self.assertEqual(command.await_args_list[1].args,('/usr/bin/open','http://192.0.2.10:8152/'))
        history=self.c.snapshot()['action_history'][0];self.assertEqual(history['label'],'Open Hermes Desktop');self.assertEqual(history['scope'],'This Mac')
        self.assertIn('web fallback',history['message'])

    async def test_prepare_is_readonly_confirmation_is_idempotent_and_history_safe(self):
        p=await self.c.execute(Action(request_id='prepare-hermes-control',kind='hermes_prepare',target='known-control'))
        self.fake.confirm.assert_not_called();self.assertEqual(p['hermes_confirmation'],'secret-confirm-token');self.assertEqual(self.c.snapshot()['action_history'],[])
        a=Action(request_id='confirm-hermes-control',kind='hermes_confirm',target=p['hermes_confirmation'])
        first,replay=await asyncio.gather(self.c.execute(a),self.c.execute(a));self.assertTrue(first['ok'] and replay['replayed']);self.fake.confirm.assert_awaited_once_with('secret-confirm-token')
        history=self.c.snapshot()['action_history'];self.assertEqual(history[0]['label'],'Run nightly check');self.assertEqual(history[0]['status'],'accepted');self.assertEqual(history[0]['scope'],'Hermes host')
        self.assertEqual(set(history[0]),{'id','kind','label','scope','status','message','started_at','updated_at'})
        self.assertNotIn('secret-confirm-token',json.dumps(history));self.assertNotIn('confirmation',json.dumps(history));self.assertTrue(self.fake.wakeup.is_set())

    async def test_history_keeps_five_results_across_restart_without_exception_details(self):
        with patch('server.run',new_callable=AsyncMock,side_effect=RuntimeError('private token=supersecret')):
            for i in range(7):await self.c.execute(Action(request_id='history-request-'+str(i),kind='launch',target='project'))
        history=self.c.snapshot()['action_history'];self.assertEqual(len(history),5);self.assertEqual(history[0]['id'],'history-request-6')
        self.assertNotIn('supersecret',json.dumps(history));self.assertNotIn('token=',json.dumps(history))
        second=Store(Path(self.tmp.name))
        try:self.assertEqual([h['id'] for h in second.action_history()],[h['id'] for h in history])
        finally:second.db.close()

    async def test_shortcut_history_tracks_background_result(self):
        self.store.action_start('running-shortcut','shortcut_confirm','Run named shortcut','This Mac')
        self.c._shortcut_action_id='running-shortcut';self.c.launchpad.job={'state':'running','label':'named shortcut'}
        self.assertEqual(self.c.snapshot()['action_history'][0]['status'],'running')
        self.c.launchpad.job['state']='completed';self.assertEqual(self.c.snapshot()['action_history'][0]['status'],'completed')
        second=Store(Path(self.tmp.name))
        try:self.assertEqual(second.action_history()[0]['status'],'completed')
        finally:second.db.close()

    async def test_all_sources_baseline_and_repeated_alerts_without_private_status_text(self):
        a=session();self.c.observe_transitions('hermes',[a]);self.assertEqual(self.store.notices(),[])
        for state in ['blocked','blocked','working','error']:
            a={**a,'state':state};self.c.observe_transitions('hermes',[a])
        local=session('app:local','blocked','chatgpt');self.c.ingest_local([local]);self.assertEqual(len(self.store.notices()),2)
        self.c.ingest_local([{**local,'state':'working'}]);self.c.ingest_local([{**local,'state':'blocked'}]);self.assertEqual(len(self.store.notices()),3)
        self.assertNotIn('private-status-body',json.dumps(self.store.notices()))
        self.assertEqual({n['provider'] for n in self.store.notices()},{'hermes-remote','chatgpt'})

    async def test_hermes_open_client_does_not_claim_exact_session_selection(self):
        self.fake.connected=True;self.fake.observed_at=time.time();self.fake.rows=[session()]
        with patch('server.run',new_callable=AsyncMock) as command:
            result=await self.c.execute(Action(request_id='hermes-open-session-client',kind='focus',target=self.fake.rows[0]['id']))
        self.assertTrue(result['ok']);self.assertIn('select the session',result['message']);command.assert_awaited_once_with('/usr/bin/open','-b','com.nousresearch.hermes',timeout=10)

class HermesAPITests(unittest.TestCase):
    def test_new_controls_retain_same_origin_and_token_requirements(self):
        with tempfile.TemporaryDirectory() as directory,patch('server.Hermes',return_value=FakeHermes()):
            app=create_app(Path(directory),background=False)
            with TestClient(app) as client:
                payload={'request_id':'api-hermes-prepare','kind':'hermes_prepare','target':'known-control'}
                self.assertEqual(client.post('/api/action',json=payload).status_code,403)
                headers={'origin':'http://evil.example','x-deck-token':app.state.companion.token}
                self.assertEqual(client.post('/api/action',json=payload,headers=headers).status_code,403)
                self.assertEqual(app.state.companion.hermes.challenges,{})
                headers['origin']='http://testserver';p=client.post('/api/action',json=payload,headers=headers).json()
                self.assertTrue(p['ok']);self.assertEqual(client.get('/api/hermes').status_code,200)
