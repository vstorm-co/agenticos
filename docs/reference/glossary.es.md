---
source_sha: "ac6b08351946"
---

# Glosario { #glossary }

Las palabras que usa la consola, qué significa cada una y cómo se llama lo mismo
en la API, en el spec y en el YAML que exporta un agent. La consola, el recorrido,
el Architect y estas páginas usan estos nombres; la API y el spec conservan los
suyos, para que un script escrito contra ellos no se rompa con un cambio de nombre.
La consola no tiene versión en español, así que sus nombres aparecen aquí en inglés,
tal como se ven en pantalla.

## Lo que construyes { #what-you-build }

| En la consola | Qué es | En la API y el spec |
|---|---|---|
| Agent | Un asistente con sus propias instrucciones, modelo, conocimiento y herramientas | `agent` |
| Draft | Los cambios sin publicar de un agent; fuera del Builder nadie los ve | `draft_spec` |
| Publish | Congelar el borrador como una versión numerada que ejecutan todas las superficies | `POST /agents/{id}/publish` |
| Version | Un estado publicado de un agent, guardado y comparable | `agent_version` |
| Test panel | El chat junto al Builder que responde como el borrador o como cualquier versión | `is_test` en sus runs |
| Instructions | Lo que se le dice al agent antes de cada conversación | `instructions` |
| Variables | `{{name}}` en las instrucciones, que se rellena al empezar un run | `variables` |
| Primeros mensajes | Lo que un chat vacío ofrece a quien abre el agent, cada uno con un clic | `starters` |
| Capability | Algo que un agent puede hacer, activado en el Builder | `capabilities[]` |
| Skill | Saber hacer escrito una vez y leído por cualquier agent que lo necesite | `skill` |
| Versión del skill | Un estado guardado de un skill, que ya no cambia; **Restore** trae una anterior de vuelta como versión nueva | `skill_version` |
| Main | La línea principal de un skill; un agent en main lee su versión más nueva | `state: main` |
| Fijado | Un agent que se queda en una versión de main de un skill hasta que alguien lo mueve | `state: pinned` |
| Fork | Una línea con nombre de un skill, que parte de una versión de main, con versiones propias para algunos agents | `skill_fork`, `state: fork` |
| Detrás de main | Cuántas versiones de main no ha tomado un agent fijado o un fork | `behind_main` |
| Ponerse al día | Llevar un agent fijado o un fork a la versión más nueva de main; solo a petición y tras comprobarlo | `/skills/behind-main` |
| Context file | Conocimiento fijo que un agent siempre tiene, como un glosario o una política | `context` |
| Knowledge base | Documentos que un agent busca y cita | `collection` |
| Version (de un documento) | Uno de varios archivos que son el mismo documento en momentos distintos. Una búsqueda lee la actual | `edition`, `document_group` |
| Knowledge gap | Un tema de preguntas que una knowledge base no pudo responder, agrupadas por significado; Improve las cuenta como **Missing from the knowledge base** | `knowledge_gap_topic` |
| App | Una página que publica un agent, como un informe o un pequeño panel | `artifact` |
| Architect | El asistente opcional en la esquina de cada página, desactivado por defecto, que puede construir agents contigo | `platform-assistant` |
| System agent | Un agent que ejecuta la propia plataforma, como un juez, el gap drafter o el gap classifier; aparece aparte en **System agents** | `kind` distinto de `agent` |
| Asistente de autoría | Sugiere cambios a un agent, un skill o un archivo de contexto a partir de respuestas valoradas negativamente; una persona decide cada uno | `authoring` |
| Sugerencia | Un cambio propuesto al draft, que se acepta, edita o descarta por separado | `spec_proposal_hunk` |
| Cambio de ajuste | Una sugerencia de cambiar una parte de la configuración de un agent, como su modelo o una capability | hunk `spec_field` |
| Cambio a un archivo de contexto | Un cuerpo nuevo que el asistente propone para un archivo de contexto, aplicado o descartado en la página Context | `context_proposal` |
| AgenticOS | El agent de uso general con el que una organización nueva empieza en Chat, y aquello con lo que empieza un agent nuevo | `general/agenticos` |

## Dónde se ejecuta { #where-it-runs }

| En la consola | Qué es | En la API y el spec |
|---|---|---|
| Chat | La conversación web con un agent | `conversation` |
| Channel | Slack, Telegram, Mattermost, Teams, Discord, Matrix o WhatsApp, donde las personas hablan con un agent | `channel_bot` |
| Sala | Una conversación que las personas comparten por pertenencia, abierta o privada; un agent responde en ella cuando alguien lo nombra con `@`. No es un channel: un channel es otro producto donde las personas hablan con un agent | `conversation` con `kind: room`, `/rooms` |
| Hilo | Las respuestas a un mensaje de una sala, leídas en una columna junto a ella | `reply_to_message_id` |
| Routine | Un agent que se ejecuta solo, con un horario o un evento | `trigger` |
| Archivada (base de conocimiento) | Una base de conocimiento apartada sin borrar nada: de solo lectura, con sus sincronizaciones programadas detenidas y omitida por los agents que la vinculan; **Restaurar** la devuelve tal como estaba | `archived_at` |
| Archivado (skill) | Un skill apartado sin borrar nada: de solo lectura, sin cargarse en los agents que lo vinculan y con sus sesiones de mejora y comprobaciones abiertas canceladas; **Restaurar** lo devuelve tal como estaba | `archived_at` |
| Archivada (conexión MCP) | Una cuenta MCP apartada sin borrar nada: de solo lectura, con su credencial y sus vínculos conservados y sus herramientas fuera de cada run; **Restaurar** la devuelve encendida o apagada, como estaba | `archived_at` |
| Archivada (rutina) | Una rutina apartada porque ya no se necesita: detenida, fuera de la lista por defecto, con su webhook eliminado en el proveedor; **Restaurar** la devuelve en pausa | `archived_at` |
| Suite de evals | Un dataset con el que se mide un agent, ejecutado con un horario, al publicar o promocionar, o tras un cambio | `eval_suite` |
| Run | Una vez que un agent respondió, con su coste y sus pasos | `agent_run` |
| Environment | Una etapa con nombre, como producción, que apunta a una versión | `environment` |
| Guardiana | Una suite de evals que un entorno exige que pase en una versión antes de aceptarla | `guard_suite_ids` |
| Excepción | Una promoción por encima de guardianas que no pasaron, con un motivo | `override_reason` |
| MCP server | Un servidor de herramientas externo al que llaman los agents, conectado una vez | `mcp_connection` |
| Remote agent | El agent de otro proveedor, al que se llega por A2A y en el que delegan los agents | `external_agent` |
| Agent2Agent (A2A) | El protocolo con el que los agents de otros sistemas envían tareas a un agent | `a2a_enabled` |
| Sandbox | Un ordenador aislado donde un agent escribe archivos y ejecuta código | `sandbox` |
| Documents | Los archivos que los agents guardan para una persona, adjuntos o escritos, en sus sandboxes | `workspace` |

## Quién decide { #who-decides }

| En la consola | Qué es | En la API y el spec |
|---|---|---|
| Organization | La empresa o el equipo al que pertenece todo | `organization` |
| Administrador del despliegue | Una cuenta que administra el despliegue y tiene todos los permisos en cada organización a la que pertenece | `users.is_app_admin` |
| Administrador de la organización | Un miembro con el rol Admin en una organización concreta | `organization_members.role = admin` |
| Group | Un departamento o equipo con el que se comparten agents, skills y conocimiento | `group` |
| Lead | Un miembro del grupo que decide quién más está en él | `is_lead` |
| Approval | Una llamada a herramienta que espera a que una persona la permita | `approval` |
| Routine access | Lo que una rutina puede alcanzar y, por herramienta, Run freely, Ask first u Off | `GET`/`PUT /agents/{id}/triggers/{trigger_id}/access` |
| Trust the agent | Un horario que sigue las fuentes de su agent sin una nueva revisión | `mode: trust_agent`, `routines_may_trust_agent` |
| Budget | Un límite de gasto que detiene los runs al alcanzarse | `budget` |
| Guardrails | Comprobaciones que redactan o bloquean lo que pasa por un run | `guardrails` |
| Vault | Donde se guardan claves y tokens, sellados y nunca más mostrados | `secret` |
| Ayudantes de evaluación | Procesos de calificación, generación y mejora definidos en código y configurados en el dataset | `scoring.judge`, `helper_settings` |
| Housekeeping | La revisión nocturna de lo que ya nadie usa: sugiere archivarlo, o eliminar lo que lleva mucho tiempo archivado; una persona decide cada sugerencia | `/housekeeping` |
| To review | El filtro de cada lista que muestra lo que sugiere housekeeping | `?show=review` |
| Keep | Un registro de que un recurso hace falta, para que housekeeping no lo sugiera mientras dure | `housekeeping_keep` |
| Remind me later | Oculta una sugerencia solo para usted, durante una semana o un mes | `snoozed_until` |
| Never | Oculta solo para usted cada sugerencia sobre un recurso, hasta que lo deshaga en su tarjeta Usage | `/housekeeping/resources/{type}/{id}/mute` |

## Cómo se prueba { #how-it-is-tested }

| En la consola | Qué es | En la API y el spec |
|---|---|---|
| Dataset | Casos de prueba versionados con los que se comparan las respuestas de un agent; en Improve, las **Test questions** | `dataset` |
| Case | Una pregunta y aquello con lo que se compara una buena respuesta; en Improve, una pregunta de prueba | `dataset_case` |
| Grading | Cómo se puntúan las respuestas de un dataset: comprobaciones, la respuesta de referencia y un juez | `scoring` |
| Criterion | Una cosa que el juez califica en cada respuesta, en una escala o como sí o no | `criteria[]` |
| Rule | Una comprobación que una respuesta pasa o no sin ningún modelo, como una frase, un patrón o una longitud; aparece en **Checks** | `checks[]` |
| Judge | Un agent que califica respuestas para evals; solo lo ejecuta la plataforma | `kind: judge` |
| Grading model | El modelo con el que califican los jueces nuevos, elegido una vez para la organización | `grading_model_profile_id` |
| Eval | Un agent que responde cada caso de un dataset, puntuado y comparado con una versión anterior | `eval_run` |
| Confirmed regression | Un caso que antes pasaba y vuelve a fallar en cada repetición; Improve dice **Newly broken** | `flip: regression`, `confirmed: true` |
| Confirmed fix | Un caso que antes fallaba y vuelve a pasar en cada repetición; Improve dice **Newly fixed** | `flip: fixed`, `confirmed: true` |
| Unconfirmed | Un caso que cambió una vez, pero no de la misma manera en la repetición, así que no cuenta como ninguna de las dos cosas; Improve lo muestra en **Not confirmed yet** | `confirmed: false` |
| Noise | Respuestas calificadas de otra manera al preguntar de nuevo sin que nada haya cambiado; un resultado que eso podría explicar queda dentro del ruido, y **Ask each question twice** lo mide | `measurement_noise`, `purpose: stability` |
| Review | Puntuaciones que esperan a que una persona las confirme o las cambie | `review_state` |
| Case generator | El agent de sistema que redacta casos a partir de un agent, su conocimiento, chats reales y red teaming | `kind: generator` |
| Key extractor | El agent de sistema que enumera los datos de la respuesta de referencia de un caso para su comprobación de claves | `kind: extractor` |
| Source coverage | El agent de sistema que dice qué claves de un dataset no contiene ninguna fuente de un agent | `kind: coverage` |
| Proposed case | Un caso redactado que espera en **Generated** hasta que una persona lo acepta o lo descarta | `case_proposal` |
| Red teaming | Casos que comprueban que un agent rechaza lo que debe rechazar | etiqueta `red-team` |

## Cómo se mejora { #how-it-is-improved }

| En la consola | Qué es | En la API y el spec |
|---|---|---|
| Improve | Una sesión que lee qué salió mal con un agent, escribe cambios y los prueba, y espera a una persona entre un paso y otro; nunca publica por sí sola | `improvement` |
| Understand | El primer paso: separa las respuestas con valoraciones en lo que el agent puede corregir y lo que falta en la knowledge base | `stage: analyzing`, `stage: classifying` |
| Changes | El paso en el que el ayudante escribe los cambios de un intento y tú eliges cuáles probar | `stage: proposing`, `stage: filtering` |
| Check | El paso en el que la versión de hoy y la cambiada responden las mismas preguntas y ambas se califican; **Open the full check** abre su eval run | `stage: evaluating`, `stage: judging` |
| Result | Lo que dio la sesión: qué intento mejoró el agent, o que ninguno lo hizo, y qué se puede hacer después | `status: ready`, `status: stopped` |
| Accept | El último paso: **Publish version N** o **Keep as draft**; cualquiera de los dos termina la sesión | `POST /{run_id}/finish` |
| Attempt | Un intento dentro de una sesión: cambios escritos y luego comprobados con preguntas propias; como mucho tres por sesión | `improvement_iteration` |
| Helper that writes the changes | El agent que lee las valoraciones y escribe los cambios de cada intento; el asistente de autoría, salvo que se elija otro | `improver_agent_id` |
| Kept aside | Preguntas de prueba que un intento aparta para que el ayudante no las vea y solo ellas decidan su resultado | `improvement_partition: holdout` |
| Help write the changes | Preguntas de prueba que el ayudante lee mientras escribe los cambios de un intento; nunca deciden su resultado | `improvement_partition: train` |
| Try again | Empieza otro intento desde el resultado, con una **Note for the helper** opcional; escribe cambios nuevos y se detiene en **Changes** | `/{run_id}/continue` con `note` |
| Spending limit | Lo que una sesión puede gastar en total, con el análisis y cada intento incluidos; cada paso se presupuesta antes de empezar | `budget_usd` |
| Automatic check | **Check these questions automatically on every change**: al aceptar, una suite que hace las preguntas de la sesión antes de cada publicación y no admite ninguna regresión confirmada | `automatic_check` |
| Improve a skill | Una sesión que mejora una línea de un skill, main o un fork, y comprueba el cambio en cada agent de esa línea | `/skills/{id}/improvements` |
| Comprobación del skill | Un cambio de skill ejecutado en cada agent de su línea; mejor cuando ningún agent tiene una regresión confirmada y al menos uno mejora | `skill_check` |
| Desconocido | Un agent en el que una comprobación del skill no pudo ejecutarse, nombrado con el motivo; la persona lo reconoce antes de aplicar | `state: unknown` |

## Capabilities { #capabilities }

El nombre que muestra el Builder y el id que vincula el spec de un agent. Cada una
se describe en [Capabilities](capabilities.md).

| En la consola | En el spec |
|---|---|
| Apps | `artifacts` |
| Ask the user | `ask_user` |
| Borradores | `drafts` |
| Web browser | `browser_use` |
| Word | `word` |
| IMAP mail | `imap_mail` |
| Odoo Contacts | `odoo_contacts` |
| Odoo CRM | `odoo_crm` |
| Odoo Sales | `odoo_sales` |
| Odoo Invoicing | `odoo_accounting` |
| Odoo Inventory | `odoo_inventory` |
| Odoo Projects | `odoo_projects` |
| Slack | `slack` |
| Teams | `teams` |
| Excel | `excel` |
| OneDrive / SharePoint | `microsoft_files` |
| Outlook Calendar | `outlook_calendar` |
| Outlook mail | `outlook_mail` |
| Google Slides | `google_slides` |
| Google Sheets | `google_sheets` |
| Google Docs | `google_docs` |
| Google Drive | `google_drive` |
| Google Calendar | `google_calendar` |
| Gmail | `gmail` |
| Chat channel lookup | `channel_tools` |
| Aplicaciones de chat conectadas | `channel_actions` |
| Llamadas telefónicas | `phone_calls` |
| Charts | `charts` |
| Date and time | `clock` |
| Calculations | `code_execution` |
| Coding agent | `coding_agent` |
| Agente ACP externo | `external_acp` |
| Long conversations | `compaction` |
| History shelf | `history_shelf` |
| Computer use | `computer_use` |
| Context | `context` |
| Past conversations | `conversation_search` |
| Follow-ups | `follow_ups` |
| Guardrails | `guardrails` |
| Image generation | `image_generation` |
| Knowledge search | `knowledge` |
| Media offload | `media` |
| Memory | `memory_files` |
| Mirage (terminal virtual) | `mirage` |
| Planning | `planning` |
| Work while tools run | `background_tools` |
| Temas en segundo plano | `background_tasks` |
| Watch a command | `monitor` |
| Sandbox | `sandbox` |
| Skills | `skills` |
| Subagents | `subagents` |
| Instruction reminders | `system_reminders` |
| Text to speech | `text_to_speech` |
| Thinking | `thinking` |
| Tool output limits | `tool_output_limits` |
| Run limits | `run_limits` |
| Verificación obligatoria | `require_verification` |
| Comprobación de finalización | `completion_check` |
| Tool search | `tool_search` |
| Video generation | `video_generation` |
| Visuals | `visuals` |
| Read web pages | `web_fetch` |
| Web search | `web_research` |
| Tables | AgenticOS MCP: `list_virtual_tables`, `query_virtual_table` |
| Workflows | `workflows` |
