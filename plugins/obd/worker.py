"""Live gauges. Bluetooth transport stays in the launcher-owned OBD service."""
import time
from hlauncher_sdk import Client
from gauges import Dashboard, encode
from hlauncher_sdk.obd import composite_snapshot


def main():
    client=Client();dashboard=None
    active=False;pressed=False;last_xy=None;last_render=0;heartbeat=0;frames=0;vehicle=None;data=None
    try:
        while True:
            while message:=client.receive(0):
                kind=message['type']
                if kind=='host.activate':
                    dashboard=Dashboard(client.width,client.height)
                    active=True;last_render=0
                    client.status('OBD gauges',video_available=True)
                elif kind in ('host.deactivate','host.stop'):
                    return
                elif kind=='vehicle.gauges':
                    vehicle=message.get('snapshot')
                elif kind=='touch.cancel':
                    pressed=False
                    if dashboard is not None:dashboard.touch('cancel',None)
                elif kind=='touch' and active:
                    contacts=message.get('contacts',[])
                    contact=contacts[0] if contacts else {'action':'unused'}
                    if contact.get('x_px') is not None:
                        last_xy=(contact['x_px'],contact['y_px'])
                    action=contact.get('action')
                    result=dashboard.touch(action,last_xy)
                    last_render=0
                    if result=='home':client.home();active=False
            now=time.monotonic()
            if active and now-last_render>=1/30:
                if client.free:
                    data=composite_snapshot(vehicle=vehicle,allow_ble=False)
                    if client.present(encode(dashboard.render_snapshot(data,pressed))):frames+=1
                last_render=now
            if now-heartbeat>=2:
                gauges=data.legacy_gauges() if data else {}
                client.send(type='health',metrics={'live_data_only':True,'frames':frames,'target_fps':30,
                    'dashboard_style':dashboard.style if dashboard else None,
                    'gauge_values':gauges.get('values',[]),'gauge_sources':gauges.get('sources',[])})
                heartbeat=now
            time.sleep(.003 if active else .02)
    except (EOFError,BrokenPipeError,ConnectionResetError):
        pass
    finally:client.close()


if __name__=='__main__':main()
