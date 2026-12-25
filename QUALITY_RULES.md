# Reglas de Calidad, Arquitectura, Diseño Minimalista y Optimización — QuickShortcut (`v1.2.0`)

Este documento establece los estándares obligatorios de arquitectura, diseño de interfaz, calidad de código y rendimiento para mantener **QuickShortcut** limpio, nativo, escalable y capaz de sostener transferencias de **200–300+ MB/s**.

---

## 1. Arquitectura Modular por Carpetas de Función (Vertical Slices)

Cada funcionalidad principal del producto **debe vivir en su propia carpeta** bajo `src/features/` con módulos pequeños y de responsabilidad única:

| Función | Paquete | Responsabilidad |
|---|---|---|
| **Mover** | `src/features/mover/` | Renombrado/reemplazo instantáneo O(1) en el mismo volumen, movimiento ultrarrápido entre discos, resolución interactiva de conflictos, control de archivos en uso (`Reintentar`/`Cancelar`) y deshacer lote (`undo_move_batch`). |
| **Copiar** | `src/features/copiar/` | Modelos de transferencia, planificación, validación de espacio libre, resolución comparativa de conflictos (`FileConflictDialog`), control de bloqueos en uso (`FileInUseDialog`) y trabajador paralelo por niveles. |
| **Carpetas** | `src/features/carpetas/` | Validación estricta de nombres Windows (reservados, caracteres ilegales, rutas anidadas) y creación segura de directorios. |
| **Programas** | `src/features/programas/` | Lanzamiento desacoplado de ejecutables (`.exe`), accesos directos (`.lnk`/`.url`) y scripts sin bloquear la interfaz. |
| **Sistema** | `src/features/sistema/` | Control de ventanas (`WM_CLOSE` con clases protegidas), energía (apagar/reiniciar/suspender/bloquear), inicio automático y elevación UAC. |
| **Syncer** | `src/features/syncer/` | Comparación concurrente, filtros sintaxis FreeFileSync, base de datos bidireccional, versionado/Papelera, control de archivos en uso, monitor `ReadDirectoryChangesW` y GUI virtualizada en `src/features/syncer/ui/`. |

### Infraestructura Compartida (`src/shared/`) y Orquestación (`src/app/`)
- **`src/shared/io_engine/`**: Motor unificado de E/S nativa Win32 (200–300+ MB/s), detección de archivos en uso (`file_locks.py` con Windows Restart Manager `rstrtmgr.dll`), escaneo `FindFirstFileExW`, progreso suavizado y planificador por niveles.
- **`src/shared/win32_explorer/`**: Puente universal para leer selección activa (COM `Shell.Application`, `SysListView32` de Everything, portapapeles `CF_HDROP` seguro).
- **`src/shared/hotkeys/`**: Parser/normalizador de combinaciones y hilo nativo `RegisterHotKey` (`GetMessageW`, 0% CPU en reposo).
- **`src/app/`**: Raíz de composición (`QuickMoveApplication` con `start_in_tray`), puente de señales Qt (`UiSignalBridge`), despachador de acciones (`ActionDispatcher`) y guardia de instancia única.
- **`src/ui/`**: Sistema de diseño minimalista Windows 11 Fluent (`ui/theme/`), controles y diálogos centrados (`ui/components/`), vistas (`ui/views/`) y ventana principal (`main_window.py`).

---

## 2. Reglas de Dependencias (DAG Estricto — Cero Ciclos)

1. **Dirección de dependencias hacia adentro**:
   - `config/` y `shared/` **nunca** importan desde `features/`, `ui/` ni `app/`.
   - Los módulos de dominio y servicio dentro de `features/<nombre>/` **nunca** importan `PySide6` (la interfaz de una función vive en `features/<nombre>/ui/` o en `src/ui/views/`).
   - Ninguna función debe importar internos privados de otra función; toda colaboración cruza por `__init__.py` públicos o contratos en `src/shared/`.
2. **Importaciones absolutas obligatorias**: Prohibidas las importaciones relativas ascendentes (`from ..`), verificado con Ruff `TID252`.
3. **Anotaciones de tipo para evitar ciclos**: Usar `from __future__ import annotations` y bloques `if TYPE_CHECKING:` (Ruff `TC001`–`TC003`).
4. **Límite de tamaño y complejidad**:
   - Evitar archivos monolíticos ("god files"): dividir cualquier módulo nuevo antes de superar ~500 líneas.
   - Complejidad ciclomática máxima recomendada `<= 15` (`C901`), funciones pequeñas y claras.
   - Tipado estático completo en funciones públicas (`mypy` con `disallow_untyped_defs = true`).

---

## 3. Estándares de Interfaz Minimalista (Windows 11 Fluent — Sin *AI Vibes*)

Toda vista, tarjeta o diálogo nuevo debe cumplir estas reglas visuales y ergonómicas:

1. **Rampa neutra + 1 solo acento funcional**:
   - Usar las superficies neutras definidas en `src/ui/theme/palette.py` (Claro `#FAFAFB`/`#FFFFFF`, Oscuro `#1F1F23`/`#26262B`) reservando el acento azul únicamente para la acción primaria, estado activo y foco.
   - Prohibidos gradientes morados/neón, orbes con brillo radial, sombras coloreadas en tarjetas planas y glassmorphism decorativo.
2. **Tipografía, iconografía y cero emojis decorativos**:
   - Fuente nativa `"Segoe UI Variable Text", "Segoe UI", sans-serif` (y `Cascadia Mono`/`Consolas` solo para hotkeys, marcas de tiempo y código).
   - Máximo 2 pesos tipográficos (`400` Regular y `600` Semibold) con contraste mínimo `4.5:1`.
   - Prohibido usar emojis como iconos en botones, encabezados, listas o pestañas; usar exclusivamente `create_vector_icon()` o texto claro.
3. **Geometría diferenciada y contornos finos**:
   - Contenedores/tarjetas: radio `8px` con borde hairline de `1px` (`border`).
   - Controles estándar (botones, inputs, comboboxes, navegación): radio `6px`.
   - Etiquetas/badges compactos: radio `4–5px`.
4. **Popups centrados y selectores de archivos completos**:
   - Todo diálogo modal o ventana emergente **debe** instalar `install_center_on_show(...)` (de `src/ui/components/positioning.py`) para abrir en el centro exacto de la pantalla activa.
   - Usar siempre `show_info_message`, `show_warning_message` y `ask_question_message` en lugar de `QMessageBox.*` estáticos sin centrar.
   - Usar siempre `pick_directory_dialog` (de `src/ui/components/file_dialogs.py` + `native_file_dialog.py`), que abre el **diálogo nativo predeterminado de Windows 11 (`IFileOpenDialog` sin `FOS_PICKFOLDERS` y con `ClientGuid` dedicado)** con ancla Win32 en el monitor activo (evitando `WM_DPICHANGED` entre monitores) y centrado diferido (`WM_APP_CENTER_DIALOG`), muestra **tanto carpetas como todos los archivos (`*.*`)** y permite seleccionar una carpeta con un solo clic mediante `IFileOpenDialog::GetSelectedItems` en `WM_COMMAND/IDOK` (sin exigir abrirla), en lugar de `QFileDialog.getExistingDirectory`.

---

## 4. Estándares de Optimización para Servicios, Bloqueos y Motor I/O (200–300+ MB/s)

Todo servicio de copia, movimiento o sincronización debe seguir estas reglas de rendimiento y confiabilidad:

1. **Enlace Win32 único al cargar el módulo (`ctypes.WinDLL`)**:
   - Enlazar `kernel32`, `user32`, `advapi32` y `rstrtmgr` con `argtypes`/`restype` **una sola vez**. Nunca resolver DLLs dentro de bucles por archivo.
   - Usar siempre `ctypes.WinDLL` (libera el GIL automáticamente), jamás `PyDLL`.
2. **Estrategia híbrida por tamaño de archivo y respuesta instantánea de atajos**:
   - **Latencia mínima de atajos:** Ejecutar `Win32HotkeyLoop` con `THREAD_PRIORITY_ABOVE_NORMAL` y prototipos `ctypes` pre-enlazados; despachar acciones al pool persistente pre-calentado `ShortcutWorkerPool` con apartamento COM STA y proxy `Shell.Application` cacheados por hilo (eliminando `CoInitialize` + `Dispatch` por pulsación).
   - **Archivos pequeños (`< 4 MB`)**: `kernel32.CopyFileW` sin callback Python en lotes paralelos (`SMALL_WORKER_CHUNK_SIZE = 32`).
   - **Archivos grandes (`>= 4 MB`)**: Pipeline de doble búfer sin caché (`FILE_FLAG_NO_BUFFERING | FILE_FLAG_SEQUENTIAL_SCAN`) usando el pool reutilizable `_AlignedBufferPool` de bloques `VirtualAlloc` alineados a 4 KB (evita miles de *zero-page faults* por archivo), caché por unidad de alineación de sector, preasignación NTFS (`FileAllocationInfo`), truncado exacto (`FileEndOfFileInfo`), `SetFileTime` y `<= 2` flujos grandes simultáneos.
   - **Respaldo transparente Windows 11**: Degrada automáticamente a `CopyFile2(COPY_FILE_NO_BUFFERING | COPY_FILE_ENABLE_SPARSE_COPY)` -> `CopyFileExW(COPY_FILE_NO_BUFFERING)` -> `CopyFileExW(0)` -> streaming Python de 8 MB en volúmenes virtuales o de red.
3. **Control de archivos en uso (`src/shared/io_engine/file_locks.py`)**:
   - Los errores Win32 `ERROR_SHARING_VIOLATION` (32) y `ERROR_LOCK_VIOLATION` (33) deben mapearse a `FileInUseError` (sin caer en copias parciales fantasma al mover en el mismo volumen).
   - Toda operación de transferencia/eliminación interactiva debe ejecutarse con `run_with_lock_retry(...)` para avisar al usuario mediante `FileInUseDialog` (**Reintentar** / **Cancelar**).
4. **Movimientos O(1), escaneo nativo y UI fluida**:
   - Detectar mismo dispositivo antes de escanear subárboles; usar `iter_dir_fast()` (`FindFirstFileExW`) con prefijo `\\?\`; precrear carpetas en una pasada; despachar hacia la GUI solo con `QueuedConnection` estrangulada (`>= 60–80 ms`).

---

## 5. Comandos de Verificación de Calidad

Antes de publicar o fusionar cambios:

```powershell
# 1. Compilación de sintaxis de todos los módulos
python -m compileall -q src tests

# 2. Suite completa de pruebas unitarias, bloqueos en uso, AST, GUI y rendimiento I/O
python -m unittest discover -s tests -v

# 3. (Opcional con dependencias dev instaladas: pip install -e .[dev])
ruff check src tests
ruff format --check src tests
mypy src
```
