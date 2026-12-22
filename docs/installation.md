# Installation guide

Replace `igpsport.example.com` and `you@example.com` with your own values.

Cloudflare often renames its menus; the paths below are the ones seen in December 2026.

## 1. Start the server

On the Docker host:

```sh
git clone https://github.com/tlacassi/igpsport-mcp.git
cd igpsport-mcp
sudo sh installer.sh --auto-update
```

The script:

1. creates an encryption key in `/etc/igpsport-mcp/key` (only if none exists);
2. creates `.env` from `.env.example`;
3. builds the image and starts the container on `127.0.0.1:8010`;
4. with `--auto-update`, installs a systemd timer (see [Updating](#updating)).

Check it:

```sh
curl http://127.0.0.1:8010/healthz    # -> ok
```

At this point every other request is refused, because Cloudflare Access is not configured yet.

## 2. Protect the hostname with Cloudflare Access

Do this **before** publishing the hostname, so it is never reachable unprotected.

1. **Zero Trust > Access controls > Applications > Create**, type **Self-hosted**.
2. Public hostname: `igpsport.example.com`.
3. Add a policy with action **Allow** and the rule **Emails** = `you@example.com`, and nothing
   else.
4. In **Additional settings > OAuth**, turn on **Managed OAuth** (beta):
   - add the allowed redirect URI `https://claude.ai/api/mcp/auth_callback`;
   - allow localhost and loopback clients if you also use a desktop or command-line client;
   - leave device authorization off;
   - suggested lifetimes: access token 15 minutes, authorization session 1 month.
5. Save, then copy the **AUD tag** of the application (Additional settings > AUD tag).

Also note your team domain, `<team-name>.cloudflareaccess.com` (shown in the Zero Trust
settings).

## 3. Publish the hostname through a tunnel

`cloudflared` must run on the same host, using the host network, so that `localhost:8010`
reaches the container.

In **Networking > Tunnels**, open your tunnel, then **Routes > Add route > Published
application**:

- hostname: `igpsport.example.com`
- service URL: `http://localhost:8010`

## 4. Configure the server

Edit `.env`:

```sh
IGP_PUBLIC_URL=https://igpsport.example.com
CF_ACCESS_TEAM_DOMAIN=<team-name>.cloudflareaccess.com
CF_ACCESS_AUD=<AUD tag>
IGP_ALLOWED_EMAILS=you@example.com
IGP_READ_ONLY=1
```

Apply it:

```sh
docker compose up -d
```

`IGP_READ_ONLY=1` means read-only. Start that way, and set it to `0` (then run
`docker compose up -d` again) when you want Claude to be able to change your account.

Check from anywhere that an anonymous request is refused:

```sh
curl -i -X POST https://igpsport.example.com/mcp    # -> 401
```

## 5. Sign in to iGPSPORT

Open `https://igpsport.example.com/login` in a browser, or run on the host:

```sh
docker exec -it igpsport-mcp python -m igpsport_mcp login
```

Your credentials are encrypted and stored on your server. **Never type them into a chat with
an assistant.**

Then run the read-only check:

```sh
docker exec igpsport-mcp python -m igpsport_mcp check
```

## 6. Add the connector to Claude

1. On claude.ai: **Settings > Connectors > Add custom connector**.
2. URL: `https://igpsport.example.com/mcp`
3. Click **Connect** and sign in through Cloudflare Access.

Open a new conversation and ask, for example, "list my iGPSPORT workouts". The connector is
then available on web, mobile and desktop.

Keep manual approval enabled for the `confirm` tool.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `IGP_PUBLIC_URL` | | public address, without a trailing slash |
| `CF_ACCESS_TEAM_DOMAIN` | | Zero Trust team domain |
| `CF_ACCESS_AUD` | | AUD tag of the Access application |
| `IGP_ALLOWED_EMAILS` | | allowed e-mail addresses, comma-separated |
| `IGP_READ_ONLY` | `0` | `1` blocks every write |
| `IGP_PORT_HOST` | `8010` | local port on the host |
| `IGP_KEY_HOST` | `/etc/igpsport-mcp/key` | key file on the host |
| `IGP_VOLUME` | `igpsport-mcp_data` | name of the data volume |

## Updating

With `--auto-update`, a systemd timer runs `update.sh` every 15 minutes. It deploys a new commit
of the checked-out branch only if the CI passed on GitHub, and goes back to the previous version
if the new container does not become healthy. Your `.env`, key and data volume are not touched.

**Whoever can push to the repository you cloned can then run code next to your credentials.**
Clone your own fork if you want to review changes before they are deployed.

```sh
journalctl -u igpsport-mcp-update                 # what happened
sudo systemctl start igpsport-mcp-update          # check now
sudo systemctl disable --now igpsport-mcp-update.timer
```

To update by hand:

```sh
git pull
docker compose up -d --build
```

## Uninstalling

```sh
docker compose down -v               # also deletes stored credentials and backups
sudo rm -r /etc/igpsport-mcp
```

If automatic updates were enabled:

```sh
sudo systemctl disable --now igpsport-mcp-update.timer
sudo rm /etc/systemd/system/igpsport-mcp-update.*
```

Then remove the tunnel route, the Access application and the Claude connector.

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| `503` on every page | one of the four Access values is missing in `.env` |
| `403` after signing in | wrong AUD tag or team domain, or e-mail not in `IGP_ALLOWED_EMAILS` |
| `502` from Cloudflare | container stopped, or `cloudflared` cannot reach `localhost:8010` |
| Claude cannot connect | Managed OAuth off, or redirect URI missing |
| "read-only" error | `IGP_READ_ONLY=1` |
| A tool reports an unexpected response | iGPSPORT may have changed its API; run `check` |

Logs: `docker logs igpsport-mcp`.
