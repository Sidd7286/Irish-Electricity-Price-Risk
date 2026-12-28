# Measures

Every measure in the model, generated from the model definition.

## Inputs

### Fixed price used
€/MWh energy price offered in the fixed contract. Default 150 when nothing is picked.

```dax
Fixed price used =
SELECTEDVALUE ( 'Fixed Price'[Fixed price], 150 )
```

### Supplier margin used
€/MWh the supplier adds on top of the spot price. Default 5 when nothing is picked.

```dax
Supplier margin used =
SELECTEDVALUE ( 'Supplier Margin'[Supplier margin], 5 )
```

### Load shift used
Share of daily use moved into the cheapest 4 hours. Default 0.1 when nothing is picked.

```dax
Load shift used =
SELECTEDVALUE ( 'Load Shift'[Load shift], 0.1 )
```

### Battery size used
Battery power in MW (2 hours of storage). Default 5 when nothing is picked.

```dax
Battery size used =
SELECTEDVALUE ( 'Battery Size'[Battery size], 5 )
```

### Battery cost used
Installed battery cost in € per kWh. An assumption, not a quote. Default 300 when nothing is picked.

```dax
Battery cost used =
SELECTEDVALUE ( 'Battery Cost'[Battery cost], 300 )
```

## Price

### Average price
Time-weighted average day-ahead price in €/MWh.

```dax
Average price =
AVERAGE ( FactPrice[PriceEURMWh] )
```

### Highest price
Highest half-hour price.

```dax
Highest price =
MAX ( FactPrice[PriceEURMWh] )
```

### Lowest price
Lowest half-hour price. It can be negative.

```dax
Lowest price =
MIN ( FactPrice[PriceEURMWh] )
```

### Average price previous month
Average price one month earlier.

```dax
Average price previous month =
CALCULATE ( [Average price], DATEADD ( DimDate[Date], -1, MONTH ) )
```

### Price change on previous month %
Change in average price from the month before. Use with months, and treat part months with care.

```dax
Price change on previous month % =
VAR PreviousPrice = [Average price previous month]
RETURN
    IF ( NOT ISBLANK ( [Average price] ), DIVIDE ( [Average price] - PreviousPrice, PreviousPrice ) )
```

### Half-hours above €200 %
Share of half-hours priced above €200/MWh.

```dax
Half-hours above €200 % =
DIVIDE (
    CALCULATE ( COUNTROWS ( FactPrice ), KEEPFILTERS ( FactPrice[PriceEURMWh] > 200 ) ) + 0,
    COUNTROWS ( FactPrice )
)
```

### Half-hours below €0 %
Share of half-hours with a negative price.

```dax
Half-hours below €0 % =
DIVIDE (
    CALCULATE ( COUNTROWS ( FactPrice ), KEEPFILTERS ( FactPrice[PriceEURMWh] < 0 ) ) + 0,
    COUNTROWS ( FactPrice )
)
```

### Average daily price gap
Average gap between the dearest and cheapest half-hour of the day. This gap is what a battery earns from.

```dax
Average daily price gap =
AVERAGEX ( VALUES ( DimDate[Date] ), [Highest price] - [Lowest price] )
```

### Average daily volatility
Standard deviation of prices within each day, averaged over days.

```dax
Average daily volatility =
AVERAGEX ( VALUES ( DimDate[Date] ), CALCULATE ( STDEV.P ( FactPrice[PriceEURMWh] ) ) )
```

### Low-wind price premium
Average price when wind is under 20% of demand, minus the average when it is 40% or more. A link, not proof of cause.

```dax
Low-wind price premium =
VAR LowWind = CALCULATE ( [Average price], FactPrice[WindBandKey] <= 2 )
VAR HighWind = CALCULATE ( [Average price], FactPrice[WindBandKey] >= 5, FactPrice[WindBandKey] <= 7 )
RETURN
    IF ( NOT ISBLANK ( LowWind ) && NOT ISBLANK ( HighWind ), LowWind - HighWind )
```

### Average price whole €
Average price without cents, for the heatmap.

```dax
Average price whole € =
[Average price]
```

### Average price by wind band
Average price, leaving out half-hours that have no EirGrid wind reading yet.

```dax
Average price by wind band =
CALCULATE ( [Average price], KEEPFILTERS ( FactPrice[WindBandKey] <= 7 ) )
```

### Low-wind premium, same month
The low-wind premium worked out inside each month, then averaged. Fairer than the simple premium, because it does not mix cheap months with dear ones.

```dax
Low-wind premium, same month =
AVERAGEX ( VALUES ( DimDate[YearMonthKey] ), [Low-wind price premium] )
```

### Price data period
First and last day of price data. The first and last months may be part months.

```dax
Price data period =
VAR FirstDay = CALCULATE ( MIN ( FactPrice[Date] ), REMOVEFILTERS () )
VAR LastDay = CALCULATE ( MAX ( FactPrice[Date] ), REMOVEFILTERS () )
RETURN
    FORMAT ( FirstDay, "d mmm yyyy" ) & " to " & FORMAT ( LastDay, "d mmm yyyy" )
```

## Grid

### Average reading
Average of the selected grid series. Pick one region and one series.

```dax
Average reading =
AVERAGE ( FactGrid[Value] )
```

### Demand MW
Average all-island demand.

```dax
Demand MW =
CALCULATE ( [Average reading], DimSeries[SeriesCode] = "DEMAND", DimRegion[RegionCode] = "AI" )
```

### Peak demand MW
Highest 15-minute all-island demand.

```dax
Peak demand MW =
CALCULATE ( MAX ( FactGrid[Value] ), DimSeries[SeriesCode] = "DEMAND", DimRegion[RegionCode] = "AI" )
```

### Wind MW
Average all-island wind generation.

```dax
Wind MW =
CALCULATE ( [Average reading], DimSeries[SeriesCode] = "WIND", DimRegion[RegionCode] = "AI" )
```

### Solar MW
Average all-island solar generation.

```dax
Solar MW =
CALCULATE ( [Average reading], DimSeries[SeriesCode] = "SOLAR", DimRegion[RegionCode] = "AI" )
```

### Wind share of demand %
Average wind divided by average demand, all-island.

```dax
Wind share of demand % =
DIVIDE ( [Wind MW], [Demand MW] )
```

### SNSP %
Average system non-synchronous penetration.

```dax
SNSP % =
CALCULATE ( [Average reading], DimSeries[SeriesCode] = "SNSP" )
```

### Interconnector flow MW
Average flow for one interconnector. Positive should mean import: confirm in the EirGrid file notes.

```dax
Interconnector flow MW =
CALCULATE ( [Average reading], DimSeries[SeriesGroup] = "Interconnector" )
```

### Grid energy GWh
All-island energy: MW x 0.25 hours / 1000.

```dax
Grid energy GWh =
CALCULATE (
    DIVIDE ( SUM ( FactGrid[Value] ) * 0.25, 1000 ),
    DimRegion[RegionCode] = "AI",
    KEEPFILTERS ( DimSeries[SeriesGroup] IN { "Demand", "Renewables" } )
)
```

## Data centres

### Metered GWh
Metered electricity use in Ireland (CSO).

```dax
Metered GWh =
SUM ( FactMetered[GWh] )
```

### Data centre GWh
Metered electricity used by data centres (CSO).

```dax
Data centre GWh =
CALCULATE ( [Metered GWh], FactMetered[Category] = "Data centres" )
```

### Data centre share %
Data centres as a share of all metered electricity.

```dax
Data centre share % =
DIVIDE ( [Data centre GWh], CALCULATE ( [Metered GWh], REMOVEFILTERS ( FactMetered[Category] ) ) )
```

### Data centre GWh previous year
Same period one year earlier.

```dax
Data centre GWh previous year =
VAR QuartersLastYear =
    SELECTCOLUMNS ( VALUES ( FactMetered[QuarterStart] ), "Quarter", EDATE ( FactMetered[QuarterStart], -12 ) )
RETURN
    CALCULATE (
        [Data centre GWh],
        REMOVEFILTERS ( DimDate ),
        TREATAS ( QuartersLastYear, FactMetered[QuarterStart] )
    )
```

### Data centre growth %
Growth on the same period one year earlier.

```dax
Data centre growth % =
VAR LastYearGWh = [Data centre GWh previous year]
RETURN
    IF ( NOT ISBLANK ( [Data centre GWh] ), DIVIDE ( [Data centre GWh] - LastYearGWh, LastYearGWh ) )
```

### Data centre GWh latest 4 quarters
Always the newest four quarters, whatever dates are selected.

```dax
Data centre GWh latest 4 quarters =
VAR LastQuarter = CALCULATE ( MAX ( FactMetered[QuarterStart] ), REMOVEFILTERS () )
RETURN
    CALCULATE (
        [Data centre GWh],
        REMOVEFILTERS ( DimDate ),
        FactMetered[QuarterStart] > EDATE ( LastQuarter, -12 )
    )
```

### Data centre growth latest 4 quarters %
Newest four quarters against the four before them.

```dax
Data centre growth latest 4 quarters % =
VAR LastQuarter = CALCULATE ( MAX ( FactMetered[QuarterStart] ), REMOVEFILTERS () )
VAR PreviousFour =
    CALCULATE (
        [Data centre GWh],
        REMOVEFILTERS ( DimDate ),
        FactMetered[QuarterStart] > EDATE ( LastQuarter, -24 ),
        FactMetered[QuarterStart] <= EDATE ( LastQuarter, -12 )
    )
RETURN
    DIVIDE ( [Data centre GWh latest 4 quarters] - PreviousFour, PreviousFour )
```

### Data centre share latest 4 quarters %
Always the newest four quarters, whatever dates are selected.

```dax
Data centre share latest 4 quarters % =
VAR LastQuarter = CALCULATE ( MAX ( FactMetered[QuarterStart] ), REMOVEFILTERS () )
RETURN
    CALCULATE (
        [Data centre share %],
        REMOVEFILTERS ( DimDate ),
        FactMetered[QuarterStart] > EDATE ( LastQuarter, -12 )
    )
```

## Contract decision

### Site use MWh
Electricity used by the selected synthetic sites.

```dax
Site use MWh =
SUM ( FactSiteLoad[LoadMWh] )
```

### Spot cost
Energy cost on day-ahead prices plus the supplier margin. Network charges, taxes and VAT are not included.

```dax
Spot cost =
SUMX ( FactSiteLoad, FactSiteLoad[LoadMWh] * FactSiteLoad[PriceEURMWh] )
    + [Site use MWh] * [Supplier margin used]
```

### Fixed cost
Energy cost at the fixed price offered.

```dax
Fixed cost =
[Site use MWh] * [Fixed price used]
```

### Saving from fixing
Positive means the fixed contract would have been cheaper.

```dax
Saving from fixing =
IF ( NOT ISBLANK ( [Site use MWh] ), [Spot cost] - [Fixed cost] )
```

### Saving from fixing %
Saving as a share of the spot cost.

```dax
Saving from fixing % =
DIVIDE ( [Saving from fixing], [Spot cost] )
```

### Break-even fixed price
The fixed price at which both options cost the same. Below this, fixing would have been cheaper.

```dax
Break-even fixed price =
DIVIDE ( [Spot cost], [Site use MWh] )
```

### Worst month for spot
Largest one-month extra cost of staying on spot instead of fixing.

```dax
Worst month for spot =
MAXX ( VALUES ( DimDate[YearMonthKey] ), [Saving from fixing] )
```

### Load shift saving
Uncapped saving from moving load into the cheapest 4 hours. It ignores the connection limit.

```dax
Load shift saving =
[Load shift used]
    * SUMX (
        FactSiteDay,
        FactSiteDay[DayMWh] * ( FactSiteDay[LoadWeightedPrice] - FactSiteDay[CheapestWindowPrice] )
    )
```

### Extra MW needed for load shift
Extra power needed in the cheap hours to take the shifted load. Compare with the spare connection.

```dax
Extra MW needed for load shift =
VAR AverageDayMWh = SUMX ( VALUES ( DimSite[SiteKey] ), CALCULATE ( AVERAGE ( FactSiteDay[DayMWh] ) ) )
RETURN
    [Load shift used] * AverageDayMWh / 4
```

### Spare connection MW
Connection size minus the site's highest half-hour load.

```dax
Spare connection MW =
SUMX (
    VALUES ( DimSite[SiteKey] ),
    CALCULATE ( MAX ( DimSite[ConnectionMW] ) - MAX ( FactSiteLoad[LoadMWh] ) * 2 )
)
```

### Load shift possible %
The share of daily use that can really move into the cheapest 4 hours without passing the site's connection limit.

```dax
Load shift possible % =
VAR AverageDayMWh = AVERAGE ( FactSiteDay[DayMWh] )
RETURN
    IF (
        HASONEVALUE ( DimSite[SiteKey] ) && NOT ISBLANK ( AverageDayMWh ),
        MIN ( [Load shift used], DIVIDE ( MAX ( 0, [Spare connection MW] ) * 4, AverageDayMWh ) )
    )
```

### Load shift saving within limit
Load shift saving, capped at what each site's connection can take. Use this one, not the uncapped figure.

```dax
Load shift saving within limit =
SUMX (
    VALUES ( DimSite[SiteKey] ),
    [Load shift possible %]
        * SUMX (
            CALCULATETABLE ( FactSiteDay ),
            FactSiteDay[DayMWh] * ( FactSiteDay[LoadWeightedPrice] - FactSiteDay[CheapestWindowPrice] )
        )
)
```

### Worst month share of saving %
How much of the total saving comes from one month. A high share means the result depends on one price spike.

```dax
Worst month share of saving % =
DIVIDE ( [Worst month for spot], [Saving from fixing] )
```

### Load shift check
Tests the shift against each site's own connection limit.

```dax
Load shift check =
VAR SitesInView = COUNTROWS ( VALUES ( DimSite[SiteKey] ) )
VAR SitesOverLimit =
    COUNTROWS (
        FILTER (
            VALUES ( DimSite[SiteKey] ),
            [Extra MW needed for load shift] > [Spare connection MW]
        )
    ) + 0
RETURN
    IF (
        SitesOverLimit = 0,
        "Yes, within the connection limit",
        "No: over the connection limit at " & SitesOverLimit & " of " & SitesInView & " sites"
    )
```

### Battery value per year
One charge and discharge a day at 85% efficiency with perfect foresight, scaled to a year. An upper limit.

```dax
Battery value per year =
VAR ValuePerMW =
    AVERAGEX (
        VALUES ( FactSiteDay[Date] ),
        CALCULATE ( AVERAGE ( FactSiteDay[BatteryValuePerMW] ) )
    )
RETURN
    ValuePerMW * 365 * [Battery size used]
```

### Battery investment
MW x 2 hours x 1,000 x € per kWh.

```dax
Battery investment =
[Battery size used] * 2 * 1000 * [Battery cost used]
```

### Battery payback years
Simple payback. Leaves out wear, running costs and grid service income.

```dax
Battery payback years =
DIVIDE ( [Battery investment], [Battery value per year] )
```

### Decision summary
Plain-English result for the selected site and period. Looks back, it does not forecast.

```dax
Decision summary =
VAR BreakEven = [Break-even fixed price]
VAR Offer = [Fixed price used]
RETURN
    SWITCH (
        TRUE (),
        ISBLANK ( BreakEven ), "No price data for this selection",
        Offer < BreakEven, "At €" & FORMAT ( Offer, "0" ) & "/MWh, FIXING would have cost less than spot. Break-even: €" & FORMAT ( BreakEven, "0" ) & "/MWh.",
        "At €" & FORMAT ( Offer, "0" ) & "/MWh, SPOT would have cost less than fixing. Break-even: €" & FORMAT ( BreakEven, "0" ) & "/MWh."
    )
```

## Data quality

### Completeness %
Intervals received as a share of intervals expected.

```dax
Completeness % =
DIVIDE ( SUM ( DataQuality[ActualIntervals] ), SUM ( DataQuality[ExpectedIntervals] ) )
```

### Missing intervals
Number of missing readings.

```dax
Missing intervals =
SUM ( DataQuality[ExpectedIntervals] ) - SUM ( DataQuality[ActualIntervals] )
```

### Pipeline total
Total worked out in Python.

```dax
Pipeline total =
SUM ( Reconciliation[PipelineValue] )
```

### Power BI total
The same total worked out in DAX.

```dax
Power BI total =
SWITCH (
    SELECTEDVALUE ( Reconciliation[CheckKey] ),
    1, COUNTROWS ( FactGrid ),
    2, COUNTROWS ( FactPrice ),
    3, CALCULATE ( [Average price], DimZone[ZoneCode] = "ROI" ),
    4, [Peak demand MW],
    5, [Data centre GWh],
    6, SUMX ( FactSiteLoad, FactSiteLoad[LoadMWh] * FactSiteLoad[PriceEURMWh] )
)
```

### Check result
Match when both totals agree to 0.01%.

```dax
Check result =
IF (
    HASONEVALUE ( Reconciliation[CheckKey] ),
    IF ( ABS ( [Power BI total] - [Pipeline total] ) <= 0.0001 * ABS ( [Pipeline total] ), "Match", "CHECK" )
)
```

### Rows in grid table
Size of the large fact table.

```dax
Rows in grid table =
COUNTROWS ( FactGrid )
```
