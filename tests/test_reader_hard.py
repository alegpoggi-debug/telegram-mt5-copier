"""Banco di prova duro del lettore (3.48): centinaia di messaggi scritti come li scrivono i canali veri, in più lingue,
con frasi al negativo («non chiudete»), consigli generali, risultati, domande, SL e TP in pips, «buy above», emoji tra
le parole e i prezzi, chiusure a un prezzo, «SL a +20 pips», e le stesse istruzioni nella copia vera e nel Radar.
QT_QPA_PLATFORM=offscreen python -m tests.test_reader_hard
"""
import asyncio
import collections
import os
import sys
import tempfile
import types
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
os.environ["TGMT5_DATA"] = str(TMP / "data")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import radar  # noqa: E402
from app.parser import describe, parse_message  # noqa: E402
from app.settings import DEFAULTS  # noqa: E402

PASSED = []
S = dict(DEFAULTS)
SYMS = ["XAUUSD.m", "EURUSD.m", "GBPJPY.m", "US30.cash", "NAS100.cash", "BTCUSD", "USDJPY.m", "GBPUSD.m"]


def check(cond, name, detail=""):
    if not cond:
        raise AssertionError(f"FALLITO: {name} {detail}")
    PASSED.append(name)
    print("  ✓", name)


def close(a, b):
    return a is not None and b is not None and abs(a - b) < 1e-6


SIG1 = [
    ("XAUUSD BUY @ 2345.50\nSL 2338\nTP1 2350\nTP2 2355\nTP3 OPEN", "buy", "XAUUSD", 2345.5, 2338, [2350, 2355]),
    ("GOLD SELL NOW 2365/2368\n\n❌SL: 2372\n✅TP: 2360\n✅TP: 2355", "sell", "XAUUSD", 2365, 2372, [2360, 2355]),
    ("#XAUUSD 🔴SELL 2365\nStoploss 2372\nTakeprofit 2360", "sell", "XAUUSD", 2365, 2372, [2360]),
    ("BUY XAUUSD\nEntry: 2345 - 2342\nS/L: 2335\nT/P1: 2350\nT/P2: 2355", "buy", "XAUUSD", 2345, 2335, [2350, 2355]),
    ("Sell Gold @2365 sl@2372 tp@2360 tp@2355", "sell", "XAUUSD", 2365, 2372, [2360, 2355]),
    ("GOLD BUY 2345 SL 2338 TP 2350 / 2355 / 2360 / OPEN", "buy", "XAUUSD", 2345, 2338, [2350, 2355, 2360]),
    ("EURUSD BUY 1.0850 SL 1.0820 TP 1.0880 1.0910", "buy", "EURUSD", 1.085, 1.082, [1.088, 1.091]),
    ("US30 SELL 39500 SL 39650 TP 39350", "sell", "US30", 39500, 39650, [39350]),
    ("BTCUSD BUY 65,000 SL 64,200 TP 66,000", "buy", "BTCUSD", 65000, 64200, [66000]),
    ("GBPJPY SELL 191.50 SL 192.10 TP 190.90 TP 190.30", "sell", "GBPJPY", 191.5, 192.1, [190.9, 190.3]),
    ("Buy gold now\nEnter 2345\nSL 2338\nTp 2350", "buy", "XAUUSD", 2345, 2338, [2350]),
    ("GOLD 🟢 BUY ZONE 2345-2342\n🔴 SL 2335\n🎯 TP 2350\n🎯 TP 2355", "buy", "XAUUSD", 2345, 2335, [2350, 2355]),
    ("XAUUSD | BUY | 2345 | SL 2338 | TP 2350", "buy", "XAUUSD", 2345, 2338, [2350]),
    ("xauusd buy 2345 sl 2338 tp 2350", "buy", "XAUUSD", 2345, 2338, [2350]),
    ("Gold buy 2345\nStop 2338\nTarget 2350\nTarget 2355", "buy", "XAUUSD", 2345, 2338, [2350, 2355]),
    ("SELL GOLD 2365 SL 2372 TP1 2360 TP2 2355 TP3 2350 TP4 2345", "sell", "XAUUSD", 2365, 2372,
     [2360, 2355, 2350, 2345]),
    ("XAUUSD SELL 2365 (SL 2372) (TP 2360)", "sell", "XAUUSD", 2365, 2372, [2360]),
    ("Gold Sell Entry Price 2365 Stop Loss 2372 Take Profit 2360", "sell", "XAUUSD", 2365, 2372, [2360]),
    ("GOLD SELL 2365\nSL 2372 (70 pips)\nTP 2360 (50 pips)", "sell", "XAUUSD", 2365, 2372, [2360]),
    ("XAU/USD BUY 2345 SL 2338 TP 2350", "buy", "XAUUSD", 2345, 2338, [2350]),
    ("BUY GOLD AT 2345 SL AT 2338 TP AT 2350", "buy", "XAUUSD", 2345, 2338, [2350]),
    ("BUY GOLD 2345\nTP 2350\nTP 2355\nSL 2338", "buy", "XAUUSD", 2345, 2338, [2350, 2355]),
    ("Gold buy now @ 2345 ✅\nTp1. 2350\nTp2. 2355\nSl. 2338", "buy", "XAUUSD", 2345, 2338, [2350, 2355]),
    ("GOLD SELL @ 2365.5 – 2368.5\nSL 2372\nTP 2360", "sell", "XAUUSD", 2365.5, 2372, [2360]),
    ("🔥XAUUSD🔥\nSELL NOW\n@2365\nSL:2372\nTP:2360/2355/2350", "sell", "XAUUSD", 2365, 2372, [2360, 2355, 2350]),
    ("SELL XAUUSD 2365\nSL 2372\nTP 2360\nTP 2355\nTP 2350\nUse proper lot size 🙏", "sell", "XAUUSD", 2365, 2372,
     [2360, 2355, 2350]),
    ("Sell 2365 gold sl 2372 tp 2360", "sell", "XAUUSD", 2365, 2372, [2360]),
    ("SIGNAL ALERT 🚨\nPair: XAUUSD\nAction: SELL\nEntry: 2365\nStop Loss: 2372\nTake Profit 1: 2360\n"
     "Take Profit 2: 2355", "sell", "XAUUSD", 2365, 2372, [2360, 2355]),
    ("Pair: EUR/USD\nDirection: Long\nEntry: 1.0850\nSL: 1.0820\nTP: 1.0880", "buy", "EURUSD", 1.085, 1.082, [1.088]),
    ("XAUUSD SHORT 2365 SL 2372 TP 2360", "sell", "XAUUSD", 2365, 2372, [2360]),
    ("Gold 2365 sell\nsl 2372\ntp 2360", "sell", "XAUUSD", 2365, 2372, [2360]),
    ("NAS100 BUY 18250 SL 18180 TP 18320 TP 18400", "buy", "NAS100", 18250, 18180, [18320, 18400]),
    ("BUY GOLD 2345\nSL 2338\nTP 2350\nTP 2355\nTP 2360\n\nRisk 1%", "buy", "XAUUSD", 2345, 2338, [2350, 2355, 2360]),
    ("XAUUSD BUY 2345.00\nSL 2338.00\nTP 2350.00", "buy", "XAUUSD", 2345, 2338, [2350]),
    ("GOLD BUY\n\nEntry 2345\n\nSL 2338\n\nTP 2350", "buy", "XAUUSD", 2345, 2338, [2350]),
    ("Buy Limit XAUUSD 2340 SL 2332 TP 2348", "buy", "XAUUSD", 2340, 2332, [2348]),
    ("USDJPY SELL 151.20 SL 151.60 TP 150.80", "sell", "USDJPY", 151.2, 151.6, [150.8]),
    ("GBPUSD buy now 1.2650\nsl 1.2620\ntp 1.2680\ntp 1.2710", "buy", "GBPUSD", 1.265, 1.262, [1.268, 1.271]),
    ("XAUUSD BUY 2345\nSL 2338\nTP 2350 - 2355 - 2360", "buy", "XAUUSD", 2345, 2338, [2350, 2355, 2360]),
    ("XAUUSD 2345 BUY\nSL 2338\nTP 2350", "buy", "XAUUSD", 2345, 2338, [2350]),
    ("BUY XAUUSD 2345 SL 2338 TP 2350 TP 2355 TP 2360 TP 2365 TP 2370", "buy", "XAUUSD", 2345, 2338,
     [2350, 2355, 2360, 2365, 2370]),
    ("Sell Gold 2365\nSl 2372\nTp 2360\nTp 2355\n\nLot 0.05", "sell", "XAUUSD", 2365, 2372, [2360, 2355]),
    ("XAUUSD SELL 2365-2368\nSL 2372\nTP 2360,2355,2350", "sell", "XAUUSD", 2365, 2372, [2360, 2355, 2350]),
    ("GOLD SELL 2365 SL 2372 TP 2360 TP 2355 TP OPEN", "sell", "XAUUSD", 2365, 2372, [2360, 2355]),
    ("XAUUSD BUY 2345 sl 2338 tp1 2350 tp2 2355\n\n⚠️Move SL to BE after TP1", "buy", "XAUUSD", 2345, 2338,
     [2350, 2355]),
    ("BUY GOLD @2345 SL2338 TP2350", "buy", "XAUUSD", 2345, 2338, [2350]),
    ("Gold sell limit 2370\nStop loss 2378\nTake profit 2362", "sell", "XAUUSD", 2370, 2378, [2362]),
    ("XAUUSD\nBUY\n2345\nSL 2338\nTP 2350", "buy", "XAUUSD", 2345, 2338, [2350]),
    ("Entry Buy Gold 2345\nSl 2338\nTp 2350", "buy", "XAUUSD", 2345, 2338, [2350]),
    ("GOLD BUY NOW 2345\nSL 2338\nTP 2350\nTP 2355\nTP 2360\nTP 2365 🚀🚀", "buy", "XAUUSD", 2345, 2338,
     [2350, 2355, 2360, 2365]),
    ("XAUUSD BUY\nPrice: 2345\nSL: 2338\nTP: 2350\nRR 1:2", "buy", "XAUUSD", 2345, 2338, [2350]),
    ("XAUUSD BUY 2345\nSL : 2338\nTP : 2350", "buy", "XAUUSD", 2345, 2338, [2350]),
    ("EURUSD SELL 1.08500 SL 1.08800 TP 1.08200", "sell", "EURUSD", 1.085, 1.088, [1.082]),
    ("🟢 BUY XAUUSD 2345\n⛔️ SL 2338\n✅ TP1 2350\n✅ TP2 2355", "buy", "XAUUSD", 2345, 2338, [2350, 2355]),
    ("BUY XAUUSD 2345\nSL-2338\nTP-2350", "buy", "XAUUSD", 2345, 2338, [2350]),
    ("GOLD BUY 2345 SL 2338 TP 2350 Tp 2355 tP 2360", "buy", "XAUUSD", 2345, 2338, [2350, 2355, 2360]),
    ("Sell XAUUSD now at 2365\nSL 2372\nTP 2360", "sell", "XAUUSD", 2365, 2372, [2360]),
    ("BUY #GOLD 2345\nSL 2338\nTP 2350", "buy", "XAUUSD", 2345, 2338, [2350]),
    ("GOLD BUY ⬆️ 2345\nSL ⬇️ 2338\nTP ⬆️ 2350", "buy", "XAUUSD", 2345, 2338, [2350]),
    ("XAUUSD BUY 2345\nSL 2338\nTP 2350 (+50 pips)\nTP 2355 (+100 pips)", "buy", "XAUUSD", 2345, 2338,
     [2350, 2355]),
]

MGMT1 = [
    ("Move SL to 2345", "move_sl"),
    ("SL to entry", "breakeven"),
    ("Put SL at break even", "breakeven"),
    ("Close half and move SL to BE", "partial"),
    ("Take 50% profit", "partial"),
    ("Close now", "close"),
    ("Close gold now", "close"),
    ("Exit now", "close"),
    ("Exit all trades", "close"),
    ("Cancel the limit order", "cancel"),
    ("Delete pending orders", "cancel"),
    ("TP1 hit ✅ +50 pips", "tp_hit"),
    ("New TP 2370", "move_tp"),
    ("Modify TP2 to 2370", "move_tp"),
    ("SL moved to 2348", "move_sl"),
    ("Secure profits now and let the rest run", "partial"),
    ("Book 70% profit", "partial"),
    ("Close 30% and hold rest", "partial"),
    ("Breakeven now", "breakeven"),
    ("Move stop to 2350", "move_sl"),
    ("Trail SL to 2355", "move_sl"),
    ("Sell limit cancelled", "cancel"),
    ("Gold close all", "close"),
    ("Exit gold", "close"),
    ("Take profit now!", "close"),
    ("Close 1/2", "partial"),
    ("Close half position", "partial"),
    ("Close your gold trades now", "close"),
    ("Chiudete tutto adesso", "close"),
    ("Spostate lo SL a 2350", "move_sl"),
    ("Mettete SL a pareggio", "breakeven"),
    ("Chiudete metà e SL a pareggio", "partial"),
    ("Close all positions", "close"),
    ("Close the sell", "close"),
    ("Close buy now", "close"),
    ("Hit TP2 ✅✅", "tp_hit"),
    ("TP2 smashed 💰", "tp_hit"),
    ("Target 1 reached", "tp_hit"),
    ("Move SL to TP1", "move_sl"),
    ("SL 2350", "move_sl"),
    ("TP 2380", "move_tp"),
    ("Set stop loss at 2340", "move_sl"),
    ("Change SL to 2341", "move_sl"),
    ("Update SL 2342", "move_sl"),
    ("Remove the pending order", "cancel"),
    ("Cancel buy limit", "cancel"),
    ("Close 70%", "partial"),
    ("Partial close 50%", "partial"),
    ("Take some profits", "partial"),
    ("SL to BE", "breakeven"),
    ("Risk free now", "breakeven"),
    ("Set BE", "breakeven"),
    ("Move SL to cost", "breakeven"),
]

NONE1 = [
    "Gold is going to fly 🚀 buy the dip around 2340 maybe",
    "Who took the sell at 2365? 🙋‍♂️",
    "Yesterday buy gold 2345 sl 2338 tp 2350 hit ✅ +50 pips",
    "Our VIP members made +350 pips this week 🔥 join now t.me/xxx",
    "Market is closed today, no signals",
    "Be careful, high impact news at 14:30 (NFP)",
    "Close friends only 😂",
    "Don't close your trades yet, hold",
    "Do not move SL",
    "No need to close",
    "Non chiudete ancora",
    "If price breaks 2350 we will buy",
    "Wait for my signal",
    "Gold buy setup forming, wait for confirmation",
    "Possible sell from 2380 area, will update",
    "Sell gold 2365 sl 2372 tp 2360 — RESULT: +50 pips ✅",
    "Signal closed in profit ✅",
    "Closed at TP2 +100 pips",
    "Good morning traders ☀️ Gold analysis coming soon",
    "TP 2350 is very close",
    "SL is far from price, relax",
    "Don't cancel the order",
    "Hold your positions, don't close",
    "We are close to TP1",
    "Price is close to entry, be ready",
    "Never move your SL to entry too early",
    "Don't take partials here",
    "Keep holding, no breakeven yet",
    "Buy or sell? What do you think?",
    "Gold weekly outlook: bullish above 2340",
    "Sell signal from last week hit TP3 ✅✅✅",
    "Congratulations to everyone who followed the buy ✅ +80 pips",
    "Price near SL, hold tight",
    "Close to 2350 resistance, be careful",
    "Stop loss hit ❌ -30 pips, next one will be better",
    "SL hit",
    "Today 5 signals: 4 wins 1 loss",
    "Don't buy now, wait",
    "Avoid buying gold today",
    "Not a good time to sell",
    "Remember: always use SL",
    "Non spostate lo SL",
    "Non comprate adesso",
]

PIPS1 = [
    ("XAUUSD BUY 2345 SL: 30 pips TP: 50 pips", "buy", 30, [50]),
    ("GOLD SELL NOW\nSL 40 pips\nTP1 30 pips\nTP2 60 pips", "sell", 40, [30, 60]),
    ("EURUSD BUY 1.0850 SL 20 pips TP 40 pips", "buy", 20, [40]),
]

SIG2 = [
    ("XAUUSD 🔥 SELL\n\nSELL @ 2365 - 2368\n\nTP1 : 2362\nTP2 : 2358\nTP3 : 2350\n\nSL : 2375", "sell", "XAUUSD", 2365, 2375, [2362, 2358, 2350], "market"),
    ("GOLD BUY 2345\nSL 2338\nTP 2350\nTP 2355\n\n📌 Not financial advice", "buy", "XAUUSD", 2345, 2338, [2350, 2355], "market"),
    ("GOLD BUY NOW 2345\nDon't forget SL 2338\nTP 2350", "buy", "XAUUSD", 2345, 2338, [2350], "market"),
    ("SELL GOLD 2365 SL 2372 TP 2360 TP 2355 TP 2350\n\nNo SL no trade 🙏", "sell", "XAUUSD", 2365, 2372, [2360, 2355, 2350], "market"),
    ("GOLD BUY LIMIT 2340-2338 SL 2332 TP 2348", "buy", "XAUUSD", 2340, 2332, [2348], "limit"),
    ("XAUUSD SELL STOP 2355 SL 2362 TP 2348", "sell", "XAUUSD", 2355, 2362, [2348], "stop"),
    ("GOLD BUY ABOVE 2350 SL 2343 TP 2357", "buy", "XAUUSD", 2350, 2343, [2357], "stop"),
    ("GOLD SELL BELOW 2340 SL 2347 TP 2333", "sell", "XAUUSD", 2340, 2347, [2333], "stop"),
    ("Gold Buy 2345 🎯2350 🎯2355 🛑2338", "buy", "XAUUSD", 2345, 2338, [2350, 2355], "market"),
    ("BUY GOLD 2345/2340\nSL 2335\nTP 2350/2355/2360", "buy", "XAUUSD", 2345, 2335, [2350, 2355, 2360], "market"),
    ("BUY XAUUSD\n@2345\nTp 2350\nTp 2355\nSl 2338\n\nGood luck", "buy", "XAUUSD", 2345, 2338, [2350, 2355], "market"),
    ("XAUUSD (GOLD) BUY 2345 SL 2338 TP 2350", "buy", "XAUUSD", 2345, 2338, [2350], "market"),
    ("GOLD BUY 2345 SL 2338 TP 2350 (1:2)", "buy", "XAUUSD", 2345, 2338, [2350], "market"),
    ("GOLD BUY 2345 - SL 2338 - TP 2350", "buy", "XAUUSD", 2345, 2338, [2350], "market"),
    ("SELL GOLD\nEntry Zone: 2365.00 - 2368.00\nStop Loss: 2372.00\nTarget 1: 2360.00\nTarget 2: 2355.00", "sell", "XAUUSD", 2365, 2372, [2360, 2355], "market"),
    ("SELL GOLD 2365\nSL 2372\nTP1 2360\nTP2 2355\nTP3 2350\nTP4 2340\nTP5 OPEN", "sell", "XAUUSD", 2365, 2372, [2360, 2355, 2350, 2340], "market"),
    ("XAUUSD.\nSELL.\n2365.\nSL. 2372.\nTP. 2360.", "sell", "XAUUSD", 2365, 2372, [2360], "market"),
    ("BUY GOLD 2345 sl:2338 tp:2350 tp:2355", "buy", "XAUUSD", 2345, 2338, [2350, 2355], "market"),
    ("GBP/JPY SELL @ 191.500 SL 192.100 TP 190.900", "sell", "GBPJPY", 191.5, 192.1, [190.9], "market"),
    ("EURUSD BUY 1.08500\nSL 1.08200 (30 pips)\nTP 1.08800 (30 pips)", "buy", "EURUSD", 1.085, 1.082, [1.088], "market"),
    ("GOLD BUY 2345\nSL 2338\nTP 2350\n\nBuy again at 2340 if it drops", "buy", "XAUUSD", 2345, 2338, [2350], "market"),
    ("Gold sell 2365 2368 sl 2372 tp 2360", "sell", "XAUUSD", 2365, 2372, [2360], "market"),
    ("XAU BUY 2345 SL 2338 TP 2350", "buy", "XAUUSD", 2345, 2338, [2350], "market"),
    ("Free signal: BUY GOLD 2345 SL 2338 TP 2350", "buy", "XAUUSD", 2345, 2338, [2350], "market"),
    ("GOLD BUY @ 2345\nSL @ 2338\nTP @ 2350", "buy", "XAUUSD", 2345, 2338, [2350], "market"),
    ("BUY 📈 GOLD 2345\nSL 📉 2338\nTP 📈 2350", "buy", "XAUUSD", 2345, 2338, [2350], "market"),
    ("Gold: Buy\nEntry: 2345\nSL: 2338\nTP: 2350", "buy", "XAUUSD", 2345, 2338, [2350], "market"),
    ("GOLD BUY 2345\nSTOP LOSS 2338\nTAKE PROFIT 1 2350\nTAKE PROFIT 2 2355", "buy", "XAUUSD", 2345, 2338, [2350, 2355], "market"),
    ("GOLD SELL 2365\nSL 2372\nTP 2360\n\nSL 70 pips, TP 50 pips", "sell", "XAUUSD", 2365, 2372, [2360], "market"),
    ("NEW SIGNAL 📢\nXAUUSD BUY\nEntry 2345\nSL 2338\nTP1 2350\nTP2 2355", "buy", "XAUUSD", 2345, 2338, [2350, 2355], "market"),
    ("GOLD BUY 2345 (2342)\nSL 2335\nTP 2350", "buy", "XAUUSD", 2345, 2335, [2350], "market"),
    ("Buy gold 2345 sl 2338 tp 2350 tp 2355 tp 2360 tp open", "buy", "XAUUSD", 2345, 2338, [2350, 2355, 2360], "market"),
    ("GOLD BUY RANGE 2345 TO 2342\nSL 2335\nTP 2350", "buy", "XAUUSD", 2345, 2335, [2350], "market"),
]

MGMT2 = [
    ("Close half and move SL to 2350", "partial"),
    ("TP1 hit ✅ move SL to entry", "breakeven"),
    ("TP1 hit, close 50% and SL to BE", "partial"),
    ("Guys close now 🙏", "close"),
    ("Close gold at 2350", "move_tp"),
    ("Set TP at 2380 and SL at 2340", "levels"),
    ("SL now 2340", "move_sl"),
    ("Move SL 2340", "move_sl"),
    ("SL moved to entry", "breakeven"),
    ("Move SL to +20 pips", "breakeven"),
    ("Sell limit 2370 cancelled ❌", "cancel"),
    ("Order cancelled, price ran away", "cancel"),
    ("Close all trades now, market is crazy", "close"),
    ("Close sell now in profit", "close"),
    ("Exit now!", "close"),
    ("Close everything", "close"),
    ("Close", "close"),
    ("Close!!!", "close"),
    ("Chiudete", "close"),
    ("Chiudere tutto", "close"),
    ("Spostate lo stop loss a 2350", "move_sl"),
    ("Prendete il 50% di profitto", "partial"),
    ("Incassate metà", "partial"),
    ("Close 50% and let it run", "partial"),
    ("Take partials now", "partial"),
    ("Move stop loss to break even", "breakeven"),
    ("Put stop at entry", "breakeven"),
]

NONE2 = [
    "Buy gold now? 🤔",
    "I will send buy signal soon",
    "Buy signal coming in 5 minutes, be ready",
    "Next signal: GOLD BUY around 2340, waiting for confirmation",
    "Who is ready for gold buy? 🔥",
    "Sell gold 2365 ✅ TP 2360 HIT +50 pips 💰",
    "📊 Results: Gold buy 2345 → TP 2350 ✅",
    "Gold is close to our entry",
    "Market close in 1 hour",
    "Market closes at 23:00",
    "Close call! Price almost hit our SL",
    "Close one 😅",
    "Stay away from gold today",
    "No trades today, high volatility",
    "Don't buy gold now",
    "Never trade without SL",
    "Buying pressure is strong above 2340",
    "Sellers are in control",
    "Gold buyers 🔥🔥",
    "Long weekend ahead, no signals Monday",
    "Short break, back in 10 minutes",
    "Gold 2345 now",
    "Price now 2345",
    "Entry was 2345",
    "SL was 2338, TP 2350 hit",
    "Exit strategy explained in the video",
    "Breakeven is important for risk management",
]

SIG3 = [
    ("ORO COMPRA 2345\nSL 2338\nTP 2350", "buy", "XAUUSD", 2345, 2338, [2350]),
    ("XAUUSD VENTA 2365\nStop Loss 2372\nObjetivo 2360", "sell", "XAUUSD", 2365, 2372, [2360]),
    ("XAUUSD ACHAT 2345\nSL 2338\nObjectif 2350", "buy", "XAUUSD", 2345, 2338, [2350]),
    ("XAUUSD COMPRA 2345\nSL 2338\nALVO 2350", "buy", "XAUUSD", 2345, 2338, [2350]),
    ("XAUUSD شراء ٢٣٤٥\nSL ٢٣٣٨\nTP ٢٣٥٠", "buy", "XAUUSD", 2345, 2338, [2350]),
    ("الذهب بيع 2365\nستوب 2372\nهدف 2360", "sell", "XAUUSD", 2365, 2372, [2360]),
    ("XAUUSD BUY\nEntrada 2345\nSL 2338\nTP 2350", "buy", "XAUUSD", 2345, 2338, [2350]),
    ("ORO VENDI 2365 SL 2372 TP 2360", "sell", "XAUUSD", 2365, 2372, [2360]),
    ("GOLD BUY 2345\nSL 2338\nTP1 2350\nTP2 2355\nTP3 2360\n\nEntry 2: 2340", "buy", "XAUUSD", 2345, 2338, [2350, 2355, 2360]),
    ("XAUUSD 🟢BUY🟢\n\n⚡️Entry: 2345\n⚡️SL: 2338\n⚡️TP: 2350", "buy", "XAUUSD", 2345, 2338, [2350]),
    ("XAUUSD BUY 2345 ✅\n\nTP 2350 ✅\nTP 2355\nSL 2338", "buy", "XAUUSD", 2345, 2338, [2350, 2355]),
    ("GOLD\nBuy Now\nEntry Price : 2345.5\nStoploss : 2338.5\nTakeprofit 1 : 2350.5\nTakeprofit 2 : 2355.5", "buy", "XAUUSD", 2345.5, 2338.5, [2350.5, 2355.5]),
    ("XAUUSD BUY 2345\nSL 2338\nTP 2350\nTP 2355\n\n⚠️ Risk only 1-2% per trade", "buy", "XAUUSD", 2345, 2338, [2350, 2355]),
    ("BUY XAUUSD 2345 SL 2338 TP 2350 TP 2355 . Manage your risk", "buy", "XAUUSD", 2345, 2338, [2350, 2355]),
    ("XAUUSD BUY NOW\nBUY @ 2345\nSL 2338\nTP 2350", "buy", "XAUUSD", 2345, 2338, [2350]),
]

MGMT3 = [
    ("Cerrar todo ahora", "close"),
    ("Mover SL a 2350", "move_sl"),
    ("SL a breakeven", "breakeven"),
    ("Fermez tout", "close"),
    ("Close all positions immediately", "close"),
    ("TP1 ✅✅ +50 pips. Move SL to entry", "breakeven"),
    ("Take 50% profit and move SL to entry", "partial"),
    ("Close all gold positions", "close"),
    ("Cancel all pending orders", "cancel"),
]

NONE3 = [
    "Next week we start the new VIP season 🎉",
    "Buy the course now 50% off",
    "Sell your old phone and buy gold 😂",
    "Close the door when you leave 😂",
    "No SL hit today 💪",
    "Gold TP1 done ✅ congrats team",
    "Which pair do you want: GOLD or EURUSD?",
    "Tomorrow: CPI at 14:30",
    "Buy low, sell high 😎",
]


def corpus():
    bad = []
    for lst in (SIG1, SIG2, SIG3):
        for item in lst:
            text, side, sym, entry, sl, tps = item[:6]
            ot = item[6] if len(item) > 6 else None
            r = parse_message(text, S, SYMS)
            ok = (r["kind"] == "signal" and r["side"] == side and (r["symbol"] or "").startswith(sym)
                  and close(r["entry"], entry) and close(r["sl"], sl) and (ot is None or r["order_type"] == ot)
                  and len(r["tps"]) == len(tps) and all(close(a, b) for a, b in zip(r["tps"], tps)))
            if not ok:
                bad.append((text, describe(r)))
    n = len(SIG1) + len(SIG2) + len(SIG3)
    check(not bad, f"{n} segnali: direzione, simbolo, entrata, SL e tutti i TP giusti", bad)
    bad = []
    for text, side, slp, tpp in PIPS1:
        r = parse_message(text, S, SYMS)
        if not (r["kind"] == "signal" and r["side"] == side and r.get("sl_pips") == slp and r.get("tp_pips") == tpp):
            bad.append((text, describe(r)))
    check(not bad, f"{len(PIPS1)} segnali con SL e TP in pips", bad)
    bad = []
    for lst in (MGMT1, MGMT2, MGMT3):
        for text, kind in lst:
            r = parse_message(text, S, SYMS)
            if r["kind"] != kind:
                bad.append((text, r["kind"], kind))
    check(not bad, f"{len(MGMT1) + len(MGMT2) + len(MGMT3)} istruzioni di gestione del tipo giusto", bad)
    bad = []
    for lst in (NONE1, NONE2, NONE3):
        for text in lst:
            r = parse_message(text, S, SYMS)
            if r["kind"] not in ("none", "ignore", "tp_hit"):
                bad.append((text, describe(r)))
    check(not bad, f"{len(NONE1) + len(NONE2) + len(NONE3)} messaggi che NON sono istruzioni: nessuna azione", bad)
    # dettagli
    r = parse_message("Close half and move SL to 2350", S, SYMS)
    check(r["percent"] == 50 and r.get("also_new_sl") == 2350, "metà + nuovo SL", r)
    r = parse_message("Move SL to +20 pips", S, SYMS)
    check(r.get("be_offset_pips") == 20, "SL a +20 pips", r)
    r = parse_message("Close 1/3", S, SYMS)
    check(r["kind"] == "partial" and r["percent"] == 33, "chiudi 1/3", r)
    r = parse_message("Close gold at 2350", S, SYMS)
    check(r.get("new_tp") == 2350, "chiudere a 2350 = TP a 2350", r)
    r = parse_message("Don't close, move SL to 2350", S, SYMS)
    check(r["kind"] == "move_sl" and r["new_sl"] == 2350, "«non chiudete, spostate lo SL»: solo il nuovo SL", r)
    r = parse_message("Don't close your trades yet, hold", S, SYMS)
    check(r["kind"] == "ignore" and "negativo" in r["info"], "frase al negativo: lo spiega", r)


async def engine():
    """Le letture nuove nella copia vera: SL in pips, metà + nuovo SL, pareggio + 20 pips, «buy above»."""
    from app.engine import Engine
    from tests.test_offline import UI, FakeEA as _EA

    class FakeEA(_EA):                    # con il prezzo attuale (QUOTE)
        def handle(self, kv):
            if kv["action"] == "QUOTE":
                p = self.price[kv["symbol"]]
                return {"ok": 1, "price": p, "msg": f"ask:{p} point:0.01"}
            return super().handle(kv)
    common = TMP / "Common/Files"
    ea = FakeEA(common)
    ea.price["XAUUSD.m"] = 2345.0
    ea.write_state()
    ui = UI()
    eng = Engine(ui)
    eng.loop = asyncio.get_running_loop()
    eng.lock = asyncio.Lock()
    base = {k: v for k, v in DEFAULTS.items() if not k.startswith("tg_")}
    base.update({"mt5_dir": str(common), "dry_run": False, "max_trades_per_symbol": 99, "max_open_trades": 99,
                 "max_total_lots": 99, "ignore_duplicates": False, "days": list(range(7)), "zone_wait": False,
                 "multi_tp_mode": "split", "fixed_lot": 0.02})
    eng.settings.update(base)
    eng.setup_bridge()
    eng.channels = {-1: "Canale"}
    eng.recent_ids = {-1: collections.deque(maxlen=50)}
    asyncio.create_task(ea.run())
    await asyncio.sleep(0.2)
    eng.state = eng.bridge.read_state()
    mid = [10]

    async def say(text, reply=None):
        mid[0] += 1
        n0 = len(ea.received)
        await eng._handle(types.SimpleNamespace(id=mid[0], message=text, reply_to_msg_id=reply), -1, False)
        await asyncio.sleep(0.15)
        eng.state = eng.bridge.read_state()
        return ea.received[n0:]

    got = await say("XAUUSD BUY 2345 SL: 30 pips TP: 50 pips")
    op = [c for c in got if c["action"] == "OPEN"]
    check(len(op) == 1 and float(op[0]["sl_points"]) == 300 and float(op[0]["tp_points"]) == 500 and
          float(op[0]["sl"]) == 0, "SL e TP in pips: il ponte li calcola dal prezzo vero (300 e 500 punti)", op)
    got = await say("GOLD BUY ABOVE 2350 SL 2343 TP 2357")
    op = [c for c in got if c["action"] == "OPEN"]
    check(len(op) == 1 and op[0]["otype"] == "STOP" and float(op[0]["price"]) == 2350,
          "«buy above 2350»: ordine buy stop a 2350 (non a mercato sotto)", op)
    ea.price["XAUUSD.m"] = 2352.0
    got = await say("GOLD BUY ABOVE 2350 SL 2343 TP 2357")
    op = [c for c in got if c["action"] == "OPEN"]
    check(len(op) == 1 and op[0]["otype"] == "MARKET", "«buy above 2350» col prezzo già a 2352: entra a mercato", op)
    ea.price["XAUUSD.m"] = 2358.0
    got = await say("GOLD BUY ABOVE 2350 SL 2343 TP 2357")
    op = [c for c in got if c["action"] == "OPEN"]
    check(len(op) == 1 and op[0]["otype"] == "STOP", "prezzo già oltre il TP: resta l'ordine (non entra tardi)", op)
    ea.price["XAUUSD.m"] = 2345.0
    ea.positions.clear()
    ea.orders.clear()
    await asyncio.sleep(0.1)
    eng.settings.update({"fixed_lot": 0.1, "multi_tp_mode": "first"})
    await say("XAUUSD BUY 2345 SL 2338 TP 2360")
    ea.price["XAUUSD.m"] = 2352.0
    await asyncio.sleep(0.1)
    eng.state = eng.bridge.read_state()
    got = await say("Close half and move SL to 2346.5")
    closes = [c for c in got if c["action"] == "CLOSE"]
    mods = [c for c in got if c["action"] == "MODIFY"]
    check(len(closes) == 1 and float(closes[0]["volume"]) == 0.05 and len(mods) == 1 and float(mods[0]["sl"]) == 2346.5,
          "«chiudete metà e SL a 2346.5»: chiude metà e sposta lo SL", (got, ui.logs[-4:]))
    got = await say("Move SL to +20 pips")
    mods = [c for c in got if c["action"] == "MODIFY"]
    entry = 2345.0
    check(len(mods) == 1 and abs(float(mods[0]["sl"]) - (entry + 2.0)) < 0.011,
          "«SL a +20 pips»: SL all'entrata + 20 pips (2 dollari sull'oro)", (mods, ui.logs[-3:]))
    n0 = len(ea.received)
    await say("Don't close your trades yet, hold")
    check(not [c for c in ea.received[n0:] if c["action"] in ("CLOSE", "CANCEL")], "«Don't close yet»: non chiude")


def radar_sim():
    """Il Radar fa lo stesso: SL in pips e «SL a +20 pips»."""
    t0 = 1_780_000_000 // 86400 * 86400 + 86400 * 3 + 8 * 3600
    up = [(t0 + i * 60, 2345 + i * 0.05, 2345 + i * 0.05 + 0.05, 2345 + i * 0.05 - 0.05, 2345 + i * 0.05, 20)
          for i in range(200)]
    top = up[-1][4]
    down = [(t0 + (200 + i) * 60, top - i * 0.1, top - i * 0.1 + 0.05, top - i * 0.1 - 0.05, top - i * 0.1, 20)
            for i in range(300)]
    s = dict(DEFAULTS, days=list(range(7)), zone_wait=False, multi_tp_mode="first")
    msgs = [{"id": 1, "t": t0 + 60, "utc": t0 + 60, "text": "XAUUSD BUY NOW\nSL 30 pips\nTP 300 pips",
             "reply_to": None, "edited": False},
            {"id": 2, "t": t0 + 150 * 60, "utc": t0 + 150 * 60, "text": "Move SL to +20 pips", "reply_to": None,
             "edited": False}]
    sig, rmsgs, st, _eq = radar.analyze(msgs, s, lambda raw: "XAUUSD", lambda sym: up + down,
                                        spreads={"XAUUSD": 0.2}, points={"XAUUSD": 0.01})
    a = sig[0]
    check(a.entry_p is not None and a.status == "vinto" and abs(a.exit_p - (a.entry_p + 2.0)) < 0.3,
          "Radar: SL in pips e poi «SL a +20 pips» chiude a +20 pips", (a.status, a.entry_p, a.exit_p, a.exit_reason))


def main():
    corpus()
    asyncio.run(engine())
    radar_sim()
    print(f"TUTTI I {len(PASSED)} TEST DEL LETTORE (BANCO DURO) SUPERATI")


if __name__ == "__main__":
    main()
