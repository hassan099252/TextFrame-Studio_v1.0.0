"""TextFrame Studio - local Flask application with a PyWebView desktop shell."""

from __future__ import annotations

import json
import base64
import binascii
import ctypes
import inspect
import os
import re
import subprocess
import struct
import sys
import time
from datetime import datetime
from html import escape
from pathlib import Path
from typing import Any

from flask import Flask, jsonify, request, send_from_directory


def bundle_base() -> Path:
    """Resolve read-only resources from the temporary bundle or source tree."""
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS).resolve()
    return Path(__file__).resolve().parent


def writable_base() -> Path:
    """Keep runtime-created files next to the executable, not in _MEIPASS."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


BASE_DIR = bundle_base()
WRITABLE_DIR = writable_base()
TEMPLATE_DIR = BASE_DIR / "templates"
STATIC_DIR = BASE_DIR / "static"
ASSET_DIR = BASE_DIR / "assets"
ICON_PATH = ASSET_DIR / "icon.ico"
EXPORT_DIR = WRITABLE_DIR / "exports"
CUSTOM_TEMPLATE_DIR = WRITABLE_DIR / "templates"
TEMPLATE_DIR.mkdir(exist_ok=True)
STATIC_DIR.mkdir(exist_ok=True)
EXPORT_DIR.mkdir(exist_ok=True)
ASSET_DIR.mkdir(exist_ok=True)
CUSTOM_TEMPLATE_DIR.mkdir(exist_ok=True)

app = Flask(__name__, static_folder=str(STATIC_DIR), static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = 100 * 1024 * 1024
_webview_window = None


def set_windows_app_user_model_id() -> None:
    """Give the desktop window a stable identity for taskbar and shortcut grouping."""
    if os.name != "nt":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "TextFrameStudio.TextFrameStudio"
        )
    except (AttributeError, OSError):
        pass


def apply_window_icon() -> None:
    """Apply the bundled TF icon to the actual Win32 TextFrame Studio window."""
    if os.name != "nt" or not ICON_PATH.exists():
        return
    user32 = ctypes.windll.user32
    shell32 = ctypes.windll.shell32
    try:
        user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
        user32.FindWindowW.restype = ctypes.c_void_p
        user32.SendMessageW.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint,
            ctypes.c_size_t,
            ctypes.c_size_t,
        ]
        user32.SendMessageW.restype = ctypes.c_size_t
        user32.LoadImageW.argtypes = [
            ctypes.c_void_p,
            ctypes.c_wchar_p,
            ctypes.c_uint,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
        ]
        user32.LoadImageW.restype = ctypes.c_void_p
    except (AttributeError, OSError):
        return

    hwnd = None
    for _ in range(30):
        hwnd = user32.FindWindowW(None, "TextFrame Studio")
        if hwnd:
            break
        time.sleep(0.1)
    if not hwnd:
        return

    icon_path = str(ICON_PATH.resolve())
    for icon_message, size in ((0, 16), (1, 32)):
        icon_handle = user32.LoadImageW(
            None, icon_path, 1, size, size, 0x00000010
        )
        if icon_handle:
            user32.SendMessageW(hwnd, 0x0080, icon_message, icon_handle)


def on_window_shown() -> None:
    """PyWebView callback used after the native window becomes visible."""
    apply_window_icon()


def safe_slug(value: str, fallback: str = "textframe") -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:80] or fallback


def resolve_output_directory(requested: str | None) -> tuple[Path, bool]:
    """Resolve an optional user directory; invalid paths safely fall back to exports."""
    if not requested:
        return EXPORT_DIR, False
    try:
        path = Path(requested).expanduser()
        path.mkdir(parents=True, exist_ok=True)
        return path.resolve(), True
    except (OSError, ValueError):
        return EXPORT_DIR, False


def open_in_file_manager(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        os.startfile(str(path))
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


def choose_save_path(default_filename: str, output_directory: Path) -> tuple[Path | None, bool]:
    """Use a PyWebView Save As dialog when available, otherwise return None."""
    global _webview_window
    if _webview_window is None:
        return None, False
    try:
        import webview

        selected = _webview_window.create_file_dialog(
            webview.SAVE_DIALOG,
            directory=str(output_directory),
            save_filename=default_filename,
        )
        if not selected:
            return None, False
        path = Path(selected[0] if isinstance(selected, (tuple, list)) else selected)
        path.parent.mkdir(parents=True, exist_ok=True)
        return path.resolve(), True
    except Exception:
        return None, False


def template_files() -> list[Path]:
    paths = {path.resolve(): path for path in TEMPLATE_DIR.glob("*.json")}
    if CUSTOM_TEMPLATE_DIR.resolve() != TEMPLATE_DIR.resolve():
        paths.update({path.resolve(): path for path in CUSTOM_TEMPLATE_DIR.glob("*.json")})
    return sorted(paths.values(), key=lambda path: path.stem)


def load_template(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    data.setdefault("id", path.stem)
    data.setdefault("name", path.stem.replace("-", " ").title())
    data.setdefault("html", "{{body}}")
    data.setdefault("css", "")
    data.setdefault("thumbnail", "")
    data.setdefault("labels", [])
    return data


@app.get("/")
def index():
    return send_from_directory(STATIC_DIR, "index.html")


@app.get("/api/templates")
def get_templates():
    templates = []
    for path in template_files():
        try:
            templates.append(load_template(path))
        except (OSError, json.JSONDecodeError):
            continue
    return jsonify(templates)


@app.post("/api/templates")
def create_template():
    payload = request.get_json(silent=True) or {}
    name = str(payload.get("name", "")).strip()
    html = str(payload.get("html", "")).strip()
    css = str(payload.get("css", "")).strip()
    labels = payload.get("labels")
    if not name or not html:
        return jsonify({"error": "Template name and HTML are required."}), 400

    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "template"
    filename = f"{slug}.json"
    path = CUSTOM_TEMPLATE_DIR / filename
    counter = 2
    while path.exists():
        path = CUSTOM_TEMPLATE_DIR / f"{slug}-{counter}.json"
        counter += 1

    if not isinstance(labels, list) or not labels:
        placeholders = re.findall(r"\{\{label:([a-zA-Z0-9_-]+)\}\}", html)
        labels = [
            {"id": placeholder, "name": placeholder.replace("-", " ").replace("_", " ").title(), "default": placeholder}
            for placeholder in dict.fromkeys(placeholders)
        ]
    normalized_labels = []
    seen = set()
    for label in labels:
        if not isinstance(label, dict):
            continue
        label_id = safe_slug(str(label.get("id", "")), "")
        if not label_id or label_id in seen:
            continue
        seen.add(label_id)
        normalized_labels.append({
            "id": label_id,
            "name": str(label.get("name", label_id)).strip() or label_id,
            "default": str(label.get("default", label_id)),
        })

    data = {
        "id": path.stem,
        "name": name,
        "html": html,
        "css": css,
        "thumbnail": "",
        "labels": normalized_labels,
    }
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return jsonify(data), 201


@app.get("/api/render")
def render_template():
    """Return a server-rendered fragment for clients that cannot use the DOM renderer."""
    template_id = str(request.args.get("template", "minimal-dark"))
    path = next((item for item in template_files() if item.stem == template_id), None)
    if path is None or not path.exists():
        return jsonify({"error": "Template not found."}), 404
    data = load_template(path)
    title = escape(request.args.get("title", ""))
    body = escape(request.args.get("body", ""))
    html = data["html"].replace("{{title}}", title).replace("{{body}}", body)
    return jsonify({"html": html, "css": data["css"]})


@app.post("/api/export")
def export_png():
    payload = request.get_json(silent=True) or {}
    data_url = str(payload.get("data_url", payload.get("base64", "")))
    width = payload.get("width")
    height = payload.get("height")
    template_id = safe_slug(str(payload.get("template_id", "template")), "template")
    prefix = safe_slug(str(payload.get("prefix", payload.get("filename", "textframe"))), "textframe")
    output_directory = payload.get("output_directory")
    save_as = bool(payload.get("save_as", False))

    try:
        width = int(width)
        height = int(height)
    except (TypeError, ValueError):
        return jsonify({"error": "Width and height must be integers."}), 400
    if not (320 <= width <= 4096 and 320 <= height <= 4096):
        return jsonify({"error": "Dimensions must be between 320 and 4096 pixels."}), 400
    if width * height > 16_777_216:
        return jsonify({"error": "Canvas area exceeds the safe 4096x4096 limit."}), 400

    if "," in data_url:
        data_url = data_url.split(",", 1)[1]
    try:
        png_bytes = base64.b64decode(data_url, validate=True)
    except (binascii.Error, ValueError):
        return jsonify({"error": "Invalid PNG data URL."}), 400
    if not png_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return jsonify({"error": "Submitted image is not a PNG."}), 400
    if len(png_bytes) < 24:
        return jsonify({"error": "Submitted PNG is incomplete."}), 400
    rendered_width, rendered_height = struct.unpack(">II", png_bytes[16:24])
    if (rendered_width, rendered_height) != (width, height):
        return jsonify({
            "error": f"PNG dimensions {rendered_width}x{rendered_height} do not match requested {width}x{height}."
        }), 400

    resolved_directory, custom_directory = resolve_output_directory(
        str(output_directory).strip() if output_directory else None
    )
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    default_filename = f"{prefix}-{template_id}-{width}x{height}-{timestamp}.png"

    selected_path = None
    dialog_used = False
    if save_as:
        selected_path, dialog_used = choose_save_path(default_filename, resolved_directory)
    if selected_path is None:
        resolved_directory.mkdir(parents=True, exist_ok=True)
        selected_path = resolved_directory / default_filename
        counter = 1
        while selected_path.exists():
            selected_path = resolved_directory / f"{prefix}-{template_id}-{width}x{height}-{timestamp}-{counter}.png"
            counter += 1

    if selected_path.suffix.lower() != ".png":
        selected_path = selected_path.with_suffix(".png")
    try:
        selected_path.write_bytes(png_bytes)
    except OSError as exc:
        return jsonify({"error": f"Could not save PNG: {exc}"}), 500

    return jsonify({
        "path": str(selected_path.resolve()),
        "filename": selected_path.name,
        "width": width,
        "height": height,
        "custom_directory": custom_directory,
        "save_as_dialog": dialog_used,
        "fallback_used": save_as and not dialog_used,
    })


@app.post("/api/open-exports")
def open_exports():
    payload = request.get_json(silent=True) or {}
    output_directory = payload.get("output_directory")
    resolved_directory, _ = resolve_output_directory(
        str(output_directory).strip() if output_directory else None
    )
    try:
        open_in_file_manager(resolved_directory)
    except OSError as exc:
        return jsonify({"error": f"Could not open exports folder: {exc}", "path": str(resolved_directory)}), 500
    return jsonify({"path": str(resolved_directory)})


def main() -> None:
    global _webview_window
    set_windows_app_user_model_id()
    try:
        import webview

        window_options = {
            "width": 1440,
            "height": 900,
            "min_size": (1100, 720),
            "background_color": "#09090b",
        }
        try:
            if "icon" in inspect.signature(webview.create_window).parameters:
                window_options["icon"] = str(ICON_PATH.resolve())
        except (OSError, TypeError, ValueError):
            pass

        _webview_window = webview.create_window(
            "TextFrame Studio",
            app,
            **window_options,
        )
        try:
            _webview_window.events.shown += on_window_shown
        except (AttributeError, TypeError):
            pass
        webview.start(debug=False)
    except ImportError:
        app.run(host="127.0.0.1", port=5000, debug=False)


if __name__ == "__main__":
    main()
