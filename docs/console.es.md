---
source_sha: "3eaf4c58f140"
---

**Refresh models** en el catálogo del proveedor vuelve a obtener la lista y conserva la búsqueda y la selección. Junto a los modelos guardados de la organización, vuelve a cargar los perfiles guardados. Actualizar no guarda un modelo ni inicia un agente. Endpoint, clave de Vault, tipo de API y región aparecen según las capacidades del proveedor; las suscripciones personales utilizan los ajustes de su cuenta conectada.

La biblioteca de modelos del chat oculta inicialmente la búsqueda tras la lupa junto a Models y Account o Key. Escape vacía y cierra primero la búsqueda y después el selector. Actualizar y el contador compacto comparten la fila de pestañas; la fuente del catálogo está disponible con el contador y los datos de cuenta permanecen en Account. Los modelos de suscripción guardados restauran el servicio, la cuenta y el modelo concretos en vez de una selección conjunta de suscripciones.

La tabla de suscripciones muestra los dos primeros límites informados en una vista compacta. **Detalles** despliega todas las ventanas, las fechas de restablecimiento y la hora de observación. Las acciones de la cuenta comparten una fila; Desconectar está en el menú de acciones.

El selector conserva el encabezado, las pestañas del proveedor y la búsqueda en su sitio; las listas de modelos y proveedores se desplazan por separado. Los cambios de pestaña del dashboard mantienen su transición breve. Entrar en el dashboard o restaurar el historial no anima todo el panel. El carrusel de avatares sigue disponible junto a una foto subida, con una explicación de que el color corresponde al avatar que aparece cuando la foto no está disponible.

Los títulos, los controles de listas y los encabezados de tablas comparten una jerarquía compacta. Las tablas dentro de listas tienen un marco exterior y conservan la altura de sus filas al cargar. Las tarjetas abren Build incluso cuando Evals requiere atención; su indicador sigue visible. El historial permanece en Actividad, en lugar de encima del Builder. La inspección muestra el motivo registrado del fallo y conserva los eventos completos en secciones desplegables. El chat sitúa el nombre del modelo sobre su proveedor o cuenta personal. Proyectos aparece antes de Build en la navegación; Conocimiento empieza plegado y se abre para su página activa o por elección explícita.

# La consola { #the-console }

Las nuevas propuestas generadas de Inbox incluyen una solicitud de acción lista para enviar, en lugar de una pregunta con el ID del elemento. El trabajo repetido conserva las solicitudes originales y sus fechas locales, días de la semana y zona horaria para basar el horario sugerido en pruebas. Seleccionar una propuesta prepara un borrador editable y nunca lo envía automáticamente. El chat del teléfono muestra dos mensajes iniciales; las pantallas más anchas conservan cuatro.

Los operadores pueden consultar un plan con `agenticos cmd refresh-inbox --organization-id UUID` y añadir `--queue` para encolarlo. Se mantienen el modelo configurado y los presupuestos existentes. Solo se sustituyen propuestas generadas abiertas tras una lectura válida; un error o rechazo las conserva. No se modifican decisiones aceptadas o descartadas, hallazgos, casos vinculados ni aprobaciones. Una decisión tomada durante la generación cancela la sustitución para esa persona.

Los temas predeterminados distinguen el fondo, la barra lateral, las tarjetas y los paneles flotantes. El azul identifica enlaces y foco del teclado; los interruptores activados se llenan con el color del texto. Las etiquetas de navegación usan peso normal y la activa un peso medio. Los resúmenes del Builder muestran modelo, variables, estado de voz y primeros mensajes antes de abrir sus editores. El acceso y la recuperación de cuenta comparten un estilo de título conciso y un panel de marca estático.

Los agregados de uso y gasto del dashboard reutilizan la misma respuesta en memoria para el mismo periodo durante un máximo de 30 minutos. No son contadores en directo: los eventos de ejecución no actualizan estos agregados después de cada ejecución. Una recarga completa del navegador parte de una caché vacía y consulta de nuevo la API.

Lo que la configuración de tu organización aún necesita de ti espera al final de **Inbox**, y el siguiente paso aparece también sobre el cuadro de mensaje de un chat nuevo. Solo se muestra lo que falta y lo que tu rol permite: conectar un modelo, una primera tarea, tu correo o archivos e invitar al equipo.

Cada paso tiene un botón que abre la página adecuada, o un chat con la tarea ya escrita. Un paso hecho desaparece solo; el reloj lo pospone durante el intervalo efectivo de recordatorio de 1, 3 o 7 días (un día de forma predeterminada).

Mientras una configuración guiada siga sin terminar - la tuya, la de la organización o la del despliegue -, volver a ella es el único paso; mientras no haya un modelo conectado, lo es conectarlo. Los pasos de configuración no cuentan como pendientes, ni en la página ni en la navegación.

La finalización y el aplazamiento se guardan en el servidor para tu pertenencia a la organización. Una consulta de progreso pendiente o fallida no presenta la configuración como incompleta.

**Ajustes → Perfil** conserva siempre un enlace manual a la configuración, también cuando los recordatorios están desactivados. No se inicia ningún recorrido automáticamente. En el mismo navegador, el enlace recuerda el último paso permitido para esta cuenta y organización sin guardar valores del formulario.

La aplicación de escritorio se ofrece con un único icono al pie de la barra lateral; la barra contraída no lo muestra. La consola lo solicita después de los datos iniciales de la página. Descartar la invitación la pausa durante catorce días para esta cuenta, en todos sus dispositivos y organizaciones.

La configuración guiada guarda el paso actual y la fecha de actualización en tu pertenencia a la organización. La tabla de miembros indica si no se ha iniciado, está en curso o se ha completado, con un nombre de paso legible. El progreso corresponde a cada pertenencia; completar una organización no completa las demás. Las finalizaciones ya registradas siguen siendo válidas, pero el contenido del perfil nunca implica progreso ni finalización.

Un paso mostrado antes de elegir una organización o unirte a ella no se registra como progreso de pertenencia. El idioma y la apariencia de la cuenta se guardan por separado. En la pestaña Asistente de la organización, Architect y los demás servicios aparecen antes de la página de inicio del chat, cada uno bajo el mismo encabezado de tarjeta que cualquier otra tarjeta de ajustes.

Cada entrada de **Inbox** tiene la misma fila, venga de donde venga: la cara del agente, lo que pide con su origen y hora, el dato que decide, dos botones y un menú **…**. Pulsa la fila para abrir el resto en su sitio; solo hay una entrada abierta a la vez y los botones no se mueven.

En el teléfono los botones están debajo del texto y una solicitud también se puede deslizar. El menú abre la ejecución o rechaza con una nota para el agente. Un paso con varias opciones las muestra en la entrada abierta, y uno con una propuesta la abre para revisarla. Las entradas terminadas muestran cada decisión y permiten recuperar las descartadas.

En el ordenador, el espacio de trabajo ocupa inicialmente el 55% del ancho del chat. Arrastra el separador para ajustar el ancho entre el 35% y el 65%. Su primera página enumera lo que tiene el chat y mantiene un ancho fijo; una aplicación, un dibujo, el navegador o el ordenador se abre desde ella con el ancho que elijas. En el móvil el panel ocupa toda la pantalla.

Fuentes sigue siendo un panel compacto separado. Una cita desplaza solo su lista y conserva la posición de la conversación. Si te desplazas más de media pantalla por encima del mensaje más reciente, una flecha redonda sobre el cuadro de mensaje vuelve a él y sigue de nuevo la conversación.

Las páginas se apoyan en una hoja redondeada junto a la barra lateral. **Nuevo chat** es el botón oscuro en la parte superior de la barra, la página abierta tiene una fila blanca y la bandeja de entrada cuenta lo pendiente en una insignia violeta.

Plegada a su barra de iconos, la navegación conserva las páginas de uso diario - Overview, Inbox, Explore, Chat, Rooms, Projects y Agents - y la página en la que estás. Un único menú **More** reúne todas las demás páginas bajo sus encabezados. Abajo queda tu avatar; la versión que usas, y una más nueva si la hay, están en el menú de tu avatar. La búsqueda, tus proyectos recientes y los ajustes de la barra lateral vuelven al abrirla, y Cmd o Ctrl + K abre la búsqueda en ambas vistas.

La lista de conversaciones de /chat empieza desplegada, con el control para plegarla, el chat nuevo y la búsqueda arriba. Plegarla en su barra se recuerda para tu cuenta en este navegador hasta que vuelvas a desplegarla. Al estrechar la ventana, primero se contrae la lista de conversaciones y después la navegación de la aplicación. Una barra contraída automáticamente se abre como panel superpuesto para conservar espacio para el chat y el workspace. Al ampliar la ventana se restaura la distribución sin cambiar las preferencias guardadas.

/chat también empieza con la navegación de la aplicación en iconos, con cualquier ancho de ventana, y deja el ancho a la conversación. Desplegarla ahí se recuerda solo para el chat; las demás páginas conservan su propio ajuste.

El botón del panel está disponible desde el primer mensaje y abre o cierra un único panel junto al chat. Arriba aparecen quién responde, el modelo y el coste; debajo, el navegador, el ordenador, los elementos visuales, las aplicaciones, las fuentes y los archivos del chat, cada uno solo cuando contiene algo. Al pulsar la cara o el nombre de un agente sobre su respuesta se abre el panel de ese agente.

En una sala empieza por las tareas, las decisiones, los mensajes fijados y los pendientes de enviar. Al abrir un elemento, este sustituye a la lista, y la flecha de su cabecera vuelve a ella. El panel no se abre porque termine una respuesta, sino cuando el agente empieza a usar un navegador, un ordenador o una aplicación. Al pulsar una captura de Computer use se abre el ordenador.

Fijar mantiene el panel Desktop abierto junto al chat; aún puedes cambiar su tamaño o contraerlo. El escritorio de un ordenador local permanece en ese panel entre mensajes mientras su última pantalla esté disponible.

Pulsa la tarjeta de una App en el chat para abrir la vista previa. Vuelve
a pulsarla para cerrar el panel. La tarjeta aparece cuando el agente empieza
a escribir y conserva la versión de esa respuesta. Según tus permisos,
desde el panel puedes ir a editar el borrador actual, leer los comentarios
y compartir la App.

Si el chat contiene varias Apps, pulsa el título sobre la vista previa
para cambiar de App. Una marca indica cuál está abierta. La lista muestra
cada App una sola vez, incluso si el agente aún la está creando. Para ver
la versión de una respuesta anterior, pulsa la tarjeta de esa respuesta.

Pulsa la tarjeta de un archivo en el chat para abrirlo en **Archivos**, junto
a la conversación. Vuelve a pulsarla para cerrar el panel. **Descargar** guarda
el archivo directamente. Los enlaces a archivos que el agente creó en esa
respuesta y las entradas de la lista de archivos modificados se abren en el
mismo panel. La flecha atrás te lleva a la lista de archivos.

**Archivos** muestra las Apps de la conversación en una sección aparte. Elige
una para ver la versión que compartió el agente. El tamaño de la cabecera solo
incluye los archivos de la lista. Si hay varias ubicaciones, pulsa el nombre
bajo el título para cambiar de ubicación.

Files selecciona automáticamente la ubicación predeterminada del servidor cuando aparece por primera vez en la conversación. Si desaparece una ubicación seleccionada previamente, elige otra explícitamente; el panel nunca redirige una ruta de archivo seleccionada a otro origen.

Si Archivos indica que el espacio de trabajo aún no se ha creado o ya no se conserva, lo distingue de un fallo de conexión y no demuestra que nunca hubiera archivos. Los adjuntos de la conversación siguen disponibles. Adjunte y envíe un archivo desde el cuadro de mensaje, o pida al agente que cree uno, para usar el espacio de trabajo; los fallos reales de conexión y archivo siguen siendo explícitos. En el chat, un enlace de archivo con un resultado satisfactorio coincidente de la herramienta abre el visor del espacio de trabajo. Las rutas no verificadas siguen como enlaces normales; un origen privado no disponible no se convierte en enlace.

Al empezar un chat, Inbox es una línea dentro del cuadro de mensaje, encima del texto: primero las aprobaciones pendientes y después hasta tres propuestas, con las urgentes primero. La línea se desliza o desplaza de lado hasta el siguiente elemento; en un ordenador, unas flechas junto al contador aparecen al pasar el puntero. Una propuesta se acepta o se descarta en el sitio, y al seleccionar su título su solicitud de acción pasa al cuadro de mensaje para editarla, sin enviarse. **Review** en una aprobación abre la vista donde se muestran sus argumentos.

En el teléfono, la línea y las sugerencias se apartan mientras el teclado está abierto, y las sugerencias solo aparecen con Inbox vacío; en un ordenador, las sugerencias quedan debajo del cuadro de mensaje y se ocultan al escribir. Tras enviar un mensaje, la línea desaparece de ese chat. **Workspace — projects** es el diseño predeterminado de la lista de conversaciones; `?sidebar=compact` y `?sidebar=comfortable` siguen disponibles para compararlos.

El chat público y el widget integrado aceptan mensajes multilínea: Enter envía, Mayús+Enter añade una línea y la composición IME no envía antes de tiempo. En el chat principal, el público y el widget, leer mensajes anteriores pausa el seguimiento automático. El streaming y los cambios de tamaño conservan esa posición; volver al final o enviar deliberadamente otro mensaje reanuda el seguimiento. Reconectar o cargar el historial no desplaza al lector hacia abajo.

Las ejecuciones y los registros de workflows usan el mismo marco: filtros sobre las filas desplazables y navegación debajo. Las plantillas de workflows siguen el mismo recorrido de categoría a biblioteca que las de agentes. Una prueba con el panel Run confirma allí su inicio en lugar de repetir el éxito en una notificación; los errores siguen siendo explícitos. Los campos de texto de workflows conservan su color al pasar el cursor, con foco y validación visibles.

Las tablas principales ocupan el espacio restante; filtros, encabezados y pie siguen disponibles mientras se desplazan las filas. Las listas locales completas se ordenan antes de dividirse en páginas de 50 registros. El pie permanece en **1 / 1**, con las direcciones no disponibles desactivadas. Las listas del servidor conservan su paginación. Tablas virtuales, chats de proyectos y documentos de conocimiento mantienen la carga incremental y sus cifras reales, sin inventar un total de páginas. Informes integrados y matrices de configuración conservan su diseño.

Las categorías, los iconos y las etiquetas de datasets usan estilos neutros; los errores mantienen su color de aviso. Los ajustes separan la evaluación de la generación y mejora. Cambiar un modelo auxiliar mantiene Guardar y Cancelar en su sitio, desactivados sin cambios, con una explicación estable del modelo alternativo.

Compartir usa los mismos campos, menús y filas compactos que el resto de la consola. Un primer fallo de lectura muestra un error y Reintentar. Un fallo posterior de servicio o red puede conservar las personas ya cargadas; una denegación de autorización o un recurso eliminado oculta las filas de acceso en caché y la edición. Una búsqueda de miembros fallida ofrece su propio reintento en lugar de sugerir que no hay personas.

Apps resuelve los destinos disponibles del recorrido antes del primer paso; el contador excluye los controles ausentes. El último paso visible ofrece Finalizar. La ayuda permanece en la cabecera fija del visor incluso con las demás opciones plegadas.

Cuando un agente crea o cambia algo en la plataforma, su respuesta muestra el objeto como una tarjeta: un agente, una rutina, una tabla, registros, tareas, un workflow, una base de conocimiento, un skill, un proyecto o quién tiene acceso. La tarjeta muestra el estado actual y solo las acciones que puedes realizar. Los registros modificados muestran el valor anterior y el nuevo, y **Deshacer** recupera el anterior; los registros que añadió el agente se quedan. En un chat compartido por enlace, las tarjetas muestran solo el nombre y el tipo de cada objeto.

Lo que un agente ejecuta o consulta también tiene su tarjeta. Una ejecución de workflow muestra sus pasos y el motivo de un fallo, y se puede reintentar desde el paso que falló. Una evaluación compara las dos tasas de acierto y nombra las respuestas cuya mejora o empeoramiento confirmó una repetición. Los costes muestran el mes en curso frente al límite. Si un script de Python imprime líneas `etiqueta: número`, se convierten en barras, con el código a un clic.

Una respuesta de una base de conocimiento muestra el fragmento en el que se apoya junto a su página, y **Ver en el documento** abre el archivo en esa página. La última app de una respuesta funciona en el chat, o en el panel lateral mientras está abierto.

En una pantalla ancha, las tarjetas empiezan con una imagen de lo que contienen: la cara de un agente, las primeras filas de una tabla, los tipos de archivo de una base de conocimiento, los primeros pasos de un workflow. Las aplicaciones empiezan con su propia página. Los proyectos y los datasets empiezan con un dibujo propio. El estado, o el número de documentos o chats, aparece en la esquina; en el móvil estas listas son filas sencillas y un anillo alrededor del avatar o del icono muestra el estado.

Un indicador ámbar pequeño señala lo que requiere atención y permite consultar el motivo al pasar el cursor, enfocar con el teclado o tocar. Las tarjetas de workflow se centran en nombre, descripción, acceso, publicación y acciones existentes; los disparadores, nodos, etiquetas y estadísticas siguen en el editor, los filtros o el historial. Las etiquetas se introducen en un solo campo, conservando el teclado y la prevención de duplicados.

Los catálogos usan espaciado discreto, metadatos neutros y acciones coherentes. Proyectos, bases de conocimiento y datasets conservan acceso, tamaño y vínculos relevantes sin fechas en las tarjetas. Las tarjetas de servidores MCP muestran su estado con un anillo alrededor del icono en lugar de una insignia: gris en uso, ámbar si es un borrador o necesita atención, discontinuo si está archivado o desactivado. Al señalar una tarjeta, el estado aparece en una palabra bajo la imagen, y los lectores de pantalla leen la misma palabra. El borde de las tarjetas se oscurece al señalarlas y se hunden al hacer clic.

Las tablas se abren en su propia página de inicio en lugar de una galería: una lista con un filtro según de quién son, plantillas, tablas fijadas con vista previa en vivo y una lista de cambios recientes; consulta [la página de inicio de Tablas](virtual-tables.md#tables-home).

En Build, Instrucciones tiene su propia superficie de escritura; Modelo y las opciones Variables, Voz y Primeros mensajes comparten un panel con separadores. El modelo principal permanece visible. Thinking y Answer format siguen en los ajustes del modelo; la configuración obligatoria pendiente y los errores de validación siguen accesibles.

En Build, First messages muestra tarjetas con icono, título y mensaje. Abre una tarjeta para editarla. Al guardar un ejemplo editado, los demás ejemplos se conservan en el borrador. Skills, Context y Knowledge search en Toolbox usan listas seleccionables. Los modelos utilizados siguen visibles en una única lista Models. Desactiva las sugerencias para ver más elementos de Inbox en el chat nuevo.

Variables, Voice, First messages, Run reviewers, Approval reviewer, Tool-call judge, Alerts y Tracing empiezan plegados; sus resúmenes muestran la configuración actual. Abre la sección que quieras cambiar. Los ajustes necesarios y los errores de validación siguen accesibles. Model permanece abierto y los enlaces de configuración de Voice abren la pestaña correspondiente.

El editor de instrucciones adapta su altura a la ventana; arrastra su borde inferior para alargarlo. Para un modelo existente, Proveedor y Modelo permanecen visibles; **Configuración de conexión** agrupa endpoint, autorización, API y región. Una configuración obligatoria pendiente o un campo rechazado abre la sección.

Al crear un proyecto, primero eliges nombre, espacio de trabajo y destinatarios. **Instrucciones y valores predeterminados** contiene la descripción, las instrucciones y el agente inicial opcionales. Un error de esos campos abre la sección. En tablas con muchas columnas, **Añadir registro** mantiene visibles los primeros campos, los obligatorios, el contenido de documentos y los valores rellenados desde la cuadrícula. Abre **Más campos** para completar las demás propiedades opcionales.

Organizaciones permite buscar nombres y slugs de las membresías, con el número de coincidencias en la misma barra. Borrar la búsqueda restaura la lista completa de membresías.

La tarjeta AI Architect controla la disponibilidad para la organización sin otra acción del Agent Builder. El modelo, las instrucciones y el conocimiento siguen editándose en Agents.

Los ajustes personales, de organización y de despliegue son una columna de tarjetas enmarcadas con el mismo encabezado: un título, una descripción visible y una acción opcional a la derecha, sin mosaico de icono. Las filas ponen la etiqueta a la izquierda y el control a la derecha. En tarjetas estrechas, los selectores grandes pasan a una fila independiente alineada a la derecha. La acción principal de una página de lista - **Invite teammate**, **New group**, **Add mapping**, **New command**, **Create key** - está a la derecha de su encabezado.

La vista Me está hecha de tarjetas que puedes reordenar. Empieza con lo que espera tu decisión y sigue con tu período, tu día - las rutinas programadas para hoy y tus tareas abiertas de la semana -, tus últimos chats, proyectos y agentes, en qué trabajan esos agentes y lo último que han hecho. Lo que espera y el trabajo en curso desaparecen de la página mientras no contienen nada.

Las partes del dashboard personal cargan por separado y una lectura fallida permite reintentar. El área de trabajo no tiene botón para ampliarla, ni en el teléfono ni en escritorio; cambiar el tamaño de la ventana conserva los campos sin guardar.

Los ajustes de contexto muestran filas compactas con controles de uso por agente. Las descripciones largas ya no estiran los archivos vecinos y el contexto solo inyectado muestra una nota informativa. Availability incluye el logotipo de la plataforma junto al nombre del bot. Al compartir una app aparecen primero el enlace de la página y las personas con acceso; caducidad, versión fija, inserción y contraseña empiezan cerradas en los ajustes del enlace. Las restricciones activas siguen visibles como etiquetas y cerrar las opciones conserva las ediciones.

En teléfonos, el registro de canales usa un selector compacto de plataforma. Cancelar un canal nuevo, una clave nueva de la bóveda o una rotación borra las credenciales introducidas. Los formularios de canales y bóveda bloquean la edición y el cierre durante la escritura; un rechazo conserva los valores para corregirlos y reintentar. La edición de canales y la rotación mantienen sus acciones visibles también en ventanas bajas.

En teléfonos, los archivos de contexto nuevos muestran el editor antes de los detalles opcionales. Details indica el acceso efectivo incluso cerrado; ábrelo para cambiar la descripción o el acceso. Un error en la descripción abre automáticamente la sección para poder corregirlo.

Los formularios de nuevos proyectos, archivos de contexto y datasets preguntan antes de descartar un borrador. Stay lo conserva y Discard lo restablece. Durante la creación se bloquean campos, Cancel, Close y Escape hasta terminar la escritura. Un rechazo conserva los valores y permite volver a editarlos. El código fuente de contexto queda de solo lectura durante la escritura.

Al soltar varios archivos de contexto, cerrar ofrece solo Stay o Discard; usa Create para procesarlos en orden. Los detalles del dataset y los formularios de casos también bloquean campos y cierre al guardar, incluido el cambio formulario/JSON. Guardar sigue accesible en ventanas cortas de teléfono.

Al iniciar sesión MCP, el formulario permanece abierto hasta obtener el destino de consentimiento. Un inicio rechazado conserva los datos para corregirlos y reintentar.

La edición de comandos slash propios pregunta antes de descartar un borrador. Al guardar se bloquean los campos y el cierre hasta recibir respuesta; un rechazo conserva los datos. En teléfonos, las acciones tienen una fila propia y controles táctiles. Un cambio de estado pendiente bloquea acciones incompatibles y la eliminación pide confirmación. Los formularios MCP también bloquean campos y cierre al guardar.

La consola es la aplicación web desde la que se configura todo lo demás de este
sitio. Esta página es el mapa: para qué sirve cada área, y qué página la explica
como es debido.

Al editar los ajustes de un proyecto, el nombre de una organización, el límite de gasto, los valores de voz predeterminados, los periodos de retención, un skill o un archivo de contexto, antes de salir eliges guardar, descartar o quedarte. También se pregunta al cambiar desde un recurso de skill editado a otro archivo. Si se rechaza el guardado, el borrador permanece abierto; **Save file** lo descarta solo cuando el servidor confirma la escritura. El texto añadido mientras se guarda ese recurso sigue sin guardar.

En el teléfono, los documentos de las bases de conocimiento y los miembros de la organización aparecen en filas etiquetadas con acciones visibles. Eliminar un miembro requiere confirmación y un rechazo mantiene el diálogo abierto. Los formularios de creación de KB, procesamiento y proveedor de embeddings bloquean los campos y permanecen abiertos mientras guardan; tras un rechazo pueden editarse y cerrarse de nuevo. Una descarga fallida muestra un error y permite reintentar.

Cambiar la pregunta o el ámbito de la búsqueda de conocimiento borra los resultados anteriores y cancela la solicitud pendiente. Una respuesta tardía no puede reemplazar los resultados de una búsqueda más reciente.

El chat público permite escribir mientras se conecta, pero habilita Send solo cuando se abre el WebSocket actual. Una conversación nueva espera a su propia conexión; un clic anticipado no puede perder la primera pregunta sin indicarlo.

Si buscas una pantalla concreta, el camino más rápido es el **"?"** de la
cabecera de cada página — reproduce el recorrido guiado de esa página, y una
página cuya cabecera no lleva "?" no tiene recorrido que reproducir. El chat no
tiene cabecera: sus consejos están en los ajustes del chat, los deslizadores junto
al micrófono.

Las listas de recursos, incluidas Inbox y Routines, ocupan la altura restante de la página incluso cuando están vacías. Las plantillas de Routines siguen en el formulario de creación, sin un panel de ideas aparte.

El chat usa retratos de agentes más grandes y sin marcos. En el chat principal, el control Files flota sobre el historial y permanece en su sitio al abrir y cerrar el panel. Los chats integrados lo conservan en el cuadro de mensaje. La animación respeta la preferencia de movimiento reducido. Los ajustes del chat muestran primero el modelo actual. **Change model** abre el formulario del proveedor y del modelo ya rellenados; el cambio solo se aplica al confirmarlo. Las tarjetas de adjuntos aparecen sobre el cuadro de mensaje sin otro panel con sombra.

Las introducciones de páginas y explicaciones de ajustes están en el icono de información junto al encabezado. Los resúmenes actuales y avisos de acciones destructivas siguen visibles.

En Agentes, Skills, Context y el historial, **Filtros** despliega opciones adicionales en cualquier tamaño de pantalla e indica cuántos filtros están activos. Cada filtro es una fila con su valor actual y sus opciones se abren junto al menú.

Las tarjetas de agentes muestran publicación y acceso directamente. Las tarjetas de Skills y Context mantienen visibles la vista previa, el resumen, **Used by** con retratos y **Add to an agent**. Categoría y destinatarios están junto a la acción. Para borrar un skill o archivo de contexto, abre su editor y el menú de tres puntos junto a **Share**; se requiere confirmación y permiso de edición.

Los nombres, la navegación y los valores de formularios usan texto destacado; los
metadatos siguen en segundo plano. Las acciones principales tienen un relleno neutro
de alto contraste. Glass conserva el material nativo, pero el contenido, las tarjetas
y los menús usan superficies más opacas para leer.

Las pestañas de organización, agentes y proyectos tienen iconos. Las filas de
presupuesto muestran retratos de agentes.

Un botón dibujado solo con un icono dice su nombre en una información emergente al señalarlo o al llegar a él con el teclado. El ⓘ junto al título de una página se abre al dejar el puntero encima y sigue abierto al hacer clic; Resumen, Ajustes y Administración explican ahí para qué sirve la página.

Los retratos generados son el blob de la landing: un cuerpo suave con un brillo y dos ojos en cápsula, algo distinto en cada persona y cada agente - más achatado, más alto o mirando hacia otro lado -, en uno de seis pasteles de atardecer (o el color elegido en el menú del agente), sobre un disco teñido de ese color: claro en el tema claro y oscuro en el oscuro.

Las caras inactivas parpadean y miran alrededor al señalar cualquier punto de su tarjeta o fila, y los agentes que trabajan se mueven solos y miran hacia arriba al pensar. Las personas y organizaciones sin foto muestran sus iniciales; una persona, en el color elegido en su perfil.

La cara de un chat vacío y de la página «no encontrada» sigue el puntero con los ojos y da un salto al hacer clic. Acoplado al borde, el lanzador del asistente asoma lo justo para enseñar un ojo. Nada de esto se mueve con el movimiento reducido.

Los agentes incrustados llevan la misma cara. Las imágenes subidas se conservan. Los nuevos agentes iniciales usan la misma familia visual; las imágenes almacenadas existentes no se sustituyen automáticamente.

Los ajustes del chat muestran Browser y Work on antes de Permissions. Las
notificaciones de la conversación y las conexiones de cuentas quedan debajo de los
permisos.

Los ajustes del chat tienen un encabezado fijo y un botón de cierre sobre el contenido desplazable. Los iconos de información explican el modelo, Browser, Work on y los modos de permisos cuando se solicitan; la explicación del modo seleccionado permanece visible. En **Knowledge bases → Integrations**, los paneles compactos de integraciones y conexiones de servicio se ajustan al contenido, con explicaciones en los iconos de información.

Los agentes de una conversación se ordenan por su último mensaje o ejecución principal, del más reciente al más antiguo. La barra de chat contraída mantiene los avatares a tamaño completo, superpone hasta tres y oculta a los participantes más antiguos; la lista completa sigue disponible en la ayuda emergente. Hasta que se identifique a un participante de la conversación, la barra lateral muestra un círculo neutro en el lugar del avatar.

Cuando **Approve everything** no está disponible, los ajustes del chat distinguen entre la falta de permiso para decidir aprobaciones y una política de la organización que desactiva el consentimiento permanente. Quien puede decidir aprobaciones recibe un enlace a **Presupuesto y aprobaciones** para cambiar esa política expresamente. El chat nunca modifica la política de la organización automáticamente.

El área de mensaje muestra el modo de aprobación activo junto al agente en cualquier anchura, de modo que las aprobaciones quedan a la vista y no tras un menú. Ábrelo para cambiar el modo guardado antes de enviar. Se aplican los mismos permisos y la política de la organización que en Chat controls. Las llamadas aprobadas automáticamente conservan sus registros de auditoría aprobados; solo las llamadas realmente pendientes muestran controles para decidir.

En el teléfono, los diálogos se abren como hojas desde abajo a todo el ancho, con un tirador arriba, y no enfocan ningún campo de texto al abrirse, así que el teclado no aparece hasta que tocas uno. Los encabezados compactos muestran título y acciones en una línea cuando caben. La descripción de Context se abre desde la barra del editor.

La opción de compartir se abre junto al borde inferior del teléfono y se ajusta al espacio disponible sobre el teclado. El encabezado permanece visible mientras se desplaza el contenido. La lista móvil permite editar títulos en su sitio; compartir sustituye el contenido de la lista y **Atrás** la restaura. La búsqueda sustituye temporalmente la lista. Escape cancela primero la edición del título antes de cerrar la lista.

Los botones mantienen en el teléfono su tamaño de escritorio y un anillo invisible de 44 px alrededor de cada uno recibe el toque; los campos y selectores miden 40 px de alto y el texto de entrada usa 16 px. La búsqueda de comandos mantiene visibles el campo y el botón de cierre al desplazar los resultados.

Los campos de búsqueda de los catálogos siguen visibles y editables mientras cargan las listas; los filtros escritos se conservan. Mientras Inbox y las sugerencias cargan en un chat nuevo, ambos muestran esqueletos de su tamaño final, y un Inbox vacío u oculto conserva el espacio de su línea encima del cuadro de mensaje, de modo que el saludo y el cuadro de mensaje no se mueven.

En el teléfono, las acciones principales siguen visibles y los comandos secundarios se despliegan con **Más acciones de la página**, el último botón de la fila. Las descripciones largas de página se recortan a dos líneas, el período del dashboard pasa a ser un botón de calendario en la fila de pestañas y las filas de tabla pierden la columna de selección múltiple, pero conservan el control que abre un registro.

Inbox y el formato de tabla usan selectores. Los ajustes personales y la administración abren en el teléfono un menú con descripciones breves.

Los archivos de proyecto o workspace se abren en un visor a pantalla completa; la flecha vuelve a las carpetas. El editor de pasos del workflow muestra un panel elegido: ajustes, entrada o salida. Cambiar de panel conserva las ediciones; en escritorio siguen uno al lado del otro.

Los campos Markdown y los editores de archivos se quedan en la página y no tienen una vista ampliada aparte; una nota larga en el lienzo del workflow se desplaza dentro de su tarjeta. La descripción y la categoría de un skill pueden desplegarse encima del editor. El cuadro del chat ocupa menos espacio y limita los borradores largos según la altura disponible. Al abrir la navegación, el foco se sitúa en el panel; Tab sigue permitiendo acceder a sus controles. En el teléfono, el lienzo del workflow se abre con todo el flujo a la vista y empieza con el minimapa oculto.

En teléfonos, los editores de skills y contexto mantienen plegadas la descripción, la categoría y la gestión de archivos mientras se escribe. Un botón alterna entre código y vista previa. Apps ofrece botones flotantes para volver y abrir opciones; estas muestran el título, la versión, el tema y los controles para compartir.

Los encabezados utilizan el espaciado del diseño que los rodea sin duplicarlo. Las tarjetas, las filas de la barra lateral, las pestañas y los estados vacíos tienen un espaciado más compacto en escritorio; los controles conservan áreas táctiles mayores.

Los botones secundarios y los filtros comparten un relleno más visible, etiquetas con contraste y estados claros al pasar el cursor, pulsar o abrir un menú. El selector de modelo del chat utiliza el mismo estilo.

Los ajustes personales usan pestañas horizontales en el escritorio y un menú de secciones en el teléfono. Las explicaciones se abren desde los botones de información; los requisitos de los campos, los errores de validación y las advertencias de eliminación siguen visibles. Cuenta contiene los cambios de contraseña y las sesiones activas.

Los títulos encabezan la lista de chats, con los nombres de los agentes y la actividad debajo. Búsqueda, filtros, el tablero y Nuevo chat comparten la cabecera. Las acciones de una fila aparecen sobre su final mientras el puntero está encima o tiene el foco, así que, si no, el título ocupa todo el ancho. Los filtros de la cabecera se abren debajo del botón. Plegada a su barra, la lista solo conserva **Nuevo chat** sobre las caras; la búsqueda, los filtros y el tablero vuelven al abrirla. El saludo del chat principal muestra el agente activo.

Si queda espacio en la lista de conversaciones, se abren grupos de fechas anteriores hasta llenar el panel. Los grupos de proyectos también respetan las decisiones guardadas: un grupo contraído manualmente permanece cerrado hasta que lo abras, incluso al cambiar la conversación activa.

Los campos del perfil comparten fila cuando hay espacio.

Las páginas de ajustes guardan mediante una sola barra fijada al pie de la columna de ajustes mientras haya algo sin guardar - **Unsaved changes**, **Discard** y **Save** - y ausente en caso contrario. En una página con varios formularios, como Perfil o IA y servicios, **Save** guarda los modificados uno tras otro y se detiene en el primero rechazado, que conserva su borrador. Los controles que se aplican al cambiarlos nunca llegan a la barra. La clave APNs, **Update password**, el editor de comandos de barra, el catálogo de la consola y los editores de roles conservan sus propios botones.

Cada tarjeta de capacidad tiene una zona para abrir los ajustes y un interruptor independiente para activarla. Los ejemplos aparecen detrás del icono de información en los ajustes, sin repetir la ilustración de la galería.

Los diálogos de categorías de plantillas se ajustan al contenido; elegir un sector de agentes o habilidades abre la biblioteca más amplia. En el teléfono, los estilos se muestran en filas compactas con miniaturas.

Las instrucciones de agentes y proyectos tienen una barra compacta con título, ayuda y código/vista previa. Las variables de prompt empiezan plegadas con un resumen de la configuración; abrir y cerrar la sección conserva el borrador. Los editores de texto y archivos conservan márgenes uniformes en el teléfono. Los campos de texto usan allí una letra mayor sin ampliar los campos de escritorio.

En el teléfono, enfocar el mensaje activa una fila compacta de escritura con adjuntos y envío. La selección del agente y la entrada de voz siguen disponibles en **+**. La bienvenida y las sugerencias de conexiones se ocultan al escribir; los menús de autocompletado se ajustan a la altura disponible. El diseño permanece estable al pasar del texto a Enviar.

Cada acción explícita **New chat** vuelve a enfocar el editor, incluso desde un borrador vacío; recibir un identificador de conversación mientras se escribe no solicita el foco.

Al entrar en el chat principal, el campo recibe el foco en cuanto permite escribir, incluso si el botón de navegación lo conservaba durante la conexión. Un control utilizado deliberadamente mientras se conecta mantiene el foco.

En el teléfono, toque **Responder** debajo de la última respuesta o mantenga pulsado el espacio junto a un mensaje para abrir sus acciones. Consulte [Reacciones y acciones de los mensajes](#reactions). En el escritorio, sitúe el puntero sobre un mensaje para ver sus acciones.

La vista previa de HTML carga las imágenes con rutas relativas desde la carpeta del archivo HTML con tus permisos actuales. Si falta una imagen, el resto de la página sigue visible.

Las importaciones CSS, imágenes y fuentes se resuelven respecto a su hoja de estilo mediante el mismo acceso autorizado. Las vistas previas permiten cuatro niveles anidados, 64 recursos, 8 MiB de entrada y 16 MiB de salida expandida. Los enlaces conservan su conversación o carpeta local original, registrada en la cronología del turno. Cambiar Work on no los redirige. Los turnos antiguos sin origen registrado no reciben enlaces inferidos. Abrir un archivo local sigue requiriendo su permiso nativo vigente.

Los metadatos de enlaces guardan solo un identificador opaco del origen para los turnos locales. La relación con la carpeta permanece en el equipo que inició el turno, limitada a su cuenta y organización; otros participantes y equipos no pueden resolver esos enlaces. Los orígenes antiguos con una ruta local se omiten al leer turnos guardados.

**Visual map** en el editor de agentes ajusta toda la configuración al abrirse y al cambiar el tamaño del área. **Reset view** vuelve a ajustarla tras desplazarla o ampliarla. Los grupos grandes muestran seis elementos y el número restante; selecciona un grupo para consultar la lista completa con desplazamiento. El minimapa de workflows muestra todo el grafo y permite cambiar de zona sin modificar el zoom.

El panel de pruebas del editor puede ocupar todo el espacio de trabajo sin reiniciar la conversación ni el texto sin enviar. Comparar dos versiones abre este espacio automáticamente; el botón de pantalla completa o Escape devuelve al editor. Los selectores de versión tienen su propia fila para mantener accesibles los controles en paneles estrechos. En el teléfono, los botones de versión alternan entre los chats comparados; ambas conversaciones siguen funcionando y conservan sus borradores. El prompt compartido sigue llegando a ambas a la vez.

Eliminar un solo elemento de una lista, como un documento, un chat, una rutina o un comentario, no pide confirmación. Su fila se convierte durante cuatro segundos en **Deshacer** (Undo) y la eliminación se envía después, o de inmediato si cierra la página. Las eliminaciones de mayor alcance, como una organización, un agente, un miembro o una clave del almacén, siguen pidiendo confirmación.

La navegación conserva los diseños compartidos sin fundidos ni animaciones de entrada en secciones estáticas de ajustes. La barra superior de progreso cubre también la navegación iniciada por botones de acción. El subrayado de las pestañas se mueve entre sus etiquetas reales; el movimiento reducido lo mantiene estático. Los widgets esperan la disposición guardada y las páginas con permisos esperan su lectura. Las listas administrativas empiezan cargando, sin afirmar que están vacías. Los filtros de grupos y autores de Apps reservan espacio durante la carga.

En el móvil, los mensajes enviados se detienen debajo de los botones flotantes del chat para mantener visible el avatar del usuario. El inicio de la conversación y el espacio reservado para la respuesta usan la misma separación; los chats de escritorio e integrados conservan un margen menor.

Los agentes predeterminados terminan una solicitud puntual sin mantener abierta la respuesta con una pregunta sobre automatización opcional. Las preguntas resuelven decisiones necesarias para la tarea actual o una automatización solicitada o aceptada. Las tarjetas opcionales de configuración siguen siendo propuestas que no bloquean la finalización.

El botón compacto bajo una respuesta alterna Sources junto a la conversación y ocupa todo el ancho en el móvil. Pulsarlo otra vez cierra el panel; elegir otra respuesta cambia sus fuentes. Las citas abren el panel y enfocan el fragmento citado. Las tarjetas del navegador también alternan su panel lateral; elegir una pestaña dentro del panel lo mantiene abierto. Files y Sources comparten el área lateral: abrir uno sustituye al otro. Las fuentes web muestran el favicon del sitio, solicitado sin Referer, o un logotipo conocido; aparece un globo si el icono no está disponible. Las fuentes de conocimiento conservan sus iconos de archivo y el visor del documento original.

Los enlaces web de las respuestas usan la misma política de favicon, sin depender de conexiones MCP. Los iconos de sitios desconocidos pasan por el proxy del mismo origen de la consola y el servicio fijo de iconos de DuckDuckGo. Este solo recibe el nombre de host, nunca las cookies o la dirección IP del lector, la ruta ni los parámetros de URL. El proxy rechaza redirecciones, contenido no rasterizado e iconos de más de 64 KiB; el tiempo límite es de tres segundos. Si falta el icono o no está disponible, aparece un globo. Las vistas inertes de transcripciones no cargan imágenes remotas ni iconos de sitios desconocidos.

Una ejecución fallida muestra el error separado de la respuesta y fuera de las herramientas plegadas, incluso después de recargar la conversación. El filtro de contenido del proveedor tiene una explicación explícita; las respuestas originales del proveedor y los errores históricos desconocidos no se copian a transcripciones compartidas. El trabajo parcial sigue disponible y no se presenta como terminado.

Los adjuntos permanecen dentro del cuadro de mensaje en una fila desplazable. Las imágenes seguras muestran una miniatura local durante la carga; un indicador giratorio señala las cargas pendientes sin inventar porcentajes. Los subrayados de pestañas y las selecciones segmentadas se deslizan entre opciones; con movimiento reducido, cambian de inmediato.

En el editor del chat, escribe `-`, `*` o `1.` seguido de un espacio. **Mayús+Enter** continúa la lista. **Tab** y **Mayús+Tab** cambian la sangría. En un elemento vacío, **Retroceso** o **Mayús+Enter** termina la lista. **Enter** envía el mensaje en Markdown. Para ver la sintaxis resaltada mientras escribes, inicia un bloque de código con tres acentos graves y el nombre del lenguaje, por ejemplo `python`.

Sin destinatario, el botón de envío permanece desactivado y puedes seguir editando. Elige un agente o un flujo de trabajo para enviar el borrador. En el editor vacío, **Cmd+Z** o **Ctrl+Z** recupera el último texto borrado de ese chat. Los archivos ya enviados se quedan en el mensaje original.

Si la lista de agentes no carga, abre el selector y vuelve a intentarlo. Si falla la actualización, se conserva tu selección. Las preguntas respondidas muestran las etiquetas elegidas. Las respuestas largas se ajustan al ancho de la tarjeta.

Los chats nuevos muestran hasta cuatro sugerencias del agente activo debajo del editor, o dos por encima en el teléfono. Al seleccionar una, se añade al borrador editable. Al escribir se ocultan sin mover el editor; borrar el borrador las restaura. La indicación fija de comandos `/` y recursos `@` sigue visible al enfocar el campo vacío. Confirmar un carácter con IME no envía el mensaje.

Quienes solo pueden decidir sobre sus propias llamadas de la plataforma acceden a ellas desde la bandeja. La bandeja y las aprobaciones reutilizan inmediatamente los datos almacenados en caché al navegar: se consideran recientes durante 30 segundos y se conservan durante 30 minutos sin uso. Si falla la actualización, los elementos guardados siguen en la línea del chat nuevo con una marca para reintentar. Cambiar de cuenta u organización sigue vaciando la caché.

El chat principal tiene un cuadro de mensaje ancho. La biblioteca muestra primero los proveedores conectados, con logotipos y nombres que empiezan en mayúscula, con una única lista Models y una pestaña separada para la cuenta o clave. Pulsar un modelo lo selecciona directamente. Las credenciales que falten se añaden mediante los formularios existentes de Vault dentro del selector, incluidas las credenciales de varios campos. Se conservan los permisos y la validación de modelos. El micrófono y el envío cambian suavemente al escribir.

La búsqueda de conversaciones revisa títulos y texto indexado de mensajes, incluidos los chats archivados que puedes leer. Los resultados muestran fragmentos de texto, coincidencias resaltadas y el número de mensajes coincidentes. Usa las flechas y Enter para abrir un resultado. Los errores ofrecen reintentar en lugar de simular una lista vacía.

## Experiencia de la consola { #console-experience }

Los administradores de la instalación eligen la disponibilidad en **menú de cuenta → Admin → Deployment → Identity**. Los administradores de la organización establecen valores iniciales en sus **AI & services**. Cada miembro puede cambiarlos en **Ajustes → Perfil**, solo para el espacio actual. **Vista previa de la bandeja**, **Sugerencias de mensajes**, **Saludo** e **Indicaciones de funciones** son independientes. Un elemento desactivado para toda la instalación sigue sin estar disponible; los miembros sí pueden cambiar los valores predeterminados de su organización. El tema, el estilo y el idioma siguen siendo de toda la cuenta.

Ocultar la vista previa no retira la bandeja completa ni la cola de aprobaciones. Las indicaciones de funciones abarcan textos generales de descubrimiento y la indicación de `/` y `@`; las etiquetas esenciales y las ayudas siguen disponibles. Estos ajustes cambian la presentación, no los permisos de recursos ni el comportamiento del agente.

Los **Recordatorios de configuración** siguen la misma jerarquía: disponibilidad de la instalación, valores de la organización y preferencias personales. Elige si aparecen y si el aplazamiento dura 1, 3 o 7 días. El valor predeterminado es un día. El servidor calcula cuándo pueden volver para esta pertenencia; no crea un programa de notificaciones ni una tarea correcta. El enlace manual de configuración del Perfil permanece cuando los recordatorios están desactivados.

Los ajustes de instalación también ofrecen una fecha opcional de **Caducidad del anuncio**. Después del plazo el servidor deja de devolverlo, y las páginas abiertas lo reciben mediante su consulta periódica de avisos. El **Fin previsto del mantenimiento** solo es informativo: nunca vuelve a abrir la aplicación automáticamente. Un administrador termina el mantenimiento expresamente. Los campos muestran la zona horaria del dispositivo y guardan instantes con zona horaria en UTC.

La administración se abre desde el menú de cuenta. Sus ajustes usan pestañas comunes y conservan borradores al cambiar de sección. Memorias y Notas llenan el espacio restante, desplazan sus propias filas y mantienen el pie **1 / 1**. El Architect normal usa la misma familia de retratos generados que otros agentes; las imágenes personales subidas se conservan. Las vistas de la bandeja comparten el diseño de filas, y al arrastrar Kanban se ve la tarjeta real. Los últimos pasos de configuración mantienen el mismo diseño de título, formulario e ilustración; continuar un perfil sin cambios no anuncia que se haya guardado.

### Navegación y sugerencias del producto { #console-presentation }

En **Admin → Deployment → Identidad → Disponibilidad de la consola**, el operador elige la navegación y las sugerencias opcionales que pueden ofrecer las organizaciones. En **IA y servicios → Consola por rol**, la organización elige un rol integrado, prepara su navegación, revisa la vista previa y guarda. **Asistente sencillo** selecciona Chat, Inbox, Proyectos y Documentos. Es una plantilla opcional, no un nuevo valor predeterminado para las cuentas existentes.

En el editor de roles, **Buscar → Ajustes** controla si la búsqueda de comandos muestra las páginas de ajustes personales. **Asistente sencillo** deja esta opción desactivada. Los miembros pueden seguir abriendo Ajustes desde su menú de cuenta.

Los miembros pueden reducir esa selección en **Ajustes → Perfil → Mi navegación**. Su editor reúne **Usar**, **Construir** y **Administrar** en una sola elección sobre la lista: los roles por los que pregunta el paso de rol del onboarding, con la misma navegación. **Usar** conserva Vista general, Chat, Inbox, Proyectos, Apps y Documentos. **Construir** es el valor predeterminado de la organización: la selección heredada, que sigue a la organización y al despliegue cuando cambian. **Administrar**, disponible para quien tiene los ajustes de la organización, guarda cada página que ofrece la organización como lista propia.

El editor no tiene vista previa propia: el resultado es la barra lateral de al lado. Enumera las secciones en una columna, de arriba abajo como la barra lateral que edita, deja en el pie solo Descartar y Guardar, y se abre como hoja inferior en el teléfono.

**Knowledge**, **Monitoring** y **Connections** empiezan plegadas bajo sus encabezados; un encabezado abre o pliega sus páginas, y la sección con la página en la que estás siempre está abierta. Una selección vacía oculta intencionadamente todas las entradas principales. Las páginas que la organización ofrece pero la selección oculta quedan a un clic en **Más**, la última fila de la barra lateral: se abre junto a la barra lateral y solo enumera páginas que la persona puede abrir, bajo los encabezados de la barra lateral completa, en la barra plegada es un icono con su nombre en la información emergente, aparece también en el panel del teléfono y desaparece cuando no hay nada oculto.

Los borradores de navegación requieren **Guardar** y avisan antes de salir con cambios pendientes. Los ajustes de cuenta, el cambio de organización y el acceso del administrador siguen disponibles. Ocultar una página no revoca permisos: una persona autorizada aún puede abrir su URL. La comprobación normal de permisos se aplica después del filtro de presentación.

La vista previa del rol filtra la navegación según el rol elegido y los permisos propios del administrador. **Abrir vista previa de la consola** muestra también las tarjetas permitidas del dashboard, las restricciones de los catálogos y la visibilidad de los avisos. Usa el borrador actual de navegación y los valores del rol guardados, antes de las preferencias personales. Las tarjetas son marcadores: la vista previa no suplanta a nadie ni carga datos privados. Las cifras de catálogo son límites máximos antes de comprobar entradas conectadas/instaladas y permisos, no totales actuales.

**Sugerencias del producto** controla por separado la invitación de escritorio y las sugerencias automáticas de versiones e instalación móvil, en los niveles de despliegue, organización y miembro. Las preferencias personales no superan las restricciones superiores. Los avisos de mantenimiento, disponibilidad y seguridad mantienen su comportamiento; ocultar la invitación no desactiva una aplicación instalada.

### Catálogos y paneles por rol { #console-catalogs }

**Consola para cada rol** también controla las galerías MCP y de Skills. Se pueden ofrecer todas las entradas disponibles, una lista explícita o solo servidores conectados por la organización / Skills instalados visibles. Los límites de la organización se aplican a roles sin gestión del catálogo; quienes lo gestionan siguen sujetos a los límites del despliegue y personales. Cada miembro puede restringir sus galerías en **Ajustes → Perfil → Catálogos**. Una lista vacía no ofrece entradas de forma intencionada.

Los límites del catálogo cambian el descubrimiento, no los permisos de herramientas. Las cuentas existentes accesibles siguen gestionándose en **Conectadas**, y los enlaces de agentes publicados conservan sus controles de acceso. El servidor filtra antes de contar y paginar. Un Skill privado de otra persona nunca se anuncia como copia instalada a quien no puede verlo. Al actualizar la política de la consola se invalidan los resultados de galería almacenados.

Para el **Panel predeterminado** de un rol, primero organiza y guarda tu panel personal y después cópialo en los ajustes del rol. Revisa la vista previa de la disposición sin datos y guarda por separado. Antes de compartir se deben quitar los filtros fijados a una persona o agente, para no distribuir identificadores privados mediante los ajustes de la organización. Se conservan anchos, secciones y opciones compatibles; no se copian vectores ni datos de widgets.

La disposición configurada del rol pasa a ser su página inicial. Una disposición personal guardada tiene prioridad, incluso si está vacía intencionadamente. Restablecerla vuelve a heredar la del rol. Sin una configuración del rol se mantiene la página inicial estándar. Los permisos de widgets se comprueban al final para cada persona. Un fallo al leer la disposición o política muestra error y reintento en lugar de otra disposición durante la carga.

### Costes en el chat { #chat-cost-visibility }

**Costes del chat** sigue una jerarquía más estricta: disponibilidad del despliegue → audiencia de la organización → elección personal. El despliegue puede ocultar costes en todo el chat. En **IA y servicios** de la organización, elige **Todos** (predeterminado), **Personas con acceso a gastos** (`budgets:manage` o `runs:view`) o **Nadie en el chat**. En **Ajustes → Perfil**, los miembros pueden ocultarlos para sí mismos, pero no superar una restricción superior.

La regla cubre precios de respuestas, costes de delegaciones, totales de conversaciones y porcentajes de budget, incluidos historiales guardados, streams reconectados, chats compartidos y continuaciones Q&A. Los metadatos financieros ocultos se omiten de la respuesta del chat; los datos de tokens y contexto siguen disponibles. No se reescriben respuestas del agente ni contenidos arbitrarios de herramientas. La contabilidad y los límites de budget permanecen iguales. Los costes de Activity y del panel conservan sus permisos actuales.

## El dashboard { #the-dashboard }

La página de inicio responde a "qué está pasando" sin abrir cinco páginas. Es una
cuadrícula de tarjetas que ordenas tú.

Existen sesenta y seis tarjetas. No las verás todas: **cada tarjeta está protegida por el
permiso que necesitan sus datos**, así que una tarjeta que no puedes leer nunca se monta y
sus consultas nunca se lanzan. Tus propias notificaciones, más abajo, solo necesitan que
hayas iniciado sesión.

Las pestañas de arriba dicen de quién es el dashboard, y ofrecen solo las vistas que puedes
abrir. Todos empiezan en **Me**:

| Vista | Muestra |
| --- | --- |
| **Me** | Lo que te espera, con su respuesta en la fila; las tareas y eventos de hoy; tus últimos resultados, chats, agents, apps y tablas; tus propios números |
| **Organization** | Runs, resultados y costes en un gráfico, lo que requiere atención, los agents y personas con más runs, costes, cuándo trabajan los agents, dónde empieza el trabajo, apps y tablas recientes |
| **Group** | Lo mismo para los miembros de un [grupo](departments.md). El grupo se elige junto a las pestañas |
| **Deployment** | Solo para un [administrador del despliegue](permissions.md): trabajos en segundo plano, servicios, las organizaciones más activas y totales de todas |

**Waiting for you** reúne aprobaciones de herramientas, preguntas, pasos de workflow y
sugerencias. Respondes en la propia fila, y **Undo** retira la respuesta durante unos
segundos. Una llamada con pocos valores cortos los muestra en una línea; si es más larga,
muestra la solicitud completa antes de poder aprobarla. La tarjeta respeta los mismos permisos
que [Inbox](governance.md#approvals).

**Today** marca tus tareas como hechas y añade otras; una tarea marcada se queda en su
sitio, así que un segundo clic la recupera.

### Antes de que haya datos { #dashboard-start }

Mientras no hayas ejecutado nada, **Me** se abre con **Get started**: empezar un chat, contar
a los agents sobre ti, conectar un servicio, configurar una rutina, crear un agent. Cada paso
se marca a partir de lo que existe, se haya hecho donde se haya hecho, y solo ves los pasos
que puedes dar. **Hide** guarda la tarjeta. Al lado hay agents para probar y un consejo cada
vez; un consejo cerrado queda oculto en ese navegador. Una organización o un grupo donde
nadie ha ejecutado nada lo dice una vez y muestra lo que ya está listo.

Una tarjeta con pocas filas conserva su tamaño: muestra lo que hay, el siguiente paso que
puedes dar y un contorno donde aparecerá el resto. Una tarjeta sin datos en el periodo ofrece
uno más largo. Una tarjeta que no se pudo leer lo dice y ofrece **Try again**; un fallo nunca
se muestra como una tarjeta vacía.

### Tarjetas del catálogo { #dashboard-catalog }

El resto espera en **Customize → Add widget**, en grupos con búsqueda: entre otras,
integraciones, canales, rutinas, sincronización de conocimiento, departamentos, miembros,
sandboxes y las tarjetas de calidad.

**Los runs de estas tarjetas son el trabajo que hicieron los agents**: chats y llamadas a
la API, y también rutinas, vigilancias, columnas de tabla y pasos de workflow. Los evals
no cuentan. Tampoco el trabajo de la plataforma (**Platform work**): lo que la
plataforma hace por las personas por su cuenta, como preparar sugerencias nocturnas,
ordenar su memoria y proponer preguntas de seguimiento, y las revisiones de una vigilancia
que no encontraron nada. Ambos cuestan dinero igualmente, así que **Spend** los nombra
junto a las demás partes de la factura. Sus barras muestran lo que cobró cada proveedor de
modelos por todo lo del periodo salvo la indexación, también por los evals y el trabajo de
la plataforma. Para la organización y para un grupo son los importes de **Activity → Spend →
By provider**.

**What is this?**, en la tarjeta y en **Spend** de Activity, explica cada parte: qué es, qué la
inicia y dónde verla o limitarla. Los importes tienen dos decimales, y cuatro solo por
debajo de un centavo.

El trabajo de la plataforma que falla no aparece entre los fallos recientes y no hace que
un agent necesite atención: para verlo, elige **Show them** en **Activity**. En **Me**, los
runs son los que iniciaste tú, y el coste es todo lo que se hizo en tu nombre.

La línea bajo el saludo de **Me** dice cuántas veces iniciaste agents tú. Los runs que
empezaron automáticamente en tu nombre, como los de tus rutinas y seguimientos, se cuentan
aparte. Con `runs:view`, **See all** abre unos y otros en **Activity**.

**Un enlace de una tarjeta a Activity abre los runs que la tarjeta contó**, incluido
**See all**: el mismo periodo, el mismo tipo de trabajo y, en la vista **Group**, el
mismo grupo. Una tarjeta limitada a una persona abre lo que esa persona inició. Una
limitada a un agent abre todo su trabajo, así que la lista incluye también lo que hizo
para otros agents. **Active people** y **Who is using it** abren solo lo que las
personas iniciaron ellas mismas, también cuando están limitadas a un agent.

**Recent failures** muestra también evals y los agents propios de la plataforma, igual
que la página que abre. **Spend** abre **Activity → Spend**, donde se puede elegir un
grupo, pero no un solo agent ni una sola persona.

**Who is using it** muestra las personas que usaron un agent ellas mismas y cuándo lo
hicieron por última vez. Un nombre abre los runs que contó la tarjeta, es decir, los que
esa persona inició. Bajo el coste de una persona aparece lo que costó el trabajo de
la plataforma para ella. Una línea bajo la lista dice cuántas personas no usaron ningún
agent aunque se trabajó para ellas, y cuánto costó ese trabajo. Abre **Activity → Spend →
By person**, que las nombra. La API da las mismas cifras: consulta
[lo que muestran los agregados del dashboard](governance.md#what-the-dashboards-aggregates-show).

**Agents: adopted and forgotten** nombra los agents publicados que no hicieron ningún
trabajo en el periodo. Deja fuera un agent sobre el que corre la vigilancia activa de
alguien, y **AgenticOS**, bajo el que se registran las sugerencias nocturnas. En el
dashboard de un grupo nombra los agents que no hicieron nada para las personas de ese
grupo.

La tarjeta **Approval outcomes** espera en el catálogo, para quien pueda ver workflows.
Muestra cómo decidieron las personas los [pasos de aprobación](workflows.md#running-a-workflow)
que los workflows plantearon en el periodo. Muestra la proporción aprobada como se
propuso, las ediciones y su mediana de cambio, el tiempo hasta decidir y los cinco
workflows con más solicitudes. Está vacía cuando ninguna solicitud cae en el periodo
del dashboard.

La tarjeta **Workflow logs** también espera en el catálogo, para quien pueda ver
workflows. Muestra las líneas más recientes que los [Quick Logs](workflows.md#the-logs-page) de los
workflows que puedes ver escribieron en runs reales, y cuántas líneas añadieron las
últimas 24 horas, con los errores entre ellas. Una línea enlaza con su run y el nombre
del workflow con su página Logs. Está vacía hasta que se ejecuta un paso con Quick Log, y
no atiende al periodo del dashboard.

Los gráficos en el tiempo eligen su propio paso. El tramo desde el primer run del
periodo hasta ahora se dibuja en 48 puntos como mucho, con el paso más fino que
cabe - un minuto, cinco, quince, una hora, tres o seis horas, un día, una
semana -, así que una tarde se lee en minutos y un trimestre en semanas en lugar
de como un pico en el borde derecho.

### Reordenarlo { #rearranging-it }

**Customize** ordena la página sobre las propias tarjetas. Arrastra una tarjeta para moverla,
tira de su esquina para cambiar el ancho o abre sus ajustes para moverla, ensancharla o
quitarla. Según la tarjeta, los ajustes ofrecen también su propio periodo, un agent, una
persona u otra forma de mostrarla. Una tarjeta ocupa un tercio, la mitad, dos tercios o todo
el ancho; su altura sigue a su contenido. **Add section** pone entre las tarjetas un título
que se puede plegar. En el teléfono, los mismos ajustes se abren bajo cada tarjeta en una
lista.

**Add widget** muestra cada tarjeta tal como se verá. Pulsa una para añadirla y otra vez para
retirarla. **Save** guarda la disposición y **Cancel** deja la página como estaba.

La disposición es **tuya**, en la organización en la que estás, así que cambiarla no cambia
la página de nadie más. Cada vista conserva la suya. Todos los grupos comparten una, solo con
tarjetas que se pueden limitar a un grupo. El dashboard predeterminado de un rol se aplica a
la vista de la organización.

**Layouts** guarda una disposición con un nombre, para tener varias y alternar, empezar
desde una página vacía o volver a la predeterminada. Un nombre repetido se rechaza en lugar
de sobrescribir la que querías conservar.

!!! info "La comprobación de permisos corre la última, sobre lo que le llegue"

    Una disposición guardada puede reordenar y ocultar, pero no puede revelar. El
    filtrado por permisos corre después de resolver la disposición, venga esta de
    la de serie o de una que tú guardaste.

## Tus agents en la barra lateral { #agents-sidebar }

**Explore** es la lista completa de los agentes con los que puedes conversar y las aplicaciones publicadas que puedes abrir en esta organización: primero lo fijado y lo reciente, después los agentes de tus departamentos. Las tarjetas se agrupan en secciones por tipo: agentes, aplicaciones, proyectos y tablas. Busca por nombre o describe una tarea: si ninguna tarjeta contiene esas palabras seguidas, la lista muestra los agentes cuyo nombre, descripción, etiquetas o primeros mensajes encajan mejor. Si nada encaja, la tarea puede ir a AgenticOS. **Filters** acota por tipo, departamento, categoría o etiqueta, o a lo compartido con toda la organización.

**My departments** usa tus grupos actuales. Fija una tarjeta para añadir un acceso directo en la barra lateral. Lo fijado y lo reciente es propio de tu cuenta, organización y navegador. El selector de agentes del chat muestra primero los fijados y recientes, y busca en nombres, descripciones y departamentos.

La sección **Agents** de la barra lateral del chat muestra los agents que trabajan para ti: los que fijaste, los cinco que usaste más recientemente en las últimas dos semanas, los cinco que creaste y editaste en ese tiempo (también borradores) y cualquier agent con una ejecución en tu nombre. Primero el que más te necesita: esperándote, después esperando a otra persona, detenido, trabajando, pensando, con una respuesta sin abrir y, al final, inactivo.

Solo cuentan tus propias ejecuciones: los chats que empezaste, las rutinas y los seguimientos que creaste y el trabajo que un agent delegó por ti. El [trabajo de la plataforma](governance.md#what-the-dashboards-aggregates-show), como sugerir una pregunta de seguimiento u ordenar tu memoria, no hace que un agent parezca ocupado, detenido o usado hace poco. La comprobación de un seguimiento se ve mientras se ejecuta, y la que no encontró nada no deja rastro aquí después. La ejecución de otra persona con un agent compartido aparece en la página del agent, no aquí.

Muestra cada agente que trabaja, espera, se detuvo o tiene una respuesta lista, cada agente fijado y, si no, los tres primeros; el resto espera tras **N more agents**. La sección aparece mientras **Group chats by project** está activado; una lista simple de chats la omite. En **Filter and sort → Layout** puedes moverla debajo de los chats, ocultarla o mostrarla sobre una lista simple. Esa pestaña también oculta **Shared with you** y desactiva los encabezados por día. Su encabezado la pliega como los grupos de chats debajo, y la elección se recuerda junto con ellos.

Un anillo alrededor de cada cara muestra el estado: un arco del color del agent gira mientras piensa o usa una herramienta, un anillo ámbar respira mientras espera tu aprobación o tu respuesta, un anillo oscuro se queda cuando se detuvo, y una marca se sienta en su esquina mientras una respuesta terminada siga sin abrir. Un agent inactivo no tiene nada alrededor de la cara, y un borrador sin publicar aparece en gris. Con movimiento reducido el arco es un anillo quieto. La sección vuelve a preguntar en cuanto un turno del chat empieza o termina, así que el anillo sigue tus propios chats al momento.

Mientras trabaja, una luz pasa sobre la línea bajo su nombre. Plegada a su barra, la lista de chats conserva estas caras con sus anillos sobre los chats: al señalar una, aparecen el nombre del agent y lo que hace, y un clic abre lo mismo que su fila. La línea bajo el nombre dice qué te pide la ejecución o qué salió de ella:

| Estado | La línea dice |
|---|---|
| Trabajando | El paso en el que está y cuánto lleva |
| Esperando una aprobación | La acción, por ejemplo **Approve: Send email** |
| Esperando una respuesta | Su pregunta |
| Respuesta lista | La primera línea de la respuesta |
| Detenido | La primera línea del motivo |

Una ejecución en un chat de proyecto nombra el proyecto. Una marca de monitor junto al nombre indica que una ejecución tiene abierto su navegador o su escritorio. Un agente con más de una ejecución a la vez, como dos chats o un chat y una rutina, muestra su número junto al nombre, por ejemplo **×2**; su línea sigue a la ejecución más exigente.

Al hacer clic en una fila se abre donde está el trabajo: la conversación de su ejecución más urgente, la propia ejecución si no tiene conversación o, para un agent inactivo, tu último chat con él, uno nuevo si no tienes ninguno, y el Builder de un borrador. El lápiz junto a un agent publicado siempre empieza un chat nuevo. Deja el puntero sobre una fila, o pulsa en ella la tecla de flecha derecha, para ver cada ejecución que hay detrás. Desde esa lista puedes:

- **Approve** o **Reject** la llamada en la que se detuvo una ejecución, con las mismas reglas que la cola de aprobaciones. Decidida su última llamada, la ejecución continúa en su chat.
- Responder la pregunta de una ejecución: elige una de sus opciones, o escribe una respuesta y pulsa **Send**. Una ejecución que hace varias preguntas, o pide varias opciones, ofrece en su lugar **Answer in chat**.
- **Watch the screen** de una ejecución con el navegador o el escritorio abiertos. La vista en directo permite tomar el control a la persona en cuyo nombre actúa la ejecución.

Cada fila también abre un **New chat** con su agent y tiene un alfiler. Los fijados son por persona. Abrir una respuesta terminada la quita de la lista, y una ejecución terminada desaparece a los siete días.

### La pestaña Background de un agent { #background-tab }

La página de un agent tiene una pestaña **Background** para el trabajo que hace sin nadie al teclado: sus rutinas y seguimientos, y sus últimas ejecuciones desatendidas. Cada una lleva el nombre de su rutina, o dice qué fue: una rutina sin nombre, la comprobación de un seguimiento o una respuesta en un canal. Una comprobación que no encontró nada lleva la marca **Nothing new**. El resto del [trabajo de la plataforma](governance.md#what-the-dashboards-aggregates-show) no aparece ahí, salvo que espere la decisión de una persona. Si no se ejecutó nada más, la pestaña lo dice y **Show platform work** lo muestra.

**Needs attention** arriba enumera lo que conviene mirar: una rutina que se detuvo sola, necesita configuración, gastó su presupuesto mensual o falló en su última ejecución; un seguimiento que se detuvo o sigue fallando; y las ejecuciones de rutinas que terminaron con un problema en los últimos 7 días. Esa última línea abre esas ejecuciones en **Activity**.

## Rutinas y seguimientos { #routines-and-watches }

Crear una rutina revisa su acceso de inmediato: las lecturas se ejecutan, las herramientas que cambian algo se ejecutan libremente solo cuando puedes permitirlo, y todo lo demás pregunta. El escudo de la fila de una rutina abre **Routine access**: una pestaña **Tools** con **Run freely**, **Ask first** u **Off** para cada herramienta y una fila para los agentes delegados, y una pestaña **Sources** con lo que la rutina puede alcanzar.

El crecimiento más allá de las fuentes revisadas, una vinculación modificada o un prompt modificado bloquean la rutina hasta que la revises; las eliminaciones y los cambios de instrucciones o de modelo no. Siguen vigentes las aprobaciones del agente, las obligatorias de la plataforma y el permiso de carpetas locales. Donde está permitido, **Trust the agent** deja que un horario siga a su agente y muestra la insignia **Trusts agent**. Consulta [Acceso de la rutina](governance.md#routine-access).

La vista de calendario de una tabla puede dibujar las próximas ejecuciones de rutinas como su capa **Agent runs**, con **Run now** para quien gestiona la rutina; consulta [Vistas de calendario](virtual-tables.md#calendar-views).

Las ejecuciones de una rutina nueva se reúnen en un chat de solo lectura. Un chat separado por ejecución permite continuar directamente; el historial compartido se puede bifurcar.

Si **Skip this run** evita una ejecución simultánea, el historial registra el motivo sin iniciar ni cobrar otra ejecución. Puedes detener una ejecución en espera desde el historial cuando el servidor lo permita. Se conserva su coste acumulado y se desbloquea la siguiente ejecución programada. Las omisiones repetidas por la misma ejecución pendiente comparten una entrada del historial.

Los nombres de las rutinas se ajustan en teléfonos. Sin resultados aparece **Clear search**; **Retry** vuelve a cargar tareas y observaciones tras un error de lectura. Los horarios y disparadores se editan entre cabecera y pie de acciones fijos. La escritura bloquea campos y cierre; un rechazo conserva el borrador.

**Routines** es una sola lista de lo que los agentes hacen por su cuenta. Una rutina por
horario o evento ejecuta un agente elegido con sus herramientas, y sus ejecuciones
aparecen en Activity. Un seguimiento solo consulta las cuentas personales conectadas de
su propietario y envía los hallazgos a su bandeja privada. Cada comprobación hace como
máximo 30 solicitudes al modelo y recorta los resultados largos, así que seguir un
workspace grande sigue siendo barato.

Una rutina nombra a su propietario, la persona que la creó, o dice que era un antiguo
miembro. Sin `members:view` solo ves el propietario en tus propias rutinas.

Con `runs:view` ves también los seguimientos de otras personas, igual que sus
comprobaciones en Activity: el propietario, el agente, cada cuánto comprueba, cuándo
terminó la última comprobación y si está activo. El título y las instrucciones solo
aparecen si puedes abrir la configuración del agente; si no, la fila se llama **Watch**.
Lo que encontró un seguimiento y qué cuenta lee no se muestran nunca, y solo su
propietario puede cambiarlo. El seguimiento de alguien que dejó la organización ya no se
ejecuta y no aparece en la lista. Sin `runs:view` solo ves tus propios seguimientos.

El filtro junto a la búsqueda muestra la lista entera para **Everyone** o solo lo que es
tuyo (**Mine**): las rutinas que creaste y tus seguimientos.

Organización → IA y servicios muestra tarjetas individuales con interruptores y ajustes desplegables. El informe diario y las sugerencias comparten modelo, presupuesto y horario; la monitorización y los mensajes de bienvenida tienen sus propias tarjetas. Los cambios en cualquiera de ellas esperan a la barra de guardado de la página, que los guarda o descarta juntos.

Las rutinas programadas, por eventos y de seguimiento usan el mismo marco de diálogo, con encabezado y navegación fijos y un formulario desplazable. Crear un seguimiento recorre Configuración, Mensaje y Frecuencia; Atrás conserva el borrador. El selector de agentes muestra los mismos avatares que el chat. Las opciones de ejecución y entrega del seguimiento están reunidas en un solo panel de opciones avanzadas.

Un chat nuevo saluda según la hora local y muestra un editor compacto. Files flota sobre el historial en cualquier ancho del chat. En chats estrechos, los ajustes aparecen junto a Files; en chats más anchos, los ajustes y el escudo de permisos permanecen junto al modelo. El uso de contexto permanece como icono hasta abrirlo.

La línea de Inbox del chat nuevo mantiene distintos los estados de carga, error y lista vacía. El dictado y las llamadas usan la misma superficie ligera que el editor. El widget de Architect comparte el botón principal y los controles de dictado.

Antes del primer mensaje, Archivos y uso de contexto permanecen visibles pero desactivados. El menú de adjuntos muestra directamente sus acciones disponibles. Los ajustes del chat usan secciones compactas para conexiones y aprobaciones recordadas; la vista previa de Inbox muestra origen y prioridad.

Los campos, las filas de menú, los selectores, las pestañas y las secciones de ajustes comparten el mismo estilo compacto en toda la consola. Un selector abierto sin opciones muestra **Nothing to choose from yet**, y un selector de claves del Vault sin claves muestra **No keys yet**, en lugar de abrirse como un panel vacío. Al plegar un formulario opcional se conserva el borrador; un campo obligatorio no válido puede volver a abrir su sección. Los desplegables nativos comparten espaciado y se animan donde se admiten tamaños intrínsecos; en los demás navegadores se abren de forma nativa sin animación. Se mantienen el movimiento reducido y las áreas táctiles más grandes.

Los chats guardados muestran directamente marcadores del historial, sin destellos de bienvenida; la barra lateral y el historial cargan de forma independiente. Los envíos manuales desplazan suavemente el mensaje hacia arriba; la cola no mueve al lector. El desplazamiento, el tacto y el teclado cancelan el movimiento. Los menús y diálogos compartidos usan transiciones pequeñas y suaves; la preferencia Motion desactiva el movimiento.

## La bandeja { #the-inbox }

La **bandeja** (Inbox), bajo Chat en la barra lateral, es lo que la plataforma
te trajo por iniciativa propia: lo que tus
[vigilancias](governance.md#proactive-work) encontraron en tus conexiones y lo
que propuso la revisión nocturna. Un punto a su lado dice que algo espera. Se lee
como un buzón: una fila por elemento, lo urgente primero, de dónde vino y
cuándo, y las respuestas en la fila. Una fila muestra una línea de descripción, y
pulsarla despliega el resto; una solicitud de aprobación despliega los argumentos
de la llamada desde la propia solicitud, con **Approve** y **Reject** a su altura.

Una solicitud de aprobación muestra, antes de los botones, adónde va la llamada y el texto
que enviaría o escribiría; un texto largo se recorta, y **Show all text** abre el resto.
Debajo se indica quién puede aprobar la llamada y hasta cuándo: si nadie decide a tiempo,
la llamada no se hace y el run termina. La misma tarjeta está en **Activity → Approvals**.
En **Activity**, un run que espera aprobación nombra la acción que espera y enlaza con la
solicitud.

En **All** la bandeja tiene dos partes: **Waiting for you**, de donde algo sale solo cuando se resuelve, y [**New**](#the-bell), de donde sale al leerlo. Cada una tiene su pestaña, y **Done** guarda lo que respondiste o leíste. El punto junto a **Inbox** en la barra lateral aparece solo mientras algo te espera.

**Preguntas pendientes de tu respuesta** aparece en **All** y **Waiting for you** cuando un agente del chat web espera que respondas. Cada fila muestra la conversación, el agente y cuándo caduca la pregunta. Ábrela para responder en el chat original; abrirla no la elimina. La pregunta cuenta como pendiente hasta que la ejecución se reanuda, se cancela o la pregunta caduca. Solo la persona a quien el agente preguntó ve la fila en la bandeja, independientemente de sus permisos de aprobación.

Las preguntas de agentes de workflow aparecen en **All** y **Waiting for you** cuando
esperan tu respuesta. Cada fila indica el workflow y el paso. Selecciona
**Answer** para abrir el formulario de ese paso en la página del run. La fila
permanece en la bandeja y en el recuento hasta que respondas, caduque la pregunta o termine
el run.

Abre **Done** para ver lo que ya aceptaste o
descartaste y recuperar algo descartado. **What they found** en la tarjeta de
vigilancias de Rutinas la abre en **Waiting for you**. La tarjeta
**Waiting for you** del dashboard muestra los primeros. La línea de la bandeja en un chat nuevo ofrece los primeros, uno a uno.

Lo que una vigilancia encuentra y no hace falta avisar al momento espera a tu
mañana: a la hora que mantiene la proactividad de la organización, una
notificación dice cuántos hallazgos nuevos hay, y un mensaje directo de cada uno
de sus bots de Slack, Teams y Mattermost que te conoce da los títulos de hasta
cinco de ellos. Cada hallazgo entra en un solo briefing.

Con **Daily briefing & suggestions** activo, el mismo briefing llega una vez al
día aunque no haya hallazgos, si desde el anterior hay algo que contar:

- **Esta noche** - cuántas de tus rutinas, vigilancias, disparadores y
  programaciones terminaron, fallaron o se detuvieron por un presupuesto. La
  revisión de una vigilancia que no encontró nada no se cuenta.
- **Esperando por ti** - aprobaciones, preguntas de agentes y ejecuciones que
  dejaron en su respuesta un paso con aprobación para que lo termines tú, porque
  nadie podía aprobarlo.
- **Nuevo en tu memoria** - cuántas cosas recordaron tus agentes sobre ti, con
  un enlace a **Ajustes → Memoria**, donde puedes revisar o deshacer cada una.

Sobre estos tres puntos el mensaje solo da cifras. Lo recordado se queda en la consola,
porque una app de chat es un tercero. Para quedarte fuera, desactiva **Nightly
suggestions for me** en **Inbox → Inbox preferences**. Lo que encuentran tus vigilancias
te sigue llegando.

El selector de organización está debajo del logotipo, en la parte superior de la
barra lateral, y muestra el nombre y el avatar de la organización activa. Ábrelo
para cambiar de organización, gestionar organizaciones o crear una nueva. En la
barra lateral contraída, el avatar sigue siendo el selector; el menú del teléfono
ofrece el mismo control. Los ajustes de cuenta permanecen en el menú de cuenta
de la parte inferior.

La búsqueda está encima de los destinos de navegación, con su atajo de teclado
visible en el ordenador. Las notificaciones y el menú de cuenta permanecen debajo
de la lista desplazable. En dispositivos táctiles, los botones, campos, pestañas
y opciones de menú compartidos tienen áreas de toque mayores. Los diálogos usan
la altura visible sobre el teclado en pantalla; los paneles laterales mantienen
el foco dentro y lo devuelven al control que los abrió al cerrarse. En la búsqueda
de una lista, Escape borra primero la consulta y la siguiente pulsación cierra el
diálogo.

## Lo nuevo { #the-bell }

Lo que solo informa - un run terminado, una mención, algo compartido contigo, un evento de seguridad - está en la bandeja bajo **New**, lo más reciente primero, debajo de **Waiting for you**. No hay campana: la bandeja es el único sitio para ambas cosas.

- **Una fila** empieza por aquello de lo que trata: la cara del agente o un icono del tipo de evento. Púlsala para ir a donde ocurrió, lo que también la marca como leída. Una sin destino, como un anuncio, solo se lee.
- **Varias iguales seguidas** forman una sola entrada, "and 3 more", que se abre en cada una de ellas.
- **Mark all read** marca todo lo que hay bajo **New** y nada de lo que te espera.
- **Done** guarda lo que leíste junto a lo que respondiste, por fecha.

Lo que te necesita está en **Waiting for you**, con dos botones: un run fallido, un presupuesto agotado, una petición de una capacidad, una app o un canal, un mensaje denunciado, celdas de una tabla por revisar, un plazo de memoria cambiado, un archivo que no se pudo añadir, un servidor MCP que dejó de responder, una evaluación peor, una alerta de los registros de un workflow o tareas en segundo plano en pausa. **Done** lo retira. También se va solo cuando el asunto se resuelve en otro sitio: un compañero responde la petición, el servidor vuelve a responder o las tareas se reanudan.

Un asunto es una entrada. Una aprobación, una pregunta, una sugerencia o un hallazgo aparece como tal, así que su notificación no se repite; abrir la bandeja las marca como leídas. Un hallazgo descartado en Slack tampoco está aquí.

Cambia de organización y la bandeja es la de esa: una notificación de la que dejaste queda detrás del selector. La excepción es el administrador del deployment, porque los avisos a "admins" le llegan sin una pertenencia que los limite.

Marcar todo recorre hasta cinco mil filas sin leer, por lotes, y luego vuelve a preguntar, así que un atraso mayor pide otro clic. Nunca marca filas que ya no puedes ver: cuentan los permisos _actuales_, de modo que quien fue degradado una semana y restaurado encuentra sin leer los avisos de seguridad de esa semana. `GET /notifications` y `POST /notifications/mark-all-read` aceptan `part` (`waiting`, `news` o `done`) para una sola parte; `approximate` y `remaining` dicen cuándo un recuento o un barrido se detuvo en su límite.

Una fila retirada se conserva y ya no espera, así que la siguiente comprobación de presupuesto o reintento no vuelve a escribir el mismo hecho; uno _nuevo_ sí llega. Las filas caducan noventa días después de escribirse si fueron leídas, y un año pase lo que pase.

Qué llega aquí y qué se puede desactivar lo explica [Governance](governance.md#alerts). La tarjeta del dashboard muestra un puñado de las más recientes.

## El asistente { #the-assistant }

El **Architect** aparece junto a las notificaciones en la cabecera del móvil
y en la esquina inferior derecha del escritorio cuando un administrador lo activa.
Está desactivado por defecto: una organización nueva no recibe el agent Architect,
y **AgenticOS** hace el mismo trabajo en **Chat**. **Organización → IA y servicios →
AI Architect** lo activa, y con ello lo instala; una organización que ya lo tenía lo
conserva. Activado, se comparte con todos los que pueden ejecutar agents
(`agents:run`). Está vinculado al
[servidor MCP de la propia plataforma](mcp.md#agenticos-as-an-mcp-server).
Pregúntale qué agents responden dudas de reembolsos, por qué falló el run de anoche
o qué hay en una base de conocimiento.

Dile qué debe hacer un agent y lo construye contigo, una pregunta cada vez, cada
una con respuestas propuestas: elige las capabilities, la base de conocimiento y el
modelo, dice por qué en una línea, esboza el agent, lo prueba con tus propias
preguntas como borrador sin publicar, corrige lo que estaba mal y lo publica cuando
lo apruebas. Una rutina la configura igual.

Antes de que cambie nada, te muestra lo que apruebas: el borrador de un agent
como el propio borrador - dónde se crea, su nombre, qué puede hacer y sus
instrucciones - y todo lo demás como la llamada exacta. Actúa con tus permisos,
así que encuentra y hace lo que tú podrías, y nada más. Su coste cuenta como el
de cualquier agent.

Un bocadillo sobre él habla de lo que te espera — aprobaciones, una organización
sin ningún agent — o de la página en la que estás, y de vez en cuando ofrece un
consejo. Los bocadillos que ofrecen crear un agent contigo - para una organización
sin agents y en la página Agents - solo los ven quienes pueden editar y publicar
uno, porque el agent de cualquier otra persona nunca podría publicarse.

El bocadillo es una pequeña tarjeta con el nombre del asistente: su botón le
pregunta, **Not now** lo aparta hasta tu próxima visita, × silencia esa página, y la
campana de su ventana apaga los bocadillos. Un bocadillo sin respuesta desaparece
a los pocos segundos. Si nadie lo toca durante menos de un minuto, el botón se
esconde en el borde derecho de la pantalla y deja una franja para sacarlo - con
un punto cuando algo espera - y se queda allí de página en página hasta que se
abre.

En un teléfono no hay bocadillo - taparía la página de la que habla - y el botón
lleva el punto en su lugar. Las aprobaciones que ya mencionó siguen mencionadas
durante el resto de la pestaña, aunque un enlace recargue la consola.

Su ventana es el propio chat de la consola, no una página dentro de la página, y
se abre con hasta cuatro mosaicos, para que el primer mensaje sea un clic; guarda su
propio historial de conversaciones. Quien puede editar y publicar agents recibe crear
un agent, responder a partir de documentos, lo que está viendo y recetas ya
preparadas. Los demás reciben lo que pueden terminar por sí mismos: planificar sus
tareas (`tables:create`), una rutina (`agents:run`), un proyecto (`projects:edit`)
y lo que están viendo, cada mosaico solo con el permiso que nombra. En un teléfono
ocupa toda la pantalla.

Cuando nombra una página, el enlace la abre en la consola detrás de la ventana y
señala el control al que se refiere — el botón que crea un agent, la pestaña de
aprobaciones. La cámara de su cabecera le muestra la página en la que estás: el
navegador pregunta qué pestaña compartir y una imagen se adjunta a tu próximo
mensaje. Cada mensaje lleva además la ruta de la página en la que estás, como
`/tables/…`, así que «esta tabla» es la abierta: lee ese objeto con tu acceso antes
de actuar y no se envía nada más de la página.

Planifica los trabajos largos como una lista que puedes seguir, guarda
notas sobre ti entre conversaciones, te dice cuánto cuestan tus agents y solo
borra lo que le pidas - un borrador de agent creado por error, una rutina, una
vista guardada, una tarea, un documento o una fuente de una base de conocimiento -
y archiva agents, tablas y apps en lugar de borrarlos.

Una petición que cambia
varias cosas muestra primero una tarjeta de plan, con cada objeto marcado como
nuevo, cambiado, reutilizado o eliminado; una aprobación cubre los pasos que marca
y la tarjeta los va tachando mientras se ejecutan
([una aprobación para un plan](governance.md#plan-approval)).

Además de las
aprobaciones y de una organización vacía, su bocadillo avisa cuando un run tuyo
acaba de fallar y cuando un formulario lleva un minuto abierto sin terminar. No
menciona el trabajo de la plataforma que falló.

Antes de conectar un modelo, el Architect abre el mismo chat con una tarjeta de configuración. Quien puede conectar un modelo - `models:manage` y `agents:edit`, y para el Architect también `org:settings` - recibe tres caminos: tu propia suscripción, una clave de proveedor o un modelo local. Los demás pueden pedírselo a un administrador, como se describe en el primer chat de una organización nueva, y su bocadillo no les pide conectar nada.

Un mensaje en el widget o en el chat con el borrador del Architect recibe una respuesta de configuración y una tarjeta guardadas, sin llamar al modelo ni registrar un run de IA. La respuesta usa el nombre del agente elegido y se redacta según la misma regla. Tras publicarlo, el widget permanece abierto para conversar normalmente.

El Architect es un agente como cualquier otro, así que su nombre, su modelo, su
conocimiento y el resto de su spec se editan en el Agent Builder - lo hace quien
puede cambiar los ajustes de la organización, porque todos en la organización lo
usan. La página de la organización tiene una tarjeta que lo activa o lo apaga para
todos y enlaza al Agent Builder. Tus propios consejos están en **Settings → Account &
security**.

## Agentes incluidos { #shipped-agent-defaults }

AgenticOS, Architect y la configuración predeterminada de nuevos agentes no incluyen herramientas para planes de trabajo provisionales. Los agentes informan del progreso en el chat y usan Tasks administradas mediante AgenticOS MCP para el trabajo que debe persistir.

Ambos agentes iniciales y los nuevos agentes de consola incluyen Watch a command, Background topics, Work while tools run y búsqueda local BM25 de herramientas con cinco resultados. Reciben especialistas research, explore y review, especialistas dinámicos y delegación sync/async automática. Los monitores necesitan una shell persistente y terminan con el turno; los temas en segundo plano sobreviven. Ambos agentes incluidos ofrecen búsqueda limitada de conversaciones anteriores. Puedes activarla para los agentes nuevos de la consola. Cuando está activa, devuelve primero fragmentos y después tramos acotados de la transcripción. Los grupos y las ejecuciones desatendidas no buscan historial privado.

Solo el AgenticOS incluido tiene Computer use, navegador web y Coding agent. El control del equipo y la programación usan por defecto el escritorio autorizado; la programación en sandbox necesita credenciales configuradas. El navegador incluido también usa el escritorio vinculado; un administrador puede configurar en su lugar un endpoint de navegador del despliegue. Los agentes nuevos heredan la configuración común sin estas tres herramientas. AgenticOS responde directamente a preguntas de la plataforma con su guía y AgenticOS MCP. Los valores incluidos ya no fijan Architect; la actualización elimina la fijación original sin modificar y conserva los delegados personalizados.

Cada organización recibe **AgenticOS**, para trabajo general, con memoria.
**Architect**, para configurar la plataforma, está desactivado por defecto; una
organización que lo activa lo recibe también con memoria. Los agentes creados en
la consola parten de la plantilla actual de AgenticOS; después se pueden adaptar
el prompt y las herramientas. Donde el Architect está activado, AgenticOS puede
consultarlo mediante AgenticOS MCP, respetando permisos, presupuestos y aprobaciones.

Una organización nueva se crea con ambos, instalados para su propietario. Siguen
siendo borradores hasta que la organización tiene un modelo: el primer modelo
compartido los publica la siguiente vez que alguien abre la consola, y la primera
tarea publica AgenticOS en el modelo elegido allí. Una instalación que falla - por
ejemplo, en el límite de agentes del despliegue - se registra y queda para la
siguiente consulta de la consola en lugar de rechazar la organización. Una
organización creada antes recibe ambos la primera vez que alguien abre la consola.
Un chat nuevo empieza con AgenticOS, salvo que hayas marcado otro agente como
predeterminado.

Al abrir la consola se comprueban los valores incluidos. Las instrucciones,
capabilities, vinculaciones MCP, skills y mensajes iniciales sin modificar reciben
actualizaciones. Cambiar solo el modelo o el presupuesto no impide actualizarlos;
las elecciones se conservan. Los prompts y herramientas personalizados quedan
protegidos. Los cambios sin publicar siguen como borradores y no se publican al
actualizar el agente activo. Los agentes archivados permanecen archivados. Las
instalaciones antiguas se reconocen por su origen o por valores históricos
conocidos, no solamente por el nombre.

El chat muestra guardados y correcciones confirmados de memoria con un enlace
a **Your memory**. Los rechazos y datos en disputa no se presentan como guardados
correctos. Las propuestas de rutinas y observaciones aparecen como tarjetas para
revisar antes de activarlas. Los formularios agrupan las opciones de ejecución y
entrega en opciones avanzadas, manteniendo sus valores predeterminados.

## Cambios hechos en otro lugar { #changes-made-elsewhere }

Una página abierta se mantiene al día con los cambios hechos en otro lugar: la
consola de un compañero, un script con una [clave de API](api.md), Claude Code a
través del [servidor MCP de la plataforma](mcp.md#agenticos-as-an-mcp-server) o el
Architect. Cada escritura correcta se anuncia a las consolas abiertas de la
organización en cuanto se confirma, también las que solo hace la consola —
compartir, rutinas, bots de canal, comparticiones de grupo, ajustes de
notificaciones—, y una lista o una página de detalle sin nada sin guardar vuelve a
pedir los datos en su sitio.

Un agent creado con una clave aparece en la página Agents sin recargar, y un agent
compartido en una pestaña muestra su nueva audiencia en otra.

También se anuncian los runs, cuando empiezan, se detienen en una aprobación o una
pregunta y terminan: un run que lanza una programación aparece en una página
Activity abierta y cambia de estado allí, sin que haya ninguna petición tuya
detrás.

También los datasets: un caso añadido o quitado, un cambio en la calificación,
una puntuación o una decisión de revisión, y los borradores que el
[generador de casos](datasets.md#generating-cases) termina en segundo plano, que
aparecen en la pestaña Generated de un dataset abierto sin recargar.

Las lagunas de conocimiento se anuncian igual: un tema descartado o redactado en
una pestaña, y las preguntas que un pase de agrupación coloca cada 15 minutos,
aparecen en una pestaña Lagunas de conocimiento abierta sin recargar.

La excepción es el Builder, porque guarda tu borrador mientras escribes. Cuando el
agent que editas cambia en otro lugar, deja de guardar y obtiene la nueva versión.
Si no hay nada sin guardar, simplemente la adopta; si hay cambios sin guardar, te
dice quién lo cambió y por dónde, y espera a que elijas **Recargar** (su versión)
o **Conservar mis cambios** (la tuya, guardada encima de la suya).

Solo te enteras de lo que podrías leer: un cambio en un agent, un skill, una base
de conocimiento, un archivo de contexto, una página, una clave, un servidor MCP
o un dataset que no ves nunca llega a tu consola, y una eliminación solo llega a los roles que
ven todas las filas de ese tipo. Los runs llegan a los roles que leen el historial
de runs o deciden aprobaciones, las lagunas de conocimiento a los roles que leen
todos los runs, los bots de canal a los roles que los gestionan, y
tus notificaciones solo a ti. Si la conexión se corta, la consola funciona como antes y se reconecta sola.

## Chat { #chat }

Las salas compartidas, los chats de proyecto y las conversaciones compartidas para edición usan los turnos visibles en vez de checkpoints internos del modelo. Otro participante no hereda resultados privados de herramientas ni razonamiento de un autor anterior; si hace falta, el agente consulta de nuevo con las conexiones de la persona actual. La bifurcación de una fuente compartida también omite sus checkpoints internos. Los chats web privados y los mensajes directos conservan el historial estructurado del modelo.

Los checkpoints privados quedan vinculados al agente, a los destinos resueltos de los modelos, incluidas las conexiones de respaldo, a los destinos de cada segundo modelo que lee la conversación (cada [revisor del run](governance.md#run-reviewers), y un juez de llamadas o un [revisor de aprobaciones](governance.md#approval-reviewer) con `include_conversation`), y a las cuentas, endpoints y generaciones de autorización MCP usados en el turno. Cambiar de agente, endpoint o conexión reconstruye el historial desde los mensajes visibles en lugar de enviar resultados ocultos anteriores a otro destinatario.

Los checkpoints antiguos sin esta información también usan la transcripción visible. Una ejecución en espera no puede reanudarse si cambia su destino: restaure la configuración original o inicie un turno nuevo. Las ejecuciones pausadas antes de registrar el destinatario deben reiniciarse.

Donde hablas con un agent publicado. El selector elige qué agent responde, y el
run se comporta exactamente igual que en Slack o detrás de la API — mismo budget,
misma puerta de aprobación, mismo rastro de auditoría, porque
[todas las superficies pasan por un único runner](channels.md).

**La lista de conversaciones** dice con quién es cada hilo y cuándo se movió por
última vez. Uno cuyo run sigue trabajando muestra un indicador giratorio y cuánto
lleva; uno con una respuesta que no has visto desde la última vez que lo abriste
lleva un punto, que abrirlo borra - solo para ti, porque cada lector de un hilo
compartido lo lee por separado.

Las conversaciones que otras personas compartieron contigo están en **Compartidas
contigo**, debajo de tus favoritas. Renombrarlas, compartirlas, archivarlas o
borrarlas corresponde a sus propietarios. Su menú permite añadirlas a favoritas o quitarlas, o elegir **Quitar de mis chats**, que termina tu acceso y deja la conversación igual para los demás. Una
compartida contigo para leer no tiene cuadro de mensaje. Cuando alguien comparte
una conversación contigo, recibes una notificación que la abre. Las conversaciones compartidas no leídas y favoritas aparecen en sus secciones habituales.

En **Compartir**, cada persona con quien está compartida la conversación tiene
junto a su nombre un selector **Ver** o **Editar**, para cambiar lo que puede
hacer sin revocar y volver a compartir. Un enlace compartido sigue siendo de
solo lectura.

Las comparticiones directas se limitan por minuto a 100 intentos por organización, 20 por remitente, 20 por destinatario y cinco por pareja remitente–destinatario dentro de la organización. Una conversación nueva no reinicia los límites. Un rechazo devuelve `429` con el tiempo de espera y no crea ni la compartición ni su notificación. Las listas compartidas y el acceso efectivo se actualizan cada 15 segundos mientras la página está activa.

Tres cosas del compositor que conviene saber.

**Tus propias cuentas.** Un agent ligado a
[la cuenta de cada persona](mcp.md#whose-account-a-binding-speaks-through) en un
servicio le habla como tú. Los controles del chat enumeran qué servicios del
agent necesitan una cuenta tuya y si cada uno está listo, con un botón de conexión
que abre el consentimiento del provider en una pestaña nueva. Si preguntas antes
de conectar, no aparece nada hasta que el agent necesita de verdad el servicio:
entonces la respuesta se detiene en una tarjeta con ese botón y, en cuanto la
cuenta está conectada, la misma respuesta sigue con él. **Skip** deja que siga
sin él.

**Los adjuntos** se parsean y se entregan solo a esa conversación; no se añaden a
una [colección de conocimiento](file-processing.md). Consulta
[Procesamiento de archivos](file-processing.md#chat-file-uploads).

**Los comandos de barra** se expanden a un prompt antes de enviar el mensaje. Los
de serie vienen con el producto; puedes escribir los tuyos en
**Settings → Slash commands**, y ocultar cualquiera de los de serie que no uses.
Son tuyos, no de la organización.

**`@` señala al agent qué usar.** Escribe `@` y un menú ofrece lo que el agent
puede usar, en este orden: sus servidores MCP, los agents a los que pasa trabajo
(con la capability de delegación activada), sus capabilities - **Sandbox**, **Web
research** -, sus skills y después sus bases de conocimiento y archivos de
contexto. Lo elegido se queda en tu texto como `@Nombre`, marcado con su logo, y
al agent se le indica que lo use - las herramientas de un servidor o de una
capability, la búsqueda de una base de conocimiento, un skill - sin pegar su
contenido. Nombrar un agent al que delega le
pasa el trabajo y no cambia quién responde; un agent de **Bring into this chat** sí
lo cambia - consulta [Varios agents en un chat](#several-agents).
Borra el `@Nombre` y lo elegido desaparece. Un enlace pegado muestra el icono de
su sitio encima del cuadro y en el mensaje enviado. Una mención nunca amplía lo
que el agent puede alcanzar: el servidor comprueba cada una de nuevo como tú,
frente a lo que el agent ya tiene. En el panel de pruebas del Builder el menú lee
el borrador que estás probando. Mientras una conversación está vacía, el cuadro muestra uno
tras otro ejemplos hechos con lo que el agent puede usar - su servidor, una
capability, un delegado, un skill - y `/`; desaparecen en cuanto haces clic en él.
Encima, las tarjetas son los **primeros mensajes** propios del agent, definidos en
el Builder bajo sus instrucciones; un agent sin ellos ofrece los cuatro del chat,
entre ellos uno para preguntar qué puede hacer y otro para configurar una rutina.

El menú **+** también muestra lo que tiene el agent: **Skills**, **Connections** y **Knowledge**.
Abre una lista, busca en ella y lo elegido queda en tu texto como el mismo `@Nombre`.
**Connections** muestra también los servicios que aún no has conectado, con la opción de conectarlos.
En una sala las listas son las del agente que nombra tu mensaje o las del último que respondió;
elegir algo de este último también lo nombra.

Las listas de conversaciones conservan el agente principal y también muestran Claude Code o Codex cuando los informes de tareas guardados confirman su participación. La barra lateral, los chats de proyecto, el dashboard y el historial de Quick Ask comparten los mismos iconos y etiquetas. Cada coding harness aparece una vez, permanece tras actualizar y no depende de los ajustes actuales del chat. Seleccionarlo sin ejecutarlo no lo añade al historial.

El panel Files se abre en mosaicos que muestran un vistazo de cada archivo - la imagen, las primeras líneas o su tipo -, con un chip por carpeta superior para acotarlos; **Mostrar como lista** cambia al árbol, que agrupa los archivos por carpetas y distingue nombres iguales en distintos directorios. Las vistas previas HTML cargan las hojas de estilo locales y sus recursos anidados mediante el mismo acceso que la página. La vista previa y el código fuente permanecen separados; los scripts siguen desactivados. Si no se puede leer una hoja de estilo, se indica cuál ha fallado.

Debajo de cada respuesta aparecen enlaces a los archivos modificados en ese turno, salvo los que el turno ya muestra: un archivo que escribió el propio agente tiene su tarjeta en el turno, y una página publicada como App aparece solo como App. Las tareas de código usan su conjunto de cambios guardado, incluidas las ediciones del shell; sin él, usan el informe del harness. El panel ofrece **Revertir esta tarea** cuando puedes editar su workspace original y el snapshot está completo. Los enlaces abren los archivos actuales del workspace, no una copia versionada.

La reversión se ejecuta como un trabajo duradero en un workspace aislado de conversación. Los snapshots compartidos siguen siendo de solo lectura. El panel muestra el progreso; un resultado desconocido reserva el workspace hasta que Reintentar reversión compruebe sus archivos.

Los snapshots para revertir tienen un límite de 2 MiB por archivo y 16 MiB entre los datos anteriores y posteriores; los cambios mayores siguen visibles sin reversión. La verificación también limita las lecturas de snapshots antiguos. Se admiten seis solicitudes por persona y veinte por organización por minuto, con un límite local durante fallos de Redis. Cada organización ejecuta como máximo una reversión a la vez.

El chat agrupa los mensajes de progreso con las llamadas a herramientas correspondientes. Mientras el agente trabaja, se muestra el último mensaje. Despliega la fila de trabajo para ver los mensajes y las llamadas anteriores en orden. La respuesta final, las preguntas, las aprobaciones y los resultados visuales siguen visibles. Si la ejecución se detiene o falla, el chat marca el texto incompleto.

Un paso de herramienta desplegado muestra su resultado de forma legible: una búsqueda web o en el conocimiento muestra sus fuentes y fragmentos, y cualquier otra herramienta, incluidas las de un servidor MCP, muestra su entrada y su salida como campos, tablas, enlaces y texto, con el Markdown renderizado. **Show raw** junto al paso muestra los argumentos y la salida exactos. Los gráficos, medios generados, archivos producidos e informes de cambios de código aparecen una sola vez en la conversación, fuera de los detalles del trabajo. Las vistas previas utilizan el mismo acceso autenticado o integrado que la conversación.

Las preguntas aparecen dentro de la conversación, fuera del editor fijo. Al enviar respuestas, las opciones siguen visibles y deshabilitadas hasta que el servidor las confirma. Después, la tarjeta muestra un resumen compacto; basta desplegarlo una vez para leer todas las preguntas y respuestas. Un botón sobre el editor permite volver a la pregunta pendiente. Leer mensajes anteriores conserva la posición y las nuevas preguntas no roban el foco.

Una aprobación en el chat muestra más cuanto más difícil es deshacer la llamada. Una sola escritura en la plataforma que puedes revertir, como una celda o una tarea, es una línea sobre el editor que pregunta con las palabras de la tabla, por ejemplo con el valor anterior y el nuevo. Donde el chat puede recordar la respuesta, una casilla deja de preguntar por esa herramienta en este chat.

Una invitación, un acceso compartido, un cambio de visibilidad o de rol, una publicación o un enlace público ocupan una tarjeta completa: quién y qué por su nombre, qué ocurre de inmediato y un botón que nombra la acción. Un [plan](governance.md#plan-approval) enumera sus pasos, marca los que cubre tu aprobación e indica cuáles volverán a preguntar.

Cualquier otra llamada muestra su operación, icono, tema y destino.

Un mensaje a punto de enviarse muestra su texto en la tarjeta. Los argumentos exactos quedan bajo Details, y **Adjust** rechaza la llamada y dice al agente qué cambiar. Quién puede responder y qué se puede recordar sigue las mismas reglas que la cola de aprobaciones.

La actividad terminada muestra una marca discreta, los pasos en espera un estado propio y los pasos activos conservan su icono en lugar de una esfera animada por llamada. Cuando un delegado pide una herramienta con aprobación, la tarjeta lo nombra («Asked by …»), igual que la pestaña Approvals.

Al volver a abrir un chat también se restauran las aprobaciones y preguntas de herramientas delegadas ausentes de la cronología del agente principal. Un subagente pausado se muestra trabajando durante su continuación HTTP aprobada. Un subagente publicado que ha terminado conserva su propio resultado cuando el agente principal se detiene ante otra decisión.

El texto recibido sigue siendo legible mientras carga el módulo de formato Markdown. El editor tiene una superficie opaca y un foco discreto, sin borde animado ni desenfoque del fondo.

Los detalles del trabajo desplegado tienen altura limitada y desplazamiento propio tanto en directo como en el historial. Los segmentos consecutivos de una misma ejecución y agente comparten resumen y hora de inicio, incluidos los mensajes entre herramientas y las continuaciones tras una aprobación. Otro agente o un mensaje del usuario intermedio inicia un turno separado. Los intercambios terminados y anidados siguen disponibles, incluidos los informes de agentes de programación; abre un intercambio para consultar instrucciones, respuesta y razonamiento contraído.

Las escrituras MCP confirmadas muestran tarjetas enlazadas de proyectos, tablas, tareas, registros, agentes, workflows, skills y Context. Los errores no generan tarjetas de éxito. Los mensajes enviados aparecen cerca del borde superior con espacio para la respuesta; el desplazamiento manual conserva tu posición. Las listas Person y Agent se desplazan dentro del diálogo del registro. Las preguntas siguen funcionando tras las continuaciones HTTP aprobadas.

Los avisos de resultados aparecen junto al editor. Al volver a abrir o actualizar una conversación, las aprobaciones de herramientas pendientes aparecen como tarjetas con detalles y los botones Aprobar y Rechazar para quienes pueden decidir. Inbox también muestra notificaciones de aprobación. Una solicitud individual aparece en una barra compacta con detalles desplegables. En Inbox queda visible la acción para hablar con el agente y las demás están en el menú de la fila. En el chat se resaltan los enlaces a recursos de la consola y el código en línea tiene un fondo neutro.

**Debajo de una respuesta.** Un agent con
[Follow-ups](reference/capabilities.md#follow-ups) ofrece debajo de su respuesta
más reciente hasta tres pasos siguientes como botones, y un clic envía uno. Una
línea dice qué anotó sobre ti, u olvidó, con **Manage** para
[las notas mismas](reference/capabilities.md#memory-files) - pídele que olvide
algo y lo hará. Cuando una petición necesita una capability que el agent no
tiene, una tarjeta propone activarla o pedírselo a su propietario
([cómo](reference/capabilities.md)).

**Guardar una petición que funcionó.** Pasa el cursor por tu propio mensaje: el
calendario lo convierte en una rutina - el mismo prompt, semanal por defecto, en
el agent que respondió - y, para quien puede editar y publicar agents, el robot abre
un chat nuevo con AgenticOS que le pide crear un agent que lo haga. Pasa el cursor
por la respuesta y el marcador abre uno que le pide a AgenticOS hacer un
[skill](skills.md) de cómo se hizo,
para que cualquier agent lo haga igual la próxima vez; recibe tu petición y la
respuesta, y se ofrece a quien puede escribir skills.

**Enlaces que señalan.** Un enlace de la consola que un agent escribe en su
respuesta - «aquí está el botón que conecta tu Gmail» - abre esa página sin
recargar la consola, y un `?highlight=` en él señala el control que nombra, como
hacen los enlaces del Architect.

**AgenticOS responde a un saludo como un compañero.** Un simple hola recibe una o
dos frases de vuelta, con tu nombre cuando lo conoce, y dos o tres cosas que podría
hacer a continuación según lo que ya sabe: tu rol y tu trabajo del perfil, lo que
recuerda de ti, el proyecto actual y la conversación hasta ahora. Para un saludo no
llama a ninguna herramienta. Menciona una tarea, una tarjeta de Inbox o una
aprobación solo cuando ya la tiene delante y es oportuna, y nunca informa de que ha
comprobado algo sin encontrar nada. Un primer mensaje que ya pide algo recibe el
trabajo en lugar de un saludo.

**Asistencia personal.** Cuando la organización la activa, la plataforma combina
conversaciones accesibles con memoria del ámbito permitido, perfil, proyectos visibles,
tareas privadas o asignadas, rutinas actuales, metadatos de tablas visibles y decisiones anteriores del Inbox. Los registros de tablas solo se leen como tareas con un esquema definido.
Los cambios relevantes programan una actualización en segundo plano; la revisión
matinal permanece como respaldo. El historial se indexa por fragmentos con citas
vinculadas a sus fuentes. Los fragmentos sin cambios reutilizan sus puntos de control;
una lectura sin cambios no llama al modelo. Los historiales grandes continúan en
varios trabajos, sin recortarlos a siete días o a los primeros 400 caracteres.
Se mantienen los permisos, la exclusión voluntaria y los límites de gasto.

Cada propuesta necesita pruebas y una comprobación independiente del modelo. Puede
ofrecer un agent bajo demanda, trabajo periódico, una tarea existente o una función
disponible y relevante. Una respuesta autenticada a una pregunta nativa cuenta como
evidencia humana; un resultado externo arbitrario no. Las decisiones de horario que
faltan siguen siendo preguntas. Las propuestas aparecen en **Suggestions** y los
hallazgos de rutinas en **Routine results**. Abrirlas inicia una conversación concreta,
sin ejecutar ni activar trabajo. El trabajo de pago, los horarios y las publicaciones
conservan sus aprobaciones. Una rutina eliminada no está pausada; una intención
descartada no se vuelve a proponer.

Las listas limitadas se marcan como incompletas
cuando corresponde; la ausencia de un elemento no demuestra que no exista.

El mantenimiento de memoria prioriza los mensajes humanos en el presupuesto de contexto
e incluye cronológicamente las respuestas autenticadas a preguntas nativas. Mantiene
las reglas de duración y ámbito: una tarea temporal no es un cargo permanente.
Un enlace `?agent=<slug>` abre ese agent.

**El horario laboral** en **Settings → Profile** dice a los agents cuándo
trabajas, para que una rutina que propongan caiga dentro de tu día. Nada espera
por él: es conocimiento para el agent, no un calendario.

Al volver a abrir una conversación, ves los mensajes más recientes. Usa **Load earlier messages** encima del historial para leer turnos más antiguos. Las respuestas en curso y los resultados sin guardar siguen visibles mientras se actualiza el historial guardado.

Si no se puede guardar una respuesta del asistente, el chat te pide que copies el texto que necesites antes de salir de la conversación. Esto también se aplica a las respuestas parciales de ejecuciones interrumpidas. El texto transmitido sigue visible, pero puede faltar al volver a abrir la conversación.

**Mientras el agent trabaja**, lo que envías espera su respuesta, como en
cualquier chat: queda en una cola encima del cuadro de texto y sale cuando termina
el run. Arrastra un mensaje de la cola, o usa sus flechas, para cambiar el orden.
**Send now** lo envía en cambio a la tarea en curso - el agent lo lee en su
siguiente paso y corrige el rumbo sin empezar de nuevo, y aparece en la
conversación donde llegó, con el nombre de quien lo envió. Un mensaje con archivos
siempre espera la respuesta. Slack, Telegram y Mattermost mantienen su propio
comportamiento, descrito en [Canales](channels.md).

**Irte mientras responde.** No tienes que esperar. Cierra la pestaña, sal de la
app o abre otra conversación, y el agente termina la respuesta solo: llega a la
conversación, y la bandeja - y un correo, si los mantienes para los runs que
terminan o fallan - te avisa de que está ahí, con un enlace a ella. Un turno que
sigue en marcha tras una hora sin nadie mirando se detiene, y se te avisa de eso
([`CHAT_DETACHED_TURN_MINUTES`](configuration.md#a-chat-turn-left-running)). Uno
que espera una aprobación o tu respuesta a una pregunta te avisa por esa vía.
Si vuelves mientras aún responde - a la conversación, desde otra pestaña, tras
recargar -, el chat retoma la respuesta donde está, con todo lo que el agente ha
hecho hasta entonces, y la sigue dibujando a medida que llega. Una
conexión cortada vuelve sola y la respuesta se pone al día.

**Stop generating** cancela un turno que iniciaste, incluso después de recargar
el chat. El cuadro de texto muestra que la solicitud está pendiente hasta que el
servidor responde. El chat te avisa si no puede enviar la solicitud o confirmar
el resultado. En un chat compartido, **Stop following** cierra la vista en directo
de un turno de otra persona mientras su agente sigue respondiendo.

**En el teléfono** el chat se comporta como una app de mensajería: el campo de
escritura queda sobre el teclado y la conversación en su último mensaje mientras
se abre, Enter empieza una
línea nueva, y adjuntar un archivo o dictar están detrás de un único **+**. Los
campos nunca son tan pequeños como para que iOS haga zoom en ellos.

La consola sigue la altura y el desplazamiento vertical del área visible. Al enfocar o abandonar un campo en una pantalla táctil, también mide la transición del teclado durante un máximo de un segundo, para que un evento tardío no obligue a escribir antes de colocar el editor. El zoom con dos dedos conserva la navegación habitual de la página.

**Dibujos.** Un agente con [Visuals](reference/capabilities.md#visuals) dibuja bajo
su mensaje - un diagrama, una explicación con controles deslizantes, una escena 3D - y
usted lo ve aparecer mientras se escribe. Los scripts se ejecutan cuando termina
el dibujo. El botón de la esquina superior derecha abre el panel lateral.
La pestaña **Code** resalta la sintaxis de SVG y HTML. En el panel también
puede descargar el dibujo, copiar un SVG como imagen, ampliar el dibujo
y guardarlo como [aplicación](artifacts.md#visuals) con un enlace para
compartir. Cuando un dibujo informa de un error, el agente ya lo sabe; **Corregir**
vuelve a pedírselo. Cuando el agente revisa un dibujo en la misma respuesta, solo se
muestra la revisión. En un teléfono, un toque lo abre en el área de trabajo.
La tarjeta **Recent visuals** del panel muestra los últimos dibujados para usted, y
cada uno abre la conversación en la que se dibujó.

**Borradores.** Un agente con [Borradores](reference/capabilities.md#drafts) muestra
el texto que enviarás o pegarás en otro sitio - un correo, una respuesta, una
publicación - como una tarjeta en su respuesta. Cada parte tiene su propio icono de
copiar, que copia texto plano; varias variantes de un borrador son pestañas en la
misma tarjeta. El **Copiar** propio de un mensaje incluye también sus borradores.

**Ver un recorrido.** El [navegador web](reference/capabilities.md#browser-automation)
abre un panel a toda altura junto a la conversación cuando hay espacio. Cuando el agent
usa Browser o Desktop, se abre la vista previa correspondiente, también para un entorno
que ya está en marcha. Cargar el historial no la abre; al cerrarla permanece cerrada
hasta la siguiente acción de una herramienta. Las actualizaciones de disponibilidad y
los eventos repetidos al reconectar no la vuelven a abrir. La lista de conversaciones
conserva tu elección manual. En el teléfono el panel ocupa toda la pantalla.
El navegador propio se adapta al panel mientras nadie más lo controla; durante el
trabajo del agent o el control de otra persona, la imagen conserva sus proporciones.

Las pestañas del navegador usan los mismos iconos de sitio que los enlaces de la respuesta.
Cada respuesta conserva un enlace compacto por pestaña del navegador, con icono,
título y dominio. La navegación actualiza ese enlace en lugar de añadir tarjetas.
El enlace abre el mismo panel. Los mensajes intermedios y los pasos de herramientas
comparten una línea de actividad desplegable; la respuesta final y las preguntas
permanecen visibles.

Un [entorno de conversación](sandbox.md#conversation-environments) conserva la página
activa hasta **End** o el límite de inactividad. La navegación anterior con duración
de run cierra la página al terminar el run. **Reanudar sesión** puede restaurar su
checkpoint privado durante una hora como máximo: URL, cookies y local storage,
pero no formularios sin guardar ni memoria JavaScript. El agent lee nuevos números
de elementos.

**Tomar el control de un recorrido.** Mientras un recorrido está en curso, **Take over**
en la barra bajo la página, que dice quién controla, detiene al agent tras su paso actual y te da la página, en la
misma ventana: clic, escribir, desplazarse, pegar. **Hand it back** y el agent sigue
desde donde lo dejaste. Cuando el agent no puede pasar solo de una página - un inicio de
sesión, un captcha -, el navegador dice _The agent needs you_ y para qué.
Quien puede ver runs pero no editar el agent puede mirar, no manejar. La misma ventana
se abre en una página propia desde el enlace de un canal. Consulta el
[navegador web](reference/capabilities.md#browser-automation).

**Señalar en la página.** El botón del bocadillo en la barra del navegador te deja
hacer clic en un punto de la página y escribir una nota sobre él - _este botón, no
aquel_. **Add to message** pone la página en tu mensaje como una imagen con el punto
marcado, con tu nota y la dirección de la página, para enviarlo o seguir escribiendo.
Funciona también en un browse terminado, sobre su última imagen.

**Seguir con la sesión iniciada.** Cuando el browse actúa por ti - tu propio chat, tu
mensaje directo, tu propia programación -, **Devolver** ofrece _Mantener mi sesión en_
el sitio en el que estás. Márcalo después de iniciar sesión y los browses posteriores
que actúen por ti empiezan con la sesión iniciada allí: las cookies y el almacenamiento
del sitio quedan sellados en el vault solo para ti, nunca se muestran y nunca se usan
para un visitante del widget, una sala compartida, una clave de API ni un disparador de
eventos. **Ajustes → Inicios de sesión** lista los sitios que guardaste, y **Olvidar**
hace que el siguiente browse empiece sin sesión. **Iniciar sesión en un sitio** abre ahí
un navegador en cualquier sitio solo para ti, antes de que un agent lo necesite: inicia
sesión, devuélvelo con la casilla marcada y la sesión se guarda igual. Necesita el
navegador de inicio de sesión del despliegue
([`BROWSER_SIGN_IN_CDP_URL`](configuration.md)).

**Detener una ejecución en espera.** El botón **Stop** sigue disponible mientras el
agente espera una respuesta, una aprobación o la conexión de una cuenta. También
funciona al recargar una pregunta o aprobación pendiente. Detenerla cierra las llamadas
pendientes sin reanudar el modelo y conserva el coste registrado. Puedes detener tus
propias ejecuciones. Quienes pueden aprobar también pueden detener una ejecución
pendiente de aprobación. Para detener la ejecución de otra persona en una sala,
deben seguir siendo miembros de esa sala. Si un error temporal impide detenerla,
la tarjeta sigue disponible para volver a intentarlo.

### Lo que puede mostrar una respuesta { #answer-rendering }

Una respuesta es Markdown, y algunos de sus elementos se dibujan en lugar de
imprimirse:

- **Diagramas.** Un bloque de código `mermaid` se convierte en un diagrama. En una
  pantalla estrecha conserva un tamaño legible y se desplaza en horizontal. El entorno aislado solo permite imágenes incrustadas.
  Si el renderizador rechaza el diagrama, se puede leer su código fuente. Al hacer clic
  en un bloque, se escribe una pregunta sobre él en el campo del mensaje.
- **Gráficos.** Cambia un gráfico a su tabla o a un solo número sin salir de él. Al
  señalar una barra se ve su importe exacto.
- **Fórmulas.** `$$ ... $$` se compone como fórmula destacada. Un `$` suelto sigue
  siendo texto, de modo que los precios se leen como precios.
- **Cambios.** Un bloque `diff` muestra las líneas eliminadas en rojo y las añadidas en
  verde, como un control de cambios.
- **Las tablas** se ordenan por el encabezado de columna que pulses: ascendente,
  descendente y de nuevo en el orden en que las escribió el agente.
- **Citas.** Al pasar el puntero sobre un número de cita se ve una vista previa de la
  fuente; al hacer clic se abre **Fuentes** en ese fragmento. En un teléfono, tocarlo
  abre **Fuentes** directamente.
- **Resultados.** Lo que hizo un turno aparece en tarjetas: las filas nuevas dentro de su
  tabla, el valor anterior junto al nuevo, tareas que puedes marcar o arrastrar entre
  columnas, la decisión de una evaluación con la respuesta que empeoró y un cuadrado por
  cada prueba ejecutada.

En el chat principal, toca una miniatura para ampliar la imagen. Elige
**Vista previa** en un bloque `html` cerrado para ver elementos de texto
sencillos como `<details>` con `<summary>`. Las etiquetas no admitidas,
los scripts y los estilos permanecen en la vista de código.

**Intelligent UI.** Describe qué quieres decidir. Por ejemplo, escribe
«Tengo 90 minutos para pasear y almorzar. Empieza con 45 minutos para cada
actividad. Quiero probar distintos repartos». El agente puede incluir un
control deslizante por iniciativa propia. Si repartes el total entre tres y
ocho partidas, al mover un control los demás se ajustan para mantener la
suma. Pide entre dos y seis ofertas para elegir una de las tarjetas.

En este dispositivo, el navegador recuerda los valores de los controles
deslizantes, la tarjeta elegida, el orden de la tabla y la pestaña **Code**
o **Preview** de cada mensaje. Las preferencias se guardan por separado
para cada cuenta y organización. Al borrar los datos del sitio se eliminan.
El agente solo conocerá tu elección si se la comunicas.

Si tienes permiso para crear Apps, selecciona **… → Save to Apps** para crear
un borrador privado en Markdown con las cifras actuales o la oferta elegida.
Pulsa **Open draft** para editarlo. Los propietarios y administradores de la
organización también pueden acceder a borradores privados. Consulta
[Apps](artifacts.es.md).

En el chat de texto principal, incluso los agentes que ya habías publicado
reciben estas indicaciones en cada turno. Pueden comparar valores exactos
en una tabla o mostrar tendencias en un gráfico si tienen esa función.
También puedes pedir una respuesta en texto simple. Para pedir el control
directamente, solicita un bloque de código `ui` con números enteros y esta
estructura JSON.

```json
{"type":"allocation","label":"Paseo","remainder":"Almuerzo","value":45,"total":90,"unit":"min"}
```

A partir de tres partidas, sustituye `label`, `remainder` y `value` en el
nivel superior por `title` e `items`. Cada elemento tiene una etiqueta
`label` distinta y un entero `value`. La suma debe ser igual a `total`.
Un ejemplo de tarjetas de ofertas es
`{"type":"offers","title":"Soporte","options":[{"label":"Básico","price":"10 €"},{"label":"Plus","detail":"Atención telefónica"}]}`.

En el teléfono, desplázate hacia arriba para detener el desplazamiento
automático. La flecha hacia abajo te lleva al final. En los dispositivos
compatibles, mantén pulsada una respuesta y elige **Leer en voz alta**.
El reproductor sobre el campo de texto usa una voz local. En los audios
generados con texto de origen, la palabra resaltada se estima a partir de
la duración del audio.

### Dictado { #dictation }

El micrófono está junto a Enviar en cada agent, y en el menú `+`. Convierte la
voz en texto dentro del cuadro y nunca lo envía: lo que dijiste aparece donde
estaba el cursor cuando pulsaste el micrófono, listo para editar, y no va a
ninguna parte hasta que pulses Enviar. Cómo se transcribe lo decide el agent, en
la pestaña Dictado de [su tarjeta Voice](#an-agents-voice-card):

- **Transcribe with a provider** encendido — el navegador graba y este
  despliegue envía la grabación al provider del agent o al predeterminado de la
  organización. Funciona en cualquier navegador que pueda grabar. El endpoint,
  sus límites y lo que se registra están en
  [Dictado en el chat](ml-services.md#dictation-in-chat).
- Apagado, o sin clave con la que enviarla — el reconocimiento de voz del propio
  navegador, así que el audio va al fabricante del navegador (Google, Apple) y no
  cuesta nada.
  Firefox no cuenta con reconocimiento de voz integrado. El editor avisa si el micrófono o el reconocimiento no están disponibles.

Con un proveedor, el chat principal muestra los controles de cancelación, nivel de audio, temporizador y parada dentro del editor.
**Enter** detiene y transcribe, **Escape** cancela, y nada de lo que se escriba
o pulse mientras una grabación está en curso o transcribiéndose se envía. La
grabación se detiene sola en el dictado más largo de la organización y se
transcribe, y un micrófono desconectado a mitad la termina igual, en vez de
descartarla. Si la subida tarda más de un segundo, la píldora muestra cuánto se
ha subido; después dice **Transcribing** hasta que llega el texto.

El reconocimiento del navegador muestra **Listening** y **Done dictating**. Escribir o enviar pone fin al dictado. El botón principal cambia a Enviar cuando hay un borrador.

Los avisos del dictado aparecen sobre el editor: la petición de permiso, un micrófono bloqueado o
ausente, los últimos 30 segundos, cinco segundos sin sonido, una grabación de
menos de un segundo (no se envía), una grabación detenida en el límite y cada
fallo. Cuántas palabras se insertaron se anuncia al lector de pantalla en lugar
de mostrarse, porque las palabras están en el cuadro.

Una grabación que falló por un motivo que reenviarla puede resolver - un error o
un tiempo de espera agotado del proveedor, la red, el límite por minuto - se
guarda hasta que pulses **Retry** o **Discard**. Cualquier otro fallo no guarda
nada. La mayoría fallaría de la misma forma otra vez: no se oyó voz, una
grabación demasiado grande, el dictado sin configurar o mal configurado, como
cuando un servidor de transcripción no responde en JSON. Una grabación rechazada
porque se cerró tu sesión o no puedes dictar a ese agente tampoco se guarda:
vuelve a grabar cuando hayas iniciado sesión o tengas acceso.

El brillo alrededor del cuadro de una página alojada mientras hablas sigue a **Voice glow** en
**Settings → Profile → Appearance**, junto al tema y a **Motion**: **Vivid**,
**Subtle** (por defecto) u **Off**. Se recuerda por navegador. **Motion** decide
cuánto se mueve toda la consola: **System** sigue el ajuste de
movimiento reducido del sistema operativo, **Reduce** reduce el movimiento sin
él y **Full** (predeterminado en un navegador nuevo) lo mantiene diga lo que diga el sistema operativo. Mientras el
movimiento está reducido no hay brillo alguno, la franja aparece sin deslizarse
y el nivel es un indicador de cinco pasos.

**Workflow steps** en la misma tarjeta elige cómo dibuja un paso el lienzo del
workflow: **In colour** (por defecto) dibuja cada paso en su familia,
**Simple** deja las fichas neutras y el minimapa gris. Se recuerda por navegador; la
barra de herramientas del lienzo tiene el mismo interruptor. Véase
[Cómo se dibuja un paso](workflows.md#how-a-step-is-drawn).

### La tarjeta Voice { #the-voice-card }

En la página **Members** de la organización, para alguien con `org:settings`.
Contiene el speech-to-text **predeterminado** que heredan los agents y los bots
de canal, y cuánto puede durar un dictado; si un agent dicta con un provider, o
atiende llamadas, se activa en la propia tarjeta Voice de ese agent. **Max
recording length** va de 10 segundos a 10 minutos. **Default provider** es el
provider y el modelo del catálogo de speech-to-text y un idioma (detección
automática, o un idioma fijo, que es más preciso). También es a donde los
[bots de canal](channels.md#what-every-channel-shares) configurados para heredar
envían sus mensajes de voz; **None** lo borra.

**Key**, junto al provider, es la clave del vault con la que se envía el
predeterminado. Lista las claves de API cuyo propósito es ese provider y que
toda la organización puede ver - la plataforma gasta esta clave en el dictado de
cada miembro y en cada bot que hereda, así que la clave privada de un miembro no
se ofrece y se rechaza si se envía. Con exactamente una clave así, se elige por
ti, y en cualquier caso se guarda por nombre; nada elige una clave en tiempo de
ejecución. Un provider sin clave aparece marcado como **no key for this
provider** y el selector enlaza al vault para añadir una. Cuando el
predeterminado no puede funcionar - el modelo se retiró del catálogo, o la clave
se borró o se hizo privada - la tarjeta lo dice, y pide **choose a key** cuando
es eso lo que falta.

Para alguien que además tiene `runs:view`, la tarjeta empieza con una línea
sobre lo que la organización transcribió en los últimos 30 días — "42 min · 118
recordings (30 without a length)" — entre dictado, mensajes de voz de canales y
la API. **Show breakdown** lo desglosa por agent y por bot de canal. Los minutos
solo cuentan las grabaciones cuya duración se informó, así que la línea dice
cuántas no; está oculta mientras no se ha transcrito nada. Las cifras vienen de
[`GET /ml/calls/summary`](ml-services.md#what-is-recorded).

### La tarjeta Voice de un agent { #an-agents-voice-card }

La pestaña **Build** de un agent tiene una tarjeta **Voice** después de los
ajustes del modelo, con dos pestañas: **Voice calls** y **Dictation**.

**Dictation** contiene **Transcribe with a provider**. Encendido, el micrófono
del chat envía la grabación a un provider: **This agent's own** (el
predeterminado) elige un par del catálogo y la clave con la que enviarlo - una
clave de API de ese provider que puedas ver, porque publicar se la presta a todo
el que pueda ejecutar el agent - y, hasta que elijas una, se usa el
predeterminado de la organización, nombrado. **Organization's** mantiene el
provider, el modelo y la clave de la organización. Apagado, o sin clave con la
que enviarla, transcribe el navegador, lo que no cuesta nada. El provider y el
modelo solo se ven con el interruptor encendido, igual que el modelo de las
llamadas solo aparece cuando se permiten.

El idioma se elige aparte: heredar el de la organización o fijar uno - así un
agent en polaco puede conservar el provider y la clave de la organización. La
tarjeta forma parte de la spec, se guarda con el borrador y está activa en cuanto
se publica el agent, y se aplica al [dictado](#dictation) hacia este agent y a
los mensajes de voz que heredan sus bots de canal.
[El orden](ml-services.md#which-engine-a-recording-reaches) cuenta el resto.

### Llamadas de voz { #voice-calls }

Una [llamada de voz](voice.md) es una conversación hablada con un agent
publicado: hablas, responde en voz alta y puedes interrumpirlo. Las llamadas se
activan en el agent; la organización no tiene ajustes de llamadas.

- **La tarjeta Voice del agent**, en su pestaña **Voice calls**: el provider y
  el modelo de la llamada (para Azure, el nombre del deployment y su modelo
  base), la clave, la voz con un botón de **reproducir** para oírla, el idioma
  hablado (o **Follow the caller**), la **Longest call** (10 minutos si no se
  fija, 50 como máximo) y las **Instructions for calls**. La tarjeta lista lo que
  el agent [pasa a su modelo de texto](voice.md#handing-work-off) en las
  llamadas, dice que los guardrails no pueden filtrar las palabras habladas antes
  de que se oigan y que las llamadas se registran como texto sin guardar audio.
  Entra en vigor cuando se publica el agent.
- **El interruptor Voice calls de un embed**, en los formularios del widget y de
  la página alojada - mira [Canales](channels.md#voice-calls-on-a-widget-or-a-hosted-page).

Antes de ofrecer una llamada, la consola pregunta si este agent puede atenderla
(`GET /agents/{id}/voice`), para que nadie conceda el micrófono solo para ser
rechazado. La respuesta dice qué falta: ninguna voz configurada en el agent, el
modelo ya no se ofrece, o no hay clave.

El **botón de llamada** ocupa en el compositor del chat el lugar de Enviar
mientras el cuadro está vacío - al escribir algo vuelve Enviar -, en cada agent. Cuando este agent no puede atender una llamada aparece tachado, y al
pasar por encima, enfocarlo o pulsarlo dice por qué. Quien puede editar el agent
recibe **Open in the Agent Builder**, que abre su tarjeta Voice en la pestaña de
llamadas; a cualquier otra persona se le dice que pregunte a quien pueda.

Durante una llamada hay una **barra** tan ancha como el compositor encima de él, y
el compositor se queda como estaba, borrador y adjuntos incluidos. La barra
muestra la cara y el nombre del agent, lo que hace la llamada, su tiempo, una
forma de onda de ambas voces, pulsar para hablar, **Mute** y **End**. En un
teléfono no hay forma de onda, y tocar la cara abre una vista mayor con las
palabras que se dicen.

Solo
End call termina una llamada; abrir otra conversación o un chat nuevo la cuelga.
Por defecto se habla sin manos; **pulsar para hablar** (mantener el botón o la
barra espaciadora) es una elección que recuerda tu navegador. Con movimiento
reducido, un medidor de nivel escalonado sustituye a la forma de onda.

Una llamada pasa por estados que la barra nombra: conectando, escuchando,
hablas tú, pensando, habla el agent, interrumpido, trabajando con una
herramienta, esperando tu aprobación, una aprobación que no puedes dar, casi sin
tiempo y terminada - por ti, por un límite, una conexión caída o un fallo.

La llamada ocurre en la conversación: cada turno se dibuja como el mensaje en
que se convertirá, creciendo palabra a palabra mientras se habla, un lector de
pantalla oye cada línea cuando es definitiva, y el mensaje guardado ocupa su
lugar sin que nada se mueva, así que la llamada queda en tu historial y puedes
seguir escribiendo. Mientras el agent piensa o ejecuta una herramienta, la
conversación lo dice donde aparecerá su respuesta.

Mientras hablas, tu mensaje lleva el título **You, speaking now** y sus últimas
palabras están en gris: el reconocimiento de voz aún puede cambiarlas. Se
oscurecen a medida que sigues, y el mensaje entero queda fijo cuando terminas.

Las **aprobaciones** se deciden en la llamada: una tarjeta en la conversación
muestra la herramienta, sus argumentos exactos y lo que se te oyó decir, con una
cuenta atrás de 60 segundos. Solo sus botones deciden; decir "sí" no aprueba
nada. Sin `approvals:decide`, la tarjeta dice que la herramienta necesita una
aprobación que no puedes dar por voz y ofrece terminar la llamada y seguir por
texto.

Las **preguntas** que hace el agent aparecen como la tarjeta de pregunta
del chat, también leídas en voz alta: toca una respuesta o simplemente dila. El
trabajo que el agent [pasa a su modelo de texto](voice.md#handing-work-off)
muestra cada paso mientras se ejecuta, y los pasos quedan después en el turno.
Los **límites** se dicen en voz alta: un minuto antes de que acabe la llamada más
larga se te avisa, y cuando se agota el tiempo o el budget el agent dice una
frase y la llamada termina.

Una **franja sobre el compositor** señala lo que te necesita: la petición del
micrófono, una aprobación pendiente (con **Show card**), el último minuto, un
límite que termina la llamada, una reconexión o cómo funciona pulsar para
hablar. Cuando la llamada termina, una tarjeta en la conversación dice cuánto
duró y cuántos turnos se guardaron, o qué límite la terminó, con **Call again**.
Una llamada que no llegó a empezar dice por qué sobre el compositor, con **Try
again**.

En **Activity**, una llamada es una fila con una insignia de micrófono, y el
filtro de tipo (**Text** o **Voice calls**) se limita a las llamadas; una llamada
que se reconectó sigue siendo una fila, con el tiempo y el coste de todas sus
conexiones sumados. En **By version**, encima de la lista de runs de un agent, cada
una de sus conexiones cuenta como un run. La tarjeta de panel **Voice minutes**, en la banda de Uso
para quien tenga `runs:view`, muestra los minutos de llamada y las llamadas del
periodo y los tres agents principales.

### Reacciones y acciones de los mensajes { #reactions }

Cada mensaje es una burbuja: la de un agent en un tono claro del color de su avatar con un fino contorno de ese color, la de un compañero sobre blanco y la suya en gris suave, sobre un fondo liso. La hora aparece sobre el primer mensaje, en cada día nuevo y tras una hora sin mensajes, en lugar de bajo cada mensaje.

Señale un mensaje para reaccionar: la cara abre seis emoji (**+** ofrece más). En la misma fila puede elegir **Responder** o abrir **⋯**: copiar, regenerar, crear un skill, bifurcar, ejecutar la petición con una programación o crear un agent a partir de ella, valorar la respuesta, añadirla a un dataset o denunciarla. El pie de **⋯** muestra cuándo se escribió el mensaje y cuánto costó la respuesta.

Seleccione texto en un mensaje y elija **Responder** en la selección para citar ese pasaje en lugar del inicio del mensaje. La cita encima del cuadro de mensaje muestra exactamente lo que se enviará. Un pasaje de más de 8000 caracteres se corta ahí, y el cuadro muestra el texto cortado. Sin selección, **Responder** sigue citando el inicio del mensaje. El pasaje citado se guarda con su mensaje, así que sigue siendo legible si la respuesta se regenera.

Si una respuesta falla después de un traspaso, **Reintentar** dirige la pregunta guardada y sus archivos adjuntos al agente que falló. Si el modelo devuelve HTTP 404, selecciona un modelo disponible antes de reintentar.

En el teléfono, debajo de la última respuesta hay accesos directos para copiar, reaccionar y responder. Abra **⋯** para ver más acciones. En el escritorio, la barra vuelve a aparecer al final de las respuestas largas con la hora y el coste.

Las reacciones son sociales. Se muestran en el mensaje con las caras de quienes reaccionaron, y cualquiera que pueda leer el chat puede añadir una. Una reacción nunca cuenta como valoración. El agent que escribió una respuesta lee sus reacciones al inicio de su siguiente turno, como cada emoji, cuántas personas lo añadieron y quiénes, apartado como datos de la consola para que un nombre nunca se lea como palabras de la propia persona. Las valoraciones siguen donde las leen los dashboards, las evaluaciones y los datasets: el chat pregunta **¿Te ha ayudado?** bajo la respuesta más reciente mientras el puntero está sobre ella, y **Valorar esta respuesta** en **⋯** pregunta bajo cualquier otra.

### Bifurcar una conversación { #forking }

Para probar otro enfoque, o para llevar una pregunta lateral a un sitio donde no sature el hilo principal, elija **Bifurcar en una nueva conversación** en el menú **⋯** de una de las respuestas del agent. Obtiene una conversación nueva y propia, en el mismo proyecto, con todo hasta esa respuesta incluida. El siguiente mensaje continúa desde ahí con el mismo historial; el original no cambia.

Solo el propietario de la conversación puede bifurcarla: quien la tiene compartida, para ver o para editar, no ve la acción. Una bifurcación copia los mensajes y las llamadas a herramientas, no los archivos de los adjuntos, los archivos que el agent escribió en su workspace, las imágenes que generaron los agents, el coste ni los registros de runs. El agent sigue teniendo el texto de un adjunto, pero la bifurcación no muestra su tarjeta; una imagen generada por un agent es la del original y deja de cargarse cuando el original se borra. Mientras un run de ese historial siga escribiendo, o espere una aprobación o una pregunta, la conversación no se puede bifurcar.

Arriba de una bifurcación aparece **Bifurcada de** con un enlace al original, y en su lista de conversaciones una marca de bifurcación delante del título nombra el original. Ambas cosas solo las ve usted: si comparte la bifurcación, la otra persona ve una conversación normal.

Cada bifurcación admite hasta 2000 mensajes, 10 000 llamadas a herramientas y 20 MiB de texto y datos estructurados copiados, con un máximo de diez solicitudes por minuto por miembro y organización. Una conversación que se está actualizando puede rechazar temporalmente la bifurcación; vuelve a intentarlo cuando termine la actualización. Los historiales que superen los límites deben acortarse antes de copiarlos.

Las bifurcaciones conservadas tienen una cuota separada de 100 MiB por miembro dentro de una organización y 1 GiB para toda la organización. Cada copia reserva sus datos más 4 KiB por conversación y 1 KiB por mensaje o llamada a herramienta. PostgreSQL serializa la admisión para impedir que solicitudes simultáneas superen la cuota. Solo eliminar la copia libera su reserva; archivar o eliminar el original no la libera. Actualmente no se pueden bifurcar dibujos con archivos de imagen guardados. Elige una respuesta anterior; la solicitud se rechaza antes de crear una copia dañada.

El texto y los medios externalizados de un resumen válido se restauran dentro de la copia, por lo que eliminar el original no elimina ese contexto. El contenido restaurado cuenta para el límite de 20 MiB. La restauración admite hasta 100 referencias externas y diez segundos. Si falta contenido o se supera un límite, se rechaza la operación sin crear una copia parcial.

Una conversación con una lista de tareas guardada solo puede bifurcarse en su último mensaje, que debe ser una respuesta del asistente. La copia conserva esa lista, incluidos los identificadores de tareas y las dependencias. No se guardan versiones anteriores de la lista, por lo que se rechaza una bifurcación anterior para evitar copiar tareas posteriores en un historial más antiguo.

### Temas en segundo plano { #background-topics }

Activa **Temas en segundo plano** en un agente publicado y pide, por ejemplo: «Investiga el error de exportación en otro tema mientras seguimos planificando la versión» o «Que el agente financiero revise estas cifras mientras comentamos la propuesta». Puede usar su propia versión fijada o un delegado publicado fijado en su especificación. Empieza desde una conversación propia; el tema nuevo pertenece al mismo proyecto e incluye el encargo del agente y un enlace al origen, sin copiar la transcripción original.

Abre **Trabajo en segundo plano** en la barra lateral para ver las tareas activas y anteriores. Abre el tema independiente para revisar el trabajo o responder a una aprobación o pregunta habitual. **Detener** cancela el trabajo posterior; no revierte cambios de archivos ni acciones externas ya realizadas. El panel también tiene un widget de trabajo en segundo plano. Cada persona puede tener cuatro tareas activas; una tarea y su respuesta de resultado no pueden crear más temas en segundo plano.

Al terminar, el agente original responde con el historial actual de la conversación. Espera a que terminen las respuestas en curso y resume sin herramientas: el resultado de una tarea no concede permiso para otra acción.

Conserva el modelo principal y el nivel de razonamiento seleccionados; la inferencia local sigue siendo local. El trabajo local de programación permanece en el ordenador emparejado concreto y en la carpeta autorizada. Se mantienen los presupuestos y aprobaciones del hijo. Cerrar el chat no cancela la tarea. Se informa de una interrupción del worker y no se repiten automáticamente las acciones externas. Las aprobaciones reanudan las tareas pausadas; perder la pertenencia o el acceso al proyecto detiene el trabajo nuevo y la entrega del resultado.

Es delegación explícita, separada de memoria, observaciones y rutinas. Los modos asíncronos existentes de subagentes y herramientas siguen ligados a una ejecución; usa **Temas en segundo plano** para trabajo que dure más que la respuesta de origen.

### Referirse a otra conversación { #conversation-references }

Un agente con **Conversaciones anteriores** ofrece las treinta conversaciones accesibles más recientes en el menú `@`. Elige una y plantea una pregunta concreta. La mención identifica el tema, sin copiar su transcripción ni cambiar al agente que responde. El agente lee el fragmento pertinente mediante la herramienta existente, con las mismas comprobaciones de acceso y audiencia. Siguen aplicándose las restricciones de los chats grupales. Para un tema anterior, pega su enlace o identificador y pide al agente que lo lea.

### Varios agents en un chat { #several-agents }

Cualquier chat de la consola puede tener más de un agent. Escribe `@` y elige un agent en **Bring into this chat**: ese agent responde a tu mensaje y desde entonces participa en el chat. Vuelve a nombrarlo, o a otro agent que participe, para elegir quién responde después. Cuando un mensaje nombra a varios, responde el primero y los demás le siguen en el orden en que los nombraste.

Cada agent responde como sí mismo, con sus propias instrucciones, modelo, herramientas, conocimiento y memoria. Lee todo el hilo: tus mensajes y las respuestas de los otros agents, cada una marcada con el agent que la dio. No ve sus llamadas a herramientas ni usa sus herramientas.

Un agent que ve que una petición, o parte de ella, corresponde a otro agent del chat puede pasarle el turno. El paso es una llamada a herramienta, `pass_turn`, que aparece en la transcripción como un traspaso con la nota que dejó el agent, y la respuesta del siguiente agent aparece como un mensaje propio. Los agents pueden pasar el turno hasta tres veces por mensaje. Las respuestas de los agents que nombraste se cuentan por separado. Una respuesta que se detiene por una aprobación o una pregunta termina la cadena.

Traer un agent requiere permiso para ejecutarlo. Los agents del sistema no se pueden traer, y una ejecución de prueba en el Builder solo tiene el borrador que estás probando. Cada respuesta es una ejecución de su propio agent, medida y presupuestada a ese agent. Slack, Telegram y los demás canales mantienen un agent por conversación.

La organización limita cuántos agents pueden participar en un chat: **Agents in one chat** en la pestaña **Budget and approvals** de la organización, para quien tenga `org:settings`, de 1 a 20, 6 por defecto. Un agent cuenta desde que ha respondido en el chat. Cuando un chat está en el límite, nombrar un agent nuevo se rechaza con la sugerencia de empezar otro chat.

### Mencionar a alguien del equipo { #mention-people }

Escribe `@` y elige a una persona de tu organización para dirigirle el mensaje. La mención es una nota para esa persona. El agente no sabe nada de ella, y responde el mismo agente que antes.

Cada persona mencionada que puede abrir el chat recibe una notificación **Mentions**. Abre el chat en tu mensaje. Puedes desactivarla o cambiar su canal en **Settings → Notifications**.

Antes de enviar un mensaje, la consola comprueba quién puede abrir el chat. Si alguien no puede, primero te pregunta:

- **Share and send** comparte el chat como **View** o **Edit** y después envía el mensaje. La persona recibe una sola notificación, la de la mención.
- **Send without sharing** envía el mensaje. La persona aparece nombrada y no recibe notificación.
- **Keep editing** deja el mensaje en el cuadro.

Solo el propietario puede compartir un chat. El chat de un proyecto se comparte a través del proyecto, así que a quien esté fuera del proyecto solo se le puede nombrar. Si el uso compartido falla después del envío, un aviso nombra a las personas que no recibieron la notificación.

### Quién está disponible { #presence }

Si tienes acceso al directorio, abre **Salas**: **Direct messages**, debajo de la lista, muestra a todas las personas de la organización, con un punto en la cara de quienes están disponibles.

La cara de una persona lleva un punto que indica si se le puede contactar ahora. Verde significa **Disponible**: tiene la consola abierta. Un punto oscuro significa **Concentración** y un anillo gris hueco, **Ausente**; ambos los fija la propia persona con una hora de fin y duran hasta entonces, incluso sin conexión. Sin punto significa **Desconectado**: nadie ha visto su consola en cinco minutos. Un lector de pantalla lee el estado, su hora de fin y la línea de texto de la persona.

El punto aparece en las caras de la parte superior de un chat compartido, en la cara del autor de un mensaje, en el menú `@`, en los chats de un proyecto, en un registro de tabla escrito por una persona, en la cara de la ficha de una persona y en tu propia cara al pie de la barra lateral. En el menú `@`, las personas disponibles aparecen primero. Una llegada o un cambio de estado se ve al instante; la desconexión, en menos de un minuto. Los agents conservan el punto descrito en [Tus agents en la barra lateral](#agents-sidebar).

El widget del dashboard **Who can be reached**, para los miembros que pueden ver a los miembros de la organización, cuenta quién está disponible ahora, reparte a los demás entre reunión, Concentración, Ausente y desconectados, y muestra las caras de quienes están disponibles. A ti no te cuenta.

Tu propio estado se fija en **Estado**, en el menú de la cuenta al pie de la barra lateral. **Concentración durante una hora** y **Ausente hasta** mañana a las nueve se fijan con un clic, según tu propio reloj. **Personalizado…** abre un diálogo para elegir Concentración o Ausente, una hora de fin en tu zona horaria y una línea de texto como «Vuelvo a las 15».

La concentración dura como máximo 24 horas y la ausencia, 30 días. Mientras dura tu concentración, una notificación push de que alguien te ha mencionado sigue llegando, pero sin sonido ni vibración; las demás notificaciones push no cambian. **Borrar estado** lo quita antes de que termine. Un estado pertenece a la organización que tienes abierta, y la opción del menú muestra el que ven ahora los demás.

Esta opción está desactivada de forma predeterminada. Activa **Mostrar reuniones de mi calendario** en **Estado** para todas tus organizaciones. Solo los miembros de la organización en la que conectaste cada calendario pueden ver cuándo estás en una reunión según ese calendario.

Un punto ámbar significa **En una reunión**: el calendario de Google o Microsoft que conectaste como cuenta propia en **Integraciones** ([Integraciones](integrations.md)) dice que estás ocupado, y los demás ven hasta cuándo. Nunca ven el título de la reunión, el lugar ni quién está invitado. La consola consulta ese calendario cada cinco minutos aproximadamente, así que una reunión aparece como mucho cinco minutos después de empezar. Un estado que fijas tú tiene prioridad sobre una reunión, y una reunión sobre Disponible.

Haz clic en la cara de una persona para abrir su ficha: su nombre, si se le puede contactar, su rol en la organización, su puesto, la hora donde está y hasta cinco proyectos en los que trabajáis los dos, con cuántos más hay. Un proyecto aparece solo si tú mismo puedes abrirlo.

La ficha se abre desde las caras de la parte superior de un chat compartido, desde la cara del autor de un mensaje y desde un registro de tabla escrito por una persona, para los miembros que pueden ver a los miembros de la organización. El puesto y la zona horaria son los que cada persona guarda en *What your agents know about you*, en **Ajustes → Perfil**.

Una tabla y un registro abierto muestran, en una línea sobre los registros, las caras de los compañeros que los tienen abiertos; un registro abierto como página propia las muestra bajo su título. Quien edita una celda en la cuadrícula aparece primero, con la columna, por ejemplo *Anna está editando la celda Due at*. Solo lo ven los miembros que pueden abrir la tabla, y una clave de API ni aparece ni ve quién está. Una persona desaparece cuando sale de la tabla o unos 45 segundos después de que su consola deje de indicar que sigue en ella.

Cada persona o clave de API puede mantener hasta ocho conexiones para recibir actualizaciones en directo. Si una novena pestaña deja de recibirlas, cierra otra pestaña y vuelve a cargar la novena. Todas tus pestañas comparten un límite de ocho cambios de posición en las tablas cada diez segundos. Tras varios cambios rápidos, la siguiente señal de presencia actualiza tu posición.

### Estado y el tablero de chats { #chat-board }

Un chat puede tener un estado: **To do**, **In progress** o **Done**. Se establece desde **Status** en el menú del chat en la lista, o desde las acciones de la conversación abierta. El estado pertenece al chat, no a ti: todas las personas que pueden abrirlo ven el mismo. Pueden cambiarlo su propietario y las personas con las que se compartió para editar; quien solo tiene acceso de lectura ve el estado pero no puede cambiarlo. **No status** lo borra.

Una marca de estado aparece delante del título del chat en la lista. Los chats terminados salen de sus grupos por fecha y pasan a un grupo **Done** plegado al final de la lista, de modo que el trabajo terminado sigue localizable sin ocupar el sitio de lo pendiente. Los chats no leídos, favoritos y de proyecto conservan sus propios grupos.

La lista plana no tiene grupos, así que allí un chat terminado se queda en su lugar. Para ver un solo estado, elígelo en **Status** dentro de **Filter and sort**; **No status** muestra los chats a los que nadie asignó uno. El grupo **Shared with you** se oculta mientras hay un filtro de estado activo.

El botón de tablero en la parte superior de la lista abre el **Chat board**: tus chats y los compartidos contigo, en una columna por estado, de **No status** a **Done**. En cada columna van primero los chats que necesitan a alguien, y su tarjeta lo dice. **Waiting for you** significa que un agente pide una aprobación o una respuesta; la tarjeta muestra lo que pide y un botón que la abre. Siguen **Agent at work** y **To read**, para respuestas terminadas que aún no has abierto.

Cambia el estado arrastrando una tarjeta a otra columna, o en **Move to**, en el menú de la tarjeta. En un teléfono, arrástrala por el asa de su izquierda. Un chat compartido contigo solo para ver se puede abrir desde el tablero, pero no mover. El tablero lee los 100 chats más recientes de cada estado e indica cuántos hay en total; los archivados no aparecen.

### Salas { #rooms }

Las salas están habilitadas de forma predeterminada. Los propietarios y administradores pueden desactivar **Salas** en los ajustes de gobernanza de la organización. Esto suspende el acceso a todas las salas, incluida **Global**, y a los mensajes directos, y los oculta en la consola y en la búsqueda. Al volver a activarlas, se recuperan las mismas salas, el historial de mensajes y el estado de lectura, según las reglas habituales de retención y pertenencia.

Una sala es una conversación que las personas comparten por pertenencia. **Salas** tiene su propio lugar en la navegación, en `/room`, separado de tus chats con agentes en `/chat`. La lista muestra las salas en las que estás. Un candado marca una sala privada. Un enlace que abría una sala en el chat sigue funcionando y lleva a la sala.

Una sola búsqueda encuentra una sala o una persona por su nombre. **Filter and sort**, junto al encabezado, muestra solo las salas abiertas o privadas y las ordena por nombre, mensajes sin leer o menciones. La elección se guarda para tu cuenta en este navegador, aparte de la lista de chats. En el móvil la lista ocupa la pantalla y la flecha de una sala abierta vuelve a ella.

- **Nueva sala**, tras el signo más junto al encabezado, abre una. Dale un nombre y elige quién puede encontrarla; la descripción está en **Advanced options**. Las salas **Abiertas** aparecen para toda la organización, que puede unirse; en las **Privadas** solo están las personas que añadas. Tú eres su propietario. Todos los roles integrados salvo Viewer pueden abrir una sala. Los roles personalizados necesitan el permiso `rooms:create`.
- **Explorar salas**, tras el mismo signo más, muestra las salas abiertas en las que no estás, con su propósito y cuántas personas tiene. **Unirse** te añade a la sala y la abre. Usa las flechas bajo la lista para ver las diez salas siguientes. La lista siempre muestra todas las salas a las que perteneces. La opción está desactivada cuando no hay ninguna sala a la que unirse.
- El menú de una sala en la lista tiene **Miembros**: todos los que están en ella, y **Salir de la sala**. Su propietario también añade y quita personas ahí, y en **Ajustes** cambia el nombre, la descripción y la visibilidad, o la archiva.
- **Mute notifications**, la campana junto al nombre de una sala y, en el teléfono, en su menú, evita que sus mensajes lleguen a tu móvil y a tu navegador. La sala sigue mostrando cuántos no has leído, sin sumarlos al número junto a **Rooms**, y un mensaje que te nombra se avisa igualmente. La sala **Global** empieza silenciada para todos. Consulta [push](mobile.md#push).

**Global** es la sala de toda la organización, marcada con un globo terráqueo y siempre al principio de la lista. Existe desde el primer día de la organización y todos están en ella: unirte a la organización te añade a la sala, y dejarla te saca de ella. Una organización personal la recibe con su segundo miembro. Nadie puede salir por su cuenta ni ser expulsado de ella, y no se puede hacer privada ni archivar. Sus propietarios, al principio los de la organización, pueden cambiar el nombre y la descripción. La pertenencia a Global y sus propietarios siguen los cambios de la organización mientras las salas están desactivadas. Los avisos de entrada y salida se suspenden durante ese tiempo.

Una sala dice quién se ha unido y quién ha salido en una línea discreta entre los mensajes; varias personas que llegan juntas comparten línea. Estas líneas no cuentan como no leídas, y los agentes consultados en la sala no las ven.

Las salas abiertas tienen nombres únicos en la organización. Las salas privadas pueden compartir nombre con otras salas. Para abrir una sala privada, elige un nombre que no use ninguna sala abierta.

Solo las personas de una sala la leen, sea cual sea su rol, así que un administrador que no está en una sala privada no la ve. Cuando el propietario sale, pasa a serlo quien se unió primero después de él; cuando sale la última persona, la sala se archiva. Quien deja la organización, o borra su cuenta, deja también sus salas.

Cuando sale el último miembro, el archivo pasa a ser privado y el nombre vuelve a estar disponible. Las personas ajenas a la sala solo ven datos operativos en el registro de la ejecución, como la duración y el consumo. Solo los miembros actuales de la sala pueden ver la vista previa de la pregunta, leer la conversación y abrir los archivos de la ejecución. Si al volver a conectarte no se confirma la entrega, revisa la sala antes de reenviar el mensaje. El reintento conserva el ID original del mensaje.

Una sala abierta tiene una cabecera con su nombre, su propósito y cuántas personas y agentes hay en ella; los agentes son los que han respondido allí. Las caras abren **Miembros**. Para preguntar a un agente, nómbralo con `@` en el cuadro de mensaje.

En salas e hilos, todos los mensajes aparecen a la izquierda, incluidos los tuyos. Si una persona envía varios mensajes seguidos el mismo día con un intervalo de hasta cinco minutos entre ellos, su nombre y su foto aparecen una sola vez. Puedes reaccionar a cada mensaje o eliminarlo por separado. El nombre de un agente lleva la marca **agente**. Un punto en una cara, en la cabecera y junto a los mensajes, marca a alguien que tiene la sala abierta ahora. Sobre el cuadro de mensaje, una línea dice quién está escribiendo y qué agente está respondiendo.

Las personas de una sala se escriben entre sí en ella. Un mensaje llega a la vez a todos los miembros, y un agente solo responde si alguien lo nombra. Nombrar a un miembro con `@` le avisa en [la bandeja](#the-bell). Alguien nombrado que no está en la sala solo queda nombrado: no recibe aviso y la sala no se comparte con esa persona. Si la sala es tuya, una línea sobre el cuadro de mensaje te ofrece añadirla.

Nombrar a un agente con `@` le hace una pregunta. Elige un agente que puedas ejecutar con un modelo de la organización. En la sala no se pueden usar agentes que requieran una clave personal para el modelo. Todos los miembros ven la respuesta mientras se escribe. El agente se ejecuta como tú y cuenta para tus presupuestos. Recuerda la sala y no a ti: no usa tu memoria, tus cuentas personales ni tu navegador con sesión iniciada.

Cada llamada MCP requiere una aprobación individual, incluso para leer datos. También la requiere cada uso de una cuenta conectada por la organización (como Gmail o Slack), de un bot de mensajería y del terminal con carpetas montadas. Lo mismo ocurre cada vez que el agente o uno de sus subagentes busca en una colección conectada o abre una imagen de un documento. Una aprobación general no autoriza estas lecturas. Antes de aprobarla, comprueba qué va a leer el agente, ya que toda la sala verá su respuesta. El espacio de trabajo dura solo una respuesta.

En las salas, el agente y sus subagentes solo pueden consultar los archivos de contexto vinculados bajo demanda. Incluso los archivos configurados con `inject` quedan fuera de las instrucciones iniciales. Un miembro de la sala con permiso para aprobar debe autorizar por separado la consulta de nombres y descripciones y cada lectura de un archivo. Si el agente tiene desactivada la herramienta de lectura, estos archivos no están disponibles en la sala.

Cuando un agente al que se preguntó en una sala espera una [aprobación](governance.md#approvals), la llamada que quiere hacer aparece bajo su mensaje para todos en la sala. Solo quien preguntó al agente puede aprobar una llamada a una herramienta de la plataforma. Las demás llamadas MCP y las lecturas de colecciones requieren la decisión de un miembro de la sala con permiso para decidir sobre las aprobaciones. Los demás ven la llamada y a quién espera, sin botones. Cuando alguien responde, todos en la sala ven a la vez que se aprobó o se rechazó, y quién lo hizo, y el agente sigue respondiendo donde se le preguntó: en la sala o en su hilo.

Solo los miembros actuales de la sala pueden ver la llamada y decidir sobre ella. Esto también se aplica a la cola de aprobaciones y a su exportación en CSV. Una persona con permiso para aprobar que no pertenece a la sala no puede decidir sobre la llamada.

En las llamadas de sala, la lista de destinatarios del agente se limita a los miembros actuales. Quien deba aprobar su propia llamada a la plataforma también recibe un aviso mientras siga en la sala. Al salir, el aviso desaparece y se omite el correo pendiente.

Solo los miembros actuales de la sala pueden consultar o cambiar el resultado de una ejecución en ella, incluidas la valoración y las notas.

Para ver o controlar el navegador o el escritorio de una ejecución en la sala también debes seguir siendo miembro, aunque hayas iniciado la ejecución. El servidor comprueba tu pertenencia al conectarte, antes de cada comando y cada 30 segundos mientras observas. Las claves de API de la organización no permiten abrir esta vista. Al salir de la sala, sus ejecuciones desaparecen de la actividad de los agentes.

Cuando un agente trabaja en una sala o utiliza contenido de ella, las trazas de Logfire excluyen los mensajes, las respuestas y los argumentos y resultados de las herramientas. Esto también se aplica a las tareas delegadas, aunque el agente suela registrar todo el contenido. El tiempo de ejecución y el número de tokens siguen disponibles.

En la aplicación móvil puedes escribir a otras personas sin dar tu consentimiento para el tratamiento de datos con IA. La aplicación te pide permiso cuando mencionas a un agente o respondes en su hilo. El borrador permanece en el cuadro de texto.

Cada persona dispone de ocho conexiones de actualización en tiempo real entre todas sus pestañas y claves de API. El límite por organización es de 256. Si alcanzas el límite, cierra una pestaña que no uses y vuelve a conectarte.

El chat aplica los mismos límites de conexión con un contador aparte. Si llegan demasiados mensajes a la vez, espera unos segundos y elige **Volver a enviar**. Si tu organización alcanza el [límite de almacenamiento](configuration.md#rate-limiting), contacta con tu administrador.

Si el envío falla o falta la confirmación, los mensajes siguientes esperan hasta que vuelvas a enviar el primero, lo quites de la cola o llegue la confirmación. Podéis seguir hablando mientras un agente espera una respuesta.

En el teléfono, la barra superior muestra el nombre de la sala. Abre el menú para añadir un agente, ver los miembros o, si eres propietario, cambiar la configuración. Las respuestas a mensajes antiguos muestran un enlace al hilo. Ábrelo para cargar los mensajes anteriores.

**Responder** en un mensaje de una sala abre su hilo junto a la sala, y puedes seguir escribiendo en la sala mientras el hilo está abierto. El mensaje muestra cuántas respuestas tiene debajo, quién las escribió y cuándo llegó la última. Una respuesta a una respuesta se queda en el mismo hilo. Un agente responde bajo el mensaje que le preguntó, y el hilo se abre para quien preguntó. Si el agente espera una decisión, la sala lo indica bajo la pregunta. En un hilo bajo una pregunta a un agente, o bajo su mensaje, cada respuesta vuelve a preguntar a ese agente, sin necesidad de nombrarlo. En cualquier otro hilo que empezó una persona, las personas se escriben entre sí y nombran a un agente con `@` para preguntarle. **Responder** en un mensaje del hilo lo cita, para que se vea a cuál contestas. Un agente que responde en una sala parte del hilo en el que le preguntaron y de los mensajes anteriores, y puede abrir por sí mismo todo lo demás: la conversación entera, cualquier hilo y cualquier archivo, página a página. Arrastra el borde de un hilo para ensancharlo. Lo que guarda la sala se abre en el mismo sitio: el hilo espera debajo, con la respuesta que escribías, y el primer botón junto a las pestañas del panel vuelve a él.

Usa **+**, arrastra o pega hasta 20 fotos, grabaciones o documentos. Puedes enviar archivos sin texto. Un agente al que se pregunta en la sala puede abrir cualquier archivo compartido en ella, también los anteriores, si su modelo o entorno de trabajo lo admite. La sala ve la respuesta. Las instrucciones omiten tu perfil, tu horario laboral, tu correo y tus grupos.

Selecciona una foto en un chat o una sala para verla en toda la ventana. Selecciónala otra vez para ampliarla, pasa de una foto a otra con las flechas y ciérrala con Escape. Desde ahí también puedes descargarla.

La cara sonriente del cuadro de mensaje inserta emojis. También puedes escribir una cara como `:)` o `<3`, que se convierte en emoji al momento; Retroceso justo después devuelve lo que escribiste. Usa las acciones de un mensaje para reaccionar o responder. Si escribes en un hilo, el indicador aparece solo allí. La tarjeta del enlace muestra la dirección de forma local. Abre la vista previa para pedir el título y la descripción de una página pública HTTPS. El servidor omite las direcciones con credenciales o parámetros de consulta. Pulsa **×** para ocultar la tarjeta durante esta visita.

Puedes ocultar un mensaje para ti en todos tus dispositivos. Al eliminar tu mensaje para todos, se borran el contenido y los archivos de la sala. Las respuestas siguen en el hilo. Los propietarios de la sala también pueden moderar los mensajes de otras personas. No se pueden retirar copias ya descargadas o enviadas a un modelo.

La fila de una sala en la lista cuenta los mensajes que no has leído desde la última vez que la abriste, con una `@` cuando alguno te nombra; abrir la sala los marca como leídos. Un teléfono con un número dice cuántas personas hablan allí ahora. La tarjeta **Salas** del panel muestra las salas en las que estás, primero las que te nombran y las que tienen más mensajes sin leer.

**Chat** y **Rooms** en la navegación llevan un punto que parpadea mientras queda algo sin leer: chats con una respuesta que no has abierto, y mensajes en tus salas y mensajes directos. El punto de las salas se vuelve violeta cuando uno de los mensajes te nombra. Señala un punto para ver el número.

Una sala a la que vuelves se abre donde la dejaste: una línea **New** aparece sobre el primer mensaje que no has leído. Un mensaje que te nombra destaca en la sala con un fondo de color. Las caras pequeñas bajo un mensaje muestran quién ha leído la sala hasta ahí; selecciónalas, o **Who read it** en las acciones de un mensaje, para ver quién lo ha leído y quién no. Un mensaje que llega mientras la consola está en una pestaña tapada por otra cuenta como leído cuando vuelves a ella.

### Lo que guarda una sala { #room-keeps }

Las acciones de un mensaje incluyen lo que la sala no debe perder. **Pin in the room** mantiene a mano un mensaje, con sus archivos y enlaces. **Keep as a decision** pide una frase con lo acordado y anota quién la guardó y cuándo. **Make a task** da el mensaje a una persona de la sala o a un agente, y el mensaje muestra quién la tiene y en qué punto está. Una tarea o una decisión no necesita un mensaje previo: **New task** y **New decision** en el panel publican lo que escribes como mensaje y lo guardan.

Todo está en el panel junto a los mensajes, donde las tareas, las decisiones, lo fijado, lo programado y los archivos de la sala están uno debajo de otro. El botón al final de la cabecera lo abre y lo cierra, y cuenta lo que se guarda; en el móvil, ábrelo desde el menú de la sala o la línea bajo su nombre. Cada entrada lleva a su mensaje, y cada archivo dice quién lo compartió y cuándo.

Una tarea dada a un agente empieza de inmediato, con tu acceso y tu presupuesto. El resultado te llega para que lo revises. La sala ve el estado, no el resultado, hasta que lo compartas. Las tareas de la sala son también un tablero en [Tables](virtual-tables.md), que solo ven los miembros de la sala.

**Tareas** las muestra por estado, un estado debajo de otro. Arrastra una tarea a otro estado o cambia su estado desde su menú. Cuando la sala ya tiene una tarea, **Open the task board** lleva a la tabla y la crea si no existe, lo que requiere permiso para crear tablas. Cualquiera en la sala puede fijar, guardar decisiones y cambiar el estado de una tarea.

- **Start a poll**, tras **+** en el cuadro de mensaje, pide a la sala que vote. Indica hasta diez respuestas y si se pueden elegir varias. Todos ven quién eligió qué y pueden cambiar su voto hasta que termine la votación. La termina quien la inició o un propietario de la sala. Un agente consultado en la sala puede poner una votación bajo su respuesta. Un voto nunca aprueba una acción.
- **Send later** aparece allí cuando has escrito algo. El mensaje sale en tu nombre a la hora que elijas. Solo tú ves que espera y puedes quitarlo hasta entonces. Si para entonces has dejado la sala o está archivada, el mensaje no se envía y la lista dice por qué. Un mensaje con archivos, o que nombra a un agente, no puede esperar; para un agente usa una [rutina](triggers.md).
- **Search messages and files**, en la cabecera de la sala, encuentra mensajes y nombres de archivo que contienen cada palabra escrita. Un resultado se abre en su lugar en la sala.

Cuando vuelves tras ocho horas o más, o a diez o más mensajes sin leer, la sala se abre con una línea **While you were away** encima de la conversación. Ábrela para ver lo que se decidió, los mensajes que te nombran, tus tareas abiertas, una votación sin tu respuesta y los archivos compartidos. Cita la sala; ningún modelo lo escribe.

### Un agente trabajando en una sala { #room-work }

Todos en la sala ven los pasos de un agente mientras trabaja. Una línea sobre el cuadro de mensaje dice qué agente tiene el trabajo y cuáles de los nombrados en el mismo mensaje responden después. Cuando un agente pasa el trabajo a otro en el mismo hilo, la línea lo sigue. Cualquiera en la sala puede detener al agente con el botón del cuadro de mensaje. El agente trabaja con el acceso de la persona que lo consultó.

Una [rutina](triggers.md) puede publicar sus respuestas en una sala, por ejemplo un plan cada lunes por la mañana. Elige la sala en **Post in a room**. La rutina publica allí mientras quien la creó esté en la sala. Si otra persona edita la rutina, deja de publicar.

### Llamadas de voz en una sala { #room-calls }

El botón de teléfono en la cabecera de una sala inicia una llamada de voz. No se programa nada y pueden participar hasta ocho personas. Mientras dura, todos en la sala la ven bajo la cabecera, con quién habla y desde cuándo, y se unen allí con **Join**. Quienes están en la llamada ven un anillo alrededor de la cara de quien habla. La llamada también empieza como un mensaje en la sala, así que quienes no estaban ven que comenzó y la sala les queda sin leer.

La llamada te acompaña en otras páginas de la consola, en una ventana pequeña, hasta que la dejes o cierres la pestaña. **Notes** es un único texto en el que escriben todos los de la llamada. Cuando sale la última persona, el mensaje dice quién participó y cuánto duró, y contiene las notas, que quedan como decisión.

El sonido va directamente entre los navegadores. La plataforma no lo graba ni lo oye. Entre redes distintas, los navegadores suelen necesitar ayuda para alcanzarse; un administrador la configura con los [ajustes `ROOM_CALL_*`](configuration.md#rate-limiting). Sin ella, una llamada puede funcionar en una oficina y quedar muda entre dos; la llamada dice entonces con quién no hay sonido.

### Mensajes directos { #direct-messages }

**Direct messages**, bajo las salas, lista a tus compañeros, de diez en diez: primero aquellos con los que ya hablas, con lo no leído arriba, y después los demás por nombre. Selecciona a una persona para abrir vuestra conversación o empezarla; **Message** en la tarjeta de una persona hace lo mismo. Ver la lista completa necesita `members:view`; sin él ves las conversaciones que ya tienes. Cada conversación es una sala privada de exactamente dos, así que todo lo anterior funciona en ella, pero no se puede añadir a nadie y nadie puede salir. Hay una por pareja y no cuenta para los límites de salas. Para empezarla hace falta `rooms:create`.

## Activity { #activity }

**Ejecuciones** es una sola tabla con todo lo ocurrido: el trabajo de los agents y las llamadas a modelos para indexar, buscar, probar embeddings y resumir conversaciones. Una llamada muestra su operación y su documento donde una ejecución muestra su agent. **Tipo**, en **Filtros**, limita la lista a las ejecuciones de agents o a una clase de llamada; un filtro que describe una ejecución, como el agent o el estado, muestra solo ejecuciones.

Selecciona una llamada para abrirla en el mismo panel que un run, con su propio enlace, y consultar la entrada, la imagen, el texto generado o los vectores. Las llamadas anteriores a la actualización no tienen un registro individual. La lista requiere `runs:view` y comprueba el acceso actual a la base de conocimiento.

De los resúmenes de conversación solo se guarda el número de mensajes. El coste de una llamada hecha para una ejecución ya forma parte de esa ejecución y por eso aparece en gris. La **exportación CSV** ofrece un archivo de ejecuciones y otro de llamadas, cada uno del periodo elegido y sin el contenido de las solicitudes y respuestas.

**Activity** muestra a quien tiene `runs:view` los runs de la organización: las
conversaciones, los agents de la organización respondiendo casos de eval y los
agents propios de la plataforma trabajando. Quién puede leer un run y su
transcripción no depende del tipo de run.

El run de un agent de la plataforma muestra su nombre en la columna Agent y una
etiqueta junto a su superficie: **Improve** para el asistente, **Grader** para el
juez, **Knowledge gaps** para el clasificador y el redactor, y **Test
questions** para el generador de casos. Un agent que responde un caso de eval
lleva **Eval**. Junto a la etiqueta hay un enlace a donde se lee ese trabajo: la
sesión de Improve, el eval run, el tema de la carencia o el dataset.

El filtro **Source** reduce la lista a un tipo de trabajo. Empieza en todas las fuentes,
así que un enlace desde un borrador o una sesión a su run llega a una fila que la lista
muestra:

- **Agent work** - lo que se pidió a los agents, también rutinas, workflows y tablas.
- **Started by a person** - la parte de ese trabajo que las personas iniciaron ellas
  mismas. Elige también una persona y la lista muestra lo que el dashboard cuenta como su
  uso.
- **Improve and evals** y **System agents** - los evals y los agents propios de la
  plataforma.
- **Platform work** - lo que la plataforma hace por las personas por su cuenta, y las
  revisiones de una vigilancia que no encontraron nada. Consulta
  [qué cuenta como trabajo de la plataforma](governance.md#what-the-dashboards-aggregates-show).

Activity se abre sin el trabajo de la plataforma. Si eso deja runs fuera, una línea sobre
la lista dice cuántos son y cuánto costaron: **Show them** los añade y **Leave them out**
los vuelve a ocultar. Un `+` tras el coste significa «al menos esa cantidad»: algunos de
esos runs no se pudieron tarifar por completo. El número de la pestaña **Runs** y **Export
CSV** siguen la misma elección. Borrar los filtros o cambiar el periodo no la cambia.

Un run que espera la decisión de una persona siempre aparece en la lista.

La columna **Surface** llama a cada run por lo que fue: **Watch check**, **Channel reply**
o **Platform work**. La superficie **Watch check** muestra cada revisión, y una que no
encontró nada lleva la marca **Nothing new**. La superficie **Follow-ups** contiene solo
trabajo de la plataforma. Bajo la revisión de una vigilancia está lo que esta busca, para
quien pueda abrir la configuración del agent sobre el que corre.

El filtro de **grupo** limita **Runs** y **Spend** a las personas que están hoy en un
[grupo](departments.md), y se mantiene al cambiar de pestaña. Quien está en dos grupos
cuenta en los dos, y quien salió de un grupo ya no cuenta en él. La lista, la línea sobre
el trabajo de la plataforma, **Export CSV** y cada tabla de **Spend** contienen entonces
solo los runs de ese grupo. No se muestra lo que pertenece a toda la organización: el mes
en curso, el mes de un agent frente a su budget, el coste de la indexación ni la
comparación de las versiones de un agent. Una organización sin grupos no tiene este
filtro.

El nombre del grupo elegido está junto a **Filters**; selecciónalo para quitar el filtro.
**Approvals** nunca se limita: la cola dice entonces que es la de toda la organización, y
su pestaña no muestra ningún número.

**Spend → By agent** da a cada agent una tarjeta con lo que costaron sus propios runs, y
debajo una línea **Platform work**. Juntas son lo que costaron los runs del agent. El mes de un agent frente a su budget incluye las dos,
porque el budget cuenta las dos. El nombre de un agent abre los runs que cuenta su tarjeta.
Lo que hizo para otro agent está en la tarjeta de ese otro, así que la lista lo deja fuera y
lo dice, y **Show that too** lo añade.

Las tarjetas **By version** sobre esa lista siguen la misma elección: cuentan lo que el agent
hizo para otro agent solo cuando la lista lo muestra. Los demás filtros de la lista no
cambian las tarjetas.

**Spend → By person** cuenta lo que los agents hicieron para cada persona y, al lado, el
trabajo de la plataforma. **Runs** es lo que la persona inició ella misma. **Automatic** es
lo que se ejecutó en su nombre sin ella: rutinas, vigilancias que encontraron algo, columnas
de tablas, workflows que arrancaron solos y respuestas en canales. Las dos columnas suman la
lista que abre el nombre de la persona, y **Cost** cubre ambas. Si solo la plataforma
trabajó para alguien, las dos son 0 y el nombre abre ese trabajo. Un teléfono no muestra
ninguna de las dos.

**Automatic** cuenta también a las personas sin cuenta que usaron una página o un widget
publicados por esa persona, o un agent que ella añadió a un canal. La excepción es un chat
privado de WhatsApp con un bot que responde a personas sin cuenta: allí el agent responde en
su propio nombre, así que esos runs no pertenecen a nadie.

Los evals, las mejoras y la indexación tampoco pertenecen a nadie, así que una frase bajo la
tabla dice cuánto del gasto de arriba deja fuera.

**Spend → Platform work** muestra de qué constaba el trabajo de la plataforma: el resumen
diario, el mantenimiento de la memoria, las preguntas de seguimiento, las decisiones de
participar en un canal y las revisiones de una vigilancia que no encontraron nada. **Other
platform work** reúne lo que se registró sin tipo, así que las filas suman el total. El nombre
de una fila abre los runs que cuenta. La lista muestra ese tipo junto a sus filtros, y ahí se
puede quitar.

La frase bajo esa tabla dice dónde se limita o se desactiva cada cosa: en **AI & services**, en
**Routines** o en los ajustes de un agent. El lugar es un enlace si puedes abrirlo. Las tablas
por agent y por persona tienen un enlace a esta.

**By agent**, **By provider** y **By key** tienen una frase parecida para toda la
organización: cuánto del gasto de arriba no está en ninguna de sus filas. **Runs** no
cuenta lo mismo en todas las tablas: por proveedor y por clave cuenta todos los runs,
también el trabajo de la plataforma y las tareas que un agent encargó a otro.

La dirección de la página conserva los filtros de la lista, la elección sobre el trabajo
de la plataforma, la pestaña abierta y cómo reparte el coste **Spend**, así que un enlace
compartido abre la misma vista. Por ejemplo, `/runs?tab=spend&by=person` abre el coste
por persona.

### Respuestas parciales { #partial-answers }

Un run que se completó con una respuesta que no es todo lo que se pidió lleva una
insignia **Partial**: en el historial de runs, en el run enfocado, en los runs de un
trigger y bajo una respuesta del chat. Pasa el cursor para ver el motivo (consulta
los [estados del run](concepts.md#run)). En el dashboard, **Outcomes** tiene una fila
Partial para ellos; las cuotas de completados en las tarjetas Summary y Activity
cuentan solo los completados limpios.

**Problems**, en el filtro **Status**, muestra todos los runs que no hicieron su trabajo:
fallaron, los detuvo un presupuesto o un [guardrail](reference/capabilities.md#guardrails),
o [se detuvieron por repetirse](governance.md#step-limits). El historial de una rutina y el
dashboard marcan como fallidos los mismos runs.

El filtro **Status** muestra las respuestas parciales solas en **Partial answers**, o junto a los runs que
fallaron en **Problems and partial answers**. Lo segundo es lo que muestra **Recent
failures** en el dashboard, y lo que abre su **See all**.

## Para qué sirve cada área { #what-each-area-is-for }

**Overview** (Dashboard), **Chat** e **Inbox** encabezan la barra lateral.
**Build & manage** muestra por defecto Agents, Workflows, Routines,
[Event sources](triggers.md#reusable-event-sources) y Apps; después aparecen los Projects.
Los selectores de fuente de rutinas y workflows también enlazan a las fuentes de
eventos. Se siguen aplicando las preferencias explícitas de navegación, tanto
las del rol de la organización como las personales.

**Knowledge** comienza plegado e incluye Knowledge bases, Tables, Skills,
Context y Documents. Se recuerda la elección manual de abrirlo o cerrarlo.
**Monitoring** reúne Activity y Background work y también comienza plegado.

**Connections** (MCP servers, Channels, Remote agents, Vault, Sandboxes) y
**Organization** (Organizations, Groups) siguen siendo plegables y recuerdan la
elección. Un grupo que contiene la página actual siempre se abre para mantenerla visible.

| Área              | Contiene                                                                                          | Lee                                                                         |
| ----------------- | ------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------- |
| **Agents**        | El catálogo, el Builder, las versiones, el uso compartido, las pruebas, la actividad              | [Tu primer agent](first-agent.md)                                           |
| **Chat**          | Hablar con un agent publicado                                                                     | [Superficies](channels.md)                                                  |
| **Knowledge**     | Colecciones, documentos, fuentes de sincronización, ajustes de ingesta                            | [Procesamiento de archivos](file-processing.md)                             |
| **Skills**        | Procedimientos escritos que un agent carga cuando hacen falta                                     | [Skills](skills.md)                                                         |
| **Context**       | Conocimiento permanente ligado a muchos agents                                                    | [Archivos de contexto](context.md)                                          |
| **Tables**        | Registros tipados y sus columnas, vistos como tabla, tablero kanban, lista, calendario o cronología | [Virtual Tables](virtual-tables.md)                                         |
| **Workflows**     | Automatizaciones de varios pasos que ejecutan tus agents, construidas en un lienzo                | [Workflows](workflows.md)                                                   |
| **Datasets**      | Casos de prueba versionados, importados, exportados o añadidos desde una respuesta valorada       | [Datasets](datasets.md)                                                     |
| **Routines**      | Horarios y disparadores por evento                                                                | [Disparadores](triggers.md)                                                 |
| **Runs**          | Qué se ejecutó, cuánto costó, qué tocó, si falló                                                  | [Governance](governance.md#audit)                                           |
| **Documents**     | Todos los archivos que los agents guardan para ti: lo que adjuntaste y lo que escribieron         | [La sandbox](sandbox.md#what-the-file-browser-shows-and-what-it-leaves-out) |
| **Sandboxes**     | Dónde ejecutan código los agents: hosts, sesiones en curso, política                              | [La sandbox](sandbox.md)                                                    |
| **MCP servers**   | Conexiones a herramientas externas, personales y de toda la organización                          | [MCP](mcp.md)                                                               |
| **Channels**      | Bots de Slack, Teams, Telegram y Mattermost, widgets, páginas alojadas                            | [Superficies](channels.md)                                                  |
| **Remote agents** | Agents de otros proveedores, registrados por su agent card de A2A, en los que delegan los agents  | [Capabilities](reference/capabilities.md#remote-agents)                     |
| **Vault**         | Credenciales, selladas por organización                                                           | [Secretos](secrets.md)                                                      |
| **Organizations** | Miembros, roles, invitaciones                                                                     | [Permisos](permissions.md)                                                  |
| **Settings**      | Providers, valores de ingesta por defecto, notificaciones, tu propio perfil                       | [Configuración](configuration.md)                                           |
| **Admin**         | El despliegue en sí: usuarios, inquilinos, sistema, jobs en segundo plano, ajustes del despliegue | [El despliegue](deployment.md)                                              |

El catálogo de **Agents** se puede filtrar por **category** y **tag** — las
etiquetas editables y locales a la organización que se muestran en la tarjeta de
cada agent. Cada filtro es un menú de las etiquetas de los agents que puedes ver;
marca varias para ampliarlo. Las categories y los tags de un agent los mantienes desde su página
de detalle, junto a los controles del avatar, y el cambio surte efecto al
momento, sin publicar una nueva versión.

La pestaña **History** de un agente reúne sus versiones publicadas, con lo que cambió cada una
en palabras sencillas, y sus entornos con nombre y, para quien puede leer sus runs, su **Improvement history**: cada
sesión de Improve, qué midió, qué se decidió y cuánto costó. Una sesión terminada
abre su asistente solo para leer, con lo decidido en su último paso; consulte el
[historial de mejoras](authoring.md#improvement-history).

**Ajustes de la organización** reúne en una fila Miembros, IA y servicios, Grupos, Directorio, Presupuesto y aprobaciones, Seguridad, Retención de datos, Informes, Actividad de cuentas y Roles. Las pestañas visibles dependen de tus permisos. Busca miembros por nombre o correo, filtra por rol y consulta su última acción auditada. Abre los detalles de un miembro para ver su fecha de incorporación y las acciones disponibles. **Editar espacio de trabajo** abre el diálogo de nombre y avatar. Los borradores se conservan al alternar entre Miembros, Presupuesto y aprobaciones, Seguridad e IA y servicios. Los enlaces existentes con `?tab=profile`, `?tab=voice` y `?tab=proactivity` siguen abriendo sus ajustes.

Para eliminar de forma permanente un espacio de trabajo compartido del que eres propietario,
abre **Ajustes de la organización → Seguridad** y elige **Eliminar organización**. Escribe
el slug de la organización para confirmar. Los espacios de trabajo personales quedan excluidos
de esta opción.

**Roles** muestra inicialmente tu rol asignado en la organización, si está disponible. Elige **Todos los roles** para comparar las columnas. En **Directorio**, busca por grupo del directorio, grupo de la organización o rol asignado. **Retención de datos** distingue los plazos heredados de una solicitud explícita de conservación indefinida y muestra al lado la política efectiva.

El informe diario y las sugerencias son un servicio con una sola configuración. Su tarjeta también muestra gasto y ejecuciones recientes. El mantenimiento de memoria tiene modelo y presupuesto propios. En una organización nueva ambos servicios, junto con la supervisión, empiezan activados y esperan un modelo: nada que lo llame se ejecuta hasta elegirlo. Una vez al día, el informe de la mañana recuerda el modelo de las sugerencias a quien pueda elegirlo, con un enlace a **AI & services**. No menciona el del mantenimiento de memoria, y los chats que terminan antes de elegirlo no se leen, ni siquiera después.

AI Architect conserva el interruptor de disponibilidad, sin otra acción del Builder, editor de saludo ni despliegue. Los demás servicios comparten el mismo encabezado de tarjeta, sin mosaico de icono; solo se despliegan cuando contienen ajustes editables.

**Editar espacio** abre un diálogo para nombre, avatar y color que protege los cambios sin guardar. IA y servicios comienza con servicios en segundo plano, seguido del Arquitecto de IA, sugerencias y monitorización, y Voz. Desplegar la configuración conserva los borradores. Cada control mantiene sus permisos. Los enlaces antiguos `?tab=profile` abren el diálogo del espacio; `?tab=voice` y `?tab=proactivity` abren sus ajustes en IA y servicios.

Al iniciar sesión, las invitaciones dirigidas al correo de la cuenta también aparecen en la consola y el onboarding, sin abrir el enlace del mensaje. La persona elige una organización y acepta explícitamente; Más tarde mantiene disponible el acceso a Invitaciones. Solo aparecen invitaciones vigentes al correo actual, sin enlaces compartidos ni organizaciones de las que ya se es miembro. Aceptar cambia a la organización elegida y abre su bienvenida. El servidor no devuelve el token de invitación en esta bandeja.

La bandeja exige demostrar el acceso al correo en la sesión actual: un nuevo acceso por OAuth con correo verificado o un enlace de acceso vinculado a esa dirección. La prueba no se transfiere a otra sesión ni a una dirección cambiada. Una contraseña no demuestra quién lee el correo, así que una sesión solo con contraseña o antigua no ve ninguna lista. Cualquiera puede aceptar mediante el enlace original de la invitación, incluso en instalaciones sin proveedor de correo. **Mostrar más invitaciones** carga otras páginas; el acceso al logotipo comprueba la invitación concreta independientemente de su página.

Para que la lista no quede vacía sin explicación, el onboarding muestra a esa sesión **Email me a sign-in link** en su lugar. Envía el enlace de acceso por correo habitual a la dirección de la cuenta; abrirlo demuestra el acceso al buzón y vuelve a la misma página. La propuesta aparece solo donde el despliegue permite el acceso local, que incluye los enlaces de acceso por correo; de lo contrario el servidor rechaza el enlace. El aviso de invitaciones de toda la cuenta permanece en silencio en lugar de preguntar en cada página.

El onboarding ofrece la lista y el enlace solo a una cuenta que aún no tiene empresa: a quien el registro colocó en la empresa, a quien se unió por una invitación o a quien administra el despliegue no se le pide demostrar un buzón en medio de la configuración.

Los puntos ámbar señalan pestañas de organización y tarjetas de voz, sugerencias nocturnas, mantenimiento de memoria y Architect cuando falta configuración o las sugerencias están desactivadas. Al pasar el cursor o enfocar el punto aparece una explicación; pulsarlo la mantiene abierta. Los indicadores usan valores guardados, desaparecen al completar la configuración y respetan los permisos de edición. Las sugerencias desactivadas se presentan como una opción, no como un error. La tarjeta de notificaciones iPhone también señala la falta de una clave Apple. La preferencia de movimiento reducido desactiva la animación.

Los accesos guardados del navegador usan un panel compacto de ancho completo, sin estirar una sola entrada hasta ocupar toda la página. Los servicios conocidos muestran su marca integrada; los demás sitios usan su propio favicon sin enviar el referente y un globo si la imagen no está disponible.

## Idiomas { #languages }

La consola habla inglés, polaco, alemán, turco, francés, neerlandés, portugués de Brasil ucraniano, vietnamita, chino simplificado, chino tradicional, búlgaro, italiano y rumano. La primera
tarjeta del recorrido ofrece todos los idiomas, y
el menú de la cuenta cambia el idioma en cualquier momento; la elección se guarda
en tu cuenta, así que la consola se abre en él en cada dispositivo en el que
inicias sesión. También puedes pedir expresamente a un agente que cambie el idioma de la interfaz.
Pedir una respuesta en otro idioma no cambia por sí solo este ajuste de la cuenta.

Las respuestas respetan los requisitos explícitos de idioma en las instrucciones del agente y las peticiones explícitas del usuario según su prioridad. En los demás casos siguen el mensaje actual del usuario; si es ambiguo, mantienen el idioma ya establecido de la conversación. El idioma guardado en la cuenta solo sirve como alternativa para un saludo breve o ambiguo sin idioma establecido: no convierte una petición claramente escrita en polaco en una respuesta en inglés. Los documentos fuente y las salidas de herramientas no eligen el idioma de la respuesta.

En ucraniano, búlgaro, italiano, rumano y en ambos tipos de chino, los controles de cookies están traducidos y los documentos legales se muestran en inglés.

Las palabras del producto - agent, skill, run, budget, MCP y el
resto de la lista de [traducir](howto/translate.md) - siguen en inglés en todos
los idiomas.

La misma tarjeta pregunta a qué te dedicas, y **Settings → Profile** guarda el
resto de lo que los agents saben de ti: tu rol, en qué trabajas y tu zona horaria.
Cada agent los lee al empezar un run, así que nunca los repites en un chat; «cada
lunes a las 9» son tus 9. La zona horaria se toma de tu navegador la primera vez
que inicias sesión, hasta que eliges una.

Los ajustes de perfil reúnen la foto o las iniciales, el nombre y el correo en
un formulario. Guardar está debajo
de los campos; Intro envía el formulario del nombre o del rol. Durante una
escritura del perfil, se bloquean los campos de identidad y contexto; un rechazo
conserva el borrador. Los días tienen áreas táctiles mayores y el inicio y el fin
son campos separados también en el móvil.

**Settings → Notifications** reúne los correos opcionales sobre la actividad de los
agentes en una tarjeta **Agent activity**, una fila con un interruptor cada uno, con
los destinos push y de chat apilados debajo. Busca nombres y descripciones de
eventos y muestra seis por página. El selector de chat cambia el canal adicional
sin alterar las demás preferencias. El encabezado de columna de cada canal abre un
menú que muestra en cuántos eventos está activado ese canal y lo activa o desactiva
para todos los eventos, en todas las páginas, de una sola vez; el aviso que aparece
ofrece **Deshacer**, que restaura la elección anterior de cada evento. Al cambiar de
página, la vista solo se desplaza si el borde superior de la tarjeta ha salido de la
pantalla, y entonces vuelve al título de la tarjeta. Los destinos privados conectados aparecen
primero; otras plataformas están plegadas. Si falla la lectura de preferencias,
destinos o cuentas vinculadas, se ofrece reintentar sin inventar valores
predeterminados ni mostrar una lista de cuentas aparentemente vacía.

## El siguiente paso { #the-next-step }

Una página vacía porque aún no existe nada ofrece el camino para crear lo
primero: un agent, una rutina, algo compartido con un departamento. Crear un
skill, un archivo de contexto o una base de conocimiento termina con un aviso que
ofrece **Add to an agent** a quien pueda editar agents, para que lo creado llegue
a un agent sin pasar por el Builder.

## Cuando una página parece vacía { #when-a-page-looks-empty }

**Un estado vacío y una petición fallida se ven igual.** Todas las páginas de aquí
se abren en varias consultas y muestran "todavía nada" cuando una de ellas falla.

Así que antes de concluir que una colección está vacía o que un agent no tiene
runs, mira la pestaña de red. Esta es, con diferencia, la forma más habitual de
que un problema real se lea como algo tranquilo.

## Recapitulación { #recap }

- El dashboard son **sesenta y seis widgets** que ordenas tú, guardados por
  persona y por organización — todos menos tus propias notificaciones
  protegidos por el permiso que necesitan sus datos.
- Una disposición guardada **puede ocultar y reordenar, pero nunca revelar** — la
  comprobación de permisos corre la última.
- **La bandeja** reúne lo que te espera y lo nuevo, a un clic de cualquier
  página.
- **Chat, Slack y la API son el mismo runner**, así que lo que ves en la consola
  es lo que recibe un cliente.
- **Los cambios hechos en otro lugar llegan solos** — por la API, MCP o el
  asistente — y el Builder pregunta antes de reemplazar cambios sin guardar.
- **Los comandos de barra son tuyos**, incluidos los de serie, y puedes ocultar
  los que no uses.
- Una página que muestra "todavía nada" puede ser **una petición fallida**, no un
  recurso vacío.

Los administradores del despliegue ven la versión de compilación de la consola al pie del menú de la cuenta. El pie de la barra lateral solo la muestra cuando hay una actualización, y en la barra contraída esa actualización aparece como una flecha. Procede de la versión del paquete frontend incluida en la compilación y no requiere solicitudes de red. El texto emergente la identifica como versión de la consola; un proceso API actualizado por separado puede ejecutar otra versión.

Una versión estable más reciente de AgenticOS aparece como **Version … is available** en el menú de tu avatar, sobre la versión que usas, y abre el lanzamiento oficial. La comprobación en segundo plano se ejecuta al abrir la consola, cada 30 minutos durante el uso y, si los datos están obsoletos, al recuperar el foco o la conexión. El servidor comparte los resultados públicos durante cinco minutos y no envía a GitHub datos de la cuenta, organización o despliegue. Los fallos de red mantienen visible la versión en uso sin afirmar que sea la última. El aviso no recarga la página ni instala actualizaciones automáticamente.

Tras iniciar sesión, **Novedades** muestra las notas públicas de GitHub de la versión instalada una vez por cuenta en este dispositivo. Se abre en el ordenador, no en el teléfono, y espera a que se cierre el onboarding. Una cuenta creada en el último día lo omite y parte de la versión instalada, porque una lista de cambios no es una novedad para quien acaba de llegar.

Cerrarlo marca la versión como leída; la ausencia de notas o un error de red no interrumpen la sesión. Las funciones de una versión más reciente aún no instalada solo aparecen desde el aviso de actualización. Las secciones **Upgrading** y **Notes for operators**, con migraciones y pasos de actualización, solo las ven los administradores del despliegue; una versión que no contiene nada más no abre ninguna ventana para los demás.

Chat controls recuerda el modelo, el modo de aprobación y las herramientas locales por cuenta y organización entre chats. Los ajustes de archivos del proyecto tienen prioridad. El consentimiento para todo el ordenador pertenece a una conversación, o a un agente cuando ese agente trabaja en tu equipo. Omitir aprobaciones requiere el permiso actual y la política de la organización. Agent setting (o Cloud para archivos) se desactiva si el agente publicado no tiene esa capacidad; ninguna alternativa local se activa automáticamente. Pulsar la opción local seleccionada la desactiva.

Silenciar notificaciones tiene un icono de campana; el compositor ya no repite la insignia de carpeta y acceso. Los avatares se superponen a tamaño completo y se separan ligeramente al pasar el cursor en la lista de chats expandida.

Los pies de lista permanecen en el borde inferior del panel, con espaciado uniforme y fondo opaco. Las tablas de administración paginadas desplazan sus filas de forma independiente, manteniendo visibles las cabeceras y la paginación. Los resultados vacíos y los errores permanecen en la misma zona de desplazamiento.

El directorio de organizaciones de administración muestra la imagen cargada o las iniciales en el color elegido si no hay imagen. El acceso a las imágenes en esta vista se limita a administradores del despliegue; el endpoint normal de avatares sigue requiriendo pertenencia a la organización.

**Chat controls → Tools & files** muestra las conexiones de Claude Code y Codex cuando un agente usa **Private cloud task with my account**, cada una con su logotipo y estado de consentimiento. Puedes gestionar ambas sin salir del chat; todas las cuentas aparecen en **Settings → Profile**. Cada tarea usa solo la cuenta habilitada de quien la inicia para el harness elegido. El harness predeterminado es una opción inicial, no un proveedor exclusivo. Conectar no cambia el modo de ejecución; el coding de escritorio sigue usando inicios de sesión locales separados.

## Tu primera tarea { #your-first-task }

La configuración tiene tres ámbitos independientes, en este orden: **despliegue → organización → personal**. El progreso del despliegue pertenece a toda la instalación y exige permisos actuales de administrador de la aplicación. El progreso de organización pertenece a la organización seleccionada y exige `org:settings`; completarlo una vez es visible para todos sus administradores autorizados. El progreso personal sigue perteneciendo a la membresía. Un administrador de la aplicación puede completar el despliegue antes de que exista una organización y después crear o elegir una. Un ámbito anterior incompleto tiene prioridad; los completados pueden revisarse. Estos pasos guían la configuración, pero no bloquean ajustes, seguridad, cierre de sesión ni otros módulos.

Cada ámbito guarda su propia fecha de finalización y la última pantalla visitada. Visitar una pantalla no demuestra que se hayan guardado ajustes. Las finalizaciones simultáneas conservan la primera fecha; las visitas posteriores no reabren el ámbito. Posponer el recordatorio personal no pospone la configuración compartida para otros administradores. Una actualización introduce etapas de despliegue y organización sin completar también para administradores existentes; conserva las finalizaciones y pausas personales. Registrar la finalización no requiere agentes, llamadas a proveedores, invitaciones ni configuración opcional.

En una organización nueva, un chat nuevo empieza con el **AgenticOS** incluido, salvo que hayas marcado otro agente como predeterminado.

Mientras no tenga un modelo de chat, lo que ves depende de si puedes conectar uno (`models:manage` y `agents:edit`). Si puedes, el chat vacío pregunta de dónde debe venir el modelo: una suscripción, una clave de API o un modelo local. Los demás ven el saludo, las sugerencias iniciales y el editor de siempre.

**Subscription** inicia sesión en Claude, ChatGPT o Gemini y elige el modelo habitual de la cuenta. Sigue siendo tuya: solo responde en tus propios chats. **API key** prueba primero la clave en la lista de modelos del proveedor, y una rechazada se sustituye por la siguiente que pegues. **Local model** busca Ollama en la red del servidor y muestra sus modelos con su tamaño; puedes indicar otra dirección.

Una clave o un modelo local conectado aquí también publica AgenticOS para toda la organización, si puedes publicar agentes, de modo que los demás también reciben respuestas.

Un primer mensaje enviado antes queda a la espera. Recibe una respuesta de configuración con la misma elección, guardada en el historial, sin ejecutar el borrador ni llamar a un proveedor de IA. Cuando hay un modelo conectado, el agente empieza por ese mensaje por sí solo.

Quien no puede conectar un modelo recibe en su lugar una petición preparada: un administrador de la organización, primero uno disponible, y un texto que puedes cambiar. Se envía como mensaje directo en tu nombre y requiere `members:view` y `rooms:create`; sin ellos hay un enlace para escribir al propietario de la organización. El mensaje en espera empieza cuando el modelo llega con el chat abierto, o más tarde con **Start my request**.

Los borradores ordinarios y los agentes archivados siguen sin poder ejecutarse.

Una primera tarea nunca crea un agente propio. Prepararla publica el AgenticOS incluido en el modelo de chat compartido elegido y requiere `agents:edit` y `agents:publish`. Un modelo ya fijado en su borrador se conserva como elección de alguien, un AgenticOS ya publicado se usa tal cual y uno archivado debe restaurarse antes en **Agents**. La publicación pasa las comprobaciones habituales de modelo, presupuesto y alcances. Los borradores ordinarios y los agentes inaccesibles no se vuelven ejecutables mediante el onboarding.

Cerrar la propuesta personal inicial la pausa durante el intervalo efectivo de 1, 3 o 7 días de esta pertenencia, según la hora del servidor. Puede volver si la configuración sigue incompleta y los recordatorios están activados. Salir de la última intervención de la conversación con su botón **Go to the chat** registra la finalización para esta pertenencia. No hacen falta campos opcionales, invitaciones, un modelo, un agente ni un run de IA. Completar el onboarding y realizar una tarea correctamente son estados separados.

Abre **Get started** desde el panel, la propuesta inicial o la ayuda de una página.
En escritorio, el aviso del chat flota como una capa translúcida sobre la consola.
Las dos columnas de navegación conservan toda su altura. Ofrece configuración
a administradores y un ejemplo a miembros; se puede cerrar.
Aceptar una invitación abre este mismo inicio en la organización correspondiente.
El registro intenta iniciar sesión directamente; si falla, el formulario de acceso
conserva el destino y la cuenta ya creada.

El inicio respeta los permisos y el trabajo que ya existe:

| Persona                               | Inicio guiado                                                                                               |
| ------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| Administrador de la aplicación        | Un primer inicio en dos pasos: un modelo y conectarlo; después, el primer chat.                            |
| Administrador de organización         | El mismo primer inicio, sin la pregunta sobre la empresa.                                                   |
| Cuenta nueva de miembro               | Una conversación corta: solo las preguntas que la cuenta aún no ha respondido, y después el chat.           |
| Cuenta existente en otra organización | La misma conversación en esa organización; un nombre y un idioma guardados no se vuelven a preguntar.       |

Quien configura el despliegue o una organización, mientras su etapa sigue sin
terminar, tiene un primer inicio en dos pasos. La barra superior nombra el paso.

- **Model.** De dónde obtienen los agentes su modelo de IA: **My subscription**,
  **API key** o **Local model**. A un administrador de la aplicación sin empresa se le
  pide antes su nombre, o elige **It's just me**. **Skip for now** lleva directamente
  al chat, que pedirá un modelo más tarde.
- **Connect.** Iniciar sesión, pegar una clave o elegir un modelo de un Ollama local.
Cuando el modelo responde, el chat se abre solo. Sus primeras propuestas son trabajo
para probar: comparar dos ofertas, con los ejemplos ya en el mensaje, consultar algo o
desglosar un proyecto. Se quedan hasta la primera respuesta del agente.

Conectar un modelo, o saltárselo, registra todas las etapas como terminadas, así que
salir no reinicia la configuración. Si cualquiera podía registrarse y la etapa de
despliegue seguía abierta, el registro pasa a ser solo por invitación, y un aviso en el
chat lo dice. Si aún no hay ningún agente y existe un modelo de
chat compartido, se publica AgenticOS; una suscripción personal solo se convierte en
el modelo de tus propios chats.

Todo lo demás - quién puede unirse, el inicio de
sesión en dos pasos, las herramientas, el equipo, tu perfil, el presupuesto y la
marca - conserva un valor predeterminado que funciona. Inbox reúne lo
primero hasta que esté hecho: un modelo,
una primera tarea, tu correo o archivos y el equipo.

**Get started** con la configuración terminada abre un resumen con el aspecto de
la conversación: cada capítulo que la persona puede ajustar, con lo elegido y
**Change** junto a cada respuesta. Change vuelve a hacer esa única pregunta y
regresa al resumen. Sin un modelo conectado, el resumen lo dice: como la
respuesta de IA que cambiar, para quien puede conectar uno, y como espera a un
administrador para los demás.

El inicio de un miembro es una conversación más corta en la organización a la que
se unió. Pregunta el nombre solo cuando la cuenta no tiene ninguno, el idioma solo
cuando la cuenta nunca ha elegido uno, el rol, el trabajo y el horario solo cuando
el perfil aún no los tiene, y el enfoque solo cuando se ofrece más de uno.
Cuando ningún agente publicado puede responderle, lo dice: a quien puede conectar
un modelo (`connections:manage`) se le indica que puede hacerlo en el chat, y a los
demás que lo conecta un administrador, con un enlace para escribir al propietario
de la organización.

La última intervención tiene un solo botón, **Go to the chat**: abre un chat nuevo
con el agente que un administrador eligió para los miembros, o con AgenticOS. Su fila en la barra
lateral desaparece en cuanto el miembro envía un mensaje en un chat de esa
organización.

Un acompañante AgenticOS explica cada decisión con mensajes preparados de la interfaz.
No son respuestas de un modelo ni llamadas de IA. El perfil y el contexto acompañan
la cuenta en sus organizaciones. Los datos opcionales se pueden omitir. Un guardado
correcto avanza; un error recibe respuesta en el mismo lugar y conserva la pregunta
actual.

El despliegue pregunta por el registro, el destino de cuentas futuras y un anuncio
opcional con vista previa. Solo envía campos editados. **Conservar ajustes actuales**
descarta el borrador de esa pregunta sin escribirlo. Elegir empresa conserva el rol
predeterminado y no traslada cuentas existentes. Aspecto, voz, credenciales push de
iOS y mantenimiento son tarjetas opcionales que abren la sección administrativa
correspondiente en otra pestaña. El recorrido no activa mantenimiento ni carga
credenciales automáticamente.

El presupuesto de organización ofrece propuestas y un deslizador. Conserva los límites decimales existentes. Sin límite es una opción explícita;
cero advierte que puede bloquear ejecuciones. Es un límite de uso registrado, no una
suscripción ni saldo de prepago. Aprobaciones, asistentes y voz avanzados quedan
plegados y conservan sus permisos y acciones de guardado habituales.

La URL conserva el paso, la pregunta de configuración y la organización tras
recargar, y la conversación del miembro también guarda allí su lista de preguntas.
No conserva ediciones sin guardar ni concede permisos ni acredita la finalización.
Cambiar de organización o perder permisos impide restaurar un paso privilegiado. La
etapa personal registra la finalización de la membresía incluso si se omiten datos
opcionales y configuración IA.

La finalización antigua de la cuenta se aplica a membresías que ya existían en ese
momento. Una membresía posterior empieza por separado. Los chats propios y recorridos
terminados siguen evitando reinicios personales automáticos; los agentes publicados ocultan
ofertas de inicio normales. Los enlaces de registro e invitación dan la bienvenida a
miembros sin actividad propia ni finalización incluso si la organización ya tiene agentes.
Los chats antiguos o fallidos cuentan como actividad sin afirmar una ejecución correcta.
El inicio manual y la reanudación siguen disponibles. El acceso normal abre el chat
o el enlace solicitado.

El nombre actualiza una vista previa identificada antes de crear el espacio.
Las organizaciones existentes muestran su logo o avatar alternativo configurado.
Las tarjetas contiguas de escritorio tienen la misma altura. Las transiciones
y los campos destacados respetan las preferencias de movimiento.
Los miembros eligen ejemplos grabados con pestañas de respuesta y material.
Cambiar de ejemplo mantiene la vista previa en la página. La configuración de IA
abre un diálogo que admite Escape y restaura el foco. Elegir un ejemplo no llama
al modelo.

Elige una nota de reunión ficticia, una pregunta sobre una política o una comparación
de ofertas. Revisa o edita el texto antes de **Run this task**. La ejecución usa
el modelo y los límites de gasto del agente seleccionado y puede generar cargos
del proveedor. Estos ejemplos no necesitan pantalla, micrófono, sandbox ni cuenta externa.

La vista previa del ejemplo sigue disponible sin agente. No llama
al modelo, no procesa las modificaciones y no cuenta como ejecución correcta.
Un builder autorizado puede preparar el AgenticOS incluido en un modelo de chat
compartido elegido explícitamente, como se describe arriba; no se crea ningún
asistente ni presupuesto aparte. Los demás miembros ven el contacto del propietario.

La elección del ejemplo y su descarte se guardan por pertenencia y se conservan
en otros dispositivos. El inicio enlaza al último chat web propio completado.
Una ejecución completada confirma que se ejecutó, no su utilidad. Las visitas
guiadas son ayuda opcional; cerrarlas no crea una ejecución correcta. Integraciones,
archivos, agentes, invitaciones y rutinas son pasos siguientes opcionales.

Quienes gestionan miembros pueden comprobar si ellos y otro miembro pueden ejecutar un mismo agente publicado. La vista previa devuelve solo esa respuesta, sin nombres de agentes privados ni llamadas al modelo. No confirma la disponibilidad del proveedor. Este inicio bloquea las invitaciones desde una dirección de bucle local; use una dirección del servidor accesible para el destinatario.

Los turnos de chat completados mantienen visible el texto entregado antes de una pregunta del agente junto a la respuesta final, incluso tras rechazar la pregunta o reanudar la ejecución. Los resultados de herramientas y el razonamiento permanecen en el historial desplegable. Se aplica a chats guardados y compartidos; no clasifica las respuestas por su longitud.

El historial distingue a quien pregunta del publicador cuya autoridad admite una solicitud externa. Los remitentes de canales sin vincular aparecen como cuentas de chat explícitamente no verificadas, tanto en escritorio como en móvil; una solicitud anónima no recibe una identidad de miembro inventada. La API conserva `user_id` como contexto de autoridad y expone `initiated_by_publisher_fallback` y `asked_in_chat` para atribuir correctamente la solicitud. Esta presentación no vincula cuentas ni concede acceso a conexiones personales del publicador.

El selector de período aparece junto a las pestañas del panel. Las visualizaciones recientes prefieren miniaturas guardadas; si no hay una disponible, el dibujo se reconstruye para su propietario y se muestra en un marco aislado cuando la tarjeta se acerca al área visible. Esta vista no requiere un navegador en el servidor.

La búsqueda se abre con la lupa junto al control para contraer la barra lateral; el atajo de teclado sigue disponible. En escritorio, el área de trabajo tiene un marco redondeado junto a la barra lateral. Las galerías muestran las tarjetas de recursos directamente en la página.

El editor de agentes destaca Probar, Abrir en el chat y Publicar; Abrir en el chat y continuar la conversación aparecen cuando el agente está publicado. Más acciones contiene compartir, el mapa visual, continuar la conversación y exportar. Actividad reúne período, filtros, selección de columnas y exportación en una barra. Las columnas pueden mostrar autor, superficie, modelo y tokens; coste, duración y hora de inicio permanecen en la tabla principal.

En el escritorio, las pestañas identifican cada destino. En el teléfono, el menú describe cada destino antes de abrirlo. Las secciones de ajustes son tarjetas enmarcadas y las acciones destructivas mantienen su marco de advertencia. En el chat, el contexto del proyecto aparece sobre el editor y el uso está en los controles del chat. La navegación conserva el diseño compartido sin desvanecer el contenido.

Los grupos de la barra lateral se expanden y contraen con suavidad, igual que los grupos de la lista de chats y su sección Agentes. Al plegar o desplegar la navegación o la lista de chats, esta se desliza hasta su nuevo ancho, y el panel de archivos, navegador u ordenador de un chat entra deslizándose al abrirse. Los destinos ocultos no reciben el foco y, al contraer la barra, el destino actual sigue visible. Las animaciones respetan los ajustes de apariencia; el movimiento reducido mantiene estos controles estáticos.

Abre **Ajustes → Perfil → Apariencia → Shades**. La opción predeterminada en modo claro y oscuro es **Soft**. Las demás opciones son **Deep**, **Contrast** y **Classic**. Elige **Classic** para recuperar los colores originales. Con el estilo **Standard** también cambian el fondo, la barra lateral y los paneles. Los demás estilos conservan sus propios fondos. Puedes cambiar los tonos en **Apariencia** en el menú de tu cuenta. El navegador o la aplicación recuerda tu elección en este dispositivo.

Elige **Reply font** en **Apariencia** en el menú de la cuenta o en **Ajustes → Perfil → Apariencia**. Las respuestas del agente, incluidos los pasos y las tablas, usan **Inter** de forma predeterminada. Elige **Serif** o **Mono** para ver el cambio en el chat abierto. El navegador recuerda tu elección en este dispositivo. Los bloques de código y los informes conservan sus propias fuentes.

**Reading and writing**, bajo **Apariencia** en los mismos ajustes, reúne otras tres opciones para este dispositivo. **Text size** hace el chat más pequeño o más grande. Con **Enter sends the message** desactivado, Enter empieza una línea nueva y Ctrl+Enter (⌘+Enter en un Mac) envía. Con **Follow an answer as it is written** desactivado, el chat se queda al principio de una respuesta larga y te desplazas tú.

**API y MCP** se abre en **Clientes MCP**; **Claves API** es la segunda pestaña y `?access=api` lleva directamente a ella. La configuración móvil está en **Cuenta y seguridad**. En **Administración → Usuarios**, abre un usuario para revisar sus organizaciones, sesiones y conversaciones recientes en **Resumen**. **Acciones de la cuenta** reúne el restablecimiento de contraseña y los cambios de acceso con sus consecuencias. El perfil es una columna de tarjetas - identidad, contexto de agentes, apariencia, inicio del chat, cuentas de chat y de programación y claves de modelo personales - cuyos formularios comparten una barra de guardado. Olvidar lo que los agentes recuerdan de ti está bajo la eliminación de la cuenta en **Cuenta y seguridad**. Las listas ocupan la altura disponible. Organizaciones y grupos se abren desde **Gestionar organizaciones** en el selector de espacio. Las páginas, listas y tablas vacías comparten ilustración. Directory espera permisos y datos antes de mostrar una única acción para crear una asignación.

Los ajustes personales ya no tienen una pestaña Assistant independiente. Los consejos de página están en **Account & security**; la antigua URL `/settings/assistant` redirige allí. **Inbox preferences** contiene el interruptor personal para recibir sugerencias nocturnas; el historial y la restauración permanecen en Inbox. Los modelos, presupuestos, mantenimiento de memoria y Voice de la organización permanecen en **AI & services**. Las etiquetas de formulario comparten una altura mínima, incluida la ayuda contextual. Los campos y selectores estándar tienen la misma altura, con objetivos táctiles mayores en dispositivos de puntero impreciso. Los filtros compactos conservan su tamaño. La configuración MCP utiliza su propio marco sin un segundo contenedor con borde.

La selección de modelo se aplica directamente sin notificación de éxito. **Volver al modelo del agente** elimina la selección de la conversación. En el primer inicio, **My subscription** muestra cada servicio como un mosaico con una acción **Conectar** directa; la conversación del miembro no tiene paso de suscripción. **Settings → Subscriptions** muestra una fila por cuenta con búsqueda, paginación y ventanas de uso comunicadas por el proveedor; los límites desconocidos se indican expresamente.

Las etapas de despliegue y organización tienen tres diseños, que se pueden comparar en `/onboarding?variant=conversation`, `?variant=studio` y `?variant=launchpad`: una columna de conversación, un estudio con navegación lateral y un launchpad amplio. Comparten formularios, permisos y guardado. El primer inicio del administrador y el inicio de un miembro se ven igual sea cual sea el parámetro. El cambio de diseño conserva el paso actual y los borradores de los formularios montados. Los mensajes de guía aparecen progresivamente; el lector de pantalla recibe el mensaje completo y la preferencia de movimiento reducido muestra texto estático.

El primer inicio y estos diseños conectan un modelo con el catálogo habitual de proveedores, claves existentes del Vault y formularios de conexión, seguidos del catálogo MCP con cuentas personales y compartidas. Los miembros sin permiso para gestionar conexiones usan el modelo publicado con el agente. Un agente inicial que no tenga modelo propio puede usar el modelo guardado por el usuario. Conectar MCP no concede sus herramientas a todos los agentes.

En **AI & services → Member setup**, el administrador de la organización puede ocultar **Modelos** y **Primera tarea** para los miembros invitados y elegir un agente publicado y compartido para abrir al terminar. Los miembros lo ven si tienen acceso. El flujo de miembros ya omite la configuración de herramientas. Al ocultar **Modelos**, el agente inicial AgenticOS usa el modelo de chat predeterminado si no tiene un modelo publicado.

Los administradores pueden revisar los ajustes del equipo y del despliegue o ir directamente a AgenticOS, y al Architect donde la organización lo activó. Abrirlos no envía solicitudes de IA; los agentes no disponibles conservan sus indicaciones de configuración.

Studio es el diseño predeterminado de esas etapas - abierto desde Inbox o por un administrador de organización -, y los otros diseños siguen disponibles mediante parámetros de vista previa. Studio utiliza una columna de formulario y una navegación compacta sin personajes decorativos repetidos. El aspecto se elige en un carrusel de los colores reales del avatar de la cuenta: explorar no guarda una selección; elegir utiliza el guardado habitual de la cuenta. El movimiento respeta las preferencias de la aplicación y del sistema.

Studio mantiene el encabezado y las acciones inferiores en su sitio al cambiar de paso. La galería de avatares centra la vista previa al arrastrar o usar las flechas; solo elegirla guarda la selección. El movimiento reducido desactiva el resorte y las transiciones entre pasos. La configuración pendiente se recuerda en Inbox y sobre un chat nuevo, sin un banner sobre el espacio de trabajo.

Las cuentas nuevas abren `/onboarding` tras registrarse con contraseña o iniciar sesión por primera vez mediante OAuth o directorio, incluido el registro desde una invitación. Aquí también se pueden revisar y aceptar invitaciones. Unirse requiere una decisión explícita. El idioma se guarda en la cuenta y se entrega a los agentes mediante `{{language}}` y el contexto de la persona. Sirve como alternativa para el idioma de respuesta, no como obligación de usar el idioma de la interfaz en cada mensaje.

**API key** muestra primero un proveedor alojado y luego su conexión y modelo; **Local model** ofrece Ollama o un proxy LiteLLM en tu red. Las herramientas empiezan con servicios sugeridos; **Browse all services** abre el catálogo MCP completo.

Cuando un agente hace una pregunta, su tarjeta y el editor normal permanecen visibles juntos. El editor conserva el borrador y los adjuntos; los mensajes nuevos esperan en la cola mientras respondes mediante la tarjeta. Detener una respuesta pausa los mensajes pendientes hasta que reanudes la cola explícitamente. La finalización normal sigue procesando la cola.

## Lista plana de chats recientes { #flat-recent-chat-list }

La cabecera de Chats ofrece **Actividad más reciente (lista plana)**. Combina chats de proyectos y normales en una lista ordenada por última actividad, sin encabezados de proyectos, no leídos o favoritos. Los favoritos conservan sus estrellas, pero no se fijan por encima de actividad más reciente. La paginación utiliza este orden en el servidor, de modo que los favoritos antiguos no desplazan los chats recientes de la primera página. Se mantienen los filtros existentes de agente, archivo y API. La elección se guarda en este navegador por separado para cada usuario; **Group chats by project** restaura la vista agrupada predeterminada.

## Navegador y escritorio en vivo { #live-environments }

La barra de Browser usa un icono de control con descripción emergente y estado pulsado. La visualización pasiva no añade una etiqueta de estado visible. Los enlaces compactos de páginas visitadas se agrupan a la izquierda y se ajustan en varias líneas; Workspace permanece junto al agente en el editor.

En un chat privado propio, el panel muestra Browser y Desktop encima de los archivos. Browser y Desktop están disponibles cuando el agente publicado seleccionado habilita esa capability y puedes ejecutarlo. Puedes crear un chat de proyecto vacío sin mensaje ni llamada al modelo. Abrir el panel no crea un entorno; **Open environment** lo inicia explícitamente. Un ordenador local emparejado usa el mismo panel Desktop: la pantalla en vivo permanece junto al chat, con **Tomar el control** y **Devolver**, y el panel indica si la pantalla está arrancando, desconectada o no disponible.

Browser incluye además una fila de páginas realmente abiertas, separada de las vistas de Workspace. Seleccionar una página conserva sus formularios y su estado de JavaScript. La lista contiene hasta ocho destinos registrados activos de esta conversación; los enlaces históricos y los contextos ajenos nunca se convierten en pestañas. Los metadatos se actualizan por el stream existente en cinco segundos. Cambiar una página inactiva no requiere Take over; el control del agente o la concesión de entrada de otra persona bloquean la selección. La pantalla espera una imagen nueva de la página seleccionada antes de mostrar píxeles o aceptar entradas.

La barra de iconos reúne las vistas disponibles junto a la imagen en vivo. **Opciones del entorno** contiene la política de duración, **Comprobar disponibilidad** y **Finalizar entorno**. Finalizar requiere confirmación. Abrir y comprobar muestran progreso o una denegación controlada. Una vista oculta conserva su componente y el borrador de dirección. Cambiar entre Browser, Desktop y Files mantiene el stream ya abierto y su imagen; no deja la vista previa en blanco ni vuelve a conectar.

Cambiar de vista devuelve el control manual de entrada y mantiene la visualización pasiva. Cerrar todo el Workspace desconecta sus streams. Cambiar de cuenta, organización, conversación, agente, destino de ejecución o entorno también separa la vista anterior. Una reconexión real oculta la imagen guardada hasta recibir la disponibilidad actual. Estos cambios de vista no alteran la política de inactividad del entorno.

Un entorno con duración por run se cierra después de un run del agente que realmente lo utiliza; otro turno no cierra un entorno abierto manualmente que no se haya utilizado.

En modo conversación, el siguiente turno autorizado del chat web privado adopta el mismo destino de navegador en vivo o la misma referencia de escritorio del proveedor, incluidos formularios sin guardar y estado de JavaScript. No es un navegador nuevo con URLs o cookies copiadas. Si desaparece el recurso original o su propietario, el panel indica que ha caducado. Cada interfaz física tiene un único controlador; el control del agente bloquea la entrada manual hasta que se libera. El destino de ejecución agente/proyecto seleccionado se incluye en lectura, creación, End y streaming, de modo que cambiar la selección nunca presenta el entorno anterior como el destino nuevo.

Consulta [duración de las sesiones](sandbox.es.md#conversation-environments) para la configuración y el comportamiento ante fallos.

Los contextos del navegador se aíslan por propietario y conversación. El escritorio sigue el alcance configurado del workspace o proyecto: un executor con alcance de agente o compartido tiene una interfaz física común. La concesión serializa el control; no convierte ese escritorio compartido en privado. El menú exclusivo del propietario protege el acceso a la vista del chat, no el contenido de pantalla de un executor compartido deliberadamente.

Los delegados conservan sus propias vistas de actividad del navegador y escritorio. Un delegado que use el mismo escritorio remoto debe obtener su control físico antes de iniciar o manejar esa pantalla; otro controlador activo impide el inicio. El navegador independiente de un delegado nunca se sustituye por el entorno guardado del agente principal.

## Controles en chats estrechos y teléfonos { #narrow-chat-controls }

En el chat principal, el chip del agente elige el agente. El botón **Model** junto al escudo nombra el modelo y abre la biblioteca de modelos; en un chat estrecho muestra solo el logotipo del modelo. Un anillo alrededor de Enviar se llena con el uso del contexto de la conversación y se vuelve ámbar cerca de un límite y oscuro al alcanzarlo.

**Chat controls** (⋯) empieza por las acciones de la conversación abierta (compartir, renombrar, favorita, archivar, eliminar) y sigue con herramientas locales, notificaciones y una fila **Usage** plegada que muestra la parte del contexto usada y el coste de la conversación, y al desplegarla todas las lecturas. En teléfonos flota sobre la conversación junto a Files, así que ninguna de estas acciones necesita la lista de conversaciones. El editor conserva adjuntos, agente, modo de aprobación y Enviar en una fila. En teléfonos, la biblioteca coloca el selector de proveedor encima de la lista de modelos para dejar toda la anchura a sus nombres.

En el teléfono, el menú del chat muestra el espacio de trabajo, compartir y el estado cuando están disponibles. Abre más acciones para renombrar, marcar como favorita, archivar o eliminar la conversación. Los ajustes contienen herramientas, conexiones, notificaciones y aprobaciones guardadas. La sección de uso muestra el contexto y el coste.

En teléfonos, los diseños y la personalización del dashboard pasan a **Más acciones de página**. La búsqueda de tablas comparte una fila con botones compactos de filtros, ordenación y ajustes de vista; **Agrupar por** está en los ajustes de vista. El onboarding usa etiquetas móviles breves y conserva sus nombres accesibles completos. Los diálogos de seguimiento del proyecto dejan espacio alrededor de los campos enfocados para que sus contornos permanezcan visibles.
