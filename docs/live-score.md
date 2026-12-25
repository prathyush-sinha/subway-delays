# The live test

This note is for step 9. The question: is the model as good on new live problems as on the 2026 test events?

| File | What it does |
| --- | --- |
| `live_score.py` | Matches each live prediction with the real result, and scores them |
| `tests/test_live_score.py` | Tests the counts, the gaps, the hidden scores and the limit |

## The test

- **Period:** problems that start from December 25, 2026, 4:00 AM to January 22, 2027, 4:00 AM, New York time.
- **Predictions:** the service saves each prediction one time and never changes it. The live model learned from events up to November 29, 2026, so it has seen none of the test events.
- **Result:** the same rule as in the history. A long delay is more than 30 minutes from the first alert to the first "fixed" alert.
- **Hidden scores:** until January 23, 4:00 AM, the script shows only counts and gaps. The extra day gives the last problems time to end.

## The limit

We set the limit on December 25, 2026, before we saw a live score. The live test passes if both are true:

1. The AUC of the model is 0.80 or more.
2. The model is better than the simple rule. The full 95% range of the AUC gain must be above 0.

**Why 0.80 and not 0.844?** The score of 2026 is for 11 months. The score of only four weeks changes more. We used the test model of step 6 on past periods:

| Periods | Number | AUC of the model | Periods that pass this limit |
| --- | --- | --- | --- |
| Four-week periods in 2026 (they overlap) | 44 | 0.801 to 0.878 | 44 |
| The same dates in the four winters before | 4 | 0.821 to 0.849 | 4 |

For the winters, the model learned only from the events before each period.

The simple rule alone also gets about 0.80. So the first part is not sufficient, and we need the second part too.

The range comes from drawing full days again and again. Step 6 draws full weeks, but four weeks are too few for that.

## Run it

This command only reads the database. You can run it at any time.

```powershell
uv run python -m subway_delays.live_score
```

| Line | Meaning |
| --- | --- |
| `usable` | The problem has a prediction and an end. It counts for the score. |
| `not finished` | The problem started less than 24 hours ago and has no end yet |
| `no 'fixed' alert` | The MTA did not report the end, or the length is less than 1 minute or more than 24 hours |
| `first alert missed` | The MTA changed the alert before the recorder saw it |
| `no prediction` | The service was off for too long, or it has not predicted the problem yet |

After the end, the script also saves the events in `checks/live_score.csv`.

## Do not change these things during the test

- Do not train the live model again. The script shows a warning if more than one model made the predictions.
- Do not change the limit, the period or the text rules in `alert_state.sql`.
- Keep the PC on. After a stop, the service predicts the problems of the last 7 days that the recorder saw. Alerts that come while the recorder is off can be lost.

## Limits

- The test covers one winter month with holidays.
- The score does not cover problems without a "fixed" alert. In 2026, 8.5% of the problems had none.
- If the recorder misses a "fixed" alert in a gap, the problem has no end or a late end. The script shows each gap of more than 30 minutes.
