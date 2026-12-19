# Reglas de Calidad, Arquitectura y Optimización de Servicios — QuickShortcut (v1.1.2)

Este documento establece los estándares obligatorios de arquitectura, calidad de código y rendimiento para mantener **QuickShortcut** limpio, escalable, mantenible y capaz de sostener transferencias de **200–300+ MB/s**.

---

## 1. Arquitectura Modular por Carpetas de Función (Vertical Slices)

Cada funcionalidad principal del producto **debe vivir en su propia carpeta** bajo `src/features/` con módulos pequeños y de responsabilidad única:

| Función | Paquete | Responsabilidad |
|---|---|---|
| **Mover** | `src/features/mover/` | Renombrado/reemplazo instantáneo O(1) en el mismo volumen, movimiento ultrarrápido entre discos, resolución interactiva de conflictos (preservando archivos omitidos en origen) y deshacer lote (`undo_move_batch`). |
| **Copiar** | `src/features/copiar/` | Modelos de transferencia, planificación, validación de espacio libre, resolución comparativa de conflictos (`FileConflictDialog` con **Sobrescribir** / reemplazo completo de carpetas con rollback) y trabajador paralelo por niveles. |
| **Carpetas** | `src/features/carpetas/` | Validación estricta de nombres Windows (reservados, caracteres ilegales, rutas anidadas) y creación segura de directorios. |
| **Programas** | `src/features/programas/` | Lanzamiento desacoplado de ejecutables (`.exe`), accesos directos (`.lnk`/`.url`) y scripts sin bloquear la interfaz. |
| **Sistema** | `src/features/sistema/` | Control de ventanas (`WM_CLOSE` con clases protegidas), energía (apagar/reiniciar/suspender/bloquear), inicio automático y elevación UAC. |
| **Syncer** | `src/features/syncer/` | Comparación concurrente, filtros sintaxis FreeFileSync, base de datos bidireccional, versionado/Papelera, monitor `ReadDirectoryChangesW` y GUI virtualizada en `src/features/syncer/ui/`. |

### Infraestructura Compartida (`src/shared/`) y Orquestación (`src/app/`)
- **`src/shared/io_engine/`**: Motor unificado de E/S nativa Win32 (200–300+ MB/s), escaneo `FindFirstFileExW`, progreso suavizado y planificador por niveles.
- **`src/shared/win32_explorer/`**: Puente universal para leer selección activa (COM `Shell.Application`, `SysListView32` de Everything, portapapeles `CF_HDROP` seguro).
- **`src/shared/hotkeys/`**: Parser/normalizador de combinaciones y hilo nativo `RegisterHotKey` (`GetMessageW`, 0% CPU en reposo).
- **`src/app/`**: Raíz de composición (`QuickMoveApplication`), puente de señales Qt (`UiSignalBridge`), despachador de acciones (`ActionDispatcher`) y guardia de instancia única.
- **`src/ui/`**: Sistema de diseño azul (`ui/theme/`), controles reutilizables (`ui/components/`), vistas/diálogos (`ui/views/`) y ventana principal (`main_window.py`).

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

## 3. Estándares de Optimización para Servicios y Motor I/O (200–300+ MB/s)

Todo servicio de copia, movimiento o sincronización debe seguir estas reglas de rendimiento:

1. **Enlace Win32 único al cargar el módulo (`ctypes.WinDLL`)**:
   - Enlazar `kernel32`, `user32`, `advapi32` con `argtypes`/`restype` **una sola vez** en `win32_api.py`. Nunca resolver DLLs dentro de bucles por archivo.
   - Usar siempre `ctypes.WinDLL` (libera el GIL automáticamente durante la llamada C/Win32), jamás `PyDLL`.
2. **Estrategia híbrida por tamaño de archivo (sin saturar el disco ni el GIL)**:
   - **Archivos pequeños (`< 4 MB`)**: `kernel32.CopyFileW` sin callback Python (cero adquisiciones del GIL durante la copia) ejecutados en lotes paralelizados (`SMALL_WORKER_CHUNK_SIZE = 32` archivos por bloqueo de cursor, evitando crear miles de `Future`).
   - **Archivos grandes (`>= 4 MB`)**: Canal de **doble búfer sin caché del sistema** (`FILE_FLAG_NO_BUFFERING | FILE_FLAG_SEQUENTIAL_SCAN`) con:
     - Dos búferes de **8 MB** alineados a página de memoria mediante `VirtualAlloc` (alineación garantizada de 4 KB para sectores físicos 512e/4Kn).
     - Hilo lector + hilo escritor concurrentes en pipeline.
     - Preasignación contigua de clústeres NTFS con `SetFileInformationByHandle(FileAllocationInfo)` para evitar fragmentación MFT.
     - Truncado exacto al tamaño real con `FileEndOfFileInfo` y preservación exacta de timestamps (`SetFileTime`).
     - Emisión de progreso **1 vez por bloque de 8 MB** (~38 llamadas/s a 300 MB/s en lugar de ~5,000 llamadas/s con callbacks de 64 KB).
     - Concurrencia controlada (`<= 2` flujos grandes simultáneos) para evitar contención/thrashing en el controlador de disco.
   - **Respaldo transparente**: Si un volumen virtual, cifrado o de red rechaza `FILE_FLAG_NO_BUFFERING`, degrada automáticamente a `CopyFileExW(COPY_FILE_NO_BUFFERING)` -> `CopyFileExW(0)` (con callback estrangulado cada 2 MB) -> streaming Python de 8 MB con `readinto`/`memoryview`.
3. **Movimientos O(1) en el mismo volumen**:
   - Detectar mismo dispositivo antes de escanear subárboles y ejecutar renombrado/reemplazo atómico MFT (`MoveFileExW` / `shutil.move` con staging seguro al reemplazar carpetas y `pre_renames` con rollback), evitando lecturas/escrituras innecesarias. La limpieza de atributos bloqueantes (`READONLY|HIDDEN|SYSTEM`) solo se ejecuta en el fallback de `ERROR_ACCESS_DENIED` (cero penalización en ruta normal).
4. **Escaneo nativo sin `stat()` extra**:
   - Usar `iter_dir_fast()` (`FindFirstFileExW` con `FindExInfoBasic` y `FIND_FIRST_EX_LARGE_FETCH`) y prefijo `\\?\` para rutas largas (`>= 240` caracteres).
5. **Precreación de directorios en una sola pasada**:
   - Crear todas las carpetas destino únicas una vez antes de lanzar hilos de transferencia para evitar miles de llamadas redundantes a `mkdir`.
6. **UI fluida y cero bloqueo del hilo gráfico**:
   - Ningún servicio de E/S, COM o `subprocess` se ejecuta en el hilo Qt; toda actualización hacia la GUI cruza señales `QueuedConnection` con estrangulamiento (`>= 60–80 ms`).
   - Tablas masivas (`Syncer`) deben permanecer virtualizadas (`QAbstractTableModel`) con caché LRU diferida de íconos.

---

## 4. Comandos de Verificación de Calidad

Antes de publicar o fusionar cambios:

```powershell
# 1. Compilación de sintaxis de todos los módulos
python -m compileall -q src tests

# 2. Suite completa de pruebas unitarias y rendimiento I/O
python -m unittest discover -s tests -v

# 3. (Opcional con dependencias dev instaladas: pip install -e .[dev])
ruff check src tests
ruff format --check src tests
mypy src
```
