# Quick.md — Arquitectura, Inventario Técnico y Guía de Mantenimiento

Documento técnico de referencia para **QuickShortcut (`v1.2.0`)** (para la arquitectura modular vigente y diagramas completos consulta [ARCHITECTURE.md](ARCHITECTURE.md)). Contiene el inventario de módulos, flujos de ejecución e instrucciones de mantenimiento.

---

## 1. Árbol de Directorios (File Tree)

```text
quick_move_app/
├── .github/
│   └── workflows/
│       └── release.yml                      # CI/CD Windows: tests, PyInstaller, Inno Setup, SHA-256 y Release
├── assets/
│   └── icon.ico                             # Ícono multirresolución (16/32/48/64/256 px)
├── installer/
│   └── QuickShortcut.iss                    # Script Inno Setup 6+ (v1.2.0, EULA y startup)
├── packaging/
│   └── winget/
│       └── QuickMoveShortcuts.manifest.yaml # Plantilla oficial de manifiesto WinGet (v1.2.0)
├── src/
│   ├── __init__.py                          # Fuente única de versión (__version__ = "1.2.0")
│   ├── main.py                              # Entrypoint ligero (logging, AppUserModelID, QApplication, mutex)
│   ├── app/
│   │   ├── application.py                   # QuickMoveApplication (incluye start_in_tray, Siempre Admin 64-bit y lock prompts)
│   │   ├── worker_pool.py                   # ShortcutWorkerPool (hilos STA persistentes pre-calentados para baja latencia)
│   │   ├── action_dispatcher.py             # ActionDispatcher (delega a features/* con conflict_resolver + lock_resolver)
│   │   ├── signal_bridge.py                 # UiSignalBridge (QueuedConnection worker -> Qt main thread)
│   │   └── instance_guard.py                # Mutex único 64-bit seguro y Shell AppUserModelID
│   ├── config/
│   │   ├── models.py                        # ActionType, ActionCategory, ThemeMode, AppSettings (start_in_tray), Shortcut, ActivityEntry
│   │   └── storage.py                       # Lectura/escritura atómica JSON, respaldo .bak, export/import
│   ├── features/
│   │   ├── mover/                           # service.py (move + undo), worker.py (O(1) + replace + lock retry)
│   │   ├── copiar/                          # conflicts.py, models.py, planner.py, worker.py, service.py + ui/{conflict_dialog,file_lock_dialog,conflict_media}
│   │   ├── carpetas/                        # validator.py, service.py
│   │   ├── programas/                       # launcher.py
│   │   ├── sistema/                         # power.py, windows.py, startup.py, elevation.py, service.py
│   │   └── syncer/                          # comparator.py, executor.py (lock retry), filters.py, state_db.py, storage.py, watcher.py + ui/*
│   ├── shared/
│   │   ├── io_engine/                       # win32_api, file_locks (Restart Manager + retry), unbuffered_copy, transfer_scheduler, fast_scanner, progress, formatting
│   │   ├── win32_explorer/                  # bridge, window_classifier, listview_reader, clipboard_capture, win32_bindings, structs
│   │   ├── hotkeys/                         # parser, manager
│   │   └── results.py                       # SystemActionResult
│   ├── ui/
│   │   ├── main_window.py                   # MainWindow PySide6 (diseño minimalista Fluent, centrado, bandeja)
│   │   ├── tray_icon.py                     # QSystemTrayIcon nativo Qt 6 (tooltip v1.2.0)
│   │   ├── theme/                           # palette.py (neutra + 1 acento), stylesheet.py, icons.py
│   │   ├── components/                      # controls.py, dialogs.py, positioning.py, file_dialogs.py, native_file_dialog.py, hotkey_capture.py
│   │   └── views/                           # shortcut_card, history_page, settings_view, legal_view, shortcut_dialog, progress_dialog
│   ├── core/                                # Fachadas delgadas de compatibilidad + legal_texts.py
│   └── utils/
│       └── logger.py                        # Logs rotativos en %APPDATA%\QuickMoveShortcuts\logs\app.log
├── tests/
│   ├── test_file_ops.py                     # Transferencias, colisiones, hotkeys, sistema, undo, storage
│   ├── test_explorer_bridge.py              # COM, Everything ListView, portapapeles seguro, UIPI/admin
│   ├── test_sync_engine.py                  # Escaneo Win32, filtros FFS, bidireccional DB, versionado, watcher
│   └── test_high_speed_io.py                # Motor I/O, conflictos, bloqueos en uso, bandeja, popups, AST y Qt
├── ARCHITECTURE.md                          # Guía arquitectónica oficial (v1.2.0)
├── QUALITY_RULES.md                         # Estándares de arquitectura, UI minimalista y rendimiento (v1.2.0)
├── build_exe.bat                            # Compilación automatizada PyInstaller (--onefile --windowed) + SHA256SUMS.txt
├── DISCLAIMER.md                            # Advertencias de seguridad, UIPI y SmartScreen (v1.2.0)
├── LICENSE.txt                              # Licencia MIT
├── PRIVACY_POLICY.md                        # Política de privacidad 100% local (v1.2.0)
├── pyproject.toml                           # Metadatos v1.2.0 + Ruff/Mypy/Pytest
├── Quick.md                                 # Este documento
├── README.md                                # Guía rápida de instalación, uso, pruebas y publicación (v1.2.0)
├── requirements.txt                         # Dependencias fijadas
├── THIRD_PARTY_LICENSES.md                  # Licencias de terceros + nota LGPL-3.0 (v1.2.0)
└── version_info.txt                         # Recurso PE de versión Windows (1.2.0.0)
```

---

## 2. Arquitectura y Regla SRP (Principio de Responsabilidad Única)

La aplicación sigue una arquitectura unidireccional estricta:
1. **Hilo de GUI (Main Thread):** Qt 6 (`QApplication`) vive exclusivamente en el hilo principal. Toda comunicación desde `HotkeyManager` o hilos de trabajo se despacha mediante `UiSignalBridge` (`Qt.ConnectionType.QueuedConnection`).
2. **Hilo de Atajos Globales (`Win32HotkeyLoop`, daemon, `THREAD_PRIORITY_ABOVE_NORMAL`):** Bucle bloqueante `user32.GetMessageW` con 0% CPU en reposo y prototipos `ctypes` pre-enlazados.
3. **Bandeja del Sistema nativa (`QSystemTrayIcon`):** Vive directamente en el bucle principal Qt 6 y soporta arranque directo en bandeja (`AppSettings.start_in_tray` o `--tray`/`--minimized`).
4. **Pool Persistente de Hilos STA (`ShortcutWorkerPool`, daemon):** Hilos pre-calentados con apartamento COM STA y proxy `Shell.Application` cacheados que despachan atajos con latencia mínima (y desbordan a hilos adicionales si hay varias transferencias simultáneas).
5. **Popups centrados y selector nativo Windows 11:** Toda ventana emergente y `QMessageBox` se posiciona en el centro del monitor activo (`positioning.py`), y todos los selectores de carpetas (`file_dialogs.py` + `native_file_dialog.py`) abren el diálogo nativo de Windows 11 mostrando carpetas y todos los archivos, permitiendo seleccionar una carpeta con un solo clic sin necesidad de abrirla.

---

## 3. Flujos Principales (Core Flows)

### 3.1 Flujo de Archivos (`ActionType.MOVE` / `ActionType.COPY`)
1. El usuario presiona la combinación global → `Win32HotkeyLoop` recibe `WM_HOTKEY` y dispara `_handle_hotkey_trigger(shortcut_id)`.
2. `ShortcutWorker` consulta `ExplorerBridge.get_active_selection()` (COM `Shell.Application`, `SysListView32` de Everything o captura `CF_HDROP` restaurada).
3. Si el atajo tiene `ask_destination=True`, abre el selector de carpetas centrado `pick_directory_dialog` mostrando carpetas y todos los archivos en la ubicación actual.
4. Si `shortcut.should_confirm(settings)` es `True`, muestra `ActionConfirmationDialog` centrado en pantalla.
5. Si existe colisión de nombres en destino, abre `FileConflictDialog` centrado (5 mosaicos rápidos + 6 reglas en lote, reemplazo atómico de carpetas con rollback).
6. Abre `TransferProgressDialog` centrado al comenzar la fase `transferring` y ejecuta `execute_transfer()` sobre `src/shared/io_engine/` (200–300+ MB/s).
7. **Control de archivos en uso (`file_locks.py` + `FileInUseDialog`):** Si algún archivo o carpeta está abierto/bloqueado por otro programa (`ERROR_SHARING_VIOLATION` / `ERROR_LOCK_VIOLATION`), `run_with_lock_retry` consulta Windows Restart Manager (`rstrtmgr.dll`) para mostrar qué programa lo bloquea y abre `FileInUseDialog` centrado con **Reintentar** y **Cancelar**. Al pulsar **Reintentar** repite automáticamente la operación; al pulsar **Cancelar** detiene limpiamente y ejecuta rollback si aplica.
8. Si fue `MOVE` exitoso, guarda el lote en `_last_move_items` para habilitar **Deshacer último movimiento** (`undo_move_batch`, también protegido con control de archivos en uso).
9. Envía notificación discreta por `TrayIconManager.notify()` y registra la entrada en el **Historial**.

### 3.2 Flujo de Programas, Ventana Activa y Energía
* Funciona globalmente desde cualquier aplicación.
* `CLOSE_WINDOW` captura `(hwnd, title, class_name)` antes de abrir cualquier confirmación y protege clases críticas del sistema (`Progman`, `WorkerW`, `Shell_TrayWnd`).
* `RUN_PROGRAM` lanza ejecutables/scripts desacoplados; los comandos de energía (`SYSTEM_RESTART`, `SYSTEM_SHUTDOWN`, `SYSTEM_SLEEP`, `SYSTEM_LOCK`) respetan las confirmaciones configuradas.

### 3.3 Flujo de Persistencia Atómica y Recuperación
* Ruta: `%APPDATA%\QuickMoveShortcuts\shortcuts_config.json` (esquema `version: 2`, incluye `start_in_tray`).
* Escritura atómica: `NamedTemporaryFile` → `flush()` → `os.fsync()` → `os.replace()`.
* Recuperación ante corrupción: respalda a `shortcuts_config.json.bak` y regenera configuración limpia.

---

## 4. Guía de Mantenimiento y Release Checklist (`v1.2.0`)

### Cómo subir una nueva versión
1. Actualizar versión en:
   * `src/__init__.py` (`__version__`)
   * `pyproject.toml` (`version`)
   * `version_info.txt` (`filevers`, `prodvers`, `FileVersion`, `ProductVersion`)
   * `build_exe.bat`
   * `installer/QuickShortcut.iss` (`MyAppVersion`)
   * `packaging/winget/QuickMoveShortcuts.manifest.yaml` (`PackageVersion`, `InstallerUrl`, `InstallerSha256`)
   * Documentos `.md`: `README.md`, `ARCHITECTURE.md`, `QUALITY_RULES.md`, `Quick.md`, `DISCLAIMER.md`, `PRIVACY_POLICY.md`, `THIRD_PARTY_LICENSES.md`
2. Ejecutar pruebas y verificación local:
   ```powershell
   .\.venv\Scripts\python.exe -m compileall -q src tests
   .\.venv\Scripts\python.exe -m unittest discover -s tests -v
   .\build_exe.bat
   ```
3. Crear etiqueta y publicar:
   ```powershell
   git tag v1.2.0
   git push origin v1.2.0
   ```

### Diagnóstico rápido de incidencias
* **Logs locales:** `%APPDATA%\QuickMoveShortcuts\logs\app.log` (accesible desde *Configuración → Abrir carpeta de logs*).
* **Archivo en uso por otro programa:** El diálogo `FileInUseDialog` muestra el archivo y el proceso bloqueante detectado por Windows Restart Manager; cierra ese programa y pulsa **Reintentar** (o **Cancelar** para abortar de forma segura).
* **Atajo no se registra:** Error Win32 `1409` = reservado por otra app; error `5` = restringido por privilegios/UIPI.
* **No lee selección o no cierra ventana elevada:** Activa el interruptor *Siempre Admin* en el panel lateral.
