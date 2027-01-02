---
source_sha: "0b232e393a4b"
---

# La app del móvil { #the-phone-app }

Las cubiertas nativas de privacidad ocultan el contenido de la cuenta antes de que iOS y Android capturen la vista del selector de aplicaciones, incluso sin bloqueo biométrico. Al volver se sigue aplicando la política biométrica. Las notificaciones y otros enlaces ajenos a la autenticación no cancelan un inicio de sesión OAuth pendiente en el navegador del sistema.

El inicio de sesión OAuth nativo utiliza PKCE S256. La aplicación conserva un verificador privado; el callback solo contiene su desafío público. El verificador se envía en el cuerpo de la solicitud de intercambio, nunca en una URL. Cerrar sesión elimina las vistas previas nativas de las notificaciones del teléfono.

La consola funciona en el navegador de un móvil y se puede añadir a la pantalla de
inicio como app. La app de AgenticOS para iOS y Android añade lo que solo una app
puede hacer: la pantalla de bloqueo, la Dynamic Island, widgets, la hoja de
Compartir, push con la app cerrada y un bloqueo propio. Como la
[app de escritorio](desktop.md), es un shell alrededor de la consola del propio
despliegue, así que el inicio de sesión, los permisos y las comprobaciones de
tenant son los de la consola.

> **Captura pendiente — la app del móvil, una live activity y los widgets.**

Es una app de [Tauri](https://tauri.app) en `mobile/`, con las mitades nativas -
Swift para iOS, Kotlin para Android - en `mobile/src-tauri/`.

## Disponibilidad e instalación propia { #availability-and-self-installation }

!!! info "iPhone en el App Store, Android para desarrollo"

    La app de iPhone está en el [App Store](https://apps.apple.com/app/agenticos-by-vstorm/id6841941462). Se conecta a un despliegue
    AgenticOS operado por ti o tu organización; no proporcionamos un servidor
    AgenticOS alojado. Android no está en Google Play ni tiene una descarga con
    soporte: compílalo e instálalo tú mismo, como se describe abajo.

El workflow **Apps** compila una APK de depuración Android y una aplicación sin firma
para el simulador iOS. Son verificaciones de desarrollo, no versiones de tienda.
Un build del simulador iOS no se puede instalar en un iPhone físico. Un dispositivo
real requiere firma y perfiles de aprovisionamiento propios para la app y sus extensiones.

Tras clonar el repositorio, instala Rust y las herramientas de plataforma: Xcode en
macOS para iOS, o Android SDK, NDK y JDK para Android. Después:

```bash
cd mobile
bun install --frozen-lockfile
bun run ios        # desarrollo iOS en macOS
# o
bun run android    # desarrollo Android
```

Al iniciar, introduce la dirección de tu despliegue. Debe ser accesible desde el
teléfono; `localhost` en un teléfono se refiere al propio teléfono, no al ordenador
de desarrollo. La [versión del navegador/pantalla de inicio](#installing-the-console-instead)
permite usar la consola sin compilar la app nativa.

La pantalla de bienvenida ofrece **Scan a code** y **Enter the address**, y debajo
**I don't have a server**. Esa pantalla explica que AgenticOS se ejecuta en un
servidor al que se conecta el teléfono, que una empresa puede tener ya uno y que la
app de escritorio ejecuta AgenticOS en un ordenador. **Get the desktop app** abre
la [versión de GitHub](https://github.com/vstorm-co/agenticos/releases/latest) en
el navegador del sistema. El workspace local de la app de escritorio solo responde
en el loopback de ese ordenador, así que la pantalla dice claramente que el
teléfono necesita un servidor al que pueda llegar; el teléfono no puede conectarse
al workspace local.

El workflow de versiones activa la distribución por separado para cada plataforma.
Android usa `AGENTICOS_MOBILE_RELEASES_ENABLED=true`. iOS usa
`AGENTICOS_TESTFLIGHT_ENABLED=true` y la configuración de firma descrita en
[versiones de aplicaciones](desktop.md#installers-and-updates). Con
`AGENTICOS_APP_STORE_SUBMISSION_ENABLED=true`, una versión que haya cambiado la app
también va a la revisión de la App Store. Los builds normales de CI siguen activos.

## Iniciar sesión { #signing-in }

Al escanear se muestran primero el nombre y el correo de la cuenta de destino. Confirma la cuenta para iniciar sesión; cancelar mantiene la sesión actual. La vista previa no consume el código ni prolonga su minuto de validez.

**Ajustes → App móvil** en la consola muestra un código QR; al escanearlo con la
app, puedes confirmar el inicio de sesión con tu cuenta. Mostrarlo pide confirmar que eres tú si
iniciaste sesión hace tiempo. Un código sirve una vez, durante un minuto, mientras la sesión de la
consola que lo mostró siga iniciada, y la
sesión del móvil se abre solo tras confirmarlo, con el nombre del propio móvil.
También funciona escribir la dirección del servidor e iniciar sesión. La sesión
sobrevive a los reinicios, y la app se bloquea tras Face ID, Touch ID o la huella
después de cinco minutos fuera.

**Sesiones activas**, en Ajustes → Cuenta y seguridad, lista cada dispositivo con sesión
iniciada: «AgenticOS for iOS 0.2.0» para la app, el navegador en otro caso, y
cuáles reciben push. Revocar una allí cierra la sesión de esa app al instante.

Para eliminar una cuenta normal, abre **Ajustes → Cuenta y seguridad → Eliminar cuenta**. Confirma tu identidad si ha pasado un tiempo desde que iniciaste sesión.

Si la conexión inicial o el regreso del inicio de sesión no termina de cargar
en 30 segundos, la app vuelve al formulario del servidor con la dirección
guardada y un mensaje de conexión. Reintenta o escribe otra dirección. Una copia
sin conexión que carga correctamente permanece abierta.

## Preparación de la conexión y servidores guardados { #connection-readiness-and-saved-servers }

Desde el inicio de sesión o el registro, toca **Cambiar de servidor** para abrir las conexiones guardadas.

Tras iniciar sesión, **Termina de configurar este teléfono** comprueba la cuenta,
un agente publicado disponible, el bloqueo y las notificaciones. También se ofrece
a cuentas existentes con ajustes pendientes. Continuar aplaza los pasos opcionales;
se pueden revisar en **Ajustes → Aplicación móvil**. Si cambian los ajustes que
faltan, se ofrece otra revisión. La cámara solo se solicita al escanear y el
micrófono al iniciar voz, nunca durante estas comprobaciones. Si iOS deniega
notificaciones, un botón abre los ajustes del sistema; al volver se revisa el permiso.

**Ajustes → Aplicación móvil → Cambiar servidor** abre las conexiones guardadas.
Asigna un nombre, escanea otro código o introduce una dirección. Se guardan hasta
20 servidores. La dirección existente se migra automáticamente. Volver abre el
chat con su sesión persistente. Las cookies y los datos sin conexión no se copian
entre orígenes; cerrar sesión o cambiar de cuenta sigue borrando su caché del
dispositivo. Cada servidor debe tener un nombre de host diferente: los puertos no
aíslan cookies. Quitar una entrada no borra los datos del navegador; cierra sesión
antes de compartir el teléfono.

Cambiar elimina primero el registro push del servidor anterior. Si tiene un
registro, ese servidor debe estar accesible. Activa push explícitamente en el
siguiente. No se mantienen notificaciones de varios servidores a la vez. Las
políticas de la organización sobre servidor y bloqueo tienen prioridad;
desactivar el bloqueo requiere autenticación del dispositivo.

El cambio también borra Live Activities anteriores, acciones pendientes y
agentes fijados en widgets. Los toques de notificaciones nativas se vinculan al
inicio de sesión que registró push; una notificación tardía no abrirá una
conversación en otro servidor.

Cambiar la cuenta vinculada elimina las notificaciones de Android ya mostradas.
Cambiar de servidor también elimina los agentes fijados de las acciones rápidas
del icono de la app iOS.


## Privacidad de notificaciones { #notification-privacy }

Las actividades en directo de aprobación muestran la acción y el agente que la solicita. Abre la solicitud para revisar los argumentos y decidir.

Las preferencias del teléfono pertenecen al inicio de sesión actual. **Ajustes →
Notificaciones** permite ocultar el texto; los ajustes del chat permiten silenciar
una conversación. El servidor las aplica antes de enviar APNs o Web Push, incluso
con la aplicación cerrada. Un chat visible y enfocado renueva cada 30 segundos una
supresión de 90 segundos. Salir del chat o pasar a segundo plano borra el foco;
si el proceso termina sin limpieza, caduca como máximo a los 90 segundos. Esto
afecta a push, no a la bandeja de entrada ni a las Live Activities en curso.

El test confirma la aceptación del servicio push, no la visualización en ese
teléfono. Comprueba la pantalla de bloqueo o el centro de notificaciones. Android
usa UnifiedPush y ofrece instrucciones de instalación de ntfy si falta un
distribuidor. iOS distingue la falta de configuración APNs de la organización y
un permiso del sistema denegado. No se añade Firebase.


## Push { #push }

| Dónde | A través de | Se activa en |
|---|---|---|
| iPhone | El servicio push de Apple, con la clave APNs propia de la organización (Admin → Ajustes) | Ajustes de la app → Notificaciones |
| Android | ntfy (ntfy.sh o un servidor propio de la empresa), no Google | Ajustes de la app → Notificaciones, con la app ntfy instalada |
| Un navegador, o la consola añadida a la pantalla de inicio | Web Push, con la clave propia del despliegue | Ajustes → Notificaciones |

Las notificaciones de cada evento - correo, push - se eligen por evento en Ajustes
→ Notificaciones, donde el encabezado de columna de un canal también lo activa o
desactiva para todos los eventos a la vez. Una notificación abre su página a través del bloqueo de la app.

Un mensaje en una sala o un mensaje directo llega a los móviles y navegadores de las demás personas, salvo que lo lean en unos segundos. Una respuesta en un hilo llega a quienes escribieron en él. Una sala muestra una sola notificación a la vez, la más reciente. No llega nada de una sala que has silenciado ni de alguien a quien has bloqueado, y durante **Focus** llega sin sonido. Un mensaje que te nombra se avisa como mención. La respuesta de un agente en tu propio chat te llega cuando has salido de él.

El push registrado por un inicio de sesión se detiene cuando la sesión se revoca
o caduca. Un token vinculado solo recibe mensajes si su sesión pertenece al
mismo usuario. Las suscripciones antiguas sin sesión registrada conservan su
permiso; elimínalas y regístralas de nuevo para vincularlas al dispositivo
actual.

Las vistas previas de APNs se acortan para que el mensaje completo quepa en
4 KiB; una URL de destino demasiado larga abre el dashboard. Un error de tema o
entorno APNs conserva el registro del dispositivo para poder corregir la
configuración. Si al menos un dispositivo acepta el push antes del límite de
tiempo, el envío se considera realizado y no se repite en los ya notificados.


## Fuera de la app { #outside-the-app }

Las **live activities** - la pantalla de bloqueo y la Dynamic Island en iOS, una
notificación permanente en Android - muestran lo que está en marcha para ti:

- tus runs en curso, con un reloj, pero sin el
  [trabajo de la plataforma](governance.md#what-the-dashboards-aggregates-show);
- una aprobación pendiente, con Revisar aprobación;
- una pregunta cuya respuesta espera un agent, que abre su conversación;
- una llamada de voz en curso, con su reloj, que avisa cuando el agent pregunta
  algo.

Después de desbloquear la app, **Revisar aprobación** abre esa solicitud en la
cola. La app comprueba que sigue pendiente y muestra los argumentos. Elige
Aprobar o Rechazar en la app. Si la solicitud ya no está disponible, cierra
el aviso para volver a la lista. Los enlaces antiguos abren la cola sin tomar
una decisión.

**Widgets.** El widget de resumen cuenta las aprobaciones que te esperan y tus runs
en curso, con la hora del recuento, y la parte del budget mensual de la
organización que queda cuando tiene un límite. El widget de agents fijados abre un
chat nuevo con un agent que fijaste en su página; en Android, fijarlo también pone
un acceso directo en el launcher con la cara del agent. Las cifras son de la
consola y se renuevan cada vez que las lee.

En el iPhone, el widget de acceso rápido abre un chat nuevo, la bandeja de
entrada o la lista de agentes. Los botones de voz inician el dictado o una
llamada. El widget de chats recientes enlaza hasta dos de tus conversaciones.
Muestra el nombre del agente y la hora, sin el título ni el texto del mensaje.
Omite los chats silenciados y archivados. Al ocultar las vistas previas de las
notificaciones también se oculta la lista. Abre la app para actualizarla.

**Atajos.** El menú de pulsación larga del icono, Atajos y Siri, el botón de
Acción y el Centro de control en iOS, y un mosaico de Ajustes rápidos en Android
inician una llamada de voz, un dictado, un chat nuevo o las aprobaciones.

**Compartir con AgenticOS.** La hoja de Compartir de cualquier app ofrece
AgenticOS: texto, enlaces, fotos y archivos (hasta 20 MB cada uno) llegan a un
mensaje nuevo. Con la app bloqueada no se adjunta nada.

## Dentro de la app { #in-the-app }

- **Quién responde.** El agente seleccionado aparece centrado en la parte superior del chat. Toca su nombre para elegir un agente o un flujo de trabajo para el siguiente mensaje. Toca `+` para cambiar el modelo o el modo de aprobación, o para adjuntar un archivo. En las listas largas puedes buscar por nombre o descripción. Toca la estrella para elegir el agente predeterminado de los chats nuevos.
- **Paneles y listas.** Arrastra el tirador o el título de un panel hacia abajo para cerrarlo. Si lo arrastras despacio una distancia corta y lo sueltas, el panel queda abierto. Cuando vuelvas directamente de la página de detalles a la lista, la aplicación resaltará la fila que abriste si sigue disponible.
- **Intervalo de fechas.** En el resumen o en la vista de actividad, toca el período y elige un intervalo personalizado. Toca dos fechas en cualquier orden. Puedes cambiar de mes entre las dos selecciones. Vuelve a los períodos predefinidos con la flecha para conservar el filtro anterior.
- **Bandeja de entrada.** Decide un asunto cada vez: la tarjeta muestra lo que se pide, con las respuestas al alcance del pulgar, y **Later** pasa al siguiente. **Show as a list** devuelve las filas; un filtro siempre muestra una lista. En ella, abre la conversación asociada o comenta el elemento con un agente. Las demás acciones están en el menú del elemento.
- **Chat en el móvil.** Usa `+` para abrir Cámara, Fotos o Archivos. En iPhone y Android se abre directamente la opción elegida. Si falla, puedes volver a intentarlo sin perder el borrador. Toca un adjunto para ver su vista previa. El micrófono dicta en el borrador. Si el agente admite llamadas, el botón principal inicia una llamada con el borrador vacío y cambia a Enviar cuando añades texto o un adjunto. Desliza el dedo en horizontal para ver los elementos de la bandeja de entrada de uno en uno. Toca el campo de mensaje para ocultar la bandeja y las sugerencias. Al enviar el mensaje, el teclado se cierra.
- **Dictado en el iPhone.** Si el agente usa el dictado en el servidor, su proveedor transcribe el audio. En los demás casos, permite el reconocimiento de voz cuando iOS te lo pida. Puedes dictar hasta un minuto por grabación, salvo que tu organización establezca un límite más corto.
- **Controles táctiles.** En pantallas estrechas, abre el menú de zoom del flujo de trabajo para ordenar el grafo. Los botones de mano, selección y ajuste de vista y las acciones de cada caso del conjunto de datos tienen zonas táctiles separadas.
- **Gestos.** Desliza una aprobación pendiente a la derecha para aprobarla o a la
  izquierda para rechazarla, y tira de una página hacia abajo para volver a leerla,
  con una vibración cuando soltar va a actuar.
- **Las páginas se mueven como las del móvil.** Una página abierta entra desde el
  borde final y una a la que se vuelve, desde el inicial. Reducir el movimiento lo
  desactiva.
- **Los elementos del propio móvil.** En el iPhone, la barra de estado, el
  teclado y las hojas del sistema siguen el tema de la consola y no solo el del
  móvil. Toca la barra de estado para volver arriba. El teclado se abre sin la
  barra del navegador con anterior, siguiente y OK; arrastra la página para
  ocultarlo.
- **Un título que sigue a la vista.** Cuando el título de una página sube por
  debajo de la barra superior, la barra lo muestra. Un interruptor da una vibración
  bajo el dedo al cambiar.
- **Barra de navegación.** Una barra al pie de la pantalla abre **Chat**,
  **Inbox**, un chat nuevo, **Salas** y **More**, el menú completo. Desaparece
  en una conversación abierta, que tiene su menú arriba, y mientras escribes.
  Solo ves las páginas que puedes abrir.
- **Menú del móvil.** Los botones flotantes abren el menú y los ajustes del chat. Toca **Responder** debajo de la última respuesta o mantén pulsado el espacio junto a un mensaje para abrir sus acciones. Mantén pulsado el texto para seleccionarlo. Mantén pulsada una conversación o una sala en una lista para abrir su menú. En el menú de la cuenta, al abrir Idioma se cierra Apariencia y viceversa.
  En la app y en el navegador móvil, **Chat** ofrece la
  búsqueda, el selector de organización, un chat nuevo, la bandeja
  de entrada y las notificaciones. En el chat, el menú muestra tus conversaciones.
  Tu cuenta queda abajo. Elige **Developer** para ver todas las páginas a
  las que tienes acceso. La app y el navegador recuerdan la selección por
  separado. En Configuración, Administración y las vistas de detalles, desliza hacia la derecha para volver.
  En las páginas principales, este gesto abre el menú. Desliza hacia la izquierda para cerrar.
  Desliza las tarjetas de la bandeja de entrada para ver los demás elementos.
- **Editar documentos.** Toca el lápiz en la vista previa de la aplicación para editar el borrador. La barra de formato está sobre el teclado. Deslízala hacia los lados para ver más herramientas. En **⋯** encontrarás el código fuente, el historial, los datos vinculados y las opciones para compartir.
- **Adjuntos en el iPhone.** Fotos y Archivos se abren a media pantalla.
  Arrastra el tirador hacia arriba para ver más o hacia abajo para cancelar.
- **Consentimiento antes del primer mensaje.** La app del móvil pregunta una
  vez por cuenta, antes de enviar nada a un modelo. La pregunta nombra los
  proveedores de IA y los modelos configurados en tu organización. El campo de
  mensaje se abre después de aceptar, y la aceptación queda guardada en la
  cuenta, así que una reinstalación o un segundo móvil no vuelven a preguntar.
  Consulta la [protección de datos](data-protection.md#what-leaves-the-deployment).
- **Denunciar y bloquear.** La bandera bajo un mensaje
  [lo denuncia](governance.md#reported-messages) y puede bloquear a un
  compañero.
- **Botones redondos y hojas.** Los botones de la barra superior son redondos y
  flotan sobre la página, y su borde aparece solo cuando la página pasa por
  debajo. Una hoja tiene el botón de cerrar a la derecha y el título centrado.
  Toca la línea sobre una respuesta, como «Worked for 12s · 3 steps», para abrir
  sus pasos en una hoja, sobre una línea de tiempo.

El formulario de acceso y el chat se ajustan al área visible sobre el teclado,
incluidas la barra de estado y la zona de gestos. Los controles táctiles mantienen
un área de pulsación amplia aunque el icono sea pequeño; copiar y ocultar consejos
siguen disponibles sin pasar el puntero. El aviso de cookies del navegador no
tapa el acceso en la aplicación nativa.

## Sin red { #without-a-network }

La app del móvil, la app de escritorio y la consola añadida a la pantalla de inicio
guardan una copia en el dispositivo durante siete días: la lista de conversaciones,
las veinte conversaciones abiertas por última vez con sus archivos más nuevos, las
listas de salas, proyectos y agentes, el Inbox, la cola de aprobaciones y el gasto, los fallos y las conversaciones por
retomar del dashboard. La copia está sellada con una clave que ningún script puede
leer y se borra al cerrar sesión, al cambiar de organización o al perder el acceso a
ella; una pestaña normal del navegador no guarda nada.

Las conversaciones, las salas, el Inbox, las aprobaciones y los agentes muestran su copia al
instante, también con red, y la respuesta del servidor la sustituye cuando llega.

Sin red, la consola muestra la copia guardada y la hora en que se guardó.
Los mensajes de la cola se conservan al cerrar la app. El chat abierto envía
los mensajes pendientes al recuperar la conexión. Pulsa **Ver cola** para
consultar el número de mensajes de cada chat y abre los demás chats uno a uno
para enviarlos. Puedes reanudar los envíos en pausa en el chat. Si el servidor
rechaza un mensaje, se muestra «No enviado» con el motivo hasta que lo reenvíes
o lo elimines.

## Instalar la consola en su lugar { #installing-the-console-instead }

En un navegador que puede instalarla, una franja bajo la cabecera de la consola lo
ofrece: ventana propia, push y un icono en la pantalla de inicio, sin los extras
nativos de arriba. En un iPhone explica cómo - Compartir y luego Añadir a pantalla
de inicio. Si se descarta una vez, no vuelve en ese navegador.

## Gestión de dispositivos { #device-management }

Una organización puede fijar el servidor al que se conecta la app, bloquearlo para
que nadie apunte la app a otro sitio y forzar el bloqueo biométrico activado o
desactivado - las claves `serverUrl`, `serverLocked` y `biometricLock` (`person` |
`on` | `off`) en las configuraciones gestionadas de Android y la configuración de
app gestionada de iOS (AppConfig). Una política que no se puede leer se ignora en
lugar de dejar a alguien fuera.

## Dónde está en el árbol { #where-it-sits-in-the-tree }

- `mobile/src-tauri/src/` - los plugins de Rust que llama la consola: live
  activities (`live.rs`), widgets (`widget.rs`), fijados, compartir, push y
  configuración gestionada.
- `mobile/src-tauri/ios/Sources/AgenticOSNative/` - los plugins de iOS y los tipos
  que la extensión de widgets comparte con la app.
- `mobile/src-tauri/gen/apple/Widgets/` - los widgets, los controles y la live
  activity.
- `mobile/src-tauri/gen/android/` - el proyecto de Android: los plugins, los
  widgets y sus diseños.
- `frontend/src/components/mobile/` - la mitad de la consola: lo que está en
  marcha, las cifras del widget, las acciones que devuelve la app.

## Resumen { #recap }

- **La consola se queda en el servidor.** La app la abre y añade las superficies
  propias del móvil.
- **En vivo fuera de la app**: runs, aprobaciones, preguntas y llamadas en la
  pantalla de bloqueo; cifras, budget y agents fijados en los widgets.
- **Push sin Google** en Android, con la clave propia de la organización en el
  iPhone.
- **Una copia en el dispositivo**, sellada, para cuando no hay red.
