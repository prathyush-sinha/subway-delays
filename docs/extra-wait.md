# The extra wait with Spark

This note explains step 5. The question: how many more minutes do riders wait during a problem than on a normal day at the same time?

## The path of the data

| Step | File | Where it runs | Result |
| --- | --- | --- | --- |
| 1 | `train_files.py` | PC | `data/train_times/`, two small files for each day |
| 2 | `extra_wait.py` | Spark container | `data/line_waits/`, the wait on each line every five minutes |
| 3 | `wait_check.py` | PC | Table `event_waits`, one row for each event |

The first run covers September 1 to November 29, 2026. It has about 20 million train stops.

## Why Spark

One computer can process this data without Spark. We use Spark to learn how distributed systems work. The same code can run on many computers. Only the `--master` setting changes, and all computers must be able to read the files.

## Five Spark ideas

**1. Spark is lazy.** A line such as `trains.where(...)` calculates nothing. Spark only makes a plan. The work starts when we ask for a result, for example with `write`. Before that, Spark improves the plan. For example, it reads only the columns that we use.

**2. A partition is one piece of the data.** One worker processes one partition at a time. `local[2]` gives two workers in one process. Our CSV files use gzip, and Spark cannot split a gzip file. One file for each day still lets the workers share the job.

**Memory.** The container can use 2 GB, because the PC has other work to do. If the data does not fit in memory, Spark writes a part of it to disk. More workers and more memory make the job faster. On a test computer, four workers with 4 GB took 1.5 minutes, and two workers with 2 GB took 3 minutes. The result was the same.

**3. A shuffle moves rows between partitions.** To find the next train at a station, all trains of that station must be in one partition. Spark moves the rows to make this true. On many computers, this uses the network, so it is usually the slowest part. `spark.sql.shuffle.partitions=16` sets the number of pieces after a shuffle.

**4. A window looks at other rows.** `F.lag("leaves").over(in_order)` gives each train the time of the train before it. The number of rows does not change.

**5. A broadcast join avoids a shuffle.** The list of usual stations is small. Spark sends the full list to each worker, so the large table does not move for that join.

## What each function does

| Function | What it does | Spark idea |
| --- | --- | --- |
| `find_trains` | Keeps the trains that left a station, and adds the line | Join, shuffle |
| `keep_usual_stations` | Removes stations where the line stops only now and then | Broadcast join |
| `station_waits` | Finds the wait for the next train every five minutes | Window, `explode` |
| `line_waits` | Finds the wait at a bad spot of the line | Group, shuffle |
| `add_extra` | Subtracts the normal wait | Group, broadcast join |

`explode` makes many rows from one row. If a train leaves 20 minutes after the train before it, that train gets four rows: one for each five-minute time in between.

`main` uses `cache()`. Two parts of the plan need the same waits. The cache keeps them in memory, so Spark calculates them one time.

## Choices

| Choice | Reason |
| --- | --- |
| The wait at a bad spot: 90% of stations have a shorter wait | A problem often affects one part of a line. An average hides it. |
| Normal wait: the median for the same line, day type and clock time | A few bad days do not change a median much. |
| Labor Day and Thanksgiving are not normal days | The trains run a different timetable. |
| A wait over 90 minutes counts as 90 | The rider has left by then. |
| Ignore a stop if the train left the feed more than five minutes before it | The time is only a forecast. We do not know that the train came. |
| Start 10 minutes before the first alert | The MTA can see a problem before it reports it. |

**A fair comparison.** `wait_check.py` takes the longest extra wait during each event. A long event has more time to have a bad moment. So we take the same clock time and the same length on every other day of the same type. The difference between the two is the result.

**Do not leak the future.** `event_waits` is known only after the event. A model can predict it, but must not use it as input.

## Look at the Spark jobs

```powershell
docker compose -f spark/compose.yaml --profile screen up -d screen
```

Open <http://localhost:18080>, then select the job. Good places to look:

- **SQL / DataFrame:** the plan. Find `Exchange` (a shuffle) and `BroadcastHashJoin`.
- **Stages:** the parts of the job. A new stage starts after a shuffle.
- **Event Timeline**, inside a stage: which worker did what, and when.

Stop the screen after use:

```powershell
docker compose -f spark/compose.yaml --profile screen down
```

## Result

The check **passed** on December 24, 2026. We chose the limit before we saw the result: the low end of the 95% range for long delays must be more than 1 minute.

| Delay | Events | Longest extra wait | Same time on normal days | Difference | 95% range |
| --- | --- | --- | --- | --- | --- |
| 10 minutes or less | 1,459 | 5.4 | 2.4 | 2.6 | 2.3 to 3.0 |
| 10 to 30 minutes | 1,188 | 10.1 | 3.5 | 6.3 | 5.2 to 7.3 |
| More than 30 minutes | 715 | 17.1 | 5.9 | 10.0 | 8.2 to 11.7 |

All numbers are minutes for the middle event (the median) of each group. The median of the differences is not equal to the difference of the medians.

- 80% of the long delays had a longer wait than the middle normal day. The other 20% did not.
- We measured 3,362 of 3,778 usable events (89%).
- A second calculation with pandas gave the same waits for the F and the 4 on two days.

## Limits

- We look at the next train of the **same line**. Many stations have other lines, so the real extra wait can be shorter.
- "Normal day" means a typical day. Other days can have problems too.
- Some events have no result, for example at times when a line has almost no service.
- If the alert gives no clear direction, we use the worse of the two directions.
- subwaydata.nyc is not an MTA site. Please cite it if you use the data.
