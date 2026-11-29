---
source_sha: "95b2415c6fcd"
title: "Elige una primera tarea"
description: "30 tutoriales: documentos, soporte, investigación, automatización, productividad y contenido, cada uno con una comprobación que puedes ejecutar."
---

# Elige una primera tarea { #choose-a-first-task }

Empieza por un trabajo cuyo resultado pueda juzgar alguien del equipo. Cada uno de los 30 tutoriales de abajo te da una entrada sintética, la configuración, el prompt exacto, comprobaciones de referencia, los fallos habituales y qué registrar. Son puntos de partida con runs de referencia, no casos de clientes ni afirmaciones sobre tasas de éxito.

La última columna indica cuándo ejecutaron los mantenedores un tutorial por última vez sobre el producto. Un run registrado cubre exactamente lo que describe el bloque de ejemplo de la página: una configuración, una fecha y un modelo. No es una prueba de que tu configuración supere las mismas comprobaciones. Un tutorial que necesita una cuenta de terceros que los mantenedores no conectaron dice *Aún sin registrar*.

## Tres tareas para probar { #three-things-to-try }

<div class="grid cards" markdown>

-   **Delegar una tarea pequeña de código**

    [![Chat preparado con dos delegaciones de código](assets/readme/highlight-recipe-coding.webp)](assets/readme/highlight-recipe-coding.webp)

    Abre la app de escritorio, elige un agente de código y dale acceso a un repositorio de demostración. Pide un cambio y comprueba el diff y el resultado de la prueba.

    [Configurar un agente de código de escritorio](desktop.md#coding-agents-on-this-computer)

-   **Rastrear una decisión hasta su fuente**

    [![Wiki ficticia del equipo con una fuente ampliada](assets/readme/highlight-recipe-wiki.webp)](assets/readme/highlight-recipe-wiki.webp)

    Empieza con una nota de lanzamiento y una decisión que cambie el plan. Pide al agente que mantenga una wiki enlazada. Otra persona debe encontrar la respuesta actual y abrir la fuente.

    [Crear la wiki desde un proyecto de ejemplo](howto/llm-wiki.md)

-   **Explorar un retraso de suministro en una app**

    [![Mapa ficticio de suministros con rutas e incidencias](assets/readme/highlight-recipe-map.webp)](assets/readme/highlight-recipe-map.webp)

    Abre la [demo de Northline](assets/screens/demos/northline-operations.html) y simula un retraso. El mapa y la lista de incidencias comparten el mismo escenario ficticio. La app permite al equipo explorar el resultado.

    [Leer la guía de apps](artifacts.md)

</div>

Las imágenes muestran ejemplos preparados en AgenticOS. Las capturas ilustran la interfaz. Las guías enlazadas explican cómo reproducir las tareas.

## Documentos y knowledge { #documents-and-knowledge }

| Tutorial | Qué hace | Última ejecución de los mantenedores |
| --- | --- | --- |
| [Crea tu primer agent con documentos](howto/first-document-agent.md) | Un documento, un agent, respuestas que puedes comprobar frente a él | v0.0.504, 25 de septiembre de 2026 |
| [Responde preguntas en una biblioteca de documentos con citas](howto/knowledge-base-assistant.md) | Busca en una biblioteca de documentos y cita la fuente | v0.0.504, 25 de septiembre de 2026 |
| [Construye un wiki de LLM que el agent mantiene](howto/llm-wiki.md) | Un agent que recopila fuentes en un wiki markdown interconectado | v0.0.504, 25 de septiembre de 2026 |
| [Revisa un contrato con tu lista de comprobación](howto/contract-review.md) | Un skill de lista de comprobación aplicado a un acuerdo adjunto | v0.0.504, 25 de septiembre de 2026 |
| [Extrae datos de facturas a una hoja de cálculo](howto/document-extraction.md) | PDFs de facturas leídos en una sandbox y escritos en un CSV | v0.0.504, 25 de septiembre de 2026 |
| [Resume una transcripción de reunión en decisiones y elementos de acción](howto/meeting-summary.md) | Una transcripción convertida en decisiones, responsables y preguntas abiertas | v0.0.504, 25 de septiembre de 2026 |

## Soporte y atención al cliente { #customer-support-and-service }

| Tutorial | Qué hace | Última ejecución de los mantenedores |
| --- | --- | --- |
| [Pon un asistente de soporte en tu sitio web](howto/support-widget.md) | Un asistente respaldado por knowledge, incrustado en un sitio público | v0.0.504, 25 de septiembre de 2026 |
| [Responde una pregunta sobre el manual en Slack](howto/slack-handbook-assistant.md) | El agent con documentos respondiendo en un hilo de Slack | Aún sin registrar |
| [Clasifica las solicitudes de soporte entrantes desde tu propia app](howto/support-ticket-triage.md) | Tickets de tu app clasificados mediante un webhook firmado | v0.0.504, 25 de septiembre de 2026 |
| [Clasifica tu bandeja de entrada y redacta respuestas](howto/email-triage.md) | Correo nuevo leído por un trigger de Gmail y convertido en borradores de respuesta | Aún sin registrar |
| [Responde al correo con un borrador aprobado](howto/answer-mail-with-approved-draft.md) | Un workflow que redacta una respuesta, pide a una persona que la apruebe y la escribe en el hilo | Aún sin registrar |
| [Responde preguntas de nuevas incorporaciones con archivos de contexto y skills](howto/onboarding-helpdesk.md) | Contexto permanente y skills de procedimiento para nuevas incorporaciones | v0.0.504, 25 de septiembre de 2026 |

## Investigación y análisis { #research-and-analysis }

| Tutorial | Qué hace | Última ejecución de los mantenedores |
| --- | --- | --- |
| [Investiga una pregunta con subagents y publica un informe](howto/deep-research-subagents.md) | Subpreguntas delegadas en paralelo, informe con fuentes publicado | v0.0.504, 25 de septiembre de 2026 |
| [Infórmate sobre una empresa antes de una llamada](howto/account-research.md) | Un brief de una página sobre una organización, fechado y con fuentes | v0.0.504, 25 de septiembre de 2026 |
| [Vigila páginas web en busca de cambios según una programación](howto/competitor-monitoring.md) | Páginas obtenidas según una programación y comparadas con el último run | v0.0.504, 25 de septiembre de 2026 |
| [Responde preguntas desde tu base de datos](howto/database-questions.md) | Preguntas respondidas mediante una conexión PostgreSQL de solo lectura | Aún sin registrar |
| [Convierte un CSV en un gráfico que puedas comprobar](howto/csv-chart.md) | Totales, un gráfico y el script, cuadrados con las filas | v0.0.504, 25 de septiembre de 2026 |
| [Construye un informe de Excel y una presentación a partir de datos](howto/excel-report.md) | Un libro de Excel y una presentación de diapositivas construidos a partir de datos | v0.0.504, 25 de septiembre de 2026 |

## Automatización y equipos de agents { #automation-and-teams-of-agents }

| Tutorial | Qué hace | Última ejecución de los mantenedores |
| --- | --- | --- |
| [Programa un informe semanal](howto/scheduled-report.md) | Un informe autocontenido republicado como aplicación cada semana | v0.0.504, 25 de septiembre de 2026 |
| [Clasifica automáticamente los issues nuevos de GitHub](howto/github-issue-triage.md) | Issues nuevos clasificados en el momento en que GitHub los entrega | v0.0.504, 25 de septiembre de 2026 |
| [Convierte los elementos de acción de una reunión en tareas con aprobación](howto/meeting-to-tasks.md) | Elementos de acción propuestos como tareas del tracker, cada una aprobada primero | Aún sin registrar |
| [Enruta solicitudes a un equipo de agents especialistas](howto/specialist-team.md) | Un front desk que delega en agents especialistas | v0.0.504, 25 de septiembre de 2026 |
| [Llama a un agent desde tu propia aplicación](howto/agent-api.md) | Cualquier agent publicado, llamado por HTTP desde tu código | v0.0.504, 25 de septiembre de 2026 |

## Productividad personal { #personal-productivity }

| Tutorial | Qué hace | Última ejecución de los mantenedores |
| --- | --- | --- |
| [Construye un asistente personal que te recuerda](howto/personal-assistant.md) | Preferencias recordadas entre conversaciones, y olvidadas a petición | v0.0.504, 25 de septiembre de 2026 |
| [Busca y actualiza Notion desde un agent](howto/notion-agent.md) | Un workspace de Notion buscado y actualizado mediante MCP | Aún sin registrar |

## Contenido y comunicación { #content-and-communication }

| Tutorial | Qué hace | Última ejecución de los mantenedores |
| --- | --- | --- |
| [Convierte un artículo en publicaciones sociales con la voz de tu marca](howto/content-repurposing.md) | Un artículo convertido en publicaciones de canal con la voz de una marca | v0.0.504, 25 de septiembre de 2026 |
| [Escribe descripciones de producto a partir de un archivo de catálogo](howto/product-descriptions.md) | Un archivo de catálogo convertido en fichas de producto sin hechos inventados | v0.0.504, 25 de septiembre de 2026 |
| [Traduce documentos con tu propia terminología](howto/translation-glossary.md) | Traducción que sigue un skill de terminología | v0.0.504, 25 de septiembre de 2026 |

## Ingeniería y seguridad { #engineering-and-safety }

| Tutorial | Qué hace | Última ejecución de los mantenedores |
| --- | --- | --- |
| [Revisa un cambio en un repositorio](howto/code-review.md) | Un diff revisado en una sandbox con el skill de code review incluido | v0.0.504, 25 de septiembre de 2026 |
| [Mantén los datos personales fuera de los prompts y respuestas del agent](howto/pii-guardrails.md) | Datos personales redactados antes de que el modelo los lea | v0.0.504, 25 de septiembre de 2026 |

## Antes de empezar { #before-you-start }

¿Eres nuevo en el producto? Empieza por [crea tu primer agent con documentos](howto/first-document-agent.md): todos los demás tutoriales dan por hecho una instalación en marcha y un perfil de modelo.

Las [pantallas y grabaciones](screens.md) existentes muestran interfaces del producto. Tampoco son una prueba de estas comprobaciones. Conserva juntos tu propia entrada, la salida real, el run y los errores.

Elige un punto de acceso entre los [canales](channels.md) y después asigna la responsabilidad de la [operación](rollout.md). Si todavía estás eligiendo plataforma, usa las [comparaciones](about/comparison.md).
