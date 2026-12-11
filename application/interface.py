import queue
import subprocess
import threading
import zipfile
from pathlib import Path

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
from gi.repository import Gdk, Gio, GLib, Gtk, Pango

import atelier as core
from backup_views import BackupPanel
import desktop_tools as desktop
from desktop_views import DesktopPanels
import sources
from vsthemes_view import VSThemesView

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
        super().__init__(application=app, title='Atelier du bureau', default_width=1020, default_height=690)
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
            .atelier .page { padding: 26px 30px; }
            .atelier .heading { font-size: 24px; font-weight: bold; }
            .atelier .app-title { font-weight: bold; }
            .atelier .card { padding: 14px; border-radius: 12px; background: alpha(currentColor, .06); }
            .atelier .preview { border-radius: 10px; background: #101015; }
            .atelier .library { background: transparent; }
            .atelier .drop-note { padding: 5px 10px; border: 1px dashed alpha(currentColor, .42); border-radius: 6px; }
            .atelier .library row { padding: 9px 10px; border-radius: 6px; }
            .atelier .status { padding: 9px 15px; }
            .atelier .vs-browser { background: #1b1b1e; color: #f2f2f2; border-radius: 12px; }
            .atelier .vs-state { padding: 22px; }

        ''')
        Gtk.StyleContext.add_provider_for_display(self.get_display(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        layout = column(0)
        self.add_css_class('atelier')
        self.content = Gtk.Box()
        self.content.set_vexpand(True)
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, hexpand=True, vexpand=True)
        sidebar = Gtk.StackSidebar(stack=self.stack, width_request=158)
        self.content.append(sidebar)
        self.content.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))
        self.content.append(self.stack)
        layout.append(self.content)
        layout.append(Gtk.Separator())
        self.status = label('Prêt', 'dim-label', wrap=True)
        self.status.add_css_class('status')
        self.status.set_selectable(True)
        layout.append(self.status)
        self.set_child(layout)

        self.wallpaper_page()
        library_link = button('Bibliothèque', lambda _: self.stack.set_visible_child_name('wallpaper'))
        library_link.set_tooltip_text('Accéder à la recherche et aux commandes des fonds')
        titlebar.pack_start(library_link)
        self.online_page()
        self.colors_page()
        self.animations_page()
        self.terminal_page()
        self.modes_page()
        self.desktop_page()
        self.shortcut_page()
        self.backup_page()

    def page(self, key, title, caption, *, scroll=True):
        page = column(14)
        page.add_css_class('page')
        page.append(label(title, 'heading'))
        page.append(label(caption, 'dim-label', wrap=True))
        if scroll:
            view = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
            view.set_child(page)
        else:
            view = page
        self.stack.add_titled(view, key, title)
        return page

    def report(self, text):
        self.status.set_text(text)
        self.status.set_tooltip_text(text)

    def perform(self, progress, action, finished, *, on_error=None):
        self.content.set_sensitive(False)
        self.report(progress)
        self.get_application().hold()

        def complete(result, error):
            self.content.set_sensitive(True)
            self.get_application().release()
            if error is not None:
                message = str(error).strip() or type(error).__name__
                self.report(message)
                if on_error:
                    on_error(message)
            else:
                self.prefs = core.load()
                finished(result)
            return GLib.SOURCE_REMOVE

        def work():
            try:
                result = action()
            except Exception as error:
                GLib.idle_add(complete, None, error)
            else:
                GLib.idle_add(complete, result, None)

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
        page = self.page('wallpaper', 'Fonds d’écran', 'Retrouve tes fonds et choisis ceux de tes deux modes.')
        page.set_spacing(10)
        toolbar = Gtk.Box(spacing=8)
        import_button = button('Importer des fichiers…', lambda _: self.choose(
            'Importer des fonds', Gtk.FileChooserAction.OPEN, self.import_files, multiple=True), True)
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
        shelf.set_size_request(-1, 205)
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

        self.assets = label('', 'dim-label', wrap=True)
        page.append(setting_row('Ressources Wallpaper Engine', button('Choisir le dossier assets…', lambda _: self.choose(
            'Dossier assets de Wallpaper Engine', Gtk.FileChooserAction.SELECT_FOLDER, self.choose_assets))))
        page.append(self.assets)
        resume = Gtk.Switch(active=self.prefs.get('resume_engine', False), valign=Gtk.Align.CENTER)
        resume.connect('notify::active', self.save_resume_engine)
        page.append(setting_row('Relancer Wallpaper Engine à la connexion', resume))
        self.rebuild_library()

    def online_page(self):
        page = self.page('online', 'En ligne', 'Ajoute des fonds à ta bibliothèque pour les appliquer quand tu veux.', scroll=False)
        providers = Gtk.Stack(hhomogeneous=False, vhomogeneous=False, vexpand=True)
        page.append(Gtk.StackSwitcher(stack=providers, halign=Gtk.Align.START))
        page.append(providers)

        wallhaven = column(10)
        providers.add_titled(wallhaven, 'wallhaven', 'Wallhaven')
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

        self.vsthemes = VSThemesView(self)
        providers.add_titled(self.vsthemes, 'vsthemes', 'VSThemes')
        providers.connect('notify::visible-child-name', lambda stack, _: (
            self.vsthemes.begin() if stack.get_visible_child_name() == 'vsthemes' else None))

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
        wallpapers = {item['id']: item['name'] for item in core.all_wallpapers(prefs)}
        animated = wallpapers.get(prefs.get('animated_wallpaper'), wallpapers.get('yoru', 'Yoru Bang interactif'))
        serious = wallpapers.get(prefs.get('fixed_wallpaper'), wallpapers.get('gnome-image', 'Fond fixe GNOME'))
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
        self.preview_caption.set_text(f'{item["name"]} · {core.KINDS[kind]}')
        preview = core.wallpaper_preview(item)
        if preview:
            self.preview.set_filename(str(preview))
        elif kind == 'video' and path.is_file():
            thumbnail = self.thumbnails.get(item['id'])
            if thumbnail:
                self.preview.set_paintable(thumbnail)
            else:
                self.video_thumbnail(path, item['id'])

    def video_thumbnail(self, path, identifier):
        def work():
            try:
                result = subprocess.run(
                    ['ffmpeg', '-v', 'error', '-i', str(path), '-frames:v', '1',
                     '-vf', 'scale=640:-2', '-f', 'image2pipe', '-c:v', 'mjpeg', '-'],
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

            GLib.idle_add(show)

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
            prefs = core.load()
            for key in ('animated_wallpaper', 'fixed_wallpaper'):
                prefs.pop(key, None)
            core.save(prefs)

        def finish(_result):
            self.rebuild_library()
            self.report('Les associations d’origine s’appliqueront au prochain changement de mode.')

        self.perform('Réinitialisation…', reset, finish)

    def choose_assets(self, path):
        def store():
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
        self.dock_opacity = slider(0, 100, self.prefs.get('dock_opacity', current_opacity), ' %')
        self.dock_opacity.set_sensitive(dock is not None)
        dock_panel.append(setting_row('Opacité du dock', self.dock_opacity))
        self.dock_size = slider(16, 96, dock.get_int('dash-max-icon-size') if dock else 42, ' px')
        self.dock_size.set_sensitive(dock is not None)
        dock_panel.append(setting_row('Taille des icônes', self.dock_size))
        page.append(dock_panel)
        apply_dock = button('Appliquer le dock', self.save_dock)
        apply_dock.set_sensitive(dock is not None)
        page.append(apply_dock)

    def save_palette(self, _button):
        colors = {}
        for key, picker in self.colors.items():
            value = picker.get_rgba()
            colors[key] = '#{:02x}{:02x}{:02x}'.format(
                *(round(component * 255) for component in (value.red, value.green, value.blue)))
        opacity = round(self.opacity.get_value())

        def apply():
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
            prefs = core.load()
            prefs['dock_opacity'] = opacity
            core.apply_dock(opacity, size)
            core.save(prefs)

        self.perform('Mise à jour du dock…', apply, lambda _: self.report('Les réglages du dock sont appliqués.'))

    def animations_page(self):
        page = self.page('animations', 'Animations', 'Règle les ouvertures et fermetures de fenêtres, et le zoom des icônes au survol.')
        panel = column(10)
        panel.add_css_class('card')
        interface = Gio.Settings.new('org.gnome.desktop.interface')
        self.global_motion = Gtk.Switch(active=interface.get_boolean('enable-animations'), valign=Gtk.Align.CENTER)
        panel.append(setting_row('Animations de la session', self.global_motion))
        self.effect = Gtk.DropDown(model=Gtk.StringList.new(list(core.EFFECTS.values())))
        self.effect.set_selected(list(core.EFFECTS).index(self.prefs.get('effect', 'native')))
        panel.append(setting_row('Effet des fenêtres', self.effect))
        self.duration = slider(100, 750, self.prefs.get('duration', 210), ' ms')
        self.duration.set_sensitive(self.effect.get_selected() != 0)
        self.effect.connect('notify::selected', lambda *_: self.duration.set_sensitive(self.effect.get_selected() != 0))
        panel.append(setting_row('Durée de l’effet', self.duration))
        self.dock_hover = Gtk.Switch(active=core.FLOURISH in core.active_extensions(), valign=Gtk.Align.CENTER)
        panel.append(setting_row('Zoom au survol du dock', self.dock_hover))
        page.append(panel)
        page.append(button('Appliquer les animations', self.save_animations, True))

    def save_animations(self, _button):
        effect = list(core.EFFECTS)[self.effect.get_selected()]
        duration = round(self.duration.get_value())
        enabled, hover = self.global_motion.get_active(), self.dock_hover.get_active()

        def apply():
            prefs = core.load()
            prefs.update(effect=effect, duration=duration, motion=enabled, dock_hover=hover)
            core.apply_motion(prefs)
            core.save(prefs)

        self.perform('Application des animations…', apply, lambda _: self.report('Réglages d’animation enregistrés.'))

    def terminal_page(self):
        page = self.page('terminal', 'Kitty et curseur', 'Règle la lisibilité de Kitty et choisis le curseur de la session.')
        self.cursor_themes = core.cursor_themes()
        interface = Gio.Settings.new('org.gnome.desktop.interface')
        theme = interface.get_string('cursor-theme')
        cursor = column(8)
        cursor.add_css_class('card')
        self.cursor = Gtk.DropDown(model=Gtk.StringList.new(self.cursor_themes))
        self.cursor.set_selected(self.cursor_themes.index(theme) if theme in self.cursor_themes else 0)
        cursor.append(setting_row('Thème du curseur', self.cursor))
        self.cursor_size = slider(16, 64, interface.get_int('cursor-size'), ' px')
        cursor.append(setting_row('Taille du curseur', self.cursor_size))
        page.append(cursor)
        page.append(button('Appliquer le curseur', self.save_cursor))
        cursor_imports = Gtk.Box(spacing=8)
        cursor_imports.append(button('Importer un dossier de curseur…', self.choose_cursor_theme))
        cursor_imports.append(button('Importer un pack ZIP…', self.choose_cursor_pack))
        page.append(cursor_imports)
        page.append(label('Ou assemble chaque forme depuis les thèmes installés. Importer un pack le rend disponible ici sans activer tout son contenu.', 'dim-label', wrap=True))
        self.cursor_role_rows = {}
        self.build_cursor_role_rows(page)
        page.append(button('Appliquer les formes sélectionnées', self.save_cursor_mix, True))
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
        page.append(button('Appliquer à Kitty', self.save_kitty, True))
        page.append(button('Choisir l’image de Kitty…', lambda _: self.choose_image_for('kitty')))
        kitty_folder = core.HOME / '.config/kitty'
        self.kitty_enable_animation = Gtk.Switch(
            active=(kitty_folder / 'kyubey-blink.gif').is_file() and not (kitty_folder / 'kyubey-animation-off').exists(),
            valign=Gtk.Align.CENTER, sensitive=(kitty_folder / 'kyubey-blink.gif').is_file())
        self.kitty_animation_handler = self.kitty_enable_animation.connect('notify::active', self.toggle_kitty_animation)
        page.append(setting_row('Animation Kyubey dans les nouveaux onglets', self.kitty_enable_animation))

    def choose_cursor_theme(self, _widget):
        def finish(theme):
            self.cursor_themes = core.cursor_themes()
            self.cursor.set_model(Gtk.StringList.new(self.cursor_themes))
            self.refresh_cursor_role_rows()
            self.report(f'Thème {theme} importé. Il est disponible dans les sélecteurs par forme.')

        self.choose('Choisir un dossier de thème XCursor', Gtk.FileChooserAction.SELECT_FOLDER,
                    lambda path: self.perform('Import du thème…', lambda: desktop.import_cursor_theme(path), finish))

    def choose_cursor_pack(self, _widget):
        def finish(theme):
            self.cursor_themes = core.cursor_themes()
            self.cursor.set_model(Gtk.StringList.new(self.cursor_themes))
            self.refresh_cursor_role_rows()
            self.report(f'Pack importé · {theme}. Il n’a pas été activé.')

        self.choose('Choisir un pack ZIP de curseurs', Gtk.FileChooserAction.OPEN,
                    lambda path: self.perform('Import du pack…', lambda: desktop.import_cursor_pack(path), finish),
                    suffixes={'.zip'})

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

        self.perform('Assemblage des curseurs…', apply,
                     lambda theme: self.report(f'Curseurs assemblés et appliqués · {theme}.'))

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
        theme = self.cursor_themes[self.cursor.get_selected()]
        size = round(self.cursor_size.get_value())
        self.perform('Mise à jour du curseur…', lambda: core.apply_cursor(theme, size),
                     lambda _: self.report('Curseur appliqué. Certains logiciels le lisent à leur prochain lancement.'))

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

    def modes_page(self):
        page = self.page('modes', 'Modes', 'Les boutons utilisent les mêmes réglages que tes raccourcis du Bureau.')
        options = (
            ('Mode sérieux', 'Terminal Ubuntu, curseur Yaru et fond fixe.', 'serieux'),
            ('Mode animé', 'Kitty, curseur Madoka, thème fumé, fond et animations enregistrés.', 'anime'),
            ('Image Firefox', 'Afficher ou masquer l’image de la page d’accueil. Firefox peut demander une relance.', 'image-firefox'),
        )
        for name, description, mode in options:
            tile = column(7)
            tile.add_css_class('card')
            tile.append(label(description, 'dim-label', wrap=True))
            action = button(name, lambda _, code=mode, title=name: self.switch_mode(code, title), mode == 'anime')
            action.set_halign(Gtk.Align.START)
            tile.append(action)
            page.append(tile)

    def switch_mode(self, mode, name):
        def finish(_result):
            if mode != 'image-firefox':
                self.global_motion.set_active(Gio.Settings.new('org.gnome.desktop.interface').get_boolean('enable-animations'))
                self.dock_hover.set_active(core.FLOURISH in core.active_extensions())
                dock = desktop.settings_if_available(core.SCHEMA_DOCK)
                if dock:
                    self.dock_opacity.set_value(dock.get_double('background-opacity') * 100)
                theme = Gio.Settings.new('org.gnome.desktop.interface').get_string('cursor-theme')
                if theme in self.cursor_themes:
                    self.cursor.set_selected(self.cursor_themes.index(theme))
            self.refresh_wallpaper_status()
            self.refresh_desktop_panel()
            self.report('Image Firefox basculée.' if mode == 'image-firefox' else f'{name} appliqué.')

        self.perform('Changement de mode…', lambda: core.apply_mode(mode), finish)


class AtelierApp(Gtk.Application):
    def __init__(self):
        super().__init__(application_id='local.desktop.AtelierBureau')

    def do_activate(self):
        window = self.get_active_window() or AtelierWindow(self)
        window.present()


if __name__ == '__main__':
    raise SystemExit(AtelierApp().run())
