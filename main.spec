# -*- mode: python ; coding: utf-8 -*-

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[('icon.ico', '.'), ('sounds', 'sounds')], # иконка и стандартный набор звуков (sounds/*.wav)
    hiddenimports=['PIL', 'lang_en', 'lang_uk'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', 'customtkinter', '_tkinter'],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [], # Убираем отсюда binaries и datas, чтобы они шли в отдельную папку
    exclude_binaries=True, # Включаем разделение для режима папки
    name='Aura NOX Launcher',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['icon.ico'],
)

# Добавляем блок COLLECT, который упаковывает всё в аккуратную папку Aura NOX Launcher в папке dist
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='Aura NOX Launcher',
)