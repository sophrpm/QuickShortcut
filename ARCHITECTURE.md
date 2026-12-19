# ARCHITECTURE.md — Arquitectura Oficial de QuickShortcut (`v1.1.2`)

> **Propósito de este documento:** Fuente única de verdad sobre la arquitectura, árbol de archivos, modelo de trabajo, motor I/O de alta velocidad y reglas de ingeniería de **QuickShortcut**.  
> **Para desarrolladores y agentes IA:** Antes de crear, modificar o mover código en este repositorio, sigue estrictamente las capas, direcciones de dependencia y convenciones descritas aquí.

---

## 1. Visión General del Sistema

**QuickShortcut** es una aplicación de escritorio nativa para **Windows 10/11 (x64)** escrita en **Python 3.11+**, **PySide6 (Qt 6)** y APIs nativas **Win32** (`ctypes` + `pywin32`), empaquetada como ejecutable autónomo (`PyInstaller`) e instalador (`Inno Setup`).

Automatiza operaciones cotidianas desde cualquier ventana mediante **atajos de teclado globales** (`RegisterHotKey` con bucle `GetMessageW` de 0% CPU en reposo):

* **Mover y Copiar archivos/carpetas** a **200–300+ MB/s** (hasta saturación NVMe/SSD) desde Windows File Explorer, Escritorio, Everything y 45+ exploradores de terceros, con resolución interactiva de conflictos (Sobrescribir / Renombrar / Omitir / Cancelar) y **Deshacer último movimiento**.
* **Crear carpetas** (simples o anidadas) con validación estricta de nombres Windows.
* **Syncer**: motor de comparación y sincronización de carpetas estilo FreeFileSync (Espejo, Actualizar/Copiar, Bidireccional con base de datos de estado, Personalizado, Mover, versionado, Papelera y monitoreo nativo `ReadDirectoryChangesW`).
* **Lanzador de programas** (`.exe`, `.lnk`, `.url`, scripts) con argumentos opcionales.
* **Control de ventanas y energía de Windows** (`WM_CLOSE` protegido, Reiniciar, Apagar, Suspender, Bloquear, elevación UAC e inicio automático).

---

## 2. Evolución y Auditoría Arquitectónica (`v1.1.0` -> `v1.1.1` -> `v1.1.2`)

La auditoría inicial del proyecto (`84/84` pruebas base) identificó nueve archivos monolíticos que mezclaban lógica de dominio, llamadas Win32, hilos trabajadores y construcción de vistas Qt:

| Archivo Monolítico Original (`v1.1.0`) | Líneas | Refactorización Aplicada (`v1.1.1`) |
|---|---|---|
| `src/ui/syncer_window.py` | 2,764 | Dividido en `src/features/syncer/ui/` (`window.py`, `table_model.py`, `widgets.py`, `options_dialog.py`, `manual_html.py`) + fachada delgada. |
| `src/core/sync_engine.py` | 2,294 | Dividido en `src/features/syncer/` (`models.py`, `filters.py`, `state_db.py`, `storage.py`, `comparator.py`, `deletion.py`, `executor.py`, `watcher.py`) + fachada. |
| `src/core/explorer_bridge.py` | 1,658 | Dividido en `src/shared/win32_explorer/` (`structs.py`, `win32_bindings.py`, `window_classifier.py`, `listview_reader.py`, `clipboard_capture.py`, `bridge.py`). |
| `src/ui/main_window.py` | 1,412 | Extraídos `src/ui/views/shortcut_card.py` y `src/ui/views/history_page.py`, dejando un shell de ventana limpio. |
| `src/ui/widgets.py` | 1,240 | Dividido en `src/ui/theme/` (`palette.py`, `stylesheet.py`, `icons.py`) y `src/ui/components/` (`controls.py`, `dialogs.py`). |
| `src/core/file_ops.py` | 1,176 | Dividido en `src/shared/io_engine/*`, `src/features/copiar/*`, `src/features/mover/*` y `src/features/carpetas/*`. |
| `src/main.py` | 1,156 | Dividido en `src/app/` (`application.py`, `action_dispatcher.py`, `signal_bridge.py`, `instance_guard.py`) + entrypoint ligero `src/main.py`. |
| `src/core/system_ops.py` | 648 | Dividido en `src/features/programas/launcher.py` y `src/features/sistema/` (`models.py`, `power.py`, `windows.py`, `startup.py`, `elevation.py`, `service.py`). |
| `src/core/hotkey_manager.py` | 582 | Dividido en `src/shared/hotkeys/` (`parser.py`, `manager.py`). |

### Evolución Aplicada en `v1.1.2`
* **Resolución comparativa avanzada de conflictos en Copiar y Mover (`src/features/copiar/` + `src/features/mover/`):** Se separó el motor puro de políticas (`conflicts.py`: `ConflictAction`, `ResolvedConflictEffect` con `OVERWRITE` vs `MERGE`, `ConflictInfo` con `action`, `ConflictDecision`, `evaluate_conflict_policy`, `build_conflict_info`) del diálogo modal comparativo Qt 6 en español (`ui/conflict_dialog.py`: `FileConflictDialog`), activo tanto al **Copiar** como al **Mover** (manteniendo `RENAME` por defecto cuando se invoca la API sin resolver interactivo). Muestra vista previa/ícono nativo de origen y destino, comparación de fecha (`Más reciente` / `Más antiguo` / `Misma fecha`) y tamaño (`Mismo tamaño` / `Más pequeño` / `Más grande`), 5 mosaicos de acción rápida siempre coherentes para archivos y carpetas (**Sobrescribir**, **Sobrescribir todos**, **Omitir**, **Omitir todos**, **Conservar ambos**) y 6 reglas de lote (**Sobrescribir todos los más antiguos**, **Reemplazar todos los más pequeños**, **Reemplazar si el tamaño es diferente**, **Renombrar todos los archivos copiados / elementos movidos**, **Renombrar todos los archivos de destino** y **Renombrar todos los destinos más antiguos**).
* **Reemplazo completo de carpetas con respaldo atómico y semántica alineada a Windows Explorer:** Al elegir **Sobrescribir** / **Sobrescribir todos** sobre una carpeta con el mismo nombre (en Copiar o Mover), el destino existente se respalda atómicamente en un nombre temporal hermano (`stage_existing_dir_for_replace`), se escribe o mueve en O(1) la nueva carpeta y solo tras éxito total se elimina el respaldo antiguo (`remove_tree_robust`), garantizando **cero contenido antiguo residual** y **rollback transaccional** si el usuario cancela o ocurre un error (además de guardias contra auto-sobrescritura y ancestro/descendiente). Las 4 reglas condicionales por archivo (`OVERWRITE_OLDER`, `REPLACE_SMALLER`, `REPLACE_SIZE_DIFF`, `RENAME_OLDER_TARGET`) usan `ResolvedConflictEffect.MERGE` para evaluar archivo por archivo y, al **Mover**, conservan intactos en origen los archivos omitidos (comportamiento de Windows File Explorer). El renombrado de destinos existentes (`pre_renames`) también se ejecuta en fase de escritura con rollback si falla.
* **Fuente única de versión (`src.__version__`) hasta la interfaz:** `QApplication.setApplicationVersion`, `MainWindow` (título y subtítulo de barra lateral `_brand_sub`), `SyncerWindow`, `FileConflictDialog`, `TrayIconManager` y `src/core/legal_texts.py` leen dinámicamente `src.__version__` (`1.1.2`), eliminando cadenas de versión fijas en la UI.
* **Endurecimiento de compilación `.exe` y pruebas de integridad (`106/106`):** Se añadieron auditoría AST de nombres indefinidos en todo `src/` (`test_zero_undefined_names_across_src`), pruebas de instanciación real de todas las ventanas/diálogos Qt 6 (`test_all_qt_windows_and_dialogs_instantiate_cleanly`), pruebas de reemplazo completo de directorios (incluyendo carpetas vacías, rollback en cancelación, archivos ocultos/solo lectura y conflictos de Mover en mismo y distinto volumen) y guardia defensiva de directorios en `src/utils/logger.py`.

### Principios de Diseño Adoptados
1. **Arquitectura por Carpetas de Función (Vertical Slices):** Cada capacidad de usuario vive en su propia carpeta bajo `src/features/<funcion>/`.
2. **Núcleo Funcional, Cáscara Imperativa (Functional Core, Imperative Shell):** Validación, reglas de conflicto, planificación, filtros y modelos son funciones/dataclasses puras sin importar `PySide6`, fácilmente probables en memoria; la E/S y la UI quedan aisladas en adaptadores delgados.
3. **Raíz de Composición Única (`src/app/`):** `QuickMoveApplication` y `ActionDispatcher` conectan servicios, puentes de señales Qt y ventanas sin crear acoplamiento circular.
4. **Fuente Única de Versión (`src.__version__`):** Ningún widget, diálogo ni texto legal debe hardcodear la versión; todos importan `__version__` desde `src`.
5. **Compatibilidad Retroactiva (`src/core/` y `src/ui/` fachadas):** Los módulos heredados re-exportan las rutas canónicas nuevas para mantener compatibilidad sin duplicar código.

---

## 3. Árbol Completo de Archivos

```text
quick_move_app/
├── ARCHITECTURE.md                  # Este documento (guía arquitectónica oficial)
├── QUALITY_RULES.md                 # Reglas de calidad, estilo y optimización I/O
├── README.md                        # Documentación de usuario y desarrollo (v1.1.2)
├── Quick.md                         # Referencia técnica extendida
├── pyproject.toml                   # Metadatos v1.1.2 + configuración Ruff, Mypy y Pytest
├── .editorconfig                    # Convenciones UTF-8 / indentación 4 espacios
├── requirements.txt                 # Dependencias de runtime y build
├── version_info.txt                 # Metadatos PE de Windows (1.1.2.0)
├── build_exe.bat                    # Script de compilación PyInstaller (.exe + SHA-256)
├── QuickShortcut.spec               # Especificación PyInstaller
├── installer/
│   └── QuickShortcut.iss            # Script Inno Setup 6+ (v1.1.2)
├── packaging/winget/
│   └── QuickMoveShortcuts.manifest.yaml
├── assets/
│   └── icon.ico
├── src/
│   ├── __init__.py                  # __version__ = "1.1.2" (fuente única de versión para UI y metadatos)
│   ├── main.py                      # Entrypoint ligero: logging, AppUserModelID, QApplication + versión, mutex único
│   │
│   ├── app/                         # Capa de Orquestación y Composición
│   │   ├── __init__.py
│   │   ├── application.py           # QuickMoveApplication (estado, persistencia, hotkeys, ciclo de vida)
│   │   ├── action_dispatcher.py     # ActionDispatcher + ActionHostProtocol (enruta atajos a features/*)
│   │   ├── signal_bridge.py         # UiSignalBridge (señales Qt QueuedConnection worker -> UI)
│   │   └── instance_guard.py        # Mutex global de instancia única y Shell AppUserModelID
│   │
│   ├── config/                      # Modelos de Dominio Globales y Persistencia
│   │   ├── __init__.py
│   │   ├── models.py                # ThemeMode, ActionCategory, ActionType, AppSettings, Shortcut, ActivityEntry
│   │   └── storage.py               # ShortcutStorage (guardado atómico + recuperación .bak + export/import)
│   │
│   ├── features/                    # Vertical Slices — Una Carpeta por Funcionalidad
│   │   ├── __init__.py
│   │   │
│   │   ├── mover/                   # FUNCIÓN: Mover archivos/carpetas + Conflictos + Deshacer
│   │   │   ├── __init__.py
│   │   │   ├── service.py           # MoveService, execute_move (con conflict_resolver), undo_move_batch
│   │   │   └── worker.py            # execute_same_device_move (O(1) MFT + replace/pre_renames), execute_cross_device_move (preserva omitidos)
│   │   │
│   │   ├── copiar/                  # FUNCIÓN: Copiar archivos/carpetas + Resolución comparativa de conflictos
│   │   │   ├── __init__.py
│   │   │   ├── conflicts.py         # ConflictAction (9 acciones/reglas), ResolvedConflictEffect (OVERWRITE vs MERGE), evaluate_conflict_policy
│   │   │   ├── models.py            # TransferProgress, PlannedTransferItem (pre_renames, replace_existing_dir, merge_existing_dir), TransferReport
│   │   │   ├── planner.py           # fast_scan_tree, resolve_collision, plan_transfer_batch (evaluación de políticas y guardias)
│   │   │   ├── worker.py            # execute_copy_item (staging atómico + rollback + pre_renames + delegación a shared.io_engine)
│   │   │   ├── service.py           # CopyService, execute_copy, execute_transfer
│   │   │   └── ui/
│   │   │       ├── __init__.py
│   │   │       ├── conflict_media.py   # Miniaturas, íconos vectoriales y formato español de fechas/tamaños
│   │   │       └── conflict_dialog.py  # FileConflictDialog (Sobrescribir/Sobrescribir todos + 6 reglas en lote para Copiar/Mover)
│   │   │
│   │   ├── carpetas/                # FUNCIÓN: Crear carpetas simples o anidadas
│   │   │   ├── __init__.py
│   │   │   ├── validator.py         # validate_folder_name (nombres reservados e ilegales Windows)
│   │   │   └── service.py           # CreateFolderService, create_directory
│   │   │
│   │   ├── programas/               # FUNCIÓN: Lanzar ejecutables, accesos directos y scripts
│   │   │   ├── __init__.py
│   │   │   └── launcher.py          # ProgramLauncherService, launch_program (proceso desacoplado)
│   │   │
│   │   ├── sistema/                 # FUNCIÓN: Ventanas, energía, inicio automático y UAC
│   │   │   ├── __init__.py
│   │   │   ├── models.py            # Re-export de SystemActionResult
│   │   │   ├── power.py             # execute_power_action (reiniciar, apagar, suspender, bloquear)
│   │   │   ├── windows.py           # get_foreground_window_info, close_window_by_hwnd, open_path_in_explorer
│   │   │   ├── startup.py           # Registro HKCU Run + Tarea Programada elevada sin UAC
│   │   │   ├── elevation.py         # is_running_as_admin, relaunch_as_administrator
│   │   │   └── service.py           # execute_system_shortcut
│   │   │
│   │   └── syncer/                  # FUNCIÓN: Sincronización de carpetas ultrarrápida
│   │       ├── __init__.py
│   │       ├── models.py            # CompareMode, SyncMode, DeletionMode, SyncOptions, SyncItem, SyncProfile...
│   │       ├── filters.py           # Sintaxis FreeFileSync (CompiledPatternSet, parse_time_shifts)
│   │       ├── state_db.py          # SyncStateDatabase (seguimiento bidireccional de borrados/conflictos)
│   │       ├── storage.py           # SyncProfileStorage (perfiles JSON atómicos)
│   │       ├── comparator.py        # compare_folder_pairs, replan_comparison_items, escaneo concurrente
│   │       ├── deletion.py          # send_to_recycle_bin, versionado, delete_sync_items_now
│   │       ├── executor.py          # execute_sync, copy_file_fast, move_file_fast (vía shared.io_engine)
│   │       ├── watcher.py           # RealTimeDirectoryWatcher (Win32 ReadDirectoryChangesW + debounce)
│   │       └── ui/
│   │           ├── __init__.py
│   │           ├── manual_html.py   # Manual interactivo embebido en HTML temático
│   │           ├── table_model.py   # SyncTableModel virtualizado (100k+ filas) + _LruIconCache
│   │           ├── widgets.py       # _DragCheckTableView, _DropPathEdit, _FolderPairRow
│   │           ├── options_dialog.py # _SyncOptionsDialog (F6 / F8 / Tiempo Real / Manual F1)
│   │           └── window.py        # SyncerWindow (orquestador de la ventana Syncer)
│   │
│   ├── shared/                      # Infraestructura Transversal (Sin Dependencias de Features ni UI)
│   │   ├── __init__.py
│   │   ├── results.py               # SystemActionResult (contrato compartido por programas y sistema)
│   │   ├── io_engine/               # Motor Unificado de E/S Nativa 200-300+ MB/s
│   │   │   ├── __init__.py
│   │   │   ├── win32_api.py         # Enlace único ctypes.WinDLL('kernel32'), constantes y mapeo de errores
│   │   │   ├── unbuffered_copy.py   # Pipeline doble búfer 8 MB sin caché + VirtualAlloc + CopyFileW
│   │   │   ├── transfer_scheduler.py # Planificador adaptativo (lotes pequeños vs flujos grandes)
│   │   │   ├── fast_scanner.py      # FindFirstFileExW (Basic + LargeFetch), macros y etiquetas de volumen
│   │   │   ├── progress.py          # ProgressTracker thread-safe con EMA y estrangulamiento
│   │   │   └── formatting.py        # format_bytes, format_speed, format_duration, rutas largas \\?\
│   │   ├── win32_explorer/          # Puente Universal de Exploradores de Archivos
│   │   │   ├── __init__.py
│   │   │   ├── structs.py           # Estructuras ABI Win32 (_LVITEMW_64/32, _INPUT, _GUITHREADINFO)
│   │   │   ├── win32_bindings.py    # Prototipos 64-bit seguros y com_apartment()
│   │   │   ├── window_classifier.py # ExplorerKind, clasificación y detección UIPI/elevación
│   │   │   ├── listview_reader.py   # Lectura directa SysListView32 (Everything sin portapapeles)
│   │   │   ├── clipboard_capture.py # Captura segura CF_HDROP con snapshot/restore sin ensuciar Win+V
│   │   │   └── bridge.py            # ExplorerBridge
│   │   └── hotkeys/                 # Subsistema Global de Atajos Win32
│   │       ├── __init__.py
│   │       ├── parser.py            # normalize_hotkey, parse_hotkey, validate_unique_hotkey, suggest_next_hotkey
│   │       └── manager.py           # HotkeyManager (hilo GetMessageW + RegisterHotKey)
│   │
│   ├── ui/                          # Shell Principal Qt 6 y Sistema de Diseño Azul
│   │   ├── __init__.py              # resolve_asset_path (dev y PyInstaller _MEIPASS)
│   │   ├── main_window.py           # MainWindow (título/barra lateral con v{__version__}, navegación y diálogos)
│   │   ├── tray_icon.py             # TrayIconManager (QSystemTrayIcon con tooltip v{__version__} y notificaciones)
│   │   ├── theme/
│   │   │   ├── __init__.py
│   │   │   ├── palette.py           # LIGHT_PALETTE, DARK_PALETTE, DWM titlebar sync
│   │   │   ├── stylesheet.py        # build_stylesheet (QSS 100% azul)
│   │   │   └── icons.py             # create_vector_icon (QPainter HiDPI)
│   │   ├── components/
│   │   │   ├── __init__.py
│   │   │   ├── controls.py          # BrandOrbWidget, AnimatedToggleSwitch, SidebarNavButton, ElidedPathLabel...
│   │   │   ├── dialogs.py           # ActionConfirmationDialog, CreateFolderDialog
│   │   │   └── hotkey_capture.py    # HotkeyCaptureEdit
│   │   ├── views/
│   │   │   ├── __init__.py
│   │   │   ├── shortcut_card.py     # Tarjetas de atajos y estado vacío
│   │   │   ├── history_page.py      # Renderizador del historial de actividad
│   │   │   ├── settings_view.py     # SettingsView
│   │   │   ├── legal_view.py        # LegalView (EULA, licencias, advertencias)
│   │   │   ├── shortcut_dialog.py   # ShortcutDialog
│   │   │   └── progress_dialog.py   # SpeedSparklineWidget, TransferProgressDialog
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
└── tests/                           # 106 pruebas unitarias, AST y smoke Qt 6
    ├── test_file_ops.py             # Transferencias, colisiones, hotkeys, sistema, storage, carpetas
    ├── test_explorer_bridge.py      # COM, Everything ListView, portapapeles seguro, UIPI/admin
    ├── test_sync_engine.py          # Escaneo Win32, filtros FFS, bidireccional DB, versionado, watcher
    └── test_high_speed_io.py        # Motor sin búfer, todas las reglas de conflicto, versión UI, AST y smoke Qt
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

    UI --> FeatureUI["src/features/*/ui/ (SyncerWindow, FileConflictDialog)"]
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
3. Las funciones **no** importan módulos privados de otra función; si dos funciones comparten un contrato (como `SystemActionResult` o `fast_copy_file`), ese contrato se promueve a `src/shared/`.
4. Prohibidas las importaciones relativas ascendentes (`from ..`); usar siempre rutas absolutas `from src.<capa>...` (regla Ruff `TID252`).

---

## 5. Modelo de Trabajo y Flujo de Ejecución

### 5.1 Flujo de un Atajo de Archivos (Mover / Copiar con Conflictos)

```mermaid
sequenceDiagram
    participant Win as Windows OS (WM_HOTKEY)
    participant HK as shared.hotkeys.HotkeyManager
    participant App as app.QuickMoveApplication
    participant Disp as app.ActionDispatcher (Worker Thread)
    participant Exp as shared.win32_explorer.ExplorerBridge
    participant Copy as features.copiar (planner + worker)
    participant IO as shared.io_engine (200-300+ MB/s)
    participant UI as ui.MainWindow (Qt Main Thread)

    Win->>HK: WM_HOTKEY (shortcut_id)
    HK->>App: _handle_hotkey_trigger(shortcut_id)
    App->>Disp: Inicia hilo ShortcutWorker
    Disp->>Exp: get_active_selection()
    Exp-->>Disp: Rutas seleccionadas (COM / ListView / CF_HDROP)
    Disp->>Copy: execute_transfer(..., conflict_resolver=host.request_conflict_decision_sync)
    alt Existe archivo/carpeta con el mismo nombre (Copiar o Mover)
        Copy->>App: conflict_resolver(ConflictInfo)
        App->>UI: UiSignalBridge.conflict_requested (QueuedConnection)
        UI->>UI: FileConflictDialog (Sobrescribir / Omitir / Conservar ambos + 6 reglas en lote)
        UI-->>App: ConflictDecision (libera threading.Event)
        App-->>Copy: ConflictDecision -> evaluate_conflict_policy()
    end
    Copy->>UI: Abre TransferProgressDialog al iniciar fase "transferring"
    Copy->>IO: run_tiered_batch() -> fast_copy_file() / fast_move_file()
    IO-->>UI: Actualizaciones estranguladas (>= 60 ms) de velocidad MB/s y ETA
    Copy-->>Disp: TransferReport
    Disp->>UI: Notificación en bandeja + registro en historial
```

### 5.2 Reglas de Concurrencia y Seguridad de Hilos
* **Hilo gráfico Qt (Main Thread):** Solo renderiza widgets, procesa eventos UI y ejecuta diálogos modales (`ActionConfirmationDialog`, `FileConflictDialog`, `CreateFolderDialog`, `QFileDialog`). Nunca ejecuta E/S de disco, COM ni `subprocess`.
* **Hilo de atajos Win32 (`Win32HotkeyLoop`):** Bucle bloqueante `GetMessageW` dedicado exclusivamente a `RegisterHotKey`/`WM_HOTKEY`.
* **Hilos trabajadores (`ShortcutWorker`, `FastIOSmall-*`, `FastIOLarge-*`, `FastIOReader`, `SyncerWatch-*`):** Ejecutan lógica de `features/*` y `shared/*`, comunicándose con la UI únicamente mediante `UiSignalBridge` (`Qt.ConnectionType.QueuedConnection`) y `threading.Event` cuando requieren confirmación síncrona del usuario.

---

## 6. Arquitectura del Motor I/O de 200–300+ MB/s (`src/shared/io_engine/`)

Diseñado siguiendo las guías oficiales de Microsoft Learn Win32 (`CreateFileW`, `File Buffering`, `SetFileInformationByHandle`, `CopyFileExW`, `FindFirstFileExW`) y la arquitectura de FastCopy:

| Escenario | Estrategia Aplicada | Motivo de Rendimiento |
|---|---|---|
| **Mover en el mismo volumen** | `MoveFileExW` / `shutil.move` (renombrado MFT, incluso con `OVERWRITE` y `RENAME_TARGET` vía staging atómico) | Operación **O(1)** instantánea sin leer ni escribir datos; los atributos `READONLY\|HIDDEN\|SYSTEM` solo se limpian en el fallback `ERROR_ACCESS_DENIED` (cero overhead en ruta normal). |
| **Archivos pequeños (`< 4 MB`)** | `kernel32.CopyFileW` sin callback Python en lotes paralelos de 32 elementos (`SMALL_WORKER_CHUNK_SIZE = 32`) | Cero adquisiciones del GIL por chunk, cero overhead de `Future`, amortiza latencia de apertura/MFT/antivirus en NVMe/SSD. |
| **Archivos grandes (`>= 4 MB`)** | Pipeline de doble búfer sin caché (`FILE_FLAG_NO_BUFFERING \| FILE_FLAG_SEQUENTIAL_SCAN`) con 2 bloques de **8 MB** alineados a 4 KB (`VirtualAlloc`) + preasignación NTFS (`FileAllocationInfo`) + truncado exacto (`FileEndOfFileInfo`) + `SetFileTime` | Evita llenar/desalojar el *Windows System Cache*, elimina fragmentación NTFS, reduce callbacks de progreso de ~5,000/s a ~38/s a 300 MB/s y limita concurrencia a `<= 2` flujos grandes para evitar *thrashing* del controlador. |
| **Respaldo automático** | `CopyFileExW(COPY_FILE_NO_BUFFERING)` -> `CopyFileExW(0)` (callback estrangulado cada 2 MB) -> streaming Python de 8 MB (`readinto`/`memoryview`) | Garantiza compatibilidad total con discos virtuales, unidades cifradas, FUSE o recursos de red SMB. |
| **Escaneo de directorios** | `FindFirstFileExW` con `FindExInfoBasic` + `FIND_FIRST_EX_LARGE_FETCH` y prefijo `\\?\` | Omite nombres cortos 8.3 y elimina llamadas `stat()` adicionales por archivo. |

**Benchmarks medidos localmente (128 MB + 50 archivos pequeños):**
* **Shortcut Copiar:** `1,250.3 MB/s` (`0.103 s`)
* **Syncer Espejo:** `926.1 MB/s` (`0.138 s`)

---

## 7. Guía de Extensión y Reglas de Calidad (Para Futuras Sesiones)

### Cómo agregar una nueva funcionalidad
1. Crea una carpeta nueva `src/features/<nueva_funcion>/` con `__init__.py`, `models.py` (si aplica), `service.py` y opcionalmente `worker.py` y `ui/`.
2. Expone únicamente su API pública en `src/features/<nueva_funcion>/__init__.py` con `__all__`.
3. Si necesita una capacidad transversal Win32 o I/O, colócala en `src/shared/` (sin importar nada de `src/features/`).
4. Conéctala en `src/app/action_dispatcher.py` y `src/app/application.py` (y en `src/config/models.py` si añade un `ActionType`).
5. Si requiere un diálogo modal desde un trabajador, añade una señal en `src/app/signal_bridge.py` y un método `ask_*` en `src/ui/main_window.py`.

### Gestión de Versiones (Release Checklist)
Para subir a una nueva versión (p. ej. `v1.1.3`), actualiza:
1. **Fuente única en código (`src/__init__.py` -> `__version__`):** Actualiza automáticamente `QApplication`, `MainWindow` (título y subtítulo de barra lateral), `SyncerWindow`, `FileConflictDialog`, `TrayIconManager` y `src/core/legal_texts.py`.
2. **Empaquetado e instalador:** `pyproject.toml`, `version_info.txt` (`filevers`, `prodvers`, `FileVersion`, `ProductVersion`), `build_exe.bat`, `installer/QuickShortcut.iss` y `packaging/winget/QuickMoveShortcuts.manifest.yaml`.
3. **Documentación y pruebas:** `README.md`, `ARCHITECTURE.md`, `QUALITY_RULES.md`, `Quick.md` y `tests/test_high_speed_io.py`.

### Checklist Obligatorio Antes de Cerrar Cualquier Cambio
* **Sin archivos monolíticos:** Mantener cada módulo nuevo idealmente por debajo de ~500 líneas y responsabilidad única.
* **Cero nombres indefinidos:** `tests/test_high_speed_io.py::TestStaticAndGuiStartupIntegrity::test_zero_undefined_names_across_src` audita por AST todo `src/` (evita `NameError` diferidos en PyInstaller).
* **Arranque real de GUI y versión probados:** `test_all_qt_windows_and_dialogs_instantiate_cleanly` instancia todas las ventanas/diálogos PySide6 y valida que la versión mostrada coincida con `src.__version__`.
* **Reglas estáticas:** Definidas en [pyproject.toml](pyproject.toml) (Ruff, Mypy `platform = "win32"`, Pytest), [.editorconfig](.editorconfig) y [QUALITY_RULES.md](QUALITY_RULES.md).
* **Comandos de verificación (suite actual: `106/106`):**
  ```powershell
  # 1. Sintaxis completa
  .\.venv\Scripts\python.exe -m compileall -q src tests

  # 2. Suite completa de pruebas (incluye AST + GUI + Motor I/O + Conflictos)
  .\.venv\Scripts\python.exe -m unittest discover -s tests -v

  # 3. Recompilar ejecutable autónomo (.exe + SHA256SUMS.txt)
  .\build_exe.bat

  # 4. Verificar metadatos PE del binario compilado
  (Get-Item dist\QuickShortcut.exe).VersionInfo | Format-List FileVersion, ProductVersion
  ```
