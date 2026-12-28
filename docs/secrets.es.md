---
source_sha: "691864d0f4d3"
---

# Secretos y el vault { #secrets-and-the-vault }

!!! abstract "Un módulo, y deliberadamente ningún segundo mecanismo"

    Toda clave de provider, todo token de bot de canal, toda credencial MCP y
    toda clave de API de terceros de esta plataforma pasa por
    `app/core/vault.py`. Añadir una segunda forma de guardar una credencial en
    reposo es el defecto que dos migraciones eliminaron.

    La excepción explícita es el almacén nativo de suscripciones de CLIProxyAPI descrito a continuación.

## Almacén nativo de suscripciones { #native-subscription-store }

Las cuentas de suscripción de CLIProxyAPI son una excepción a la regla de Vault aprobada por el mantenedor. El almacén nativo en `subscription_accounts` conserva tokens del proveedor, estado de cuentas, diarios de renovación, `keys.json` y `config.yaml`. El binario gestiona inicio de sesión, renovación y recuperación; guardar en Vault solo al apagar podría perder tokens rotados o recibos de renovación tras un fallo. Un adaptador completo de Vault debe cubrir todas las mutaciones persistentes y el diario antes de sustituir este almacén.

Los directorios usan `0700` y los archivos de configuración y claves `0600`; los procesos se aíslan por organización, persona y generación de membresía y escuchan en loopback. Esto no cifra el volumen ni sus copias de seguridad, no vincula criptográficamente los archivos a su propietario ni participa en la rotación de claves de Vault. Protege todo el volumen como credenciales y cifra almacenamiento y copias según tus requisitos. Las demás claves de modelos y credenciales de conectores siguen usando Vault.

## En la consola { #in-the-console }

Vault muestra las claves, tus cuentas conectadas y las cuentas de la organización en una sola tabla. **Añadir clave** guarda una credencial; **Conectar cuenta** permite elegir tu propia cuenta o, con permiso, una cuenta de la organización. Cada fila conserva su acceso y sus acciones: compartir o rotar una clave, o volver a conectar o desconectar una cuenta. Los tokens OAuth permanecen ocultos y desconectar una cuenta requiere confirmación.

## Cifrado de sobre { #envelope-encryption }

Cada secreto se sella con su propia clave de datos aleatoria. Esa clave de datos
se sella con una clave derivada de la clave maestra **y del scope al que
pertenece el secreto** — una organización, o el miembro al que pertenece una
conexión personal.

```mermaid
flowchart LR
    M["VAULT_MASTER_KEY<br/><i>version n</i>"] --> K
    S["the owning scope<br/><i>org id, or member id</i>"] --> K
    K["derived key"] -->|wraps| D["a random data key<br/><i>one per secret</i>"]
    D -->|seals| C["the ciphertext<br/><i>+ key_version</i>"]
```

De ahí se siguen dos propiedades, y ambas son la razón de esta forma:

!!! success "Un texto cifrado no se puede mover entre propietarios"

    Incluso con acceso completo a la base de datos, una fila copiada de la
    organización A a la organización B no se puede desenvolver. Aquí el
    aislamiento entre inquilinos es criptográfico, no una cláusula `WHERE` que
    alguien podría olvidar.

**La clave maestra es rotable.** Nunca cifra directamente una carga útil, solo
claves de datos, de modo que rotarla vuelve a envolver un blob pequeño por
secreto en lugar de volver a cifrar cada valor. Cada sobre registra la
`key_version` que lo selló, y eso es lo que hace posible una rotación por etapas.

El vault no decide nada sobre *quién* puede leer un secreto — de eso se encarga
la [capa de permisos](permissions.md). Solo garantiza que un secreto en reposo
es ilegible sin la clave maestra e inservible fuera del scope para el que fue
sellado.

## Cómo llegó a ser un único mecanismo { #how-it-became-one-mechanism }

Esa frase de arriba necesitó dos rondas para volverse cierta, y la historia
merece un minuto porque es la forma misma del error.

**Antes eran tres los mecanismos que guardaban secretos en reposo, y solo uno
ataba un texto cifrado a su propietario.** Las claves de provider pasaban por el
vault, los tokens de bot de canal por una única clave Fernet común a todo el
despliegue, y los tokens MCP por otra. Un token de Slack se podía copiar de la
fila de una organización a la de otra y descifraba. Una migración eliminó esos
dos, antes de que la cadena se aplastara en `0001_baseline`.

**Un cuarto sobrevivió a aquello, y le sobrevivió unos meses a la frase que tenía
encima.** `app/core/crypto.py` mantenía una única clave Fernet común a todo el
despliegue sobre los campos de credenciales de `sync_sources.config` — el JSON de
la cuenta de servicio de Google y el par de claves de AWS con el que se autentica
un conector de sincronización de RAG.

Era honesto consigo mismo en su propio docstring, y aun así era un segundo
mecanismo, de modo que quien leyera «no hay un segundo mecanismo» se equivocaba
respecto a una tabla.

Lo que lo mantuvo vivo fue un problema de orden, no un desacuerdo: un sobre se
deriva del id de su propietario, y `sync_sources.organization_id` era nullable
porque la CLI creaba filas sin ella.
[#707](https://github.com/vstorm-co/agenticos/issues/707) le dio una organización
a `rag-source-add`, `0042_sync_source_secret_id` hizo que la columna lo dijera, y
[#937](https://github.com/vstorm-co/agenticos/issues/937) borró el módulo.

**Una fuente de sincronización ahora referencia por id un secreto del vault**, tal
como hacen `ModelProfile.secret_id` y `CapabilityBindingSpec.secret_id`, y su
`config` solo guarda lo que un conector necesita para *encontrar* los documentos.

Dos consecuencias más allá de la criptografía, y son las que nota quien opera la
plataforma: una credencial se añade una vez y la reutiliza cada fuente que la
necesita, en lugar de pegarse en cada fuente y rotarse en otros tantos sitios; y
aparece en la página Vault como todo lo demás, así que «¿tiene esta organización
una credencial de Google?» tiene respuesta.

## Los kinds { #kinds }

Un secreto no siempre es una cadena, y meter a la fuerza toda credencial en un
único campo «API key» produce un formulario que alguien rellena correctamente y
del que sale igualmente una credencial que falla en el primer run. Por eso un
secreto tiene un **kind**, y el kind decide qué campos existen.

| Kind | Campos |
|---|---|
| `api_key` | Un token opaco |
| `azure_openai` | Clave, endpoint, versión de API fijada |
| `aws_credentials` | Access key id, secret access key, región, session token opcional |
| `gcp_service_account` | El JSON de la cuenta de servicio, validado al entrar |
| `github_oauth_app` | El client id público de una GitHub OAuth App y su secreto |
| `git_token` | Un access token para git sobre HTTPS, y el único host al que puede enviarse |
| `entra_app` | El tenant id, el client id y el client secret de un registro de aplicación de Microsoft Entra |
| `dropbox_app` | La clave y el secreto de una app de Dropbox, y el refresh token que una cuenta de Dropbox le concedió |
| `http_credential` | Un token que envía un paso HTTP de un workflow, un nombre de usuario opcional y los orígenes a los que puede enviarse |
| `webhook_credentials` | Nombre de usuario y contraseña de solo escritura para Basic Auth de webhooks entrantes, sin pista del valor; no sirve para solicitudes HTTP salientes |
| `smtp_account` | Servidor SMTP, puerto, TLS, remitente y credenciales sellados juntos para el correo de workflows |
| `microsoft_oauth_app` | Los mismos tres campos, para un registro de aplicación con el que inician sesión las personas |
| `openai_codex` | Un inicio de sesión de ChatGPT: un access token, un refresh token y el id de cuenta |
| `none` | No es un secreto — la marca para un endpoint que no necesita credencial |

**Fuentes de eventos reutilizables.** La fuente puede referenciar un secreto de Vault visible para la organización mediante `credentials.vault_secret_id`. La autenticación de proveedor, HMAC y por clave API usa `api_key`; Basic Auth entrante usa `webhook_credentials`. La fuente consulta el valor actual en cada entrega, por lo que la rotación en Vault no requiere copiar credenciales a fuentes ni definiciones de workflows. Seleccionar la clave exige `secrets:view`; se rechazan claves personales, de otra organización o incompatibles. `webhook_credentials` no sustituye a `http_credential`, limitado por orígenes, para solicitudes HTTP salientes.

`github_oauth_app` lo gasta la plataforma en lugar de elegirlo una persona — el
flujo de conexión con GitHub lo lee en el servidor para ejecutar el intercambio de
tokens —, así que tiene que ser **visible para la organización, y tiene que haber
exactamente uno**: la credencial privada de un miembro nunca se usa en silencio
para la conexión de toda la organización, y con dos apps visibles para la
organización guardadas la conexión se rechaza (nombrando ambas) en lugar de
quedar atada al nombre que ordene primero.

La misma regla - **solo visibles para la organización** - cubre la clave de API
con la que se envían la configuración por defecto de voz a texto de la
organización y el par de transcripción propio de un bot de canal: la plataforma
la gasta en el dictado de cada miembro y en cada nota de voz que recibe un bot,
así que la clave privada de un miembro se rechaza al guardar cualquiera de los
dos, y una clave que se vuelve privada después deja de usarse. A diferencia de
`github_oauth_app`, estas claves se nombran por id, así que puede haber varias
guardadas a la vez.

El selector de claves identifica las claves visibles que son privadas o están
compartidas solo con algunas personas y explica que primero deben compartirse
con la organización. Identifica por separado el inicio de sesión de ChatGPT:
permite acceder a modelos mediante una suscripción de ChatGPT y no sustituye
una clave de API de OpenAI para las funciones de voz. El selector nunca cambia automáticamente el acceso.

`git_token` lleva su host porque una fuente de sincronización Git envía el token a
una URL que elige quien edita la fuente. Atado al host con el que se añadió, el
token no puede dirigirse a otro servidor editando la fuente, y ninguna otra clave
puede ocupar su lugar.

`http_credential` es la regla de `git_token` para un paso [`http.request`](reference/workflow-nodes.md#http-request) de un workflow: la URL del paso la escribe quien edita el workflow, y puede venir de la entrada de un run, así que los orígenes a los que puede ir el token se sellan con él, como `https://api.example.com`. El paso comprueba el origen de la URL que va a llamar, y de cada redirección que sigue, y no envía el token a ningún otro sitio. Ningún otro tipo de secreto puede sustituirlo.

El campo de secreto de un paso de workflow ofrece **New secret**: el propio
formulario del vault, fijado al tipo que acepta el campo y guardado como `custom`,
el único propósito que admite cualquier forma. El secreto nuevo queda elegido al
guardar. Su valor va al vault y a ningún otro sitio, y el grafo guarda solo su id.

`entra_app` es la identidad con la que inicia sesión una fuente de sincronización
de SharePoint u OneDrive. Su alcance se fija en Microsoft Entra, no aquí: los
permisos de Graph que consintió un administrador deciden qué sitios puede leer, y
un token no dice cuáles son. Concédele `Sites.Selected` sobre el único sitio que
lee la fuente — consulta [Configurar SharePoint y
OneDrive](howto/configure-sync-sources.md#sharepoint-and-onedrive-setup). Su pista
son los cuatro últimos caracteres del client id, que es público, y no del secreto.

`dropbox_app` es la identidad con la que inicia sesión una fuente de
sincronización de Dropbox. Su alcance lo fijan la Dropbox App Console y la cuenta
que la autorizó: una app App folder solo lee su propia carpeta, y una app Full
Dropbox lee todo lo que esa cuenta puede abrir. Consulta [Configurar
Dropbox](howto/configure-sync-sources.md#dropbox-setup). Los tres campos se sellan
juntos, porque un refresh token no sirve de nada sin la app para la que se emitió.
Su pista son los cuatro últimos caracteres del app key, que es público. Se guarda
[autorizando la app](#authorizing-a-dropbox-app), o pegando un refresh token. Un
access token de corta duración, que empieza por `sl.`, se rechaza.

`microsoft_oauth_app` tiene los mismos campos y se gasta de otra manera: el flujo
de conexión del trigger de Outlook inicia sesión de una persona a través de él, con
el `Mail.Read` y el `Mail.ReadWrite` delegados de quien consiente - su propio buzón y los compartidos que
ya puede abrir -, mientras que un `entra_app` actúa con los permisos de aplicación
concedidos para todo el inquilino. Como `github_oauth_app`, debe ser visible para
la organización y debe haber exactamente uno. Consulta
[Outlook](triggers.md#outlook-1-minute-and-no-secret-anywhere).

`openai_codex` es el único kind que nadie teclea. Se guarda [iniciando sesión con
ChatGPT](models.md#running-on-a-chatgpt-subscription), y cambia mientras se usa:
cada renovación gasta el refresh token, así que el par nuevo se vuelve a sellar
bajo el mismo id. Su pista son los cuatro últimos caracteres del id de cuenta.
Cuando un inicio de sesión deja de funcionar, **Reconnect** vuelve a iniciar
sesión en su lugar.

`aws_credentials` es el caso más claro de por qué existen los kinds: el access key
id no es secreto y el secret access key sí lo es, y un único campo no puede
expresar eso. `gcp_service_account` se valida al pegarlo porque el modo de fallo
de uno malformado es un error de autenticación horas después, sin nada que apunte
de vuelta al pegado que lo causó.

`none` es lo que guardas para Ollama en localhost. Es un kind y no una cadena
vacía para que el resolver pueda decidir sobre un conjunto total — y porque el
vault se niega a sellar un valor vacío. Solo el runtime puede contener `none`;
nadie puede guardar uno, y eso es lo que mantiene «un secreto sin valor» fuera del
schema de la API.

Todo campo que autentica — una clave de API, un secret access key, un client
secret — debe tener al menos ocho caracteres. El listado muestra los últimos
cuatro caracteres de una credencial como pista, así que un valor más corto
quedaría publicado entero por su propia pista; el mínimo también atrapa un pegado
truncado mientras el formulario sigue abierto.

### Autorizar una app de Dropbox { #authorizing-a-dropbox-app }

Una credencial `dropbox_app` se añade autorizando la app en Dropbox, no copiando un
token. El diálogo del vault pide un nombre, la clave de la app y su secreto, y
muestra la redirect URI que hay que registrar en la app. **Authorize with Dropbox**
lleva el navegador a Dropbox, que pide a la cuenta que permita a la app leer los
metadatos de los archivos, su contenido y la información de la cuenta
(`files.metadata.read`, `files.content.read`, `account_info.read`). Añadir una
necesita `secrets:create`. La app tiene que existir antes: [Configurar
Dropbox](howto/configure-sync-sources.md#dropbox-setup) explica cómo crearla.

Cuando Dropbox devuelve el navegador, todavía no se ha guardado nada. El diálogo
dice **Authorized with Dropbox**, y la concesión espera, sellada, durante 15
minutos:

- **Save** guarda la credencial, con el nombre y el acceso elegidos en el diálogo.
  La credencial solo existe a partir de ese momento.
- **Cancel**, o cerrar el diálogo, descarta la concesión y pide a Dropbox que la
  revoque.
- Una pestaña cerrada deja la concesión sin usar. Pasados 15 minutos, AgenticOS la
  olvida y unos 5 minutos después la revoca en Dropbox, así que una autorización
  que nadie guardó no sigue siendo válida. Empezar otra autorización reemplaza y
  revoca una concesión que siga esperando.

Una autorización que falla, o que la persona rechaza en Dropbox, no guarda nada.
El diálogo vuelve a abrirse con el nombre, la nota, el acceso y la clave de la app
ya rellenados. El secreto de la app nunca se guarda en el navegador, así que hay
que volver a escribirlo.

**Authorize again** en la fila de una credencial de Dropbox la renueva en el mismo
sitio, cuando Dropbox deja de aceptarla o después de añadir un permiso a la app.
Necesita `secrets:edit` sobre esa credencial, y tiene que aprobarla la misma
cuenta de Dropbox: una autorización de otra cuenta se rechaza y no guarda nada.

Reemplazar el refresh token de una credencial - volviendo a autorizarla o
rotándolo - o borrar la credencial revoca la autorización anterior en Dropbox. La
petición en sí no llama a Dropbox: pone en cola un job en segundo plano dentro de
la misma transacción, así que el job solo existe si el cambio se guarda. El job
revoca la autorización anterior después del guardado, funcione o no el token
nuevo, para que una credencial cambiada por algo erróneo no deje viva la
autorización anterior. Lo intenta hasta 5 veces a lo largo de varios minutos.

La
única excepción es un token que otra credencial de esta organización también
tiene: se conserva, porque revocarlo rompería esa credencial.

El vault indica cuál de las dos cosas ocurrió: **revoking** (revocando) o
**kept** (conservada). Si el job falla en su último intento, los administradores
de la organización reciben una notificación de seguridad y una entrada de
auditoría, `secret.dropbox_revocation_failed`. Entonces la autorización anterior
puede seguir siendo válida en Dropbox. Para terminarla, desconecta la app en
**Connected apps** de Dropbox y vuelve a autorizar aquí.

Hasta que el job termina, el vault guarda el token anterior sellado en el job. El
job lo borra al terminar. Una rotación de la clave maestra vuelve a envolver los
jobs en cola.

No guardes el mismo refresh token de Dropbox como credencial en dos
organizaciones. Cada organización compara tokens solo dentro de sí misma, así que
reemplazar o borrar el token en una lo revoca para ambas. Usa una autorización
por organización.

La autorización queda ligada a la persona que la empezó: un state de un solo uso
que caduca a los 15 minutos, un nonce que guarda el navegador y un verificador
PKCE que se queda en el servidor, sellado junto con el secreto de la app. No se
registra en los logs ningún state, código, verificador ni token, y una
autorización no se puede empezar ni terminar mientras se suplanta a un miembro.

## Adónde se puede enviar una clave { #where-a-key-may-be-sent }

La API propia de un provider es una dirección fija, y una clave guardada para ese
provider puede ir allí. Varios formularios toman en cambio una dirección junto a
una clave, escrita por quien los edita: el endpoint de un perfil de modelo, el
endpoint de embeddings de una colección, una conexión de servicio, un servicio de
sandbox, un agente remoto,
el gateway del agente de código, el servicio alojado o el proxy de un navegador y
un daemon `computerd`.
Ver una clave no es leerla, así que una dirección escrita junto a una clave debe
ser una guardada con el valor de la clave.

Esas direcciones son los **endpoints** de la clave: URL base introducidas con el
valor, al añadir la clave o al reemplazar su valor, y listadas en el vault. Una
petición sale con la clave solo bajo una de ellas, comparada por esquema, host,
puerto y segmentos de ruta completos, así que `https://gateway.example.com/v1/acct-1`
no cubre `.../acct-2`. Cambiarlas sin el valor se rechaza para cualquier rol, y la
entrada de auditoría nombra sus hosts. Una clave añadida desde un formulario junto a
una dirección queda guardada para esa dirección.

## Dónde se usan { #where-they-are-used }

**Providers de modelos.** Los nombra un [perfil de modelo](models.md). El gasto se
atribuye al secreto al que resolvió el run, y así «qué clave está costando más»
tiene respuesta. Asignar una clave a un perfil se la presta a todos los que se
ejecutan sobre él, así que crear o editar un perfil - su clave o su endpoint -
requiere `secrets:view` sobre esa clave, y un endpoint propio debe ser
[uno para el que la clave esté guardada](#where-a-key-may-be-sent). Una clave borrada deja sus perfiles
marcados con `missing_key` hasta que reciban otra, también uno delante de un
gateway. Solo un perfil guardado sin clave a propósito sigue ejecutándose sin
ella ([Un perfil sin clave](models.md#a-profile-without-a-key)).

**Conexiones de servicio.** Una conexión de embeddings del estilo compatible con OpenAI puede nombrar
una clave del vault, una clave de API cuyo propósito es `openai_compatible`. Solo una conexión propiedad
de la organización puede tenerla; una conexión de todo el deployment no tiene clave. Vincular una clave
es prestarla, como en un perfil de modelo: elegirla, al crear y en cada cambio de clave, exige
`secrets:view` sobre esa clave. Una clave eliminada deja la conexión rechazando con su nombre en lugar
de enviar peticiones sin ella, y el valor de la clave nunca está en la fila de la conexión, en sus
respuestas de API ni en sus entradas de auditoría. Rotar el valor en el sitio no vuelve a probar la
conexión.

**Voz a texto.** Una clave de API cuyo propósito es el proveedor, nombrada por
id junto al proveedor y el modelo allí donde se configura la voz a texto: la
configuración por defecto de la organización, la sobrescritura de un agent y el
par propio de un bot de canal. Nada busca una clave en tiempo de ejecución. La
clave de la organización y la de un bot tienen que ser visibles para la
organización; la de un agent sigue la regla del préstamo: quien publica tiene que
poder verla. El [registro de uso](ml-services.md#what-is-recorded) de cada
transcripción nombra la clave con la que se envió. Consulta
[a qué motor llega una grabación](ml-services.md#which-engine-a-recording-reaches).
La lista de agents que usan una clave no muestra este uso.

**Llamadas de voz.** La clave con la que se mantiene una
[llamada de voz](voice.md) se nombra en la tarjeta Voice del agent, junto al
provider y el modelo en tiempo real. Su propósito tiene que ser el provider y su
kind el del provider: una `api_key`, o un secreto `azure_openai` para Azure, que
lleva además el endpoint y la versión de la API. Sigue la regla del préstamo -
quien publica tiene que poder verla - y nada busca una clave en tiempo de
ejecución. La clave se desella para abrir una llamada y nunca llega al
navegador: el servidor responde a la oferta WebRTC y no se emite ningún secreto
de cliente.

Para colgar una llamada cuyo proceso murió, el barrido de voz la lee a través
de `OrganizationSecretService.voice_call_key`, un lector cuyo texto en claro va
al endpoint de colgar del provider y a ningún otro sitio. Una fila de llamada
solo guarda el id de la clave, y una clave borrada deja al agent sin poder
atender llamadas hasta que se elija otra.

**Capabilities.** Una capability declara que necesita una credencial de un *kind*
dado — nunca una instancia. El código dice «necesito una clave de API»; la
`secret_id` de un binding dice cuál. Donde el binding nombra el servicio para el
que es la clave - el provider elegido, o el único servicio de la capability, como
LlamaParse -, publicar rechaza una clave guardada para otro servicio, porque se enviaría
al provider equivocado en cada llamada. Una clave `custom`, como lo es toda clave
guardada antes de que existieran los propósitos, se acepta. Mira
[el catálogo de capabilities](reference/capabilities.md#what-a-binding-may-change).

**Conexiones MCP.** Bearer tokens y cargas útiles de OAuth, selladas a la
organización o al miembro. Mira [MCP](mcp.md#authentication). Una conexión
[archivada](mcp.md#archiving-a-connection) conserva su credencial sellada y
descarta un inicio de sesión en curso; borrarla elimina la credencial.

<a id="connected-accounts"></a>

**Cuentas conectadas.** Una cuenta de Google como la que lee una carpeta del
[terminal virtual](reference/capabilities.md#mirage), conectada desde la página del
vault. Una persona conecta sus propias cuentas, y un agent que monta «las cuentas
propias de cada persona» las encuentra cuando esa persona habla con él. Las cuentas
de la organización requieren `mcp:manage` para conectar o desconectar y
`connections:view` para listarlas, y una carpeta nombra una por su id. El
consentimiento usa el secreto `google_oauth_app` de la organización y pide Drive,
Gmail, Calendar, Docs, Sheets y Slides a la vez. Google permite negar cualquiera de
ellos, y una carpeta que necesita uno negado lo dice. La concesión es un payload de
OAuth sellado como el de una conexión MCP, y una respuesta da la dirección de la
cuenta y los scopes concedidos, nunca un token.

**Bots de canal.** Todas las credenciales de la fila, selladas a la organización
del bot bajo una misma `key_version`: el token del bot, el signing secret y el app
token de una app de Slack, y el secreto compartido contra el que se autentica un
webhook entrante — el `X-Telegram-Bot-Api-Secret-Token` de Telegram, el token de
un webhook saliente de Mattermost, el app secret y el verify token de un bot de WhatsApp, y el App Secret de un bot de Feishu o Lark y, solo para webhooks, el Verification Token sellado con él y el Encrypt Key por separado. Mira [Canales](channels.md).

**Triggers de eventos.** El secreto contra el que se verifica el webhook entrante
de un trigger de evento - la clave HMAC de GitHub, o el signing secret que envía
un relay de correo o de API - sellado a la organización y guardado en línea en la
fila del trigger junto con la `key_version` que lo selló, con la misma forma que el
signing secret de un bot de canal. Nunca se devuelve ni se registra en claro; la
verificación lo desella, compara en tiempo constante, y una entrega que falla es un
403. Mira [Conceptos](concepts.md#trigger).

**Webhooks de workflows.** La clave HMAC con la que se firman las entregas de un
webhook de workflow, generada por la plataforma, sellada para la organización y
guardada en la fila del webhook con su `key_version`. Se muestra una vez, cuando se
crea o se sustituye, y nunca más; una rotación de la clave maestra la vuelve a
envolver junto con el resto. Consulta [Workflows](workflows.md#a-webhook-or-a-schedule).

**Embeds.** Un widget `jwt` verifica los tokens de visitante contra un signing
secret HS256 que guarda el backend del cliente. Está sellado a la organización del
agent y registra su `key_version` como cualquier otra fila sellada, de modo que una
rotación de la clave maestra puede hacerle `rewrap` y el widget sigue verificando —
mientras que un embed que no hubiera registrado su versión no se podría volver a
abrir nunca tras una rotación.

Una fila con varias columnas de texto cifrado — las cuatro de un bot de canal, la
única de un embed — las sella mediante `vault.seal_fields`, que sella cada campo con
una misma versión y devuelve esa versión para guardarla: la única forma de escribir
una fila así, de manera que «sin columna de versión» y «devolver un campo a v1» ni
siquiera se puedan escribir a mano.

**Servicios de terceros.** Un pequeño catálogo de servicios para los que una
organización puede traer su propia clave:

| Servicio | Lo usa |
|---|---|
| Tavily | [`web_research`](reference/capabilities.md#web-search) |
| Brave Search | `web_research` |
| Exa | `web_research` |
| Logfire | [Observabilidad](reference/spec.md#observability) por agent — trazas a un proyecto propio |
| LlamaParse | Parseo de PDF, facturado a la clave propia de la organización |
| Docling Serve (propósito `docling`) | Parseo de documentos en un Docling Serve que aloja la organización; la clave es opcional, pertenece a una conexión de la organización y se envía como `X-Api-Key` |
| ElevenLabs | [`text_to_speech`](reference/capabilities.md#text-to-speech) — voz con las voces de la cuenta de ElevenLabs de la organización |
| BytePlus ModelArk | [`video_generation`](reference/capabilities.md#video-generation) — los modelos de vídeo Seedance de ByteDance |
| Giky API | [`video_generation`](reference/capabilities.md#video-generation) — el modelo de vídeo Wan de Alibaba, facturado a una cuenta de Giky API |

## Lo que nunca ocurre { #what-never-happens }

!!! success "Cuatro garantías, fijadas por tests y no por convención"

    Nada en claro en una respuesta, en una línea de log, en una entrada de
    auditoría ni en un spec exportado - y una capability nunca llega a saber de
    dónde salió su credencial.

- **Ninguna respuesta de la API devuelve un texto en claro.** No hay endpoint para
  ello. El servicio dueño de los secretos de la organización tiene dos lectores que
  producen uno, y ninguno de los dos se lo entrega a quien llama: el del runner,
  mientras construye un agent, y el del catálogo de modelos, que gasta un bearer
  token en una única petición saliente a un provider y devuelve los nombres de
  modelo que llegaron. Nada fuera de ese servicio abre un secreto — la ruta del
  listado de modelos lo hacía antes, y ese era el defecto de capas.
- **Ninguna línea de log ni entrada de auditoría contiene uno.** Todo campo que
  lleva un secreto es un `SecretStr` de Pydantic, de modo que las dataclasses que
  transportan credenciales se enmascaran a sí mismas en un repr — que es la vía por
  la que suele escaparse una clave en claro.
- **Ningún spec lleva uno.** Un spec de agent exportado referencia los secretos por
  id. Eso es lo que hace seguro subirlo al repositorio de git de un cliente.
- **Una capability nunca llega a saber de dónde salió su credencial**, y el modelo
  no la ve en absoluto.

Esas cuatro están fijadas por tests, no por convención.

Una credencial que alguien escribe o pega en un chat no es un secreto del vault. Sin
una regla de protección se guarda con la conversación y se envía al modelo tal como
se escribió. Con `redact_secrets_in` activado en la capability de
[reglas de protección](reference/capabilities.md#guardrails), llega al modelo y a la
conversación guardada como un marcador. Las credenciales que necesita un agent van en
el vault o en una conexión.

## Acceso { #access }

| Permiso | Concede |
|---|---|
| `secrets:view` | Ver que un secreto existe, su kind, su etiqueta |
| `secrets:create` | Guardar un secreto nuevo |
| `secrets:edit` | Rotar, borrar |
| `mcp:manage` | Las conexiones MCP de la organización y sus credenciales |
| `connections:manage` | Credenciales de toda la organización: integraciones de fuentes de sincronización y hosts de sandbox |
| `models:manage` | Perfiles de modelo: su provider, endpoint y clave |

Los scopes difieren según el rol — un Owner edita cualquier secreto de la
organización, un Member solo los suyos. Un secreto también se puede compartir con
un miembro o un agent concretos mediante una concesión sobre el recurso, que
amplía el acceso a esa única fila sin ascender a nadie. Mira
[Permisos](permissions.md).

La columna **Usada por** del Vault muestra todo lo que hace referencia a una clave
ahora: agentes, entornos, rutinas, workflows, bases de conocimiento y sus fuentes
de sincronización, perfiles de modelo, conexiones, bots de canal y la
configuración de la propia organización. Algo en el espacio propio de un miembro,
como su seguimiento o una tarea en su chat, aparece solo como «el seguimiento de un
miembro», sin nombre ni enlace. Todo lo demás que no puedes abrir tú, como el
workflow privado de otro miembro, aparece como «un workflow oculto». Las ejecuciones anteriores pagadas con una clave no
cuentan como uso.

Una clave a la que nada hace referencia se sugiere para eliminar una vez
guardada hace 30 días. Consulta
[Claves de API y claves del vault](governance.md#housekeeping-keys).

Rotar una credencial de la bóveda que usa un perfil de modelo con precios
personalizados requiere también `budgets:manage`.

## Operaciones { #operations }

La clave maestra es `VAULT_MASTER_KEY`. Recae en `SECRET_KEY` para que un checkout
recién hecho funcione sin configuración adicional, y la configuración rechaza una
clave sin fijar en todas partes salvo en `local`/`development` — staging es un
despliegue de pleno derecho y guarda habitualmente claves de provider reales, así
que recibe el mismo rechazo que producción.

!!! danger "Perder todas las claves configuradas significa que todas las credenciales guardadas se han perdido"

    No hay camino de recuperación ni copia en custodia: cada secreto hay que
    volver a introducirlo a mano. Respalda la clave en un sitio donde no esté el
    respaldo de la base de datos.

Rotar es una operación por etapas, y `VAULT_MASTER_KEYS` es la forma por etapas:
un mapa JSON de todas las versiones todavía en uso. La versión más alta sella los
secretos nuevos; las anteriores mantienen legibles las filas existentes hasta que
se vuelven a envolver. La `key_version` de cada fila sellada registra qué versión
la envolvió, y pedir una versión sin clave configurada falla nombrando la entrada
que falta, en lugar de como un error de descifrado genérico.

```bash
# 1. Configure both keys — the old one as the version that sealed today's rows,
#    the new one above it — and unset the single VAULT_MASTER_KEY.
#    VAULT_MASTER_KEYS={"1": "<old>", "2": "<new>"}
# 2. Prove every stored envelope opens before anything moves:
uv run agenticos cmd vault-rotate --dry-run
# 3. Re-wrap every sealed row to the new version:
uv run agenticos cmd vault-rotate
# 4. Once it reports zero failures, drop version 1 from VAULT_MASTER_KEYS.
```

!!! warning "No elimines la clave antigua hasta que `vault-rotate` informe de cero fallos"

    Una fila que falla queda nombrada y tal como estaba, y el comando termina con
    un código distinto de cero - eliminar la versión 1 en una rotación parcial
    deja esas filas ilegibles.

`vault-rotate` recorre todas las tablas que guardan sobres y mueve los textos
cifrados de cada fila junto con su columna de versión, o no los mueve en absoluto.
Una fila que no guarda ningún sobre pero nombra una versión — una conexión cuyas
credenciales se vaciaron — también ve esa declaración movida a la versión actual,
para que el siguiente secreto sellado en ella caiga sobre una clave que todavía
existe. Solo se vuelve a sellar la clave de datos envuelta — las cargas útiles
quedan intactas, y eso es lo que hace barata la rotación.

```bash
uv run agenticos cmd doctor    # says whether a dedicated key or the SECRET_KEY fallback seals the vault
```

`make platform-bootstrap BOOTSTRAP_API_KEY=sk-...` guarda por ti la primera clave
de provider. Mira [Configuración](configuration.md) para el entorno, y la
[lista de comprobación para producción](configuration.md#production-checklist) antes
de salir a producción con un valor por defecto generado.

## Resumen { #recap }

- **Un módulo**, `app/core/vault.py`. No hay un segundo mecanismo, y añadir uno es
  el defecto que dos migraciones eliminaron.
- Un secreto se sella con su propia clave de datos, envuelta por una clave derivada
  de la clave maestra **y del scope propietario** — así un texto cifrado no puede
  moverse entre propietarios.
- Un secreto tiene un **kind**, porque `aws_credentials` son cuatro campos y uno de
  ellos no es secreto.
- Cuatro garantías, fijadas por tests: nada en claro en una respuesta, un log, una
  entrada de auditoría o un spec exportado.
- La rotación es **por etapas** — configura ambas versiones,
  `vault-rotate --dry-run`, rota, y luego elimina la clave antigua cuando informe
  de cero fallos.


El consentimiento de fuentes A2A externas también vincula la generación de autorización de la credencial de bóveda referenciada. Sustituir el valor invalida la revisión aunque conserve su identificador. Cambiar el nombre y mantener las claves de cifrado conserva esa generación. Las revisiones A2A existentes requieren una nueva revisión tras actualizar.

## Copilot OAuth { #copilot-oauth-storage }

Los tokens OAuth personales Copilot usan el almacén existente cifrado para el usuario, sin claves de organización de respaldo. La autorización está vinculada a propietario, tenant y agente y caduca en Redis; los tokens no aparecen en respuestas API ni auditoría. Nuevos accesos, sustitución de clave y desconexión avanzan una generación en la misma transacción. Estos metadatos sobreviven al borrado de la clave para rechazar concesiones antiguas, se exportan sin el valor de generación y se eliminan con la membresía o el usuario. Desconectar elimina la credencial local; revoca la aplicación OAuth por separado en GitHub.

Antes de cada solicitud al modelo, las credenciales personales de Copilot se comprueban frente a la versión guardada de la conexión. Desconectar o sustituir la conexión bloquea las siguientes solicitudes de una ejecución activa; una solicitud ya enviada no puede retirarse.


## Almacenamiento de clientes OAuth MCP { #mcp-oauth-client-storage }

El tipo `mcp_oauth_client` cifra juntos la URL del servidor, el ID público del cliente y su secreto opcional. Selecciona el propósito `custom` al añadirlo en Vault. Solo las instancias visibles para la organización participan en el inicio de sesión MCP automático. La base de datos conserva una identidad de servidor normalizada para una coincidencia única; nunca guarda el secreto del cliente en texto plano. Se rechaza hacer visible un cliente privado para toda la organización si otro cliente ya ocupa el espacio de ese servidor.

Las autorizaciones OAuth personales guardan la organización de origen, el ID del secreto y la generación de autorización dentro de su propia carga cifrada. La rotación, eliminación o pérdida de visibilidad organizativa del origen invalida estas autorizaciones. Consulta [clientes OAuth MCP compartidos](mcp.md#shared-mcp-oauth-clients) para el comportamiento de las conexiones.

Las claves de perfiles privados del navegador administrado usan `VaultScope.user`; el sobre cifrado también contiene la organización, la conexión y la identidad lógica del perfil. No son secretos de organización ni aparecen en especificaciones, respuestas API o auditorías. La rotación de Vault incluye registros de limpieza huérfanos y perfiles activos. El archivo cifrado permanece en sandboxd; [suspensión y borrado del navegador](sandbox.md#state-after-browser-and-desktop-sleep) describen su duración.

La credencial sandbox almacenada automáticamente por el despliegue tiene un nombre reservado en Vault. La creación, el cambio de nombre y la rotación manual ordinarios no pueden apropiarse de esa identidad ni alterarla; la configuración del despliegue la rota mediante su ruta de confianza. Solo se acepta para las URL locales sandboxd conocidas de este despliegue, tanto en las pruebas como al resolver conexiones durante la ejecución. Un host remoto requiere una entrada Vault separada y seleccionada explícitamente, incluso si el operador configura intencionadamente valores de token iguales. Desvincular la credencial de una conexión sigue siendo posible e impide su uso.

Las entradas renombradas antes de esta protección carecen de procedencia inmutable y no pueden clasificarse retrospectivamente como automáticas.
