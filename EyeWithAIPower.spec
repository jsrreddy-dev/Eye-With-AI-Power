# Windows build: python -m PyInstaller --noconfirm EyeWithAIPower.spec  (build the UI first) -> dist/EyeWithAIPower/
a = Analysis(
    ["run_desktop.py"],
    pathex=["."],
    datas=[("frontend/dist", "frontend/dist"), ("backend/engine_bridges", "backend/engine_bridges"), ("LICENSE", ".")],
    excludes=["tkinter", "pytest"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="EyeWithAIPower", console=False,
          icon="frontend/public/logo.ico")
COLLECT(exe, a.binaries, a.datas, name="EyeWithAIPower")
