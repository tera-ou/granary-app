import random
import time
from dataclasses import dataclass

import networkx as nx
import streamlit as st

BASE_PRICE, DECAY, SHARE_AT, PRUNE_AT = 10.0, 0.08, 0.35, 0.08
NAMES = ["guard", "sergeant", "clerk", "guildmaster", "smuggler",
         "baker", "innkeeper", "porter", "farmer", "widow"]


@dataclass(frozen=True)
class Receipt:
    receipt_id: str
    day: int
    actor_id: str
    action: str
    amount: int


def build(rng):
    G = nx.MultiDiGraph()  # one edge per (holder, subject, kind)
    for n in NAMES:
        G.add_node(n, skeptic=rng.uniform(0.2, 0.7), gossip=rng.uniform(0.3, 0.8), heard=set())
    for a in NAMES:
        for b in NAMES:
            if a != b:
                G.add_edge(a, b, key="trust", weight=rng.uniform(0.2, 0.9))
    return G


def suspicion(G, holder, subject):
    data = G.get_edge_data(holder, subject, key="suspicion")
    return data["weight"] if data else 0.0


def believe(G, holder, subject, weight, receipt_id, hops, amount, via):
    """Only a receipt the holder has not heard before can strengthen a belief."""
    if holder == subject or receipt_id in G.nodes[holder]["heard"]:
        return
    G.nodes[holder]["heard"].add(receipt_id)
    old = suspicion(G, holder, subject)
    G.add_edge(holder, subject, key="suspicion",
               weight=old + (1 - old) * weight,  # stays within 0..1
               receipt=receipt_id, hops=hops, amount=amount, via=via)


def gossip(G, rng, day):
    places = {n: rng.choice(["tavern", "gate", "granary"]) for n in NAMES}
    G.graph["places"] = places
    messages = []  # collected first, so a rumor moves at most one hop a day
    for speaker, subject, kind, d in G.edges(keys=True, data=True):
        if kind != "suspicion" or d["weight"] < SHARE_AT:
            continue
        for listener in NAMES:
            if listener == speaker or places[listener] != places[speaker]:
                continue
            if rng.random() > G.nodes[speaker]["gossip"]:
                continue
            trust = G[listener][speaker]["trust"]["weight"]
            weight = d["weight"] * (1 - 0.4 * G.nodes[listener]["skeptic"]) * (0.7 + 0.3 * trust)
            amount = d["amount"]
            if rng.random() < 0.3:  # mutation: the sum grows in the telling
                amount = round(amount * 1.5)
            hops = d["hops"] + 1
            via = d["via"] + ((speaker, listener, day, hops),)
            messages.append((listener, subject, weight, d["receipt"], hops, amount, via))
    # same-day collisions: fewest hops wins, then strongest
    messages.sort(key=lambda m: (m[4], -m[2]))
    for m in messages:
        believe(G, *m)


def sleep(G):
    for u, v, kind, d in list(G.edges(keys=True, data=True)):
        if kind == "suspicion":
            d["weight"] *= 1 - DECAY  # exactly once per night
            if d["weight"] < PRUNE_AT:
                G.remove_edge(u, v, key=kind)


def price(G):
    """Townsfolk hoard when they doubt the guard, so grain gets dearer."""
    others = [n for n in NAMES if n != "guard"]
    return BASE_PRICE * (1 + 0.8 * sum(suspicion(G, n, "guard") for n in others) / len(others))


class World:
    """A town that can be advanced one day at a time."""

    def __init__(self, seed=7, bribe=True):
        self.rng = random.Random(seed)
        self.G = build(self.rng)
        self.G.graph["receipts"] = {}
        self.bribe, self.day = bribe, 0

    def step(self, on_day=None):
        G, self.day = self.G, self.day + 1
        if self.bribe and self.day == 2:
            r = Receipt("r001", 2, "player", "BRIBE", 20)
            G.graph["receipts"][r.receipt_id] = r
            for witness in ("clerk", "porter"):
                believe(G, witness, "guard", 0.9, r.receipt_id, 0, r.amount,
                        (("player", witness, 2, 0),))
        gossip(G, self.rng, self.day)
        beliefs = [d for _, _, k, d in G.edges(keys=True, data=True) if k == "suspicion"]
        row = (self.day, len(beliefs), max((d["hops"] for d in beliefs), default=0),
               max((d["amount"] for d in beliefs), default=0), price(G))
        if on_day:
            on_day(self.day, G)
        sleep(G)
        return row

    def post_notice(self):
        """Guildmaster vouches for the guard; trusting listeners doubt less."""
        for u, v, kind, d in self.G.edges(keys=True, data=True):
            if kind == "suspicion" and v == "guard" and u != "guildmaster":
                d["weight"] *= 1 - 0.5 * self.G[u]["guildmaster"]["trust"]["weight"]
        r = Receipt(f"n{self.day:03}", self.day, "guildmaster", "NOTICE", 0)
        self.G.graph["receipts"][r.receipt_id] = r


def run(seed=7, days=40, bribe=True, on_day=None):
    world = World(seed, bribe)
    return [world.step(on_day) for _ in range(days)]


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
