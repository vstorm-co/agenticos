---
source_sha: "cf4618753e99"
title: "Ejecutar los sandboxes en una máquina propia"
description: "Lleva la ejecución de código de los agentes a un host sandboxd propio, tras TLS y una lista de IP permitidas, y regístralo como conexión docker."
---

# Ejecutar los sandboxes en una máquina propia { #run-sandboxes-on-their-own-machine }

Los comandos de los agentes se ejecutan en contenedores que inicia `sandboxd`. Por
defecto se ejecuta en el mismo host que la API, y cada sesión puede usar hasta
2 GB de memoria mientras compila. Un host que también ejecuta la base de datos, la
API y otras aplicaciones solo admite unas pocas sesiones a la vez.

Puedes llevar ese trabajo a una máquina propia. La API y la base de datos se quedan
donde están, y la máquina nueva solo ejecuta código. También puedes conservar el
sandbox local: cada agente elige su conexión.

## Qué necesitas { #what-you-need }

- Una máquina Linux con Docker y Docker Compose. Para varios proyectos que compilan
  a la vez, 4 núcleos y 8 GB de memoria son un buen punto de partida.
- Un nombre DNS que apunte a ella, por ejemplo `sandbox.example.com`.
- Los puertos 80 y 443 abiertos a internet, para que se pueda emitir el
  certificado.
- La URL pública de la API del despliegue, accesible desde esa máquina.
- Las direcciones públicas desde las que se conectan la API y los workers del
  despliegue. Solo ellas pueden llegar al sandbox.

## Preparar la máquina { #set-up-the-machine }

1. Copia a la máquina `docker-compose.sandbox-host.yml`,
   `sandbox-host.env.example` y los directorios `docker/browser-egress/` y
   `docker/sandbox-host/` de la versión que ejecuta el despliegue.
2. Crea el directorio de los workspaces:

    ```bash
    sudo mkdir -p /var/lib/agenticos/sandbox-workspaces
    ```

3. Copia `sandbox-host.env.example` a `.env` y complétalo:
    - `SANDBOX_DOMAIN`: el nombre DNS de la máquina.
    - `API_URL`: la URL pública de la API del despliegue, sin barra final.
    - `SANDBOX_ALLOWED_IPS`: las direcciones de la lista anterior, separadas por
      espacios. Sirven IPs y rangos CIDR.
    - `SANDBOXD_TOKEN`: un valor nuevo de `openssl rand -hex 32`. No reutilices el
      token de otro sandbox.
    - `DOCKER_GID`: la salida de `stat -c %g /var/run/docker.sock`.
    - `SANDBOX_MAX_SESSIONS`: el máximo de sesiones activas en el host, entre
      todas las organizaciones. Reserva espacio para el host y sus servicios y
      calcula hasta 2 GiB por sesión. El valor predeterminado es tres.
4. Aleja las sesiones del servicio de metadatos de la nube. En una VM en la
   nube, una sesión podría pedir a `169.254.169.254` las credenciales de la
   propia VM. Si Docker usa iptables, descarta ese tráfico antes de que Docker
   lo reenvíe:

    ```bash
    sudo iptables -I DOCKER-USER -d 169.254.0.0/16 -j DROP
    ```

    La regla se pierde al reiniciar. Hazla persistente con la herramienta de tu
    distribución, por ejemplo `iptables-persistent` en Debian y Ubuntu. En AWS,
    exige además IMDSv2 con un límite de saltos de 1.

    Con nftables, Docker carece de la cadena `DOCKER-USER`. Bloquea el mismo
    destino en una cadena de reenvío del host según la
    [guía de nftables de Docker](https://docs.docker.com/engine/network/firewall-nftables/).
    Deshabilita el endpoint de metadatos si la VM puede prescindir de él. Verifica
    el bloqueo desde un sandbox con red antes de ejecutar agentes.
5. Inícialo:

    ```bash
    docker compose -f docker-compose.sandbox-host.yml up -d
    ```

    El primer inicio construye los entornos, lo que puede tardar varios minutos.

`sandboxd` no publica ningún puerto propio. Solo escucha Caddy, en 80 y 443.
Obtiene el certificado para `SANDBOX_DOMAIN` y rechaza con 403 cualquier
dirección fuera de `SANDBOX_ALLOWED_IPS`.

!!! warning
    El token ejecuta comandos en esta máquina. Guárdalo en el vault del despliegue
    y en el archivo `.env` de la máquina, y en ningún otro sitio.

## Registrar la conexión { #register-the-connection }

1. En la consola, abre **Connections → Sandboxes** y añade una conexión.
2. Elige `docker`, escribe `https://` seguido de `SANDBOX_DOMAIN` y guarda
   `SANDBOXD_TOKEN` como su credencial.
3. El formulario comprueba el host antes de guardar. Informa de un host que no
   responde o de un token rechazado, y ofrece en **Default runtime** los
   entornos que el host permite.

## Elegir dónde se ejecuta cada agente { #choose-where-each-agent-runs }

El sandbox local y la máquina nueva pueden funcionar a la vez:

- **Un agente en la máquina nueva:** en la capability Sandbox del agente, elige la
  conexión nueva en **Sandbox connection** y publica.
- **Todos los agentes sin elección propia:** haz que la conexión nueva sea la
  predeterminada de la organización. Los agentes que nombran una conexión la
  conservan.
- **Conservar ambos:** deja la conexión local como predeterminada y mueve solo los
  agentes que compilan proyectos grandes.

El workspace existente de una conversación se queda en el host donde se abrió.
Inicia una conversación nueva para usar el otro host. Los archivos antiguos siguen
donde estaban.

## Archivos del proyecto en vivo { #live-project-files }

`docker-compose.sandbox-host.yml` activa los archivos del proyecto en vivo. La
máquina llega a la API del despliegue en `API_URL`, como cualquier cliente. Una
conversación de proyecto en esta conexión tiene su proyecto en `$PROJECT_DIR`.

## Actualizar con el despliegue { #upgrade-with-the-deployment }

El cliente de la API y `sandboxd` avanzan juntos. Cuando el despliegue se
actualiza, vuelve a copiar a la máquina los mismos archivos de la nueva versión e
inícialo:

```bash
docker compose -f docker-compose.sandbox-host.yml up -d
```

Un host que se queda con los archivos antiguos mantiene el `sandboxd` y los
entornos antiguos. La comprobación de la conexión informa entonces de endpoints
que faltan, o sus sesiones fallan. Consulta
[El servicio y el backend van juntos](../sandbox.md#the-service-and-the-backend-move-together).

Actualiza esta máquina antes que el despliegue, y revierte el despliegue antes
que esta máquina. Un cliente más nuevo que el servicio puede llamar a endpoints
que el servicio todavía no tiene, así que el servicio va primero. El actualizador
del host no llega a esta máquina; solo actualiza el host del propio despliegue.
Pasar entre `sandboxd` 0.3.0 y 0.4.0 conserva los workspaces y los perfiles de
Browser conservados en ambas direcciones, así que con cualquier orden los
archivos siguen en su sitio.

## Ver también { #see-also }

- [El sandbox](../sandbox.md) explica sesiones, entornos y aislamiento.
- [Configuración](../configuration.md#running-the-service-on-another-host)
  indica qué necesita un host remoto.
- [Escalado](../scaling.md) trata los demás servicios que se pueden mover.
