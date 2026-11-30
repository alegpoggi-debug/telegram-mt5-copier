"""«Canali insieme»: quali canali del Radar, copiati insieme, avrebbero funzionato meglio.

Usa le analisi del Radar già salvate (nessun download, nessuna operazione). Per ogni gruppo di canali mette insieme
le loro operazioni simulate, in ordine di tempo, e calcola guadagno, calo massimo (con i cali di un canale che
possono compensare i guadagni di un altro), mesi in guadagno e come va nelle due metà del periodo.
Tutti i gruppi sono confrontati sullo STESSO periodo (quello che tutti i canali analizzati hanno in comune).
"""
from __future__ import annotations

import datetime as dt
import itertools
import statistics

from . import radar

DONE = ("vinto", "perso", "pareggio", "aperto")
MAX_FULL = 10            # fino a 10 canali provo tutti i gruppi possibili (1023); oltre, scelgo passo passo
MIN_SPAN = 21 * 86400    # periodo comune minimo: 3 settimane


def _value(x, lot, usd_to_acc, commission):
    m = radar.money_of(x, lot, usd_to_acc, commission)
    return (m, True) if m is not None else (x.points, False)


def channel_data(rep, lot: float, commission: float = 0.0) -> dict:
    """Operazioni simulate di un canale: [(entrata, uscita, risultato)] e il periodo analizzato."""
    done = [x for x in rep.signals if x.status in DONE and x.entry_t]
    trades, money = [], True
    for x in done:
        v, ok = _value(x, lot, getattr(rep, "usd_to_acc", None), commission)
        money = money and ok
        trades.append((x.entry_t, x.exit_t or x.entry_t, v))
    times = [m.t for m in rep.messages] + [x.t for x in rep.signals]
    start = min(times) if times else 0
    end = max(times + [t[1] for t in trades]) if times else 0
    ccy = rep.currency if (getattr(rep, "usd_to_acc", None) or getattr(rep, "precise", False)) else "USD"
    return {"id": rep.channel_id, "name": rep.channel, "trades": sorted(trades), "start": start, "end": end,
            "money": money and bool(trades), "currency": ccy}


def metrics(trades: list, start: int, end: int) -> dict:
    """Risultato di un insieme di operazioni nel periodo [start, end) (contano quelle entrate nel periodo)."""
    sel = [t for t in trades if start <= t[0] < end]
    ev = sorted((t[1], t[2]) for t in sel)
    cum = peak = dd = 0.0
    for _t, v in ev:
        cum += v
        peak = max(peak, cum)
        dd = max(dd, peak - cum)
    months: dict = {}
    for t0, _t1, v in sel:
        k = dt.datetime.fromtimestamp(t0, dt.timezone.utc).strftime("%Y-%m")
        months[k] = months.get(k, 0.0) + v
    mid = start + (end - start) / 2
    h1 = sum(v for t0, _t, v in sel if t0 < mid)
    h2 = sum(v for t0, _t, v in sel if t0 >= mid)
    span_months = max(1e-9, (end - start) / (30.44 * 86400))
    return {"total": cum, "dd": dd, "n": len(sel), "per_month": cum / span_months, "months": months,
            "pos_months": sum(1 for v in months.values() if v > 0), "n_months": len(months),
            "worst_month": min(months.values()) if months else 0.0, "h1": h1, "h2": h2,
            "ratio": cum / dd if dd > 1e-9 else (float("inf") if cum > 0 else 0.0)}


def _score(m) -> float:
    """Il «lavorare bene insieme»: guadagno diviso per il calo massimo, solo se guadagna in entrambe le metà."""
    if m["total"] <= 0 or m["h1"] <= 0 or m["h2"] <= 0:
        return -1e9 + m["total"]
    return min(m["ratio"], 1e6)


def analyze(reports: list, lot: float, commission: float = 0.0) -> dict:
    """Le combinazioni di canali migliori. reports: analisi del Radar (una per canale)."""
    chans = [channel_data(r, lot, commission) for r in reports if r is not None]
    empty = [c["name"] for c in chans if not c["trades"]]
    chans = [c for c in chans if c["trades"]]
    out = {"channels": [], "combos": [], "short": [], "empty": empty, "start": None, "end": None,
           "money": all(c["money"] for c in chans), "currency": chans[0]["currency"] if chans else "USD"}
    if len(chans) < 2:
        out["error"] = "Servono almeno 2 canali analizzati dal Radar (con operazioni simulate)."
        return out
    # periodo comune: i canali con un'analisi molto più corta degli altri restano fuori (e lo dico)
    spans = sorted(c["end"] - c["start"] for c in chans)
    med = statistics.median(spans)
    keep = [c for c in chans if c["end"] - c["start"] >= 0.6 * med]
    out["short"] = [c["name"] for c in chans if c not in keep]
    start = max(c["start"] for c in keep)
    end = min(c["end"] for c in keep)
    if len(keep) < 2 or end - start < MIN_SPAN:
        out["error"] = ("Le analisi del Radar dei canali coprono periodi diversi: aggiornale tutte con lo stesso "
                        "periodo (per esempio «Ultimi 90 giorni») e riprova.")
        return out
    out["start"], out["end"] = start, end
    singles = []
    for c in keep:
        m = metrics(c["trades"], start, end)
        singles.append({"names": [c["name"]], "ids": [c["id"]], **m, "score": _score(m)})
    out["channels"] = sorted(singles, key=lambda r: -r["score"])
    by_id = {c["id"]: c for c in keep}

    def combo(ids):
        tr = [t for i in ids for t in by_id[i]["trades"]]
        m = metrics(tr, start, end)
        return {"names": [by_id[i]["name"] for i in ids], "ids": list(ids), **m, "score": _score(m)}
    ids = [c["id"] for c in keep]
    rows = []
    if len(ids) <= MAX_FULL:
        for k in range(2, len(ids) + 1):
            rows += [combo(g) for g in itertools.combinations(ids, k)]
    else:                              # troppi canali: tutte le coppie, poi aggiungo un canale alla volta finché migliora
        rows += [combo(g) for g in itertools.combinations(ids, 2)]
        for start_row in sorted(rows, key=lambda r: -r["score"])[:3]:
            cur, cur_score = start_row["ids"], start_row["score"]
            while len(cur) < len(ids):
                cands = [combo(cur + [i]) for i in ids if i not in cur]
                rows += cands
                best = max(cands, key=lambda r: r["score"])
                if best["score"] <= cur_score:
                    break
                cur, cur_score = best["ids"], best["score"]
        seen, uniq = set(), []
        for r in rows:
            k = tuple(sorted(r["ids"]))
            if k not in seen:
                seen.add(k)
                uniq.append(r)
        rows = uniq
    rows.sort(key=lambda r: -r["score"])
    out["combos"] = rows
    out["all"] = combo(ids)
    good = [r for r in rows if r["score"] > -1e8]
    picks = {}
    if good:
        picks["insieme"] = good[0]                                       # guadagno / calo massimo migliore
        richest = max(good, key=lambda r: r["total"])
        if richest is not good[0]:
            picks["guadagno"] = richest
        calm = min([r for r in good if r["total"] >= 0.5 * good[0]["total"]], key=lambda r: r["dd"])
        if all(calm is not v for v in picks.values()):
            picks["tranquilla"] = calm
    out["picks"] = picks
    best_single = out["channels"][0]
    out["best_single"] = best_single
    return out


def explain(res: dict) -> list[str]:
    """Perché un gruppo lavora bene insieme, in parole semplici (per la scheda e per l'assistente)."""
    p = (res.get("picks") or {}).get("insieme")
    s = res.get("best_single")
    if not p or not s:
        return []
    lines = []
    if p["dd"] < s["dd"] and p["total"] >= s["total"]:
        lines.append("guadagna di più del miglior canale da solo e con un calo massimo più piccolo: quando uno "
                     "perde, l'altro spesso guadagna")
    elif p["ratio"] > s["ratio"]:
        lines.append("rispetto al miglior canale da solo, il guadagno è più grande in proporzione al calo massimo")
    if p["pos_months"] == p["n_months"] and p["n_months"]:
        lines.append("in guadagno in tutti i mesi")
    return lines
