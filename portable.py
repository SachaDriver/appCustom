"""Composants portables pour les postes Ubuntu 24.04 x86-64 de l’IUT."""
import hashlib
import os
import platform
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path

KITTY = ('https://github.com/kovidgoyal/kitty/releases/download/v0.51.1/kitty-0.51.1-x86_64.txz',
         'd309be978f017dbdcccae175d281092fefe7c8bc64478fa620581604ab0b53c0')
ENGINE = ('https://github.com/WallpaperEngineLover/linux-wallpaperengine-kde/releases/download/'
          'v0.9.13/linux-wallpaperengine-generic-portable-x86_64.tar.gz',
          'd83156190fcc5e805e59d4c7266f16c83c1424b5486799ec9df2bbe10975bab6')
UUID = 'linux-wallpaperengine@wallpaperenginelover.github.io'


def fetch(package, target, binary, root='.'):
    if os.access(target / binary, os.X_OK):
        return
    if target.exists() or target.is_symlink():
        raise ValueError(f'Installation incomplète à vérifier dans {target}.')
    url, digest = package
    target.parent.mkdir(parents=True, exist_ok=True)
    print(f'Téléchargement et vérification de {target.name}…', flush=True)
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory(dir=target.parent) as stage:
        archive = Path(tmp) / 'archive'
        subprocess.run(['curl', '-fsSL', '--proto', '=https', '--retry', '2', '--max-time', '600',
                        '-o', str(archive), url], check=True)
        with archive.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != digest:
                raise ValueError(f'Archive incorrecte pour {target.name}.')
        folder = Path(stage) / 'contenu'
        with tarfile.open(archive) as tar:
            tar.extractall(folder, filter='data')
        source = folder / root
        if not os.access(source / binary, os.X_OK):
            raise ValueError(f'Programme absent dans l’archive de {target.name}.')
        source.rename(target)


def prepare(home, extensions=True):
    if platform.machine() != 'x86_64':
        raise ValueError('Les composants portables nécessitent un poste x86-64.')
    for tool in ('curl', 'ffmpeg', 'ffprobe'):
        if not shutil.which(tool):
            raise ValueError(f'Le poste ne fournit pas {tool}. Contacte le service informatique.')
    opt = home / '.local/opt'
    if not shutil.which('kitty'):
        fetch(KITTY, opt / 'kitty', 'bin/kitty')
    engine = opt / 'linux-wallpaperengine'
    fetch(ENGINE, engine, 'linux-wallpaperengine', 'linux-wallpaperengine-generic-portable-x86_64')
    dest = home / '.local/share/gnome-shell/extensions' / UUID
    if extensions and not dest.exists() and not dest.is_symlink():
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            source = engine / 'gnome-shell-extension' / UUID
            staging = Path(tmp) / UUID
            shutil.copytree(source, staging)
            staging.rename(dest)
        return ['Linux Wallpaper Engine']
    return []
