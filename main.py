import sys
import os
import sqlite3
import subprocess
import time
import threading
import queue
import io
import uuid
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from tkinter import filedialog, messagebox
from utils import resource_path, resize_image_to_fit
from database import (
    add_custom_app,
    custom_icon_is_used,
    delete_custom_app,
    end_usage_session,
    get_custom_app,
    get_custom_apps,
    get_usage_stats as fetch_usage_stats,
    initialize_database,
    normalize_custom_app_url,
    recover_open_usage_sessions,
    start_usage_session,
    update_custom_app,
    update_usage_heartbeat,
)

# ==================== WEBVIEW PROCESS ====================
if len(sys.argv) > 1 and sys.argv[1] == "--webview":
    import webview

    title, url = sys.argv[2], sys.argv[3]
    webview_window = webview.create_window(
        title,
        url,
        maximized=True,
        resizable=True,
        background_color="#FFFFFF",
        zoomable=True
    )

    webview_window.events.shown += lambda: webview_window.maximize()
    webview.start()
    sys.exit()

# ==================== IMPORTS ====================
import customtkinter
from PIL import Image

# ==================== DATABASE ====================
try:
    initialize_database()
    recover_open_usage_sessions()
except sqlite3.Error as e:
    from tkinter import messagebox

    messagebox.showerror("Database Error", f"Could not prepare the database:\n{e}")
    raise SystemExit(1)

def start_usage(app_name):
    if current_user_id is None:
        return None

    try:
        return start_usage_session(current_user_id, app_name)
    except sqlite3.Error as e:
        print(f"Could not start usage session: {e}")
        return None

def end_usage(session_id, start_timestamp):
    if session_id is None:
        return

    try:
        end_usage_session(session_id, start_timestamp)
    except sqlite3.Error as e:
        print(f"Could not finish usage session: {e}")

# ==================== USER DATA ====================
current_user = next((a[7:] for a in sys.argv[1:] if a.startswith("--user=")), None)
current_user_id = next((int(a.split("=", 1)[1]) for a in sys.argv[1:] if a.startswith("--user-id=")), None)

# ==================== WINDOW SETTINGS ====================
WIN_W, WIN_H = 1500, 1000
TITLE_H = 30
SIDEBAR_W = 200
BTN_H = 52
BTN_PAD = 4
BG_SIZE = 800
IMG_DIR = "for webview image"
if getattr(sys, "frozen", False):
    APP_DATA_DIR = os.path.join(os.path.dirname(sys.executable), "app_data")
else:
    APP_DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app_data")
CUSTOM_ICON_DIR = os.path.join(APP_DATA_DIR, "custom_icons")

THEMES = {
    "light": {
        "background": "#FFFFFF",
        "panel": "#FFFFFF",
        "button": "#FFFFFF",
        "hover": "#E7E7E7",
        "text": "#111111",
        "accent": "#2f4f4f",
        "accent_hover": "#1f3636",
        "scrollbar": "#D5D5D5",
    },
    "dark": {
        "background": "#181818",
        "panel": "#222222",
        "button": "#2B2B2B",
        "hover": "#3B3B3B",
        "text": "#F3F3F3",
        "accent": "#466B6B",
        "accent_hover": "#365555",
        "scrollbar": "#555555",
    },
}

if getattr(sys, "frozen", False):
    THEME_PATH = os.path.join(os.path.dirname(sys.executable), "theme.txt")
else:
    THEME_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "theme.txt")

try:
    saved_theme = open(THEME_PATH, encoding="utf-8").read().strip().lower()
except OSError:
    saved_theme = "light"
current_theme = saved_theme if saved_theme in THEMES else "light"

customtkinter.set_appearance_mode(current_theme.capitalize())
customtkinter.set_default_color_theme("green")

# ==================== WEBVIEW VARIABLES ====================
running_apps = {}
shutting_down = False
shutdown_attempts = 0
application_buttons = []
stats_windows = []
custom_app_widgets = []
custom_app_images = {}
custom_app_buttons = []
custom_management_buttons = []
custom_apps_heading = None
add_custom_app_button = None

# ==================== MAIN WINDOW ====================
window = customtkinter.CTk()
window.title("Social-Application-System")
window.resizable(True, True)
window.configure(fg_color=THEMES[current_theme]["background"])

scale = window.winfo_fpixels("1i") / 96
screen_w = window.winfo_screenwidth()
screen_h = window.winfo_screenheight()
k = min(1.0, (screen_w / scale - 20) / WIN_W, (screen_h / scale - 90) / WIN_H)

def S(v):
    return max(1, round(v * k))

window.minsize(S(900), S(620))

WIN_W, WIN_H = S(WIN_W), S(WIN_H)
SIDEBAR_W = S(SIDEBAR_W)
BTN_H = S(BTN_H)
BTN_PAD = S(BTN_PAD)
BG_SIZE = S(BG_SIZE)

win_x = max(0, int((screen_w - WIN_W * scale) // 2))
win_y = max(0, int((screen_h - WIN_H * scale) // 2) - 20)
window.geometry(f"{WIN_W}x{WIN_H}+{win_x}+{win_y}")

# ==================== ICON ====================
def set_icon():
    try:
        window.iconbitmap(resource_path(f"{IMG_DIR}/1111.ico"))
    except Exception:
        pass

# ==================== IMAGE ====================
def make_logo(filename, size):
    size = (S(size[0]), S(size[1]))
    light_image = Image.open(resource_path(f"{IMG_DIR}/{filename}")).convert("RGBA")
    dark_image = None
    if filename in {"git.png", "tiktok.png"}:
        dark_image = Image.new("RGBA", light_image.size, (255, 255, 255, 0))
        dark_image.putalpha(light_image.getchannel("A"))

    return customtkinter.CTkImage(
        light_image=light_image,
        dark_image=dark_image,
        size=size
    )


def save_custom_icon(image):
    os.makedirs(CUSTOM_ICON_DIR, exist_ok=True)
    prepared = image.convert("RGBA")
    prepared.thumbnail((256, 256), Image.Resampling.LANCZOS)
    icon_path = os.path.join(CUSTOM_ICON_DIR, f"{uuid.uuid4().hex}.png")
    prepared.save(icon_path, format="PNG")
    return icon_path


def cleanup_custom_icon(icon_path):
    if not icon_path or custom_icon_is_used(icon_path):
        return
    try:
        icons_directory = os.path.realpath(CUSTOM_ICON_DIR)
        resolved_path = os.path.realpath(icon_path)
        if os.path.commonpath((icons_directory, resolved_path)) != icons_directory:
            return
        if os.path.isfile(resolved_path):
            os.remove(resolved_path)
    except (OSError, ValueError, sqlite3.Error):
        pass


def load_custom_icon(icon_path, size=(36, 36)):
    if not icon_path or not os.path.isfile(icon_path):
        return None
    try:
        image = Image.open(icon_path).convert("RGBA")
        image.thumbnail((S(size[0]), S(size[1])), Image.Resampling.LANCZOS)
        return customtkinter.CTkImage(light_image=image, dark_image=image, size=image.size)
    except (OSError, ValueError):
        return None


def fetch_favicon(app_url):
    parsed = urlsplit(normalize_custom_app_url(app_url))
    favicon_url = f"{parsed.scheme}://{parsed.netloc}/favicon.ico"
    request = Request(favicon_url, headers={"User-Agent": "SocialApplicationSystem/1.0"})
    with urlopen(request, timeout=3) as response:
        data = response.read(1_000_001)
    if len(data) > 1_000_000:
        raise ValueError("The website icon is too large")
    with Image.open(io.BytesIO(data)) as image:
        image.load()
        return image.convert("RGBA")

# ==================== BUTTON ANIMATION ====================
def animate_press(btn):
    btn.pack_configure(pady=(BTN_PAD + 4, max(0, BTN_PAD - 4)))
    window.after(120, lambda: btn.pack_configure(pady=BTN_PAD))


def apply_theme(save_preference=False):
    global current_theme
    colors = THEMES[current_theme]
    customtkinter.set_appearance_mode(current_theme.capitalize())

    window.configure(fg_color=colors["background"])
    title_bar.configure(fg_color=colors["panel"])
    title_label.configure(text_color=colors["text"])
    sidebar.configure(fg_color=colors["panel"], border_color=colors["panel"])
    sidebar_items.configure(
        fg_color=colors["panel"],
        scrollbar_button_color=colors["scrollbar"],
        scrollbar_button_hover_color=colors["hover"],
    )
    content.configure(fg_color=colors["background"])
    welcome_label.configure(
        text_color=colors["text"],
        bg_color=colors["background"],
    )
    sidebar_title.configure(text_color=colors["text"])

    if custom_apps_heading is not None:
        custom_apps_heading.configure(text_color=colors["text"])
    if add_custom_app_button is not None:
        add_custom_app_button.configure(
            fg_color=colors["accent"],
            hover_color=colors["accent_hover"],
            text_color="#FFFFFF",
        )

    for button, _ in application_buttons:
        button.configure(
            fg_color=colors["button"],
            hover_color=colors["hover"],
        )

    for button in custom_management_buttons:
        button.configure(
            fg_color=colors["button"],
            hover_color=colors["hover"],
            text_color=colors["text"],
        )

    usage_stats_button.configure(
        fg_color=colors["accent"],
        hover_color=colors["accent_hover"],
        text_color="#FFFFFF",
    )
    theme_button.configure(
        text="Light Mode" if current_theme == "dark" else "Dark Mode",
        fg_color=colors["accent"],
        hover_color=colors["accent_hover"],
        text_color="#FFFFFF",
    )

    for stats_window in list(stats_windows):
        if not stats_window.winfo_exists():
            stats_windows.remove(stats_window)
            continue
        stats_window.configure(fg_color=colors["background"])
        for widget in stats_window.winfo_children():
            if isinstance(widget, customtkinter.CTkLabel):
                widget.configure(text_color=colors["text"], fg_color="transparent")

    if save_preference:
        try:
            with open(THEME_PATH, "w", encoding="utf-8") as theme_file:
                theme_file.write(current_theme)
        except OSError:
            pass


def toggle_theme():
    global current_theme
    current_theme = "dark" if current_theme == "light" else "light"
    apply_theme(save_preference=True)

# ==================== USAGE TRACKING ====================
def get_user32():
    import ctypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
    user32.IsWindowVisible.restype = ctypes.c_int
    user32.IsIconic.argtypes = [ctypes.c_void_p]
    user32.IsIconic.restype = ctypes.c_int
    user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
    user32.ShowWindow.restype = ctypes.c_int
    user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
    user32.SetForegroundWindow.restype = ctypes.c_int
    user32.PostMessageW.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint,
        ctypes.c_size_t,
        ctypes.c_ssize_t,
    ]
    user32.PostMessageW.restype = ctypes.c_int
    return user32


def get_window_handle(process_id):
    if sys.platform != "win32":
        return None

    import ctypes
    from ctypes import wintypes

    user32 = get_user32()
    found_handle = None
    callback_type = ctypes.WINFUNCTYPE(
        wintypes.BOOL, wintypes.HWND, wintypes.LPARAM
    )
    user32.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL
    user32.GetWindowThreadProcessId.argtypes = [
        wintypes.HWND, ctypes.POINTER(wintypes.DWORD)
    ]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD

    def visit_window(handle, _):
        nonlocal found_handle
        window_process_id = wintypes.DWORD()
        user32.GetWindowThreadProcessId(
            handle, ctypes.byref(window_process_id)
        )
        if window_process_id.value == process_id and user32.IsWindowVisible(handle):
            found_handle = handle
            return False
        return True

    callback = callback_type(visit_window)
    user32.EnumWindows(callback, 0)
    return found_handle


def restore_application_window(app_name, attempt=0):
    app = running_apps.get(app_name)
    if app is None or app["process"].poll() is not None:
        return

    handle = get_window_handle(app["process"].pid)
    if handle is None:
        if attempt < 10:
            window.after(
                200,
                lambda: restore_application_window(app_name, attempt + 1)
            )
        return

    user32 = get_user32()
    if user32.IsIconic(handle):
        user32.ShowWindow(handle, 9)  # SW_RESTORE
    user32.SetForegroundWindow(handle)


def close_application_window(process_id):
    handle = get_window_handle(process_id)
    if handle is None:
        return False

    user32 = get_user32()
    return bool(user32.PostMessageW(handle, 0x0010, 0, 0))  # WM_CLOSE


def finish_application(app_name, process):
    app = running_apps.get(app_name)
    if app is None or app["process"] is not process:
        return

    session = app["session"]
    if session is not None:
        end_usage(*session)
    running_apps.pop(app_name, None)


def check_webview(app_name, process):
    app = running_apps.get(app_name)
    if app is None or app["process"] is not process:
        return

    if process.poll() is not None:
        finish_application(app_name, process)
        return

    session = app["session"]
    if session is not None and time.monotonic() - app["last_heartbeat"] >= 30:
        try:
            update_usage_heartbeat(*session)
        except sqlite3.Error as e:
            print(f"Could not update usage heartbeat: {e}")
        app["last_heartbeat"] = time.monotonic()

    window.after(500, lambda: check_webview(app_name, process))

def format_duration(seconds):
    seconds = int(seconds or 0)
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    return f"{hours}h {minutes}m {seconds}s"

def get_usage_stats():
    return fetch_usage_stats(current_user_id)

def show_usage_stats():
    stats_window = customtkinter.CTkToplevel(window)
    stats_window.title("Usage Statistics")
    stats_window.geometry("520x460")
    stats_window.resizable(False, False)
    stats_window.transient(window)
    stats_windows.append(stats_window)

    def close_stats_window():
        if stats_window in stats_windows:
            stats_windows.remove(stats_window)
        stats_window.destroy()

    stats_window.protocol("WM_DELETE_WINDOW", close_stats_window)

    customtkinter.CTkLabel(
        stats_window,
        text="Loading statistics...",
        font=("Arial", 18, "bold")
    ).pack(pady=30)

    result_queue = queue.Queue()

    def load_stats():
        try:
            result_queue.put((True, get_usage_stats()))
        except sqlite3.Error as e:
            result_queue.put((False, str(e)))

    def display_stats():
        if not stats_window.winfo_exists():
            return

        try:
            success, result = result_queue.get_nowait()
        except queue.Empty:
            stats_window.after(100, display_stats)
            return

        for widget in stats_window.winfo_children():
            widget.destroy()

        if not success:
            customtkinter.CTkLabel(
                stats_window,
                text=f"Database is busy. Close DB Browser and try again.\n\n{result}",
                font=("Arial", 14),
                wraplength=470
            ).pack(padx=20, pady=30)
            return

        rows, total_seconds, sessions_count = result
        customtkinter.CTkLabel(
            stats_window,
            text="Usage Statistics",
            font=("Arial", 24, "bold")
        ).pack(pady=(20, 10))

        most_used = rows[0][0] if rows else "No usage recorded yet"
        overview = (
            f"Most used app: {most_used}\n"
            f"Total usage: {format_duration(total_seconds)}\n"
            f"Total sessions: {sessions_count}"
        )

        customtkinter.CTkLabel(
            stats_window,
            text=overview,
            font=("Arial", 16),
            justify="left"
        ).pack(pady=10, padx=20, anchor="w")

        details = "\n".join(
            f"{name}: {format_duration(seconds)} | {count} sessions"
            for name, seconds, count in rows
        ) or "Open an app to start collecting usage data."

        customtkinter.CTkLabel(
            stats_window,
            text=details,
            font=("Arial", 14),
            justify="left",
            wraplength=470
        ).pack(pady=10, padx=20, anchor="w")

        apply_theme()

    threading.Thread(target=load_stats, daemon=True).start()
    stats_window.after(100, display_stats)


def refresh_custom_apps():
    global custom_app_widgets, custom_app_images, custom_app_buttons
    global custom_management_buttons, application_buttons

    for row in custom_app_widgets:
        if row.winfo_exists():
            row.destroy()
    application_buttons = [
        (button, name) for button, name in application_buttons
        if button not in custom_app_buttons
    ]
    custom_app_widgets = []
    custom_app_images = {}
    custom_app_buttons = []
    custom_management_buttons = []

    try:
        apps = get_custom_apps(current_user_id)
    except sqlite3.Error as exc:
        messagebox.showerror("Database Error", f"Could not load My Apps:\n{exc}", parent=window)
        return

    for app_id, name, url, icon_path, _created_at in apps:
        row = customtkinter.CTkFrame(sidebar_items, fg_color="transparent")
        row.pack(fill="x", padx=S(3), pady=(BTN_PAD, S(6)))
        icon = load_custom_icon(icon_path, size=(34, 34))
        open_button = customtkinter.CTkButton(
            row,
            image=icon,
            text=name,
            compound="left",
            anchor="w",
            width=max(S(70), SIDEBAR_W - S(112)),
            height=BTN_H,
            cursor="hand2",
            corner_radius=14,
            fg_color=THEMES[current_theme]["button"],
            hover_color=THEMES[current_theme]["hover"],
        )
        open_button.pack(side="left", fill="x", expand=True, padx=(0, S(3)))
        open_button.configure(command=lambda selected_id=app_id: open_custom_app(selected_id))

        edit_button = customtkinter.CTkButton(
            row,
            text="Edit",
            width=S(42),
            height=BTN_H,
            command=lambda selected_id=app_id: show_custom_app_dialog(selected_id),
            fg_color=THEMES[current_theme]["button"],
            hover_color=THEMES[current_theme]["hover"],
            text_color=THEMES[current_theme]["text"],
        )
        edit_button.pack(side="left", padx=(0, S(3)))
        delete_button = customtkinter.CTkButton(
            row,
            text="Del",
            width=S(38),
            height=BTN_H,
            command=lambda selected_id=app_id: confirm_delete_custom_app(selected_id),
            fg_color=THEMES[current_theme]["button"],
            hover_color=THEMES[current_theme]["hover"],
            text_color=THEMES[current_theme]["text"],
        )
        delete_button.pack(side="left")

        application_buttons.append((open_button, name))
        custom_app_buttons.append(open_button)
        custom_management_buttons.extend((edit_button, delete_button))
        custom_app_widgets.append(row)
        if icon is not None:
            custom_app_images[app_id] = icon

    apply_theme()


def open_custom_app(app_id):
    try:
        app_data = get_custom_app(current_user_id, app_id)
    except sqlite3.Error as exc:
        messagebox.showerror("Database Error", f"Could not open this app:\n{exc}", parent=window)
        return
    if app_data is None:
        messagebox.showerror("App Unavailable", "This app does not belong to the current account.", parent=window)
        refresh_custom_apps()
        return
    _app_id, name, url, _icon_path, _created_at = app_data
    open_site(name, url, app_key=f"custom:{app_id}")


def confirm_delete_custom_app(app_id):
    try:
        app_data = get_custom_app(current_user_id, app_id)
    except sqlite3.Error as exc:
        messagebox.showerror("Database Error", f"Could not delete this app:\n{exc}", parent=window)
        return
    if app_data is None:
        refresh_custom_apps()
        return
    if not messagebox.askyesno(
        "Delete App",
        f"Delete {app_data[1]} from My Apps? Previous usage sessions will remain.",
        parent=window,
    ):
        return
    try:
        deleted = delete_custom_app(current_user_id, app_id)
        if deleted:
            cleanup_custom_icon(app_data[3])
            refresh_custom_apps()
    except sqlite3.Error as exc:
        messagebox.showerror("Database Error", f"Could not delete this app:\n{exc}", parent=window)


def show_custom_app_dialog(app_id=None):
    editing = app_id is not None
    try:
        app_data = get_custom_app(current_user_id, app_id) if editing else None
    except sqlite3.Error as exc:
        messagebox.showerror("Database Error", f"Could not load this app:\n{exc}", parent=window)
        return
    if editing and app_data is None:
        messagebox.showerror("App Unavailable", "This app does not belong to the current account.", parent=window)
        refresh_custom_apps()
        return

    dialog = customtkinter.CTkToplevel(window)
    dialog.title("Edit App" if editing else "Add App")
    dialog.geometry("480x390")
    dialog.resizable(False, False)
    dialog.transient(window)
    dialog.grab_set()

    name_entry = customtkinter.CTkEntry(dialog, placeholder_text="App Name", width=390)
    name_entry.pack(padx=24, pady=(24, 10))
    url_entry = customtkinter.CTkEntry(dialog, placeholder_text="Website URL (https://...)", width=390)
    url_entry.pack(padx=24, pady=10)
    if editing:
        name_entry.insert(0, app_data[1])
        url_entry.insert(0, app_data[2])

    selected = {
        "image": None,
        "path": app_data[3] if editing else None,
        "auto_fetched_url": None,
    }
    preview_label = customtkinter.CTkLabel(dialog, text="No icon selected", width=78, height=68)
    preview_label.pack(pady=(3, 8))

    def show_preview():
        try:
            if selected["image"] is not None:
                image = selected["image"].copy()
            elif selected["path"] and os.path.isfile(selected["path"]):
                image = Image.open(selected["path"]).convert("RGBA")
            else:
                preview_label.configure(image=None, text="No icon selected")
                preview_label.image = None
                return
            image.thumbnail((56, 56), Image.Resampling.LANCZOS)
            preview = customtkinter.CTkImage(light_image=image, dark_image=image, size=image.size)
            preview_label.configure(image=preview, text="")
            preview_label.image = preview
        except (OSError, ValueError):
            preview_label.configure(image=None, text="Icon unavailable")
            preview_label.image = None

    show_preview()

    def choose_icon():
        path = filedialog.askopenfilename(
            parent=dialog,
            title="Choose an App Icon",
            filetypes=[("Supported images", "*.png *.jpg *.jpeg *.ico"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            with Image.open(path) as image:
                image.load()
                selected["image"] = image.convert("RGBA")
            selected["path"] = None
            show_preview()
        except (OSError, ValueError) as exc:
            messagebox.showerror("Invalid Icon", f"Could not open this image:\n{exc}", parent=dialog)

    def choose_favicon():
        url = url_entry.get().strip()
        try:
            normalize_custom_app_url(url)
        except ValueError as exc:
            messagebox.showerror("Invalid URL", str(exc), parent=dialog)
            return
        favicon_button.configure(state="disabled", text="Loading...")

        def download():
            try:
                image = fetch_favicon(url)
                result = (True, image)
            except Exception:
                result = (False, None)

            def finish_download():
                if not dialog.winfo_exists():
                    return
                favicon_button.configure(state="normal", text="Try Website Icon")
                if result[0]:
                    selected["image"] = result[1]
                    selected["path"] = None
                    show_preview()
                else:
                    messagebox.showinfo(
                        "Icon Not Available",
                        "The website icon could not be downloaded. You can choose an image file instead.",
                        parent=dialog,
                    )

            try:
                dialog.after(0, finish_download)
            except Exception:
                pass

        threading.Thread(target=download, daemon=True).start()

    def auto_fetch_favicon(_event=None):
        url = url_entry.get().strip()
        if selected["image"] is not None or selected["path"]:
            return
        if not url or selected["auto_fetched_url"] == url:
            return
        selected["auto_fetched_url"] = url
        choose_favicon()

    url_entry.bind("<FocusOut>", auto_fetch_favicon, add="+")

    icon_buttons = customtkinter.CTkFrame(dialog, fg_color="transparent")
    icon_buttons.pack(pady=(0, 12))
    customtkinter.CTkButton(icon_buttons, text="Upload Icon", command=choose_icon).pack(side="left", padx=6)
    favicon_button = customtkinter.CTkButton(
        icon_buttons, text="Try Website Icon", command=choose_favicon
    )
    favicon_button.pack(side="left", padx=6)

    def save_app():
        name = name_entry.get().strip()
        raw_url = url_entry.get().strip()
        if not name:
            messagebox.showerror("Invalid App", "App name cannot be empty.", parent=dialog)
            return
        try:
            normalized_url = normalize_custom_app_url(raw_url)
        except ValueError as exc:
            messagebox.showerror("Invalid URL", str(exc), parent=dialog)
            return

        new_icon_path = selected["path"]
        created_icon_path = None
        try:
            if selected["image"] is not None:
                created_icon_path = save_custom_icon(selected["image"])
                new_icon_path = created_icon_path
            if editing:
                saved = update_custom_app(
                    current_user_id, app_id, name, normalized_url, new_icon_path
                )
            else:
                add_custom_app(current_user_id, name, normalized_url, new_icon_path)
                saved = True
            if not saved:
                if created_icon_path:
                    cleanup_custom_icon(created_icon_path)
                messagebox.showerror("App Unavailable", "This app could not be updated.", parent=dialog)
                return
        except sqlite3.IntegrityError:
            if created_icon_path:
                cleanup_custom_icon(created_icon_path)
            messagebox.showerror(
                "Duplicate App",
                "This website is already in My Apps for this account.",
                parent=dialog,
            )
            return
        except (sqlite3.Error, OSError, ValueError) as exc:
            if created_icon_path:
                cleanup_custom_icon(created_icon_path)
            messagebox.showerror("Could Not Save App", str(exc), parent=dialog)
            return

        if editing and app_data[3] != new_icon_path:
            cleanup_custom_icon(app_data[3])
        dialog.destroy()
        refresh_custom_apps()

    footer = customtkinter.CTkFrame(dialog, fg_color="transparent")
    footer.pack(side="bottom", pady=(5, 20))
    customtkinter.CTkButton(
        footer, text="Save" if editing else "Add App", command=save_app
    ).pack(side="left", padx=8)
    customtkinter.CTkButton(
        footer, text="Cancel", command=dialog.destroy, fg_color="#666666"
    ).pack(side="left", padx=8)

# ==================== OPEN WEBSITE ====================
def open_site(title, url, app_key=None):
    app_key = app_key or f"site:{title}"
    existing_app = running_apps.get(app_key)
    if existing_app is not None:
        if existing_app["process"].poll() is None:
            restore_application_window(app_key)
            return
        finish_application(app_key, existing_app["process"])

    args = ["--webview", title, url]

    if getattr(sys, "frozen", False):
        cmd = [sys.executable] + args
    else:
        cmd = [sys.executable, __file__] + args

    try:
        process = subprocess.Popen(cmd)
        running_apps[app_key] = {
            "title": title,
            "process": process,
            "session": start_usage(title),
            "last_heartbeat": time.monotonic(),
        }
        check_webview(app_key, process)
    except Exception as e:
        from tkinter import messagebox

        messagebox.showerror("Application Error", f"Could not open {title}:\n{e}")

# ==================== CLOSE APPLICATION ====================
def on_close():
    global shutting_down
    if shutting_down:
        return
    shutting_down = True

    for app in running_apps.values():
        close_application_window(app["process"].pid)

    finish_shutdown()


def finish_shutdown():
    global shutdown_attempts

    live_apps = [
        (app_name, app["process"])
        for app_name, app in running_apps.items()
        if app["process"].poll() is None
    ]
    if not live_apps:
        for app_name, app in list(running_apps.items()):
            finish_application(app_name, app["process"])
        window.destroy()
        return

    shutdown_attempts += 1
    if shutdown_attempts >= 100:
        for app_name, process in live_apps:
            process.terminate()
            finish_application(app_name, process)
        window.destroy()
        return

    for _, process in live_apps:
        close_application_window(process.pid)
    window.after(100, finish_shutdown)

# ==================== BUTTON CREATION ====================
def make_button(logo, title, url):
    btn = customtkinter.CTkButton(
        sidebar_items,
        image=logo,
        text="",
        width=SIDEBAR_W - S(30),
        height=BTN_H,
        cursor="hand2",
        corner_radius=50,
        fg_color=THEMES[current_theme]["button"],
        hover_color=THEMES[current_theme]["hover"]
    )
    btn.pack(side="top", pady=(BTN_PAD, S(8)))
    btn.configure(command=lambda: (animate_press(btn), open_site(title, url)))
    application_buttons.append((btn, title))

# ==================== WINDOW EVENTS ====================
window.protocol("WM_DELETE_WINDOW", on_close)
window.after(250, set_icon)

# ==================== TITLE BAR ====================
title_bar = customtkinter.CTkFrame(
    window,
    height=TITLE_H,
    fg_color=THEMES[current_theme]["panel"],
    corner_radius=0
)
title_bar.pack(side="top", fill="x")
title_bar.pack_propagate(False)

title_label = customtkinter.CTkLabel(
    title_bar,
    text="Social-Application-System",
    font=("Courier", S(30), "bold"),
    text_color=THEMES[current_theme]["text"],
)
title_label.place(relx=0.5, rely=0.5, anchor="center")

# ==================== SIDEBAR ====================
sidebar = customtkinter.CTkFrame(
    window,
    fg_color=THEMES[current_theme]["panel"],
    width=SIDEBAR_W,
    border_width=2,
    border_color=THEMES[current_theme]["panel"]
)
sidebar.pack(side="left", fill="y")
sidebar.pack_propagate(False)

# ==================== CONTENT ====================
content = customtkinter.CTkFrame(
    window,
    fg_color=THEMES[current_theme]["background"],
    corner_radius=0
)
content.pack(side="left", fill="both", expand=True)

action_bar = customtkinter.CTkFrame(content, fg_color="transparent")
action_bar.pack(side="bottom", fill="x", padx=S(18), pady=(S(4), S(12)))

theme_button = customtkinter.CTkButton(
    action_bar,
    text="Light Mode" if current_theme == "dark" else "Dark Mode",
    command=toggle_theme,
    width=S(125),
    height=S(38),
    fg_color=THEMES[current_theme]["accent"],
    hover_color=THEMES[current_theme]["accent_hover"],
    text_color="#FFFFFF",
)
theme_button.pack(side="right", padx=(S(8), 0))

usage_stats_button = customtkinter.CTkButton(
    action_bar,
    text="Usage Statistics",
    command=show_usage_stats,
    width=S(150),
    height=S(38),
    fg_color=THEMES[current_theme]["accent"],
    hover_color=THEMES[current_theme]["accent_hover"],
    text_color="#FFFFFF",
)
usage_stats_button.pack(side="right")

# ==================== WELCOME MESSAGE ====================
welcome_text = f"Welcome, {current_user}" if current_user else ""

welcome_label = customtkinter.CTkLabel(
    content,
    text=welcome_text,
    font=("Courier", S(35), "bold"),
    bg_color=THEMES[current_theme]["background"],
    text_color=THEMES[current_theme]["text"],
)
welcome_label.pack(side="bottom", pady=20)

# ==================== BACKGROUND IMAGE ====================
original_background_image = Image.open(
    resource_path(f"{IMG_DIR}/55.png")
).convert("RGBA")
background_image = customtkinter.CTkImage(
    light_image=original_background_image,
    size=(1, 1),
)
background_area = customtkinter.CTkFrame(
    content,
    fg_color="transparent",
    corner_radius=0,
)
background_area.pack(side="top", fill="both", expand=True)
background_label = customtkinter.CTkLabel(
    background_area,
    image=background_image,
    text="",
    fg_color="transparent",
)
background_label.place(relx=0.5, rely=0.5, anchor="center")

background_resize_job = None
background_display_size = None


def resize_background_image():
    global background_resize_job, background_display_size
    background_resize_job = None
    if not background_area.winfo_exists():
        return

    widget_scale = background_area._get_widget_scaling()
    available_width = min(
        int(background_area.winfo_width() / widget_scale) - S(32),
        BG_SIZE,
    )
    available_height = min(
        int(background_area.winfo_height() / widget_scale) - S(32),
        BG_SIZE,
    )
    if min(available_width, available_height) < 1:
        return

    resized_image = resize_image_to_fit(
        original_background_image,
        (available_width, available_height),
    )
    if resized_image.size == background_display_size:
        return

    background_display_size = resized_image.size
    background_image.configure(
        light_image=resized_image,
        size=resized_image.size,
    )
    background_label.configure(
        width=resized_image.width,
        height=resized_image.height,
    )


def schedule_background_resize(_event=None):
    global background_resize_job
    if background_resize_job is not None:
        window.after_cancel(background_resize_job)
    delay = 0 if background_display_size is None else 80
    background_resize_job = window.after(delay, resize_background_image)


background_area.bind("<Configure>", schedule_background_resize, add="+")
window.after_idle(schedule_background_resize)

# ==================== SIDEBAR TITLE ====================
sidebar_title = customtkinter.CTkLabel(
    sidebar,
    text="Choose Login app",
    height=40,
    width=100,
    font=("Courier", S(18), "bold"),
    text_color=THEMES[current_theme]["text"],
    fg_color="transparent"
)
sidebar_title.pack(side="top", padx=4, pady=(S(8), S(5)))

sidebar_items = customtkinter.CTkScrollableFrame(
    sidebar,
    width=SIDEBAR_W - S(12),
    fg_color=THEMES[current_theme]["panel"],
    scrollbar_button_color=THEMES[current_theme]["scrollbar"],
    scrollbar_button_hover_color=THEMES[current_theme]["hover"],
    corner_radius=0,
)
sidebar_items.pack(side="top", fill="both", expand=True, padx=S(3), pady=S(3))

# ==================== SOCIAL APPS ====================
SITES = [
    ("fb.png", (42, 42), "Facebook", "https://www.facebook.com"),
    ("yt.png", (42, 42), "YouTube", "https://www.youtube.com"),
    ("ins.png", (42, 42), "Instagram", "https://www.instagram.com"),
    ("gm.png", (42, 42), "Gmail", "https://mail.google.com"),
    ("wa.png", (42, 42), "WhatsApp", "https://web.whatsapp.com"),
    ("ln.png", (42, 42), "LinkedIn", "https://www.linkedin.com"),
    ("git.png", (42, 42), "GitHub", "https://www.github.com"),
    ("tiktok.png", (42, 42), "TikTok", "https://www.tiktok.com/"),
    ("google.png", (42, 42), "Google", "https://www.google.com/"),
]

for file, size, name, link in SITES:
    make_button(make_logo(file, size), name, link)

custom_apps_heading = customtkinter.CTkLabel(
    sidebar_items,
    text="My Apps",
    font=("Arial", S(16), "bold"),
    text_color=THEMES[current_theme]["text"],
    anchor="w",
)
custom_apps_heading.pack(fill="x", padx=S(8), pady=(S(10), S(4)))
add_custom_app_button = customtkinter.CTkButton(
    sidebar_items,
    text="+ Add App",
    height=S(38),
    command=lambda: show_custom_app_dialog(),
    state="normal" if current_user_id is not None else "disabled",
    fg_color=THEMES[current_theme]["accent"],
    hover_color=THEMES[current_theme]["accent_hover"],
    text_color="#FFFFFF",
)
add_custom_app_button.pack(fill="x", padx=S(5), pady=(S(2), S(8)))
refresh_custom_apps()
apply_theme()

# ==================== START APPLICATION ====================
window.mainloop()
