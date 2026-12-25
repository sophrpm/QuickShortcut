# Política de Privacidad — QuickShortcut (`v1.2.0`)

**Versión aplicable:** `v1.2.0`  
**Fecha de vigencia:** 2026

**QuickShortcut** está diseñada bajo un principio estricto de **privacidad 100% local por defecto**.

## 1. Datos que NO recopilamos
* No recopilamos telemetría, analíticas, métricas de uso, direcciones IP ni identificadores de dispositivo.
* No registramos pulsaciones de teclado generales (utilizamos únicamente `RegisterHotKey` de Win32 para las combinaciones exactas configuradas por el usuario).
* No transmitimos nombres de archivos, rutas de carpetas, procesos bloqueantes ni programas ejecutados a ningún servidor externo.

## 2. Datos almacenados localmente en su equipo
Toda la información necesaria para operar la aplicación permanece exclusivamente en su equipo Windows bajo:

* `%APPDATA%\QuickMoveShortcuts\shortcuts_config.json` — Sus atajos y preferencias (tema, inicio con Windows, inicio en la bandeja del sistema, confirmaciones y opciones de Syncer).
* `%APPDATA%\QuickMoveShortcuts\logs\app.log` — Registro técnico local rotativo para diagnosticar incidencias (permisos de archivos, archivos en uso o conflictos de atajos).

Usted puede inspeccionar, respaldar, exportar o eliminar completamente esta carpeta en cualquier momento.

## 3. Permisos locales del sistema Windows
* **Explorador de Windows y Escritorio (COM `Shell.Application`):** Solo se consulta localmente cuando usted dispara un atajo de Mover/Copiar estando el Explorador en primer plano, sin tocar el portapapeles.
* **Everything (`SysListView32`) y exploradores de terceros:** Para Everything lee directamente la lista sin usar el portapapeles; para otros exploradores de archivos compatibles (si la opción universal está activa) realiza una lectura temporal de rutas (`CF_HDROP`) y restaura inmediatamente el contenido previo del portapapeles sin enviarlo fuera del equipo.
* **Windows Restart Manager (`rstrtmgr.dll`):** Solo se consulta localmente cuando una operación encuentra un archivo bloqueado/en uso para mostrarle qué programa lo tiene abierto y permitirle **Reintentar** o **Cancelar**.
* **Registro de Windows (`HKCU\Software\Microsoft\Windows\CurrentVersion\Run`) / Programador de Tareas:** Solo se escribe si usted activa manualmente la opción *Iniciar automáticamente con Windows*.

## 4. Contacto
Para consultas sobre privacidad o cumplimiento legal, escriba a: `[privacidad@tudominio.com]`.
