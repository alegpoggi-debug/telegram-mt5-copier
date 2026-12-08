"""Cacciatore di canali: trova canali di segnali NUOVI, li prova col Radar e ti propone solo quelli che avrebbero
guadagnato davvero (e che sono onesti).

Perché non propone sempre gli stessi:
- cerca in posti diversi e ogni volta da un'altra parte:
  1. i canali «simili» che Telegram consiglia per ognuno dei canali che segui (quelli copiati e del Radar);
  2. i canali da cui i tuoi canali inoltrano messaggi o che nominano (@nome, t.me/nome);
  3. la ricerca di Telegram con parole sempre diverse, in più lingue (gold signals, segnali forex, señales oro…);
- ricorda ogni canale già guardato: quelli scartati non tornano per 90 giorni, quelli proposti non vengono
  riproposti; quelli che segui già sono esclusi;
- prima un controllo veloce sugli ultimi messaggi (manda segnali veri con SL? è attivo? non è solo pubblicità?),
  poi il Radar completo (6 mesi) solo sui migliori (al massimo 4 per volta, per non rallentare niente);
- se con le TUE impostazioni non guadagna ma è onesto e ha abbastanza segnali, prova anche «Migliora impostazioni»
  (con gli stessi controlli contro le combinazioni fortunate): un canale buono con impostazioni su misura non
  viene più scartato. Il calcolo gira a priorità bassa, la copia dei segnali ha sempre la precedenza.
Non si iscrive a niente da solo: ti propone il canale e decidi tu («📡 Mettilo nel Radar»).
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time

from .config import DATA_DIR

log = logging.getLogger(__name__)
PATH = DATA_DIR / "cacciatore.json"
FORGET_REJECTED = 90 * 86400
RETRY_SKIPPED = 7 * 86400          # canali non letti per un errore passeggero (limiti di Telegram…): riprovati dopo
STATE_V = 3                        # 2: controllo veloce più giusto → i canali scartati da quello vecchio si riprovano
                                   # 3: arriva «Migliora impostazioni» → si riprovano quelli bocciati dal Radar
# motivi del Radar che dipendono dalle impostazioni (con impostazioni su misura il canale può diventare buono);
# «poco onesto» no: l'onestà non cambia con le impostazioni
SETTINGS_WHY = ("avrebbe perso", "vince solo", "guadagno più piccolo", "troppo poche operazioni")
KEYWORDS = ["gold signals", "xauusd signals", "forex signals", "segnali forex", "segnali oro", "segnali trading",
            "gold vip", "xauusd vip", "forex vip signals", "scalping gold", "gold scalping signals", "señales forex",
            "señales oro", "sinais forex", "sinais ouro", "forex signale", "signaux forex", "signaux or",
            "trading signals free", "gold trading", "xau signals", "forex trading signals", "us30 signals",
            "nasdaq signals", "btc signals", "crypto signals", "indices signals", "gbpusd signals", "eurusd signals",
            "gold analysis", "free forex signals", "segnali gratis", "forex academy", "gold sniper", "pips signals"]
PROMO = re.compile(r"(t\.me/|https?://|\bjoin\b|\bvip\b|\bpromo\b|\bsconto\b|\bdiscount\b|\bpaga\w*\b|\bpayment\b|"
                   r"\bacquista\b|\bbuy now our\b|\bsubscribe\b|\babbonati\b|\babbonamento\b|\bdm me\b|\bcontact\b)",
                   re.I)
QUICK_JOBS = 3                     # controlli veloci insieme (ognuno legge solo gli ultimi messaggi del canale)
MENTION = re.compile(r"(?:@|t\.me/)([A-Za-z][A-Za-z0-9_]{4,31})\b")


class Hunter:
    def __init__(self, engine, path=PATH):
        self.engine = engine
        self.path = path
        try:
            self.state = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.state = {}
        self.state.setdefault("seen", {})
        self.state.setdefault("kw", 0)
        self.state.setdefault("from", 0)
        if self.state.get("v", 1) < STATE_V:
            # il controllo veloce di prima scartava per «pubblicità» anche i canali che firmano ogni segnale con
            # «Join VIP t.me/…»: quelli scartati senza Radar tornano tra i nuovi
            self.state["seen"] = {k: v for k, v in self.state["seen"].items()
                                  if not (v.get("status") == "rejected" and
                                          any(w in (v.get("why") or "") for w in ("pubblicità", "non leggibile")))}
        if self.state.get("v", 1) < 3:
            # i canali bocciati dal Radar con le TUE impostazioni (o che hai scartato vedendo quei risultati) si
            # riprovano per primi, anche con «Migliora impostazioni»
            retry = self.state.setdefault("retry", {})
            for k, v in list(self.state["seen"].items()):
                why = v.get("why") or ""
                user_no = v.get("status") == "rejected" and why == "non ti interessa"
                by_radar = v.get("status") == "rejected" and v.get("stage") != "quick" and \
                    any(w in why for w in SETTINGS_WHY)
                near = v.get("status") == "proposed" and v.get("near")
                if (user_no or by_radar or near) and not v.get("cfg") and k.lstrip("-").isdigit():
                    retry[k] = {"id": int(k), "name": v.get("name") or k, "username": v.get("username"),
                                "source": "scartato prima, riprovato con «Migliora impostazioni»", "retry": True,
                                "user_no": user_no}
                    del self.state["seen"][k]
        self.state.setdefault("retry", {})
        if self.state.get("v", 1) < STATE_V:
            self.state["v"] = STATE_V
            self.save()
        self.running = False

    def save(self):
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.state, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.path)
        except OSError as e:
            log.info("cacciatore non salvato: %s", e)

    # ---------------------------------------------------------------- memoria
    def followed(self) -> set:
        s = self.engine.settings.get()
        ids = {int(c["id"]) for c in s.get("tg_channels", [])} | {int(c["id"]) for c in s.get("radar_channels", [])}
        return ids | set(self.engine.channels)

    def is_new(self, cid: int) -> bool:
        if cid in self.followed():
            return False
        seen = self.state["seen"].get(str(cid))
        if not seen:
            return True
        if seen.get("status") == "rejected" and time.time() - seen.get("t", 0) > FORGET_REJECTED:
            return True                     # riprovato dopo 3 mesi: i canali cambiano
        if seen.get("status") == "skipped" and time.time() - seen.get("t", 0) > RETRY_SKIPPED:
            return True
        return False

    def mark(self, cid: int, status: str, **info):
        if status != "skipped":                  # non letto per un errore passeggero: resta da riprovare
            self.state.get("retry", {}).pop(str(cid), None)
        d = self.state["seen"].setdefault(str(cid), {})
        d.update(info, status=status, t=time.time())
        self.save()

    # ---------------------------------------------------------------- fonti
    async def _req(self, request):
        return await self.engine.tg(request)

    @staticmethod
    def _peer_id(chat) -> int:
        from telethon import utils
        return utils.get_peer_id(chat)

    def _add(self, out: dict, chat, source: str):
        if not getattr(chat, "broadcast", False):
            return                          # solo canali (non gruppi né utenti)
        try:
            cid = self._peer_id(chat)
        except Exception:       # noqa: BLE001
            return
        if cid in out or not self.is_new(cid):
            return
        out[cid] = {"id": cid, "name": getattr(chat, "title", "") or str(cid),
                    "username": getattr(chat, "username", None), "source": source,
                    "members": getattr(chat, "participants_count", None)}

    async def from_similar(self, out: dict, followed: list):
        try:
            from telethon.tl.functions.channels import GetChannelRecommendationsRequest
        except ImportError:
            return
        for cid in followed:
            try:
                ent = await self.engine.tg.get_input_entity(cid)
                res = await self._req(GetChannelRecommendationsRequest(channel=ent))
            except Exception as e:      # noqa: BLE001
                log.info("cacciatore, simili a %s: %s", cid, e)
                if "flood" in type(e).__name__.lower():
                    break
                continue
            for ch in getattr(res, "chats", []) or []:
                self._add(out, ch, "simile a un tuo canale")

    async def from_mentions(self, out: dict, followed: list, limit: int = 200, resolve_max: int = 8):
        names: list[str] = []
        fwd_seen: set = set()
        for cid in followed:
            try:
                async for m in self.engine.tg.iter_messages(cid, limit=limit):
                    fwd = getattr(m, "fwd_from", None)
                    peer = getattr(fwd, "from_id", None) if fwd else None
                    ch_id = getattr(peer, "channel_id", None)
                    if ch_id and ch_id not in fwd_seen and len(fwd_seen) < resolve_max:
                        fwd_seen.add(ch_id)
                        try:
                            ent = await self.engine.tg.get_entity(peer)
                            self._add(out, ent, "inoltrato da un tuo canale")
                        except Exception:       # noqa: BLE001
                            pass
                    for u in MENTION.findall(getattr(m, "message", "") or ""):
                        if u.lower() not in {n.lower() for n in names} and not u.lower().endswith("bot"):
                            names.append(u)
            except Exception as e:      # noqa: BLE001
                log.info("cacciatore, menzioni in %s: %s", cid, e)
        for u in names[:resolve_max]:
            try:
                ent = await self.engine.tg.get_entity(u)
                self._add(out, ent, "nominato da un tuo canale")
            except Exception:       # noqa: BLE001
                continue

    def own_words(self) -> list[str]:
        """Parole prese dai nomi dei tuoi canali («Gold Pips VIP» → «gold pips»): risultati più simili ai tuoi gusti."""
        s = self.engine.settings.get()
        names = [c.get("name", "") for c in s.get("tg_channels", []) + s.get("radar_channels", [])]
        out = []
        for n in names:
            w = [x for x in re.findall(r"[A-Za-zÀ-ÿ0-9]{3,}", n.lower())
                 if x not in {"vip", "free", "the", "official", "channel", "canale", "group", "premium", "club"}]
            if len(w) >= 2:
                phrase = " ".join(w[:2])
                if phrase not in out and phrase not in KEYWORDS:
                    out.append(phrase)
        return out

    async def from_search(self, out: dict, n_words: int = 4):
        from telethon.tl.functions.contacts import SearchRequest
        pool = KEYWORDS + self.own_words()
        i = int(self.state.get("kw", 0)) % len(pool)
        words = [pool[(i + k) % len(pool)] for k in range(n_words)]
        self.state["kw"] = (i + n_words) % len(pool)
        for w in words:
            try:
                res = await self._req(SearchRequest(q=w, limit=50))
            except Exception as e:      # noqa: BLE001
                log.info("cacciatore, ricerca «%s»: %s", w, e)
                if "flood" in type(e).__name__.lower() or "wait" in str(e).lower():
                    break                   # Telegram chiede di rallentare: mi fermo qui, il resto la prossima volta
                continue
            for ch in getattr(res, "chats", []) or []:
                self._add(out, ch, f"ricerca «{w}»")
        return words

    async def candidates(self) -> tuple[list, dict]:
        """Canali nuovi da tutte le fonti, mescolati (prima i simili, poi menzionati, poi la ricerca)."""
        fol = sorted(self.followed())
        start = int(self.state.get("from", 0)) % max(1, len(fol)) if fol else 0
        pick = (fol[start:] + fol[:start])[:6]              # ogni volta da canali diversi
        self.state["from"] = start + 6
        out: dict = {}
        for k, c in list(self.state.get("retry", {}).items()):     # da riprovare: per primi
            if c["id"] in self.followed():
                self.state["retry"].pop(k, None)
            elif k in self.state["seen"] and not self.is_new(c["id"]):
                continue                         # errore passeggero da poco: si riprova tra qualche giorno
            else:
                out[c["id"]] = dict(c)
        n_retry = len(out)
        await self.from_similar(out, pick)
        n_sim = len(out) - n_retry
        await self.from_mentions(out, pick[:4])
        n_men = len(out) - n_sim - n_retry
        words = await self.from_search(out)
        n_src = len(out) - n_sim - n_men - n_retry
        self.save()
        return list(out.values()), {"simili": n_sim, "menzionati": n_men, "ricerca": n_src, "parole": words,
                                    "riprovati": n_retry}

    # ---------------------------------------------------------------- controllo veloce
    async def quick_check(self, cand: dict, days: int = 30) -> tuple[float, str]:
        """Punteggio dagli ultimi messaggi (0 = scartato) e il motivo."""
        from .parser import parse_message
        eng = self.engine
        s = eng.settings.get()
        now = time.time()
        texts = []
        try:
            async for m in eng.tg.iter_messages(cand["id"], limit=200):
                t = m.date.timestamp() if getattr(m, "date", None) else now
                if now - t > days * 86400:
                    break
                if (m.message or "").strip():
                    texts.append((t, m.message))
        except Exception as e:      # noqa: BLE001
            return -1.0, f"non leggibile ora ({e.__class__.__name__})"     # -1: errore passeggero, si riprova
        if not texts:
            return 0.0, "nessun messaggio nell'ultimo mese"
        if now - max(t for t, _ in texts) > 7 * 86400:
            return 0.0, "fermo da più di una settimana"
        sig = with_sl = known = promo_n = 0
        texts.sort(key=lambda x: x[0])
        reads = [parse_message(text, s, None) for _t, text in texts]
        for i, (_t, text) in enumerate(texts):
            r = reads[i]
            kind = r.get("kind")
            if kind == "signal":
                sig += 1
                # «GOLD BUY NOW» e SL/TP nel messaggio dopo: conta come segnale con SL (la copia li unisce)
                nxt = reads[i + 1] if i + 1 < len(reads) else {}
                with_sl += r.get("sl") is not None or (nxt.get("kind") in ("levels", "move_sl") and
                                                        texts[i + 1][0] - texts[i][0] <= 180)
                known += bool(r.get("symbol") and eng.resolve_symbol(r["symbol"]))
            elif kind in ("none", "ignore", None) and PROMO.search(text):
                promo_n += 1        # pubblicità vera: i segnali firmati «Join VIP t.me/…» non contano
        promo = promo_n / len(texts)
        if sig < 8:
            return 0.0, f"pochi segnali ({sig} in {days} giorni)"
        if with_sl / sig < 0.6:
            return 0.0, "molti segnali senza Stop Loss"
        if known / sig < 0.6:
            return 0.0, "strumenti che il tuo broker non ha"
        if promo > 0.75:
            return 0.0, "quasi solo pubblicità"
        return min(60, sig) + 20 * (with_sl / sig) - 30 * promo, f"{sig} segnali in {days} giorni"

    # ---------------------------------------------------------------- giro completo
    @staticmethod
    def near(rep) -> bool:
        """Quasi buono: avrebbe guadagnato ma non passa un altro criterio (te lo mostro, decidi tu)."""
        st = rep.stats or {}
        val = st.get("money") if st.get("money") is not None else st.get("points", 0)
        hon = (st.get("honesty") or {}).get("score", 100)
        return bool(st) and not rep.error and (val or 0) > 0 and hon >= 60 and st.get("wins", 0) + st.get("losses", 0) >= 5

    @staticmethod
    def can_tailor(rep) -> bool:
        """Vale la pena provare impostazioni su misura: dati giusti, abbastanza segnali, onesto (l'onestà non cambia
        con le impostazioni)."""
        st = rep.stats or {}
        hon = (st.get("honesty") or {}).get("score", 100)
        return bool(st) and not rep.error and st.get("executed", 0) >= 10 and hon >= 60

    async def tailor(self, c: dict, rep) -> dict | None:
        """«Migliora impostazioni» sul canale (gli stessi calcoli del pulsante): la proposta consigliata, cioè la
        combinazione che guadagna sia nei mesi vecchi sia in quelli mai visti e regge anche cambiando di poco i
        valori. Ritorna i risultati con quelle impostazioni (None = non si può)."""
        from . import improve, optimizer as O, radar as R
        eng = self.engine
        lot, comm = improve.lot_and_commission(eng)
        general = eng.settings.get()
        payload = O.prepare(rep, general, c["id"], lot, comm)
        if O.check(payload):
            return None
        payload["_nice"] = True                      # in sottofondo: priorità bassa
        run = O.Run(payload)
        await asyncio.to_thread(run.run)
        if run.error or not run.result:
            log.info("cacciatore, migliora %s: %s", c.get("name"), run.error)
            return None
        res = run.result
        current = R.effective_settings(general, c["id"])
        try:
            O.save_result(c["id"], res, {"report_generated": rep.generated, "lot": lot,
                                         "settings_sig": R.settings_sig(current), "saved_at": time.strftime("%d/%m/%Y %H:%M")})
        except (OSError, TypeError, ValueError):
            pass
        pick = res["picks"].get("consigliata")
        if not pick:
            return {"ok": False, "why": "nessuna impostazione lo fa guadagnare in modo costante"}
        m = pick["m"]
        n = m.get("n", 0)
        wr = 100.0 * m.get("wins", 0) / n if n else 0.0
        out = {"cfg": pick["cfg"], "money": round(m["tot"], 2), "dd": round(m["dd"], 2), "n": n, "winrate": round(wr, 1),
               "changes": O.changes(current, pick["cfg"]), "currency": rep.currency}
        if n < 8:
            out.update(ok=False, why=f"troppo poche operazioni anche su misura ({n})")
        elif m["tot"] <= 0:
            out.update(ok=False, why="perde anche con impostazioni su misura")
        elif wr < 50:
            out.update(ok=False, why=f"con impostazioni su misura vince solo il {wr:.0f}%")
        elif m["tot"] < m["dd"]:
            out.update(ok=False, why="con impostazioni su misura il guadagno è più piccolo del calo massimo")
        else:
            out.update(ok=True, why="")
        return out

    @staticmethod
    def good(rep) -> tuple[bool, str]:
        st = rep.stats or {}
        if rep.error or not st:
            return False, rep.error or "analisi vuota"
        closed = st.get("wins", 0) + st.get("losses", 0)
        val = st.get("money") if st.get("money") is not None else st.get("points", 0)
        hon = (st.get("honesty") or {}).get("score", 100)
        if closed < 8:
            return False, f"troppo poche operazioni simulate ({closed})"
        if val is None or val <= 0:
            return False, "avrebbe perso"
        if (st.get("winrate") or 0) < 50:
            return False, f"vince solo il {st.get('winrate') or 0:.0f}%"
        if hon < 60:
            return False, f"poco onesto ({hon}/100)"
        if st.get("max_drawdown") and val < st["max_drawdown"]:
            return False, "guadagno più piccolo del calo massimo"
        return True, ""

    async def run(self, progress=lambda text: None, max_tests: int = 4, max_checks: int = 25) -> dict:
        from . import radar as R
        eng = self.engine
        if self.running:
            return {"error": "sto già cercando"}
        if eng.tg is None or not eng.tg_authorized:
            return {"error": "Telegram non è collegato"}
        if eng.bridge is None or not eng.mt5_connected():
            return {"error": "MetaTrader non è collegato (servono i prezzi passati per il Radar)"}
        self.running = True
        nxt = None
        try:
            progress("Cerco canali nuovi (simili ai tuoi, nominati dai tuoi, ricerca di Telegram)…")
            cands, sources = await self.candidates()
            order = {"simile": 0, "inoltrato": 1, "nominato": 1, "ricerca": 2}
            cands.sort(key=lambda c: -1 if c.get("retry") else order.get(c["source"].split()[0], 3))
            checked, reasons = [], {}
            todo = cands[:max_checks]
            sem = asyncio.Semaphore(QUICK_JOBS)
            done = [0]

            async def one(c):
                # alcuni controlli insieme (ognuno legge solo gli ultimi messaggi), con una piccola pausa: Telegram
                # non ama le raffiche
                async with sem:
                    res = await self.quick_check(c)
                    await asyncio.sleep(0.3)
                done[0] += 1
                progress(f"Controllo veloce {done[0]}/{len(todo)}: {c['name']}…")
                return res
            results = await asyncio.gather(*(one(c) for c in todo))
            for c, (score, why) in zip(todo, results):
                if score < 0:
                    self.mark(c["id"], "skipped", name=c["name"], why=why, source=c["source"])
                    reasons["non leggibili ora (riprovo tra una settimana)"] = \
                        reasons.get("non leggibili ora (riprovo tra una settimana)", 0) + 1
                elif score == 0:
                    self.mark(c["id"], "rejected", name=c["name"], why=why, source=c["source"], stage="quick")
                    key = re.sub(r"\s*\(.*\)", "", why)
                    reasons[key] = reasons.get(key, 0) + 1
                else:
                    checked.append((score, c, why))
            checked.sort(key=lambda x: (not x[1].get("retry"), -x[0]))      # quelli da riprovare per primi
            found, tested, almost = [], [], []
            tailored = 0
            from . import improve
            days = improve.days_for_improve(eng.settings.get())   # 6 mesi: servono anche a «Migliora impostazioni»
            picks = checked[:max_tests]

            def fetch_next(i):
                # i messaggi del canale dopo si scaricano mentre analizzo questo (sempre uno alla volta da Telegram)
                if i >= len(picks):
                    return None
                return asyncio.ensure_future(R.read_history(eng, picks[i][1]["id"], days))
            nxt = fetch_next(0)
            for i, (score, c, why) in enumerate(picks):
                progress(f"Radar su «{c['name']}» ({len(tested) + 1}/{min(len(checked), max_tests)})…")
                hist = None
                if nxt is not None:
                    try:
                        hist = await nxt
                    except Exception as e:      # noqa: BLE001 - lo riprova il Radar e, se serve, lo dice
                        log.info("cacciatore, messaggi di %s: %s", c["name"], e)
                nxt = fetch_next(i + 1)
                try:
                    rep = await R.scan(eng, c["id"], c["name"], days, history=hist)
                except Exception as e:      # noqa: BLE001
                    log.warning("cacciatore, radar %s: %s", c["name"], e)
                    continue
                if rep.error and ("Telegram" in rep.error or "MetaTrader" in rep.error):
                    self.mark(c["id"], "skipped", name=c["name"], why=rep.error, source=c["source"])
                    continue                                 # problema di collegamento, non del canale
                ok, bad = self.good(rep)
                tested.append(c)
                tl = None
                if not ok and self.can_tailor(rep):
                    progress(f"«{c['name']}» non va con le tue impostazioni: provo «Migliora impostazioni»…")
                    try:
                        tl = await self.tailor(c, rep)
                    except Exception as e:      # noqa: BLE001
                        log.warning("cacciatore, migliora %s: %s", c["name"], e)
                    if tl is not None:
                        tailored += 1
                        c = dict(c, tailored=tl, mine=bad)
                if tl and tl["ok"]:
                    self.mark(c["id"], "proposed", name=c["name"], source=c["source"], username=c.get("username"),
                              cfg=tl["cfg"])
                    found.append((c, rep))
                elif tl and tl.get("cfg") and tl["money"] > 0:
                    self.mark(c["id"], "proposed", name=c["name"], source=c["source"], username=c.get("username"),
                              why=tl["why"], near=True, cfg=tl["cfg"])
                    almost.append((c, rep, tl["why"]))
                elif c.get("user_no"):
                    # l'avevi scartato tu e nemmeno su misura cambia niente: non te lo ripropongo
                    self.mark(c["id"], "rejected", name=c["name"], why="non ti interessa", source=c["source"])
                elif ok:
                    self.mark(c["id"], "proposed", name=c["name"], source=c["source"], username=c.get("username"))
                    found.append((c, rep))
                elif self.near(rep):
                    self.mark(c["id"], "proposed", name=c["name"], source=c["source"], username=c.get("username"),
                              why=bad, near=True)
                    almost.append((c, rep, bad))
                else:
                    if tl is not None:
                        bad = tl["why"]
                    self.mark(c["id"], "rejected", name=c["name"], why=bad, source=c["source"], stage="radar",
                              tried_tailor=tl is not None)
                    reasons[f"col Radar: {bad}"] = reasons.get(f"col Radar: {bad}", 0) + 1
                    try:
                        (R.RADAR_DIR / f"canale_{c['id']}.json").unlink(missing_ok=True)
                        (R.RADAR_DIR / f"migliora_{c['id']}.json").unlink(missing_ok=True)
                    except OSError:
                        pass
            # quelli promettenti non provati restano «nuovi»: la prossima volta toccano a loro
            return {"candidates": len(cands), "sources": sources, "checked": min(len(cands), max_checks),
                    "tested": len(tested), "found": found, "almost": almost, "reasons": reasons, "tailored": tailored,
                    "waiting": max(0, len(checked) - max_tests) + max(0, len(cands) - max_checks)}
        finally:
            if nxt is not None:                 # scaricamento avviato e non più servito
                if not nxt.done():
                    nxt.cancel()
                elif not nxt.cancelled():
                    nxt.exception()
            self.running = False

    # ---------------------------------------------------------------- dopo il «sì»
    async def add_to_radar(self, cid: int) -> str:
        """«📡 Mettilo nel Radar»: si iscrive al canale (così il programma ne vede i messaggi) e lo osserva."""
        eng = self.engine
        seen = self.state["seen"].get(str(cid)) or {}
        name = seen.get("name") or str(cid)
        try:
            from telethon.tl.functions.channels import JoinChannelRequest
            ent = await eng.tg.get_input_entity(cid)
            await self._req(JoinChannelRequest(ent))
        except Exception as e:      # noqa: BLE001
            log.info("cacciatore, iscrizione a %s: %s", name, e)
        s = eng.settings.get()
        radar = list(s.get("radar_channels", []))
        if not any(int(c["id"]) == cid for c in radar):
            radar.append({"id": cid, "name": name})
            eng.settings.update({"radar_channels": radar})
        if seen.get("cfg"):
            # trovato buono con impostazioni su misura: il canale le tiene (solo lui, le altre impostazioni no)
            from . import improve
            improve.apply(eng, cid, seen["cfg"])
        self.mark(cid, "added", name=name)
        return name

    def reject(self, cid: int) -> str:
        seen = self.state["seen"].get(str(cid)) or {}
        self.mark(cid, "rejected", why="non ti interessa")
        return seen.get("name") or str(cid)


def summary_text(res: dict) -> str:
    import html
    if res.get("error"):
        return f"⚠️ Cacciatore di canali: {html.escape(res['error'])}."
    src = res.get("sources") or {}
    lines = ["🔎 <b>Cacciatore di canali</b>",
             f"Canali nuovi trovati: {res['candidates']} (simili ai tuoi {src.get('simili', 0)}, nominati dai tuoi "
             f"{src.get('menzionati', 0)}, ricerca {src.get('ricerca', 0)}"
             + (f": «{'», «'.join(src.get('parole') or [])}»" if src.get("parole") else "")
             + (f"; scartati prima e riprovati {src['riprovati']}" if src.get("riprovati") else "") + ")",
             f"Controllati: {res['checked']} · provati col Radar: {res['tested']} · buoni: {len(res['found'])}"]
    if res.get("tailored"):
        good_t = sum(1 for c, _r in res["found"] if (c.get("tailored") or {}).get("ok"))
        lines.append(f"Con «Migliora impostazioni»: {res['tailored']} canali che con le tue impostazioni non andavano"
                     + (f" → {good_t} buoni con impostazioni su misura" if good_t else ""))
    reasons = res.get("reasons") or {}
    if reasons:
        lines.append("Scartati: " + " · ".join(f"{n} {html.escape(k)}" for k, n in
                                                sorted(reasons.items(), key=lambda x: -x[1])))
    if res.get("almost"):
        lines.append(f"Quasi buoni: {len(res['almost'])} (avrebbero guadagnato ma con qualche difetto: te li mostro "
                     "qui sotto, decidi tu).")
    if not res["found"] and not res.get("almost"):
        lines.append("Nessuno avrebbe guadagnato davvero: non te li propongo." +
                     (" Cerco ancora tra quelli trovati la prossima volta." if res.get("waiting") else
                      " La prossima volta cerco altrove (quelli già visti non tornano)."))
    if res.get("waiting"):
        lines.append(f"Altri {res['waiting']} canali trovati li controllo la prossima volta (scrivimi di nuovo "
                     "«cerca canali nuovi»).")
    return "\n".join(lines)


def found_text(c: dict, rep, why: str = "") -> str:
    import html
    st = rep.stats
    hon = (st.get("honesty") or {}).get("score")
    val = (f"{st['money']:+.2f} {rep.currency}" if st.get("money") is not None else f"{st.get('points', 0):+.0f} punti")
    tl = c.get("tailored")
    if tl and tl.get("cfg"):
        lines = [("✨ " if tl.get("ok") else "🤏 ") + f"<b>{html.escape(c['name'])}</b>"
                 + (f" (@{html.escape(c['username'])})" if c.get("username") else "")
                 + (" — buono con impostazioni su misura" if tl.get("ok") else f" — quasi buono: {html.escape(why)}"),
                 f"Trovato: {html.escape(c['source'])}",
                 f"Con le tue impostazioni ({rep.days} giorni): {html.escape(val)} · vinti {st.get('winrate') or 0:.0f}%",
                 f"Con impostazioni su misura: <b>{tl['money']:+.2f} {html.escape(tl.get('currency') or '')}</b> · "
                 f"vinti {tl['winrate']:.0f}% · {tl['n']} operazioni · calo massimo {tl['dd']:.2f}"
                 + (f" · onestà {hon}/100" if hon is not None else "")]
        if tl.get("changes"):
            lines.append("Cosa cambia: " + "; ".join(f"{html.escape(k)}: {html.escape(b)}" for k, _a, b in tl["changes"][:5]))
        lines.append("<i>Provate su mesi vecchi e controllate su quelli mai visti. Se lo metti nel Radar, il canale "
                     "tiene queste impostazioni (solo lui). Simulazione: non apre niente.</i>")
        return "\n".join(lines)
    return "\n".join([
        ("🤏 " if why else "✨ ") + f"<b>{html.escape(c['name'])}</b>"
        + (f" (@{html.escape(c['username'])})" if c.get("username") else "")
        + (f" — quasi buono: {html.escape(why)}" if why else ""),
        f"Trovato: {html.escape(c['source'])}",
        f"Radar {rep.days} giorni: {st.get('executed', 0)} segnali · vinti {st.get('winrate') or 0:.0f}% · "
        f"risultato {html.escape(val)} · serie peggiore {st.get('worst_streak', 0)}"
        + (f" · onestà {hon}/100" if hon is not None else ""),
        "<i>Simulazione con i prezzi veri: non apre niente.</i>"])
