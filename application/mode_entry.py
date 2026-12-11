#!/usr/bin/python3
import argparse
import shutil
import sys

from gi.repository import Gio

import atelier as core
import desktop_tools as desktop


def take_mode(mode):
    animated = mode == 'anime'
    extensions = desktop.installed_extensions()
    settings = Gio.Settings.new('org.gnome.desktop.interface')
    core.checked(settings.set_boolean('enable-animations', animated), 'les animations GNOME')
    themes = core.cursor_themes()
    prefs = core.load()
    custom = prefs.get('cursor_mix_theme') if animated else None
    theme = custom if custom in themes else ('MadokaMagica' if animated and 'MadokaMagica' in themes else 'Yaru')
    core.apply_cursor(theme, settings.get_int('cursor-size'))
    if desktop.GENIE in extensions:
        core.set_extension(desktop.GENIE, False)
    if core.BMW in extensions:
        core.set_extension(core.BMW, False)
    if core.FLOURISH in extensions:
        core.set_extension(core.FLOURISH, animated)

    defaults = {
        'glass': animated,
        'firefox': animated,
        'clock-show-weekday': animated,
        'show-battery-percentage': animated,
        'dock_click': animated,
        'dock_network': not animated,
    }
    desktop.apply_options(defaults)
    dock = desktop.settings_if_available(core.SCHEMA_DOCK)
    if dock:
        core.apply_dock(0)
        core.checked(dock.set_boolean('custom-theme-customize-running-dots', animated), 'les indicateurs du dock')
        if animated:
            core.checked(dock.set_string('custom-theme-running-dots-color', '#e2e2e2'), 'les indicateurs du dock')
    desktop.firefox_image(False)
    core.after_mode(mode)
    terminal_setup(animated)


def terminal_setup(animated):
    terminal = desktop.settings_if_available('org.gnome.desktop.default-applications.terminal')
    keys = desktop.settings_if_available('org.gnome.settings-daemon.plugins.media-keys')
    kitty = core.HOME / '.local/bin/kitty-madoka'
    kitty_mode = animated and desktop.kitty_available() and kitty.is_file()
    native = next((name for name in ('gnome-terminal', 'ptyxis', 'x-terminal-emulator') if shutil.which(name)), None)
    if keys:
        binding = '/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/kitty-madoka/'
        bindings = [path for path in keys.get_strv('custom-keybindings') if path != binding]
        if kitty_mode:
            custom = Gio.Settings.new_with_path('org.gnome.settings-daemon.plugins.media-keys.custom-keybinding', binding)
            for key, value in (('name', 'Kitty Atelier'), ('command', desktop.desktop_exec((str(kitty),))),
                               ('binding', '<Primary><Alt>t')):
                core.checked(custom.set_string(key, value), 'le raccourci Kitty')
            bindings.append(binding)
        keys.delay()
        if not (keys.set_strv('terminal', [] if kitty_mode else ['<Primary><Alt>t'])
                and keys.set_strv('custom-keybindings', bindings)):
            keys.revert()
            raise ValueError('Impossible de régler le raccourci du terminal.')
        keys.apply()
    if terminal and (native or kitty_mode):
        core.checked(terminal.set_string('exec', str(kitty) if kitty_mode else native), 'le terminal par défaut')
        core.checked(terminal.set_string('exec-arg', '-e' if kitty_mode else '-x'), 'les arguments du terminal')
    Gio.Settings.sync()


def main(argv=None):
    parser = argparse.ArgumentParser(description='Appliquer un mode de l’Atelier du bureau.')
    parser.add_argument('mode', choices=['anime', 'serieux', 'image-firefox'])
    args = parser.parse_args(argv)
    with core.wallpaper_lock():
        if args.mode == 'image-firefox':
            desktop.firefox_image()
        else:
            take_mode(args.mode)
            core.atomic_text(core.DATA / 'mode-actif', args.mode + '\n')


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1) from error
