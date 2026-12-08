"""Ephemeral Hermes host helper. Only its filtered metadata leaves the SSH process.

No installation or service change is needed. Production web credentials are read
by its existing Settings class and remain in this process; never serialize them.
The probe never queries messages, previews, prompts, reasoning or tool outputs.
"""
from __future__ import annotations
import concurrent.futures,contextlib,datetime,hashlib,json,os,re,sqlite3,time,urllib.error,urllib.request
from pathlib import Path

WEB='http://127.0.0.1:8152'
DASHBOARD='http://127.0.0.1:9119'
ACTIVE={'queued','running','waiting_for_approval','waiting_for_clarification','stopping'}
TERMINAL={'completed','failed','interrupted','cancelled','stopped','expired'}

class ControlError(ValueError):
    """Only fixed, user-safe validation messages may cross the SSH boundary."""

def epoch(value):
    if isinstance(value,(int,float)) and not isinstance(value,bool):return value if value>946684800 else None
    if isinstance(value,str):
        try:return datetime.datetime.fromisoformat(value.replace('Z','+00:00')).timestamp()
        except (ValueError,TypeError):return None
    return None

def clip(value,limit=80):return str(value or '')[:limit]
def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def owner_live(pid,*,start_ticks=None,acquired_at=None,pid_namespace=None,proc_root=Path('/proc')):
    """Read-only process identity check: reject zombies, PID reuse and namespaces."""
    try:
        pid=int(pid)
        if pid<=0:return False
        root=Path(proc_root);process=root/str(pid)
        raw=(process/'stat').read_text();fields=raw[raw.rfind(')')+1:].split()
        if fields[0] in {'Z','X'}:return False
        current=int(fields[19])
        if start_ticks is not None:return current==int(start_ticks)
        if acquired_at is None or pid_namespace is None:return False
        if os.readlink(process/'ns/pid')!='pid:['+str(pid_namespace)+']':return False
        boot=next(int(line.split()[1]) for line in (root/'stat').read_text().splitlines() if line.startswith('btime '))
        # Linux ledger stores start ticks; turn leases store only acquisition
        # time. A live owner must predate that acquisition, in the same namespace.
        return boot+current/os.sysconf('SC_CLK_TCK')<=float(acquired_at)
    except (OSError,ValueError,TypeError,IndexError,StopIteration):return False

def live_lease(row,now=None,proc_root=Path('/proc')):
    now=time.time() if now is None else now
    if not epoch(row.get('expires_at')) or row['expires_at']<=now:return None
    holder=str(row.get('holder') or '')
    pid=re.search(r'(?:^|:)pid=(\d+)(?=:|$)',holder);namespace=re.search(r'(?:^|:)pidns=(\d+)(?=:|$)',holder)
    if not pid or not namespace or not owner_live(pid[1],acquired_at=row.get('acquired_at'),pid_namespace=namespace[1],proc_root=proc_root):return None
    platform=re.search(r'(?:^|:)platform=([A-Za-z0-9_-]+)(?=:|$)',holder)
    return {'active':True,'acquired_at':epoch(row.get('acquired_at')),'expires_at':epoch(row.get('expires_at')),
            'platform':platform[1] if platform else 'gateway','turn_key':digest([holder,row.get('acquired_at')])[:20]}

class Context:
    def __init__(self,config=None):
        self.config=config or {}
        from app.config import get_settings
        from app.auth import SessionSigner,COOKIE_NAME
        self.settings=get_settings()
        cookie=SessionSigner(self.settings.session_secret,self.settings.session_max_age).issue()
        self.web_headers={'Cookie':COOKIE_NAME+'='+cookie,'X-Hermes':'1'}

    def request(self,method,path,*,profile='default',core=False,dashboard=False,body=None,timeout=3):
        if core:
            base=self.settings.hermes_url.rstrip('/')
            prefix='' if profile=='default' else '/p/'+profile
            headers={'Authorization':'Bearer '+self.settings.profile_key(profile)}
            url=base+prefix+path
        else:headers=self.web_headers;url=self.config.get('dashboard_url' if dashboard else 'web_url',DASHBOARD if dashboard else WEB).rstrip('/')+path
        data=json.dumps(body).encode() if body is not None else None
        if data is not None:headers={**headers,'Content-Type':'application/json'}
        request=urllib.request.Request(url,data=data,headers=headers,method=method)
        with urllib.request.urlopen(request,timeout=timeout) as response:
            if response.status==204:return {}
            raw=response.read(1024*1024)
            return json.loads(raw) if raw else {}

def session_rows(context):
    """Explicit SQL column allowlist; no SELECT * or transcript table access."""
    sessions=[];admissions={}
    for profile in context.settings.hermes_profiles:
        if not context.settings.profile_key(profile):continue
        path=context.settings.profile_home(profile)/'state.db'
        if not path.exists():continue
        try:
            with contextlib.closing(sqlite3.connect(f'file:{path}?mode=ro',uri=True,timeout=.25)) as db:
                db.row_factory=sqlite3.Row
                active=db.execute("SELECT target_session_id,request_id,status,generation FROM session_admissions WHERE status IN ('queued','started') ORDER BY seq DESC LIMIT 16").fetchall()
                latest=db.execute('SELECT target_session_id,request_id,status,generation FROM session_admissions ORDER BY seq DESC LIMIT 96').fetchall()
                for row in latest:
                    key=(profile,row['target_session_id'])
                    if key not in admissions:admissions[key]=dict(row)
                leases={}
                try:
                    for lease in db.execute('SELECT conversation_id,holder,acquired_at,expires_at FROM session_turn_leases WHERE expires_at>? LIMIT 32',(time.time(),)):
                        verified=live_lease(dict(lease))
                        if verified:leases[lease['conversation_id']]=verified
                except sqlite3.Error:pass
                active_ids=list(dict.fromkeys([row['target_session_id'] for row in active]+list(leases)))
                fields='id,title,source,model,billing_provider,parent_session_id,started_at,ended_at,end_reason,last_activity_at,message_count,tool_call_count,input_tokens,output_tokens,cwd'
                # Active rows precede recent history even during long tool calls.
                priority='CASE WHEN id IN ('+','.join('?' for _ in active_ids)+') THEN 0 ELSE 1 END,' if active_ids else ''
                rows=db.execute('SELECT '+fields+' FROM sessions WHERE COALESCE(hidden,0)=0 AND COALESCE(archived,0)=0 ORDER BY '+priority+' COALESCE(last_activity_at,started_at) DESC LIMIT 12',active_ids).fetchall()
                sessions.extend({**dict(row),'profile':profile,'lease':leases.get(row['id'])} for row in rows)
        except (OSError,sqlite3.Error):continue
    sessions.sort(key=lambda s:(not s.get('lease') and ((s['profile'],s['id']) not in admissions or admissions[(s['profile'],s['id'])]['status'] not in {'queued','started'}),-(epoch(s.get('last_activity_at')) or epoch(s.get('started_at')) or 0)))
    return sessions[:24],admissions

def safe_run(raw,admission):
    """Run status is a metadata endpoint; never emit output/error/approval text."""
    state=clip(raw.get('status'),40)
    approval=raw.get('approval')
    return {'id':clip(admission.get('request_id'),100),'state':state,'origin':'api',
            'at':epoch(raw.get('updated_at')),'started_at':epoch(raw.get('created_at')),
            'last_event':clip(raw.get('last_event'),60),'generation':admission.get('generation'),
            'needs_review':state in {'waiting_for_approval','waiting_for_clarification'} or bool(approval),
            'model':clip(raw.get('model'),90)}

def cron_execution_rows(context,raw_jobs):
    """Separate cron ownership ledger, read-only and checked against live PIDs."""
    names={(j.get('profile'),str(j.get('id'))):clip(j.get('name') or j.get('id'),100) for j in raw_jobs if isinstance(j,dict)}
    profiles_with_jobs={key[0] for key in names};sessions=[];verified=True;unknown=0;checked=0
    for profile in context.settings.hermes_profiles:
        path=context.settings.profile_home(profile)/'cron'/'executions.db'
        if not path.exists():
            if profile in profiles_with_jobs:verified=False
            continue
        try:
            with contextlib.closing(sqlite3.connect(f'file:{path}?mode=ro',uri=True,timeout=.25)) as db:
                db.row_factory=sqlite3.Row
                rows=db.execute("SELECT id,job_id,pid,process_started_at,status,claimed_at,started_at,progress_at FROM executions WHERE status IN ('claimed','running') ORDER BY claimed_at DESC LIMIT 32").fetchall()
                checked+=1
                for row in rows:
                    if row['process_started_at'] is None or not owner_live(row['pid'],start_ticks=row['process_started_at']):
                        unknown+=1;continue
                    started=epoch(row['started_at']) or epoch(row['claimed_at'])
                    phase='queued' if row['status']=='claimed' else 'running'
                    sessions.append({'id':'cron-'+str(row['id']),'profile':profile,'title':names.get((profile,str(row['job_id'])),'Scheduled job'),
                        'source':'cron','last_activity_at':epoch(row['progress_at']) or started,'started_at':started,
                        'run':{'id':str(row['id']),'state':phase,'origin':'cron','at':epoch(row['progress_at']) or started,'started_at':started},
                        'cron_job_id':str(row['job_id'])})
        except (OSError,sqlite3.Error):verified=False
    return sessions,verified and checked>0,unknown

def job_metadata(raw):
    profile=clip(raw.get('profile'),30);identifier=clip(raw.get('id'),80)
    entity='job:'+digest([profile,identifier])[:12]
    name=clip(raw.get('name') or identifier,44)
    job={'id':entity,'name':name,'label':name,'profile':profile,'enabled':bool(raw.get('enabled')),
         'paused':bool(raw.get('paused')),'next_run':epoch(raw.get('next_run_at')),
         'last_run':epoch(raw.get('last_run_at')),'last_state':clip(raw.get('last_status'),20),
         'failure_count':int(raw.get('failure_streak') or 0),'actions':[]}
    signature=digest([profile,identifier,name,job['enabled'],job['paused'],raw.get('schedule_display')])
    actions=[]
    kinds=['cron_resume'] if job['paused'] else ['cron_run','cron_pause'] if job['enabled'] else []
    for kind in kinds:
        label={'cron_run':'Run once','cron_pause':'Pause','cron_resume':'Resume'}[kind]
        remote={'kind':kind,'profile':profile,'job_id':identifier,'expected':signature}
        target=digest(remote)[:20]
        action={'target':target,'label':label,'kind':kind,'entity_id':entity,'description':label+' · '+name,'_remote':remote}
        actions.append(action);job['actions'].append({'id':target,'label':label})
    return job,actions

def collect(context):
    now=time.time();errors=[]
    def optional(path,**kwargs):
        try:return context.request('GET',path,**kwargs)
        except Exception:return None
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        health_future=pool.submit(optional,'/api/health')
        cron_future=pool.submit(optional,'/api/cron')
        model_future=pool.submit(optional,'/api/model/info',dashboard=True,timeout=2)
        rows,admissions=session_rows(context)
        health=health_future.result();raw_jobs=cron_future.result();model_raw=model_future.result()
    api_connected=isinstance(health,dict) and health.get('hermes')=='ok'
    if not api_connected:errors.append('Hermes API unavailable')
    if not isinstance(raw_jobs,list):raw_jobs=[];errors.append('Scheduled jobs unavailable')
    jobs=[];actions=[]
    for raw in raw_jobs:
        if not isinstance(raw,dict) or raw.get('profile') not in context.settings.hermes_profiles:continue
        if not re.fullmatch(r'[A-Za-z0-9_.-]{1,80}',str(raw.get('id') or '')):continue
        job,controls=job_metadata(raw);jobs.append(job);actions.extend(controls)
    cron_sessions,cron_verified,cron_unknown=cron_execution_rows(context,raw_jobs)
    if not cron_verified:errors.append('Cron execution coverage incomplete')
    sessions=[]
    def session_meta(row):
        profile=row['profile'];admission=admissions.get((profile,row['id']));run=None
        if admission and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}',str(admission.get('request_id') or '')):
            raw=optional('/v1/runs/'+admission['request_id'],profile=profile,core=True,timeout=1.2)
            if isinstance(raw,dict) and raw.get('status') in ACTIVE|TERMINAL|{'unknown'}:run=safe_run(raw,admission)
        result={k:row.get(k) for k in ['id','profile','title','source','model','billing_provider','parent_session_id','started_at','ended_at','end_reason','last_activity_at','message_count','tool_call_count','input_tokens','output_tokens','cwd']}
        result['run']=run;result['lease']=row.get('lease')
        if admission and run is None:result['run_unconfirmed']=admission['status'] in {'queued','started'}
        return result
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:sessions=list(pool.map(session_meta,rows[:16]))
    sessions=cron_sessions+sessions
    sessions.sort(key=lambda s:(not (s.get('lease') or (s.get('run') or {}).get('state') in ACTIVE),-(epoch((s.get('run') or {}).get('at')) or epoch(s.get('last_activity_at')) or 0)))
    connected=bool(api_connected or rows or cron_verified)
    for session in sessions:
        run=session.get('run')
        if not run or run.get('origin')!='api' or run['state'] not in ACTIVE:continue
        entity='hermes:'+session['profile']+':'+session['id']
        remote={'kind':'run_stop','profile':session['profile'],'run_id':run['id'],'session_id':session['id'],'generation':run['generation']}
        actions.append({'target':digest(remote)[:20],'label':'Stop run','kind':'run_stop','entity_id':entity,'description':'Stop this Hermes run','_remote':remote})
    model={'name':clip((model_raw or {}).get('model'),90) or None,'provider':clip((model_raw or {}).get('provider'),40) or None,'context':(model_raw or {}).get('effective_context_length') or None}
    return {'connected':connected,'api_connected':api_connected,'observed_at':now,'version':clip((health or {}).get('version'),24),
            'errors':errors,'sessions':sessions,'jobs':jobs,'model':model,'actions':actions,
            'cron_verified':cron_verified,'cron_unknown':cron_unknown,
            'coverage':'API runs + cron executions + validated turn leases; other channels unconfirmed',
            'capabilities':{'cron':not any('Scheduled' in x for x in errors),'stop':api_connected,'approval':False}}

def perform(context,request):
    action=request.get('action')
    if not isinstance(action,dict):raise ControlError('Invalid action')
    fresh=collect(context)
    if not fresh['connected']:raise ControlError('Hermes is unavailable')
    match=next((a for a in fresh['actions'] if a['_remote']==action),None)
    if not match:raise ControlError('State changed. Review this action again.')
    kind=action['kind'];profile=action['profile']
    if kind in {'cron_run','cron_pause','cron_resume'}:
        op={'cron_run':'run','cron_pause':'pause','cron_resume':'resume'}[kind]
        context.request('POST','/api/cron/'+profile+'/'+action['job_id']+'/'+op,timeout=10)
    elif kind=='run_stop':context.request('POST','/v1/runs/'+action['run_id']+'/stop',profile=profile,core=True,timeout=8)
    else:raise ControlError('Action unavailable')
    return {'ok':True,'message':{'cron_run':'Scheduled job run requested','cron_pause':'Scheduled job paused','cron_resume':'Scheduled job resumed','run_stop':'Run stop requested'}[kind]}

def main(request=None):
    request=request or {'op':'snapshot'}
    try:
        context=Context(request.get("config"))
        if request.get('op')=='snapshot':result={'ok':True,'data':collect(context)}
        elif request.get('op')=='confirm':result=perform(context,request)
        else:raise ControlError('Unknown operation')
    except ControlError as exc:result={'ok':False,'error':str(exc)[:100]}
    except urllib.error.HTTPError as exc:result={'ok':False,'error':'No result received. Check Hermes before trying again.' if exc.code in {502,503,504} and request.get('op')=='confirm' else 'Hermes rejected the request (HTTP '+str(exc.code)+')'}
    except Exception:result={'ok':False,'error':'No result received. Check Hermes before trying again.' if request.get('op')=='confirm' else 'Hermes connection or request failed'}
    print(json.dumps(result,ensure_ascii=False,separators=(',',':')))

if __name__=='__main__':main()
