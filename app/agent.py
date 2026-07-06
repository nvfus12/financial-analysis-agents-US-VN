import os
import re
import logging
from typing import Dict, Any, List
import pandas as pd

# Load environment / config
from app.app_utils.infrastructure.config import Config
from app.app_utils.infrastructure.adapters.vnstock_adapter import VnStockAdapter
from app.app_utils.infrastructure.adapters.cafef_scraper import CafeFScraper
from app.app_utils.infrastructure.adapters.finbert_adapter import FinBERTAdapter
from app.app_utils.infrastructure.adapters.llamaparse_adapter import LlamaParseAdapter
from app.app_utils.infrastructure.adapters.chromadb_adapter import ChromaDBAdapter
from app.app_utils.infrastructure.adapters.yfinance_adapter import YFinanceAdapter, YFinanceNewsAdapter
from app.app_utils.infrastructure.database.cache_repo import (
    get_cached_stock_data,
    save_stock_data_cache,
    get_cached_news,
    save_news_cache
)

logger = logging.getLogger(__name__)

# ==============================================================================
# 1. Standardized MCP-style Tool Definitions with Input Validation
# ==============================================================================

def validate_ticker(ticker: str, market: str = "vn") -> str:
    """
    Validates the ticker symbol to prevent command/SQL/prompt injections.
    - VN market: strictly 3-letter alphanumeric.
    - US market: 1 to 5 alphabetic characters or dots.
    """
    ticker = ticker.strip().upper()
    if market == "vn":
        if not re.match(r"^[A-Z0-9]{3}$", ticker):
            raise ValueError(f"Invalid Vietnamese stock ticker symbol: '{ticker}'. Must be exactly 3 alphanumeric characters.")
    else: # US
        if not re.match(r"^[A-Z.]{1,5}$", ticker):
            raise ValueError(f"Invalid US stock ticker symbol: '{ticker}'. Must be 1 to 5 alphabetic characters or dots.")
    return ticker

def get_financial_ratios(ticker: str, market: str = "vn") -> Dict[str, Any]:
    """
    Retrieves the fundamental financial ratios (P/E, P/B, ROE, ROA, Net Margin, Debt/Equity)
    for a given stock ticker symbol. Supports SQLite database caching.

    Args:
        ticker: Stock ticker symbol (e.g. 'FPT' or 'AAPL').
        market: Target stock market ('vn' or 'us').

    Returns:
        Dictionary of core financial metrics.
    """
    ticker = validate_ticker(ticker, market)
    ratios = get_cached_stock_data(ticker, "ratios")
    if not ratios:
        logger.info(f"[Tool] Cache miss for ratios of {ticker} ({market}). Fetching...")
        if market == "vn":
            vn_client = VnStockAdapter()
            ratios = vn_client.get_financial_ratios(ticker)
        else:
            us_client = YFinanceAdapter()
            ratios = us_client.get_financial_ratios(ticker)
            
        if ratios:
            save_stock_data_cache(ticker, "ratios", ratios)
        else:
            ratios = {}
    return ratios

def get_historical_prices(ticker: str, days: int = 365, market: str = "vn") -> pd.DataFrame:
    """
    Fetches the historical daily price series (Open, High, Low, Close, Volume)
    for a stock ticker over a specified number of trailing days.

    Args:
        ticker: Stock ticker symbol (e.g. 'FPT' or 'AAPL').
        days: Trailing days window (default 365).
        market: Target stock market ('vn' or 'us').

    Returns:
        Pandas DataFrame index by datetime containing price indicators.
    """
    ticker = validate_ticker(ticker, market)
    if not isinstance(days, int) or days <= 0:
        raise ValueError("Days parameter must be a positive integer.")
        
    prices = get_cached_stock_data(ticker, "prices")
    if not prices:
        logger.info(f"[Tool] Cache miss for prices of {ticker} ({market}). Fetching...")
        if market == "vn":
            vn_client = VnStockAdapter()
            df = vn_client.get_historical_prices(ticker, days)
        else:
            us_client = YFinanceAdapter()
            df = us_client.get_historical_prices(ticker, days)
            
        if not df.empty:
            # Convert DF to list of dicts for SQLite json storage
            records = df.reset_index().to_dict(orient="records")
            # Convert datetime to string for json serialization
            for rec in records:
                if "time" in rec and hasattr(rec["time"], "isoformat"):
                    rec["time"] = rec["time"].isoformat()
            save_stock_data_cache(ticker, "prices", records)
            return df
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
        
    # Reconstruct DataFrame from cache
    if isinstance(prices, dict):
        df = pd.DataFrame.from_dict(prices, orient="index")
        df.index.name = "time"
        df.index = pd.to_datetime(df.index)
        df.sort_index(inplace=True)
    else:
        df = pd.DataFrame(prices)
        if not df.empty and "time" in df.columns:
            df["time"] = pd.to_datetime(df["time"])
            df.set_index("time", inplace=True)
            df.sort_index(inplace=True)
    return df

def get_news_sentiment(ticker: str, limit: int = 10, market: str = "vn") -> List[Dict[str, Any]]:
    """
    Scrapes/Fetches news articles, scores sentiment using FinBERT, and returns articles.

    Args:
        ticker: Stock ticker symbol (e.g. 'FPT' or 'AAPL').
        limit: Max news articles to retrieve (default 10).
        market: Target stock market ('vn' or 'us').

    Returns:
        List of news items containing titles, sentiment scores and labels.
    """
    ticker = validate_ticker(ticker, market)
    articles = get_cached_news(ticker, max_age_hours=24.0)
    if not articles:
        logger.info(f"[Tool] Cache miss or news expired for {ticker} ({market}). Fetching...")
        if market == "vn":
            scraper = CafeFScraper()
            raw_news = scraper.fetch_latest_news(ticker, limit=limit)
        else:
            news_client = YFinanceNewsAdapter()
            raw_news = news_client.fetch_latest_news(ticker, limit=limit)
            
        if raw_news:
            analyzer = FinBERTAdapter()
            titles = [art["title"] for art in raw_news]
            try:
                scores = analyzer.analyze_sentiment(titles)
            except Exception as e:
                logger.error(f"FinBERT scoring failed: {e}")
                scores = [{"label": "neutral", "score": 0.0} for _ in titles]
            
            articles = []
            for art, score in zip(raw_news, scores):
                fused = dict(art)
                fused["sentiment_label"] = score["label"]
                fused["sentiment_score"] = score["score"]
                articles.append(fused)
            save_news_cache(ticker, articles)
        else:
            articles = []
    return articles

def search_financial_pdf(ticker: str, pdf_path: str, query: str, market: str = "vn") -> str:
    """
    Parses an uploaded PDF financial report via LlamaParse, indexes passages
    into a vector store (ChromaDB), and queries semantic passages.
    """
    ticker = validate_ticker(ticker, market)
    if not pdf_path or not os.path.exists(pdf_path):
        return "No financial PDF report provided."
        
    import hashlib
    with open(pdf_path, "rb") as f:
        file_hash = hashlib.sha256(f.read()).hexdigest()[:8]
    collection_name = f"report_{ticker.lower()}_{file_hash}"
    
    vdb = ChromaDBAdapter()
    check_res = vdb.query(collection_name, "tổng tài sản nợ doanh thu", limit=1)
    if not check_res:
        logger.info(f"[Tool] Indexing PDF collection '{collection_name}' via LlamaParse...")
        parser = LlamaParseAdapter()
        chunks = parser.parse_pdf(pdf_path)
        documents = [
            {
                "id": f"{ticker.lower()}_{file_hash}_{idx}",
                "text": chunk["text"],
                "metadata": chunk["metadata"]
            }
            for idx, chunk in enumerate(chunks)
        ]
        vdb.index_documents(collection_name, documents)
        
    search_results = vdb.query(collection_name, query, limit=4)
    formatted = [
        f"--- Page {res['metadata'].get('page_number', 'Unknown')} ---\n{res['text']}"
        for res in search_results
    ]
    return "\n\n".join(formatted)

# ==============================================================================
# 2. Main Graph Application Instance
# ==============================================================================

from app.agents.graph import build_graph

# Expose compiled LangGraph workflow app
app = build_graph()
