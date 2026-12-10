"""Read the running Wayland seat's keymap and exercise an isolated GTK entry.

Run /usr/bin/python3 -IB labwc_keyboard_acceptance.py in a Finnish labwc session.
The test dispatches GDK events only to the entry, never to the compositor seat.
"""

import os
import sys


def main():
    os.environ['GDK_BACKEND'] = 'wayland'
    os.environ['GSETTINGS_BACKEND'] = 'memory'
    os.environ['GTK_IM_MODULE'] = 'gtk-im-context-simple'
    import gi
    gi.require_version('Gtk', '3.0')
    gi.require_version('Gdk', '3.0')
    from gi.repository import Gdk, GLib, Gtk

    if not Gtk.init_check()[0]:
        raise ValueError('Unable to open the desktop account’s Wayland display.')
    display = Gdk.Display.get_default()
    keyboard = display.get_default_seat().get_keyboard()
    if keyboard is None:
        raise ValueError('The running Wayland seat has no keyboard.')
    keymap = Gdk.Keymap.get_for_display(display)
    window = Gtk.Window(title='Finnish keyboard test')
    window.set_accept_focus(False)
    entry = Gtk.Entry()
    window.add(entry)
    window.show_all()

    # Linux evdev codes plus the XKB offset. GDK maps these through the live
    # compositor keymap. Finnish Right Alt activates level 3 (the Mod5 mask).
    plain = Gdk.ModifierType(0)
    shift = Gdk.ModifierType.SHIFT_MASK
    altgr = Gdk.ModifierType.MOD5_MASK
    keys = [(26, plain, 'å'), (40, plain, 'ä'), (39, plain, 'ö'), (12, plain, '+'),
            (53, plain, '-'), (26, shift, 'Å'), (40, shift, 'Ä'), (39, shift, 'Ö'),
            (12, shift, '?'), (3, altgr, '@'), (8, altgr, '{'), (9, altgr, '['),
            (10, altgr, ']'), (11, altgr, '}'), (12, altgr, '\\')]
    result = []

    def exercise():
        try:
            for code, expected in ((42, 'Shift_L'), (100, 'ISO_Level3_Shift')):
                ok, keyval, *_ = keymap.translate_keyboard_state(code + 8, plain, 0)
                if not ok or Gdk.keyval_name(keyval) != expected:
                    raise ValueError(f'evdev {code} mapped to {Gdk.keyval_name(keyval)}, expected {expected}')
            for code, modifiers, expected in keys:
                ok, keyval, group, _, _ = keymap.translate_keyboard_state(code + 8, modifiers, 0)
                value = Gdk.keyval_to_unicode(keyval) if ok else 0
                actual = chr(value) if value else ''
                if actual != expected:
                    raise ValueError(f'evdev {code}, modifiers {int(modifiers)}: got {actual!r}, expected {expected!r}')
                for kind in (Gdk.EventType.KEY_PRESS, Gdk.EventType.KEY_RELEASE):
                    event = Gdk.Event.new(kind)
                    event.window = entry.get_window()
                    event.send_event = True
                    event.time = Gdk.CURRENT_TIME
                    event.hardware_keycode = code + 8
                    event.keyval = keyval
                    event.state = modifiers
                    event.group = group
                    event.set_device(keyboard)
                    entry.event(event)
            expected = ''.join(value for _, _, value in keys)
            if entry.get_text() != expected:
                raise ValueError(f'GTK entry readback {entry.get_text()!r}, expected {expected!r}')
            print(f'PASS session {display.get_name()} evdev/XKB → GTK entry: {expected!r}')
            result.append(0)
        except Exception as error:
            print(f'FAIL: {error}', file=sys.stderr)
            result.append(1)
        finally:
            window.destroy()
            Gtk.main_quit()
        return GLib.SOURCE_REMOVE

    GLib.timeout_add(350, exercise)
    Gtk.main()
    return result[0]


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError) as error:
        sys.exit(f'FAIL: {error}')
