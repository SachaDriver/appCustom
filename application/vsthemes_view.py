import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import unquote, urlsplit

import gi
from gi.repository import Gdk, Gio, GLib, Gtk

import atelier as core
import sources


class VSThemesView(Gtk.Box):
    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8, vexpand=True)
        self.window = window
        self.view = None
        self.attempted = False
        self.web_available = None
        self.native_history = []
        self.native_position = -1
        self.load_error = False
        self.download = None
        self.download_error = None
        self.scratch = None
        self.ready_file = None

        bar = Gtk.Box(spacing=6)
        self.back = self.button('Précédent', self.go_back, icon='go-previous-symbolic')
        self.forward = self.button('Suivant', self.go_forward, icon='go-next-symbolic')
        self.back.set_sensitive(False)
        self.forward.set_sensitive(False)
        self.address = Gtk.Entry(text=sources.VSTHEMES_CATALOG, hexpand=True, placeholder_text='https://vsthemes.org/…')
        self.address.connect('activate', self.open_address)
        bar.append(self.back)
        bar.append(self.forward)
        bar.append(self.button('Recharger', self.reload, icon='view-refresh-symbolic'))
        bar.append(self.address)
        bar.append(self.button('Aller', self.open_address))
        import_link = self.button('Importer le lien', self.import_address)
        import_link.add_css_class('suggested-action')
        bar.append(import_link)
        self.append(bar)

        self.body = Gtk.Stack(vexpand=True, hhomogeneous=False, vhomogeneous=False)
        self.body.add_css_class('vs-browser')
        self.web_box = Gtk.Box(vexpand=True)
        self.body.add_named(self.web_box, 'content')
        self.state = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        self.body.add_named(self.state, 'state')
        self.body.set_visible_child_name('state')
        self.append(self.body)
        self.status = Gtk.Label(xalign=0, wrap=True, selectable=True)
        self.status.add_css_class('dim-label')
        self.append(self.status)

        actions = Gtk.Box(spacing=6)
        self.import_button = self.button('Ajouter à la bibliothèque', self.import_download)
        self.import_button.add_css_class('suggested-action')
        self.import_button.set_sensitive(False)
        self.clear_button = self.button('Annuler le téléchargement', self.clear_download)
        self.clear_button.set_visible(False)
        actions.append(self.import_button)
        actions.append(self.clear_button)
        actions.append(self.button('Importer un fichier…', self.import_local))
        actions.append(self.button('Ouvrir dans le navigateur', self.open_external))
        self.append(actions)
        self.window.connect('close-request', self.on_close)

    @staticmethod
    def button(text, callback, *, icon=None):
        widget = Gtk.Button.new_from_icon_name(icon) if icon else Gtk.Button(label=text)
        widget.set_tooltip_text(text)
        widget.connect('clicked', callback)
        return widget

    def begin(self):
        if not self.attempted:
            self.attempted = True
            self.show_state('VSThemes', 'Colle le lien d’une fiche ou d’un fichier, puis clique sur Importer le lien.',
                            show_projects=True)

    def create_view(self):
        gi.require_version('WebKit', '6.0')
        from gi.repository import WebKit

        self.webkit = WebKit
        self.session = WebKit.NetworkSession.new_ephemeral()
        self.session.connect('download-started', self.download_started)
        self.view = WebKit.WebView(network_session=self.session, hexpand=True, vexpand=True)
        self.view.connect('load-changed', self.load_changed)
        self.view.connect('load-failed', self.load_failed)
        self.view.connect('decide-policy', self.decide_policy)
        self.view.connect('web-process-terminated', self.process_terminated)
        self.web_box.append(self.view)

    @staticmethod
    def probe_webkit():
        # A failed sandbox launch can abort the process, so probe on a local page in a child.
        probe = '''
import resource
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("WebKit", "6.0")
from gi.repository import GLib, Gtk, WebKit
Gtk.init()
loop = GLib.MainLoop()
view = WebKit.WebView(network_session=WebKit.NetworkSession.new_ephemeral())
success = False
def finished(view, event):
    global success
    if event == WebKit.LoadEvent.FINISHED:
        success = True
        loop.quit()
view.connect("load-changed", finished)
view.load_html("<!doctype html><title>Atelier</title>", None)
GLib.timeout_add_seconds(5, lambda: loop.quit() or GLib.SOURCE_REMOVE)
loop.run()
raise SystemExit(0 if success else 1)
'''
        try:
            return subprocess.run([sys.executable, '-c', probe], stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, timeout=7).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    def show_state(self, title, description, *, failed=False, show_projects=False):
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, hexpand=True)
        content.add_css_class('vs-state')
        heading = Gtk.Label(label=title, xalign=0, wrap=True)
        heading.add_css_class('heading')
        content.append(heading)
        note = Gtk.Label(label=description, xalign=0, wrap=True)
        note.add_css_class('dim-label')
        content.append(note)
        if failed or show_projects:
            actions = Gtk.Box(spacing=8)
            retry = self.button('Réessayer' if failed else 'Voir le catalogue', self.reload)
            retry.add_css_class('suggested-action')
            actions.append(retry)
            actions.append(self.button('Ouvrir VSThemes', self.open_external))
            content.append(actions)
            downloads = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD)
            try:
                projects = sources.saved_vs_projects(downloads)[:6]
            except OSError:
                projects = []
            if projects:
                local = Gtk.Label(label='Fonds VSThemes déjà téléchargés', xalign=0, wrap=True)
                local.add_css_class('app-title')
                content.append(local)
                for _, _, name, path in projects:
                    row = Gtk.Box(spacing=8)
                    row.add_css_class('card')
                    text = Gtk.Label(label=name, xalign=0, wrap=True, hexpand=True)
                    row.append(text)
                    row.append(self.button('Importer', lambda _, local_file=path: self.window.import_file(local_file)))
                    content.append(row)
        self.state.set_child(content)
        self.body.set_visible_child_name('state')

    def import_address(self, *_):
        try:
            url = sources.vsthemes_link(self.address.get_text())
        except ValueError as error:
            self.status.set_text(str(error))
            return
        downloads = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD)

        def resolve():
            if item := sources.existing_vsthemes_import(url):
                return item, (), False
            try:
                choices = sources.vsthemes_download_choices(url)
                if len(choices) == 1:
                    return sources.import_vsthemes(choices[0][0], page_url=url), (), False
                return None, choices, False
            except (OSError, RuntimeError, ValueError):
                if not sources.vsthemes_file_link(url):
                    local = sources.matching_vs_project(url, downloads)
                    if local:
                        return core.import_wallpaper(local, source_url=sources.vsthemes_source_url(url)), (), True
                raise

        def finish(result):
            item, choices, local = result
            if item:
                self.window.finish_import(item)
                if local:
                    self.window.report(f'{item["name"]} a été importé depuis tes téléchargements.')
            else:
                self.choose_download(url, choices)

        self.window.perform('Recherche du fichier VSThemes…', resolve, finish,
                            on_error=self.status.set_text)

    def choose_download(self, page, choices):
        dialog = Gtk.Dialog(title='Choisir le fichier VSThemes', transient_for=self.window, modal=True)
        dialog.add_button('Annuler', Gtk.ResponseType.CANCEL)
        container = dialog.get_content_area()
        for target, caption in choices[:12]:
            filename = Path(unquote(urlsplit(target).path)).name
            name = caption if not filename else f'{caption} · {filename}'
            container.append(self.button(name, lambda _, url=target: select(url)))

        def select(url):
            dialog.destroy()
            self.window.perform('Téléchargement VSThemes…',
                                lambda: sources.import_vsthemes(url, page_url=page), self.window.finish_import,
                                on_error=self.status.set_text)

        dialog.connect('response', lambda widget, _: widget.destroy())
        dialog.present()

    def open_address(self, *_):
        try:
            url = sources.vsthemes_link(self.address.get_text())
        except ValueError as error:
            self.status.set_text(str(error))
            return
        self.attempted = True
        if self.web_available is None:
            self.show_state('Ouverture de VSThemes', 'Connexion au catalogue…')
            self.window.perform('Vérification du navigateur intégré…', self.probe_webkit,
                                lambda available: self.open_available(url, available))
        else:
            self.open_available(url, self.web_available)

    def open_available(self, url, available):
        self.web_available = available
        if available and self.view is None:
            try:
                self.create_view()
            except (ValueError, ImportError):
                self.web_available = False
        if self.web_available:
            self.view.load_uri(url)
            self.window.report('VSThemes')
        elif sources.vsthemes_file_link(url):
            self.import_address()
        else:
            self.open_native(url)

    def open_native(self, url, *, position=None):
        self.show_state('Ouverture de VSThemes', 'Connexion au catalogue…')
        def read():
            try:
                return sources.read_vsthemes_page(url), None
            except (OSError, RuntimeError, ValueError) as error:
                return None, str(error)

        def finish(result):
            page, error = result
            if error:
                self.show_state('VSThemes indisponible', error, failed=True)
                self.status.set_text('')
                self.window.report('Impossible de joindre VSThemes.')
                return
            self.render_native(page)
            if position is None:
                del self.native_history[self.native_position + 1:]
                self.native_history.append(page[0])
                self.native_position = len(self.native_history) - 1
            else:
                self.native_position = position
            self.back.set_sensitive(self.native_position > 0)
            self.forward.set_sensitive(self.native_position + 1 < len(self.native_history))
            self.status.set_text('Aperçu de la page · liens et téléchargements publics')
            self.window.report('VSThemes')

        self.window.perform('Chargement de VSThemes…', read, finish)

    def render_native(self, page):
        url, title, description, links, preview = page
        if child := self.web_box.get_first_child():
            self.web_box.remove(child)
        self.address.set_text(url)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, hexpand=True)
        heading = Gtk.Label(label=title, xalign=0, wrap=True)
        heading.add_css_class('heading')
        content.append(heading)
        if description:
            content.append(Gtk.Label(label=description, xalign=0, wrap=True))
        if preview:
            try:
                texture = Gdk.Texture.new_from_bytes(GLib.Bytes.new(preview))
            except GLib.Error:
                pass
            else:
                picture = Gtk.Picture(paintable=texture, can_shrink=True, content_fit=Gtk.ContentFit.CONTAIN)
                picture.set_size_request(-1, 200)
                content.append(picture)
        for link, caption in links:
            control = self.button(caption, lambda _, target=link: self.open_native_link(target))
            control.set_halign(Gtk.Align.START)
            content.append(control)
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, hexpand=True, vexpand=True)
        scroll.set_child(content)
        self.web_box.append(scroll)
        self.body.set_visible_child_name('content')

    def open_native_link(self, url):
        self.address.set_text(url)
        self.open_available(url, False)

    def reload(self, *_):
        if self.view and self.view.get_uri() and not self.load_error:
            self.view.reload()
        else:
            self.open_address()

    def go_back(self, *_):
        if self.view and self.view.can_go_back():
            self.view.go_back()
        elif self.native_position > 0:
            previous = self.native_position - 1
            self.open_native(self.native_history[previous], position=previous)

    def go_forward(self, *_):
        if self.view and self.view.can_go_forward():
            self.view.go_forward()
        elif self.native_position + 1 < len(self.native_history):
            next_ = self.native_position + 1
            self.open_native(self.native_history[next_], position=next_)

    def load_changed(self, view, event):
        phase = self.webkit.LoadEvent
        if event == phase.STARTED:
            self.load_error = False
            if self.download is None and self.ready_file is None:
                self.show_state('Ouverture de VSThemes', 'Connexion au catalogue…')
        elif event == phase.COMMITTED:
            self.body.set_visible_child_name('content')
            uri = view.get_uri()
            if uri and uri != 'about:blank':
                self.address.set_text(uri)
        elif event == phase.FINISHED:
            if not self.load_error and self.download is None and self.ready_file is None:
                self.status.set_text('')
        self.back.set_sensitive(view.can_go_back())
        self.forward.set_sensitive(view.can_go_forward())

    def load_failed(self, _view, _event, _uri, error):
        if (error.matches(self.webkit.NetworkError.quark(), self.webkit.NetworkError.CANCELLED)
                or error.matches(self.webkit.PolicyError.quark(),
                                 self.webkit.PolicyError.FRAME_LOAD_INTERRUPTED_BY_POLICY_CHANGE)):
            return True
        self.load_error = True
        self.show_state('VSThemes indisponible', error.message, failed=True)
        self.status.set_text('')
        return True

    def process_terminated(self, *_):
        self.load_error = True
        self.show_state('Le moteur web s’est arrêté', 'Recharge la page ou utilise ton navigateur.', failed=True)

    def decide_policy(self, view, decision, kind):
        types = self.webkit.PolicyDecisionType
        if kind == types.RESPONSE:
            if not decision.is_main_frame_main_resource():
                return False
            uri = decision.get_response().get_uri()
        else:
            uri = decision.get_navigation_action().get_request().get_uri()
        if uri == 'about:blank':
            return False
        try:
            sources.checked_url(uri, sources.is_vsthemes)
        except ValueError:
            decision.ignore()
            self.status.set_text('Ce lien sort de VSThemes. Tu peux ouvrir la fiche dans ton navigateur.')
            return True
        if kind == types.NEW_WINDOW_ACTION:
            decision.ignore()
            view.load_uri(uri)
            return True
        if kind == types.RESPONSE:
            extension = Path(unquote(urlsplit(uri).path)).suffix.lower()
            if extension in sources.VS_SUFFIXES or not decision.is_mime_type_supported():
                decision.download()
                return True
        return False

    def open_external(self, *_):
        try:
            Gio.AppInfo.launch_default_for_uri(sources.vsthemes_link(self.address.get_text()), None)
        except (ValueError, GLib.Error) as error:
            self.status.set_text(str(error))

    def import_local(self, *_):
        downloads = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD)
        self.window.choose('Importer un fond VSThemes téléchargé', Gtk.FileChooserAction.OPEN,
                           self.window.import_file, folder=downloads, suffixes=sources.VS_SUFFIXES)

    def download_started(self, _session, download):
        if self.download is not None or self.ready_file is not None:
            download.cancel()
            self.status.set_text('Importe ou écarte le téléchargement en cours avant d’en lancer un autre.')
            return
        self.download = download
        self.download_error = None
        download.connect('decide-destination', self.download_destination)
        download.connect('received-data', self.download_progress)
        download.connect('failed', self.download_failed)
        download.connect('finished', self.download_finished)
        self.clear_button.set_label('Annuler le téléchargement')
        self.clear_button.set_visible(True)

    def download_destination(self, download, suggested_name):
        response = download.get_response()
        name = Path(suggested_name.replace(chr(92), '/')).name
        try:
            sources.checked_url(response.get_uri(), sources.is_vsthemes)
            if Path(name).suffix.lower() not in sources.VS_SUFFIXES:
                raise ValueError('Ce téléchargement doit être une vidéo ou une archive ZIP.')
            if response.get_mime_type() in ('text/html', 'application/xhtml+xml'):
                raise ValueError('Cette adresse a renvoyé une page web au lieu d’un fond.')
            core.DATA.mkdir(parents=True, exist_ok=True)
            size = response.get_content_length()
            self.free_before_download = shutil.disk_usage(core.DATA).free
            if size > min(sources.PROJECT_LIMIT, self.free_before_download // 2):
                raise ValueError('Le téléchargement dépasse la taille disponible.')
            self.scratch = tempfile.TemporaryDirectory(dir=core.DATA, prefix='.vsthemes-')
            download.set_destination(str(Path(self.scratch.name) / name))
            self.status.set_text(f'Téléchargement de {name}…')
        except (ValueError, OSError) as error:
            self.download_error = str(error)
            download.cancel()
        return True

    def download_progress(self, download, _received):
        size = download.get_received_data_length()
        if size > min(sources.PROJECT_LIMIT, self.free_before_download // 2):
            self.download_error = 'Le téléchargement dépasse la taille disponible.'
            download.cancel()
            return
        progress = download.get_estimated_progress()
        self.status.set_text(f'Téléchargement · {progress:.0%}' if progress else 'Téléchargement en cours…')

    def download_failed(self, download, error):
        if download != self.download:
            return
        self.download = None
        self.clear_download()
        self.status.set_text(self.download_error or error.message)

    def download_finished(self, download):
        if download != self.download:
            return
        self.download = None
        self.ready_file = Path(download.get_destination())
        self.import_button.set_sensitive(True)
        self.clear_button.set_label('Écarter')
        self.status.set_text(f'{self.ready_file.name} est prêt à importer.')

    def import_download(self, *_):
        stage, path = self.scratch, self.ready_file
        if stage is None or path is None:
            return

        def store():
            sources.check_project_size(path)
            return core.import_wallpaper(path)

        def finish(item):
            self.clear_download()
            self.status.set_text(f'{item["name"]} a été ajouté à la bibliothèque.')
            self.window.finish_import(item)

        self.window.perform('Import du téléchargement VSThemes…', store, finish)

    def clear_download(self, *_):
        if self.download is not None:
            self.download_error = 'Téléchargement annulé.'
            self.download.cancel()
            return
        self.ready_file = None
        if self.scratch is not None:
            self.scratch.cleanup()
            self.scratch = None
        self.import_button.set_sensitive(False)
        self.clear_button.set_visible(False)
        self.status.set_text('')

    def on_close(self, *_):
        if self.window.content.get_sensitive():
            self.clear_download()
        return False
