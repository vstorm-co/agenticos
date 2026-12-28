---
source_sha: "c7ecc5b838a0"
---

# Procesamiento de archivos { #file-processing }

Este documento cubre cómo se tratan los archivos en dos contextos: las subidas
de archivos en el chat, que pertenecen a la persona que las hizo, y la ingesta
de documentos RAG, que pertenece a una colección y depende de
[quién puede llegar a ella](#who-may-reach-a-collection).

## Subidas de archivos en el chat { #chat-file-uploads }

Cuando alguien sube un archivo en la interfaz de chat, se ejecuta esta pipeline:

### El flujo { #flow }

```mermaid
flowchart TD
    U["Upload<br/><code>POST /api/v1/files/upload</code>"] --> V["Validate<br/>MIME against the allowed list, size limit"]
    V --> C["Classify<br/>image · pdf · docx · spreadsheet · document · presentation · email · text"]
    C --> P["Parse<br/>extract text — images skip this"]
    P --> S["Store<br/><code>media/{user_id}/</code>"]
    S --> R["Record<br/>a <code>ChatFile</code> row"]
    R --> L["Link<br/>attached to the message by <code>message_id</code>"]
    L --> D["Display<br/>a card per attachment: name, excerpt, type, size"]
```

La respuesta de la subida lleva un `preview` — las tres primeras líneas del
texto extraído, acotadas a 240 caracteres — para que la tarjeta muestre qué hay
*dentro* del archivo y no solo cómo se llama. El navegador no puede derivarlo:
un PDF son bytes hasta que este servicio lo ha parseado, y el cliente solo tiene
un id y un nombre cuando la subida ha respondido. Es `null` para una imagen y
para un archivo que ningún parser pudo leer, y una tarjeta sin extracto muestra
su miniatura o solo su nombre.

### El trabajo bloqueante sale del bucle de peticiones, a su propio pool { #the-blocking-work-runs-off-the-request-loop-on-its-own-pool }

Parsear una subida — PyMuPDF sobre cada página, openpyxl sobre cada celda, una
decodificación del archivo entero — y leer o escribir sus bytes son operaciones
bloqueantes sin punto de suspensión. Por eso se ejecutan en un hilo y no en el
bucle de peticiones; si no, una subida grande congelaría todas las demás
peticiones y streams de agents del worker.

Se ejecutan en un pool **dedicado y acotado** (`app/core/blocking.py`,
dimensionado por `FILE_IO_MAX_WORKERS`), no en el executor por defecto compartido
de `asyncio`. Ese executor también carga con el hash de contraseñas de `bcrypt` y
con el DNS de hosts fijados, y una ráfaga de subidas no debe ocupar todos sus
workers y dejar el inicio de sesión y las peticiones salientes en cola detrás de
un backlog sin límite de búferes de subida
([#1108](https://github.com/vstorm-co/agenticos/issues/1108)).

La escritura además es **segura ante la cancelación**. Un executor no puede
interrumpir un `write_bytes` en curso, así que una subida cancelada espera a que
la escritura termine y borra el archivo que creó — el llamante nunca recibe una
ruta de almacenamiento, así que de otro modo no podría ni registrar ni limpiar el
huérfano.

### Toda la página es la zona de soltado { #the-whole-page-is-the-drop-target }

Un archivo arrastrado sobre el chat se acepta **en cualquier punto de ella**, no
sobre el campo de redacción. El campo de redacción era el único destino, lo que
convertía adjuntar algo en un juego de acertar en una franja de pocos
centímetros — y fallar no era inocuo: lo que el navegador hace por defecto con un
archivo soltado es *abrirlo*, así que la pestaña se iba de la conversación y de
lo que hubiera a medio escribir en ella. El mismo `preventDefault` que deja a la
página quedarse el archivo es el que impide que se lo quede el navegador, así que
escuchar en la ventana arregla las dos mitades a la vez.

Mientras un archivo está sobre la página, una capa la cubre: el fondo
desenfocado, una tarjeta punteada en el centro y el límite de tamaño por archivo
escrito en ella — un vídeo de 60 MB rechazado *después* del arrastre es un viaje
de ida y vuelta que nadie necesitaba hacer. Se monta por portal en el body en vez
de posicionarse desde el campo de redacción, porque `fixed` se mide contra el
ancestro transformado más cercano y un solo `backdrop-blur` en un wrapper de
arriba encogería la capa a una esquina sin decir nada.

Hay dos cosas que deliberadamente no hace. Un arrastre que lleva algo **que no
son** archivos — texto seleccionado, un enlace, una de las propias filas
arrastrables de la app — se deja completamente en paz, ni siquiera se previene. Y
no se acepta nada mientras el campo de redacción está deshabilitado: una
conversación archivada, un run esperando una aprobación. Que la capa no aparezca
es lo que lo dice.

### Un pegado largo es un archivo { #a-long-paste-is-a-file }

Pegar más de **2000 caracteres** en el campo de redacción sube el texto como
`pasted-<date>.txt` en lugar de insertarlo. El textarea se queda intacto, así que
la pregunta se escribe al lado de aquello sobre lo que trata, y la transcripción
guarda un adjunto en vez de una burbuja enorme. Enviado sin nada escrito al lado,
lo pegado es la petición: se pide al agent que haga lo que pide el texto pegado,
no que analice un archivo adjunto.

El umbral es todo el diseño. Quien pega un párrafo y pulsa enter quería que eso
*fuera* el mensaje, así que queda por encima de cualquier cosa que una persona
pegaría como pregunta — unas 350 palabras — y por debajo de cualquier documento.
Por debajo de él no cambió nada: el texto cae en el textarea como siempre.

A partir de ahí es un adjunto `text/plain` normal y todo lo de abajo le aplica
sin cambios, que es la gracia: un agent con un workspace recibe el pegado como un
archivo que puede abrir, y uno sin workspace recibe el texto en su prompt.

### Tipos de archivo admitidos { #supported-file-types }

| Categoría | Tipos MIME | Extensiones | Procesamiento |
|----------|-----------|------------|------------|
| **Imágenes** | image/jpeg, image/png, image/webp, image/gif | .jpg, .png, .webp, .gif | Se guardan tal cual. Se envían al LLM como `BinaryContent` para análisis de visión. |
| **TIFF** | image/tiff | .tiff, .tif | Se guarda tal cual; se convierte a página(s) PNG en el momento de mostrarlo al modelo, con el tope `CHAT_TIFF_MAX_INLINE_PAGES`. No se muestra en línea en el navegador — se sirve como descarga. |
| **PDF** | application/pdf | .pdf | Texto extraído con el parser de PDF configurado. Se añade al prompt como contexto. |
| **DOCX** | …wordprocessingml.document | .docx | Párrafos extraídos con `python-docx`. Se añaden al prompt como contexto. |
| **DOC** | application/msword | .doc | Convertido a texto mediante un subproceso gestionado de LibreOffice (`soffice`). Necesita LibreOffice en la imagen; si falta, el texto se informa como no disponible. |
| **Hoja de cálculo** | …spreadsheetml.sheet, …ms-excel.sheet.macroEnabled.12, application/vnd.ms-excel, …opendocument.spreadsheet | .xlsx, .xlsm, .xls, .ods | Cada hoja se lee, se nombra y sus filas se separan por tabuladores — `openpyxl` para OOXML, `xlrd` para el `.xls` heredado, `odfpy` para `.ods`. Se añade al prompt como contexto. |
| **Presentación** | …presentationml.presentation, …opendocument.presentation | .pptx, .odp | Texto de las formas, celdas de tabla y notas de diapositiva con `python-pptx` (`.pptx`) u `odfpy` (`.odp`). Se añade al prompt como contexto. |
| **Documento (OpenDocument)** | …opendocument.text | .odt | Párrafos con `odfpy`. Se añade al prompt como contexto. |
| **Correo** | application/vnd.ms-outlook | .msg | Cabeceras y cuerpo leídos de los streams OLE/MAPI con `olefile` (BSD); los adjuntos incrustados se listan por nombre, no se extraen de forma recursiva. Se añade al prompt como contexto. |
| **Texto** | text/plain, text/markdown, text/csv, text/html, text/xml, application/xml, application/json | .txt, .md, .csv, .html, .xml, .json | Se decodifica directamente como UTF-8 (XML según su BOM/codificación declarada). Se añade al prompt como contexto. |
| **Archivo comprimido** | application/zip, application/x-zip-compressed, application/gzip, application/x-gzip | .zip, .tar.gz, .tgz | Se lee entero al subirlo y se rechaza si no es seguro (ver [Archivos comprimidos](#archives)). Su texto es la lista de lo que contiene. Se descomprime en el workspace; un agent sin workspace lo rechaza. |
| **Código y registros** | cualquier tipo declarado; se clasifica por extensión | .log, .jsonl, .ndjson, .tsv, .ini, .cfg, .conf, .properties, .c, .h, .cpp, .hpp, .cs, .go, .rs, .java, .kt, .swift, .rb, .php, .lua, .r, .scala, .dart, .sql, .sh, .bash, .zsh, .ps1, .bat, .tf, .hcl, .proto, .graphql, .vue, .svelte, .tex, .bib, .rst, .adoc, .srt, .vtt, .diff, .patch, .lock y otras | Decodificado como texto UTF-8, como en la fila anterior. |
| **Indicados por el operador** | se guarda como `application/octet-stream` | lo que nombre `CHAT_EXTRA_UPLOAD_EXTENSIONS` | Se guarda sin texto (tipo de archivo `binary`). Se escribe en el workspace; a un agent sin workspace se le dice que no puede abrirlo. |

### Adónde va un adjunto depende del agent { #where-an-attachment-goes-depends-on-the-agent }

La columna "se añade al prompt" de arriba es lo que le pasa a un agent **sin
workspace**, y es el archivo entero, en cada turno. Un informe de doscientas
páginas cuesta todo su peso en tokens cuando el usuario hace la primera pregunta
y otra vez cuando pregunta "¿y qué tal marzo?"; un CSV de cincuenta megabytes no
se puede adjuntar siquiera.

Un agent con la [capability `sandbox`](reference/capabilities.md#files-shell)
recibe el archivo en lugar del texto:

| Adjunto | Sin workspace | Con un workspace |
|---|---|---|
| text, csv, md, json, xml | texto parseado pegado en línea | escrito en `uploads/`, el mensaje lleva una referencia y las 20 primeras líneas |
| pdf, docx, spreadsheet, document, presentation, email | texto parseado pegado en línea | escrito en `uploads/`, con el texto extraído al lado salvo que el runtime pueda leerlo (`email` siempre lo recibe — `lit` no lee `.msg`); referencia y 20 primeras líneas |
| imagen | `BinaryContent` | `BinaryContent` **y** escrita; la referencia nombra la ruta |
| tiff | página(s) PNG como `BinaryContent`, con el tope de páginas indicado | `.tiff` original escrito; página(s) PNG mostradas, con el tope de páginas indicado |
| archivo comprimido (`.zip`, `.tar.gz`) | rechazado: al modelo se le dice que el agent no tiene workspace donde descomprimirlo, y nada de él llega al prompt | descomprimido en `uploads/<id>-<nombre>/`; la referencia nombra la carpeta y el principio del árbol |

Si el espacio de trabajo no está disponible al adjuntar una imagen, el modelo recibe la imagen directamente dentro de los límites de bytes por imagen y por turno. El mensaje indica que el espacio de trabajo no está disponible.

### Archivos comprimidos { #archives }

Un `.zip` o un `.tar.gz` es la forma de dar a un agent un repositorio, o cualquier
carpeta de archivos. La plataforma lo descomprime en el servidor, antes de que el
agent se ejecute, en lugar de dárselo al agent para que lo descomprima. Un
workspace almacenado no tiene shell donde ejecutar `unzip`, no es seguro que una
imagen de sandbox lo tenga, y un archivo comprimido es una forma conocida de
escribir fuera de una carpeta. Una comprobación en el servidor se puede probar; un
agent que ejecuta `tar -xf` sobre lo que recibió, no.

El archivo se lee entero al subirlo. La subida se rechaza con un 400, y no se
guarda nada, cuando:

- la ruta de un miembro sale del archivo (`../`), empieza en la raíz (`/etc/x`) o
  en una unidad (`C:/`), o contiene una barra invertida o un carácter de control;
- un miembro es un enlace simbólico, un enlace duro, un archivo de dispositivo o
  un FIFO;
- la misma ruta aparece dos veces, o a la vez como archivo y como carpeta;
- un miembro está cifrado, o el archivo no es el archivo comprimido que dice su
  nombre;
- contiene más de `WORKSPACE_ARCHIVE_MAX_ENTRIES` archivos y carpetas (5000), se
  descomprime en más de `WORKSPACE_ARCHIVE_MAX_BYTES` (200 MiB), o en más de
  `WORKSPACE_ARCHIVE_MAX_RATIO` veces su propio tamaño (100): una bomba de
  descompresión. Los tamaños se miden al leer los miembros, no se toman de las
  cabeceras del archivo, que pueden ser falsas;
- un archivo dentro se descomprime en más de `WORKSPACE_ARCHIVE_MAX_MEMBER_BYTES`
  (100 MiB), porque la descompresión mantiene en memoria un archivo cada vez.

El límite de subida, `CHAT_MAX_UPLOAD_SIZE_MB`, se aplica al archivo en sí.

Para un agent con workspace, los miembros se escriben en
`uploads/<primeros 8 hex del id del archivo>-<nombre del archivo sin .zip>/`,
conservando sus carpetas: `repo.zip` con `repo/src/app.py` pasa a ser
`uploads/3f2a1b9c-repo/repo/src/app.py`. La referencia nombra esa carpeta y
empieza con las primeras líneas de la lista de miembros. Los miembros se escriben
de uno en uno, así que solo hay uno en memoria a la vez. Si el workspace rechaza
una escritura a mitad de camino, o el turno se detiene durante la descompresión, la
carpeta se elimina: al modelo se le dice que el archivo no se pudo escribir, y un
árbol descomprimido a medias nunca se toma por uno entero.

Un agent sin workspace no tiene dónde descomprimirlo. Al modelo se le dice que no
puede abrir el archivo y no recibe la lista de miembros, porque una lista de rutas
le permitiría responder preguntas sobre código que no puede leer.

Para sacar los archivos de nuevo, el panel **Files** del chat ofrece cada carpeta,
y el workspace entero, como `.zip`: ver
[Sandbox: descargar una carpeta](sandbox.md#downloading-a-folder-as-a-zip).

**Un turno posterior sigue teniendo el archivo.** Lo que el adjunto añadió al
prompt - el texto pegado, o la referencia con sus primeras líneas - se guarda junto
al mensaje y se reproduce con el historial, así que «¿y marzo?» llega a un modelo
que todavía sabe que el archivo existe. Una imagen se nombra en ese historial en
lugar de enviarse de nuevo; un agent que necesita volver a mirarla la pide, o la
abre desde `uploads/` si tiene workspace.

**El archivo de un turno interrumpido lo repone el siguiente.** Un archivo queda
ligado al mensaje con el que llegó antes de que empiece el run, así que no se puede
adjuntar de nuevo. Si el run que respondía a ese mensaje terminó sin completarse
— con un fallo, cancelado o detenido por un presupuesto o el guardián de bucles —,
el siguiente turno del mismo agente para esa persona en esa conversación vuelve a
escribir el archivo en `uploads/` (con su texto extraído, donde el workspace no
puede leer el original, y solo ese texto si es lo único que falta) antes de usar el
workspace por primera vez: enseguida en un workspace almacenado, en el primer uso en
un sandbox. Al run se le indica que liste `uploads/` antes de decir que falta un
archivo, y que diga que no se pudo reponer si sigue sin estar.

Solo se reponen los archivos de la propia persona, solo de los turnos interrumpidos
de ese agente, como mucho los 50 más recientes, y solo hasta que ese agente complete
para la misma persona un turno que empezó después de que terminara el interrumpido y comprobó
la preparación de los archivos anteriores dentro del workspace. Un turno completado sin workspace o sin usar su sandbox deja abierto este plazo.
Un turno ejecutado con una clave de API, para un visitante del widget o liberado de
una aprobación por otra persona no cierra ese plazo. Un archivo eliminado después
sigue eliminado.

Algunos archivos no se reponen: los de un turno que bloqueó un guardrail, porque el
guardrail de entrada rechazó lo que llevaba; los de un prompt cuyo run nunca se
abrió, que no pertenece a ningún agente; los de un turno ejecutado con una clave de
API o para un visitante del widget.

Cuando el agente tiene un guardrail de entrada, cada archivo se revisa además antes
de reponerlo, sobre lo que el guardrail leería de él: su nombre, su ruta y sus
primeras líneas. Un turno puede detenerse antes de que el guardrail lea su entrada,
por ejemplo por un presupuesto, así que un archivo que el guardrail rechaza no se
escribe, y el registro solo indica su identificador. Si se rechazan todos los
archivos, al run no se le dice que alguno pueda estar de vuelta. Sin un guardrail
de entrada, nada cambia.

**El texto extraído lo acompaña solo cuando nada puede leer el original.** Antes
se escribía un `.txt` del parseo junto a cada PDF, `.docx` y hoja de cálculo,
con el razonamiento de que un shell no tiene librería para ninguno de ellos —
`read_file` sobre un `.xlsx` devuelve galimatías, y `run_python` no tiene sistema
de archivos. En un runtime que lleva `lit` ese razonamiento está caduco: `lit
parse q3.xlsx -o q3.md` es un solo comando, con OCR para un escaneo y LibreOffice
para los formatos heredados (`sandbox.md`), así que el archivo hermano es una
segunda copia del contenido en disco para ahorrar una llamada de herramienta.

De forma predeterminada, se escribe en los demás casos. La omisión automática
depende del runtime: un workspace `state` son archivos sin ningún shell, una sandbox de
Daytona y el runtime propio de un deployment llevan lo que lleve su imagen, y
ninguno tiene `lit`. La condición es si este deployment le *describió* el runtime
al modelo — la misma información que el run añade a sus instrucciones. Si se le
dijo que tiene `lit`, no hay hermano; en cualquier otro caso, el texto va al lado
del archivo.

En el constructor del agente, abre **Toolbox → Sandbox → Settings**. En el modo
**Container** o **Computer**, activa **Skip extracted text files for documents**
debajo de **Shell commands** si el agente puede leer los originales con sus
propias herramientas. En YAML, configura `skip_document_text_companions: true`.
Después, publica el agente.

Se omiten los nuevos archivos de texto al preparar o restaurar PDF, documentos de Word, hojas de
cálculo y presentaciones, también en chats de proyecto que usan `PROJECT_DIR`.
Los archivos existentes se conservan. Los adjuntos de correo conservan el texto
extraído.

El parseo sigue ocurriendo en el servidor de todos modos, porque el *texto* es lo
que recibe un agent sin workspace y de donde salen las 20 líneas del mensaje.
Aceptar la subida sin parsear llegaría a un agent con workspace como bytes
ilegibles y a uno sin workspace como nada en absoluto.

**Limitaciones.** Un PDF o TIFF escaneado produce una imagen, no texto OCR — la
ruta de chat no tiene OCR (la base de conocimiento sí, mediante LiteParse). Las
tablas de los formatos de oficina y DOCX se aplanan a texto separado por
tabuladores o saltos de línea. DOC necesita LibreOffice en la imagen; sin él, el
texto se informa como no disponible. Los adjuntos incrustados de un `.msg` se
listan por nombre, no se extraen. Un TIFF de varias páginas muestra al modelo hasta
`CHAT_TIFF_MAX_INLINE_PAGES` páginas; un agent con workspace abre el resto desde el
original en disco. El texto extraído se limita a `CHAT_PARSED_TEXT_MAX_CHARS`, y los
presupuestos por archivo y por turno acotan lo que se pega a un agent sin workspace.

**El límite es un presupuesto que gastan los parsers, no un corte después del
análisis.** Un PDF se carga página a página y se detiene en la página que supera el
límite, o tras 2.000 páginas. Un `.xlsx` lee sus filas en streaming, se detiene en
la fila y lee como máximo un millón de celdas, así que una hoja que declara un rango vacío enorme no cuesta nada más, y un libro
detenido por ese límite termina con una nota que lo indica. DOCX, PPTX, ODT y ODP dejan de extraer texto en el
párrafo o la diapositiva, pero sus bibliotecas descomprimen y analizan primero el
archivo entero, dentro de los límites de tamaño del archivo comprimido. El texto
plano, `.msg` y `.doc` se leen enteros. El texto que supera el límite termina con
una marca que indica que el resto del documento se omitió.

**Una escritura rechazada se dice una vez, sobre el workspace.** Un run cuyo
workspace no admite un archivo es un run cuyo shell y herramientas de archivo
también fallarán, y una línea por archivo no puede decir eso: un turno leyó cada
fallo como un problema con el comando que acababa de escribir y siguió
intentándolo — `ls`, luego un `curl` de una URI `data:`, luego tres soluciones
propuestas a la persona, a lo largo de dos turnos. Ahora una sola frase dice que
el workspace no está disponible y que otro intento fallará igual.

**Un turno que el guardrail de entrada bloquea no escribe nada.** La referencia y
su cabecera las revisa el borde de entrada del agent antes de escribir el archivo,
así que un archivo de un turno bloqueado nunca llega a `uploads/` y un turno
posterior no puede abrirlo. Consulta
[Reglas de protección](reference/capabilities.md#guardrails).

La referencia es lo que el modelo lee de verdad:

```
Attached file: raport.csv (/uploads/3f2a1b9c-raport.csv, 2.4 MB, text)
First 20 lines:
month,total
jan,10
...
```

Suficiente para distinguir una exportación de ventas de un log y para ver los
nombres de las columnas — que es lo que el modelo necesita para decidir si leer
el resto vale una llamada de herramienta. El archivo ha dejado de ser contexto y
se ha convertido en datos.

Cuatro cosas de esto son deliberadas:

- **Las imágenes van por los dos caminos.** El modelo todavía tiene que *ver* la
  imagen — para eso sirve un modelo multimodal, y una cadena con una ruta no la
  sustituye — y además tiene que poder redimensionarla o recortarla, lo que exige
  bytes en un sistema de archivos. Por encima de
  `SANDBOX_INLINE_IMAGE_MAX_BYTES` solo se guarda el archivo, porque pasado ese
  punto pagar dos veces por los bytes deja de compensar.
- **Un PDF recibe las dos mitades.** Los bytes son lo que una persona pidió que
  se le diera; el texto que esta plataforma ya extrajo es la mitad que un shell
  puede leer de verdad.
- **El mismo archivo se escribe una vez.** La ruta se deriva del id del
  `ChatFile`, así que readjuntarlo en el turno cinco resuelve a la ruta que ya
  tiene — una subida cuesta una escritura, no una por turno durante el resto de
  la conversación.
- **No se confía en el nombre del archivo.** `../../etc/passwd` se convierte en
  `etc_passwd`; dos archivos llamados `report.csv` no pueden sobrescribirse.

Un archivo que no se puede almacenar — un workspace lleno — cae de vuelta al
camino en línea en lugar de desaparecer, y uno que el almacén de archivos no
puede cargar se omite en vez de hacer fallar el turno: la persona hizo una
pregunta, y responder sin el adjunto es mejor que no responder.

El enrutado ocurre en `app/services/attachments.py`, llamado desde el runner del
chat y no desde cada superficie. Tiene que estar ahí: adónde va un archivo
depende de si el agent tiene workspace, y eso lo decide `prepare`, que no se ha
ejecutado cuando una superficie está montando su prompt.

### Quién lee un adjunto { #who-reads-an-attachment }

Un PDF, archivo de Word, hoja de cálculo, presentación, archivo OpenDocument o
correo adjunto en un chat lo convierte en texto un **lector**. Lo elige la
organización en su configuración (*Lectura de adjuntos del chat*,
`attachment_reader` en `PATCH /orgs/{id}`, que requiere `org:settings` y queda en
la auditoría como `organization.attachment_reader_changed`):

| Lector | Qué ocurre al subir |
|---|---|
| Integrado (`builtin`, el predeterminado) | Los lectores de la tabla anterior, durante la subida: PyMuPDF para un PDF, `python-docx` para Word, etcétera. |
| Una conexión de parser (`connection`) | Una conexión de servicio *Parser de documentos* lo lee en una tarea en segundo plano: Docling Serve, un [modelo de visión](#vision-model-options) o un [servidor Markdown](#markdown-http). La subida responde de inmediato con `read_status: pending`. |
| Ninguno (`none`) | Nada lo lee. El archivo se guarda y llega a un agent como archivo. |

Un agent puede elegir otra cosa en su spec (`attachment_reader`, en **Build** →
*Lectura de adjuntos del chat*): un agent de escaneos con un modelo de visión, un
agent de programación sin lector. Si se omite, el agent sigue a la organización.
Una conexión indicada ahí se comprueba al publicar el agent y se rechaza en ese
momento si la organización no puede usarla, no en la primera subida. La consola
sube el archivo para el agent al que escribe (`POST /files/upload?agent_id=`),
así que se lee como lee ese agent; una subida sin agent usa el lector de la
organización.

Indicar por primera vez una conexión con clave requiere
`connections:view`, al publicar y al probar el borrador, como en una colección; la
conexión con la que ya lee la versión publicada sigue disponible para quien edite
el agente. El lector de la organización sigue la misma regla: elegir ahí una
conexión con clave también requiere `connections:view`, salvo que ya sea el lector
de la organización.

Un canal guarda los archivos de un mensaje antes de saber qué agent
responde, así que, si el lector de la organización es una conexión, un archivo de
canal se guarda sin leer y se lee para el turno como lee el agent de ese turno.

Una conexión solo recibe lo que lee. Una hoja de cálculo no tiene páginas que un
modelo de visión pueda dibujar, así que la lee el lector integrado; lo mismo un
formato que Docling Serve no acepta. Una conexión eliminada, pausada o cambiada a
otro tipo no se sustituye en silencio: la lectura falla y la nombra.

**Esperar la lectura.** La respuesta de la subida y `GET /files/{id}/info` llevan
`read_status`: `ready`, `pending` mientras corre la tarea, `failed` con el motivo
en `read_error`, o `unread` para el lector *ninguno*. Una clave de API lo consulta
con `agents:run`, el permiso de la subida, y solo ve sus propios archivos. La
consola muestra
*Leyendo…* en la ficha del archivo y retiene Enviar hasta que todos los archivos
estén leídos. Un turno que llega cuando un archivo sigue `pending` (desde la API,
un canal o un widget) lo espera hasta `CHAT_ATTACHMENT_READ_WAIT_SECONDS` y luego
sigue: se le dice al modelo que el texto aún se está leyendo. Cuando la lectura
termina después, el historial de los turnos siguientes lleva con ese mensaje su
texto, o el motivo por el que no se pudo leer, así que no hace falta volver a
enviar el archivo. Una lectura fallida
se dice igual, con el motivo, y un archivo que nada leyó se nombra como no leído.
Una conexión lee como mucho `CHAT_ATTACHMENT_READ_MAX_PAGES` páginas dentro de
`CHAT_ATTACHMENT_READ_TIMEOUT_SECONDS`; una caída se reintenta una vez y el
rechazo del documento es definitivo.

**Agents que abren originales.** Un agent con workspace cuyo entorno lee el
documento por sí mismo recibe el archivo y nunca espera al lector integrado. Su
vista previa es la breve integrada. El texto de una conexión de parser, si lo
hay, se escribe junto al archivo como su texto acompañante (la misma regla que
[`skip_document_text_companions`](reference/spec.md)), porque la lectura de un
escaneo por un modelo de visión es mejor que lo que el entorno sacaría de la capa
de texto.

Si el agent de un turno posterior lee de otra forma que aquel para el que se
subió el archivo, se vuelve a leer para ese turno con el nuevo lector.

Los caracteres NUL se eliminan del texto extraído antes de guardarlo para que
PostgreSQL acepte la subida. Se conservan los bytes originales. El lector integrado lee las ligaduras tipográficas como sus letras (`ﬂoor` como
`floor`), igual que una base de conocimiento, un archivo leído desde una cuenta
conectada y el paso de documento de un workflow.

La variable `CHAT_PDF_PARSER` que antes elegía entre tres parsers ya no existe.
Las dos alternativas estaban envueltas en `except Exception: return
self._parse_pdf_pymupdf(data)`, así que un deployment que la pusiera en
`llamaparse` o `liteparse` llevaba usando PyMuPDF igualmente sin decir nada — y
la rama de LiteParse no podría haber funcionado en absoluto, porque llamaba a un
método `parse_async` que el binding no define.

### Límites de tamaño { #size-limits }

Un contenedor sandboxd conectado acepta archivos de más de 100 MiB en partes de 8 MiB. Mantén la pestaña abierta. El navegador muestra el progreso y el contenedor publica el archivo tras la última parte. El archivo debe caber en la cuota restante del proyecto o del chat. Si el nombre ya existe, elige otro.

Si el token de acceso caduca durante la carga, la consola actualiza la sesión y vuelve a enviar solo la parte rechazada una vez. Cerrar la pestaña o la sesión interrumpe la transferencia.

En un chat de proyecto, confirma que quieres compartir el archivo con el proyecto. En un chat independiente, inicia primero una conversación con un espacio sandboxd propio. La ruta aparece en el borrador del mensaje. Quitar la ruta o borrar el archivo desde la consola no devuelve la cuota del chat. Procesa los archivos grandes en el contenedor. Los adjuntos normales, la importación a la base de conocimiento, las vistas previas y las descargas tienen límites independientes.

!!! warning "Dos techos, y el navegador tiene su propia copia de uno"

    Un adjunto de chat lo rechaza `CHAT_MAX_UPLOAD_SIZE_MB` (100 MiB); un documento
    de la base de conocimiento, `MAX_UPLOAD_SIZE_MB` (100 MiB). El contenedor del
    frontend lee el mismo `CHAT_MAX_UPLOAD_SIZE_MB` en tiempo de ejecución, así
    que dale un solo valor a los dos contenedores: demasiado alto en el lado del
    navegador y el campo de redacción acepta un archivo que la API rechaza,
    demasiado bajo y rechaza uno que la API aceptaría.

- Tamaño máximo de un adjunto: `CHAT_MAX_UPLOAD_SIZE_MB` (por defecto: **100 MiB**).
  Este es el límite propio de esta sección — un adjunto de chat lo rechaza este
  número, no el `MAX_UPLOAD_SIZE_MB` de la base de conocimiento, y son
  dos ajustes separados porque un adjunto para un agent sin workspace se pega
  entero en el prompt mientras que un documento de la base de conocimiento se
  fragmenta y se convierte en embeddings.
- Un documento de la base de conocimiento lo acota `MAX_UPLOAD_SIZE_MB` (por
  defecto: **100 MiB**).
- El cuerpo entero de la petición está acotado por encima de ambos, en el mayor
  de los dos más un margen para multipart, así que subir cualquiera de los dos
  techos sube ese con él.
- El límite se aplica en el servidor tras leer el contenido del archivo. La
  comprobación propia del navegador lee el mismo `CHAT_MAX_UPLOAD_SIZE_MB` del
  entorno del contenedor del frontend, así que a los dos contenedores hay que
  darles un solo valor: demasiado alto y el campo de redacción acepta un archivo
  que la API rechaza, demasiado bajo y rechaza uno que la API aceptaría.

### Almacenamiento { #storage }

Todo archivo subido — un adjunto del chat, un avatar, la marca del despliegue, el
original de un documento de la base de conocimiento — pasa por un único backend de
almacenamiento, elegido con `FILE_STORAGE_BACKEND` en el momento del despliegue y
nunca por organización. Sea cual sea, una fila registra la misma **ruta de
almacenamiento**: `{owner}/{uuid}_{filename}`.

`local`, el valor por defecto, los escribe bajo `MEDIA_DIR`:

```
media/
  {user_id}/
    a1b2c3d4e5f6_document.pdf
    f6e5d4c3b2a1_screenshot.png
    ...
```

`s3` escribe esas mismas rutas como claves de objeto en un bucket compatible con
S3, bajo `FILE_STORAGE_S3_PREFIX`, y pide al almacén que cifre cada una de ellas
— SSE-S3 por defecto, SSE-KMS con una clave que nombra el despliegue. Los ajustes
están en la [configuración](configuration.md#uploaded-files-at-rest).

Con almacenamiento local, API y worker todavía deben compartir
`MEDIA_DIR/_rag_tmp` para la ingesta de la base de conocimiento. Con S3, cada
ejecución del worker descarga su propia copia del objeto y la elimina al terminar,
fallar el parser o cancelarse. Los pods no comparten un volumen temporal de la
API; consulta [despliegue Kubernetes](kubernetes.md). Un hijo matado puede dejar
una copia temporal hasta reemplazar el pod.

!!! info "Qué backend ejecutar, y qué le pide cada uno"

    El local es la respuesta honesta para un solo host: cifre el volumen y los
    archivos quedan tan protegidos como el disco. Deja de serlo en la segunda
    réplica de la API — dos contenedores, dos discos, y un archivo subido a uno es
    un 404 en el otro — y cuando un cliente quiere sus archivos bajo una clave que
    él controla.

    Cambiar de backend no mueve lo que el otro ya tiene, y aquí nada lo migra. Es
    una decisión que se toma al montar el despliegue; un cambio posterior exige
    copiar los archivos a mano, y las rutas son iguales en ambos lados, así que
    basta con una copia.

    Los workspaces de los agents no están en ninguno de los dos backends. Un
    workspace `state` vive en esta base de datos y uno `docker` en el
    almacenamiento del host de la sandbox, así que un almacén de objetos no cambia
    dónde están — véase [la sandbox](sandbox.md).

`agenticos cmd doctor` indica qué backend usa un despliegue en marcha y si el
cifrado está activo.

### Adjuntos de correo en un workflow { #mail-attachments-in-a-workflow }

Un [workflow](workflows.md#from-an-email) iniciado por un mensaje de Gmail o de
Outlook guarda sus adjuntos como archivos de ese run, dentro del run y nunca en el
sondeo que leyó el buzón. Siguen la lista de tipos de archivo permitidos y el límite
de tamaño de subida del chat: de los adjuntos que lista un buzón solo se consideran
los 10 primeros por mensaje, y 25 MiB por mensaje. Uno que se deja fuera se lista
con el motivo, y una ejecución de prueba no descarga nada.

Un `.zip` o `.tar.gz`
se deja fuera como `type_not_allowed`: un chat comprueba un archivo comprimido
miembro a miembro antes de descomprimirlo (ver
[Archivos comprimidos](#archives)), y nada comprueba uno que recibe un workflow.

Un archivo HTML en un workflow, como una página guardada o un adjunto, lo lee
[`html.parse`](reference/workflow-nodes.md#html-parse), no `text.extract`, que lee
documentos y devolvería el marcado como texto.

### El modelo ChatFile { #chatfile-model }

El modelo de base de datos `ChatFile` registra los archivos subidos:

| Campo | Tipo | Descripción |
|-------|------|-------------|
| `id` | UUID | Clave primaria |
| `user_id` | UUID/FK | Propietario (se usa para el control de acceso) |
| `filename` | String | Nombre original del archivo |
| `mime_type` | String | Tipo MIME resuelto (canónico) — un `.tiff` con `application/octet-stream` se guarda como `image/tiff`, de modo que la descarga y la conversión en línea leen un único campo fiable. Las filas subidas antes de FA-013 conservan su tipo declarado; los lectores toleran ambos. |
| `size` | Integer | Tamaño del archivo en bytes |
| `storage_path` | String | Ruta relativa en el almacenamiento |
| `organizational_unit` | A qué parte de la organización pertenece este documento — de la subida, o heredado de la fuente de sincronización. `null` si nadie lo archivó |
| `file_type` | String | Tipo clasificado: `image`, `pdf`, `docx`, `spreadsheet`, `document`, `presentation`, `email`, `text` |
| `parsed_content` | Text | Texto extraído (NULL para imágenes) |
| `message_id` | UUID/FK | Mensaje enlazado (se fija al enviar el mensaje) |
| `created_at` | DateTime | Momento de la subida |

### Propiedad y acceso { #ownership-access }

- Solo el propietario del archivo puede descargar sus archivos (`GET /files/{id}`).
- El método `FileUploadService.get_user_file()` compara `chat_file.user_id` con el
  ID del usuario que hace la petición. Devuelve `NotFoundError` si no coinciden.
- **La propiedad es toda la regla, y nada la amplía.** Ningún permiso, ningún rol
  de organización y ningún grant llega al archivo de chat de otra persona por
  esta API — a diferencia de una colección, que un grant sí puede abrir. La
  comparación es contra `user_id` y no hay una segunda rama que cubra un caso más
  amplio.
- **El paso de enlazado sigue la misma regla.** Un mensaje adjunta únicamente los
  archivos *sin enlazar* del propio remitente: un id que nombra el archivo de
  otro usuario, o uno que ya está en un mensaje, se rechaza en lugar de aplicarse
  en silencio — así que un turno no puede ni mostrar el nombre de archivo de un
  desconocido ni arrancar un adjunto del mensaje del que ya cuelga.

## Ingesta de documentos RAG { #rag-document-ingestion }

En **Documentos**, abre el menú de nombre, analizador o estado para filtrar u ordenar toda la base de conocimiento. Puedes combinar parte del nombre con un analizador y un estado. El filtro de descripciones de imágenes pendientes muestra los archivos procesados con imágenes que puedes volver a describir. Selecciona de nuevo el mismo orden para ver primero los archivos más recientes.

En [Activity → Ejecuciones → RAG y resúmenes](console.md#activity), cada lote de fragmentos enviado al modelo de embeddings aparece como una solicitud. Cada descripción de imagen y cada página enviada al analizador visual tienen su propia fila. Una descripción en caché no genera una nueva llamada al modelo. La vista muestra el consumo que comunica el proveedor. La facturación sigue usando los registros de ejecución e indexación.

Cuando se ingieren documentos en la base de conocimiento RAG (por CLI o por API),
una pipeline distinta se encarga del parseo, la fragmentación y los embeddings.

### El flujo de ingesta { #ingestion-flow }

```mermaid
flowchart TD
    I["Input<br/>a path (CLI) or an upload (API)"] --> P["Parse<br/><code>DocumentProcessor</code> picks a parser by type"]
    P --> C["Chunk<br/>size, overlap and strategy are configurable"]
    C --> E["Embed<br/>through the collection's provider"]
    E --> S["Store<br/>vectors in <code>rag_&lt;collection&gt;</code>"]
    S --> T["Track<br/>a <code>RAGDocument</code> row carries the status"]
```

!!! note "Por la API el orden es el contrario"

    La fila `RAGDocument` se escribe **primero** y los cuatro pasos intermedios
    se ejecutan en una tarea en segundo plano con una sesión propia - por eso una
    subida responde `202 {"status": "processing"}` en vez de esperar.

Las primeras escrituras simultáneas en una misma colección esperan a que
su tabla e índices se creen en una sola transacción. Si la creación falla,
la transacción se revierte y una escritura en espera puede crear la tabla.

Hay dos direcciones a las que puede llegar una subida —
`POST /rag/collections/{name}/ingest` y `POST /kb/{kb_id}/documents` — y las dos
responden **202** con el mismo `RAGIngestResponse`, con todos sus campos,
`"document_id": null` incluido. El id del documento en el almacén de vectores no
existe hasta que el worker lo ha indexado.

Una de las dos omitía la clave en lugar de enviarla nula, así que un cliente que
normalizara la respuesta recibía una forma distinta de cada una
([#560](https://github.com/vstorm-co/agenticos/issues/560)).

**Espera a `complete`, no a los vectores.** `GET /rag/collections/{name}/info`
deriva `indexing_status` de los documentos registrados de la colección:
`indexing` mientras alguno siga en `processing` - en cola o en ingesta - y
`complete` cuando ya no queda ninguno. `processing_count`, `indexed_count` y
`failed_count` indican cuántos documentos hay en cada estado. Un documento
fallido está en un estado final, así que no mantiene la colección en
`indexing`; aparece en `failed_count`. El campo era antes la constante
`complete`, y `total_vectors` crece mientras el worker procesa un lote, así que
un script que esperara cualquiera de los dos consultaba una colección a medio
construir ([#2486](https://github.com/vstorm-co/agenticos/issues/2486)).
`GET /kb/{kb_id}/ingestion` responde lo mismo para una base de conocimiento y
cuenta los documentos que lista su página, no todo lo que hay bajo su nombre de
colección, que otra base puede compartir; la página de la base de conocimiento
muestra ese estado junto al número de documentos. Un documento que se queda en
`processing` mantiene ambas respuestas en `indexing` hasta que se elimine o, si
es un documento sincronizado, hasta que su fuente vuelva a sincronizarse.

!!! danger "La tarea se inicia después de que la transacción de la petición haga commit"

    Se entrega con `spawn_after_commit`, **no** con `spawn`, y la inicia la
    propia sesión una vez que la fila es duradera.

    Despachada antes, buscaría el documento por id, no encontraría nada y se
    detendría — dejando para siempre en `processing` la subida que ya había
    confirmado
    ([#417](https://github.com/vstorm-co/agenticos/issues/417)).

Lo mismo vale para una sincronización: la fila `SyncLog` existe antes que su
flow. Consulta
[Despachar trabajo en segundo plano desde una petición](architecture.md#dispatching-background-work-from-a-request).

**Cada flow construye su propio engine para el almacén de vectores, y lo
descarta junto con el trabajo del flow.**

**Un solo bucle es dueño de los pools del proceso, y todo lo demás se conecta
sin pool.** El lifespan de la API los reclama al arrancar: atiende cada
petición y los descarta al apagarse, así que es el único bucle cuyas conexiones
pueden cachear. El worker los reclama igual para su único bucle, y cada proceso
hijo de ingesta para el suyo. Fuera del bucle dueño `get_db_context` se comporta
como `get_worker_db_context` — el `worker_engine` sin pool del proceso, una
conexión propia por sesión, cerrada al final — porque se llega a él desde los bucles de canal y desde el
resolvedor de embeddings de un agent, cada uno en un bucle propio
([#1079](https://github.com/vstorm-co/agenticos/issues/1079)).

La búsqueda de conocimiento de un agent sigue la misma regla para su almacén de
vectores: el almacén del proceso en el bucle propietario, y `agent_vector_engine`
— sin pool — en cualquier otro sitio. Es el único llamante de vectores que no
puede saber en qué bucle está, y su almacén de recuperación se cachea durante
toda la vida del proceso, así que un almacén con pool compartido entre dos bucles
de un worker le entrega al segundo una conexión que abrió el primero. Conservar
el pool para la API es lo que acota esto: `NullPool` abre una conexión por
checkout y no limita nada, mientras que el pool hace cola en
`DB_POOL_SIZE + DB_MAX_OVERFLOW`.

### Analizar antes de indexar { #parse-before-indexing }

Los archivos añadidos en la página de una base de conocimiento se guardan
primero y se abren en una vista previa de la subida. **Analizar** ejecuta el
analizador y la división de la colección sin generar embeddings, y la vista
previa muestra cada archivo junto a lo que resultó de él, fragmento a fragmento
numerado. **Indexar** envía el lote; cerrar la vista previa deja los archivos
guardados, para indexarlos más tarde desde la lista de documentos.

Abrir un documento desde la lista abre la misma ventana para ese único archivo,
así que un archivo se lee igual antes de indexarse y después: un documento
indexado muestra los fragmentos que guarda su índice junto al original, con
**JSON** para los propios registros, y uno guardado todavía puede analizarse e
indexarse allí. El texto analizado importado sin su archivo muestra solo el
texto y sus registros.

La pestaña **Buscar** de una base de conocimiento le hace una pregunta como la
busca un agente vinculado a ella: los diez fragmentos más cercanos, cada uno con
su archivo, página y puntuación, y las palabras de la consulta marcadas. Elegir
el archivo de un resultado abre ese documento.

El original de un PDF se muestra como sus páginas, dibujadas por la API, en
lugar de en el visor de PDF del navegador, para que ambos lados se desplacen
juntos: desplazar uno lleva al otro al mismo punto de la misma página. Cada
imagen que encontró el analizador aparece enmarcada en su página: con borde
discontinuo y un reloj cuando un modelo la describe al indexar, y en gris cuando
es demasiado pequeña para leerla. Una página escaneada que el OCR de PyMuPDF deja
al modelo aparece enmarcada entera.

La vista previa no envía nada a un modelo, así que elegir un modelo que no lee
imágenes no detiene el análisis. Donde irá la descripción de una imagen, el
texto analizado muestra la imagen recortada de su página y el modelo que la
describirá, y una nota sobre el texto cuenta las imágenes y páginas escaneadas
que esperan a la indexación. Las imágenes que ningún fragmento menciona se
listan sobre su página con el motivo. Mientras la colección no describe
imágenes, la vista previa lo dice y ofrece **Abrir ajustes** a quien puede
editar la colección.

Por la API, `POST /kb/{kb_id}/documents?index=false` guarda el archivo como
`stored` y no encola nada. `POST /rag/documents/{doc_id}/parse` responde 202 y
encola un trabajo `parse-document`, que escribe la instantánea del texto
analizado que sirve `GET /kb/{kb_id}/documents/{doc_id}/parsed`. El
`parse_state` del documento vale `parsing`, `parsed` o `failed`;
`GET /kb/{kb_id}/documents/{doc_id}` devuelve esa única fila para consultarla.
`POST /rag/documents/{doc_id}/retry` lo indexa.

La instantánea también incluye `describes_pictures`, `image_model` y `pictures`:
cada imagen que encontró el análisis, con su página, su rectángulo en la página
y su `fate`: `pending` para una que un modelo lee al indexar el documento,
`too_small` para una demasiado pequeña para leerla. `scan` marca una página
entera sin capa de texto, que queda para el OCR del modelo. Las páginas de un
PDF, con sus medidas, las lista `GET /kb/{kb_id}/documents/{doc_id}/pages`, y
`GET /kb/{kb_id}/documents/{doc_id}/pages/{page_num}?width=` devuelve una página
como JPEG de 200 a 2000 píxeles de ancho.

Indexar vuelve a analizar el archivo, y solo entonces las imágenes y las páginas
escaneadas van al modelo de la colección. LlamaParse y Docling cobran ambos
análisis. Los fragmentos de la vista previa guardan el lugar de una imagen en vez
de su descripción, así que los fragmentos que guarda la indexación pueden
cortarse en otros puntos.

### Formatos admitidos { #supported-formats }

`.txt` y `.md` los lee el lector de texto integrado sea cual sea el parser de la
colección. Cualquier otro formato va al parser de la colección, y el conjunto lo
sigue. Un `.docx` va al parser cuando lee Word y, si no, al lector de Word
integrado, que conserva títulos, tablas (como tablas markdown) e hipervínculos a
direcciones web (como enlaces markdown) en el orden del documento:

| Parser | Lee además | Necesita |
|--------|-----------|-------|
| PyMuPDF | `.pdf`; `.docx` mediante el lector de Word integrado | nada |
| LiteParse | `.pdf`, `.docx`; imágenes (`.png`, `.jpg`, `.tiff`, `.svg`, …); formatos ofimáticos (`.xlsx`, `.pptx`, `.odt`, `.csv`, `.rtf`, …) | LibreOffice **para `.docx` y el resto de formatos ofimáticos** — las imágenes se convierten de forma nativa |
| LlamaParse | `.pdf`, `.docx`, `.pptx`, `.xlsx`, `.csv`, `.rtf`, `.epub`, `.html`, imágenes | Una clave de LlamaParse en el vault de la organización, nombrada por la colección (`llamaparse_secret_id`). No hay clave de deployment |
| Docling | `.pdf`, `.docx`, `.pptx`, `.xlsx`, `.html`, `.htm`, `.csv`; imágenes (`.png`, `.jpg`, `.jpeg`, `.tif`, `.tiff`, `.bmp`, `.webp`) | Un Docling Serve registrado como conexión de servicio, nombrado por la colección (`parser_connection_id`) |
| Modelo de visión | `.pdf`; imágenes (`.png`, `.jpg`, `.jpeg`, `.webp`, `.gif`, `.bmp`, `.tif`, `.tiff`); formatos de oficina paginados (`.docx`, `.pptx`, `.odt`, `.odp`, …) una vez que LibreOffice los convierte en PDF | Un modelo de visión tras una API compatible con OpenAI, registrado como conexión de servicio y nombrado por la colección |
| Servidor Markdown | Los formatos de Docling, los formatos de oficina paginados, `.xls`, `.ods`, `.gif`, `.epub`; el servidor rechaza lo que no lee | Un servidor que cumple el [contrato Markdown](#markdown-http), registrado como conexión de servicio y nombrado por la colección |

Un `.docx`, `.pptx` o `.xlsx` se comprueba en busca de un archivo demasiado grande
o malformado antes de que lo reciba ningún parser, con los límites de archivo del
chat (`CHAT_ARCHIVE_MAX_MEMBERS`, `CHAT_ARCHIVE_MEMBER_MAX_BYTES`,
`CHAT_ARCHIVE_TOTAL_MAX_BYTES`). Un `.pptx` o `.xlsx` muy grande por encima de ellos
se rechaza ahora al parsear también con LiteParse y LlamaParse.

El Dockerfile del backend instala LibreOffice y Tesseract, así que los formatos
ofimáticos y el OCR funcionan de serie en un contenedor. Si ejecutas el backend
fuera de Docker, una subida ofimática a una colección con LiteParse se rechaza
con un mensaje que nombra LibreOffice en vez de fallar durante la conversión.

`GET /api/v1/rag/supported-formats?parser=liteparse` responde para un parser.
Estos conjuntos son lo que `DocumentProcessor` puede enrutar de verdad — fijados
por `backend/tests/test_supported_formats.py`, porque antes eran aspiracionales:
un `.xlsx` se aceptaba, se almacenaba, recibía una fila de documento y se
despachaba, y luego moría en un worker como "Unsupported file type".

### Elección de parser (RAG) { #parser-selection-rag }

Por colección, en `/rag`, y se puede sobrescribir por subida — no es una variable
de entorno. Se guarda en `knowledge_bases.ingestion_config`.

| Parser | Mejor para |
|--------|----------|
| PyMuPDF (por defecto) | Procesamiento local rápido, documentos con mucho texto |
| LiteParse | Local, sin clave, consciente del diseño; lee formatos ofimáticos e imágenes; salida en markdown |
| LlamaParse | Diseños complejos y PDF escaneados; en la nube, facturado por página |
| Docling | Diseño, tablas y páginas conservados con fidelidad, con OCR, en un Docling Serve que ejecutas tú; lee también Word, Excel, PowerPoint, HTML e imágenes |
| Modelo de visión | Escaneos, escritura a mano, artículos a dos columnas y PDF con la capa de texto rota: un modelo como dots.ocr, olmOCR o un Qwen-VL lee cada página como imagen |
| Servidor Markdown | Un parser que ya ejecutas (MinerU, Marker, uno propio) tras un contrato pequeño |

### Opciones de PyMuPDF { #pymupdf-options }

| Ajuste | Por defecto | Notas |
|---------|---------|-------|
| `pymupdf_output_format` | `markdown` | `markdown` escribe cada tabla como tabla markdown en el lugar donde está en la página, con su primera fila como encabezado y las líneas dentro de una celda unidas con `<br>`; una línea de texto plano que se leería como markdown (`# 3`, `1. Step`, `- note`, un `\|` inicial) se escapa con una barra invertida. `text` conserva la salida anterior: solo bloques de texto, sin tablas. |
| `pymupdf_remove_headers_footers` | `true` | Elimina los encabezados y pies de página repetidos según la regla de abajo. `false` conserva todas las líneas. |

Una colección creada antes de este ajuste lee `markdown` en su próxima ingesta.
Elige `text` para conservar la salida anterior. PyMuPDF solo encuentra tablas con
líneas de borde; una tabla sin bordes sigue siendo texto, y su buscador de tablas
puede fundir una fila de encabezado o una fila partida en una sola celda.

Una celda rellenada dos veces con el mismo color, como Word exporta una celda
sombreada, se busca como una sola celda, así que su relleno no añade columnas. Una
tabla escribe cada carácter de sus celdas una sola vez: un bloque de texto que cruza
dos tablas conserva solo sus líneas fuera de sus celdas, colocadas antes de la
primera tabla que quede por debajo de ellas o, si no, después de la última.

PyMuPDF y LiteParse encuentran los encabezados y pies de página repetidos de la
misma manera, línea a línea, en documentos de tres páginas o más. Una línea es
candidata cuando empieza en el 15 % superior o inferior de su página. Varias líneas
son la misma línea repetida cuando su texto es igual o solo difiere en el número de
su propia página: la etiqueta de página que declara el PDF o, si no, la posición de
la página más un desplazamiento fijo.

Así, `Spring Forum 2026 – page 3` se repite, pero `Day 1 – 13 May` sobre `Day 2 – 14
May` no, porque cambian dos números. Una línea se repite cuando está en al menos el
70 % de las páginas con texto, o de las impares o las pares, para los encabezados
alternos de un libro.

En cada página, las líneas repetidas se quitan desde el borde hacia dentro y la
primera línea propia de la página detiene el proceso, así que una línea de sección
repetida bajo un encabezado que cambia en cada página se conserva. La primera página
en la que está una línea repetida la conserva, de modo que un nombre que solo lleva
un encabezado queda una vez en el documento; una línea que solo es el número de
página desaparece de todas las páginas.

PyMuPDF deja una página girada como está; LiteParse la lee como se muestra y la
regla se aplica. Una línea de LiteParse solo se quita donde coincide palabra por
palabra con el principio o el final de su página; si no, se queda.

#### Qué lee PyMuPDF del texto de una página { #what-pymupdf-reads-from-a-pages-text }

PyMuPDF escribe la estructura que un PDF declara sobre su texto, nunca una estructura
adivinada por el aspecto del texto:

- **Encabezados** (solo `markdown`): vienen de lo que el PDF dice de sí mismo. Un
  PDF etiquetado, como los que exportan Word, LibreOffice y Chrome, nombra sus
  encabezados en su árbol de estructura (`H1` a `H6`), y esas líneas pasan a ser
  encabezados de su nivel. Un PDF cuyo árbol no nombra ningún encabezado usa su
  esquema, sus marcadores: una entrada se convierte en un encabezado `#` de su
  nivel en la línea a la que apunta, cuando esa línea contiene su título. Un PDF sin
  ninguno de los dos no tiene encabezados; los tamaños de letra no se usan para
  adivinarlos.
- **Énfasis** (solo `markdown`): el texto en negrita y cursiva se escribe
  `**negrita**` y `*cursiva*`, y el texto bajo una anotación de resaltado
  `==resaltado==`.
- **Color** (solo `markdown`): el texto impreso en un rojo o naranja intenso es un
  aviso, `**⚠ Contains peanuts**`. El texto azul, gris o pálido no lo es, así que
  los títulos azules de Word se quedan como están. Un rectángulo claro y de color
  marcado relleno detrás de una línea, como dibujan un resaltado Pages y el `<mark>`
  de una página web, es `==resaltado==`; un párrafo o un bloque de código
  sombreado es más alto que una línea y no lo es, y las celdas sombreadas de una
  tabla se quedan en la tabla.
- **Listas**: una línea que empieza con un símbolo de viñeta, o con un pequeño
  disco, círculo o cuadrado dibujado justo antes, como Chrome imprime una lista, es
  un elemento de lista, `- ` en `markdown` y `• ` en `text`. Incluye la `o` en
  Courier con la que Word marca el segundo nivel y las viñetas Wingdings y Symbol
  que usa por debajo, esté la viñeta separada del texto o en la misma línea. Las
  líneas numeradas `1.` o `1)` son una lista numerada cuando la página numera una
  línea uno antes o uno después en la misma columna; una sola línea que solo empieza
  con un número se queda como texto. Un elemento cuya viñeta o número está más a la
  derecha que el del elemento de arriba se anida bajo él, con la sangría del ancho
  del marcador de su padre; una línea de otro texto entre dos listas empieza los
  niveles de nuevo. Las viñetas dibujadas se leen donde se leen los dibujos de la
  página: en la salida `markdown` o con las imágenes activadas.
- **Notas al pie**: una nota a la que enlaza su referencia pasa justo después del
  párrafo que la cita, como `[^1]` y `[^1]: nota` en `markdown` y `[1]` en `text`.
  Las exportaciones de Word no llevan esos enlaces, así que sus notas se quedan
  donde están.
- **Fuentes Symbol**: el texto en Symbol u OpenSymbol, como letras griegas y µ
  escritas por Word o LibreOffice, se lee como los caracteres que muestra la página
  en lugar de letras latinas o códigos ilegibles.
- **Las ligaduras** se leen como sus letras: `ﬂoor` es `floor` y `Konﬁguration` es
  `Konfiguration`, así que una búsqueda de la palabra las encuentra. `ß`, las
  diéresis y `œ` son letras, no ligaduras, y se quedan.
- **El texto dibujado dos veces** en el mismo sitio, como algunas herramientas
  simulan la negrita o una sombra, se lee una vez. Las mismas palabras en otro
  lugar de la página se quedan.
- **Caracteres invisibles**: los espacios de ancho cero, los unidores de palabras,
  las marcas de orden de bytes y los guiones suaves dentro de una palabra se
  omiten, así que la palabra se encuentra tal como se escribe. Los unidores y no
  unidores de ancho cero se quedan, porque el persa y los emoji se escriben con
  ellos. Un espacio que no avanza la posición de escritura, como algunos
  generadores de PDF dibujan un espacio de ancho cero, tampoco separa la palabra.
- **Separación silábica**: una palabra que la composición partió al final de una
  línea con un guion (U+2010, como lo imprimen Chrome y Word) o un guion suave
  vuelve a ser una palabra cuando la línea siguiente empieza en minúscula. Un `-`
  simple en ese sitio suele ser parte de la palabra (`self-service`) y se queda.
- **Espaciado entre letras**: un encabezado en mayúsculas espaciadas,
  `Q U A R T E R L Y`, se lee `QUARTERLY`. Cuentan cuatro o más letras sueltas
  seguidas, a no más de 0,6 em; un hueco más ancho entre ellas separa dos
  palabras.
- **Orden de dibujo**: una página que el archivo dibuja en otro orden que el de
  lectura, la última línea primero o cada palabra por separado, se lee de arriba
  abajo. Las palabras de una misma línea base que se continúan pasan a ser una
  línea, y las líneas y los bloques que suben en una columna se ordenan desde
  arriba. Una página dibujada en orden de lectura salvo un bloque conserva su
  orden, y las columnas el suyo.
- **Los enlaces web** (solo `markdown`) se escriben `[texto](url)` sobre los
  caracteres cuyo centro cae en el área del enlace, y un enlace partido en dos
  líneas es un solo enlace. Solo se escriben las direcciones que permite la
  [regla de enlaces](#links-in-indexed-text); cualquier otro enlace conserva su
  texto. Un enlace dentro de una tabla o un encabezado conserva solo su texto. La
  salida `text` conserva las palabras sin la dirección.
- **Un límite al emparejar**: emparejar las marcas anteriores (encabezados,
  enlaces, notas, viñetas, resaltados) con las líneas de una página cuesta más o
  menos su producto, así que una página dedica a ello como mucho un millón de
  comparaciones. Un tipo de marca que llevaría la página más allá, como miles de
  encabezados etiquetados en una sola página, no se empareja allí, y sus líneas se
  leen como texto normal.

### Opciones de LiteParse { #liteparse-options }

| Ajuste | Por defecto | Notas |
|---------|---------|-------|
| `liteparse_output_format` | `markdown` | Reconstruye encabezados, tablas y listas — aquello por lo que corta la estrategia de fragmentación `markdown`. Una celda de tabla escrita en varias líneas las conserva, unidas con `<br>`, cuando sus líneas contienen exactamente el texto de la celda; una celda sin bordes cuyo recuadro no alcanza una línea partida conserva la única línea de LiteParse. Una columna vacía de una tabla sin bordes desaparece, y un encabezado que LiteParse puso en una columna aparte de sus valores vuelve a unirse a ellos; solo se une un encabezado sobre nada junto a valores sin encabezado, así que el debe y el haber de una tabla dispersa siguen siendo dos columnas. `text` conserva la rejilla espacial. |
| `liteparse_remove_headers_footers` | `true` | Elimina los encabezados y pies de página repetidos según la misma regla. Nunca se usa la eliminación propia de LiteParse: también quita líneas del cuerpo cerca de la parte superior de la página. `false` conserva todas las líneas. |
| `auto_ocr` | `true` | Ejecuta la comprobación barata de capa de texto de LiteParse por documento y aplica OCR solo a lo que lo necesita. El OCR domina el coste de un parseo. |
| `ocr_language` | `eng` | Códigos de Tesseract — tres letras, unidos con `+` para varios (`eng+pol`). Un idioma sin su paquete instalado no lee nada; añade `tesseract-ocr-<lang>` al Dockerfile. Los paquetes se leen donde apunta `TESSDATA_PREFIX` o, si no, de la carpeta de apt o de Homebrew; LiteParse nunca descarga ninguno, así que el OCR funciona sin acceso a internet. |
| `liteparse_dpi` | `150` | Más alto lee escaneos tenues, más lento. |
| `max_pages` | `1000` | El ajuste que acota el coste de un documento; `parse_timeout_seconds` solo acota la espera. |

En la salida `markdown`, los enlaces web de un PDF se escriben `[texto](url)` sobre
las palabras que cubren. No se usa la salida de enlaces propia de LiteParse: pierde
algunos enlaces y pone otros en la línea de encima de la que cubren. Los enlaces
salen en cambio de las anotaciones de enlace de la página, con la misma regla que
PyMuPDF: una palabra pertenece a un enlace cuando su centro cae en el área del enlace.

Un párrafo solo cambia donde sus palabras coinciden exactamente con su texto, así que
uno que no se puede emparejar conserva su texto sin enlaces. Un punto o una coma
después de un enlace quedan fuera de él, como GitHub termina un autoenlace. Solo se
escriben las direcciones que permite la [regla de enlaces](#links-in-indexed-text).
Los enlaces en tablas no se escriben. Una página cuyas palabras y enlaces (o
resaltados) necesitarían más de un millón de comparaciones para emparejarse no
recibe ninguno de los dos, y la búsqueda de párrafos que marcar termina tras
20 millones de caracteres, así que una página manipulada no puede detener el análisis.

Los avisos y los resaltados siguen la regla de PyMuPDF, a partir de lo que LiteParse
registra de la página: una línea que leyó en rojo o naranja es `**⚠ …**`, y las
palabras sobre el relleno de un marcador son `==…==`. LiteParse da a una línea el
color de su primer carácter, así que una frase de color dentro de una línea negra
no se marca.

Una página girada por su `/Rotate`, un cuarto o media vuelta, se lee como se
muestra; LiteParse por sí solo la lee como está guardada, con las líneas al revés
o las palabras en columnas. LiteParse escribe el texto sobre una línea, como el
borde de una celda de tabla, como `<u>`; no se escribe ningún subrayado, igual que
PyMuPDF no escribe ninguno.

En un PDF etiquetado, los encabezados del árbol de estructura sustituyen a los que
LiteParse juzga por el tamaño y el grosor de la letra: una línea que el árbol nombra
como encabezado toma el nivel del árbol, y una línea de encabezado que el árbol no
nombra pasa a ser un párrafo. Un PDF cuyo árbol no nombra ningún encabezado conserva
los encabezados de LiteParse.

Límites conocidos de LiteParse que registra el [corpus de PDF](testing.md#the-pdf-corpus),
cada uno de la propia salida del motor: el texto en una fuente Symbol (µ, α, Ω, °)
se queda como códigos de uso privado; dos tablas una al lado de otra se leen como
una; la última columna de una tabla sin bordes puede moverse debajo del texto que
la sigue; un elemento de lista de segundo nivel se escribe en la línea, después de
su padre; una página que solo es una imagen no da ninguna imagen con el OCR
desactivado, así que un escaneo leído así se rechaza; y una exportación de Chrome
puede recibir etiquetas `<sup>` sobrantes alrededor de palabras.

El [benchmark de análisis](parsing-eval.md) registra más: una página nacida
digital con una copia OCR invisible de su texto encima se lee dos veces, y dos
columnas que interrumpe una tabla se leen a través de la tabla en desorden.

### Opciones de Docling { #docling-options }

Docling es un conversor de documentos que alojas tú ([Docling Serve](https://docling-project.github.io/docling/usage/api_server/)).
Una colección que lo elige nombra una **conexión de Docling**: una conexión de
servicio del tipo *Parser de documentos*, con la dirección del servidor (normalmente en tu
propia red; la plataforma no la limita a direcciones privadas) y, cuando el servidor la pide, una clave del vault (propósito
`docling`, enviada como `X-Api-Key`). Una conexión de todo el deployment no
guarda clave. La conexión es de la colección, así que una anulación al subir
puede cambiar las opciones de abajo, pero no puede elegir Docling para una
colección sin conexión; esa subida se rechaza de inmediato.

Elegir una nueva conexión de Docling con clave, también en una asignación de importación, requiere `connections:view`. Editar otras opciones conservando la misma conexión y subir archivos a una colección accesible no requiere este permiso adicional.

**Probar** en el formulario de la conexión comprueba que la dirección responde
como un Docling Serve y que la clave se acepta, sin convertir nada. Informa de la
versión del servidor o de «clave rechazada», «este servidor requiere una clave»,
«nada respondió» o «no es Docling Serve». Nunca bloquea el guardado: cambiar de
parser no mueve ningún espacio vectorial.

| Ajuste | Por defecto | Notas |
|---------|---------|-------|
| `parser_connection_id` | ninguna | Obligatorio mientras el parser sea Docling. Debe ser una conexión *Parser de documentos* activa de estilo Docling que la organización pueda usar. Antes `docling_connection_id`; la migración 0429 lo renombró en las colecciones y documentos guardados. |
| `ocr` | `false` | Activa el OCR de Docling. Con él apagado, un PDF escaneado no tiene texto y la subida se rechaza con «activa el OCR». |
| `auto_ocr` | `true` | Activado: OCR solo de las zonas de mapa de bits de una página. Desactivado: OCR de cada página. |
| `docling_ocr_languages` | vacío | Hasta ocho códigos de dos letras (`de`, `en`). Docling rechaza los códigos de tres letras de Tesseract, por eso es un campo aparte de `ocr_language`. Vacío usa el valor por defecto del motor. |
| `docling_ocr_preset` | `auto` | `auto`, `easyocr`, `rapidocr` o `tesseract`. Texto libre, porque Docling anuncia motores que el servidor puede no tener instalados. |
| `docling_table_mode` | `accurate` | Reconstrucción de tablas rápida (`fast`) o precisa (`accurate`). |
| `max_pages` | `1000` | Páginas convertidas, desde la página 1. |
| `parse_timeout_seconds` | `600` | Cuánto espera la plataforma por un documento, como máximo 3000 segundos, para que el rechazo llegue antes del límite de una hora del propio trabajo. |

Los fragmentos conservan sus números de página: el markdown de Docling se divide
por páginas y el divisor, el tamaño de fragmento y el solapamiento de la
colección se aplican a cada página como con los demás parsers. Un `.docx` no
tiene páginas y se lee como la página 1; las citas tratan `.docx` como sin
paginar con cualquier parser.

Un documento se rechaza, con un mensaje que nunca cita al servidor, cuando
Docling informa de una conversión fallida o parcialmente fallida, cuando termina
con un error interno (su propio registro tiene la causa; revisa los idiomas de OCR
y el preajuste), cuando la clave se rechaza o cuando no terminó a tiempo.

Una conversión que sigue en marcha cuando la plataforma se rinde **no** se cancela —
Docling no tiene cancelación— y Reintentar recoge su resultado en lugar de
enviar una segunda conversión. Lo mismo vale para el reinicio de un worker o un
reintento de la cola. Si el propio servidor de Docling se reinició, olvidó la
tarea y el siguiente intento la envía de nuevo.

Docling recibe el mismo límite de
tiempo, así que una conversión que de verdad seguía en marcha cuando la
plataforma dejó de esperar suele haber agotado su tiempo también, y Reintentar
nombra entonces las páginas que no terminó; subir el límite antes de Reintentar
inicia una conversión nueva. Un fallo después del parseo (embedding, indexado) se
reintenta con una conversión nueva, porque la terminada ya se recogió.

Probado con Docling Serve 1.39.0. Un servidor más antiguo no puede nombrar las
páginas fallidas, y los preajustes de OCR ofrecidos no se comprueban contra lo
instalado.

### Opciones del modelo de visión { #vision-model-options }

Un modelo de documentos como [dots.ocr](https://github.com/rednote-hilab/dots.ocr),
[olmOCR](https://github.com/allenai/olmocr) o un Qwen-VL, servido tras una API
compatible con OpenAI (vLLM, SGLang, Ollama), lee una página a partir de su
imagen. Nunca mira la capa de texto, así que un mapa de fuentes ausente o una
capa de OCR antigua no pueden confundirlo. La plataforma dibuja cada página, la
envía con el prompt a `POST {dirección}/chat/completions`, cuatro páginas a la
vez, y guarda la respuesta como el Markdown de esa página, de modo que los
fragmentos conservan sus números de página. Un archivo de Word o PowerPoint se
convierte primero en PDF con LibreOffice.

La conexión es un *Parser de documentos* de estilo **Modelo de visión
(compatible con OpenAI)**: la dirección con `/v1`, el **modelo** tal como lo
nombra el servidor y, cuando el servidor la pide, una clave del Vault con
propósito `openai_compatible`, enviada como `Authorization: Bearer`. **Probar**
lee `/models` del servidor e informa «el servidor no ofrece este modelo» cuando
el nombre no está.

| Ajuste | Predeterminado | Notas |
|---------|---------|-------|
| `parser_connection_id` | ninguna | Obligatorio. Una conexión *Parser de documentos* activa de estilo visión. |
| `vision_prompt` | vacío | Lo que se pide al modelo para cada página, hasta 4000 caracteres. Vacío usa el prompt integrado, que pide Markdown con tablas, fórmulas en LaTeX y sin encabezados repetidos. Un modelo entrenado con un prompt propio (dots.ocr, olmOCR) lee mejor con ese. |
| `liteparse_dpi` | `150` | Con qué detalle se dibuja una página. Una página de más de 12 megapíxeles se dibuja más pequeña, porque el modelo la reduce de todos modos. |
| `max_pages` | `1000` | Páginas leídas, desde la 1. Cada página es una llamada al modelo, así que esto limita el coste de un documento. |
| `parse_timeout_seconds` | `600` | Cuánto espera la plataforma al documento entero; una página puede ocupar como mucho cinco minutos de ese tiempo. |

Una página que el modelo rechaza hace fallar el documento y se nombra por su
número, igual que una página que el modelo cortó en su límite de salida
(`finish_reason: length`), porque su texto quedaría incompleto. Una imagen de
más de 50 millones de píxeles se rechaza antes de decodificarla, igual que una
imagen de varias páginas que suman más de 200 millones. Una caída, un servidor ocupado o una respuesta que no es un chat
completion se reintentan en la cola. Si el modelo responde una página con nada,
queda vacía. La respuesta del modelo es texto no fiable: nunca llega a una línea
de registro ni a un mensaje de error.

### Opciones del servidor Markdown { #markdown-http }

Un servidor que cumpla este contrato puede ser cualquier parser que ya ejecutes,
o un adaptador fino delante de uno (MinerU, Marker, una canalización de olmOCR):

- `GET {dirección}/health` responde `200`, opcionalmente con
  `{"name": "...", "version": "..."}`.
- `POST {dirección}/parse` recibe el archivo como campo multipart `file` y las
  opciones como campo JSON `options`: `{"max_pages": 1000, "ocr": false,
  "language": "eng"}`. Si la conexión tiene clave, se envía como
  `Authorization: Bearer <clave>` (propósito del Vault `document_parser`).
- Responde `{"pages": [{"number": 1, "markdown": "..."}, ...]}` en orden de
  lectura. Un documento sin páginas, como una hoja de cálculo, puede devolver una
  sola página.

Un `401` o `403` es una clave rechazada, un `408`, `429` o `5xx` es una caída que
la cola reintenta, y cualquier otro `4xx` es el rechazo del documento por parte
del servidor, que lo termina. **Probar** llama a `/health` e informa la versión
que el servidor indique.

| Ajuste | Predeterminado | Notas |
|---------|---------|-------|
| `parser_connection_id` | ninguna | Obligatorio. Una conexión *Parser de documentos* activa de estilo Markdown. |
| `ocr` | `false` | Se envía como `options.ocr`. Si el servidor puede hacerlo depende de él. |
| `ocr_language` | `eng` | Se envía como `options.language`. |
| `max_pages` | `1000` | Se envía como `options.max_pages`; las páginas que sobran se descartan. |
| `parse_timeout_seconds` | `600` | Cuánto espera la plataforma la respuesta. |

### Coste del análisis { #parse-cost }

Lo que un análisis le cuesta al worker, medido en dos PDF de este sitio impresos por
Chrome: la referencia de capabilities (112 páginas de texto, tablas y código) y la
página de pantallas (80 páginas, 122 capturas, 44 MB). Cada cifra es la mediana de
tres análisis, cada uno en un proceso nuevo, en un AMD Ryzen 5 5600G bajo WSL con
PyMuPDF 1.28.2 y LiteParse 2.21.5, sin OCR. Con la descripción activada, el
descriptor respondía al instante, así que el tiempo es el del propio parser; la
llamada al modelo de cada imagen se suma a él.

| Documento | Parser | Descripción | Tiempo por página | Memoria máxima | Imágenes |
|-----------|--------|-------------|-------------------|----------------|----------|
| Texto, 112 páginas | PyMuPDF | desactivada | 75 ms | 275 MB | - |
| Texto, 112 páginas | PyMuPDF | activada | 80 ms | 280 MB | 7 |
| Texto, 112 páginas | LiteParse | desactivada | 15 ms | 320 MB | - |
| Texto, 112 páginas | LiteParse | activada | 25 ms | 350 MB | 11 |
| Capturas, 80 páginas | PyMuPDF | desactivada | 7,5 ms | 335 MB | - |
| Capturas, 80 páginas | PyMuPDF | activada | 290 ms | 860 MB | 122 |
| Capturas, 80 páginas | LiteParse | desactivada | 3 ms | 325 MB | - |
| Capturas, 80 páginas | LiteParse | activada | 45 ms | 385 MB | 122 |

La memoria máxima incluye los unos 210 MB que ocupa un proceso del worker antes de
abrir el archivo.

Frente a la versión anterior a la lectura de tablas, encabezados y figuras (1.118.1),
las páginas de texto con PyMuPDF cuestan 75 ms en lugar de 57, y las capturas con
descripción 290 ms por página y 860 MB en lugar de 165 ms y 680 MB: PyMuPDF dibuja
ahora lo que hay encima de cada imagen y representa juntas las imágenes que se
solapan.

Así van al modelo 122 imágenes en lugar de 202, y una llamada al modelo
tarda mucho más que la representación que sustituye. Con la descripción
desactivada se omite el trabajo con imágenes, y LiteParse lee los colores, las
formas y el árbol de estructura de la página por unos 40 MB más.

La medición encontró dos costes, ambos corregidos antes de la versión: leer las
figuras de un PDF etiquetado copiaba cada imagen (12 s para las 80 capturas, ahora
0,2 s), y los fragmentos de código de una página web se describían como imágenes
(163 llamadas al modelo para la referencia de capabilities con LiteParse, ahora 11).

### Configuración de la fragmentación { #chunking-configuration }

Por colección, junto al parser:

| Ajuste | Por defecto | Descripción |
|---------|---------|-------------|
| `chunk_size` | `2500` | Caracteres máximos por fragmento |
| `chunk_overlap` | `200` | Caracteres de solapamiento; tiene que ser menor que `chunk_size` |
| `chunking_strategy` | `recursive` | Estrategia: `recursive`, `markdown`, `fixed`, `structured` |

**Comparación de estrategias:**

| Estrategia | Mejor para |
|----------|----------|
| `recursive` | Texto general; corta por párrafo, luego por línea, luego por palabra, luego por carácter |
| `markdown` | Documentos markdown o estructurados; corta en los límites de encabezado y luego por tamaño dentro de cada sección |
| `fixed` | Fragmentos de tamaño uniforme; corta solo en fin de línea, así que una línea larga se emite entera |
| `structured` | Documentos con tablas, listas y código; agrupa bloques enteros y divide uno demasiado grande a lo largo de sus propias filas, elementos o líneas. Se muestra como **Por estructura del documento** |

Las tres primeras vienen de `app/services/rag/_splitters.py`, que sustituyó a
`langchain-text-splitters` en [#158](https://github.com/vstorm-co/agenticos/issues/158)
— los ocho paquetes que había detrás incluían `langsmith`, un segundo SDK de
telemetría alojada en una plataforma que se estandarizó sobre Logfire.

Hay tres cosas que conviene saber sobre ellas antes de tocar los números:

- **`chunk_overlap` es un techo, no una garantía.** Un fragmento repite del
  anterior tanto como quepa por debajo de `chunk_size`, lo que a menudo es menos
  que el ajuste y a veces nada en absoluto.
- **Un trozo sin separador que le quede se emite entero, no cortado.** `fixed`
  corta solo en fin de línea, así que una línea de 4 KB se convierte en un
  fragmento de 4 KB; el splitter registra un aviso en vez de entregarle al modelo
  de embeddings algo que va a rechazar. El aviso significa *por encima* de
  `chunk_size` — una línea de exactamente `chunk_size` caracteres está dentro del
  límite y pasa en silencio.
- **`markdown` conserva el encabezado en el fragmento**, y hasta #158 no aplicaba
  ni `chunk_size` ni `chunk_overlap` — una sección de 50 KB entre dos `##` era un
  solo fragmento. Ahora ejecuta el splitter recursivo sobre cada sección, así que
  los dos ajustes significan en esta estrategia lo mismo que en las otras.

Antes de que cualquier estrategia lea una página, se le quitan los caracteres de
control: un retorno de carro pasa a ser un salto de línea, y se eliminan NUL, la
tabulación vertical y el resto de la categoría Unicode `Cc` salvo tabulación y
salto de línea. Los espacios de no separación, los caracteres de uso privado y la
sangría se conservan. `markdown` conserva cada línea exactamente como está escrita.

#### Enlaces en el texto indexado { #links-in-indexed-text }

Una regla decide qué direcciones de enlace llegan al texto indexado de un
documento: `http`, `https` y `mailto`, de 2048 caracteres como mucho. Las capas de
enlaces de PyMuPDF y LiteParse, el enlace de una imagen y los hipervínculos de un
documento de Word se escriben con ella, y cada página markdown, la haya escrito
Docling, LlamaParse o un archivo `.md` subido, se ajusta a ella antes del
chunking: un enlace o una referencia a una imagen con cualquier otra dirección
(`javascript:`, `data:`, `file:`, una ruta relativa a un documento que nadie tiene)
conserva solo su etiqueta. Los fragmentos y bloques de código se quedan como están
escritos.

#### Por estructura del documento { #by-document-structure }

`structured` lee primero cada página en sus bloques - encabezados, párrafos,
listas, tablas, código, notas al pie, HTML y citas, con el parser de markdown que
usa la consola - y corta entre ellos en lugar de a través de ellos
(`app/services/rag/_structured.py`).

- **Un encabezado nunca termina un chunk.** Viaja con el bloque que tiene debajo.
- **Se agrupan bloques enteros** hasta `chunk_size`, que es un techo estricto.
- **Un bloque más largo que un chunk se divide a lo largo de sus propias
  costuras.** Una tabla se divide entre filas, con su fila de encabezado repetida
  en cada trozo; una lista, entre elementos; un bloque de código, entre líneas,
  con su valla reabierta y cerrada. Un párrafo pasa por el splitter recursivo.
  Una sola fila, elemento o línea más larga que un chunk se corta como texto, con
  un aviso.
- **El solapamiento son bloques enteros** del final del chunk anterior que caben
  en `chunk_overlap`; una tabla y un trozo de un bloque dividido nunca se repiten.
- **Los enlaces y las imágenes nunca se cortan**, y el texto del chunk se extrae
  de la página, así que no se reescribe nada.

Que una página se lea como markdown depende de dónde viene, no de su aspecto: una
subida `.txt`, la salida `text` de LiteParse y la salida de texto plano de PyMuPDF
se leen como párrafos simples separados por líneas en blanco, así que un `#` o una
línea con sangría en ellas es texto. Los demás parsers y las subidas `.md` son
markdown.

Los límites de los fragmentos son contra lo que casa una búsqueda, así que una
colección ingerida antes de ese cambio conserva los fragmentos con los que se
ingirió. Vuelve a subir un documento, o vuelve a ejecutar
`uv run agenticos cmd rag-ingest`, para refragmentarlo.

**Cuántos fragmentos tiene un documento decide cuánto tarda en guardarse, pero ya
no cuántos viajes de ida y vuelta cuesta.**

`insert_document` los escribe de 200 filas por sentencia (`executemany`, que
asyncpg encadena en pipeline). Antes emitía un `INSERT` por fragmento en un bucle
de Python dentro de una transacción abierta — así que un PDF de 200 páginas con
el `chunk_size` por defecto eran de mil a tres mil viajes secuenciales: de cinco
a quince segundos contra un Postgres gestionado a 3-5 ms, antes de pagar un solo
embedding ([#950](https://github.com/vstorm-co/agenticos/issues/950)).

Se hace por lotes y no en una sola sentencia para todo el documento porque la
lista de parámetros se mantiene en memoria y cada fila lleva su embedding
renderizado como texto — con 3072 dimensiones, decenas de kilobytes por fila.

**Una sobrescritura se comprueba contra el par ya combinado, no contra su propio
valor.**

Un campo `ingestion` por subida lleva solo lo que cambia, así que un
`chunk_overlap: 4096` enviado a una colección que fragmenta a 2500 son dos números
legales por separado y una configuración que repite casi todo lo que avanza.

La combinación vuelve a validar, y la subida se rechaza con un **400** que nombra
los dos ajustes en `details.fields` — antes de almacenar el archivo y antes de
que exista una fila de documento, así que no hay nada que reintentar ni limpiar.

Respondía 500 con un `details` vacío hasta
[#874](https://github.com/vstorm-co/agenticos/issues/874): la combinación lanzaba
un error de Pydantic en crudo, que no llega a ningún handler. El mismo par
enviado como configuración propia de una colección siempre se rechazaba con un
422, porque ahí es un campo de un cuerpo JSON y FastAPI lo valida antes de entrar
en la ruta.

Los dos rechazos nombran los mismos campos, `ingestion_config` para la regla del
par e `ingestion_config.chunk_size` para un ajuste suelto — así que el formulario
marca un solo sitio sea cual sea el punto de entrada que rechazó. (La regla del
par nombra el objeto porque Pydantic no atribuye un
`model_validator(mode="after")` a ninguno de los dos campos de los que trata.) El
400 nombraba sus campos bajo `details.errors` hasta
[#882](https://github.com/vstorm-co/agenticos/issues/882), en el formato de error
propio de Pydantic, que nada del frontend leía: la frase llegaba a un toast y
nunca se resaltaba ningún input.

### Embeddings — el modelo, qué endpoint responde y qué clave paga { #embeddings-the-model-whose-endpoint-answers-and-whose-key-pays }

Los tres se deciden **por colección**, no por deployment, en
`app/services/embedding_resolution.py` sobre el catálogo de
`app/core/catalog/embedding_providers.json`:

| | |
|---|---|
| **Modelo y anchura** | Se registran en la base de conocimiento al crearla (`embedding_model`, `embedding_dim`) y no cambian nunca después — `PgVectorStore` escribe `embedding vector(N)` una sola vez, así que un segundo modelo o no se puede escribir o se compara en silencio con vectores de otro espacio. Una colección nueva elige uno de los modelos que sirve su provider; no hay valor por defecto del deployment. |
| **Provider** | Qué proveedor sirve ese modelo (`embedding_provider`). **Es modificable**, a diferencia del modelo: el mismo modelo con la misma anchura produce vectores del mismo espacio se sirva desde donde se sirva, así que `PATCH /kb/{id}` mueve una colección entre providers y deja válido todo lo ya indexado. |
| **Credencial** | La clave del vault elegida en la colección (`embedding_secret_id`), que es lo que se le factura a la organización y que tiene que ser una clave **de ese provider**. No hay clave de embeddings a nivel de deployment: una colección nueva personal o de organización tiene que nombrar una, y una colección sin clave utilizable rechaza indexar y buscar hasta que tenga una. El provider `ollama` es **sin clave** — un Ollama en la red del propio deployment — así que una colección en él no nombra ninguna clave y se rechaza si lo intenta; nombra en su lugar una **conexión de servicio** (`embedding_endpoint_id`), una fila bajo Knowledge → Integrations que lleva la dirección, la propia de la organización o una de todo el deployment que haya registrado el administrador de la aplicación. El provider propio `openai_compatible` se alcanza igual, y su clave vive en la conexión ([más abajo](#a-custom-openai-compatible-endpoint-and-the-test)). Una colección **app-scoped** no pertenece a ninguna organización y por tanto no tiene vault del que nombrar una clave; solo puede generar embeddings a través de un provider sin clave en una conexión de todo el deployment, y elegir uno con clave se rechaza donde se eligió el provider. |

#### Qué se incrusta y se puntúa por palabras clave { #what-is-embedded-and-keyword-scored }

Un fragmento se guarda con sus enlaces, para que un agente pueda dar la dirección al
usuario y una cita la muestre. Pero la dirección de un enlace no dice nada de lo que
significa el pasaje, así que el texto que se incrusta es el fragmento sin
direcciones:

- `[la página de precios](https://example.com/p?utm_source=mail)` se incrusta como `la página de precios`;
- un autoenlace como `<https://docs.example.com>` pierde los corchetes angulares y conserva la dirección, que es el único texto que muestra;
- un escape de Markdown pierde su barra invertida, así que `1\. Paso` se incrusta como `1. Paso`.

Las imágenes, el HTML en línea, el código y los enlaces de referencia y sus
definiciones se incrustan como están escritos. Un fragmento de una página `text` se
incrusta como está guardado. Un enlace que la estrategia `recursive` o `fixed` corta
en dos no se reconoce y queda en el texto incrustado.

Un fragmento nuevo anota estas reglas en sus metadatos (`embedding_text`, ahora `2`).
Un fragmento guardado antes no tiene la anotación y se incrustó como su texto
guardado, así que el **Test** de incrustaciones lo vuelve a incrustar tal como está
guardado y sigue pasando; vuelva a ingerir la base de conocimiento para quitar las
direcciones de enlace de sus incrustaciones. La búsqueda híbrida puntúa cada
fragmento sobre el mismo texto sin direcciones desde ya, porque ningún valor guardado
tiene que coincidir con él.

#### Un endpoint propio compatible con OpenAI y el Test { #a-custom-openai-compatible-endpoint-and-the-test }

La entrada del catálogo `openai_compatible`, mostrada como **Custom
(OpenAI-compatible)**, no lista ningún modelo. Genera embeddings a través de cualquier
endpoint compatible con OpenAI que la organización registre como **conexión de
servicio** (Knowledge → Integrations → **Add server**, estilo de API
*OpenAI-compatible*), y el modelo se escribe como texto libre.

La conexión puede llevar una clave del vault de la organización (propósito
`openai_compatible`): solo una conexión propiedad de la organización puede tenerla, y
vincular una clave la presta a cada colección de la conexión, así que elegirla exige
`secrets:view` sobre esa clave. Una conexión exige clave si se dio una al crearla o se
añadió después, y quitar la clave de una conexión con clave se rechaza. Una conexión de
todo el deployment no tiene clave. Una clave eliminada hace que la conexión rechace con
su nombre en lugar de enviar peticiones sin ella.

Nombrar una conexión con clave para
una colección, un cambio o un Test exige `connections:view`, porque cada llamada gasta
su clave; un Member sin ese permiso solo puede usar conexiones sin clave.

Un endpoint propio puede servir cualquier modelo, así que no se puede dar nada por hecho.
Dos Tests evitan que el espacio vectorial de una colección se mueva por accidente:

- **Crear una colección.** **Test** hace una llamada con un texto fijo y mide la anchura,
  que debe estar entre 1 y 4000 (el límite del índice). **Create** sigue desactivado hasta
  que el Test de ese endpoint y ese modelo exactos del formulario haya pasado. Al crear no
  hay anulación.
- **Cambiar una existente.** Todo cambio que pueda mover el espacio vectorial necesita un
  Test aprobado de los valores nuevos o un guardado sin verificar confirmado: un cambio de
  provider, clave, endpoint o modelo en una base de conocimiento, y una edición de la
  dirección o la clave de una conexión de embeddings. Renombrar una conexión, pausarla o
  editar una conexión OCR no necesita ninguno.

Qué hace un Test:

- Vuelve a generar embeddings de hasta **3 chunks almacenados** de cada base de
  conocimiento afectada - los dos más cortos de al menos 100 caracteres y el más largo -
  una petición por chunk, con los ajustes nuevos. Los vectores se normalizan y se
  comparan con los almacenados; pasa si la similitud coseno más baja es **0,995 o más** y
  las anchuras coinciden exactamente.
- Si la primera comparación falla, se **repite una vez** antes de que el Test falle.
- Una base de conocimiento sin nada almacenado no tiene fragmentos que comparar, así que una
  llamada con un texto fijo comprueba solo su anchura, fijada al crearla. Una conexión
  compartida por varias bases de conocimiento prueba cada una, en su propio ámbito, y el
  resultado nombra todas.
- Antes de ejecutarse, el diálogo muestra el número de **sondeos**, cada uno una llamada de embedding facturada
  (`GET .../estimate`), y el doble es lo máximo que puede hacer. El fallo es una respuesta
  normal, no un error, y nombra la causa por base de conocimiento: `unreachable`,
  `key_refused`, `model_unknown`, `wrong_width` o `vectors_differ`.
- Si pasa, devuelve un **token válido durante 10 minutos**, ligado a los valores exactos
  probados: la conexión, la dirección, la clave y su generación, el modelo, la anchura
  medida y las bases de conocimiento que pasaron. Cambiar cualquier valor, rotar la clave
  o adjuntar otra base de conocimiento a la conexión lo anula. El servidor no vuelve a
  probar al guardar, así que guardar no cuesta nada.

**Save without testing** envía `unverified: true` tras una confirmación. Se audita como
`knowledge_base.embedding_changed_unverified` o `service_connection.updated_unverified`,
con los ajustes anteriores y nuevos que no son secretos. No hay reversión y no se guarda
nada más allá de la entrada de auditoría. Un traslado probado de una base de conocimiento
se permite aunque su colección esté compartida con otras bases de conocimiento; un
traslado sin verificar se rechaza cuando la colección está compartida y sus ajustes
diferirían de los de las demás.

Los embeddings de pago bajo un límite de ejecución y los endpoints propios con clave pagados
por una organización con límite en dólares requieren un modelo con precio y un uso válido. Si el endpoint omite o corrompe después el uso,
se conserva el cargo parcial y el trabajo
se detiene antes del siguiente lote o archivo; esta negativa de política no se reintenta automáticamente.
Los endpoints sin límite o sin clave aún pueden devolver vectores válidos con costes parciales.
La ingesta y sincronización siguen admitiendo un trabajo o ventana completa, por lo que el trabajo
ya admitido puede superar el límite; los cargos parciales no revelan tarifas desconocidas.

El gasto en embeddings de una sincronización de conector registra de qué
sincronización procede, programada o iniciada a mano. La
[limpieza](governance.md#housekeeping) lee ese vínculo para estimar cuánto
cuestan las sincronizaciones programadas de una base de conocimiento y cuánto
ahorraría un horario menos frecuente. Cuando se borra el log de una
sincronización, su gasto conserva el importe y pierde el vínculo.

Un modelo que el catálogo no tasa - un `bge-m3` autoalojado o el nombre propio de una pasarela -
recibe su precio en la conexión: **Precio (USD por 1 M de tokens)** al añadir o editar el servidor,
`price_per_million_tokens` en la API, `0` para un endpoint que no cobra. El precio se aplica a los
tokens de entrada, prevalece sobre el del catálogo, vale para cada colección de la conexión y para
el Test, y se cambia sin Test porque no mueve ningún vector.

La conexión debe usar una clave del
Vault de la organización. Para fijar o borrar el precio, cambiar la dirección o la clave de una
conexión con precio, o probar ese cambio, se necesita `budgets:manage`.

Una respuesta de embeddings con índices debe identificar cada entrada exactamente una vez. Los
índices desordenados se devuelven al orden de entrada; se rechazan los duplicados, mixtos, nulos o
fuera de rango. Los endpoints compatibles sin ningún índice conservan el contrato de orden del array.

Limitaciones:

- Un Test fallido no tiene más salida que una base de conocimiento nueva: **no hay
  reconstrucción** de un índice existente sobre otro modelo.
- Cada llamada de Test con clave comprueba el límite mensual de la organización que paga y
  registra el uso de embeddings informado antes de devolver o reintentar, también si falla la
  comparación o se cancela la petición. Un modelo sin precio de catálogo ni precio de
  conexión impide el Test bajo un límite en dólares; el uso ausente queda explícitamente parcial y detiene más llamadas limitadas.
  Las llamadas concurrentes ya admitidas pueden superar el límite. La cancelación espera una
  liquidación acotada; una respuesta perdida o un fallo del proceso no permite conocer cargos
  desconocidos. La liquidación no repite llamadas tras una cancelación o un fallo al guardar el cargo.
- Una clave rotada en el sitio en el vault después de guardar **no se vuelve a probar** -
  el mismo id de clave sigue pasando.
- Un Test muestrea **3 chunks**. Un endpoint que coincide en ellos y difiere en otros
  sitios no se detecta.
- Los providers de chat, voz e imagen todavía no usan conexiones de servicio.
- La herramienta de la plataforma MCP `create_knowledge_base` no puede crear una base de
  conocimiento propia: no tiene token de prueba. Usa la consola.

Qué base de conocimiento resuelve un nombre de colección es cuestión de tenants.
`collection_name` está indexado pero **no es único** — dos organizaciones pueden
llamar igual a una colección y compartir tabla — así que la resolución se acota a
la organización *del* embedding: la del flow que ingiere, la del agent que busca.
Quedarse con la primera fila que ordene la base de datos resolvería el modelo de
otro tenant y abriría *su* clave del vault: se le factura, y el texto de esta
organización pasa por ella
([#913](https://github.com/vstorm-co/agenticos/issues/913)). Un nombre compartido
resuelve así la configuración de cada una, cayendo a una colección de ámbito app,
nunca a la de un tercero.

El recurso es solo una base de ámbito app: una base personal fuera de toda
organización tampoco tiene organización, pero es de una sola persona
([#2537](https://github.com/vstorm-co/agenticos/issues/2537)).

Una fuente de sincronización registra la base de conocimiento en la que sincroniza
(`knowledge_base_id`), no solo un nombre de colección, y solo esa base la lista, la
ejecuta y muestra su historial. Una fuente añadida desde la pestaña **Sync** de una
base registra esa base, así que dos bases con el mismo nombre conservan cada una sus
fuentes. Una ruta que dirige una fuente a una colección por su nombre registra la base
a la que ese nombre se resuelve para la organización de quien llama (la resolución de
arriba) y comprueba el permiso de escritura sobre esa base.

`rag-source-add` registra la base de la organización que comprobó, y
`--knowledge-base` elige una cuando varias bases de la organización tienen el nombre
([#2551](https://github.com/vstorm-co/agenticos/issues/2551)).

Una fuente sin base de conocimiento no sincroniza. La actualización que añadió la
columna dio a cada fuente existente la base en la que escribía su sincronización, y
desactivó, registrando su id, cada fuente cuya colección no tiene ninguna base de su
organización ni del despliegue: apúntala a una base de conocimiento y vuelve a poner
`is_active` en true para que vuelva a sincronizar.
También registró cada fuente que dejó en la base personal de un miembro mientras la
organización tiene una base de organización con el mismo nombre, que es donde esa
fuente sincronizaba antes: muévela si pertenece a la base de la organización.

!!! warning "Un nombre de colección es un espacio de embeddings"

    Resolver por organización solo es seguro porque todas las filas con un mismo
    nombre de colección coinciden en cómo generan embeddings. Una base de
    conocimiento creada contra un nombre que ya existe **adopta** el modelo, la
    anchura, el provider y la clave del vault de esa colección, y una elección
    explícita que discrepe se rechaza en vez de sobrescribirse calladamente. Sin
    eso, una misma tabla física podría contener dos espacios de embeddings:
    pgvector rechaza de plano la comparación cuando las anchuras difieren, y
    cuando coinciden por casualidad clasifica los vectores de un modelo contra
    los de otro y responde con disparates verosímiles.

El provider estaba antes escrito a fuego: cada petición iba a `openrouter.ai`, de
modo que una organización con una clave de OpenAI no podía usarla, una clave
movida a otra cuenta obligaba a recrear la colección y a reingerir cada
documento, y nada impedía que una colección enviara la credencial de un proveedor
a la dirección de otro. El catálogo es además con lo que responde
`GET /rag/embedding-models`, así que el formulario de creación ofrece los modelos
que un provider puede servir de verdad — antes ofrecía todos los modelos de los
que este build conocía la *anchura*, tres de ellos pesos de sentence-transformers
que aquí nada puede llamar.

Para embeddings alojados, selecciona una credencial de OpenRouter, OpenAI, Mistral o Amazon Bedrock en el Vault de la organización. Los modelos de embeddings de Gemini están disponibles a través de OpenRouter. Bedrock usa la clave de acceso de AWS, el token de sesión opcional y la región guardados en la credencial. El modelo o perfil de inferencia seleccionado debe estar disponible en esa región y la credencial necesita el permiso `bedrock:InvokeModel`.

Una llamada a Bedrock rechazada antes de hacer ningún trabajo - por limitación de peticiones, un 503 o falta de conexión - se repite hasta tres veces en unos ocho segundos y no cuesta nada hasta que recibe respuesta. Si sigue limitada, falla como `rate_limited` y el agente sabe que la base de conocimiento está ocupada, no vacía. Un tiempo de espera de lectura agotado u otro error del servidor no se repite, porque puede haberse facturado.

Las bases de conocimiento envían texto extraído a Titan, Cohere Embed, Nova Multimodal y TwelveLabs Marengo. Selecciona de forma explícita un perfil geográfico para la inferencia entre regiones. Por ejemplo, `eu.cohere.embed-v4:0` enruta las peticiones desde una región compatible dentro de la UE. Marengo 2.7 requiere un perfil geográfico para peticiones síncronas. Ajusta el tamaño de los fragmentos a los límites del modelo. Cohere Embed v3 admite hasta 512 tokens y Marengo 2.7 y 3.0 admiten 77 y 500 tokens, respectivamente.

Una colección en OpenRouter puede indicar su propio **endpoint**
(`embedding_base_url`), como el regional `https://eu.openrouter.ai/api/v1`. Un
endpoint regional sirve solo una parte del catálogo, y solo él sabe cuál, así que
`GET /rag/embedding-models/openrouter?base_url=…` se lo pregunta y responde con
los modelos del catálogo que lista. La anchura sigue saliendo del catálogo,
porque la lista no la indica. El formulario de creación ofrece esa lista más
corta, y el servicio rechaza una colección cuyo modelo el endpoint no sirve: en
`embedding_model` al crearla y en `embedding_base_url` al mover una existente.

Un endpoint al que no se puede preguntar no se toma como un rechazo: el formulario
muestra todo el catálogo e indica que no está confirmado. Antes se aceptaba un
modelo que el endpoint no sirve, y luego cada subida fallaba con "No endpoints
found supporting your data region" de OpenRouter, guardado como una indicación
genérica de revisar la clave. Ahora un 404 de un endpoint de embeddings se guarda
como el modelo que no sirve.

La clave se valida al crear. Una clave que tiene otra organización, una de
propósito equivocado o una que quien elige no puede ver se rechaza ahí, donde la
persona que elige puede arreglarlo.

Eso último es por lo que vincular una clave necesita `secrets:view` sobre la
clave y no solo `collections:edit` sobre la colección: **vincular una clave es
prestarla**, ya que los embeddings de la colección se la facturan a todo el que
pueda escribir en ella.

El selector solo ofreció siempre claves que quien elige puede ver — pero la API
acepta un id, y un id es adivinable. Hasta
[#912](https://github.com/vstorm-co/agenticos/issues/912) un Member podía
vincular la clave **privada** de otro miembro aportando su UUID.

Una clave que no pueden ver se rechaza como una que el vault no tiene, para que
el rechazo no pueda enumerar los secretos privados de otra persona.

En el momento de generar embeddings el resolvedor no rechaza nada: una clave
elegida que desde entonces se ha borrado, que no se puede abrir o que no contiene
una clave de API resuelve a *ninguna* clave, porque *qué clave paga* nunca debe
decidir *si se puede leer la fila de la colección*. El cliente de embeddings
rechaza entonces la indexación o la búsqueda con un mensaje que nombra la
colección, su provider y cuál de esos casos ocurrió — no hay clave de todo el
deployment a la que caer, así que el rechazo nunca aconseja una variable.

Esa degradación se anuncia en vez de darse por supuesta. La resolución lleva en
cuál de las cinco fuentes cayó, y la ingesta escribe cada caso degradado en el
log del worker, incluida una colección que sencillamente no nombra
ninguna clave. Antes de la incidencia #306 el worker de ingesta era el único
llamante que nunca preguntaba al resolvedor, así que cada documento subido se
embebía con el modelo del deployment y una clave de todo el deployment eligiera
lo que eligiera su colección; esa clave ya no existe.

### Almacenamiento de vectores { #vector-storage }

Los vectores se guardan en **pgvector** usando la base de datos PostgreSQL
existente. No hacen falta servicios adicionales.

**Una tabla por colección, creada en tiempo de ejecución.**

El almacén emite `CREATE TABLE IF NOT EXISTS rag_<collection>` la primera vez que
se escribe en una colección, así que esas tablas existen en la base de datos y en
ningún otro sitio. Ningún modelo las declara y ninguna migración las crea, porque
un deployment tiene tantas como bases de conocimiento haya hecho alguien.

Alembic no es su dueño, y `alembic/env.py` lo dice a través de `include_name`. Sin
eso, `make db-check` leía cada una como una tabla que los modelos habían
eliminado, y fallaba en cualquier base de datos que hubiera ingerido un documento
alguna vez.

El predicado vive en `app/db/vector_tables.py`, y es más estrecho que el prefijo a
propósito: `rag_documents` *sí* es una tabla de modelo, y excluirla habría apagado
la verificación precisamente para la única tabla a través de la cual escribe la
ingesta.

El almacén responde a la misma pregunta con el mismo predicado:
`list_collections`, que es lo que imprime `rag-collections`, informa de una tabla
`rag_` solo cuando ningún modelo la declara. Casar únicamente por el prefijo hacía
que informara de `rag_documents` como una colección llamada `documents` — una que
nadie creó, cuyo "recuento de vectores" era el número de documentos ingeridos y a
la que cualquier llamante podía pedir luego que buscara.

#### Cómo puede llamarse una colección { #what-a-collection-may-be-called }

El nombre de una colección es una cadena que elige un llamante y con la que el
almacén construye identificadores, así que **una sola función decide si es
usable** — `validate_collection_name`, en `app/db/vector_tables.py`. Cuatro
rechazos, cada uno un 400:

| Rechazado | Porque |
|---|---|
| No es un identificador desnudo — `foo-bar`, `2024_reports`, cualquier cosa con un espacio o una comilla | El almacén interpola el nombre en el DDL sin entrecomillar. Un dígito inicial solo *parece* seguro: el prefijo `rag_` aporta la letra que le falta al nombre. |
| Cualquier mayúscula — `Handbook` | Postgres pliega un identificador sin comillas, así que `Handbook` y `handbook` son una sola tabla. Nada por encima de la base de datos puede verlo: en todos los demás sitios los nombres se comparan como cadenas enteras, así que los dos son dos filas que la plataforma cree que son dos colecciones. Se rechaza en vez de pasarlo a minúsculas — guardar un nombre que el llamante no escribió es exactamente la reinterpretación que esta regla existe para evitar. |
| Más de 45 caracteres | Postgres se queda con 63 bytes de un identificador y trunca el resto en silencio. `rag_<name>` cabe con 59, pero `rag_<name>_embedding_idx` no, y la cota es el identificador más largo, no el más corto. |
| `all` | Reservado. |
| Una tabla de la que son dueños los modelos — `documents` | Véase abajo. |

Dos de estos son el mismo fallo alcanzado por caminos distintos, y los dos
merecen una frase. La **cota de longitud** es la que se lee como pedantería y no
lo es.

Dos colecciones que coinciden hasta el punto de truncado son **un solo objeto**:

- **Una tabla**, si el nombre era demasiado largo — así que el `DROP` de
  cualquiera de las dos organizaciones destruye los vectores de la otra, y cada
  búsqueda cruza entre ambas.
- **Un índice**, si solo lo era el nombre del índice, que es más silencioso:
  `CREATE INDEX IF NOT EXISTS` encuentra el índice de la primera colección ya
  ahí y no construye nada, dejando la segunda sin indexar con la anchura con la
  que se construyó la primera.

Nada por encima de la base de datos puede ver ninguno de los dos, porque el
nombre de una colección se compara como cadena entera en todos los demás sitios.

Por eso mismo importan también las **mayúsculas**: una grafía es un camino más
corto a la misma tabla compartida, y rechazar las mayúsculas cierra un segundo
camino con él. `_collection_exists` comparaba `rag_Handbook` contra
`information_schema.tables`, que guarda el nombre plegado, así que nunca casaba y
`search`, `get_documents` y `get_document_chunks` respondían **vacío** para
cualquier colección con una mayúscula.

Ese camino se ha eliminado en vez de arreglarse: un nombre así ahora se rechaza
donde se construye el nombre de la tabla, antes de que nada pueda preguntar.

**Una colección no puede llamarse como una tabla de la que son dueños los
modelos**, que es el predicado de tablas en tiempo de ejecución leído de una
tercera manera — preguntado sobre un nombre antes de que su tabla exista. Se
rechaza tanto en la API como en el propio almacén, porque `rag-drop <name>` llega
al almacén sin ninguna ruta por medio. El nombre que hizo necesario esto es
`documents`: con el prefijo, *es* la tabla de seguimiento, así que borrar una
colección así apuntaba un `DROP TABLE IF EXISTS` al historial de ingesta de todas
las organizaciones. El rechazo se deriva en vez de listarse, así que una tabla de
modelo con prefijo `rag_` añadida más tarde queda cubierta, y una colección
llamada `documents_archive` — que una exclusión literal se habría llevado por
delante — no se ve afectada.

**Y el nombre tiene que estar libre.**

El espacio de nombres de vectores es global del deployment: dos bases de
conocimiento con un mismo nombre de colección comparten una tabla. Así que un
nombre ya ocupado fuera del alcance del llamante se rechaza con un 409 —
`CollectionAccessService.claim`, al que llaman tanto `POST /kb` como
`POST /rag/collections/{name}`.

Antes solo lo hacía uno de ellos. `POST /kb` escribía el `collection_name` que le
mandaran, así que un miembro con `collections:edit` podía apuntar una base de
conocimiento a la tabla de vectores de otra organización y luego leerla y
escribirla a través de cada barrera — porque una colección se resuelve a través
de la base de conocimiento que el llamante *sí* puede leer, y ahora una de ellas
es suya.

Un nombre que el llamante no aporta se deriva del nombre visible más seis
caracteres hexadecimales aleatorios, y se reclama por el mismo camino en lugar de
darlo por bueno por ser aleatorio.

**Tampoco lo está un nombre con contenido que ninguna base posee.** `rag-ingest`
escribe filas de seguimiento y una tabla `rag_<name>` sin base de conocimiento y sin
organización. Por eso `claim` rechaza un nombre que ninguna base tiene mientras tenga
filas sin base que describan chunks de cualquier tenant salvo la organización del
llamante, o una tabla vectorial con esos chunks. Antes, un miembro con
`collections:edit` podía crear una base sobre la colección de un operador y borrarla,
eliminando con ella los chunks del operador
([#2747](https://github.com/vstorm-co/agenticos/issues/2747)). Un nombre que
una base tiene no se comprueba: el llamante puede escribir en todas esas bases y
podría borrarlas o vaciarlas igualmente. Un administrador de la aplicación sí puede
adoptar ese nombre; una fila fallida sin id de vector no describe ningún chunk y no lo
retiene. Un `rag-ingest` interrumpido a mitad de un archivo deja una fila `processing`
que retiene el nombre hasta que un administrador de la aplicación lo adopte o ejecute
`rag-drop <name>`.

El contenido que llega *después* de que una base reclame el nombre no se puede rechazar
aquí, así que lo protege el desmontaje: la tabla de la última base se queda mientras
tenga un fragmento sin asignar que esa base no toma, como se describe más abajo al
borrar una base.

**Y un nombre a medio desmontar tampoco está libre.** Borrar una colección elimina
sus filas de base de conocimiento dentro de la petición, pero elimina la tabla
física de vectores `rag_<name>` solo *después* de que la petición haga commit,
entregándoselo a un worker duradero — así que un rollback conserva la tabla junto
a las filas que restaura, y un proceso que muere a mitad de la limpieza no la deja
huérfana. Entre ese commit y el borrado el nombre no tiene fila pero su tabla
todavía guarda los fragmentos del antiguo tenant, así que `claim` rechaza además
un nombre reservado en `collection_teardowns` — una fila confirmada *junto con* el
borrado y limpiada una vez que la tabla ya no está. Sin ella, una reclamación en
esa ventana haría que `CREATE TABLE IF NOT EXISTS` adoptara la tabla superviviente
y leyera los datos de otro tenant (#1362). Una **subida** a un nombre reservado se
rechaza por lo mismo: `RAGDocumentService.dispatch_upload` comprueba la reserva
antes de crear la colección, así que una ingesta colada en la ventana no puede
recrear la tabla que el borrado está a punto de destruir y perder en ella sus
propios fragmentos (#1364). Los caminos de ingesta del **worker** — una
sincronización, un reintento — también la comprueban, en la barrera `still_wanted`
justo antes de la escritura de vectores, así que una sincronización hacia un
predeterminado vaciado (cuya fila el vaciado conserva) se detiene en vez de
repoblar una tabla que se está borrando (#1382). Las dos son comprobaciones de
reserva de mejor esfuerzo y no una serialización con bloqueo. Una escritura
archivada bajo una base se apoya en ellas y en los bloqueos de su base y su fila, y
cerrar la última ventana estrecha queda para #1382. Una escritura de chunks sin base
retiene el bloqueo de desmontaje hasta su commit, como se describe más abajo en el
desmontaje de la última base.

Una reserva cuyo borrado nunca llegó a ejecutarse — perdida por una caída entre
el commit y el despacho, o por un borrado que falla definitivamente — bloquearía
su nombre para siempre, ya que nada más lo reintenta. Un **barrido horario**
(`teardown-reservation-sweep`) recoge esas: para cualquier reserva de más de una
hora reintenta el borrado y libera el nombre, para que un nombre no se pierda
para siempre porque se perdiera una ejecución de un worker (#1364).

**Una base predeterminada se vacía, no se borra.** Eliminar una colección
predeterminada conserva su fila de base de conocimiento — la organización mantiene
un predeterminado usable — pero su tabla de vectores se elimina igualmente, así
que los documentos borrados con ella dejan de ser buscables en vez de quedarse en
una tabla que nada lista (#1361). Una búsqueda lee la tabla ausente como vacía y
la siguiente subida la recrea. La tabla se salva únicamente cuando una base
hermana sigue teniendo el mismo nombre, ya que el espacio de nombres de vectores
no es único por tenant y eliminarla se llevaría también sus fragmentos (#913). Entonces
solo se van las filas de documentos y los archivos de la base eliminada, y sus
fragmentos se quitan de la tabla conservada, como para una base borrada más abajo.
Las filas de documentos sin asignar de la organización de la base (subidas de antes de
que los documentos registraran su base) también se van, con sus archivos y fragmentos,
salvo que otra base de esa organización tenga el nombre y aún las liste. Eliminar una
colección borraba antes todas las filas de documentos con ese nombre, también las de
otra organización (#2560).

`rag-drop <name>` pasa por el mismo teardown. Antes borraba la tabla de vectores
directamente, sin comprobar referencias, sin bloqueo ni reserva, y dejaba las filas de
documentos, así que podía destruir una tabla que otra base aún usaba. Ahora vacía la
única base que tiene el nombre, o elimina un nombre que ninguna base tiene (uno que
llenó `rag-ingest`) con sus filas de documentos. Si varias bases tienen el nombre, lo
rechaza y lista sus ids; `--knowledge-base <id>` indica la base que vaciar, y la tabla
se queda para las demás. Un worker borra la tabla y los archivos después del commit
del comando (#2560).

La tabla de la última base se va contenga lo que contenga: el operador pidió el borrado
y suyo es el contenido que un borrado desde la consola respetaría (#2747).

`documents` era además la colección **predeterminada**, así que el inicio rápido
de la CLI apuntaba a la tabla de seguimiento; ahora el predeterminado es
`default`. Una base de conocimiento creada con el nombre antiguo antes de este
cambio sigue existiendo y se puede seguir borrando, pero no se puede ingerir nada
en ella — bórrala y crea una con otro nombre. Al hacerlo no se pierde nada: una
ingesta en esa colección nunca ha funcionado, porque construir el índice de
vectores sobre una tabla sin columna `embedding` falla.

Al eliminar una base se desvinculan y desactivan exactamente las fuentes de sincronización
que la registran, tenga quien tenga el nombre además. Conservan la configuración del conector, pero requieren una reasignación
y una reactivación explícitas antes de sincronizar de nuevo; otra base del mismo nombre no
las hereda.

Vaciar una base predeterminada también desvincula y desactiva sus fuentes: su
fila permanece, pero una fuente que siguiera en ella volvería a sincronizar el contenido
borrado. La ingesta por CLI rechaza un nombre reservado para un borrado pendiente hasta que se libere.

### Quién puede llegar a una colección { #who-may-reach-a-collection }

Las colecciones no son globales, y nadie dentro de una organización es "admin" a
estos efectos — aquí no hay roles en una ruta, solo permisos
([permisos](permissions.md)).

Una colección tiene dos nombres. Uno es la tabla de vectores donde viven los
fragmentos, una cadena que cualquier llamante puede escribir en una URL; el otro,
la fila de `knowledge_bases` que la posee, y solo esa fila conoce una
organización. **La fila es la autoridad**: cada ruta `/rag` y `/kb` resuelve el
nombre a través de ella, en `app/services/collection_access.py`, antes de tocar un
vector, un documento o una fuente de sincronización. El listado y las rutas por
recurso leen la regla de ese único sitio, porque fueron dos copias de ella —
`/rag/collections` filtrando por organización mientras `/rag/collections/{name}/info`
no lo hacía — las que una vez dejaron a un tenant leer los de otro.

Tres ámbitos en la fila, y no hay un cuarto:

| Ámbito | Puede leer | Puede escribir |
|---|---|---|
| `personal` | su propietario | su propietario, mientras sea miembro de la organización en la que la creó |
| `org` | `collections:view` que alcance la fila | `collections:edit` que alcance la fila |
| `app` | cualquiera en el deployment | el superadmin del deployment (`is_app_admin`) |

Una base con ámbito `app` no pertenece a ninguna organización, y el esquema lo
garantiza: su `organization_id` siempre está vacío. Por eso un agent no puede
vincularla - la publicación la rechaza igual que cualquier colección ajena a la
organización de quien publica -, mientras que el nodo Knowledge search de un
workflow, que solo pregunta quién puede leerla, sí puede buscar en ella.

"Alcanzar la fila" es `resolve_access`, la misma decisión que toma cada recurso
compartible: el ámbito del llamante para ese permiso, ampliado por cualquier grant
explícito sobre esa colección concreta. Un grant amplía lo que el rol permite y
nunca lo estrecha, así que **un Viewer con un grant explícito de `edit` puede
gestionar esa colección** — el caso que una barrera de rol rechazaría antes de
mirar siquiera. Por eso las rutas por recurso no llevan `require(...)` y le pasan
la decisión al servicio.

Lo que eso da, por operación:

| | |
|---|---|
| Búsqueda — `POST /rag/search`, y la herramienta de recuperación del agent | `collections:view`. Cada colección nombrada se resuelve antes de leer el primer vector, y una a la que el llamante no llega rechaza la búsqueda **entera** en vez de quedar excluida de ella sin más |
| Lectura — listar colecciones y documentos, estadísticas de una colección, el texto parseado de un documento o su archivo original, logs de sincronización y de ingesta | `collections:view`, y cada respuesta contiene solo las colecciones a las que ese llamante llega |
| Creación — una colección o base de conocimiento nueva | `collections:create` |
| Escritura — borrar una colección, subir, ingerir, reintentar, borrar un documento, configurar o cancelar una fuente de sincronización | `collections:edit` |
| `POST /rag/sync/local` | La única excepción, y conserva `is_app_admin`: su `path` nombra un directorio del **servidor** y no algo que posea un tenant, así que abrirlo a `collections:edit` le daría a cada miembro la lectura de archivos arbitrarios del servidor, ingeridos en una colección que luego puede buscar |

Un rechazo se informa como **"Collection not found"**, con el mismo mensaje y los
mismos detalles que produce una colección ausente. Cualquier otra cosa convierte
la API en un oráculo: estos nombres se derivan de cómo llama la gente a sus bases
de conocimiento, así que confirmar que `acme_handbook_d1fac1` existe en algún
sitio ya es información.

**Dentro de una colección no hay aislamiento por documento.** El acceso se decide
en la colección, así que llegar a una es llegar a todos sus documentos — que es lo
que hay que sopesar al decidir qué se ingiere dónde.

La búsqueda distingue los fragmentos por documento, página y número de
fragmento. Los resultados repetidos del mismo fragmento se combinan; en la
fusión de rankings cuenta como máximo una vez por lista.

Los fragmentos antiguos sin página conservan su numeración dentro del documento.
Si falta el número de fragmento, se usan el texto y el documento y la página
conocidos. No hace falta volver a indexar los documentos existentes.

### Archivar una base de conocimiento { #archiving-a-knowledge-base }

Una base que nadie usa puede archivarse en lugar de borrarse
(`POST /kb/{id}/archive`, con acceso de escritura a ella). Archivar no borra
nada: documentos, archivos, vectores, fuentes de sincronización y su
configuración se conservan. Mientras está archivada:

- es de solo lectura. Las subidas, los reintentos, las sincronizaciones
  manuales, los cambios de configuración y una prueba de embedding se rechazan
  con «Restore it first». Los documentos siguen pudiendo leerse y descargarse, y
  la base, sus documentos y sus fuentes pueden seguir borrándose;
- sus sincronizaciones programadas y la agrupación de lagunas de conocimiento no
  se ejecutan. Una sincronización encolada antes de archivar termina sin
  sincronizar, y también un documento subido y aceptado antes: falla con un
  motivo, y reintentarlo tras restaurar la base lo lee;
- los agents que la vinculan conservan el vínculo y la omiten al ejecutarse,
  igual que omiten una base que ya no existe. Sus specs no cambian, y publicar
  con el vínculo está permitido. El Builder y la página del agent dicen que la
  base está archivada y ofrecen **Restaurar** y **Desvincular**;
- los selectores, `GET /kb` y las herramientas de la plataforma que listan bases
  la dejan fuera; `GET /kb?include_archived=true` la lista.

Antes de archivar, `GET /kb/{id}/archive-impact` nombra los agents activos que
vinculan la base, entre los que quien llama puede inspeccionar, y cuenta el
resto. La base por defecto no puede archivarse. `POST /kb/{id}/unarchive`
restaura la base tal como estaba: los agents la buscan en su siguiente run, y una
fuente atrasada se sincroniza en la siguiente pasada. Las bases archivadas
siguen guardando sus documentos y vectores, así que cuentan allí donde se
cuentan bases.

### Acotar una búsqueda { #narrowing-a-search }

`POST /rag/search` y la herramienta de retrieval del agent aceptan un objeto `filters`
junto a la consulta. Cuatro dimensiones, todas selladas en cada chunk durante la
ingesta:

| Campo | Es |
|---|---|
| `source` | De dónde vino el documento — la subida, un conector de sincronización — de un vocabulario fijo |
| `document_type` | El filetype parseado, derivado en la ingesta en vez de suministrado |
| `organizational_unit` | La única dimensión puesta por el autor y dependiente del corpus |
| `date_from` / `date_to` | Un rango inclusivo sobre la fecha propia del documento |

**OR dentro de un campo, AND entre campos.** `source: ["upload", "google_drive"]`
casa con cualquiera de los dos; añadir `document_type: ["pdf"]` acota a los PDF de
entre esos dos. Un chunk sin valor para una dimensión filtrada **falla cerrado** — se
excluye en lugar de admitirse, así que un filtro nunca amplía lo que la consulta ya
alcanzaba. Una lista vacía se rechaza con 422 en vez de leerse como «casa con todo»,
la misma regla de rechazo antes que silencio que sigue el resto de esta página.

**Un filtro no llega a otro tenant.** La restricción de tenant se construye a partir
de la colección resuelta del propio llamante, nunca del cuerpo de la petición — no hay
campo donde nombrar uno — y se une con AND a la consulta antes de calcular el top-k,
de modo que un filtro selectivo no puede sacar una fila de fuera del ámbito. Una
colección app-scoped, de todo el deployment, se casa por *no llevar tenant sellado* en
vez de por una igualdad que toda organización incumpliría — y eso es lo que permite
que todos lean la base compartida sin que nadie lea la de los demás.

**Un filtro tampoco llega a otra base de conocimiento del mismo nombre.** El tenant
por sí solo no distingue cada par: una base de ámbito app y una base personal fuera de
toda organización no tienen ninguno, y la base de una organización y la base personal
de un miembro en ella tienen la misma organización. Por eso cada fragmento registra
también la base de conocimiento para la que se indexó, y la búsqueda, el recuento de
vectores, la búsqueda al reemplazar y el borrado leen solo los fragmentos de la propia
base; borrar un documento también elimina sus propios fragmentos que no registran
base. Un fragmento escrito antes de que los fragmentos registraran su base, y que la
actualización no asignó, coincide por su tenant como antes, salvo para una base
personal fuera de toda organización, cuya búsqueda y recuento no toman ninguno
([#2537](https://github.com/vstorm-co/agenticos/issues/2537)).

Borrar una base de conocimiento cuyo nombre de colección aún tiene otra base conserva
la tabla compartida, y el trabajo de limpieza encolado con el borrado elimina los
fragmentos asignados a la base borrada. Borrar una organización y borrar una cuenta
hacen lo mismo con las bases que eliminan, y también eliminar una colección
(`DELETE /rag/collections/{name}`), que además borra solo las filas de documentos de
esa base; en una base predeterminada conservada quita solo los fragmentos de los
documentos borrados, así que una subida hecha después conserva los suyos, y un
fragmento sin fila de documento se queda
([#2560](https://github.com/vstorm-co/agenticos/issues/2560)).

Borrar una base de conocimiento (`DELETE /kb/{id}`) mientras otra base tiene su
nombre también borra las filas de documentos sin asignar de su organización, con sus
archivos y fragmentos, salvo que otra base de esa organización tenga el nombre y aún
las liste: la misma regla que al eliminar una colección ([#2560](https://github.com/vstorm-co/agenticos/issues/2560)). En los demás casos,
los fragmentos sin asignar se quedan y coinciden por su tenant, y las filas de
documentos sin asignar siguen listadas en las bases de su tenant ([#2537](https://github.com/vstorm-co/agenticos/issues/2537)).

Cuando ninguna otra base tiene el nombre, ambas rutas y `rag-drop` borran las mismas
filas, con sus archivos: las filas de la propia base y las filas sin asignar de su
tenant. Para una base de organización o una base personal son las de su organización,
para una base app-scoped las que no tienen organización (las que escribe `rag-ingest`),
y para una base personal fuera de una organización ninguna.

Después, ambas rutas conservan la tabla si tiene un fragmento sin asignar que la base
no toma: un `rag-ingest` o una sincronización por CLI del operador en el nombre ya
tomado, o un fragmento de otro tenant. Un claim no puede rechazar contenido que llega
después, y quien llama no tiene autoridad sobre él. Solo se purgan los fragmentos que
la base toma, y las demás filas bajo el nombre se quedan como están.

Salvo en una base por defecto, que sigue en el nombre, este queda como lo deja
`rag-ingest`: ninguna base lo tiene, `rag-drop <name>` lo elimina y `claim` lo rechaza a
todos menos a un administrador de la aplicación y a una organización cuyos fragmentos
son los únicos que quedan ([#2747](https://github.com/vstorm-co/agenticos/issues/2747)).

Una escritura de chunks sin base retiene el nombre hasta su commit, así que la tabla
se consulta solo cuando ha terminado cualquier escritura de ese tipo que ya estuviera en
curso. Una escritura que llega al nombre mientras está reservado se rechaza, y el
archivo debe ingerirse de nuevo. El trabajo de limpieza solo elimina un nombre reservado,
así que repetirlo respeta una escritura hecha después de su primera eliminación.

Un documento grande puede retener el nombre durante varios segundos. Una creación
sobre el nombre (`POST /kb`, `POST /rag/collections/{name}`) espera un segundo y
después responde 409 pidiendo que se reintente, porque cada petición en espera ocupa
una conexión a la base de datos y suficientes de ellas hacen rechazar todas las demás.
Un borrado espera a que termine la escritura.

Una base personal fuera de una organización no toma ningún fragmento sin asignar,
aunque los fragmentos identificados por sus propias filas se eliminan con ella.
Un fragmento antiguo sin base, organización ni fila de seguimiento tiene un origen
desconocido. Conserva la tabla, pero **una base de ámbito de aplicación no puede
leerlo**, aunque un administrador adopte el nombre ([#2773](https://github.com/vstorm-co/agenticos/issues/2773)).

Una base de ámbito de aplicación solo adopta fragmentos globales sin asignar y filas
de seguimiento con `writer_kind: operator`. Las nuevas escrituras de `rag-ingest` y
sincronizaciones CLI registran ese origen; la ingestión de la plataforma registra
`document`, que persiste al eliminar un usuario o una base. La migración
`0300_unfiled_writer_provenance.py` no confía en etiquetas de origen antiguas,
conserva las atribuciones documentales ciertas y aísla los datos ambiguos como
`legacy_unknown`. Las lecturas sin asignar de una organización siguen limitadas a su tenant.

**Tras actualizar:** audita una colección conservada desde la shell del servidor.
El comando solo necesita la base de datos y muestra recuentos agregados, nunca contenido:

```bash
uv run agenticos cmd rag-unfiled-provenance <name>
```

Solo después de inspeccionar la fuente y confirmar que los datos globales sin
asignar de origen desconocido son una importación del operador para todas las
organizaciones, ejecuta:

```bash
uv run agenticos cmd rag-unfiled-provenance <name> --confirm-operator
```

Requiere confirmación interactiva (`--yes` la sustituye para automatizaciones).
La actualización es atómica y repetible; omite fragmentos y filas con origen
documental conocido. Mantén aislados los datos dudosos; vuelve a importarlos en su
base autorizada o elimínalos con el procedimiento del operador `rag-drop <name>`.
Adoptar el nombre en la consola nunca confirma el origen de los datos.

En otro caso, y siempre con `rag-drop`, el trabajo de limpieza elimina la tabla. Las
filas sin asignar de otro tenant bajo ese nombre se quedan, con sus archivos, porque
quien llama no tiene autoridad sobre ellas. Sin la tabla ya no hay nada detrás de
ellas, así que se marcan como fallidas: la siguiente base de ese tenant con ese nombre
las lista como fallidas, un documento subido hay que subirlo de nuevo y una
sincronización vuelve a indexar un documento sincronizado.

Antes, `DELETE /kb/{id}` dejaba las filas sin asignar del tenant detrás de la tabla
eliminada, todavía listadas como indexadas, y eliminar una colección borraba todas
las filas bajo el nombre, fuera del tenant que fuera
([#2568](https://github.com/vstorm-co/agenticos/issues/2568)).

Una subida o una sincronización que aún indexa un archivo para la base cuando se
borra no deja fragmentos. La escritura toma un bloqueo sobre la fila de la base que
choca con el del borrado, en la transacción que inserta los fragmentos: una escritura que llega segunda no
encuentra la base, no escribe nada y falla en el paso de indexación, y una escritura
que llega primera se confirma antes del borrado, cuya limpieza elimina después sus
fragmentos
([#2561](https://github.com/vstorm-co/agenticos/issues/2561)).

Tampoco deja fragmentos un documento suelto borrado mientras aún se indexa. Su
fila no tiene identificador de documento vectorial hasta que la ingesta lo
registra, así que el borrado puede no tener nada que eliminar; el worker que no
encuentra la fila al registrar el resultado encola, en la misma transacción, un
trabajo que elimina los fragmentos que acaba de escribir y se reintenta si la
eliminación falla. Un borrado que descubre el identificador recién registrado encola la misma
eliminación duradera con el identificador de la fila borrada
([#2565](https://github.com/vstorm-co/agenticos/issues/2565)).

Una sincronización local encolada para una base borrada antes de ejecutarse
termina con un error y no escribe nada
([#2561](https://github.com/vstorm-co/agenticos/issues/2561)).

Un agente busca en las bases de conocimiento a las que está vinculado con su propio
ámbito, sin volver a resolver sus nombres. Un agente vinculado a dos bases con el
mismo nombre busca en su ámbito combinado, excluyendo otras bases del mismo nombre.

Un agente solo vincula bases de su propia organización: las bases de la
organización y las bases personales creadas en ella. La publicación rechaza una
base de toda la aplicación y una base personal que su propietario creó en otra
organización. La lista de bases de conocimiento se las sigue mostrando al
propietario, porque puede leerlas. El selector de colecciones de un agente y el
de un especialista no las ofrecen. Una que un agente ya tiene sigue marcada y
señalada para que se pueda quitar. El paso Knowledge search de un workflow lee
toda base que quien llama puede leer y las sigue ofreciendo todas.

Una base personal conserva la organización en la que se creó y genera sus
embeddings con la clave de esa organización. Cuando su propietario deja esa
organización, puede seguir leyéndola, pero no puede subir archivos ni borrarlos,
y ya no se genera ningún embedding sobre ella: una subida en cola o una
sincronización hacia ella se detiene sin clave.

**`GET /rag/collections/{name}/filter-values`** responde con los valores de
`organizational_unit` realmente presentes en la colección, bajo ese mismo ámbito.
Existe porque esa dimensión es lo que escribieron los autores: adivinar un valor
devuelve vacío en silencio, y eso se lee como «no hay nada sobre el tema» en lugar de
«no existe esa unidad».

### Ediciones de un mismo documento { #editions-of-one-document }

Una base de conocimiento suele conservar todas las ediciones de un documento, cada una como un archivo propio. Qué archivos van juntos, y en qué orden, se guarda: el nombre del archivo no puede decidirlo, porque la gente guarda `doc_1` y después `doc_1_final`. Alguien con acceso de escritura a la base agrupa los archivos, da a cada uno una etiqueta y un lugar, y pone nombre al documento.

- Un grupo contiene archivos de una sola base, se llamen como se llamen, y un archivo está como mucho en un grupo. Un archivo que no pertenece a ninguna base no se puede agrupar.
- Los archivos pueden compartir lugar, por ejemplo un PDF y un DOCX o dos idiomas. Se busca en todos, salvo en los **duplicados**: un archivo marcado con `is_duplicate` repite otro de su mismo lugar y solo se busca en él si no se puede en ningún otro. El mismo archivo añadido dos veces no necesita marca, solo se busca en su copia más reciente.
- La edición **actual** es la última del orden que tiene texto en el que buscar. Hasta que un archivo nuevo se indexa, la anterior sigue siendo la actual.
- Un grupo en el que queda un solo archivo se mantiene. Un documento deshecho suelta sus archivos, y un patrón de nombres no vuelve a agruparlos.

**Una búsqueda lee solo la edición actual.** Las ediciones anteriores de un documento agrupado se dejan fuera en la propia consulta, antes de elegir los mejores pasajes, así que no ocupan lugar en los resultados. Esto vale igual para la herramienta del agente, `POST /rag/search` y el paso Knowledge search de un workflow. Un archivo sin grupo siempre se busca, por lo que una base sin grupos responde como antes.

La edición actual se elige antes que los demás filtros: un intervalo de fechas en el que solo cae una edición anterior no encuentra nada, en lugar de texto obsoleto. `filters.parent_doc_id` nombra un documento almacenado y lo lee, sea la edición que sea. El comando `rag-search` del operador lee todas las ediciones.

**`document` y `edition` buscan en un solo documento.** Los aceptan la herramienta del agente, `POST /rag/search` y el paso Knowledge search. `document` es el nombre de un documento, el de un archivo o parte de uno de ellos; no importan las mayúsculas, los espacios, `-` ni `_`. Solo, lee la edición actual, y `edition` elige otra por su etiqueta. Un nombre que encaja con varios documentos o con ninguno nunca se adivina: la API responde 400 con los nombres que funcionan en `details.names`. `document` no se puede combinar con `filters.parent_doc_id`.

`older_editions` en la respuesta nombra los documentos de los resultados cuyas ediciones anteriores se dejaron fuera, como mucho cinco con diez ediciones cada uno. Cada resultado tiene también su propio `older_editions`, con el `document` y las `editions` que se pueden pedir después. Una búsqueda devuelve hasta 50 pasajes (`limit`), tantos como se pueden configurar para un agente.

`GET /kb/{id}/editions` enumera los documentos con sus archivos, y los archivos indexados sobre los que nadie ha decidido. **Nada se guarda sin una vista previa**: `POST /kb/{id}/editions/preview` muestra en qué archivos se busca antes y después, con notas sobre lo que parece raro, y devuelve un `preview_token`. `POST /kb/{id}/editions` acepta el mismo cambio con ese token durante 30 minutos. Si un archivo o documento de la vista previa ha cambiado entretanto, responde 409 con el código `GROUPING_CHANGED`. Los archivos llegados desde entonces no impiden guardar.

**Una copia nueva conserva el lugar de la que reemplaza.** Es un archivo sincronizado de nuevo desde la misma dirección, o una subida con `replace` y el mismo nombre de archivo. Un archivo renombrado en su origen conserva su lugar cuando el origen tiene identificadores estables, como Google Drive y Dropbox. En S3 y en una carpeta local, un archivo renombrado es un archivo nuevo, sin grupo hasta que alguien lo añade. Lo mismo ocurre con una subida sin `replace`.

Un paquete de solución lleva los grupos junto con los documentos de la base. Cada guardado queda en el registro de auditoría.

**En la consola** se llaman **versiones** (*versions*) y están en la pestaña **Documents** de una base de conocimiento. Selecciona archivos y elige **These are versions of one document**, o abre el menú de un archivo y elige **Add to a document**. La versión más reciente está arriba. Sube o baja los archivos y revisa las etiquetas. Marca dos o más para elegir **Mark as duplicates** o **Same version, search both**. Cada cambio se comprueba solo, y después se activa **Save**. La tabla muestra la versión de cada archivo, si es la actual y de qué documento. El filtro que hay encima muestra solo las versiones actuales, solo las anteriores o los archivos sin agrupar. **Edit versions** y **Not a version of this document**, en el menú de un archivo, corrigen una agrupación. Un archivo que no es versión de nada se puede agrupar a mano más adelante.

En la pestaña **Search**, un resultado dice cuántas versiones anteriores tiene su documento. Elige una para hacer allí la misma pregunta: es la búsqueda que hace un agente con `document` y `edition`. **Passages** fija cuántos resultados se devuelven, al principio 5, como para un agente.

**Se puede desactivar en una base** con **Document versions** en sus ajustes, o con `editions_enabled` en `PATCH /kb/{id}`. Está activado por defecto. Desactivado, una búsqueda lee todos los archivos, ningún patrón agrupa nada y los controles se ocultan. Los grupos se conservan y vuelven a contar al activarlo. Los archivos llegados entretanto no se agrupan solos.

#### Agrupar por un patrón de nombres { #group-by-a-name-pattern }

Quien sabe cómo se llaman los archivos de una base puede dejar que los agrupen unos patrones de nombres. La vista previa y el guardado son las mismas dos llamadas, con todos los patrones de la base en `patterns`, como mucho 20. A un archivo lo lee el primer patrón con el que encaja:

```json
{"patterns": [
  {"template": "{name} rev {version}", "order": "letters", "automatic": true},
  {"kind": "regex", "template": "(?P<name>.+) v(?P<version>[\\d.]+).*", "order": "numbers"}
]}
```

| Parte | Significado |
|---|---|
| `{name}`, `{number}` | Qué documento es. Se necesita al menos uno; `{number}` son dígitos |
| `{any}` | Cualquier texto, que puede ser distinto entre ediciones |
| `{version}` | Obligatorio. `order` dice qué es: `letters` (Z antes de AA), `numbers` (1.9 antes de 1.10) o `dates` (2026, 2026-03, 2026-03-31, 31.03.2026) |
| Todo lo demás | Se compara tal como está escrito, sin distinguir mayúsculas. La extensión del archivo se ignora |

Para nombres que un patrón simple no puede describir, pon `kind` en `regex` (en la consola, **Regular expression**; un patrón simple se llama **Preset**). Nombra los grupos `name` o `number`, y `version`. La expresión tiene que encajar con todo el nombre del archivo sin su extensión, sin distinguir mayúsculas, y `version` tiene que ser del tipo que indica `order`. Una expresión que tarda demasiado, o que repite sus partes demasiadas veces, se rechaza.

La vista previa añade cada archivo indexado que encaja y sobre el que nadie ha decidido. Lo que alguien cambia o saca allí se guarda como decisión suya, y **un patrón nunca cambia lo que decidió una persona**. Cambiar o quitar patrones deja los documentos que crearon. Dos patrones nunca comparten un documento.

Con `automatic` activado, cada archivo nuevo que encaja se agrupa en cuanto se indexa. Se une al documento que tiene un archivo con el mismo nombre o número, o empieza uno. Una edición anterior que llega tarde va a su lugar en el orden y no pasa a ser la actual.

Un archivo **espera una decisión**, y entretanto se busca en él, cuando su nombre no encaja, cuando encajan dos documentos, cuando el nombre de su documento está ocupado o cuando su lugar no está claro. Es lo que ocurre tras un archivo como «B final» o en un orden que alguien cambió.

!!! warning "Déjalo desactivado en carpetas donde pueda escribir gente externa"

    Un archivo cuyo nombre encaja pasa a ser la edición actual en cuanto se indexa. Cada colocación automática queda en el registro de auditoría con los archivos que dejaron de buscarse, y se puede deshacer en un paso.

Un archivo colocado por el patrón se vuelve a colocar cuando cambia de nombre en un origen con identificadores estables, o se suelta cuando el nombre nuevo ya no encaja. Un paquete de solución lleva los grupos, pero no los patrones.

### De dónde sale la unidad organizativa { #where-the-organizational-unit-comes-from }

Dos escritores, y nada más la fija. Una **fuente de sincronización** lleva un valor por
defecto que hereda cada documento que trae — una carpeta compartida es de un
departamento, y nadie etiqueta mil archivos sincronizados de uno en uno. Una **subida**
nombra una para ese archivo, en el cuerpo multipart junto a `ingestion`, y queda
registrada en la propia fila del documento en lugar de pasarse al worker, de modo que
una ejecución encolada antes de que el campo existiera sigue funcionando.

La consola ofrece ambas: un campo en el último paso del asistente de sincronización y
otro en *How the next uploads are read and filed*, que se aplica a cada archivo añadido
hasta que se borra.

Es texto libre a propósito. El vocabulario es el que resulta usar el corpus de cada
despliegue, y `filter-values` informa de lo que la colección contiene realmente — una
lista cerrada habría que mantenerla antes de poder archivar el primer documento en algo.
Un valor en blanco no es un valor: se registra como *ninguna unidad*, así que la faceta
nunca ofrece una llamada `""`.

**No se rellena nada hacia atrás.** Un documento ingerido antes de que su fuente o quien
lo subió nombrara una unidad no lleva ninguna, y ninguna regla puede decidir a cuál
debería haber pertenecido. Ese documento queda excluido por cualquier filtro sobre la
dimensión — los fragmentos fallan en cerrado — hasta que se vuelva a ingerir. Hasta
[#1777](https://github.com/vstorm-co/agenticos/issues/1777) nada escribía el campo, así
que el filtro no coincidía con nada y `filter-values` respondía con una lista vacía para
cada colección en cada despliegue.

!!! warning "La vieja cadena `filter` está obsoleta"

    `POST /rag/search` aceptaba antes una cadena `filter` de la que solo
    `parent_doc_id == "<id>"` llegó a honrarse — cualquier otra cláusula se
    descartaba sin decir nada. Ahora acepta esa única expresión y **rechaza el resto
    con 400** en lugar de ignorarlo. Usa `filters`; dar a la vez la cadena y
    `filters.parent_doc_id` es un conflicto, también 400.

### Seguimiento de documentos { #document-tracking }


Los documentos ingeridos se registran en la base de datos SQL con el modelo
`RAGDocument`:

| Campo | Descripción |
|-------|-------------|
| `collection_name` | Colección de destino |
| `filename` | Nombre original del archivo |
| `filesize` | Tamaño del archivo en bytes |
| `filetype` | Extensión del archivo (sin punto) |
| `status` | `processing`, `done` o `error` — los miembros de `DocumentStatus`, y los únicos tres valores que guarda la columna. El recuento de *indexados* de una colección filtra por `done`; filtraba por un cuarto valor que nada ha escrito nunca hasta [#148](https://github.com/vstorm-co/agenticos/issues/148), así que cada base de conocimiento informaba de `indexed_count: 0` por muchos documentos que hubieran terminado |
| `error_message` | Qué falló, si `status` es `error` — véase abajo |
| `vector_document_id` | ID en el almacén de vectores |
| `chunk_count` | Número de fragmentos creados. Se registra desde [#147](https://github.com/vstorm-co/agenticos/issues/147); un documento ingerido antes tiene `0` y la tarjeta de su colección informa de menos de la cuenta hasta que se reingiera |
| `storage_path` | Ruta al archivo original (para reingesta o descarga) |
| `created_at` | Hora de inicio de la ingesta |
| `completed_at` | Hora de finalización de la ingesta |

**Una sustitución retira la fila a la que sustituye.** Cada camino de ingesta — la
subida, la CLI, una ejecución de sincronización — escribe una fila de seguimiento
*nueva*, mientras que una ingesta con `replace=true` borra el documento vectorial
al que sustituye e inserta otro. Así que la fila más antigua se queda describiendo
vectores que nadie tiene: su `chunk_count` se sigue sumando a los totales de la
colección, y su vista de contenido parseado no tiene nada que leer. Por eso
completar una ingesta borra las filas de seguimiento que apuntan al documento
vectorial al que sustituyó, junto con sus copias guardadas del archivo. Sin eso,
un directorio sincronizado cada noche informaba de una colección que crecía su
propio tamaño cada noche.

**Un documento sincronizado no conserva original, y lo dice.** El camino de subida
guarda una copia bajo `rag/{collection}` y una sincronización no: los bytes de un
archivo sincronizado viven en el sistema del que vino, y replicar cada uno de
ellos en el disco de este deployment para que funcione un botón es un coste por
corpus en vez de por fallo. Así que `storage_path` está vacío en estos y `has_file`
es falso, que es lo que tiene que leer una superficie que ofrezca una descarga.
**Volver a ejecutar la sincronización es el reintento** — desde
[#990](https://github.com/vstorm-co/agenticos/issues/990) omite todo lo que no ha
cambiado y vuelve a traer exactamente lo que no tiene documento, así que reintentar
cuatro fallos de cuarenta cuesta cuatro transferencias y no cuarenta.

**Cada camino abre la fila antes de indexar el archivo.**

Escrita después, una fila cuya escritura fallaba — un parpadeo de la base de
datos, un nombre más largo que la columna — dejaba el documento vectorial
almacenado y sin seguimiento. La siguiente ejecución `new_only` casaba entonces su
hash y *omitía* el archivo antes de llegar a la escritura, así que seguía siendo
buscable, invisible e imborrable para siempre.

El peor caso de este orden es una fila que dice `processing` junto a un documento
que terminó, lo cual es visible y se puede borrar.

La sincronización por conector dejó de escribir después en
[#992](https://github.com/vstorm-co/agenticos/issues/992), y la de directorio
local en [#997](https://github.com/vstorm-co/agenticos/issues/997) — que además le
dio fila y motivo a un archivo sincronizado localmente que no se puede parsear. No
tenía ninguna de las dos cosas, así que un log de sincronización que decía que
cuatro de cuarenta habían fallado no nombraba ninguno.

**Una fila sincronizada dice qué archivo sigue**, en `source_path`:
`gdrive://<id>`, `s3://bucket/key`, o una ruta absoluta para una sincronización
local o de la CLI. Eso es lo que retira un intento anterior sobre el *mismo
archivo* — un parseo fallido no escribe vectores, así que la retirada de
`complete_ingestion` no tiene nada con lo que casar y antes sobrevivían las dos
filas, una más por cada fallo, contando cada una para el `document_count` de la
colección ([#996](https://github.com/vstorm-co/agenticos/issues/996)).

**Una subida no guarda dirección**, y por eso no retira nada. Su único nombre es un
nombre base, que no es una dirección: dos personas pueden subir dos `report.pdf`
distintos y, con `replace=false`, querer que existan los dos. Retirar por ese
nombre borraría la fila fallida del primero — su diagnóstico, su reintento y su
archivo guardado — para un llamante que no pidió nada de eso. Una dirección `NULL`
no casa con ninguna comparación, que es la respuesta que se quiere y no una que
haya que esquivar, y es lo que tiene cada fila escrita antes de existir la columna.

Cuatro cosas deciden qué puede llevarse una retirada, y cada una de ellas se
equivocó primero:

- **Por dirección, nunca por nombre de archivo.** Esa es la colisión que
  [#990](https://github.com/vstorm-co/agenticos/issues/990) quitó del lado de los
  vectores, alcanzada desde el otro extremo: `a/readme.md` y `b/readme.md` en un
  mismo bucket comparten nombre base, así que casar por nombre borra la fila del
  otro archivo.
- **En el ámbito de la fila nueva, nunca por nombre de colección.** Un nombre no
  es único, así que dos organizaciones, o dos bases de una, pueden sincronizar la
  misma ruta en él. Una fila archivada en una base retira solo las filas que esa base
  lista —las suyas y las sin base de su tenant—, y una fila sin base solo las filas
  sin base de su propia organización ([#2747](https://github.com/vstorm-co/agenticos/issues/2747)).
- **`ERROR`, no "no tiene id de vector".** Son conjuntos distintos, y tratarlos
  como uno solo es una carrera: una fila `PROCESSING` pertenece a un intento aún
  en curso, y de dos ingestas solapadas de un mismo origen la segunda borraría la
  fila viva de la primera — tras lo cual la primera termina, sustituye los
  vectores y no encuentra fila que completar.
- **Una *sustitución* fallida no es una ingesta fallida.** `ingest_file` inserta el
  documento nuevo antes de borrar aquel al que sustituye, así que un borrado que
  lanzaba una excepción devolvía un error mientras los vectores estaban ahí — una
  fila `ERROR` sin id de vector, que el siguiente intento retiraría dejándolos
  huérfanos. Que la inserción haya funcionado es toda la respuesta: el documento
  antiguo que queda se registra en el log, y un duplicado que alguien puede ver y
  borrar no es un fallo del que informar.

La sincronización por conector no escribía fila alguna hasta
[#992](https://github.com/vstorm-co/agenticos/issues/992) — la frase de arriba
valía solo para la subida, la CLI y la sincronización *local*. Un documento de una
carpeta de Drive era buscable e invisible: ausente de la pestaña Documents de la
base de conocimiento (`GET /kb/{kb_id}/documents` lee `get_for_kb`), ausente del
propio `document_count` de la colección, inalcanzable por un borrado, y un fallo
era un número en el log de sincronización sin motivo por archivo en ningún sitio.

Las ingestas fallidas se pueden reintentar con `POST /rag/documents/{id}/retry`.
Vuelve a leer `storage_path` — la copia que la subida guardó exactamente para esto
— y despacha el parseo otra vez, sustituyendo lo que indexara el intento fallido.
Un documento que no falló, o que no tiene archivo guardado — uno anterior a que
las subidas guardaran el suyo, o uno que ingirió una sincronización — se rechaza
con un 400 en vez de pasar a `processing`
([#441](https://github.com/vstorm-co/agenticos/issues/441)).

Los ajustes propios de una colección están en **Edit**, en la cabecera de su
página: el nombre, el proveedor de embeddings, la clave y la dirección (el modelo
sigue siendo el de la creación y un cambio se prueba antes) y cómo se analizan los
documentos. Quién puede buscar en ella se muestra, pero es fijo; **Share** da
acceso a personas y grupos. **Upload
with different settings…**, en el menú del botón **Upload**, fija cambios solo
para las próximas subidas y deja la colección como está. Un administrador del
deployment que crea una colección ve también **Every organization
(deployment-wide)**: una colección app-scoped, que solo puede nombrar conexiones
de todo el deployment y providers sin clave.

En la consola, un documento fallido tiene un icono de reintento junto a **Failed**
para quien puede editar la colección. Un reintento parsea con los ajustes de la
colección tal como están al pulsarlo, y los registra en el documento. Así, un
escaneo que falló con el OCR apagado se reintenta tras activar el OCR, sin volver
a subirlo. Se rechaza el reintento cuando el parser actual ya no lee el formato
del archivo, y el documento conserva sus ajustes. Un reintento sustituye solo lo
que dejó su propio intento fallido; otra subida del mismo archivo sigue en la
lista.

Los cambios pendientes para las próximas subidas (**Upload with different settings…** en el menú del
botón **Upload**, luego **Apply**) se aplican también al reintento, en lugar de los que tenía el archivo al
subirse. Sin ninguno pendiente - tras **Revert** - el reintento lee solo con los
ajustes de la colección.

Por la API, `POST /rag/documents/{id}/retry` sin cuerpo conserva los cambios con
los que se subió el archivo; un `ingestion_override` en el cuerpo los sustituye,
y uno vacío significa solo los ajustes de la colección. Un reintento nunca
sustituye otra subida del mismo archivo, aunque la subida original pidiera
sustituir: para eso, vuelve a subir el archivo con `replace=true`. **Revert** en el
aviso descarta los cambios pendientes.

El reintento también rechaza un documento de una organización sin asignar a ninguna
base de conocimiento: sus fragmentos se escribirían para todo el deployment, donde la
base de la organización que lo lista no lee, así que hay que subirlo de nuevo. Uno
sin organización es de una base app-scoped, que lee ahí, y se reintenta
([#2568](https://github.com/vstorm-co/agenticos/issues/2568)).

### Qué dice una ingesta fallida { #what-a-failed-ingest-says }

`error_message` es una columna almacenada, que se muestra en la página de
documentos y en el historial de sincronización de una fuente a todo el que pueda
ver la colección. Así que lleva un resumen y no lo que dijera el cliente que
falló:

```
The document could not be indexed (AuthenticationError) - check the
collection's embedding credential, then retry the upload. The worker log has
the full error.
```

Tres partes, y cada una está por un motivo. **La etapa** — parsear, indexar,
registrar el resultado o una sincronización entera — es lo único que el lector no
puede deducir después, y separa un archivo que el parser de esta colección no lee
de una credencial que el provider rechazó. **El tipo de la excepción** se conserva
porque un nombre de clase es un símbolo: dice que la credencial fue rechazada o
que el sistema de arriba agotó el tiempo sin nombrar al host que lo dijo. **El
consejo** es lo que el lector puede hacer de verdad.

Un mismo fallo lo informan hasta tres handlers — la etapa que lo lanzó, la
comprobación de que un fallo devuelto no es `done` y la red de seguridad del flow
— y el **primero** que lo registra se queda con la fila, porque es el más interno
y el más específico. Un reintento limpia el mensaje, así que el siguiente intento
registra el suyo.

Un rechazo que esta plataforma lanzó ella misma se pasa entero, en cambio, porque
su mensaje está escrito aquí y es lo más útil que se puede mostrar: *"No embedding
credential is configured for this collection"*, *"Organization monthly budget
exhausted: $40.15 spent of $40.00 limit"*.

Lo que **no** se guarda es el texto del cliente que falló. Un SDK de provider,
`httpx`, `boto3` y el cliente de Google Drive ponen la petición que hacían en su
mensaje de excepción, a menudo un endpoint, un host interno, un bucket o una URL con
una clave en su query string — y, a diferencia de un cuerpo de error HTTP, una
columna la relee semanas después quien abra el documento fallido.

No se pierde: todas estas llamadas lo registran con `logger.exception`, así que el
log del worker tiene el mensaje y la traza, y un job que relanza tiene su tipo, su
mensaje y los últimos frames en su fila de `background_jobs`, donde solo los lee el
propietario del despliegue. `app/services/rag/failures.py` es donde se separan la
columna y el log.

El log es un público más pequeño que la columna, no uno seguro — trata el log de
un worker como algo que solo leen los operadores, y consulta [#440] para ver por
qué el filtro de redacción que trae este deployment no lo limpia hoy por hoy.

[#440]: https://github.com/vstorm-co/agenticos/issues/440


### Operaciones de sincronización { #sync-operations }

Las operaciones de sincronización se registran con el modelo `SyncLog`, que anota
la fuente, el modo, el total de archivos, los recuentos de
ingeridos/actualizados/omitidos/fallidos y los tiempos. El historial se consulta
con `GET /rag/sync/logs`.

**A qué documento guardado corresponde un archivo es una sola pregunta, y una
pregunta indexada.**

`IngestionService.existing_document` se la pasa a `find_existing_document` del
almacén, que busca el documento por una clave de metadatos cada vez —
`source_path`, luego un `filename` que el documento no haya direccionado bajo otra
ruta, luego `content_hash` — en ese orden de precedencia, parando en el primer
acierto.

Responde con el id del documento **y** con su `content_hash` guardado, y los dos
vuelven juntos a propósito: son hechos sobre *un* documento. Calculados por
búsquedas separadas con reglas distintas podrían discrepar, así que una
sincronización comparaba el hash de un archivo vivo con el de otro documento y o
bien reembebía cada noche un archivo sin cambios o bien omitía como actual uno que
sí había cambiado ([#548](https://github.com/vstorm-co/agenticos/issues/548)).

`PgVectorStore` sirve cada búsqueda desde un índice **hash** sobre esa clave de
metadatos. Hash y no btree, porque las búsquedas son solo de igualdad y un
`source_path` no tiene cota — un btree fallaría su límite de tamaño de fila y se
llevaría la ingesta por delante.

Los índices se construyen con la tabla de tiempo de ejecución y se rellenan en las
colecciones más antiguas con la migración `0058_backfill_rag_lookup_indexes`. Eso
convierte la comprobación en un puñado de sentencias indexadas, en vez de la
lectura de la tabla `rag_<collection>` entera en la memoria del worker que era
antes — una vez por documento ingerido, en una colección que podía tener cientos
de miles de fragmentos
([#1102](https://github.com/vstorm-co/agenticos/issues/1102), la mitad de ingesta
de [#27](https://github.com/vstorm-co/agenticos/issues/27); la otra mitad paginó
el listado de documentos seguidos).

Queda un respaldo en la clase base que responde leyendo el listado, para un
almacén que no tenga índice en el que apoyarse.

`new_only` omite un archivo cuyo hash guardado coincide, `update_only` omite uno
que no ha cambiado e ignora uno que es nuevo, y `full` sustituye todo lo que casa.
Un almacén que no puede responder al listado se trata como "sin coincidencia" y no
como una coincidencia: una consulta fallida no es prueba de que un documento esté
ausente, pero actuar como si un documento *estuviera* presente borraría uno.

**Los dos flows, y tienen que estar de acuerdo.** Una sola columna `sync_mode`
alimenta a un directorio local y a un conector por igual, así que un modo que
signifique una cosa para cada uno es el defecto haga lo que haga cualquiera de los
dos por su cuenta.

Una sincronización por conector no implementaba nada de esto hasta
[#990](https://github.com/vstorm-co/agenticos/issues/990). `sync_mode` solo
llegaba al argumento `replace` de `ingest_file`, e `ingest_file` nunca omite — así
que con el `new_only` por defecto el documento anterior ni se encontraba ni se
borraba y se insertaba una **segunda copia** en cada ejecución.

Una semana de sincronizaciones nocturnas eran siete copias de cada fragmento,
clasificadas unas contra otras en cada búsqueda y pagada cada una en embeddings.
El contador de `skipped` de al lado se inicializaba y nunca se incrementaba, que es
un log de sincronización informando con toda verdad de `skipped=0` cada noche.

Dónde se decide difiere entre ambos, porque los bytes de un archivo remoto
cuestan traerlos. `update_only` no necesita bytes para omitir un archivo que
nunca ha visto, así que esa respuesta se da antes de la descarga; un hash sí, así
que un archivo sin cambios se reconoce después de una descarga y antes del
embedding, que es la mitad cara. Un conector que indica una revisión que sigue al
contenido, como el hash de contenido de Dropbox, permite que una ejecución
posterior omita un archivo sin cambios también antes de la descarga.

Un documento guardado que no lleva
`content_hash` se reingiere en vez de darse por actual: omitir un archivo que
puede haber cambiado es la respuesta que nada corrige después. Un archivo
sustituido se cuenta como **actualización** y no como ingesta, leído de
`replaced_document_id` y no de la frase que devuelve el resultado.

**Dos cosas sobre el emparejado, y las dos deciden si un documento sobrevive.**

El penúltimo recurso de `existing_document` es un emparejado por *nombre de
archivo*, y existe para que un archivo subido por el navegador y sincronizado más
tarde desde la carpeta de la que vino se sustituya en vez de duplicarse — una
subida guarda su nombre de archivo como su `source_path`, así que los dos coinciden
y sigue siendo alcanzable por nombre.

Un documento que nombra una dirección **distinta** no es candidato para eso. En un
bucket con `a/readme.md` junto a `b/readme.md`, la segunda clave encontraba por
nombre el documento de la primera, así que un contenido igual lo omitía y un
contenido distinto sustituía al primero — de cualquiera de las dos formas una
primera sincronización no podía quedarse con los dos, y no decía nada.

La misma colisión se daba con dos archivos locales de un mismo nombre en
directorios distintos.

Y una sustitución **inserta antes de borrar**. `insert_document` es donde se
calculan los embeddings, así que un provider que rechazara entre las dos sentencias
dejaba antes a la colección sin ninguno de los dos documentos — de forma
permanente, porque una ingesta fallida se devuelve en vez de lanzarse y nada la
reintenta. Tener los dos durante lo que dura una inserción es un estado que una
búsqueda sobrevive; no tener ninguno, no.

El historial de una fuente está en `GET /kb/{kb_id}/sync-sources/{source_id}/logs`.
La fuente debe pertenecer a esa base; de lo contrario, la ruta devuelve **404**.
Cada ejecución guardada conserva su base y organización originales como límite
de acceso: reasignar una fuente no concede a la nueva base acceso a ejecuciones
privadas anteriores. El filtrado se aplica antes del límite de página. Las
ejecuciones antiguas sin una base guardada siguen atribuyéndose mediante su fuente.
Al eliminar una base registrada se archiva el vínculo histórico con la fuente antes de borrar el identificador de la base, para que el historial no quede visible mediante una fuente reasignada.

La reconciliación, las reclamaciones de documentos sin cambios y el seguimiento
de vectores usan el ámbito documental de la base de destino. Reasignar una fuente
borra su estado de sincronización en caché y su último estado; la finalización de
una ejecución admitida para el destino anterior no puede restaurarlos.

### Qué no le corresponde decidir a una fuente de sincronización { #what-a-sync-source-is-not-allowed-to-decide }

!!! danger "Quien pueda dejar un archivo en una carpeta compartida elige la cadena que gestionará la siguiente sincronización"

    Dos de esas cadenas se tomaban antes al pie de la letra: un nombre de archivo
    que era una ruta (`../../../../home/app/.ssh/authorized_keys` es un nombre
    legal en Drive), y un id de carpeta que llegaba al lenguaje de consulta de
    Drive. `remote_names.py` rechaza los dos, y `BaseSyncConnector` - no un
    conector - decide dónde aterriza un byte, así que un conector añadido después
    hereda el rechazo en vez de tener que acordarse de él.

El contenido de una fuente no es del deployment para fiarse de él, y en una
carpeta de Drive compartida fuera de la organización ni siquiera es del tenant:
compartir es *para lo que sirve* compartir una carpeta.

!!! danger "Un nombre de archivo es una etiqueta, no un componente de ruta"

    `../../../../home/app/.ssh/authorized_keys` es un nombre de archivo legal en
    Drive, y el conector escribía `dest_dir / file.name` tal cual — fuera del
    directorio temporal que había hecho el worker, allá donde su uid pudiera
    escribir, y luego ingería desde ahí.

El nombre se reduce ahora a su último componente, y el resultado se *resuelve y se
confirma* como hijo del directorio de sincronización. Así que `..`, sus
codificaciones, sus imitaciones y un enlace simbólico ya presente en el directorio
son **una sola pregunta** en vez de una lista de grafías que hay que mantener al
día.

Un nombre que no es componente alguno — `..`, `.`, `/` — se rechaza. Cualquier otra
cosa aterriza dentro como un archivo.

**El destino es la respuesta de `BaseSyncConnector`, no la de un conector.** A una
implementación se le entrega una ruta y escribe en ella (`_fetch`), que es lo que
hace que un conector añadido después herede el rechazo en vez de tener que
acordarse de él.

**Un id de carpeta llega a un lenguaje de consulta.** La consulta de Drive envuelve
un id de padre en comillas simples, así que `x' in parents or name contains 'salary`
es una consulta bien formada y más amplia. Un id de carpeta se comprueba ahora
contra lo que Google puede emitir — letras, dígitos, `-` y `_` — allí donde se
construye la consulta, que es el único embudo por el que pasan tanto la carpeta
configurada como el id de cada subcarpeta. `validate_config` hace la misma
pregunta, así que un valor hostil lo responde la ruta que lo aceptó y no un log de
sincronización una hora después.

**Una fuente de Google Drive funciona con su propia credencial o no funciona.** El
conector caía antes a `GOOGLE_DRIVE_CREDENTIALS_FILE` siempre que faltaba
`service_account_json`, lo que significaba que el id de carpeta de un tenant
elegía qué se listaba bajo la cuenta de servicio del *operador* y todo lo que se
hubiera compartido con esa cuenta. Esa caída ya no existe; el ajuste sirve ahora
únicamente al comando de CLI `rag-sync-gdrive`, que un operador ejecuta desde su
propio shell.

### La credencial es un secreto del vault, no un campo de configuración { #the-credential-is-a-vault-secret-not-a-config-field }

!!! danger "Una credencial nunca va en el `CONFIG_MODEL` de un conector"

    `sync_sources.config` dice cómo *encontrar* los documentos. Lo que autentica es
    un secreto del vault que la fuente nombra en `secret_id` - y no hay caída de
    ámbito de deployment, porque una caída significa que el id de carpeta de un
    tenant elige qué se lee bajo la identidad del operador.

Lo que la fuente nombra en `secret_id` es un `gcp_service_account` para Drive, un
par `aws_credentials` para S3 o un `git_token` para un repositorio Git, declarado
por el conector como `SECRET_KIND` y ofrecido al asistente como `secret_kind` en
el listado de conectores.

Antes estaba en `config`, cifrado por `app/core/crypto.py` — una sola clave Fernet
de ámbito de deployment sobre la credencial de cada tenant, que es justo la
debilidad que el vault existe para eliminar, y el único sitio donde el "no hay un
segundo mecanismo" de `CLAUDE.md` no era cierto. Ese módulo ya no existe
([#937](https://github.com/vstorm-co/agenticos/issues/937)). De ahí salen tres
cosas:

- **Una credencial se añade una vez y se referencia.** Cinco bases de conocimiento
  alimentadas desde una carpeta de Drive significaban antes el mismo JSON pegado
  cinco veces, rotado cinco veces y revocado en cinco sitios. Clonar una
  integración ahora copia la referencia.
- **El asistente ofrece lo que tiene la organización**, filtrado al tipo que el
  conector necesita, y enlaza al Vault cuando no hay ninguno — `InlineSecret` no se
  usa aquí porque solo gestiona `api_key`, y una cuenta de servicio es un
  formulario de varios campos cuyo sitio honesto es el Vault.
- **El servicio rechaza una configuración que lleva una credencial.** Enviar los
  nombres de campo antiguos se responde con "a credential does not go in a
  source's configuration", en vez de descartarlos para que la fuente se guarde y
  luego no pueda autenticarse.

Leerla ocurre donde hay una sesión y un tenant: el worker abre el secreto para la
organización de la propia fuente y se lo entrega al conector junto a la
configuración. Un conector no puede llegar al vault por sí mismo, y una fuente
cuyo secreto se ha borrado no sincroniza más — los conectores no tienen caída de
ámbito de deployment y no deben adquirir una.

### Quién acaba pudiendo leer lo que una fuente ingirió { #who-ends-up-able-to-read-what-a-source-ingested }

**La colección es la frontera de permisos, y el alcance de una fuente son los
permisos de su credencial estrechados por su propia configuración.** Una fuente de
sincronización ingiere exactamente en una colección, el acceso se decide en la
colección (véase [Quién puede llegar a una colección](#who-may-reach-a-collection))
y dentro de una no hay aislamiento por documento — así que **todo lo que esa fuente
lee pasa a ser legible por todo el que pueda leer esa colección.**

Las dos mitades de ese alcance no son igual de fiables, que es la parte que
conviene saber.

Una fuente de Drive está acotada por su `folder_id` y una de S3 por su `bucket` y
su `prefix`, así que una credencial amplia apuntada a una carpeta ingiere una
carpeta.

Pero `config` es un campo de la fila, editable por cualquiera que tenga
`collections:edit` sobre esa colección.

!!! warning "La configuración estrecha el alcance y no se puede confiar en que lo mantenga estrecho"

    Los permisos de la propia credencial son un techo que nada en este producto
    puede subir.

    Un token de Confluence válido para toda la instancia, en una fuente que alguien
    reapunta luego a un espacio más amplio, publica la instancia entera a cada
    miembro que tenga `collections:view`. El mismo token acotado a un espacio no
    puede, diga lo que diga la configuración.

Esa es una decisión que alguien tiene que tomar, y la respuesta de la plataforma es
hacerla **explícita en vez de ingeniosa**. La alternativa — replicar las ACL de
cada fuente en el almacén y filtrar en la recuperación — no está en la hoja de
ruta, y los motivos merecen decirse para que no se vuelva a proponer como una
victoria obvia:

- **No hay un mapa de identidades.** Una ACL de SharePoint nombra principales de
  Entra, una de Confluence nombra cuentas de Atlassian, y ninguna es una fila de
  `organization_members`. Adivinar la correspondencia por dirección de correo es
  como una plataforma le da al documento correcto acceso a la persona equivocada.
- **Una ACL es un blanco móvil.** Un permiso cambiado en la fuente es invisible
  aquí hasta la siguiente sincronización, así que una ACL replicada es
  *autorización caducada* — peor que ninguna, porque parece una respuesta.
- **Un crawler no tiene ACL en absoluto**, y la de un repositorio de git es la de
  la plataforma que lo aloja y no la del documento. Un modelo que solo funciona
  para dos de los conectores candidatos no es el modelo.

Así que la regla para quien crea una fuente, y lo que un paso del asistente tiene
que decir: **acota la credencial, no solo la configuración.** Una cuenta de
servicio compartida en una sola carpeta, una app de Entra consentida para un sitio
y no para un tenant, una app de Dropbox con acceso App folder, un token de
Confluence limitado a un espacio — esa es la mitad
del alcance que una edición de la fuente no puede ampliar. Apuntar una credencial
amplia a una colección `personal` estrecha los lectores pero no lo que se ingirió;
una credencial estrecha en una colección `org` es la forma a la que hay que
apuntar.

**Quién lo decidió queda registrado.** Crear, clonar, reapuntar y borrar una fuente
escriben cada uno una entrada de auditoría - `sync_source.created`, `.updated`,
`.deleted` - que nombra al actor, el conector, la colección y el *id* del secreto,
nunca el documento de configuración. Una actualización que mueve la fuente a otra
colección registra también la que dejó, porque si no un cambio de nombre y un
cambio de audiencia son la misma entrada. Un clon se registra como una creación que
nombra la fila de la que salió: apunta a otra colección una credencial que alguien
ya había acotado, así que su audiencia cambia mientras que nada de la credencial lo
hace (#983).

**Y se dice antes del hecho, no solo después.**

El último paso del asistente — el que decide la colección — nombra la credencial y
la audiencia *juntas*, porque el par es la decisión:

> *"&lt;credential&gt; can read whatever it has been granted, and everything it
> ingests becomes searchable in &lt;collection&gt; by …"*

Un conector que no autentica con nada no tiene credencial que nombrar, y la frase
no se la inventa. Tampoco nombra una cuyo lector no tenga `secrets:view`.

Cada ámbito termina esa frase de forma distinta — `personal` es su propietario,
`org` es todo el que pueda ver la colección, `app` es cualquiera en el deployment —
y una integración archivada bajo ninguna base de conocimiento dice que todavía
nada puede buscarla.

La frase no espera al *selector* de colección, que solo aparece cuando hay más de
una colección entre las que elegir. El caso desde el que se archivó esto es una
base de conocimiento que ofrece exactamente una, donde no hay nada que elegir y la
consecuencia es la misma (#982).

Clonar también lo dice, y por el motivo de arriba: es la única forma de cambiar la
audiencia de una fuente desde la propia UI de este producto. Reapuntar una
existente es un `PATCH` sobre `collection_name` a `/rag/sync/sources/{id}`. El
editor de fuentes de la pestaña **Sync** de una base de conocimiento no lo envía,
y el `PATCH /kb/{kb_id}/sync-sources/{source_id}` propio de esa base rechaza un
`collection_name` que nombre otra base - así que se llega a ello por la API y por
la CLI, donde la entrada de auditoría de arriba es lo que lo registra.

### Qué debe traer un conector nuevo { #what-a-new-connector-owes }

Un conector es `list_files` + `_fetch` + un `CONFIG_MODEL`, y las llamadas a la
API son la parte barata. `CONFIG_MODEL` es un modelo de Pydantic de los campos de
configuración; el listado publica su `model_json_schema()` como `config_schema`,
así que el asistente dibuja el formulario con `SchemaForm` - la misma forma que
publica una capability
([#1093](https://github.com/vstorm-co/agenticos/issues/1093)).

**Un almacén de objetos es menos que eso**: S3, Azure Blob y GCS son un conector
con tres clientes, así que `ObjectStoreConnector` sostiene el bucle de listado, la
dirección `<scheme>://<container>/<key>` y el salto de los marcadores de
directorio, y una subclase aporta un cliente, un `SCHEME` y qué campo del
`CONFIG_MODEL` nombra el contenedor - `bucket` para S3 y GCS, `container` para
Azure. `S3Connector` es esa subclase
([#988](https://github.com/vstorm-co/agenticos/issues/988)); sus dos hooks son
bloqueantes a propósito, porque los tres SDK lo son, y la clase compartida los
ejecuta en un hilo de worker.

Hay tres cosas que no son baratas, y un conector sin ellas es una factura o una
sorpresa en vez de una funcionalidad:

- **Una señal de cambio.** El camino de sincronización compara una desde
  [#990](https://github.com/vstorm-co/agenticos/issues/990), y lo que compara es un
  `content_hash` de los bytes — lo que significa que descarga un archivo para
  averiguar que no había cambiado. Eso ahorra el embedding y no la transferencia.
  Un conector que sepa responder a "¿ha cambiado?" *sin* los bytes debería decirlo
  en su docstring — un token `delta` de Graph, el `version.number` de una página,
  un sha de commit, un `ETag` de HTTP — porque una señal que el flow pueda leer
  antes de la descarga es la diferencia entre una sincronización nocturna que
  cuesta un listado y una que cuesta la carpeta entera. `content_hash` es el
  recurso de reserva para cuando el sistema remoto no ofrece ninguna.
- **Una credencial acotada en la fuente.** Véase la sección anterior. El
  `SECRET_KIND` de un conector dice qué forma tiene la credencial; nada en la
  plataforma puede decir con cuánta amplitud se emitió, y por eso la orientación va
  donde se crea la fuente.
- **Un recuento de archivos que alguien haya pensado.** Leer el listado de
  documentos de una colección sigue siendo un escaneo completo
  ([#27](https://github.com/vstorm-co/agenticos/issues/27)), así que un conector
  que traiga miles de archivos convierte esa paginación en urgente y no en un
  detalle.
- **Un listado que sabe si está completo.** Una sincronización elimina los
  documentos que su fuente trajo antes y ya no lista, así que `list_files`
  responde con un `RemoteListing` cuyo `complete` dice si lo que nombra es todo.
  Un listado que termina o lanza una excepción está completo por construcción.
  Uno que puede detenerse a medias - el crawler web en su límite de páginas, o
  tras una página que agotó el tiempo de espera - dice `complete=False`, y ese run
  no elimina nada
  ([#984](https://github.com/vstorm-co/agenticos/issues/984)). La eliminación se
  acota por `rag_document_claims`, no por `source_path`: dos fuentes pueden
  alimentar una misma colección y listar el mismo documento, así que cada fuente
  que lista un documento lo reclama. Una fuente que deja de listarlo retira su
  reclamación, y el documento se elimina solo cuando ninguna fuente que alimenta
  la colección lo sigue reclamando
  ([#1879](https://github.com/vstorm-co/agenticos/issues/1879)).

**Un conector de sincronización no es un servidor MCP.** MCP es cómo un agent llega
a un producto *en vivo*, a mitad de run; una fuente de sincronización es una
extracción masiva programada con detección de cambios cuya salida son fragmentos en
pgvector. Notion-como-herramienta es un servidor MCP; Notion-como-corpus es un
conector. Varios candidatos son honestamente las dos cosas, y la pregunta que hay
que responder antes de escribir uno es qué mitad se está construyendo — véase
[mcp](mcp.md).

Qué conectores se están construyendo, y en qué orden, se decide en
[#938](https://github.com/vstorm-co/agenticos/issues/938): un crawler web
([#984](https://github.com/vstorm-co/agenticos/issues/984), publicado como el
conector `web` - véase la
[configuración de un sitio web](howto/configure-sync-sources.md#website-setup)),
SharePoint y OneDrive
([#985](https://github.com/vstorm-co/agenticos/issues/985), publicado como el
conector `sharepoint` - véase la [configuración de SharePoint y
OneDrive](howto/configure-sync-sources.md#sharepoint-and-onedrive-setup)), Confluence
([#986](https://github.com/vstorm-co/agenticos/issues/986)), la documentación de un
repositorio de git
([#987](https://github.com/vstorm-co/agenticos/issues/987)), y luego Azure Blob y
GCS, cuya condición está cumplida: `S3Connector` es una subclase de
`ObjectStoreConnector`, así que cada uno de esos es un cliente y un
`CONNECTOR_TYPE` en vez de una segunda copia del bucle de listado
([#988](https://github.com/vstorm-co/agenticos/issues/988)). Dropbox, fuera de
esa lista, se publicó como el conector `dropbox` - véase la [configuración de
Dropbox](howto/configure-sync-sources.md#dropbox-setup).

Notion, Slack y los archivos de correo se han decidido **en contra** por ahora, cada uno por un motivo
registrado ahí — los dos últimos porque una conversación se recupera mal y las
integraciones de canal ya ponen un agent *dentro* de Slack.

### El rechazo de un conector nombra el campo del que trata { #a-connectors-refusal-names-the-field-it-is-about }

`validate_config` responde con un `ConfigRefusal` — una frase, y el campo del que
trata esa frase — o con `None` cuando la configuración es aceptable. El conector
nombra su propio campo de `CONFIG_MODEL`; `SyncSourceService` lo enraíza contra el
documento que envió el asistente (`folder_id` → `config.folder_id`) y lo lanza con
`refused_field`, así que llega al navegador como `details["fields"]` en la única
forma que lee un formulario (`app/core/field_errors.py`) y el paso de configuración
marca el input que el conector rechazó.

Antes respondía `(bool, str | None)`, y un flag con una frase no puede decir *cuál
de cuatro inputs* estaba mal. La comprobación del id de carpeta de arriba lo sabía,
el lector no: el asistente mostraba una línea de prosa bajo cuatro cajas.

Nombrar un campo es opcional, y deliberadamente. Un conector puede rechazar una
configuración sin culpar a una parte de ella — una conectividad que falla, dos
credenciales que no pertenecen a la misma cuenta — y `ConfigRefusal(message=...)`
sin campo es ahí la respuesta honesta. Inventarse un nombre de campo mandaría a
alguien a editar un valor que sí se aceptó. `checked_drive_folder_id` no nombra
ninguno por el mismo motivo: responde a tres destinos y solo a uno de ellos se le
envió un formulario que marcar.

### Descripción de imágenes { #image-description }

Al procesar documentos con imágenes, el sistema puede describirlas opcionalmente
con la visión de un LLM. Es un ajuste por colección: actívalo en la sección
**Leído por un modelo** del diálogo Create o Edit de la base de conocimiento y
elige allí un perfil de modelo con visión. Esa sección no queda plegada con el
resto de los detalles de análisis, porque cada imagen que lee es una llamada al
modelo cobrada a su clave; el prompt, la temperatura, el reasoning y el tamaño
mínimo de imagen esperan en sus **Ajustes del modelo**.

Una base de conocimiento nueva empieza con **Describir imágenes** y **Leer
páginas escaneadas (OCR)** activados, porque sin ellos las etiquetas de un
diagrama y las palabras de un escaneo quedan fuera del índice. No se elige un
modelo por nadie: ningún perfil indica que lea imágenes, así que Create espera,
con un aviso bajo el selector, hasta que se elija uno o se desactiven ambos. Una
base creada por la API sin configuración de ingesta no lee ninguno de los dos.

El selector es el del builder de agents: un provider, un modelo y su clave se
definen sin salir del diálogo — un deployment sin perfiles de modelo no es un
callejón sin salida. Lo que no ofrece es borrar un perfil: eso va donde se
gestionan los modelos de una organización, y un perfil que usan agents no se
puede borrar.

PyMuPDF no tiene OCR propio: con **Leer páginas escaneadas (OCR)** activado, una
página casi sin texto va al mismo modelo que una imagen, así que ese interruptor
está en la misma sección y también pide el modelo. Describir imágenes sigue
siendo una elección aparte: una colección PyMuPDF puede leer sus escaneos sin
describir sus imágenes. LiteParse, Docling y LlamaParse leen los escaneos por su
cuenta, sin modelo. No hay un modelo predeterminado de la organización: mientras
no se elija uno, guardar una colección así, y subir, reintentar o sincronizar en
ella, se rechaza con un mensaje que nombra el ajuste.

Un parser extrae imágenes solo mientras la descripción de imágenes está activada.
PyMuPDF toma las imágenes que una página realmente dibuja, incluidas las imágenes
en línea, no todas las que listan sus recursos - algunas exportaciones listan todas
las imágenes del documento en cada página. LiteParse y Docling entregan las
imágenes que encontraron junto con su propio resultado. Los bytes de imagen
idénticos se describen una sola vez por documento.

PyMuPDF también representa como imagen una figura que la página dibuja con líneas y
formas, como un esquema de cableado o un diagrama de flujo. Una línea de texto
dentro de la figura que está sola en su forma, como el nombre de un recuadro, va con
la figura y sale del texto, igual que las etiquetas puestas una junto a otra en una
fila y una etiqueta que el PDF agrupa con ellas justo al lado del dibujo, como una
tensión nombrada tras su flecha.

Un párrafo dentro de ella, una fila de celdas que
sus líneas dividen, como la de un cajetín, y el texto justo a su alrededor se
representan con la figura y siguen siendo texto.

Una tabla que PyMuPDF encuentre ahí solo se toma por las líneas de la figura cuando
líneas curvas o inclinadas cruzan sus celdas, como los bornes de un esquema de
cableado; una tabla con una marca de verificación o un borde redondeado sigue siendo
una tabla.

El reglado de una tabla y el marco de una imagen no son figuras, ni lo es
el marco de una sección de texto, tampoco uno dividido en filas como exporta un
procesador de textos un cuadro con borde: su encabezado y sus párrafos siguen siendo
texto. Una tabla que lee LiteParse sigue siendo una tabla aunque sus celdas estén
sombreadas o combinadas entre filas.

Las partes de un mismo dibujo cuyas áreas se solapan son una sola figura y se
representan una vez. En una página girada no se buscan figuras dibujadas, ni en una
página cuyas formas y líneas necesitarían más de un millón de comparaciones.

Una forma dibujada detrás de palabras de un texto corrido, como dibuja una página web
un fragmento de código o un resaltado con esquinas rectas o redondeadas, es el fondo
del texto y no una figura.

#### Qué describe PyMuPDF por una imagen { #what-pymupdf-describes-for-a-picture }

Una imagen de un PDF a menudo no es lo que muestra la página: una foto pegada sobre
parte de un esquema, una flecha o una etiqueta dibujadas sobre una captura de
pantalla, un recuadro blanco que oculta parte de ella o un trazado de recorte que la
recorta. PyMuPDF decide para cada imagen que dibuja una página:

| Qué hace la página con ella | Qué se describe |
|-----------------------------|-----------------|
| Nada dibujado encima | La imagen guardada, con su transparencia aplicada sobre blanco. Un dibujo de líneas guardado como tinta negra y una máscara de transparencia ya no se envía como un recuadro negro |
| Algo dibujado o escrito encima, o un trazado de recorte la recorta | Una representación de la página sobre la parte visible, con la resolución propia de la imagen, limitada como una vista previa de página |
| Imágenes que se solapan, con los dibujos sobre ellas (una captura con un detalle ampliado) | Una sola representación conjunta; cada una se omite como **grouped** |
| Tapada por una imagen posterior, visible dentro de una imagen representada, colocada de nuevo en el mismo sitio o recortada por completo | Nada: se omite como **hidden**, **folded**, **duplicate** o **clipped** |
| Texto principal impreso encima (un fondo), o un grupo mayor que el tamaño máximo | Las imágenes una a una, como arriba |

Una página girada, una imagen girada o inclinada y una imagen que no se puede
emparejar con lo que dibuja la página se describen tal como están guardadas. Una
barra con degradado cuenta como imagen, ya que PyMuPDF la lista entre ellas. La
vista previa de la subida muestra cada imagen que no se describe por sí sola, con el
motivo y la imagen que la describe.

#### Dónde va una descripción { #where-a-description-goes }

Cada descripción se escribe **donde está su imagen**, como un párrafo propio,
dentro de una etiqueta que nombra la imagen guardada:

```text
Cómo llegar

<image_description id="5f0c2a8e-1b7d-4c3e-9a51-2d6f8e0b4c17">Horario del autobús 12 - salidas 07:15, 07:45, 08:15 desde la estación</image_description>

Precios
```

La página se **divide en chunks antes de describir las imágenes**. Cada imagen
guarda primero su sitio como una marca que ninguna estrategia corta; después la
descripción se une al chunk que contiene la marca. Por eso un chunk con imágenes
es más largo que el tamaño de chunk en lo que miden sus descripciones, y los
chunks que muestra la vista previa son los que se indexan. Solo cuando varias
descripciones largas llevan un chunk por encima del doble del tamaño de chunk se
vuelve a cortar, entre descripciones, para que también lo lea un modelo de
embeddings de entrada corta. Un chunk que solo contenía una imagen sin
descripción se descarta.

La etiqueta es una sola línea: la respuesta del modelo se junta en una línea, `&`,
`<` y `>` se escapan, los caracteres de formato invisibles se eliminan, y se corta
con `…` tras el tamaño de chunk de la colección, así que un chunk guarda su texto
y hasta otro tanto de descripción. La vista previa muestra hasta 4000 caracteres. Una imagen dibujada dos veces se describe en ambos
lugares con una sola llamada al modelo. El `image_count` de un chunk es el número
de descripciones que contiene. Los documentos indexados antes de este cambio
conservan sus líneas `[Image: …]` hasta que se vuelven a indexar.

| Parser | Cómo se encuentra el lugar |
|--------|----------------------------|
| PyMuPDF | Desde la geometría de la página, en ambos formatos de salida: antes del primer texto por debajo del borde superior de la imagen en su propia columna, sin contar encabezados, pies ni el texto dibujado sobre la propia imagen, y si no lo hay, después del último texto por encima. Una imagen en cuya columna no hay texto conserva el orden del propio PyMuPDF, y una figura dibujada va entonces al final. Una imagen dentro de una tabla va justo después de la tabla. |
| LiteParse, `markdown` | Desde las referencias de LiteParse a imágenes (`![](img_p1_1.png)`). Una referencia dentro de un párrafo, una fila de tabla o un bloque de código pone la descripción después de ese bloque. Ninguna referencia llega a un chunk, con la descripción activada o no. |
| LiteParse, `text` | Desde los bloques de figura de LiteParse, situados sobre las líneas que escribió. En una página con varias columnas la descripción va después de la franja de columnas, y una página que no se puede situar recibe sus descripciones al final. |
| Docling | Desde las imágenes que llegan dentro del resultado de Docling. |
| Modelo de visión, servidor Markdown | No los describe el modelo de la colección: estos parsers devuelven Markdown sin imágenes. Un modelo de visión escribe en la propia página lo que muestra una imagen (el prompt integrado pide una frase entre corchetes). |

Límites conocidos, cada uno de la salida del propio motor: LiteParse parte un
párrafo donde cae el borde superior de una figura, en ambos formatos, así que una
descripción puede quedar entre dos mitades de una frase; LiteParse no extrae
imágenes anidadas en un objeto de formulario (form XObject); sus bytes de imagen se
reescalan al tamaño con que la página las dibuja. Docling recorta las imágenes a
144 ppp, puede fusionar imágenes que se tocan y no da posición en la página a una
imagen de un documento de Word (se coloca en la página 1). En nuestras pruebas,
Docling no detectó imágenes que un PDF solo coloca como imágenes simples.

Docling envía las imágenes dentro de su resultado, así que una colección que
describe imágenes transfiere y mantiene en memoria más: unos 90 MB para un
documento de 40 páginas con 30 imágenes. El worker rechaza un resultado mayor que
`DOCLING_MAX_RESULT_MB` (256 por defecto) y nombra el ajuste; consulta
[Configuración](configuration.md).

Una imagen puede llevar dos cosas que su documento dice de ella. Un **enlace**
dibujado encima, con al menos la mitad de su área sobre la imagen, como una página
web enlaza una miniatura con el archivo a tamaño completo, se escribe en la
etiqueta como `link="https://…"` según la [regla de enlaces](#links-in-indexed-text),
si tiene como mucho 300 caracteres: la etiqueta se embebe entera, así que uno más
largo se omite. Una página cuyas imágenes y enlaces necesitarían más de un millón de
comparaciones no da enlace a ninguna imagen.

El **texto alternativo** de un PDF etiquetado para una figura (`/Alt`, 500
caracteres como mucho) va al modelo con la imagen como la descripción del autor,
que puede estar equivocada; la descripción sigue siendo la respuesta del modelo.
PyMuPDF empareja el texto alternativo con la imagen por su posición, LiteParse por
el orden cuando una página tiene tantas figuras etiquetadas como imágenes y estas
están en una columna o una fila; las imágenes lado a lado en varias filas no
reciben ninguno, ya que el orden del árbol podría encajar de dos maneras.

Una página de PyMuPDF cuyas imágenes y figuras etiquetadas necesitarían más de un
millón de comparaciones no da texto alternativo a ninguna imagen.

Una descripción se guarda para la imagen y su texto alternativo juntos, así que la
misma imagen con otro texto alternativo se describe de nuevo.

#### Cuando una imagen no se puede describir { #when-a-picture-cannot-be-described }

| Qué falló | Qué ocurre |
|-----------|------------|
| El provider no estuvo disponible un momento: un timeout, un límite de peticiones, un error del servidor (tras sus propios reintentos) | La imagen se envía de nuevo, hasta tres intentos con unos segundos entre ellos. Si los tres fallan, queda sin descripción; las demás se siguen describiendo |
| El modelo rechazó esta imagen | Queda sin descripción y no se vuelve a enviar; las demás se siguen describiendo |
| El modelo no respondió nada | Esa imagen queda sin descripción y no cuenta como fallida |
| El modelo no se puede usar en absoluto: una clave rechazada, un modelo que no existe o no acepta imágenes, una cuota agotada | El documento falla con ese motivo y **no** se reintenta. Una sincronización se detiene en el primer documento así y su registro nombra la causa. Un modelo que no se encuentra o no acepta imágenes se nombra así; elija uno que lea imágenes |
| Un rechazo por presupuesto o un error de la propia plataforma | El documento falla, como con cualquier otro error |

Un documento terminado cuyas imágenes no se describieron todas muestra **Pictures
not described: 2 of 6** bajo su estado en la página de la base de conocimiento, y
la API de documentos devuelve `ingestion_warnings.image_description` con `failed`
y `total`. Las imágenes que el analizador no pudo extraer también cuentan como no descritas.

Si puedes editar el documento y se conserva el original, elige **Retry missing
descriptions** bajo el aviso o llama a `POST /rag/documents/{id}/retry-pictures`.
El proceso lee el original con los ajustes guardados y reutiliza las descripciones
existentes. Puede detenerse si cambian las imágenes o faltan descripciones guardadas.
Si consigue más descripciones, vuelve a indexar el documento y actualiza el contador.
En caso contrario, se mantienen el índice anterior y el aviso. El proveedor puede
cobrar por las descripciones y los embeddings.

#### Tamaño mínimo y máximo de imagen { #minimum-and-maximum-picture-size }

`image_description.prompt` es lo que se pregunta al modelo sobre cada imagen. El
prompt integrado pide todo lo que muestra la imagen, incluidos los detalles
pequeños: su tipo, todo su texto palabra por palabra, cada valor de un gráfico o
una tabla con su etiqueta y unidad, cómo se conectan las partes de un diagrama y lo
que muestra una foto. Pide lo más importante primero, en frases simples, porque la
descripción se indexa como una sola línea cortada al tamaño de chunk; la
descripción completa queda por debajo de 4000 caracteres.

`image_description.min_image_area_percent` (por defecto `0.5`, de `0` a `100`)
omite, antes de describirlas, las imágenes dibujadas más pequeñas que esa proporción
de su página: viñetas, iconos y filetes. `0` describe todo.

`image_description.max_image_area_percent` (por defecto `90`, de `0` a `100`) omite
las imágenes dibujadas sobre más de esa proporción de su página: un fondo de página
completa o una página escaneada detrás de su propio texto cuesta una llamada al
modelo y repite lo que la página ya dice. Una página sin texto propio conserva esa
imagen, porque es todo lo que dice: una exportación con una imagen por página o un
escaneo leído con el OCR desactivado. `100` describe todas las imágenes.

Ambos se aplican a PyMuPDF, LiteParse y Docling, que informan de dónde está una
imagen; la consola muestra una página con imágenes conocidas marcadas como descritas
u omitidas con los valores elegidos, y la vista previa de la subida lista las
omitidas como demasiado pequeñas o demasiado grandes.

#### Descripciones e imágenes guardadas { #kept-descriptions-and-pictures }

Las imágenes se describen **una tras otra**, y cada descripción se guarda en el
momento en que el modelo la da. Un documento que falla después, o que se reintenta
o se reindexa, describe solo las imágenes que faltan. Una respuesta se guarda bajo
los bytes de la imagen, el modelo, el endpoint que lo sirve y el prompt y los
ajustes del modelo, así que
cambiar cualquiera de ellos vuelve a describir las imágenes. Las respuestas fallidas nunca se guardan.
Si falla la descripción de algunas imágenes, la caché también marca las respuestas
vacías válidas para omitir esas imágenes en el siguiente intento. Si falla el OCR
al reintentar, se conserva el índice anterior.

Cada imagen descrita también se guarda en el almacenamiento de archivos del
despliegue, bajo el id que lleva su etiqueta. La herramienta `view_picture` de la
capability Knowledge abre una imagen por ese id: el modelo ve la imagen y el chat
la muestra con su documento y su página. Un agente solo abre imágenes de
documentos que su propia búsqueda alcanza. El visor del documento muestra la
imagen guardada junto a su descripción.
Una respuesta puede mostrar una imagen en su texto como `![pie](picture:<id>)`; se
sirve en `/api/v1/rag/pictures/<id>` a quien pueda leer su base de conocimiento.

Las descripciones y las imágenes pertenecen a su documento y se borran con él, su
base de conocimiento o su organización. Una sincronización abre un documento nuevo
en cada ejecución, así que los documentos sincronizados vuelven a describir sus
imágenes. Una copia que `view_picture` mostró en una conversación es de esa
conversación y se queda con ella.

## Desde un canal { #from-a-channel }

Un archivo enviado a un bot de Slack, Teams, Telegram o Mattermost entra por aquí, no al
lado de aquí. El adaptador lo trae con la credencial del propio bot, pasa por la
misma validación que una subida desde el navegador y se convierte en la misma fila
`ChatFile` — así que el enrutado de arriba aplica sin cambios y un canal no puede
convertirse en el camino permisivo.

Lo único que difiere es el aspecto de un rechazo: no hay formulario en el que
mostrar un error, así que un archivo demasiado grande o de un tipo no admitido se
nombra en la respuesta del bot. Consulta [Canales](channels.md#files).

## Recapitulación { #recap }

- Una subida responde **202** y se indexa en el worker, entregada con
  `spawn_after_commit` para que la fila sea duradera antes de que nada la busque.
- El parseo y la E/S de bytes se ejecutan en un **pool dedicado y acotado**, nunca
  en el executor compartido que también carga con el hash de contraseñas.
- **Una tabla por colección**, creada en tiempo de ejecución, sin dueño en Alembic
  — y el nombre tiene que estar libre, porque el espacio de nombres de vectores es
  global del deployment.
- Cada flow del worker construye y **descarta su propio engine**. Un error de
  conexión a mitad de un lote grande tiene esta forma.
- **Una credencial es un techo; la configuración no.** Vincular un token amplio a
  una colección publica todo lo que ese token alcance a todo el que pueda ver la
  colección.
