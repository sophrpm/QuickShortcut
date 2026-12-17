# Advertencias de Seguridad, Limitaciones y Descargo de Responsabilidad

Antes de utilizar o distribuir comercialmente **QuickShortcuts**, considere los siguientes avisos técnicos y legales:

## 1. Comandos de energía y cierre de ventanas
* **Apagar PC, Reiniciar PC y Suspender PC** ejecutan instrucciones directas de Windows (`shutdown` / `SetSuspendState`). Cualquier trabajo sin guardar en otras aplicaciones podría perderse.
* **Cerrar ventana activa** envía el mensaje `WM_CLOSE` a la ventana en primer plano. Aunque la aplicación protege el escritorio (`Progman`, `WorkerW`) y la barra de tareas (`Shell_TrayWnd`), ciertos programas pueden cerrarse de inmediato sin guardar.
* **Mitigación incluida:** La opción **Confirmar siempre comandos de energía** viene activada por defecto y puede habilitar una ventana de confirmación individual o global en cualquier momento.

## 2. Ejecución de programas externos
* Los atajos de tipo **Ejecutar app** inician el ejecutable o script configurado con los privilegios de la sesión actual de Windows. Nunca configure archivos de origen desconocido o no verificado.

## 3. Operaciones de archivos y unidades externas
* QuickShortcuts **nunca sobrescribe** archivos existentes (renombra automáticamente a `archivo (1).ext`) y comprueba el espacio libre antes de copiar o mover entre unidades.
* Aun así, no desconecte discos USB ni unidades de red mientras haya una transferencia en progreso.

## 4. Aislamiento de privilegios en Windows (UIPI)
* Por diseño de seguridad de Windows, si otra ventana se ejecuta como **Administrador** y QuickShortcuts corre como usuario estándar, Windows bloqueará el envío de `WM_CLOSE` hacia esa ventana elevada.

## 5. Firma digital y Windows Defender SmartScreen (vendedores / distribuidores)
* Todo archivo `.exe` o instalador sin certificado de firma digital puede mostrar una advertencia de **Windows Defender SmartScreen** (*"Windows protegió su PC"*).
* Antes de publicar comercialmente en servicios como Gumroad, LemonSqueezy, Paddle, GitHub Releases o WinGet, firme tanto `dist\QuickMoveShortcuts.exe` como el instalador generado por Inno Setup con un certificado **Code Signing** válido mediante `signtool.exe`.
