---
source_sha: "f84c7a02189c"
---

# El spec del agent { #the-agent-spec }

El tipo que más peso soporta de toda la plataforma: el Builder lo edita, la base
de datos lo versiona, la factory lo instancia y los clientes lo exportan como
YAML a sus propios repositorios de git.

Se genera a partir del código fuente, porque el razonamiento vive en los
docstrings — y por eso la documentación de campos generada más abajo se queda en
inglés.

::: app.agents.spec.AgentSpec

## Variables { #variables }

`{{nombre}}` en `instructions` se rellena al empezar cada run: con una variable del
sistema que la plataforma conoce (la fecha y la hora, quién ha iniciado sesión y sus
[grupos](../departments.md), la organización, el agent, el canal) o con una de las `variables` propias del agent.
`time_zone` decide qué reloj lee `{{current_time}}`. Publicar rechaza un nombre que
no sea ninguna de las dos cosas.

`{{platform_name}}` es el nombre fijado en Admin → Settings → Identity, o `AgenticOS`
si no se ha fijado ninguno, y `{{channel}}` nombra con él la consola web («the AgenticOS
console»). Consulta [adónde llega el nombre del despliegue](../deployment.md#identity). Un agente que
define su propia variable `platform_name` conserva su valor: el nombre pasó a ser una
variable del sistema después de que los agentes pudieran definirlo.

`{{language}}` es el idioma guardado en la cuenta de la persona para la que se ejecuta el run, expresado como nombre de idioma (English, Polish, German, Turkish, French, Dutch, Brazilian Portuguese, Ukrainian o Bulgarian). Si el run no tiene una persona o una preferencia admitida, usa English; los runs desatendidos no toman el idioma de quien los publicó.

El contexto de la persona trata este valor como alternativa: los requisitos explícitos del agente y las peticiones del usuario conservan su prioridad de instrucciones. En los demás casos la respuesta sigue el mensaje actual, después el idioma establecido si el mensaje es ambiguo y, solo entonces, la preferencia de la cuenta. Las fuentes citadas y las salidas de herramientas no fijan el idioma. Las instrucciones publicadas no se reescriben: revisa y publica de nuevo una copia antigua de AgenticOS que imponga expresamente el idioma de la cuenta si quieres este criterio basado en la conversación. Mantén los requisitos deliberados de idioma fijo de otros agentes.

Cuatro variables del sistema leen el estado de la plataforma en lugar de la petición, y
una ejecución lee cada una solo cuando la nombran las instrucciones de su propio agent:

| Variable | Qué contiene |
|---|---|
| `{{automations}}` | Las rutinas y watches de este agent que configuró la persona: horario, próxima ejecución, si están activos, en pausa o detenidos, y el error de una última ejecución |
| `{{waiting_for_user}}` | Las aprobaciones que esperan a la persona, sus tarjetas de Inbox sin leer y sus tareas de hoy o vencidas, en su propia zona horaria |
| `{{user_connections}}` | Las cuentas y servidores MCP conectados de la persona y los de la organización, y si cada uno está conectado, necesita iniciar sesión o está desactivado |
| `{{user_role}}` | El rol de la persona en la organización y los permisos que le da, acotados por los scopes de una clave de API |

Se leen como la persona, con sus permisos, y se escriben solo donde la respuesta la lee
únicamente ella: su propio chat, un mensaje directo o su propia rutina programada. Un chat
de grupo, un chat compartido con cualquiera o por enlace, un chat de proyecto, un visitante,
una clave de API, un disparador de eventos y una ejecución que cita lo que otros escribieron,
como un agente que rellena una columna de tabla, reciben una línea que dice que el estado no
se muestra ahí.

Una rutina no puede leer el Inbox, así que su `{{waiting_for_user}}` lo dice y
lista solo tareas. Los delegados leen los mismos valores; una variable de estado que el
propio agent de la ejecución no nombra queda vacía. Las listas se cortan en diez entradas
y dicen cuántas quedan. Un agent que define su propia variable con uno de estos nombres
conserva su valor.

::: app.agents.spec.PromptVariableSpec

## Delegación { #delegation }

Dos formas, y [Conceptos](../concepts.md#delegate-vs-inline-specialist) explica a
cuál recurrir. `subagents` contiene la primera; la segunda vive en la
configuración de la [capability `subagents`](capabilities.md#delegation).

::: app.agents.spec.SubagentRef

`external_agents` nombra agents remotos de A2A registrados en la organización, a los que la
[delegación](capabilities.md#remote-agents) llama junto a estos.

::: app.agents.spec.ExternalAgentRef

::: app.agents.spec.SpecialistSpec

## Budgets { #budgets }

::: app.agents.spec.BudgetSpec

## Avisos { #alerts }

::: app.agents.spec.NotificationSpec

::: app.agents.spec.AlertSpec

::: app.agents.spec.AlertAudience

## Ajustes del modelo { #model-settings }

::: app.agents.spec.ModelSettingsSpec

## Observabilidad { #observability }

::: app.agents.spec.ObservabilitySpec

## Voz a texto { #speech-to-text }

El proveedor, el modelo, la clave y el idioma con los que se transcriben el
dictado de un agent y las notas de voz de canal que hereda, cuando difieren de
los de la organización. La clave es el id de un secreto del vault, nunca la
clave misma. [Servicios de ML](../ml-services.md#which-engine-a-recording-reaches)
tiene el orden en que se resuelven. Un spec que lleva este bloque no se puede
importar en un despliegue anterior al bloque: su spec rechaza los campos que no
conoce.

::: app.agents.spec.SpeechToTextSpec

## Voz { #voice }

Cómo atiende el agent una [llamada de voz](../voice.md): el modelo realtime, la
clave del vault, la voz y los límites propios de la llamada. Es opcional, y un
bloque con todo vacío se lee como si no hubiera bloque, así que los specs
escritos antes de él cargan sin cambios y `SPEC_VERSION` no se movió. Como el
bloque de voz a texto, un spec que lo lleva no se puede importar en un
despliegue anterior al bloque.

| Campo | Qué contiene |
|---|---|
| `provider` | Un provider del catálogo realtime: `openai`, `azure`, `google` o `xai` |
| `model` | Un modelo realtime de ese provider. Para Azure, déjalo vacío y usa los dos campos de abajo |
| `deployment` | Solo Azure: el nombre del deployment al que van las llamadas |
| `base_model` | Solo Azure: el modelo del catálogo que ejecuta ese deployment, que decide sus voces y su precio |
| `secret_id` | La clave del vault con la que se sostienen las llamadas: un id, nunca la clave |
| `voice` | Una de las voces del modelo; vacío usa la voz por defecto del modelo |
| `language` | Un código ISO-639-1 en el que habla el agent; vacío sigue a quien llama |
| `max_call_seconds` | La llamada más larga, de 60 a 3000; vacío son 600 (10 minutos) |
| `voice_note` | Hasta 1000 caracteres que se añaden a las instrucciones del agent solo en las llamadas |

Toda regla que abarca varios campos se comprueba al publicar la versión, no al
guardar el borrador, porque el Builder autoguarda entre elegir un provider y
elegir su modelo. La publicación se rechaza, nombrando la sección de voz,
cuando:

- falta el provider, o el catálogo de este despliegue no tiene ese provider;
- falta el modelo o no es un modelo realtime que el catálogo ofrezca para ese
  provider (para Azure, el modelo base), o una sección de Azure no nombra ningún
  deployment;
- la voz no es una de las voces del modelo;
- no se ha elegido ninguna clave, o la clave no pasa la comprobación común: su
  propósito no es el provider, su tipo no es el del provider (`api_key`, o
  `azure_openai` para Azure), pertenece a otra organización o quien publica no
  puede verla;
- el idioma no es un código que las llamadas acepten.

Las capabilities que una llamada no puede ejecutar no bloquean la publicación;
se dejan fuera de las llamadas y el Builder las enumera.

::: app.agents.spec.VoiceSpec

## Agents de sistema { #system-agents }

Un [agent de sistema](../concepts.md#system-agent-spec) - un juez, un generador
de casos, un redactor o clasificador de lagunas, el asistente de mejora - tiene
más reglas. Guardar su borrador rechaza lo que nunca puede usar; publicarlo
rechaza además instrucciones vacías y un `max_tokens` por debajo del mínimo de
su tipo.
Se ejecuta solo con lo que su versión puede contener, y busca en las bases de
conocimiento de las que trata su run.

::: app.agents.system_agents.unusable_parts

::: app.agents.system_agents.incomplete_parts

::: app.agents.system_agents.for_the_platform
