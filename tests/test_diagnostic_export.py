"""Offline export safety, bounded collection, sanitization and real UI routing."""
import errno
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import zipfile

from hlauncher import diagnostic_export as export
from hlauncher.config import Preferences
from tools.desktop_simulator.runtime import Simulator


class Bundles(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.logs = self.folder/'logs';self.logs.mkdir()
        self.captures = self.folder/'protocol-captures';self.captures.mkdir()
        prefs = Preferences(self.folder/'settings.json');prefs.data['debug_mode']=False;prefs.save()
        self.commands = []

    def capture(self,args,**kwargs):
        self.commands.append(args)
        if args[0]=='cat' and 'boot_id' in args[-1]:return '12345678-1234-1234-1234-123456789012\n',None
        if args[0]=='tail':return 'real error output\n',None
        if args[0]=='journalctl':return 'actual journal output\n',None
        return 'fixture system output\n',None

    def collect(self):
        bundle=export.Bundle(self.folder,self.logs,capture=self.capture)
        with patch('hlauncher.diagnostics.collect',return_value=dict(model='Raspberry Pi 4')), patch('hlauncher.storage.status',return_value=dict(protected=True)):
            return bundle.collect(dict(plugins=['CarPlay'],session=dict(connected=True)))

    def test_real_command_capture_enforces_time_and_output_limits(self):
        output, issue = export.command([sys.executable,'-c',"print('x'*1000000)"],limit=4096)
        self.assertLessEqual(len(output),4096)
        self.assertIn('truncated',issue)
        before=time.monotonic()
        _, issue=export.command([sys.executable,'-c','import time; time.sleep(10)'],timeout=.1)
        self.assertIn('timed out',issue)
        self.assertLess(time.monotonic()-before,2)

    def test_archive_includes_actual_command_outputs_metadata_and_manifest_when_logs_missing(self):
        bundle=self.collect()
        saved=export.save_bundle(self.folder,bundle)
        with zipfile.ZipFile(self.folder/saved) as archive:
            self.assertEqual(archive.testzip(),None)
            self.assertEqual(archive.read('commands/errors-tail.txt'),b'real error output\n')
            self.assertEqual(archive.read('commands/journalctl-hlauncher.txt'),b'actual journal output\n')
            manifest=json.loads(archive.read('manifest.json'))
            self.assertTrue(any('missing' in note for note in manifest['notes']))
            self.assertTrue(any('Debug mode is Off' in note for note in manifest['notes']))
            self.assertEqual(json.loads(archive.read('boot.json'))['boot_id'],'12345678-1234-1234-1234-123456789012')
            metadata=json.loads(archive.read('metadata.json'))
            self.assertRegex(metadata['exported_at'],r'^\d{4}-\d{2}-\d{2}T')
            self.assertFalse(metadata['debug_recording'])
        self.assertIn(['journalctl','-b','-u','hlauncher','-n','60','--no-pager'],self.commands)
        self.assertIn(['tail','-n','30',str(self.logs/'errors.jsonl')],self.commands)
        self.assertTrue(any('NRestarts' in ' '.join(cmd) for cmd in self.commands))

    def test_credentials_and_identities_do_not_escape_in_json_text_or_raw_captures(self):
        (self.folder/'projection-phones.json').write_text(json.dumps([dict(name='Alice’s iPhone',address='AA:BB:CC:DD:EE:FF')]))
        (self.folder/'recovery.json').write_text(json.dumps(dict(ssid='MyHomeNetwork',password='secret-pass-123')))
        line=dict(state='honda_frame',name='Alice’s iPhone',password='secret-pass-123',token='token-xyz',
                  vin='2HGFG4A52EH123456',payload='3248474647344135324548313233343536',
                  unknown_buffer='QWxpY2UncyBpUGhvbmU=',message=97,session=1,monotonic=123.4)
        (self.logs/'debug.jsonl').write_text(json.dumps(line)+'\n')
        (self.captures/'protocol-1.jsonl').write_text(json.dumps(line)+'\n')
        bundle=export.Bundle(self.folder,self.logs,capture=self.capture)
        bundle.add('journal.txt','Connected to Alice’s iPhone\nMyHomeNetwork secret-pass-123\nAuthorization: Bearer token-xyz\n-----BEGIN PRIVATE KEY-----\nkey123\n-----END PRIVATE KEY-----\n192.168.1.2 AA:BB:CC:DD:EE:FF 2HGFG4A52EH123456')
        bundle.file(self.logs/'debug.jsonl','debug.jsonl',structured=True)
        bundle.file(self.captures/'protocol-1.jsonl','capture.jsonl',structured=True,capture=True)
        text=b'\n'.join(bundle.entries.values()).decode()
        for private in ('Alice','MyHomeNetwork','secret-pass-123','token-xyz','key123','192.168.1.2','AA:BB:CC:DD:EE:FF','2HGFG4A52EH123456','3248474647344135324548313233343536','QWxpY2UncyBpUGhvbmU='):
            self.assertNotIn(private,text)
        captured=json.loads(bundle.entries['capture.jsonl'])
        self.assertNotIn('unknown_buffer',captured)
        self.assertEqual(captured['message'],97)
        self.assertEqual(export.sanitize(dict(commit='a'*40))['commit'],'a'*40)

    def test_commands_and_files_are_bounded_and_one_failure_does_not_abort_collection(self):
        (self.logs/'errors.jsonl').write_text((json.dumps(dict(error='x'*500))+'\n')*2000)
        def capture(args,**kwargs):
            if args[0]=='journalctl':raise OSError('unavailable')
            return '', 'Unavailable'
        self.capture=capture
        bundle=self.collect()
        self.assertLessEqual(bundle.total,export.TOTAL_LIMIT)
        self.assertTrue(all(len(data)<=export.FILE_LIMIT for data in bundle.entries.values()))
        self.assertIn('runtime.json',bundle.entries)
        self.assertTrue(any('Collection error' in note for note in bundle.notes))
        self.assertTrue(any('recent tail only' in note for note in bundle.notes))
        self.assertFalse(Preferences(self.folder/'settings.json').data['debug_mode'])

    def test_exclusive_names_and_symlink_folder_do_not_overwrite_unrelated_files(self):
        bundle=export.Bundle(self.folder,self.logs);bundle.add('sample.txt','test')
        clock=Mock();clock.now.return_value.astimezone.return_value.strftime.return_value='fixed'
        with patch.object(export,'datetime',clock):
            saved=export.save_bundle(self.folder,bundle)
            original=(self.folder/saved).read_bytes()
            with self.assertRaises(FileExistsError):export.save_bundle(self.folder,bundle)
            self.assertEqual((self.folder/saved).read_bytes(),original)
        other=self.folder/'other';other.mkdir()
        unsafe=self.folder/'unsafe';unsafe.mkdir();(unsafe/'HLauncher Diagnostics').symlink_to(other,target_is_directory=True)
        with self.assertRaises(OSError):export.save_bundle(unsafe,bundle)
        self.assertEqual(list(other.iterdir()),[])

    def test_failed_flush_removes_partial_archives_and_never_reports_success(self):
        bundle=export.Bundle(self.folder,self.logs);bundle.add('sample.txt','test')
        with patch.object(export.os,'fsync',side_effect=OSError(errno.EIO,'USB removed')):
            with self.assertRaises(OSError):export.save_bundle(self.folder,bundle)
        self.assertEqual(list((self.folder/'HLauncher Diagnostics').iterdir()),[])
        with patch.object(export.os,'fstatvfs',return_value=SimpleNamespace(f_bavail=0,f_frsize=1)):
            with self.assertRaisesRegex(ValueError,'Not enough free space'):export.save_bundle(self.folder,bundle)


class Media(unittest.TestCase):
    def disk(self,name='/dev/sda',**changes):
        value=dict(name=name,type='disk',tran='usb',size=16000000000,serial='private-serial',
                   children=[dict(name=name+'1',type='part',size=15900000000,fstype='vfat',label='Trips',
                                  ro=False,uuid='private-uuid',mountpoints=[None])])
        value.update(changes);return value

    def test_picker_lists_multiple_usb_drives_and_excludes_system_sd_and_usb_boot_disks(self):
        system=self.disk('/dev/sdc');system['children'][0]['mountpoints']=['/boot/firmware']
        sd=self.disk('/dev/mmcblk0',tran='mmc')
        result=SimpleNamespace(stdout=json.dumps(dict(blockdevices=[self.disk(),self.disk('/dev/sdb'),system,sd])))
        media=export.Media(run=Mock(return_value=result))
        drives=media.listing()
        self.assertEqual([d['path'] for d in drives],['/dev/sda1','/dev/sdb1'])
        self.assertEqual(len(set(d['id'] for d in drives)),2)
        self.assertNotIn('private-serial',str(drives))
        self.assertNotIn('private-uuid',str(drives))

    def test_unsupported_and_readonly_media_produce_useful_errors(self):
        media=export.Media()
        for values,reason in ((dict(fstype='crypto_LUKS',readonly=False),'Unsupported filesystem'),
                              (dict(fstype='vfat',readonly=True),'read-only')):
            with self.assertRaisesRegex(ValueError,reason):media.mounted(values)

    def test_disconnected_mount_cannot_fall_back_to_the_sd_card(self):
        media=export.Media()
        drive=dict(path='/dev/sda1',fstype='vfat',readonly=False,mounts=['/mnt/usb'])
        def stats(path):
            return SimpleNamespace(st_mode=stat.S_IFBLK,st_rdev=500) if str(path)=='/dev/sda1' else SimpleNamespace(st_dev=501)
        with patch.object(export.Path,'stat',autospec=True,side_effect=stats), patch.object(export.Path,'is_symlink',return_value=False):
            with self.assertRaisesRegex(ValueError,'disconnected or mount changed'):media.mounted(drive)

    def test_mounted_readonly_filesystem_is_rejected_without_writing(self):
        media=export.Media()
        drive=dict(path='/dev/sda1',fstype='vfat',readonly=False,mounts=['/mnt/usb'])
        def stats(path):
            return SimpleNamespace(st_mode=stat.S_IFBLK,st_rdev=500) if str(path)=='/dev/sda1' else SimpleNamespace(st_dev=500)
        with patch.object(export.Path,'stat',autospec=True,side_effect=stats), patch.object(export.Path,'is_symlink',return_value=False), patch.object(export.os,'statvfs',return_value=SimpleNamespace(f_flag=os.ST_RDONLY)):
            with self.assertRaisesRegex(ValueError,'mounted read-only'):media.mounted(drive)

    def test_selected_device_identity_changes_when_usb_is_replaced(self):
        run=Mock();media=export.Media(run=run)
        run.return_value.stdout=json.dumps(dict(blockdevices=[self.disk()]))
        first=media.listing()[0]['id']
        replacement=self.disk(serial='replacement')
        run.return_value.stdout=json.dumps(dict(blockdevices=[replacement]))
        self.assertNotEqual(first,media.listing()[0]['id'])

    def test_scan_includes_free_space_even_for_one_drive_and_releases_probe(self):
        media=export.Media()
        with patch.object(media,'listing',return_value=[dict(id='usb',size=100,readonly=False)]), patch.object(media,'mounted',return_value=(Path('/fixture'),True,80)), patch.object(media,'release') as release:
            drives=media.scan()
        self.assertEqual(drives[0]['free'],80)
        release.assert_called_once_with(Path('/fixture'))


class Background(unittest.TestCase):
    def setUp(self):
        self.folder=Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_scan_is_nonblocking_and_duplicate_jobs_are_rejected(self):
        stop=threading.Event();self.addCleanup(stop.set)
        media=Mock();media.scan.side_effect=lambda:(stop.wait(2) and [])
        worker=export.Exporter(self.folder,media=media)
        before=time.monotonic();self.assertTrue(worker.refresh())
        self.assertLess(time.monotonic()-before,.2)
        self.assertFalse(worker.refresh())
        stop.set();worker.worker.join(2)
        self.assertEqual(worker.snapshot()[0]['phase'],'choose')

    def test_unplug_or_permission_failure_cannot_report_success(self):
        for error in (None,ValueError('This USB drive is read-only'),OSError(errno.EACCES,'denied'),OSError(errno.ENODEV,'removed')):
            media=Mock();media.listing.return_value=[] if error is None else [dict(id='chosen')]
            if error:media.mounted.side_effect=error
            worker=export.Exporter(self.folder,media=media)
            worker.export('chosen',{});worker.worker.join(2)
            result=worker.snapshot()[0]
            self.assertEqual(result['phase'],'failed')
            self.assertIsNone(result['filename'])

    def test_export_flush_and_unmount_finish_before_success(self):
        media=Mock();drive=dict(id='chosen',path='/dev/fake',label='USB')
        media.listing.return_value=[drive];media.mounted.return_value=(self.folder,True,30*1024**2)
        bundle=Mock();bundle.collect.return_value=bundle
        worker=export.Exporter(self.folder,media=media,bundle=Mock(return_value=bundle))
        def release(*_):self.assertNotEqual(worker.snapshot()[0]['phase'],'done')
        media.release.side_effect=release
        with patch.object(export,'save_bundle',return_value='HLauncher Diagnostics/test.zip') as save, patch.object(export.Path,'stat',return_value=SimpleNamespace(st_rdev=12)):
            worker.export('chosen',{});worker.worker.join(2)
        save.assert_called_once_with(self.folder,bundle,expected_device=12)
        self.assertEqual(worker.snapshot()[0]['phase'],'done')
        self.assertIn('Shut down',worker.snapshot()[0]['guidance'])


class ExportUI(unittest.TestCase):
    def setUp(self):
        self.folder=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.sim=Simulator(self.folder);self.addCleanup(self.sim.close)
        self.ui=self.sim.ui
        self.ui.prefs.data['debug_mode']=False;self.ui.prefs.save()
        self.exporter=export.Exporter(self.folder,media=Mock())
        self.exporter.media.scan.return_value=[dict(id='usb',label='Trips',size=16*1024**3,free=12*1024**3)]
        self.ui.diagnostic_exporter=self.exporter

    def tap(self,x,y):
        self.sim.touch('down',x,y);self.sim.touch('up',x,y)

    def test_completion_is_preserved_when_returning_from_another_page(self):
        self.exporter.report(phase='done',filename='HLauncher Diagnostics/test.zip',destination='Trips')
        self.ui.home()
        with patch.object(self.exporter,'refresh') as refresh:
            self.ui.diagnostic_export_page()
            refresh.assert_not_called()
        self.assertEqual(self.exporter.snapshot()[0]['phase'],'done')

    def test_background_scan_leaves_projection_and_touch_responsive(self):
        finish=threading.Event();self.addCleanup(finish.set)
        self.exporter.media.scan.side_effect=lambda:(finish.wait(2) and [])
        self.ui.diagnostic_export_page()
        self.assertTrue(self.exporter.worker.is_alive())
        self.sim.set_state(dict(phone='carplay'))
        self.ui.projection_page();self.sim.tick()
        self.assertEqual(self.ui.mode,'plugin')
        self.assertTrue(self.ui.has_frame)
        self.assertTrue(self.exporter.worker.is_alive())
        self.tap(120,410)
        self.assertEqual(self.ui.mode,'home')
        finish.set();self.exporter.worker.join(2)

    def test_system_entry_single_drive_picker_refresh_and_parking_gate(self):
        self.ui.system_settings()
        self.assertIn(self.ui.diagnostic_export_page,[action for _,action in self.ui.actions])
        self.ui.diagnostic_export_page();self.exporter.worker.join(2);self.ui.draw()
        self.assertEqual(self.ui.mode,'diagnostic_export')
        self.assertIn(self.ui.refresh_export_drives,[action for _,action in self.ui.actions])
        with patch.object(self.exporter,'export') as save:
            self.tap(180,176)
            save.assert_called_once()
            self.sim.set_state(dict(brake=False,speed=10))
            self.tap(180,176)
            save.assert_called_once()
        self.assertTrue(self.ui.parked_screen_locked)
        self.assertFalse(self.ui.prefs.data['debug_mode'])
        self.assertFalse(self.ui.protocols.recording)
