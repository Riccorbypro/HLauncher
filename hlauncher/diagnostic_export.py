"""Offline, bounded and sanitized diagnostic bundles on explicitly selected USB media."""
from datetime import datetime
import errno
import base64
import hashlib
import ipaddress
from itertools import islice
import json
import os
from pathlib import Path
import re
import selectors
import shutil
import stat
import subprocess
import tempfile
import threading
import time
import zipfile

from .config import ROOT, STATE_DIR, RUNTIME_DIR, LOG_DIR, Preferences
from . import __version__
from .storage import execute

FILE_LIMIT = 256 * 1024
TOTAL_LIMIT = 8 * 1024 * 1024
RESERVE = 4 * 1024 * 1024
FILESYSTEMS = {'vfat', 'exfat', 'ext4', 'ntfs', 'ntfs3'}
SERVICES = ('hlauncher', 'hlauncher-connect', 'hlauncher-audio', 'hlauncher-pipewire',
            'hlauncher-updater', 'hlauncher-recovery', 'hlauncher-pairing', 'bluetooth')
PRIVATE = re.compile(r'password|passwd|psk|secret|token|credential|authorization|private.?key|'
                     r'vin|latitude|longitude|gps|wifi|network|ssid|bssid|address|serial|phone|contact|alias|'
                     r'payload|raw|packet|bytes|buffer|blob|body|content|pcm|samples|(^|_)data($|_)|hex|base64|device.?id|uuid|hostname|keys?', re.I)


def sanitize_text(value):
    text = str(value)
    timestamps = []
    def keep_timestamp(match):
        timestamps.append(match[0])
        return '[TIMESTAMP'+chr(65+len(timestamps)-1)+']'
    text = re.sub(r'\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?)?',keep_timestamp,text)
    text = re.sub(r'-----BEGIN [^-]*PRIVATE KEY-----.*?(?:-----END [^-]*PRIVATE KEY-----|\Z)',
                  '[private key excluded]', text, flags=re.S)
    # Redact free-form journal/command fields as well as structured JSON keys.
    text = re.sub(r'(?im)^.*(?:password|passwd|psk|secret|token|credential|authorization|ssid|'
                  r'bssid|serial(?:number)?|alias|phone|contact|hostname|vin|payload|private.?key)\s*[=:].*$',
                  '[sensitive line excluded]', text)
    text = re.sub(r'(?i)\bBearer\s+\S+', 'Bearer [redacted]', text)
    text = re.sub(r'(?i)(https?://)[^\s/@]+:[^\s/@]+@', r'\1[redacted]@', text)
    text = re.sub(r'(?i)\b(?:[0-9a-f]{2}:){5}[0-9a-f]{2}\b', '[device address]', text)
    text = re.sub(r'\b(?:\d{1,3}\.){3}\d{1,3}\b', '[IP address]', text)
    def ipv6(match):
        try:ipaddress.IPv6Address(match[0]);return '[IPv6 address]'
        except ValueError:return match[0]
    text = re.sub(r'(?i)(?<![\w:])(?:[0-9a-f]{0,4}:){2,}[0-9a-f:]{0,4}(?![\w:])', ipv6, text)
    text = re.sub(r'(?i)\b[A-HJ-NPR-Z0-9]{17}\b', '[VIN]', text)
    text = re.sub(r'(?<!\w)\+?\d[\d ()-]{6,}\d(?!\w)', '[number]', text)
    text = re.sub(r'(?i)\b[0-9a-f]{24,}\b', '[encoded data]', text)
    text = re.sub(r'(?i)\b[A-Za-z0-9_.-]+\.local\b', '[local host]', text)
    text = re.sub(r'(/(?:home|Users)/)[^/\s]+', r'\1[user]', text)
    text = re.sub(r'(/(?:run/media|media|mnt)/)[^\s]+', r'\1[mount]', text)
    text = re.sub(r'(?i)\b(connected to|connecting to|paired with)\s+[^;\n]+', r'\1 [identity redacted]', text)
    def encoded_identity(match):
        token = match[0]
        try:
            decoded = base64.b64decode(token+'='*((-len(token))%4),altchars=b'-_',validate=True).decode('utf-8')
            if len(decoded)>=4 and sum(c.isprintable() for c in decoded)/len(decoded)>.9:return '[encoded identity]'
        except (ValueError,UnicodeError):pass
        return token
    text = re.sub(r'(?<![A-Za-z0-9+/_=-])[A-Za-z0-9+/_-]{12,}={0,2}(?![A-Za-z0-9+/_=-])',encoded_identity,text)
    # Never pass unlabelled binary/hex/base64 packet bodies through text logs.
    text = re.sub(r'\b[A-Za-z0-9+/=_-]{48,}\b', '[encoded data]', text)
    for i,timestamp in enumerate(timestamps):text=text.replace('[TIMESTAMP'+chr(65+i)+']',timestamp)
    return text


def sanitize(value, key=''):
    if type(value) is bool:return value
    if key == 'boot_id' and isinstance(value,str) and re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',value):return value
    if PRIVATE.search(key) or key.lower() in ('name', 'device', 'peer', 'identity'):
        return '[redacted]'
    if key in ('commit', 'source_commit') and isinstance(value, str) and re.fullmatch('[0-9a-f]{40}', value):
        return value
    if isinstance(value, dict):
        return {sanitize_text(str(k))[:128]: sanitize(v, str(k)) for k,v in list(value.items())[:256]}
    if isinstance(value, (list, tuple)):
        return [sanitize(v) for v in value[:256]]
    return sanitize_text(value) if isinstance(value, str) else value


def command(args, *, timeout=5, limit=FILE_LIMIT):
    """Drain a pipe with both a byte ceiling and a wall-clock deadline."""
    output = bytearray()
    process = None
    issue = None
    try:
        process = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   start_new_session=True)
        with selectors.DefaultSelector() as ready:
            ready.register(process.stdout, selectors.EVENT_READ)
            deadline = time.monotonic()+timeout
            while True:
                remaining = deadline-time.monotonic()
                if remaining <= 0:
                    issue = 'Command timed out'; break
                if not ready.select(min(.1, remaining)):
                    continue
                block = os.read(process.stdout.fileno(), min(65536, limit+1-len(output)))
                if not block:break
                output.extend(block)
                if len(output) > limit:
                    issue = 'Output truncated at byte limit'; break
        if issue:
            process.kill()
        process.wait(timeout=1)
        if process.returncode and not issue:issue = 'Command exit code '+str(process.returncode)
    except (OSError, subprocess.SubprocessError) as exc:
        issue = 'Command unavailable: '+type(exc).__name__
    finally:
        if process:
            if process.poll() is None:process.kill();process.wait(timeout=1)
            if process.stdout:process.stdout.close()
    return bytes(output[:limit]).decode('utf-8', errors='replace'), issue


def mounts(row):
    return [p for p in row.get('mountpoints') or [] if isinstance(p,str) and p]


def descendants(row):
    yield row
    for child in row.get('children') or []:
        yield from descendants(child)


def system_mount(path):
    return (path in ('/', '[SWAP]') or any(path == p or path.startswith(p+'/') for p in
            ('/boot', '/persist', '/var', '/etc', '/usr', '/opt', '/media/root-ro', '/media/root-rw')))


class Media:
    def __init__(self, run=execute, runtime=RUNTIME_DIR/'diagnostic-usb'):
        self.run = run
        self.runtime = Path(runtime)

    def listing(self):
        result = self.run(['lsblk', '--json', '--bytes', '--paths', '--output',
                          'NAME,TYPE,TRAN,SIZE,FSTYPE,LABEL,RO,MOUNTPOINTS,UUID,SERIAL,MAJ:MIN'], timeout=5)
        if len(result.stdout) > 1024*1024:raise ValueError('USB device listing exceeded its size limit')
        rows = json.loads(result.stdout).get('blockdevices', [])
        drives = []
        for disk in rows:
            if disk.get('type') != 'disk' or disk.get('tran') != 'usb':continue
            children = list(descendants(disk))
            if any(system_mount(p) for row in children for p in mounts(row)):continue
            for row in children:
                if row.get('type') not in ('disk','part') or row.get('children'):continue
                path = row.get('name', '')
                if not re.fullmatch(r'/dev/sd[a-z]+\d*', path):continue
                signature = '|'.join(str(x) for x in (path, row.get('uuid'), disk.get('serial'), row.get('size'), row.get('maj:min')))
                drives.append(dict(id=hashlib.sha256(signature.encode()).hexdigest(), path=path,
                    label=''.join(c for c in str(row.get('label') or 'USB drive') if c.isprintable())[:64],
                    size=int(row.get('size') or 0), free=None, fstype=row.get('fstype'),
                    readonly=row.get('ro') in (True,1,'1'), mounts=mounts(row)))
                if len(drives) >= 32:return drives
        return drives

    def mounted(self, drive, *, readonly=False):
        """Return an existing mount, or create a private temporary mount."""
        if drive['fstype'] not in FILESYSTEMS:raise ValueError('Unsupported filesystem; use FAT32, exFAT, ext4 or NTFS')
        if drive['readonly'] and not readonly:raise ValueError('This USB drive is read-only')
        device = Path(drive['path'])
        mode = device.stat()
        if not stat.S_ISBLK(mode.st_mode):raise ValueError('USB drive is no longer connected')
        for system in ('/','/boot','/boot/firmware','/persist',str(STATE_DIR)):
            try:device_id = os.stat(system).st_dev
            except OSError:continue
            if mode.st_rdev == device_id:raise ValueError('System storage cannot be used as a USB export destination')
        existing = drive['mounts']
        if len(existing) > 1:raise ValueError('Drive has multiple mounts; reconnect it before exporting')
        if existing:
            mount = Path(existing[0])
            if mount.is_symlink():raise ValueError('Unsafe USB mount location')
            owned = False
        else:
            self.runtime.mkdir(parents=True, exist_ok=True, mode=0o700)
            if self.runtime.is_symlink():raise ValueError('Unsafe export mount location')
            mount = Path(tempfile.mkdtemp(prefix='volume-',dir=self.runtime))
            options = ('ro' if readonly else 'rw')+',nosuid,nodev,noexec'
            if readonly and drive['fstype'] == 'ext4':options += ',noload'
            fs = 'ntfs3' if drive['fstype'] == 'ntfs' else drive['fstype']
            try:self.run(['mount', '-t', fs, '-o', options, drive['path'], str(mount)], timeout=10)
            except Exception:
                mount.rmdir()
                raise ValueError('Could not mount USB drive; filesystem may be unsupported or damaged')
            owned = True
        try:
            # A pulled/replaced device must never redirect the export onto the SD card.
            if mount.stat().st_dev != mode.st_rdev:raise ValueError('USB drive disconnected or mount changed')
            space = os.statvfs(mount)
            if not readonly and space.f_flag & os.ST_RDONLY:raise ValueError('This USB filesystem is mounted read-only')
            return mount, owned, space.f_bavail*space.f_frsize
        except Exception:
            if owned:self.release(mount)
            raise

    def release(self, mount):
        self.run(['umount', str(mount)], timeout=10)
        Path(mount).rmdir()

    def scan(self):
        drives = self.listing()
        deadline = time.monotonic()+30
        for drive in drives:
            if time.monotonic() >= deadline:
                drive['error'] = 'Scan time limit reached; reconnect fewer drives and refresh'
                continue
            mount = None
            owned = False
            try:
                mount, owned, free = self.mounted(drive, readonly=True)
                drive['free'] = free
                if not owned and os.statvfs(mount).f_flag & os.ST_RDONLY:drive['readonly']=True
                if drive['readonly']:drive['error'] = 'Read-only USB drive'
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                drive['error'] = str(exc) if isinstance(exc,ValueError) else 'USB drive unavailable; reconnect and refresh'
            finally:
                if owned:
                    try:self.release(mount)
                    except (OSError, subprocess.SubprocessError):drive['error'] = 'Could not unmount USB probe; reconnect the drive'
        return drives


class Bundle:
    def __init__(self, folder=STATE_DIR, logs=LOG_DIR, capture=command, clock=time.monotonic):
        self.folder, self.logs, self.capture, self.clock = Path(folder), Path(logs), capture, clock
        self.entries = {}
        self.notes = []
        self.total = 0
        self.deadline = clock()+90
        self.commands = []
        self.identifiers = set()
        # Values are used only as a redaction dictionary, never included as files.
        for name in ('settings.json','recovery.json','radio.json','projection-phones.json'):
            try:
                path = self.folder/name
                if path.is_symlink() or path.stat().st_size > FILE_LIMIT:continue
                self.remember(json.loads(path.read_text()))
            except (OSError,ValueError):pass

    def remember(self, value, key=''):
        if isinstance(value, dict):
            for k,v in value.items():self.remember(v,str(k))
        elif isinstance(value,list):
            for item in value[:256]:self.remember(item,key)
        elif isinstance(value,str) and len(value) >= 4 and (PRIVATE.search(key) or key == 'name'):
            self.identifiers.add(value)

    def scrub(self, text):
        for value in sorted(self.identifiers,key=len,reverse=True):
            text = text.replace(value,'[redacted]')
        return text

    def add(self, name, value):
        if not isinstance(value, str):value = json.dumps(sanitize(value), indent=2, default=str)
        else:value = sanitize_text(value)
        raw = self.scrub(value).encode('utf-8')
        maximum = max(0, min(FILE_LIMIT, TOTAL_LIMIT-self.total))
        if len(raw) > maximum:
            self.notes.append(name+': truncated at size limit')
            raw = raw[:maximum]
        self.entries[name] = raw
        self.total += len(raw)

    def output(self, name, args):
        remaining = self.deadline-self.clock()
        if remaining <= 0:
            self.notes.append(name+': skipped at collection deadline');return
        try:output, error = self.capture(args, timeout=min(5,remaining), limit=FILE_LIMIT)
        except Exception as exc:output, error = '', 'Collection error: '+type(exc).__name__
        self.commands.append(dict(file=name,command=args,error=error))
        self.add(name, output)
        if name == 'boot-id.txt' and re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',output.strip()):
            self.add('boot.json',dict(boot_id=output.strip()))
        if error:self.notes.append(name+': '+error)

    def file(self, path, name, *, structured=False, capture=False):
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, 'rb') as source:
                if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):raise ValueError('Not a regular file')
                size = os.fstat(source.fileno()).st_size
                if size > FILE_LIMIT:
                    source.seek(-FILE_LIMIT, os.SEEK_END)
                    source.readline()  # discard a partial record
                    self.notes.append(name+': recent tail only')
                raw = source.read(FILE_LIMIT)
            text = raw.decode('utf-8',errors='replace')
            if structured:
                records = []
                lines = text.splitlines()
                if len(lines) > 1024:self.notes.append(name+': limited to 1024 records')
                for line in lines[:1024]:
                    try:
                        row = json.loads(line)
                        if capture:
                            # Raw captures may contain encoded identities unknown to
                            # the redactor. Export only non-payload event metadata.
                            safe = {}
                            if isinstance(row,dict):
                                for key in ('monotonic','monotonic_ms','capture_sequence','session','message','length','size'):
                                    if type(row.get(key)) in (int,float):safe[key]=row[key]
                                if re.fullmatch('[a-z_]{1,64}',str(row.get('state',''))):safe['state']=row['state']
                            row = safe
                        records.append(sanitize(row))
                    except (ValueError,TypeError):
                        self.notes.append(name+': malformed record excluded')
                self.add(name, '\n'.join(json.dumps(row,default=str) for row in records))
            else:self.add(name, json.loads(text))
        except (OSError,ValueError):self.notes.append(name+': missing, unreadable or invalid file')

    def collect(self, runtime, progress=lambda message:None):
        from .diagnostics import collect
        from . import storage
        from .recovery import job_status
        progress('Collecting system summary')
        now = datetime.now().astimezone()
        self.add('metadata.json', dict(version=__version__, exported_at=now.isoformat(),
                 timezone=now.tzname(), debug_recording=Preferences(self.folder/'settings.json').data['debug_mode']))
        self.file(ROOT/'build-info.json','build.json')
        self.output('boot-id.txt',['cat','/proc/sys/kernel/random/boot_id'])
        try:self.add('system.json',collect())
        except Exception as exc:self.notes.append('system.json: '+type(exc).__name__)
        self.add('runtime.json',runtime)
        def bounded_run(args, **kwargs):
            return execute(args, timeout=min(5,kwargs.get('timeout',5)))
        self.add('recovery-summary.json',dict(maintenance=job_status(self.folder),
                 storage=storage.status(run=bounded_run),debug=Preferences(self.folder/'settings.json').data['debug_mode']))
        for filename in ('connection.json','network-status.json'):
            self.file(RUNTIME_DIR/filename,filename)
        self.file(self.folder/'update-status.json','update-status.json')
        progress('Collecting recent service logs')
        self.output('commands/journalctl-hlauncher.txt',['journalctl','-b','-u','hlauncher','-n','60','--no-pager'])
        self.output('commands/errors-tail.txt',['tail','-n','30',str(self.logs/'errors.jsonl')])
        for service in SERVICES:
            self.output('services/'+service+'-status.txt',['systemctl','show',service,
                '--property=ActiveState,SubState,Result,NRestarts,ExecMainStatus,ActiveEnterTimestamp,ExecMainStartTimestamp'])
            if service != 'hlauncher':
                self.output('services/'+service+'-journal.txt',['journalctl','-b','-u',service,'-n','40','--no-pager'])
        for name, args in (
            ('os',['cat','/etc/os-release']),('kernel',['uname','-srvmo']),('uptime',['uptime']),
            ('memory',['free','-b']),('disks',['df','-hT','-l']),('usb',['lsusb']),
            ('bluetooth',['bluetoothctl','show']),('kernel-usb',['journalctl','-b','-k','-n','100','--no-pager','--grep=usb|scsi|sd[a-z]|storage|ext4|exfat|fat|mmc|I/O|driver'])):
            self.output('commands/'+name+'.txt',args)
        progress('Collecting available logs and capture metadata')
        for filename in ('errors.jsonl','errors.jsonl.1','errors.jsonl.2','debug.jsonl','debug.jsonl.1'):
            self.file(self.logs/filename,'logs/'+filename,structured=True)
        catalog = list(islice((self.folder/'protocol-captures').glob('protocol-*.jsonl'),129))
        if len(catalog)>128:self.notes.append('Capture file catalog limited to 128 files')
        captures = sorted(catalog[:128])[-2:]
        for index, path in enumerate(captures):
            self.file(path,'captures/recent-'+str(index)+'.jsonl',structured=True,capture=True)
        if not captures:self.notes.append('No recent protocol captures available; debug recording was not enabled by this export')
        if not Preferences(self.folder/'settings.json').data['debug_mode']:
            self.notes.append('Debug mode is Off; only previously recorded debug data can be included')
        self.notes.append('Raw packet bodies, credentials and personal identifiers are excluded or masked; captures contain sanitized metadata only')
        manifest = dict(schema=1, sections=[dict(file=name,bytes=len(data)) for name,data in self.entries.items()],
                        notes=self.notes, commands=self.commands, command_outputs='Executed locally as the launcher service user; sudo is unnecessary on the image')
        self.add('manifest.json',manifest)
        self.add('README.txt','HLauncher diagnostic export\n\n'+ '\n'.join(self.notes)+
                 '\n\nSee manifest.json for included files. Share this ZIP manually; nothing was uploaded.\n')
        return self


def publish(directory, pending, final):
    """Linux can atomically rename even on FAT without replacing a name."""
    import sys
    import ctypes
    if sys.platform.startswith('linux'):
        library = ctypes.CDLL(None, use_errno=True)
        rename = getattr(library, 'renameat2', None)
        if rename:
            rename.argtypes = [ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint]
            rename.restype = ctypes.c_int
            if rename(directory,os.fsencode(pending),directory,os.fsencode(final),1) == 0:return True
            error = ctypes.get_errno()
            if error not in (errno.ENOSYS,errno.EINVAL,errno.EOPNOTSUPP):raise OSError(error,os.strerror(error))
    return False


def save_bundle(mount, bundle, *, expected_device=None):
    """Publish only a complete, flushed ZIP; never replace an existing file."""
    mount = Path(mount)
    root = os.open(mount, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    directory = None
    pending = None
    final = None
    pending_created = final_created = False
    try:
        if expected_device is not None and os.fstat(root).st_dev != expected_device:
            raise ValueError('USB drive disconnected or mount changed')
        if os.fstatvfs(root).f_bavail*os.fstatvfs(root).f_frsize < bundle.total+RESERVE:
            raise ValueError('Not enough free space on the USB drive')
        try:os.mkdir('HLauncher Diagnostics',mode=0o700,dir_fd=root)
        except FileExistsError:pass
        directory = os.open('HLauncher Diagnostics',os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,dir_fd=root)
        if os.fstat(directory).st_dev != os.fstat(root).st_dev:raise ValueError('Export folder is on a different filesystem')
        stamp = datetime.now().astimezone().strftime('%Y%m%d-%H%M%S-%f')
        final = 'hlauncher-diagnostics-'+stamp+'.zip'
        pending = '.'+final+'.partial'
        fd = os.open(pending,os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,0o600,dir_fd=directory)
        pending_created = True
        with os.fdopen(fd,'wb') as output:
            with zipfile.ZipFile(output,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=3) as archive:
                for name, data in bundle.entries.items():archive.writestr(name,data)
            output.flush();os.fsync(output.fileno())
        if publish(directory,pending,final):
            final_created = True
            pending = None
        else:
            # Compatibility fallback: exclusively reserve the final name before
            # copying, and remove it on any failure. Never replace unrelated data.
            output = os.open(final,os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,0o600,dir_fd=directory)
            final_created = True
            try:
                source = os.open(pending,os.O_RDONLY | os.O_NOFOLLOW,dir_fd=directory)
                with os.fdopen(source,'rb') as src, os.fdopen(output,'wb') as dst:
                    output = None
                    shutil.copyfileobj(src,dst,64*1024);dst.flush();os.fsync(dst.fileno())
            finally:
                if output is not None:os.close(output)
            os.unlink(pending,dir_fd=directory);pending = None
        os.fsync(directory);os.fsync(root)
        return 'HLauncher Diagnostics/'+final
    except Exception:
        for name,created in ((pending,pending_created),(final,final_created)):
            if name and created and directory is not None:
                try:os.unlink(name,dir_fd=directory)
                except OSError:pass
        raise
    finally:
        if directory is not None:os.close(directory)
        os.close(root)


class Exporter:
    def __init__(self, folder=STATE_DIR, *, media=None, bundle=Bundle):
        self.folder = Path(folder)
        self.media = media or Media()
        self.bundle = bundle
        self.lock = threading.Lock()
        self.worker = None
        self.values = dict(phase='idle',drives=[],message='Insert a USB flash drive and refresh')
        self.revision = 0

    def report(self, **values):
        with self.lock:
            self.values.update(values);self.revision += 1

    def snapshot(self):
        with self.lock:return dict(self.values),self.revision

    def launch(self, task):
        if self.worker and self.worker.is_alive():return False
        self.worker = threading.Thread(target=task,name='diagnostic-export',daemon=True)
        self.worker.start()
        return True

    def refresh(self):
        def scan():
            self.report(phase='scanning',message='Finding USB storage')
            try:self.report(phase='choose',drives=self.media.scan(),message='Choose a USB drive')
            except Exception:self.report(phase='failed',message='Could not find USB storage; reconnect the drive and refresh')
        return self.launch(scan)

    def export(self, token, runtime):
        def write():
            mount = None
            owned = False
            saved = None
            try:
                self.report(phase='working',message='Checking USB drive',filename=None,guidance='')
                drive = next((d for d in self.media.listing() if d['id'] == token),None)
                if not drive:raise ValueError('USB drive changed or disconnected; refresh and choose it again')
                mount, owned, free = self.media.mounted(drive)
                if free < TOTAL_LIMIT*2+RESERVE:raise ValueError('Not enough free space; at least 20 MB is required')
                bundle = self.bundle(self.folder).collect(runtime,lambda text:self.report(message=text))
                self.report(message='Writing and flushing archive')
                saved = save_bundle(mount,bundle,expected_device=Path(drive['path']).stat().st_rdev)
                if owned:
                    self.media.release(mount);owned = False
                self.report(phase='done',message='Diagnostic logs exported',filename=saved,destination=drive['label'],
                            guidance='Use System > Shut down before unplugging USB. Wait for shutdown, then remove the drive.')
            except Exception as exc:
                useful = {errno.ENOSPC:'USB drive is full',errno.EROFS:'USB filesystem is read-only',
                          errno.EACCES:'No permission to write to this USB drive',errno.EIO:'USB write failed; reconnect the drive',
                          errno.ENODEV:'USB drive disconnected'}
                message = str(exc) if isinstance(exc,ValueError) else useful.get(getattr(exc,'errno',None),'Export failed; reconnect USB and try again')
                self.report(phase='failed',message=message,filename=None,
                            guidance='A failed or partial archive is not a completed export')
            finally:
                if owned:
                    try:self.media.release(mount)
                    except Exception:pass
        return self.launch(write)
