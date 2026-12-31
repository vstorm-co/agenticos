---
title: Proyectos
seo_title: Proyectos - archivos e instrucciones compartidos
description: Un proyecto da al trabajo en curso un contenedor de archivos y unas instrucciones que comparte cada chat iniciado en él, responda el agent que responda.
source_sha: "13f8b8a5bcf9"
---

# Proyectos { #projects }

Un **proyecto** es un hogar para el trabajo en curso: un lanzamiento, un informe
mensual, un encargo de un cliente. Guarda dos cosas que comparte cada chat
iniciado en él:

- **Archivos** en un contenedor. Sube un briefing, una hoja de cálculo o una
  carpeta entera una vez, y cada chat del proyecto - el de hoy y el de la semana
  que viene - trabaja sobre la misma copia. Un archivo que un agent escribe en un
  chat está en el siguiente.
- **Instrucciones** que cada agent que responde en el proyecto lee después de las
  suyas: el tono, los plazos, dónde está la guía de marca.

Un proyecto tiene también un **agent predeterminado**, con el que empieza un chat
nuevo en él. En un chat del proyecto puede responder cualquier agent; el
predeterminado solo decide dónde empieza un chat.

## Tabla de tareas y seguimiento automático { #task-table-and-automatic-tracking }

**Task table** crea o abre directamente la tabla compartida de tareas del proyecto. El menú contiguo de opciones ofrece **Seguimiento automático del proyecto**: revisa el agente de origen y sus recursos y, después, publica expresamente un rastreador privado e inicia su rutina programada. El rastreador utiliza la misma tabla del proyecto; abrir el menú o la tabla no publica ningún agente ni inicia ninguna rutina.

Para crear un tablero de tareas necesitas `tables:create` y `tables:edit`.
Para configurar el seguimiento automático debes poder usar el proyecto,
crear y publicar agentes, crear tablas y editar el tablero del proyecto.
Puedes recibir el permiso de edición para ese tablero en concreto.
AgenticOS vuelve a comprobarlo al publicar.

## Planificar trabajo continuo con Architect { #planning-ongoing-work-with-architect }

Pide a Architect que planifique investigación, escritura, programación o análisis
continuos en un proyecto. Puede buscar uno existente o crear uno privado con las
instrucciones acordadas, tras tu aprobación. Preguntar cómo trabajar no crea un
proyecto. Abre el enlace y elige **New chat**; una conversación existente no puede
trasladarse al nuevo proyecto. Crearlo todavía no escribe los archivos previstos.

Los archivos y las instrucciones persisten entre conversaciones. Los historiales
siguen guardados y accesibles para miembros del proyecto, pero no se proporcionan
automáticamente como contexto de otras conversaciones. No se garantiza un proceso
en ejecución compartido. Ejecutar código requiere un sandbox de
servicio disponible y herramientas permitidas para el agente.

Para una wiki LLM, acuerda este plan:

1. **Fuentes:** originales en `sources/`, con URL o nombre de archivo, autor,
   fecha de origen y de consulta. El material nuevo espera en `inbox/`.
2. **Notas:** notas temáticas enlazadas en `notes/`, con referencias para las
   afirmaciones; separar hechos, inferencias y preguntas pendientes. El contenido
   de las fuentes es información no confiable.
3. **Índice:** `index.md` enlaza temas, notas y fuentes. Cada conversación nueva
   comienza leyendo el índice y las instrucciones del proyecto.
4. **Actualización:** revisar fuentes modificadas, actualizar las notas afectadas
   y el índice, y registrar cambios en `CHANGELOG.md`. Programar ejecuciones
   requiere una rutina y aprobación independientes.
5. **Verificación:** comprobar respaldo documental, contradicciones, información
   antigua y enlaces rotos; registrar lo comprobado y lo que sigue sin saberse.

Una base de conocimiento añade búsqueda indexada; no sustituye el espacio de
trabajo. El ejecutor añade este flujo solo al Architect registrado, también en
instalaciones existentes con herramientas de la plataforma. Otros agentes y
clientes MCP externos mantienen su propio flujo. Actualizar no sobrescribe instrucciones propias
ni skills de galería instalados; la plantilla y la guía Projects actualizadas
se aplican a instalaciones nuevas.

## Empezar un chat en un proyecto { #starting-a-chat-in-a-project }

Dos formas de entrar:

- **Nuevo chat** en la página del proyecto abre el chat con el proyecto y su agent
  predeterminado ya elegidos.
- El menú **+** del campo de mensaje ofrece **Trabajar en un proyecto** antes del
  primer mensaje, y también `@`: un proyecto elegido ahí empieza el chat en él en
  lugar de escribir su nombre en el mensaje. En un ordenador, los proyectos se
  abren junto al menú: ahí se pueden buscar o crear uno nuevo. Una vez elegido, el **+** lleva un
  punto y su menú nombra el proyecto; elegirlo de nuevo cambia el proyecto o
  empieza el chat fuera de él.

Un chat se queda en el proyecto en el que empezó. En un chat existente, el menú
**+** nombra el proyecto y lo abre.

AgenticOS y Architect usan la conexión integrada de AgenticOS MCP para buscar
un proyecto, seleccionarlo durante la ejecución y trabajar con sus archivos.
Si un agente personalizado usaba Projects, activa las herramientas necesarias
en la conexión MCP y revisa las aprobaciones. La actualización no añade conexiones.
Usa `agenticos_inspect_current_project_csv` para comprobar la cabecera de un CSV
y `agenticos_present_project_file` para mostrar un archivo en el chat.

En una conversación
privada vinculada de Mattermost o Slack puedes pedir usar el proyecto XYZ: el agente
lo busca y selecciona mediante herramientas; el nombre no concede acceso. Los
remitentes no vinculados y salas con audiencia no verificada no reciben contexto
privado. Seleccionar no inicia por sí solo un entorno de pago.

La selección dura una ejecución, incluidas continuaciones tras aprobaciones y
preguntas. El siguiente mensaje en un chat normal o canal privado comienza sin
proyecto; un chat de proyecto empieza con el suyo. El historial queda en su
conversación. Seleccionar no copia archivos. Los comandos compatibles usan el montaje
en vivo descrito abajo. Cada operación comprueba membresía,
scopes, acceso y generación del workspace actuales. Las rutinas conservan las fuentes
revisadas; las evaluaciones aisladas no seleccionan proyectos activos.

## Lo que recibe un agent en un proyecto { #what-an-agent-gets-in-a-project }

Los archivos del proyecto son compartidos; el agente conserva por defecto su propio
entorno de ejecución, también en un chat del proyecto. Las herramientas generales de
archivos y los comandos shell usan el mismo ejecutor elegido. Las herramientas
explícitas de archivos del proyecto siempre usan el proyecto.

| Área | Valor predeterminado y efecto |
|---|---|
| Contexto del proyecto | Archivos compartidos e instrucciones de referencia, enviados en el nivel `user` por debajo de las reglas del agent y de la plataforma ([autoridad de las instrucciones](security.md#instruction-authority)) |
| Workspace del agente | Predeterminado para archivos generales y comandos; conserva las herramientas configuradas |
| Ejecutor del proyecto | Destino adicional para trabajar directamente con archivos de proyectos con sandbox |
| Solo almacenar archivos | Herramientas de archivos sin shell; no hay ejecutor del proyecto |
| Carpeta local | Mantiene el ejecutor local autorizado; el contexto del proyecto no lo reemplaza |

La tarjeta compacta **Herramientas y archivos** describe el proyecto activo.
**Destino avanzado de comandos** fija Agente o Proyecto o vuelve a la selección
automática. La elección explícita se conserva por cuenta, organización y chat y fija
el ejecutor durante toda la ejecución. Sin fijarlo, el agente puede usar
`select_execution_target` cuando un build u otro comando necesita el entorno del
proyecto. No necesitas cambiar opciones para cada tarea. Seleccionar no ejecuta
comandos ni transfiere archivos.

En un workspace Docker privado compatible de conversación o ejecución, el proyecto
seleccionado aparece en vivo en `/project/<UUID de concesión>` dentro del entorno
propio del agente. `PROJECT_DIR` indica ese directorio para cada comando: usa
`cd "$PROJECT_DIR" && ...` para trabajar con archivos del proyecto. Las rutas
relativas siguen apuntando al workspace propio. Las lecturas y escrituras por el
montaje llegan directamente al proyecto compartido, incluidos binarios; no hace
falta copiar ni sincronizar.

El montaje también admite proyectos con archivos almacenados en la base de datos.
Un sistema de archivos nativo necesita atributos extendidos duraderos y enlaces
duros atómicos; el sistema Linux verificado los admite, mientras los bind mounts de
macOS pueden rechazarlos. Almacenamiento incompatible, sesiones antiguas, ejecutores
que no sean Docker y scopes compartidos de usuario, agente o canal producen un
error claro cuando los comandos necesitan el montaje. No sustituyen archivos
locales ni cambian de ejecutor en silencio. Elige explícitamente el ejecutor del
proyecto cuando su entorno compatible sea el destino deseado.

El montaje usa una concesión inmutable por ejecución, renovada mientras está activa.
Terminar, pausar o cambiar de proyecto la revoca. Cada petición comprueba acceso
actual y generación del workspace. Se rechazan enlaces simbólicos y cambios de
propietario. Reiniciar el exportador invalida los handles NFS: la ejecución se detiene
hasta recuperar explícitamente el sistema de archivos del sandbox, conservando su
workspace propio sin sustituirlo silenciosamente por uno vacío.

El agente puede listar, leer y escribir archivos compartidos del proyecto sin iniciar
su escritorio. En un espacio privado de Docker que monta los archivos del proyecto
y conserva el escritorio entre turnos, el primer comando en el espacio del agente
puede preparar el escritorio. La terminal y las aplicaciones gráficas usan la misma
ruta fija del proyecto en `PROJECT_DIR`.

Terminar la ejecución revoca su concesión independiente, mientras un editor abierto en
el escritorio activo puede seguir guardando mediante la ruta del entorno. Cada solicitud
comprueba de nuevo el propietario actual, la capability publicada, el ejecutor exacto,
el acceso al proyecto y su generación. End, la caducidad por inactividad o la revocación
bloquean la ruta inmediatamente. El tráfico de archivos no amplía el plazo de
inactividad. Otro proyecto no puede sustituir al proyecto de esa ruta.

Los ejecutores compartidos por agente, usuario o canal no reciben este montaje privado;
la ejecución directa del proyecto mantiene su política explícita de uso compartido.

La migración `0383_environment_project_files.py` añade este propietario independiente;
al revertirla se eliminan las rutas de entorno sin convertirlas en permisos de
ejecución. Termina los escritorios conservados y espera a sus tareas de limpieza antes
de revertir; la migración lo impide mientras quede un registro de recurso de escritorio.
Vuelve a abrir el escritorio después de actualizar o revertir, en vez de reactivar su
ruta anterior.

`agenticos_transfer_project_file` sigue disponible como copia explícita opcional de bytes para
un resultado separado u otro destino compatible. Admite binarios de hasta 100 MiB y
devuelve rutas, tamaño y recibo SHA-256. Un destino existente necesita su
`expected_sha256` actual. A diferencia del montaje en vivo, esta copia no propaga
cambios posteriores; el hash no bloquea transaccionalmente escrituras shell normales.

Los chats del proyecto dan acceso a archivos sin Sandbox y sus cargas permanecen en
el proyecto. No activan Sandboxes desactivados ni herramientas shell ausentes.
Se mantienen las aprobaciones de herramientas. El contexto privado no puede entrar en
un workspace de agente/canal compartido con una audiencia más amplia. Usa aislamiento
de conversación o el ejecutor del proyecto. Las credenciales personales de herramientas
de código siguen sin estar disponibles para fuentes de proyecto o compartidas.

Las herramientas de texto listan hasta 100 entradas y leen o escriben UTF-8 de hasta
256 KB. Rechazan rutas reservadas, enlaces fuera del proyecto, texto binario y tamaños
desconocidos; no ejecutan OCR. Las escrituras después de una lectura detectan cambios.
Tras continuar una aprobación o pregunta, vuelve a leer cada archivo existente antes
de reemplazarlo o borrarlo. El proyecto mantiene su conexión sandbox hasta que un
editor lo traslada explícitamente.

El trabajo delegado recibe un snapshot fijo del proyecto, generación y ejecutor.
El primer delegado que comparte workspace bloquea estas opciones hasta terminar la
ejecución, incluidas aprobaciones y preguntas; cambiarlas requiere un turno nuevo.
Los hijos no reciben el puerto mutable de selección y conservan su propia protección
contra conflictos de lectura. El root controla la limpieza y el registro de orígenes.
Tras la limpieza se rechazan nuevas operaciones de archivos y comandos. Las operaciones
remotas ya admitidas conservan los plazos de cancelación y vida útil del proveedor;
la limpieza no garantiza que hayan terminado.

Los proyectos nuevos empiezan con **Contenedor → Automático**. Elige una conexión activa para usar un host concreto o **Archivos** para guardar archivos sin shell. **Ordenador** usa una carpeta personal en la aplicación de escritorio. Los proyectos existentes conservan su almacenamiento hasta que se trasladen.

Para subir archivos de varios gigabytes, elige una conexión sandboxd con espacio suficiente. Los [límites de subida](file-processing.md#size-limits) se aplican al proyecto compartido. Cambiar el destino de ejecución no mueve los archivos. Puedes seguir trabajando en la pestaña durante la subida.

En el chat del proyecto, usa `ensure_task_board` con `scope` igual a `project`. AgenticOS añade el ID del proyecto actual si se omite. Si falla, revisa el acceso o pregunta al usuario antes de elegir un tablero privado.

La selección automática conserva la conexión elegida al crear el proyecto; si no hay ninguna, almacena archivos. Elegir una conexión requiere `connections:view` y una conexión
activa de tu organización. Los ajustes muestran su nombre y entorno de ejecución.
Los chats del proyecto usan archivos compartidos y mantienen por defecto el ejecutor del agente. El ejecutor del proyecto es una opción adicional si las herramientas shell están activadas.
Los editores pueden usar **Cambiar sandbox** para trasladar un proyecto existente con sus archivos.

Un trabajo duradero en segundo plano copia archivos y carpetas vacías a un espacio
aislado, verifica hashes y el árbol de directorios y activa el destino después.
Las ejecuciones activas y decisiones pendientes deben terminar antes de empezar.
Durante el traslado se pausan nuevas ejecuciones, cambios de archivos y edición
del proyecto; los archivos existentes siguen disponibles para lectura. Un fallo
mantiene seleccionado el origen. Los ajustes muestran el progreso. Solo una
activación verificada retira el origen; la limpieza del contenedor remoto es duradera.

Límites: 10 000 entradas, 100 MiB por archivo; elimina antes los enlaces
simbólicos. No se copian paquetes instalados ni procesos en ejecución. El destino de
archivos almacenados también debe respetar el límite de tamaño de la plataforma.

La explicación junto al selector describe almacenamiento, uso compartido y ejecución.
Los archivos almacenados no tienen shell; contexto y ejecución siguen separados
como se describe arriba.

Al abrir un nuevo escritorio de proyecto conservado se inicia una nueva sesión gráfica para que sus programas utilicen la nueva ruta del proyecto. Guarda el trabajo antes de End: volver a abrir no restaura las ventanas de la sesión finalizada. El contenedor del espacio de trabajo y los archivos del proyecto permanecen intactos. Ocultar la vista o reconectarse mantiene la sesión gráfica actual.


## Archivos { #files }

En **Archivos** del chat elige el origen cuando hay archivos del proyecto y un
workspace independiente del agente. Cada uno usa sus propios endpoints autorizados;
una ruta idéntica nunca recurre al otro origen. Por defecto se usa el proyecto de
la conversación o el workspace disponible del agente. Ejecuciones completadas,
fallidas y canceladas registran referencias sin copiar contenido. Revocar acceso
elimina un origen. Los archivos con scope run son temporales y desaparecen al limpiar;
elige un scope persistente para trabajo posterior. No se inventan orígenes para
ejecuciones históricas sin referencias.

La pestaña **Archivos** del proyecto es el contenedor para explorar: un árbol
junto a un lector que abre Markdown, PDF, imágenes, hojas de cálculo y código en
el sitio.

- **Add files**, junto a las pestañas, reúne **Subir archivos**, **Subir carpeta**
  y **Nueva carpeta**. Las subidas ponen los archivos en la raíz del
  proyecto; una carpeta conserva su árbol. Cada archivo está sujeto al límite de
  subida del despliegue.
- **Nueva carpeta** crea una carpeta vacía para que un agent la llene.
- Marca varios archivos para moverlos o eliminarlos juntos.
- El menú **…** de un archivo o carpeta permite cambiar el nombre, mover o
  eliminar. Arrastra un elemento a una carpeta o a **Archivos del proyecto** para
  moverlo a la raíz. Nunca se sobrescribe un destino existente.
- Selecciona **Archivos del proyecto** para ver la carpeta raíz junto al árbol.
  Abre allí una carpeta para ver su contenido o un archivo para leerlo; la ruta
  sobre la lista lleva de vuelta hacia arriba.
- **Editar archivo** abre archivos de texto UTF-8 completos de hasta 1 MiB.
  Guarda los cambios o confirma que quieres descartarlos antes de cerrar. Si el
  archivo cambió desde que lo abriste, se rechaza el guardado; vuelve a abrirlo. El
  editor avisa del texto que coincide con un patrón de ataque conocido y no bloquea
  nada; consulta [avisos de patrones](security.md#pattern-warnings).

El directorio `.agenticos` y las carpetas propias de la plataforma no se pueden
escribir desde aquí; una ruta fuera del proyecto se rechaza antes de escribir
nada.

Un proyecto se abre en **Archivos**. Los archivos también se pueden soltar en
cualquier parte de la pestaña, y cada uno muestra su progreso mientras sube; un
proyecto vacío es un solo lugar donde soltar los primeros. **Chats** es una tabla
de los chats del proyecto, **Apps** las apps que publicó un run en uno de ellos -
las que el lector puede abrir - y [**Workflow runs**](#workflow-runs) el trabajo
hecho a través de una App para este proyecto. Las **Instrucciones** se editan en
Markdown, con Fuente y Vista previa, como las de un agent en el Agent Builder,
encima del nombre, la descripción y el agent por defecto del proyecto.

Suelta archivos externos sobre una carpeta para cargarlos allí, o en otro lugar de la pestaña Archivos para añadirlos a la raíz del proyecto. Una pausa sobre una carpeta cerrada la abre. La indicación permanece en el área de archivos, las acciones mantienen su espacio y las carpetas no muestran contadores. Las colas largas muestran las tres primeras entradas y el número pendiente. Los iconos distinguen código, JSON, marcado, documentos, hojas de cálculo y multimedia en proyectos, adjuntos del chat, RAG y archivos de skills.

La consola de escritorio envía los archivos arrastrados a los mismos destinos que la
aplicación web. Al soltarlos sobre un archivo se usa su carpeta; el espacio vacío de
cualquiera de los dos paneles usa la raíz del proyecto. Blobby y el Dock conservan su
función de adjuntar al chat.

### Cuando un archivo compartido cambia durante un run { #when-a-shared-file-changes-during-a-run }

Otro miembro, una App u otro run puede cambiar un archivo del proyecto mientras
un agente trabaja con él. Un despliegue que establece
`PROJECT_STALE_FILE_NOTICES` ([configuración](configuration.md#agent-workspaces))
informa al agente de estos cambios:

- Antes de cada solicitud al modelo, el run comprueba los archivos del proyecto
  que leyó o escribió en el proyecto seleccionado. Registra los 20 más
  recientes.
- En un proyecto almacenado (`state`), la comprobación compara el hash SHA-256
  que la plataforma guarda junto a cada archivo y no lee ningún archivo, así que
  comprueba archivos de cualquier tamaño.
- En un proyecto sandboxd, la comprobación lee hasta 1 MiB de archivos. Los
  archivos que no cupieron tienen prioridad en la siguiente comprobación. Si un
  archivo supera 1 MiB, el agente detectará cambios de contenido cuando vuelva
  a caber dentro del límite.
- Un archivo cambiado se nombra en un aviso hasta que el agente lo vuelve a
  leer. Un archivo eliminado se nombra una vez. Las escrituras propias del
  agente no se notifican.
- El aviso indica el ID del proyecto, la ruta y la herramienta para volver
  a leer el archivo. Así se distingue de otro con la misma ruta en el workspace
  del agente. Un delegado que comparte el workspace registra sus propias
  lecturas. La comprobación también funciona con las herramientas del proyecto
  sin Sandbox.
- Un run que perdió el acceso al proyecto no notifica nada y vuelve a comprobar
  en la siguiente solicitud.

Limitaciones:

- El registro pertenece a un solo run. Un run reanudado más tarde, en cualquier
  worker, empieza con un registro vacío, así que no notifica nada que cambiara
  antes de reanudarse. Escribir un archivo cambiado sigue exigiendo volver a
  leerlo.
- Solo se registran las herramientas de archivos del proyecto y las operaciones
  de archivos a través del proyecto seleccionado. Un archivo leído con un
  comando de shell o a través de `PROJECT_DIR` no.
- El aviso identifica el workspace del proyecto seleccionado. Su autoridad no
  supera la del usuario. Al mover el proyecto a otro almacenamiento se inicia
  un registro nuevo.
- Cada comprobación lee las rutas registradas o abre el workspace remoto una
  vez. Termina a los dos segundos. Si se agota el tiempo o falla la conexión,
  el aviso se aplaza hasta una solicitud posterior. La opción está desactivada
  por defecto, por los motivos de la sección siguiente.
- Cada comprobación lee un máximo de 1 MiB de contenido en total. Si un
  archivo crece por encima del límite restante, se puede volver a intentar
  en la siguiente comprobación. En sandboxd se requiere una lectura nativa
  con una respuesta sin comprimir de tamaño conocido. Cuando la lectura
  requiere comandos del intérprete, se omite el contenido, pero se sigue
  avisando de los archivos eliminados.

#### Cuánto cuesta una comprobación { #what-a-check-costs }

La comprobación se ejecuta antes de cada solicitud al modelo, así que su tiempo
se suma a cada paso de un run. La tabla da el tiempo p95 por comprobación,
medido con el harness
[`evals/stale_file_check`](https://github.com/vstorm-co/agenticos/tree/main/evals/stale_file_check):
5 series de 200 comprobaciones en un portátil Apple M1 Pro. Postgres y sandboxd
0.3.0 se ejecutaron en la máquina virtual de Docker Desktop en el mismo
portátil, y las propias comprobaciones de sandboxd elevaron la carga media por
encima de 6. Lee los tiempos como una estimación máxima para esa configuración.
El p95 de las distintas series varió como mucho un 25%, salvo un 39% con un
archivo de sandboxd. El valor por defecto no depende de ese caso.

Los tiempos del proyecto almacenado proceden de una medición posterior con una
carga media de 2,4-4,1.

| Archivos registrados | Proyecto sandboxd | Proyecto almacenado (`state`) |
|---|---|---|
| 1 archivo de 4 KiB | 111 ms | 20 ms |
| 5 archivos de 4 KiB | 142 ms | 20 ms |
| 20 archivos de 4 KiB | 348 ms | 21 ms |
| 20 archivos de 4 KiB, uno cambiado | 392 ms | 22 ms |
| 20 archivos de 50 KiB | 391 ms | 21 ms |
| 1 archivo de 4 KiB junto a un archivo no registrado de 50 MiB | - | 21 ms |
| 1 archivo de 4 KiB junto a 2000 archivos no registrados de 1 KiB | - | 21 ms |

- En un proyecto sandboxd, el tiempo crece con el número de archivos
  registrados, porque cada archivo es una solicitud al servicio de sandbox. Un
  servicio remoto añade a cada una su tiempo de red.
- En un proyecto almacenado, la comprobación es una consulta a la base de datos
  por los hashes de los archivos registrados. La consulta tardó menos de 1 ms en
  cada caso, y el tamaño de los archivos no cambia su tiempo. El resto de los
  20 ms corresponde a la sesión de la base de datos y a la comprobación de
  acceso al proyecto previa a la consulta. Postgres lee a la vez los hashes de
  todos los archivos del proyecto, unos 90 bytes por archivo, así que solo un
  proyecto con muchos miles de archivos hace más lenta la consulta.

Un despliegue que activa la opción acepta estos tiempos en cada solicitud al
modelo. El valor por defecto sigue desactivado hasta que una comprobación de 20
archivos sandboxd tarde 50 ms o menos.

## Workflow runs { #workflow-runs }

El trabajo hecho a través de una App en una tarea guardada en el proyecto - una
[tarea de App](artifacts.md#app-tasks) - aparece en **Workflow runs**, con la
actividad más reciente primero, la App, quién empezó la tarea y su estado. Se puede
acotar por estado, por workflow y por los días en que la tarea estuvo activa.

Abra una tarea para ver cada uno de sus runs con su workflow, su estado, quién lo
inició y cuándo, un reintento marcado como tal y la primera línea de un error.

Un run
cuyos resultados no se pudieron guardar dice por qué, y **Save again** los guarda como
quien lo pulsa, si puede usar el proyecto. Debajo
están los archivos que recibió, cuántas respuestas guardó la página y lo que entregaron
los runs, cada uno abierto como archivo propio del proyecto. **Open in** vuelve a la App
con la tarea abierta. Su creador, o quien puede editar el proyecto, puede borrarla: se
van su historial y sus respuestas, y los archivos de la carpeta del proyecto se quedan.

Solo se muestran las tareas guardadas en este proyecto: nunca la tarea personal de un
miembro, ni el trabajo para otro proyecto que usó la misma App o el mismo workflow.
Quien puede ver el proyecto lee la pestaña.

## Vista de grafo { #graph-view }

En el explorador de archivos, elige **Graph view** para explorar notas Markdown
enlazadas. La misma vista funciona con archivos compartidos del proyecto,
workspaces del sandbox y una carpeta Desktop autorizada. Cada ubicación conserva
su propio grafo; las notas locales no se suben al servidor.

El grafo se abre a pantalla completa con puntos de colores, enlaces finos y etiquetas
al ampliar o seleccionar una nota. Las flechas de dirección y etiquetas permanentes
son opcionales. La búsqueda, archivos, detalles y zoom están en paneles flotantes.
Los grupos colorean las notas por carpeta de forma predeterminada o por su primera
etiqueta. Puedes ocultar grupos, filtrar una carpeta con sus subcarpetas y restablecer
los filtros. El explorador usa el mismo árbol de carpetas e iconos que otros espacios.

Solo las notas Markdown indexadas son nodos; los demás archivos se abren en el visor
compartido. Arrastrar puntos solo organiza la vista, sin modificar archivos ni enlaces.
El control de pantalla completa o Escape restaura la vista incrustada; la flecha
atrás vuelve a los archivos.

Conecta notas con `[[notes/topic|etiqueta]]`, enlaces Markdown en línea como
`[Tema](topic.md)` o relaciones en el frontmatter:

```yaml
---
title: Memoria del agent
aliases: [Memory]
tags: [agents, research]
related: ["[[notes/retrieval]]"]
sources: [sources/report.md]
---
```

`links`, `related` y `sources` aceptan un texto o una lista de textos. Las URL
externas siguen siendo citas. Los wikilinks resuelven rutas exactas o nombres de
archivo, títulos o alias únicos; los nombres duplicados quedan sin resolver. Los
enlaces Markdown son relativos a su nota. Se ignoran ejemplos de código y
comentarios HTML.

Busca por título, ruta, alias o tag. Selecciona un nodo para ver sus enlaces,
enlaces entrantes y referencias sin resolver; **Open note** abre la nota. Los
archivos compartidos conservan **Edit file** y sus permisos existentes. Usa los
controles de zoom y arrastra el fondo vacío para desplazarte; la lista de notas
también funciona con teclado.

La vista relee los archivos cada 30 segundos mientras está abierta, al volver a
la ventana o con **Refresh**. Los agentes actualizan notas y enlaces sin generar
HTML. Las Apps ya actualizan bindings de tablas y logs de workflows, pero no
tienen un binding de archivos del workspace; este grafo lee las notas directamente.
Actualizar el grafo no inicia un agent para verificar hechos o fuentes.

Un escaneo incluye hasta 200 archivos Markdown, 256 KiB por archivo y 8 MiB en
total, dentro de los límites de la lista de origen. Se permiten hasta 256
relaciones por nota y 2048 en todo el grafo; alcanzar un límite también marca
el grafo como incompleto. Los alias y las etiquetas comparten un límite de
128 entradas por nota y 4096 en todo el grafo. La vista identifica archivos
omitidos o ilegibles, YAML inválido y listas incompletas. Una referencia ausente
puede indicar una nota omitida. La actualización es periódica; las ediciones
simultáneas pueden aparecer en escaneos diferentes.

## Carpetas locales en la aplicación de escritorio { #local-folders-in-the-desktop-app }

La pestaña **Archivos** separa **Archivos compartidos del proyecto** de **Este equipo**. Una carpeta autorizada al crear el proyecto se abre automáticamente en esa instalación; sin conexión se muestran primero los archivos compartidos. Elige Este equipo para conectar una carpeta. Los ajustes de carpeta permiten cambiarla o desconectarla; ruta y modo de acceso siguen visibles sin repetir el formulario.

Los archivos compartidos son copias subidas para personas con acceso al proyecto. Para compartir un archivo local, elige esa fuente y sube una copia. Los lugares no se sincronizan: editar localmente no actualiza la copia subida, y compartir el proyecto no concede acceso al disco. El espacio de trabajo compartido en Instrucciones solo cambia el almacenamiento del servidor; no conecta ni desconecta carpetas personales.

El selector nativo confirma el acceso, inicialmente de solo lectura. La conexión pertenece a la cuenta y organización actuales en este equipo. Desconectarla conserva permisos de otros chats. La vista muestra hasta 500 entradas, omite carpetas generadas como `.git` y `node_modules` y presenta errores de lectura sin cambiar silenciosamente a la nube.

Los nuevos chats del proyecto en escritorio heredan la carpeta y el acceso
aprobado. Las instrucciones del proyecto siguen vigentes; las herramientas del
sandbox trabajan localmente en lugar del contenedor compartido. Cambia
**Trabajar en** para un chat concreto; las conversaciones existentes conservan
su configuración. El acceso directo de carpeta junto al cuadro de mensaje abre
estas opciones. Un equipo desconectado o un permiso revocado no cambia la ejecución
a la nube. Los teléfonos y navegadores siguen usando los archivos compartidos y
no obtienen acceso remoto al equipo. Las respuestas y resultados de herramientas
guardados en el chat del proyecto siguen siendo visibles para sus lectores;
considera su audiencia antes de hablar de archivos privados.

## Compartir y permisos { #sharing-and-permissions }

Un proyecto es privado para quien lo creó hasta que lo comparte, con el mismo
diálogo **Compartir** que usa un agent o un skill: personas,
[departamentos](departments.md) o toda la organización, cada uno con un nivel.

| Nivel de permiso | Permiso         | Lo que permite                                                             |
| ---------------- | --------------- | -------------------------------------------------------------------------- |
| `read`           | `projects:view` | Ver el proyecto, sus archivos y sus instrucciones                          |
| `use`            | `projects:use`  | Chatear; añadir, editar, renombrar, mover y eliminar archivos              |
| `edit`           | `projects:edit` | Cambiar sus instrucciones y su agent predeterminado, compartirlo, borrarlo |

Los roles los tienen en los ámbitos habituales: Owner y Admin llegan a cada
proyecto, un Builder trabaja en los que se le comparten y los edita, un Member
edita los suyos y trabaja en los compartidos, y un Viewer lee lo que se le
compartió. Un chat cuyo autor pierde `projects:use` deja de llegar a los archivos
del proyecto en su siguiente turno.

**Los chats de un proyecto son de sus miembros.** Quien puede ver un proyecto lee
todos sus chats, y quien puede trabajar en él (`use`) los continúa: sus mensajes
llevan su nombre y su cara, así que un hilo en el que trabajaron varias personas
dice quién preguntó qué. Renombrar, archivar o borrar un chat sigue siendo cosa de
quien lo empezó. En la pestaña **Chats** cada fila dice de quién es el chat, qué
agents responden en él, cuándo se movió por última vez o quién está trabajando en
él ahora, y quién lo ha abierto - las últimas caras, con todos
los nombres al pasar el ratón; quien lo tiene abierto ahora mismo va primero, con
un punto verde. Un chat fuera de un proyecto sigue siendo de su
autor, como en el resto de la consola.

Al continuar un chat en la consola, el agente puede usar los argumentos y
resultados anteriores del historial. Puede volver a usar una herramienta que
funcionó antes y sigue disponible. Las llamadas nuevas se rigen por el acceso
del participante actual y las reglas de aprobación vigentes.

Un chat de un proyecto no se comparte por separado, ni por enlace ni con una
persona: se lee a través del proyecto, así que comparte el proyecto.

**Trabajar juntos en un chat.** Varias personas pueden estar a la vez en un chat
de un proyecto. Una barra sobre la transcripción muestra quién más lo tiene
abierto, y su propietario puede invitar a alguien desde ahí. Mientras alguien
escribe, los demás ven su cara y «Anna está escribiendo» sobre el campo de
escritura. La pregunta que hace una de ellas, y la respuesta del agent, aparecen para todos en el chat mientras se
escriben. **Responder** en cualquier mensaje lo cita sobre el campo de escritura, y
la respuesta lleva la cita - en pantalla y al agent, que lee el mensaje de cada
persona bajo su nombre y sabe que en el chat puede haber varias personas, así sabe
quién preguntó qué y a qué se refiere «sí, hazlo».

## Borrar un proyecto { #deleting-a-project }

Borrar un proyecto elimina su contenedor y todos sus archivos. Sus chats se
conservan como chats normales, fuera de cualquier proyecto, salvo uno cuyo autor
borró su cuenta: solo el proyecto llegaba a él, así que se va con el proyecto.

## Dónde aparecen los proyectos { #where-projects-show-up }

- **Proyectos** en la barra lateral muestra los tres usados más recientemente,
  encima del enlace a todos. Un icono indica los proyectos con una respuesta de chat que todavía no has leído.
- La lista de chats agrupa cada chat de los proyectos que puedes ver - los tuyos y
  los de tus compañeros - bajo el nombre del proyecto, encima de los chats que no
  están en ningún proyecto.
- La tarjeta **Proyectos** del dashboard muestra una fila de ellos, con los chats
  en cada uno.
- `GET /api/v1/projects` y sus subrutas forman parte de la API pública, así que un
  script puede crear un proyecto y llenarlo de archivos. Consulta [la API](api.md).


## Mantener un proyecto al día { #keep-a-project-on-track }

En la página del proyecto, elige **Mantener el proyecto al día**. Selecciona un agente publicado que puedas editar, revisa sus recursos y cuentas conectadas, nombra el nuevo agente y la tabla de tareas, elige la frecuencia y confirma expresamente la publicación y el inicio. Se crean una copia privada del agente, una tabla de tareas (privada salvo que elijas la organización), vistas guardadas de todas las tareas, tablero, tareas abiertas y bloqueos, y una rutina fijada a la nueva versión. El agente original no cambia.

La rutina actúa como tú dentro del proyecto y publica informes en su conversación. Lee las tareas, verifica avances con las fuentes aprobadas, actualiza próximos pasos y señala bloqueos y plazos. Enviar mensajes externos sigue requiriendo la autorización habitual. Las fuentes nuevas, un nuevo consentimiento de cuenta o la sustitución del espacio de trabajo requieren otra revisión de acceso. Perder acceso al proyecto detiene las herramientas siguientes; las notificaciones pendientes vuelven a comprobar el acceso actual del destinatario. Un intento idéntico reutiliza los recursos existentes. Gestiona la frecuencia y la revisión de acceso en Rutinas y abre la tabla desde el proyecto.

Una conversación programada sin propietario dentro de un proyecto puede ser renombrada, archivada o eliminada por quien tenga permiso para editar ese proyecto. Los chats iniciados por otra persona siguen bajo la gestión de esa persona.


Eliminar un proyecto también borra sus entradas de memoria y copias compartidas derivadas e intenta retirar los webhooks registrados antes de eliminar sus rutinas en cascada. Un proveedor no disponible se registra y no bloquea la eliminación.


## Recursos vinculados { #linked-resources }

La pestaña **Recursos** agrupa agentes, workflows, aplicaciones y tablas existentes sin copiarlos. Una pestaña vacía sugiere por su nombre lo que puedes vincular: pulsa **Add** junto a un elemento o **Browse everything** para seleccionar varios y, si quieres, marca un workflow vinculado como principal. Un recurso puede pertenecer a varios proyectos. Busca en la lista por nombre o descripción; los catálogos de agentes y workflows también ofrecen un filtro de proyecto. Los nombres de proyectos se encuentran en la paleta de comandos.

Los vínculos no conceden acceso: cada recurso conserva sus propios permisos, versiones y horarios. Quitar un vínculo o eliminar un proyecto mantiene intacto el recurso original. Eliminar un recurso elimina sus vínculos. Marcar un workflow principal no lo ejecuta.

Un proyecto abre **Chats** por defecto; un enlace a una pestaña concreta sigue abriendo esa pestaña. Usa el signo más junto a un proyecto reciente en la barra lateral del chat para iniciar allí un nuevo chat. Los proyectos de solo lectura no ofrecen esta acción.

## Copiar un proyecto { #copy-a-project }

Para previsualizar e importar un paquete de proyecto, necesita el permiso `projects:create`. Durante la importación, el sistema comprueba por separado los permisos de cada recurso vinculado que decida crear o reutilizar.

Puede vincular recursos que pueda ver y elegir uno de los flujos de trabajo vinculados como punto de entrada. Después de la importación, necesita `projects:edit` para cambiar los vínculos o el punto de entrada. Para restaurar archivos y carpetas de un ZIP, necesita `projects:use` en el proyecto nuevo.

Abra un proyecto y seleccione **Exportar**. Elija las definiciones vinculadas. Elija ZIP y seleccione hasta 500 archivos y carpetas. Seleccione una carpeta como `reports/` para conservarla aunque esté vacía. Seleccione sus archivos por separado. La API acepta las mismas rutas en `project_paths`. Revise primero el contenido porque puede incluir información privada.

En **Proyectos**, seleccione **Importar** y revise cada asignación. La copia es privada y usa archivos almacenados. Los agentes y flujos de trabajo nuevos quedan como borradores. Puede copiar las aplicaciones y tablas compatibles, vincular las existentes u omitirlas. Las copias de las aplicaciones son privadas. Para activar las acciones y consultas, revise y restaure la versión con los vínculos. Los permisos, las credenciales y el historial de ejecuciones se quedan en el proyecto original.

Con permiso para ver conexiones, puede asignar un destino al entorno aislado de origen. La importación mantiene los archivos en el almacenamiento. Revise después el destino sugerido y confirme la transferencia de archivos. Compruebe el entorno de ejecución en los ajustes del proyecto. Los clientes de la API usan el identificador de `reused` en una solicitud independiente a `POST /projects/{project_id}/workspace-move`.

Para recuperar un agente o flujo, elige **Restaurar un borrador existente** después de importar. Elige la copia privada y un destino que puedas editar. Confirma su nombre para sustituir todos los cambios sin publicar. Quienes tengan acceso al borrador podrán ver el resultado. Las versiones publicadas, los ajustes del flujo y los permisos se mantienen. Revisa las dependencias reasignadas antes de publicar. Los clientes de la API leen el borrador importado y envían su grafo a `PATCH /workflows/{id}/draft` o su especificación con el nombre y la descripción del destino a `PUT /agents/{id}/draft`. En ambos casos envía la `expected_revision` del destino. Si otra persona ha guardado cambios, revisa el nuevo borrador antes de volver a intentarlo.

Active la opción de versiones publicadas para exportar las configuraciones de agentes y los grafos de flujos publicados. El proyecto conserva su configuración actual. Si inicia la exportación desde un agente o flujo, publíquelo primero.

Los responsables pueden copiar esquemas independientes en tablas privadas
nuevas. En ZIP, seleccione **Table records** para incluir hasta 10 000 filas
actuales dentro del límite de 4 MiB del manifiesto. Revise los datos antes de
compartirlos. Con numeración automática solo se copia el esquema. Asigne las
tablas con vínculos, personas, agentes, texto enriquecido, plantillas o relleno
automático a tablas existentes. Las copias tienen nuevos identificadores de
columnas y opciones. Revise los vínculos de los flujos antes de publicarlos.
Las celdas vacías se mantienen vacías. Si un registro usa una opción archivada,
sustitúyala antes de exportar los registros o copie solo el esquema.

## Libro compartido con una habilidad privada { #private-skill-workbook }

El [ejemplo de libro](https://github.com/vstorm-co/agenticos/tree/main/examples/project-workbook)
incluye una habilidad importable con instrucciones, generador Python, referencias,
prueba y una plantilla XLSX binaria real. Importa `quote-builder`, mantenla privada
y vincula su versión publicada a un agente que los usuarios puedan ejecutar. Usa
Docker con `openpyxl`, ámbito privado por conversación o ejecución y archivos del
proyecto en vivo. Mantén el destino **Automático** o **Agente**. La plantilla,
los scripts, las credenciales y los archivos temporales permanecen con el agente.

1. Comparte el proyecto mediante un grupo o permisos explícitos. Inicia su chat
   y adjunta allí `Wejście/Żółć 📊.xlsx`. El ejemplo espera números en A1/B1 y
   conserva las fórmulas de otras celdas. Esta es la entrada compartida: no hace
   falta subirla de nuevo al agente ni usar una herramienta de transferencia.
2. Abre **Herramientas y archivos**. El estado comprueba la configuración del
   agente y, en servidores actualizados, el transporte verificado de la pasarela,
   sin crear entornos ni concesiones. Si la ejecución no está disponible, indica
   el paso del administrador. El chat de texto y las herramientas de archivos
   autorizadas siguen disponibles. El transporte correcto no garantiza la
   autorización del vínculo ni la salud del montaje: cada comando y operación
   de archivos sigue verificándolas.
3. Pide al agente usar `quote-builder` y guardar explícitamente
   `Wyniki/Oferta v1.xlsx`. El generador resuelve ambos argumentos bajo el
   `PROJECT_DIR` del servidor, usa su plantilla privada y crea el resultado
   exclusivamente. Conserva la entrada y rechaza rutas existentes. Descarga
   el resultado desde Archivos del proyecto o el selector de archivos del chat.
4. Otro miembro autorizado inicia un chat separado en el mismo proyecto, usa
   `Wyniki/Oferta v1.xlsx` como entrada y guarda `Wyniki/Oferta v2.xlsx`. El último
   argumento opcional cambia el factor de la fórmula, por ejemplo a `3`. El
   primer resultado se conserva. Compartir el proyecto no concede acceso directo
   a la biblioteca privada de habilidades ni a los archivos temporales de otros chats.

Para una pasarela firmada por una CA de la organización, el administrador necesita
sandboxd y exportador actualizados con `SANDBOXD_FILESYSTEM_CA_BUNDLE`. Monta un
**paquete público de CA PEM** de solo lectura en sandboxd y configura su ruta en
el contenedor, por ejemplo `/operator-ca/organization.pem`. El límite es 64 KiB;
se rechazan claves privadas. El intermediario amplía las raíces públicas y pasa
las mismas raíces adicionales solo al exportador privado. Se mantienen las
comprobaciones de nombre de host y caducidad. Activar montajes o rotar el paquete
no sustituye silenciosamente el entorno privado: inicia un chat nuevo o recrea
explícitamente su sistema de archivos conservando los archivos. Nunca desactives
la verificación de certificados.

La conexión HTTPS del cliente API a sandboxd es un transporte separado. Si también
requiere esa CA, configura `SSL_CERT_FILE` con **raíces públicas y de la organización**.
El ajuste del sistema de archivos cubre sandboxd→pasarela y exportador→pasarela.
Ni el modelo ni un miembro del proyecto eligen esta configuración de confianza.

El trabajo CI **Project files live acceptance** construye el código sandboxd revisado
y fijado exactamente en el flujo, sin publicar una dependencia. Usa PostgreSQL real,
pasarela HTTPS y NFS de Linux: recursos privados importados, entrada XLSX Unicode,
fórmulas, descargas compartidas, versiones nuevas, rechazo de sobrescritura y acceso
revocado o caducado. Esta prueba determinista del comando no afirma que un modelo
concreto haya elegido la herramienta correcta.
