#!/usr/bin/python3
import argparse
import configparser
from contextlib import contextmanager
import fcntl
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import zipfile
from pathlib import Path, PurePosixPath

from gi.repository import Gio, GLib

HOME = Path.home()
DATA = HOME / '.local/share/atelier-bureau'
LIBRARY = DATA / 'fonds'
PREFERENCES = DATA / 'preferences.json'
EXTENSIONS = HOME / '.local/share/gnome-shell/extensions'
THEME = 'madoka-apparence@local'
YORU = 'yoru-parallax@local'
HANABI = 'hanabi-extension@jeffshee.github.io'
ENGINE = 'linux-wallpaperengine@wallpaperenginelover.github.io'
FLOURISH = 'flourish@orsso.github.io'
BMW = 'burn-my-windows@schneegans.github.com'
ENGINE_BIN = HOME / '.local/opt/linux-wallpaperengine/linux-wallpaperengine'
ENGINE_UNIT = 'atelier-fond-engine.service'
MODE = HOME / '.local/bin/mode-bureau'
IMAGE_SUFFIXES = {'.png', '.jpg', '.jpeg', '.webp', '.avif', '.bmp', '.svg'}
VIDEO_SUFFIXES = {'.mp4', '.webm', '.mkv', '.mov', '.m4v'}
KINDS = {'image': 'Image fixe', 'video': 'Vidéo', 'engine': 'Wallpaper Engine', 'yoru': 'Parallaxe'}
CURSOR_ROLES = {
    'normal': ('Pointeur normal', ('left_ptr', 'default', 'arrow', 'top_left_arrow', 'right_ptr', 'icon', 'target')),
    'link': ('Lien et sélection', ('hand2', 'hand', 'hand1', 'pointer', 'link', 'pointing-hand', 'grab', 'openhand')),
    'text': ('Sélection de texte', ('xterm', 'ibeam', 'text', 'vertical-text')),
    'busy': ('Chargement', ('watch', 'wait', 'half-busy')),
    'progress': ('Chargement avec pointeur', ('left_ptr_watch', 'progress')),
    'help': ('Aide', ('question_arrow', 'help', 'whats_this', 'context-menu')),
    'move': ('Déplacement', ('fleur', 'move', 'size-all', 'size_all', 'closedhand', 'grabbing')),
    'resize_h': ('Redimensionnement horizontal', ('sb_h_double_arrow', 'ew-resize', 'e-resize', 'w-resize', 'col-resize')),
    'resize_v': ('Redimensionnement vertical', ('sb_v_double_arrow', 'ns-resize', 'n-resize', 's-resize', 'row-resize')),
    'resize_diag_a': ('Redimensionnement diagonal ↘', ('bd_double_arrow', 'nwse-resize', 'se-resize', 'nw-resize')),
    'resize_diag_b': ('Redimensionnement diagonal ↗', ('fd_double_arrow', 'nesw-resize', 'ne-resize', 'sw-resize')),
    'precision': ('Précision', ('crosshair', 'cross', 'tcross', 'cell', 'color-picker')),
    'forbidden': ('Action interdite', ('not-allowed', 'forbidden', 'no-drop', 'crossed_circle', 'X_cursor')),
}
CURSOR_MIX_PREFIX = 'Atelier-Mix-'
COLORS = {'panel': '#141414', 'menu': '#181818', 'text': '#f5f5f5',
          'accent': '#d7d7d7', 'dock': '#e2e2e2', 'files': '#161616',
          'firefox': '#191919'}
EFFECTS = {'native': 'GNOME — transitions natives', 'focus': 'Focus — fondu avec flou',
           'glide': 'Glide — glissement', 'pixelate': 'Pixelate — pixels',
           'apparition': 'Apparition — zoom et fondu', 'hexagon': 'Hexagone',
           'glitch': 'Glitch'}
SCHEMA_DOCK = 'org.gnome.shell.extensions.dash-to-dock'
SCHEMA_HANABI = 'io.github.jeffshee.hanabi-extension'
HANABI_BUS = 'io.github.jeffshee.HanabiRenderer'
MODE_LABELS = {'anime': 'mode animé', 'serieux': 'mode sérieux'}
MODE_WALLPAPERS = {'anime': 'animated_wallpaper', 'serieux': 'fixed_wallpaper'}
BUILTINS = [
    {'id': 'yoru', 'name': 'Yoru Bang interactif', 'kind': 'yoru'},
    *({'id': name, 'name': title, 'kind': 'video', 'path': str(HOME / '.local/share/backgrounds' / name)}
      for name, title in [('pochita-ed3.mp4', 'Pochita ED3'), ('bocchi-kessoku-enoshima.mp4', 'Bocchi — Enoshima'),
                          ('angel-devil-4k.mp4', 'Angel Devil'), ('yoru-bang-4k.mp4', 'Yoru Bang — vidéo')]),
]


def run(*arguments, check=True, timeout=15):
    result = subprocess.run(arguments, capture_output=True, text=True, timeout=timeout)
    if check and result.returncode:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip() or f'Échec de {arguments[0]}.')
    return result


def atomic_text(path, text):
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as out:
        temporary = Path(out.name)
        out.write(text)
    if path.exists():
        temporary.chmod(stat.S_IMODE(path.stat().st_mode))
    temporary.replace(path)


def load():
    return json.loads(PREFERENCES.read_text()) if PREFERENCES.exists() else {}


def save(prefs):
    DATA.mkdir(parents=True, exist_ok=True)
    atomic_text(PREFERENCES, json.dumps(prefs, ensure_ascii=False, indent=2) + '\n')


def checked(result, task):
    if not result:
        raise RuntimeError(f'Impossible de modifier {task}.')
    Gio.Settings.sync()


def schema_for(extension, schema):
    path = EXTENSIONS / extension / 'schemas'
    if not path.is_dir():
        raise RuntimeError(f'Les paramètres de {extension} sont introuvables.')
    source = Gio.SettingsSchemaSource.new_from_directory(str(path), Gio.SettingsSchemaSource.get_default(), False)
    definition = source.lookup(schema, True)
    if definition is None:
        raise RuntimeError(f'Le schéma {schema} est introuvable.')
    return definition


def settings_for(extension, schema):
    return Gio.Settings.new_full(schema_for(extension, schema), None, None)


def active_extensions():
    return set(run('gnome-extensions', 'list', '--active').stdout.splitlines())


def set_extension(extension, enabled):
    active = extension in active_extensions()
    shell = Gio.Settings.new('org.gnome.shell')
    configured = (extension in shell.get_strv('enabled-extensions') and
                  extension not in shell.get_strv('disabled-extensions'))
    if active == enabled and (enabled or not configured):
        return
    run('gnome-extensions', 'enable' if enabled else 'disable', extension)
    for _ in range(25):
        if (extension in active_extensions()) == enabled:
            return
        time.sleep(0.1)
    raise RuntimeError(f'GNOME n’a pas basculé {extension}. Vérifie son état dans Extensions.')


def require_extension(extension):
    if extension not in run('gnome-extensions', 'list').stdout.splitlines():
        raise RuntimeError(f'GNOME ne connaît pas encore {extension}. Vérifie son installation.')
    shell = Gio.Settings.new('org.gnome.shell')
    if shell.get_boolean('disable-user-extensions'):
        raise RuntimeError('Les extensions utilisateur sont désactivées dans GNOME.')


def all_wallpapers(prefs):
    stock = [
        item for item in BUILTINS
        if asset_path(item).is_file()
    ]
    background = prefs.get('default_background') or current_background()
    uri = background.get('picture-uri-dark') or background.get('picture-uri')
    if uri and (native := Gio.File.new_for_uri(uri).get_path()):
        if Path(native).suffix.lower() in IMAGE_SUFFIXES and Path(native).is_file():
            stock.append({'id': 'gnome-image', 'name': 'Fond fixe GNOME',
                          'kind': 'image', 'path': native})
    names = prefs.get('wallpaper_names', {})
    return [dict(item, name=names.get(item['id'], item['name'])) for item in stock] + prefs.get('library', [])


def asset_path(item):
    return Path(item['path']) if item.get('path') else EXTENSIONS / YORU / 'back.png'


def wallpaper_preview(item):
    path = asset_path(item)
    if item['kind'] in ('image', 'yoru'):
        return path if path.is_file() else None
    if item['kind'] == 'engine':
        try:
            project = json.loads((path / 'project.json').read_text())
            declared = project.get('preview') if isinstance(project, dict) else None
        except (OSError, ValueError):
            declared = None
        names = ('preview.jpg', 'preview.png', 'preview.jpeg', 'preview.webp', 'preview.gif')
        if isinstance(declared, str):
            names = (declared, *names)
        for name in names:
            candidate = path / name
            if (candidate.suffix.lower() in IMAGE_SUFFIXES | {'.gif'}
                    and candidate.resolve().is_relative_to(path.resolve())
                    and candidate.is_file()):
                return candidate
    return None


def file_kind(path):
    if path.is_dir():
        return 'engine'
    if path.suffix.lower() in IMAGE_SUFFIXES:
        return 'image'
    if path.suffix.lower() in VIDEO_SUFFIXES:
        return 'video'
    if path.suffix.lower() in ('.pkg', '.zip'):
        return 'engine'
    raise ValueError('Formats acceptés : images, vidéos, dossiers Wallpaper Engine, .pkg et .zip.')


def group_project_sources(paths):
    paths = list(dict.fromkeys(Path(path) for path in paths))
    roots = set()
    for path in paths:
        if path.is_dir() and (path / 'project.json').is_file():
            roots.add(path)
            continue
        if path.is_file() and path.suffix.lower() not in IMAGE_SUFFIXES | VIDEO_SUFFIXES | {'.zip'}:
            project = next((parent for parent in path.parents if (parent / 'project.json').is_file()), None)
            if project is not None:
                roots.add(project)
    grouped = [path for path in paths if not any(path == root or path.is_relative_to(root) for root in roots)]
    return list(dict.fromkeys([*grouped, *sorted(roots)]))


def unpack_scene(source, destination):
    if source.is_dir() or source.suffix.lower() == '.pkg':
        folder = source if source.is_dir() else source.parent
        if not (folder / 'project.json').is_file():
            raise ValueError('Sélectionne le dossier complet de la scène, avec project.json.')
        size = 0
        count = 0
        for entry in folder.rglob('*'):
            count += 1
            if count > 30_000:
                raise ValueError('Le dossier contient trop de fichiers pour être importé comme une scène.')
            if entry.is_symlink():
                raise ValueError(f'Le projet contient un lien symbolique non pris en charge : {entry.name}.')
            if entry.is_file():
                size += entry.stat().st_size
        if size > 4 * 1024**3 or size > shutil.disk_usage(destination).free:
            raise ValueError('Le projet dépasse la taille maximale ou l’espace disque disponible.')
        shutil.copytree(folder, destination, dirs_exist_ok=True)
        return destination
    with zipfile.ZipFile(source) as archive:
        members = archive.infolist()
        expanded = sum(member.file_size for member in members)
        if len(members) > 30_000 or expanded > 4 * 1024**3 or expanded > shutil.disk_usage(destination).free:
            raise ValueError('L’archive dépasse la taille maximale ou l’espace disque disponible.')
        for member in members:
            parts = PurePosixPath(member.filename)
            if parts.is_absolute() or '..' in parts.parts or stat.S_ISLNK(member.external_attr >> 16):
                raise ValueError('L’archive contient un chemin ou un lien incompatible.')
        # Some Workshop ZIP exporters omit the trailing slash on directory entries.
        parents = {parent for member in members for parent in PurePosixPath(member.filename).parents}
        for member in members:
            relative = PurePosixPath(member.filename)
            if member.is_dir() or (member.file_size == 0 and
                                   (relative in parents or stat.S_ISDIR(member.external_attr >> 16))):
                (destination / relative).mkdir(parents=True, exist_ok=True)
            else:
                archive.extract(member, destination)
    projects = sorted(destination.rglob('project.json'))
    if len(projects) != 1:
        raise ValueError('L’archive doit contenir un projet Wallpaper Engine identifiable.')
    return projects[0].parent


def scene_project(folder):
    project = json.loads((folder / 'project.json').read_text())
    kind = project.get('type', '').lower()
    if kind not in ('scene', 'web', 'video'):
        raise ValueError('Ce type de projet Wallpaper Engine ne peut pas être lancé ici.')
    relative = Path(project.get('file', ''))
    if relative.is_absolute() or '..' in relative.parts or relative == Path('.'):
        raise ValueError('Le chemin du fond dans project.json est invalide.')
    actual = folder / relative
    if not actual.is_file():
        if kind != 'scene' or not (folder / 'scene.pkg').is_file():
            raise ValueError(f'Le fichier principal du projet est introuvable : {relative}.')
    return project, actual


def import_wallpaper(source, *, still_of=None, source_url=None):
    source = source.resolve(strict=True)
    kind = file_kind(source)
    identifier = uuid.uuid4().hex
    LIBRARY.mkdir(parents=True, exist_ok=True)
    final = LIBRARY / identifier
    with tempfile.TemporaryDirectory(dir=LIBRARY, prefix='.import-') as scratch:
        working = Path(scratch) / 'contenu'
        working.mkdir()
        name = source.stem
        if kind == 'engine':
            item = unpack_scene(source, working)
            project, actual = scene_project(item)
            name = project.get('title') or name
            if project['type'].lower() == 'video':
                item, kind = actual, 'video'
        else:
            item = working / source.name
            shutil.copy2(source, item)
        if kind == 'image':
            import gi
            gi.require_version('GdkPixbuf', '2.0')
            from gi.repository import GdkPixbuf
            if GdkPixbuf.Pixbuf.get_file_info(str(item))[0] is None:
                raise ValueError('GNOME ne reconnaît pas cette image.')
        if kind == 'video':
            video = run('ffprobe', '-v', 'error', '-select_streams', 'v:0',
                        '-show_entries', 'stream=codec_name', '-of', 'csv=p=0', str(item))
            if not video.stdout.strip():
                raise ValueError('Ce fichier ne contient pas de piste vidéo.')
        relative = item.relative_to(working)
        working.rename(final)
    entry = {'id': identifier, 'name': name, 'kind': kind, 'path': str(final / relative)}
    if still_of:
        entry.update(name=f'{still_of["name"]} — image fixe', still_of=still_of['id'])
    if source_url:
        entry['source_url'] = source_url
    try:
        with wallpaper_lock():
            prefs = load()
            prefs.setdefault('library', []).append(entry)
            save(prefs)
    except OSError:
        Gio.File.new_for_path(str(final)).trash(None)
        raise
    return entry


def still_wallpaper(item, prefs):
    if item['kind'] == 'image':
        return item
    for still in prefs.get('library', []):
        if still.get('still_of') == item['id'] and asset_path(still).is_file():
            return still
    source = asset_path(item) if item['kind'] == 'video' else wallpaper_preview(item)
    if source is None:
        raise ValueError('Ce projet n’a pas d’aperçu fixe. Choisis une image ou une vidéo pour le mode sérieux.')
    if item['kind'] != 'video' and source.suffix.lower() != '.gif':
        return import_wallpaper(source, still_of=item)
    with tempfile.TemporaryDirectory(prefix='atelier-image-fixe-') as scratch:
        frame = Path(scratch) / 'image.jpg'
        for timestamp in ('0.5', '0') if item['kind'] == 'video' else ('0',):
            run('ffmpeg', '-v', 'error', '-nostdin', '-y', '-ss', timestamp, '-i', str(source),
                '-map', '0:v:0', '-frames:v', '1', '-q:v', '2', str(frame), timeout=20)
            if frame.is_file() and frame.stat().st_size:
                return import_wallpaper(frame, still_of=item)
    raise RuntimeError('Impossible d’extraire une image de cette vidéo.')


_lock_state = threading.local()


@contextmanager
def wallpaper_lock():
    if getattr(_lock_state, 'held', False):
        yield
        return
    lock = Path(GLib.get_user_runtime_dir()) / 'mode-bureau.lock'
    with lock.open('a') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        _lock_state.held = True
        try:
            yield
        finally:
            _lock_state.held = False


def imported_item(prefs, identifier, collection='library'):
    if not re.fullmatch(r'[0-9a-f]{32}', identifier):
        raise ValueError('Cette action s’applique aux fonds importés.')
    item = next((entry for entry in prefs.get(collection, []) if entry['id'] == identifier), None)
    if item is None:
        raise ValueError('Ce fond est introuvable.')
    return item


def rename_wallpaper(identifier, name):
    name = ' '.join(name.split())
    if not name or len(name) > 100:
        raise ValueError('Utilise un nom de 1 à 100 caractères.')
    with wallpaper_lock():
        prefs = load()
        item = next((entry for entry in all_wallpapers(prefs) if entry['id'] == identifier), None)
        if item is None:
            raise ValueError('Ce fond est introuvable.')
        if any(saved['id'] == identifier for saved in prefs.get('library', [])):
            item['name'] = name
        else:
            prefs.setdefault('wallpaper_names', {})[identifier] = name
        save(prefs)
        return dict(item, name=name)


def wallpaper_removal_effects(prefs, identifier):
    return [mode for mode, key in MODE_WALLPAPERS.items() if prefs.get(key) == identifier]


def default_fixed_background():
    settings = Gio.Settings.new('org.gnome.desktop.background')
    return {key: settings.get_default_value(key).unpack()
            for key in ('picture-uri', 'picture-uri-dark', 'picture-options')}


def background_uses_folder(background, folder):
    for key in ('picture-uri', 'picture-uri-dark'):
        uri = background.get(key, '')
        if uri:
            path = Gio.File.new_for_uri(uri).get_path()
            if path and Path(path).is_relative_to(folder):
                return True
    return False


def remove_wallpaper(identifier):
    with wallpaper_lock():
        prefs = load()
        item = imported_item(prefs, identifier)
        folder = LIBRARY / identifier
        destination = DATA / 'corbeille' / identifier
        if destination.exists():
            raise RuntimeError('Une copie de ce fond se trouve déjà dans la corbeille.')
        mode = current_mode()
        associations = wallpaper_removal_effects(prefs, identifier)
        active = mode in associations or prefs.get('last_wallpaper') == identifier
        can_parallax = asset_path(BUILTINS[0]).is_file()
        if active and mode == 'anime' and can_parallax:
            show_wallpaper(BUILTINS[0], prefs)
        if active and mode == 'anime' and not can_parallax:
            close_other_wallpaper_players('image')
        if (active and mode == 'serieux') or background_uses_folder(current_background(), folder):
            base = prefs.get('default_background') or default_fixed_background()
            if background_uses_folder(base, folder):
                base = default_fixed_background()
                prefs['default_background'] = base
            set_fixed_background(base)
        if active and mode == 'serieux':
            close_other_wallpaper_players('image')
        for assigned in associations:
            prefs.pop(MODE_WALLPAPERS[assigned], None)
        if active:
            if mode == 'anime' and can_parallax:
                prefs['last_wallpaper'] = BUILTINS[0]['id']
            else:
                prefs.pop('last_wallpaper', None)
        prefs['library'].remove(item)
        if not folder.is_dir():
            save(prefs)
            return False
        destination.parent.mkdir(parents=True, exist_ok=True)
        folder.rename(destination)
        prefs.setdefault('trash', []).append(item)
        try:
            save(prefs)
        except OSError:
            destination.rename(folder)
            raise
        return True


def restore_wallpaper(identifier):
    with wallpaper_lock():
        prefs = load()
        item = imported_item(prefs, identifier, 'trash')
        deleted = DATA / 'corbeille' / identifier
        folder = LIBRARY / identifier
        if folder.exists():
            raise ValueError('Ce fond est déjà dans la bibliothèque.')
        LIBRARY.mkdir(parents=True, exist_ok=True)
        deleted.rename(folder)
        prefs['trash'].remove(item)
        prefs.setdefault('library', []).append(item)
        try:
            save(prefs)
        except OSError:
            folder.rename(deleted)
            raise
        return item


def purge_wallpaper(identifier):
    with wallpaper_lock():
        prefs = load()
        item = imported_item(prefs, identifier, 'trash')
        folder = DATA / 'corbeille' / identifier
        if folder.is_dir():
            shutil.rmtree(folder)
        prefs['trash'].remove(item)
        favorites = prefs.get('favorites', [])
        if identifier in favorites:
            favorites.remove(identifier)
        save(prefs)


def toggle_favorite(identifier):
    with wallpaper_lock():
        prefs = load()
        if not any(item['id'] == identifier for item in all_wallpapers(prefs)):
            raise ValueError('Ce fond est introuvable.')
        favorites = prefs.setdefault('favorites', [])
        if identifier in favorites:
            favorites.remove(identifier)
        else:
            favorites.append(identifier)
        save(prefs)
        return identifier in favorites


def monitors():
    call = Gio.DBusProxy.new_for_bus_sync(
        Gio.BusType.SESSION, Gio.DBusProxyFlags.NONE, None, 'org.gnome.Mutter.DisplayConfig',
        '/org/gnome/Mutter/DisplayConfig', 'org.gnome.Mutter.DisplayConfig', None)
    _, _, logical, _ = call.call_sync('GetCurrentState', None, Gio.DBusCallFlags.NONE, 3000, None).unpack()
    outputs = [display[0] for monitor in logical for display in monitor[5]]
    if not outputs:
        raise RuntimeError('GNOME n’a renvoyé aucun écran actif.')
    return list(dict.fromkeys(outputs))


def engine_running():
    return run('systemctl', '--user', 'is-active', '--quiet', ENGINE_UNIT, check=False).returncode == 0


def stop_engine():
    if engine_running():
        run('systemctl', '--user', 'stop', ENGINE_UNIT)


def engine_program():
    if ENGINE_BIN.is_file():
        return ENGINE_BIN
    program = shutil.which('linux-wallpaperengine')
    return Path(program) if program else None


def start_engine(item, prefs):
    folder = asset_path(item)
    project, _ = scene_project(folder)
    program = engine_program()
    if program is None:
        raise RuntimeError('Le moteur Linux Wallpaper Engine est introuvable.')
    require_extension(ENGINE)
    args = [str(program), '--silent', '--fps', '30']
    bocchi = (project.get('workshopid') == '3046496278'
              and (folder / 'atelier-click.js').is_file())
    if bocchi:
        args += ['--web-frames', 'shm', '--no-fullscreen-pause']
    assets = prefs.get('engine_assets')
    if assets and not Path(assets).is_dir():
        raise ValueError('Le dossier assets enregistré est introuvable.')
    if not assets:
        standalone = DATA / 'ressources-autonomes'
        standalone.mkdir(parents=True, exist_ok=True)
        assets = str(standalone)
    args += ['--assets-dir', assets]
    for output in monitors():
        args += ['--screen-root', output, '--bg', str(folder)]
    set_extension(ENGINE, True)
    stop_engine()
    since = f'@{time.time():.6f}'
    run('systemd-run', '--user', '--collect', '--unit', ENGINE_UNIT,
        '--property=TimeoutStopSec=3s', '--working-directory', str(program.parent), '--', *args)
    diagnostic = ''
    end = time.monotonic() + 14
    while time.monotonic() < end:
        time.sleep(.5)
        active = run('systemctl', '--user', 'is-active', '--quiet', ENGINE_UNIT, check=False).returncode == 0
        diagnostic = run('journalctl', '--user', '-u', ENGINE_UNIT, '--since', since,
                         '--no-pager', '-o', 'cat', check=False).stdout
        if not active:
            break
        if 'First frame drawn' in diagnostic:
            if bocchi and os.environ.get('XDG_SESSION_TYPE') == 'x11' and shutil.which('xwininfo'):
                run('systemctl', '--user', 'stop', 'atelier-bocchi-clicks.service', check=False)
                run('systemd-run', '--user', '--collect', '--unit', 'atelier-bocchi-clicks.service',
                    '--property=BindsTo=' + ENGINE_UNIT, '--property=After=' + ENGINE_UNIT, '--',
                    sys.executable, str(Path(__file__).with_name('bocchi-clicks.py')), str(folder))
            return
    stop_engine()
    lines = diagnostic.strip().splitlines()
    message = '\n'.join(lines[-7:])
    missing = next((line.rsplit('[', 1)[-1].rstrip(']') for line in reversed(lines)
                    if 'Cannot find requested file' in line and '[' in line), None)
    if project['type'].lower() == 'scene' and missing:
        summary = (f'Ressource de scène manquante ({missing}). '
                   'Choisis le dossier assets d’origine de Wallpaper Engine dans Fonds d’écran.')
        raise RuntimeError(f'{summary}\n\n{message}')
    raise RuntimeError('Wallpaper Engine n’a pas rendu de première image.' +
                       (f'\n\n{message}' if message else ''))



def current_background():
    settings = Gio.Settings.new('org.gnome.desktop.background')
    return {key: settings.get_string(key) for key in ('picture-uri', 'picture-uri-dark', 'picture-options')}


FIXED_LAYOUTS = {
    'zoom': 'Agrandir et rogner',
    'scaled': 'Ajuster à l’écran',
    'stretched': 'Étirer pour remplir',
    'centered': 'Centrer à taille réelle',
    'wallpaper': 'Répéter en mosaïque',
    'spanned': 'Étendre sur les écrans',
    'none': 'Masquer l’image',
}


def set_fixed_layout(layout):
    if layout not in FIXED_LAYOUTS:
        raise ValueError('Mode d’affichage inconnu.')
    with wallpaper_lock():
        prefs = load()
        set_fixed_background({'picture-options': layout})
        prefs['fixed_layout'] = layout
        save(prefs)


def set_fixed_background(values):
    settings = Gio.Settings.new('org.gnome.desktop.background')
    settings.delay()
    for key, value in values.items():
        if not settings.set_string(key, value):
            settings.revert()
            raise RuntimeError('Impossible de modifier le fond GNOME.')
    settings.apply()
    Gio.Settings.sync()


def forget_engine():
    stop_engine()
    (DATA / 'moteur-actif').unlink(missing_ok=True)


def resume_engine():
    marker = DATA / 'moteur-actif'
    prefs = load()
    if not marker.is_file() or not prefs.get('resume_engine', False):
        return
    shell = Gio.Settings.new('org.gnome.shell')
    if ENGINE not in shell.get_strv('enabled-extensions') or ENGINE in shell.get_strv('disabled-extensions'):
        return
    identifier = marker.read_text().strip()
    item = next((entry for entry in all_wallpapers(prefs) if entry['id'] == identifier), None)
    if item and item['kind'] == 'engine' and run(
            'systemctl', '--user', 'is-active', '--quiet', ENGINE_UNIT, check=False).returncode:
        show_wallpaper(item, prefs)


def renderer_owner():
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    try:
        result = bus.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus',
                               'GetNameOwner', GLib.Variant('(s)', (HANABI_BUS,)),
                               None, Gio.DBusCallFlags.NONE, 1000)
    except GLib.Error as error:
        if Gio.DBusError.get_remote_error(error) != 'org.freedesktop.DBus.Error.NameHasNoOwner':
            raise
        return None
    return result.unpack()[0]


def wait_for_renderer(previous=None, *, stopped=False):
    for _ in range(50):
        owner = renderer_owner()
        if (stopped and owner is None) or (not stopped and owner and owner != previous):
            return
        time.sleep(.1)
    if stopped:
        raise RuntimeError('L’ancien lecteur Hanabi est resté ouvert.')
    raise RuntimeError('Hanabi n’a pas ouvert la nouvelle vidéo.')


def set_video(item):
    require_extension(HANABI)
    hanabi = settings_for(HANABI, SCHEMA_HANABI)
    path = str(asset_path(item))
    previous = renderer_owner()
    old_path = hanabi.get_string('video-path')
    old_mute = hanabi.get_boolean('mute')
    old_slideshow = hanabi.get_boolean('change-wallpaper')
    had_hanabi = HANABI in active_extensions()
    if had_hanabi and previous and old_path == path and not old_slideshow:
        return
    try:
        set_extension(HANABI, False)
        if previous:
            wait_for_renderer(stopped=True)
        hanabi.delay()
        checks = (
            hanabi.set_string('video-path', path),
            hanabi.set_boolean('mute', True),
            hanabi.set_boolean('change-wallpaper', False),
        )
        if not all(checks):
            hanabi.revert()
            raise RuntimeError('Impossible de régler la vidéo Hanabi.')
        hanabi.apply()
        Gio.Settings.sync()
        set_extension(HANABI, True)
        wait_for_renderer(previous)
    except (OSError, RuntimeError, GLib.Error, subprocess.SubprocessError):
        set_extension(HANABI, False)
        hanabi.set_string('video-path', old_path)
        hanabi.set_boolean('mute', old_mute)
        hanabi.set_boolean('change-wallpaper', old_slideshow)
        hanabi.apply()
        Gio.Settings.sync()
        if had_hanabi:
            set_extension(HANABI, True)
        raise


def close_other_wallpaper_players(kind):
    if kind != 'engine':
        forget_engine()
    for extension, mode in ((HANABI, 'video'), (YORU, 'yoru'), (ENGINE, 'engine')):
        if kind != mode:
            set_extension(extension, False)


def show_wallpaper(item, prefs):
    kind = item['kind']
    if kind != 'yoru' and not asset_path(item).exists():
        raise ValueError('Le fichier de ce fond est introuvable.')
    if kind == 'video':
        require_extension(HANABI)
    elif kind == 'yoru':
        require_extension(YORU)
    elif kind == 'engine':
        scene_project(asset_path(item))
        require_extension(ENGINE)
    else:
        uri = asset_path(item).as_uri()
        set_fixed_background({'picture-uri': uri, 'picture-uri-dark': uri, 'picture-options': prefs.get('fixed_layout', 'zoom')})

    previous_players = active_extensions()
    marker = DATA / 'moteur-actif'
    previous_engine = marker.read_text().strip() if marker.is_file() else None
    try:
        # Changing GNOME's extension list can restart active extensions further down the list.
        # Finish removing the previous players before starting the new one.
        close_other_wallpaper_players(kind)
        if kind == 'video':
            set_video(item)
        elif kind == 'yoru':
            set_extension(YORU, True)
        elif kind == 'engine':
            start_engine(item, prefs)
            atomic_text(marker, item['id'] + '\n')
    except (OSError, ValueError, RuntimeError, GLib.Error, subprocess.SubprocessError):
        if kind == 'engine':
            if not engine_running():
                old_item = next((entry for entry in all_wallpapers(prefs)
                                 if entry['id'] == previous_engine), None)
                if old_item and ENGINE in previous_players and old_item['id'] != item['id']:
                    try:
                        start_engine(old_item, prefs)
                    except (OSError, ValueError, RuntimeError, GLib.Error, subprocess.SubprocessError):
                        forget_engine()
                if not engine_running():
                    set_extension(ENGINE, False)
        for previous in (YORU, HANABI):
            if previous in previous_players:
                set_extension(previous, True)
        raise


def current_mode():
    marker = DATA / 'mode-actif'
    if marker.is_file() and (mode := marker.read_text().strip()) in MODE_LABELS:
        return mode
    terminal = Gio.Settings.new('org.gnome.desktop.default-applications.terminal')
    return 'anime' if Path(terminal.get_string('exec')).name == 'kitty-madoka' else 'serieux'


def next_favorite():
    with wallpaper_lock():
        prefs = load()
        mode = current_mode()
        choices = {item['id']: item for item in all_wallpapers(prefs)
                   if (mode == 'anime' or item['kind'] == 'image') and asset_path(item).exists()}
        ids = [key for key in prefs.get('favorites', []) if key in choices]
        if not ids:
            raise ValueError('Ajoute une image aux favoris pour ce mode.' if mode == 'serieux'
                             else 'Ajoute un fond disponible aux favoris.')
        current = prefs.get(MODE_WALLPAPERS[mode])
        index = (ids.index(current) + 1) % len(ids) if current in ids else 0
        return choose_wallpaper(choices[ids[index]], mode)


def choose_wallpaper(item, mode=None):
    with wallpaper_lock():
        prefs = load()
        active = current_mode()
        target = mode or active
        previous_background = prefs.get('default_background') or current_background()
        if target == 'serieux':
            item = still_wallpaper(item, prefs)
            prefs = load()  # A still generated from a video is now in the library.
        prefs.setdefault('default_background', previous_background)
        if not asset_path(item).exists():
            raise ValueError('Le fichier de ce fond est introuvable.')
        applied = active == target
        if applied:
            show_wallpaper(item, prefs)
            prefs['last_wallpaper'] = item['id']
        prefs[MODE_WALLPAPERS[target]] = item['id']
        save(prefs)
        return item, applied, target


def css_block(path, marker, rules):
    if not path.is_file():
        return
    old = path.read_text()
    start, end = f'/* Atelier : {marker} */', '/* Fin Atelier */'
    expression = re.compile(r'\n*' + re.escape(start) + r'.*?' + re.escape(end) + r'\n?', re.S)
    stripped = expression.sub('', old).rstrip()
    new = stripped + '\n'
    if rules:
        new += f'\n{start}\n{rules.strip()}\n{end}\n'
    if new != old:
        atomic_text(path, new)


def color_values(prefs):
    colors = {**COLORS, **prefs.get('colors', {})}
    if not all(re.fullmatch(r'#[0-9a-fA-F]{6}', x) for x in colors.values()):
        raise ValueError('La palette contient une couleur invalide.')
    return colors


def rgba(color, opacity):
    r, g, b = [int(color[i:i+2], 16) for i in (1, 3, 5)]
    return f'rgba({r}, {g}, {b}, {opacity})'


def on_color(color):
    rgb = [int(color[i:i+2], 16) / 255 for i in (1, 3, 5)]
    rgb = [c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in rgb]
    luminance = sum(c * w for c, w in zip(rgb, (.2126, .7152, .0722)))
    return '#171717' if luminance > .18 else '#ffffff'


def apply_palette(prefs):
    c = color_values(prefs)
    opacity = prefs.get('menu_opacity', 64) / 100
    css_block(EXTENSIONS / THEME / 'stylesheet.css', 'palette', f'''
#panel.madoka-panel {{ background-color: {rgba(c['panel'], .58)}; }}
#panel.madoka-panel .panel-button,
#panel.madoka-panel .clock-display .clock {{ color: {c['text']}; }}
.madoka-shell .popup-menu-content,
.madoka-shell .quick-settings,
.madoka-shell .notification-banner,
.madoka-shell .search-section-content,
.madoka-shell #overviewGroup .app-folder-dialog {{
    background-color: {rgba(c['menu'], opacity)};
    color: {c['text']};
}}
.madoka-shell .quick-settings .slider {{
    -barlevel-active-background-color: {c['accent']};
}}
.madoka-shell .quick-settings .quick-toggle:checked,
.madoka-shell .quick-settings .quick-toggle-arrow:checked {{
    background-color: {c['accent']};
    color: {on_color(c['accent'])};
}}
''')
    for version in ('3.0', '4.0'):
        path = HOME / f'.config/gtk-{version}/verre-fume.css'
        rules = f'''
popover.background > contents, popover.background > arrow, menu {{
    background-color: {rgba(c['menu'], opacity)};
    color: {c['text']};
}}
'''
        if version == '4.0':
            rules += f'window.nautilus-window.background {{ background-color: {rgba(c["files"], .62)}; }}'
        css_block(path, 'palette', rules)
    from desktop_tools import firefox_profiles, settings_if_available
    for path in (profile / 'chrome/verre-fume-interface.css' for profile in firefox_profiles()):
        if not path.is_file():
            continue
        css_block(path, 'palette', f'''
#navigator-toolbox {{ background: {rgba(c['firefox'], .65)} !important; }}
:root {{ --arrowpanel-background: {rgba(c['firefox'], opacity)} !important; }}
panel, menupopup {{
    --panel-background: {rgba(c['firefox'], opacity)} !important;
}}
''')
    dock = settings_if_available(SCHEMA_DOCK)
    if dock:
        checked(dock.set_string('custom-theme-running-dots-color', c['dock']), 'les indicateurs du dock')
    if THEME in active_extensions():
        set_extension(THEME, False)
        set_extension(THEME, True)


def apply_effect(effect, duration):
    if effect not in EFFECTS:
        raise ValueError('Effet inconnu.')
    if effect == 'native':
        set_extension(BMW, False)
        return
    require_extension(BMW)
    profile_dir = HOME / '.config/burn-my-windows/profiles'
    profile_dir.mkdir(parents=True, exist_ok=True)
    profile = profile_dir / '0000000000000000-atelier.conf'
    config = configparser.ConfigParser()
    schema = schema_for(BMW, 'org.gnome.shell.extensions.burn-my-windows-profile')
    keys = schema.list_keys()
    config['burn-my-windows-profile'] = {
        **{key: 'false' for key in keys if key.endswith('-enable-effect')},
        'profile-animation-type': '0', 'profile-high-priority': 'true',
        f'{effect}-enable-effect': 'true', f'{effect}-animation-time': str(duration),
    }
    from io import StringIO
    out = StringIO()
    config.write(out)
    set_extension(BMW, False)
    atomic_text(profile, out.getvalue())
    set_extension(BMW, True)


def apply_dock(opacity, size=None):
    dock = Gio.Settings.new(SCHEMA_DOCK)
    dock.delay()
    if not dock.set_string('transparency-mode', 'FIXED') or not dock.set_double('background-opacity', opacity / 100):
        dock.revert()
        raise RuntimeError('Impossible de modifier la transparence du dock.')
    if size is not None and not dock.set_int('dash-max-icon-size', size):
        dock.revert()
        raise RuntimeError('Impossible de modifier la taille des icônes du dock.')
    dock.apply()
    Gio.Settings.sync()


def apply_motion(prefs):
    enabled = prefs.get('motion', True)
    if enabled and prefs.get('dock_hover', True):
        require_extension(FLOURISH)
    checked(Gio.Settings.new('org.gnome.desktop.interface').set_boolean('enable-animations', enabled),
            'les animations GNOME')
    apply_effect(prefs.get('effect', 'native') if enabled else 'native', prefs.get('duration', 210))
    set_extension(FLOURISH, bool(enabled and prefs.get('dock_hover', True)))


def cursor_themes():
    user_roots = (HOME / '.icons', HOME / '.local/share/icons')
    system_root = Path('/usr/share/icons')
    imported = {}
    for root in user_roots:
        for path in root.glob('*/cursors'):
            if not path.is_dir() or path.parent.name == 'default':
                continue
            try:
                imported[path.parent.name] = max(imported.get(path.parent.name, 0),
                                                 path.parent.stat().st_mtime_ns)
            except OSError:
                continue
    system = {path.parent.name for path in system_root.glob('*/cursors') if path.is_dir()}
    system.discard('default')
    system.update({'Yaru'})
    recent_first = sorted(imported, key=lambda name: (-imported[name], name.casefold()))
    built_in = sorted(system - imported.keys(), key=str.casefold)
    return recent_first + built_in


def cursor_role_candidates(role):
    if role not in CURSOR_ROLES:
        raise ValueError('Type de curseur inconnu.')
    aliases = CURSOR_ROLES[role][1]
    candidates = []
    roots = (HOME / '.icons', HOME / '.local/share/icons', Path('/usr/share/icons'))
    for theme in cursor_themes():
        folder = next((root / theme / 'cursors' for root in roots
                       if (root / theme / 'cursors').is_dir()), None)
        if folder is None:
            continue
        for alias in aliases:
            path = folder / alias
            try:
                resolved = path.resolve(strict=True)
                if path.is_file() and any(resolved.is_relative_to(root.resolve()) for root in roots if root.is_dir()):
                    candidates.append((theme, alias))
                    break
            except (OSError, RuntimeError):
                continue
    return candidates


def create_cursor_mix(selections):
    if not isinstance(selections, dict) or set(selections) != set(CURSOR_ROLES):
        raise ValueError('Choisis une source pour chaque forme de curseur.')
    root = HOME / '.local/share/icons'
    root.mkdir(parents=True, exist_ok=True)
    normalized = {}
    resolved_sources = {}
    for role, selection in selections.items():
        if not isinstance(selection, dict):
            raise ValueError('Une sélection de curseur est invalide.')
        theme, alias = selection.get('theme'), selection.get('cursor')
        if (not isinstance(theme, str) or theme not in cursor_themes() or
                (theme, alias) not in cursor_role_candidates(role)):
            raise ValueError(f'La source choisie pour « {CURSOR_ROLES[role][0]} » est introuvable.')
        folder = next(root_ / theme / 'cursors' for root_ in
                      (HOME / '.icons', HOME / '.local/share/icons', Path('/usr/share/icons'))
                      if (root_ / theme / 'cursors').is_dir())
        cursor = folder / alias
        normalized[role] = {'theme': theme, 'cursor': alias}
        resolved_sources[role] = cursor.resolve(strict=True)
    import hashlib
    payload = json.dumps(normalized, sort_keys=True, ensure_ascii=False).encode()
    name = CURSOR_MIX_PREFIX + hashlib.sha256(payload).hexdigest()[:12]
    target = root / name
    marker = target / 'index.theme'
    if target.is_symlink() or (target.exists() and
                               (not marker.is_file() or 'X-Atelier-Custom=true' not in marker.read_text())):
        raise ValueError('Un dossier existant empêche de créer ce profil de curseur.')
    if target.exists() and not (target / 'cursors').is_dir():
        shutil.rmtree(target)
    if not (target / 'cursors').is_dir():
        with tempfile.TemporaryDirectory(dir=root, prefix='.atelier-mix-') as scratch:
            staging = Path(scratch) / name
            cursors = staging / 'cursors'
            cursors.mkdir(parents=True)
            for role, (_, aliases) in CURSOR_ROLES.items():
                canonical = aliases[0]
                shutil.copy2(resolved_sources[role], cursors / canonical)
                for alias in aliases[1:]:
                    (cursors / alias).symlink_to(canonical)
            atomic_text(staging / 'index.theme',
                        f'[Icon Theme]\nName={name}\nComment=Curseurs assemblés dans Atelier du bureau\n'
                        'Inherits=Yaru\nX-Atelier-Custom=true\n')
            try:
                staging.rename(target)
            except FileExistsError:
                pass
    with wallpaper_lock():
        prefs = load()
        prefs['cursor_role_sources'] = normalized
        prefs['cursor_mix_theme'] = name
        save(prefs)
    return name


def apply_cursor(theme, size):
    if theme not in cursor_themes():
        raise ValueError('Ce thème de curseur est introuvable.')
    interface = Gio.Settings.new('org.gnome.desktop.interface')
    interface.delay()
    if not interface.set_string('cursor-theme', theme) or not interface.set_int('cursor-size', size):
        interface.revert()
        raise RuntimeError('Impossible de modifier le curseur.')
    fallback = HOME / '.local/share/icons/default/index.theme'
    fallback.parent.mkdir(parents=True, exist_ok=True)
    atomic_text(fallback, f'[Icon Theme]\nName=Default\nInherits={theme}\n')
    interface.apply()
    Gio.Settings.sync()


def kitty_values():
    config = HOME / '.config/kitty'
    values = dict(font_size='13.5', background_tint='0.94', foreground='#faf0ff',
                  cursor='#ff9fce', active_tab_background='#f3a5d0')
    for path in (config / 'madoka-theme.conf', config / 'kitty.conf', config / 'atelier.conf'):
        if path.is_file():
            for line in path.read_text().splitlines():
                entry = line.split(maxsplit=1)
                if len(entry) == 2 and entry[0] in values:
                    values[entry[0]] = entry[1]
    return values


def apply_kitty(settings):
    import os
    import signal
    folder = HOME / '.config/kitty'
    folder.mkdir(parents=True, exist_ok=True)
    config = folder / 'kitty.conf'
    original = config.read_text() if config.is_file() else ''
    include = 'include atelier.conf'
    options = folder / 'atelier.conf'
    previous = options.read_text().splitlines() if options.is_file() else []
    kept = [line for line in previous if not line.split() or line.split()[0] not in settings]
    updated = kept + [f'{key} {value}' for key, value in settings.items()]
    atomic_text(options, '\n'.join(updated) + '\n')
    if include not in original.splitlines():
        atomic_text(config, original.rstrip() + f'\n\n{include}\n')
    system_kitty = shutil.which('kitty')
    executables = {(HOME / '.local/opt/kitty/bin/kitty').resolve()}
    if system_kitty:
        executables.add(Path(system_kitty).resolve())
    for process in Path('/proc').glob('[0-9]*'):
        try:
            if process.stat().st_uid == os.getuid() and (process / 'exe').resolve(strict=True) in executables:
                os.kill(int(process.name), signal.SIGUSR1)
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue


def apply_mode(mode):
    run(str(MODE), mode, timeout=45)


def after_mode(mode):
    from desktop_tools import apply_options, settings_if_available
    prefs = load()
    backgrounds = all_wallpapers(prefs)
    identifier = prefs.get(MODE_WALLPAPERS[mode])
    item = next((entry for entry in backgrounds if entry['id'] == identifier and asset_path(entry).exists()), None)
    if mode == 'anime':
        dock = settings_if_available(SCHEMA_DOCK)
        if dock and 'dock_opacity' in prefs:
            apply_dock(prefs['dock_opacity'])
        if dock and prefs.get('colors'):
            checked(dock.set_string('custom-theme-running-dots-color', color_values(prefs)['dock']),
                    'les indicateurs du dock')
        if 'effect' in prefs:
            from desktop_tools import installed_extensions
            extensions = installed_extensions()
            motion = dict(prefs)
            if FLOURISH not in extensions:
                motion['dock_hover'] = False
            if BMW not in extensions or motion['effect'] not in EFFECTS:
                motion['effect'] = 'native'
            apply_motion(motion)
        item = item or next((entry for entry in backgrounds if entry['kind'] == 'yoru'), None)
    elif item and item['kind'] != 'image':
        item = None
    if mode == 'anime':
        apply_options(prefs.get('desktop_options', {}).get(mode, {}))
    if item:
        show_wallpaper(item, prefs)
    else:
        if prefs.get('default_background'):
            background = dict(prefs['default_background'])
            if 'fixed_layout' in prefs:
                background['picture-options'] = prefs['fixed_layout']
            set_fixed_background(background)
        close_other_wallpaper_players('image')
    last = item['id'] if item else None
    if last != prefs.get('last_wallpaper'):
        if last:
            prefs['last_wallpaper'] = last
        else:
            prefs.pop('last_wallpaper', None)
        save(prefs)


if __name__ == '__main__' and len(sys.argv) > 1:
    parser = argparse.ArgumentParser()
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--after-mode', choices=['anime', 'serieux'])
    action.add_argument('--resume-engine', action='store_true')
    args = parser.parse_args()
    if args.resume_engine:
        resume_engine()
    else:
        after_mode(args.after_mode)
    sys.exit(0)
