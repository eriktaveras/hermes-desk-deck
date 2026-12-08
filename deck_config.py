"""Local-only settings. Importing this module never opens a device or connection."""
from pathlib import Path
import os,re,tomllib
from urllib.parse import urlsplit

ROOT=Path(__file__).resolve().parent

def load_config(path=None):
    path=Path(path or os.environ.get('DESK_DECK_CONFIG', ROOT/'config.local.toml'))
    data=tomllib.loads(path.read_text()) if path.exists() else {}
    for key in ('hermes','homelab','local_activity','herdr','shortcuts','desktop','device'):
        data.setdefault(key,{})
        if type(data[key].get('enabled',False)) is not bool:raise ValueError(key+'.enabled must be a boolean')
        data[key].setdefault('enabled',False)
    h=data['hermes'];h.setdefault('ssh_alias','hermes-host');h.setdefault('backend_dir','/srv/hermes-web/backend');h.setdefault('python','.venv/bin/python')
    h.setdefault('web_url','http://127.0.0.1:8152');h.setdefault('dashboard_url','http://127.0.0.1:9119');h.setdefault('label','Hermes host')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,99}',h['ssh_alias']):raise ValueError('Invalid Hermes SSH alias')
    if not h['backend_dir'].startswith('/') or any(c in h['backend_dir']+h['python'] for c in '\r\n\0'):raise ValueError('Use an absolute backend path and a valid Python executable')
    for key in ('web_url','dashboard_url'):
        url=urlsplit(h[key])
        if url.scheme not in {'http','https'} or not url.hostname or url.username or url.password:raise ValueError('Invalid Hermes URL')
    device=data['device'];device.setdefault('mac','')
    device['mac']=device['mac'].lower()
    if device['enabled'] and not re.fullmatch(r'(?:[0-9a-f]{2}:){5}[0-9a-f]{2}',device['mac']):raise ValueError('Set the paired device MAC before enabling USB')
    hosts=data['homelab'].get('hosts',{})
    if len(hosts)>3:raise ValueError('The panel supports up to three Homelab hosts')
    for key,host in hosts.items():
        if not re.fullmatch(r'[a-z][a-z0-9-]{0,30}',key):raise ValueError('Invalid host ID')
        alias=host.get('ssh','')
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,99}',alias):raise ValueError('Invalid host SSH alias')
        host.update(id=key,label=host.get('label',key),role=host.get('role','Linux host'),address=host.get('address',alias),dashboard=host.get('dashboard',''),docker=host.get('docker','docker'))
        if host['dashboard'] and urlsplit(host['dashboard']).scheme not in {'http','https'}:raise ValueError('Dashboard must be an HTTP URL')
    return data

CONFIG=load_config()
