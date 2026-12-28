---
source_sha: "b43a4f85e300"
---

# MCP — las herramientas que aquí nadie tiene que escribir { #mcp-the-tools-nobody-here-has-to-write }

Los servidores [Model Context Protocol](https://modelcontextprotocol.io) son la
respuesta de esta plataforma a «no puedes escribir un conector para todo».

Una organización apunta a un servidor, sus herramientas aparecen en el Builder, y
no cambia ni una línea de código de nuestro lado.

Todo lo que hay en el [catálogo de capabilities](reference/capabilities.md) es
código que escribimos nosotros y que mantenemos al 100% de cobertura. Todo lo que
hay aquí es una URL que alguien pegó.

!!! info "Las dos cosas no son alternativas"

    Una **capability** es la forma correcta para algo que la plataforma tiene que
    garantizar — un guardián de budget, una sandbox, una recuperación que cita sus
    fuentes.

    **MCP** es la forma correcta para las decenas de productos SaaS que una empresa
    usa por casualidad, donde la única garantía que importa es «las herramientas son
    las que publicó el proveedor».

## Una conexión { #a-connection }

Una fila que apunta a un servidor remoto. El transporte — HTTP en streaming o
server-sent events — se deduce de la URL, así que un servidor solo de SSE como
Atlassian funciona junto a uno de HTTP en streaming sin nada que configurar.

|  |  |
| --- | --- |
| `name` | También el prefijo de las herramientas. Ver [Colisiones de nombres](#name-collisions) |
| `url` | Validada contra SSRF antes de que lleguemos a pedirla |
| `auth_token` | Sellado en el [vault](secrets.md), nunca devuelto por ningún endpoint |
| `allowed_tools` | Una lista de permitidos, o null para «todo lo que ofrezca el servidor». Una vinculación estrecha dentro de ella — ver más abajo |
| `is_enabled` | Apagarla sin perder la credencial |
| `archived_at` | Cuándo se [archivó](#archiving-a-connection), o null |
| `include_instructions` | Envía al modelo las instrucciones propias del servidor en `initialize`. Llegan como información, en el nivel `none`, nunca como instrucciones ([autoridad de las instrucciones](security.md#instruction-authority)). Una [llamada de voz](voice.md#what-a-call-can-use) las omite. Apagado por defecto - es texto del operador del servidor - y se enciende en el diálogo Edit de la conexión |
| `mcp_apps` | Muestra la página que trae una herramienta ([MCP Apps](#pages-a-tool-comes-with)) bajo la respuesta en el chat web, y le deja llamar a las herramientas de este servidor. Apagado por defecto - la página es código del operador del servidor - y se enciende en el diálogo Edit de la conexión |
| `last_status` | Qué encontró el último sondeo, y cuándo |

!!! warning "Una dirección que este despliegue no debe alcanzar se rechaza, y el rechazo lo dice"

    Una URL que resuelve a una dirección de loopback, privada, link-local o de
    CGNAT compartido, una que no resuelve en absoluto, una que lleva credenciales
    en su userinfo, una con un esquema distinto de `http`/`https`, o una
    simplemente malformada, vuelve como un **400** que nombra `url` como el campo
    culpable — al crear, al editar y al iniciar un flujo OAuth, tanto personal como
    de toda la organización.

    Más allá de eso, lo que nombra es el **host**, nunca la URL: una URL lleva una
    clave en su query string, y la frase que explica el rechazo está escrita en este
    repositorio, no es lo que el parser de URL tuviera que decir sobre el texto que
    enviaste.

    Antes era un 500 sin detalles y con un traceback en el log, que se lee como que
    la plataforma se rompe y no como una dirección que corregir
    ([#861](https://github.com/vstorm-co/agenticos/issues/861)) — auto-alojar y
    pegar una URL de `localhost` es el caso ordinario, no el exótico.

    Un operador puede dejar que una conexión alcance un servidor de la propia
    red del despliegue, como un servicio de compose o un servidor en una VPN o
    una tailnet. Para ello, lista su host en
    [`OUTBOUND_PRIVATE_ALLOWLIST`](configuration.md#project-settings): un host
    exacto, un sufijo con un punto inicial como `.corp.example` (que no
    coincide con `corp.example` en sí), una dirección IP o un rango CIDR como
    `10.1.2.0/24`. El ajuste también cubre los pasos HTTP de workflow, los
    conectores y A2A. `MCP_ALLOWED_HOSTS` admite las mismas formas, pero llega solo a
    MCP, así que úsala cuando nada más deba alcanzar el host. Un host de la
    lista puede resolver a una dirección privada, pero se rechazan las respuestas de
    loopback, link-local y de metadatos, y un nombre de la lista que aún no se
    resuelve se puede guardar igualmente. La URL sigue necesitando
    `http` o `https`.

    También se puede iniciar sesión con OAuth en un servidor de la lista. Un
    servidor así suele llevar su propio inicio de sesión, así que su
    descubrimiento, el registro del cliente y las peticiones de token pueden
    alcanzar los hosts de la lista, y ninguna otra dirección privada. Cada
    petición sigue fijada a la dirección que se comprobó, y un nombre de la
    lista que responda con una dirección de loopback, link-local o de metadatos
    de la nube se rechaza. La lista solo se aplica a una cadena que empieza en
    un host de la lista: el inicio de sesión de un servidor público nunca
    alcanza un host de la lista, aunque sus metadatos lo nombren.

    Toda cuenta del despliegue puede entonces alcanzar cualquier puerto de ese
    host. Así que lista solo un servidor que compruebe un token, y nunca
    `localhost` ni un servicio de este stack, como `app`, `db` o `redis`. La
    lista se lee al guardar una conexión y en cada inicio de sesión y
    renovación de token. Quitar un host no desconecta una conexión guardada,
    pero una conexión OAuth a él deja de renovar su token.

    Un servidor que solo habla stdio no se puede conectar, porque una conexión
    es una URL. Ejecuta en la red privada un puente de stdio a Streamable HTTP,
    lista el host del puente y conéctate a él. El puente debe comprobar un
    token por sí mismo, ya que toda cuenta puede alcanzarlo.

### Personal o de toda la organización { #personal-or-organization-wide }

Dos tipos, y la diferencia es lo importante. El diálogo de conexión lo pregunta
como una sola elección en palabras sencillas: **One shared account** (una cuenta
compartida) - configurada una vez, normalmente por un admin con una cuenta de
servicio, y usada por todos los agents - o **My own account** (tu propia cuenta),
usada por ti y por los agents configurados para actuar como cada persona. Un
servidor del catálogo con inicio de sesión (Notion, Linear, Gmail) recomienda la
cuenta de cada persona; uno que pide una clave recomienda la compartida.

**Personal** (MCP servers → You) está limitada a un miembro y la alcanza su propio
asistente, y también un agent vinculado a la cuenta propia de cada persona cuando
es ella quien habla con él.

Su credencial se sella para el _miembro_, no para una organización — una conexión
personal no tiene ninguna, y su dueño puede pertenecer a varias, así que atarla a
la que estuviera activa cuando la añadió haría el token ilegible en el momento en
que cambiara de una a otra.

**Organización** está limitada a la organización, protegida por `mcp:manage`, y
es el único tipo que el spec de un agent publicado puede nombrar _por id_.

Un servidor de la organización puede pertenecer a un departamento. En **Who can
use it** el diálogo de conexión ofrece **Everyone**, por defecto, o **Some
people**, que se encuentran escribiendo; el servidor pasa entonces a ser
privado y compartido con cada uno a nivel `use`. Ellos y quien lo conectó lo ven y
lo vinculan; owners y admins ven todos los servidores. Su botón **Who can use it**
lo cambia después.

Un agent que ya lo usa sigue funcionando para todos los que
pueden ejecutarlo: la elección decide quién puede escoger el servidor, no quién
recibe respuestas a través de él, por eso el Builder lo marca en
[de dónde viene el conocimiento de un agent](departments.md#where-an-agents-knowledge-comes-from).

Un agent publicado que alcanzara herramientas distintas según la sesión de quien
lo construyó no podría revisarse ni razonarse, que es toda la razón de la
restricción. Una conexión personal todavía alcanza a un agent, de una manera: una
vinculación a [la cuenta propia de cada persona](#whose-account-a-binding-speaks-through)
nombra el servicio, y quien habla con el agent aporta su propia conexión a él.

```
GET  /api/v1/me/mcp-connections     personal
GET  /api/v1/mcp-connections        organization, requires mcp:manage; each server
                                    narrowed to groups only for them
GET  /api/v1/workflows/{id}/mcp-connections   the servers a step of this workflow may
                                    bind - for whoever may edit it (role or grant); name,
                                    tools, no URL or credential
POST /api/v1/mcp-connections/{id}/test   probe it, list its tools, store the status
GET  /api/v1/mcp-connections/{id}/sharing   who it is narrowed to, and the same
                                            grant routes as an agent's
```

### Dos nombres, y responden a preguntas distintas { #two-names-and-they-answer-different-questions }

Una conexión lleva un **nombre** y un **prefijo de herramientas**, y solo el
segundo está restringido. El prefijo son letras minúsculas, dígitos y guiones,
único entre los servidores de la organización, porque eso es lo que puede llevar
el nombre de una herramienta y lo que el modelo lee antes de llamar a una. El
nombre es texto libre, opcional, y es lo que ve una persona.

La distinción se gana su sitio en cuanto una organización conecta un servicio dos
veces. Dos cuentas de Notion tienen que ser `notion` y `notion-2`, y ninguna de
las dos dice a qué workspace llega cada una; `Marketing workspace` y `Engineering
handbook` sí.

!!! info "El prefijo nunca desaparece"

    Dondequiera que se muestre un nombre, el prefijo se muestra a su lado. Las
    llamadas a herramientas de un run se registran bajo el prefijo, así que un
    nombre que lo sustituyera dejaría «¿por qué hizo esta llamada a
    `notion-2_search`?» sin respuesta desde la página que nombra la cuenta. Borra
    el nombre y la conexión vuelve a leerse como su prefijo, que es lo que hacía
    antes de que le pusieras uno.

Un spec nombra las conexiones de organización en `mcp_servers`, una entrada por
vinculación. Borrar una conexión que un agent todavía nombra le hace perder ese
servidor al agent, no al run.

### Qué herramientas, y quién decide { #which-tools-and-who-decides }

Dos listas de permitidos, y ninguna anula a la otra.

**En la conexión**, `allowed_tools` es la decisión de un administrador para todo
el que esté vinculado a ella — las herramientas que esta organización está
dispuesta a alcanzar en ese servidor, para empezar. **En la vinculación**, se
estrecha dentro de eso, por agent. Así que un mismo servidor puede servir a un
agent de solo lectura y a otro que edita sin conectarlo dos veces.

Se intersecan en tiempo de ejecución. Un agent no puede alcanzar una herramienta
que la conexión excluye, incluida una excluida después de publicar el agent — la
vinculación pierde esa herramienta en lugar de que el agent pierda el servidor.
Null en cualquiera de los dos lados significa que desde ahí no se estrecha nada,
así que una vinculación que no nombra nada obtiene lo que la conexión permita, que
es lo que hacía toda vinculación antes de que esto existiera.

Así que el null de una vinculación también toma cada herramienta que el servidor
gane después. En el Builder, **Añadir las herramientas que el servidor gane
después** dice cuál de las dos es: encendido, es null; apagado, lista las
herramientas de hoy y una añadida después queda fuera. Volver a marcar todas las
herramientas tras acotar da la lista de hoy, nunca null, y el interruptor solo se
enciende con todas marcadas - una vinculación no puede decir «estas, y lo que
venga».

El Builder lista las herramientas de un servidor a partir de su **último sondeo
con éxito**, registrado en la conexión. Sondear marca hacia un tercero y está
protegido por `connections:manage`; el autor de un agent tiene `agents:edit` y
necesita la lista para elegir, así que la lista se lee en lugar de pedirse.

Una conexión que nadie ha sondeado todavía no tiene catálogo que ofrecer, y el
selector lo dice y apunta a la página de servidores, que es donde se comprueba una
conexión. Una vinculación que ya nombra herramientas muestra esas, así que aquello
a lo que está vinculada sigue visible y todavía se puede estrechar.

Con la [búsqueda de herramientas](reference/capabilities.md#tool-search), las
herramientas MCP aptas permanecen ocultas hasta que el agent las busca. Sus
ajustes permiten diferir herramientas MCP, herramientas de capabilities o ambas,
y mantener visibles desde la primera petición los espacios de nombres de
servidores o las herramientas individuales que elijas. Estas exclusiones cambian
cuándo se muestra el esquema de una herramienta; las listas permitidas de conexión
y vinculación siguen decidiendo si está disponible.

Las nuevas plantillas de AgenticOS y Architect también difieren herramientas de
capabilities, mantienen visibles las preguntas y las herramientas del sandbox desde
el principio y usan búsqueda BM25 local con hasta cinco resultados. Los agents ya
publicados conservan su configuración; puedes adoptar los nuevos valores en los
ajustes de búsqueda de herramientas. La búsqueda no elimina las instrucciones ni
el historial; el total de tokens de entrada suma todas las peticiones al modelo.

La disponibilidad de las herramientas del navegador también sigue el estado de las
pestañas: abrir, leer y listar siguen disponibles para iniciar o restaurar una
sesión. Cerrar y cambiar requieren una pestaña abierta; las acciones sobre la página,
una pestaña activa. La búsqueda no revela acciones no disponibles en el estado
actual. Los cambios de disponibilidad pueden afectar a la caché del prompt del
proveedor; menos esquemas de herramientas por sí solos no demuestran un menor coste.

### Qué llamadas esperan a una persona { #which-calls-wait-for-a-person }

Para un servidor externo, `approval: none` deja pasar llamadas, `writes` pregunta
por herramientas sin `readOnlyHint: true` y `all` también por lecturas. El propio
servidor proporciona esa marca; usa `all` si no confías en su clasificación. Un
cliente MCP externo, como Claude Code, aplica sus propios ajustes de confirmación.
El servidor propio de AgenticOS marca con `destructiveHint: true` cada llamada que en
AgenticOS siempre pregunta a una persona, cada escritura de tareas o registros de
tabla que puede iniciar trabajo de un agente, y cada delete, discard, end o publish, y sus
instrucciones piden al cliente confirmarlas antes con su persona.

Una vinculación que no indica `approval` pregunta antes de las escrituras. El
Builder escribe `writes` para un servidor que vincula, y un spec de la versión 16
que omite la clave lo lee como `writes`. Un spec guardado en la versión 15 o anterior
conserva `none` para una vinculación que no indicaba nada, así que un agent
almacenado se ejecuta como antes. En el Builder, la tarjeta de un servidor muestra
**Changes run unasked** mientras su vinculación es `none` y una herramienta permitida
cambia algo sin preguntar. Revisa esas vinculaciones y elige **Ask first** donde un
cambio deba esperar a una persona, o muévelas todas con
[`agenticos cmd mcp-approvals`](commands.md#moving-mcp-bindings-to-ask-before-writes).

Las versiones que publica quedan registradas como publicadas por el primer Owner de
la organización, con una nota que indica que las creó el comando del operador.

La vinculación de la plataforma impone al menos `writes`. Sus valores de confianza
permiten lecturas autorizadas, preparación de borradores, cambios normales de tareas
y registros y creación de bases de conocimiento vacías, proyectos, conversaciones,
Skills, archivos Context y casos de datasets sin confirmación. Las escrituras
siguen declarando `readOnlyHint: false`: cambia la aprobación, no los permisos ni
los efectos. `prepare_solution` prepara un plan; `install_solution` sigue requiriendo
confirmación.

Los cambios de tareas siguen preguntando si pueden iniciar o reprogramar trabajo
del agent: una tarea activa con agent asignado y siguiente paso Agent. Las tareas
humanas, completadas, canceladas, bloqueadas o en espera no adquieren ese requisito.
Las actualizaciones genéricas de registros del tablero aplican la misma comprobación;
la mutación sigue exigiendo la revisión leída. Un upsert pregunta salvo que sus
valores seleccionen expresamente Person o un estado final/de espera, porque puede
recrear un registro eliminado simultáneamente. Una escritura normal de tabla no
vuelve a preguntar solo porque la observe una automatización ya aprobada.

Cada cambio de esquema, eliminación, publicación, restauración de un agente, una App o
un workflow archivados, cambio de versión activa,
promoción, enlace público de App, resolución de Inbox, ejecución u operación de
pago exige una respuesta nueva. Incluye pruebas, evaluaciones y pasos de mejora,
ingestión/sync, pruebas de conexión, definiciones de automatización y ejecuciones
inmediatas de rutinas, entornos de agents, cambios de perfil/modelos/embeddings,
invitaciones y ajustes administrativos/de proactividad. En el chat web, **Aprobar todo** autoriza cada llamada que puedes aprobar, incluida la importación de archivos del proyecto. Las decisiones recordadas y los permisos de rutinas no lo permiten.
El idioma propio y las preferencias de interfaz siguen sin necesitar aprobación.

En el Builder, usa el escudo de una herramienta o el control del grupo para exigir
confirmación a una operación libre por defecto. `tool_approval`, con el nombre
original del servidor, guarda la elección: `required` pregunta y `never` omite la
puerta ordinaria de la vinculación. `all` pregunta por toda operación con ajuste
predeterminado, incluidas lecturas; los requisitos obligatorios y condicionales de
ejecución prevalecen sobre `never`. Un grupo mixto muestra **Per tool**. Las nuevas
herramientas siguen la política de la vinculación; las escrituras de plataforma
sin clasificación preguntan de forma conservadora.

Las reglas también se aplican a canales y acciones de rutinas. No otorgan identidad
vinculada, conexión, acceso a recursos ni ámbitos OAuth adicionales. Solo el catálogo
interno de confianza de la plataforma proporciona excepciones; un servidor remoto
no puede obtenerlas anunciando los mismos metadatos.

### Quién ve las llamadas de una herramienta { #who-sees-a-tools-calls }

Una herramienta de un servidor puede devolver lo que el agent necesita y las
personas que lo usan no deberían leer. Su vinculación oculta esas llamadas como
lo hace [**Visible en el chat**](governance.md#hidden-tool-calls) en una
herramienta de una capability. En el Builder, el ojo junto al escudo de la
herramienta elige **Todo**, **Nombre y argumentos, sin resultado** o **Nada**. La
spec guarda la elección en `tool_ui_visibility` de la vinculación, con el nombre
que el servidor da a la herramienta, y solo almacena las herramientas ocultas:

```yaml
mcp_servers:
  - account: organization
    connection_id: 7b1e…
    tool_ui_visibility:
      get_balance: redacted
      lookup_customer: private
```

Una herramienta que el mapa no nombra es pública. Quien puede ver la
configuración del agent sigue viendo cada llamada. El ajuste es de la
vinculación, no del servidor: lo que un servidor escriba en su propia definición
de la herramienta se sustituye, así que un servidor no puede ocultar sus propias
llamadas ni mostrar las que un autor ocultó. Solo la lleva
una vinculación de la organización. Una vinculación personal y el servidor
propio de la plataforma no, porque sus llamadas actúan con la cuenta de la
persona que pregunta, que debería ver lo que se hizo en su nombre. Una
propuesta de mejora nunca lo cambia.

### A través de qué cuenta habla una vinculación { #whose-account-a-binding-speaks-through }

Una vinculación es de uno de dos tipos, y el Builder pregunta cuál en los ajustes
del servidor, que también muestran tus propias cuentas en el servicio.

**La cuenta de la organización** (`account: organization`) nombra una de las
conexiones de la organización y responde por todo el mundo, en cualquier
superficie. Es la opción por defecto y la respuesta contra la que se revisa un
agent.

**La cuenta propia de cada persona** (`account: personal`) nombra en su lugar el
servicio del catálogo — `catalog_key: notion` — y ninguna conexión. Quien habla
con el agent conecta su propio Notion, en MCP servers → You, y el agent le habla a
Notion como esa persona: en el dashboard, en un mensaje directo y en un canal por
igual. El rastro de auditoría en Notion dice entonces quién hizo qué, cosa que una
cuenta de servicio compartida nunca puede.

La cuenta es la del autor de _este mensaje_, nunca la del hilo. Ania pregunta en
`#ops` y obtiene una respuesta de su Notion; Bartek hace la misma pregunta en el
mismo hilo y obtiene la suya, o se le dice que conecte una. Un hilo no es una
frontera que las credenciales de nadie deban cruzar — si la primera persona en
conectar respondiera por todas las que vinieran después, enlazar un Notion en un
canal sería entregárselo al canal.

!!! info "Donde no habla nadie, las herramientas están ausentes — y el agent lo dice"

    Una clave de API sin [delegación MCP explícita](api.md#explicit-personal-mcp-delegation), el widget embebido, una programación, un trigger y un
    remitente de canal que no ha enlazado su cuenta de chat no tienen cuenta a
    través de la cual hablar. El run continúa sin ese servidor, con todas las demás
    vinculaciones intactas, y se añade una línea a sus instrucciones que dice qué
    servicio falta y por qué — así que cuando alguien pide Notion el agent responde
    con el enlace que lo conecta (`/mcp-servers?connect=notion`), o con «envía
    `/link` a este bot primero» cuando lo que falta es la cuenta de chat.


    El chat del dashboard pregunta cuando el agent necesita el servicio, no antes.
    Un servicio que la persona no ha conectado o que debe autorizar de nuevo se
    ofrece al modelo como `connect_account`: cuando
    una pregunta necesita Notion, el run se detiene en una tarjeta con el botón para
    conectar y, en cuanto la cuenta está conectada, el mismo run sigue con las
    herramientas de Notion. Si se omite, sigue sin ellas. Los controles del chat
    también listan los servicios personales del agent con su estado, así que un
    miembro nuevo ve qué conectar antes de preguntar. Ver
    [la página de la consola](console.md#chat).

El prefijo de herramientas de una vinculación personal es la clave del catálogo,
se llame como se llame la conexión de cada persona, así que el agent presenta
`notion_search` a todo el mundo. `allowed_tools` en la vinculación es el techo del
administrador; la conexión propia de la persona puede estrechar más, y las dos se
intersecan.

!!! warning "Tres cosas que publicar rechaza"

    Una vinculación personal a una clave que el catálogo no tiene — nada podría
    casar nunca la conexión de un miembro con ella. Dos vinculaciones personales a
    un mismo servicio — las mismas herramientas dos veces bajo un nombre. Y una
    vinculación personal cuya clave es además el nombre de una conexión de
    organización vinculada al mismo agent, lo que pondría dos servidores bajo un
    prefijo; Pydantic AI rechaza los nombres de herramienta duplicados y el turno
    se aborta.

!!! note "Una colisión que llega a un run se estrecha, no se pierde"

    Publicar es un momento en el tiempo y el nombre de una conexión es editable
    después, así que un agent publicado antes de esta comprobación, o uno cuya
    conexión se renombró a un nombre que colisiona, todavía puede llegar a un run
    con dos servidores bajo un prefijo. Ese run se queda con el primero de ellos
    que responda a su sondeo, descarta el resto, y le dice al modelo qué servidor
    no está disponible en este turno - y, cuando ambos llevan un mismo nombre, a
    través de qué vinculación está hablando - en lugar de perderlo en una línea de
    log que nadie lee. Renombrar una de las dos conexiones es el arreglo del autor.

Un agent puede vincular un servicio de las dos maneras — el Notion del manual de
la organización _y_ el propio de cada persona — siempre que la conexión de la
organización no se llame como la clave del catálogo, que es el prefijo que toma
la cuenta propia de cada persona.

### Varias cuentas de un mismo servidor { #several-accounts-of-one-server }

Un agent puede leer a la vez el buzón de la empresa e `info@`. A una persona con
varias cuentas propias en un servicio se la alcanza a través de **cada una de
ellas**: la que marca como su cuenta principal en MCP servers → You (si no, la
primera que conectó) conserva el prefijo simple, `outlook_send`, y cada cuenta
más añade su etiqueta, `outlook_info_send` (dos etiquetas que se leen igual
como nombre de herramienta, `Sales US` y `Sales-US`, se distinguen por el id
corto de la cuenta en la segunda). Qué cuentas son las decide la
persona con lo que conecta; la vinculación no lo limita.

Las cuentas de la organización se vinculan una junto a otra del mismo modo: cada
una de sus conexiones a un servidor es su propia vinculación, con su propio
nombre y sus propias herramientas. En el Builder, los ajustes de un servidor
listan sus cuentas vinculadas con **Add another account**. En **Herramientas**,
elige la cuenta cuyas herramientas y aprobaciones quieres editar. Las demás
cuentas no cambian. Cuando un run alcanza
un servicio a través de más de una cuenta, una línea de sus instrucciones nombra
cada cuenta junto a su prefijo y le pide al modelo que pregunte cuando no esté
claro a cuál se refiere la persona.

Una segunda cuenta en un servicio tiene que llevar nombre: su etiqueta es lo que
distingue las dos en cada selector y cada aprobación, así que el formulario lo pide
antes de conectar, y la API rechaza una segunda cuenta sin nombre en `label`.

La aprobación dice entonces qué cuenta actúa. Una llamada a través de una
conexión con etiqueta, o de una de varias cuentas en un mismo servicio, lleva el
nombre de esa cuenta: el chat, Activity y el dashboard lo muestran junto a la
acción, un mensaje de Slack o Telegram pregunta «to _send in Gmail_ as _Work_», y
el correo de aprobación lo indica tras la herramienta. Una sola cuenta sin
etiqueta no tiene de qué distinguirse, así que no se añade nada.

El diálogo de herramientas muestra **solo lectura** para `readOnlyHint: true` explícito, **puede cambiar datos** para false explícito y **sin declaración** si falta la anotación o una prueba anterior no la guardó. La política `writes` trata la ausencia de metadatos con cautela; no demuestra que la herramienta escriba. Vuelve a probar conexiones antiguas para actualizar sus declaraciones. Esta clasificación es independiente de confiar en las anotaciones durante evaluaciones aisladas.

## Autenticación { #authentication }

Tres modos, que es lo único que varía de verdad entre servidores.

=== "Ninguna"

    Servidores de documentación pública, sobre todo — el servidor de documentación
    de Cloudflare no necesita credencial alguna.

=== "Token"

    Un bearer token pegado una vez y sellado.

    Cada entrada del catálogo lleva su propia pista sobre dónde conseguir uno,
    porque las instrucciones genéricas son la razón principal de que falle la
    configuración de un token.

    `PATCH` con `auth_token: ""` lo borra.

    Si administras MCP para la organización, elige **Personal servers** en la
    lista de servidores. Introduce el nombre, el prefijo de herramientas y la
    dirección HTTPS. Añade cada variable con su cabecera y etiqueta, y elige
    **Publish**. Los miembros se conectan desde la galería. Introduce aquí solo
    definiciones de campos. Editar o retirar una definición revoca los permisos
    anteriores, aunque vuelvas a publicar la misma definición.

    Para servidores que requieren varias cabeceras, el administrador de la
    instalación puede añadir `personal_fields` a una entrada de token en
    `backend/app/core/catalog/mcp_servers.json`. Indica una URL HTTPS fija para
    Streamable HTTP. Cada elemento define una variable y una cabecera. También
    admite `description`, `type` (`text` o `password`), `required` y `sensitive`.
    Por defecto son campos de contraseña obligatorios y enmascarados. Define
    hasta doce campos únicos, al menos uno obligatorio.

    Para Atlassian, asigna `JIRA_PAT` a `X-Atlassian-Jira-Personal-Token` y
    `CONFLUENCE_PAT` a `X-Atlassian-Confluence-Personal-Token`. Usa nombres de
    cabecera con el formato `X-<espacio de nombres>-<nombre>`, con letras ASCII o
    dígitos en cada segmento, un solo guion entre segmentos y un máximo de 80
    caracteres. Los nombres se comparan sin distinguir mayúsculas de minúsculas.
    Se reservan `X-Forwarded-*`, `X-Real-IP`, `X-Original-*`, `X-Rewrite-*`,
    `X-HTTP-Method*`, `X-Method-Override`, `X-Accel-*`, `X-Envoy-*` y
    `X-AgenticOS-*`. Tampoco se admiten
    cabeceras estándar como `Authorization`, `Host` y `Cookie`.

    Cada miembro introduce sus propios valores. La consola envía `auth_fields`
    y `field_revision` del catálogo. La bóveda cifra todos los campos, incluidos
    los de texto. Al sustituirlos, vuelve a rellenar los obligatorios.
    Un cambio de URL o de asignación invalida el permiso anterior. Una
    redirección no puede enviar las cabeceras a otra ruta u otro servidor.

=== "OAuth 2.1"

    La mayoría de los servidores de negocio — Notion, Linear, Atlassian, Asana —
    devuelven `401` con una cabecera `WWW-Authenticate` que apunta a los metadatos
    de recurso protegido de RFC 9728, y el flujo arranca desde ahí.

    1. **Descubrir** — sondear el servidor, resolver su servidor de autorización,
       obtener los metadatos RFC 8414.
    2. **Registrar** — registro dinámico de cliente, RFC 7591. AgenticOS registra
       un cliente público con PKCE si el servidor de autorización anuncia `none`
       y no admite `client_secret_post`. Un servidor sin endpoint de registro,
       como el de HubSpot, rechaza aquí, y la
       única salida es un cliente que registraste a mano en el proveedor: el
       diálogo de conexión acepta su client ID y, si hace falta, su secret bajo
       *Tu propio cliente*. Registra con el proveedor la URL de redirección tal
       como se muestra.
    3. **Consentir** — una URL de autorización PKCE con `state` y un indicador de
       recurso RFC 8707; el navegador va allí.
    4. **Intercambiar** — el callback cambia el código por tokens, y luego redirige
       el navegador de vuelta a la página de MCP servers, que dice si funcionó. Ese
       es el único sitio donde se puede contar el resultado: la persona está
       mirando una página a la que no navegó ella misma.
    5. **Refrescar** — cuando el access token caduca.

```mermaid
sequenceDiagram
    participant O as An operator
    participant P as AgenticOS
    participant S as The MCP server
    participant A as Its authorization server
    P->>S: connect
    S-->>P: 401 + WWW-Authenticate (RFC 9728)
    P->>S: fetch protected-resource metadata
    P->>A: fetch RFC 8414 metadata, then register (RFC 7591)
    P-->>O: a PKCE consent URL
    O->>A: consents in a browser
    A-->>P: callback with the code
    P->>A: exchange for tokens, refresh later
    P-->>O: back to the MCP servers page, with the outcome
```

### Se comprueba cada URL de ese flujo, no solo la que escribiste { #every-url-in-that-flow-is-checked-not-just-the-one-you-typed }

!!! danger "Descubrir significa que el servidor remoto elige la mayoría de las direcciones que llamamos"

    Conectar un solo servidor hostil bastaba antes: un nombre podía responder con
    una dirección pública a la comprobación y con una privada a la petición que
    venía después
    ([#860](https://github.com/vstorm-co/agenticos/issues/860)).

    La dirección que pasó la comprobación es ahora la dirección a la que se
    conecta.

La petición va a la IP resuelta con el host original en la cabecera `Host` y en el
SNI de TLS, así que el certificado se sigue verificando contra el nombre y nada lo
resuelve una segunda vez.

Esa segunda mitad importa aquí más que en ningún otro sitio del producto. La
dirección que escribe un operador es solo el primer salto — el servidor de
autorización, el endpoint de token, el endpoint de registro y cada redirección
posterior los nombran los propios documentos de descubrimiento del servidor
remoto. Nadie de tu organización tenía que ser el atacante.

Las redirecciones se siguen de salto en salto, con un límite de cinco, cada una
con su propia comprobación. Un `302` a un host nuevo se vuelve a resolver, no se
confía en él.

Cuando un nombre responde con varias direcciones, se comprueban y se guardan
todas, y a una dirección que rechaza la conexión le sigue la siguiente — lo que un
cliente ordinario obtiene del resolver, sin preguntar a DNS una segunda vez. Un
nombre que responde con una dirección pública y otra privada se rechaza **entero**
en lugar de estrecharse a su mitad pública.

Quedan dos bordes, ambos estrechos y ambos deliberados:

- La **URL de consentimiento** se comprueba y luego se entrega al navegador de
  alguien, que la resuelve por su cuenta. No hay nada que fijar.
- La **URL propia de la conexión** se comprueba al guardar y se resuelve otra vez
  cuando un agent se ejecuta — la escribe un operador, así que volver a apuntarla
  significa ser el operador. Un host de la lista
  (`OUTBOUND_PRIVATE_ALLOWLIST` o `MCP_ALLOWED_HOSTS`) también se resuelve y se
  comprueba cada respuesta: una respuesta privada solo pasa para un host que la
  lista admite, una de loopback o de metadatos nunca, y un host listado por nombre
  que aún no se resuelve se puede guardar igualmente. Las peticiones
  OAuth de una conexión cuyo propio host está en la lista pueden alcanzar los
  hosts de la lista, fijadas como cualquier otro paso.

Nada que elija un _modelo_ llega a esta comprobación, y nada debería: una URL
elegida por un agent quiere el `safe_download` de Pydantic AI.

!!! info "Detrás de un proxy de salida, quien conecta es el proxy"

    `HTTP_PROXY` y `HTTPS_PROXY` se respetan, porque un despliegue que obliga a un
    proxy de salida perdería si no el OAuth de MCP por completo — y ese proxy es un
    control de salida por derecho propio.

    En ese camino la dirección fijada es la que se le *pide* alcanzar al proxy
    (`CONNECT 93.184.216.34:443`, o una línea de petición en forma absoluta para
    HTTP plano) y no aquella a la que se conecta este proceso, así que la garantía
    termina en el proxy. TLS sigue siendo de extremo a extremo, así que el
    certificado se sigue verificando contra el nombre original.

    Un proxy de políticas que rechace una dirección desnuda rechazará estas
    peticiones; la línea de log que se escribe cuando hay un proxy configurado está
    ahí para que ese fallo sea legible.

### Cuando falla un paso { #when-a-step-fails }

Un paso que falla dice **qué paso se rindió y qué clase de cosa lanzó el error**,
nunca lo que escribió el cliente de arriba.

`httpx2` pone la petición fallida en su mensaje, y las dos peticiones de aquí son
un registro de cliente y una concesión de token — así que citarlo llevaría al
navegador un endpoint de token, alcanzado con credenciales. Un error de pydantic
sobre una respuesta de token ilegible repite el payload que rechazó, que son los
tokens. Los dos se quedan en el log del servidor, que es donde un operador ya
mira.

**Un documento de descubrimiento que nombra una URL que no se puede pedir en
absoluto es la misma clase de respuesta**: un **400** que dice qué endpoint era
inutilizable, y que está malformado.

Ese es un rechazo distinto de «este servidor apuntó el flujo a una dirección
bloqueada». Uno dice que el servidor nos apuntó a un sitio al que este despliegue
no va, el otro que escribió una dirección que nada puede marcar, y contar
cualquiera de los dos como el otro sería una afirmación rotunda sobre de quién fue
la culpa de un fallo.

Una pista `WWW-Authenticate` inutilizable termina ese _candidato_ de
descubrimiento, no el flujo, porque las URI well-known que vienen después se
derivan de la URL que escribió un operador y bien pueden responder.

Esto era un 500 con el cuerpo vacío hasta
[#889](https://github.com/vstorm-co/agenticos/issues/889): `httpx2.InvalidURL` no
deriva de `httpx2.HTTPError`, así que ninguno de los catch del flujo lo veía — y
ninguna comprobación de aquí habría podido verlo, porque la URL se rechaza
mientras se construye la petición, por encima tanto de la comprobación de SSRF
como del cliente fijado. Lo que el parser no pudo leer (`Invalid port:
'client_secret=…'`) es el texto del propio servidor remoto y se queda en el log
con todo lo demás.

!!! warning "La conexión OAuth de una organización sigue siendo la concesión de alguien"

    `POST /mcp-connections/oauth/start` produce una conexión que posee la
    organización, que es para lo que sirve una cuenta de servicio compartida. Pero
    la concesión sigue siendo la de la *persona que consintió* en el provider:
    revocarle el acceso allí deja de hacer funcionar el servidor de la organización
    hasta que se autorice de nuevo.

    Consiente con una cuenta que controle la organización.

### Tres reglas sobre los tokens { #three-rules-about-tokens }

**Un token nunca sigue a una URL que se movió.** Editar la URL de una conexión
descarta su payload de OAuth, su flujo pendiente y sus scopes replicados — tanto
en conexiones personales como de organización — así que la conexión se lee como
«necesita volver a autorizarse» en lugar de enviar a otro host un token emitido
para uno.

En una fila de organización esto es además una frontera entre administradores: un
poseedor de `mcp:manage` que reapunta una conexión que autorizó otro no debe hacer
que la plataforma entregue ese token al host nuevo.

Un token de integración estático también se queda con su host. Mover una conexión
a otro host requiere volver a introducir su token en el mismo guardado, o uno
vacío para borrarlo; una ruta nueva en el mismo host lo conserva.

**Una conexión deshabilitada no reparte tokens en ninguna parte.** El camino de
herramientas del agent la salta, y los portales de triggers también — quien
conservara el `connection_id` de un trigger no puede seguir enumerando
repositorios ni registrando hooks con una credencial que un administrador apagó.
Un run que ya está en curso vuelve a leer la conexión antes de cada llamada a una
herramienta: una vez deshabilitada o archivada, la siguiente llamada falla como
error de herramienta y no se envía nada al servidor.

**Borrar una conexión libera lo que se registró a través de ella.** Cualquier
[trigger de eventos](triggers.md) cuyo webhook en el provider se registró
automáticamente con el token de esta cuenta ve ese hook dado de baja — en la
medida de lo posible, mientras el token todavía existe — y cae de vuelta a la
entrega manual. La URL y el secreto del trigger siguen en pie, así que volver a
apuntar un provider hacia él a mano sigue funcionando.

El flujo de conexión del portal de GitHub también es consciente de las
actualizaciones en el otro sentido: una organización que conectó la entrada de
catálogo de GitHub como una conexión bearer simple antes de que existiera el flujo
OAuth ve esa misma fila reautorizada en su sitio — encontrada por su clave de
catálogo, se llamara como se llamara — en lugar de rechazada o duplicada, y el
bearer token sigue funcionando hasta que llega el nuevo consentimiento.

### Verificar la identidad del miembro { #verify-member-identity }

En los ajustes de la conexión de la organización, activa la opción para
indicar al servidor quién hace la solicitud. Esta opción envía la cabecera
`X-AgenticOS-Identity`. Está desactivada por defecto y se aplica a la URL
HTTPS exacta configurada con
Streamable HTTP o SSE. Cambiar la URL requiere un
nuevo consentimiento. La cabecera acompaña a la autenticación habitual de
la conexión y contiene un JWT ES256 nuevo en cada solicitud.

La afirmación contiene el identificador estable del miembro (`sub`), su
correo verificado (`email`), el nombre visible opcional (`name`), el
identificador de organización (`org`), el identificador y nombre del agente
(`agent`), el identificador de la ejecución raíz (`run`) y `surface`
(`dashboard`, `channel`, `api` o `page`). Un canal vinculado usa el autor
del mensaje. Los runs de API usan al miembro que inició sesión o al emisor
de una clave de API con delegación `mcp:personal:use`. MCP Apps usa al lector actual.
Las llamadas de un agente en una [sala](console.md#rooms) no nombran a nadie,
porque la respuesta llega a todos sus participantes. Si no hay una identidad de
miembro apta, la solicitud incluye solo la autenticación habitual.

Autentica la credencial de conexión en cada solicitud. Verifica el JWT contra
el JWKS público de
`<PUBLIC_BASE_URL>/.well-known/agenticos/identity-jwks.json`. Configura el
emisor de confianza (`PUBLIC_BASE_URL`), la URL exacta del endpoint como
audiencia y la organización de la conexión autenticada. Acepta solo ES256,
exige `typ=agenticos-identity+jwt`, elige la clave por `kid` y valida
`iat`, `nbf` y `exp`.

Permite hasta 30 segundos de desfase de reloj y
rechaza vigencias superiores a cinco minutos. Tras validar, reserva
`(iss, jti)` de forma atómica en un almacén compartido hasta la caducidad
más el desfase. Rechaza las repeticiones y los fallos de verificación o del
almacén. Vincula las cuentas locales por `(iss, org, sub)` y aplica los
permisos del servidor. Si una herramienta requiere la identidad del miembro,
rechaza solicitudes sin afirmación.

Los ejemplos usan PyJWT con el extra de criptografía o jose, y una instancia
compartida de Redis. Implementa `authenticate_connection` /
`authenticateConnection` para verificar la credencial Bearer u OAuth del
servidor y vincular a ella el emisor y la organización configurados.

```python
import time
import jwt
ISSUER = "https://agenticos.example.com"
AUDIENCE = "https://mcp.example.com/mcp"
ORG = "27d291dd-b5ab-489d-be27-f72eba90aac0"
SKEW = 30
jwks = jwt.PyJWKClient(
    f"{ISSUER}/.well-known/agenticos/identity-jwks.json", lifespan=3600, timeout=5
)
def verify_identity(headers, redis):
    authenticate_connection(headers)  # Application code. Raises on failure.
    token = headers["X-AgenticOS-Identity"]
    header = jwt.get_unverified_header(token)
    if header.get("typ") != "agenticos-identity+jwt" or header.get("alg") != "ES256":
        raise ValueError("Unexpected assertion type or algorithm")
    if not isinstance(header.get("kid"), str) or not header["kid"]:
        raise ValueError("Missing key ID")
    claims = jwt.decode(
        token,
        jwks.get_signing_key(header["kid"]),
        algorithms=["ES256"],
        issuer=ISSUER,
        audience=AUDIENCE,
        leeway=SKEW,
        options={
            "strict_aud": True,
            "require": ["iss", "aud", "sub", "org", "iat", "nbf", "exp", "jti"],
        },
    )
    if (
        claims["org"] != ORG
        or not claims["sub"]
        or not claims["jti"]
        or not all(type(claims[k]) is int for k in ("iat", "nbf", "exp"))
        or not claims["iat"] <= claims["nbf"] < claims["exp"] <= claims["iat"] + 300
    ):
        raise ValueError("Invalid member assertion")
    ttl = max(1, claims["exp"] + SKEW - int(time.time()) + 1)
    if not redis.set(f"mcp:identity:{ISSUER}:{claims['jti']}", "1", nx=True, ex=ttl):
        raise ValueError("Replayed member assertion")
    return claims
```

```typescript
import { createRemoteJWKSet, jwtVerify } from "jose";
import type { RedisClientType } from "redis";
const issuer = "https://agenticos.example.com";
const audience = "https://mcp.example.com/mcp";
const org = "27d291dd-b5ab-489d-be27-f72eba90aac0";
const skew = 30;
const jwks = createRemoteJWKSet(
  new URL(`${issuer.replace(/\/+$/, "")}/.well-known/agenticos/identity-jwks.json`),
  { cacheMaxAge: 3_600_000, timeoutDuration: 5_000 },
);
async function verifyIdentity(headers: Headers, redis: RedisClientType) {
  await authenticateConnection(headers); // Application code. Throws on failure.
  const token = headers.get("X-AgenticOS-Identity");
  if (!token) throw new Error("Missing member assertion");
  const { payload, protectedHeader } = await jwtVerify(token, jwks, {
    algorithms: ["ES256"],
    typ: "agenticos-identity+jwt",
    issuer,
    audience,
    clockTolerance: skew,
    maxTokenAge: 300,
    requiredClaims: ["sub", "org", "iat", "nbf", "exp", "jti"],
  });
  const { aud, sub, iat, nbf, exp, jti } = payload;
  if (
    !protectedHeader.kid || aud !== audience || payload.org !== org ||
    typeof sub !== "string" || !sub || typeof jti !== "string" || !jti ||
    typeof iat !== "number" || typeof nbf !== "number" || typeof exp !== "number" ||
    ![iat, nbf, exp].every(Number.isInteger) || iat > nbf || nbf >= exp || exp - iat > 300
  ) {
    throw new Error("Invalid member assertion");
  }
  const ttl = Math.max(1, exp + skew - Math.floor(Date.now() / 1000) + 1);
  if (!(await redis.set(`mcp:identity:${issuer}:${jti}`, "1", { NX: true, EX: ttl }))) {
    throw new Error("Replayed member assertion");
  }
  return payload;
}
```

Para rotar la clave de firma, ejecuta `agenticos keys rotate-identity` en el
despliegue. La primera clave se activa de inmediato. Las siguientes se
publican una hora antes de activarse. Conserva el JWKS en caché durante una
hora como máximo. La clave anterior sigue publicada durante la transición.

## Qué pasa en un turno { #what-happens-on-a-turn }

Cada servidor se sondea con un intercambio corto de `tools/list` antes de que
empiece el turno, y los sondeos corren a la vez. Un servidor tiene 3 segundos para
aceptar la conexión y 10 segundos para todo el intercambio, porque uno que
comprueba el token de cada petición en su proveedor de identidad es lento sin
estar caído. Un servidor que
respondió a su sondeo en los últimos dos minutos, con la misma credencial, no se
vuelve a sondear: el siguiente turno de la conversación lo conecta directamente. Si
ha caído entretanto, ese turno sigue sin sus herramientas y el siguiente lo sondea
de nuevo.

El nombre de una herramienta llega al modelo como el prefijo unido al nombre propio
del servidor, y los proveedores rechazan un nombre de más de 64 caracteres, o con
algo que no sean letras, dígitos, `_` y `-`, rechazando la petición entera. Ese
nombre se ajusta: los caracteres rechazados se sustituyen, el final se recorta y se
añaden ocho dígitos hexadecimales de un hash, así que dos nombres largos siguen
siendo dos herramientas. Al servidor se le sigue llamando por su nombre real.

!!! warning "Un servidor inalcanzable se salta con un aviso, no lanza un error"

    La inicialización se reintenta una vez antes de ejecutar cualquier herramienta. Esta protección cubre los servidores recién comprobados, las conexiones en caché y el MCP integrado de la plataforma. Un fallo al descubrir herramientas deja disponibles las demás. Un fallo de transporte durante una llamada se comunica al modelo como una petición fallida con resultado desconocido; las escrituras nunca se repiten automáticamente. La inicialización local de la plataforma tiene un límite de 15 segundos para autenticación y arranque en frío; las conexiones remotas conservan su límite de 3 segundos.

    Pydantic AI entra en todos los toolsets cuando arranca un run, así que un
    servidor muerto abortaría si no el turno entero: un token caducado en una
    conexión tumbaría todos los agents que la nombran, incluidos los que nunca la
    necesitaron.

    El modelo responde entonces **sin** esas herramientas, y lo sabe: una nota de
    la plataforma junto al mensaje de la persona nombra el servidor, dice que no
    respondió o rechazó la conexión, y pide al modelo que diga que no se pudo
    contactar en vez de informar de un resultado vacío. Vale también para un
    servidor que respondió hace un momento y falla cuando el turno se conecta. Lo
    correcto para un turno de chat, lo incorrecto si dabas por hecho que una
    herramienta siempre estaba ahí.

    La nota no entra ni en el prompt de sistema ni en la conversación guardada, así
    que una comprobación fallida deja el prompt de sistema como estaba. Las
    herramientas del servidor sí salen de la petición en ese turno, por lo que la
    caché de prompts del proveedor aún puede fallar. Una llamada recibe la nota en
    sus instrucciones.

Es un intercambio deliberado. El endpoint `/test` y `last_status` son cómo te
enteras, y el [rastro de auditoría](governance.md#audit) registra lo que se
ejecutó de verdad.

### En un entorno de prueba, y en un eval { #in-a-test-environment-and-in-an-eval }

Un [entorno](environments.md#test-connections) con nombre puede responder a un
binding de la organización con una conexión de prueba — un CRM sandbox en
`staging`. El turno llega entonces al servidor de prueba con el nombre de la
conexión de producción, así que el modelo ve las mismas herramientas; si la
conexión de prueba ya no existe o está desactivada, el binding queda apagado en
ese turno y nunca se llega a producción en su lugar.

En un eval, cada llamada a una conexión de producción se retiene y se registra con
sus argumentos en lugar de ejecutarse. La única excepción es una herramienta que
el servidor marca a la vez con `readOnlyHint: true` y `openWorldHint: false` —
solo lee, y no llega a nada más allá de ese servidor — en una conexión que confía
en esas marcas. Una herramienta que solo lee pero omite `openWorldHint`, o lo
pone en true, se retiene con el motivo `external`: una herramienta de mundo
abierto, como una búsqueda web, pasa sus argumentos a lo que sea que alcance, y
un eval ejecuta texto que nadie ha revisado todavía.

Ambas marcas son una afirmación del propio servidor, y **confiar en ellas es
decisión del operador**: la confianza está desactivada en todas las conexiones,
y nada de este lado comprueba lo que un servidor dice de sí mismo. Actívala solo
para un servidor que sepas que llega a su propio sistema y a nada más. Se activa
en el diálogo **Tools** de la conexión. El diálogo indica cuántas herramientas
afirman ser de solo lectura, y el cambio queda en la auditoría con ese número.

### Páginas que trae una herramienta { #pages-a-tool-comes-with }

Algunos servidores responden a una llamada con una página además de datos:
[MCP Apps](https://modelcontextprotocol.io/extensions/apps/overview), la extensión
oficial `io.modelcontextprotocol/ui`. Una herramienta nombra una página `ui://` en
su `_meta.ui.resourceUri`, y un host que muestra páginas la dibuja con el resultado:
un gráfico, un dashboard, un diagrama con el que alguien puede trabajar.

En una conexión con `mcp_apps` encendido:

- La conexión le dice al servidor que muestra páginas, y una llamada a esa
  herramienta se guarda con lo que la página necesita: su dirección, la entrada de
  la llamada y el resultado completo del servidor (sin imágenes ni blobs). Un
  resultado de más de 1 MiB se muestra solo como texto.

- El **chat web** dibuja la página bajo la respuesta cuando el turno se ha
  guardado, y otra vez al reabrir la conversación. Los channels, la API, el embed
  y la voz muestran el resultado en texto, como antes.

- La página se lee del servidor cada vez que se muestra, a través de una dirección
  firmada que dura cinco minutos, con la credencial de la conexión. Aquí no se
  guarda nada de la página.

- Una página es el resultado de su llamada. Cuando el autor del agent oculta la
  llamada, como `redacted` o `private`, solo quien puede ver la configuración
  del agent recibe la página, sus llamadas de herramientas y sus recursos; a
  los demás se les dice que ya no está. Vea
  [Quién ve las llamadas de una herramienta](#who-sees-a-tools-calls).

- Una página corresponde al mensaje y a la llamada de herramienta exactos que
  se guardaron: si un provider reutiliza un ID de llamada en otro turno, no
  sustituye una página anterior. Cada carga de la dirección firmada vuelve a
  comprobar el acceso actual de quien lee. Cambiar la dirección de la conexión
  o autorizar otra cuenta invalida sus páginas anteriores. El canal de
  comunicación pertenece a ese documento: navegar el marco a otra página no
  transmite al siguiente documento el acceso a llamadas ni una respuesta en curso.

Con `mcp_apps` apagado no cambia nada: el registro de página que Pydantic AI añade a
un resultado así se descarta en el toolset, de modo que ninguna superficie lo ve.

!!! warning "Una página es código del operador del servidor, ejecutado en el navegador de quien lee"

    La página tiene un origen opaco y no puede leer las cookies, el
    almacenamiento ni el DOM de la consola, ni abrir diálogos nativos (`alert`,
    `confirm`, `prompt`). Los recursos externos y las peticiones de red están
    bloqueados por defecto. El diálogo Edit de la conexión permite aprobar hasta
    32 orígenes HTTPS exactos en `mcp_app_domains`. Solo se conceden los
    orígenes que el recurso solicita en `_meta.ui.csp` **y** que la conexión
    aprueba: `resourceDomains` para scripts, estilos, fuentes, imágenes y medios,
    y `connectDomains` para peticiones fetch. Se rechazan comodines, direcciones
    IP privadas, orígenes del despliegue, marcos anidados y URL base propias.
    Un origen aprobado puede recibir los datos que la página le envíe; revísalo
    antes de conceder acceso. Abrir un enlace requiere la decisión de la persona.

    Un diagrama draw.io autocontenido puede mostrarse sin orígenes externos.
    Si su página necesita fuentes opcionales o recursos externos, aprueba solo
    los orígenes exactos que declare su recurso actual, como
    `https://viewer.diagrams.net`. Los metadatos del contenido prevalecen sobre
    los de la lista de recursos; una declaración explícitamente vacía no concede
    nada. Quitar un origen se aplica cuando la página vuelve a cargarse.

La consola reenvía las peticiones MCP de la página a su servidor:
`tools/call` y `resources/read` (solo recursos `ui://`). Una llamada reenviada
queda limitada a lo que podía hacer el run que hizo la llamada original, y a lo
que el binding del agente le permite ahora:

- Va a la conexión de la propia llamada, y la conexión propia de una persona solo
  para esa persona. Quien lee tiene que poder participar en la conversación; leer
  una transcripción compartida no deja actuar a una página.

- La herramienta debe ofrecerse a las páginas (`_meta.ui.visibility`). Las
  herramientas visibles para el modelo se comprueban por su propio nombre contra
  las listas del binding guardado y actual y la lista actual de la conexión.

- Una herramienta auxiliar app-only con la misma `resourceUri` que la página
  exige la herramienta original de la página en cada lista. Se rechaza una URI
  explícita diferente o inválida. Una herramienta app-only compartida por el
  servidor sin `resourceUri` exige **tanto la herramienta original de la página
  como su propio nombre** en cada lista restrictiva; `null` significa sin
  restricciones. Permitir mostrar una página no autoriza una herramienta auxiliar
  no incluida. Las llamadas permanecen en la conexión del servidor de esta página.

- También queda limitada al binding del agente tal como es ahora, de su versión
  publicada: quitar una herramienta de la lista del binding o pedir aprobaciones
  ahí se aplica enseguida a las páginas que ya están en conversaciones. Un agente
  archivado, o sin ese binding, deja a sus páginas sin nada que llamar. Un binding
  aflojado desde entonces no afloja el del run.

- Una llamada que requiere aprobación **espera en la cola de aprobaciones existente**.
  Con `writes`, esto incluye herramientas sin `readOnlyHint` explícito. Revisa la
  herramienta exacta, sus argumentos y la conexión o cuenta MCP antes de decidir.
  Solo un miembro con `approvals:decide` actual puede aprobarla; otro miembro
  puede dejar la página esperando mientras una persona autorizada decide en la
  cola.

- La decisión está vinculada a la llamada de origen guardada, al miembro que la
  solicita, a la herramienta y a los argumentos exactos. Autoriza un único envío,
  no un consentimiento permanente. Antes de ejecutarlo se vuelven a comprobar el
  acceso a la conversación, la identidad de la conexión, las listas de herramientas
  y la autoridad para aprobar. El run original del agente solo indica procedencia:
  aprobar una acción de página no lo reanuda ni inicia una llamada al modelo.

- Una acción pendiente caduca tras `APPROVAL_EXPIRY_HOURS`, como otras
  aprobaciones de herramientas. Las decisiones rechazadas, caducadas, no
  coincidentes o ya consumidas no permiten ejecutar la llamada. Cerrar la página
  no aprueba nada; ábrela de nuevo para solicitar otra acción cuando haga falta.

- El envío se registra de forma duradera antes de contactar con el servidor y
  su resultado se registra por separado como completado, error del servidor o
  desconocido. Un timeout o una respuesta perdida pueden dejar el efecto remoto
  desconocido: comprueba el sistema remoto antes de solicitar otra acción. La
  consola nunca repite automáticamente ese envío.

- El [registro de auditoría](governance.md#audit) conserva solicitudes de
  aprobación, decisiones, consumo e intentos y resultados de llamadas, sin
  argumentos ni resultados de herramientas en esas entradas. La propia
  aprobación conserva los argumentos exactos para quien la revisa. Las páginas
  de una persona comparten 300 solicitudes por minuto, incluidas las consultas
  de aprobaciones. Cada marco admite como máximo cuatro solicitudes simultáneas
  y consulta las aprobaciones pendientes cada cinco segundos. Cada carga reserva
  previamente 8 MiB: 64 MiB por llamada guardada y persona por minuto y 128 MiB
  por persona por minuto. Las nuevas direcciones firmadas comparten estos límites.
  Solo puede ejecutarse una carga por persona y llamada, y 16 por proceso API;
  los límites locales siguen vigentes si Redis falla. El HTML decodificado tiene
  un máximo de 8 MiB, al igual que las respuestas JSON y cada evento SSE.
  El cliente solicita respuestas sin compresión y rechaza la compresión
  inesperada antes de decodificar.

Lo que el host no ofrece a una página lo responde como no encontrado: enviar un
mensaje como la persona, cambiar lo que se le dice al modelo y modos de
visualización distintos de inline. Los servidores alcanzados por SSE no tienen
páginas.

!!! warning "Aplica ambas migraciones MCP Apps antes de activar las páginas"

    Detén los procesos API y workers antiguos antes de aplicar
    `0391_mcp_apps.py` y después `0392_mcp_app_approvals.py`, tras
    `0390_event_delivery_history_idx.py`. La primera añade el interruptor y la
    lista de orígenes por conexión, además de los registros guardados de páginas.
    Las conexiones existentes permanecen desactivadas, sin orígenes aprobados.
    La segunda vincula las aprobaciones a la llamada de origen y a quien la
    solicita, y registra el envío de un solo uso.

    Haz un backup de la base de datos antes de actualizar. El downgrade se
    rechaza mientras exista historial de aprobaciones de acciones de página:
    el código anterior lo leería como aprobaciones ordinarias de runs. Para
    volver atrás, restaura un backup anterior a MCP Apps; no se admite un
    rollback solo de código a través de este cambio. Los nombres de herramientas
    de más de 64 caracteres también bloquean el downgrade de la migración de
    aprobaciones en lugar de truncarse.

#### Ejemplos con Excalidraw y Figma { #design-mcp-apps }

**Excalidraw:** elige la entrada existente del catálogo y conecta sin credenciales.
Activa **Show the server's own pages in the chat**. El endpoint público es
`https://mcp.excalidraw.com/mcp`. Autoriza `https://esm.sh` en **Allowed page origins**
solo si el recurso sigue declarándolo: la página actual carga allí sus dependencias.
No se autoriza ningún origen automáticamente.

Vincula la conexión a tu agente, publícalo y pide un pequeño diagrama de
arquitectura en el chat web. La vista previa inline ofrece controles de
visualización y se reabre desde la conversación guardada. Las herramientas de
checkpoints y exportación siguen sujetas a la lista de herramientas y aprobaciones;
sin `readOnlyHint`, `writes` exige aprobación.

Se admite la **vista previa inline**, no el editor de pantalla completa. El host
no ofrece pantalla completa ni `ui/update-model-context`, que el editor usa para
enviar cambios al modelo. La aplicación externa se abre mediante su herramienta
de exportación y la confirmación de enlaces de la consola. Consulta la [documentación oficial del servidor Excalidraw](https://github.com/excalidraw/excalidraw-mcp).

Si restringes `allowed_tools` en la conexión o el binding del agente, incluye
`create_view` y cada herramienta compartida que quieras usar: `export_to_excalidraw`,
`save_checkpoint` o `read_checkpoint`. Incluye `read_me` cuando el modelo necesite
las instrucciones de dibujo del servidor. Las herramientas app-only permanecen
ocultas al modelo; el permiso de la herramienta de página no las añade a una
lista restrictiva.

**Figma:** la entrada existente del catálogo usa `https://mcp.figma.com/mcp` con OAuth.
Sigue la [configuración del servidor remoto de Figma](https://developers.figma.com/docs/figma-mcp-server/remote-server-installation/):
Figma exige un cliente MCP aprobado y una cuenta Figma. La entrada del catálogo
no registra ni aprueba AgenticOS ante Figma. Para credenciales de cliente emitidas
por el proveedor, usa los campos de cliente OAuth del diálogo de conexión y
registra la URL de retorno exacta que muestra ese diálogo.

Figma se documenta sin afirmar compatibilidad autenticada: una solicitud anónima
responde `401`, lo que no verifica herramientas ni páginas Apps. Activa páginas
solo para herramientas que anuncien MCP Apps; el contexto de diseño o un enlace
normal no es una página interactiva.

### Conectar uno desde el Builder { #connecting-one-from-the-builder }

La pestaña **MCP servers** de un agent lista el catálogo entero, no solo lo que
tiene credenciales. Un servidor que no tiene ninguna no es una casilla — no hay id
de conexión que el spec pueda guardar — así que la tarjeta abre el diálogo de
conexión **ahí mismo**.

Un servidor de token o sin credenciales se conecta sin salir de la página, y la
nueva conexión queda marcada para el agent en cuanto existe. Conectar comprueba el
servidor, y sus herramientas aparecen enseguida a partir de esa comprobación, así
que elegir un servidor, conectarlo y decidir qué puede llamar el agent es un solo
camino. Una comprobación fallida dice por qué en el aviso, y la conexión se queda
para corregirla.

!!! info "OAuth abre una pestaña"

    La pantalla de consentimiento es la del provider, así que no hay dónde quedarse
    — pero sí hay una forma de no perder el agent que estabas editando. Termina en
    la pestaña que se abre y vuelve; el servidor aparece en la lista en cuanto está
    autorizado.

### Un servidor, conectado varias veces { #one-server-connected-several-times }

Una organización puede conectar el mismo servidor más de una vez — un Notion con
acceso de solo lectura a un workspace, otro limitado a una única base de datos, un
tercero con una credencial de administrador. Esa es una forma soportada, no un
apaño: los nombres son únicos por organización y no por entrada de catálogo, y el
nombre es el prefijo de herramientas, así que el modelo ve
`notion_readonly_search` y `notion_admin_search` como herramientas distintas.

Vincula la que deba tener el agent, o varias una junto a otra — ver
[varias cuentas de un mismo servidor](#several-accounts-of-one-server). El
Builder muestra una tarjeta por servidor y lista sus cuentas en los ajustes del
servidor, cada una con su etiqueta y su nombre.

!!! tip "El nombre es toda la distinción"

    `notion` y `notion-2` no le dicen nada a nadie. Nombra una conexión por lo que
    puede alcanzar — `notion-handbook`, `notion-admin` — porque esa cadena es lo
    que lee el modelo cuando decide a qué herramienta llamar.

### Colisiones de nombres { #name-collisions }

!!! note "Las herramientas llevan como prefijo el nombre de la conexión"

    `github-work` se convierte en `github_work_*`, porque dos servidores que
    exponen el mismo nombre de herramienta hacen que Pydantic AI lance un error por
    duplicados, lo que aborta el turno.

    Una lista de permitidos filtra *antes* de poner el prefijo, así que compara
    contra los nombres sin prefijo elegidos en la UI.

Dos conexiones cuyos nombres se reducen al mismo prefijo se deduplican — gana la
primera, con un aviso que nombra a la perdedora. Los servidores gestionados por el
despliegue van ordenados primero, así que ganan a una conexión de usuario que dé
la casualidad de elegir el mismo nombre.

Un prefijo separa las herramientas de un servidor de las de otro, pero no de las
demás herramientas del agent. Una conexión llamada `request` cuyo servidor ofrece
`capability` presenta `request_capability`, que casi todo agent ya tiene, y `create`
con `chart` cae en el `create_chart` de la capability charts.

Publicar rechaza esa vinculación, comparando las herramientas que listó la última comprobación de la
conexión con las de las capabilities del agent y las de la propia plataforma. Si una
colisión llega aun así a un run - un servidor añadió la herramienta, o una conexión
cambió de nombre -, el servidor entero queda fuera de ese turno y al modelo se le
dice por qué, como en una colisión de prefijos. Cambia el nombre de la conexión o
restringe sus herramientas.

### Estado, uso y llamadas { #health-users-and-calls }

La tarjeta de un servidor en la página MCP servers muestra su estado como un
anillo alrededor de su logo: verde cuando sus cuentas responden, ámbar cuando una
no respondió en la última comprobación o necesita autorización, discontinuo
cuando todas están desactivadas, y ninguno para un servidor que nadie conectó. Un
lector de pantalla lee el estado en palabras. **Manage** en la tarjeta abre la
lista de sus cuentas, que dice cuál y qué dijo; quien gestiona los servidores MCP
puede volver a comprobarlo ahí.
Una cuenta OAuth cuyo inicio de sesión no se pudo renovar se muestra como
pendiente de autorización y no como inalcanzable, con **Autorizar** para volver
a iniciar sesión.

Cada quince minutos el despliegue comprueba cada servidor de la organización, y
cada run comprueba antes del turno los servidores a los que está vinculado su
agent. Cuando un servidor deja de responder, los administradores y los
propietarios de los agents vinculados a él reciben una notificación **MCP server
not answering** por esa caída, por muchas comprobaciones o runs que la detecten,
y **MCP server answering again** cuando vuelve. La siguiente caída vuelve a
avisar. Ambas llegan en la aplicación y por correo, y cada persona puede
desactivar cualquiera en **Settings → Notifications**. La conexión propia de un
miembro no envía ninguna, y un inicio de sesión que hay que renovar no cuenta
como caída.

En la página MCP, cada cuenta de la organización nombra los agents vinculados a
ella, y **What agents asked it** lista las últimas llamadas a sus herramientas:
qué herramienta, qué agent, cómo fue y en qué run. Lo que se preguntó y se
respondió no se muestra: se queda en la conversación. Cada llamada registra la conexión que
la atendió, así que la conexión propia de un miembro con el mismo nombre no
aparece, y las llamadas anteriores a ese registro no aparecen en absoluto. API: `used_by` en
`GET /api/v1/mcp-connections` y `GET /api/v1/mcp-connections/{id}/calls`.

**Añadir a un agent** vincula una cuenta al borrador del agent elegido, y
conectar una con una clave, o terminar su inicio de sesión, ofrece lo mismo.

### Archivar una conexión { #archiving-a-connection }

Una cuenta que nadie usa se puede archivar en lugar de borrarla: **Archivar** en
el menú de la cuenta en la página de servidores MCP. Las cuentas de la
organización necesitan `mcp:manage`; un miembro solo archiva las suyas. No se
borra nada: la credencial, la lista de herramientas permitidas y cada vínculo con
la cuenta se conservan. Mientras está archivada:

- los agents que la vinculan conservan el vínculo y dejan fuera sus herramientas,
  como con una cuenta apagada. Sus specs no cambian, y publicar con el vínculo
  está permitido. La página del agent y el diálogo de publicación dicen que la
  cuenta está archivada a quien pueda leer la configuración del agent, con
  **Restaurar** para quien tenga `mcp:manage` y **Desvincular** para quien pueda
  editar el agent. `GET /agents/{id}/archived-connections` nombra las cuentas
  archivadas que vincula ese agent, y ninguna otra;
- cuando una persona tiene varias cuentas de un servidor, un vínculo a *la cuenta
  propia de cada persona* se salta la archivada y usa la siguiente;
- es de solo lectura. Editarla, comprobarla, volver a iniciar sesión y conectar
  una cuenta con el mismo nombre se rechazan con «Restore it first». Borrarla
  sigue abierto, y su nombre sigue ocupado;
- las listas por defecto, el selector del Builder, el paso de workflow **MCP
  call** y la comprobación de salud programada la dejan fuera. Archivar cierra una
  caída abierta, así que no llega **MCP server answering again**. Los
  watches que la leen se detienen como **Conexión archivada** y se reanudan al
  restaurarla. Una rutina activa que recibe sus eventos a través de ella, o la
  lee como fuente, no se ejecuta mientras está archivada y vuelve a ejecutarse al
  restaurarla. No se puede configurar nada nuevo a través de ella.

`GET /mcp-connections/{id}/archive-impact` (y lo mismo bajo `/me/mcp-connections`)
nombra los agents activos que vinculan la cuenta, o la usan como sistema de prueba
de un entorno, entre los que puedes inspeccionar, cuenta el resto y cuenta las
rutinas y los watches activos a los que llega, y los workflows publicados cuyo paso
**MCP call** la usa; la confirmación lo muestra.

`POST …/archive` la aparta, con la entrada de auditoría `mcp_connection.archived`.
`POST …/unarchive` la restaura encendida o apagada, como estaba, escribe
`mcp_connection.unarchived` y comprueba una vez una cuenta encendida:
`needs_reconnect` en la respuesta y un aviso en la consola dicen que la comprobación
falló. `GET /mcp-connections?include_archived=true` lista las cuentas archivadas
junto al resto; el estado **Archivadas** del filtro de la página de servidores MCP
las lista para restaurarlas o borrarlas.

La limpieza sugiere archivar un servidor de la organización que ningún agent
ha llamado en un tiempo, y borrar uno archivado hace mucho. Sugiere lo mismo a
un miembro sobre sus propias conexiones, solo a él; consulte
[Limpieza](governance.md#housekeeping). El estado **To review** del filtro lista
los servidores de la organización a los miembros con `mcp:manage`, y las
conexiones propias de un miembro, cada una en la tarjeta de su servidor, a ese miembro. La
página guarda el filtro de estado en su dirección, como `?show=review` o
`?show=archived`.

En el diálogo de conexiones del servidor, una cuenta de la organización dice
cuándo la llamó un agent por última vez, con qué frecuencia la alcanza la
comprobación de estado y cuántas alertas de caída generó en 30 días. La cuenta
propia del lector dice cuándo la llamó por última vez y muestra su sugerencia.
Una llamada a una conexión propia de un miembro registra esa conexión, en la
organización donde se hizo la llamada; las llamadas anteriores a ese registro
cuentan como ninguna, así que una conexión propia que nadie ha llamado desde
entonces cuenta desde la actualización que empezó a registrarlas.

## El catálogo { #the-catalog }

Un selector que empieza vacío y pide una URL es un selector que nadie usa, así que
los servidores comunes vienen con los metadatos necesarios para conectarlos: la
URL, cómo se autentica, qué decirle a quien vaya a pegar una credencial.

Esta es una lista mantenida a mano, **no** un espejo del registro público. Cada
entrada es una pequeña promesa — que alguien miró el servidor, que el flujo de
autenticación funciona, que la descripción es honesta — y un registro replicado no
puede hacer esa promesa.

!!! info "Qué añadiría de verdad replicarlo"

    El registro oficial se leyó entero en agosto de 2026: 20.100 registros, 7.127
    de ellos la versión actual de un servidor activo, 5.824 con un endpoint HTTPS
    alojado, repartidos en 5.141 hosts distintos. Así que los «miles de servidores»
    que anuncia un registro son reales.

    Cruzado con este catálogo, **cuatro** de esos hosts pertenecían a una empresa
    que la mayoría de los lectores reconocería y faltaban aquí — CircleCI, New
    Relic, Statsig y Lusha, los cuatro ya listados. El resto de los hosts
    sin cubrir son servidores de un solo proyecto, proxies en `workers.dev`,
    herramientas de SEO y juegos: alfabéticamente, los primeros son una consulta de
    precios del suelo, una herramienta de licitación para contratistas y un
    servicio húngaro de presupuestos de ventanas.

    Los dos hechos merecen sostenerse a la vez. Al catálogo no le faltan entradas
    porque nadie haya mirado; tiene la longitud que tiene porque una lista
    comprobada a mano de cosas que una empresa usa de verdad converge alrededor del
    centenar.

### El registro está en la misma lista, y en la base de datos { #the-registry-is-in-the-same-list-and-in-the-database }

Así que el espejo también se envía, y **/mcp es una sola lista con todos ellos** —
el catálogo curado primero, luego los servidores propios de la organización, y
luego el registro replicado, paginados: más de
4.700 servidores, la cifra que muestra la galería. No una
rejilla curada con una búsqueda que llega más lejos: una lista, un paginador, un
recuento.

Eso necesitaba una tabla. `mcp_registry_servers` es de todo el despliegue y no
tiene `organization_id`, que es toda la razón de que sea una tabla en lugar de
cinco mil filas por tenant — la galería de skills resolvió la cuestión vecina al
revés, y la diferencia es que un catálogo no son datos de un tenant. La llena
`agenticos cmd mcp-registry-sync`, desde la instantánea empaquetada o, con
`--fetch`, desde el registro en vivo.

Guardado en la base de datos porque un archivo no se puede paginar. Miles de
entradas en memoria podrían responder a «servidores que casan con
'linear'» y no podrían responder a «la cuarta página de todos ellos» sin cargarlo
todo y cortarlo. El ranking se movió a SQL con ello, por la misma razón: ordenar
una página es ordenar lo que esa página haya contenido. Tres bandas — el servidor
que se _llama_ Linear, luego los nombres que meramente lo contienen, luego las
descripciones que lo mencionan — nombre más corto primero dentro de una banda, así
que `Stripe` gana a `Sweden Payments (Stripe)`.

Es una lista con un dato en algunas filas, no dos listas. Una fila del registro
lleva una insignia **Registry** donde una curada lleva su tipo de autenticación,
porque la diferencia merece conocerse antes de que alguien pegue una credencial:
aquí nadie la revisó, la descripción es la de quien publica, y no hay pista sobre
el token — el registro no tiene un campo así que replicar.

Del tamaño se siguen tres cosas, y cada una es la razón de que sea una búsqueda y
no un listado:

- **Paginado por el servidor, no filtrado por el navegador.** Cincuenta por
  página, y la consulta, la categoría y la página son todas peticiones. Un límite
  de página cae dentro del join — 99 filas curadas contra un tamaño de página de
  50 — así que la aritmética vive en `mcp_listing.page` con un test sobre ese
  límite, porque un error de uno ahí se salta un servidor o lo muestra dos veces en
  una lista donde nadie notaría cuál.

  **Connected** incluye todos los servicios accesibles con una cuenta guardada
  de la organización o personal, incluidos los servidores personalizados y las
  entradas del catálogo o del registro en otras páginas. Varias cuentas comparten
  una tarjeta de servidor. Las cuentas desactivadas y las que requieren atención
  siguen visibles para gestionarlas. Los filtros de búsqueda, categoría, inicio
  de sesión y estado de conexión se aplican antes de contar y paginar los
  resultados.

  Los enlaces guardados de servidores vuelven a abrir el diálogo de cuentas aunque
  una comprobación fallida del registro o un duplicado oculte el servidor en
  **All**. La comparación de URL conserva las mayúsculas y minúsculas de las rutas
  y los valores de consulta, por lo que los endpoints distintos permanecen separados.
  Al volver a autorizar una cuenta se utiliza la URL guardada de esa cuenta.

  En Connected y en el registro, las claves exactas tienen prioridad sobre los resultados
  relacionados, de modo que un enlace guardado se resuelve aunque otras descripciones
  mencionen la misma clave. Las entradas del registro con nombres idénticos mantienen un orden
  estable entre páginas.

  Si la sincronización elimina una entrada del registro, su clave guardada sigue abriendo las
  cuentas existentes. Volver del inicio de sesión en una ventana emergente actualiza tanto las
  páginas de servidores como los enlaces guardados a cuentas.

- **Una categoría también llega al espejo.** El registro no tiene categorías,
  así que cada entrada recibe una al sincronizar a partir de su propio nombre y
  descripción, contando las palabras por las que se reconoce cada categoría; una
  entrada que no nombra ninguna se archiva en _other_ en lugar de adivinarle un
  encabezado. El filtro **Sign-in** pregunta por lo que pide un servidor - OAuth,
  un token, nada -, y para una entrada replicada es lo que encontró la
  comprobación del catálogo.
- **Iconos locales.** Los servicios seleccionados usan marcas incluidas. Las entradas del registro sin logo conocido usan pictogramas de servicio o categoría, en lugar de solicitar un favicon para cada servidor. Las conexiones privadas sin clasificar conservan un monograma. El catálogo funciona sin conexión y no revela los dominios consultados a un servicio externo de favicons.
- **Una instantánea, no un proxy.** Una instalación no debe dejar de funcionar
  porque el registro de otra persona esté caído, y un nombre que ayer resolvía y
  hoy no resuelve a nada es peor que uno que nunca estuvo.

  `make platform-bootstrap` la carga, así que un despliegue nuevo la tiene sin
  que nadie lea esto. `agenticos cmd mcp-registry-sync` la refresca, y `--fetch`
  lee el registro en vivo en lugar de la instantánea empaquetada. En un
  despliegue anterior a la tabla, la lista es el centenar curado hasta que se
  ejecuta la sincronización — que es lo que era antes de todo esto, así que nada
  empeora mientras alguien encuentra el momento.

Un servidor que no está en ninguna de las dos listas sigue siendo alcanzable:
**Custom server** acepta cualquier URL y no necesita entrada de catálogo alguna.

!!! info "Cuatro de estos son pasarelas, y son una promesa distinta"

    Composio, Pipedream, Activepieces y Smithery no son la API de un producto -
    cada uno es un endpoint hacia cientos o miles de otras, con las credenciales
    guardadas de su lado. Así que la entrada del catálogo responde por la
    *pasarela*, y lo que el agent puede alcanzar de verdad se decide en la consola
    de esa pasarela, por quien la configurara allí.

    Merece saberse antes de comparar tamaños de catálogo con un proveedor que
    anuncia miles de integraciones: ese número casi siempre es un endpoint de este
    tipo, no miles de servidores que alguien revisó. Las dos formas son útiles, y no
    son la misma afirmación.

### Aplicar restricciones de acceso a servidores { #enforce-server-access }

Las preferencias de la galería controlan la visibilidad. Para limitar el uso, configure `MCP_SERVER_POLICY_FILE` en cada proceso de API y de trabajo. Monte el mismo directorio en modo de solo lectura y reemplace el archivo JSON de forma atómica. La siguiente comprobación leerá las reglas nuevas incluso en chats abiertos. Si falta el archivo, no es válido o supera 1 MiB, se bloquea el acceso. Sin esta opción se conserva el comportamiento actual.

```json
{
  "deployment": {"mode": "allow-list", "keys": ["notion", "linear"]},
  "personal": {"mode": "allow-list", "keys": []},
  "organizations": {
    "5faca47a-18d2-4856-a476-07359600fa43": {"mode": "allow-list", "keys": ["notion"]}
  }
}
```

Cada conexión debe cumplir `deployment`. La regla del UUID de la organización puede restringirla más. Los espacios personales sin regla propia y las solicitudes sin organización usan `personal` cuando existe. Aquí la organización indicada solo puede usar Notion. Otras organizaciones compartidas también pueden usar Linear. Los espacios personales no pueden usar ninguno.

Cada regla admite `mode` con `all` (predeterminado) o `allow-list` con claves del catálogo en `keys`. Las direcciones propias requieren una coincidencia exacta en `custom_urls` o `allow_custom: true`. Esta opción con `all` permite todos los servidores. Con restricciones, la URL debe coincidir con la del catálogo. Para entradas variables o privadas, asigne a cada clave su URL exacta en `endpoints` en el nivel superior. Omita las credenciales.

La comprobación cubre creación, inicio de sesión, pruebas, publicación de agentes, llamadas de flujos, MCP Apps y herramientas de agentes en chat y API. Las conexiones bloqueadas conservan sus credenciales y se pueden eliminar. Los permisos y controles de red siguen vigentes. El servidor interno de la plataforma y las cuentas nativas conectadas funcionan por separado.

### Cómo se mantiene el catálogo { #how-the-catalog-is-kept }

La promesa se degrada. El servidor de referencia oficial de Postgres se archivó
fuera de `modelcontextprotocol/servers` en 2025 y este catálogo siguió enlazándolo,
así que lo único que la entrada le ofrecía a un lector era un 404. En octubre de
2026 Linear había dejado `/sse`, Pipedrive se había mudado a otro host y doce
entradas curadas tenían un servidor alojado que nadie había anotado. Por eso ahora
se llama a cada servidor listado, como lo llama una primera conexión, con un
comando:

```bash
uv run agenticos cmd mcp-catalog-check --report catalog-check.md
```

Envía a cada servidor el handshake de MCP sin credenciales y registra lo que pasó:
respondió y listó sus herramientas (**open**, con cuántas solo leen), rechazó y
publica metadatos OAuth (**sign in**), rechazó sin esos metadatos (**token**), o
no respondió como un servidor MCP en absoluto (**unreachable**, **broken**, o
**refused** para una dirección dentro de una red). Dos entradas del registro en
una misma dirección son un solo servidor, y se queda el nombre más corto. No se
inicia sesión en ningún sitio: si las herramientas funcionan una vez conectado es
la prueba propia de la conexión.

Lo que encontró se ve en las tarjetas. Un servidor que respondió dice **Checked**
con la fecha, y sus recuentos de herramientas donde las listó. Un servidor curado
que no respondió lo dice en rojo y sigue listado, porque alguien lo eligió; una
entrada replicada que no respondió, o que repite otra, deja de ofrecerse. Una
entrada curada que promete OAuth y no publicó los metadatos para ello no se marca
como comprobada, porque su **Connect** es el botón que fallaría.

La comprobación se ejecuta antes de cada versión con `--snapshot`, que escribe
`app/core/catalog/mcp_checks.json`; `make platform-bootstrap` la carga, así que un
despliegue nuevo empieza con aquello contra lo que se comprobó la versión. Ejecuta
el comando en un despliegue para comprobar de nuevo; sus propios resultados se
conservan por encima de los incluidos. `--source catalog` comprueba solo la lista
curada en unos diez segundos; el registro entero tarda unos minutos. El informe
lista cada entrada curada con lo que declara, lo que se encontró y por qué alguna
no pasó.

`(self-hosted)` más abajo significa que la entrada describe el servidor pero la
URL la pones tú: o bien porque corre en tu propia infraestructura, o bien porque
el proveedor emite un endpoint por cuenta.

### Desarrollo { #development }

| Servidor | Auth | URL |
| --- | --- | --- |
| GitHub | token | `https://api.githubcopilot.com/mcp/` |
| Cloudflare docs | none | `https://docs.mcp.cloudflare.com/mcp` |
| battle.training | none | `https://api.battle.training/mcp` |
| GitLab | token | self-hosted |
| Postman | token | `https://mcp.postman.com/mcp` |
| Vercel | oauth | `https://mcp.vercel.com/` |
| Netlify | oauth | `https://mcp.netlify.com/mcp` |
| Railway | token | `https://mcp.railway.app/mcp` |
| Floo | token | `https://api.getfloo.com/mcp` |
| Replit | oauth | `https://mcp.replit.com/server/mcp` |
| Hugging Face | token | `https://huggingface.co/mcp` |
| Buildkite | oauth | `https://mcp.buildkite.com/mcp` |
| Semgrep | token | `https://mcp.semgrep.ai/mcp` |
| Clerk | oauth | `https://mcp.clerk.com/mcp` |
| WorkOS | oauth | `https://mcp.workos.com/mcp` |
| Render | token | `https://mcp.render.com/mcp` |
| CircleCI | oauth | `https://mcp.circleci.com/v1/mcp` |

### Gestión de proyectos { #project-management }

| Servidor | Auth | URL |
| --- | --- | --- |
| Linear | oauth | `https://mcp.linear.app/mcp` |
| Jira & Confluence | oauth | `https://mcp.atlassian.com/v1/sse` |
| Asana | oauth | `https://mcp.asana.com/sse` |
| ClickUp | oauth | `https://mcp.clickup.com/mcp` |
| Trello | oauth | `https://mcp.trello.com/v1` |
| Todoist | oauth | `https://ai.todoist.net/mcp` |
| monday.com | oauth | `https://mcp.monday.com/mcp` |

### Datos y analítica { #data-and-analytics }

| Servidor | Auth | URL |
| --- | --- | --- |
| PostgreSQL | token | self-hosted |
| Supabase | token | `https://mcp.supabase.com/mcp` |
| Elasticsearch | token | self-hosted |
| Airtable | token | `https://mcp.airtable.com/mcp` |
| Snowflake | token | self-hosted |
| Databricks | token | self-hosted |
| Google BigQuery | oauth | `https://bigquery.googleapis.com/mcp` |
| PostHog | token | `https://mcp.posthog.com/mcp` |
| Mixpanel | token | `https://mcp.mixpanel.com/mcp` |
| Google Analytics 4 | token | self-hosted |
| Neon | oauth | `https://mcp.neon.tech/mcp` |
| Amplitude | token | `https://mcp.amplitude.com/mcp` |
| Firecrawl | token | `https://mcp.firecrawl.dev/mcp` |
| Exa | token | `https://mcp.exa.ai/mcp` |
| Tavily | token | `https://mcp.tavily.com/mcp` |
| Bright Data | token | `https://mcp.brightdata.com/mcp` |
| Qdrant | none | `https://mcp.qdrant.tech/mcp` |
| Statsig | token | `https://api.statsig.com/v1/mcp` |

### Comunicación, soporte, conocimiento { #communication-support-knowledge }

| Servidor | Auth | URL |
| --- | --- | --- |
| Slack | oauth | `https://mcp.slack.com/mcp` |
| Microsoft Work IQ | oauth | `https://workiq.svc.cloud.microsoft/mcp` |
| Google Workspace (self-hosted) | oauth | self-hosted |
| Microsoft 365 (self-hosted) | oauth | self-hosted |
| Zoom | oauth | self-hosted |
| Intercom | oauth | `https://mcp.intercom.com/sse` |
| Notion | oauth | `https://mcp.notion.com/mcp` |
| GitBook | token | `https://mcp.gitbook.com/mcp` |
| Sanity | token | `https://mcp.sanity.io/mcp` |
| DeepWiki | none | `https://mcp.deepwiki.com/mcp` |
| Health Vietnam | none | `https://healthvietnam.com/mcp` |
| Supermemory | token | `https://mcp.supermemory.ai/mcp` |
| Contentful | token | `https://mcp.contentful.com/mcp` |
| Storyblok | token | `https://mcp.storyblok.com/mcp` |
| Vapi | token | `https://mcp.vapi.ai/mcp` |

### Finanzas, ventas, comercio { #finance-sales-commerce }

| Servidor | Auth | URL |
| --- | --- | --- |
| Stripe | token | `https://mcp.stripe.com` |
| PayPal | oauth | `https://mcp.paypal.com/sse` |
| Xero | oauth | `https://mcp.xero.com/mcp` |
| HubSpot | oauth | `https://mcp.hubspot.com/` |
| Shopify | oauth | self-hosted |
| Attio | oauth | `https://mcp.attio.com/mcp` |
| Pipedrive | oauth | `https://mcp.pipedrive.ai/mcp` |
| Lusha | oauth | `https://mcp.lusha.com` |

### Observabilidad { #observability }

| Servidor | Auth | URL |
| --- | --- | --- |
| Sentry | oauth | `https://mcp.sentry.dev/mcp` |
| [LogBrew](https://docs.logbrew.co/guides/mcp) | oauth | `https://logbrew.co/mcp` |
| Grafana | token | `https://mcp.grafana.com/mcp` |
| PagerDuty | oauth | `https://mcp.pagerduty.com/mcp` |
| Datadog | token | `https://mcp.datadoghq.com/api/unstable/mcp-server/mcp` |
| Pydantic Logfire | token | `https://logfire-us.pydantic.dev/mcp` |
| LangSmith | token | `https://api.smith.langchain.com/mcp` |
| Honeycomb | token | `https://mcp.honeycomb.io/mcp` |
| New Relic | token | `https://mcp.newrelic.com/mcp` |

### Marketing y diseño { #marketing-and-design }

| Servidor | Auth | URL |
| --- | --- | --- |
| Mailchimp | oauth | `https://ai-inc.mailchimp.com/claude/mcp/v2` |
| Resend | token | `https://mcp.resend.com/mcp` |
| Webflow | oauth | `https://mcp.webflow.com/mcp` |
| Wix | oauth | `https://mcp.wix.com/mcp` |
| WordPress.com | oauth | `https://public-api.wordpress.com/wpcom/v2/mcp/v1` |
| Semrush | oauth | `https://mcp.semrush.com/v1/mcp` |
| Meta Ads | oauth | `https://mcp.facebook.com/ads` |
| Google Ads | token | self-hosted |
| Similarweb | token | `https://mcp.similarweb.com/mcp` |
| Figma | oauth | `https://mcp.figma.com/mcp` |
| Miro | oauth | `https://mcp.miro.com/mcp` |
| Lucid | oauth | `https://mcp.lucid.app/mcp` |
| Excalidraw | none | `https://mcp.excalidraw.com/mcp` |
| Canva | oauth | `https://mcp.canva.com/mcp` |
| Mint | oauth | `https://mcp.mint.gg/mcp` |
| Klaviyo | oauth | `https://mcp.klaviyo.com/mcp` |

### Automatización, almacenamiento, productividad, medios { #automation-storage-productivity-media }

| Servidor | Auth | URL |
| --- | --- | --- |
| Zapier | oauth | `https://mcp.zapier.com/api/mcp/mcp` |
| Make | token | self-hosted |
| n8n | token | self-hosted |
| Box | oauth | `https://mcp.box.com/mcp` |
| Dropbox | oauth | `https://mcp.dropbox.com/mcp` |
| Calendly | oauth | `https://mcp.calendly.com/` |
| Typeform | oauth | `https://api.typeform.com/mcp` |
| SurveyMonkey | oauth | `https://mcp.surveymonkey.com/mcp` |
| QuestionPunk | oauth | `https://app.questionpunk.com/api/v1` |
| DeepL | oauth | `https://mcp.deepl.com/v1/mcp` |
| ElevenLabs | oauth | `https://api.elevenlabs.io/v1/mcp` |
| Magic Hour | token | `https://mcp.magichour.ai/?profile=core` |
| Fireflies | token | `https://mcp.fireflies.ai/mcp` |
| Egnyte | oauth | `https://mcp-server.egnyte.com/mcp` |
| Apify | token | `https://mcp.apify.com` |
| Tally | token | `https://api.tally.so/mcp` |
| Pipedream | oauth | `https://mcp.pipedream.net/v2` |
| Composio | token | self-hosted |
| Activepieces | token | `https://mcp.activepieces.com/mcp` |
| Cal.com | token | `https://mcp.cal.com/mcp` |

### Cualquier otra cosa { #anything-else }

**Smithery** — token — `https://mcp.smithery.ai/mcp`. Una pasarela de registro:
los servidores que se alcanzan a través de ella son los que esa cuenta tenga
instalados en Smithery, así que lo que el agent puede hacer se decide allí y no
aquí.

**Custom server** — cualquier servidor MCP alcanzable por URL. Sus herramientas se
introspeccionan al conectar, y nada de él necesita estar antes en el catálogo. El
catálogo le ahorra a alguien buscar una URL; no es una puerta.

Escribir la dirección de un servidor propio le pregunta si se puede iniciar sesión:
el mismo descubrimiento que hace un flujo OAuth (RFC 9728, luego RFC 8414), sin
registrar nada, mediante `POST /api/v1/me/mcp-connections/probe`. Si se puede,
**OAuth** queda elegido y Conectar abre el inicio de sesión; si el servidor no
registra aplicaciones por sí mismo, el diálogo pide un client ID y un secreto
creados en el proveedor; si no publica metadatos OAuth, queda un token o ninguna
credencial.

Para añadir una entrada a la lista, ver
[Añadir un servidor al catálogo de MCP](howto/add-mcp-server.md).

<a id="outlook-setup"></a>

### Microsoft 365 y Outlook { #microsoft-365-and-outlook }

Dos entradas del catálogo llegan a Microsoft 365, y hacen cosas distintas.

**Microsoft 365 (self-hosted)** es
[`softeria/ms-365-mcp-server`](https://github.com/softeria/ms-365-mcp-server), un
servidor que ejecutas tú con `--http` y una aplicación registrada en Microsoft
Entra. Busca y lee correo de Outlook, crea borradores de respuesta en un hilo, los
envía y gestiona eventos del calendario. Añade `--org-mode` para llegar a buzones
compartidos y a Teams. Escribe su dirección, terminada en `/mcp`; cada conexión
inicia sesión como una cuenta de Microsoft. Un host de tu propia red necesita
`OUTBOUND_PRIVATE_ALLOWLIST` o `MCP_ALLOWED_HOSTS`, como arriba. Es la entrada que
usa un workflow para responder al correo: consulta [responde al correo con un
borrador aprobado](howto/answer-mail-with-approved-draft.md).

**Microsoft Work IQ** es el servidor alojado del propio Microsoft, para preguntar en
una sola llamada por correo, reuniones, chats y archivos. Se diferencia en lo que
permite:

- Bloquea los cambios - crear, actualizar, enviar - hasta que un administrador del
  tenant los permita por política.
- Se factura en Copilot Credits y devuelve 25 resultados por defecto.
- Solo inicia sesión mediante Microsoft Entra, como la persona que conecta:
  registra una aplicación con el permiso de Work IQ
  y la URL de redirección de esta consola, que muestra el
  diálogo de conexión, y escribe su client ID al conectar. Entra no registra un
  cliente en el acto, así que el client ID no es opcional.

Los servidores de Work IQ por aplicación - Mail, Calendar, Teams, SharePoint,
OneDrive y Word - ya no están en el catálogo, porque Microsoft solo los mantiene
por compatibilidad. Una conexión ya creada con uno de ellos sigue funcionando, por
su dirección. Un agent que enlaza uno como servicio propio de cada persona se
rechaza en su próxima publicación: enlaza en su lugar **Microsoft 365
(self-hosted)** o **Microsoft Work IQ**.

### Gmail y Google Workspace { #gmail-and-google-workspace }

### Elegir MCP o capabilities de Google incorporadas { #choose-mcp-or-built-in-google-capabilities }

Para operaciones de Gmail, Calendar, Drive, Docs, Sheets y Slides ya cubiertas por AgenticOS, empiece por las [capabilities incorporadas](integrations.md). Usan las API normales de Google y no requieren el Developer Preview del MCP alojado ni un cliente OAuth para agentes de IA. Un administrador configura Google una vez en **Vault → Integraciones**; después cada persona conecta cuentas desde **Controles del chat → Preferencias → Tus cuentas** o **Integraciones** (`/mcp-servers`), donde los servicios integrados aparecen primero. Un agente también puede usar cuentas de la organización seleccionadas explícitamente. Se admiten varias cuentas.

Los servidores Workspace MCP alojados por Google añaden requisitos: pertenecer al Developer Preview, habilitar API del producto y MCP, marcar el cliente OAuth para agentes de IA y configurar el callback. La admisión al preview y las aprobaciones administrativas pueden retrasar la configuración; no prometa acceso inmediato ni un plazo fijo. Los servidores Workspace MCP autoalojados o de terceros tienen sus propios requisitos y no son el mismo servicio preview. Consulte [la configuración MCP de Google](https://developers.google.com/workspace/guides/configure-mcp-servers).

La verificación OAuth es distinta de la admisión a MCP. Las aplicaciones externas con permisos sensibles o restringidos pueden necesitar revisión de Google; existen excepciones para usos internos, personales y de prueba elegibles. Los permisos restringidos también pueden exigir una evaluación de seguridad. Esto puede aplicarse a las capabilities nativas: no evitan la verificación. Consulte [permisos sensibles](https://developers.google.com/identity/protocols/oauth2/production-readiness/sensitive-scope-verification) y [restringidos](https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification). Compruebe el estado real de la aplicación en lugar de afirmar que toda conexión debe esperar revisión.

Al ayudar con Google, determine la operación y de quién son las cuentas. Prefiera una capability nativa si cubre la operación; proponga MCP para herramientas adicionales, un servidor ya configurado o una preferencia del usuario. Compruebe los vínculos del agente y el acceso a cuentas antes de prometer acciones. Si falta acceso, dirija al administrador a configurar el proveedor o al usuario a conectar su cuenta. Una capability incluida en AgenticOS no está necesariamente activada y conectada para ese agente.

### Servidores remotos oficiales de Google { #official-google-remote-servers }

El catálogo incluye los servidores Workspace alojados por Google: Gmail, Calendar,
Drive, Docs, Sheets, Slides, Chat, People, Classroom y Universal Search. Son
servicios Developer Preview, independientes de la integración Workspace
autohospedada. Únete al programa de vista previa de Google, habilita la API del
producto y el servicio MCP, y crea un cliente OAuth web para un agente de IA.
Registra la dirección callback exacta del diálogo de conexión e introduce allí
el ID y el secreto del cliente. Chat también requiere una aplicación Chat
configurada; Classroom necesita una clase y un alumno de prueba.
Consulta [la guía de Google](https://developers.google.com/workspace/guides/configure-mcp-servers).

Las conexiones a los servidores MCP alojados por Google abren la configuración obligatoria del cliente antes de iniciar sesión, con la URL de redirección y un enlace a la guía de Google. El ID y el secreto son obligatorios; AgenticOS no intenta registrar el cliente automáticamente en Google. Si otro proveedor rechaza el registro, se muestran instrucciones de recuperación en lugar de un rechazo genérico.

Las entradas Cloud incluyen BigQuery, Cloud Storage, Cloud Run, Compute Engine,
GKE, Firestore, Cloud SQL, Spanner, Logging, Monitoring y otros servicios.
Habilita sus API y concede MCP Tool User y los roles IAM específicos del producto.
Consulta disponibilidad, costes y restricciones regionales en la guía enlazada.
Secure Source Manager usa por defecto revisión de código en US Central; Gemini
Enterprise Agent Platform usa el conjunto generate. Cambia el endpoint para otras
regiones o conjuntos documentados. [El directorio de Google](https://docs.cloud.google.com/mcp/supported-products)
también enumera servicios cuyos endpoints o autenticación aún no se incluyen aquí.

Google OAuth solicita acceso sin conexión y nuevo consentimiento para obtener un
token de actualización. Vuelve a conectar una cuenta Google existente si carece
de ese token. Un handshake y una lista de herramientas públicos no permiten
acceder anónimamente a los datos: la auditoría comprueba también los metadatos
OAuth. Las entradas aparecen en instalaciones existentes tras actualizar y
reiniciar. Las cuentas se conectan expresamente; se conservan las direcciones y
credenciales de las conexiones existentes.

| Servidor | Endpoint oficial |
| --- | --- |
| Gmail | `https://gmailmcp.googleapis.com/mcp/v1` |
| Google Calendar | `https://calendarmcp.googleapis.com/mcp/v1` |
| Google Chat | `https://chatmcp.googleapis.com/mcp/v1` |
| Google Classroom | `https://classroommcp.googleapis.com/mcp/v1` |
| Google Docs | `https://docsmcp.googleapis.com/mcp/v1` |
| Google Drive | `https://drivemcp.googleapis.com/mcp/v1` |
| Google People API | `https://people.googleapis.com/mcp/v1` |
| Google Sheets | `https://sheetsmcp.googleapis.com/mcp/v1` |
| Google Slides | `https://slidesmcp.googleapis.com/mcp/v1` |
| Google Workspace Universal Search | `https://workspacemcp.googleapis.com/mcp/v1` |
| Google API keys | `https://apikeys.googleapis.com/mcp` |
| Google Agent Registry | `https://agentregistry.googleapis.com/mcp` |
| Google Agent Search | `https://discoveryengine.googleapis.com/mcp` |
| Google AlloyDB for PostgreSQL | `https://alloydb.googleapis.com/mcp` |
| Google Android Management API | `https://androidmanagement.googleapis.com/mcp` |
| Google Apigee API hub | `https://apihub.googleapis.com/mcp` |
| Google App Lifecycle Manager | `https://saasservicemgmt.googleapis.com/mcp` |
| Google App Topology | `https://apptopology.googleapis.com/mcp` |
| Google Audit Manager | `https://auditmanager.googleapis.com/mcp` |
| Google Backup and DR Service | `https://backupdr.googleapis.com/mcp` |
| Google BigQuery Data Transfer Service | `https://bigquerydatatransfer.googleapis.com/mcp` |
| Google BigQuery Migration Service | `https://bigquerymigration.googleapis.com/mcp` |
| Google Bigtable | `https://bigtableadmin.googleapis.com/mcp` |
| Google Capacity Planner | `https://capacityplanner.googleapis.com/mcp` |
| Google Cloud Asset Inventory | `https://cloudasset.googleapis.com/mcp` |
| Google Cloud CLI | `https://cloudcli.googleapis.com/mcp` |
| Google Cloud Location Finder | `https://cloudlocationfinder.googleapis.com/mcp` |
| Google Cloud Logging | `https://logging.googleapis.com/mcp` |
| Google Cloud Monitoring | `https://monitoring.googleapis.com/mcp` |
| Google Cloud NetApp Volumes | `https://netapp.googleapis.com/mcp` |
| Google Cloud Quotas | `https://cloudquotas.googleapis.com/mcp` |
| Google Cloud Run | `https://run.googleapis.com/mcp` |
| Google Cloud SQL | `https://sqladmin.googleapis.com/mcp` |
| Google Cloud Storage | `https://storage.googleapis.com/storage/mcp` |
| Google Cloud Support API | `https://cloudsupport.googleapis.com/mcp` |
| Google Cloud Trace | `https://cloudtrace.googleapis.com/mcp` |
| Google Compute Engine | `https://compute.googleapis.com/mcp` |
| Google Database Center | `https://databasecenter.googleapis.com/mcp` |
| Google Database Migration Service | `https://datamigration.googleapis.com/mcp` |
| Google Dataform | `https://dataform.googleapis.com/mcp` |
| Google Datastream | `https://datastream.googleapis.com/mcp` |
| Google Developer Connect | `https://developerconnect.googleapis.com/mcp` |
| Google Developer Knowledge API | `https://developerknowledge.googleapis.com/mcp` |
| Google Error Reporting | `https://clouderrorreporting.googleapis.com/mcp` |
| Google Filestore | `https://file.googleapis.com/mcp` |
| Google Firebase SQL Connect | `https://firebasedataconnect.googleapis.com/mcp` |
| Google Firestore | `https://firestore.googleapis.com/mcp` |
| Google GKE | `https://container.googleapis.com/mcp` |
| Google Gemini Cloud Assist | `https://geminicloudassist.googleapis.com/mcp` |
| Google Gemini Enterprise Agent Platform | `https://aiplatform.googleapis.com/mcp/generate` |
| Google Home Developer | `https://homedevelopers.googleapis.com/mcp` |
| Google Identity and Access Management | `https://iam.googleapis.com/mcp` |
| Google Knowledge Catalog | `https://dataplex.googleapis.com/mcp` |
| Google Managed Service for Apache Kafka | `https://managedkafka.googleapis.com/mcp` |
| Google Managed Service for Apache Spark | `https://dataproc.googleapis.com/mcp` |
| Google Maps Grounding Lite | `https://mapstools.googleapis.com/mcp` |
| Google Memorystore | `https://redis.googleapis.com/mcp` |
| Google Network Intelligence Center | `https://networkmanagement.googleapis.com/mcp` |
| Google Oracle Database@Google Cloud | `https://oracledatabase.googleapis.com/mcp` |
| Google Organization Policy Service | `https://orgpolicy.googleapis.com/mcp` |
| Google Pay and Wallet | `https://paydeveloper.googleapis.com/mcp` |
| Google Personalized Service Health | `https://servicehealth.googleapis.com/mcp` |
| Google Policy Assist | `https://policyassist.googleapis.com/mcp` |
| Google Policy Troubleshooter | `https://policytroubleshooter.googleapis.com/mcp` |
| Google Pub/Sub | `https://pubsub.googleapis.com/mcp` |
| Google Recommender | `https://recommender.googleapis.com/mcp` |
| Google Resource Manager | `https://cloudresourcemanager.googleapis.com/mcp` |
| Google Secure Source Manager | `https://securesourcemanager.us-central1.rep.googleapis.com/mcp/code_review` |
| Google Security Command Center Management | `https://securitycentermanagement.googleapis.com/mcp/manage-services` |
| Google Service Metadata API | `https://cloud.googleapis.com/mcp` |
| Google Spanner | `https://spanner.googleapis.com/mcp` |
| Google Stitch | `https://stitch.googleapis.com/mcp` |
| Google Unified Maintenance | `https://maintenance.googleapis.com/mcp` |

Los servicios del catálogo usan marcas incluidas, con iconos propios de las aplicaciones Workspace. Las entradas del registro sin logo usan un pictograma de servicio o categoría, como un calendario para CalendarMCP. Las conexiones privadas sin clasificar conservan un monograma. Estos iconos no solicitan favicons a terceros.

**Google Workspace (self-hosted)** es
[`taylorwilsdon/google_workspace_mcp`](https://github.com/taylorwilsdon/google_workspace_mcp),
ejecutado con `--transport streamable-http` y `MCP_ENABLE_OAUTH21=true`, usando tu
propio cliente OAuth de Google. Busca y lee Gmail, redacta y envía correo en un
hilo, y trabaja con Calendar, Drive y Sheets. Escribe su dirección, terminada en
`/mcp`; cada conexión inicia sesión como una cuenta de Google. [Responde al correo
con un borrador aprobado](howto/answer-mail-with-approved-draft.md) muestra cómo
responde al correo desde un workflow.

Outlook también está disponible mediante servicios MCP de terceros. El registro
incluido contiene entradas de Mintive (formerly MintMCP) para correo y calendario:

| Entrada del registro | URL del servidor |
| --- | --- |
| `com.mintmcp/outlook-email` | `https://outlook-email.mintmcp.com/mcp` |
| `com.mintmcp/outlook-calendar` | `https://outlook-calendar.mintmcp.com/mcp` |

Busca la entrada en el catálogo MCP o añade su URL como servidor personalizado.
Sigue las [instrucciones del proveedor](https://mintive.com/servers), configura
la cuenta y la autorización, prueba la conexión y selecciona las herramientas
del agente. La disponibilidad, los permisos y los posibles cargos dependen del
proveedor. Una entrada del registro no equivale a una prueba completa de la
integración con AgenticOS. Revisa los modos de aprobación descritos abajo antes
de activar herramientas de escritura.

## AgenticOS como servidor MCP { #agenticos-as-an-mcp-server }

Todo lo anterior es la plataforma llamando a otros servidores. También es uno:
**`/mcp`** en el host de la API habla MCP sobre streamable HTTP, así que Claude
Code, Claude Desktop o cualquier cliente MCP puede operar la organización —
listar y crear agents, ejecutarlos, leer los runs y su coste, llenar y buscar
bases de conocimiento, invitar a miembros.

El servidor está construido sobre [FastMCP](https://gofastmcp.com): sirve el
protocolo y los endpoints de OAuth 2.1, y AgenticOS aporta las herramientas y cada
decisión detrás de un inicio de sesión.

El cliente inicia sesión por el navegador: se registra, abre la página de
consentimiento de la consola, donde eliges la organización y lo que puede hacer, y
recibe un token que dura una hora y se renueva solo. No se pega ninguna clave.

El registro no necesita credenciales, así que se limita por dirección como el
inicio de sesión, y un cliente con el que nadie completó el inicio de sesión se
olvida al cabo de un día.

En la consola, **Settings → MCP clients** muestra la URL de este servidor y el comando o la configuración exactos para Claude Code, Codex, Claude Desktop, Cursor y VS Code, para las dos formas de iniciar sesión.

```bash
claude mcp add --transport http agenticos https://<your-deployment>/mcp
```

O conéctate con una [clave de API de la organización](api.md#organization-api-keys),
para un cliente que no puede abrir un navegador:

```bash
claude mcp add --transport http agenticos https://<your-deployment>/mcp \
  --header "Authorization: Bearer $AGENTICOS_KEY"
```

La conexión actúa como el miembro que emitió la clave, dentro de los permisos de
la clave. Cada herramienta es una llamada a la [API pública](api.md) con esa
clave, así que se rechaza, se limita y se audita exactamente igual que la misma
petición por HTTP; un rechazo vuelve como error de la herramienta nombrando el
permiso que faltaba.

Aprobar rutinas y watches personales requiere el scope explícito `personal:consent`, seleccionado en **Custom** al emitir una clave o autorizar un cliente MCP. Se excluye de todos los preajustes, incluido **Full access**. La confirmación permite a la credencial aprobar rutinas y watches persistentes que usan tus conexiones y datos personales; los scopes habituales `agents:run` y `runs:view` no lo permiten. Las claves y autorizaciones MCP existentes no obtienen consentimiento personal automáticamente.

Las comprobaciones de conexión actualizan las herramientas descubiertas y el estado. Por eso `test_my_connection` exige una confirmación nueva en cada llamada.

| Herramienta | Necesita |
| --- | --- |
| `whoami` | — |
| `list_agents`, `get_agent`, `list_capabilities`, `get_capability`, `list_models`, `search_mcp_servers` | `agents:view` |
| `create_agent_draft` | `agents:create` |
| `update_agent_draft`, `test_agent_draft` | `agents:edit` |
| `list_sandbox_connections`, `list_sandbox_runtimes`, `get_sandbox_policy` | `connections:view` |
| `list_org_connections` | `mcp:manage` |
| `list_mcp_connection_tools`, `get_mcp_connection_tool` | `mcp:manage` (organización); conexiones personales propias (clave: `agents:run` y `personal:consent`, o tu propio chat privado) |
| `publish_agent` | `agents:publish` sobre ese agent |
| `discard_agent_draft` | `agents:edit`, sobre un borrador tuyo que nunca se publicó |
| `run_agent` | `agents:run` |
| `list_routines` | `agents:view` |
| `create_routine`, `run_routine_now` | `agents:run` sobre el agent; en la propia ejecución de un agent, `create_routine` puede omitir `agent_id` y entonces se refiere a ese agent |
| `update_routine`, `delete_routine` | quien creó la rutina, o `agents:edit` sobre su agent |
| `list_runs`, `get_run`, `read_run_transcript`, `read_run_tool_call`, `read_conversation`, `read_conversation_tool_call`, `list_conversations`, `get_spend` | `runs:view` |
| `report_run_outcome` | `runs:view`, `agents:run`; se ejecuta sin preguntar solo en una conversación con la persona para la que trabaja el agente, y en cualquier otro lugar, incluido un chat de proyecto o compartido, pregunta en cada llamada, porque una etiqueta se convierte en evidencia de evaluación |
| `create_conversation` | `agents:run` |
| `update_proactivity_settings` | `org:settings`, `budgets:manage` |
| `list_knowledge_bases`, `search_knowledge` | `collections:view` |
| `list_embedding_models` | — |
| `create_knowledge_base` | `collections:create` Para crear una base de conocimiento o un agente privados, pasa `visibility="private"` a `create_knowledge_base` o `create_agent_draft`. Por defecto, ambos recursos son visibles para la organización. |
| `import_project_files_into_knowledge_base` | Lectura del proyecto y edición de la base. Hasta 25 rutas por llamada para copiar originales. Revisa `get_knowledge_ingestion` y el estado de cada documento para detectar fallos. |
| `inspect_project_csv`, `import_project_csv_batch` | Usa `inspect_project_csv` en un chat privado y la herramienta de Projects `inspect_current_project_csv` en un chat del proyecto. Comprueba cabecera y huella, asigna columnas y crea hasta 200 registros por llamada con permiso de edición de la tabla. El modelo recibe recuentos y números de registros rechazados. Continúa hasta que `next_offset` sea null. La inspección detecta el punto y coma como separador. Para usar una columna obligatoria también como clave del registro, asigna su ID y pasa el mismo ID en `external_id_from`. |
| `add_document` | `collections:edit` |
| `list_skills` | `skills:view` |
| `create_skill` | `skills:create` |
| `get_skill`, `list_skill_versions`, `get_skill_version` | `skills:view`; los agents que quien llama no puede ver solo se cuentan |
| `update_skill`, `add_skill_resource` | `skills:edit` |
| `list_skill_improvements`, `get_skill_improvement` | `skills:view` y `runs:view` |
| `estimate_skill_improvement`, `start_skill_improvement`, `estimate_next_skill_improvement_step`, `run_next_skill_improvement_step`, `retry_skill_improvement_step`, `accept_skill_improvement`, `end_skill_improvement` | acceso de edición al skill y `runs:view`; fijar los agents que empeoraron también `agents:publish` en cada uno |
| `change_skill_version` | acceso de edición al agent; publicar en vivo también `agents:publish` |
| `list_skills_behind_main` | `skills:view` |
| `estimate_skill_update_check`, `start_skill_update_check`, `estimate_skill_catch_up`, `start_skill_catch_up` | acceso de edición al skill y `runs:view`; una comprobación de actualización también acceso al agent |
| `return_skill_fork_to_main` | acceso de edición a cada agent; publicar en vivo también `agents:publish` |
| `list_context_files`, `get_context_file` | `context:view` |
| `create_context_file` | `context:create` |
| `update_context_file` | `context:edit` |
| `list_projects` | `projects:view` |
| `get_project` | acceso al proyecto |
| `create_project` | `projects:create` |
| `list_members` | `members:view` |
| `invite_member` | `members:manage` y `roles:manage` |
| `list_pending_approvals` | — (las llamadas propias a la plataforma); la cola de la organización con `approvals:decide`. No se ofrece en un chat de grupo, un chat de proyecto, un chat compartido ni un hilo de registro. |
| `propose_plan` | — (muestra un plan y no cambia nada; siempre pregunta y su aprobación cubre las llamadas listadas en el plan, ver [gobernanza](governance.md#plan-approval)) |
| `decide_approval` | `approvals:decide`, en una conexión iniciada como una persona; nunca en la ejecución propia de un agent |
| `create_virtual_table_view`, `update_virtual_table_view`, `delete_virtual_table_view` | `tables:edit` sobre la tabla; la vista de otro miembro, además `tables:edit` para todas las tablas |
| `set_default_virtual_table_view`, `archive_virtual_table`, `restore_virtual_table`, `import_virtual_table_records` | `tables:edit` sobre la tabla |
| `estimate_column_fill`, `get_column_fill`, `list_cells_to_review` | `tables:view` sobre la tabla; una estimación necesita permiso de edición sobre la tabla de la columna. `get_column_fill` indica quién inició el relleno, cuánto costó y por qué se detuvo, así que no se ofrece en un chat de grupo, un chat de proyecto, un chat compartido ni un hilo de registro. |
| `start_column_fill` | permiso de edición sobre la tabla y `agents:run` sobre el agente de la columna; siempre pregunta, y ningún plan aprobado lo cubre, porque cada celda es una ejecución de pago del agente |
| `stop_column_fill`, `keep_filled_cell` | permiso de edición sobre la tabla |
| `list_record_revisions` | `tables:view` sobre la tabla. Indica quién cambió un registro y a qué, así que no se ofrece en un chat de grupo, un chat de proyecto, un chat compartido ni un hilo de registro. |
| `restore_record_revision` | permiso de edición sobre la tabla y la revisión leída; siempre pregunta |
| `preview_column_type_change` | permiso de edición sobre las columnas de la tabla; no cambia nada, y su `losses` vuelve con `update_virtual_table_schema` para vaciar lo que no se convierte |
| `import_project_file_into_table`, `get_table_import`, `stop_table_import` | acceso al archivo del proyecto y `tables:edit` sobre la tabla; la importación siempre pregunta y se ejecuta en segundo plano. `get_table_import` cita las filas que el archivo rechazó, así que no se ofrece en un chat de grupo, un chat de proyecto, un chat compartido ni un hilo de registro. |
| `get_sprint`, `read_calendar_view`, `read_timeline_view` | `tables:view` sobre la tabla; cada capa y enlace se lee con el acceso propio de quien llama. Las capas de un calendario contienen las tareas y ejecuciones de agentes propias de quien llama, así que `read_calendar_view` no se ofrece en un chat de grupo, un chat de proyecto, un chat compartido ni un hilo de registro. |
| `complete_sprint` | permiso de edición sobre la tabla; siempre pregunta, y cada registro se mueve contra la revisión leída |
| `list_record_comments`, `comment_on_record` | `tables:view` sobre la tabla; las menciones de un comentario solo notifican a quien puede abrirla. `list_record_comments` no se ofrece en un chat de grupo, un chat de proyecto, un chat compartido ni un hilo de registro. |
| `delete_task` | acceso de edición al tablero de la tarea |
| `repeat_task` | acceso a la tarea y `agents:run` sobre el agente cuya rutina crea cada copia; siempre pregunta. La rutina nombra la tarea solo por su id y llama a `copy_task`, así que el texto de la tarea nunca se convierte en su prompt. Cada ocurrencia crea una copia, también cada hora, y una ocurrencia reintentada encuentra la copia que hizo |
| `copy_task` | acceso de edición al tablero de la tarea; el servidor copia la tarea y devuelve solo el id de la copia; pregunta cuando la copia entrega trabajo a un agente |
| `list_project_files`, `read_project_file` | acceso al proyecto. No se ofrecen en un chat de grupo, un chat de proyecto, un chat compartido ni un hilo de registro. |
| `list_project_resources` | acceso al proyecto. No se ofrece en un chat de grupo, un chat de proyecto, un chat compartido ni un hilo de registro, porque no todos los lectores ven los mismos recursos vinculados. |
| `update_project`, `write_project_file`, `link_project_resources`, `unlink_project_resource` | acceso de edición al proyecto |
| `get_sharing`, `share_resource`, `unshare_resource`, `set_resource_visibility` | el derecho a compartir el recurso; nunca un secreto, una conexión MCP ni una fuente de eventos. `get_sharing` nombra quién tiene acceso, así que no se ofrece en un chat de grupo, un chat de proyecto, un chat compartido ni un hilo de registro. |
| `list_apps`, `get_app`, `list_app_versions` | acceso a la app. `list_apps` y `get_app` responden con el enlace público de una app y `list_app_versions` con sus ejecuciones y consentimientos, así que ninguna se ofrece en un chat de grupo, un chat de proyecto, un chat compartido ni un hilo de registro. |
| `archive_app`, `restore_app` | acceso de edición a la app. La respuesta omite el enlace público. |
| `archive_agent`, `restore_agent`, `set_agent_budget` | `agents:edit` sobre el agent |
| `archive_workflow`, `restore_workflow` | `workflows:edit` sobre el workflow |
| `remove_knowledge_document`, `remove_knowledge_source` | acceso de edición a la base de conocimiento |
| `list_groups` | `members:view` |
| `create_group` | `members:manage` |
| `add_group_member`, `remove_group_member` | `members:manage`, o dirigir ese grupo |
| `change_member_role` | `roles:manage`; nunca a propietario |
| `start_mcp_connection` | `agents:view`; el inicio de sesión ocurre en la propia sesión de consola de la persona |
| `list_chat_apps` | `channels:manage`. No se ofrece en un chat de grupo, un chat de proyecto, un chat compartido ni un hilo de registro. |
| `list_my_chat_accounts`, `get_my_agenda` | — (lo propio de quien llama; no se ofrece en un chat de grupo, un chat de proyecto ni un chat compartido, ni a una ejecución iniciada con una clave de API o para el visitante de un chat publicado, donde no escucha ninguna persona) |
| `list_my_connections`, `test_my_connection`, `set_my_language`, `set_my_profile` | — (los de quien llama; una clave necesita `agents:run` para `test_my_connection`) |
| `list_improvements`, `get_improvement` | `runs:view` y acceso de lectura al agente |
| `estimate_improvement`, `start_improvement`, `use_attempt`, `accept_improvement`, `estimate_next_improvement_step`, `run_next_improvement_step`, `estimate_improve_again`, `improve_again`, `end_improvement` | acceso de edición al agente y `runs:view`; iniciar también `datasets:run`, publicar `agents:publish` |
| `list_datasets` | `datasets:view` |
| `get_eval_run` | `runs:view` |
| `estimate_knowledge_draft`, `draft_knowledge_topic` | `runs:view` y acceso de edición a la base de conocimiento del tema |
| `list_watches`, `delete_watch` | vigilancias propias de quien llama |
| `create_watch`, `update_watch`, `archive_watch` | la propia persona: con sesión iniciada, con una clave o token MCP que emitió, o en su chat privado; `agents:run` al elegir agente |
| `list_housekeeping_suggestions` | — (solo lista aquello sobre lo que quien llama puede actuar; los importes requieren `runs:view` o `budgets:manage`) |
| `archive_agent` | `agents:edit` sobre ese agent |
| `archive_routine` | quien creó la rutina, o `agents:edit` sobre su agent |
| `archive_knowledge_base`, `update_knowledge_source` | acceso de escritura a esa base de conocimiento |
| `archive_skill` | `skills:edit` sobre esa skill |
| `archive_skill_fork` | `skills:edit` sobre la skill del fork |
| `deactivate_channel_bot` | `channels:manage` |
| `archive_workflow` | `workflows:edit` sobre ese workflow |
| `archive_mcp_connection` | `mcp:manage` (organización); conexiones personales propias (clave: `agents:run` y `personal:consent`, o tu propio chat privado) |
| `keep_resource` | el acceso que muestra la sugerencia del recurso |

La herramienta de la plataforma `read_conversation` omite los turnos rechazados
por guardrails y los fragmentos citados de respuestas. `list_conversations` omite
conversaciones con turnos rechazados para que un título generado no repita su
texto a un modelo. La consola conserva la transcripción completa para la persona
autorizada.

Las herramientas de Improve y de evals llaman a rutas que aún no forman parte
de la API pública: responden al Architect de la aplicación y a un cliente MCP
conectado con OAuth, y rechazan una clave de API de la organización como lo hace
una ruta de la consola. Son las propias acciones del
[asistente Improve](authoring.md#the-improve-wizard), así que se aplican sus
comprobaciones, y el Architect usa las que cambian algo solo cuando se lo piden. Un cliente
MCP también puede iniciar, aceptar, publicar y terminar sesiones; allí, la propia
solicitud de aprobación del cliente ocupa el lugar de la tarjeta del Architect.

Las herramientas de limpieza trabajan sobre las sugerencias de
[Limpieza](governance.md#housekeeping). `list_housekeeping_suggestions` las
lee; las herramientas de archivado, `deactivate_channel_bot`,
`update_knowledge_source` y `keep_resource`
piden aprobación en cada llamada, también con consentimiento permanente, igual
que `update_routine`, `update_watch` y `update_eval_suite`, que pausan una
rutina, una vigilancia o una suite de evaluación. Ninguna herramienta de
limpieza borra: una sugerencia de borrar se hace en la consola. Como las
herramientas de Improve, las rutas de sugerencias, Conservar, desactivación de
bots de canal y archivado de servidores MCP responden al Architect de la aplicación y a un cliente MCP
conectado con OAuth, no a una clave de API de la organización.

La búsqueda con `list_projects` devuelve solo identificadores y nombres.
`get_project` lee las instrucciones y la configuración de un proyecto elegido.
Es una operación de solo lectura y se ejecuta sin aprobación con `writes`,
respetando los permisos existentes de quien llama sobre el proyecto.

Aquí se puede construir un agent de principio a fin: esbozarlo, editarlo, probarlo
como borrador sin publicar con `test_agent_draft` - un run de prueba, con
presupuesto y registrado, rechazado con el motivo cuando el borrador no se
publicaría - y publicarlo con `publish_agent`, que hace las mismas comprobaciones
que el botón **Publish** de la consola. El `cron_expression` de una rutina se
evalúa en UTC. `set_my_language` cambia el idioma de la consola de quien llama
(`en`, `pl` o `de`) en cada dispositivo en el que inicia sesión, y
`set_my_profile` guarda su rol y en qué trabaja, lo que desde entonces se le dice
a cada agent.

`create_skill` guarda como [skill](skills.md) un procedimiento que funcionó,
para «haz un skill de esto».

A propósito no hay: tocar credenciales ni borrar un agent, una tabla o un proyecto.
Se puede borrar un borrador de agent que quien llama creó y nunca publicó - deshacer
un borrador creado por error -, una rutina, una vista guardada, una tarea y un
documento o una fuente de una base de conocimiento; los agents, workflows, tablas y
apps se archivan y se restauran. Las aplicaciones conectadas
aparecen en **Settings → MCP clients**, donde desconectar una termina su acceso y
el de cada token que tiene. Las llamadas que cambian
algo esperan aprobación, como explica [la sección de arriba](#which-calls-wait-for-a-person).

Las herramientas de borradores aceptan vínculos de capacidades configurados e IDs.
Por ejemplo, `capabilities: [{id: sandbox, config: {backend: service,
include_execute: true}}]` da al agent programador una shell en el host de sandbox
predeterminado de la organización. `list_capabilities` devuelve cada `config_schema`;
`list_sandbox_connections`, `list_sandbox_runtimes` y `get_sandbox_policy`
muestran hosts disponibles, alias de entornos y límites antes de configurarlos.
Un sandbox de solo archivos (`state`) no ejecuta comandos.

`update_agent_draft.add_capabilities` añade o actualiza vínculos: los campos
omitidos conservan sus valores, pero un `config` explícito reemplaza toda la
configuración. Lee primero el borrador para conservar los ajustes necesarios.
Ambas herramientas aceptan `mcp_servers`: IDs de conexiones de organización de
`list_org_connections` o claves de catálogo personales de `search_mcp_servers`.
Un ID de conexión personal nunca pertenece a una especificación compartida.
La lista MCP se reemplaza por completo; `[]` desconecta todo. La creación también
acepta `skill_ids` y `collection_ids`. Pruebas y publicación mantienen las mismas
reglas de validación y aprobación.

### Dárselo a un agent { #giving-it-to-an-agent }

El mismo servidor es también un enlace MCP que cualquier agent puede tener, así que
un agent responde a «qué falló ayer» o «qué agents usan esta base de conocimiento»
con los propios registros de la plataforma. En el Builder es la primera tarjeta de
**Servidores MCP**, con el nombre de este despliegue; activarla lo enlaza como
`mcp_servers: [{account: platform, approval: writes}]`.

- **Actúa como la persona para la que corre el agent.** Un run crea una credencial
  de corta duración con los permisos de esa persona, así que el agent de un Viewer
  lee lo que el Viewer puede leer y no crea nada. No se concede nada nuevo, y donde
  nadie está detrás del run - un widget público, una programación que no actúa por
  nadie - el enlace no está.
- **Los cambios usan valores de confianza de la plataforma.** Los borradores y
  registros normales no requieren confirmación; las acciones de consecuencias
  importantes y el posible nuevo trabajo del agent preguntan. `set_my_language`
  y `set_my_preferences` no requieren aprobación. El autor puede exigirla para
  operaciones libres por defecto. Consulta [las reglas](#which-calls-wait-for-a-person).

- **Las herramientas se pueden acotar** en los ajustes de la tarjeta, que las
  agrupan según sobre qué trabajan - tablas, tareas, workflows, agents, bases de
  conocimiento, skills, proyectos, automatizaciones, apps, runs, conexiones y la
  cuenta - y marcan cada herramienta que cambia algo con un icono que lo dice al
  pasar el cursor.
- **Cada herramienta se ejecuta libremente o pregunta antes.** El control de un
  grupo fija todas sus herramientas, y el escudo junto a una herramienta fija solo
  esa. La spec guarda el ajuste propio de una herramienta en el `tool_approval`
  del vínculo, con el nombre de la herramienta; publicar rechaza un nombre que la
  plataforma no ofrece. Dejar que un cambio se ejecute sin preguntar es una
  decisión sobre esa herramienta sola: el valor por defecto del vínculo sigue
  siendo `writes`, o `all` en cuanto todas las lecturas preguntan, de modo que
  una lectura que la plataforma añada después también pregunta.
- **Algunas herramientas siempre preguntan.** `invite_member` y
  `update_proactivity_settings` cambian quién tiene autoridad en la organización,
  y se ejecutan con la autoridad de la persona para la que trabaja el agent, no
  de su autor - así que un agent publicado por un Builder no puede invitar a un
  Admin sin preguntar en el run de un Owner. Su escudo no se puede desactivar, y
  publicar rechaza `never` en cualquiera de las dos. **Aprobar todo** permite autorizarlas en el chat web. Una decisión recordada no basta.
- **Algunas de ellas pueden ejecutarse libremente en una conversación.** Una
  herramienta que la persona ve y puede deshacer - sus propias rutinas y watches,
  pruebas, archivos de proyecto, importaciones, sincronizaciones, un cambio en un
  skill o un archivo Context, ejecutar un agent o un workflow - se puede configurar
  para ejecutarse libremente, y publicar acepta `never` en ella. Entonces se
  ejecuta sin preguntar solo en una conversación con la persona para la que
  trabaja el agent: su propio chat o un mensaje directo. Una rutina, un
  disparador, un paso de workflow, un chat de grupo, un chat de proyecto, un chat
  compartido para editar, una clave de API y un delegado siguen preguntando cada
  vez. Borrar una rutina se ejecuta sin preguntar
  solo para una rutina propia de la persona; la de otro pregunta. Publicar,
  compartir, la visibilidad, los roles, la organización, las evaluaciones y la
  mejora nunca están entre ellas.

La plantilla **AgenticOS** lo enlaza así, con esas herramientas configuradas para
ejecutarse libremente, igual que cada agent creado desde cero,
de modo que un agent consulta la plataforma desde el principio - y configura una
rutina o cambia el idioma de la consola cuando se lo piden.

En la propia ejecución de un agent, `whoami` devuelve además `run_agent_id`, el agent
al que pertenece la ejecución, y `create_routine` sin `agent_id` programa ese agent.
Una clave de API o un cliente MCP no tienen tal agent y lo indican explícitamente.
Un delegado que lo omite programa el agent para el que se emitió su credencial, el
que inició la ejecución.

### Escritorio, móvil y entornos locales { #desktop-mobile-and-local-environments }

El servidor MCP explica las mismas distinciones que los agentes: Desktop puede usar una carpeta, navegador, modelo o servicio HTTP MCP local autorizado para la conversación. Mobile no ofrece ejecución de escritorio. La autorización nativa sigue siendo necesaria; MCP no elige carpetas ni concede acceso en nombre de la persona.

`create_project` acepta `backend` (`auto`, `state`, `service`) y opcionalmente `sandbox_connection_id` para el espacio compartido del servidor. El backend devuelto no describe una elección personal de Computer. Las carpetas locales siguen separadas de las copias compartidas; las respuestas de chats compartidos pueden revelar contenido local. La guía de Architect incluye páginas Desktop, Mobile y Sandbox; cada ejecución recibe información de los recursos locales seleccionados tras validarlos.

## Lo que MCP no te da { #what-mcp-does-not-get-you }

- **Una garantía de cobertura.** Las entradas del catálogo son metadatos. Las
  herramientas son del proveedor, y pueden cambiar bajo tus pies de un turno al
  siguiente.
- **Aprobaciones que saben qué hace una herramienta.** La política `writes` confía
  en que el servidor marque sus herramientas de solo lectura; una herramienta así
  marcada que cambia algo se ejecuta sin preguntar. Usa `all` para un servidor que
  no controlas y acota `allowed_tools`. Consulta [qué llamadas esperan](#which-calls-wait-for-a-person).
- **Atribución de coste.** Lo que un servidor hace de su lado no está en el
  [budget](governance.md#budgets) de esta plataforma. Solo lo están los tokens del
  modelo.

## Resumen { #recap }

- Un servidor MCP es **una URL que alguien pegó**, y sus herramientas aparecen sin
  un despliegue de código.
- Las conexiones **personales** llegan al asistente de un miembro; solo las
  conexiones de **organización** puede nombrarlas un spec publicado.
- Cada dirección de un flujo OAuth se **comprueba y se fija**, incluidas las que
  eligió el servidor remoto.
- Un token nunca sigue a una URL que se movió, una conexión deshabilitada no
  reparte ninguno, y borrar una da de baja lo que registró.
- Un servidor inalcanzable se **salta**, no lanza un error — el turno responde sin
  esas herramientas.

Cada comprobación programada incluye como máximo 64 servidores activos de la organización, empezando por los comprobados hace más tiempo, y ejecuta hasta ocho sondeos simultáneos. Las credenciales inutilizables también actualizan la fecha de comprobación sin declarar una caída. Las instalaciones más grandes cubren así todos los servidores en ciclos sucesivos.

La renovación OAuth tiene una transacción breve e independiente: bloquea y comprueba de nuevo la cuenta, rota la credencial y confirma su almacenamiento antes de devolver el token. La cancelación espera a que termine; un rollback posterior de la ejecución no la deshace. Si falla la persistencia después de la rotación del proveedor, la solicitud falla explícitamente y puede ser necesario autorizar la cuenta otra vez. El sondeo de buzones utiliza un bloqueo asesor separado por cuenta; el cursor y los trabajos encolados se confirman juntos, y una respuesta incorrecta revierte solo el trabajo de ese buzón.

La cola de comprobaciones de estado utiliza su propia fecha indexada. La renovación OAuth y el sondeo de buzones no retrasan la siguiente comprobación del servidor. Tras la migración, los servidores existentes entran en la cola como no comprobados.

## Crear workflows y tablas { #workflow-and-table-tools }

El servidor MCP de la plataforma también ofrece herramientas para workflows y Virtual Tables. Empieza con `list_workflow_definitions`, `get_workflow_definition`, `list_workflow_nodes` y `get_workflow_node`. Crea y guarda grafos privados con `create_workflow_draft` y `update_workflow_draft`, respetando `expected_revision`. `test_workflow_draft` acepta un `entry_node_id` opcional; revisa `get_workflow_execution` y `get_workflow_execution_steps` antes de afirmar que ha funcionado. Las pruebas pueden llamar a API reales y escribir datos. `publish_workflow` activa las entradas configuradas, exige los permisos de publicación existentes y oculta al modelo los secretos de firma de un solo uso. La publicación desatendida sigue requiriendo una sesión humana; una clave API no puede retener la autoridad de una persona.

Usa `get_workflow_input_schema` antes de `run_workflow` para inspeccionar el
contrato de entrada publicado sin ejecutarlo. Acepta `workflow_id` y un `version_id`
opcional y devuelve los mismos contratos `input_schema` por entrada que el
[endpoint de descubrimiento HTTP](api.md#running-a-workflow). Selecciona el
`entry_node_id` deseado y envía `fields` compatibles. Los contratos JSON Schema
Draft 2020-12, los campos simples existentes y las entradas sin tipado comparten
este formato de descubrimiento; la admisión valida contra el contrato de la
versión admitida para el run.

La herramienta MCP devuelve solo entradas Manual/API que su `run_workflow`
puede iniciar. Los contratos Form y Called by a workflow siguen disponibles
por HTTP para sus propias vías de admisión.

`get_workflow_input_schema` rechaza respuestas de más de 32 KiB de JSON
codificado, incluidas todas las entradas devueltas. Nunca devuelve un contrato
parcial. Consulta contratos mayores por HTTP fuera del contexto del modelo.

Para registros operativos usa `list_virtual_tables`, `get_virtual_table`, `create_virtual_table`, `update_virtual_table_schema`, `query_virtual_table`, `add_virtual_table_record` y `update_virtual_table_record`. Las modificaciones de esquemas y registros conservan la comprobación de revisiones. Todas las herramientas utilizan la organización, permisos y concesiones del solicitante; los cambios normales de borradores y registros siguen los valores de confianza; los cambios de esquema, ejecución y publicación siempre preguntan. Los skills de Architect workflow-builder y virtual-tables explican la selección de triggers, cómo envolver una API HTTP documentada cuando falta la integración en la galería MCP y cómo ofrecer un workflow publicado e invocable como herramienta de un agente. Las credenciales se configuran en la bóveda, nunca en grafos o respuestas al modelo.

Workflows y Tables usan el servidor AgenticOS MCP como interfaz común de herramientas. Permite al agente solo las herramientas necesarias.

`run_workflow` inicia un workflow publicado y devuelve la ejecución admitida; consulta el resultado con `get_workflow_execution` o déjalo: por defecto quien llama recibe una notificación cuando termina. Las tablas ofrecen `get_virtual_table_record`, `virtual_table_record_exists`, `upsert_virtual_table_record`, `delete_virtual_table_record` y `list_virtual_table_views`. Actualizaciones y eliminaciones usan la revisión leída, y los registros normales se escriben libremente por defecto; eliminar siempre pregunta y el trabajo del agent conserva su requisito condicional.

Las vistas guardadas usan la misma API pública autenticada y los controles de acceso a tablas. Los bindings de Workflows existentes siguen siendo editables. Se elimina la capacidad Tables: los permisos de aplicaciones pasan a `table_bindings`, y operar con tablas requiere una conexión MCP explícita de la plataforma.

Los rechazos esperados de la API devuelven un objeto `error` explícito con estado HTTP, código, mensaje y detalles seguros de los campos. Es una operación rechazada, nunca una escritura exitosa. El objeto queda visible en el historial; los errores inesperados del servidor siguen enmascarados. `prepare_workflow_draft` agrupa tabla y grafo en una transacción; `check_workflow_draft` los comprueba sin acciones. Actualizar un Architect sin modificaciones también instala y vincula los skills workflow-builder y virtual-tables, conserva los vínculos existentes y no sobrescribe cambios pendientes del borrador.

Para un Architect existente con cambios propios, ejecuta `uv run agenticos cmd refresh-assistant --org <organization-id> --workflow-support`.

## Crear Context y skills { #context-and-skill-authoring }

Lee `get_skill` antes de `update_skill`; los campos omitidos conservan sus valores.
`add_skill_resource` guarda una plantilla o referencia de texto, sin ejecutar scripts.
Descubre Context con `list_context_files`, inspecciona cuerpo y modo con
`get_context_file` y guarda mediante `create_context_file` o `update_context_file`.
Usa `inject` para contexto permanente y `link` para lectura bajo demanda. Las dos
herramientas de borrador aceptan `context_ids`; la lista sustituye todos los
vínculos Context. Editar un archivo vinculado afecta al próximo uso; cambiar
el vínculo del borrador requiere publicación. Se mantienen permisos y
aprobaciones de escritura.

`update_skill`, `add_skill_resource` y
`update_context_file` cambian lo que leen los agents en uso en su siguiente run,
así que cada llamada exige tu aprobación salvo que elijas **Aprobar todo**. Crear un skill o un archivo Context nuevo se ejecuta por defecto.

### Autoridad de origen de las cuentas conectadas { #connected-account-source-authority }

Una cuenta de Google conectada mediante el cliente OAuth de una organización solo funciona allí. El uso personal requiere pertenencia vigente. Rotar o eliminar el cliente invalida la autorización copiada hasta volver a conectar la cuenta. Las conexiones, reconexiones y desconexiones de cuentas de organización quedan auditadas. Las exportaciones personales incluyen metadatos, nunca tokens ni secretos del cliente.

La migración `0293_connected_account_sources.py` exige renovar el consentimiento de cuentas personales antiguas sin origen verificable. Revertirla elimina autorizaciones personales porque las versiones anteriores no pueden imponer la organización de origen; conserva las conexiones MCP normales.

Las pausas de aprobación de Mirage fijan identidades de cuentas y generaciones de secretos. Cambiarlas durante la espera requiere una ejecución nueva con aprobación. Las revisiones de acceso de rutinas fijan las mismas generaciones, y las escrituras y comandos del terminal cuentan como cambios para una rutina: preguntan salvo que su revisión les permita ejecutarse libremente, incluso con las aprobaciones de escritura del montaje desactivadas.

Eliminar a un miembro revoca permanentemente sus autorizaciones personales emitidas mediante esta organización; volver a invitarlo requiere un nuevo consentimiento.


Las conexiones incorporadas de Google, Microsoft, Slack e IMAP también funcionan aquí. [Integraciones incorporadas](integrations.md) explica configuración, selección de cuenta, capabilities, operaciones workflow, sincronización de conocimiento y cursores persistentes.

## Descubrimiento acotado e inspección de ejecuciones { #bounded-discovery }

El MCP de la plataforma devuelve primero resúmenes, no todos los contratos. `list_org_connections` y `list_my_connections` aceptan `q`, `limit` (1–50, 20 por defecto) y `skip`; siga `next_skip` hasta null. Omiten esquemas guardados de herramientas y listas de agentes. `tool_count: null` indica que no hay catálogo guardado; cero indica un catálogo guardado vacío. `allowed_tool_count: null` significa que no hay lista de herramientas permitidas. `list_my_connections(include_tools=true)` sigue disponible para respuestas pequeñas, pero rechaza cargas superiores a 64 KiB.

`list_mcp_connection_tools(connection_id, account, q, limit, skip)` busca herramientas de una conexión accesible. Devuelve nombres, extractos acotados de descripciones, estado de la lista permitida y el `read_only_hint` declarado por el servidor. Null significa que no hay declaración, no demuestra una escritura. `get_mcp_connection_tool` lee un contrato guardado completo con su esquema de entrada. Un esquema null no se conservó; no significa que no existan argumentos. Ambas llamadas leen el último catálogo guardado sin ejecutar herramientas ni probar el servidor; revise `last_checked_at` y `tools_cached`. La lectura de la organización requiere `mcp:manage`; la personal se limita a las conexiones propias.

`list_capabilities(q, limit, skip)` devuelve resúmenes; consulte `get_capability(capability_id)` antes de configurar para obtener esquema, valores predeterminados y contratos. `list_skills` devuelve 20 elementos por defecto, pasa `q` a la API y omite extractos del contenido. `get_skill` lee el contenido; `include_usage=true` añade los agentes que usan la habilidad. Estas respuestas tienen un presupuesto de 64 KiB y rechazan explícitamente el exceso, indicando que hay que acotar la solicitud. No recortan campos obligatorios del esquema de forma silenciosa. Los clientes MCP existentes deben usar las herramientas de detalle para leer configuraciones y seguir la paginación. Las respuestas REST de la consola no cambian.

`list_runs` permite filtrar por estado, canal, versión congelada y fechas con zona horaria. Los errores históricos no prueban un fallo de la versión actual. `read_conversation` sigue limitado a chats propios. `read_run_transcript` lee ejecuciones autorizadas, incluidas las de colegas o canales, según la política existente de `runs:view`. Omite los turnos rechazados por guardrails antes de paginar y excluye citas de respuestas.

Los índices corresponden a esa transcripción filtrada. Devuelve ventanas acotadas de texto y metadatos de herramientas, sin todos los argumentos y resultados. Siga `next_skip`, `next_offset` y `next_tool_skip`; use `limit=1` para continuar un mensaje largo. `read_run_tool_call` lee una ventana de `args` o `result` de una llamada, verifica que el identificador del mensaje coincide con la página y no ejecuta nada. Un resultado no disponible es null. No concede acceso adicional a conversaciones privadas.

La búsqueda por nombre para Improve revisa todas las páginas antes de elegir una coincidencia o indicar ambigüedad; los primeros 100 agentes no se consideran el catálogo completo.

`read_conversation` usa las mismas ventanas acotadas de mensajes y metadatos que la inspección de ejecuciones, con 10 mensajes por defecto. `read_conversation_tool_call` lee una carga registrada concreta, también de mensajes antiguos sin identificador de ejecución, mediante la API de conversaciones propias sin ampliar permisos. Los clientes MCP deben seguir las continuaciones de las ventanas en vez de esperar todos los resultados de herramientas dentro de la transcripción.

## Plugin del cliente de IA y ciclo de gestión { #ai-client-plugin-and-lifecycle-tools }

La [guía del cliente de IA](howto/operate-with-ai.md) explica cómo instalar el
plugin, configurar dependencias, publicar agentes con evals y entornos e instalar
paquetes revisados. El contrato 1 distingue funciones del servidor y scopes.
Las referencias del vault muestran IDs y metadatos, sin valores ni fragmentos;
los secretos se introducen en la consola. Las nuevas operaciones del asistente requieren OAuth.

## Resultados acotados y preferencias personales { #bounded-results-and-personal-preferences }

El contrato MCP 2 reduce el contexto: buscar primero, usar páginas de 10 elementos
por defecto y seguir `next_skip`. Las listas devuelven metadatos; herramientas de
detalle leen un caso de dataset, contenido Context, archivo de skill, modelo,
proveedor, entorno, nodo de workflow o paso ejecutado. `get_authoring_schema`
expone contratos amplios bajo demanda; la API sigue validando entradas completas.
Antes de sustituir un grafo, leerlo completo y conservar sus bindings.

Los resultados correctos se limitan a 16 KiB. Las lecturas grandes emiten una
`continuation` de cinco minutos para `read_platform_details`, vinculada a la
credencial y a la lectura ya autorizada con sus argumentos originales. Cada parte
vuelve a comprobar el acceso en la API. Inspeccionar punteros JSON, leer ventanas
de contenido y pasar `value_hash` como `expected_hash`. Unir los fragmentos JSON
antes de analizarlos. Los cambios o la caducidad exigen una nueva lectura
autorizada. Las escrituras grandes devuelven identidad y estado: leer el recurso
con su permiso de lectura en vez de repetir la escritura. El recibo no demuestra
que un trabajo en segundo plano haya terminado.

`prepare_solution` conserva una revisión durante 24 horas para esa persona y
organización. `install_solution` acepta `plan_id`, clave de instalación y hash
revisado. Los recibos permanentes sobreviven a la caducidad de la revisión.

`get_my_console_experience` lee la presentación del inicio del chat y los
recordatorios de configuración de la membresía activa: disponibilidad, valores
predeterminados de la organización, preferencias personales y valores efectivos.
`set_my_console_experience(update)` cambia solo esas preferencias personales.
Las opciones del chat son `inbox`, `starters`, `greeting` y `feature_hints`;
los recordatorios usan `enabled` y `snooze_days` (1, 3 o 7).

Los campos omitidos no cambian. Un `null` anidado restaura la herencia de esa opción;
`preferences: null` o `reminders: null` restablece todo el grupo. Como otras
preferencias reversibles de interfaz, el cambio no necesita aprobación. No modifica
límites de instalación, valores de organización, iniciativa del agent, permisos
ni aprobaciones; tampoco cambia tema, estilo o idioma de la cuenta. Ambas
herramientas exigen una membresía personal activa y no admiten selectores de
usuario u organización.

`get_my_preferences` lee tema, estilo e idioma de quien llama.
`set_my_preferences` cambia solo los campos enviados: tema `light`, `dark`,
`system`; estilo `standard`, `glass`, `graphite`, `midnight`, `paper`; idioma del
enum de la herramienta. En el chat se aplica de inmediato; otras consolas visibles
sincronizan las preferencias aproximadamente cada diez segundos. Ajustes escribe las
mismas preferencias de cuenta. La migración `0344_user_appearance.py` añade columnas
opcionales; las cuentas existentes conservan los valores del dispositivo hasta
guardar una elección.

Una elección explícita se guarda aunque la pantalla ya use ese valor; vuelve a seleccionarlo para reintentar un guardado fallido.

Las respuestas grandes de ejecuciones conservan `parked`, con los identificadores
de aprobaciones pendientes. Si las llamadas no caben, la respuesta conserva hasta
diez identificadores, `parked_total` y una `approval_review_url` a la consola.
`approval_details_omitted` indica argumentos incompletos: inspecciona allí las
llamadas completas antes de decidir; nunca apruebes desde la respuesta abreviada.

## Administración mediante MCP {#administration-through-mcp}

Busca tareas o campos con `list_administration_actions` y consulta el contrato de
ruta y datos con `get_administration_schema`. El catálogo incluye configuración de
la instalación, actualizaciones, diagnóstico y estado de push, además de ajustes
de organización, retención, AI Architect, agentes del sistema, miembros, grupos e
invitaciones. Las listas contienen metadatos; `read_administration` lee la
configuración seleccionada mediante ventanas de detalles limitadas.

Las acciones de organización requieren sus permisos existentes y se limitan a la
organización conectada. `change_organization` no concede administración de la
instalación. Leer la configuración de AI Architect o de los agentes del sistema
no crea recursos. Instalar o actualizar los asistentes incluidos es una escritura
explícita y puede publicar configuraciones predeterminadas preparadas.

Las acciones de instalación requieren tanto el indicador vigente de administrador
de aplicación como una concesión OAuth explícita de `deployment:admin`. Solo estos
administradores ven una casilla separada, inicialmente desmarcada, en el
consentimiento. Vuelve a autorizar una conexión existente para añadir este alcance.
No pertenece a los permisos ni a las configuraciones predefinidas de organización.
Los agentes internos, las rutinas y las claves API ordinarias nunca lo heredan;
`change_deployment` se excluye de las herramientas de los agentes internos.

Usa `change_deployment` para escribir y vuelve a leer el resultado. Preparar,
aplicar y cancelar una actualización son acciones distintas: aceptar una petición
no significa terminarla. La autenticación MCP permanece disponible durante el
mantenimiento para que un cliente autorizado pueda desactivarlo; las operaciones
API ordinarias siguen bloqueadas. Retirar el indicador de administrador bloquea
la siguiente petición de instalación, aunque el token siga indicando el alcance
concedido originalmente.

La clave privada APNs y las imágenes binarias del logo o favicon se introducen en
formularios seguros de la consola. Los secretos y bytes de imágenes quedan fuera
del contexto del modelo. Los ajustes gestionados por el entorno siguen siendo de
solo lectura. La caché del frontend puede tardar hasta cinco minutos en reflejar
un cambio de identidad visual realizado directamente mediante MCP.


## Clientes OAuth MCP compartidos { #shared-mcp-oauth-clients }

Para un servidor MCP OAuth sin registro dinámico de clientes, un administrador puede añadir un **cliente OAuth MCP** visible para la organización en Vault (`mcp_oauth_client`, propósito `custom`). Guarda la URL exacta del servidor MCP, el ID del cliente y su secreto opcional. Solo se permite un cliente visible para la organización por servidor. La identidad de URL conserva la ruta del endpoint y normaliza el host, el puerto predeterminado y la barra final; no admite credenciales, consultas ni fragmentos.

Cuando un miembro elige OAuth sin introducir un ID de cliente, la conexión utiliza este cliente solo si el servidor no ofrece un endpoint de registro. Un cliente introducido explícitamente tiene prioridad; el registro dinámico no cambia. La comprobación de disponibilidad devuelve únicamente un booleano, nunca las credenciales. Si falta la configuración, la conexión indica que un administrador debe añadir el cliente en Vault.

Cada autorización personal permanece cifrada para su usuario y vinculada a la organización emisora, la membresía actual y la generación exacta del secreto. Rotar, eliminar o convertir el cliente compartido en privado requiere volver a conectarse, incluso si el token de acceso no ha caducado. Una autorización emitida mediante el cliente de una organización no puede utilizarse en otra.
