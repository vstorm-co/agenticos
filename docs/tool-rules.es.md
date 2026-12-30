---
title: "Reglas de herramientas"
description: "Exige que una persona apruebe ciertas herramientas en todos los agents y workflows de tu organización, o prohíbelas, diga lo que diga el agent."
source_sha: "856e6e472e19"
---

# Reglas de herramientas { #tool-rules }

El autor de un agent decide cuáles de sus herramientas [esperan a una
persona](governance.md#approvals). Una regla de herramientas lo decide para toda la
organización: «enviar correo fuera de la empresa siempre necesita a una persona» o
«ningún agent borra un repositorio». Rige para cada agent y cada workflow, lo haya creado
quien lo haya creado, y ninguno de sus ajustes la anula.

Una regla solo puede hacer las cosas más estrictas. Dice una de dos cosas sobre una
herramienta:

- **`ask`** - una persona aprueba cada llamada.
- **`deny`** - la llamada se rechaza. Nadie puede aprobarla y no se envía nada.

Cuando varias reglas afectan a una llamada, gana `deny`.

## Escribir una regla { #writing-a-rule }

Las reglas se gestionan por la API en `/api/v1/tool-rules`, y lo hace un miembro con
`tool_rules:manage`. Lo tienen el Owner y los Admins, y puede tenerlo un rol propio. Ningún
preajuste de clave de API lo incluye, ni siquiera **Full access**: elígelo en **Custom**.
Ninguna herramienta de la plataforma escribe reglas, así que un agent no puede relajar sus
propios límites.

```json
{
  "decision": "ask",
  "tool": {
    "source": "mcp",
    "connection_id": "6b0f1c1e-3a53-4e0f-9a43-5a2f6f0a7c11",
    "tool": "send_email"
  },
  "when": [
    {"arguments": ["to", "cc", "bcc"], "test": "emails_outside", "values": ["acme.com"]}
  ]
}
```

Esta regla pregunta por `send_email` cuando una dirección en `to`, `cc` o `bcc` está fuera
de `acme.com`. Un mensaje a un compañero sale como antes.

`tool` indica de qué trata la regla:

| `source` | Qué indica |
|---|---|
| `capability` | Una herramienta incluida en AgenticOS, por `capability_id` y el id de la herramienta. Un agent que le cambia el nombre sigue cubierto |
| `mcp` | Una herramienta de un servidor MCP, por la `connection_id` de la organización o por el `catalog_key` de un servicio |
| `platform` | Una herramienta del [servidor MCP de AgenticOS](mcp.md) |

Omite dentro el campo `tool` para cubrir todas las herramientas de esa capability, de ese
servidor o de la plataforma. Una regla así no admite condiciones. Una organización puede
tener 200 reglas.

`GET /api/v1/tool-rules/tools` lista lo que una regla puede nombrar: las capabilities, las
conexiones compartidas que puedes usar, los servicios del catálogo y la plataforma. Cada
herramienta trae los argumentos que una condición puede comparar. No se pregunta a ningún
servidor por sus herramientas, así que una conexión que nadie ha probado no muestra
ninguna. Las conexiones propias de los miembros no están en la lista.

Con `arguments_incomplete`, una herramienta puede aceptar argumentos que no están en la
lista: nada los describe, o el esquema de la herramienta es demasiado largo para listarlo
entero o se contiene a sí mismo. Una condición también puede nombrar uno de esos.

### Condiciones { #conditions }

La regla se aplica cuando se cumple cada entrada de `when`. Dentro de una entrada basta un
argumento que coincida. Un punto entra en un objeto, y las listas se recorren enteras:
`message.recipients.address` lee la dirección de cada destinatario.

| `test` | Se cumple cuando |
|---|---|
| `emails_outside` | Una dirección no está en ninguno de los dominios indicados. `*.example.com` es cualquier subdominio. También cuenta una dirección entre comillas junto al nombre del remitente |
| `matches` | Un valor encaja con alguno de los patrones, sin distinguir mayúsculas |
| `not_matches` | Un valor no encaja con ninguno de los patrones, comparado exactamente |

En un patrón solo `*` es especial, y equivale a cualquier texto.

Cuando AgenticOS no puede saber si una condición se cumple, la regla se aplica. Eso incluye
un mensaje sin destinatario con `emails_outside`: una respuesta puede tomar sus
destinatarios del hilo. También incluye una llamada con demasiado que comparar, como un
texto muy largo o una lista muy larga.

!!! warning "Para limitar direcciones, di cuáles están permitidas"

    `matches` sobre una URL es una lista de lo prohibido, y una dirección se puede escribir
    de muchas maneras. Usa `not_matches` con las direcciones que permites, empieza cada una
    por `https://` y termina el host con una barra: `https://acme.com/*`. Sin esa barra,
    `https://acme.com*` también permite `acme.com.other.com`.

- En el host de un patrón `not_matches`, `*` es solo una parte del host, así que
  `https://*.acme.com/*` no permite `https://other.com/a.acme.com/`.
- Un patrón sin `https://` se compara con una URL a partir de su host. Un patrón con
  `https://` no cubre `http://`.
- Si una herramienta admite direcciones sin `https://`, parecen texto corriente y el patrón
  las compara como texto.

### A qué servidores llega una regla { #which-server-a-rule-reaches }

Una regla sobre un servidor MCP sigue al servidor, no al nombre de la conexión. También
cubre otras conexiones a ese servidor, incluidas las cuentas propias de los miembros.

- **Una herramienta** queda cubierta en cada conexión al mismo host y puerto.
- **Un servidor entero** cubre todas las herramientas en la misma dirección. Los finales
  `/mcp` y `/sse` son una sola dirección. En otra ruta del host cubre las herramientas que
  el servidor tenía al escribir la regla o tiene ahora, porque una pasarela de la empresa
  puede servir sistemas distintos en rutas distintas. Las cubre todas cuando esa lista no
  se conoce o cuando el host es de un servicio del catálogo incluido.
- **Un servicio del catálogo** (`catalog_key`) cubre cada cuenta de ese servicio y un
  servidor añadido a mano en su host.

Una regla recuerda dónde estaba su servidor. Si alguien dirige la conexión a otro sitio,
quedan cubiertas las dos direcciones. La regla guarda las 50 últimas, y la primera siempre:
la dirección para la que se escribió o, en un servicio sin dirección en el catálogo, la
primera que dejó una conexión compartida. Si una dirección fue un error, borra la regla y
escríbela de nuevo.

Algunos servicios no tienen una dirección fija, como GitLab o Snowflake. Ahí la regla toma
las direcciones de las conexiones compartidas de la organización con ese servicio. Sin una
conexión compartida ni un servidor propio publicado, un servidor que alguien añade a mano
**no** queda cubierto.

Un servidor propio que publicaste como servicio no cuenta como host del catálogo para una
regla sobre una sola conexión, porque puede estar detrás de una pasarela. Una regla por su
`catalog_key` cubre el host entero.

!!! note "Dos cosas que una regla no puede ver"

    El mismo servidor en otro dominio es, para una regla, otro servidor. Y si un servidor
    cambia el nombre de su herramienta, la regla ya no la encuentra: la lista marca entonces
    la regla con `tool_unknown`.

### Avisos en la lista { #warnings-in-the-list }

Una regla se guarda aunque algo en ella no se haya podido comprobar, y la lista dice qué:

| Aviso | Significado |
|---|---|
| `server_removed` | La conexión se borró. La regla sigue cubriendo otras conexiones a ese servidor |
| `tool_unknown` | El servidor no listó esta herramienta. La regla se conserva, porque otra cuenta del mismo servidor puede tenerla |
| `tool_unchecked` | No se conocen las herramientas del servidor. Prueba la conexión para comprobar el nombre. Una regla sobre un servidor entero escrita antes de la primera prueba cubre el host entero, también después |
| `argument_unknown` | La herramienta ya no tiene un argumento que nombra la regla, así que esa condición no la acota |
| `arguments_unchecked` | La herramienta no describe sus argumentos, o su esquema es demasiado largo para leerlo, así que no se comprobaron sus nombres. Con un esquema demasiado largo, la condición no acota la regla |
| `runs_locally` | El provider del modelo puede ejecutar esta herramienta por su cuenta. La regla hace que la ejecute AgenticOS, consulta [más abajo](#what-the-model-provider-runs) |

### Ver qué detiene una regla antes de guardarla { #before-you-save }

Una rutina o un workflow que usaba una herramienta sin preguntar a nadie se detiene en la
regla desde el momento en que la guardas. Mira antes cuáles son:

- `POST /api/v1/tool-rules/preview` para una regla nueva,
- `POST /api/v1/tool-rules/{id}/preview` para un cambio en una regla.

Envía lo que guardarías. No se escribe nada. La respuesta muestra en `items` cada rutina
activa y cada workflow publicado que hoy usa la herramienta sin preguntar a nadie. Lo que ya
pregunta no aparece, porque ahí la regla no cambia nada. Las condiciones no se comparan con
ninguna llamada, así que en la lista también está aquello cuyas llamadas quizá nunca las
cumplan.

Para que una parte siga funcionando, nombra esos elementos en `keep` al guardar:

```json
{
  "decision": "ask",
  "tool": {
    "source": "mcp",
    "connection_id": "6b0f1c1e-3a53-4e0f-9a43-5a2f6f0a7c11",
    "tool": "send_email"
  },
  "keep": [
    {"kind": "routine", "id": "0b2d6f5e-8a0c-4c52-9a43-1f7a8e6d2c90", "review_token": "..."}
  ]
}
```

Cada uno pasa a ser un [consentimiento](#standing-consent) tuyo, para el que necesitas lo
mismo que para cualquier otro. `can_consent` dice si lo tienes. Si un elemento ya no es como
lo viste, el guardado se rechaza con 409, no se escribe nada y la respuesta nombra el
elemento.

| En la respuesta | Significado |
|---|---|
| `suggested` | `false` cuando un consentimiento dejaría pasar más que hoy, porque algunas llamadas ahora preguntan o se rechazan |
| `follows_published_agent` | Se usa la versión publicada del agent, así que un consentimiento vale también para instrucciones escritas después |
| `not_listed` | Cuántos más hay. Una vista previa muestra 500, y la regla se aplica también al resto |
| `hidden` | Cuántos más hay que no puedes abrir. La regla se les aplica |
| `unlisted_accounts` | De cuántas cuentas del servidor no se conocen las herramientas. Prueba sus conexiones y vuelve a mirar, porque lo que las usa no está en la lista |

Un cambio en una regla pone fin a todos sus consentimientos. Por eso la vista previa de un
cambio también muestra lo que funciona con uno de ellos, y `keep` le da uno nuevo.

**A quién se avisa.** El creador de cada rutina y quien publicó cada workflow que la regla
detiene reciben una notificación, con cinco nombres como máximo. Si quien lo publicó dejó la
organización, la recibe el propietario del workflow. No muestra las condiciones de la regla.

La lista y los avisos solo cubren rutinas y workflows. La regla cubre también chats, canales,
vigilancias y evals.

## Qué cubre una regla { #what-a-rule-holds }

- **Cada agent**, se ejecute donde se ejecute: chat, canales, voz, la API, embeds, rutinas,
  vigilancias, evals y el [modo código](governance.md#code-mode). También sus delegados.
- **Los pasos de workflow que llaman a una herramienta**:
  [**Call an MCP tool**](reference/workflow-nodes.md#mcp-call), también con la aprobación en
  **Never**, y los pasos de [productos conectados](integrations.md) como Gmail, Outlook,
  Slack, Teams o Google Drive. Una herramienta llamada desde un
  [paso de Python](reference/workflow-nodes.md#python) queda cubierta igual, y también el
  agent de un paso de agent.
- **[Las páginas de MCP Apps](mcp.md#pages-a-tool-comes-with)** en una conversación, cuando
  llaman a las herramientas de su servidor. La página en sí sigue abriéndose.

Una regla nueva o cambiada llega a un run en marcha en unos 10 segundos. Un paso de
workflow lee las reglas antes de cada intento.

### Qué no cubre una regla { #what-a-rule-does-not-hold }

Algunos pasos de workflow actúan sin llamar a una herramienta, así que ninguna regla puede
nombrarlos:

- **Correo, chat y notificaciones** - `email.send`, `flow.await_reply`, `notification.send`,
  `outlook.message.mark` y los pasos que envían mediante un
  [bot de canal](reference/workflow-nodes.md#channels) en Slack, Teams, Telegram,
  Mattermost o WhatsApp, o que leen sus canales y miembros (`slack.message.send`,
  `teams.message.update` y los demás).
- **La web** - `http.request`, `http.download`, `http.upload` y `webhook.respond`.
- **Tablas, conocimiento y memoria** - cada paso `table.*`, `knowledge.add`,
  `knowledge.search` y `memory.observe`.
- **Archivos y código** - los pasos `file.*`, `convert.*`, `text.*` e `image.*`, los propios
  pasos de código y lo que hace un script en una sandbox.
- **Modelos** - los pasos `ai.*` y `decide.*`.

`workflow.run` tampoco está cubierto, pero el workflow que inicia sí, por las mismas reglas.
Para controlar los pasos anteriores, pon delante un paso
[**Ask for approval**](reference/workflow-nodes.md#human-approval) o limita quién puede
[editar workflows](permissions.md).

### Lo que ejecuta el provider del modelo { #what-the-model-provider-runs }

Algunos modelos buscan en la web o leen una página del lado del provider, donde no se podría
preguntar a nadie. Una regla sobre una herramienta así hace que la ejecute AgenticOS. No
tienes que configurar nada.

Una regla añadida mientras se escribe una respuesta no detiene una búsqueda que el provider
está haciendo para esa respuesta. Funciona a partir de la siguiente. Detén el run si no
puedes esperar.

## Quién aprueba { #who-approves }

Solo un miembro que tiene `approvals:decide` **en el momento de decidir**. En un workflow la
solicitud va a quienes el paso nombra para aprobar, o a todos los que tienen ese permiso si
no nombra a nadie. Una persona nombrada que perdió el permiso ya no puede decidir.

Si se escribe una regla cuando un paso ya espera una respuesta, esa respuesta cuenta para la
regla solo si la da alguien con el permiso. Si no, el paso pregunta otra vez: a las personas
que nombra y tienen el permiso, o a todos los que lo tienen cuando ninguna de ellas lo tiene.

La solicitud dice que la organización la exige. Su respuesta cuenta una vez:

- No se puede recordar para el chat, y un chat que lo aprueba todo se detiene aquí
  igualmente.
- No puede darla un [revisor de aprobaciones](governance.md#approval-reviewer) ni otro
  agent.
- En una llamada de voz, quien llama decide de viva voz si ha iniciado sesión y tiene el
  permiso. Si no, el agent dice que ahí no se puede hacer.
- Donde no se puede preguntar a nadie, como cuando un delegado trabaja en segundo plano, la
  llamada se rechaza.

Una solicitud en un workflow muestra los primeros 4000 caracteres de los argumentos y avisa
cuando hay más. Un `deny` escrito después de que alguien aprobara detiene la llamada
igualmente.

Una llamada rechazada no rompe el run: el agent recibe el aviso y responde sin ella. Un paso
de workflow falla con `TOOL_DENIED_BY_ORGANIZATION`, que una
[rama de error](reference/workflow-nodes.md#error-handling) puede tratar.

## Dejar que una rutina o un workflow funcione sin preguntar { #standing-consent }

Una rutina a las 6 de la mañana no tiene a quién preguntar. Por eso, quien puede aprobar
puede dar su consentimiento **una vez**: a una herramienta, en una rutina o en una versión
publicada de un workflow. Los chats siempre preguntan.

| | Rutina | Workflow |
|---|---|---|
| El consentimiento es para | La rutina tal como está ahora | Una versión publicada |
| Termina cuando | Cambia lo que hace la rutina | Se publica una versión nueva, que necesita el suyo |
| Quién ve la lista | Su creador, y un miembro que puede ver su agent y tiene `approvals:decide` o `tool_rules:manage` | Un miembro que puede editar el workflow, o que puede verlo y tiene uno de los dos |
| API | `/agents/{id}/triggers/{id}/rule-consents` | `/workflows/{id}/versions/{id}/rule-consents` |

Para darlo hace falta `approvals:decide`, una sesión iniciada en la consola y el ajuste de la
organización que [permite aprobar por
adelantado](governance.md#how-much-one-conversation-wants-to-be-asked). Una clave de API o un
agent no pueden darlo. Cualquiera que vea la lista puede retirar un consentimiento. Un
recordatorio de una sola vez es solo de su creador.

Un consentimiento responde a la regla y a nada más. Si también preguntan el autor del agent,
la conexión o el paso del workflow, la llamada sigue esperando, y la lista dice qué pasos lo
hacen.

### En un workflow { #consent-in-a-workflow }

`GET /workflows/{id}/rule-consents` lista las herramientas del borrador que cubre una regla.
Envía las que aceptas como `rule_consents` al publicar, o da el consentimiento a la versión
más tarde. La publicación es todo o nada: si no se puede dar un consentimiento, no se crea
ninguna versión y la respuesta nombra el campo. Un run de prueba de un borrador siempre
pregunta.

- Un agent en un paso funciona con sus propias herramientas y con las de sus delegados. Si
  el paso sigue la versión publicada de su agent, el consentimiento vale también para
  instrucciones escritas más tarde. Fija la versión para mantenerlos juntos. Lo mismo ocurre
  con una rutina.
- Un paso de Python puede elegir una herramienta MCP o un agent solo cuando se ejecuta. La
  lista nombra esos pasos en `open_steps`, porque el consentimiento vale también para ellos.
- Un workflow iniciado por otro usa los consentimientos de su propia versión.

!!! warning "Un workflow público envía lo que escriben desconocidos"

    Un workflow detrás de un enlace público, un formulario o un webhook también funciona con
    sus consentimientos. Entonces envía, sin preguntar, lo que haya escrito un desconocido.
    En las herramientas importantes, activa `every_time` en la regla.

`"every_time": true` hace que la regla pregunte por cada llamada, también en rutinas y
workflows. Ningún consentimiento vale contra ella, tampoco los dados antes.

### Pedir un consentimiento { #asking-for-a-consent }

El creador de una rutina o quien edita un workflow a menudo no puede dar su consentimiento.
Puede pedírselo a quienes sí pueden: `POST` a la dirección de la lista con `/request` al
final, desde una sesión iniciada en la consola. Quien tiene `approvals:decide` y puede abrir
el agent o el workflow recibe una notificación que dice quién lo pide, las herramientas y la
rutina o el workflow. No muestra las condiciones de la regla. Quien pierde uno de los dos
permisos deja de verla.

Por la misma lista se pregunta una vez al día, y un miembro puede pedir 10 veces por hora.
Cuando no hay nada que consentir, o nadie a quien pedírselo, la petición se rechaza y
`reason` dice por qué.

### Qué pone fin a un consentimiento { #what-ends-a-consent }

- **La regla cambia** de cualquier modo, o se borra.
- **La conexión lleva a otro servidor.** Si vuelve al primero, el consentimiento cuenta de
  nuevo, salvo que alguien haya dado otro o lo haya retirado. Un token nuevo u otra cuenta en
  el mismo servidor **no** ponen fin a un consentimiento. El
  [registro de auditoría](governance.md#audit) guarda ese cambio como
  `mcp_connection.updated`.
- **La organización desactiva** las aprobaciones por adelantado. Si las activa de nuevo, los
  consentimientos vuelven a contar.

No termina cuando se va la persona que lo dio. En un [entorno](environments.md) con una
conexión de prueba, el consentimiento es para esa conexión.

La lista muestra el host del servidor también en la cuenta personal de un creador, para que
quien decide sepa adónde van los datos. No muestra el nombre de la cuenta.

La [revisión de acceso](governance.md#routine-access) de la rutina dice qué cuentas
personales del creador, y qué herramientas de ellas, puede usar la rutina. Las demás no
aparecen en la lista ni en una vista previa, porque ninguna ejecución las llama.

## Qué queda registrado { #what-is-recorded }

Cada regla escrita, cambiada o borrada está en el
[registro de auditoría](governance.md#audit) (`tool_rule.created`, `tool_rule.updated`,
`tool_rule.deleted`), con la regla entera y, si cambió, cómo era antes. También cada
consentimiento dado o retirado (`tool_rule.consent_given`, `tool_rule.consent_revoked`), con
la herramienta, el host del servidor y la rutina o la versión del workflow. También está la
petición de un consentimiento (`tool_rule.consent_requested`), con las herramientas y a
cuántas personas se pidió.

Una llamada hecha gracias a un consentimiento aparece con las aprobaciones, con sus
argumentos y la persona que lo dio. Ahí está también la llamada de un agent que rechazó
una regla. Y también la que se retuvo porque, justo antes de ejecutarse, cambiaron las
reglas o se retiró el consentimiento. Ninguna de las dos se ejecutó ni nombra a una
persona. Un paso de workflow rechazado muestra su error en el run. Una llamada rechazada
desde la página de una MCP App se responde a la página y no se registra.
