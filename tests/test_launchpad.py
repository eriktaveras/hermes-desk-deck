import asyncio,json,tempfile,time,unittest
from pathlib import Path
from unittest.mock import AsyncMock,patch
from launchpad import Launchpad
from server import Action,Companion,Store
from usb_bridge import compact_snapshot

class ShortcutTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.runner=AsyncMock(return_value='Agent\nName with $(literal); spaces\nAgent\n')
        self.pad=Launchpad(self.runner);await self.pad.refresh();self.runner.reset_mock()
    async def asyncTearDown(self):await self.pad.close()

    async def test_prepare_never_executes_and_exact_name_is_one_argument(self):
        self.assertEqual(len(self.pad.shortcuts),2)
        s=self.pad.shortcuts[1];token,label=self.pad.prepare(s['id'])
        self.runner.assert_not_called()
        self.assertEqual(label,s['label'])
        await self.pad.confirm(token);await self.pad.task
        self.runner.assert_any_await('/usr/bin/shortcuts','run',s['label'],timeout=300)
        self.assertEqual(self.pad.job['state'],'completed')
        with self.assertRaises(ValueError):await self.pad.confirm(token)

    async def test_expired_removed_and_offline_shortcuts_do_not_run(self):
        token,_=self.pad.prepare(self.pad.shortcuts[0]['id']);self.pad.challenges[token]['expires']=time.time()-1
        with self.assertRaises(ValueError):await self.pad.confirm(token)
        token,_=self.pad.prepare(self.pad.shortcuts[0]['id']);self.runner.return_value='Other name\n'
        with self.assertRaises(ValueError):await self.pad.confirm(token)
        self.assertFalse(any(c.args[1]=='run' for c in self.runner.await_args_list))
        self.runner.side_effect=RuntimeError('permission');await self.pad.refresh()
        with self.assertRaises(ValueError):self.pad.prepare(self.pad.shortcuts[0]['id'])

    async def test_running_job_stays_observable_and_blocks_overlapping_runs(self):
        release=asyncio.Event()
        async def runner(*args,**kwargs):
            if args[1]=='list':return 'Agent\n'
            await release.wait();raise RuntimeError('private workflow output')
        self.pad.runner=runner
        token,_=self.pad.prepare(self.pad.shortcuts[0]['id']);await self.pad.confirm(token)
        self.assertEqual(self.pad.snapshot()['job']['state'],'running')
        with self.assertRaises(ValueError):self.pad.prepare(self.pad.shortcuts[0]['id'])
        release.set();await self.pad.task
        self.assertEqual(self.pad.job['state'],'failed');self.assertNotIn('private',json.dumps(self.pad.snapshot()))

class WorkspaceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.store=Store(Path(self.tmp.name));self.c=Companion(self.store)
    async def asyncTearDown(self):
        await self.c.launchpad.close();self.store.db.close();self.tmp.cleanup()

    async def test_workspace_opens_only_listed_tools_and_retries_do_not_repeat(self):
        a=Action(request_id='workspace-once',kind='workspace',target='creator-desk')
        with patch('server.run',new_callable=AsyncMock) as run:
            first=await self.c.execute(a);again=await self.c.execute(a)
        self.assertTrue(first['ok']);self.assertTrue(again['replayed']);self.assertEqual(run.await_count,3)
        self.assertEqual([c.args for c in run.await_args_list],[('/usr/bin/open','-b','com.obsproject.obs-studio'),('/usr/bin/open','-b','com.lemon.lvoverseas'),('/usr/bin/open',str(Path.home()/'Downloads'))])

    async def test_missing_service_preflights_and_partial_launch_is_reported(self):
        with patch('server.run',new_callable=AsyncMock) as run:
            missing=await self.c.execute(Action(request_id='workspace-missing',kind='workspace',target='local-ai'))
            self.assertFalse(missing['ok']);run.assert_not_called()
        with patch('server.run',new_callable=AsyncMock,side_effect=['',RuntimeError('no app'),'']):
            partial=await self.c.execute(Action(request_id='workspace-partial',kind='workspace',target='dev-desk'))
        self.assertEqual(partial['status'],'partial');self.assertIn('Ghostty',partial['message']);self.assertFalse(partial['ok'])

    async def test_confirm_request_is_idempotent_and_prepare_only_returns_review(self):
        with patch('server.run',new_callable=AsyncMock,return_value='Agent\n') as run:
            await self.c.launchpad.refresh();run.reset_mock()
            s=self.c.launchpad.shortcuts[0]
            p=await self.c.execute(Action(request_id='shortcut-review',kind='shortcut_prepare',target=s['id']))
            run.assert_not_called();self.assertEqual(p['shortcut_label'],'Agent')
            a=Action(request_id='shortcut-run-once',kind='shortcut_confirm',target=p['shortcut_confirmation'])
            first=await self.c.execute(a);again=await self.c.execute(a);await self.c.launchpad.task
        self.assertTrue(first['ok'] and again['replayed'])
        self.assertEqual(sum(c.args[1]=='run' for c in run.await_args_list),1)

    async def test_large_shortcut_catalog_stays_within_uart_budget(self):
        self.c.launchpad.shortcuts=[{'id':str(i),'label':'É'*90} for i in range(48)]
        s=self.c.snapshot();s['sessions']=[{'id':str(i),'is_agent':True,'title':'Long task '*20,'timeline':[]} for i in range(60)]
        s['device']['view']='apps';packet=compact_snapshot(s)
        self.assertLess(len(json.dumps(packet,ensure_ascii=False).encode()),32768)
        self.assertEqual(len(packet['launchpad']['shortcuts']),48)
