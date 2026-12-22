# igpsport-mcp

A self-hosted [MCP](https://modelcontextprotocol.io) server that lets Claude (web, mobile,
desktop) or any other MCP client work with your own iGPSPORT account: rides, training load,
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

> [!NOTE]
> Tool names, tool descriptions, error messages and the sign-in page are in **French**.
> Claude understands them and answers in your language.

## Features

| Area | Tools |
|---|---|
| Connection | `etat_connexion` |
| Profile | `lire_profil`, `lire_compte`, `preparer_changement_puissance` (FTP, power zones, heart rate), `preparer_changement_poids` (weight) |
| Rides | `lister_sorties`, `detail_sortie`, `tours_sortie`, `analyser_sortie` (FIT analysis), `telecharger_sortie` (FIT, GPX, TCX), `preparer_renommage_sortie` |
| Training | `statistiques`, `tendance_charge` (TSS, CTL, ATL, TSB), `objectifs_entrainement`, `preparer_objectifs` |
| Workouts | `lister_seances`, `lire_seance`, `creer_seance`, `exporter_seance` (JSON, ZWO), `preparer_modification_seance`, `preparer_suppression_seance` |
| Routes | `lister_parcours`, `detail_parcours`, `importer_parcours` (GPX), `preparer_suppression_parcours` |
| Segments | `lister_segments`, `detail_segment` (barely tested) |
| Safety | `confirmer`, `lister_sauvegardes`, `lire_sauvegarde` |

Every change or deletion goes through two steps: a `preparer_*` tool shows what would change,
then `confirmer` applies it after taking a backup.

Not available: scheduling a workout on a calendar and deleting a ride (no endpoint found).
Which endpoints have been verified is listed in [docs/endpoints.md](docs/endpoints.md).

## How it works

```
Claude ──HTTPS──► Cloudflare Access (Managed OAuth) ──Tunnel──► cloudflared
                                                                    │ 127.0.0.1:8010
                                                                    ▼
                                              igpsport-mcp container ──HTTPS──► iGPSPORT
                                              /mcp  /connexion  /fichiers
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
sudo sh installer.sh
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
