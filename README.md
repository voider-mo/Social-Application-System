# Social Application System

A Windows desktop application that provides a login and registration screen, opens social websites in independent PyWebView windows, and records per-user usage statistics in SQLite.

## Requirements

- Python 3.10 or newer (the project was checked with Python 3.14)
- Windows is recommended because the project uses CustomTkinter and PyWebView's Windows webview backend.

## Install

Open PowerShell in the project folder and install the listed packages:

```powershell
python -m pip install -r requirements.txt
```

## Run

Start the login and registration window with:

```powershell
python version5_fixed.py
```

After a successful login, the program starts `main.py` and passes the account ID and username to it. To open the main window directly for development, use `python main.py`; usage tracking requires a valid user ID supplied by the login screen.

## Application windows

Each selected site runs in its own PyWebView process and opens maximized in a standard Windows window, with its title bar, window controls, and taskbar entry. Minimizing a window leaves its process and page running. Selecting an app that is already open restores and foregrounds that same window instead of launching another one. Closing one site ends only its process and usage session. Closing the main application asks all of its child windows to close gracefully; a child that does not close within 10 seconds is terminated during shutdown.

The main screen uses a scrollable sidebar for Facebook, YouTube, Instagram, Gmail, WhatsApp, LinkedIn, GitHub, TikTok, and Google. Usage Statistics and the Dark Mode/Light Mode toggle sit beside each other at the bottom right. Theme choice is saved in `theme.txt` and updates any open Usage Statistics window. The old App Info image and presentation entry have been removed.

## Database

`database.py` owns SQLite connections, schema creation and migration, account registration and login queries, custom-app queries, usage-session writes and recovery, heartbeat updates, and usage-statistics queries. Both entry points call the same initializer before showing their main window. It creates `users`, `usage_sessions`, and `custom_apps` when needed and adds missing columns to older databases. Existing accounts, IDs, and usage sessions are retained. The database is stored beside the source files when running Python, or beside the executable in a PyInstaller build. Keep `appguard.db` there to retain accounts and statistics. The UI files call database functions and do not contain SQL statements.

New accounts store a versioned `pbkdf2_sha256` password hash in the existing `users.password` column, with a random per-account salt and the iteration count. Older accounts remain usable: after a correct login, the plaintext value is replaced in the same row with a hash. Wrong passwords do not trigger migration. Password hashing uses only Python's standard library.

Custom apps belong to the signed-in account through `custom_apps.user_id`. Each database read, edit, and deletion is scoped to that account. Duplicate website URLs are rejected per user. Optional PNG, JPEG, or ICO images are converted to PNG files under `app_data/custom_icons/`; icon files are not stored in SQLite. Deleting a custom app leaves its historical usage sessions intact.

While a website window is open, the main application saves a usage heartbeat every 30 seconds. On the next start, unfinished sessions are closed using the last saved heartbeat, so time while the program was closed is not added to usage. Older sessions without heartbeat data are recovered using their start time and the recovery time. Normal exits save their end time and measured duration.

## Project files

```text
version5_fixed.py       Login and registration entry point
main.py                 Main application and usage statistics
database.py             Shared SQLite setup and session recovery
utils.py                Resource path helper and window utility
appguard.db             SQLite data created at first run
c.png                   Login screen image
for webview image/      Application icons and images
requirements.txt        Python package dependencies
theme.txt               Saved main-window theme, created on first change
app_data/custom_icons/  User-selected custom app icons, created when needed
tests/                  Isolated database and account-security tests
```
