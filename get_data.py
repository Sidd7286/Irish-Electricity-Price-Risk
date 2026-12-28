"""Irish Electricity Price & Grid Risk: data pipeline.

Downloads the public files, cleans them, and writes the star-schema CSVs that the
Power BI model reads from the data folder.

    python get_data.py               everything
    python get_data.py --skip-download   rebuild the CSVs from files already in data/raw

Sources
  EirGrid  System Data Qtr Hourly workbooks (15 minutes)
  SEMO     Day-ahead auction market results, report EA-001 (30 minutes)
  CSO      Table MEC02, data centres metered electricity consumption (quarterly)

The three energy buyer sites and their load are SYNTHETIC (see build_sites).
"""
import argparse, io, re, sys, time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import requests

ROOT = Path(__file__).resolve().parent
DATA, RAW = ROOT / "data", ROOT / "data" / "raw"
TZ = "Europe/Dublin"
UA = {"User-Agent": "Mozilla/5.0 (student portfolio project)"}

EIRGRID_PAGE = "https://www.eirgrid.ie/grid/system-and-renewable-data-reports"
EIRGRID_BASE = "https://cms.eirgrid.ie/sites/default/files/publications/"
EIRGRID_HISTORY = ["System-Data-Qtr-Hourly-2022-2023_0.xlsx",
                   "System-Data-Qtr-Hourly-2024.xlsx",
                   "System-Data-Qtr-Hourly-2025-v13.xlsx"]
EIRGRID_CURRENT = "System-Data-Qtr-Hourly-2026-V11.xlsx"   # replaced by a newer link if the page has one
SEMO_LIST = "https://reports.sem-o.com/api/v1/documents/static-reports"
SEMO_FILE = "https://reports.sem-o.com/documents/"
CSO_URL = "https://ws.cso.ie/public/api.restful/PxStat.Data.Cube_API.ReadDataset/MEC02/CSV/1.0/en"

ROUND_TRIP = 0.85      # battery round-trip efficiency (assumption)
BATTERY_SLOTS = 4      # 2-hour battery = 4 half-hours (assumption)
CHEAP_SLOTS = 8        # load is shifted into the cheapest 4 hours = 8 half-hours

# code, name, group, unit, pattern after the region prefix
SERIES = [
    ("DEMAND", "Demand", "Demand", "MW", r"demand"),
    ("GENERATION", "Total generation", "Generation", "MW", r"generation"),
    ("WIND", "Wind", "Renewables", "MW", r"wind generation"),
    ("WIND_AVAIL", "Wind available", "Availability", "MW", r"wind availability"),
    ("SOLAR", "Solar", "Renewables", "MW", r"solar generation"),
    ("SOLAR_AVAIL", "Solar available", "Availability", "MW", r"solar availability"),
    ("HYDRO", "Hydro", "Renewables", "MW", r"hydro( generation)?"),
    ("BATTERY", "Batteries", "Storage", "MW", r"batter(y|ies)( generation)?"),
    ("MOYLE", "Moyle interconnector", "Interconnector", "MW", r"moyle.*"),
    ("EWIC", "EWIC interconnector", "Interconnector", "MW", r"ewic.*"),
    ("GREENLINK", "Greenlink interconnector", "Interconnector", "MW", r"greenlink.*"),
    ("SNSP", "SNSP", "System", "Share", r"snsp.*"),
]
SERIES_KEY = {s[0]: i + 1 for i, s in enumerate(SERIES)}
REGIONS = [(1, "AI", "All-island"), (2, "IE", "Ireland"), (3, "NI", "Northern Ireland")]
REGION_KEY = {r[1]: r[0] for r in REGIONS}
ZONES = [(1, "ROI", "Ireland (ROI-DA)"), (2, "NI", "Northern Ireland (NI-DA)")]

sources = []   # lineage rows, written to data_sources.csv


# ---------------------------------------------------------------- downloads
def get(url, tries=5, **kw):
    for n in range(tries):
        try:
            r = requests.get(url, headers=UA, timeout=180, **kw)
            if r.status_code not in (429, 500, 502, 503, 504):
                r.raise_for_status()
                return r
            why = f"HTTP {r.status_code}"
        except (requests.ConnectionError, requests.Timeout) as e:
            why = type(e).__name__
        if n < tries - 1:
            wait = 5 * 3 ** n
            print(f"   {why}, trying again in {wait}s")
            time.sleep(wait)
    raise RuntimeError(f"Could not download {url} ({why})")


def download_eirgrid():
    folder = RAW / "eirgrid"
    folder.mkdir(parents=True, exist_ok=True)
    current = EIRGRID_CURRENT
    try:
        found = re.findall(r"System-Data-Qtr-Hourly-2026-V(\d+)\.xlsx", get(EIRGRID_PAGE).text, re.I)
        if found:
            current = f"System-Data-Qtr-Hourly-2026-V{max(map(int, found))}.xlsx"
    except Exception as e:
        print("   Could not read the EirGrid page, using", current, "-", e)
    for name in EIRGRID_HISTORY + [current]:
        path = folder / name
        if path.exists():
            print("   already here:", name)
            continue
        try:
            print("   downloading", name)
            body = get(EIRGRID_BASE + name).content
            if body[:2] != b"PK":
                raise RuntimeError("the reply was not an Excel file")
            path.write_bytes(body)
        except Exception as e:
            print(f"   !! {name} failed: {e}\n      Download it by hand from {EIRGRID_PAGE}\n"
                  f"      and put it in {folder}, then run this again.")
    # keep only the newest version of the current-year file
    versions = sorted(folder.glob("System-Data-Qtr-Hourly-2026-V*.xlsx"),
                      key=lambda p: int(re.search(r"-V(\d+)", p.name, re.I).group(1)))
    for old in versions[:-1]:
        old.unlink()


def download_semo():
    """One file per delivery day. SEMO keeps about a year online, so run this regularly:
    days already saved in data/raw/semo are never deleted."""
    folder = RAW / "semo"
    folder.mkdir(parents=True, exist_ok=True)
    names, page = {}, 1
    while True:
        r = get(SEMO_LIST, params={"ResourceName": "MarketResult_SEM-DA", "sort_by": "PublishTime",
                                   "order_by": "DESC", "page_size": 100, "page": page}).json()
        for item in r["items"]:
            if item["ResourceName"].startswith("MarketResult_SEM-DA"):
                names.setdefault(item["Date"][:10], item["ResourceName"])   # newest version first
        if page >= r["pagination"]["totalPages"]:
            break
        page += 1
    todo = [n for d, n in sorted(names.items()) if not (folder / n).exists()]
    print(f"   {len(names)} days online, {len(todo)} to download")
    failed = 0
    for i, name in enumerate(todo, 1):
        try:
            kept = []
            with requests.get(SEMO_FILE + name, headers=UA, timeout=120, stream=True) as r:
                r.raise_for_status()
                r.encoding = "utf-8"
                for line in r.iter_lines(decode_unicode=True):
                    if line.startswith("Bidding level"):   # company orders start here: not needed
                        break
                    kept.append(line)
            (folder / name).write_text("\n".join(kept), encoding="utf-8")
        except Exception as e:
            failed += 1
            print(f"   {name} failed: {e}")
        if i % 25 == 0:
            print(f"   {i}/{len(todo)}")
        time.sleep(0.5)
    if failed:
        print(f"   {failed} files failed. Run the script again to retry only those.")


def download_cso():
    (RAW / "cso").mkdir(parents=True, exist_ok=True)
    (RAW / "cso" / "MEC02.csv").write_bytes(get(CSO_URL).content)


# ---------------------------------------------------------------- helpers
def local_keys(ts_utc):
    """Irish local date and 15-minute slot (0-95) for UTC timestamps."""
    loc = ts_utc.dt.tz_convert(TZ)
    return loc.dt.strftime("%Y-%m-%d"), loc.dt.hour * 4 + loc.dt.minute // 15


def lineage(source, name, url, rows, first, last, licence, kind="Real"):
    sources.append(dict(Source=source, FileName=name, Url=url, RowsRead=rows, FirstData=str(first)[:10],
                        LastData=str(last)[:10], Licence=licence, DataType=kind,
                        ProcessedAt=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")))


def save(df, name):
    df.to_csv(DATA / name, index=False, encoding="utf-8")
    print(f"   {name}: {len(df):,} rows")


# ---------------------------------------------------------------- EirGrid
def match_series(header):
    """'IE Wind Generation' -> ('IE', 'WIND'). System-wide columns count as all-island."""
    text = re.sub(r"\s+", " ", str(header)).strip().lower()
    m = re.match(r"(ai|ie|ni) (.+)", text)
    region, rest = (m.group(1).upper(), m.group(2)) if m else ("AI", text)
    for code, _, group, _, pattern in SERIES:
        if (m or group in ("Interconnector", "System")) and re.fullmatch(pattern, rest):
            return region, code
    return None


def read_eirgrid():
    files = sorted((RAW / "eirgrid").glob("System-Data*.xlsx"))
    if not files:
        sys.exit(f"No EirGrid workbooks in {RAW / 'eirgrid'}. See the README, step 1.")
    frames = []
    for f in files:
        print("   reading", f.name, "(this takes a minute)")
        x = pd.read_excel(f, sheet_name=0)
        x.columns = [str(c).strip() for c in x.columns]
        if "DateTime" not in x.columns:
            sys.exit(f"{f.name}: no DateTime column. Columns found: {list(x.columns)[:12]}")
        x["DateTime"] = pd.to_datetime(x["DateTime"], errors="coerce").dt.round("min")
        x = x.dropna(subset=["DateTime"])
        offset = pd.to_numeric(x["GMT Offset"], errors="coerce") if "GMT Offset" in x else None
        if offset is None or offset.isna().mean() > 0.01:
            sys.exit(f"{f.name}: the GMT Offset column is missing or has gaps, so times cannot be converted.")
        offset = offset.ffill().bfill()
        x["ts"] = (x["DateTime"] - pd.to_timedelta(offset, unit="h")).dt.tz_localize("UTC")
        used, skipped = {}, []
        for c in x.columns:
            if c in ("DateTime", "GMT Offset", "ts") or c.startswith("Unnamed") or len(c) > 40:
                continue
            hit = match_series(c)
            if hit and hit not in used.values():
                used[c] = hit
            else:
                skipped.append(c)
        print("     columns used:", ", ".join(used), "| skipped:", ", ".join(skipped) or "none")
        for c, (region, code) in used.items():
            part = pd.DataFrame({"ts": x["ts"], "Value": pd.to_numeric(x[c], errors="coerce")})
            part["RegionKey"], part["SeriesKey"] = REGION_KEY[region], SERIES_KEY[code]
            if code == "SNSP" and part["Value"].max() > 1.5:
                part["Value"] /= 100
            frames.append(part.dropna(subset=["Value"]))
        lineage("EirGrid", f.name, EIRGRID_PAGE, len(x), x["DateTime"].min(), x["DateTime"].max(),
                "As-is, general information. Attribute EirGrid, do not redistribute raw files")
    g = pd.concat(frames, ignore_index=True)
    g = g.drop_duplicates(["ts", "RegionKey", "SeriesKey"], keep="last")
    return g.sort_values(["ts", "RegionKey", "SeriesKey"], ignore_index=True)


def write_grid(g):
    """One CSV per month, so an incremental refresh only opens the months it needs."""
    folder = DATA / "fact_grid"
    folder.mkdir(exist_ok=True)
    for old in folder.glob("*.csv"):
        old.unlink()
    g = g.copy()
    g["Date"], g["TimeKey"] = local_keys(g["ts"])
    g["TimestampUTC"] = g["ts"].dt.strftime("%Y-%m-%dT%H:%M:%S")
    g["Value"] = g["Value"].round(4)
    cols = ["TimestampUTC", "Date", "TimeKey", "RegionKey", "SeriesKey", "Value"]
    for month, part in g.groupby(g["TimestampUTC"].str[:7]):
        part[cols].to_csv(folder / f"grid_{month}.csv", index=False)
    print(f"   fact_grid: {len(g):,} rows in {g['TimestampUTC'].str[:7].nunique()} monthly files")


# ---------------------------------------------------------------- SEMO
def parse_semo(text):
    lines, zone, out = text.splitlines(), None, []
    zones = {"ROI-DA": 1, "NI-DA": 2}
    for i, line in enumerate(lines):
        if line.startswith("Market;"):
            zone = zones.get(line.split(";")[1])
        elif line.startswith("Bidding level"):
            break
        m = re.match(r"Index (prices|volumes);(\d+)(?:;(\w+))?", line)
        if m and zone and (m.group(1) == "volumes" or m.group(3) == "EUR"):
            for t, v in zip(lines[i + 1].split(";"), lines[i + 2].split(";")):
                if t and v:
                    start = pd.Timestamp(t)
                    # hourly results are split into two equal half-hours
                    for k in range(int(m.group(2)) // 30):
                        out.append((start + pd.Timedelta(minutes=30 * k), zone, m.group(1),
                                    float(v.replace(",", "."))))
    return out


def read_semo():
    files = sorted((RAW / "semo").glob("MarketResult_SEM-DA*.csv"))
    if not files:
        sys.exit(f"No SEMO files in {RAW / 'semo'}. Run without --skip-download.")
    rows = [r for f in files for r in parse_semo(f.read_text(encoding="utf-8"))]
    p = pd.DataFrame(rows, columns=["ts", "ZoneKey", "what", "v"])
    p["ts"] = pd.to_datetime(p["ts"], utc=True)
    p = p.drop_duplicates(["ts", "ZoneKey", "what"], keep="last")
    p = p.pivot(index=["ts", "ZoneKey"], columns="what", values="v").reset_index()
    p = p.rename(columns={"prices": "PriceEURMWh", "volumes": "VolumeMW"}).dropna(subset=["PriceEURMWh"])
    lineage("SEMO", f"{len(files)} daily MarketResult_SEM-DA files", SEMO_LIST, len(p), p["ts"].min(),
            p["ts"].max(), "As-is, no open licence found. Attribute SEMO, do not redistribute raw files")
    return p.sort_values(["ZoneKey", "ts"], ignore_index=True)


BANDS = [(-1, .1, 1, "Under 10%"), (.1, .2, 2, "10-20%"), (.2, .3, 3, "20-30%"), (.3, .4, 4, "30-40%"),
         (.4, .5, 5, "40-50%"), (.5, .6, 6, "50-60%"), (.6, 99, 7, "60% and over")]


def build_price(p, g):
    """Half-hour prices with the all-island wind share for the same half-hour."""
    ai = g[g["RegionKey"].eq(1) & g["SeriesKey"].isin([SERIES_KEY["DEMAND"], SERIES_KEY["WIND"]])]
    hh = ai.assign(ts=ai["ts"].dt.floor("30min")).pivot_table(index="ts", columns="SeriesKey", values="Value")
    hh = hh.reindex(columns=[SERIES_KEY["DEMAND"], SERIES_KEY["WIND"]])
    share = (hh[SERIES_KEY["WIND"]] / hh[SERIES_KEY["DEMAND"]]).rename("WindShare")
    p = p.merge(share, how="left", left_on="ts", right_index=True)
    p["WindBandKey"], p["WindBand"] = 9, "No grid data yet"
    for lo, hi, key, name in BANDS:
        hit = p["WindShare"].ge(lo) & p["WindShare"].lt(hi)
        p.loc[hit, ["WindBandKey", "WindBand"]] = [key, name]
    p["Date"], p["TimeKey"] = local_keys(p["ts"])
    p["TimestampUTC"] = p["ts"].dt.strftime("%Y-%m-%dT%H:%M:%S")
    p["WindShare"] = p["WindShare"].round(4)
    return p


# ---------------------------------------------------------------- synthetic sites
SITES = [  # key, name, type, region, zone key, connection MW
    (1, "Site A - Data centre", "Data centre", "Leinster", 1, 30),
    (2, "Site B - Food plant", "Food manufacturing", "Munster", 1, 8),
    (3, "Site C - Cold store", "Cold storage", "Northern Ireland", 2, 3)]


def build_sites(p):
    """SYNTHETIC half-hourly load for three made-up sites. Fixed seed, so it never changes."""
    out = []
    for key, _, kind, _, zone, mw in SITES:
        z = p[p["ZoneKey"].eq(zone)].copy()
        loc = z["ts"].dt.tz_convert(TZ)
        hour, dow = loc.dt.hour + loc.dt.minute / 60, loc.dt.dayofweek
        summer = np.cos(2 * np.pi * (loc.dt.dayofyear - 200) / 365)      # +1 in mid July, -1 in mid January
        if kind == "Data centre":
            level = 0.86 + 0.03 * summer + 0.02 * np.sin(2 * np.pi * (hour - 9) / 24)
        elif kind == "Food manufacturing":
            level = np.where((hour >= 6) & (hour < 22), 0.80, 0.30)
            level = np.where(dow == 6, 0.25, np.where(dow == 5, level * 0.7, level))
        else:
            level = 0.55 + 0.15 * summer + 0.08 * np.sin(2 * np.pi * (hour - 9) / 24)
        noise = np.random.default_rng(key).normal(0, 0.015, len(z))
        z["LoadMWh"] = (np.clip(level + noise, 0.05, 1) * mw * 0.5).round(4)
        z["SiteKey"] = key
        out.append(z)
    s = pd.concat(out, ignore_index=True)
    lineage("Synthetic", "Generated by build_sites() in get_data.py", "", len(s), s["ts"].min(), s["ts"].max(),
            "Made-up data for the scenario", "Synthetic")
    return s


def battery_value(price):
    """Best single charge-then-discharge cycle in a day, in EUR per MW of battery.
    Assumes the owner knew the day's prices, so it is an upper limit."""
    best = 0.0
    for cut in range(BATTERY_SLOTS, len(price) - BATTERY_SLOTS + 1):
        buy = np.sort(price[:cut])[:BATTERY_SLOTS].sum() / ROUND_TRIP
        sell = np.sort(price[cut:])[-BATTERY_SLOTS:].sum()
        best = max(best, (sell - buy) * 0.5)
    return best


def build_site_day(s):
    rows = []
    for (key, day), d in s.sort_values("ts").groupby(["SiteKey", "Date"]):
        if len(d) < 46:      # part days at the edges of the data are left out
            continue
        price, load = d["PriceEURMWh"].to_numpy(), d["LoadMWh"].to_numpy()
        rows.append((day, key, round(load.sum(), 4), round((price * load).sum() / load.sum(), 4),
                     round(np.sort(price)[:CHEAP_SLOTS].mean(), 4), round(battery_value(price), 4)))
    return pd.DataFrame(rows, columns=["Date", "SiteKey", "DayMWh", "LoadWeightedPrice", "CheapestWindowPrice",
                                       "BatteryValuePerMW"])


# ---------------------------------------------------------------- CSO
def read_cso():
    c = pd.read_csv(RAW / "cso" / "MEC02.csv", encoding="utf-8-sig")
    label = c["Electricity Consumption"].str.lower()
    c["Category"] = np.select([label.str.contains("other than"), label.str.contains("^data cent")],
                              ["Other customers", "Data centres"], "Total")
    q = c["Quarter"].astype(str).str.extract(r"(\d{4})\D*([1-4])$").astype(int)
    c["QuarterStart"] = [f"{y}-{3 * n - 2:02d}-01" for y, n in zip(q[0], q[1])]
    c["GWh"] = pd.to_numeric(c["VALUE"], errors="coerce")
    c = c.dropna(subset=["GWh"])
    wide = c.pivot_table(index="QuarterStart", columns="Category", values="GWh")
    if set(wide.columns) != {"Data centres", "Other customers", "Total"}:
        sys.exit(f"CSO table MEC02 has changed its categories: {sorted(c['Electricity Consumption'].unique())}")
    gap = (wide["Data centres"] + wide["Other customers"] - wide["Total"]).abs().max()
    print(f"   CSO check: data centres + others differ from the total by at most {gap:.1f} GWh")
    lineage("CSO", "MEC02", CSO_URL, len(c), c["QuarterStart"].min(), c["QuarterStart"].max(), "CC BY 4.0")
    return c.loc[c["Category"].ne("Total"), ["QuarterStart", "Category", "GWh"]]   # total dropped: it would double count


# ---------------------------------------------------------------- dimensions
def bank_holidays(y):
    a, b, c = y % 19, y // 100, y % 100
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    l = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    m = (a + 11 * h + 22 * l) // 451
    easter = date(y, (h + l - 7 * m + 114) // 31, (h + l - 7 * m + 114) % 31 + 1)
    first_monday = lambda mo: next(date(y, mo, d) for d in range(1, 8) if date(y, mo, d).weekday() == 0)
    last_monday_oct = next(date(y, 10, d) for d in range(31, 24, -1) if date(y, 10, d).weekday() == 0)
    days = {date(y, 1, 1): "New Year's Day", date(y, 3, 17): "St Patrick's Day",
            easter + timedelta(1): "Easter Monday", first_monday(5): "May bank holiday",
            first_monday(6): "June bank holiday", first_monday(8): "August bank holiday",
            last_monday_oct: "October bank holiday", date(y, 12, 25): "Christmas Day",
            date(y, 12, 26): "St Stephen's Day"}
    if y >= 2023:
        feb1 = date(y, 2, 1)
        days[feb1 if feb1.weekday() == 4 else first_monday(2)] = "St Brigid's Day"
    return days


def build_dims(last_year):
    d = pd.DataFrame({"Date": pd.date_range("2015-01-01", f"{last_year}-12-31")})
    hol = {k: v for y in range(2015, last_year + 1) for k, v in bank_holidays(y).items()}
    dt = d["Date"].dt
    d["Year"], d["QuarterNo"], d["MonthNo"] = dt.year, dt.quarter, dt.month
    d["MonthName"], d["DayOfWeekNo"], d["DayName"] = dt.strftime("%b"), dt.dayofweek + 1, dt.strftime("%a")
    d["YearMonth"], d["YearMonthKey"] = dt.strftime("%b %Y"), dt.year * 100 + dt.month
    d["YearQuarter"] = dt.year.astype(str) + " Q" + dt.quarter.astype(str)
    d["YearQuarterKey"] = dt.year * 10 + dt.quarter
    d["BankHoliday"] = dt.date.map(hol).fillna("")
    d["DayType"] = np.where(d["BankHoliday"].ne(""), "Bank holiday", np.where(dt.dayofweek >= 5, "Weekend", "Weekday"))
    d["Date"] = dt.strftime("%Y-%m-%d")
    save(d, "dim_date.csv")

    t = pd.DataFrame({"TimeKey": range(96)})
    t["HourNo"] = t["TimeKey"] // 4
    t["Hour"] = t["HourNo"].map("{:02d}:00".format)
    t["HalfHour"] = [f"{k // 4:02d}:{(k % 4) // 2 * 30:02d}" for k in t["TimeKey"]]
    t["QuarterHour"] = [f"{k // 4:02d}:{k % 4 * 15:02d}" for k in t["TimeKey"]]
    t["PeriodKey"] = np.select([t["HourNo"].lt(8) | t["HourNo"].eq(23), t["HourNo"].between(17, 18)], [1, 3], 2)
    t["Period"] = t["PeriodKey"].map({1: "Night (23:00-08:00)", 2: "Day", 3: "Evening peak (17:00-19:00)"})
    save(t, "dim_time.csv")
    save(pd.DataFrame([(SERIES_KEY[s[0]],) + s[:4] for s in SERIES],
                      columns=["SeriesKey", "SeriesCode", "SeriesName", "SeriesGroup", "Unit"]), "dim_series.csv")
    save(pd.DataFrame(REGIONS, columns=["RegionKey", "RegionCode", "RegionName"]), "dim_region.csv")
    save(pd.DataFrame(ZONES, columns=["ZoneKey", "ZoneCode", "ZoneName"]), "dim_zone.csv")
    save(pd.DataFrame(SITES, columns=["SiteKey", "SiteName", "SiteType", "SiteRegion", "ZoneKey", "ConnectionMW"]),
         "dim_site.csv")


# ---------------------------------------------------------------- quality and reconciliation
def build_quality(g, p):
    rows = []
    names = {SERIES_KEY[s[0]]: s[1] for s in SERIES}
    regions = {r[0]: r[2] for r in REGIONS}

    def add(source, label, ts, per_hour):
        first, last = ts.min(), ts.max()
        month = ts.dt.strftime("%Y-%m-01")
        for m, n in month.value_counts().items():
            lo = max(pd.Timestamp(m, tz="UTC"), first)
            hi = min(pd.Timestamp(m, tz="UTC") + pd.offsets.MonthBegin(1), last + pd.Timedelta(hours=1 / per_hour))
            rows.append((m, source, label, round((hi - lo) / pd.Timedelta(hours=1) * per_hour), n))

    for (r, s), part in g.groupby(["RegionKey", "SeriesKey"]):
        add("EirGrid", f"{names[s]}, {regions[r]}", part["ts"], 4)
    for z, part in p.groupby("ZoneKey"):
        add("SEMO", f"Day-ahead price, {ZONES[z - 1][1]}", part["ts"], 2)
    return pd.DataFrame(rows, columns=["MonthStart", "Source", "SeriesLabel", "ExpectedIntervals", "ActualIntervals"]
                        ).sort_values(["Source", "SeriesLabel", "MonthStart"])


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--skip-download", action="store_true")
    a = a.parse_args()
    DATA.mkdir(exist_ok=True)
    if not a.skip_download:
        print("1/3 EirGrid workbooks"); download_eirgrid()
        print("2/3 SEMO day-ahead results (the first run takes several minutes)"); download_semo()
        print("3/3 CSO table MEC02"); download_cso()

    print("Building tables")
    g = read_eirgrid()
    p = build_price(read_semo(), g)
    s = build_sites(p)
    sd = build_site_day(s)
    c = read_cso()
    write_grid(g)
    save(p[["TimestampUTC", "Date", "TimeKey", "ZoneKey", "PriceEURMWh", "VolumeMW", "WindShare",
            "WindBandKey", "WindBand"]], "fact_price.csv")
    save(s[["Date", "TimeKey", "SiteKey", "LoadMWh", "PriceEURMWh"]], "fact_site_load.csv")
    save(sd, "fact_site_day.csv")
    save(c, "fact_metered.csv")
    build_dims(max(p["ts"].max().year, g["ts"].max().year, date.today().year))
    save(build_quality(g, p), "data_quality.csv")
    save(pd.DataFrame(sources), "data_sources.csv")

    ai_demand = g[g["RegionKey"].eq(1) & g["SeriesKey"].eq(SERIES_KEY["DEMAND"])]["Value"]
    roi = p[p["ZoneKey"].eq(1)]["PriceEURMWh"]
    recon = pd.DataFrame([
        (1, "Grid rows loaded", len(g)),
        (2, "Price rows loaded", len(p)),
        (3, "Average ROI day-ahead price (EUR/MWh)", roi.mean()),
        (4, "Peak all-island demand (MW)", ai_demand.max() if len(ai_demand) else 0),
        (5, "Data centre use, all quarters (GWh)", c.loc[c["Category"].eq("Data centres"), "GWh"].sum()),
        (6, "Spot energy cost, all sites (EUR)", (s["LoadMWh"] * s["PriceEURMWh"]).sum()),
    ], columns=["CheckKey", "CheckName", "PipelineValue"]).round(4)
    save(recon, "reconciliation.csv")

    # Point the Power BI model at this folder
    for f in ROOT.glob("*.SemanticModel/definition/expressions.tmdl"):
        text = f.read_text(encoding="utf-8")
        folder = str(DATA) + ("\\" if "\\" in str(DATA) else "/")
        new = re.sub(r'(expression DataFolder = )"[^"]*"', lambda m: m.group(1) + '"' + folder + '"', text)
        f.write_text(new, encoding="utf-8", newline="\n")
        print("Power BI DataFolder set to", folder)
    print("\nDone. Now open Irish-Electricity-Price-Risk.pbip and press Refresh.")


if __name__ == "__main__":
    main()
