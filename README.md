# TextFrame Studio

A lightweight offline Windows 10 desktop app for turning English text into high-resolution social-media and YouTube artwork.

## Run locally

```powershell
py -m venv .venv
.\\.venv\\Scripts\\Activate.ps1
py -m pip install -r requirements.txt
py app.py
```

The app opens in a native PyWebView window. If PyWebView cannot initialize, it falls back to a local web app at `http://127.0.0.1:5000`.

## Export

Choose a preset or enter custom dimensions, then click **Export PNG**. Preview is scaled to fit the panel, while export renders the template at the exact selected pixel dimensions with local `html2canvas`.

## Templates

Built-in modular templates live in [`templates/`](templates/). Each JSON file contains:

- `id`, `name`
- `html` using `{{title}}` and `{{body}}`
- `css` using local CSS variables such as `--padding`, `--font`, `--text`, `--background`, and `--align`

Use **Add New Template** in the app to create and save a template directly to the folder. It appears in the selector immediately.

## Package as a Windows `.exe`

```powershell
py -m pip install pyinstaller
pyinstaller --noconfirm --onefile --windowed --icon="assets/icon.ico" --name "TextFrame Studio" --add-data "templates;templates" --add-data "static;static" --add-data "assets;assets" app.py
```

The executable is written to `dist\TextFrame Studio.exe`.
