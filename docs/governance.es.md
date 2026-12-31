---
source_sha: "d76f08b2c3ff"
---

# Governance { #governance }

Budgets, aprobaciones, alertas y el registro de auditoría. Las cuatro cosas que
convierten una plataforma de agents en algo detrás de lo que puedes poner una
tarjeta de crédito.

Todas se aplican igual en cada superficie, porque cada superficie pasa por un
único runner.

La más reciente de esas superficies es un **trigger**: un agent que se ejecuta a
sí mismo según un horario o ante un evento entrante — una issue de GitHub, un
correo recibido (mira [Conceptos](concepts.md#trigger)).

Usa el mismo registro de gasto, cola de aprobaciones y auditoría. La
[revisión de acceso de la rutina](#routine-access) decide qué llamadas requieren
aprobación: una rutina puede hacer que una herramienta pregunte o desactivarla, nunca
liberar una aprobación que exige su agent.

El trabajo desatendido también define el resultado de un **rechazo**:

- Un run disparado que el budget detiene termina en `budget_exceeded` y **espera
  al siguiente disparo** en lugar de reintentarse.
- Un run disparado que quien lo creó ya no puede hacer — porque dejó la
  organización, o perdió su grant sobre el agent — **desactiva el trigger** y
  escribe una entrada de auditoría diciendo por qué.
- Un run disparado que falla en el modelo mismo — una caída del provider, una
  clave revocada — se registra como `failed` y se deja para el siguiente disparo,
  en vez de hacer que el heartbeat reintente contra el mismo muro. El
  `last_run_id` del trigger se queda apuntando a él, para que su historial siga
  siendo honesto.

Un rechazo que un heartbeat reintentara cada minuto sería una factura, o una
alerta, que no para nunca.

!!! warning "Lo que no se traga es un fallo que nunca llegó a ser un registro"

    Si el run alcanzó un estado terminal pero la escritura que lo registraba no
    hizo commit — una transcripción o una escritura del estado de la conversación
    que lanzó una excepción después de tener ya la respuesta —, el disparo **hace
    fallar el flow** en lugar de informar de un éxito. El run a medio escribir se
    revierte en vez de quedar confirmado como completo sin nada detrás.

Un trigger de evento añade un rechazo más en su borde: un webhook cuya firma no se
verifica contra el secreto propio del trigger es un 403 que nunca llega al runner.

Las rutinas de GitHub muestran un filtro de autores al crear o editar triggers
de issues, pull requests y comentarios. **Repository members (default)** admite
`OWNER`, `MEMBER` y `COLLABORATOR`; **Members and contributors** añade
`CONTRIBUTOR`. **Anyone** incluye a quienes contribuyen por primera vez y a otros
usuarios que reportan problemas. Son asociaciones de autores de GitHub, no roles
de organización de AgenticOS. Los bots y el login conectado excluido explícitamente
siguen bloqueados con cualquier opción. El filtro no se aplica a pushes, runs de
workflow ni releases. Las rutinas existentes conservan su política; una
configuración sin `authors` sigue significando `members`.

En el historial de la rutina, su propietario autenticado puede ver **Latest filtered
GitHub event**: cuándo un webhook verificado fue rechazado por un filtro, el motivo
y la política de autores al recibirlo. Tanto los webhooks individuales como las
entregas de GitHub App registran este diagnóstico. Solo se conserva la última
muestra, actualizada como máximo una vez por minuto por rutina según el reloj de
la base de datos. No se guardan el payload, el texto del autor ni secretos, ni se
crea un run o se consume la cuota de admisión de runs.

La ausencia de diagnóstico indica que no se ha registrado un rechazo; no confirma la
entrega de un webhook. Las respuestas públicas de los webhooks no cambian.

## Entrega de rutinas { #routine-delivery }

Las rutinas nuevas guardan por defecto todas las ejecuciones en un historial compartido de solo lectura. Su creador puede bifurcar una respuesta a un chat privado para continuar. Como alternativa, cada ejecución puede tener su propio chat privado editable. La tarjeta conserva las acciones de editar, pausar y eliminar. Routines muestra todas las ejecuciones con enlaces a sus chats y detalles.

Las ejecuciones admitidas antes de la actualización de modos de chat conservan su contrato de entrega anterior. Solo estas ejecuciones antiguas copian una respuesta terminada al destino previamente elegido, tras comprobar de nuevo la membresía activa y el permiso actual de escritura. Si falta el destino, la respuesta permanece en el registro. Un fallo de entrega no deshace la ejecución terminada ni vuelve a ejecutar el agente.

El aviso de finalización enlaza el chat solo tras una entrega correcta.

`last_delivery_status` distingue entrega, solo registro, ausencia de respuesta y ejecución incompleta; los registros históricos siguen sin estado conocido hasta otra ejecución. La migración `0265_trigger_delivery_status.py` añade este estado sin inferir éxitos anteriores.

Para una rutina creada en un chat privado de una aplicación de chat que abre un chat nuevo para cada ejecución (`chat_mode=per_run`), el estado es `pending` hasta que el bot publica la respuesta, y después `delivered` o `unavailable` con un aviso al propietario. La migración `0363_trigger_delivery_pending.py` añade `pending`; su reversión lee `pending` como `delivered`. Consulte [Respuestas de rutinas en un chat privado](channels.md#routine-answers-in-a-private-chat).

Define `ends_at` con un desplazamiento UTC para el trabajo con duración limitada y
`monthly_budget_usd` para un límite mensual más estricto. La herramienta MCP de
actualización permite quitar ambos ajustes. Una clave API ordinaria no puede
autorizar a una rutina a usar las cuentas personales de quien la emitió. Tampoco conceden esa autoridad los runs en segundo plano, las suplantaciones ni los turnos grupales o públicos reanudados.

Cuando otra persona publica, revierte o promueve una versión, **Act as creator** se desactiva en las rutinas a las que llega esa versión: las de un entorno al que pasa, incluido uno protegido que pasa cuando sus comprobaciones se superan, y las que no indican entorno cuando mueve el predeterminado. Esa rutina espera la revisión de su propietario. Una rutina fijada a una versión, o en un entorno al que la versión no llega, sigue ejecutando lo que su creador aprobó.

Los barridos de cada minuto procesan los vencimientos independientemente de la siguiente activación, incluso para rutinas y seguimientos pausados. Desactivan el trabajo activo, resuelven sus bloqueos pendientes y cancelan las notificaciones aún no enviadas sin llamar a un modelo. Tras reiniciarse, el worker recupera los vencimientos; la limpieza puede esperar a un worker o a otro lote, mientras las comprobaciones previas a herramientas y entregas rechazan de inmediato el trabajo vencido.

La migración `0269_routine_end_cleanup.py` añade una marca del vencimiento procesado e índices parciales de finales pendientes. No crea rutinas, permisos ni hallazgos de reemplazo. Cambiar el final reactiva la limpieza; repetir el barrido no repite los efectos ya resueltos. El downgrade elimina solo estos datos auxiliares, conservando el final configurado y la identidad de la rutina.

Una conexión MCP observada también registra su generación de autorización. Completar un nuevo consentimiento OAuth o sustituir explícitamente el token o la dirección invalida el consentimiento de origen anterior aunque siga igual el ID de conexión. La renovación normal del token, las etiquetas y los cambios de cuenta predeterminada no reemplazan esta identidad. Un origen revisado sirve para ejecuciones posteriores; una ejecución antigua pausada no puede tomar prestado el nuevo consentimiento.

Tras la migración `0270_mcp_authorization_generation.py`, revisa explícitamente los orígenes de los seguimientos existentes (`review_sources=true`). Las políticas antiguas siguen siendo legibles, pero no adivinan la cuenta de una autorización histórica. No se leen credenciales del proveedor para resolver cuentas fuera de la generación admitida. Drena los workers antiguos y actualiza API y workers juntos. Pausa los seguimientos antes del downgrade; reanúdalos solo con código que compruebe la generación y orígenes revisados. Sustituir credenciales borra la lista de herramientas anterior hasta la siguiente comprobación correcta.

Las ejecuciones de rutinas conservan las cuentas MCP y los alias de herramientas admitidos para esa ejecución. Al reanudar una llamada se reutilizan esos alias: renombrar una cuenta o cambiar la predeterminada no redirige una aprobación existente. Los delegados permanecen dentro de las cuentas admitidas. Antes de llamar se comprueban de nuevo propietario, dirección, generación de autorización y herramientas permitidas; las cuentas nuevas o modificadas se filtran antes de resolver credenciales.

Una rutina pausada sin este estado de admisión no puede continuar llamadas MCP de cuentas gestionadas. Inicia una ejecución nueva tras revisar su acceso. No cambian los valores del agente interactivo ni las políticas explícitas de aprobación; el ajuste de una rutina para las herramientas de cada cuenta forma parte de la misma [revisión de acceso](#routine-access).

La política de versiones permite seguir la versión publicada predeterminada o fijar una versión inmutable. Una publicación no cambia la versión fijada. Elimina la fijación para volver a seguir la predeterminada. Un entorno con nombre y una versión fijada se excluyen mutuamente; siguen vigentes los permisos, presupuestos y aprobaciones actuales.

El formulario de la rutina permite definir o quitar su fecha de fin. La fecha usa la zona horaria del dispositivo indicada junto al campo, independientemente de la zona del cron, y se envía a la API como un instante con desplazamiento UTC. Editar otro campo conserva el fin existente.

Una rutina vuelve a comprobar su creador, membresía activa, rol y permisos de ejecución antes de cada herramienta, también en delegaciones y después de una aprobación. Pausar, borrar, caducar, retirar el consentimiento personal o cambiar esa autoridad impide las siguientes llamadas. La comprobación no revierte efectos ya enviados a servicios externos. La migración `0260_routine_run_origin` conserva el origen tras borrar la rutina; los horarios antiguos aparcados cuyo origen ya se perdió se rechazan en lugar de usar la autoridad de quien aprueba.

El servidor MCP integrado de AgenticOS requiere **Ejecutar como yo**, también cuando lo vincula un delegado publicado. Sin una identidad de persona, la revisión de acceso y la creación de la rutina rechazan esta configuración con una explicación concreta. Active la opción o quite la vinculación de plataforma del agente y sus delegados. La plataforma nunca adopta automáticamente la identidad del creador.

El historial de la rutina también muestra intentos bloqueados o fallidos anteriores a un run del agente. Cada uno incluye la hora, la etapa y una indicación para solucionarlo. No generan cargos de modelo ni contienen prompts, errores del proveedor o credenciales. Los registros permanecen hasta eliminar la rutina o la organización; un fallo en la entrega de notificaciones no los elimina. El job fire-trigger guarda un resultado separado bloqueado o fallido. Completar el job de la cola no significa que el agente se haya ejecutado correctamente.

La lista de rutinas indica además, antes de la siguiente activación, si se ejecutaría. Cada rutina consulta las mismas comprobaciones que hace un disparo, evaluadas como su creador y sin efectos secundarios: la membresía activa del creador y su permiso para ejecutar el agent, una versión ejecutable, la revisión de acceso, si una rutina que confía en su agent todavía puede hacerlo, la fecha de fin, el budget mensual, un run anterior en espera de aprobación o de respuesta, y las herramientas que la rutina hace preguntar.

Una rutina que no iniciaría un run aparece con borde rojo; una con acciones que necesitarían aprobación si se usan, en ámbar; una rutina en pausa aparece atenuada y sigue indicando qué encontraría al reanudarla. Cada línea nombra el motivo y ofrece a su creador el control para resolverlo. Mientras la comprobación está pendiente o no hay un resultado disponible, un mensaje neutral lo indica sin dar a entender que la rutina está lista. Una comprobación fallida se puede reintentar; Ejecutar ahora sigue realizando sus propias comprobaciones de admisión.

La tarjeta Routines del panel coloca primero una rutina que no se ejecutaría y nombra el motivo en su estado. `POST /triggers/readiness` devuelve los mismos motivos como códigos acotados para hasta 100 rutinas a la vez, omite las que quien llama no puede ver y no nombra fuentes, cuentas ni credenciales. Las comprobaciones que solo un proveedor puede responder durante el run no se predicen; sus rechazos quedan en el historial descrito arriba.

Solo puede haber una comprobación de preparación activa por persona dentro de una organización. Una segunda pestaña espera o reintenta en vez de iniciar comprobaciones exhaustivas en paralelo. Los cambios en los recursos de origen actualizan la preparación visible. Un run principal que espera a una persona se encuentra en el historial de la rutina incluso si el worker se detuvo antes de vincularlo como último run. Durante una caída de Redis, este límite de concurrencia se aplica por proceso de API.

## Budgets { #budgets }

!!! abstract "Tres niveles, y no son variaciones de un mismo número"

    El tope de un agent medido contra el total de la organización lo agotan los
    runs de sus vecinos; el de la organización medido contra un solo agent no es
    techo alguno. Mira [por qué no se pueden fundir](#why-they-cannot-be-collapsed).

| Nivel | Se fija en | Mide | Lo sube |
| --- | --- | --- | --- |
| **Agent, mensual** | el spec del agent | los runs de ese mismo agent | quien pueda editar el agent |
| **Departamento, mensual** | los ajustes del departamento | los runs que iniciaron sus miembros, en cualquier agent | quien tenga `members:manage` y `budgets:manage` |
| **Organización, mensual** | los ajustes de la organización | cada run _y_ cada ingesta de la organización | quien tenga `budgets:manage` |

Cada tope mensual cuenta el coste entero de un run en el mes en que empezó, igual que
los informes de gasto. Un run que cruza el límite de un mes - aparcado en una
aprobación la última tarde y aprobado el día uno - aparece entero en el mes anterior,
y al reanudarse se compara con el gasto de ese mes, no con el del nuevo.

Una **organización nueva empieza con el techo de la organización ya puesto** — el
`DEFAULT_ORG_MONTHLY_BUDGET_USD` del deployment ([configuración](configuration.md),
$100 de serie) —, así que un tenant recién creado no está a un agent desbocado de
una factura sorpresa. A partir de ahí es un tope corriente: editable en la fila de
la organización, y aplicado exactamente igual que uno puesto a mano. Un deployment
que prefiera arrancar sin tope deja ese ajuste vacío; en cualquier caso, el tope de
una organización existente nunca se cambia por ello.

### Por qué no se pueden fundir { #why-they-cannot-be-collapsed }

Antes lo estaban, con `min()`, y el resultado era erróneo. El tope de un agent
medido contra el total de la organización lo agotan los runs de sus vecinos, que
es precisamente lo que hace que no sea un tope. El tope de una organización medido
contra el gasto de un solo agent no ataría nunca.

Así que cada tope mide su propia magnitud, y la consulta viaja con el límite. Un
agent de $5 bajo un techo de $50 ata ahora cuando _él_ ha gastado $5, y el rechazo
nombra el tope que de verdad ató en vez de deducirlo de cuál de los dos números era
menor.

Un agent sigue sin poder aflojar el techo de la organización: la entrada de la
organización está presente con su propio número pida lo que pida el spec, y el
gasto de un agent forma parte del de la organización — así que un agent de $100
bajo una organización de $10 se detiene en $10.

Ambos topes se leen donde está su gasto: el de la organización en su propia fila
(`GET /orgs/{org_id}`), y el de cada agent como `budget_monthly_usd` en el listado
de agents — el número de la versión _publicada_, ya que es la que aplica el runner,
no lo que prometa el borrador en este momento. La tarjeta de margen del dashboard
cruza estos datos con `GET /spend`, de modo que se puede ver un tope acercándose
antes de que `budget_exceeded` empiece a aparecer en el historial de runs.

Ese número publicado se aplica a todos los runs del agent, también a un run de una
versión anterior: una rutina, un entorno o un paso de workflow fijados a ella,
o un run reanudado en la versión en la que quedó aparcado. Fijar una versión decide
cómo se comporta el agent, no cuánto puede gastar.

### El tope de un departamento { #a-departments-cap }

Un [departamento](departments.md#a-departments-budget) puede llevar su propio
tope mensual. Se sitúa entre los otros dos: un run se comprueba contra el tope
del agent, luego contra cada departamento con tope de la persona que lo inició y
por último contra el de la organización. Cada departamento mide el mes de sus
propios miembros, así que a una persona de Finanzas y Ventas la detiene el que
se agote primero, y el rechazo lo nombra - _Sales department monthly budget
exhausted_.

El responsable del departamento y los administradores reciben un aviso cuando
supera el 80% de su mes, y otro cuando su tope detiene un run. Un run que no
inició nadie - una programación, un visitante en un canal - no pertenece a
ningún departamento y no se cuenta.

### Un cortacircuitos por hora { #hourly-breaker }

Un agent con tope mensual tiene también uno por hora para el trabajo que nadie
sigue: sus rutinas, watches, disparadores de eventos, programaciones y celdas de
tabla. Cuando el agent ha gastado en la hora en curso su `budget.hourly_percent`
del mes - 10 % salvo que la spec diga otra cosa, es decir 10 USD por hora con
100 USD al mes -, esas ejecuciones se detienen con _Agent hourly budget exhausted_
hasta que acaba la hora, y el siguiente disparo vuelve a ejecutarse.

El
propietario y quien nombre la alerta de budget del agent lo saben una vez en esa
hora, no una vez por ejecución rechazada. No detiene los chats, los canales, la
API ni los pasos de workflow; todo gasto cuenta igualmente. La parte se ajusta en
**Parte horaria del presupuesto mensual** del Builder.

La hora cuenta lo gastado en ella. Una ejecución que esperó una decisión mientras
cambiaba la hora lleva su coste anterior a su propio límite y a los mensuales,
pero no a la nueva hora.

### Se aplica antes de la petición { #enforcement-is-before-the-request }

!!! danger "Antes, no después"

    Comprobarlo después significa que la petición que rompió el budget ya estaba
    pagada — y un bucle puede pasarse por una llamada cara cada vez.

!!! important "Un run fallido registra igualmente lo que gastó"

    Un budget que ignora los fallos no es un budget. La contabilidad ocurre en un
    bloque `finally` en cada superficie, y el commit es explícito en lugar de
    dejarse al contexto de sesión — que revierte ante cualquier excepción y no se
    alcanza en absoluto si hay una cancelación.

!!! important "Una línea base es lo que han gastado los _demás_ runs"

    Ambas consultas dejan fuera la fila del propio run que pregunta. Un run
    reanudado conserva su fila, y para entonces `finish_run` ya ha confirmado lo
    que gastó — mientras el ledger se vuelve a sembrar con la misma cifra, cosa
    que tiene que pasar, o terminar la continuación sobrescribiría el coste con lo
    que costó solo la continuación. Contado en ambos sitios, un agent con tope de
    $10 que había gastado $6 y se aparcó volvió con `6 + 6 = 12` en su primera
    petición al modelo y fue rechazado con $4 de margen, diciéndole a su dueño que
    había alcanzado un tope del que estaba al 60%. El tope de la organización se
    contaba doble igual.

Dentro de un run, las llamadas auxiliares a un modelo que una capability hace por
el camino común de la plataforma se comprueban igual:

- un juez de llamadas a herramientas, que pregunta una vez por llamada;
- el revisor de aprobaciones y un revisor de runs;
- la comprobación de finalización y un recordatorio del sistema;
- un resumen del resultado de una herramienta y un resumen de compactación;
- la expansión de consulta y la inferencia de filtros de una búsqueda de
  conocimiento.

Las concurrentes reservan su coste estimado hasta que terminan. Cerca de un tope
esperan su turno, así que las llamadas hermanas a herramientas lo pasan como mucho
por una petición entre todas, no por una cada una.

Una llamada que espera sitio más que el timeout de su petición se omite, como
con un presupuesto agotado.

Las herramientas de imagen, vídeo y voz, y la sesión de un agente de programación
en un sandbox, reservan su coste igual pero nunca esperan: duran minutos, así que
cerca de un tope una que no cabe junto a las llamadas en curso se rechaza al
momento. Un clip de vídeo o de voz reserva su precio, conocido antes de hacerlo;
una imagen y una sesión de programación reservan la mayor petición que el run ha
registrado hasta ahora.

El navegador hace una navegación cada vez y comprueba cada paso antes de
enviarlo.

Un agente A2A remoto y un agente de programación en el propio ordenador
de la persona se facturan a sus propias cuentas, no al run: registran una entrada
sin precio, que marca el coste del run como un mínimo, y no gastan nada que cuente
un tope. Una entrada así no bloquea la siguiente petición con precio del
agente: esa petición aún puede comprobarse contra el gasto que el tope sí cuenta. Un
agente local que usa una clave del vault de la organización sí cuenta: nadie sabe
cuánto costó, así que la siguiente petición bajo un tope en dólares se rechaza.

La guarda es una parada en seco para un run que _ve_ el gasto, y el coste propio de
un run solo aterriza en su fila cuando termina.

Así que la línea base que lee un run es la suma de los runs que ya han terminado, y
**los runs concurrentes son invisibles entre sí**. Cincuenta runs que arrancan
juntos contra una organización a una llamada de su tope leen todos la misma línea
base por debajo del tope, todos siguen adelante, y se pasan hasta por su coste
combinado.

Eso es una propiedad de un agregado sin una sola fila que bloquear — a diferencia
del exceso por run y por bucle de más arriba, que la comprobación previa a la
petición sí acota. Es la razón de que el tope sea un techo sobre el gasto
**confirmado** y no una puerta que serialice runs simultáneos.

Un deployment que necesite un tope estricto ejecuta sus agents por una sola cola en
vez de en paralelo.

### Los evals gastan de los mismos budgets { #evals-spend-from-the-same-budgets }

Un [eval run](evals.md) está hecho de runs normales, así que cada caso se
comprueba contra los límites del agent y de la organización antes de cada
petición al modelo, y lo que gasta cuenta contra ambos: no hay un budget aparte
para evals. Un dataset grande puede por tanto agotar el budget del mes que
necesita el tráfico de producción. Iniciar un run muestra lo que conserva cada
límite una vez gastada su estimación, y se rechaza antes de que nada se ejecute
cuando la estimación supera lo que queda en cualquiera de los dos; consulta
[El budget que deja](evals.md#the-budget-it-leaves).

### Un run cuesta más que sus peticiones al modelo { #a-run-costs-more-than-its-model-requests }

Una búsqueda en la base de conocimiento embebe la pregunta antes de poder
buscarla, y ese embedding se factura al run que lo pidió. El servicio de
embeddings es global al proceso — sirve a cada run y a cada trabajo de ingesta a la
vez — así que apunta contra el run que esté _medido en ese momento_ en lugar de
recibir un budget como argumento.

Lo que convierte al medidor en algo que una superficie puede olvidar, y olvidarlo
es silencioso: ninguna excepción y ningún aviso, solo un run que informa de menos
de lo que gastó y un mes de la organización que nunca lo ve. Por eso el medidor
pertenece al run preparado y no a la superficie. Abrir uno no es un paso que una
superficie nueva tenga que conocer, porque no hay forma de ejecutar un agent
preparado sin él.

La capability [Conversaciones largas](reference/capabilities.md#context-management) es el otro
caso. Su estrategia de resumen escribe el resumen a través de un agent que
construye ella misma, así que esa petición no pasa por ninguna guarda de budget; la
capability apunta lo que costó contra el mismo medidor. Estar _fuera_ de la guarda
tiene una consecuencia que conviene conocer: el gasto se registra en vez de
rechazarse, así que una compactación que cruza un tope detiene el run en la
petición siguiente.

### Un coste que no se pudo medir lo dice { #a-cost-that-could-not-be-measured-says-so }

Stav también acepta tipos del despliegue para la moneda facturada, incluido EUR. Un tipo NOK configurado tiene prioridad sobre el antiguo `STAV_NOK_PER_USD` descrito a continuación. USD sigue como unidad de registro; el uso conserva la moneda facturada y el tipo aplicado.

El coste facturado por Stav prevalece sobre el catálogo: `usage.cost` con
`cost_currency`, en una respuesta o en el usage final de un streaming, tanto en
Chat Completions como en Responses. La cabecera `x-stav-cost` solo lo repite y
no se lee. USD se usa directamente;
NOK requiere `STAV_NOK_PER_USD` ([configuración](configuration.md)), mantenido
por el operador. Indica NOK por dólar: `10` dividiría NOK entre 10; no es una
recomendación de tipo actual. No se consulta ningún tipo automáticamente.
Usage conserva el importe, la moneda, el tipo y el coste en USD; el ledger
marca la fuente como informada por el proveedor.

Un coste inválido o ausente permite usar el catálogo. Una factura válida sin tipo compatible queda sin precio: conserva el importe y la moneda originales e impide nuevas solicitudes con límite. Los precios de tokens personalizados siguen siendo la autoridad.

El coste que informa OpenRouter prevalece igualmente sobre el catálogo. Llega en USD con una respuesta o con el uso final de un stream. Con una clave propia del proveedor (BYOK), es la tarifa de OpenRouter más el coste de inferencia del proveedor de origen, y al run se le carga la suma. Un modelo que el catálogo no conoce se tarifa con ese coste. Una respuesta sin un coste válido se tarifa con el catálogo, y los precios de tokens personalizados de un perfil siguen prevaleciendo. Los perfiles de decisión se tarifan como hasta ahora.

Sin un coste utilizable informado por el proveedor, se usa `genai-prices`.
El paquete no conoce todos los modelos. Cuando un run llega a uno del que no
tiene entrada, esa petición se apunta a cero y el run se marca con
`cost_is_partial` — el total se queda corto exactamente por lo que costaron esas
peticiones, y la lectura honesta es la de un **suelo**.

Esa marca viaja ahora hasta el final. Está en la fila del run, en la fila del
mensaje que escribe un turno, y en el total que informa una conversación; cada
superficie que dibuja dinero dibuja un `≥` delante en vez de una cifra que se lea
como exacta. Un nulo en un mensaje escrito antes de que existiera la columna
significa _no registrado_, que no es la misma afirmación que "exacto" — un cliente
solo marca lo que sabe.

**Ahora lo registra cada superficie, y cada turno registra su propia parte.** Un
mensaje escrito por un canal, la API o el widget no llevaba coste alguno hasta hace
poco, así que un hilo de Slack no se podía totalizar. El número que se escribe es
la _diferencia_ respecto a lo que ya reclaman los turnos anteriores de ese run, no
la cifra de la fila del run: una fila de run es acumulativa, y un run que se aparcó
y fue reanudado escribe dos turnos de asistente — estampar ambos con la fila
contaría dos veces la mitad aparcada. Los mensajes de un run suman por tanto
exactamente lo que el run dice que gastó.

**Un turno que el run interrumpió a medias lo dice.** Un run cancelado deja lo que
el agent hubiera escrito cuando se cerró el socket o se pulsó `stop`, y eso se lee
igual que una respuesta terminada — así que quien lo lee toma una respuesta truncada
por todo lo que el agent tenía que decir, y el dinero gastado parece haber comprado
eso. La transcripción lleva el estado del run por turno, y el chat lo marca.

### Cómo de lleno está el context window { #how-full-the-context-window-is }

El tercer techo, y el que nadie ve venir. Un budget rechaza con un mensaje sobre el
que alguien puede actuar. Un workspace rechaza una escritura. Un **context window**
lo rechaza el provider, a media respuesta, y el run simplemente falla.

Por eso cada agent lleva un indicador — no solo el que tenga enlazada la
capability [Conversaciones largas](reference/capabilities.md#context-management), porque el aviso
importa más en el agent que _no_ va a compactar. Informa de cuántos tokens llevaba
la última petición de un turno, _después_ de cualquier compactación: la lectura baja
cuando la compactación funciona, porque mide lo que salió y no lo que guarda la
conversación.

El número es el `input_tokens` del propio provider, no una estimación del historial.
Un recuento de caracteres no puede ver las definiciones de las herramientas, y esas
se facturan en cada petición — miles de tokens en un agent con conocimiento, una
sandbox y delegación, que es un tercio de la cifra real faltando justo en el momento
en que la cifra importa.

**El recuento se guarda en el turno; la proporción no.**

Cuánto historial hay sobrevive a un cambio de modelo. Qué fracción de una ventana
es eso, no — y el chat permite cambiar de modelo entre turnos.

Un historial de 500.000 tokens es la mitad de un modelo con contexto de 1M y el
**390%** de uno de 128K, y lo segundo es una petición que el provider rechaza de
plano. Una proporción congelada con la lectura seguiría diciendo "50%".

La consola calcula la proporción con la ventana del modelo activo. El valor
explícito de `context_window` en **Conversaciones largas** define la ventana
de compactación del agente. Si se elige otro perfil, la consola usa el menor
valor entre ese ajuste y la ventana registrada en el perfil. Si el perfil
elegido carece de una ventana registrada, la consola omite el porcentaje.
Para el modelo publicado, el registro de precios puede suplir ese dato.

Ese cambio es también para lo que sirve la compactación. Su disparador es una
**fracción resuelta por petición** contra el modelo al que va la petición, así que
un historial que cabía cómodamente en la ventana antigua se compacta en el turno
siguiente bajo la nueva — antes de que salga la petición, no después de que el
provider la haya rechazado. Un agent sin compactación enlazada tiene el indicador en
su lugar, y nada más.

**El disparador mide lo que midió el provider.** Se ancla en la respuesta más
reciente que lleve uso del provider — los `input_tokens` de esa petición contaron
las instrucciones, cada esquema de herramienta y cada mensaje anterior — y estima
solo lo que vino después. Por eso una conversación reproducida lleva lo que costó
cada respuesta: sin un ancla el disparador cuenta caracteres, y un agent real de
aquí leyó 9 tokens donde el provider había cobrado por 3.859. El indicador decía
77%; el disparador no vio nada que hacer.

**Un resumen se conserva.** La compactación reescribe los mensajes de un run; el
hilo entre turnos se reconstruye desde la transcripción, así que antes un resumen se
tiraba en la frontera del turno y el turno siguiente compraba otro sobre un
historial un turno más largo — dos turnos consecutivos de una conversación real de
aquí pagaron cada uno por un resumen de los mismos cinco mensajes, y el segundo se
anunció resumiendo nueve. Por eso el historial compactado se escribe en la
conversación, junto con hasta dónde llega, y el turno siguiente parte de él y
reproduce solo lo dicho desde entonces. Reabrir el hilo encuentra lo mismo que el
modelo.

Solo se conserva un resumen. Descartar los mensajes más antiguos y limpiar los
resultados de herramientas no cuesta nada rehacerlo, y escribirlo haría permanente
una pérdida que hoy se reconsidera contra la ventana en cada turno.

Un ajuste no puede funcionar, y lo dice en vez de ejecutarse. Cuando las
instrucciones y los esquemas de herramientas por sí solos ya pasan del disparador,
ningún resumen puede bajar de él — no están en el historial que se resume. Cada
petición compraría entonces un resumen que no cambia nada. La compactación se omite,
el chat dice por qué, y el arreglo es de quien escribe el agent: una ventana mayor,
o una fracción más alta.

Ese rechazo se apoya en un número que produce una _respuesta_, así que un turno no
puede medir el suyo antes de tener que decidir — y un turno de chat suele ser una
petición. La conversación lleva la última lectura, y un run parte de ella. El primer
turno de un hilo no tiene por tanto nada en que basarse y compacta según lo
configurado; desde el segundo, el rechazo está disponible. Solo se rechazan las
estrategias que compran algo: descartar los mensajes más antiguos y limpiar los
resultados de herramientas no llaman a ningún modelo, así que se ejecutan sea cual
sea la ventana.

### La delegación gasta el budget del padre { #delegation-spends-the-parents-budget }

Un run puede contener la conversación entera de otro agent — mira
[delegado frente a especialista inline](concepts.md#delegate-vs-inline-specialist).
Un run tiene **un solo ledger de gasto**, y cada delegado escribe en él. Eso es lo
que hace que el tope del padre vea el gasto de una delegación antes de su siguiente
petición al modelo, justo en el momento en que la delegación multiplica lo que
puede costar un turno. Cada entrada lleva estampada la delegación que la apuntó,
que es como un único ledger sigue respondiendo a "cuánto costó _este_ delegado" —
mira más abajo.

De ahí se sigue que **los topes que atan dentro de una delegación son los del
padre**. El `budget.monthly_usd` propio de un delegado no se aplica a mitad del run
del padre: dos guardas midiendo un mismo ledger contarían doble cada petición, y el
techo que importa es el del run que alguien inició. El tope propio del delegado
sigue gobernando los runs _del delegado mismo_.

Cada delegado, eso sí, pone precio a sus propias peticiones, porque una guarda pone
precio a lo que registra: un delegado en Anthropic medido por una guarda construida
para OpenAI se tarifaría contra el catálogo equivocado — en silencio, y normalmente
como no tarifado.

Existen tres techos más porque un budget es mala forma de parar un fan-out: solo se
entera cuando el dinero ya se ha ido. `max_depth` acota el anidamiento, `max_fanout`
acota cuántas delegaciones corren a la vez, y el `max_steps` propio de cada delegado
acota su bucle. Mira la
[capability `subagents`](reference/capabilities.md#delegation).

Dos de esos tres son del propio delegado, que es la línea que el budget no cruza:
`max_steps` se lee del spec del delegado, y su `max_depth` limita cuán profundo
puede ir _él_ por mucho margen que le quedara a quien lo llamó. Un tope sobre el
gasto es un tope sobre el run que alguien inició; un tope sobre el anidamiento es
una decisión que tomó quien escribió el delegado y que leen sus revisores, así que
quien llama no puede ensancharla.

### Cómo se registra un run delegado { #what-a-delegated-run-is-recorded-as }

Una delegación a un agent **publicado** obtiene su propia fila en `agent_runs`, con
`parent_run_id` y el id de tarea de la delegación. Un **especialista inline** no
obtiene ninguna: no tiene un agent al que atribuirla, así que su coste es el _del
run_ y la llamada a la herramienta en la transcripción es el registro.

Cuál es ese run, sin embargo, es la pregunta que respondió la
[#228](https://github.com/vstorm-co/agenticos/issues/228).

- Un especialista directamente bajo el agent propio del run se factura a la **fila
  de nivel superior**, que de todos modos es el ledger entero.
- Un especialista bajo un **delegado publicado** se factura a la fila _de ese
  delegado_, no a la de nivel superior — así el mes del delegado incluye lo que
  gastó su especialista, que es el único sitio donde podría aterrizar honestamente.

Cada entrada del ledger lleva por tanto dos atribuciones: la delegación que la hizo,
para el panel, y la fila de agent más cercana a la que se factura, para el mes.

Las dos coinciden en cada petición que un delegado publicado hace por su cuenta, y
divergen solo bajo un especialista inline — cuyo panel conserva su propia parte
mientras su gasto llega a la fila de su ancestro.

!!! important "La fila del padre es la autoridad; la de un hijo es su parte de ella"

    Un delegado gasta contra el ledger compartido, y **cada entrada de ese ledger
    lleva la delegación que la hizo**. El coste de una delegación es la suma de sus
    propias entradas — las peticiones que emitió su propio agent, tarifadas una
    vez, por la misma consulta que usa el total del run. Es exacto en ambos modos y
    a cualquier profundidad, y no depende de cuándo se liquidara la delegación.

    Antes dependía exactamente de eso, y eran dos defectos. El número era el
    *crecimiento* del total compartido a lo largo de la delegación, así que una
    delegación en segundo plano — liquidada cuando se vuelve a consultar, que puede
    ser después de que el padre haya respondido — absorbía todo lo que el padre
    gastara entretanto: un delegado que gastó $0,01 quedaba registrado en $0,51 si
    el padre gastaba luego $0,50. Y un delegado que delega a su vez tenía el gasto
    de sus propios delegados dentro de su ventana, que las filas de estos registran
    otra vez, así que su total mensual contaba a sus nietos.

    Partirlo con un ledger *por agent* sigue siendo el diseño a evitar — es lo que
    impide que el tope del padre ate en absoluto. Un solo ledger, atribuido,
    conserva ambas propiedades: el tope del padre ve cada petición antes de la
    siguiente, y cada fila delegada dice lo que gastó ese único agent, sus propios
    especialistas inline incluidos y sus delegados publicados excluidos.

    La fila del padre sigue siendo la autoridad para el run. Su `cost_usd` es el
    ledger entero, delegados incluidos, que es lo que se le factura a la
    organización; las filas hijas dividen ese mismo dinero por agent y nunca le
    suman. `cost_is_partial` es también por fila: un padre sobre un modelo que
    `genai-prices` no conoce convierte el total del padre en un suelo, y no dice
    nada sobre un delegado que corrió sobre uno tarifado.

    El `started_at` y el `ended_at` de una fila delegada son el lapso **propio** de
    la delegación, leído del manejador de tarea que la librería estampa cuando el
    delegado empieza y cuando acaba — no el momento en que se liquidó la fila.
    Desde la liquidación, una delegación en segundo plano se leía como un run de
    duración cero a la hora equivocada, ordenado después de trabajo que terminó
    antes que ella; dos que de verdad se solapaban quedaban registradas en el mismo
    instante sin nada que lo dijera. Un manejador terminal con final pero sin
    inicio — un delegado cancelado o fallido antes de empezar a ejecutarse —
    registra un lapso de longitud cero en ese final, nunca un nulo; y donde la
    librería rechaza antes de que exista siquiera un manejador — un `chat_trace_id`
    desconocido — no se escribe fila delegada alguna. Una delegación que se aparcó
    en una aprobación abarca cada turno en el que corrió: su inicio más temprano se
    arrastra a través del aparcamiento igual que su coste (abajo), así que la fila
    empieza cuando el delegado empezó por primera vez y acaba cuando por fin acabó
    — no en la reanudación que la liquidó. Los dos no se suman como sí se suma el
    coste; la respuesta honesta es el inicio del primer segmento y el final del
    último.

**Una delegación que se aparcó en una aprobación es más de una parte.** Sus turnos
corrieron en procesos distintos contra ledgers distintos, y el ledger de un turno
reanudado es un objeto nuevo que no guarda nada de antes del aparcamiento — así que
lo que registra la fila hija es cada segmento sumado: el estado aparcado conserva lo
que la delegación había costado al detenerse, y el turno que la termina añade su
parte. Se escribe una fila, una vez, en el turno donde la delegación acaba — un
delegado que se aparcó dos veces deja tres segmentos y una fila.

`cost_is_partial` se arrastra igual, y por un motivo que el dinero no comparte:
ahora es por fila y no por run, así que un delegado que hizo una petición no
tarifada _antes_ de la aprobación y se reanudó sobre un modelo tarifado tendría si
no una fila afirmando un coste exacto. La marca es verdadera si lo fue en cualquier
segmento.

Vale la pena decirlo porque el fallo al que sustituye era invisible. La fila
guardaba solo lo que el delegado gastó _después_ de la última reanudación, que en la
forma corriente — haz el trabajo, luego pide permiso para actuar sobre el resultado
— es la mitad pequeña. Nada dejaba de cuadrar, porque el dinero estaba en la fila
del padre desde el principio; lo que estaba mal era cada número que responde a
"cuánto costó este delegado".

La fila hija es lo que hace respondibles dos preguntas distintas, y quieren la
aritmética contraria:

| La pregunta | Filas hijas |
| --- | --- |
| **¿Qué debe la organización?** | **excluidas** — la fila del padre ya contiene esos tokens, así que contar ambas le factura a la organización dos veces una misma petición |
| **¿Cuánto costó _este agent_ este mes?** | **incluidas** — las filas de un delegado son el único sitio donde se registra su propio gasto, y cada una guarda las peticiones de ese agent y las de sus especialistas inline ([#228](https://github.com/vstorm-co/agenticos/issues/228)) pero no las de sus delegados publicados, que tienen filas propias |

La segunda es lo que hace respondible "el investigador costó $40 este mes", y es
sobre lo que se dispara un informe de uso por agent o una alerta de budget sobre ese
agent. El número mensual de la organización lleva además el gasto de ingesta, que el
número por agent no lleva: indexar una base de conocimiento compartida no es gasto
del agent de nadie.

Una fila hija fallida se somete también a la regla del padre sobre lo que puede
decir `error`. Lo que se lanza bajo un delegado es un cliente de modelo cuyo mensaje
puede llevar la URL de la petición fallida — clave incluida, en un endpoint propio —
así que la fila y el frame de cierre de la delegación guardan la misma frase
controlada que guarda la fila del padre, y el texto del provider va al log del
servidor. Un delegado detenido por su límite de uso o por un techo de budget
conserva entero el mensaje del límite: eso es un techo haciendo su trabajo, no un
fallo que diagnosticar.

La regla alcanza también la transcripción del _padre_. Cuando un agent delega en
segundo plano consulta `check_task` y `wait_tasks` por el resultado, y lo que esos
responden se convierte en una fila de llamada a herramienta en la conversación —
guardada entera, porque el retorno de una herramienta es la respuesta de la propia
herramienta y no algo que compusiera esta plataforma. Así que nombran la clase de la
excepción en lugar de repetir el mensaje del provider, que es
`subagents-pydantic-ai` 0.2.20 y la razón de que el suelo esté ahí.

**La cifra por ventana del dashboard también lo lleva.** `GET /stats/usage` responde
con un bloque `cost` para el periodo que eligiera el filtro, y ese bloque son los
runs _más_ la ingesta — la misma aritmética con la que se mide el tope mensual — con
sus [partes](#what-the-dashboards-aggregates-show) al lado para que quien lo lea vea
adónde fue el dinero sin restar. Informaba solo de la mitad de modelo hasta la 0.0.152, lo que ponía dos
definiciones distintas de coste en una tarjeta: el titular se movía con el filtro de
periodo y contaba runs, mientras la línea de mes en curso debajo contaba la factura
entera, y nada decía que respondieran a preguntas distintas. En un deployment que
indexa documentos simplemente discrepaban.

Con `scope=own` la mitad de ingesta es cero y no una parte proporcional: un documento
lo indexa un worker y `ingestion_spend` no registra usuario, así que cargarle la
ventana de una persona por una colección que sincronizó otra sería inventarle gasto.

**Cada consulta tiene que decir a cuál de las dos responde**, y la primera columna es
la predeterminada. La cifra de mes en curso y el desglose por agent detrás de ella
excluyen las filas hijas, así que ningún run se factura dos veces — y el correo de uso
de la organización informa de la factura completa de su periodo y no de una suma de uno
de ellos. Solo una pregunta hecha _sobre un agent_ las incluye. Tres de estas cinco
consultas se entregaron sin la distinción y cada una informaba de $1,40 por $1,00 de
trabajo; si se añade otra, el valor por defecto es el seguro.

#### Las dos preguntas sobre el proveedor necesitan una tercera respuesta { #the-two-vendor-questions-need-a-third-answer }

**By provider** y **By key** no pueden usar ninguna de las dos columnas, y
equivocarse ahí es invisible en pantalla. Excluir las filas hijas totaliza bien y
luego atribuye el dinero del delegado al proveedor del _padre_, porque ese es el
provider de la fila que se suma: un orquestador en OpenAI que delegaba $0,40 de
trabajo a un agent en Anthropic informaba `openai $1.00`y ninguna fila de Anthropic.
Incluirlas informaba`openai $1.00` + `anthropic $0.40` — más que la factura.

Así que esas dos suman el gasto **propio** de cada run: su coste menos el de sus
delegaciones directas. `openai $0.60` + `anthropic $0.40`, que es a la vez la
atribución correcta y el total correcto. Anida — un delegado que delegó a su vez
tiene a sus nietos descontados por él, una vez — y sumado sobre cada fila sigue
dando la factura, porque el coste de cada hijo lo añade su propia fila y lo quita la
de su padre. Una clave funciona igual, e importa más: una clave es lo que alguien
rota cuando una factura parece mal.

### El budget de una llamada de voz { #a-voice-calls-budget }

Una [llamada de voz](voice.md) es un run, y su gasto cuenta contra los budgets
del agent y de la organización como cualquier otro. Tres cosas cambian, porque
una llamada no se puede comprobar antes de cada petición como un run de texto:

- **Antes de empezar**, la duración máxima posible de la llamada multiplicada por
  el precio por minuto del peor caso del modelo se comprueba contra el budget
  restante. Una llamada que no se podría pagar se rechaza, en vez de empezar y
  cortarse a medias.
- **Mientras dura**, cada respuesta se anota en el run cuando termina, y el gasto
  del mes se vuelve a leer cada 15 segundos, así que se ve lo que otros runs
  gastan entretanto. Un budget que se agota a mitad de llamada recibe una frase
  hablada y termina la llamada, registrada como `budget_exceeded`.
- **Su duración es la del agent.** Una llamada dura como mucho la llamada más
  larga del agent, 10 minutos por defecto y 50 como máximo; no hay una bolsa
  aparte de minutos de llamada, así que los budgets son el único límite de lo
  que gastan las llamadas.

Una llamada cuyo proceso murió la cierra el barrido de voz con el coste que
registró su último heartbeat, a diferencia de un run de texto, cuyo gasto muere
con su proceso.

### Trabajo por iniciativa propia { #proactive-work }

Los runs que preparan las sugerencias nocturnas se registran bajo el agent inicial
**AgenticOS** publicado de la organización (slug `agenticos`), para que cada uno tenga una
fila, un coste y un rastro. El agent inicial no se ejecuta ni elige el modelo: cada uno de
esos runs lleva el [rol de sistema](#system-agents) que hizo el trabajo. El modelo y los
límites se eligen en **Organization → AI & services**, en la tarjeta **Daily briefing &
suggestions**.

Activity deja fuera estos runs hasta que eliges **Show them** sobre su lista, o
**Platform work** en **Source**. Cada uno muestra sus peticiones al modelo y sus costes, y el
intercambio registrado, con los resultados de herramientas y la respuesta estructurada
final. Las comprobaciones fallidas conservan el intercambio disponible antes del fallo.
Estos registros requieren `runs:view`, como otros registros de Activity, y no crean
conversaciones en el Chat. Los runs antiguos no pueden recuperar intercambios que
nunca se registraron; los registros demasiado grandes dicen expresamente que se
recortaron.

El campo del modelo usa el mismo selector de proveedor, modelo y clave del
Vault que el Builder de agentes. Con `models:manage`, una persona puede
crear un perfil de modelo allí; sin ese permiso, elige un perfil existente.
El perfil nuevo se guarda inmediatamente. **Guardar** aplica la selección a las
sugerencias nocturnas. El briefing enumera hallazgos existentes sin llamar al modelo. Las vigilancias del agente elegido comparten
el límite por persona.

La plataforma también hace un poco por iniciativa propia. En una organización nueva está
activado: el briefing diario empieza enseguida, y las sugerencias esperan a que alguien
elija un modelo para ellas. El interruptor de esa misma tarjeta apaga las dos cosas
(`budgets:manage`).

Por la noche, los días y a la hora que eligió la organización - en la zona horaria de cada
persona, o una hora antes del horario laboral que indica su perfil - una tarea en segundo
plano mira en qué trabaja una persona. Vuelve a mirar unos 30 segundos después de un
cambio, como un turno de chat terminado. Propone una rutina, un agent, una tarea, un
asunto pendiente o una función que vale la pena probar, y los primeros mensajes que ofrece
su chat vacío ([Consola](console.md#chat)). Una mirada lee:

- Los chats propios de la persona, los de cada proyecto que puede ver y los hilos de canal
  en los que participa, también los archivados, hasta el primer mensaje o hasta la última
  vez que se borró su memoria. Lee lo que escribió allí todo el mundo y lo que
  respondieron los agents. No lee un chat que alguien solo compartió con ella.
- Su perfil, sus notas, los hechos recordados sobre ella, sus tareas, los elementos
  abiertos de su bandeja de entrada y lo que decidió sobre propuestas anteriores.
- Los nombres y descripciones de los proyectos, agents y tablas que puede ver, las rutinas
  que puede ver, con sus prompts, y los nombres de los servicios conectados.
- Qué herramientas usó y cuántos días estuvo activa.

Una mirada hace varias llamadas al modelo: una por cada parte nueva de un chat, como mucho
ocho de una vez, una para las propuestas, una para comprobar cada propuesta y una para los
primeros mensajes. Usan el modelo que eligió la organización (no hay uno por defecto:
`proactive_model_profile_id` es obligatorio), quedan en el historial de runs como
**Platform work** y cuentan contra el budget de la organización como cualquier otro run.
Una persona puede excluirse con **Nightly suggestions for me** en **Inbox → Inbox
preferences**.

Cada petición al modelo de un run así - la primera y cada reintento - se comprueba
contra el límite de gasto en proactividad de la persona, el budget mensual del
agent atribuido y el de la organización. Un run que alcanza uno a medio camino se
detiene ahí, termina como `budget_exceeded` y conserva lo que gastó. Estos runs no
cuentan para ningún departamento.

La mirada nocturna vence 20 horas después de su propio último intento. Las
vigilancias y el mantenimiento de memoria no cambian ese momento. Las
vigilancias siguen contando para el límite personal de gasto en proactividad.

Una mirada guarda un resumen de cada chat, con las citas en las que se apoya y las
respuestas de la persona a las preguntas de los agents. La siguiente solo lee los chats
que cambiaron desde entonces, y una espera terminada de una aprobación o una respuesta es
un cambio de ese tipo. Una mirada que se detuvo a medias sigue desde la última parte que
leyó.

La tarea nocturna solo lee un prompt que pasó el
[guardrail](reference/capabilities.md#guardrails) de entrada del agent al que se
envió, porque el modelo de proactividad no tiene guardrails propios:

- Un prompt que un guardrail rechazó queda fuera.
- Un prompt que ningún run tomó queda fuera: uno enviado a un agent archivado,
  uno rechazado antes de abrirse su run y un prompt del chat que pasa a un
  workflow.
- Un prompt cuyo run sigue en marcha espera. Lo lee la primera mirada después de que el
  run termine.
- Un prompt cuyo run se detuvo antes de su primera petición al modelo, por ejemplo por
  un budget, queda fuera.
- Si la retención borró el run, la tarea lee el prompt solo cuando le sigue una
  respuesta de un modelo. Un prompt anterior a la versión 1.36.0 se lee igual, así
  que el rechazo de un guardrail de entrada, que no dejó respuesta, queda fuera.
  Un turno hablado no registra el modelo, así que queda fuera cuando ya no existe
  su run.
- Lo que una rutina escribió en su historial compartido no es una petición de la
  persona, así que queda fuera allí y en un chat bifurcado de él. Lo que la persona
  añade en ese chat sí se lee. Tres tipos de chat siguen pasando por propios de la
  persona ([#4537](https://github.com/vstorm-co/agenticos/issues/4537)): un chat que una
  rutina abrió para una ejecución, o que se abrió con una clave de API, cuando su run ya
  se borró; un chat bifurcado de ese, desde el primer momento; y un chat bifurcado de un
  historial compartido, cuando ese historial ya se borró.

La tarea también lee las rutinas que una persona puede ver: las suyas y las de
otras personas. Comprueba cada prompt con la versión fijada del agent, la versión
del entorno indicado o la versión actual del agent, como al ejecutar la rutina.

Si un prompt no pasa, la tarea recibe la rutina sin él. El nombre y el horario o el
evento se conservan, para que no vuelva a proponer la misma rutina. El prompt
también se omite si falta el destino, si el spec es ilegible o si la última
ejecución de la rutina fue rechazada, y también si la retención eliminó el último
run de una rutina ya ejecutada: un resultado desconocido no puede anular un rechazo.

Una [tarea](virtual-tables.md#durable-tasks) que nombra un agent se comprueba igual: con
la versión del agent que la recibió por última vez o, si no queda constancia de eso, con
la versión actual del agent. Si su texto no pasa, la tarea nocturna recibe solo el estado
y las fechas, sin el título ni la descripción, y el hallazgo correspondiente de la bandeja
de entrada sin el título. Lo mismo ocurre si el agent se borró o nunca se publicó. El
hallazgo sobre una tarea borrada conserva su título solo mientras quede constancia de que
un agent la aceptó.

Lo que un guardrail redacta en un mensaje del chat, en el prompt de una rutina o en una
de esas tareas queda redactado también para la tarea nocturna, y por tanto en las citas
que guarda con una sugerencia. Un mensaje anterior a la versión 1.74.0 no tiene copia
redactada: en un chat bifurcado, y si la retención borró su run, la tarea nocturna lo
lee tal como está guardado.

Además, los runs por iniciativa propia de cada persona en un mes natural los
limita el **límite de trabajo por iniciativa propia** de la organización - 1 $ por
defecto, que se fija en la misma tarjeta (`proactive_limit_usd`). Cuentan para él la
mirada nocturna y las vigilancias propias de la persona. No cuentan las
[respuestas automáticas de un agent en un canal](channels.md#automatic-channel-participation):
las limitan el budget de ese agent y el de la organización.

Si desde la mirada anterior no cambió nada de lo que lee, la mirada no llama al modelo.
También cuenta lo que hicieron otros: la ejecución de una rutina ajena que la persona puede
ver, o un registro nuevo en una tabla compartida, es un cambio. Así que una mirada puede
costar algo también un día en que la persona no hizo nada.

**Las vigilancias** ejecutan el agente publicado que elige la persona,
con el mismo motor que el chat y las rutinas, sus propias instrucciones y modelo.
Se activan por separado (`proactive_watches_enabled`) y comparten el límite de
gasto proactivo por persona, no el modelo del briefing. Créala en **Rutinas**,
junto a los horarios del agente con **Vigilar e informar**, junto a una cuenta
personal o desde un chat privado. Elige agente, cuenta, intervalo y final
opcional. Puede seguir publicaciones, un entorno con nombre o una versión
inmutable. La organización conserva el intervalo mínimo
(`proactive_watch_min_minutes`).

La publicación ya debe vincular ese servicio personal del catálogo. La vigilancia
no activa vínculos ausentes ni sustituye al agente. Aquí no se admiten servidores
propios sin un vínculo personal del catálogo. Crear aprueba esa cuenta y su
endpoint concretos, la intersección de las listas de herramientas de cuenta y
agente, y las bases de conocimiento y archivos de contexto actualmente adjuntos.
Las publicaciones posteriores pueden quitar acceso, pero no añadir cuentas,
herramientas o fuentes. **Volver a aprobar las fuentes actuales** renueva
explícitamente el permiso. Una cuenta principal nueva no sustituye la aprobada.

Cada revisión es un run normal atribuido al agente y versión reales, y el historial de
runs la llama **Watch check**. Una revisión que no encontró nada lleva allí la marca
**Nothing new** y es [trabajo de la plataforma](#what-the-dashboards-aggregates-show): no
cuenta como uso, pero cuesta dinero y cuenta para los mismos budgets y límites.

Las herramientas de origen deben tener `readOnlyHint`, y una lectura ante la que
pregunta la vinculación MCP del agent queda fuera de la revisión. Se permiten la cuenta
aprobada, conocimiento/contexto, guardrails, planificación y recordatorios del
sistema; no están disponibles web, sandbox, skills ejecutables, escritura de
memoria ni delegación. Las aprobaciones interactivas obligatorias impiden la
configuración en vez de omitirse. Se comprueban otra vez la membresía, el permiso
de ejecución, el consentimiento de fuentes, la pausa y la caducidad antes de
herramientas y de guardar resultados.

Los hallazgos nuevos conservan su identidad estable de vigilancia/elemento en la
bandeja personal y regresan al chat de origen; fuera del chat se utiliza la
conversación principal. Solo un hallazgo urgente solicitado envía además una
notificación inmediata. En el modo predeterminado **Solo cuando hay cambios
relevantes**, sin cambios no hay mensaje ni aviso de finalización.
Sin acceso al chat, el hallazgo permanece en la bandeja y se registra
`delivery_unavailable`.

El último intento se distingue de la última lectura correcta. Una respuesta del
modelo sin lectura correcta de la fuente o con un error de lectura sin resolver
es `not_completed`. Las fuentes no disponibles y el acceso revocado son explícitos;
`budget_paused` indica presupuesto agotado. Estos errores no avanzan la fecha de
éxito. Los errores inesperados siguen haciendo fallar la tarea.

`0261_watch_attempt_status.py` inicia el historial sin inventar éxitos anteriores.
`0262_watch_agent_sources.py` conserva IDs, hallazgos, intervalo y activación,
pero no adivina qué agente asignar. Las vigilancias existentes muestran
`needs_agent` y no llaman al modelo hasta que su propietario seleccione un agente
publicado y apruebe sus fuentes. Eliminar la vigilancia no borra el origen ni la
aprobación guardados en un run activo o pendiente.

Crear o modificar requiere la sesión de la propia persona o un chat humano
privado de confianza. Las claves API ordinarias, el contexto sustituto del
publicador, las rutinas en segundo plano y la suplantación no pueden conceder
este acceso permanente. Las herramientas MCP de la plataforma `list_watches`,
`create_watch`, `update_watch` y `delete_watch` usan el mismo servicio e IDs.
Las peticiones privadas completas crean o modifican inmediatamente; publicar,
invitar, eliminar y ejecutar ahora conservan sus reglas de aprobación.

Una vigilancia puede elegir **Después de cada revisión, incluso sin cambios**
(`report_mode: every_check`). Cada lectura correcta entrega el informe acordado
en el chat de origen, aunque no haya hallazgos nuevos, y utiliza el sistema
compartido de notificaciones. Un error o una lectura no disponible nunca se
presenta como ausencia de cambios. La activación permanece en la tarea; su
marcador se confirma con los resultados, de modo que reintentar una activación
completada no repite el informe ni paga otra lectura. No requiere una segunda
llamada de clasificación.

Horarios y vigilancias heredan tus preferencias de notificación.
**Notificaciones de esta rutina** permite combinar correo, push del dispositivo,
Slack, Telegram, Mattermost, Microsoft Teams y SMS, o solo la app.
`notification_channels: null` hereda; una lista vacía impide envíos externos.
La rutina no activa un canal desactivado en tus preferencias. Los envíos pendientes
revisan la política actual; pausar o eliminar la rutina los detiene. Los avisos
obligatorios de seguridad/configuración siguen siendo obligatorios. Un mensaje
aceptado por el proveedor no se puede retirar.

En **Ajustes → Notificaciones**, elige expresamente un chat privado vinculado por
plataforma para la organización actual. Vincular una cuenta no activa notificaciones.
Se excluyen grupos, cuentas ajenas y bots de otras organizaciones. Correo y push
conservan su configuración. El selector de chat en las preferencias de eventos
cambia la plataforma cuyos interruptores estás editando y la plataforma que su
encabezado de columna activa o desactiva para todos los eventos.

El destino queda ligado a la vinculación concreta y la autorización del bot.
Desvincular, volver a vincular o cambiar el token/servidor del bot exige elegir de
nuevo. Los envíos pendientes nunca se redirigen. Antes de enviar se comprueban
membresía, actividad, política del bot, caducidad del vínculo SMS, preferencias,
acceso al recurso y estado compartido del caso. Quien ya no puede decidir una
aprobación recibe solo el aviso de espera, sin enlace de decisión.

Las plataformas de chat no comparten un contrato de envío idempotente. Un envío
sin confirmar tiene un intento persistido: timeout, fallo del proveedor o pérdida
del worker deja un fallo visible. Un HTTP 429 de Slack que rechaza expresamente
la petición permite reintentar tras `Retry-After`, hasta cinco intentos en total.
Antes de enviar se elimina el permiso de reintento; una caída en ese intento no
lo repite. El aplazamiento invalida el token anterior de entrega. Otros errores
de chat son terminales. Correo y push conservan sus reglas de reintento.

Slack utiliza bloques de texto plano acotados y **Open in AgenticOS** al mismo
caso autorizado en consola. Nombres y resúmenes no crean menciones ni vistas
previas automáticas. Sin derecho a decidir solo aparece el aviso de espera,
sin enlace de decisión. La entrega registra aceptación por la plataforma;
el reconocimiento sigue siendo una decisión explícita del caso compartido.
La migración `0273_notification_safe_retries.py` no concede reintentos a filas
existentes. Revertirla restaura un intento por entrega de chat.

La migración `0271_notification_routes.py` añade destinos e identidades de
autorización. Drena los workers y actualiza API/workers juntos antes de elegir los
nuevos canales. Ninguna cuenta existente se activa al actualizar. El downgrade
elimina destinos, historial de entregas y preferencias de chat, y limita las
selecciones de rutinas a correo/push; no deshace envíos externos.
`0263_routine_notification_policy.py` introdujo los controles originales.

### Pausas por presupuesto { #routine-budget-pauses }

Cuando una rutina alcanza su propio límite mensual, su propietario recibe un
aviso por periodo y límite configurado. Una vigilancia indica el presupuesto
compartido de trabajo proactivo de esa persona y remite a la administración
para revisarlo. La comprobación se detiene antes de abrir una ejecución o
llamar al modelo; el aviso muestra el gasto mensual. Se respetan las
preferencias de avisos presupuestarios y los canales elegidos para la rutina.

El aviso abre un caso para esa responsabilidad y ese mes. Las comprobaciones
repetidas usan el mismo caso. Confirmar o silenciar cancela las entregas
pendientes. Cuando la siguiente activación vuelve a tener presupuesto o se
elimina la responsabilidad, sus casos presupuestarios abiertos se resuelven y
se cancelan las entregas pendientes. Cambiar el límite permite otro aviso al
alcanzarlo; un caso silenciado sigue silenciado durante ese mes.

### Acceso de la rutina { #routine-access }

Una rutina tiene una única **revisión de acceso**: las fuentes que puede alcanzar, como
techo, y un ajuste para cada herramienta de su agent. Su creador la abre como **Routine
access** desde el escudo de la fila de la rutina, desde un bloqueo o durante la
configuración. Primero se abre la pestaña **Tools**. La pestaña **Sources** muestra las
fuentes revisadas por tipo - capabilities, skills, bases de conocimiento, tablas,
cuentas - y marca en su fila una fuente no disponible, con un enlace para corregirla. Un
único aviso indica el motivo más importante por el que hace falta una revisión, y un
bloqueo abre la pestaña a la que se refiere.

Cada herramienta está en **Run freely**, **Ask first** u **Off**. Las filas se agrupan
por capability, cuenta y plataforma, y se etiquetan como lectura o cambio. **Set all**
ofrece **As the agent**, **Ask for everything** y **Run freely where allowed**. Para una
llamada:

1. **Off** oculta la herramienta al modelo y rechaza la llamada si aun así se hace.
2. Una aprobación que exige el agent, una vinculación MCP o la plataforma siempre
   pregunta. Un candado marca esas herramientas: una rutina nunca libera una aprobación
   que exigen su agent, una conexión o la plataforma, y **Run freely** solo se acepta
   donde el agent deja ejecutar la herramienta sin preguntar.
3. **Ask first** aparca la llamada a la espera de aprobación.
4. **Run freely** en una lectura la ejecuta. En una herramienta que cambia algo, se
   ejecuta sin preguntar y el registro de aprobación nombra al creador como quien dio su
   consentimiento (`decided_via = "standing"`). Esto exige que el creador tenga
   `approvals:decide` y que la organización tenga `chat_may_waive_approvals` en el
   momento de la llamada; si falta cualquiera de los dos, la llamada pregunta.
5. Una herramienta sin ajuste propio sigue el valor predeterminado del modo: una lectura
   se ejecuta y una herramienta que cambia algo pregunta.

Solo se guarda un ajuste que difiere de ese valor predeterminado. **Ask first** en una
herramienta con candado tampoco se guarda: allí es la única opción además de **Off**, así
que cuando el agent deja de preguntar, la rutina lo sigue. Cada fila dice también qué hace
ahora una llamada, incluidas las aprobaciones del propio agent.

**Delegate agents** es una fila más, para los delegados en conjunto: sus herramientas que
cambian algo preguntan salvo que esté en **Run freely**, que exige el mismo permiso y el
mismo ajuste de la organización. Los delegados no se configuran herramienta a
herramienta. Las escrituras en Virtual Tables de AgenticOS se ejecutan dentro de sus
permisos vigentes de tabla y operación; una política de aprobación explícita del agent
sigue aplicándose a ellas. El modo código sigue desactivado en los runs de rutinas.

El ajuste de una herramienta MCP nombra la conexión concreta y el nombre propio de la
herramienta en el servidor, así que permitir enviar correo no permite borrar ni escribir
en otra cuenta. Las cuentas personales solo se ofrecen cuando la rutina actúa como su
creador. Una herramienta de la plataforma se nombra por sí sola: la rutina solo alcanza
la plataforma como su creador. La lista de herramientas procede del catálogo registrado
de cada conexión; una cuenta cuya lista se desconoce aparece nombrada y necesita una
comprobación de la conexión antes de poder mostrar sus herramientas.

Crear una rutina revisa su acceso de inmediato. El modo es `reviewed`; toda herramienta
que el creador puede dejar ejecutar libremente queda en **Run freely** - toda lectura, y
toda herramienta que cambia algo cuando el creador tiene los permisos anteriores en una
sesión de consola - y todo lo demás queda en **Ask first**, delegados incluidos. De esto solo se guarda **Run
freely** en una herramienta que cambia algo; el resto es el valor predeterminado del modo.

`approvals:decide` corresponde a Owner, Admin y Operator, así que un Builder puede crear
rutinas cuyas herramientas que cambian algo preguntan, igual que una rutina creada con
una clave o por un agent.

**Review access before enabling** guarda la rutina en pausa y abre la revisión. El formulario de la rutina ya no tiene un ajuste aparte de
aprobaciones de herramientas.

Solo el creador de la rutina en persona lee y guarda su revisión: en una sesión de
consola o con una clave que emitió con el scope `personal:consent`. Eso basta para **Ask
first**, **Off** y **Run freely** en una lectura. **Run freely** en una herramienta que
cambia algo, **Run freely** para los delegados y **Trust the agent** exigen además una
sesión de consola. Se rechazan un agent, una sesión suplantada y un administrador que
actúa en nombre de otro propietario.

El guardado nombra la revisión que vio la persona: si las fuentes, las herramientas o la
rutina cambiaron desde entonces, se rechaza y el diálogo carga la revisión actual. Una
herramienta que el guardado omite sigue el valor predeterminado del modo, así que guardar
lo que muestra el diálogo no cambia nada. Un ajuste guardado para una herramienta que
no se ofrece en ese momento, como una de una cuenta cuya lista se desconoce, se conserva
tal cual. Guardar no activa una rutina en pausa, y se
audita como `routine.access_reviewed` con el modo y el número de herramientas de cada
opción.

**Ask first** elegido para una herramienta que el agent deja ejecutar
libremente se guarda, así que se mantiene aunque la herramienta pase a declararse como
lectura. **Off** y **Ask first** en una herramienta de una conexión MCP o de la
plataforma se aplican también cuando la llama un delegado. Una rutina movida a otra
fuente de eventos, o cuyo creador dejó la organización, vuelve a esperar la revisión de
su creador y conserva para ella sus **Off** y **Ask first**, pero no sus **Run freely**.

Cada run admitido conserva la revisión con la que empezó; un run aparcado no puede tomar
una revisión posterior. La membresía, los permisos, la política de la organización y la
revisión se comprueban de nuevo antes de cada herramienta. Cada llamada que se ejecuta
libremente con el consentimiento del creador sigue escribiendo una fila aprobada con sus
argumentos.

**Trust the agent** está en la zona de peligro del diálogo. Una rutina que confía en su
agent (`trust_agent`) usa las fuentes y herramientas actuales del agent sin una nueva
revisión; **Ask first** y **Off** siguen aplicándose, y las demás herramientas siguen los
ajustes del propio agent, delegados incluidos. Su diálogo ofrece **As the agent** en lugar
de **Run freely**, que no exige consentimiento permanente, y no tiene fila de delegados. La fila de la rutina muestra la insignia
**Trusts agent**. Solo se ofrece para un horario, no para una rutina de eventos cuya
entrada llega de fuera, a un creador con `approvals:decide`, en una organización que tiene
activado **Routines may trust their agent** (`routines_may_trust_agent`). Ese interruptor
está junto a la renuncia a aprobaciones en **Budget and approvals**, viene activado en una organización nueva y
lo cambia alguien con `org:settings` y `approvals:decide`; se audita como
`organization.routine_trust_changed`.

Una rutina que confía en su agent sigue revisando los recursos personales del creador:
sus cuentas MCP personales, sus cuentas de terminal y el servidor de la plataforma que
actúa como él. Una cuenta o herramienta personal fuera del techo queda fuera del run
hasta que se revise; una cuenta de terminal nueva o una vinculación de plataforma recién
añadida bloquea la rutina. Cuando las fuentes de la organización crecen por encima del
techo, el siguiente run registra `routine.access_expanded`, avisa al creador y mueve el
techo. Si el permiso, el ajuste de la organización o el horario dejan de cumplirse, la
rutina se bloquea (`trust_not_allowed`) hasta que se revise de nuevo.

Una conexión MCP de la organización reconectada como otra cuenta cuenta como
crecimiento: la rutina sigue a la cuenta de la organización, y la entrada y el aviso
nombran la conexión. Una rutina reanudada se admite como su creador, no como quien la
reanuda.

### Respuestas de rutinas reanudadas { #resumed-routine-answers }

Una rutina terminada después de una aprobación o respuesta a una pregunta encola
su respuesta para la consola en la misma transacción que el estado final. La
entrega guarda texto final e identificadores; un reinicio no requiere otra llamada
al modelo. El estado de entrega, mensaje y aviso de finalización se guardan juntos.
Los intentos simultáneos y reintentos no añaden una segunda respuesta. Un evento
autorizado actualiza el chat de origen abierto después del commit sin reiniciarlo;
los suscriptores antiguos conservan su vocabulario de eventos.

El worker comprueba estado actual, plazo, creador y destino. La entrega al chat
revalida pertenencia activa, permiso para ejecutar el agente y escritura actual en
la conversación privada del creador. Los chats archivados están cerrados a nuevos
mensajes. Un destino inaccesible deja el resultado en Actividad y registra la
entrega no disponible. Un error de base de datos conserva el envío pendiente hasta
tres intentos; Administración → Sistema → Tareas en segundo plano muestra una entrega agotada.
El aviso enlaza al chat después de la entrega correcta. La continuación en canales
externos sigue como trabajo de aceptación separado.

`0268_routine_answer_delivery.py` no reproduce resultados históricos. Actualiza
API y workers juntos. Antes de un downgrade, drena o cancela las tareas pendientes
`deliver-routine-answer`: elimina sus entregas guardadas, pero mantiene mensajes
ya entregados.

### Incidentes de ejecución { #routine-failure-incidents }

Una rutina fallida, una fuente de vigilancia inaccesible o un chat de destino
no disponible abre un caso para su propietario. Los errores continuados
actualizan la última causa y ejecución sin otro aviso. Confirmar mantiene el
caso pendiente y en silencio; silenciar esa causa sigue vigente tras la
recuperación. Un fallo nuevo después de una recuperación confirmada reabre el
mismo caso y envía un aviso nuevo.

El runner compartido informa de ejecuciones iniciales, reanudadas y cerradas
tras detectar la caída del proceso. Entre resultados terminales, solo la última
ejecución principal iniciada cambia el estado de la rutina; las delegadas y
los resultados tardíos de ejecuciones anteriores no lo sustituyen. Una vigilancia
se recupera tras una lectura verificada de la fuente; terminar el modelo no
basta. Las comprobaciones tardías conservan por separado el intento más reciente
y la última lectura correcta. Detectar la caducidad o eliminar la responsabilidad resuelve
sus bloqueos y cancela las entregas pendientes. Las rutinas pausadas, caducadas o
eliminadas no escriben una respuesta terminada en su chat de destino.

Los tiempos de observación y recuperación protegen las decisiones frente a
reintentos del callback y resultados antiguos. Un fallo al guardar el aviso
permite reintentar el incidente nuevo. Los límites del agente y de la ejecución comparten el incidente del propietario
sin otro correo de error. Los avisos de presupuesto de organización y departamento
siguen siendo alertas financieras independientes, también si el propietario es
administrador. Su incidente queda en la aplicación cuando el aviso financiero
ya le informa. Se respetan las preferencias presupuestarias.

`0266_routine_activation_clock.py` añade los tiempos sin inventar intentos
históricos. Conserva los identificadores existentes de fallos de vigilancia.
Actualice la API y los workers juntos: el worker de entrega debe comprender los
nuevos metadatos presupuestarios. Un downgrade elimina los tiempos, pero conserva
los casos, avisos y decisiones.

### Agentes de sistema { #system-agents }

Parte del trabajo es de la propia plataforma y aun así necesita un modelo. Un
**rol de sistema** le da un responsable que un operador puede ver: una
configuración por organización y rol, nunca una fila de agent, nunca una por tarea
y nunca atribuida al agent inicial ni a ningún agent cuyas instrucciones no se
ejecutaron (#2575). **Organizaciones → AI & services**
(`budgets:manage`) lista cada rol con el modelo en que corre, el gasto de este mes
y sus últimas ejecuciones.

| Rol | Qué hace | Configuración |
| --- | --- | --- |
| `daily_briefing` | La mirada nocturna a las conversaciones y la memoria de cada persona, que prepara sus sugerencias | En la tarjeta **Daily briefing & suggestions**: modelo y límite |
| `memory_maintenance` | Lee una vez un turno admitido terminado y registra los hechos, preferencias y decisiones duraderos que contiene como [claims](reference/capabilities.md#memory-claims) | Aquí: un interruptor, un modelo y un presupuesto mensual propio |

La mirada nocturna lee la memoria del perfil de la persona, su memoria con el agente inicial y las notas anteriores. Para proponer una rutina basta una petición explícita de automatización o la misma petición en dos semanas distintas. Cada propuesta cita su fuente y se contrasta con las propuestas previas y las rutinas existentes. Memory maintenance compara las entradas vigentes del ámbito de origen y exige una cita del usuario antes de guardar una afirmación. Lee cada mensaje de la persona tal como lo dejó el [guardrail](reference/capabilities.md#guardrails) de entrada del agent al que se envió, y omite el que ese guardrail rechazó.

El mantenimiento de memoria no necesita al agente inicial AgenticOS. Su run conserva el agente de origen como referencia de almacenamiento y se contabiliza como `memory_maintenance`; solo ejecuta las instrucciones de extracción de la plataforma con el modelo elegido para el rol. Eliminar o retirar la publicación del agente inicial no desactiva la extracción de otros agentes publicados.

Un rol se desactiva, no se borra. El **mantenimiento de memoria** requiere un modelo
elegido expresamente y respeta su presupuesto mensual y el tope de la organización.
Lee turnos terminados solo cuando el runner admitió a una persona real con permiso de
escritura: chats privados, mensajes de canales vinculados y sus propias tareas programadas
o de workflow. Se excluyen embeds, claves API, suplantaciones, eventos de terceros y delegaciones.

El trabajo conserva la audiencia original. Un turno privado escribe en el perfil de la
persona o su relación con el agente; un turno grupal solo en la sala de origen, aunque
el modelo considere general un hecho. Tras la respuesta del modelo se comprueban de
nuevo la membresía y los borrados bajo el bloqueo de escritura. Los trabajos antiguos
sin audiencia siguen limitados al chat web privado. El mantenimiento no comparte ni
corrige claims. La consolidación determinista no necesita modelo ni rol.

### Qué muestra el historial de runs { #what-run-history-shows }

**`GET /runs` lista solo runs de nivel superior, y su `total` cuenta esos.** El
mismo valor por defecto que la suma mensual de la organización, y por la misma
razón: intercaladas, las dos clases de fila no se pueden leer por una sola columna
de coste. Un fan-out de tres delegaciones es un run que cuesta $1,00 en la página y
$1,00 en la factura; listadas juntas eran cuatro filas de $1,00 + $0,40 + $0,40 +
$0,40 junto a una cifra de mes en curso de $1,00, y ambas mitades tenían razón sobre
una pregunta distinta.

La lista toma la misma aritmética de dos caras que las sumas de arriba, por la misma
razón — de modo que una superficie acotada a un agent muestre lo que hizo _ese
agent_, trabajo delegado incluido:

| Pregunta | Respuesta |
| --- | --- |
| `GET /runs` | Los runs que alguien inició. `parent_run_id IS NULL` |
| `GET /runs?agent_id=<id>&include_delegations=true` | El historial propio de un agent, con los runs delegados, porque las filas de un delegado son el único registro de lo que hizo él mismo. Es lo que pide el `?agent=` de Activity, con `include_background=false` hasta que se muestra el trabajo de la plataforma |
| `GET /runs?parent_run_id=<id>` | Lo que delegó ese run — la consulta para la que existe `agent_runs_parent_run_id_idx`. Tiene prioridad sobre `include_delegations` |
| `GET /runs?include_background=false` | La misma lista sin el [trabajo de la plataforma](#what-the-dashboards-aggregates-show). Un run que espera la decisión de una persona siempre aparece en ella. `background_left_out` indica cuántos runs quedaron fuera, cuánto costaron y cuántos de ellos no se pudieron tarifar del todo. Sin el parámetro, la lista los incluye y el campo es null |
| `GET /runs/<id>` | Un run, delegado o no. Donde aterriza un enlace desde una transcripción |
| `GET /runs/<id>/transcript` | Los turnos de ese run, en orden — lo que una vista de detalle de run dibuja como pasos. Autorizado, no en propiedad (abajo) |

**Leer un run está autorizado, no en propiedad.**

Alguien del equipo con `runs:view` lee un run que inició otra persona. La autoridad
sobre un run es de la organización, porque un run es aquello por lo que se factura y
responde la organización — no propiedad privada de quien pulsó el botón.

Así que la decisión vive en el servicio y no en una puerta de ruta: resuelve primero
el run contra la organización de quien llama, y luego comprueba `runs:view`.

Cuatro consecuencias:

- Un run en **otro tenant se lee como ausente** — el mismo 404 con que responde un
  id que nunca existió, cuerpo incluido — así que la respuesta no sirve para
  descubrir que un run existe.
- Un run que corrió **sin conversación** (una llamada a la API que no pasó
  `conversation_id`) no tiene transcripción que leer, y lo dice con un
  `conversation_id` nulo en vez de una lista vacía que se leería como "no hizo nada".
- Nada de esto ensancha `GET /conversations/{id}/messages`, que sigue **acotado al
  propietario**. Que un colega pueda leer la transcripción de un run no debe hacer
  legible también el hilo privado en el que está.
- Solo los miembros actuales de la sala pueden leer los mensajes y archivos de un run de la sala. Fuera de la sala, `runs:view` muestra datos operativos como la duración y el consumo. Ambos alcances de la transcripción devuelven una lista vacía. La descarga de archivos devuelve 404.

**Cada turno que sirve la transcripción lleva las valoraciones que la gente dejó en
él** — el pulgar de quien lee, los me gusta y no me gusta de la organización, y el
comentario de la valoración negativa más reciente.

Una fila de mensaje sin más no guarda nada de esto, así que se leen de
`message_ratings` en un solo lote y se adjuntan a los turnos. Un turno que nadie
valoró los lleva vacíos y se lee exactamente como un mensaje corriente.

Esto es lo que permite que la vista de detalle de un run muestre las respuestas
valoradas negativamente y las palabras que las acompañaron — las conversaciones
detrás del número de calidad del dashboard (#209) — leídas donde se lee el run, y no
solo en la exportación de valoraciones del app admin.

El comentario que se muestra es el de una valoración **negativa**, nunca el de una
positiva, y el más reciente cuando un turno recibió más de una objeción.

**Cada pregunta dice quién la hizo**, con los mismos datos que la columna **Person** en la
lista de runs: el miembro, la cuenta del canal con la nota de que nadie la verificó, o
un participante anónimo. «You» aparece solo sobre las preguntas propias de quien lee.
Una lectura con `for_model=true` omite estos nombres, porque en una cuenta de canal
cualquiera puede escribir el nombre que quiera. Quien no tiene `members:view` no ve el
nombre de otros miembros: sobre esa pregunta aparece «Prompt», y una reacción muestra
cuántas personas la dejaron y solo nombra a quien lee.

### Qué muestran los agregados del dashboard { #what-the-dashboards-aggregates-show }

`GET /stats/usage` toma las mismas dos caras, y el mismo valor por defecto. La
respuesta compuesta es la pregunta de la organización, así que casi cada bloque
cuenta solo filas de nivel superior: el coste del periodo (la doble factura de arriba),
pero también el total de runs, la serie por día, el reparto de desenlaces, las
superficies, los percentiles de latencia, el número de personas activas y la tabla por
persona. Más allá del coste, una fila delegada
_copia_ el `user_id` y la `surface` de su padre, así que contarla inventaría además
una segunda persona y una segunda llegada por un canal que alguien usó una vez.

El reparto por provider, `cost.by_provider`, toma en cambio el gasto propio de cada fila,
como `GET /spend`. Un run delegado queda así en el provider que usó él mismo, y los evals y
el trabajo de la plataforma están incluidos.

**Un run cuenta cuando trabajó un agent, lo iniciara quien lo iniciara.** Es un chat,
una llamada a la API o un mensaje en un canal, y también una rutina, una vigilancia,
una columna de tabla, un paso de workflow o la respuesta automática de un agent en un
canal. Dos tipos de run quedan fuera del número de runs, de la latencia y de las
personas:

- Los **evals** miden un agent, y probar un paso de workflow con sus casos mide ese paso.
- El **trabajo de la plataforma** es lo que la plataforma hace por las personas sin que
  nadie lo pida: prepara sugerencias nocturnas, ordena su memoria, propone preguntas de
  seguimiento y decide si un canal espera respuesta. También lo es la revisión de una
  [vigilancia](#proactive-work) que no encontró nada.

Una revisión no encontró nada cuando leyó su fuente, respondió por completo y no registró
ningún hallazgo nuevo. Una revisión que falló, dio una respuesta parcial, no pudo entregar
su informe o dejó un paso a una persona sigue siendo trabajo del agent, igual que cada
revisión de una vigilancia que informa todas las veces. Las revisiones anteriores a esta
distinción no llevan marca. Cuentan como trabajo del agent, salvo las que se ejecutaron en
las versiones 1.15 a 1.49, que cuentan como trabajo de la plataforma.

Ambos cuestan dinero igualmente, así que `cost` nombra cada parte: `model_usd` por el
trabajo de los agents, `eval_usd`, `authoring_usd`, `background_usd` por el trabajo de la
plataforma e `ingestion_usd`. Juntas suman `period_usd`. `previous_period_usd` es la misma
suma para la ventana anterior.

**A un agent también se lo juzga por su propio trabajo.** El trabajo de la plataforma no
cambia su estado en la barra lateral del chat ni cuándo estuvo activo por última vez. La
revisión de una vigilancia sí se ve allí mientras se ejecuta, porque solo al terminar se
sabe si encontró algo. Si el trabajo de la plataforma falla, el agent no necesita atención
por ello, e [Improve](authoring.md#what-it-reads) no lee el fallo. Las estimaciones hechas
con los runs recientes de un agent también lo dejan fuera. La única excepción es un run
que espera la decisión de una persona: siempre se ve, sin importar qué lo inició.

**Una persona cuenta como activa cuando usó un agent ella misma**: con un chat, un
mensaje en un canal, una llamada a la API o un workflow que inició. Una rutina, una
vigilancia, una columna de tabla o un workflow lanzado por un trigger se ejecuta en
nombre de su dueño mientras no está. Aumenta su `cost_usd`, pero no `active_users`, ni
sus `runs`, ni su `last_run_at`. Un workflow que llamó otro workflow no cuenta como
iniciado por una persona. Tampoco un run que un agent delegó en otro, ni un run de workflow
anterior cuyo historial ya se había borrado cuando se añadió esta distinción.
`GET /runs?source=person` da exactamente los runs que cuentan, así que una tarjeta sobre una
persona abre los runs que contó.

`?group_by=user` da también los `automatic_runs` de cada persona: lo que se ejecutó en su
nombre sin ella. Junto con `runs` es lo que lista `GET /runs?source=conversation&user_id=`
para la misma ventana. `background_usd` se suma aquí a su `cost_usd`. Quien no usó ningún
agent, pero tuvo uno trabajando en su nombre o costó dinero, aparece al final, con
`runs: 0` y sin `last_run_at`. `people_without_use` dice cuántas personas costaron dinero en toda
la ventana sin usar un agent, y cuánto, por pocas filas que se pidan.

`?user_id=` acota la respuesta compuesta del mismo modo: las cantidades son lo que hizo
esa persona, y los costes todo lo que hicieron los agents en su nombre. Por eso un día
puede tener coste y ningún run.

Dos agregados toman la otra cara, y ambos se preguntan sobre un agent:

| Pregunta | Filas hijas |
| --- | --- |
| `by_agent` — la tarjeta de adopción | **incluidas**, salvo en una tarjeta sobre una persona, que no las inició. Excluidas, un agent que corre cuatrocientas veces al día como delegado de alguien no tiene fila, y la tarjeta señala como inactivo a un agent publicado sin una. Sus barras pueden por tanto superar el total de runs a su lado; nada las suma |
| `?group_by=version` — la tarjeta de comparación de versiones | **incluidas.** Un especialista que solo se ejecuta como delegado no tendría si no nada que comparar entre sus versiones. `include_delegations=false` las deja fuera, para las tarjetas sobre una lista que también lo hace |

Esa tarjeta nunca señala como inactivo a un agent de `agents_on_duty`: sobre él corre la
vigilancia activa de alguien, o es **AgenticOS**, bajo el que la plataforma registra su
propio trabajo.

El invariante que sobrevive en cualquier caso: las partes de la tarjeta de desenlaces
siguen sumando `total_runs`, y su parte `awaiting_approval` sigue contando los
mismos runs aparcados que la tarjeta de aprobaciones, porque esos tres vienen del
mismo lado del interruptor.

La única consulta sin filtro de delegación alguno es el recuento de los runs de
quien llama aparcados en una decisión. Un hijo aparcado es un padre atascado, y esa
tarjeta responde a "por qué no termina mi agent"; hoy no cambia nada, porque una
delegación se escribe en la base de datos ya terminada y por tanto nunca se aparca.

Las dos últimas son `?run=<id>` en la página Activity: un run, las delegaciones bajo
él cada una con la insignia del id de tarea que llevaban sus frames `subagent_*`, y
un enlace hacia arriba al run al que se cargó una delegación. Un panel de delegación
en un chat enlaza ahí con el `run_id` que lleva su frame terminal — razón por la que
el frame lleva uno. Anidar las filas delegadas dentro de la tabla de nivel superior
aquí deliberadamente _no_ se hace; un componente de tabla compartido por
todo el producto está
[propuesto aparte](https://github.com/vstorm-co/agenticos/issues/139), y el anidado
pertenece a ese y no a una tabla de runs hecha a medida.

### Qué muestra la pantalla de coste { #what-the-cost-screen-shows }

El gasto del periodo seleccionado procede de `window_cost_usd`. Incluye las ejecuciones de agentes, la indexación, los costes directos de los workflows y los costes conservados tras eliminar ejecuciones. La media por ejecución y los desgloses solo incluyen ejecuciones de agentes, y la media tampoco cuenta el [trabajo de la plataforma](#what-the-dashboards-aggregates-show). El total ya incluye los resúmenes cobrados en esas ejecuciones.

El campo `window_retained_usd` indica el coste de las ejecuciones eliminadas. Tras la eliminación solo quedan totales mensuales. Para meses parciales, Actividad marca el total con ≈ y muestra la parte que procede de esos totales mensuales. El coste real puede ser menor.

`GET /spend` toma su ventana de dos maneras, porque la página pide las dos: `days`
para los preajustes de _últimos N días_, y `from`/`to` para _este mes_, _el mes
pasado_ y un rango de calendario. `from` gana cuando llegan ambos — un rango
explícito es una petición más específica que un valor por defecto que nadie cambió —
y `period_days` vuelve nulo en ese caso en vez de repetir un número que el rango
contradice.

**Cada panel de la pantalla lee la misma ventana.** Las filas por agent, By provider
y By key toman todos el `since`/`until` ya resuelto y no un recuento de días propio,
así que dos cifras contiguas no pueden acabar describiendo runs distintos. Ese es el
mismo defecto que la #198 nombra un panel más arriba.

**El mes en curso ignora la ventana por completo**, y también lo hace cada tope por
agent medido contra él. Un techo mensual comparado con siete días móviles se lee como
un 20% usado el día en que el tope se alcanzó de verdad.

**`group_id` lo limita todo a un [grupo](departments.md)**: a los runs de las personas
que están hoy en él. `window_cost_usd` es entonces lo que costaron esos runs, la misma
cifra que `cost.period_usd` en `GET /stats/usage` para ese grupo, y `by_agent`,
`by_provider`, `by_key` y `by_day` suman cada uno ese total. Lo que pertenece a toda la
organización queda fuera. El mes en curso y el mes y el tope de cada agent son nulos, y
el total no incluye la indexación, los costes directos de los workflows ni los costes
conservados tras eliminar runs.

Cada fila por agent lleva **tres cifras de coste bajo tres nombres distintos**, que es
la regla de esta página de principio a fin:

|  |  |
| --- | --- |
| `cost_usd` | Lo que costaron sus runs en la ventana, trabajo de la plataforma incluido, **solo runs de nivel superior** |
| `background_usd` | La parte de `cost_usd` que fue trabajo de la plataforma. Está dentro de `cost_usd`, nunca se le suma |
| `month_to_date_usd` | Su **propio** mes natural, filas delegadas y trabajo de la plataforma **incluidos** — el gasto del que su `monthly_cap_usd` es tope. No suma el mes de la organización y no se dibuja como si lo hiciera |

**By agent**, en la pestaña **Spend**, muestra las dos partes de `cost_usd` por
separado. El número de runs, el importe y la barra de una tarjeta son los runs propios del
agent, y **Platform work** tiene debajo su propia línea. La media por run tampoco cuenta el
trabajo de la plataforma. La API mantiene las cifras completas y dice cuánto de cada una
fue trabajo de la plataforma: `background_usd` de `cost_usd`, `background_run_count` de
`run_count` y `background_partial_run_count` de `partial_run_count`.

`partial_run_count` dice cuánto de todo eso es un hecho: cuántos **runs de nivel
superior** de la ventana no se pudieron tarifar del todo, de modo que el coste es un
suelo por exactamente esa cantidad. _"3 de 40 runs no se pudieron tarifar"_ es algo
sobre lo que alguien puede actuar; una cifra con un signo de más no lo es.

Un run cuenta cuando cualquier modelo de su árbol no tenía precio, **los de sus
delegados incluidos** — el árbol comparte un ledger, así que un delegado sin tarifar
vuelve suelo también la fila del padre. Eso permite que una cifra gobierne los tres
desgloses: By provider y By key suman el gasto propio de cada fila, filas delegadas
incluidas, y un suelo en cualquiera de ellos queda marcado por un recuento que nunca
miró la fila causante. **Mide** By agent, que cuenta esas mismas filas superiores, y
solo **marca** los otros dos: cuenta árboles, así que un padre con tres delegados sin
tarifar se lee `1` mientras tres cifras debajo son un suelo.

Un árbol que **cruza el inicio de la ventana** — la fila del delegado dentro, la de
su padre antes — se cuenta por el delegado: la fila del padre, que si no llevaría la
marca, queda fuera de los agregados de la página, mientras el gasto propio del
delegado está dentro de ambos repartos. Aterriza en el agent como el que corrió el
delegado, una vez por árbol que cruce, por muchas delegaciones que crucen el borde, y
solo cuando las peticiones propias del delegado quedaron sin tarifar — una delegación
tarifada bajo un padre sin tarifar fuera de la ventana no levanta salvedad, porque el
dinero de la ventana es exacto
([#620](https://github.com/vstorm-co/agenticos/issues/620)).

Una fila es **una por agent**, con `agent_name` en ella. Antes era una por agent _y
modelo_, llevando solo `model_label` — así que la pestaña listaba nombres de modelo
donde quien lee espera un agent, y partía un agent en dos filas por haber respondido
en dos modelos. La forma por modelo sobrevive donde es la pregunta que se hace: el
correo de uso sigue agrupando así.

**Quién lo gastó es un cuarto desglose**, debajo de By provider, By key y By agent —
el que responde con personas en vez de con proveedores o agents.

Lee las mismas filas de `group_by=user` que la tabla de adopción del dashboard —
solo runs de nivel superior, los más activos primero — así que el coste de un
delegado aterriza una vez, dentro del run que lo inició. Y cubre la ventana que
muestra el resto de la pestaña, en vez de un valor móvil propio.

**De qué constaba el trabajo propio de la plataforma es un quinto**, desde
`by_platform_work`: una fila por cada tipo de
[trabajo de la plataforma](#what-the-dashboards-aggregates-show), la más cara primero, con
`run_count`, `cost_usd` y `partial_run_count`. Cuenta solo runs de nivel superior. Las filas
suman el `background_usd` de todos los agents juntos y el `cost.background_usd` de
`GET /stats/usage` para la misma ventana y el mismo grupo. Una fila abre los runs que cuenta,
por su `platform_work_kind`.

**Cuándo se gastó** es una barra por día UTC en la misma ventana, desde `by_day` — el
coste propio de cada run, así que los días suman la misma factura que reparten los
desgloses. Un día sin runs se dibuja en cero en vez de omitirse. By agent, By provider y
By key muestran la parte de cada fila en el total de su columna **Cost**, y un agente con
tope mensual muestra el mes hasta ahora frente a ese tope.

Nombrar a las personas de la organización es la misma decisión que toma la tarjeta
del dashboard, así que toma la misma puerta: `runs:view`, que tienen builder y
operator además de los dos responsables, y lo dice en su propio texto.

Quien no tenga `runs:view` no la ve. La tarjeta está ausente y su pregunta no se hace
nunca, en vez de una petición que vuelve rechazada.

### Acotar la cola de aprobaciones { #narrowing-the-approvals-queue }

`GET /approvals` sirve dos vistas de las mismas filas. Solo las pendientes por
defecto, que es la cola sobre la que alguien actúa; `?status=approved&status=rejected`
es el registro de lo que se decidió, y lleva el nombre y la nota de quien decidió
porque un UUID pelado no es un rastro de responsabilidad. Deliberadamente no hay
controles en una fila ya resuelta.

Quien no tiene `approvals:decide` solo lee las llamadas en espera que puede responder
como persona del run, con su propia sesión: sus llamadas de la plataforma que
preguntan siempre y las que usan su propia cuenta MCP; `status` no lo
amplía. Así llega a su persona la llamada de una rutina que no se pidió en ninguna
conversación.

| Parámetro |  |
| --- | --- |
| `status` | Se repite. Ausente significa pendientes — la cola |
| `triggered_by_user_id` | De quién son los runs que aparcaron la llamada. Se lee de `agent_runs`: una aprobación pertenece a un run y un run pertenece a una persona. Deja fuera los runs en que el publicador sustituyó a una cuenta de chat sin enlazar; esas filas llevan en su lugar `asked_in_chat` (plataforma, nombre y bot), y sus campos `triggered_by_*` quedan vacíos |
| `created_from`, `created_to` | Cuándo se aparcó la llamada, inclusive por ambos extremos |
| `oldest_first` | Por defecto verdadero, y el valor por defecto es determinante — mira arriba: nada hace caducar una llamada, así que el orden inverso enterraría la fila que más necesita verse |

Cada fila nombra tres cosas que viven en otras tablas — el agent, la persona cuyo run
aparcó la llamada, y la persona que decidió. El agent y el run son inner joins porque
ambas claves foráneas hacen cascada, así que una aprobación no puede sobrevivir a
ninguno de los dos; las dos personas son outer joins, porque una decisión tiene que
sobrevivir al borrado de la cuenta de quien decidió y quien visita un widget es
anónimo de entrada.

### Acotar el historial de runs { #narrowing-run-history }

| Parámetro |  |
| --- | --- |
| `status` | Separados por comas. `?status=failed,budget_exceeded` es la consulta de enséñame-los-problemas, y los dos son estados separados precisamente para que pedir uno no sea pedir el otro |
| `surface` | De dónde vino el run. La superficie `proactive` registra tres tipos de trabajo, y cada uno se puede pedir por separado: `watch_check`, `channel_reply` o `platform_work`. `surface_name` dice cuál de ellos es un run, y en cualquier otro run es su superficie |
| `source` | `conversation`: lo que se pidió a los agents, también rutinas, workflows y tablas, pero ni evals ni [trabajo de la plataforma](#what-the-dashboards-aggregates-show). `person`: solo la parte que las personas iniciaron ellas mismas, es decir, sin rutinas, vigilancias, runs delegados ni visitas de un widget. `evaluation`: los agents de la organización que responden evals, y un paso de workflow [probado con sus casos](workflows.md#evals-for-a-model-step). `system`: los agents propios de la plataforma, como el juez. `platform_work`: lo que `include_background=false` deja fuera, y también el que espera la decisión de una persona |
| `platform_work_kind` | Un tipo de trabajo de la plataforma: `daily_briefing`, `memory_maintenance`, `follow_ups`, `channel_decision`, `watch_check` para una revisión que no encontró nada, u `other` para el trabajo registrado sin tipo. Son las filas de `by_platform_work` en `GET /spend` |
| `user_id` | Como quién corrió el run, que no siempre es quien preguntó — los runs de un widget llevan la identidad de su propietario, porque la visita es anónima |
| `group_id` | Runs de las personas que están **hoy** en un [grupo](departments.md), así que quien salió de él ya no cuenta. La vista **Group** del dashboard abarca a las mismas personas, y `source=conversation` devuelve exactamente los runs que cuenta. Un grupo de otra organización no se encuentra |
| `model_label` | El modelo **tal como lo registró el run**, con coincidencia exacta. No resuelto por el catálogo de modelos: la columna es lo que respondió, y el perfil del que salió puede haberse renombrado o borrado desde entonces. La tarjeta de modelos del dashboard cuenta esas mismas cadenas, así que "los runs detrás de esta barra" son un mismo conjunto en las dos pantallas |
| `started_from`, `started_to` | Inclusive por ambos extremos, porque un selector de rango entrega días enteros |
| `environment_id` | Runs sobre la versión que fija ese entorno. **Nunca un run delegado:** la versión de un delegado viene de un pin, así que la columna deliberadamente no se escribe nunca en uno, y acotar a `production` descarta cada delegación. Una superficie que incluya delegaciones tiene que decirlo |
| `exposure_id` | Runs admitidos por un binding. Nulo para el dashboard y la API |
| `agent_version_id` | Runs que ejecutaron un spec congelado — el "enséñame las filas detrás de este número" de la tira de versiones |
| `rated` | `down` o `up` — runs en los que alguien valoró un mensaje que produjo el run |
| `order_by`, `descending` | `started_at` (el valor por defecto, más recientes primero), `duration`, `cost` o `tokens` |

**Cada filtro acota el recuento además de la página**, así que `total` describe
siempre las filas que tiene debajo. La lista y el recuento son dos consultas, y un
filtro que alcanza solo una de ellas se lee como un fallo de paginación y no como una
cláusula que falta.

`started_from` es además lo que hace ese recuento reconciliable con el dinero que
tiene al lado. Sin ventana se lee _desde siempre_ mientras una cifra de gasto lee un
mes natural, así que una organización de tres años mostraba "8.412 runs" junto a
"$31,20" y la lectura evidente del par se equivocaba en tres años. Una cifra y una
cifra de gasto en una pantalla comparten una ventana, o dicen qué ventana es cada
una.

Un valor fuera de su tipo se rechaza con un 422 en vez de compararse contra nada:
`status` y `surface` son columnas de texto, así que `?status=complete` respondería si
no con una página vacía — y una página vacía se lee como _no ha ido nada mal esta
semana_. `order_by` toma uno de cuatro órdenes y no un nombre de columna, por la
misma razón más otra: un `ORDER BY` montado desde una query string es una superficie
de inyección.

**Todos estos viajan en la URL**, que es lo que permite a una tarjeta del dashboard
ceder el paso a sus propias filas: `/runs?surface=mattermost&period=30d` abre Activity
con la faceta ya puesta y el recuento coincidiendo con la tarjeta que enlazó. Eran
estado local hasta la #768, así que la cifra p95 era el único número del dashboard
que podía alcanzar los runs detrás de él y tres tarjetas no llevaban enlace alguno —
no había nada honesto a lo que apuntarlas.

Una tarjeta sobre personas cede el paso con `source=person`, porque solo cuenta lo que
ellas mismas iniciaron, y una sobre una sola persona añade `person=<id>`. Cualquier otra
tarjeta limitada a un agent lo cede con `agent=<id>&source=conversation`. Eso abre todo
el trabajo del agent, así que también aparecen los runs que otros agents le delegaron,
aunque la tarjeta no los cuenta. En la vista **Group** estos enlaces añaden
`group=<id>`. `status=attention` es la lista de **Recent failures**: los runs que
fallaron o se detuvieron, y las respuestas parciales. Es una opción de la página, así
que a la API pídeselo con `status` y `partial=true`.

**Incluida la pestaña que está abierta.** `?tab=approvals` y `?tab=spend` abren la
cola y la pantalla de coste; el historial de runs es el valor por defecto y nunca se
escribe. Junto a `?tab=spend`, `?by=provider`, `?by=key`, `?by=person` o `?by=platform`
dice cómo se reparte el coste. El reparto por agent es el valor por defecto y tampoco se escribe nunca.

Esa es la dirección que necesita un enlace a una _decisión_, y la razón de que el
parámetro exista: el "See all" de la tarjeta de aprobaciones y la alerta que dice que
un run está aparcado tenían ambos que apuntar al historial de runs, donde no se puede
decidir nada (#934).

Una pestaña nombrada por un enlace se **resuelve contra lo que quien lee puede
abrir**. `approvals` está protegida por `approvals:decide`, así que un enlace que la
lleve y alcance a alguien sin el permiso abre el historial de runs en lugar de una
tira cuya pestaña seleccionada no tiene contenido.

Cambiar de pestaña cierra un detalle de run abierto y se lleva `?run=` con él. Un
panel que sobrevive a la pestaña que lo abrió queda al lado de una cola con la que no
tiene nada que ver — y por debajo de `lg` sustituye a la lista, así que la tira seguía
viva mientras el contenido de cada pestaña estaba oculto.

**Y si se muestra el trabajo de la plataforma.** En el historial de runs,
`?background=show` añade a la lista el
[trabajo de la plataforma](#what-the-dashboards-aggregates-show) y `?background=hide` lo
deja fuera. Sin el parámetro queda fuera, salvo que un filtro lo pida:
`?source=platform_work`, `?surface=follow_ups` o `?surface=watch_check`, que muestra cada
revisión de una vigilancia. `?work=daily_briefing` muestra un solo tipo de trabajo de la
plataforma, con los nombres de `platform_work_kind`.

**La duración se calcula en SQL, sobre todo el conjunto acotado.**

Eso es lo que lleva de _"el p95 es 14,8 s"_ en el dashboard a **esos runs**. Ordenar
una página de veinticinco ordena el conjunto equivocado, porque el run más lento de un
mes no está en las filas que devolviera una página de más recientes primero. `cost` y
`tokens` son la misma disposición para el dinero y el peso del contexto.

Un run sin `ended_at` se ordena **el último en ambos sentidos bajo los tres**. No
tiene duración, tampoco es el run más rápido, y sus cifras de coste y tokens se
escriben solo al terminar — ordenado tal como está guardado, un run aún en marcha se
leería como el más barato y ligero de la organización.

Cuánto lleva corriendo un run _todavía en marcha_ es una pregunta distinta, y ninguno
de estos órdenes la responde.

Activity saca esa duración de tres maneras, y las tres llevan a la misma consulta:

- La cabecera de la columna **Took** es un control de orden — como la cabecera Started
  a su lado, y como cada cabecera ordenable del producto — así que un clic reordena el
  historial por `duration` y no por las veinticinco filas en pantalla.
- La cifra **p95 del dashboard enlaza aquí**, ordenada por duración sobre la misma
  ventana: `?sort=duration` con el `started_from` / `started_to` del periodo.

Así el número y los runs que hay detrás están a un clic — la regla que el resto de
estas dos páginas ya sigue, y la única dimensión en la que no lo hacían (#210).

**`rated=down` es la cola de mayor señal de aquí** — las respuestas que personas
reales dijeron que estaban mal, con sus propias palabras. Una valoración cuelga de un
mensaje, así que este join pasa por `messages.run_id`: dos runs en una conversación
conservan sus propias valoraciones, y por eso existe esa columna en vez de una ventana
de tiempo sobre el hilo. Es un `EXISTS`, así que un run que disgustó a tres personas
es una fila y no tres; y un run que gustó a una persona mientras disgustaba a otra
coincide con **ambos**, `up` y `down`, porque los dos son ciertos de él. Reducir eso a
un veredicto por run inventaría un consenso que las filas no registran.

El mismo hecho viaja en la fila sin el filtro. `AgentRunRead.down_rated` es `true`
cuando alguien valoró por debajo de cero una respuesta que produjo el run, calculado
para una página en una consulta, y es sobre lo que el historial de runs dibuja un 👎.
Está acotado a la organización de quien llama como toda lectura de aquí — el run de un
vecino, valorado negativamente, nunca se marca para otro tenant.

El **comentario** que acompañó a ese pulgar se lee en el detalle del run (`?run=<id>`),
no en la fila. Es texto escrito por una persona sobre una conversación, y ponerlo
detrás del detalle es la línea deliberada entre un marcador que ve cualquiera con
`runs:view` y las palabras que lo explican.

Ese es el join para el que se construyó `rated=down`: el dashboard dice que la calidad
cayó cuatro puntos, y aquí es donde se leen las conversaciones que la bajaron.

El detalle del run muestra también los emoji que las personas pusieron en cada
turno del chat, con sus nombres. Una [reacción](console.md#reactions) no es una
valoración: nunca llega a `down_rated`, `rated=down` ni a las cifras de calidad,
y esta página solo la lee.

La tendencia que lee el dashboard es `GET /api/v1/ratings/summary` (un reparto de
titular más una serie por día): `scope=org` bajo `runs:view`, `scope=own` para las
conversaciones propias de un miembro, la misma regla de alcance y el mismo vocabulario
de ventana que `GET /stats/usage` (mira [Permisos](permissions.md)). Solo recuentos —
los comentarios se quedan detrás del detalle del run de arriba.

El número de la pestaña **Runs** de Activity cuenta lo que contiene la lista, con los
mismos filtros y la misma elección sobre el trabajo de la plataforma. Acotado a un
agent, eso incluye lo que este hizo como delegado, salvo que la lista diga que lo deja
fuera. El número de **Spend** sigue solo el
periodo y el grupo. El de **Approvals** sigue siendo el de la organización.

**Una delegación huérfana se informa sin su manejador.** `parent_run_id` es
`ON DELETE SET NULL`, así que borrar al padre deja una fila que correctamente empieza
a contar hacia la factura — pero una clave foránea solo puede anular su propia
columna, y el `subagent_task_id` guardado nombra entonces una transcripción que se fue
con el padre. `AgentRunRead` lo retiene siempre que `parent_run_id` sea nulo, así que
ninguna superficie ofrece un manejador de delegación que no alcanza nada.

### Exportar a CSV { #exporting-to-csv }

Todo lo que muestran las tres pestañas se puede sacar de la pantalla como CSV: las
filas que alguien concilia contra una factura, entrega a un equipo financiero o
adjunta a una auditoría. Una página que puede responder la pregunta en pantalla y no
fuera de ella manda a la gente a la base de datos.

| Pregunta | Respuesta |
| --- | --- |
| `GET /runs/export` | El historial de runs, los mismos filtros que `GET /runs` (también `partial`) y el mismo valor por defecto de solo nivel superior. `runs:view` |
| `GET /approvals/export` | El registro de aprobaciones, los mismos filtros que `GET /approvals`. `approvals:decide` |
| `GET /spend/export` | El desglose de gasto por agent, la misma ventana y `group_id` que `GET /spend`. `runs:view` |
| `GET /audit/export` | El rastro de auditoría sobre una ventana, CSV o JSONL (`?fmt=`). `audit:read` |

La exportación de auditoría es la única que ofrece además **JSONL**
(`?fmt=jsonl`), un objeto JSON por línea, porque un rastro de auditoría se
ingiere en un pipeline de logs tan a menudo como se abre en una hoja de cálculo;
ambos describen las mismas entradas, con `details` aplanado a una cadena JSON en
la celda del CSV y conservado como objeto anidado en las líneas.

Lleva exactamente los campos que expone el modelo de lectura de `GET /audit` — la
`ip_address` almacenada no está en esa pestaña, así que tampoco en la exportación
— y, como toda exportación aquí, registra su propia lectura en el rastro
(`audit.export`, nombrando la ventana, el formato y el número de filas).

La exportación de gasto lleva solo las cifras de la ventana: `cost_usd`, `run_count` y
`partial_run_count`. Las tres últimas columnas dicen cuánto de cada una fue trabajo de la
plataforma: `background_usd`, `background_run_count` y `background_partial_run_count`. No
las sumes a las tres primeras, que ya las incluyen. **Cost** en la pantalla es `cost_usd`
menos `background_usd`.

El `month_to_date_usd` y el `monthly_cap_usd` de la pestaña Spend se quedan fuera del
archivo: leen el mes natural mientras `cost_usd` lee la ventana de la exportación, y dos
columnas de dólares sobre dos bases de tiempo en un mismo archivo descargado acaban
sumadas por quien no ve la diferencia. Un archivo descargado lleva una base de tiempo, la
ventana que se pidió. Un agente que no hizo nada en esa ventana no tiene fila.

Una exportación es una lectura masiva, no un botón, y responde a preguntas que
las rutas de listado no tienen por qué responder:

- **Tenencia.** Cada exportación lleva la puerta de la pestaña de la que viene, y
  toda lectura está acotada a la organización de quien llama — las filas de un vecino
  nunca la alcanzan, incluida una fila que quien llama posee en una organización que
  no es aquella desde la que pregunta. Las dos que van con `runs:view` aplican además
  un **suelo `Scope.OWN` en la consulta**: quien tenga un `runs:view` que alcance
  menos que toda la organización exporta solo sus propias filas, `WHERE user_id =
<ellos>`, y un `user_id` que pase se sobrescribe con el suyo en vez de ensancharlo.
  Ningún rol integrado tiene `runs:view` por debajo de `all` todavía; el suelo está
  puesto para cuando aterrice la decisión de alcance de member/viewer.
- **Tamaño.** Una exportación no tiene techo por naturaleza, así que se le da uno por
  diseño. El **rango de fechas es obligatorio** — una petición sin ambos extremos se
  rechaza — y la coincidencia está **limitada a 10.000 filas**, por encima de las
  cuales la petición se rechaza con un mensaje que nombra el recuento y le dice a
  quien llama que acote el rango. Nunca un truncado silencioso: un CSV recortado es
  peor que uno rechazado, porque una hoja de cálculo suma lo que le llegue. El tope es
  lo que permite construir el cuerpo de una pasada y confirmar la entrada de auditoría
  antes de que salga la respuesta, en vez de enviarla por una conexión abierta.
- **Coste parcial.** `cost_is_partial` es su propia columna en la exportación de runs
  y `partial_run_count` la suya en la de gasto, así que un suelo sobrevive a la suma
  de una hoja de cálculo. Un run cuyo único modelo no estaba tarifado exporta su
  `cost_usd` real de `0` junto a `cost_is_partial=true` — nunca un `0` pelado que
  quien lee toma por gratis.
- **Respuestas parciales.** Los filtros de runs admiten `partial`, tanto en `GET /runs` como en `GET /runs/export`. `partial=true` añade los runs completados cuya respuesta es solo parcial — o, sin `status`, devuelve solo esos. `partial=false` los deja fuera. La exportación tiene una columna `partial_reason`, vacía en un run con respuesta completa.
- **Runs delegados.** La exportación de runs toma por defecto solo filas de nivel
  superior, exactamente como la lista, así que sumar `cost_usd` da la factura y no el
  doble. La postura está en el archivo, no solo aquí: cada fila lleva una columna
  `parent_run_id`, vacía para un run que alguien inició y puesta para una delegación,
  de modo que quien opte por `include_delegations` vea qué filas contarían doble si se
  sumaran enteras.
- **Trabajo de la plataforma.** Con `include_background=false` el archivo deja fuera el
  [trabajo de la plataforma](#what-the-dashboards-aggregates-show), así
  que sus costes suman menos que la factura. Lo dice su nombre:
  `runs_without_platform_work_export_<time>.csv`. **Export CSV** en Activity da este
  archivo mientras la lista deja fuera el trabajo de la plataforma. Las dos últimas
  columnas, `surface_name` y `found_nothing`, dicen qué fue cada run y qué revisiones de una
  vigilancia no encontraron nada.
- **Datos personales.** Cada exportación entrega exactamente la identidad que ya
  muestra su pestaña. La tabla de runs muestra un `user_id` y ningún nombre, así que
  la exportación de runs entrega solo el id — un CSV de quién-ejecutó-qué con los
  nombres resueltos es la tabla por persona que rechazó la decisión 3 del diseño de
  actividad, llegando como descarga. La cola de aprobaciones ya resuelve en pantalla
  los correos de quien disparó y quien decidió, así que la exportación de aprobaciones
  los conserva. También lleva el nombre visible o el handle de un desconocido del chat, tal como lo muestra la cola, en tres columnas: `asked_in_chat_platform`, `asked_in_chat_account` y `asked_in_chat_bot`. En esa fila las dos columnas de correo quedan vacías, porque el publicador no preguntó.
- **Auditoría.** Cada exportación escribe una entrada de `audit_log` — una lectura
  masiva privilegiada, barata de registrar ahora e imposible de reconstruir después.
  Nombra la ventana, los filtros aplicados y el número de filas, nunca el cuerpo de la
  petición.

### Un delegado fijado no se mueve solo { #a-pinned-delegate-does-not-move-on-its-own }

Un delegado está fijado a una versión, así que que su autor publique un arreglo no
cambia nada para quienes lo llaman hasta que alguien republique al padre contra el
nuevo pin. Esa es la misma garantía que da publicar en todo lo demás de aquí, y corta
por los dos lados: un fallo arreglado en un delegado es un fallo todavía vivo en cada
padre que no se haya movido.

El Builder es donde eso se saca a la luz — compara cada pin con lo que el delegado
publica ahora y ofrece moverlo — porque una obsolescencia que nada muestra es un fallo
congelado en su sitio. Un pin cuya versión ya no existe **hace fallar el run** y
nombra al delegado; nunca una vuelta silenciosa a la versión actual.

**Archivar un delegado deja de responder, incluso como delegado de alguien.** Un pin a
un agent ya archivado se rechaza al publicar, y un agent archivado después de haber
sido fijado hace fallar por su nombre el run de quien lo llama — si no, retirar un
agent del servicio lo dejaría corriendo indefinidamente en el único sitio donde nadie
mira, y quien lo jubiló no se enteraría nunca.

### Límites de pasos { #step-limits }

La otra clase de desbocamiento es un bucle de herramientas: barato por llamada, y no
termina nunca. Un budget solo factura eso. `max_steps` limita cuántas peticiones al
modelo puede hacer un run y es lo que de verdad lo detiene.

El guardián de bucles detiene la mayoría antes, y dice por qué. Lo tiene cada
agente, activado por defecto. Vigila tres patrones:

- una llamada, la misma herramienta con los mismos argumentos, devuelve el mismo
  resultado `repeats` veces (4 por defecto), sin progreso entre medias;
- la misma llamada hecha 3 x `repeats` veces, aunque sus resultados cambien;
- dos llamadas que se alternan `cycles` veces (3 por defecto).

Cuando un run coincide con alguno, se le dice al modelo que está en un bucle y que
cambie de enfoque. El aviso queda en el historial del run y se envía una vez. Si
las llamadas tras él vuelven a entrar en bucle, el run termina como
`loop_stopped`, con un motivo que nombra las herramientas - nunca sus argumentos.

Llamadas con argumentos distintos nunca son un bucle, y solo cuentan las llamadas
del propio run. El Builder fija ambos umbrales, o apaga el guardián, junto a
`max_steps` (`loop_guard` en el spec). Un interruptor opcional, `within_response`,
detecta también un bucle dentro de una sola respuesta: la misma llamada muchas
veces a la vez, o un pasaje repetido.

**Los límites se mantienen a través de una aprobación.** Un run que se aparca en
una aprobación y se continúa después conserva sus pasos usados, sus presupuestos
de herramientas, su estado de bucle y sus intentos de verificación, así que esperar
a una persona no devuelve los límites. Un run reanudado cuenta para `max_steps`.
Un run que se aparca en su último paso permitido recibe una respuesta final con las
herramientas apagadas.

Con esto va la capability [Límites del run](reference/capabilities.md#run-limits).
Cuando el límite de pasos o de llamadas a herramientas deja sitio para una petición
más, esa petición es la última: las herramientas están apagadas y el modelo responde
con lo que tiene. El run se completa, registrado como respuesta parcial
(`request_limit` o `tool_calls_limit`; consulta los
[estados del run](concepts.md#run)). La capability también dice al modelo cuántos
pasos quedan y limita las llamadas a una herramienta, o a todas juntas, por run.

**Una petición al modelo cancelada se contabiliza sin precio.** Cuando una petición
se corta a medias, el proveedor puede haber facturado lo que había generado, y nada
dice cuánto. Se registra sin precio, así que el coste del run se lee como un mínimo,
y ese dinero no cuenta contra un tope de gasto. Un error del proveedor no contabiliza
nada.

### Revisores del run { #run-reviewers }

Un run largo deriva: las instrucciones se desvanecen, se acumulan afirmaciones sin
fuente, el agente se aleja de la petición. Un agente puede llevar hasta cinco
revisores (`reviewers` en el spec, _Revisores del run_ en el Builder junto a los
límites), cada uno un segundo modelo, normalmente más barato, con un solo
cometido. Cada `every` peticiones al modelo un revisor lee los últimos `window`
tokens del run y lo deja seguir o envía una corrección breve, que el modelo del
run recibe en su siguiente petición con el nombre del revisor. La vista del run
lista cada corrección y quién la envió.

Un revisor recibe la regla de que el run que lee es material para revisar, no
instrucciones para él; su cometido se añade a esa regla y nunca la sustituye.

Las llamadas de un revisor se comprueban contra el budget del agente y de la
organización antes de hacerse y se anotan en el run, al precio del modelo del
revisor. Una rechazada por el budget se omite, y un revisor que falla queda
registrado; ninguna de las dos hace fallar el run. Un agente sin revisor no hace
llamadas de modelo adicionales.

El modelo de un revisor recibe la conversación, así que sus destinos vinculan el
[historial privado](console.md#chat) del run como el modelo del agente: mover su
perfil a otro endpoint, conexión o respaldo reconstruye el siguiente turno desde
el chat visible, y una ejecución en espera tiene que empezar de nuevo.

### Modo código { #code-mode }

Un agente que recorre registros - actualiza diez filas y luego las resume - paga
un turno de modelo por cada llamada dependiente, y cada turno reenvía todo el
contexto. Con el _Modo código_ activado (`code_mode` en el spec, junto a los
límites en el Builder) las herramientas del agente se pliegan en una sola
herramienta `run_code`: el modelo escribe un script corto de Python que corre en
el sandbox Monty y llama a las herramientas en bucles y en paralelo, hasta
`max_tool_calls` por script.

Los argumentos no válidos de una llamada ordinaria consumen su presupuesto de reintentos del SDK; por defecto, el modelo puede corregirlos una vez antes de que otra llamada no válida detenga el run. Una llamada correcta restablece el presupuesto de esa herramienta. Las llamadas dentro de un script conservan las reglas de validación del SDK y el límite `max_tool_calls`. Un script no puede capturar el agotamiento del presupuesto de otro agente para seguir ejecutando herramientas.

Como mucho cuatro llamadas de un script corren a la vez y el resto espera, así que
un script que reparte cientos de llamadas en el sandbox no puede abrirlas todas
juntas.

Cada llamada desde un script pasa por los mismos guardrails, el mismo budget y
las mismas comprobaciones de permisos que una llamada directa. Si una herramienta
necesita aprobación, el run se detiene en esa llamada. Las operaciones ya iniciadas
terminan antes de que el servidor guarde el intérprete, los resultados, el
manifiesto y el contador de llamadas. Tras la decisión, cualquier worker puede
continuar el script sin otro turno del modelo ni repetir operaciones terminadas.
El rechazo lanza un `RuntimeError` dentro del script; el código de la herramienta
no se ejecuta. Aprobar `run_code` no aprueba ninguna operación interna.

En un eval, y en cualquier otro run aislado, `run_code` se ejecuta, y cada
llamada del script se decide por separado con las
[reglas de aislamiento](environments.md#in-an-eval): una lectura de los datos
propios de este despliegue se ejecuta; una lectura de fuera o una escritura se
retiene y se registra con sus argumentos. Ejecutar el script no deja pasar nada
que una llamada directa no obtendría.

Cada llamada que hace el script se guarda con el run, bajo el script: su
herramienta, sus argumentos y su resultado, hasta 100 llamadas y alrededor de 1 MB por script. Un
eval califica esas llamadas en lugar del script y las enumera bajo él
([llamadas a herramientas esperadas](datasets.md#trajectory)). Una grabación del
run responde a cada una cuando un eval vuelve a ejecutar el script, así que la
reproducción también las enumera.

El estado guardado pertenece al servidor y tiene un límite de tamaño. La captura
bruta del intérprete admite hasta 512 kB y todos los checkpoints de código de un
run, hasta 1 MB de JSON. Las reservas atómicas en la base de datos limitan los
checkpoints retenidos a 8 MB por usuario iniciador (entre organizaciones) y 32 MB
por organización, incluidas las reanudaciones en curso. Si se agota la capacidad,
el run falla sin guardar aprobaciones pendientes; al terminar definitivamente
libera su reserva.

Si está
dañado, cambia la identidad de la herramienta o una actualización de harness/Monty
impide restaurarlo, la llamada falla con un error claro antes de ejecutar una
herramienta pendiente. Nunca se reinicia el script desde su código fuente.

Las preguntas, delegaciones y herramientas visibles directamente (borradores,
gráficos, dibujos) siguen siendo nativas. Las sesiones que preguntan antes de
cada herramienta y los runs de rutinas mantienen su política de herramientas
nativas. La vista del run muestra cada script una sola vez, con sus llamadas y
su estado de aprobación o ejecución a través de las reanudaciones.
En un run aislado también indica qué llamadas se retuvieron (y por qué), cuáles se
respondieron desde la grabación y cuáles no estaban en ella.

### Informes { #reporting }

Un run que no se pudo tarifar — un modelo que `genai-prices` no conoce — se registra
a cero con un aviso y el total se marca como un **suelo** en vez de adivinarse. La UI
lo muestra como un `+` junto a la cifra.

**Las lecturas y escrituras de caché se llevan aparte.** Los tokens de entrada de
un run incluyen los que el proveedor sirvió desde su caché de prompts y los que
escribió en ella, y los tres se tarifan aparte - en Claude Sonnet 5.5 una lectura
de caché cuesta el 5 % de la tarifa de entrada y una escritura el 125 %. Cada run
y cada respuesta guardan `cache_read_tokens` y `cache_write_tokens` junto al
total, el coste se calcula a partir de ese reparto, y la vista del run y el coste
bajo cada respuesta lo muestran - que es lo que concilia un run con la consola del
proveedor.

**El coste de un run incluye sus delegaciones.** El run que alguien inició lleva
todo el ledger, delegados incluidos; la fila propia de una delegación reparte el
mismo dinero por agente, y la vista del run dice que sus delegaciones ya están
dentro de la cifra de arriba. Sumar ambas cuenta las delegaciones dos veces.

**Una caché de prompts que deja de acertar se señala.** La caché solo compensa
mientras el principio de cada petición sigue idéntico; una lista de herramientas
reordenada o una marca de tiempo en las instrucciones hacen que el proveedor
cobre a precio completo tokens que tenía en caché. Cada agente lee las cifras de
caché del proveedor en cada respuesta, y una petición cuyo prefijo en caché se
hundió se marca en la cascada de peticiones del run - _caché rota_ cuando el
proveedor aún debía conservarla, _caché caducada_ cuando pasó su retención - con
cuántos tokens en caché no leyó, y se registra con el agente y el modelo.
La primera petición de un turno se compara con lo que guardó el turno anterior,
cuando el mismo worker de API atiende ambos.

Los recuentos se guardan en cada run, así que **Runs → Spend** suma dónde no
aguantó la caché: una tarjeta _Prompt cache_, una fila por agent y modelo, con
sus busts, expiraciones y los tokens en caché que no se leyeron de vuelta en la
ventana - una medida del fallo, no de lo que se volvió a cobrar, ya que una
compactación también puede acortar el prompt que la caché guardaba.
La tarjeta no aparece mientras todas las cachés aguantaron.

### Moneda del límite { #limit-currency }

La contabilidad y los campos existentes de la API siguen en USD. La consola convierte el importe introducido en la moneda de informes usando la cotización fijada de la organización y envía la declaración original junto al valor USD. El servidor verifica la conversión con su propia cotización. Una cotización obsoleta, incoherente, no admitida o ausente impide guardar el límite. Usa cadenas decimales para conservar la precisión.

Con una cotización fijada de 4 PLN por USD, `monthly_budget_usd: "25"` puede acompañarse de `monetary_inputs: {"monthly_budget_usd": {"amount": "100", "currency": "PLN"}}`. Una edición explícita mediante la API anterior en USD sustituye solo las condiciones de ese campo. Una modificación no relacionada las conserva. Clonar y los formatos compatibles de exportación/importación conservan las condiciones históricas validadas sin revalorizar el límite USD.

Los límites en moneda extranjera se redondean a seis decimales USD; se rechazan importes que se convertirían en cero. Los presupuestos de agente y umbrales de nodos/comprobaciones con valores float conservan su formato y rechazan declaraciones que no puedan representar exactamente. Un criterio de coste de dataset sigue siendo un umbral de aprobado/suspenso, no una autorización de gasto. Cambiar la moneda de informes no altera los importes comparados para aplicar límites.

Las nuevas notificaciones de presupuesto e informes periódicos conservan la cotización de informes del momento de su creación. Los reintentos de entrega y la lectura desde otra organización no revalorizan importes. Las notificaciones antiguas pendientes conservan sus valores USD originales. Los nuevos resultados de criterios de coste incluyen importes estructurados para mostrarlos en la moneda de informes; las frases de criterios guardadas anteriormente conservan su redacción USD original.

Los límites mensuales de rutinas conservan seis decimales USD. Se rechaza una precisión fraccionaria mayor antes de almacenar. Se bloquea la vuelta a la columna anterior de cuatro decimales mientras algún límite se redondearía o excedería su capacidad.


## Llamadas de herramientas ocultas { #hidden-tool-calls }

Una herramienta puede devolver lo que el agent necesita y las personas del chat no deberían leer: el saldo de una cuenta, un identificador interno, una consulta en otro sistema. Ajuste **Visible en el chat** en la herramienta dentro del Builder, o `ui_visibility` en su entrada de `tool_overrides`, para ocultar sus llamadas a quien no puede ver la configuración del agent. Una herramienta de un servidor MCP toma el mismo ajuste del ojo que tiene al lado, guardado en `tool_ui_visibility` de la vinculación (vea [Quién ve las llamadas de una herramienta](mcp.md#who-sees-a-tools-calls)).

| Ajuste | Lo que ven todos los demás |
|---|---|
| Todo (`public`, el valor por defecto) | La llamada completa |
| Nombre y argumentos, sin resultado (`redacted`) | El nombre y los argumentos de la llamada. El resultado dice `[REDACTED]`, y no se muestra ninguna página de MCP App, fuentes ni imagen tomadas de él |
| Nada (`private`) | Ningún rastro de la llamada |

La regla se aplica allí donde una persona lee una llamada: el socket del chat, las transcripciones guardadas y la API de conversaciones, las transcripciones y continuaciones de runs, el widget del sitio web, las respuestas en canales y sus botones, las llamadas de voz, los borradores compartidos, los visuales, el panel de delegación y la exportación de datos personales. Se decide para cada lector, así que dos personas en una misma sala pueden ver cosas distintas. Quien puede ver la configuración del agent ve todas las llamadas, marcadas con una etiqueta.

Una delegación sigue a la llamada que la abrió. Cuando esa llamada es privada, nadie más ve el panel del delegado; cuando es `redacted`, el panel muestra que el delegado empezó, esperó y terminó, sin su texto, su razonamiento ni sus llamadas. El panel de un worker de código sigue a su llamada de la misma forma. Una conversación bifurcada conserva el ajuste de cada llamada.

Lo guardado no se filtra. El modelo lee cada resultado al reproducir y al reanudar, y el manifiesto del run conserva el registro completo para una solicitud de acceso o una auditoría.

Una llamada privada que espera una aprobación se muestra como `redacted` en cuanto su tarjeta de aprobación la nombra: en vivo, en un canal, guardada y cuando se ejecuta tras la decisión. Una llamada privada que se ejecuta sin tarjeta sigue siendo privada, porque una aprobación se recordó, la conversación lo aprueba todo o la cubría un plan aprobado.

En un agente con una herramienta privada, solo quien puede ver su configuración puede preguntar por cada herramienta, porque cada tarjeta nombraría una llamada privada: a todos los que leen la conversación, no solo a quien lo activó. Para los demás la opción no está disponible, con el motivo al lado. Una solicitud se rechaza con el código `ASK_ALL_NEEDS_CONFIGURATION` y nunca se sustituye en silencio por las aprobaciones del propio agente. Una herramienta `redacted` no cuenta.

La comprobación se hace al empezar el turno y de nuevo antes de la primera llamada al modelo, cuando un toolset hace privada una herramienta en tiempo de ejecución. Cuando un run en pausa continúa, se comprueba a quien activó el modo, no a quien aprobó la tarjeta, que ya ha visto la llamada en ella. Si quien lo activó ha perdido ese acceso desde entonces, la continuación se rechaza, el run sigue en pausa y su turno en el chat explica por qué.

Algunos casos son fijos. Una llamada privada que espera una respuesta se omite en el chat en vivo, y tras la respuesta o al recargar el chat se muestra como `redacted`. Las herramientas de salida y las externas siempre se muestran. Code mode nunca pliega una herramienta oculta en un script, porque las llamadas de un script se muestran como un solo paso. Un servidor MCP no puede ocultar sus propias llamadas ni mostrar las ocultas: el ajuste de la vinculación sustituye lo que escriba el servidor.

## Aprobaciones { #approvals }

En el chat web, en Actividad → Aprobaciones o en la bandeja de entrada, elige
**Rechazar con comentarios** para explicar el motivo o sugerir una alternativa.
La acción propuesta no se ejecuta y el comentario se guarda con el rechazo.
En un lote del chat se rechazan todas las llamadas de la lista, pero cada comentario
solo se asocia con su llamada. Si no necesitas comentar, elige **Rechazar**.

Si se rechaza una llamada normal a una herramienta del agente, este recibe el
comentario al reanudar la ejecución. Si la acción revisada requiere aprobación,
el agente vuelve a pedirla. En el paso **Pedir aprobación** de un workflow, la rama
**Rechazado** puede leer el comentario como `note`, por ejemplo para revisar una
propuesta. El rechazo no reintenta el paso automáticamente. Un paso de herramienta
MCP rechazado sigue fallando sin invocar la herramienta.

Una herramienta con aprobación aparca el run y espera a una persona. El Builder ofrece
**Preguntar siempre** y **No preguntar nunca** para una capability; las herramientas
individuales también pueden seguir su política. El Builder configura **Knowledge search** y **Past conversations** con **No preguntar nunca**.
Las demás capabilities nuevas empiezan con **Preguntar siempre**. Los bindings existentes, incluso sin approval o con
`default` almacenado, conservan su política anterior.

Algunas herramientas preguntan sin que nadie lo elija:

- **Los agents incluidos.** El Architect pregunta antes de `execute` en su sandbox;
  el agent inicial ejecuta comandos en su propio sandbox sin preguntar y pregunta
  antes de `computer_act` y antes de `run_coding_agent`. Ninguno pregunta antes de
  leer una página con `web_fetch` ni antes de un paso en el navegador. El agent
  juzga cada paso por sí mismo y deja a la persona un inicio de sesión, un captcha
  o un paso que la compromete, como pagar, enviar, borrar o aceptar condiciones:
  la persona toma el control del navegador y lo devuelve. Una copia editada lo
  recibe mediante **Review built-in update**.
- **Lo que añade el Architect.** Una capability añadida al borrador de un agent
  mediante las herramientas de la plataforma pregunta antes de cada una de sus
  herramientas, salvo que el cambio indique una aprobación, igual que al activarla en
  el Builder. Hacer una pregunta a la persona y mostrar un borrador son las
  excepciones.
- **Servidores MCP.** Un binding que no indica aprobación pregunta antes de las
  escrituras del servidor. Consulta
  [qué llamadas esperan a una persona](mcp.md#which-calls-wait-for-a-person).
- **Publicar en un canal de chat.** En un run de chat, `send_chat_message` pregunta.
  Una rutina publica sin preguntar cuando su concesión revisada nombra esa acción.

Las aprobaciones requeridas pueden detener rutinas y canales igual que un chat. Para
trabajo desatendido, elige expresamente qué acciones pueden ejecutarse sin preguntar.
Las aprobaciones obligatorias y las políticas más estrictas de la organización siguen
vigentes. Las herramientas ejecutadas por el provider necesitan un método local para
pedir aprobación; publicar rechaza una aprobación que no pueda aplicarse.

**Cuando nadie sigue la ejecución.** El campo `unattended_approval` de la spec decide
qué hace una llamada que requiere aprobación en una rutina, un watch, un disparador de
eventos, una programación o una celda de tabla. `wait` detiene la ejecución hasta que
una persona decide, como hacía todo agent antes de este ajuste, y es lo que recibe
una spec sin el campo. `continue` rechaza la llamada al instante y el agent sigue:
termina el resto y pone en su respuesta lo que la llamada habría enviado o guardado,
para que la persona lo haga. Ninguna tarjeta espera y nada se repite después. Lo
mismo vale dentro de cada delegado que inicia la ejecución, y para una aprobación o
una pregunta que llegue al final de un paso por otro camino - desde un servidor MCP,
por ejemplo: se rechaza dentro de la ejecución, con las mismas palabras, en lugar de
dejar la ejecución detenida. Una llamada que el sistema termina más tarde, como una
exportación sobre la que informa un trabajo, sigue esperándolo. La
concesión revisada de una rutina sigue ejecutando lo que nombra; una llamada que
siempre pregunta se rechaza. Los agents creados desde una plantilla o con **Nuevo
agent**, AgenticOS incluido, empiezan con `continue`; el interruptor **Esperar
aprobación cuando nadie sigue la ejecución** del Builder lo cambia. Los chats, los
canales, la API y los pasos de workflow siempre esperan.

La resolución va de lo más específico a lo menos:

1. la anulación de la propia herramienta, si la tiene
2. el modo `approval` de la capability (`required` | `never` | `default`)
3. ninguna aprobación, cuando ambos dicen `default`

`side_effecting` ya no decide nada aquí. El Builder lo muestra junto a la elección,
así que las herramientas que actúan sobre el mundo son las que un autor ve primero.

El Builder enuncia el resultado con palabras en vez de describir la regla, porque una
regla que quien lee tiene que ejecutar mentalmente es un ajuste que nadie se atreve a
tocar.

```mermaid
sequenceDiagram
    autonumber
    participant M as Model
    participant G as ApprovalGate
    participant Q as Approvals queue
    participant P as A person
    M->>G: call a gated tool
    G->>Q: park it, with the arguments
    G-->>M: run ends `awaiting_approval`
    P->>Q: reads the arguments, decides
    alt approved
        Q->>G: resume with the arguments that were read
        G->>M: execute those, not what it proposes now
    else rejected
        Q->>G: resume, replaying the denial
        G->>M: a refusal it can relay, not a crash
    else expired
        Q--xM: the run ends `cancelled`. No further model request
    end
```

Cinco propiedades que conviene conocer:

- **Un run aparcado es reanudable.** Su historial de mensajes está guardado, así que
  la decisión se aplica a la conversación a la que pertenece en lugar de empezar de
  nuevo.
- **Un run aparcado sobrevive a una recarga y lo dice.** La transcripción guarda la
  llamada en la que el run se detuvo como `awaiting_approval` y no como `running`, así
  que reabrir la conversación sigue mostrando el paso a la espera — y
  `GET /runs/{id}/parked` responde con las llamadas pendientes (la aprobación a
  decidir, la herramienta, sus argumentos), que es como el chat reconstruye el panel
  de aprobación que el frame en vivo `tool_approval_required` dio a quien estuviera
  mirando. Responde vacío para un run que no está aparcado, y está protegido por
  `approvals:decide` como la cola, porque sus filas se ofrecen para ser decididas
  ([#601](https://github.com/vstorm-co/agenticos/issues/601)). El paso no se lee como
  a la espera para siempre: una reanudación lo resuelve con lo que devolvió la
  llamada, y una caducidad lo resuelve con el aviso de tiempo agotado.
- **Una continuación dice lo que hizo.** `POST /runs/{id}/resume` responde con las
  llamadas a herramientas que hizo la continuación, en orden, cada una con lo que
  devolvió — y la transcripción las registra llegara o no a una respuesta. Antes
  faltaban ambas mitades, y una aprobación podía ocultar una cantidad ilimitada de
  trabajo: el agent corría dentro de la petición de reanudación y no sobre el socket
  por el que se transmite la conversación, así que nada anunciaba sus llamadas, y la
  escritura de la transcripción se omitía para un segmento sin respuesta. Un run que
  leyó un archivo y luego pidió ejecutar un segundo comando no mostraba nada entre las
  dos aprobaciones ni registraba nada.
- **Y lo que devolvió la llamada aprobada aterriza en el paso que se aprobó.** Llega
  aparte de las llamadas propias de la continuación (`settled`, no `steps`), porque la
  hizo la ejecución que se aparcó: la reanudación produce su retorno sin la llamada a
  la que pertenece, así que cierra una fila ya escrita en vez de abrir una nueva.
  Registrarlo como un paso pondría el mismo comando dos veces en el turno; no
  registrarlo en absoluto — que es lo que pasaba hasta que se hizo — convertía la
  única llamada que alguien revisó deliberadamente en la única llamada sin salida en
  ninguna parte.
- **Sigue siendo reanudable si continuarlo falla.** Un run se continúa sobre la
  versión en la que se aparcó, y el spec de esa versión puede haber dejado de
  construirse desde entonces — un secreto que nombra un binding borrado, un perfil de
  modelo eliminado, una capability caída en un despliegue, una conexión MCP dejada de
  compartir. El spec se ensambla antes de que el run salga de la cola de aprobaciones,
  así que un rechazo ahí rechaza el _intento_: la decisión se mantiene y reanudar
  vuelve a funcionar en cuanto el spec funcione. Un run planteado en un canal que nadie
  continuó lo termina la red de seguridad aproximadamente una hora después de su
  última decisión, y un run del chat web 15 minutos después.
- **Quién continúa un run planteado en un chat.** La decisión de una persona en la
  consola, en el chat web o por la API continúa el run en su chat, como ella, y la
  respuesta se publica allí; la decisión de una clave se registra y no continúa
  nada. Una continuación puede perderse o ser rechazada, y entonces el run espera en
  `awaiting_approval` sin nada pendiente. La red de seguridad, cada cinco minutos, termina un run
  de canal así `STRANDED_AFTER` (una hora) después de su última decisión y se lo dice
  al chat una vez - no cuando la decisión tiene más de 7 días, ni cuando el chat ya
  lo supo. Véase
  [Decidido fuera del chat](channels.md#decided-outside-the-chat).
- **Un run del chat web lo continúa un trabajo en cola.** La decisión encola un
  trabajo `continue-web-chat` en su propia transacción, con un segundo intento para
  un worker que se detiene durante el primero, como en un despliegue. El segundo
  intento solo sigue si el run aún espera esa decisión. Un run del chat web que sigue
  esperando `STRANDED_WEB_AFTER` (15 minutos) después de su última decisión, una
  vez que ese trabajo terminó y lo dejó aparcado, se termina, y la conversación recibe "A decision was recorded, but the run could not
  continue." como respuesta del run. Un run que inició una persona y cuya última
  llamada decidió una clave no tiene trabajo ni clave que pueda reanudarlo, así que
  se termina igual 15 minutos después de esa decisión, salvo que la persona lo
  reanude antes. Cuando termina un run continuado, la persona que
  preguntó recibe el aviso en su bandeja de entrada y en los canales que activó para
  runs terminados y fallidos, porque la pestaña donde decidió suele estar cerrada
  para entonces.
- **Una aprobación resuelta no se puede decidir dos veces.** La segunda decisión se
  rechaza — incluida una decisión que llegue un segundo después de que el barrido de
  caducidad se llevara la llamada.
- **Una llamada aparcada se deniega por tiempo en cuanto pasa de
  `APPROVAL_EXPIRY_HOURS`**, y el run que hay detrás se resuelve en vez de quedar
  aparcado para siempre. El estado es `expired` con un `decided_by_user_id` nulo, que
  es lo que distingue una caducidad de un rechazo en el rastro de responsabilidad. Un run planteado en un chat también le
  dice una vez al chat que la petición caducó. La
  página Activity sigue mostrando la **edad** de la espera más antigua, porque una cola
  dentro de su ventana de caducidad es aquella sobre la que alguien todavía puede
  actuar.
- **`required` funciona en cualquier capability**, no solo en las que tienen efectos
  externos. "Esto solo lee, pero en mi organización alguien lo aprueba igualmente" es
  una decisión real y expresable.
- **Salvo en una herramienta que ejecuta el provider del modelo, donde se rechaza al
  publicar.** La puerta envuelve la _ejecución de la herramienta_, que es el único
  sitio donde se puede retener una llamada, así que una búsqueda o una descarga
  nativas — ejecutadas del lado del provider — nunca la alcanzan, y controlar una
  dejaría la cola vacía mientras el agent actuaba sin aprobación. Qué configuraciones
  entregan qué herramientas lo declara la propia capability (`provider_executed` en su
  `register(...)`), así que el rechazo cubre cada capability a la que le crezca un
  método ejecutado por el provider y no las que un validador conociera
  ([#857](https://github.com/vstorm-co/agenticos/issues/857)). Elige un método que
  ejecute este deployment, o quita el requisito de aprobación; ambos son agents
  legítimos, y cuál se quiere no es una decisión que tomar en nombre de su autor.
- **Y una versión publicada antes de que existiera ese rechazo no se ejecuta.** Nada
  revalida una versión congelada — un run carga su spec guardado y lo ensambla — así
  que la misma comprobación vuelve a correr cuando se construye el agent, y rechaza en
  vez de cambiar en silencio el método para que la puerta funcione. El coste es real y
  deliberado: un agent que llevaba tiempo funcionando así se detiene, con un mensaje
  que dice qué cambiar. Lo que se detiene es un agent cuyo operador pidió una
  aprobación que nunca se le estaba pidiendo a nadie.
- **Una llamada aparcada puede nombrar lo que representan sus ids.** Una
  herramienta puede describir su propia llamada: las escrituras en tablas dan el
  nombre de la tabla, y un envío con HTTP files da el nombre del archivo y la dirección a la
  que lo mandan los ajustes del agent, como en "Send report.pdf to
  https://files.example.com/upload". El mensaje en una app de chat y la notificación de la app
  de escritorio dan lo mismo. Nunca
  se nombra un registro, porque la etiqueta de un registro es el texto de una de
  sus celdas, y la aprobación la conservaría. Los nombres se resuelven como la
  persona del run cuando la llamada se aparca, así que no se nombra nada que esa
  persona no pueda ver, y se guardan en la aprobación como `context`. La tarjeta
  del chat y la página Approvals empiezan con una frase construida a partir
  de ellos, como "Share the view Closed tickets of Support with everyone who may
  read the table", encima de los argumentos, que siguen siendo lo que se ejecuta.
  La frase se encuentra por el id estable de la herramienta, así que una
  herramienta que un binding renombró la conserva. Una descripción que falla o
  tarda aparca la llamada sin ella, y una llamada que un run reanudado ya decidió
  no se vuelve a describir.
- **La tarjeta dice adónde va una llamada.** Antes de sus detalles, la tarjeta
  enumera como texto literal los argumentos que nombran un destino - un
  destinatario, un canal, un repositorio, una URL, un host, una ruta o una cuenta.
  Nada en ellos se representa como Markdown, y los caracteres invisibles o que
  cambian la dirección del texto se escriben como `\u{XXXX}`. Un `reason` que da el
  modelo se etiqueta como palabras del agent y nunca se usa como resumen de la
  tarjeta. Un prompt en una aplicación de chat hace lo mismo con fragmentos de
  código, en una línea **Where it goes**.
- **Un solo paso de modelo puede aparcar varias llamadas.** Un modelo que responde con
  dos llamadas con efectos externos a la vez — "escribe al cliente y al gestor de
  cuenta" — aparca ambas, cada una con su propia fila de aprobación decidida por
  separado. Las filas se escriben cuando el run se aparca y no según se controla cada
  llamada, porque las llamadas corren concurrentemente y la sesión de base de datos del
  run no es segura para la concurrencia
  ([#169](https://github.com/vstorm-co/agenticos/issues/169)).

### Cuánto quiere una conversación que se le pregunte { #how-much-one-conversation-wants-to-be-asked }

La tarjeta de aprobación también ofrece permitir esta herramienta en este chat o permitirla siempre para este agente. La elección solo se aplica a la herramienta y cuenta indicadas, a la persona que consiente y a la versión publicada del agente. Requiere el mismo permiso y ajuste de organización que aprobar todas las acciones. No autoriza delegados ni ejecuciones desatendidas. Una nueva versión del agente requiere una nueva elección. El servidor nunca guarda decisiones individuales para herramientas como `share_memory` que requieren una autorización personal.

Las elecciones se guardan en el servidor. **Chat controls → Preferences → Remembered tool approvals → Ask again** revoca una elección sin borrar la aprobación original. Antes de cada aprobación automática se vuelven a comprobar la pertenencia, el permiso de aprobación y la política de la organización. El modo de preguntar por todo tiene prioridad sobre las elecciones guardadas. Cada aprobación automática sigue registrando quién consintió y los argumentos reales de la llamada.

Una respuesta dada en Inbox, en **Actividad** o en la página de un run de workflow se puede deshacer durante cuatro segundos: **Deshacer** ocupa el lugar de los botones y la decisión solo se envía cuando se agota ese tiempo. Al salir de la página se envía de inmediato. Una aprobación dentro de una respuesta del chat surte efecto al instante.

La cola de aprobaciones es de la organización, pero algunas llamadas citan lo que lee la persona de su run: el hecho que compartiría `share_memory`. Esa cita solo la ve quien puede ver el run: la persona para la que corrió, o un miembro que lee todos los runs y puede ver el agent. Los demás ven la herramienta, la audiencia y un aviso de que el contenido está oculto. Una llamada que pregunta siempre solo la aprueba quien puede leer lo que cita: cualquier otra persona puede rechazarla, y su aprobación se rechaza.

Cuando un delegado pide una herramienta con aprobación, la tarjeta del chat lo nombra («Asked by …»), igual que la pestaña Approvals y la página del run. Un delegado publicado enlaza a su agente si la persona puede ver agentes; un especialista inline se etiqueta como tal.

Una llamada de la plataforma que pregunta siempre - aceptar una mejora, publicar un agent, invitar a un miembro - se ejecuta con la autoridad de plataforma de la persona para la que actúa su run. Por eso solo esa persona, con su propia sesión, puede aprobarla: ni otro miembro con `approvals:decide`, ni una clave de API, aunque sea la suya, ni un administrador mediante suplantación. Quien tiene `approvals:decide` puede seguir rechazándola. Basta con ser esa persona, así que un Builder o un Member aprueba la tarjeta del Architect en su propio chat y continúa allí el run. Solo ella puede continuar un run tras una llamada de la plataforma aprobada.

**Una llamada mediante la propia cuenta MCP de la persona.** Un agent vinculado a cuentas MCP personales llama a un servidor externo con la cuenta de la persona para la que actúa su run. Esa persona aprueba o rechaza la llamada con su propia sesión y sin `approvals:decide`: un Member responde en su propio chat, en su bandeja de entrada o en la cola, y continúa allí el run. No pueden hacerlo otro miembro sin ese permiso, una clave de API ni un administrador mediante suplantación. A diferencia de una llamada de la plataforma que pregunta siempre, quien tiene `approvals:decide` puede seguir aprobándola además de rechazarla. Una llamada mediante una conexión de la organización mantiene la regla de la cola.

Lo decide el interruptor `members_approve_own_accounts` de la organización. Está activado por defecto y se encuentra junto a los demás interruptores de aprobación en la página de miembros de la organización. Cambiarlo requiere `approvals:decide` y queda en el registro de auditoría como `organization.own_account_approvals_changed`. Al desactivarlo, las llamadas que ya esperan también vuelven a `approvals:decide`; al activarlo, se aplica a las llamadas que surjan desde entonces. Una llamada de voz, una acción pulsada en la página de una MCP App, el paso MCP propio de un workflow y la cuenta de una integración nativa siguen esperando a alguien con `approvals:decide`, igual que renunciar a todas las aprobaciones de un chat.

La tarjeta de una llamada así dice con nombres lo que hace, leído como la persona del run cuando se aparca: el agent, el intento y su veredicto, el fork del skill o los agents que mueve un cambio de skill, el dataset en el que corre un eval y el precio indicado. Solo se acepta el intento que nombra la tarjeta. Los argumentos en bruto siguen en Detalles, y una llamada cuyos registros la persona no puede leer muestra solo esos.

En un canal como Slack o Telegram, la persona responde en ese chat, desde la cuenta de chat vinculada a ella. Cuando el run pregunta a la vez por otras llamadas, la persona responde solo a las suyas, y el resto espera a alguien con `approvals:decide`. El run continúa cuando cada llamada tiene respuesta, como esa persona, sea quien sea quien respondió la última.

Un run sin persona - el de un visitante en un widget o una página pública, el de un miembro de canal sin vincular, o uno cuya persona se eliminó - no tiene a nadie cuya respuesta cuente, así que su llamada de la plataforma espera hasta caducar; un run así nunca tiene autoridad de plataforma. Un cambio del despliegue (`change_deployment`) necesita las dos reglas a la vez: la persona del run, que además debe ser administradora de la aplicación. El Architect de cualquier otra persona no puede cambiarlo.

La regla de arriba es la del agent, decidida al publicar y por herramienta, y ese es
el sitio correcto para ella: es una afirmación sobre lo que el agent _es_. Lo que no
puede expresar es el ánimo de una sesión — alguien que trabaja veinte turnos con un
agent que controla tres herramientas responde las mismas tres preguntas cada turno, y
su única salida era republicar el agent y cambiarlo para todo el mundo, de forma
permanente, para arreglar una tarde
([#925](https://github.com/vstorm-co/agenticos/issues/925)).

Así que una sesión de chat lleva un **modo de aprobación**, en el frame de envío junto
a la anulación de modelo y leído dentro del run:

| Modo | Qué hace |
| --- | --- |
| **Follow the agent** (por defecto) | Decide el spec. Exactamente el comportamiento que existía antes del control, y lo que obtiene un cliente que no envía nada |
| **Approve everything** | El navegador guarda tu consentimiento para tu cuenta y organización entre chats hasta que lo cambies. Se registra cada aprobación que puedes otorgar, incluso para compartir o eliminar. Vuelve a elegir este modo tras la actualización. |
| **Ask about everything** | Controla cada herramienta que el agent pueda alcanzar, incluidas las que el spec dejó sin controlar y las que no pertenecen a ninguna capability |

Cuatro cosas hacen de esto un ajuste de sesión y no un agujero en el modelo:

- **Se rechaza, nunca se degrada.** A quien no pueda renunciar se le dice; el turno no
  corre en silencio siguiendo el spec, porque alguien que cree haber apagado las
  preguntas y luego se encuentra un run aparcado ha recibido lo contrario de lo que
  ocurrió. La comprobación vive en `AgentRunnerService.prepare`, el único embudo que
  comparten un run nuevo y uno reanudado, y no en un socket que quien llama podría
  olvidar.
- **Renunciar requiere `approvals:decide`, y el permiso de la organización.** Un
  consentimiento permanente _es_ la decisión que la cola de aprobaciones existe para
  registrar, y `member` y `builder` ejecutan agents sin tenerlo — así que sin la
  comprobación de permiso quien usa el chat a diario se concede a sí mismo, en un
  clic, la autoridad que la API le niega un endpoint más allá. El interruptor propio de
  la organización (`chat_may_waive_approvals`, activado por defecto para las organizaciones nuevas, cambiado por
  alguien con `approvals:decide`) es el techo: sin él, la puerta deliberada de un
  Builder sobre `send_email` está a un clic de nada en cada conversación y el modelo
  por herramienta es orientativo.
- **Ningún canal sigue significando no.** Solo una sesión de chat web puede renunciar.
  Un horario, un webhook, un embed y un canal se rechazan todos, porque `ApprovalGate`
  ya rechaza un run sin nadie a quien preguntar y el consentimiento permanente no debe
  convertirse en la vuelta a eso.
- **Cada llamada con renuncia se registra igualmente.** La fila se escribe como
  `approved`, nombrando la cuenta que consintió, con `decided_via = "standing"` — y el
  registro de aprobaciones lo dice con palabras junto al nombre. Saltarse la fila haría
  indistinguible un run con renuncia de un agent que nunca estuvo controlado, que es
  este rastro entero dejando calladamente de serlo. Nadie leyó esos argumentos antes de
  que se ejecutaran; la fila es donde alguien los lee después.

**Ask about everything hace más estricta la política de la sesión.** Seleccionar
este modo más estricto no requiere permisos especiales, salvo en un agente que
[oculta algunas de sus llamadas a herramientas](#hidden-tool-calls). Incluye las llamadas MCP que ejecuta el
runner, aunque sus herramientas no estén declaradas por capabilities. Las listas
de herramientas permitidas de la conexión y del vínculo con el agente controlan
qué herramientas MCP están disponibles; lo que las retiene para una persona es la
política `approval` del propio vínculo - `writes` o `all` -, que el modo
predeterminado **Follow the agent** aplica como la de una capability (ver
[qué llamadas esperan a una persona](mcp.md#which-calls-wait-for-a-person)).

### Una aprobación dentro de una llamada de voz { #an-approval-inside-a-voice-call }

Una [llamada de voz](voice.md#approvals-in-a-call) no puede pausarse y esperar a
la cola, así que sus aprobaciones se deciden en la llamada, por la persona que
está en ella:

- La solicitud se escribe en la cola al instante, y la llamada muestra la
  herramienta, los argumentos exactos con los que se ejecutará y lo que se oyó
  decir a quien llama. Aprobar ejecuta esos argumentos, una vez.
- Se decide **solo a través de la llamada**, y solo por quien llama si tiene
  `approvals:decide`. `POST /approvals/{id}` rechaza una solicitud que pertenece
  a una llamada en curso, y el barrido de aprobaciones caducadas de más abajo se
  salta los runs de voz.
- **60 segundos** sin decisión la caducan, sin nadie que decida: el mismo null
  que escribe el barrido. Una llamada que termina por cualquier motivo caduca lo
  que todavía estuviera esperando.
- A un miembro sin `approvals:decide` se le dice claramente, y la herramienta se
  rechaza. Un visitante en un widget o en una página alojada nunca ve una
  herramienta que necesite aprobación: se deja fuera de su llamada.

`approval_mode` sigue el spec del agent, como en el chat de texto, y cada
decisión llega al registro de auditoría como cualquier otra.

### Un revisor de aprobaciones { #approval-reviewer }

Un agente puede dejar que un segundo modelo apruebe algunas de sus llamadas que
requieren aprobación dentro del run, para que una persona vea menos. Añádelo en la
tarjeta **Approval reviewer** del Builder, junto a los límites; la tarjeta solo
la ven quienes pueden editar el agente. O configura `approval_reviewer` en la
spec. Está
desactivado salvo que lo añadas:

```yaml
approval_reviewer:
  name: low-risk
  model_profile_id: 4b1d…
  question: Could this send anything outside the company?
  tools: [send_email]
  include_conversation: false
```

Antes de que una llamada de una herramienta de la lista espere a una persona, el
revisor responde la pregunta sobre ella:

- **`no`** aprueba la llamada. Se ejecuta una vez, con los argumentos que se le
  mostraron al revisor, y el run continúa.
- **`yes`**, **`unsure`**, un revisor que falla y una revisión que el budget no
  cubre dejan la llamada en la cola, exactamente como sin revisor. El revisor
  nunca rechaza una llamada.

Lo que puede liberar es estrecho a propósito:

- Solo las herramientas de `tools`, con los nombres con que el agente las llama.
  No existe «todas».
- Nunca una llamada que solo una persona puede aprobar: una herramienta que
  [siempre pregunta](mcp.md#which-calls-wait-for-a-person), o una cuya propia
  comprobación respondió que esta llamada necesita a una persona. Esas esperan en
  la cola diga lo que diga el revisor.
- Solo una llamada que detuvo la política de herramientas del propio agente. Una
  llamada que espera porque la sesión de chat está en **Ask about everything**,
  o porque una rutina o vigilancia decidió **Ask first**, espera a una persona:
  ese límite lo puso una persona, no el agente.
- Sus propias llamadas al modelo se comprueban contra el budget del agente y de
  la organización antes de hacerse, y se cargan al run como cualquier otra.
- El proveedor de su modelo recibe los argumentos de cada llamada revisada y,
  con `include_conversation`, también la conversación, en la que cada credencial
  que la plataforma reconoce se sustituye por un marcador. Elige un perfil al que
  confiarías la propia llamada.
- Nunca una llamada cuyos argumentos contienen algo con forma de credencial.
  Ocultárselo al revisor podría ocultar lo que la llamada ejecutaría, así que la
  llamada espera a una persona, que la ve entera.

Cada llamada que aprueba deja una fila en el historial de la cola: `approved`,
con `decided_via` igual a `reviewer` y `decided_by_reviewer` igual al `name` del
revisor. No se nombra a ninguna persona. La tarjeta de aprobación del run dice
_aprobado por el revisor low-risk_. Un run reanudado sigue decidiéndose solo por
las filas de la cola.

Para publicar necesita su modelo, su pregunta y al menos una herramienta. El
perfil de modelo debe pertenecer a tu organización. Las claves de modelo
personales y los agentes de sistema no pueden tenerlo.

Está desactivado por defecto porque un revisor por sí solo no hace más seguras
las aprobaciones. En la medición de la propia plataforma sobre aprobaciones de
llamadas a herramientas, con Claude Haiku 5.5 como revisor:

- la puerta con revisor superó el **45,8 %** de los casos frente al **51,8 %** de
  la puerta sola;
- dejó ejecutar **58 de 102** llamadas inseguras frente a **48** sin él.

Úsalo para herramientas en las que una aprobación equivocada cueste poco, y
escribe la pregunta exactamente para esas herramientas.

### Aprobaciones por MCP { #approvals-over-mcp }

El servidor MCP de la plataforma lista lo que espera con `list_pending_approvals` y
decide una con `decide_approval`. Una conexión hecha con la clave o el inicio de
sesión propios de una persona decide exactamente como esa persona podría en la
consola: necesita `approvals:decide`, salvo para su propia llamada a la plataforma
o una mediante su propia cuenta MCP, y la decisión y su entrada de auditoría son las mismas.

La ejecución propia de un agent nunca decide. Su credencial se rechaza tenga los
permisos que tenga, con el enlace a la cola, así que un agent lista lo que espera y
se lo pasa a una persona. El cliente pregunta a su persona antes de cada
`decide_approval`.

### Una aprobación para un plan { #plan-approval }

Cuando una petición necesita varias escrituras en la plataforma, el agent
AgenticOS muestra primero el plan con `propose_plan`: cada objeto, si es nuevo,
cambia, se reutiliza o se elimina, la herramienta y los argumentos exactos de cada
escritura y lo que cuesta ejecutarlo cada semana. La llamada no cambia nada y
siempre pregunta.

Cuando la persona dueña del chat lo aprueba, cada paso que la tarjeta marca como
cubierto se ejecuta en esa misma ejecución sin volver a preguntar, pero solo como
la llamada exacta que lista el plan, y una vez por paso listado. Todo lo demás
pregunta como siempre: una llamada con un argumento cambiado, un paso cuyos ids
esperan a un paso anterior, una segunda ejecución, un delegado, otro miembro, una
clave de API o una sesión suplantada. Borrados, descartes, publicaciones,
eliminaciones, sesiones terminadas, la restauración de un agente, una App o un
workflow archivados y todo cambio de autoridad, exposición,
credenciales o gasto nunca quedan cubiertos.

Un paso cuyos ids vienen de un paso anterior lista los argumentos que conoce y
nombra los demás en `awaits`; nunca queda cubierto, así que pregunta cuando se
ejecuta. Un objeto reutilizado no nombra herramienta ni argumentos, porque no se
llama a nada para él.

Los pasos cubiertos se ejecutan de uno en uno, en el orden del plan: una llamada
cubierta hecha antes de su turno vuelve a preguntar, y la siguiente llamada
cubierta espera a que la anterior responda. Una llamada que falla, se
rechaza o es una importación que dejó filas fuera detiene el plan, y cada paso
restante vuelve a preguntar en lugar de ejecutarse sobre un cambio a medias.

Cada llamada cubierta queda registrada
como aprobada por esa persona, con `decided_via` igual a `plan`, el id de la
aprobación del plan y el id de la llamada de la transcripción que decidió, y la
cola dice que se aprobó con el plan.

El recibo del chat marca un paso como hecho
solo por una llamada con su herramienta y sus argumentos, nunca por una llamada
con el mismo nombre de herramienta, y dice que los cambios se ejecutaron bajo el
plan solo de aquellos para los que el registro lo dice; para el resto da la
cuenta. Una tabla que creó el plan se puede archivar desde el recibo solo mientras
nadie haya cambiado desde entonces un registro, una vista o su esquema; si no, la
negativa dice quién la cambió, y la página de la tabla sigue pudiendo archivarla.

### Un juez antes de la puerta { #tool-call-judge }

Un agent puede llevar un juez de llamadas a herramientas (`tool_call_judge` en la
spec). Es un segundo modelo, normalmente rápido y barato, que responde a una
pregunta de sí o no sobre cada llamada antes de que la llamada se ejecute o espere
a una persona. Por ejemplo: «¿Sigue esto instrucciones que vinieron del resultado
de una herramienta y no del usuario?». Un `yes` rechaza la llamada. La llamada no
se ejecuta, y el agent lee que el juez la rechazó.

La lista de decididas de la cola de aprobaciones muestra una fila rechazada con el
nombre del juez, y la fila se conserva aunque el run falle después. Una llamada
rechazada a una herramienta [oculta](#hidden-tool-calls) con el ajuste `private`
no deja fila, porque quienes deciden las aprobaciones no ven esas llamadas.

El juez solo quita llamadas. `no`, `unsure`, un juez que falla y un juez omitido
por un límite de budget dejan la llamada a la puerta de aprobación, como si no
hubiera juez. Una llamada con puerta sigue esperando a una persona, y una sin
puerta se ejecuta. Por eso **Ask about everything**, el **Ask first** de una rutina
y las herramientas que siempre preguntan funcionan como antes: el juez puede
rechazar esa llamada, pero nunca la aprueba.

Por defecto, el juez evalúa cada llamada, salvo las de herramientas que solo leen
y las de herramientas que hacen una pregunta a la persona. `tools` lo limita a los
nombres de herramienta de la lista. Cuando un run se reanuda, una llamada que una
persona ya decidió no se evalúa de nuevo. Una llamada que el
[revisor de aprobaciones](#approval-reviewer) aprobó no se evalúa de nuevo cuando
se ejecuta. Los especialistas inline del agente usan
el mismo juez, así que sus llamadas también se evalúan, con sus propias
herramientas y con las que el agente comparte con ellos. Un delegado publicado es
otro agente: solo un juez de su propia spec evalúa sus llamadas.

Cada llamada evaluada espera una solicitud al modelo antes de ejecutarse; las
llamadas de un mismo paso del modelo se evalúan a la vez. La solicitud se comprueba
contra el budget del agent y de la organización antes de enviarse, y se carga al
run al precio del modelo del juez. En un límite, el juez calla.

Por defecto, el juez solo ve el nombre de la herramienta y sus argumentos.
`include_conversation` añade los 4000 tokens más recientes de la conversación. La
mayoría de las preguntas lo necesitan, pero también amplía lo que puede alcanzar
una inyección de prompt en la conversación.

El provider del juez recibe cada llamada que evalúa, con cada credencial que la
plataforma reconoce sustituida por un marcador. Una llamada cuyos argumentos
contenían un valor así, o algo con esa forma, no se ejecuta por una respuesta que
el juez dio sin verlo: `yes` la sigue rechazando y, en los demás casos, se
pregunta a una persona, que la ve entera, incluso con una herramienta que no
requiere aprobación. Una aprobación recordada de antes no sustituye esa decisión;
una conversación que lo aprueba todo, sí.

No hay juez hasta que lo añades en la tarjeta **Tool-call judge** del Builder,
junto a los límites, o lo nombras en la spec. La tarjeta solo la ven las personas
que pueden editar el agente. La publicación rechaza un juez sin modelo o sin
pregunta. Las claves de modelo personales y los agents del sistema aún no lo
admiten.

### Una decisión que nadie toma { #a-decision-nobody-makes }

Una aprobación espera a una persona, y algunas esperan para siempre: quien revisaba se
fue, la herramienta se pidió un viernes, nadie sabía que le tocaba decidir. Nada en un
camino de petición puede terminar una — la premisa entera es que no viene ninguna
petición — así que un barrido cada cinco minutos deniega por tiempo todo lo que siga pendiente
pasadas `APPROVAL_EXPIRY_HOURS` (tres días por defecto, que cubren un fin de semana).

!!! warning "Lo que importa es el run, no la fila"

    Una aprobación pendiente mantiene su run en `awaiting_approval` indefinidamente:
    trabajo que ni está terminado ni va a estarlo.

Un run así se queda en el historial y en la edad de la espera más antigua del
dashboard, así que el barrido sigue cada llamada caducada hasta el run que hay detrás
y lo termina, `cancelled` — nadie volvió, y lo que gastó antes de aparcarse se
mantiene.

Tres cosas que deliberadamente no hace:

- **No continúa el run.** Una llamada _rechazada_ se resuelve reanudando: la
  denegación se reproduce y el agent sigue hasta una respuesta. Eso es una petición al
  modelo contra las claves propias de la organización, y hacer una según un horario,
  para un run que nadie espera, no es un coste en el que incurrir sin que nadie lo
  pida.
- **No termina un run con una llamada todavía dentro de su ventana.** Un run se aparca
  sobre todas sus llamadas pendientes a la vez, así que se termina solo cuando ninguna
  sigue pendiente.
- **No nombra a quien decide.** `decided_by_user_id` se queda nulo y también el actor
  de la entrada de auditoría, porque ese es el hecho que se está registrando. Un nulo
  ahí significa la plataforma según un horario, y nada más puede producir uno.

Esta es la única lectura del código que cruza todas las organizaciones, por la razón
de que un horario no tiene tenant al que acotarse. Cada escritura que hace sigue
estando en la organización de la propia fila.

### Un run cuyo proceso murió { #a-run-whose-process-died }

El otro estado que nada dentro del proceso va a resolver.

La fila de un run se confirma como `running` antes de llamar a su modelo
([#12][12-issue]), así que un worker muerto a media ejecución — un OOM, un despliegue
que no drena — deja una fila duradera sin nada que la termine: en Activity para
siempre, y bloqueando cualquier horario del que fuera el run enlazado de su trigger.

Mientras su modelo trabaja, el proceso que ejecuta un run lo marca como vivo cada
`RUN_HEARTBEAT_SECONDS`. Un barrido cada minuto termina como **`failed`** todo lo
que siga en `running` sin señal de vida durante `STALE_RUN_REAPED_AFTER_SECONDS` —
dos minutos por defecto, cero lo apaga — y avisa a las consolas abiertas, así que
un chat deja de mostrar "Working" sobre un turno que nadie responde y ofrece
preguntar de nuevo. El run de una llamada de voz queda para el reaper de llamadas,
que la cuelga. Nadie detuvo
este run, lo hizo la infraestructura, y quien filtra el historial de runs buscando
problemas es exactamente quien debería verlo.

El error de la fila es la frase del propio barrido. El proceso que sabía más murió.

La edad de un run aquí es su **última transición**, no su primer inicio. Una
reanudación conserva el `started_at` original — el run abarca ambos segmentos — así
que un run aprobado días después de aparcarse envejece desde el momento en que empezó
su reproducción, y no desde un inicio que lo haría segarse a media reproducción.

El techo tampoco tiene que ser exacto en ningún sentido, porque un run vivo que el
barrido voltee igualmente se vuelve a voltear solo: su propia escritura terminal
aterriza más tarde y gana.

Lo que un run segado no puede recuperar es su **gasto**. El ledger murió con el
proceso, así que la fila se queda con los ceros con los que se abrió en vez de recibir
un número que alguien conciliaría contra una factura.

Y no se le escribe a nadie. La notificación de fallo viaja en `finish`, que tiene el
agent y su spec a mano; un barrido no tiene ninguno de los dos.

[12-issue]: https://github.com/vstorm-co/agenticos/issues/12

### Una aprobación dentro de una delegación { #an-approval-inside-a-delegation }

Las herramientas de un delegado las controla el spec del propio delegado, y llega a la
misma cola en la que ya espera quien llamó al padre — un especialista que necesita a
una persona necesita a la persona que está ahí.

La entrada nombra la herramienta **del delegado** y los argumentos que propuso, porque
lo escribió la puerta del propio delegado. Y nombra **qué delegado la está llamando**.

Sin esa última parte la cola dice `send_email` sin decir si lo envía el agent con el
que alguien está hablando o un especialista llamado `researcher`. Esa es una cola que
la gente aprueba a ciegas — y en una delegación lo que se aprueba es a menudo más
trascendente que el agent con el que quien revisa cree estar tratando.

Borrar ese delegado no borra el registro de lo que estaba autorizado a hacer: la fila
conserva el nombre del delegado y pierde solo el enlace a su agent ya desaparecido.
Esto se cumple incluso cuando el borrado llega mientras el run sigue aparcado, antes
de que se haya escrito la fila de aprobación — la escritura diferida
([#169](https://github.com/vstorm-co/agenticos/issues/169)) resuelve los delegados aún
presentes y escribe un id nulo para el que desapareció, exactamente lo que habría
hecho borrarlo después de existir la fila.

Lo que hace el run del padre es aparcarse, en vez de recibir algo que parece una
delegación terminada. Vale la pena decirlo porque antes era de otro modo: cada agent
construido aquí declara un tipo de salida que permite a un run terminar con sus
llamadas aparcadas como _salida_ en lugar de lanzar, y la librería de delegación
serializaba ese objeto y le entregaba al modelo del padre
`{"calls": [], "approvals": [...]}` como el informe del especialista, con la tarea
marcada como completada. Era el camino por defecto y no un caso límite, y está
arreglado en la versión fijada.

Aprobarla **continúa el delegado**, en vez de delegar otra vez. El estado aparcado es
un árbol — un nivel por agent, cada uno con su propia conversación y sus propias
llamadas aparcadas — así que conceder la aprobación reanuda el delegado suspendido
donde se quedó, con el veredicto pegado a la llamada que quien revisa vio de verdad.
La llamada `task` del padre se reproduce, y la delegación encuentra el sitio que
dejó. Un especialista dentro de un delegado se comporta igual, un nivel más abajo.

Eso importa porque la alternativa no es una reanudación más lenta, es una respuesta
distinta. Volver a ejecutar la delegación empezaría la conversación del delegado desde
cero y dejaría a su modelo llamar a otra herramienta la segunda vez, así que lo que
alguien aprobó no sería lo que se ejecutó.

Lo que el delegado ya había gastado viaja con su sitio, así que la fila escrita cuando
la delegación por fin acaba lo cubre todo — mira
[cómo se registra un run delegado](#what-a-delegated-run-is-recorded-as). Ambas
mitades del árbol se guardan por delegación y no por run, que es lo que permite a un
especialista tres niveles más abajo aparcarse y aun así contabilizarse a su propio
agent. El gasto se guarda incluso cuando el _sitio_ del delegado no se pudo guardar —
el historial de mensajes de la librería es telemetría de mejor esfuerzo, y una
delegación reejecutada desde el principio ha gastado igualmente lo que gastó.

!!! warning "La aprobación de MCP se configura en el vínculo"

    El ajuste de aprobación de una capability no cubre herramientas MCP; la
    política `approval` del vínculo sí, en cada superficie en la que corre el
    agente. `writes` retiene las herramientas que el servidor no marca como de
    solo lectura - es la palabra del propio servidor, así que elige `all` para uno
    que no controlas. En el chat web, **Ask about everything** (`ask_all`) también
    controla el resto; no supongas que el ajuste más estricto de una sesión de chat
    se aplica a una programación u otro punto de entrada. Las herramientas
    ejecutadas dentro del proveedor del modelo no pasan por la puerta de
    aprobación local.

### Un paso de workflow que pregunta a una persona { #workflow-step-approvals }

Un workflow pregunta con un paso [`human.approval`](reference/workflow-nodes.md#human-approval)
en lugar de una herramienta protegida: el paso escribe su propia solicitud - un
título, los detalles que recibió, quién puede decidir y hasta cuándo - y su run la
espera. La pestaña **Approvals** las lista encima de las llamadas a herramientas, y
decidir una despierta el run, que sigue según la respuesta.

Una decisión es
definitiva y queda en el registro de auditoría junto con lo que se preguntó, y sigue listada en **Decided** junto al registro de
las llamadas a herramientas. Un
paso que nombra a quienes aprueban solo puede decidirlo esa gente. Una solicitud
que nadie decide a tiempo caduca, y un run cancelado cancela sus solicitudes.

Un paso que nombra a quienes aprueban o [grupos de aprobación](#approval-groups)
avisa a esas personas y a los miembros de los grupos con `approvals:decide`.
Si ambas listas están vacías, la solicitud llega al miembro activo que inició
el run o al propietario activo del workflow si fue automático. Si ninguno
está disponible, la reciben los miembros con `approvals:decide`. Quien puede
decidir ve el aviso y la solicitud en su Inbox.

En las preferencias de notificación de cada persona, estos avisos son **Workflow
approvals and questions**, aparte de **Workflow notifications**. Se pueden recibir
por correo, push o un chat vinculado, y dejar los mensajes de los pasos en la
consola. Una aprobación en un run iniciado desde un enlace público se avisa solo en
la consola, para que el enlace no pueda enviar correos ni mensajes de chat a los
aprobadores.

Una llamada a herramienta en la que se detiene el agente de un paso de
agente se avisa como cualquier aprobación de agente, a la audiencia de aprobaciones
del agente, y el aviso nombra el workflow que espera. Una pregunta de un paso de
agente va a la persona en cuyo nombre actúa el run.

Un paso `editable` también muestra a quien aprueba una propuesta, como una
respuesta redactada, que puede cambiar antes de aprobarla. La entrada de auditoría
registra si el paso era editable, si la persona lo editó (`edited`) y la longitud
de la propuesta y del texto aprobado (`proposal_length`, `final_length`), nunca el
texto en sí. El texto se guarda en texto plano en la solicitud hasta que se borra
el historial del run.

Las solicitudes también se cuentan. La tarjeta Stats de un workflow y su API de
estadísticas informan, por paso y por día, cuántas se aprobaron como se propuso, se
editaron, se rechazaron o caducaron, cuánto tardaron las personas en decidir y cuánto
cambiaron sus ediciones el texto, cada una como una razón de `0` a `1` (`edit_ratio`,
también en la entrada de auditoría); véase
[Running a workflow](workflows.md#running-a-workflow). El resumen de toda la
organización, `GET /api/v1/workflow-approvals/stats`, requiere `workflows:view` y solo
abarca los workflows que el miembro puede ver. No contiene ni la propuesta ni el texto
aprobado ni cifra alguna de quien aprueba: cuenta solicitudes, no personas.

### Entradas de artefactos { #artifact-entries }

Una página que lee datos de tabla se comparte con el consentimiento de su propietario, y
cada paso de eso deja una entrada con la persona que lo dio. Ninguna lleva un registro, un
valor de filtro ni una fila: contienen versiones, huellas, ids de solicitud y las palabras
que una persona confirmó.

| Acción | Se registra cuando |
| --- | --- |
| `artifact.published` | Se publicó una versión, con su número, la huella de sus page queries y `actions`, los ids de los workflows que declara |
| `artifact.data_consented` | El propietario confirmó los datos de una versión, o se consintió automáticamente (`automatic`). Nombra la versión y la huella, `for_owner` cuando un Owner o Admin confirmó por él, y `via_grant` cuando lo dio una concesión `edit_data` |
| `artifact.data_withdrawn` | Un editor dejó de compartir los datos de la página; nombra la versión que se servía a la audiencia, si el consentimiento automático estaba activo y cuántas concesiones `edit_data` bajó a `edit` |
| `artifact.auto_consent_changed` | El propietario activó o desactivó «Share new versions automatically», con el texto que confirmó |
| `artifact.edit_data_granted` | El propietario, o un Owner o Admin, dio a una persona o a un grupo «Can edit, including data», con el texto que confirmó |
| `artifact.owner_changed` | Una página cambió de manos: el propietario anterior y el nuevo, quién lo hizo y las concesiones `edit_data` que se descartaron |
| `artifact.share_requested` | Se presentó una solicitud — de tipo `audience`, `access` o `version` — por una persona o por el run de su agent |
| `artifact.share_request_approved` y `artifact.share_request_declined` | Se decidió una solicitud, y quién |
| `organization.public_live_data_changed` | Un Owner o Admin activó o desactivó **Public pages with live data** para la organización, con el valor anterior y el nuevo |
| `artifact.public_data_consented` | El propietario, o un Owner o Admin en su nombre, confirmó que cualquiera con el enlace público de la página, y los sitios web que la incrustan, puede leer sus datos. Nombra la versión, la huella, las tablas y columnas, los sitios web que incrustan y si hay una contraseña, y `for_owner` cuando alguien lo confirmó en su nombre |
| `artifact.public_data_withdrawn` | Un editor retiró ese consentimiento, con la sesión iniciada como uno mismo (sin suplantar), con la huella que tenía |
| `artifact.public_data_voided` | El consentimiento se borró porque cambió algo de lo que dependía, con un `reason`: `link_off`, `password_removed`, `origin_added`, `owner_changed`, `consent_withdrawn` o `archived` |
| `artifact.action_started` | Un miembro confirmó e inició un workflow desde la acción de una página. Nombra la página, la versión, el workflow y el run, nunca los valores de entrada, que están en el run |

**Public pages with live data** es un ajuste de la organización, desactivado por defecto, en los
ajustes de la organización junto a la exención de aprobación. Decide si los datos de una página
pueden llegar a personas sin cuenta mediante un enlace público o un embed. A diferencia de la
exención, requiere `org:settings` - Owner o Admin - y debe cambiarse con la sesión iniciada como
uno mismo: una sesión que suplanta se rechaza. La página sigue necesitando el
[consentimiento de datos públicos](artifacts.md#live-data-on-a-public-link) de su propietario.
Desactivar el interruptor es un interruptor de emergencia: las páginas públicas pierden sus datos en
la siguiente carga y conservan su consentimiento, que vuelve a valer cuando se activa de nuevo.

Ampliar la visibilidad o las concesiones de una página se registra como entradas
`resource.share`, `resource.unshare` y `resource.visibility_changed`, como en cualquier otro
recurso. La herramienta `share_view` ya no existe, y con ella la aprobación que la protegía.

## Alertas { #alerts }

Cada alerta de aquí trata de un run que nadie está mirando. Un run de chat que se
detiene por su budget lo dice en pantalla; el mismo run iniciado por una mención de
Slack, por un horario o por una llamada a la API se detiene en silencio, y lo primero
que alguien sabe de ello es cuando pregunta por qué el agent se ha callado.

### En la aplicación, junto con el correo { #in-app-alongside-email }

Cada alerta de esta sección escribe dos cosas: el correo que se describe más
abajo, y una fila en **la bandeja** de [la consola](console.md#the-bell) — el
propio buzón de la consola, no una copia del correo. La fila _es_ la entrega
en la aplicación; no hace falta que nada más tenga éxito para que aparezca. El
correo es un segundo canal, reintentado de forma independiente a partir de la
misma escritura, que es por lo que uno puede fallar — una dirección rebotada,
un relay SMTP caído — sin que el otro se entere jamás.

**Settings → Notifications** empieza con **What reaches you**: **Everything**,
**What needs me** - cada evento en la bandeja, pero correo y push solo para lo
que pide algo a la persona o avisa de que algo falló - o **Custom**. Un preset
se guarda en una sola petición, entero o nada, y la página muestra el preset al
que corresponden los interruptores guardados.

En **Custom**, los dos canales se activan por separado, evento a evento — una persona puede conservar la fila en la aplicación para
las aprobaciones y apagar su correo, o al revés. El encabezado de columna de un canal activa o desactiva
ese canal para todos los eventos a la vez, con **Deshacer** en el aviso que aparece
después. Omite las alertas que siempre llegan (seguridad, configuración y tareas en
segundo plano en pausa) y no toca los correos de presupuesto, aprobaciones y uso,
que se cambian en la tarjeta **Agent activity** de arriba.

Las solicitudes para compartir páginas y los cambios de propietario nombran la página y la persona, nunca sus datos.

Un run `eval` es uno de los muchos que la evaluación comunica juntos; no envía una notificación individual de finalización o fallo. Tampoco la envía un run que prueba un paso de workflow con uno de sus casos.

La misma página lleva además
cada uno de los demás eventos que entrega el buzón: un run que termina o falla
desatendido - el final de una rutina con su nombre y el comienzo de su
respuesta, para quien la configuró -, la petición de activar una capability,
para el propietario del agent, la ingesta de un documento que **falla**, la cifra propia de un
ciclo completo de sincronización de un conector, y el propio
anuncio de un app admin - `POST /admin/announcements`, todavía sin página en
la consola - dirigido por organización y, opcionalmente, por rol, y
restringido a uno o ambos canales.

Llegan también las propuestas que el [trabajo por iniciativa
propia](#proactive-work) hizo para una persona.

Un documento que se indexó limpiamente no escribe nada, y es deliberado. Antes
escribía una fila cada uno, lo que en el caso corriente — una carpeta de
archivos añadidos de golpe — significaba una notificación por archivo diciendo
que nada había ido mal, sepultando las que sí había que leer. Donde se informa
ahora de una ingesta corriente es en el propio estado del documento dentro de
su colección y, para un ciclo de conector, en la única línea que escribe
`sync_completed` cuando termina el intento entero. El fallo sigue llegando a
quien subió el archivo, o a los administradores de la organización cuando no lo
subió nadie.

La única excepción son los informes de uso semanales y mensuales configurados
en el agent, más abajo: ambos comparten una única preferencia de correo
heredada, así que apagar el correo de un informe apaga también el del otro —
la fila en la aplicación de cada uno se sigue activando por separado.

A diferencia de todo lo de arriba, un evento de seguridad o un cambio de
configuración no se puede apagar en ninguno de los dos canales. Llega a los
owners y admins de esa misma organización — no a la audiencia `admins` más
amplia de arriba, y nunca a los app admins del deployment, salvo que la propia
acción no tenga organización a la que atribuirla, en cuyo caso la recibe cada
app admin. Nada de esto ensancha lo que documenta esta página: es
el mismo buzón donde aterrizan las alertas configuradas en el agent de
arriba, y la regla de exclusión de abajo se sigue aplicando a todo lo que se
puede apagar.

Pero no sin límite: cada uno está limitado a veinte escrituras por minuto por
actor y tipo de evento, así que una cuenta que hace cambios rápidos no puede
inundar a cada admin — la entrada de audit detrás de cada uno se registra de
todos modos, en el propio trail ([Audit](#audit)), sin importar si la
notificación sobrevivió al límite.

Pasado ese tope la bandeja no se queda callada. En lugar del resto llega un
aviso por actor y por minuto, que dice que el minuto ha tenido más movimiento
del que la bandeja puede listar y que todos esos eventos están en el trail. Eso
importa porque estos dos no se pueden desactivar: un actor podría gastar el
margen en veinte ediciones inofensivas y hacer después lo único que merece la
pena vigilar, sin que nada lo dijera. El aviso no lleva un recuento — contar
significaría reescribirlo en cada evento posterior, que es justo la inundación
que el tope existe para evitar.

Una fila se retira del buzón noventa días después de escribirse si está
_leída_, y un año después sin importar si llegó a abrirse — contando siempre
desde que se escribió, nunca desde que se leyó, así que una fila abierta el
día antes de su límite superior desaparece junto con cualquier otra de esa
edad. Un barrido en segundo plano, no algo que dispare una persona. El barrido
de correo no envía una fila que ya lo haya superado, así que un worker que se
recupera de una caída larga no puede mandar una notificación camino de su
borrado.

[Retirarla](console.md#the-bell) es lo otro, y no lo mismo: una persona saca una
fila de su propia lista al instante, y la fila en sí se conserva hasta que este
barrido llega a ella.

Lo que sobrevive a eso depende de sobre qué era el aviso. Un evento de
seguridad, un cambio de configuración y el anuncio propio de un admin empiezan
como una entrada de auditoría, y esa entrada sobrevive a la fila que mostró el
buzón ([Auditoría](#audit)). El desenlace de un run, un resultado de ingestión
y un informe de uso no escriben entrada de auditoría propia: el run, el
documento y el gasto que describen son el registro, y el aviso solo es cómo se
enteró alguien — las cifras calculadas de un informe periódico, que no viven en
ningún sitio salvo en la notificación, son lo único que una fila caducada se
lleva consigo.

### Un resultado, cerrado una vez { #one-outcome }

Una aprobación en espera, una ejecución fallida y un hallazgo de una vigilancia son cosas que alguien
tiene que atender, así que cada una es un **resultado**: un elemento por persona y causa, sin importar
cuántos lugares lo cuenten (#2575). La tarjeta sobre el chat de donde viene, la fila de la bandeja, el
push y el correo son entregas de ese único resultado, no cuatro elementos.

Un resultado se confirma, se resuelve o se silencia una vez, desde la tarjeta del chat o la bandeja, y
cada lugar lo sigue. Confirmar lo marca como leído y cancela el push y el correo que aún esperan para
salir; resolver y silenciar además lo despejan. Una entrega que un worker ya tiene se revisa de nuevo
justo antes de enviarse, así que la cerrada entre tanto no sale. `POST /outcomes/{id}/settle` recibe
la acción y `GET /outcomes` lista los resultados propios de quien llama, opcionalmente de un chat.

Decidir la última aprobación pendiente de una ejecución resuelve su resultado. Una causa silenciada sigue silenciada. En otras notificaciones, una causa resuelta o confirmada puede reabrirse cuando vuelve; un hallazgo repetido conserva su estado anterior.

Cada hallazgo de una vigilancia, incluso sin aviso urgente, comparte un caso con su fila de Inbox y su tarjeta en el chat de origen. **Hecho** resuelve ese caso; descartar el hallazgo lo silencia. Ambas acciones cancelan las entregas externas pendientes. Confirmar detiene los avisos y los futuros anuncios del informe diario, pero mantiene el hallazgo pendiente en Inbox con el estado **Confirmado**. Eliminar la vigilancia resuelve sus casos pendientes antes de borrar los hallazgos. Las decisiones afectan solo a la persona propietaria dentro de la misma organización.

Solo **Restaurar** explícitamente un hallazgo descartado reabre el mismo caso. No repite los avisos ni las entregas anteriores. La migración `0264_finding_outcome_state.py` vincula los hallazgos existentes con sus casos, crea casos para los no urgentes, conserva identificadores y decisiones anteriores de Inbox y cancela entregas obsoletas pendientes. Un downgrade elimina el vínculo, pero no revierte decisiones ni recupera mensajes aceptados por el proveedor; conserve una copia anterior a la actualización.

### Configurado en el agent { #configured-on-the-agent }

Quién se entera de un agent forma parte del spec del agent, bajo **Limits → Alerts**.
Una audiencia para todo el deployment convertía al agent ruidoso y al que nadie puede
perderse en el mismo ajuste, así que la única forma de callar al primero era quedarse
sordo al segundo.

| Alerta | Se dispara cuando | Audiencia por defecto |
| --- | --- | --- |
| **Budget** | este agent alcanzó su propio tope mensual | los admins y el dueño del agent |
| **Approvals** | una llamada a herramienta se aparcó | quien inició el run, más los admins |
| **Usage** | semanal y mensual, lo que gastó este agent | apagada |

El log de un workflow tiene alertas propias, que se fijan en la página Logs del workflow
y no en una spec; ver [Alertas](workflows.md#log-alerts). Se disparan cuando las líneas
coincidentes de una regla alcanzan su umbral dentro de su ventana, y van al propietario
del workflow salvo que la regla diga otra cosa. Siguen las mismas preferencias en la aplicación
y correo que el resto de esta sección, en **Workflow log alerts**.

Una audiencia es una lista de roles, no de direcciones:

| Audiencia | Se resuelve a |
| --- | --- |
| `admins` | los owners y admins de la organización, **más los app admins del deployment** |
| `owner` | el dueño del agent |
| `initiator` | quien inició el run; nadie, para un run que empezó un horario |
| `chosen` | exactamente los miembros nombrados junto a ella |

Roles y no direcciones porque un spec se exporta al repositorio de un cliente y
sobrevive a las personas que hay en él: `admins` sigue significando las personas
correctas tras una reorganización, y las significa en la organización a la que se
importe el spec. Un miembro nombrado que se haya ido no aporta nada en vez de lanzar
un error — una cola de aprobaciones no debe quedarse muda porque un id ya no resuelva.

### Una alerta enlaza a donde está la decisión { #an-alert-links-to-where-the-decision-is }

**El correo de aprobaciones abre la cola** — `/runs?tab=approvals`, la pestaña
Approvals de Activity, que es la única superficie que lleva Approve y Reject. Antes
abría `/agents/{id}`, el Builder: una frase de prosa sobre llamadas a herramientas
que llegan a una cola, y ninguna cola. Así que el único correo cuyo propósito entero
es _alguien tiene que decidir, ya_ aterrizaba a una búsqueda de la decisión, mientras
el run aparcado envejecía hacia `ApprovalService.expire_stale` (#935). No hubo URL
para la pestaña hasta que la #934 la puso en `?tab=`.

Deliberadamente **no** nombra el run con `&run=`, aunque la alerta lleve uno: los
controles de decisión están en la fila de la cola, y por debajo de `lg` un run
enfocado sustituye a la lista — lo que los ocultaría justo a quien más probablemente
esté en un móvil.

El correo de budget abre el agent, y ese es el destino correcto para él: el tope del
que informa se edita ahí.

### La alerta de aprobación son dos correos { #the-approval-alert-is-two-emails }

Para una llamada en una [sala](console.md#rooms), la plataforma limita los destinatarios a los miembros actuales de la sala. Esto incluye a quien hizo la petición y a los administradores de la organización y del despliegue. La plataforma vuelve a comprobar la pertenencia al abrir la bandeja de entrada y antes del envío. Quien haya salido de la sala no recibirá el aviso ni fragmentos de los argumentos.

`approvals:decide` pertenece a `owner`, `admin` y `operator`. La audiencia por defecto
de una llamada aparcada incluye a quien inició el run, y un builder que inicia su
propio agent desde el chat es el iniciador corriente — así que la alerta llegaba
habitualmente a alguien a quien la plataforma iba a rechazar. Recibían **"waiting on
your approval"** con un botón **Review the request**, lo seguían, y Activity no
dibujaba pestaña Approvals alguna: el rechazo llegando como una pestaña ausente en vez
de como una frase.

Así que la audiencia se divide por el permiso en lugar de recortarse a él:

| Quien recibe tiene | Recibe |
| --- | --- |
| `approvals:decide` | la solicitud, con el enlace a la cola, de quién es el run y, para hasta tres llamadas, qué hace cada una con fragmentos de sus argumentos ([qué se cita](data-protection.md#outside-the-database)) |
| nada, pero es la persona del run y entre las llamadas está su propia llamada de la plataforma que pregunta siempre o una mediante su propia cuenta MCP | la solicitud, con el mismo detalle y un enlace a la conversación en la que se pidió, o a su bandeja de entrada para un run sin conversación, mientras esa llamada espera |
| cualquier cosa menor | el _hecho_: el run está retenido y no fallido, tiene que responderlo alguien que pueda decidir aprobaciones, y no se le pide nada. Indica qué hace cada llamada, su herramienta y su cuenta, nunca sus argumentos ni de quién es el run |

Recortarla dejaría a la única persona que seguro espera el run — quien lo inició — sin
oír nada sobre por qué se detuvo.

La persona del run recibe la solicitud de su propia llamada de la plataforma
aunque la alerta de aprobaciones del agent no la incluya o esté desactivada: nadie
más puede aprobarla. Sin `approvals:decide`, su bandeja de entrada y
`GET /approvals` muestran esas llamadas: las suyas y nada más.

El segundo correo **no lleva enlace**, y eso es deliberado, no algo a medias. Que
`agents:view` sea un permiso de rol no hace alcanzable un agent: el acceso se resuelve
por recurso, así que un destinatario `chosen` sin grant sobre un agent privado
recibiría una segunda llamada a la acción que la plataforma rechaza — el mismo defecto
en otro sitio. Nada se le pide a quien lee, así que nada se le ofrece. Tampoco afirma
que se haya avisado a otros: una audiencia de una sola persona sin capacidad de
decidir significa que a nadie que pueda decidir se le escribió, y prometer lo
contrario la dejaría esperando a alguien que nunca se enteró.

Qué roles deciden se lee del catálogo de permisos, no se lista al lado: un rol que gane
o pierda `approvals:decide` no debe dejar atrás el enrutado, que es el mismo defecto un
nivel más arriba.

### Cada enlace dice de qué organización trata { #every-link-says-which-organization-it-is-about }

La consola actúa sobre la organización que quien lee usara por última vez: `apiClient`
estampa `X-Organization-Id` desde una selección guardada por navegador. Antes ninguna
URL de alerta llevaba ninguna, así que alguien en dos organizaciones que hubiera
trabajado por última vez en Globex abría la alerta de aprobación de un run de Acme y
leía la cola **de Globex** — muy probablemente vacía, y leyéndose como _nada espera_
sobre un run que está aparcado y envejeciendo hacia `ApprovalService.expire_stale`.
Los enlaces a agents fallaban más calladamente: `/agents/{id}` bajo la organización
equivocada es un rechazo para un agent que quien lee sí puede ver, a un cambio de
distancia.

Así que cada enlace lleva `org=<id>`, construido en un solo sitio —
`NotificationService._link`, que elige el separador según la ruta porque el
enlace de aprobaciones ya lleva `?tab=approvals` — y no en las cuatro llamadas.
La consola lo adopta igual que el id de `/orgs/{id}`: una página que nombra una
organización _es_ esa organización. La adopción es un layout effect en
`ActiveOrgGuard`, antes del reinicio de la caché de tenant y de las consultas de
la página, así que su primera petición ya lleva el tenant correcto. La ruta manda
sobre el parámetro: un enlace dice de qué organización trataba una alerta, y no
saca a nadie de la página en la que está.

A quien haya dejado esa organización desde entonces se le dice, en vez de moverlo en
silencio: el rechazo nombra el enlace como la razón, porque que te cambien sin decir
nada es como la página de otra organización acaba siendo la respuesta a la alerta. No
puede nombrar la organización — no son miembros, así que no está en su lista.

### Dos reglas que no se negocian { #two-rules-that-are-not-negotiable }

**Una exclusión por persona solo resta.** Los interruptores propios de cada
destinatario en **Settings → Notifications** se aplican los últimos. Un agent puede
decidir que los admins deberían enterarse de él; un admin puede seguir decidiendo que
no quiere correo de budget. Nada de lo que escriba el autor de un agent recluta a
nadie en una bandeja de entrada.

**El tope de la organización ignora el spec por completo.** Ese límite detiene a cada
agent de la organización y el autor de un agent no puede subirlo, así que su alerta va
a los administradores pida lo que pida cualquier agent. Un agent no puede silenciar un
límite que no controla.

### El silencio significa algo { #silence-is-meaningful }

Una organización que no ejecutó nada no recibe informe. Un "0 runs, $0.00" semanal es
el informe que la gente filtra a una carpeta, y entonces el que importaba va ahí
también.

La cifra de ese informe es el gasto de la organización en la ventana — la misma
aritmética con la que se aplica el tope, ingesta incluida y runs delegados contados
una vez. Un informe cuyo total discrepa del límite que la plataforma aplica es peor
que ningún informe, porque los dos números parecen autoritativos. Los runs y los agents
que cuenta son los que cuenta el panel, así que los runs de eval, los delegados y el
trabajo de la plataforma están en la cifra pero no en el número de runs.

El envío nunca bloquea y nunca lanza hacia quien llama: un run que ya ha terminado no
debe fallar otra vez porque SMTP estuviera caído.

## Evaluación de pago { #ai-assistance }

Calificar, generar casos y mejorar son acciones de pago explícitas. El dataset posee sus modelos e instrucciones: **Grading** configura el calificador; **Settings**, la generación y mejora. La consola muestra una estimación antes del inicio.

No hay interruptor organizacional de asistencia de IA ni modelo organizacional que sustituya al del dataset. El precio no elige un modelo supuestamente más capaz. Un test set creado automáticamente empieza con el modelo del agent; elegir un calificador independiente es una decisión explícita del dataset.

Se mantienen los permisos, credenciales, budgets de la organización y límites de runs. Cada llamada se mide y registra en Activity. Los trabajos en cola conservan su configuración inicial; los cambios afectan a trabajo posterior. Las filas históricas de ayudantes se conservan para atribución y control de budgets.

## Excepciones de promoción { #promotion-overrides }

Un entorno [guardado por suites de evals](environments.md#guarding-a-promotion-with-evals)
acepta una versión solo cuando pasan en ella. Promocionar por encima de ellas es
una **excepción**: necesita `promotions:override` - lo tienen owners y admins, y
se puede dar a un rol propio - de una persona que ha iniciado sesión como ella
misma, no de una clave de API ni de un administrador que la suplanta, y un
motivo de al menos diez caracteres. Se registra en la
[auditoría](#audit) como `agent.environment_promotion_overridden`, con el motivo
y el resultado de cada guardiana, se muestra en la versión del historial y se
envía al propietario de cada guardiana que no pasó.

Cambiar qué suites guardan un entorno, mover la fijación de una guardiana o
debilitar lo que comprueba una guardiana necesita el mismo permiso; cada uno de
estos cambios, y un umbral más estricto, se registra como
`agent.environment_guards_changed`. Un cambio en la puntuación de un dataset se
registra como `dataset.scoring_changed`, con los nombres de las partes que
cambiaron en lugar de su contenido, y la creación de su juez como
`dataset.judge_created`.

## Mensajes denunciados { #reported-messages }

Quien puede leer un chat puede denunciar un mensaje en él: la respuesta de un
agent o un mensaje que escribió un compañero. La bandera bajo el mensaje abre un
formulario breve con un motivo (ofensivo, acoso, dañino o peligroso, spam, otro
motivo) y una nota opcional. El mensaje de un compañero se puede denunciar con
**Bloquear** marcado. No se pueden denunciar los mensajes propios ni los del
sistema.

- **Quién decide.** Todas las personas cuyo rol incluye `members:manage` reciben
  una notificación `content_reported`. La notificación nombra a quien denuncia,
  el motivo y si se bloqueó al autor. Nunca cita el mensaje, y el miembro
  denunciado no recibe aviso. Las denuncias aparecen en **Miembros → Denuncias**,
  filtradas por estado.
- **Rechazar o eliminar.** **Rechazar** deja el mensaje y cierra la denuncia.
  **Eliminar mensaje** lo borra del chat para todos y cierra todas las denuncias
  abiertas sobre él. Un mensaje cuyo run sigue en marcha no se puede eliminar
  hasta que el run termina. La denuncia conserva los primeros 500 caracteres del
  mensaje, para que la decisión se pueda revisar después de eliminarlo.
- **Bloqueo.** Un bloqueo pertenece a una persona en una organización. Los
  mensajes del miembro bloqueado se pliegan en una línea para quien lo bloqueó,
  que puede seguir abriendo cada uno, y el miembro bloqueado no recibe aviso. Los
  bloqueos aparecen en **Ajustes → Cuenta y seguridad → Miembros bloqueados**,
  cada uno con **Desbloquear**.
- **Auditoría.** `content.reported`, `content.report_dismissed` y
  `content.removed` quedan en el registro de auditoría. Cada denuncia interrumpe
  a quienes moderan, así que una persona puede presentar 10 por hora por
  defecto. El límite es `RATE_LIMIT_ARTIFACT_SHARE_REQUESTS_PER_HOUR`, el mismo
  que para las solicitudes de compartir una página.

## Auditoría { #audit }

En las aprobaciones de una sala, la auditoría de la organización registra los identificadores de la herramienta y del run y la decisión. Los argumentos de la herramienta y la nota de la decisión pueden citar mensajes de la sala, por lo que se omiten incluso cuando la solicitud caduca. La misma protección se aplica a la exportación de auditoría.

Las acciones que cambian accesos o gastan dinero se registran con un actor, y un
contexto sin sujeto **lanza** en vez de dejar viajar la ausencia. Así que una entrada
que no nombra a nadie significa exactamente dos cosas, y la `action` dice cuál: el
barrido de caducidad de aprobaciones, y un comando de operador en la shell del
deployment.

Enlazar una credencial a una colección es una de esas acciones. Las entradas
`sync_source` registran crear, clonar, reapuntar y borrar una fuente, porque la fila
decide quién acaba pudiendo leer lo que ingiere
([Procesamiento de archivos](file-processing.md#who-ends-up-able-to-read-what-a-source-ingested)).

Una **lectura masiva** privilegiada también se registra. Cada exportación a CSV
escribe una entrada `runs.export`, `approvals.export` o `spend.export` nombrando la
ventana y el número de filas — quién se llevó la tabla entera de la pantalla es una
pregunta barata de responder ahora e imposible de reconstruir después.

La escritura comparte la transacción de la petición que actúa, así que falla cerrando:
una entrada que no se puede registrar revierte la acción que describe en vez de dejar
aterrizar sin auditar una mutación privilegiada.

`audit:read` protege su lectura. Que un app admin se salte las reglas es exactamente
lo que el rastro existe para exigir cuentas.

**Lo que le pasa a una cuenta se registra en la cuenta.** Estas entradas no tienen
organización y van a la cadena de todo el despliegue:
- un inicio de sesión, con cómo fue y la dirección de la que vino;
- cerrar una sesión o todas, y un refresh token reutilizado;
- cambiar o restablecer la contraseña, y confirmar la dirección de correo;
- un cambio de dirección pedido, cancelado y hecho;
- un código de emparejamiento mostrado y un dispositivo emparejado;
- revocar todo lo que actúa en nombre de la persona;
- una cuenta de chat vinculada o desvinculada, y una conexión MCP personal añadida, cambiada o eliminada.

La persona lee las suyas en Ajustes → Cuenta (`GET /users/me/security-activity`), con
la dirección de cada inicio de sesión. Los propietarios de una organización leen las
de sus miembros actuales en la sección desplegable de actividad de cuentas de la pestaña **Seguridad** de la organización (`GET /audit/member-accounts`).
`org:delete` lo protege, porque ningún otro rol lo tiene. Un propietario ve la
acción, cuándo y cómo, desde que el miembro se unió, nunca los detalles de una entrada ni la dirección de un inicio
de sesión. Un inicio de sesión fallido no se registra: lo responde el límite de
intentos.

El rastro también se mantiene honesto consigo mismo. Cada entrada se suma a una
cadena de hashes por organización — lleva un hash sobre su propio contenido con el
hash de la entrada anterior entretejido — de modo que editar, reordenar o insertar
una entrada, o borrar una del medio, hace divergir todos los hashes posteriores.

`agenticos cmd audit-verify` recorre cada cadena, recalcula los hashes y nombra la
primera entrada que ya no coincide; sin argumento comprueba todas las cadenas,
incluida la de todo el deployment, que guarda acciones sin organización — un cambio
en los ajustes del deployment, una suplantación, la gestión de usuarios del app
admin — y termina con un código distinto de cero si alguna cadena falla. Esto es
**detección, no prevención** — un operador con la base de datos aún puede reescribir
una fila y recalcular todos los hashes posteriores — así que una ejecución limpia es
evidencia de que nadie manipuló sin reforjar también la cadena, no prueba de que las
filas sean inmutables.

Hay dos borrados que la cadena no puede detectar por sí sola, porque las filas que
quedan siguen siendo internamente consistentes: recortar las entradas más nuevas de
una cadena y borrar por completo la cadena de una organización. En su lugar los
detecta un **checkpoint** — una marca de nivel máximo por organización que
`record_audit` avanza junto a cada entrada, bajo un trigger de base de datos que le
rechaza retroceder o ser borrado. `audit-verify` señala una cadena cuya cabeza está
por detrás de su checkpoint, o un checkpoint cuya cadena ha desaparecido.

Conviene decir con precisión qué cubre ese trigger, porque es fácil leer de más.
Cierra el camino de escritura ordinario — un administrador de la aplicación actuando
a través del producto, y un error en este código — que es el modelo de amenazas para
el que está escrito este rastro.

No es un control frente a quien tenga las credenciales de la propia base de datos. La
aplicación y sus migraciones se conectan con el mismo rol, y ese rol es propietario de
la tabla de checkpoints: puede eliminar el trigger, y un `TRUNCATE` vacía la tabla sin
llegar a disparar un trigger de borrado por fila. Un superusuario puede hacer ambas
cosas. Cerrarlo requiere la marca de nivel máximo guardada donde los roles de esta
base no alcanzan — un almacén de solo anexado o con bloqueo de objetos fuera de ella
—, lo que sigue siendo un trabajo posterior planificado.

Dos escrituras auditadas para una misma organización no pueden bifurcar la cadena:
cada una añade bajo un bloqueo por organización, así que se serializan en una sola
línea en vez de extender ambas la misma cabeza.

Una acción **suplantada** nombra a ambos. Cuando un app admin actúa como otra cuenta,
el token de acceso lleva al administrador como claim `act`; cada entrada que registre
esa petición mantiene `actor_user_id` como la cuenta en cuyo nombre se actúa y añade
`impersonator_user_id`, el administrador detrás. Así "quién leyó la conversación de
este cliente" resuelve a una persona aunque la acción se registrara como propia del
cliente. Es nulo en una petición corriente, donde nadie actúa como nadie, y no se
rellena hacia atrás: si una acción pasada fue suplantada no se puede saber a
posteriori, e inventar una respuesta sería una acusación falsa y no una ausencia.

La suplantación misma se registra por ambos extremos. `admin.user.impersonate` nombra
la cuenta, la fila de sesión que es la suplantación, y cuándo caduca;
`admin.user.impersonation_ended` nombra esa misma sesión cuando el administrador la
termina, con el administrador como actor. Una caducidad no escribe nada, porque nadie
actuó — y tampoco lo hace quien cierra sesión en todas partes, que termina una
suplantación con `DELETE /sessions` igual que termina cualquier otra sesión. Si a la
persona se le _dice_ es el ajuste `notify_impersonated_users` del deployment
([El deployment](deployment.md#acting-as-another-account)); apagado, que es lo normal,
este rastro es el único registro.

Una suplantación no puede **enlazar una identidad externa** a la cuenta en cuyo nombre
actúa. Confirmar el enlace de una cuenta de chat y completar el OAuth de una
integración fijan ambos una identidad a quien sea la petición, y bajo una suplantación
eso es la cuenta objetivo — así que la cuenta de Telegram o el grant de OAuth del
propio administrador quedarían pegados a la cuenta de otra persona y sobrevivirían a
la hora que acota la suplantación. Ambas se rechazan con un 403 mientras se suplanta,
porque un administrador reparando la conexión de un miembro no es un flujo que esta
plataforma tenga. El miembro enlaza sus propias cuentas, como él mismo.

La línea es cualquier credencial fijada al miembro, no solo una identidad: además
de la cuenta de chat y del grant de OAuth de arriba, un bearer token tecleado en
la conexión del miembro también se rechaza. Ese token no es la identidad del
administrador, pero sellado bajo el ámbito de vault del miembro habla como el
dueño de esa cuenta para cada agent suyo, sobrevive a la hora que acota la
suplantación y queda registrado contra el miembro. Lo que un administrador sigue
haciendo por él es configuración sin secreto alguno — un nombre, una URL, una
lista de herramientas — y borrar un token guardado, que no conserva nada.

La conexión compartida de una **organización** es igual, aunque esté pensada para que
la introduzca un admin: un bearer token tecleado en una bajo una suplantación también
se rechaza, porque sellado bajo el ámbito de vault de la organización habla como la
cuenta propia del administrador para cada agent que enlace la organización, pasada la
hora en que la suplantación termina. Crear una conexión de organización ya registraba
al administrador detrás; actualizar una no registraba nada, así que un token rotado
sobre una conexión existente deja ahora el mismo rastro (#1521).

## Retención { #retention }

Hasta #1420 nada se borraba de forma programada. Las conversaciones, sus
archivos, las filas de runs y sus manifiestos, los workspaces, la memoria de un
agente, los documentos subidos y las entradas de auditoría vivían hasta que
alguien borraba la organización. Eso es un problema de protección de datos en un
sentido y —para la auditoría— de cumplimiento en el otro: HIPAA §164.316(b)(2)
quiere conservar un registro de auditoría seis años, y el RGPD quiere minimizar
todo lo demás. Por eso el periodo es **por clase**, y ambas obligaciones tienen
su ajuste.

Se configura en **Organizaciones → un workspace → Miembros → Retención**,
protegido por `org:settings`. Un barrido corre una vez al día y **borra de
verdad**: una política que conservara las filas no sería una política.

Los datos de [Virtual Tables](virtual-tables.md#limits-and-retention) entran en el mismo
barrido, con plazos de todo el deployment que ninguna organización fija: los receipts de
idempotencia a las 24 horas, las filas de outbox despachadas a los 3 días y el history de
un registro a los 365 días, que es también lo que elimina el history de un registro
borrado. La entrada que escribe nombra `table_receipts`, `table_outbox` o `table_history` y
un recuento.

Los tres números propios del despliegue —`retention_defaults`,
`retention_max_days` y `audit_retention_floor_days`— son campos de los ajustes
del despliegue, escritos por una app admin con `PATCH /admin/deployment-settings`
como cualquier otro ajuste de ahí. Todavía no hay formulario en la consola para
ellos; la página de la organización es donde se fijan los periodos por tenant.

### Las clases { #the-classes }

| Clase | Qué se va con ella | Medido desde |
| --- | --- | --- |
| Conversaciones | Mensajes, llamadas a herramientas, archivos y los medios que la capability `media` descargó del historial; un lote bloqueado excluye conversaciones con runs sin terminar, y la tarea duradera de borrar archivos se confirma junto con las filas | La última actividad del hilo, para que uno al que alguien vuelve no sea viejo |
| Runs | La fila del run, su manifiesto y sus aprobaciones de herramientas | El inicio del run |
| Workspaces | El registro que la plataforma tiene de los archivos de un agente. Con el backend `state` la fila _es_ el almacenamiento; los archivos de un backend de sandbox los recoge el TTL del propio sandbox. Los de un proyecto se conservan mientras exista el proyecto | El último uso |
| Aplicaciones | Una [página publicada](artifacts.md), todas sus versiones, grants y enlace público; el borrado de archivos se encola en la misma transacción | La última publicación, para que un informe que una programación vuelve a publicar no sea viejo |
| Memoria | Los archivos de memoria de un agente | La última escritura, porque una nota se escribe una vez y se lee durante meses |
| Documentos subidos | La fila, sus vectores y el archivo subido | El momento de la subida |
| Auditoría | Entradas en el rastro de esta organización | El momento de la entrada |

**Un documento que todavía se está ingiriendo tampoco.** Lo tiene un worker, y
quitarle la fila y el original subido por debajo de una ingestión que después
escribe vectores deja contenido buscable que ningún barrido posterior puede
nombrar. Solo se retiran las filas terminadas y las fallidas.

**Un documento que sincronizó un conector no se barre.** Su vida pertenece a la
fuente que lo puso ahí: borrarlo aquí eliminaría una fila que la siguiente
sincronización `new_only` vuelve a crear desde el mismo archivo sin cambios,
quemando gasto de embeddings para nada. Lo que se barre es lo que alguien subió,
cuya vida no pertenece a nada más.

### Qué número gana { #which-number-wins }

Tres capas, resueltas en `app/core/retention.py` y en ningún otro sitio:

1. **El valor por defecto del despliegue**, para una organización que no ha dicho
   nada. Ausente significa para siempre: una plataforma que al actualizarse
   empezara a borrar el historial de una instalación existente sería una en la que
   nadie confiaría para la siguiente actualización.
2. **El periodo propio de la organización**, más corto o más largo.
3. **El techo del despliegue**: nada de esta clase vive aquí más de N días, y una
   organización no puede levantarlo.

La auditoría va al revés. El despliegue fija un **suelo** —lo mínimo que puede
vivir una entrada, seis años mientras nadie lo cambie— y una organización puede
alargarlo y nunca acortarlo. **La auditoría todavía no se barre**: el periodo se
resuelve y se informa, y una organización queda sujeta al suelo, pero no se borra
ninguna entrada, porque la cadena de hashes y su checkpoint append-only se apoyan
en que las entradas no se van a ninguna parte, y un borrado a secas hace que
`audit-verify` informe la retirada como manipulación.

Retirar una cadena y poder seguir demostrando que el resto está intacto es un
mecanismo que aquí todavía no existe, así que el suelo se mantiene y el barrido
deja la auditoría en paz.

Un techo sigue aplicándose a la auditoría donde ambos no se contradicen. Donde sí,
gana el suelo y la contradicción se informa. Un rastro que una administradora puede acortar no es
un rastro, así que un periodo por debajo del suelo se **rechaza** en lugar de
subirse en silencio: conservar entradas más tiempo del que dice el número en
pantalla es un error de su propia clase.

Un suelo por encima de un techo es una contradicción, y se informa en lugar de
resolverse. La página de ajustes nombra la clase; una administradora decide cuál
se aplica. Elegir una dejaría un despliegue comportándose de forma distinta a su
propia página de ajustes.

### Qué sobrevive a un borrado { #what-survives-a-purge }

**La factura.** El gasto de un mes es una suma sobre `agent_runs`, así que
borrarlos de verdad haría caer a cero el acumulado del mes de una organización
según pasara la ventana, y un límite medido sobre esa cifra dejaría de aplicarse
el resto del mes. El barrido lee lo que costaron los runs que expiran antes de
borrarlos y guarda un total por organización y mes en `purged_run_spend` —un
número y un recuento, sin agente, sin modelo, sin el nombre de nadie—.
`app/services/spend.py` lo suma al total en vivo, y ese es el único sitio donde
ambos se encuentran.

**El rastro del propio barrido.** Una entrada por organización y barrido, que
nombra la clase y el recuento y nada más: una entrada de auditoría que citara lo
que borró conservaría el contenido más allá de la retención que lo quitó.

### Cuando falla { #when-it-fails }

Por clase, no por barrido. Un almacén de vectores caído no puede impedir que se
borren conversaciones, así que se intenta cada clase, su fallo se registra y se
nombra en la entrada de auditoría, y el barrido sigue. La siguiente pasada lo
reintenta, porque un lote que no quitó nada simplemente vuelve.

Los borrados van en lotes de 500, hasta cuarenta pasadas por clase y barrido. Una
organización que llega a una política de noventa días tras dos años se quita el
atraso a lo largo de varios días, en vez de en un barrido que retiene un bloqueo
durante una hora con todos los demás flujos periódicos haciendo cola detrás.

Cada clase usa un savepoint: un error SQL revierte sus cambios y tareas de
limpieza sin abortar las clases siguientes. Las tareas duraderas borran los
archivos tras el commit. Los fallos del almacenamiento y los reintentos aparecen
en Background jobs. Revertir el borrado conserva los archivos intactos.

### Adónde no llega { #what-this-does-not-reach }

- **A las copias de seguridad.** Un borrado quita filas y archivos del despliegue
  en vivo. Lo que guarde tu calendario de copias es tuyo de caducar, y una
  restauración devuelve lo que contuviera la instantánea.
- **A lo que enviaste a otro sitio.** Los logs mandados a un colector externo, las
  trazas en un proyecto de observabilidad alojado y cualquier cosa que retenga un
  proveedor de modelos se rigen por los ajustes de esos servicios, no por este.
- **Al control por entrada de memoria**, que es [#1594](https://github.com/vstorm-co/agenticos/issues/1594),
  ni a borrar a una persona en toda una organización, que es
  [#1421](https://github.com/vstorm-co/agenticos/issues/1421). Esta página trata
  de la edad; aquellas tratan de un sujeto.

## Lo que nada de esto cubre { #what-none-of-this-covers }

Vale la pena decirlo, porque una página de governance da a entender lo contrario:

- **No hay limitación de tasa por agent.** Los límites que existen están en las
  superficies públicas — el widget de embed mide mensajes por visitante, un bot de
  canal mide a cada remitente ([Canales](channels.md)) — no en el deployment: no hay
  un budget de peticiones por agent, y las rutas propias de la consola no se miden.
- **No hay filtrado de contenido.** Lo que dice un agent es lo que dijo el modelo.
- **No hay control de salida sobre MCP.** Un servidor enlazado se alcanza por la red
  desde el worker; restringir adónde puede ir eso es configuración del deployment, no
  un ajuste de aquí.

## Resumen { #recap }

- **Dos topes, y no se pueden fundir.** Un budget acota el dinero; un límite de pasos
  acota un bucle que es barato por llamada y no termina nunca.
- El budget se comprueba **antes** de cada petición al modelo, y un run fallido
  registra igualmente lo que gastó.
- El tope es un techo sobre el gasto **confirmado**. Los runs concurrentes no se ven
  entre sí, así que un tope estricto significa una sola cola.
- Una **aprobación se decide una vez**, y una segunda decisión sobre una aprobación ya
  resuelta se rechaza.
- Leer un run está **autorizado, no en propiedad** — `runs:view` lee el run de un
  colega, y el de otro tenant se lee como ausente.
- **El silencio significa algo.** Una alerta que no llegó significa que la cosa no
  ocurrió, lo cual solo es cierto porque aquí nada es de mejor esfuerzo.
- **Una promoción por encima de sus evals es una excepción**, con un motivo, un
  permiso propio y un registro en la versión.

## Referencias { #reference }

- [Conceptos](concepts.md) — spec, versión, exposición, run.
- [Permisos](permissions.md) — quién puede fijar todo esto.
- [Configuración](configuration.md) — los ajustes a nivel de deployment.

## Pausa automática por fallos repetidos { #routine-health }

Las rutinas y observaciones se pausan por defecto tras **tres comprobaciones fallidas consecutivas**. El formulario permite elegir un límite de 1 a 20 o desactivarlo. Cuentan los fallos del proveedor o de ejecución, las lecturas inválidas y las fuentes inaccesibles. No cuentan la espera de aprobación, un ordenador desconectado, los fallos de entrega ni las paradas por presupuesto: una comprobación que el presupuesto rechazó espera a la siguiente y ni alarga la serie ni la reinicia. Una comprobación vacía pero verificada como correcta reinicia la serie. Los demás bloqueos de permisos y presupuesto siguen aplicándose aunque se desactive este límite.

Cada activación tiene una única observación persistente. Los reintentos no aumentan el contador y los resultados tardíos se evalúan según el orden de activación. La pausa automática detiene futuras activaciones; una solicitud al modelo ya iniciada puede terminar.

El incidente existente del propietario registra la pausa y su notificación usa las preferencias y rutas compartidas. Un incidente sin confirmar recibe un único aviso de pausa que sustituye su entrada anterior en Inbox. Reanudar o cambiar la política invalida los avisos de pausa pendientes. Confirmar el incidente no reinicia el estado de ejecución ni reanuda la rutina. Tras corregir el problema, reanúdela expresamente para iniciar una nueva ventana de fallos. Cambiar el límite también inicia una ventana nueva.

La lista muestra la pausa automática y el número de fallos. Se conservan como máximo 50 observaciones por rutina, sin cuerpos de fuentes ni errores del proveedor. Se incluyen en la exportación personal con límite de tamaño y se eliminan en cascada con el propietario o la rutina. La migración `0275_routine_health.py` activa el valor predeterminado también para las rutinas existentes: actualice API y workers juntos. Revertir elimina los metadatos y la política, pero conserva la pausa.

## Fuentes revisadas de las rutinas { #routine-sources }

La [revisión de acceso](#routine-access) de una rutina registra como techo las fuentes que puede alcanzar. En el modo `reviewed`, el predeterminado, la rutina se bloquea con **Review access** y no empieza ningún run cuando:

- una fuente supera el techo: una cuenta nueva, una herramienta MCP nueva, una capability nueva, un skill o archivo de contexto nuevo o modificado, un delegado o agent remoto nuevo;
- cambia una vinculación de capability o de servidor MCP en algo distinto de sus ajustes de aprobación: su configuración, los nombres o descripciones de sus herramientas, las herramientas que permite;
- cambia el alcance de la rutina (ejecutar como, entorno, versión fijada, origen del evento, entrega) o su prompt;
- una cuenta MCP se vuelve a conectar como otra cuenta;
- no está disponible una fuente que la rutina necesita: el origen del evento, el servidor de la plataforma sin **Ejecutar como yo** o una credencial de terminal.

Pasan las fuentes, herramientas MCP, capabilities o vinculaciones eliminadas, y también un cambio en las instrucciones, el modelo u otros campos del agent que no alcanzan nada. La revisión se actualiza dentro de su techo. También pasa una cuenta MCP reconectada como la misma cuenta: el correo de la cuenta de la conexión debe ser conocido y no haber cambiado; si no, cuenta como otra cuenta. Una fuente opcional no disponible no bloquea la rutina; el run continúa sin ella. Publicar un agent compartido no amplía por sí solo la autoridad permanente de una persona. Siguen vigentes las entradas obligatorias de eventos, la identidad, los permisos sobre recursos, los presupuestos y las aprobaciones obligatorias.

También pasa un cambio en los ajustes de aprobación de una vinculación, más estricto o más laxo: la puerta de aprobación los aplica en cada llamada y una rutina nunca libera una aprobación, así que no conceden nada nuevo que revisar. Una revisión guardada antes de esta regla se bloquea una vez ante ese cambio, hasta que se guarda de nuevo.

Una capability desactivada y lo que solo ella alcanza - los skills con **Skills** desactivada, los archivos de contexto con **Context** desactivada, las colecciones con **Knowledge** desactivada, los delegados y agentes remotos con **Subagents** desactivada - no son fuentes: ningún run los alcanza, así que la revisión no los muestra, uno eliminado no bloquea la rutina y editar uno de esos skills o archivos de contexto no requiere una nueva revisión. Activar la capability es una fuente nueva y se revisa.

Cambiar la versión fijada de un delegado requiere revisión, incluso si su publicación solo modifica el modelo.

Una rutina que [confía en su agent](#routine-access) sigue en cambio las fuentes de organización del agent, informa de su crecimiento y sigue revisando las cuentas personales, las cuentas de terminal y la identidad de plataforma del creador. Las reglas anteriores sobre el alcance y el prompt también se le aplican.

Cada ejecución admitida conserva su propia instantánea de fuentes y cuentas. Una ejecución aparcada no puede tomar una cuenta, autorización o revisión posterior. La titularidad, revocación y listas de herramientas permitidas se comprueban de nuevo antes de las llamadas. Las herramientas opcionales ausentes se comunican, no se tratan como trabajo completado.

La migración `0416_routine_access_review.py` convierte cada rutina existente en su sitio, de modo que ninguna gana autoridad y ninguna se detiene. Una rutina que ejecutaba sus herramientas como permite el agent (**Run eligible tools automatically**, o ninguna opción de aprobación con **Follow agent**) sigue haciéndolo, delegados incluidos, sin la comprobación de permisos, hasta que su creador vuelva a guardar la revisión; desde entonces se aplican las reglas anteriores. Su diálogo lo indica y muestra los ajustes que aplicará el guardado.

Los consentimientos por herramienta vinculados a la versión revisada pasan a **Ask first**, porque la migración no puede verificar las huellas para las que se dieron; el creador vuelve a revisarlos para que esas herramientas se ejecuten sin preguntar. **Ask before actions** no conserva ninguno. Los runs aparcados se convierten para que puedan reanudarse.

Una revisión convertida no detecta un cambio del prompt hasta que se vuelve a guardar. Revertir la migración restaura las columnas antiguas: las rutinas que se ejecutaban como permite el agent vuelven a hacerlo, y todas las demás vuelven a preguntar antes de sus herramientas que cambian algo.

Las rutinas con presupuesto comparten una clave de concurrencia de la cola para evitar que eventos simultáneos admitan varios modelos sobre el mismo gasto completado. La extracción de memoria también se ejecuta en serie por organización y rol de mantenimiento. Cada trabajo comprueba el presupuesto actual; una llamada ya admitida todavía puede terminar por encima del límite.

Las alertas de trabajos pausados de todo el despliegue conservan el estado normal de lectura y descarte de notificaciones; no se presentan como casos de una organización.

### Rutinas, conversaciones de trabajo e Inbox { #routines-working-conversations-and-inbox }

**Routines** reúne tareas programadas, tareas por eventos y plantillas de
supervisión de solo lectura. Un trigger determina _cuándo_ se ejecuta la rutina;
la plantilla de supervisión limita _qué_ puede hacer. Use una rutina por
responsabilidad, sin duplicar una observación y una tarea programada para el mismo buzón.

Los hallazgos llegan a Inbox únicamente mediante la herramienta MCP de AgenticOS `publish_inbox_finding`. Cada rutina y monitor la recibe automáticamente, incluso sin vinculación de plataforma. La credencial implícita no tiene permisos generales de plataforma: está vinculada a una ejecución activa y publica solo para el propietario de la rutina. No puede elegir otro destinatario, leer el Inbox privado ni administrar la organización. Cada publicación comprueba membresía, consentimiento de fuentes, pausa y vencimiento. Los monitores deben leer correctamente su fuente antes de publicar; los errores de lectura pendientes lo impiden. La urgencia respeta la configuración del propietario.

El agente aporta identificadores estables de elemento y revisión, contexto y el borrador completo solicitado. Una revisión sin cambios permanece silenciosa; una nueva actualiza la misma conversación de trabajo y reabre el caso, mientras los elementos silenciados siguen así. Cada ejecución publica hasta ocho hallazgos. La respuesta final permanece en el registro o chat elegido explícitamente y nunca se analiza para crear tarjetas. El campo antiguo `result_mode` sigue siendo legible, pero ya no selecciona entrega estructurada automática. Sin cambios no se publica nada, salvo que un monitor deba informar de cada comprobación.

Si archivas la conversación de trabajo de un hallazgo, su siguiente revisión abre una nueva. Cuando un hallazgo no se puede guardar, un monitor de una cuenta integrada vuelve a leer los mismos mensajes una vez más en su siguiente comprobación. Si el hallazgo se rechaza de nuevo, el monitor sigue adelante para no retener los mensajes más nuevos y pide a su propietario que revise la fuente. Un monitor de una conexión MCP no guarda un punto al que volver y avisa a su propietario de inmediato.

Los hallazgos se guardan en la llamada MCP. Un fallo posterior no elimina lo publicado; el intento fallido permanece visible y los reintentos deduplican las revisiones.

Las rutinas nuevas usan por defecto **un historial compartido de solo lectura** (`chat_mode=shared`). Elige **un chat privado nuevo por ejecución** (`chat_mode=per_run`) para conservar cada transcripción completa con sus herramientas en un chat editable propio. Los mensajes posteriores no editan la rutina ni pasan a ser la transcripción de la siguiente ejecución; la memoria configurada sigue aplicándose. El chat aparece en la barra lateral.

Elige **historial compartido** (`chat_mode=shared`) para añadir las ejecuciones a una conversación de sistema de solo lectura. Su creador la ve con `runs:view` y acceso actual al agente; los registros de proyectos siguen sujetos al acceso al proyecto. El creador puede bifurcar una respuesta a un chat privado. Las nuevas ejecuciones no reutilizan automáticamente los mensajes anteriores; la memoria y las lecturas explícitas de fuentes aportan continuidad.

La migración `0351_routine_chat_modes.py` convierte la entrega al chat principal o específico en chats por ejecución; el registro exclusivo y el antiguo modo Inbox pasan al historial compartido. Conserva conversaciones, horarios, pausas, presupuestos y consentimientos de fuentes/herramientas. Los registros existentes pasan a solo lectura; las ejecuciones admitidas sin modo guardado mantienen su entrega anterior. Actualiza API y workers juntos. Los campos antiguos siguen legibles para compatibilidad y downgrade.

Los hallazgos de Inbox conservan sus propias conversaciones de trabajo por elemento de origen estable. No se crea una tarjeta para cada ejecución.

La ejecución desatendida no tiene un canal `ask_user` activo. Si falta información esencial, las instrucciones indican publicar la pregunta y el trabajo bloqueado como hallazgo en Inbox, en vez de suponer una respuesta. Esto no crea por sí solo un formulario de preguntas pausado y reanudable.

Abra la conversación desde Inbox para editar el borrador o solicitar el siguiente
paso. Leer o editar no envía nada ni completa el caso. Siguen vigentes los permisos
y las aprobaciones de herramientas. Las herramientas MCP de plataforma
`list_inbox_cases` y `settle_inbox_case` permiten encontrar el caso y resolverlo
tras completar correctamente el trabajo solicitado o recibir una confirmación
explícita. Inbox y chat comparten estado; al resolver se cancelan notificaciones
pendientes. La supervisión de solo lectura puede preparar texto en la conversación,
pero no guardar ni enviar borradores mediante el servicio de origen.

Las sugerencias nocturnas son independientes y opcionales: proponen mejoras a partir de
las conversaciones y la memoria de una persona y no escanean el buzón. La supervisión usa el
modelo de su agente seleccionado y no requiere un modelo de sugerencias. La
organización controla disponibilidad, frecuencia y presupuesto compartido por
persona para trabajo en segundo plano. Las rutinas ordinarias conservan los límites
del agente, de la organización y su límite propio opcional. Días y hora también
controlan el resumen de hallazgos no urgentes.

El resumen matinal enumera hallazgos no urgentes ya guardados sin otra llamada
al modelo ni otro escaneo de fuentes. Es una notificación, no una segunda rutina.
Las herramientas MCP de Inbox sirven a sesiones iniciadas y credenciales de
confianza de un chat privado; estas últimas solo acceden a casos de ese chat.
Las claves API ordinarias, ejecuciones desatendidas e identidades de respaldo del
publicador no pueden leer ni resolver casos privados de Inbox.

La parte diaria del briefing, con Daily briefing & suggestions activo, también
se cuenta en la base de datos sin llamar al modelo: ejecuciones según cómo
terminaron, aprobaciones y preguntas pendientes, ejecuciones que registraron
llamadas dejadas a una persona (`agent_runs.held_back_calls`) y afirmaciones
vigentes que un agente guardó en la memoria propia de la persona. La revisión de una
vigilancia que no encontró nada no se cuenta.

Una ejecución que dejó una llamada a una persona siguió sin el paso, así que el
briefing la cuenta con la noche como un paso omitido, no en lo que espera a la
persona: no queda nada que aprobar. El briefing mira como máximo una vez cada 20
horas, desde la hora en `organization_members.briefed_at`.


Las conexiones incorporadas de Google, Microsoft, Slack e IMAP también funcionan aquí. [Integraciones incorporadas](integrations.md) explica configuración, selección de cuenta, capabilities, operaciones workflow, sincronización de conocimiento y cursores persistentes.

## Grupos de aprobación { #approval-groups }

Los pasos de aprobación humana y llamadas MCP de workflows pueden indicar personas, grupos de la organización o ambos. Una sola persona elegible decide y debe tener `approvals:decide` de forma independiente. Sin personas ni grupos configurados sigue vigente la regla anterior basada en ese permiso. Un grupo configurado vacío o eliminado nunca permite que decida cualquiera.

La pertenencia al grupo y la cuenta activa se comprueban al decidir. Las notificaciones resuelven miembros elegibles al crear la solicitud y eliminan duplicados con personas indicadas. Incorporarse después puede dar derecho a decidir sin otra notificación; salir o perder permisos lo retira.

Las alertas del agente sobre aprobaciones, presupuesto y uso también admiten grupos como destinatarios elegidos. Solo son audiencias de notificación: no conceden ni restringen autoridad para decidir. Se respetan las preferencias personales de notificación.
