"""Bounded SSH observation and explicit, narrowly addressed Homelab controls."""
from __future__ import annotations
import asyncio,contextlib,hashlib,json,math,re,shlex,time
from pathlib import Path

from deck_config import CONFIG
HOSTS=CONFIG['homelab'].get('hosts',{}) if CONFIG['homelab']['enabled'] else {}
LABELS={'n8n':'n8n','git':'Forgejo','stats':'Beszel','status':'Uptime Kuma','netops':'NetOps','ai':'Open WebUI','office':'Nextcloud','crm':'CRM','archivo':'Archive','blog':'Ghost','comunidad':'Community','hermes':'Hermes','sign':'DocuSeal','social':'Postiz','soporte':'Chatwoot','vault':'Vaultwarden'}
PRIORITY=['netops','stats','status','n8n','git','ai','office','crm','archivo','blog','hermes','comunidad']

async def process(*args,input=None,timeout=9):
    p=await asyncio.create_subprocess_exec(*args,stdin=asyncio.subprocess.PIPE if input else asyncio.subprocess.DEVNULL,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
    try:out,err=await asyncio.wait_for(p.communicate(input),timeout)
    except BaseException:
        with contextlib.suppress(ProcessLookupError):p.kill()
        await p.wait();raise
    if p.returncode:raise RuntimeError('Remote connection or command failed')
    return out.decode(errors='replace')

def ssh_args(host):
    return ['/usr/bin/ssh','-o','BatchMode=yes','-o','ConnectTimeout=4','-o','ConnectionAttempts=1','-o','ServerAliveInterval=3','-o','ServerAliveCountMax=1',HOSTS[host]['ssh']]

def nas_metrics(raw,previous=None):
    parts={};section=None
    for line in raw.splitlines():
        if line in {'CPU','CORES','MEM','UP','LOAD','HOST','POOL','DOCKER','DOCKER_OK'}:section=line;parts[section]=[]
        elif section:parts[section].append(line)
    if not parts.get('CPU') or not parts.get('MEM'):raise ValueError('Incomplete host metrics')
    values=[int(v) for v in parts['CPU'][0].split()[1:9]];ticks=(sum(values),sum(values[3:5]));cpu=None
    if previous and ticks[0]>previous[0]:cpu=round(100*(1-(ticks[1]-previous[1])/(ticks[0]-previous[0])),1)
    mem={k:int(v.split()[0]) for line in parts['MEM'] if ':' in line for k,v in [line.split(':',1)]}
    avail=mem.get('MemAvailable',mem.get('MemFree',0));total=mem['MemTotal'];used=total-avail
    pools=parts.get('POOL',[]);pool=pools[0].split() if pools else []
    containers=[]
    for line in parts.get('DOCKER',[]):
        v=line.split('\t');v+=['']*(6-len(v))
        if re.fullmatch('[0-9a-f]{12,64}',v[0]):containers.append(dict(zip(['id','name','state','status','image','ports'],v[:6])))
    return {'hostname':''.join(parts.get('HOST',[])),'cpu':cpu,'_ticks':ticks,'cores':int(parts.get('CORES',['0'])[0]),'load':float(parts['LOAD'][0].split()[0]),'uptime':int(float(parts['UP'][0].split()[0])),
      'ram':round(used/total*100,1),'ram_used_gb':round(used/1048576,1),'ram_total_gb':round(total/1048576,1),
      'disk':round(int(pool[2])/int(pool[1])*100,1) if len(pool)>3 and int(pool[1]) else None,'disk_used_gb':round(int(pool[2])/2**30,1) if len(pool)>3 else None,'disk_total_gb':round(int(pool[1])/2**30,1) if len(pool)>3 else None,'disk_label':'ZFS pool',
      'temperature':None,'docker_available':'DOCKER_OK' in parts,'containers':containers,'domains':[]}

class Homelab:
    def __init__(self):
        self.nodes={key:{**value,'online':False,'checked_at':None,'updated':None,'error':'Waiting for first check','containers':[]} for key,value in HOSTS.items()}
        self.selected=next(iter(HOSTS),'');self.page=0;self.service_page=0;self.container_filter='running';self.refreshing=False;self.wakeup=asyncio.Event();self.challenges={};self._refresh_lock=asyncio.Lock()

    async def probe(self,key):
        before=self.nodes[key]
        try:
            source=(Path(__file__).parent/'tools/homelab_probe.py').read_bytes()
            data=json.loads(await process(*ssh_args(key),'python3 -',input=source))
            self.nodes[key]={**HOSTS[key],**data,'online':True,'updated':time.time(),'checked_at':time.time(),'error':None}
        except asyncio.CancelledError:raise
        except Exception:
            self.nodes[key]={**before,'online':False,'checked_at':time.time(),'error':'SSH unavailable. Retrying…'}

    async def refresh(self):
        async with self._refresh_lock:
            self.refreshing=True
            try:await asyncio.gather(*(self.probe(key) for key in HOSTS))
            finally:self.refreshing=False

    def choose(self,target):
        if target not in HOSTS:raise ValueError('Unknown host')
        self.selected=target;self.page=0;self.service_page=0

    def paginate(self,target):
        if not target.isdigit():raise ValueError('Invalid page')
        self.page=max(0,min(int(target),self.page_count()-1))

    def service_paginate(self,target):
        if not target.isdigit():raise ValueError('Invalid page')
        self.service_page=max(0,min(int(target),max(0,math.ceil(len([s for s in self.services() if s['host']==self.selected])/9)-1)))

    def filtered(self):
        rows=self.nodes.get(self.selected,{}).get('containers',[])
        if self.container_filter=='running':return [c for c in rows if c.get('state') in {'running','restarting'}]
        if self.container_filter=='attention':return [c for c in rows if self.attention(c)]
        return rows

    def set_filter(self,target):
        if target not in {'running','attention','all'}:raise ValueError('Unknown container filter')
        self.container_filter=target;self.page=0

    def page_count(self):return max(1,math.ceil(len(self.filtered())/10))

    def fresh(self,node):return bool(node.get('online') and node.get('updated') and time.time()-node['updated']<30)

    def services(self):
        result=[]
        for key,node in self.nodes.items():
            domains=sorted(set(d for d in node.get('domains',[]) if re.fullmatch(r'[a-zA-Z0-9.-]+',d)))
            result.extend({'id':d,'label':LABELS.get(d.split('.')[0],d.split('.')[0].capitalize()),'url':'https://'+d,'host':key,'domain':d,'icon':d.split('.')[0]} for d in domains)
        return result

    def snapshot(self):
        hosts=[]
        for key,n in self.nodes.items():
            containers=n.get('containers',[])
            hosts.append({k:v for k,v in {**n,'online':self.fresh(n),'running':sum(c.get('state')=='running' for c in containers),'container_count':len(containers),'attention':sum(self.attention(c) for c in containers)}.items() if k not in {'containers','domains','_ticks','docker'}})
        current=self.nodes.get(self.selected,{});rows=sorted(self.filtered(),key=lambda c:(not self.attention(c),c.get('state')!='running',c.get('name','')))
        self.page=min(self.page,self.page_count()-1)
        containers=[{k:str(c.get(k) or '')[:limit] for k,limit in [('id',64),('name',80),('state',20),('status',80),('image',90),('ports',130)]} for c in rows[self.page*10:self.page*10+10]]
        services=[s for s in self.services() if s['host']==self.selected]
        self.service_page=min(self.service_page,max(0,math.ceil(len(services)/9)-1))
        data={'container_filter':self.container_filter,'filtered_count':len(rows),'service_page':self.service_page,'service_pages':max(1,math.ceil(len(services)/9)),'service_count':len(services),'hosts':hosts,'selected':self.selected,'page':self.page,'pages':self.page_count(),'containers':containers,'services':services[self.service_page*9:self.service_page*9+9],'refreshing':self.refreshing}
        stable={'hosts':[{k:n.get(k) for k in ['id','online','running','container_count','attention','docker_available']} for n in hosts],'selected':self.selected,'page':self.page,'pages':data['pages'],'containers':containers,'services':data['services'],'service_page':self.service_page,'service_count':len(services),'container_filter':self.container_filter}
        data['content_hash']=hashlib.sha256(json.dumps(stable,sort_keys=True).encode()).hexdigest()
        return data

    @staticmethod
    def attention(c):return c.get('state') in {'restarting','dead','paused'} or 'unhealthy' in c.get('status','')

    def resolve(self,target):
        parts=target.split(':')
        if len(parts)!=3 or parts[0] not in HOSTS or not re.fullmatch('[0-9a-f]{12,64}',parts[1]) or parts[2] not in {'start','restart'}:raise ValueError('Invalid container action')
        host,identifier,operation=parts;node=self.nodes[host]
        if not self.fresh(node) or not node.get('docker_available'):raise ValueError('Refresh this host before changing a container')
        container=next((c for c in node.get('containers',[]) if c['id']==identifier),None)
        if not container:raise ValueError('This container is no longer available')
        if operation=='start' and container['state'] not in {'exited','created'}:raise ValueError('Only a stopped container can be started')
        if operation=='restart' and container['state']!='running':raise ValueError('Only a running container can be restarted')
        return host,identifier,operation,container

    def prepare(self,target):
        import secrets
        host,identifier,operation,container=self.resolve(target)
        token=secrets.token_hex(12)
        self.challenges={k:v for k,v in self.challenges.items() if v['expires']>time.time()}
        self.challenges[token]={'target':target,'expires':time.time()+30,'name':container['name']}
        return token

    async def confirm(self,token):
        request=self.challenges.pop(token,None)
        if not request or request['expires']<time.time():raise ValueError('Confirmation expired. Select the container again')
        host,identifier,operation,container=self.resolve(request['target'])
        # Immutable container ID, strict host/operation catalogs, no shell-provided names.
        inspect=shlex.join([HOSTS[host]['docker'],'inspect','--format','{{.State.Status}}',identifier])
        actual=(await process(*ssh_args(host),inspect,timeout=7)).strip()
        expected={'running'} if operation=='restart' else {'exited','created'}
        if actual not in expected:raise ValueError('Container state changed. Refresh before confirming')
        cmd=shlex.join([HOSTS[host]['docker'],operation,identifier])
        await process(*ssh_args(host),cmd,timeout=18)
        self.wakeup.set()
        return f'{container["name"]}: {operation} command completed'
