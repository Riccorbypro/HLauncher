"""Passive steering-mode and input-event inspector for parked tests."""
from .scroll_list import Row, draw as draw_rows
from ..protocol.steering import mode_label


def draw(ui, page, snapshot):
    data = snapshot['steering']
    mode = data['mode']
    status = f"{mode_label(mode)} · {data['mode_age']:.1f}s ago" if mode is not None else 'No steering mode reported'
    if not data['connected']:
        status += ' · disconnected'
    page.text((24,166),page.fit(status,672,22),22,fill='#efedf6')
    page.text((24,196),f"Reports {data['mode_reports']} · Mode changes {data['mode_changes']} · Decoded events {data['inputs']}",14)
    page.text((24,218),'App keys are navigation events, not native-volume commands. Hold/release unverified.',13)
    events = data['events']
    selected = getattr(ui,'steering_event_id',None)
    if selected is None:
        if not events:
            page.text((24,270),'Waiting for radio input. SOURCE + MENU switches the factory mode.',17)
        else:
            draw_rows(ui,page,[Row(f"{event['label']} · mode {event['mode'] if event['mode'] is not None else '?'}",
                                  lambda ident=event['sequence']:ui.steering_select_event(ident),
                                  value=f"{event['source']} · {event['age_seconds']:.1f}s") for event in events],
                      top=240,bottom=358,key='steering-events',height=36,step=40,size=16)
    else:
        event=next((row for row in events if row['sequence']==selected),None)
        if event is None:
            page.text((24,248),'Event left the history; check your capture if recording was on.',16)
        else:
            page.text((24,240),page.fit(event['label'],672,22),22,fill='#efedf6')
            page.text((24,270),f"{event['source']} · raw mode {event['mode']} · {event['age_seconds']:.1f}s ago",15)
            page.text((24,296),page.fit('Raw: '+(event['raw'] or 'Decoded media event; see capture for transport bytes'),672,15),15)
        page.button((24,320,244,356),'Back to events',ui.steering_select_event,size=16)
