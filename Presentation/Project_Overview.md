# Social Application System

## Project description

Social Application System is a Python desktop application that combines local account access, shortcuts to selected websites, separate website windows, and per-user usage summaries. The login and registration screens are built with CustomTkinter. SQLite stores account and usage-session records. PyWebView displays each selected website in its own process and window.

This overview describes the existing project files. It does not include database records or personal usage figures.

## Python and dependencies

- Python 3.10 or newer
- `customtkinter==6.0.0`
- `pywebview==6.2.1`
- `Pillow==13.0.0`

The packages above are listed in `requirements.txt`. The application also uses Python standard-library modules for subprocess management, threading, SQLite, and Windows window control.

## Installation

Open PowerShell in the project folder and create a virtual environment:

```powershell
py -3.10 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Use a newer Python version if Python 3.10 is not installed.

## Run the application

From the project folder, start the login and registration interface:

```powershell
python version5_fixed.py
```

After a successful login, that entry point starts `main.py` and passes the current account ID and username. The main window launches selected websites as separate PyWebView processes. Starting `main.py` directly is primarily useful for development because normal use begins with the login screen.

## Database initialization and usage tracking

`database.py` owns the SQLite connection, database initialization, table definitions, and SQL helper functions. On application startup, it creates any required tables with `CREATE TABLE IF NOT EXISTS` while keeping existing data in `appguard.db`.

The current database schema contains:

- `users` for local account fields.
- `usage_sessions` for application name, start time, heartbeat time, end time, duration, and the related user ID.

When a website process starts, the application records a usage session. It checks the process regularly and updates the session heartbeat about every 30 seconds. A normal close stores the end time and final duration. On the next startup, open sessions left by an unexpected close are recovered using their last saved `last_seen` time so downtime is not counted as active use. Statistics are grouped by application for the signed-in user.

The SQLite file is local to the project folder. Keep `appguard.db` when updating the application if you need to preserve existing accounts and statistics.

## Project structure

```text
Social-Application-System/
├── version5_fixed.py       # Login and registration UI; starts the main app
├── main.py                 # Main UI, website windows, theme, and usage flow
├── database.py             # SQLite connection, schema, queries, and sessions
├── utils.py                # Resource paths and image helpers
├── requirements.txt        # Python package dependencies
├── README.md               # Project setup and usage documentation
├── appguard.db             # Local account and usage database
├── theme.txt               # Saved UI theme choice
├── c.png                   # Login-screen image resource
└── for webview image/      # App icons and background images
```

The presentation files are stored separately in `Presentation/`; they are not part of the application runtime.

## Current implementation notes

- The website list is configured in `main.py` and includes Facebook, YouTube, Instagram, Gmail, WhatsApp, LinkedIn, GitHub, TikTok, and Google.
- The main application supports dark and light themes and saves the selected theme in `theme.txt`.
- Website-window restore behavior uses Windows-specific APIs.
- The current login code stores passwords as text and compares them directly. Password hashing is not implemented; the presentation identifies this as a limitation rather than claiming the passwords are protected by hashing.
- The project currently displays text summaries and does not implement statistics export or charts.
