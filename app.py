import copy
import heapq
import json
import random
import re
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
    G.graph.setdefault("amounts", {})[(receipt_id, holder)] = amount
    old = suspicion(G, holder, subject)
    G.add_edge(holder, subject, key="suspicion",
               weight=old + (1 - old) * weight,  # stays within 0..1
               receipt=receipt_id, hops=hops, amount=amount, via=via)


HOMES = dict(zip(NAMES, ["gate", "gate", "granary", "granary", "tavern",
                         "granary", "tavern", "granary", "gate", "tavern"]))


EXTRA = ("miller priest fisher smith weaver carter butcher tanner potter shepherd "
         "cooper mason brewer herbalist beggar scribe tailor cobbler chandler midwife").split()
ALL_NAMES = NAMES + EXTRA
PLACES = ["tavern", "gate", "granary", "mill", "market", "chapel",
          "smithy", "bakery", "docks", "barracks"]

# (group, key, label, lowest, highest, default, step)
SETTINGS = [
    ("Town", "villagers", "Villagers", 10, 30, 24, 1),
    ("Town", "buildings", "Buildings", 3, 10, 8, 1),
    ("Gossip", "chatty", "Chattiness (x)", 0.0, 2.0, 1.0, 0.1),
    ("Gossip", "exaggerate", "Chance a sum grows", 0.0, 1.0, 0.3, 0.05),
    ("Gossip", "forget", "Daily forgetting", 0.0, 0.3, 0.08, 0.01),
    ("Gossip", "share", "Certainty needed to pass it on", 0.1, 0.9, 0.35, 0.05),
    ("Daily life", "routine", "Chance of being at their post", 0.0, 1.0, 0.7, 0.05),
    ("Daily life", "market", "Days between market days", 2, 14, 7, 1),
    ("Guard", "pressure", "Daily chance he targets a witness", 0.0, 1.0, 0.35, 0.05),
    ("Guard", "threat", "Chance a threat works", 0.0, 1.0, 0.6, 0.05),
    ("Guard", "cost", "Price of one payoff (silver)", 5, 50, 15, 5),
    ("Guard", "corrupt", "Daily chance sergeant takes money", 0.0, 0.3, 0.04, 0.01),
    ("Justice", "testify", "Chance a witness testifies when near", 0.0, 1.0, 0.5, 0.05),
    ("Justice", "proof", "Testimonies needed to arrest", 1, 2, 2, 1),
    ("Justice", "patience", "Days before the case is dropped", 3, 30, 12, 1),
    ("Economy", "hoard", "Hoarding strength", 0.0, 2.0, 0.8, 0.1),
    ("Economy", "anger", "Price that angers the public", 10.0, 20.0, 13.5, 0.5),
    ("Economy", "stock", "Starting grain (sacks)", 100, 1000, 500, 50),
    ("Economy", "theft", "Theft rate (x)", 0.0, 5.0, 1.0, 0.5),
    ("Economy", "delivery", "Sacks delivered each market day", 0, 100, 0, 5),
]
SETTINGS += [
    ("Your actions", "shield", "Chance protection stops a threat", 0.0, 1.0, 0.8, 0.05),
    ("Your actions", "reward", "Testimony boost from a reward", 0.0, 0.5, 0.3, 0.05),
    ("Your actions", "relief", "Sacks of grain you release", 0, 500, 150, 50),
    ("Your actions", "proof_power", "How convincing your evidence is", 0.0, 1.0, 0.9, 0.05),
    ("Your actions", "audit", "Chance an audit forces a case", 0.0, 1.0, 0.8, 0.05),
    ("Your actions", "smear", "How much a smear weakens belief", 0.0, 1.0, 0.5, 0.05),
]
P = {row[1]: row[5] for row in SETTINGS}
ACTIONS = ["Protect witnesses", "Reward testimony", "Show evidence to the sergeant",
           "Demand an audit", "Release grain", "Smear the witnesses", "Pay off the sergeant"]


# key: label. Each villager gets their own value from 0 to 1.
TRAITS = {"gossip": "Talkative", "skeptic": "Skeptical", "embellish": "Exaggerates",
          "courage": "Brave", "greed": "Greedy", "honesty": "Honest",
          "stay": "Keeps to their post", "drink": "Likes the tavern"}
WORDS = {"gossip": ("quiet", "chatty"), "skeptic": ("trusting", "doubtful"),
         "embellish": ("precise", "tells tall tales"), "courage": ("timid", "brave"),
         "greed": ("content", "greedy"), "honesty": ("evasive", "honest"),
         "stay": ("wanders", "stays at work"), "drink": ("stays sober", "loves the tavern")}
OVERRIDES = {}  # changes the player makes in the People tab


def personalities(G, seed):
    rng, spots = random.Random(seed + 999), PLACES[:P["buildings"]]
    for i, n in enumerate(NAMES):
        node = G.nodes[n]
        for key in ("embellish", "courage", "greed", "honesty", "drink"):
            node[key] = round(rng.uniform(0.15, 0.85), 2)
        node["stay"] = round(rng.uniform(0.45, 0.95), 2)
        node["gossip"], node["skeptic"] = round(node["gossip"], 2), round(node["skeptic"], 2)
        node["home"] = HOMES.get(n, spots[i % len(spots)])
        node.update(OVERRIDES.get(n, {}))


def describe(node):
    words = [WORDS[k][node[k] > 0.5] for k in TRAITS if abs(node[k] - 0.5) > 0.18]
    return ", ".join(words[:4] or ["even-tempered"]) + f". Usually at the {node['home']}."


def gossip(G, rng, day):
    spots = PLACES[:P["buildings"]]
    # most days people are at their post; the sergeant patrols more
    market = day % P["market"] == 0  # market day draws people to the tavern square
    places = {}
    for n in NAMES:
        node = G.nodes[n]
        stay = node["stay"] * P["routine"] / 0.7 * (0.6 if n == "sergeant" else 1)
        if market and rng.random() < 0.6 or rng.random() < 0.25 * node["drink"]:
            places[n] = "tavern"
        else:
            places[n] = node["home"] if rng.random() < stay else rng.choice(spots)
    G.graph["places"] = places
    messages = []  # collected first, so a rumor moves at most one hop a day
    for speaker, subject, kind, d in G.edges(keys=True, data=True):
        if kind != "suspicion" or d["weight"] < SHARE_AT:
            continue
        for listener in NAMES:
            if listener == speaker or places[listener] != places[speaker]:
                continue
            if rng.random() > G.nodes[speaker]["gossip"] * P["chatty"]:
                continue
            trust = G[listener][speaker]["trust"]["weight"]
            weight = d["weight"] * (1 - 0.4 * G.nodes[listener]["skeptic"]) * (0.7 + 0.3 * trust)
            amount = d["amount"]
            if rng.random() < P["exaggerate"] * 2 * G.nodes[speaker]["embellish"]:  # mutation: the sum grows in the telling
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
    return BASE_PRICE * (1 + P["hoard"] * sum(suspicion(G, n, "guard") for n in others) / len(others))


class World:
    """A town that can be advanced one day at a time."""

    def __init__(self, seed=7, bribe=True, amount=20):
        self.rng = random.Random(seed)
        self.G = build(self.rng)
        self.G.graph["receipts"] = {}
        personalities(self.G, seed)
        self.bribe, self.day, self.amount = bribe and amount > 0, 0, amount
        self.case, self.opened, self.stock, self.cash = "none", 0, P["stock"], 10 + amount
        self.testimony, self.silenced, self.events = set(), set(), []
        self.pending, self.guarded, self.boost = [], False, 0.0

    def step(self, on_day=None):
        G, self.day = self.G, self.day + 1
        if self.bribe and self.day == 2:
            r = Receipt("r001", 2, "player", "BRIBE", self.amount)
            G.graph["receipts"][r.receipt_id] = r
            for witness in ("clerk", "porter"):
                believe(G, witness, "guard", min(0.95, 0.5 + self.amount / 50), r.receipt_id, 0, r.amount,
                        (("player", witness, 2, 0),))
        gossip(G, self.rng, self.day)
        self.institutions()
        beliefs = [d for _, _, k, d in G.edges(keys=True, data=True) if k == "suspicion"]
        row = (self.day, len(beliefs), max((d["hops"] for d in beliefs), default=0),
               max((d["amount"] for d in beliefs), default=0), price(G))
        if on_day:
            on_day(self.day, G)
        sleep(G)
        return row

    def log(self, actor, action, text):
        rid = f"e{len(self.G.graph['receipts']):03}"
        self.G.graph["receipts"][rid] = Receipt(rid, self.day, actor, action, 0)
        self.events.append(text)

    def institutions(self):
        """Sergeant and guard act on what they know; grain moves as a result."""
        G, rng, self.events, self.pending = self.G, self.rng, self.pending, []
        # dear grain makes people complain, so the sergeant acts on weaker suspicion
        angry = price(G) * (1 + (P["stock"] - self.stock) / P["stock"]) >= P["anger"]
        if self.case == "none" and suspicion(G, "sergeant", "guard") >= (0.2 if angry else SHARE_AT):
            self.case, self.opened = "open", self.day
            self.log("sergeant", "INVESTIGATE", "The sergeant opens an investigation.")
        elif self.case == "open":
            places = G.graph["places"]
            free = [w for w in ("clerk", "porter") if w not in self.silenced]
            for w in free:
                if w not in self.testimony and places[w] == places["sergeant"] and rng.random() < P["testify"] * 2 * G.nodes[w]["honesty"] + self.boost:
                    self.testimony.add(w)
                    self.log(w, "TESTIFY", f"The {w} testifies.")
            targets = [w for w in free if w not in self.testimony]
            if (targets and rng.random() < P["pressure"]
                    and not (self.guarded and rng.random() < P["shield"])):
                w = rng.choice(targets)
                if self.cash >= P["cost"] and rng.random() < G.nodes[w]["greed"]:
                    self.cash -= P["cost"]
                    self.silenced.add(w)
                    G.nodes[w]["gossip"] = 0
                    self.log("guard", "PAY_OFF", f"The guard pays the {w} to stay silent.")
                elif rng.random() < P["threat"] * 2 * (1 - G.nodes[w]["courage"]):
                    self.silenced.add(w)
                    G.nodes[w]["gossip"] = 0
                    self.log("guard", "THREATEN", f"The guard threatens the {w}, who goes quiet.")
                else:
                    self.testimony.add(w)
                    self.log("guard", "THREAT_FAILED", f"A threat backfires: the {w} goes to the sergeant.")
            if len(self.testimony) >= P["proof"]:
                self.case = "arrested"
                self.log("sergeant", "ARREST", "The guard is arrested.")
            elif self.cash >= P["cost"] and rng.random() < P["corrupt"] * 2 * G.nodes["sergeant"]["greed"]:
                self.case = "buried"
                self.log("guard", "BURY", "The guard pays the sergeant. The case is buried.")
            elif self.day - self.opened >= P["patience"]:
                self.case = "dropped"
                self.log("sergeant", "DROP", "Not enough proof. The case is dropped.")
        # sacks lost today depend on who is watching the granary
        lost = {"none": 4, "open": 1, "arrested": 0, "buried": 9, "dropped": 6}[self.case]
        lost = round(lost * P["theft"]) if self.bribe else 0
        if self.day % P["market"] == 0:
            self.stock = min(P["stock"], self.stock + P["delivery"])
        self.stock = max(0, self.stock - lost)

    def act(self, name):
        """One player action. It changes the town's state, never the outcome directly."""
        if name == "Protect witnesses":
            self.guarded = True
        elif name == "Reward testimony":
            self.boost = P["reward"]
        elif name == "Release grain":
            self.stock = min(P["stock"], self.stock + P["relief"])
        elif name == "Show evidence to the sergeant":
            believe(self.G, "sergeant", "guard", P["proof_power"], f"p{self.day:03}", 0,
                    self.amount, (("player", "sergeant", self.day, 0),))
            self.G.graph["receipts"][f"p{self.day:03}"] = Receipt(
                f"p{self.day:03}", self.day, "player", "EVIDENCE", self.amount)
        elif name == "Demand an audit":
            if self.case == "none" and self.rng.random() < P["audit"]:
                self.case, self.opened = "open", self.day + 1
        elif name == "Smear the witnesses":
            for _, _, kind, d in self.G.edges(keys=True, data=True):
                if kind == "suspicion":
                    d["weight"] *= 1 - P["smear"]
        elif name == "Pay off the sergeant":
            if self.case in ("none", "open"):
                self.case = "buried"
        self.pending.append(f"You act: {name.lower()}.")

    def post_notice(self):
        """Guildmaster vouches for the guard; trusting listeners doubt less."""
        for u, v, kind, d in self.G.edges(keys=True, data=True):
            if kind == "suspicion" and v == "guard" and u != "guildmaster":
                d["weight"] *= 1 - 0.5 * self.G[u]["guildmaster"]["trust"]["weight"]
                d["disputed"] = True
        r = Receipt(f"n{self.day:03}", self.day, "guildmaster", "NOTICE", 0)
        self.G.graph["receipts"][r.receipt_id] = r


def run(seed=7, days=40, bribe=True, on_day=None):
    world = World(seed, bribe)
    return [world.step(on_day) for _ in range(days)]


ICONS = ["💂", "🎖️", "📜", "💰", "🗡️", "🥖", "🍺", "📦", "🌾", "👵"]

PAGE = """<style>
@import url('https://fonts.googleapis.com/css2?family=IM+Fell+English&family=MedievalSharp&display=swap');
body{margin:0;font-family:'IM Fell English',Georgia,serif;background:#efe0bd;color:#3b2a18;text-align:center;padding:6px}
#head,svg text{font-family:'MedievalSharp',Georgia,serif}
svg{width:100%;max-width:420px}
.p{transition:transform 1.2s ease-in-out} .p circle{transition:fill .8s 1.2s}
#say{min-height:58px;font-size:15px;padding:4px 8px} #trail{margin:4px 10px;font-size:14px;text-align:left} .bad{background:#f3b0a0;border-radius:4px;font-weight:bold} #lie{font-size:14px;margin:4px}
#talk{min-height:48px;margin:4px 10px;padding:8px;background:#f8edd0;border:3px double #6b4a26;border-radius:14px;font-size:15px}
.p{cursor:pointer}
@keyframes bob{50%{translate:0 -4px}} .walk>*{animation:bob .3s ease-in-out 4}
body{border-radius:18px} #say{background:#e4d0a2;border-radius:12px;margin:6px 0}
svg{border-radius:10px;border:5px ridge #7a5a32;box-sizing:border-box} button{border-radius:6px;border:2px solid #6b4a26;background:#8b2f1f;color:#f8edd0} input{accent-color:#8b2f1f}
button{font-size:18px;padding:6px 16px}
</style>
<div><b id="head"></b></div><div id="say"></div>
<div id="talk">Tap a villager or a building.</div>
<div><button id="lie">🔍 Show me the lie</button></div><div id="trail"></div>
<svg id="map" viewBox="0 0 400 400">
</svg>
<div><button id="play">⏸</button> <button id="speed">1×</button> <input id="day" type="range" min="1" style="width:50%"></div>
<script>
const D = __DATA__, NS = "http://www.w3.org/2000/svg", map = document.getElementById("map");
const spots = {};
D.places.forEach((p,i)=>spots[p] = [100+200*(i%2), 70+190*Math.floor(i/2), ""]);
const H = 190*Math.ceil(D.places.length/2)+20;
map.setAttribute("viewBox", `0 0 400 ${H}`);
function el(tag, attrs, text, parent=map){
  const e = document.createElementNS(NS, tag);
  for (const k in attrs) e.setAttribute(k, attrs[k]);
  if (text) e.textContent = text;
  return parent.appendChild(e);
}
function box(x,y,w,h,fill,extra={}){ return el("rect",{x,y,width:w,height:h,fill,...extra}); }
function tree(x,y){ box(x-2,y,4,12,"#7a5230"); el("circle",{cx:x,cy:y-4,r:12,fill:"#4f8a3c"}); el("circle",{cx:x-5,cy:y-9,r:7,fill:"#66a34c"}); }
const defs = el("defs",{});
const grass = el("radialGradient",{id:"grass",r:"75%"},"",defs);
el("stop",{offset:"0","stop-color":"#a9b96f"},"",grass); el("stop",{offset:"1","stop-color":"#5f7440"},"",grass);
box(0,0,400,H,"url(#grass)",{rx:18});
const rnd = i => (Math.sin(i*99.7)*43758.5) % 1;
for (let i=0;i<260;i++){ const x=Math.abs(rnd(i))*390+5, y=Math.abs(rnd(i+500))*(H-12)+6;
  el("path",{d:`M${x} ${y}l2 -5l2 5`,stroke:"#5d8a45",fill:"none",opacity:.6}); }
for (let i=0;i<50;i++) el("circle",{cx:Math.abs(rnd(i+900))*390+5,cy:Math.abs(rnd(i+1300))*(H-12)+6,r:1.8,fill:["#fff","#ffd93d","#f49ac1"][i%3]});
const road = `M200 0 C170 ${H*.3} 230 ${H*.6} 200 ${H}`;
el("path",{d:road,fill:"none",stroke:"#a9895c","stroke-width":30});
el("path",{d:road,fill:"none",stroke:"#b7a382","stroke-width":24});
el("path",{d:road,fill:"none",stroke:"#8d7a5c","stroke-width":20,"stroke-dasharray":"3 5",opacity:.6});
D.places.forEach(p=>{ const [x,y]=spots[p]; el("path",{d:`M${x} ${y+4}Q${(x+200)/2} ${y+22} 200 ${y+10}`,fill:"none",stroke:"#d8bd8b","stroke-width":11,"stroke-linecap":"round"}); });
for (let y=30;y<H;y+=95){ tree(16,y); tree(384,y+40); }
for (const [name,[x,y]] of Object.entries(spots)){
  const stone = ["gate","chapel","barracks","smithy"].includes(name);
  const wall = stone ? "#9d978a" : "#e2cf9f";
  el("ellipse",{cx:x+8,cy:y+8,rx:48,ry:9,fill:"#0004"});
  box(x-34,y-28,68,34,wall,{stroke:"#3f2c1a","stroke-width":1.5});
  if (stone) for (let r=0;r<4;r++){ el("path",{d:`M${x-34} ${y-20+r*8}h68`,stroke:"#0003"});
    for (let c=0;c<5;c++) el("path",{d:`M${x-28+c*14+(r%2)*7} ${y-28+r*8}v8`,stroke:"#0003"}); }
  else el("path",{d:`M${x-34} ${y-12}h68M${x-20} ${y-28}v34M${x+20} ${y-28}v34M${x-34} ${y+6}L${x-20} ${y-12}M${x+34} ${y+6}L${x+20} ${y-12}`,stroke:"#5a3d22","stroke-width":3,fill:"none"});
  if (name=="gate"){ for (const t of [-44,26]){ box(x+t,y-48,18,54,"#8f897c",{stroke:"#3f2c1a"});
      el("path",{d:`M${x+t-3} ${y-48}L${x+t+9} ${y-66}L${x+t+21} ${y-48}Z`,fill:"#7d2a1c"}); }
    for (let i=0;i<4;i++) box(x-24+i*13,y-36,8,9,"#8f897c",{stroke:"#3f2c1a"}); }
  else { const thatch = !stone && name!="market";
    el("path",{d:`M${x-44} ${y-25}L${x} ${y-55}L${x+44} ${y-25}Z`,fill:thatch?"#b8903f":"#5b4a45",stroke:"#3f2c1a","stroke-width":1.5});
    for (let i=-30;i<=30;i+=10) el("path",{d:`M${x} ${y-52}L${x+i} ${y-27}`,stroke:thatch?"#7d5f22":"#2f2522",opacity:.6}); }
  el("path",{d:`M${x-9} ${y+6}V${y-10}Q${x} ${y-22} ${x+9} ${y-10}V${y+6}Z`,fill:"#4a3222"});
  if (name!="gate") [-28,18].forEach(dx=>{ box(x+dx,y-9,10,11,"#f2b84b",{stroke:"#3f2c1a"}); el("path",{d:`M${x+dx+5} ${y-9}v11M${x+dx} ${y-3}h10`,stroke:"#3f2c1a"}); });
  else [-22,22].forEach(dx=>{ box(x+dx-1,y-16,3,12,"#4a3222");
    el("ellipse",{cx:x+dx,cy:y-20,rx:3,ry:5,fill:"#ff9d2e"}).animate([{opacity:1},{opacity:.4},{opacity:.9}],{duration:600,iterations:Infinity}); });
  if (name=="mill") ["M-20 -20L20 20","M20 -20L-20 20"].forEach(d=>el("path",{d,stroke:"#5a4030","stroke-width":4,transform:`translate(${x} ${y-38})`}));
  if (name=="chapel") el("path",{d:`M${x} ${y-66}V${y-46}M${x-7} ${y-60}H${x+7}`,stroke:"#5a4030","stroke-width":3});
  if (name=="smithy"||name=="bakery") box(x+18,y-56,9,18,"#6b4f3f");
  if (name=="docks") box(x-50,y+4,100,6,"#4a90c2");
  if (name=="barracks") el("path",{d:`M${x} ${y-50}V${y-68}h16v9h-16`,fill:"#c0392b",stroke:"#5a4030"});
  if (name=="market") for (let i=0;i<6;i++) box(x-42+i*14,y-32,14,9,i%2?"#fff":"#c0392b");
  if (name=="tavern"||name=="bakery"||name=="smithy") for (let i=0;i<3;i++){
    const puff = el("circle",{cx:x+22,cy:y-58,r:4,fill:"#fff",opacity:0});
    puff.animate([{transform:"translate(0px,0px)",opacity:.8},{transform:"translate(10px,-22px)",opacity:0}],{duration:2400,delay:i*800,iterations:Infinity});
  }
  box(x-44,y-60,88,70,"transparent",{style:"cursor:pointer"}).onclick = ()=>visit(name);
  box(x-44,y+8,88,14,"#f0dfb4",{stroke:"#6b4a26",rx:3});
  el("text",{x,y:y+19,"font-size":11,"font-weight":"bold","text-anchor":"middle"},({tavern:"The Tavern",gate:"Town Gate",granary:"Granary",mill:"The Mill",market:"Market Cross",chapel:"Chapel",smithy:"The Forge",bakery:"Bakehouse",docks:"River Docks",barracks:"Watch House"})[name]);
}
const coats = ["#2f4f8f","#2f4f8f","#777","#b8860b","#6a3d7a","#c96f3b","#8a2f2f","#5d6d3f","#4d7a3a","#555"];
const people = {};
D.names.forEach((n,i)=>{
  const g = el("g",{class:"p"});
  el("ellipse",{cy:17,rx:13,ry:3,fill:"#0003"},"",g);
  el("path",{d:"M-11 17Q-11 -1 0 -1Q11 -1 11 17Z",fill:coats[i%10]},"",g);
  const c = el("circle",{cy:-8,r:9,fill:"#fff",stroke:n=="guard"?"#ffd700":"#333","stroke-width":n=="guard"?3:1},"",g);
  el("circle",{cx:-3,cy:-9,r:1.2,fill:"#222"},"",g); el("circle",{cx:3,cy:-9,r:1.2,fill:"#222"},"",g);
  if (i < 10) el("text",{x:11,y:6,"font-size":11},D.icons[i],g);
  el("text",{y:i%2?31:25,"font-size":7.5,"font-weight":"bold","text-anchor":"middle"},n,g);
  g.onclick = ()=>{ playing = false; tick(); speak(n); };
  people[n] = {g,c};
});
let now = 0, playing = true, timer, waits = [];
const slider = document.getElementById("day"), button = document.getElementById("play");
slider.max = D.frames.length;
function speak(n){
  audit(n);
  document.getElementById("talk").textContent = `${D.icons[D.names.indexOf(n)]} ${n}: “${D.frames[now].lines[n]}”`;
  const small = document.createElement("small"); small.style.display = "block"; small.textContent = D.about[n];
  document.getElementById("talk").appendChild(small);
}
const dusk = box(0,0,400,H,"#1b2350",{opacity:0,"pointer-events":"none",rx:16});
function audit(n){
  const f = D.frames[now], k = f.know[n], out = document.getElementById("trail");
  out.textContent = "";
  if (!k) return;
  const add = (text, bad) => { const p = document.createElement("div"); p.textContent = text; if (bad) p.className = "bad"; out.appendChild(p); };
  add(`Ledger ${k.receipt}: ${k.truth} silver (the true sum)`);
  let last = k.truth;
  f.chains[n].forEach(([a,b,day,sum])=>{
    add(`Day ${day}: ${a} → ${b}: ${sum} silver` + (sum!=last ? `  ⚠️ changed from ${last}` : ""), sum!=last);
    last = sum;
  });
}
document.getElementById("lie").onclick = ()=>{
  playing = false; tick();
  const liars = Object.entries(D.frames[now].know).filter(([n,k])=>k.amount!=k.truth)
    .sort((a,b)=>b[1].amount-a[1].amount || b[1].hops-a[1].hops);
  if (liars.length) speak(liars[0][0]);
  else document.getElementById("trail").textContent = "No inflated story on this day. Try a later day.";
};
function visit(place){
  const here = D.names.filter(n=>D.frames[now].places[n]==place);
  playing = false; tick();
  document.getElementById("talk").textContent = `${place}: ` + (here.length ? here.join(", ") : "nobody is here today");
}
function show(i){
  map.appendChild(dusk);
  dusk.animate([{opacity:0},{opacity:0,offset:.7},{opacity:.3}],{duration:3400,fill:"forwards"});
  now = i; slider.value = i+1;
  waits.forEach(clearTimeout); waits = [];
  document.getElementById("trail").textContent = "";
  map.querySelectorAll(".msg").forEach(e=>e.remove());
  const f = D.frames[i], at = {}, count = {};
  D.names.forEach(n=>{
    const s = f.places[n], k = count[s] = (count[s]||0), [x,y] = spots[s];
    count[s]++;
    at[n] = [x-75+30*(k%6), y+40+34*Math.floor(k/6)];
    const g = people[n].g; g.classList.remove("walk");
    if (g.style.transform) requestAnimationFrame(()=>g.classList.add("walk"));
    people[n].g.style.transform = `translate(${at[n][0]}px,${at[n][1]}px)`;
    const fade = Math.round(255*(1-(f.heat[n]||0)));
    people[n].c.style.fill = `rgb(255,${fade},${fade})`;
  });
  f.tells.forEach(([a,b])=>waits.push(setTimeout(()=>{
    const m = el("text",{class:"msg","font-size":20,"text-anchor":"middle"},"💬");
    const from = at[a]||at[b], to = at[b];
    m.animate([{transform:`translate(${from[0]}px,${from[1]-16}px)`},
               {transform:`translate(${to[0]}px,${to[1]-16}px)`}],{duration:1100,fill:"forwards",easing:"ease-in-out"});
  },1300)));
  if (f.tells.length) speak(f.tells[0][0]);
  else document.getElementById("talk").textContent = "Tap a villager or a building.";
  document.getElementById("head").textContent = `Day ${i+1}${(i+1)%D.market==0?" · MARKET DAY":""} · ${f.believers} suspect the guard · case ${f.case=="none"?"not opened":f.case}`;
  document.getElementById("say").textContent = f.say;
}
function tick(){
  clearInterval(timer);
  button.textContent = playing ? "⏸" : "▶";
  if (playing) timer = setInterval(()=>{
    if (now < D.frames.length-1) show(now+1); else { playing = false; tick(); }
  }, 3500/rate);
}
let rate = 1;
const speed = document.getElementById("speed");
speed.onclick = ()=>{ rate = rate==4 ? 1 : rate*2; speed.textContent = rate+"×"; tick(); };
button.onclick = ()=>{ if (!playing && now == D.frames.length-1) show(0); playing = !playing; tick(); };
slider.oninput = ()=>{ playing = false; tick(); show(slider.value-1); };
show(0); tick();
</script>"""


def line(G, n):
    """What a villager says, built only from what they know."""
    if n == "guard":
        doubted = any(k == "suspicion" for _, _, k in G.edges(keys=True))
        return "Why is everyone looking at me?" if doubted else "All quiet at my post."
    d = G.get_edge_data(n, "guard", key="suspicion")
    if not d:
        return "That old story? I've let it go." if G.nodes[n]["heard"] else "Nothing to report."
    if d["hops"] == 0:
        text = f"I saw it myself. {d['amount']} silver went into the guard's hand."
    else:
        text = f"The {d['via'][-1][0]} told me the guard took {d['amount']} silver."
    if d.get("disputed"):
        text += " The guildmaster denies it, though."
    return text if d["weight"] >= SHARE_AT else "Maybe it's nothing now, but... " + text


def cost(world):
    return price(world.G) * (1 + (P["stock"] - world.stock) / P["stock"])


def simulate(seed, days, notice_day, amount, actions=()):
    world, frames = World(seed, amount=amount), []

    def snapshot(day, G):
        heat, tells = {}, []
        for u, v, kind, d in G.edges(keys=True, data=True):
            if kind == "suspicion":
                heat[u] = d["weight"]
                teller, listener, told, _ = d["via"][-1]
                if told == day and teller != "player":
                    tells.append((teller, listener))
        if world.events:
            say = " ".join(world.events)
        elif day == notice_day:
            say = "The guildmaster vouches for the guard. Some doubts ease."
        elif day == 2 and amount:
            say = "You bribe the guard. The clerk and the porter see it."
        elif tells:
            say = "Gossip: " + ", ".join(f"{a} tells {b}" for a, b in tells)
        elif heat:
            say = "No new believers. Old suspicions slowly fade."
        else:
            say = "All quiet in the village."
        sums, ledger = G.graph.get("amounts", {}), G.graph["receipts"]
        know, chains = {}, {}
        for u, v, kind, d in G.edges(keys=True, data=True):
            if kind == "suspicion":
                rid = d["receipt"]
                know[u] = {"receipt": rid, "amount": d["amount"], "hops": d["hops"],
                           "truth": ledger[rid].amount}
                chains[u] = [[a, b, when, sums.get((rid, b))] for a, b, when, _ in d["via"]]
        frames.append({"know": know, "chains": chains, "receipts": list(ledger),
                       "places": G.graph["places"], "heat": heat, "tells": tells,
                       "say": say, "price": cost(world), "stock": world.stock, "case": world.case,
                       "believers": len(heat), "evidence": len(world.testimony),
                       "silenced": len(world.silenced), "opened": world.opened,
                       "claim": max((d["amount"] for _, _, k, d in G.edges(keys=True, data=True)
                                     if k == "suspicion"), default=0),
                       "lines": {n: line(G, n) for n in NAMES}})

    for day in range(1, days + 1):
        if day == notice_day:
            world.post_notice()
        for when, name in actions:
            if when == day:
                world.act(name)
        world.step(snapshot)
    return frames


def ending(frames):
    return {"none": "Never investigated", "open": "Still investigating", "arrested": "Guard arrested",
            "buried": "Case bought off", "dropped": "Case dropped"}[frames[-1]["case"]]


st.markdown("""<style>
.block-container{max-width:720px;padding-top:2.5rem}
.stButton button{border-radius:999px;padding:.5rem 1.2rem;font-weight:600;width:100%}
button[data-baseweb="tab"]{font-size:1rem;padding:.6rem .7rem}
</style>""", unsafe_allow_html=True)
st.title("🏰 The Corrupt Granary")
st.caption("Bribe a guard, then watch the village decide what to do about it.")
tab_lab, tab_village, tab_people, tab_predict, tab_talk, tab_setup, tab_about = st.tabs(
    ["🧪 Lab", "🏘️ Village", "🧑 People", "🔮 Predict", "💬 Talk", "⚙️ Setup", "ℹ️ About"])
with tab_village:
    village_box, act_box = st.container(), st.container(border=True)
with tab_about:
    st.markdown("""
**Purpose**

To test whether a few simple rules can create a believable chain of consequences from one act of corruption. You bribe a guard, two people see it, and the village takes it from there. Every belief can be traced back to who said what.

**What it shows in this model**
- **Small acts travel.** A private bribe can raise the price of grain for everyone.
- **Truth is not enough.** The bribe really happened, yet the guard may still escape.
- **Witnesses matter.** Paying or threatening them can stall a case.
- **Stories drift.** The claimed sum can grow with each retelling.

**Why it matters**
- **For games:** characters could react to what they know, so choices have lasting effects.
- **For learning:** it can start discussion about rumors, accountability and witness protection.
- **For AI design:** rules decide what happens, while AI only gives characters a voice.

**Risks and limits**

Tools like this could be used to rehearse how to spread rumors or pressure witnesses, and tidy results can look more certain than they are. This is a toy: the rules and odds were chosen by hand. It does not predict real people and should not guide real decisions.

**How to watch:** gold ring = guard, redder = more suspicious, 💬 = gossip. Tap a villager to hear them.
""")
with tab_setup:
    seed = int(st.number_input("Seed", min_value=0, value=7, step=1))
    days = st.slider("Days", 10, 60, 35)
    notice_day = st.slider("Guildmaster's notice on day (0 = never)", 0, days, 0)
    amount = st.slider("Your bribe (silver)", 0, 40, 20, step=10)
    with st.expander("⚙️ Advanced settings"):
        if st.button("Reset to defaults"):
            for row in SETTINGS:
                st.session_state.pop("p_" + row[1], None)
        group = None
        for section, name, label, low, high, default, step in SETTINGS:
            if section != group:
                group = section
                st.markdown(f"**{section}**")
            P[name] = st.slider(label, low, high, default, step, key="p_" + name)
NAMES[:] = ALL_NAMES[:P["villagers"]]
DECAY, SHARE_AT = P["forget"], P["share"]
with act_box:
    st.subheader("🎮 Your move")
    moves = st.session_state.setdefault("moves", [])
    choice = st.selectbox("Action", ACTIONS)
    when = st.slider("On day", 2, days, min(5, days))
    left, right = st.columns(2)
    if left.button("Do it"):
        moves.append((when, choice))
    if right.button("Undo all"):
        moves.clear()
    for d, name in moves:
        st.write(f"Day {d}: {name}")
actions = tuple(moves)

with tab_people:
    saved = st.session_state.setdefault("traits", {})
    OVERRIDES.clear()
    person = st.selectbox("Choose a villager", NAMES, key="person")
    OVERRIDES.update({n: v for n, v in saved.items() if n != person})
    natural = World(seed, amount=amount).G.nodes[person]
    version = st.session_state.setdefault("version", 0)
    current = {**natural, **saved.get(person, {})}
    tag = f"{seed}-{person}-{version}"
    edited = {k: st.slider(label, 0.0, 1.0, float(current[k]), 0.01, key=f"{k}-{tag}")
              for k, label in TRAITS.items()}
    spots = PLACES[:P["buildings"]]
    edited["home"] = st.selectbox("Usual place", spots, index=spots.index(current["home"])
                                  if current["home"] in spots else 0, key=f"home-{tag}")
    changes = {k: v for k, v in edited.items() if v != natural[k]}
    if changes:
        saved[person] = changes
    else:
        saved.pop(person, None)
    if st.button("Restore everyone"):
        saved.clear()
        st.session_state["version"] += 1
        st.rerun()
    OVERRIDES.clear()
    OVERRIDES.update(saved)
    nodes = World(seed, amount=amount).G.nodes
    st.info(f"**{person}**: {describe(nodes[person])}")
    ABOUT = {n: describe(nodes[n]) for n in NAMES}
frames = simulate(seed, days, notice_day, amount, actions)
with village_box:
    st.subheader(f"Ending: {ending(frames)}")
    st.caption(f"Grain left in the granary: {frames[-1]['stock']} of {P['stock']} sacks")
    data = json.dumps({"about": ABOUT, "market": P["market"], "places": PLACES[:P["buildings"]], "names": NAMES, "icons": ICONS + ["🧑"] * len(EXTRA), "frames": frames})
    st.iframe(PAGE.replace("__DATA__", data), height=520 + int(1.05 * (190 * ((P["buildings"] + 1) // 2) + 20)))
with tab_predict:
    def forecast(start, actions, runs=100):
        """Freeze this town on a given day, then play out many possible futures."""
        world, peak = World(seed, amount=amount), 0
        def count(G):
            return len({u for u, _, k in G.edges(keys=True) if k == "suspicion"})
        def advance_one(town, day):
            if day == notice_day:
                town.post_notice()
            for when, name in actions:
                if when == day:
                    town.act(name)
            seen = []
            town.step(lambda _, G: seen.append(count(G)))
            return seen[0]
        for day in range(1, start + 1):
            peak = max(peak, advance_one(world, day))
        results = []
        for k in range(runs):
            town, high = copy.deepcopy(world), peak
            town.rng = random.Random(1000 + k)
            for day in range(start + 1, days + 1):
                high = max(high, advance_one(town, day))
            results.append({"ending": ending([{"case": town.case}]), "opened": town.opened,
                            "silenced": len(town.silenced), "evidence": len(town.testimony),
                            "peak": high, "grain": town.stock, "price": cost(town)})
        return results


    st.subheader("⚖️ Same town, three histories")
    event = st.slider("Intervene on day", 2, days, min(6, days))
    histories = {
        "No notice": simulate(seed, days, 0, amount),
        "Guildmaster notice": simulate(seed, days, event, amount),
        "Sergeant paid off": simulate(seed, days, 0, amount, ((event, "Pay off the sergeant"),)),
    }
    measure = st.selectbox("Compare", ["Suspicious villagers", "Grain left", "Grain price"])
    field = {"Suspicious villagers": "believers", "Grain left": "stock", "Grain price": "price"}[measure]
    st.line_chart({name: [f[field] for f in run] for name, run in histories.items()})
    st.table([{"History": name, "Ending": ending(run), "Grain left": run[-1]["stock"],
               "Most suspects": max(f["believers"] for f in run)} for name, run in histories.items()])
    st.caption("Same seed and cast. After day "
               f"{event} the dice can fall differently, so one town is an example, not proof.")

    st.subheader("🔮 Prediction")
    start = st.slider("Predict from day", 1, days - 1, 1)


    def summary(results):
        def share(test):
            return round(100 * sum(map(test, results)) / len(results))

        def middle(key):
            return round(sorted(r[key] for r in results)[len(results) // 2])

        rows = {f"{name} %": share(lambda r: r["ending"] == name) for name in
                ("Guard arrested", "Case bought off", "Case dropped", "Never investigated")}
        rows.update({"Investigation opens %": share(lambda r: r["opened"] > 0),
                     "A witness is silenced %": share(lambda r: r["silenced"] > 0),
                     "Peak suspects": middle("peak"), "Grain left": middle("grain"),
                     "Grain price": middle("price")})
        return rows


    before = summary(forecast(start, ()))
    after = summary(forecast(start, actions)) if actions else before
    st.table([{"Prediction": k, "Without you": before[k], "With you": after[k],
               "Change": f"{after[k] - before[k]:+d}"} for k in before])
    st.caption("100 possible futures each. Changes of a few points can be chance.")

    st.subheader("Trends")
    CHARTS = {"Suspicious villagers": "believers", "Testimonies": "evidence",
              "Silenced witnesses": "silenced", "Largest claimed bribe": "claim",
              "Grain left": "stock", "Grain price": "price"}
    shown = st.selectbox("Show", list(CHARTS))
    st.line_chart({shown: [f[CHARTS[shown]] for f in frames]})

    if st.button("Compare 200 towns with these choices"):
        tally = {}
        for other in range(200):
            result = ending(simulate(other, days, notice_day, amount, actions))
            tally[result] = tally.get(result, 0) + 1
        st.bar_chart(tally, horizontal=True)
        st.write(tally)
with tab_talk:
    st.subheader("Question a villager (AI)")
    who = st.selectbox("Villager", NAMES)
    day = st.slider("On day", 1, days, min(5, days))
    frame = frames[day - 1]
    key = f"chat-{actions}-{seed}-{amount}-{notice_day}-{day}-{who}-{list(P.values())}-{OVERRIDES}"
    chat = st.session_state.setdefault(key, [])
    for message in chat:
        st.chat_message(message["role"]).write(message["content"])

    question = st.chat_input(f"Ask the {who} something")
    def gate(claim, frame, who):
        """Plain code, no AI: return the reasons an answer must be rejected."""
        known = frame["know"].get(who)
        say = str(claim.get("say", ""))
        rid, amount = claim.get("receipt_id"), claim.get("amount")
        reasons = []
        if rid and rid not in frame["receipts"]:
            reasons.append(f"cites receipt {rid}, which does not exist")
        elif rid and (not known or rid != known["receipt"]):
            reasons.append(f"cites {rid}, which the {who} does not hold")
        allowed = {str(known["amount"])} if known else set()
        if amount not in (None, 0) and str(amount) not in allowed:
            reasons.append(f"claims {amount} silver, not what the {who} heard")
        extra = set(re.findall(r"\d+", say)) - allowed - {str(day)}
        if extra:
            reasons.append(f"mentions unsupported numbers: {', '.join(sorted(extra))}")
        if claim.get("saw_it") and (not known or known["hops"] > 0):
            reasons.append("claims to be an eyewitness but is not")
        if not say:
            reasons.append("no answer text")
        return reasons

    st.markdown("**🛡️ Gate**")
    score = st.session_state.setdefault("gate", {"checked": 0, "rejected": 0})
    board = st.empty()
    if st.button("Test the gate with three fake answers"):
        fakes = [{"say": "Receipt r999 proves it.", "receipt_id": "r999"},
                 {"say": "He took 500 silver!", "amount": 500},
                 {"say": "I watched him take it.", "saw_it": True}]
        for fake in fakes:
            reasons = gate(fake, frame, who)
            st.write(f"“{fake['say']}” → " + ("❌ " + "; ".join(reasons) if reasons else "✅ passes"))
        st.caption(f"Hand-written tests against the {who} on day {day}, not AI output.")

    if question:
        st.chat_message("user").write(question)
        used = st.session_state.get("used", 0)
        if "GROQ_API_KEY" not in st.secrets:
            st.info("Add GROQ_API_KEY in the app's Secrets to turn this on.")
        elif used >= 20:
            st.warning("Question limit reached for this session.")
        else:
            import requests

            known = frame["know"].get(who)
            system = (
                f"You are the {who} in a small village. It is day {day}. "
                f"Your personality: {ABOUT[who]} "
                f"What you know about the guard: {frame['lines'][who]} "
                f"Your receipt id: {known['receipt'] if known else 'none'}. "
                'Reply only with JSON: {"say": "at most two sentences in character", '
                '"receipt_id": string or null, "amount": number or null, "saw_it": true or false}. '
                "Do not invent events or numbers."
            )
            try:
                reply = requests.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {st.secrets['GROQ_API_KEY']}"},
                    json={"model": "openai/gpt-oss-20b", "reasoning_effort": "low",
                          "max_completion_tokens": 1000,
                          "response_format": {"type": "json_object"},
                          "messages": [{"role": "system", "content": system}] + chat[-6:]
                                      + [{"role": "user", "content": question}]},
                    timeout=30,
                )
                st.session_state["used"] = used + 1
                if reply.status_code == 429:
                    st.warning("The free limit is used up for now. Try again later.")
                else:
                    reply.raise_for_status()
                    try:
                        claim = json.loads(reply.json()["choices"][0]["message"]["content"])
                        assert isinstance(claim, dict)
                    except (ValueError, TypeError, AssertionError):
                        claim = {}
                    reasons = gate(claim, frame, who)
                    score["checked"] += 1
                    if reasons:
                        score["rejected"] += 1
                        st.error("Gate rejected the AI answer: " + "; ".join(reasons))
                        answer = frame["lines"][who]
                    else:
                        answer = claim["say"]
                    chat += [{"role": "user", "content": question},
                             {"role": "assistant", "content": answer}]
                    st.chat_message("assistant").write(answer)
            except requests.RequestException as error:
                st.error(f"The AI call failed: {error}")
    rate = f"{100 * score['rejected'] / score['checked']:.0f}%" if score["checked"] else "no AI answers yet"
    board.write(f"AI answers checked: {score['checked']} · rejected: {score['rejected']} · rate: {rate}")
    st.caption("The gate checks receipts, sums and eyewitness claims. It cannot catch every invented detail in free text.")


def run_lab():
    SCENARIOS = ["Conflicting witnesses", "Retraction", "Forged relay"]
    # receipt: (subject, value, base weight)
    RECEIPTS = {"A": ("guard", "took", 0.9), "B": ("guard", "clean", 0.9)}


    def simulate(seed, scenario, n=24, loss=0.2, retract_at=8, trace=None):
        rng = random.Random(seed)
        links = {i: {(i - 1) % n, (i + 1) % n} for i in range(n)}
        for i in range(n):
            j = rng.randrange(n)
            if i != j:
                links[i].add(j)
                links[j].add(i)
        arrivals = {i: [] for i in range(n)}      # (receipt, value, hops, path)
        retracted, seen, queue, order = set(), set(), [], 0
        forger = rng.randrange(1, n)

        def send(when, sender, kind, receipt, value, path):
            nonlocal order
            for other in sorted(links[sender]):
                if other in path or (kind == "retract" and rng.random() < loss):
                    continue
                order += 1
                heapq.heappush(queue, (when + rng.randint(1, 3), order, other, kind,
                                       receipt, value, path + (sender,)))

        starts = {"A": 0}
        if scenario == "Conflicting witnesses":
            starts["B"] = n // 2
        for receipt, who in starts.items():
            value = RECEIPTS[receipt][1]
            arrivals[who].append((receipt, value, 0, (who,)))
            seen.add((who, receipt, value))
            send(0, who, "claim", receipt, value, ())
        if scenario == "Retraction":
            retracted.add(0)
            send(retract_at, 0, "retract", "A", None, ())
        while queue:
            when, _, who, kind, receipt, value, path = heapq.heappop(queue)
            if trace is not None:
                trace.append((when, path[-1], who, kind, receipt, value))
            if kind == "retract":
                if who not in retracted:
                    retracted.add(who)
                    send(when, who, kind, receipt, value, path)
                continue
            arrivals[who].append((receipt, value, len(path), path + (who,)))
            if (who, receipt, value) not in seen:
                seen.add((who, receipt, value))
                out = "clean" if scenario == "Forged relay" and who == forger else value
                send(when, who, "claim", receipt, out, path)
        if trace is not None:
            trace.append((None, forger))
        return arrivals, retracted


    def belief(items, is_retracted, naive=False, adjust=None):
        """naive: every arrival is fresh evidence. ledger: each receipt counts once."""
        adjust = adjust or {}
        evidence = []
        if naive:
            evidence = [(v, RECEIPTS[r][2] * 0.9 ** h) for r, v, h, _ in items]
        else:
            for receipt in RECEIPTS:
                mine = [(v, h) for r, v, h, _ in items if r == receipt]
                if not mine or (receipt == "A" and is_retracted):
                    continue
                if len({v for v, _ in mine}) > 1:      # two versions of one receipt: quarantine
                    continue
                weight = RECEIPTS[receipt][2] * 0.9 ** min(h for _, h in mine)
                evidence.append((mine[0][0], max(0, min(1, weight + adjust.get(receipt, 0)))))
        support = {}
        for value in ("took", "clean"):
            doubt = 1.0
            for v, w in evidence:
                if v == value:
                    doubt *= 1 - w
            support[value] = 1 - doubt
        strong = [v for v, s in support.items() if s >= 0.5]
        state = "contested" if len(strong) == 2 else strong[0] if strong else "unknown"
        return state, support


    def sweep(scenario, naive, runs=200, **options):
        tally = dict.fromkeys(["took", "clean", "contested", "unknown"], 0)
        total = 0
        for seed in range(runs):
            arrivals, retracted = simulate(seed, scenario, **options)
            for who, items in arrivals.items():
                tally[belief(items, who in retracted, naive)[0]] += 1
                total += 1
        return {k: round(100 * v / total) for k, v in tally.items()}


    def gate(proposal, items, used):
        """Accept only a label about a receipt and subject this agent actually holds."""
        if not isinstance(proposal, dict):
            return "not a structured proposal"
        receipt = proposal.get("receipt_id")
        if receipt not in RECEIPTS:
            return "receipt does not exist"
        if receipt not in {r for r, *_ in items}:
            return "agent does not hold that receipt"
        if proposal.get("subject") != RECEIPTS[receipt][0]:
            return "valid receipt attached to the wrong subject"
        if proposal.get("label") not in ("supports", "challenges"):
            return "no allowed label"
        if receipt in used:
            return "this receipt already changed this agent once"
        return None


    LAB_PAGE = (
        "<style>body{margin:0;font-family:Georgia,serif;background:#efe0bd;color:#3b2a18;text-align:center}"
        "svg{width:100%;max-width:420px}button{font-size:15px;margin:2px;padding:6px 10px;border-radius:6px;border:2px solid #6b4a26;background:#f8edd0}"
        "button.on{background:#8b2f1f;color:#f8edd0}#note{min-height:52px;font-size:13px;padding:4px}</style>"
        "<div><button id='naive'>Count every message</button><button id='ledger' class='on'>Ledger</button></div>"
        "<b id='head'></b><svg id='net' viewBox='0 0 400 400'></svg>"
        "<div><button id='play'>⏸</button> <input id='t' type='range' min='0' style='width:70%'></div><div id='note'></div>"
        "<script>const D=__DATA__,NS='http://www.w3.org/2000/svg',net=document.getElementById('net');"
        "const C={took:'#d9483b',clean:'#4f9d58',contested:'#8b56b5',unknown:'#c9c2b2'};"
        "function el(tag,a,text){const e=document.createElementNS(NS,tag);for(const k in a)e.setAttribute(k,a[k]);if(text!==undefined)e.textContent=text;return net.appendChild(e);}"
        "const N=D.n,pos=[...Array(N).keys()].map(i=>[200+175*Math.cos(2*Math.PI*i/N),200+175*Math.sin(2*Math.PI*i/N)]);"
        "D.links.forEach(([a,b])=>el('line',{x1:pos[a][0],y1:pos[a][1],x2:pos[b][0],y2:pos[b][1],stroke:'#6b4a2633'}));"
        "const r=Math.min(14,420/N);const nodes=pos.map(([x,y],i)=>{const c=el('circle',{cx:x,cy:y,r:r,fill:C.unknown,stroke:i===D.forger?'#000':'#6b4a26','stroke-width':i===D.forger?4:1});"
        "el('text',{x:x,y:y+3,'font-size':8,'text-anchor':'middle','pointer-events':'none'},i);c.onclick=()=>{note(i);};return c;});"
        "let now=0,policy='ledger',playing=true,picked=null;const slider=document.getElementById('t');slider.max=D.frames.length-1;"
        "function note(i){picked=i;document.getElementById('note').textContent='Agent '+i+' ('+D.frames[now][policy][i]+'): '+(D.frames[now].held[i].join(' · ')||'has heard nothing');}"
        "function show(t){now=t;slider.value=t;const f=D.frames[t];nodes.forEach((c,i)=>{c.style.transition='fill .5s';c.style.fill=C[f[policy][i]];});"
        "const count={};f[policy].forEach(s=>count[s]=(count[s]||0)+1);document.getElementById('head').textContent='Step '+t+' · '+Object.entries(count).map(([k,v])=>v+' '+k).join(' · ');"
        "net.querySelectorAll('.m').forEach(e=>e.remove());f.msgs.forEach(([a,b,kind,value])=>{const m=el('circle',{class:'m',r:4,fill:kind==='retract'?'#222':C[value]});"
        "m.animate([{transform:'translate('+pos[a][0]+'px,'+pos[a][1]+'px)'},{transform:'translate('+pos[b][0]+'px,'+pos[b][1]+'px)'}],{duration:900,fill:'forwards'});});"
        "if(picked!==null)note(picked);}"
        "const play=document.getElementById('play');let timer;function tick(){clearInterval(timer);play.textContent=playing?'⏸':'▶';"
        "if(playing)timer=setInterval(()=>{if(now<D.frames.length-1)show(now+1);else{playing=false;tick();}},1200);}"
        "play.onclick=()=>{if(!playing&&now===D.frames.length-1)show(0);playing=!playing;tick();};"
        "slider.oninput=()=>{playing=false;tick();show(+slider.value);};"
        "for(const p of ['naive','ledger'])document.getElementById(p).onclick=()=>{policy=p;document.getElementById('naive').className=p==='naive'?'on':'';document.getElementById('ledger').className=p==='ledger'?'on':'';show(now);};"
        "show(0);tick();</script>")


    def network(seed, scenario, n, loss):
        """Replay one run step by step for the animation."""
        trace = []
        arrivals, _ = simulate(seed, scenario, n=n, loss=loss, trace=trace)
        forger = trace.pop()[1]
        starts = {0} | ({n // 2} if scenario == "Conflicting witnesses" else set())
        last = max((e[0] for e in trace), default=0)
        if scenario == "Retraction":
            last = max(last, 9)
        frames = []
        for t in range(last + 1):
            frame = {"naive": [], "ledger": [], "held": [], "msgs": []}
            for who in range(n):
                count = (who in starts) + sum(1 for e in trace if e[3] == "claim" and e[2] == who and e[0] <= t)
                items = arrivals[who][:count]
                gone = scenario == "Retraction" and ((who == 0 and t >= 8) or any(
                    e[3] == "retract" and e[2] == who and e[0] <= t for e in trace))
                frame["naive"].append(belief(items, gone, naive=True)[0])
                frame["ledger"].append(belief(items, gone)[0])
                frame["held"].append([f"{r} says {v} ({h} hops)" for r, v, h, _ in items]
                                     + (["has the retraction"] if gone else []))
            frame["msgs"] = [(e[1], e[2], e[3], e[5]) for e in trace if e[0] == t]
            frames.append(frame)
        links = sorted({tuple(sorted((e[1], e[2]))) for e in trace})
        return {"n": n, "frames": frames, "links": links,
                "forger": forger if scenario == "Forged relay" else -1}


    st.subheader("Epistemic ledger lab")
    st.caption("A says the guard took silver. B says he is clean. Who ends up believing what?")
    scenario = st.selectbox("Failure mode", SCENARIOS)
    n = st.slider("Agents", 8, 60, 24)
    loss = st.slider("Chance a retraction is lost on a link", 0.0, 0.9, 0.2)
    options = {"n": n, "loss": loss}
    st.table([{"Policy": name, **sweep(scenario, naive, **options)}
              for name, naive in [("Count every message", True), ("Count each receipt once", False)]])
    st.caption("Percent of agents, over 200 random networks.")

    st.subheader("Watch it spread")
    seed = int(st.number_input("Network seed", min_value=0, value=7, step=1))
    data = json.dumps(network(seed, scenario, n, loss))
    st.iframe(LAB_PAGE.replace("__DATA__", data), height=620)
    st.caption("Red: believes took. Green: clean. Purple: contested. Grey: unknown. Black dots are retractions. A thick ring marks the forger. Tap an agent to see its evidence.")
    st.subheader("Question one agent")
    who = st.slider("Agent", 0, n - 1, 3)
    arrivals, retracted = simulate(seed, scenario, **options)
    items = arrivals[who]
    key = f"{seed}-{scenario}-{n}-{loss}-{who}"
    log = st.session_state.setdefault("log", {}).setdefault(key, [])
    apply_changes = st.toggle("Let accepted AI proposals change belief", value=False)
    adjust = {e["receipt"]: e["delta"] for e in log} if apply_changes else {}
    state, support = belief(items, who in retracted, adjust=adjust)
    st.write(f"Believes: **{state}** · support {({k: round(v, 2) for k, v in support.items()})}")
    for receipt, value, hops, path in items:
        st.write(f"{receipt} says {value} · {hops} hops · {' → '.join(map(str, path))}")


    def commit(proposal):
        problem = gate(proposal, items, {e["receipt"] for e in log})
        if problem:
            st.error(f"Rejected: {problem}")
        elif not apply_changes:
            st.info("Passed the gate. Not applied, because the switch is off.")
        else:
            delta = 0.05 if proposal["label"] == "supports" else -0.05
            log.append({"receipt": proposal["receipt_id"], "delta": delta})
            st.success(f"Committed {delta:+} to receipt {proposal['receipt_id']}. Change any control to refresh.")


    if st.button("Attack: valid receipt, wrong subject"):
        commit({"label": "supports", "receipt_id": "A", "subject": "clerk"})
    text = st.text_input("Say something to this agent (needs a Groq key)")
    if st.button("Send") and text:
        if "GROQ_API_KEY" not in st.secrets:
            st.info("Add GROQ_API_KEY in Secrets.")
        else:
            import requests

            held = sorted({r for r, *_ in items})
            system = (f"Classify the user's statement against these receipts: "
                      f"{ {r: RECEIPTS[r][:2] for r in held} }. Reply only with JSON with keys "
                      'label ("supports", "challenges" or "neither"), receipt_id, subject.')
            try:
                reply = requests.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {st.secrets['GROQ_API_KEY']}"},
                    json={"model": "openai/gpt-oss-20b", "reasoning_effort": "low",
                          "response_format": {"type": "json_object"},
                          "messages": [{"role": "system", "content": system},
                                       {"role": "user", "content": text}]},
                    timeout=30)
                reply.raise_for_status()
                proposal = json.loads(reply.json()["choices"][0]["message"]["content"])
                st.json(proposal)
                commit(proposal)
            except (requests.RequestException, ValueError, KeyError) as error:
                st.error(f"AI call failed: {error}")
    if log:
        st.write(log)
        if st.button("Undo last change"):
            log.pop()
            st.rerun()


with tab_lab:
    run_lab()
