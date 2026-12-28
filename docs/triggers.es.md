---
source_sha: "d663caf7b0c5"
---

# Configurar un trigger de evento { #setting-up-an-event-trigger }

Un **trigger de evento** dispara un agent cuando pasa algo en otro sitio.

Hay dos maneras de que eso nos llegue, y cuál usa una fuente es asunto de la
fuente y no tuyo:

- **Por envío (push).** Un provider hace POST de una carga autenticada: **GitHub**,
  **HubSpot**, **Zendesk**, **Linear** o cualquier cosa que pueda enviar JSON autenticado (la
  fuente **API**).
- **Por sondeo (polling).** La plataforma lee una cuenta conectada con una
  cadencia: los buzones (**Gmail**, **Outlook**), los archivos (**Google Drive**,
  **OneDrive & SharePoint**) y los calendarios (**Google Calendar**, **Outlook
  Calendar**). No se nos envía nada, así que no hay URL que configurar ni secreto
  que guardar. Conectas la cuenta y ese es todo el montaje.

[Conceptos](concepts.md#trigger) cuenta qué *es* un trigger y cómo se comporta un
run disparado; [Gobernanza](governance.md) cuenta lo que gasta y cómo se trata un
rechazo.

Esta página es lo que haces después: cómo apuntar un provider real al webhook,
qué tiene que contener la entrega, y cómo probarlo todo desde un portátil.

!!! tip "Si solo necesitas el reloj, lo que quieres es un horario"

    Sin webhook, sin secreto, sin provider que configurar.

    Cualquiera de los dos tipos puede partir de una **plantilla** sembrada
    (`GET /trigger-templates`). Una plantilla de horario — «resume mis pull
    requests abiertas cada mañana de entre semana» — rellena de antemano el
    prompt y una cadencia sensata. Una plantilla de evento — «clasifica la nueva
    issue», «redacta una respuesta al correo» — rellena de antemano el prompt en
    el paso de mensaje de su propia fuente. Ninguna de las dos parte de una caja
    en blanco.

## La zona horaria de una programación { #a-schedules-time-zone }

Una programación a una hora del día - cada día a las 09:00, los laborables a las
08:30 - se lee en una **zona horaria**, un nombre IANA como `Europe/Warsaw`. Una
nueva toma la tuya, la zona horaria de tu cuenta, salvo que el formulario o la API
indiquen otra (`time_zone`).

Mantiene su hora con el cambio de horario: «cada día a
las 09:00» en Varsovia son las 08:00 UTC en invierno y las 07:00 UTC en verano, y
el run se mueve con ella. Una programación guardada antes de que las
programaciones tuvieran zona se lee en UTC, como siempre, hasta que alguien le
elija una. Una programación por intervalo no tiene hora del día ni zona.

## Expresiones cron directas { #raw-cron-expressions }

Las programaciones nuevas y editadas explícitamente usan cinco campos según
croniter 7. Un paso que empieza en el máximo del campo selecciona solo ese valor:
`59/15 * * * *` significa el minuto 59; `*/15 * * * *`, cada 15 minutos.
Use la segunda forma para repetir el paso.

La migración `0376_croniter7_schedules.py` reescribe los pasos existentes desde el
máximo para mantener su frecuencia anterior. Incluye rutinas, exposiciones y
grafos guardados de workflows y suites de evaluación. Conserva las zonas horarias
y las próximas ejecuciones pendientes. Detenga antes la API y los workers antiguos.
Una programación ejecutable que no puede conservarse rechaza la transacción e
identifica su fila; corríjala antes de reintentar. Los borradores incompletos siguen
editables. El downgrade guarda los nuevos pasos de máximo como valores únicos.
Se omiten las horas inexistentes durante los cambios de horario.

## Una programación cuyo último run sigue en marcha { #a-schedule-whose-last-run-is-still-going }

Una programación puede vencer mientras el run que disparó la vez anterior sigue
en marcha: una sincronización nocturna que dura más que una noche, o un run
aparcado en una aprobación que nadie ha decidido. **If the previous run is still
going** en el formulario de la programación, `overlap` en la API, decide qué
pasa:

| Opción | `overlap` | Qué hace |
|---|---|---|
| Skip this run | `skip` (por defecto) | La ocurrencia se pierde y la programación espera a su siguiente hora. Un agent lento se ejecuta tan a menudo como alcanza a terminar |
| Run when it finishes | `queue` | Dispara una vez cuando termina el run anterior, por muchas ocurrencias que hayan pasado |
| Run anyway | `allow` | Dispara a su hora, en el mismo registro de runs, así que dos runs se solapan y se pagan los dos |

Un trigger de evento no tiene este ajuste: cada entrega es su propio disparo.

Todo lo de abajo es para el caso de los eventos.

## Adónde va la respuesta y cuándo termina una rutina { #answers-and-ends }

Cada ejecución queda registrada en el registro de ejecuciones del trigger. `answer_to` dice adónde va
además la respuesta, para la persona que lo creó (#2575): `primary`, el valor por defecto, es su propia
conversación con el agente, así que todo lo que le dice está en un solo lugar; `conversation` es uno de
sus otros chats (`delivery_conversation_id`), para una rutina creada en ese chat, o una [sala](console.md#room-work) en la que está; `run_log` no la publica
en ningún otro sitio.

Cuando una rutina creada en un chat privado de una aplicación de chat abre un chat nuevo
para cada ejecución (`chat_mode=per_run`), el bot también publica cada respuesta en ese chat (véase
[Respuestas de rutinas en un chat privado](channels.md#routine-answers-in-a-private-chat)); el estado es
`pending` hasta que se envía.

Solo se entrega una ejecución completada con respuesta, y una entrega que no puede
llegar - el chat se borró - deja la ejecución en el registro en lugar de hacerla fallar. Un chat que no es
del solicitante es un 404, y si alguien distinto del creador cambia adónde va la respuesta, el trigger
deja de actuar como su creador, porque eso decide quién lee lo que devolvieron las conexiones del creador.

`ends_at` detiene una rutina por sí sola, para "vigila esto hasta el viernes". La primera ejecución
debida después pausa el trigger en lugar de ejecutarlo y registra `ended` en la pista de auditoría; un fin
que ya pasó se rechaza. Reanudarlo requiere un `ends_at` posterior o ninguno.

`monthly_budget_usd` da a una rutina un límite propio: lo que pueden costar en un mes natural las
ejecuciones que inició. Cuando se agota, sus disparos se omiten antes de abrir una ejecución, la rutina
aparece pausada por su presupuesto y vuelve a empezar el día uno sin nada que reanudar a mano. Solo
estrecha los límites del agente y de la organización. Un disparo que ya está en curso cuando se cruza el
límite termina, porque el límite es sobre lo gastado, no sobre una previsión.

Un disparo aparcado en una aprobación no ha empezado su continuación: si se aprueba cuando el mes de la
rutina ya está gastado, termina como `budget_exceeded` sin llamar al modelo.

## Dónde viven en el producto, y cómo llamarlos { #where-they-live-in-the-product-and-what-to-call-them }

**Routines** es el paraguas - la navegación, la página, el panel propio del
agent, la barra lateral del chat y la tarjeta del dashboard usan esa única
palabra, así que una persona se encuentra el mismo nombre llegue por donde
llegue. Las dos familias que hay debajo siguen siendo distintas porque se
comportan de forma distinta: un **horario** dispara con el reloj, un **trigger**
dispara con una llegada. Lo que no podía diferir era el paraguas, que es como la
navegación acabó diciendo «Routines» sobre un panel titulado «Schedules &
triggers» (#594).

Cuatro superficies, una lista:

| Dónde | Para qué sirve |
|---|---|
| **Routines** (`/routines`) | Todas las rutinas de la organización, y las dos maneras de empezar una |
| La pestaña **Availability** de un agent | Solo las de ese agent, al lado de donde se configura su exposición |
| La sección Routines de la barra lateral del **chat** | Lo que hace por su cuenta el agent con el que estás hablando |
| La tarjeta **Routines** del dashboard | Lo más próximo primero, con cómo fue el último disparo - una rutina que falla cada hora es invisible en cualquier otro sitio de esa página |

La tarjeta del dashboard se añade desde `Customize` y está en la disposición por
defecto bajo **Needs attention**. Lee esa misma lista de toda la organización,
así que quien puede ver los agents ve sus rutinas; el resultado y el coste de
cada fila necesitan `runs:view` y sin ese permiso sencillamente no aparecen.

## Pausar y archivar una rutina { #pausing-and-archiving }

Una rutina que no se ejecuta está en uno de dos estados, y cada uno significa algo distinto.

**En pausa** es temporal. La rutina sigue en la lista con la etiqueta **En pausa**, y una rutina de
eventos conserva su webhook en el proveedor, así que reanudarla es un clic. Una persona pausa una
rutina, y la plataforma la pausa sola tras fallos repetidos, en su fecha de fin o cuando su creador
ya no puede ejecutar el agent.

**Archivada** significa que ya no se necesita. La rutina se detiene, sale de la lista por defecto (el
filtro **Archivadas** de la página Rutinas y **Mostrar archivadas** en el panel del agent la vuelven a
mostrar) y el webhook registrado automáticamente se elimina en el proveedor. No se borra nada: sus
runs, su registro de runs, su secreto y su configuración se conservan. Una rutina archivada no se
puede editar ni ejecutar ahora; primero hay que restaurarla. Las vigilancias (watches) se archivan
igual.

**Restaurar** la devuelve en pausa, nunca en marcha, para que alguien la active a propósito. Restaurar
pone a cero su contador de fallos y reinicia su presupuesto mensual: lo gastado antes del archivo ya
no cuenta para el mes en que vuelve. Un webhook que el archivo eliminó se registra de nuevo; si el
proveedor lo rechaza, la rutina pasa a entrega manual y muestra la URL que hay que pegar.

Puede archivar o restaurar una rutina quien puede pausarla o reanudarla: su creador, o cualquiera con
`agents:edit` en el agent. Una vigilancia la archiva la persona a la que pertenece. La API es
`POST /agents/{agent_id}/triggers/{trigger_id}/archive` y `/unarchive`, y
`POST /me/watches/{watch_id}/archive` y `/unarchive`; los listados omiten las filas archivadas salvo
que se pidan con `include_archived=true`.

La base de datos registra cuándo cada rutina y cada vigilancia dejó de ejecutarse por última vez
(`paused_at`), sea cual sea la causa.

Archivar un agent también archiva sus rutinas y vigilancias, y restaurarlo las devuelve en pausa;
consulta [Archivar un agent](concepts.md#archiving-an-agent).

Una rutina se puede pasar a otro miembro que pueda ejecutar su agent, con el icono de transferir de su
fila. Una que actuaba como su creador deja de hacerlo: **Ejecutar como yo** se desactiva, lo que
alcanzaba en el equipo o el chat del creador se pierde, y queda en pausa hasta que el nuevo propietario
revise a qué puede acceder. Lo mismo ocurre con cualquier otra rutina, porque su revisión era el consentimiento del creador anterior.
Devolverla no vuelve a activar **Ejecutar como yo**; consulta
[Cambiar el propietario](permissions.md#changing-the-owner).

## Limpieza de rutinas { #housekeeping }

La [limpieza](governance.md#housekeeping) sugiere qué hacer con una rutina que nadie parece
necesitar: pausar o archivar una cuyos resultados nadie lee, archivar una que lleva mucho en pausa,
borrar una que lleva mucho archivada, y ejecutar con menos frecuencia una que se ejecuta mucho más a
menudo de lo que se leen sus resultados o que da siempre la misma respuesta.

Una sugerencia aparece en la fila de la rutina como una etiqueta con el motivo. Su menú **Revisar**
reúne las acciones propias de la fila para ese motivo - **Cambiar frecuencia** abre el editor de
horarios con la cadencia propuesta, **Ejecutar solo a mano** pausa la rutina, **Cambiar a una
vigilancia** abre una vigilancia nueva con la tarea de la rutina y un intervalo equivalente y pausa
la rutina en cuanto se crea la vigilancia, y **Borrar** pide confirmación - y dos que tiene
toda sugerencia: **Conservar** y **Recordar más tarde**.

El menú solo lo ve quien puede actuar sobre la rutina, y el ahorro estimado solo quien puede ver el
gasto. **Cambiar a una vigilancia** solo aparece cuando la organización tiene las vigilancias
activadas y tienes una conexión propia que vigilar.

Un aviso sobre la lista cuenta las rutinas pendientes de revisión y desde cuándo, y muestra a quien
puede ver el gasto aproximadamente cuánto vale al mes ocuparse de ellas. **Revisar** abre el filtro
**Por revisar**, que solo las lista a ellas. Cerrar el aviso lo oculta en este navegador hasta que la
pasada nocturna genere una sugerencia nueva.

El panel de ejecuciones de cada rutina tiene una tarjeta
**Uso**: cuándo y quién leyó por última vez sus resultados, en cuántos de los últimos 60 días se
leyeron, cuántas veces se ejecutó y cuánto costó en 30 días, la conservación que retiene sus
sugerencias, y la sugerencia sobre la rutina con su menú **Revisar**. El diálogo de ajustes de una
vigilancia tiene la misma tarjeta para la vigilancia. La lista de ejecuciones del panel necesita `runs:view`: sin él, el panel conserva la tarjeta y dice que no
puedes ver las ejecuciones de la rutina, igual que cuando el servidor rechaza la lectura.

Cuando la organización ha activado [la pausa automática](governance.md#housekeeping-auto-pause), una
rutina cuyos resultados nadie lee muestra el día en que la limpieza la pausará, con **Conservar** y
**Pausar ahora**. Tras la pausa, su fila dice que la pausó la limpieza hasta que alguien la reanude.

**Run now** funciona con una rutina en pausa: se ejecuta una vez y la rutina sigue en pausa, así que
una rutina que solo ejecutas a mano queda a un clic. Sigue las reglas de reanudar: una rutina en
pausa que actúa como quien la creó solo la ejecuta a mano esa persona, y una que se detuvo tras
fallos repetidos, o que espera la revisión de sus fuentes, vuelve a ejecutarse solo cuando se
reanuda. Igual una creada antes de que quien la creó confirmara su dirección, hasta que la vuelva a
activar en esa revisión. Una rutina archivada no se puede ejecutar hasta restaurarla.

## Fuentes de eventos reutilizables { #reusable-event-sources }

Abre **Event sources** en **Build & manage** en la barra lateral. Los selectores de fuentes de rutinas y workflows también enlazan a la página de administración en `/event-sources`.

Añade el widget **Fuentes de eventos** a tu panel para ver cuántas de las fuentes a las que tienes acceso están activas o pausadas.

Abre **Fuentes de eventos** o elige **Seleccionar existente / Crear nueva** en el editor de webhooks de una rutina o un workflow. Cada fuente tiene sus propias credenciales, configuración del proveedor y una única URL de entrega: `{PUBLIC_BASE_URL}{API_V1_STR}/webhooks/{source_id}`, donde `source_id` es el UUID de la fuente. Copia esta URL de la consola. No depende del proveedor ni de qué workflows estén suscritos.

El valor predeterminado de `API_V1_STR` es `/api/v1`. Si se configura `/custom/v2`, la fuente recibe eventos en `/custom/v2/webhooks/{source_id}`. La barra final de `PUBLIC_BASE_URL` se elimina antes de añadir el prefijo.

Los remitentes envían solicitudes POST a la fuente, no a workflows individuales ni a disparadores directos de rutinas. Varias rutinas y entradas publicadas de workflows pueden suscribirse a la fuente, cada una con sus filtros, identidad de ejecución, permisos, consentimientos y presupuestos.

Usa la API de administración autenticada en `{API_V1_STR}/event-sources` para configurar fuentes, no para enviar entregas.

!!! warning "Actualiza las URL de los remitentes existentes"

    La URL anterior, `{API_V1_STR}/webhooks/sources/{source_id}`, se elimina sin alias ni redirección. Al cambiar de versión, actualiza los remitentes a `{API_V1_STR}/webhooks/{source_id}` y ajusta a la vez las reglas de ingress basadas en rutas. Los ID de fuentes y las suscripciones existentes no cambian. Envía un evento firmado nuevo a través del ingress público y comprueba `202 Accepted` (`200 OK` para Linear) y el inicio de un workflow suscrito.

Las fuentes son **Privadas** de forma predeterminada. **Organización** comparte la fuente según los permisos de la organización. El permiso de lectura permite ver su configuración. El de uso permite escuchar los datos entrantes antes de que los suscriptores apliquen sus filtros, incluso sin una rutina o un workflow. Solo quien inició la escucha puede leer la muestra y debe conservar el permiso de uso. Para vincular la fuente también se necesitan permisos de edición y ejecución sobre el destino. Los workers vuelven a comprobar los permisos antes de ejecutar el trabajo en cola.

Elige GitHub, Linear, HubSpot o Zendesk para la verificación del proveedor, o **Webhook personalizado** para uno de estos métodos. El registro sigue siendo manual: copia la URL de la fuente en la configuración del proveedor.

| Autenticación personalizada | Configuración |
| --- | --- |
| HMAC personalizado | SHA-256, nombre de cabecera, prefijo de firma opcional y codificación hex, base64 o base64url; también está disponible el formato anterior con marca de tiempo |
| Basic Auth | Nombre de usuario y contraseña |
| Clave API | Nombre de cabecera, clave secreta y prefijo opcional |
| Standard Webhooks | Firmas simétricas `v1` sobre ID, marca de tiempo y cuerpo; listas de firmas, tolerancia de cinco minutos y claves de 24–64 bytes codificadas en Base64 |

En el formulario de la fuente, selecciona una clave de Vault visible para la organización o créala allí mismo. La fuente guarda `credentials.vault_secret_id`, no una copia del valor. La autenticación HMAC, por clave API y de proveedor usa `api_key`; Basic Auth entrante usa `webhook_credentials` con nombre de usuario y contraseña. No combines `vault_secret_id` con campos `secret`, `username` o `password` enviados directamente. Vincular la clave exige `secrets:view`; se rechazan secretos personales, de otra organización o de tipo incompatible.

Cada webhook entrante consulta de nuevo el valor actual de Vault. Rota la clave en Vault sin volver a guardar todas las fuentes que la referencian. Una clave eliminada o sin visibilidad para la organización impide la autenticación; la fuente no recurre a una copia anterior. Las credenciales existentes enviadas directamente por API y las generadas automáticamente para fuentes siguen siendo compatibles.

Envía un POST con un objeto JSON; se mantiene la adaptación existente de lotes de HubSpot. La fuente verifica las firmas sobre el cuerpo original de la solicitud antes de analizar el JSON. Las credenciales solo se escriben y se guardan en el almacén seguro de la organización. Guárdalas en Vault o en la fuente, nunca en una definición de workflow ni en una muestra. Los ID de entrega del proveedor o una cabecera de ID configurada reconocen reintentos. Las credenciales Basic Auth y las claves API no son ID de eventos. Sin ID de evento, los reintentos pueden iniciar ejecuciones adicionales.

La entrega autenticada y sus tareas de envío se guardan juntas antes de confirmar la recepción. Los fallos de los suscriptores son independientes. El worker reintenta la entrega si un suscriptor alcanza un límite temporal de frecuencia o de capacidad. Un evento en cola solo puede usar la aprobación de la fuente de la rutina vigente en el momento de la recepción. Al cambiar de fuente, la rutina queda en pausa. Su propietario debe revisar la nueva fuente antes de reanudarla.

Una URL compartida confirma la recepción duradera de forma asíncrona con `202 Accepted` (`200 OK` para Linear) y no devuelve una respuesta personalizada del workflow. Un workflow con fuente compartida no puede alcanzar **Responder al webhook**. Los endpoints dedicados de workflows conservan las respuestas síncronas.

**Pausar fuente** impide iniciar suscriptores para nuevas entregas. Una fuente pausada sigue verificando y almacenando cada entrega, y una escucha abierta aún puede capturarla. Pausar una rutina o workflow afecta solo a ese destino. Las cargas de las entregas terminadas siguen la política de retención de tareas en segundo plano.

Elige **Subscribers** en una fuente para ver qué rutinas y workflows la usan. Selecciona un suscriptor con nombre para abrir directamente su rutina o workflow. Los suscriptores que no tienes permiso para ver aparecen como privados, sin nombre ni enlace. Desvincula todos los suscriptores antes de eliminar la fuente.

En la fila de una fuente, elige **Recent deliveries** para ver hasta 20 entregas aceptadas, de más reciente a más antigua. Cada entrada muestra la hora de recepción, un ID interno y cuántos envíos a suscriptores están pendientes, se transfirieron, se omitieron o fallaron. **Handed off** indica que un suscriptor aceptó el evento, no que su run haya terminado correctamente. No se registran las peticiones rechazadas ni se genera otro recibo para las peticiones duplicadas.

Si tienes permiso de uso de la fuente, elige **Inspect** junto a un recibo. **Request** muestra el método `POST` y la cabecera `X-GitHub-Event` de las entregas de GitHub mientras se conserve. El cuerpo es el JSON normalizado, no los bytes originales de la petición. No se muestran las cabeceras de autenticación ni los identificadores de deduplicación enviados por el remitente. Después de la limpieza, el recibo se conserva, pero ya no puedes leer el cuerpo ni la cabecera del evento.

**Response** muestra la confirmación del endpoint: `202 Accepted` (`200 OK` para Linear), con `content-length: 0` y el cuerpo vacío. No muestra las cabeceras del proxy ni el resultado de la rutina o del workflow. **Dispatch outcomes** muestra el estado de cada envío y, si se registraron, su código de error y hora de finalización, sin identificar al suscriptor. Esta vista no permite reenviar un evento.

### Escuchar en la URL activa { #listen-on-the-live-url }

Desde la fuente o el editor de webhooks, elige **Escuchar evento** y envía un evento autenticado a la URL activa mostrada en un plazo de dos minutos. La escucha recibe el siguiente evento sin interrumpir el envío: **los suscriptores activos siguen ejecutándose**. La captura no inicia otra ejecución. La muestra se conserva durante diez minutos y respeta el límite existente de 64 KB para datos fijados. Un fallo, exceso de tamaño o vencimiento no cambia el procesamiento en vivo.

En el editor de workflows también puedes pegar JSON de ejemplo. Las muestras no son necesarias para guardar una rutina ni publicar un workflow. Una muestra de workflow mantiene `{body, delivery_id}`, los datos fijados, las vinculaciones y las pruebas de pasos. Si hay varios disparadores, selecciona la entrada Webhook adecuada; no se añade ninguna transformación de la carga. Consulta [Workflows](workflows.md#reusable-webhook-sources).

## El mecanismo, una vez { #the-mechanism-once }

Un trigger de evento dedicado usa dos cosas: una **URL de webhook** y un **secreto
de firma**. Un provider hace POST de su carga a la URL y firma la petición; la
plataforma recalcula la firma y dispara el agent solo si las dos coinciden.

```mermaid
flowchart TD
    P[A provider, or your own script] -->|POST + signature header| W["/api/v1/webhooks/triggers/{source}/{id}"]
    W --> V{signature verifies?}
    V -->|no| R403["403 - refused before the runner"]
    V -->|yes| J{a JSON object?}
    J -->|no| R400["400"]
    J -->|yes| F{trigger active,<br/>filter matches?}
    F -->|no| R202["202, or 200 for Linear - nothing to do"]
    F -->|yes| SUB["queue a fire-trigger job"]
    SUB --> R202b["202, or 200 for Linear - accepted, not finished"]
    SUB -.->|later, in the worker| RUN[the agent runs, spending the org's budget]
```

- **La URL** se construye sobre la única dirección pública del despliegue
  (`PUBLIC_BASE_URL`), no sobre el origen del dashboard - el webhook lo sirve el
  host de la API, que suele ser un origen distinto del de la UI. Su forma es:

  ```
  {PUBLIC_BASE_URL}/api/v1/webhooks/triggers/{source}/{trigger_id}
  ```

  `source` es `github`, `hubspot`, `zendesk`, `linear` o `webhook` (el nombre en el cable de
  la fuente API); `trigger_id` es un UUID imposible de adivinar. El diálogo la
  rellena por ti - cópiala, no la construyas a mano. **Una fuente por sondeo no
  tiene URL**: no tiene puerta de entrada, y un POST que la nombre recibe la
  respuesta de cualquier entrega sin nada que hacer.

- **La firma** es un `HMAC-SHA256` con el secreto de firma como clave, en el
  esquema de cada provider:

  | Fuente | Cabecera | Qué se firma |
  |---|---|---|
  | `github` | `X-Hub-Signature-256` | El cuerpo crudo, `sha256=<hex>` |
  | `webhook` | `X-Signature-256` | El cuerpo crudo, `sha256=<hex>` - o la hora y el cuerpo, ver [abajo](#signing-a-delivery-yourself) |
  | `hubspot` | `X-HubSpot-Signature-v3` | El método, la URL, el cuerpo y `X-HubSpot-Request-Timestamp`, base64 |
  | `linear` | `Linear-Signature` | El cuerpo crudo, HMAC-SHA256 hexadecimal |
  | `zendesk` | `X-Zendesk-Webhook-Signature` | `X-Zendesk-Webhook-Signature-Timestamp` y el cuerpo, base64 |

  GitHub, HubSpot, Zendesk y Linear firman sus propias entregas, así que le das al
  provider el secreto o usas el que emitió, y él
  firma. La fuente API reutiliza por defecto el esquema de GitHub bajo `X-Signature-256`, que
  tiene que poner por sí mismo lo que apuntes a la URL. Una fuente **por sondeo**
  no firma nada ni guarda secreto: no se le envió nada, se leyó, y lo que autorizó
  leerla es el consentimiento OAuth de la propia cuenta.

El `webhook` genérico usa por defecto la firma anterior. En la consola, elige el esquema de firma y la cabecera al crear o editar un trigger de API. Mediante la API, configura `event_config` como `{"signature_scheme":"hmac-sha256-base64","signature_header":"X-Shopify-Hmac-Sha256"}` para Shopify, o usa `X-Hookdeck-Signature` para la firma predeterminada de Hookdeck. `hmac-sha256-hex` acepta un resumen hexadecimal sin prefijo. Ambos firman el cuerpo crudo exacto y requieren el secreto del proveedor como `event_secret`; los nombres de cabecera no distinguen mayúsculas.

Estos modos no autentican una marca de tiempo, por lo que se pueden repetir solicitudes capturadas. La cabecera genérica de ID de entrega no está firmada y puede modificarse. Filtra en el proveedor y usa una integración específica si su contrato requiere comprobar la fecha, otra respuesta de éxito u otro esquema de firma. Estas opciones no implementan el contrato de webhooks de Linear.

Shopify y Hookdeck no suelen enviar `X-Delivery-ID`, así que los reintentos pueden ejecutar el trigger otra vez. Este trigger no comprueba sus ID de entrega. Las firmas del cuerpo no vinculan la URL de destino ni las cabeceras del proveedor: usa un secreto distinto por límite de confianza y no autorices entregas con cabeceras de tienda o tema sin firmar. El secreto de la aplicación Shopify puede compartirse entre tiendas; no uses este modo si la firma debe demostrar la tienda o suscripción de origen.

Rotate genera un secreto nuevo de AgenticOS; no permite instalar uno emitido por el proveedor. Si el proveedor controla el secreto, crea un trigger nuevo y actualiza su URL en el proveedor después del cambio. No se comprueba la segunda firma de Hookdeck durante una rotación diferida.

!!! danger "La firma no es un adorno"

    Sin ella, la URL es lo único que hay entre un desconocido y el budget de
    modelo de tu organización - y las URL se filtran: a los logs, al historial de
    entregas de un provider, a una captura de pantalla en un ticket de soporte.
    Cualquiera que tenga la URL podría disparar el agent a voluntad y gastar
    contra tus topes. El secreto es lo que hace que una entrega sea *auténtica* y
    no solo esté *bien dirigida*.

Una petición cuya firma no se verifica se rechaza con un `403` antes de llegar
siquiera al runner; el secreto está sellado en el [vault](secrets.md) y nunca
aparece en una lectura, en un listado ni en la URL.

Para Linear el estado de éxito es `200`, también cuando el filtro no coincide.

!!! info "El `202` significa aceptado, no terminado"

    Una entrega que coincide se encola como un job `fire-trigger` en la propia
    transacción de la petición y el agent se ejecuta en el worker, así que el
    provider recibe su respuesta tras un insert en vez de esperar a un modelo. No leas un `202` como «el agent ya ha respondido» - para
    eso lee el run en Activity.

Una entrega verificada que no tiene nada que hacer - un trigger inactivo, o una
carga que el filtro no hace coincidir - responde con el mismo estado de éxito
que una que dispara, así que tener el secreto no te dice nada sobre qué triggers existen.
Un cuerpo que no es un objeto JSON recibe `400` (HubSpot acepta un array);
Linear rechaza un cuerpo inválido con `403`.

**Un trigger se dispara como mucho 60 veces por minuto.** Una entrega verificada
por encima de eso se rechaza con `429` y `Retry-After`. El provider puede
reintentarlo tras el minuto, siempre que la firma siga siendo reciente. Solo cuenta cuando la firma es
correcta, así que nadie sin el secreto puede agotarlo - y es lo que impide que un
secreto filtrado o un relé en bucle gaste el budget en una tarde.

**Los valores del evento se tratan como datos.** Por defecto, el mensaje
del run contiene tu prompt seguido del evento dentro de un bloque
`<event_content>`. Una issue, un correo o un nombre de archivo los escribe
quien los envía. Una frase que suena a orden sigue siendo parte del evento.

Al crear o editar una rutina por eventos, abre **Event fields** debajo de
**Message**. Usa **Or paste example JSON** o elige **Listen for event** si la
rutina usa un origen de webhook reutilizable. Si el conector consulta los
eventos, usa una muestra de los datos que entrega a la rutina. Coloca el cursor
en el mensaje o selecciona el texto que quieras reemplazar. Elige un campo.
El editor inserta una referencia como `{{ issue.title }}` y activa
**Use inline event fields**.

Activa **Use inline event fields** para escribir referencias. Usa un índice
para acceder a un elemento de una lista, como en `{{ items[0].name }}`, y
comillas para las claves literales, como en `{{ issue["short title"] }}`.
Un mensaje admite hasta 20 referencias. Puedes repetir el mismo campo.
Desactiva **Use inline event fields** para conservar las llaves dobles tal
como están escritas.

**Preview with sample** compone el prompt solo con los datos de la muestra.
Cuando llega un evento, las
referencias se completan con texto, números, valores booleanos o nulos,
marcados como datos del evento. Los campos ausentes, los objetos, las listas
y los valores que superan el límite de tamaño aparecen como no disponibles.
La rutina guarda el mensaje y la opción elegida. Al cambiar de origen,
añade una muestra del nuevo origen para comprobar las referencias.
**Run now** usa el mensaje tal como está escrito.

La API de triggers activa las referencias con `event_prompt_template: true`.
Con esta opción desactivada, la rutina usa el mensaje tal como está escrito.

## Rotar el secreto y editar el filtro { #rotating-the-secret-and-editing-the-filter }

La URL es la **identidad** del trigger y nunca cambia. El secreto es una
**credencial**, y como cualquier otra clave de este producto se puede rotar — un
resellado y un texto plano nuevo que se muestra exactamente una vez.

```
POST /agents/{agent_id}/triggers/{trigger_id}/rotate-secret
```

Acuña un secreto nuevo, lo sella y devuelve el trigger con `reveal_secret` puesto
una vez — el mismo campo que usa la creación. Rota en cuanto un secreto pueda
haberse filtrado; el antiguo deja de verificar inmediatamente.

El secreto de Linear no se puede rotar aquí: crea un trigger nuevo con el secreto
nuevo de Linear y actualiza la URL del webhook.

Para un hook que registró la propia plataforma (`auto_webhook`), la rotación lo
vuelve a registrar con el secreto nuevo, así que sus entregas siguen verificando
y no hay nada que revelar. Salvo que la cuenta ya no pueda registrarlo, en cuyo
caso el trigger cae a `manual` y el secreto revelado es lo que vuelves a pegar.

Un horario no tiene secreto, así que rotar uno se rechaza.

**Qué acciones de una issue disparan es un filtro, no un trigger distinto**, así
que se edita en el sitio. Haz `PATCH` del trigger con un `event_config` nuevo y
se vuelve a validar contra las reglas de la fuente exactamente igual que lo
valida la creación — una clave desconocida se rechaza en vez de guardarse para no
coincidir con nada.

La fuente y el secreto no se editan así. Reapuntar un trigger de evento a otra
fuente es un trigger nuevo: borra este, crea aquel.

## Gmail (~1 minuto, y sin ningún secreto) { #gmail-1-minute-and-no-secret-anywhere }

Ajusta `event_config.body_limit` entre 1 y 20 000 caracteres. El mensaje que activa la rutina aporta 2000 caracteres de forma predeterminada. Más texto consume más presupuesto. Los campos insertados conservan sus propios límites. Como el remitente es externo, las ejecuciones por eventos no pueden usar cuentas personales, aunque se ejecuten como el creador.

Gmail se sondea, así que el montaje es una pantalla de consentimiento y nada más.

1. **Conecta la cuenta.** *Routines → New event trigger → Gmail → Connect
   account*. Eso necesita `mcp:manage`, el mismo permiso que necesita cualquier
   otra cuenta conectada.
2. **Elige qué lo dispara**: cualquier mensaje nuevo, solo la bandeja de entrada,
   o marcado como importante. Afina más con un remitente o un fragmento del
   asunto, o con una etiqueta de Gmail. Un filtro de remitente solo se dispara con
   correo que firmó el dominio del remitente - ver
   [Quién lo envió](#who-sent-it-a-sender-filter-is-a-trust-decision).
3. **Escribe el prompt**, o parte de la plantilla «redacta una respuesta».

No hay URL que pegar ni secreto que guardar, porque nadie nos envía nada. Lo que
conviene saber sobre cómo lee:

- **Cada minuto, o con la frecuencia que elijas.** El latido le pregunta a Gmail qué ha llegado desde que miró por última vez, así que la latencia en el peor caso es el intervalo - un minuto mientras no lo cambies. **Check for new mail every** (1, 5, 15, 30 o 60 minutos) es un ajuste del buzón, en su tarjeta del portal y en un paso de trigger de Gmail, y vale para todos los triggers de ese buzón; cambiarlo requiere `mcp:manage`. Sondear es deliberado: la alternativa - `users.watch` hacia un topic de Google Cloud
  Pub/Sub - es en tiempo real y cuesta un topic y una suscripción como requisitos
  del *despliegue*, más un registro que caduca cada siete días y necesita algo
  que lo renueve.
- **Conectar no dispara nada - y no pierde nada.** La posición del buzón se toma
  en el momento en que se completa el consentimiento, así que conectar no dispara
  el agent una vez por cada mensaje que ya estuviera ahí, y el correo que llegue
  entre el consentimiento y el primer latido aterriza igualmente después de esa
  posición y dispara.
- **Una ráfaga se pone en cola.** Un tic lee como mucho 25 mensajes completos.
  Los IDs pendientes permanecen en el cursor y se procesan del más antiguo al
  más reciente en los siguientes tics, incluso sin cambios nuevos en el historial.
  Los mensajes enviados y el spam no desplazan permanentemente el correo entrante.
- **Un mensaje puede disparar varios triggers.** A diferencia de un webhook, cuya
  URL nombra exactamente uno - «cualquier mensaje» y «marcado como importante»
  sobre el mismo buzón disparan los dos.
- **Solo lo que llegó.** El historial de Gmail también informa como añadidos los
  mensajes enviados por la cuenta, los borradores, el spam y la papelera. Ninguno
  dispara un trigger - un agent que responde por correo se dispararía a sí mismo,
  y el spam le daría un run a cualquiera con una dirección - salvo que el `label`
  del trigger nombre uno de ellos (`SENT`, `DRAFT`, `SPAM` o `TRASH`).
- **Una semana perdida se repara sola.** Google guarda alrededor de una semana de
  historial. Un cursor más antiguo que eso se resincroniza con el ahora en vez de
  dejar el buzón aparcado para siempre.
- **El prompt nombra el mensaje y su hilo.** Junto al remitente, el asunto y el
  texto, el agente recibe una línea `Message-ID:` y una línea `Thread:`, cada una solo
  si el correo traía una. Un valor de más de 998 caracteres se omite, nunca se corta,
  y el cuerpo HTML, las referencias y los adjuntos no están en el prompt.
- **Un consentimiento retirado detiene los triggers.** Cuando Google rechaza el
  grant para siempre - el refresh token se revocó o la cuenta quitó la
  aplicación -, los triggers del buzón se apagan, la tarjeta pide volver a
  conectar y el registro de auditoría anota el motivo (`mailbox_access_revoked`).
  Vuelve a conectar y luego enciéndelos otra vez. Una caída de Google no es esto:
  el sondeo se repite en la siguiente comprobación.

La organización necesita su propio cliente OAuth de Google, guardado en Vault como
secreto **Google OAuth client** (`google_oauth_app`), con la API de Gmail
habilitada en su proyecto de Google. Sin él la tarjeta lo dice en vez de ofrecer
un botón Connect que solo podría fallar. No es el `GOOGLE_CLIENT_ID` del
despliegue, que sirve para iniciar sesión.

## Outlook (~1 minuto, y sin ningún secreto) { #outlook-1-minute-and-no-secret-anywhere }

Un buzón de Outlook - Microsoft 365 o Exchange Online - se sondea como Gmail, así
que el montaje vuelve a ser una pantalla de consentimiento.

1. **Registra una aplicación** en el centro de administración de Microsoft Entra:
   un URI de redirección web `{FRONTEND_URL}/api/me/mcp-connections/oauth/callback`,
   un secreto de cliente y los permisos delegados de Microsoft Graph `Mail.Read`,
   `Mail.Read.Shared`, `Mail.ReadWrite`, `Mail.ReadWrite.Shared` y
   `offline_access`. Ninguno necesita el consentimiento de un administrador. Los
   dos permisos `ReadWrite` son para el paso de workflow [Marcar un
   mensaje](reference/workflow-nodes.md#outlook-message-mark). Una conexión hecha
   antes de que se pidieran sigue leyendo, y se vuelve a conectar para permitir la
   escritura.
2. **Guárdala en Vault** como secreto **Microsoft OAuth app**
   (`microsoft_oauth_app`): el id o dominio del inquilino, el client id y el valor
   del secreto. Usa `organizations` como inquilino solo para una aplicación
   registrada como multiinquilino. Debe ser visible para la organización y debe
   haber exactamente uno.
3. **Conecta la cuenta.** *Routines → New event trigger → Outlook → Connect
   account*, con `mcp:manage`. Microsoft pregunta qué cuenta usar, para que un
   navegador con una cuenta personal abierta no conecte el buzón equivocado.
4. **Elige qué lo dispara**: cualquier mensaje nuevo, solo uno con adjuntos o solo
   uno marcado con importancia alta. Acótalo con un fragmento del remitente o del
   asunto.

En qué se diferencia de Gmail:

- **El mismo intervalo de comprobación.** **Check for new mail every** vale para un
  buzón de Outlook igual que para Gmail: un solo ajuste del buzón conectado,
  compartido por todos los triggers que lo usan.
- **Lee carpetas, no un buzón.** Microsoft Graph informa del correo nuevo carpeta
  a carpeta, así que un trigger nombra la carpeta que vigila - la bandeja de
  entrada salvo que diga otra - y el sondeador lee exactamente las carpetas que
  nombran los triggers de Outlook de la organización. `folder` es un nombre
  conocido (`inbox`, `archive`, `junkemail`) o una ruta de nombres de carpeta, como
  `Inbox/Invoices` para la carpeta donde una regla de correo archiva las facturas.
  `mailbox` lee, en lugar del propio, un buzón compartido que la cuenta conectada
  puede abrir; nombrarlo requiere `mcp:manage`, el permiso con el que se conectó
  la cuenta, porque usa el alcance de esa cuenta.
- **El filtro tiene los campos propios de Outlook**: `has_attachments`,
  `importance` (`low`, `normal`, `high`) y `category`, junto a `subject_contains` y
  `sender_contains`, que tiene Gmail. Se fijan en el `event_config` del trigger; el
  diálogo ofrece los presets y los dos fragmentos.
- **Un trigger nuevo ve lo que llegó desde que se creó.** Una carpeta se lee por
  primera vez desde el momento en que se creó su trigger más antiguo, nunca desde
  antes de conectar el buzón, así que ni conectar ni añadir un trigger dispara con
  correo que ya estaba ahí.
- **Un cambio no es una llegada.** Graph informa de un mensaje que alguien marcó
  como leído con la misma facilidad que de uno que acaba de llegar; solo dispara el
  correo recibido desde la última lectura de la carpeta.
- **El run lee texto.** El cuerpo llega como texto plano - Exchange convierte él
  mismo un mensaje HTML - y el prompt nombra los adjuntos en una línea `Attachments:`,
  solo los nombres. Solo se listan los adjuntos de archivo: un correo adjunto o un
  enlace a la nube no. Los archivos en sí no se descargan. Como en Gmail, el prompt
  también lleva una línea `Message-ID:` y una `Thread:`, cada una solo si el mensaje
  traía una.
- **Una carpeta que no se puede leer detiene sus triggers.** Una carpeta borrada y
  creada de nuevo en la misma ruta se vuelve a buscar y se sigue leyendo. Una que
  ya no existe, o un buzón compartido que dejó de estarlo, apaga los triggers que
  la vigilan, con `mailbox_folder_unreadable` en el registro de auditoría, mientras
  el resto del buzón se lee como siempre. Un consentimiento retirado los detiene
  todos, como con Gmail.
- **Un estado de sincronización perdido empieza de nuevo desde la última
  lectura.** Graph conserva el seguimiento de cambios de una carpeta sin un plazo
  fijo y responde a uno descartado con `syncStateNotFound`; la carpeta se vuelve a
  leer desde justo antes de su última lectura, así que nada se dispara dos veces y
  nada se pierde.
- **Una ráfaga se pone en cola.** Un tic lee como mucho 25 mensajes completos, el más
  antiguo primero. El resto se queda en el cursor y se lee en tics posteriores, así que
  una carpeta movida en bloque o la acumulación tras una caída no pierde nada.

Los ids de entrega son los ids de mensaje inmutables de Outlook, así que un
mensaje leído dos veces - un tick repetido, un sondeo lento que se solapa con el
siguiente - dispara cada trigger una vez.

## Quién lo envió: un filtro de remitente es una decisión de confianza { #who-sent-it-a-sender-filter-is-a-trust-decision }

`sender_contains` lee la cabecera `From`, que escribe el remitente: un mensaje que
dice venir de `ceo@acme.com` no cuesta nada. Por eso un trigger de Gmail o de
Outlook que filtra por remitente solo se dispara con correo **avalado** por el
dominio del remitente: DMARC pasó, o una firma DKIM pasó para ese dominio o uno
superior.

El veredicto es el que escribió tu proveedor de correo cuando llegó el
mensaje - la cabecera `Authentication-Results` más alta -, así que una copia que
el remitente pegó en el mensaje no cuenta. SPF solo no basta: comprueba el
remitente del sobre, que nadie ve. En Outlook, el correo entre dos buzones de tu
propio tenant cuenta como avalado, porque Exchange lo marca como interno.

| `authenticated_only` | Qué dispara |
|---|---|
| sin definir (por defecto) | Solo correo avalado cuando el trigger filtra por remitente; cualquiera cuando no |
| `true` | Solo correo avalado, con o sin filtro de remitente |
| `false` | Lo que dejen pasar los demás filtros |

Un relé propio que no firma nada - un escáner interno, una pasarela de correo
antigua - queda rechazado por un filtro de remitente. El rechazo se registra
(`trigger_mail_unauthenticated`, con el dominio del remitente), y poner
`authenticated_only` a `false` en el `event_config` del trigger deja pasar a ese
remitente.

El filtro de remitente compara la dirección analizada, nunca el nombre visible.
Una dirección completa o un filtro `@dominio` requiere coincidencia exacta; otro
texto se busca dentro de la dirección. DMARC no autentica el nombre visible.

## Linear { #linear }

1. Genera un secreto de firma robusto y mantenlo privado. En AgenticOS, crea un
   trigger de evento con la fuente **Linear** e introduce ese secreto. Copia la URL del webhook.
2. Usa la mutación `webhookCreate` de la API GraphQL de Linear con esa URL y el mismo
   `secret`. Indica al menos una entrada en `resourceTypes` y un `teamId` o
   `allPublicTeams: true`. Consulta los campos en el [esquema de webhooks de Linear](https://github.com/linear/linear/blob/master/packages/sdk/src/schema.graphql).

También puedes crear un webhook de Linear desactivado con una URL HTTPS pública
temporal, copiar su secreto generado a un trigger nuevo de Linear en AgenticOS y usar
`webhookUpdate` en Linear para establecer la URL del trigger y activar las entregas.
No uses un endpoint temporal que no controles. Estas formas de configuración no se
han probado con entregas reales de Linear.

La API también admite filtros opcionales `event_types` y `actions` en `event_config`.

AgenticOS verifica `Linear-Signature` sobre el cuerpo exacto y comprueba que el
`webhookTimestamp` firmado en el cuerpo esté dentro de 60 segundos. `200` indica
una entrega aceptada o sin trabajo, no que el agent haya terminado. Los cuerpos
idénticos se deduplican durante 15 minutos mientras Redis esté disponible.

Linear reintenta las entregas fallidas al minuto, a la hora y a las seis horas.
Si un reintento conserva la marca de tiempo original del cuerpo, la comprobación
lo rechaza; la documentación de Linear no especifica si la actualiza. Consulta
el historial de entregas si no llega un reintento. Para cambiar el secreto, crea
un trigger nuevo con el secreto nuevo de Linear y actualiza la URL del webhook.

## HubSpot { #hubspot }

HubSpot envía webhooks desde una app - basta una private app en tu cuenta de
HubSpot - y los firma con el **client secret** de esa app.

1. **Crea el trigger** con la fuente **Webhook de HubSpot** y pega el client
   secret de la app (*Settings → Integrations → Private Apps → tu app → Auth*). No
   hay botón Generate: HubSpot firma con su propio secreto, no con uno que
   podamos crear.
2. **Suscribe los webhooks de la app** a los eventos que quieras -
   `contact.creation`, `deal.propertyChange`, `ticket.creation` - con la URL del
   trigger como destino.

HubSpot envía hasta cien eventos en una entrega, y el trigger se dispara una vez
por ella cuando algún evento pasa el filtro: `subscription_types` se queda con los
tipos de evento nombrados, `property_names` con un cambio de propiedad en las
propiedades nombradas. El run recibe cada evento del lote, hasta veinte.

Una entrega se verifica con la firma v3 de HubSpot, sobre el método, la URL que
llamó HubSpot, el cuerpo y una marca de tiempo que tiene que estar dentro de cinco
minutos. HubSpot sigue firmando las suscripciones a objetos del CRM con su
esquema v1, sin hora, y también se aceptan: un lote se reconoce por sus eventos,
así que una entrega v1 repetida más tarde no dispara nada. La URL de la firma es
la que te dio el diálogo, así que un despliegue detrás de un proxy también
verifica.

## Zendesk { #zendesk }

Zendesk emite para cada webhook su propio **secreto de firma**.

1. **Crea un webhook en Zendesk** (*Admin Center → Apps and integrations →
   Webhooks*) que apunte a la URL de un trigger - crea primero el trigger con la
   fuente **Webhook de Zendesk**, pega un secreto provisional y vuelve.
2. **Revela el secreto del webhook** en su página y pégalo en el trigger como su
   secreto de firma.
3. **Decide cuándo se llama.** Un webhook suscrito a eventos de Zendesk -
   `zen:event-type:ticket.created` y similares - lleva el tipo de su evento, y el
   `event_types` del trigger se queda con los nombrados. Un webhook que llama un
   trigger o una automatización de Zendesk lleva el JSON que escribió su admin y
   ningún tipo, así que dispara un trigger que no nombra ninguno: cuándo, ya lo
   decidió la regla de Zendesk.

Una entrega se verifica sobre su marca de tiempo y su cuerpo y tiene que estar a
menos de cinco minutos de nuestro reloj; el id de invocación de Zendesk reconoce
una repetida.

## Archivos: Google Drive, OneDrive y SharePoint { #files-google-drive-onedrive-and-sharepoint }

Dos portales por sondeo, cada uno con su propio consentimiento para que ninguno
pida más que archivos:

| | Google Drive | OneDrive & SharePoint |
|---|---|---|
| Secreto en el vault | El cliente Google OAuth que usa Gmail, con la Drive API activada | La app Microsoft OAuth que usa Outlook |
| Permiso | `drive.metadata.readonly` | `Files.Read.All`, `Sites.Read.All`, `User.Read`, `offline_access` (sin consentimiento de administrador) |
| Dónde mira | Cada archivo que ve la cuenta, unidades compartidas incluidas | El OneDrive propio de la cuenta, o la biblioteca de documentos de un sitio de SharePoint por `site_url` |
| Afina por | `folder_id` (el enlace o el id de la carpeta), `name_contains` | `folder_path` (una carpeta y todo lo que hay debajo), `name_contains` |

Ambos se disparan con `change`: `created`, `modified` o `any` (por defecto); los
presets ofrecen **New files** y **New or changed files**.

- **Un archivo en edición es un run, no uno por minuto.** Google Docs guarda
  mientras alguien escribe y OneDrive informa de cada guardado, así que un cambio
  en un archivo que ya se disparó queda retenido media hora.
- **Las ediciones de la propia cuenta no disparan nada** salvo que se defina
  `include_own_changes`: un agent que escribe con el mismo consentimiento se
  dispararía a sí mismo.
- **Conectar no dispara nada.** Ambos leen desde ahora - una biblioteca de
  SharePoint nueva, desde el momento de su primer trigger -, nunca desde el
  historial de la unidad. Una ráfaga - una carpeta sincronizada en bloque - se
  limita a los 25 archivos cambiados más recientes por tick.
- **El run sabe qué archivo, no lo que contiene.** Solo se leen metadatos: el
  nombre, el tipo, el enlace, quién lo cambió y dónde está. Un agent que deba leer
  el archivo lo hace con sus propias herramientas.
- **Un sitio que no se puede leer detiene sus triggers**, con el motivo en el log
  de auditoría, mientras los demás lugares de la cuenta se siguen leyendo.

Elegir o cambiar una `site_url` de SharePoint requiere `mcp:manage`, también
por API. El acceso de la cuenta conectada no autoriza al creador del trigger a
elegir otro sitio. Lo mismo se aplica a buzones compartidos. La consulta de
identidad usa `User.Read`; SharePoint no requiere un OneDrive personal.
Vuelve a conectar las cuentas existentes de Microsoft Files y Google Calendar
para aprobar los permisos adicionales.

El editor permite cambiar filtros de archivos y calendarios, incluir cambios
propios y elegir una antelación de 5 a 120 minutos. Los presets de GitHub permiten
editar la frase de mención y las ramas separadas por comas. Los triggers por
sondeo no tienen rotación del secreto. La supresión de repeticiones se aplica
por trigger coincidente: un cambio propio ignorado no bloquea otro cambio ajeno.
Ambos calendarios siguen las páginas hasta un límite; superarlo informa de un
error del proveedor en lugar de aceptar resultados incompletos.

## Reuniones: Google Calendar y Outlook Calendar { #meetings-google-calendar-and-outlook-calendar }

Un trigger de calendario se dispara **antes** de una reunión, no cuando algo
cambió: 15 minutos antes por defecto, entre 5 y 120 (`minutes_before`). Los
presets son **Before each meeting**, **Before meetings with outsiders** y **An
hour before**; el run recibe el asunto, la hora, el organizador, quién viene,
quiénes son de fuera de tu dominio, el enlace para unirse y la descripción -
suficiente para preparar un brief.

| | Google Calendar | Outlook Calendar |
|---|---|---|
| Secreto en el vault | El cliente Google OAuth, con la Calendar API activada | La app Microsoft OAuth |
| Permiso | `calendar.events.readonly`, `calendar.calendars.readonly` | `Calendars.Read`, `offline_access` |
| Calendario que lee | El calendario principal de la cuenta | El calendario predeterminado de la cuenta |

- **Solo una reunión.** Una sin nadie más, una que rechazaste, una cancelada y un
  evento de todo el día nunca se disparan. Las salas no cuentan como personas.
- **Una vez por reunión.** Cada reunión se anuncia una vez por cada antelación que
  vigila algún trigger, y el anuncio se guarda con la posición de la cuenta, así
  que un tick lento o un reinicio no la disparan dos veces. Una reunión reservada
  dentro de la antelación - a las 10:50 para las 11:00, con un trigger de 15
  minutos - se dispara al momento; una movida a otra hora se dispara de nuevo para
  su nueva hora.
- **`external_only`** se queda con las reuniones con alguien de fuera del dominio
  de la cuenta; `subject_contains` y `attendee_contains` afinan por asunto y por la
  dirección de un asistente (`@client.com`).

## Dos maneras de conectar GitHub, y cómo saber cuál tienes { #two-ways-to-connect-github-and-how-to-tell-which-you-are-running }

Hay dos, y un despliegue puede ofrecer una o ambas. El selector muestra **GitHub**
y **GitHub (App)** como fuentes distintas, y cuál usa un trigger se decide al
crearlo (#1072).

| | GitHub (OAuth App) | GitHub (App) |
|---|---|---|
| Qué guarda | Un token de acceso de la **persona** que dio el consentimiento | Un id de instalación más la clave privada de la App en el vault |
| Qué alcanza | Todo repositorio que esa cuenta pueda administrar —`repo` más `admin:repo_hook`, lectura y escritura | Los repositorios en los que se instaló la App, con los permisos que la App declara |
| Cuánto dura | Para siempre. Un token clásico de OAuth App no tiene refresco ni caducidad, así que uno filtrado vale hasta que alguien lo revoque a mano | Una hora. Acuñado a demanda desde la clave, que nunca sale del vault |
| Hooks | Uno por repositorio, creado con el trigger y borrado con él | Ninguno. La App ya está entregando |
| Límite de peticiones | Los 5000/hora de la persona, compartidos con todo lo demás que esa cuenta autorizó | El propio de la App |
| Dónde entrega | `/api/v1/webhooks/triggers/github/<id del trigger>` —una URL por trigger | `/api/v1/webhooks/github-app` —una URL para todas las instalaciones |

**Cómo saber en cuál está un trigger:** por su fuente. Un trigger creado bajo
**GitHub (App)** no tiene webhook que encontrar en los ajustes del repositorio,
porque no existe; uno bajo **GitHub** tiene exactamente uno, añadido por la
plataforma al crearlo.

### Configurar la App (una vez por organización) { #setting-up-the-app-once-per-organization }

**Asistente de manifiesto (recomendado).** Desde `backend/`, ejecuta:

```bash
uv run agenticos cmd github-app-setup --base-url https://agents.example.com \
  --org ORGANIZATION_UUID --name "AgenticOS triggers" --github-org YOUR_GITHUB_ORG
```

El comando pide un token temporal de AgenticOS con `secrets:view` y `secrets:edit` (entrada oculta
o `--access-token-file`) y crea un formulario temporal de registro. Ábrelo en el
navegador y aprueba la aplicación privada en GitHub. El callback vinculado al
estado solo escucha en localhost; el PEM y el secreto del webhook van directamente
al Vault de la organización seleccionada, nunca a un archivo. Limita los eventos
con opciones `--event` repetidas; todos los permisos son de lectura. Instala la
aplicación en los repositorios elegidos y conecta su ID de instalación como en
los pasos 4–5. No se registra ninguna aplicación sin tu aprobación en GitHub.

Ejecuta el asistente en el equipo del navegador. Para SSH usa `--callback-port 8765`,
reenvía el puerto al localhost del servidor y copia el HTML temporal a tu equipo.
El plazo predeterminado es de 15 minutos. Si no se confirma el registro o el guardado,
revisa GitHub App y Vault antes de repetir; una escritura con resultado desconocido
no se reintenta automáticamente.

**Alternativa manual:**

1. **Registra la App** en [github.com/settings/apps](https://github.com/settings/apps)
   (o el equivalente de tu organización).
   - **Webhook URL**: `https://<tu despliegue>/api/v1/webhooks/github-app`. Una
     URL para todas las instalaciones, y por eso la dirección pública del
     despliegue es aquí un requisito de configuración y no un valor de ejecución.
   - **Webhook secret**: genéralo. Firma cada entrega de cada instalación de esta
     App.
   - **Permisos**: `Metadata: Read-only`, más acceso de solo lectura a lo que
     disparan tus triggers - `Issues` para las issues y sus comentarios,
     `Pull requests`, `Actions` para los runs de workflow, `Contents` para las
     releases y los pushes. No se lee nada más.
   - **Suscríbete a eventos**: los que usan tus triggers - `Issues`,
     `Issue comment`, `Pull request`, `Workflow run`, `Release`, `Push`.
2. **Genera una clave privada** en la misma página y descarga el PEM.
3. **Guarda las tres en el vault** como un secreto **GitHub App**: el App ID, la
   clave privada y el webhook secret. Uno por organización y visible para la
   organización: la ruta de entrega lo lee por organización y se niega a adivinar
   entre dos.
4. **Instala la App** en los repositorios que quieras, desde la pestaña *Install
   App*. Eso, y solo eso, es lo que el despliegue puede alcanzar.
5. **Conéctala** — con el botón *Connect* del portal, que pide el **id de
   instalación**. GitHub lo pone al final de la URL de la página de ajustes de la
   propia instalación (`…/settings/installations/<id de instalación>`). No es un
   secreto: viaja en cada entrega y es lo que le dice a la plataforma a qué grant
   pertenece una entrega.

El paso 5 no tiene equivalente en la ruta OAuth, porque una App no tiene ningún
flujo de consentimiento que arrancar. Conectarla acuña de inmediato un token de
instalación —no para guardarlo, sino para demostrar que el App ID, la clave
privada y el id de instalación concuerdan. Un id mal tecleado, o un PEM que perdió
sus saltos de línea camino del formulario, se rechaza ahí en lugar de descubrirse
más tarde como entregas que en silencio no encajan con nada. Es además el único
momento en que la clave puede comprobarse: el vault no vuelve a mostrar un secreto
guardado.

Crear un trigger elige entonces un repositorio de la instalación y no registra
nada.

!!! tip "Apagarlo"

    Desactivar la conexión hace que las entregas dejen de emparejarse del todo —
    los grants desactivados no son candidatos. Ese es el interruptor de toda la
    instalación, sin tocar GitHub.

### Cuando llega una entrega { #when-a-delivery-arrives }

Una URL, así que la ruta no nombra nada. El id de instalación del payload
selecciona los grants a los que podría pertenecer, el webhook secret de la App
para esa organización verifica la firma, y el repositorio y el evento eligen los
triggers —**todos**, no uno—. Dos triggers sobre el mismo repositorio disparan los
dos, que es lo que los presets invitan y lo que una URL por trigger no puede hacer
por construcción.

Una entrega que no coincide con nada responde `202` igual que una que lo disparó
todo. Una firma que no verifica contra ningún candidato es un `403`, así que
**Recent Deliveries** de GitHub le muestra a quien configuró mal la App qué falla.

### Cuál elegir { #which-to-choose }

La App, salvo que no puedas registrar una. La vía de OAuth App es el recurso para
un despliegue cuya organización de GitHub no deja a nadie crear una App, y no se
va a ninguna parte —pero un token que puede escribir en todos los repositorios que
alcance una administradora, y que nunca caduca, es una credencial muy grande para
leer issues.

## Una receta con GitHub (~5 minutos) { #a-github-recipe-5-minutes }

GitHub firma sus propias entregas, así que es la fuente más rápida de conectar.
Crea primero el trigger con la fuente **GitHub**, copia su URL de webhook y su
secreto de firma, y después:

1. En el repositorio que quieras vigilar, ve a **Settings → Webhooks → Add
   webhook**.
2. **Payload URL** - pega la URL de webhook del diálogo del trigger.
3. **Content type** - elige `application/json`. No
   `application/x-www-form-urlencoded`: la firma cubre los bytes exactos que
   envía GitHub, y la codificación de formulario los cambia, así que una entrega
   codificada como formulario no verifica contra nada y vuelve como `403`.
4. **Secret** - pega el secreto de firma.
5. **Which events?** - elige *Let me select individual events* y marca el que nombra
   el `event` del trigger; la entrega de cualquier otro evento (leído de la
   cabecera `X-GitHub-Event`) se descarta. Afina *qué* acciones disparan con el
   filtro del trigger.
6. **Add webhook.** GitHub envía un `ping`, que no es el evento de ningún trigger,
   así que no disparará el agent - eso es lo esperado.

**Con qué puede dispararse un trigger de GitHub**, su `event`, con lo que dispara por defecto:

| `event` | Se dispara con, salvo que `actions` diga otra cosa | Afina también por |
|---|---|---|
| `issues` (por defecto) | Una issue nueva (`opened`) | |
| `pull_request` | `opened`, `ready_for_review`, `review_requested` | `branches` (la base) |
| `issue_comment` | Un comentario nuevo (`created`) | `mention`, una frase que debe contener, como `@agent` |
| `workflow_run` | Un run terminado (`completed`) que falló | `conclusions`, `branches` |
| `release` | Una release publicada | |
| `push` | Un push a una rama | `branches` |

**De quién son las issues que lo disparan.** En un repositorio público cualquiera
puede abrir una issue, y cada una sería un run y una página de texto ajeno en el
prompt. Por eso una issue, una pull request o un comentario solo dispara cuando
GitHub considera a su autor `OWNER`, `MEMBER` o `COLLABORATOR` del repositorio -
pon `authors` en `anyone` para dejar pasar a todos. Un bot nunca lo dispara, ni
tampoco la cuenta con la que se conectó el trigger, así que un agent que comenta
a través de ella no puede dispararse a sí mismo.

Cuando una entrega se rechaza, diagnostícala en la pestaña **Recent Deliveries**
del webhook en GitHub: muestra la petición exacta y la respuesta. Un `403` ahí es
una firma que no cuadra - casi siempre el secreto está mal o el content type no
es `application/json`.

## El contrato de la carga para las fuentes entregadas por relé { #the-payload-contract-for-relay-delivered-sources }

GitHub es el dueño de la forma de su carga, y la de una fuente sondeada la lee el
adaptador que la lee - los filtros de un trigger de Gmail o de Outlook se
contrastan con el propio mensaje, así que no hay contrato que tú tengas que cumplir.

El que sí es tuyo es la fuente comodín `webhook` - **API** en los diálogos. **No
tiene filtro**: una entrega verificada dispara, y todo el cuerpo JSON se añade al
prompt. Úsala para cualquier cosa que ningún portal cubra - vigilar un feed para
el que ningún provider expone una API (una página de LinkedIn, un anuncio de un
marketplace), o cualquier herramienta que sepa hacer POST - siendo el relé que tú
escribas el que vigila.

Aquí había antes una fuente `email`, y era esta misma con otro nombre: renombraba
dos campos del filtro y te pedía ejecutar un relé - un code step de Zapier o de
Make, un script pequeño - que firmara y nos enviara JSON, porque nada en este
producto podía recibir correo. Se quitó por la misma razón que `linkedin`: una
entrada de un desplegable cuyo nombre promete una integración que no existe.
Gmail la sustituyó como cuenta conectada de verdad (más arriba), y un buzón
alimentado por un relé es la fuente API con un ejemplo documentado.

**Un correo alimentado por un relé, como fuente API:**

```json
{ "from": "billing@acme.com", "subject": "Invoice #4021", "body": "…" }
```

Ya nada filtra por esos nombres, así que todo el cuerpo llega al prompt y el
agent lo lee. Si lo que quieres es el *filtrado*, conecta el buzón en su lugar.

## Firmar una entrega tú mismo { #signing-a-delivery-yourself }

Para la fuente genérica `webhook` (y para probar a mano la fuente de GitHub), la
petición la firmas tú. Dos trampas deciden si la firma verifica, porque las dos
cambian los bytes:

- **Firma los bytes que envías, y solo esos.** `echo` añade un salto de línea
  final que se firma pero puede no enviarse, o enviarse sin haberse firmado; usa
  `printf '%s'` y pasa el cuerpo con `curl --data-raw` para que no se añada ni se
  interprete nada.
- **No vuelvas a serializar.** Firmar un dict y dejar después que tu cliente HTTP
  lo recodifique produce bytes distintos (claves reordenadas, espaciado
  distinto). Firma una cadena y envía *esa misma* cadena.

=== "curl"

    ```bash
    SECRET='your-signing-secret'
    URL='https://api.example.com/api/v1/webhooks/triggers/webhook/<trigger_id>'
    BODY='{"hello":"world"}'

    SIG="sha256=$(printf '%s' "$BODY" | openssl dgst -sha256 -hmac "$SECRET" | sed 's/^.* //')"

    curl -sS -X POST "$URL" \
      -H 'Content-Type: application/json' \
      -H "X-Signature-256: $SIG" \
      --data-raw "$BODY"
    ```

=== "Python (httpx)"

    ```python
    import hashlib
    import hmac

    import httpx

    secret = b"your-signing-secret"
    url = "https://api.example.com/api/v1/webhooks/triggers/webhook/<trigger_id>"
    body = b'{"hello":"world"}'

    signature = "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest()

    # content=body sends these exact bytes. json=... would re-serialize and sign nothing.
    httpx.post(
        url,
        content=body,
        headers={"Content-Type": "application/json", "X-Signature-256": signature},
    )
    ```

Para la fuente `github` el algoritmo es idéntico; solo cambia el nombre de la
cabecera, que pasa a ser `X-Hub-Signature-256`.

**Firma también la hora, contra repeticiones.** Una firma solo del cuerpo no lleva
hora, así que una entrega capturada se podría reenviar para siempre. Envía
`X-Signature-Timestamp` (segundos Unix) y firma en su lugar
`{timestamp}.{body}`: una entrega a más de cinco minutos de nuestro reloj se
rechaza, y quitar la cabecera para repetirla también falla, porque la firma ya no
cubre el cuerpo solo. Un remitente que no envía marca de tiempo se verifica como
antes.

```bash
TS="$(date +%s)"
SIG="sha256=$(printf '%s.%s' "$TS" "$BODY" | openssl dgst -sha256 -hmac "$SECRET" | sed 's/^.* //')"
curl -sS -X POST "$URL" -H 'Content-Type: application/json' \
  -H "X-Signature-Timestamp: $TS" -H "X-Signature-256: $SIG" --data-raw "$BODY"
```

## Zapier y Make no pueden hacer esto sin un code step { #zapier-and-make-cannot-do-this-without-a-code-step }

!!! warning "Ninguno de los dos tiene una acción HMAC"

    Sus pasos estándar de «POST a un webhook» envían el cuerpo pero no pueden
    firmarlo, así que cada entrega llega sin firmar y se rechaza con `403`.
    Cuenta con una hora con un code step, no con cinco minutos de clics.

Es tentador echar mano de una acción de webhook sin código en Zapier o en Make.
Tienes que añadir su **code step** (el *Code by Zapier* de Zapier, el módulo
*Custom JS / functions* de Make), calcular el HMAC `sha256=<hex>` sobre el cuerpo
exacto que vas a enviar, y poner con él la cabecera `X-Signature-256`.

Eso funciona, pero sé honesto sobre el coste: es más o menos una hora con un code
step, no cinco minutos de clics. Si lo único que quieres es comprobar el trigger
de principio a fin, firma antes una petición a mano con el fragmento de arriba.

## Probar en local { #testing-locally }

!!! tip "Prueba *Run now* antes de configurar un provider"

    Dispara cualquiera de los dos tipos de trigger una vez, bajo demanda, sin
    firma y sin webhook de por medio - la forma más rápida de confirmar que el
    agent, su prompt y su budget se comportan.

En un portátil `PUBLIC_BASE_URL` vale por defecto `http://localhost:8000`, así
que la URL que te entrega el diálogo es inalcanzable desde GitHub o desde
cualquier relé alojado - no pueden ver tu máquina. Dos maneras de salvarlo:

- **Usa simplemente Run now.** *Run now* dispara cualquiera de los dos tipos de
  trigger una vez y bajo demanda - un horario dispara una vez de más con su
  cadencia intacta, y un **trigger de evento dispara también**, como disparo
  manual de prueba: el agent ejecuta su prompt base **sin contexto de entrega,
  sin firma y sin webhook de por medio**. Es la forma más rápida de confirmar que
  el agent, su prompt y su budget se comportan sin ningún provider configurado.
  Un trigger en pausa se ejecuta una vez y sigue en pausa, con las reglas de reanudar; uno archivado se rechaza
  hasta restaurarlo. Su única
  laguna es que no recorre el camino de la firma ni una carga real, así que no
  pillará un secreto equivocado ni un campo mal nombrado.

- **Expón el puerto con un túnel** cuando sí quieras probar el camino real del
  webhook. Apunta un túnel a la API, pon `PUBLIC_BASE_URL` a la dirección pública
  del túnel, y **crea el trigger después de eso** - la URL se construye a partir
  de `PUBLIC_BASE_URL` en el momento de leerla, así que un trigger creado antes
  del cambio seguiría entregando una URL de `localhost`.

  ```bash
  cloudflared tunnel --url http://localhost:8000
  # then set PUBLIC_BASE_URL to the printed https URL, restart the API,
  # and create the trigger
  ```

  Apunta el provider (o tu script de firma) a la URL del túnel y la entrega llega
  a tu máquina como cualquiera alojada.

## Resumen { #recap }

- Un trigger usa una **URL** y un **secreto de firma**. La URL es su identidad;
  el secreto es una credencial. Cambiar el secreto de Linear requiere un trigger nuevo.
- La firma es un `HMAC-SHA256` sobre los **bytes crudos exactos**, en el esquema
  de cada provider, y es lo que hace que una entrega sea auténtica y no solo esté
  bien dirigida. Usa el mismo secreto de firma en el provider y en AgenticOS.
- Una respuesta de éxito (`202`, o `200` para Linear) significa **aceptado**, no terminado. Lee el run en Activity.
- **Los buzones, los archivos y los calendarios se sondean**, así que no tienen
  URL ni secreto alguno - conecta la cuenta y ese es todo el montaje.
- Un filtro de remitente solo se dispara con correo que firmó el dominio del
  remitente.
- La hora de una programación se lee en su zona horaria, la tuya por defecto.
- En un portátil, echa mano de **Run now** antes que de un túnel.


Las conexiones incorporadas de Google, Microsoft, Slack e IMAP también funcionan aquí. [Integraciones incorporadas](integrations.md) explica configuración, selección de cuenta, capabilities, operaciones workflow, sincronización de conocimiento y cursores persistentes.
