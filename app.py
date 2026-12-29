import streamlit as st

from granary.sim import run

st.title("Corrupt Granary")
seed = int(st.number_input("Seed", min_value=0, value=7, step=1))
days = st.slider("Days", 5, 60, 40)
bribe = st.toggle("Player bribes the guard on day 2", value=True)
day_shown = st.slider("Inspect beliefs on day", 1, days, min(5, days))

edges, receipts = [], {}


def snapshot(day, G):
    receipts.update(G.graph["receipts"])
    if day == day_shown:
        for u, v, kind, d in G.edges(keys=True, data=True):
            if kind == "suspicion":
                edges.append({
                    "holder": u, "about": v, "weight": round(d["weight"], 2),
                    "hops": d["hops"], "claimed sum": d["amount"],
                    "path": " > ".join(["player"] + [step[1] for step in d["via"]]),
                })


history = run(seed, days, bribe, on_day=snapshot)

st.subheader("Grain price")
st.line_chart({"price": [row[-1] for row in history]})

st.subheader(f"Suspicions on day {day_shown}")
if edges:
    st.dataframe(edges)
else:
    st.write("Nobody suspects anyone on this day.")

st.subheader("Receipts")
if receipts:
    st.dataframe([vars(r) for r in receipts.values()])
else:
    st.write("No events recorded.")
