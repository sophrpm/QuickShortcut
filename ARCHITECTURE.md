# ARCHITECTURE.md — Arquitectura Oficial de QuickShortcut (`v1.2.0`)

> **Propósito de este documento:** Fuente única de verdad sobre la arquitectura, árbol de archivos, sistema de diseño minimalista, motor I/O de alta velocidad, control de conflictos/bloqueos y reglas de ingeniería de **QuickShortcut**.  
> **Para desarrolladores y agentes IA:** Antes de crear, modificar o mover código en este repositorio, sigue estrictamente las capas, direcciones de dependencia y convenciones descritas aquí.

---

## 1. Visión General del Sistema

**QuickShortcut** es una aplicación de escritorio nativa para **Windows 10/11 (x64)** escrita en **Python 3.11+**, **PySide6 (Qt 6)** y APIs nativas **Win32** (`ctypes` + `pywin32`), empaquetada como ejecutable autónomo (`PyInstaller`) e instalador (`Inno Setup`).

Automatiza operaciones cotidianas desde cualquier ventana mediante **atajos de teclado globales** (`RegisterHotKey` con bucle `GetMessageW` de 0% CPU en reposo):

* **Mover y Copiar archivos/carpetas** a **200–300+ MB/s** (hasta saturación NVMe/SSD) desde Windows File Explorer, Escritorio, Everything y 45+ exploradores de terceros, con resolución comparativa de conflictos (Sobrescribir / Renombrar / Omitir / Cancelar + 6 reglas en lote), **control de archivos en uso (Reintentar / Cancelar con Windows Restart Manager)** y **Deshacer último movimiento**.
* **Crear carpetas** (simples o anidadas) con validación estricta de nombres Windows.
* **Syncer**: motor de comparación y sincronización de carpetas estilo FreeFileSync (Espejo, Actualizar/Copiar, Bidireccional con base de datos de estado, Personalizado, Mover, versionado, Papelera, monitoreo nativo `ReadDirectoryChangesW` y control de archivos en uso).
* **Lanzador de programas** (`.exe`, `.lnk`, `.url`, scripts) con argumentos opcionales.
* **Control de ventanas y energía de Windows** (`WM_CLOSE` protegido, Reiniciar, Apagar, Suspender, Bloquear, elevación UAC, inicio automático e **inicio minimizado en la bandeja del sistema**).

---

## 2. Evolución y Auditoría Arquitectónica (`v1.1.0` -> `v1.1.1` -> `v1.1.2` -> `v1.2.0`)

La auditoría inicial del proyecto (`84/84` pruebas base) dividió nueve archivos monolíticos en paquetes modulares por función (*Vertical Slices*):

| Archivo Monolítico Original (`v1.1.0`) | Líneas | Refactorización Aplicada (`v1.1.1`) |
|---|---|---|
| `src/ui/syncer_window.py` | 2,764 | Dividido en `src/features/syncer/ui/` (`window.py`, `table_model.py`, `widgets.py`, `options_dialog.py`, `manual_html.py`) + fachada delgada. |
| `src/core/sync_engine.py` | 2,294 | Dividido en `src/features/syncer/` (`models.py`, `filters.py`, `state_db.py`, `storage.py`, `comparator.py`, `deletion.py`, `executor.py`, `watcher.py`) + fachada. |
| `src/core/explorer_bridge.py` | 1,658 | Dividido en `src/shared/win32_explorer/` (`structs.py`, `win32_bindings.py`, `window_classifier.py`, `listview_reader.py`, `clipboard_capture.py`, `bridge.py`). |
| `src/ui/main_window.py` | 1,412 | Extraídos `src/ui/views/shortcut_card.py` y `src/ui/views/history_page.py`, dejando un shell de ventana limpio. |
| `src/ui/widgets.py` | 1,240 | Dividido en `src/ui/theme/` (`palette.py`, `stylesheet.py`, `icons.py`) y `src/ui/components/` (`controls.py`, `dialogs.py`, `positioning.py`, `file_dialogs.py`). |
| `src/core/file_ops.py` | 1,176 | Dividido en `src/shared/io_engine/*`, `src/features/copiar/*`, `src/features/mover/*` y `src/features/carpetas/*`. |
| `src/main.py` | 1,156 | Dividido en `src/app/` (`application.py`, `action_dispatcher.py`, `signal_bridge.py`, `instance_guard.py`) + entrypoint ligero `src/main.py`. |
| `src/core/system_ops.py` | 648 | Dividido en `src/features/programas/launcher.py` y `src/features/sistema/` (`models.py`, `power.py`, `windows.py`, `startup.py`, `elevation.py`, `service.py`). |
| `src/core/hotkey_manager.py` | 582 | Dividido en `src/shared/hotkeys/` (`parser.py`, `manager.py`). |

### Evolución Aplicada en `v1.1.2`
* **Resolución comparativa avanzada de conflictos en Copiar y Mover (`src/features/copiar/conflicts.py` + `ui/conflict_dialog.py`):** Motor puro de políticas (`ConflictAction`, `ResolvedConflictEffect`, `evaluate_conflict_policy`) y diálogo modal comparativo en español (`FileConflictDialog`) con 5 mosaicos rápidos y 6 reglas en lote, reemplazo completo de carpetas con staging atómico y rollback transaccional, y preservación de archivos omitidos en origen al mover.
* **Fuente única de versión (`src.__version__`) hasta la interfaz y auditoría AST/Qt.**

### Evolución Aplicada en `v1.2.0`
* **Sistema de diseño minimalista estilo Windows 11 Fluent (sin *AI vibes*):** `src/ui/theme/palette.py`, `stylesheet.py` y `src/ui/components/controls.py` adoptan una escala neutra de superficies en modo Claro (`#FAFAFB`/`#FFFFFF`) y Oscuro (`#1F1F23`/`#26262B`), un único acento azul funcional (`#0067C0`/`#2F81F7`), tipografía `Segoe UI Variable` con máximo 2 pesos (`400`/`600`), radios diferenciados (`8px` contenedores, `6px` controles, `4–5px` etiquetas), contornos finos `1px` sin sombras coloreadas, marca geométrica plana y eliminación total de emojis decorativos.
* **Control de conflictos por archivo en uso (`src/shared/io_engine/file_locks.py` + `src/features/copiar/ui/file_lock_dialog.py`):**
  * Nueva infraestructura transversal en `shared/io_engine/file_locks.py` con `FileInUseError` (subclase retrocompatible de `PermissionError` que preserva `winerror`), consulta local a **Windows Restart Manager (`rstrtmgr.dll`)** (`find_locking_processes`), detección de archivos bloqueados dentro de carpetas (`probe_path_in_use`) y bucle de reintento/cancelación (`run_with_lock_retry` con `FileLockAction.RETRY` / `CANCEL`).
  * Integrado en **Copiar**, **Mover** (mismo y distinto volumen), **Deshacer movimiento** y **Syncer**, despachando por `UiSignalBridge.file_lock_requested` hacia el diálogo modal centrado `FileInUseDialog` con botones **Reintentar** y **Cancelar**.
* **Inicio minimizado en la bandeja del sistema (`AppSettings.start_in_tray`):** Persistido en `shortcuts_config.json`, configurable desde `SettingsView` y respetado al arrancar en `QuickMoveApplication.run()` (junto con los flags opcionales `--tray` / `--minimized`).
* **Centrado universal de popups y selector nativo de Windows 11 con visibilidad completa de archivos y selección con un solo clic (`src/ui/components/positioning.py`, `file_dialogs.py` y `native_file_dialog.py`):**
  * `install_center_on_show`, `center_native_win32_dialog` (hook `WH_CBT` por hilo) y wrappers centrados (`show_info_message`, `show_warning_message`, `ask_question_message`) aseguran que todas las ventanas modales, diálogos nativos de Windows 11, conflictos, progreso y alertas abran en el centro exacto del monitor activo.
  * `pick_directory_dialog` invoca el diálogo nativo de Windows 11 (`CLSID_FileSaveDialog` sin `FOS_PICKFOLDERS` ni `FOS_OVERWRITEPROMPT`, con etiqueta `Seleccionar carpeta` y filtro `*.*`) para mostrar **carpetas y todos los archivos** con Acceso rápido, Galería y búsqueda nativa. Mediante `comctl32.SetWindowSubclass` sobre `WM_COMMAND`/`IDOK`, hacer **un solo clic sobre una carpeta** y pulsar **Seleccionar carpeta** la selecciona de inmediato sin exigir abrirla (mientras que doble clic sigue navegando normalmente).
* **Optimización de latencia de respuesta de atajos y velocidad I/O (`src/app/worker_pool.py`, `src/shared/hotkeys/manager.py`, `src/shared/win32_explorer/bridge.py`, `src/shared/io_engine/`):**
  * Hilo `Win32HotkeyLoop` con prototipos `ctypes` pre-enlazados y prioridad `THREAD_PRIORITY_ABOVE_NORMAL` para despacho inmediato incluso bajo I/O pesado en segundo plano.
  * Pool persistente pre-calentado `ShortcutWorkerPool` (`src/app/worker_pool.py`) con apartamento COM STA y proxy `Shell.Application` cacheados por hilo (con auto-refresco si `explorer.exe` reinicia), búsqueda O(1) por `shortcut_id` y copia ligera `dataclasses.replace` sin serialización JSON/dict por pulsación.
  * Pool reutilizable `_AlignedBufferPool` de bloques `VirtualAlloc` alineados a página (elimina ~4,096 *zero-page faults* del kernel por cada archivo grande), caché por unidad de `get_sector_alignment`, ajuste dinámico de búfer para archivos 4–8 MB y soporte nativo Windows 11 `CopyFile2` (`COPY_FILE_ENABLE_SPARSE_COPY`).
* **Endurecimiento del toggle *Siempre Admin* (`src/features/sistema/elevation.py`, `src/app/instance_guard.py`, `src/app/application.py`, `src/ui/components/controls.py`):**
  * Firmas 64-bit seguras en `CreateMutexW`/`CloseHandle` (`wintypes.HANDLE`) y `ShellExecuteW` (`restype = ctypes.c_void_p`), detención ordenada de `HotkeyManager` antes de relanzar elevado con `--elevated-restart` (evita conflictos Win32 `1409` y carreras de mutex), preservación del estado en `_apply_settings` y parada inmediata de la animación en `AnimatedToggleSwitch.set_checked_silent` si se cancela UAC.

### Principios de Diseño Adoptados
1. **Arquitectura por Carpetas de Función (Vertical Slices):** Cada capacidad de usuario vive en su propia carpeta bajo `src/features/<funcion>/`.
2. **Núcleo Funcional, Cáscara Imperativa (Functional Core, Imperative Shell):** Validación, reglas de conflicto, detección de bloqueos, planificación, filtros y modelos son módulos puros sin importar `PySide6`.
3. **Raíz de Composición Única (`src/app/`):** `QuickMoveApplication` y `ActionDispatcher` conectan servicios, puentes de señales Qt y ventanas sin crear acoplamiento circular.
4. **Fuente Única de Versión (`src.__version__`):** Ningún widget, diálogo ni texto legal debe hardcodear la versión; todos importan `__version__` desde `src`.
5. **Compatibilidad Retroactiva (`src/core/` y `src/ui/` fachadas):** Los módulos heredados re-exportan las rutas canónicas nuevas sin duplicar código.

---

## 3. Árbol Completo de Archivos (`v1.2.0`)

```text
quick_move_app/
├── ARCHITECTURE.md                  # Este documento (guía arquitectónica oficial v1.2.0)
├── QUALITY_RULES.md                 # Reglas de calidad, UI minimalista y optimización I/O
├── README.md                        # Documentación de usuario y desarrollo (v1.2.0)
├── Quick.md                         # Referencia técnica extendida (v1.2.0)
├── DISCLAIMER.md                    # Advertencias de seguridad y descargo (v1.2.0)
├── PRIVACY_POLICY.md                # Política de privacidad local (v1.2.0)
├── THIRD_PARTY_LICENSES.md          # Licencias de terceros (v1.2.0)
├── pyproject.toml                   # Metadatos v1.2.0 + configuración Ruff, Mypy y Pytest
├── .editorconfig                    # Convenciones UTF-8 / indentación 4 espacios
├── requirements.txt                 # Dependencias de runtime y build
├── version_info.txt                 # Metadatos PE de Windows (1.2.0.0)
├── build_exe.bat                    # Script de compilación PyInstaller (.exe + SHA-256)
├── QuickShortcut.spec               # Especificación PyInstaller
├── installer/
│   └── QuickShortcut.iss            # Script Inno Setup 6+ (v1.2.0)
├── packaging/winget/
│   └── QuickMoveShortcuts.manifest.yaml
├── assets/
│   └── icon.ico
├── src/
│   ├── __init__.py                  # __version__ = "1.2.0" (fuente única de versión)
│   ├── main.py                      # Entrypoint ligero: logging, AppUserModelID, QApplication, mutex único
│   │
│   ├── app/                         # Capa de Orquestación y Composición
│   │   ├── __init__.py
│   │   ├── application.py           # QuickMoveApplication (estado, start_in_tray, persistencia, hotkeys, ciclo de vida)
│   │   ├── worker_pool.py           # ShortcutWorkerPool (pool persistente pre-calentado COM STA para respuesta <5 ms)
│   │   ├── action_dispatcher.py     # ActionDispatcher + ActionHostProtocol (conflict_resolver + lock_resolver)
│   │   ├── signal_bridge.py         # UiSignalBridge (incluye conflict_requested y file_lock_requested)
│   │   └── instance_guard.py        # Mutex global 64-bit seguro (con reintento en --elevated-restart) y AppUserModelID
│   │
│   ├── config/                      # Modelos de Dominio Globales y Persistencia
│   │   ├── __init__.py
│   │   ├── models.py                # ThemeMode, ActionCategory, ActionType, AppSettings (start_in_tray), Shortcut, ActivityEntry
│   │   └── storage.py               # ShortcutStorage (guardado atómico + recuperación .bak + export/import)
│   │
│   ├── features/                    # Vertical Slices — Una Carpeta por Funcionalidad
│   │   ├── __init__.py
│   │   │
│   │   ├── mover/                   # FUNCIÓN: Mover archivos/carpetas + Conflictos + Bloqueos + Deshacer
│   │   │   ├── __init__.py
│   │   │   ├── service.py           # MoveService, execute_move (conflict_resolver + lock_resolver), undo_move_batch
│   │   │   └── worker.py            # execute_same_device_move (O(1) + lock retry), execute_cross_device_move
│   │   │
│   │   ├── copiar/                  # FUNCIÓN: Copiar archivos/carpetas + Conflictos + Bloqueos en uso
│   │   │   ├── __init__.py
│   │   │   ├── conflicts.py         # ConflictAction, ResolvedConflictEffect, evaluate_conflict_policy + re-exports de FileLock*
│   │   │   ├── models.py            # TransferProgress, PlannedTransferItem, TransferReport
│   │   │   ├── planner.py           # fast_scan_tree, resolve_collision, plan_transfer_batch
│   │   │   ├── worker.py            # execute_copy_item (staging atómico + rollback + run_with_lock_retry)
│   │   │   ├── service.py           # CopyService, execute_copy, execute_transfer
│   │   │   └── ui/
│   │   │       ├── __init__.py
│   │   │       ├── conflict_media.py   # Miniaturas, íconos vectoriales y formato español de fechas/tamaños
│   │   │       ├── conflict_dialog.py  # FileConflictDialog (centrado, 5 mosaicos + 6 reglas en lote)
│   │   │       └── file_lock_dialog.py # FileInUseDialog (centrado, alerta de proceso bloqueante + Reintentar / Cancelar)
│   │   │
│   │   ├── carpetas/                # FUNCIÓN: Crear carpetas simples o anidadas
│   │   │   ├── __init__.py
│   │   │   ├── validator.py         # validate_folder_name
│   │   │   └── service.py           # CreateFolderService, create_directory
│   │   │
│   │   ├── programas/               # FUNCIÓN: Lanzar ejecutables, accesos directos y scripts
│   │   │   ├── __init__.py
│   │   │   └── launcher.py          # ProgramLauncherService, launch_program
│   │   │
│   │   ├── sistema/                 # FUNCIÓN: Ventanas, energía, inicio automático y UAC
│   │   │   ├── __init__.py
│   │   │   ├── models.py            # Re-export de SystemActionResult
│   │   │   ├── power.py             # execute_power_action
│   │   │   ├── windows.py           # get_foreground_window_info, close_window_by_hwnd, open_path_in_explorer
│   │   │   ├── startup.py           # Registro HKCU Run + Tarea Programada elevada sin UAC
│   │   │   ├── elevation.py         # is_running_as_admin, relaunch_as_administrator
│   │   │   └── service.py           # execute_system_shortcut
│   │   │
│   │   └── syncer/                  # FUNCIÓN: Sincronización de carpetas ultrarrápida
│   │       ├── __init__.py
│   │       ├── models.py            # CompareMode, SyncMode, DeletionMode, SyncOptions, SyncItem, SyncProfile...
│   │       ├── filters.py           # Sintaxis FreeFileSync
│   │       ├── state_db.py          # SyncStateDatabase
│   │       ├── storage.py           # SyncProfileStorage
│   │       ├── comparator.py        # compare_folder_pairs, replan_comparison_items
│   │       ├── deletion.py          # send_to_recycle_bin, versionado, delete_sync_items_now
│   │       ├── executor.py          # execute_sync (con lock_resolver), copy_file_fast, move_file_fast
│   │       ├── watcher.py           # RealTimeDirectoryWatcher
│   │       └── ui/
│   │           ├── __init__.py
│   │           ├── manual_html.py   # Manual interactivo embebido en HTML temático
│   │           ├── table_model.py   # SyncTableModel virtualizado (100k+ filas) + _LruIconCache
│   │           ├── widgets.py       # _DragCheckTableView, _DropPathEdit, _FolderPairRow (selector con archivos)
│   │           ├── options_dialog.py # _SyncOptionsDialog (centrado)
│   │           └── window.py        # SyncerWindow (centrado + FileInUseDialog)
│   │
│   ├── shared/                      # Infraestructura Transversal (Sin Dependencias de Features ni UI)
│   │   ├── __init__.py
│   │   ├── results.py               # SystemActionResult
│   │   ├── io_engine/               # Motor Unificado de E/S Nativa 200-300+ MB/s
│   │   │   ├── __init__.py
│   │   │   ├── win32_api.py         # Enlace único ctypes.WinDLL('kernel32'), constantes y map_win32_error
│   │   │   ├── file_locks.py        # FileInUseError, Restart Manager (rstrtmgr.dll), probe_path_in_use, run_with_lock_retry
│   │   │   ├── unbuffered_copy.py   # Pipeline doble búfer 8 MB sin caché + VirtualAlloc + CopyFileW
│   │   │   ├── transfer_scheduler.py # Planificador adaptativo (lotes pequeños vs flujos grandes)
│   │   │   ├── fast_scanner.py      # FindFirstFileExW (Basic + LargeFetch), macros y etiquetas de volumen
│   │   │   ├── progress.py          # ProgressTracker thread-safe con EMA y estrangulamiento
│   │   │   └── formatting.py        # format_bytes, format_speed, format_duration, rutas largas \\?\
│   │   ├── win32_explorer/          # Puente Universal de Exploradores de Archivos
│   │   │   ├── __init__.py
│   │   │   ├── structs.py           # Estructuras ABI Win32
│   │   │   ├── win32_bindings.py    # Prototipos 64-bit seguros y com_apartment()
│   │   │   ├── window_classifier.py # ExplorerKind, clasificación y detección UIPI/elevación
│   │   │   ├── listview_reader.py   # Lectura directa SysListView32 (Everything sin portapapeles)
│   │   │   ├── clipboard_capture.py # Captura segura CF_HDROP con snapshot/restore
│   │   │   └── bridge.py            # ExplorerBridge
│   │   └── hotkeys/                 # Subsistema Global de Atajos Win32
│   │       ├── __init__.py
│   │       ├── parser.py            # normalize_hotkey, parse_hotkey, validate_unique_hotkey, suggest_next_hotkey
│   │       └── manager.py           # HotkeyManager (hilo GetMessageW + RegisterHotKey)
│   │
│   ├── ui/                          # Shell Principal Qt 6 y Sistema de Diseño Minimalista Fluent
│   │   ├── __init__.py              # resolve_asset_path
│   │   ├── main_window.py           # MainWindow (título/barra lateral con v{__version__}, centrado y diálogos)
│   │   ├── tray_icon.py             # TrayIconManager (QSystemTrayIcon con tooltip v{__version__} y notificaciones)
│   │   ├── theme/
│   │   │   ├── __init__.py
│   │   │   ├── palette.py           # LIGHT_PALETTE / DARK_PALETTE (rampa neutra + 1 acento) y DWM sync
│   │   │   ├── stylesheet.py        # build_stylesheet (Fluent minimalista: Segoe UI Variable, radios 8/6/5px)
│   │   │   └── icons.py             # create_vector_icon (QPainter HiDPI, incluye warning y retry)
│   │   ├── components/
│   │   │   ├── __init__.py
│   │   │   ├── controls.py          # BrandOrbWidget (marca geométrica plana), AnimatedToggleSwitch, SidebarNavButton...
│   │   │   ├── dialogs.py           # ActionConfirmationDialog, CreateFolderDialog (centrados)
│   │   │   ├── positioning.py       # center_on_screen, install_center_on_show y QMessageBox centrados
│   │   │   ├── native_file_dialog.py # Diálogo nativo Windows 11 (IFileOpenDialog con *.*, ancla DPI) + centrado diferido WH_CBT
│   │   │   ├── file_dialogs.py      # pick_directory_dialog, pick_open_file_dialog, pick_save_file_dialog (nativos Win11 centrados)
│   │   │   └── hotkey_capture.py    # HotkeyCaptureEdit
│   │   ├── views/
│   │   │   ├── __init__.py
│   │   │   ├── shortcut_card.py     # Tarjetas minimalistas de atajos y estado vacío
│   │   │   ├── history_page.py      # Renderizador del historial de actividad
│   │   │   ├── settings_view.py     # SettingsView (incluye start_in_tray)
│   │   │   ├── legal_view.py        # LegalView (EULA, licencias, advertencias)
│   │   │   ├── shortcut_dialog.py   # ShortcutDialog (centrado)
│   │   │   └── progress_dialog.py   # SpeedSparklineWidget, TransferProgressDialog (centrado)
│   │   ├── widgets.py               # Fachada de compatibilidad -> ui.theme + ui.components
│   │   ├── settings_dialog.py       # Fachada de compatibilidad -> ui.views.{settings,legal}_view
│   │   ├── shortcut_dialog.py       # Fachada de compatibilidad -> ui.views.shortcut_dialog
│   │   ├── progress_dialog.py       # Fachada de compatibilidad -> ui.views.progress_dialog
│   │   └── syncer_window.py         # Fachada de compatibilidad -> features.syncer.ui
│   │
│   ├── core/                        # Fachadas Delgadas de Compatibilidad Retroactiva
│   │   ├── __init__.py
│   │   ├── legal_texts.py           # Textos legales embebidos dinámicos (QuickShortcut v{__version__})
│   │   ├── file_ops.py              # -> features.{copiar,mover,carpetas} + shared.io_engine
│   │   ├── sync_engine.py           # -> features.syncer
│   │   ├── system_ops.py            # -> features.{sistema,programas}
│   │   ├── explorer_bridge.py       # -> shared.win32_explorer.bridge
│   │   ├── fast_scanner.py          # -> shared.io_engine.fast_scanner
│   │   ├── dir_watcher.py           # -> features.syncer.watcher
│   │   └── hotkey_manager.py        # -> shared.hotkeys
│   │
│   └── utils/
│       ├── __init__.py
│       └── logger.py                # Logging rotativo (%APPDATA%\QuickShortcut\logs\app.log)
│
└── tests/                           # Suite de pruebas unitarias, bloqueos, AST y smoke Qt 6
    ├── test_file_ops.py             # Transferencias, colisiones, hotkeys, sistema, storage, carpetas
    ├── test_explorer_bridge.py      # COM, Everything ListView, portapapeles seguro, UIPI/admin
    ├── test_sync_engine.py          # Escaneo Win32, filtros FFS, bidireccional DB, versionado, watcher
    └── test_high_speed_io.py        # Motor I/O, conflictos, bloqueos en uso, bandeja, popups, AST y Qt
```

---

## 4. Dirección de Dependencias (DAG Estricto)

Las dependencias apuntan **estrictamente hacia abajo/adentro**. Nunca debe existir un ciclo de importación:

```mermaid
flowchart TD
    Main["src/main.py"] --> App["src/app/ (Composition Root & ActionDispatcher)"]
    App --> UI["src/ui/ (MainWindow, Theme, Components, Views)"]
    App --> Features["src/features/ (mover, copiar, carpetas, programas, sistema, syncer)"]
    App --> Shared["src/shared/ (io_engine, win32_explorer, hotkeys, results)"]
    App --> Config["src/config/ (models, storage)"]

    UI --> FeatureUI["src/features/*/ui/ (SyncerWindow, FileConflictDialog, FileInUseDialog)"]
    UI --> Config
    UI --> Shared

    Features --> Shared
    Features --> Config
    Shared --> Utils["src/utils/ (logger)"]
    Config --> Utils
```

### Reglas de Frontera Inviolables
1. `src/utils/`, `src/config/` y `src/shared/` **jamás** importan desde `src/features/`, `src/ui/` ni `src/app/`.
2. Los módulos de lógica/servicio dentro de `src/features/<funcion>/` **jamás** importan `PySide6`. Toda interfaz propia de una función vive dentro de `src/features/<funcion>/ui/`.
3. Las funciones **no** importan módulos privados de otra función; si dos funciones comparten un contrato (como `SystemActionResult`, `fast_copy_file` o `FileLockResolver`/`run_with_lock_retry`), ese contrato se promueve a `src/shared/`.
4. Prohibidas las importaciones relativas ascendentes (`from ..`); usar siempre rutas absolutas `from src.<capa>...` (regla Ruff `TID252`).

---

## 5. Modelo de Trabajo y Flujo de Ejecución

### 5.1 Flujo de un Atajo de Archivos (Mover / Copiar con Conflictos y Bloqueos en Uso)

```mermaid
sequenceDiagram
    participant Win as Windows OS (WM_HOTKEY)
    participant HK as shared.hotkeys.HotkeyManager
    participant App as app.QuickMoveApplication
    participant Disp as app.ActionDispatcher (Worker Thread)
    participant Exp as shared.win32_explorer.ExplorerBridge
    participant Copy as features.copiar (planner + worker)
    participant IO as shared.io_engine (200-300+ MB/s + file_locks)
    participant UI as ui.MainWindow (Qt Main Thread)

    Win->>HK: WM_HOTKEY (shortcut_id)
    HK->>App: _handle_hotkey_trigger(shortcut_id)
    App->>Disp: Inicia hilo ShortcutWorker
    Disp->>Exp: get_active_selection()
    Exp-->>Disp: Rutas seleccionadas (COM / ListView / CF_HDROP)
    Disp->>Copy: execute_transfer(..., conflict_resolver, lock_resolver)
    alt Existe archivo/carpeta con el mismo nombre
        Copy->>App: conflict_resolver(ConflictInfo)
        App->>UI: UiSignalBridge.conflict_requested (QueuedConnection)
        UI->>UI: FileConflictDialog (centrado)
        UI-->>Copy: ConflictDecision
    end
    Copy->>UI: Abre TransferProgressDialog (centrado) al iniciar fase "transferring"
    Copy->>IO: run_tiered_batch() -> run_with_lock_retry() -> fast_copy_file() / fast_move_file()
    alt Archivo abierto / bloqueado en otro programa (Win32 32 / 33)
        IO->>IO: Restart Manager (rstrtmgr.dll) identifica proceso bloqueante
        IO->>App: lock_resolver(FileLockInfo)
        App->>UI: UiSignalBridge.file_lock_requested (QueuedConnection)
        UI->>UI: FileInUseDialog (centrado: Reintentar / Cancelar)
        UI-->>IO: FileLockAction.RETRY (reintenta) o CANCEL (detiene con rollback)
    end
    IO-->>UI: Actualizaciones estranguladas (>= 60 ms) de velocidad MB/s y ETA
    Copy-->>Disp: TransferReport
    Disp->>UI: Notificación en bandeja + registro en historial
```

### 5.2 Reglas de Concurrencia y Seguridad de Hilos
* **Hilo gráfico Qt (Main Thread):** Solo renderiza widgets, procesa eventos UI y ejecuta diálogos modales centrados (`ActionConfirmationDialog`, `FileConflictDialog`, `FileInUseDialog`, `CreateFolderDialog`, `pick_directory_dialog`). Nunca ejecuta E/S de disco, COM ni `subprocess`.
* **Hilo de atajos Win32 (`Win32HotkeyLoop`):** Bucle bloqueante `GetMessageW` dedicado exclusivamente a `RegisterHotKey`/`WM_HOTKEY`.
* **Hilos trabajadores (`ShortcutWorker`, `FastIOSmall-*`, `FastIOLarge-*`, `FastIOReader`, `SyncerWatch-*`):** Ejecutan lógica de `features/*` y `shared/*`, comunicándose con la UI únicamente mediante `UiSignalBridge` (`Qt.ConnectionType.QueuedConnection`) y `threading.Event` serializados por `_confirm_lock` cuando requieren decisión del usuario.

---

## 6. Arquitectura del Motor I/O de 200–300+ MB/s (`src/shared/io_engine/`)

| Escenario | Estrategia Aplicada | Motivo de Rendimiento |
|---|---|---|
| **Mover en el mismo volumen** | `MoveFileExW` / `shutil.move` (renombrado MFT, propagando `FileInUseError` sin copias fantasmas si hay bloqueo) | Operación **O(1)** instantánea sin leer ni escribir datos. |
| **Archivos pequeños (`< 4 MB`)** | `kernel32.CopyFileW` sin callback Python en lotes paralelos de 32 elementos (`SMALL_WORKER_CHUNK_SIZE = 32`) | Cero adquisiciones del GIL por chunk, cero overhead de `Future`. |
| **Archivos grandes (`>= 4 MB`)** | Pipeline de doble búfer sin caché (`FILE_FLAG_NO_BUFFERING \| FILE_FLAG_SEQUENTIAL_SCAN`) con 2 bloques de **8 MB** alineados a 4 KB (`VirtualAlloc`) + preasignación NTFS (`FileAllocationInfo`) + truncado exacto (`FileEndOfFileInfo`) + `SetFileTime` | Evita llenar el *Windows System Cache*, elimina fragmentación NTFS y limita concurrencia a `<= 2` flujos grandes. |
| **Archivo en uso (`Win32 32/33`)** | `file_locks.py`: `FileInUseError` + consulta local `rstrtmgr.dll` + `run_with_lock_retry` | Pausa la operación sin corromper datos ni dejar temporales y da al usuario **Reintentar / Cancelar**. |
| **Respaldo automático** | `CopyFileExW(COPY_FILE_NO_BUFFERING)` -> `CopyFileExW(0)` -> streaming Python de 8 MB | Compatibilidad total con discos virtuales, cifrados, FUSE o recursos de red SMB. |
| **Escaneo de directorios** | `FindFirstFileExW` con `FindExInfoBasic` + `FIND_FIRST_EX_LARGE_FETCH` y prefijo `\\?\` | Omite nombres cortos 8.3 y elimina llamadas `stat()` adicionales por archivo. |

---

## 7. Guía de Extensión y Reglas de Calidad (Para Futuras Sesiones)

### Gestión de Versiones (Release Checklist)
Para subir a una nueva versión (p. ej. `v1.2.1`), actualiza:
1. **Fuente única en código (`src/__init__.py` -> `__version__`):** Actualiza automáticamente `QApplication`, `MainWindow`, `SyncerWindow`, `FileConflictDialog`, `FileInUseDialog`, `TrayIconManager` y `src/core/legal_texts.py`.
2. **Empaquetado e instalador:** `pyproject.toml`, `version_info.txt`, `build_exe.bat`, `installer/QuickShortcut.iss` y `packaging/winget/QuickMoveShortcuts.manifest.yaml`.
3. **Documentación y pruebas:** `README.md`, `ARCHITECTURE.md`, `QUALITY_RULES.md`, `Quick.md`, `DISCLAIMER.md`, `PRIVACY_POLICY.md`, `THIRD_PARTY_LICENSES.md` y `tests/test_high_speed_io.py`.

### Checklist Obligatorio Antes de Cerrar Cualquier Cambio
* **Sin archivos monolíticos:** Mantener cada módulo nuevo idealmente por debajo de ~500 líneas y responsabilidad única.
* **UI minimalista y popups centrados:** Todo nuevo diálogo o aviso debe usar `install_center_on_show` (o `show_*_message`/`pick_*_dialog`), respetar la rampa neutra + 1 acento y evitar emojis/gradientes decorativos.
* **Cero nombres indefinidos:** `test_zero_undefined_names_across_src` audita por AST todo `src/`.
* **Arranque real de GUI y versión probados:** `test_all_qt_windows_and_dialogs_instantiate_cleanly` instancia todas las ventanas/diálogos PySide6 y valida `src.__version__`.
* **Comandos de verificación:**
  ```powershell
  .\.venv\Scripts\python.exe -m compileall -q src tests
  .\.venv\Scripts\python.exe -m unittest discover -s tests -v
  .\build_exe.bat
  (Get-Item dist\QuickShortcut.exe).VersionInfo | Format-List FileVersion, ProductVersion
  ```
