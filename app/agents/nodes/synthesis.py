import re
import logging
from typing import Dict, Any
from app.app_utils.domain.models.state import AgentState
from app.app_utils.domain.models.report import Recommendation
from app.app_utils.infrastructure.database.cache_repo import save_analysis_report
from app.app_utils.infrastructure.adapters.gemini_adapter import GeminiAdapter
from app.app_utils.infrastructure.config import Config
from app.agents.prompts import SYNTHESIS_SYSTEM_INSTRUCTION, SYNTHESIS_PROMPT_TEMPLATE

logger = logging.getLogger(__name__)

def synthesis_node(state: AgentState) -> Dict[str, Any]:
    """
    Synthesis Analyst Node (CIO).
    Combines insights from Fundamental, Technical, and Sentiment Analysts,
    uses Gemini 1.5 Pro to synthesize them into a final investment recommendation,
    and persists the output report.
    """
    ticker = state.get("ticker", "").strip().upper()
    mode = state.get("analysis_mode", "full")
    logs = state.get("logs", [])
    
    logs.append(f"[Synthesis Node] Starting final CIO synthesis report for {ticker}.")
    
    # 1. Gather intermediate insights
    fund_insights = state.get("fundamental_insights", "No fundamental analysis conducted.")
    tech_insights = state.get("technical_insights", "No technical analysis conducted.")
    sent_insights = state.get("sentiment_insights", "No sentiment analysis conducted.")
    
    # Get current price
    tech_signals = state.get("technical_signals", {})
    curr_price = tech_signals.get("current_price", 0.0)
    market = state.get("market", "vn").lower()
    curr_label = "VND" if market == "vn" else "USD"
    price_str = f"{curr_price:,.2f} {curr_label}" if curr_price > 0 else "Not Available"
    
    # Get current date string
    from datetime import datetime
    current_date_str = datetime.now().strftime("%B %d, %Y")

    # 2. Call Gemini 1.5 Pro for Synthesis (Deep Reasoning)
    try:
        # Use pro model for final summary & recommendation
        adapter = GeminiAdapter(model_name=Config.LLM_MODEL_NAME_PRO)
        
        prompt = SYNTHESIS_PROMPT_TEMPLATE.format(
            ticker=ticker,
            current_price=price_str,
            current_date=current_date_str,
            fundamental_insights=fund_insights,
            technical_insights=tech_insights,
            sentiment_insights=sent_insights
        )
        
        lang = state.get("report_language", "vi")
        lang_directive = "\n\nCRITICAL: You must write the entire output analysis and final report in Vietnamese. Keep the format EXACTLY like specified, but write all text descriptions in Vietnamese." if lang == "vi" else "\n\nCRITICAL: You must write the entire output analysis and final report in English. Keep the format EXACTLY like specified, but write all text descriptions in English."
        prompt += lang_directive
        
        report_markdown = adapter.generate_text(
            system_instruction=SYNTHESIS_SYSTEM_INSTRUCTION,
            prompt=prompt,
            temperature=0.3 # Slightly higher temperature for qualitative summary
        )
        
        # 3. Extract recommendation (BUY, SELL, HOLD) using bilingual regex
        recommendation = Recommendation.HOLD # Default fallback
        
        # Match "Recommendation: BUY" or "Khuyến nghị: MUA" (and variations)
        match = re.search(
            r"(Recommendation|Khuyến\s*nghị)\s*:\s*\**\s*(BUY|SELL|HOLD|MUA|BÁN|NẮM\s*GIỮ|GIỮ)", 
            report_markdown, 
            re.IGNORECASE
        )
        if match:
            rec_val = match.group(2).upper()
            if rec_val in ["BUY", "MUA"]:
                recommendation = Recommendation.BUY
            elif rec_val in ["SELL", "BÁN"]:
                recommendation = Recommendation.SELL
            else:
                recommendation = Recommendation.HOLD
            logs.append(f"[Synthesis Node] Decoded recommendation from header: {recommendation.value}")
        else:
            # Fallback scan of the top section of report
            upper_content = report_markdown.upper()[:1200]
            if "BUY" in upper_content or "MUA" in upper_content:
                recommendation = Recommendation.BUY
            elif "SELL" in upper_content or "BÁN" in upper_content:
                recommendation = Recommendation.SELL
            elif "HOLD" in upper_content or "NẮM GIỮ" in upper_content or "GIỮ" in upper_content:
                recommendation = Recommendation.HOLD
            logs.append(f"[Synthesis Node] Recommendation tag not matched. Defaulting from content scanning to: {recommendation.value}")

        # 4. Save report in SQLite analysis_history
        save_analysis_report(ticker, mode, recommendation.value, report_markdown)
        logs.append("[Synthesis Node] Analysis report saved to history database.")
        
        return {
            "logs": logs,
            "final_recommendation": recommendation.value,
            "final_report_markdown": report_markdown
        }
    except Exception as e:
        logger.error(f"Synthesis node failed: {e}")
        logs.append(f"[Synthesis Node] CIO Synthesis failed: {e}")
        return {
            "logs": logs,
            "final_recommendation": "HOLD",
            "final_report_markdown": f"# Analysis Failed\nAn error occurred while compiling the final report: {e}"
        }
