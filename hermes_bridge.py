"""Hermes production metadata and deliberate controls over the existing remote host SSH.

The remote helper authenticates locally in memory. Credentials, conversations,
reasoning and tool outputs never enter this companion or its USB snapshots.
"""
from __future__ import annotations
import asyncio,contextlib,copy,hashlib,json,math,secrets,time
from pathlib import Path

ROOT=Path(__file__).resolve().parent
from deck_config import CONFIG
import shlex
OPEN_URL=CONFIG['hermes']['web_url'].rstrip('/')+'/'
JOBS_PER_PAGE=6
LABELS={'queued':'Queued','running':'Running','waiting_for_approval':'Needs approval',
        'waiting_for_clarification':'Needs input','stopping':'Stopping','completed':'Completed',
        'failed':'Failed','interrupted':'Interrupted','cancelled':'Cancelled','stopped':'Stopped','expired':'Expired'}

def _text(value,limit=80):return str(value or '')[:limit]
def _number(value):return value if isinstance(value,(int,float)) and not isinstance(value,bool) else None

def normalize_session(raw,observed_at,connected=True):
    profile=_text(raw.get('profile'),30) or 'default';sid=_text(raw.get('id'),80)
    identifier='hermes:'+profile+':'+sid
    run=raw.get('run') or {};status=_text(run.get('state'),40);lease=raw.get('lease') or {}
    lease_active=bool(lease.get('active') and (_number(lease.get('expires_at')) or 0)>observed_at)
    if lease_active and status not in {'queued','running','stopping','waiting_for_approval','waiting_for_clarification'}:
        # The latest API admission may be an older completed web turn, while a
        # current desktop turn owns the lease. Do not reuse that old run's state.
        run={};status=''
    if status in {'queued','running','stopping'}:state='working'
    elif status in {'waiting_for_approval','waiting_for_clarification'}:state='blocked'
    elif status=='completed':state='done'
    elif status in {'failed','expired'}:state='error'
    elif status in {'cancelled','stopped','interrupted'}:state='idle'
    elif lease_active:state='working'
    elif raw.get('run_unconfirmed'):state='unknown'
    elif raw.get('end_reason') in {'completed','done'}:state='done'
    elif raw.get('end_reason') in {'error','failed'}:state='error'
    else:state='unknown'
    phase=LABELS.get(status,'Active '+_text(lease.get('platform'),24)+' turn' if lease_active else 'API activity unconfirmed')
    if not connected:state='disconnected';phase='Hermes disconnected'
    activity=_number(run.get('at')) or _number(raw.get('last_activity_at')) or _number(raw.get('started_at'))
    input_tokens=_number(raw.get('input_tokens'));output_tokens=_number(raw.get('output_tokens'))
    tokens=int(input_tokens+output_tokens) if input_tokens is not None and output_tokens is not None else None
    timeline=[]
    # A polled run event is associated with this exact run; no previous-turn
    # operation log is reused to populate current activity.
    if status and run.get('at'):
        timeline=[{'label':LABELS.get(status,'Reported run state'),'state':status,'at':run['at']}]
    elif lease_active:
        timeline=[{'label':'Turn owner verified','state':'working','at':lease['acquired_at']}]
    cwd=_text(raw.get('cwd'),160);project=Path(cwd).name if cwd else profile
    return {'id':identifier,'address':identifier,'provider':'hermes-remote','agent':'hermes','name':'Hermes',
            'is_agent':True,'is_test':False,'state':state,'state_label':phase,'machine':'hermes-host',
            'title':_text(raw.get('title'),110) or 'Hermes · '+profile,'where':project,'cwd':cwd,
            'profile':profile,'run_id':_text(run.get('id'),100) if run.get('origin')=='api' else None,
            'parent_thread_id':'hermes:'+profile+':'+_text(raw['parent_session_id'],80) if raw.get('parent_session_id') else None,
            'turn':run.get('generation') or lease.get('turn_key') or 0,'turn_id':run.get('id') or lease.get('turn_key'),'status_ms':activity*1000 if activity else None,
            'capabilities':['open_client'] if connected else [],'phase':phase,'message':phase,
            'last_activity':activity,'observed_at':observed_at,'started_at':_number(run.get('started_at')) or (_number(lease.get('acquired_at')) if lease_active else None),
            'activity_source':run.get('origin') if run.get('origin') in {'api','cron'} else 'turn_lease' if lease_active else 'unconfirmed',
            'recent':state in {'working','blocked','error','unknown'} or activity is None or time.time()-activity<86400,
            'progress':None,'block_kind':'approval' if status=='waiting_for_approval' else 'input' if status=='waiting_for_clarification' else '',
            'context_percent':None,'tokens':tokens,'usage_scope':'session','timeline':timeline,'source_label':'Hermes · Hermes host'}

class Hermes:
    def __init__(self):
        self.data={'connected':False,'observed_at':None,'version':None,'jobs':[],'sessions':[],
                   'actions':[],'model':{'name':None,'provider':None,'context':None},'errors':[]}
        self.error='Waiting for Hermes';self.job_page=0;self.challenges={};self.wakeup=asyncio.Event()
        self.lock=asyncio.Lock()

    async def _request(self,payload):
        if not CONFIG['hermes']['enabled']:raise ValueError('Hermes integration is disabled')
        payload={**payload,'config':{k:CONFIG['hermes'][k] for k in ('web_url','dashboard_url')}}
        source=(ROOT/'tools/hermes_probe.py').read_text()
        guard="\nif __name__=='__main__':main()\n"
        if source.count(guard)!=1:raise RuntimeError('Hermes helper entry point changed')
        source=source.replace(guard,'\n')+'\nmain('+repr(payload)+')\n'
        proc=await asyncio.create_subprocess_exec('/usr/bin/ssh','-o','BatchMode=yes','-o','ConnectTimeout=4',
            '-o','ServerAliveInterval=3','-o','ServerAliveCountMax=1',CONFIG['hermes']['ssh_alias'],
            'cd '+shlex.quote(CONFIG['hermes']['backend_dir'])+' && '+shlex.quote(CONFIG['hermes']['python'])+' -',
            stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL)
        try:out,_=await asyncio.wait_for(proc.communicate(source.encode()),25 if payload.get('op')=='confirm' else 16)
        except BaseException:
            with contextlib.suppress(ProcessLookupError):proc.kill()
            await proc.wait();raise
        if proc.returncode or len(out)>180000:raise RuntimeError('Hermes connection failed')
        try:response=json.loads(out)
        except (ValueError,UnicodeError):raise RuntimeError('Hermes metadata unavailable') from None
        if not isinstance(response,dict):raise RuntimeError('Hermes metadata unavailable')
        return response

    async def refresh(self):
        if not CONFIG["hermes"]["enabled"]:
            self.error="Hermes integration disabled";return
        async with self.lock:
            try:
                response=await self._request({'op':'snapshot'})
                if not response.get('ok') or not isinstance(response.get('data'),dict):raise RuntimeError('Hermes unavailable')
                self.data=response['data'];self.error=' · '.join(self.data.get('errors') or []) or None
            except asyncio.CancelledError:raise
            except Exception:self.data={**self.data,'connected':False};self.error='Hermes host or Hermes unavailable. Retrying.'
            self._prune()

    def connected(self):
        stamp=self.data.get('observed_at')
        return bool(self.data.get('connected') and isinstance(stamp,(int,float)) and time.time()-stamp<30)

    def sessions(self):
        return [normalize_session(s,self.data.get('observed_at'),self.connected()) for s in self.data.get('sessions',[]) if s.get('id')][:16]

    def _all_actions(self):
        return self.data.get('actions',[]) if self.connected() else []

    def paginate(self,target):
        if not str(target).isdigit():raise ValueError('Invalid Hermes jobs page')
        self.job_page=max(0,min(int(target),max(1,math.ceil(len(self.data.get('jobs',[]))/JOBS_PER_PAGE))-1))

    def snapshot(self):
        connected=self.connected();sessions=self.sessions();all_jobs=self.data.get('jobs',[])
        pages=max(1,math.ceil(len(all_jobs)/JOBS_PER_PAGE));self.job_page=min(self.job_page,pages-1)
        jobs=copy.deepcopy(all_jobs[self.job_page*JOBS_PER_PAGE:(self.job_page+1)*JOBS_PER_PAGE]);owners={j['id'] for j in jobs}
        owners.update(s['id'] for s in sessions if s['state'] in {'working','blocked'})
        actions=[{k:a.get(k) for k in ['target','label','kind','entity_id','description']} for a in self._all_actions() if a.get('entity_id') in owners]
        if not connected:
            for j in jobs:j['actions']=[]
        upcoming=sorted((j for j in all_jobs if j.get('enabled') and not j.get('paused') and j.get('next_run')),key=lambda j:j['next_run'])
        next_job={k:upcoming[0].get(k) for k in ['id','name','label','profile','next_run','last_state']} if upcoming else None
        events=sorted([{'at':e['at'],'label':e['label'],'state':e['state'],'session_id':s['id']} for s in sessions for e in s['timeline'] if e.get('at')],key=lambda e:e['at'],reverse=True)[:6]
        counts={'total':len(sessions),'working':sum(s['state']=='working' for s in sessions),'queued':sum(s['phase']=='Queued' for s in sessions),
                'blocked':sum(s['state']=='blocked' for s in sessions),'error':sum(s['state']=='error' for s in sessions),
                'unknown':sum(s['state']=='unknown' for s in sessions),'idle':sum(s['state']=='idle' for s in sessions),
                'done':sum(s['state']=='done' for s in sessions),'disconnected':sum(s['state']=='disconnected' for s in sessions),
                'cron_total':len(all_jobs),'cron_failed':sum(bool(j.get('failure_count') or j.get('last_state')=='error') for j in all_jobs),'cron_paused':sum(bool(j.get('paused')) for j in all_jobs)}
        counts['active']=counts['working']+counts['blocked']
        counts['api_active']=sum(s['activity_source']=='api' and s['state'] in {'working','blocked'} for s in sessions)
        counts['cron_active']=sum(s['activity_source']=='cron' and s['state'] in {'working','blocked'} for s in sessions)
        counts['turn_active']=sum(s['activity_source']=='turn_lease' and s['state'] in {'working','blocked'} for s in sessions)
        counts['cron_unknown']=int(self.data.get('cron_unknown') or 0)
        result={'connected':connected,'observed_at':self.data.get('observed_at'),'version':self.data.get('version'),
                'error':self.error,'counts':counts,'jobs':jobs,'actions':actions,'events':events,
                'model':self.data.get('model') or {'name':None,'provider':None,'context':None},
                'job_page':self.job_page,'job_pages':pages,'job_count':len(all_jobs),'next_job':next_job,
                'capabilities':self.data.get('capabilities',{}),'api_connected':bool(self.data.get('api_connected')),
                'cron_verified':bool(self.data.get('cron_verified')),
                'coverage':self.data.get('coverage','API runs only; other channels unconfirmed')}
        # Keep USB metadata predictable. Optional event history/descriptions yield
        # first; the page and exact action identities remain complete.
        if len(json.dumps(result,ensure_ascii=False,separators=(',',':')).encode())>5000:
            result['events']=result['events'][:2]
            for action in actions:action['description']=action['label']
        return result

    def open_url(self,target=None):
        if target and not any(s['id']==target for s in self.sessions()):raise ValueError('Hermes session is no longer available')
        return OPEN_URL

    def _prune(self):
        now=time.time();self.challenges={k:v for k,v in self.challenges.items() if v['expires']>now}

    def prepare(self,target):
        self._prune()
        if not self.connected():raise ValueError('Reconnect Hermes before using controls')
        action=next((a for a in self._all_actions() if a.get('target')==target),None)
        if not action or '_remote' not in action:raise ValueError('This control is no longer available')
        token=secrets.token_hex(16);title=_text(action.get('description') or action.get('label'),110)
        self.challenges[token]={'expires':time.time()+30,'action':copy.deepcopy(action['_remote']),'kind':action['kind'],'title':title}
        return {'confirmation':token,'title':title,'description':'Only this Hermes job or run on Hermes host is affected. Confirmation expires in 30 seconds.',
                'host':'Hermes host · Hermes production','confirmation_kind':action['kind']}

    async def confirm(self,token):
        request=self.challenges.pop(token,None)
        if not request or request['expires']<time.time():raise ValueError('Confirmation expired. Review the Hermes action again.')
        if not self.connected():raise ValueError('Hermes is unavailable. Review the action again.')
        try:response=await self._request({'op':'confirm','action':request['action']})
        except asyncio.CancelledError:raise
        except Exception:raise ValueError('No result received. Check Hermes before trying again.') from None
        self.wakeup.set()
        if not response.get('ok'):raise ValueError(_text(response.get('error'),100) or 'Hermes could not complete the request')
        return _text(response.get('message'),120) or 'Hermes request accepted'

HermesBridge=Hermes
