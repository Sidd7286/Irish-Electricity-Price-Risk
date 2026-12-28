# Irish Electricity Price & Grid Risk (Power BI)

**Should a large energy user sign a fixed-price electricity contract, or stay on day-ahead (spot) prices?**

A six-page Power BI report on real Irish market and grid data: 4.2 million grid readings, about a year of half-hourly prices, and data centre electricity use since 2015. The three client sites are simulated.

![Executive summary](screenshots/executive%20summary.png)

## Findings

Price data covers 29 December 2025 to 27 December 2026.

1. **The break-even fixed price was €171/MWh.** An offer below that would have cost less than spot over the period. An offer above it would have cost more.
   *Action: compare any supplier quote with the break-even price first.*
2. **One month drove the result.** Against an assumed €150/MWh offer, November 2026 made up 59% of the total saving.
   *Action: treat a fixed contract as insurance against price spikes, not as a guaranteed saving.*
3. **Low wind went with higher prices.** Within the same month, prices averaged €77/MWh more when wind met under 20% of demand than when it met 40% or more.
   *Action: watch wind forecasts when buying on spot. This is a link, not proof of cause.*
4. **Load shifting was limited by the grid connection.** Moving 10% of daily use into the cheapest four hours needed 19.1 MW. The sites had 3.1 MW spare.
   *Action: check connection capacity before counting on this saving.*
5. **Data centre growth has slowed, but its share keeps rising.** Yearly growth fell from 32.4% in 2021 to 9.9% in 2025, while the share of metered electricity rose from 14.1% to 23.2%.

## Report pages

| Page | Question it answers |
|---|---|
| Executive summary | Was fixed or spot cheaper, and by how much? |
| [Price risk](screenshots/price%20risk.png) | When are prices high, and what is wind doing? |
| [Grid and renewables](screenshots/grid%20and%20renewables.png) | How do demand, wind and solar change? |
| [Data centre growth](screenshots/data%20centre%20growth.png) | How fast is data centre use growing? |
| [Contract decision](screenshots/contract%20decision.png) | What if the price, margin, load or battery changes? |
| [Data quality and sources](screenshots/data%20quality.png) | Can the numbers be trusted? |

## Data

| Source | Detail | Type |
|---|---|---|
| EirGrid, System Data Qtr Hourly | 15-minute, January 2022 to November 2026 | Real |
| SEMO, day-ahead results (EA-001) | Half-hourly, one year | Real |
| CSO, table MEC02 | Quarterly, 2015 to 2025 | Real |
| Sites, load, contract price, battery inputs | Generated in `get_data.py` | **Synthetic** |

## How it is built

- **Pipeline:** Python downloads and cleans the files, converts UTC to Irish time (including clock changes), and writes one grid file per month.
- **Model:** star schema with 15 relationships. Grid data is unpivoted into one long fact table, and date and time are separate keys to keep the model small.
- **DAX:** 60 measures, including break-even price, what-if inputs, and savings capped at each site's connection limit. See [MEASURES.md](MEASURES.md).
- **Checks:** six totals are worked out in both Python and DAX, and all six match.

## Row-level security

Two approaches, both tested with "View as":

- **Fixed role by market:** `ROI buyer` sees Sites A and B only. [Screenshot](screenshots/roi%20buyer.png)
- **Dynamic role by sign-in email:** a site manager sees only their own site. Access is a row in a table, so a new manager needs no new role. [Screenshot](screenshots/site%20manager.png)

## Limits

- It looks back. It does not forecast prices, and one year is one sample.
- The €150/MWh offer is an assumption, not a supplier quote.
- Energy cost only. Network charges, levies, taxes and VAT are left out.
- Battery value assumes perfect knowledge of prices and one cycle a day, so it is an upper limit.

## Run it yourself (Windows)

1. Download the project to a short path such as `C:\Irish-Electricity-Price-Risk`.
2. Install Python 3.10 or later, then double-click `1_GET_DATA.bat`.
3. Open `Irish-Electricity-Price-Risk.pbip` in Power BI Desktop and press **Refresh**.

The data files are not included here. EirGrid and SEMO publish them "as is", so the script downloads them from the source. SEMO keeps about a year online, so newer runs will cover different dates.

## Attribution

Central Statistics Office, table MEC02, CC BY 4.0. EirGrid, System and Renewable Data Reports. SEMO, report EA-001.

This is an independent portfolio project. It is not connected to or commissioned by any organisation named here.
