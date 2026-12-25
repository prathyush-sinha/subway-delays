# The simple rule and the first models

This note is for step 6. The question: at the first alert, what is the chance that the delay lasts more than 30 minutes?

| File | What it does |
| --- | --- |
| `training_table.py` | Makes one row for each usable event, and splits the rows by year |
| `models.py` | The simple rule and the models |
| `scoring.py` | Calculates the scores |
| `compare.py` | Runs each model and shows the scores |
| `wait_model.py` | The test of the extra wait model |

## The table

| Column | Meaning |
| --- | --- |
| `event_id`, `started_at` | The event and its start. Do not use them as model inputs. |
| `cause` | For example `signal` or `medical`. It comes from word patterns in the text. |
| `line` | The first line in the alert |
| `line_count` | How many lines the alert names |
| `both_directions` | True if the alert says "both directions" |
| `status` | The MTA alert type, for example `delays` |
| `recent_events` | Other problems that started in the 60 minutes before |
| `hour`, `weekday`, `month` | New York time. Monday is 0. |
| `text` | The text of the first alert |
| `long_delay` | The answer. Only the past events have it. |

All inputs are known at the first alert. `compare.py` removes `long_delay` from the new events, so a model cannot see the answers.

## The three methods

All three are in `models.py`.

### 1. `simple_rule`

It gives each new event the past share of long delays for its cause and line.

Some pairs of cause and line have only a few events, so their share is not reliable. We mix it with the share for the cause:

`(long delays of the pair + 30 × share of the cause) / (events of the pair + 30)`

A pair with many events keeps its own share. A small pair moves to the share of the cause. This is called **smoothing**. If the cause is also new, we use the share of all past events.

### 2. `table_model`

LightGBM makes many small decision trees. Each new tree corrects a part of the error of the trees before it. The model can find combinations that the rule does not use, for example the hour and the number of recent problems.

`cause`, `line` and `status` are categories. The past and the new events must use the same category list. A different list gives wrong results without an error.

### 3. `text_model`

It uses the table columns and the alert text.

1. `TfidfVectorizer` changes the text to numbers. It gives a high number to a word that is frequent in one alert and rare in the others.
2. This makes thousands of columns. `TruncatedSVD` reduces them to 60.
3. LightGBM learns from these columns and the table columns together.

**Do not leak the future.** The code uses `fit` only on the past events. It uses only `transform` on the new events.

## Tune on 2025, then test on 2026

| Command | Learns from | Scores |
| --- | --- | --- |
| `uv run python -m subway_delays.compare` | Events before 2025 | 2025 |
| `uv run python -m subway_delays.compare --test` | Events before 2026 | 2026 |

We made all choices with the 2025 scores. Then we ran `--test` one time. If you change a model after you see the 2026 scores, they are no longer a fair test.

The data check already used 2026 one time, with a similar model. So the 2026 score is a good test, but not a perfect one. The live events of step 9 are the clean test.

**What we tried on 2025:** five values for the smoothing and 48 combinations of LightGBM settings (24 for each model). The AUC changed by less than 0.002 for the rule, 0.004 for the table model and 0.006 for the text model. So the settings are not important here, and we kept simple ones. Both models use the same settings.

## Read the scores

| Score | Meaning |
| --- | --- |
| AUC | Take one long and one short delay. How often does the long one get the higher chance? 0.5 is guessing. |
| Average precision | How well the model finds long delays. Guessing gives the share of long delays, about 0.23. |
| Brier | The error of the chances. Lower is better. |
| Top 10% correct | Of the events with the highest chances, the share that were long delays |

The table of ten groups shows if the chances are honest. `predicted` and `actual` must be near each other.

**The check of step 6:** the 95% range of the AUC gain on 2026 must be fully above 0. We set this limit before the test. `compare.py` draws full weeks to get the range, because events near each other in time are related.

## Result

The check **passed** on December 24, 2026. The scores are for 14,751 events in 2026. 23.6% of them were long delays.

| Method | AUC | Average precision | Brier | Top 10% correct |
| --- | --- | --- | --- | --- |
| Simple rule | 0.804 | 0.586 | 0.132 | 69% |
| Table model | 0.821 | 0.613 | 0.129 | 72% |
| Table and text model | **0.844** | **0.660** | **0.123** | **78%** |

| AUC gain over the simple rule | Gain | 95% range |
| --- | --- | --- |
| Table model | 0.017 | 0.014 to 0.021 |
| Table and text model | 0.040 | 0.034 to 0.046 |

- The gain is small but clear. The simple rule is already good.
- More than half of the gain comes from the text.
- If staff look first at the 10% of events with the highest chance (1,475 events), the text model finds about 124 more long delays than the rule.
- The chances are honest. In each of the ten groups, the predicted and the actual share differ by less than 5 percentage points.

## Limits

- The table has only events with a "fixed" alert. About 8.5% of the 2025 and 2026 events have none, and 24% of the signal problems. The scores do not cover them.
- `long_delay` uses the time when the MTA reports the fix, not the time when trains are normal again.

# The extra wait model

The question: can the first alert predict how many more minutes riders wait than on a normal day?

We have measured waits for only three months, so we cannot use the year split. We chose the settings on October (learn from September). Then we scored November one time (learn from September and October).

```powershell
uv run python -m subway_delays.wait_model          # score October, to choose settings
uv run python -m subway_delays.wait_model --test   # score November, one time at the end
```

**The check:** the average error of the model must be smaller than the error of the usual wait for the cause, and the full 95% range of the difference must be above 0. We set this limit before the November test.

## Result

The check **did not pass** on December 24, 2026. The scores are for 1,032 events in November.

| Method | Average error (minutes) |
| --- | --- |
| Same number for all events | 13.06 |
| Usual extra wait for the cause | 12.86 |
| Table and text model | 12.84 |

- The model is 0.02 minutes better than the usual wait for the cause. The 95% range is -0.08 to +0.13, so this can be chance.
- All methods have an average error of about 13 minutes. The first alert tells us little about the wait.
- We tried 40 LightGBM versions on October. They used the table, the text and the predicted chance of a long delay. None was clearly better than the simple methods.

**Decision (from the project plan):** we do not predict the extra wait. We keep it as a measure of impact: during a long delay, the middle event adds 10 minutes to the wait.

**Limits:** three months is little data. More months could change the result, but the October and November scores do not show a strong signal.
