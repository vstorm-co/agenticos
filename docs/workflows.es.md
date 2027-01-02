---
source_sha: "c8f7fcdfa3cb"
---

# Workflows { #workflows }

Elige el icono del workflow junto a su nombre en el editor. El catálogo muestra la misma ficha neutra. La selección se conserva al recargar; **Usar icono predeterminado** la restablece. Solo cambia metadatos de presentación, no la revisión del borrador ni el grafo publicado.

Un **workflow** encadena pasos en una automatización que llevan a cabo tus agents:
leer una [tabla](virtual-tables.md), llamar a un agent, ramificar según el
resultado, iterar sobre una lista. Lo construyes en un lienzo, conectas los pasos
entre sí y lo publicas como una versión inmutable — la misma forma que tiene un
[agent](concepts.md): un draft que editas y una versión publicada que se ejecuta.

Esta página describe el editor visual: la lista, el lienzo y el selector de pasos, cómo se
configura un nodo, el autoguardado y la publicación, y las rutas de teclado por todo
ello. El editor está en **Workflows** en la consola. La página de **lista** de
Workflows tiene un **"?"** que reproduce un recorrido por esa lista; el editor en
sí no tiene recorrido.

## Crear y duplicar un workflow { #creating-and-duplicating-a-workflow }

**New workflow** solicita un nombre y quién puede usarlo, con el mismo selector que al crear un agente: todos, solo tú o personas y departamentos elegidos. Elige el disparador, añade opcionalmente descripción y etiquetas y pulsa **Create**. Elegir un disparador no crea el flujo. **Workflow templates**, en el menú **More actions** de la página junto a **Import** y **Runs**, abre una galería de categorías separada; elegir una plantilla abre el formulario con su nombre y descripción completos. Una lista vacía ofrece **Start from a template** junto a **New workflow**.

Para cambiar el acceso a un workflow existente, ábrelo y elige **More → Settings → Access**. En **General access**, selecciona **Only people with access** o **Everyone in the organization**. Si puedes editar el workflow, también puedes conceder o revocar el acceso a personas y grupos desde aquí. Al cambiarlo a privado, se mantienen los permisos explícitos. Los roles limitados a workflows compartidos pueden perder el acceso; los que abarcan todos los workflows lo conservan. El acceso también se aplica a los runs anteriores; no pausa las programaciones ni desactiva los webhooks.

El catálogo reúne las tarjetas y la búsqueda en un panel. **Filters** muestra estado, etiquetas y orden, junto al número de filtros activos. Un fallo de carga ofrece **Retry** en lugar de un catálogo vacío. La importación acepta un archivo elegido o soltado en el diálogo.

La lista muestra cada workflow que puedes ver como una tarjeta: su estado, quién
puede alcanzarlo, si tiene una versión en vivo y cuándo se editó por última vez.
**Filter by status** la acota a los **Drafts** que aún estás construyendo, los
**Published** que se ejecutan o los **Archived**. Desde una tarjeta abres el editor,
los runs del workflow o una copia.

**Duplicate** copia el draft actual de un workflow en uno nuevo llamado *{name}
(copy)*. Un duplicado es un workflow nuevo con su propio draft, nunca una copia de una
versión publicada.

!!! info "Una lista vacía puede ser un filtro, no una organización vacía"

    **No workflows yet** y **Nothing matches** son estados distintos: el primero es
    una organización sin ninguno, el segundo un filtro de estado bajo el que no cae
    ninguna fila. **Clear filter** devuelve la lista completa. Un workflow compartido
    contigo aparece en la misma lista en cuanto tienes `workflows:view`.

### Plantillas, exportar e importar { #templates-exporting-and-importing }

La exportación conserva los filtros de tabla y los identificadores de columna. Si eliges
otra tabla al importar, comprueba las columnas de cada filtro antes de publicar. Si una
referencia a un recurso es incorrecta, el aviso indica la posición y el tipo de paso.

Las plantillas con tabla son **Public API → table** y **Markdown notebook**. El servidor prepara una tabla y un borrador completamente configurado en una transacción. Ambos son privados por defecto; una audiencia elegida explícitamente se aplica al flujo y a su tabla. No hace falta elegir cuenta, clave API ni tabla. El primer ejemplo obtiene una publicación de [JSONPlaceholder](https://jsonplaceholder.typicode.com/) y guarda su título y contenido; el segundo escribe una nota Markdown. Los runs siguientes reutilizan la tabla y actualizan el mismo registro de ejemplo. Crearlos requiere permisos para crear y editar tablas. **Starter** y **Two-step sequence** siguen siendo pequeños ejemplos locales.

**Esperar respuesta** crea un workflow manual privado para el buzón Gmail u Outlook
seleccionado explícitamente al crearlo. No necesita permisos de tablas, un modelo
ni credenciales de envío, solo el consentimiento de lectura existente. Publica el
borrador; **Run** solicita el ID del hilo, remitente exacto, fecha inicial y plazo
(ISO 8601 con zona horaria). Una respuesta verificada termina por su rama. En caso
contrario, una última consulta correcta crea un recordatorio para que el creador
revise el hilo y prepare un seguimiento. No envía ningún seguimiento automáticamente.

Para Outlook, el formulario permite indicar un buzón compartido que la cuenta conectada pueda leer.

Por defecto notifica en la aplicación. **Notify members** permite otros canales,
respetando las preferencias y el consentimiento privado de cada destinatario.
El [paso de espera](reference/workflow-nodes.md#flow-await-reply) mantiene las reglas
de coincidencia, pausa, corrección, cancelación y plazo.

El historial ocupa automáticamente el espacio disponible de la página, sin un control para ampliarlo. El catálogo ocupa el espacio disponible. Solo muestra paginación si hay más páginas. La importación ofrece una zona etiquetada para seleccionar o soltar un archivo JSON.

La paginación del historial está al pie del panel. Los detalles de un run tienen un resumen compacto, una canvas que ocupa el espacio de trabajo y un panel lateral con Steps, Output y archivos disponibles. Pulsa un paso para consultar sus datos guardados.

En ambos historiales, elige **Cancelar run** en la fila de un run activo. Quien puede editar el workflow puede cancelar cualquiera de sus runs. Quien inició el run puede cancelarlo mientras conserve el permiso para ejecutar el workflow. En el editor, abre **Runs activos** para ver el ID y el origen de cada run que puedes cancelar antes de seleccionar **Cancelar run**. Esto también funciona con runs iniciados fuera del editor y después de cerrar la vista superpuesta en la canvas.

**Exportar workflow**, en **Más**, abre un paquete de recursos seleccionable. Elige las definiciones vinculadas y usa ZIP para incluir originales o texto procesado de bases de conocimiento. **Importar** en la lista revisa las dependencias antes de crear borradores privados. Los vínculos omitidos aparecen antes de importar y en el resultado; las versiones publicadas de delegados se eligen bajo su agente de destino.

**Exportar archivo antiguo de workflow** conserva `.workflow.json`: sin identificadores de recursos, resultados de prueba fijados ni flujo de error. **Importar archivo antiguo de workflow** mantiene el proceso anterior y enumera los recursos que deben seleccionarse de nuevo antes de publicar. Los tipos de paso no admitidos se rechazan sin crear el flujo.

La pestaña puede restaurar una transferencia tras recargar para la misma persona y organización. Solo guarda el identificador de operación en el almacenamiento de sesión. El servidor comprueba de nuevo el acceso antes de mostrar el resultado. Una carga interrumpida requiere elegir de nuevo el ZIP original y enviarlo desde el principio; el navegador no guarda archivos ni posiciones de carga. Las transferencias caducadas o inaccesibles permiten empezar de nuevo.

**Import** en la lista crea un borrador nuevo
a partir de ese archivo, quita cualquier id que uno hecho a mano todavía nombre, y
lista cada paso y campo que hay que volver a elegir antes de publicar. Un archivo
con un paso que este despliegue no tiene se rechaza, y no se crea nada.

### Encontrar, nombrar y retirar un workflow { #finding-naming-and-retiring-a-workflow }

En una pantalla ancha, cada tarjeta empieza con los primeros pasos del workflow, cuatro
como máximo. El punto junto al estado es verde cuando está en vivo, ámbar si es un
borrador y gris si está archivado; el filtro de estado muestra los mismos colores.

Sobre las tarjetas, una búsqueda encuentra un workflow por su nombre, descripción o
etiquetas, un filtro de etiquetas acota la lista a una, y el orden es la última edición,
el nombre o los más nuevos primero. Todo se guarda en la dirección, así que recargar o
un enlace compartido muestran la misma lista.

**More → Settings** contiene el nombre, la descripción, las etiquetas y los ajustes de ejecución; los cambios se guardan automáticamente. El editor ocupa la ventana disponible: Input a la izquierda, Parameters y Settings en el centro y Output a la derecha. Los disparadores usan dos paneles porque no reciben datos anteriores. En pantallas grandes cada panel se desplaza por separado; en móviles hay una columna. Las ejecuciones guardadas muestran sus parámetros de solo lectura junto a sus datos. Los valores del registro usan los nombres de las columnas. Las notas ofrecen tamaños y controles para redimensionar; una nota larga se desplaza dentro de su tarjeta.

El selector muestra servidores del catálogo MCP antes de conectarlos; la entrada genérica Call an MCP tool está oculta, y los que nadie ha conectado esperan bajo **apps para conectar** al final de su sección. Conecta un servicio y elige una de sus herramientas descubiertas. Se mantiene la lista de herramientas permitidas.

Los pasos de colores y el minimapa están activos por defecto. En el teléfono, el lienzo se abre por los primeros pasos del flujo, con el minimapa oculto; **Canvas options** lo vuelve a mostrar.

Los pasos de modelos muestran instrucciones, temperatura y esfuerzo; los ajustes vacíos conservan los valores del proveedor. Los pasos de **Decisions**, que responde el modelo de decisión Jev, muestran modelo, pregunta y umbral de confianza. Send an email usa el remitente de la plataforma o conecta Gmail u Outlook y, tras confirmar, cambia a la herramienta MCP real del buzón. El cambio elimina asignaciones incompatibles y se puede deshacer.

El paso **Send an email** también ofrece **SMTP account → New SMTP account**. Guarda servidor, puerto, usuario, contraseña y remitente en el diálogo del vault. STARTTLS suele usar 587 y TLS implícito 465; ambos verifican certificados. El workflow solo guarda `smtp_secret_id`. **Platform sender** elimina la selección. La publicación y cada ejecución comprueban el acceso al secreto; una cuenta no disponible detiene el paso en lugar de cambiar de remitente.

HTTP request, upload y download comparten el panel **Authentication**: sin autenticación, Bearer, clave API en un encabezado, clave API en un parámetro URL o Basic Auth. Elige un **HTTP credential** del vault o créalo en el paso; el origen permitido se sugiere a partir de su URL. El workflow solo guarda `auth.secret_id`. Los encabezados personalizados y prefijos opcionales admiten, por ejemplo, `Authorization: Token …`. Basic Auth usa el usuario y token del vault como usuario y contraseña. Cambiar de método elimina ajustes incompatibles y conserva la referencia; desactivar la autenticación elimina también la referencia.

La búsqueda de aplicaciones también consulta el registro MCP replicado, incluidos los servicios aún no conectados. Un servidor conectado sin inventario ofrece **Refresh tools** a quienes administran conexiones. Los pasos de canales permiten crear y seleccionar una cuenta de bot dentro del workflow; solo los miembros con permiso para administrar canales ven esta acción.

El Architect puede descubrir el catálogo de pasos, crear y modificar borradores privados de workflows, probarlos y revisar los resultados de los runs. También crea Virtual Tables tipadas y consulta o actualiza registros. Los skills workflow-builder y virtual-tables explican cuándo usar estas funciones. Si un servicio no aparece en la galería MCP, el Architect puede envolver su API documentada con un paso HTTP request y ofrecer un workflow publicado e invocable como herramienta de un agente mediante las herramientas de AgenticOS MCP. Las credenciales permanecen en la bóveda. Las pruebas pueden realizar acciones reales; publicar con autoridad humana retenida sigue requiriendo una sesión humana.

Bajo su nombre el editor dice dónde está el workflow: **Draft, not published**, o
**Live · version 3**, con **Unpublished changes** al lado cuando el borrador difiere
de esa versión en algo que publicar llevaría. Mover un paso o fijar datos de prueba
no cuenta.

Un workflow publicado cuyo disparador funciona solo - un webhook, una programación o un
nuevo registro de tabla - tiene un interruptor **Active** en la cabecera del editor, y
su tarjeta dice **Active** o **Paused**. Apagarlo pausa el disparador al momento;
encenderlo lo reanuda como quien lo publicó, así que requiere permiso para ejecutar el
workflow. El menú **...** de una tarjeta archiva un workflow, lo que también pausa su
disparador. Uno archivado se puede restaurar, todavía en pausa, o eliminar con sus
versiones, ejecuciones y permisos compartidos; uno cuyas ejecuciones no han terminado se
rechaza con `WORKFLOW_IN_USE`.

Los pasos de agentes conservan conversaciones privadas para el historial del modelo y los espacios de trabajo vinculados a la conversación. Los turnos del chat reutilizan el contexto del paso; el chat visible recibe el resultado del flujo y las preguntas del agent. Los chats de prueba tienen sesiones aisladas y un nuevo chat de prueba reinicia el contexto. Las conversaciones internas no aparecen en la lista de chats y se eliminan junto con su flujo o chat de origen.

Un paso de agent puede llamar a `ask_user_question` para pausarse con **Esperando al usuario**. Responde en la tarjeta de la pregunta del chat de origen o en la página del run. Tu respuesta completa la llamada pendiente a la herramienta y el worker del workflow reanuda la misma conversación del agent. El agent puede volver a preguntar antes de devolver el resultado final. Otras ramas independientes pueden continuar mientras este paso espera.

Los agentes llamados desde flujos pueden usar sus herramientas de AgenticOS MCP tanto en el worker en segundo plano como en el chat web.

## El lienzo y cómo añadir pasos { #the-canvas-and-the-palette }

Tras **Test draft**, el lienzo muestra el estado del run y el número de pasos completados. **Open run** abre sus detalles. En pantallas estrechas, la barra de estado se distribuye en varias líneas dentro del lienzo para mantener accesibles el enlace y el botón de cierre.

El editor mantiene visibles **Runs**, **Test draft** y **Publish**. **More** contiene **Versions** y el cambio entre edición y lectura. **Canvas options** reúne minimapa, estilo de conexión y atajos. Un paso sin conexión entrante omite el panel Input vacío y deja más espacio a los parámetros; **Expected output fields** despliega el esquema de salida. **Review setup before testing** muestra la configuración pendiente.

El **lienzo** es donde aparecen los pasos y las conexiones de un workflow, bajo la
cabecera. Un **nodo** es un paso; una **arista** es
una conexión que fija el orden: el paso al que apunta se ejecuta después del paso del
que sale.

En una pantalla ancha, mientras no hay ningún paso seleccionado, a la derecha del
lienzo aparece un **resumen**: el nombre y la descripción del workflow, una lista de lo
que separa el borrador de una publicación y sus detalles: si es un borrador o está
activo, qué lo inicia, cuántos pasos tiene, cuándo se ejecutó por última vez (cuenta
también una ejecución de prueba) y cuántas ejecuciones ha tenido. Al seleccionar un
paso, el lienzo recupera ese espacio para los ajustes del paso. El panel se pliega con
su botón a una barra estrecha y queda plegado en ese navegador. Por debajo de 1280 px
de ancho no se muestra.

El lienzo se abre a un tamaño en el que sus tarjetas se pueden leer. Un flujo
demasiado largo para caber a ese tamaño se abre por su inicio - el disparador y los
pasos siguientes que caben - y el resto queda a un desplazamiento; **Fit to view** lo
encuadra entero. Un teléfono lo abre igual, normalmente por el primer paso o los dos primeros.

Cada nodo es una tarjeta con el icono del paso, su nombre y una línea debajo: lo que
está configurado para hacer - una condición, una URL, el número de campos mapeados -
y, antes, el agente, el modelo o la tabla con los que trabaja. Un paso con más de una
salida nombra sus puertos: **true** y **false**, el **Done** de un bucle, y un
puerto **Error** rojo en un paso que gestiona sus errores. Un paso que bloquea la
publicación lleva una marca de configuración (roja tras intentar probar o publicar): al pasar el ratón por encima lista los primeros
problemas, y un clic abre el paso.

Un trackpad o la rueda del ratón mueve el lienzo, y
un pellizco - o Ctrl o Cmd con la rueda - lo amplía. La barra abajo en el centro muestra el zoom, cuyo menú acerca, aleja, pone el 100 % o ajusta a la vista; a su lado están la mano, con la que arrastrar mueve el lienzo en vez de seleccionar pasos, la herramienta de selección, **Fit to view** y **Tidy up**.

Los pasos se eligen en el **selector de pasos**. Muestra secciones - **Start**, **AI**,
**Flow**, **Data**, **Apps and the web** - con sus grupos debajo. Un grupo como
**Slack**, **Tables** o **Decisions** se abre a sus pasos, y un grupo de un solo
paso es ese paso. **Search steps** encuentra cualquier paso por su nombre, por lo que
hace o por su grupo. Añades un paso de cuatro maneras:

- **+** arriba a la izquierda del lienzo - o **Add step** en el centro de un lienzo
  vacío - abre el selector. El paso va tras el paso seleccionado, o al final del flujo
  a la vista, conectado a él cuando sus puertos encajan. Un paso de inicio va en
  cambio antes del inicio actual y pasa a serlo.
- **+** junto a la salida de un paso abre el selector para el paso que va tras esa
  salida. Si la salida ya lleva a un paso, el selector pregunta dónde va el nuevo:
  **Insert before** lo coloca en esa conexión y **Add a parallel branch** conserva la
  conexión y ejecuta el nuevo paso a su lado. Una salida que ya lleva a varios pasos solo
  admite otra rama.
- **Clic derecho** en el lienzo: el mismo selector se abre donde hiciste clic, y el
  paso aparece allí. Debajo, **Add a note** y, cuando hay algo copiado, **Paste**.
- **Arrastra** un paso desde el selector para dejarlo donde lo sueltes, sin conectar.

Las aplicaciones de Google Workspace (**Gmail**, **Google Calendar**, **Google Drive**,
**Google Docs**, **Google Sheets**) y de Microsoft 365 (**Outlook**, **Outlook
Calendar**, **OneDrive**, **Excel**) son grupos propios en **Apps and the web**. Cada
uno contiene el trigger nativo de la aplicación, donde el lienzo puede aceptar uno, y
una entrada por herramienta de cada conexión MCP de la organización al servidor
correspondiente - como **Create draft** o **Send message**.

Las herramientas de una
conexión se reparten en estos grupos por su nombre; una herramienta que ninguno
reclama queda en el grupo del propio servidor (**Google Workspace**, **Microsoft
365**), donde también se muestran **Connect** y una conexión sin probar. Las
herramientas de inicio de sesión (`start_google_auth`, `login`, `verify-login`) no se
ofrecen.

Elegir una entrada añade un [MCP call](reference/workflow-nodes.md#mcp-call)
ya configurado con esa conexión y esa herramienta, así que los workflows guardados y el
contrato del nodo no cambian. La entrada no oculta nada: lleva una insignia **MCP** y el
nombre de la conexión, el nombre propio de la herramienta va debajo, en su propia línea, y el servidor se nombra una vez en el encabezado del grupo; nada se recorta.

**Search steps** la encuentra por cualquiera de los dos nombres o por la aplicación. En
el lienzo el paso se lee **Gmail · Create draft** con una insignia **MCP**, y debajo se
ven la conexión y el nombre propio de la herramienta; sus ajustes dicen que es una
llamada a una herramienta MCP en esa conexión y enlazan a ella. Una herramienta que la
lista no nombra muestra su propio nombre. Cada herramienta de Gmail que ofrece el servidor tiene un nombre claro, como **List labels** o **Read thread**. El trigger nativo
no es una llamada MCP y no lleva insignia.

Sin una conexión que encaje, el grupo del propio servidor muestra una fila **Connect**
para conectar el servidor. Solo se listan las conexiones
de la organización, y las herramientas de una conexión son las que registró su última
prueba, así que vuelve a probarla para listar las nuevas. Quien no puede editar
el workflow ve solo los triggers. Quien lo edita pero no gestiona servidores MCP ve todas las acciones y no recibe una fila **Connect**: solo quien gestiona servidores conecta uno. Las filas de acciones de una aplicación se eligen, no se arrastran:
solo las filas propias de un paso se pueden arrastrar al lienzo.

Un paso nuevo nunca cae encima de otro, queda seleccionado, abre sus ajustes cuando
tiene alguno, y el lienzo se desplaza hasta él cuando queda fuera de la vista. Un
paso añadido o pegado dentro del cuerpo de un bucle pertenece a ese cuerpo: se
conecta tras el último paso con una salida libre o, si ninguno la tiene, queda
pendiente de conectar. Un bucle nuevo ya trae su **Loop item** y su **Loop result**,
así que el selector nunca los ofrece; ofrece un bucle mientras los bucles no estén
anidados tan hondo como permite la publicación.

Un clic derecho en un paso ofrece **Open settings**, **Duplicate**, **Switch off** y
**Delete step**. Con varios pasos seleccionados, una barra abajo los borra juntos.

**Switch to view only**, en la cabecera, enseña a quien puede editar el workflow lo que ve un
lector: nada en el lienzo se mueve, se conecta ni se borra, un paso se abre en solo
lectura con un clic, y **Test draft** y **Publish** desaparecen. **Switch to editing** lo devuelve a la
edición, y el editor siempre se abre en modo de edición. Un guardado aún en curso
termina en ambos casos.

!!! note "El catálogo de pasos crece con el tiempo"

    El selector se alimenta de los nodos registrados en el despliegue, no de una lista
    fija. Un tipo de nodo registrado más tarde aparece en él en cuanto se registra, sin
    cambiar un workflow que ya construiste.

### Notas, orden y atajos { #notes-tidying-and-shortcuts }

**Add a note** bajo el selector que abre un clic derecho pone una nota junto a los pasos:
markdown, escrita con doble clic o con su lápiz, movida arrastrando y redimensionada
desde sus esquinas; seleccionada, su botón de paleta despliega muestras de color para
teñirla - gris, amarillo, verde, azul, morado o rojo - para que un aviso se distinga de una tarea. Una nota se guarda en el grafo, así que las versiones, las
restauraciones y las copias del workflow la conservan, pero nada la ejecuta ni la
comprueba. Seleccionar una conexión ofrece un **+** que pone el siguiente paso elegido
en su mitad, conectado por ambos lados donde los puertos encajan. **Tidy up** en la
barra inferior alinea los pasos visibles de izquierda a derecha como una sola
edición que se puede deshacer. **Canvas options**, junto a **Add step**, muestra un minimapa, cambia los pasos entre color y Simple (véase [Cómo se dibuja un paso](#how-a-step-is-drawn)) y
enumera todos los atajos, como **?**; **Tab** abre el selector de pasos.
Ninguno actúa mientras escribes en un campo.

### Cómo se dibuja un paso { #how-a-step-is-drawn }

Todos los pasos tienen la misma forma: una tarjeta con una franja de cabecera sobre las
filas del paso. La cabecera dice de qué tipo es el paso antes de que las filas digan qué
hace - **Family · Kind** en versalitas, como **AI · CLASSIFY** o **DATA · SAVE A RECORD** - y
la cabecera se tiñe con el color de la familia del paso, y la tarjeta se bordea del mismo
color, según las mismas secciones que usa el selector de pasos. Cada salida de un paso con
varias, como **True** y **False** de un If, es una fila propia al pie de la tarjeta, con su
conector en el borde:

| Familia | Su cabecera |
|---|---|
| **Start** | Un rayo, del color de la tinta - oscuro en el tema claro, claro en el oscuro |
| **AI** | Destellos, en violeta |
| **Flow** | Gris |
| **Data** | Llaves, en verde azulado (teal) |
| **Apps** | Azul |
| **Error** | Rojo |

Cada familia tiene su propio icono además de su color, así que siguen
distinguiéndose para quien no ve bien los colores. El minimapa también dibuja cada paso con el color de su familia. El anillo de
una tarjeta nunca es de una familia, y su borde lo es solo hasta que la ejecución (véase
más abajo), un cambio o desactivar el paso dibujan el suyo encima. Un paso seleccionado se
contornea, por encima del borde que tenga.

El icono propio del paso va pequeño y gris junto a su nombre; una app conserva su marca
y un agente muestra su cara. Las píldoras al final de la cabecera dicen lo que conviene
ver de un vistazo: **Active** o **Paused** en un disparador que inicia ejecuciones por sí
solo, una vez publicada una versión; **N rules** en un If o un Filter con más de una
regla; el número de pasos de un bucle; y **Added**, **Removed** o **Changed** al
comparar versiones.

Un paso cuya única salida aún no lleva a ninguna parte termina con
una fila **Add step**, que abre el selector de pasos y conecta detrás el paso elegido.
Las conexiones van en ángulo recto con esquinas redondeadas y terminan en una punta de
flecha; una rama se distingue por la etiqueta de su línea. Tras un If, la
etiqueta es la propia condición - **over 5000** - y **otherwise** en el otro lado. Al
señalar una conexión aparece en su centro un **+** que pone un paso en medio.

La línea bajo el nombre empieza por aquello con lo que trabaja el paso - el agente, el
modelo, la tabla - y sigue con lo que está configurado para hacer, como en
**gpt-4.1-mini · 3 categories**.

Un paso que puede detener la ejecución tiene una fila bajo su nombre, redactada a partir
de su configuración y nunca de una ejecución:

| Paso | La fila dice |
|---|---|
| Approval | **Waits for a person** |
| Wait | **Waits 2 days** (or hours, minutes, seconds), **Waits until a time** o **Waits a set time** cuando un paso anterior aporta la hora o la duración, o **Waits for a call** - que gana si hay a la vez una duración y una llamada |
| Run a workflow | **Waits for the called workflow**; sin fila si **Wait for it to finish** está desactivado |
| MCP call | **Asks before writes** o **Asks before every call**, según su ajuste de aprobación; sin fila si nunca pregunta |

Un paso que pregunta a una persona muestra la fila en rosa; un temporizador o una
llamada, en gris. El paso de agente no tiene ninguna: sus aprobaciones vienen de la
spec del propio agente, que la tarjeta no puede ver.

En el lienzo de una ejecución, un paso que espera a una persona se dibuja en rosa, con
un reloj de arena en su etiqueta, se dibujen como se dibujen los pasos.

**Simple** dibuja cada cabecera en gris, con el icono y la etiqueta grises, el borde de la tarjeta sencillo, y también el minimapa en gris, como se veía el lienzo
antes de que los pasos tuvieran familias. Conserva lo que no depende del color: la
etiqueta en gris y una fila de espera neutra. Se cambia en
**Canvas options** o en **Settings →
Profile → Appearance → Workflow steps**; se recuerda por
navegador, como el tema.

Arrastra el borde derecho, el borde inferior o la esquina inferior derecha de un paso
seleccionado para cambiar su tamaño. Una tarjeta mide 300 px de ancho al principio, de 240 a 560 px de ancho y hasta
400 px de alto, y nunca es más baja de lo que necesita su contenido. Más ancho da cabida a
más del nombre y del resumen; más alto deja que el nombre se divida hasta en tres líneas
y después el resumen en dos, y los puertos se quedan en la parte inferior de la tarjeta.

El tamaño se guarda con el borrador, así que deshacer, copiar, pegar, duplicar, las
versiones publicadas y la exportación lo conservan. **Reset size** en el menú
contextual del paso lo devuelve al tamaño predeterminado, y **Tidy up** coloca los pasos
alrededor de los tamaños que tienen. Una versión publicada, una ejecución y una
comparación muestran el tamaño guardado sin controles.

## Configurar un nodo { #configuring-a-node }

Qué hace cada nodo, con qué se configura y qué significan sus fallos está en la
[referencia de nodos](reference/workflow-nodes.md). La consola nombra cada paso, sus puertos y
sus ajustes en el idioma de quien lee; la referencia, la API y un workflow exportado conservan
los nombres en inglés.

Un clic selecciona un paso y un doble clic lo abre sobre el lienzo. En una versión publicada o **View only** basta un clic. La cabecera muestra el nombre y un resumen desplegable de la configuración pendiente. Ábrelo para ver qué falta; elegir un campo lleva a su entrada. Después de intentar probar o publicar, los detalles de validación se abren automáticamente.

**Connect account** en un paso o en el selector de apps abre la configuración de cuentas existente sobre el workflow. Conecta una cuenta de organización, termina la configuración y selecciónala en el paso. El selector de secretos ofrece **Add API key** o **New secret**, selecciona automáticamente el secreto guardado y conserva solo su id en el draft. Un trigger sin credenciales de app OAuth ofrece **Add credentials** en el mismo lugar; el mismo formulario del almacén las guarda para la organización.

**Parameters** es aquello con lo
que trabaja el paso y lo que debe hacer, en una sola lista, con la lista sobre la que
trabaja primero: los **Items** de Filter antes de su **Condition**. **Settings** es cómo
se ejecuta. Cada cambio se guarda en el draft al hacerlo, así que **Done** solo cierra
el diálogo, y **Delete step** elimina el paso. Un diálogo de solo lectura muestra cada
ajuste, desactivado, con su valor.

Un parámetro que toma texto es una sola caja para texto escrito y valores de pasos
anteriores a la vez, como `New lead: {{Form.payload.name}} from {{Form.payload.company}}`.
**Data**, a su lado, inserta un valor en el cursor, y lo mismo hace un campo arrastrado
desde **Input**. Escribir `{{` lista esos mismos valores y, dentro del payload de un
trigger o del elemento de un bucle, los campos que vio allí la última ejecución de
prueba; lo que escribes a continuación acota la lista, y `Enter` o `Tab` escribe el
marcador.

Un marcador nombra un paso y una ruta en su salida, se colorea en la caja - en rojo, al
salir de ella, cuando no nombra nada que este paso pueda leer -, se comprueba al
publicar como cualquier valor leído de un paso y sigue al paso cuando se renombra. Con
los datos de una ejecución de prueba, el resultado se previsualiza debajo.

No se evalúa nada: cuando el paso se ejecuta, cada marcador se convierte en el texto de su valor, en
JSON para una lista o un objeto, y uno sin nada detrás hace fallar el paso con
`INVALID_BINDING`, nombrándolo.

Cualquier otro parámetro - un número, una elección, un interruptor, una lista escrita
como JSON - tiene su propio control, y **Data**, a su lado, toma el valor de un paso
anterior en su lugar. **Data** muestra solo los valores alcanzables aquí con un tipo
compatible, agrupados por paso, cada uno con el tipo de valor que contiene, y dice **No
compatible upstream outputs** cuando no hay ninguno.

Es un árbol con búsqueda: los
pasos empiezan plegados, salvo aquellos de los que el campo ya lee o que una plantilla
nombra, y una búsqueda abre las coincidencias. Un campo anidado se abre con su flecha.
La vista previa de un parámetro de texto conserva sus saltos de línea y pliega el texto
largo tras **Show more**. El parámetro muestra entonces lo que
lee - *Run an agent › text* - y **×** vuelve a un valor escrito.

Un parámetro obligatorio sin valor aún es un problema de validación, señalado en el paso
en lugar de rellenarse en silencio con un valor predeterminado. Algunos parámetros
contienen valores estructurados: una lista de filas a la que haces **Add row**, que
reordenas y eliminas, o una elección tipada que cambia el subformulario de debajo. El
diálogo entra en ellos en lugar de mandarte a otra pantalla.

### Condiciones { #conditions }

**Filter a list**, **If** y **Switch** deciden con una condición hecha de filas: un campo
del elemento o del valor, una comprobación - **is equal to**, **is at least**,
**contains**, **is not empty** y las demás - y aquello con lo que se compara. Un número,
`true` y `false` se comparan como tales, todo lo demás como texto. Con varias filas,
**Match all of these** o **any** dice cómo se combinan, y se sugieren los campos que
mostraron la última ejecución o los datos de prueba. La condición se guarda como la
expresión JMESPath que evalúa el paso. **Write it as an expression** la edita como tal, y
una que las filas no pueden mostrar sigue siendo una expresión.

Renombrar una regla de **Switch**, una categoría del clasificador, una rama de error, una rama de **Split** o una
opción de aprobación traslada las conexiones, los enlaces y el quick log que usaban el
nombre anterior, salvo que se reordenen, inserten o borren entradas, o cambien dos
nombres a la vez.

### Nombrar un paso, anotarlo y apagarlo { #naming-noting-and-switching-off-a-step }

Hacer clic en el nombre del paso arriba en su diálogo le da un nombre propio, que se ve en
su tarjeta y donde un paso posterior elige qué leer - dos pasos **Send a message** pasan
a ser *Tell sales* y *Tell support*. Dos pasos no pueden compartir nombre, sin distinguir
mayúsculas.

En **Settings**, **Note** guarda una línea para quien edite el workflow después, marcada
en la tarjeta, y la pestaña lleva un punto en cuanto algo allí cambia.

Apagar allí **Run this step**, o **Switch off** en su menú contextual, deja el paso en el
lienzo, atenuado, y lo salta cuando una ejecución llega a él: no hace nada y entrega lo
que le llegó. Publicar rechaza un trigger o un paso conectado que decide el camino apagados, y un
paso que lee uno apagado, salvo que lo que le llega - por su única conexión de entrada,
desde un paso encendido - tenga el campo leído, que entonces entrega. Los tres se guardan
en el grafo, así que las versiones los conservan.

En un paso apagado, conectado o no, no se comprueban ni las entradas ni los ajustes:
no lee ni unas ni otros. Volver a encenderlo es un cambio que hay que publicar, y la
publicación los comprueba entonces.

Puedes apartar un paso o un grupo de pasos, incluso dentro de un bucle.
Apaga todos los pasos del grupo y desconéctalo de los pasos activos.
Puedes conservar las conexiones internas y los enlaces guardados.
**Test draft** y las ejecuciones del workflow publicado omiten estos pasos,
incluidos **If** y **Combine lists**. No cuentan para el límite de pasos.
Al conectar el grupo a un paso activo, todos sus pasos deben volver a ser
accesibles desde el disparador. Los disparadores, **Loop item** y
**Loop result** deben permanecer activos.


Un paso apagado puede conservar su política de errores y sus enlaces a archivos o tablas, aunque el recurso ya no sea accesible. No los lee; al volver a encenderlo se comprueban de nuevo. Un paso apartado aparece como **Apagado** en la pestaña de pasos del run, sin un registro de ejecución. Conéctalo a un trigger antes de usar **Test step**.

### Los datos de un paso, datos de prueba y probar un paso { #a-steps-data-pinning-and-testing-one-step }

Busca por nombre de campo o ruta en ambos paneles. En **Record** puedes pasar de una fila a
otra para leer los valores completos. Arrastra el control del encabezado para usar toda la
salida o suelta un campo en el punto de inserción del texto. En **Data** y en los
marcadores, `records.0.fields.number` elige una columna de la primera fila.

Para calcular un valor, elige **Expression** junto a **Data**, selecciona el paso de origen
y escribe `records[0].fields.number + 1`. La ruta parte de la salida elegida. El editor
comprueba la sintaxis mientras escribes. En **List records**, elige una columna para ordenar
o escribe su etiqueta única. Si la dejas en blanco se usa `created_at`.

**Test draft** comprueba la rama del disparador elegido. **Test step** comprueba la parte
necesaria para la prueba. Al publicar se sigue comprobando todo el flujo. Si un resultado
supera los 64 000 bytes o el conjunto superaría los 262 144 bytes, revisa los pasos
indicados antes de confirmar. Pueden volver a ejecutarse, incluidas las escrituras. Los
cambios de datos fijados y la desactivación de pasos durante la prueba se aplican en la
próxima ejecución.

Al editar, el diálogo pone los parámetros de un paso entre dos paneles. **Input** muestra
lo que entregó un paso anterior, el más cercano primero; cuando hay más, su encabezado
permite elegir cualquier paso del que este pueda leer. **Output** muestra lo que entregó
el propio paso, ambos de la última ejecución de prueba
iniciada en el editor, o de la más reciente al abrirlo. **Table** dispone los datos en
filas, una lista de registros con una fila por registro. **JSON** los muestra tal cual,
y **Fields** lista cada campo por su ruta con una palabra sencilla para lo que contiene -
text, number, list, ID: las rutas que lee un paso posterior.

Antes de cualquier ejecución, ambos paneles listan igual los campos que entrega un paso,
y también se pueden arrastrar; un paso al que nada lleva dice **Not connected yet**. Una
tabla muestra sus primeras 50 filas hasta que **Show more** despliega el resto, y una
celda recortada a su columna muestra el valor entero al pasar el ratón.

En **Input** y **Output** puedes arrastrar un campo o usar el botón de copia
para copiar una referencia como `{{Manual trigger.payload.thread_id}}`. Pégala
en un parámetro compatible, como el valor de un filtro `eq`. El paso lee el
valor actual en cada ejecución. Puedes usar **Output** en un paso posterior.
Un paso no puede leer su propio resultado. En una lista, copia o arrastra
la celda que quieras. `{{Lookup.records.1.fields.name}}` lee la segunda fila
en el orden actual. Si falta la fila, el valor es `null`. Un campo obligatorio
puede rechazarlo.

Dentro de un valor sin forma
declarada, como los `values` de un mapeo o el `payload` de un trigger, el tipo es el que
mostró la ejecución. **Data** ofrece esos valores a cualquier parámetro, con **Field
inside it** para la ruta. Mantener un campo arrastrado cerca del borde superior o
inferior del formulario lo desplaza, para poder alcanzar un parámetro fuera de la vista.

**Pin step** conserva la salida en el paso, y **Edit pinned data** escribe una como
objeto JSON de 64.000 bytes como máximo. Una ejecución de prueba entrega los datos fijados
en lugar de ejecutar el paso, así que una llamada lenta a un modelo o una
escritura en un sistema real se hace una vez y se reutiliza. Un paso que decide el
camino no se puede fijar, y publicar quita todas las fijaciones: una versión publicada
siempre ejecuta sus pasos. Un icono de chincheta marca la tarjeta, y **Unpin step**
la quita. **Pin step** y **Unpin step** también están en el menú contextual del paso.
Fijar o desfijar no marca el draft como cambiado.

Cuando los ajustes de un paso fijado cambian después de fijarlo, **Edited since pinned**
aparece bajo la tarjeta, en el diálogo del paso y en el popover de fijaciones, porque los
datos fijados pueden ya no coincidir con lo que el paso produciría. No se desfija nada
por ti. Mover el paso, renombrarlo o desactivarlo no cuenta, y las fijaciones hechas antes
de esta comprobación nunca avisan.

**Test step** ejecuta el paso solo, y es el botón principal del panel mientras aún no hay
datos. La ejecución conserva solo el paso y los pasos que llevan a él, y cada uno con
salida conocida, de datos de prueba o de la última ejecución de prueba, la entrega en
lugar de ejecutarse. El resto se ejecuta, y nada después del paso. Un paso que escribe
pregunta primero, porque la prueba escribe de verdad. Un paso dentro de un bucle no se
puede probar solo, porque se ejecuta una vez por elemento, así que prueba el bucle.

Mientras la prueba se ejecuta, el cuadrado junto a **Test step** la detiene. Cuando termina sin
ejecutar el paso - detenida, enviada por otra rama o terminada antes de llegar a él -,
una señal de advertencia ahí indica el motivo. Por la API, `step` en `POST /api/v1/workflow-runs` hace lo mismo.

### Selectores de recursos { #resource-pickers }

Un ajuste que fija un recurso abre un selector en vez de un campo de texto libre, para
que un paso nombre algo real que tu organización tiene:

| Selector | Qué fija |
|---|---|
| **Agent** y **Version** | Un agent, por su avatar y su descripción, y luego una de sus versiones publicadas, con la versión live marcada y la fecha y la nota de cada una, o **Always the live version**. Cambiar el agent borra la versión fijada, porque una versión pertenece a un agent. La tarjeta del paso muestra entonces el avatar del agent y «nombre · v3» o «nombre · live» |
| **Table** y **Columns** | Una [Virtual Table](virtual-tables.md), y luego las columnas que el paso lee — acotadas al esquema actual de esa tabla |
| **Secret** | Un secreto del [vault](secrets.md), por referencia. Un paso guarda la id del secreto, nunca su valor |
| **MCP server** y **Tool** | Uno de los [servidores MCP](mcp.md) de la organización, con la marca de su servicio, y luego una de las herramientas que listó en su última prueba. Elegirlo requiere poder editar el workflow - por rol o por un acceso concedido, como al publicar el paso -, no `mcp:manage`; solo quien gestiona servidores puede probar uno o añadir otro |

Cada selector desambigua filas con el mismo nombre mediante contexto y marca una
referencia cuyo destino ha desaparecido. Los selectores **Agent** y **Secret**
ofrecen además un enlace para crear uno nuevo — siempre, no solo cuando la lista
está vacía — mientras que el selector **Table** no tiene ninguno.

Cuando el esquema de una tabla cambia después de vincular un paso a ella, el editor
mueve el paso al nuevo esquema por sí solo siempre que cada columna que el paso lee
siga existiendo con el mismo tipo - una columna añadida, o un cambio en una que el
paso no lee, no te pide nada. Cuando una columna que lee se eliminó o cambió de
tipo, el paso muestra un problema, y tanto el campo **Table** del paso como la lista
de problemas de la barra de herramientas ofrecen **Update to the current schema**,
que conserva cada columna elegida que aún existe. Después, revisa lo que lee el paso.

También se comprueban los filtros, las columnas de ordenación y los enlaces de valores. Elimina o sustituye los ajustes dependientes que usan columnas cambiadas antes de actualizar el esquema; la actualización conjunta deja esos pasos intactos. Un enlace de valores del registro completo también requiere esta revisión manual.

### Evals de un paso con modelo { #evals-for-a-model-step }

Un paso que responde un modelo - un agente, **Ask a model**, **Classify**, **Extract
data**, **Summarize or translate** o una decisión - tiene una pestaña **Evals**: los
casos que debe resolver y lo que su respuesta debe decir entonces. **Add a case** toma
la entrada con la que se probó el paso por última vez - la entrada de la ejecución y lo
que entregaron los pasos anteriores -, así que prueba el paso una vez primero.

Luego nombra el caso e indica dónde mirar en la respuesta (`text`, `category`, una ruta como
`structured.amount` o nada para toda la salida) y si debe **contener**, **no contener**
o **ser igual** a un valor, sin distinguir mayúsculas ni los espacios alrededor.

**Try** inicia una ejecución de prueba del paso para cada caso, comprobada y facturada
como cualquier otra, y cada caso se marca como superado o no cuando termina su
ejecución, con lo que dijo la respuesta o por qué no la dio. Un caso cuya ejecución no
puede iniciarse - demasiado trabajo en curso, el presupuesto mensual agotado - se marca
como no superado con el motivo. Prueba los casos tras cambiar el prompt, el modelo o
las instrucciones. Un paso admite hasta 50 casos, y probarlos requiere
`workflows:edit`, como probar el borrador.

Estas ejecuciones miden el paso, así que no son el uso de un agente por parte de nadie.
El dashboard suma su coste a los evals, y Activity las muestra en **Improve and evals** y
como runs de prueba. Nadie recibe un aviso por cada ejecución que termina o falla, pero
la petición de una aprobación o de una respuesta sigue llegando. Un agente probado así
no puede llamar a nadie por teléfono. **Test step** sigue siendo el uso de la persona
que lo pulsó.

### Agentes del catálogo { #an-agent-configured-in-the-step }

**Run an agent** selecciona un agente publicado del catálogo y fija su versión publicada actual. Puede elegir una versión anterior, o **Always the live version**. Una versión fijada es inmutable: un workflow publicado sigue ejecutándola. **Always the live version** ejecuta la versión que esté live cuando se ejecuta el paso, la que sirve el entorno predeterminado del agente. Si esa versión no puede ejecutarse, el paso falla con el motivo y nunca recurre a una anterior. La tarjeta del run muestra «live (v4)», la versión que respondió. **Use published version** completa una versión ausente antes de probar. Cree y edite agentes en Agent Builder.

Los grafos antiguos con un agente configurado dentro de un paso siguen ejecutándose. El editor conserva esa configuración hasta que se sustituya deliberadamente por un agente del catálogo. Ya no se crean agentes dentro de workflows. **Max cost (USD)** sigue limitando cada ejecución junto con los demás presupuestos.


### Cuando un paso es lento o falla { #when-a-step-is-slow-or-fails }

En los **Settings** de un paso, **When it is slow or fails** fija su política. **Handle
errors** da al paso un puerto **Error**: un fallo que sus reintentos no resolvieron
sale por él, hacia un paso **Handle error** o lo que conectes, en lugar de hacer
fallar el run. **Tries** es cuántas veces se intenta el paso en total, y **Wait
between tries** y **First wait** fijan la pausa entre intentos. Un paso cuya llamada
no es seguro repetir, como ejecutar un agent, lo dice y nunca se reintenta. **Time
limit** corta una llamada tras esos segundos. Qué hace cada ajuste durante el run
está en la [referencia de nodos](reference/workflow-nodes.md#error-handling).

Un binding a un valor sin forma declarada - el elemento actual de un bucle, el
payload de un trigger - ofrece bajo la fuente un campo **Field inside it**, donde
escribes la ruta dentro de ese valor, como `record_id` o `fields.Email`. El run
comprueba esa ruta cuando el paso se despacha, porque solo el run sabe qué contiene
el valor.

### Quick log { #quick-log }

Un quick log escribe una línea en el log del workflow cada vez que un paso termina en
una ejecución, así que ves lo que hizo un workflow sin abrir cada ejecución. Es un
ajuste del paso. Pasa el cursor sobre una tarjeta y elige **+ Log**: una franja **LOG**
se acopla fuera del lado derecho de la tarjeta, los handles de salida del paso pasan a
su borde exterior y cada salida registrada tiene una barra. Quita el quick log para
dejar de registrar ese paso.

El **mensaje** es una plantilla de 1 a 500 caracteres, por defecto
`{{step}} → {{outcome}}: {{output}}{{error}}`, de modo que una línea muestra lo que el paso
entregó o por qué falló. Puede usar:

| Referencia | Escribe |
|---|---|
| `{{step}}` | El nombre del paso |
| `{{outcome}}` | La salida por la que salió el paso, o `error` |
| `{{output}}`, `{{output.record.id}}` | Toda la salida del paso como JSON compacto, o uno de sus campos |
| `{{input}}`, `{{input.prompt}}` | Con qué se llamó al paso, o uno de sus campos |
| `{{error}}` | El mensaje de error de un paso fallido |
| `{{error.code}}`, `{{error.message}}` | El código o el mensaje del error |

Una ruta suelta como `{{record.id}}` lee la salida, igual que `{{output.record.id}}`. Un
paso cuya salida tiene un campo llamado `output` o `input` lo lee por la raíz, como
`{{output.output}}`. Una referencia que no se resuelve se muestra vacía, y un índice de
lista también: las rutas solo atraviesan objetos. La entrada se conoce cuando el paso
termina o falla en su propio intento; la línea de cierre de un bucle y un resultado que
llegó tarde no tienen entrada, así que `{{input}}` no escribe nada ahí. Una línea se corta
a los 2.000 caracteres.

Escribir `{{` en el mensaje lista `step`, `outcome`, `output`, `input` y `error`; sigue
escribiendo y aparecen los campos del propio paso, cada uno con lo que contiene. **{ }**
junto al mensaje inserta uno de los cinco en el cursor. Una referencia que el paso no puede
tener aparece subrayada.

**Outputs** elige qué resultados escriben una línea. Por defecto lo hace cada salida;
marca menos para registrar solo esas, y quita el quick log para no registrar nada. Un
quick log no se admite en un paso **Loop item** ni **Loop yield**. Ponlo en el propio
paso **For each**: escribe una línea, por su salida `done`, cuando su bucle se cierra.
Un paso sin salidas registra sus fallos.

Los fallos siempre se escriben. Un fallo que ningún puerto `error` encamina se registra
sea cual sea la selección de salidas, porque una ejecución que falló en silencio es
justo para lo que sirve un log. Un fallo encaminado por un puerto `error` sigue el
filtro **Outputs** como cualquier otro resultado.

No se escribe ninguna línea para un paso omitido, desactivado o que nunca empezó, ni
para uno que un [reintento desde el paso fallido](#running-a-workflow) reutilizó en vez
de ejecutar. Un log nunca cambia una ejecución: un mensaje que no se puede escribir se
descarta y la ejecución sigue como habría seguido. Una ejecución de prueba también
escribe líneas, marcadas como de prueba, y la línea de un paso fijado se marca como fijada.

Las líneas se conservan con su ejecución y se eliminan con ella cuando la retención del
historial elimina la ejecución (consulta [Ajustes del workflow](#workflow-settings)). Las
lees en la [página Logs](#the-logs-page) o, por paso, en la vista de la ejecución.

## Conexiones y scope de foreach { #connections-and-foreach-scope }

Dibujas una arista conectando el puerto de salida de un nodo con el puerto de entrada
de otro nodo. El editor rechaza una conexión entre puertos que llevan formas distintas
antes de dibujarla, así que un cable incompatible nunca aterriza en el lienzo, y
dibujar una conexión que ya existe no hace nada.

Una arista fija el orden en que se ejecutan los pasos; no mueve ningún dato. Los valores
que lee un paso son sus **bindings**, descritos en [Configurar un nodo](#configuring-a-node).

Para que un cable no te deje enlazando cada campo a mano, conectar dos puertos que llevan
exactamente la misma forma — la salida de un Echo con la entrada de un Relay, por ejemplo —
también enlaza cada input del destino con el campo del mismo nombre de la fuente. Un campo
que ya habías enlazado se deja como está.

Cuando las formas difieren, o un puerto no lleva datos, una elección se hace igualmente
por ti: un paso que trabaja sobre una lista, conectado tras un paso que entrega
exactamente una - **Filter a list** tras **List records** -, lee esa lista. No se enlaza
nada más, y eliges cada fuente tú mismo con **Data**. Undo (`Ctrl`/`Cmd` + `Z`) deshace la
conexión junto con sus bindings, y borrar una arista más tarde deja sus bindings donde
estaban, así que quítalos o vuelve a enlazarlos en los ajustes del paso.

Para borrar una conexión, selecciónala: haz clic en el cable y se dibuja más grueso y aparece sobre él un botón **Delete connection**. Pulsa el botón, o `Delete` o `Backspace`, y la conexión desaparece, mientras los dos
pasos se quedan. Las conexiones de una versión publicada no se pueden seleccionar, así
que no se pueden borrar.

Un paso **For each** ejecuta su cuerpo una vez por cada elemento de una lista. El
cuerpo no es un documento aparte - es parte del mismo grafo plano, mostrado por su
cuenta. **Edit loop body** en el paso, que dice cuántos pasos contiene el cuerpo,
entra en esa vista, y las migas **Workflow scope** en la esquina del lienzo muestran
dónde estás, desde **Workflow** hasta el bucle que abriste. Cada miga vuelve hacia
fuera.

Un cuerpo empieza en **Loop item** y termina en **Loop result**. Cada paso recuerda
el bucle al que pertenece, así que quitar una conexión nunca saca un paso de un
cuerpo; un paso al que **Loop item** no lleva se señala hasta que lo conectes.
Ninguna conexión va del bucle a su cuerpo ni del cuerpo de vuelta al bucle, que
continúa por **Done** cuando cada elemento ha pasado por el cuerpo. **Loop item** y
**Loop result** solo desaparecen con su bucle: borrar el bucle borra todo su cuerpo,
y copiarlo copia el cuerpo.

El selector de pasos y las fuentes de binding siguen el scope en el que estás, y un paso del cuerpo puede leer cualquier
cosa que se ejecutara antes del bucle. Qué hace el bucle está en la
[referencia de nodos](reference/workflow-nodes.md#loops).

### Ramas paralelas { #parallel-branches }

Cualquier paso puede enviar un puerto de salida a varios pasos, y estos se ejecutan
al mismo tiempo. El paso **Split** hace lo mismo con ramas con nombre y las toma
todas; no tiene condición y no puede encaminar errores. Cuál de las ramas termina
primero no está definido, así que nada debe depender del orden. Dibuja las patas y
únelas donde un paso posterior necesite lo que hicieron.

Un paso con varias conexiones de entrada es un join y no necesita **Merge**. Se
ejecuta cuando cada paso que lleva a él ha terminado, si al menos una de sus
conexiones está activa: una pata que un If no tomó no lo retiene. Se omite si
ninguna conexión está activa y si un paso que lleva a él falló sin camino de error.
Sus bindings solo pueden leer pasos que seguro se ejecutaron antes, así que un join
puede leer cada pata de un grupo paralelo, pero no la rama de un If, que quizá no
se ejecutó.

Un **Merge** tiene el ajuste **Wait for**. **The branch that ran** pasa la salida de
la única rama que llegó a él, y publicar lo rechaza cuando dos de sus entradas
pueden ejecutarse juntas. **All branches** espera a cada entrada y pasa cada una por
nombre como `branches`, de modo que los pasos posteriores leen `branches.<nombre>`;
cada conexión tiene un **Branch name**.

Publicar lo rechaza cuando una entrada puede
no ejecutarse - nombrándola - o cuando solo una puede ejecutarse. Conectar una
segunda pata a un merge elige el ajuste que el grafo necesita, y renombrar una rama
arrastra los pasos que la leen, en un solo deshacer. Los detalles están en la
[referencia de nodos](reference/workflow-nodes.md#logic-if-and-logic-merge).

Publicar rechaza además un grafo con dos pasos **Output**, o dos pasos **Respond to
webhook**, que puedan ejecutarse ambos en un mismo run, y un **Error handler**
alimentado por dos pasos que pueden fallar en el mismo run. Da a cada pata el suyo.

Una rama que falla sin camino de error hace fallar el run. Los pasos que están a su
lado no empiezan nada más, y lo que tenían en marcha se cierra: aprobaciones y
temporizadores pendientes y los runs de agent en que un paso está aparcado. Un paso
que termina después queda registrado como **Finished after the run stopped**, con su
trabajo conservado, y un [reintento](#running-a-workflow) lo reutiliza en lugar de
hacerlo otra vez. El estado del run sigue a sus pasos activos, así que una rama que
espera una aprobación se ve aunque otra siga ejecutándose.

El budget del run se comparte. Cada paso que gasta, y cada workflow que llama, toma
de lo que el límite deja tras el gasto y tras lo que retienen otros pasos en curso,
nunca más que su propio `max_cost_usd`. Un paso que encuentra el resto en manos de
sus vecinos espera y vuelve a preguntar, cada vez algo más tarde, en lugar de recibir
todo el resto. Una reserva termina cuando termina el paso que la tomó.

Los pasos de IA hermanos se
ejecutan a la vez bajo el budget de un run solo si cada uno tiene su propio
`max_cost_usd`: un paso sin él retiene todo el resto, así que sus vecinos esperan hasta
que termine.

Cuántas ramas se ejecutan a la vez lo fija el worker, no el run. No hay límite por
run, así que las ramas de un run pueden ocupar todos los slots de workflow de un
worker, `WORKER_WORKFLOW_CONCURRENCY` (cinco por defecto, véase
[Configuración](configuration.md)), y el resto espera en cola. Un run por el que
alguien espera pasa delante de uno que se inició solo. Una bifurcación ancha en un
run ralentiza por tanto otros runs de ese worker; que sea tan ancha como pida el
trabajo.

## Retroalimentación de validación { #validation-feedback }

El editor comprueba el grafo mientras editas. Antes de probar, los pasos incompletos llevan un indicador neutro y el lienzo muestra **Finish setup**. Abre la lista para saltar a un paso. El resumen junto al lienzo enumera los mismos problemas - atenuados hasta que se intenta una prueba o una publicación, en ámbar después - y al hacer clic en uno se abre su paso. Probar o publicar revela los errores; salir de un campo obligatorio vacío muestra su mensaje inline. La publicación sigue bloqueada hasta resolver todos los problemas de validación.

Los ajustes de un paso se mantienen cortos. Lo que el paso necesita, y lo que ya
estableciste, se ve de inmediato; los ajustes opcionales aún en sus valores
predeterminados esperan tras un botón que los cuenta - **3 more options** -, que los
despliega encima de sí mismo hasta **Fewer options**, y cómo se ejecuta el paso espera
bajo **Settings**.

Un valor obligatorio que aún no has
dado no se señala junto a su campo hasta que dejas ese campo o intentas ejecutar o
publicar: la marca del paso en el lienzo lo dice desde el
principio. Una descripción que solo repite el nombre del campo es una pista sobre el
nombre en lugar de una línea bajo el campo.

Los mensajes nombran el fallo concreto: un input obligatorio sin valor, un input
puesto por más de una fuente, una conexión cuyos puertos llevan formas distintas, un
paso que no se puede alcanzar desde el inicio, un bucle de vuelta a un paso anterior,
un valor que lee un paso que no se ha ejecutado en todos los caminos que llegan aquí,
o una conexión que cruza hacia dentro o hacia fuera del cuerpo de un bucle.

!!! info "La comprobación del editor es una vista previa; la publicación es la autoridad"

    La validación en el editor es un espejo rápido de las reglas que el servidor
    impone. Existe para atrapar un problema mientras lo estás mirando, pero nunca es
    la última palabra: publicar vuelve a ejecutar la validación completa en el
    servidor, y un problema que el editor pasó por alto se muestra de la misma manera,
    contra el nodo o el campo al que pertenece.

## Autoguardado y el banner de conflicto de revisión { #autosave-and-the-revision-conflict-banner }

Tu draft se guarda solo. Una breve pausa después de que dejas de editar escribe el
grafo actual, y el estado bajo el título, tras sus etiquetas, lo refleja — **Unsaved changes**
mientras un guardado está pendiente, **Saving…** mientras se ejecuta, **Saved** una
vez que aterriza, y **Save failed — will retry** si no lo hizo.

Cada guardado se escribe contra la revisión que abriste, así que un draft editado en
dos sitios a la vez no puede sobrescribir en silencio. Cuando eso ocurre, el editor
levanta un banner titulado **Someone else also edited this workflow**: *They saved changes while you were editing. Keep your changes, or load
their version and lose your unsaved edits.* Eliges:

- **Keep my changes** — conserva tu versión y escríbela sobre la guardada en otro sitio.
- **Load their version** — descarta tus ediciones sin guardar y toma el último draft guardado.

## Publicar una versión y el historial de versiones { #publishing-a-version-and-version-history }

Configurar la autoridad de ejecución desatendida requiere una sesión de miembro: publicar un disparador de webhook, programación, tabla, formulario, GitHub, correo o canal, activar su exposición, rotar su secreto o enlace de formulario, cambiar su programación y elegir un workflow de errores. Las claves API de organización pueden publicar workflows manuales, iniciar ejecuciones permitidas y pausar automatizaciones; no pueden conservar la autoridad del usuario que emitió la clave para eventos futuros. En instalaciones preliminares, vuelve a publicar la automatización existente desde una sesión de miembro de confianza; los registros históricos no conservan la procedencia de la clave de publicación.

Los pasos MCP comprueban la visibilidad actual de la conexión, el acceso por grupos y permisos sobre el recurso y `allowed_tools` al publicar y ejecutar. Una lista vacía no permite herramientas. Retirar el acceso después de publicar bloquea la ejecución antes de leer credenciales o contactar con el servidor.

La extracción DOCX procesa el XML del documento como flujo y se detiene en el límite de caracteres configurado, con descompresión y anidamiento limitados. El límite se aplica sin construir todo el árbol del documento.


El historial carga 50 entradas de metadatos cada vez; **More** solicita versiones
anteriores. La API acepta `before` y `limit` (1–100), devolviendo `next_before`
hasta agotar las versiones. Los grafos se cargan al abrir una versión. Una página
fallida puede reintentarse sin perder las entradas ya cargadas.

**Publish** congela el draft actual como una versión inmutable que se ejecuta — una
versión nunca se cambia después de crearse. El diálogo de publicación nombra la versión que crea y toma una
**Release note** opcional que describe qué cambió; si el draft no cambió desde la
versión en vivo, lo dice primero. Si el grafo aún tiene problemas, la
publicación se bloquea con **Fix the problems below before publishing**, así que una
versión que no validaría nunca se crea.

Algunas cosas merecen un vistazo sin ser errores, y un signo ámbar en el paso las marca:
un resultado de **Ask for approval** que no lleva a ninguna parte, o un paso que decide
entre salidas cuando ninguna lleva a ninguna parte. El run simplemente termina ahí. El
diálogo de publicación también las enumera, pero nunca bloquean una prueba ni una
publicación.

Publicar no termina tu edición. El draft sigue existiendo con independencia de
cualquier versión publicada, así que lo sigues editando enseguida. **Versions** en la
cabecera del editor abre cada versión publicada con su release note, la que está en
vivo marcada **Live**. **View** abre
una versión anterior en solo lectura - una versión publicada es de solo lectura, y
para hacer cambios sigues editando el draft.

Para volver a una versión publicada, ábrela con **View** y elige **Restore to
draft**. Tras confirmarlo, el draft toma el grafo de esa versión, y lo que no estaba
publicado en el draft se descarta. La versión en sí no cambia, y no se publica nada
hasta que vuelvas a publicar el draft. Deshacer empieza de nuevo desde el grafo
restaurado. Si alguien cambió el draft desde que lo abriste, la restauración se
rechaza con el mismo banner de conflicto que muestra un guardado, en vez de
descartar su cambio. Restaurar requiere `workflows:edit` sobre el workflow, y un
workflow archivado no se puede restaurar. Cada restauración queda en el
[registro de auditoría](governance.md) como `workflow.version_restored`.

**Compare with draft** en la vista previa de una versión dibuja la versión y el
borrador en un mismo lienzo: cada paso que el borrador añadió, cambió o quitó queda
marcado en su tarjeta, y la lista al lado nombra cada paso cambiado con lo que cambió
en él - un ajuste, una entrada, su nombre, nota o versión, si está apagado y qué hace
cuando va lento o falla. Mover un paso y los datos de prueba fijados no son cambios.
**Show this version** vuelve a la versión sola.

## Ajustes del workflow { #workflow-settings }

**Settings** agrupa tiempos y errores, historial y retención, y límites en secciones desplegables. Las secciones con valores modificados empiezan abiertas. La página de ejecuciones comienza con una tarjeta por workflow - sus últimos 30 días, un cuadro por día, la proporción terminada y la última ejecución - sobre el historial; **Live performance** despliega estadísticas de ejecuciones publicadas. Runs y Logs reúnen los controles secundarios en **Filters**. Un filtro de ejecución rechazado desde un enlace abre automáticamente su campo y su error.

Tanto el historial de todos los workflows como el de uno solo muestran un ID
corto para cada run. Selecciónalo para abrir el run. Usa el botón de copia de
la fila del historial o del encabezado de detalles del run para copiar el UUID completo.

Los resultados inline retenidos comparten límites: `WORKFLOW_RUN_MAX_INLINE_RESULT_BYTES` (64 MiB por ejecución) y `WORKFLOW_ORG_MAX_INLINE_RESULT_BYTES` (1 GiB entre ejecuciones retenidas). Las reservas cuentan resultados compactos, incluidas salidas sintéticas de bucles y posibles copias de resultado, webhook y error. No miden el almacenamiento físico de PostgreSQL ni sustituyen la política global del despliegue. Pequeños registros terminales pueden superar una cuota llena para cerrar la ejecución. `WORKFLOW_INLINE_RESULT_LIMIT` no admite desvíos por rutas de error; conserva costes y no repite efectos automáticamente. El handler puede haber actuado antes del rechazo. Usa referencias de archivos o retención del historial para liberar reservas.

Un agente reanudado conserva el límite más estricto: su techo guardado al pausarse o lo gastado más el presupuesto actual restante del workflow. El gasto de ramas paralelas durante una aprobación no restaura el margen anterior. Cada caso eval consume una unidad de ejecución, también dentro de un lote; los casos sin cuota se registran como rechazados. La primera reserva HTTP se acredita al primer caso.

Las salidas fijadas importan referencias anidadas de archivos después de comprobar el acceso actual. La admisión y la retención comparten el bloqueo de archivos: una importación confirmada protege al productor y la limpieza vuelve a comprobar las referencias tras esperar. Los ejemplos del editor conservan los datos más recientes aunque lleguen respuestas antiguas; pegar conserva notas y los cambios mixtos de notas y pasos se aplican juntos.

La migración `0231_workflow_result_bytes.py` rellena contadores desde JSON existente sin comprimir, de forma conservadora frente a las nuevas reservas compactas. Detén las escrituras de API y workers durante este proceso. Los historiales que exceden la cuota se conservan, pero bloquean nuevos resultados grandes hasta limpiar o aumentar el límite. No se recupera contenido ya eliminado.

Las reservas incluyen la entrada inicial, el snapshot del borrador en modo test y cada payload de reanudación Wait almacenado. Admission y resume reservan antes de escribir o despertar pasos; el rechazo devuelve `WORKFLOW_INLINE_STORAGE_LIMIT` (429). Los enlaces resume autentican antes de leer el cuerpo. La migración `0232_workflow_input_bytes.py` añade los payloads existentes a los contadores sin eliminar resultados ni costes. Detén API y workers durante el backfill; una organización que ya supera el límite debe limpiar historial o ampliar el límite.

Borradores, versiones publicadas e importaciones retenidas protegen sus archivos de la retención. No se puede eliminar un workflow productor mientras otro referencia sus archivos; elimina las referencias o archívalo. Edición, admission, importación y limpieza comparten el bloqueo de ciclo de vida de la organización. La eliminación comprueba dependencias entre runs antes de quitar triggers e intenta desregistrar los hooks GitHub mediante la integración de cuenta; los fallos del proveedor quedan en logs.

Combine by key acepta claves escalares y rechaza listas u objetos sin reintentos. La creación de eval cases serializa el límite y la asignación de posición. El dashboard incluye todos los workflows visibles, incluso más de 500, y un run terminal actualiza archivos independientemente de cuándo llegaron sus pasos.

Las importaciones anidadas se deduplican por ID y se limitan mediante `WORKFLOW_GRAPH_MAX_BINDINGS` antes de validar en la base de datos.

El run de origen se conserva mientras haya un reintento activo u otro run retenido importe uno de sus archivos. Terminar un reintento no invalida archivos que sus pasos aún referencian.

**Settings**, en **More** en la cabecera del editor, guarda con qué se ejecuta un workflow, no lo
que hace. Los ajustes son del workflow, no de una versión: un cambio vale para cada
ejecución iniciada después, y publicar los conserva.

- **Timezone** - en ella se lee la expresión cron de una programación, también con
  el cambio de hora, y en ella escribe un paso **Date & time** que no indica zona
  propia. Una ejecución conserva la fijada al empezar. UTC si no se indica. El campo
  dice qué hora es allí ahora y rechaza una zona que el navegador no conoce.
- **Default deadline** - el plazo que recibe una ejecución cuando lo que la inicia no
  indica ninguno.
- **Error workflow** - un workflow publicado que empieza por **On failure of a
  workflow**, iniciado una vez cuando una ejecución falla. Consulta
  [Cuando otro workflow falla](#when-another-workflow-fails).
- **Keep runs for** y **Keep runs that succeeded** - un barrido diario elimina una
  ejecución y los archivos que guardó tantos días después de que termine, y una
  ejecución con éxito al día siguiente cuando no se conservan las exitosas. Sin
  indicarlo, las ejecuciones se conservan siempre.

**Limits** acotan lo que sus ejecuciones hacen a la vez y gastan, por encima de los
límites propios de cada paso - el techo de coste de un paso de agente entre ellos:

- **Runs under way at once** - una ejecución real iniciada por encima se rechaza con
  `429` hasta que termine una. Al remitente de un webhook o de GitHub se le pide que
  reintente, una programación espera a su siguiente tic, y un evento de tabla o una respuesta de
  formulario por encima se rechaza. Un buzón se vuelve a leer un minuto después, sea cual sea su intervalo, así que
  el mensaje espera a que termine una ejecución - salvo que las que ocupan el límite
  esperen una aprobación: entonces el mensaje se omite para este workflow y el registro
  de auditoría lo anota (`workflow.mail_message_skipped`). Las
  ejecuciones de prueba ni se cuentan ni se retienen.
- **Most one run may spend** - el presupuesto propio de la ejecución, el más estricto
  entre él y el de la versión: una ejecución que lo alcanza se detiene antes de su
  siguiente paso, sin presupuesto.
- **Most its runs may spend a month** - contado sobre el mes natural en UTC,
  ejecuciones de prueba incluidas. Una vez alcanzado, no se inicia ninguna ejecución -
  `402` - hasta que cambie el mes o se suba el presupuesto. La página de ejecuciones
  muestra el gasto del mes frente a él.

Por la API, `PUT /api/v1/workflows/{id}/settings` los reemplaza.

La retención elimina el contenido y los archivos de las ejecuciones, pero
conserva los importes y las fechas de admisión para el cálculo del presupuesto
mensual. Eliminar el historial no repone el presupuesto mensual del workflow.
Los costes eliminados antes de introducir este registro no se pueden reconstruir.

## Ejecutar un workflow { #running-a-workflow }

**Test draft**, en la cabecera del editor, ejecuta el draft al momento, nunca la versión publicada - `Ctrl`/`Cmd` +
`Enter` también -, pidiendo antes los campos que declara un trigger Manual o API. El
run aparece luego en el lienzo mientras ocurre.

Una píldora en la esquina de cada
paso dice en qué punto está - **Pending**, **Starting**, **Running** con un contador
de tiempo en marcha, **Waiting**, **Failed**, **Needs attention**, **Skipped** o **Not
reached** -, y un paso que salió bien muestra cuánto tardó. El cable que entra en un
paso en ejecución se mueve, el camino recorrido se vuelve verde y una rama que el run
no tomó se atenúa. Un paso fallido muestra su error bajo su tarjeta y se sacude una vez.

Una conexión dice cuántos elementos pasaron por ella cuando el paso anterior entregó
una lista, y una barra abajo dice cómo va el run, con **Open run** para su página.
Mientras el run sigue, el cuadrado junto a **Test draft** lo detiene, sin preguntar nada. El
lienzo conserva el run cuando termina, y editar el draft conserva los estados de sus pasos:
un paso editado desde el run, o añadido, no muestra ninguno, y la barra dice **Draft
changed since last run**, aún con **Open run**. Mover una tarjeta, renombrarla o fijar
datos no cuenta como edición.

Cuando un run de prueba falla, la barra ofrece **Continue**. Inicia un run de prueba del
draft actual desde el paso fallido: los pasos anteriores que no has cambiado desde
entonces entregan lo que produjeron en el run fallido, con **Reused**, y el paso fallido
y todo lo posterior se ejecutan. Así arreglas un paso y sigues desde él sin volver a
ejecutar los anteriores.

Los pasos que deciden el camino - una rama, un bucle, una
aprobación, una decisión - se ejecutan de nuevo, así que una aprobación vuelve a
preguntar y una decisión puede tomar otro camino. Un fallo dentro de un bucle continúa
desde el bucle.

Un bucle anterior al paso fallido vuelve a ejecutar todo su cuerpo
para cada elemento, así que un correo, una petición o una escritura en una tabla dentro
de él ocurre otra vez; una edición dentro del cuerpo de un bucle cuenta como una edición
del bucle. **Continue** no se ofrece cuando falló el propio trigger o la entrada del
run contiene un archivo. **Test draft** siempre se ejecuta desde el principio, y **Retry
from failed step** repite la versión del propio run fallido. En la lista de runs, un run
continuado aparece como **Draft (test) · continued from** su paso.

Un paso que esperó y siguió cuenta
un intento, no dos. **Test draft** espera mientras un cambio se sigue
guardando, y dice por qué no puede ejecutarse mientras el draft tenga problemas.

**Runs** en la cabecera del editor, y el icono de runs en la tarjeta de un
workflow, abren sus runs, del más reciente al más antiguo, cada uno con su estado, si
ejecutó el draft o la versión publicada, qué lo inició, cuándo, cuánto duró y cuánto
costó. **Start a run** inicia uno a mano: **Test the draft** ejecuta el draft tal
como está, y **Published version** ejecuta la versión en vivo. Su **Input (JSON)** es
lo que el paso **Input** del workflow entrega como `payload`.

Sobre la lista, **How it ran** resume las ejecuciones reales de los últimos 7, 30 o 90
días: cuántas se ejecutaron y cuántas fallaron, la parte de las terminadas que salió
bien, el tiempo típico y el tiempo en el que terminan 95 de cada 100, y lo que costaron
por día. La tarjeta de coste da también el gasto de este mes, ejecuciones de prueba
incluidas, frente al presupuesto mensual del workflow - en rojo cuando se agota. **By
step** muestra de dónde vinieron el tiempo, el coste y los fallos, primero lo más caro.
Por la API es `GET /api/v1/workflows/{id}/stats?days=30`.

Si el workflow pidió aprobación a una persona en ese periodo, **Approvals** resume cómo
se decidió: **Approved as proposed**, **Edited before approval** con la mediana de la
parte del texto que cambiaron las ediciones, **Rejected**, cuántas solicitudes
**caducaron** y el **Time to decide**, el típico y aquel en el que se decide 95 de cada
100. Una tabla da las mismas cifras para cada paso de aprobación.

La ventana son los mismos días, contados desde que se preguntó a la persona, y las
ejecuciones de prueba se dejan fuera. La proporción aprobada y la proporción aprobada
como se propuso (`acceptance_rate` y `unchanged_rate` en la API; la tarjeta muestra la
segunda) se calculan sobre las solicitudes decididas, aprobadas o rechazadas: una
solicitud que caducó o se canceló con su run nunca se decidió, así que se cuenta pero no
entra en las tasas. Un paso que no se puede editar cuenta como aprobado como se propuso.
Las cifras dicen lo que pasó y no lo juzgan.

Las cifras son por paso y por día, no por tipo de mensaje. Para comparar categorías,
dirige cada una a su propio paso de aprobación.

Cuánto cambió una edición se mide una vez, cuando la persona decide, con el mismo
medidor que [`text.compare`](reference/workflow-nodes.md#text-compare), por caracteres:
`0` cuando aprobó la propuesta tal cual en un paso que se puede editar, hasta `1` cuando
no queda nada de ella. Un paso que no se puede editar, un rechazo y una caducidad no
tienen esa cifra. Una edición decidida antes de que se midieran las aprobaciones tampoco
la tiene y queda fuera de la mediana, en vez de contar como sin cambios; cuando no se
midió ninguna edición del periodo, la tarjeta dice **Change not measured**.

Las mismas cifras llegan por la API en el bloque `approvals` de las estadísticas. Sobre
todos los workflows que ves, en las fechas que elijas, `GET
/api/v1/workflow-approvals/stats?from=2026-10-01&to=2026-10-31` da los totales y los
cinco workflows con más solicitudes, y los muestra la tarjeta **Approval outcomes** del
[dashboard](console.md#the-dashboard).

La tarjeta **Workflows** del dashboard suma lo mismo para cada workflow que puedes
ver, en el periodo al que está ajustado el dashboard: runs, fallos, coste y los cinco
más activos. Encima cuenta los runs que esperan ahora a una persona - una aprobación o
un paso que necesita atención -, empezaran cuando empezaran. Por la API es
`GET /api/v1/workflows/summary?from=2026-10-01&to=2026-10-31`.
Los recuentos por día de las tarjetas de la página de ejecuciones son
`GET /api/v1/workflows/run-days?days=30`.

Un run se abre con su duración, su coste (un gasto por debajo de $0.0001 se muestra como `<$0.0001`, no como cero) y cuántos pasos dio, y luego con el error
con el que terminó, si lo hubo. Junto a ellos está el grafo que ejecutó, dibujado
como el editor dibuja un run: la píldora de cada paso, sus intentos y su error, y los
pasos a los que nunca llegó atenuados. Solo se mueve una página abierta mientras el run
seguía; una abierta después queda quieta. **Open loop body** muestra las iteraciones de un bucle de
la misma manera.

Bajo el grafo, **Timeline** dibuja cada paso como una barra donde corrió de verdad, así
se ve qué se llevó el tiempo; la espera va rayada, un paso reintentado en ámbar y uno
fallido en rojo. Mueve **Moment of the run** para ver el grafo como estaba entonces. En
un run fallido destaca el paso que falló y los demás quedan en segundo plano.

La respuesta del run - su texto, su resultado estructurado, los pasajes en que se
apoyó y cuántos archivos creó, con el JSON en sí bajo **Raw output** - y cada paso
que dio, iteración a iteración, están al lado.

La lista recoge los pasos que empezaron, en el orden en que empezaron. Los fallos
siguen visibles aunque un paso fallara antes de empezar. Los demás pasos que no
empezaron solo se ven en el lienzo; los omitidos aparecen atenuados. Al hacer clic
en la fila de un paso de un bucle se ven su entrada y su salida en esa iteración.

Un run en curso se actualiza cada pocos segundos. **Cancelar run** impide que se ejecuten más pasos y retira el trabajo en cola, como los temporizadores. El trabajo externo ya iniciado puede continuar, incluidos los trabajos en la sandbox. Los detalles del run cancelado muestran los pasos con un resultado pendiente y se actualizan mientras haya un intento en curso. Los pasos cuyo resultado sea incierto siguen visibles.

Cancelar también detiene a un agent que está trabajando. En pocos segundos su worker cancela
el agent y su solicitud MCP en curso, y no empieza ninguna otra solicitud al modelo ni
llamada a una herramienta. Tras un máximo de 30 segundos de limpieza, el paso y el run del
agent se cierran con lo que gastaron.

Para detener solo el agent de un paso y dejar que el
run continúe, elige **Stop agent** en ese paso o llama a
`POST /api/v1/workflow-runs/{id}/steps/{node_run_id}/stop`, con el mismo acceso que **Cancelar run**.
El paso falla con `AGENT_STOPPED` y no se reintenta: se ejecuta su ruta de error o el run
falla. Un agent que terminó antes de que llegara la parada conserva su resultado.

Si la parada interrumpió una llamada que pudo cambiar algo, nadie puede confirmar su efecto.
El paso termina entonces como incierto y no como fallido: requiere atención o, en un run
cancelado, sigue en la lista. AgenticOS no repite la llamada por su cuenta. Comprueba su
efecto antes de reintentar.

En **Archivos** puedes descargar lo que guardó el run, como una página renderizada o la salida de un script.

Cuando un agente de workflow te haga una pregunta, elige **Answer** en
**All** o **Waiting for you** en la [bandeja de entrada](console.md#the-inbox). El
enlace abre el run y pone el foco en el formulario del paso que espera. Si
varios pasos esperan una respuesta, cada uno tiene su propia fila. También se te
avisa: la persona a la que se dirige la pregunta recibe una notificación
**Workflow approvals and questions** que nombra al agente y el workflow y abre el run.

Un run que espera un paso [**Ask for approval**](reference/workflow-nodes.md#human-approval)
aparece en la bandeja de entrada de quien aprueba y en la pestaña **Approvals**
de Activity. Selecciona **Review proposal** para abrir el documento y decidir
desde el cuadro de revisión. Markdown se abre como texto con formato. Si el paso
permite editar, selecciona **Edit** para modificar el Markdown o cambia directamente
una propuesta de texto sin formato. Usa **Restore original** o **Show changes**
antes de aprobar tu versión.

Mientras un run espera a una persona, su página lo indica. En la lista de pasos,
un paso en espera muestra **Waiting for a decision** o **Waiting for an answer**
bajo su tiempo. **Waiting on your decision**, sobre el lienzo, lista lo que puedes
decidir allí: la solicitud de un paso **Ask for approval** o de una escritura con
[**Call an MCP tool**](reference/workflow-nodes.md#mcp-call), y una llamada a
herramienta en la que se detuvo el agente de un paso de agente. Esta última es la
aprobación del propio agente, decidida por las personas que permite su
configuración de aprobaciones, así que también está en la pestaña **Approvals**.
Las preguntas conservan su formulario de respuesta debajo.

El paso pasa entonces `final`, `original` y `edited`, de modo que un paso posterior envía
lo que la persona aprobó. Quien puede decidir pero no está nombrado en el paso ve la propuesta de solo
lectura, y una solicitud decidida con una versión cambiada lleva la insignia
**Edited** en **Decided**.

En el propio run, un paso de aprobación terminado empieza por quién lo decidió y cuándo -
**Approved by** o **Rejected by** la persona y la hora - solo la decisión y la hora cuando
la cuenta ya no existe o quien lee no puede ver los miembros - encima de la salida del paso. Si quien aprobó cambió la propuesta,
**Show changes** compara las dos versiones. Una solicitud que caducó o se canceló con su
run lo dice en su lugar.

Cuando el paso enumera **Ways to approve**, la cola muestra un botón por cada una, con la
etiqueta que escribió su autor, en lugar de **Approve**; **Reject** se queda. Cada forma
es un puerto de salida del paso, así que el workflow sigue por la que pulsó quien
aprueba, y la fila decidida la nombra. Una edición va con el botón que se pulse.


En la lista, una prueba de todo el borrador dice **Draft (test)**, una [prueba de un
paso](#a-steps-data-pinning-and-testing-one-step) **Step test** seguido del nombre del paso, y un run real **Published**.
**Version** puede mostrar solo las pruebas de paso u omitirlas.

Un run iniciado desde la consola o la API HTTP dice **Console or
API**. **Status**, **Version**, **Started by** y **Started** (la última hora, día, semana o 30
días) acotan las ejecuciones, y la lista responde
una página cada vez; cada filtro queda en la dirección, así que una lista filtrada
se puede enlazar. **Runs** en la lista de workflows muestra juntas las ejecuciones de
todos. En la página de una ejecución, hacer clic en un paso muestra su **Input** y su
**Output** de esa ejecución.

Las líneas que escribió el [quick log](#quick-log) de un
paso aparecen debajo del paso.

**Retry from failed step** inicia otra ejecución con la misma versión y la misma entrada. Reutiliza los resultados de los pasos completados y de las llamadas completadas de un bloque Python sin repetir sus escrituras. Un bucle vuelve a ejecutarse y reutiliza los pasos de cada elemento que tuvieron éxito. El enlace de reanudación se genera de nuevo: el enlace anterior no puede reanudar esta ejecución. Un paso reutilizado muestra **Reused**, nunca **Running**, con el tiempo que tardó en el run que lo ejecutó y un enlace a ese run; el resumen del run cuenta los pasos reutilizados. Un paso que entregó datos fijados en un run de prueba muestra **Pinned**.

Un paso **Run an agent** fallido muestra **Open agent run**, que abre el run propio del agente con cada llamada a modelo y a herramienta hasta el fallo, y una **Error reference** para citar al preguntar por él.

**Debug in editor** fija
en los pasos del borrador lo que cada paso fuera de un bucle entregó en esa
ejecución, así que una ejecución de prueba empieza donde estaba aquella. Por la API,
`POST /api/v1/workflow-runs/{id}/retry` reintenta, y `GET /api/v1/workflow-runs`
acepta `status`, `mode`, `triggered_by`, `created_after` y `created_before`.

**Resolve** aparece en un paso que necesita atención mientras su run sigue activo.
Un paso necesita atención cuando pudo haber actuado y nadie vio su final, o cuando
dejó de esperar y nada lo despertará. El diálogo nombra el paso y dice de qué caso se
trata. **Run it again** pone el paso en cola para un nuevo intento en el mismo run, y
en un paso que pudo haber escrito algo avisa de que así puede hacerse dos veces.
**Treat it as failed** es **Take its error route**, donde el paso encamina sus
errores o está en un bucle, o **Fail the run**. Si el paso informó de un resultado
después de que se renunciara a él, **Use that result** continúa desde ese resultado.
Nada más del run se toca, así que los pasos vecinos, las aprobaciones y los
temporizadores siguen.

Solo puede resolver un paso quien inició el run o un editor del workflow, y en un run
de prueba solo un editor puede resolver un paso o reintentar el run. Un run cancelado
solo lo reintenta quien lo inició o un editor, quienes podrían haberlo cancelado.
Por la API se
hace con `POST /api/v1/workflow-runs/{id}/steps/{node_run_id}/rerun` y un `choice`,
y la decisión queda auditada. Un run cancelado o fallido no tiene paso que resolver:
**Retry from failed step** inicia un run nuevo. Un paso que terminó después de que su
run se detuviera se marca como **Finished after the run stopped**, y un reintento lo
reutiliza.

### La página Logs { #the-logs-page }

**Logs**, en **More** en la cabecera del editor, lista lo que los quick logs del
workflow escribieron en sus ejecuciones, las más recientes primero: cuándo, el paso, su
resultado y el mensaje. Acota las líneas por **Step**, **Outcome** y **Written** (la
última hora, día, semana o 30 días), busca en el mensaje. Los runs de prueba aparecen por defecto, porque un log rápido es más
útil al probar: el interruptor **Test runs** junto a la búsqueda los oculta. **Last run
only** muestra las líneas del run más reciente que escribió alguna, y sigue a un run nuevo
cuando empieza. Las alertas cuentan solo runs reales, sea lo que sea lo que muestre la
página. Para ver las líneas de una sola
ejecución, pega su id en **Run** o escribe los primeros caracteres (al menos cuatro);
**Show only this run** en una línea rellena el campo, y **See in Logs** en la página de
una ejecución abre los logs filtrados por esa ejecución. Una línea abre la ejecución que
la escribió. En la vista de la ejecución, las líneas de cada paso están debajo de él, en
el orden en que se escribieron. Una clave de API de la organización con `workflows:view`
también las lee, para las ejecuciones de origen público: consulta [Leer el log de un
workflow](api.md#reading-a-workflows-log).

Las nuevas líneas de Quick Log muestran los nombres predeterminados de los pasos en el idioma del lector, también en el dashboard. El grafo guardado del run identifica los nombres predeterminados, también en las líneas antiguas. Las etiquetas propias y las líneas cuyo grafo guardado ya no identifica el paso conservan su texto guardado.

### Alertas { #log-alerts }

Una alerta avisa a las personas cuando el log registra algo con demasiada frecuencia.
Debajo de la lista, la tarjeta **Alerts** reúne las reglas de un workflow; **Add alert**
abre una nueva. Una regla tiene un nombre y cuenta las líneas que coinciden:

- **Outcomes**: los resultados que cuentan, entre los que escribe el log del paso
  elegido, más `error`. Una línea que salió por varios puertos coincide con cada uno.
- **Step**: un paso, o cualquier paso que registre.
- **Message contains**: palabras opcionales, sin distinguir mayúsculas.
- **Occurrences** y **Within**: al menos esas líneas coincidentes (de 1 a 1000) en 5, 15,
  30 o 60 minutos, 4 horas o un día.

Una regla se dispara como máximo una vez por ventana: tras dispararse, calla durante la
duración de su ventana, luego vuelve a contar desde ese momento, y ninguna línea se cuenta
para dos disparos. Solo cuentan las ejecuciones reales; las líneas de una ejecución de
prueba nunca provocan una alerta. Un workflow tiene hasta 25 reglas, y un interruptor en
cada una la pausa.

**Who is told** es el **propietario** del workflow, con el que empieza una regla nueva,
los **administradores** de la organización o **personas concretas** que elijas; quien ha
dejado la organización se omite. Cada una recibe una notificación en la bandeja y un
correo, según sus propias [preferencias de notificación](governance.md#alerts), y quien ya
no puede ver el workflow deja de verla. La notificación dice cuántas líneas coincidieron y
su enlace abre la página Logs filtrada por el paso y los resultados de la regla.
Una regla con un resultado que el paso
de la versión publicada no tiene aparece marcada en la lista.

Las reglas las ve quien puede ver el workflow; las crea, cambia, pausa y borra quien puede
editarlo, por rol o por un grant sobre él. Las reglas no forman parte de la API pública.

## Iniciar un workflow desde fuera de la consola { #starting-a-workflow-from-outside-the-console }

Un workflow puede tener varios **triggers** independientes, como Manual, Webhook y Schedule. Añadir uno conserva los inicios y conexiones existentes. Cada run elige un inicio y ejecuta solo su rama alcanzable; no espera a otro trigger. Un paso compartido solo puede leer datos disponibles desde todos los inicios que llegan a él. Normaliza las entradas distintas por separado antes de compartir pasos.

Publicar activa todas las entradas desatendidas configuradas con los permisos del miembro que publica. Se admite como máximo un trigger de cada tipo desatendido por workflow. Volver a publicar conserva las direcciones y credenciales de los nodos retenidos y elimina los registros retirados. **Trigger**, en **More**, muestra todos los inicios publicados y sus controles. **Active** en la cabecera pausa o reanuda todos los registros. **Test draft** permite elegir el inicio; la API acepta `entry_node_id`, pero las peticiones reales solo pueden seleccionar Manual/API, nunca una entrada desatendida.

Una versión que empieza por **Manual** o **API request**, o sin ningún trigger, la inicia quien
pueda ejecutarla, como sí mismo: **Start a run** en Runs, la
[API HTTP](api.md#running-a-workflow) o un WebSocket. Cada run se comprueba, factura y
audita como uno iniciado aquí. Esas vías no inician ningún otro trigger, y cada otro
trigger tiene la suya. Un run de prueba del draft acepta cualquier trigger, y **Start
a run** lo abre con una entrada con la forma de ese trigger.

**Manual** es el trigger que una persona inicia con **Test draft**; **API request** es el que llama un sistema, y **Trigger** muestra su endpoint y una petición de ejemplo. Dale a cualquiera de los dos **campos de entrada** y un run pide lo que necesita: **Test draft** y **Start a run** muestran un formulario con una casilla por campo en lugar
del JSON, con el tipo del campo, y una llamada a la API cuya entrada no encaja se
rechaza con los campos que están mal. Consulta
[core.input](reference/workflow-nodes.md#core-input).

Si no hay campos de entrada, el diálogo pide JSON. Un error indica su línea, su columna y
cómo corregirlo, y **Format JSON** ordena lo escrito. Con campos, cada casilla muestra su
tipo. El diálogo empieza con la entrada de tu última prueba. **Keep this input for test
runs** la fija al trigger, de modo que **Test draft** empieza de inmediato con los valores
conservados. Vuelve a preguntar cuando la entrada conservada contiene un archivo o el
servidor la rechaza. **Change test input** en el popover de pasos fijados abre el diálogo
de nuevo.

Para objetos y arrays anidados, configura el `input_schema` opcional de
JSON Schema Draft 2020-12 en **Manual**, **API request** o **Called by a workflow**
en lugar de campos simples. El esquema se guarda con la versión publicada y cada
run debe cumplir el contrato de esa versión antes de empezar. Quien llama por API
o MCP puede inspeccionar ese mismo contrato antes de enviar la entrada. Consulta
[Contratos de entrada con JSON Schema](reference/workflow-nodes.md#json-schema-input-contracts)
para conocer la configuración, las referencias y los errores de validación. Las
entradas existentes de campos simples y los workflows sin contrato conservan su
comportamiento.

### Desde el chat { #from-the-chat }

El selector del chat de quién responde enumera, debajo de los agentes, los workflows
publicados que empiezan por **Chat message**. Con uno elegido, cada mensaje inicia un
run de él, y el trigger pasa a los pasos siguientes el mensaje como `prompt`, con el
`conversation_id` y el `user_id` de quien lo envió. El hilo muestra una tarjeta con el
estado del run y un enlace a sus pasos, y la respuesta del workflow la sigue cuando el
run termina.

La respuesta se escribe en la conversación cuando el run termina, siga el chat abierto
o no, así que al volver a abrir la conversación se lee de nuevo. Un run escribe en la
conversación desde la que se inició y en ninguna otra parte: llegar a cualquier otra
persona requiere un paso HTTP o de notificación en el grafo.

**Open chat** en la cabecera del editor prueba un borrador que empieza con un
mensaje de chat sin salir de él. Cada mensaje enviado en el panel inicia un run de
prueba del borrador con ese mensaje, el run se abre en el lienzo y su respuesta - el
texto del paso Output - aparece bajo el mensaje. Son runs de prueba sin
conversación a la que responder, así que nada del panel llega a un chat real.
**New chat** empieza de nuevo con un id de conversación nuevo.

### Por un WebSocket { #over-a-websocket }

`/api/v1/ws/workflow-runs` inicia un run y transmite sus eventos, o sigue uno que ya
está en marcha. Un cliente que perdió la conexión se reconecta con el cursor del
último evento que vio y retoma exactamente donde lo dejó. Los eventos se escriben
antes de enviarse, así que nada se pierde y nada se ejecuta dos veces. El socket
vuelve a comprobar la sesión y el acceso del miembro antes de cada frame y de cada
lectura del flujo. Los frames están en [La API HTTP](api.md#following-a-run-over-a-websocket).

### Fuentes de webhooks reutilizables { #reusable-webhook-sources }

El selector enlaza a **Fuentes de eventos**, que también está disponible en la barra lateral. Las credenciales de una fuente nueva se seleccionan o crean en Vault: `api_key` visible para la organización para claves de firma y tokens, o `webhook_credentials` para Basic Auth entrante. El workflow conserva solo su vínculo con la fuente; la rotación de credenciales permanece en Vault.

Los pasos **Webhook** nuevos en el editor de workflows empiezan pidiéndote que elijas o crees una fuente de eventos. Puedes guardar el borrador y probarlo con JSON pegado antes de elegir una fuente, pero para publicar debes seleccionar una fuente o elegir expresamente un **endpoint dedicado**. Elige un endpoint dedicado cuando el remitente necesite una respuesta síncrona. Los pasos dedicados existentes conservan su configuración y sus URL.

En un disparador **Webhook**, selecciona una **Fuente de eventos** existente o crea una. Publicar suscribe esa entrada concreta del workflow; las publicaciones posteriores conservan la suscripción cuando no cambian la fuente ni la entrada. Da a los remitentes la URL del webhook de la fuente, no una URL para la entrada del workflow. La fuente guarda las credenciales fuera de la definición del workflow. Las demás rutinas y workflows reciben los mismos eventos autenticados de forma independiente. [Fuentes de eventos](triggers.md#reusable-event-sources) explica la URL, los proveedores, la autenticación, los permisos, las pausas y la retención.

Puedes sustituir una fuente que ya no tienes permiso para usar por otra que sí puedas usar. La suscripción activa cambia al publicar. Fijar una muestra modifica el borrador del workflow y requiere permiso de edición.

Quien pueda consultar las ejecuciones del workflow puede ver en el historial los datos entregados, aunque la fuente sea privada. Compartir el workflow más adelante puede dar acceso a datos de ejecuciones anteriores, pero no permite escuchar la fuente en vivo.

**Escuchar evento** captura el siguiente evento autenticado en la URL activa configurada. La ventana dura dos minutos; las muestras temporales duran diez minutos y respetan el límite de 64 KB para datos fijados. **Los suscriptores activos siguen ejecutándose.** La captura no crea otra ejecución ni cambia las entregas. Pegar JSON de ejemplo es una alternativa; guardar y publicar nunca requieren una muestra.

La muestra del disparador seleccionado sigue siendo `{body, delivery_id}`. Fíjala y usa las vinculaciones de campos y las pruebas de pasos existentes; los nodos siguientes consumen JSON directamente. Con varias entradas, selecciona explícitamente el nodo Webhook adecuado para capturar y fijar.

Probar una rama manual o usar un ejemplo JSON ya fijado no requiere permiso de uso sobre la fuente del webhook. Publicar un flujo que se suscribe a esa fuente y escuchar eventos en directo sí requieren ese permiso.

Una fuente compartida confirma la recepción duradera de forma asíncrona. Publicar rechaza una entrada compartida cuya rama alcanzable contiene **Responder al webhook**. Elige un endpoint dedicado cuando el remitente necesite el estado, las cabeceras o el cuerpo síncronos de ese nodo. Las URL, credenciales, detección de duplicados y respuestas de endpoints dedicados no cambian.

### Un webhook o una programación { #a-webhook-or-a-schedule }

Un trigger **Webhook** recibe su dirección y su **signing secret** la primera vez que
se publica una versión que lo tiene. La publicación muestra el secreto una vez, y las
publicaciones posteriores del mismo nodo conservan ambos; un nodo de webhook borrado y
añadido de nuevo recibe una dirección nueva.

El remitente firma con el secreto el
cuerpo exacto de la petición, HMAC-SHA256 en `X-Signature-256`, y nombra cada entrega
en `X-Delivery-Id`; las cabeceras propias de GitHub también funcionan. El trigger pasa
el JSON de la entrega como `body`, con su `delivery_id`. Un reintento que repite un id
recibe como respuesta el primer run y no inicia nada, porque el id se guarda junto con
el run que admitió, en una sola transacción.

El id no forma parte de lo que firma el remitente, así que la misma solicitud firmada con
otro id en 24 horas también es una copia: recibe como respuesta el primer run y no inicia
nada, la lleve cualquiera de las dos cabeceras de firma. El mismo contenido enviado de
nuevo pasadas 24 horas inicia un run. Un remitente que envía el mismo cuerpo más a menudo a
propósito hace que cada uno sea distinto, con su propio id u hora en el cuerpo, o firma la
hora: con `X-Signature-Timestamp` (segundos Unix) la firma cubre `{timestamp}.{body}` y se
rechaza a más de cinco minutos del reloj del servidor.

Las entregas admitidas antes de guardar resúmenes de firmas conservan la deduplicación por ID de entrega. Esas filas antiguas no permiten reconocer copias firmadas con otro ID; la detección por firma empieza con las entregas guardadas por la nueva versión.

Un trigger **Schedule** se ejecuta cada cierto tiempo, a diario a una hora fija o
según una expresión cron, en la zona horaria del workflow (UTC salvo que sus **Settings** indiquen otra)
y como mucho una vez por minuto, en su tic y no en el siguiente barrido después de él. Su **Input** es
aquello con lo que empieza cada run, pasado como `input` junto al `fired_at` del tic.
Un tic que encuentra el último run aún en marcha se omite en lugar de apilar un
segundo run detrás, y un tic que la cuota de admisión rechaza espera al siguiente.

Los dos se ejecutan como el miembro que publicó la versión, y su acceso se comprueba
de nuevo en cada disparo. Un webhook cuyo miembro ya no puede ejecutar el workflow
rechaza sus entregas, y una programación así se desactiva y queda registrada en el
registro de auditoría. **Pause**, en la hoja **Trigger**, detiene cualquiera de los
dos sin publicar, y **New secret** sustituye el secreto de un webhook; el anterior
deja de verificarse al instante.

El cuerpo de los webhooks se limita durante la transmisión, incluso sin Content-Length.
Las entregas de prueba tienen el límite de datos fijados de 64 KB; las entregas
normales y de GitHub usan `WORKFLOW_RUN_MAX_INPUT_BYTES`. Los estados 204, 205 y
304 responden sin cuerpo, como exige HTTP, conservando las cabeceras permitidas.
La conversión de PDF a imágenes rechaza documentos de más de 2.000 páginas antes
de enumerar sus tamaños, aunque solo se solicite una página.

### Cuando se añade, cambia o borra un registro de una tabla { #when-a-table-record-is-added }

Un trigger **Table record** nombra una tabla, los eventos de registro (`events`) con
los que empieza - añadir, cambiar, borrar - y filtra el registro tal como se añadió o
se cambió, o como era antes de borrarse: desde la consola, la API, un agent o el paso
de tabla de otro workflow. Un cambio solo lo inicia cuando cambió una columna elegida,
si hay columnas de la tabla elegidas.

Pasa el registro: su `record_id`, el `event`, sus `values` por id de columna, los
mismos valores como `fields` por etiqueta, con una elección como la etiqueta de su
opción, `before` y las columnas `changed` en un cambio o un borrado, y el `author_id`
de quien lo hizo. Publicarlo requiere acceso de lectura a la tabla, y nada de antes de
la publicación lo inicia.

Un run iniciado así lleva la cadena de triggers por la que pasó, así que un workflow
que vuelve a escribir en la tabla cuyo trigger lo inició se bloquea en lugar de entrar
en bucle.

**Triggers**, en la propia tabla, enumera los workflows que empiezan por ella, los
pausa y reanuda, y muestra lo que cada uno decidió sobre cada registro. Consulta
[Virtual Tables](virtual-tables.md#triggers).

### Desde un formulario { #from-a-form }

**Test draft** abre una vista previa autenticada para un único trigger Form. La URL incluye el nodo de entrada para separar formularios independientes. El envío inicia una prueba del borrador guardado con las respuestas; abra el run para comprobar el resultado. La vista previa no publica un enlace público. Los lectores pueden ver la página, pero no ejecutar el borrador.

El paso Form muestra los enlaces de prueba y publicado junto a la configuración. **Appearance** controla el acento, la anchura estándar o amplia y el diseño de tarjeta o página sencilla. La vista previa utiliza el mismo renderizador que la página pública. Las descripciones admiten Markdown; los campos, el texto del botón y el mensaje de éxito siguen siendo configurables. Las pruebas pueden ejecutar las acciones del workflow.

Un trigger **Form** da al workflow una página pública: un título, una descripción y
un campo por cada campo que declara, tipado como los de **Manual**, con sus propias
palabras en el botón y tras el envío. Publicar crea la página, y **Trigger** muestra
su enlace para copiarlo o abrirlo. Cualquiera con el enlace la rellena sin iniciar
sesión, y cada respuesta que encaja con los campos inicia una ejecución como el
miembro que publicó el formulario. Los pasos siguientes leen las respuestas como
`payload`, y la página de ejecuciones dice que la inició un formulario.

El enlace es la única credencial de la página y sobrevive a cada publicación del
mismo nodo. **New link** lo sustituye, y el antiguo responde entonces como si no
hubiera formulario; pausar el trigger cierra la página. Las respuestas que no encajan
se señalan en la página y no inician nada, un campo oculto atrapa los scripts, y cada
formulario admite como mucho `RATE_LIMIT_FORM_SUBMISSIONS_PER_MINUTE` respuestas por
minuto. Ver [trigger.form](reference/workflow-nodes.md#trigger-form).

En el trigger Form, **From the form's link** lee el parámetro de la URL que
tiene el nombre del campo. **Filled in from the link** permite que el visitante
edite el valor. **From the link, without a box** lo envía sin mostrar el campo.
Un campo oculto debe ser opcional. El formulario omite los valores ocultos
que no son válidos.

Por ejemplo, `/f/<link>?offer=review&utm_source=newsletter` pasa una oferta
y una etiqueta de campaña. Cualquiera puede editar el enlace. Trata estos
valores como las demás respuestas del visitante.

Una [página publicada](artifacts.md#public-form) puede declarar el formulario y enviarle
valores desde su enlace público o un embed. Sus valores pasan las mismas comprobaciones y
cuentan contra la misma cuota, el run empieza como el mismo miembro y su `source` nombra
la página.

### Desde GitHub { #from-github }

Un trigger **GitHub** inicia el workflow cuando ocurre algo en un repositorio: un
issue, un comentario, un pull request o su revisión, un push, una release o una
ejecución de Actions - lo que nombre **Starts on**, y solo las **actions** listadas,
como `opened`, si se nombra alguna. Publicar le da su propia dirección y su secreto
de firma.

Con **Set up the webhook for me** activado y la cuenta de GitHub de la organización
conectada con permiso para gestionar webhooks, la publicación registra el hook en el
repositorio y lo vuelve a registrar en cada publicación posterior; si no, muestra el
secreto una vez, para pegarlo con la dirección de **Trigger** en **Settings >
Webhooks** del repositorio.

Cada entrega que GitHub firma para ese repositorio, evento y acción inicia una
ejecución como el miembro que publicó el workflow, con `event`, `action`,
`repository`, `sender` y todo el `payload`. Una reentrega responde con su primera
ejecución, y todo lo demás - incluido el `ping` de GitHub - se omite. **New secret**
sustituye el secreto y vuelve a registrar el hook donde la cuenta lo creó. Ver
[trigger.github](reference/workflow-nodes.md#trigger-github).

### Desde un correo { #from-an-email }

Un trigger **Gmail** inicia el workflow cuando llega un mensaje al buzón de Gmail de
la organización - el conectado mediante el portal **Gmail**. El panel del paso dice
si hay un buzón conectado y conecta uno, y la publicación se rechaza hasta que lo
haya. El buzón se lee en la misma consulta que dispara los triggers de Gmail de los agentes, cada minuto, y cada mensaje nuevo que encaja con todos los
filtros puestos - **Subject contains** y **Sender contains**, sin distinguir
mayúsculas, y **Label**, exacto - inicia una ejecución como el miembro que publicó el
workflow.

**Check for new mail every**, en el bloque del buzón del paso, cambia ese ritmo (1, 5, 15, 30 o 60 minutos). Es un ajuste del buzón y vale para todos los triggers de ese buzón.

**Use another account**, en el mismo bloque, vuelve a conectar el buzón con otra cuenta, tras una confirmación. Úselo cuando la cuenta conectada no puede abrir el buzón que leen los triggers, por ejemplo una cuenta de invitado. La cuenta nueva sustituye a la anterior para todos los triggers y pasos de ese portal. Requiere el permiso para gestionar conexiones. Google le pide que elija una cuenta aunque solo tenga una sesión abierta.

**Sender contains** lee la dirección del remitente, nunca el nombre visible:
`@acme.com` coincide exactamente con ese dominio y no con sus subdominios, una
dirección completa coincide con esa dirección y cualquier otro texto con una parte de
la dirección. Con él puesto, el mensaje debe además pasar la comprobación de remitente
autenticado - DMARC superado, o firmado con DKIM por el dominio del remitente -, así
que un `From` que cualquiera puede escribir no inicia una ejecución. Los mensajes con
la etiqueta `SENT`, `DRAFT`, `SPAM` o `TRASH` no son llegadas y no inician nada, salvo
que **Label** nombre una de ellas.

La ejecución recibe `sender`, `to`, `subject`, `text`, `snippet`, `labels` y el
`message_id` del buzón, además del hilo al que pertenece el mensaje: `thread_id`,
`rfc_message_id` (la cabecera `Message-ID`), `in_reply_to`, `references`,
`received_at` y el cuerpo `html`. Los tres campos de cabecera los escribe el
remitente: sirven para enlazar una respuesta con el hilo, pero no prueban quién envió
el mensaje. Un mensaje leído dos veces inicia su ejecución una vez, y uno para el que
la organización aún no tenía sitio se vuelve a leer un minuto después. Ver
[trigger.gmail](reference/workflow-nodes.md#trigger-gmail). Para leer el cuerpo `html`
como texto, enlaces o lo que elige un selector CSS, vincúlalo a
[`html.parse`](reference/workflow-nodes.md#html-parse).

Un trigger **Outlook** hace lo mismo con el buzón de Microsoft 365 de la
organización, conectado a través del portal **Outlook**. Microsoft Graph se lee
carpeta a carpeta, así que el paso nombra el **Folder** que vigila - la bandeja de
entrada si no dice otra - y, para leer un buzón compartido que la cuenta conectada
puede abrir, un **Shared mailbox**. Los filtros son **Subject contains**, **Sender
contains**, **Has attachments**, **Importance** y **Category**.

La primera lectura de
una carpeta empieza en el momento en que se publicó o se encendió por última vez el workflow, así que el
correo que ya está allí no inicia nada.

Nombrar un buzón compartido que el grant de Microsoft de la organización pueda abrir
exige el permiso para gestionar conexiones, como en los triggers de agente de Outlook;
toda publicación que lo nombre lo exige, porque quien publica pasa a ser el miembro
como el que se lee el buzón, y un mensaje que llega a un workflow cuyo publicador
ya no lo tiene no inicia ningún run. Si Outlook dice que la carpeta ya no se puede leer, el
workflow se apaga y el registro de auditoría dice por qué.

Un administrador puede encontrar de antemano los triggers de Outlook que esto
detiene: los que leen un buzón compartido para un publicador que no es owner, admin
ni builder y por tanto no tiene `mcp:manage`. Cada uno necesita que lo vuelva a
publicar alguien que lo tenga, o subir el rol de su publicador. Ejecútalo contra la
base de datos del despliegue:

```sql
SELECT o.name AS organization,
       w.name AS workflow,
       u.email AS publisher,
       m.role AS publisher_role,
       node -> 'config' ->> 'mailbox' AS shared_mailbox
FROM workflow_exposures AS e
JOIN workflow_versions AS v ON v.id = e.workflow_version_id
JOIN workflows AS w ON w.id = e.workflow_id
JOIN organizations AS o ON o.id = e.organization_id
JOIN users AS u ON u.id = e.execution_principal_user_id
LEFT JOIN organization_members AS m
  ON m.organization_id = e.organization_id AND m.user_id = e.execution_principal_user_id
CROSS JOIN LATERAL jsonb_array_elements(v.graph -> 'nodes') AS node
WHERE e.adapter = 'outlook'
  AND e.is_active
  AND (node ->> 'id')::uuid = e.node_instance_id
  AND coalesce(node -> 'config' ->> 'mailbox', '') <> ''
  AND NOT u.is_app_admin
  AND coalesce(m.role, '') NOT IN ('owner', 'admin', 'builder');
```

La ejecución recibe los
mismos campos que una de Gmail, con `labels` con las categorías del mensaje y
`mailbox` con el buzón compartido del que vino. Ver
[trigger.outlook](reference/workflow-nodes.md#trigger-outlook).

Los dos triggers de correo aceptan entrada de fuera: cualquiera puede enviar un
mensaje al buzón, así que enlaza lo que la ejecución hace con él como harías con un
webhook.

Los `attachments` de un mensaje listan el nombre, el tipo declarado y el tamaño de
cada archivo; un buzón lista como máximo 20 por mensaje, y un cuerpo `text` o `html`
se lee hasta 20.000 caracteres. Una ejecución que inició el buzón los guarda como
archivos del run, y cada uno lleva su `file` y `stored: true`. De los adjuntos
listados solo se consideran los 10 primeros, hasta 25 MiB en total, y cada uno debe
caber en el límite de tamaño de subida del chat, en la lista de tipos de archivo
permitidos y en la cuota de almacenamiento de la organización.

Uno que se deja fuera lleva un `reason`: `too_many` (pasados los 10 primeros),
`too_large`, `type_not_allowed`, `quota` o `unreadable` - el buzón respondió 400,
401, 403 o 404 para él, o su grant falta, está apagado o no se puede renovar. Una
ejecución de prueba no lee nada del buzón, así que sus adjuntos son `not_fetched`.
Cuando el buzón falla de una manera que un reintento puede curar, el paso falla con
`MAIL_ATTACHMENT_UNREACHABLE` y se reintenta.

### Desde un mensaje en un canal { #from-a-channel-message }

Un trigger **Channel message** entrega al workflow los mensajes de un bot de Slack,
Mattermost o Telegram. Cada mensaje que el bot habría respondido con su propio
agente - pasó la política de acceso del bot, su remitente fue admitido y, en un
canal, nombró al bot - inicia una ejecución como el miembro que publicó el workflow,
si encaja con **Where** y **Only when the message contains**. Un mensaje que nombra
a un agente por `@handle` sigue llegando a ese agente, y uno que no encaja lo
responde el agente del bot como hasta ahora.

El trigger entrega `text`, `sender` - con el miembro que vinculó, si lo hizo - y el
`channel_id` y el `thread_id` que admite un paso **Send a message** de la misma
plataforma, así que la respuesta llega al hilo del que vino el mensaje.

Los triggers de Slack y
Mattermost entregan un hilo incluso con un mensaje de nivel superior, porque el propio
mensaje lo abre, así que una respuesta enlazada va en el hilo; un trigger de Telegram
entrega un tema solo dentro de un tema de foro.

Un paso **Send a message** añadido después de un trigger **Channel message** empieza
como el bot del trigger, con `channel_id` y `thread_id` enlazados, cuando las
plataformas coinciden. Los mensajes de un bot inician como mucho un workflow, y escuchar a un bot requiere
`channels:manage`, comprobado de nuevo en cada mensaje: si quien lo publicó lo
pierde, responde el propio agente del bot. Una nota de voz llega como su transcripción; los demás adjuntos
no se entregan. Ver
[trigger.channel_message](reference/workflow-nodes.md#trigger-channel-message).

### Cuando otro workflow lo llama { #when-another-workflow-calls-it }

Un disparador **Called by a workflow** crea un workflow que otros ejecutan como paso:
lógica compartida - enriquecer un lead, abrir un ticket - en un solo lugar. Declara sus
campos como **Manual**, y el paso **Run a workflow** de otro workflow, que solo ofrece
workflows publicados así, lo inicia con la entrada que vincula, comprobada antes contra
esos campos.

El paso espera al run que llamó y entrega su `output`, o continúa de inmediato si
**Wait for it to finish** está desactivado. Desde el paso de la página del run que
hizo la llamada puedes abrir el run que inició. En el historial y en los detalles
del run, **Called by** enlaza al run que hizo la llamada directa y muestra el
nombre del workflow y el ID corto del run. Un run activado por un fallo enlaza al
run fallido. Estos enlaces aparecen si puedes abrir el run de origen. Un reintento
enlaza por separado al run que vuelve a intentar.

Se rechaza una llamada si el workflow ya se ejecuta en la cadena o si la cadena
supera los cinco niveles.

Los workflows llamados heredan el presupuesto restante del llamador y el plazo más
cercano. Su gasto cuenta en el total del llamador; `own_cost` muestra solo los cargos
directos para evitar duplicarlos al sumar registros. Con un presupuesto limitado debe
mantenerse la espera hasta finalizar.

Cancelar el llamador, o que agote su presupuesto, cancela cada hijo sin terminar que
llamó y cada uno que estos llamaron, con sus solicitudes de aprobación y preguntas. Un
hijo cuyo paso se está ejecutando en ese momento se detiene antes del siguiente paso,
igual que uno cuyo llamador perdió el acceso. El agent que ejecuta ese paso también se
detiene; otra solicitud externa en curso puede terminar.

Reintentar una llamada reutiliza los pasos exitosos del hijo original con su versión
fijada. Si ese hijo sigue activo, debe terminar o detenerse primero. Los archivos de
salida se importan explícitamente al llamador y el acceso se comprueba al reanudar.

El gráfico diario y las estadísticas por paso del llamador también incluyen los cargos de las ejecuciones llamadas.

La recuperación se detiene si falta la salida de un paso exitoso, se eliminó
la ejecución llamada o su historial de reintentos es cíclico. No repite efectos
para reconstruirlo. La cancelación, el presupuesto agotado y los permisos
revocados del hijo siguen siendo fallos que una rama de error no puede ocultar.

### Desde un agente { #from-an-agent }

Configura nuevas herramientas del agente mediante AgenticOS MCP y selecciona las herramientas necesarias para descubrir workflows, `run_workflow` y leer ejecuciones. Pasa las entradas declaradas del workflow publicado como `fields` y consulta la ejecución hasta que termine. MCP usa los permisos del miembro solicitante y mantiene la aprobación de escrituras. Un agente dentro de un workflow llama a otro mediante un nodo `workflow.run`. Los bindings existentes conservan sus IDs explícitos, límite de espera y permisos para acciones de páginas.

Una ejecución sin un miembro detrás (un visitante de un widget, un embed o una página
alojada, un remitente de canal no vinculado, la entrega de un trigger de eventos de un
agente) no inicia ninguno.

### Desde una app { #from-an-app }

Una [página publicada](artifacts.md#actions) puede iniciar un workflow que su agent ha vinculado
y que arranca desde **Manual** o **API request**. La página solo lo pide. Al miembro que la ve se
le muestra un diálogo con el nombre propio del workflow y cada valor de entrada, y el run empieza
solo cuando confirma. Es suyo: su acceso, su budget y su página de runs, comprobado, facturado y
auditado como uno iniciado desde **Start a run**, y sujeto a la misma cuota de admisión. Un run
sin ningún miembro detrás, o desde una sesión suplantada, no inicia ninguno.

La página de runs dice que un run así lo inició **A page**, y **Started by** filtra por él; por la
API su `triggered_by` es `app`. El run también registra la página y la versión que miraba el
miembro, y un reintento las conserva. La página lee de vuelta solo el estado del run, su respuesta
y la primera línea de un error.

Los pasos leen esa página como `source`, junto a `payload` en la salida del trigger:
`{"kind": "page", "page_id": "...", "version": 3}`, así que un paso la nombra como
`{{Manual.source.page_id}}`. El servidor la escribe a partir de lo que registró el run,
nunca de la entrada de la página, así que una página no puede hacerse pasar por otra. Un run
que no inició ninguna página no tiene `source` (`null`). Un run que una
[página pública envió a su formulario](artifacts.md#public-form) registra su página del
mismo modo.

### Cuando otro workflow falla { #when-another-workflow-fails }

Un disparador **On failure of a workflow** crea un workflow de errores. Elegido como
workflow de errores de otro en sus **Settings**, se inicia una vez por cada ejecución
real de ese workflow que termina en fallo, con el `run_id` de la ejecución, su
`workflow_id` y `workflow_name`, el `step_id` y `step_name` del paso que falló y el
`error` con que terminó. Se ejecuta como el miembro que lo eligió, que aún debe poder
ejecutarlo. Una ejecución de prueba no inicia nada, ni tampoco el fallo de una
ejecución que ya es un workflow de errores, así que un workflow de errores que falla
nunca vuelve a iniciarse.
## Cuando algo sale mal { #when-something-goes-wrong }

**Lo que promete un run.** El resultado de un paso y el envío de los pasos siguientes se
guardan juntos, así que un worker que se detiene entre pasos no pierde nada: otro retoma
el run donde estaba. Un worker que se detiene dentro de un paso deja un intento cuyo
final nadie vio. Un paso que se puede repetir sin riesgo se vuelve a intentar. Una
escritura en una tabla repite su primera escritura a través de su recibo en lugar de
escribir dos veces, y una notificación se envía una vez. Un paso que puede haber
actuado ya en otro sitio y no promete nada más - ejecutar un agent es uno - nunca se
repite por sí solo: el run se detiene como **Needs attention**, para no pagar un modelo
dos veces ni enviar un mensaje dos veces sin que nadie lo decida.

Nada más ocurre exactamente una vez. Una llamada HTTP, una subida o una escritura de
archivo pueden repetirse tras una detención así, de modo que un sistema receptor que no
debe ver una petición dos veces necesita su propia clave de idempotencia. La promesa de
reintento de cada paso está en la [referencia de nodos](reference/workflow-nodes.md).

| Lo que ves | Por qué | Qué hacer |
|---|---|---|
| **Needs attention** | Se interrumpió un paso que pudo haber actuado, o dejó de esperar y nada lo despierta | Comprueba si su efecto ocurrió y resuelve el paso en el run con **Resolve**: ejecutarlo de nuevo, usar un resultado informado tarde, tomar su camino de error o hacer fallar el run. Cancelar el run y luego **Retry from failed step** empieza de cero |
| `PRINCIPAL_REVOKED` | El miembro con el que actúa el run perdió el acceso o su cuenta se desactivó, o se revocó la clave API que inició el run | Que un miembro que pueda ejecutar el workflow lo vuelva a publicar, para que su trigger se ejecute como él |
| `WORKFLOW_TRIGGER_MISMATCH` | El run se pidió por una vía que no es su trigger en vivo: a mano o por la API para un workflow que empieza por un webhook, o en el chat para uno que no empieza por un mensaje del chat | Inícialo como dice su trigger, o prueba el draft, que acepta cualquier trigger |
| `INVALID_BINDING` | Un valor no encajaba en el campo al que estaba enlazado | El error del paso nombra el campo; corrige el enlace o el valor anterior |
| `REVISION_CONFLICT` | Alguien cambió un registro después de que el paso lo leyera | Encamina el error del paso con `error.handle` hacia una lectura nueva |
| El historial de un trigger de tabla dice **Blocked** | El run se habría iniciado a sí mismo de nuevo, o su cadena llegó demasiado hondo | Consulta [Triggers](virtual-tables.md#triggers) |
| Un webhook responde `403` | La firma no coincide con el cuerpo, o el miembro con el que se ejecuta ya no puede ejecutar el workflow | Firma exactamente los bytes enviados con el secreto actual, o que un miembro que pueda ejecutarlo lo vuelva a publicar |

## Teclado y accesibilidad { #keyboard-and-accessibility }

Cada parte del editor tiene una ruta que no necesita puntero. El selector de pasos es una lista que recorres con las flechas y de la que eliges con Enter, cada control de solo icono lleva una etiqueta
hablada, y el lienzo toma el foco de teclado para que puedas tabular por sus pasos y
conexiones. Una conexión se puede hacer desde el teclado: empieza una en un nodo y
luego termínala en un destino compatible.

Los atajos del lienzo se disparan solo mientras el foco está dentro del editor, así
que nunca roban una tecla a un campo en otra parte de la página:

Arrastra con el botón izquierdo para seleccionar objetos. Mantén Mayús al arrastrar para mover la vista; los botones central y derecho también la mueven. `Ctrl`/`Cmd` + `A` selecciona todos los objetos del ámbito actual, incluidas las notas en el nivel principal.

Las ejecuciones observadas muestran un pulso hacia el paso activo y un barrido en el borde de su tarjeta. Un breve barrido al finalizar permite leer ejecuciones rápidas sin cambiar su estado ni sus tiempos reales. Las ejecuciones históricas permanecen quietas; la preferencia del sistema de movimiento reducido desactiva la animación. La duración, el coste y los pasos completados quedan alineados, con la hora de inicio junto al estado.

| Teclas | Hace |
|---|---|
| `Tab` | Abrir el selector de pasos |
| `Ctrl`/`Cmd` + `Enter` | Lanzar una ejecución de prueba del draft, esté donde esté el foco en la página |
| `Ctrl`/`Cmd` + `Z` | Deshacer |
| `Ctrl`/`Cmd` + `Shift` + `Z`, o `Ctrl`/`Cmd` + `Y` | Rehacer |
| `Ctrl`/`Cmd` + `C` | Copiar la selección |
| `Ctrl`/`Cmd` + `X` | Cortar la selección |
| `Ctrl`/`Cmd` + `V` | Pegar, desplazado para no cubrir el original |
| `Delete` o `Backspace` | Borrar la selección |
| `Escape` | Cancelar una conexión en curso |
| `?` | Mostrar estos atajos |

Un pegado obtiene ids nuevas y reasigna los bindings entre los pasos copiados, así que
los pasos pegados leen unos de otros y no de los originales. Cada atajo de edición es
inerte mientras el editor es de solo lectura - una versión publicada, o **View only** -;
`Escape` sigue cancelando una conexión perdida, y `?` sigue mostrando los atajos.

Copiar y pegar tienen cuatro límites:

- **Un paso con bindings lee de donde leía.** Un paso copiado conserva sus bindings.
  Uno que lee de un paso que no copiaste sigue leyendo del original, pero nada conecta
  el paso pegado con él, así que no valida hasta que los conectes. Selecciona ambos
  pasos para copiar el par, y la copia leerá de su propio paso anterior.
- **Una conexión viaja solo con sus dos pasos.** Seleccionar solo una conexión y copiar
  no hace nada.
- **Los atajos pertenecen al lienzo.** Funcionan mientras el foco está en el lienzo, y
  hacer clic en cualquier parte de él — un paso, el lienzo vacío, una conexión — lo
  mantiene ahí. Con el foco en los ajustes de un paso o en el selector de pasos, las teclas son de
  esos campos, así que haz clic en el lienzo antes de pulsarlas.
- **Un pegado solo cae donde la paleta lo pondría.** Dentro de un bucle se rechaza
  pegar un trigger, y también un bucle que, con los bucles que lleva dentro, quedaría
  anidado a más de tres niveles. Se rechaza todo el pegado y el portapapeles lo
  conserva, así que abre el nivel superior, o un bucle menos profundo, y pega ahí.

Los adjuntos de imagen de un agente comparten un límite de 20 MB, comprobado
antes de cargar cada archivo, incluidas referencias repetidas. Los resultados MCP
eliminan cabeceras de autenticación y credenciales del texto y de los datos
anidados. Los nombres se normalizan antes de guardarlos, conservando extensiones
dentro de 255 caracteres. Los campos CSV pueden usar el límite del paso, hasta
50 MB; los rechazos del analizador tienen un tipo explícito.

El bucle mide en SQL los últimos resultados yield y errores no gestionados antes
de cargarlos. `WORKFLOW_FOREACH_MAX_OUTPUT_BYTES` vale 10 MiB por defecto, incluido
el coste de la colección; superarlo produce `FOREACH_OUTPUT_TOO_LARGE`. Para datos
grandes devuelve valores menores o referencias a archivos. La colisión entre una
clave de resumen y un campo de grupo produce `SUMMARY_KEY_COLLISION`.

Las entradas, configuraciones de borrador y resultados fijados deben poder
representarse en JSONB de PostgreSQL. Un resultado no almacenable produce
`INVALID_NODE_OUTPUT`, sin reintento automático y conservando los costes. Una
acción externa puede haberse completado; compruébala antes de repetir el nodo.

Los resultados en línea comparten `WORKFLOW_NODE_MAX_OUTPUT_BYTES` (10 MiB por defecto): resultado del intento, salida y respuesta webhook juntos. El exceso da `NODE_OUTPUT_TOO_LARGE`, conserva costes y no se reintenta automáticamente. Split out comprueba el número expandido (máximo 10 000) antes de copiar y estima conservadoramente los bytes de campos repetidos. El exceso da `SPLIT_OUTPUT_TOO_LARGE`. Para datos mayores, usa referencias a archivos.

Una comprobación previa de los campos del modelo rechaza valores grandes repetidos antes de que la serialización copie el resultado completo.

Los sockets de workflow conservan la identidad y los permisos de la clave de organización en cada frame y consulta del flujo. Una clave de lectura no inicia ejecuciones; las claves no acceden a ejecuciones privadas ni escriben en chats personales. Los workers conservan sus límites; la revocación cierra el flujo en la siguiente consulta.

Las galerías de skills y contexto del agente integrado cargan todas las páginas de metadatos y permiten reintentar errores. Las nuevas entradas de evaluación cumplen los límites JSONB y de bytes de admisión; los casos antiguos demasiado grandes siguen legibles para eliminarlos. Los lotes fallidos de PDF o sandbox eliminan sus archivos anteriores, conservando los existentes. Los scripts fallidos mantienen su registro diagnóstico.

## Resumen { #recap }

- Un workflow es **un draft que editas y una versión publicada e inmutable que se
  ejecuta** — empieza uno desde un trigger o una plantilla, y **Duplicate** copia un
  draft en un workflow nuevo.
- El **selector de pasos** añade pasos - desde **+**, la salida de un paso o un clic derecho; el **lienzo** los conecta y rechaza
  una conexión entre puertos incompatibles.
- Una arista fija el **orden** y los bindings llevan los **valores**; conectar puertos
  de la misma forma crea los bindings por ti.
- Un parámetro es **un valor o datos de un paso** — **Data** los lee de una salida previa
  alcanzable y de tipo compatible, o los mete en un texto.
- El draft **se guarda solo**, y una edición desde dos sitios levanta un banner con
  **Keep my changes** o **Load their version**.
- **Publish** se bloquea mientras un problema persiste y vuelve a validar en el
  servidor; las versiones anteriores quedan visibles en solo lectura, y **Restore to
  draft** vuelve a convertir una de ellas en el draft.
- Cada acción tiene una **ruta de teclado**, y los atajos de edición son inertes en una
  versión publicada de solo lectura o en **View only**.
- Un workflow puede tener varios **triggers** independientes, como Manual, Webhook y Schedule. Añadir uno conserva los inicios y conexiones existentes. Cada run elige un inicio y ejecuta solo su rama alcanzable; no espera a otro trigger. Un paso compartido solo puede leer datos disponibles desde todos los inicios que llegan a él. Normaliza las entradas distintas por separado antes de compartir pasos.
- La **política** de un paso fija sus intentos, su límite de tiempo y si sus fallos
  salen por un puerto **Error**; el cuerpo de un paso **For each** se ejecuta de
  **Loop item** a **Loop result** una vez por elemento.
- **Runs** enumera cada run, **Start a run** prueba el draft o ejecuta la versión
  publicada, y un run muestra su grafo paso a paso tal como ocurrió.

Las nuevas automatizaciones pueden enviarse con `prepare_workflow_draft`: una aprobación crea una tabla privada y el grafo completo de forma atómica. Una validación fallida no deja ninguno de los recursos. `check_workflow_draft` comprueba el grafo y sus referencias sin ejecutar pasos ni solicitar aprobación de escritura, e indica expresamente que las integraciones siguen sin verificar. Las pruebas con acciones requieren aprobación. Las pruebas de horarios aceptan datos sencillos y añaden la fecha del evento y los valores configurados. La página del run distingue las pruebas de estructura de la verificación de integraciones.


### Borradores de seguimiento { #follow-up-drafts }

El diálogo de espera de respuesta también permite preparar un borrador de seguimiento tras el plazo. Elige un modelo existente y un coste máximo por borrador. Al iniciar el flujo, proporciona el contexto para el texto. Solo la rama de plazo tras una comprobación correcta del buzón ejecuta el agente; una respuesta verificada lo omite y un fallo del buzón hace fallar la comprobación. El agente no tiene herramientas. El borrador se guarda en el resultado del flujo y una notificación enlaza allí. Revisa el hilo actual antes de enviar nada. Esta plantilla no crea un borrador en Gmail/Outlook ni envía correo.

Los paquetes de recursos seleccionables también admiten flujos como raíz mediante `/workflows/{id}/export-preview`, `/workflows/{id}/bundle-export` y los endpoints bundle-import. Elige qué definiciones vinculadas copiar, reutilizar u omitir. La importación crea borradores privados sin publicar ni activar disparadores. No transfiere vínculos de archivos subidos ni resultados fijados de ejecuciones. El resultado enumera las rutas omitidas; la publicación sigue comprobando los recursos que faltan. Los delegados requieren seleccionar explícitamente una versión publicada existente del agente asignado. Los flujos de error deben apuntar a un manejador de fallos publicado y accesible; nunca se publican borradores automáticamente. Los ciclos de creación requieren reutilizar un recurso existente u omitir un vínculo.

Los vínculos con columnas seleccionadas se omiten para elegirlas manualmente en el destino; los vínculos de tabla completa usan la versión del esquema de destino.

Los vínculos de acciones Python usan el esquema de recursos de cada acción. Al reutilizar un destino, se sustituyen juntos el ID de tabla y la versión del esquema. Omitir una dependencia de acción elimina su vínculo completo; revisa el código Python antes de publicar. Se rechazan las exportaciones con una selección de columnas concretas: borra la selección antes de exportar y vuelve a elegir las columnas en el destino.

Las suscripciones a fuentes de eventos reutilizables no se transfieren en paquetes de workflows. La exportación e importación eliminan el ID de la fuente, muestran la ruta del vínculo omitido y dejan el paso webhook requiriendo una fuente. Antes de publicar, vuelve a elegir una fuente autorizada en el borrador privado; importar no activa un endpoint dedicado como alternativa.
