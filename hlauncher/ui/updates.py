"""Simple update status, with preferences and recovery on separate screens.

Design follows unslop by Damir Sokolovsky (@heydamir), CC BY 4.0.
"""
from .. import __version__
from ..config import ROOT
from ..update_client import status
from ..updater import read
from ..startup_updates import eligible_offer
from .controls import Page, present
from .projection import wrap_status
from .chrome import scale_bounds
from sdk.hlauncher_sdk.fonts import font


def page_for(launcher, title, back):
    if hasattr(Page, 'for_launcher'):
        page = Page.for_launcher(launcher, title, back)
    else:
        page = Page(title, back, launcher.prefs.data['tile_color'], (launcher.fb.w, launcher.fb.h),
                    launcher.pressed_box if launcher.press is not None else None,
                    show_clock=launcher.prefs.data['show_clock'])
    # Keep the radio header and theme, with a quiet surface for update decisions.
    page.colors = page.colors or dict(background='#141415', panel='#232325',
                                     text='#ededed', muted='#a1a1a6', accent='#ededed')
    page.edge = '#3a3a3e'
    page.accent = page.colors['accent']
    page.draw.rectangle((0, 52, 719, 479), fill=page.colors['background'])
    page.label((24, 72), title, 28)
    return page


def primary(page, box, title, action):
    pressed = page.pressed == scale_bounds(box, page.size)
    page.draw.rounded_rectangle(box, radius=8, fill='#c8c8cc' if pressed else '#ededed')
    page.draw.text(((box[0]+box[2])//2, (box[1]+box[3])//2),
                   page.fit(title, box[2]-box[0]-32, 24), font=font(24), fill='#141415', anchor='mm')
    page.actions.append((scale_bounds(box, page.size), action))


def draw_launcher(launcher):
    info = status(launcher.prefs.path.parent)
    if launcher.mode == 'development_branches':
        return branches(launcher, info)
    if launcher.mode == 'update_settings':
        return preferences(launcher)
    if launcher.mode == 'update_options':
        return options(launcher, info)
    page = page_for(launcher, 'Software updates', launcher.updates_page if launcher.mode == 'update_confirm' else launcher.system_settings)
    if launcher.mode == 'update_confirm':
        source=getattr(launcher,'confirm_update_source',False)
        action = 'Test source' if source else 'Return to stable' if launcher.confirm_stable_return else 'Install HLauncher'
        page.text((24,120),action,20)
        page.text((24,152),page.fit(launcher.confirm_update_version or '',416,32),32,fill='#efedf6')
        if info.get('notes_version') == launcher.confirm_update_version:
            page.button((472,128,696,180), 'Release notes', launcher.release_notes_page, secondary=True, size=20)
        branch = getattr(launcher, 'confirm_update_branch', None)
        if branch:
            page.text((24,196),page.fit(branch+' · '+str(launcher.confirm_update_commit or '')[:8],672,17),17)
        page.text((24,228),'Unsigned code from evy0311/HLauncher' if source else 'Your plugins and their data will be kept',20,fill='#efedf6')
        page.text((24,264),'Previous installation remains available to restore' if source else 'Some plugins may stop working after this update',18)
        incompatible = launcher.update_incompatible_plugins
        if incompatible:
            text = f'{len(incompatible)} incompatible: ' + ', '.join(incompatible)
            for i,line in enumerate(wrap_status(text,page.draw,font(18),672)[:2]):
                page.text((24,292+i*24),line,18,fill='#efbd82')
        page.button((24,368,352,424),'Back',launcher.updates_page,secondary=True,size=22)
        primary(page, (368,368,696,424), 'Restart and install', launcher.confirm_update)
        page.text((24,448),'HLauncher restarts to finish the update',16)
        present(launcher, page)
        return
    phase = info.get('phase', 'unavailable')
    busy = phase in ('checking', 'downloading', 'installing')
    installed_channel = info.get('current_channel') or read(ROOT/'build-info.json').get('channel', 'stable')
    channel_label = {'source':'Source test', 'development':'Development', 'beta':'Beta'}.get(installed_channel, 'Stable')
    installed = str(info.get('current') or __version__)
    page.text((24, 120), page.fit('Installed '+installed+' · '+channel_label, 672, 18), 18)
    available = eligible_offer(info, launcher.prefs.data)
    returning = available and available == info.get('stable_available') and info.get('stable_return')
    if busy or phase == 'unavailable':
        heading = {'checking':'Checking for updates', 'downloading':'Downloading update',
                   'installing':'Installing update', 'unavailable':'Updates unavailable'}[phase]
    elif available:
        heading = 'Return to stable' if returning else 'Update available'
    elif phase == 'error':
        heading = 'Could not check for updates'
    elif info.get('checked_at'):
        heading = 'HLauncher is up to date'
    else:
        heading = 'Check for a new version'
    page.text((24, 172), heading, 32, fill='#efedf6')
    if available and not busy and phase != 'unavailable':
        page.text((24, 220), page.fit(available, 672, 32), 32, fill='#efedf6')
        channel = info.get('available_channel') if available == info.get('available') else 'stable'
        detail = {'development':'Development · '+str(info.get('available_branch') or ''),
                  'source':'Unsigned source · '+str(info.get('available_branch') or ''),
                  'beta':'Beta release', 'stable':'Stable release'}.get(channel, 'Stable release')
        page.text((24, 264), page.fit(detail, 672, 18), 18)
    else:
        message = launcher.banner or info.get('message', 'Connect to Wi-Fi to check for updates')
        if phase in ('idle', 'ready') and info.get('checked_at'):
            message = 'No newer version is available for your update settings'
        for i, line in enumerate(wrap_status(message, page.draw, font(20), 672)[:2]):
            page.text((24, 224+i*28), line, 20)
    if not busy and phase != 'unavailable':
        if available:
            install = launcher.install_update if available == info.get('available') else lambda:launcher.install_update(available)
            primary(page, (24, 304, 352, 360), 'Review update', install)
            page.button((368, 304, 696, 360), 'Check again', lambda:launcher.update_request('check'), secondary=True, size=22)
        else:
            primary(page, (24, 304, 696, 360), 'Check for updates', lambda:launcher.update_request('check'))
    if not busy:
        page.button((24, 392, 352, 448), 'Update settings', launcher.update_settings_page, secondary=True, size=22)
        page.button((368, 392, 696, 448), 'Recovery', launcher.update_options_page, secondary=True, size=22)
    else:
        page.text((24, 408), 'You can keep using HLauncher' if phase == 'checking' else 'Keep HLauncher powered on', 20)
    present(launcher, page)


def list_page(launcher, title, rows, footer=''):
    from .scroll_list import draw
    page = page_for(launcher, title, launcher.updates_page)
    draw(launcher, page, rows, top=128, bottom=424, key=launcher.mode, height=56, step=64, size=24)
    page.notice(launcher.banner or footer)
    present(launcher, page)


def preferences(launcher):
    from .scroll_list import Row
    prefs = launcher.prefs.data
    rows = [Row('Startup Wi-Fi check', launcher.toggle_startup_updates, toggle=prefs['startup_update_checks']),
            Row('Development builds', launcher.toggle_beta_updates, toggle=prefs['include_beta_updates'])]
    if prefs['include_beta_updates']:
        rows.append(Row('Development branch', launcher.development_branches_page, value=prefs['development_branch']))
    list_page(launcher, 'Update settings', rows, 'Startup checks only notify you · installation is always manual')


def options(launcher, info):
    from .scroll_list import Row
    rows = []
    stable = info.get('stable_available')
    if stable and stable != eligible_offer(info, launcher.prefs.data):
        label = 'Return to stable' if info.get('stable_return') else 'Install stable release'
        rows.append(Row(label, lambda:launcher.install_update(stable), value=stable))
    previous = info.get('previous')
    if previous:
        rows.append(Row('Restore previous version', lambda:launcher.update_request('rollback'), value=previous))
    rows.append(Row('Install update file', launcher.recovery_page))
    list_page(launcher, 'Update recovery', rows, 'Installing or restoring restarts HLauncher · settings are kept')


def branches(launcher, info):
    from .controls import Page, present
    from .scroll_list import Row, draw
    from .theme_menu import settings_menu, row_items
    from ..development_builds import branch_name
    source=launcher.prefs.data.get('source_updates',False)
    rows=[Row('Unsigned source testing',launcher.toggle_source_updates,value='On' if source else 'Off')]
    if launcher.prefs.data['include_beta_updates']:
        for item in info.get('branches', [])[:128]:
            try:name=branch_name(item.get('branch'))
            except (ValueError, AttributeError):continue
            commit=str(item.get('commit', ''))[:8]
            label=('Selected · ' if name == launcher.prefs.data['development_branch'] else '')+name
            rows.append(Row(label,lambda name=name:launcher.select_development_branch(name),value=commit))
    footer=('Select a GitHub branch to test its source' if source else 'Select a branch to check its latest signed build') if len(rows)>1 else 'Check for branches or builds first'
    rows.append(Row('Check for builds',lambda:launcher.update_request('check')))
    if settings_menu(launcher,'Development branch',launcher.update_settings_page,row_items(rows),footer=footer):return
    page=page_for(launcher,'Development branch',launcher.update_settings_page)
    draw(launcher,page,rows,bottom=422,key='development-branches',size=22)
    page.notice(launcher.banner or footer)
    present(launcher,page)
