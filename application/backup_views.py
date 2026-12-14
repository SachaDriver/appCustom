from datetime import datetime

from gi.repository import Gdk, Gio, GLib, Gtk

import atelier as core
import backups
import desktop_tools as desktop
from desktop_views import action, section, text


class BackupPanel:
    def backup_page(self):
        page = self.page('backups', 'Sauvegardes', 'Enregistre tes personnalisations et recharge uniquement les parties dont tu as besoin.')
        firefox = section(page, 'Réparation Firefox')
        firefox.append(text('Remet les styles et l’image enregistrée dans le profil Firefox récent et les profils déjà personnalisés.'))
        restore = action('Réparer Firefox', self.repair_browser)
        restore.add_css_class('suggested-action')
        firefox.append(restore)
        save = section(page, 'Nouvelle sauvegarde')
        self.backup_name = Gtk.Entry(placeholder_text='Nom de la sauvegarde', max_length=80)
        save.append(self.backup_name)
        self.backup_media = Gtk.CheckButton(label='Copier aussi les fichiers des fonds de la bibliothèque')
        self.backup_media.set_tooltip_text('Inclut les vidéos, les scènes et les images de fond. La taille dépend de ta bibliothèque.')
        save.append(self.backup_media)
        save_button = action('Enregistrer une sauvegarde', self.create_backup)
        save_button.add_css_class('suggested-action')
        save.append(save_button)
        self.backup_entries = section(page, 'Sauvegardes enregistrées')
        page.append(action('Ouvrir le dossier des sauvegardes', self.open_backup_directory))
        self.refresh_backups()

    def refresh_backups(self):
        heading = self.backup_entries.get_first_child()
        while item := heading.get_next_sibling():
            self.backup_entries.remove(item)
        snapshots = backups.list_backups()
        if not snapshots:
            self.backup_entries.append(text('Aucune sauvegarde enregistrée.'))
        for data in snapshots:
            row = Gtk.Box(spacing=8)
            caption = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
            caption.append(text(data['name'], title=True))
            time = datetime.fromisoformat(data['created']).strftime('%d/%m/%Y · %H:%M')
            style = 'fonds inclus' if data.get('include_files') else 'réglages et styles'
            caption.append(text(f'{time} · {style}'))
            row.append(caption)
            row.append(action('Restaurer…', lambda _, snapshot=data: self.pick_restore(snapshot)))
            self.backup_entries.append(row)

    def create_backup(self, _widget):
        name = self.backup_name.get_text().strip() or datetime.now().strftime('Sauvegarde du %d/%m/%Y à %H:%M')
        include = self.backup_media.get_active()

        def finish(snapshot):
            self.backup_name.set_text('')
            self.refresh_backups()
            self.report(f'{snapshot["name"]} est enregistrée.')

        self.perform('Enregistrement de la sauvegarde…', lambda: backups.save_backup(name, include_files=include), finish)

    def open_backup_directory(self, _widget):
        try:
            directory = backups.root()
            directory.mkdir(parents=True, exist_ok=True)
            Gio.AppInfo.launch_default_for_uri(directory.as_uri(), None)
        except (OSError, GLib.Error) as error:
            self.report(str(error))

    def repair_browser(self, _widget):
        def finish(count):
            self.refresh_desktop_panel()
            self.report(f'Thème réappliqué dans {count} profil(s) Firefox. Ferme complètement puis rouvre Firefox.')

        self.perform('Réparation de Firefox…', backups.repair_firefox, finish)

    def pick_restore(self, snapshot):
        dialog = Gtk.Dialog(title=f'Restaurer {snapshot["name"]}', modal=True, transient_for=self)
        dialog.add_button('Annuler', Gtk.ResponseType.CANCEL)
        apply = dialog.add_button('Restaurer la sélection', Gtk.ResponseType.ACCEPT)
        apply.add_css_class('suggested-action')
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=16, margin_bottom=16,
                          margin_start=16, margin_end=16)
        content.append(text('L’Atelier sauvegarde d’abord tes réglages actuels.'))
        controls = {}
        for area, name in backups.AREAS.items():
            if area not in snapshot.get('areas', backups.AREAS):
                continue
            controls[area] = Gtk.CheckButton(label=name, active=True)
            content.append(controls[area])
        dialog.get_content_area().append(content)

        def answer(widget, response):
            selected = [area for area, check in controls.items() if check.get_active()]
            widget.destroy()
            if response != Gtk.ResponseType.ACCEPT:
                return

            def finish(result):
                complete, errors = result
                self.refresh_after_restore(selected)
                self.refresh_backups()
                messages = []
                if complete:
                    messages.append(f'{len(complete)} catégorie(s) restaurée(s).')
                if 'firefox' in selected and backups.AREAS['firefox'] in complete:
                    messages.append('Relance Firefox pour charger ses styles.')
                messages.extend(errors)
                self.report(' '.join(messages))

            self.perform('Restauration de la sauvegarde…', lambda: backups.restore_backup(snapshot['id'], selected), finish)

        dialog.connect('response', answer)
        dialog.present()

    def refresh_after_restore(self, selected):
        if 'wallpapers' in selected:
            self.thumbnails.clear()
            self.rebuild_library()
        if 'shortcuts' in selected:
            self.refresh_shortcuts()
        if 'firefox' in selected or 'desktop' in selected:
            self.refresh_desktop_panel()
        if 'desktop' in selected:
            for key, value in core.color_values(self.prefs).items():
                color = Gdk.RGBA()
                color.parse(value)
                self.colors[key].set_rgba(color)
            self.opacity.set_value(self.prefs.get('menu_opacity', 64))
            dock = desktop.settings_if_available(core.SCHEMA_DOCK)
            if dock:
                self.dock_opacity.set_value(round(dock.get_double('background-opacity') * 100))
                self.dock_size.set_value(dock.get_int('dash-max-icon-size'))
            interface = Gio.Settings.new('org.gnome.desktop.interface')
            self.global_motion.set_active(interface.get_boolean('enable-animations'))
            self.effect.set_selected(list(core.EFFECTS).index(self.prefs['effect']) if self.prefs.get('effect') in core.EFFECTS else 0)
            self.duration.set_value(self.prefs.get('duration', 210))
            self.dock_hover.set_active(core.FLOURISH in core.active_extensions())
            self.refresh_wallpaper_status()
        if 'terminal' in selected:
            interface = Gio.Settings.new('org.gnome.desktop.interface')
            self.cursor_themes = core.cursor_themes()
            self.cursor.set_model(Gtk.StringList.new(self.cursor_themes))
            theme = interface.get_string('cursor-theme')
            self.cursor.set_selected(self.cursor_themes.index(theme) if theme in self.cursor_themes else 0)
            self.cursor_size.set_value(interface.get_int('cursor-size'))
            kitty = core.kitty_values()
            self.kitty_font.set_value(float(kitty['font_size']))
            self.kitty_tint.set_value(round(float(kitty['background_tint']) * 100))
            for key, picker in self.kitty_colors.items():
                color = Gdk.RGBA()
                color.parse(kitty[key])
                picker.set_rgba(color)
            folder = core.HOME / '.config/kitty'
            animated = (folder / 'kyubey-blink.gif').is_file()
            self.kitty_enable_animation.set_sensitive(animated)
            self.kitty_enable_animation.handler_block(self.kitty_animation_handler)
            self.kitty_enable_animation.set_active(animated and not (folder / 'kyubey-animation-off').exists())
            self.kitty_enable_animation.handler_unblock(self.kitty_animation_handler)
