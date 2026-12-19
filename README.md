# QuickShortcut `v1.1.2`

Aplicación de escritorio **modular, ligera y ultrarrápida para Windows** construida con **PySide6 (Qt 6)** y APIs nativas **Win32** que automatiza flujos diarios mediante **atajos de teclado globales**: mover/copiar a **200–300+ MB/s**, crear carpetas, sincronizar discos con **Syncer**, lanzar programas y controlar ventanas y energía del sistema.

---

## Novedades en `v1.1.2`

* **Resolución comparativa avanzada de conflictos al copiar y mover (`src/features/copiar/conflicts.py` + `FileConflictDialog`):** Al copiar o mover elementos que ya existen en destino, QuickShortcut abre una ventana comparativa en español con vista previa/ícono, fecha relativa (`Más reciente` / `Más antiguo`) y tamaño (`Mismo tamaño` / `Más pequeño` / `Más grande`), 5 acciones rápidas coherentes para archivos y carpetas (**Sobrescribir**, **Sobrescribir todos**, **Omitir**, **Omitir todos**, **Conservar ambos**) y 6 reglas avanzadas en lote (**Sobrescribir todos los más antiguos**, **Reemplazar todos los más pequeños**, **Reemplazar si el tamaño es diferente**, **Renombrar todos los archivos copiados / elementos movidos**, **Renombrar todos los archivos de destino** y **Renombrar todos los destinos más antiguos**). Al sobrescribir una carpeta existente se reemplaza por completo mediante respaldo atómico con rollback (sin dejar archivos antiguos residuales), y al mover con reglas condicionales los archivos omitidos permanecen intactos en origen como en Windows File Explorer.
* **Documentación arquitectónica oficial ([ARCHITECTURE.md](ARCHITECTURE.md)):** Guía completa del árbol modular, reglas de dependencias DAG, flujo de hilos, motor I/O y checklist de verificación para desarrolladores y agentes IA.
* **Versión unificada en toda la interfaz Qt:** Barra lateral, títulos de ventana (`MainWindow` y `SyncerWindow`), bandeja del sistema, textos legales y metadatos PE sincronizados dinámicamente desde `src.__version__`.
* **Arquitectura modular por carpetas de función (Vertical Slices):** Paquetes independientes bajo `src/features/` (`mover`, `copiar`, `carpetas`, `programas`, `sistema`, `syncer` y `syncer/ui`), con infraestructura compartida en `src/shared/` (`io_engine`, `win32_explorer`, `hotkeys`), composición central en `src/app/` y diseño UI modular en `src/ui/{theme,components,views}`.
* **Motor I/O nativo de alta velocidad (200–300+ MB/s hasta saturación NVMe/SSD):** Nuevo motor unificado en `src/shared/io_engine/` compartido por los atajos de **Mover / Copiar** y **Syncer**:
  * **Pipeline de doble búfer sin caché (`FILE_FLAG_NO_BUFFERING | FILE_FLAG_SEQUENTIAL_SCAN`)** para archivos `>= 4 MB`: dos búferes de **8 MB** alineados a página de 4 KB con `VirtualAlloc` (hilo lector + hilo escritor simultáneos), preasignación contigua NTFS (`SetFileInformationByHandle` con `FileAllocationInfo`), truncado exacto (`FileEndOfFileInfo`) y preservación exacta de fechas (`SetFileTime`).
  * **Cero cuello de botella del GIL en progreso:** Reporta avance por bloques de 8 MB (~38 llamadas/s a 300 MB/s frente a ~5,000/s con callbacks de 64 KB) y usa `kernel32.CopyFileW` sin callbacks para archivos `< 4 MB`.
  * **Planificador adaptativo por niveles (`transfer_scheduler.py`):** Separa lotes paralelos de archivos pequeños (bloques de 32 elementos por cursor) de flujos secuenciales controlados (`<= 2` flujos grandes simultáneos) para evitar contención/thrashing de disco.
  * **Movimiento O(1) instantáneo** en el mismo volumen y respaldo automático a `CopyFileExW(COPY_FILE_NO_BUFFERING)` / streaming 8 MB en volúmenes virtuales o de red.
* **Reglas de calidad y optimización de servicios:** Configuración completa de **Ruff**, **Mypy** y **Pytest** en [pyproject.toml](pyproject.toml), estilos unificados en [.editorconfig](.editorconfig) y guía normativa en [QUALITY_RULES.md](QUALITY_RULES.md).

---

## Funcionalidades principales

* **Mover y Copiar desde cualquier explorador (Windows Explorer, Everything, Files, Total Commander, Directory Opus y 45+ gestores):**
  * Explorador de Windows / Escritorio vía COM `Shell.Application` (sin usar portapapeles).
  * **Everything** mediante lectura directa de `SysListView32` entre procesos (sin portapapeles).
  * Cualquier explorador de terceros vía captura segura `CF_HDROP` restaurando el portapapeles original.
  * **Resolución comparativa de conflictos al copiar y mover (`FileConflictDialog`):** compara origen y destino con vista previa, fechas y tamaños, ofreciendo **Sobrescribir / Sobrescribir todos / Omitir / Omitir todos / Conservar ambos** y 6 reglas de lote (más antiguos, más pequeños, tamaño diferente, renombrar entrantes, renombrar destino o renombrar destinos más antiguos), reemplazo completo de carpetas con rollback ante cancelación/error, preservación de archivos omitidos en origen al mover, verificación previa de espacio libre y **Deshacer último movimiento**.
* **Soporte para exploradores elevados (Administrador / UIPI):** Detecta automáticamente discrepancias de elevación (p. ej. Everything con `run_as_admin=1`), ofrece reiniciar elevado y, con *Siempre Admin* + *Inicio automático*, crea una tarea programada de Windows sin aviso UAC.
* **Crear carpetas con un atajo (`src/features/carpetas`):** Crea directorios simples o subcarpetas anidadas en ruta fija o seleccionando ubicación al momento, con validación estricta de nombres Windows.
* **Syncer — Sincronización ultrarrápida de carpetas (`src/features/syncer`):**
  * Escaneo nativo Win32 (`FindFirstFileExW` con `FindExInfoBasic` y `FIND_FIRST_EX_LARGE_FETCH`).
  * Tabla virtualizada (`QTableView` + `QAbstractTableModel`) con caché LRU diferida de íconos para >100,000 archivos.
  * Modos **Espejo**, **Actualizar/Copiar**, **Bidireccional** (con base de datos de estado para propagar borrados y detectar conflictos), **Personalizado** y **Mover**.
  * Filtros estilo FreeFileSync (`\carpeta\`, `*:`, `|`, tamaño, antigüedad), macros y etiquetas de volumen (`%Date%`, `[Backup]\...`), versionado o Papelera de reciclaje y monitoreo en tiempo real (`ReadDirectoryChangesW`).
* **Lanzador de programas (`src/features/programas`):** Ejecuta `.exe`, `.lnk`, `.url` o scripts con argumentos opcionales y prueba rápida desde la tarjeta.
* **Control de ventanas y energía (`src/features/sistema`):** Cerrar ventana activa (`WM_CLOSE` protegiendo escritorio y barra de tareas), **Reiniciar**, **Apagar**, **Suspender** y **Bloquear sesión**.
* **Interfaz moderna Qt 6 en paleta azul:** Barra lateral animada colapsable, switches deslizantes, buscador en vivo, filtros rápidos, íconos vectoriales HiDPI, temas **Sistema / Claro / Oscuro** sincronizados con la barra de título de Windows, perfiles `.json` exportables y panel legal integrado.

---

## Arquitectura del proyecto (`v1.1.2`)

```text
quick_move_app/
├── ARCHITECTURE.md                 # Fuente única de verdad arquitectónica (v1.1.2)
├── pyproject.toml                  # Metadatos v1.1.2 + reglas Ruff, Mypy y Pytest
├── QUALITY_RULES.md                # Estándares de arquitectura, calidad y rendimiento I/O
├── .editorconfig                   # Convenciones de formato del editor
├── README.md                       # Documentación principal (v1.1.2)
├── Quick.md                        # Referencia técnica extendida
├── src/
│   ├── __init__.py                 # __version__ = "1.1.2"
│   ├── main.py                     # Punto de entrada ligero (Qt + instancia única)
│   ├── app/                        # Composición y orquestación de aplicación
│   │   ├── application.py          # QuickMoveApplication
│   │   ├── action_dispatcher.py    # Delegación de atajos hacia features/*
│   │   ├── signal_bridge.py        # Puente thread-safe de señales Qt
│   │   └── instance_guard.py       # Mutex de instancia única y AppUserModelID
│   ├── config/                     # Modelos de dominio y almacenamiento JSON atómico
│   │   ├── models.py
│   │   └── storage.py
│   ├── features/                   # Carpetas dedicadas por funcionalidad (Vertical Slices)
│   │   ├── mover/                  # service.py (move + undo), worker.py (O(1) + replace + cross-drive)
│   │   ├── copiar/                 # conflicts.py, models.py, planner.py, worker.py, service.py, ui/
│   │   ├── carpetas/               # validator.py, service.py
│   │   ├── programas/              # launcher.py
│   │   ├── sistema/                # models.py, power.py, windows.py, startup.py, elevation.py, service.py
│   │   └── syncer/                 # models.py, filters.py, state_db.py, storage.py, comparator.py,
│   │       └── ui/                 # deletion.py, executor.py, watcher.py + GUI (window, table_model,
│   │                               # widgets, options_dialog, manual_html)
│   ├── shared/                     # Servicios transversales Win32 y motor I/O
│   │   ├── io_engine/              # win32_api, unbuffered_copy (200-300+ MB/s), transfer_scheduler,
│   │   │                           # fast_scanner, progress, formatting
│   │   ├── win32_explorer/         # structs, win32_bindings, window_classifier, listview_reader,
│   │   │                           # clipboard_capture, bridge
│   │   ├── hotkeys/                # parser.py, manager.py
│   │   └── results.py              # Contratos compartidos de resultados
│   ├── ui/                         # Shell principal Qt 6 y sistema de diseño
│   │   ├── main_window.py
│   │   ├── tray_icon.py
│   │   ├── theme/                  # palette.py, stylesheet.py, icons.py
│   │   ├── components/             # controls.py, dialogs.py, hotkey_capture.py
│   │   └── views/                  # shortcut_card, history_page, settings_view, legal_view,
│   │                               # shortcut_dialog, progress_dialog
│   ├── core/                       # Fachadas delgadas de compatibilidad retroactiva
│   └── utils/                      # Logging rotativo (%APPDATA%)
└── tests/
    ├── test_file_ops.py
    ├── test_explorer_bridge.py
    ├── test_sync_engine.py
    └── test_high_speed_io.py       # Pruebas del motor I/O sin búfer y paquetes modulares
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

# Suite completa de pruebas unitarias y motor I/O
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
* `dist\QuickShortcut.exe` (con ícono y metadatos PE `v1.1.2` de [version_info.txt](version_info.txt))
* `dist\SHA256SUMS.txt`

---

## 5. Instalador para Windows (Inno Setup 6+)

1. Revisa [LICENSE.txt](LICENSE.txt) (Licencia MIT), [version_info.txt](version_info.txt) e [installer/QuickShortcut.iss](installer/QuickShortcut.iss).
2. Genera el instalador Windows (`QuickShortcut-Setup-1.1.2.exe`):
   ```powershell
   iscc installer\QuickShortcut.iss
   ```
3. Publica una etiqueta `v1.1.2` para disparar la compilación y liberación automatizada en [.github/workflows/release.yml](.github/workflows/release.yml) o utiliza la plantilla de [WinGet](packaging/winget/QuickMoveShortcuts.manifest.yaml).
