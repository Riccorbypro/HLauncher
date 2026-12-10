"""Local network setup/recovery site and serialized maintenance jobs."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import tempfile
import threading
import time
from . import captive_portal
from .config import RUNTIME_DIR, STATE_DIR, WIFI_POWER_MODES, Preferences
from .obd import VGATE_STATUS, atomic_json as obd_atomic_json, read_json as obd_read_json, vgate_enabled
from .setup_state import SetupState, atomic_json, address
from .storage import configure, execute, status as storage_status
from .wifi_power import BOOT_HOLD, WifiPower
from .wifi_status import sample as sample_wifi

WIFI_PROFILE = Path('/etc/NetworkManager/system-connections/hlauncher-wifi.nmconnection')
VGATE_LOCK = threading.Lock()

VGATE_PANEL = """
<details id="vgate-panel"><summary>Vgate Bluetooth</summary>
<p id="vgate-state" role="status"></p><label for="vgate-device">Adapter</label>
<select id="vgate-device"><option value="">Choose a Vgate</option></select>
<button class="secondary" onclick="vgateAction('scan')">Scan</button>
<button class="secondary" onclick="vgateAction('connect')">Connect</button>
<button class="secondary" onclick="vgateAction('disconnect')">Disconnect</button></details>
<script>
const vgatePanel=document.getElementById('vgate-panel');
const vgateState=document.getElementById('vgate-state');
const vgateDevice=document.getElementById('vgate-device');
let vgatePending=false;
async function vgateStatus(){
 if(!vgatePanel.open||vgatePending)return;
 try{
  const response=await fetch('/api/vgate');
  const view=await response.json();
  if(!response.ok)throw new Error(view.error);
  const chosen=vgateDevice.value;
  vgateDevice.replaceChildren(new Option('Choose a Vgate',''),...(view.devices||[])
   .map(d=>new Option(d.name+' ('+d.address+')',d.address)));
  vgateDevice.value=chosen||view.target||'';
  vgateState.textContent=view.message;
 }catch(error){vgateState.textContent=error.message}
}
async function vgateAction(action){
 if(vgatePending)return;
 vgatePending=true;
 try{
  const response=await fetch('/api/vgate',{method:'POST',headers:{'Content-Type':'application/json'},
   body:JSON.stringify({action,address:vgateDevice.value})});
  const view=await response.json();
  vgateState.textContent=response.ok?'Requested':view.error;
 }catch(error){vgateState.textContent=error.message}finally{vgatePending=false}
}
vgatePanel.addEventListener('toggle',vgateStatus);
setInterval(vgateStatus,2000);
</script>
"""

UPDATER_CONFIG=Path('/etc/hlauncher-updater/config.json')


def request_job(operation, **values):
    if operation not in ('protect','unprotect','pair','hotspot','wifi','wifi_power','wifi_boot','reboot','ssh'):
        raise ValueError('Unknown setup operation')
    # No shell commands are accepted. The daemon owns one fixed request queue.
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    path = STATE_DIR/'maintenance-request.json'
    fd, pending = tempfile.mkstemp(prefix='.maintenance-', dir=STATE_DIR)
    try:
        with os.fdopen(fd,'w') as output:
            json.dump(dict(operation=operation, id=time.time_ns(), **values),output)
            output.flush(); os.fsync(output.fileno())
        os.link(pending, path)
        directory = os.open(STATE_DIR, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        os.unlink(pending)


def job_status(folder=STATE_DIR):
    try: return json.loads((Path(folder)/'maintenance-status.json').read_text())
    except (OSError, ValueError): return {'status': 'Ready'}


def connection_status():
    try:
        item=json.loads((RUNTIME_DIR/'connection.json').read_text())
        if time.monotonic()-item.get('monotonic',0)>5:return {'status':'Waiting for connection service'}
        return item
    except (OSError,ValueError,TypeError):return {'status':'Waiting for connection service'}


def network_status(runtime=None):
    try:
        item=json.loads(((runtime or RUNTIME_DIR)/'network-status.json').read_text())
        if 0<=time.monotonic()-item.get('monotonic',0)<10:return item
    except (OSError,ValueError,TypeError):pass
    return {}


def sample_network(run=execute):
    import ipaddress
    result={'monotonic':time.monotonic()}
    # A LAN address is more useful than the temporary setup hotspot address.
    for device in ('wlan0','eth0'):
        try:text=run(['nmcli','-g','IP4.ADDRESS','device','show',device],timeout=3).stdout
        except (OSError,subprocess.SubprocessError):continue
        for line in text.splitlines():
            try:address=str(ipaddress.IPv4Interface(line.strip()).ip)
            except ValueError:continue
            if not address.startswith('127.'):
                result.update(address=address,device=device)
                if address!='192.168.4.1':return result
    return result


def parse_wifi_scan(output):
    networks = {}
    for line in output.splitlines():
        strength, separator, encoded = line.partition(':')
        if not separator or not re.fullmatch(r'[0-9]{1,3}', strength):
            continue
        ssid = re.sub(r'\\([\\:])', r'\1', encoded)
        if not valid_ssid(ssid):
            continue
        networks[ssid] = max(networks.get(ssid, 0), min(100, int(strength)))
    return sorted(networks, key=lambda ssid: (-networks[ssid], ssid.casefold()))[:100]


def valid_ssid(ssid):
    if not isinstance(ssid, str) or any(ord(char) < 32 or ord(char) == 127 for char in ssid):
        return False
    try:
        return 1 <= len(ssid.encode()) <= 32
    except UnicodeEncodeError:
        return False


def escape_keyfile(value):
    # GKeyFile trims leading whitespace and interprets backslash escapes.
    left = len(value) - len(value.lstrip(' '))
    return r'\s' * left + value[left:].replace('\\', r'\\')



def wifi_country_command(country):
    if os.environ.get('HLAUNCHER_BOARD') == 'btt-pi2':
        return ['iw', 'reg', 'set', country]
    return ['raspi-config', 'nonint', 'do_wifi_country', country]


class Maintenance:
    def __init__(self, state=None, run=execute):
        self.state = state or SetupState(); self.run = run
        self.lock = threading.Lock(); self.ap = False; self.ap_automatic = False
        self.wifi_power = WifiPower(run)
        self.scan_lock = threading.Lock()
        self.networks = []
        self.scan_at = float('-inf')

    def wifi_country(self):
        domain = self.run(['iw', 'reg', 'get'], timeout=5).stdout
        # Some regulatory dumps list a self-managed device below an unset
        # global domain. Use any configured country as the current default.
        match = re.search(r'^country ([A-Z]{2}):', domain, re.MULTILINE)
        return match[1] if match else None

    def default_country(self):
        try:
            country = self.wifi_country()
        except (OSError, subprocess.SubprocessError):
            country = None
        configured = os.environ.get('HLAUNCHER_WIFI_COUNTRY', 'US')
        return country or (configured if re.fullmatch('[A-Z]{2}', configured) else 'US')

    def wifi_scan(self, *, refresh=False):
        # A single radio may reject scans in AP mode. Keep the last successful
        # results from before AP activation and allow manual entry at any time.
        if not self.scan_lock.acquire(blocking=False):
            return dict(networks=self.networks, message='Wi-Fi scan in progress')
        try:
            if self.lock.locked():
                return dict(networks=self.networks, message='Wi-Fi setup is busy')
            if not refresh or self.ap:
                return self._wifi_scan(refresh=refresh)
            # An explicit scan from Ethernet can temporarily wake disabled Wi-Fi.
            try:
                radio = self.run(['nmcli', 'radio', 'wifi'], timeout=3).stdout.strip()
                if radio == 'disabled':
                    self.wifi_power.set_radio(True)
                    try:
                        self.scan_at = float('-inf')
                        return self._wifi_scan(refresh=True)
                    finally:
                        self.wifi_power.set_radio(False)
            except (OSError, subprocess.SubprocessError):
                pass
            return self._wifi_scan(refresh=True)
        finally:
            self.scan_lock.release()

    def _wifi_scan(self, *, refresh):
        if time.monotonic() - self.scan_at < (8 if refresh else 25):
            return self.scan_result
        found = None
        for mode in (('yes', 'no') if refresh else ('auto', 'no')):
            try:
                result = self.run(['nmcli', '--wait', '5', '-t', '-f', 'SIGNAL,SSID',
                                   'device', 'wifi', 'list', 'ifname', 'wlan0', '--rescan', mode],
                                  timeout=6)
                found = parse_wifi_scan(result.stdout)
                if found:
                    break
            except (OSError, subprocess.SubprocessError):
                continue
        if found:
            self.networks = found
            message = ''
        elif self.networks:
            message = 'Showing the last scan. You can also enter a Wi-Fi name.'
        else:
            message = 'No networks found. Enter a Wi-Fi name or try scanning again.'
        self.scan_result = dict(networks=self.networks, message=message)
        self.scan_at = time.monotonic()
        return self.scan_result

    def perform(self, item):
        op = item.get('operation')
        if op == 'protect': return configure(True, self.run)
        if op == 'unprotect': return configure(False, self.run)
        if op == 'pair':
            old = self.state.peer
            if old:
                self.run(['bluetoothctl','remove', old], timeout=10)
            self.state.forget()
            self.run(['systemctl','restart','hlauncher.service'], timeout=15)
            return 'Pairing open for five minutes'
        if op == 'hotspot':
            self.hotspot()
            self.ap_automatic = item.get('automatic') is True
            self.wifi_power.hotspot_started()
            return 'Setup hotspot is ready'
        if op == 'wifi_power':
            mode = item.get('mode')
            if mode not in WIFI_POWER_MODES:
                raise ValueError('Unknown Wi-Fi mode')
            enabled = mode != 'off'
            prefs = Preferences(self.state.folder/'settings.json')
            with self.scan_lock:
                self.wifi_power.set_radio(enabled)
            try:
                prefs.set_wifi_power(mode)
            except OSError:
                self.wifi_power.select(prefs.data['wifi_power'])
                raise
            self.wifi_power.select(mode)
            self.wifi_power.state = 'on' if enabled else 'off'
            if not enabled:
                self.ap = self.ap_automatic = False
            return 'Wi-Fi setting saved'
        if op == 'wifi_boot':
            enabled = item.get('enabled')
            if type(enabled) is not bool:
                raise ValueError('Choose whether to delay Wi-Fi at boot')
            prefs = Preferences(self.state.folder/'settings.json')
            prefs.data['wifi_delay_boot'] = enabled
            prefs.save(force=('wifi_delay_boot',))
            return 'Applies at the next boot'
        if op == 'ssh':
            from .ssh_access import apply
            enabled=item.get('enabled')
            apply(enabled,self.state.folder)
            return 'SSH is on' if enabled else 'SSH is off'
        if op == 'reboot':
            self.run(['systemctl','reboot','--no-block'], timeout=5)
            return 'Restarting'
        if op == 'wifi':
            ssid, password, country = item.get('ssid'), item.get('password'), item.get('country')
            if not valid_ssid(ssid):
                raise ValueError('Enter a valid Wi-Fi name')
            if not isinstance(password,str) or not 8 <= len(password) <= 63 or any(ord(c)<32 or ord(c)==127 for c in password):
                raise ValueError('Use an 8–63 character Wi-Fi password')
            country = self.default_country() if country in (None, '') else country
            if not isinstance(country,str) or not re.fullmatch('[A-Z]{2}', country):
                raise ValueError('Choose a two-letter Wi-Fi country')
            # Password goes to an NM keyfile, never process arguments or logs.
            import configparser
            import uuid
            connection = configparser.ConfigParser(interpolation=None)
            connection.read_dict({'connection': {'id':'HLauncher Wi-Fi','uuid':str(uuid.uuid4()),'type':'wifi'},
                'wifi': {'mode':'infrastructure','ssid':';'.join(map(str, ssid.encode()))+';',
                         'hidden':'true' if item.get('hidden') is True else 'false'},
                'wifi-security': {'key-mgmt':'wpa-psk','psk':escape_keyfile(password)},
                'ipv4': {'method':'auto'}, 'ipv6': {'method':'auto'}})
            with self.scan_lock:
                self.join_wifi(connection, country)
            prefs = Preferences(self.state.folder/'settings.json')
            if prefs.data['wifi_power'] == 'off':
                prefs.set_wifi_power('on')
            self.wifi_power.select(prefs.data['wifi_power'])
            self.wifi_power.state = 'on'
            return 'Wi-Fi connected; reconnect your phone to your normal network'
        raise ValueError('Unknown setup operation')

    def join_wifi(self, connection, country):
        path = WIFI_PROFILE
        previous = path.read_bytes() if path.exists() else None
        was_hotspot = self.ap
        try:
            if self.wifi_country() != country:
                self.run(wifi_country_command(country), timeout=15)
            with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.hlauncher-', delete=False) as pending:
                name = Path(pending.name)
                try:
                    profile = io.StringIO()
                    connection.write(profile, space_around_delimiters=False)
                    pending.write(profile.getvalue().encode())
                    pending.flush()
                    os.fsync(pending.fileno())
                    os.replace(name, path)
                finally:
                    name.unlink(missing_ok=True)
            self.run(['nmcli','connection','load',str(path)],timeout=10)
            self.wifi_power.set_radio(True)
            self.run(['nmcli','--wait','20','connection','up','uuid',connection['connection']['uuid']],timeout=25)
        except (OSError, subprocess.SubprocessError):
            try:
                self.run(['nmcli', 'connection', 'delete', 'uuid', connection['connection']['uuid']],
                         timeout=5)
            except (OSError, subprocess.SubprocessError):
                pass
            try:
                if previous is None:
                    path.unlink(missing_ok=True)
                else:
                    path.write_bytes(previous)
                    self.run(['nmcli','connection','load',str(path)],timeout=10)
            except (OSError, subprocess.SubprocessError):
                pass
            if was_hotspot:
                try:
                    self.run(['nmcli','--wait','15','connection','up','HLauncher Recovery'],timeout=20)
                except (OSError, subprocess.SubprocessError):
                    self.ap = self.ap_automatic = False
            raise ValueError('Could not join Wi-Fi. Check the network name and password, then try again.') from None
        self.ap = self.ap_automatic = False

    def hotspot(self):
        creds = self.state.credentials()
        captive_portal.configure_dns()
        btt = os.environ.get('HLAUNCHER_BOARD') == 'btt-pi2'
        profile, interface = 'HLauncher Recovery', 'wlan0'
        address = f'{captive_portal.ADDRESS}/24'

        def btt_hotspot_active():
            state = self.run(['nmcli','-g','GENERAL.STATE,GENERAL.CONNECTION,IP4.ADDRESS',
                              'device','show',interface], timeout=5).stdout.splitlines()
            return (len(state) >= 3 and state[0].split()[:1] == ['100']
                    and state[1] == profile and address in state[2:])

        def activate_btt():
            command = ['nmcli','--wait','30','connection','up',profile,'ifname',interface]
            try:
                self.run(command, timeout=35)
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
                if isinstance(exc, subprocess.CalledProcessError):
                    detail = str(exc.stderr or exc.stdout or '').lower()
                    supplicant_timeout = exc.returncode == 4 and 'supplicant took too long' in detail
                    if exc.returncode != 3 and not supplicant_timeout:
                        raise
                # The client's timeout does not establish the final device state.
                # Keep a completed AP, or cancel only the stalled setup profile.
                try:
                    if btt_hotspot_active():
                        return
                    self.run(['nmcli','--wait','8','connection','down',profile], check=False, timeout=10)
                except (OSError, subprocess.SubprocessError):
                    pass
                time.sleep(1)
                self.run(command, timeout=35)

        def run(args, stage, **kwargs):
            try:
                return args() if callable(args) else self.run(args, **kwargs)
            except (OSError, subprocess.SubprocessError) as exc:
                # Keep the useful failure, without logging argv (which may contain PSK).
                detail = getattr(exc,'stderr',None) or getattr(exc,'stdout',None) or ''
                if isinstance(detail,bytes):detail=detail.decode(errors='replace')
                detail=' '.join(str(detail).split())
                for secret in (creds['password'],creds['ssid']):
                    detail=detail.replace(secret,'[redacted]')
                detail=re.sub(r'[\x00-\x1f\x7f]','',detail)[:280]
                reason = ('Required Wi-Fi tool is missing: '+('nmcli' if callable(args) else args[0])
                          if isinstance(exc,FileNotFoundError)
                          else 'Wi-Fi command timed out' if isinstance(exc,subprocess.TimeoutExpired)
                          else detail or 'Wi-Fi command failed')
                failure=dict(operation='hotspot',stage=stage,error=type(exc).__name__,
                             returncode=getattr(exc,'returncode',None),reason=reason)
                atomic_json(self.state.folder/'maintenance-failure.json',failure)
                print(json.dumps(dict(state='hotspot_failed',**failure)),flush=True)
                raise ValueError('Hotspot '+stage+': '+reason) from None
        def prepare_country():
            domain = run(['iw','reg','get'],'country check',timeout=5).stdout
            configured = os.environ.get('HLAUNCHER_WIFI_COUNTRY', 'US')
            country = configured if re.fullmatch('[A-Z]{2}', configured) else 'US'
            expected = rf'^\s*country {country}:'
            if btt:
                if not re.search(expected, domain, re.MULTILINE):
                    run(wifi_country_command(country), 'country setup', timeout=15)
                    for _ in range(4):
                        time.sleep(.5)
                        domain = run(['iw','reg','get'],'country check',timeout=5).stdout
                        if re.search(expected, domain, re.MULTILINE):
                            break
            elif not re.search(r'^country [A-Z]{2}:', domain, re.MULTILINE):
                run(wifi_country_command(country), 'country setup', timeout=15)

        if not btt:
            prepare_country()
        # rfkill and NetworkManager keep separate radio state. Enable both, even
        # if the initial boot unblocked rfkill before NM restored a disabled state.
        with self.scan_lock:
            run(['rfkill','unblock','wifi'],'radio enable',timeout=5)
            run(['nmcli','radio','wifi','on'],'radio enable',timeout=10)
            if btt:
                prepare_country()
            else:
                self._wifi_scan(refresh=True)
        profiles = run(['nmcli','-t','-f','NAME','connection','show'],'profile check',timeout=5).stdout.splitlines()
        options = ['802-11-wireless.mode','ap','ipv4.method','shared','ipv4.addresses',address,
                   'ipv6.method','disabled','wifi-sec.key-mgmt','wpa-psk','connection.autoconnect','no']
        if btt:
            # The kernel's world domain permits AP beacons on channel 6 even
            # when it cannot load the configured country's regulatory data.
            options += ['802-11-wireless.band','bg','802-11-wireless.channel','6','ipv4.may-fail','no']
        if profile not in profiles:
            run(['nmcli','connection','add','type','wifi','ifname',interface,'con-name',profile,
                 'ssid',creds['ssid'],'wifi-sec.psk',creds['password'],*options], 'profile creation', timeout=10)
        else:
            command = ['nmcli','connection','modify',profile,'802-11-wireless.ssid',creds['ssid'],
                       'wifi-sec.psk',creds['password']]
            if btt:
                command += ['connection.interface-name',interface,*options]
            run(command, 'profile update', timeout=10)
        if btt:
            run(activate_btt, 'activation')
        else:
            run(['nmcli','--wait','15','connection','up',profile],'activation',timeout=20)
        self.ap = True
        (self.state.folder/'maintenance-failure.json').unlink(missing_ok=True)

    def finish_initial_hotspot(self, setup_complete):
        # A user-requested recovery AP stays up until they connect normal Wi-Fi.
        if not (self.ap and self.ap_automatic and setup_complete and self.state.peer):return False
        self.run(['nmcli','connection','down','HLauncher Recovery'],timeout=10)
        self.ap = False; self.ap_automatic = False
        return True

    def process(self, item):
        if not self.lock.acquire(blocking=False): return False
        try:
            atomic_json(self.state.folder/'maintenance-status.json', {'status':'Working','operation':item.get('operation')})
            try:
                result = self.perform(item)
                atomic_json(self.state.folder/'maintenance-status.json', {'status':'Done','message':result})
            except Exception as exc:
                # Subprocess stderr can contain connection details. Keep errors generic.
                message = str(exc) if isinstance(exc,ValueError) else 'System operation failed; enable debug for diagnosis'
                atomic_json(self.state.folder/'maintenance-status.json', {'status':'Failed','message':message})
                print(json.dumps(dict(state='maintenance_failed',operation=op if (op:=item.get('operation')) else 'unknown',
                                      error=type(exc).__name__)),flush=True)
            return True
        finally: self.lock.release()


PAGE = '''<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>HLauncher setup</title>
<style>
@font-face{font-family:Radio;src:url('/ui-font.ttf');font-weight:700;font-display:swap}*{box-sizing:border-box}[hidden]{display:none!important}body{margin:0;background:#09090d;color:#f5f4fb;font:16px system-ui,sans-serif;--accent:112,12,29}header{height:64px;border-bottom:1px solid rgba(var(--accent),.8);display:flex;align-items:center;gap:12px;padding:0 20px;background:linear-gradient(#25232d,#111017)}header b{font-size:24px;font-weight:500}header small{font-size:12px;color:#a5a0ae}header time{margin-left:auto;font-size:26px}.grid{display:grid;grid-template-columns:repeat(3,5px);gap:3px;margin-right:12px}.grid i{height:5px;background:#eee}main{max-width:640px;padding:24px 20px 48px;margin:auto}h1,h2,button,summary{font-family:Radio,system-ui,sans-serif;font-weight:700}h1{font-size:28px;margin:0 0 12px}h2{font-size:23px;margin:0 0 12px}section,details{margin:28px 0}p{line-height:1.5;margin:8px 0 16px;color:#c2c0cc}.status{padding:12px 0;border-bottom:1px solid #38333f;color:#ddd8e8}label{display:block;color:#c2c0cc;font-size:14px;margin:14px 0 6px}input::file-selector-button{background:#302a39;color:#f5f4fb;border:1px solid #756a82;border-radius:4px;padding:8px 12px;margin-right:12px;font:inherit}input:not([type=checkbox]),select{width:100%;padding:13px 12px;background:#17151d;color:#f4f2fa;border:1px solid #61586b;border-radius:5px;font:inherit}button{display:block;width:100%;min-height:46px;padding:10px 14px;margin:14px 0;background:linear-gradient(rgba(var(--accent),.22),rgba(var(--accent),.10) 50%,rgba(var(--accent),.28)),#161419;border:1px solid rgba(var(--accent),.95);border-radius:6px;color:#f5f4fb;font-size:20px;cursor:pointer}button.secondary{background:#27242e;border-color:#6d6479}button:disabled{opacity:.55;cursor:wait}button:focus-visible,input:focus-visible,summary:focus-visible{outline:2px solid #e5dcef;outline-offset:3px}.row{display:flex;gap:12px}.row>*{flex:1}summary{font-size:22px;cursor:pointer}small{color:#a9a2b4}#notice{color:#b8bbc2}footer{border-top:1px solid #38333f;padding-top:16px;color:#a9a2b4;font-size:13px}
</style></head><body><header><span class="grid" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i></span><b>HLauncher</b><small>by Evan Horsley</small></header><main>
<h1>Wi-Fi</h1><p id="notice" role="status"></p>
<section><h2>Connect the Pi to Wi-Fi</h2><p>Choose a nearby network or enter its name manually.</p>
<form id="wifi-form">
<label for="networks">Nearby networks</label>
<select id="networks"><option value="">Enter Wi-Fi name manually</option></select>
<button id="scan-button" type="button" class="secondary">Scan again</button>
<p id="scan-status" role="status">Scanning for Wi-Fi…</p>
<div id="manual-network">
<label for="ssid">Wi-Fi name</label><input id="ssid" autocomplete="off" placeholder="Network name">
<label><input id="hidden-network" type="checkbox"> Hidden network</label>
</div>
<label for="password">Wi-Fi password</label><input id="password" type="password" autocomplete="new-password" required minlength="8" maxlength="63">
<details><summary>Wi-Fi country</summary><label for="country">Two-letter country code</label>
<input id="country" value="US" maxlength="2" pattern="[a-zA-Z]{2}" autocapitalize="characters"></details>
<button id="connect-button" type="submit">Connect to Wi-Fi</button>
</form></section>
<section><h2>Local update</h2><p>Install a signed .hlu file from your computer. Your settings stay saved; HLauncher restarts after verification.</p>
<label for="updatefile">Update file</label><input type="file" id="updatefile" accept=".hlu"><button id="uploadbutton" onclick="uploadUpdate()">Install local update</button><p id="uploadstatus" role="status"></p></section>

<details>
<summary>Layout themes</summary>
<p>On the radio, open Settings → Appearance → Change theme to preview or switch themes. OEM is the original layout.</p>
<div id="theme-downloads"></div>
<p>Download a starter, edit its JSON, then import it. You can also download and share an installed theme.</p>
<label for="themefile">Theme JSON file</label><input type="file" id="themefile" accept=".json,application/json">
<button class="secondary" onclick="uploadTheme()">Import theme</button><p id="themestatus" role="status"></p>
</details>

<details><summary>Radio pairing</summary><p>On the radio, open Settings → Phone → Connect a phone → Add Bluetooth device. Select HLauncher and confirm the pairing code. To replace the saved radio, reopen pairing below.</p>
<button class="secondary" onclick="act('pair')">Forget radio and reopen pairing</button>
<details><summary>Enter a radio address manually</summary><p>Use this only if the radio was not recognized automatically.</p><label for="peer">Bluetooth address</label><input id="peer" placeholder="AA:BB:CC:DD:EE:FF"><button class="secondary" onclick="manual()">Allow this radio for five minutes</button></details></details>
<details><summary>Support</summary><p>Debug mode enables the hardware tests and detailed logging on the Pi.</p><button class="secondary" onclick="debug()">Toggle debug mode</button><button id="capture" class="secondary" hidden onclick="location.href='/debug-capture'">Download latest debug capture</button><button class="secondary" onclick="location.href='/report'">Download diagnostic summary</button></details>

<script>
const themes={Blue:'34,20,170',Red:'112,12,29',Green:'10,105,59',Amber:'148,81,9',Purple:'98,25,154',Graphite:'72,85,104'};
async function post(path,data){try{let r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});let v=await r.json();if(!r.ok)throw new Error(v.error||'Request failed');document.getElementById('notice').textContent='Requested';refresh();return true}catch(e){document.getElementById('notice').textContent=e.message;return false}}
function act(operation){if(operation==='pair'&&!confirm('Forget the saved radio and restart pairing?'))return;post('/api/job',{operation})}
function manual(){post('/api/manual',{address:document.getElementById('peer').value})}
const wifiForm=document.getElementById('wifi-form');
const networks=document.getElementById('networks');
const ssid=document.getElementById('ssid');
const country=document.getElementById('country');
const password=document.getElementById('password');
const scanButton=document.getElementById('scan-button');
let countryEdited=false;
country.addEventListener('input',()=>countryEdited=true);
networks.addEventListener('change',()=>{document.getElementById('manual-network').hidden=Boolean(networks.value)});
async function scanWifi(refresh=false){
    const status=document.getElementById('scan-status');
    scanButton.disabled=true;
    status.textContent='Scanning for Wi-Fi…';
    try{
        const response=await fetch(refresh?'/api/wifi-networks?refresh=1':'/api/wifi-networks');
        if(!response.ok)throw new Error('Could not scan. Enter a Wi-Fi name or try again.');
        const scan=await response.json();
        const picked=networks.value;
        networks.replaceChildren(new Option('Enter Wi-Fi name manually',''));
        for(const name of scan.networks)networks.add(new Option(name,name));
        if(scan.networks.includes(picked))networks.value=picked;
        networks.dispatchEvent(new Event('change'));
        if(!countryEdited)country.value=scan.country;
        status.textContent=scan.message;
    }catch(error){status.textContent=error.message}
    finally{scanButton.disabled=false}
}
scanButton.onclick=()=>scanWifi(true);
wifiForm.onsubmit=async event=>{
    event.preventDefault();
    const name=networks.value||ssid.value;
    if(!name){document.getElementById('notice').textContent='Choose a network or enter its name.';ssid.focus();return}
    const button=document.getElementById('connect-button');
    button.disabled=true;
    try{
        const queued=await post('/api/job',{operation:'wifi',ssid:name,password:password.value,
            country:countryEdited?country.value.toUpperCase():null,
            hidden:!networks.value&&document.getElementById('hidden-network').checked});
        if(queued){
            password.value='';
            document.getElementById('notice').textContent='The Pi is switching networks. Join that Wi-Fi and open hlauncher.local. If connection fails, rejoin the setup hotspot.';
        }
    }finally{button.disabled=false}
};
scanWifi();
async function uploadUpdate(){let file=document.getElementById('updatefile').files[0];if(!file){document.getElementById('uploadstatus').textContent='Choose a .hlu file';return}if(!confirm('Install this signed update and restart HLauncher? Your plugins and their data will be kept. Some plugins may stop working after this update.'))return;let button=document.getElementById('uploadbutton');button.disabled=true;document.getElementById('uploadstatus').textContent='Uploading…';try{let response=await fetch('/api/update-file',{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:file});let data=await response.json();if(!response.ok)throw new Error(data.error||'Upload failed');document.getElementById('uploadstatus').textContent='Uploaded. Verifying and installing; HLauncher will restart.'}catch(error){document.getElementById('uploadstatus').textContent=error.message}finally{button.disabled=false}}
function debug(){post('/api/debug',{})}
async function loadThemeDownloads(){
    const response=await fetch('/api/layout-themes');
    if(!response.ok)throw new Error('Could not load themes. Reload the setup page to retry.');
    const data=await response.json();
    const starters=new Map(Object.entries(data.templates));
    const list=document.getElementById('theme-downloads');
    list.replaceChildren();
    for(const theme of data.themes){
        const starter=starters.get(theme.id);
        const download=starter||theme;
        const button=document.createElement('button');
        button.className='secondary';
        button.textContent='Download '+theme.name+(starter?' starter':'');
        button.onclick=()=>{
            const link=document.createElement('a');
            const url=URL.createObjectURL(new Blob([JSON.stringify(download,null,2)+'\\n'],{type:'application/json'}));
            link.href=url;
            link.download=download.id+'.json';
            link.click();
            setTimeout(()=>URL.revokeObjectURL(url),1000);
        };
        list.append(button);
    }
}
async function uploadTheme(){
    const file=document.getElementById('themefile').files[0];
    const status=document.getElementById('themestatus');
    if(!file||file.size>8192){status.textContent='Choose a theme JSON file no larger than 8 KiB.';return}
    try{
        const response=await fetch('/api/layout-themes',{method:'POST',headers:{'Content-Type':'application/json'},body:file});
        const data=await response.json();
        if(!response.ok)throw new Error(data.error||'Import failed');
        status.textContent='Imported '+data.name+'. Reopen Change theme on the radio.';
        await loadThemeDownloads().catch(()=>{});
    }catch(error){status.textContent=error.message}
}
loadThemeDownloads().catch(error=>{document.getElementById('themestatus').textContent=error.message})
async function refresh(){try{let r=await fetch('/api/status');let data=await r.json();document.body.style.setProperty('--accent',themes[data.theme]||(/^#[0-9A-Fa-f]{6}$/.test(data.theme||'')?[1,3,5].map(i=>parseInt(data.theme.slice(i,i+2),16)).join(','):themes.Red));document.getElementById('capture').hidden=!data.debug;let job=data.maintenance||{};if(job.status==='Working')document.getElementById('notice').textContent='Applying connection changes…';else if(job.status==='Failed')document.getElementById('notice').textContent=job.message||job.status;else if(job.status==='Done')document.getElementById('notice').textContent=''}catch{}}
refresh();setInterval(refresh,3000)
</script></main></body></html>'''


def handler_for(state, maintenance):
    names = {'hlauncher.local', socket.gethostname().lower().removesuffix('.local') + '.local'}

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup(); self.connection.settimeout(10)
        def log_message(self, *args): pass
        def send(self, code, data, kind='application/json'):
            raw = data.encode() if isinstance(data,str) else json.dumps(data).encode()
            self.send_response(code); self.send_header('Content-Type',kind)
            self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Content-Length',str(len(raw))); self.end_headers()
            if getattr(self, 'command', None) != 'HEAD':
                self.wfile.write(raw)
        def local_host(self):
            address, port = self.connection.getsockname()[:2]
            authority = self.headers.get('Host', '').lower()
            allowed = {f'{name}:{port}' for name in names | {address}}
            if port == 80:
                allowed.update(names | {address})
            return authority in allowed

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            hotspot = self.connection.getsockname()[0] == captive_portal.ADDRESS
            if not self.local_host() or (hotspot and self.path in (
                    '/hotspot-detect.html', '/generate_204', '/gen_204', '/connecttest.txt', '/ncsi.txt')):
                if hotspot:
                    return captive_portal.redirect(self)
                return self.send(403, {'error':'Host rejected'})
            if self.path == '/':
                content = PAGE
                if hotspot and vgate_enabled():
                    marker = '<details><summary>Support</summary>'
                    content = PAGE.replace(marker, marker + VGATE_PANEL, 1)
                return self.send(200,content,'text/html; charset=utf-8')
            if getattr(self, 'command', None) == 'HEAD':
                return self.send(404, {'error':'Not found'})
            if self.path in ('/api/wifi-networks', '/api/wifi-networks?refresh=1'):
                refresh = self.path.endswith('?refresh=1')
                if refresh and self.headers.get('Sec-Fetch-Site') in ('cross-site', 'same-site'):
                    return self.send(403, {'error':'Origin rejected'})
                scan = maintenance.wifi_scan(refresh=refresh)
                return self.send(200, dict(scan, country=maintenance.default_country()))
            if self.path == '/api/layout-themes':
                from .themes import OEM, Themes
                themes = Themes(state.folder)
                return self.send(200, {'themes': [theme.document() for theme in themes.choices.values()
                                                  if theme is not OEM], 'templates': themes.templates()})
            if self.path == '/ui-font.ttf':
                path=Path(__file__).parent/'ui/assets/fonts/BarlowCondensed-SemiBold.ttf'
                self.send_response(200);self.send_header('Content-Type','font/ttf')
                self.send_header('Content-Length',str(path.stat().st_size));self.end_headers()
                with path.open('rb') as source:
                    while block:=source.read(65536):self.wfile.write(block)
                return
            prefs = Preferences(state.folder/'settings.json')
            if self.path == '/api/vgate':
                if not hotspot or not vgate_enabled() or not prefs.data['debug_mode']:
                    return self.send(403, {'error':'Use the Pi hotspot and enable Debug mode first'})
                status = obd_read_json(VGATE_STATUS)
                view = {key:status[key] for key in ('devices','target','message') if key in status}
                view.setdefault('message','Waiting for CarHome')
                return self.send(200,view)
            if self.path == '/api/status':
                return self.send(200,dict(radio=state.peer or 'Waiting for pairing',
                    setup_complete=prefs.data['setup_complete'], debug=prefs.data['debug_mode'],
                    maintenance=job_status(state.folder),connection=connection_status(),
                    network=network_status(),theme=prefs.data['tile_color']))
            if self.path == '/debug-capture':
                if not prefs.data['debug_mode']:return self.send(403,{'error':'Enable debug mode first'})
                files=sorted((state.folder/'protocol-captures').glob('protocol-*.jsonl'))
                if not files:return self.send(404,{'error':'No capture recorded yet'})
                with files[-1].open('rb') as source:raw=source.read(8*1024*1024)
                self.send_response(200);self.send_header('Content-Type','application/x-ndjson')
                self.send_header('Content-Disposition','attachment; filename="'+files[-1].name+'"')
                self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(raw)))
                self.end_headers();self.wfile.write(raw);return
            if self.path == '/report':
                # Production summary contains no raw packets, phone data or network passwords.
                return self.send(200,dict(maintenance=job_status(state.folder),storage=storage_status(),
                    debug=prefs.data['debug_mode'],radio_verified=bool(state.peer)))
            self.send(404,{'error':'Not found'})
        def upload_update(self):
            from . import updater, update_client
            import fcntl
            if self.headers.get('Content-Type')!='application/octet-stream':
                return self.send(415,{'error':'Choose a signed .hlu file'})
            config=updater.read(UPDATER_CONFIG)
            if not config:return self.send(409,{'error':'Requires an update-enabled image'})
            inbox=Path(config['root'])/'inbox';inbox.mkdir(mode=0o700,parents=True,exist_ok=True)
            lock=(inbox/'.upload-lock').open('a')
            try:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                info=update_client.status(state.folder)
                if info.get('phase') in ('checking','downloading','installing'):
                    return self.send(409,{'error':'Another update operation is running'})
                size=int(self.headers.get('Content-Length','0'))
                if not 0<size<=updater.MAX_LOCAL_UPDATE:raise ValueError('Invalid update file size')
                if (inbox/'local-update.hlu').exists() or (state.folder/'update-request.json').exists():
                    return self.send(409,{'error':'An update is already queued'})
                import shutil
                if shutil.disk_usage(inbox).free<size*2+updater.RESERVE:raise ValueError('Not enough storage for this file')
                partial=inbox/'.upload.part'
                try:
                    with partial.open('wb') as output:
                        remaining=size
                        deadline=time.monotonic()+600
                        while remaining:
                            budget=deadline-time.monotonic()
                            if budget<=0:raise TimeoutError('Update upload deadline exceeded')
                            self.connection.settimeout(min(10,budget))
                            block=self.rfile.read1(min(65536,remaining))
                            if not block:raise ValueError('Upload was interrupted')
                            output.write(block);remaining-=len(block)
                        if time.monotonic()>=deadline:raise TimeoutError('Update upload deadline exceeded')
                        self.connection.settimeout(10)
                        output.flush();os.fsync(output.fileno())
                    os.replace(partial,inbox/'local-update.hlu');updater.sync_dir(inbox)
                    try:update_client.request('import',state.folder)
                    except Exception:
                        (inbox/'local-update.hlu').unlink(missing_ok=True)
                        raise
                finally:
                    partial.unlink(missing_ok=True)
                    self.connection.settimeout(10)
                self.send(202,{'status':'Local update queued'})
            except BlockingIOError:self.send(409,{'error':'Another upload is running'})
            except (OSError,ValueError):self.send(400,{'error':'Local update upload failed; check storage and retry'})
            finally:lock.close()

        def do_POST(self):
            origin = self.headers.get('Origin')
            if (self.headers.get('Sec-Fetch-Site') in ('cross-site', 'same-site')
                    or (origin and origin != 'http://'+self.headers.get('Host', ''))):
                return self.send(403,{'error':'Origin rejected'})
            if not self.local_host():
                return self.send(403, {'error':'Host rejected'})
            if self.path=='/api/update-file':return self.upload_update()
            if self.headers.get('Content-Type','').split(';')[0] != 'application/json':
                return self.send(415,{'error':'JSON required'})
            try:
                size = int(self.headers.get('Content-Length','0'))
                from .themes import MAX_BYTES
                limit = MAX_BYTES if self.path == '/api/layout-themes' else 4096
                if not 0 < size <= limit: raise ValueError('Invalid request size')
                data = json.loads(self.rfile.read(size))
                if not isinstance(data,dict): raise ValueError('Invalid request')
                if self.path == '/api/layout-themes':
                    from .themes import Themes
                    try:
                        theme = Themes(state.folder).install_document(data)
                    except ValueError as exc:
                        return self.send(400, {'error': str(exc)})
                    return self.send(201, {'id': theme.id, 'name': theme.name})
                elif self.path == '/api/vgate':
                    prefs = Preferences(state.folder/'settings.json')
                    if (self.connection.getsockname()[0] != captive_portal.ADDRESS
                            or not vgate_enabled() or not prefs.data['debug_mode']):
                        return self.send(403, {'error':'Use the Pi hotspot and enable Debug mode first'})
                    action = data.get('action')
                    if action not in ('scan','connect','disconnect'):
                        raise ValueError('Unknown Vgate operation')
                    status = obd_read_json(VGATE_STATUS)
                    if status.get('state') == 'paused' and action != 'disconnect':
                        return self.send(409, {'error':'Connect CarHome first'})
                    fields = {}
                    if action == 'connect':
                        selected = data.get('address')
                        if selected not in [item['address'] for item in status.get('devices', [])]:
                            return self.send(409, {'error':'Scan and select an adapter first'})
                        fields['address'] = selected
                    with VGATE_LOCK:
                        obd_atomic_json(state.folder/'obd'/'command.json',
                                        dict(id=time.time_ns(), time=time.time(), action=action, **fields))
                elif self.path == '/api/debug':
                    prefs = Preferences(state.folder/'settings.json'); prefs.data['debug_mode'] = not prefs.data['debug_mode']; prefs.save()
                elif self.path == '/api/manual':
                    peer = address(data.get('address',''))
                    if state.peer: raise ValueError('Forget the saved radio first')
                    state.open_pairing()
                    atomic_json(state.folder/'manual-peer.json',{'address':peer,'expires':time.time()+300})
                elif self.path == '/api/job':
                    if data.get('operation') not in ('pair','wifi'): raise ValueError('Operation unavailable here')
                    if maintenance.lock.locked(): raise ValueError('An operation is already running')
                    if data['operation'] == 'pair':
                        request_job('pair')
                    else:
                        request_job('wifi', ssid=data.get('ssid'), password=data.get('password'),
                                    country=data.get('country'), hidden=data.get('hidden') is True)
                else: return self.send(404,{'error':'Not found'})
                self.send(202,{'status':'Requested'})
            except (ValueError,TypeError,OSError,RecursionError): self.send(400,{'error':'Invalid setup request'})
    return Handler


class RecoveryServer(ThreadingHTTPServer):
    daemon_threads = True
    def __init__(self, *args):
        self.slots=threading.BoundedSemaphore(16)
        super().__init__(*args)
    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:super().process_request(request,client_address)
        except BaseException:
            self.slots.release()
            raise
    def process_request_thread(self, request, client_address):
        try:super().process_request_thread(request,client_address)
        finally:self.slots.release()


def main():
    from .update_client import status as update_status
    state = SetupState()
    maintenance = Maintenance(state)
    def worker():
        seen = None; hotspot_attempted = False
        boot_deadline = time.monotonic() + 45
        manager_ready = False
        while True:
            try:
                if not manager_ready:
                    manager = maintenance.run(['systemctl', 'show', '-p', 'ActiveState', '--value',
                                               'NetworkManager.service'], timeout=3).stdout.strip()
                    if manager != 'active':
                        time.sleep(2)
                        continue
                    manager_ready = True
                    try:
                        active = maintenance.run(['nmcli', '-g', 'GENERAL.CONNECTION',
                                                  'device', 'show', 'wlan0'], timeout=3).stdout.strip()
                        if active == 'HLauncher Recovery':
                            maintenance.ap = True
                            maintenance.wifi_power.hotspot_started()
                            saved = maintenance.run(['nmcli', '--show-secrets', '-g', 'wifi-sec.psk',
                                                     'connection', 'show', active], timeout=3).stdout.strip()
                            if saved and saved != state.credentials()['password']:
                                maintenance.process({'operation':'hotspot'})
                    except (OSError, subprocess.SubprocessError):
                        pass
                released_boot_hold = False
                if BOOT_HOLD.exists():
                    if time.monotonic() < boot_deadline:
                        launcher = maintenance.run(['systemctl', 'show', '-p', 'ActiveState', '--value',
                                                    'hlauncher.service'], timeout=3).stdout.strip()
                        if launcher != 'active':
                            time.sleep(2)
                            continue
                    BOOT_HOLD.unlink(missing_ok=True)
                    released_boot_hold = True
            except (OSError, subprocess.SubprocessError):
                time.sleep(2)
                continue
            path = STATE_DIR/'maintenance-request.json'
            try:
                item = json.loads(path.read_text())
                if item.get('id') != seen and not maintenance.lock.locked():
                    seen = item.get('id'); path.unlink(missing_ok=True); maintenance.process(item)
            except (OSError,ValueError,TypeError): pass
            prefs = Preferences(state.folder/'settings.json')
            if not hotspot_attempted and not state.peer:
                hotspot_attempted = True
                try:
                    connected = maintenance.run(['nmcli','-g','GENERAL.STATE','device','show','wlan0'],timeout=5).stdout.startswith('100')
                except (OSError,subprocess.SubprocessError): connected = False
                if not connected and released_boot_hold and prefs.data['wifi_power'] != 'off':
                    try:
                        maintenance.wifi_power.set_radio(True)
                        maintenance.run(['nmcli','--wait','12','device','connect','wlan0'], timeout=15)
                        connected = True
                    except (OSError,subprocess.SubprocessError):
                        connected = False
                if not connected and prefs.data['wifi_power'] != 'off':
                    maintenance.process({'operation':'hotspot','automatic':True})
            try: maintenance.finish_initial_hotspot(prefs.data['setup_complete'])
            except (OSError, subprocess.SubprocessError): pass
            try:
                from .ssh_access import refresh
                refresh()
            except OSError:pass
            wifi_mode = prefs.data['wifi_power']
            try:
                wifi_state = maintenance.wifi_power.tick(
                    wifi_mode, setup_hotspot=maintenance.ap,
                    updating=update_status(state.folder).get('phase') in ('checking','downloading','installing'))
                if wifi_state in ('off', 'asleep'):
                    maintenance.ap = maintenance.ap_automatic = False
            except (OSError, subprocess.SubprocessError):
                wifi_state = 'unavailable'
            try:
                network = sample_network(maintenance.run)
                network.update(sample_wifi(maintenance.run))
                atomic_json(RUNTIME_DIR/'network-status.json',
                            dict(network, wifi_mode=wifi_mode, wifi_state=wifi_state,
                                 wifi_delay_boot=prefs.data['wifi_delay_boot']), durable=False)
            except OSError:pass
            time.sleep(2)
    handler = handler_for(state, maintenance)
    legacy = RecoveryServer(('0.0.0.0', 8080), handler)
    try:
        server = RecoveryServer(('0.0.0.0', 80), handler)
    except OSError as exc:
        print(json.dumps(dict(state='recovery_port_unavailable', port=80, errno=exc.errno)), flush=True)
        with legacy:
            threading.Thread(target=worker, daemon=True).start()
            legacy.serve_forever()
        return
    with server, legacy:
        threading.Thread(target=worker, daemon=True).start()
        threading.Thread(target=legacy.serve_forever, daemon=True).start()
        try:
            server.serve_forever()
        finally:
            legacy.shutdown()


if __name__ == '__main__': main()
