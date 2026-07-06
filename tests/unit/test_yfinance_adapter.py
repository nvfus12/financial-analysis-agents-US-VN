import pytest
from unittest.mock import MagicMock, patch
import pandas as pd
from app.app_utils.infrastructure.adapters.yfinance_adapter import YFinanceAdapter, YFinanceNewsAdapter

def test_yfinance_historical_prices():
    adapter = YFinanceAdapter()
    
    # Mock yfinance.download
    mock_df = pd.DataFrame({
        "Open": [150.0, 151.0],
        "High": [152.0, 153.0],
        "Low": [149.0, 150.0],
        "Close": [151.0, 152.0],
        "Volume": [1000000, 1100000]
    }, index=pd.to_datetime(["2026-07-01", "2026-07-02"]))
    
    with patch("yfinance.download", return_value=mock_df) as mock_download:
        df = adapter.get_historical_prices("AAPL", days=2)
        
        mock_download.assert_called_once()
        assert not df.empty
        assert "close" in df.columns
        assert df["close"].iloc[0] == 151.0
        assert df["volume"].iloc[1] == 1100000.0

def test_yfinance_financial_ratios():
    adapter = YFinanceAdapter()
    
    mock_info = {
        "trailingPE": 28.5,
        "priceToBook": 8.2,
        "returnOnEquity": 0.25,
        "returnOnAssets": 0.08,
        "trailingEps": 6.5,
        "grossMargins": 0.45,
        "profitMargins": 0.20,
        "debtToEquity": 85.5
    }
    
    # Mock Ticker.info
    with patch("yfinance.Ticker") as mock_ticker_cls:
        mock_ticker_instance = MagicMock()
        mock_ticker_instance.info = mock_info
        mock_ticker_cls.return_value = mock_ticker_instance
        
        ratios = adapter.get_financial_ratios("AAPL")
        
        mock_ticker_cls.assert_called_once_with("AAPL")
        assert ratios["pe"] == 28.5
        assert ratios["roe"] == 25.0  # converted from 0.25 -> 25.0
        assert ratios["debt_to_equity"] == 0.85  # converted from 85.5% -> 0.855 -> rounded to 0.85 due to half-to-even rounding

def test_yfinance_news():
    adapter = YFinanceNewsAdapter()
    
    mock_news = [
        {
            "uuid": "123",
            "title": "Apple launches new feature",
            "publisher": "Reuters",
            "link": "https://reuters.com/apple",
            "providerPublishTime": 1782290818,
            "type": "story"
        }
    ]
    
    with patch("yfinance.Ticker") as mock_ticker_cls:
        mock_ticker_instance = MagicMock()
        mock_ticker_instance.news = mock_news
        mock_ticker_cls.return_value = mock_ticker_instance
        
        news = adapter.fetch_latest_news("AAPL", limit=1)
        
        assert len(news) == 1
        assert news[0]["title"] == "Apple launches new feature"
        assert news[0]["source"] == "Reuters"
        assert news[0]["url"] == "https://reuters.com/apple"
