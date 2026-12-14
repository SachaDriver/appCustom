import queue
import struct
import subprocess
import threading
import zipfile
from pathlib import Path

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
if __name__ == '__main__':
    import os
    from gi.module import get_introspection_module

    gtk = get_introspection_module('Gtk')
    legacy_gtk = (gtk.get_major_version(), gtk.get_minor_version()) < (4, 19)
    if legacy_gtk and os.environ.get('DISPLAY'):
        # Avoid stale cursor animation frames in older GTK Wayland clients.
        os.environ.setdefault('GDK_BACKEND', 'x11,wayland')

    # libXcursor on some distributions omits the XDG user icon directory.
    # Include the directories containing themes installed by the Atelier.
    default_paths = [str(Path.home() / '.icons'), '/usr/share/icons', '/usr/share/pixmaps']
    configured = os.environ.get('XCURSOR_PATH', '').split(os.pathsep)
    paths = [str(Path.home() / '.local/share/icons'), *configured, *default_paths]
    os.environ['XCURSOR_PATH'] = os.pathsep.join(dict.fromkeys(path for path in paths if path))

from gi.repository import Gdk, Gio, GLib, Gtk, Pango

import atelier as core
from backup_views import BackupPanel
import desktop_tools as desktop
from desktop_views import DesktopPanels
import sources
from cursor_preview import png_for_cursor

COLOR_LABELS = {
    'panel': 'Barre du haut',
    'menu': 'Fond des menus',
    'text': 'Texte des menus et de la barre',
    'accent': 'Boutons actifs et curseurs',
    'dock': 'Indicateurs du dock',
    'files': 'Fond de l’explorateur Fichiers',
    'firefox': 'Barres et menus de Firefox',
}
FILTERS = {'all': 'Tous les types', **core.KINDS}
FLOURISH_SCHEMA = 'org.gnome.shell.extensions.flourish'
NAV_ICONS = {
    'modes': 'go-home-symbolic', 'wallpaper': 'preferences-desktop-wallpaper-symbolic',
    'online': 'web-browser-symbolic', 'colors': 'applications-graphics-symbolic',
    'firefox': 'web-browser-symbolic', 'animations': 'preferences-system-performance-symbolic',
    'cursor': 'input-mouse-symbolic', 'terminal': 'utilities-terminal-symbolic',
    'desktop': 'preferences-desktop-display-symbolic',
    'shortcuts': 'preferences-desktop-keyboard-shortcuts-symbolic',
    'backups': 'document-save-symbolic', 'health': 'dialog-information-symbolic',
}
NAV_HINTS = {
    'modes': 'mode animé sérieux accueil', 'wallpaper': 'fond image vidéo animé fixe import',
    'online': 'internet image recherche wallhaven', 'colors': 'couleur apparence palette dock',
    'firefox': 'navigateur thème fond accueil', 'animations': 'effets fenêtres mouvement',
    'cursor': 'pointeur curseur pack taille', 'terminal': 'kitty onglets texte',
    'desktop': 'bureau barre dock fichiers verre', 'shortcuts': 'lanceur raccourci bureau',
    'backups': 'sauvegarde restaurer profil', 'health': 'diagnostic vérifier erreur',
}


def cursor_role_sources(theme):
    selections = {}
    for role in core.CURSOR_ROLES:
        candidates = core.cursor_role_candidates(role)
        selected = next((item for item in candidates if item[0] == theme), None)
        if selected is None:
            selected = next((item for item in candidates if item[0] == 'Yaru'), None)
        if selected is None and candidates:
            selected = candidates[0]
        if selected:
            selections[role] = {'theme': selected[0], 'cursor': selected[1]}
    return selections


def column(spacing=12):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)


def label(text='', style=None, wrap=False):
    item = Gtk.Label(label=text, xalign=0, wrap=wrap)
    if style:
        item.add_css_class(style)
    return item


def button(text, handler, suggested=False):
    widget = Gtk.Button(label=text)
    widget.connect('clicked', handler)
    if suggested:
        widget.add_css_class('suggested-action')
    return widget


def slider(low, high, value, suffix=''):
    widget = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, low, high, 1)
    widget.set_hexpand(True)
    widget.set_size_request(150, -1)
    widget.set_draw_value(True)
    widget.set_value(value)
    widget.set_format_value_func(lambda scale, amount: f'{amount:.0f}{suffix}')
    return widget


def setting_row(text, widget):
    row = Gtk.Box(spacing=18)
    name = label(text, wrap=True)
    name.set_hexpand(True)
    row.append(name)
    row.append(widget)
    return row


class AtelierWindow(Gtk.ApplicationWindow, DesktopPanels, BackupPanel):
    def __init__(self, app):
        super().__init__(application=app, title='Atelier du bureau', default_width=1240, default_height=840)
        Gtk.Settings.get_default().set_property('gtk-application-prefer-dark-theme', True)
        self.prefs = core.load()
        self.dialog = None
        self.items = {}
        self.set_size_request(730, 480)
        titlebar = Gtk.HeaderBar()
        titlebar.set_title_widget(label('Atelier du bureau', 'app-title'))
        self.set_titlebar(titlebar)

        css = Gtk.CssProvider()
        css.load_from_data(b'''
            window.atelier, window.atelier > .atelier-surface {
                background: #151820;
                color: #edf0f7;
                opacity: 1;
            }
            .atelier .credit {
                background: #2a3843;
                color: #c6ead9;
                border-radius: 12px;
                padding: 4px 10px;
                margin: 5px 12px 5px 0;
                font-size: 11px;
                font-weight: bold;
            }
            .atelier headerbar { background: #1d202a; color: #edf0f7; border-bottom: 1px solid #303541; }
            .atelier .page { padding: 26px 32px; }
            .atelier .page-header { padding: 18px 22px; border-radius: 16px; background: linear-gradient(110deg, #253933, #242b3a); }
            .atelier .page-caption { font-size: 14px; color: #d3dce7; }
            .atelier .page-icon { color: #a4e2c6; }
            .atelier .navigation { background: #191c24; padding: 14px 10px; }
            .atelier .nav-heading { padding: 3px 8px; font-size: 11px; font-weight: bold; letter-spacing: 1px; }
            .atelier .nav-row { min-height: 35px; margin: 2px 0; padding: 3px 8px; border-radius: 9px; }
            .atelier .nav-row:hover { background: alpha(currentColor, .07); }
            .atelier .nav-row:selected { background: #293a37; color: #d7f6e8; }
            .atelier .nav-icon { color: #a8b2c2; }
            .atelier .nav-row:selected .nav-icon { color: #a4e2c6; }
            .atelier .nav-search { margin: 4px 2px 10px; }
            .atelier button.suggested-action { background: #a4e2c6; color: #16271e; font-weight: bold; }
            .atelier button.suggested-action:hover { background: #bbf1d8; }
            .atelier button.suggested-action:disabled { background: #414740; color: #b0bbb5; }
            .atelier .mode-icon { color: #a4e2c6; }
            .atelier .heading { font-size: 34px; font-weight: bold; }
            .atelier .app-title { font-weight: bold; }
            .atelier .card { padding: 16px; border: 1px solid #303541; border-radius: 14px; background: #1d212b; }
            .atelier .section { font-size: 17px; font-weight: bold; }
            .atelier .mode { border: 1px solid #343b48; padding: 20px; }
            .atelier .current { border-color: #87dac6; background: #202d2c; }
            .atelier .badge { color: #97e6d3; font-weight: bold; }
            .atelier button { border-radius: 9px; min-height: 36px; }
            .atelier entry, .atelier searchentry, .atelier dropdown { min-height: 38px; }
            .atelier .mode-badge { border: 1px solid #426258; border-radius: 999px; background: #25352f; color: #c9f3df; padding: 0 12px; }
            .atelier stackswitcher button { padding: 6px; }
            .atelier stacksidebar row { border-radius: 9px; margin: 3px 6px; }
            .atelier .preview { border-radius: 10px; background: #101015; }
            .atelier .cursor-preview { border-radius: 10px; background: #17191f; padding: 12px; }
            .atelier .cursor-pack-row { min-height: 46px; padding: 5px 8px; }
            .atelier .library { background: transparent; }
            .atelier .drop-note { padding: 5px 10px; border: 1px dashed alpha(currentColor, .42); border-radius: 6px; }
            .atelier .library row { padding: 9px 10px; border-radius: 6px; }
            .atelier .status { padding: 9px 15px; }
            .atelier .status-bar { background: #1a1d26; }


        ''')
        Gtk.StyleContext.add_provider_for_display(self.get_display(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        layout = column(0)
        self.add_css_class('atelier')
        layout.add_css_class('atelier-surface')
        self.content = Gtk.Box()
        self.content.set_vexpand(True)
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, hexpand=True, vexpand=True)
        navigation = column(6)
        navigation.add_css_class('navigation')
        navigation.append(label('RUBRIQUES', 'nav-heading'))
        self.nav_search = Gtk.SearchEntry(placeholder_text='Rechercher…',
                                          tooltip_text='Aller à une rubrique · Ctrl+K')
        self.nav_search.add_css_class('nav-search')
        self.nav_search.connect('search-changed', self.filter_navigation)
        self.nav_search.connect('activate', self.open_navigation_result)
        navigation.append(self.nav_search)
        self.nav_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.nav_list.set_placeholder(label('Aucune rubrique trouvée.', 'dim-label', wrap=True))
        self.nav_list.connect('row-selected', self.navigate_to_row)
        self.nav_rows = {}
        nav_scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        nav_scroll.set_child(self.nav_list)
        navigation.append(nav_scroll)
        side_scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, min_content_width=210)
        side_scroll.set_child(navigation)
        self.content.append(side_scroll)
        nav = Gtk.ToggleButton(icon_name='sidebar-show-symbolic', active=True,
                               tooltip_text='Afficher ou masquer la navigation')
        nav.connect('toggled', lambda widget: side_scroll.set_visible(widget.get_active()))
        self.nav_toggle = nav
        titlebar.pack_start(nav)
        self.content.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))
        self.content.append(self.stack)
        layout.append(self.content)
        layout.append(Gtk.Separator())
        self.status = label('Prêt', 'dim-label', wrap=True)
        self.status.set_lines(2)
        self.status.set_ellipsize(Pango.EllipsizeMode.END)
        self.status.add_css_class('status')
        self.status.set_selectable(True)
        footer = Gtk.Box(spacing=8)
        footer.add_css_class('status-bar')
        self.status.set_hexpand(True)
        footer.append(self.status)
        self.details = button('Détails', self.show_details)
        self.details.set_visible(False)
        footer.append(self.details)
        credit = label('Made by SachaB', 'credit')
        credit.set_valign(Gtk.Align.CENTER)
        footer.append(credit)
        layout.append(footer)
        self.set_child(layout)

        self.spinner = Gtk.Spinner()
        titlebar.pack_end(self.spinner)
        self.mode_badge = button('', lambda _: self.stack.set_visible_child_name('modes'))
        self.mode_badge.add_css_class('mode-badge')
        self.mode_badge.set_tooltip_text('Voir le mode actif et changer de bureau')
        titlebar.pack_start(self.mode_badge)
        self.modes_page()
        self.wallpaper_page()
        self.online_page()
        self.colors_page()
        self.animations_page()
        self.terminal_page()
        self.desktop_page()
        self.firefox_page()
        self.shortcut_page()
        self.backup_page()
        self.health_page()
        self.stack.connect('notify::visible-child-name', self.on_page)
        self.populate_navigation()
        keys = Gtk.EventControllerKey()
        keys.connect('key-pressed', self.key_pressed)
        self.add_controller(keys)
        self.watch = Gio.File.new_for_path(str(core.DATA)).monitor_directory(Gio.FileMonitorFlags.NONE, None)
        self.watch.connect('changed', self.changed_files)
        self.pending = 0
        self.connect('close-request', self.stop_watch)

    def populate_navigation(self):
        pages = self.stack.get_pages()
        titles = {page.get_name(): page.get_title() for page in
                  (pages.get_item(index) for index in range(pages.get_n_items()))}
        groups = (
            ('BUREAU', ('modes', 'wallpaper', 'online')),
            ('PERSONNALISATION', ('desktop', 'colors', 'animations', 'cursor', 'firefox', 'terminal')),
            ('OUTILS', ('shortcuts', 'backups', 'health')),
        )
        self.nav_groups = {}
        for group, keys in groups:
            heading = Gtk.ListBoxRow(selectable=False, activatable=False, can_focus=False)
            heading.set_child(label(group, 'nav-heading'))
            self.nav_list.append(heading)
            self.nav_groups[heading] = keys
            for key in keys:
                self.add_navigation_row(key, titles[key])
        self.sync_navigation_selection()

    def add_navigation_row(self, key, title):
        row = Gtk.ListBoxRow()
        row.add_css_class('nav-row')
        row.page_key = key
        row.search_text = f'{title} {key} {NAV_HINTS.get(key, "")}'.casefold()
        content = Gtk.Box(spacing=10)
        icon = Gtk.Image.new_from_icon_name(NAV_ICONS.get(key, 'preferences-other-symbolic'))
        icon.add_css_class('nav-icon')
        content.append(icon)
        content.append(label(title))
        row.set_child(content)
        self.nav_rows[key] = row
        self.nav_list.append(row)

    def filter_navigation(self, *_):
        query = self.nav_search.get_text().strip().casefold()
        for row in self.nav_rows.values():
            row.set_visible(all(word in row.search_text for word in query.split()))
        for heading, keys in self.nav_groups.items():
            heading.set_visible(any(self.nav_rows[key].get_visible() for key in keys))

    def open_navigation_result(self, *_):
        self.filter_navigation()
        row = next((row for row in self.nav_rows.values() if row.get_visible()), None)
        if row is not None:
            self.nav_list.select_row(row)
            self.navigate_to_row(self.nav_list, row)
            row.grab_focus()

    def navigate_to_row(self, _listbox, row):
        if row is None:
            return
        self.stack.set_visible_child_name(row.page_key)
        self.nav_search.set_text('')

    def sync_navigation_selection(self):
        key = self.stack.get_visible_child_name()
        row = self.nav_rows.get(key)
        if row is not None:
            self.nav_list.select_row(row)

    def stop_watch(self, *_):
        self.watch.cancel()
        if self.pending:
            GLib.source_remove(self.pending)
            self.pending = 0
        return False

    def changed_files(self, monitor, file, other, event):
        if file.get_basename() in ('preferences.json', 'mode-actif', 'image-firefox-active'):
            if self.pending:
                GLib.source_remove(self.pending)
            self.pending = GLib.timeout_add(450, self.sync_library)

    def sync_library(self):
        if not self.content.get_sensitive():
            return True
        self.pending = 0
        try:
            prefs = core.load()
            if self.prefs != prefs:
                self.prefs = prefs
                self.rebuild_library()
            else:
                self.refresh_wallpaper_status()
        except (OSError, ValueError, RuntimeError, GLib.Error) as error:
            self.report(f'Actualisation du bureau interrompue · {error}')
        return False

    def health_page(self):
        page = self.page('health', 'Diagnostic', 'Vérifie les fichiers de ta bibliothèque et les lanceurs sans modifier le bureau. Ce contrôle ne démarre aucun moteur de rendu.')
        page.append(button('Vérifier maintenant', self.check_health, True))
        self.health = label('Lance la vérification pour afficher les résultats.', wrap=True)
        self.health.set_selectable(True)
        self.health.add_css_class('card')
        page.append(self.health)
        page.append(label('Que faire en cas de problème ?', 'section'))
        page.append(label('Fond absent ou incomplet · réimporte le fichier ou le projet complet dans Fonds d’écran.\n\nLanceur absent · ouvre Raccourcis pour le recréer.\n\nFirefox a changé de profil · ouvre Sauvegardes pour réparer le thème.\n\nMoteur manquant · consulte la rubrique Compatibilité dans Bureau.', wrap=True))

    def check_health(self, _):
        def finish(report):
            self.health.set_text(report)
            self.report('Vérification terminée.')
        self.perform('Vérification des fichiers…', desktop.health_report, finish)

    def on_page(self, *_):
        self.sync_navigation_selection()
        if self.stack.get_visible_child_name() == 'firefox':
            self.refresh_firefox_settings()
        if self.stack.get_visible_child_name() == 'shortcuts':
            self.refresh_shortcuts()

    def key_pressed(self, controller, key, code, state):
        if not self.content.get_sensitive() or state != Gdk.ModifierType.CONTROL_MASK:
            return False
        if key == Gdk.KEY_f:
            self.stack.set_visible_child_name('wallpaper')
            self.library_query.grab_focus()
        elif key == Gdk.KEY_k:
            self.nav_toggle.set_active(True)
            self.nav_search.grab_focus()
            self.nav_search.set_text('')
        elif key == Gdk.KEY_o:
            self.import_files_dialog()
        elif key == Gdk.KEY_h:
            self.stack.set_visible_child_name('modes')
        else:
            return False
        return True

    def import_files_dialog(self):
        self.choose('Importer des fonds', Gtk.FileChooserAction.OPEN, self.import_files, multiple=True)


    def page(self, key, title, caption, *, scroll=True):
        page = column(14)
        page.add_css_class('page')
        header = Gtk.Box(spacing=16)
        header.add_css_class('page-header')
        icon = Gtk.Image.new_from_icon_name(NAV_ICONS.get(key, 'preferences-other-symbolic'))
        icon.set_pixel_size(32)
        icon.add_css_class('page-icon')
        header.append(icon)
        heading = column(4)
        heading.set_hexpand(True)
        heading.append(label(title, 'heading'))
        heading.append(label(caption, 'page-caption', wrap=True))
        header.append(heading)
        page.append(header)
        if scroll:
            view = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
            view.set_child(page)
        else:
            view = page
        self.stack.add_titled(view, key, title)
        return page

    def show_details(self, _):
        window = Gtk.Window(title='Détails de l’opération', transient_for=self, modal=True,
                            default_width=540, default_height=320)
        body = label(self.status.get_tooltip_text() or self.status.get_text(), wrap=True)
        body.set_selectable(True)
        body.set_valign(Gtk.Align.START)
        body.add_css_class('page')
        view = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        view.set_child(body)
        window.set_child(view)
        window.present()

    def report(self, text):
        self.details.set_visible(len(text) > 90 or '\n' in text)
        self.status.set_text(text.splitlines()[0] if text else '')
        self.status.set_tooltip_text(text)

    def perform(self, progress, action, finished, *, on_error=None):
        if not self.content.get_sensitive():
            return
        self.spinner.start()
        self.content.set_sensitive(False)
        self.report(progress)
        app = self.get_application()
        app.hold()

        def complete(result, error):
            try:
                if self.get_application() is not app:
                    return GLib.SOURCE_REMOVE
                if error is not None:
                    message = str(error).strip() or type(error).__name__
                    self.report(message)
                    if on_error:
                        on_error(message)
                else:
                    self.prefs = core.load()
                    finished(result)
                    self.refresh_wallpaper_status()
            except (OSError, ValueError, RuntimeError, GLib.Error, subprocess.SubprocessError) as error:
                self.report(f'Actualisation interrompue · {error}')
            finally:
                self.spinner.stop()
                self.content.set_sensitive(True)
                app.release()
            return GLib.SOURCE_REMOVE

        def work():
            try:
                result = action()
            except Exception as error:
                GLib.idle_add(complete, None, error, priority=GLib.PRIORITY_DEFAULT)
            else:
                GLib.idle_add(complete, result, None, priority=GLib.PRIORITY_DEFAULT)

        threading.Thread(target=work, daemon=True).start()

    def choose(self, title, action, callback, *, folder=None, suffixes=None, multiple=False):
        dialog = Gtk.FileChooserNative.new(title, self, action, 'Sélectionner', 'Annuler')
        dialog.set_select_multiple(multiple)
        if folder and Path(folder).is_dir():
            dialog.set_current_folder(Gio.File.new_for_path(folder))
        if suffixes:
            filter_ = Gtk.FileFilter(name='Fonds vidéo et archives ZIP')
            for suffix in sorted(suffixes):
                filter_.add_suffix(suffix.lstrip('.'))
            dialog.add_filter(filter_)
        self.dialog = dialog

        def response(window, result):
            files = []
            if result == Gtk.ResponseType.ACCEPT:
                selection = window.get_files()
                for index in range(selection.get_n_items()):
                    if chosen := selection.get_item(index).get_path():
                        files.append(Path(chosen))
            window.destroy()
            self.dialog = None
            if files:
                callback(files if multiple else files[0])

        dialog.connect('response', response)
        dialog.show()

    def wallpaper_page(self):
        page = self.page('wallpaper', 'Fonds d’écran', 'Le mode actif change immédiatement. Pour l’autre mode, le fond sera prêt à la prochaine bascule. Le mode sérieux utilise une image fixe ou une capture vidéo.')
        page.set_spacing(10)
        toolbar = Gtk.Box(spacing=8)
        import_button = button('Importer fichiers ou ZIP…', lambda _: self.import_files_dialog(), True)
        import_button.set_tooltip_text('Sélectionne une ou plusieurs images, vidéos ou archives ZIP.')
        toolbar.append(import_button)
        project_button = button('Importer un projet complet…', lambda _: self.choose(
            'Choisir le dossier du projet Wallpaper Engine', Gtk.FileChooserAction.SELECT_FOLDER, self.import_file))
        project_button.set_tooltip_text('Choisis le dossier qui contient project.json et tous les fichiers de la scène.')
        toolbar.append(project_button)
        note = label('Dépose tes fichiers dans cet onglet', 'drop-note', wrap=True)
        toolbar.append(note)
        page.append(toolbar)
        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop.connect('drop', self.drop_wallpapers)
        page.add_controller(drop)

        filters = Gtk.Box(spacing=8)
        self.library_query = Gtk.SearchEntry(hexpand=True, placeholder_text='Rechercher un fond')
        self.library_query.update_property([Gtk.AccessibleProperty.LABEL], ['Rechercher un fond'])
        self.library_query.connect('search-changed', lambda *_: self.rebuild_library())
        self.filter = Gtk.DropDown(model=Gtk.StringList.new(list(FILTERS.values())))
        self.filter.connect('notify::selected', lambda *_: self.rebuild_library())
        self.library_sort = Gtk.DropDown(model=Gtk.StringList.new(['Récents', 'Nom A–Z', 'Type']))
        self.library_sort.connect('notify::selected', lambda *_: self.rebuild_library())
        self.library_sort.update_property([Gtk.AccessibleProperty.LABEL], ['Trier les fonds'])
        self.only_favorites = Gtk.ToggleButton(label='Favoris')
        self.only_favorites.connect('toggled', lambda *_: self.rebuild_library())
        for control in (self.library_query, self.filter, label('Trier'), self.library_sort, self.only_favorites):
            filters.append(control)
        clear = Gtk.Button(icon_name='edit-clear-symbolic', tooltip_text='Effacer la recherche et les filtres')
        clear.connect('clicked', lambda _: self.open_library())
        filters.append(clear)
        page.append(filters)

        library_tools = Gtk.Box(spacing=8)
        self.rename_wall = button('Renommer…', self.confirm_rename)
        self.rename_wall.set_tooltip_text('Change le nom du fond sélectionné dans la bibliothèque.')
        self.remove_wall = button('Supprimer…', self.confirm_remove)
        self.remove_wall.set_tooltip_text('Met à la corbeille la copie du fond importé.')
        self.favorite_wall = button('Ajouter aux favoris', self.favorite_selected)
        self.trash_button = button('Corbeille', self.show_trash)
        for control in (self.favorite_wall, self.rename_wall, self.remove_wall, self.trash_button):
            library_tools.append(control)
        page.append(library_tools)
        self.thumbnails = {}

        shelf = Gtk.Box(spacing=12)
        shelf.set_size_request(-1, 270)
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, min_content_width=225)
        scroll.add_css_class('card')
        self.library = Gtk.ListBox()
        self.library.add_css_class('library')
        self.library.set_placeholder(label('Aucun fond ne correspond.', 'dim-label', wrap=True))
        self.library.connect('row-selected', self.wallpaper_selected)
        scroll.set_child(self.library)
        shelf.append(scroll)

        preview = column(8)
        preview.add_css_class('card')
        preview.set_hexpand(True)
        self.preview = Gtk.Picture(content_fit=Gtk.ContentFit.CONTAIN, can_shrink=True, vexpand=True)
        self.preview.set_size_request(170, 170)
        self.preview.add_css_class('preview')
        self.preview_caption = label('Sélectionne un fond dans la bibliothèque.', 'dim-label', wrap=True)
        self.preview_caption.set_ellipsize(Pango.EllipsizeMode.END)
        self.preview_caption.set_lines(2)
        preview.append(self.preview)
        preview.append(self.preview_caption)
        shelf.append(preview)
        page.append(shelf)

        actions = Gtk.Box(spacing=8)
        self.apply_wall = button('Appliquer au mode actif', lambda _: self.apply_wallpaper(), True)
        self.use_animated = button('Pour le mode animé', lambda _: self.apply_wallpaper('anime'))
        self.use_serious = button('Pour le mode sérieux', lambda _: self.apply_wallpaper('serieux'))
        self.use_animated.set_tooltip_text('Enregistre ce fond pour le mode animé.')
        self.use_serious.set_tooltip_text('Enregistre une image fixe pour le mode sérieux.')
        for widget in (self.apply_wall, self.use_animated, self.use_serious):
            actions.append(widget)
        page.append(actions)
        self.active_mode = label('', 'app-title', wrap=True)
        page.append(self.active_mode)
        self.bindings = label('', 'dim-label', wrap=True)
        page.append(self.bindings)
        self.connect('notify::is-active', self.refresh_wallpaper_status)
        reset = button('Rétablir les associations d’origine', self.reset_bindings)
        reset.set_halign(Gtk.Align.START)
        page.append(reset)

        advanced = Gtk.Expander(label='Affichage du fond fixe et projets Wallpaper Engine')
        advanced.add_css_class('card')
        page.append(advanced)
        page = column(12)
        page.set_margin_top(12)
        advanced.set_child(page)
        page.append(label('Affichage du fond fixe', 'section'))
        self.fixed_layout = Gtk.DropDown.new_from_strings(list(core.FIXED_LAYOUTS.values()))
        layout = self.prefs.get('fixed_layout', core.current_background().get('picture-options'))
        self.fixed_layout.set_selected(list(core.FIXED_LAYOUTS).index(layout) if layout in core.FIXED_LAYOUTS else 0)
        options = Gtk.Box(spacing=8)
        options.append(self.fixed_layout)
        options.append(button('Appliquer l’affichage', self.save_fixed_layout))
        page.append(options)
        page.append(label('Ce choix est mémorisé pour les images fixes. Il s’applique aussi aux captures utilisées en mode sérieux.', 'dim-label', wrap=True))
        page.append(Gtk.Separator())
        page.append(label('Importer depuis le Workshop ou VSThemes', 'section'))
        page.append(label('Télécharge le projet dans ton navigateur, puis importe son ZIP ou le dossier extrait. Garde project.json et tous les fichiers ensemble. Les projets Web, vidéo et scène sont acceptés par l’importateur. Le rendu dépend du moteur Linux et des ressources du projet.', 'dim-label', wrap=True))
        links = Gtk.Box(spacing=8)
        for title, uri in (
                ('Steam Workshop', 'https://steamcommunity.com/app/431960/workshop/'),
                ('Downloader ManifestDex', 'https://manifestdex.com/workshop/431960'),
                ('VSThemes', 'https://vsthemes.org/en/wallpapers/')):
            links.append(Gtk.LinkButton(uri=uri, label=title))
        page.append(links)
        page.append(button('Importer un ZIP ou des fichiers…', lambda _: self.import_files_dialog()))
        page.append(label('Importe le dossier contenant project.json ou son ZIP complet. Les ressources supplémentaires concernent certaines scènes 3D.', 'dim-label', wrap=True))
        self.assets = label('', 'dim-label', wrap=True)
        page.append(setting_row('Ressources Wallpaper Engine', button('Choisir le dossier assets…', lambda _: self.choose(
            'Dossier assets de Wallpaper Engine', Gtk.FileChooserAction.SELECT_FOLDER, self.choose_assets))))
        page.append(self.assets)
        reset_assets = button('Oublier le dossier de ressources', self.reset_assets)
        reset_assets.set_tooltip_text('Revient aux ressources autonomes sans supprimer de fichiers.')
        page.append(reset_assets)
        resume = Gtk.Switch(active=self.prefs.get('resume_engine', False), valign=Gtk.Align.CENTER)
        resume.connect('notify::active', self.save_resume_engine)
        page.append(setting_row('Relancer Wallpaper Engine à la connexion', resume))
        self.rebuild_library()

    def save_fixed_layout(self, _):
        layout = list(core.FIXED_LAYOUTS)[self.fixed_layout.get_selected()]
        self.perform('Modification du fond fixe…', lambda: core.set_fixed_layout(layout),
                     lambda _: self.report(f'Affichage du fond fixe · {core.FIXED_LAYOUTS[layout]}.'))

    def online_page(self):
        wallhaven = self.page('online', 'Wallhaven', 'Recherche des images fixes ou importe le lien d’une fiche Wallhaven.', scroll=False)
        line = Gtk.Box(spacing=8)
        self.wall_query = Gtk.SearchEntry(hexpand=True, placeholder_text='Rechercher une image fixe')
        self.wall_query.connect('activate', lambda *_: self.search_online(1, new_search=True))
        line.append(self.wall_query)
        line.append(button('Rechercher', lambda _: self.search_online(1, new_search=True), True))
        wallhaven.append(line)

        self.wall_link = Gtk.Entry(hexpand=True, placeholder_text='Lien d’une fiche Wallhaven')
        self.wall_link.connect('activate', self.import_wallhaven_link)
        line = Gtk.Box(spacing=8)
        line.append(self.wall_link)
        line.append(button('Importer le lien', self.import_wallhaven_link))
        wallhaven.append(line)

        pages = Gtk.Box(spacing=8)
        self.wall_previous = button('Précédente', lambda _: self.search_online(self.wall_page - 1))
        self.wall_next = button('Suivante', lambda _: self.search_online(self.wall_page + 1))
        self.wall_count = label('', 'dim-label')
        for widget in (self.wall_previous, self.wall_count, self.wall_next):
            pages.append(widget)
        pages.set_halign(Gtk.Align.START)
        wallhaven.append(pages)
        self.wall_previous.set_sensitive(False)
        self.wall_next.set_sensitive(False)
        self.wall_page = 1
        self.wall_search = ''
        self.thumbnail_batch = object()
        self.wall_grid = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True,
                                     min_children_per_line=2, max_children_per_line=4,
                                     row_spacing=9, column_spacing=9)
        results = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        results.set_child(self.wall_grid)
        wallhaven.append(results)

    def search_online(self, page, *, new_search=False):
        query = self.wall_query.get_text() if new_search else self.wall_search

        def finish(result):
            cards, last_page = result
            self.wall_search, self.wall_page = query, page
            self.wall_previous.set_sensitive(page > 1)
            self.wall_next.set_sensitive(page < last_page)
            self.wall_count.set_text(f'Page {page} / {last_page}' if cards else 'Aucun résultat')
            self.show_wallhaven_cards(cards)
            self.report('Résultats Wallhaven.' if cards else 'Aucun fond trouvé pour cette recherche.')

        self.perform('Recherche Wallhaven…', lambda: sources.search_wallhaven(query, page), finish)

    def show_wallhaven_cards(self, cards):
        self.thumbnail_batch = batch = object()
        while item := self.wall_grid.get_first_child():
            self.wall_grid.remove(item)
        pending = queue.SimpleQueue()
        for card in cards:
            tile = column(6)
            tile.add_css_class('card')
            picture = Gtk.Picture(content_fit=Gtk.ContentFit.COVER, can_shrink=True, width_request=120,
                                  height_request=95, halign=Gtk.Align.FILL)
            picture.add_css_class('preview')
            tile.append(picture)
            tile.append(label(f'{card["resolution"]} · {card["id"]}', 'dim-label'))
            tile.append(button('Importer', lambda _, result=card: self.import_wallhaven_card(result)))
            self.wall_grid.append(tile)
            pending.put((card, picture))

        def set_thumbnail(picture, content):
            if self.thumbnail_batch is batch:
                try:
                    picture.set_paintable(Gdk.Texture.new_from_bytes(GLib.Bytes.new(content)))
                except GLib.Error:
                    pass
            return GLib.SOURCE_REMOVE

        def worker():
            while self.thumbnail_batch is batch:
                try:
                    card, picture = pending.get_nowait()
                except queue.Empty:
                    break
                try:
                    content = sources.wallhaven_thumbnail(card)
                except (OSError, RuntimeError, ValueError):
                    continue
                GLib.idle_add(set_thumbnail, picture, content)

        for _ in range(min(4, len(cards))):
            threading.Thread(target=worker, daemon=True).start()

    def import_wallhaven_card(self, card):
        self.perform('Téléchargement Wallhaven…', lambda: sources.import_wallhaven(card), self.finish_import)

    def import_wallhaven_link(self, _widget):
        url = self.wall_link.get_text()
        self.perform('Import du lien Wallhaven…',
                     lambda: sources.import_wallhaven(sources.lookup_wallhaven(url)), self.finish_import)

    def save_resume_engine(self, switch, _property):
        enabled = switch.get_active()

        def apply():
            with core.wallpaper_lock():
                prefs = core.load()
                prefs['resume_engine'] = enabled
                core.save(prefs)

        self.perform('Enregistrement…', apply, lambda _: self.report('Option de démarrage enregistrée.'))

    def rebuild_library(self, preferred=None):
        rows = {}
        if preferred is None and (selection := self.library.get_selected_row()):
            preferred = selection.item['id']
        while first := self.library.get_row_at_index(0):
            self.library.remove(first)
        wallpapers = core.all_wallpapers(self.prefs)
        self.items = {item['id']: item for item in wallpapers}
        filter_key = list(FILTERS)[self.filter.get_selected()]
        imports = self.prefs.get('library', [])
        favorites = set(self.prefs.get('favorites', []))
        options = list(reversed(imports)) + wallpapers[:len(wallpapers) - len(imports)]
        sort = self.library_sort.get_selected()
        if sort == 1:
            options.sort(key=lambda item: item['name'].casefold())
        if sort == 2:
            options.sort(key=lambda item: (core.KINDS[item['kind']], item['name'].casefold()))
        query = self.library_query.get_text().strip().casefold()
        for item in options:
            key = item['id']
            if (filter_key not in ('all', item['kind']) or query not in item['name'].casefold()
                    or (self.only_favorites.get_active() and key not in favorites)):
                continue
            row = Gtk.ListBoxRow()
            row.item = item
            info = column(2)
            title = label(item['name'])
            title.set_ellipsize(Pango.EllipsizeMode.END)
            info.append(title)
            assignments = [core.MODE_LABELS[mode].removeprefix('mode ').capitalize()
                           for mode, setting in core.MODE_WALLPAPERS.items() if self.prefs.get(setting) == key]
            descriptions = [core.KINDS[item['kind']], *assignments]
            if key in favorites:
                descriptions.append('Favori')
            info.append(label(' · '.join(descriptions), 'dim-label'))
            row.set_tooltip_text(item['name'])
            row.set_child(info)
            self.library.append(row)
            rows[key] = row
        target = rows.get(preferred) or rows.get(self.prefs.get('last_wallpaper')) or self.library.get_row_at_index(0)
        if target:
            self.library.select_row(target)
        else:
            self.wallpaper_selected(self.library, None)
        self.refresh_wallpaper_status()
        count = len(self.prefs.get('trash', ()))
        self.trash_button.set_label(f'Corbeille ({count})' if count else 'Corbeille')
        self.assets.set_text(self.prefs.get('engine_assets', 'Certaines scènes demandent les fichiers d’origine de Wallpaper Engine.'))

    def refresh_wallpaper_status(self, *_args):
        mode = core.current_mode()
        prefs = core.load()
        entries = core.all_wallpapers(prefs)
        wallpapers = {item['id']: item['name'] for item in entries}
        self.mode_badge.set_label('●  ' + core.MODE_LABELS[mode].capitalize())
        for key, (card, title, caption, control) in self.tiles.items():
            active = key == mode
            (card.add_css_class if active else card.remove_css_class)('current')
            title.set_text(core.MODE_LABELS[key].capitalize() + ('  ·  Actif' if active else ''))
            control.set_label('Réappliquer' if active else 'Activer')
            identifier = prefs.get(core.MODE_WALLPAPERS[key])
            fallback = wallpapers.get('yoru', 'Fond système') if key == 'anime' else 'Fond système'
            caption.set_text(wallpapers.get(identifier, 'Fond introuvable' if identifier else fallback))
            caption.set_tooltip_text(caption.get_text())
        favorite_count = len(set(wallpapers).intersection(prefs.get('favorites', [])))
        self.stats.set_text(f'{len(entries)} fonds   ·   {favorite_count} favoris   ·   {len(prefs.get("trash", []))} dans la corbeille')
        if hasattr(self, 'library') and (row := self.library.get_selected_row()):
            self.apply_wall.set_sensitive(self.use_serious.get_sensitive() if mode == 'serieux' else self.use_animated.get_sensitive())
        self.image_toggle.set_label('Masquer l’image' if mode == 'anime' and desktop.firefox_image_active() else 'Afficher l’image')
        self.image_toggle.set_sensitive(mode == 'anime')
        animated = wallpapers.get(prefs.get('animated_wallpaper'), wallpapers.get('yoru', 'Yoru Bang interactif'))
        serious = wallpapers.get(prefs.get('fixed_wallpaper'), wallpapers.get('gnome-image', 'Fond fixe GNOME'))
        if getattr(self, '_displayed_mode', mode) != mode and hasattr(self, 'desktop_controls'):
            self.refresh_desktop_panel()
            if hasattr(self, 'firefox_preset'):
                self.refresh_firefox_settings()
            interface = Gio.Settings.new('org.gnome.desktop.interface')
            self.cursor_size.set_value(interface.get_int('cursor-size'))
            theme = interface.get_string('cursor-theme')
            if theme in self.cursor_themes:
                self.cursor.select_row(self.cursor.get_row_at_index(self.cursor_themes.index(theme)))
            self.global_motion.set_active(interface.get_boolean('enable-animations'))
            self.dock_hover.set_active(core.FLOURISH in core.active_extensions())
            dock = desktop.settings_if_available(core.SCHEMA_DOCK)
            if dock:
                self.dock_opacity.set_value(dock.get_double('background-opacity') * 100)
                self.dock_size.set_value(dock.get_int('dash-max-icon-size'))
        self._displayed_mode = mode
        self.active_mode.set_text(f'Mode actif · {core.MODE_LABELS[mode].removeprefix("mode ").capitalize()}')
        self.bindings.set_text(f'Animé · {animated}     |     Sérieux · {serious}')

    def wallpaper_selected(self, _list, row):
        item = row.item if row else None
        self.apply_wall.set_sensitive(bool(item))
        self.use_animated.set_sensitive(bool(item))
        self.use_serious.set_sensitive(bool(item))
        imported = bool(item and any(saved['id'] == item['id'] for saved in self.prefs.get('library', [])))
        self.remove_wall.set_sensitive(imported)
        self.rename_wall.set_sensitive(bool(item))
        self.favorite_wall.set_sensitive(bool(item))
        favorite = item and item['id'] in self.prefs.get('favorites', [])
        self.favorite_wall.set_label('Retirer des favoris' if favorite else 'Ajouter aux favoris')
        self.preview.set_paintable(None)
        if not item:
            self.preview_caption.set_text('Aucun fond sélectionné.')
            return
        path = core.asset_path(item)
        kind = item['kind']
        missing = not path.exists()
        can_freeze = (kind != 'engine' or core.wallpaper_preview(item) is not None
                      or any(x.get('still_of') == item['id'] and core.asset_path(x).is_file()
                             for x in self.prefs.get('library', [])))
        self.use_serious.set_sensitive(not missing and can_freeze)
        self.use_animated.set_sensitive(not missing)
        self.apply_wall.set_sensitive(not missing and (core.current_mode() == 'anime' or can_freeze))
        if missing:
            self.preview_caption.set_text('Fichier introuvable. Réimporte le fond pour le rétablir.')
            return
        detail = core.KINDS[kind]
        if kind == 'engine':
            try:
                project, _ = core.scene_project(path)
                detail = {'web': 'Projet Web', 'scene': 'Scène Wallpaper Engine', 'video': 'Vidéo'}[project['type'].lower()]
            except (OSError, ValueError, TypeError, AttributeError) as error:
                self.use_animated.set_sensitive(False)
                if core.current_mode() == 'anime':
                    self.apply_wall.set_sensitive(False)
                detail = f'Projet incomplet · {error}'
        self.preview_caption.set_text(f'{item["name"]} · {detail}')
        preview = core.wallpaper_preview(item)
        if not can_freeze:
            self.preview_caption.set_text(f'{detail} · sans aperçu fixe pour le mode sérieux.')
        if preview and preview.suffix.lower() != '.gif':
            self.preview.set_filename(str(preview))
        elif preview or kind == 'video':
            thumbnail_path = preview or path
            thumbnail = self.thumbnails.get(item['id'])
            if thumbnail:
                self.preview.set_paintable(thumbnail)
            else:
                self.video_thumbnail(thumbnail_path, item['id'])

    def video_thumbnail(self, path, identifier):
        def work():
            try:
                result = subprocess.run(
                    ['ffmpeg', '-v', 'error', '-i', str(path), '-frames:v', '1',
                     '-vf', 'scale=640:-2', '-f', 'image2pipe', '-c:v', 'png', '-'],
                    capture_output=True, timeout=8, check=True)
            except (OSError, subprocess.SubprocessError):
                return

            def show():
                selected = self.library.get_selected_row()
                if selected and selected.item['id'] == identifier and result.stdout:
                    try:
                        texture = Gdk.Texture.new_from_bytes(GLib.Bytes.new(result.stdout))
                        if len(self.thumbnails) >= 16:
                            self.thumbnails.pop(next(iter(self.thumbnails)))
                        self.thumbnails[identifier] = texture
                        self.preview.set_paintable(texture)
                    except GLib.Error:
                        pass
                return GLib.SOURCE_REMOVE

            GLib.idle_add(show, priority=GLib.PRIORITY_DEFAULT)

        threading.Thread(target=work, daemon=True).start()

    def finish_import(self, item):
        self.library_query.set_text('')
        self.only_favorites.set_active(False)
        self.filter.set_selected(0)
        self.rebuild_library(item['id'])
        self.stack.set_visible_child_name('wallpaper')
        self.report(f'{item["name"]} est dans ta bibliothèque.')

    def import_file(self, path):
        self.perform('Import du fond…', lambda: core.import_wallpaper(path), self.finish_import)

    def drop_wallpapers(self, _target, files, _x, _y):
        paths = [Path(path) for file in files.get_files() if (path := file.get_path())]
        if paths:
            self.import_files(paths)
        return bool(paths)

    def import_files(self, paths):
        paths = core.group_project_sources(paths)

        def store():
            imported, failed = [], []
            for path in paths:
                try:
                    imported.append(core.import_wallpaper(path))
                except (OSError, ValueError, RuntimeError, GLib.Error, subprocess.SubprocessError,
                        zipfile.BadZipFile) as error:
                    failed.append(f'{path.name} · {error}')
            return imported, failed

        def finish(result):
            imported, failed = result
            if imported:
                self.finish_import(imported[-1])
            if len(paths) > 1 or failed:
                self.report('\n'.join([f'{len(imported)} fond(s) importé(s).', *failed]))

        self.perform('Import des fonds…', store, finish)

    def favorite_selected(self, _widget):
        row = self.library.get_selected_row()
        if row:
            identifier = row.item['id']

            def finish(favorite):
                self.rebuild_library(identifier)
                self.report('Ajouté aux favoris.' if favorite else 'Retiré des favoris.')

            self.perform('Mise à jour des favoris…', lambda: core.toggle_favorite(identifier), finish)

    def confirm_rename(self, _widget):
        row = self.library.get_selected_row()
        if row is None:
            return
        item = row.item
        dialog = Gtk.Dialog(title='Renommer le fond', transient_for=self, modal=True)
        dialog.add_button('Annuler', Gtk.ResponseType.CANCEL)
        save_name = dialog.add_button('Enregistrer', Gtk.ResponseType.ACCEPT)
        save_name.add_css_class('suggested-action')
        dialog.set_default_response(Gtk.ResponseType.ACCEPT)
        entry = Gtk.Entry(text=item['name'], max_length=100, activates_default=True, width_chars=40)
        entry.set_margin_top(12)
        entry.set_margin_bottom(12)
        entry.set_margin_start(12)
        entry.set_margin_end(12)
        dialog.get_content_area().append(entry)

        def answer(widget, response):
            name = entry.get_text()
            widget.destroy()
            if response == Gtk.ResponseType.ACCEPT:
                def finish(updated):
                    self.library_query.set_text('')
                    self.rebuild_library(updated['id'])
                    self.report(f'Nom enregistré · {updated["name"]}')

                self.perform('Renommage…', lambda: core.rename_wallpaper(item['id'], name), finish)

        dialog.connect('response', answer)
        dialog.present()

    def confirm(self, title, detail, action, callback):
        message = Gtk.AlertDialog(message=title, detail=detail,
                                  buttons=['Annuler', action], cancel_button=0, default_button=0)

        def answer(dialog, result):
            try:
                accepted = dialog.choose_finish(result) == 1
            except GLib.Error:
                return
            if accepted:
                callback()

        message.choose(self, None, answer)

    def confirm_remove(self, _widget):
        row = self.library.get_selected_row()
        if row is None:
            return
        item = row.item
        prefs = core.load()
        affected = core.wallpaper_removal_effects(prefs, item['id'])
        detail = 'La copie importée sera placée dans la corbeille de l’Atelier.'
        if affected:
            modes = ' et '.join(core.MODE_LABELS[mode] for mode in affected)
            detail += f' Le fond par défaut reprendra sa place pour le {modes}.'

        def remove():
            def finish(trashed):
                self.rebuild_library()
                self.report('Fond déplacé dans la corbeille.' if trashed else 'Entrée retirée de la bibliothèque.')

            self.perform('Suppression…', lambda: core.remove_wallpaper(item['id']), finish)

        self.confirm(f'Supprimer {item["name"]} ?', detail, 'Mettre à la corbeille', remove)

    def show_trash(self, _widget=None):
        items = core.load().get('trash', [])
        dialog = Gtk.Dialog(title='Corbeille de l’Atelier', transient_for=self, modal=True, default_width=565)
        dialog.add_button('Fermer', Gtk.ResponseType.CLOSE)
        contents = column(8)
        contents.set_margin_top(12)
        contents.set_margin_bottom(12)
        contents.set_margin_start(12)
        contents.set_margin_end(12)
        if not items:
            contents.append(label('La corbeille de l’Atelier est vide.', wrap=True))

        def restore(identifier):
            dialog.destroy()
            self.perform('Restauration…', lambda: core.restore_wallpaper(identifier), self.finish_import)

        def confirm_purge(item):
            dialog.destroy()

            def remove():
                def finish(_result):
                    self.rebuild_library()
                    self.report('Fond supprimé définitivement.')

                self.perform('Suppression définitive…', lambda: core.purge_wallpaper(item['id']), finish)

            self.confirm(f'Supprimer définitivement {item["name"]} ?',
                         'Cette opération libère la place utilisée par la copie dans la corbeille.',
                         'Supprimer définitivement', remove)

        for item in reversed(items):
            row = Gtk.Box(spacing=8)
            row.add_css_class('card')
            title = label(item['name'], wrap=True)
            title.set_hexpand(True)
            row.append(title)
            row.append(button('Restaurer', lambda _, identifier=item['id']: restore(identifier)))
            row.append(button('Supprimer…', lambda _, selected=item: confirm_purge(selected)))
            contents.append(row)
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, max_content_height=440,
                                    propagate_natural_height=True)
        scroll.set_child(contents)
        dialog.get_content_area().append(scroll)
        dialog.connect('response', lambda widget, _: widget.destroy())
        dialog.present()

    def reset_bindings(self, _widget):
        def reset():
            with core.wallpaper_lock():
                prefs = core.load()
                for key in ('animated_wallpaper', 'fixed_wallpaper'):
                    prefs.pop(key, None)
                core.save(prefs)

        def finish(_result):
            self.rebuild_library()
            self.report('Les associations d’origine s’appliqueront au prochain changement de mode.')

        self.perform('Réinitialisation…', reset, finish)

    def reset_assets(self, _):
        def clear():
            with core.wallpaper_lock():
                prefs = core.load()
                prefs.pop('engine_assets', None)
                core.save(prefs)
        def done(_):
            self.rebuild_library()
            self.report('Les prochains projets utiliseront les ressources autonomes.')
        self.perform('Réinitialisation des ressources…', clear, done)

    def choose_assets(self, path):
        def store():
            with core.wallpaper_lock():
                prefs = core.load()
                prefs['engine_assets'] = str(path)
                core.save(prefs)

        def finish(_result):
            self.assets.set_text(str(path))
            self.report('Dossier assets enregistré.')

        self.perform('Enregistrement…', store, finish)

    def apply_wallpaper(self, mode=None):
        row = self.library.get_selected_row()
        if row is None:
            return
        item = row.item

        def finish(result):
            chosen, applied, target = result
            self.rebuild_library(item['id'])
            action = 'appliqué' if applied else 'enregistré'
            self.report(f'{chosen["name"]} · {action} pour le {core.MODE_LABELS[target]}.')

        self.perform('Préparation du fond…', lambda: core.choose_wallpaper(item, mode), finish)

    def colors_page(self):
        page = self.page('colors', 'Couleurs', 'Le mode animé charge les couleurs du thème. Relance Fichiers et Firefox pour actualiser les fenêtres déjà ouvertes.')
        page.append(label('Palettes rapides', 'section'))
        page.append(label('Choisis une base, ajuste les couleurs puis clique sur « Appliquer la palette ». « Annuler » recharge les couleurs enregistrées.', 'dim-label', wrap=True))
        presets = Gtk.Box(spacing=8)
        for name, base, accent, opacity in (('Graphite', None, None, 64),
                ('Menthe', '#152622', '#98e6c6', 78), ('Lavande', '#241d30', '#d2b5ff', 76),
                ('Ambre', '#2a2019', '#ffc580', 82), ('Annuler', None, None, None)):
            values = dict(core.COLORS)
            if base:
                values.update(panel=base, menu=base, files=base, firefox=base, accent=accent, dock=accent)
            presets.append(button(name, lambda _, v=values, o=opacity: self.load_palette(v, o)))
        page.append(presets)
        panel = column(8)
        panel.add_css_class('card')
        self.colors = {}
        for key, value in core.color_values(self.prefs).items():
            picker = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(with_alpha=False))
            color = Gdk.RGBA()
            color.parse(value)
            picker.set_rgba(color)
            self.colors[key] = picker
            panel.append(setting_row(COLOR_LABELS[key], picker))
        self.opacity = slider(0, 100, self.prefs.get('menu_opacity', 64), ' %')
        panel.append(setting_row('Opacité des menus', self.opacity))
        page.append(panel)

        page.append(button('Appliquer la palette', self.save_palette, True))
        dock = desktop.settings_if_available(core.SCHEMA_DOCK)
        dock_panel = column(8)
        dock_panel.add_css_class('card')
        dock_panel.append(label('Dock', 'app-title'))
        current_opacity = round(dock.get_double('background-opacity') * 100) if dock else 0
        self.dock_opacity = slider(0, 100, current_opacity, ' %')
        self.dock_opacity.set_sensitive(dock is not None)
        dock_panel.append(setting_row('Opacité du dock', self.dock_opacity))
        self.dock_size = slider(16, 96, dock.get_int('dash-max-icon-size') if dock else 42, ' px')
        self.dock_size.set_sensitive(dock is not None)
        dock_panel.append(setting_row('Taille des icônes', self.dock_size))
        dock_presets = Gtk.Box(spacing=8, sensitive=dock is not None)
        for name, opacity, size in (('Invisible', 0, 42), ('Compact', 72, 32), ('Opaque', 100, 48)):
            def select(_, opacity=opacity, size=size):
                self.dock_opacity.set_value(opacity)
                self.dock_size.set_value(size)
            dock_presets.append(button(name, select))
        dock_panel.append(dock_presets)
        page.append(dock_panel)
        apply_dock = button('Appliquer le dock', self.save_dock)
        apply_dock.set_sensitive(dock is not None)
        page.append(apply_dock)

    def load_palette(self, values, opacity):
        if opacity is None:
            values = core.color_values(self.prefs)
            opacity = self.prefs.get('menu_opacity', 64)
        for key, picker in self.colors.items():
            color = Gdk.RGBA()
            color.parse(values[key])
            picker.set_rgba(color)
        self.opacity.set_value(opacity)
        self.report('Palette chargée dans l’éditeur. Clique sur « Appliquer la palette » pour enregistrer.')

    def save_palette(self, _button):
        colors = {}
        for key, picker in self.colors.items():
            value = picker.get_rgba()
            colors[key] = '#{:02x}{:02x}{:02x}'.format(
                *(round(component * 255) for component in (value.red, value.green, value.blue)))
        opacity = round(self.opacity.get_value())

        def apply():
            with core.wallpaper_lock():
                prefs = core.load()
                prefs.update(colors=colors, menu_opacity=opacity)
                core.apply_palette(prefs)
                core.save(prefs)

        self.perform('Application de la palette…', apply, lambda _: self.report(
            'Palette enregistrée. Relance les applications ouvertes pour y voir les nouvelles couleurs.'))

    def save_dock(self, _button):
        opacity = round(self.dock_opacity.get_value())
        size = round(self.dock_size.get_value())

        def apply():
            with core.wallpaper_lock():
                prefs = core.load()
                if core.current_mode() == 'anime':
                    prefs['dock_opacity'] = opacity
                core.apply_dock(opacity, size)
                core.save(prefs)

        self.perform('Mise à jour du dock…', apply, lambda _: self.report('Les réglages du dock sont appliqués.'))

    def firefox_page(self):
        page = self.page('firefox', 'Firefox', 'Choisis un préréglage ou règle toi-même la couleur et l’opacité des barres et menus. Ferme complètement Firefox puis rouvre-le après application.')
        self.firefox_preset = Gtk.DropDown.new_from_strings([p[0] for p in desktop.FIREFOX_PRESETS.values()])
        self.firefox_color = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(with_alpha=False))
        self.firefox_opacity = slider(0, 100, 100, ' %')
        panel = column(8)
        panel.add_css_class('card')
        panel.append(setting_row('Préréglage', self.firefox_preset))
        panel.append(setting_row('Couleur des barres et menus', self.firefox_color))
        panel.append(setting_row('Opacité des barres et menus', self.firefox_opacity))
        page.append(panel)

        def load_preset(*_):
            preset = list(desktop.FIREFOX_PRESETS)[self.firefox_preset.get_selected()]
            _, color, opacity = desktop.FIREFOX_PRESETS[preset]
            self.set_firefox_controls(preset, color, opacity)

        self.firefox_preset.connect('notify::selected', load_preset)
        self.refresh_firefox_settings()
        page.append(button('Appliquer pour le mode actif', self.save_firefox, True))
        page.append(label('Image de la page d’accueil', 'section'))
        page.append(button('Choisir une image…', lambda _: self.choose_image_for('firefox')))
        page.append(button('Réparer les styles Firefox…', self.repair_browser))

    def set_firefox_controls(self, preset, color, opacity):
        value = Gdk.RGBA()
        value.parse(color)
        self.firefox_color.set_rgba(value)
        self.firefox_color.set_sensitive(preset != 'native')
        self.firefox_opacity.set_value(opacity)
        self.firefox_opacity.set_sensitive(preset != 'native')

    def refresh_firefox_settings(self):
        preset = 'glass' if desktop.firefox_theme_active() else 'native'
        style = self.prefs.get('firefox_styles', {}).get(core.current_mode(), {})
        preset = style.get('preset', preset)
        self.firefox_preset.set_selected(list(desktop.FIREFOX_PRESETS).index(preset))
        _, color, opacity = desktop.FIREFOX_PRESETS[preset]
        self.set_firefox_controls(preset, style.get('color', color), style.get('opacity', opacity))

    def save_firefox(self, _):
        color = self.firefox_color.get_rgba()
        style = {
            'preset': list(desktop.FIREFOX_PRESETS)[self.firefox_preset.get_selected()],
            'color': '#{:02x}{:02x}{:02x}'.format(*(round(c * 255) for c in (color.red, color.green, color.blue))),
            'opacity': round(self.firefox_opacity.get_value()),
        }

        def apply():
            with core.wallpaper_lock():
                prefs = core.load()
                desktop.apply_firefox_style(style, require_profiles=True)
                prefs.setdefault('firefox_styles', {})[core.current_mode()] = style
                core.save(prefs)

        self.perform('Application de l’apparence Firefox…', apply,
                     lambda _: self.report('Style mémorisé pour ce mode. Ferme puis rouvre Firefox.'))

    def animations_page(self):
        page = self.page('animations', 'Animations', 'Le mode animé mémorise tes effets. En mode sérieux, les changements restent temporaires. Une durée plus courte accélère la transition.')
        panel = column(10)
        panel.add_css_class('card')
        interface = Gio.Settings.new('org.gnome.desktop.interface')
        self.global_motion = Gtk.Switch(active=interface.get_boolean('enable-animations'), valign=Gtk.Align.CENTER)
        panel.append(setting_row('Animations de la session', self.global_motion))
        self.effect = Gtk.DropDown(model=Gtk.StringList.new(list(core.EFFECTS.values())))
        self.effect.set_selected(list(core.EFFECTS).index(self.prefs['effect']) if self.prefs.get('effect') in core.EFFECTS else 0)
        panel.append(setting_row('Effet des fenêtres', self.effect))
        self.duration = slider(100, 750, self.prefs.get('duration', 210), ' ms')
        self.duration.set_sensitive(self.effect.get_selected() != 0)
        self.effect.connect('notify::selected', lambda *_: self.duration.set_sensitive(self.effect.get_selected() != 0))
        panel.append(setting_row('Durée de l’effet', self.duration))
        self.dock_hover = Gtk.Switch(active=core.FLOURISH in core.active_extensions(), valign=Gtk.Align.CENTER)
        panel.append(setting_row('Zoom au survol du dock', self.dock_hover))
        page.append(panel)
        presets = Gtk.Box(spacing=8)
        for name, effect, duration, enabled in (('Calme', 'native', 210, False),
                ('GNOME', 'native', 210, True), ('Fondu doux', 'focus', 280, True)):
            def select(_, effect=effect, duration=duration, enabled=enabled):
                self.effect.set_selected(list(core.EFFECTS).index(effect))
                self.duration.set_value(duration)
                self.global_motion.set_active(enabled)
                self.dock_hover.set_active(False)
            presets.append(button(name, select))
        page.append(presets)
        page.append(button('Appliquer les animations', self.save_animations, True))

    def save_animations(self, _button):
        effect = list(core.EFFECTS)[self.effect.get_selected()]
        duration = round(self.duration.get_value())
        enabled, hover = self.global_motion.get_active(), self.dock_hover.get_active()

        def apply():
            with core.wallpaper_lock():
                prefs = core.load()
                prefs.update(effect=effect, duration=duration, motion=enabled, dock_hover=hover)
                core.apply_motion(prefs)
                if core.current_mode() == 'anime':
                    core.save(prefs)

        self.perform('Application des animations…', apply, lambda _: self.report(
            'Animations enregistrées.' if core.current_mode() == 'anime' else 'Animations temporaires pour cette session sérieuse.'))

    def terminal_page(self):
        page = self.page('cursor', 'Curseurs', 'Applique un thème complet ou compose ton propre jeu de curseurs. Le mode sérieux rétablit le curseur Ubuntu à son activation.')
        self.cursor_themes = core.cursor_themes()
        interface = Gio.Settings.new('org.gnome.desktop.interface')
        theme = interface.get_string('cursor-theme')
        cursor = column(8)
        cursor.add_css_class('card')
        cursor.append(label('Packs installés', 'section'))
        selection = Gtk.Box(spacing=14, vexpand=True)
        self.cursor = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.cursor.add_css_class('boxed-list')
        pack_scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER,
                                         min_content_width=410, min_content_height=280,
                                         max_content_height=360, propagate_natural_height=False,
                                         vexpand=True)
        pack_scroll.set_child(self.cursor)
        selection.append(pack_scroll)
        preview = column(8)
        preview.add_css_class('cursor-preview')
        preview.set_size_request(220, -1)
        preview.set_valign(Gtk.Align.FILL)
        preview.append(label('Aperçu du pointeur', 'section'))
        self.cursor_preview = Gtk.Picture(content_fit=Gtk.ContentFit.CONTAIN, can_shrink=True,
                                           vexpand=True, hexpand=True)
        self.cursor_preview.set_size_request(176, 176)
        preview.append(self.cursor_preview)
        self.cursor_preview_caption = label('Sélectionne un pack.', 'dim-label', wrap=True)
        self.cursor_preview_caption.set_justify(Gtk.Justification.CENTER)
        preview.append(self.cursor_preview_caption)
        selection.append(preview)
        cursor.append(selection)
        self.cursor.connect('row-selected', self.on_cursor_pack_selected)
        self.refresh_cursor_packs(theme)
        self.cursor_size = slider(16, 64, interface.get_int('cursor-size'), ' px')
        cursor.append(setting_row('Taille du curseur', self.cursor_size))
        page.append(cursor)
        self.apply_pack = button('Appliquer le pack entier', self.save_cursor, True)
        self.apply_pack.set_sensitive(self.cursor.get_selected_row() is not None)
        self.cursor.connect('row-selected', lambda _, row: self.apply_pack.set_sensitive(row is not None))
        page.append(self.apply_pack)
        cursor_imports = Gtk.Box(spacing=8)
        cursor_imports.append(button('Importer un dossier de curseur…', self.choose_cursor_theme))
        cursor_imports.append(button('Importer fichiers ou ZIP…', self.choose_cursor_pack))
        page.append(cursor_imports)
        page.append(label('L’import active le premier thème reconnu. Tu peux aussi assembler chaque forme depuis les thèmes installés.', 'dim-label', wrap=True))
        custom = Gtk.Expander(label='Personnaliser chaque forme')
        custom.add_css_class('card')
        forms = column(10)
        forms.set_margin_top(12)
        forms.append(label('Choisis un pack pour chaque forme, puis applique ton mélange.', 'dim-label', wrap=True))
        self.cursor_role_rows = {}
        self.build_cursor_role_rows(forms)
        forms.append(button('Appliquer les formes sélectionnées', self.save_cursor_mix, True))
        custom.set_child(forms)
        page.append(custom)
        page = self.page('terminal', 'Kitty', 'En mode animé, Ctrl + Alt + T ouvre Kitty si son lanceur est installé. Ces réglages concernent uniquement Kitty.')
        page.append(label('Contraste et lisibilité', 'section'))
        settings = core.kitty_values()
        kitty = column(8)
        kitty.add_css_class('card')
        self.kitty_font = Gtk.SpinButton.new_with_range(8, 28, .5)
        self.kitty_font.set_digits(1)
        self.kitty_font.set_value(float(settings['font_size']))
        kitty.append(setting_row('Taille du texte de Kitty', self.kitty_font))
        self.kitty_tint = slider(0, 100, round(float(settings['background_tint']) * 100), ' %')
        kitty.append(setting_row('Assombrissement de l’image Kitty', self.kitty_tint))
        self.kitty_colors = {}
        for key, name in (('foreground', 'Texte'), ('cursor', 'Curseur de saisie'), ('active_tab_background', 'Onglet actif')):
            picker = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(with_alpha=False))
            color = Gdk.RGBA()
            color.parse(settings[key])
            picker.set_rgba(color)
            self.kitty_colors[key] = picker
            kitty.append(setting_row(name, picker))
        page.append(kitty)
        presets = Gtk.Box(spacing=8)
        for name, font, tint, colors in (
                ('Madoka', 13.5, 85, ('#faf0ff', '#ff9fce', '#f3a5d0')),
                ('Contraste élevé', 15, 97, ('#ffffff', '#ffffff', '#27507d')),
                ('Menthe', 14, 90, ('#e1fff2', '#8ee8c1', '#326854'))):
            def select(_, font=font, tint=tint, colors=colors):
                self.kitty_font.set_value(font)
                self.kitty_tint.set_value(tint)
                for picker, value in zip(self.kitty_colors.values(), colors):
                    color = Gdk.RGBA()
                    color.parse(value)
                    picker.set_rgba(color)
            presets.append(button(name, select))
        page.append(presets)
        page.append(button('Appliquer à Kitty', self.save_kitty, True))
        page.append(button('Choisir l’image de Kitty…', lambda _: self.choose_image_for('kitty')))
        kitty_folder = core.HOME / '.config/kitty'
        self.kitty_enable_animation = Gtk.Switch(
            active=(kitty_folder / 'kyubey-blink.gif').is_file() and not (kitty_folder / 'kyubey-animation-off').exists(),
            valign=Gtk.Align.CENTER, sensitive=(kitty_folder / 'kyubey-blink.gif').is_file())
        self.kitty_animation_handler = self.kitty_enable_animation.connect('notify::active', self.toggle_kitty_animation)
        page.append(setting_row('Animation Kyubey dans les nouveaux onglets', self.kitty_enable_animation))

    def refresh_cursor_packs(self, preferred=None):
        self.cursor_themes = core.cursor_themes()
        while row := self.cursor.get_row_at_index(0):
            self.cursor.remove(row)
        for theme in self.cursor_themes:
            name = label(theme)
            name.set_hexpand(True)
            row = Gtk.Box(spacing=8)
            row.add_css_class('cursor-pack-row')
            row.append(Gtk.Image.new_from_icon_name('input-mouse-symbolic'))
            row.append(name)
            self.cursor.append(row)
        index = self.cursor_themes.index(preferred) if preferred in self.cursor_themes else 0
        self.cursor.select_row(self.cursor.get_row_at_index(index))

    def on_cursor_pack_selected(self, _listbox, row):
        if row is None:
            self.cursor_preview.set_paintable(None)
            self.cursor_preview_caption.set_text('Sélectionne un pack.')
            return
        theme = self.cursor_themes[row.get_index()]
        roots = (core.HOME / '.local/share/icons', core.HOME / '.icons', Path('/usr/share/icons'))
        folder = next((root / theme / 'cursors' for root in roots
                       if (root / theme / 'cursors').is_dir()), None)
        cursor = next((folder / alias for alias in
                       ('left_ptr', 'default', 'arrow', 'top_left_arrow', 'right_ptr')
                       if folder and (folder / alias).is_file()), None)
        try:
            rendered = png_for_cursor(cursor) if cursor else None
            texture = Gdk.Texture.new_from_bytes(GLib.Bytes.new(rendered)) if rendered else None
            self.cursor_preview.set_paintable(texture)
            if texture:
                shapes = sum(1 for item in folder.iterdir() if item.is_file() and not item.is_symlink())
                self.cursor_preview_caption.set_text(
                    f'{theme} · {shapes} formes · {texture.get_width()} × {texture.get_height()} px')
            else:
                self.cursor_preview_caption.set_text(f'{theme} · aucun aperçu de pointeur lisible')
        except (OSError, ValueError, struct.error, GLib.Error):
            self.cursor_preview.set_paintable(None)
            self.cursor_preview_caption.set_text(f'{theme} · aperçu indisponible')

    def select_cursor_theme_roles(self, theme):
        sources = cursor_role_sources(theme)
        for role, (dropdown, candidates) in self.cursor_role_rows.items():
            selection = sources.get(role)
            pair = (selection['theme'], selection['cursor']) if selection else None
            index = candidates.index(pair) if pair in candidates else 0
            dropdown.set_selected(index if candidates else 0)

    def choose_cursor_theme(self, _widget):
        self.choose('Choisir un dossier de thème XCursor', Gtk.FileChooserAction.SELECT_FOLDER,
                    lambda path: self.import_and_apply_cursors([path]))

    def choose_cursor_pack(self, _widget):
        self.choose('Choisir des curseurs Windows ou Linux, ou un ZIP', Gtk.FileChooserAction.OPEN,
                    self.import_and_apply_cursors, multiple=True)

    def import_and_apply_cursors(self, paths):
        size = round(self.cursor_size.get_value())

        def apply():
            with core.wallpaper_lock():
                themes = desktop.import_cursor_files(paths)
                self.apply_cursor_theme(themes[0], size)
                return themes

        def finish(themes):
            self.refresh_cursor_packs(themes[0])
            self.refresh_cursor_role_rows()
            self.select_cursor_theme_roles(themes[0])
            extra = f' · {len(themes) - 1} autre(s) thème(s) disponible(s)' if len(themes) > 1 else ''
            self.report(f'{themes[0]} importé et appliqué{extra}.')

        self.perform('Import et application du curseur…', apply, finish)

    def build_cursor_role_rows(self, page):
        panel = column(8)
        panel.add_css_class('card')
        initial = core.load().get('cursor_role_sources', {})
        self.cursor_role_rows.clear()
        for role, (title, _aliases) in core.CURSOR_ROLES.items():
            candidates = core.cursor_role_candidates(role)
            names = [f'{theme} · {alias}' for theme, alias in candidates] or ['Aucun curseur compatible']
            dropdown = Gtk.DropDown.new_from_strings(names)
            preferred = initial.get(role, {})
            selected = next((index for index, value in enumerate(candidates)
                             if value == (preferred.get('theme'), preferred.get('cursor'))), None)
            if selected is None:
                active = Gio.Settings.new('org.gnome.desktop.interface').get_string('cursor-theme')
                selected = next((index for index, value in enumerate(candidates) if value[0] == active), 0)
            dropdown.set_selected(selected if candidates else 0)
            dropdown.set_sensitive(bool(candidates))
            panel.append(setting_row(title, dropdown))
            self.cursor_role_rows[role] = (dropdown, candidates)
        page.append(panel)

    def refresh_cursor_role_rows(self):
        for role, (dropdown, old_candidates) in self.cursor_role_rows.items():
            candidates = core.cursor_role_candidates(role)
            previous = old_candidates[dropdown.get_selected()] if old_candidates and dropdown.get_selected() < len(old_candidates) else None
            names = [f'{theme} · {alias}' for theme, alias in candidates] or ['Aucun curseur compatible']
            dropdown.set_model(Gtk.StringList.new(names))
            dropdown.set_sensitive(bool(candidates))
            dropdown.set_selected(candidates.index(previous) if previous in candidates else 0)
            self.cursor_role_rows[role] = (dropdown, candidates)

    def save_cursor_mix(self, _widget):
        selections = {}
        for role, (dropdown, candidates) in self.cursor_role_rows.items():
            index = dropdown.get_selected()
            if not candidates or index >= len(candidates):
                self.report('Importe un thème qui fournit cette forme de curseur avant de continuer.')
                return
            theme, cursor = candidates[index]
            selections[role] = {'theme': theme, 'cursor': cursor}
        size = round(self.cursor_size.get_value())

        def apply():
            theme = core.create_cursor_mix(selections)
            core.apply_cursor(theme, size)
            return theme

        def finish(theme):
            self.refresh_cursor_packs(theme)
            self.report(f'Curseurs assemblés et appliqués · {theme}.')
        self.perform('Assemblage des curseurs…', apply, finish)

    def toggle_kitty_animation(self, switch, _property):
        enabled = switch.get_active()
        flag = core.HOME / '.config/kitty/kyubey-animation-off'

        def apply():
            if enabled:
                flag.unlink(missing_ok=True)
            else:
                core.atomic_text(flag, '')

        self.perform('Réglage de l’accueil Kitty…', apply,
                     lambda _: self.report('L’accueil sera actualisé dans le prochain onglet Kitty.'))

    def save_cursor(self, _widget):
        row = self.cursor.get_selected_row()
        if row is None:
            return
        theme = self.cursor_themes[row.get_index()]
        size = round(self.cursor_size.get_value())
        def finish(_):
            self.refresh_cursor_packs(theme)
            self.refresh_cursor_role_rows()
            self.select_cursor_theme_roles(theme)
            self.report(f'Pack {theme} appliqué. Les formes sont synchronisées avec ce pack.')
        self.perform('Mise à jour du curseur…', lambda: self.apply_cursor_theme(theme, size), finish)

    @staticmethod
    def apply_cursor_theme(theme, size):
        with core.wallpaper_lock():
            core.apply_cursor(theme, size)
            prefs = core.load()
            prefs['cursor_role_sources'] = cursor_role_sources(theme)
            if core.current_mode() == 'anime':
                prefs['cursor_mix_theme'] = theme
            core.save(prefs)

    def save_kitty(self, _widget):
        settings = {
            'font_size': str(self.kitty_font.get_value()),
            'background_tint': f'{self.kitty_tint.get_value() / 100:.2f}',
        }
        for key, picker in self.kitty_colors.items():
            color = picker.get_rgba()
            settings[key] = '#{:02x}{:02x}{:02x}'.format(
                *(round(value * 255) for value in (color.red, color.green, color.blue)))
        self.perform('Mise à jour de Kitty…', lambda: core.apply_kitty(settings),
                     lambda _: self.report('Réglages Kitty enregistrés et envoyés aux fenêtres ouvertes.'))

    def open_library(self, mode=None):
        self.library_query.set_text('')
        self.only_favorites.set_active(False)
        self.filter.set_selected(0)
        self.rebuild_library(self.prefs.get(core.MODE_WALLPAPERS.get(mode)))
        self.stack.set_visible_child_name('wallpaper')
        if row := self.library.get_selected_row():
            row.grab_focus()

    def modes_page(self):
        page = self.page('modes', 'Accueil', 'Choisis ton environnement. Les raccourcis du Bureau utilisent les mêmes réglages que ces boutons.')
        page.append(label('Mes modes', 'section'))
        cards = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True,
                            min_children_per_line=1, max_children_per_line=2,
                            row_spacing=10, column_spacing=10)
        self.tiles = {}
        for key, detail in (
                ('serieux', 'Fond fixe, thème Ubuntu, curseur standard et terminal système.'),
                ('anime', 'Fond personnalisé, effets, curseurs et thème enregistrés. Kitty si disponible.')):
            card = column(10)
            card.add_css_class('card')
            card.add_css_class('mode')
            title = label('', 'section')
            header = Gtk.Box(spacing=9)
            icon = Gtk.Image.new_from_icon_name('computer-symbolic' if key == 'serieux' else 'media-playback-start-symbolic')
            icon.add_css_class('mode-icon')
            header.append(icon)
            header.append(title)
            card.append(header)
            info = label(detail, 'dim-label', wrap=True)
            info.set_vexpand(True)
            card.append(info)
            card.append(label('Fond associé', 'dim-label'))
            caption = label('', 'app-title')
            caption.set_ellipsize(Pango.EllipsizeMode.END)
            card.append(caption)
            actions = Gtk.Box(spacing=8)
            control = button('Activer', lambda _, k=key: self.switch_mode(k, core.MODE_LABELS[k].capitalize()), True)
            actions.append(control)
            actions.append(button('Choisir le fond', lambda _, k=key: self.open_library(k)))
            card.append(actions)
            cards.append(card)
            self.tiles[key] = card, title, caption, control
        page.append(cards)
        page.append(label('Après une bascule, ferme puis rouvre Firefox et Fichiers pour actualiser les fenêtres déjà ouvertes.', 'dim-label', wrap=True))
        page.append(label('Ma bibliothèque', 'section'))
        self.stats = label('', 'dim-label')
        page.append(self.stats)
        tools = Gtk.Box(spacing=8)
        tools.append(button('Importer…', lambda _: self.import_files_dialog()))
        tools.append(button('Voir les favoris', self.open_favorites))
        tools.append(button('Favori suivant', self.advance_favorite))
        tools.append(button('Corbeille', self.show_trash))
        page.append(tools)
        page.append(label('Accès rapide', 'section'))
        self.image_toggle = button('Afficher ou masquer', lambda _: self.switch_mode('image-firefox', 'Image Firefox'))
        page.append(setting_row('Image d’accueil de Firefox · mode animé', self.image_toggle))
        page.append(setting_row('Lanceurs du Bureau', button('Gérer les raccourcis', lambda _: self.stack.set_visible_child_name('shortcuts'))))
        page.append(label('Ctrl + H  Accueil     Ctrl + F  Rechercher un fond     Ctrl + O  Importer', 'dim-label', wrap=True))

    def open_favorites(self, _):
        self.open_library()
        self.only_favorites.set_active(True)
        if not self.library.get_selected_row():
            self.report('Aucun favori. Désactive le filtre « Favoris », sélectionne un fond et clique sur « Ajouter aux favoris ».')

    def advance_favorite(self, _):
        def finish(result):
            item, _, _ = result
            self.rebuild_library(item['id'])
            self.report('Favori appliqué · ' + item['name'])
        self.perform('Passage au favori suivant…', core.next_favorite, finish)

    def switch_mode(self, mode, name):
        def finish(_result):
            self.rebuild_library()
            self.refresh_desktop_panel()
            self.report('Image Firefox basculée.' if mode == 'image-firefox' else
                        f'{name} appliqué. Ferme puis rouvre Firefox et Fichiers pour actualiser leur thème.')

        self.perform('Changement de mode…', lambda: core.apply_mode(mode), finish)


class AtelierApp(Gtk.Application):
    def __init__(self):
        super().__init__(application_id='local.desktop.AtelierBureau')

    def do_activate(self):
        window = self.get_active_window() or AtelierWindow(self)
        window.present()


if __name__ == '__main__':
    raise SystemExit(AtelierApp().run())
