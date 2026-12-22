# igpsport-mcp

A self-hosted [MCP](https://modelcontextprotocol.io) server that lets Claude (web, mobile,
desktop) or any other MCP client work with your own iGPSPORT account: activities, training load,
workouts, routes and profile.

> [!WARNING]
> **Unofficial, reverse-engineered project. Not affiliated with or endorsed by iGPSPORT.**
>
> - The API it uses is undocumented: endpoints **can change or disappear at any time**.
> - **Use at your own risk.** You could lose data or have your account suspended.
> - Read [iGPSPORT's terms](https://app.igpsport.com/login/user/terms). In short, as of
>   December 2026: they mention neither reverse engineering nor third-party clients, but they
>   forbid using or copying any program or content of the service without authorization, and
>   disclosing your password to others. The publisher may change the terms and suspend
>   accounts. Chinese law applies and the Chinese version prevails. This summary is not legal
>   advice.

## Features

| Area | Tools |
|---|---|
| Connection | `connection_status` |
| Profile | `get_profile`, `get_account`, `prepare_power_change` (FTP, power zones, heart rate), `prepare_weight_change` |
| Activities | `list_activities`, `get_activity`, `get_activity_laps`, `analyze_activity` (FIT analysis), `download_activity` (FIT, GPX, TCX), `prepare_activity_rename` |
| Training | `get_statistics`, `get_training_load` (TSS, CTL, ATL, TSB), `get_training_goals`, `prepare_goals_change` |
| Workouts | `list_workouts`, `get_workout`, `create_workout`, `export_workout` (JSON, ZWO), `prepare_workout_update`, `prepare_workout_delete` |
| Routes | `list_routes`, `get_route`, `import_route` (GPX), `prepare_route_delete` |
| Segments | `list_segments`, `get_segment` (barely tested) |
| Safety | `confirm`, `list_backups`, `read_backup` |

Every change or deletion goes through two steps: a `prepare_*` tool shows what would change,
then `confirm` applies it after taking a backup.

Not available: scheduling a workout on a calendar and deleting an activity (no endpoint found).
Which endpoints have been verified is listed in [docs/endpoints.md](docs/endpoints.md).

## How it works

```
Claude ──HTTPS──► Cloudflare Access (Managed OAuth) ──Tunnel──► cloudflared
                                                                    │ 127.0.0.1:8010
                                                                    ▼
                                              igpsport-mcp container ──HTTPS──► iGPSPORT
                                              /mcp  /login  /files       
                                              /data volume  +  key kept outside it
```

No port is opened on your network. The server rejects any request that does not carry a valid
Cloudflare Access token for an allowed e-mail address.

## Installation

You need:

- a Linux host with Docker and Docker Compose;
- a domain managed by Cloudflare, with Zero Trust enabled (the free plan is enough);
- an iGPSPORT account on the international region.

Quick version:

```sh
git clone https://github.com/tlacassi/igpsport-mcp.git
cd igpsport-mcp
sudo sh installer.sh --auto-update   # leave out the option to update by hand
```

Then follow the **[installation guide](docs/installation.md)** to set up Cloudflare, sign in
to iGPSPORT and add the connector to Claude.

## Documentation

- [Installation guide](docs/installation.md): step by step, updates, troubleshooting.
- [Security](docs/security.md): what is protected, and what is not.
- [Endpoints](docs/endpoints.md): every API call and its verification status.

## Development

```sh
python -m venv .venv && . .venv/bin/activate      # Python 3.12
pip install --require-hashes -r requirements.lock -r requirements-dev.lock
python -m pytest                                  # fake server, made-up data, no account needed
```

Never commit a real FIT file, a backup, a `.env` file or any health data.

## Credits and license

- [jorge-huxley/intervalssync](https://github.com/jorge-huxley/intervalssync) (MIT, Jorge
  Silva): sign-in, workouts, rides, profile.
- [dengxuhui/igpsport-mcp](https://github.com/dengxuhui/igpsport-mcp) (MIT): laps and segments.
- [andersonid/igpsport-workouts-mcp](https://github.com/andersonid/igpsport-workouts-mcp):
  consulted only; it has no license, so no code was reused.
- [fitdecode](https://github.com/polyvertex/fitdecode) for FIT files.

Released under the [MIT License](LICENSE). Notices of the reused projects: [NOTICE](NOTICE).
