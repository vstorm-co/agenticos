---
source_sha: "ae87f992dbea"
---

# La API HTTP { #the-http-api }

Todo lo que hace la consola, lo hace a través de esta API. No hay una superficie
privada: los mismos endpoints están a tu disposición.

La referencia interactiva se genera a partir del código y la sirve el propio
despliegue en **`/docs`**, con el esquema en
`/api/v1/openapi.json`. Ambas están activas en desarrollo y desactivadas en
producción — lo decide `ENVIRONMENT`, así que un despliegue de producción no
publica su propia lista de rutas.

## Autenticarse { #authenticating }

Tres formas de entrar, para tres llamantes distintos.

|  | Cabecera | Para |
| --- | --- | --- |
| **Clave de API de la organización** | `Authorization: Bearer aos_…` | Un script, un cliente HTTP como Postman o un cliente MCP. Actúa como el miembro que la emitió, limitada a los permisos con los que se emitió |
| **JWT** | `Authorization: Bearer <access token>` | Una persona, o algo que actúa en su nombre. De vida corta, renovado con un refresh token |
| **Cookie de sesión** | la establece la consola o FastAPI | Autenticación del navegador con cookies HttpOnly |

Las claves de organización usan `Authorization: Bearer aos_…`. `X-API-Key` es una credencial
independiente de los servicios del despliegue; enviar una clave `aos_…` allí no autentica una
petición de organización. Las rutas de la bóveda como `GET /api/v1/secrets` y la ruta de mensajes de
la consola requieren una sesión iniciada. Los clientes API leen conversaciones mediante `GET
/api/v1/conversations/{id}/transcript`.

### Sesiones del navegador { #browser-sessions }

Una consola web independiente puede servir sus archivos estáticos y enrutar
`/api/v1`, incluidas las conexiones WebSocket, desde el mismo origen HTTPS.
Configura `PUBLIC_BASE_URL` en FastAPI con ese origen público.

Envía la cabecera `X-AgenticOS-Browser-Session: 1` en
`POST /api/v1/auth/login` junto con los campos de formulario habituales
`username` y `password`. Si se requiere MFA, envía el desafío y el código
a `POST /api/v1/auth/mfa/verify` con la misma cabecera. Si el inicio de
sesión se completa, el servidor responde con `204` y establece cookies
HttpOnly. Consulta el perfil con `GET /api/v1/auth/me`. El navegador envía
la cookie de acceso a la API y a `/api/v1/ws/agent`. Selecciona el espacio
de trabajo con `X-Organization-Id` en las peticiones HTTP y con
`organization_id` en la URL del WebSocket.

Llama a `POST /api/v1/auth/refresh` y `POST /api/v1/auth/logout` con la
misma cabecera y el cuerpo vacío. La renovación reemplaza las cookies
y el cierre de sesión las borra. Mantén las peticiones en el origen HTTPS
configurado. FastAPI comprueba la cabecera Origin en las escrituras
autenticadas mediante cookies y al abrir una conexión WebSocket.

Si la sesión se autentica mediante cookies, cambiar la contraseña o la
configuración de TOTP también reemplaza ambas cookies. Cambiar la contraseña o
desactivar TOTP devuelve `204`. Confirmar la configuración de TOTP devuelve
`200` con los códigos de recuperación de un solo uso en el campo `recovery_codes`.

### Claves de API de la organización { #organization-api-keys }

Una clave la emite un miembro, en una organización, desde **Settings → API**
(o con `POST /api/v1/api-keys` desde una sesión iniciada, que primero
[confirma que es esa persona](#confirming-its-you)). Lleva la autoridad de
ese miembro, limitada dos veces:

- **A los permisos con los que se emitió.** Elige una plantilla — _Read-only_,
  _Knowledge ingest_, _Full access_ — o marca permisos del
  [catálogo](permissions.md). Solo puedes conceder lo que tienes.
- **A lo que el emisor puede hacer ahora.** Cada petición vuelve a leer la
  membresía del emisor, así que degradarlo limita al instante cada una de sus
  claves. Sacarlo de la organización, o que se vaya, revoca todas las claves que
  emitió y todas las apps que conectó - para siempre, así que volver a invitarlo no
  reactiva ninguna. Un
  permiso concedido sobre un recurso amplía lo que una _persona_ puede hacer con
  una fila; nunca amplía una clave más allá de sus permisos.

La clave se muestra **una vez**, en la respuesta que la crea. Solo se guarda su
SHA-256, y nunca aparece en una línea de log, una entrada de auditoría ni el
cuerpo de un error. Las listas muestran su prefijo (`aos_1a2b3c4d`), que es
también como una entrada de auditoría nombra la clave que actuó: cada entrada
registrada durante una petición autenticada con clave lleva `via_api_key` en sus
detalles. Una clave puede caducar, y revocarla (`DELETE /api/v1/api-keys/{id}`)
surte efecto en su siguiente petición.

La consola muestra las claves antes que la guía de conexión, con las activas
primero. Busca por nombre, prefijo o emisor; las tarjetas del móvil conservan la
caducidad y el último uso. En **Create key**, despliega los detalles de permisos
de una plantilla o elige **Custom** para buscar permisos individuales. La búsqueda conserva la selección.
Intro en el campo del nombre crea la clave; Intro en la búsqueda de permisos no envía el formulario.

Durante la creación se bloquean los campos y el cierre. Si se rechaza, el borrador
se conserva para reintentar. Copia la clave antes de cerrar; si el portapapeles
falla, el valor sigue disponible para otro intento. Cerrar limpia el estado de
creación. Si se rechaza una revocación, su confirmación sigue abierta para reintentar.

**Una clave no es la persona que la emitió.** Un run que inicia pertenece a quien
la emitió, cuenta en su presupuesto y en su auditoría, pero no alcanza nada
personal suyo: ni la
[memoria](reference/capabilities.md#whose-notes-and-who-may-hear-them), ni la
búsqueda en sus conversaciones anteriores, ni los sitios en los que el navegador
guarda sus inicios de sesión, ni el espacio de trabajo del sandbox ligado al
usuario. Quien tiene la clave es un script, no esa persona, así que el run
responde como en un widget público.

Aprobar rutinas y watches personales requiere el scope explícito `personal:consent`, seleccionado en **Custom** al emitir una clave o autorizar un cliente MCP. Se excluye de todos los preajustes, incluido **Full access**. La confirmación permite a la credencial aprobar rutinas y watches persistentes que usan tus conexiones y datos personales; los scopes habituales `agents:run` y `runs:view` no lo permiten. Las claves y autorizaciones MCP existentes no obtienen consentimiento personal automáticamente.

**El trabajo que actúa como tú también lo configuras con una clave que emitiste
tú.** Una clave que creaste, o el token de un cliente MCP que autorizaste, puede
crear y cambiar tus propias [rutinas](triggers.md) que actúan como tú
(`runs_as_creator`) y tus [watches](console.md), revisar el acceso de una rutina
y publicar un agente sin retirar el consentimiento de las rutinas que actúan como
tú. La ejecución de esa rutina sigue sujeta a su revisión de acceso, sus permisos vigentes y su
presupuesto. No puede hacerlo la credencial de ejecución de un agente fuera de tu
chat privado, ni un administrador que te suplante.

Crear una rutina revisa su acceso dentro de la autoridad del creador; no autoriza el crecimiento posterior de sus fuentes. `GET /agents/{agent_id}/triggers/{trigger_id}/access` devuelve la [revisión de acceso](governance.md#routine-access) de la rutina: sus fuentes, el ajuste de cada herramienta y un `review_token`. Un `PUT` a la misma ruta con ese token guarda una nueva, y se rechaza con 409 si las fuentes, las herramientas o la rutina cambiaron desde entonces.

Una clave que emitiste con `personal:consent` puede fijar `ask`, `off` y `allow` en lecturas. `allow` en una herramienta que cambia algo, `delegates: allow` y `mode: trust_agent` exigen una sesión de consola, así que una rutina creada con una clave empieza con esas herramientas en preguntar. La revisión separa `required_unavailable_sources` de las ausencias MCP opcionales de `unavailable_sources`.

Las conversaciones también son públicas: `GET /api/v1/conversations` lista los
chats del emisor (`runs:view`), y `POST /api/v1/conversations` con `title` y
`PATCH /api/v1/conversations/{id}` abren y renombran uno (`agents:run`), por
ejemplo un chat temático en el que responde una rutina.
`POST /api/v1/me/mcp-connections/{id}/test` comprueba una conexión propia y
actualiza sus herramientas (`agents:run`).

La consulta de conexiones también es pública y de solo lectura:
`GET /sandbox-connections`, `GET /sandbox-connections/runtimes` y
`GET /sandbox-connections/{id}/policy` requieren `connections:view`;
`GET /mcp-connections` requiere `mcp:manage`. Siguen vigentes la organización
y los permisos de la clave. Las escrituras de conexiones y las operaciones
con credenciales siguen requiriendo una sesión.

```bash
curl "$BASE/api/v1/me/permissions" \
  -H "Authorization: Bearer $AGENTICOS_KEY"
```

Conviene conocer dos rechazos:

- **`403` "API keys are not accepted on this endpoint"**: las claves solo se
  aceptan en la API pública: agents, runs y aprobaciones, bases de conocimiento y
  RAG, skills, archivos de contexto, proyectos, aplicaciones, los servicios de ML,
  `/me/permissions` y los miembros, invitaciones, grupos y ajustes de una
  organización. Las rutas propias de la consola, tu cuenta, abandonar o traspasar
  una organización y la gestión de claves en sí siguen siendo solo de sesión, para
  que una clave filtrada no pueda acuñar su sucesora.
- **`401` "Invalid, expired or revoked API key"**: la misma frase en cada caso,
  para que una clave equivocada no aprenda nada sobre qué claves existen.

Cada clave tiene además su propio límite, `RATE_LIMIT_API_KEY_PER_MINUTE`
peticiones por minuto (600 por defecto), y un run o una llamada de ML que haga
cuenta contra esos límites para la clave y no para su emisor. Ambas comprobaciones
ocurren antes de buscar la clave, en una petición y al abrir un WebSocket: una clave
se cuenta por un digest del token entero - nunca por su prefijo, que las listas
muestran - y
una dirección que ya envió `RATE_LIMIT_AUTH_PER_MINUTE` claves inexistentes
recibe `429` sin búsqueda hasta que termine su minuto.

### Sin navegador { #without-a-browser }

Un script puede conseguir su propia clave sin abrir la consola. Inicia sesión con
un cuerpo de formulario (el password grant de OAuth2, así que JSON recibe `422`),
elige la organización, emite la clave con el token de sesión y revócala igual
cuando haya terminado:

```bash
SESSION=$(curl -s -X POST "$BASE/api/v1/auth/login" \
  -d "username=$EMAIL" --data-urlencode "password=$PASSWORD" | jq -r .access_token)

ORG_ID=$(curl -s "$BASE/api/v1/orgs" -H "Authorization: Bearer $SESSION" \
  | jq -r '[.items[] | select(.is_personal)][0].id')

curl -s -X POST "$BASE/api/v1/api-keys" \
  -H "Authorization: Bearer $SESSION" -H "X-Organization-Id: $ORG_ID" \
  -H "Content-Type: application/json" \
  -d '{"name": "nightly import", "scopes": ["collections:view", "collections:edit"]}'
# -> {"id": "...", "key": "aos_...", "prefix": "aos_1a2b3c4d", ...}

curl -s -X DELETE "$BASE/api/v1/api-keys/$KEY_ID" \
  -H "Authorization: Bearer $SESSION" -H "X-Organization-Id: $ORG_ID"
```

`GET /api/v1/api-keys/scopes` lista lo que el miembro con sesión puede
poner en una clave, y los presets sobre ello. Un despliegue que solo inicia
sesión mediante SSO no tiene contraseña que enviar; allí un miembro emite la
clave en la consola.

[`examples/public-api.sh`](examples/public-api.sh) es todo el recorrido en un
script: emite una clave de solo lectura, lista con ella agents y runs, muestra el
`403` de una ruta fuera de los permisos de la clave, ejecuta un agent y lee el
run cuando `AGENT_ID` está definido, y revoca la clave al salir.

```bash
BASE=http://localhost:8000 EMAIL=you@example.com PASSWORD=... bash docs/examples/public-api.sh
```

### Sesiones y revocación { #sessions-and-revocation }

Un access token JWT queda ligado a la sesión que abrió su inicio de sesión — el id
de la sesión viaja dentro del token. Cerrar sesión en todas partes
(`DELETE /sessions`) desactiva esas sesiones, y un token ligado se rechaza en su
siguiente uso en lugar de agotar los pocos minutos que le quedaban. Eso alcanza
también a un WebSocket de chat abierto: el siguiente frame de una sesión revocada
cierra el socket, no solo la siguiente petición HTTP.

Renovar no abre una sesión nueva — el refresh token rota en su sitio y el access
token sigue nombrando la misma — así que una conexión de larga vida no se corta
por una renovación rutinaria.

Un refresh token que la sesión ya rotó termina la sesión cuando se vuelve a
presentar, sea cual sea la rotación que lo gastó, salvo que se gastara en los
últimos `REFRESH_REUSE_GRACE_SECONDS`. Cerrar sesión con cualquier token de la
cadena de la sesión la termina. Una sesión dura `SESSION_MAX_LIFETIME_DAYS` desde
su inicio de sesión por mucho que se renueve, y después el dispositivo vuelve a
iniciar sesión. Un enlace de inicio de sesión sirve una vez, el más reciente
sustituye a los anteriores y un cambio de contraseña revoca uno ya enviado.

Cerrar sesión en todas partes termina las sesiones y nada más. Las claves API que
emitió una persona, las aplicaciones que conectó, las cuentas de chat vinculadas a
ella y los secretos de firma de las rutinas de eventos que se ejecutan como ella
siguen funcionando. `GET /api/v1/users/me/credentials` las enumera en todas las
organizaciones, y `POST /api/v1/users/me/credentials/revoke` las termina juntas.
Solo se revocan mediante esa acción explícita. Cambiar la contraseña
(`POST /auth/password/change`) o restablecerla (`POST /auth/password-reset/confirm`)
termina las sesiones existentes y conserva estas integraciones.

El secreto reemplazado de una rutina no se
muestra a nadie: rótalo otra vez para leer uno que pegar en el emisor. Los webhooks
de workflow que se ejecutan como la persona reciben un secreto nuevo de la misma
forma, las fuentes de eventos que le pertenecen dejan de admitir entregas, y sus
rutinas y workflows alimentados por una fuente de otra persona se pausan.

La revocación conjunta explícita registra resúmenes `user.credentials_revoked` de las
credenciales de organización modificadas y de la cuenta, una vez terminados todos
los cambios. No emite entradas separadas de rotación, desvinculación o
sincronización de Discord desde ese lote. Las operaciones manuales conservan su
auditoría habitual; los resúmenes contienen cantidades, nunca credenciales.

### Confirmar que eres tú { #confirming-its-you }

Las acciones sensibles de una misma cuenta se serializan hasta que se confirma cada solicitud. El chat normal, las ejecuciones de agentes y las solicitudes con claves API mantienen su concurrencia habitual.

Cambiar el correo de la cuenta, transferir la propiedad de una organización,
eliminar una organización, invitar a personas, emitir una clave API y aprobar una
aplicación requieren una sesión iniciada en los últimos diez minutos. Las sesiones
más antiguas se rechazan con `403` y `STEP_UP_REQUIRED`:

```json
{
  "error": {
    "code": "STEP_UP_REQUIRED",
    "message": "Confirm it's you to continue",
    "details": { "method": "password", "within_minutes": 10 }
  }
}
```

Con `method` `password`, envía la contraseña a `POST /api/v1/auth/step-up`
(`{"password": "..."}`) y repite la petición. Con `sign_in`, la cuenta no tiene
contraseña aquí, así que vuelve a iniciar sesión. Una renovación no cuenta como
iniciar sesión. Un dispositivo emparejado desde otra sesión y una suplantación se
rechazan hasta que confirmen. Una clave API no puede confirmar, así que también se
rechaza, salvo al invitar a personas.

### Una dirección sin confirmar { #an-unconfirmed-address }

Donde el despliegue [exige direcciones de correo
confirmadas](deployment.md#confirmed-email-addresses), una cuenta cuya dirección no
está confirmada se rechaza con `403` y `EMAIL_CONFIRMATION_REQUIRED`: al iniciar
sesión, en una renovación, con un token de acceso y con una clave API que haya
emitido. Abrir el enlace de inicio de sesión enviado a la dirección la confirma;
las mismas peticiones tienen éxito entonces. A los app admins nunca se
les rechaza de esta forma.

### Trabajo que se ejecuta después de la petición { #work-that-runs-after-the-request }

Una clave de la organización no puede iniciar un [eval run](evals.md) ni una petición al
[asistente de autoría](authoring.md): esas rutas son para personas con sesión iniciada,
y a una clave se le responde `403` en ellas. El trabajo que se ejecuta más tarde, en
segundo plano, se ciñe a la autoridad de quien lo inició tal como está cuando el trabajo
empieza - un rol perdido desde entonces lo detiene. Si alguna vez se dejara a una clave
iniciar ese trabajo, lo mismo valdría para ella: sus permisos tal como estén entonces, y
una clave revocada o eliminada desde entonces detendría el trabajo, con un motivo en el
run o en la petición.

La caducidad solo limita lo que una clave puede iniciar: el trabajo que inició siendo
válida sigue después de que caduque.


### Delegación explícita de conexiones MCP personales { #explicit-personal-mcp-delegation }

En **Settings → API → Create key → Custom**, selecciona `agents:run` y
`mcp:personal:use` para que los runs externos usen las cuentas MCP del propietario
de la clave. Los clientes OAuth requieren la misma selección explícita. Ningún
conjunto predefinido, incluido Full access, contiene este permiso. Las credenciales
existentes no lo obtienen automáticamente.

Solo afecta a los enlaces MCP publicados con `account: personal`. Los enlaces de
la organización conservan su cuenta configurada. Si falta una conexión personal,
nunca se sustituye por una cuenta de la organización o del publicador. Conecta o
repara la cuenta en la consola antes de repetir la solicitud. Este permiso no abre
la memoria personal, chats anteriores, sesiones de navegador iniciadas, terminales
personales ni workspaces del usuario. Las credenciales internas del agent no
pueden transmitir esta delegación.

Se comprueban las credenciales originales, su propietario y el acceso al agent al
admitir el run, reanudarlo y antes de las llamadas MCP, incluidos los delegados.
La caducidad o revocación impide nuevas llamadas; una solicitud ya enviada a la
fuente no se cancela. Desconectar, reemplazar o limitar una cuenta MCP también
bloquea sus herramientas en caché; vuelve a conectarla e inicia otro run.

Un run pausado sigue vinculado a las credenciales originales,
incluida la caducidad del token OAuth, y no puede usar las cuentas de quien lo
aprueba. El cliente puede iniciar otro run con credenciales nuevas. Los runs antiguos
pausados no obtienen delegación MCP. La auditoría conserva la atribución de usuario,
clave e identificadores de conexión; los secretos no entran en prompts ni auditoría.


## La cabecera de organización { #the-organization-header }

**Una clave de API actúa en su propia organización** y no necesita cabecera.
Enviar `X-Organization-Id` con una clave solo se permite si nombra esa misma
organización; nombrar otra responde `400` con
`details.header = "X-Organization-Id"` en lugar de cambiar de inquilino.

**Un token de sesión toma el inquilino de `X-Organization-Id`.** Quien pertenece
a tres organizaciones es un principal distinto en cada una, con otro rol y otros
permisos concedidos, así que envía la cabecera en cada petición. Si falta, la
petición vuelve a la **organización por defecto** del despliegue si el llamante
pertenece a ella, luego a su **organización personal**, luego a la única que
tenga: un script que olvide la cabecera actúa allí, con los agents, permisos y
budget de esa organización, y no recibe ningún error. Quien pertenece a varias y
no tiene ninguna de ellas recibe un `400` con
`details.header = "X-Organization-Id"` en vez de una suposición
([dónde empieza una cuenta nueva](deployment.md#where-a-new-account-starts)).
Envía la equivocada y obtendrás un rechazo idéntico al de un recurso inexistente,
a propósito, para que los ids no se puedan sondear.

## Ejecutar un agent { #running-an-agent }

```bash
curl -X POST "$BASE/api/v1/agents/$AGENT_ID/run" \
  -H "Authorization: Bearer $AGENTICOS_KEY" \
  -H "Content-Type: application/json" \
  -d '{"prompt": "How do I rotate a provider key?"}'
```

La respuesta trae el id del run, la salida, el estado, los tokens y el coste.
`environment_id` en el cuerpo elige [qué entorno](environments.md) responde.
Un agent con un [formato de respuesta](concepts.md#spec) responde con un objeto: está en
`structured`, ya validado contra el `output_schema` del agent, y `output` muestra
el mismo objeto como un bloque JSON.
`"draft": true` ejecuta en su lugar el borrador sin publicar, como el panel de
pruebas del Builder: un run de prueba, para una clave cuyo emisor puede editar el
agent, rechazado con el motivo cuando el borrador no se publicaría, y nunca con
`Prefer: respond-async`.

Las ejecuciones síncronas, incluidas las pruebas de borradores, devuelven `status: awaiting_answer`
y `questions` cuando el agente pregunta a la persona. Responde con `POST
/api/v1/runs/{run_id}/answers` y `{"responses":{"<tool_call_id>":[{"selected":["Opción"]}]}}`;
`answer` admite texto libre y `skipped: true` omite la pregunta expresamente. La ausencia de
respuesta no se considera un rechazo automático. El MCP de la plataforma ofrece el mismo flujo con
`test_agent_draft` y `answer_agent_questions`.

El historial conserva las respuestas de las tarjetas y las cargas correctas de capabilities
diferidas. Los skills registrados actualmente reciben sus instrucciones vigentes en el siguiente
turno; los eliminados no recuperan acceso. Los resultados históricos de tablas no sustituyen los
datos actuales. El campo superior `starters` del agente describe la versión publicada; los del
borrador están en `draft_spec.starters`.

Una clave también llega a las rutinas de un agent - `GET /api/v1/triggers` y
`GET`, `POST`, `PATCH` y `DELETE` bajo `/api/v1/agents/{agent_id}/triggers`, más
`POST .../{trigger_id}/run` para lanzar una ahora - y a los modelos de la
organización en `GET /api/v1/providers/model-profiles`. Tres rutas actúan sobre
el propio emisor: `GET /api/v1/me/mcp-connections` lista los servicios que conectó
con su propia cuenta, `PUT /api/v1/users/me/locale` le fija el idioma de la consola
en cada dispositivo, y `PATCH /api/v1/users/me/agent-context` guarda su rol
(`job_title`) y en qué trabaja (`about`), lo que se le dice a cada agent. Cada una
necesita una clave emitida para `agents:run`.

Una clave también puede archivar la respuesta de un agent en un dataset:
`POST /api/v1/datasets/{dataset_id}/cases/from-message` con el `message_id` de la
respuesta, como hace **Add to dataset** en Activity - por ejemplo, un workflow
programado que recoge las respuestas valoradas negativamente. Necesita
`datasets:edit` sobre el dataset y `runs:view`, o acceso a la conversación, para
leer la respuesta. La misma respuesta dos veces se rechaza con `409`. El resto de
los datasets sigue siendo solo de sesión.

`POST /api/v1/agents` crea un agent a partir del spec del cuerpo y deja vacío un
campo vacío. Con `"from_starter": true` rellena lo que el spec omite - las
instrucciones, los skills, las herramientas propias de la plataforma y el
presupuesto - desde el agent inicial AgenticOS, como hace **New agent** en la
consola.

**Un run continúa una conversación.** Una llamada sin `conversation_id` abre una
conversación nueva para quien emitió la clave y devuelve su id como
`conversation_id`; envíalo en la siguiente llamada y el agent lee lo que se dijo
antes - los últimos turnos, o el resumen de los anteriores y lo que vino
después. Un workspace compartido por conversación, el valor por defecto, es el de
esa conversación. Un id desconocido, o la conversación de otra persona, responde
`404`; una conversación propia de quien emitió la clave desde la consola o un canal
responde `400` - una clave que puede ejecutar agents no recibió los chats de esa
persona. Lo mismo con una ejecución aparcada: una clave reanuda o responde solo una
ejecución que inició una clave, y una que inició la persona responde `403`, porque
continuarla actúa en su nombre. La conversación se guarda en la lista de chats de quien emitió la clave con
la etiqueta **API** y queda oculta hasta que las muestre allí con un interruptor.

Un run planteado en un chat es la excepción a reanudarlo uno mismo. Cuando una
persona decide su última aprobación pendiente o responde sus preguntas, el servidor
continúa el run como ella y publica la respuesta en el chat. La decisión de una
clave no continúa nada: una persona tiene que reanudar ese run desde la consola en
aproximadamente una hora desde la última decisión, o se termina.

Un run planteado en el chat web de la consola también lo continúa el servidor cuando
una persona decide su última aprobación pendiente, y su progreso llega al chat como un
turno en directo. Una vez guardada la decisión, el worker sigue aunque se
agote el tiempo de espera del proxy. Quien inició el run puede detenerlo mientras sigue la continuación. Las demás personas pueden cerrar su vista en directo. Una llamada que pidió una app MCP sigue quedando para la app.

`continues_in_chat` lo indica: está en `ApprovalRead`, en `AgentRunRead` (lectura individual) y en el
resultado de una reanudación y de una respuesta. En `POST /agents/{id}/run` es
siempre false, y también para una clave de API. En la decisión de una persona sobre un
run del chat web es true, mientras el `AgentRunRead` de ese run sigue en false: no hay
otro chat donde publicar. Cuando es true, no llames a
`/resume`. Un `/resume` que llega en segundo lugar recibe el `400` existente, con el
`status` del run. Véase [Decidido fuera del chat](channels.md#decided-outside-the-chat).

`GET /api/v1/conversations/{id}/transcript` lee una de las conversaciones de
quien emitió la clave turno a turno, con las herramientas que llamó cada turno y
lo que costó, para una clave con `runs:view`.

!!! info "Un llamante de la API no puede esquivar el governance"

    Este endpoint pasa por el mismo runner que la consola, Slack y el widget. El
    run queda registrado, el budget se comprueba antes de la petición al modelo,
    la puerta de aprobación se aplica, y el coste acaba en el mismo dashboard.

    Ese es el sentido de tener un único runner, y por eso no existe una "vía
    rápida" que se lo salte.

### Sin mantener la conexión { #without-holding-the-connection }

Un run de minutos - una navegación, una cadena larga de herramientas - mantiene
la petición abierta todo el tiempo, y el tiempo límite de lectura de un proxy
puede cortarla mientras el run sigue. Envía `Prefer: respond-async` y la llamada
responde `202` al instante, con una petición de run que consultar:

```bash
curl -X POST "$BASE/api/v1/agents/$AGENT_ID/run" \
  -H "Authorization: Bearer $AGENTICOS_KEY" \
  -H "Content-Type: application/json" \
  -H "Prefer: respond-async" \
  -H "Idempotency-Key: ticket-4711" \
  -d '{"prompt": "Summarise this quarter for the board"}'
# 202, Location: /api/v1/run-requests/{id}, Preference-Applied: respond-async

curl "$BASE/api/v1/run-requests/$REQUEST_ID" -H "Authorization: Bearer $AGENTICOS_KEY"
```

La petición pasa por `queued`, `running` y después `completed` con `result` -
el mismo cuerpo con el que responde la llamada síncrona - o `failed` con
`error`. Su `conversation_id` se conoce desde la primera respuesta, así que se
puede enviar un mensaje de seguimiento antes de que termine el run. Lo ejecuta
un worker, con el mismo runner, budget y aprobaciones que cualquier otra
superficie.

**Corrige un run en curso.** Envía un mensaje sin adjuntos al mismo endpoint,
con `Prefer: respond-async`, el `conversation_id` de la primera respuesta y
`"steer": true`. Usa un `Idempotency-Key` distinto para cada entrega del
webhook y conserva el mismo al reintentar esa entrega. No necesitas consultar
antes el estado del run.

```json
{
  "conversation_id": "c41652a2-3bb4-44c4-9e5c-82065e62b0d6",
  "prompt": "Use the revised forecast instead.",
  "steer": true
}
```

Antes de cada petición al modelo, el agent puede recoger hasta ocho
correcciones por orden de llegada. Las demás permanecen en la cola. No se
interrumpe una llamada en curso a una herramienta o al modelo.

Solo puede recoger una corrección una petición asíncrona de la API en curso
para la misma conversación, agent y entorno. Debe usar la versión publicada
seleccionada en ese momento y la misma clave de API (o el mismo usuario
autenticado sin clave). Si ningún run de ese tipo recibe el mensaje, el worker
lo procesa como un turno aparte. Omite `steer` para poner siempre un turno
aparte en la cola.

Consulta la petición del propio mensaje de seguimiento. El estado final
`steered` indica que el run identificado por `steered_into_run_id` ha recogido
la corrección para una petición al modelo, no que el run haya terminado. No
hay un `result` aparte. Si ese run falla más tarde, la corrección no vuelve a
la cola. Si el mensaje se procesa
como turno independiente, devuelve el estado y el resultado habituales del run.
Usa un turno normal para adjuntar archivos o hacer una petición síncrona.

Lo que se puede comprobar al momento se comprueba al momento: una conversación
o un adjunto desconocidos son un `404` en el `POST`, no un fallo que haya que
esperar. Los permisos de la clave se vuelven a comprobar cuando el run arranca,
así que una clave revocada mientras su run esperaba no lo ejecuta; una que solo
caducó entretanto, sí. Solo quien lo
pidió, o una clave suya, puede leer una petición de run; la de otro responde
`404`. Un run asíncrono tiene un intento: un run que falla queda registrado con
lo que gastó y no se reintenta para no gastarlo dos veces.

La ruta lleva un **límite de frecuencia en lugar de una puerta de permisos**. El
permiso se decide dentro del servicio, contra los grants de ese agent concreto —
una puerta de rol en una ruta por recurso [no puede verlos](permissions.md).

`PATCH /api/v1/agents/{id}/metadata` fija las **categories** y los **tags** de un
agent con un cuerpo del estilo `{"categories": [...], "tags": [...]}`, donde una
lista vacía borra esa faceta. Los valores se normalizan — recortados, con los
espacios colapsados, plegados en mayúsculas/minúsculas y sin duplicados — y se
acotan: como mucho 10 categories y 20 tags, cada uno de 32 caracteres como
máximo, y un elemento más largo responde `422`. Igual que la ruta run, no lleva
puerta de rol; decide la comprobación `agents:edit` con conciencia de grants
dentro del servicio, así que un viewer con un grant de edición sobre un agent
puede etiquetarlo.

`GET /api/v1/agents` filtra ese catálogo con los parámetros de consulta
repetibles `category` y `tag`: los valores se combinan con **OR dentro de una
faceta** y **AND entre facetas**, con coincidencia sin distinguir
mayúsculas/minúsculas (un valor de consulta se pliega como uno almacenado, y un
valor en blanco se ignora). El filtro solo estrecha lo que ya podías ver — nunca
cruza una frontera de tenant ni de grant.

La respuesta también trae `categories` y
`tags`: cada etiqueta distinta en los agents que podrías listar, sea cual sea el
filtro y la página — las opciones que ofrece un menú de filtro. Un agent privado que
no puedes ver no aporta ninguna.

## Ejecutar un workflow { #running-a-workflow }

Las claves de API de la organización pueden iniciar runs y leer su estado, grafo, pasos,
archivos y eventos en `/api/v1/workflow-runs`. Iniciar requiere `workflows:run`, leer
también `workflows:view`, y probar un borrador `workflows:edit`. El worker conserva el
límite de permisos admitido y comprueba la clave y el emisor antes de cada paso, incluso
tras una aprobación o espera. Revocar o eliminar la clave detiene trabajo nuevo con
`PRINCIPAL_REVOKED`; reanudar nunca otorga el rol completo del emisor.

La caducidad no: una clave caducada no inicia nada, pero un run que inició siendo válida
sigue, así que la hora de un token OAuth no corta una espera larga. Los runs iniciados
con clave no acceden al estado personal del emisor. Editar un workflow sigue requiriendo
una sesión.

Las claves API pueden consultar ejecuciones de origen público, incluidas las
iniciadas con claves. Las ejecuciones personales iniciadas por miembros devuelven
`404`, también para grafo, pasos, eventos, archivos, reintentos y cancelaciones.
Una clave no puede importar archivos de esas ejecuciones.

```bash
curl -X POST "$BASE/api/v1/workflow-runs" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Organization-Id: $ORG_ID" \
  -H "Content-Type: application/json" \
  -d '{"workflow_id": "'"$WORKFLOW_ID"'", "input": {"question": "How long do refunds take?"}, "deadline_seconds": 3600}'
```

Esto inicia un run de la versión publicada del workflow y responde `201` de
inmediato; los nodos se ejecutan en segundo plano. `"mode": "test"` ejecuta en
su lugar el borrador actual, desde cualquier trigger, y exige `workflows:edit`.

Antes de llamar, lee `GET /api/v1/workflows/{id}/input-schema` con
`workflows:view`. Devuelve el `version_id` publicado y una lista `entries` con
`entry_node_id`, `trigger` e `input_schema` efectivo para cada entrada Manual, API,
Called by a workflow o Form. Pasa `version_id` para inspeccionar una versión
publicada concreta. Los contratos JSON Schema se devuelven sin cambios; los campos
simples se representan como JSON Schema y las entradas sin tipado devuelven
`{"type": "object"}`. Usa el contrato de la entrada deseada y pasa su
`entry_node_id` al iniciar.

Los campos simples `integer` existentes exigen además tokens enteros JSON:
se acepta `1`, pero se rechazan `1.0` y `1e0`. El descubrimiento los marca con
`x-agenticos-strict-integer: true`, también dentro de los campos opcionales
que admiten null. JSON Schema ordinario no puede imponer esta distinción de
representación, por lo que validar solo el esquema no basta para esos campos;
la admisión del servidor es definitiva. Los contratos JSON Schema sin procesar
usan la semántica estándar de integer.

El [contrato de entrada JSON Schema](reference/workflow-nodes.md#json-schema-input-contracts)
opcional se comprueba antes de admitir el run. Una discrepancia responde
`422 WORKFLOW_RUN_INPUT_INVALID` con rutas de campos y mensajes en `error.details.fields`;
no se crea ningún run. Cada entrada tiene `field` y `message`; las rutas anidadas
de la petición incluyen índices de arrays, por ejemplo `input.items.0.sku`.
Para quienes ya usan la API, `error.details.problems` conserva también `field`,
`message` y `type` con rutas relativas al objeto de entrada. El contrato procede
de la versión publicada actual o del borrador para `"mode": "test"`. Se aplica
igual por WebSocket y MCP y cuando llama otro workflow.

Los campos **file** y **files** de un trigger reciben archivos subidos con el inicio.
`POST /api/v1/workflow-runs/with-files` es multipart: `start` es el cuerpo JSON de arriba
como texto, y cada parte `files` tiene una parte `fields` que nombra su campo, en el mismo
orden.

Un campo `file` recibe uno, un campo `files` hasta 20. Cada archivo es un
documento, una hoja de cálculo, texto o una imagen de hasta `MAX_UPLOAD_SIZE_MB`, en
total como mucho `WORKFLOW_RUN_MAX_FILE_BYTES` (`413 FILE_QUOTA_EXCEEDED`), y pasa a ser
uno de los archivos propios del run, que la retención de runs elimina con ellos. Un
archivo para un campo que no recibe ninguno, o uno de más, responde
`422 WORKFLOW_RUN_INPUT_INVALID`; una referencia escrita en `input` para un campo de
archivo se rechaza con `file_not_supplied`.

```bash
curl -X POST "$BASE/api/v1/workflow-runs/with-files" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Organization-Id: $ORG_ID" \
  -F "start={\"workflow_id\": \"$WORKFLOW_ID\", \"input\": {\"brief\": \"Quote it\"}}" \
  -F "fields=contract" -F "files=@contract.pdf"
```

`deadline_seconds` (hasta
treinta días) fija un plazo que se comprueba cada vez que un nodo va a
despacharse: el primer nodo pendiente tras cumplirse hace fallar el run con
`DEADLINE_EXCEEDED`, mientras que un nodo ya en ejecución, o un run que espera
una aprobación, no se interrumpe por ello. La ruta tiene un límite por llamante como
la de runs de agents, y responde `429` con `Retry-After` al superarlo.

`input` es lo que el trigger [`core.input`](reference/workflow-nodes.md#core-input)
del grafo pasa adelante, como mucho `WORKFLOW_RUN_MAX_INPUT_BYTES` en JSON (`413`
si lo supera). Aquí solo se inicia una versión que empieza por ese trigger o sin
ninguno: cualquier otra responde `409 WORKFLOW_TRIGGER_MISMATCH`, porque la inicia un
webhook, una programación, un mensaje del chat o un registro de tabla.

`GET /api/v1/workflow-runs/{id}` devuelve el estado del run, `spent_cost`,
`error` y, cuando su nodo [`core.output`](reference/workflow-nodes.md#core-output) ya se ha ejecutado, su `output`, y `POST /api/v1/workflow-runs/{id}/cancel` lo detiene. `GET
/api/v1/workflow-runs/{id}/events?after=<cursor>` devuelve el flujo de eventos
del run del más antiguo al más reciente, con un `next_cursor` que se devuelve
como `after`: se mantiene igual mientras no exista nada más nuevo, así que
consultar con él sigue un run en curso. Quién puede hacer cada cosa está en
[Permisos](permissions.md#workflow-runs).

`GET /api/v1/workflow-runs/{id}/nodes` enumera cada paso que dio el run,
iteraciones de bucle incluidas, cada uno con su `scope_path`, estado, intentos,
coste y el error tipado con el que falló por última vez, y `GET
/api/v1/workflow-runs/{id}/graph` devuelve el grafo que ejecuta el run: el de su
versión o la instantánea del draft de un run de prueba.

### Leer el log de un workflow { #reading-a-workflows-log }

Las líneas que escribieron los [Quick Logs](workflows.md#the-logs-page) de un workflow
se pueden leer desde fuera de la consola - con un script, una hoja de cálculo o una
herramienta de paneles como Grafana o Metabase - con una clave de API de la organización
que tenga `workflows:view`.

Una clave lee las líneas de los runs de origen público, incluidos los iniciados por
claves: los iniciados por cualquier clave de la organización, desde fuera (webhook,
formulario, mensaje de canal, Gmail, Outlook, GitHub) y cualquier run de una cadena que
uno de ellos empezó. No están las líneas de los runs que inició un miembro, un horario,
un registro de tabla, un chat, un agente o una app, así que el log de un workflow
programado sale vacío con una clave y sus cuentas difieren de las de la consola. Un
workflow de otra organización, o uno que el miembro de la clave no puede ver, responde
`404`; una clave sin `workflows:view` es rechazada.

```bash
# Las líneas más recientes, de 100 en 100 (lo máximo de una página); los runs de prueba quedan fuera
curl "$BASE/api/v1/workflows/$WORKFLOW_ID/logs?outcome=error&from=2026-10-01T00:00:00Z&limit=100" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Organization-Id: $ORG_ID"

# Cuántas líneas dejó cada día, por resultado, en los últimos 30 días de Varsovia
curl "$BASE/api/v1/workflows/$WORKFLOW_ID/logs/summary?days=30&tz=Europe/Warsaw" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Organization-Id: $ORG_ID"
```

`GET /api/v1/workflows/{id}/logs` lista de la más reciente a la más antigua - por
`created_at` y luego por `seq`, la posición que ocupó una línea en el log al escribirse.
Se acota con `node_instance_id` (un paso), `outcome` (un puerto o `error`; repítelo para coincidir con cualquiera de varios, y una
línea que salió por varios puertos coincide con cada uno), `run` (un id de run o sus primeros 4 o más caracteres), `q` (texto en el mensaje) y la ventana de
tiempo `from` (inclusive) y `to` (exclusivo); `include_test=true` añade las líneas que
escribieron los runs de prueba.

`skip` y `limit` paginan - `limit` como mucho 100 - y
`total` cuenta todas las líneas que coinciden, así que un cliente pagina hasta que `skip`
lo alcanza.

`GET /api/v1/workflows/{id}/logs/summary` es el dato que quiere un gráfico: para los
últimos `days` días (7, 30 o 90, hoy incluido) responde una entrada por día, la más
antigua primero, con la cuenta de cada resultado; un día sin líneas también aparece.
`tz`, un nombre IANA, fija de quién son los días que se cuentan, UTC por defecto; los
demás filtros son los del listado. Para llevarlo a una herramienta de paneles, apunta una
fuente de datos JSON a la ruta, envía la clave como cabecera bearer y lee `by_day`.

```bash
# Errores y timeouts por día durante un mes: una fuente JSON para un panel de dashboard
curl "$BASE/api/v1/workflows/$WORKFLOW_ID/logs/summary?days=30&outcome=error&outcome=timeout" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Organization-Id: $ORG_ID"
```

`GET /api/v1/workflow-runs/{id}/logs` lista las líneas de un run, la más antigua primero
por `seq` (`limit` hasta 500), y `GET /api/v1/workflow-logs` las líneas más recientes de
todos los workflows que la clave puede ver, cada una con el nombre de su workflow, y
cuántas líneas dejó cada resultado en las últimas 24 horas. Las reglas de alerta sobre un
log no forman parte de la API pública.

### Exportar e importar un workflow { #exporting-and-importing-a-workflow }

`GET /api/v1/workflows/{id}/export` (`workflows:view`) devuelve el borrador como un
archivo portable: `name`, `description`, `tags`, `settings`, `graph` y
`unresolved`, el paso y el campo de cada recurso fijado que dejó fuera. No lleva
ningún id de este despliegue ni ningún valor de secreto.
`POST /api/v1/workflows/import` (`workflows:create`) toma ese archivo y responde
`201` con el borrador nuevo `workflow` y sus `unresolved`; un grafo que no se puede
leer, o que nombra un paso que este despliegue no tiene, es un `400` y no crea nada.

### Seguir un run por un WebSocket { #following-a-run-over-a-websocket }

`/api/v1/ws/workflow-runs?organization_id=<org>` se autentica como el socket del
chat, con el token de acceso como subprotocolo `access_token.<token>`. Envía
`{"type": "start", "workflow_id": ..., "input": {...}}` para iniciar un run, o
`{"type": "attach", "run_id": ..., "after": <cursor>}` para seguir uno. El servidor
envía `{"type": "run", "run": {...}}` cuando empieza a seguirlo y otra vez cuando el
run termina, y `{"type": "event", "event": {...}, "cursor": ...}` por cada evento
intermedio. Un frame rechazado recibe `{"type": "error", "code": ..., "message":
...}`, y una sesión revocada cierra el socket con `4001`. Un socket sigue un run; un
frame nuevo sustituye el run que seguía. Un frame `start` gasta la misma cuota por
minuto que `POST /workflow-runs`, y pasada esta recibe `RATE_LIMIT_EXCEEDED`.

### Webhooks y programaciones { #workflow-webhooks-and-schedules }

Los ID de entregas de webhook y GitHub sobreviven a la retención del contenido como registros mínimos pertenecientes a la exposición y organización. Un duplicado sigue devolviendo el UUID original tras borrar el contenido; el estado y la respuesta anterior pueden dejar de estar disponibles. Eliminar la exposición u organización termina la deduplicación. La migración `0230_webhook_delivery_tombstones.py` no recupera registros ya borrados; al revertirla se eliminan registros huérfanos antes de restaurar la clave externa con borrado en cascada.

Publicar disparadores automáticos y cambiar su autoridad de ejecución requiere una sesión de miembro (`403` para claves API de organización). Las claves pueden publicar workflows manuales, iniciar ejecuciones dentro de sus ámbitos y pausar exposiciones, pero no activarlas, rotar secretos/enlaces de formularios, cambiar programaciones ni elegir una nueva identidad para el workflow de errores. Estas operaciones conservan la autoridad de un usuario para eventos futuros.

Los formularios públicos aplican el límite de bytes de entrada al leer el flujo de la solicitud, antes de analizar JSON o buscar el token. Los cuerpos demasiado grandes, declarados o enviados por fragmentos, devuelven `413`; JSON mal formado y campos no válidos devuelven `422`. Cada entrada de `details.problems` de un `422` es `{field, message, type}`, donde `type` es el tipo de error propio del validador (`missing`, `int_type`, `extra_forbidden`, ...), de modo que un formulario puede decir, respuesta por respuesta, qué necesitaba.

Un workflow cuyo nodo trigger es un webhook o una programación recibe su exposure al
publicarse esa versión, y la respuesta de la publicación la lleva como `exposure`. El
secreto de firma de un webhook está en el `webhook_secret` de la publicación que lo
enciende por primera vez, y en ningún otro sitio. `GET /api/v1/workflows/{id}/exposure`
la vuelve a leer, o devuelve `null` para un workflow que empieza de otra forma. `PATCH
.../exposures/{exposure_id}` con `{"is_active": false}` la pausa, y `POST
.../exposures/{exposure_id}/rotate-secret` sustituye el secreto de un webhook y
devuelve el nuevo una vez. Ambos requieren `workflows:edit` y `workflows:run` sobre el
workflow. La `webhook_url` de un webhook es la dirección a la que entrega el remitente:

```bash
BODY='{"lead": 42}'
SIGNATURE="sha256=$(printf '%s' "$BODY" | openssl dgst -sha256 -hmac "$SECRET" | cut -d' ' -f2)"
curl -X POST "$WEBHOOK_URL" \
  -H "X-Signature-256: $SIGNATURE" \
  -H "X-Delivery-Id: lead-42" \
  -H "Content-Type: application/json" \
  -d "$BODY"
```

Responde `202` con `{"run_id": ..., "duplicate": false}` en cuanto el run queda
admitido, sin esperar nunca al run en sí. Un id de entrega ya admitido responde
`"duplicate": true` con el id del primer run, igual que la misma solicitud firmada con
otro id en 24 horas. Una firma que no se verifica es un
`403`, una entrega sin id o con un cuerpo que no es un objeto JSON un `400`, y un
webhook pausado o desconocido un `404`.

Un grafo con un paso [Respond to webhook](reference/workflow-nodes.md#webhook-respond)
responde en cambio con el estado, las cabeceras y el cuerpo JSON de ese paso, y un
reintento de la entrega recibe la misma respuesta. La petición la espera como mucho
`WORKFLOW_WEBHOOK_RESPONSE_TIMEOUT_SECONDS` y luego responde `202` como arriba; un
run que falla, se cancela o agota su presupuesto antes de responder es un `500`
`WORKFLOW_WEBHOOK_UNANSWERED` que nombra el run.

Antes de publicar, `POST /api/v1/workflows/{id}/webhook-test` (`workflows:edit`)
abre una URL de prueba para el borrador, devuelta como `url` con el `test_token` dentro y
abierta para una llamada durante dos minutos. La llamada no necesita firma, recibe
`{"captured": true}` y no inicia ningún run. `GET .../webhook-test/{token}` lee
`state` (`listening`, `caught` o `expired`) y la `delivery` recibida.

Las claves internas y OAuth caducadas se conservan mientras un workflow, una evaluación, una mejora, una solicitud de autoría, una comprobación de skills, una generación de casos o un trabajo en cola o en ejecución las necesite. Al terminar, la limpieza habitual puede eliminarlas.

## Trabajar con tablas { #working-with-tables }

Los `values` de un registro van por id de columna; `GET /api/v1/tables/{id}` lista las
columnas. Toda escritura acepta un `Idempotency-Key`: un reintento con la misma clave y
el mismo cuerpo responde con el resultado de la primera escritura e
`Idempotent-Replayed: true` en lugar de escribir otra vez, y la misma clave con otro
cuerpo es `422`.

```bash
curl -X POST "$BASE/api/v1/tables/$TABLE_ID/records" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Organization-Id: $ORG_ID" \
  -H "Idempotency-Key: lead-ada-2026-09-29" \
  -H "Content-Type: application/json" \
  -d '{"external_id": "ada@example.com", "values": {"'"$EMAIL_COLUMN"'": "ada@example.com"}}'
```

`PATCH .../records/{record_id}` cambia algunas celdas y necesita la `expected_revision`
que leíste por última vez; una desfasada es `409 REVISION_CONFLICT`. `PUT
.../records/by-external-id/{external_id}` crea el registro o lo actualiza, con
`expected_revision` obligatoria cuando ya existe. `POST .../records/query` filtra, busca y
ordena página a página, y `POST .../records/count` indica cuántos registros coinciden
con los mismos filtros y la misma búsqueda, hasta 100.000.

Un workflow cuyo nodo trigger es **Table record** se ejecuta, una vez publicado,
por los registros de su tabla que se añaden, cambian o borran - según nombre su trigger. `GET .../triggers` enumera los workflows
que empiezan por una tabla, `PATCH .../triggers/{trigger_id}` con `{"is_active": false}`
pausa uno, y `GET .../triggers/{trigger_id}/admissions` lista lo que decidió sobre
cada registro. Consulta [Triggers](virtual-tables.md#triggers).

## Agents por A2A { #agents-over-a2a }

Un agent que su organización sirve por A2A responde JSON-RPC en
`POST /api/v1/a2a/{agent_id}`, con las mismas claves que `/run`; su agent card está
en `GET /api/v1/a2a/{agent_id}/.well-known/agent-card.json` y no necesita ninguna.
`PUT /api/v1/agents/{id}/a2a` con `{"enabled": true}` lo activa, para quien tenga
`agents:publish` sobre ese agent.

```bash
curl -X POST "$BASE/api/v1/a2a/$AGENT_ID" \
  -H "Authorization: Bearer $AGENTICOS_KEY" \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc": "2.0", "id": 1, "method": "message/send",
       "params": {"message": {"role": "user", "messageId": "m1",
                              "parts": [{"kind": "text", "text": "Review clause 7"}]}}}'
```

La respuesta es una `Task` cuyo id es el del run y cuyo `contextId` continúa la
conversación. `tasks/get` vuelve a leer una. Los [canales](channels.md#a2a) tienen
el resto.

Los agents remotos en los que delega esta organización se registran en
`/api/v1/external-agents`: `GET` los lista (`agents:view`); `POST` con una
`card_url`, un `slug` opcional y un `secret_id` opcional de una clave API lee la card
y lo registra, y `POST /{id}/refresh` la vuelve a leer; `DELETE /{id}` elimina uno
(`agents:edit` para los tres).

## Los servicios de ML { #the-ml-services }

Cuatro servicios de la plataforma responden por su cuenta, sin conversación y sin
un agent detrás: análisis de documentos, OCR, transcripción de voz y detección de
datos personales. Los controla `ml:invoke`, no `agents:run`, y
[Los servicios de ML](ml-services.md) es su referencia.

```bash
curl -X POST "$BASE/api/v1/ml/privacy/pii" \
  -H "Authorization: Bearer $AGENTICOS_KEY" \
  -H "Content-Type: application/json" \
  -d '{"text": "write to ada@example.com"}'
```

## Ejemplos paso a paso { #worked-examples }

Cada uno funciona con una clave de la organización en `$AGENTICOS_KEY` y el origen
de la API en `$BASE`. Crea la clave en **Settings → API** con los permisos que
nombra el ejemplo; la consola la muestra una vez.

**Sube un documento a una base de conocimiento y búscalo** — una clave con
`collections:view` y `collections:edit` (la plantilla _Knowledge ingest_). La
ingesta corre en segundo plano, así que una búsqueda justo después de subirlo puede
no encontrarlo todavía; `GET /api/v1/kb/$KB_ID/documents` muestra su estado, y
`GET /api/v1/kb/$KB_ID/ingestion` responde `complete` cuando ya no se procesa ninguno.

```bash
# Find the knowledge base, upload a file into it, and search it.
curl "$BASE/api/v1/kb" -H "Authorization: Bearer $AGENTICOS_KEY"

curl -X POST "$BASE/api/v1/kb/$KB_ID/documents" \
  -H "Authorization: Bearer $AGENTICOS_KEY" \
  -F "file=@policy.pdf"

curl -X POST "$BASE/api/v1/rag/search" \
  -H "Authorization: Bearer $AGENTICOS_KEY" \
  -H "Content-Type: application/json" \
  -d "{\"collection_name\": \"$COLLECTION_NAME\", \"query\": \"refund window\"}"
```

**Ejecuta un agent y consulta lo que costó** — `agents:run` y `runs:view`. La
lectura del run trae su estado, sus tokens y su coste.

```bash
RUN_ID=$(curl -s -X POST "$BASE/api/v1/agents/$AGENT_ID/run" \
  -H "Authorization: Bearer $AGENTICOS_KEY" \
  -H "Content-Type: application/json" \
  -d '{"prompt": "Summarise this week'"'"'s tickets"}' | jq -r .run_id)

curl "$BASE/api/v1/runs/$RUN_ID" -H "Authorization: Bearer $AGENTICOS_KEY"
```

**Invita a un miembro** — `members:manage`. La invitación se envía por correo; la
respuesta trae su token una vez, por si el correo del invitante no llega.

```bash
curl -X POST "$BASE/api/v1/orgs/$ORG_ID/invitations" \
  -H "Authorization: Bearer $AGENTICOS_KEY" \
  -H "Content-Type: application/json" \
  -d '{"email": "new.hire@example.com", "role": "member"}'
```

**Reintenta lo que chocó con el límite, y nada más.** Un `429` trae `Retry-After`;
cualquier otro rechazo es definitivo para esa petición, y un `401` significa que la
clave ya no existe — revocada, caducada o su emisor eliminado —, así que
reintentarlo solo gasta el límite.

```python
import time

import httpx


def call(client: httpx.Client, method: str, path: str, **kwargs) -> httpx.Response:
    for _ in range(5):
        response = client.request(method, path, **kwargs)
        if response.status_code != 429:
            response.raise_for_status()
            return response
        time.sleep(int(response.headers.get("Retry-After", "60")))
    response.raise_for_status()
    return response


client = httpx.Client(
    base_url="https://agenticos.example.com/api/v1",
    headers={"Authorization": f"Bearer {KEY}"},
)
print(call(client, "GET", "/me/permissions").json())
```

## Streaming { #streaming }

Dos endpoints WebSocket, para dos públicos.

- **`/api/v1/ws/agent`**: el autenticado que usa la consola. Un frame con
  `agent_id` ejecuta ese agent publicado; un frame sin él llega al asistente
  general. El `conversation_id` de un frame continúa esa conversación; `null`
  empieza una nueva, y omitir la clave continúa aquella en la que este socket
  escribió por última vez. Autentícate con el subprotocolo `access_token.<token>`, donde el token
  es un JWT de sesión. Una clave de API de la organización se rechaza aquí: un
  turno en este socket es una persona al teclado, con sus conexiones personales.
  Las integraciones ejecutan agents con `POST /api/v1/agents/{id}/run`.
- **`/api/v1/embed/{public_key}/ws`** — el público, detrás de un
  [embed](channels.md), para un visitante que no tiene cuenta.

Los dos emiten tokens según llegan (un agent con guardrail de salida transmite paso
a paso, consulta [Guardrails](reference/capabilities.md#guardrails)) y los dos
producen un run corriente, con la misma contabilidad que todo lo demás.

Un tercero, **`/api/v1/ws/events`**, solo escucha. Es como una consola abierta
[se mantiene al día con los cambios hechos en otro lugar](console.md#changes-made-elsewhere):
autenticado igual, con la organización en `?organization_id=`, envía un frame JSON
por cada escritura correcta a través de la API pública en esa organización —
`resource`, `id`, `action` (`created`, `updated` o `deleted`), `surface`
(`console`, `api_key`, `mcp` o `assistant`) y quién la hizo — y solo sobre filas
que quien llama puede leer. Los cambios que nadie escribió llegan igual: `run`
para un run que pasa por sus estados, y `system` para el trabajo programado de
la propia plataforma, como un pase de agrupación de lagunas de conocimiento.

## Llamadas de voz { #voice-calls }

Una [llamada de voz](voice.md) tiene un socket propio, porque una llamada no es
un bucle de turnos: **`/api/v1/ws/voice`** para un miembro, y
**`/api/v1/embed/{public_key}/voice/ws`** para un visitante en un widget o una
página alojada ([admisión](channels.md#the-call-socket)). Los dos hablan los
mismos frames, definidos en `backend/app/schemas/voice.py`.

El socket de la consola se autentica igual que `/ws/agent`: el token como una
entrada `access_token.<JWT>` de `Sec-WebSocket-Protocol` (o la cookie del mismo
origen), nunca en la query string, y la organización como `?organization_id=`.
Se cierra con `4001` sin una sesión válida y con `4003` cuando quien llama no es
miembro o se autentica con una clave API de la organización: una llamada es una
persona ante el micrófono, como un turno de chat es una persona ante el teclado.

El socket del embed se cierra con `4029` al pasar un rate limit y con
`4003` ante cualquier rechazo relativo al embed. Cada latido vuelve a comprobar
la sesión, así que una llamada no sobrevive a un cierre de sesión.

**El cliente envía** frames JSON, y a través del relay también audio binario:

| Frame | Campos | Cuándo |
| --- | --- | --- |
| `start` | `agent_id`, `conversation_id`, `sdp_offer` (WebRTC), `resume_of` y `resume_token` (una reconexión), `context` (las variables de un embed) | Primero, en 10 segundos como mucho |
| `approval` | `id`, `decision` (`approve` o `deny`) | Al decidir una aprobación que la llamada está esperando |
| `mute` | `muted` | El relay: el micrófono silenciado |
| `played` | `bytes` | El relay: cuánto audio del agent se ha reproducido |
| `end` | --- | Colgar |
| _binario_ | PCM de 16 bits a la frecuencia de entrada del modelo | El relay: el audio de quien llama |

**El servidor envía:**

| Frame | Campos | Significa |
| --- | --- | --- |
| `answer` | `sdp` | WebRTC: la respuesta del provider para la conexión peer del navegador |
| `ready` | `call_id`, `run_id`, `conversation_id`, `transport`, `input_sample_rate`, `output_sample_rate`, `cap_seconds`, `resume_token` | La llamada está establecida. `resume_token` se envía solo aquí, solo a quien llama; una reconexión lo devuelve |
| `state` | `state`: `connecting`, `listening`, `user_speaking`, `thinking`, `agent_speaking`, `interrupted`, `tool_running`, `awaiting_approval` | Quién habla, o qué está haciendo el agent |
| `caption` | `role`, `turn_id`, `part`, y uno de `delta` (añadir), `text` (sustituir por el texto revisado hasta ese momento) o `final` | Un subtítulo en vivo |
| `turn_saved` | `message` | Un turno terminado, como el mensaje con el que se guardó; sustituye a los subtítulos que llevan su `turn_id` |
| `tool` | `name`, `status` (`running` o `done`) | Una herramienta que está ejecutando el agent |
| `approval_required` | `id`, `tool`, `args`, `said`, `timeout_seconds` | Una aprobación para la persona de la llamada: los argumentos exactos y lo que se le oyó decir |
| `approval_unavailable` | `tool`, `args` | Una llamada a herramienta que quien llama no puede aprobar por voz |
| `approval_settled` | `id`, `outcome` (`approved`, `denied` o `expired`) | Cómo terminó una aprobación |
| `notice` | `kind`, `message` (opcional) | Algo que decir con palabras: un guardrail que salta, un límite que se alcanza |
| `limit` | `seconds_left` | El tiempo de la llamada casi se ha agotado |
| `clear_playback` | --- | El relay: descartar el audio del agent en cola |
| `ended` | `reason`, `message` | La llamada ha terminado |
| _binario_ | PCM de 16 bits a la frecuencia de salida del modelo | El relay: el audio del agent |

**A un visitante de un widget o de una página alojada se le dice menos.** Su
`ready` no incluye `run_id`; `cap_seconds` es el límite de la llamada - la
llamada más larga del agent o lo que queda de una llamada que se reanuda. Los
frames de herramientas siguen los interruptores
`show_tool_steps` y `show_tool_results` del embed, como los de una respuesta
escrita. Sin pasos de herramientas no se envía ningún frame `tool` y
`tool_running` llega como `thinking`. Sin resultados de herramientas,
`approval_unavailable` llega con `args` vacíos. El `turn_saved` de un
visitante lleva solo el `id`, `role`, `content`, `interrupted` y `turn_id` del
mensaje, sean cuales sean los interruptores: nunca los ids de su run, de su
agent o de su versión, ni su coste ni sus llamadas a herramientas.

**Una reconexión demuestra que la llamada es suya.** Un `start` con `resume_of`
debe llevar también el `resume_token` del `ready` de esa conexión. Sin él, o
con uno incorrecto, la reconexión se rechaza como `resume_refused` y la llamada
que nombra no se toca. El servidor guarda solo un hash del token. Una llamada
que ya consta de 20 conexiones no se reanuda más: su siguiente reconexión
también se rechaza como `resume_refused`.

Un socket que no envía `start` en 10 segundos recibe `ended` con `no_start`.
Una llamada que no va a empezar responde con `ended` y un `reason` estable:
`no_agent`, `forbidden`, `not_configured`, `bad_offer`, `data_channel`,
`resume_refused`, `call_limit`, `not_priced`, `budget`, `busy` o `line_busy`,
con un `message` que se puede mostrar. `busy` solo llega después de que una
llamada que la misma persona acaba de colgar haya tenido hasta cuatro segundos
para terminar. Un inicio que falla por cualquier otro motivo responde con `ended` y
`error`.

Un visitante rechazado como `not_configured`, `not_priced` o `budget`, o cuya
llamada termina como `budget`, recibe en su lugar `unavailable` con el mensaje "Calls are not available right
now.": el código y el mensaje completo son cosa del operador del agent. Una llamada a una conversación archivada se rechaza como
`forbidden`, igual que un mensaje escrito en ella.

Una llamada que se llegó a mantener termina con `user`, `time_limit`, `budget`,
`disconnected`, `revoked`, `guardrail`, `shutdown` o `error`; con `time_limit`
cuando alcanzó la llamada más larga del agent. La llamada de un visitante termina con
`revoked` cuando su embed se pausa, se le desactivan las llamadas o se apunta a
otro agent. Ningún frame lleva nunca una credencial del provider.

La acompañan cinco rutas HTTP:

| Ruta | Control | Responde |
| --- | --- | --- |
| `GET /api/v1/agents/{agent_id}/voice` | `agents:run` sobre ese agent, grant incluido; `404` en caso contrario | Si una llamada empezaría, por qué no (`no_voice`, `not_offered` o `no_key`), el transporte y la llamada más larga |
| `POST /api/v1/agents/{agent_id}/voice/preview` | `agents:edit` sobre ese agent, grant incluido; `404` en caso contrario | La voz del borrador de la sección Voice diciendo una frase fija, como `audio/wav`. En caché por voz e idioma; `RATE_LIMIT_VOICE_PREVIEW_PER_MINUTE` por persona |
| `GET /api/v1/providers/realtime-models` | `agents:view` | El catálogo en tiempo real del que elige la sección Voice |
| `GET /api/v1/voice/usage?start=…&end=…` | `runs:view` | Segundos de llamada y llamadas de las llamadas iniciadas en `start` o después y antes de `end`, por agent (las llamadas de un agent eliminado como una sola fila sin id ni nombre). Un `end` que no sea posterior a `start` se rechaza con `422` |
| `GET /api/v1/runs?modality=voice` | `runs:view` | Solo llamadas (`text` para solo runs escritos); una llamada que se reconectó es una fila que lleva `voice_chain`, con todas las conexiones sumadas |

Una aprobación que pertenece a una llamada en curso se decide en la llamada:
`POST /api/v1/approvals/{id}` la rechaza con `400`.

## Errores { #errors }

Un único sobre, en todas partes:

```json
{
  "error": {
    "code": "NOT_FOUND",
    "message": "Agent not found",
    "details": { "agent_id": "..." }
  }
}
```

`details` lleva valores y no filas, así que nombra el campo que explica un rechazo
y nunca un registro de la base de datos. Cuando un rechazo trata sobre algo que
envió el llamante, `details.fields` es una lista de `{field, message}` — que es lo
que permite a un formulario marcar el campo en lugar de mostrar una frase que
alguien tiene que buscar releyendo la página.

Un `401` lleva `WWW-Authenticate: Bearer`. Una lectura entre inquilinos responde
`404`, no `403`, por el motivo de arriba. Un `403` con `STEP_UP_REQUIRED` pide a la
persona que [confirme que es ella](#confirming-its-you) y lo intente de nuevo.

**Un run que empezó y luego falló se nombra a sí mismo.** `POST /agents/{id}/run`
responde `502` con `MODEL_CALL_FAILED` cuando el proveedor del modelo rechazó la
solicitud o no la completó - también cada modelo de una cadena de fallback - y
`500` con `RUN_FAILED` ante cualquier otro fallo una vez empezado el run. Ambas
llevan `details.run_id` y `details.status`, y `details.conversation_id` cuando el
run escribió en una conversación, para que un reintento continúe ese hilo en vez
de abrir otro; y
`message` dice el porqué con las palabras de la plataforma, no con la respuesta
cruda del proveedor. El run queda registrado como fallido con lo que gastó, así
que `GET /api/v1/runs/{run_id}` lo lee; enviar la solicitud de nuevo inicia un
run nuevo.

## Reintentos, idempotencia y revisiones { #retries-idempotency-and-revisions }

v1 no tiene precondiciones de revisión: ni `ETag` ni `If-Match`. Una escritura
se aplica cuando llega, y gana la última. `Idempotency-Key` se respeta en una
ruta, el run asíncrono.

- **`GET`, `PUT` y `DELETE` se pueden repetir sin riesgo.** Leer dos veces lee
  dos veces; borrar lo que ya no está responde `404`, que un reintento puede dar
  por hecho.
- **`PATCH` se puede repetir con el mismo cuerpo**, y solo entonces: dos clientes
  que cambian un campo se sobrescriben en lugar de entrar en conflicto.
- **`POST` no.** Un `POST /agents/{id}/run` repetido inicia un segundo run y se
  factura como tal; una creación repetida hace una segunda fila. Tras un timeout
  o una conexión cortada, mira antes de reintentar:
  `GET /api/v1/runs?agent_id=…&surface=api` lista los runs del más reciente al
  más antiguo, y una lectura de la lista encuentra la fila que el primer intento
  sí creó.
- **Un run asíncrono sí lo es, con un `Idempotency-Key`.** Envía
  `Prefer: respond-async` y una clave que elijas, de 255 caracteres como mucho,
  y un reintento con la misma clave y el mismo cuerpo responde la misma petición
  de run, esté en el estado que esté. La misma clave con otro cuerpo es un `409`,
  nunca un segundo run. Las claves son por organización. Una llamada síncrona con
  esa cabecera se rechaza con un `400` en vez de dejar creer que reintentar es
  seguro.
- **`429` es el único rechazo que se reintenta**, tras el `Retry-After` que
  lleva. Cualquier otro `4xx` es definitivo para esa petición.

## Convenciones { #conventions }

|  |  |
| --- | --- |
| Prefijo | `/api/v1` |
| Crear | `POST`, `201` |
| Actualización parcial | `PATCH` |
| Borrar | `DELETE`, `204`, sin cuerpo |
| Paginación | parámetros de consulta `skip` (≥ 0) y `limit` (1–100); las respuestas de lista llevan `items` y `total` |
| Rutas | kebab-case |

## Estabilidad, con franqueza { #stability-honestly }

**La API pública tiene una promesa de compatibilidad escrita; el resto de
`/api/v1` no.** Las rutas que puede llamar una clave de API están en su propio
documento OpenAPI en **`/api/v1/public/openapi.json`**, servido en todos los
entornos. Dentro de v1, un cambio en una de ellas es aditivo — una ruta nueva, un
campo opcional nuevo, un campo de respuesta o un valor de enum nuevos —, y un
cliente debe ignorar los campos de respuesta que no conozca. Quitar o renombrar algo
solo ocurre después de marcarlo como `deprecated` en ese documento durante al menos
90 días y listarlo en las [notas de versión](release-notes.md); un cambio que no se
pueda hacer así va a `/api/v2`, junto a v1.

La consola muestra el mismo documento como una página: **Settings → API → API reference** lista cada endpoint con sus parámetros, cuerpo, respuestas y una llamada `curl` lista para copiar.

El primer cambio de nombre bajo esa regla son las aplicaciones (#2071): lo que eran
artefactos se sirve en `/api/v1/apps` y `/api/v1/public/apps`, y las rutas antiguas
`/api/v1/artifacts` y `/api/v1/public/artifacts` responden igual, marcadas como
`deprecated`, hasta que pasen los 90 días. Los nombres de los permisos
(`artifacts:view`, `artifacts:edit`), los de las herramientas y las direcciones
desde las que se sirve una página publicada conservan su nombre.

Las rutas propias de la consola no tienen esa promesa y cambian con la consola; una
clave no puede llamarlas. Todavía no hay biblioteca cliente.

Lo que la API pública todavía no hace, para que nadie construya un cliente
encima:

- **Virtual Tables** no están en ella; leer y escribir una tabla con una clave es
  [#1795](https://github.com/vstorm-co/agenticos/issues/1795).
- **Sin streaming para una clave.** El socket del chat solo acepta la sesión de
  una persona.
- **Sin claves de idempotencia ni revisiones**, como arriba.

El [spec del agent](reference/spec.md) tiene su propia promesa: está versionado y
solo avanza.

## Recapitulación { #recap }

- **`/docs`** en el despliegue es la referencia generada; está desactivada en
  producción por diseño.
- Tres formas de entrar: **una clave de API de la organización, un JWT o la
  cookie de la consola**.
- Una clave lleva la autoridad de su emisor **limitada a sus permisos y al rol
  actual del emisor**, se muestra una vez y solo funciona en la API pública.
- **Una clave actúa en su propia organización; una sesión lee
  `X-Organization-Id`** y sin ella vuelve a la organización por defecto, la
  personal o la única. La equivocada parece un recurso inexistente.
- Ejecutar un agent por HTTP usa el **mismo runner** — budget, aprobación y
  auditoría se aplican igual.
- Un script consigue su propia clave **sin navegador** — iniciar sesión, emitir,
  revocar — y `examples/public-api.sh` hace todo ese recorrido.
- **Solo vale la pena reintentar un `429`**; un `POST` no es idempotente, así que
  mira antes de repetirlo, salvo un run asíncrono enviado con `Idempotency-Key`.
- **`Prefer: respond-async`** convierte un run en un `202` y una petición de run
  que consultar, así que un run largo no mantiene una conexión abierta.
- **La API pública está en `/api/v1/public/openapi.json`** y dentro de v1 solo
  cambia de forma aditiva, con 90 días de deprecación; todavía no hay SDK.

Los skills cuya carga exige aprobación deben aprobarse de nuevo en cada turno; las cargas históricas nunca omiten ese control.
