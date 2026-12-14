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
