"""Export public STLs and a metadata-sanitized slicer project from a local 3MF.

Usage: python tools/export_models.py path/to/source.3mf
The input is never copied verbatim. Mesh coordinates, build transforms and print
settings are retained; connection settings, previews and local source paths are removed.
"""
import argparse,hashlib,json,math,re,struct,uuid,zipfile
from pathlib import Path
import xml.etree.ElementTree as ET
NS='http://schemas.microsoft.com/3dmanufacturing/core/2015/02'
ET.register_namespace('',NS)
ET.register_namespace('p','http://schemas.microsoft.com/3dmanufacturing/production/2015/06')
ET.register_namespace('BambuStudio','http://schemas.bambulab.com/package/2021')
OUT=Path(__file__).resolve().parents[1]/'hardware'
NAMES={'bezel':'bezel-erik-taveras','tray':'tray','stand':'stand','Prueba-grabado':'engraving-coupon','_3.model':'fit-usb-coupon','_4.model':'fit-coupon'}
SENSITIVE=re.compile(r'password|api.?key|access.?code|token|secret|auth|printhost|host_type|serial_number|user_id|printer_uuid|machine_uuid|physical_printer',re.I)

def public_xml(raw):
    root=ET.fromstring(raw)
    for element in root.iter():
        for key in list(element.attrib):
            value=element.attrib[key]
            if key.endswith('UUID'):element.attrib[key]=str(uuid.uuid5(uuid.NAMESPACE_URL,'hermes-desk-deck/'+value))
            elif key in {'value','path'} and re.search(r'[/\\](?:Users|home)[/\\]|[A-Z]:\\',value):element.attrib[key]=re.split(r'[/\\]',value)[-1]
        if element.tag.endswith('metadata'):
            name=element.attrib.get('name',element.attrib.get('key',''))
            if name=='Designer':element.text='Erik Taveras'
            elif re.search(r'DesignerUserId|DesignerCover|CreationDate|ModificationDate|Copyright|Origin',name):element.text=''
            elif SENSITIVE.search(name):
                if 'value' in element.attrib:element.attrib['value']=''
                else:element.text=''
    # Do not retain thumbnail relationships when previews have been removed.
    for parent in root.iter():
        for child in list(parent):
            if child.tag.endswith('Relationship') and child.attrib.get('Target','').lower().endswith('.png'):parent.remove(child)
    return ET.tostring(root,encoding='utf-8',xml_declaration=True)

def export(source):
    (OUT/'stl').mkdir(parents=True,exist_ok=True);(OUT/'3mf').mkdir(exist_ok=True)
    report=[]
    with zipfile.ZipFile(source) as incoming,zipfile.ZipFile(OUT/'3mf/CrowDeck-Advance-V15-Erik-Taveras.3mf','w',zipfile.ZIP_DEFLATED) as outgoing:
        for item in incoming.infolist():
            name=item.filename
            if name.endswith('.png') or name.startswith('Metadata/plate_') or name.endswith('.gcode'):continue
            raw=incoming.read(item)
            if name=='Metadata/project_settings.config':
                config=json.loads(raw)
                config={k:v for k,v in config.items() if not SENSITIVE.search(k)}
                raw=json.dumps(config,indent=2,sort_keys=True).encode()
            elif name.endswith(('.model','.xml','.rels','.config')):raw=public_xml(raw)
            elif name!='Metadata/filament_sequence.json':raise ValueError('Unrecognized project member: '+name)
            info=zipfile.ZipInfo(name,date_time=(2026,1,1,0,0,0));info.compress_type=zipfile.ZIP_DEFLATED;info.external_attr=0o644<<16
            outgoing.writestr(info,raw)
            if name.startswith('3D/Objects/') and name.endswith('.model'):
                root=ET.fromstring(raw)
                vertices=[tuple(float(v.attrib[k]) for k in 'xyz') for v in root.findall('.//{'+NS+'}vertex')]
                faces=[tuple(int(t.attrib[k]) for k in ('v1','v2','v3')) for t in root.findall('.//{'+NS+'}triangle')]
                stem=next((v for k,v in NAMES.items() if k in name),None)
                if not stem:raise ValueError('Unrecognized mesh')
                data=bytearray(b'Hermes Desk Deck - Erik Taveras'.ljust(80,b'\0')+struct.pack('<I',len(faces)))
                for face in faces:
                    a,b,c=[vertices[i] for i in face];u=[b[i]-a[i] for i in range(3)];v=[c[i]-a[i] for i in range(3)]
                    n=[u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0]];length=math.sqrt(sum(x*x for x in n))
                    n=[x/length for x in n] if length else [0.,0.,0.]
                    data+=struct.pack('<12fH',*n,*a,*b,*c,0)
                path=OUT/'stl'/f'{stem}.stl';path.write_bytes(data)
                report.append({'file':str(path.relative_to(OUT)),'triangles':len(faces),'dimensions_mm':[round(max(v[i] for v in vertices)-min(v[i] for v in vertices),3) for i in range(3)],'sha256':hashlib.sha256(data).hexdigest()})
    (OUT/'manifest.json').write_text(json.dumps({'units':'millimeter','author':'Erik Taveras','parts':sorted(report,key=lambda r:r['file'])},indent=2)+'\n')
    print('Exported',len(report),'STLs and one sanitized 3MF; engraved name retained.')

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('source',type=Path)
    export(parser.parse_args().source)
