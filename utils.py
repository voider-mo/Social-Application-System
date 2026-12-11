
import os
import sys
from PIL import Image


def resource_path(relative):
    base = getattr(
        sys,
        "_MEIPASS",
        os.path.dirname(os.path.abspath(__file__))
    )

    return os.path.join(base, relative)


def resize_image_to_fit(image, max_size):
    """Return a high-quality copy fitted inside max_size without cropping."""
    width, height = (max(1, int(value)) for value in max_size)
    resized = image.copy()
    resized.thumbnail((width, height), Image.Resampling.LANCZOS)
    return resized


def center_window(win, w, h):
    win.geometry(f"{w}x{h}")
    win.update_idletasks()

    real_w = win.winfo_width()
    real_h = win.winfo_height()

    x = (win.winfo_screenwidth() - real_w) // 2
    y = (win.winfo_screenheight() - real_h) // 2

    win.wm_geometry(f"+{x}+{y}")
