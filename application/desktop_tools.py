import base64
import configparser
import filecmp
import re
import shutil
import stat
import subprocess
import tempfile
import zipfile
from pathlib import Path

from gi.repository import Gio, GLib

import atelier as core

GENIE = 'compiz-alike-magic-lamp-effect@hermes83.github.com'
LOCK = 'yoru-lockscreen@local'
CLOCK = 'horloge-bureau-fond@local'
FLOURISH_SCHEMA = 'org.gnome.shell.extensions.flourish'
SHORTCUTS = {
    'atelier': ('atelier-bureau.desktop', 'Atelier du bureau', 'preferences-desktop-wallpaper'),
    'anime': ('mode-anime.desktop', 'Mode animé', 'preferences-desktop-wallpaper'),
    'serieux': ('mode-serieux.desktop', 'Mode sérieux', 'utilities-terminal'),
    'image-firefox': ('image-firefox.desktop', 'Image Firefox', 'firefox'),
}
ACTIONS = {
    **SHORTCUTS,
    'basculer': ('atelier-action-basculer.desktop', 'Alterner les deux modes', 'object-flip-horizontal'),
    'favori-suivant': ('atelier-action-favori.desktop', 'Fond favori suivant', 'starred'),
}
DESCRIPTIONS = {
    'atelier': 'Ouvre le tableau de bord et les réglages du bureau.',
    'anime': 'Active le fond animé, le thème personnalisé et les options enregistrées.',
    'serieux': 'Rétablit le bureau Ubuntu et le fond fixe.',
    'image-firefox': 'Affiche ou masque l’image d’accueil de Firefox en mode animé.',
    'basculer': 'Passe du mode sérieux au mode animé et inversement.',
    'favori-suivant': 'Parcourt les favoris disponibles du mode actif. En mode sérieux, seules les images sont utilisées.',
}
PANEL = {
    'clock-show-date': 'Date dans la barre du haut',
    'clock-show-weekday': 'Jour de la semaine',
    'clock-show-seconds': 'Secondes',
    'show-battery-percentage': 'Pourcentage de batterie',
}
SHELL_FEATURES = {
    'genie': (GENIE, 'Réduction et restauration effet Génie'),
    'lock': (LOCK, 'Image personnalisée du verrouillage'),
    'clock': (CLOCK, 'Horloge sur le fond du bureau'),
}
FX_PREFS = (
    'toolkit.legacyUserProfileCustomizations.stylesheets',
    'widget.transparent-windows',
    'browser.tabs.allow_transparent_browser',
    'mozilla.widget.use-argb-visuals',
)


def special_directory(kind):
    enum = {'desktop': GLib.UserDirectory.DIRECTORY_DESKTOP,
            'templates': GLib.UserDirectory.DIRECTORY_TEMPLATES}[kind]
    value = GLib.get_user_special_dir(enum)
    if value and Path(value) != core.HOME:
        return Path(value)
    return core.HOME / {'desktop': 'Desktop', 'templates': 'Templates'}[kind]


def launch_target(action):
    if action not in ACTIONS:
        raise ValueError('Action de raccourci inconnue.')
    binary = core.HOME / '.local/bin' / ('atelier-bureau' if action == 'atelier' else 'mode-bureau')
    return (str(binary),) if action == 'atelier' else (str(binary), action)


def desktop_exec(argv):
    def quote(arg):
        safe = ''.join('\\' + char if char in '\\"$\x60' else char for char in arg)
        return '"' + safe.replace('%', '%%').replace('\\', '\\\\') + '"'
    return ' '.join(quote(arg) for arg in argv)


def launcher_text(action, name=None):
    if name and (not name.strip() or len(name) > 80 or any(ord(char) < 32 or char == '\\' for char in name)):
        raise ValueError('Le nom doit contenir au plus 80 caractères, sur une ligne.')
    _, default, icon = ACTIONS[action]
    return (f'[Desktop Entry]\nType=Application\nName={name or default}\n'
            f'Comment={DESCRIPTIONS[action]}\nExec={desktop_exec(launch_target(action))}\nIcon={icon}\n'
            f'Terminal=false\nCategories=Settings;DesktopSettings;\nStartupNotify=true\n'
            f'X-Atelier-Action={action}\n')


def owned_shortcut(path, action):
    if not path.is_file() or path.is_symlink():
        return False
    data = GLib.KeyFile.new()
    try:
        data.load_from_file(str(path), GLib.KeyFileFlags.NONE)
        command = data.get_string('Desktop Entry', 'Exec')
        _, args = GLib.shell_parse_argv(command)
        return tuple(arg.replace('%%', '%') for arg in args) == launch_target(action)
    except GLib.Error:
        return False


def shortcut_status(path, action):
    if not path.exists() and not path.is_symlink():
        return 'Absent'
    if not owned_shortcut(path, action):
        return 'Nom déjà utilisé'
    file = Gio.File.new_for_path(str(path))
    try:
        info = file.query_info('access::can-execute,metadata::trusted', Gio.FileQueryInfoFlags.NONE, None)
        if info.get_attribute_boolean('access::can-execute') and info.get_attribute_as_string('metadata::trusted') == 'true':
            return 'Prêt'
    except GLib.Error:
        pass
    return 'À autoriser'


def ensure_shortcut(action, *, path=None, name=None, trust=True):
    path = path or special_directory('desktop') / ACTIONS[action][0]
    if (path.exists() or path.is_symlink()) and not owned_shortcut(path, action):
        raise ValueError(f'Le fichier {path.name} appartient à un autre raccourci.')
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() or name:
        core.atomic_text(path, launcher_text(action, name))
    path.chmod(stat.S_IMODE(path.stat().st_mode) | stat.S_IXUSR)
    if trust:
        file = Gio.File.new_for_path(str(path))
        try:
            file.set_attribute_string('metadata::trusted', 'true', Gio.FileQueryInfoFlags.NONE, None)
        except GLib.Error:
            pass
    return path


def extra_shortcuts():
    desktop = special_directory('desktop')
    extra = []
    for path in sorted(desktop.glob('atelier-action-*.desktop')):
        if path.is_symlink() or not path.is_file():
            continue
        data = GLib.KeyFile.new()
        try:
            data.load_from_file(str(path), GLib.KeyFileFlags.NONE)
            action = data.get_string('Desktop Entry', 'X-Atelier-Action')
            name = data.get_string('Desktop Entry', 'Name')
        except GLib.Error:
            continue
        if action in ACTIONS and owned_shortcut(path, action):
            extra.append((path, action, name))
    return extra


def new_shortcut(action, name):
    name = ' '.join(name.split())
    if not name:
        raise ValueError('Saisis un nom pour le raccourci.')
    suffix = re.sub(r'[^a-z0-9]+', '-', name.casefold()).strip('-')[:45] or 'perso'
    desktop = special_directory('desktop')
    stem = f'atelier-action-{suffix}'
    path = desktop / f'{stem}.desktop'
    if path.exists() or path.is_symlink():
        raise ValueError('Un raccourci porte déjà ce nom. Choisis un autre nom.')
    return ensure_shortcut(action, path=path, name=name)


def trash_shortcut(path, action):
    if path.parent != special_directory('desktop') or not owned_shortcut(path, action):
        raise ValueError('Ce raccourci n’est pas géré par l’Atelier.')
    try:
        Gio.File.new_for_path(str(path)).trash(None)
    except GLib.Error:
        backup = core.DATA / 'raccourcis-retirés'
        backup.mkdir(parents=True, exist_ok=True)
        import uuid
        path.rename(backup / f'{uuid.uuid4().hex}-{path.name}')


def settings_if_available(schema):
    source = Gio.SettingsSchemaSource.get_default()
    return Gio.Settings.new(schema) if source and source.lookup(schema, True) else None


def installed_extensions():
    result = core.run('gnome-extensions', 'list', check=False)
    return set(result.stdout.splitlines()) if result.returncode == 0 else set()


def append_import(target, filename, enabled):
    line = f'@import url("{filename}");'
    previous = target.read_text() if target.is_file() else ''
    remaining = ''.join(row for row in previous.splitlines(keepends=True) if row.strip() != line)
    if enabled and line in previous.splitlines():
        return
    if enabled:
        match = re.match(r'^\s*@charset\s+[^;]+;', remaining)
        start = match.end() if match else 0
        remaining = remaining[:start] + ('\n' if start else '') + line + '\n' + remaining[start:]
    if remaining != previous:
        target.parent.mkdir(parents=True, exist_ok=True)
        core.atomic_text(target, remaining)


def apply_glass(enabled, extensions):
    for version in ('3.0', '4.0'):
        path = core.HOME / f'.config/gtk-{version}'
        append_import(path / 'gtk.css', 'verre-fume.css', enabled and (path / 'verre-fume.css').is_file())
    if core.THEME in extensions:
        core.set_extension(core.THEME, enabled)


def firefox_profiles():
    home = core.HOME
    bases = (home / '.mozilla/firefox', home / 'snap/firefox/common/.mozilla/firefox',
             home / '.var/app/org.mozilla.firefox/.mozilla/firefox')
    profiles = set()
    for base in bases:
        listing = base / 'profiles.ini'
        parser = configparser.ConfigParser(interpolation=None)
        candidates = set()
        try:
            parser.read(listing)
            for section in parser.sections():
                if section.startswith('Profile'):
                    profile = Path(parser.get(section, 'Path', fallback=''))
                    root = profile if profile.is_absolute() else base / profile
                    if profile != Path('.') and root.is_dir() and root.resolve().is_relative_to(home):
                        candidates.add(root)
        except (OSError, configparser.Error):
            pass
        for profile in base.glob('*.default*'):
            if profile.is_dir() and (profile / 'prefs.js').is_file() and profile.resolve().is_relative_to(home):
                candidates.add(profile)
        if candidates:
            def used(profile):
                stamps = []
                for filename in ('prefs.js', 'times.json', '.parentlock', 'parent.lock'):
                    try:
                        stamps.append((profile / filename).lstat().st_mtime)
                    except OSError:
                        pass
                return max(stamps) if stamps else profile.stat().st_mtime
            profiles.add(max(candidates, key=used))
        for profile in base.glob('*/chrome/verre-fume-interface.css'):
            root = profile.parent.parent
            if root.resolve().is_relative_to(home):
                profiles.add(root)
    return sorted(profiles)


def install_firefox_prefs(profile, enabled, *, styled=False):
    path = profile / 'user.js'
    old = path.read_text() if path.is_file() else ''
    start, end = '// Atelier du bureau', '// Fin Atelier du bureau'
    block = re.compile(r'^' + re.escape(start) + r'\n.*?^' + re.escape(end) + r'\n?', re.M | re.S)
    remainder = block.sub('', old)
    target = remainder
    managed = (profile / 'chrome/verre-fume-interface.css').is_file()
    if enabled or styled or managed or start in old:
        # Migrate the original unmarked Atelier preferences on managed profiles.
        legacy = [f'user_pref("{key}", true);' for key in FX_PREFS]
        if managed and all(line in remainder.splitlines() for line in legacy):
            remainder = ''.join(line for line in remainder.splitlines(keepends=True)
                                if line.strip() not in legacy)
        # Firefox persists user.js values in prefs.js across restarts.
        keys = FX_PREFS if enabled else FX_PREFS[1:]
        value = 'true' if enabled else 'false'
        if styled and not enabled:
            keys = FX_PREFS
        values = ''.join(f'user_pref("{key}", {"true" if styled and key == FX_PREFS[0] else value});\n' for key in keys)
        target = remainder.rstrip() + f'\n\n{start}\n{values}{end}\n'
    if target != old:
        core.atomic_text(path, target)


FIREFOX_PRESETS = {
    'native': ('Firefox standard', '#202124', 100),
    'glass': ('Verre transparent', '#191919', 55),
    'graphite': ('Graphite opaque', '#25252b', 100),
    'lavender': ('Lavande opaque', '#352945', 100),
}


def apply_firefox_style(style, *, require_profiles=False):
    preset = style['preset']
    if preset not in FIREFOX_PRESETS:
        raise ValueError('Préréglage Firefox inconnu.')
    color, opacity = style['color'], style['opacity']
    if not re.fullmatch(r'#[0-9a-fA-F]{6}', color) or not 0 <= opacity <= 100:
        raise ValueError('Couleur ou opacité Firefox invalide.')
    return apply_firefox(preset != 'native', require_profiles=require_profiles, style=style)


def apply_firefox(enabled, *, require_profiles=False, style=None):
    profiles = firefox_profiles()
    if not profiles and require_profiles:
        raise ValueError('Ouvre Firefox une première fois pour créer son profil.')
    for profile in profiles:
        chrome = profile / 'chrome'
        glass = enabled and (style is None or style['preset'] == 'glass')
        for target, asset in (('userChrome.css', 'verre-fume-interface.css'),
                              ('userContent.css', 'verre-fume-accueil.css')):
            template = core.DATA / 'ressources/firefox' / asset
            include = glass if target == 'userChrome.css' else enabled
            if include and template.is_file() and not (chrome / asset).exists():
                chrome.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(template, chrome / asset)
            append_import(chrome / target, asset, include and (chrome / asset).is_file())
        rules = ''
        if enabled and style is not None:
            background = core.rgba(style['color'], style['opacity'] / 100)
            foreground = core.on_color(style['color'])
            rules = f'''
#navigator-toolbox, #TabsToolbar, #nav-bar {{
    background: {background} !important;
    color: {foreground} !important;
    --toolbar-color: {foreground} !important;
}}
panel, menupopup {{
    --panel-background: {background} !important;
    --panel-color: {foreground} !important;
}}
'''
            chrome.mkdir(parents=True, exist_ok=True)
            (chrome / 'userChrome.css').touch(exist_ok=True)
        core.css_block(chrome / 'userChrome.css', 'apparence Firefox', rules)
        install_firefox_prefs(profile, glass, styled=enabled)
    return len(profiles)


def firefox_image_source(profile=None):
    preferred = core.DATA / 'image-accueil-firefox.png'
    if preferred.is_file():
        return preferred
    profiles = [profile] if profile else firefox_profiles()
    for current in profiles:
        for name in ('firefox-accueil.png', 'firefox-accueil.png.masquee'):
            path = current / 'chrome' / name
            if path.is_file():
                return path
    return None


def firefox_theme_active():
    return any(css.is_file() and any(marker in css.read_text() for marker in ('verre-fume-interface.css', '/* Atelier : apparence Firefox */'))
               for css in (profile / 'chrome/userChrome.css' for profile in firefox_profiles()))


def firefox_image_active():
    files = (profile / 'chrome/verre-fume-image.css' for profile in firefox_profiles())
    return any(path.is_file() and path.stat().st_size for path in files)


def set_firefox_image_visible(show, *, remember=True):
    profiles = firefox_profiles()
    fallback = firefox_image_source()
    if show and (not profiles or fallback is None):
        raise ValueError('Choisis une image d’accueil Firefox et ouvre Firefox une première fois.')
    for profile in profiles:
        css = profile / 'chrome/verre-fume-image.css'
        if show:
            image = firefox_image_source(profile) or fallback
            data = base64.b64encode(image.read_bytes()).decode('ascii')
            css.parent.mkdir(parents=True, exist_ok=True)
            welcome = css.with_name('verre-fume-accueil.css')
            if welcome.is_file():
                append_import(welcome, 'verre-fume-image.css', True)
            core.atomic_text(css, '@-moz-document url-prefix("about:newtab"), url-prefix("about:home") {\n'
                             f':root body {{ background-image: url("data:image/png;base64,{data}") !important; }}\n}}\n')
        elif css.exists() and css.stat().st_size:
            core.atomic_text(css, '')
    if remember:
        core.DATA.mkdir(parents=True, exist_ok=True)
        core.atomic_text(core.DATA / 'image-firefox-active', 'oui\n' if show else 'non\n')
    return show


def firefox_image(toggle=True):
    return set_firefox_image_visible(toggle and not firefox_image_active(), remember=toggle)


def copy_image(source, destination, *, image_type='png', width=3840, height=2160):
    import gi
    gi.require_version('GdkPixbuf', '2.0')
    from gi.repository import GdkPixbuf
    image = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(source), width, height, True)
    destination.parent.mkdir(parents=True, exist_ok=True)
    import tempfile
    with tempfile.NamedTemporaryFile(dir=destination.parent) as output:
        image.savev(output.name, image_type, [], [])
        shutil.copyfile(output.name, destination)


def set_custom_image(target, source):
    if target == 'firefox':
        copy_image(source, core.DATA / 'image-accueil-firefox.png')
        apply_firefox(True, require_profiles=True)
        set_firefox_image_visible(True)
        return 'Image d’accueil enregistrée. Relance Firefox pour l’afficher.'
    if target == 'lock':
        core.require_extension(LOCK)
        image = core.EXTENSIONS / LOCK / 'yoru.jpg'
        copy_image(source, image, image_type='jpeg')
        core.set_extension(LOCK, False)
        core.set_extension(LOCK, True)
        return 'Image du verrouillage enregistrée.'
    if target == 'kitty':
        image = core.HOME / '.config/kitty/atelier-fond.png'
        copy_image(source, image)
        core.apply_kitty({'background_image': str(image), 'background_image_layout': 'cscaled'})
        return 'Image de Kitty enregistrée.'
    raise ValueError('Destination d’image inconnue.')


def kitty_available():
    return (core.HOME / '.local/opt/kitty/bin/kitty').is_file() or shutil.which('kitty') is not None


def file_extras():
    return (special_directory('templates') / 'Fichier texte.txt',
            core.HOME / '.local/share/nautilus/scripts/Copier le chemin')


def apply_file_extras(template, clipboard):
    text, script = file_extras()
    for enabled, path, body in (
        (template, text, ''), (clipboard, script, '#!/bin/sh\n'
         'paths=${NAUTILUS_SCRIPT_SELECTED_FILE_PATHS-}\n[ -n "$paths" ] || exit 0\n'
         'if command -v wl-copy >/dev/null 2>&1; then\n'
         '    printf "%s" "$paths" | wl-copy\n'
         'else\n    printf "%s" "$paths" | xclip -in -selection clipboard\nfi\n'),
    ):
        parked = core.DATA / 'réglages-fichiers' / path.name
        if enabled and not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            if parked.is_file():
                parked.rename(path)
            else:
                core.atomic_text(path, body)
            if path == script:
                path.chmod(0o755)
        elif not enabled and path.is_file():
            if path == text and path.stat().st_size:
                raise ValueError('Le modèle texte contient du contenu personnel. Déplace-le depuis Fichiers pour le désactiver.')
            parked.parent.mkdir(parents=True, exist_ok=True)
            if parked.exists():
                raise ValueError(f'Une sauvegarde de {path.name} existe déjà.')
            path.rename(parked)


def apply_options(values, *, strict=False):
    extensions = installed_extensions()
    interface = Gio.Settings.new('org.gnome.desktop.interface')
    for key in PANEL:
        if key in values:
            core.checked(interface.set_boolean(key, values[key]), PANEL[key])
    dock = settings_if_available(core.SCHEMA_DOCK)
    if dock:
        if 'dock_position' in values:
            core.checked(dock.set_string('dock-position', values['dock_position']), 'la position du dock')
        if 'dock_click' in values:
            action = 'minimize' if values['dock_click'] else 'focus-or-appspread'
            core.checked(dock.set_string('click-action', action), 'le clic du dock')
        if 'dock_network' in values:
            core.checked(dock.set_boolean('show-mounts-network', values['dock_network']), 'les disques réseau')
    if 'glass' in values:
        apply_glass(values['glass'], extensions)
    if 'firefox' in values:
        apply_firefox(values['firefox'], require_profiles=strict and values['firefox'])
    for name, (extension, _) in SHELL_FEATURES.items():
        if name in values and extension in extensions:
            if name == 'lock' and values[name] and not (core.EXTENSIONS / LOCK / 'yoru.jpg').is_file():
                if strict:
                    raise ValueError('Choisis d’abord une image de verrouillage.')
                continue
            core.set_extension(extension, values[name])
    if 'hover_scale' in values and core.FLOURISH in extensions:
        settings = core.settings_for(core.FLOURISH, FLOURISH_SCHEMA)
        core.checked(settings.set_string('motion-profile', 'custom'), 'le profil du survol')
        core.checked(settings.set_boolean('custom-hover-enabled', True), 'le survol du dock')
        core.checked(settings.set_double('custom-hover-scale', values['hover_scale'] / 100), 'le zoom au survol')


def prepare_extensions():
    resources, destination = core.DATA / 'ressources', core.EXTENSIONS
    import json
    version = subprocess.run(['gnome-shell', '--version'], check=True, capture_output=True, text=True).stdout
    match = re.search(r'GNOME Shell\s+(\d+)', version)
    major = match[1] if match else ''
    installed = []
    destination.mkdir(parents=True, exist_ok=True)
    for folder in sorted((resources / 'extensions').iterdir()):
        info = json.loads((folder / 'metadata.json').read_text())
        if major not in [value.split('.')[0] for value in info.get('shell-version', [])]:
            continue
        target = destination / folder.name
        if target.exists() or target.is_symlink():
            continue
        with tempfile.TemporaryDirectory(dir=destination, prefix='.atelier-extension-') as scratch:
            staging = Path(scratch) / folder.name
            shutil.copytree(folder, staging)
            schemas = staging / 'schemas'
            if schemas.is_dir() and list(schemas.glob('*.gschema.xml')):
                subprocess.run(['glib-compile-schemas', str(schemas)], check=True)
            renderer = staging / 'renderer/renderer.js'
            if renderer.is_file():
                renderer.chmod(renderer.stat().st_mode | stat.S_IXUSR)
            staging.rename(target)
        installed.append(info['name'])
    return installed



def import_cursor_theme(source):
    source = Path(source).resolve(strict=True)
    if source.is_file() and source.suffix.lower() == '.zip':
        return import_cursor_pack(source)
    cursors = source / 'cursors'
    if not cursors.is_dir() or not (source / 'index.theme').is_file():
        raise ValueError('Choisis le dossier d’un thème de curseur Linux avec index.theme et cursors.')
    name = source.name
    if not name or name == 'default' or any(ord(char) < 32 or char in '[]' for char in name):
        raise ValueError('Ce nom de thème est réservé ou incompatible.')
    for item in source.rglob('*'):
        if item.is_symlink() and (Path(item.readlink()).is_absolute() or not item.resolve().is_relative_to(source)):
            raise ValueError('Le dossier contient un lien vers un fichier extérieur au thème.')
    target = core.HOME / '.local/share/icons' / name
    if target.exists() or target.is_symlink():
        raise ValueError('Ce thème de curseur existe déjà dans ton compte.')
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix='.atelier-curseur-') as scratch:
        working = Path(scratch) / name
        shutil.copytree(source, working, symlinks=True)
        working.rename(target)
    return name


def import_cursor_files(paths):
    files = list(dict.fromkeys(Path(path).resolve(strict=True) for path in paths))
    if not files:
        raise ValueError('Sélectionne au moins un fichier de curseur.')
    if len(files) == 1:
        source = files[0]
        if source.is_dir():
            return [import_cursor_theme(source)]
        if source.suffix.lower() == '.zip':
            return import_cursor_pack(source, return_names=True)
    if any(not path.is_file() for path in files):
        raise ValueError('Choisis un dossier seul ou une sélection de fichiers.')
    if len(files) > 120 or sum(path.stat().st_size for path in files) > 300 * 1024 * 1024:
        raise ValueError('La sélection dépasse la taille maximale pour un pack de curseurs.')
    with tempfile.TemporaryDirectory(prefix='atelier-curseur-fichiers-') as scratch:
        name = files[0].stem if len(files) == 1 else 'Curseurs importés'
        name = re.sub(r'[\[\]\x00-\x1f]', '-', name).strip() or 'Curseur importé'
        if name == 'default':
            name = 'Curseur importé'
        base = name
        counter = 2
        icons = core.HOME / '.local/share/icons'
        while (icons / name).exists() or (icons / name).is_symlink():
            name = f'{base} {counter}'
            counter += 1
        theme = Path(scratch) / name
        if all(path.suffix.lower() in ('.cur', '.ani') for path in files):
            from windows_cursors import convert_pack
            convert_pack(files, theme)
        else:
            cursors = theme / 'cursors'
            cursors.mkdir(parents=True)
            for path in files:
                with path.open('rb') as cursor:
                    if cursor.read(4) != b'Xcur':
                        raise ValueError(f'Format de curseur non reconnu · {path.name}. Sépare les ZIP et les fichiers Windows des fichiers XCursor.')
                target_name = path.stem if path.suffix.lower() == '.xcursor' else path.name
                if len(files) == 1:
                    target_name = 'left_ptr'
                shutil.copyfile(path, cursors / target_name)
            if not (cursors / 'left_ptr').exists():
                pointer = next((name for name in ('default', 'arrow', 'top_left_arrow')
                                if (cursors / name).is_file()), None)
                if pointer is None:
                    raise ValueError('Ajoute le fichier left_ptr ou sélectionne un seul curseur.')
                (cursors / 'left_ptr').symlink_to(pointer)
            for alias in ('default', 'arrow', 'top_left_arrow'):
                if not (cursors / alias).exists():
                    (cursors / alias).symlink_to('left_ptr')
            (theme / 'index.theme').write_text(f'[Icon Theme]\nName={name}\nInherits=Yaru\n')
        return [import_cursor_theme(theme)]


def _is_generated_windows_cursor_theme(path):
    """Only replace themes whose generated layout is unmistakably ours."""
    if path.is_symlink() or not path.is_dir():
        return False
    index = path / 'index.theme'
    cursors = path / 'cursors'
    if not index.is_file() or not cursors.is_dir():
        return False
    try:
        metadata = index.read_text()
        if not (metadata.startswith(f'[Icon Theme]\nName={path.name}\nInherits=Yaru\n') and
                metadata[len(f'[Icon Theme]\nName={path.name}\nInherits=Yaru\n'):].strip()
                in ('', '# AtelierWindowsCursorTheme=1')):
            return False
        aliases = {alias: first for _, names in core.CURSOR_ROLES.values()
                   for first, *extra in (names,) for alias in extra}
        allowed = {name for _, names in core.CURSOR_ROLES.values() for name in names}
        entries = list(cursors.iterdir())
        if not any(item.name == 'left_ptr' and not item.is_symlink() for item in entries):
            return False
        for item in entries:
            if item.name not in allowed:
                return False
            if item.is_symlink():
                if item.readlink().is_absolute() or aliases.get(item.name) != item.readlink().as_posix():
                    return False
            elif not item.is_file() or item.read_bytes()[:4] != b'Xcur':
                return False
        return True
    except (OSError, UnicodeError):
        return False


def _install_converted_cursor_theme(theme, icon_root):
    name = theme.name
    cursors = theme / 'cursors'
    index = 2
    while (icon_root / name).exists() or (icon_root / name).is_symlink():
        existing = icon_root / name
        old_cursors = existing / 'cursors'
        if (not existing.is_symlink() and old_cursors.is_dir()
                and {file.name for file in cursors.iterdir()} == {file.name for file in old_cursors.iterdir()}
                and all(filecmp.cmp(file, old_cursors / file.name, shallow=False)
                        for file in cursors.iterdir())):
            return name
        if name == theme.name and _is_generated_windows_cursor_theme(existing):
            scratch = icon_root / '.atelier-replace-cursor'
            if scratch.exists():
                shutil.rmtree(scratch)
            scratch.mkdir()
            replacement = scratch / 'replacement'
            shutil.copytree(theme, replacement, symlinks=True)
            backup = scratch / 'previous'
            try:
                existing.rename(backup)
                replacement.rename(existing)
            except OSError:
                if backup.exists() and not existing.exists():
                    backup.rename(existing)
                raise
            finally:
                shutil.rmtree(scratch, ignore_errors=True)
            return name
        name = f'{theme.name} {index}'
        index += 1
    if name != theme.name:
        theme = theme.rename(theme.parent / name)
    core.atomic_text(theme / 'index.theme',
                     f'[Icon Theme]\nName={name}\nInherits=Yaru\n# AtelierWindowsCursorTheme=1\n')
    return import_cursor_theme(theme)


def import_cursor_pack(source, *, return_names=False):
    source = Path(source).resolve(strict=True)
    if source.suffix.lower() != '.zip' or not zipfile.is_zipfile(source):
        raise ValueError('Choisis une archive ZIP de curseurs lisible.')
    icon_root = core.HOME / '.local/share/icons'
    icon_root.mkdir(parents=True, exist_ok=True)
    installed = []
    with zipfile.ZipFile(source) as archive:
        members = archive.infolist()
        expanded = sum(member.file_size for member in members)
        if len(members) > 4000 or expanded > 300 * 1024 * 1024 or 2 * expanded > shutil.disk_usage(icon_root).free:
            raise ValueError('Cette archive dépasse la limite de taille pour un pack de curseurs.')
        for member in members:
            path = Path(member.filename.replace('\\', '/'))
            if ('\\' in member.filename or path.is_absolute() or '..' in path.parts
                    or stat.S_ISLNK(member.external_attr >> 16)):
                raise ValueError('L’archive contient un chemin ou un lien incompatible.')
        with tempfile.TemporaryDirectory(dir=icon_root, prefix='.atelier-pack-') as scratch:
            unpacked = Path(scratch) / 'pack'
            unpacked.mkdir()
            archive.extractall(unpacked)
            themes = sorted((index.parent for index in unpacked.rglob('index.theme')
                             if (index.parent / 'cursors').is_dir()), key=lambda path: len(path.parts))
            selected = []
            for theme in themes:
                if not any(theme == parent or theme.is_relative_to(parent) for parent in selected):
                    selected.append(theme)
            if not selected:
                files = [file for file in unpacked.rglob('*')
                         if file.is_file() and file.suffix.lower() in ('.ani', '.cur')]
                if not files:
                    raise ValueError('Le ZIP ne contient ni thème XCursor ni curseur Windows ANI ou CUR.')
                from windows_cursors import convert_pack
                groups = {}
                for file in sorted(files):
                    groups.setdefault(file.parent, []).append(file)
                stage = Path(scratch) / 'conversion'
                for parent, cursors in groups.items():
                    name = source.stem if parent == unpacked else parent.name
                    if any(ord(char) < 32 or char in '[]' for char in name) or name == 'default':
                        raise ValueError('Nom du pack de curseurs incompatible.')
                    converted = stage / name
                    if converted.exists():
                        variant = parent.parent.name if parent.parent != unpacked else 'variante'
                        if any(ord(char) < 32 or char in '[]' for char in variant):
                            variant = 'variante'
                        converted = stage / f'{name} ({variant})'
                        if converted.exists():
                            raise ValueError(f'Plusieurs variantes du ZIP portent le nom {name}.')
                    convert_pack(cursors, converted)
                    selected.append(converted)
                for theme in selected:
                    installed.append(_install_converted_cursor_theme(theme, icon_root))
                return installed if return_names else ', '.join(installed)
            names = [theme.name for theme in selected]
            if len(names) != len(set(names)):
                raise ValueError('Le pack contient plusieurs thèmes qui portent le même nom de dossier.')
            existing = [name for name in names if (icon_root / name).exists() or (icon_root / name).is_symlink()]
            if existing:
                raise ValueError('Ces thèmes existent déjà dans ton compte : ' + ', '.join(existing))
            for theme in selected:
                if not (theme / 'index.theme').is_file():
                    raise ValueError('Un thème du pack ne possède plus son fichier index.theme.')
                for item in theme.rglob('*'):
                    if item.is_symlink() and (Path(item.readlink()).is_absolute() or
                                              not item.resolve().is_relative_to(theme)):
                        raise ValueError('Le pack contient un lien vers un fichier extérieur à un thème.')
            for theme in selected:
                installed.append(import_cursor_theme(theme))
    return installed if return_names else ', '.join(installed)


def health_report():
    prefs = core.load()
    entries = core.all_wallpapers(prefs)
    issues = []
    for item in entries:
        path = core.asset_path(item)
        try:
            if item['kind'] == 'engine':
                core.scene_project(path)
            elif not path.is_file():
                raise ValueError('Fichier absent')
        except (OSError, ValueError, TypeError, AttributeError) as error:
            issues.append(f'• {item["name"]} · {error}')
    lines = [f'Bibliothèque · {len(entries) - len(issues)} sur {len(entries)} fonds avec fichiers présents', *issues]
    for key in core.MODE_WALLPAPERS.values():
        if prefs.get(key) and not any(x['id'] == prefs[key] for x in entries):
            lines.append('• Association introuvable pour le mode ' + ('animé' if key == 'animated_wallpaper' else 'sérieux'))
    if prefs.get('engine_assets') and not Path(prefs['engine_assets']).is_dir():
        lines.append('• Ressources Wallpaper Engine introuvables')
    folder = special_directory('desktop')
    lines.append('\nRaccourcis du Bureau')
    launchers = [(folder / data[0], code, data[1]) for code, data in SHORTCUTS.items()]
    for path, code, name in launchers + extra_shortcuts():
        lines.append(f'• {name} · {shortcut_status(path, code)}')
    lines.append(f'\nProfils Firefox détectés · {len(firefox_profiles())}')
    return '\n'.join(lines)
