"""Usage: python -m granary.cli [--seed 7] [--days 40] [--dump-day 5]"""
import argparse

from .sim import run


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--days", type=int, default=40)
    p.add_argument("--dump-day", type=int, default=5)
    a = p.parse_args()
    edges = []

    def snapshot(day, G):
        if day == a.dump_day:
            edges.extend((u, v, dict(d)) for u, v, k, d in G.edges(keys=True, data=True)
                         if k == "suspicion")

    print("day believers max_hop biggest_sum price")
    for day, n, hops, amount, price in run(a.seed, a.days, on_day=snapshot):
        print(f"{day:>3} {n:>9} {hops:>7} {amount:>11} {price:>6.2f}")
    print(f"\nSuspicion edges on day {a.dump_day}:")
    for u, v, d in edges:
        path = " > ".join(["player"] + [step[1] for step in d["via"]])
        print(f"{u} doubts {v}: weight {d['weight']:.2f}, hops {d['hops']}, "
              f"sum {d['amount']}, {d['receipt']}\n    {path}")


if __name__ == "__main__":
    main()
