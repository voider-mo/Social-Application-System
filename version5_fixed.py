import os
import sys
import sqlite3
import subprocess
import runpy
import customtkinter as ctk
from tkinter import messagebox
from PIL import Image
from database import authenticate_user, initialize_database, register_user
from utils import resource_path

if getattr(sys, "frozen", False) and any(
    arg in ("--main-app", "--webview") for arg in sys.argv[1:]
):
    if "--main-app" in sys.argv:
        sys.argv.remove("--main-app")
    runpy.run_path(resource_path("main.py"), run_name="__main__")
    raise SystemExit(0)

# ==================== DATABASE ACTIONS ====================

def register():
    username = username_entry.get().strip()
    password = password_entry.get()
    email = email_entry.get().strip()
    phone = phone_entry.get().strip()
    if not all([username, password, email, phone]):
        messagebox.showerror(
            "Error",
            "Please fill all fields"
        )
        return
    try:
        register_user(username, password, email, phone)
        messagebox.showinfo(
            "Success",
            "Account created successfully!"
        )
        show_login()
    except Exception as e:
        if isinstance(e, sqlite3.IntegrityError):
            messagebox.showerror(
                "Error",
                "Username or Email already exists"
            )
        else:
            messagebox.showerror("Database Error", f"Could not create account:\n{e}")

def login():
    username = username_entry.get().strip()
    password = password_entry.get()
    if not username or not password:
        messagebox.showerror(
            "Error",
            "Please fill all fields"
        )
        return
    try:
        result = authenticate_user(username, password)
    except Exception as e:
        messagebox.showerror("Database Error", f"Could not check login:\n{e}")
        return
    if result:
        user_id, username = result
        project_dir = os.path.dirname(os.path.abspath(__file__))
        main_path = resource_path("main.py")
        try:
            if getattr(sys, "frozen", False):
                command = [sys.executable, "--main-app"]
            else:
                command = [sys.executable, main_path]
            command.extend([f"--user={username}", f"--user-id={user_id}"])
            launch_process = subprocess.Popen(
                command,
                cwd=project_dir,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True
            )

            def check_main_application():
                if launch_process.poll() is None:
                    app.destroy()
                else:
                    startup_output = launch_process.communicate()[0].strip()
                    messagebox.showerror(
                        "Application Error",
                        "The main application closed while starting.\n\n"
                        f"{startup_output or 'Check that its dependencies and image files are available.'}"
                    )

            app.after(1200, check_main_application)
        except Exception as e:
            messagebox.showerror(
                "Error",
                f"Could not open application:\n{e}"
            )
    else:
        messagebox.showerror(
            "Login Failed",
            "Invalid username or password"
        )

# ==================== WINDOW MANAGEMENT ====================

def clear_window():
    for widget in app.winfo_children():
        widget.destroy()

def toggle_password():
    password_entry.configure(
        show="" if show_password.get() else "*"
    )

# ==================== UI LAYOUT ====================

def build_layout():
    clear_window()
    left_frame = ctk.CTkFrame(
        app,
        fg_color="#050505",
        corner_radius=0
    )
    left_frame.place(
        relx=0,
        rely=0,
        relwidth=0.5,
        relheight=1.0
    )
    right_frame = ctk.CTkFrame(
        app,
        fg_color="#FFFFFF",
        corner_radius=0
    )
    right_frame.place(
        relx=0.5,
        rely=0,
        relwidth=0.5,
        relheight=1.0
    )
    image_path = resource_path("c.png")
    if os.path.exists(image_path):
        pil_img = Image.open(image_path).resize(
            (500, 1000),
            Image.Resampling.LANCZOS
        )
        bg_image = ctk.CTkImage(
            light_image=pil_img,
            dark_image=pil_img,
            size=(500, 500)
        )
        bg_label = ctk.CTkLabel(
            right_frame,
            image=bg_image,
            text=""
        )
        bg_label.place(
            relx=0,
            rely=0,
            relwidth=1,
            relheight=1
        )
    return left_frame

# ==================== LOGIN PAGE ====================

def show_login():
    left_frame = build_layout()
    global username_entry
    global password_entry
    global show_password
    container = ctk.CTkFrame(
        left_frame,
        fg_color="transparent"
    )
    container.place(
        relx=0.5,
        rely=0.5,
        anchor="center"
    )
    ctk.CTkLabel(
        container,
        text="Log in",
        font=("Arial", 28, "bold"),
        text_color="#f3faf6"
    ).pack(
        pady=(0, 20),
        anchor="w"
    )
    username_entry = ctk.CTkEntry(
        container,
        placeholder_text="Enter Username",
        width=280,
        height=42
    )
    username_entry.pack(pady=8)
    password_entry = ctk.CTkEntry(
        container,
        placeholder_text="Enter Password",
        show="*",
        width=280,
        height=42
    )
    password_entry.pack(pady=8)
    show_password = ctk.BooleanVar(value=False)
    ctk.CTkCheckBox(
        container,
        text="Show Password",
        variable=show_password,
        command=toggle_password
    ).pack(
        pady=5,
        anchor="w"
    )
    ctk.CTkButton(
        container,
        text="Log in",
        width=280,
        height=42,
        command=login,
        fg_color="#2f4f4f",
        hover_color="#1f3636"
    ).pack(pady=15)
    ctk.CTkButton(
        container,
        text="Create Account",
        width=280,
        height=35,
        command=show_register,
        fg_color="transparent",
        text_color="#2f4f4f",
        hover_color="#e5e7eb"
    ).pack(pady=2)

# ==================== REGISTER PAGE ====================

def show_register():
    left_frame = build_layout()
    global username_entry
    global password_entry
    global email_entry
    global phone_entry
    container = ctk.CTkFrame(
        left_frame,
        fg_color="transparent"
    )
    container.place(
        relx=0.5,
        rely=0.5,
        anchor="center"
    )
    ctk.CTkLabel(
        container,
        text="Create Account",
        font=("Arial", 24, "bold"),
        text_color="#fafafa"
    ).pack(
        pady=(0, 15),
        anchor="w"
    )
    username_entry = ctk.CTkEntry(
        container,
        placeholder_text="Enter Username",
        width=280,
        height=38
    )
    username_entry.pack(pady=6)
    password_entry = ctk.CTkEntry(
        container,
        placeholder_text="Enter Password",
        show="*",
        width=280,
        height=38
    )
    password_entry.pack(pady=6)
    email_entry = ctk.CTkEntry(
        container,
        placeholder_text="Enter Email",
        width=280,
        height=38
    )
    email_entry.pack(pady=6)
    phone_entry = ctk.CTkEntry(
        container,
        placeholder_text="Enter Phone",
        width=280,
        height=38
    )
    phone_entry.pack(pady=6)
    ctk.CTkButton(
        container,
        text="Register",
        width=280,
        height=40,
        command=register,
        fg_color="#2f4f4f",
        hover_color="#1f3636"
    ).pack(pady=12)
    ctk.CTkButton(
        container,
        text="Back To Login",
        width=280,
        height=32,
        command=show_login,
        fg_color="transparent",
        text_color="#2f4f4f",
        hover_color="#e5e7eb"
    ).pack(pady=2)

# ==================== MAIN INITIALIZATION ====================
ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")
try:
    initialize_database()
except Exception as e:
    messagebox.showerror("Database Error", f"Could not initialize the database:\n{e}")
    raise SystemExit(1)
app = ctk.CTk()
app.title("Login System")
app.geometry("900x500")
app.resizable(False, False)
show_login()
app.mainloop()
