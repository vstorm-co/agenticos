---
source_sha: "a9fd1720f330"
title: "Asistente de autoría"
description: "El asistente de autoría lee lo que la gente valoró negativamente y cómo acabaron los runs, y sugiere cambios a las instrucciones, las herramientas, la configuración, los skills y los archivos de contexto de un agent. Una persona decide cada uno."
---

# Asistente de autoría { #authoring-assistant }

El **asistente de autoría** mejora agents a partir de evidencia. Lee lo que la
gente valoró negativamente y cómo acabaron los runs, y sugiere cambios a las
instrucciones de un agent, a los nombres y descripciones de sus herramientas, a su
[configuración](#configuration) y a los skills y archivos de contexto que usa.
Nunca cambia nada por su cuenta: cada sugerencia espera a una
persona, una aceptada pasa al [draft](concepts.md), y nada llega a nadie hasta
que se publica el draft.

Hace tres cosas:

- **Mejorar** un agent: sugerir cambios a partir de sus runs valorados
  negativamente y fallidos. En la consola, cada **Improve** abre el [asistente Improve](#the-improve-wizard);
  una solicitud puntual sigue disponible por la API.
- **Verificar** tus propios cambios: comparar el draft con la versión en la que
  se basa - la última publicada - con la misma evidencia y decir qué mejoran los
  cambios, qué arriesgan y qué quitaron.
- **Mejorar un archivo de contexto**: sugerir un cuerpo nuevo a partir de los
  runs que lo leyeron. Un skill se mejora paso a paso en su propia página - ver
  [Mejorar un skill](skills.md#improving-a-skill).

En Agent Builder, **Build** contiene la configuración y **Test** abre el panel interactivo del borrador. Abre **Evals** para comparar un borrador con una versión publicada en un dataset o iniciar **Improve**. La estimación aparece antes de la ejecución. El antiguo endpoint de verificación basada en evidencias sigue disponible por compatibilidad de API.

**Improve** abre una sesión de mejora. El modelo y las posibles orientaciones del dataset pertenecen a **Settings** del dataset elegido; las orientaciones se añaden bajo las reglas de la plataforma para el ayudante y nunca las sustituyen; los ayudantes tienen valores definidos en código y no tienen página editable en el catálogo. El diálogo para mejorar un archivo de contexto elige un modelo directamente. Se conservan controles de budget y registros en Activity.

## Qué lee { #what-it-reads }

El asistente puede usar varias [salas](console.md#rooms) en una misma solicitud. Para leer un informe guardado o decidir sobre una sugerencia, debes seguir siendo miembro de todas las salas que usó, incluso las que no cita. Esto también se aplica a las habilidades y los archivos de contexto. Al salir de una sala, pierdes el acceso a esos resultados.

Si una búsqueda usa ejemplos de entrenamiento de una sala, la misma regla se aplica a las variantes que genera, sus explicaciones y los cambios que selecciones. Las personas ajenas a la sala pueden seguir viendo las puntuaciones y el progreso.

Al probar un cambio sugerido, sus instrucciones siguen siendo privadas aunque las preguntas sean públicas. Para abrir la evaluación, debes ser miembro de todas las salas de las que procede el cambio. Para ver la respuesta y su valoración, también necesitas acceso a las salas de las que procede la pregunta.

Lo que lee el asistente se reúne para él, de los runs del
agent de los últimos 30 días:

- respuestas valoradas negativamente, primero las que tienen comentario;
- runs que fallaron, alcanzaron un budget o fueron bloqueados por un guardrail;
- respuestas valoradas positivamente, como contraste.

Un [resultado posterior](#outcomes) cuenta como una valoración: uno `bad` con las
respuestas valoradas negativamente, con su etiqueta y nota leídas como su
comentario, uno `good` como contraste. Un run sin valorar que salió bien no dice
nada y no se lee. Tampoco una prueba
del panel de pruebas del Builder, el run de un delegado ni el
[trabajo de la plataforma](governance.md#what-the-dashboards-aggregates-show).

El asistente integrado no tiene herramientas. Un agent auxiliar elegido en su
lugar puede vincular `thinking`, `knowledge`, `context` o `skills` y nada que llegue más
lejos, y uno que busca recibe las bases de conocimiento del agent que mejora. Al mejorar
un agent, sus instrucciones son las de mejora de los ajustes del dataset, o las
integradas - nunca las de su propia versión publicada. Una sesión de Improve de
un skill lo ejecuta tal como está publicado, con sus propias instrucciones.

**Aprende solo de casos de entrenamiento.** Además de chats valorados, el asistente lee respuestas de entrenamiento fallidas, regresiones confirmadas, razones del juez y notas de Review de [datasets](datasets.md) accesibles. Recibe tasas de acierto de entrenamiento por etiqueta y criterio del juez, y cantidades de fallos corregidos y nuevos. Las preguntas de control, respuestas y puntuaciones nunca entran en su prompt. Los runs del juez y del propio asistente siguen excluidos.

Cuando hay más que leer de lo que cabe en una petición, los runs se leen primero
en grupos y las sugerencias se escriben a partir de lo que mostró cada grupo.

Si se elimina la cuenta de una persona cuyos datos sirven como evidencia mientras trabaja el modelo, se descarta todo el resultado generado, incluidos los resúmenes, los contenidos propuestos y las entradas y salidas del modelo registradas por el ayudante. La solicitud termina con una explicación y puede iniciarse de nuevo con evidencias actuales. Los costes ya incurridos siguen registrados.

### Resultados informados después { #outcomes }

Si una respuesta funcionó a menudo solo se sabe después del run: el cliente
respondió, el trato se cerró, el correo rebotó. Infórmalo con
`POST /runs/{run_id}/outcomes` - una `label` como `deal_won`, un `verdict` entre
`good`, `bad` o `neutral` y, opcionalmente, `value`, `note` y cuándo ocurrió - o
deja que un agent lo informe con la herramienta de la plataforma
`report_run_outcome`. Ambos necesitan `runs:view` y `agents:run`, así que una
clave de solo lectura no puede escribir evidencia, y un run que sigue en marcha se
rechaza. Informar de nuevo la misma etiqueta la reemplaza, así que un sistema que
reintenta no cuenta dos veces; un run admite como máximo 20 etiquetas.

Un resultado `bad` se lee entonces aquí, y un caso guardado de esa respuesta con
**Añadir al dataset** lo toma como nota cuando nadie comentó la respuesta; las
evals de ese dataset se miden contra él. El detalle del run en Activity lista sus
resultados. Una nota son las palabras de quien informa: su exportación de datos
la incluye, y borrar a esa persona la elimina allí donde se copió.

### Cada cita se comprueba { #every-quote-is-checked }

Cada sugerencia lleva una justificación y la evidencia que la respalda: los runs
en los que se apoya y citas de ellos. Antes de que nadie vea una sugerencia, cada
cita se compara palabra por palabra con el run que nombra. Una cita que no está
ahí, un run que no está entre los que leyó el asistente y todo lo que pase de
doce elementos o seiscientos caracteres se descarta, y la sugerencia dice
cuántos fueron. Leer solicitudes del asistente, hallazgos y texto propuesto
requiere `runs:view`: los resúmenes y cambios generados pueden contener texto
de las conversaciones incluso sin citas explícitas.

La comprobación demuestra que una cita está en su run, no que tenga que ver con
lo que respalda: una cita real sobre otra cosa la supera. Por eso un hallazgo de
Verificar nombra la línea de la edición a la que se refiere, y esa línea tiene
que formar parte de la edición. La barra muestra esa línea encima de las citas
del hallazgo, para que el lector juzgue si la respaldan. Un hallazgo de que la
edición está respaldada sin ninguna cita que se pueda comprobar no se muestra.

Cuando termina una solicitud al asistente - Verificar, o Mejorar por la API - con la pestaña Evals abierta, un diálogo muestra la cantidad de respuestas revisadas, cambios propuestos y guardados, y propuestas rechazadas con sus motivos. **Ver resultado** permite abrirlo de nuevo. Un resultado vacío explica que no se pudo aplicar nada, sin efecto esperado. El texto del efecto que contiene identificadores de runs se sustituye por una descripción con la cantidad de respuestas fuente enlazadas.

Cada texto cambiado - instrucciones, la descripción de una herramienta, un archivo de contexto - aparece como diff: líneas eliminadas y añadidas con las palabras cambiadas marcadas, unas pocas líneas sin cambios alrededor de cada cambio y el resto plegado, unificado o lado a lado en una pantalla ancha. Cada cambio conserva su justificación y la evidencia enlazada; cada elemento de evidencia se nombra por lo que es - una pregunta de prueba del dataset (**Test question 2**) o un chat real (**Conversation 1**) - con la pregunta que se hizo, y se indica al asistente que lo cite exactamente con esa etiqueta. Los identificadores de runs en una justificación aparecen con la misma etiqueta.

Tras completar una comprobación, las personas con `runs:view` pueden comparar respuestas de ambos lados en el diálogo y abrir la comprobación completa. Antes, el diálogo propone ejecutarla. Un agente sin sugerencias no muestra la tarjeta de sugerencias.

## Sugerencias { #suggestions }

Las sugerencias de una sesión de mejora, de Verificar o de la API esperan en la
sección **Sugerencias** de la pestaña **Evals** del agent. Cada sugerencia muestra el fragmento que cambia en su contexto, el porqué
y la evidencia, y cada una se decide por separado:

| Acción | Qué ocurre |
|---|---|
| **Aceptar** | El cambio se escribe en el draft. No se publica nada. |
| **Editar** | Se acepta tu propia redacción en lugar de la sugerencia. Para las instrucciones se abre el texto completo: la versión actual junto a la propuesta, que editas, con el diff redibujado mientras escribes. Solo se guarda el pasaje sugerido; el texto de fuera se cambia en el editor de instrucciones. |
| **Descartar** | Queda registrado; ninguna petición posterior, verificación ni sesión de Improve lo vuelve a sugerir hasta la próxima publicación del agent. |
| **Deshacer** | Revierte la decisión mientras aún encaja en el draft. |

Una sugerencia cuyo texto contiene caracteres que una persona no puede ver - un
carácter de control distinto de un salto de línea o un tabulador, un control de
dirección del texto, un carácter de etiqueta Unicode - no se registra, y una
guardada antes la rechazan una comprobación y **Aceptar**; lo mismo una propuesta
así para un skill o un archivo de contexto, una variante de búsqueda, un skill
creado desde una idea y la redacción propia de una persona.

Los caracteres de ancho cero se dejan pasar, y cada diff los escribe con su código
y lo indica. Un fin de línea de Windows o un retorno de carro suelto se guarda
como salto de línea.

Una sugerencia reescrita en el paso **Changes** de una sesión Improve muestra
esa redacción, marcada **Reworded at the Changes step**: es la que escribe
**Aceptar**, y **Editar** empieza desde ella.

Una sugerencia se ancla en dónde estaba su fragmento y en lo que lo rodeaba, no
solo en el texto, así que una línea que aparece dos veces se cambia donde se
pretendía. Si el draft ha cambiado - el fragmento se eliminó o la descripción de
una herramienta se cambió a mano -, la sugerencia dice que **ya no encaja en el
draft** y solo se puede descartar. Deshacer se niega igual cuando el texto
aceptado se editó después a mano: tiraría esa edición.

Un fragmento movido a mano, o junto a un cambio aceptado antes que él, se sigue
encontrando mientras aparezca una sola vez y sea una línea entera, tenga al menos
40 caracteres o conserve un lado de lo que lo rodeaba. Una frase más corta, como un
importe, no se sigue a otra oración: su sugerencia ya no encaja en el draft.

La barra tiene dos pestañas, cada una con su número. **To review** muestra entera
cada sugerencia que sigue pendiente. **Decided** pliega cada una aceptada, editada
o descartada en una línea que dice qué clase de cambio es - instrucciones, la
descripción de una herramienta, un ajuste, un skill nuevo -, cómo se decidió y para
qué servía; al abrir la línea se ven el cambio y Deshacer. Las dos pestañas agrupan
los cambios por clase. La barra se abre en To review, o en Decided cuando ya no
queda nada por revisar.

Un Mejorar más reciente sustituye a las sugerencias pendientes; Verificar añade
las suyas en su lugar. Publicar el draft las cierra: sus decisiones son
definitivas y la barra deja de mostrarlas, junto con el resto de lo que el
asistente informó antes de la publicación, porque todo ello trataba de un draft que
ahora es una versión. Se conservan guardadas con sus decisiones. Una solicitud que
sigue en curso cuando se publica la versión muestra lo que encuentra al terminar.

Un cambio que propone el asistente y que no se puede guardar no desaparece en
silencio. La barra lo enumera bajo **ideas que el asistente no añadió**,
con el motivo: el pasaje que cambia no está en las instrucciones o aparece más de
una vez, el agent no tiene esa herramienta, ese ajuste no es algo que pueda
cambiar. El worker registra los mismos motivos. Un pasaje copiado con las
comillas enderezadas, sin backticks o con las líneas unidas sigue encontrando el
texto del draft.

### Comprobar con evals { #check-with-evals }

**Comprobar con evals** ejecuta un [dataset](datasets.md) contra la base del
draft - la última versión publicada - con todas las sugerencias pendientes
aplicadas, junto a esa versión en el mismo
[eval run](evals.md#a-baseline-in-the-same-run). Una guardiana puede retener
producción en una versión anterior; la comprobación nunca mide contra ella, así
que lo que cambió la última versión está en ambos lados y nunca se atribuye a una
sugerencia. Cuando el draft se ha alejado de su base - con cambios tuyos o con
sugerencias aceptadas antes -, el baseline es el propio draft, ejecutado de nuevo
en lugar de tomado de un run anterior, para que las sugerencias sean la única
diferencia; la estimación también pone precio a ese lado. Los lados se nombran
por lo que son, en el diálogo y en el run: "v2 + 1 suggestion" frente a "v2", o
"Draft + 2 suggestions" frente a "Draft". Comprobar no acepta nada y el draft no
cambia. Mientras una sugerencia pendiente ya no
encaje en el draft, o choque con otra, la comprobación se rechaza hasta que se
acepte o se descarte: el run mide exactamente lo que espera.

En lugar de un dataset, la comprobación puede ejecutar una de las
[suites](evals.md#suites) del agente: su dataset, en su entorno. El run compara
los dos lados como cualquier comprobación y, cuando termina, también dice qué
habría dicho la suite: aprobado, suspendido o sin conclusión, y por qué, según el
umbral que la suite tenía al empezar la comprobación. Se ve en el run y junto a
la comprobación en la franja, con la misma redacción que los resultados de la
propia suite.

La franja resume cada comprobación terminada en una frase que enlaza su run -
"audit-smoke would fail: breaks “Do you ship to Canada?”", o lo que rompió y
arregló en el dataset.

La comprobación no es uno de los runs de la suite: no está en ningún historial
de suite, no avisa a nadie, y Aceptar se guía por el veredicto del propio run.
Un cambio de skill o de contexto comprobado en una suite del agente en el que
funciona recibe lo mismo.

Cada caso tiene una asignación fija a entrenamiento o control, conservada entre versiones del dataset. Los ajustes del dataset eligen la proporción de control solo para casos futuros (50% por defecto); todas las preguntas de prueba propias de un skill son de control, y su proporción no puede bajarse. Las comprobaciones de sugerencias miden solo casos de control; una sesión de mejora reparte de nuevo las preguntas para cada uno de sus intentos, con la proporción que tenía el dataset cuando empezó la sesión, y mide cada intento en su propia parte de control. Ambas requieren al menos cinco preguntas de control evaluables.

Se excluyen copias de preguntas de entrenamiento o evidencia mediante el texto normalizado y la identidad del run de origen, incluso si se introducen a mano o se generan. Bajo el mínimo, la sesión se detiene con `no_data` o rechaza el paso que probaría demasiado pocas, e indica cuántas preguntas añadir. El run identifica ambas partes y las copias excluidas. Las suites normales y las puertas de promoción siguen contando todos los casos.

Una sesión de mejora fija la versión del dataset, la proporción de control y las identidades de los chats fuente. Un intento posterior aprende de los resultados de entrenamiento de su propio reparto, así que una pregunta que un intento apartó puede ayudar a escribir el siguiente; ni nuevos chats, ni nuevos casos, ni un cambio de la proporción de control cambian lo que mide la sesión. Los intentos medidos con preguntas distintas se comparan por lo que cambió cada uno frente a su propia base, no por su tasa de aprobados.

Un intento posterior aprende de las respuestas que dio el propio agente - las de su borrador, de la base de la última comprobación -, nunca de una versión solo propuesta, que el borrador no contiene: la de un intento anterior, la que mide una comprobación de conocimiento o una que sirve un cambio de skill o de archivo de contexto.

De cada intento anterior lee el veredicto y solo cuántas preguntas apartadas arregló y rompió, nunca lo que cambió el intento: cada intento aparta sus propias preguntas, sorteadas de nuevo, así que un cambio anterior pudo escribirse a partir de preguntas con las que se mide este intento.

Los criterios que movió un intento anterior se cuentan solo en las preguntas de entrenamiento de este intento; cuando su comprobación no calificó ninguna, el asistente lo sabe en vez de ver ceros. Se leen como máximo seis intentos medidos recientes.

Una comprobación cuenta como la prueba del draft en cuanto el draft es
exactamente lo que comprobó - cada sugerencia comprobada aceptada y nada más
cambiado -, así que el diálogo de publicación informa de su veredicto; tras otro
cambio, dice que esa prueba está desactualizada. Una comprobación medida contra
el propio draft nunca cuenta: no dice nada del draft frente a la versión
publicada que sustituiría. Una comprobación no envía nada
por sí sola a la [cola de revisión](datasets.md#review) de un dataset, ya que no
se aceptó nada; la página de su run lo dice junto a **Send failed to review**.

Cada sugerencia indica el efecto que espera. La barra lo muestra junto a los eval
runs que comprobaron las sugerencias, para que puedas comparar la predicción con
lo que encontraron los runs.

## Configuración { #configuration }

Las sesiones Improve finalizadas muestran juntos el resultado, los cambios guardados y las respuestas modificadas. La primera respuesta está abierta para compararla; las regresiones aparecen primero. Una referencia reutilizada lee su respuesta del run original. Los resultados de skills muestran el efecto por agente junto a los cambios; aplicar no significa mejorar para todos. Las pestañas sobre el resultado ofrecen **Resultado**, **Cambios**, **Preguntas de prueba** e **Intentos**. **Análisis** y **Decisión** siguen en **Detalles de la sesión**; los enlaces existentes siguen funcionando. Solo se ofrecen acciones de decisión cuando hay una decisión disponible.

**Intentos** abre la primera tarjeta y **Preguntas de prueba** abre **Revisar las preguntas** de forma predeterminada. Los **Cambios** históricos usan todo el ancho y omiten una sección de conocimiento vacía.

Además del texto, el asistente puede sugerir un cambio en algunas partes de la
configuración de un agent. Cada uno es una sugerencia como cualquier otra, que se
decide por separado en la barra y se muestra por su nombre: el modelo, la base de
conocimiento, el archivo de contexto, la capability o el servidor MCP al que se
refiere, nunca un identificador.

| Parte | Qué puede hacer una sugerencia |
|---|---|
| Descripción | Fijarla |
| Modelo | Cambiar el perfil de modelo |
| Ajustes del modelo | Fijar la temperatura, top-p, el máximo de tokens, el timeout o las llamadas paralelas a herramientas |
| Límite de pasos | Fijar `max_steps` |
| Capabilities | Añadir o quitar una, o cambiar sus ajustes - solo donde los ajustes tratan únicamente de calidad, como cuánto conocimiento recuperar o cuándo compactar; los ajustes que llegan a una URL, un dominio, una conexión, un proveedor o datos personales nunca cambian, y Subagents nunca se añade ni se reconfigura. Una capability cuyas herramientas llegan más allá del despliegue - a la web, a un navegador o un escritorio, a un canal de mensajería o un teléfono, a un servicio montado, a una cuenta nativa como Gmail o Teams, a un sandbox, a un workflow o a otro agent - nunca se añade. Una salvaguarda - Guardrails - solo se puede añadir: nunca quitar ni reconfigurar, se nombre como se nombre en la sugerencia |
| Aprobación | Hacer que una capability o una de sus herramientas pregunte antes |
| Especialistas | Reescribir la descripción de un [especialista](reference/capabilities.md#delegation) integrado |
| Bases de conocimiento | Vincular o desvincular una |
| Archivos de contexto | Vincular o desvincular uno |
| Herramientas MCP | Cambiar qué herramientas de un servidor vinculado puede llamar el agent |

Nada más es una sugerencia: las suites de evals y sus umbrales, los datasets, los
budgets, la observabilidad y un delegado fijado nunca los cambia el asistente.
**Editar** funciona sobre un único valor o un texto - un ajuste, el límite de
pasos, una descripción; todo lo demás se acepta o se descarta tal como se
sugirió.

### Ampliar el acceso { #widening-access }

El asistente puede sugerir dar al agent más a lo que llegar: una capability, una
base de conocimiento, un archivo de contexto, más herramientas MCP. Una
sugerencia así se marca como **Añade acceso** y nombra cada cosa que añade.
Nunca amplía lo que se ejecuta sin una persona:

- Una capability que añade llega con cada una de sus herramientas que cambia
  algo configurada para pedir aprobación, sea cual sea el valor que les dio la
  propia sugerencia.
- Permitir más herramientas de un servidor MCP hace que una vinculación que no
  pedía nada pida aprobación para las herramientas que escriben. **Deshacer**
  devuelve las herramientas y las deja preguntando: volver a bajar la aprobación
  es decisión de una persona. En un servidor al que cada persona llega con su
  propia cuenta, una herramienta cuya descripción el asistente no puede ver
  cuenta como una que escribe.
- La aprobación solo se endurece: una sugerencia puede hacer que una capability
  o una herramienta pregunte antes, nunca que deje de preguntar.
- Una capability que añade solo fija sus ajustes y aprobaciones que hacen que sus
  herramientas pregunten antes: nunca otro nombre u otra descripción de una
  herramienta, que leería el modelo del agent, una clave ni una vinculación
  desactivada. Una sugerencia que lleve algo de eso no se registra, y una
  guardada antes se rechaza al pulsar **Aceptar**. La tarjeta muestra toda la
  vinculación que escribe, con cada carácter que no dibuja nada o reordena el
  texto a su alrededor escrito de forma visible, como `\u{202E}`.
- Una capability cuyas herramientas llegan más allá del despliegue nunca se
  añade: aparece bajo **ideas que el asistente no añadió**, para añadirla
  en el Builder, donde se fijan sus límites.
- Volver a añadir una capability que vincula la versión publicada y que el
  borrador ya no tiene se juzga como un cambio respecto a la vinculación
  publicada: una vinculación desactivada no se vuelve a activar, sus ajustes
  solo cambian donde tratan únicamente de calidad, los de
  una salvaguarda nunca, y ninguna de sus herramientas pide aprobación menos que
  antes.

Una sugerencia que vincula una base de conocimiento, un archivo de contexto, un
perfil de modelo o un servidor MCP, o que deja al agent llamar a más herramientas
MCP, solo la acepta quien podría hacer ese cambio a mano: aceptarla como
cualquier otra persona se rechaza, como lo rechazaría el Builder.

### Un cambio de modelo { #a-change-of-model }

Una sugerencia de cambiar el modelo dice cuánto costaría un run con cada modelo,
calculado a partir de los runs recientes del agent, sin contar el trabajo de la
plataforma. Si se calcula con menos de cinco, dice que es una estimación aproximada
y con cuántos runs.

Un cambio de modelo solo se acepta cuando ha dado resultado. **Aceptar** sigue
desactivado, y dice por qué, hasta que una
[comprobación con evals](#check-with-evals) de exactamente lo que deja aceptar -
el draft con todas las sugerencias aún en espera aplicadas - se haya ejecutado
con ese modelo sin encontrar ninguna regresión confirmada. Descartar otra
sugerencia o editar el draft deja desactualizada la última comprobación, y hace
falta una nueva.

Una comprobación que dejó un caso sin decidir - nada lo calificó, o el provider o un
evaluador fallaron en él - o que no llegó a un veredicto también lo retiene:
califica las respuestas o vuelve a ejecutar la comprobación. Igual una
comprobación en la que el agent se cayó: corrige lo que falló y vuelve a
ejecutarla.

## Skills { #skills }

Un skill se mejora en su propia página en Skills. **Improve** abre allí una
sesión para la línea en pantalla, en los mismos cinco pasos que para un agent, y
comprueba el cambio en cada agent de esa línea antes de aplicar nada - ver
[Mejorar un skill](skills.md#improving-a-skill).

Aplicar un cambio a un skill es inmediato: cada agent que sigue la línea del skill
lee el cuerpo nuevo en su siguiente run. Por eso un cambio a un skill solo pasa a
producción a través de una
[comprobación en cada agent de su línea](skills.md#checking-a-change-on-every-agent):
la versión publicada de cada uno responde con el skill tal como está y con el
cambio, y el cambio se aplica desde el resultado de esa comprobación. Un cambio
escrito para una versión anterior del skill se rechaza si alguien ha cambiado el
skill desde entonces.

## Archivos de contexto { #context-files }

Un [archivo de contexto](context.md) se mejora desde su editor en la página
Context, a partir de los runs de los agents que lo leen. Lo que sugiere el
asistente es un cuerpo nuevo, y espera encima de la lista en esa página, con su
justificación y su evidencia, y con los agents vinculados al archivo - en la medida
en que puedas verlos. Por cada archivo espera un cambio a la vez.

Aplicarlo tiene efecto inmediato, como con un skill: cada agent vinculado al
archivo lee el cuerpo nuevo en su siguiente run. Por eso la primera acción es
**Comprobar con evals**, en un agent que usa el archivo, con solo el cuerpo del
archivo distinto, y **Aplicar** dice antes de pulsarlo para qué agents y
entornos entra en vigor el cambio, qué suites de evals pone en cola y qué
guardianas lo comprueban solo en la siguiente promoción. Aplicar avisa a los
propietarios de esos agents. Un archivo editado después de proponerse el cambio
no admite que se aplique: compara los dos y edita el archivo a mano, o vuelve a
pedírselo al asistente.

El asistente nunca propone el cuerpo tal como está, y una petición nueva
reescribe el cambio que ya espera. Aplicar y Descartar nombran la versión del
cambio que leíste, y se rechazan si ha cambiado desde entonces, tanto para un
cambio a un skill como para un archivo.

## Describir un agent nuevo { #describing-a-new-agent }

La acción **Create with AgenticOS** del diálogo abre un chat nuevo con AgenticOS con una petición para crear un agent escrita en el cuadro de mensaje, sin enviar nada. Describe lo que necesitas en esa conversación; AgenticOS pregunta antes de crear un draft normal. **Make an agent of this** y **Make a skill of this** bajo un turno del chat, y las tarjetas de agent de las sugerencias y propuestas de configuración, abren el mismo chat con su petición escrita.

## Coste y budget { #cost-and-budget }

Mejorar y Verificar dicen qué leerían y cuánto costaría antes de gastar nada, y
empiezan con un segundo clic. El asistente tiene su propio budget mensual, cinco
dólares al crearse, que puede cambiar quien edita el agent. Una petición que
costaría más de lo que les queda al asistente o a la organización se rechaza
antes de escribir nada.

En el dashboard, la línea de gasto indica aparte lo que costó el asistente **en
mejoras**, separado de lo que costaron los evals.

La retención de actividad conserva el coste total de los runs pagados eliminados de una sesión, sin conservar preguntas ni respuestas. Eliminar actividad antigua no restablece el límite de gasto. Las comprobaciones nuevas y los reintentos se suman al importe conservado; la cancelación mantiene visibles los costes ya incurridos.

## Acceso { #access }

| Para | Necesitas |
|---|---|
| Iniciar Mejorar o Verificar en un agent | `runs:view`, permiso de edición del agent y poder usar el asistente |
| Mejorar un skill | `runs:view`, permiso de edición del skill y poder usar el asistente |
| Mejorar un archivo de contexto | `runs:view`, `context:edit` en el archivo y poder usar el asistente |
| Aceptar, descartar o deshacer una sugerencia | `runs:view` y permiso de edición del agent |
| Aceptar una sugerencia que vincula algo o da alcance a algo | También el acceso para vincularlo a mano |
| Aplicar o descartar un cambio a un skill | `skills:edit` en el skill y `runs:view` |
| Aplicar o descartar un cambio a un archivo de contexto | `context:edit` en el archivo y `runs:view` |
| Comprobar con evals | Lo que pide un [eval run](evals.md#access), y permiso de edición del agent; para un cambio de un skill o de un archivo de contexto, permiso de edición del skill o del archivo y permiso de ejecución del agent en el que se comprueba |

Los grants cuentan: un miembro con un grant de edición sobre un agent puede
mejorar ese agent si su rol también tiene `runs:view` - Owner, Admin, Builder u
Operator. Member y Viewer no tienen `runs:view`, así que un grant por sí solo no
les permite iniciar ni leer una sesión.

Si una petición de la API selecciona un agent auxiliar, necesitas permisos para
verlo y ejecutarlo. Un auxiliar que no existe o al que no tienes acceso devuelve
`404` antes de leer sus ajustes o llamar a un modelo, como al mejorar un skill.

## Disponibilidad y coste { #when-ai-assistance-is-off }

La disponibilidad depende del acceso a recursos, la preparación del modelo y los budgets. No hay interruptor organizacional de asistencia de IA. El trabajo de pago requiere un inicio explícito; aceptar o descartar propuestas existentes no llama a ningún modelo.

## Sesiones de mejora en segundo plano { #background-improvement-sessions }

Una sesión de mejora avanza paso a paso y espera a una persona entre un paso y
otro; nunca acepta, publica ni promueve cambios. Envíe un dataset o suite a
`/agents/{agent_id}/improvements/estimate` y después el mismo objetivo con
`budget_usd` a `/agents/{agent_id}/improvements`. El presupuesto limita toda la
sesión. Empezar solo paga leer lo que salió mal: la sesión clasifica las
respuestas incorrectas, agrupa sus carencias en [temas](knowledge-gaps.md#topics)
de conocimiento y se detiene tras **Understand** con el estado `waiting`.

En una parada, envíe `budget_usd` a `/{run_id}/continue/estimate` para conocer
el precio del paso que empezaría, y luego esa estimación con `confirmed: true` a
`/{run_id}/continue`. Tras **Understand**, el siguiente paso escribe los cambios y
vuelve a detenerse tras **Changes**. Allí, `PUT /{run_id}/selection` con
`hunk_ids` elige los cambios que probar y `PUT /{run_id}/changes/{hunk_id}` con
`edited_text` prueba una redacción suya en lugar de la del asistente; ambos son
gratuitos. El siguiente paso prueba entonces los cambios elegidos.

Un precio que
cambió desde la estimación se rechaza con el nuevo, para confirmarlo otra vez. Un
paso que no cabe en lo que queda del presupuesto se rechaza y la sesión sigue
esperando: suba `budget_usd` y estime de nuevo. Un paso ya iniciado puede
terminar; el coste real sigue visible incluso tras cancelar.

La prueba avanza sola: el agente tal como está y el cambiado responden a las
mismas preguntas, y una comparación inconclusa se pregunta una vez más dentro del
precio de la prueba. Una respuesta en la que el proveedor del modelo agotó el tiempo
o falló se pregunta antes otra vez por separado, una vez, en la misma prueba, si lo
que queda del presupuesto lo cubre, así que unas pocas respuestas perdidas no repiten
toda la prueba. Termina en el resultado: `ready` cuando el intento mejoró el
agente - sus cambios pasan a ser el paquete de sugerencias pendiente - y
`stopped`, con el veredicto como motivo, en otro caso.

Las respuestas de reemplazo se calculan por modelo según la estimación por pregunta guardada, incluido el evaluador, reservando las repeticiones de confirmación. El coste, los tokens y la latencia incluyen el intento fallido. Las comprobaciones antiguas sin precios guardados por modelo dejan incompletas las respuestas perdidas en lugar de adivinar el presupuesto de repetición.

Ningún intento empieza
solo. **Try again** es el mismo `/continue` desde el resultado, con una `note`
opcional que el asistente lee junto a la evidencia; el intento escribe cambios
nuevos y se detiene tras **Changes**, porque **Understand** se lee una vez por
sesión. Una sesión hace como máximo tres intentos dentro de su presupuesto. Dos
resultados seguidos sin cambios, o uno inconcluso y su repetición, aparecen en el
resultado como una pista de que otro intento probablemente no ayudará, no como
una parada.

Una nota que cita una pregunta con la que se mide el nuevo intento se rechaza en
`note`, y también una en la sesión de un skill que cita una pregunta que su
siguiente comprobación puede calificar: el asistente leería lo que la
comprobación mide después. La comparación ignora mayúsculas y espacios y detecta
una copia, no una paráfrasis, por eso el Architect nunca recibe el texto de una
pregunta apartada. Solo se comparan las preguntas que quien llama puede
leer: rechazar una nota por una que no puede ver confirmaría una suposición.

Quien puede empezar una sesión del agente - permiso de edición, `runs:view` y la
 - puede también dar su siguiente paso, volver a
intentarlo o confirmar una de sus comprobaciones de pago: de los cambios elegidos, de un borrador de conocimiento o de lo que hizo cada cambio. La sesión registra quién lo hizo, y los pasos siguientes se ejecutan
con los permisos y la credencial actuales de esa persona y quedan registrados a su nombre, así que una sesión que
empezó el Architect se puede continuar en la consola.

El worker comprueba antes de
cada transición el borrador, la última publicación, la puntuación y la versión
fijada de la suite: un cambio en los datos invalida la sesión al instante y
perder permisos la detiene.

Una sesión que espera en una parada, detenida o fallida también queda obsoleta en cuanto cambian su agente o su conjunto de preguntas; una lista, cuyo borrador cambia mientras se decide su candidato en Build, se cierra solo tras su semana. Una sesión que pasa siete días en una parada o en su
resultado se cierra como obsoleta, con el motivo `expired`. Un agente tiene una
sesión abierta a la vez - en cola, en curso, en espera, lista, detenida o fallida -,
así que empezar otra responde `409` hasta que la abierta termine. El creador o un
administrador puede enviar una petición a `/{run_id}/cancel`.

Detener una sesión no requiere `runs:view`. Sin ese permiso, la respuesta contiene solo `id` y `status`, sin presupuesto, dataset, progreso ni metadatos del error.

Quien dio el último paso recibe una notificación en cada parada y en cada final:
el análisis leído, cambios listos para revisar, un resultado comprobado, detenida,
fallida u obsoleta, decidida fuera del asistente, y una comprobación de
conocimiento o de atribución terminada. La colección o sesión muestra los pasos
guardados, identificadores de tareas, veredictos y costes; una página de sesión
abierta sigue cada etapa mediante eventos de cambio en vivo.

Cada intento aparta sus propias preguntas. Las preguntas de prueba se reparten de
nuevo para cada intento - la misma proporción que en los ajustes del dataset,
sorteada a partir de la sesión y el intento, de modo que un intento siempre
sortea las mismas - y el reparto se congela cuando empieza su prueba: la
repetición de una comparación inconclusa, una prueba de cambios elegidos, las
pruebas individuales y la comprobación de un borrador de conocimiento miden
sobre él.

Primero se apartan las preguntas que la prueba de un intento puede medir -
calificables, hechas una sola vez en el conjunto y que no copian el material de
la sesión -, así que una copia del material solo ocupa un lugar cuando quedan
demasiado pocas.

Cada intento necesita al menos cinco preguntas apartadas calificables. **Try
again** lo comprueba antes de gastar nada: si las preguntas de la sesión no pueden
dar cinco a un nuevo intento, se rechaza - se fijan al empezar la sesión, así que
el camino es terminarla y empezar otra con más. Un paso que aun así probaría menos
se rechaza indicando cuántas añadir, y su parada lo indica en
`next_step_blocked` - en la sesión, la lista de sesiones en espera y la notificación.

El `held_out` de cada intento dice con
cuántas preguntas se mide: contadas por su prueba y, antes, por el análisis o su
sorteo. La estimación del inicio da el `held_out` del primer intento antes de que
exista la sesión, contado como lo contará su análisis.

Una sesión cuyo **Try again** se rechazaría dice por qué antes de que nadie lo
pulse, en `try_again_blocked`: `nothing_to_learn` cuando ninguna respuesta que
leería el siguiente intento sigue fallando, o `missing_holdout` con cuántas
preguntas más necesita otro intento. No se estima nada para saberlo.

El asistente lee
las respuestas a las demás preguntas de un intento, nunca a las apartadas. Como
los intentos se miden con preguntas distintas, el resultado los compara por lo
que cambió cada uno frente a su propia base - corregidas nuevas menos rotas
nuevas, en proporción a cuántas preguntas apartó - y la tasa de aprobados de un
intento queda en sus detalles. El mejor intento tiene el mejor veredicto y luego
el mayor cambio de ese tipo.

Tras el resultado, `/{run_id}/rounds/{number}/select` convierte un intento medido
en la propuesta pendiente, comprobando de nuevo la base y el acceso. La atribución
opcional usa `.../attribution/estimate` y `.../attribution`. Iniciarla requiere
`confirmed: true` y el importe revisado `estimate_usd`; se rechaza una nueva
estimación superior. Prueba cada cambio pendiente por separado frente a la misma
base y las preguntas del intento. El coste cuenta para el presupuesto de la
sesión. La atribución no acepta, publica ni sustituye el veredicto conjunto del
intento.

### El asistente Improve { #the-improve-wizard }

Abre **Improve** desde la barra de herramientas de **Evals** del agente, desde la insignia **Needs attention** en la lista de agentes, desde la tarjeta del dashboard o desde **Knowledge gaps**. Si la versión publicada actual tuvo respuestas valoradas negativamente o runs fallidos en los últimos 30 días, Improve muestra un punto de atención. La tarjeta **Improvements waiting for you** del dashboard muestra sesiones que esperan una decisión.

El mismo punto marca las pestañas del agente que guardan algo que te espera. **Evals** lo muestra por esos motivos, por una suite fallida o por una sesión de Improve que te espera, y **Knowledge gaps** por lagunas abiertas; el motivo lo dicen la sugerencia al pasar sobre la pestaña y el lector de pantalla. Un agente marcado **Needs attention** en la lista de agentes o en la tarjeta del dashboard se abre en su pestaña **Evals**.

Cada **Improve** abre la sesión abierta del agente - trabajando, esperándole, en su resultado o detenida o fallida - y empieza una nueva cuando esa sesión se guarda como borrador, se publica, se descarta, se cancela o se cierra; queda entonces en el [historial de mejoras](#improvement-history) del agente. **End it and start a new one**, junto a una sesión abierta, la termina primero.

Una sesión vive en `/agents/<agent>/improve/<session>`; la página puede cerrarse y volver a abrirse mientras el trabajo continúa. Cada pantalla pide como mucho una decisión, indica quién decidió qué en ella y deja las opciones avanzadas bajo **Show details**. Cada pantalla empieza con cifras y gráficos pequeños, y cada estado se marca con un icono, no solo con un color; las respuestas completas, las citas y los motivos esperan en tarjetas que se abren.

Una línea sobre los pasos da el estado de la sesión - **Working** mientras un paso avanza y, en una parada, lo que espera: **Waiting for you: look at what went wrong** o **Waiting for you: review the changes** - y lo que ha gastado de su límite.

Un paso se abre cuando tiene trabajo que mostrar o una decisión que pedir. La página sigue el paso en el que está la sesión y, tras abrir otro, **Go to the current step** vuelve a él. En una parada, el pie lleva el siguiente paso con su precio, por ejemplo **Next step: write the changes · about $0.04**; nada se gasta antes de pulsarlo. Si el precio cambió desde que se mostró, el pie lo dice - **The price changed to about $0.05. Press again to go on.** - y, cuando el paso cuesta más de lo que le queda a la sesión, permite subir su límite allí mismo.

**Inicio.** Improve abre un diálogo sobre el Agent Builder. Elige el dataset en el formulario principal; el conjunto de pruebas propio del agent aparece seleccionado cuando existe. Los contadores de feedback resumen las evidencias. Si no hay un conjunto adecuado, **Write test questions for me** estima primero crear preguntas a partir de respuestas valoradas y temas sin ejemplos, antes de escribir nada. Cuando el dataset tiene orientaciones para el ayudante de mejora, el diálogo las muestra con quién las cambió por última vez: un miembro por su nombre, y quien se fue como antiguo miembro.

El coste del análisis y el límite de gasto de toda la sesión aparecen antes de **Start improving**. Cada paso posterior tiene su propia estimación y espera tu decisión. **Show details** contiene el límite de gasto, la distribución de preguntas, la prueba actual y un enlace a los ajustes del ayudante en el dataset. La sesión en curso abre su propia página después de iniciarla. Cerrar la configuración vuelve al agent; los enlaces existentes `/improve/new` abren el mismo diálogo.

1. **Comprender.** Una frase y una barra cuentan los problemas que corregir en el agente o sus skills y la información que falta en la base de conocimiento; cuando ya se comprobó un intento, una línea nombra los criterios que siguen fallando y que el asistente atribuyó a un skill, que se corrigen en el skill y no en las instrucciones del agente. Los ejemplos cuyas carencias se unieron a un mismo tema de lagunas de conocimiento forman una tarjeta, igual que una pregunta hecha a la vez como pregunta de prueba y en una conversación. Una tarjeta muestra la pregunta y se abre a la respuesta, los comentarios, cómo se calificó una respuesta de prueba - la nota que el juez dio a cada criterio y si se cumplió cada regla - y por qué cuenta: las calificaciones que no superó, cómo la valoró una persona y por qué el clasificador la puso ahí. Las respuestas valoradas positivamente, o en las que el clasificador no encontró nada mal, se colocan en **Not a problem to fix** automáticamente; en este paso no se ajusta nada a mano. Una respuesta cuyo tema ya cubre un documento añadido después cuenta en **Already in the knowledge base**, con ese documento y el día en que se añadió: ya no queda nada que redactar para ella. La sesión siempre se detiene aquí; **Next step: write the changes** pide los cambios al asistente.
2. **Cambios.** Cuántos cambios se propusieron y cuántos se incluyen, y luego cada cambio como diff con Debería corregir, Por qué y Basado en plegados debajo. En la parada, cada cambio tiene **Include change N in the test**, de los que al menos uno sigue marcado, y **Change the wording**, que prueba su redacción en lugar de la del asistente: el cambio queda marcado **Reworded by you**, y **Back to the proposed wording** lo deshace. **Next step: test the selected changes** inicia la prueba, con el precio máximo que puede costar y debajo lo que probablemente costará - una prueba que vuelve a preguntar cerca de la mitad de las respuestas apartadas que puede, sin la repetición que recibe un resultado no concluyente; mientras avanza, la lista se puede leer pero no cambiar. Los borradores de conocimiento forman su propia columna, con los borradores que alguien pidió. Si no se encontró ningún cambio, la pantalla enumera lo que probó cada intento.
3. **Comprobación.** El agente tal como está hoy y el cambiado responden a las mismas preguntas en una prueba, cada uno con una barra de su avance; las respuestas de una prueba anterior al inicio de la sesión llenan de inmediato la barra de la versión de hoy. Después, las etapas, cada una marcada como hecha, en curso o sin empezar: preguntar, calificar y volver a preguntar las respuestas cuyo resultado cambió. La prueba avanza sola y el resultado se abre cuando termina. **Open the full check** lleva a la ejecución de evaluación.
4. **Resultado.** Primero, a qué llegó la sesión, en frases construidas a partir de los veredictos - qué intento mejoró el agente, o que ninguno lo hizo y cuál lo empeoró - con los temas que faltan en la base de conocimiento y por qué se detuvo la sesión. Una pregunta aprueba solo cuando cumple cada criterio con el que se califica, así que un intento que arregló un criterio mientras otros siguen fallando no cambia ninguna pregunta: su veredicto es **Better on criteria**, y la frase nombra cada criterio con cuántas preguntas apartadas lo cumplían antes y después - *Attempt 1 made Quote Builder better on 1 criterion: price break 9/40 → 40/40* - y luego los criterios que siguen fallando, con el skill al que el asistente atribuyó cada uno - *No additional question passes yet, because other criteria still fail: validity (skill “Quote rules”)*. Un intento así es un candidato comprobado como uno mejor. Uno que empeoró un criterio sin romper ninguna pregunta es **Worse on criteria** y se nombra igual, y un intento mejor que además empeoró un criterio lo dice junto a sus arreglos; el aviso al conservar un intento así nombra los criterios empeorados. Los criterios se cuentan por [familia](evals.md#a-flip-is-confirmed-before-it-counts), así que los checks de una misma cosa en todos los casos se mueven juntos. Una familia que el asistente atribuyó a un skill y que empeoró no hace peor un intento: la frase dice que el agente ahora sigue el skill más de cerca y que es el skill lo que hay que arreglar. Un intento que rompió preguntas sigue nombrando las familias que mejoró, así que la parte que ayudó puede conservarse intentándolo de nuevo con una nota. Las cifras añaden **Criteria passed** (criterios cumplidos), cuántas veces se cumplieron los criterios antes y después en las preguntas apartadas, y **Still held back by a skill** (aún bloqueados por un skill), cuántos siguen fallando por un skill y por cuál. En ambos casos el cambio de un criterio solo cuenta cuando volver a preguntar lo confirmó, como con las preguntas enteras. La fila de un intento indica cuántos criterios mejoraron o empeoraron y se abre a una tabla de todos los criterios con sus aciertos antes y después y su cambio confirmado; una vez decidida, dice qué intento se publicó y como qué versión, o se guardó como borrador. Bajo **What you can do** hay una acción principal: **Review and accept the changes** cuando espera un candidato comprobado, **Try again** mientras quedan intentos o presupuesto, **Draft the ones you need** cuando solo falta conocimiento y, si no, **End without changes**, junto a **Start a new session** y una pista para añadir preguntas de prueba donde el agente responde mal. Un paso fallido ofrece primero **Retry this step within the spending limit**. Con dos intentos medidos o más, **Which attempt to keep** los enumera con el conservado marcado; elegir otro pide **Keep attempt N**, y un intento que no fue mejor dice antes lo que cuesta aceptarlo - las preguntas que rompió, o que no aporta una mejora medida. Una sesión decidida los enumera sin la elección. **Try again** admite una **Note for the helper** opcional - qué cambiar o conservar - y muestra su precio antes de empezar; el nuevo intento se detiene en **Changes**. Un paso detenido porque quien lo dio perdió el acceso que necesita ofrece **Continue this step with my access** a cualquiera que pueda empezar una sesión. Después, las cifras: arregladas y rotas cuentan solo los cambios confirmados al preguntar de nuevo, con los aún no confirmados en letra pequeña debajo - cambiaron una vez, pero no de la misma manera al preguntar de nuevo, y el recuento de temas sin conocimiento lleva a su lista. Cada intento es una fila cerrada: su veredicto, lo que arregló y rompió frente a su propia versión de partida en las preguntas que apartó, lo que costó escribirlo y probarlo - el total de la sesión, análisis incluido, figura encima de la lista - y el mejor intento marcado o, si una persona eligió un intento que no era mejor, marcado como elegido. Cada intento aparta sus propias preguntas, así que los intentos se comparan por su cambio y no por sus tasas de aprobados, que solo aparecen en los detalles de la fila. Una fila se abre a las barras de preguntas manejadas bien antes y después, el coste por respuesta cuando cambió y cada pregunta cambiada con sus respuestas antes y después; un cambio que las respuestas repetidas no confirmaron espera bajo **Not confirmed yet**, marcado solo como posiblemente arreglado o posiblemente roto. Una barra es verde o roja solo para un cambio confirmado al preguntar de nuevo; si no, queda gris, y una diferencia de una pregunta, o barras que apuntan en sentidos opuestos, se califica como ruido. Bajo **Show details** en la fila: **How we measured it**, una frase que dice cuántas preguntas vio el ayudante y cuántas se apartaron para decidir el resultado; **Which change helped?** cuando el intento hizo dos cambios o más, con lo que cuesta probar cada uno por separado; y, solo cuando la sesión tiene un borrador que probar, **Check whether the draft would help**, como si la búsqueda lo encontrara o con la búsqueda real. Cuando las comprobaciones fueron ruido - respuestas calificadas de las dos maneras al preguntar de nuevo dentro de un intento, o la versión de hoy puntuando distinto entre intentos en las preguntas apartadas que compartían - y ningún intento fue mejor, la tarjeta dice primero que la prueba no distingue una versión mejor de una peor, ofrece lo que la hace fiable - criterios de calificación de sí o no en lugar de una escala, una regla para la longitud y el formato en lugar del juez, más preguntas hasta unas 30 apartadas, un modelo de juez más potente - y enumera las preguntas calificadas de las dos maneras con las notas de cada intento. Junto a un intento mejor solo señala el ruido. Los intentos que compartieron menos de cinco preguntas apartadas no se comparan en cuanto a ruido, y la tarjeta lo dice. Dos intentos seguidos que no cambiaron nada, o que no se pudieron calificar de forma fiable, dan una pista de que otro probablemente no ayudará; la sesión nunca se detiene sola antes de su límite de intentos, y la tarjeta nombra ese límite solo cuando se alcanza. Consulta [cuando se mueve la propia calificación](evals.md#a-flip-is-confirmed-before-it-counts) y [cuán estables son las respuestas](evals.md#how-steady-the-answers-are).
5. **Aceptar.** Cifras de lo que la nueva versión corrige, rompe y cuesta por respuesta, y con cuántas preguntas se probó, con el coste por respuesta frente a la versión de hoy en las preguntas apartadas. Debajo, el cambio que se acepta tal como se midió: la redacción de una persona marcada **Reworded by you**. Un intento que no fue mejor repite el aviso del resultado, deja sin marcar la comprobación automática y hace de **Keep as draft** la primera opción; un intento mejor en criterios no se llama así y repite en su lugar lo que arregló y lo que sigue fallando. Los temas que esta sesión encontró aún ausentes de la base de conocimiento se cuentan - con cuántos tienen un borrador listo para añadir y cuántos uno desactualizado - y aparecen con sus preguntas. Una sesión no redacta ninguno: cada uno ofrece **Draft** con lo máximo que cuesta un borrador, dice **Drafting…** mientras se escribe y, una vez redactado, ofrece **Review and add** o **Not now**, que lo aparta durante la sesión (`PUT /{run_id}/topics/{topic_id}/later`). Cada lugar donde la gente usa el agente dice si cambia en el acto, tras superar su comprobación automática o se queda en su versión. Después, **Publish version N** o **Keep as draft**. Cuando el draft tenía ediciones antes de empezar la sesión, el paso dice que publicar también las libera, sin medir, y **Publish** espera a que se confirmen también. Una confirmación vale para el intento en pantalla tal como se midió: cuando se elige otro intento, o una revisión lo juzga de nuevo, se borra. Cualquiera de las dos termina la sesión, y este paso dice entonces qué se decidió, quién y cuándo, con un enlace a la versión y el cambio con la redacción aceptada; **Changes** enumera entonces todos los intentos. Si no hay nada que aceptar, el paso se omite.

Un enlace a un paso que ya no existe - `?step=testSet` o `?step=today` - abre el paso que ocupó su lugar, **Understand** o **Check**, sin añadir una entrada al historial.

Un paso de propuestas o eval fallido se reintenta explícitamente con `/{run_id}/retry`; varios clics no crean otro trabajo. Los reintentos automáticos nunca repiten llamadas pagadas. Las decisiones humanas actualizan la sesión a aceptada, publicada o descartada. La acción confirmada `/{run_id}/finish` acepta los cambios comprobados, con su redacción allí donde usted dio una, y opcionalmente los publica en una transacción.

Al terminar se nombra el intento que la persona revisó - `attempt`, el `candidate_spec_hash` y el `result_hash` de ese intento en `iterations` de la sesión - y se rechaza con `409` cuando la sesión tiene otro intento, lo midió de nuevo o una revisión juzgó de nuevo su resultado: lea la sesión de nuevo y revíselo. Una sesión cuyo draft tenía ediciones antes de empezar indica `unmeasured_draft_edits`; esas ediciones están en ambos lados de cada comprobación, así que ninguna las midió, y publicar requiere además `publish_unmeasured_edits`.

Una sesión guardada como borrador está terminada: el borrador se publica con el **Publish** del propio agente y, cuando esa versión es la que midió la sesión, queda registrada en ella. Si una petición o sesión más nueva reemplaza sus sugerencias, sigue guardada como borrador, porque sus cambios siguen en el borrador; descartar el borrador la termina como rechazada. Terminar puede crear una suite que se ejecute al publicar, sin regresiones permitidas. Se mantienen los permisos y validaciones habituales, y los entornos protegidos esperan a sus comprobaciones. Los cambios editados después de su prueba deben probarse de nuevo.

La estimación incluye clasificar respuestas de chat incorrectas y respuestas de entrenamiento fallidas con las bases de conocimiento editables del agente y agrupar sus carencias en [temas](knowledge-gaps.md#topics). No incluye borradores: un borrador solo se escribe cuando una persona lo pide, y se paga como su propio run. Cada paso comprueba de nuevo su estimación completa antes de iniciarse. Solo los chats fuente fijados y no borrados y las respuestas de entrenamiento de las que aprende la sesión llegan a clasificación o agrupación; una respuesta de entrenamiento sin el conocimiento necesario sigue también como evidencia del agente, sin textos de control para estos asistentes.

Una respuesta de entrenamiento fallida a la que solo le faltan claves que ninguna fuente del agent contiene, según su informe de [cobertura de claves](datasets.md#key-coverage) para ese dataset, cuenta como conocimiento que falta y no como fallo del agent. El asistente lee qué claves son, por etiqueta, y que debe aportarlas el usuario: ningún cambio en las instrucciones puede hacerlo.

Un fallo del clasificador se muestra, conserva las conversaciones fuente y la sesión igualmente se detiene en **Understand**. Una sesión solo de conocimiento se detiene y enumera los temas que faltan en la base de conocimiento, para redactar los que quiera, sin una versión vacía. Un borrador queda desactualizado cuando se añade un documento a la base de conocimiento después de escribirlo, y **Redraft** lo escribe de nuevo (consulte [Redactar el contenido que falta](knowledge-gaps.md#drafting-the-missing-content)). Probar un borrador exige su propia estimación y confirmación; añadir contenido sigue siendo una decisión humana.

Una decisión humana y su retirada recalculan el intento medido actual en la misma transacción que los resultados del test y de las comprobaciones automáticas. Se conservan el intento seleccionado y su coste. Las mediciones anteriores y las pruebas individuales no reemplazan el veredicto conjunto actual. Una revisión no inicia llamadas al modelo, publicaciones ni cambios de entorno. Si el solicitante original ya no puede leer la comparación, el intento queda inconcluso en vez de conservar un resultado favorable. Los eventos del dataset actualizan las vistas de pruebas, comprobaciones, sesión y entorno.

La barra distingue el trabajo terminado, en curso, pendiente de su decisión, omitido y aún no iniciado. Seleccione cualquier paso para inspeccionarlo; esto no inicia una acción de pago. Al abrir de nuevo la sesión aparece el trabajo actual, mientras cada paso conserva su estado. En el teléfono, el paso actual y su estado aparecen debajo de los indicadores.

**Raise the limit and continue** aparece donde un paso estimado no cabía. Antes de gastar más se muestran una estimación completa nueva y una confirmación; fuentes, preguntas fijadas y límite de intentos no cambian. Un paso fallido se reintenta en el mismo intento. Una prueba reanudada reserva solo las mediciones pendientes y la repetición inconclusa disponible.

**End without changes** en el resultado, **Descartar** en los demás pasos, confirma solo las propuestas pendientes de esta sesión. Conserva otros lotes y rechaza deshacer cambios aplicados. Las estimaciones no anuncian escrituras; las decisiones confirmadas actualizan las vistas abiertas.

#### Historial de mejoras { #improvement-history }

La pestaña **History** del agente lista sus sesiones de mejora, de la más reciente a la más antigua: cuándo empezó cada una y quién la inició, cómo salió su intento elegido, qué se decidió y cuánto costó.

Una sesión terminada - guardada como borrador, publicada, descartada, cancelada o cerrada porque cambió su punto de partida o nadie la continuó durante siete días - abre su asistente solo para leer: cada paso y sus detalles se pueden abrir, y nada se puede cambiar ni pagar. Su último paso dice qué se decidió, quién y cuándo, lista los cambios que midió con su decisión, dice qué fue de cada documento de conocimiento que redactó y si una comprobación automática vigila el agente.

Una sesión que le espera, en su resultado, detenida o fallida sigue abierta: **Improve** y su entrada en el historial llevan de vuelta a ella para dar su siguiente paso, subir su límite y continuar, elegir un intento, reintentar el paso fallido o descartarla.

La API responde `409` a cualquier cambio en una sesión terminada, salvo repetir la cancelación o el descarte que la terminó. `GET /{run_id}/changes` lee los cambios que midió su intento elegido. Leer una sesión requiere acceso de lectura al agente y `runs:view`; cambiarla o empezarla requiere además permiso de edición del agente. Sus cambios, y las sugerencias que deja en el Builder, se escriben a partir de las preguntas del dataset, así que leerlos también requiere acceso de lectura al dataset.

#### Preguntar al Architect { #asking-the-architect }

El [Architect](console.md#the-assistant) lee las sesiones, las ejecuciones de
prueba y las preguntas de prueba de un agente, y explica un resultado con
palabras sencillas: qué arregló y qué rompió un intento, si un cambio se confirmó
al volver a preguntar y cómo cambiaron las preguntas reservadas. Enlaza el
asistente en lugar de contarlo.

En cada parada dice qué encontró la sesión, qué hace el siguiente paso y cuánto
cuesta. Inicia una sesión, ejecuta su siguiente paso, reintenta, elige un
intento, acepta, publica o termina una sesión solo cuando se lo pides; una
sesión que inició puede continuarse en el asistente, y al revés.

Si le preguntas qué hacer, recomienda un paso y pregunta primero. Cada cambio
que hace espera tu aprobación en una tarjeta, tras una frase sobre qué y por
qué; iniciar muestra cuánto cuesta el análisis y el límite de gasto de toda la
sesión, y cada paso siguiente su propio precio. Llama a las mismas acciones que
el asistente, como tú, así que se aplican las mismas comprobaciones: un agente
cambiado rechaza la aceptación, un entorno protegido espera su comprobación y el
registro de auditoría te anota a ti, con la credencial del Architect al lado.

### Buscar muchas variantes { #searching-many-variants }

Una sesión puede buscar entre muchas versiones de las instrucciones del agente en
lugar de pedir una propuesta por intento. Elija **Search variants** al iniciar
Improve, o envíe `mode: "search"` con los ajustes de `search` a la estimación y
al inicio. La búsqueda necesita al menos diez preguntas de entrenamiento en el
dataset. Con menos, la opción está desactivada y la API responde `422`.

Después de **Understand**, el siguiente paso ejecuta la búsqueda. El asistente
escribe a la vez unas pocas versiones completas de las instrucciones. Cada
versión responde al mismo sorteo de preguntas de entrenamiento del intento, y se
califican sus respuestas. Luego el asistente escribe las siguientes versiones a
partir de las mejores y de las preguntas que todavía fallan. La búsqueda nunca
lee las preguntas reservadas para la comprobación.

La búsqueda termina en su propio budget, en su límite de variantes
(`max_variants`, 40 por defecto) o tras rondas que no encuentran nada mejor
(`patience`, 3 por defecto). La mejor variante que supera a las instrucciones
actuales llega a **Changes** como cambios normales, y su comprobación, su
resultado y su aceptación funcionan como en cualquier intento. Una puntuación de
la búsqueda es la parte de criterios obligatorios cumplidos en preguntas de
entrenamiento, no un veredicto. En **Changes**, antes de la comprobación,
`PUT /{run_id}/search/choice` con `variant_id` trae en su lugar otra de las tres
mejores variantes. Si ninguna variante supera a las instrucciones actuales, la
sesión se detiene con `no_variant`.

La búsqueda tiene su propio budget, `search.budget_usd`, dentro del límite de la
sesión, y la estimación de inicio suma ese budget y la comprobación de la
variante que encuentre. Una variante empieza solo mientras su estimación, con lo que cuesta leer sus
instrucciones más largas, cabe en lo que queda. Cada respuesta tiene un tope del doble de su parte de esa
estimación, así que la búsqueda puede superar su budget como mucho en la
variante que estaba calificando. La sesión muestra lo que gastó la búsqueda
aparte del resto.

El tope de una respuesta también cubre lo que cuesta leer las instrucciones más
largas de la variante, y un agent cuyas respuestas anteriores no costaron nada
tiene como tope el precio de un caso sin precio. Una respuesta detenida en su
propio tope cuenta como sin respuesta para esa variante; solo un budget agotado
de la búsqueda, de la sesión o mensual termina la búsqueda.

Una unidad de calificación deja de empezar respuestas antes de que se acabe el
tiempo de su job, corta una respuesta que sigue en curso justo antes de que el job
termine y conserva lo que respondió; la siguiente pregunta el resto, así que cada
pregunta se paga una vez. Una respuesta conservada de una pregunta borrada desde
entonces se descarta con ella. Antes de cada unidad, la búsqueda comprueba que
quien actúa conserva el permiso de edición del agente, `runs:view` y el permiso
para ejecutar el dataset; si no, la sesión se detiene como lo haría en su
siguiente paso. Una nota dada con **Try again** llega también al ayudante que
escribe las variantes.

Solo quien podría iniciar la sesión - con permiso de edición del agente,
`runs:view` y permiso para ejecutar el dataset - lee el texto de las variantes,
escrito a partir de las preguntas del dataset; los demás ven las cifras. Una
pregunta que una variante no pudo responder o que no se pudo calificar cuenta
como fallida.

Una ronda de propuestas que el modelo no responde - el proveedor la rechazó,
agotó el tiempo o no estaba disponible - se vuelve a pedir hasta tres veces;
después la búsqueda termina porque el ayudante no pudo escribir más
variantes, y lo que costaron las rondas fallidas cuenta en su gasto. Una búsqueda
sin avances durante una hora falla como `stalled` y se puede reintentar.

Por defecto, el juez del dataset califica las variantes con su propio modelo;
`grading_model_profile_id` las califica en su lugar con un modelo más barato o
local. La comprobación después de **Changes** siempre la califica el juez del
dataset. Las respuestas de una variante no son ejecuciones de eval: no aparecen en
la pestaña **Evals** ni en las comparaciones, y la sesión muestra lo que costaron.

Los trabajos de la búsqueda se ejecutan de uno en uno por organización, sin ocupar
los huecos de las ejecuciones de eval, y la búsqueda de un skill comparte ese mismo
hueco. El contenido de un skill se busca igual, con un agente de su línea
respondiendo: vea [Buscar variantes de un
skill](skills.md#searching-variants-of-a-skill).

### Proponer un skill nuevo { #proposing-a-new-skill }

El asistente puede proponer **Worth creating a skill** cuando un procedimiento reutilizable aparece en al menos tres respuestas distintas de las evidencias. Cada cita debe figurar en la respuesta misma; los comentarios no demuestran por sí solos un procedimiento repetido. La tarjeta muestra nombre, descripción, contenido completo, motivo y citas verificadas. Una evaluación vincula un skill temporal solo al candidato: no crea ningún registro ni versión publicada.

**Accept** crea el skill privado y lo vincula al borrador del agente en la misma transacción. Requiere `skills:create` y acceso de edición al agente. Sin permiso de creación se puede leer y comprobar la propuesta, pero Accept queda deshabilitado y explica el motivo. **Dismiss** no crea nada. **Undo** elimina el vínculo y conserva el skill independiente; una nueva aceptación lo reutiliza solo si conserva su nombre y contenido. Los skills contienen instrucciones y no conceden herramientas. El acceso adicional necesita propuestas independientes verificadas por la política; las herramientas de escritura requieren aprobación.

Un procedimiento que procede de menos de tres respuestas distintas no se propone como sugerencia. Espera en **To review**, en el grupo New skills, con su texto completo. **Dismiss** lo pasa a **Decided** y Deshacer lo devuelve. **Create skill** abre una vista previa: el nombre, la descripción y el contenido se pueden editar, y un aviso indica en cuántas respuestas se basa. **Create skill** en la vista previa crea el skill en la biblioteca y lo vincula al borrador del agente, nunca a una versión publicada. Requiere los mismos permisos que Accept y no llama a ningún modelo. Un segundo clic devuelve el skill ya creado.

La estimación reserva el contenido completo propuesto para cada respuesta candidata y sus repeticiones de confirmación, además del precio histórico por respuesta.

### Mejorar un skill { #improving-a-skill }

Un skill que leen varios agents se mejora desde su propia página, una línea cada
vez, como describe [Mejorar un skill](skills.md#improving-a-skill).

### Cuando el fallo está en un skill { #when-the-fault-is-in-a-skill }

Otros agentes pueden leer el mismo skill, así que el Improve del agente nunca cambia uno. El asistente lee los skills del agente: el nombre, la descripción y la versión de cada uno, y el texto completo de los que usaron las evidencias. Cuando los runs muestran que un skill es incorrecto, el asistente informa del problema para ese skill. No copia el texto del skill en las instrucciones del agente. La estimación cuenta el texto de los skills que lee el asistente.

Se rechaza un cambio que repite un pasaje de 200 caracteres de un skill vinculado, y también un skill nuevo con el nombre o el texto de un skill vinculado. Un problema informado solo se conserva si nombra un skill del agente y cita un run que usó la versión que el agente lee ahora; las citas de otros runs se eliminan. Un run que recibió una versión anterior, u otro fork, no es evidencia contra el texto que lee el asistente.

Un criterio es del skill solo cuando una línea del skill indica el valor o la regla equivocados, de modo que el agente no podría arreglarlo sin contradecir al skill - *Los presupuestos son válidos 30 días* frente a un criterio que pide 14. El asistente copia esa línea con el problema, y el problema conserva el criterio solo cuando el texto del skill contiene la línea, sin contar espacios, marcas de lista ni mayúsculas.

Cuando el skill solo calla, o solo prohíbe añadir otras secciones, y los datos que el criterio necesita están en las instrucciones, el contexto o el conocimiento del agente, el criterio sigue siendo del agente: el asistente propone el cambio del agente y puede seguir informando el problema del skill como consejo. El veredicto solo aparta, y cuenta en **Still held back by a skill** (aún bloqueados por un skill), los criterios propios del skill.

El paso Changes muestra estos problemas en **Belongs to a skill**. Cada tarjeta muestra los problemas con sus citas y cuántos agentes leen la misma línea del skill. **Improve X** abre el Improve del propio skill, con los problemas de esta sesión como evidencia inicial. Si el agente sigue un fork, ese Improve trabaja sobre el fork; los problemas de un agente fijado van a main. Sin permiso de edición sobre el skill, la tarjeta indica a quién pedírselo.

Un problema se entrega solo cuando la comprobación del skill no calificará ninguna de las respuestas que cita: un problema que cita una respuesta a una pregunta guardada en la parte apartada de su dataset, o a cualquiera de las preguntas de prueba propias de un skill, no se entrega en absoluto, porque su texto se escribió también a partir de esa respuesta. Así el asistente del skill nunca lee lo que su comprobación mide después, y la sesión del skill dice cuántos problemas quedaron fuera (`seed_withheld`).

Las respuestas de entrenamiento fallidas que leyó esta sesión y que usaron el skill también cuentan como evidencia del skill: preguntas de prueba de la parte de entrenamiento guardada del propio dataset de la sesión, con la que una comprobación de skill nunca mide. Un Improve del skill iniciado así ya no necesita respuestas de chat valoradas negativamente para empezar; quien no puede ejecutar ese dataset no lee ninguna de esas respuestas.

Cuando el agente va por detrás de main, una tarjeta **Update to vN** o **Catch up the fork** abre la página del skill. Si no se pueden leer los skills, la sección lo dice en lugar de desaparecer.

### Comprobar un borrador de conocimiento { #checking-a-knowledge-draft }

En una sesión terminada, elige un borrador y preguntas independientes sobre su tema. La estimación y la confirmación son independientes de aceptar los cambios del agente. La prueba compara **A**, los cambios seleccionados, con **B**, los mismos cambios más el borrador. Su resultado separado dice **suponiendo que la búsqueda encuentre este pasaje**: esta etapa inyecta el texto como contexto y no comprueba la búsqueda.

Se excluyen los casos de entrenamiento, las conversaciones y turnos de origen y las copias normalizadas de sus preguntas. Se necesitan al menos cinco preguntas de control independientes y evaluables; de lo contrario, el borrador **no se puede medir** y no comienza ninguna prueba de pago. La estimación completa incluye ambas variantes y repeticiones, cuenta contra el límite de la sesión y corresponde al borrador actual y las preguntas elegidas.

**Sin respaldo — verifica los hechos** significa que no queda ningún documento fuente del borrador en su base de conocimiento. Superar una prueba de respuestas no demuestra los hechos. Revisa el pasaje en el diálogo existente del tema y decide expresamente si lo añades. La prueba no crea archivos de contexto ni documentos y no publica nada. Las suites dependientes siguen ejecutándose cuando una persona añade un documento.

Los contenidos temporales se eliminan al terminar la prueba o cambiar el borrador. Un cambio invalida el resultado anterior. El borrado de los datos de una persona fuente también elimina las respuestas derivadas, las explicaciones de puntuación y los manifiestos de modelos. Cancelar la sesión cancela sus pruebas de conocimiento. Los costes incurridos se conservan tras cancelar o borrar datos.

El borrador registra huellas de todas las preguntas de entrada, incluidas las no citadas. Los borradores antiguos sin procedencia completa no se pueden medir; escribe uno nuevo primero. Las huellas y las identidades de los runs fuente se eliminan con el borrador al borrar los datos personales.

#### Comprobar la búsqueda real { #checking-real-retrieval }

Elige **Comprobar si la búsqueda lo encuentra** para comparar A con B mediante una superposición exclusiva de búsqueda. El borrador se vectoriza con el modelo elegido de la base de conocimiento y se añade a los candidatos solo durante ese run. Se mantienen las restricciones de organización, las listas de documentos permitidos, los filtros, el ranking y los límites finales. No se crea ninguna tabla vectorial, documento ni archivo de contexto. El contenido temporal también se elimina tras fallos o cancelaciones.

Una nueva corrección solo se considera demostrada si el borrador llegó a cada respuesta confirmatoria del candidato a través del resultado final de búsqueda. En caso contrario, el resultado no es concluyente, aunque la respuesta obtenga buena puntuación; se conservan las respuestas y evaluaciones reales. Ignorar un error de herramienta no convierte un fallo de búsqueda en éxito.

La estimación incluye búsquedas adicionales de embeddings y repeticiones confirmatorias, y el precio fijado de cada respuesta del candidato incluye su parte de ellas, así que una respuesta en curso o reemplazada también reserva sus búsquedas. Un modelo no disponible o sin precio conocido impide empezar trabajo de pago. Una persona debe seguir verificando los hechos y añadir expresamente el documento.

Las pruebas manuales y la generación de preguntas notifican a quien las inició cuando terminan, también si fallan. Repetir la entrega del trabajo no duplica el aviso. Las pruebas subordinadas de una suite o sesión de mejora utilizan la notificación del proceso principal. Las preferencias están en **Configuración → Notificaciones**. Las páginas abiertas de pruebas y conjuntos de datos se actualizan mediante el flujo de cambios tras confirmar el resultado.

El paso Comprender muestra una muestra limitada de fuentes, la causa registrada, la respuesta, los comentarios de evaluación y un enlace a la conversación. Las causas desconocidas permanecen explícitamente sin clasificar. El paso Preguntas de prueba lee la versión fijada de la sesión e identifica las preguntas de entrenamiento y reservadas. Hoy muestra la referencia solo después de completar correctamente la prueba; una ejecución parcial o fallida no se presenta como una medición de referencia. La vista de fuentes requiere `runs:view`, comprueba el acceso actual a las bases de conocimiento y oculta credenciales en todos los campos de texto.

Las pruebas que recibe el modelo del asistente - preguntas, respuestas, comentarios de evaluación, argumentos de llamadas a herramientas y errores - se ocultan igual antes de salir, de modo que también las citas que conserva un cambio están ocultadas. Las citas y los resúmenes guardados antes se ocultan cada vez que se leen.

Todo lo que una sugerencia escribiría y cite una credencial - texto de instrucciones o de una skill, el nombre o la descripción de una herramienta, el valor de un campo, una skill nueva, un archivo de contexto o un cuerpo de skill propuestos - se muestra ocultado y marcado con `contains_credential`, y aceptarlo, aplicarlo o comprobarlo se rechaza. Un pasaje sugerido puede editarse y aceptarse sin la credencial; un archivo o cuerpo de skill propuesto se descarta y el cambio se hace a mano. La consola lo indica junto al cambio y bloquea antes de enviar esas acciones: aceptar, aplicar, comprobar y elegirlo en el paso Cambios de Improve.


El paso de aceptación muestra el número de la siguiente versión y repite el resultado medido de la ronda seleccionada. La comprobación automática se ofrece solo si el agente no tiene ninguna suite. Publicar guarda la identidad y el número de versión en la sesión: al volver a abrirla, el enlace sigue apuntando a esa publicación. Las sesiones antiguas sin este dato muestran su estado sin adivinar una versión. Un error al leer sugerencias permite reintentar; las sugerencias sustituidas no permanecen cargando indefinidamente. Los entornos protegidos esperan sus comprobaciones y los fijados conservan su versión actual.
