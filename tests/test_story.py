"""«Cosa farebbe»: il trade raccontato deve finire come quello vero, passo per passo, sul MetaTrader finto.   python -m tests.test_story"""
import asyncio
import json
import os
import subprocess
import sys
import tempfile

from tests import test_fixes as F
from tests.test_fixes import CID, PASSED, check

from app import rules as R
from app.story import Story

EX = (2000.0, 1993.0, (2003.0, 2006.0, 2010.0), 1995.5)
BUY = "Gold buy now 2000 - 1997\n\nSL: 1993\n\nTP: 2003\nTP: 2006\nTP: 2010"
SELL = "Gold sell now 2000 - 2003\n\nSL: 2007\n\nTP: 1997\nTP: 1994\nTP: 1990"
MO = json.load(open(os.path.join(os.path.dirname(__file__), "mo.txt"), encoding="utf-8"))["items"]
RULES = [x for x in MO if "on" in x]
SETS = {x["set"]: x["value"] for x in MO if "set" in x}
P = lambda at, do, **k: dict({"on": "price", "at": at, "do": do}, **k)      # noqa: E731
CASES = [
    ("il testo per Mo", SETS, RULES),
    ("il testo per Mo, solo SELL", dict(SETS, direction_filter="sell"), RULES),
    ("senza regole", dict(be_on_tp1=True, follow_add_entry=True, zone_add_tp=2, take_percent=30, close_top_mode="back"), []),
    ("lotto più grande", dict(fixed_lot=0.05, tp_pick=[1, 3], follow_breakeven=True, be_on_tp1=False, follow_add_entry=True, close_top_mode="tp1", take_levels=2), []),
    ("lotto diviso tra i TP", dict(fixed_lot=0.1, lot_split="50,30,20", be_on_tp1=True, be_tp_n=2, take_percent=40, take_tp_first="near", follow_add_entry=True), []),
    ("tutto spento", dict(multi_tp_mode="last", follow_breakeven=False, be_on_tp1=False, follow_partial=False, follow_close=False), []),
    ("altre regole", dict(tp_pick=[1, 2, 3], max_open_trades=5, be_on_tp1=False, follow_breakeven=True), [
        P({"tp": 1}, "sl", sl={"entry": -2}), P({"tp": 2}, "sl", sl={"tp": 1}), P({"back": 0}, "part", percent=50), RULES[3],
        {"on": "take", "do": "part", "percent": 60}, {"on": "breakeven", "do": "close", "who": "tp1", "also": True}, {"on": "close", "do": "skip", "if": {"side": "buy"}}]),
]


async def main(part: int):
    L = await F.Lab().start()
    e = L.eng
    e.claude.read = lambda t, s, ctx, first: (dict(first, own=[r["id"] for r in e.rules.rows if r["if"].get("says")] if "zone" in t else [],
                                                   **({"kind": "add_entry", "entry": None} if "last entries" in t else {})), "finto")
    e.claude.mode = lambda s=None: "on"

    def same(st, name, step):
        real = sorted((round(p["price_open"], 1), p["tp"], round(p["volume"], 2), round(p["sl"], 1)) for p in L.pos())
        told = sorted((round(p["price_open"], 1), p["tp"], round(p["volume"], 2), round(p["sl"], 1)) for p in st.pos)
        ok = len(real) == len(told) and all(abs(a - b) < 0.21 for x, y in zip(real, told) for a, b in zip(x, y))
        check(ok, f"{name}: {step}", f"\n  vero      {real}\n  raccontato {told}\n  {[t for _l, t in L.ui.logs[-8:]]}")

    for name, sets, rows in CASES[part::3]:
        base = dict(be_on_tp1=False, follow_breakeven=False, fixed_lot=0.01, tp_pick=[], ignore_duplicates=False, max_open_trades=20)
        sell = sets.get("direction_filter") == "sell"
        way = lambda x: 4000 - x if sell else x      # noqa: E731, B023
        for path in ("su", "giu", "take", "take2", "be", "close"):
            await L.reset(2000.0)
            e.settings.update(dict(base, **sets))
            e.rules.rows = [dict(R.make(x)[0], id=i, active=True, t=1) for i, x in enumerate(rows, 1)]
            e.rules.moves.mem.clear(), e.rules.moves.heard.clear()
            st = Story(e, CID, "GTMoFx", EX)
            await L.send(SELL if sell else BUY)
            await L.tick()
            st.open()
            same(st, name, "entrata")

            async def touch(n):
                px = way(EX[2][n - 1])
                for t in [t for t, p in L.ea.positions.items() if abs(p["tp"] - px) < 0.01]:
                    L.ea.positions.pop(t)
                await L.tick(px + (-0.1 if sell else 0.1))
                await L.tick()
                st.touch(n)
                same(st, name, f"{path}, TP{n}")

            async def down():
                await L.tick(way(EX[3]))
                words, _t = st.add()
                await L.send(words)
                await L.tick()
                same(st, name, f"{path}, «{words}»")
            if path == "su":
                for n in (1, 2, 3):
                    if L.pos():
                        await touch(n)
            elif path == "giu":
                await down()
                if st.added:
                    await L.tick(2000.0)
                    await L.tick()
                    st.back()
                    same(st, name, "torna alle prime entrate")
                    if L.pos():
                        await touch(1)
            elif path in ("take", "take2"):
                if path == "take2":
                    await down()
                    if not st.added:
                        continue
                    await L.tick(way(1998.5))
                for i in range(2 if any(x["on"] == "take" and "who" in x for x in rows) else 1):
                    if L.pos():
                        await L.send("Close half now" + "!" * i)
                        st.message("take", 50)
                        same(st, name, f"{path}, close half {i + 1}")
            else:
                await L.tick(way(2001.5))
                await L.send("Set breakeven now" if path == "be" else "Close all now")
                st.message("breakeven" if path == "be" else "close")
                same(st, name, path)
        tale = Story(e, CID, "GTMoFx").tell()
        check(len(tale) >= 3 and all(w and (q or t.startswith("VALE")) for t, rows_ in tale for q, w in rows_), f"{name}: il racconto è completo", tale)
    # altre impostazioni: non si rompe mai, e i limiti si vedono
    e.rules.rows = [dict(R.make(x)[0], id=9, active=True, t=1) for x in ({"on": "signal", "if": {"days": [5]}, "do": "skip"},)]
    for kv in ({"lot_mode": "risk_percent"}, {"lot_split": "50,30,20", "fixed_lot": 0.1}, {"max_open_trades": 1}, {"tp_adjust_points": 100, "sl_adjust_points": 50}, {"scale_in": True, "trailing_points": 500},
               {"be_after_points": 300, "be_on_tp1": False}, {"tp_hit_action": "partial_be"}, {"multi_tp_mode": "index", "tp_index": 2}, {"direction_filter": "sell"}, {"tp_pick": [5]}):
        await L.reset(2000.0)
        e.settings.update(kv)
        tale = Story(e, None, "").tell()
        check(any("venerdì" in w for _q, w in tale[-1][1]), f"quello che non si può mostrare è in fondo: {kv}", tale[-1])
    check(not e.bridge.dir.joinpath("boh").exists() and not L.pos(), "raccontare non apre niente")
    print(f"OK {len(PASSED)}")
    os._exit(0)


def run():
    """Tre pezzi insieme, ognuno con la sua cartella dati: uno dopo l'altro ci vorrebbero tre minuti."""
    parts = [subprocess.Popen([sys.executable, "-m", "tests.test_story", str(i)], env=dict(os.environ, TGMT5_DATA=tempfile.mkdtemp()),
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8") for i in range(3)]
    n = 0
    for p in parts:
        out = p.communicate()[0]
        if p.returncode:
            print(out[-3000:])
            sys.exit(1)
        n += int(out.strip().splitlines()[-1].split()[-1])
    print(f"TUTTI OK ({n} controlli)")


if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1]))) if len(sys.argv) > 1 else run()
