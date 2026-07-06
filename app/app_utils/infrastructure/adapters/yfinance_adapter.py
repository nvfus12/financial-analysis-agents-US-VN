import logging
from typing import Dict, Any, List
import pandas as pd
import yfinance as yf
from datetime import datetime, timedelta

from app.app_utils.domain.ports.stock_provider import StockDataProvider
from app.app_utils.domain.ports.news_provider import NewsProvider

logger = logging.getLogger(__name__)

class YFinanceAdapter(StockDataProvider):
    """
    Adapter implementing StockDataProvider using Yahoo Finance (yfinance).
    Handles US stock prices, ratios, and metadata.
    """
    def get_historical_prices(self, ticker: str, days: int) -> pd.DataFrame:
        ticker = ticker.upper()
        try:
            logger.info(f"Fetching US prices for {ticker} via yfinance...")
            # We fetch 1 extra day to guarantee range completeness
            end_date = datetime.utcnow()
            start_date = end_date - timedelta(days=days + 1)
            
            # yfinance download
            df = yf.download(ticker, start=start_date.strftime("%Y-%m-%d"), end=end_date.strftime("%Y-%m-%d"), progress=False)
            if df is None or df.empty:
                logger.warning(f"No price data returned for US stock {ticker}.")
                return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
                
            # Clean columns and index
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.get_level_values(0)
            
            df.index.name = "time"
            df = df.rename(columns={
                "Open": "open",
                "High": "high",
                "Low": "low",
                "Close": "close",
                "Volume": "volume"
            })
            
            # Keep only needed columns and convert types
            core_cols = ["open", "high", "low", "close", "volume"]
            df = df[core_cols]
            for col in ["open", "high", "low", "close"]:
                df[col] = df[col].astype(float)
            df["volume"] = df["volume"].astype(float)
            
            # Return last N days
            return df.tail(days)
        except Exception as e:
            logger.error(f"Error fetching US stock prices for {ticker}: {e}")
            return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])

    def get_financial_ratios(self, ticker: str) -> Dict[str, Any]:
        ticker = ticker.upper()
        try:
            logger.info(f"Fetching US stock ratios for {ticker} via yfinance...")
            ticker_obj = yf.Ticker(ticker)
            info = ticker_obj.info
            
            # Map Yahoo Finance info dict to standard ratios schema
            ratios = {
                "pe": info.get("trailingPE"),
                "pb": info.get("priceToBook"),
                "roe": info.get("returnOnEquity"),
                "roa": info.get("returnOnAssets"),
                "eps": info.get("trailingEps"),
                "gross_margin": info.get("grossMargins"),
                "net_margin": info.get("profitMargins"),
                "debt_to_equity": info.get("debtToEquity")
            }
            
            # Standardize float percentages (0.25 -> 25.0) to match VnStock
            for k in ["roe", "roa", "gross_margin", "net_margin"]:
                if ratios[k] is not None:
                    ratios[k] = float(ratios[k]) * 100.0
            
            # Scale debt to ratio if in %
            if ratios["debt_to_equity"] is not None:
                # yfinance returns debtToEquity as standard percentage (e.g., 85.5 for 85.5% or 0.855 ratio)
                # Let's standardise it to ratio (VnStock ratio = D/E, e.g. 0.85)
                ratios["debt_to_equity"] = float(ratios["debt_to_equity"]) / 100.0
                    
            # Let's clean up values
            for k in ratios:
                if ratios[k] is not None:
                    ratios[k] = round(float(ratios[k]), 2)
            return ratios
        except Exception as e:
            logger.error(f"Error fetching US stock ratios for {ticker}: {e}")
            return {}

    def get_company_profile(self, ticker: str) -> Dict[str, Any]:
        ticker = ticker.upper()
        try:
            logger.info(f"Fetching US company profile for {ticker} via yfinance...")
            ticker_obj = yf.Ticker(ticker)
            info = ticker_obj.info
            
            profile = {
                "ticker": ticker,
                "name": info.get("longName", ticker),
                "industry": info.get("industry", "Unknown"),
                "description": info.get("longBusinessSummary", "No description available."),
                "capital_size": float(info.get("marketCap", 0.0)) / 1e9
            }
            return profile
        except Exception as e:
            logger.error(f"Error fetching US company profile for {ticker}: {e}")
            return {
                "ticker": ticker,
                "name": ticker,
                "industry": "Unknown",
                "description": "No description available.",
                "capital_size": 0.0
            }


class YFinanceNewsAdapter(NewsProvider):
    """
    Adapter implementing NewsProvider using Yahoo Finance news API.
    """
    def fetch_latest_news(self, ticker: str, limit: int = 15) -> List[Dict[str, Any]]:
        ticker = ticker.upper()
        try:
            logger.info(f"Fetching US news for {ticker} via yfinance...")
            ticker_obj = yf.Ticker(ticker)
            raw_news = ticker_obj.news
            if not raw_news:
                logger.warning(f"No news returned for US stock {ticker}.")
                return []
                
            news_list = []
            for art in raw_news[:limit]:
                pub_time = art.get("providerPublishTime")
                published_at_str = ""
                if pub_time:
                    # Use timezone-aware representation or simply UTC datetime isoformat
                    published_at_str = datetime.utcfromtimestamp(pub_time).isoformat()
                    
                news_list.append({
                    "title": art.get("title", ""),
                    "url": art.get("link", ""),
                    "source": art.get("publisher", "Yahoo Finance"),
                    "published_at": published_at_str,
                    "content_snippet": ""
                })
            return news_list
        except Exception as e:
            logger.error(f"Error fetching US news for {ticker}: {e}")
            return []
