# The alert history in SQL

This note explains the SQL of step 3. The code is in `src/subway_delays/`.

## The path of the data

1. `history.py` downloads the alerts from data.ny.gov into `data/alert_history.csv`.
2. It copies the file into a temporary table, `alert_history_csv`.
3. `history_load.sql` cleans the rows and puts them into `alert_history`.
4. `history_events.sql` makes `alert_events`, with one row for each event.

All database steps are in one **transaction**. If one step fails, the database goes back to the old rows.

## Table 1: `alert_history`

One row is one alert. An event can have many alerts. For example, one event can have "trains are delayed" and later "trains run again".

| Choice | Reason |
| --- | --- |
| `alert_id` is the primary key | The database refuses the same alert two times. |
| `UNIQUE (event_id, update_number)` | Each update number occurs one time in an event. The index also makes the search for one event fast. |
| `published_at` is `timestamptz` | It stores an exact moment. New York clock time jumps in March and November. |
| `routes` and `statuses` are arrays | One alert can name many lines. The text `C \| E` becomes `{C,E}`. |

**Why a temporary table?** The file has raw text. We load it first with `COPY`, which is much faster than one `INSERT` for each row. Then one `INSERT ... SELECT` changes all rows to the correct types.

## Table 2: `alert_events`

This is a **materialized view**: a query with its result saved on disk. The text search is slow, so we do it once for each load.

The query has small parts. Each part is a **CTE** (`WITH name AS (...)`), a named step that later steps can use.

| Part | What it does |
| --- | --- |
| `alert_text` | Joins the header and the description, and removes the planned work reminder |
| `patterns` | Holds the two text patterns: "active" and "fixed" |
| `matches` | Tests each alert against both patterns |
| `states` | Gives each alert one state. The header decides first, then the full text. |
| `ends` | Finds the first later "fixed" alert. `DISTINCT ON` keeps one row for each event. |
| `counts` | Counts the alerts of each event |
| `events` | Puts the first alert, the end and the count in one row |

`events` uses a `LEFT JOIN` to `ends`. A normal `JOIN` would remove the events that have no "fixed" alert, and we must report those events.

**Do not leak the future.** A model can use the columns of the first alert. It must not use `alert_count`, `end_alert_id`, `fixed_at`, `minutes_to_fix` or `is_usable` as input. They are known only later.

**Usable event** (`is_usable`): not planned, still active at the first alert, and fixed after 1 minute to 24 hours.

## Queries to try

Open the database:

```powershell
docker compose exec db psql -U subway -d subway
```

Usable events and long delays for each year. `FILTER` counts only the rows that match.

```sql
SELECT
    extract(year FROM started_at AT TIME ZONE 'America/New_York') AS year,
    count(*) AS usable_events,
    round(100.0 * count(*) FILTER (WHERE minutes_to_fix > 30) / count(*), 1) AS long_delay_percent
FROM alert_events
WHERE is_usable
GROUP BY year
ORDER BY year;
```

Long delays for each line. `unnest` makes one row for each line in the array, so one event can count for many lines.

```sql
SELECT
    route,
    count(*) AS usable_events,
    round(100.0 * count(*) FILTER (WHERE minutes_to_fix > 30) / count(*), 1) AS long_delay_percent
FROM alert_events CROSS JOIN unnest(routes) AS route
WHERE is_usable
GROUP BY route
ORDER BY long_delay_percent DESC;
```

All alerts of one long event, in order:

```sql
SELECT update_number, published_at, header
FROM alert_history
WHERE event_id = (
    SELECT event_id FROM alert_events
    WHERE is_usable AND minutes_to_fix BETWEEN 60 AND 90
    ORDER BY started_at DESC LIMIT 1
)
ORDER BY update_number;
```

## Limits

- The end is the time when the MTA **reports** that the problem is fixed. Trains can still be late after it.
- The text rule can be wrong. In step 4, a person read 100 random usable events without seeing the rule's answer. 96 had the same end (likely 90% to 98% of all usable events). The answers are in `checks/end_times.csv`.
- A problem can start again after a "fixed" alert. The rule keeps the first "fixed" alert as the end. This occurs in 734 usable events (0.9%). If we used the later end, 299 events (0.4%) would change from a short delay to a long delay.
- In November, one clock hour occurs two times. An event in that hour can be wrong by 60 minutes. The clock change affects the minutes of 10 events in total. The March times are correct.
- The history is about one month late. The live recorder covers the recent weeks.
