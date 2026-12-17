# Política de Privacidad — QuickShortcuts

**Fecha de vigencia:** 2026

QuickShortcuts está diseñada bajo un principio estricto de **privacidad local por defecto**.

## 1. Datos que NO recopilamos
* No recopilamos telemetría, métricas de uso, direcciones IP ni identificadores de dispositivo.
* No registramos pulsaciones de teclado generales (utilizamos únicamente `RegisterHotKey` de Win32 para las combinaciones exactas configuradas por el usuario).
* No leemos ni modificamos el portapapeles de Windows.
* No transmitimos nombres de archivos, rutas de carpetas ni programas ejecutados a ningún servidor externo.

## 2. Datos almacenados localmente en su equipo
Toda la información necesaria para operar la aplicación permanece exclusivamente en su equipo Windows bajo:

* `%APPDATA%\QuickMoveShortcuts\shortcuts_config.json` — Sus atajos y preferencias de tema, confirmación e inicio automático.
* `%APPDATA%\QuickMoveShortcuts\logs\app.log` — Registro técnico local rotativo para diagnosticar errores (por ejemplo, permisos de archivos o conflictos de atajos).

Usted puede inspeccionar, respaldar o eliminar completamente esta carpeta en cualquier momento.

## 3. Permisos del sistema Windows
* **Explorador de Windows (COM `Shell.Application`):** Solo se consulta cuando usted dispara un atajo de Mover/Copiar estando el Explorador de Windows en primer plano.
* **Registro de Windows (`HKCU\Software\Microsoft\Windows\CurrentVersion\Run`):** Solo se escribe si usted activa manualmente la opción *Iniciar con Windows*.

## 4. Contacto
Para consultas sobre privacidad o cumplimiento legal, escriba a: `[privacidad@tudominio.com]`.
