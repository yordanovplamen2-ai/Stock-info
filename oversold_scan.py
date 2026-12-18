#!/usr/bin/env python3
"""
Daily oversold-stock scanner for US stocks.

Finds stocks with RSI(14) below a threshold, adds trend/volume context,
and saves a ranked CSV.

Setup:
    pip install yfinance pandas lxml

Usage:
    python oversold_scan.py                  # S&P 500 (fast, ~1-2 min)
    python oversold_scan.py --universe all   # all NASDAQ/NYSE/AMEX stocks (slow, higher risk names)
    python oversold_scan.py --rsi 25 --min-price 2 --top 30

Not financial advice. Oversold stocks can stay oversold and keep falling.
"""
import argparse
import datetime as dt
import io
import os
import time
import urllib.request

import pandas as pd
import yfinance as yf


# ---------- Ticker universes ----------

def sp500_tickers():
    url = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    html = urllib.request.urlopen(req).read().decode()
    table = pd.read_html(io.StringIO(html))[0]
    return [t.replace(".", "-") for t in table["Symbol"]]


def all_us_tickers():
    base = "https://www.nasdaqtrader.com/dynamic/symdir/"
    tickers = []
    for name, sym_col in [("nasdaqlisted.txt", "Symbol"), ("otherlisted.txt", "ACT Symbol")]:
        df = pd.read_csv(base + name, sep="|")
        df = df[df[sym_col].notna()]
        df = df[(df["ETF"] == "N") & (df["Test Issue"] == "N")]
        tickers += df[sym_col].astype(str).tolist()
    # Drop warrants, units, preferreds etc. (symbols with $ or long suffixes)
    clean = [t.replace(".", "-") for t in tickers if t.isalpha() or "." in t]
    return sorted(set(clean))


# ---------- Indicators ----------

def rsi(close, period=14):
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / period, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / period, adjust=False).mean()
    rs = gain / loss
    return 100 - 100 / (1 + rs)


def analyse(ticker, df, args):
    df = df.dropna()
    if len(df) < 60:
        return None
    close, vol = df["Close"], df["Volume"]
    price = close.iloc[-1]
    avg_dollar_vol = (close * vol).tail(20).mean()
    if price < args.min_price or avg_dollar_vol < args.min_dollar_vol:
        return None

    r = rsi(close).iloc[-1]
    if pd.isna(r) or r >= args.rsi:
        return None

    sma200 = close.rolling(200).mean().iloc[-1] if len(close) >= 200 else float("nan")
    sma20 = close.rolling(20).mean().iloc[-1]
    sma50 = close.rolling(50).mean().iloc[-1]
    high_52w = close.tail(252).max()
    hist = history_stats(close, args.rsi)
    return {
        "ticker": ticker,
        "price": round(price, 2),
        "rsi14": round(r, 1),
        "chg_5d_%": round((price / close.iloc[-6] - 1) * 100, 1),
        "chg_1m_%": round((price / close.iloc[-22] - 1) * 100, 1),
        "from_52w_high_%": round((price / high_52w - 1) * 100, 1),
        "above_200dma": bool(price > sma200) if pd.notna(sma200) else None,
        "vol_vs_20d": round(vol.iloc[-1] / vol.tail(20).mean(), 2),
        "avg_dollar_vol_M": round(avg_dollar_vol / 1e6, 1),
        # Simple mean-reversion targets
        "upside_to_20dma_%": round((sma20 / price - 1) * 100, 1),
        "upside_to_50dma_%": round((sma50 / price - 1) * 100, 1),
        # What happened after past oversold signals in THIS stock
        **hist,
    }


def history_stats(close, threshold, horizons=(5, 10, 20)):
    """Backtest this stock's own past oversold signals (last ~5 years).

    A signal = first day RSI drops below the threshold. For each one we measure
    the return 5/10/20 trading days later and how long RSI took to get back to 50.
    """
    r = rsi(close)
    signal = (r < threshold) & (r.shift(1) >= threshold)
    idx = [close.index.get_loc(d) for d in signal[signal].index]
    idx = [i for i in idx if i + max(horizons) < len(close)]  # need full forward window

    out = {"past_signals": len(idx)}
    if len(idx) < 3:  # too few to say anything
        for h in horizons:
            out[f"med_ret_{h}d_%"] = None
        out.update({"win_rate_20d_%": None, "worst10_ret_20d_%": None, "med_days_to_rsi50": None})
        return out

    for h in horizons:
        rets = pd.Series([close.iloc[i + h] / close.iloc[i] - 1 for i in idx]) * 100
        out[f"med_ret_{h}d_%"] = round(rets.median(), 1)
        if h == 20:
            out["win_rate_20d_%"] = round((rets > 0).mean() * 100)
            out["worst10_ret_20d_%"] = round(rets.quantile(0.10), 1)

    days = []
    for i in idx:
        after = r.iloc[i:i + 60]
        hit = after[after >= 50]
        if len(hit):
            days.append(close.index.get_loc(hit.index[0]) - i)
    out["med_days_to_rsi50"] = int(pd.Series(days).median()) if days else None
    return out


# ---------- Main ----------

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--universe", choices=["sp500", "all"], default="sp500")
    p.add_argument("--rsi", type=float, default=30, help="RSI threshold (default 30)")
    p.add_argument("--min-price", type=float, default=1.0)
    p.add_argument("--min-dollar-vol", type=float, default=1_000_000,
                   help="Min avg daily $ volume, filters illiquid junk")
    p.add_argument("--top", type=int, default=25)
    p.add_argument("--chunk", type=int, default=200)
    p.add_argument("--outdir", default="results", help="Folder for the daily CSV files")
    args = p.parse_args()

    tickers = sp500_tickers() if args.universe == "sp500" else all_us_tickers()
    print(f"Scanning {len(tickers)} tickers...")

    results = []
    for i in range(0, len(tickers), args.chunk):
        chunk = tickers[i:i + args.chunk]
        data = yf.download(chunk, period="5y", interval="1d", group_by="ticker",
                           auto_adjust=True, threads=True, progress=False)
        for t in chunk:
            try:
                df = data[t] if len(chunk) > 1 else data
                row = analyse(t, df, args)
                if row:
                    results.append(row)
            except Exception:
                continue
        print(f"  {min(i + args.chunk, len(tickers))}/{len(tickers)} done, {len(results)} oversold so far")
        time.sleep(2)  # be gentle with Yahoo to avoid rate limits

    if not results:
        print("No oversold stocks found.")
        return

    out = pd.DataFrame(results).sort_values("rsi14")
    os.makedirs(args.outdir, exist_ok=True)
    fname = os.path.join(args.outdir, f"oversold_{dt.date.today()}.csv")
    out.to_csv(fname, index=False)
    write_summary(out, args)

    pd.set_option("display.width", 200)
    print(f"\n{len(out)} oversold stocks (RSI < {args.rsi}). Top {args.top}:\n")
    print(out.head(args.top).to_string(index=False))
    print(f"\nFull list saved to {fname}")
    print("\nTip: 'above_200dma = True' + high 'vol_vs_20d' = dip in an uptrend on heavy selling,"
          " often the more interesting setups.")
    print("Upside columns are historical medians / averages, not predictions."
          " Check 'past_signals' (sample size) and 'worst10_ret_20d_%' (bad-case outcome).")


def write_summary(out, args):
    """Write LATEST.md: a short, phone-readable table of the best candidates."""
    cols = ["ticker", "price", "rsi14", "upside_to_20dma_%", "med_ret_20d_%",
            "win_rate_20d_%", "worst10_ret_20d_%", "med_days_to_rsi50", "past_signals",
            "above_200dma"]
    # Candidates with enough history and a decent past bounce rate first
    good = out[(out["past_signals"] >= 5) & (out["win_rate_20d_%"].fillna(0) >= 60)]
    lines = [
        f"# Oversold scan — {dt.date.today()}",
        "",
        f"Universe: **{args.universe}** · RSI < {args.rsi} · "
        f"{len(out)} oversold stocks found.",
        "",
        "## Best historical bounce records",
        "",
        "At least 5 past oversold signals and a 20-day win rate of 60% or more.",
        "",
        good[cols].head(args.top).to_markdown(index=False) if len(good) else "_None today._",
        "",
        f"## Most oversold (top {args.top})",
        "",
        out[cols].head(args.top).to_markdown(index=False),
        "",
        "Columns: upside_to_20dma_% = gain if price returns to its 20-day average · "
        "med_ret_20d_% / win_rate_20d_% / worst10_ret_20d_% = what happened ~1 month after "
        "this stock's past oversold signals · med_days_to_rsi50 = typical days to recover.",
        "",
        "_Historical patterns, not predictions. Not financial advice._",
    ]
    with open("LATEST.md", "w") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
