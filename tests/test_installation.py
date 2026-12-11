import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]


class InstallationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='atelier test ')
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        config = self.home / '.config'
        config.mkdir()
        (config / 'user-dirs.dirs').write_text('XDG_DESKTOP_DIR="$HOME/Bureau"\nXDG_TEMPLATES_DIR="$HOME/Modèles"\n')
        runtime = self.home / '.runtime'
        runtime.mkdir(mode=0o700)
        self.env = {
            **os.environ,
            'HOME': str(self.home),
            'XDG_CONFIG_HOME': str(config),
            'XDG_DATA_HOME': str(self.home / '.local/share'),
            'XDG_RUNTIME_DIR': str(runtime),
            'GSETTINGS_BACKEND': 'memory',
            'PYTHONDONTWRITEBYTECODE': '1',
        }
        self.data = self.home / '.local/share/atelier-bureau'

    def install(self, *args):
        return subprocess.run(
            [str(PROJECT / 'install.sh'), '--sans-extensions', *args],
            cwd=self.home, env=self.env, check=True, capture_output=True, text=True, timeout=30)

    def test_check_changes_no_files(self):
        self.install('--verifier')
        self.assertFalse(self.data.exists())

    def test_fresh_home_has_all_launchers(self):
        self.install()
        for name in ('atelier-bureau.desktop', 'mode-anime.desktop', 'mode-serieux.desktop', 'image-firefox.desktop'):
            path = self.home / 'Bureau' / name
            self.assertTrue(path.is_file())
            self.assertTrue(os.access(path, os.X_OK))
            if shutil.which('desktop-file-validate'):
                subprocess.run(['desktop-file-validate', str(path)], check=True)
        for name in ('atelier-bureau', 'mode-bureau', 'kitty-madoka'):
            self.assertTrue(os.access(self.home / '.local/bin' / name, os.X_OK))
        for name in ('atelier.py', 'interface.py', 'backups.py', 'sources.py'):
            self.assertTrue((self.data / name).is_file())
        self.assertFalse((self.data / 'preferences.json').exists())

    def test_reinstall_preserves_user_files(self):
        self.install('--sans-raccourcis')
        json = self.data / 'preferences.json'
        json.write_text('{"desktop_options": {}}\n')
        style = self.home / '.config/gtk-4.0/verre-fume.css'
        style.write_text('/* couleur personnelle */\n')
        self.install('--sans-raccourcis')
        self.assertEqual(json.read_text(), '{"desktop_options": {}}\n')
        self.assertEqual(style.read_text(), '/* couleur personnelle */\n')
        self.assertFalse((self.home / 'Bureau').exists())


if __name__ == '__main__':
    unittest.main()
