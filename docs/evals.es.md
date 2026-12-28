---
source_sha: "76f904cc15ec"
title: "Eval runs"
description: "Un eval run responde a cada caso de un dataset con una versión de un agent o su borrador, puntúa cada respuesta y compara el resultado con un baseline."
---

# Eval runs { #eval-runs }

Un **eval run** hace que un agent responda a cada caso de una versión de un
[dataset](datasets.md), puntúa cada respuesta como indica la
[puntuación](datasets.md#scoring) del dataset y conserva lo que pasó. Responde a
la pregunta que de verdad tiene quien edita un agent: ¿este cambio ha mejorado
el agent, lo ha empeorado o ninguna de las dos cosas, y cuánto ha costado?

Un run se compone de cuatro elecciones: el **agent** y qué parte de él se
ejecuta (una versión publicada o el borrador tal como está), la **versión del
dataset**, el **entorno** cuyas conexiones de prueba usan los casos y,
opcionalmente, **varios modelos** en paralelo. También puede ejecutar un
**baseline** - una versión anterior - en el mismo run, para que ambos lados se
encuentren con el mismo provider el mismo día.

## En la consola { #in-the-console }

La pestaña **Evals** de un agent muestra un gráfico compacto sobre el historial cuando hay resultados medidos. El gráfico permanece visible. Cada fila muestra versiones comparadas, estado, veredicto, modelo, porcentaje y número de casos aprobados sobre el total. El gráfico muestra la tasa de
aprobados run a run, el más antiguo a la izquierda, una línea por dataset, cada
una con su propio trazo. Un punto es rojo donde el run rompió casos, verde donde
los arregló, ámbar donde hizo ambas cosas y hueco para un borrador; al pasar el
cursor dice qué se ejecutó, frente a qué y cuándo, y un clic abre el run.

Menos de tres runs medidos aún no son una tendencia: en lugar del gráfico aparece su
lista, cada uno con su tasa de aprobación y un enlace, y cuántos runs hay hasta ahora.

El eje muestra horas cuando el historial cabe en un día, incluso uno pasado. Si abarca varios días, muestra fechas para runs anteriores y horas para los de hoy, sin repetir etiquetas idénticas. La ayuda emergente conserva la fecha y hora completas de inicio. Con más de 10 runs, un selector
encima del gráfico muestra los últimos 10, los últimos 30 o todos; se abre con
los últimos 10, y la elección queda en la dirección de la página, así que Atrás
y un enlace la conservan.

La tabla muestra los runs del más reciente al más antiguo, cada uno indicando qué se probó
frente a qué, su veredicto (Breaks 2, Worse overall · 4 broke, First result,
Pending) y la tasa de aprobados de cada modelo, con la tasa de las primeras
respuestas al pasar el ratón.

**Run evals** abre el diálogo de inicio con la respuesta obvia: el borrador
frente a la versión publicada actual cuando el borrador difiere de ella, la
versión publicada sola cuando no, y el borrador solo para un agent que nadie ha
publicado. El dataset con el que se midió el agent por última vez - o el único
que hay - ya está elegido; el entorno, las grabaciones y las repeticiones están
en **Advanced**. El coste se calcula a medida que se asientan los campos y dice
qué califica las respuestas y lo que conservan después los budgets del agent y
de la organización; el run solo empieza desde el botón que indica el importe.
**Draft differs from agent vN** en la página del agent - vN es la última versión
publicada, y cuando las guardianas de producción la retienen en una anterior, una
segunda insignia dice en cuál, como "production on v1 (waiting for evals)" -
lleva un botón **Test draft** que abre el mismo diálogo. El diálogo de
publicación dice lo que encontró el último run del borrador - una
[comprobación de las sugerencias del asistente](authoring.md#check-with-evals)
cuenta una vez aceptadas -, o que no se ha probado desde su último cambio, o que
la prueba que tenía está desactualizada, sin frenar la publicación.

La página de un run se abre con su veredicto en unas pocas frases - los casos
que el candidato rompe o arregla cada vez que se le preguntan, uno citado con
cuántos intentos lo repitieron, si es mejor o peor en conjunto cuando los
cambios confirmados permiten decirlo, y la tasa de aprobados antes y después -
junto con qué hacer a continuación: ver qué cambió entre las dos versiones
(History se abre en esa comparación, frente al spec probado, no al borrador
actual), mostrar los casos rotos, volver a Build o publicar el borrador.

Publish es la acción principal solo sin ninguna regresión confirmada ni caso del
candidato sin responder o sin calificar, y el run de un borrador modificado
desde entonces ofrece **Test again** en su lugar. Mientras el run responde, la
página dice cuántas primeras respuestas hay, y la comparación espera a los dos
lados. Las respuestas que el juez no logró calificar dicen por qué y no cuentan
ni como aprobadas ni como fallidas, y **Grade again**, en el encabezado, las
vuelve a calificar sin preguntar al agent, para quien pueda ejecutar el dataset y
leer las respuestas del run.

Bajo el veredicto están los lados uno junto al otro, cómo se comparan y los
casos - cada fila con un punto de aprobado o fallido por lado, filtrados por
resultado o etiqueta, cada uno abriendo lo que espera el caso y las respuestas,
llamadas y motivos de los evaluadores de cada lado. Al elegir una etiqueta, los
lados, los cambios y los casos se leen dentro de ella; el veredicto sigue
abarcando todos los casos.

Una vez que están sus repeticiones, un run envía a la [cola de
revisión](datasets.md#review) del dataset lo que puede respaldar - cada
regresión que confirmó y cada respuesta en cuya calificación falló su juez, una
por caso y agent - y dice cuántas son (`routed_to_review`). Una
[comprobación de la propuesta del asistente](authoring.md#check-with-evals) no
envía nada por sí sola, ya que no se aceptó nada. Un juez omitido no envía
nada: sus respuestas esperan en la página del run a **Grade again**. Si el envío
se rechaza, el run termina igual y su página dice por qué (`routing_error`).

**Send failed to review** envía el resto de las respuestas fallidas de un lado,
para quien pueda editar el dataset, y un caso cuya calificación anuló una persona
queda marcado como
corregido.

En ambos casos una respuesta ocupa el lugar de una más antigua del mismo caso y
agent que aún espera, que sale de la cola sin decisión - un run dice cuántas
como `routed_replacing` - y una respuesta más antigua que la que espera no se
envía. La respuesta de otro agent al caso espera a su lado.

La vista **Results → Test runs** del dataset muestra todos los agents medidos en un gráfico compartido y una tabla de runs. **Run evals** abre el diálogo en el dataset y pregunta qué agent probar. Los runs cuyas respuestas fallan todas con el mismo error de configuración muestran **Could not run** en lugar de una tasa de aprobación y se excluyen de la tendencia de calidad.

La tarjeta **Eval runs** del dashboard lista los runs más recientes de la
organización con su agent y su veredicto. Los casos de un eval y la
calificación del juez quedan fuera de cualquier otra cifra del dashboard.
[Activity](console.md#activity) los muestra junto a los demás runs, con las
etiquetas **Eval** y **Grader**, y su filtro **Source** la reduce a ellos.

La lista de Activity muestra lo preguntado a cada run - su
primer mensaje de usuario, la pregunta del caso o, para el run del juez, lo que
calificó -, para reencontrarlo y convertirlo en caso. Allí un caso de eval abre
su eval run en ese caso, y su **See what the model saw**, lo que recibió el
modelo.

**See all** en la tarjeta abre **Eval runs**, en `/evals`: cada eval run que
puedes ver, de todos los agents, el más reciente primero, por páginas. Si aún no
hay ninguno, la página explica qué es un eval y dónde iniciarlo.

## Iniciar un run { #starting-a-run }

Iniciarlo son dos llamadas, para que no se gaste nada antes de que alguien haya
visto lo que costará.

```text
POST /api/v1/agents/{agent_id}/eval-runs/estimate   the estimate, nothing written
POST /api/v1/agents/{agent_id}/eval-runs            the same body; starts the run
```

El body indica el dataset (`dataset_id`, `dataset_version`), el candidato
(`candidate: "version"` con una `version` opcional, o `candidate: "draft"`), el
`environment_id`, los `model_profile_ids` que se comparan y `paired_baseline`.
La estimación es el coste medio de un run del agent en cada modelo, según sus
runs completados recientes, por el número de casos, más una llamada al juez por
caso cuando un juez puntúa el dataset .

La estimación incluye la calificación con modelo siempre que el dataset la requiera, al precio del modelo elegido en Grading. Ningún interruptor organizacional desactiva ese calificador.

Un agent sin historial en un modelo se estima como peticiones típicas - cada una
con `EVAL_FALLBACK_INPUT_TOKENS` de entrada y `EVAL_FALLBACK_OUTPUT_TOKENS` de
salida - al precio propio del modelo, o en `EVAL_FALLBACK_CASE_COST_USD` para un
modelo sin precio conocido, y la estimación dice que es una suposición aproximada
(`basis: "fallback"`). Una respuesta es una petición, o
`1 + EVAL_FALLBACK_TOOL_ROUNDS` cuando el agent tiene una herramienta: cada
llamada a una herramienta se responde en otra petición.

Un juez sin historial se calcula como una petición que también lee la respuesta
que califica, en el modelo que nombra su spec publicado; la estimación avisa si
es el modelo probado, y la página de un run si lo fue. El coste del baseline forma parte del total, salvo
que se reutilice un baseline reciente que coincida; en ese caso sus primeras
respuestas no cuestan nada y la estimación nombra el run del que provienen.

### El budget que deja { #the-budget-it-leaves }

Una evaluación usa los presupuestos mensuales existentes del agente y de la
organización. `total_usd` son las primeras respuestas y su calificación, y
`expected_usd` lo que el run probablemente cuesta: eso, más la mitad de
`rerun_ceiling_usd` para un run comparado con un baseline, porque un run así
suele volver a preguntar cerca de la mitad de los casos que puede. Un run de
estabilidad vuelve a preguntar cada caso, y un run sin nada con qué comparar,
ninguno. El diálogo de inicio muestra `expected_usd` con lo máximo que el run
puede costar debajo, y la página de un run lo que gastó frente a ambos.

La estimación muestra lo que quedaría en los presupuestos tras el gasto total
previsto como `agent_after_usd` y `org_after_usd`. El inicio devuelve `402` si la primera
pasada más `rerun_ceiling_usd` supera cualquiera de los presupuestos. El límite
incluye todos los intentos de confirmación, el juez y las repeticiones del
baseline, también cuando se reutiliza. El coste real puede variar. Cada petición
al modelo sigue sujeta a los presupuestos mensuales; agotarlos termina el run
como `budget_exceeded`.

Un inicio puede devolver el `at_most_usd` de la estimación (primeras respuestas,
calificación y todas las repeticiones) como `quoted_usd`, y con él el
`dataset_version` de la estimación. El inicio se rechaza entonces con `409` en cuanto
el run pudiera costar más que esa cotización. El diálogo de inicio de la consola y el
Architect pasan siempre ambos, y la tarjeta de aprobación del Architect muestra ese
precio. Esto compara estimaciones; no impone un límite estricto a la factura final del
proveedor. Las comprobaciones de actualización de skills, los borradores de
conocimiento y los guardias de una puerta de promoción aceptan `quoted_usd` igual, y
`GET .../gate/estimate` pone precio a los guardias que iniciaría la puerta.

El run conserva ese precio y fija un precio de respuesta por lado, incluidas las
posibles repeticiones de un baseline reutilizado, y una estimación de calificación.
En una comprobación de conocimiento que busca en un borrador, el precio de respuesta
del candidato incluye su parte de esas búsquedas.
Bajo el bloqueo de la organización, el worker suma gasto registrado, reservas de
respuestas en curso y la siguiente respuesta con su calificación. Una respuesta en
curso reserva el precio de su lado o su coste real registrado, si es mayor, más
la calificación.

El juez se vincula al intento antes de su primera llamada al
modelo. Su coste registrado eleva la reserva de calificación sobre la estimación
cuando hace falta y sigue siendo parte del coste del run si la calificación falla
antes de guardar una puntuación. Si la retención elimina el registro de coste
del juez, el total restante se marca como parcial.

Los intentos pueden ejecutarse en paralelo mientras sus reservas
conjuntas quepan en la cotización. Antes de calificar con coste, el mismo bloqueo
y reservas cubren rúbrica, referencia y criterios de juez del caso. Las repeticiones
de confirmación deben caber completas. Una suite usa igual su límite y una etapa
de comprobación de skill lo que dejó la etapa anterior del máximo aceptado.

Los runs antiguos con cotización pero sin precios conocidos por lado fallan antes
de más trabajo de pago y piden un nuevo eval con una estimación actualizada. Nunca
se inventan precios exactos por lado a partir del total. Los runs antiguos sin
cotización mantienen su comportamiento.

Un run detenido por su cotización termina como `budget_exceeded`, conserva respuestas y calificaciones
y nombra el precio aceptado en el error y la notificación. Las respuestas y
calificaciones ya admitidas pueden costar más de lo estimado y superar la cotización.
Esto limita la admisión de intentos, no cada solicitud al proveedor: una respuesta
puede incluir varias solicitudes al modelo o a herramientas. Aquí no se implementa
un límite estricto por solicitud al proveedor.

Un borrador de conocimiento en cola conserva su cotización. El worker vuelve a
comprobarla antes de recuperar datos o ejecutar el modelo y rechaza precios
mayores o desconocidos. Los clientes y trabajos existentes sin cotización no cambian.

El límite de gasto estimado de una suite también incluye repeticiones y ambos
lados cuando se comparan. La primera estimación de publicación incluye la versión
existente como baseline de la siguiente publicación, incluso si solo hay una.
El run conserva el límite como su precio y se mantiene en él mientras se
ejecuta, como un run con cotización.
Cualquier aumento positivo de coste por caso aprobado o latencia desde cero
supera cualquier límite porcentual.

### Qué se rechaza { #what-is-refused }

Un run que no podría decirle nada a nadie se rechaza antes de estimarse:

- una versión del dataset sin casos;
- calificación sin un evaluador obligatorio aplicable a algún caso: añade una comprobación, una herramienta esperada o criterios;
- un agent que nunca se publicó, para el que se pide una versión: ejecuta su
  borrador en su lugar;
- un baseline para una primera versión, que no tiene nada antes.

Una versión en la que solo algunos casos no tienen nada que los califique se
ejecuta igualmente, y la estimación los cuenta antes (`ungraded_cases`): el
diálogo de inicio, un check de sugerencias y el diálogo de una suite dicen «1
case has nothing to grade it. The result will be inconclusive.»

Un entorno desconocido devuelve 404. Crear o renombrar suites simultáneamente con el mismo nombre devuelve 409 en lugar de un error del servidor. Un dataset que puede leer pero no editar o ejecutar devuelve 403 indicando el permiso que falta; uno inaccesible sigue devolviendo 404 sin detalles de permisos. Una prueba de borrador inválida explica que no se puede evaluar y conserva los problemas de cada campo.

### Comprobar sugerencias { #checking-suggestions }

**Aprende solo de casos de entrenamiento.** Además de chats valorados, el asistente lee respuestas de entrenamiento fallidas, regresiones confirmadas, razones del juez y notas de Review de [datasets](datasets.md) accesibles. Recibe tasas de acierto de entrenamiento por etiqueta y criterio del juez, y cantidades de fallos corregidos y nuevos. Las preguntas de control, respuestas y puntuaciones nunca entran en su prompt. Los runs del juez y del propio asistente siguen excluidos.

Cada caso tiene una asignación fija a entrenamiento o control, conservada entre versiones del dataset. Los ajustes del dataset eligen la proporción de control solo para casos futuros (50% por defecto); todas las preguntas de prueba propias de un skill son de control, y su proporción no puede bajarse. Las comprobaciones de sugerencias miden solo casos de control; una sesión de mejora reparte de nuevo las preguntas para cada uno de sus intentos, con la proporción que tenía el dataset cuando empezó la sesión, y mide cada intento en su propia parte de control. Ambas requieren al menos cinco preguntas de control evaluables.

Se excluyen copias de preguntas de entrenamiento o evidencia mediante el texto normalizado y la identidad del run de origen, incluso si se introducen a mano o se generan. Bajo el mínimo, la sesión se detiene con `no_data` o rechaza el paso que probaría demasiado pocas, e indica cuántas preguntas añadir. El run identifica ambas partes y las copias excluidas. Las suites normales y las puertas de promoción siguen contando todos los casos.

Una sesión de mejora fija la versión del dataset, la proporción de control y las identidades de los chats fuente. Un intento posterior aprende de los resultados de entrenamiento de su propio reparto, así que una pregunta que un intento apartó puede ayudar a escribir el siguiente; ni nuevos chats, ni nuevos casos, ni un cambio de la proporción de control cambian lo que mide la sesión. Los intentos medidos con preguntas distintas se comparan por lo que cambió cada uno frente a su propia base, no por su tasa de aprobados.

Un intento posterior aprende de las respuestas que dio el propio agente - las de su borrador, de la base de la última comprobación -, nunca de la versión propuesta por un intento anterior, que el borrador no contiene. De cada intento anterior lee el veredicto y solo cuántas preguntas apartadas arregló y rompió, nunca lo que cambió el intento: cada intento aparta sus propias preguntas, sorteadas de nuevo, así que un cambio anterior pudo escribirse a partir de preguntas con las que se mide este intento.

Los criterios que movió un intento anterior se cuentan solo en las preguntas de entrenamiento de este intento; cuando su comprobación no calificó ninguna, el asistente lo sabe en vez de ver ceros. Se leen como máximo seis intentos medidos recientes.

Una decisión humana y **Retirar decisión** invalidan comparaciones dependientes y recalculan resultados guardados de suites en la misma transacción. El run, la suite, la puerta del entorno y el diálogo de promoción muestran el veredicto corregido y quién lo revisó. La auditoría registra estados y cantidades anteriores y nuevos; un cambio de veredicto envía otra notificación. Los nombres se resuelven desde la pertenencia actual a la organización, sin copiarlos a resultados retenidos.

Un resultado positivo obtenido mediante revisión permite una promoción explícita. Nunca promociona ni mueve automáticamente un entorno que sigue publicaciones, tampoco durante la conciliación periódica. La fila del entorno muestra el resultado real fallido o corregido de la guardiana y enlaza su comprobación. Un resultado previo con otras preguntas, evaluación, umbrales o versión base servida sigue visible como **Desactualizado**, con enlace al run, en lugar de **Sin comprobar**.

## Cómo se ejecuta cada caso { #what-each-case-runs-as }

Cada caso es un run normal del agent con la superficie `eval`. Se comprueba
contra los budgets antes de cada petición al modelo y se registra su coste.
Queda fuera de las cifras de uso del dashboard, que cuentan solo la producción e
informan del coste del tráfico de evals a su lado (`cost.eval_usd`), y el
historial de runs lo omite cuando se le pide (`?exclude_surface=eval`). Su
lectura individual nombra el eval run y el caso al que respondió (`eval_case`),
para un lector que pueda ver el dataset. Se ejecuta como la persona que inició
el eval, con su rol actual, y no lee ni escribe su memoria personal.

Ese rol se vuelve a leer antes de cada caso. Si quien inició el eval ha dejado
la organización, ha perdido el acceso al agent o al dataset, o se ha revocado su
clave, el run falla antes de responder otro caso.

Un agente con una [comprobación de finalización](reference/capabilities.md#completion-check)
se comprueba también en sus evals, así que el run de un caso lleva las mismas rondas
de revisión y puede registrarse como parcial.

Cada caso se ejecuta **aislado**, como describe
[Entornos](environments.md#in-an-eval): una herramienta con una conexión de
prueba en el entorno del run se ejecuta contra ella, una lectura de datos
propios de este despliegue se ejecuta en la conexión normal, y todo lo que
escribe, o lee de fuera del despliegue, no se ejecuta: la llamada y sus
argumentos se guardan como una llamada prevista, que la puntuación de
trayectoria sigue juzgando.

Eso incluye la web. **Un eval de un agent que obtiene páginas, busca en la web o
delega en el agent de otro sistema no hace nada de eso en vivo**: al modelo se le
dice que la herramienta no está disponible en un run aislado y responde sin
ella. Un caso respondido desde su grabación, más abajo, sigue recibiendo lo que
obtuvo el run original. El juez no se ve afectado: solo lee las bases de
conocimiento, los archivos de contexto y los skills que le entrega la
plataforma, y todo eso se queda dentro.

Cada intento aislado utiliza un workspace temporal para su propio run, aunque
el agent normalmente comparta archivos por conversación, usuario o agent. No
necesita una conversación ni reutiliza esos archivos persistentes. El workspace
se libera al finalizar el run.

Un caso tomado de una conversación puede responderse **desde la grabación** del
run del que salió (`from_recordings`): una llamada que coincide con la
grabación recibe el resultado grabado, y una que no coincide se retiene y se
marca como divergente. Un caso sin grabación utilizable se ejecuta aislado sin
ella. El script de un agent en modo código se ejecuta de nuevo, y cada llamada
que hace se responde desde la grabación; el caso enumera esas llamadas bajo el
script.

### Un borrador nunca cuenta como versión { #a-draft-is-never-counted-as-a-version }

Un borrador sigue el mismo camino, con dos diferencias. Primero se valida
contra el acceso de quien lo inicia - todo lo que comprobaría una publicación -,
porque un borrador nunca se validó al guardarse. Y sus runs no se atribuyen a
ninguna versión: no aparecen en el uso de una versión, y las cifras de una
versión nunca incluyen respuestas que dio su borrador.

El borrador se copia al iniciar el run, así que cada caso responde al mismo
contenido aunque alguien siga editando.

## Ejecución y cancelación { #running-and-cancelling }

Un run se ejecuta en segundo plano, como un job propio en el worker, así que
sobrevive a un reinicio de la API. Los casos se ejecutan de pocos en pocos: como
mucho `EVAL_RUN_CONCURRENCY` por run y como mucho `EVAL_ORG_CONCURRENCY` entre
todos los eval runs de una organización, para que un dataset de 500 casos no
ocupe todas las peticiones que un provider permite a la organización.

Cancelar (`POST /api/v1/eval-runs/{id}/cancel`, quien lo inició o cualquiera que
pueda editar el agent) detiene lo que no ha empezado: los casos que ya se están
ejecutando terminan y se conservan, y no empieza ningún otro. Cancelar el job de
un run en **Admin** → **System** → **Background jobs** antes de que lo tome un worker cancela
el run del mismo modo, en segundos.

Un run que su worker no puede terminar - porque pierde la base de datos a mitad,
por ejemplo - acaba `failed` en el acto, como un run de agent: sus casos en
marcha fallan, los demás se omiten, y su página dice que se detuvo por un error
y que hay que lanzarlo de nuevo. No se reanuda. Del mismo modo acaba `failed` en
el acto un run cuyo job se quedó sin tiempo o cuyo worker se apagó mientras lo
ejecutaba.

Un worker también puede morir sin avisar. El worker de un run en marcha avisa
cada `EVAL_HEARTBEAT_SECONDS` de que sigue vivo; un run cuyo worker calla y cuyos
casos no han avanzado durante `EVAL_ABANDONED_AFTER_MINUTES` se da por fallido en
un barrido que el worker ejecuta cada minuto, que además libera sus plazas. Un
worker cuyos heartbeats fallan durante ese tiempo - en una máquina demasiado
cargada para llegar a su base de datos - se da por fallido igual aunque siga
trabajando, y hay que lanzar su run de nuevo.

Un run en cola aún no tiene un worker que avise de que sigue vivo. Puede esperar
a un worker libre, o detrás de un tipo de job en pausa, mientras su job siga en
cola; el barrido lo da por fallido solo cuando no queda ningún job que lo vaya a
ejecutar. Un caso que un worker muerto dejó en marcha en un run ya terminado
falla tras el mismo `EVAL_ABANDONED_AFTER_MINUTES`. Un caso en marcha cuenta en
`EVAL_ORG_CONCURRENCY` hasta que termina, también después de cancelarse su run.

Mientras un run está en cola o en marcha, no se pueden eliminar el entorno que
nombra ni el perfil de modelo en que corre alguno de sus lados: sus casos
restantes responderían contra las conexiones de producción, o con otro modelo
que los casos anteriores.

## Resultados { #results }

El resultado presenta primero la conclusión y las respuestas para revisar. La comparación indica cuántas respuestas aprobaron antes y después. Abre una pregunta para leer la respuesta y su evaluación. **Cómo se realizó la prueba** conserva criterios, costes y detalles de ejecución; abrirlos no oculta las respuestas. El filtro y la pregunta elegida permanecen en la URL.

Cada intento conserva la respuesta, las llamadas que hizo - cada una marcada
como ejecutada, bloqueada, reproducida o divergente -, el veredicto y el motivo
de cada evaluador, su coste, sus tokens y su latencia. La respuesta y las
llamadas se copian al resultado, porque el run de un caso no tiene una
conversación donde guardar una transcripción.

Cada brazo del run se resume en dos ejes, y por etiqueta:

| Eje | Mide |
|---|---|
| Calidad | Tasa de aprobados entre los casos decididos, cada uno según cómo salió la mayoría de sus intentos; a su lado, la tasa de las primeras respuestas; cuántos quedaron sin decidir, y por qué; **Criteria passed** (`partial_credit`), la proporción media de los criterios de cada caso que cumplió su primera respuesta - seis de siete cuentan 6/7 donde la tasa de aprobados cuenta el caso como suspendido - con `criteria_passed` y `criteria_graded` |
| Eficiencia | Coste por caso aprobado, tokens por caso y latencia en p50 y p95 |

Cada intento sale de una de cuatro maneras (`state` en el intento):

- **aprobado** o **suspendido** según su calificación;
- también **suspendido** cuando el run del agent falló - una herramienta lanzó
  una excepción, su límite de pasos, un bucle, un guardrail, una petición que
  el provider rechazó -, lo que suspende una suite de inmediato, aunque los
  reintentos del caso aprueben;
- **incompleto** cuando el provider falló tras sus reintentos (un error 5xx,
  408 o 429, o ninguna respuesta), un evaluador lanzó una excepción, el run se
  canceló, se quedó sin budget o llegó al precio con el que se inició, o sus
  intentos empataron;
- calificación sin un evaluador obligatorio aplicable a algún caso: añade una comprobación, una herramienta esperada o criterios;

Ninguno de los dos últimos es nunca un aprobado; el resumen los cuenta aparte
(`incomplete`, `ungraded`).

La cabecera de un run dice «Pass rate 67% · 1 of 3 cases undecided» y llama al
resultado sin conclusión hasta que cada caso tenga veredicto. Un provider que
rechaza las credenciales se nombra como tal, y un lado cuyas respuestas fallaron
todas con el mismo error lo dice en lugar de un veredicto. Un caso en el que el
agent se cayó donde el baseline aprobó es una regresión como cualquier otra,
mostrada con su error.

Una respuesta en la que el juez falló o que omitió queda **sin
calificar**: el run lista esas puntuaciones como `ungraded_score_ids`, y
volver a calificarlas (`POST /api/v1/datasets/{id}/scores/rescore`) lee la
respuesta guardada en el intento en lugar de preguntar al agent. El veredicto
de una persona en la [cola de revisión](datasets.md#review) sustituye el
resultado de los evaluadores para ese caso, y las cifras del run lo siguen,
igual que siguen a una nueva calificación.

Un juez que busca - [Knowledge search](concepts.md#system-agent-spec) en su
pestaña Toolbox - comprueba los hechos de una respuesta contra las bases de conocimiento
del agent que la dio, y cada una de sus calificaciones lista bajo su razón lo
que encontró allí: el documento y el comienzo del pasaje. Hasta que sus runs le
den un historial, la estimación cuenta cada calificación por los pasos del
juez. Un juez empieza con temperatura 0, para que la misma respuesta se
califique igual dos veces, y su página avisa cuando se sube.

Un pasaje encontrado solo lo ve quien puede ver la respuesta y leer la base de
conocimiento de la que procede, y las credenciales que contenga se ocultan antes
de guardarlo. Un pasaje que no nombra su base de conocimiento no lo ve nadie,
porque puede proceder de la base de conocimiento personal de alguien.

Un run terminado conserva el veredicto, los recuentos y las tasas de aprobados
de su primer candidato como `outcome`, para que un listado los lea sin volver a
comparar cada run. Se vuelve a comparar cuando, desde entonces, una persona ha
decidido alguna de las puntuaciones en las que se basa, o se ha vuelto a
calificar alguna.

```text
GET /api/v1/agents/{agent_id}/eval-runs      an agent's runs, newest first; ?draft=current
GET /api/v1/datasets/{dataset_id}/eval-runs  a dataset's runs over the agents the reader may see
GET /api/v1/eval-runs/{id}                   one run, with each arm's summary and its outcome
GET /api/v1/eval-runs/{id}/cases             cases, what each expects, and every attempt;
                                             ?outcome=, ?tag=, ?arm_id=, ?case_id=
GET /api/v1/eval-runs/{id}/comparison        a candidate arm against its baseline
GET /api/v1/eval-runs/{id}/arms/{arm}/spec   the spec one side ran; needs agents:edit
```

`?draft=current` conserva los runs que probaron el borrador tal como está
ahora - el mismo spec, sea cual sea el orden en que se guardaron sus claves, con
una comprobación de sugerencias aceptadas después entre ellos -, que es lo que lee
el diálogo de publicación. `?draft=earlier` conserva los runs que probaron otro
borrador desde que se publicó la última versión - una comprobación solo cuando se
aceptó alguna de sus sugerencias: la prueba de la que el borrador se ha alejado.
Una comprobación medida contra el propio borrador no cuenta en ninguno de los dos.

Un criterio del juez puede aplicarse a todos los casos o solo a casos con alguna de las etiquetas elegidas. En **Grading**, elija las etiquetas y revise la cobertura; un caso con varias etiquetas coincidentes cuenta una vez. Los criterios que no coinciden se omiten por completo, sin suspender el caso ni dejarlo indeciso. Las notas de Review pueden convertirse en criterios para una etiqueta del caso. Cambiar el ámbito cambia la huella de evaluación; las suites guardianas lo adoptan solo al mover la fijación con autorización.

## Comparar con un baseline { #comparing-with-a-baseline }

`criterion_change` es el número de correcciones confirmadas de criterios menos los empeoramientos confirmados, dividido por todas las evaluaciones de criterios comparadas por pares. Se calcula antes de limitar los detalles de la respuesta. Si las preguntas completas no cambian y varios intentos solo mejoran criterios, Improve prefiere el mayor cambio normalizado; un empate exacto conserva el intento anterior. Las comparaciones inválidas no agregan ni devuelven cambios de criterios. Las líneas base no comparables no provocan repeticiones de confirmación de pago.

Los nombres de criterios, sus calificaciones y las atribuciones a skills requieren `runs:view`, acceso al dataset fijado para la sesión y a cada skill mencionado. Los detalles de una comprobación de skills requieren acceso a todos los datasets utilizados. Si alguna fuente está oculta o ya no existe, estos detalles se ocultan sin modificar los resultados guardados. Las notificaciones de resultados comprueban el acceso actual del destinatario antes de incluir los detalles de los criterios. Las notificaciones guardadas con criterios vuelven a comprobar estas fuentes al leer la bandeja y antes de una entrega retrasada; si falta la procedencia o se ha revocado el acceso, la notificación se oculta.

Las fuentes de skills guardadas usan ID estables: cambiar el nombre conserva su identidad, mientras que eliminarlo y reutilizar el nombre nunca restablece el acceso a pruebas antiguas. Los detalles de criterios de sesión que nombran un skill sin su ID original también se ocultan. El nombre visible opcional del skill no concede acceso: el ID original se comprueba también cuando falta su etiqueta.

Las lecturas interactivas de comparaciones permiten hasta 30 solicitudes por persona y 60 por organización por minuto, con una comparación en ejecución por organización. La consola y la API comparten estos límites. Las solicitudes excesivas o simultáneas reciben HTTP 429 con `Retry-After`; los clientes deben esperar antes de reintentar. Redis compartido coordina los workers; durante una caída se conserva un límite local por worker. Los cambios manuales de veredicto en respuestas de evaluaciones comparten el mismo presupuesto y bloqueo, después de autorizar el acceso al dataset y antes de modificar la calificación o los resultados guardados.

Leer un run lo compara de nuevo solo cuando una persona decidió una de sus calificaciones después de guardarse su veredicto, y esa comparación usa el mismo bloqueo y presupuesto. Mientras el bloqueo está ocupado, una lista de runs y el aviso del Builder sobre si se puede aceptar un cambio de modelo muestran el veredicto de cada run tal como se guardó, y leer un run por sí solo responde 429. Aceptar el cambio sigue comparando. Una comprobación sobre una suite de evaluación guarda el veredicto de la suite junto con el del run, de modo que volver a leerla no compara nada.

Los lectores necesitan `runs:view` antes de ocupar la exclusión o consumir cuota. Las comparaciones activas renuevan sus bloqueos; la caducidad de 120 segundos recupera los de procesos caídos. Un fallo de renovación en Redis se registra y mantiene el bloqueo local del worker.

Los rechazos por un comparador ocupado no consumen las cuotas de lectura por minuto. La consola pausa las consultas hasta que expire `Retry-After`.

Una comparación empareja los dos lados caso por caso según el id estable del
caso, e informa de cada caso como **regresión** (aprobaba, ahora no),
**arreglado** (no aprobaba, ahora sí), sin cambios o incompleto. Los casos que
solo respondió un lado cuentan como no comparados. También un caso cuya
entrada, historial, respuesta de referencia, contraejemplo, llamadas esperadas o
checks cambiaron entre los dos lados (`changed`): endurecer un check es un
cambio del caso, no del agent, y la página del run dice cuántos cambiaron desde
el baseline. Un cambio de sus etiquetas o de su nota no cuenta.

El baseline se elige **cuando empieza el run**, se guarda en el run como un lado
propio y nunca se vuelve a elegir: abrir el run después de la siguiente
publicación muestra la misma comparación.

**El baseline por defecto es barato**: el último run completado del mismo
dataset en la versión anterior al candidato - la versión publicada, para un
borrador. Solo cuenta un run de esa versión tal como se publicó: en su propio
modelo, sin contenido propuesto de skill ni de contexto, con todos los casos
respondidos, puntuado con la misma puntuación y ejecutado en el mismo entorno
con los mismos `from_recordings` y `live_reads`. Si no hay ninguno, el run no
tiene baseline; la estimación lo dice (`missing_baseline_version`), y el diálogo
de inicio ofrece ejecutar esa versión a su lado en su lugar. Ambos lados llevan
su fecha, su modelo y su versión del dataset, porque pueden diferir en
cualquiera de los dos últimos.

Un run puede nombrar en su lugar un **run anterior** del mismo agent sobre el
mismo dataset como baseline (`baseline_run_id`), uno que se completó: así una
[suite de evals](#suites) que comprueba la misma versión cada día ve la deriva.

### Un baseline en el mismo run { #a-baseline-in-the-same-run }

Cuando una decisión depende del resultado - una puerta de promoción, un cambio
propuesto comprobado con evals, una comparación de modelos -, el baseline se
ejecuta **en el mismo run** (`paired_baseline`, y siempre con
`purpose: "gate"`). Los providers cambian de un día a otro, y una regresión
medida frente a las respuestas de la semana pasada puede ser del provider, no
del agent.

Un brazo de baseline completado sustituye a ejecutar uno nuevo solo cuando
coinciden su versión, la versión del dataset, el modelo, la puntuación y el
juez, se ejecutó en el mismo entorno con los mismos `from_recordings` y
`live_reads`, y terminó dentro de `EVAL_BASELINE_CACHE_HOURS`. Ningún archivo de
contexto que el agente vincula puede haber cambiado desde aquel run: un archivo de
contexto se lee en vivo en cada respuesta. El run dice qué run
reutilizó. Solo se reutilizan sus primeras respuestas: a un caso que cambia se
le vuelve a preguntar en este run.

Un baseline que es el borrador del agent - aquello con lo que una sesión de
Improve mide cada intento - se empareja por la huella exacta del borrador, y solo
cuando el run anterior dejó fuera exactamente los mismos casos. Ese run puede ser
la comprobación anterior de la sesión o un run de una versión publicada cuyo spec
el borrador sigue siendo, así que una sesión iniciada desde un borrador sin editar
reutiliza el eval propio de esa versión.

Una sesión deja fuera su propia evidencia en cada comprobación, así que mientras
el borrador no cambia, el baseline responde como mucho una vez por sesión. Un
run que preguntó más casos nunca se recorta, porque las respuestas de un brazo
reutilizado se leen enteras. Un baseline reutilizado no cuesta nada en la
estimación. Un baseline publicado con casos dejados fuera nunca se reutiliza.

### Un cambio se confirma antes de contar { #a-flip-is-confirmed-before-it-counts }

Un caso que cambió se repite `EVAL_RERUNS` veces (2 por defecto) cuando ya
están las primeras respuestas. Una regresión está **confirmada** cuando cada
repetición del candidato vuelve a fallar y, con un baseline en el mismo run,
cada repetición del baseline vuelve a aprobar; si no, se informa como **no
confirmada**. Un arreglo se confirma igual.

Todo baseline se repite junto al candidato - uno que respondió aquí o uno cuyas
primeras respuestas vinieron de un run anterior -, así que ambos lados confirman
un cambio el mismo día, y una respuesta afortunada del baseline no confirma
nada. La única excepción es un baseline que es el propio candidato en un
momento anterior - el mismo spec sobre el mismo modelo, ejecutado de la misma
forma, como aquel con el que compara una suite que comprueba una versión cada
día: sus repeticiones solo volverían a ser las del candidato, así que no se
repite, y solo las repeticiones del candidato confirman la deriva.

Un caso aprueba solo cuando cumple cada criterio con el que se califica - cada
check, criterio del juez, llamada a herramienta esperada y calificación frente a
la respuesta de referencia -, así que un cambio que arregla uno de varios
criterios fallidos de un caso no cambia ningún caso. `criteria` de la
comparación indica, por criterio, en cuántos casos lo calificaron ambos lados,
cuántos aprobó cada lado con su primera respuesta, y los arreglos y roturas que
repitió cada repetición en ambos lados. Indica como máximo 200: por encima de
esa cifra, primero cada criterio que se movió y después los que fallan con más
frecuencia.

Los criterios también se cuentan por **familia**: los checks y criterios del
juez que prueban una misma cosa en todo el dataset, nombrada por el
[`family`](datasets.md#checks) de un check. Un criterio cuyo check no nombra
ninguna es una familia propia. Una familia aprueba en un caso cuando allí
aprueba cada uno de sus criterios, y `families` de la comparación indica, por
familia, los casos que calificaron ambos lados, cuántos aprobó cada lado y los
casos en los que cambió. Indica como mucho 200 familias: pasado ese número, primero
cada familia peor o mejor, luego cualquier otra que se movió y después las que más
a menudo fallan.

Una familia está **decidida** cuando sus propios casos
cambiados bastan para que una prueba exacta de McNemar diga en qué dirección se
movió; entonces cuenta cada cambio. Una familia que se movió en dos casos o más
sin estar decidida repite esos casos, y solo cuentan los cambios que repitió
cada repetición. Una familia que se movió en un solo caso no decide nada ni
manda ningún caso a volver a preguntarse. Además de los casos cuyo resultado
cambió, estos son los únicos casos que se repiten.

Un run que aparta preguntas para una sesión de Improve se juzga solo por ellas,
así que solo se repiten sus casos apartados, y sus familias se deciden en ellos.
Sus casos de entrenamiento nunca se vuelven a preguntar: el siguiente intento lee
sus primeras respuestas, y nada lee una repetición de ellos. Su límite de
repeticiones cuenta solo los casos apartados.

El veredicto de abajo sigue siendo sobre casos enteros; una
[sesión de Improve](authoring.md#the-improve-wizard) y una
[comprobación de skill](skills.md#the-rule) leen las familias cuando ningún caso
cambió.

Un run comparado con un baseline necesita al menos una repetición; un run sin
baseline puede omitirlas. Un run comparado con un run anterior al que nunca
volvió a preguntar - uno escrito antes de que los baselines se guardaran en los
runs, o uno comparado a mano con otro run - lo dice, y ninguno de sus cambios
queda confirmado.

Las repeticiones suben el listón en vez de bajarlo: un cambio solo se confirma
cuando se mantiene en cada repetición, así que más repeticiones confirman menos
cambios. Un modelo pequeño o barato que responde a un caso de forma distinta de
un intento a otro deja sus cambios sin confirmar, y el veredicto es
`no_difference` aunque la tasa de aprobados se haya movido: significa que el
modelo es inestable en esos casos, no que nada haya cambiado. Ayudan más casos
en el dataset, un modelo más estable o una `temperature` más baja en sus
[ajustes del modelo](models.md#model-settings), y revisar en la tabla los casos
no confirmados.

La página del run lo dice cuando nada se mantuvo pero tres o más casos cambiaron
una vez, o las dos tasas de aprobados distan 20 puntos o más.

La calificación puede moverse tanto como el modelo. Un juez cuyo criterio queda
justo en su umbral - una escala de 1 a 5 que aprueba desde 4, por ejemplo -
califica casi la misma respuesta de las dos maneras, así que la misma versión
puntúa distinto en los mismos casos. Una [sesión de Improve](authoring.md#the-improve-wizard)
lo lee de sus propias comprobaciones, sin una nueva llamada al modelo, y su
Resultado lo dice cuando hubo respuestas calificadas de las dos maneras al
preguntar de nuevo dentro de un intento, o la versión de hoy se movió entre
intentos en las preguntas apartadas que compartían; menos de cinco compartidas
son demasiado pocas para juzgarlo.

Usa criterios claros de sí/no, comprobaciones deterministas de formato y longitud y suficientes casos representativos. Elige explícitamente un modelo de evaluación independiente adecuado en **Evaluación** del dataset; el precio del modelo no demuestra la calidad de sus evaluaciones.

### Cuán estables son las respuestas { #how-steady-the-answers-are }

Un **run de estabilidad** mide el ruido antes de comparar nada. Pregunta cada
caso del dataset, luego vuelve a preguntar cada uno - `reruns` veces, una por
defecto - y no compara nada. El run cuenta los casos calificados como aprobados
una vez y suspendidos otra: con solo dos de ellos, o una quinta parte de los
casos preguntados, lo más probable es que una comparación en este dataset no
muestre nada, porque las respuestas o su calificación se mueven solas. Solo
cuenta un caso con una primera respuesta calificada y una repetición calificada.

Antes de que empiece una [sesión de Improve](authoring.md#the-improve-wizard), la
prueba de cómo responde hoy el agent es un run de estabilidad del borrador que
hace cada pregunta dos veces: por defecto con un dataset de menos de 40
preguntas, y a petición con uno mayor, porque duplica el coste. Cuando encuentra
inestables las respuestas, la pantalla de inicio dice que lo más probable es que
la sesión no muestre nada, con un enlace a los criterios de calificación y al
Grading model. El último run así del borrador se vuelve a mostrar después de
recargar la página.

A través de la API es `stability: true` en un run del borrador o de una versión,
sin `paired_baseline` ni `baseline_run_id`; su lectura tiene `purpose`
`stability` y `stability` con `asked`, `unstable` y `noisy`.

### Qué dice el veredicto { #what-the-verdict-says }

El veredicto se basa solo en los cambios confirmados. Una regresión confirmada
hace al candidato `worse` - un caso que rompe cada vez es razón suficiente para
no publicar -, solo arreglos confirmados lo hacen `better`, ambos lo hacen
`mixed`, y ningún cambio confirmado en absoluto es `no_difference`. Cada cambio
nombra la pregunta del caso.

Por separado, una prueba exacta de McNemar sobre los cambios confirmados da
`overall`: `worse` o `better` cuando distingue los dos lados al nivel
`EVAL_SIGNIFICANCE`, y null cuando hay demasiado pocos cambios, como ocurre en
la mayoría de los datasets pequeños.

La tasa de aprobados cuenta cada caso por la mayoría de sus intentos
decididos - solo su primera respuesta cuando no se repitió, y el veredicto de
una persona sobre esa respuesta por encima de ambos -, así que coincide con los
cambios confirmados. La tasa propia de las primeras respuestas se conserva a su lado
como `first_pass_rate`.

### Otro juez invalida la comparación { #a-different-judge-invalidates-the-comparison }

Cada puntuación registra el [juez que la puso](datasets.md#judge): su modelo, su
versión, una huella de la rúbrica y la versión del propio prompt del juez.
Cuando los dos lados se puntuaron con ajustes de puntuación distintos, o los
calificó otro juez, modelo, rúbrica o prompt, la comparación es `invalid` y no
da veredicto: ahí un cambio dice algo de la calificación, no del agent. Un
baseline calificado con un prompt del juez anterior lo dice, y no se reutiliza
como baseline en caché.

Un run cuyo juez cambió mientras se calificaban sus casos también es `invalid`:
un caso cuyos intentos llevan calificaciones de dos jueces se decide por el que
calificó más de ellos.

### Dos ejes, primero la calidad { #two-axes-quality-first }

El veredicto trata de la calidad. La eficiencia se informa a su lado y nunca se
mezcla con ella: el coste por caso aprobado, los tokens y la latencia son cada
uno `better`, `worse` o `unchanged`, y un cambio dentro de
`EVAL_EFFICIENCY_TOLERANCE` cuenta como sin cambios.

## Comparar modelos { #comparing-models }

Indicar varios `model_profile_ids` ejecuta el candidato una vez por modelo en
el mismo run, cada uno como un brazo propio. Cada brazo muestra su tasa de
aprobados, su coste y su latencia en paralelo. Con un baseline en el mismo run,
el baseline se ejecuta en el primer modelo indicado y cada brazo se compara con
él.

## Suites { #suites }

Una **suite** es un eval run que nadie tiene que acordarse de iniciar. Nombra el
agent, el dataset, el entorno cuya versión comprueba y un umbral que debe
cumplir cada resultado, y se ejecuta sola. La tarjeta **Suites** está debajo de
los runs en la pestaña Evals de un agent: el dataset de cada suite, cuándo se
ejecuta, su umbral y cómo le fue la última vez. Al abrir una se listan todos sus
resultados, por qué no pasaron, los casos que se rompieron y un enlace al eval
run detrás; la página de ese run nombra la suite que lo inició.

La lista y los detalles de las suites muestran el correo del propietario
solo a quienes tienen `members:view`. Los demás lectores siguen viendo las
suites a las que tienen acceso, con el valor `null` en `owner_email`.

### Cuándo se ejecuta una suite { #when-a-suite-runs }

Cualquier combinación de:

- **Con un horario** - una expresión cron leída en el reloj de una zona
  horaria, así que `0 6 * * *` en `Europe/Madrid` son las seis en Madrid a
  ambos lados de un cambio de hora. Comprueba la versión que sirve su entorno:
  la versión de producción comprobada cada día detecta cuándo cambia el modelo
  del proveedor o una base de conocimiento por debajo. Una ejecución perdida
  mientras el worker estaba caído se hace una vez.
- **Al publicar** - cada versión nueva, con la versión anterior ejecutada al
  lado en el mismo eval run.
- **Al promocionar** - una versión promocionada al entorno de la suite (el
  predeterminado cuando no nombra ninguno), medida frente a la versión a la que
  sustituyó.
- **Cuando cambia una dependencia** - se edita un skill o un archivo de contexto
  que enlaza la versión comprobada, o se añade, se vuelve a procesar o se borra
  un documento de una base de conocimiento que consulta. Los especialistas que
  define la versión cuentan como la versión. Una ráfaga de cambios es una
  ejecución, que toca `EVAL_SUITE_DEPENDENCY_DEBOUNCE_SECONDS` después del
  primero. Un perfil de modelo no se puede cambiar en su sitio - apuntar un
  agent a otro es una publicación - y un proveedor que cambia el modelo detrás
  es lo que detecta el horario.
- **Ejecutar ahora** - a mano, como quien lo pulsa.

Un run programado solo comprueba algo nuevo cuando la versión o lo que lee
cambió desde el último run de la suite. Por eso cada suite registra cuándo
ocurrió eso por última vez - una publicación o una promoción que mueve la
versión que comprueba, o un cambio en una dependencia que esa versión lee, se
ejecute o no la suite con ese cambio - y cada resultado programado registra si
siguió a un cambio así. La limpieza sugiere **Run on change only** para una
suite cuyos runs programados casi nunca siguieron a ninguno; vea
[Limpieza](governance.md#housekeeping). Los resultados de la suite muestran
cuántos de sus runs programados en 30 días siguieron a un cambio.

Una suite que espera comprobar una versión absorbe el siguiente disparador para
esa misma versión, así que una publicación seguida de la promoción de esa
versión es una sola ejecución. Una suite ejecuta un eval run a la vez; un
cambio que llega mientras tanto espera al siguiente. Una suite en pausa no se
ejecuta, ni por un disparador ni a mano. Archivar su agent también la pausa, y
restaurar el agent la deja en pausa hasta que alguien la reanude (consulta
[Archivar un agent](concepts.md#archiving-an-agent)).

Una suite que **guarda un entorno** también se ejecuta antes de una promoción a
él - en la versión a punto de promocionarse, al lado de la que el entorno sirve -
y la promoción espera a que pase; véase
[Guardar una promoción con evals](environments.md#guarding-a-promotion-with-evals).
Sus resultados se leen *Antes de la promoción* (`gate`). Una suite que guarda un
entorno queda fijada a la versión del dataset y al scoring que tenía cuando se
convirtió en guardiana, así que editar el dataset no cambia lo que comprueba
hasta que se mueve la fijación. No se puede borrar hasta quitarla de allí.

### Qué debe cumplir un resultado { #what-a-result-must-meet }

Sin una tasa mínima de aprobación ni un resultado anterior comparable, una primera medición completa indica **Base de comparación establecida**, aunque fallen todos los casos. Sirve de referencia para comparaciones posteriores y no cuenta como aprobada: no abre la puerta de promoción ni mueve un entorno que sigue las publicaciones. Define un mínimo para exigir un nivel absoluto de calidad. La actualización reclasifica los aprobados anteriores sin ninguno de esos criterios; el operador debe revisar los entornos ya promovidos.

Un resultado **no pasa** cuando más casos de los que la suite permite se rompen
de forma reproducible frente al baseline - ninguno por defecto, así que una
regresión confirmada lo suspende - o cuando la tasa de aprobados, cada caso
contado por la mayoría de sus intentos, cae por debajo del mínimo de la suite.
La dirección de la prueba de McNemar se muestra al lado y nunca decide. Dos
límites opcionales comprueban la eficiencia: la subida del coste por caso
aprobado y de la latencia p95 frente al baseline; vacíos, no comprueban nada.

Un resultado cuya comparación es
[no válida](#a-different-judge-invalidates-the-comparison), o con algún caso
incompleto o sin calificar, queda **sin conclusión** - nunca aprobado - salvo
que algo haya fallado claramente: una regresión confirmada, o un mínimo que la
tasa de aprobados no alcanza aunque aprobara cada caso sin decidir. Nombra los
casos que quedaron sin decidir.

Un bloqueo del guardrail se evalúa como una negativa con su motivo registrado; el contenido retenido por un guardrail de salida no se evalúa. Esperar una aprobación o respuesta humana, una cancelación y un run sin terminar dejan el caso incompleto. Un run fallido, un bucle detenido o un límite de pasos cuentan como fallo. El contador registra las primeras respuestas independientemente de la mayoría de intentos: cualquier fallo de este tipo suspende la suite aunque las repeticiones aprueben o empaten.

Un caso aislado nunca espera a una persona: una aprobación o una pregunta que llegue al final de un paso, en el agent o en cualquier delegado, se resuelve dentro del run: la aprobación se rechaza con las palabras que usa el guardián de aislamiento, la pregunta recibe el aviso de que nadie puede responderla, y la respuesta se evalúa con ese resultado incluido.

Un guardián fija la publicación del juez junto con el dataset y la evaluación. Volver a publicar el juez no cambia sus runs ni su reevaluación. Mover la fijación requiere `promotions:override` y registra la versión anterior y la nueva en `agent.environment_guards_changed`. Si falta el juez fijado, la evaluación queda incompleta; nunca se elige automáticamente una nueva publicación. Tras actualizar, los runs antiguos sin fijación registrada del juez no abren una puerta.

Para una suite sin guardián, volver a publicar el juez cambia la evaluación: la siguiente comparación queda una vez sin conclusión y se avisa al propietario. Una tasa de aprobados por debajo del mínimo suspende el resultado
sea cual sea su comparación: el mínimo no necesita baseline. Un resultado cuyo
eval run se canceló también queda sin conclusión, y lo dice; uno cuyo run falló
es un error.

La estimación incluye la calificación con modelo siempre que el dataset la requiera, al precio del modelo elegido en Grading. Ningún interruptor organizacional desactiva ese calificador.

Las
ejecuciones por horario y por dependencia se comparan con la última ejecución
aprobada de la suite sobre la misma versión - el último estado que se sabe
bueno, así que un caso que se rompió sigue roto hasta que alguien lo arregla -
y así miden la deriva; una publicación o una promoción ejecutan su baseline en
el mismo run. Tras un resultado que no se pudo comparar con esa ejecución -
porque la puntuación cambió desde entonces -, la siguiente ejecuta a su lado la
versión anterior, puntuada como se puntúa ahora, para que pueda volver a aprobar
y ser la ejecución con la que se comparan las siguientes.

Cuando ejecutar ambos superaría el `max_run_usd` de la suite, pero el candidato
por sí solo no, el candidato se ejecuta sin la versión anterior a su lado:
contra la última ejecución comparable de esa versión si queda alguna y, si no,
se mide con sus propios números. Cuando nada es comparable, el resultado dice
«Not compared: running the earlier version too would exceed the suite's cost
cap.», y un resultado aprobado que lo dice avisa al propietario de la suite.

Una [comprobación de las sugerencias del asistente de autoría](authoring.md#check-with-evals)
ejecutada en una suite se mide con el mismo umbral, pero no es un resultado de la
suite: no está en su historial y no avisa a nadie.

### Como quién se ejecuta y a quién se avisa { #who-it-runs-as-and-who-is-told }

Una suite se ejecuta como quien la guardó por última vez - su
**propietario** - con la autoridad que tenga cuando empieza el run. Nadie mira
cómo arranca una ejecución programada, así que guardar una suite es aceptar su
gasto, y el formulario muestra antes el precio de una ejecución y de un mes de
horario. Otra persona que cambie la suite pasa a ser su propietaria. Una suite
cuyo propietario deja la organización, o ya no puede ejecutarla, queda en pausa
con el motivo, igual que una cuyo entorno se elimina, ya en pausa o no, en lugar
de comprobar en silencio otra versión. Se reanuda solo cuando alguien vuelve a
elegirle un entorno.

Al propietario se le avisa cuando un resultado no pasa, queda sin conclusión o
no se ejecuta - una vez por serie de esos resultados sobre una versión, con los
casos que se rompieron o quedaron sin puntuar - en el centro de notificaciones y por correo si lo tiene activado.
Slack todavía no es un canal de notificaciones.

## Ajustes { #settings }

| Ajuste | Por defecto | Qué decide |
|---|---|---|
| `EVAL_RUN_CONCURRENCY` | `3` | Casos que un run ejecuta a la vez |
| `EVAL_ORG_CONCURRENCY` | `6` | Casos que una organización ejecuta a la vez, entre todos sus runs |
| `EVAL_RERUNS` | `2` | Repeticiones de un caso que cambió; un run puede pedir de 0 a 5 |
| `EVAL_BASELINE_CACHE_HOURS` | `24` | Qué antigüedad puede tener un baseline coincidente para reutilizarse |
| `EVAL_SIGNIFICANCE` | `0.05` | El nivel por debajo del cual los cambios confirmados son un veredicto |
| `EVAL_EFFICIENCY_TOLERANCE` | `0.05` | Un cambio relativo de coste, tokens o latencia que cuenta como ninguno |
| `EVAL_FALLBACK_INPUT_TOKENS` | `2000` | Los tokens de entrada con los que se calcula el precio de una petición en un modelo sin historial |
| `EVAL_FALLBACK_OUTPUT_TOKENS` | `400` | Los tokens de salida con los que se calcula el precio de una petición en un modelo sin historial |
| `EVAL_FALLBACK_TOOL_ROUNDS` | `2` | Cuántas peticiones más allá de una necesita la respuesta de un agent con herramientas en un modelo sin historial |
| `EVAL_FALLBACK_CASE_COST_USD` | `0.05` | La estimación por caso en un modelo sin historial ni precio conocido |
| `EVAL_ESTIMATE_SAMPLE` | `50` | Cuántos runs recientes promedia la estimación |
| `EVAL_ABANDONED_AFTER_MINUTES` | `10` | Cuánto puede estar parado un run en marcha, con su worker callado, antes de que el barrido lo dé por fallido |
| `EVAL_HEARTBEAT_SECONDS` | `60` | Cada cuánto avisa un run que trabaja de que sigue vivo |
| `EVAL_SUITE_DEPENDENCY_DEBOUNCE_SECONDS` | `600` | Cuánto espera una suite tras cambiar un skill, un archivo de contexto o una base de conocimiento, para que una ráfaga de cambios sea una ejecución |

## Acceso { #access }

Iniciar un run - o preguntar cuánto costaría - requiere primero `runs:view`: un
run se paga, y quien no podría leerlo ni cancelarlo no puede iniciarlo, tenga
los grants que tenga. Donde la consola le ofrecería un control de inicio, se lo
muestra desactivado y le dice por qué. Cada forma de iniciar uno pide lo mismo:
Run evals, una suite, Test draft y el Comprobar con evals del asistente.

Un inicio requiere luego `datasets:run` en el dataset y `agents:run` en el
agent, cada uno resuelto con los grants del recurso. Ejecutar el borrador
requiere además `agents:edit` en el agent, porque el borrador es el trabajo en
curso de los editores. El juez, cuando puntúa el dataset, requiere lo que dice
la [puntuación](datasets.md#scoring).

Leer un run requiere `runs:view` y que el lector pueda ver tanto el agent como
el dataset: un run sobre un dataset que el lector no puede abrir no se lista, y
pedirlo por id responde `404`, igual que un run de otra organización. Los runs
de un dataset requieren además `datasets:view` sobre él, y solo listan los
agents que el lector puede ver.

Decidir sobre una de las respuestas de un run, o volver a calificarla, requiere
`runs:view` y acceso al agent que respondió además del permiso propio del
dataset: `datasets:edit` para decidir, `datasets:run` para calificar. Cualquiera
de las dos cambia el veredicto del run y lo construido sobre él: el gate de una
suite, una sesión de mejora, una comprobación de skill. Un grant sobre el
dataset por sí solo no las abre.

Crear, cambiar, pausar o ejecutar una suite requiere `agents:edit` y
`agents:run` en el agent, `datasets:run` en el dataset y `runs:view`, y una
persona que haya iniciado
sesión como ella misma: una suite gasta como quien la guarda, así que no puede
hacerlo ni una clave de API ni un administrador que actúe en nombre de otro.
Leer las suites de un agent requiere `runs:view` y el agent; las preguntas de
los casos que nombra un resultado solo las ve quien puede abrir el dataset.

## Qué conserva un run { #what-a-run-keeps }

Un resultado contiene la respuesta del agent y los argumentos de cada llamada
que hizo, así que puede contener datos personales del caso que respondió y de
la grabación desde la que se respondió. Se borra con su run, y un run con su
agent o su dataset; borrar la conversación de la que se tomó un caso no borra
los resultados ya producidos a partir de él. [Protección de
datos](data-protection.md) lo enumera junto a los demás almacenes.

Los secretos reconocidos en respuestas guardadas, llamadas a herramientas y errores se sustituyen por los mismos marcadores que en Review y los casos del dataset. La evaluación inicial usa la respuesta original en memoria antes de guardarla; una nueva evaluación usa los datos guardados con los secretos eliminados. La actualización también limpia los resultados existentes; revertir la migración no restaura los secretos eliminados.
