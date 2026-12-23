---
title: "Run sandboxes on their own machine"
description: "Move agents' code execution to a separate sandboxd host behind TLS and an IP allowlist, and register it as a docker connection beside the local one."
---

# Run sandboxes on their own machine

Agents' commands run in containers that `sandboxd` starts. By default it runs on
the same host as the API, and each session may use up to 2 GB of memory while it
builds. A host that also runs the database, the API and other applications can
only hold a few sessions at once.

You can move that work to a machine of its own. The API and database stay where
they are, and the new machine only runs code. You can keep the local sandbox as
well: each agent chooses its connection.

## What you need

- A Linux machine with Docker and Docker Compose. For several projects building
  at once, 4 cores and 8 GB of memory is a reasonable start.
- A DNS name pointing at it, for example `sandbox.example.com`.
- Ports 80 and 443 open to the internet, so the certificate can be issued.
- The deployment's public API URL, reachable from that machine.
- The public addresses the deployment's API and workers connect from. Only
  those may reach the sandbox.

## Set up the machine

1. Copy `docker-compose.sandbox-host.yml`, `sandbox-host.env.example`, and the
   `docker/browser-egress/` and `docker/sandbox-host/` directories from the
   release the deployment runs to the machine.
2. Create the workspace directory:

    ```bash
    sudo mkdir -p /var/lib/agenticos/sandbox-workspaces
    ```

3. Copy `sandbox-host.env.example` to `.env` and fill it in:
    - `SANDBOX_DOMAIN`: the machine's DNS name.
    - `API_URL`: the deployment's public API URL, without a trailing slash.
    - `SANDBOX_ALLOWED_IPS`: the addresses from the list above, separated by
      spaces. IPs and CIDR ranges both work.
    - `SANDBOXD_TOKEN`: a new value from `openssl rand -hex 32`. Do not reuse
      the token of another sandbox.
    - `DOCKER_GID`: the output of `stat -c %g /var/run/docker.sock`.
    - `SANDBOX_MAX_SESSIONS`: the maximum running sessions across the host,
      shared by all organizations. Allow up to 2 GiB each after leaving room
      for the host and its services. The default is three.
4. Keep sessions away from the cloud's metadata service. On a cloud VM, a
   session can otherwise ask `169.254.169.254` for the VM's own credentials.
   For Docker using iptables, drop that traffic before Docker forwards it:

    ```bash
    sudo iptables -I DOCKER-USER -d 169.254.0.0/16 -j DROP
    ```

    The rule is lost on reboot. Persist it with your distribution's tool, for
    example `iptables-persistent` on Debian and Ubuntu. On AWS, also require
    IMDSv2 with a hop limit of 1.

    Docker using nftables has no `DOCKER-USER` chain. Follow
    [Docker’s nftables firewall guide](https://docs.docker.com/engine/network/firewall-nftables/)
    to block the same destination in a host forwarding chain. Disable the
    metadata endpoint if the VM does not need it. Verify the block from a
    network-enabled sandbox before running agents.
5. Start it:

    ```bash
    docker compose -f docker-compose.sandbox-host.yml up -d
    ```

    The first start builds the runtimes, which can take several minutes.

`sandboxd` publishes no port of its own. Only Caddy listens, on 80 and 443. It
obtains the certificate for `SANDBOX_DOMAIN` and refuses every address outside
`SANDBOX_ALLOWED_IPS` with 403.

!!! warning
    The token runs commands on this machine. Keep it in the deployment's vault
    and in the machine's `.env` file, and nowhere else.

## Register the connection

1. In the console, open **Connections → Sandboxes** and add a connection.
2. Choose `docker`, enter `https://` followed by `SANDBOX_DOMAIN`, and store
   `SANDBOXD_TOKEN` as its credential.
3. The form checks the host before it saves. It reports a host that does not
   answer or a refused token, and offers the runtimes the host allows under
   **Default runtime**.

## Choose where each agent runs

The local sandbox and the new machine can run side by side:

- **One agent on the new machine:** in the agent's Sandbox capability, select the
  new connection under **Sandbox connection**, then publish.
- **Every agent without a choice:** make the new connection the organization's
  default. Agents that name a connection keep it.
- **Keep both:** leave the local connection as the default and move only the
  agents that build large projects.

A conversation's existing workspace stays on the host where it was opened. Start a
new conversation to use the other host. The old files remain where they were.

## Live project files

`docker-compose.sandbox-host.yml` enables live project files. The machine reaches
the deployment's API at `API_URL`, the same way any client does. A project chat on
this connection has its project at `$PROJECT_DIR`.

## Upgrade with the deployment

The client in the API and `sandboxd` move together. When the deployment
upgrades, copy the same files from the new release to the machine again and
start it:

```bash
docker compose -f docker-compose.sandbox-host.yml up -d
```

A host left on the old files keeps the old `sandboxd` and runtimes. The
connection check then reports missing endpoints, or its sessions fail. See
[The service and the backend move together](../sandbox.md#the-service-and-the-backend-move-together).

Upgrade this machine before the deployment, and roll the deployment back before
this machine. A client newer than the service can call routes the service does
not have yet, so the service moves first. The host updater does not reach this
machine; it updates only the deployment's own host. Moving between `sandboxd`
0.3.0 and 0.4.0 keeps retained workspaces and Browser profiles in both
directions, so either order leaves the files in place.

## See also

- [The sandbox](../sandbox.md) explains sessions, runtimes and isolation.
- [Configuration](../configuration.md#running-the-service-on-another-host) lists
  what a remote host needs.
- [Scaling](../scaling.md) covers the other services that can move.
