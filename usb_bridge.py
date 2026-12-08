"""Authenticated-by-physical-device USB companion for the CrowPanel UART bridge."""
from __future__ import annotations
import asyncio
import base64
from collections import deque
from concurrent.futures import Future
from datetime import datetime
import hashlib
import json
from pathlib import Path
import queue
import struct
import threading
import time
import zlib

from tools.wch import WCHSerial

from deck_config import CONFIG
EXPECTED_MAC = CONFIG["device"]["mac"]


def compact_snapshot(snapshot: dict) -> dict:
    fields = ["id", "name", "agent", "state", "machine", "title", "where", "turn", "is_agent", "recent", "last_activity", "provider", "profile", "phase", "progress", "block_kind", "context_percent", "tokens", "started_at", "source_label", "timeline", "observed_at", "parent_thread_id", "agent_nickname", "capabilities", "context_observed_at", "run_id"]
    sessions = [{k: a.get(k) for k in fields} for a in snapshot["sessions"] if a.get("is_agent")][:60]
    # Keep frame sizes bounded and independent from terminal output/transcripts.
    for a in sessions:
        for k, length in [("title", 110), ("where", 90), ("phase", 70)]: a[k] = str(a.get(k) or "")[:length]
    for a in sessions:
        a['timeline'] = [{"label": str(e.get('label') or '')[:70], "state": str(e.get('state') or '')[:20], "at": e.get('at'), "time_label": datetime.fromtimestamp(e['at']).strftime("%H:%M:%S") if isinstance(e.get('at'), (int, float)) and e['at'] > 946684800 else ""} for e in (a.get('timeline') or [])[:3]]
    notices = snapshot["notices"][:12]
    result = {"connected": snapshot["connected"], "sessions": sessions, "favorites": snapshot["favorites"],
              "hermes": {k:v for k,v in snapshot.get('hermes',{}).items() if k!='sessions'}, "action_history": snapshot.get('action_history',[])[:5],
              "launchpad": snapshot.get("launchpad", {}), "homelab": snapshot.get("homelab", {}), "dot": snapshot.get("dot", {}), "sources": snapshot.get("sources", {}), "counts": snapshot["counts"], "machines": snapshot["machines"], "notices": notices,
              "notice_groups": snapshot.get("notice_groups", [])[:12], "unread_count": snapshot.get("unread_count", 0),
              "server_time": snapshot.get("server_time", 0), "stats": snapshot["stats"], "clock": datetime.now().strftime("%H:%M")}
    device=snapshot.get('device',{});view=device.get('view',device.get('page','home' if 'device' in snapshot else None))
    result['view']=view;result['selected_id']=device.get('selected_id','')
    if view:
        selected=device.get('selected_id','')
        for session in sessions:
            if view!='detail' or session['id']!=selected:
                session['timeline']=session['timeline'][:1] if session.get('provider')=='hermes-remote' else []
        if view not in {'homelab','system'}:
            result['homelab']={k:v for k,v in result['homelab'].items() if k in {'hosts','selected','content_hash'}}
            result['homelab']['hosts']=[{k:v for k,v in host.items() if k in {'id','label','online','cpu','ram','checked_at'}} for host in result['homelab'].get('hosts',[])]
        if view!='apps':
            result['launchpad']={'job':result['launchpad'].get('job')}
        if view not in {'apps','detail'}:
            result['hermes']['jobs']=[]
            result['hermes']['actions']=[]
        if view in {'home','standby'}:sessions[:]=[s for s in sessions if s.get('provider')=='hermes-remote'][:4]
        elif view=='agents':
            scope=device.get('selected_source','all')
            if scope=='hermes-remote':sessions[:]=[s for s in sessions if s.get('provider')=='hermes-remote']
            elif scope in {'codex','claude-code'}:sessions[:]=[s for s in sessions if s.get('agent')==scope]
        elif view=='detail':
            sessions[:]=[s for s in sessions if s['id']==selected]
            result['hermes']['jobs']=[]
            result['hermes']['actions']=[a for a in result['hermes'].get('actions',[]) if a.get('entity_id')==selected]
        elif view not in {'agents','notices'}:sessions[:]=[]
        if view!='notices':result['notices']=[];result['notice_groups']=[]
        result['favorites']=[{k:f.get(k) for k in ['id','label','kind']} for f in result['favorites']]
    hermes_semantic={k:v for k,v in result['hermes'].items() if k not in {'observed_at','content_hash'}}
    hermes_semantic['visible_sessions']=[{k:v for k,v in s.items() if k!='observed_at'} for s in sessions if s.get('provider')=='hermes-remote']
    result['hermes']['content_hash']=hashlib.sha256(json.dumps(hermes_semantic,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    while len(json.dumps(result, ensure_ascii=False).encode()) > 30000 and len(sessions) > 1:
        sessions.pop()
    semantic = {k: result[k] for k in ["connected", "sessions", "favorites", "counts", "machines", "notices", "notice_groups", "unread_count", "dot", "sources"]}
    semantic["homelab"]=snapshot.get("homelab", {}).get("content_hash", "")
    semantic['launchpad']=result['launchpad']
    semantic['hermes']=result['hermes']['content_hash']
    semantic['action_history']=result['action_history']
    result["content_hash"] = hashlib.sha256(json.dumps(semantic, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return result


def rle565_png(data: bytes, width: int = 800, height: int = 480) -> bytes:
    if len(data) % 4: raise ValueError("Incomplete screenshot stream")
    rows = bytearray()
    pixels = 0
    for count, value in struct.iter_unpack("<HH", data):
        if not count or pixels + count > width * height: raise ValueError("Screenshot size overflow")
        rgb = bytes((((value >> 11) & 31) * 255 // 31, ((value >> 5) & 63) * 255 // 63, (value & 31) * 255 // 31))
        while count:
            if pixels % width == 0: rows.append(0)
            part = min(count, width - pixels % width)
            rows.extend(rgb * part)
            count -= part
            pixels += part
    if pixels != width * height: raise ValueError(f"Incomplete screenshot: {pixels} pixels")
    def chunk(kind, payload):
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload) & 0xffffffff)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows, 6)) + chunk(b"IEND", b"")


class USBBridge:
    def __init__(self, companion, root: Path):
        self.companion, self.root = companion, root
        self.info = {"connected": False, "transport": "usb", "version": None}
        self.commands = queue.Queue()
        self.stop_event = threading.Event()
        self.logs = deque(maxlen=100)
        self.loop = None
        self.capture = None
        self.capture_data = bytearray()
        self.capture_started = 0
        self.capture_meta = {}
        self.capture_chunk = 0
        self.last_telem = 0

    async def packet(self):
        data = compact_snapshot(self.companion.snapshot())
        raw = ("DDSTATE " + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
        if len(raw) >= 32768: raise ValueError("Device state exceeds UART frame size")
        return raw

    async def command(self, command: str):
        if not self.info.get("connected"): raise RuntimeError("The CrowPanel is not connected via USB")
        future = Future()
        self.commands.put((command, future))
        return await asyncio.wait_for(asyncio.wrap_future(future), 45)

    def publish(self, update):
        self.info.update(update)
        self.companion.device = dict(self.info)

    def note(self, message):
        self.logs.append(message)

    def incoming(self, line: str, serial, authenticated: bool) -> bool:
        if not line.startswith("DDFRAME "): self.note(line[:500])
        if line.startswith("DDREADY "):
            info = json.loads(line[8:])
            if not EXPECTED_MAC or info.get("mac", "").lower() != EXPECTED_MAC: raise RuntimeError("USB identity does not match the paired CrowPanel")
            self.last_telem = time.monotonic()
            self.loop.call_soon_threadsafe(self.publish, {**info, "connected": True, "last_seen": time.time(), "transport": "usb", "error": None})
            return True
        if not authenticated: return False
        if line.startswith("DDTELEM "):
            self.last_telem = time.monotonic()
            self.loop.call_soon_threadsafe(self.publish, {**json.loads(line[8:]), "connected": True, "last_seen": time.time()})
        elif line.startswith('DDVIEW '):
            info=json.loads(line[7:]);view=info.get('page')
            if view in {'home','agents','detail','apps','homelab','notices','system','settings','calibration','standby'}:
                scope=info.get('source','all')
                if scope not in {'all','hermes-remote','codex','claude-code'}:scope='all'
                self.loop.call_soon_threadsafe(self.publish,{'view':view,'selected_id':str(info.get('session') or '')[:128],'selected_source':scope})
        elif line.startswith("DDACTION "):
            from server import Action
            action = Action.model_validate_json(line[9:])
            allowed={"launch","workspace","shortcut_prepare","shortcut_confirm","shortcut_refresh","hermes_open","hermes_refresh","hermes_jobs","hermes_prepare","hermes_confirm","focus","seen","seen_group","lab_select","lab_page","lab_services","lab_filter","lab_refresh","lab_open","lab_dashboard","lab_ssh","lab_storage","lab_prepare","lab_confirm"}
            if action.kind not in allowed:return authenticated
            future=asyncio.run_coroutine_threadsafe(self.companion.execute(action),self.loop)
            def completed(done):
                try:result=done.result()
                except Exception:result={"request_id":action.request_id,"ok":False,"status":"failed","message":"The Mac could not complete this request"}
                if not self.stop_event.is_set():
                    self.commands.put(("DDRESULT "+json.dumps(result,ensure_ascii=False),Future()))
                    self.note('DDACTION_RESULT '+json.dumps({k:result.get(k) for k in ['request_id','ok','status']}))
            future.add_done_callback(completed)
        elif line.startswith("DDFRAME_BEGIN "):
            self.capture_data.clear()
            self.capture_chunk = 0
            self.capture_meta = json.loads(line[14:])
            self.capture_started = time.monotonic()
        elif line.startswith("DDFRAME "):
            try:
                index, check, encoded = line[8:].split(" ", 2)
                index = int(index)
                chunk = base64.b64decode(encoded, validate=True)
                actual = 2166136261
                for value in chunk: actual = ((actual ^ value) * 16777619) & 0xffffffff
                if actual != int(check, 16): raise ValueError("Screenshot checksum mismatch")
            except (ValueError, base64.binascii.Error):
                serial.write(f"DDNAK {self.capture_chunk}\n".encode())
                return authenticated
            if index < self.capture_chunk:
                serial.write(f"DDACK {index}\n".encode())
                return authenticated
            if index != self.capture_chunk:
                serial.write(f"DDNAK {self.capture_chunk}\n".encode())
                return authenticated
            self.capture_data.extend(chunk)
            self.capture_chunk += 1
            if len(self.capture_data) > 800 * 480 * 4: raise RuntimeError("Screenshot too large")
            serial.write(f"DDACK {index}\n".encode())
        elif line.startswith("DDFRAME_END "):
            self.last_telem = time.monotonic()
            png = rle565_png(self.capture_data)
            page = self.capture_meta.get("page", "screen")
            if page not in {"home", "agents", "apps", "detail", "notices", "system", "settings", "standby", "homelab", "calibration"}: page = "screen"
            target = self.root / "evidence" / f"device-{page}.png"
            target.write_bytes(png)
            (self.root / "runtime" / "device-screen.png").write_bytes(png)
            if self.capture and not self.capture.done(): self.capture.set_result({"ok": True, "path": str(target), "page": page, "bytes": len(png)})
            self.capture = None
        elif line.startswith("DDFRAME_ERROR"):
            if self.capture and not self.capture.done(): self.capture.set_exception(RuntimeError(line))
            self.capture = None
        return authenticated

    def worker(self):
        while not self.stop_event.is_set():
            serial = None
            try:
                serial = WCHSerial()
                serial.baudrate = 460800
                serial.timeout = .03
                authenticated = False
                buffer = bytearray()
                last_send = last_hello = 0
                while not self.stop_event.is_set():
                    now = time.monotonic()
                    if not authenticated and now - last_hello > 2:
                        serial.write(b"DDHELLO\n");last_hello = now
                    if authenticated:
                        try:
                            if self.capture:raise queue.Empty
                            cmd, future = self.commands.get_nowait()
                            if future.cancelled(): continue
                            if cmd == "DDCAPTURE":
                                if self.capture: future.set_exception(RuntimeError("A screen capture is already running"))
                                else:
                                    self.capture, self.capture_started = future, now
                                    serial.write(b"DDCAPTURE\n")
                            else:
                                serial.write((cmd + "\n").encode())
                                future.set_result({"ok": True, "status": "sent"})
                        except queue.Empty: pass
                        if self.capture and now - self.capture_started > 40:
                            if not self.capture.done(): self.capture.set_exception(RuntimeError("The screen capture was incomplete"))
                            self.capture = None
                        if not self.capture and now - last_send > .8:
                            packet = asyncio.run_coroutine_threadsafe(self.packet(), self.loop).result(timeout=3)
                            serial.write(packet);last_send = now
                        if not self.capture and now - self.last_telem > 12:
                            authenticated = False
                            self.loop.call_soon_threadsafe(self.publish, {"connected": False})
                    buffer.extend(serial.read(min(max(serial.in_waiting, 1), 8192)))
                    while b"\n" in buffer:
                        line, _, rest = buffer.partition(b"\n");buffer = bytearray(rest)
                        try: authenticated = self.incoming(line.decode().strip(), serial, authenticated)
                        except (UnicodeDecodeError, json.JSONDecodeError): pass
                    if len(buffer) > 65536: buffer.clear()
            except Exception as exc:
                self.note(f"USB: {type(exc).__name__}: {exc}")
                self.loop.call_soon_threadsafe(self.publish, {"connected": False, "error": type(exc).__name__})
            finally:
                if serial: serial.close()
                if self.capture and not self.capture.done(): self.capture.set_exception(RuntimeError("USB disconnected during the screen capture"))
                self.capture = None
                while True:
                    try:
                        _, pending = self.commands.get_nowait()
                        if not pending.done(): pending.set_exception(RuntimeError("The device disconnected; the command was discarded"))
                    except queue.Empty: break
            self.stop_event.wait(2)

    async def start(self):
        self.loop = asyncio.get_running_loop()
        self.thread = threading.Thread(target=self.worker, name="desk-deck-usb", daemon=True)
        self.thread.start()

    async def stop(self):
        self.stop_event.set()
        await asyncio.to_thread(self.thread.join, 3)
