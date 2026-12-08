"""Read-only Linux metrics collector, sent over SSH; never installed remotely."""
import json,os,re,shutil,subprocess,time
from pathlib import Path

def cpu():
    values=[int(v) for v in Path('/proc/stat').read_text().splitlines()[0].split()[1:9]]
    return sum(values),sum(values[3:5])
a=cpu();time.sleep(.15);b=cpu();delta=b[0]-a[0]
mem={}
for line in Path('/proc/meminfo').read_text().splitlines():
    k,_,v=line.partition(':');mem[k]=int(v.split()[0])
disk=shutil.disk_usage('/');containers=[];docker_ok=False
try:
    fmt='{{.ID}}\t{{.Names}}\t{{.State}}\t{{.Status}}\t{{.Image}}\t{{.Ports}}'
    p=subprocess.run(['docker','ps','-a','--format',fmt],capture_output=True,text=True,timeout=5)
    docker_ok=p.returncode==0
    if docker_ok:
        for line in p.stdout.splitlines():
            fields=line.split('\t');fields+=['']*(6-len(fields))
            identifier,name,state,status,image,ports=fields[:6]
            containers.append({'id':identifier,'name':name[:80],'state':state,'status':status[:80],'image':image[:90],'ports':ports[:130]})
except (OSError,subprocess.SubprocessError):pass
domains=[]
try:
    for line in Path('/etc/cloudflared/config.yml').read_text().splitlines():
        match=re.match(r'\s*-?\s*hostname:\s*([a-zA-Z0-9.-]+)\s*$',line)
        if match:domains.append(match[1])
except OSError:pass
temps=[]
for zone in Path('/sys/class/thermal').glob('thermal_zone*'):
    try:
        kind=(zone/'type').read_text().strip().lower()
        if any(x in kind for x in ['cpu','x86_pkg','k10temp']):
            value=float((zone/'temp').read_text())/1000
            if 0<value<130:temps.append(value)
    except (OSError,ValueError):pass
print(json.dumps({'hostname':os.uname().nodename,'cpu':round(100*(1-(b[1]-a[1])/delta),1) if delta else None,'cores':os.cpu_count(),'load':os.getloadavg()[0],
 'ram':round(100*(1-mem.get('MemAvailable',mem['MemFree'])/mem['MemTotal']),1),'ram_used_gb':round((mem['MemTotal']-mem.get('MemAvailable',mem['MemFree']))/1048576,1),'ram_total_gb':round(mem['MemTotal']/1048576,1),
 'disk':round(disk.used/disk.total*100,1),'disk_used_gb':round(disk.used/2**30,1),'disk_total_gb':round(disk.total/2**30,1),'disk_label':'System disk',
 'uptime':int(float(Path('/proc/uptime').read_text().split()[0])),'temperature':round(max(temps),1) if temps else None,'docker_available':docker_ok,'containers':containers,'domains':list(dict.fromkeys(domains))}))
