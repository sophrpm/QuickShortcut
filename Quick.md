# Quick.md — Arquitectura, Inventario Técnico y Guía de Mantenimiento

Documento técnico de referencia para **QuickShortcut (`v1.1.2`)** (para la arquitectura modular vigente consulta [ARCHITECTURE.md](ARCHITECTURE.md)). Contiene el inventario de módulos, flujos de ejecución e instrucciones de mantenimiento.

---

## 1. Árbol de Directorios (File Tree)

```text
quick_move_app/
├── .github/
│   └── workflows/
│       └── release.yml                     # CI/CD Windows: tests, PyInstaller, Inno Setup, SHA-256 y Release
├── assets/
│   └── icon.ico                            # Ícono multirresolución (16/32/48/64/256 px)
├── installer/
│   └── QuickMoveShortcuts.iss              # Script Inno Setup 6+ (instalador comercial con EULA y startup)
├── packaging/
│   └── winget/
│       └── QuickMoveShortcuts.manifest.yaml # Plantilla oficial de manifiesto para WinGet
├── src/
│   ├── __init__.py                         # Versión del paquete (__version__ = "1.1.2")
│   ├── main.py                             # Orquestador QuickMoveApplication, hilos, mutex y despacho UI
│   ├── config/
│   │   ├── __init__.py
│   │   ├── models.py                       # ActionType, ActionCategory, ThemeMode, AppSettings, Shortcut, ActivityEntry
│   │   └── storage.py                      # Lectura/escritura atómica JSON, migración v1->v2, respaldo .bak, export/import
│   ├── core/
│   │   ├── __init__.py
│   │   ├── explorer_bridge.py              # Puente universal: COM Shell.Application (Explorer/Escritorio), SysListView32 (Everything) y portapapeles restaurado CF_HDROP (cualquier explorador)
│   │   ├── file_ops.py                     # Motor rápido: os.scandir(), CopyFileExW nativo + fallback 4MB, ThreadPoolExecutor, progreso y undo
│   │   ├── hotkey_manager.py               # Bucle Win32 RegisterHotKey/GetMessageW, validación y sugerencia inteligente
│   │   ├── legal_texts.py                  # Textos legales embebidos (EULA, permisos/terceros y advertencias)
│   │   └── system_ops.py                   # Lanzador de programas, WM_CLOSE seguro, energía/sesión, Registro startup y abrir carpetas
│   ├── ui/
│   │   ├── __init__.py                     # resolve_asset_path (dev + sys._MEIPASS de PyInstaller)
│   │   ├── main_window.py                  # MainWindow PySide6 (sidebar animada 228<->72px, paleta azul, búsqueda, filtros rápidos y tarjetas grid)
│   │   ├── progress_dialog.py              # Ventana de progreso estilo File Explorer (gráfica de velocidad MB/s, ETA, tiempo y cancelar)
│   │   ├── settings_dialog.py              # SettingsView (solo configuración) y LegalView (términos, permisos legales y advertencias) en PySide6
│   │   ├── shortcut_dialog.py              # QDialog de creación/edición con HotkeyCaptureEdit, QComboBox (incl. destino dinámico) y confirmaciones
│   │   ├── tray_icon.py                    # QSystemTrayIcon nativo de Qt 6, menú contextual y notificaciones Windows
│   │   └── widgets.py                      # Sistema de temas azules QSS, íconos vectoriales QPainter, AnimatedToggleSwitch y AnimatedStackedWidget
│   └── utils/
│       ├── __init__.py
│       └── logger.py                       # Logs rotativos (2 MB x 5) en %APPDATA%\QuickMoveShortcuts\logs\app.log
├── tests/
│   └── test_file_ops.py                    # Suite unittest (colisiones, errores, hotkeys, sistema, undo, storage y migración)
├── .gitignore                              # Exclusiones Git (.venv, build, dist, *.spec, *.bak, *.log)
├── build_exe.bat                           # Compilación automatizada PyInstaller (--onefile --windowed) + SHA256SUMS.txt
├── DISCLAIMER.md                           # Advertencias de seguridad, UIPI y SmartScreen / firma digital
├── LICENSE.txt                             # EULA comercial propietario plantilla
├── PRIVACY_POLICY.md                       # Política de privacidad 100% local (sin telemetría ni portapapeles)
├── pyproject.toml                          # Metadatos estándar de paquete Python y dependencias
├── Quick.md                                # Este documento de arquitectura y mantenimiento
├── README.md                               # Guía rápida de instalación, uso, pruebas y publicación
├── requirements.txt                        # Dependencias mínimas con versiones fijadas
├── THIRD_PARTY_LICENSES.md                 # Licencias de terceros + nota de cumplimiento LGPL-3.0 (pystray)
└── version_info.txt                        # Recurso PE de versión Windows para PyInstaller (--version-file)
```

---

## 2. Arquitectura y Regla SRP (Principio de Responsabilidad Única)

La aplicación sigue una arquitectura estricta en 4 capas unidireccionales:

```text
┌──────────────────────────────────────────────────────────┐
│                 src/main.py (Orquestador)                │
│  QuickMoveApplication: conecta eventos, hilos y estado   │
└───────┬────────────────────┬────────────────────┬────────┘
        │                    │                    │
        ▼                    ▼                    ▼
┌───────────────┐   ┌─────────────────┐   ┌────────────────┐
│   src/ui/     │   │    src/core/    │   │  src/config/   │
│ Solo vista y  │   │ Lógica Windows: │   │ Modelos y JSON │
│ callbacks UI  │   │ COM, archivos,  │   │ atómico (.bak) │
│ (sin shutil,  │   │ hotkeys y       │   │ + export/import│
│  COM ni Popen)│   │ sistema/energía │   │                │
└───────────────┘   └────────┬────────┘   └────────┬───────┘
                             │                     │
                             ▼                     ▼
                      ┌─────────────────────────────────┐
                      │  src/utils/logger.py (%APPDATA%)│
                      └─────────────────────────────────┘
```

### Reglas arquitectónicas clave
1. **Hilo de GUI (Main Thread):** Qt 6 (`QApplication`) vive exclusivamente en el hilo principal. Toda comunicación desde `HotkeyManager` o hilos de trabajo se despacha mediante señales Qt en cola (`_UiSignalBridge` con `Qt.ConnectionType.QueuedConnection`).
2. **Hilo de Atajos Globales (`Win32HotkeyLoop`, daemon):** Bucle bloqueante `user32.GetMessageW` con 0% CPU en reposo. `RegisterHotKey` y `UnregisterHotKey` se ejecutan **siempre dentro de ese mismo hilo** vía cola + `PostThreadMessageW(WM_APP_SYNC)`.
3. **Bandeja del Sistema nativa (`QSystemTrayIcon`):** Vive directamente en el bucle principal de Qt 6 sin hilos extra ni `pystray`/`Pillow`.
4. **Hilos de Trabajo (`ShortcutWorker-*`, daemon):** Cada disparo de atajo lanza un hilo daemon independiente que inicializa COM (`pythoncom.CoInitialize()` / `CoUninitialize()`), pide confirmación síncrona segura al hilo Tk si aplica y ejecuta archivos/sistema sin congelar la interfaz.
5. **SRP estricto:** `src/ui/` nunca importa `shutil`, `win32com`, `pythoncom` ni `subprocess`.

---

## 3. Flujos Principales (Core Flows)

### 3.1 Flujo de Archivos (`ActionType.MOVE` / `ActionType.COPY`)
1. El usuario registra un atajo de tipo Mover o Copiar y selecciona archivos/carpetas en Windows File Explorer.
2. Presiona la combinación global → `Win32HotkeyLoop` recibe `WM_HOTKEY` y dispara `_handle_hotkey_trigger(shortcut_id)`.
3. Se inicia un `ShortcutWorker` daemon → llama a `ExplorerBridge.get_active_selection()`.
4. `ExplorerBridge` clasifica la ventana en primer plano:
   * **Explorador de Windows (`CabinetWClass`/`ExploreWClass`) y Escritorio:** usa COM `Shell.Application` (identificando la pestaña activa en Win11 vía `ShellTabWindowClass` + `IShellBrowser.GetWindow()`), sin tocar el portapapeles.
   * **Everything (`EVERYTHING*` / `everything*.exe`):** lee directamente `SysListView32`/`EVERYTHING_LISTVIEW` mediante `LVM_GETNEXTITEM` + `LVM_GETITEMTEXTW` (sin portapapeles, soporta 64/32 bits y cualquier orden/idioma de columnas), con respaldo seguro por portapapeles si la columna Ruta está oculta.
   * **Otros exploradores de archivos (Files, Directory Opus, Total Commander, OneCommander, FreeCommander, XYplorer, Q-Dir, diálogos Abrir/Guardar y cualquier otro explorador compatible con `CF_HDROP`):** realiza captura verificada por número de secuencia del portapapeles (`GetClipboardSequenceNumber`) y restaura el contenido previo del usuario automáticamente.
   * Si el explorador objetivo corre como Administrador (ej. Everything con `run_as_admin=1`) y la app es estándar, detecta el límite UIPI e informa cómo resolverlo (o usar *Configuración → Reiniciar como Administrador*).
   * Si la ventana activa no es un explorador (navegadores, terminales, editores, etc.), devuelve `None` y el evento se **ignora silenciosamente**.
6. Si el atajo tiene `ask_destination=True`, abre el selector nativo de carpetas de Windows (`QFileDialog.getExistingDirectory`) en primer plano antes de transferir.
7. Si `shortcut.should_confirm(settings)` es `True`, solicita confirmación en el hilo Qt mediante `ActionConfirmationDialog` (bloqueando solo al worker con `threading.Event`).
8. Si existe un archivo o carpeta con el mismo nombre en destino (tanto en **Copiar** como en **Mover**), abre `FileConflictDialog` con vista comparativa, los 5 mosaicos (**Sobrescribir**, **Sobrescribir todos**, **Omitir**, **Omitir todos**, **Conservar ambos**) y las 6 reglas en lote. Al elegir **Sobrescribir** sobre una carpeta se reemplaza por completo el directorio destino mediante respaldo atómico con rollback (sin dejar contenido antiguo residual); las reglas condicionales por fecha/tamaño evalúan archivo por archivo y, en **Mover**, conservan en origen los archivos omitidos.
9. Abre `TransferProgressDialog` al comenzar la fase `transferring` (estilo Windows File Explorer con barra de progreso, gráfica de velocidad en vivo MB/s, ETA y cancelar) y ejecuta `execute_transfer()` sobre `src/shared/io_engine/`: escaneo nativo `FindFirstFileExW` (`LargeFetch`), verificación de espacio libre, movimiento instantáneo O(1) en el mismo volumen (incluyendo `OVERWRITE` y `RENAME_TARGET`) o motor híbrido 200–300+ MB/s (`CopyFileW` paralelo para `< 4 MB` y doble búfer sin caché de 8 MB con `VirtualAlloc` para `>= 4 MB`).
10. Si fue `MOVE` exitoso, guarda el lote en `_last_move_items` para habilitar **↶ Deshacer último movimiento** (`undo_move_batch`).
11. Envía notificación discreta por `TrayIconManager.notify()` y registra la entrada en el **Historial**.

### 3.2 Flujo de Programas, Ventana Activa y Energía
1. Funciona globalmente desde cualquier aplicación (no exige foco en File Explorer).
2. Para `CLOSE_WINDOW`, `_handle_hotkey_trigger` captura `(hwnd, title, class_name)` **antes** de abrir cualquier diálogo de confirmación (evitando que el diálogo robe el foco y se cierre a sí mismo).
3. Si `should_confirm` es `True` (activado por defecto en `SYSTEM_RESTART`, `SYSTEM_SHUTDOWN` y `SYSTEM_SLEEP`), muestra `ActionConfirmationDialog` con estilo de alerta.
4. Ejecuta `system_ops.execute_system_shortcut()`:
   * `RUN_PROGRAM`: valida ruta, parsea argumentos (`shlex.split`) y lanza con `subprocess.Popen` desacoplado (`DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP`) o `os.startfile` para `.lnk`/`.url`.
   * `CLOSE_WINDOW`: verifica que `class_name` no pertenezca a `PROTECTED_WINDOW_CLASSES` (`Progman`, `WorkerW`, `Shell_TrayWnd`, etc.) y envía `PostMessage(hwnd, WM_CLOSE, 0, 0)`.
   * `SYSTEM_LOCK`: `user32.LockWorkStation()`.
   * `SYSTEM_SLEEP`: `powrprof.SetSuspendState(False, False, False)`.
   * `SYSTEM_RESTART` / `SYSTEM_SHUTDOWN`: `shutdown /r /t 0` / `shutdown /s /t 0` con `CREATE_NO_WINDOW`.
5. Notifica el resultado por bandeja y añade registro al Historial.

### 3.3 Flujo de Persistencia Atómica y Recuperación
* Ruta: `%APPDATA%\QuickMoveShortcuts\shortcuts_config.json` (esquema `version: 2`).
* Escritura atómica: `NamedTemporaryFile` en el mismo directorio → `flush()` → `os.fsync()` → `os.replace()`.
* Migración automática: los archivos `version: 1` (sin `settings`, `arguments`, `require_confirmation` o `enabled`) cargan sin pérdida aplicando valores por defecto.
* Recuperación ante corrupción: si falla el parseo o el esquema, se copia a `shortcuts_config.json.bak`, se genera un JSON limpio y se informa al usuario.

---

## 4. Inventario de Archivos, Clases y Funciones

### `src/utils/logger.py`
* `get_app_data_dir() -> Path`: Crea/devuelve `%APPDATA%\QuickMoveShortcuts`.
* `get_log_file_path() -> Path`: Crea/devuelve `%APPDATA%\QuickMoveShortcuts\logs\app.log`.
* `setup_logging(level) -> Logger`: Configura `RotatingFileHandler` (2 MB, 5 backups, UTF-8) con fallback a `StreamHandler`.
* `get_logger(name) -> Logger`: Devuelve logger hijo bajo el espacio `quick_move.<name>`.

### `src/config/models.py`
* `ThemeMode`: `SYSTEM`, `DARK`, `LIGHT` (`display_label`).
* `ActionCategory`: `FILES`, `PROGRAM`, `SYSTEM`.
* `ActionType`: 8 acciones (`MOVE`, `COPY`, `RUN_PROGRAM`, `CLOSE_WINDOW`, `SYSTEM_RESTART`, `SYSTEM_SHUTDOWN`, `SYSTEM_SLEEP`, `SYSTEM_LOCK`) con propiedades `category`, `is_file_action`, `is_power_action`, `requires_target`, `default_require_confirmation`, `display_label`, `combo_label`, `description`, `toggled()`.
* `AppSettings`: `theme`, `run_on_startup`, `confirm_all_actions`, `confirm_power_actions`, `terms_accepted`, `terms_accepted_at`, `to_dict()`, `from_dict()`.
* `Shortcut`: `hotkey`, `action`, `destination`, `arguments`, `require_confirmation`, `enabled`, `id`, `should_confirm()`, `summary_target()`, `to_dict()`, `from_dict()`.
* `ActivityEntry`: Registro de actividad (`timestamp`, `hotkey`, `action_label`, `summary`, `success`, `create()`).

### `src/config/storage.py`
* `LoadResult`: Dataclass con `shortcuts`, `settings`, `recovered_from_corruption`, `backup_path`.
* `ShortcutStorage`: `load_with_status()`, `load()`, `save()`, `export_to()`, `import_from()`, `_parse_payload()`, `_backup_corrupt_file()`.

### `src/core/explorer_bridge.py`
* `ExplorerBridgeError`: Excepción tipada para fallos COM.
* `ExplorerBridge`: `get_foreground_explorer_hwnd()`, `get_active_selection()`, `_get_active_tab_hwnd()`, `_find_matching_window()`, `_get_shell_browser_hwnd()`, `_extract_selected_paths()`.

### `src/core/file_ops.py`
* Excepciones: `InsufficientSpaceError`, `DestinationUnavailableError`, `SelfTransferError`.
* Dataclasses: `TransferItemResult`, `TransferReport` (`success_count`, `renamed_count`, `has_errors`, `format_notification()`).
* Funciones: `resolve_collision()`, `compute_path_size()`, `is_same_device()`, `validate_destination()`, `execute_transfer()`, `undo_move_batch()`.

### `src/core/hotkey_manager.py`
* Excepciones: `InvalidHotkeyError`, `DuplicateHotkeyError`.
* Helpers puros: `normalize_hotkey()`, `format_hotkey_display()`, `parse_hotkey()`, `has_duplicate_hotkey()`, `validate_unique_hotkey()`, `suggest_next_hotkey()`.
* `HotkeyManager`: `start()`, `stop()`, `sync_shortcuts()`, `set_paused()`, `is_paused`. Ignora atajos con `enabled=False`.

### `src/core/system_ops.py`
* `SystemActionResult`: Dataclass con `success`, `title`, `message`.
* Startup Windows: `build_startup_command()`, `is_startup_enabled()`, `set_startup_enabled()`.
* Ventanas y programas: `get_foreground_window_info()`, `launch_program()`, `close_window_by_hwnd()`, `open_path_in_explorer()`.
* Energía y despacho: `execute_power_action()`, `execute_system_shortcut()`.

### `src/core/legal_texts.py`
* Constantes: `TERMS_AND_CONDITIONS_TEXT`, `LEGAL_PERMISSIONS_TEXT`, `SAFETY_WARNINGS_TEXT`.

### `src/ui/`
* `__init__.py`: `resolve_asset_path()`.
* `widgets.py`: `LIGHT_PALETTE`, `DARK_PALETTE`, `detect_windows_theme()`, `resolve_palette()`, `apply_windows_titlebar_theme()`, `draw_rounded_rect()`, `HoverTooltip`, `BrandOrb`, `RoundedButton`, `RoundedIconButton`, `SidebarNavItem`, `ToggleSwitch`, `RoundedBadge`, `RoundedComboBox`, `ActionConfirmationDialog`.
* `main_window.py`: `MainWindow` (sidebar lateral colapsable con flecha `«`/`»`, paleta azul Claro/Oscuro, búsqueda instantánea, tarjetas compactas con caja de ruta expandible y wrap dinámico al 100%, historial y vistas embebidas).
* `settings_dialog.py`: `SettingsView` (solo configuración: tema con vista previa en vivo, `Run on Startup`, confirmaciones, exportar/importar JSON y abrir logs) y `LegalView` (vista exclusiva desde el menú *Legal y Términos*: Términos y Condiciones, Permisos Legales y Advertencias).
* `shortcut_dialog.py`: `ShortcutDialog` (captura de teclas por keycodes Win32, `RoundedComboBox` para elegir la función, campos dinámicos según acción y toggle de confirmación).
* `tray_icon.py`: `create_fallback_icon()`, `load_tray_image()`, `TrayIconManager`.

### `src/main.py`
* `_configure_windows_shell()`, `_acquire_single_instance_mutex()`, `_release_mutex()`.
* `QuickMoveApplication`: Coordina toda la app, mutex de instancia única, confirmación síncrona entre hilos, historial de 50 eventos y pila de deshacer último movimiento.

---

## 5. Servicios de Distribución y Publicación Comercial

| Servicio / Canal | Archivo en el repo | Propósito y pasos clave |
| :--- | :--- | :--- |
| **PyInstaller (Ejecutable portable)** | `build_exe.bat`, `version_info.txt` | Genera `dist\QuickMoveShortcuts.exe` (`--onefile --windowed`) con ícono, metadatos PE y `SHA256SUMS.txt`. |
| **Inno Setup (Instalador `.exe`)** | `installer/QuickMoveShortcuts.iss` | Compilar con `iscc installer\QuickMoveShortcuts.iss` → `dist\installer\QuickMoveShortcuts-Setup-2.0.0.exe` (sin requerir UAC, con EULA y opción Startup). |
| **GitHub Releases (CI/CD)** | `.github/workflows/release.yml` | Al hacer push de un tag `v*`, corre tests, compila `.exe` e instalador, calcula SHA-256 y publica los artefactos automáticamente. |
| **Windows Package Manager (WinGet)** | `packaging/winget/QuickMoveShortcuts.manifest.yaml` | Actualizar `InstallerUrl` e `InstallerSha256` y enviar PR a `microsoft/winget-pkgs`. |
| **Tiendas (Gumroad, LemonSqueezy, Paddle, Web)** | `LICENSE.txt`, `PRIVACY_POLICY.md`, `DISCLAIMER.md`, `THIRD_PARTY_LICENSES.md` | Adjuntar los documentos legales y subir el instalador **firmado digitalmente**. |
| **Firma Digital (SmartScreen)** | `signtool.exe` (ver `README.md`) | Firmar tanto `QuickMoveShortcuts.exe` como el instalador Inno Setup con certificado Code Signing EV/OV antes de vender. |

> **Nota LGPL-3.0 (`pystray`):** Antes de ventas masivas a gran escala, revisa `THIRD_PARTY_LICENSES.md` (opción `--onedir` con instalador Inno Setup o sustitución por `Shell_NotifyIconW` vía `ctypes` para eliminar dependencias LGPL).

---

## 6. Guía de Mantenimiento

### Cómo agregar una nueva acción global
1. Añadir el nuevo miembro en `ActionType` dentro de `src/config/models.py` (incluyendo `category`, `display_label`, `combo_label`, `description` y `default_require_confirmation`).
2. Implementar su lógica operativa en `src/core/system_ops.py` (o `file_ops.py`) con manejo específico de excepciones.
3. Añadir su estilo visual en `_ACTION_VISUALS` en `src/ui/main_window.py` (el `RoundedComboBox` de `ShortcutDialog` se actualiza automáticamente a partir de `ActionType`).
4. Agregar pruebas unitarias en `tests/test_file_ops.py`.

### Cómo subir una nueva versión (Release Checklist)
1. Actualizar versión en:
   * `src/__init__.py` (`__version__`)
   * `pyproject.toml` (`version`)
   * `version_info.txt` (`filevers`, `prodvers`, `FileVersion`, `ProductVersion`)
   * `installer/QuickShortcut.iss` (`MyAppVersion`)
   * `packaging/winget/QuickMoveShortcuts.manifest.yaml` (`PackageVersion`, `InstallerUrl`, `InstallerSha256`)
2. Ejecutar pruebas y verificación local:
   ```powershell
   .\.venv\Scripts\python.exe -m unittest discover -s tests -v
   .\build_exe.bat
   ```
3. Crear etiqueta y publicar:
   ```powershell
   git tag v1.1.2
   git push origin v1.1.2
   ```

### Diagnóstico rápido de incidencias
* **Logs locales:** `%APPDATA%\QuickMoveShortcuts\logs\app.log` (accesible con 1 clic desde *Configuración → Abrir carpeta de logs*).
* **Atajo no se registra:** Verificar conflictos con Windows/otras apps en el badge amarillo/rojo `⚠` de la tarjeta (error Win32 `1409` = ya reservado; error `5` = restringido por privilegios/UIPI).
* **No cierra una ventana elevada:** Windows UIPI impide enviar `WM_CLOSE` desde un proceso estándar a una ventana ejecutada como Administrador.
* **Configuración dañada:** El archivo corrupto se conserva automáticamente en `%APPDATA%\QuickMoveShortcuts\shortcuts_config.json.bak`.
