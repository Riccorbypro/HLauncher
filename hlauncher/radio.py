"""HondaLink Bluetooth profile owner. Protocol payload handling matches V42."""


class ProfileRegistry:
    """Re-register local profiles after bluetoothd releases them or changes owner."""
    def __init__(self, entries, manager, event):
        self.entries, self.manager, self.event = entries, manager, event
        self.errors = {}

    def lost(self):
        for path, profile, options in self.entries:
            profile.registered = False
            profile.close_all()

    def tick(self):
        for path, profile, options in self.entries:
            if profile.registered: continue
            try:
                self.manager().RegisterProfile(path, profile.uuid, options)
                profile.registered = True
                self.errors.pop(path, None)
                self.event(state='registered', uuid=profile.uuid, channel=int(options['Channel']))
            except Exception as exc:
                error=str(exc)
                if self.errors.get(path)!=error:
                    self.event(state='profile_registration_waiting',uuid=profile.uuid,error=error)
                    self.errors[path]=error
        return True


def main():
    import argparse, os, socket
    from concurrent.futures import ThreadPoolExecutor
    from hlauncher.config import RADIO_PATH, RADIO_ADDRESS
    from hlauncher.protocol_diagnostics import ProtocolDiagnostics
    from hlauncher.protocol.session import StartProbe
    from hlauncher.touch import decode_touch
    from hlauncher.bootstrap import BootstrapLauncher
    from hlauncher.audio_process import MixerExited
    from hlauncher.config import RUNTIME_DIR, STATE_DIR
    from hlauncher.setup_state import SetupState, atomic_json, address
    from hlauncher.event_log import EventLog
    import dbus, dbus.service, dbus.mainloop.glib
    from gi.repository import GLib

    p = argparse.ArgumentParser()
    p.add_argument("--seconds", type=int, default=900)
    a = p.parse_args()
    protocols = ProtocolDiagnostics(vehicle_path=STATE_DIR/'vehicle-last-known.json')
    event = EventLog(protocols)
    state = SetupState()
    launcher = BootstrapLauncher(event, protocols, state)
    launch_app = launcher.launch
    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
    bus = dbus.SystemBus()
    loop = GLib.MainLoop()
    auth_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="radio-auth")
    if not state.path.exists() and RADIO_ADDRESS != '00:00:00:00:00:00':
        try:
            values = dbus.Interface(bus.get_object('org.bluez', RADIO_PATH),
                                    'org.freedesktop.DBus.Properties').GetAll('org.bluez.Device1')
            if values.get('Paired'):
                atomic_json(state.path, {'address': address(RADIO_ADDRESS), 'verified': True})
        except (ValueError, dbus.DBusException):
            pass
    import signal

    # Normal service stops run the existing cleanup and restore console mode.
    GLib.unix_signal_add(
        GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: (loop.quit(), False)[1]
    )
    GLib.unix_signal_add(
        GLib.PRIORITY_DEFAULT, signal.SIGINT, lambda: (loop.quit(), False)[1]
    )

    class Profile(dbus.service.Object):
        def __init__(self, path, uuid):
            super().__init__(bus, path)
            self.uuid = uuid
            self.registered = False
            self.sockets = {}
            self.watches = {}
            self.parsers = {}
            self.tx = {}
            self.txw = {}

        @dbus.service.method("org.bluez.Profile1", in_signature="", out_signature="")
        def Release(self):
            self.registered = False
            self.close_all()
            event(state="released", uuid=self.uuid)

        @dbus.service.method(
            "org.bluez.Profile1", in_signature="oha{sv}", out_signature=""
        )
        def NewConnection(self, device, fd, props):
            if str(device) in self.sockets:
                self.RequestDisconnection(device)
            n = fd.take()
            try:
                values = dbus.Interface(bus.get_object('org.bluez', device),
                                        'org.freedesktop.DBus.Properties').GetAll('org.bluez.Device1')
                peer = address(values.get('Address',''))
                permitted = bool(values.get('Paired')) and state.allowed(peer)
            except (ValueError, dbus.DBusException):
                permitted = False
            if not permitted:
                os.close(n)
                raise dbus.exceptions.DBusException(
                    "Peer not permitted", name="org.bluez.Error.Rejected"
                )
            launcher.set_peer(peer)
            s = socket.socket(fileno=n)
            s.setblocking(False)
            self.sockets[str(device)] = s
            if self.uuid.endswith("cafe"):
                launcher.session_changed(connected=True, authenticated=False)
            self.parsers[str(device)] = StartProbe(launch_app=launch_app, vehicle_scope=launcher.vehicle_scope,
                                                   auth_executor=auth_executor)
            self.watches[str(device)] = GLib.io_add_watch(
                s.fileno(),
                GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR,
                self.read,
                str(device),
            )
            event(state="connected", uuid=self.uuid, device=str(device))

        def read(self, fd, cond, device):
            try:
                b = self.sockets[device].recv(4096)
                if b:
                    event(state="rx", uuid=self.uuid, hex=b.hex())
                    if self.uuid.endswith("cafe"):
                        events, replies = self.parsers[device].feed(b)
                        carhome_sid = self.parsers[device].carhome_honda_session
                        carhome_touch = carhome_sid is not None and any(
                            e.get('state') == 'honda_touch_candidate' and e.get('session') == carhome_sid
                            for e in events
                        )
                        if carhome_touch:
                            self.queue_replies(device, replies, immediate=True)
                        for e in events:
                            if (e.get('state') == 'honda_authentication_result_received'
                                    and e.get('result') == 1 and launcher.peer_address):
                                state.verify(launcher.peer_address)
                            event(uuid=self.uuid, **e)
                            launcher.inputs.receive_iap_remote(e)
                            if e.get('state') == 'honda_frame' and e.get('message') != 0x43:
                                payload=e.get('payload','')
                                launcher.inputs.observe('hondalink',f"Message 0x{e['message']:02x} / {len(payload)//2} bytes",
                                                        bytes=len(payload)//2)
                            if e.get('state') == 'honda_steering_mode':
                                launcher.inputs.steering_mode=e['mode']
                                launcher.inputs.observe('hondalink',f"Steering mode {e['mode']}",recognized=True)
                            if e.get("state") == "iap_accessory_key_proof":
                                launcher.session_changed(
                                    authenticated=bool(e.get("verified"))
                                )
                            if e.get("state") == "honda_touch_candidate":
                                try:
                                    touch = decode_touch(bytes.fromhex(e["payload"]))
                                    event(
                                        state="honda_touch_decoded",
                                        session=e["session"],
                                        **touch
                                    )
                                    try:
                                        launcher.update(touch)
                                    except Exception as exc:
                                        event(
                                            state="touch_overlay_error", error=str(exc)
                                        )
                                except ValueError as exc:
                                    event(
                                        state="honda_touch_invalid",
                                        error=str(exc),
                                        payload=e["payload"],
                                    )
                        if not carhome_touch:
                            self.queue_replies(device, replies)
                    return True
            except BlockingIOError:
                return True
            except OSError as e:
                event(state="socket_error", uuid=self.uuid, error=str(e))
            self.sockets.pop(device).close()
            if device in self.txw:
                GLib.source_remove(self.txw.pop(device))
            self.tx.pop(device, None)
            if parser := self.parsers.pop(device, None):
                parser.cancel_auth()
            if self.uuid.endswith("cafe"):
                launcher.session_changed(connected=False, authenticated=False)
            self.watches.pop(device, None)
            event(state="closed", uuid=self.uuid)
            return False

        def queue_replies(self, device, replies, *, immediate=False):
            for reply in replies:
                event(state='protocol_tx', uuid=self.uuid, hex=reply.hex())
                self.tx.setdefault(device, bytearray()).extend(reply)
            if immediate and self.tx.get(device) and device in self.sockets:
                try:
                    self.send_pending(device)
                except BlockingIOError:
                    pass
            if self.tx.get(device) and device not in self.txw and device in self.sockets:
                self.txw[device] = GLib.io_add_watch(self.sockets[device].fileno(),
                    GLib.IO_OUT | GLib.IO_HUP | GLib.IO_ERR, self.write, device)

        def send_pending(self, device):
            pending = self.tx.get(device)
            if not pending:
                return 0
            sent = self.sockets[device].send(pending)
            if not sent:
                raise OSError("write channel closed")
            del pending[:sent]
            event(state="tx_bytes", uuid=self.uuid, count=sent)

        def write(self, fd, cond, device):
            try:
                if cond & (GLib.IO_HUP | GLib.IO_ERR):
                    raise OSError("write channel closed")
                self.send_pending(device)
                if self.tx.get(device):
                    return True
            except BlockingIOError:
                return True
            except (OSError, KeyError) as e:
                event(state="tx_error", error=str(e))
            self.txw.pop(device, None)
            return False

        @dbus.service.method("org.bluez.Profile1", in_signature="o", out_signature="")
        def RequestDisconnection(self, device):
            key = str(device)
            self.tx.pop(key, None)
            if parser := self.parsers.pop(key, None):
                parser.cancel_auth()
            if key in self.txw:
                GLib.source_remove(self.txw.pop(key))
            if key in self.watches:
                GLib.source_remove(self.watches.pop(key))
            if key in self.sockets:
                self.sockets.pop(key).close()
                event(state='closed',uuid=self.uuid,device=key)
                if self.uuid.endswith("cafe"):
                    launcher.session_changed(connected=False, authenticated=False)

        def close_all(self):
            for device in list(self.sockets):
                self.RequestDisconnection(device)

    restart = False

    def draw_tick():
        nonlocal restart
        try:
            event.refresh()
            for _, profile in profiles:
                for device, parser in profile.parsers.items():
                    if parser.pending_auth is None:
                        continue
                    changes, replies = parser.poll_auth()
                    for item in changes:
                        event(uuid=profile.uuid, **item)
                        if item['state'] == 'iap_accessory_key_proof':
                            launcher.session_changed(authenticated=item['verified'])
                    profile.queue_replies(device, replies)
            launcher.tick()
            import time
            now=time.monotonic()
            if now-getattr(launcher,'scope_checked',0)>=.1:
                launcher.scope_checked=now
                for _,profile in profiles:
                    if not profile.uuid.endswith('cafe'):continue
                    for device,parser in list(profile.parsers.items()):
                        changes,replies=parser.sync_vehicle_scope(
                            refresh=getattr(launcher.ui, 'vehicle_refresh_serial', 0))
                        for item in changes:event(uuid=profile.uuid,**item)
                        profile.queue_replies(device,replies)
                if launcher.display_test and now >= launcher.display_test[1]:
                    action, _ = launcher.display_test
                    launcher.display_test = None
                    for _, profile in profiles:
                        if not profile.uuid.endswith('cafe'):
                            continue
                        for device, parser in list(profile.parsers.items()):
                            if device not in profile.sockets:
                                continue
                            changes, replies = parser.request_display_test(action)
                            for item in changes:
                                event(uuid=profile.uuid, **item)
                            profile.queue_replies(device, replies)
                            break
                        else:
                            event(state='honda_display_test_result', action=action, status='Radio disconnected')
        except MixerExited as exc:
            restart = True
            event(state='audio_process_error', error=str(exc))
            loop.quit()
            return False
        except Exception as exc:
            event(state="touch_overlay_error", error=str(exc))
        return True

    def protocol_tick():
        import time
        connection=dict(connected=bool(launcher.session.get('connected')),
                        authenticated=bool(launcher.session.get('authenticated')),
                        hondalink_ready=any(parser.vehicle_auth_sessions for _, profile in profiles
                            for parser in profile.parsers.values()), monotonic=time.monotonic())
        try: atomic_json(RUNTIME_DIR/'connection.json',connection,durable=False)
        except OSError as exc:event(state='connection_status_error',error=str(exc))
        from hlauncher import __version__
        try: atomic_json(RUNTIME_DIR/'update-health.json',
                         dict(version=__version__,monotonic=time.monotonic(),
                              profiles_ready=all(profile.registered for _,profile in profiles)),durable=False)
        except OSError as exc:event(state='update_health_error',error=str(exc))
        for _, profile in profiles:
            if profile.uuid.endswith('cafe'):
                for parser in list(profile.parsers.values()):
                    for item in parser.tick():
                        event(uuid=profile.uuid, **item)
        return True

    # Availability sampling is faster than scanout; KMS still paces actual frames.
    GLib.timeout_add(4, draw_tick)
    profiles = []
    entries = []
    def manager():
        # A fresh proxy resolves the new unique bus owner after a daemon restart.
        return dbus.Interface(bus.get_object("org.bluez", "/org/bluez"), "org.bluez.ProfileManager1")
    registry = ProfileRegistry(entries, manager, event)
    def bluetooth_owner(name, old, new):
        if old != new:
            registry.lost()
            if new: GLib.idle_add(lambda: (registry.tick(), False)[1])
    bus.add_signal_receiver(bluetooth_owner, dbus_interface='org.freedesktop.DBus',
                            signal_name='NameOwnerChanged', arg0='org.bluez')
    try:
        for i, (uuid, channel) in enumerate([
            ("00001101-0000-1000-8000-00805f9b34fb", 10),
            ("00000000-deca-fade-deca-deafdecacafe", 11),
        ]):
            path = "/hlauncher/profile" + str(i)
            profile = Profile(path, uuid)
            profiles.append((path, profile))
            entries.append((path, profile, {
                "Name": dbus.String("HLauncher"), "Role": dbus.String("server"),
                "Channel": dbus.UInt16(channel), "RequireAuthentication": dbus.Boolean(True),
                "RequireAuthorization": dbus.Boolean(False), "AutoConnect": dbus.Boolean(False),
            }))
        from hlauncher.boot import notify_ready
        announced=False
        def ready_tick():
            nonlocal announced
            registry.tick()
            if not announced and all(profile.registered for _,profile in profiles):
                announced=True
                event(state='bluetooth_profiles_ready')
                notify_ready()
                launcher.prepare()
            return True
        ready_tick()
        GLib.timeout_add_seconds(2, ready_tick)
        GLib.timeout_add_seconds(1, protocol_tick)
        if a.seconds > 0:
            GLib.timeout_add_seconds(a.seconds, lambda: (loop.quit(), False)[1])
        loop.run()
    finally:
        for path, profile in profiles:
            profile.close_all()
            try:
                manager().UnregisterProfile(path)
            except dbus.DBusException:
                pass
        auth_executor.shutdown(wait=False, cancel_futures=True)
        launcher.close()
        event.close()
    if restart:
        raise SystemExit(1)
