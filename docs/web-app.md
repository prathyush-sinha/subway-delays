# The live service and the web app

This note is for step 8. The question: does a new live alert get a prediction in less than one minute?

| File | What it does |
| --- | --- |
| `train_model.py` | Trains the model on all events, saves it and records the run in MLflow |
| `saved_model.py` | Saves and loads the model |
| `alert_state.sql` | The text rules for "active", "fixed" and "sudden problem" |
| `live_events.sql` | Makes one row for each live event from the alerts of the recorder |
| `live_tables.sql` | The table `live_predictions` |
| `live.py` | Predicts the new events |
| `service.py` | The prediction service (FastAPI) |
| `web_app.py` | The web app and the dashboard (Streamlit) |
| `app/` | The containers for the service and the web app |

## The path of one new alert

1. The recorder reads the MTA alerts once each minute and saves them in PostgreSQL. Step 8 does not change the recorder.
2. The service looks for new alerts every 10 seconds.
3. `live_events.sql` puts the alerts of one event together.
4. The model gives the chance of more than 30 minutes. The simple rule gives its chance too.
5. The service saves both in `live_predictions`. It never changes a saved prediction, so step 9 can score it fairly.
6. The web app asks the service for the current events every 20 seconds.

The web app never reads the database. It uses only the service. This is a common pattern: another app can use the same service later.

## Same inputs for past and live events

A model fails without an error if the live inputs are different from the training inputs. This problem has the name **training-serving skew**. We found these differences between the live feed and the history:

| | Live feed | History |
| --- | --- | --- |
| Lines in the text | `[N][Q] trains` | `N Q trains` |
| Alert type | `Part Suspended` | `part-suspended` |
| One event with several line groups | One alert for each group | One alert with all lines |
| Line breaks | Kept | Often lost, for example `Sq.Uptown` |

`live_events.sql` corrects the first three. For the last one, we put the spaces back in 1,697 events of 2026 and scored them again. The AUC changed by less than 0.001, so we do nothing.

Past and live events also use the same code: `add_inputs` for the columns, and `alert_state.sql` for the text rules. A test compares the two paths.

## The model that runs live

The test model of step 6 learned from the events before 2026. The live model uses the same settings, but it learns from all 79,029 events up to November 29, 2026. More recent events help it to know the present. The live events of step 9 are its test.

**MLflow** records each training run: the settings, the scores and the model file. Look at the runs with this command, then open <http://localhost:5000>:

```powershell
uv run mlflow ui --backend-store-uri sqlite:///models/mlflow.db
```

If you train again, restart the service so that it loads the new model:

```powershell
docker compose --env-file .env -f app/compose.yaml restart service
```

## The service

| Address | What it gives |
| --- | --- |
| `GET /live` | The current problems with their chances |
| `GET /live/{event_id}/similar` | Similar past events |
| `POST /predict` | The chance for an alert that a person typed |
| `GET /health` | Age of the live data, and the time that the predictions need |
| `GET /model` | Facts and test scores of the model |

FastAPI makes a page where you can try each address: <http://localhost:8000/docs>.

## Which events get a prediction?

Only sudden problems that are active in the first alert that we see. Planned work gets none. An event that is already fixed in its first alert gets none. The model learned from the same kind of events.

Two columns of `live_predictions` help step 9:

- `saw_first_alert` is false if the MTA changed the alert before the recorder saw it.
- `is_live` is false if the event came while the service was off. The service predicts these events later. The time check does not use them.

## Choices

- **No Kafka.** The project plan named it. The recorder already saves each alert in PostgreSQL, and there are only a few new alerts each hour. A message system would use more memory on the PC and add nothing.
- **Containers of their own.** The service and the web app have their own compose file, so their commands cannot stop the recorder.
- **Only this PC can open the app.** The ports use the address 127.0.0.1.

## Limits

- The time check starts when our recorder saves the alert. The MTA feed can be some minutes behind, and the recorder reads it once each minute.
- An event ends when the MTA says "fixed". If the MTA removes the alert without that text, the app shows "Alert removed".
- If the recorder stops, the app says that its data is old.
