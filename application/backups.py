import json
import re
import shutil
import stat
import subprocess
import tempfile
import uuid
from datetime import datetime
from pathlib import Path

from gi.repository import Gio, GLib

import atelier as core
import desktop_tools as desktop

AREAS = {
    'desktop': 'Bureau, couleurs, dock et animations',
    'wallpapers': 'Fonds d’écran et associations aux modes',
    'firefox': 'Firefox et son image d’accueil',
    'terminal': 'Kitty et curseur',
    'shortcuts': 'Raccourcis du Bureau',
}
PREFS = {
    'desktop': ('animated_appearance', 'colors', 'menu_opacity', 'dock_opacity', 'effect', 'duration', 'motion', 'dock_hover',
                'desktop_options'),
    'wallpapers': ('animated_wallpaper', 'fixed_wallpaper', 'fixed_layout', 'last_wallpaper', 'default_background',
                   'engine_assets', 'resume_engine', 'favorites', 'wallpaper_names'),
    'terminal': ('cursor_role_sources', 'cursor_mix_theme'),
}
DOCK_KEYS = ('dock-position', 'dash-max-icon-size', 'transparency-mode', 'background-opacity', 'click-action',
             'show-mounts-network', 'custom-theme-customize-running-dots', 'custom-theme-running-dots-color')
EXTENSIONS = (core.THEME, core.FLOURISH, core.BMW, desktop.GENIE, desktop.CLOCK, desktop.LOCK)
FIREFOX_CSS = ('verre-fume-interface.css', 'verre-fume-accueil.css')
KITTY_FILES = ('kitty.conf', 'atelier.conf', 'madoka-theme.conf', 'atelier-fond.png', 'madoka-background.png',
               'kyubey-blink.gif', 'kyubey-animation-off', 'madoka-bash.sh')


def root():
    return core.DATA / 'sauvegardes'


def config_paths(area):
    if area == 'desktop':
        return {
            'gtk3.css': core.HOME / '.config/gtk-3.0/verre-fume.css',
            'gtk4.css': core.HOME / '.config/gtk-4.0/verre-fume.css',
            'gnome.css': core.EXTENSIONS / core.THEME / 'stylesheet.css',
            'verrouillage.jpg': core.EXTENSIONS / desktop.LOCK / 'yoru.jpg',
        }
    if area == 'terminal':
        return {name: core.HOME / '.config/kitty' / name for name in KITTY_FILES}
    return {}


def copy_optional(source, destination):
    if source and source.is_file():
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        return True
    return False


def replace_file(source, destination):
    if not source.is_file():
        return False
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as output:
        temporary = Path(output.name)
    try:
        shutil.copyfile(source, temporary)
        if destination.exists():
            temporary.chmod(stat.S_IMODE(destination.stat().st_mode))
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    return True


def uuid_folder(identifier):
    return isinstance(identifier, str) and re.fullmatch(r'[0-9a-f]{32}', identifier) is not None


def load_manifest(identifier):
    if not uuid_folder(identifier):
        raise ValueError('Identifiant de sauvegarde invalide.')
    path = root() / identifier
    manifest = json.loads((path / 'sauvegarde.json').read_text())
    if (manifest.get('version') != 1 or manifest.get('id') != identifier
            or not isinstance(manifest.get('name'), str) or not isinstance(manifest.get('created'), str)):
        raise ValueError('Cette sauvegarde n’est pas reconnue.')
    datetime.fromisoformat(manifest['created'])
    return path, manifest


def list_backups():
    snapshots = []
    for path in root().glob('*/sauvegarde.json'):
        try:
            _, manifest = load_manifest(path.parent.name)
        except (OSError, ValueError):
            continue
        snapshots.append(manifest)
    return sorted(snapshots, key=lambda entry: (entry['created'], entry['id']), reverse=True)


def values(settings, keys):
    if settings is None:
        return {}
    return {key: settings.get_value(key).unpack() for key in keys}


def desktop_state():
    interface = Gio.Settings.new('org.gnome.desktop.interface')
    dock = desktop.settings_if_available(core.SCHEMA_DOCK)
    active = core.active_extensions()
    zoom = None
    if core.FLOURISH in desktop.installed_extensions():
        gsettings = core.settings_for(core.FLOURISH, desktop.FLOURISH_SCHEMA)
        zoom = gsettings.get_double('custom-hover-scale')
    return {
        'interface': values(interface, (*desktop.PANEL, 'enable-animations')),
        'dock': values(dock, DOCK_KEYS),
        'extensions': sorted(active.intersection(EXTENSIONS)),
        'glass': core.THEME in active or has_glass_import(),
        'zoom': zoom,
        'mode': core.current_mode(),
        'files': [path.exists() for path in desktop.file_extras()],
    }


def has_glass_import():
    path = core.HOME / '.config/gtk-4.0/gtk.css'
    return path.is_file() and '@import url("verre-fume.css");' in path.read_text()


def desktop_entries():
    folder = desktop.special_directory('desktop')
    builtins = [{'action': code, 'path': data[0]} for code, data in desktop.SHORTCUTS.items()
                if desktop.owned_shortcut(folder / data[0], code)]
    extra = [{'action': code, 'path': path.name, 'name': name}
             for path, code, name in desktop.extra_shortcuts()]
    return builtins + extra


def saved_firefox_path(name):
    candidates = [profile / 'chrome' / name for profile in desktop.firefox_profiles()]
    candidates = [path for path in candidates if path.is_file()]
    if candidates:
        return max(candidates, key=lambda path: path.stat().st_mtime)
    return core.DATA / 'ressources/firefox' / name


def capture_firefox(path):
    for name in FIREFOX_CSS:
        copy_optional(saved_firefox_path(name), path / name)
    copy_optional(desktop.firefox_image_source(), path / 'accueil.png')
    return {'enabled': desktop.firefox_theme_active(), 'image': desktop.firefox_image_active(),
            'styles': core.load().get('firefox_styles', {})}


def capture_wallpapers(path, prefs, include_files):
    entries = []
    for item in prefs.get('library', []):
        identifier = item.get('id')
        if not uuid_folder(identifier):
            continue
        folder = core.LIBRARY / identifier
        source = core.asset_path(item)
        if not source.exists() or not source.resolve().is_relative_to(folder.resolve()):
            continue
        relative = source.resolve().relative_to(folder.resolve())
        entries.append(dict(item, path=str(relative)))
        if include_files:
            shutil.copytree(folder, path / 'fonds' / identifier, symlinks=False,
                            ignore=lambda base, names: [name for name in names if (Path(base) / name).is_symlink()])
    if include_files:
        for item in core.BUILTINS:
            if item['kind'] == 'video':
                file = core.asset_path(item)
                copy_optional(file, path / 'vidéos' / file.name)
        for name in ('back.png', 'back2.png', 'yoru.png'):
            copy_optional(core.EXTENSIONS / core.YORU / name, path / 'parallaxe' / name)
        current = core.current_background()
        for key in ('picture-uri', 'picture-uri-dark'):
            uri = current.get(key)
            native = Gio.File.new_for_uri(uri).get_path() if uri else None
            if native and Path(native).suffix.lower() in core.IMAGE_SUFFIXES:
                copy_optional(Path(native), path / 'fixe' / (key + Path(native).suffix.lower()))
    return {'settings': core.current_background(), 'items': entries}


def save_backup(name, *, include_files=False, checkpoint=False):
    name = ' '.join(name.split())
    if not name or len(name) > 80:
        raise ValueError('Donne un nom de 1 à 80 caractères à la sauvegarde.')
    identifier = uuid.uuid4().hex
    root().mkdir(parents=True, exist_ok=True)
    with core.wallpaper_lock(), tempfile.TemporaryDirectory(dir=root(), prefix='.préparation-') as scratch:
        path = Path(scratch) / identifier
        path.mkdir()
        prefs = core.load()
        manifest = {
            'version': 1, 'id': identifier, 'name': name, 'created': datetime.now().astimezone().isoformat(),
            'include_files': bool(include_files), 'checkpoint': bool(checkpoint), 'prefs': {key: prefs[key] for keys in PREFS.values()
                                                          for key in keys if key in prefs},
            'desktop': desktop_state(), 'shortcuts': desktop_entries(),
        }
        for area in ('desktop', 'terminal'):
            for key, file in config_paths(area).items():
                copy_optional(file, path / area / key)
        manifest['firefox'] = capture_firefox(path / 'firefox')
        manifest['wallpapers'] = capture_wallpapers(path / 'wallpapers', prefs, include_files)
        cursor = Gio.Settings.new('org.gnome.desktop.interface')
        theme = cursor.get_string('cursor-theme')
        manifest['terminal'] = {'cursor': theme, 'cursor_size': cursor.get_int('cursor-size'),
                                'kitty': core.kitty_values()}
        if include_files and Path(theme).name == theme and theme != 'default':
            theme_path = core.HOME / '.local/share/icons' / theme
            if (theme_path / 'cursors').is_dir():
                shutil.copytree(theme_path, path / 'terminal/curseur' / theme, symlinks=True)
        core.atomic_text(path / 'sauvegarde.json', json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
        path.rename(root() / identifier)
    return manifest


def restore_settings(settings, saved, allowed):
    if settings is None:
        return
    settings.delay()
    try:
        for key in allowed:
            if key in saved:
                typ = settings.get_value(key).get_type_string()
                if not settings.set_value(key, GLib.Variant(typ, saved[key])):
                    raise ValueError(f'Impossible de réappliquer {key}.')
    except Exception:
        settings.revert()
        raise
    settings.apply()
    Gio.Settings.sync()


def restore_prefs(prefs, manifest, area):
    previous = manifest.get('prefs', {})
    for key in PREFS.get(area, ()):
        if key in previous:
            prefs[key] = previous[key]
        else:
            prefs.pop(key, None)


def restore_desktop(path, manifest, prefs):
    current = manifest['desktop']
    existing = desktop.installed_extensions()
    active = core.active_extensions()
    for name, file in config_paths('desktop').items():
        if name == 'gnome.css' and core.THEME not in existing:
            continue
        replace_file(path / 'desktop' / name, file)
    desktop.apply_glass(current['glass'], existing)
    restore_settings(Gio.Settings.new('org.gnome.desktop.interface'), current['interface'],
                     (*desktop.PANEL, 'enable-animations'))
    restore_settings(desktop.settings_if_available(core.SCHEMA_DOCK), current['dock'], DOCK_KEYS)
    if current.get('zoom') is not None and core.FLOURISH in existing:
        flourish = core.settings_for(core.FLOURISH, desktop.FLOURISH_SCHEMA)
        core.checked(flourish.set_double('custom-hover-scale', current['zoom']), 'le zoom des icônes')
    for extension in EXTENSIONS:
        if extension in existing:
            enabled = extension in current['extensions']
            if enabled and extension == core.BMW and prefs.get('effect', 'native') != 'native':
                core.apply_effect(prefs['effect'], prefs.get('duration', 210))
            else:
                if enabled and extension == core.THEME and extension in active:
                    core.set_extension(extension, False)
                core.set_extension(extension, enabled)
    desktop.apply_file_extras(*current['files'])
    mode = current.get('mode')
    if mode in core.MODE_LABELS:
        from mode_entry import terminal_setup
        terminal_setup(mode == 'anime')
        core.atomic_text(core.DATA / 'mode-actif', mode + '\n')


def relative_to_backup(item):
    path = Path(item['path'])
    if path.is_absolute() or '..' in path.parts or path == Path('.'):
        raise ValueError('Chemin de fond invalide dans cette sauvegarde.')
    return path


def restore_wallpapers(path, manifest, prefs):
    saved = manifest['wallpapers']
    base = path / 'wallpapers'
    items = {entry['id']: entry for entry in prefs.get('library', [])}
    for entry in saved['items']:
        identifier = entry.get('id')
        if not uuid_folder(identifier):
            continue
        target = core.LIBRARY / identifier
        stored = base / 'fonds' / identifier
        trash = core.DATA / 'corbeille' / identifier
        relative = relative_to_backup(entry)
        if not target.exists() and trash.is_dir() and (trash / relative).exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            trash.rename(target)
        if not target.exists() and stored.is_dir():
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=target.parent, prefix='.restauration-') as scratch:
                copy = Path(scratch) / identifier
                shutil.copytree(stored, copy)
                copy.rename(target)
        file = target / relative
        if file.exists():
            items[identifier] = dict(entry, path=str(file))
    prefs['library'] = list(items.values())
    prefs['trash'] = [entry for entry in prefs.get('trash', []) if entry['id'] not in items]
    for item in core.BUILTINS:
        if item['kind'] == 'video':
            file = core.asset_path(item)
            if not file.exists():
                replace_file(base / 'vidéos' / file.name, file)
    for name in ('back.png', 'back2.png', 'yoru.png'):
        destination = core.EXTENSIONS / core.YORU / name
        if destination.parent.is_dir() and not destination.exists():
            replace_file(base / 'parallaxe' / name, destination)
    choices = {entry['id']: entry for entry in core.all_wallpapers(prefs) if core.asset_path(entry).exists()}
    for key in ('animated_wallpaper', 'fixed_wallpaper', 'last_wallpaper'):
        if prefs.get(key) not in choices:
            prefs.pop(key, None)
    if preferences_path := prefs.get('engine_assets'):
        if not Path(preferences_path).is_dir():
            prefs.pop('engine_assets', None)
    background = dict(saved['settings'])
    for key in ('picture-uri', 'picture-uri-dark'):
        uri = background.get(key)
        local = Gio.File.new_for_uri(uri).get_path() if uri else None
        if local and not Path(local).is_file():
            fallback = next(iter((base / 'fixe').glob(key + '.*')), None)
            if fallback:
                recovery = core.DATA / 'fonds-fixes-restaurés' / manifest['id'] / fallback.name
                replace_file(fallback, recovery)
                background[key] = recovery.as_uri()
            else:
                background[key] = core.default_fixed_background()[key]
    default = prefs.get('default_background')
    if default:
        for key in ('picture-uri', 'picture-uri-dark'):
            uri = default.get(key)
            local = Gio.File.new_for_uri(uri).get_path() if uri else None
            if local and not Path(local).is_file():
                default[key] = background[key]
    mode = core.current_mode()
    item = choices.get(prefs.get(core.MODE_WALLPAPERS[mode]))
    if item is None and mode == manifest['desktop'].get('mode'):
        item = choices.get(prefs.get('last_wallpaper'))
    if item and mode == 'serieux' and item['kind'] != 'image':
        item = None
    if item:
        prefs['last_wallpaper'] = item['id']
    else:
        prefs.pop('last_wallpaper', None)
    # Keep recovered files indexed even if an optional player fails to start.
    core.save(prefs)
    core.set_fixed_background(background)
    if item:
        core.show_wallpaper(item, prefs)
    else:
        core.close_other_wallpaper_players('image')
    return len(items)


def put_firefox(path, *, enable, image, require_profiles=False):
    profiles = desktop.firefox_profiles()
    if require_profiles and not profiles:
        raise ValueError('Ouvre Firefox une première fois pour créer son profil.')
    for name in FIREFOX_CSS:
        saved = path / name
        if saved.is_file():
            template = core.DATA / 'ressources/firefox' / name
            replace_file(saved, template)
            for profile in profiles:
                replace_file(saved, profile / 'chrome' / name)
    replace_file(path / 'accueil.png', core.DATA / 'image-accueil-firefox.png')
    desktop.apply_firefox(enable, require_profiles=require_profiles)
    if profiles:
        desktop.set_firefox_image_visible(image and desktop.firefox_image_source() is not None)
    return len(profiles)


def repair_firefox():
    profiles = desktop.firefox_profiles()
    if not profiles:
        raise ValueError('Ouvre Firefox une première fois pour créer son profil.')
    fallback = None
    for manifest in list_backups():
        if manifest.get('checkpoint'):
            continue
        directory = root() / manifest['id'] / 'firefox'
        if any((directory / css).is_file() for css in FIREFOX_CSS):
            fallback = directory, manifest['firefox']
            break
    desired = core.DATA / 'image-firefox-active'
    show = desktop.firefox_image_active() or bool(fallback and fallback[1]['image'])
    if desired.is_file():
        show = desired.read_text().strip() == 'oui'
    with tempfile.TemporaryDirectory(prefix='atelier-firefox-réparation-') as scratch:
        staging = Path(scratch)
        for css in FIREFOX_CSS:
            existing = [profile / 'chrome' / css for profile in profiles if (profile / 'chrome' / css).is_file()]
            if existing:
                selected = max(existing, key=lambda file: file.stat().st_mtime)
            elif fallback and (fallback[0] / css).is_file():
                selected = fallback[0] / css
            else:
                selected = core.DATA / 'ressources/firefox' / css
            copy_optional(selected, staging / css)
        image = desktop.firefox_image_source()
        if image is None and fallback:
            image = fallback[0] / 'accueil.png'
        copy_optional(image, staging / 'accueil.png')
        count = put_firefox(staging, enable=True, image=show, require_profiles=True)
        if style := core.load().get('firefox_styles', {}).get(core.current_mode()):
            desktop.apply_firefox_style(style, require_profiles=True)
    with core.wallpaper_lock():
        prefs = core.load()
        prefs.setdefault('desktop_options', {}).setdefault(core.current_mode(), {})['firefox'] = True
        core.save(prefs)
    return count


def restore_terminal(path, manifest):
    for name, target in config_paths('terminal').items():
        replace_file(path / 'terminal' / name, target)
    off = core.HOME / '.config/kitty/kyubey-animation-off'
    if not (path / 'terminal/kyubey-animation-off').exists() and off.is_file():
        off.unlink()
    state = manifest['terminal']
    theme = state['cursor']
    bundled = path / 'terminal/curseur' / theme
    if theme not in core.cursor_themes() and Path(theme).name == theme and bundled.is_dir():
        desktop.import_cursor_theme(bundled)
    if theme in core.cursor_themes():
        core.apply_cursor(theme, state['cursor_size'])
    core.apply_kitty(state['kitty'])


def restore_shortcuts(manifest):
    folder = desktop.special_directory('desktop')
    for item in manifest['shortcuts']:
        action, name = item['action'], item['path']
        if action not in desktop.ACTIONS or Path(name).name != name or not name.endswith('.desktop'):
            continue
        if name != desktop.ACTIONS[action][0] and not name.startswith('atelier-action-'):
            continue
        desktop.ensure_shortcut(action, path=folder / name, name=item.get('name'))


def restore_backup(identifier, areas):
    path, manifest = load_manifest(identifier)
    selected = set(areas).intersection(AREAS, manifest.get('areas', AREAS))
    if not selected:
        raise ValueError('Sélectionne au moins une catégorie à restaurer.')
    save_backup('Avant restauration', checkpoint=True)
    completed, errors = [], []
    with core.wallpaper_lock():
        for area in AREAS:
            if area not in selected:
                continue
            prefs = core.load()
            restore_prefs(prefs, manifest, area)
            try:
                if area == 'desktop':
                    restore_desktop(path, manifest, prefs)
                elif area == 'wallpapers':
                    restore_wallpapers(path, manifest, prefs)
                elif area == 'firefox':
                    put_firefox(path / 'firefox', enable=manifest['firefox']['enabled'],
                                image=manifest['firefox']['image'])
                    styles = manifest['firefox'].get('styles', {})
                    if style := styles.get(core.current_mode()):
                        desktop.apply_firefox_style(style)
                    prefs['firefox_styles'] = styles
                    core.save(prefs)
                elif area == 'terminal':
                    restore_terminal(path, manifest)
                else:
                    restore_shortcuts(manifest)
                if area in PREFS:
                    core.save(prefs)
            except (OSError, ValueError, RuntimeError, GLib.Error, subprocess.SubprocessError) as error:
                errors.append(f'{AREAS[area]} · {error}')
            else:
                completed.append(AREAS[area])
    return completed, errors
