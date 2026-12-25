"""The web app and the dashboard. It gets all its data from the prediction service.

Run:  uv run streamlit run src/subway_delays/web_app.py
"""

import os
from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

import altair as alt
import pandas as pd
import requests
import streamlit as st

API = os.environ.get("API_URL", "http://127.0.0.1:8000")
NEW_YORK = ZoneInfo("America/New_York")
REFRESH_SECONDS = 20
LONG_DELAY = 30  # minutes

# The MTA line colors. Yellow lines need dark letters.
LINE_COLORS = {
    **dict.fromkeys(["1", "2", "3"], "#d82233"),
    **dict.fromkeys(["4", "5", "6", "6X"], "#009952"),
    **dict.fromkeys(["7", "7X"], "#9a38a1"),
    **dict.fromkeys(["A", "C", "E"], "#0062cf"),
    **dict.fromkeys(["B", "D", "F", "FX", "M"], "#eb6800"),
    "G": "#799534",
    **dict.fromkeys(["J", "Z"], "#8e5c33"),
    **dict.fromkeys(["N", "Q", "R", "W"], "#f6bc26"),
    "SI": "#08179c",
}
SHUTTLES = {"GS": "S", "FS": "S", "H": "S"}
LINES = ["1", "2", "3", "4", "5", "6", "7", "A", "B", "C", "D", "E", "F", "G", "J", "L", "M",
         "N", "Q", "R", "W", "Z", "GS", "FS", "H", "SI"]  # fmt: skip

STYLE = """
<style>
.bullet {display:inline-flex; align-items:center; justify-content:center; min-width:1.7rem; height:1.7rem;
  padding:0 .3rem; box-sizing:border-box; border-radius:1rem; font-weight:700; font-size:.95rem;
  margin-right:.25rem;}
.top {display:flex; flex-wrap:wrap; align-items:center; gap:.25rem .75rem; margin-bottom:.4rem;}
.chance {font-size:2.1rem; font-weight:700; line-height:1.1;}
.quiet {opacity:.7; font-size:.9rem;}
.meter {position:relative; height:.5rem; border-radius:.25rem; background:rgba(128,128,128,.25);
  margin:.5rem 0 .3rem;}
.meter div {height:100%; border-radius:.25rem; background:#257de0;}
.meter span {position:absolute; top:-.25rem; width:2px; height:1rem; background:currentColor;}
.words {white-space:pre-line; margin-top:.6rem;}
</style>
"""


def get(path: str) -> dict:
    response = requests.get(API + path, timeout=15)
    response.raise_for_status()
    return response.json()


def ask(path: str) -> dict | None:
    """Get data, or tell the person that the service does not answer."""
    try:
        return get(path)
    except requests.RequestException:
        st.error("The prediction service does not answer. Is its container running?")
        return None


@st.cache_data(ttl=600, show_spinner=False)
def get_similar(event_id: int) -> dict:
    return get(f"/live/{event_id}/similar")


def clock(text: str, form: str = "%b %d, %I:%M %p") -> str:
    return datetime.fromisoformat(text).astimezone(NEW_YORK).strftime(form).replace(" 0", " ")


def length(minutes: float) -> str:
    whole = round(minutes)
    return f"{whole} min" if whole < 60 else f"{whole // 60} h {whole % 60} min"


def bullets(lines: list[str]) -> str:
    parts = []
    for line in lines:
        color = LINE_COLORS.get(line, "#7c858c")
        ink = "#000" if color == "#f6bc26" else "#fff"
        name = escape(SHUTTLES.get(line, line))
        parts.append(f'<span class="bullet" style="background:{color};color:{ink}">{name}</span>')
    return f"<div>{''.join(parts)}</div>"


def chance_html(chance: float, rule: float) -> str:
    return f"""
    <div><span class="chance">{chance:.0%}</span> chance of more than {LONG_DELAY} minutes, from the first alert</div>
    <div class="meter"><div style="width:{chance:.1%}"></div><span style="left:{rule:.1%}"></span></div>
    <div class="quiet">The simple rule says {rule:.0%} (the small line on the bar).</div>
    """


def show_similar(similar: dict) -> None:
    if not similar["events"]:
        st.write("There are no past events to show.")
        return
    st.write(
        f"Of the {similar['counted']} most similar past events, {similar['long_delays']} took more than "
        f"{LONG_DELAY} minutes. The middle one took {length(similar['middle_minutes'])}."
    )
    rows = [
        {
            "Date": clock(event["started_at"], "%b %d, %Y"),
            "Length": length(event["minutes"]),
            "First alert": event["text"],
            "Source": event["link"],
        }
        for event in similar["events"]
    ]
    st.dataframe(
        pd.DataFrame(rows),
        hide_index=True,
        width="stretch",
        row_height=72,
        column_config={
            "Date": st.column_config.TextColumn(width="small"),
            "Length": st.column_config.TextColumn(width="small"),
            "First alert": st.column_config.TextColumn(width="large"),
            "Source": st.column_config.LinkColumn(display_text="MTA alerts", width="small"),
        },
    )


def show_event(event: dict) -> None:
    words = {
        "active": f"Active for {length(event['minutes'])}",
        "fixed": f"Fixed after {length(event['minutes'])}",
        "ended": f"Alert removed after {length(event['minutes'])}",
    }[event["status"]]
    if event["is_long"]:
        words += f" (a long delay: more than {LONG_DELAY} minutes)"
    with st.container(border=True):
        st.html(
            f"""{STYLE}
            <div class="top">{bullets(event["lines"])}<strong>{words}</strong>
              <span class="quiet">Started {clock(event["started_at"])}</span></div>
            {chance_html(event["chance"], event["rule_chance"])}
            <div class="words">{escape(event["latest_header"])}</div>
            """
        )
        if event["latest_description"]:
            with st.expander("More from the MTA"):
                st.html(f'{STYLE}<div class="words">{escape(event["latest_description"])}</div>')
        if st.toggle("Show similar past events", key=f"similar-{event['event_id']}"):
            try:
                show_similar(get_similar(event["event_id"]))
            except requests.RequestException:
                st.error("The search did not work. Try again.")


@st.fragment(run_every=REFRESH_SECONDS)
def live_list() -> None:
    data = ask("/live")
    if data is None:
        return
    if data["last_poll"] is None:
        st.warning("The recorder has no alerts yet.")
        return
    if data["is_fresh"]:
        st.caption(f"MTA alerts from {clock(data['last_poll'])}, New York time.")
    else:
        st.warning(f"This data is old. The last MTA alerts are from {clock(data['last_poll'])}.")
    active = [event for event in data["events"] if event["status"] == "active"]
    ended = [event for event in data["events"] if event["status"] != "active"]
    st.subheader(f"Problems now: {len(active)}")
    if not active:
        st.info("There are no sudden problems now. Try the page “Test an alert”.")
    for event in active:
        show_event(event)
    if ended:
        st.subheader("Ended in the last 3 hours")
        for event in ended:
            show_event(event)


def live_page() -> None:
    st.title("New York subway delays")
    st.write(
        "Will a problem last more than 30 minutes? The model reads the first MTA alert and gives a chance. "
        "The chance stays the same when the MTA changes the alert. About 1 in 4 problems last that long."
    )
    live_list()
    st.caption(
        "The time ends when the MTA says that the cause is fixed. Trains can need more time to be normal "
        "again. Planned work is not here."
    )


def test_page() -> None:
    st.title("Test an alert")
    st.write("Write an alert in the same style as the MTA. The model uses the time now.")
    with st.form("alert"):
        text = st.text_area(
            "Alert",
            "Uptown A C trains are delayed while we address a signal problem at 59 St-Columbus Circle.",
            max_chars=2000,
        )
        lines = st.multiselect("Lines", LINES, ["A", "C"], format_func=lambda x: f"S ({x})" if x in SHUTTLES else x)
        send = st.form_submit_button("Predict", type="primary")
    if not send:
        return
    if len(text.strip()) < 10 or not lines:
        st.warning("Write an alert of 10 characters or more, and choose one line or more.")
        return
    try:
        response = requests.post(API + "/predict", json={"text": text, "lines": lines}, timeout=30)
        response.raise_for_status()
    except requests.RequestException:
        st.error("The prediction service does not answer. Is its container running?")
        return
    answer = response.json()
    with st.container(border=True):
        st.html(
            f"""{STYLE}<div class="top">{bullets(sorted(lines))}
            <span class="quiet">Cause: {escape(answer["cause"])}</span></div>
            {chance_html(answer["chance"], answer["rule_chance"])}"""
        )
        st.markdown("**Similar past events**")
        show_similar(answer["similar"])


def chance_chart(groups: pd.DataFrame) -> alt.LayerChart:
    """Predicted and actual share in ten groups. Honest chances give two lines that are near each other."""
    dark = st.context.theme.type == "dark"
    colors = ["#338ced", "#e76624"] if dark else ["#257de0", "#f47230"]
    names = {"predicted": "Predicted", "actual": "Actual"}
    long = groups.rename(columns=names).melt("Group", list(names.values()), "Share", "value")
    base = alt.Chart(long).encode(
        x=alt.X("Group:O", title="Events in ten equal groups, from low to high chance", axis=alt.Axis(labelAngle=0)),
        y=alt.Y("value:Q", title="Long delays", axis=alt.Axis(format="%"), scale=alt.Scale(domain=[0, 1])),
        color=alt.Color(
            "Share:N",
            title=None,
            scale=alt.Scale(domain=list(names.values()), range=colors),
            legend=alt.Legend(orient="top"),
        ),
        tooltip=["Group:O", "Share:N", alt.Tooltip("value:Q", format=".1%", title="Long delays")],
    )
    return (base.mark_line(strokeWidth=2) + base.mark_point(size=70, filled=True, opacity=1)).properties(
        height=320
    )


def score_section(info: dict) -> None:
    test = info["test"]
    rule, model = test["rule"], test["model"]
    gain, low, high = test["auc_gain"]
    st.header("Is the model better than a simple rule?")
    st.write(
        f"Yes, by a small but clear amount. We tested on {test['events']:,} events in {test['year']}. "
        "The model did not see them before the test. The simple rule is the past share of long delays for "
        "the same cause and line."
    )
    left, middle, right = st.columns(3)
    left.metric("AUC, model", f"{model['AUC']:.3f}", help="0.5 is guessing and 1 is perfect.")
    middle.metric("AUC, simple rule", f"{rule['AUC']:.3f}")
    right.metric("Gain", f"{gain:+.3f}", help=f"The 95% range is {low:+.3f} to {high:+.3f}.")
    top = round(test["events"] / 10)
    more = round((model["Top 10% correct"] - rule["Top 10% correct"]) * top)
    st.write(
        f"**What this means:** if staff look first at the {top:,} events with the highest chance, "
        f"{model['Top 10% correct']:.0%} are long delays. With the simple rule it is "
        f"{rule['Top 10% correct']:.0%}. The model finds about {more} more long delays."
    )
    st.subheader("Are the chances honest?")
    st.write("If the two lines are near each other, a “70% chance” is right about 70% of the time.")
    groups = pd.DataFrame(test["chance_check"])
    groups["Group"] = range(1, len(groups) + 1)
    st.altair_chart(chance_chart(groups), width="stretch")
    with st.expander("Show the numbers"):
        table = groups[["Group", "events", "predicted", "actual"]]
        table.columns = ["Group", "Events", "Predicted", "Actual"]
        st.dataframe(
            table.style.format({"Predicted": "{:.1%}", "Actual": "{:.1%}"}), hide_index=True, width="stretch"
        )


def system_section(health: dict) -> None:
    st.header("Does the live system work?")
    left, middle, right = st.columns(3)
    left.metric("Live data", "Fresh" if health["is_fresh"] else "Old")
    middle.metric("Predictions", f"{health['predictions']:,}")
    seconds = health["middle_seconds"]
    right.metric(
        "Time to predict",
        "None yet" if seconds is None else f"{seconds:.0f} s",
        help="The middle time from the moment when our recorder saves an alert to the prediction.",
    )
    if seconds is not None:
        st.write(
            f"{health['live_predictions']:,} events came while the service was on. The slowest prediction "
            f"took {health['slowest_seconds']:.0f} seconds. The limit is 60 seconds. This does not include "
            "the time that the MTA and our recorder need."
        )
    gaps = health["gaps_last_day"]
    st.write(
        "The recorder had no gap of more than 30 minutes in the last day."
        if gaps == 0
        else f"The recorder had {gaps} gaps of more than 30 minutes in the last day."
    )


def dashboard_page() -> None:
    st.title("Model and system")
    info, health = ask("/model"), ask("/health")
    if info is None or health is None:
        return
    score_section(info)
    st.header("Why does it matter?")
    st.write(
        "During a long delay, riders waited about 10 minutes more than on a normal day (95% range 8.2 to "
        "11.7). We measured this for 715 events, from September to November 2026. It is a typical number, "
        "not a prediction for one event."
    )
    system_section(health)
    st.header("Limits")
    st.markdown(
        "- The scores cover only events with a “fixed” alert. About 8.5% of the 2025 and 2026 events have none.\n"
        "- A delay ends when the MTA says that the cause is fixed. Trains can still be late after that.\n"
        "- We find similar events by the meaning of the text. In a test by a person, this was not better "
        "than a keyword search (21 against 24 of 50, and 5 equal).\n"
        "- We also tested text summaries by an AI model, route advice and a prediction of the extra wait. "
        "They did not pass our checks, so the app does not show them."
    )
    st.caption(
        f"Model {info['version']}, trained on {info['events']:,} events up to "
        f"{clock(info['last_event'], '%b %d, %Y')}. Data: MTA and subwaydata.nyc. This is not an MTA app."
    )


def main() -> None:
    st.set_page_config(page_title="Subway delays", page_icon="🚇", layout="centered")
    st.navigation(
        [
            st.Page(live_page, title="Live", icon=":material/train:", default=True),
            st.Page(test_page, title="Test an alert", icon=":material/edit:", url_path="test"),
            st.Page(dashboard_page, title="Model and system", icon=":material/monitoring:", url_path="model"),
        ],
        position="top",
    ).run()


if __name__ == "__main__":
    main()
