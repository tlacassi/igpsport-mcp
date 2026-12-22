# Adresses utilisées et état de vérification

Aucune n'est documentée par iGPSPORT. Base : `https://prod.en.igpsport.com/service`.

- **Écrit** : envoyé à un vrai compte puis vérifié par relecture, le 22/12/2026.
- **Lu** : a répondu à une lecture sur un vrai compte (région internationale, 22/12/2026).
- **Code web** : format relevé dans le code public de app.igpsport.com.
- **Tiers** : repris d'un autre projet, pas vérifié ici.

Origine : **I** = [intervalssync](https://github.com/jorge-huxley/intervalssync), **D** =
[dengxuhui/igpsport-mcp](https://github.com/dengxuhui/igpsport-mcp), **W** = code web iGPSPORT.

| Méthode et chemin | Usage | Origine | État |
|---|---|---|---|
| POST `/auth/account/login` | connexion | I, D, W | Lu |
| GET `/web-gateway/web-analyze/activity/queryMyActivity` | liste des sorties | I, D, W | Lu |
| GET `.../activity/queryActivityDetail/{id}` | détail, TSS, adresse FIT | I, D, W | Lu |
| GET `.../activity/queryActivityLap/{id}` | tours | D | Lu |
| GET `.../activity/getDownloadUrl/{id}` | fichier FIT | I, D, W | Lu (l'adresse ; le fichier par le serveur : à confirmer) |
| GET `.../activity/exportGpx/{id}`, `exportTcx/{id}` | export | W | Lu |
| PUT `.../activity/update` | titre d'une sortie | W | Écrit |
| GET `/mobile/api/User/UserInfo` | poids, compte | I, W | Lu |
| POST `/mobile/api/User/UpdatePersonalUserInfo` | poids | I, W | Écrit |
| GET `/mobile/api/v2/User/UserIntervalInfo` | FTP, zones | I, D, W | Lu |
| POST `/mobile/api/User/UpdatePersonalIntervalInfo` | FTP, zones | I, W | Écrit (FTP, FC max ; bornes de zones et FC seuil non essayées) |
| GET `/sportg/sporth/memberRecordPlus/getMemberDataStatisticsV4` | statistiques | W | Lu |
| GET `/mobile/api/TrainingGoal/GetTrainingGoals` | objectifs | W | Lu |
| GET `/sportg/sporth/activity/getTrainingGoalStatistics` | avancement | W | Lu |
| POST `/mobile/api/TrainingGoal/SetTrainingGoals` | objectifs | W | Écrit |
| GET `/mobile/api/WorkOut/CustomWorkout` | liste des séances | I, D | Lu |
| GET `/mobile/api/WorkOut/GetWorkOutDetail` | séance | D | Lu |
| POST `/mobile/api/WorkOut/EditCustomWorkOut` | créer, modifier | I, D | Écrit |
| POST `/mobile/api/WorkOut/CustomWorkOutDel` | supprimer | D | Écrit |
| GET `/web-gateway/roadbook4j/web-road-book/myRoadBook` | parcours du compte | W | Lu |
| GET `/web-gateway/roadbook4j/web-road-book/detailsRoutes/{id}` | parcours | W | Lu |
| GET `/sportg/third-party-server/oss/getSignedUrl` | dépôt d'un GPX | W | Écrit |
| POST `.../web-road-book/uploadOssGenerateRoutes` | créer un parcours | W | Écrit |
| DELETE `.../web-road-book/deleteRoadBook/{id}` | supprimer un parcours | W | Écrit |
| GET `/web-gateway/segments4j/segments/queryMyCollect`, `queryMyCreate` | segments | D | Lu (listes vides) |
| GET `.../segments/detail/{id}` | un segment | D | Tiers |

`/web/api/Routes/RouteListForWeb` n'est pas utilisée : elle donne le catalogue public.

À chaque envoi du profil, iGPSPORT recrée les lignes de zones : leurs identifiants internes changent.

## Non trouvé, donc absent

- Planification d'une séance au calendrier.
- TSS/CTL/ATL sous forme de courbes : le serveur les calcule à partir du TSS de chaque sortie.
- Export de séance : conversion faite par le serveur (JSON, ZWO).
- Suppression d'une sortie.

Le refresh token renvoyé à la connexion n'est pas utilisé : la seule méthode connue pour
l'échanger demande un secret extrait de l'application mobile.
