"""Explicit direct-USB flashing for CrowPanel Advance 7 V1.5 (WCH VID/PID).

Stop the companion and connect only one matching board before running this tool.
All writes require --mac plus a complete, verified backup for that exact device.
"""
import argparse,hashlib,json,re,struct,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
SIZE=16*1024*1024

def validate_backup(folder,mac):
    manifest=json.loads((folder/'manifest.json').read_text())
    original=folder/'original.bin';data=original.read_bytes()
    if manifest.get('mac')!=mac or not manifest.get('verified_against_device') or len(data)!=SIZE or hashlib.sha256(data).hexdigest()!=manifest.get('sha256'):
        raise ValueError('A complete verified backup for this device is required')
    return original

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=['identify','backup','flash','update','restore'])
    parser.add_argument('--mac',help='Expected MAC of YOUR board (required except identify)')
    args=parser.parse_args();expected=(args.mac or '').lower()
    if args.mode!='identify' and not re.fullmatch(r'(?:[0-9a-f]{2}:){5}[0-9a-f]{2}',expected):parser.error('Provide --mac for the exact device')
    import esptool.cmds
    from wch import WCHSerial
    serial=WCHSerial()
    try:
        serial.dtr=False;serial.rts=True;time.sleep(.12);serial.dtr=True;serial.rts=False;time.sleep(.12);serial.dtr=False
        esp=esptool.cmds.detect_chip(serial,115200,connect_mode='no-reset',connect_attempts=3)
        mac=':'.join(f'{b:02x}' for b in esp.read_mac())
        if args.mode=='identify':print('Device MAC:',mac);return
        if mac!=expected:raise ValueError('Device identity does not match --mac')
        if esp.CHIP_NAME!='ESP32-S3':raise ValueError('This firmware requires ESP32-S3')
        esp=esptool.cmds.run_stub(esp);esp.change_baud(460800);esp.flash_spi_attach(0)
        folder=ROOT/'backups'/mac.replace(':','-');folder.mkdir(parents=True,mode=0o700,exist_ok=True)
        if args.mode=='backup':
            original=folder/'original.bin'
            if original.exists():raise ValueError('Backup already exists; it will not be overwritten')
            data=bytearray()
            for offset in range(0,SIZE,65536):
                for attempt in range(12):
                    esp.check_command('read flash',esp.ESP_CMDS['READ_FLASH'],struct.pack('<IIII',offset,65536,512,1))
                    block=bytearray();valid=True
                    for count in range(0,65536,512):
                        serial.timeout=5;piece=esp.read();valid=valid and len(piece)==512;block.extend(piece);esp.write(struct.pack('<I',count+512))
                    digest=esp.read()
                    if valid and hashlib.md5(block).digest()==digest:break
                else:raise ValueError('Could not verify flash block')
                data.extend(block)
                if offset%1048576==0:print('Verified backup:',len(data)*100//SIZE,'%',flush=True)
            remote=esp.flash_md5sum(0,SIZE)
            if isinstance(remote,bytes):remote=remote.decode()
            if remote.lower()!=hashlib.md5(data).hexdigest():raise ValueError('Full backup checksum mismatch')
            with original.open('xb') as f:f.write(data)
            original.chmod(0o600)
            manifest={'mac':mac,'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest(),'verified_against_device':True}
            (folder/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n');(folder/'manifest.json').chmod(0o600)
            print('Complete backup verified; keep it private.');return
        original=validate_backup(folder,mac)
        build=ROOT/'firmware/build'
        if args.mode=='restore':segments=[(0,str(original))]
        else:
            config=json.loads((build/'flasher_args.json').read_text())
            segments=[(int(offset,0),str(build/file)) for offset,file in config['flash_files'].items()]
            if args.mode=='update':
                table=(build/'partition_table/partition-table.bin').read_bytes();actual=esp.flash_md5sum(0x8000,len(table))
                if isinstance(actual,bytes):actual=actual.decode()
                if actual.lower()!=hashlib.md5(table).hexdigest():raise ValueError('Partition layout differs; use flash after reviewing your backup')
                segments=[s for s in segments if s[0]==0x10000]
                if len(segments)!=1:raise ValueError('Expected exactly one app image')
        esptool.cmds.write_flash(esp,segments,flash_freq='80m',flash_mode='dio',flash_size='16MB',erase_all=False)
        print('Write completed and verified by esptool.')
    finally:
        serial.dtr=False;serial.rts=True;time.sleep(.12);serial.rts=False;serial.close()

if __name__=='__main__':main()
