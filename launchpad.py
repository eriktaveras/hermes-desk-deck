"""Named workspace launch recipes and explicitly reviewed macOS Shortcuts."""
from __future__ import annotations
import asyncio, hashlib, secrets, time
from deck_config import CONFIG

EXTRA_APPS = [
    {"id":"capcut","label":"CapCut","kind":"app","target":"com.lemon.lvoverseas"},
    {"id":"obsidian","label":"Obsidian","kind":"app","target":"md.obsidian"},
    {"id":"slack","label":"Slack","kind":"app","target":"com.tinyspeck.slackmacgap"},
    {"id":"tailscale","label":"Tailscale","kind":"app","target":"io.tailscale.ipn.macsys"},
    {"id":"shortcuts","label":"Shortcuts","kind":"app","target":"com.apple.shortcuts"},
    {"id":"activity","label":"Activity Monitor","kind":"app","target":"com.apple.ActivityMonitor"},
]
# Recipes only open named apps or existing catalog links. They never start agents,
# recordings, deployments or remote commands.
WORKFLOWS = [
    {"id":"agent-desk","label":"Agent desk","icon":"herdr","steps":[("app","herdr"),("app","hermes"),("app","claude")],"description":"Herdr + Hermes + Claude"},
    {"id":"dev-desk","label":"Dev workspace","icon":"vscode","steps":[("app","vscode"),("app","terminal"),("app","project")],"description":"VS Code + Ghostty + project"},
    {"id":"local-ai","label":"Local AI","icon":"ollama","steps":[("app","ollama"),("service","ai")],"description":"Ollama + Open WebUI"},
    {"id":"lab-ops","label":"Homelab ops","icon":"lab_status","steps":[("dashboard","homelab"),("service","status"),("service","n8n")],"description":"NetOps + Uptime + n8n"},
    {"id":"creator-desk","label":"Creator desk","icon":"obs","steps":[("app","obs"),("app","capcut"),("app","downloads")],"description":"OBS + CapCut + Downloads"},
    {"id":"notes-desk","label":"Notes & research","icon":"obsidian","steps":[("app","obsidian"),("app","chrome")],"description":"Obsidian + Chrome"},
]

class Launchpad:
    def __init__(self, runner):
        self.runner=runner; self.shortcuts=[]; self.available=False; self.checked_at=0
        self.challenges={}; self.job=None; self.task=None; self.refresh_lock=asyncio.Lock()

    async def refresh(self):
        if not CONFIG["shortcuts"]["enabled"]:return
        async with self.refresh_lock:
            try:
                output=await self.runner('/usr/bin/shortcuts','list',timeout=8)
                names=list(dict.fromkeys(n for n in output.splitlines() if n.strip() and len(n.encode())<=180))[:48]
                self.shortcuts=[{'id':hashlib.sha256(n.encode()).hexdigest()[:24],'label':n} for n in names]
                self.available=True
            except asyncio.CancelledError: raise
            except Exception: self.available=False
            self.checked_at=time.time()

    def snapshot(self):
        return {'apps':EXTRA_APPS,'workflows':[{k:v for k,v in f.items() if k!='steps'} for f in WORKFLOWS],
                'shortcuts':self.shortcuts,'available':self.available,'job':self.job}

    def prepare(self, identifier):
        if not self.available:raise ValueError('macOS Shortcuts is unavailable')
        shortcut=next((s for s in self.shortcuts if s['id']==identifier),None)
        if not shortcut:raise ValueError('This shortcut is no longer available')
        if self.job and self.job['state']=='running':raise ValueError('A shortcut is already running')
        now=time.time(); self.challenges={t:v for t,v in self.challenges.items() if v['expires']>now}
        token=secrets.token_hex(16);self.challenges[token]={**shortcut,'expires':now+30}
        return token,shortcut['label']

    async def confirm(self, token):
        challenge=self.challenges.pop(token,None)
        if not challenge or challenge['expires']<time.time():raise ValueError('Review this shortcut again; the confirmation expired')
        if self.job and self.job['state']=='running':raise ValueError('A shortcut is already running')
        await self.refresh()
        if not self.available or not any(s=={'id':challenge['id'],'label':challenge['label']} for s in self.shortcuts):
            raise ValueError('The shortcut changed or is unavailable. Review it again.')
        self.job={'id':challenge['id'],'label':challenge['label'],'state':'running','message':'Running on your Mac'}
        self.task=asyncio.create_task(self._run(challenge['label']))

    async def _run(self, name):
        try:
            # Each exact name is one subprocess argument, never shell text. Output
            # may contain user data; it is discarded, never sent to the panel.
            await self.runner('/usr/bin/shortcuts','run',name,timeout=300)
            self.job={**self.job,'state':'completed','message':'Completed on your Mac'}
        except asyncio.CancelledError:raise
        except Exception:
            self.job={**self.job,'state':'failed','message':'Could not finish. Check Shortcuts on your Mac.'}

    async def close(self):
        if self.task:
            self.task.cancel();await asyncio.gather(self.task,return_exceptions=True)
