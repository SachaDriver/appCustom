#!/usr/bin/python3
import argparse
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
PAYLOAD = PACKAGE / 'application'


def write_file(origin, target, *, replace=False, executable=False):
    if target.is_symlink():
        raise ValueError(f'Le chemin {target} est un lien. Déplace-le avant d’installer.')
    if target.exists() and not replace:
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=target.parent)
    os.close(fd)
    temporary = Path(temporary)
    try:
        shutil.copyfile(origin, temporary)
        permissions = stat.S_IMODE(origin.stat().st_mode)
        temporary.chmod(permissions | stat.S_IXUSR if executable else permissions)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def check_dependencies():
    try:
        import gi
        gi.require_version('Gtk', '4.0')
        from gi.repository import Gtk
        if (Gtk.get_major_version(), Gtk.get_minor_version()) < (4, 10):
            raise ValueError('GTK 4.10 ou plus récent est nécessaire.')
    except (ImportError, ValueError) as error:
        raise ValueError('GTK 4.10 et Python GI sont requis sur ce poste.') from error
    for program in ('gnome-shell', 'gnome-extensions', 'systemctl', 'glib-compile-schemas', 'gapplication'):
        if not shutil.which(program):
            raise ValueError(f'Le programme {program} est introuvable. Utilise une session Ubuntu GNOME.')


def install(add_extensions=True, add_shortcuts=True, complete=False):
    check_dependencies()
    home = Path.home()
    data = home / '.local/share/atelier-bureau'
    installed = []
    if complete:
        from portable import prepare
        installed = prepare(home, add_extensions)
    binary = home / '.local/bin'
    for payload in sorted(PAYLOAD.rglob('*')):
        relative = payload.relative_to(PAYLOAD)
        if payload.is_file() and '__pycache__' not in relative.parts and payload.suffix != '.pyc':
            write_file(payload, data / relative, replace=True)
    resources = data / 'ressources'
    for version in ('3.0', '4.0'):
        write_file(resources / f'gtk-{version}.css', home / f'.config/gtk-{version}/verre-fume.css')
    write_file(resources / 'kitty.conf', home / '.config/kitty/kitty.conf')
    launchers = (('atelier-launcher', 'atelier-bureau'), ('mode-launcher', 'mode-bureau'))
    for _, name in launchers:
        target = binary / name
        if target.is_symlink() or (target.is_file() and 'atelier-bureau' not in target.read_text(errors='replace')):
            raise ValueError(f'Le fichier {target} est déjà utilisé par un autre programme.')
    for origin, name in launchers:
        write_file(data / origin, binary / name, replace=True, executable=True)
    write_file(resources / 'kitty-launcher', binary / 'kitty-madoka', executable=True)
    sys.path.insert(0, str(data))
    import desktop_tools as desktop
    applications = home / '.local/share/applications'
    desktop.ensure_shortcut('atelier', path=applications / 'atelier-bureau.desktop', trust=False)
    if add_shortcuts:
        for action in desktop.SHORTCUTS:
            try:
                desktop.ensure_shortcut(action)
            except ValueError as error:
                print(error)
    startup = home / '.config/autostart/atelier-reprendre-fond.desktop'
    startup.parent.mkdir(parents=True, exist_ok=True)
    if not startup.exists():
        from atelier import atomic_text
        cmd = desktop.desktop_exec(('/usr/bin/python3', str(data / 'atelier.py'), '--resume-engine'))
        atomic_text(startup, '[Desktop Entry]\nType=Application\nName=Reprendre le fond de l’Atelier\n'
                    f'Exec={cmd}\nTerminal=false\nNoDisplay=true\nOnlyShowIn=GNOME;\n')
    if add_extensions:
        installed.extend(desktop.prepare_extensions())
    if complete:
        import atelier
        with atelier.wallpaper_lock():
            prefs = atelier.load()
            examples = prefs.setdefault('examples_installed', [])
            for folder in sorted((PACKAGE / 'exemples').iterdir()):
                if (folder / 'project.json').is_file() and folder.name not in examples:
                    atelier.import_wallpaper(folder)
                    examples.append(folder.name)
                    prefs = atelier.load()
                    prefs['examples_installed'] = examples
                    atelier.save(prefs)
    for preset in sorted((PACKAGE / 'sauvegardes-exemples').glob('*')):
        for source in sorted(preset.rglob('*')):
            if source.is_file():
                write_file(source, data / 'sauvegardes' / preset.name / source.relative_to(preset))
    print('Atelier du bureau installé pour ce compte.')
    if installed:
        print('Extensions préparées. Reconnecte-toi pour que GNOME les détecte.')
        print(', '.join(installed))
    if not shutil.which('ffmpeg'):
        print('Pour les vidéos, ajoute le paquet Ubuntu ffmpeg.')
    print('Ouvre Atelier du bureau depuis le menu des applications.')
    return data


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Installer Atelier du bureau dans le dossier utilisateur')
    parser.add_argument('--verifier', action='store_true', help='Afficher les prérequis sans installer')
    parser.add_argument('--complet', action='store_true', help='Installer Kitty, le moteur Linux et les exemples')
    parser.add_argument('--sans-extensions', action='store_true')
    parser.add_argument('--sans-raccourcis', action='store_true')
    args = parser.parse_args()
    try:
        if args.verifier:
            check_dependencies()
            print('Prérequis de base disponibles.')
            for label, command in (('Import vidéo', 'ffmpeg'), ('Terminal Kitty', 'kitty'),
                                   ('Moteur de scènes', 'linux-wallpaperengine'), ('Presse-papiers Wayland', 'wl-copy')):
                local = Path.home() / '.local/opt' / command
                present = (shutil.which(command) or (local / command).is_file()
                           or (local / 'bin' / command).is_file())
                print(f'{label} : {"disponible" if present else "facultatif, introuvable"}')
        else:
            install(not args.sans_extensions, not args.sans_raccourcis, args.complet)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(error, file=sys.stderr)
        raise SystemExit(1) from error
