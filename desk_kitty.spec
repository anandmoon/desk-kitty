# PyInstaller spec for Desk Kitty - works on macOS (.app) and Windows (folder for the installer).
#   macOS:   .venv/bin/pyinstaller desk_kitty.spec --noconfirm      -> dist/Desk Kitty.app
#   Windows: .venv\Scripts\pyinstaller desk_kitty.spec --noconfirm  -> dist\Desk Kitty\Desk Kitty.exe
import sys

APP_NAME = "Desk Kitty"
VERSION = "1.1.0"
IS_MAC = sys.platform == "darwin"

# Qt modules the app never uses - leaving them out keeps the download much smaller
EXCLUDES = [
    "tkinter", "matplotlib", "IPython", "pytest",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel", "PySide6.QtWebSockets", "PySide6.QtPdf", "PySide6.QtPdfWidgets",
    "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets", "PySide6.Qt3DCore",
    "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtGraphs", "PySide6.QtDesigner",
    "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtBluetooth", "PySide6.QtPositioning",
    "PySide6.QtLocation", "PySide6.QtSensors", "PySide6.QtSerialPort", "PySide6.QtNfc",
    "PySide6.QtRemoteObjects", "PySide6.QtScxml", "PySide6.QtTextToSpeech", "PySide6.QtHelp",
    "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets", "PySide6.QtSvg", "PySide6.QtSvgWidgets",
]

a = Analysis(
    ["desk_kitty.py"],
    datas=[("cat_sheet.png", "."), ("puppy_sheet.png", "."), ("sounds", "sounds")],
    hiddenimports=["PySide6.QtMultimedia"],
    excludes=EXCLUDES,
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name=APP_NAME,
    console=False,                                   # no terminal window
    icon="packaging/icon.icns" if IS_MAC else "packaging/icon.ico",
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name=APP_NAME, upx=False)

if IS_MAC:
    app = BUNDLE(
        coll,
        name=f"{APP_NAME}.app",
        icon="packaging/icon.icns",
        bundle_identifier="app.deskkitty.DeskKitty",
        version=VERSION,
        info_plist={
            "CFBundleDisplayName": APP_NAME,
            "CFBundleShortVersionString": VERSION,
            "CFBundleVersion": VERSION,
            "LSUIElement": True,                     # lives in the menu bar, no Dock icon
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "12.0",
        },
    )
