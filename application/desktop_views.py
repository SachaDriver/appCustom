from pathlib import Path

from gi.repository import Gio, Gtk

import atelier as core
import desktop_tools as desktop


def action(text, callback):
    button = Gtk.Button(label=text)
    button.connect('clicked', callback)
    return button


def text(value, *, title=False):
    label = Gtk.Label(label=value, xalign=0, wrap=True, hexpand=True)
    label.add_css_class('app-title' if title else 'dim-label')
    return label


def row(title, control):
    box = Gtk.Box(spacing=8)
    box.append(text(title))
    box.append(control)
    return box


def section(page, title):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    box.add_css_class('card')
    box.append(text(title, title=True))
    page.append(box)
    return box


class DesktopPanels:
    def desktop_page(self):
        page = self.page('desktop', 'Bureau', 'Barre du haut, dock, effets, verrouillage, Firefox et menu de Fichiers.')
        self.desktop_controls = {}
        self.desktop_extensions = desktop.installed_extensions()
        panel = section(page, 'Barre du haut')
        for key, label in desktop.PANEL.items():
            self.add_desktop_switch(panel, key, label)
        dock = section(page, 'Dock')
        self.dock_position = Gtk.DropDown.new_from_strings(['Bas', 'Gauche', 'Droite', 'Haut'])
        dock.append(row('Position', self.dock_position))
        self.add_desktop_switch(dock, 'dock_click', 'Réduire la fenêtre en cliquant sur son icône')
        self.add_desktop_switch(dock, 'dock_network', 'Afficher les disques réseau')
        self.hover_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 100, 175, 5)
        self.hover_scale.set_size_request(134, -1)
        self.hover_scale.set_draw_value(True)
        self.hover_scale.set_format_value_func(lambda _, value: f'{value:.0f} %')
        self.hover_scale.set_sensitive(core.FLOURISH in self.desktop_extensions)
        dock.append(row('Agrandissement des icônes au survol', self.hover_scale))
        look = section(page, 'Apparence et effets')
        self.add_desktop_switch(look, 'glass', 'Thème verre fumé pour GNOME et Fichiers')
        self.add_desktop_switch(look, 'firefox', 'Thème verre fumé pour Firefox')
        image = action('Choisir une image…', lambda _: self.choose_image_for('firefox'))
        look.append(row('Image d’accueil Firefox', image))
        look.append(action('Réparer Firefox…', self.repair_browser))
        for key, (extension, label) in desktop.SHELL_FEATURES.items():
            control = self.add_desktop_switch(look, key, label)
            control.set_sensitive(extension in self.desktop_extensions)
            if not control.get_sensitive():
                control.set_tooltip_text('Extension facultative. Voir la section Compatibilité.')
        image = action('Choisir une image…', lambda _: self.choose_image_for('lock'))
        image.set_sensitive(desktop.LOCK in self.desktop_extensions)
        look.append(row('Photo du verrouillage', image))
        self.desktop_mode_label = text('')
        page.append(self.desktop_mode_label)
        apply = action('Appliquer et mémoriser', self.save_desktop_options)
        self.desktop_apply = apply
        apply.add_css_class('suggested-action')
        page.append(apply)

        files = section(page, 'Fichiers')
        self.file_template = Gtk.Switch(valign=Gtk.Align.CENTER)
        self.file_clipboard = Gtk.Switch(valign=Gtk.Align.CENTER)
        files.append(row('Nouveau document → Fichier texte', self.file_template))
        files.append(row('Scripts → Copier le chemin', self.file_clipboard))
        files.append(action('Appliquer au menu de Fichiers', self.save_file_extras))
        status = section(page, 'Compatibilité')
        engines = [
            ('Vidéos Hanabi', core.HANABI in self.desktop_extensions),
            ('Scènes Wallpaper Engine', core.ENGINE in self.desktop_extensions and core.engine_program() is not None),
            ('Animations au survol Flourish', core.FLOURISH in self.desktop_extensions),
            ('Animations Burn My Windows', core.BMW in self.desktop_extensions),
            ('Kitty', desktop.kitty_available()),
        ]
        for title, available in engines:
            status.append(text(f'{title} · {"détecté" if available else "facultatif, absent"}'))
        prepare = action('Préparer les extensions fournies…', self.prepare_desktop_extensions)
        status.append(prepare)
        self.refresh_desktop_panel()

    def prepare_desktop_extensions(self, _widget):
        def finish(installed):
            if installed:
                self.report('Extensions préparées. Reconnecte-toi pour que GNOME les détecte.')
            else:
                self.report('Les extensions fournies compatibles sont déjà présentes.')

        self.perform('Préparation des extensions…', desktop.prepare_extensions, finish)

    def add_desktop_switch(self, panel, key, label):
        widget = Gtk.Switch(valign=Gtk.Align.CENTER)
        self.desktop_controls[key] = widget
        panel.append(row(label, widget))
        return widget

    def refresh_desktop_panel(self):
        interface = Gio.Settings.new('org.gnome.desktop.interface')
        for key in desktop.PANEL:
            self.desktop_controls[key].set_active(interface.get_boolean(key))
        dock = desktop.settings_if_available(core.SCHEMA_DOCK)
        for key in ('dock_click', 'dock_network'):
            self.desktop_controls[key].set_sensitive(dock is not None)
        self.dock_position.set_sensitive(dock is not None)
        if dock is not None:
            position = dock.get_string('dock-position')
            self.dock_position.set_selected(('BOTTOM', 'LEFT', 'RIGHT', 'TOP').index(position))
            self.desktop_controls['dock_click'].set_active(dock.get_string('click-action') == 'minimize')
            self.desktop_controls['dock_network'].set_active(dock.get_boolean('show-mounts-network'))
        active = core.active_extensions()
        gtk = core.HOME / '.config/gtk-4.0/gtk.css'
        glass = core.THEME in active or (gtk.is_file() and '@import url("verre-fume.css");' in gtk.read_text())
        self.desktop_controls['glass'].set_active(glass)
        styles = (profile / 'chrome/userChrome.css' for profile in desktop.firefox_profiles())
        firefox = any(css.is_file() and 'verre-fume-interface.css' in css.read_text() for css in styles)
        self.desktop_controls['firefox'].set_active(firefox)
        for key, (extension, _) in desktop.SHELL_FEATURES.items():
            self.desktop_controls[key].set_active(extension in active)
        zoom = 135
        if core.FLOURISH in self.desktop_extensions:
            settings = core.settings_for(core.FLOURISH, desktop.FLOURISH_SCHEMA)
            zoom = 100 * settings.get_double('custom-hover-scale')
        self.hover_scale.set_value(zoom)
        template, clipboard = desktop.file_extras()
        self.file_template.set_active(template.exists())
        self.file_clipboard.set_active(clipboard.exists())
        self.desktop_apply.set_label('Appliquer pour cette session' if core.current_mode() == 'serieux' else 'Appliquer et mémoriser')
        self.desktop_mode_label.set_text(
            'Ces réglages sont temporaires. Le prochain passage en mode sérieux rétablira le thème Ubuntu.'
            if core.current_mode() == 'serieux' else 'Les options seront enregistrées pour le mode animé.')

    def save_desktop_options(self, _widget):
        values = {key: control.get_active() for key, control in self.desktop_controls.items() if control.get_sensitive()}
        if self.dock_position.get_sensitive():
            values['dock_position'] = ('BOTTOM', 'LEFT', 'RIGHT', 'TOP')[self.dock_position.get_selected()]
        if self.hover_scale.get_sensitive():
            values['hover_scale'] = round(self.hover_scale.get_value())

        def apply():
            with core.wallpaper_lock():
                prefs = core.load()
                mode = core.current_mode()
                desktop.apply_options(values, strict=True)
                if mode == 'anime':
                    prefs.setdefault('desktop_options', {})[mode] = values
                    core.save(prefs)

        self.perform('Application des réglages du bureau…', apply,
                     lambda _: self.report('Réglages appliqués. Relance Firefox ou Fichiers pour actualiser leur thème.'))

    def save_file_extras(self, _widget):
        template, clipboard = self.file_template.get_active(), self.file_clipboard.get_active()
        self.perform('Mise à jour des actions de Fichiers…', lambda: desktop.apply_file_extras(template, clipboard),
                     lambda _: self.report('Menu de Fichiers mis à jour.'))

    def choose_image_for(self, target):
        self.choose('Choisir une image', Gtk.FileChooserAction.OPEN,
                    lambda path: self.perform('Enregistrement de l’image…',
                                              lambda: desktop.set_custom_image(target, path), self.report))

    def shortcut_page(self):
        page = self.page('shortcuts', 'Raccourcis', 'Crée, répare ou retire les lanceurs de l’Atelier sur le Bureau.')
        self.shortcut_list = section(page, 'Raccourcis du Bureau')
        page.append(action('Créer ou réparer les quatre raccourcis', self.ensure_all_shortcuts))
        custom = section(page, 'Nouveau raccourci')
        self.shortcut_action = Gtk.DropDown.new_from_strings([data[1] for data in desktop.ACTIONS.values()])
        self.shortcut_name = Gtk.Entry(placeholder_text='Nom sur le Bureau', max_length=80)
        custom.append(row('Action', self.shortcut_action))
        description = text('')
        def explain(*_):
            key = list(desktop.ACTIONS)[self.shortcut_action.get_selected()]
            description.set_text(desktop.DESCRIPTIONS[key])
            self.shortcut_name.set_placeholder_text(desktop.ACTIONS[key][1])
        self.shortcut_action.connect('notify::selected', explain)
        explain()
        custom.append(description)
        custom.append(self.shortcut_name)
        custom.append(action('Créer le raccourci', self.create_named_shortcut))
        self.refresh_shortcuts()

    def refresh_shortcuts(self):
        first = self.shortcut_list.get_first_child()
        while item := first.get_next_sibling():
            self.shortcut_list.remove(item)
        directory = desktop.special_directory('desktop')
        entries = [(directory / data[0], key, data[1]) for key, data in desktop.SHORTCUTS.items()]
        entries += desktop.extra_shortcuts()
        for path, key, title in entries:
            status = desktop.shortcut_status(path, key)
            line = Gtk.Box(spacing=6)
            line.append(text(f'{title} · {status}'))
            build = action('Créer' if status == 'Absent' else 'Réparer',
                           lambda _, target=path, code=key: self.manage_shortcut(target, code))
            build.set_sensitive(status != 'Nom déjà utilisé')
            line.append(build)
            remove = action('Retirer', lambda _, target=path, code=key: self.remove_shortcut(target, code))
            remove.set_sensitive(status in ('Prêt', 'À autoriser'))
            line.append(remove)
            self.shortcut_list.append(line)

    def done_shortcuts(self, message):
        self.refresh_shortcuts()
        self.report(message)

    def ensure_all_shortcuts(self, _widget):
        def create():
            notes = []
            for key, data in desktop.SHORTCUTS.items():
                try:
                    path = desktop.ensure_shortcut(key)
                    notes.append(f'{data[1]} · {desktop.shortcut_status(path, key)}')
                except (OSError, ValueError) as error:
                    notes.append(str(error))
            return '\n'.join(notes)

        self.perform('Vérification des raccourcis…', create, self.done_shortcuts)

    def manage_shortcut(self, path, key):
        def create():
            desktop.ensure_shortcut(key, path=path)
            return f'{path.name} · {desktop.shortcut_status(path, key)}'

        self.perform('Mise à jour du raccourci…', create, self.done_shortcuts)

    def remove_shortcut(self, path, key):
        self.confirm('Retirer ce raccourci ?', 'Tu peux le recréer depuis cet onglet.', 'Retirer',
                     lambda: self.perform('Retrait du raccourci…', lambda: desktop.trash_shortcut(path, key),
                                          lambda _: self.done_shortcuts('Raccourci retiré du Bureau.')))

    def create_named_shortcut(self, _widget):
        action_key = list(desktop.ACTIONS)[self.shortcut_action.get_selected()]
        name = self.shortcut_name.get_text().strip() or desktop.ACTIONS[action_key][1]
        self.perform('Création du raccourci…', lambda: desktop.new_shortcut(action_key, name),
                     lambda path: self.done_shortcuts(f'{path.name} · {desktop.shortcut_status(path, action_key)}'))
