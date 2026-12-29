"""Run with: python -m granary.test_sim (or pytest)."""
from .sim import BASE_PRICE, run


def test_no_bribe_keeps_base_price():
    assert all(row[-1] == BASE_PRICE for row in run(bribe=False))


def test_price_falls_after_peak_across_seeds():
    for seed in range(200):
        prices = [row[-1] for row in run(seed=seed)]
        assert BASE_PRICE < max(prices) and prices[-1] < max(prices), seed


def test_receipts_resolve_and_paths_are_consistent():
    def check(day, G):
        for holder, _, kind, d in G.edges(keys=True, data=True):
            if kind != "suspicion":
                continue
            assert d["receipt"] in G.graph["receipts"]
            via = d["via"]
            assert via[-1][1] == holder and via[-1][3] == d["hops"] == len(via) - 1
            assert all(a[1] == b[0] and a[2] < b[2] for a, b in zip(via[1:], via[2:]))
            assert via[0][1] == (via[1][0] if len(via) > 1 else holder)

    for seed in range(200):
        run(seed=seed, on_day=check)


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print("ok", name)
