# Similar events

This note is for step 7. The question: what happened in past events like this one?

| File | What it does |
| --- | --- |
| `embeddings.py` | Changes a text to a vector |
| `similar_table.sql`, `similar_search.sql` | The table and the search |
| `similar.py` | Fills the table and finds similar events |
| `summary.py` | Asks Gemini for a short summary and checks the answer |
| `examples_check.py` | The check of step 7: you score 50 examples |

## The path of one new alert

1. A small language model changes the alert text to a vector.
2. PostgreSQL finds the 20 past events with the nearest vectors.
3. We calculate the middle length of these 20 events, and how many took more than 30 minutes.
4. Gemini gets the first five events and writes a summary of two or three sentences.

This pattern has the name **RAG** (retrieval-augmented generation): first search, then let the LLM write only about the results.

## Search by meaning

A **vector** (or embedding) is a list of 384 numbers. Texts with a similar meaning have vectors that point in a similar direction. "Signal problem" and "signal malfunction" are near each other, although the words are different.

The model is `all-MiniLM-L6-v2`. It is free and runs on the PC, so the search needs no key. It reads the first 128 word pieces of an alert. That is enough for most alerts.

The search is one SQL query. These parts are new:

| SQL | Meaning |
| --- | --- |
| `embedding vector(384)` | A column type from the pgvector extension |
| `a <=> b` | The cosine distance. 0 means the same direction. |
| `e.routes && lines` | True if the two arrays have a common line |
| `e.fixed_at < now` | Only events that were over at the time of the new alert |

**The line bonus.** An event on the same line gets 0.05 less distance. We chose this on the 2025 events.

**No index.** PostgreSQL compares the new vector with all 79,029 vectors. This is exact, and one full search took 0.06 seconds in the cloud test. An index (HNSW) is faster for millions of rows, but it needs more memory and can miss some results.

**Do not leak the future.** Without the `fixed_at` line, a test could find events that were not over yet.

## The summary

The LLM can invent facts. We use four protections:

- It gets only the new alert and five events, and it must give the number of the event after each fact.
- We calculate the statistics ourselves. The LLM does not.
- `find_problems` refuses a summary with an unknown event number, or with a number that is not in the alerts.
- After two bad answers, or if Gemini does not answer, the app shows a simple text without an LLM.

These checks cannot find every error. For example, they cannot see a wrong cause. So a person reads 50 summaries.

We use the free tier of `gemini-3.5-flash-lite`. Google can use the text that we send to improve its products. We send only public MTA alerts. Google can change the free limits. You can see your limits in [Google AI Studio](https://aistudio.google.com/).

## First result: meaning against keywords

We searched for 250 random events of 2025, only in events that were over before them. The keyword search is TF-IDF: it counts equal words, and rare words count more.

| Search | Same cause (first 5) | Same line (first 5) | AUC (first 20) |
| --- | --- | --- | --- |
| Keywords | 77% | 89% | 0.729 |
| Meaning, with the line bonus | 84% | 99% | 0.772 |

- "Cause" comes from the word patterns of step 6, so this is a rough measure. The check by a person is better.
- "AUC" shows if the share of long delays in the 20 events tells us about the new event. The models of step 6 are for that job. We do not replace them with the search.
- We chose the line bonus with other events of 2025, so the result can be a little too good.

## The check

You score 50 random events from September to November 2026. For each one, you answer three questions:

1. Which list has the more similar events? One list is from the search by meaning, one is from the keyword search. The page does not tell you which.
2. Is the summary correct and useful?
3. Does the route advice make sense?

**The limit:** at least 80% good answers for each part. We score the route advice in two groups: trips with another route, and trips without one. "No other route" is easy to get right, so it must not hide bad advice.

The sample has only events that name a station on their lines. We need a station to choose a trip. In the cloud test, 11 of the first 61 events did not have this.

## Result

The check **did not pass** on December 24, 2026. We set the limit of 80% before the scoring.

| Part | Good | Likely range | Result |
| --- | --- | --- | --- |
| Similar events | 26 of 50 | 39% to 65% | Not passed |
| Summary | 25 of 50 | 37% to 63% | Not passed |
| Route advice, with another route | 16 of 21 | 55% to 89% | Not passed |
| Route advice, no other route | 16 of 29 | 38% to 72% | Not passed |

**Similar events.** The keyword search won 24 times and the search by meaning won 21 times. Both were good 5 times. This difference is so small that it can be chance. So the search by meaning is not better for a person, although it had better numbers in our own test. "Neither is useful" had 0 answers.

Our limit had a weak point. It counted an example as bad if the other list was better, although both lists could be useful. We keep the result, because we set the rule before the scoring.

**Summary.** Our instructions asked Gemini to say if the events are not very similar. It said this in 27 summaries, sometimes about almost identical events. 20 of these 27 were scored as bad. Of the other 23 summaries, 5 were scored as bad.

**Route advice.** [route-advice.md](route-advice.md) explains the errors that we found.

**Decision (Sally, December 24, 2026):** we stop here and report the result. The app does not show the summaries. It shows the list of similar events, and it finds them with the search by meaning. We chose this search although it did not beat the keyword search. The two were almost equal, and the project then also shows the use of a vector database.
