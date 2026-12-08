import asyncio
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from server import Action, Companion, Store, create_app, normalize


def terminal(address="hermes-host/t12", state="working", turn=4):
    return {"address": address, "agent": "hermes", "status": state, "state": "live", "where": "Campaña / Marcas", "turn": turn}


class StateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name))
        self.c = Companion(self.store)

    def tearDown(self):
        self.store.db.close()
        self.tmp.cleanup()

    def test_title_never_turns_a_shell_into_an_agent(self):
        t = terminal()
        t.update(agent="bash", where="Codex · Hermes", status=None)
        self.assertFalse(normalize(t)["is_agent"])
        self.assertEqual(normalize(t)["state"], "unknown")

    def test_initial_snapshot_does_not_create_old_notices_and_updates_deduplicate(self):
        self.c.ingest({"terminals": [terminal(state="done")]})
        self.assertEqual(self.store.notices(), [])
        self.c.ingest({"terminals": [terminal(turn=5)]})
        self.c.ingest({"terminals": [terminal(state="blocked", turn=5)]})
        self.c.ingest({"terminals": [terminal(state="blocked", turn=5)]})
        notices = self.store.notices()
        self.assertEqual(len(notices), 1)
        self.assertEqual(notices[0]["session_id"], "hermes-host/t12")

    def test_stale_state_disables_session_controls(self):
        self.c.ingest({"terminals": [terminal()]})
        self.c.last_update = time.time() - 11
        state = self.c.snapshot()
        self.assertFalse(state["connected"])
        self.assertEqual(state["sessions"][0]["state"], "disconnected")
        self.assertEqual(state["sessions"][0]["capabilities"], [])

    def test_real_report_overrides_tab_title_and_keeps_remote_identity(self):
        item = terminal()
        item.update(status={"app": "claude-code", "state": "blocked"}, title="Una tarea de Hermes")
        a = normalize(item)
        self.assertEqual((a["name"], a["machine"], a["id"]), ("Claude", "hermes-host", "hermes-host/t12"))

    def test_detailed_event_title_is_kept_when_compact_poll_only_has_tab_name(self):
        self.c.event_metadata({"terminals":[{"address":"hermes-host/t12","title":"Research brand partnerships","status_ms":12345}]})
        self.c.ingest({"terminals":[terminal()]})
        agent=self.c.snapshot()["sessions"][0]
        self.assertEqual(agent["title"],"Research brand partnerships")
        self.assertEqual(agent["status_ms"],12345)

    def test_generic_title_uses_task_context_and_shell_prompt_is_not_a_task(self):
        item = terminal()
        item.update(title="1", where="Brand partnerships / 1")
        self.assertEqual(normalize(item)["title"], "Brand partnerships")
        item.update(title="user@mac:~ $", where="~ / 1", cwd="/Users/example-user/desk-deck")
        self.assertEqual(normalize(item)["title"], "desk-deck")
        item.update(title="Research prospects")
        self.assertEqual(normalize(item)["title"], "Research prospects")

    def test_activity_survives_restart_and_transitions_refresh_old_timestamps(self):
        item = terminal(state="done")
        item["status_ms"] = (time.time() - 172800) * 1000
        self.c.ingest({"terminals": [item]})
        first = self.c.snapshot()["sessions"][0]
        self.assertFalse(first["recent"])
        restarted = Companion(self.store)
        restarted.ingest({"terminals": [item]})
        self.assertEqual(restarted.agents[0]["last_activity"], first["last_activity"])
        item.update(status="working", turn=5)
        restarted.ingest({"terminals": [item]})
        self.assertGreater(restarted.agents[0]["last_activity"], time.time() - 2)
        item.update(status="done")
        restarted.ingest({"terminals": [item]})
        self.assertTrue(restarted.snapshot()["sessions"][0]["recent"])

    def test_unknown_age_is_visible_and_delayed_metadata_can_establish_age(self):
        item = terminal(state="done")
        self.c.ingest({"terminals": [item]})
        self.assertTrue(self.c.snapshot()["sessions"][0]["recent"])
        self.c.event_metadata({"address": item["address"], "status_ms": (time.time()-172800)*1000})
        self.c.ingest({"terminals": [item]})
        self.assertFalse(self.c.snapshot()["sessions"][0]["recent"])

    def test_group_read_watermark_does_not_consume_new_event_or_other_session(self):
        self.c.ingest({"terminals": [terminal()]})
        self.c.ingest({"terminals": [terminal(state="blocked")]})
        anchor = self.c.snapshot()["notice_groups"][0]["through"]
        self.c.ingest({"terminals": [terminal(state="done", turn=5)]})
        self.store.notice("other-event", {"id":"other-event", "session_id":"homelab/t12", "title":"Other", "created":time.time(), "state":"blocked"})
        self.store.read_group(anchor)
        groups = self.c.snapshot()["notice_groups"]
        group = next(g for g in groups if g["session_id"] == "hermes-host/t12")
        self.assertEqual((group["count"], group["unread"]), (2, 1))
        self.assertEqual(self.c.snapshot()["unread_count"], 2)
        self.assertEqual(group["event_title"], "Marcas")
        self.store.read_group(group["through"])
        self.assertEqual(self.c.snapshot()["unread_count"], 1)

    def test_eight_saved_shortcuts_expand_without_losing_names_or_order(self):
        from server import DEFAULT_FAVORITES
        saved = [{**f} for f in DEFAULT_FAVORITES[:8]][::-1]
        saved[0]["label"] = "My models"
        self.store.db.execute("INSERT INTO settings VALUES ('favorites',?)", (json.dumps(saved),))
        self.store.db.commit()
        current = self.store.config()
        self.assertEqual(len(current), 12)
        self.assertEqual([f["id"] for f in current[:8]], [f["id"] for f in saved])
        self.assertEqual(current[0]["label"], "My models")
        self.assertEqual(len({f["id"] for f in current}), 12)


class ActionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name))
        self.c = Companion(self.store)

    async def asyncTearDown(self):
        self.store.db.close()
        self.tmp.cleanup()

    async def test_duplicate_concurrent_requests_launch_only_once(self):
        action = Action(request_id="request-123", kind="launch", target="project")
        with patch("server.run", new_callable=AsyncMock) as launch:
            first, second = await asyncio.gather(self.c.execute(action), self.c.execute(action))
        self.assertEqual(launch.await_count, 1)
        self.assertTrue(first["ok"] and second["ok"])
        self.assertTrue(second["replayed"])

    async def test_focus_targets_exact_session_and_offline_requests_are_not_queued(self):
        self.c.ingest({"terminals": [terminal("hermes-host/t12"), terminal("homelab/t12")]})
        with patch("server.run", new_callable=AsyncMock) as command:
            result = await self.c.execute(Action(request_id="focus-123", kind="focus", target="homelab/t12"))
            self.assertTrue(result["ok"])
            self.assertEqual(command.call_args_list[0].args[-1], "homelab/t12")
            command.reset_mock()
            self.c.connected = False
            failed = await self.c.execute(Action(request_id="focus-456", kind="focus", target="hermes-host/t12"))
            self.assertFalse(failed["ok"])
            self.c.connected = True
            replay = await self.c.execute(Action(request_id="focus-456", kind="focus", target="hermes-host/t12"))
            self.assertFalse(replay["ok"])
            command.assert_not_called()

    async def test_local_focus_uses_exact_thread_link_without_agent_commands(self):
        identifier='01a2517c-94d7-7790-bbb5-1cbdf0ddd999'
        self.c.local_agents=[{'id':'app:'+identifier,'address':identifier,'provider':'chatgpt','is_agent':True,'state':'working','last_activity':time.time(),'capabilities':['focus']}]
        self.c.local_last_update=time.time()
        with patch('server.run',new_callable=AsyncMock) as command:
            result=await self.c.execute(Action(request_id='focus-local',kind='focus',target='app:'+identifier))
        self.assertTrue(result['ok']);command.assert_awaited_once_with('/usr/bin/open','codex://threads/'+identifier)

    async def test_launch_error_is_visible_and_a_new_action_can_recover(self):
        with patch("server.run", new_callable=AsyncMock, side_effect=[RuntimeError("Aplicación no encontrada"), ""]):
            failed = await self.c.execute(Action(request_id="launch-fail", kind="launch", target="obs"))
            recovered = await self.c.execute(Action(request_id="launch-retry", kind="launch", target="obs"))
        self.assertFalse(failed["ok"])
        self.assertIn("no encontrada", failed["message"])
        self.assertTrue(recovered["ok"])

    async def test_downloads_shortcut_opens_downloads_instead_of_the_project(self):
        with patch("server.run", new_callable=AsyncMock) as command:
            result = await self.c.execute(Action(request_id="downloads-test",kind="launch",target="downloads"))
        self.assertTrue(result["ok"])
        self.assertEqual(command.call_args.args, ("/usr/bin/open",str(Path.home()/"Downloads")))


class APITests(unittest.TestCase):
    def test_cross_origin_controls_rejected_and_configuration_persists(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = create_app(Path(tmp), background=False)
            with TestClient(app) as client:
                token = app.state.companion.token
                payload = {"request_id": "bad-request", "kind": "launch", "target": "project"}
                self.assertEqual(client.post('/api/action', json=payload).status_code, 403)
                bad = {"origin": "http://evil.example", "x-deck-token": token}
                self.assertEqual(client.post('/api/action', json=payload, headers=bad).status_code, 403)
                headers = {"origin": "http://testserver", "x-deck-token": token}
                ids = [f["id"] for f in client.get('/api/state').json()["favorites"]][::-1]
                self.assertEqual(client.put('/api/favorites', headers=headers, json={"ids": ids, "labels": {"project": "Mi proyecto"}}).status_code, 200)
            app2 = create_app(Path(tmp), background=False)
            with TestClient(app2) as client:
                favorites = client.get('/api/state').json()["favorites"]
                self.assertEqual(favorites[0]["id"], ids[0])
                self.assertEqual(next(f for f in favorites if f["id"] == "project")["label"], "Mi proyecto")

    def test_websocket_reports_an_actual_ingested_transition(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = create_app(Path(tmp), background=False)
            with TestClient(app) as client:
                c = app.state.companion
                c.ingest({"terminals": [terminal()]})
                with client.websocket_connect('/ws', headers={"origin": "http://testserver"}) as ws:
                    ws.send_json({"token": c.token})
                    self.assertEqual(ws.receive_json()["sessions"][0]["state"], "working")
                    c.ingest({"terminals": [terminal(state="blocked")]})
                    headers = {"origin": "http://testserver", "x-deck-token": c.token}
                    result = client.post('/api/action', headers=headers, json={"request_id": "mark-seen", "kind": "seen", "target": "not-present"})
                    self.assertTrue(result.json()["ok"])
                    updated = ws.receive_json()
                    self.assertEqual(updated["sessions"][0]["state"], "blocked")
                    self.assertEqual(updated["notices"][0]["state"], "blocked")


if __name__ == '__main__': unittest.main()
