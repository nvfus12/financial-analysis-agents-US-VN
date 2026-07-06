import logging
from typing import Dict, Any, List
from app.app_utils.domain.models.state import AgentState
from app.app_utils.infrastructure.adapters.gemini_adapter import GeminiAdapter
from app.app_utils.infrastructure.config import Config
from app.agents.prompts import SENTIMENT_SYSTEM_INSTRUCTION, SENTIMENT_PROMPT_TEMPLATE
from app.agent import get_news_sentiment

logger = logging.getLogger(__name__)

def sentiment_node(state: AgentState) -> Dict[str, Any]:
    """
    Sentiment Analyst Node.
    Fetches ticker news (with caching), scores sentiment using FinBERT,
    calculates stats, and evaluates market sentiment using Gemini LLM.
    """
    ticker = state.get("ticker", "").strip().upper()
    market = state.get("market", "vn").lower()
    logs = state.get("logs", [])
    
    logs.append(f"[Sentiment Node] Starting news sentiment analysis for {ticker} ({market}).")
    
    # 1. Fetch News and analyze sentiment using unified market-aware tool
    try:
        articles = get_news_sentiment(ticker, limit=10, market=market)
    except Exception as e:
        logger.error(f"Failed to fetch news inside sentiment node: {e}")
        articles = []
        logs.append(f"[Sentiment Node] News retrieval failed: {e}")

    if not articles:
        return {
            "logs": logs,
            "sentiment_insights": "Sentiment analysis unavailable: No news articles found."
        }

    logs.append(f"[Sentiment Node] Loaded {len(articles)} articles.")

    # 2. Calculate Sentiment statistics
    total_score = 0.0
    pos_count = neg_count = neu_count = 0
    formatted_news = []
    
    for idx, art in enumerate(articles):
        score = art["sentiment_score"]
        label = art["sentiment_label"]
        total_score += score
        
        if label == "positive":
            pos_count += 1
        elif label == "negative":
            neg_count += 1
        else:
            neu_count += 1
            
        formatted_news.append(
            f"{idx+1}. {art['title']}\n"
            f"   Source: {art['source']} | Label: {label.upper()} (Score: {score:.2f})\n"
            f"   Snippet: {art.get('content_snippet', 'None') or 'None'}"
        )
        
    avg_score = total_score / len(articles)
    news_context = "\n\n".join(formatted_news)
    
    sentiment_summary = (
        f"Average News Sentiment Score: {avg_score:.2f} (Scale: -1.0 to 1.0)\n"
        f"Distribution: {pos_count} Positive, {neg_count} Negative, {neu_count} Neutral"
    )
    
    logs.append(f"[Sentiment Node] Compiled stats: Avg={avg_score:.2f} (Pos:{pos_count}, Neg:{neg_count}).")

    # 3. LLM Analysis
    try:
        adapter = GeminiAdapter(model_name=Config.LLM_MODEL_NAME_FLASH)
        prompt = SENTIMENT_PROMPT_TEMPLATE.format(
            ticker=ticker,
            news_context=f"{sentiment_summary}\n\n{news_context}"
        )
        
        lang = state.get("report_language", "vi")
        lang_directive = "\n\nCRITICAL: You must write the entire output analysis in Vietnamese." if lang == "vi" else "\n\nCRITICAL: You must write the entire output analysis in English."
        prompt += lang_directive
        
        insights = adapter.generate_text(
            system_instruction=SENTIMENT_SYSTEM_INSTRUCTION,
            prompt=prompt
        )
        
        logs.append("[Sentiment Node] Successfully generated sentiment insights.")
        
        return {
            "logs": logs,
            "scraped_news": articles,
            "sentiment_insights": insights
        }
    except Exception as e:
        logger.error(f"Sentiment LLM generation failed: {e}")
        logs.append(f"[Sentiment Node] LLM failed: {e}")
        return {
            "logs": logs,
            "sentiment_insights": f"Sentiment analysis failed due to system error: {e}"
        }
