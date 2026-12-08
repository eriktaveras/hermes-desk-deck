import hashlib
import asyncio
import json
import struct
import unittest
import base64
import tempfile
import threading
from unittest.mock import Mock, patch
import usb.core
from tools.wch import WCHSerial
from pathlib import Path
from usb_bridge import compact_snapshot, rle565_png, USBBridge


class USBTests(unittest.TestCase):
    def snapshot(self):
        return {"connected":True,"sessions":[{"id":"hermes-host/t12","name":"Hermes","agent":"hermes","state":"working","machine":"hermes-host","title":"Mi tarea","is_agent":True,"where":"Agentes","cwd":"/home/example-user","turn":2,"argv":["sensitive"]}],"favorites":[],"counts":{"total":1},"machines":[],"notices":[],"stats":{"cpu":10}}

    def test_uart_packet_contains_identity_and_excludes_terminal_arguments(self):
        packet=compact_snapshot(self.snapshot())
        self.assertEqual(packet["sessions"][0]["id"],"hermes-host/t12")
        self.assertNotIn("argv",json.dumps(packet))
        self.assertLess(len(json.dumps(packet).encode()),32768)

    def test_metrics_do_not_force_rebuilding_touch_targets(self):
        a=self.snapshot();first=compact_snapshot(a)
        a["stats"]["cpu"]=87
        second=compact_snapshot(a)
        self.assertEqual(first["content_hash"],second["content_hash"])
        a["sessions"][0]["state"]="blocked"
        self.assertNotEqual(first["content_hash"],compact_snapshot(a)["content_hash"])

    def test_screenshot_stream_rejects_missing_or_excess_pixels(self):
        red=struct.pack('<HH',4,0xf800)
        png=rle565_png(red,2,2)
        self.assertTrue(png.startswith(b'\x89PNG\r\n\x1a\n'))
        with self.assertRaises(ValueError):rle565_png(red,3,3)
        with self.assertRaises(ValueError):rle565_png(red,1,1)
        with self.assertRaises(ValueError):rle565_png(b'broken')

    def test_corrupt_capture_chunk_is_retried_without_reset_and_duplicates_are_ignored(self):
        class Serial:
            def __init__(self): self.sent=[]
            def write(self,data): self.sent.append(data)
        with tempfile.TemporaryDirectory() as directory:
            bridge=USBBridge(None,Path(directory));serial=Serial()
            bridge.incoming('DDFRAME_BEGIN {"page":"home"}',serial,True)
            block=struct.pack('<HH',4,0xf800)
            checksum=2166136261
            for value in block:checksum=((checksum^value)*16777619)&0xffffffff
            bad='DDFRAME 0 00000000 not-base64'
            self.assertTrue(bridge.incoming(bad,serial,True))
            self.assertEqual(serial.sent[-1],b'DDNAK 0\n')
            line=f'DDFRAME 0 {checksum:08x} '+base64.b64encode(block).decode()
            bridge.incoming(line,serial,True)
            bridge.incoming(line,serial,True)
            self.assertEqual(bridge.capture_data,block)
            self.assertEqual(serial.sent[-1],b'DDACK 0\n')

    def test_full_usb_packet_is_retained_without_a_short_packet_terminator(self):
        serial=WCHSerial.__new__(WCHSerial);serial.is_open=False
        serial.buf=bytearray();serial.condition=threading.Condition();serial.stopping=threading.Event();serial.read_packet_size=32
        payload=b'DDTELEM '+b'x'*24
        class Device:
            def read(self,endpoint,length,timeout):
                serial.stopping.set()
                if length>len(payload):raise usb.core.USBTimeoutError('Timed out after partial transfer')
                return payload
        serial.dev=Device();serial._receive();self.assertEqual(bytes(serial.buf),payload)

    def test_unplugged_uart_closes_cleanly_and_failed_open_is_safe_to_destroy(self):
        with patch("tools.wch.usb.core.find", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "disconnected"): WCHSerial()
        serial = WCHSerial.__new__(WCHSerial)
        serial.is_open = True
        serial._rts_state = False
        serial._dtr_state = False
        serial.dev = Mock()
        serial.dev.ctrl_transfer.side_effect = usb.core.USBError("Device disconnected")
        serial.stopping = threading.Event()
        serial.receiver = Mock()
        with patch("tools.wch.usb.util.dispose_resources") as dispose:
            serial.close()
        self.assertFalse(serial.is_open)
        self.assertTrue(serial.stopping.is_set())
        dispose.assert_called_once()


class AsyncActionTests(unittest.IsolatedAsyncioTestCase):
    async def test_remote_action_does_not_block_usb_telemetry(self):
        entered=asyncio.Event();release=asyncio.Event()
        class Companion:
            device={}
            async def execute(self,action):
                entered.set();await release.wait()
                return {'request_id':action.request_id,'ok':True,'status':'completed','message':'Done'}
        with tempfile.TemporaryDirectory() as d:
            companion=Companion();bridge=USBBridge(companion,Path(d));bridge.loop=asyncio.get_running_loop()
            serial=Mock()
            bridge.incoming('DDACTION '+json.dumps({'request_id':'lab-async-1','kind':'lab_refresh','target':''}),serial,True)
            await asyncio.wait_for(entered.wait(),1)
            self.assertTrue(bridge.commands.empty());serial.write.assert_not_called()
            bridge.incoming('DDTELEM {"uptime":123}',serial,True);await asyncio.sleep(.01)
            self.assertEqual(companion.device['uptime'],123)
            release.set()
            for _ in range(50):
                if not bridge.commands.empty():break
                await asyncio.sleep(.01)
            command,future=bridge.commands.get_nowait();self.assertTrue(command.startswith('DDRESULT '));self.assertEqual(json.loads(command[9:])['request_id'],'lab-async-1')

if __name__=='__main__':unittest.main()
