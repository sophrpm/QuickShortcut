# QuickShortcut `v1.2.0`

Aplicación de escritorio **modular, ligera y ultrarrápida para Windows** construida con **PySide6 (Qt 6)** y APIs nativas **Win32** que automatiza flujos diarios mediante **atajos de teclado globales**: mover/copiar a **200–300+ MB/s**, crear carpetas, sincronizar discos con **Syncer**, lanzar programas y controlar ventanas y energía del sistema.

---

## Novedades en `v1.2.0`

* **Diseño minimalista nativo estilo Windows 11 Fluent (sin estética genérica / *AI vibes*):**
  * Nueva rampa neutra en modo **Claro y Oscuro** con un único acento azul funcional (`#0067C0` / `#2F81F7`), contraste accesible `>= 4.5:1`, tipografía nativa **Segoe UI Variable** (máximo 2 pesos: Regular 400 y Semibold 600), geometría diferenciada (`8px` tarjetas con contorno fino `1px` sin sombras coloreadas, `6px` controles, `4–5px` etiquetas) y cero emojis o brillos decorativos.
  * Marca geométrica plana en la barra lateral (sin gradientes radiales) y navegación compacta estilo *NavigationView* con indicador lateral de `3px`.
* **Control interactivo de conflictos para archivos en uso (`src/shared/io_engine/file_locks.py` + `FileInUseDialog`):**
  * Detecta automáticamente archivos o carpetas bloqueados/abiertos por otro programa (`ERROR_SHARING_VIOLATION` / `ERROR_LOCK_VIOLATION` y escaneo de bloqueo en carpetas) en **Mover**, **Copiar**, **Deshacer movimiento** y **Syncer**.
  * Consulta localmente la API nativa **Windows Restart Manager (`rstrtmgr.dll`)** para identificar qué programa mantiene abierto el archivo y muestra un diálogo centrado en pantalla con botones **Reintentar** y **Cancelar** para que el usuario cierre el programa y reanude sin perder la operación.
* **Opción de inicio en la bandeja del sistema (`start_in_tray`):**
  * Nuevo interruptor en **Configuración → Iniciar en la bandeja del sistema (minimizado)** (además de los argumentos opcionales `--tray` / `--minimized`) para arrancar QuickShortcut directamente en segundo plano sin abrir la ventana principal.
* **Popups centrados en pantalla y explorador nativo de Windows 11 (`IFileOpenDialog`) mostrando todos los archivos con selección en 1 clic (`src/ui/components/positioning.py`, `file_dialogs.py` y `native_file_dialog.py`):**
  * Todos los diálogos y avisos (`ShortcutDialog`, `ActionConfirmationDialog`, `CreateFolderDialog`, `FileConflictDialog`, `FileInUseDialog`, `TransferProgressDialog`, `_SyncOptionsDialog`, `QInputDialog`, `QMessageBox` y selectores de archivos) abren centrados en la pantalla activa.
  * Todos los selectores de carpetas en cualquier acción (**Mover**, **Copiar**, **Crear carpeta**, **Nuevo/Editar atajo** y **Syncer**) utilizan el **diálogo nativo predeterminado de Windows 11 (`IFileOpenDialog` sin `FOS_PICKFOLDERS` y con `ClientGuid` dedicado)** con Acceso rápido, Galería, búsqueda y tema nativo, mostrando **tanto carpetas como todos los archivos (`*.*`)** sin el panel colapsable de guardado (*Hide Folders* / *Save as type*).
  * Un ancla Win32 invisible en el monitor activo y el centrado diferido (`WM_APP_CENTER_DIALOG`) evitan saltos de DPI entre monitores (p. ej. 100% ↔ 200%) que colapsaban la vista DirectUI en Windows 11. Al pulsar **Seleccionar carpeta** (`WM_COMMAND/IDOK` + cierre inmediato `WM_CLOSE`), si estás dentro de una carpeta (p. ej. `Downloads`) con el campo vacío la selecciona de inmediato sin pedir nombre ni carpeta adicional, y si resaltaste una subcarpeta con un clic (p. ej. `Books`) la selecciona directo vía `IFileOpenDialog::GetSelectedItems` sin entrar en ella (doble clic sigue entrando normalmente).
* **Detección fiable de archivos seleccionados en Windows 11 File Explorer (`src/shared/win32_explorer/bridge.py`):**
  * Resolución precisa de la **pestaña activa visible/enfocada** (`ShellTabWindowClass` mediante `GetGUIThreadInfo` + `IsWindowVisible`) en Exploradores con múltiples pestañas abiertas, evitando leer pestañas ocultas en segundo plano.
  * Drenado de mensajes STA (`PumpWaitingMessages`), refresco automático de proxies COM `Shell.Application` y recuperación transparente vía captura segura `CF_HDROP` (preservando el portapapeles y respetando cuadros de texto/búsqueda) cuando Windows 11 (casillas de selección, Inicio, Galería, Búsqueda o OneDrive) devuelve `SelectedItems()` vacío.
* **Respuesta ultrarrápida de atajos y mayor velocidad de transferencia NVMe/SSD (`v1.2.0`):**
  * Hilo global `Win32HotkeyLoop` con prioridad `THREAD_PRIORITY_ABOVE_NORMAL` y pool persistente pre-calentado (`ShortcutWorkerPool`) con apartamento COM STA y proxy `Shell.Application` cacheados por hilo, eliminando latencia de arranque en frío al presionar un atajo.
  * Pool reutilizable de búferes `VirtualAlloc` alineados a página (`_AlignedBufferPool`, evita miles de *page faults* del kernel por archivo grande), caché por unidad de alineación de sector y soporte nativo Windows 11 **`CopyFile2`** (`COPY_FILE_ENABLE_SPARSE_COPY`).
* **Toggle *Siempre Admin* corregido (64-bit seguro):** Prototipos `HANDLE`/`HINSTANCE` 64-bit en el mutex y `ShellExecuteW`, liberación ordenada de hotkeys antes de relanzar elevado (`--elevated-restart`) y reversión visual inmediata del interruptor al cancelar UAC.
* **Versión unificada `v1.2.0`:** Fuente única en `src/__init__.py` sincronizada con interfaz Qt, bandeja del sistema, textos legales, metadatos PE, instalador Inno Setup, WinGet y toda la documentación.

---

## Funcionalidades principales

* **Mover y Copiar desde cualquier explorador (Windows Explorer, Everything, Files, Total Commander, Directory Opus y 45+ gestores):**
  * Explorador de Windows / Escritorio vía COM `Shell.Application` (sin usar portapapeles).
  * **Everything** mediante lectura directa de `SysListView32` entre procesos (sin portapapeles).
  * Cualquier explorador de terceros vía captura segura `CF_HDROP` restaurando el portapapeles original.
  * **Motor I/O nativo de 200–300+ MB/s (`src/shared/io_engine/`):** pipeline doble búfer sin caché (`FILE_FLAG_NO_BUFFERING`) de 8 MB con `VirtualAlloc` y preasignación NTFS para archivos `>= 4 MB`, `CopyFileW` paralelo en lotes para `< 4 MB` y movimiento O(1) instantáneo en el mismo volumen.
  * **Resolución comparativa de conflictos (`FileConflictDialog`):** compara origen y destino con vista previa, fechas y tamaños, ofreciendo **Sobrescribir / Sobrescribir todos / Omitir / Omitir todos / Conservar ambos** y 6 reglas en lote, reemplazo atómico de carpetas con rollback y preservación de archivos omitidos en origen al mover.
  * **Control de archivos en uso (`FileInUseDialog`):** detecta archivos o carpetas abiertos en otras aplicaciones mediante Windows Restart Manager y permite **Reintentar** o **Cancelar** en el acto.
  * Verificación previa de espacio libre y **Deshacer último movimiento**.
* **Soporte para exploradores elevados (Administrador / UIPI):** Detecta automáticamente discrepancias de elevación (p. ej. Everything con `run_as_admin=1`), ofrece reiniciar elevado y, con *Siempre Admin* + *Inicio automático*, crea una tarea programada de Windows sin aviso UAC.
* **Crear carpetas con un atajo (`src/features/carpetas`):** Crea directorios simples o subcarpetas anidadas en ruta fija o seleccionando ubicación al momento, con validación estricta de nombres Windows.
* **Syncer — Sincronización ultrarrápida de carpetas (`src/features/syncer`):**
  * Escaneo nativo Win32 (`FindFirstFileExW` con `FindExInfoBasic` y `FIND_FIRST_EX_LARGE_FETCH`).
  * Tabla virtualizada (`QTableView` + `QAbstractTableModel`) con caché LRU diferida de íconos para >100,000 archivos.
  * Modos **Espejo**, **Actualizar/Copiar**, **Bidireccional** (con base de datos de estado), **Personalizado** y **Mover**, más control de archivos en uso (**Reintentar / Cancelar**).
  * Filtros estilo FreeFileSync (`\carpeta\`, `*:`, `|`, tamaño, antigüedad), macros y etiquetas de volumen (`%Date%`, `[Backup]\...`), versionado o Papelera de reciclaje y monitoreo en tiempo real (`ReadDirectoryChangesW`).
* **Lanzador de programas (`src/features/programas`):** Ejecuta `.exe`, `.lnk`, `.url` o scripts con argumentos opcionales y prueba rápida desde la tarjeta.
* **Control de ventanas y energía (`src/features/sistema`):** Cerrar ventana activa (`WM_CLOSE` protegiendo escritorio y barra de tareas), **Reiniciar**, **Apagar**, **Suspender** y **Bloquear sesión**.
* **Interfaz minimalista Qt 6 (Claro / Oscuro / Sistema):** Barra lateral colapsable, switches deslizantes, buscador en vivo, filtros rápidos, íconos vectoriales HiDPI, inicio opcional en bandeja, perfiles `.json` exportables y panel legal integrado.

---

## Arquitectura del proyecto (`v1.2.0`)

```text
quick_move_app/
├── ARCHITECTURE.md                 # Fuente única de verdad arquitectónica (v1.2.0)
├── pyproject.toml                  # Metadatos v1.2.0 + reglas Ruff, Mypy y Pytest
├── QUALITY_RULES.md                # Estándares de arquitectura, UI minimalista y rendimiento I/O
├── .editorconfig                   # Convenciones de formato del editor
├── README.md                       # Documentación principal (v1.2.0)
├── Quick.md                        # Referencia técnica extendida (v1.2.0)
├── DISCLAIMER.md                   # Advertencias de seguridad y descargo (v1.2.0)
├── PRIVACY_POLICY.md               # Política de privacidad local (v1.2.0)
├── THIRD_PARTY_LICENSES.md         # Licencias de terceros (v1.2.0)
├── src/
│   ├── __init__.py                 # __version__ = "1.2.0"
│   ├── main.py                     # Punto de entrada ligero (Qt + instancia única)
│   ├── app/                        # Composición y orquestación de aplicación
│   │   ├── application.py          # QuickMoveApplication (incluye start_in_tray y file_lock_requested)
│   │   ├── action_dispatcher.py    # Delegación de atajos hacia features/*
│   │   ├── signal_bridge.py        # Puente thread-safe de señales Qt
│   │   └── instance_guard.py       # Mutex de instancia única y AppUserModelID
│   ├── config/                     # Modelos de dominio y almacenamiento JSON atómico
│   │   ├── models.py               # AppSettings (incluye start_in_tray), Shortcut, ActionType
│   │   └── storage.py
│   ├── features/                   # Carpetas dedicadas por funcionalidad (Vertical Slices)
│   │   ├── mover/                  # service.py (move + undo), worker.py (O(1) + replace + lock retry)
│   │   ├── copiar/                 # conflicts.py, models.py, planner.py, worker.py, service.py,
│   │   │   └── ui/                 # conflict_dialog.py, file_lock_dialog.py, conflict_media.py
│   │   ├── carpetas/               # validator.py, service.py
│   │   ├── programas/              # launcher.py
│   │   ├── sistema/                # models.py, power.py, windows.py, startup.py, elevation.py, service.py
│   │   └── syncer/                 # models.py, filters.py, state_db.py, storage.py, comparator.py,
│   │       └── ui/                 # deletion.py, executor.py, watcher.py + GUI virtualizada
│   ├── shared/                     # Servicios transversales Win32 y motor I/O
│   │   ├── io_engine/              # win32_api, file_locks (Restart Manager + retry), unbuffered_copy,
│   │   │                           # transfer_scheduler, fast_scanner, progress, formatting
│   │   ├── win32_explorer/         # structs, win32_bindings, window_classifier, listview_reader,
│   │   │                           # clipboard_capture, bridge
│   │   ├── hotkeys/                # parser.py, manager.py
│   │   └── results.py              # Contratos compartidos de resultados
│   ├── ui/                         # Shell principal Qt 6 y sistema de diseño minimalista Fluent
│   │   ├── main_window.py
│   │   ├── tray_icon.py
│   │   ├── theme/                  # palette.py (neutra + 1 acento), stylesheet.py, icons.py
│   │   ├── components/             # controls.py, dialogs.py, positioning.py, file_dialogs.py, native_file_dialog.py, hotkey_capture.py
│   │   └── views/                  # shortcut_card, history_page, settings_view, legal_view,
│   │                               # shortcut_dialog, progress_dialog
│   ├── core/                       # Fachadas delgadas de compatibilidad retroactiva
│   └── utils/                      # Logging rotativo (%APPDATA%)
└── tests/
    ├── test_file_ops.py
    ├── test_explorer_bridge.py
    ├── test_sync_engine.py
    └── test_high_speed_io.py       # Pruebas I/O, conflictos, bloqueos en uso, bandeja, popups, AST y GUI
```

Para la referencia arquitectónica completa (diagramas, reglas de dependencias, flujo de hilos y guía de extensión), consulta **[ARCHITECTURE.md](ARCHITECTURE.md)**, **[QUALITY_RULES.md](QUALITY_RULES.md)** y **[Quick.md](Quick.md)**.

---

## 1. Requisitos e instalación (desarrollo)

Requisitos: **Windows 10/11 (x64)** y **Python 3.11+**.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
# Opcional: herramientas de calidad (Ruff, Mypy, Pytest)
pip install -e ".[dev]"
```

---

## 2. Ejecutar en desarrollo

```powershell
python -m src.main
# O iniciar directamente en la bandeja del sistema:
python -m src.main --tray
```

La configuración y los registros rotativos se guardan localmente en:

```text
%APPDATA%\QuickMoveShortcuts\shortcuts_config.json
%APPDATA%\QuickMoveShortcuts\logs\app.log
```

---

## 3. Pruebas y verificación de calidad

```powershell
# Compilación de sintaxis
python -m compileall -q src tests

# Suite completa de pruebas unitarias, bloqueos en uso, GUI y motor I/O
python -m unittest discover -s tests -v

# Linting, formato y chequeo estático (con .[dev])
ruff check src tests
ruff format --check src tests
mypy src
```

---

## 4. Compilar el ejecutable autónomo (`.exe`)

```powershell
.\build_exe.bat
```

Genera:
* `dist\QuickShortcut.exe` (con ícono y metadatos PE `v1.2.0` de [version_info.txt](version_info.txt))
* `dist\SHA256SUMS.txt`

---

## 5. Instalador para Windows (Inno Setup 6+)

1. Revisa [LICENSE.txt](LICENSE.txt) (Licencia MIT), [version_info.txt](version_info.txt) e [installer/QuickShortcut.iss](installer/QuickShortcut.iss).
2. Genera el instalador Windows (`QuickShortcut-Setup-1.2.0.exe`):
   ```powershell
   iscc installer\QuickShortcut.iss
   ```
3. Publica una etiqueta `v1.2.0` para disparar la compilación y liberación automatizada en [.github/workflows/release.yml](.github/workflows/release.yml) o utiliza la plantilla de [WinGet](packaging/winget/QuickMoveShortcuts.manifest.yaml).
