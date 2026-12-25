# Advertencias de Seguridad, Limitaciones y Descargo de Responsabilidad — QuickShortcut (`v1.2.0`)

Antes de utilizar o distribuir **QuickShortcut (`v1.2.0`)**, considere los siguientes avisos técnicos y legales:

## 1. Comandos de energía y cierre de ventanas
* **Apagar PC, Reiniciar PC y Suspender PC** ejecutan instrucciones directas de Windows (`shutdown` / `SetSuspendState`). Cualquier trabajo sin guardar en otras aplicaciones podría perderse.
* **Cerrar ventana activa** envía el mensaje `WM_CLOSE` a la ventana en primer plano. Aunque la aplicación protege el escritorio (`Progman`, `WorkerW`) y la barra de tareas (`Shell_TrayWnd`), ciertos programas pueden cerrarse de inmediato sin guardar.
* **Mitigación incluida:** La opción **Confirmar siempre comandos de energía** viene activada por defecto y puede habilitar una ventana de confirmación individual o global en cualquier momento.

## 2. Ejecución de programas externos
* Los atajos de tipo **Ejecutar app** inician el ejecutable o script configurado con los privilegios de la sesión actual de Windows. Nunca configure archivos de origen desconocido o no verificado.

## 3. Operaciones de archivos, conflictos, archivos en uso y unidades externas
* Cuando un archivo o carpeta ya existe en el destino, QuickShortcut abre una ventana comparativa para que el usuario elija explícitamente entre **Sobrescribir** (reemplaza el archivo o carpeta destino con respaldo atómico y rollback ante cancelación/error), **Omitir**, **Conservar ambos** o aplicar reglas en lote, comprobando previamente el espacio libre antes de transferir entre unidades.
* Cuando un archivo o carpeta se encuentra abierto o bloqueado por otro programa, QuickShortcut pausa la operación, notifica al usuario (indicando la aplicación que mantiene el archivo abierto cuando Windows Restart Manager la reporta) y ofrece los botones **Reintentar** y **Cancelar** para actuar de forma segura.
* Aun así, no desconecte discos USB ni unidades de red mientras haya una transferencia o sincronización en progreso.

## 4. Aislamiento de privilegios en Windows (UIPI)
* Por diseño de seguridad de Windows, si otra ventana (por ejemplo Everything con `run_as_admin=1`) se ejecuta como **Administrador** y QuickShortcut corre como usuario estándar, Windows bloqueará la lectura de su selección o el envío de `WM_CLOSE` hacia esa ventana elevada. Puede habilitar el modo **Siempre Admin** en el panel lateral si lo necesita.

## 5. Firma digital y Windows Defender SmartScreen (distribuidores)
* Todo archivo `.exe` o instalador sin certificado de firma digital puede mostrar una advertencia de **Windows Defender SmartScreen** (*"Windows protegió su PC"*).
* Antes de publicar comercialmente o distribuir masivamente, firme tanto `dist\QuickShortcut.exe` como el instalador generado por Inno Setup (`QuickShortcut-Setup-1.2.0.exe`) con un certificado **Code Signing** válido mediante `signtool.exe`.
