"""Inspect tracked source and nested 3MF text for accidental private artifacts.

This is a bounded hygiene check, not a replacement for a full secret scanner.
It deliberately allows public author attribution and documentation IP ranges.
"""
from pathlib import Path
import ipaddress,re,subprocess,sys,zipfile
ROOT=Path(__file__).resolve().parents[1]
EXCLUDED={'.git','.venv','node_modules','__pycache__','build','managed_components','runtime','backups','evidence'}
PRIVATE_PATH=re.compile(r'/(?:Users|home)/(?!example-user(?:/|\b))[^/\s\"\'<>]+/')
SECRETS=re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|\b(?:ghp_|github_pat_|sk-proj-)[A-Za-z0-9_-]{20,}')
IP=re.compile(r'(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])')
VERSION_LITERALS={'1.0.30.1','1.5.3.5'} # libusb-package and source slicer versions
ALLOWED=[ipaddress.ip_network(x) for x in ['127.0.0.0/8','192.0.2.0/24','198.51.100.0/24','203.0.113.0/24']]

def text_errors(name,data):
    errors=[]
    if PRIVATE_PATH.search(data):errors.append(name+': non-example home path')
    # Construct the signature so the audit's own source is not a false positive.
    if SECRETS.search(data) and not name.endswith('tools/privacy_audit.py'):errors.append(name+': credential signature')
    for value in IP.findall(data):
        if value in VERSION_LITERALS:continue
        try:address=ipaddress.ip_address(value)
        except ValueError:continue
        if not any(address in net for net in ALLOWED):errors.append(name+': non-documentation IPv4 address')
    return errors

def main():
    p=subprocess.run(['git','ls-files','-z'],cwd=ROOT,capture_output=True)
    paths=[ROOT/v for v in p.stdout.decode().split('\0') if v] if p.returncode==0 else [v for v in ROOT.rglob('*') if v.is_file() and not EXCLUDED.intersection(v.relative_to(ROOT).parts)]
    errors=[]
    for path in paths:
        name=path.relative_to(ROOT).as_posix()
        if EXCLUDED.intersection(path.relative_to(ROOT).parts) or path.name=='config.local.toml' or path.suffix in {'.sqlite','.db','.jsonl','.pem','.key','.bin','.HEIC','.heic'} or path.name.startswith('.env'):
            errors.append(name+': private/generated artifact');continue
        if path.suffix=='.3mf':
            with zipfile.ZipFile(path) as archive:
                if archive.testzip():errors.append(name+': corrupt ZIP member')
                for member in archive.namelist():
                    if member.endswith(('.png','.gcode')):errors.append(name+': unexpected preview/G-code')
                    try:errors.extend(text_errors(name+'!'+member,archive.read(member).decode()))
                    except UnicodeError:errors.append(name+': opaque archive member')
        elif path.suffix=='.png':
            if not name.startswith('docs/screenshots/'):errors.append(name+': unreviewed screenshot')
            # Browser-generated PNGs contain pixels only (no eXIf/tEXt chunks).
            if any(tag in path.read_bytes() for tag in (b'eXIf',b'tEXt',b'iTXt')):errors.append(name+': image metadata needs review')
        elif path.suffix!='.stl':
            try:errors.extend(text_errors(name,path.read_text()))
            except UnicodeError:errors.append(name+': unrecognized binary asset')
    if errors:
        print('\n'.join(sorted(set(errors))));return 1
    print(f'Privacy hygiene check passed for {len(paths)} files, including nested 3MF members.');return 0

if __name__=='__main__':sys.exit(main())
