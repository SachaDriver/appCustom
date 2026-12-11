import GLib from 'gi://GLib';
import St from 'gi://St';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

export default class DesktopClock extends Extension {
    enable() {
        this._label = new St.Label({
            name: 'horloge-bureau-widget',
            reactive: false,
            style: 'font-size: 30px; color: white; background-color: rgba(26,26,26,0.64); border-radius: 12px; padding: 8px 14px;',
        });
        Main.layoutManager._backgroundGroup.add_child(this._label);
        this._allocation = this._label.connect('notify::allocation', () => this._position());
        this._monitors = Main.layoutManager.connect('monitors-changed', () => this._position());
        this._timer = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 5, () => {
            this._update();
            return GLib.SOURCE_CONTINUE;
        });
        this._update();
    }

    _position() {
        const monitor = Main.layoutManager.primaryMonitor;
        if (monitor)
            this._label.set_position(monitor.x + monitor.width - this._label.width - 30, monitor.y + 55);
    }

    _update() {
        this._label.text = GLib.DateTime.new_now_local().format('%H:%M');
        this._position();
    }

    disable() {
        GLib.source_remove(this._timer);
        Main.layoutManager.disconnect(this._monitors);
        this._label.disconnect(this._allocation);
        this._label.destroy();
        this._label = null;
    }
}
