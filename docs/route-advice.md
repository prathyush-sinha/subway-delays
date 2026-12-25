# Route advice

This note is for step 7. The question: if a line has a problem, should a rider take another subway route?

| File | What it does |
| --- | --- |
| `route_data.py` | Downloads the timetable, the stations and the usual trips |
| `routes.py` | Finds the routes and gives the advice |
| `example_trips.py` | Chooses a real trip for each example in the check |

## The subway as a graph

A **graph** has nodes and edges. A node is a platform, or a train at a stop. An edge costs minutes:

| Edge | Cost |
| --- | --- |
| Platform to train | The usual wait: half of the time between two trains |
| Train to the next stop | The middle ride time in the timetable |
| Train to platform | 0 |
| Platform to platform | The walk time from the MTA |

There is a different graph for each hour and for weekdays, Saturdays and Sundays. A line with less than one train each hour in a direction is not in the graph.

`find_trip` uses **Dijkstra's algorithm**. It always continues from the node with the lowest time. When it takes the destination from the queue, no faster trip is possible.

## The advice

1. Find the usual direct trip on the problem line, without a delay.
2. Find the fastest trip that does not use any line in the alert.
3. Find up to two more. Each one starts on a different line.
4. A line that has a different problem at this time costs 4 minutes more.
5. Compare the first option with the usual trip.

| The other route costs | Advice | Reason |
| --- | --- | --- |
| Less than 4 minutes more | Change to the other route | A short delay usually adds about 4 minutes. |
| 4 to 10 minutes more | Change only if you expect a long delay | A long delay usually adds about 10 minutes. |
| 10 minutes more, or worse | Stay on this line | The other route usually costs more than the delay. |

If the MTA says that the line is suspended, the advice is always to change.

The 10 minutes are from step 5. The 4 minutes are our estimate from the two groups of shorter delays in step 5 (2.6 and 6.3 minutes). Both are **typical numbers for all events**. They are not a prediction for one event, because step 6 showed that we cannot predict the extra wait.

## How often another route helps

We used the MTA trip estimates for a Wednesday in October 2026 at 8 AM: 379,850 direct trips. This test uses only the timetable.

| The other route costs | One line stops | Its whole line group stops |
| --- | --- | --- |
| At most 5 minutes more | 60% of trips | 21% |
| At most 10 minutes more | 67% | 31% |
| There is no other route | 27% | 64% |

So the advice helps many riders if one line has a problem. If a whole group has a problem (for example the 4, 5 and 6), most riders have no other subway route.

## Limits

- The timetable is the normal one. It does not have planned work or holidays.
- We do not know buses, or walks on the street.
- A problem can also make other lines slow, although the alert does not name them.
- The wait is an average. We do not use the live train positions yet.
- The trips are from one hour, 8 AM. In the check, we use them at all hours.

## Result of the check

The check **did not pass** on December 24, 2026. The advice made sense in 16 of 21 trips with another route, and in 16 of 29 trips without one. The limit was 80%.

We looked for errors after the scoring. The scores do not say why an answer was "no", so these are our findings:

- **We avoid the full line, not only the place of the problem.** A rider can often use the line for a part of the trip and then change.
- **We do not know walks on the street** between near stations, for example from 86 St on the Q to 86 St on the 4.
- Because of these two errors, "No other subway route" was wrong in 8 of 29 trips: there was a route that costs less than 10 minutes more.
- **In 2 of the 50 examples, the trip went in the wrong direction.** The alert named two directions, for example in the text about skipped stops.

**Decision (Sally, December 24, 2026):** we stop here and report the result. The app does not show route advice.
