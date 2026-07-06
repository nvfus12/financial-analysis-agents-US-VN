import re
import json
import logging
from typing import Dict, Any
from app.app_utils.domain.models.state import AgentState
from app.app_utils.infrastructure.adapters.gemini_adapter import GeminiAdapter
from app.app_utils.infrastructure.config import Config
from app.agents.prompts import ORCHESTRATOR_SYSTEM_INSTRUCTION, ORCHESTRATOR_PROMPT_TEMPLATE

logger = logging.getLogger(__name__)

def orchestrator_node(state: AgentState) -> Dict[str, Any]:
    """
    Lead Coordinator Node.
    Validates input stock ticker and schedules specialist analysis nodes.
    """
    ticker = state.get("ticker", "").strip().upper()
    mode = state.get("analysis_mode", "full").lower()
    pdf_path = state.get("pdf_path", "")
    market = state.get("market", "vn").lower()
    
    logs = state.get("logs", [])
    logs.append(f"[Orchestrator] Planning investment analysis for ticker '{ticker}' (Market: {market}, Mode: {mode}).")
    
    # 1. Deterministic validation to shift intelligence left (Day 3/4 security standards)
    if not ticker:
        logs.append("[Orchestrator] Input validation failed: Ticker is empty.")
        return {
            "logs": logs,
            "final_report_markdown": "# Error\nStock ticker is missing or empty."
        }
        
    is_valid = False
    if market == "vn":
        if re.match(r"^[A-Z0-9]{3}$", ticker):
            is_valid = True
        err_msg = "Must be exactly 3 alphanumeric characters."
    else: # US
        if re.match(r"^[A-Z.]{1,5}$", ticker):
            is_valid = True
        err_msg = "Must be 1 to 5 alphabetic characters or dots."
        
    if not is_valid:
        logs.append(f"[Orchestrator] Input validation failed: Ticker '{ticker}' is invalid for market {market}.")
        return {
            "logs": logs,
            "final_report_markdown": f"# Error\nInvalid stock ticker symbol: '{ticker}' for market '{market}'. {err_msg}"
        }
        
    try:
        adapter = GeminiAdapter(model_name=Config.LLM_MODEL_NAME_FLASH)
        pdf_uploaded = "Yes" if pdf_path else "No"
        
        prompt = ORCHESTRATOR_PROMPT_TEMPLATE.format(
            ticker=ticker,
            mode=mode,
            pdf_uploaded=pdf_uploaded
        )
        
        lang = state.get("report_language", "vi")
        lang_directive = "\n\nCRITICAL: You must write the 'strategy' field output in Vietnamese." if lang == "vi" else "\n\nCRITICAL: You must write the 'strategy' field output in English."
        prompt += lang_directive
        
        res_text = adapter.generate_text(
            system_instruction=ORCHESTRATOR_SYSTEM_INSTRUCTION,
            prompt=prompt
        )
        
        # Clean markdown code fences if output is wrapped
        clean_text = res_text.strip()
        if clean_text.startswith("```json"):
            clean_text = clean_text[7:]
        if clean_text.endswith("```"):
            clean_text = clean_text[:-3]
        clean_text = clean_text.strip()
        
        plan = json.loads(clean_text)
        
        val_error = plan.get("validation_error")
        if val_error:
            logs.append(f"[Orchestrator] Input validation error: {val_error}")
            return {
                "logs": logs,
                "final_report_markdown": f"# Input Validation Error\n{val_error}"
            }
            
        planned_nodes = plan.get("planned_nodes", [])
        strategy_notes = plan.get("strategy_notes", "")
        
        logs.append(f"[Orchestrator] Scheduled sub-agents: {planned_nodes}. Strategy: {strategy_notes}")
        
        # Initialize raw_financials dictionary with planning metadata
        raw_financials = state.get("raw_financials", {})
        raw_financials["planned_nodes"] = planned_nodes
        raw_financials["strategy_notes"] = strategy_notes
        
        return {
            "ticker": ticker,
            "market": market,
            "logs": logs,
            "raw_financials": raw_financials
        }
        
    except Exception as e:
        logger.error(f"Orchestrator node failed: {e}")
        # Rule-based fallback planning
        planned_nodes = ["fundamental", "technical", "sentiment"]
        if mode == "fundamental":
            planned_nodes = ["fundamental", "sentiment"]
        elif mode == "technical":
            planned_nodes = ["technical"]
            
        logs.append(f"[Orchestrator] Planning LLM failed: {e}. Falling back to default list: {planned_nodes}")
        
        raw_financials = state.get("raw_financials", {})
        raw_financials["planned_nodes"] = planned_nodes
        raw_financials["strategy_notes"] = "Fallback default planning."
        
        return {
            "ticker": ticker,
            "market": market,
            "logs": logs,
            "raw_financials": raw_financials
        }
