# igpsport-mcp

Serveur [MCP](https://modelcontextprotocol.io) auto-hébergé pour interroger son compte iGPSPORT
depuis Claude (web, mobile, bureau) ou tout autre client MCP.

> [!WARNING]
> **Projet non officiel, issu de rétro-ingénierie. Non affilié à iGPSPORT ni approuvé par lui.**
> - Les adresses utilisées ne sont pas documentées : elles peuvent **changer ou disparaître à tout moment**.
> - **Usage à vos risques.** Vous pouvez perdre des données ou voir votre compte suspendu.
> - Lisez les [conditions d'iGPSPORT](https://app.igpsport.com/login/user/terms). En résumé, au
>   22/12/2026 : elles ne nomment ni la rétro-ingénierie ni les clients tiers, mais interdisent
>   d'utiliser ou de copier un programme ou un contenu du service sans autorisation, et de
>   communiquer son mot de passe à autrui. L'éditeur peut modifier ses conditions et suspendre un
>   compte. Droit chinois ; la version chinoise prévaut. Ce résumé n'est pas un avis juridique.

## Ce que ça fait

| Domaine | Outils |
|---|---|
| Profil | FTP, zones, FC, poids, VO2max ; changement de FTP, zones, FC, poids |
| Sorties | liste, détail, tours, analyse du FIT, téléchargement FIT/GPX/TCX, renommage |
| Entraînement | statistiques, objectifs, TSS / CTL / ATL / TSB |
| Séances | liste, lecture, création, modification, suppression, export JSON/ZWO |
| Parcours | liste, résumé, import d'un GPX, suppression |
| Segments | favoris et créés (peu vérifié) |

Ce qui est vérifié ou non, adresse par adresse : [docs/endpoints.md](docs/endpoints.md).
Les écritures ont été essayées sur un vrai compte le 22/12/2026, sauf les bornes de zones et la
FC seuil.

Pas de planification au calendrier : aucune adresse n'a été trouvée.

## Architecture

```
Claude ──HTTPS──► Cloudflare Access (Managed OAuth) ──Tunnel──► cloudflared
                                                                    │ 127.0.0.1:8010
                                                                    ▼
                                             conteneur igpsport-mcp  ──HTTPS──► iGPSPORT
                                             /mcp  /connexion  /fichiers
                                             volume /data  +  clé hors volume
```

## Installation

Il faut : un hôte Linux avec Docker Compose, un domaine sur Cloudflare et Zero Trust activé.

```sh
git clone <ce dépôt> && cd igpsport-mcp
sudo ./installer.sh          # crée la clé, .env, construit et démarre
```

### Cloudflare

1. **Tunnel** : ajouter un nom d'hôte public (ex. `igpsport.mondomaine.fr`) vers
   `http://localhost:8010`. `cloudflared` doit tourner sur le même hôte (réseau hôte).
2. **Access** : créer une application *Self-hosted* sur ce nom d'hôte, avec une politique
   *Allow* limitée à votre seule adresse e-mail.
3. Dans les réglages avancés de l'application, activer **Managed OAuth**, l'enregistrement
   dynamique des clients, et autoriser l'adresse de retour
   `https://claude.ai/api/mcp/auth_callback`.
4. Reporter dans `.env` : `IGP_PUBLIC_URL`, `CF_ACCESS_TEAM_DOMAIN`, `CF_ACCESS_AUD`,
   `IGP_ALLOWED_EMAILS`, puis `docker compose up -d`.

Tant que ces quatre valeurs manquent, le serveur refuse toute requête (sauf `/healthz`).

### Identifiants iGPSPORT

Ouvrir `https://votre-domaine/connexion`, ou sur l'hôte :

```sh
docker exec -it igpsport-mcp python -m igpsport_mcp connexion
```

Ne les donnez jamais à l'assistant dans la conversation.

### Claude

Réglages → Connecteurs → *Ajouter un connecteur personnalisé* :
`https://votre-domaine/mcp`. La connexion passe par Cloudflare Access.

## Sécurité

- Identifiants et jeton chiffrés (Fernet) dans le volume ; clé dans un fichier séparé, monté en
  lecture seule. Cela protège une copie du volume, **pas** contre un administrateur de l'hôte :
  qui contrôle Docker peut lire les deux.
- Le jeton Cloudflare Access est vérifié par le serveur (signature, émetteur, audience, e-mail).
- `/connexion` : protection CSRF, 5 essais par quart d'heure, rien n'est réaffiché.
- Reconnexion : jeton réutilisé 7 jours ; un seul essai ; arrêt après un refus ; au plus 4 par heure.
- Modification et suppression : préparation, code à usage unique (10 min), sauvegarde,
  vérification que rien n'a changé, relecture. La confirmation repose sur l'assistant qui vous
  demande votre accord : gardez dans Claude l'approbation manuelle de l'outil `confirmer`.
- Créations (`creer_seance`, `importer_parcours`) : en une étape.
- `IGP_LECTURE_SEULE=1` interdit toute écriture.
- Les sauvegardes et le cache de charge contiennent des données personnelles : ils restent dans
  le volume.
- Les liens de fichiers (positions GPS) expirent après 1 heure et restent derrière Access.
- Conteneur non root, système de fichiers en lecture seule, aucune capacité, port local seulement.

## Contrôle quotidien

Une fois par jour, le serveur fait quelques **lectures** pour voir si les adresses répondent
toujours. Résultat sur `/connexion`, dans l'outil `etat_connexion`, ou :

```sh
docker exec igpsport-mcp python -m igpsport_mcp controle
```

## Développement

```sh
python -m venv .venv && . .venv/bin/activate
pip install --require-hashes -r requirements.lock -r requirements-dev.lock
python -m pytest          # faux serveur, données inventées, aucun compte nécessaire
```

N'ajoutez jamais au dépôt de fichier FIT réel, de sauvegarde, de `.env` ni de donnée de santé.

## Crédits et licence

- [jorge-huxley/intervalssync](https://github.com/jorge-huxley/intervalssync) (MIT, Jorge Silva) :
  connexion, séances, sorties, profil.
- [dengxuhui/igpsport-mcp](https://github.com/dengxuhui/igpsport-mcp) (MIT) : tours, segments.
- [andersonid/igpsport-workouts-mcp](https://github.com/andersonid/igpsport-workouts-mcp) :
  consulté ; sans licence, aucun code repris.
- [fitdecode](https://github.com/polyvertex/fitdecode) pour les fichiers FIT.

Licence [MIT](LICENSE). Mentions des projets repris : [NOTICE](NOTICE).
