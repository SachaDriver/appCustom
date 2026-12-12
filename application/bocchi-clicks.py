"""Relay left clicks on the X11 desktop icon surface to Bocchi Terminal."""
import ctypes as c
import json
import re
import subprocess
import sys
import time
from pathlib import Path

x11 = c.CDLL("libX11.so.6")
win = c.c_ulong
x11.XOpenDisplay.argtypes = [c.c_char_p]
x11.XOpenDisplay.restype = c.c_void_p
x11.XDefaultRootWindow.argtypes = [c.c_void_p]
x11.XDefaultRootWindow.restype = win
x11.XQueryPointer.argtypes = [c.c_void_p, win, c.POINTER(win), c.POINTER(win),
                            *([c.POINTER(c.c_int)] * 4), c.POINTER(c.c_uint)]
display = x11.XOpenDisplay(None)
if not display:
    raise SystemExit("Bocchi : session X11 introuvable")
root = x11.XDefaultRootWindow(display)
returned_root, child = win(), win()
x, y, local_x, local_y = [c.c_int() for _ in range(4)]
buttons = c.c_uint()
state = Path(sys.argv[1]) / "atelier-click.json"
temp = state.with_suffix(".tmp")
desktop_ids = set()
refresh = 0
down = False
start = None
def write(event):
    temp.write_text(json.dumps(event))
    temp.replace(state)

write({})
while True:
    now = time.monotonic()
    if now >= refresh:
        tree = subprocess.run(["xwininfo", "-root", "-tree"], capture_output=True, text=True, timeout=3).stdout
        desktop_ids = {int(value, 16) for value in re.findall(r'(0x[0-9a-f]+) "Desktop Icons [0-9]+"', tree)}
        refresh = now + 3
    if x11.XQueryPointer(display, root, c.byref(returned_root), c.byref(child),
                         c.byref(x), c.byref(y), c.byref(local_x), c.byref(local_y), c.byref(buttons)):
        pressed = bool(buttons.value & 256)
        on_desktop = child.value in desktop_ids
        if pressed and not down:
            start = (x.value, y.value) if on_desktop else None
        elif down and not pressed:
            if start and on_desktop and abs(start[0]-x.value) < 8 and abs(start[1]-y.value) < 8:
                write({"id": str(time.time_ns()), "x": x.value, "y": y.value, "at": int(time.time()*1000)})
            start = None
        down = pressed
    time.sleep(0.02)
