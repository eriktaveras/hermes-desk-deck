"""Local companion, browser configuration, and native CrowPanel USB bridge."""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import time
from contextlib import asynccontextmanager
from datetime import datetime
from urllib.parse import urlsplit

from deck_config import CONFIG
from agent_monitor import LocalMonitor
from homelab import Homelab,HOSTS as LAB_HOSTS
from launchpad import Launchpad, EXTRA_APPS, WORKFLOWS
from hermes_bridge import Hermes
import psutil
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

ROOT = Path(__file__).resolve().parent
RUNTIME = Path(os.environ.get("DESK_DECK_RUNTIME", ROOT / "runtime"))
HC = shutil.which("hc") or str(Path.home() / ".local/bin/hc")
HERDR = shutil.which("herdr-app") or str(Path.home() / ".local/bin/herdr-app")
STATUS = {"working": "Working", "blocked": "Needs attention", "done": "Done", "idle": "Idle", "unknown": "No status", "disconnected": "Disconnected", "error": "Error"}
NAMES = {"codex": "Codex", "claude-code": "Claude", "hermes": "Hermes", "opencode": "OpenCode", "kimi": "Kimi"}
SHELLS = {"zsh", "sh", "bash", "fish", "nu", "pwsh"}
PRIORITY = {"blocked": 0, "error": 1, "working": 2, "done": 3, "idle": 4, "unknown": 5, "disconnected": 6}

DEFAULT_FAVORITES = [
    {"id": "herdr", "label": "Herdr", "subtitle": "Your agent hub", "icon": "herdr", "color": "orange", "kind": "app", "target": "dev.herdr.app"},
    {"id": "hermes", "label": "Hermes", "subtitle": "Hermes Desktop · Hermes host", "icon": "spark", "color": "purple", "kind": "app", "target": "com.nousresearch.hermes"},
    {"id": "codex", "label": "Codex", "subtitle": "Open Codex", "icon": "code", "color": "green", "kind": "app", "target": "com.openai.codex"},
    {"id": "terminal", "label": "Ghostty", "subtitle": "Open Ghostty", "icon": "terminal", "color": "blue", "kind": "app", "target": "com.mitchellh.ghostty"},
    {"id": "vscode", "label": "VS Code", "subtitle": "Desk Deck workspace", "icon": "editor", "color": "blue", "kind": "workspace", "target": "com.microsoft.VSCode"},
    {"id": "project", "label": "Project", "subtitle": "Desk Deck files", "icon": "folder", "color": "yellow", "kind": "folder", "target": "desk-deck"},
    {"id": "obs", "label": "OBS Studio", "subtitle": "Your recording studio", "icon": "record", "color": "pink", "kind": "app", "target": "com.obsproject.obs-studio"},
    {"id": "ollama", "label": "Ollama", "subtitle": "Models on your Mac", "icon": "chip", "color": "neutral", "kind": "app", "target": "com.electron.ollama"},
    {"id": "claude", "label": "Claude", "subtitle": "Open Claude", "icon": "claude", "color": "orange", "kind": "app", "target": "com.anthropic.claudefordesktop"},
    {"id": "opencode", "label": "OpenCode", "subtitle": "Open OpenCode", "icon": "opencode", "color": "neutral", "kind": "app", "target": "ai.opencode.desktop"},
    {"id": "chrome", "label": "Chrome", "subtitle": "Open browser", "icon": "chrome", "color": "blue", "kind": "app", "target": "com.google.Chrome"},
    {"id": "downloads", "label": "Downloads", "subtitle": "Downloaded files", "icon": "folder", "color": "blue", "kind": "folder", "target": "downloads"},
]


async def run(*args: str, timeout: float = 5) -> str:
    proc = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except BaseException:
        with contextlib.suppress(ProcessLookupError): proc.kill()
        await proc.wait()
        raise
    if proc.returncode:
        raise RuntimeError(err.decode(errors="replace").strip()[:250] or "The application could not complete the action")
    return out.decode(errors="replace")


def useful_title(value: str) -> bool:
    value = (value or "").strip()
    return bool(value and not re.fullmatch(r"(?:\d+|(?:tab|window)\s*\d+|t[a-z0-9]+|(?:/dev/)?tty\S*|~|terminal|zsh|bash|fish)", value, re.I)
                and not re.search(r"(?:[$%>#]\s*$|\w+@\w+[: ])", value))


def session_title(item, where, agent, address):
    title = item.get("title", "").strip()
    if useful_title(title): return title
    parts = [p.strip() for p in where.split(" / ")]
    for part in reversed(parts):
        if useful_title(part): return part
    project = Path(item.get("cwd") or "").name
    if project and project not in {Path.home().name, "root", "home", "Users"}: return project
    return f"{NAMES.get(agent, agent)} · {address}"


def normalize(item: dict) -> dict:
    address = item["address"]
    reported = item.get("status")
    if isinstance(reported, dict):
        agent = reported.get("app") or item.get("agent")
        state = reported.get("state")
    else:
        agent, state = item.get("agent"), reported
    agent = agent or (item.get("foreground") or {}).get("name") or "terminal"
    is_agent = agent not in SHELLS and agent not in {"terminal", "deck-test"}
    if item.get("state") in {"lost", "disconnected"}: state = "disconnected"
    elif item.get("state") == "finished": state = "error" if item.get("exit_code") not in (None, 0) else "done"
    elif state not in STATUS: state = "unknown"
    machine = address.split("/", 1)[0] if "/" in address else "Mac"
    where = item.get("where") or item.get("labels", {}).get("where") or item.get("title") or address
    title = session_title(item, where, agent, address)
    details = reported if isinstance(reported, dict) else {}
    progress = details.get("progress")
    if type(progress) not in (int, float) or not 0 <= progress <= 100: progress = None
    message = str(details.get("msg") or "")[:180]
    return {"phase": message or STATUS[state], "message": message, "progress": progress,
            "block_kind": str(details.get("kind") or "")[:30], "source_label": "Herdr",
            "context_percent": None, "tokens": None, "timeline": [],
            "id": address, "address": address, "provider": "herdr", "agent": agent,
            "name": NAMES.get(agent, agent), "is_agent": is_agent, "is_test": agent == "deck-test", "state": state,
            "state_label": STATUS[state], "machine": machine, "title": title,
            "where": where, "cwd": item.get("cwd", ""), "turn": item.get("turn", 0),
            "status_ms": item.get("status_ms"), "capabilities": ["focus"]}


class Store:
    def __init__(self, directory: Path):
        directory.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(directory / "deck.sqlite", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
          CREATE TABLE IF NOT EXISTS actions (id TEXT PRIMARY KEY, digest TEXT NOT NULL, result TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS notices (id TEXT PRIMARY KEY, payload TEXT NOT NULL, seen INTEGER NOT NULL DEFAULT 0);
          CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS activity (id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, changed REAL);
          CREATE TABLE IF NOT EXISTS action_history (id TEXT PRIMARY KEY, kind TEXT NOT NULL, label TEXT NOT NULL, scope TEXT NOT NULL, status TEXT NOT NULL, message TEXT NOT NULL, started_at REAL NOT NULL, updated_at REAL NOT NULL);
        """)
        # A process restart cannot establish the result of an in-flight action.
        self.db.execute("UPDATE action_history SET status='unknown', message='Result unavailable after companion restart', updated_at=? WHERE status IN ('pending','running')", (time.time(),))
        self.db.commit()

    def action_start(self, identifier, kind, label, scope):
        now=time.time()
        self.db.execute("INSERT OR IGNORE INTO action_history VALUES (?,?,?,?,?,?,?,?)", (identifier,kind,label,scope,'pending','Request sent',now,now))
        self.db.commit()

    def action_finish(self, identifier, status, message):
        self.db.execute("UPDATE action_history SET status=?,message=?,updated_at=? WHERE id=? AND (status<>? OR message<>?)", (status,message,time.time(),identifier,status,message))
        self.db.commit()

    def action_history(self):
        # This table has an explicit public schema. Never expose the raw action
        # request/result table, which contains expiring confirmation tokens.
        return [dict(row) for row in self.db.execute("SELECT * FROM action_history ORDER BY started_at DESC,rowid DESC LIMIT 5")]

    def notices(self):
        return [{**json.loads(r["payload"]), "seen": bool(r["seen"])} for r in self.db.execute("SELECT * FROM notices ORDER BY rowid DESC LIMIT 100")]

    def notice(self, identifier, payload):
        self.db.execute("INSERT OR IGNORE INTO notices(id,payload) VALUES (?,?)", (identifier, json.dumps(payload)))
        self.db.commit()

    def activity(self, agent):
        fingerprint = json.dumps([agent["agent"], agent["state"], agent["turn"]])
        row = self.db.execute("SELECT * FROM activity WHERE id=?", (agent["id"],)).fetchone()
        now = time.time()
        changed = row["changed"] if row else None
        if row and row["fingerprint"] != fingerprint: changed = now
        if not row or changed is None:
            stamp = agent.get("status_ms")
            if isinstance(stamp, (int, float)) and 946684800000 <= stamp <= (now + 5) * 1000:
                changed = min(now, stamp / 1000)
        if not row or row["fingerprint"] != fingerprint or row["changed"] != changed:
            self.db.execute("INSERT OR REPLACE INTO activity VALUES (?,?,?)", (agent["id"], fingerprint, changed))
            self.db.commit()
        return changed

    def groups(self, sessions):
        current = {a["id"]: a for a in sessions}
        groups = {}
        # Row order is the read watermark; a later event remains unread even if its time matches.
        for row in self.db.execute("SELECT rowid,* FROM notices ORDER BY rowid DESC"):
            event = json.loads(row["payload"])
            key = event["session_id"]
            if key not in groups:
                groups[key] = {**event, "id": key, "through": row["id"], "event_title": event["title"],
                               "title": current.get(key, {}).get("title", event["title"]),
                               "time_label": datetime.fromtimestamp(event["created"]).strftime("%b %d %H:%M"), "count": 0, "unread": 0}
            group = groups[key]
            group["count"] += 1
            group["unread"] += not row["seen"]
        return sorted(groups.values(), key=lambda g: (not bool(g["unread"]), -g["created"]))

    def read_group(self, through):
        anchor = self.db.execute("SELECT rowid,payload FROM notices WHERE id=?", (through,)).fetchone()
        if not anchor: raise ValueError("This alert is no longer available")
        session = json.loads(anchor["payload"])["session_id"]
        ids = [r["id"] for r in self.db.execute("SELECT id,payload FROM notices WHERE rowid<=?", (anchor["rowid"],))
               if json.loads(r["payload"])["session_id"] == session]
        self.db.executemany("UPDATE notices SET seen=1 WHERE id=?", [(i,) for i in ids])
        self.db.commit()

    def config(self):
        row = self.db.execute("SELECT value FROM settings WHERE key='favorites'").fetchone()
        if not row: return DEFAULT_FAVORITES
        catalog = {f["id"]: f for f in DEFAULT_FAVORITES}
        config = []
        for saved in json.loads(row[0]):
            current = catalog.get(saved["id"], saved)
            label = saved.get("label", current["label"])
            if saved["id"] == "project" and label == "Proyecto": label = "Project"
            if saved["id"] == "terminal" and label == "Terminal": label = "Ghostty"
            config.append({**current, "label": label})
        present = {f["id"] for f in config}
        config.extend(f for f in DEFAULT_FAVORITES if f["id"] not in present)
        return config


class Companion:
    def __init__(self, store: Store):
        self.store, self.token = store, secrets.token_urlsafe(32)
        self.agents, self.machines = [], []
        self.connected = False
        self.last_update = None
        self.last_error = None
        self.previous = {}
        self.clients: set[WebSocket] = set()
        self.lock = asyncio.Lock()
        self.action_lock = asyncio.Lock()
        self.started = time.time()
        self.stats = {}
        self.revision = 0
        self.device = {"connected": False, "transport": "usb"}
        self.metadata = {}
        self.local_monitor = LocalMonitor()
        self.local_agents = []
        self.local_last_update = 0
        self.history = {}
        self.homelab = Homelab()
        self.launchpad = Launchpad(lambda *args, **kwargs: run(*args, **kwargs))
        self.hermes = Hermes()
        self.source_previous = {}
        self._shortcut_action_id = None
        self._shortcut_action_state = None

    def observe_transitions(self, source, agents):
        previous=self.source_previous.get(source,{})
        for agent in agents:
            old=previous.get(agent['id'])
            fingerprint=(agent.get('state'),agent.get('turn'))
            if old is None or fingerprint==old or not agent.get('is_agent') or agent.get('state') not in {'blocked','error','done'}:
                continue
            # Initial observations establish a baseline; subsequent explicit
            # transitions get their own watermark, including repeated incidents.
            identifier=hashlib.sha256(f"{source}:{agent['id']}:{time.time_ns()}".encode()).hexdigest()[:32]
            def label(value, limit=110):return ''.join(c for c in str(value or '') if ord(c)>=32)[:limit]
            self.store.notice(identifier, {'id':identifier,'session_id':agent['id'],'title':label(agent.get('title') or 'Agent activity'),
                'agent':label(agent.get('name') or 'Agent',40),'state':agent['state'],'machine':label(agent.get('machine'),40),
                'provider':agent.get('provider',source),'created':time.time()})
        self.source_previous[source]={agent['id']:(agent.get('state'),agent.get('turn')) for agent in agents}

    def ingest_local(self, agents):
        self.observe_transitions('chatgpt',agents)
        self.local_agents=list(agents)
        self.local_last_update=time.time()

    async def hermes_polling(self):
        while True:
            self.hermes.wakeup.clear()
            try:
                await self.hermes.refresh()
                if self.hermes.snapshot().get('connected'):
                    self.observe_transitions('hermes',self.hermes.sessions())
                await self.broadcast()
            except asyncio.CancelledError:raise
            except Exception:pass
            try:await asyncio.wait_for(self.hermes.wakeup.wait(),3)
            except asyncio.TimeoutError:pass

    def event_metadata(self, event):
        if isinstance(event, list):
            for value in event: self.event_metadata(value)
        elif isinstance(event, dict):
            if isinstance(event.get("address"), str):
                details = {key: event[key] for key in ("title", "status_ms", "cwd", "status", "turn", "records") if event.get(key) is not None}
                self.metadata.setdefault(event["address"], {}).update(details)
            for value in event.values():
                if isinstance(value, (dict, list)): self.event_metadata(value)

    def ingest(self, data):
        merged = []
        for terminal in data.get("terminals", []):
            cached = self.metadata.get(terminal["address"], {})
            item = {**cached, **terminal}
            detailed = cached.get("status")
            if isinstance(detailed, dict) and isinstance(terminal.get("status"), str) and detailed.get("state") == terminal["status"] and cached.get("turn", terminal.get("turn")) == terminal.get("turn"):
                item["status"] = detailed
            merged.append(normalize(item))
        normalized = merged
        for a in normalized:
            a["last_activity"] = self.store.activity(a)
            old = self.previous.get(a["id"])
            signature = (a['state'], a['turn'], a['phase'])
            if old is None or signature != (old['state'], old['turn'], old.get('phase')):
                stamp = a.get('status_ms')
                at = stamp / 1000 if isinstance(stamp, (int, float)) and stamp > 946684800000 else None
                self.history.setdefault(a['id'], []).insert(0, {'label': a['phase'], 'state': a['state'], 'at': at})
                self.history[a['id']] = self.history[a['id']][:4]
            a['timeline'] = self.history.get(a['id'], [])
        self.observe_transitions('herdr',normalized)
        self.previous = {a["id"]: a for a in normalized}
        self.agents = sorted(normalized, key=lambda a: (not a["is_agent"], PRIORITY[a["state"]], -(a["last_activity"] or 0), a["machine"], a["id"]))
        self.machines = [{"name": "Mac", "state": "connected"}, *data.get("machines", [])]
        self.connected, self.last_update, self.last_error = True, time.time(), None
        self.revision += 1

    async def refresh(self):
        async with self.lock:
            try:
                if CONFIG["local_activity"]["enabled"]:
                    self.ingest_local(await asyncio.to_thread(self.local_monitor.poll))
            except Exception:
                pass
            try:
                if CONFIG["herdr"]["enabled"]:
                    self.ingest(json.loads(await run(HC, "ls", "--json", timeout=6)))
            except Exception:
                self.connected = False
                self.last_error = "Herdr is not responding. Retrying…"
            self.stats = {"cpu": psutil.cpu_percent(), "ram": psutil.virtual_memory().percent, "ram_used_gb": round(psutil.virtual_memory().used / 2**30, 1), "ram_total_gb": round(psutil.virtual_memory().total / 2**30, 1)}
        await self.broadcast()

    def snapshot(self):
        self.sync_action_history()
        fresh = self.connected and self.last_update is not None and time.time() - self.last_update < 10
        sessions = list(self.agents) if fresh else [{**a, "state": "disconnected", "state_label": STATUS["disconnected"], "capabilities": []} for a in self.agents]
        local_fresh = time.time() - self.local_last_update < 10
        sessions += self.local_agents if local_fresh else [{**a, 'state': 'disconnected', 'capabilities': []} for a in self.local_agents]
        try:
            hermes=dict(self.hermes.snapshot())
            hermes_sessions=self.hermes.sessions()
        except Exception:
            hermes={'connected':False,'observed_at':None,'error':'Hermes source unavailable','jobs':[],'actions':[]}
            hermes_sessions=[]
        hermes.setdefault('source_label','Hermes · Hermes host')
        hermes_fresh=bool(hermes.get('connected'))
        sessions += hermes_sessions if hermes_fresh else [{**a,'state':'disconnected','state_label':STATUS['disconnected'],'capabilities':[]} for a in hermes_sessions]
        sessions.sort(key=lambda a: (not a['is_agent'], PRIORITY[a['state']], -(a.get('last_activity') or 0)))
        sessions = [{**a, "recent": a["state"] in {"working", "blocked", "error"} or a.get("last_activity") is None
                     or time.time() - a["last_activity"] < 86400} for a in sessions]
        agents = [a for a in sessions if a["is_agent"]]
        groups = self.store.groups(sessions)
        connected=fresh or (local_fresh and bool(self.local_agents)) or hermes_fresh
        machines=list(self.machines)
        for agent in sessions:
            name=agent.get('machine')
            if name and not any(m.get('name')==name for m in machines):machines.append({'name':name,'state':'observed'})
        return {"version": "0.6.0", "source": "live", "revision": self.revision, "server_time": time.time(), "connected": connected, "sources": {"herdr": fresh, "chatgpt": local_fresh,"hermes":hermes_fresh},
                "last_update": max(self.last_update or 0,self.local_last_update or 0,hermes.get('observed_at') or 0), "error": None if connected else 'Agent sources unavailable', "sessions": sessions,
                "source_errors":{"herdr":self.last_error,"hermes":hermes.get('error')},
                "source_updates":{"herdr":self.last_update,"chatgpt":self.local_last_update,"hermes":hermes.get('observed_at')},
                "machines": machines, "stats": self.stats, "notices": self.store.notices(),"hermes":hermes,"action_history":self.store.action_history(),
                "notice_groups": groups, "unread_count": sum(bool(g["unread"]) for g in groups),
                "counts": {"total": len(agents), **{k: sum(a["state"] == k for a in agents) for k in STATUS}},
                "homelab": self.homelab.snapshot(),
                "dot": {"name": "Companion", "represents": "agent_activity", "cloud_activity_available": False},
                "favorites": self.store.config(), "launchpad": self.launchpad.snapshot(), "uptime": round(time.time() - self.started), "device": self.device}

    def sync_action_history(self):
        job=self.launchpad.job
        if self._shortcut_action_id and job and job.get('state') in {'running','completed','failed'} and job['state']!=self._shortcut_action_state:
            status=job['state'];message={'running':'Running on this Mac','completed':'Completed on this Mac','failed':'Could not finish; check Shortcuts on your Mac'}[status]
            self.store.action_finish(self._shortcut_action_id,status,message)
            self._shortcut_action_state=status

    async def launchpad_polling(self):
        while True:
            await self.launchpad.refresh()
            await self.broadcast()
            await asyncio.sleep(30)

    def launch_command(self, identifier):
        favorite = next((f for f in self.store.config()+EXTRA_APPS if f['id']==identifier), None)
        if not favorite or favorite['kind']=='view':raise ValueError('This shortcut does not open an application')
        command=['/usr/bin/open']
        if favorite['kind'] in {'app','workspace'}:command += ['-b',favorite['target']]
        if favorite['kind'] in {'folder','workspace'}:command += [str(Path.home()/'Downloads' if favorite['target']=='downloads' else ROOT)]
        if favorite['kind']=='url':command += [favorite['target']]
        return command, favorite['label']

    async def open_hermes(self, target=None):
        url=self.hermes.open_url(target)
        try:
            await run('/usr/bin/open','-b','com.nousresearch.hermes',timeout=10)
            client='desktop'
            message='Hermes Desktop open request sent · Hermes host context; select the session in Hermes'
        except Exception:
            await run('/usr/bin/open',url,timeout=10)
            client='web'
            message='Hermes Desktop could not open; Hermes host web fallback open request sent'
        return {'ok':True,'status':'accepted','message':message,'client':client}

    async def broadcast(self):
        data = self.snapshot()
        async def send(ws):
            try: await asyncio.wait_for(ws.send_json(data), 2)
            except Exception: self.clients.discard(ws)
        await asyncio.gather(*(send(ws) for ws in tuple(self.clients)))

    async def polling(self):
        while True:
            await self.refresh()
            await asyncio.sleep(1.5)

    async def lab_polling(self):
        while True:
            self.homelab.wakeup.clear()
            await self.homelab.refresh()
            await self.broadcast()
            try:await asyncio.wait_for(self.homelab.wakeup.wait(),10)
            except asyncio.TimeoutError:pass

    async def events(self):
        if not CONFIG["herdr"]["enabled"]:return
        # hc supplies ordered status notifications. They trigger a normalized refresh.
        while True:
            proc = None
            try:
                proc = await asyncio.create_subprocess_exec(HC, "events", "--json", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, limit=2**22)
                while line := await proc.stdout.readline():
                    self.event_metadata(json.loads(line))
                    await self.refresh()
                    await asyncio.sleep(.08)
            except asyncio.CancelledError: raise
            except Exception: pass
            finally:
                if proc:
                    with contextlib.suppress(ProcessLookupError): proc.terminate()
                    await proc.wait()
            await asyncio.sleep(3)

    def action_descriptor(self, body):
        labels={'workspace':'Open workspace','launch':'Open application','focus':'Open session','lab_open':'Open service','lab_dashboard':'Open dashboard','lab_ssh':'Open SSH','lab_storage':'Open NAS files','lab_confirm':'Container control','shortcut_confirm':'Run macOS shortcut','hermes_open':'Open Hermes','hermes_confirm':'Hermes control'}
        if body.kind not in labels:return None
        label=labels[body.kind];scope='Hermes host' if body.kind=='hermes_confirm' else 'This Mac'
        if body.kind=='hermes_open':label='Open Hermes Desktop'
        if body.kind=='launch':
            item=next((v for v in self.store.config()+EXTRA_APPS if v['id']==body.target),None)
            if item:label='Open Hermes Desktop' if body.target=='hermes' else 'Open '+item['label']
        elif body.kind=='workspace':
            item=next((v for v in WORKFLOWS if v['id']==body.target),None)
            if item:label='Open '+item['label']
        elif body.kind=='shortcut_confirm':
            item=self.launchpad.challenges.get(body.target,{})
            if item.get('label'):label='Run '+item['label']
        elif body.kind=='hermes_confirm':
            item=self.hermes.challenges.get(body.target,{})
            if item.get('title'):label=item['title']
        elif body.kind=='lab_confirm':
            item=self.homelab.challenges.get(body.target,{})
            try:
                host,_,op,container=self.homelab.resolve(item.get('target',''))
                label=op.capitalize()+' '+container['name'];scope=LAB_HOSTS[host]['label']
            except ValueError:scope='Homelab'
        elif body.kind=='focus':
            item=next((v for v in self.snapshot()['sessions'] if v['id']==body.target),None)
            if item and item.get('provider')=='hermes-remote':label='Open Hermes Desktop';scope='This Mac'
        # Metadata labels may contain user-controlled text, but never include a
        # command body, request target, credential or expiring confirmation.
        label=''.join(c for c in str(label) if ord(c)>=32)[:80]
        return label,scope

    def record_action_result(self, body, result):
        status=result.get('status','unknown')
        if status not in {'pending','running','accepted','completed','partial','failed','unknown'}:status='unknown'
        if not result.get('ok') and status!='partial':status='failed'
        if body.kind=='shortcut_confirm' and result.get('ok'):
            self._shortcut_action_id=body.request_id;self._shortcut_action_state='running';status='running'
        if status=='running':message='Running on this Mac'
        elif status=='accepted':message='Desktop unavailable; web fallback requested' if result.get('client')=='web' else 'Request accepted by Hermes' if body.kind=='hermes_confirm' else 'Open request sent'
        elif status=='completed':message='Action completed'
        elif status=='partial':message='Some open requests failed; check your Mac'
        elif status=='failed':message='Action failed; check the target or reconnect'
        else:message='Result not confirmed'
        self.store.action_finish(body.request_id,status,message)

    async def execute(self, body: "Action"):
        digest = hashlib.sha256(json.dumps([body.kind, body.target], sort_keys=True).encode()).hexdigest()
        async with self.action_lock:
            old = self.store.db.execute("SELECT * FROM actions WHERE id=?", (body.request_id,)).fetchone()
            if old:
                if old["digest"] != digest: raise HTTPException(409, "This request ID was already used for a different action")
                return {**json.loads(old["result"]), "replayed": True}
            pending = {"ok": False, "status": "unknown", "message": "This request was already received. Check your Mac before trying again.", "request_id": body.request_id}
            self.store.db.execute("INSERT INTO actions VALUES (?,?,?)", (body.request_id, digest, json.dumps(pending)))
            self.store.db.commit()
            descriptor=self.action_descriptor(body)
            if descriptor:self.store.action_start(body.request_id,body.kind,*descriptor)
            try:
                desktop={'launch','workspace','focus','hermes_open','lab_open','lab_dashboard','lab_ssh','lab_storage'}
                if body.kind in desktop and not CONFIG['desktop']['enabled']:raise ValueError('Enable desktop actions in config.local.toml first')
                if body.kind.startswith('shortcut_') and not CONFIG['shortcuts']['enabled']:raise ValueError('Enable Shortcuts in config.local.toml first')
                if body.kind in {'hermes_prepare','hermes_confirm'} and not CONFIG['hermes']['enabled']:raise ValueError('Enable Hermes in config.local.toml first')
                if body.kind in {'lab_prepare','lab_confirm'} and not CONFIG['homelab']['enabled']:raise ValueError('Enable Homelab in config.local.toml first')
                if body.kind == 'hermes_open':
                    result=await self.open_hermes(body.target or None)
                elif body.kind == 'hermes_refresh':
                    self.hermes.wakeup.set()
                    result={'ok':True,'status':'accepted','message':'Checking Hermes on Hermes host…'}
                elif body.kind == 'hermes_jobs':
                    self.hermes.paginate(body.target)
                    result={'ok':True,'status':'completed','message':'Hermes job page updated'}
                elif body.kind == 'hermes_prepare':
                    prepared=self.hermes.prepare(body.target)
                    result={'ok':True,'status':'prepared','message':'Review this Hermes action before confirming',
                            'hermes_confirmation':prepared['confirmation'],'confirmation_title':prepared['title'],
                            'confirmation_description':prepared.get('description',''),'confirmation_host':prepared['host']}
                elif body.kind == 'hermes_confirm':
                    message=await self.hermes.confirm(body.target)
                    self.hermes.wakeup.set()
                    result={'ok':True,'status':'accepted','message':message}
                elif body.kind == "lab_select":
                    self.homelab.choose(body.target)
                    result={"ok":True,"status":"completed","message":"Host selected"}
                elif body.kind == "lab_page":
                    self.homelab.paginate(body.target)
                    result={"ok":True,"status":"completed","message":"Container page updated"}
                elif body.kind == "lab_services":
                    self.homelab.service_paginate(body.target)
                    result={"ok":True,"status":"completed","message":"Service page updated"}
                elif body.kind == "lab_filter":
                    self.homelab.set_filter(body.target)
                    result={"ok":True,"status":"completed","message":"Container filter updated"}
                elif body.kind == "lab_refresh":
                    self.homelab.wakeup.set()
                    result={"ok":True,"status":"accepted","message":"Checking Homelab hosts…"}
                elif body.kind == "lab_open":
                    service=next((v for v in self.homelab.services() if v['id']==body.target),None)
                    if not service:raise ValueError('This service is no longer available')
                    await run('/usr/bin/open',service['url'])
                    result={"ok":True,"status":"accepted","message":service['label']+': open request sent to your Mac'}
                elif body.kind in {"lab_dashboard","lab_ssh","lab_storage"}:
                    if body.target not in LAB_HOSTS:raise ValueError('Unknown host')
                    host=LAB_HOSTS[body.target]
                    if body.kind=='lab_dashboard':url=host['dashboard']
                    elif body.kind=='lab_ssh':url='ssh://'+host['ssh']
                    else:
                        if body.target!='nas':raise ValueError('Storage access is available for NAS')
                        url='smb://'+host['address']
                    await run('/usr/bin/open',url)
                    result={"ok":True,"status":"accepted","message":host['label']+': open request sent to your Mac'}
                elif body.kind == "lab_prepare":
                    token=self.homelab.prepare(body.target)
                    host,identifier,op,container=self.homelab.resolve(body.target)
                    result={"ok":True,"status":"prepared","message":"Review the exact container before confirming", "confirmation":token,"confirmation_title":op.capitalize()+' '+container['name'],"confirmation_host":LAB_HOSTS[host]['label']}
                elif body.kind == "lab_confirm":
                    message=await self.homelab.confirm(body.target)
                    result={"ok":True,"status":"completed","message":message}
                elif body.kind == 'workspace':
                    flow=next((f for f in WORKFLOWS if f['id']==body.target),None)
                    if not flow:raise ValueError('Unknown workspace')
                    commands=[]
                    for kind, target in flow['steps']:
                        if kind=='app':command,label=self.launch_command(target)
                        elif kind=='dashboard':command,label=['/usr/bin/open',LAB_HOSTS[target]['dashboard']],LAB_HOSTS[target]['label']
                        else:
                            service=next((s for s in self.homelab.services() if s['icon']==target),None)
                            if not service:raise ValueError('Service catalog unavailable. Refresh Homelab first.')
                            command,label=['/usr/bin/open',service['url']],service['label']
                        commands.append((command,label))
                    opened=[];failed=[]
                    for command,label in commands:
                        try:await run(*command,timeout=10);opened.append(label)
                        except Exception:failed.append(label)
                    result={'ok':not failed,'status':'partial' if failed and opened else 'failed' if failed else 'accepted',
                            'message':('Opened: '+', '.join(opened) if opened else 'Nothing opened')+(' · Could not open: '+', '.join(failed) if failed else '')}
                elif body.kind == 'shortcut_refresh':
                    await self.launchpad.refresh()
                    result={'ok':self.launchpad.available,'status':'completed','message':'Shortcuts updated' if self.launchpad.available else 'Check Shortcuts permissions on your Mac'}
                elif body.kind == 'shortcut_prepare':
                    token,label=self.launchpad.prepare(body.target)
                    result={'ok':True,'status':'prepared','message':'Review the shortcut before running it','shortcut_confirmation':token,'shortcut_label':label}
                elif body.kind == 'shortcut_confirm':
                    await self.launchpad.confirm(body.target)
                    result={'ok':True,'status':'accepted','message':'Shortcut started on your Mac'}
                elif body.kind == "launch":
                    if body.target=='hermes':result=await self.open_hermes()
                    else:
                        command,label=self.launch_command(body.target)
                        await run(*command, timeout=10)
                        result = {"ok": True, "status": "accepted", "message": f'{label}: open request sent to your Mac'}
                elif body.kind == "focus":
                    if not self.snapshot()["connected"]: raise ValueError("Herdr is offline. Try again when it reconnects.")
                    session = next((a for a in self.snapshot()['sessions'] if a['id'] == body.target), None)
                    if not session:raise ValueError("This session is no longer available")
                    if session['provider']=='hermes-remote':
                        if 'open_client' not in session.get('capabilities',[]):raise ValueError('Hermes is unavailable')
                        result=await self.open_hermes(body.target)
                    elif 'focus' not in session.get('capabilities', []):raise ValueError("This session is no longer available")
                    elif session['provider'] == 'chatgpt':
                        if not re.fullmatch(r'app:[a-f0-9-]{36}', body.target): raise ValueError('Invalid session identifier')
                        await run('/usr/bin/open', 'codex://threads/' + body.target[4:])
                        result = {"ok": True, "status": "accepted", "message": "ChatGPT: session open request sent"}
                    else:
                        await run(HERDR, "do", "agent.focus", "--terminal", body.target)
                        await run("/usr/bin/open", "-b", "dev.herdr.app")
                        result = {"ok": True, "status": "accepted", "message": "Session selected in Herdr"}
                elif body.kind == "seen_group":
                    self.store.read_group(body.target)
                    result = {"ok": True, "status": "completed", "message": "Alert group marked as read"}
                elif body.kind == "seen":
                    self.store.db.execute("UPDATE notices SET seen=1 WHERE id=?", (body.target,))
                    self.store.db.commit()
                    result = {"ok": True, "status": "completed", "message": "Alert marked as read"}
                else: raise ValueError("Action unavailable")
            except Exception as exc:
                result = {"ok": False, "status": "failed", "message": str(exc)[:250] or "The action could not be completed"}
            result["request_id"] = body.request_id
            self.store.db.execute("UPDATE actions SET result=? WHERE id=?", (json.dumps(result), body.request_id))
            self.store.db.commit()
            if descriptor:self.record_action_result(body,result)
        await self.broadcast()
        return result


class Action(BaseModel):
    request_id: str = Field(min_length=8, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    kind: str = Field(max_length=20)
    target: str = Field(max_length=180)


class FavoriteUpdate(BaseModel):
    ids: list[str] = Field(min_length=12, max_length=12)
    labels: dict[str, str] = Field(default_factory=dict)


def create_app(directory: Path = RUNTIME, background: bool = True):
    store = Store(directory)
    companion = Companion(store)
    @asynccontextmanager
    async def lifespan(app):
        if background and CONFIG["device"]["enabled"]:
            from usb_bridge import USBBridge
            app.state.usb = USBBridge(companion, ROOT)
            await app.state.usb.start()
        tasks = [asyncio.create_task(companion.polling()), asyncio.create_task(companion.events()), asyncio.create_task(companion.lab_polling()), asyncio.create_task(companion.launchpad_polling()), asyncio.create_task(companion.hermes_polling())] if background else []
        yield
        if getattr(app.state, "usb", None): await app.state.usb.stop()
        for task in tasks: task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await companion.launchpad.close()
        store.db.close()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])
    app.state.companion = companion

    def same_origin(headers):
        origin = headers.get("origin")
        return origin is not None and urlsplit(origin).scheme == "http" and urlsplit(origin).netloc == headers.get("host")

    @app.middleware("http")
    async def local_guard(request: Request, call_next):
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            if not same_origin(request.headers) or not secrets.compare_digest(request.headers.get("x-deck-token", ""), companion.token):
                return JSONResponse({"detail": "Open the deck from its local address to use the controls"}, status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'self'"
        return response

    @app.get("/", response_class=HTMLResponse)
    async def index():
        return (ROOT / "web/index.html").read_text().replace("__DECK_TOKEN__", companion.token)

    @app.get("/api/state")
    async def state(): return companion.snapshot()

    @app.get("/api/homelab")
    async def homelab_state():return companion.homelab.snapshot()

    @app.get('/api/hermes')
    async def hermes_state():return companion.hermes.snapshot()

    @app.get("/api/session")
    async def detail(id: str):
        if id.startswith(('app:','hermes:')):
            session = next((a for a in companion.snapshot()['sessions'] if a['id'] == id), None)
            if session: return session
            raise HTTPException(404, 'This session is no longer available')
        if not re.fullmatch(r"(?:[a-zA-Z0-9_.-]+/)?t[a-zA-Z0-9]+", id): raise HTTPException(400, "Invalid session identifier")
        if not companion.snapshot()["connected"]: raise HTTPException(503, "Herdr is not connected")
        if not any(a["id"] == id for a in companion.agents): raise HTTPException(404, "This session is no longer available")
        try: return normalize(json.loads(await run(HC, "get", id, "--json")))
        except Exception: raise HTTPException(503, "Could not retrieve the session")

    @app.post("/api/action")
    async def action(body: Action): return await companion.execute(body)

    @app.get("/api/device")
    async def device_status():
        usb = getattr(app.state, "usb", None)
        return {"device": companion.device, "log": list(usb.logs) if usb else []}

    @app.post("/api/device/command")
    async def device_command(request: Request):
        usb = getattr(app.state, "usb", None)
        if usb is None: raise HTTPException(503, "The USB connection is not active")
        data = await request.json()
        kind = data.get("kind")
        if kind == "capture": command = "DDCAPTURE"
        elif kind == "navigate" and data.get("page") in {"home", "agents", "apps", "notices", "system", "settings", "standby", "homelab", "calibration"}: command = "DDNAV " + data["page"]
        elif kind in {"sleep", "restart"}: command = "DD" + kind.upper()
        elif kind == "tap" and type(data.get("x")) is int and type(data.get("y")) is int and 0 <= data["x"] < 800 and 0 <= data["y"] < 480: command = f'DDTOUCH {data["x"]} {data["y"]}'
        else: raise HTTPException(400, "Invalid device command")
        try: return await usb.command(command)
        except Exception as exc: raise HTTPException(503, str(exc))

    @app.get("/api/device/screen.png")
    async def device_screen():
        path = ROOT / "runtime/device-screen.png"
        if not path.exists(): raise HTTPException(404, "No screen capture is available yet")
        return FileResponse(path, media_type="image/png")

    @app.put("/api/favorites")
    async def favorites(body: FavoriteUpdate):
        catalog = {f["id"]: f for f in DEFAULT_FAVORITES}
        if set(body.ids) != set(catalog): raise HTTPException(400, "Choose all twelve shortcuts from the catalog")
        config = [{**catalog[k], "label": body.labels.get(k, catalog[k]["label"]).strip()[:24] or catalog[k]["label"]} for k in body.ids]
        store.db.execute("INSERT OR REPLACE INTO settings VALUES ('favorites',?)", (json.dumps(config),))
        store.db.commit()
        await companion.broadcast()
        return {"ok": True}

    @app.websocket("/ws")
    async def websocket(ws: WebSocket):
        if not same_origin(ws.headers): return await ws.close(code=1008)
        await ws.accept()
        try:
            hello = await asyncio.wait_for(ws.receive_json(), 5)
            if not secrets.compare_digest(str(hello.get("token", "")), companion.token): return await ws.close(code=1008)
            companion.clients.add(ws)
            await ws.send_json(companion.snapshot())
            while True: await ws.receive_text()
        except (WebSocketDisconnect, asyncio.TimeoutError): pass
        finally: companion.clients.discard(ws)

    app.mount("/assets", StaticFiles(directory=ROOT / "web"), name="assets")
    return app


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(create_app(), host="127.0.0.1", port=int(os.environ.get("DESK_DECK_PORT", "8790")), log_level="warning")
