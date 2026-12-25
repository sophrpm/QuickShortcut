"""Legal notices, MIT license terms, permissions, and safety warnings."""

from __future__ import annotations

from src import __version__

TERMS_AND_CONDITIONS_TEXT = f"""\
TÉRMINOS DE USO Y LICENCIA MIT
QuickShortcut v{__version__} para Windows
Copyright (c) 2026 QuickShortcut

1. LICENCIA DE SOFTWARE LIBRE (MIT)
QuickShortcut se distribuye bajo la Licencia MIT (texto completo incluido en LICENSE.txt). Se concede permiso gratuito a cualquier persona que obtenga una copia de este software y su documentación para usarlo, copiarlo, modificarlo, fusionarlo, publicarlo y distribuirlo, sujeto a conservar el aviso de copyright y el texto de la licencia MIT.

2. RESPONSABILIDAD DEL USUARIO
El Software ejecuta operaciones locales del sistema solicitadas explícitamente por el usuario mediante atajos de teclado (movimiento/copia de archivos, creación de directorios, ejecución de programas, cierre de ventanas y comandos de energía como apagar, reiniciar, suspender o bloquear). Usted es el único responsable de:
• Verificar las rutas de destino y programas configurados en cada atajo.
• Mantener copias de seguridad periódicas de sus archivos importantes.
• Habilitar la ventana de confirmación en atajos sensibles o destructivos.

3. EXCLUSIÓN DE GARANTÍAS ("TAL CUAL")
EL SOFTWARE SE PROPORCIONA "TAL CUAL" ("AS IS"), SIN GARANTÍA DE NINGÚN TIPO, EXPRESA O IMPLÍCITA, INCLUYENDO PERO NO LIMITADO A GARANTÍAS DE COMERCIABILIDAD, IDONEIDAD PARA UN PROPÓSITO PARTICULAR Y NO INFRACCIÓN.

4. LIMITACIÓN DE RESPONSABILIDAD
EN NINGÚN CASO LOS AUTORES O TITULARES DEL COPYRIGHT SERÁN RESPONSABLES POR NINGUNA RECLAMACIÓN, DAÑO U OTRA RESPONSABILIDAD DERIVADA DEL USO O IMPOSIBILIDAD DE USO DEL SOFTWARE, INCLUYENDO PÉRDIDA DE DATOS O DE TRABAJO NO GUARDADO.
"""

LEGAL_PERMISSIONS_TEXT = """\
PERMISOS LEGALES, PRIVACIDAD Y LICENCIAS DE TERCEROS

1. PRIVACIDAD Y PROCESAMIENTO 100% LOCAL
• QuickShortcut funciona completamente de forma local en su equipo Windows.
• NO recopila telemetría, analíticas, nombres de archivos, rutas ni pulsaciones de teclado.
• NO se conecta a servidores remotos. En el Explorador de Windows y Everything lee la selección directamente sin usar el portapapeles; en otros exploradores de terceros usa una lectura temporal de rutas (`CF_HDROP`) restaurando de inmediato el contenido previo del portapapeles.
• Toda la configuración y registros locales se guardan únicamente en:
  %APPDATA%\\QuickShortcut\\

2. PERMISOS DEL SISTEMA UTILIZADOS
• API Win32 RegisterHotKey: Escucha únicamente las combinaciones exactas que usted registra (sin keylogger ni hooks globales de teclado).
• Puente de exploradores de archivos: Usa COM Shell.Application para el Explorador de Windows y Escritorio, lectura directa de lista Win32 para Everything y captura temporal restaurada del portapapeles (`CF_HDROP`) para otros exploradores (Files, Total Commander, Directory Opus, etc.) únicamente cuando usted dispara un atajo de archivos.
• Windows Restart Manager (`rstrtmgr.dll`): Se consulta localmente solo cuando un archivo está bloqueado/en uso durante una transferencia para indicarle qué programa lo mantiene abierto y ofrecerle Reintentar o Cancelar.
• Inicio con Windows: Solo se registra en HKCU\\...\\Run o en el Programador de Tareas si usted activa explícitamente "Iniciar con Windows".
• Comandos de sesión/energía de Windows: Solo se invocan cuando usted activa un atajo configurado para bloquear, suspender, reiniciar o apagar.

3. LICENCIAS DE COMPONENTES DE TERCEROS
Este software incorpora o interactúa con las siguientes bibliotecas de código abierto (los textos completos se incluyen en THIRD_PARTY_LICENSES.md junto a la distribución):

• Python Runtime — Python Software Foundation License v2 (PSF-2.0)
• pywin32 — Python Software Foundation License (PSF)
• PySide6 / Qt for Python (Qt 6) — GNU Lesser General Public License v3.0 (LGPL-3.0)
"""

SAFETY_WARNINGS_TEXT = """\
ADVERTENCIAS DE SEGURIDAD

⚠ 1. COMANDOS DE ENERGÍA Y CIERRE DE VENTANAS
• Los atajos de Apagar PC, Reiniciar PC y Suspender PC ejecutan la orden de forma inmediata. Cualquier documento sin guardar podría perderse.
• El atajo "Cerrar ventana activa" envía WM_CLOSE a la ventana en primer plano. Algunas aplicaciones cerrarán inmediatamente sin preguntar si desea guardar.
• RECOMENDACIÓN: Mantenga activada la opción "Confirmar siempre comandos de energía" y active la confirmación individual en atajos críticos.

⚠ 2. EJECUCIÓN DE PROGRAMAS Y SCRIPTS EXTERNOS
• Configure únicamente ejecutables (.exe) o scripts de fuentes confiables. QuickShortcut inicia el programa con los mismos permisos de su sesión actual de Windows.

⚠ 3. ARCHIVOS, UNIDADES EXTRAÍBLES Y COLISIONES
• Al copiar o mover, si existen archivos o carpetas con el mismo nombre en destino, QuickShortcut abre una ventana comparativa para elegir entre Sobrescribir (reemplaza el archivo o la carpeta destino completa sin dejar contenido antiguo), Omitir, Conservar ambos o aplicar reglas en lote (más antiguos, más pequeños, tamaño diferente o renombrar entrantes/destino), verificando siempre el espacio libre antes de transferir entre discos. Evite desconectar discos USB o unidades de red durante una transferencia en curso.

⚠ 4. LÍMITES DE PRIVILEGIOS DE WINDOWS (UIPI / ADMINISTRADOR)
• Por seguridad de Windows (User Interface Privilege Isolation), si ejecuta una ventana con privilegios de Administrador (por ejemplo Everything con run_as_admin=1) mientras QuickShortcut corre como usuario estándar, Windows bloqueará la lectura de su selección. Activa el interruptor "Siempre Admin" en el panel izquierdo para solucionarlo.
"""
