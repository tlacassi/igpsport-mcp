# Security

## Access

- Cloudflare Access sits in front of the server, limited to the e-mail addresses you list.
- The server also checks the Access token itself (signature, issuer, audience, e-mail). It
  does not trust the tunnel alone. Without an Access configuration, everything is refused
  except `/healthz`.
- The container listens on the host's loopback interface only.

## Credentials

- iGPSPORT credentials and token are encrypted (Fernet) in the data volume. The key is a
  separate file, mounted read-only.
- This protects a copy of the volume. It does **not** protect against an administrator of the
  host: whoever controls Docker can read both.
- The sign-in page has CSRF protection and allows 5 attempts per 15 minutes.
- The token is reused while valid (7 days). When it is rejected, the server signs in again
  once, stops after a refusal, and never signs in more than 4 times per hour.
- The refresh token returned by iGPSPORT is not used.

## Writes

- Changes and deletions are prepared first, then confirmed with a single-use code valid for 10
  minutes. The server backs up the current state and refuses if it changed in between.
- Confirmation relies on the assistant asking for your agreement. Keep manual approval enabled
  for `confirmer` in your client.
- `creer_seance` (new workout) and `importer_parcours` (new route) act in a single step.
- `IGP_LECTURE_SEULE=1` blocks every write.

## Data

- Backups and the training-load cache contain personal data; they stay in the data volume.
- Download links (files with GPS positions) expire after 1 hour and stay behind Access.
- The container runs as a non-root user with a read-only filesystem and no capabilities.

## Daily check

Once a day the server performs a few **read-only** requests to see whether the endpoints still
answer. The result appears on `/connexion`, in the `etat_connexion` tool, or with:

```sh
docker exec igpsport-mcp python -m igpsport_mcp controle
```
