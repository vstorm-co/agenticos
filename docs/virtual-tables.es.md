---
source_sha: "5cf8dfe3047d"
---

# Virtual Tables { #virtual-tables }

Elige el icono de una tabla junto a su nombre en la vista de detalle. Su fila en la [página de inicio de Tablas](#tables-home) y la fila del dashboard usan el mismo símbolo. **Usar icono predeterminado** lo restablece; no cambian columnas, registros ni versiones del esquema. El control respeta el acceso de administración, incluidas las restricciones de los tableros de tareas.

Una **virtual table** es una tabla tipada de registros que una organización mantiene
para sus agents, [workflows](workflows.md) e integraciones: pedidos por conciliar, archivos por
procesar, leads a los que dar seguimiento.

Las tablas son metadatos más JSONB. Nada crea una tabla SQL física, así que crear una
tabla cuesta una fila, renombrar una columna no cambia ningún registro y ningún tenant
puede hacer crecer el catálogo de la base de datos. Toda lectura y escritura pasa por
un único servicio, `VirtualTableService`, de modo que la consola, las herramientas del
agent, los nodos de workflow y la API pública comparten las mismas reglas. Esta página
describe el servicio y sus rutas HTTP bajo `/api/v1/tables`; el documento OpenAPI es su
contrato.


El espacio de la tabla ocupa automáticamente el área disponible, sin botón de ampliación. Los detalles del registro se abren desde abajo en el teléfono y en un panel lateral en pantallas más grandes. Las filas quedan directamente bajo la barra, sin un segundo marco ni un panel vacío con márgenes. El catálogo ocupa el espacio disponible y solo muestra paginación cuando hay varias páginas.

En el teléfono, la **Tabla** muestra tarjetas de forma predeterminada. Una vista predeterminada guardada o un formato indicado en el enlace tiene prioridad. Toca una tarjeta para ver los detalles o marca la casilla para seleccionar el registro. Usa el botón de cuadrícula para editar celdas o elige **Lista** en **Formato** para ver filas compactas. Puedes buscar y añadir registros al pie de la tabla.

Cada tabla muestra los campos bloqueados `created_at`, `updated_at`, `created_by` y `updated_by` del registro. Son las mismas propiedades que aparecen sobre Markdown, no copias editables en celdas. Antes de la primera actualización, `updated_at` muestra la fecha de creación. Permanecen visibles al ocultar columnas propias. Sus nombres están reservados al añadir o renombrar columnas; los nombres antiguos existentes siguen siendo legibles.

Configura un **Default value** con su tipo en los ajustes o al añadir una columna. Los registros nuevos lo usan solo si se omite el campo; un valor explícito o null tiene prioridad. Al enviar un esquema, los valores predeterminados de selección pueden usar IDs o etiquetas; el servidor guarda IDs. Elige el color de cada opción en su lista; **Automatic** conserva la paleta original. Cambiar el color mantiene los IDs y la revisión de significado de la columna.

La entrada rápida está justo después de las filas cargadas, en su área de desplazamiento. El CSV de la consola incluye las cuatro propiedades del registro. Las exportaciones API mantienen su formato salvo que se solicite `include_metadata: true`. Al crear una tabla desde un CSV exportado se omiten las propiedades del sistema; los registros importados reciben nuevos metadatos del sistema.

En un documento Markdown, escribe `/` al principio de una línea para buscar un bloque: tarea, título, lista, cita, código, separador, tabla, imagen, vídeo o enlace. Las flechas y Enter eligen el bloque; Escape cierra el menú. Pega imágenes copiadas directamente en el editor. Las imágenes PNG, JPEG, GIF y WebP de hasta 100 MiB se guardan con la tabla, cuentan para su cuota y respetan sus permisos actuales. Siguen disponibles tras archivar la tabla, también mediante las referencias del historial de registros.

Una imagen de una base de conocimiento que un agente o un workflow escribe como `![pie](picture:<id>)` se copia a la tabla al guardar, con el acceso de quien escribe a la base de conocimiento, y después se muestra a los lectores de la tabla como una imagen pegada; una imagen que quien escribe no puede leer rechaza el registro como `INVALID_RECORD`. Una escritura copia como máximo 20 imágenes, y lee cada una una sola vez, sin importar cuántos registros y celdas la nombren. El paso de workflow `convert.markdown_to_email` convierte esa celda en el cuerpo de un correo con las imágenes adjuntas en línea, para un envío por Outlook.

Los tipos de columna `user` y `agent` hacen referencia a un miembro de la organización o un agente de IA accesible; `multi_user` y `multi_agent` a un máximo de 100 identidades distintas. Elige por nombre entre sugerencias con avatares. Se guardan UUID estables; la pertenencia y el acceso al agente se comprueban al escribir y al configurar valores predeterminados. Las referencias individuales admiten `eq`, `ne`, `in` e `is_null`; las múltiples, `contains` e `is_null`. Las columnas de identidad no se pueden ordenar.

**Plantillas de documentos** en un campo Markdown abre la biblioteca de esa columna. Guarda el documento actual, personaliza una plantilla inicial, edita o elimina plantillas con nombre y elige una predeterminada. Esta completa automáticamente los registros nuevos; editarla no reescribe los documentos existentes. Cada columna admite hasta 10 plantillas con un total de 100.000 caracteres. Las propiedades normales del registro aparecen encima del contenido de los documentos en el panel del registro.

Seleccionar registros muestra una barra flotante en la parte inferior de la cuadrícula, sin desplazarla: cuántos registros hay seleccionados, un control que borra la selección y **Eliminar**. Escape también borra la selección, salvo que antes lo atienda un menú, un diálogo o un campo en el que estés escribiendo.

La primera columna numera las filas; en una tabla que puedes editar, el número de una fila se convierte en su casilla al señalar la fila, y en cuanto marcas una, todas las filas muestran la suya. El botón para abrir el registro permanece junto a ella, incluso al desplazar horizontalmente la tabla, y en el escritorio aparece al pasar el puntero.

El panel lateral de un registro muestra las fechas y los autores de creación y actualización, con avatares. La página propia de un registro los guarda en **Activity**: el título se edita en su sitio, los campos vacíos al abrirla esperan tras **Show empty fields** y las herramientas de un documento aparecen mientras escribes. Un documento con texto se abre en Preview y uno vacío en Write. Cada encabezado de columna lleva el icono de su tipo, también las columnas del sistema, y el selector de vistas muestra cuántos registros contiene la vista.

La fila bajo los registros muestra **Calcular** en cada columna. Elige en su menú qué calcula: **Recuento**, **Vacíos** y **Rellenos** para cualquier columna, **Marcados** y **Sin marcar** para una columna sí/no, y **Suma**, **Promedio**, **Mín** y **Máx** para un número, un entero o un rollup, escritos como las celdas de la columna.

La cuadrícula carga los registros por páginas a medida que te desplazas, así que una cifra abarca los registros cargados hasta ahora: hasta que se cargan todos los registros que coinciden, la cifra aparece subrayada con puntos, y su descripción emergente y su menú indican cuántos registros abarca. Las elecciones se recuerdan por tabla y vista en este navegador; no se guardan con la vista, y quienes comparten la vista eligen las suyas.

## Clientes externos { #external-clients }

El origen de una escritura se registra aparte del miembro que la autoriza. Las nuevas escrituras guardan `created_source` y `updated_source` con tipo, ID y nombre: persona, agente, clave API, workflow o sistema. La consola muestra el avatar de la persona, el retrato del agente o un icono API/workflow junto al nombre en las columnas de sistema y propiedades del documento. La creación establece ambos orígenes; las modificaciones conservan al creador. Los registros antiguos mantienen su miembro registrado sin inventar el origen histórico. Estos campos no se pueden proporcionar mediante valores ni Markdown.

Las claves de API de la organización se aceptan en `/api/v1/tables`. Envía
`Authorization: Bearer aos_…`; la organización procede de la clave. Leer requiere
`tables:view`, escribir registros y esquemas `tables:edit`, y crear una tabla
`tables:create`. Se aplican tanto el acceso actual del emisor como los permisos de
la clave. El historial y los recibos identifican al emisor; la clave no amplía su
acceso. Una tabla inaccesible responde `404`, un permiso de colección ausente `403`,
una revisión obsoleta `409`, y una consulta o registro no válido `422`. Repetir una
escritura con el mismo `Idempotency-Key` y cuerpo devuelve el resultado original
sin otro evento de creación.

`POST /api/v1/tables/{id}/records/query` acepta `columns` (hasta 100 IDs de columnas
activas) además de filtros, orden, skip y limit. Solo esas celdas y etiquetas de enlaces
llegan a la respuesta. `null` conserva el registro completo; `[]` devuelve solo
metadatos. Las columnas calculadas se evalúan antes de la proyección, sin tener que
seleccionar sus dependencias. Los mismos registros aparecen inmediatamente en la
consola; el trigger de la tabla se ejecuta de forma asíncrona sin retrasar el CRUD.

## La página de inicio de Tablas { #tables-home }

**Tablas** muestra todas las tablas que puedes abrir en una sola lista, con el cambio
más reciente primero; **Pertenece a** indica de quién es cada una. **Filtros** la
reduce a **Mías** (las tablas que posees y tu propio tablero de tareas),
**Organización** (las que puede abrir cualquiera en ella), **Agentes** (tableros de
tareas de agentes y tablas con un registro que un agente creó o cambió por última vez;
un registro que una persona cambió después ya no cuenta), **Proyectos** (tableros
de tareas de proyectos y tablas vinculadas a un proyecto) o **Compartidas conmigo**,
cada una con su recuento. Una tabla puede contar en más de una. El filtro se guarda
en la dirección (`?scope=`), así que un enlace lo abre.

**Nueva tabla** pregunta primero por dónde empezar: **Tabla en blanco**, **Tablero de
tareas** o una plantilla. Una plantilla crea una tabla en un paso y la abre. **Nota**, **Calendario**,
**Hoja de ruta**, **CRM** y **Notas de reunión** traen sus columnas y vistas
compartidas, la primera como predeterminada; un nombre ya usado recibe el siguiente
número. El estado **At risk** de una hoja de ruta es amarillo, y la línea de tiempo
lo marca. **Tablero de tareas** abre tu propio tablero en lugar de crear otro, y
**Tabla en blanco** abre el diálogo de columnas.

**Sprints** crea dos tablas: un backlog, cuyos registros reciben una **Key**
numerada y llevan puntos, un épico, una persona, un agente, fechas y un orden, y una
tabla de sprints con su inicio y su fin, a la que enlaza la columna **Sprint** del
backlog. La segunda recibe el nombre que la consola le da en tu idioma, numerado si
ya existe. El backlog se abre en su **Sprint board**, que funciona por sprints,
junto a **Backlog** (registros sin sprint), **By person**, **Timeline** y
**All work**.

En **Tablas**, tu tablero privado de tareas aparece primero si coincide con la
búsqueda y los filtros. Las demás tablas se ordenan por el cambio más reciente,
incluidos los cambios en los registros. Cada tarjeta muestra el propietario,
las vistas, el tamaño y quién hizo el último cambio. Si fue un agente, verás su
nombre. En una pantalla ancha, la tarjeta empieza con las tres primeras columnas
y los registros más recientes. Usa **Filters** para filtrar por propietario.

Encima de las tablas, **Pages** muestra los registros cuyos títulos coinciden
con la búsqueda, empezando por los modificados más recientemente. Cada resultado
se abre como una [página](#record-page). Solo se incluyen registros de tablas
con una columna de documento.

Las rutas detrás: `GET /tables?scope=` con `sort=home`, los recuentos
`scopes` y `previews=true` para las primeras filas de las tarjetas, `GET /tables/templates`, `POST /tables` con `template`, y `GET /tables/pages?search=` para páginas por título. El
título de una página es la primera columna de texto de su tabla; la búsqueda lee las 200
tablas cambiadas más recientemente.

## Cómo se construye una tabla { #how-a-table-is-built }

| Parte | Qué es | Identidad |
|---|---|---|
| **Table** | Un nombre, un propietario, una visibilidad y grants, como un [archivo de contexto](context.md) | `id`, estable |
| **Schema version** | Una instantánea inmutable de las columnas. Un cambio añade la versión N+1 | `version` |
| **Column** | Una etiqueta, un tipo, si puede estar vacía y un valor por defecto opcional | `id`, estable |
| **Option** | Una opción de una columna select | `id`, estable |
| **Record** | Valores de celda indexados por el id de la columna, una revision y un `external_id` opcional | `id`, estable |

Los valores se indexan por el **id** de la columna, nunca por su etiqueta. Por eso
renombrar reescribe una versión del esquema y ningún registro. Un registro recuerda la
versión del esquema con la que se escribió por última vez.

Un registro guarda solo las celdas que tienen valor. Una celda enviada como `null` se
vacía, y una lectura no muestra nada para ella. En un create, el valor por defecto de una
columna rellena solo las celdas que omites; una celda que envías como `null` queda vacía.

## Tipos de columna { #column-types }

| Tipo | Se guarda como | Filtros |
|---|---|---|
| `text` | Texto de hasta 1.000 caracteres | `eq` `ne` `contains` `starts_with` `in` `is_null` |
| `long_text` | Texto de hasta 100.000 caracteres | igual que `text` |
| `rich_text` | Fuente Markdown de hasta 100.000 caracteres | igual que `text` |
| `email` | Una dirección con una `@` y un punto en el dominio, de hasta 254 caracteres | igual que `text` |
| `url` | Una dirección `http` o `https` con host, de hasta 2.048 caracteres | igual que `text` |
| `phone` | Dígitos, espacios y `+ ( ) - . /`, al menos cinco dígitos, y una extensión como `x12` o `ext. 12` al final. Un espacio de no separación, un guion tipográfico o un prefijo `tel:` pegados se guardan como un espacio, un guion y nada | igual que `text` |
| `number` | Un número finito | `eq` `ne` `lt` `lte` `gt` `gte` `in` `is_null` |
| `integer` | Un número entero, como máximo 2^53 - 1 | igual que `number` |
| `rating` | Un número entero de 1 a 5 | igual que `number` |
| `boolean` | `true` o `false` | `eq` `ne` `is_null` |
| `date` | `YYYY-MM-DD` | igual que `number` |
| `datetime` | ISO 8601 con zona horaria, guardado como UTC | igual que `number` |
| `single_select` | El id de una opción | `eq` `ne` `in` `is_null` |
| `multi_select` | Una lista de ids de opciones | `contains` `is_null` |
| `link` | Una lista de hasta 100 ids de registros de la tabla que enlaza | `contains` (un id de registro) `is_null` |
| `lookup`, `rollup` | Nada: se calcula al leer un registro | ninguno |
| `formula` | Nada: se calcula al leer el registro a partir de sus otras columnas | ninguno |
| `autonumber` | Un número entero que la tabla da a cada registro al crearlo | los mismos que `number`, sin `in` ni `is_null` |

El texto se guarda exactamente como se envía. Los espacios al principio y al final, los
saltos de línea y los valores formados solo por espacios son datos del usuario, así que
no se recortan. Solo se aplica un límite de longitud, y el carácter NUL se rechaza, en las celdas y también en nombres, etiquetas,
descripciones y external ids, porque PostgreSQL no puede almacenarlo.

Un valor rechazado nombra su columna por su etiqueta en el mensaje del rechazo, y
`details.fields` conserva la ruta `values.<column id>`. En la consola, un valor
rechazado se queda en su celda, o en su campo del panel del registro, con el motivo
debajo.

Las comparaciones solo coinciden con celdas que tienen valor. Usa `is_null` para
encontrar las vacías. `contains` y `starts_with` toman un trozo de un valor, así que
`@example.com` encuentra en una columna `email` las direcciones de un dominio.

Las herramientas de tablas de un agente y los pasos de tabla de un workflow nombran una
elección por la etiqueta de su opción, sin distinguir mayúsculas: escriben y filtran por
etiqueta, y leen las elecciones de un registro como etiquetas, también la de una opción
archivada. Un valor que no nombra ninguna opción activa se rechaza con las opciones de
la columna.

### Números automáticos { #automatic-numbers }

Una columna **Automatic number** (`autonumber`) da a cada registro nuevo el
siguiente número de su tabla, empezando por 1, de modo que un elemento puede
llamarse `AOS-431`. Su `prefix` opcional, una letra seguida de hasta nueve letras o
dígitos, solo cambia cómo se muestra: la consola y una exportación muestran
`AOS-431`, mientras que la celda, un filtro y una ordenación usan `431`. Nadie
escribe el número, ni en la consola, ni por la API, ni un agente, y una
restauración lo deja igual. Un número nunca se da dos veces, ni siquiera después de
borrar su registro.

Añadir la columna, o sacarla del archivo, numera los registros
que no tienen número, del más antiguo al más nuevo, cada uno como una revisión
nueva. Puede convertirse en texto, número o número entero; ningún tipo se convierte
en ella.

### Texto enriquecido y Markdown { #rich-text }

Elige **Rich text (Markdown)** para notas con títulos, listas, tareas, tablas, enlaces y código. Al pulsar una celda se abre el registro. **Write** ofrece un campo de documento y herramientas para negrita, cursiva, enlaces, imágenes y vídeo. **Preview** usa el renderizador del chat para enlaces e imágenes; los enlaces HTTP(S) directos a MP4, WebM u Ogg se muestran como vídeos con controles y sin reproducción automática. El HTML sin procesar no se ejecuta. En pantallas más anchas, **Expand editor** abre más espacio. Los documentos guardados comienzan en la vista previa; **Write** abre la edición.

Kanban muestra la tarjeta bajo el puntero y resalta el destino; durante el guardado la tarjeta ya aparece en la columna elegida. Un rechazo restaura la columna anterior y conserva las acciones del conflicto. Move to sigue disponible con el teclado.

Las propiedades del documento aparecen encima del editor Markdown. **Created**, **Last updated** y **Created by** proceden del registro y no se pueden modificar mediante Markdown. La fecha de actualización sigue las escrituras de todo el registro, incluidas otras celdas; antes de la primera actualización se muestra la fecha de creación.

Guarda las propiedades del documento en columnas tipadas de la tabla. El editor Markdown ya no añade ni edita propiedades YAML. Las nuevas plantillas de cuaderno contienen solo Markdown. Las cabeceras importadas existentes se conservan al editar el contenido para evitar perder datos históricos. Las fechas automáticas y las identidades de origen siguen procediendo del registro.

Elige una plantilla predeterminada al crear una columna de texto enriquecido o en **Columns**. Puedes personalizar un documento vacío, una nota, notas de reunión o una descripción de proyecto. Se utiliza el `default` existente de la columna: consola, API y workflow lo aplican al crear cuando se omite la celda. Un valor explícito, incluida una cadena vacía, tiene prioridad. Cambiar la plantilla solo afecta a registros nuevos. **Use column template** sustituye el contenido de un documento existente tras confirmar y conserva sus propiedades. Las consultas de texto y las conversiones mantienen sus contratos anteriores.

## Enlaces, búsquedas y resúmenes { #links-lookups-and-rollups }

Una columna `link` guarda registros de otra tabla, o de la misma, indicada por
`link_table_id`. Al escribir se comprueba que cada registro existe en esa tabla
y que quien escribe puede verla, así que un enlace no sirve para averiguar qué
ids tiene una tabla privada. Un registro devuelve sus enlaces con nombre, en
`links`, por el primer valor de texto de cada registro enlazado, y si no, por su
id externo. Un registro enlazado que se borró después simplemente desaparece.

Un `lookup` lee una columna de los registros enlazados a través de una columna de
enlace de la misma tabla (`link_column_id`, `target_column_id`): los valores, y
una elección por su etiqueta. Un `rollup` calcula algo a partir de ellos:
`count` de los enlaces, o `sum`, `avg`, `min` o `max` de una columna de números -
`min` y `max` también de fechas. Ambos se calculan al leer el registro y nunca se
guardan, escriben, filtran ni ordenan.

Lo que muestra una búsqueda no llega más allá de lo que su lector puede ver: una
tabla enlazada que el lector no ve deja los enlaces sin nombre y vacía cada
búsqueda y resumen a través de ellos. Un enlace conserva su tabla para siempre.
Una búsqueda lee una columna con valores, no otro enlace ni otra búsqueda, y
archivar una columna de enlace se rechaza mientras algo lea a través de ella. Una
exportación escribe un enlace con los nombres de sus registros y una búsqueda con
lo que leyó.

## Fórmulas { #formulas }

Una columna `formula` calcula un valor a partir de las otras columnas del
registro: `{Price} * {Quantity}`, `IF({Total} > 100, "large", "small")`,
`ROUND({Total} / {Count}, 2)`, `DAYS({Due}, TODAY())`. Una columna se nombra por su
etiqueta entre llaves, y renombrarla reescribe cada fórmula que la nombra. Una
fórmula calcula con `+ - * / %`, compara con `= <> < <= > >=`, une condiciones con
`and`, `or` y `not`, y llama a `IF`, `ROUND`, `ABS`, `MIN`, `MAX`, `CONCAT`, `LEN`,
`UPPER`, `LOWER`, `DAYS` y `TODAY`. Una elección se lee por su etiqueta.

Puede leer cualquier columna viva con valores, incluido el resultado de una
búsqueda o un resumen, pero no un enlace ni otra fórmula, y una columna que lee
una fórmula no se puede archivar. Guardar el esquema comprueba la fórmula y dice
qué le pasa. Un valor que no puede calcular - una división por cero, texto en una
suma, una celda vacía - deja vacía la celda de ese registro. Una fórmula se
calcula al leer el registro y nunca se guarda, escribe, filtra ni ordena.

Los decimales se escriben con punto, `{Price} * 1.23`, en cualquier idioma: una
coma separa los argumentos de una función, así que `{Price} * 1,23` se rechaza con
esa indicación en lugar de leerse como número, y lo mismo una llamada a la que la coma da un valor de
más, como `IF({Price} > 0,5, "yes", "no")`.

El número de valores de una llamada se comprueba al guardar su
fórmula: una guardada antes sigue funcionando, y las demás columnas de la tabla se pueden
cambiar, hasta que alguien la edite. El rechazo da un motivo estable en
`details.formula.reason`, como `decimal_comma` o `not_a_column`, que la consola usa
para decirlo en el idioma de quien lee. La consola muestra los números, también el
resultado de una fórmula, con el separador decimal de quien lee - `12,177` en
polaco - y no agrupa un número de cuatro cifras.

## Cambiar un esquema { #changing-a-schema }

`PUT /tables/{id}/schema` recibe la lista completa de columnas que debe tener la tabla y
la `expected_version` que el llamante leyó por última vez. El servicio la concilia con
las columnas actuales:

- Una columna con `id` es esa columna. Una columna sin él es nueva.
- El **tipo de una columna cambia solo a uno como el que se leen sus valores**, y el
  cambio reescribe el valor de cada registro. Cualquier valor pasa a texto; el texto
  pasa a número, sí/no, fecha o selección única cuando lo dice - una selección recibe
  una opción por cada valor distinto; un entero pasa a número y vuelve cuando es
  entero; una fecha pasa a fecha y hora, y una fecha y hora pasa al día en que cae en
  `time_zone`, una zona IANA que por defecto es `UTC`; una elección pasa a varias y
  vuelve cuando es una. Cualquier otro cambio se rechaza.
- Un cambio que algún valor no supera se rechaza con cuántos y un ejemplo, y no se
  escribe nada - salvo que el `id` de la columna esté en `clear_unconvertible`. Entonces
  esas celdas se vacían, y el historial de cada registro conserva el valor que tenía.
  Una columna obligatoria nunca se vacía: primero hay que hacerla opcional.
  `POST /tables/{id}/schema/preview` recibe el mismo cuerpo y no escribe nada. Para cada
  columna que cambia de tipo responde cuántos valores se quedan, se reescriben y no se
  convierten, con hasta tres ejemplos de cada uno y `can_clear`.
- Lo que usa la columna rechaza un cambio de tipo como rechaza un archivado. Un
  registro cuyo valor se lee de otra forma en el nuevo tipo pasa a una nueva revisión,
  así que una edición contra su valor antiguo es un conflicto, y su historial registra
  el cambio a nombre de quien lo hizo; un valor que el cambio deja igual mantiene la
  revisión de su registro. Un cambio de tipo no dispara ningún [trigger](#triggers):
  una edición del esquema no inicia un workflow por registro.
- El texto pasa a una columna `email`, `url`, `phone` o `rating` cuando cada valor se
  lee como tal, y un número pasa a valoración cuando es un entero de 1 a 5. Cada una
  vuelve a texto, y una valoración también a número.
- No se borra nada. Una columna u opción omitida se **archiva**: sus valores siguen
  siendo legibles y filtrables, y escribir en ella se rechaza con `ARCHIVED_COLUMN`.
- Las archivadas cuentan para los límites. Una tabla tiene como máximo 100 columnas y una
  columna select como máximo 100 opciones, archivadas incluidas. Un cambio que superara
  alguno se rechaza con `INVALID_SCHEMA` y no añade versión, así que no se puede sustituir
  una lista llena de opciones; añade una columna nueva en su lugar.
- Una columna nueva obligatoria necesita un valor por defecto, ya que los registros
  existentes no guardan nada para ella. Una columna existente no puede pasar a ser
  obligatoria mientras algún registro no tenga valor en ella, y una columna obligatoria no
  puede volver del archivo sin un valor por defecto, porque los registros escritos mientras
  estaba archivada no podían guardar uno.
- Una `expected_version` obsoleta es un `SCHEMA_VERSION_CONFLICT`.
- Un envío idéntico a las columnas actuales, con los mismos ids, orden, etiquetas y
  opciones, no cambia nada: no se añade versión y se devuelve la tabla actual. Reordenar o
  cambiar una etiqueta es un cambio.

Salvo un cambio de tipo, los registros no se reescriben. Un registro escrito con la versión 1 sigue siendo legible
y editable con la versión 4; una columna obligatoria que nunca tuvo recibe su valor por
defecto la próxima vez que se edita el registro.

Cada columna lleva una **`revision`** de solo lectura, que es `0` para una columna nueva y
para toda columna que existía antes de añadirla. Cuenta los cambios en lo que *significan* los
valores de la columna, para que una [página](artifacts.md#live-data) publicada pueda saber que
la columna contra la que se publicó ya no es esa. Sube una unidad con:

- una conversión de tipo;
- un cambio en una fórmula, comparada después de propagar un renombrado, de modo que renombrar
  una columna que lee una fórmula no cuenta, pero que otra columna tome la etiqueta sí;
- un destino distinto de un enlace, lookup o rollup, o un agregado distinto;
- archivar o restaurar la columna, o archivar o restaurar una de sus opciones de selección.

Una etiqueta, un valor por defecto o una obligatoriedad nuevos, una opción de selección
renombrada y una opción nueva la dejan como estaba. Un filtro guarda ids de opción, así que
ninguno de esos cambios altera lo que coincide con un filtro. Una columna de `TableRead` se
puede devolver en un cambio de esquema tal como llegó: el campo se acepta y se ignora, y solo
el propio cambio la fija.

Una escritura de registro y un cambio de esquema o el archivado de la misma tabla se
turnan: la escritura espera a la que está en curso y se juzga luego según lo que esta
confirmó, así que un registro nunca cae en una tabla archivada un momento antes.

Archivar una columna, o la tabla entera, pregunta primero a cada comprobador de
dependencias registrado si algo que el llamante puede ver y también cambiar aún la usa.
Las vistas guardadas (ver [Vistas guardadas](#saved-views)) y los workflows que leen o
escriben la tabla registran los suyos en `app/services/virtual_tables/dependencies.py`,
y también los disparadores de tabla, que bloquean a quien archive: un disparador que
filtra por una columna que ya no existe volvería roto.

Un rechazo enumera cada
dependiente en `SCHEMA_DEPENDENCY` con su `kind`, `id` y `name`, y `name` es null para
un disparador de un workflow que el llamante no puede abrir. La consola los muestra en
el diálogo que preguntó, un workflow como enlace a él. Cualquier otro dependiente nunca
se nombra y nunca bloquea al llamante: su función se adapta al cambio por sí misma.

## Archivar y restaurar una tabla { #archiving-a-table }

Una tabla nunca se borra; se archiva. Una tabla archivada conserva sus registros,
columnas, vistas e historial, y toda lectura sigue respondiendo. Toda escritura se rechaza
con `TABLE_ARCHIVED`, la pida quien la pida: no se crea, cambia ni borra ningún registro,
y no cambian ni su nombre ni sus columnas. Su nombre queda libre para una tabla nueva, y
sigue contando para el [límite de tablas](#limits-and-retention) de la organización.

En la consola, un miembro que puede editar la tabla encuentra **Archive table** en el
menú **More actions** de su página. El diálogo explica qué hace archivar antes de que
cambie nada. Un workflow publicado que aún lee o escribe la tabla, y que el llamante
puede editar, rechaza el archivado con `SCHEMA_DEPENDENCY`, y el diálogo lo muestra como
enlace. Las vistas guardadas y los triggers solo bloquean el archivado de una columna.

La página de una tabla archivada indica cuándo se archivó. Para un miembro que puede
editar la tabla, el aviso incluye **Restore**, que la devuelve con su nombre; cualquier
otro lee sus registros y se le dice quién puede restaurarla. **Recientes** en la página de
inicio de Tablas muestra las tablas activas hasta que se elige **Archived included**
encima, y marca una archivada como **Archived**.

| Acción | Ruta | Se rechaza con |
|---|---|---|
| Archivar | `POST /tables/{id}/archive` | `SCHEMA_DEPENDENCY` (409) mientras algo use la tabla. Archivar dos veces no es un error. Con `?unchanged_since=`, `CONFLICT` (409) si después cambió un registro, una vista o el esquema, diciendo quién |
| Restaurar | `POST /tables/{id}/unarchive` | `BAD_REQUEST` (400) si la tabla no está archivada; `ALREADY_EXISTS` (409) si entretanto una tabla activa tomó su nombre |

Ambas necesitan el derecho a editar esa tabla, por rol o por un grant sobre ella, y
cualquier otro recibe un 404. `can_edit` es false en una tabla archivada, así que
`TableRead.can_restore` dice si este llamante puede restaurarla. Cada una se audita, como
`table.archived` y `table.unarchived`, y cuenta para el límite de escrituras de tablas.
Si entretanto el nombre se tomó, se cambia primero en la tabla activa, porque una
archivada no se puede renombrar.

## Registros y revisions { #records-and-revisions }

Cada registro tiene una `revision`, que empieza en 1 y sube con cada cambio.

| Operación | Ruta | Necesita `expected_revision` |
|---|---|---|
| Crear | `POST /tables/{id}/records` | No |
| Actualizar celdas indicadas | `PATCH /tables/{id}/records/{record_id}` | Sí |
| Borrar | `DELETE /tables/{id}/records/{record_id}?expected_revision=` | Sí |
| Upsert | `PUT /tables/{id}/records/by-external-id/{external_id}` | Solo si el registro existe |
| Leer, exists | `GET .../records/{record_id}`, `.../by-external-id/{external_id}`, `.../exists` | No |

Una actualización o un borrado que indica una revision antigua se rechaza con
`REVISION_CONFLICT` (409) y `details.current_revision`; no se sobrescribe nada. Lee el
registro de nuevo y reintenta. Un upsert que encuentra un registro existente y no recibe
`expected_revision` obtiene `REVISION_REQUIRED` (428), de nuevo con la revision que debe
enviar.

Un external id tiene de 1 a 255 caracteres y puede contener `/`, como en `2026/ORD-1`. No puede contener NUL ni un salto de línea. El servicio lo comprueba
igual que las rutas. Por HTTP la ruta lo rechaza primero, con `VALIDATION_ERROR`; un
llamante que usa el servicio directamente recibe `INVALID_RECORD`.

Los upserts concurrentes de un mismo external id crean un solo registro. El que pierde lo
encuentra y se le responde como a una actualización: necesita la revision o se le dice
cuál enviar.

Una actualización que dejaría cada celda como está no cambia nada. La revision se mantiene,
no se escribe fila de historial ni receipt, y se devuelve el registro actual. Una
`expected_revision` obsoleta sigue siendo un conflicto, porque se comprueba primero. Un
upsert que encuentra el registro sigue la misma regla.

Un borrado es un borrado definitivo. El historial del registro se conserva hasta que su retención lo elimina.

### Historial y restauración de una revisión { #record-history }

`GET .../records/{record_id}/revisions` lista los cambios de un registro, del más
reciente al más antiguo. Cada uno indica su revisión, si creó o actualizó el registro,
cuándo, y quién o qué lo hizo: una persona, un agente, una clave o un workflow. Una
actualización lista solo las celdas que cambió, antes y después. Las filas más
antiguas, de antes de que el historial guardara su origen, solo nombran al miembro en
cuyo nombre se hizo la escritura.

`POST .../revisions/{revision}/restore` con `expected_revision` devuelve las celdas a
como estaban en esa revisión. Es una actualización corriente en nombre de quien llama,
así que requiere permiso de edición y escribe una revisión nueva. Las columnas
calculadas y archivadas conservan sus valores actuales. Si la retención ya eliminó esa
revisión o algún cambio posterior, o si una columna que se volvería a escribir cambió de
tipo desde entonces, aunque la celda estuviera vacía, la restauración se rechaza con
`BAD_REQUEST`.

### Comentarios { #comments }

Quien puede ver una tabla puede leer y escribir comentarios sobre sus registros en
`.../records/{record_id}/comments`. Un comentario es Markdown de hasta 10.000
caracteres. Una respuesta indica el primer comentario de su hilo en `parent_id`; los
hilos tienen un solo nivel. Solo la persona que escribió un comentario puede cambiarlo.
Un comentario escrito por un agente o una clave conserva su texto. Puede borrarlo su
miembro o cualquiera que pueda editar la tabla. Borrar el primer comentario de un hilo
borra sus respuestas, y borrar el registro borra sus comentarios.

`mentions` nombra a miembros. Cada uno que puede abrir la tabla recibe una notificación
con un enlace al comentario. La respuesta lista a los demás en `unreached`. Un
comentario nunca concede acceso. Una notificación desaparece de la bandeja en cuanto su
destinatario pierde el acceso a la tabla. Un miembro puede escribir o cambiar como
mucho 20 comentarios por minuto, además del límite de escrituras en tablas, porque cada
uno puede notificar a todos los que nombra.

### Qué enlaza a un registro { #linked-from }

`GET .../records/{record_id}/linked-from` lista hasta 50 registros de otras tablas cuya
columna de enlace nombra este registro, cada uno con su tabla, columna y título, y los
proyectos que contienen la tabla del registro. Solo lista tablas que quien llama puede
ver y proyectos que puede abrir. `has_more` indica que la lista se detuvo en su límite.

## Editar registros en la consola { #editing-in-the-console }

El catálogo y las vistas Table, Kanban y List comparten un panel con búsqueda y vistas guardadas. **Add record** usa dos columnas en pantallas grandes y una en el teléfono; el texto largo y los vínculos conservan todo el ancho. El panel del registro usa el control de teclado y foco compartido de la consola. **Columns** pliega las opciones existentes bajo su número. Los errores al cargar registros ofrecen **Retry**.

Las tarjetas del catálogo dicen cuántos registros y columnas activas tiene cada tabla,
quién puede verla y cuándo cambió por última vez. En la página de una tabla, cada
cabecera muestra el tipo de su columna con un icono, los números van alineados a la
derecha y las fechas se leen como las escribe tu idioma. El panel de un registro lleva
como título su primera columna y dice cuándo se añadió y cuándo cambió por última vez.

Hacer clic en el nombre de una tabla, arriba en su página, la renombra, igual que
**Rename** en **More actions**: Enter o hacer clic fuera guarda, Escape deja el nombre
como estaba, y un nombre que ya tiene otra tabla activa se rechaza bajo el campo, con el
intento dentro. Solo ve ambas opciones quien permite el `can_manage` de la tabla; en un
tablero de tareas, un owner o admin, o quien lidera el ámbito del tablero.

Un miembro que puede editar la tabla añade, cambia y elimina registros desde su página.
**Add record** pide un valor por cada columna activa, con el tipo de la columna. Una
columna obligatoria sin valor predeterminado lleva la marca `*` y hay que rellenarla
antes de escribir el registro; cualquier otra columna vacía toma su valor
predeterminado. Al hacer clic en una celda se edita en su sitio: Enter o hacer clic
fuera la guarda, Escape la deja sin cambios, y un sí/no que no puede quedar vacío
cambia con un clic. Las flechas mueven entre celdas, y el botón de expandir al principio de
una fila, junto a su número, abre el registro entero.

La línea bajo la cuadrícula añade registros mientras escribes: lo que escribes va a la
primera columna de texto, y Enter crea el registro y deja la línea lista para el
siguiente. Una tabla con otra columna obligatoria abre en su lugar **Add record** con el
valor escrito ya puesto, así que no se escribe nada hasta que están todos los valores
obligatorios.

Cada edición es un `PATCH` contra la revisión que se ve en pantalla, así que una
edición que pierde frente a un cambio más reciente se rechaza en lugar de escribirse
encima. El registro se abre entonces con el valor rechazado junto a **Reload and
reapply**, y se vuelve a leer: el campo dice qué contiene ahora, quién cambió el
registro por última vez y cuándo, y el título del panel se actualiza. Marcar filas ofrece **Delete** para todas, cada una contra su propia
revisión: un registro que alguien cambió entretanto se conserva, y la consola dice
cuántos. El panel del registro elimina uno solo de la misma forma.

Un borrado espera unos
segundos con **Undo** en su aviso antes de enviarse; los registros salen de todas las
vistas a la vez, y Undo los devuelve intactos. Un miembro que solo
puede ver la tabla ve la misma cuadrícula en modo lectura, y hacer clic en una fila abre
el registro.

Para un miembro que puede editar la tabla, la cabecera de una columna abre un menú.
**Sort ascending** y **Sort descending** ordenan la cuadrícula por ella, y **Hide in this
view** la quita de la pantalla hasta que el botón de columnas ocultas la vuelve a mostrar;
**Save view** guarda ambas cosas. **Rename** y **Archive column** cambian la tabla para
todos, cada una como la misma nueva versión del esquema que escribiría el diálogo
Columns, y un archivado de algo que aún se usa se rechaza, con los workflows, vistas y
disparadores enumerados en el diálogo. El **+** tras la última columna añade una, opcional al principio.

**Change type** ofrece solo los tipos a los que se convierten los valores de la
columna, y muestra lo que hace el cambio antes de guardar nada: cuántos valores se
reescriben y se quedan igual, algunos ejemplos y cuántos no se convierten. Esos se
vacían solo cuando se marca la casilla que hay debajo, y una columna obligatoria que
los contiene mantiene su tipo hasta que se hace opcional. **Columns** muestra la misma
vista previa bajo cada columna cuyo tipo cambia.

En **Columns**, **Required** hace que una columna necesite un valor, y una columna
archivada pasa a **Archived columns**, donde **Restore** la devuelve con sus valores.

Leer la comparación conserva las ediciones sin guardar de otros campos y su revisión original. Un conflicto posterior obtiene otra comparación; la respuesta de un registro cerrado no cierra otro. Los valores largos muestran una vista previa abreviada.

### Un registro como página { #record-page }

**Open as page**, arriba en el panel del registro, abre el registro en
`/tables/{table_id}/records/{record_id}`, una página con dirección propia para guardar
en marcadores o enviar. Se lee como un documento: el nombre del registro es su título
(en un registro numerado, su primer texto, con la clave en la ruta de navegación), sus
campos son una franja de propiedades que muestran un campo solo al señalarlo, y
una columna de texto enriquecido va al final como documento del registro. Cada campo se guarda por separado contra la revisión
del registro, como en el panel, así que un cambio que otra persona hizo entretanto se
muestra junto a tu edición en lugar de sobrescribirse. **Open as row** vuelve a la
tabla con el panel abierto. En un tablero de tareas que puedas editar, **Mark done**
termina la tarea desde su página.

Bajo el documento, **Comments** reúne la conversación sobre el registro:
**Reply** mantiene unido un hilo, y escribir `@` en el cuadro de comentario, arriba del
hilo, nombra a un miembro desde el mismo menú que el del chat, que recibe aviso si puede
abrir la tabla. Una notificación enlaza a su comentario, al que la página
se desplaza y que marca.

**Activity** lista cada cambio con quién o qué lo hizo y las
celdas que cambió, los valores de una selección en los colores de sus opciones, y **Restore** devuelve una revisión anterior tras preguntar, salvo
que una columna que devolvería haya cambiado de tipo desde entonces: los valores de antes
del cambio están en el tipo antiguo.
**Linked from** lista los registros de otras tablas que enlazan aquí y los proyectos
que contienen la tabla, y no aparece cuando no hay ninguno.

El menú de `@` también ofrece **Agents**: un comentario que nombra a un agente con `@` le
pregunta. El agente se ejecuta en tu nombre, con tu presupuesto y tu acceso, y lee el
registro y el hilo hasta ese momento como datos. Mientras se ejecuta, la página muestra que
está respondiendo; si la ejecución falla, dice por qué. Su respuesta no se publica sola:
solo tú la ves, en el hilo, hasta que eliges **Post answer**, que la publica allí como el
agente, o **Discard**.

El agente leyó lo que escribió cualquiera que puede comentar y actuó
con tu autoridad, así que lees su respuesta antes que el hilo. Por la misma razón, cada
cambio que haría con las herramientas propias de la plataforma o con cualquier servidor MCP
vinculado, un comentario incluido, espera tu aprobación, y no puede leer tu agenda, tus
cuentas de chat, las aprobaciones que te esperan ni los archivos de un proyecto. Los agentes
en los que delega quedan sujetos a lo mismo.

Por la API es el campo `ask_agent_id` de un comentario nuevo, y `asked` es la solicitud de
ejecución que consultar. `GET .../comments/answers` lista las respuestas que te esperan,
`POST .../comments/answers/{request_id}` publica una como el agente y `DELETE` en la misma
ruta la descarta. Cada respuesta se decide una vez. Una clave de API solo llega a estas tres
si se emitió para `agents:run`, igual que para leer una solicitud de ejecución, y una
respuesta espera a la credencial que la pidió: la pedida en la consola no aparece para tus
claves, ni la pedida con una clave para la consola ni para otra clave.

### Bloques vivos en un documento { #document-blocks }

Escribir `/` al principio de una línea de un documento ofrece, junto a títulos, listas y
lo demás, tres bloques vivos. **Linked view of a table** muestra las filas de otra
tabla como tabla, lista, tablero o calendario, opcionalmente a través de una de sus
vistas guardadas y solo para los registros cuya columna de enlace apunta a este
registro. **Chart from a table** cuenta los registros de esa tabla, o suma una de sus
columnas numéricas, por cada valor de otra columna. **Mention a record** pone en la
frase un enlace a la página de un registro.

````text
```table-view
table: <table id>
view: <saved view id>
layout: board
links-here: <link column id>
limit: 10
```
````

El documento sigue siendo Markdown. Una vista o un gráfico es un bloque de código en el
lenguaje `table-view` o `table-chart`, un `key: value` por línea, así que un agente o
la API también pueden escribirlo. Un gráfico admite `table`, `group`, una columna
numérica opcional `value` (sin ella cuenta registros), `type` (`bar`, `line` o `pie`)
y `title`.

Cada bloque se lee con el acceso de quien lee y se actualiza mientras la página sigue
abierta. Quien no puede abrir su tabla ve que ahí hay una tabla, pero no su nombre ni
sus filas. Un bloque que la consola no conoce, o uno con una clave que no conoce, se
muestra como el código con el que se escribió. Un gráfico lee como mucho 500 registros
y dibuja doce grupos, sumando el resto en uno.

### Pedir a un agente que escriba { #agent-drafts }

**Ask an agent to write here**, en el mismo menú `/`, pide a uno de los agentes publicados
que puedes ejecutar que escriba en el documento. Dices lo que quieres; el agente lee el
registro - su título, sus propiedades, su documento y los registros a los que enlaza -
como datos, no como instrucciones, y se ejecuta en tu nombre, con tu presupuesto y tu
acceso, como cualquier ejecución que inicies. Su respuesta aparece junto al documento
como una sugerencia. **Insert** la coloca donde escribiste `/` y guarda el documento en tu
nombre, y la actividad del registro indica qué agente la redactó. **Discard** deja el
documento como estaba. No se escribe nada mientras no elijas. Como el registro lo escribe
cualquiera que pueda editar la tabla, la ejecución cita a otros: no alcanza tus propias
lecturas ni tus cuentas personales, y toda escritura en la plataforma espera tu aprobación.

Por la API, `POST /api/v1/tables/{table_id}/records/{record_id}/drafts` con un
`agent_id` y una `instruction` pone la ejecución en cola y responde `202` con la solicitud
que hay que consultar. Necesita acceso de edición a la tabla y derecho a ejecutar el
agente. Aceptar la respuesta es una actualización normal del registro que lleva el id de
la ejecución en `drafted_by_run_id`; solo quien lo pidió puede nombrar su propia ejecución.

### Columnas que rellena un agente { #agent-columns }

**Fill with an agent**, en el menú de la cabecera de una columna, encarga a uno de los
agentes publicados que puedes ejecutar que escriba las celdas de esa columna. Le das una
instrucción y las columnas que lee, hasta 20; el agente recibe esos valores como datos,
nunca como instrucciones, y responde una celda cada vez con un valor del tipo de la
columna, lo seguro que está y las páginas web que usó. Un agente rellena texto, texto
largo, números, enteros, valoraciones, una opción única, fechas y enlaces. Una opción única
necesita antes sus opciones: el agente elige una de ellas.

Cada celda se ejecuta como la persona que la quiso: quien pulsó **Start** o cuyo cambio
puso el registro en la cola, con su presupuesto y su acceso, como cualquier ejecución que
inicie. Nunca se ejecuta como el miembro que configuró la columna, así que editar una celda
que lee el relleno no gasta su presupuesto ni alcanza lo que él puede alcanzar. Cada
respuesta es una ejecución con la superficie `table`, así que aparece en **Runs** y en los
informes de coste como cualquier otra.

El cambio de alguien que no puede ejecutar el agente, o de un agente, una rutina o una
ejecución por API, no pone nada en la cola: el registro espera a que alguien que pueda
pulse **Start**. Si la persona para la que se puso una celda en la cola se va, pierde la
tabla o ya no puede ejecutar el agente, esa celda se omite y las demás siguen.

El diálogo estima un relleno antes de empezar: cuántas celdas y cuánto costarían, según lo
que ha costado esta columna hasta ahora o, si nunca se ha rellenado, según las ejecuciones
recientes del agente sin el
[trabajo de la plataforma](governance.md#what-the-dashboards-aggregates-show). **Start** rellena las celdas vacías; **Fill every cell again**
también sobrescribe las que editaron personas. El relleno también puede ejecutarse
solo cuando se añade un registro, cuando cambia una columna que lee, o en ambos casos. Una
franja sobre la tabla muestra su progreso, lo que ha costado y **Stop**. El cursor del agente, con su cara y su nombre, está en la celda que
rellena; la API indica ese registro como `asking_record_id`.

Un relleno recorre
sus celdas en lotes de veinte como máximo, y empieza celdas durante no más de la mitad del
límite de tiempo del worker; si todos los intentos de un lote fallan, el relleno se detiene
como fallido, conserva las celdas que escribió y el resto espera al siguiente **Start**.
Los rellenos de una organización avanzan de lote en lote entre todos, así que los de muchas
tablas esperan su turno en lugar de ocupar todos los workers compartidos.

Cada celda rellenada lleva una marca: rellenada, **Needs review** cuando el agente no
estaba seguro y la columna pide revisión, o fallida. Al abrirla se ven la nota del agente,
sus fuentes y un enlace a la ejecución. La edición de una persona siempre gana: borra la
marca, y solo un nuevo relleno la sobrescribe.

Cuando un relleno termina con celdas por revisar o que el agente no pudo rellenar, el
miembro cuyo cambio o **Start** lo inició recibe una notificación **Cells to review** al
día por columna. Un relleno que se detiene antes, por el límite diario, un presupuesto
agotado, un lote fallido o **Stop**, avisa igual; las celdas a las que no llegó no cuentan.
Una celda suelta no envía ninguna notificación propia, ni cuando se rellena ni cuando falla.

La notificación abre la revisión de la columna, que también abre **Review** en la franja:
cada respuesta insegura con su nota y sus fuentes, y luego cada celda que el agente no
pudo rellenar. **Keep** acepta una respuesta tal cual y solo cambia su marca;
**Open to correct** abre el registro; **Fill the empty cells again** inicia
un relleno de las fallidas. Un relleno que termina con celdas fallidas conserva su
franja, con lo que costó, durante un día.

Una respuesta no se escribe cuando lo que el agente leyó cambió mientras respondía: una celda de la que se dedujo, un valor que un `lookup` o un `rollup` tomó de un registro enlazado, la definición de una fórmula o el nombre de una columna u opción de selección leída. Se vuelve a preguntar por el registro con lo que contiene ahora. Cambiar el relleno de la columna detiene el relleno en curso, de modo que nada se escribe con la instrucción anterior.

Un relleno escribe como mucho 500 celdas, y los rellenos de una tabla iniciados en las
últimas 24 horas, 2.000 entre todos; el resto espera a un relleno posterior. Cada relleno comprueba ese
recuento antes de pedir una celda, así que los rellenos de una tabla que corren a la vez
pueden terminar cada uno la celda que ya empezaron por encima del límite. Cuando se agota el presupuesto, el relleno
se detiene y sus celdas siguen en cola para el siguiente.

Un agente que necesita que una
persona apruebe una llamada a una herramienta no puede rellenar una celda: sus celdas
fallan. Las demás herramientas del agente, la búsqueda web entre ellas, son las que le da
su propia especificación, pero un relleno se ejecuta como una ejecución que cita a otras
personas, ya que quien puede editar la tabla escribe sus filas y lee sus celdas: no se le
ofrecen las lecturas propias de la persona, como su agenda y sus aprobaciones pendientes, y
una escritura en la plataforma la espera a ella, así que la celda falla.

Por la API, `POST /api/v1/tables/{table_id}/columns/{column_id}/fill` con
`dry_run: true` devuelve la estimación; sin él, además inicia el relleno.
`POST .../fill/stop` lo detiene y `GET .../fill` lee el último. `GET .../fill/review`
pagina los registros cuya celda espera a una persona, y `POST
.../fill/review/{record_id}/accept` mantiene una respuesta insegura, dada la `revision` del
registro con la que se leyó y el `run_id` de la respuesta en `cell_meta`: si un relleno respondió de nuevo desde entonces, incluso con el mismo valor, responde 409. El campo `fill` de una
columna en el esquema guarda sus ajustes, y `cell_meta` en un registro indica qué celdas
rellenó un agente.

### Importar y exportar { #import-and-export }

En la importación CSV, asigna cada columna de tabla, incluida **External id**, una sola vez. Los destinos duplicados se marcan y bloquean la importación hasta que elijas otro destino u omitas una columna del archivo.

Las exportaciones leen como máximo 4 MiB de JSON descomprimido por página (o un
registro), con hasta 500 registros por página. Una organización puede transmitir
una exportación a la vez e iniciar diez por minuto. Las solicitudes adicionales
reciben `429` con `Retry-After`; vuelve a intentarlo después. El límite de inicios
se mantiene por proceso sin Redis; la base de datos sigue imponiendo una
exportación simultánea por organización.
Un cursor del servidor mantiene estable la instantánea de registros y precarga
como máximo cuatro registros. Se cierra al terminar o cancelar; las páginas
posteriores no vuelven a recorrer registros anteriores.

**Export**, bajo **…** junto a **Share**, guarda lo que muestra la página como un archivo CSV: los registros que
coinciden con los filtros y la búsqueda, en el orden de la cuadrícula, con sus columnas
visibles. `POST /tables/{id}/records/export` hace lo mismo para quien llama, con los
mismos filtros, búsqueda, orden y una lista de `columns`. Una opción se escribe como su
etiqueta, varias como `a; b`, y una celda de texto que una hoja de cálculo leería como
fórmula empieza por `'`. Más de 100.000 registros coincidentes se rechazan con
`EXPORT_TOO_LARGE` (413).

**Import**, en el mismo menú, lee un archivo CSV separado por comas o punto y coma cuya primera fila nombra
sus columnas. Cada columna del archivo se asocia a la columna de la tabla con el mismo
nombre, o a **External id**, y puede dirigirse a otra u omitirse. Un valor que no se lee
en el tipo de su columna hace fallar su fila antes de enviar nada. El resto va de 200 en
200 a `POST /tables/{id}/records/batch`, que escribe cada registro por separado y
enumera los rechazados con sus códigos, y la consola enumera cada fila fallida con su
línea. Cada registro añadido inicia los disparadores de la tabla, como cualquier otro.

Con **External id** asignado, **Update records already here** vuelve a importar un
archivo para poner la tabla al día: una fila cuyo id externo ya tiene la tabla cambia
las celdas que nombra de ese registro, en lugar de rechazarse como ocupada
(`update_existing` en el lote), y la importación cuenta lo que añadió y lo que
actualizó.

Un registro que alguien cambió después de empezar la importación se deja como estaba y
se lista como `REVISION_CONFLICT`: el primer lote responde `as_of`, el momento en que
empezó según el reloj del servidor, y los demás lo devuelven. Una fila que repite un id
externo que el archivo ya nombró se lista en lugar de enviarse, y el lote rechaza con
`INVALID_RECORD` una fila que repite un id que ya contiene.

#### Un archivo grande { #import-a-large-file }

Un archivo de más de 10 MB no se lee en el navegador más allá de sus primeras filas. La
importación muestra su tamaño y cuántos registros más admite la tabla
(`TABLES_MAX_RECORDS_PER_TABLE`), lo envía al servidor en partes de 8 MB y un worker lo
importa allí lote a lote, con las mismas reglas de arriba: cada fila se comprueba con su
columna, un id externo se empareja o se rechaza, y cada registro es una escritura propia
del miembro, que inicia los triggers de la tabla.

Las filas que superan el límite de la
tabla no se importan; la importación se detiene ahí y lo indica. Una parte que falla se
envía de nuevo, hasta cuatro veces, y elegir otra vez el mismo archivo en el mismo
navegador retoma un envío que quedó a medias. Un archivo que el navegador no puede
reconocer como el mismo, como una copia editada con el mismo nombre y tamaño, detiene el
envío anterior y empieza de nuevo. El envío necesita la pestaña abierta; la importación posterior, no.

La tabla muestra la importación sobre sus registros mientras se envía o se ejecuta, con
**Detener**, y durante un día tras terminar lo que añadió, actualizó y rechazó, con las
primeras 100 filas rechazadas y sus números de línea. Una tabla ejecuta una importación
a la vez. Un envío que queda a medias un día se cancela, y las partes de una importación
terminada se borran. Una importación se detiene sola cuando el miembro que la inició ya
no puede editar la tabla, la tabla se archiva o una fila no se puede leer como CSV.

`POST /tables/{id}/imports` inicia una con el nombre del archivo, su tamaño, el
delimitador (`,`, `;` o un tabulador) y el destino de cada columna del archivo (un id de
columna, `external_id` o `null`); se rechaza para la clave de un agente y por encima de
`TABLES_MAX_IMPORT_BYTES` (100 MiB), y con `QUOTA_EXCEEDED` cuando las importaciones de la
organización guardarían a la vez más archivos que `TABLES_MAX_STAGED_IMPORT_BYTES_PER_ORGANIZATION` (10 GiB). Cada parte son los bytes en bruto de
`PUT /tables/{id}/imports/{import_id}/parts/{index}`, en orden, del miembro y la clave
que iniciaron la importación (o sin clave, si se inició así);
`GET /tables/{id}/imports` y `GET /tables/{id}/imports/{import_id}` leen el progreso, y
`POST /tables/{id}/imports/{import_id}/stop` la detiene.

`time_zone` al iniciarla nombra la zona IANA en la que se lee una marca de tiempo sin
desfase; si se omite, es UTC. La consola envía la del navegador, así que un archivo
importado en segundo plano lee sus horas como una importación en el navegador; una fecha
sola es medianoche UTC en ambos.

**New table** empieza con una columna **Name**. Indica el nombre, elige quién puede verla y añade las columnas; la descripción está en **More options**. Una tabla empieza como **Only me**; **Everyone** la abre a la organización y **Some people** la comparte con los grupos y miembros que elijas, cada uno con `read`, en la misma solicitud (`group_ids` y `user_ids` en `POST /tables`). En su lugar puede empezar desde un
archivo: **Start from a CSV file** convierte la cabecera en columnas y da a cada una el tipo más estrecho
en que se leen todos sus valores - entero, número, sí/no, fecha, fecha y hora ISO, una dirección de correo o un enlace -
y si no, texto, o texto largo cuando un valor tiene un salto de línea o pasa de 1.000
caracteres. El nombre sale del archivo, y ambos se pueden cambiar antes de crear, lo
que cuesta menos que un cambio de tipo después. Cuando la tabla existe, la importación se abre
con cada columna ya asignada, y después se abre la tabla.

## Reintentos seguros { #safe-retries }

Toda escritura de registros acepta una cabecera `Idempotency-Key` (como máximo 128
caracteres). Un reintento con la misma clave y el mismo cuerpo devuelve la primera
respuesta, con `Idempotent-Replayed: true`, y no escribe nada, aunque el registro haya
cambiado entretanto. La misma clave con un cuerpo distinto se rechaza con
`IDEMPOTENCY_KEY_REUSED`.

La cabecera marca un create, update, upsert o lote repetido. Un borrado repetido responde 204
como la primera vez y no se marca.

Una clave pertenece al llamante y al tipo de escritura, así que dos llamantes pueden usar
la misma cadena y un mismo llamante puede usarla para un create y un upsert. Solo se
guardan los éxitos: una escritura rechazada no deja recibo, de modo que la corriges y
reintentas con la misma clave.

Una repetición solo se responde a un llamante que aún pueda editar la tabla. Una vez
revocado el acceso, el mismo reintento es un 404.

Un receipt dura 24 horas. Después la clave se olvida, y la misma clave con el mismo cuerpo
es una escritura nueva: se ejecuta de nuevo en vez de devolver la primera respuesta.
Reintenta dentro de la ventana y trata una pausa más larga como una solicitud nueva. La duración se aplica al usar la
clave, así que se cumple a la hora exacta; el barrido diario solo recupera el espacio de los
receipts que nadie reintentó.

Al eliminar un grupo, proyecto o cuenta se purgan los receipts asociados a la tabla
de su tablero de tareas, incluidos los resultados de lotes. Durante la actualización
se borran los resultados de lotes antiguos sin id de tabla, porque no se puede recuperar
su tabla asociada. Sus claves se conservan hasta caducar: un reintento con la misma
solicitud devuelve `IDEMPOTENCY_RESULT_PURGED` (409) y no escribe nada. Comprueba la tabla
antes de iniciar una escritura nueva. Los demás tipos de receipts no cambian.

## Listar y filtrar { #listing-and-filtering }

`GET /tables/{id}/records` recorre una tabla por páginas; `POST /tables/{id}/records/query`
añade filtros tipados, que deben cumplirse todos. Ambos están acotados: `limit` va de 1 a
100, `skip` es como máximo 10.000 y una consulta tiene como máximo 20 filtros.

`search` es el texto que un registro debe contener, sin distinguir mayúsculas, en
cualquier columna activa de texto o texto largo o en la etiqueta de una opción de
selección que guarda. Se combina con los filtros, y una búsqueda en blanco no busca
nada. Una vista guardada la conserva junto a sus filtros. En la consola la envía el
cuadro de búsqueda, y **Filter** escribe las condiciones: una columna, un operador que
su tipo admite y un valor. Cada condición completa acota los registros al momento, y
**Save view** guarda las condiciones, la búsqueda y el orden en la vista en pantalla.

El orden es total. Al orden pedido (`created_at`, `updated_at` o una columna ordenable) le
sigue el id del registro, de modo que una página nunca repite ni se salta un registro en
una tabla sin cambios. Los registros sin valor en la columna ordenada van al final en
ambas direcciones. Una columna `multi_select` no se puede ordenar. `updated_at` se fija al crear un registro y
avanza con cada edición, así que los registros que nadie ha editado se ordenan por su
momento de creación.

Un listado no tiene `total`, porque contar una tabla filtrada no es barato: `has_more`
indica si sigue otra página. `POST /tables/{id}/records/count` responde a esa pregunta
por separado, para los filtros y la búsqueda de una consulta, y cuenta como mucho hasta
100.000; `capped` indica que coinciden más. La consola muestra ese número junto a las
pestañas de vistas, y su cuadrícula carga cien registros cada vez al desplazarse y dibuja
solo las filas visibles. Más allá de los 10.000 registros que una consulta puede saltar,
pide un filtro o una búsqueda.

## Vistas guardadas { #saved-views }

**Sort**, junto a **Filter**, elige una columna y el orden ascendente o descendente para la tabla, la lista o las tarjetas dentro de cada carril Kanban. También ofrece columnas ordenables ocultas y fechas del sistema. El botón muestra la columna y la dirección activas. El servidor ordena antes de paginar, incluidos los registros aún no cargados. **Save view** conserva el orden con los filtros y la presentación; **Save as a new view** en el menú **⋯** junto al selector de vistas crea otra vista. **Default order: oldest first** restaura el orden por fecha de creación.

**View settings** controla el orden y la visibilidad de columnas, incluidos los campos del sistema. Arrastra una columna o usa las flechas; en Table, arrastra el encabezado de una columna sobre otro o elige **Move left** o **Move right** en su menú; ocultar un campo del sistema conserva su valor automático. **Wrap text** muestra el texto completo con saltos de línea; desactívalo para filas compactas. Elige fechas automáticas, ISO, día primero, mes primero o largas, y hora automática, de 24 horas, de 12 horas u oculta. Las fechas conservan su día; las marcas de tiempo usan la zona del lector. **Save view** guarda los ajustes; **Save as a new view** en el menú **⋯** junto al selector de vistas crea otra vista. El formato no cambia valores ni filtros.

Un tablero kanban sin agrupación guardada utiliza automáticamente la única columna activa de selección única. Si hay varias, elige cuál forma los carriles. Guardar una vista conserva la agrupación. Las filas de lista nombran los campos secundarios y muestran **Unnamed record** si el título está vacío. **Triggers** ofrece **Open workflows** cuando ningún workflow se inicia aún desde la tabla.

### Vistas de calendario { #calendar-views }

**Calendar** coloca los registros en un mes, una semana o un día según una columna
de fecha o de fecha y hora. La primera vez pregunta qué columna de fecha sitúa cada
registro y guarda una vista privada con su nombre. Una segunda columna del mismo tipo
puede marcar dónde termina un registro, que entonces abarca varios días; otra columna
puede darle título, y una columna de selección única puede colorearlo según su
opción: un calendario nuevo toma la primera de la tabla, y una opción sin color propio
recibe uno según su lugar en la columna. **Today** y las flechas recorren el
calendario, y cambiar ahí entre mes, semana y día no guarda nada. En el mes, un
registro que abarca varios días es una barra a través de ellos, una semana apila tres
barras y **N more** en un día abre el resto. Un día solo muestra sus registros como filas con su hora
y avisa cuando no hay nada.

Un valor `date` nombra un día y se muestra en ese día esté donde esté quien mira. Un
valor `datetime` es un instante y cae en el día propio de quien mira, con su hora. Los
registros sin fecha de inicio no se dibujan; una línea sobre el calendario los
cuenta.

Arrastrar un registro a otro día escribe el nuevo inicio, y el final desplazado el
mismo número de días, mediante la actualización normal del registro con la revisión
que leyó el calendario. Un registro que otra persona cambió entretanto se rechaza; el
calendario muestra entonces el valor guardado ahora y ofrece **Move it again** o
**Keep their change**. Hacer clic en un registro lo abre; **+** en un día añade un
registro que empieza ese día (a las 09:00 en una columna de fecha y hora). Quien no
puede editar la tabla ve el calendario, pero no puede arrastrar ni añadir.

**View settings** elige las columnas de inicio, fin, título y color, el modo en que
se abre el calendario y qué más dibujar bajo los registros, en solo lectura: la vista
de calendario de otra tabla, **My tasks** (tareas abiertas con vencimiento en el
rango en los tableros propios de quien mira y tareas asignadas a esa persona en
tableros compartidos) y **Agent runs** (próximas ejecuciones programadas de rutinas
que quien mira puede ver y el trabajo que un agente tiene programado en una tarea
visible). Cada capa se puede ocultar desde la barra del calendario. Una capa cuyo
calendario quien mira no puede leer permanece en la vista como **Not available** y no
dibuja nada. Hacer clic en una ejecución de agente muestra el agente, cuándo se
ejecuta y cuánto tardaron más o menos las últimas; **Run now** aparece para quien
gestiona la rutina, **Move** para el trabajo de una tarea que quien mira puede editar,
y **Open the task** abre el registro de la tarea.

`GET /tables/{id}/views/{view_id}/calendar?from=&to=` lee una vista de calendario en
un rango de 62 días como máximo. `from` y `to` son instantes con zona horaria; el
rango es semiabierto, y una columna `date` coincide con cada día que el rango toca.
La respuesta contiene hasta 500 registros con `capped` cuando coinciden más, el
recuento `undated` y cada capa con `available`, `capped` y sus elementos (300 como
máximo por capa). Una vista de otro tipo, un rango sin zona horaria, invertido o más
largo se rechaza con `INVALID_QUERY` (422) indicando el campo.

### Vistas de cronología { #timeline-views }

**Timeline** dibuja cada registro como una barra desde una columna de inicio hasta
una columna de fin del mismo tipo, por semanas, meses o trimestres. La primera vez
pide las dos columnas y guarda una vista privada con el nombre del inicio. Un registro
con fin y sin inicio es un rombo; si hay una columna sí/no **Release line** marcada,
el rombo traza una línea discontinua a lo ancho de la vista. Un registro sin fin no
tiene barra: aparece bajo las filas con una indicación para poner su fin. Una línea
marca hoy, y **Today** la vuelve a mostrar.

Las filas se pueden agrupar por una columna de selección única o de enlace; un grupo
se pliega y muestra su recuento. Cada fila muestra su título y, si se eligen, su
responsable y su estado. Una columna de progreso (un número de 0 a 100 o un rollup)
oscurece esa parte de la barra y muestra el porcentaje al lado.

Una barra toma el color de su opción de estado, el mismo que su chip, y es neutra sin
estado. Un título
demasiado largo para su barra se escribe después de ella. La cabecera nombra las
semanas, los meses o los trimestres y, debajo, los días (con los fines de semana
sombreados), las semanas o los meses.

Arrastrar una barra mueve las dos fechas por días enteros, arrastrar un borde mueve
esa fecha, y una barra con el foco se mueve con las flechas una unidad de la escala
(un día, una semana o 30 días), con Mayús su fin. Cada soltar es la actualización
normal del registro con la revisión que leyó la cronología, así que un cambio hecho
por otra persona entretanto muestra el mismo aviso de conflicto que el calendario. Un
fin nunca pasa por delante de su inicio. Quien no puede editar la tabla ve la
cronología, pero no puede mover nada.

**Blocked by** es una columna de enlace a la misma tabla. Una flecha va del fin de
cada bloqueador al registro que bloquea; un registro que empieza antes de que termine
un bloqueador queda marcado. Mover una barra nunca mueve otra.

`GET /tables/{id}/views/{view_id}/timeline?from=&to=` lee una vista de cronología en
un rango de 400 días como máximo: las barras cuyo tramo toca el rango y los rombos
cuyo fin cae en él, hasta 500 en total con `capped` cuando coinciden más, cada uno con
su registro leído a través de sus enlaces. Los registros sin fin vuelven aparte en
`unscheduled`, hasta 100, con `unscheduled_total` contándolos todos.

Una **vista** es un filtro, orden y agrupación guardados sobre los registros de una
tabla - lo que guardan las pantallas de tabla/kanban/lista/calendario/cronología de la consola para que
nadie tenga que rehacer el mismo tablero en cada visita. Es un subrecurso de la
tabla, no un recurso compartible propio: una vista no tiene propietario ni grants
de su propio tipo, y `shared` significa solo "visible para cualquiera que ya tenga
`tables:view` sobre la tabla superior" - nunca amplía el acceso más allá de lo que
permite la propia tabla.

En la consola, la pantalla sin vista elegida se llama **All records**, y **+** a su
lado guarda lo que muestra como una vista nueva. Un tablero kanban usa automáticamente la única columna activa de selección única;
si hay varias, pregunta cuál forma sus carriles. Guardar una vista conserva la agrupación. Una tarjeta muestra bajo su título hasta cuatro
columnas de la pantalla, sin las vacías. Una tabla sin columna de selección única ofrece en su
lugar **Add a column**.

El propietario de una vista la cambia entre **Private** y **Shared** con el botón
junto a **Rename**. Quien gestiona la vista de otro miembro, como un administrador, no
recibe ese interruptor: compartir los filtros de una persona es decisión suya.

En el teléfono, el menú **Views** de una vista guardada permite guardar otra vista, cambiar el nombre, compartir y eliminar, con los mismos permisos que los controles de escritorio.

`GET/POST /tables/{id}/views` y `GET/PATCH/DELETE /tables/{id}/views/{view_id}` las
listan, crean, leen, actualizan y borran. La lista se pagina con `skip` y `limit`
(como máximo 100): primero las vistas propias del llamante, luego las compartidas,
cada grupo por nombre; `total` las cuenta todas. `config` es `{filters, search, sort,
visible_columns, group_by, display, calendar, timeline, kanban}` - una `RecordQuery` más los campos que solo
necesita la presentación de la consola: `visible_columns` (`null` significa cada
columna viva) y `group_by` (una columna `single_select` viva, para los carriles de
un tablero kanban).

`kanban` es opcional en una vista kanban: `swimlane_by` (una columna
`single_select`, `user` o `agent` viva distinta de `group_by`) divide el tablero en
filas, `column_limits` asigna al id de opción de una columna el máximo de tarjetas
que debería tener, de 1 a 999, y `card_sum_field` (una columna `number`, `integer` o
`rating` viva) se suma por columna y fila. Una columna que no encaja se rechaza al
guardar la vista; una archivada o con otro tipo desde entonces, o un límite de una
columna que ya no existe, se descarta al leer la vista.

`kanban.sprint` hace que un tablero funcione por sprints: `link_field` (una columna
`link` viva de esta tabla, hacia la tabla de sprints), `start_field` y `end_field`
(columnas `date` vivas de esa tabla, comprobadas contra ella como el llamante al
guardar la vista), `done_lanes` (de una a veinte opciones de `group_by` cuyos
registros cuentan como hechos) y un `assignee_field` opcional (una columna `user`
viva). Sus puntos son `card_sum_field`; sin él, cada registro cuenta como uno. Al
leer la vista, el bloque se descarta cuando desaparece su columna de enlace o toda
columna de hecho.

`GET /tables/{id}/views/{view_id}/sprint?on=&time_zone=` lee el sprint en curso el
día `on`, el último iniciado si varios se solapan, con el día del sprint, los puntos
hechos y totales, la parte de cada persona, los registros sin hacer con sus
revisiones y un burndown con un punto por día hasta `on`, terminando cada día a
medianoche en `time_zone`. El burndown sale del historial de estados de los
registros, con los registros y puntos del sprint tal como están ahora. `sprint` es
`null` si no hay ninguno; `next_sprint` es el primero que empieza después. Lee hasta
500 registros.

`POST /tables/{id}/views/{view_id}/sprint/complete` con `sprint_id`, `move_to` (un
sprint, o `null` para el backlog) y `records` (cada `record_id` y su
`expected_revision`) requiere `tables:edit`. Escribe cada registro por separado: uno
cambiado entretanto se queda, vuelve en `failed` con `revision_conflict` (o
`not_in_sprint`, `not_found` o `refused`), y los demás se mueven igualmente.

`calendar` es obligatorio en una vista de calendario: `date_field` (una columna `date` o `datetime` viva), `end_field` opcional del mismo
tipo, `title_field` y `color_by` (una columna `single_select`), `mode` (`month`,
`week` o `day`) y hasta ocho `layers` (`{"kind": "view", "view_id": ...}`,
`{"kind": "my_tasks"}`, `{"kind": "agent_runs"}`).

`timeline` es obligatorio en una vista de cronología: `start_field` (una columna
`date` o `datetime` viva) y `end_field` del mismo tipo; opcionales `title_field`,
`group_by` (una columna `single_select` o `link`), `status_field` (una columna
`single_select`), `owner_field` (una columna de persona o agente), `progress_field`
(una columna `number`, `integer` o `rollup`), `dependency_field` (una columna `link` a
la misma tabla), `line_field` (una columna `boolean`); y `scale` (`week`, `month` o
`quarter`).

El objeto `display` conserva `column_order`, `hidden_system_columns`, `wrap_text`, `date_format` y `time_format`. Las vistas antiguas mantienen filas compactas y formatos del idioma. Un `visible_columns: []` explícito oculta todas las columnas personalizadas.

| Campo | Significado |
|---|---|
| `kind` | `table`, `kanban`, `list`, `calendar` o `timeline` - una vista se guarda *para* un tipo |
| `visibility` | `private` (solo su propietario) o `shared` (cualquiera que vea la tabla) |
| `can_manage` | Si este llamante puede renombrarla o reconfigurarla; solo su propietario la comparte |
| `can_delete` | Si este llamante puede borrarla |

Listar, leer y borrar se resuelven contra la tabla (`tables:view`); crear o cambiar
una vista necesita `tables:edit` sobre la tabla, así que un propietario al que se le
retiró el permiso de edición aún puede borrar sus vistas, pero ya no reformarlas ni
compartirlas.

Cambiar o borrar una vista es más estrecho:
solo su propietario, o un llamante cuyo [scope](permissions.md) de `tables:edit`
sea `ALL` - no "cualquiera que pueda editar la tabla" - de modo que un editor
compartido no pueda redirigir en silencio el filtro guardado de otro miembro. Se
rechaza igual que cualquier otra escritura sobre un recurso individual aquí:
`NOT_FOUND` (404), nunca un 403 que revelaría la existencia de una vista a un
llamante al que se le niega. `can_manage` y `can_delete` dicen cuál de las dos cosas
puede hacer este llamante.

La vista privada de otro miembro es más estrecha todavía: incluso un llamante con
scope `ALL` solo puede borrarla, nunca cambiarla ni leerla, así que un `PATCH`
responde `NOT_FOUND` como lo haría con una vista que no existe. Y solo el
propietario de una vista cambia su `visibility`: a cualquier otro que envíe un
valor distinto se le rechaza con `AUTHORIZATION_ERROR` (403), porque esa vista ya
la tiene delante.

Archivar una columna se rechaza con `SCHEMA_DEPENDENCY`, nombrando la vista, cuando
una vista que el llamante puede ver y también cambiar aún la usa para filtrar,
ordenar o agrupar: una de las suyas o - para un llamante cuyo scope de `tables:edit`
sea `ALL` - una compartida. Ninguna otra vista bloquea el archivado ni se nombra,
porque el llamante no podría quitarla de en medio; eso incluye toda vista privada de
otro miembro, que no se revela ni siquiera a un llamante con scope `ALL`. Mostrar
una columna en `visible_columns` tampoco bloquea.

Lo que una vista aún nombra de una columna que ya no está viva se omite al leer la
vista: un filtro sobre ella desaparece, un orden por ella vuelve a `created_at`, una
agrupación por ella se vacía, y sale de `visible_columns` - una vista que ya no
muestra ninguna de sus columnas elegidas muestra todas las vivas. Un calendario cuya
columna de inicio ya no existe no tiene calendario hasta que se elige otra; una
columna de fin, título o color que falta se ignora. Una cronología sin su columna de
inicio o de fin vuelve a pedirlas; cualquier otra columna que falta se ignora. La configuración guardada no se
reescribe.

### Páginas y vistas { #views-for-pages }

Un [artefacto](artifacts.md#live-data) publicado no lee a través de una vista. Sus bindings
son **page queries**: una tabla, filtros, un orden, un límite y los campos que lee la página,
que la plataforma guarda en la versión de la página al publicarla. Un binding puede partir de
una vista guardada - un agent encuentra una con `list_views`, que devuelve el id de cada vista,
sus columnas y si está compartida, para las tablas que puede leer - pero los filtros y el orden
de la vista se **copian** entonces a la página.

Editar, compartir, renombrar o borrar la vista
después no cambia nada en la página, y los `visible_columns` y `group_by` de una vista se
ignoran: los `fields` del binding deciden las columnas.

Una vista con búsqueda de texto libre no se puede vincular, porque una búsqueda coincide con
todas las columnas de texto vivas y se ampliaría al añadir columnas; la publicación se rechaza
y nombra la vista. Lo mismo ocurre con una vista cuyo filtro nombra una columna que ya no existe.

Quién puede leer los registros de la página no lo decide la vista. Se leen con el acceso del
propietario de la página, una vez que este ha consentido, y el acceso a una tabla es todo o
nada: `read` da todas las filas y todas las columnas vivas. Una page query es la forma en que
las filas de una tabla llegan a gente que no podría abrirla, y primero se pregunta al
propietario. Consulta [Artefactos](artifacts.md#consent-the-owner-decides-who-reads-the-data).

Una page query registra la `revision` de cada columna que alcanza: sus campos, las columnas de
sus filtros y de su orden, las entradas de una fórmula, el enlace y el destino de un lookup o
rollup, y la columna por la que cada tabla vinculada etiqueta sus registros. Un binding pasa a
`unavailable` (`source_changed`) cuando una de esas columnas cambió de significado o se archivó,
o cuando se archivó una tabla que alcanza, y los demás bindings siguen funcionando. Nada
impide por ello un cambio de tabla: una página no es una dependencia que bloquee un archivado.
`share_view` ya no existe; no hay una vista privada que compartir para una página.

## Triggers { #triggers }

**View settings** de un tablero guardado fija sus **Rows**, su **Sum** y el
máximo de tarjetas de cada columna. Con filas, cada columna de cada fila acepta una
tarjeta soltada, y moverla entre filas escribe ambas columnas en una sola
actualización contra la revisión del registro, con el mismo aviso de conflicto que
moverla entre columnas. Un tablero con filas lee hasta 500 registros a la vez, así
que sus recuentos y sumas cubren todo el tablero; una columna por encima de su
límite se marca, y nada impide el movimiento. Una tarjeta muestra un agente asignado
que trabaja para ti o te espera, con su paso.

Un tablero por sprints muestra sobre sus columnas el sprint en curso, con su día,
los puntos hechos, el burndown y la parte de cada persona, y solo lista los
registros de ese sprint; si no hay ninguno, dice cuándo empieza el siguiente y lista
todos los registros. **Complete sprint** mueve lo no hecho al siguiente sprint o al
backlog, y dice cuántos registros cambió alguien desde que abriste el tablero, que
se quedan donde están. **View settings** elige la columna del sprint, las columnas
de fecha de los sprints, las columnas de hecho y la columna de persona; un tablero
no tiene sprints hasta elegir las tres primeras.

Las columnas Kanban cargan 25 tarjetas por página. **Load more** conserva las tarjetas existentes; un error de página permite reintentar. Los cambios de agrupación pueden guardarse en la vista activa. Al leer una vista privada después de que otro miembro cambie los tipos de columna, se eliminan filtros, ordenación y agrupación incompatibles de la respuesta sin reescribir la vista guardada de su propietario. Una consulta de página que pierda un filtro requiere renovar el consentimiento.

Los eventos de tabla usan el reloj real al insertarse después del bloqueo de mutación, coherente con la activación del disparador. Una transacción iniciada antes de la activación puede producir un evento posterior válido. La migración `0229_table_event_wall_clock.py` cambia las marcas futuras; no reproduce eventos omitidos anteriormente, lo que podría duplicar efectos.


Un [workflow](workflows.md#when-a-table-record-is-added) cuyo nodo trigger es **Table
record** se ejecuta, una vez publicado, por lo que les pasa a los registros de su
tabla - añadirlos, cambiarlos o borrarlos, según nombre `events`; por defecto solo
añadirlos -, llegue por donde llegue: en la consola, por la API, con la herramienta de
tablas de un agent o con el paso de tabla de otro workflow. Un upsert que crea un
registro es una adición, y uno que lo actualiza, un cambio.

Publicarlo requiere acceso de lectura a la tabla y permiso para ejecutar el workflow,
porque se ejecuta como el miembro que lo publicó, nunca como el autor del registro. El
acceso de ese miembro se vuelve a comprobar con cada evento.

El trigger ejecuta la versión que lo encendió, y la siguiente publicación lo pasa a la
nueva versión. Sus filtros usan los operadores de [Listar y
filtrar](#listing-and-filtering) y se evalúan sobre el registro tal como se añadió o
se cambió, o como era antes de borrarse. Un cambio solo lo inicia cuando cambió una de
las columnas elegidas para la tabla, si hay columnas elegidas.

Pasa al run el registro: `record_id`, `event`, `values` por id de columna, los mismos
valores como `fields` por etiqueta y `author_id`, y en un cambio o un borrado también
`before` y las columnas `changed` por etiqueta. **Triggers**, en la página de la
tabla, enumera los workflows, pausa y reanuda cada uno y abre su historial.

Pausar uno allí requiere `tables:edit` en la tabla. Reanudarlo vuelve a ejecutar el
workflow como la persona que lo publicó, así que también requiere `workflows:edit`
y `workflows:run` en ese workflow, como el propio interruptor **Active** del
workflow; a un miembro que puede editar la tabla pero no el workflow se le dice que
el workflow no existe.

Un trigger solo se inicia con los registros añadidos mientras está activo. Activarlo - una
publicación o reanudarlo - toma el bloqueo de esquema de la tabla, el que espera toda escritura de
registros, así que ningún registro confirmado antes de ese momento lo inicia y nada de lo
añadido mientras estuvo apagado se reproduce. El job `workflow-table-triggers`, que se ejecuta cada diez segundos, lee el evento de
outbox de cada registro nuevo, así que un trigger arranca en unos diez segundos. Decide una vez por trigger y registra
la decisión; una segunda pasada, o un segundo worker, la encuentra y no inicia nada.

**History** lista cada decisión, de la más reciente a la más antigua, sin los valores del
registro:

| Se muestra como | Por qué |
|---|---|
| Started a run | Se cumplió cada filtro; el run está enlazado |
| Skipped | El registro no coincidió, o se añadió antes de activar el trigger |
| Blocked | Se habría iniciado a sí mismo de nuevo, la cadena superó cinco triggers de profundidad o 50 runs, o la cuota de admisión rechazó el run |
| Could not start | El miembro con el que se ejecuta ya no puede leer la tabla ni ejecutar el workflow, o no se pudo leer la creación del registro |

Un workflow que escribe en una tabla puede iniciar los triggers de esa tabla, y así
sucesivamente a través de otras tablas. Cada run lleva la cadena a la que pertenece, y un
trigger por el que la cadena ya pasó se bloquea en lugar de iniciarse otra vez: eso impide
que dos workflows que añaden registros a las tablas del otro entren en bucle. Una columna
que un trigger filtra no se puede archivar hasta que el trigger de su workflow deje de
filtrar por ella y se publique, aunque esté pausado, y una tabla por la que empieza un
workflow publicado no se puede archivar hasta que ese workflow empiece de otra forma.

## Qué se confirma junto { #what-commits-together }

Una escritura de registro, su fila de historial, su recibo de idempotencia y, en un
create, una fila de outbox `table.record.created` se escriben en una transacción y se
confirman o se revierten juntas. Un fallo en cualquier paso no deja ninguna. Los cambios
de tabla y de esquema se registran en el [audit log](governance.md); los cambios de
registros, en el historial por registro, que conserva las celdas que tocó cada cambio.

Dos de estos almacenes guardan copias de lo escrito. Un receipt guarda el registro completo
tal como lo devolvió la escritura, y el historial guarda lo que cambió, así que borrar un
registro elimina la fila actual y deja ambos hasta que su retención los elimina. Las filas
de outbox guardan ids. Trátalos a los tres como datos personales si lo son las celdas;
consulta [protección de datos](data-protection.md#the-database) y
[límites y retención](#limits-and-retention).

La fila de outbox es el traspaso a lo que reaccione a un registro nuevo: hoy, los
[triggers](#triggers). Su heartbeat reclama las filas sin despachar en su propia sesión,
evalúa cada una frente a los triggers de la tabla y la marca como despachada en la misma
transacción. Una fila sin despachar solo se elimina por su propia ventana de retención,
mucho más larga (más abajo) - un corte de carta muerta para un worker caído todo ese
tiempo, no una afirmación de que el evento llegó a recogerse.

## Límites y retención { #limits-and-retention }

Un tenant solo puede hacer crecer la base compartida hasta donde el deployment lo permita.
Cada límite es un ajuste del deployment, se aplica **por organización**, de modo que el uso
de un tenant nunca cuenta contra otro, y se rechaza con `QUOTA_EXCEEDED` (402) cuando una
escritura lo superaría.

| Ajuste | Por defecto | Limita |
|---|---|---|
| `TABLES_MAX_PER_ORGANIZATION` | 200 | Tablas de una organización. Las archivadas cuentan, porque una tabla nunca se borra |
| `TABLES_MAX_RECORDS_PER_TABLE` | 100.000 | Registros en una tabla. Actualizar un registro en una tabla llena está permitido |
| `TABLES_MAX_IMPORT_BYTES` | 100 MiB | Un archivo CSV importado en segundo plano |
| `TABLES_MAX_STAGED_IMPORT_BYTES_PER_ORGANIZATION` | 10 GiB | Archivos que las importaciones en segundo plano de una organización guardan a la vez |
| `TABLES_MAX_RECORD_BYTES` | 1.000.000 | Los valores serializados de un registro, en bytes |
| `TABLES_MAX_STORAGE_BYTES_PER_ORGANIZATION` | 1,073,741,824 | Bytes JSONB almacenados en PostgreSQL por organización entre registros (sus valores y lo que un relleno del agente anotó de cada celda), historial, recibos, outbox y comentarios de registros; el espacio de tablas e índices se cuenta aparte |

El límite total se comprueba en el savepoint de la modificación, bajo un bloqueo de la organización, antes del commit. Superarlo revierte el registro y todas sus copias, también en una fila de importación; las filas restantes se informan como rechazadas. Repetir un recibo, escribir sin cambios, leer y borrar siguen funcionando tras reducir el límite. La retención libera los bytes eliminados.

El rechazo nombra el límite y su techo en `details` (`{"quota": "records", "limit":
100000}`), nunca el contenido, y escribe una entrada `table.quota_refused` en el
[audit log](governance.md) con esos mismos dos campos. La solicitud rechazada no escribe
nada. Las escrituras están además limitadas a `RATE_LIMIT_TABLE_WRITES_PER_MINUTE` (300) por
miembro y organización, en la consola igual que por la API; un miembro por encima recibe un
429 con `Retry-After`. Consulta [configuración](configuration.md#rate-limiting).

**Qué guarda el historial.** Un create guarda el registro completo en `after`, y un delete
guarda el registro completo en `before`; el límite del registro acota ambos. Un registro
anterior al límite, o escrito antes de que se bajara `TABLES_MAX_RECORD_BYTES`, puede seguir
superándolo - su delete guarda entonces `before` como
`{"omitted": {"bytes": <su tamaño>, "limit": <el límite>}}` en vez de los valores, y aun así
se completa. Un update guarda solo las celdas que cambiaron: `before` contiene sus valores
anteriores y `after` los nuevos, y una columna ausente de un lado estaba vacía allí. Editar
una celda de un registro grande cuesta por tanto una celda, por muchas veces que se repita.

**Retención.** El [barrido de retención](governance.md#retention) diario elimina también los
datos de las tablas, de verdad y por lotes, para cada organización:

| Qué | Se elimina cuando | Ajuste |
|---|---|---|
| Receipts | Más antiguos de 24 horas | `TABLES_RECEIPT_TTL_HOURS` |
| Filas de outbox | Despachadas hace más de 3 días | `TABLES_OUTBOX_RETENTION_DAYS` |
| Filas de outbox sin despachar | Nunca despachadas y con 30 días: el heartbeat de los triggers lleva ese tiempo sin ejecutarse, y ningún trigger se iniciará para esos registros | `TABLES_OUTBOX_UNDISPATCHED_RETENTION_DAYS` |
| Historial | Más antiguo de 365 días, para un registro borrado igual que para uno vivo | `TABLES_HISTORY_RETENTION_DAYS` |

El barrido escribe una entrada de auditoría por organización, que nombra la clase
(`table_receipts`, `table_outbox`, `table_history`) y el recuento. Son ajustes del
deployment, no por organización. Los registros y las tablas nunca los elimina.

`RATE_LIMIT_TABLE_WRITES_PER_MINUTE` es una cuota *por miembro*, así que el presupuesto de
un barrido para cada una de las tres clases escala tanto con ese límite como con el número
de miembros activos de la organización, con margen para que un rezago existente se reduzca
en vez de solo mantenerse plano - cada miembro que escribe sin parar a la vez nunca adelanta
al barrido, hasta un límite generoso de para cuántos miembros se dimensiona el barrido de una
organización. Las cifras están en
[configuración](configuration.md#virtual-tables-limits-and-retention). Un rezago mayor se
trabaja en varios barridos más, igual que en cualquier otra clase.

## Quién puede hacer qué { #who-can-do-what }

| Permission | Quién la tiene |
|---|---|
| `tables:view` | Owner, admin, builder y operator ven todas las tablas; un member o viewer ve las suyas, las visibles para la organización y las compartidas |
| `tables:edit` | Owner y admin editan todas; un builder edita las suyas y las compartidas; un member edita las suyas |
| `tables:create` | Owner, admin, builder, member |

`tables:view` y `tables:edit` son permissions de recurso, así que un [grant](permissions.md)
sobre una tabla amplía un rol solo para esa tabla: un viewer con `edit` sobre una tabla
edita esa tabla y nada más. Compartir usa las mismas rutas `/tables/{id}/sharing` que los
demás recursos compartidos. Los registros heredan el acceso de su tabla, y el esquema lo impone: una fila de records,
history u outbox referencia su tabla también a través de la organización, así que no puede
nombrar una tabla de otro tenant.

La tabla de otra organización y una a la que el llamante no puede acceder son ambas un
404. Un contexto sin sujeto autenticado no alcanza nada.

Si un llamante concreto puede editar una tabla concreta también está directamente
en la respuesta: `TableSummary.can_edit` y `TableRead.can_edit` se resuelven en el
servidor (scope del rol o un grant explícito) y se envían en cada lectura, igual
que `Agent.can_run` - así una fila del catálogo o una página de detalle nunca
tienen que adivinar si sus controles de edición serían rechazados. El propio
`can_manage` y `can_delete` de una vista guardada son la misma idea, un nivel más abajo (ver
[Vistas guardadas](#saved-views)).

## Errores { #errors }

Cada rechazo responde `{"error": {"code", "message", "details"}}`, y el `code` es lo que
un cliente usa para bifurcar.

| Código | Estado | Significado |
|---|---|---|
| `REVISION_CONFLICT` | 409 | El registro cambió desde que se leyó |
| `REVISION_REQUIRED` | 428 | Un upsert de un registro existente necesita `expected_revision` |
| `SCHEMA_VERSION_CONFLICT` | 409 | El esquema cambió desde que se leyó |
| `SCHEMA_DEPENDENCY` | 409 | Algo depende de lo que el cambio elimina |
| `TABLE_ARCHIVED` | 409 | La tabla rechaza escrituras |
| `BAD_REQUEST` | 400 | Una restauración nombró una tabla que no está archivada |
| `ALREADY_EXISTS` | 409 | El nombre de la tabla, el de una vista o el external id ya está en uso |
| `INVALID_RECORD` | 422 | Un valor no encaja con su columna; `details.fields` nombra cada uno |
| `ARCHIVED_COLUMN` | 422 | Un valor nombra una columna archivada |
| `INVALID_QUERY` | 422 | Un filtro u orden que la tabla no puede responder |
| `INVALID_SCHEMA` | 422 | Un cambio de esquema incoherente |
| `IDEMPOTENCY_KEY_REUSED` | 422 | La clave se usó para una solicitud distinta |
| `IDEMPOTENCY_RESULT_PURGED` | 409 | Un resultado de lote antiguo se borró durante la actualización; su clave impide otra escritura hasta caducar |
| `QUOTA_EXCEEDED` | 402 | La escritura superaría un límite de almacenamiento; `details` nombra el límite (`tables`, `records`, `record_bytes`, `storage_bytes`) y su techo |
| `RATE_LIMIT_EXCEEDED` | 429 | Demasiadas escrituras de tablas en el último minuto; consulta `Retry-After` |
| `VALIDATION_ERROR` | 422 | La solicitud misma es defectuosa: un tipo erróneo, un campo desconocido, un límite, o NUL, un salto de línea o un sustituto aislado en un id, clave o nombre. La ruta la rechaza antes de que se ejecute el servicio |
| `AUTHORIZATION_ERROR` | 403 | Al llamante le falta la permission que exige una ruta de colección (`tables:view`, `tables:create`) |
| `CONCURRENT_CHANGE` | 409 | Un upsert perdió una carrera con el borrado del mismo registro. Reinténtalo |
| `NOT_FOUND` | 404 | No existe esa tabla o registro, o no es alcanzable para el llamante |

## Llamar al servicio desde Python { #calling-the-service-from-python }

```python
service = VirtualTableService(db)
table = await service.create_table(
    ctx,
    TableCreate(
        name="Orders",
        columns=[
            ColumnInput(label="Customer", type="text"),
        ],
    ),
)
customer = str(table.columns[0].id)

written = await service.upsert_record(
    ctx,
    table.id,
    "ORD-1042",
    RecordUpsert(values={customer: "Acme"}),
    operation_key="import-2026-09-21-row-17",
)

# Send the revision back to change it; a stale one raises RevisionConflictError.
await service.upsert_record(
    ctx,
    table.id,
    "ORD-1042",
    RecordUpsert(values={customer: "Acme Ltd"}, expected_revision=written.record.revision),
)
```

La organización siempre viene de `ctx`, nunca de un argumento. El servicio nunca hace
commit: lo hace la sesión de la solicitud, y un worker es dueño de su propio ámbito de
sesión.

## Añadir un tipo de columna { #adding-a-column-type }

Un tipo de columna es una entrada de `COLUMN_TYPES` en
`backend/app/services/virtual_tables/types.py`, con su nombre en `ColumnTypeName` en
`backend/app/schemas/virtual_table.py`. La entrada dice cómo se lee la celda del
registro para comparar y ordenar (un `SqlKind`), qué operadores de filtro admite, si se
ordena y qué validador atraviesa cada escritura y cada operando de filtro. El validador
devuelve el valor tal como se guarda o lanza `CellProblem` con un mensaje para quien lo
escribió. Todas las superficies llaman al mismo servicio, así que la consola, la API,
los agents y los workflows aceptan el tipo nuevo a la vez, y un [trigger](#triggers)
filtra por él con las mismas reglas.

La consola necesita el tipo en `ColumnTypeName` en `frontend/src/types/tables.ts`, un
editor en `record-cell-editor.tsx`, una opción en los diálogos de esquema y de crear
tabla, y su etiqueta en los tres catálogos de mensajes. Las pruebas van en
`backend/tests/test_virtual_table_types.py` para el validador, y en una prueba de
integración que escribe, filtra y ordena un registro del tipo nuevo.

Al crear una tabla vacía, las columnas obligatorias no necesitan valores predeterminados: cada registro nuevo debe proporcionar sus valores. Añadir una columna obligatoria a un esquema existente sigue requiriendo un valor predeterminado para proteger los registros existentes.

## Tareas duraderas {#durable-tasks}

Un **agent** también puede tener una tabla compartida de tareas. El acceso sigue los permisos actuales del agent; editar tareas requiere además permiso de edición de tablas y de ejecución del agent. El propietario o un editor del agent puede administrar la tabla. Asignar un agent a una tarea privada no la comparte. AgenticOS MCP reutiliza la tabla del ámbito con `create_task` o `ensure_task_board` y la crea si todavía no existe. El ámbito privado sirve para asuntos personales, el proyecto para entregables del proyecto y el agent para una cola solicitada explícitamente. Si el ámbito es ambiguo, preguntar; nunca compartir contenido personal implícitamente.

Puedes crear tareas de proyecto desde conversaciones privadas fuera del proyecto. Deja sin especificar la conversación de trabajo: la tarea abre su propia conversación en el proyecto sin enlazar tu transcripción privada. Se rechaza el enlace explícito a una conversación de otro proyecto.

Las tareas se gestionan en **Tables** (`/tables`). **Trabajo en segundo plano** (`/work`) muestra los chats en ejecución y su historial. Una tarea es un registro de Virtual Table con un chat de trabajo y un caso de Inbox cuando requiere atención. Tabla, Kanban y API comparten la misma revisión, sin otra lista TODO sincronizada.

Se crea una tabla de tareas al primer uso para una **persona**, **proyecto**, **grupo** u **organización** y luego se reutiliza. Projects y Groups ofrecen **Tareas**; Tables abre la tabla privada. La instalación y las nuevas membresías no crean tablas vacías. La primera creación requiere `tables:create`. Los permisos actuales del proyecto y las membresías del grupo también se comprueban en la API de tablas, enlaces y vistas guardadas. Las tareas privadas permanecen ocultas incluso para otro propietario de la organización. Las tablas propias existentes y los ajustes de seguimiento de proyectos no se convierten automáticamente.

La pestaña **Tareas** de un proyecto muestra su tabla solo como kanban. **Nueva tarea** ocupa en la cabecera del proyecto el lugar de **Nuevo chat**, y **Triggers** y las acciones propias de la tabla son opciones del menú **…** junto a la vista guardada.

Una tarea contiene título, notas de texto enriquecido, estado, relaciones separadas de **Persona** y **Agente**, **Siguiente paso**, **Inicio** y **Vencimiento**. El vencimiento no inicia trabajo. El inicio de una tarea personal programa un recordatorio en Inbox sin llamar a un modelo. El de un agente programa una ejecución de una versión fijada mediante el runner de routines existente; sin inicio, comienza ahora. Siguen vigentes las fuentes revisadas, permisos actuales, presupuestos y aprobaciones. Asignar no da acceso a cuentas ajenas. El resultado espera revisión en el chat vinculado o uno privado nuevo; los errores bloquean la tarea.

Los resultados de routines en Inbox mantienen una tarea privada por caso de origen. Las nuevas revisiones reutilizan la tarea y el chat. Completar la tarea cierra el caso y resolver el caso completa la tarea; confirmar solo significa visto. Cancelar o eliminar retira recordatorios pendientes y detiene herramientas posteriores del agente, pero no revierte acciones enviadas a un proveedor externo. Un borrador de correo no está enviado: autoriza el envío en el chat y completa solo después de su éxito.

AgenticOS MCP ofrece `list_task_boards`, `ensure_task_board`, `list_tasks`, `get_task`, `create_task` y `update_task`. Una `external_id` estable evita duplicados. Las modificaciones requieren `expected_revision`; una revisión antigua devuelve 409. HTTP usa `/tasks/boards`, `/tasks` y `/tasks/{id}` bajo `/api/v1`. Los campos y estados básicos conservan su identidad; se permiten columnas propias sin cambiar tipos ni archivar los campos básicos. Se crean las vistas Board, Planned, Agent tasks y Waiting for review. `write_plan` sigue siendo una lista interna de la ejecución y no programa compromisos duraderos.


La pertenencia al grupo permite leer su tablero de tareas; escribir requiere además permiso para editar tablas o una concesión explícita de edición. Si la persona asignada a un recordatorio pierde acceso, la tarea queda bloqueada y su creador recibe un caso en Inbox para transferirla. Las conversaciones nuevas de tareas de proyecto pertenecen al proyecto. La cuota de tablas puede impedir la tarea opcional de un resultado de rutina, pero su chat de trabajo, caso de Inbox y notificación siguen entregándose.

Escribir en tableros de proyecto requiere acceso al proyecto y permiso de edición de tablas o una concesión Edit explícita. Eliminar un proyecto, grupo o propietario privado cancela las tareas en cola, resuelve sus casos y elimina la tabla gestionada de ese ámbito con registros, historial y medios en la misma transacción. Los demás ámbitos permanecen intactos.

Cambiar el propio tablero de tareas es más estrecho que trabajar en él. Renombrar el
tablero, cambiar sus columnas o su vista predeterminada, y archivarlo o restaurarlo
requiere `tables:edit` con scope `ALL` (owner o admin) o ser quien lidera el ámbito del
tablero: quien lidera el grupo, el propietario del proyecto, la persona a la que
pertenece un tablero privado. Cualquier otra persona de su audiencia sigue añadiendo y
editando tareas; `can_manage` de la tabla dice cuál de las dos cosas puede hacer quien
llama, y la consola muestra los controles del propio tablero solo cuando es verdadero.
Un intento sin él se rechaza con `AUTHORIZATION_ERROR` (403).

## Vista predeterminada {#default-view}

Los editores pueden elegir **Establecer como predeterminada** dentro de **Ajustes de vista**. El diseño, los filtros y la agrupación se guardan como vista compartida y se abren al visitar la tabla sin parámetros explícitos `view` o `viewId`. Las tablas nuevas de tareas empiezan en Kanban. La vista predeterminada debe ser compartida y pertenecer a la tabla; antes de hacerla privada hay que elegir otra. Eliminarla restaura el diseño de tabla simple. La API usa `PATCH /tables/{id}` con `default_view_id`; null elimina la selección.

Las notas de tareas son documentos Markdown con el mismo editor rich text y vista previa que otras celdas documentales. Las relaciones separadas **Persona** y **Agente** conservan a la persona responsable y al agente que trabaja. **Siguiente paso** elige persona o agente y vuelve a la persona después del resultado. La persona responsable inicia el agente con su propia cuenta. Para transferir una tarea, elige primero a la persona como siguiente paso y deja que el destinatario inicie el trabajo con su cuenta.


**Group by**, en **View settings**, se guarda automáticamente cuando un editor elige una columna. Actualiza una vista Kanban guardada que pueda administrar; si no existe, crea y selecciona una vista privada. Si se rechaza el guardado, se conserva la agrupación anterior. Los lectores pueden cambiarla temporalmente. **Set as default** dentro de **View settings** guarda el formato actual para todos; las tablas normales se abren como Table hasta que un editor elige otra vista predeterminada.

No se puede eliminar un agent mientras una tarea gestionada dependa de su ejecución programada. Reasigna, completa o cancela primero esas tareas; eliminar el agent no debe descartar su trabajo silenciosamente.

Restaurar un tablero administrado archivado vuelve a poner en cola sus recordatorios planificados para personas, incluidos los que vencieron durante el archivo. La entrega sigue comprobando el acceso actual del creador original y del destinatario; restaurar el tablero no autoriza nuevo trabajo del agente. Un tablero archivado tampoco acepta escrituras de sus tareas: un caso resuelto en Inbox mientras tanto deja su tarea como estaba, y al restaurar el tablero la tarea pasa entonces a hecha o cancelada. Reabrir un caso cuya tarea está en un tablero archivado se rechaza con `TABLE_ARCHIVED`.


Los miembros con permiso para crear tablas reciben su tabla privada de tareas al visitar **Tables** por primera vez, si falta. Se reutilizan las existentes; no se crean automáticamente listas de organización o agente. Los proyectos ofrecen **Task table** para crear o abrir la suya. Sin permiso de creación siguen disponibles las tablas accesibles, sin intentar una escritura prohibida.

Inbox muestra una tarea cuando alguien debe actuar o revisar su resultado; no es otro almacén de tareas. Los monitores, triggers de correo y rutinas pueden crear casos de Inbox sin registros de tareas. Una tarea representa un compromiso concreto, no cada evento recibido. Se puede recordar una convención acordada junto con su identificador verificado; el estado actual de la tarea permanece en la tabla.
