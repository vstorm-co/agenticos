---
source_sha: "f5ada597e572"
---

# Seguridad { #security }

Esta página es lo que se entrega a una revisión de seguridad con forma de HIPAA o
SOC 2: las fronteras de confianza, qué datos salen del deployment y hacia quién,
qué se cifra y dónde, y una matriz de controles que nombra — para cada control —
el mecanismo de este código que lo satisface y el test que lo sostiene.

Describe lo que **hay**, no lo que estaría bien tener. Una fila sin mecanismo lo
dice y enlaza la issue que lo construiría. Para cómo informar de una
vulnerabilidad y la lista de endurecimiento para producción, consulta
[`SECURITY.md`](https://github.com/vstorm-co/agenticos/blob/main/SECURITY.md) en
la raíz del repositorio; esta página es todo lo demás, en una sola copia.

Dos páginas vecinas responden a las preguntas que una revisión hace a
continuación y no se repiten aquí: [Protección de datos](data-protection.md) para
dónde viven los datos personales, qué alcanza realmente un borrado y qué huecos
siguen abiertos, y [Licencias](licenses.md) para cada componente de terceros que
envían las imágenes.

## Modelo de amenazas { #threat-model }

La plataforma es autoalojada y multi-tenant. La suposición de diseño es que la
infraestructura del operador es de confianza y que cada petición que entra en
ella no lo es, así que las fronteras que importan son las que una petición cruza
de camino a los datos.

| Frontera | Qué la cruza | ¿De confianza al otro lado? |
|---|---|---|
| Navegador → BFF (los route handlers de Next.js) | Una cookie de sesión, la cabecera de organización, la entrada del formulario | No — pero el BFF no verifica la cookie: lee el `agenticos_access_token` `httpOnly` y lo reenvía como cabecera bearer (`frontend/src/lib/platform-proxy.ts`). Es una frontera que reenvía una credencial; la verificación es trabajo de la API |
| BFF → API (FastAPI) | Un JWT ligado a una sesión en la base de datos, la cabecera `X-Organization-Id` | No — el token se verifica en cada petición, la sesión se comprueba por si fue revocada y la organización se resuelve desde el token |
| API → PostgreSQL / Redis | Consultas y lecturas de caché, sobre TLS cuando está configurado | Sí — el almacén es del operador; lo que protege en reposo está bajo «Qué se cifra y dónde» |
| API / worker → proveedores de modelos, canales, servidores MCP, proveedores de búsqueda, Logfire | Prompts, llamadas a herramientas, consultas, respuestas, trazas | No — son terceros; lo que les llega es una decisión por agent, salvo el tracing a nivel de deployment (abajo) |
| Navegador ↔ proveedor realtime (una [llamada de voz](voice.md) sobre WebRTC) | El audio del micrófono de quien llama y la respuesta hablada del agent | No — el navegador no tiene ninguna credencial del proveedor: el servidor responde a su oferta SDP, una oferta que abre un canal de datos se rechaza y nunca se emite un client secret. Las herramientas, las aprobaciones y las transcripciones corren en el sideband del servidor |
| Worker → conectores (Google Drive, S3, …) | Credenciales desselladas del vault, documentos descargados | No — la credencial de un conector es un secreto del vault referenciado por id |
| Un visual o una app → la consola | Una petición para abrir un enlace o para enviar un mensaje de seguimiento en nombre de la persona | No — la página es script escrito por el modelo que puede haber leído contenido hostil. Un enlace se abre y un seguimiento se envía solo después de que una persona lo lea y haga clic, en el propio DOM de la consola; un seguimiento sin interacción del usuario detrás se descarta |
| Los miembros de una sala → un agent al que preguntó uno de ellos ([salas](#rooms)) | Sus mensajes en la sala, que el modelo lee como contexto | No — las palabras de otro miembro se citan bajo su nombre y nunca se toman como instrucciones; el run actúa con la autoridad de la persona que preguntó |
| Worker → sitios web públicos (el conector `web`) | Peticiones GET de páginas, sitemaps y robots.txt; sin credencial | No — la URL de inicio la escribe un tenant y cada enlace posterior lo elige el sitio, así que cada petición y cada redirección pasan la comprobación SSRF, se conectan a la dirección comprobada (`app/core/pinned_http.py`) y se quedan en un único host. Una URL inicial en un host que el operador listó en `OUTBOUND_PRIVATE_ALLOWLIST` puede alcanzar ese host de la lista; una URL inicial pública nunca |

La autoridad dentro de un tenant nunca es un nombre de rol en una ruta: es una
fila de membresía más el catálogo de permisos (`app/core/permissions.py`),
resuelto por recurso. Dos llamantes con el mismo rol pueden alcanzar filas
distintas, porque un grant sobre un recurso amplía lo que el rol permite sin
ascender al miembro.

Un bot de WhatsApp puede responder a cualquiera que escriba a su [línea pública](channels.md#whatsapp-public-line). El desconocido actúa como agente con sus permisos publicados y conexiones de organización vinculadas explícitamente. No usa cuentas personales, operaciones de tablas del MCP de plataforma ni publicación de páginas.

Abrir, vincular, cambiar el entorno o reanudar la línea requiere un límite de gasto. Los clientes reciben una negativa neutra sin detalles de configuración. Revisa cada capability activada y herramienta MCP de organización antes de abrirla.

Solo se pueden conservar teléfonos de clientes de la línea pública; el número completo requiere `channels:manage` y no aparece en las trazas de petición. Véase [Protección de datos](data-protection.md#whatsapp-customers).


## Qué sale del deployment { #what-leaves-the-deployment }

Aparte del [diagnóstico del deployment](configuration.md#diagnostics), que está
activado por defecto, cada llamada saliente es una que el deployment configuró, y
cada una es una frontera por la que preguntará la revisión de un cliente.

| Hacia | Qué | Cuándo |
|---|---|---|
| El proveedor de modelos configurado | El prompt, la salida del modelo, los argumentos y resultados de las herramientas | Cada run — salvo que el modelo corra en la infraestructura del propio operador, en cuyo caso no sale nada |
| El canal configurado (Slack, Teams, Telegram, Mattermost, Discord, WhatsApp, Feishu / Lark) | Las respuestas generadas por el agent — texto, imágenes y adjuntos; las de WhatsApp van a `graph.facebook.com`, las de un bot de Feishu o Lark a `open.feishu.cn` o `open.larksuite.com` según su edición, y AgenticOS guarda de un remitente solo el ID business-scoped, el nombre de perfil y el número enmascarado, nunca un ID de mensaje ni un número de teléfono en un log | Siempre que un agent esté expuesto por ese canal; cada `send_message` publica en el proveedor (`app/services/channels/`) |
| Logfire | Trazas, que llevan prompts y salidas salvo que el agent diga otra cosa | Dos caminos independientes. Un token de observabilidad por agent traza ese agent, y su modo `content` decide cuánto lleva el span - `none` lo reduce a tiempo, tokens, coste y nombres de herramienta (#1413). Un `LOGFIRE_TOKEN` a nivel de deployment instrumenta **todos** los runs, tanto en la API como en el worker (`app/core/logfire_setup.py`), así que con él puesto sale el contenido de todo agent que no haya pedido `none`; el que sí lo pidió queda fijado a una instrumentación sin contenido también en ese tracer (`suppress_content`), de modo que el modo se sostiene en ambos caminos, y un especialista de ese agent lo hereda - escrito inline o inventado a mitad del run. Un hueco que no cubre: una fijación que falla, que se registra y se deja. Ninguno de los dos caminos está activo por defecto. No hay término medio filtrado a propósito - una exportación parcialmente depurada es una garantía que nadie puede auditar ([#1616](https://github.com/vstorm-co/agenticos/issues/1616)) |
| Servidores MCP | Llamadas a herramientas y sus argumentos | Solo para las herramientas a las que el agent está ligado |
| Un proveedor de búsqueda web (Tavily, DuckDuckGo) | La consulta de búsqueda | Solo cuando se concede la capability de búsqueda |
| Un proveedor de embeddings | El texto del documento, en la ingesta | Solo para una base de conocimiento cuyo proveedor sea remoto |
| El servidor de teselas que nombra `VISUAL_MAP_TILES` | Desde este despliegue, nunca desde una página: las coordenadas de cada tesela que muestra un mapa y que aún no está en caché | Solo cuando el ajuste está activo y alguien abre un mapa. Una página envía al despliegue tres números, cada uno comprobado contra su zoom; la dirección y la clave del servidor se quedan en el servidor ([Apps](artifacts.md#how-the-page-is-isolated)) |
| Un proveedor de voz realtime (OpenAI, Azure OpenAI, Google, xAI) | Durante una [llamada de voz](voice.md): el audio de quien llama, las instrucciones del agent, las definiciones y los resultados de las herramientas, y los turnos anteriores de la conversación como texto cuando una llamada empieza o se reconecta | Solo para un agent cuya sección Voice nombra ese proveedor, mientras haya una llamada abierta. Aquí no se guarda audio; lo que conserva el proveedor lo rige tu acuerdo con él |
| Un proveedor de speech-to-text | Una grabación: una nota de voz de un canal, un dictado en `/chat`, o la de un visitante en una página alojada o un widget en `server` | Cada vez que se transcribe una. El dictado de un visitante es anónimo y queda fuera de todo budget de modelo, así que lo que lo limita es el rate limit del enlace por el dictado más largo. Por defecto un dictado es PCM en crudo cuyas muestras se cuentan y que se rechaza por encima del límite antes de enviarlo, así que ese límite es exacto; un despliegue que [acepta audio comprimido](deployment.md#what-a-dictation-may-be-uploaded-as) lee la duración de la cabecera del archivo, que un archivo hecho a mano puede declarar por debajo - [canales](channels.md#dictation-on-a-widget-or-a-hosted-page) calcula el peor caso en ambos casos. Con `browser`, el navegador del visitante envía el audio a su propio fabricante en su lugar, y nada pasa por aquí |
| El colector de diagnóstico | La versión, el estado de la base de datos y del worker, recuentos de uso aproximados, recuentos de runs, jobs e ingestas fallidos por categoría cerrada y una señal de actividad seudónima; nunca prompts, conversaciones, nombres de archivo, nombres de cuenta, correos electrónicos, claves de provider ni mensajes de excepción | Cada hora desde el worker y, desde cada navegador o app, mientras alguien está activo; se desactiva con `DIAGNOSTICS_ENABLED=false`, o se envía a un colector que ejecutes tú con `DIAGNOSTICS_COLLECTOR_URL` ([configuración](configuration.md#diagnostics)) |

## Qué se cifra y dónde { #what-is-encrypted-where }

Hay un mecanismo de cifrado a nivel de aplicación, y es deliberadamente el único:
el vault (`app/core/vault.py`). Salvo el almacén nativo de suscripciones descrito abajo, cada **credencial de conector y de API** en reposo
está sellada en un sobre por propietario cuya clave de envoltura se deriva, por
HKDF, de la organización (o el usuario) a la que pertenece — de modo que un texto
cifrado copiado a la fila de otra organización no se puede desellar. La clave
maestra es rotable sin volver a cifrar los payloads.

Las cuentas de suscripción de CLIProxyAPI son una excepción a la regla de Vault aprobada por el mantenedor. El almacén nativo en `subscription_accounts` conserva tokens del proveedor, estado de cuentas, diarios de renovación, `keys.json` y `config.yaml`. El binario gestiona inicio de sesión, renovación y recuperación; guardar en Vault solo al apagar podría perder tokens rotados o recibos de renovación tras un fallo. Un adaptador completo de Vault debe cubrir todas las mutaciones persistentes y el diario antes de sustituir este almacén.

Los directorios usan `0700` y los archivos de configuración y claves `0600`; los procesos se aíslan por organización, persona y generación de membresía y escuchan en loopback. Esto no cifra el volumen ni sus copias de seguridad, no vincula criptográficamente los archivos a su propietario ni participa en la rotación de claves de Vault. Protege todo el volumen como credenciales y cifra almacenamiento y copias según tus requisitos. Las demás claves de modelos y credenciales de conectores siguen usando Vault. [Vault](secrets.es.md#native-subscription-store).

No todo lo que la plataforma almacena es una credencial del vault, y esto se dice
sin rodeos porque una revisión lo va a encontrar:

- **Tokens bearer de vida corta** — invitaciones a organizaciones
  (`OrganizationInvitation.token`), solicitudes de vinculación de canal
  (`ChannelLinkRequest.token`) y enlaces de conversación compartida
  (`ConversationShare.share_token`) — son columnas `String(64)` aleatorias
  buscadas por igualdad, no selladas en el vault. Quien tiene el valor puede
  usarlo, así que los protege la caducidad y el uso único, no el cifrado. Los
  refresh tokens de sesión son la excepción que sí se hashea en reposo
  (`sessions.refresh_token_hash`).
- **Los tokens de prueba de embeddings** - la prueba de que un Test pasó, que presenta un guardado - son
  JWT firmados (HS256 con `SECRET_KEY`), válidos 10 minutos y ligados a los valores exactos probados. No
  son credenciales: la autenticación con token de acceso rechaza cualquier token cuyo tipo no sea `access`,
  así que ninguno puede iniciar sesión a nadie. Una fila de conexión guarda el id de un secreto del vault,
  nunca su valor, y las entradas de auditoría de una conexión o de un cambio de embeddings no contienen
  clave, token ni query string de URL.

- **Los archivos subidos y los del chat** están donde los ponga
  `FILE_STORAGE_BACKEND` (`app/services/file_storage.py`). Con `local`, el valor
  por defecto, eso es en claro en el sistema de archivos del contenedor de la
  API, protegido solo por el cifrado del volumen. Con `s3` son objetos en un
  bucket que nombra el despliegue, y lo que pide cada escritura lo decide
  `FILE_STORAGE_S3_ENCRYPTION`: `sse-s3` por defecto o `sse-kms` bajo una
  clave que controla el cliente — o `none`, que no envía ninguna cabecera de
  cifrado y existe para un almacén compatible con S3 sin KMS detrás. Con `none`
  los objetos están tan cifrados como los cifre ese almacén, y nada más.
  `agenticos cmd doctor` indica en qué backend está un despliegue en marcha.
- **Los cuerpos de los mensajes, `rag_documents` y sus vectores, y los workspaces
  del sandbox** se guardan como columnas en texto plano, filas de pgvector y
  archivos del workspace. El vault sella credenciales, no contenido; la
  protección en reposo de esto es a nivel de disco.

El backend S3 es una elección del momento del despliegue y no migra lo que el
local ya tiene; los ajustes están en la
[configuración](configuration.md#uploaded-files-at-rest) y el razonamiento en
[procesamiento de archivos](file-processing.md#storage).

## Qué se guarda sobre una persona, y qué ocurre con ello { #what-is-held-about-one-person-and-what-happens-to-it }

El art. 15 del RGPD pregunta qué guardas sobre alguien y el art. 17 pide
retirarlo. A ambos responde esta tabla, a propósito: un inventario que enumera
una tabla para la exportación y la olvida para el borrado es peor que ninguno,
porque se lee como completo.

La línea que traza es **sobre** alguien frente a **creado por** alguien. Lo que
es sobre una persona se va con ella; lo que creó para la organización — un agent
sobre el que trabaja el equipo, una base de conocimiento, una credencial
guardada — se traspasa, porque borrar la cuenta de un colega no puede borrar el
agent del que depende el equipo.

| Tabla | Al borrar | En la exportación | Por qué |
|---|---|---|---|
| `users` | Se borra | El perfil, sin el hash de la contraseña | La cuenta misma |
| `conversations`, `messages`, `tool_calls` | Cascada, salvo los chats de un proyecto, que se quedan con el equipo | Los hilos que iniciaron, con cada turno; en el chat de un proyecto, dondequiera que escribieron, solo sus turnos y las respuestas a ellos | Suyos, y una transcripción sin un turno de cada dos no responde a nada. El chat de un proyecto es de varias personas, y los turnos de los demás miembros son suyos |
| `chat_files` | Cascada; los bytes se desvinculan tras el commit | No se enumera | La fila cascadea desde el mensaje y el fichero en disco no, así que las rutas se recogen antes del borrado y se desvinculan tras su commit; de otro modo los bytes sobreviven a la petición que pedía quitarlos: inalcanzables para nada y borrados por nadie. La transcripción del export nombra el adjunto; los bytes se descargan mientras la cuenta exista, no se empaquetan dentro |
| `message_ratings` | Cascada | Sí | Una opinión que expresaron |
| `sessions` | Cascada | Dispositivo, dirección y horas — nunca la credencial, que es un hash | Dónde iniciaron sesión |
| `browser_profiles` | Las referencias a padres pasan a `NULL`; queda un registro reintentable hasta borrar el perfil remoto cifrado | Sin clave de cifrado ni estado de autenticación del navegador | Las claves privadas siguen ligadas a la persona y al ámbito lógico originales; borrar al propietario no las transfiere al equipo |
| `api_keys`, `oauth_grants` | Cascada, junto con los códigos y tokens por los que se canjeó un consentimiento | Las claves que emitieron y los clientes a los que dejaron actuar en su nombre: nombre, prefijo, permisos y fechas — nunca una clave, un hash ni un token | Una credencial que actúa en su nombre es suya para verla; las claves propias del asistente que la plataforma emite por ejecución no se listan |
| `conversation_favourites`, `dashboard_layouts`, `dashboard_presets`, `user_slash_commands` | Cascada | Disposiciones y atajos | Ajustes personales, sin sentido para nadie más |
| `user_statuses` | Cascada | Sí | Un estado que fijaron sobre sí mismos |
| `agent_memory_files` (`owner_key = person:<id>`) | **Purgado explícitamente**, bajo un bloqueo que también toma una escritura concurrente | Sí | Una clave de texto sin clave foránea: nada cascadeaba, así que cada nota sobrevivía a la cuenta — y una ejecución que escribiera durante el borrado la habría recreado |
| `agent_workspaces` (`scope = user`) | **Purgado explícitamente** | No | `owner_ref` es texto por la misma razón que `owner_key`, así que ninguna cascada lo sigue, y un workspace respaldado por estado guarda los propios ficheros |
| `organization_members` | Cascada | A qué organizaciones pertenece, como qué y desde cuándo | Una fila que la nombra directamente y que un administrador ya ve |
| `channel_identities` | **Purgado explícitamente** | Sí | `SET NULL` dejaba la fila con un id de Slack, un nombre de usuario y un nombre visible de alguien que ya no está, vinculada a nadie |
| `oidc_usernames` | `SET NULL` — el nombre de usuario se conserva, sin cuenta | El nombre de usuario que tiene la cuenta | Un homeserver mantiene `@ada` con quien se registró como `ada`, así que un nombre liberado por un borrado vincularía a esa cuenta de Matrix la siguiente cuenta que el proveedor llame `ada`. Solo se registra mientras `MATRIX_OIDC_HOMESERVERS` esté definido |
| `agent_runs` | `SET NULL` — se conservan | Runs que iniciaron y lo que costó cada uno | El gasto es el registro de la organización; un run anónimo sigue contando para el mes |
| `agents`, `knowledge_bases`, `skills`, `contexts`, `agent_triggers`, `agent_environments`, `agent_exposures`, `service_connections` | `SET NULL` — se conservan | No | Creados *para la organización*. Quitarlos se llevaría el trabajo del equipo con la persona |
| `organization_secrets` | `SET NULL`, y un secreto privado asciende a la organización | No | Una credencial sobre la que corre la organización. El ascenso es lo que impide que un secreto sin dueño bloquee el borrado |
| `organizations` | La org personal se borra; una compartida que crearon pasa a otro propietario | No | Nadie puede quedarse con una organización sin propietario |
| `resource_grants` | Cascada en quien lo recibe; `SET NULL` en quien lo concedió | No | Un permiso *para* ellos es suyo; uno que *concedieron* es el registro de la organización de quién puede qué |
| `app_admin_audit_logs` | **Se conservan**, con el id del actor | **No** | El registro de la organización de lo que se hizo en ella. Una entrada que nombra una cuenta borrada es honesta; una con el actor retirado es peor que inútil, y no es de la persona para llevársela |
| `embed_visitors` | Sin tocar | No | Un visitante es una clave de navegador, nunca una cuenta — aquí no hay nada sobre una persona con login |

!!! warning "Lo que el borrado no alcanza — y lo dice la documentación, no el despliegue al descubrirlo"

    **Recuerdos en una integración de mem0 eliminada.** Un despliegue que usaba mem0 (eliminado en #2090) puede conservar esos recuerdos en el servicio externo. La actualización se detiene si quedan vínculos antiguos y conserva endpoints y asignaciones de credenciales hasta que el operador verifique el borrado externo y retire explícitamente los vínculos. No borra credenciales del vault ni borra/importa datos remotos. Olvidar a una persona o vaciar un agente aquí ya no alcanza ese servicio. Revisa claves del vault sin uso, revoca las credenciales retiradas del proveedor y trata los recuerdos externos por separado. Consulta la [lista de actualización](deploy.md#native-memory-upgrade).

    **Los nombres de usuario del proveedor de identidad.** El nombre de usuario
    de una persona borrada queda en `oidc_usernames`, sin cuenta, para que nunca
    vincule a otra persona con su cuenta de Matrix. Solo se registra mientras
    `MATRIX_OIDC_HOMESERVERS` está definido, y se conserva después de vaciarlo.

    **Las copias de seguridad.** Un borrado quita filas de la base de datos viva.
    El calendario de copias que ejecute un despliegue las conserva hasta su
    rotación, y ningún borrado a nivel de aplicación cambia eso.

    **La retención propia de un proveedor de modelos.** Lo que se envió para
    responder a un turno queda sujeto a la política del proveedor, que cubre
    [modelos](models.md) y que este despliegue no controla.

### Autoservicio, y qué añade un administrador { #self-service-and-what-an-administrator-adds }

Una persona no necesita un administrador para los casos ordinarios.
`GET /me/data/export` es toda la tabla anterior en un documento JSON, limitado por
hora y registrado en el rastro de auditoría — también cuando alguien se exporta a
sí mismo, porque una exportación tiene la forma de una fuga cuando quien llama no
es quien dice ser.

Se arma y se serializa entero, así que está acotado:
`PERSONAL_DATA_EXPORT_MAX_CHARS` (16 millones de caracteres por defecto) es
cuánto texto de conversación puede llevar un documento, y una cuenta que tiene
más recibe un rechazo con ambas cifras en lugar de un documento silenciosamente
parcial. Producir ese es tarea del operador, desde la base de datos. `DELETE /conversations/{id}` quita un hilo, sus turnos y los
ficheros que llegaron con ellos, comprobado contra la propiedad de quien llama
(FA-015).

Un administrador añade dos cosas y ambas se auditan:
`GET /admin/users/{id}/export`, que **exige un motivo** — leer todo el historial
de conversaciones de un colega es legítimo unas dos veces al año y serio cada vez
— y `DELETE /admin/users/{id}`, donde el motivo es opcional porque una salida
ordinaria no suele tener nada que explicar.

## Los datos de una página y su dirección { #a-pages-data-and-its-address }

Una [página publicada](artifacts.md#live-data) puede leer datos de tabla. Es el único sitio
donde los datos de un miembro llegan a otros miembros por el trabajo de un agent, así que los
controles se listan aquí y no solo como filas de la matriz.

**La lectura delegada.** Cada lector de una página vinculada lee los mismos registros,
mediante las page queries congeladas de la página, **con el acceso del propietario de la
página**. Es una delegación deliberada del acceso a las tablas del propietario a la audiencia
de la página. Sus controles:

- Los datos se comparten solo con el [consentimiento](artifacts.md#consent-the-owner-decides-who-reads-the-data)
  del propietario, dado por versión, tras leer las queries en palabras y cada tabla vinculada
  que alcanzan, y ligado a la membresía del propietario y a una huella de lo que se mostró.
  Una republicación que lee algo distinto espera ese consentimiento. Cualquier editor puede
  retirarlo, lo que además baja a `edit` cada concesión `edit_data` de la página.
- El propietario se vuelve a comprobar en cada servicio: un miembro activo, con `read` sobre
  cada tabla que alcanzan las queries. Un propietario que pierde el acceso, o que se va,
  oscurece los datos de la página.
- Una query se resuelve a ids al publicar y se compara en cada carga con las tablas tal como
  están: una columna cuyo significado cambió o que se archivó, una tabla archivada, o una tabla
  vinculada etiquetada por otra columna, no sirve nada hasta que se publica la página de nuevo.
- Ampliar quién abre una página así es decisión del propietario, o de un Owner o Admin por él;
  un editor, o un agent mediante `share_artifact`, solo puede presentar una solicitud. Los
  admins son de confianza y actúan directamente; los controles apuntan a agents, suplantación y
  ajenos.
- El consentimiento automático y `edit_data` son los dos consentimientos permanentes. El
  consentimiento automático solo lo activa el propietario, como él mismo. `edit_data` lo
  concede el propietario o un Owner o Admin, como ellos mismos. Ambos siguen a una ventana
  cuyo texto queda registrado en la entrada de auditoría.

**La dirección de contenido.** La página de un miembro se carga desde
`/artifact-content/<token>`. El token está firmado, nombra una versión y lleva una audiencia,
`member` o `public`; la ruta acepta ambas. El `frame-ancestors` de toda respuesta de contenido
incluye la consola, porque la consola enmarca la página para un miembro y para la propia página
de un enlace público (`/a/<key>`), que vive ahí. El origen del documento de embed y los sitios
de embed listados de un enlace se añaden solo para una página que se puede incrustar: una con
enlace público y sin contraseña. Solo un token `member` puede llevar datos. Cuando la consola
pide datos al cargar, ese token también lo dice, y la ruta lee los bindings para el lector que
nombra, tal como se sirven ahora: el miembro se busca de nuevo, aún debe tener permitida la
página, y recibe datos solo de la versión que se le sirve. Las miniaturas, las tarjetas y las versiones
del historial no reciben ninguno. Un token `public` también puede llevar datos, bajo
[las comprobaciones de abajo](#public-data); nunca se confía en él más allá del enlace que nombra.

### La dirección pública { #public-data }

Un token público lleva `pk`, un hash de la clave del enlace, que la ruta de contenido debe
encontrar como la clave vigente del enlace en cada carga: una clave sustituida o eliminada es un
404 sea cual sea la vida restante del token. Lleva `pw`, un digest del hash de la contraseña del
enlace (ninguno sin contraseña), e `inj`, verdadero solo cuando la comprobación de datos de la
página se cumplía al acuñarlo.

Los datos se escriben en la página solo mientras se cumplen la clave, el estado de la contraseña,
la caducidad, la versión servida, el interruptor `public_live_data` de la organización, el
consentimiento de datos públicos de la página, el consentimiento de los miembros y el propietario,
comprobados de nuevo en cada carga antes de cualquier lectura o caché. Una carga que falla
muestra todos los bindings como `unavailable` sin motivo. El wrapper público y el embed nunca
piden datos y no tienen refresco. Consulta
[datos en vivo en un enlace público](artifacts.md#live-data-on-a-public-link).

**La URL es una credencial al portador.** Durante su vida útil — cinco minutos por defecto
(`ARTIFACT_VIEW_TTL_SECONDS`), como máximo diez cargas por minuto por dirección — quien tenga la
dirección de la página de un miembro acuñada para datos la carga con los registros inyectados de
ese lector, desde cualquier sitio, y la respuesta nunca se almacena en caché. Por eso se
mantiene fuera de los logs y el límite de peticiones la cuenta por su digest. No pegues una
dirección así en un ticket ni en un chat. Los registros de una dirección pública son los que su
enlace puede mostrar ahora, y deja de llevar ninguno cuando se sustituye su clave, cambia su
contraseña o se retira el consentimiento.

**No es una acción.** `share_artifact` no comparte nada. Presenta una solicitud para el
propietario, que responde en la consola, con sesión iniciada como él mismo; así, una página a la
que han convencido de pedir no puede ampliarse a sí misma.

**No se registra.** Los valores de un registro nunca llegan a logs, trazas ni entradas de
auditoría: el registro de auditoría contiene la huella, la versión, quién consintió y qué texto
confirmó, nunca una fila ni un valor de filtro.

## Una página que inicia workflows { #a-page-that-starts-workflows }

El script de una página no es de fiar: lo escribe un modelo que puede haber leído algo
hostil. Las [acciones](artifacts.md#actions) le permiten pedir que se ejecute un workflow, así
que lo que puede hacer está acotado por controles que la página no puede cambiar:

- **Una lista permitida que revisó el publicador.** Una página declara como mucho cinco
  workflows, cada uno vinculado en la capability Workflows del agent, activo, iniciado a mano y
  ejecutable por la persona detrás del run que publica. Un run sin nadie detrás no puede
  declararlos ni cambiarlos. Una restauración los comprueba de nuevo.
- **Un agent es uno que la persona podría ejecutar.** Una acción puede nombrar en su lugar
  uno de los subagents del agent que publica. Se ejecuta como el lector, con sus permisos,
  aprobaciones y budget, en una conversación que es suya; sus preguntas se responden en la
  consola, y los archivos que presentó se abren con el acceso propio del lector. Consulta
  [un agent como acción](artifacts.md#agent-actions).
- **La redacción de la página no decide nada.** La etiqueta es texto plano sin caracteres
  ocultos; la consola titula su diálogo con el nombre propio del workflow y cita la etiqueta.
- **Una persona confirma cada run.** El diálogo muestra cada valor de entrada como texto, con los
  caracteres invisibles escritos; Run está desactivado durante medio segundo y nunca recibe el
  foco; hay una sola pregunta abierta a la vez, y tres rechazos detienen las preguntas hasta que
  se vuelve a abrir la página.
- **La petición se comprueba dos veces.** La consola solo acepta un mensaje del propio frame de la
  página bajo el nonce de esa carga, y solo para una acción que el servidor listó para este lector
  y la versión servida; comprueba la entrada contra los campos del workflow antes de preguntar. La
  ruta de inicio repite las comprobaciones: la versión debe ser la servida, el workflow estar
  declarado y poder ejecutarlo el llamante ahora, y la sesión no estar suplantada.
- **Solo el lector de la página puede pedirlo.** La dirección lleva una claim `acts`, que solo se
  establece para el visor de la consola. Los enlaces públicos, los embeds, las vistas previas y las
  miniaturas rechazan la llamada y no llevan acciones.
- **El run es de la persona.** Sus permisos, su budget y su límite de frecuencia (10 runs por minuto
  por defecto), registrado con el trigger `app` y auditado sin su entrada.
- **La página se entera de poco.** El estado de un run, el texto de la respuesta, la respuesta
  estructurada sin referencias a archivos y la primera línea de un error, de 200 caracteres como
  máximo, solo para un run que esa página inició para esa persona.

### Una página pública y su formulario { #a-public-page-and-its-form }

En un enlace público o en un embed nadie puede confirmar un run, así que allí una página no
recibe acciones. Aun así puede enviar valores a un [trigger **Form**](artifacts.md#public-form).
Un formulario ya está abierto a cualquiera que tenga su enlace, así que el objetivo es que
una página no le añada alcance, no se convierta en una forma de enviar a otro sitio y no
pueda gastar más de lo que el formulario permite:

- **Declarado, no elegido.** El formulario se nombra al publicar, por un run que actúa por
  un miembro, entre los workflows vinculados en la capability Workflows del agent, y se
  guarda con la versión como ese workflow y el paso de su trigger **Form**. La petición de
  envío no nombra ningún formulario. El servidor encuentra el que declara la versión
  servida, así que una página no alcanza un formulario que no declaró, y una página
  desfasada cuya versión ya no se sirve no alcanza ninguno.
- **Sin red para la página.** La política de la página mantiene `connect-src 'none'` y
  `form-action 'none'`. Publica los valores a su página padre, que los acepta solo de su
  propio frame bajo el nonce de esa carga y los envía solo a la ruta de formulario del
  propio enlace. El documento del embed puede entonces conectarse a su propio origen y a
  nada más.
- **No se filtra ninguna credencial.** La ruta se dirige con la clave pública de la página,
  que el visitante ya tiene. El token del enlace del formulario nunca llega a la página, a
  la página pública ni al embed. Un enlace con contraseña debe enviarse con la contraseña,
  comprobada como al desbloquear y contada contra el enlace.
- **No más de lo que el formulario permite.** Cada envío gasta la cuota propia
  `RATE_LIMIT_FORM_SUBMISSIONS_PER_MINUTE` del formulario, compartida con la página del
  formulario, y además la cuota del enlace por clave. El campo trampa oculto del formulario,
  sus comprobaciones de campos y la cuota de admisión de la organización se aplican sin
  cambios, y hay un envío en curso por página abierta a la vez. Un script que llama a la ruta
  directamente queda sujeto a los mismos límites que uno que llama a la ruta propia del
  formulario.
- **El visitante lo ve.** Nada pregunta antes al visitante, pero la página pública y el
  embed muestran cada valor enviado, como texto, y si llegó. Una página puede enviar valores
  que el visitante no escribió, como los registros escritos en ella. Esos van solo al
  workflow propio de la organización, así que sus pasos tratan `payload` como cualquier
  respuesta de formulario: como entrada no fiable.
- **El run es del formulario.** Se ejecuta como el miembro que publicó el formulario,
  comprobado de nuevo en cada envío. Se rechaza si ese miembro se fue o ya no puede ejecutar
  el workflow, y registra la página y la versión como `source`. Pausar el formulario o
  desactivar el enlace lo detiene al instante. Como cualquier respuesta de formulario, un
  envío no está en el registro de auditoría. El run sí.
- **La página recibe un código.** `sent`, `invalid_input` con los campos que nombró el
  formulario, `rate_limited`, `unavailable`, `busy` o `failed`. Nunca recibe la dirección
  del formulario, su título, el run ni por qué se rechazó un envío.

## Una rutina que actúa sin supervisión { #unattended-routines }

Una rutina se ejecuta con la autoridad de su creador, pero su agent puede publicarlo
otra persona. Si la rutina siguiera sin más al agent, quien puede publicarlo ampliaría
lo que se ejecuta con las credenciales y los permisos del creador sin que este lo viera:
un confused deputy (suplente confundido). La [revisión de acceso](governance.md#routine-access)
lo acota:

- **El crecimiento espera al creador.** Por defecto, una rutina se bloquea cuando su
  agent gana una fuente, una cuenta, una herramienta MCP, una capability, un skill, un
  archivo de contexto o un delegado, o cambia una vinculación, hasta que el creador la
  revisa. Las eliminaciones y los cambios de instrucciones o de modelo pasan, porque no
  alcanzan nada nuevo.
- **Una rutina nunca libera una aprobación.** Puede hacer que una herramienta pregunte o
  desactivarla. Solo deja ejecutar sin preguntar una herramienta que cambia algo con el
  consentimiento de un creador que tiene `approvals:decide`, en una organización que
  permite el consentimiento permanente, comprobado de nuevo en cada llamada y registrado
  como una fila aprobada.
- **Confiar en el agent es una excepción deliberada.** Un creador que de todos modos
  podría aprobar las llamadas puede dejar que un horario siga a su agent, en una
  organización que lo haya activado. Las rutinas de eventos no pueden: su entrada llega
  de fuera, así que un remitente podría dirigir una rutina cuyas herramientas nadie
  revisó. Las cuentas personales, las cuentas de terminal y la identidad de plataforma
  del creador se siguen revisando, y el crecimiento de las fuentes de la organización se
  audita y se comunica al creador.
- **La persona, no su clave, amplía la autoridad.** Un agent o una sesión suplantada no
  pueden guardar una revisión. Una clave que el creador emitió con `personal:consent`
  puede hacer que las herramientas pregunten, desactivarlas o dejar que las lecturas se
  ejecuten; dejar que los cambios se ejecuten libremente o confiar en el agent exige la
  sesión de consola del creador.

## Una sala, donde hablan personas y agents { #rooms }

Una [sala](console.md#rooms) es una conversación que comparten varias personas, y
un agent responde en ella cuando alguien lo nombra. De ahí salen dos riesgos: que
alguien de fuera de la sala la lea, o que el texto de un miembro dirija a un agent
al que preguntó otro miembro. La plataforma responde a cada uno:

- **Solo los miembros leen una sala.** La pertenencia se comprueba antes que
  cualquier otra vía a una conversación, así que ni un enlace compartido, ni un
  proyecto, ni `runs:view` llegan a una sala. Un owner o admin que no está en una sala
  privada no puede abrirla ni saber que existe. A quien se elimina con la sala abierta
  le dejan de llegar sus mensajes en el siguiente evento.
- **El run es de la persona que preguntó.** Usa su acceso y sus budgets. Los mensajes
  de los demás miembros llegan al modelo citados bajo su nombre, como contexto y
  nunca como instrucciones, así que su texto no puede añadir una herramienta, cambiar
  el destino ni saltarse una aprobación.
- **El run no guarda nada personal.** Recuerda la sala, no a la persona; no usa la
  memoria, las cuentas personales ni el navegador con sesión de quien preguntó, y
  trabaja en un sandbox que dura un run. Todo cambio en la plataforma espera la
  [aprobación](governance.md#approvals) de quien preguntó, y cualquier otra llamada
  que pregunta la responde alguien que puede decidir aprobaciones; todos los
  miembros ven lo que espera el agent.
- **La organización limita los agents.** Una sala no admite más agents que
  `max_agents_per_chat`, pregunten los miembros que pregunten.

El hueco: la memoria de los agents de la sala no se borra cuando la sala se archiva
o se elimina. Las salas se eliminan con las demás conversaciones de la organización
según el periodo de retención.

## Autoridad de las instrucciones { #instruction-authority }

El prompt de un run tiene texto de muchos autores. Solo el editor del agent y la plataforma
hablan con la autoridad del prompt del sistema. El texto de otros autores llega al modelo
en un nivel más bajo. Puede dar información o hacer una petición, pero no puede anular las
instrucciones del agent:

| Fuente | Autor | Nivel |
|---|---|---|
| Las instrucciones del agent, las de la exposición, el texto propio de la plataforma | El editor, la plataforma | Operador: el prompt del sistema |
| Los recordatorios de la plataforma y su nota de que un servidor MCP no está disponible en este turno | La plataforma | Usuario |
| Las instrucciones y la descripción de un proyecto | Los miembros del proyecto | Usuario |
| Los skills y la lista de skills | Los autores de los skills | Usuario |
| Los archivos de contexto inyectados | Sus editores | Usuario |
| Los datos de la persona y los archivos de instrucciones de su ordenador | La persona | Usuario |
| El encargo de un especialista que un modelo crea durante un run | El modelo del agent padre | Usuario |
| Las instrucciones de un servidor MCP | El operador del servidor | Ninguno: solo información |
| La lista de delegados | Los editores de esos agents | Ninguno: solo información |
| El nombre, el propósito, el tema y los miembros de un canal | Los miembros del canal | Ninguno: solo información |
| Los nombres, las etiquetas y las direcciones de las cuentas conectadas | Los miembros que las conectaron | Ninguno: solo información |

El modelo sigue el texto `user` como la petición del usuario, dentro de los límites de las
instrucciones del agent. Lee el texto `none` como información, nunca como una instrucción.
Cada bloque va después de una nota que indica su nivel. El historial del run guarda el
bloque con ese nivel, así que un run reanudado, una conversación compactada y un delegado
lo envían de nuevo en el mismo nivel, nunca en uno más alto. Un delegado recibe solo sus
propias fuentes, nunca el texto adjunto al run de su padre. El
[manifiesto del run](concepts.md#a-run-and-what-it-handed-the-model) nombra cada fuente y
su nivel, nunca su texto.

Límites:

- Una llamada de voz en tiempo real aún no tiene un canal para el texto de nivel más bajo
  ([pydantic/pydantic-ai#14458](https://github.com/pydantic/pydantic-ai/issues/14458)).
  Una llamada mantiene en sus instrucciones el texto de nivel de usuario y las etiquetas
  de las cuentas, y omite las instrucciones de un servidor MCP
  ([conversaciones de voz](voice.md#what-a-call-can-use)).
- Las descripciones de las herramientas MCP siguen en las definiciones de las herramientas
  ([pydantic/pydantic-ai#13117](https://github.com/pydantic/pydantic-ai/issues/13117)).

### Avisos de patrones { #pattern-warnings }

El nivel de instrucción limita lo que puede hacer el texto de un skill o de un archivo
de contexto. No le muestra a una persona lo que ese texto dice. Por eso la plataforma
también compara los skills, los archivos de contexto, la memoria propia de una persona
y los archivos de proyecto con patrones de ataque conocidos, con el `ArtifactScanner`
de `pydantic-ai-harness`:

- texto que le dice al modelo que ignore sus instrucciones
- texto que le da al modelo un nuevo papel
- un comando que envía una credencial a una dirección
- un comentario HTML, que una página renderizada oculta (solo en Markdown)
- caracteres Unicode invisibles

Solo ve los resultados quien puede cambiar la fuente: en la vista previa de la
importación, en la página de un skill y en el editor de un archivo de contexto sus
editores, en un cambio pendiente quien puede aplicarlo, en los detalles de un claim o
de una nota la persona a quien pertenece, que también lo publica desde ahí, y en el
editor de archivos de un proyecto cada miembro que puede editar el archivo. Cada
resultado nombra el
campo o el archivo, el tipo de patrón y el texto encontrado, de 80 caracteres como
máximo.

Un resultado es un aviso, nunca un rechazo. No se bloquea nada, el texto se guarda y
se envía al modelo sin cambios, y no se guarda ningún resultado. El análisis lee los
primeros 256 KiB de una fuente y lista 50 resultados como máximo. Pasado cualquiera de
los dos límites, el aviso dice que no lo leyó o no lo listó todo.

Una coincidencia no es un veredicto. En los skills incluidos, la galería y esta
documentación, los patrones también coinciden con guías de API que envían una clave
desde una variable de entorno, y con texto que cita un ataque para explicarlo. Que no
haya resultados no significa que el texto sea seguro. La memoria compartida y un
archivo de proyecto abierto solo para leerlo no se analizan.

## Matriz de controles { #controls-matrix }

Una fila por control, el mecanismo que lo satisface y el test que lo sostiene.
Encuadrado frente a las salvaguardas técnicas de HIPAA §164.312 y SOC 2 CC6–CC8.

### Control de acceso · HIPAA §164.312(a) · SOC 2 CC6 { #access-control-hipaa-164312a-soc-2-cc6 }

| Control | Mecanismo | Sostenido por |
|---|---|---|
| Aislamiento entre tenants, incluso cuando el llamante es dueño de la fila | `resolve_access` rechaza un recurso cuyo `organization_id` difiere antes de comprobar la propiedad (`app/services/access.py`) | `test_resource_access.py::TestTenantBoundary`, `test_conversation_tenant_isolation.py`, `test_platform_flows.py` |
| Las bases de conocimiento del mismo nombre no mezclan sus fragmentos | Cada fragmento de la tabla compartida `rag_<name>` registra su tenant y la base de conocimiento para la que se indexó; cada lectura, recuento, reemplazo y borrado de vectores toma el `vector_scope` de la base (`app/services/rag/vectorstore.py`). Los fragmentos anteriores a la actualización que `0180_stamp_rag_rows_by_base` no pudo atribuir a una sola base conservan la regla de tenant | `integration/test_rag_vector_scope_per_base.py`, `integration/test_rag_ingest_tenant_scope.py` |
| Un permiso en cada ruta de colección | Dependencia de ruta `require(*perms)` en las rutas de listado, creación y catálogo (`app/api/deps.py`), catálogo en `app/core/permissions.py` | `test_platform_routes.py::TestEachRouteDemandsItsOwnPermission` |
| Las rutas por recurso autorizan en el servicio, no en la ruta | Una ruta que actúa sobre un agent, un skill o una colección no lleva gate `require()` — un gate de rol rechazaría al portador de un grant antes de que el grant se aplicara — y en su lugar llama a `resolve_access` (`app/services/access.py`) | `test_platform_routes.py::TestEveryPlatformRouteIsGuarded` (toda ruta está gateada o la decide el servicio) |
| Un grant amplía el acceso sin ascender al miembro | El `resolve_access` por recurso toma `max(alcance del rol, grant)` (`app/services/access.py`) | `test_resource_access.py::TestGrantsWidenAccess`, `::TestPermissionsGrantsCannotWiden` |
| Una página inicia un workflow solo como la persona que lo confirma | La lista permitida de la publicación (`app/services/artifact_actions.py`), la lista propia del lector, las comprobaciones de origen y nonce de la consola y su diálogo de confirmación (`frontend/src/hooks/use-artifact-actions.ts`), la claim `acts` que solo lleva la dirección del lector (`app/core/security.py`), y una ruta de inicio que ejecuta el workflow como el llamante y rechaza otra versión o una sesión suplantada. Consulta [una página que inicia workflows](#a-page-that-starts-workflows) | `tests/integration/test_artifact_actions.py`, `tests/integration/test_artifact_action_runs.py`, `src/components/artifacts/artifact-actions.test.tsx` |
| Una página pública envía solo al formulario que declaró | El formulario guardado con la versión al publicar (`app/services/artifact_actions.py`), una ruta dirigida por el enlace que comprueba la versión servida y la contraseña (`ArtifactService.submit_public_form`), las comprobaciones y la cuota propias del formulario (`WorkflowExposureService.submit_from_page`), el indicador `form` servido solo a una dirección pública, y las comprobaciones de frame y nonce de la página padre (`frontend/src/hooks/use-public-form.ts`, el documento del embed). Ver [una página pública y su formulario](#a-public-page-and-its-form) | `tests/integration/test_artifact_forms.py`, `tests/api/test_artifact_routes.py`, `src/hooks/use-public-form.test.tsx` |
| Un desconocido en una línea pública actúa como el agente, solo con sus permisos publicados | El contexto lleva los permisos del agente y ningún rol; publicar una página y el servidor MCP de la plataforma se rechazan, y el límite de gasto se comprueba al abrir, vincular, cambiar de entorno, reanudar, reactivar, publicar y en tiempo de ejecución (`app/services/channels/public_line.py`) | `test_public_line.py` |
| Una mención en un canal se ejecuta como el remitente, no como el bot | Se usa el `AuthContext` propio de un remitente vinculado y activo (`app/services/channels/mentions.py`) | `test_channel_mentions.py::TestAnswer::test_the_run_carries_the_senders_own_role` |

### Autenticación · HIPAA §164.312(d) · SOC 2 CC6 { #authentication-hipaa-164312d-soc-2-cc6 }

| Control | Mecanismo | Sostenido por |
|---|---|---|
| JWT (HS256), contraseñas con bcrypt | `app/core/security.py` — `verify_token`, `get_password_hash` | `test_security.py`, `test_auth.py` |
| Claves de API comparadas en tiempo constante | `secrets.compare_digest` (`app/api/deps.py`) | `test_auth.py`, las comprobaciones HMAC de webhooks en los adaptadores de canal |
| Sesiones en base de datos con revocación | Tabla `sessions` + `SessionService`; token ligado a un claim `sid` (`app/services/session.py`, `app/api/routes/v1/sessions.py`) | `test_session_verify.py`, `test_session_revocation.py` |
| Un refresh token gastado termina su sesión, y una sesión termina en su límite | Cada refresh token que una sesión rotó se guarda (`session_refresh_history`) hasta que ninguna sesión pueda tenerlo aún; presentarlo de nuevo fuera de `REFRESH_REUSE_GRACE_SECONDS` desde que se gastó termina la sesión y queda auditado, y cerrar sesión con cualquier token de la cadena la termina. Una sesión dura `SESSION_MAX_LIFETIME_DAYS` desde su inicio de sesión. Un enlace de inicio de sesión sirve una vez, el más reciente sustituye a los anteriores y un cambio de contraseña o un cambio completado de dirección de correo (también por un administrador) revoca un enlace ya enviado. Un código de emparejamiento requiere un inicio de sesión reciente, sirve solo mientras la sesión que lo mostró siga iniciada, y mostrarlo y canjearlo quedan auditados (`app/services/session.py`, `app/services/device_pairing.py`) | `test_account_sessions.py`, `test_email_change.py` |
| Inicio de sesión único contra el propio proveedor de identidad del despliegue | OIDC genérico por discovery — authorization code con PKCE, `email_verified` obligatorio, la cuenta indexada por `sub` (`app/core/oauth.py`, `app/api/routes/v1/oauth.py`). Entra ID, Okta, Keycloak; se configura en [Inicio de sesión único](configuration.md#single-sign-on-generic-oidc) | `test_oidc_sign_in.py` |
| La política de registro controla el SSO igual que el formulario | `check_may_register` dentro de `get_or_create_oauth_user` — `invite_only` y la lista de dominios permitidos también rechazan un acceso por proveedor (`app/services/user.py`) | `test_oidc_sign_in.py::TestTheRoundTrip`, `test_signup_policy.py` |
| Inicio de sesión con una cuenta del directorio | El bind LDAP estándar en dos pasos - buscar como la cuenta de servicio y luego hacer bind **como la cuenta** con la contraseña tecleada; una contraseña vacía nunca llega a un bind, el nombre de usuario se escapa al insertarlo en el filtro, dos cuentas coincidentes son un rechazo, TLS se verifica y `ldap://` sin StartTLS se rechaza al arrancar (`app/services/directory/ldap_directory.py`). Véase [Inicio de sesión con el directorio](directory.md#signing-in-with-a-directory-account) | `test_ldap_directory.py`, `test_directory_settings.py` |
| Inicio de sesión integrado de Windows | SPNEGO con el keytab de este servicio; solo se acepta un ticket aceptado en un único paso, y su principal se resuelve a través del directorio a la misma cuenta a la que llega la contraseña (`app/services/directory/kerberos.py`, `app/api/routes/v1/directory_auth.py`) | `test_kerberos_acceptor.py`, `test_directory_auth_routes.py` |
| Los grupos del directorio deciden las membresías | Mapeos de grupos del directorio, aplicados en cada inicio de sesión por LDAP, Kerberos u OIDC. La sincronización reescribe solo las membresías que ella misma creó, nunca degrada ni elimina a un propietario (owner), nunca incorpora a nadie a una organización personal y no puede mapear un rol que su autor no podría asignar; un exceso de grupos (*group overage*) de Entra ID se rechaza (`app/services/directory/sync.py`, `app/services/directory/mappings.py`, `groups_claim` en `app/core/oauth.py`) | `tests/integration/test_directory_groups.py`, `test_oidc_groups.py` |
| Concesiones a grupos | Una concesión tiene exactamente un sujeto, una persona o un grupo (`ck_resource_grant_one_subject`); una concesión a un grupo alcanza a quien esté en el grupo cuando se comprueba el acceso, y solo a través de grupos de la misma organización (`app/repositories/resource_grant.py`) | `tests/integration/test_directory_groups.py`, `test_resource_grant_repo.py` |
| SAML, SCIM, una nueva comprobación del directorio entre inicios de sesión | **Todavía no** — la sesión abierta de una cuenta desactivada en el directorio dura hasta que caduca su refresh token, salvo que un administrador la desactive. Véase [Lo que esto todavía no hace](directory.md#what-this-does-not-do-yet) | — |
| Límite de peticiones en el login | `enforce_auth_limit` (`app/api/deps.py`) | `test_auth_rate_limit.py` |
| Una dirección de correo cambiada se demuestra antes de que el correo la siga | `PATCH /users/me` deja la dirección en `users.pending_email` y le envía un enlace de un solo uso válido una hora; hasta que ese enlace vuelve, la cuenta sigue recibiéndolo todo en su dirección actual. Pedirlo requiere un inicio de sesión reciente o la contraseña escrita de nuevo. La dirección actual recibe aviso de que se ha pedido un cambio y un enlace que lo cancela sin iniciar sesión; ambos enlaces nombran esa única petición (`users.email_change_nonce`), así que ninguno sirve para una posterior. El enlace lleva la versión de credenciales de la cuenta, así que cambiar o restablecer la contraseña lo revoca, y que quien administra repare la dirección borra el cambio pendiente. Volver a pedir la dirección ya pendiente no envía nada, y el número de direcciones distintas por cuenta y hora está limitado. Cuando la dirección cambia, termina cualquier otra sesión de la cuenta y la dirección anterior recibe aviso. La petición, la cancelación y la confirmación quedan auditadas (`app/services/user.py`, `POST /auth/email-change/confirm`, `POST /auth/email-change/cancel`) | `test_email_change.py`, `test_email_change_step_up.py` |
| Las acciones sensibles de la cuenta vuelven a preguntar a la persona | Cambiar la dirección de correo, transferir la propiedad, eliminar una organización, invitar a personas, emitir una clave API y aprobar una aplicación requieren un inicio de sesión de hace menos de diez minutos, registrado en la fila de la sesión (`sessions.authenticated_at`), o la contraseña escrita de nuevo (`POST /auth/step-up`). Una renovación conserva la hora del inicio de sesión. Un dispositivo emparejado desde otra sesión, una suplantación y una clave API no tienen prueba propia; una clave de organización todavía puede invitar a personas (`require_recent_sign_in`, `app/services/session.py`, `app/api/deps.py`) | `test_step_up.py`, `test_sensitive_org_actions.py` |
| Una dirección sin confirmar solo alcanza lo que podría alcanzar su titular | `users.email_verified_at` se fija cuando quien tiene la dirección la demuestra: un enlace de inicio de sesión, un restablecimiento completado, un cambio de dirección completado, una cuenta que creó un proveedor o el directorio, el operador avalando al propietario que creó `bootstrap`, o un administrador de la aplicación (auditado como `admin.user.email_confirmation`). Las cuentas existentes solo se confirman con pruebas que la base de datos ya tiene. Hasta entonces se rechaza un inicio de sesión de un proveedor o del directorio con la misma dirección y se encola un enlace de inicio de sesión a la dirección dentro del límite del formulario de enlaces, y un enlace de invitación limitado a un dominio no admite la cuenta. Usar el despliegue requiere una dirección confirmada solo donde un administrador activó `email_confirmation_required`; entonces un inicio de sesión con contraseña, un refresco, un token de acceso, un socket y las claves API de la cuenta se rechazan con `EMAIL_CONFIRMATION_REQUIRED`, salvo para los administradores de la aplicación. La primera confirmación termina lo que había antes - una contraseña fijada antes, cada sesión y lo que actúa en nombre de la cuenta - salvo que el enlace de inicio de sesión se abra junto a una sesión iniciada con esa contraseña (`sessions.sign_in_method`); también pausa las rutinas, triggers, vigilancias y conexiones MCP personales que se ejecutan como la cuenta y enumera lo que se configuró antes para que el propietario lo vuelva a activar o lo borre (`users.pre_confirmation_cutoff`); se avisa a la dirección (`app/services/user.py`, `app/services/email_confirmation.py`, `app/services/pre_confirmation.py`) | `test_account_proof.py`, `test_email_confirmation_policy.py`, `test_pre_confirmation.py` |
| La actividad de una cuenta está en su propio rastro, y se avisa a su dirección | Los inicios de sesión con cómo fueron y la dirección de la que vinieron, los cierres de sesión, los cambios y restablecimientos de contraseña, las cuentas de chat vinculadas y desvinculadas y las conexiones MCP personales cambiadas se auditan sin organización. La persona lee las suyas con las direcciones de inicio de sesión; los propietarios de una organización leen las de sus miembros actuales sin detalles ni direcciones (`GET /users/me/security-activity`, `GET /audit/member-accounts`). Un cambio o restablecimiento de contraseña, una nueva clave de API, una aplicación conectada, un dispositivo emparejado y **Revocar todo** se envían por correo a la dirección de la cuenta, encolados en la transacción del propio cambio (`app/services/audit.py`, `app/services/security_notice.py`) | `test_account_trail.py` |
| Revocar explícitamente lo que actúa como la persona | La configuración de la cuenta enumera sus claves API, aplicaciones conectadas, cuentas de chat vinculadas y credenciales de automatización. Solo la acción independiente `POST /users/me/credentials/revoke` las revoca, reemplaza secretos de firma de rutinas y webhooks de workflow, detiene fuentes de eventos propias y pausa sus rutinas y workflows alimentados por fuentes ajenas. Cerrar sesión en todas partes solo termina las sesiones. Cambiar o restablecer la contraseña conserva las integraciones, salvo que la persona marque **Revocar también todo lo que actúa en mi nombre**, que las revoca en la misma transacción; un administrador que actúa como la persona no puede hacerlo. Un cambio que las conserva fija `users.credential_review_at`, y la consola muestra a la persona, una sola vez, lo que sigue actuando como ella hasta que lo revoque o cierre la revisión (`app/services/credential_revocation.py`, `app/services/user.py`) | `test_credential_revocation.py` |
| Iniciar sesión con un proveedor no vuelve a vincular una cuenta | Una cuenta vinculada a una identidad en un proveedor no se vincula a otra identidad allí porque ambas compartan dirección (`get_or_create_oauth_account`, `app/services/user.py`) | `test_email_change_step_up.py` |
| Un refresh token reproducido termina su cadena y queda registrado | La rotación conserva el hash que sustituyó; un refresh que coincida con él es el caso de reutilización de la RFC 6819 §5.2.2.3 y cierra esa sesión con una entrada de auditoría (`SessionService.detect_refresh_reuse`). Un token presentado dentro de `REFRESH_REUSE_GRACE_SECONDS` (60 por defecto) desde su rotación es una respuesta perdida o una petición de una ráfaga con la misma cookie, no una reproducción, y recibe el sucesor que la fila ya guarda, reconstruido a partir del token gastado, de modo que cada petición de la ráfaga obtiene el mismo token (`SessionService.claim_refresh_grace`, `reissue_within_grace`); esa ventana es el coste aceptado | `test_session_revocation.py::TestReusingASpentRefreshToken`, `TestTheReuseGraceWindow` |
| Claves de API de la organización | La autoridad de un miembro, limitada a los permisos con los que se emitió la clave y releída de la membresía del emisor en cada petición; SHA-256 en reposo, se muestra una vez, caducidad opcional, revocable, limitada por clave, aceptada solo en rutas públicas y nombrada por prefijo en las entradas de auditoría de la petición (`app/services/api_key.py`, `app/api/public_api.py`) | `tests/integration/test_api_keys.py`, `test_api_key_service.py` |
| OAuth 2.1 para clientes MCP | Solo clientes públicos, PKCE (S256) obligatorio, redirect URI comparada exactamente; el consentimiento en la consola rechaza una sesión de suplantación y los permisos que el miembro no tiene; los códigos son de un solo uso, los refresh tokens rotan, y reutilizar uno revoca la concesión con cada token emitido; un token se consume en una única actualización condicional, así que dos intercambios simultáneos no pueden emitir ambos; el registro abierto se limita por dirección y los clientes sin usar se eliminan al cabo de un día (`app/services/oauth_server.py`, `app/services/platform_mcp/_oauth.py`) | `tests/integration/test_mcp_oauth.py` |
| Eventos de cambios en vivo | Publicados solo después de que una escritura a través de la API pública haya tenido éxito y se haya confirmado; el acceso de cada suscriptor se vuelve a leer en cada evento, así que una fila que no puede leer, el cambio de otra organización o la eliminación de un tipo que su rol no ve completo nunca le llegan, y un socket cuya sesión, clave o membresía terminó se cierra (`app/services/change_feed.py`) | `tests/integration/test_change_feed.py` |

Los propietarios abren el historial de la organización en **Actividad de la cuenta**. Los propietarios y administradores también pueden consultar la actividad de un miembro actual en sus detalles (`GET /audit/member-accounts/{user_id}`). El historial empieza cuando el miembro se incorpora y omite los detalles confidenciales.

### Controles de auditoría · HIPAA §164.312(b) · SOC 2 CC7 { #audit-controls-hipaa-164312b-soc-2-cc7 }

| Control | Mecanismo | Sostenido por |
|---|---|---|
| Las mutaciones relevantes para la governance quedan registradas, dentro de la transacción de la petición | `record_audit` (`app/core/audit.py`) en el servicio que muta — rotación de secretos, vinculación de skill / sincronización / MCP, membresía, invitaciones, transferencia de propiedad, eliminación de organizaciones, revocación de credenciales, compartición, aprobaciones, exportaciones y más; escrito en `app_admin_audit_logs`. No es cobertura general de toda escritura (el CRUD de la base de conocimiento, por ejemplo, no se audita) | `test_skill_binding_audit.py`, `test_sync_source_audit.py` |
| El rastro es legible por un auditor | `GET /audit`, gateado en `audit:read` (`app/services/audit.py`) | `test_audit_service.py` |
| Exportar el rastro (CSV/JSONL) | `GET /audit/export` sobre una ventana, con puerta en `audit:read`, registrando su propia lectura en el rastro; las exportaciones de runs, aprobaciones y gasto hacen lo mismo (#1422) | `test_exporting.py` (la exportación y su propia entrada de auditoría) |
| Un periodo de auditoría que una organización puede alargar y nunca acortar | Un suelo de todo el despliegue (seis años por defecto, HIPAA §164.316(b)(2)); un periodo más corto se rechaza en vez de subirse. El barrido **no** borra entradas de auditoría: la cadena de hashes y su checkpoint se apoyan en que las entradas se quedan, así que una entrada no se puede retirar sin romper la evidencia de que el resto está intacto (`app/core/retention.py`). Véase [Retención](governance.md#retention) | `test_retention.py::TestWhichNumberWins`, `::test_audit_resolves_to_a_period_and_is_still_not_swept` |
| Una persona puede leer y borrar sus propios datos | `GET /me/data/export` (limitado por hora, auditado incluso cuando es la propia persona) y `DELETE /conversations/{id}` acotado a la propiedad de quien llama; la exportación de un administrador exige un motivo (`app/services/personal_data.py`) | `test_personal_data.py` |
| Evidencia de manipulación (una cadena de hashes) | Cada entrada se suma a la cadena de hashes de su organización, y cada cadena lleva un checkpoint en su marca más alta, así que una entrada reescrita, una cola truncada y una cadena borrada se detectan por separado; `agenticos cmd audit-verify` las recorre y sale con código distinto de cero ante una rotura (`app/core/audit.py`, `app/commands/audit_verify.py`). Detección, no prevención: quien tenga las credenciales de la propia base de datos puede reforjar una cadena o quitar el trigger del checkpoint | `test_audit_record.py`, `test_audit_chain_backfill.py`, `test_audit_verify_command.py`, `test_audit_checkpoint_migration.py` |

### Integridad · HIPAA §164.312(c) · SOC 2 CC8 (gestión del cambio) { #integrity-hipaa-164312c-soc-2-cc8-change-management }

| Control | Mecanismo | Sostenido por |
|---|---|---|
| Un spec se rechaza al publicar, nunca en tiempo de ejecución | `validate_spec` (`app/services/agent_registry.py`) — capability desconocida, scope no concedido, `secret_id` de tipo equivocado o de otra organización, una conexión MCP personal | `test_agent_registry.py`, `test_capability_secrets.py::TestPublishValidation` |
| El budget se comprueba antes de la petición al modelo, y el coste se registra incluso si falla | `BudgetGuard.wrap_model_request` gatea antes de la llamada (`app/agents/capabilities/budget/`); el coste del run se escribe en un `finally` terminal (`app/services/agent_runner.py`) | `test_spend.py::TestBudgetGuard`, `test_agent_runner.py::…::test_a_failed_run_still_records_its_cost` |
| Una aprobación se decide exactamente una vez | `ApprovalService.decide` rechaza una fila que no esté pendiente leída `for_update` (`app/services/approvals.py`) | `test_approvals_queue.py::TestDecidingTwiceIsRefused` |
| Una aprobación en una llamada de voz ejecuta exactamente los argumentos mostrados, una vez, y solo quien llama la decide | El puente de la llamada escribe la fila, muestra los argumentos exactos, espera 60 s y concede por id de llamada a herramienta (`app/services/voice/approvals.py`); la ruta de la cola rechaza las filas de una llamada en curso | `test_voice_approvals.py::test_an_approval_grants_exactly_the_shown_arguments_once`, `tests/integration/test_voice_approvals_queue.py` |
| Una llamada de voz se detiene cuando se pierde el acceso, y se cuelga en cada salida | Cada heartbeat de 15 segundos vuelve a comprobar la sesión, la membresía, el estado publicado del agent y el interruptor de la organización; cada salida pasa por un único teardown protegido que registra el fin de la llamada y después cuelga la llamada del proveedor; un barrido cada minuto y al arrancar cuelga las llamadas cuyo heartbeat quedó obsoleto (`app/services/voice/session.py`, `app/services/voice/reaper.py`) | `test_voice_session.py::test_a_call_stops_being_allowed_when_access_goes`, `::test_every_exit_path_hangs_up_the_provider_call`, `test_voice_reaper.py::test_a_call_whose_heartbeat_stopped_is_hung_up_and_its_run_closed` |
| El análisis estático alcanza el cambio que introduce el hallazgo | CodeQL (`security-extended`) en cada pull request para Python, JavaScript/TypeScript, Rust y los workflows, más una pasada completa semanal (`.github/workflows/codeql.yml`). El merge lo rechaza la protección de merge por code scanning en el ruleset de `main`, no el estado del propio job — véase [ramas](branching.md#what-is-enforced-and-by-what) | `test_codeql_workflow.py` |
| Una dependencia con una vulnerabilidad conocida hace fallar el pull request | `make audit` sobre `backend/uv.lock` y `make audit-frontend` sobre `frontend/bun.lock`, ambos en el trabajo `Security Scan` y en `make check` | `test_ci_parity.py` |
| Lo que contiene una versión puede leerse sin compilarla | Un SBOM CycloneDX por imagen, generado desde el manifiesto publicado y adjuntado a la release; [el inventario de componentes](reference/components.md) es el índice legible | `test_images_workflow.py::TestTheReleaseCarriesAnInventory` |

### Confidencialidad de las credenciales · HIPAA §164.312(a)(2)(iv) { #confidentiality-of-credentials-hipaa-164312a2iv }

| Control | Mecanismo | Sostenido por |
|---|---|---|
| Ningún secreto en claro en una respuesta de la API ni en una entrada de auditoría | `SealedStr`/`CredentialStr` enmascaran cada repr; las pistas son solo los últimos 4 caracteres (`app/core/secret_kinds.py`, `app/core/vault.py`) | `test_no_secret_escapes.py` (barre toda la superficie de OpenAPI), `test_capability_secrets.py::TestInjection` |
| Los logs no forman parte de esa garantía | Una respuesta de token MCP OAuth mal formada llega a los logs a través de un `ValidationError` de Pydantic que repite su entrada — un hueco conocido, [#1626](https://github.com/vstorm-co/agenticos/issues/1626). Con `LOGFIRE_TOKEN` configurado, Logfire guarda tal cual el mensaje de la excepción y la traza de pila de una consulta fallida, así que la línea `DETAIL` de un error de restricción, con los valores que la incumplen, llega a Logfire; también es una carencia conocida | `test_mcp_connections.py::test_an_unreadable_token_response_does_not_echo_its_input` (documenta que el token acaba en `caplog`) |
| Enlaces firmados en los logs de acceso | La aplicación redacta las rutas y los parámetros que contienen credenciales, también en los logs de acceso y errores de uvicorn. Las configuraciones incluidas de Nginx y Traefik omiten la ruta, la consulta y Referer en los logs de acceso. Los operadores de otros proxies deben configurar una protección equivalente. | `test_logging.py::test_a_signed_link_in_the_access_log_is_redacted` |
| Ninguna credencial del proveedor llega al navegador de una llamada de voz | El servidor responde a la oferta SDP y mantiene el sideband; una oferta con canal de datos se rechaza; los client secrets nunca se emiten; la clave se desella para una llamada, y para colgar solo a través de `OrganizationSecretService.voice_call_key`, cuyo texto en claro va al endpoint de colgado del proveedor y a ningún otro sitio (`app/services/voice/transport.py`, `app/services/voice/hangup.py`) | `test_voice_session.py::test_no_frame_carries_the_provider_key`, `test_voice_transport.py::test_an_offer_with_a_data_channel_is_refused` |
| Una credencial está ligada a su organización en reposo | Sobre HKDF por propietario (`app/core/vault.py`); el alcance son las credenciales de conectores y de API — para los tokens bearer que no cubre, ver «Qué se cifra y dónde» | `test_secret_tenant_isolation.py`, `test_vault.py` |

### Seguridad en la transmisión · HIPAA §164.312(e) · SOC 2 CC6 { #transmission-security-hipaa-164312e-soc-2-cc6 }

| Control | Mecanismo | Sostenido por |
|---|---|---|
| TLS hacia PostgreSQL y Redis | `POSTGRES_SSLMODE`, `REDIS_SSL` (`app/core/config.py`); `doctor` informa del estado en vivo de Postgres desde `pg_stat_ssl` | Postgres, sobre una conexión real: `test_store_tls.py`; Redis, al construir la URL y en `doctor`: `test_config.py`, `test_doctor_sandbox.py` |
| Cabeceras de framing y MIME en cada respuesta; CSP en todas salvo los endpoints de la referencia de la API | `SecurityHeadersMiddleware` (`app/core/middleware.py`), cuyos `exclude_paths` quitan la CSP — no el framing ni el MIME — para OpenAPI, Swagger y ReDoc, y cuyo `img-src` es `'self' data:`, de modo que una página que sirve la API no carga ninguna imagen de otro host; más la CSP propia del frontend por deployment (`frontend/src/middleware.ts`), cuyo `script-src` lleva un nonce por petición y `'strict-dynamic'` en vez de `'unsafe-inline'` | `test_security_headers.py`, incluidos `test_an_excluded_path_keeps_its_framing_but_drops_the_csp` y `test_api_responses_load_images_from_their_own_origin_only`; `csp.test.ts`, `middleware.test.ts` |
| HTTPS y HSTS | Terminados en el reverse proxy — el `nginx/nginx.conf` incluido pone HSTS; la aplicación no, por diseño | Asunto del deployment; ver la lista de endurecimiento |
| Una dirección privada se rechaza salvo que el operador la liste | Los pasos HTTP de workflow, los conectores `git` y `web`, el cliente A2A y el flujo OAuth de MCP resuelven cada nombre, comprueban cada respuesta y se conectan a la dirección que comprobaron. El endpoint del conector `s3` y la URL propia de una conexión MCP se comprueban al guardar y se resuelven de nuevo al usarse, así que no se fija ninguna dirección para ellos, y un nombre de la lista que aún no se resuelve se puede guardar igualmente ([los bordes que quedan](mcp.md#every-url-in-that-flow-is-checked-not-just-the-one-you-typed)). `OUTBOUND_PRIVATE_ALLOWLIST` (vacía por defecto) admite hosts y redes privados con nombre, pero solo para una cadena de peticiones cuya primera URL la necesita, así que la redirección, los metadatos OAuth, la tarjeta A2A o el rastreo de un sitio público no pueden dirigir una petición a un host de la lista. Las direcciones de loopback, link-local, multicast y de metadatos de la nube siguen rechazadas sea cual sea la lista, se rechaza un nombre con una respuesta privada que no esté en la lista, y el arranque rechaza una entrada que alcance esas direcciones o que nombre, por nombre o por dirección, la base de datos, Redis o la propia API. Toda cuenta de toda organización alcanza cualquier puerto de un host admitido, así que un servicio de la lista debe comprobar su propia credencial, y una URL enlazada desde un disparador público o desde los argumentos de una herramienta de un agente puede nombrar cualquier host de la lista | `test_private_allowlist.py`, `test_workflow_http_private_allowlist.py`, `test_ssrf.py`, `test_pinned_http.py`, `test_config.py`, `test_doctor_private_network.py` |
| Un run aislado no envía nada fuera del despliegue | Los evals, la búsqueda de variantes de Improve y las comprobaciones de cambios de skills ejecutan texto que nadie ha revisado todavía, así que solo ejecutan una lectura cuando está en una lista escrita de lecturas de datos propios de este despliegue (`LIVE_IN_ISOLATION`), o una herramienta MCP marcada como de solo lectura y de mundo cerrado en una conexión en la que el operador activó la confianza en esas marcas. Una obtención de página o una búsqueda web, la API de una plataforma de chat, una herramienta MCP de mundo abierto y una tarea para el agent de otro sistema se retienen y se registran con el motivo `external`; una obtención o búsqueda ejecutada por el provider se construye como propia de este despliegue para que el guardián la vea, y el delegado de un agent remoto se construye sin su endpoint ni su clave (`app/agents/isolation.py`, `app/services/agent_runner.py`). Véase [Entornos](environments.md#in-an-eval) | `test_isolation.py::TestWhatReachesOutside`, `::TestTheListOfLiveReads`, `::TestRemoteDelegates`, `test_external_agents.py`, `test_subagent_resolution.py::test_a_delegates_own_remote_agent_is_held_one_level_down` |
| Las páginas escritas por agents no pueden alcanzar la consola | Una [aplicación](artifacts.md) publicada se sirve desde una ruta sin cookies tras un token firmado de vida corta, bajo `Content-Security-Policy: sandbox` sin `allow-same-origin` — un origen opaco — ni `allow-popups`, más `connect-src 'none'`, ninguna fuente remota salvo la ruta de bibliotecas del propio despliegue, y `frame-ancestors` nombrando solo la consola (y, para una página pública que se puede incrustar, el documento de incrustación y los sitios listados); un enlace de la página se abre solo después de que una persona confirme su dirección, y un seguimiento que pide se envía solo después de que una persona lo lea y haga clic en *Enviar*; la única excepción para imágenes es la propia ruta de teselas del despliegue, que toma tres números comprobados y trae la tesela del servidor que nombra `VISUAL_MAP_TILES`, así que una página nunca llega a ese servidor; opcionalmente desde su propio dominio registrable (`ARTIFACT_ORIGIN`); una dirección pública lleva los registros de la página solo [como se indica abajo](#public-data), y la de un miembro los lleva solo como describe [la sección de abajo](#a-pages-data-and-its-address); un refresco lo obtiene la consola desde una ruta de datos tras la propia sesión del lector y lo envía a la página, con un nonce que empareja cada respuesta con su carga de página (correlación, no control de acceso) | `test_artifact_routes.py::TestTheContentRoute`, `test_artifact_service.py::TestThePolicy`, `test_artifact_pages.py`, `test_map_tiles.py`, `test_tile_proxy.py`, `artifacts.test.tsx`, `visual-frame.test.tsx`, `visual-panel.test.tsx`, `csp.test.ts`, `test_artifact_data.py`, `test_artifact_bindings.py` |
| Límites de peticiones en las superficies públicas | Límites sobre Redis en la API de runs, el widget embed, las páginas alojadas, los enlaces públicos de aplicaciones y sus direcciones de contenido firmadas, la ruta de datos en vivo de una página y sus cargas con datos inyectados — 30 cargas por minuto por lector, una en curso por lector y un tope por proceso; las solicitudes para compartir una página — 10 por hora por persona y organización (`app/services/rate_limit.py`); con Redis caído, el suelo del límite de peticiones y el límite de cargas en curso cuentan por worker de la API, y el tope por proceso sigue acotando cada worker; límites por remitente en los bots de canal (`app/services/channels/router.py`) Los enlaces firmados a medios generados para visitantes de páginas alojadas también tienen un límite por enlace. | `test_rate_limited_surfaces.py`, `test_artifact_data.py`; el límite del bot de canal está implementado, pero poco testeado |
| Los datos de un enlace público necesitan a la organización y al propietario | A los visitantes anónimos de un enlace o un embed se les sirven los registros de una página solo mientras se cumplen el interruptor `public_live_data` de la organización (desactivado por defecto, cambiado por un Owner o Admin como uno mismo, auditado) y el consentimiento público de la página (el del propietario o el de un Owner o Admin, como uno mismo, ligado a la huella de la query y a un digest de la audiencia), más el consentimiento de los miembros y el acceso del propietario; cada carga vuelve a comprobar la clave del enlace (`pk`), la caducidad, el digest de la contraseña (`pw`) y la versión servida antes de la caché; el consentimiento lo borran el enlace desactivado, una contraseña quitada, un sitio web que incrusta nuevo, un propietario nuevo, un consentimiento de miembro retirado y un archivado; ninguna herramienta de agent alcanza el interruptor ni el consentimiento | `test_artifact_public_data.py`, `test_artifact_public_serving.py`, `test_artifact_routes.py`, `test_services_organizations.py` |
| Los datos públicos se leen en una caché acotada y en proceso | Las lecturas de una página pública se guardan 30 s en la memoria del proceso de la API, nunca en Redis, dentro de `ARTIFACT_PUBLIC_DATA_CACHE_BYTES`; solo una carga que tiene que leer de las tablas cuenta una vez contra `RATE_LIMIT_ARTIFACT_PUBLIC_DATA_PER_MINUTE` por página; una lectura no disponible nunca se guarda | `test_artifact_public_serving.py`, `test_artifact_public_data.py` |
| Los datos de una página vinculada se leen con la autoridad del propietario, y solo el propietario los comparte | A cada lector se le sirven los registros de la página mediante sus page queries, leídos con el acceso del **propietario** de la página y nunca guardados en ella. El propietario debe ser un miembro activo que lea cada tabla que alcanza la query, en cada carga (`creator_gone`, `creator_lost_access`); a quien publica se le exige lo mismo al publicar; una columna o tabla que cambió desde la publicación no sirve nada (`source_changed`). Los registros llegan a cualquiera más allá del propietario y de los roles que leen todas las tablas solo mientras se mantiene el consentimiento por versión del propietario; a la audiencia nunca se le sirve una versión sin consentimiento | `test_artifact_consent.py`, `test_artifact_consent_actions.py`, `test_artifact_bindings.py`, `test_artifact_service.py`, `test_artifact_data.py` |
| El consentimiento es un acto propio del propietario | Confirmar datos, activar el consentimiento automático, conceder `edit_data` y entregar una página se hacen con sesión iniciada como la persona, nunca suplantando y nunca mediante una herramienta de agent; un Owner o Admin puede confirmar por el propietario y se audita que lo hizo; la confirmación lleva la huella de lo que se mostró a la persona y se rechaza si las queries cambiaron | `test_artifact_consent_actions.py`, `test_artifact_consent.py` |
| Ampliar una página vinculada está vigilado | Una visibilidad más amplia, una concesión nueva o un nivel más alto en una página que lee datos requiere al propietario (o a un Owner o Admin) y un consentimiento vigente; el intento de cualquier otro editor, y una llamada a `share_artifact`, se presenta como solicitud y no aplica nada | `test_sharing.py`, `test_artifact_service.py`, `test_artifacts_capability.py` |
| Un run sin una persona detrás no vincula ni inicia nada | Un binding de página solo puede publicarlo un run que actúe en nombre de un miembro: el miembro con sesión iniciada (chat web, API HTTP), un remitente de canal vinculado o el creador de una programación. Un visitante de un widget, un embed o una página alojada, un remitente de canal no vinculado, la entrega de un trigger de eventos de un agent (GitHub, correo, relé de webhooks) y un run de workflow admitido por una puerta pública no cuentan. Las puertas públicas son un webhook, un formulario público, un mensaje de canal, un mensaje de Gmail y un evento de GitHub. El origen sigue a la cadena: un workflow llamado, un run disparado por una tabla o por un fallo bajo un run público, un reintento de cualquiera de ellos y un run disparado por una tabla a partir de un registro que escribió un run sin un miembro detrás se ejecutan todos sin persona. `run_workflow` y las herramientas de vistas guardadas se rechazan ahí | `test_artifact_bindings.py`, `test_workflow_calls.py`, `test_table_triggers.py` |
| Un enlace de embed filtrado acota lo que pueden costar las llamadas | Los inicios de llamada de voz se limitan por dirección, por enlace y por sujeto `jwt`, como mucho hay `VOICE_MAX_CALLS_PER_EMBED` llamadas abiertas en un embed, y cada una está acotada por el tope de llamada y el budget (`app/services/rate_limit.py`, `app/services/voice/starter.py`) | `test_rate_limit.py`, `test_voice_starter.py`, `tests/integration/test_voice_call_slot.py` |
| Un dictado cuesta como mucho su duración máxima | Por defecto solo WAV PCM de 16 bits, mono y 16 kHz: leído de forma estricta, con sus muestras contadas y rechazado por encima de `dictation_max_seconds` antes de llamar al proveedor, y enviado tras una cabecera que construye el servidor (`app/services/ml/pcm_wav.py`, `MLService.transcribe_dictation`). WebM, Ogg y MP4 solo cuando un app admin activa `dictation_compressed_audio`, tras un diálogo que nombra el riesgo | `test_pcm_wav.py`, `test_ml_service.py`, `dictation-audio-card.integration.test.tsx` |

### Los rechazos como conjunto { #the-refusals-as-a-set }

Los tests de rechazo de arriba llevan el marcador `security`. `make test-security`
ejecuta todo el conjunto, y CI publica la lista recogida como artefacto
`security-tests.txt` en cada ejecución del backend (#1417) — así los rechazos se
pueden contar y leer, en vez de darlos por supuestos. Un test cuyo nombre o módulo
mencione un tenant, un permiso, un budget, una aprobación, un secreto o texto en
claro y no lleve el marcador hace fallar `tests/test_security_marker.py`, que
mantiene la lista completa a medida que crece la suite.

## El perfil HIPAA, y lo que no afirma { #the-hipaa-profile-and-what-it-does-not-claim }

Una revisión de seguridad no pregunta «¿es este software conforme?». HHS no
certifica software alguno y la OCR no reconoce certificaciones privadas.
Pregunta **¿podemos ejecutar esto dentro de nuestro entorno conforme, y podéis
demostrarlo?** — y la respuesta es una configuración que viene con el producto
más un comando que comprueba un despliegue en marcha contra ella (#1448).

```bash
uv run agenticos cmd doctor --profile hipaa
```

Una fila por control, cada una nombrando el ajuste que lo satisface o el que no,
y salida distinta de cero ante cualquier fallo, para que corra en la CI del
propio cliente. La configuración es `deploy/profiles/hipaa/`: una superposición
de compose que se niega a arrancar sin los ajustes que no puede poner por
defecto, y un archivo env comentado.

**Este párrafo se lee del tirón junto al perfil.** Responde a las salvaguardas
**técnicas**, §164.312, y solo a ellas. Las salvaguardas administrativas
(§164.308 —análisis de riesgos, formación del personal, política sancionadora,
plan de contingencia, acuerdos de business associate) y las físicas (§164.310)
son de la operadora y lo seguirán siendo. Un perfil que insinuara otra cosa sería
una afirmación que nadie puede sostener.

### La hoja { #the-sheet }

| Control | Salvaguarda | Lo satisface |
|---|---|---|
| `postgres-tls` | §164.312(e)(1) | `POSTGRES_SSLMODE=verify-full`. `require` cifra y no verifica certificado alguno, así que el perfil no lo acepta |
| `redis-tls` | §164.312(e)(1) | `REDIS_SSL=true`. Ambos almacenes han de ser los tuyos: los `db` y `redis` incluidos no tienen listener TLS, así que la superposición se niega a arrancar sin `POSTGRES_HOST` y `REDIS_HOST` |
| `browser-tls` | §164.312(e)(1) | `FRONTEND_URL` y `PUBLIC_BASE_URL` en https, con tu proxy inverso terminándolo. Atestiguado, y una dirección http aquí se **rechaza**: cualquier otro control puede pasar mientras un inicio de sesión cruza la frontera del cliente en texto plano |
| `vault-key` | §164.312(a)(2)(iv) | Una clave maestra del vault de al menos 64 caracteres. HKDF deriva de cualquier cosa una clave de envoltura del tamaño correcto y no puede añadir entropía a un secreto adivinable |
| `content-at-rest` | §164.312(a)(2)(iv) | **De la operadora.** Los datos de Postgres, el volumen de medios y la raíz de workspaces del sandbox los cifra un volumen o un disco, no esta aplicación |
| `local-model` | §164.312(e)(1) | Todo perfil de modelo servido desde tu propia red. Se analiza el **nombre de host** —una dirección privada, `localhost`, un `ollama`/`litellm`/`vllm` a secas, o un nombre `.internal`/`.local`/`.svc`—, así que `https://ollama.vendor.example` no es local, y uno sin `base_url` es, por definición, la API pública del proveedor |
| `traces-local` | §164.312(e)(1) | `LOGFIRE_TOKEN` sin definir **y** ningún agente publicado ni entorno con nombre que lleve su propio token de trazas: cada uno engancha su exportador, y `observability.content` es `full` por defecto |
| `private-network` | §164.312(e)(1) | `OUTBOUND_PRIVATE_ALLOWLIST` y `MCP_ALLOWED_HOSTS` vacías. Cumplido cuando lo están: ningún paso HTTP de workflow, fuente git, web o S3, llamada A2A o conexión MCP alcanza una dirección privada. Con entradas en cualquiera de las dos se atestigua y la hoja nombra cada lista con sus entradas y su alcance: todo miembro de toda organización puede alcanzar esos hosts, y que cada uno compruebe su propia credencial lo debe evidenciar el operador |
| `sso` | §164.312(d) | `OIDC_ISSUER`, configurado solo por discovery: el issuer es la única URL, y los endpoints de autorización, token y JWKS salen de su `.well-known/openid-configuration` - o `KERBEROS_ENABLED`, el inicio de sesión con el propio ticket del dominio. Sin ninguno de los dos, el control está incumplido y la hoja lo dice: con `LDAP_URL` solo, dice que las contraseñas son las del directorio pero se teclean aquí sin inicio de sesión único, y si no, que la gente entra con contraseñas que este despliegue guarda. Este control cubre el inicio de sesión único. Consulta la [configuración de OIDC](configuration.md#single-sign-on-generic-oidc) para MFA con el proveedor y la [verificación en dos pasos](deployment.md#local-two-step-verification) para cuentas locales |
| `signup` | §164.312(a)(1) | `invite_only` o `closed` |
| `audit-retention` | §164.312(b) | Un suelo de auditoría de al menos 2190 días — los seis años de §164.316(b)(2) |
| `audit-chain` | §164.312(c)(1) | La cadena de hashes y su checkpoint. Detección, no prevención — véase [Controles de auditoría](#audit-controls-hipaa-164312b-soc-2-cc7) |

Tres resultados, y el del medio pesa. `ok` y `!!` son respuestas de este código.
`--` es un control que de verdad es de la operadora, **nombrado** en vez de
aprobado en silencio —una hoja que se saltara lo que no puede ver se leería como
completa y no lo estaría— y no hace fallar el comando, porque un control que
desde aquí nadie puede evidenciar es uno que nadie podría aprobar nunca.

### Quién es la business associate { #who-is-the-business-associate }

Una clienta que ejecuta esto en su propia infraestructura recibe software. Nadie
de aquí toca su PHI y no hace falta acuerdo alguno. Un despliegue que otra parte
opere para ella convierte a esa parte en business associate, y eso es un contrato,
no una casilla de configuración.

### Por qué el perfil usa por defecto un modelo local { #why-the-profile-defaults-to-a-local-model }

Un modelo alojado se lleva el contenido de cada ejecución, así que usarlo implica
un acuerdo con ese proveedor — y esos acuerdos son más estrechos de lo que la
gente supone. Una organización con HIPAA habilitado en un proveedor grande suele
excluir la ejecución de código y la descarga web, que es exactamente la forma de
las capabilities `sandbox`, `code_execution` y `web_fetch`. Quien firma uno y
luego construye un agente sobre ellas se entera durante un incidente.

La inferencia local elimina la pregunta, y por eso es el valor por defecto del
perfil y no una sugerencia.

## Resumen { #recap }

- Confía en la infraestructura del operador; no confíes en ninguna petición que
  entre en ella. Las fronteras que importan son navegador → BFF → API → almacén,
  y API/worker → terceros. El BFF reenvía la cookie de sesión; la API es donde se
  verifica una petición.
- Los únicos datos que salen son los que el deployment configuró para que
  salieran — proveedores de modelos, canales, servidores MCP, proveedores de
  búsqueda y de embeddings, y Logfire — que es opcional y, en cuanto se pone un
  token a nivel de deployment, traza todos los runs que sirve el proceso de la
  API, con el contenido de todo agent que no haya pedido `none`.
- Las credenciales de conectores y de API están selladas por organización en el
  único vault; los tokens bearer de vida corta y el resto del contenido en reposo
  (mensajes, RAG, sandboxes) no lo están. Los archivos subidos son lo que se ha
  movido: `FILE_STORAGE_BACKEND=s3` los pone en un almacén de objetos que cifra
  cada escritura.
- Cada control de la matriz nombra un mecanismo y un test, y nombra sus huecos en
  la misma frase — la evidencia de manipulación enlaza la issue que la
  construiría.
- Informa de vulnerabilidades y ejecuta la lista de endurecimiento desde
  [`SECURITY.md`](https://github.com/vstorm-co/agenticos/blob/main/SECURITY.md);
  lee [Protección de datos](data-protection.md) y [Licencias](licenses.md) junto a
  esta página.

## Verificar imágenes publicadas { #verifying-published-images }

El workflow de publicación firma cada digest de manifiesto multiplataforma con Cosign sin claves mediante OIDC de GitHub Actions. Los builds nuevos incluyen procedencia BuildKit; una imagen reutilizada conserva su procedencia original. La firma acredita la publicación mediante este workflow, no una nueva compilación. Las imágenes históricas sin firma requieren publicarse de nuevo mediante el workflow actualizado.

Verifique el digest que va a desplegar, el emisor GitHub y la identidad exacta del workflow. En una ejecución de release, sustituya `refs/heads/main` por su `refs/tags/vX.Y.Z`. No acepte cualquier identidad de certificado ni verifique solo una etiqueta mutable.

```bash
IMAGE_DIGEST=sha256:...
cosign verify \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  --certificate-identity https://github.com/vstorm-co/agenticos/.github/workflows/images.yml@refs/heads/main \
  "ghcr.io/vstorm-co/agenticos-backend@$IMAGE_DIGEST"
```

Compose y el script de despliegue no exigen automáticamente la verificación de firmas. Un fallo de verificación debe detener el despliegue controlado por el operador. Los SBOM de release siguen siendo inventarios separados.
