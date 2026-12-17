# QuickShortcut (v1.0.0)

Aplicación de escritorio ligera y moderna para Windows que permite automatizar tareas cotidianas mediante **atajos de teclado globales**:

* **Cualquier explorador de archivos (Windows Explorer, Everything, Files, Total Commander, Directory Opus, etc.):** Mover o copiar archivos y carpetas seleccionados en el Explorador de Windows/Escritorio vía COM `Shell.Application` (sin portapapeles), en **Everything** mediante lectura directa de `SysListView32` (sin portapapeles) y en cualquier otro explorador de archivos de terceros mediante captura `CF_HDROP` restaurando automáticamente el portapapeles, con soporte para **Deshacer último movimiento**.
* **Exploradores ejecutados como Administrador (p. ej. Everything con `run_as_admin=1`):** Windows (UIPI) impide que una app normal lea la selección o envíe `Ctrl+C` a una ventana elevada. QuickShortcut lo detecta y ofrece reiniciarse como Administrador; el interruptor *Siempre Admin* (panel izquierdo) lo recuerda y, con el inicio automático activo, registra una tarea programada para arrancar elevado sin aviso de UAC.
* **Crear carpetas con un atajo:** Crea directorios (incluyendo subcarpetas anidadas) eligiendo ubicación en el Explorador de Windows o en una ruta fija, con ruta inicial opcional en las preferencias del atajo.
* **Lanzador de programas:** Abrir ejecutables (`.exe`), accesos directos (`.lnk`) o scripts con argumentos opcionales y botón de prueba rápida desde el panel.
* **Control de ventanas y energía de Windows:** Cerrar la ventana activa (`WM_CLOSE`, protegiendo escritorio y barra de tareas), **Reiniciar**, **Apagar**, **Suspender** y **Bloquear sesión**.
* **Interfaz moderna en PySide6 (Qt 6) con paleta 100% azul:** Navegación lateral animada (colapsable a barra compacta de íconos), branding limpio `QS`, transiciones fluidas, switches deslizantes con `QPropertyAnimation`, tarjetas alineadas en cuadrícula con elipsis y tooltip automático, buscador en vivo, filtros rápidos clicables, íconos vectoriales HiDPI (`QPainter`) y temas **Sistema / Claro / Oscuro** sincronizados con la barra de título de Windows.
* **Productividad y seguridad:** Activar/desactivar atajos individuales sin eliminarlos, ventana de confirmación global y por atajo, historial de actividad reciente, abrir carpeta destino con un clic, exportar/importar perfiles `.json` e inicio automático con Windows (`Run on Startup`).
* **Cumplimiento comercial:** Panel integrado con Términos y Condiciones (EULA), Permisos Legales / Licencias de Terceros y Advertencias de Seguridad.

Para el detalle completo de arquitectura, funciones, flujos y mantenimiento, consulta **[Quick.md](Quick.md)**.

---

## 1. Requisitos e instalación (desarrollo)

Requisitos: **Windows 10/11** y **Python 3.11+**.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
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

## 3. Ejecutar pruebas unitarias

```powershell
python -m unittest discover -s tests -v
```

---

## 4. Compilar el ejecutable autónomo (`.exe`)

```powershell
.\build_exe.bat
```

Genera:
* `dist\QuickShortcut.exe` (con ícono y metadatos PE de `version_info.txt`)
* `dist\SHA256SUMS.txt`

---

## 5. Instalador para Windows (Inno Setup 6+)

1. Revisa [LICENSE.txt](LICENSE.txt) (Licencia MIT), [version_info.txt](version_info.txt) e [installer/QuickShortcut.iss](installer/QuickShortcut.iss).
2. Genera el instalador Windows (en español por defecto, instala en `Program Files\QuickShortcut` y borra todo rastro al desinstalar):
   ```powershell
   iscc installer\QuickShortcut.iss
   ```
4. Sube una etiqueta `v2.0.0` para disparar la publicación automatizada en [.github/workflows/release.yml](.github/workflows/release.yml) o utiliza la plantilla de [WinGet](packaging/winget/QuickMoveShortcuts.manifest.yaml).
