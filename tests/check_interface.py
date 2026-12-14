"""Contrôle GTK sans changer les réglages ni lancer les moteurs."""
import os
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

os.environ['GSETTINGS_BACKEND'] = 'memory'
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'application'))
import interface as ui
from interface import Gtk, Gio, GLib, Gdk, core


def spin(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        GLib.MainContext.default().iteration(False)
        time.sleep(.005)


def check(folder):
    app = Gtk.Application(application_id='local.atelier.Test', flags=Gio.ApplicationFlags.NON_UNIQUE)
    app.register(None)
    marker = folder / 'mode-actif'
    marker.write_text('serieux')
    image = folder / 'test.svg'
    image.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12"/>')
    item = core.import_wallpaper(image)
    w = ui.AtelierWindow(app)
    assert w.stack.get_visible_child_name() == 'modes'
    for width, height in ((840, 600), (1280, 800)):
        w.set_default_size(width, height)
        w.present()
        spin(.2)
        assert w.get_width() <= width + 40, (width, w.get_width())
        for page in w.stack.get_pages():
            w.stack.set_visible_child_name(page.get_name())
            spin(.03)
            assert page.get_child().get_width() > 0
    for page in w.stack.get_pages():
        w.stack.set_visible_child_name(page.get_name())
        print(page.get_title(), page.get_child().measure(Gtk.Orientation.HORIZONTAL, -1)[0])
    w.key_pressed(None, Gdk.KEY_f, 0, Gdk.ModifierType.CONTROL_MASK)
    assert w.stack.get_visible_child_name() == 'wallpaper'
    w.library_query.set_text('Aucun résultat xyz')
    w.rebuild_library()
    assert not w.apply_wall.get_sensitive()
    w.open_library()
    assert w.apply_wall.get_sensitive()
    w.only_favorites.set_active(True)
    assert not w.apply_wall.get_sensitive()
    core.toggle_favorite(item['id'])
    core.atomic_text(marker, 'anime\n')
    spin(1.2)
    assert w.apply_wall.get_sensitive(), w.stats.get_text()
    assert 'animé' in w.mode_badge.get_label()
    for i in range(w.shortcut_action.get_model().get_n_items()):
        w.shortcut_action.set_selected(i)
    w.load_palette(core.COLORS, 45)
    assert w.opacity.get_value() == 45
    w.load_palette(None, None)
    assert w.opacity.get_value() == 64
    w.check_health(None)
    for _ in range(50):
        if w.content.get_sensitive():
            break
        spin(.1)
    assert 'Bibliothèque' in w.health.get_text(), w.status.get_text()
    def wait_for_action():
        for _ in range(50):
            if w.content.get_sensitive():
                return
            spin(.1)
        raise AssertionError(w.status.get_text())

    interface = Gio.Settings.new('org.gnome.desktop.interface')
    with patch.object(core, 'HOME', folder):
        for theme in (w.cursor_themes[0], w.cursor_themes[-1], w.cursor_themes[0]):
            w.cursor.select_row(w.cursor.get_row_at_index(w.cursor_themes.index(theme)))
            w.apply_pack.emit('clicked')
            wait_for_action()
            assert interface.get_string('cursor-theme') == theme
            assert core.load()['cursor_mix_theme'] == theme

    def fail():
        raise ValueError('Échec de test')

    w.perform('Test', fail, lambda _: None)
    wait_for_action()
    assert w.status.get_text() == 'Échec de test'
    for layout in ('centered', 'zoom'):
        w.fixed_layout.set_selected(list(core.FIXED_LAYOUTS).index(layout))
        w.save_fixed_layout(None)
        wait_for_action()
        assert core.current_background()['picture-options'] == layout

    profile = folder / 'firefox'
    profile.mkdir()
    with patch.multiple(core, HOME=folder, EXTENSIONS=folder / 'extensions'), \
         patch.object(ui.desktop, 'firefox_profiles', return_value=[profile]), \
         patch.object(ui.desktop, 'special_directory', return_value=folder), \
         patch.object(core, 'active_extensions', return_value=set()), \
         patch.object(ui.desktop, 'installed_extensions', return_value=set()):
        for index in range(2):
            w.stack.set_visible_child_name('wallpaper')
            w.import_files([image])
            wait_for_action()
            entry = w.library.get_selected_row().item['id']
            w.favorite_selected(None)
            wait_for_action()
            assert entry in core.load()['favorites']

            w.stack.set_visible_child_name('colors')
            opacity = 50 + index
            w.load_palette(core.COLORS, opacity)
            w.save_palette(None)
            wait_for_action()
            assert core.load()['menu_opacity'] == opacity

            w.stack.set_visible_child_name('firefox')
            preset = ('graphite', 'lavender')[index]
            w.firefox_preset.set_selected(list(ui.desktop.FIREFOX_PRESETS).index(preset))
            w.save_firefox(None)
            wait_for_action()
            assert core.load()['firefox_styles']['anime']['preset'] == preset

            w.stack.set_visible_child_name('shortcuts')
            w.shortcut_name.set_text(f'Essai {index}')
            w.create_named_shortcut(None)
            wait_for_action()
            assert list(folder.glob(f'atelier-action-essai-{index}*.desktop'))

            w.stack.set_visible_child_name('backups')
            w.backup_name.set_text(f'Essai {index}')
            w.create_backup(None)
            wait_for_action()
            assert w.status.get_text() == f'Essai {index} est enregistrée.'

    w.close()
    print('GTK OK')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        with patch.multiple(core, DATA=folder, LIBRARY=folder / 'fonds', PREFERENCES=folder / 'preferences.json'):
            errors = []
            with patch.object(sys, 'excepthook', lambda kind, value, trace: errors.append(value)):
                check(folder)
            assert not errors, errors
