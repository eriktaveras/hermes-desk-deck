import time, json, threading
from contextlib import suppress
from pathlib import Path
import usb.core, usb.util, usb.backend.libusb1, libusb_package
import serial

class WCHSerial(serial.SerialBase):
    def __init__(self):
        self.is_open = False
        self.dev = usb.core.find(idVendor=0x1a86, idProduct=0x7522,
            backend=usb.backend.libusb1.get_backend(find_library=libusb_package.find_library))
        if self.dev is None: raise RuntimeError('USB device disconnected')
        self.buf = bytearray()
        self.condition = threading.Condition()
        self.stopping = threading.Event()
        self._configured_baud = None
        super().__init__(port=None, baudrate=115200, timeout=0.5)
        self._port = 'wch-direct-usb'
        self.name = self._port
        self.dev.set_configuration(1)
        usb.util.claim_interface(self.dev, 0)
        endpoint=usb.util.find_descriptor(self.dev.get_active_configuration()[(0,0)],bEndpointAddress=0x82)
        self.read_packet_size=endpoint.wMaxPacketSize
        self.version = bytes(self.dev.ctrl_transfer(0xc0,0x5f,0,0,2)).hex()
        self.ctrl(0xa1,0,0)
        self.is_open = True
        self._reconfigure_port()
        self.dtr=False
        self.rts=False
        self.receiver = threading.Thread(target=self._receive, daemon=True)
        self.receiver.start()
    def _receive(self):
        while not self.stopping.is_set():
            try:
                # One complete endpoint packet avoids discarding bytes when a larger
                # libusb read times out after receiving only full-size packets.
                data = bytes(self.dev.read(0x82,self.read_packet_size,timeout=20))
                with self.condition:
                    self.buf.extend(data)
                    self.condition.notify_all()
            except usb.core.USBTimeoutError:pass
            except usb.core.USBError:
                if not self.stopping.is_set():time.sleep(.02)
    def ctrl(self,req,val,idx=0):
        return self.dev.ctrl_transfer(0x40,req,val&0xffff,idx,None,timeout=1000)
    def _reconfigure_port(self):
        if not self.is_open:return
        rate=self.baudrate
        if rate == self._configured_baud:return
        best=min(((abs(48000000/(2**(12-3*p-f)*d)-rate),p,f,d)
            for p in range(4) for f in range(2) for d in range(9 if f else 2,257)))
        _,p,f,d=best
        self.ctrl(0x9a,0x1312,((256-d)<<8)|(f<<2)|p|0x80)
        self.ctrl(0x9a,0x2518,0xc3)
        self._configured_baud = rate
    def _lines(self):
        if self.is_open:self.ctrl(0xa4,~((0x20 if self._dtr_state else 0)|(0x40 if self._rts_state else 0)))
    def _update_dtr_state(self):self._lines()
    def _update_rts_state(self):self._lines()
    def read(self,size=1):
        deadline=time.monotonic()+(self.timeout or 0)
        with self.condition:
            while len(self.buf)<size:
                remaining=deadline-time.monotonic()
                if remaining<=0:break
                self.condition.wait(remaining)
            out=bytes(self.buf[:size]);del self.buf[:size];return out
    def write(self,data):return self.dev.write(0x02,data,timeout=2000)
    @property
    def in_waiting(self):return len(self.buf)
    def reset_input_buffer(self):
        with self.condition:self.buf.clear()
    def reset_output_buffer(self):pass
    def flush(self):pass
    def close(self):
        if not getattr(self, 'is_open', False): return
        # Unplugging the panel must still stop the reader and release resources.
        try:
            with suppress(usb.core.USBError):
                self.dtr=False;self.rts=False
        finally:
            self.stopping.set()
            self.receiver.join(timeout=1)
            with suppress(usb.core.USBError): usb.util.dispose_resources(self.dev)
            self.is_open=False

def capture(s,seconds):
    end=time.monotonic()+seconds;data=bytearray()
    while time.monotonic()<end:data.extend(s.read(4096))
    return bytes(data)
