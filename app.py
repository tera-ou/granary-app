import time

import streamlit as st

from granary.sim import NAMES, World, price

ICONS = dict(zip(NAMES, ["💂", "🎖️", "📜", "💰", "🗡️", "🥖", "🍺", "📦", "🌾", "👵"]))
SPOTS = {"granary": (200, 40, "🏚️"), "tavern": (100, 230, "🏠"), "gate": (300, 230, "🏰")}


def village(G):
    places = G.graph.get("places", {n: list(SPOTS)[i % 3] for i, n in enumerate(NAMES)})
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 400" width="400" height="400">',
           '<rect width="400" height="400" rx="16" fill="#8fbc6f"/>',
           '<path d="M200 80 L100 260 L300 260 Z" fill="none" stroke="#c9a66b" stroke-width="18" stroke-linejoin="round"/>']
    for spot, (x, y, icon) in SPOTS.items():
        svg.append(f'<text x="{x}" y="{y}" font-size="42" text-anchor="middle">{icon}</text>'
                   f'<text x="{x}" y="{y + 16}" font-size="13" font-weight="bold" text-anchor="middle">{spot}</text>')
        for i, name in enumerate([n for n in NAMES if places[n] == spot]):
            px, py = x - 66 + 44 * (i % 4), y + 40 + 46 * (i // 4)
            data = G.get_edge_data(name, "guard", key="suspicion")
            fade = int(255 * (1 - (data["weight"] if data else 0)))
            svg.append(f'<circle cx="{px}" cy="{py}" r="15" fill="rgb(255,{fade},{fade})" stroke="#333"/>'
                       f'<text x="{px}" y="{py + 6}" font-size="17" text-anchor="middle">{ICONS[name]}</text>'
                       f'<text x="{px}" y="{py + 26}" font-size="9" text-anchor="middle">{name}</text>')
    return "".join(svg) + "</svg>"


def reset():
    st.session_state.world = World(seed=int(st.session_state.seed))
    st.session_state.prices = []
    st.session_state.playing = False


def advance():
    st.session_state.prices.append(st.session_state.world.step()[-1])


st.title("Corrupt Granary")
st.number_input("Seed", min_value=0, value=7, step=1, key="seed", on_change=reset)
if "world" not in st.session_state:
    reset()
world = st.session_state.world

playing = st.toggle("▶ Play", key="playing")
a, b, c = st.columns(3)
if a.button("Next day"):
    advance()
if b.button("Post notice", help="Guildmaster vouches for the guard"):
    world.post_notice()
c.button("Restart", on_click=reset)

st.metric(f"Grain price, day {world.day}", f"{price(world.G):.2f}")
st.image(village(world.G))
st.caption("Redder means more suspicious of the guard.")
if st.session_state.prices:
    st.line_chart({"price": st.session_state.prices})

if playing and world.day < 60:
    time.sleep(1)
    advance()
    st.rerun()
