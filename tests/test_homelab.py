import asyncio,json,tempfile,time,unittest
from pathlib import Path
from unittest.mock import AsyncMock,patch
from homelab import Homelab,nas_metrics,HOSTS
from server import Companion,Store,Action
from usb_bridge import compact_snapshot

class LabTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.h=Homelab();self.h.choose('homelab');self.h.nodes['homelab'].update(online=True,updated=time.time(),docker_available=True,domains=['n8n.example.com','git.example.com'],containers=[{'id':'abc123def456','name':'n8n','state':'running','status':'Up 1 day','image':'n8nio/n8n','ports':'5678/tcp'}])

    async def test_prepare_never_runs_a_remote_command_and_confirm_is_single_use(self):
        with patch('homelab.process',new_callable=AsyncMock,side_effect=['running','abc123def456']) as command:
            token=self.h.prepare('homelab:abc123def456:restart');command.assert_not_awaited()
            await self.h.confirm(token);self.assertIn('restart abc123def456',command.call_args.args[-1]);before=command.await_count
            with self.assertRaises(ValueError):await self.h.confirm(token)
            self.assertEqual(command.await_count,before)

    async def test_container_state_is_rechecked_before_any_mutation(self):
        token=self.h.prepare('homelab:abc123def456:restart')
        with patch('homelab.process',new_callable=AsyncMock,return_value='exited') as command:
            with self.assertRaisesRegex(ValueError,'state changed'):await self.h.confirm(token)
            self.assertEqual(command.await_count,1);self.assertIn('inspect',command.call_args.args[-1])

    async def test_expired_offline_and_invalid_targets_never_reach_ssh(self):
        with patch('homelab.process',new_callable=AsyncMock) as command:
            for target in ['homelab:$(touch /tmp/x):restart','unknown:abc123def456:restart','homelab:abc123def456:stop','homelab:abc123def456:start']:
                with self.assertRaises(ValueError):self.h.prepare(target)
            token=self.h.prepare('homelab:abc123def456:restart');self.h.challenges[token]['expires']=time.time()-1
            with self.assertRaises(ValueError):await self.h.confirm(token)
            self.h.nodes['homelab']['updated']=time.time()-31
            with self.assertRaises(ValueError):self.h.prepare('homelab:abc123def456:restart')
            command.assert_not_awaited()

    async def test_pagination_is_complete_and_metrics_do_not_change_view_hash(self):
        node=self.h.nodes['homelab'];node['containers']=[{'id':f'{i:012x}','name':f'app-{i:02}','state':'running','status':'Up','image':'image','ports':''} for i in range(13)]
        first=self.h.snapshot();self.assertEqual(first['pages'],2);self.assertEqual(len(first['containers']),10)
        node['cpu']=88;node['updated']=time.time();self.assertEqual(self.h.snapshot()['content_hash'],first['content_hash'])
        self.h.paginate('1');last=self.h.snapshot();self.assertEqual(len(last['containers']),3);self.assertNotEqual(last['content_hash'],first['content_hash'])
        self.h.choose('nas');self.assertEqual(self.h.page,0)

    async def test_container_filter_includes_stopped_only_when_selected(self):
        self.h.nodes['homelab']['containers'].append({'id':'123456abcdef','name':'stopped-app','state':'exited','status':'Exited (0)'})
        self.assertEqual(self.h.snapshot()['filtered_count'],1)
        self.h.set_filter('all');self.assertEqual(self.h.snapshot()['filtered_count'],2)
        self.h.set_filter('attention');self.assertEqual(self.h.snapshot()['filtered_count'],0)

    async def test_reachability_failure_retains_history_but_disables_controls(self):
        with patch('homelab.process',new_callable=AsyncMock,side_effect=RuntimeError('offline')):await self.h.probe('homelab')
        self.assertFalse(self.h.nodes['homelab']['online']);self.assertEqual(len(self.h.nodes['homelab']['containers']),1)
        with self.assertRaises(ValueError):self.h.prepare('homelab:abc123def456:restart')

    async def test_nas_pool_and_cpu_are_reported_without_root_partition_guess(self):
        raw='CPU\ncpu 10 0 10 80 0 0 0 0\nCORES\n12\nMEM\nMemTotal: 1000 kB\nMemAvailable: 250 kB\nUP\n3600.0 0\nLOAD\n0.5 0 0\nHOST\nnas\nPOOL\nzpool1 100000 30000 70000 30\nDOCKER\nDOCKER_OK\n'
        result=nas_metrics(raw,(50,40));self.assertEqual(result['cpu'],20);self.assertEqual(result['ram'],75);self.assertEqual(result['disk'],30);self.assertEqual(result['disk_label'],'ZFS pool');self.assertTrue(result['docker_available'])

    async def test_action_retries_do_not_execute_restart_twice(self):
        with tempfile.TemporaryDirectory() as d:
            store=Store(Path(d));c=Companion(store);c.homelab=self.h
            prepared=await c.execute(Action(request_id='prepare-test',kind='lab_prepare',target='homelab:abc123def456:restart'))
            action=Action(request_id='confirm-test',kind='lab_confirm',target=prepared['confirmation'])
            with patch('homelab.process',new_callable=AsyncMock,side_effect=['running','abc123def456']) as command:
                a,b=await asyncio.gather(c.execute(action),c.execute(action))
                self.assertTrue(a['ok'] and b['ok']);self.assertTrue(b['replayed']);self.assertEqual(command.await_count,2)
            store.db.close()

    async def test_ssh_uses_the_configured_alias_and_storage_is_nas_only(self):
        with tempfile.TemporaryDirectory() as d:
            store=Store(Path(d));c=Companion(store)
            with patch('server.run',new_callable=AsyncMock) as command:
                r=await c.execute(Action(request_id='ssh-host-test',kind='lab_ssh',target='hermes-host'))
                self.assertTrue(r['ok']);command.assert_awaited_once_with('/usr/bin/open','ssh://hermes-host')
                invalid=await c.execute(Action(request_id='storage-invalid',kind='lab_storage',target='homelab'))
                self.assertFalse(invalid['ok']);self.assertEqual(command.await_count,1)
            store.db.close()

    async def test_service_open_uses_discovered_allowlist(self):
        with tempfile.TemporaryDirectory() as d:
            store=Store(Path(d));c=Companion(store);c.homelab=self.h
            with patch('server.run',new_callable=AsyncMock) as command:
                result=await c.execute(Action(request_id='service-open',kind='lab_open',target='n8n.example.com'))
                self.assertTrue(result['ok']);command.assert_awaited_once_with('/usr/bin/open','https://n8n.example.com')
                invalid=await c.execute(Action(request_id='service-invalid',kind='lab_open',target='https://example.com'))
                self.assertFalse(invalid['ok']);self.assertEqual(command.await_count,1)
            store.db.close()
