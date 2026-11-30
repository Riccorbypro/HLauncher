"""Offline USB destination picker and background export progress."""
from .controls import Page, present
from .scroll_list import Row, draw
from .projection import wrap_status
from sdk.hlauncher_sdk.fonts import font


def size(value):
    if value is None:return 'Unknown'
    return f'{value/1024**3:.1f} GB' if value >= 1024**3 else f'{value/1024**2:.0f} MB'


def draw_launcher(ui):
    info, revision = ui.diagnostic_exporter.snapshot()
    ui.diagnostic_export_revision = revision
    page = Page.for_launcher(ui, 'Export diagnostic logs', ui.system_settings)
    phase = info['phase']
    if phase in ('idle','scanning','choose','failed','done'):
        page.button((520,64,696,108),'Refresh',ui.refresh_export_drives,secondary=True,size=20)
    if phase == 'choose':
        page.text((24,116),'Choose a USB drive',20,fill='#efedf6')
        rows = []
        for drive in info.get('drives',[]):
            detail = drive.get('error') or size(drive['size'])+' · '+size(drive['free'])+' free'
            rows.append(Row(drive['label'],lambda drive=drive:ui.export_diagnostics(drive['id']),value=detail))
        if rows:
            draw(ui,page,rows,top=152,bottom=424,key='export-drives',size=24,height=56,step=64)
        else:
            page.text((24,196),'No USB storage found',28,fill='#efedf6')
            page.text((24,240),'Insert a flash drive, then choose Refresh',20)
    elif phase == 'done':
        page.text((24,132),'Export complete',32,fill='#efedf6')
        page.text((24,188),'Saved to '+page.fit(info.get('destination','USB drive'),520,22),22)
        page.text((24,228),'Folder: HLauncher Diagnostics',18)
        filename = info.get('filename','').rsplit('/',1)[-1]
        for i,line in enumerate(wrap_status(filename,page.draw,font(20),672)[:2]):
            page.text((24,260+i*28),line,20,fill='#efedf6')
        for i,line in enumerate(wrap_status(info.get('guidance',''),page.draw,font(18),672)[:2]):
            page.text((24,336+i*26),line,18)
        page.button((24,404,696,460),'Done',ui.system_settings,secondary=True,size=24)
    else:
        page.text((24,144),'Export failed' if phase=='failed' else 'Preparing export' if phase=='scanning' else 'Exporting diagnostic logs',30,fill='#efedf6')
        for i,line in enumerate(wrap_status(info.get('message',''),page.draw,font(22),672)[:4]):
            page.text((24,204+i*30),line,22)
        if phase == 'failed':
            page.text((24,356),'Reconnect the drive and refresh to try again',20)
        else:
            page.text((24,376),'You can keep using HLauncher',20)
            page.text((24,412),'Leave the USB drive connected until export completes',18)
    present(ui,page)
