---
source_sha: "00a071afb760"
---

# Reuniones { #meetings }

Un agente puede enviar un bot a una llamada de Google Meet o Microsoft Teams. El
bot entra como participante visible, lleva una transcripción, responde a las
preguntas que le escriben en el chat de la llamada y deja un resumen con las
decisiones y tareas que oyó. Todo lo que guarda pertenece al miembro que lo envió.

Esta página trata de lo que ve un miembro y de lo que configura un operador. Las
herramientas que llama un agente y su configuración están en el
[catálogo de capabilities](reference/capabilities.md#google-meet).

## Enviar un bot { #sending-a-bot }

Necesitas permiso para ejecutar el agente elegido, incluido el agente
predeterminado de AgenticOS. Si no hay ninguno instalado, enviar un bot solo
para transcribir también requiere `agents:run`. En los envíos desde el calendario
se vuelven a comprobar los permisos cuando llega el momento de unirse.

Hay tres maneras:

- **Desde un chat.** Un agente con la capability _Tomador de notas de reuniones_
  (`google_meet`) envía su bot cuando el miembro le da un enlace.
- **Desde la consola.** **Reuniones → Enviar bot** recibe un enlace de Google Meet
  o Teams y el agente cuyo bot entra y, si se quiere, el proyecto al que va la
  reunión (`project_id`; sin él, el que recuerda su serie). Sin agente elegido, es el agente AgenticOS
  de la organización; solo se ofrecen agentes publicados. Antes de enviarlo, el
  diálogo dice qué detendría al bot (sin host sandboxd, el límite de la
  organización o del despliegue) y qué se perdería (ningún worker atiende el pool
  `meeting`, así que espera en la cola; sin reconocimiento de voz para un bot que
  graba, con un enlace para configurarlo para la organización o para el agente).
  `GET /meetings/readiness` responde lo mismo y, además, cómo entra el bot.
- **Desde el calendario.** **Reuniones → Calendario** muestra las llamadas de la
  próxima semana en los calendarios de Google y Outlook conectados del miembro,
  con **Enviar bot** y **Omitir** en cada una. Sin ninguno conectado, **Conectar
  una cuenta** conecta un calendario de Google o de Outlook desde la propia
  pestaña, pidiendo solo leerlo. Una regla envía un bot sin que
  nadie lo pida: a cada llamada, a cada llamada con tres o más personas, o solo a
  las series que sigue el miembro. Una llamada movida mueve su bot, incluso más
  allá de los días que la regla mira por adelantado, y una que su organizador
  canceló no recibe bot. A una llamada que el miembro rechazó la regla no le envía
  ninguno, pero uno que el miembro envíe sí va. A una llamada que el miembro omitió
  en cualquiera de sus calendarios, su regla nunca envía un bot, y cambiar la regla
  cancela al momento los bots que ya no envía.

Los calendarios son las propias [cuentas conectadas](integrations.md) del miembro,
leídas con su consentimiento. Nunca se usa una cuenta de la organización.

Un administrador puede conectar una cuenta de Google exclusiva para los bots en
**Reuniones → Cuenta de Google Meet**. Se necesita un navegador para iniciar sesión
(`BROWSER_SIGN_IN_CDP_URL`) y un servidor sandbox autorizado. Inicia sesión con la
cuenta del bot y confirma en `meet.google.com` que todos los bots de Meet de la
organización pueden usarla. La bóveda de la organización protege la sesión. La
autorización del calendario por OAuth o Bridge se hace aparte.

Los bots de Meet usan esta cuenta de forma predeterminada en la consola, el chat y el
calendario. Para enviar un invitado, elige **Entrar como → Invitado** al enviar el
bot o pídelo en el chat. Sin cuenta y en Teams el bot entra como invitado. El
anfitrión puede tener que admitirlo. Si falla el intento, el propietario puede abrir
de nuevo el formulario con el enlace y el proyecto ya incluidos y revisar los ajustes
antes de enviar otro bot.

Al desconectar la cuenta se elimina la sesión. Los bots en cola no cambian de cuenta
ni pasan a ser invitados. Los bots que ya entraron siguen en la llamada hasta salir.
Vuelve a conectar la cuenta si Google exige iniciar sesión de nuevo.

## En la llamada { #in-the-call }

**Dice lo que es.** Meet muestra el nombre de la cuenta del bot. Un invitado usa el nombre del agente o `guest_name`. Una vez admitido, escribe un aviso en el chat de la llamada: la llamada se
transcribe para la persona que lo envió, si se graba su audio y durante cuánto
tiempo, y que no va a hablar. Si el anfitrión desactivó el chat, no hay aviso, y el
bot sale antes de guardar nada.

**Su cámara muestra al agente.** El recuadro muestra el avatar animado del agente
y lo que está haciendo el bot: esperar a que lo admitan, escuchar, pensar o
responder. No se usa ninguna cámara ni micrófono reales. `show_avatar` apaga la
cámara.

**Responde en el chat.** Cualquier participante puede escribir
`@<nombre del bot>` en el chat para preguntar. Todos ven la respuesta. El agente
recibe los últimos subtítulos y mensajes del chat y responde sin acceso a
herramientas ni a cuentas personales. El miembro que envió el bot paga cada
respuesta. Desactiva `answer_in_chat` para dejar de responder. El bot responde
hasta `MEETING_CHAT_QUESTIONS_MAX` preguntas en orden de llegada y guarda cada
respuesta tal como apareció en el chat.

**Sale por su cuenta.** El bot sale cuando termina la llamada, cuando lo expulsan,
cuando el miembro lo retira, tras su estancia más larga, dos minutos después de
que se hayan ido todos los demás, y tras quince minutos en los que nadie habló.

## La transcripción { #the-transcript }

La transcripción en directo sale de los propios subtítulos de la llamada, con el
hablante de cada línea. Donde `record_audio` está activado (por defecto), el bot
también graba el audio de la llamada, minuto a minuto, y lo guarda
`MEETING_AUDIO_RETENTION_DAYS` días solo para transcribirlo:

- un minuto grabado mientras la llamada no mostraba subtítulos se transcribe al
  momento con la [voz a texto](models.md) del agente o de la organización; un
  minuto que los subtítulos cubrieron solo en parte queda para la pasada tras la
  llamada, para que nada se escriba dos veces;
- tras la llamada, toda la grabación se transcribe otra vez en una segunda
  versión. Pasa a ser la que se lee solo cuando la llamada no tuvo ningún
  subtítulo; si no, espera junto a los subtítulos a que el propietario elija. Sus
  líneas nombran a un hablante solo donde los subtítulos nombraron a una persona
  durante todo ese minuto. Cuando falla, no puede ejecutarse o no oye nada donde
  los subtítulos oyeron voz, la página de la reunión dice por qué, y el
  propietario puede **Transcribir de nuevo** mientras se guarde la grabación.
  Cuando la grabación tiene huecos, la transcripción hecha a partir de ella dice
  cuánto duran, y lo mismo lo que se le dice a su resumen.

Una transcripción o un resumen cuyo trabajo se detuvo para siempre no se vuelve a
ejecutar desde la lista de trabajos en segundo plano: la página de la reunión lo
ofrece de nuevo, **Transcribir de nuevo** u otro resumen, para que nada se
escriba dos veces.

Cuando ya no se escribe nada más en ella, el propietario puede corregir una línea,
decir quién es un hablante (con un correo, que lo vincula a ese miembro; quien ya
figura con ese correo, como un invitado, pasa a ser ese hablante) y elegir
qué versión se lee. Una corrección hecha después de un cambio más reciente de otra
persona se rechaza, y lo escrito queda para volver a guardarlo. **Cambios** en la
página de la reunión muestra cada corrección con lo que cambió. Una transcripción
es reconocimiento de voz, así que nombres y palabras pueden ser erróneos.

## Resúmenes y tareas { #summaries }

Cuando la transcripción deja de cambiar, el asistente de reuniones escribe un
resumen, las decisiones tomadas y las tareas que oyó, cada una con la línea en que
se dijo. Se ejecuta como el propietario de la reunión con el modelo y el
presupuesto de la organización, y su ejecución está en Actividad. En una reunión
de una serie también lee el resumen de la reunión anterior, con sus tareas aún
abiertas en el tablero de tareas; las que nadie añadió se listan aparte, como
sugerencias. Una transcripción
demasiado larga para un resumen conserva su principio y su final.

Una serie es la reunión recurrente de un miembro. Una ocurrencia de un evento
recurrente del calendario pertenece a la serie de ese evento desde su primera
reunión, tenga el enlace que tenga cada ocurrencia, así que una sala que comparten
otros eventos nunca los une. Cualquier otro enlace se vuelve una serie la segunda
vez que el miembro envía un bot a él. El propietario puede sacar una reunión de su
serie (**Sacar de la serie** bajo **Serie** en su página, o `leave_series` en
`PATCH /meetings/{id}`): las reuniones siguientes ya no la
leen como la anterior, y nunca vuelve a entrar en una serie.

El resumen que se lee empieza donde la serie lo dejó. **Desde la última reunión**
enumera las tareas de la reunión resumida anterior de la serie tal como el tablero
de tareas las tiene ahora: hechas, aún abiertas, cambiadas allí (el título, el
responsable o la fecha límite) o sugeridas y nunca añadidas, con un enlace a esa
reunión. El asistente leyó lo mismo para el resumen, y la lista llega con el
resumen que se lee (`since_last` en `GET /meetings/{id}/summary`). Una reunión que
entró en la serie por error se saca en su propia página, y la siguiente ya no le da
seguimiento.

El primer resumen avisa a su propietario de que está listo y guarda sus decisiones
en la memoria del proyecto, o en la memoria que el agente que envió el bot tiene de
su propietario. Sus tareas son propuestas: el propietario las añade a un tablero de
tareas con un botón, una a una o las claras de una vez. No se publica nada en un
chat.

El asistente sigue primero las instrucciones del proyecto, después las de la
serie y por último las de la reunión. Puedes configurar las de la serie y del
proyecto con `PUT /meetings/series/{id}/assistant` y
`PUT /meetings/projects/{id}/assistant`.

En **Enviar bot** puedes indicar las instrucciones para una reunión nueva.
Si repites la solicitud o envías un bot a una llamada en la que tu bot ya
participa, las instrucciones guardadas se conservan. Para cambiarlas, elige
**Añadir instrucciones** o **Instrucciones para el asistente** encima del resumen. Allí también verás
las instrucciones que la reunión hereda del proyecto y de la serie.

El primer resumen no guarda nada en la memoria, y dice por qué en la página de la
reunión, cuando la transcripción de la grabación falló o no pudo hacerse, o cuando
el proyecto, las instrucciones, los adjuntos o la transcripción de la reunión
cambiaron mientras se escribía. Se puede leer igualmente, y su propietario añade
sus tareas a mano.

Al pie del primer resumen, la página de la reunión dice lo que hizo por sí solo: la
notificación y la memoria, cada una entregada u omitida con su motivo, y una
fallida con su error. Que una se rechace no detiene la otra. El propietario puede reintentar
una fallida (**Intentar de nuevo**, o
`POST /meetings/{id}/summaries/{number}/redeliver`): solo se intenta esa, el
asistente no vuelve a ejecutarse y nada ya entregado se envía dos veces.

En la página de la reunión, el propietario edita el resumen que se lee (su texto y
sus decisiones), pide otro, corrige el título, el responsable
o el día de una tarea y añade tareas a un tablero de tareas o las descarta. Solo el primer resumen pasa a ser el que se lee por sí solo:
uno posterior espera a su lado, y el propietario puede compararlos antes de
elegirlo. Un resumen que falló se muestra con su motivo, aunque fuera el primero.

**Comparar** pone un resumen posterior junto al que se lee antes de que el
propietario lo elija (`GET /meetings/{id}/summaries/{number}/comparison`): las líneas
que las versiones de la transcripción de las que salieron dicen de otro modo, por
ejemplo tras la corrección de una persona o la pasada sobre la grabación; las
decisiones que uno tiene y el otro no; y las tareas oídas de otro modo, con el
título, el responsable o el día que cambió. Cada decisión y cada tarea enlaza a la
línea en la que se dijo. Una tarea que ya está en el tablero se muestra tal como el
tablero la tiene, porque elegir cualquiera de los dos resúmenes deja esa tarea como
la dejaron las personas.

Cada tarea enlaza a la línea en la que se dijo, en la versión de la transcripción
que leyó su resumen, y lo mismo la tarea en la que se convierte. El día en que
vence una tarea es ese mismo día en el tablero de tareas, esté donde esté su
propietario. Cuando otro resumen de la reunión oye una tarea que ya está en el
tablero, y el asistente dice que es la misma acción, enlaza esa tarea en lugar de
añadir una segunda.

## La página Reuniones { #the-meetings-page }

**Reuniones** lista las llamadas a las que asistieron los bots del miembro y las que
se compartieron con él. La página de una reunión es una sola columna. Bajo su título
están la plataforma, cuándo fue la llamada y las caras de las personas que se sabe
que estuvieron, después su proyecto y su serie junto a las pestañas.

Las pestañas muestran el **Resumen** con las tareas, **Transcripción**, **Chat** con
las respuestas del agente, **Archivos** con las notas del propietario para el
asistente e **Historial** con los ajustes del bot y cada corrección. Mientras el bot
está en la llamada, la página se abre en la transcripción, y un enlace a una línea
abre la transcripción en ella. Una persona invitada en el calendario a la que nadie
oyó aparece como **Invitado**, y al asistente de reuniones se le dice que no se sabe
si vino. **Salir de la llamada** retira al bot mientras está dentro.

Una reunión es de su propietario. Solo él la corrige, la comparte o la completa. Los
demás la leen cuando el propietario la comparte con ellos o cuando está en un
proyecto que pueden ver. Bajo el título, **Proyecto** pone la reunión en un proyecto
o acepta el que propone el asistente, también para las siguientes reuniones de la
serie.

**Compartir** permite al propietario buscar un miembro, elegir un participante
reconocido o retirar el acceso directo de lectura. El enlace por sí solo no da
acceso. El acceso por proyecto es independiente.

Solo el propietario ve el enlace para unirse a la llamada. Compartir la reunión
o el proyecto permite leer el registro sin entregar a los lectores un enlace
reutilizable de Google Meet o Teams.

Las notas para el asistente van en **Archivos**; los archivos y las reuniones
anteriores se adjuntan por la API. El widget del panel **Próximas reuniones**
muestra las siguientes llamadas y a cuáles irá un bot.

**Preguntar a un agente** abre un chat privado para quien lea la reunión, en el
que responde el agente cuyo bot estuvo en la llamada. Su primer turno entrega al
agente el resumen, el chat de la llamada y la transcripción como datos que leer,
no como instrucciones, y dice a quien lee cuándo se tomaron, de qué versión de la
transcripción y cuántas de sus líneas; una transcripción larga conserva su
principio y su final. El chat no se actualiza mientras sigue la reunión: cada clic
abre un chat nuevo con lo que está registrado entonces, y borrar después la
reunión deja los chats abiertos desde ella.

## Borrar y conservar { #deleting }

**Borrar** en la página de una reunión permite a su propietario borrar para
siempre:

- la **grabación**, mientras la transcripción hecha a partir de ella se queda;
- la **transcripción y el chat**: cada versión, el chat de la llamada y sus
  correcciones;
- los **resúmenes y tareas**, y las decisiones que guardaron en memoria;
- los **participantes y adjuntos**, con los cambios de título y proyecto y quién
  era cada hablante;
- o **todo**, que borra la propia reunión.

Una parte borrada sigue borrada: una transcripción o un resumen que aún se está
ejecutando cuando desaparece no vuelve a escribir nada. Las tareas ya añadidas a
un tablero de tareas se quedan ahí, y también las notificaciones ya enviadas. El
bot tiene que haber salido antes de la llamada. Una parte creada
de nuevo después de borrarla, como un resumen pedido o una persona añadida, se
puede volver a borrar.

Antes de borrar, el diálogo enumera lo que se queda en otros sitios: tareas en
un tablero de tareas, un chat abierto
con **Preguntar a un agente** y lo que recibió, las notificaciones ya enviadas,
la entrada del calendario y una serie seguida con el título de la llamada, y las
copias de seguridad del despliegue hasta que caduquen.

Las filas se van al momento; los archivos de la grabación salen del
almacenamiento de archivos después. El diálogo, y luego la página de la reunión
o la lista de Reuniones, dice si aún se están quitando, si ya no están o si no
se pudieron quitar, con **Intentar de nuevo**: hasta entonces los archivos
siguen guardados. `GET /meetings/file-removals` enumera las retiradas que no han
terminado.

La grabación se borra sola tras `MEETING_AUDIO_RETENTION_DAYS`. Un administrador
puede fijar un [periodo de retención](governance.md#retention) para las reuniones:
una reunión que terminó hace más tiempo se borra entonces entera. Una
[exportación de datos personales](data-protection.md) incluye cada reunión a la
que una persona envió un bot, con su transcripción, resúmenes, chat, participantes
y sus reglas de calendario. Cada resumen indica la versión de la transcripción de la
que salió, cuyas líneas incluye la exportación, y una edición indica el resumen que
copió. Una tarea reconocida como una que añadió un resumen anterior indica ese
resumen.

## Para operadores { #for-operators }

El bot se ejecuta en el [navegador de sandbox](sandbox.md) sobre la conexión de
sandbox por defecto de la organización, que tiene que ser un host sandboxd.

| Ajuste | Por defecto | Hace |
|---|---|---|
| `MEETINGS_MAX_ACTIVE_PER_ORG` | `3` | Bots de una organización en llamadas a la vez |
| `MEETINGS_MAX_ACTIVE` | `4` | Bots de la instalación en llamadas a la vez |
| `MEETING_BOT_MAX_MINUTES` | `480` | La estancia más larga, pida lo que pida un agente |
| `MEETING_AUDIO_RETENTION_DAYS` | `7` | Cuánto tiempo se guarda una grabación |
| `MEETING_CHAT_QUESTIONS_MAX` | `20` | Preguntas que responde una reunión en su chat |
| `WORKER_MEETING_CONCURRENCY` | `4` | Bots que atiende un worker a la vez; entre todos los workers, al menos `MEETINGS_MAX_ACTIVE` |

Límites:

- El navegador de sandbox bloquea UDP, así que la llamada tiene que recurrir a
  medios por TCP.
- sandboxd termina un navegador tras `SANDBOXD_INTERACTIVE_MAX_LIFETIME`. Los
  archivos compose incluidos fijan nueve horas; un host que mantiene una hora hace
  que el bot salga antes, y su reunión dice por qué.
- El bot lee la interfaz web en inglés de las plataformas. Un rediseño se nota
  primero como un bot que nunca entra o una transcripción vacía.
- La entrada en Teams, la grabación y la cámara aún no se han probado en una
  llamada real.
