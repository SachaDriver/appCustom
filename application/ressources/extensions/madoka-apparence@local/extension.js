import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

export default class MadokaAppearance extends Extension {
    enable() {
        Main.panel.add_style_class_name('madoka-panel');
        Main.uiGroup.add_style_class_name('madoka-shell');
    }

    disable() {
        Main.panel.remove_style_class_name('madoka-panel');
        Main.uiGroup.remove_style_class_name('madoka-shell');
    }
}
