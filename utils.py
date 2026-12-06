
import os
import sys


def resource_path(relative):
    base = getattr(
        sys,
        "_MEIPASS",
        os.path.dirname(os.path.abspath(__file__))
    )

    return os.path.join(base, relative)


def center_window(win, w, h):
    win.geometry(f"{w}x{h}")
    win.update_idletasks()

    real_w = win.winfo_width()
    real_h = win.winfo_height()

    x = (win.winfo_screenwidth() - real_w) // 2
    y = (win.winfo_screenheight() - real_h) // 2

    win.wm_geometry(f"+{x}+{y}")
