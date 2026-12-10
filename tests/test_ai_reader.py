"""Lettore AI (3.49): l'AI lavora insieme al lettore del programma. Nessuna chiamata vera: l'AI è finta.

Controlla che:
- senza chiave non parta nessuna richiesta e il programma legga da solo, identico a prima;
- i segnali completi si aprano subito, senza chiedere all'AI;
- l'AI capisca le istruzioni che il lettore non riconosce e scelga l'operazione giusta («chiudete il sell»);
- l'AI blocchi i messaggi che non sono istruzioni;
- un prezzo inventato dall'AI non venga mai usato;
- se l'AI ha finito le richieste, la chiave è sbagliata o non risponde, il programma vada avanti da solo e l'AI
  riprenda da sola;
- i messaggi dello stesso canale restino in ordine, e gli altri canali non aspettino.
QT_QPA_PLATFORM=offscreen python -m tests.test_ai_reader
"""
import asyncio
import collections
import json
import os
import re
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
os.environ["TGMT5_DATA"] = str(TMP / "data")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import ai_reader  # noqa: E402
from app.ai_reader import (AIReader, NetError, gemini_rank, merge, openai_rank, to_reading,  # noqa: E402
                           worth_asking)
from app.parser import parse_message  # noqa: E402
from app.settings import DEFAULTS  # noqa: E402

PASSED = []
S = dict(DEFAULTS)
SYMS = ["XAUUSD.m", "EURUSD.m"]


def check(cond, name, detail=""):
    if not cond:
        raise AssertionError(f"FALLITO: {name} {detail}")
    PASSED.append(name)
    print("  ✓", name)


def A(**kw):
    """Risposta dell'AI con i campi di base."""
    base = {"is_instruction": True, "type": "none", "reason": "prova", "side": None, "symbol": None,
            "order_type": "market", "entry": None, "entry2": None, "sl": None, "sl_pips": None, "tps": [],
            "tp_pips": [], "new_sl": None, "sl_to_tp": None, "be_offset_pips": None, "new_tp": None,
            "tp_number": None, "percent": None, "also_breakeven": False, "also_new_sl": None, "targets": []}
    base.update(kw)
    return base


# =============================================================================== parte pura
def pure():
    check(gemini_rank(["models/gemini-2.5-flash", "models/gemini-2.5-flash-lite", "models/gemini-2.5-pro",
                       "models/gemini-2.0-flash", "models/gemini-2.5-flash-image-preview", "models/embedding-001",
                       "models/gemini-3-flash-preview", "models/gemini-2.5-flash-preview-tts", "models/gemini-3.8-flash",
                       "models/gemini-3.5-flash-lite", "models/gemini-flash-latest", "models/gemini-3.8-pro"])
          == ["gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-3-flash-preview", "gemini-2.5-flash",
              "gemini-2.5-flash-lite", "gemini-2.0-flash", "gemini-flash-latest"],
          "Gemini: prima i modelli più nuovi (i vecchi non li danno alle chiavi nuove), niente pro/immagini/voce")
    check(openai_rank(["gpt-4o", "gpt-4o-mini", "gpt-4.1-mini", "gpt-5-mini", "gpt-4o-mini-2024-07-18",
                       "gpt-4o-mini-tts", "o3-mini", "gpt-6-mini"])[:4]
          == ["gpt-4.1-mini", "gpt-5-mini", "gpt-4o-mini", "gpt-6-mini"], "ChatGPT: modelli mini, veloci ed economici")
    check(ai_reader._parse_json('```json\n{"type": "close"}\n```') == {"type": "close"} and
          ai_reader._parse_json('ecco: {"type":"none"} fine') == {"type": "none"} and
          ai_reader._parse_json("boh") is None, "risposta JSON letta anche con ``` o testo intorno")

    # --- prezzi inventati: mai usati
    text = "Lo stop lo mettiamo a 2341"
    rd, bad = to_reading(A(type="move_sl", new_sl=2341), text, S)
    check(rd and rd["kind"] == "move_sl" and rd["new_sl"] == 2341, "nuovo SL scritto nel messaggio: vale", rd)
    rd, bad = to_reading(A(type="move_sl", new_sl=2342), text, S)
    check(rd is None and "senza prezzo" in bad, "nuovo SL NON scritto nel messaggio: la risposta non vale", bad)
    rd, bad = to_reading(A(type="move_sl", new_sl=30), "Move SL 30 pips", S)
    check(rd is None, "«30 pips» non è un prezzo per lo SL", rd)
    rd, _ = to_reading(A(type="breakeven", be_offset_pips=20), "SL a pareggio più 20 pips", S)
    check(rd["kind"] == "breakeven" and rd["be_offset_pips"] == 20, "pareggio + 20 pips", rd)
    rd, _ = to_reading(A(type="breakeven", be_offset_pips=15), "SL a pareggio", S)
    check(rd["kind"] == "breakeven" and not rd.get("be_offset_pips"), "pips inventati per il pareggio: ignorati", rd)

    # --- percentuali
    rd, _ = to_reading(A(type="partial", percent=50), "Chiudete metà adesso", S)
    check(rd["kind"] == "partial" and rd["percent"] == 50, "«metà» = 50%")
    rd, _ = to_reading(A(type="partial", percent=40), "Chiudete una parte", S)
    check(rd["kind"] == "partial" and rd["percent"] is None, "40% non scritto: vale la tua % di chiusura parziale")
    rd, _ = to_reading(A(type="close", percent=30), "Close 30% now", S)
    check(rd["kind"] == "partial" and rd["percent"] == 30, "«close 30%» = parziale 30%")
    rd, _ = to_reading(A(type="partial", percent=100), "Close 100%", S)
    check(rd["kind"] == "close", "parziale al 100% = chiudere tutto")
    rd, _ = to_reading(A(type="partial", percent=50, also_new_sl=2350), "Take half, SL 2350", S)
    check(rd["also_new_sl"] == 2350, "metà + nuovo SL")
    rd, _ = to_reading(A(type="move_sl", sl_to_tp=1), "Stop sul TP1 ragazzi", S)
    check(rd["kind"] == "move_sl" and rd["sl_tp_n"] == 1, "SL al TP1")
    rd, bad = to_reading(A(type="move_sl", sl_to_tp=2), "Stop sul TP1 ragazzi", S)
    check(rd is None, "SL al TP2 se il messaggio dice TP1: non vale")

    # --- segnali
    t = "Oro: vendiamo da 2365, stop sopra 2372, obiettivo 2355"
    rd, _ = to_reading(A(type="signal", side="sell", symbol="GOLD", entry=2365, sl=2372, tps=[2355]), t, S, SYMS)
    check(rd["kind"] == "signal" and rd["side"] == "sell" and rd["symbol"] == "XAUUSD" and rd["sl"] == 2372 and
          rd["tps"] == [2355] and rd["entry"] == 2365, "segnale scritto a parole: letto dall'AI", rd)
    rd, _ = to_reading(A(type="signal", side="sell", symbol="GOLD", entry=2365, sl=2372, tps=[2355, 2350]), t, S, SYMS)
    check(rd["tps"] == [2355] and "2350" in rd["info"], "TP inventato tolto e scritto nelle note", rd)
    rd, _ = to_reading(A(type="signal", side="buy", symbol="EURUSD", entry=2365, sl=2372, tps=[2355]), t, S, SYMS)
    check(rd["symbol"] is None or rd["symbol"] == "XAUUSD", "simbolo non scritto nel messaggio: non vale", rd)
    r0 = parse_message("GOLD SELL 2365 SL 2372 TP 2355", S, SYMS)
    rd, _ = to_reading(A(type="signal", side="buy", symbol="GOLD", entry=2365, sl=2372, tps=[2355]),
                       "GOLD SELL 2365 SL 2372 TP 2355", S, SYMS, reader=r0)
    check(rd["side"] == "sell", "direzione dell'AI incoerente con SL e TP: vale quella giusta", rd)
    rd, bad = to_reading(A(type="signal", side="buy", symbol="GOLD"), "gold looks bullish", S, SYMS)
    check(rd is None, "segnale senza SL né TP né «adesso»: non vale", bad)

    # --- unione delle due letture
    r = parse_message("Gold flying, close everything I told you yesterday was right", S, SYMS)
    check(r["kind"] == "close", "(il lettore da solo lo prende per «chiudete»)")
    out, note = merge(r, A(is_instruction=False, type="none", reason="si vanta di un consiglio di ieri"),
                      "Gold flying, close everything I told you yesterday was right", S, SYMS)
    check(out["kind"] == "ignore" and out.get("guarded") == "close" and "NON" in note,
          "l'AI blocca un messaggio che non è un'istruzione", (out, note))
    text = "Proteggete il profitto: portate lo stop sul prezzo di ingresso"
    r = parse_message(text, S, SYMS)
    check(r["kind"] == "none", "(il lettore da solo non lo capisce)")
    out, note = merge(r, A(type="breakeven"), text, S, SYMS)
    check(out["kind"] == "breakeven" and out["ai"] == "found" and "capita" in note, "l'AI trova l'istruzione", note)
    r = parse_message("Ragazzi mettete lo SL a pareggio adesso", S, SYMS)
    out, note = merge(r, A(type="breakeven"), "Ragazzi mettete lo SL a pareggio adesso", S, SYMS)
    check(out["kind"] == "breakeven" and out["ai"] == "ok" and note.startswith("d'accordo"), "d'accordo", note)
    ctx = {"trades": [{"id": 7}, {"id": 9}]}
    out, _ = merge(r, A(type="breakeven", targets=[9, 44]), "Ragazzi mettete lo SL a pareggio adesso", S, SYMS, ctx)
    check(out["_ai_keys"] == [9], "operazioni scelte dall'AI: solo quelle aperte davvero", out)
    out, _ = merge(r, A(type="breakeven", targets=["all"]), "Ragazzi mettete lo SL a pareggio adesso", S, SYMS, ctx)
    check(out["_ai_keys"] == ["all"], "«tutte»")
    out, note = merge(r, A(type="move_sl", new_sl=1234), "Ragazzi mettete lo SL a pareggio adesso", S, SYMS)
    check(out is r and "non usabile" in note, "risposta con prezzo inventato: vale la lettura del programma", note)
    s2 = dict(S, kw_ignore="VIP")
    r = parse_message("VIP: close now", s2, SYMS)
    out, _ = merge(r, A(type="close"), "VIP: close now", s2, SYMS)
    check(out["kind"] == "ignore", "le tue parole da ignorare valgono sempre, anche sull'AI")

    # --- quando chiedere all'AI
    def wa(text, trades=True, waiting=False, s=S):
        return worth_asking(parse_message(text, s, SYMS), text, s, trades, waiting)
    check(not wa("XAUUSD BUY 2345 SL 2338 TP 2350"), "segnale completo: nessuna attesa per l'AI")
    check(wa("GOLD BUY NOW"), "segnale senza SL (aspetta comunque i livelli): l'AI lo controlla")
    check(not wa("GOLD BUY NOW", s=dict(S, no_sl_mode="default")),
          "segnale senza SL che si apre subito con lo SL di base: non aspetta l'AI")
    check(wa("Move SL to entry"), "istruzione di gestione: l'AI la controlla")
    check(not wa("Good morning everyone ☀️"), "saluti: nessuna richiesta")
    check(wa("Lo stop lo mettiamo a 2341"), "possibile istruzione con operazioni aperte: l'AI la controlla")
    check(not wa("Lo stop lo mettiamo a 2341", trades=False), "senza operazioni aperte: nessuna richiesta")
    check(wa("Oro: vendiamo da 2365, stop sopra 2372, obiettivo 2355", trades=False),
          "possibile segnale scritto a parole: l'AI lo controlla")
    check(not wa("VIP: close now", s=dict(S, kw_ignore="VIP")), "parola da ignorare: nessuna richiesta")
    prompt = ai_reader.build_prompt("Close the sell", {"trades": [{"id": 3, "symbol": "XAUUSD", "side": "sell",
                                                                   "entry": 2365, "sl": 2372, "tps": [2355],
                                                                   "opened": "10:00", "positions": 1, "pending": 0,
                                                                   "text": "GOLD SELL 2365"}],
                                                       "recent": [("09:59", "GOLD SELL 2365")], "reply": None})
    check("id 3: XAUUSD SELL" in prompt and "NEW MESSAGE" in prompt and "Close the sell" in prompt,
          "all'AI arrivano le operazioni aperte del canale e il messaggio")


# =============================================================================== AI finta
class FakeHTTP:
    """Risponde come Gemini/OpenAI. answers: testo del messaggio → risposta JSON (dict) o funzione(prompt)."""

    def __init__(self):
        self.calls = []
        self.answers = {}
        self.models = ["models/gemini-2.5-flash", "models/gemini-2.5-flash-lite"]
        self.fail = None            # funzione(url, body) → (codice, json) o eccezione, per simulare errori
        self.delay = {}             # testo → secondi di attesa
        self.model_delay = {}       # pezzo del nome del modello → secondi di attesa
        self.timeouts = []          # quanto si è aspettato ogni richiesta all'AI
        self.lock = threading.Lock()

    def __call__(self, url, headers, body, timeout):
        with self.lock:
            self.calls.append((url, dict(headers), body))
        if self.fail:
            res = self.fail(url, body)
            if isinstance(res, Exception):
                raise res
            if res is not None:
                return res
        if url.endswith("/models?pageSize=1000"):
            return 200, {"models": [{"name": n, "supportedGenerationMethods": ["generateContent"]} for n in self.models]}
        if url.endswith("/models"):
            return 200, {"data": [{"id": "gpt-4.1-mini"}, {"id": "gpt-4o-mini"}]}
        self.timeouts.append(timeout)
        for part, secs in self.model_delay.items():
            if part in url:
                time.sleep(secs)
        prompt = (body["contents"][0]["parts"][0]["text"] if "contents" in body else body["messages"][1]["content"])
        if 'NEW MESSAGE:\n"""\n' not in prompt:        # il bot di Telegram (domanda libera)
            self.chats = getattr(self, "chats", 0) + 1
            if "contents" in body:
                return 200, {"candidates": [{"content": {"parts": [{"text": "OK"}]}}]}
            return 200, {"choices": [{"message": {"content": "OK"}}]}
        msg = prompt.split('NEW MESSAGE:\n"""\n', 1)[1].rsplit('\n"""', 1)[0]
        time.sleep(self.delay.get(msg, 0))
        ans = self.answers.get(msg, A(is_instruction=False, type="none", reason="nessuna istruzione"))
        if callable(ans):
            ans = ans(prompt)
        out = json.dumps(ans)
        if "contents" in body:
            return 200, {"candidates": [{"content": {"parts": [{"text": out}]}}]}
        return 200, {"choices": [{"message": {"content": out}}]}

    def asks(self):
        return [c for c in self.calls if ":generateContent" in c[0] or c[0].endswith("/chat/completions")]


class Eng:
    def __init__(self):
        self.logs = []
        self.ui = types.SimpleNamespace(on_log=lambda t, lv="info": self.logs.append((lv, t)))


async def reader_alone():
    eng = Eng()
    ai = AIReader(eng)
    http = FakeHTTP()
    ai.http = http
    s = dict(S, ai_key="AIzaFINTA-chiave-di-prova-123456", ai_provider="gemini")
    a = await ai.ask("Move SL to entry", {"trades": []}, s)
    check(a is not None and a["type"] == "none", "risposta di Gemini letta")
    url, headers, body = http.asks()[0]
    check("gemini-2.5-flash:generateContent" in url and "AIza" not in url and
          headers.get("x-goog-api-key") == s["ai_key"], "la chiave viaggia nell'intestazione, non nell'indirizzo")
    check(body["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 0} and
          body["generationConfig"]["temperature"] == 0 and body["generationConfig"]["responseMimeType"] ==
          "application/json" and "systemInstruction" in body, "risposta veloce (senza «pensare»), precisa, in JSON")
    check(ai.status(s)[0] == "ok" and "Gemini" in ai.status(s)[1], "stato: attivo")

    # --- limite al minuto sul primo modello: passa al secondo
    def per_minute(url, body):
        if "gemini-2.5-flash:" in url:
            return 429, {"error": {"code": 429, "message": "Resource has been exhausted (per minute)",
                                   "details": [{"retryDelay": "20s"}]}}
    http.fail = per_minute
    n = len(http.asks())
    a = await ai.ask("Move SL to entry", {"trades": []}, s)
    used = [c[0] for c in http.asks()[n:]]
    check(a is not None and "flash-lite" in used[-1] and 15 <= ai.model_pause["gemini-2.5-flash"] - time.time() <= 25,
          "limite al minuto: usa l'altro modello e riprova il primo dopo 20 s", used)

    # --- limite del giorno finito su tutti i modelli: pausa fino a domani, il programma va da solo
    daily = {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "You exceeded your current quota, "
                       "please check your plan and billing details. * Quota exceeded for metric: generativelanguage."
                       "googleapis.com/generate_content_free_tier_requests, limit: 20\nPlease retry in 37.4s.",
                       "details": [{"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [
                           {"quotaMetric": "generativelanguage.googleapis.com/generate_content_free_tier_requests",
                            "quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]},
                           {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "37s"}]}}
    http.fail = lambda url, body: (429, daily) if ":generateContent" in url else None
    ai.model_pause.clear()
    a = await ai.ask("Move SL to entry", {"trades": []}, s)
    check(a is None and not ai.available(s) and ai.pause_until > time.time() + 120 and
          any("in pausa" in t for _l, t in eng.logs), "richieste gratuite finite: in pausa fino a domani, lo scrive")
    check(ai.status(s)[0] == "warn" and "In pausa" in ai.status(s)[1], "stato: in pausa (con l'ora)")
    n = len(http.calls)
    a = await ai.ask("Move SL to entry", {"trades": []}, s)
    check(a is None and len(http.calls) == n, "in pausa: nessuna richiesta, nessuna attesa")
    http.fail = None
    ai.pause_until = 0
    ai.model_pause.clear()
    a = await ai.ask("Move SL to entry", {"trades": []}, s)
    check(a is not None and any("di nuovo attivo" in t for _l, t in eng.logs), "riprende da solo e lo scrive")

    # --- errori di rete: dopo 2 di fila pausa di 5 minuti
    http.fail = lambda url, body: NetError("[Errno 61] Connection refused") if ":generateContent" in url else None
    await ai.ask("Move SL to entry", {"trades": []}, s)
    check(ai.available(s), "un errore di rete: si riprova al messaggio dopo")
    await ai.ask("Move SL to entry", {"trades": []}, s)
    check(not ai.available(s) and 250 < ai.pause_until - time.time() <= 300, "due errori di fila: 5 minuti di pausa")
    http.fail = None
    ai.pause_until = 0

    # --- modello troppo lento: riposa 15 minuti e si usa il prossimo
    http.fail = lambda url, body: NetError("timed out") if "gemini-2.5-flash:" in url else None
    a = await ai.ask("Move SL to entry", {"trades": []}, s)
    check(a is not None and 800 < ai.model_pause["gemini-2.5-flash"] - time.time() <= 900 and ai.available(s),
          "modello troppo lento: si passa al prossimo, il primo riposa 15 minuti", ai.trace)
    check(ai.status(s)[0] == "ok", "dopo una lettura riuscita lo stato torna «attivo»")
    http.fail = None
    ai.model_pause.clear()
    ai.fails = 0

    # --- «pensiero» non accettato dal modello: riprova senza
    def no_thinking(url, body):
        if ":generateContent" in url and "thinkingConfig" in body["generationConfig"]:
            return 400, {"error": {"code": 400, "message": "thinking is not supported by this model"}}
    http.fail = no_thinking
    a = await ai.ask("Move SL to entry", {"trades": []}, s)
    check(a is not None, "modello senza «thinkingConfig»: riprova senza")
    http.fail = None

    # --- chiave rifiutata: il programma va da solo finché non cambi chiave
    http.fail = lambda url, body: (400, {"error": {"code": 400, "message": "API key not valid. Please pass a valid "
                                                   "API key.", "details": [{"reason": "API_KEY_INVALID"}]}})
    ai._models_for = None
    a = await ai.ask("Move SL to entry", {"trades": []}, s)
    check(a is None and not ai.available(s) and any("rifiutata" in t for _l, t in eng.logs),
          "chiave sbagliata: lo scrive e il programma legge da solo")
    check(ai.available(dict(s, ai_key="AIzaALTRA-chiave-di-prova-99999")), "con un'altra chiave riparte")
    check(not ai.available(dict(s, ai_key="")) and ai.status(dict(s, ai_key=""))[0] == "off",
          "senza chiave: spento, legge il programma")
    check(not ai.available(dict(s, ai_enabled=False)), "spento dall'interruttore")
    http.fail = None

    # --- ChatGPT: parametri non accettati e credito finito
    ai2 = AIReader(eng)
    http2 = FakeHTTP()
    ai2.http = http2
    so = dict(S, ai_key="sk-FINTA-chiave-di-prova-123456", ai_provider="openai")

    def no_temp(url, body):
        if url.endswith("/chat/completions") and "temperature" in body:
            return 400, {"error": {"message": "Unsupported value: 'temperature'", "param": "temperature"}}
    http2.fail = no_temp
    a = await ai2.ask("Move SL to entry", {"trades": []}, so)
    url, headers, body = http2.asks()[-1]
    check(a is not None and headers["Authorization"] == "Bearer " + so["ai_key"] and body["model"] == "gpt-4.1-mini"
          and body["response_format"] == {"type": "json_object"} and "temperature" not in body,
          "ChatGPT: chiave nell'intestazione, JSON, parametro non accettato tolto")
    http2.fail = lambda url, body: (429, {"error": {"message": "You exceeded your current quota",
                                                    "code": "insufficient_quota"}}) \
        if url.endswith("/chat/completions") else None
    a = await ai2.ask("Move SL to entry", {"trades": []}, so)
    check(a is None and not ai2.available(so) and "credito" in ai2.pause_why, "credito OpenAI finito: pausa e avviso")

    # --- chiave nuova (dicembre 2026): i 2.5 sono nell'elenco ma «non più disponibili»; si usano i 3.x
    ai4 = AIReader(eng)
    http4 = FakeHTTP()
    http4.models = ["models/gemini-2.5-flash", "models/gemini-2.5-flash-lite", "models/gemini-3.5-flash-lite",
                    "models/gemini-3.8-flash"]
    gone = {"error": {"code": 404, "status": "NOT_FOUND", "message": "This model models/gemini-2.5-flash is no "
                      "longer available to new users. Please update your code to use a newer model."}}
    http4.fail = lambda url, body: (404, gone) if "gemini-2.5" in url and ":generateContent" in url else None
    ai4.http = http4
    a = await ai4.ask("Move SL to entry", {"trades": []}, s)
    url, _h, body = http4.asks()[0]
    gen = body["generationConfig"]
    check(a is not None and "gemini-3.8-flash:" in url and "temperature" not in gen and
          gen["thinkingConfig"] == {"thinkingLevel": "minimal"},
          "modelli 3.x: il più nuovo per primo, senza temperatura (come chiede Google), «pensiero» minimo", (url, gen))
    http4.fail = lambda url, body: (404, gone) if ":generateContent" in url else None
    ai4._models_for = None
    try:
        await ai4.test("gemini", s["ai_key"])
        msg = ""
    except ValueError as e:
        msg = str(e)
    check("gemini-3.8-flash: ritirato" in msg and "gemini-2.5-flash: ritirato" in msg,
          "«Collega» che non riesce: dice cosa è successo con ogni modello", msg)
    http4.fail = lambda url, body: NetError("timed out") if "3.8" in url else None
    ai4._models_for = None
    res = await ai4.test("gemini", s["ai_key"])
    check("Funziona" in res and "gemini-3.5-flash-lite" in res, "«Collega»: se il primo modello è lento usa il "
          "prossimo", res)

    # --- velocità: ogni modello si aspetta quanto ci mette di solito (con margine); il più veloce per primo
    ai5 = AIReader(eng)
    check(ai5._limit("gemini-3.8-flash") == ai_reader.TIMEOUT == 8.0, "modello mai provato: si aspetta fino a 8 s")
    ai5.speed = {"gemini-3.8-flash": 7.0, "gemini-3.5-flash-lite": 1.5}
    check(ai5._order(["gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-2.0-flash"]) ==
          ["gemini-3.5-flash-lite", "gemini-2.0-flash", "gemini-3.8-flash"], "un modello lento va dopo quelli veloci")
    check(ai5._limit("gemini-3.8-flash") == ai_reader.MAX_WAIT == 12.0 and ai5._limit("gemini-3.5-flash-lite") == 5.0,
          "lento: si aspetta al massimo 12 s; veloce: 5 s (se si blocca si passa subito al prossimo)")
    ai5.speed = {"gemini-3.8-flash": 3.0, "gemini-3.5-flash-lite": 1.0}
    check(ai5._order(["gemini-3.8-flash", "gemini-3.5-flash-lite"]) == ["gemini-3.8-flash", "gemini-3.5-flash-lite"],
          "tutti veloci: si usa il migliore")
    http5 = FakeHTTP()
    http5.models = ["models/gemini-3.8-flash"]
    ai5.http = http5
    ai5.speed = {"gemini-3.8-flash": 6.5}
    a = await ai5.ask("Move SL to entry", {"trades": []}, s)
    check(a is not None and abs(http5.timeouts[-1] - 12.0) < 0.2 and ai5.speed["gemini-3.8-flash"] < 6.5,
          "un modello che ci mette 6,5 s viene aspettato (prima ci si arrendeva dopo 6 s) e la velocità si aggiorna",
          (http5.timeouts, ai5.speed))
    check("risponde in ~" in ai5.status(s)[1], "stato: dice in quanto risponde", ai5.status(s))

    def no_minimal(url, body):
        tc = (body.get("generationConfig") or {}).get("thinkingConfig") if ":generateContent" in url else None
        if tc and tc.get("thinkingLevel") == "minimal":
            return 400, {"error": {"code": 400, "message": "Thinking level MINIMAL is not supported for this model."}}
    http5.fail = no_minimal
    n = len(http5.asks())
    a = await ai5.ask("Move SL to entry", {"trades": []}, s)
    sent = [c[2]["generationConfig"].get("thinkingConfig") for c in http5.asks()[n:]]
    check(a is not None and sent == [{"thinkingLevel": "minimal"}, {"thinkingLevel": "low"}],
          "«pensiero» minimo non accettato: usa «low» (senza niente penserebbe a lungo)", sent)
    http5.fail = lambda url, body: NetError("timed out") if ":generateContent" in url else None
    r0 = parse_message("Move SL to entry", s)
    r1, note = await ai5.review(r0, "Move SL to entry", s, {"trades": []})
    check(r1 is r0 and note and note.startswith("non ha risposto (gemini-3.8-flash: troppo lento") and
          "vale la lettura del programma" in note, "l'AI non risponde: lo dice (in Attività), vale il programma", note)
    check(ai5.status(s)[0] == "warn" and "troppo lento" in ai5.status(s)[1], "stato: dice perché non ha risposto")
    http5.fail = None

    # --- «Collega» con un primo modello lento: prova gli altri e usa il più veloce
    ai6 = AIReader(eng)
    http6 = FakeHTTP()
    http6.models = ["models/gemini-3.8-flash", "models/gemini-3.5-flash-lite"]
    http6.answers["Ragazzi mettete lo SL a pareggio adesso 🔒"] = A(type="breakeven", reason="ordine ai membri")
    http6.model_delay = {"gemini-3.8-flash:": 0.4}
    ai6.http = http6
    old_fast = ai_reader.FAST
    ai_reader.FAST = 0.2                    # (nella realtà 5 s: qui si accorcia tutto)
    try:
        res = await ai6.test("gemini", s["ai_key"])
        first = ai6._order(ai6.models)[0]
    finally:
        ai_reader.FAST = old_fast
    check("Modello gemini-3.5-flash-lite" in res and "si usa il più veloce" in res and "pareggio" in res and
          first == "gemini-3.5-flash-lite" and ai6.last_model == "gemini-3.5-flash-lite",
          "«Collega»: primo modello lento → misura gli altri e nel lavoro usa il più veloce", res)

    # --- prova della chiave dalla pagina
    ai3 = AIReader(eng)
    http3 = FakeHTTP()
    http3.answers["Ragazzi mettete lo SL a pareggio adesso 🔒"] = A(type="breakeven", reason="ordine ai membri")
    ai3.http = http3
    res = await ai3.test("gemini", "AIzaFINTA-chiave-di-prova-123456")
    check("Funziona" in res and "pareggio" in res, "«Collega»: prova la chiave e mostra cosa ha capito", res)
    http3.fail = lambda url, body: (403, {"error": {"code": 403, "message": "API key not valid",
                                                    "status": "PERMISSION_DENIED"}})
    try:
        await ai3.test("gemini", "AIzaSBAGLIATA-chiave-di-prova-000")
        ok = False
    except ValueError as e:
        ok = "chiave" in str(e)
    check(ok, "«Collega» con una chiave sbagliata: lo dice")

    # --- «Collega» con Google lento: la chiave si collega lo stesso (per il bot), i canali restano al programma
    ai7 = AIReader(eng)
    http7 = FakeHTTP()
    http7.models = ["models/gemini-3.8-flash", "models/gemini-3.5-flash-lite"]
    http7.fail = lambda url, body: (NetError("timed out") if ":generateContent" in url and
                                    "NEW MESSAGE" in json.dumps(body) else None)
    ai7.http = http7
    res = await ai7.test("gemini", s["ai_key"])
    check("Collegata ✓" in res and "Bot di Telegram: funziona ✓" in res and "troppo lento" in res
          and ai7.reader_slow, "«Collega» con Google lento: collegata per il bot, i canali li legge il programma", res)
    http7.fail = None
    n = len(http7.asks())
    res = await ai7.test("gemini", s["ai_key"], reader=False)
    sent = [json.dumps(c[2]) for c in http7.asks()[n:]]
    check("Collegata ✓" in res and not ai7.reader_slow and len(sent) == 1 and "NEW MESSAGE" not in sent[0]
          and "spenta" in res, "lettura dei canali spenta: «Collega» prova solo il bot (subito)", (res, sent))
    http7.fail = lambda url, body: NetError("timed out") if ":generateContent" in url else None
    res = await ai7.test("gemini", s["ai_key"])
    check("Collegata ✓" in res and "non risponde" in res and ai7.reader_slow,
          "Google non risponde proprio (lento): la chiave è giusta e si collega, il bot risponde da solo", res)
    http7.fail = None
    st = dict(s, ai_enabled=False, ai_bot=True)
    check(ai7.status(st)[0] == "ok" and "bot di Telegram" in ai7.status(st)[1],
          "lettura dei canali spenta ma bot acceso: «Collegata», non «Spento»", ai7.status(st))
    st = dict(s, ai_enabled=False, ai_bot=False)
    check(ai7.status(st)[0] == "off", "tutto spento: «Spento»", ai7.status(st))


# =============================================================================== nel programma vero
async def engine():
    from app.engine import Engine
    from tests.test_offline import UI, FakeEA as _EA

    class FakeEA(_EA):
        def handle(self, kv):
            if kv["action"] == "QUOTE":
                p = self.price[kv["symbol"]]
                return {"ok": 1, "price": p, "msg": f"ask:{p} point:0.01"}
            return super().handle(kv)
    common = TMP / "Common/Files"
    ea = FakeEA(common)
    ea.price["XAUUSD.m"] = 2347.0          # 2 $ sopra l'entrata dei segnali: il pareggio (a 2345) è valido
    ea.write_state()
    ui = UI()
    eng = Engine(ui)
    eng.loop = asyncio.get_running_loop()
    eng.lock = asyncio.Lock()
    base = {k: v for k, v in DEFAULTS.items() if not k.startswith("tg_")}
    base.update({"mt5_dir": str(common), "dry_run": False, "max_trades_per_symbol": 99, "max_open_trades": 99,
                 "max_total_lots": 99, "ignore_duplicates": False, "days": list(range(7)), "zone_wait": False,
                 "multi_tp_mode": "first", "fixed_lot": 0.02, "min_sl_distance_pips": 0})
    eng.settings.update(base)
    eng.setup_bridge()
    eng.channels = {-1: "Canale", -2: "Altro"}
    eng.recent_ids = {-1: collections.deque(maxlen=50), -2: collections.deque(maxlen=50)}
    http = FakeHTTP()
    eng.ai.http = http
    asyncio.create_task(ea.run())
    await asyncio.sleep(0.2)
    eng.state = eng.bridge.read_state()
    mid = [10]

    async def say(text, reply=None, cid=-1):
        mid[0] += 1
        n0 = len(ea.received)
        await eng._handle(types.SimpleNamespace(id=mid[0], message=text, reply_to_msg_id=reply), cid, False)
        await asyncio.sleep(0.15)
        eng.state = eng.bridge.read_state()
        return ea.received[n0:]

    def acts(got, what):
        return [c for c in got if c["action"] == what]

    # --- senza chiave: nessuna richiesta, tutto come prima
    await say("XAUUSD BUY 2345 SL 2338 TP 2360")
    got = await say("Ragazzi mettete lo SL a pareggio adesso")
    check(acts(got, "MODIFY") and not http.calls, "senza chiave: nessuna richiesta all'AI, il programma fa da solo")
    got = await say("Proteggete il profitto: portate lo stop sul prezzo di ingresso")
    check(not acts(got, "MODIFY"), "(senza AI questa istruzione non viene capita)")
    ea.positions.clear()
    ea.orders.clear()
    await asyncio.sleep(0.1)
    eng.state = eng.bridge.read_state()

    eng.settings.update({"ai_key": "AIzaFINTA-chiave-di-prova-123456", "ai_provider": "gemini"})
    # --- segnale completo: si apre subito, senza AI
    got = await say("XAUUSD BUY 2345 SL 2338 TP 2360")
    check(len(acts(got, "OPEN")) == 1 and not http.asks(), "segnale completo: aperto subito, l'AI non viene chiamata")

    # --- istruzione che il lettore non capisce: la capisce l'AI
    t = "Proteggete il profitto: portate lo stop sul prezzo di ingresso"
    http.answers[t] = A(type="breakeven", reason="chiede di mettere lo SL all'entrata")
    got = await say(t)
    mods = acts(got, "MODIFY")
    check(len(mods) == 1 and abs(float(mods[0]["sl"]) - 2345.0) < 1e-6,
          "«portate lo stop sul prezzo di ingresso»: l'AI la capisce, SL all'entrata del canale", (got, ui.logs[-5:]))
    prompt = http.asks()[-1][2]["contents"][0]["parts"][0]["text"]
    check("OPEN TRADES" in prompt and "XAUUSD BUY" in prompt and "entry 2345" in prompt,
          "l'AI vede l'operazione aperta del canale", prompt[:300])
    check(any("Lettore AI:" in t_ and "capita" in t_ for _l, t_ in ui.logs) and
          "Lettore AI" in eng.journal[-1]["reading"], "in Attività e nel diario c'è cosa ha deciso l'AI")

    # --- prezzo scritto nel messaggio: nuovo SL
    t = "Lo stop lo mettiamo a 2341"
    http.answers[t] = A(type="move_sl", new_sl=2341)
    eng.positions_before = None
    got = await say(t)
    check([float(m["sl"]) for m in acts(got, "MODIFY")] == [2341.0], "«lo stop lo mettiamo a 2341»: nuovo SL", got)
    # --- prezzo inventato: non vale
    t = "Lo stop va a 2340 ragazzi"
    http.answers[t] = A(type="move_sl", new_sl=2339.5)
    got = await say(t)
    check(not acts(got, "MODIFY") and any("non usabile" in t_ for _l, t_ in ui.logs[-6:]),
          "prezzo inventato dall'AI: nessuna modifica", (got, ui.logs[-6:]))

    # --- messaggio che non è un'istruzione: l'AI lo blocca
    t = "Gold flying, close everything I told you yesterday was right"
    http.answers[t] = A(is_instruction=False, type="none", reason="si vanta del consiglio di ieri")
    got = await say(t)
    check(not acts(got, "CLOSE") and len(ea.positions) == 1, "l'AI blocca un «close» che non era un'istruzione", got)

    # --- sceglie l'operazione giusta: «chiudete il sell, il buy lasciatelo correre»
    ea.positions.clear()
    await asyncio.sleep(0.1)
    eng.state = eng.bridge.read_state()
    await say("XAUUSD SELL 2345 SL 2352 TP 2330")
    await say("XAUUSD BUY 2345 SL 2338 TP 2360")
    sell_t = next(t_ for t_, p in ea.positions.items() if p["side"] == "SELL")
    t = "chiudete il sell, il buy lasciatelo correre"

    def pick_sell(prompt):
        sid = re.search(r"- id (\d+): XAUUSD SELL", prompt).group(1)
        return A(type="close", targets=[int(sid)], reason="chiudere solo il sell")
    http.answers[t] = pick_sell
    got = await say(t)
    closes = acts(got, "CLOSE")
    check(len(closes) == 1 and int(closes[0]["ticket"]) == sell_t and
          [p["side"] for p in ea.positions.values()] == ["BUY"],
          "«chiudete il sell»: chiude solo il sell (il lettore da solo avrebbe chiuso l'ultimo, il buy)", got)

    # --- l'AI finisce le richieste: il programma continua da solo
    http.fail = lambda url, body: (429, {"error": {"code": 429, "message": "limit: 20 PerDay"}}) \
        if ":generateContent" in url else None
    got = await say("Ragazzi mettete lo SL a pareggio adesso")
    check(acts(got, "MODIFY") and not eng.ai.available(eng.settings.get()),
          "AI senza richieste: il programma esegue da solo (SL a pareggio)", got)
    n = len(http.calls)
    t0 = time.time()
    got = await say("Move SL to 2340")
    check(len(http.calls) == n and time.time() - t0 < 1.5, "AI in pausa: nessuna attesa sui messaggi dopo")
    http.fail = None
    eng.ai.pause_until = 0
    eng.ai.model_pause.clear()

    # --- l'AI va in errore (eccezione): vale il lettore
    http.fail = lambda url, body: RuntimeError("boom") if ":generateContent" in url else None
    got = await say("Move SL to 2339")
    check([float(m["sl"]) for m in acts(got, "MODIFY")] == [2339.0], "AI in errore: il programma esegue da solo", got)
    http.fail = None

    # --- ordine dei messaggi dello stesso canale; gli altri canali non aspettano
    ea.positions.clear()
    await asyncio.sleep(0.1)
    eng.state = eng.bridge.read_state()
    await say("XAUUSD BUY 2345 SL 2338 TP 2360")
    slow = "Stop a 2342 per tutti"
    http.answers[slow] = A(type="move_sl", new_sl=2342)
    http.delay[slow] = 1.0
    n0 = len(ea.received)
    mid[0] += 3
    m1 = types.SimpleNamespace(id=mid[0] - 2, message=slow, reply_to_msg_id=None)
    m2 = types.SimpleNamespace(id=mid[0] - 1, message="XAUUSD BUY 2346 SL 2339 TP 2361", reply_to_msg_id=None)
    m3 = types.SimpleNamespace(id=mid[0], message="EURUSD BUY 1.08 SL 1.075 TP 1.09", reply_to_msg_id=None)
    marks = {}

    async def run(m, cid, name):
        await eng._handle(m, cid, False)
        marks[name] = time.time()
    t0 = time.time()
    await asyncio.gather(run(m1, -1, "slow"), run(m2, -1, "after"), run(m3, -2, "other"))
    await asyncio.sleep(0.15)
    got = ea.received[n0:]
    order = [(c["action"], c.get("symbol")) for c in got if c["action"] in ("OPEN", "MODIFY")]
    check(marks["other"] - t0 < 0.8, "un altro canale non aspetta l'AI", marks["other"] - t0)
    i_mod = next(i for i, c in enumerate(order) if c[0] == "MODIFY")
    i_open = max(i for i, c in enumerate(order) if c == ("OPEN", "XAUUSD.m"))
    check(i_mod < i_open and marks["after"] >= marks["slow"],
          "stesso canale: il messaggio dopo aspetta quello che sta leggendo l'AI (ordine giusto)", order)

    # --- «Prova un messaggio» con il Lettore AI che non risponde: dice perché
    http.fail = lambda url, body: NetError("timed out") if ":generateContent" in url else None
    eng.ai.fails, eng.ai.pause_until = 0, 0
    eng.ai.model_pause.clear()
    out = await asyncio.to_thread(eng.test_message, "Move SL to entry", eng.settings.get())
    check("Lettore AI: non ha risposto (gemini-" in out and "troppo lento" in out,
          "«Prova un messaggio»: se l'AI non risponde dice perché, modello per modello", out)
    http.fail = None
    eng.ai.fails, eng.ai.pause_until = 0, 0
    eng.ai.model_pause.clear()
    http.answers["Move SL to entry"] = A(type="breakeven", reason="SL all'entrata")
    out = await asyncio.to_thread(eng.test_message, "Move SL to entry", eng.settings.get())
    check("Lettore AI: d'accordo" in out, "«Prova un messaggio»: mostra la lettura dell'AI", out)

    # --- «Prova un messaggio» senza chiave
    eng.settings.update({"ai_key": ""})
    check("Lettore AI" not in eng.test_message("Move SL to entry", eng.settings.get()),
          "«Prova un messaggio» senza chiave: come prima")


def network():
    """Collegamento vero (server locale): prima IPv4, così una rete IPv6 che non funziona non fa aspettare."""
    import http.server
    import socket as S

    class H(http.server.BaseHTTPRequestHandler):
        def _ok(self):
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}") if n else {}
            out = json.dumps({"ok": True, "got": body, "key": self.headers.get("x-goog-api-key")}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)
        do_GET = do_POST = _ok

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    real = S.getaddrinfo
    asked = []
    tried = []

    def fake_gai(host, port_, *a, **k):
        if host == "ai.prova":
            asked.append(host)
            # come un Mac con IPv6 «rotto»: Google dà per primo l'indirizzo IPv6 (qui non risponde nessuno)
            return [(S.AF_INET6, S.SOCK_STREAM, 6, "", ("::1", port_, 0, 0)),
                    (S.AF_INET, S.SOCK_STREAM, 6, "", ("127.0.0.1", port_))]
        return real(host, port_, *a, **k)
    real_sock = S.socket

    class Spy(real_sock):
        def connect(self, addr):
            tried.append(self.family)
            return super().connect(addr)
    S.getaddrinfo, ai_reader.socket.socket = fake_gai, Spy
    saved_proxy = {k: os.environ.pop(k) for k in list(os.environ) if k.lower() in ("http_proxy", "https_proxy",
                                                                                    "all_proxy", "no_proxy")}
    try:
        ai_reader._DNS.clear()
        t0 = time.time()
        code, data = ai_reader._http(f"http://ai.prova:{port}/v1/models/x:generateContent", {"x-goog-api-key": "K"},
                                     {"q": "ciao"}, 10)
        check(code == 200 and data["got"] == {"q": "ciao"} and data["key"] == "K" and time.time() - t0 < 3
              and tried[0] == S.AF_INET, "richiesta vera: prima IPv4, subito (niente attesa per IPv6)", (data, tried))
        code, _d = ai_reader._http(f"http://ai.prova:{port}/v1/models", {}, None, 10)
        check(code == 200 and asked == ["ai.prova"], "indirizzi ricordati: la seconda richiesta non li richiede",
              asked)
        ai_reader._DNS.clear()
        ai_reader._DNS[("ai.prova", port)] = (time.time() + 600, [
            (S.AF_INET, S.SOCK_STREAM, 6, "", ("127.0.0.1", 1)),          # indirizzo che non risponde
            (S.AF_INET, S.SOCK_STREAM, 6, "", ("127.0.0.1", port))])
        code, _d = ai_reader._http(f"http://ai.prova:{port}/v1/models", {}, None, 10)
        check(code == 200, "un indirizzo non risponde: passa subito al successivo")
        import ssl
        c = ai_reader._HTTPSConn("example.com", 443, timeout=3, context=ssl.create_default_context())
        check(c._create_connection is ai_reader._fast_connect, "anche le richieste sicure (https) usano IPv4 prima")
        check("IPv4" in ai_reader.net_check("ai.prova") and "IPv6" in ai_reader.net_check("ai.prova"),
              "prova del collegamento: dice come va IPv4 e IPv6", ai_reader.net_check("ai.prova"))
    finally:
        S.getaddrinfo, ai_reader.socket.socket = real, real_sock
        os.environ.update(saved_proxy)
        ai_reader._DNS.clear()
        srv.shutdown()


def main():
    pure()
    network()
    asyncio.run(reader_alone())
    asyncio.run(engine())
    print(f"TUTTI I {len(PASSED)} TEST DEL LETTORE AI SUPERATI")
    os._exit(0)


if __name__ == "__main__":
    main()
