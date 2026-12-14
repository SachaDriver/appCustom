import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch, call

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'application'))
import atelier as core
import desktop_tools as desktop
import backups
import mode_entry


class AtelierTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.multiple(core, DATA=self.root, HOME=self.root,
            PREFERENCES=self.root / 'prefs.json', LIBRARY=self.root / 'fonds', BUILTINS=core.BUILTINS[:1]))
        self.enterContext(patch.object(desktop, 'special_directory', return_value=self.root))
        self.enterContext(patch.object(core, 'current_background', return_value={}))
        self.show = self.enterContext(patch.object(core, 'show_wallpaper'))
        self.marker = self.root / 'mode-actif'
        self.marker.write_text('serieux')
        self.image = self.root / 'test.svg'
        self.image.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12"/>')

    def test_firefox_switch_presets(self):
        profile = self.root / 'profile'
        chrome = profile / 'chrome'
        chrome.mkdir(parents=True)
        css = chrome / 'userChrome.css'
        css.write_text('/* personnalisation existante */')
        assets = Path(desktop.__file__).parent / 'ressources/firefox'
        shutil.copytree(assets, self.root / 'ressources/firefox')
        with patch.object(desktop, 'firefox_profiles', return_value=[profile]):
            for preset in ('glass', 'graphite', 'lavender', 'native'):
                _, color, opacity = desktop.FIREFOX_PRESETS[preset]
                desktop.apply_firefox_style(dict(preset=preset, color=color, opacity=opacity))
                self.assertIn('personnalisation existante', css.read_text())
                self.assertEqual('verre-fume-interface.css' in css.read_text(), preset == 'glass')
                self.assertEqual('apparence Firefox' in css.read_text(), preset != 'native')
                self.assertEqual(desktop.firefox_theme_active(), preset != 'native')
                self.assertEqual('widget.transparent-windows", true' in (profile / 'user.js').read_text(),
                                 preset == 'glass')

    def test_import_cursor_pack(self):
        source = self.root / 'themes.zip'
        with zipfile.ZipFile(source, 'w') as archive:
            for name in ('Sable', 'Nuit'):
                archive.writestr(f'{name}/index.theme', f'[Icon Theme]\nName={name}\n')
                archive.writestr(f'{name}/cursors/left_ptr', b'Xcur')
        desktop.import_cursor_pack(source)
        self.assertTrue({'Sable', 'Nuit'}.issubset(core.cursor_themes()))
        with self.assertRaises(ValueError):
            desktop.import_cursor_pack(source)

    def test_cursor_packs_follow_import_order_most_recent_first(self):
        icons = self.root / '.local/share/icons'
        for name, imported_at in (('Pack ancien', 100), ('Pack récent', 200)):
            cursors = icons / name / 'cursors'
            cursors.mkdir(parents=True)
            os.utime(cursors.parent, ns=(imported_at, imported_at))
        themes = core.cursor_themes()
        self.assertEqual(themes[:2], ['Pack récent', 'Pack ancien'])
        self.assertLess(themes.index('Pack ancien'), themes.index('Yaru'))

    def test_shortcuts(self):
        for key in desktop.ACTIONS:
            path = desktop.ensure_shortcut(key, trust=False)
            self.assertTrue(desktop.owned_shortcut(path, key))
            self.assertIn(desktop.DESCRIPTIONS[key], path.read_text())
            if shutil.which('desktop-file-validate'):
                subprocess.run(['desktop-file-validate', path], check=True)

    def test_preserve_foreign_launcher(self):
        path = self.root / 'mode-anime.desktop'
        path.write_text('other')
        with self.assertRaises(ValueError):
            desktop.ensure_shortcut('anime')
        self.assertEqual(path.read_text(), 'other')

    def test_backup_extra(self):
        path = desktop.new_shortcut('basculer', 'Mon alternance')
        manifest = {'shortcuts': backups.desktop_entries()}
        path.unlink()
        backups.restore_shortcuts(manifest)
        self.assertTrue(desktop.owned_shortcut(path, 'basculer'))

    def test_toggle(self):
        with patch.object(mode_entry, 'take_mode') as take:
            mode_entry.main(['basculer'])
            self.assertEqual(core.current_mode(), 'anime')
            mode_entry.main(['basculer'])
            self.assertEqual(take.call_args_list, [call('anime'), call('serieux')])

    def test_rollback(self):
        with patch.object(mode_entry, 'take_mode', side_effect=[ValueError('Erreur'), None]) as take:
            with self.assertRaisesRegex(ValueError, 'réappliqué'):
                mode_entry.main(['anime'])
            self.assertEqual(take.call_args_list, [call('anime'), call('serieux')])
            self.assertEqual(core.current_mode(), 'serieux')

    def test_no_favorites(self):
        with self.assertRaises(ValueError):
            mode_entry.main(['favori-suivant'])
        self.show.assert_not_called()

    def test_cycle(self):
        a, b = [core.import_wallpaper(self.image) for _ in range(2)]
        prefs = core.load()
        prefs['library'].append(dict(a, kind='video', id='movie'))
        prefs['favorites'] = ['missing', a['id'], 'movie', b['id']]
        core.save(prefs)
        for expected in [a, b, a]:
            mode_entry.main(['favori-suivant'])
            self.assertEqual(core.load()['fixed_wallpaper'], expected['id'])
        self.marker.write_text('anime')
        core.next_favorite()
        self.assertEqual(core.next_favorite()[0]['id'], 'movie')

    def test_inactive_assignment(self):
        item = core.import_wallpaper(self.image)
        self.assertFalse(core.choose_wallpaper(item, 'anime')[1])
        self.show.assert_not_called()
        self.assertTrue(core.choose_wallpaper(item, 'serieux')[1])
        self.show.assert_called_once()

    def test_library(self):
        item = core.import_wallpaper(self.image)
        key = item['id']
        core.rename_wallpaper(key, 'Nouveau')
        core.toggle_favorite(key)
        core.remove_wallpaper(key)
        self.assertEqual(core.restore_wallpaper(key)['name'], 'Nouveau')
        core.remove_wallpaper(key)
        core.purge_wallpaper(key)
        self.assertTrue(self.image.exists())
        self.assertNotIn(key, core.load()['favorites'])

    @unittest.skipUnless(shutil.which('ffmpeg'), 'FFmpeg indisponible')
    def test_project_gif_preview_becomes_still(self):
        import base64

        project = self.root / 'gif-preview'
        project.mkdir()
        (project / 'index.html').write_text('<html></html>')
        (project / 'project.json').write_text(
            '{"title":"Aperçu GIF","type":"web","file":"index.html","preview":"cover.gif"}')
        cover = project / 'cover.gif'
        cover.write_bytes(base64.b64decode('R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7'))
        item = core.import_wallpaper(project)
        self.assertEqual(core.wallpaper_preview(item).name, 'cover.gif')
        still = core.still_wallpaper(item, core.load())
        self.assertEqual(still['kind'], 'image')
        self.assertEqual(still['still_of'], item['id'])
        self.assertTrue(core.asset_path(still).is_file())

    def test_project(self):
        path = self.root / 'projet.zip'
        with zipfile.ZipFile(path, 'w') as archive:
            archive.writestr('folder/project.json', '{"type":"web","file":"index.html"}')
            archive.writestr('folder/index.html', '<html></html>')
            archive.writestr('folder/data/test.css', 'body{}')
        item = core.import_wallpaper(path)
        self.assertTrue((core.asset_path(item) / 'data/test.css').is_file())
        with self.assertRaises(ValueError):
            core.choose_wallpaper(item, 'serieux')

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'ffmpeg')
    def test_video_frame(self):
        path = self.root / 'video.mp4'
        subprocess.run(['ffmpeg', '-loglevel', 'error', '-f', 'lavfi', '-i',
                        'color=blue:s=64x64:d=1', '-c:v', 'mpeg4', str(path)], check=True)
        video = core.import_wallpaper(path)
        image = core.choose_wallpaper(video, 'serieux')[0]
        self.assertEqual(image['kind'], 'image')
        self.assertEqual(core.choose_wallpaper(video, 'serieux')[0], image)
