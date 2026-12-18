"""The stocks on the dashboard heatmap: about 30 of the largest US companies.

Kept small on purpose: each refresh costs one Finnhub /quote call per symbol (the free plan
allows 60 a minute). `approx_cap_b` is a rough market cap in billions of USD, used to size a
tile only until the stocks table has a real market_cap from a company profile.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class HeatmapStock:
    symbol: str
    name: str
    sector: str
    approx_cap_b: float


HEATMAP_STOCKS: tuple[HeatmapStock, ...] = (
    # Technology
    HeatmapStock("NVDA", "NVIDIA", "Technology", 4300),
    HeatmapStock("MSFT", "Microsoft", "Technology", 3700),
    HeatmapStock("AAPL", "Apple", "Technology", 3600),
    HeatmapStock("AVGO", "Broadcom", "Technology", 1500),
    HeatmapStock("ORCL", "Oracle", "Technology", 600),
    HeatmapStock("AMD", "AMD", "Technology", 350),
    HeatmapStock("CRM", "Salesforce", "Technology", 250),
    # Communication
    HeatmapStock("GOOGL", "Alphabet", "Communication", 3000),
    HeatmapStock("META", "Meta", "Communication", 1800),
    HeatmapStock("NFLX", "Netflix", "Communication", 450),
    # Consumer
    HeatmapStock("AMZN", "Amazon", "Consumer", 2400),
    HeatmapStock("TSLA", "Tesla", "Consumer", 1300),
    HeatmapStock("WMT", "Walmart", "Consumer", 800),
    HeatmapStock("COST", "Costco", "Consumer", 420),
    HeatmapStock("HD", "Home Depot", "Consumer", 380),
    HeatmapStock("KO", "Coca-Cola", "Consumer", 300),
    HeatmapStock("MCD", "McDonald's", "Consumer", 220),
    # Financials
    HeatmapStock("BRK.B", "Berkshire Hathaway", "Financials", 1050),
    HeatmapStock("JPM", "JPMorgan Chase", "Financials", 850),
    HeatmapStock("V", "Visa", "Financials", 650),
    HeatmapStock("MA", "Mastercard", "Financials", 520),
    HeatmapStock("BAC", "Bank of America", "Financials", 380),
    # Health care
    HeatmapStock("LLY", "Eli Lilly", "Health care", 900),
    HeatmapStock("JNJ", "Johnson & Johnson", "Health care", 450),
    HeatmapStock("ABBV", "AbbVie", "Health care", 400),
    HeatmapStock("UNH", "UnitedHealth", "Health care", 300),
    # Energy
    HeatmapStock("XOM", "Exxon Mobil", "Energy", 480),
    HeatmapStock("CVX", "Chevron", "Energy", 300),
)

MOVERS_COUNT = 5
