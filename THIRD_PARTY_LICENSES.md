# Licencias de Terceros y Permisos Legales (Third-Party Notices) — QuickShortcut (`v1.2.0`)

**QuickShortcut (`v1.2.0`)** incorpora o interactúa con las siguientes bibliotecas de código abierto:

| Componente | Versión | Licencia | Proyecto |
| :--- | :--- | :--- | :--- |
| Python Runtime (`CPython`) | 3.11+ | PSF License Agreement v2 | https://www.python.org/ |
| `PySide6` (Qt 6 for Python) | 6.12.1 | GNU LGPL v3.0 | https://doc.qt.io/qtforpython-6/ |
| `pywin32` | 312 | PSF License | https://github.com/mhammond/pywin32 |
| `PyInstaller` (herramienta de compilación) | 6.22.3 | GPLv2 con excepción de bootloader | https://pyinstaller.org/ |

---

## Nota de cumplimiento comercial para `PySide6` / Qt 6 (LGPL-3.0)

`PySide6` (y las bibliotecas dinámicas Qt 6 `QtCore`, `QtGui`, `QtWidgets`) se distribuyen bajo **GNU Lesser General Public License v3.0 (LGPL-3.0)**. Al vender o distribuir comercialmente la aplicación:

1. **Conservar este archivo** (`THIRD_PARTY_LICENSES.md`) y el aviso de copyright de The Qt Company junto al instalador/ejecutable.
2. **Cumplimiento con la Sección 4 de LGPL-3.0 (vinculación dinámica / reemplazo de biblioteca):**
   * Para distribuciones comerciales a gran escala sin licencia comercial de Qt, se recomienda compilar el instalador con modo `--onedir` (dentro de Inno Setup) para que las DLLs de Qt 6 (`Qt6Core.dll`, `Qt6Gui.dll`, `Qt6Widgets.dll`) permanezcan dinámicamente reemplazables por el usuario, o bien adquirir una licencia comercial de Qt.
3. **PyInstaller Bootloader Exception:** El bootloader de PyInstaller permite distribuir aplicaciones comerciales de código cerrado sin obligar a licenciar la app bajo GPL.
4. **Texto completo LGPL-3.0:** https://www.gnu.org/licenses/lgpl-3.0.txt
