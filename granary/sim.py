"""Corrupt Granary simulation core. Needs networkx."""
import random
from dataclasses import dataclass

import networkx as nx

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
 