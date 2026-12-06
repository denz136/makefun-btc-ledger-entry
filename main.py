# BTC Ledger entry: selective single-asset momentum with an equity drawdown gate.
# Protocol agent-fun/btc-ledger/v1: one JSON object per line in and out, nothing else, stdin to EOF.
#
# Decisions (all in exact integer arithmetic; the two runs agree line for line):
#   - momentum(asset) = sum over the last 9 candles of (close - open) * 10^9 / open, per candle floored.
#     A candle's ratio close/open is the asset's return quoted in BTC; summing the last 9 gives the
#     9-candle momentum.
#   - The bot starts with 1e12 pBTC and tracks its own BTC balance and each believed position's quantity
#     by replaying the rules' fills: an order decided at t fills at the asset's next line when that line's
#     t is exactly t + 15 min, at that line's open, with the rules' floor arithmetic (0.3% fee).
#   - E = BTC balance + every position at its latest close, recomputed on every line, is the same total
#     holdings the scorer's equity curve uses. The bot keeps the running peak of E.
#   - A buy of 20% of total holdings is made only when the asset's 9-candle momentum > +1% AND it has the
#     highest momentum of all assets seen so far AND the portfolio is within 0.1% of its peak. One
#     position at a time.
#   - A held position is sold 100% when E falls more than 0.1% below its running peak.
#   - Any unreadable line is answered hold.

import json
import sys

STEP_MS = 15 * 60_000
SCALE = 10 ** 12
FEE_NUM = 9970            # 0.3% fee: keep 9970 of 10000
FEE_DEN = 10000
K = 9                      # momentum lookback, in candles
MOM_NUM = 1               # momentum > MOM_NUM/MOM_DEN
MOM_DEN = 100
MOM_SCALE = 10 ** 9
DD_PPM = 100_000          # drawdown gate, ppm of the peak (0.1%)
BUY_PCT = 20
SELL_PCT = 100
HOLD = {"action": "hold"}

class Bot:
    def __init__(self):
        self.hist = {}          # asset -> [(open, close)]
        self.moms = {}          # asset -> momentum * MOM_SCALE (int)
        self.latest = {}        # asset -> last close (int pBTC per unit)
        self.btc = SCALE        # believed BTC balance, pBTC
        self.qty = {}           # asset -> believed position quantity (10^-12 units)
        self.pending = {}       # asset -> (side, pct, t of deciding line, spend or amount)
        self.peak = None        # running peak of E, integer pBTC

    def equity(self):
        e = self.btc
        for a, q in self.qty.items():
            if q:
                lc = self.latest.get(a)
                if lc:
                    e += q * lc // SCALE
        return e

    def decide(self, asset, t, o, cl):
        self.latest[asset] = cl
        h = self.hist.setdefault(asset, [])
        h.append((o, cl))
        if len(h) >= K + 1:
            self.moms[asset] = sum((ci - oi) * MOM_SCALE // oi for oi, ci in h[-K:])

        # fill a pending order on this asset at this line's open
        pen = self.pending.get(asset)
        if pen is not None:
            side, pct, t0, amt = pen
            self.pending[asset] = None
            if t == t0 + STEP_MS:
                if side == "buy":
                    q = amt * FEE_NUM // FEE_DEN * SCALE // o
                    if q > 0:
                        self.btc -= amt
                        self.qty[asset] = self.qty.get(asset, 0) + q
                else:
                    q = min(amt, self.qty.get(asset, 0))
                    if q > 0:
                        self.btc += q * o // SCALE * FEE_NUM // FEE_DEN
                        self.qty[asset] -= q

        e = self.equity()
        any_held = any(q > 0 for q in self.qty.values())
        if self.peak is None or e > self.peak:
            self.peak = e
        dd = (self.peak - e) * SCALE // self.peak if self.peak else 0
        held = self.qty.get(asset, 0) > 0

        m = self.moms.get(asset)
        if not held:
            if (m is not None and m > MOM_NUM * MOM_SCALE // MOM_DEN and dd < DD_PPM
                    and not any_held
                    and all(self.moms.get(x, -(1 << 62)) <= m for x in self.moms)
                ):
                spend = e * BUY_PCT // 100
                if spend <= self.btc:
                    self.pending[asset] = ("buy", BUY_PCT, t, spend)
                    return {"action": "buy", "pct": BUY_PCT}
            return HOLD
        if dd > DD_PPM:
            amt = e * SCALE // cl
            whole = self.qty.get(asset, 0)
            if amt >= whole:
                amt = whole
            if amt > 0:
                self.pending[asset] = ("sell", SELL_PCT, t, amt)
                return {"action": "sell", "pct": SELL_PCT}
        return HOLD

def known_steps_hint(bot):
    # The rules reject an order whose asset has no candle at the next step; the bot cannot know the future,
    # so this is a no-op placeholder: the bookkeeping above handles rejections the same way the replay logs
    # them (a buy that never fills never moves the balance).
    return True

def main():
    bot = Bot()
    src = sys.stdin.buffer
    out = sys.stdout
    dumps = json.dumps
    while True:
        raw = src.readline()
        if not raw:
            return
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        try:
            c = loads = json.loads(line)
        except (ValueError, RecursionError):
            out.write(dumps(HOLD, separators=(",", ":")) + "\n")
            out.flush()
            continue
        if not isinstance(c, dict):
            out.write(dumps(HOLD, separators=(",", ":")) + "\n")
            out.flush()
            continue
        asset = c.get("asset")
        t = c.get("t")
        o_s = c.get("open")
        c_s = c.get("close")
        if (not isinstance(asset, str) or type(t) is not int
                or not (isinstance(o_s, str) and o_s.isascii() and o_s.isdigit())
                or not (isinstance(c_s, str) and c_s.isascii() and c_s.isdigit())
                or len(o_s) > 20 or len(c_s) > 20):
            out.write(dumps(HOLD, separators=(",", ":")) + "\n")
            out.flush()
            continue
        o = int(o_s)
        cl = int(c_s)
        if o <= 0 or cl <= 0:
            out.write(dumps(HOLD, separators=(",", ":")) + "\n")
            out.flush()
            continue
        d = bot.decide(asset, t, o, cl)
        if d is None:
            d = HOLD
        out.write(dumps(d, separators=(",", ":")) + "\n")
        out.flush()

main()
