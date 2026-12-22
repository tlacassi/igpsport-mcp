# Endpoints and verification status

iGPSPORT documents none of these. Base URL: `https://prod.en.igpsport.com/service`.

Status (checked on a real account, international region, December 2026):

- **Written**: a write was sent and then verified by reading it back.
- **Read**: a read request answered.
- **Web code**: request format taken from the public code of app.igpsport.com, not tried.
- **Third party**: taken from another project, not verified here.

Source: **I** = [intervalssync](https://github.com/jorge-huxley/intervalssync), **D** =
[dengxuhui/igpsport-mcp](https://github.com/dengxuhui/igpsport-mcp), **W** = iGPSPORT web code.

| Method and path | Purpose | Source | Status |
|---|---|---|---|
| POST `/auth/account/login` | sign in | I, D, W | Read |
| GET `/web-gateway/web-analyze/activity/queryMyActivity` | activity list | I, D, W | Read |
| GET `.../activity/queryActivityDetail/{id}` | activity detail, TSS, FIT address | I, D, W | Read |
| GET `.../activity/queryActivityLap/{id}` | laps | D | Read |
| GET `.../activity/getDownloadUrl/{id}` | FIT file | I, D, W | Read (address only) |
| GET `.../activity/exportGpx/{id}`, `exportTcx/{id}` | export | W | Read |
| PUT `.../activity/update` | activity title | W | Written |
| GET `/mobile/api/User/UserInfo` | weight, account | I, W | Read |
| POST `/mobile/api/User/UpdatePersonalUserInfo` | weight | I, W | Written |
| GET `/mobile/api/v2/User/UserIntervalInfo` | FTP, zones | I, D, W | Read |
| POST `/mobile/api/User/UpdatePersonalIntervalInfo` | FTP, zones, heart rate | I, W | Written (FTP and max HR; zone bounds and threshold HR not tried) |
| GET `/sportg/sporth/memberRecordPlus/getMemberDataStatisticsV4` | statistics | W | Read |
| GET `/mobile/api/TrainingGoal/GetTrainingGoals` | goals | W | Read |
| GET `/sportg/sporth/activity/getTrainingGoalStatistics` | goal progress | W | Read |
| POST `/mobile/api/TrainingGoal/SetTrainingGoals` | goals | W | Written |
| GET `/mobile/api/WorkOut/CustomWorkout` | workout list | I, D | Read |
| GET `/mobile/api/WorkOut/GetWorkOutDetail` | workout | D | Read |
| POST `/mobile/api/WorkOut/EditCustomWorkOut` | create, edit | I, D | Written |
| POST `/mobile/api/WorkOut/CustomWorkOutDel` | delete | D | Written |
| GET `/web-gateway/roadbook4j/web-road-book/myRoadBook` | your routes | W | Read |
| GET `.../web-road-book/detailsRoutes/{id}` | one route | W | Read |
| GET `/sportg/third-party-server/oss/getSignedUrl` | GPX upload address | W | Written |
| POST `.../web-road-book/uploadOssGenerateRoutes` | create a route | W | Written |
| DELETE `.../web-road-book/deleteRoadBook/{id}` | delete a route | W | Written |
| GET `/web-gateway/segments4j/segments/queryMyCollect`, `queryMyCreate` | segments | D | Read (empty lists) |
| GET `.../segments/detail/{id}` | one segment | D | Third party |

## Notes

- `/web/api/Routes/RouteListForWeb` is not used: it returns the public route catalogue, not
  your routes.
- Each profile update makes iGPSPORT recreate the zone rows, so their internal ids change.
- The refresh token returned at sign-in is not used: the only known way to exchange it needs a
  secret extracted from the mobile app.

## Not found, therefore missing

- Scheduling a workout on a calendar.
- CTL and ATL curves: the server computes them from the TSS of each activity.
- Workout export: the server converts it itself (JSON, ZWO).
- Deleting an activity.
