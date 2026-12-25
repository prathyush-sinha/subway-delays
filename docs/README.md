# Notes

Each step of the project ended with a check. We set the limit of each check before we saw its result. Some notes name a step by its number.

| Step | Work | Check | Result | Note |
| --- | --- | --- | --- | --- |
| 1 | Set up the database and the tests | The database starts and a test passes | Passed | [Run the project](run-the-project.md) |
| 2 | Record the live MTA feeds | 7 days with no gap of more than 30 minutes | Running | [Run the project](run-the-project.md#live-recorder) |
| 3 | Load the alert history into SQL | The counts match the first data check | Passed | [Alert history](alert-history.md) |
| 4 | Read 100 events by hand | At least 95 end times are the same as the rule | Passed: 96 | [Alert history](alert-history.md#limits) |
| 5 | Calculate the extra wait with Spark | Long delays add more than 1 minute | Passed: 10 minutes | [Extra wait](extra-wait.md) |
| 6 | Predict a long delay | The model is better than the simple rule on 2026 events | Passed: AUC 0.844 against 0.804 | [First models](first-models.md) |
| 6 | Predict the extra wait | The model is better than the usual wait for the cause | **Not passed** | [Extra wait model](first-models.md#the-extra-wait-model) |
| 7 | Similar events, summaries and route advice | At least 80% of 50 examples are good | **Not passed** | [Similar events](similar-events.md), [Route advice](route-advice.md) |
| 8 | Build the service and the web app | A new alert gets a prediction in less than 1 minute | Passed: 8 seconds, with only one live event so far | [Web app](web-app.md) |
| 9 | Score the live predictions for four weeks | The live scores are near the 2026 test scores | Running until January 22, 2027 | [Live test](live-score.md) |
