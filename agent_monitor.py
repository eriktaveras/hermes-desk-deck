"""Read-only, bounded observer for local ChatGPT/Codex lifecycle metadata.

Never sends prompts, resumes threads, or changes the app's state. Local JSONL is
an implementation detail, so stale/incomplete activity remains explicitly unknown.
Conversation and reasoning text are not retained or displayed.
"""
from pathlib import Path
from contextlib import closing
import sqlite3,time
from local_activity import ActivityObserver,LABELS

class LocalMonitor:
    def __init__(self,root=None):
        self.root=Path(root) if root else Path.home()/'.codex'
        self.observer=ActivityObserver(self.root/'sessions')
        self.titles={};self.last_titles=0

    def poll(self):
        now=time.time();self.observer.poll(now)
        if now-self.last_titles>4:
            self.last_titles=now
            try:
                with closing(sqlite3.connect(f'file:{self.root / "state_5.sqlite"}?mode=ro',uri=True,timeout=.2)) as db:
                    self.titles={r[0]:(r[1] or r[2]) for r in db.execute('SELECT id,name,title FROM threads WHERE archived=0 ORDER BY updated_at DESC LIMIT 100')}
            except (OSError,sqlite3.Error):pass
        agents=[]
        # Compaction/continuation can leave multiple rollout files with one thread ID.
        # The latest lifecycle record wins; never count one thread more than once.
        unique={}
        for entry in self.observer.files.values():
            session=entry['session']
            if session.id not in unique or session.updated >= unique[session.id].updated:
                unique[session.id]=session
        for s in unique.values():
            if not s.id or not s.updated:continue
            age=now-s.updated
            # A lack of new events is not proof of completion or a request for input.
            state=('unknown' if age>180 else ('blocked' if s.phase=='waiting' else 'working')) if s.active else ('error' if s.failed else 'done' if s.completed else 'unknown')
            phase=LABELS.get(s.phase,'Working') if age<180 or not s.active else 'Activity not confirmed'
            events=[{'label':op['label'],'state':op['status'],'at':op['started'],'ended_at':op.get('ended'),'turn_id':op.get('turn_id')}
                    for op in s.timeline() if op.get('turn_id')==s.turn and op['started']>=s.started][:4]
            usage=s.last_usage if now-s.context_at<86400 else {}
            context=round(s.context_used) if s.context_used is not None and now-s.context_at<86400 else None
            title=self.titles.get(s.id) or s.project
            if title.startswith('<'):title=s.project
            role=s.agent_path.rsplit('/',1)[-1].replace('_',' ').strip() if s.parent_thread_id else ''
            if role:title=role[:1].upper()+role[1:]
            agents.append({'id':'app:'+s.id,'address':s.id,'provider':'chatgpt','agent':'codex','name':'ChatGPT',
                'is_agent':True,'is_test':False,'state':state,'state_label':state.capitalize(),'machine':'Mac',
                'title':title[:110],'where':s.project,'cwd':s.cwd,'turn':0,'turn_id':s.turn,
                'status_ms':s.updated*1000,'last_activity':s.updated,'capabilities':['focus'],
                'phase':phase,'message':phase,'progress':None,'block_kind':'input' if state=='blocked' else '',
                'started_at':s.started or None,'context_percent':context,'tokens':usage.get('total'),
                'timeline':events,'source_label':'Local activity','observed_at':s.updated,
                'parent_thread_id':'app:'+s.parent_thread_id if s.parent_thread_id else None,'agent_path':s.agent_path,'agent_nickname':s.agent_nickname,
                'context_observed_at':s.context_at or None})
        return sorted(agents,key=lambda a: -a['last_activity'])[:20]
