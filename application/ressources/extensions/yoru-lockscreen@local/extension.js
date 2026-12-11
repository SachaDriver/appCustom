import Gio from 'gi://Gio';
import Clutter from 'gi://Clutter';
import St from 'gi://St';
import {Extension, InjectionManager} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {UnlockDialog} from 'resource:///org/gnome/shell/ui/unlockDialog.js';

export default class YoruLockScreen extends Extension {
    enable() {
        const settings = new Gio.Settings({schema_id: 'org.gnome.desktop.interface'});
        const image = this.dir.get_child('yoru.jpg');
        this._injections = new InjectionManager();
        this._injections.overrideMethod(UnlockDialog.prototype, '_createBackground', original =>
            function (index) {
                original.call(this, index);
                if (!settings.get_boolean('enable-animations'))
                    return;
                const widget = this._backgroundGroup.get_last_child();
                const monitor = Main.layoutManager.monitors[index];
                const scale = Math.max(monitor.width / 3840, monitor.height / 2160);
                const width = Math.ceil(3840 * scale);
                const height = Math.ceil(2160 * scale);
                const artwork = St.TextureCache.get_default().load_file_async(image, width, height, 1, 1);
                artwork.set_size(width, height);
                artwork.set_position((monitor.width - width) / 2, (monitor.height - height) / 2);
                const crop = new Clutter.Actor({
                    width: monitor.width,
                    height: monitor.height,
                    clip_to_allocation: true,
                    reactive: false,
                });
                crop.add_child(artwork);
                widget.add_child(crop);
            });
        this._injections.overrideMethod(UnlockDialog.prototype, '_updateBackgroundEffects', original =>
            function () {
                original.call(this);
                if (!settings.get_boolean('enable-animations'))
                    return;
                for (const widget of this._backgroundGroup) {
                    const blur = widget.get_effect('blur');
                    if (blur)
                        blur.radius = 14 * St.ThemeContext.get_for_stage(global.stage).scale_factor;
                }
            });
        Main.screenShield?._dialog?._updateBackgrounds();
    }

    disable() {
        this._injections.clear();
        this._injections = null;
        Main.screenShield?._dialog?._updateBackgrounds();
    }
}
