import os
import logging
from typing import Dict, Any
from app.app_utils.domain.models.state import AgentState
from app.app_utils.infrastructure.adapters.gemini_adapter import GeminiAdapter
from app.app_utils.infrastructure.config import Config
from app.agents.prompts import FUNDAMENTAL_SYSTEM_INSTRUCTION, FUNDAMENTAL_PROMPT_TEMPLATE
from app.agent import get_financial_ratios, search_financial_pdf

logger = logging.getLogger(__name__)

def fundamental_node(state: AgentState) -> Dict[str, Any]:
    """
    Fundamental Analyst Node.
    Fetches financial ratios (with caching), retrieves relevant context using ChromaDB,
    and analyzes financial health via Gemini LLM.
    """
    ticker = state.get("ticker", "").strip().upper()
    pdf_path = state.get("pdf_path", "")
    market = state.get("market", "vn").lower()
    logs = state.get("logs", [])
    
    logs.append(f"[Fundamental Node] Starting fundamental analysis for {ticker} ({market}).")
    
    # 1. Fetch Financial Ratios using unified market-aware tool
    try:
        ratios = get_financial_ratios(ticker, market)
        if ratios:
            logs.append(f"[Fundamental Node] Loaded financial ratios.")
        else:
            logs.append(f"[Fundamental Node] Warning: Financial ratios not available.")
            ratios = {}
    except Exception as e:
        logger.error(f"Failed to fetch ratios inside fundamental node: {e}")
        ratios = {}
        logs.append(f"[Fundamental Node] Ratios retrieval failed: {e}")

    # 2. PDF RAG Indexing & Retrieval using unified market-aware tool
    pdf_context = "No PDF financial report uploaded."
    if pdf_path and os.path.exists(pdf_path):
        try:
            query_str = f"Báo cáo tài chính kết quả kinh doanh doanh thu lợi nhuận nợ của {ticker}"
            pdf_context = search_financial_pdf(ticker, pdf_path, query_str, market)
            logs.append(f"[Fundamental Node] Completed PDF search query.")
        except Exception as e:
            logger.error(f"Fundamental Node RAG failed: {e}")
            logs.append(f"[Fundamental Node] RAG pipeline error: {e}. Proceeding without PDF context.")
            pdf_context = f"Error reading PDF: {e}"

    # 3. LLM Analysis
    try:
        adapter = GeminiAdapter(model_name=Config.LLM_MODEL_NAME_FLASH)
        ratios_str = ""
        if ratios:
            ratios_str = ", ".join([f"{k.upper()}: {v}" for k, v in ratios.items() if v is not None])
            
        prompt = FUNDAMENTAL_PROMPT_TEMPLATE.format(
            ticker=ticker,
            ratios=ratios_str if ratios_str else "Not Available",
            pdf_context=pdf_context
        )
        
        lang = state.get("report_language", "vi")
        lang_directive = "\n\nCRITICAL: You must write the entire output analysis in Vietnamese." if lang == "vi" else "\n\nCRITICAL: You must write the entire output analysis in English."
        prompt += lang_directive
        
        insights = adapter.generate_text(
            system_instruction=FUNDAMENTAL_SYSTEM_INSTRUCTION,
            prompt=prompt
        )
        
        logs.append("[Fundamental Node] Successfully generated financial insights.")
        
        # Save ratios in raw_financials state dict
        raw_financials = state.get("raw_financials", {})
        raw_financials.update(ratios)
        
        return {
            "logs": logs,
            "raw_financials": raw_financials,
            "fundamental_insights": insights
        }
    except Exception as e:
        logger.error(f"Fundamental LLM generation failed: {e}")
        logs.append(f"[Fundamental Node] LLM failed: {e}")
        return {
            "logs": logs,
            "fundamental_insights": f"Fundamental analysis failed due to system error: {e}"
        }
