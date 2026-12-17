"""Built-in theme-aware Spanish user manual HTML for Syncer."""

from __future__ import annotations

def _build_manual_html(palette: dict[str, str]) -> str:
    """Build the explicit, theme-aware Spanish Syncer Manual displayed in Settings -> Manual."""
    fg = palette["fg"]
    muted = palette["muted"]
    accent = palette["accent"]
    surf_alt = palette["surface_alt"]
    border = palette["border"]
    return f"""
    <html>
    <head>
      <style>
        body {{
          color: {fg};
          font-family: 'Segoe UI', sans-serif;
          font-size: 9.5pt;
          line-height: 1.48;
        }}
        h2 {{
          color: {accent};
          font-size: 12.5pt;
          margin-top: 4px;
          margin-bottom: 6px;
        }}
        h3 {{
          color: {accent};
          font-size: 10.5pt;
          margin-top: 14px;
          margin-bottom: 4px;
        }}
        p {{ margin: 4px 0 8px 0; }}
        ul {{ margin: 4px 0 8px 18px; padding: 0; }}
        li {{ margin-bottom: 4px; }}
        code {{
          background-color: {surf_alt};
          border: 1px solid {border};
          border-radius: 4px;
          padding: 1px 5px;
          font-family: 'Consolas', monospace;
          font-size: 8.8pt;
        }}
        table {{
          width: 100%;
          border-collapse: collapse;
          margin: 8px 0;
          font-size: 8.8pt;
        }}
        th, td {{
          border: 1px solid {border};
          padding: 5px 8px;
          text-align: left;
        }}
        th {{
          background-color: {surf_alt};
          color: {accent};
        }}
        .callout {{
          background-color: {surf_alt};
          border-left: 3px solid {accent};
          padding: 8px 11px;
          margin: 8px 0;
          border-radius: 6px;
        }}
        .muted {{ color: {muted}; font-size: 8.8pt; }}
      </style>
    </head>
    <body>
      <h2>Manual de Syncer</h2>
      <p>
        <b>Syncer</b> es el motor de sincronización local y entre discos integrado en
        <b>QuickShortcut</b>. Está diseñado para comparar y sincronizar desde unas pocas
        carpetas hasta cientos de miles de archivos sin congelar la interfaz (escaneo nativo
        Win32 <code>FindFirstFileExW</code>, tabla virtualizada, caché LRU de iconos y copia
        atómica segura).
      </p>

      <h3>1. Flujo de trabajo en 3 pasos</h3>
      <ul>
        <li><b>Paso 1 — Elegir pares de carpetas:</b> Selecciona la <b>Ruta A (izquierda)</b>
            y la <b>Ruta B (derecha)</b>. Puedes arrastrar y soltar carpetas sobre las barras
            (incluso <b>2 carpetas a la vez</b>), agregar múltiples pares y combinar distintos discos
            o memorias USB.</li>
        <li><b>Paso 2 — Comparar (F5):</b> Syncer escanea ambas rutas en paralelo sin modificar ningún
            archivo todavía. Por seguridad, <b>todos los archivos comienzan desmarcados por defecto</b>
            para que elijas exactamente qué sincronizar.</li>
        <li><b>Paso 3 — Marcar y Sincronizar (F9):</b> Arrastra con el ratón sobre las filas para
            <b>marcar automáticamente la selección</b>, usa los botones <i>Marcar todos / Desmarcar</i>,
            pulsa <code>Espacio</code> o haz clic derecho. Al pulsar <b>Sincronizar (F9)</b> se aplican
            únicamente los elementos marcados.</li>
      </ul>

      <h3>2. Modos de comparación (F6)</h3>
      <ul>
        <li><b>Fecha y tamaño (recomendado y más rápido):</b> Dos archivos se consideran iguales solo si
            coinciden tanto en <b>tamaño exacto</b> como en <b>fecha de modificación</b>.
            Si dos archivos tienen el mismo nombre y el mismo tamaño pero <b>distinta fecha</b>,
            Syncer los detecta automáticamente como diferentes e indica qué ruta (A o B) es más reciente.</li>
        <li><b>Tolerancia de fecha (2 s por defecto):</b> Las memorias USB en FAT32 redondean la fecha
            de modificación a múltiplos de 2 segundos. Si sincronizas solo entre discos NTFS y deseas
            detectar cambios ocurridos en el mismo segundo, reduce la tolerancia a <code>0.0 s</code>
            en <i>Configuración → Comparación</i>.</li>
        <li><b>Desfase horario DST [hh:mm]:</b> Al cambiar entre horario de verano/invierno con discos
            FAT32/exFAT, Windows puede mostrar exactamente 1 hora de diferencia. Escribe <code>1</code>
            para ignorar saltos exactos de ±1 hora (sin afectar otras diferencias de fecha).</li>
        <li><b>Contenido (SHA-256):</b> Lee y compara el hash criptográfico de cada archivo byte a byte.
            Útil cuando dos archivos tienen igual fecha y tamaño pero sospechas contenido distinto.</li>
        <li><b>Solo tamaño:</b> Ignora fechas y compara únicamente el tamaño en bytes.</li>
      </ul>

      <h3>3. Variantes de sincronización (F8) — ¿Qué modos usan «A borrar» y «Conflictos»?</h3>
      <ul>
        <li><b>Espejo A → B:</b> Hace que Ruta B sea copia idéntica de Ruta A. Copia nuevos, actualiza
            modificados y <b>marca para borrar</b> los archivos sobrantes en Ruta B.</li>
        <li><b>Actualizar / Copiar A → B:</b> Copia nuevos y actualiza solo si Ruta A es más reciente.
            <b>Nunca borra</b> archivos en Ruta B.</li>
        <li><b>Bidireccional A ⇄ B:</b> Mantiene ambas rutas sincronizadas en ambos sentidos. Con la
            <b>Base de datos de estado</b> activa, recuerda la última sincronización: si borras un
            archivo en una ruta, marca borrarlo en la otra; si ambas rutas editaron el mismo archivo,
            marca <b>⚠ Conflicto</b> para que tú decidas.</li>
        <li><b>Mover A ⇰ B:</b> Traslada archivos de Ruta A a Ruta B (usando copia nativa Win32 entre
            discos distintos o renombrado instantáneo en el mismo disco) y limpia las carpetas vacías en Ruta A.</li>
        <li><b>Personalizado &lt;&gt;:</b> Te permite definir manualmente la acción para cada categoría
            (<i>Solo en Ruta A</i>, <i>Ruta A más reciente</i>, <i>Ruta B más reciente</i> y
            <i>Solo en Ruta B</i>).</li>
      </ul>
      <table>
        <tr>
          <th>Modo de sincronización</th>
          <th>¿Usa 🗑 A borrar?</th>
          <th>¿Usa ⚠ Conflictos?</th>
        </tr>
        <tr>
          <td><b>Espejo A → B</b></td>
          <td><b>Sí</b> (borra archivos sobrantes en Ruta B)</td>
          <td>Solo archivo vs carpeta con el mismo nombre</td>
        </tr>
        <tr>
          <td><b>Actualizar / Copiar A → B</b></td>
          <td><b>No</b> (nunca borra archivos)</td>
          <td>Solo archivo vs carpeta con el mismo nombre</td>
        </tr>
        <tr>
          <td><b>Bidireccional A ⇄ B</b></td>
          <td><b>Sí</b> (con Base de datos activa, propaga borrados)</td>
          <td><b>Sí</b> (editado en A y B, editado/borrado, o misma fecha/distinto tamaño)</td>
        </tr>
        <tr>
          <td><b>Mover A ⇰ B</b></td>
          <td><b>No</b> (usa acción Mover, no A borrar)</td>
          <td>Solo archivo vs carpeta con el mismo nombre</td>
        </tr>
        <tr>
          <td><b>Personalizado &lt;&gt;</b></td>
          <td><b>Opcional</b> (si asignas Borrar en A o Borrar en B)</td>
          <td><b>Sí</b> (misma fecha/distinto tamaño o archivo vs carpeta)</td>
        </tr>
      </table>

      <h3>4. ¿Qué hace la opción ⚡ Tiempo real?</h3>
      <div class="callout">
        <b>⚡ Tiempo real</b> utiliza la API nativa de Windows <code>ReadDirectoryChangesW</code> para
        recibir avisos del sistema operativo en cuanto se crea, guarda, renombra o elimina un archivo en
        las rutas configuradas — <b>sin sondeo continuo ni consumo de CPU</b>.
      </div>
      <ul>
        <li><b>Espera de inactividad (segundos):</b> Al detectar un cambio, Syncer espera el tiempo
            configurado sin nuevos cambios antes de actuar, evitando sincronizar archivos a medio guardar
            (por ejemplo, descargas o documentos abiertos).</li>
        <li><b>Solo comparar vs. Auto-sincronizar:</b> Si <i>Auto-sincronizar</i> está desactivado, Syncer
            únicamente vuelve a comparar y actualiza la tabla para que revises los cambios. Si está
            activado, ejecuta la sincronización automáticamente tras la espera.</li>
        <li><b>Protección contra bucles:</b> Mientras Syncer está transfiriendo archivos, pausa
            automáticamente el monitor para que sus propias escrituras no disparen un bucle infinito.</li>
      </ul>

      <h3>5. Eliminación de archivos, tecla Supr/Delete, clic derecho y etiquetas inferiores</h3>
      <ul>
        <li><b>Etiquetas inferiores (<code>Vista:</code>):</b> Los botones de la barra inferior
            (<code>= Iguales</code>, <code>A → B</code>, <code>⇒ Act./Mover</code>,
            <code>B → A</code>, <code>🗑 A borrar</code> y <code>⚠ Conflictos</code>) son
            <b>filtros visuales únicamente</b>: sirven para mostrar u ocultar filas de esa categoría
            en la tabla. <b>Hacer clic en ellos nunca borra archivos.</b></li>
        <li><b>Tecla <code>Delete</code> / <code>Supr</code> en la tabla:</b> Elimina los archivos
            seleccionados de <b>ambos directorios (Ruta A y Ruta B)</b> mostrando siempre un mensaje de
            confirmación previo y respetando tu método configurado (Papelera, Versionado o Permanente).</li>
        <li><b>Selección por arrastre (Drag):</b> Haz clic y arrastra sobre las filas de la tabla para
            seleccionarlas y <b>marcar sus casillas automáticamente</b>.</li>
        <li><b>Menú de clic derecho sobre la tabla:</b> Selecciona una o varias filas y haz clic derecho para:
            <ul>
              <li>Cambiar la dirección (<code>A → B</code>, <code>B → A</code> u Omitir).</li>
              <li><b>Marcar para eliminar</b> en Ruta B o Ruta A al sincronizar.</li>
              <li><b>Eliminar del disco ahora</b> (en Ruta B, en Ruta A o en ambas rutas A y B) con confirmación.</li>
              <li><b>Sincronizar solo la selección</b> o <b>Excluir mediante filtro</b>.</li>
              <li>Abrir la ubicación en el Explorador de Windows o copiar rutas.</li>
            </ul>
        </li>
      </ul>

      <h3>6. Filtros (F7), Macros, Discos y Atajos</h3>
      <ul>
        <li><b>Sintaxis de filtros:</b> Separa patrones con <code>;</code> o <code>|</code>.
            Usa <code>\\Carpeta\\</code> para carpetas específicas, <code>*.ext</code> para extensiones
            y <code>*:</code> en Incluir para procesar solo archivos (omitiendo carpetas vacías).</li>
        <li><b>Macros y etiquetas de volumen:</b> Puedes usar <code>%Date%</code>, <code>%Time%</code>,
            <code>%UserProfile%</code>, <code>%csidl_Desktop%</code> o <code>[MiUSB]\\Respaldo</code>
            para reconocer discos externos por nombre aunque cambie su letra de unidad.</li>
        <li><b>Atajos de teclado:</b> <code>F5</code> Comparar · <code>F6</code> Config. Comparación ·
            <code>F7</code> Mostrar/ocultar Filtros · <code>F8</code> Config. Sincronización ·
            <code>F9</code> Sincronizar · <code>F1</code> Abrir este Manual ·
            <code>Espacio</code> Marcar/desmarcar · <code>Supr/Delete</code> Eliminar de Ruta A y B ·
            <code>Alt+Derecha/Izquierda/Abajo</code> Cambiar acción.</li>
      </ul>
      <p class="muted">Nota: Syncer está optimizado para discos locales, USB y rutas de red montadas (sin FTP/SFTP).</p>
    </body>
    </html>
    """

