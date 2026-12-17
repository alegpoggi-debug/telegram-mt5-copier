"""Test del lettore con tanti formati di canali diversi (come scrivono i canali nuovi) e dei segnali in due messaggi
(«GOLD BUY NOW» e poi SL e TP nel messaggio dopo), nella copia vera e nel Radar.
QT_QPA_PLATFORM=offscreen python -m tests.test_reader
"""
import asyncio
import collections
import os
import sys
import tempfile
import time
import types
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
os.environ["TGMT5_DATA"] = str(TMP / "data")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import radar  # noqa: E402
from app.parser import LEVELS_WAIT, parse_message  # noqa: E402
from app.settings import DEFAULTS  # noqa: E402

PASSED = []
S = dict(DEFAULTS)
X = "XAUUSD"


def check(cond, name, detail=""):
    if not cond:
        raise AssertionError(f"FALLITO: {name} {detail}")
    PASSED.append(name)


SIG = [
 ("XAUUSD BUY 2345-2340\nTP1: 2350\nTP2: 2355\nTP3: 2360\nSL: 2335", ("buy", X, 2345, 2340, 2335, [2350, 2355, 2360])),
 ("🟢 GOLD BUY NOW @2345\n\n🎯TP1 2348\n🎯TP2 2352\n🎯TP3 2360\n❌SL 2338", ("buy", X, 2345, None, 2338, [2348, 2352, 2360])),
 ("SELL XAUUSD 2365/2368\nTP 2360\nTP 2355\nTP OPEN\nSL 2373", ("sell", X, 2365, 2368, 2373, [2360, 2355])),
 ("XAUUSD 🔴SELL🔴 2365\n\n✅TP1:2360\n✅TP2:2355\n\n⛔️SL:2372", ("sell", X, 2365, None, 2372, [2360, 2355])),
 ("Gold buy 2345 2342\nSl 2338\nTp 2348\nTp 2350\nTp 2355\nTp 2360", ("buy", X, 2345, 2342, 2338, [2348, 2350, 2355, 2360])),
 ("BUY GOLD @ 2345.50\nSTOP LOSS @ 2340.00\nTAKE PROFIT @ 2350.00", ("buy", X, 2345.5, None, 2340, [2350])),
 ("XAU/USD Buy Limit 2330\nSL 2322\nTP 2338 / 2345 / 2355", ("buy", X, 2330, None, 2322, [2338, 2345, 2355])),
 ("#XAUUSD SELL 2365 – 2370 🔻\nT/P 1 ➡️ 2360\nT/P 2 ➡️ 2355\nS/L ➡️ 2375", ("sell", X, 2365, 2370, 2375, [2360, 2355])),
 ("GOLD SELL 2365\nSL: 2372 (70 pips)\nTP1: 2360 (50 pips)\nTP2: 2355 (100 pips)", ("sell", X, 2365, None, 2372, [2360, 2355])),
 ("𝗫𝗔𝗨𝗨𝗦𝗗 𝗕𝗨𝗬 𝟮𝟯𝟰𝟱\n𝗦𝗟 𝟮𝟯𝟯𝟴\n𝗧𝗣 𝟮𝟯𝟱𝟬", ("buy", X, 2345, None, 2338, [2350])),
 ("𝐆𝐎𝐋𝐃 𝐒𝐄𝐋𝐋 𝐍𝐎𝐖 2365\n𝐒𝐋 2372\n𝐓𝐏 2360\n𝐓𝐏 2355", ("sell", X, 2365, None, 2372, [2360, 2355])),
 ("Gold Buy Now\nEntry: 2345\nSL: 2338\nTP: 2350 - 2355 - 2360", ("buy", X, 2345, None, 2338, [2350, 2355, 2360])),
 ("XAUUSD | BUY | 2345 | SL 2338 | TP 2352", ("buy", X, 2345, None, 2338, [2352])),
 ("BUY XAUUSD\nEntry: 2345 - 2342\nTargets: 2350, 2355, 2360\nStop: 2335", ("buy", X, 2345, 2342, 2335, [2350, 2355, 2360])),
 ("XAUUSD BUY 2345 SL:2338 TP:2348,2352,2360", ("buy", X, 2345, None, 2338, [2348, 2352, 2360])),
 ("XAUUSD SELL\n@2365\nSL 2372\nTP1 2360\nTP2 2355", ("sell", X, 2365, None, 2372, [2360, 2355])),
 ("Sell gold now 2365\nTarget 2360\nTarget 2355\nStoploss 2372", ("sell", X, 2365, None, 2372, [2360, 2355])),
 ("GOLD 🔥 SELL 2365 🔥\n\nTP¹ 2360\nTP² 2355\nSL 2372", ("sell", X, 2365, None, 2372, [2360, 2355])),
 ("XAUUSD BUY 2345~2342\nSL 2338\nTP 2350", ("buy", X, 2345, 2342, 2338, [2350])),
 ("XAUUSD BUY 2345\nTP 2348 2352 2360\nSL 2338", ("buy", X, 2345, None, 2338, [2348, 2352, 2360])),
 ("ORO COMPRA 2345\nSL 2338\nTP 2350", ("buy", X, 2345, None, 2338, [2350])),
 ("XAUUSD LONG 2345 SL 2338 TP 2352", ("buy", X, 2345, None, 2338, [2352])),
 ("Gold buy zone 2345-2340\nSL 2335\nTP 2350", ("buy", X, 2345, 2340, 2335, [2350])),
 ("EURUSD SELL 1.0850\nSL 1.0880\nTP 1.0820\nTP 1.0800", ("sell", "EURUSD", 1.085, None, 1.088, [1.082, 1.08])),
 ("GBPJPY BUY 191.20 SL 190.70 TP 191.70", ("buy", "GBPJPY", 191.2, None, 190.7, [191.7])),
 ("US30 BUY 39000 SL 38900 TP 39200", ("buy", "US30", 39000, None, 38900, [39200])),
 ("NAS100 SELL 18200\nSL 18260\nTP 18150\nTP 18100", ("sell", "NAS100", 18200, None, 18260, [18150, 18100])),
 ("BTCUSD BUY 65000 SL 64000 TP 67000", ("buy", "BTCUSD", 65000, None, 64000, [67000])),
 ("GOLD SELL LIMIT 2370-2375 SL 2380 TP 2360", ("sell", X, 2370, 2375, 2380, [2360])),
 ("XAUUSD BUY NOW\nSL 2338\nTP 2350\nTP 2355", ("buy", X, None, None, 2338, [2350, 2355])),
 ("XAUUSD 2345 BUY\nSL 2338\nTP 2350", ("buy", X, 2345, None, 2338, [2350])),
 ("BUY NOW 2345 XAUUSD\nSL 2338\nTP 2350", ("buy", X, 2345, None, 2338, [2350])),
 ("XAUUSD BUY 2345\nTP1-2350\nSL-2338", ("buy", X, 2345, None, 2338, [2350])),
 ("Gold Buy Now 2345 - 2341\n\nTP 1 : 2348\nTP 2 : 2351\nTP 3 : 2354\nTP 4 : 2360\n\nSL : 2335", ("buy", X, 2345, 2341, 2335, [2348, 2351, 2354, 2360])),
 ("XAUUSD BUY\nEntry 2345\nSL 2338\nTP1 2348\nTP2 2352\nTP3 open", ("buy", X, 2345, None, 2338, [2348, 2352])),
 ("XAUUSD 📈 BUY 📈 2345\nSL 2338\nTP 2350", ("buy", X, 2345, None, 2338, [2350])),
 ("XAUUSD SELL NOW 2365-2368 🔻\nSL 2372\nTP 2362\nTP 2358\nTP 2350\n\nGOOD LUCK TEAM 💪", ("sell", X, 2365, 2368, 2372, [2362, 2358, 2350])),
 ("BUY XAUUSD 2345\n\nTP: 2350\nSL: 2338\n\nUse proper lot size, risk 1%", ("buy", X, 2345, None, 2338, [2350])),
 ("XAUUSD BUY 2345\nSL 2338\nTP 2350\nJoin our VIP for more signals 👉 t.me/goldvip", ("buy", X, 2345, None, 2338, [2350])),
 ("Gold sell @2365 & 2370\nSL 2376\nTP 2358", ("sell", X, 2365, 2370, 2376, [2358])),
 ("XAUUSD\nAction: BUY\nEntry Price: 2345\nStop Loss: 2338\nTake Profit 1: 2350\nTake Profit 2: 2355", ("buy", X, 2345, None, 2338, [2350, 2355])),
 ("Pair: XAUUSD\nType: Sell\nOpen: 2365\nSL: 2372\nTP: 2358", ("sell", X, 2365, None, 2372, [2358])),
 ("XAUUSD SELL 2365\nTP1 2360\nTP2 2355\nTP3 2350\nSL 2372\n\n⚠️Use 1-2% risk only", ("sell", X, 2365, None, 2372, [2360, 2355, 2350])),
 ("XAUUSD buy 2345\nSL 2338\nTP 2350\nTP 2355\nTP 2360\nTP 2370\nTP 2380", ("buy", X, 2345, None, 2338, [2350, 2355, 2360, 2370, 2380])),
 ("GOLD BUY 2345 / 2340\nSL 2336\nTP 2350 / 2355", ("buy", X, 2345, 2340, 2336, [2350, 2355])),
 ("XAUUSD BUY (2345 - 2340)\nSL (2335)\nTP (2350) (2355)", ("buy", X, 2345, 2340, 2335, [2350, 2355])),
 ("XAUUSD vende 2365\nSL 2372\nTP 2358", ("sell", X, 2365, None, 2372, [2358])),
 ("GOLD VENDITA 2365\nSL 2372\nTP 2358", ("sell", X, 2365, None, 2372, [2358])),
 ("GOLD ACQUISTO 2345\nSL 2338\nTP 2350", ("buy", X, 2345, None, 2338, [2350])),
 ("XAUUSD COMPRA ORA 2345\nSTOP LOSS 2338\nTAKE PROFIT 1 2350\nTAKE PROFIT 2 2355", ("buy", X, 2345, None, 2338, [2350, 2355])),
 ("XAUUSD BUY 2345\nSL 2338\nTP 2350\nTP 2355\n\n(Not financial advice)", ("buy", X, 2345, None, 2338, [2350, 2355])),
 ("XAUUSD BUY 2345\nSL 2338\nTP1 2350\nTP2 2355\nTP3 2360\n\nMove SL to BE after TP1", ("buy", X, 2345, None, 2338, [2350, 2355, 2360])),
 ("Gold sell now 2365 2368\n\nTp 2362\nTp 2358\nTp 2354\n\nSl 2373", ("sell", X, 2365, 2368, 2373, [2362, 2358, 2354])),
 ("XAUUSD SELL 2365.50\nSL: 2372.50\nTP: 2360.50", ("sell", X, 2365.5, None, 2372.5, [2360.5])),
 ("SELL GOLD 2365\nSL 2372\nTP 2360\nTP 2355\nLot 0.05", ("sell", X, 2365, None, 2372, [2360, 2355])),
 ("xauusd sell now 2365\nsl 2372\ntp 2360", ("sell", X, 2365, None, 2372, [2360])),
 ("XAUUSD 2365 SELL NOW\nSL 2372\nTP 2360", ("sell", X, 2365, None, 2372, [2360])),
 ("Buy Gold\n➡️ 2345\n🛑 2338\n🎯 2350\n🎯 2355", ("buy", X, 2345, None, 2338, [2350, 2355])),
 ("XAUUSD Buy 2345\nSL ↓ 2338\nTP ↑ 2350", ("buy", X, 2345, None, 2338, [2350])),
 ("GOLD SELL STOP 2360\nSL 2367\nTP 2350", ("sell", X, 2360, None, 2367, [2350])),
 ("XAUUSD BUYSTOP 2350 SL 2343 TP 2360", ("buy", X, 2350, None, 2343, [2360])),
 ("XAUUSD SELLLIMIT 2370 SL 2377 TP 2360", ("sell", X, 2370, None, 2377, [2360])),
 ("GOLD SHORT 2365\nSTOP 2372\nTARGET 2358", ("sell", X, 2365, None, 2372, [2358])),
 ("XAUUSD BUY\n\nEntry: 2345\nSL: 2338 (-70 pips)\nTP1: 2350 (+50 pips)\nTP2: 2355 (+100 pips)", ("buy", X, 2345, None, 2338, [2350, 2355])),
 ("XAU BUY 2345\nSL 2338\nTP 2350", ("buy", X, 2345, None, 2338, [2350])),
 ("XAUUSD.m BUY 2345 SL 2338 TP 2350", ("buy", X, 2345, None, 2338, [2350])),
 ("💰XAUUSD💰\nBUY 2345\nSL 2338\nTP 2350", ("buy", X, 2345, None, 2338, [2350])),
 ("XAUUSD\nBUY NOW\n2345\nSL 2338\nTP 2350", ("buy", X, 2345, None, 2338, [2350])),
 ("XAUUSD SELL 2365\n\nTP 1️⃣ 2360\nTP 2️⃣ 2355\nSL 2372", ("sell", X, 2365, None, 2372, [2360, 2355])),
 ("XAUUSD BUY 2345\nSL 2338\nTP 2350\nTP 2355\nTP 2360\n\nRisk: 1%\nRR 1:3", ("buy", X, 2345, None, 2338, [2350, 2355, 2360])),
 ("GOLD BUY NOW 2345-2342\nSL 2338\n\nTP 2348\nTP 2351\nTP 2355\nTP 2360\n\nFollow risk management 🛡", ("buy", X, 2345, 2342, 2338, [2348, 2351, 2355, 2360])),
]
MGMT = [
 ("TP1 hit +30 pips ✅ move SL to entry", "breakeven"),
 ("Close half and move SL to BE", "partial"),
 ("Close now", "close"),
 ("Secure profits now", "partial"),
 ("Set breakeven", "breakeven"),
 ("Put SL at entry", "breakeven"),
 ("SL to entry price", "breakeven"),
 ("Cancel the limit order", "cancel"),
 ("Delete pending order", "cancel"),
 ("Close gold now", "close"),
 ("Close 50% now", "partial"),
 ("Take partial profits and move SL to breakeven", "partial"),
 ("Move SL to 2348", "move_sl"),
 ("Change TP2 to 2370", "move_tp"),
 ("Trail SL to 2352", "move_sl"),
 ("Book some profit now", "partial"),
 ("Close all gold trades", "close"),
 ("Exit now", "close"),
 ("Chiudete tutto ora", "close"),
 ("Chiudete metà e SL a pareggio", "partial"),
 ("Spostate lo stop a 2348", "move_sl"),
 ("TP2 HIT ✅✅ +80 PIPS", "tp_hit"),
 ("Limit order cancelled", "cancel"),
 ("SL BE", "breakeven"),
 ("Move stop loss to 2348", "move_sl"),
 ("Breakeven now", "breakeven"),
 ("Close early +40 pips", "close"),
 ("Close your buy now", "close"),
 ("Close sell", "close"),
 ("Take profit now", "close"),
 ("Hold and move SL to 2350", "move_sl"),
 ("New SL 2350", "move_sl"),
 ("SL: entry", "breakeven"),
 ("Raise SL to 2350", "move_sl"),
]
NONE = [
 "SL hit ❌", "Stop loss hit", "SL hit -70 pips", "Gold running +50 pips 🔥", "Hold", "Activated ✅",
 "Buy limit activated", "Market is volatile, be careful",
 "Yesterday XAUUSD BUY 2345 SL 2338 TP 2360 ✅ hit +150 pips",
 "Gold analysis: price may buy from 2340 zone if it breaks 2350, target 2370",
 "Wait for my signal", "Get ready for the next signal 🔥", "Good morning traders ☀️",
 "Next target 2370 🔥 running +100 pips", "Who is ready for gold?", "London session open",
 "NFP today, be careful with your lot size",
 "Last week: 45 signals, 38 wins ✅ +1200 pips", "Profit: +350 pips this week 💰",
 "XAUUSD BUY 2345 TP1 ✅ TP2 ✅ TP3 ✅ +150 pips",
 "Gold buy signal was a success 🔥 +100 pips",
 "Do not enter now, wait for the price at 2340",
 "Our members made $5000 today with XAUUSD buy",
 "Buy setup forming, I will send entry soon",

 "Closed in profit ✅ +60 pips",
 "Stopped out",
 "Price closed above 2350, bullish",
]

SIG2 = [
 ("🔥 XAUUSD 🔥\n\n🟢 BUY : 2345 - 2341\n\n🔴 SL : 2336\n\n💰 TP1 : 2348\n💰 TP2 : 2352\n💰 TP3 : 2358\n💰 TP4 : OPEN", ("buy", X, 2345, 2341, 2336, [2348, 2352, 2358])),
 ("GOLD (XAUUSD)\nSELL NOW\nEntry : 2365.5\nSL : 2372.5\nTP1 : 2361\nTP2 : 2356\nTP3 : 2350", ("sell", X, 2365.5, None, 2372.5, [2361, 2356, 2350])),
 ("XAUUSD SELL 2365\nSL 2372\nTP 2360-2355-2350", ("sell", X, 2365, None, 2372, [2360, 2355, 2350])),
 ("Buy XAUUSD @ 2345/2342\nSL @ 2338\nTP @ 2350/2355/2360", ("buy", X, 2345, 2342, 2338, [2350, 2355, 2360])),
 ("XAUUSD BUY 2345\nSTOPLOSS 2338\nTAKEPROFIT 2350", ("buy", X, 2345, None, 2338, [2350])),
 ("XAUUSD\nBUY LIMIT 2330-2327\nSL 2322\nTP 2338\nTP 2345", ("buy", X, 2330, 2327, 2322, [2338, 2345])),
 ("SELL GOLD NOW 2365\n\n𝐓𝐏 1 : 2360\n𝐓𝐏 2 : 2355\n𝐒𝐋 : 2372", ("sell", X, 2365, None, 2372, [2360, 2355])),
 ("GOLD SELL NOW 2365\nSL 2372\nTP1 2360 TP2 2355 TP3 2350", ("sell", X, 2365, None, 2372, [2360, 2355, 2350])),
 ("XAUUSD BUY NOW 2345 SL 2338 TP1 2348 TP2 2352 TP3 2360", ("buy", X, 2345, None, 2338, [2348, 2352, 2360])),
 ("GBPUSD BUY 1.2650\nSL 1.2620\nTP1 1.2680\nTP2 1.2710", ("buy", "GBPUSD", 1.265, None, 1.262, [1.268, 1.271])),
 ("USDJPY SELL 155.20\nSL 155.60\nTP 154.80", ("sell", "USDJPY", 155.2, None, 155.6, [154.8])),
 ("XAGUSD BUY 29.50\nSL 29.20\nTP 29.90", ("buy", "XAGUSD", 29.5, None, 29.2, [29.9])),
 ("GOLD buy now 2345\n\nSL: 2338\nTP: 2348\nTP: 2352\nTP: 2360\n\n⚠️ Don't forget to use SL!", ("buy", X, 2345, None, 2338, [2348, 2352, 2360])),
 ("Xauusd sell now 2365 2369\n\nSl 2374\n\nTp 2361\nTp 2357\nTp 2350\nTp 2340", ("sell", X, 2365, 2369, 2374, [2361, 2357, 2350, 2340])),
 ("📉 SELL XAUUSD @ 2365\n🎯 TP: 2360 | 2355 | 2350\n🛑 SL: 2372", ("sell", X, 2365, None, 2372, [2360, 2355, 2350])),
 ("XAUUSD — BUY — 2345\nSL — 2338\nTP — 2350", ("buy", X, 2345, None, 2338, [2350])),
 ("Gold Buy 2345 SL 2338 Tp 2350 Tp 2355", ("buy", X, 2345, None, 2338, [2350, 2355])),
 ("#GOLD #BUY 2345\n#SL 2338\n#TP 2350", ("buy", X, 2345, None, 2338, [2350])),
 ("XAUUSD BUY ✅\nEntry: 2345\nTP1: 2350\nTP2: 2355\nSL: 2338", ("buy", X, 2345, None, 2338, [2350, 2355])),
 ("XAU/USD SELL\nEntry: 2365 – 2368\nTake Profit 1 – 2360\nTake Profit 2 – 2355\nStop Loss – 2373", ("sell", X, 2365, 2368, 2373, [2360, 2355])),
 ("SELL XAUUSD 2365\nTP 2360\nTP 2355\nTP 2350\nSL 2372 (Strict)", ("sell", X, 2365, None, 2372, [2360, 2355, 2350])),
 ("XAUUSD BUY 2345\nSL 2338\nTP 2350\nTP 2355\nTP 2360\nTP 2370 (Swing)", ("buy", X, 2345, None, 2338, [2350, 2355, 2360, 2370])),
 ("ORO - VENDI ORA a 2365\nStop Loss: 2372\nTake Profit: 2358 e 2350", ("sell", X, 2365, None, 2372, [2358, 2350])),
 ("XAUUSD COMPRA LIMIT 2330\nSL 2322\nTP 2340", ("buy", X, 2330, None, 2322, [2340])),
 ("XAUUSD VENTA 2365\nSL 2372\nTP 2358", ("sell", X, 2365, None, 2372, [2358])),
 ("XAUUSD VENDA 2365\nSL 2372\nTP 2358", ("sell", X, 2365, None, 2372, [2358])),
 ("XAUUSD ACHAT 2345\nSL 2338\nTP 2350", ("buy", X, 2345, None, 2338, [2350])),
 ("XAUUSD VENTE 2365\nSL 2372\nTP 2358", ("sell", X, 2365, None, 2372, [2358])),
 ("XAUUSD KAUFEN 2345\nSL 2338\nTP 2350", ("buy", X, 2345, None, 2338, [2350])),
 ("XAUUSD SELL @ 2365.00\nSL: 2372.00\nTP: 2360.00\nTP: 2355.00\nTP: 2350.00", ("sell", X, 2365, None, 2372, [2360, 2355, 2350])),
 ("GOLD SELL ZONE 2365-2370\nSL 2375\nTP 2360\nTP 2355", ("sell", X, 2365, 2370, 2375, [2360, 2355])),
 ("SELL XAUUSD\nPrice: 2365\nS/L: 2372\nT/P: 2358", ("sell", X, 2365, None, 2372, [2358])),
 ("XAUUSD BUY 2345 🔺\nSL: 2338 🔻\nTP: 2352 🔺", ("buy", X, 2345, None, 2338, [2352])),
 ("BUY XAUUSD 2345\nSL 2338\nTP 2350\n\n📊 Risk:Reward 1:2", ("buy", X, 2345, None, 2338, [2350])),
 ("US30 SELL 39200-39250\nSL 39350\nTP 39050\nTP 38900", ("sell", "US30", 39200, 39250, 39350, [39050, 38900])),
 ("GER40 BUY 18500 SL 18440 TP 18580", ("buy", "GER40", 18500, None, 18440, [18580])),
 ("ETHUSD BUY 3500 SL 3420 TP 3600", ("buy", "ETHUSD", 3500, None, 3420, [3600])),
 ("XAUUSD SELL LIMIT @2370\nSL 2378\nTP 2362\nTP 2355", ("sell", X, 2370, None, 2378, [2362, 2355])),
 ("XAUUSD SELL STOP @ 2358\nSL 2365\nTP 2350", ("sell", X, 2358, None, 2365, [2350])),
 ("XAUUSD\nBuy Now : 2345\nSL : 2338\nTP : 2350", ("buy", X, 2345, None, 2338, [2350])),
 ("XAUUSD\n🔴 SELL 2365\nSL 2372\nTP 2360", ("sell", X, 2365, None, 2372, [2360])),
 ("GOLD SELL\n\nEntry Zone 👉 2365-2370\nSL 👉 2375\nTP1 👉 2360\nTP2 👉 2355", ("sell", X, 2365, 2370, 2375, [2360, 2355])),
 ("XAUUSD BUY\nEntry: 2345\nSL: 2338\nTP: 2350\nTP: 2355\nTP: 2360\nTP: 2365\nTP: 2370\nTP: 2380", ("buy", X, 2345, None, 2338, [2350, 2355, 2360, 2365, 2370, 2380])),
 ("XAUUSD buy 2345\nsl 2338\ntp 2350\ntp 2355\n\nTrade at your own risk", ("buy", X, 2345, None, 2338, [2350, 2355])),
 ("XAUUSD BUY (Scalp) 2345\nSL 2340\nTP 2348", ("buy", X, 2345, None, 2340, [2348])),
 ("XAUUSD BUY 2345\nSL 2338\nTP 2350\n\nLot size: 0.01 per $100", ("buy", X, 2345, None, 2338, [2350])),
 ("XAUUSD BUY 2345 ‼️\n\nSL 2338\nTP 2350\nTP 2355\n\nDon't miss it 🚀", ("buy", X, 2345, None, 2338, [2350, 2355])),
 ("XAUUSD H1 BUY 2345\nSL 2338\nTP 2350", ("buy", X, 2345, None, 2338, [2350])),
 ("XAUUSD M15 SELL 2365\nSL 2372\nTP 2358", ("sell", X, 2365, None, 2372, [2358])),
]
MG2 = [
 ("Move SL to 2350 now", "move_sl"), ("Set SL at 2350", "move_sl"), ("Close everything now", "close"),
 ("Close 70%", "partial"), ("Take 50% profit", "partial"), ("Move SL to TP1", "move_sl"),
 ("SL to TP1 ✅", "move_sl"), ("Sposta lo SL al TP1", "move_sl"), ("TP 2350 hit ✅ +50 pips", "tp_hit"),
 ("Put SL to breakeven", "breakeven"), ("Cancel all pending orders", "cancel"), ("Close half", "partial"),
]
NO2 = [
 "XAUUSD BUY 2345 ✅ TP1 HIT +30 pips", "XAUUSD SELL from 2365 closed in profit +70 pips 🔥",
 "Gold went up 300 pips today 🚀 buy signal from 2345 was perfect", "We are going to buy gold soon",
 "Should we buy or sell gold?", "Buy or sell?",
 "📊 Gold daily analysis: support 2340, resistance 2360. Bias: buy above 2345",
 "VIP members: XAUUSD BUY 2345 SL 2338 TP 2350 hit ✅✅✅", "Free signal for today 👇",
 "Signal 1: XAUUSD BUY +120 pips ✅\nSignal 2: XAUUSD SELL +80 pips ✅", "Price is at 2345 now",
 "Gold sell setup: wait for 2370 then sell", "SL hit at 2338 ❌", "Stop loss hit 2338",
]
SIG += SIG2
MGMT += MG2
NONE += NO2


def corpus():
    bad = []
    for text, (side, sym, e, e2, sl, tps) in SIG:
        r = parse_message(text, S)
        got = (r["kind"], r["side"], r["symbol"], r["entry"], r["entry2"], r["sl"], r["tps"])
        exp = ("signal", side, sym, float(e) if e is not None else None, float(e2) if e2 is not None else None,
               float(sl), [float(x) for x in tps])
        if got != exp:
            bad.append((text, got, exp))
    check(not bad, f"{len(SIG)} segnali scritti in modi diversi: entrata, fascia, SL e tutti i TP giusti", bad)
    bad = [(t, parse_message(t, S)["kind"], k) for t, k in MGMT if parse_message(t, S)["kind"] != k]
    check(not bad, f"{len(MGMT)} istruzioni di gestione riconosciute", bad)
    bad = [(t, parse_message(t, S)["kind"]) for t in NONE if parse_message(t, S)["kind"] not in ("none", "ignore", "tp_hit")]
    check(not bad, f"{len(NONE)} messaggi che non sono istruzioni: mai segnali né comandi", bad)
    # dettagli
    r = parse_message("EURUSD BUY 1,0850\nSL 1,0820\nTP 1,0880", S)
    check((r["entry"], r["sl"], r["tps"]) == (1.085, 1.082, [1.088]), "virgola decimale nel forex", r)
    r = parse_message("BTCUSD BUY 65,000\nSL 64,000\nTP 67,500", S)
    check((r["entry"], r["sl"], r["tps"]) == (65000.0, 64000.0, [67500.0]), "virgola delle migliaia", r)
    r = parse_message("XAUUSD BUY 2,345.50\nSL 2,338\nTP 2,350", S)
    check((r["entry"], r["sl"], r["tps"]) == (2345.5, 2338.0, [2350.0]), "migliaia con decimali", r)
    r = parse_message("XAUUSD BUY LIMIT 2330\nSL 2322\nTP 2340", S)
    check(r["order_type"] == "limit", "BUY LIMIT: ordine pendente")
    r = parse_message("XAUUSD BUYSTOP 2350 SL 2343 TP 2360", S)
    check(r["order_type"] == "stop", "BUYSTOP attaccato: ordine stop")
    r = parse_message("XAUUSD BUY NOW 2345\nSL 2338\nTP 2350", S)
    check(r["order_type"] == "market", "BUY NOW: a mercato")
    for text in ("XAUUSD BUY NOW", "GOLD SELL NOW 🔥", "BUY GOLD NOW"):
        r = parse_message(text, S)
        check(r["kind"] == "signal" and r["sl"] is None, f"«{text}» da solo è un segnale (SL e TP arrivano dopo)", r)
    for text, sl, tps in (("SL 2338\nTP 2350\nTP 2355", 2338.0, [2350.0, 2355.0]),
                          ("Sl: 2338\nTp1: 2350\nTp2: 2355\nTp3: 2360", 2338.0, [2350.0, 2355.0, 2360.0]),
                          ("🛑 2338\n🎯 2350\n🎯 2355", 2338.0, [2350.0, 2355.0])):
        r = parse_message(text, S)
        check(r["kind"] == "levels" and r["sl"] == sl and r["tps"] == tps, f"solo livelli: «{text[:20]}»", r)
    for text in ("SL 2338 hit ❌", "TP 2350 ✅ SL 2338", "I will buy gold now", "Gold buy", "buy now?"):
        check(parse_message(text, S)["kind"] in ("none", "ignore", "tp_hit"), f"non istruzione: «{text}»")


async def two_messages():
    """«XAUUSD BUY NOW» e poi «SL … TP … TP …»: la copia vera aspetta i livelli e apre con quelli."""
    from app.engine import Engine
    from tests.test_zone import UI, FakeEA
    common = TMP / "Common/Files"
    ea = FakeEA(common)
    ea.bid, ea.ask = 2345.00, 2345.20
    ea.write_state()
    ui = UI()
    eng = Engine(ui)
    eng.loop = asyncio.get_running_loop()
    eng.lock = asyncio.Lock()
    base = {k: v for k, v in DEFAULTS.items() if not k.startswith("tg_")}
    base.update({"mt5_dir": str(common), "dry_run": False, "max_trades_per_symbol": 99, "max_open_trades": 99,
                 "max_total_lots": 99, "ignore_duplicates": False, "days": list(range(7)), "zone_wait": False,
                 "multi_tp_mode": "split", "fixed_lot": 0.02,
                 "instant_entry": False})     # «entra subito» spento: qui si prova l'attesa dei livelli (test_mofx l'altro)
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
        await asyncio.sleep(0.1)
        eng.state = eng.bridge.read_state()
        return ea.opens(n0)

    opened = await say("XAUUSD BUY NOW")
    check(not opened and -1 in eng.waiting, "«XAUUSD BUY NOW» senza SL: non apre subito, aspetta i livelli")
    check(any("aspetto" in x for x in ui.logs[-3:]), "lo dice nel registro", ui.logs[-3:])
    opened = await say("SL 2338\nTP 2350\nTP 2355")
    check(len(opened) == 2 and {float(o["sl"]) for o in opened} == {2338.0} and
          sorted(float(o["tp"]) for o in opened) == [2350.0, 2355.0] and opened[0]["side"] == "BUY",
          "con il messaggio dopo apre: SL 2338, una posizione per TP 2350 e 2355", opened)
    check(-1 not in eng.waiting, "niente più in attesa")
    # i livelli arrivati troppo tardi non aprono niente e non toccano altre operazioni
    await say("XAUUSD SELL NOW")
    eng.waiting[-1]["t"] -= LEVELS_WAIT + 5
    n0 = len(ea.received)
    opened = await say("SL 2352\nTP 2340")
    check(not opened and not [c for c in ea.received[n0:] if c["action"] == "MODIFY"],
          "livelli dopo più di 3 minuti: non apre e non tocca le altre operazioni")
    # «SL 2338» da solo completa il segnale (TP: come da impostazioni, aperto senza TP)
    await say("GOLD BUY NOW 2345")
    opened = await say("SL 2338")
    check(len(opened) == 1 and float(opened[0]["sl"]) == 2338.0, "anche solo «SL 2338» completa il segnale", opened)
    # livelli dalla parte sbagliata: non apre
    await say("XAUUSD BUY NOW")
    opened = await say("SL 2360\nTP 2340")
    check(not opened, "SL e TP dalla parte sbagliata: non apre")
    # con «Segnali senza SL: usa lo SL predefinito» apre subito come prima
    eng.settings.update({"no_sl_mode": "default"})
    opened = await say("XAUUSD BUY NOW")
    check(len(opened) == 1 and -1 not in eng.waiting, "con lo SL predefinito apre subito (come prima)")
    eng.settings.update({"no_sl_mode": "ignore"})
    # un segnale completo resta immediato
    opened = await say("XAUUSD SELL NOW 2345\nSL 2352\nTP 2338")
    check(len(opened) == 1 and float(opened[0]["sl"]) == 2352.0, "segnale completo: subito, come sempre")
    # «Move SL to TP1»: lo SL va al prezzo del TP1 del segnale
    ea.positions.clear()
    await asyncio.sleep(0.1)
    opened = await say("XAUUSD BUY NOW 2345\nSL 2338\nTP1 2350\nTP2 2360")
    ea.bid, ea.ask = 2352.0, 2352.2              # il prezzo ha passato il TP1
    await asyncio.sleep(0.1)
    eng.state = eng.bridge.read_state()
    n0 = len(ea.received)
    await say("Move SL to TP1")
    mods = [c for c in ea.received[n0:] if c["action"] == "MODIFY"]
    check(len(mods) == 2 and {float(c["sl"]) for c in mods} == {2350.0}, "«Move SL to TP1»: SL a 2350 su tutte",
          (mods, ui.logs[-6:]))


def radar_two_messages():
    """Il Radar fa la stessa cosa della copia vera."""
    t0 = 1_780_000_000 // 86400 * 86400 + 86400 * 3 + 8 * 3600
    bars = []
    price = 2345.0
    for i in range(600):
        t = t0 + i * 60
        o = price
        price += 0.05 if i < 300 else -0.02
        bars.append((t, round(o, 2), round(max(o, price) + 0.1, 2), round(min(o, price) - 0.1, 2), round(price, 2), 20))
    s = dict(DEFAULTS, days=list(range(7)), zone_wait=False, multi_tp_mode="split")
    msgs = [{"id": 1, "t": t0 + 60, "utc": t0 + 60, "text": "XAUUSD BUY NOW", "reply_to": None, "edited": False},
            {"id": 2, "t": t0 + 120, "utc": t0 + 120, "text": "SL 2335\nTP 2350\nTP 2355", "reply_to": None,
             "edited": False},
            {"id": 3, "t": t0 + 3000, "utc": t0 + 3000, "text": "GOLD SELL NOW", "reply_to": None, "edited": False},
            {"id": 4, "t": t0 + 3000 + LEVELS_WAIT + 60, "utc": t0 + 3300, "text": "SL 2380\nTP 2340",
             "reply_to": None, "edited": False}]
    sig, rmsgs, st, _eq = radar.analyze(msgs, s, lambda raw: "XAUUSD", lambda sym: bars, spreads={"XAUUSD": 0.2},
                                        points={"XAUUSD": 0.01})
    a = next(x for x in sig if x.msg_id == 1)
    check(a.sl == 2335.0 and a.tps == [2350.0, 2355.0] and a.t == t0 + 120 and a.status == "vinto",
          "Radar: segnale in due messaggi aperto all'arrivo dei livelli, con quei livelli", (a.sl, a.tps, a.status))
    b = next(x for x in sig if x.msg_id == 3)
    check(b.status.startswith("ignorato") and b.sl is None, "Radar: livelli troppo tardi, non aperto", b.status)
    check(rmsgs[3].note == "livelli arrivati troppo tardi", "Radar: lo dice", rmsgs[3].note)
    # «Move SL to TP1» nel Radar: lo SL va a 2350 e l'operazione chiude lì quando il prezzo ritorna
    msgs = [{"id": 1, "t": t0 + 60, "utc": t0 + 60, "text": "XAUUSD BUY NOW\nSL 2335\nTP1 2350\nTP2 2400",
             "reply_to": None, "edited": False},
            {"id": 2, "t": t0 + 9000, "utc": t0 + 9000, "text": "Move SL to TP1", "reply_to": None, "edited": False}]
    up = [(t0 + i * 60, 2345 + i * 0.1, 2345 + i * 0.1 + 0.05, 2345 + i * 0.1 - 0.05, 2345 + i * 0.1, 20)
          for i in range(160)]
    top = up[-1][4]
    down = [(t0 + (160 + i) * 60, top - i * 0.1, top - i * 0.1 + 0.05, top - i * 0.1 - 0.05, top - i * 0.1, 20)
            for i in range(200)]
    s2 = dict(s, multi_tp_mode="last")
    sig, rmsgs, st, _eq = radar.analyze(msgs, s2, lambda raw: "XAUUSD", lambda sym: up + down,
                                        spreads={"XAUUSD": 0.2}, points={"XAUUSD": 0.01})
    check(sig[0].status == "vinto" and abs(sig[0].exit_p - 2350.0) < 0.3, "Radar: «SL al TP1» chiude al TP1",
          (sig[0].status, sig[0].exit_p, sig[0].exit_reason))


def main():
    corpus()
    asyncio.run(two_messages())
    radar_two_messages()
    print(f"TUTTI I {len(PASSED)} TEST DEL LETTORE (CANALI NUOVI) SUPERATI")
    os._exit(0)


if __name__ == "__main__":
    main()
