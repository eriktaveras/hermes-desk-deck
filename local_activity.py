"""Best-effort, read-only adapter for local Codex rollout lifecycle metadata.

Not a public API. Never writes into Codex state or copies conversation text.
Partial JSONL records are retained until complete. Unknown activity expires rather
than being reported as a successful completion.
"""
from datetime import datetime
import json
from pathlib import Path
import re
import time

def outcome(payload):
    """Only explicit structured exit/error metadata confirms a tool outcome."""
    raw=payload.get('output')
    if isinstance(raw,str):
        try: raw=json.loads(raw)
        except (ValueError,TypeError): return 'finished'
    if isinstance(raw,dict):
        code=raw.get('exit_code')
        if type(code) is int: return 'ok' if code==0 else 'error'
        if raw.get('isError') is True: return 'error'
    return 'finished'

LABELS = {'thinking':'Thinking', 'reading':'Reading files', 'editing':'Editing files',
          'testing':'Running tests', 'building':'Building', 'searching':'Searching',
          'running':'Using tools', 'waiting':'Waiting for input', 'done':'Completed'}


def timestamp(value):
    try:
        return datetime.fromisoformat(value.replace('Z','+00:00')).timestamp()
    except (ValueError, TypeError, AttributeError):
        return 0


def classify(name, source=''):
    """Only tool names and literal command names; never executes inspected input."""
    names = {name.lower()}
    if name in ('exec', 'functions.exec'):
        names.update(x.lower() for x in re.findall(r'tools\.([\w]+)\s*\(',source))
    joined=' '.join(names)
    if 'apply_patch' in joined:
        return 'editing'
    if any(s in joined for s in ('request_user_input','approval')):
        return 'waiting'
    if any(s in joined for s in ('search','web__run','browse')):
        return 'searching'
    if any(s in joined for s in ('read_file','view_image')):
        return 'reading'
    # A literal cmd is optional. Avoid treating arbitrary tool output or prose as commands.
    command=''
    if isinstance(source,str) and name not in ('exec','functions.exec'):
        try:
            args=json.loads(source)
            command=args.get('cmd','') if isinstance(args,dict) else ''
        except ValueError:
            pass
    elif isinstance(source,str):
        match=re.search(r'\bcmd"?\s*:\s*("(?:[^"\\]|\\.)*")',source)
        if match:
            try: command=json.loads(match.group(1))
            except ValueError: pass
    if isinstance(command,str):
        if re.search(r'\b(pytest|unittest|ctest)\b|\b(npm|pnpm|cargo)\s+(run\s+)?test\b',command):
            return 'testing'
        if re.search(r'\bidf\.py\s+build\b|\b(npm|pnpm|cargo)\s+(run\s+)?build\b|\b(cmake|ninja|make)\b',command):
            return 'building'
        if re.match(r'\s*(cat|rg|ls|head|tail|find|sed|git\s+(diff|status|show))\b',command):
            return 'reading'
    return 'running'


def token_usage(value):
    """Keep reported counters separate from context occupancy; missing stays unknown."""
    if not isinstance(value,dict): return {}
    keys={'input':'input_tokens','output':'output_tokens','cached':'cached_input_tokens','total':'total_tokens'}
    camel={'input':'inputTokens','output':'outputTokens','cached':'cachedInputTokens','total':'totalTokens'}
    result={}
    for key,field in keys.items():
        count=value.get(field,value.get(camel[key]))
        if isinstance(count,(int,float)) and not isinstance(count,bool) and 0<=count<10**15:
            result[key]=int(count)
    return result


class Session:
    def __init__(self):
        self.id=''; self.cwd=''; self.project='Codex'; self.active=False
        self.started=0; self.updated=0; self.completed=0; self.phase='thinking'
        self.pending={}; self.turn=''; self.failed=False
        self.context_used=None; self.context_at=0
        self.context_tokens=0;self.context_capacity=0
        self.total_usage={};self.last_usage={}
        self.operations=[];self.open_operations={}
        self.parent_thread_id='';self.agent_path='';self.agent_nickname=''

    def close_operations(self,at,status):
        for op in self.open_operations.values():
            op.update(status=status,ended=at,duration=max(0,at-op['started']))
        self.open_operations={}

    def timeline(self):
        return [dict(op) for op in reversed(self.operations)]

    def apply(self,event):
        kind=event.get('type'); p=event.get('payload') or {}
        if not isinstance(p,dict): return
        at=timestamp(event.get('timestamp'))
        if kind=='session_meta':
            self.id=p.get('id','')
            source=p.get('source') or {};sub=source.get('subagent',{}) if isinstance(source,dict) else {}
            spawned=sub.get('thread_spawn',{}) if isinstance(sub,dict) else {}
            if not isinstance(spawned,dict):spawned={}
            for key in ('parent_thread_id','agent_path','agent_nickname'):
                value=p.get(key) or spawned.get(key) or ''
                setattr(self,key,str(value)[:120])
            self.context(p.get('cwd',''))
            return
        if kind=='turn_context':
            self.context(p.get('cwd',''))
            return
        subtype=p.get('type')
        if kind=='event_msg':
            if subtype=='token_count':
                info=p.get('info') or {}
                last=info.get('last_token_usage') or {}
                self.total_usage=token_usage(info.get('total_token_usage'))
                self.last_usage=token_usage(last)
                capacity=info.get('model_context_window')
                used=last.get('total_tokens')
                if isinstance(capacity,(int,float)) and capacity>0 and isinstance(used,(int,float)) and used>=0:
                    self.context_used=min(100,100*used/capacity)
                    self.context_tokens=used;self.context_capacity=capacity
                    self.context_at=at
                return
            if subtype in ('task_started','turn_started'):
                self.close_operations(at,'interrupted')
                self.active=True; self.started=at; self.updated=at
                self.completed=0; self.failed=False; self.pending={}
                self.turn=p.get('turn_id',''); self.phase='thinking'
            elif subtype in ('task_complete','turn_completed','turn_aborted','task_failed'):
                incoming=p.get('turn_id')
                if incoming and self.turn and incoming!=self.turn: return
                self.active=False; self.updated=at; self.completed=at
                self.failed=subtype in ('turn_aborted','task_failed')
                self.phase='waiting' if self.failed else 'done'
                self.close_operations(at,'interrupted' if self.failed else 'finished')
                self.pending={}
            return
        if kind!='response_item': return
        if subtype in ('function_call','custom_tool_call'):
            self.active=True; self.updated=at
            if not self.started: self.started=at
            name=p.get('name','')
            source=p.get('arguments',p.get('input','')) or ''
            if isinstance(source,str):
                if name in ('exec','functions.exec') and 'tools.exec_command' in source:
                    directories=re.findall(r'\bworkdir"?\s*:\s*("(?:[^"\\]|\\.)*")',source)
                    if directories:
                        try: self.context(json.loads(directories[-1]))
                        except ValueError: pass
                elif name not in ('exec','functions.exec'):
                    try:
                        args=json.loads(source)
                        if isinstance(args,dict): self.context(args.get('workdir',''))
                    except ValueError: pass
            phase=classify(name,source if isinstance(source,str) else '')
            self.pending[p.get('call_id',p.get('id',''))]=phase
            identifier=p.get('call_id',p.get('id',''))
            if identifier and identifier not in self.open_operations:
                op={'id':str(identifier)[:100],'activity':phase,'label':LABELS[phase],
                    'started':at,'ended':None,'duration':None,'status':'running','turn_id':self.turn}
                self.operations.append(op)
                self.operations=self.operations[-48:]
                self.open_operations[identifier]=op
                # Bound pathological tools that never return as well as the visible history.
                self.open_operations={k:v for k,v in self.open_operations.items() if v in self.operations}
                self.pending={k:v for k,v in self.pending.items() if k in self.open_operations}
            self.phase=phase
        elif subtype in ('function_call_output','custom_tool_call_output'):
            if not self.active: return
            self.updated=at
            identifier=p.get('call_id',p.get('id',''))
            self.pending.pop(identifier,None)
            op=self.open_operations.pop(identifier,None)
            if op: op.update(status=outcome(p),ended=at,duration=max(0,at-op['started']))
            self.phase=next(reversed(self.pending.values())) if self.pending else 'thinking'
        elif subtype=='reasoning' and self.active:
            # Presence of an event is used; reasoning content is neither copied nor displayed.
            self.updated=at
            if not self.pending: self.phase='thinking'

    def context(self,cwd):
        if not isinstance(cwd,str) or not cwd: return
        self.cwd=cwd
        path=Path(cwd)
        self.project='Workspace' if path==Path.home() else path.name[:32] or 'Codex'


class ActivityObserver:
    def __init__(self,root=None):
        self.root=Path(root) if root else Path.home()/'.codex/sessions'
        self.files={}; self.scanned=0; self.candidates=[]
        self.selection=None
        self.current=None

    def scan(self,now):
        candidates=[]
        # Bound initial work to recent local sessions; do not traverse unrelated directories.
        from datetime import timezone, timedelta
        day=datetime.fromtimestamp(now,timezone.utc)
        for offset in range(3):
            base=self.root/(day-timedelta(days=offset)).strftime('%Y/%m/%d')
            for path in base.glob('rollout-*.jsonl'):
                try:
                    stat=path.stat()
                    if now-stat.st_mtime<24*3600:
                        candidates.append((stat.st_mtime,path))
                except OSError: pass
        self.candidates=[p for _,p in sorted(candidates,reverse=True)[:32]]
        for p in list(self.files):
            if p not in self.candidates: del self.files[p]
        self.scanned=now

    def poll(self,now=None):
        now=time.time() if now is None else now
        if not self.scanned or now-self.scanned>=3: self.scan(now)
        for path in self.candidates:
            try:
                stat=path.stat()
                item=self.files.get(path)
                if item is None or stat.st_size<item['offset'] or stat.st_ino!=item['inode']:
                    session=Session()
                    with path.open('rb') as f:
                        header=f.readline(65536)
                    try: session.apply(json.loads(header))
                    except (ValueError,UnicodeError): pass
                    offset=max(0,stat.st_size-512*1024)
                    if offset:
                        with path.open('rb') as f:
                            f.seek(offset); f.readline(); offset=f.tell()
                    item={'session':session,'offset':offset,'inode':stat.st_ino}
                    self.files[path]=item
                if stat.st_size==item['offset']: continue
                with path.open('rb') as f:
                    f.seek(item['offset'])
                    data=f.read(2*1024*1024)
                end=data.rfind(b'\n')+1
                # Discard a pathological oversized record; never grow an unbounded buffer.
                if not end and len(data)==2*1024*1024:
                    item['offset']+=len(data)
                    continue
                item['offset']+=end
                for line in data[:end].splitlines():
                    try: item['session'].apply(json.loads(line))
                    except (ValueError,UnicodeError,TypeError): continue
            except OSError:
                continue
        sessions=[i['session'] for i in self.files.values()]
        active=[s for s in sessions if s.active and 0<=now-s.updated<180]
        if self.selection:active=[s for s in active if s.id==self.selection]
        if active:
            s=max(active,key=lambda s:s.updated)
            self.current=s
            age=max(0,now-s.updated)
            phase=s.phase if age<45 else 'waiting'
            return {'state':1,'activity':phase,'title':LABELS[phase], 'work_project':s.project,
                    'elapsed':max(0,int(now-s.started)),'age':max(0,now-s.started),
                    'active_count':len(active),'session':s.id,'source':'local-session',
                    'uncertain':age>=45,'turn':s.turn}
        recent=[s for s in sessions if s.completed and 0<=now-s.completed<7]
        if self.selection:recent=[s for s in recent if s.id==self.selection]
        if recent:
            s=max(recent,key=lambda s:s.completed)
            self.current=s
            return {'state':4 if s.failed else 2,'activity':'waiting' if s.failed else 'done',
                    'title':'Interrumpido' if s.failed else 'Listo','work_project':s.project,
                    'elapsed':max(0,int(s.completed-s.started)),'age':max(0,now-s.completed),
                    'active_count':0,'session':s.id,'source':'local-session','uncertain':False,'turn':s.turn}
        selected=next((s for s in sessions if s.id==self.selection),None) if self.selection else None
        self.current=selected if self.selection else (max(sessions,key=lambda s:s.updated) if sessions else None)
        if selected:
            return {'state':0,'activity':'waiting','title':'Sesión fijada',
                    'work_project':selected.project,'session':selected.id,'source':'local-session',
                    'elapsed':0,'age':0,'active_count':0,'uncertain':True,'turn':selected.turn}
        return None

    def timeline(self):
        return self.current.timeline() if self.current else []

    def context_percent(self):
        info=self.context_info()
        return info.get('percent') if info else None

    def context_info(self):
        sessions=[i['session'] for i in self.files.values()]
        if self.selection:sessions=[s for s in sessions if s.id==self.selection]
        available=[s for s in sessions if s.context_used is not None and time.time()-s.context_at<86400]
        active=[s for s in available if s.active and time.time()-s.updated<180]
        if not available: return None
        s=max(active or available,key=lambda s:s.updated)
        return {'percent':s.context_used,'tokens':s.context_tokens,'capacity':s.context_capacity,'sampled_at':s.context_at,'session':s.id,
                'total_usage':s.total_usage,'last_usage':s.last_usage}

    def session_list(self):
        now=time.time()
        sessions=sorted([i['session'] for i in self.files.values() if i['session'].id],key=lambda s:(s.active and now-s.updated<180,s.updated),reverse=True)
        if self.selection: sessions.sort(key=lambda s:s.id!=self.selection)
        return [{'id':s.id,'project':s.project,'label':s.project+' · '+s.id[-6:],
                 'active':s.active and now-s.updated<180,'activity':s.phase,
                 'elapsed':max(0,int((now if s.active else s.completed or s.updated)-s.started)),
                 'context':s.context_used,'updated':s.updated} for s in sessions]
