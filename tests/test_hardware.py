"""Public enclosure geometry, package references and backup guards."""
from collections import Counter
import hashlib,json,math,posixpath,struct,tempfile,unittest,zipfile
from pathlib import Path
import xml.etree.ElementTree as E
from tools.export_models import NS,NAMES
from tools.device_flash import validate_backup
ROOT=Path(__file__).resolve().parents[1]

def read_stl(path):
    data=path.read_bytes();n=struct.unpack_from('<I',data,80)[0]
    assert len(data)==84+50*n
    return [struct.unpack_from('<12fH',data,84+50*i)[3:12] for i in range(n)]

def canonical(tri):
    tri=struct.unpack('<9f',struct.pack('<9f',*tri)) # STL uses IEEE-754 float32 coordinates
    vertices=[tuple(tri[i:i+3]) for i in (0,3,6)]
    return tuple(sorted(vertices))

class HardwareTests(unittest.TestCase):
    def test_meshes_match_3mf_and_manifest_without_geometry_changes(self):
        report=json.loads((ROOT/'hardware/manifest.json').read_text())
        package=ROOT/'hardware/3mf/CrowDeck-Advance-V15-Erik-Taveras.3mf'
        with zipfile.ZipFile(package) as z:
            self.assertIsNone(z.testzip());meshes={}
            self.assertIn(b'xmlns:p=',z.read('3D/3dmodel.model'))
            for name in z.namelist():
                if not name.startswith('3D/Objects/') or not name.endswith('.model'):continue
                model=E.fromstring(z.read(name))
                vertices=[tuple(float(e.attrib[k]) for k in 'xyz') for e in model.findall('.//{'+NS+'}vertex')]
                triangles=[tuple(v for k in ('v1','v2','v3') for v in vertices[int(t.attrib[k])]) for t in model.findall('.//{'+NS+'}triangle')]
                stem=next(v for k,v in NAMES.items() if k in name)
                meshes['stl/'+stem+'.stl']=triangles
            self.assertEqual(len(meshes),6)
            for entry in report['parts']:
                path=ROOT/'hardware'/entry['file'];triangles=read_stl(path)
                self.assertEqual(len(triangles),entry['triangles'])
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),entry['sha256'])
                self.assertEqual(Counter(map(canonical,triangles)),Counter(map(canonical,meshes[entry['file']])))
                edges=Counter()
                for tri in triangles:
                    a,b,c=[tuple(tri[i:i+3]) for i in (0,3,6)]
                    self.assertTrue(all(math.isfinite(v) for v in tri))
                    for edge in ((a,b),(b,c),(c,a)):edges[tuple(sorted(edge))]+=1
                self.assertTrue(all(n==2 for n in edges.values()),entry['file']+' has an open/non-manifold edge')

    def test_3mf_removes_connections_and_local_paths_but_preserves_credit(self):
        package=ROOT/'hardware/3mf/CrowDeck-Advance-V15-Erik-Taveras.3mf'
        with zipfile.ZipFile(package) as z:
            self.assertTrue(all(not n.endswith(('.png','.gcode')) for n in z.namelist()))
            settings=json.loads(z.read('Metadata/project_settings.config'))
            self.assertFalse(any(__import__('re').search('host|password|serial_number|auth|api_key',k,__import__('re').I) for k in settings))
            self.assertIn(b'Erik Taveras',z.read('3D/3dmodel.model'))
            for name in z.namelist():
                if name.endswith(('.xml','.rels','.model','.config')):
                    raw=z.read(name)
                    if name.endswith('.config') and raw.lstrip().startswith(b'{'):continue
                    E.fromstring(raw)
                    self.assertNotIn(b'/Users/',raw);self.assertNotIn(b'/home/',raw)
            # Both OPC relationships and production-extension paths resolve.
            for name in z.namelist():
                if not name.endswith('.rels'):continue
                base='' if name=='_rels/.rels' else posixpath.dirname(posixpath.dirname(name))
                for rel in E.fromstring(z.read(name)):
                    target=__import__('urllib.parse',fromlist=['unquote']).unquote(rel.attrib.get('Target',''))
                    if rel.attrib.get('TargetMode')=='External':continue
                    resolved=posixpath.normpath(base+'/'+target) if not target.startswith('/') else target.lstrip('/')
                    self.assertIn(resolved.lstrip('/'),z.namelist())

    def test_flash_guard_rejects_incomplete_foreign_or_modified_backup(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/'original.bin').write_bytes(b'incomplete')
            (p/'manifest.json').write_text(json.dumps({'mac':'02:00:00:00:00:01','verified_against_device':True,'sha256':'invalid'}))
            with self.assertRaises(ValueError):validate_backup(p,'02:00:00:00:00:01')
            with self.assertRaises(ValueError):validate_backup(p,'02:00:00:00:00:02')
