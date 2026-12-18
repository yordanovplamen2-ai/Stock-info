# Stock-info

Daily scanner for oversold US stocks (RSI(14) below 30), with each stock's own history of past bounces.

## Where to look

- **[LATEST.md](LATEST.md)**: today's short list. Open it on your phone.
- **`results/`**: full CSV for each day.

## When it runs

Automatically every weekday at 23:30 Sofia time (after the US close), via GitHub Actions.
To run it now: **Actions → Daily oversold scan → Run workflow**.

## Run it yourself

```bash
pip install -r requirements.txt
python oversold_scan.py                  # S&P 500, quick
python oversold_scan.py --universe all   # all US stocks, slower, riskier names
```

## Columns

| Column | Meaning |
| --- | --- |
| `rsi14` | How oversold it is. Under 30 = oversold, under 20 = extreme |
| `upside_to_20dma_%` / `upside_to_50dma_%` | Gain if price returns to its 20- / 50-day average |
| `med_ret_5d_%`, `_10d_%`, `_20d_%` | Typical return 1 week / 2 weeks / 1 month after this stock's past oversold signals |
| `win_rate_20d_%` | How often it was higher 20 trading days later |
| `worst10_ret_20d_%` | The bad case: outcome in the worst 10% of past signals |
| `med_days_to_rsi50` | Typical days until it stopped being oversold |
| `past_signals` | Sample size. Under 5 = unreliable |
| `above_200dma` | `True` = still in a long-term uptrend |

Historical patterns, not predictions. Not financial advice.
