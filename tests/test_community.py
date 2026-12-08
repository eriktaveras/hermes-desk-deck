"""Community defaults must remain offline even when the background service starts."""
import json,os,subprocess,sys,tempfile,unittest
from pathlib import Path
from deck_config import load_config

class CommunityTests(unittest.TestCase):
    def test_missing_settings_disable_every_integration(self):
        with tempfile.TemporaryDirectory() as d:
            cfg=load_config(Path(d)/'missing.toml')
        self.assertTrue(all(not v['enabled'] for v in cfg.values()))
        self.assertEqual(cfg['device']['mac'],'')

    def test_usb_requires_explicit_pairing_and_aliases_cannot_be_options(self):
        bad=['[device]\nenabled=true\n', '[hermes]\nssh_alias="-oProxyCommand=bad"\n', '[hermes]\nbackend_dir="relative/path"\n']
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'settings.toml'
            for value in bad:
                p.write_text(value)
                with self.assertRaises(ValueError):load_config(p)

    def test_default_background_service_never_discovers_private_sources(self):
        code='''
from pathlib import Path
from unittest.mock import AsyncMock,patch
from fastapi.testclient import TestClient
from server import create_app
import tempfile,time
with tempfile.TemporaryDirectory() as d:
    with patch('asyncio.create_subprocess_exec',new_callable=AsyncMock) as spawn, patch('agent_monitor.LocalMonitor.poll') as poll:
        app=create_app(Path(d))
        with TestClient(app) as client:
            state=client.get('/api/state').json()
            assert not any(state['sources'].values()),state['sources']
            assert state['homelab']['hosts']==[]
            assert state['sessions']==[]
            assert 'pet_id' not in state['dot']
            headers={'origin':'http://testserver','x-deck-token':app.state.companion.token}
            result=client.post('/api/action',json={'request_id':'offline-test-action','kind':'launch','target':'hermes'},headers=headers).json()
            assert not result['ok']
            time.sleep(.1)
        spawn.assert_not_called();poll.assert_not_called()
'''
        with tempfile.TemporaryDirectory() as d:
            env={**os.environ,'DESK_DECK_CONFIG':str(Path(d)/'missing.toml')}
            result=subprocess.run([sys.executable,'-c',code],env=env,capture_output=True,text=True,timeout=15)
            self.assertEqual(result.returncode,0,result.stderr)

    def test_generated_font_bitmaps_stay_in_bounds(self):
        import re
        root=Path(__file__).resolve().parents[1]/'firmware/main/fonts'
        for p in root.glob('*.c'):
            s=re.sub(r'/\*.*?\*/|//[^\n]*','',p.read_text(),flags=re.S)
            bitmap=re.search(r'\bglyph_bitmap\s*\[\s*\]\s*=\s*\{(.*?)\};',s,re.S)[1]
            size=len(re.findall(r'0x[0-9a-fA-F]+|\d+',bitmap))
            glyphs=re.findall(r'\{([^{}]*\.bitmap_index[^{}]*)\}',s)
            for glyph in glyphs:
                g={k:int(v) for k,v in re.findall(r'\.(\w+)\s*=\s*(-?\d+)',glyph)}
                self.assertLessEqual(g['bitmap_index']+(g['box_w']*g['box_h']+1)//2,size,p.name)
