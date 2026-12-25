"""The readers turn each provider's saved reply into offers without losing what they say."""

import copy
import json
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest

from heimdall_api.offer import Abilities, Allowance, Door, Hours, Limits, Offer, Price, When
from heimdall_api.sources import (
    BY_CONNECTION,
    SOURCES,
    anthropic,
    models_dev,
    openai,
    opencode,
    openrouter,
    vercel,
)
from heimdall_api.sources._common import Reading, money, number


def load(text: str) -> Any:
    return json.loads(text, parse_float=Decimal)


READ_AT = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)

OPENROUTER = load(
    r"""{"data": [{"id": "anthropic/claude-haiku-5.5", "canonical_slug": """
    r""""anthropic/claude-haiku-5.5-20261007", "hugging_face_id": null, "is_open_weight": """
    r"""false, "name": "Anthropic: Claude Haiku 5.5", "created": 1791397883, "description": """
    r""""Claude Haiku 5.5 is Anthropic's small, fast model for high-volume, cost-sensitive """
    r"""work such as summarization, subagents, and browser use. It succeeds Claude Haiku 4.5 """
    r"""with stronger coding, computer use, and...", "context_length": 1000000, """
    r""""architecture": {"modality": "text+image+file->text", "input_modalities": ["text", """
    r""""image", "file"], "output_modalities": ["text"], "tokenizer": "Claude", """
    r""""instruct_type": null}, "pricing": {"prompt": "0.0000001", "completion": """
    r""""0.0000005", "web_search": "0.01", "input_cache_read": "0.00000001", """
    r""""input_cache_write": "0.000000125", "input_cache_write_1h": "0.0000002", """
    r""""overrides": [{"min_prompt_tokens": 100000, "prompt": "0.0000005", "completion": """
    r""""0.0000025", "input_cache_read": "0.00000005", "input_cache_write": "0.000000625", """
    r""""input_cache_write_1h": "0.000001"}]}, "top_provider": {"context_length": 1000000, """
    r""""max_completion_tokens": 128000, "is_moderated": true}, "per_request_limits": null, """
    r""""supported_parameters": ["include_reasoning", "max_completion_tokens", "max_tokens", """
    r""""reasoning", "reasoning_effort", "response_format", "stop", "structured_outputs", """
    r""""tool_choice", "tools", "verbosity"], "default_parameters": {}, "supported_voices": """
    r"""null, "knowledge_cutoff": null, "expiration_date": null, "links": {"details": """
    r""""/api/v1/models/anthropic/claude-haiku-5.5-20261007/endpoints"}, "endpoints": """
    r"""["/api/v1/chat/completions", "/api/v1/completions", "/api/v1/messages", """
    r""""/api/v1/responses"], "benchmarks": {"design_arena": [{"arena": "agents", """
    r""""category": "codetovideo", "elo": 1069, "win_rate": "39.9", "rank": 26}, {"arena": """
    r""""agents", "category": "fullstack", "elo": 1261, "win_rate": "41.5", "rank": 29}, """
    r"""{"arena": "agents", "category": "mobileapps", "elo": 1181, "win_rate": "43.8", """
    r""""rank": 35}, {"arena": "agents", "category": "pdf", "elo": 1165, "win_rate": "49.1", """
    r""""rank": 31}, {"arena": "agents", "category": "spreadsheet", "elo": 1178, "win_rate": """
    r"""50, "rank": 21}, {"arena": "models", "category": "3d", "elo": 1275, "win_rate": """
    r""""53.9", "rank": 30}, {"arena": "models", "category": "asciiart", "elo": 1197, """
    r""""win_rate": "47.9", "rank": 28}, {"arena": "models", "category": "codecategories", """
    r""""elo": 1337, "win_rate": "50.5", "rank": 37}, {"arena": "models", "category": """
    r""""dataviz", "elo": 1275, "win_rate": "50.7", "rank": 23}, {"arena": "models", """
    r""""category": "gamedev", "elo": 1281, "win_rate": "52.6", "rank": 25}, {"arena": """
    r""""models", "category": "svg", "elo": 1262, "win_rate": "45.4", "rank": 32}, {"arena": """
    r""""models", "category": "uicomponent", "elo": 1257, "win_rate": "49.8", "rank": 36}, """
    r"""{"arena": "models", "category": "website", "elo": 1304, "win_rate": "48.2", "rank": """
    r"""53}], "artificial_analysis": {"intelligence_index": 34, "coding_index": null, """
    r""""agentic_index": null, "finance_and_accounting_index": 45, "strategy_and_ops_index": """
    r"""43, "legal_index": 40, "healthcare_and_medical_index": 38, "engineering_index": 39, """
    r""""economics_index": 45, "cyber_index": null, "openness_index": null, """
    r""""multilingual_index": null, "decision_index": 76, "coding_agent_index": 30}}, """
    r""""reasoning": {"mandatory": false, "supported_efforts": ["max", "xhigh", "high", """
    r""""medium", "low", "none"], "default_effort": "medium"}}, {"id": """
    r""""minimax/minimax-m3.1-flash", "canonical_slug": """
    r""""minimax/minimax-m3.1-flash-20261019", "hugging_face_id": """
    r""""MiniMaxAI/MiniMax-M3.1-Flash", "is_open_weight": true, "name": "MiniMax: MiniMax """
    r"""M3.1 Flash", "created": 1792379569, "description": "MiniMax-M3.1-Flash is a """
    r"""multimodal model from MiniMax. Compared with M3, it delivers significant """
    r"""improvements across multiple benchmarks, particularly in complex agentic tasks, """
    r"""coding, and cybersecurity. It is built for complex,...", "context_length": 1048576, """
    r""""architecture": {"modality": "text+image+video->text", "input_modalities": ["text", """
    r""""image", "video"], "output_modalities": ["text"], "tokenizer": "Other", """
    r""""instruct_type": null}, "pricing": {"prompt": "0.000000075", "completion": """
    r""""0.0000003", "input_cache_read": "0.0000000075", "overrides": [{"utc_start": 1500, """
    r""""utc_end": 100, "prompt": "0.000000075", "completion": "0.0000003", """
    r""""input_cache_read": "0.0000000075"}, {"utc_start": 100, "utc_end": 1500, "prompt": """
    r""""0.00000015", "completion": "0.0000006", "input_cache_read": "0.000000015"}]}, """
    r""""top_provider": {"context_length": 1048576, "max_completion_tokens": 524288, """
    r""""is_moderated": false}, "per_request_limits": null, "supported_parameters": """
    r"""["frequency_penalty", "include_reasoning", "logit_bias", "logprobs", "max_tokens", """
    r""""min_p", "parallel_tool_calls", "presence_penalty", "reasoning", "reasoning_effort", """
    r""""repetition_penalty", "response_format", "seed", "stop", "structured_outputs", """
    r""""temperature", "tool_choice", "tools", "top_k", "top_logprobs", "top_p"], """
    r""""default_parameters": {}, "supported_voices": null, "knowledge_cutoff": null, """
    r""""expiration_date": null, "links": {"details": """
    r""""/api/v1/models/minimax/minimax-m3.1-flash-20261019/endpoints"}, "endpoints": """
    r"""["/api/v1/chat/completions", "/api/v1/completions", "/api/v1/messages", """
    r""""/api/v1/responses"], "benchmarks": {"design_arena": [], "artificial_analysis": """
    r"""{"intelligence_index": null, "coding_index": null, "agentic_index": null, """
    r""""finance_and_accounting_index": null, "strategy_and_ops_index": null, "legal_index": """
    r"""null, "healthcare_and_medical_index": 34, "engineering_index": null, """
    r""""economics_index": null, "cyber_index": null, "openness_index": 28, """
    r""""multilingual_index": null, "decision_index": null, "coding_agent_index": null}}, """
    r""""reasoning": {"mandatory": true, "supported_efforts": ["max", "xhigh", "high", """
    r""""medium", "low"], "default_effort": "max"}}, {"id": "deepseek/deepseek-v4-pro-0813", """
    r""""canonical_slug": "deepseek/deepseek-v4-pro-20260813", "hugging_face_id": """
    r""""deepseek-ai/DeepSeek-V4-Pro-0813", "is_open_weight": true, "name": "DeepSeek: """
    r"""DeepSeek V4 Pro 0813", "created": 1786549364, "description": "DeepSeek V4 Pro 0813 """
    r"""is a large-scale mixture-of-experts model from DeepSeek. This is the GA release of """
    r"""DeepSeek V4 Pro.", "context_length": 1048576, "architecture": {"modality": """
    r""""text->text", "input_modalities": ["text"], "output_modalities": ["text"], """
    r""""tokenizer": "DeepSeek", "instruct_type": null}, "pricing": {"prompt": "0.00000066", """
    r""""completion": "0.00000198", "input_cache_read": "0.000000022", "overrides": """
    r"""[{"utc_days": ["saturday", "sunday"], "prompt": "0.00000066", "completion": """
    r""""0.00000198", "input_cache_read": "0.000000022"}, {"utc_days": ["monday", "tuesday", """
    r""""wednesday", "thursday", "friday"], "utc_start": 0, "utc_end": 100, "prompt": """
    r""""0.00000066", "completion": "0.00000198", "input_cache_read": "0.000000022"}, """
    r"""{"utc_days": ["monday", "tuesday", "wednesday", "thursday", "friday"], "utc_start": """
    r"""100, "utc_end": 400, "prompt": "0.00000132", "completion": "0.00000396", """
    r""""input_cache_read": "0.000000044"}, {"utc_days": ["monday", "tuesday", "wednesday", """
    r""""thursday", "friday"], "utc_start": 400, "utc_end": 600, "prompt": "0.00000066", """
    r""""completion": "0.00000198", "input_cache_read": "0.000000022"}, {"utc_days": """
    r"""["monday", "tuesday", "wednesday", "thursday", "friday"], "utc_start": 600, """
    r""""utc_end": 1000, "prompt": "0.00000132", "completion": "0.00000396", """
    r""""input_cache_read": "0.000000044"}, {"utc_days": ["monday", "tuesday", "wednesday", """
    r""""thursday", "friday"], "utc_start": 1000, "utc_end": 0, "prompt": "0.00000066", """
    r""""completion": "0.00000198", "input_cache_read": "0.000000022"}]}, "top_provider": """
    r"""{"context_length": 1048576, "max_completion_tokens": 393216, "is_moderated": false}, """
    r""""per_request_limits": null, "supported_parameters": ["frequency_penalty", """
    r""""include_reasoning", "logit_bias", "logprobs", "max_tokens", "min_p", """
    r""""presence_penalty", "reasoning", "reasoning_effort", "repetition_penalty", """
    r""""response_format", "seed", "stop", "structured_outputs", "temperature", """
    r""""tool_choice", "tools", "top_k", "top_logprobs", "top_p"], "default_parameters": """
    r"""{"temperature": 1, "top_p": 1}, "supported_voices": null, "knowledge_cutoff": null, """
    r""""expiration_date": null, "links": {"details": """
    r""""/api/v1/models/deepseek/deepseek-v4-pro-20260813/endpoints"}, "endpoints": """
    r"""["/api/v1/chat/completions", "/api/v1/completions", "/api/v1/messages", """
    r""""/api/v1/responses"], "benchmarks": {"design_arena": [], "artificial_analysis": """
    r"""{"intelligence_index": null, "coding_index": null, "agentic_index": null, """
    r""""finance_and_accounting_index": null, "strategy_and_ops_index": null, "legal_index": """
    r"""null, "healthcare_and_medical_index": null, "engineering_index": null, """
    r""""economics_index": null, "cyber_index": null, "openness_index": 44, """
    r""""multilingual_index": null, "decision_index": null, "coding_agent_index": null}}, """
    r""""reasoning": {"mandatory": false, "supported_efforts": ["max", "high", "low", """
    r""""none"], "default_effort": "high"}}, {"id": "openrouter/auto", "canonical_slug": """
    r""""openrouter/auto", "hugging_face_id": null, "is_open_weight": false, "name": "Auto """
    r"""Router", "created": 1793885889, "description": "Auto is OpenRouter’s flagship model """
    r"""router, built for general-purpose usage. Each request bills at the routed model's """
    r"""rate (API pricing shows -1). It adapts to each request, choosing cost-optimal """
    r"""models...", "context_length": 2000000, "architecture": {"modality": """
    r""""text+image+file+audio+video->text+image", "input_modalities": ["text", "image", """
    r""""audio", "file", "video"], "output_modalities": ["text", "image"], "tokenizer": """
    r""""Router", "instruct_type": null}, "pricing": {"prompt": "-1", "completion": "-1"}, """
    r""""top_provider": {"context_length": null, "max_completion_tokens": 65536, """
    r""""is_moderated": false}, "per_request_limits": null, "supported_parameters": """
    r"""["frequency_penalty", "include_reasoning", "logit_bias", "logprobs", """
    r""""max_completion_tokens", "max_tokens", "min_p", "parallel_tool_calls", """
    r""""presence_penalty", "reasoning", "reasoning_effort", "repetition_penalty", """
    r""""response_format", "seed", "stop", "strict_tool_schemas", "structured_outputs", """
    r""""temperature", "tool_choice", "tools", "top_k", "top_logprobs", "top_p", """
    r""""verbosity"], "default_parameters": {}, "supported_voices": null, """
    r""""knowledge_cutoff": null, "expiration_date": null, "links": {"details": """
    r""""/api/v1/models/openrouter/auto/endpoints"}, "endpoints": """
    r"""["/api/v1/chat/completions", "/api/v1/completions", "/api/v1/messages", """
    r""""/api/v1/responses"]}, {"id": "~google/gemini-helium-latest", "canonical_slug": """
    r""""~google/gemini-helium-latest", "alias_target": {"slug": "google/gemini-helium", """
    r""""name": "Google: Gemini Helium"}, "hugging_face_id": null, "is_open_weight": false, """
    r""""name": "Google: Gemini Helium Latest", "created": 1797612338, "description": "This """
    r"""model always redirects to the latest model in the Gemini Helium family.", """
    r""""context_length": 1048576, "architecture": {"modality": """
    r""""text+image+file+audio+video->text", "input_modalities": ["audio", "file", "image", """
    r""""text", "video"], "output_modalities": ["text"], "tokenizer": "Router", """
    r""""instruct_type": null}, "pricing": {"prompt": "0.0000015", "completion": """
    r""""0.0000075", "image": "0.0000015", "audio": "0.0000015", "input_audio_cache": """
    r""""0.000000075", "web_search": "0.014", "internal_reasoning": "0.0000075", """
    r""""input_cache_read": "0.000000075"}, "top_provider": {"context_length": 1048576, """
    r""""max_completion_tokens": 65536, "is_moderated": false}, "per_request_limits": null, """
    r""""supported_parameters": ["include_reasoning", "max_tokens", "reasoning", """
    r""""reasoning_effort", "response_format", "seed", "stop", "structured_outputs", """
    r""""temperature", "tool_choice", "tools", "top_p"], "default_parameters": """
    r"""{"temperature": null, "top_p": null, "top_k": null, "frequency_penalty": null, """
    r""""presence_penalty": null, "repetition_penalty": null}, "supported_voices": null, """
    r""""knowledge_cutoff": null, "expiration_date": null, "links": {"details": """
    r""""/api/v1/models/~google/gemini-helium-latest/endpoints"}, "endpoints": """
    r"""["/api/v1/chat/completions", "/api/v1/completions", "/api/v1/messages", """
    r""""/api/v1/responses"], "reasoning": {"mandatory": true, "supported_efforts": """
    r"""["xhigh", "high", "medium", "low", "minimal"], "default_effort": "medium"}}, {"id": """
    r""""openai/gpt-5.6-sol", "canonical_slug": "openai/gpt-5.6-sol-20260709", """
    r""""hugging_face_id": null, "is_open_weight": false, "name": "OpenAI: GPT-5.6 Sol", """
    r""""created": 1783590850, "description": "GPT-5.6 Sol is the flagship model in OpenAI's """
    r"""GPT-5.6 series. It is suited for complex reasoning, coding, and agentic workflows, """
    r"""and is particularly strong at command-line and multi-step coding tasks...", """
    r""""context_length": 1050000, "architecture": {"modality": "text+image+file->text", """
    r""""input_modalities": ["file", "image", "text"], "output_modalities": ["text"], """
    r""""tokenizer": "GPT", "instruct_type": null}, "pricing": {"prompt": "0.0000055", """
    r""""completion": "0.000033", "web_search": "0.01", "input_cache_read": "0.00000055", """
    r""""input_cache_write": "0.000006875", "overrides": [{"min_prompt_tokens": 272000, """
    r""""prompt": "0.000011", "completion": "0.0000495", "input_cache_read": "0.0000011", """
    r""""input_cache_write": "0.00001375"}]}, "top_provider": {"context_length": 1050000, """
    r""""max_completion_tokens": 128000, "is_moderated": false}, "per_request_limits": null, """
    r""""supported_parameters": ["include_reasoning", "max_completion_tokens", "max_tokens", """
    r""""reasoning", "reasoning_effort", "response_format", "seed", "structured_outputs", """
    r""""tool_choice", "tools", "verbosity"], "default_parameters": {"temperature": null, """
    r""""top_p": null, "top_k": null, "frequency_penalty": null, "presence_penalty": null, """
    r""""repetition_penalty": null}, "supported_voices": null, "knowledge_cutoff": """
    r""""2026-02-16", "expiration_date": null, "links": {"details": """
    r""""/api/v1/models/openai/gpt-5.6-sol-20260709/endpoints"}, "endpoints": """
    r"""["/api/v1/chat/completions", "/api/v1/completions", "/api/v1/messages", """
    r""""/api/v1/responses"], "reasoning": {"mandatory": false, "default_enabled": true, """
    r""""supported_efforts": ["max", "xhigh", "high", "medium", "low", "none"], """
    r""""default_effort": "medium"}}], "total_count": 6, "links": {"next": null}}"""
)

OPENCODE_GO = load(
    r"""{"object": "list", "data": [{"id": "deepseek-v4.1-flash", "object": "model", """
    r""""created": 1798146315, "owned_by": "opencode", "name": "DeepSeek V4.1 Flash 1214", """
    r""""canonical_id": "deepseek/deepseek-v4.1-flash-1214", "type": "chat", "description": """
    r""""December 14 update of DeepSeek V4.1 Flash with improved long-horizon agentic tasks, """
    r"""computer use, and project building", "family": "deepseek-flash", "open_weights": """
    r"""true, "knowledge": "2025-05", "release_date": "2026-12-14", "last_updated": """
    r""""2026-12-14", "modalities": {"input": ["text", "image/jpeg", "image/png", """
    r""""image/gif", "image/webp"], "output": ["text"]}, "capabilities": {"tools": """
    r"""{"supported": true}, "reasoning": {"supported": true, "effort": ["low", "high", """
    r""""max"]}, "structured_output": true, "temperature": true, "top_p": true, "top_k": """
    r"""true, "system_updates": true, "effort_updates": false}, "limit": {"context": """
    r"""1000000, "output": 384000}, "cost": {"text": {"input": {"price": "0.15", "cache": """
    r"""{"read": "0.003"}}, "output": {"price": "0.6"}}, "multipliers": [{"when": """
    r"""{"utc_days": {"in": ["mon", "tue", "wed", "thu", "fri"]}, "any": [{"all": """
    r"""[{"utc_hours": {"gte": "01:00"}}, {"utc_hours": {"lt": "04:00"}}]}, {"all": """
    r"""[{"utc_hours": {"gte": "06:00"}}, {"utc_hours": {"lt": "10:00"}}]}]}, "factor": """
    r"""2}]}, "api": {"chat-completions": {"base_url": """
    r""""https://opencode.ai/inference/go/openai/v1", "sdk": {"aisdk": """
    r""""@ai-sdk/openai-compatible", "opencodeai": "@opencode/ai/providers/openai-compatible"""
    r""""}, "compatibility": {"reasoning_field": "reasoning_content"}, "capabilities": """
    r"""{"system_updates": true, "tools": {"choice": ["auto", "none", "required", "tool"], """
    r""""updates": [], "async": false}}}}, "recommended_api": "chat-completions", "go": """
    r"""{"monthly_usage": {"go": 100, "go-plus": 200, "go-teams": 105}, "training": false, """
    r""""zdr": true, "limited_regions": false, "featured": true}}, {"id": """
    r""""claude-haiku-5-5", "object": "model", "created": 1798146315, "owned_by": """
    r""""opencode", "name": "Claude Haiku 5.5", "canonical_id": """
    r""""anthropic/claude-haiku-5-5", "type": "chat", "description": "Fast Claude model for """
    r"""responsive assistance, classification, and lightweight agents", "family": """
    r""""claude-haiku", "open_weights": false, "knowledge": "2026-06", "release_date": """
    r""""2026-10-07", "last_updated": "2026-10-07", "modalities": {"input": ["text", """
    r""""image/jpeg", "image/png", "image/gif", "image/webp", "application/pdf"], "output": """
    r"""["text"]}, "capabilities": {"tools": {"supported": true}, "reasoning": {"supported": """
    r"""true, "default": {"type": "effort", "value": "medium"}, "toggle": true, "effort": """
    r"""["low", "medium", "high", "xhigh", "max"]}, "structured_output": true, """
    r""""temperature": false, "top_p": false, "top_k": false, "system_updates": true, """
    r""""effort_updates": true}, "limit": {"context": 1000000, "output": 128000}, "cost": """
    r"""{"text": {"input": {"price": "0.1", "cache": {"read": "0.01", "write": "0.125"}, """
    r""""overrides": [{"when": {"context": {"gt": 100000}}, "price": "0.5", "cache": """
    r"""{"read": "0.05", "write": "0.625"}}]}, "output": {"price": "0.5", "overrides": """
    r"""[{"when": {"context": {"gt": 100000}}, "price": "2.5"}]}}}, "api": {"messages": """
    r"""{"base_url": "https://opencode.ai/inference/go/anthropic/v1", "sdk": {"aisdk": """
    r""""@ai-sdk/anthropic", "opencodeai": "@opencode/ai/providers/anthropic"}, """
    r""""capabilities": {"system_updates": true, "effort_updates": true, "tools": {"strict": """
    r"""true, "choice": ["auto", "none", "required", "tool"], "search": true, "updates": """
    r"""["add", "remove", "replace"], "async": true}}}}, "recommended_api": "messages", """
    r""""go": {"monthly_usage": {"go": 15, "go-plus": 60, "go-teams": 20}, "training": """
    r"""false, "zdr": false, "limited_regions": false, "featured": true}}, {"id": """
    r""""subq-savant-1.5", "object": "model", "created": 1798146315, "owned_by": "opencode", """
    r""""name": "SubQ Savant 1.5", "canonical_id": "subquadratic/subq-savant-1.5", "type": """
    r""""chat", "description": "Subquadratic's long-context reasoning model that reads up to """
    r"""4M tokens in one request, with tool calling, structured outputs, and image and PDF """
    r"""input", "family": "subq-savant", "open_weights": false, "release_date": """
    r""""2026-12-22", "last_updated": "2026-12-22", "status": "beta", "modalities": """
    r"""{"input": ["text", "image/png", "image/jpeg", "image/webp", "application/pdf"], """
    r""""output": ["text"]}, "capabilities": {"tools": {"supported": true}, "reasoning": """
    r"""{"supported": true, "default": {"type": "effort", "value": "high"}, "effort": """
    r"""["low", "high", "max"]}, "cache": {"implicit": true}, "structured_output": true, """
    r""""temperature": false, "top_p": true, "top_k": false, "system_updates": false, """
    r""""effort_updates": false}, "limit": {"context": 4194304, "output": 4194304}, "cost": """
    r"""{"text": {"input": {"price": "0.1", "cache": {"read": "0.01"}}, "output": {"price": """
    r""""0.5"}}}, "api": {"responses": {"base_url": """
    r""""https://opencode.ai/inference/go/openai/v1", "sdk": {"aisdk": "@ai-sdk/openai", """
    r""""opencodeai": "@opencode/ai/providers/openai-compatible/responses"}, "capabilities": """
    r"""{"tools": {"choice": ["auto", "none"], "updates": [], "async": false}}}}, """
    r""""recommended_api": "responses", "go": {"monthly_usage": {"go": 30, "go-plus": 120, """
    r""""go-teams": 35}, "training": false, "zdr": false, "limited_regions": true, """
    r""""featured": true}}, {"id": "text-embedding-3-small", "object": "model", "created": """
    r"""1798146315, "owned_by": "opencode", "name": "text-embedding-3-small", "type": """
    r""""embedding", "canonical_id": "openai/text-embedding-3-small", "description": "Small, """
    r"""efficient OpenAI text embedding model", "family": "text-embedding", "open_weights": """
    r"""false, "release_date": "2024-01-25", "last_updated": "2024-01-25", "modalities": """
    r"""{"input": ["text"], "output": ["embedding"]}, "capabilities": {"tools": """
    r"""{"supported": false}, "reasoning": {"supported": false}, "temperature": false, """
    r""""top_p": false, "top_k": false, "system_updates": false, "effort_updates": false}, """
    r""""limit": {"context": 8192, "output": 0}, "cost": {"text": {"input": {"price": """
    r""""0.02"}, "output": {"price": 0}}}, "api": {"embeddings": {"base_url": """
    r""""https://opencode.ai/inference/go/openai/v1", "sdk": {"aisdk": "@ai-sdk/openai", """
    r""""opencodeai": "@opencode/ai/providers/openai/embeddings"}}}, "recommended_api": """
    r""""embeddings", "go": {"monthly_usage": {"go": 10, "go-plus": 40, "go-teams": 15}, """
    r""""training": false, "zdr": false, "limited_regions": true, "featured": false}}, """
    r"""{"id": "iceman-contributor-free", "object": "model", "created": 1798146315, """
    r""""owned_by": "opencode", "name": "Iceman Contributor Free", "type": "chat", """
    r""""description": "Stealth model, free for a limited time", "open_weights": false, """
    r""""release_date": "2026-10-24", "last_updated": "2026-10-24", "modalities": {"input": """
    r"""["text"], "output": ["text"]}, "capabilities": {"tools": {"supported": true}, """
    r""""reasoning": {"supported": true}, "system_updates": false, "effort_updates": false}, """
    r""""limit": {"context": 1048576, "input": 917504, "output": 131072}, "cost": {"text": """
    r"""{"input": {"price": 0, "cache": {"read": 0}}, "output": {"price": 0}}}, "api": """
    r"""{"chat-completions": {"base_url": "https://opencode.ai/inference/go/openai/v1", """
    r""""sdk": {"aisdk": "@ai-sdk/openai-compatible", "opencodeai": """
    r""""@opencode/ai/providers/openai-compatible"}, "compatibility": {"reasoning_field": """
    r""""reasoning_details"}, "capabilities": {"tools": {"updates": [], "async": false}}}}, """
    r""""recommended_api": "chat-completions", "go": {"monthly_usage": null, "training": """
    r"""true, "zdr": false, "limited_regions": false, "featured": false}}]}"""
)

OPENCODE_ZEN = load(
    r"""{"object": "list", "data": [{"id": "claude-haiku-5-5", "object": "model", "created": """
    r"""1798146945, "owned_by": "opencode", "name": "Claude Haiku 5.5", "canonical_id": """
    r""""anthropic/claude-haiku-5-5", "type": "chat", "description": "Fast Claude model for """
    r"""responsive assistance, classification, and lightweight agents", "family": """
    r""""claude-haiku", "open_weights": false, "knowledge": "2026-06", "release_date": """
    r""""2026-10-07", "last_updated": "2026-10-07", "modalities": {"input": ["text", """
    r""""image/jpeg", "image/png", "image/gif", "image/webp", "application/pdf"], "output": """
    r"""["text"]}, "capabilities": {"tools": {"supported": true}, "reasoning": {"supported": """
    r"""true, "default": {"type": "effort", "value": "medium"}, "toggle": true, "effort": """
    r"""["low", "medium", "high", "xhigh", "max"]}, "cache": {"explicit": {"ttl": ["5m", """
    r""""1h"], "max_breakpoints": 4, "targets": ["tools", "system", "messages"], """
    r""""min_tokens": 512}}, "structured_output": true, "temperature": false, "top_p": """
    r"""false, "top_k": false, "system_updates": true, "effort_updates": true, "batch": """
    r"""true}, "limit": {"context": 1000000, "output": 128000}, "cost": {"text": {"input": """
    r"""{"price": "0.1", "cache": {"read": "0.01", "write": "0.125"}, "overrides": [{"when": """
    r"""{"context": {"gt": 100000}}, "price": "0.5", "cache": {"read": "0.05", "write": """
    r""""0.625"}}]}, "output": {"price": "0.5", "overrides": [{"when": {"context": {"gt": """
    r"""100000}}, "price": "2.5"}]}}, "multipliers": [{"when": {"batch": {"equals": true}}, """
    r""""factor": {"text": "0.5"}}]}, "api": {"messages": {"base_url": """
    r""""https://opencode.ai/inference/anthropic/v1", "sdk": {"aisdk": "@ai-sdk/anthropic", """
    r""""opencodeai": "@opencode/ai/providers/anthropic"}, "capabilities": """
    r"""{"system_updates": true, "effort_updates": true, "tools": {"strict": true, "choice": """
    r"""["auto", "none", "required", "tool"], "search": true, "updates": ["add", "remove", """
    r""""replace"], "async": true}}}}, "recommended_api": "messages"}, {"id": """
    r""""gemini-3.6-flash", "object": "model", "created": 1798146945, "owned_by": """
    r""""opencode", "name": "Gemini 3.6 Flash", "canonical_id": "google/gemini-3.6-flash", """
    r""""type": "chat", "description": "Fast Gemini model balancing multimodal reasoning, """
    r"""tool use, and cost", "family": "gemini-flash", "open_weights": false, "knowledge": """
    r""""2026-03", "release_date": "2026-07-21", "last_updated": "2026-07-21", "modalities": """
    r"""{"input": ["text", "image/png", "image/jpeg", "image/webp", "image/heic", """
    r""""image/heif", "video/mp4", "video/mpeg", "video/mov", "video/avi", "video/x-flv", """
    r""""video/mpg", "video/webm", "video/wmv", "video/3gpp", "audio/wav", "audio/mp3", """
    r""""audio/aiff", "audio/aac", "audio/ogg", "audio/flac", "audio/mpeg", "audio/m4a", """
    r""""audio/l16", "audio/opus", "audio/alaw", "audio/mulaw", "audio/webm", """
    r""""application/pdf"], "output": ["text"]}, "capabilities": {"tools": {"supported": """
    r"""true}, "reasoning": {"supported": true, "effort": ["minimal", "low", "medium", """
    r""""high"]}, "structured_output": true, "temperature": true, "top_p": true, "top_k": """
    r"""true, "system_updates": false, "effort_updates": false, "batch": true}, "limit": """
    r"""{"context": 1048576, "output": 65536}, "cost": {"text": {"input": {"price": "0.75", """
    r""""cache": {"read": "0.075"}}, "output": {"price": "3.75"}}, "audio": {"input": """
    r"""{"price": "0.75"}}, "multipliers": [{"when": {"date": {"gte": "2027-01-01"}}, """
    r""""factor": 2}, {"when": {"batch": {"equals": true}}, "factor": {"text": {"input": """
    r"""{"price": "0.5", "cache": {"read": "0.5"}}, "output": "0.5"}, "audio": {"input": """
    r"""{"price": "0.5", "cache": {"read": "0.5"}}}}}]}, "api": {"generate-content": """
    r"""{"base_url": "https://opencode.ai/inference/google/v1beta", "sdk": {"aisdk": """
    r""""@ai-sdk/google", "opencodeai": "@opencode/ai/providers/google"}, "capabilities": """
    r"""{"tools": {"choice": ["auto", "none", "required", "tool"], "updates": [], "async": """
    r'''false}}}, "interactions": {"base_url": "https://opencode.ai/inference/google/v1beta"'''
    r""", "sdk": {"aisdk": "@ai-sdk/google", "opencodeai": """
    r""""@opencode/ai/providers/google/interactions"}, "capabilities": {"tools": {"choice": """
    r"""["auto", "none", "required", "tool"], "updates": [], "async": false}}}}, """
    r""""recommended_api": "interactions"}, {"id": "gpt-5.4", "object": "model", "created": """
    r"""1798146945, "owned_by": "opencode", "name": "GPT-5.4", "canonical_id": """
    r""""openai/gpt-5.4", "type": "chat", "description": "Agent-ready GPT for coding and """
    r"""computer-use workflows at a lower cost", "family": "gpt", "open_weights": false, """
    r""""knowledge": "2025-08-31", "release_date": "2026-03-05", "last_updated": """
    r""""2026-03-05", "modalities": {"input": ["text", "image/jpeg", "image/png", """
    r""""image/gif", "image/webp", "application/pdf"], "output": ["text"]}, "capabilities": """
    r"""{"tools": {"supported": true}, "reasoning": {"supported": true, "effort": ["none", """
    r""""low", "medium", "high", "xhigh"]}, "structured_output": true, "temperature": true, """
    r""""top_p": true, "top_k": false, "system_updates": true, "effort_updates": false, """
    r""""service_tier": ["priority", "flex"], "batch": true}, "limit": {"context": 1050000, """
    r""""input": 922000, "output": 128000}, "cost": {"text": {"input": {"price": "2.5", """
    r""""cache": {"read": "0.25"}, "overrides": [{"when": {"context": {"gt": 272000}}, """
    r""""price": 5, "cache": {"read": "0.5"}}]}, "output": {"price": 15, "overrides": """
    r"""[{"when": {"context": {"gt": 272000}}, "price": "22.5"}]}}, "multipliers": [{"when": """
    r"""{"service_tier": {"equals": "priority"}}, "factor": {"text": 2}}, {"when": """
    r"""{"service_tier": {"equals": "flex"}}, "factor": {"text": "0.5"}}, {"when": {"batch": """
    r"""{"equals": true}}, "factor": {"text": "0.5"}}]}, "api": {"responses": {"base_url": """
    r""""https://opencode.ai/inference/openai/v1", "sdk": {"aisdk": "@ai-sdk/openai", """
    r""""opencodeai": "@opencode/ai/providers/openai/responses"}, "capabilities": """
    r"""{"system_updates": true, "tools": {"strict": true, "choice": ["auto", "none", """
    r""""required", "tool"], "search": true, "freeform": ["text", "lark", "regex"], """
    r""""updates": [], "async": false}}}}, "recommended_api": "responses"}, {"id": """
    r""""grok-voice-tts-1.0", "object": "model", "created": 1798146945, "owned_by": """
    r""""opencode", "name": "Grok Voice TTS 1.0", "canonical_id": "xai/grok-tts", "type": """
    r""""speech", "description": "Convert text into spoken audio with a single API call. The """
    r"""API supports a rich set of expressive voices, inline speech tags for fine-grained """
    r"""delivery control, and output formats from high-fidelity MP3 to telephony-optimized """
    r"""μ-law.", "family": "grok-tts", "open_weights": false, "release_date": "2026-03-16", """
    r""""last_updated": "2026-03-16", "modalities": {"input": ["text"], "output": """
    r"""["audio/mpeg", "audio/wav", "audio/pcm"]}, "capabilities": {"tools": {"supported": """
    r"""false}, "reasoning": {"supported": false}, "temperature": false, "top_p": false, """
    r""""top_k": false, "system_updates": false, "effort_updates": false}, "limit": """
    r"""{"context": 60000, "output": 0}, "cost": {"text": {"input": {"unit": "character", """
    r""""price": 15}}}, "api": {"speech": {"base_url": """
    r""""https://opencode.ai/inference/openai/v1", "sdk": {"aisdk": "@ai-sdk/openai", """
    r""""opencodeai": "@opencode/ai/providers/opencode/speech"}}}, "recommended_api": """
    r""""speech"}, {"id": "gpt-image-2.5-sunburst", "object": "model", "created": """
    r"""1798146945, "owned_by": "opencode", "name": "GPT Image 2.5 Sunburst", """
    r""""canonical_id": "openai/gpt-image-2.5-sunburst", "type": "image", "description": """
    r""""Image model for prompt-driven generation, editing, and visual design workflows", """
    r""""family": "gpt-image", "open_weights": false, "release_date": "2026-09-08", """
    r""""last_updated": "2026-09-08", "modalities": {"input": ["text", "image/jpeg", """
    r""""image/png", "image/webp"], "output": ["image/png", "image/jpeg", "image/webp"]}, """
    r""""capabilities": {"tools": {"supported": false}, "reasoning": {"supported": false}, """
    r""""temperature": false, "top_p": false, "top_k": false, "system_updates": false, """
    r""""effort_updates": false, "batch": true}, "limit": {"context": 0, "output": 0}, """
    r""""cost": {"text": {"input": {"price": 8}, "output": {"price": 30}}, "image": """
    r"""{"input": {"price": 8}, "output": {"unit": "image", "price": 1}}, "multipliers": """
    r"""[{"when": {"batch": {"equals": true}}, "factor": {"text": "0.5", "image": "0.5"}}]}, """
    r""""api": {"images": {"base_url": "https://opencode.ai/inference/openai/v1", "sdk": """
    r"""{"aisdk": "@ai-sdk/openai", "opencodeai": "@opencode/ai/providers/openai/images"}}}, """
    r""""recommended_api": "images"}, {"id": "big-pickle", "object": "model", "created": """
    r"""1798146945, "owned_by": "opencode", "name": "Big Pickle", "type": "chat", """
    r""""description": "Reasoning model for deliberate analysis, multi-step problem solving, """
    r"""and tool use", "family": "big-pickle", "open_weights": false, "knowledge": """
    r""""2025-01", "release_date": "2025-10-17", "last_updated": "2025-10-17", "modalities": """
    r"""{"input": ["text"], "output": ["text"]}, "capabilities": {"tools": {"supported": """
    r"""true}, "reasoning": {"supported": true}, "structured_output": true, "temperature": """
    r"""true, "system_updates": false, "effort_updates": false}, "limit": {"context": """
    r"""200000, "input": 160000, "output": 32000}, "cost": {"text": {"input": {"price": 0, """
    r""""cache": {"read": 0, "write": 0}}, "output": {"price": 0}}}, "api": """
    r"""{"chat-completions": {"base_url": "https://opencode.ai/inference/openai/v1", "sdk": """
    r"""{"aisdk": "@ai-sdk/openai-compatible", "opencodeai": """
    r""""@opencode/ai/providers/openai-compatible"}, "compatibility": {"reasoning_field": """
    r""""reasoning_content"}, "capabilities": {"tools": {"updates": [], "async": false}}}}, """
    r""""recommended_api": "chat-completions"}]}"""
)

VERCEL = load(
    r"""{"object": "list", "data": [{"id": "anthropic/claude-fable-5.2", "object": "model", """
    r""""created": 1755815280, "released": 1794182400, "owned_by": "anthropic", "name": """
    r""""Claude Fable 5.2", "description": "Claude Fable 5.2 supports agentic coding, """
    r"""knowledge work, and research with always-on adaptive thinking and adjustable """
    r"""reasoning effort from low through max.", "context_window": 1000000, "max_tokens": """
    r"""128000, "type": "language", "zdr": "none", "audited_zdr": "none", """
    r""""strict_audited_zdr": "none", "no_training": "all", "tags": ["explicit-caching", """
    r""""fast", "file-input", "reasoning", "structured-output", "tool-use", "vision", """
    r""""web-search"], "regions": ["us"], "supported_specifications": ["v2", "v3", "v4"], """
    r""""modalities": {"input": ["text", "image", "pdf"], "output": ["text"]}, """
    r""""supported_parameters": ["max_tokens", "stop", "tools", "tool_choice", "reasoning", """
    r""""include_reasoning", "response_format", "structured_outputs"], "temperature": false, """
    r""""reasoning_options": [{"type": "effort", "values": ["low", "medium", "high", """
    r""""xhigh", "max"]}], "pricing": {"input": "0.000008", "output": "0.00004", """
    r""""input_cache_read": "0.0000002", "input_cache_write": "0.00001", "web_search": "10", """
    r""""fast": {"input": "0.000016", "output": "0.00008", "input_cache_read": "0.0000004", """
    r""""input_cache_write": "0.00002"}, "regional": {"us": {"input": "0.0000088", "output": """
    r""""0.000044", "input_cache_read": "0.00000022", "input_cache_write": "0.000011", """
    r""""fast": {"input": "0.0000176", "output": "0.000088", "input_cache_read": """
    r""""0.00000044", "input_cache_write": "0.000022"}}}}}, {"id": """
    r""""google/gemini-2.5-flash", "object": "model", "created": 1755815280, "released": """
    r"""1742428800, "owned_by": "google", "name": "Gemini 2.5 Flash", "description": "Gemini """
    r"""2.5 Flash is a thinking model that offers great, well-rounded capabilities. It is """
    r"""designed to offer a balance between price and performance with multimodal support """
    r"""and a 1M token context window.", "context_window": 1000000, "max_tokens": 65535, """
    r""""type": "language", "zdr": "all", "audited_zdr": "all", "strict_audited_zdr": """
    r""""none", "no_training": "all", "tags": ["file-input", "reasoning", "tool-use", """
    r""""vision", "web-search", "implicit-caching", "structured-output"], "regions": ["eu", """
    r""""us"], "supported_specifications": ["v2", "v3", "v4"], "modalities": {"input": """
    r"""["text", "image", "pdf"], "output": ["text"]}, "supported_parameters": """
    r"""["max_tokens", "temperature", "stop", "tools", "tool_choice", "reasoning", """
    r""""include_reasoning", "response_format", "structured_outputs"], "temperature": true, """
    r""""reasoning_options": [{"type": "toggle"}, {"type": "effort", "values": ["none", """
    r""""low", "medium", "high"]}, {"type": "budget_tokens"}], "knowledge": "2025-01", """
    r""""pricing": {"input": "0.0000003", "output": "0.0000025", "input_cache_read": """
    r""""0.00000003", "web_search": "35", "maps_search": "25", "audio_input_token_cost": """
    r""""0.000001", "service_tiers": {"priority": {"input": "0.00000054", "output": """
    r""""0.0000045", "input_cache_read": "0.000000054"}, "flex": {"input": "0.00000015", """
    r""""output": "0.00000125"}}, "regional": {"eu": {"input": "0.0000003", "output": """
    r""""0.0000025", "input_cache_read": "0.00000003"}, "us": {"input": "0.0000003", """
    r""""output": "0.0000025", "input_cache_read": "0.00000003"}}}}, {"id": """
    r""""alibaba/qwen3.5-plus", "object": "model", "created": 1755815280, "released": """
    r"""1771200000, "owned_by": "alibaba", "name": "Qwen 3.5 Plus", "description": "The """
    r"""Qwen3.5 native vision-language series Plus models are built on a hybrid architecture """
    r"""that integrates linear attention mechanisms with sparse mixture-of-experts models, """
    r"""achieving higher inference efficiency. In a variety of task evaluations, the 3.5 """
    r"""series consistently demonstrates performance on par with state-of-the-art leading """
    r"""models. Compared to the 3 series, these models show a leap forward in both pure-text """
    r"""and multimodal capabilities.", "context_window": 1000000, "max_tokens": 64000, """
    r""""type": "language", "zdr": "all", "audited_zdr": "none", "strict_audited_zdr": """
    r""""none", "no_training": "all", "tags": ["vision", "file-input", "reasoning", """
    r""""tool-use", "explicit-caching"], "supported_specifications": ["v2", "v3", "v4"], """
    r""""modalities": {"input": ["text", "image", "pdf"], "output": ["text"]}, """
    r""""supported_parameters": ["max_tokens", "temperature", "stop", "tools", """
    r""""tool_choice", "reasoning", "include_reasoning"], "temperature": true, """
    r""""reasoning_options": [{"type": "toggle"}, {"type": "effort", "values": ["none", """
    r""""minimal", "low", "medium", "high", "xhigh", "max"]}, {"type": "budget_tokens", """
    r""""min": 1, "max": 81920}], "knowledge": "2025-04", "pricing": {"input": "0.0000004", """
    r""""input_tiers": [{"cost": "0.0000004", "min": 0, "max": 256001}, {"cost": """
    r""""0.0000005", "min": 256001}], "output": "0.0000024", "output_tiers": [{"cost": """
    r""""0.0000024", "min": 0, "max": 256001}, {"cost": "0.000003", "min": 256001}], """
    r""""input_cache_read": "0.00000004", "input_cache_read_tiers": [{"cost": "0.00000004", """
    r""""min": 0, "max": 256001}, {"cost": "0.00000005", "min": 256001}], """
    r""""input_cache_write": "0.0000005", "input_cache_write_tiers": [{"cost": "0.0000005", """
    r""""min": 0, "max": 256001}, {"cost": "0.000000625", "min": 256001}]}}, {"id": """
    r""""bfl/flux-3-image", "object": "model", "created": 1755815280, "released": """
    r"""1791158400, "owned_by": "bfl", "name": "FLUX 3 Image", "description": "FLUX 3 Image """
    r"""is Black Forest Labs’ image generation and editing model. It supports text-to-image """
    r"""generation, editing with up to 10 reference images, and layouts specified with """
    r"""bounding boxes, across five resolution classes from 768 × 768 to 4K.", """
    r""""context_window": 0, "max_tokens": 0, "type": "image", "zdr": "none", "audited_zdr": """
    r""""none", "strict_audited_zdr": "none", "no_training": "none", "tags": """
    r"""["image-generation"], "supported_specifications": ["v3", "v4"], "modalities": """
    r"""{"input": ["text"], "output": ["image"]}, "pricing": {"image": "0.048", """
    r""""image_dimension_quality_pricing": [{"size": "768x768", "cost": "0.041"}, {"size": """
    r""""1024x1024", "cost": "0.048"}, {"size": "1536x1536", "cost": "0.07"}, {"size": """
    r""""2048x2048", "cost": "0.1"}, {"size": "4096x4096", "cost": "0.607"}]}}, {"id": """
    r""""deepgram/flux-general-en", "object": "model", "created": 1755815280, "released": """
    r"""1797811200, "owned_by": "deepgram", "name": "Flux General (English)", "description": """
    r""""Deepgram's conversational speech-to-text model for voice agents. Transcribes live """
    r"""English audio over a streaming connection and detects when the speaker has finished """
    r"""a turn. Streaming only.", "type": "transcription", "zdr": "none", "audited_zdr": """
    r""""none", "strict_audited_zdr": "none", "no_training": "none", "tags": """
    r"""["websocket-transcription"], "supported_specifications": ["v4"], "modalities": """
    r"""{"input": ["audio"], "output": ["text"]}, "pricing": """
    r"""{"transcription_option_pricing": [{"cost_per_second": "0.00002167", "option": """
    r""""keyterm", "rate_kind": "add_on", "streaming": true}]}}, {"id": """
    r""""bytedance/seedance-2.0", "object": "model", "created": 1755815280, "released": """
    r"""1776124800, "owned_by": "bytedance", "name": "Seedance 2.0", "description": "Built """
    r"""with a unified multimodal audio-video joint generation architecture, Seedance 2.0 """
    r"""supports four input modalities: text, image, audio, and video. Compared with Version """
    r"""1.5, Seedance 2.0 delivers a substantial leap in generation quality. It achieves a """
    r"""higher usability rate for complex interaction and motion scenes, with significant """
    r"""improvements in physical accuracy, visual realism, and controllability, making it """
    r"""well-suited for high-quality creation scenarios.", "context_window": 0, """
    r""""max_tokens": 0, "type": "video", "zdr": "none", "audited_zdr": "none", """
    r""""strict_audited_zdr": "none", "no_training": "some", "tags": ["video-generation", """
    r""""vision"], "supported_specifications": ["v3", "v4"], "modalities": {"input": """
    r"""["text", "image"], "output": ["video"]}, "video_capabilities": """
    r"""{"supported_operations": ["text-to-video", "image-to-video", "first-last-frame", """
    r""""reference-to-video"], "supported_resolutions": ["480p", "720p", "1080p", "4k"], """
    r""""supported_aspect_ratios": ["16:9", "4:3", "1:1", "3:4", "9:16", "21:9"], """
    r""""supported_durations_seconds": [4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15], """
    r""""generate_audio": true, "supported_fps": [24], "input_limits": {"image": """
    r"""{"max_count": 9, "max_file_size_mb": 30, "supported_formats": ["jpeg", "png", """
    r""""webp", "bmp", "tiff", "gif"], "supported_sources": ["url"], "min_dimension_pixels": """
    r"""300, "max_dimension_pixels": 6000, "min_aspect_ratio": "2:5", "max_aspect_ratio": """
    r""""5:2"}, "video": {"max_count": 3, "max_file_size_mb": 50, "supported_formats": """
    r"""["mp4", "mov"], "supported_sources": ["url"], "min_duration_seconds": 2, """
    r""""max_duration_seconds": 15, "min_dimension_pixels": 300, "max_dimension_pixels": """
    r"""6000}, "audio": {"max_file_size_mb": 15, "supported_formats": ["wav", "mp3"], """
    r""""supported_sources": ["url"], "min_duration_seconds": 2, "max_duration_seconds": """
    r"""15}}}, "pricing": {"video_token_pricing": {"tiers": [{"resolution": "480p", """
    r""""no_video_input": {"cost_per_million_tokens": "7"}, "with_video_input": """
    r"""{"cost_per_million_tokens": "4.3"}}, {"resolution": "720p", "no_video_input": """
    r"""{"cost_per_million_tokens": "7"}, "with_video_input": {"cost_per_million_tokens": """
    r""""4.3"}}, {"resolution": "1080p", "no_video_input": {"cost_per_million_tokens": """
    r""""7.7"}, "with_video_input": {"cost_per_million_tokens": "4.7"}}, {"resolution": """
    r""""4k", "no_video_input": {"cost_per_million_tokens": "4"}, "with_video_input": """
    r"""{"cost_per_million_tokens": "2.4"}}], "notes": "Pricing varies based on whether the """
    r"""input contains video. When video is included in the input, all tokens are billed at """
    r"""the reduced rate. Token count includes both input and output video and is subject to """
    r"""minimum token floors based on output duration."}}}]}"""
)

ANTHROPIC = load(
    r"""{"data": [{"id": "claude-opus-5-5", "capabilities": {"async_tools": {"supported": """
    r"""true}, "batch": {"supported": true}, "citations": {"supported": true}, """
    r""""code_execution": {"supported": true}, "context_management": """
    r"""{"clear_thinking_20251015": {"supported": true}, "clear_tool_uses_20250919": """
    r"""{"supported": true}, "compact_20260112": {"supported": true}, "supported": true}, """
    r""""effort": {"high": {"supported": true}, "low": {"supported": true}, "max": """
    r"""{"supported": true}, "medium": {"supported": true}, "supported": true, "xhigh": """
    r"""{"supported": true}}, "image_input": {"supported": true}, "pdf_input": {"supported": """
    r"""true}, "server_tools": {"code_execution": {"supported": true}, "supported": true, """
    r""""web_search": {"supported": true}}, "structured_outputs": {"supported": true}, """
    r""""thinking": {"supported": true, "types": {"adaptive": {"supported": true}, """
    r""""between_tools": {"supported": true}, "disabled": {"supported": true}, "enabled": """
    r"""{"supported": true}}}}, "created_at": "2026-09-21T00:00:00Z", "deprecated_at": """
    r""""2019-12-27T18:11:19.117Z", "display_name": "Claude Opus 5.5", "lifecycle": """
    r""""active", "line": "opus", "max_input_tokens": 0, "max_tokens": 0, "retires_at": """
    r""""2019-12-27T18:11:19.117Z", "type": "model"}], "first_id": "first_id", "has_more": """
    r"""true, "last_id": "last_id"}"""
)

OPENAI = load(
    r"""{"object": "list", "first_id": "gpt-6.3-astra", "last_id": "text-embedding-3-large", """
    r""""has_more": false, "data": ["""
    r"""{"id": "gpt-6.3-astra", "object": "model", "created": 1686935002, "owned_by": """
    r""""openai", "shutdown_date": null}, """
    r"""{"id": "gpt-6.2-sol", "object": "model", "created": 1686935002, "owned_by": """
    r""""openai", "shutdown_date": "2026-10-23"}, """
    r"""{"id": "gpt-6-luna", "object": "model", "created": 1686935002, "owned_by": """
    r""""openai", "shutdown_date": null}, """
    r"""{"id": "text-embedding-3-large", "object": "model", "created": 1690000000, """
    r""""owned_by": "openai", "shutdown_date": null}, """
    r"""{"id": "custom-fine-tune", "object": "model", "created": 1690000000, "owned_by": """
    r""""organization-owner", "shutdown_date": null}]}"""
)

MODELS_DEV = load(
    r"""{"anthropic": {"id": "anthropic", "env": ["ANTHROPIC_API_KEY"], "npm": """
    r""""@ai-sdk/anthropic", "name": "Anthropic", "doc": """
    r""""https://docs.anthropic.com/en/docs/about-claude/models", "models": """
    r"""{"claude-haiku-5-5": {"id": "claude-haiku-5-5", "name": "Claude Haiku 5.5", """
    r""""description": "Fast Claude model for responsive assistance, classification, and """
    r"""lightweight agents", "family": "claude-haiku", "attachment": true, "reasoning": """
    r"""true, "reasoning_options": [{"type": "toggle"}, {"type": "effort", "values": ["low", """
    r""""medium", "high", "xhigh", "max"]}], "tool_call": true, "structured_output": true, """
    r""""temperature": false, "knowledge": "2026-06", "release_date": "2026-10-07", """
    r""""last_updated": "2026-10-07", "modalities": {"input": ["text", "image", "pdf"], """
    r""""output": ["text"]}, "open_weights": false, "limit": {"context": 1000000, "output": """
    r"""128000}, "cost": {"input": "0.1", "output": "0.5", "cache_read": "0.01", """
    r""""cache_write": "0.125", "tiers": [{"input": "0.5", "output": "2.5", "cache_read": """
    r""""0.05", "cache_write": "0.625", "tier": {"type": "context", "size": 100000}}]}, """
    r""""canonical_model_id": "anthropic/claude-haiku-5-5"}, "claude-opus-4-5": {"id": """
    r""""claude-opus-4-5", "name": "Claude Opus 4.5 (latest)", "description": "Flagship """
    r"""Claude model for deep reasoning, coding, and long-horizon agents", "family": """
    r""""claude-opus", "attachment": true, "reasoning": true, "reasoning_options": [{"type": """
    r""""toggle"}, {"type": "effort", "values": ["low", "medium", "high"]}, {"type": """
    r""""budget_tokens", "min": 1024}], "tool_call": true, "structured_output": true, """
    r""""temperature": true, "knowledge": "2025-05", "release_date": "2025-11-24", """
    r""""last_updated": "2025-11-24", "modalities": {"input": ["text", "image", "pdf"], """
    r""""output": ["text"]}, "open_weights": false, "limit": {"context": 200000, "output": """
    r"""64000}, "status": "deprecated", "cost": {"input": 5, "output": 25, "cache_read": """
    r""""0.5", "cache_write": "6.25"}, "canonical_model_id": "anthropic/claude-opus-4-5"}}}, """
    r""""openai": {"id": "openai", "env": ["OPENAI_API_KEY"], "npm": "@ai-sdk/openai", """
    r""""name": "OpenAI", "doc": "https://platform.openai.com/docs/models", "models": """
    r"""{"gpt-5.4-pro": {"id": "gpt-5.4-pro", "name": "GPT-5.4 Pro", "description": "More """
    r"""exact GPT-5.4 tier for demanding professional reasoning and agent tasks", "family": """
    r""""gpt-pro", "attachment": true, "reasoning": true, "reasoning_options": [{"type": """
    r""""effort", "values": ["medium", "high", "xhigh"]}], "tool_call": true, """
    r""""structured_output": false, "temperature": false, "knowledge": "2025-08-31", """
    r""""release_date": "2026-03-05", "last_updated": "2026-03-05", "modalities": {"input": """
    r"""["text", "image"], "output": ["text"]}, "open_weights": false, "limit": {"context": """
    r"""1050000, "input": 922000, "output": 128000}, "cost": {"input": 30, "output": 180, """
    r""""tiers": [{"input": 60, "output": 270, "tier": {"type": "context", "size": """
    r"""272000}}], "context_over_200k": {"input": 60, "output": 270}}}, "gpt-6-sol": {"id": """
    r""""gpt-6-sol", "name": "GPT-6 Sol", "description": "OpenAI model for complex coding """
    r"""and agentic workflows", "family": "gpt-sol", "attachment": true, "reasoning": true, """
    r""""reasoning_options": [{"type": "effort", "values": ["none", "low", "medium", "high", """
    r""""xhigh", "max"]}], "tool_call": true, "structured_output": true, "temperature": """
    r"""true, "knowledge": "2026-04-20", "release_date": "2026-09-22", "last_updated": """
    r""""2026-09-22", "modalities": {"input": ["text", "image", "pdf"], "output": ["text"]}, """
    r""""open_weights": false, "limit": {"context": 1050000, "input": 922000, "output": """
    r"""128000}, "experimental": {"modes": {"fast": {"cost": {"input": 4, "output": 20, """
    r""""cache_read": "0.4", "cache_write": 5}, "provider": {"body": {"service_tier": """
    r""""priority"}}}, "flex": {"cost": {"input": 1, "output": 5, "cache_read": "0.1", """
    r""""cache_write": "1.25"}, "provider": {"body": {"service_tier": "flex"}}}, "pro": """
    r"""{"provider": {"body": {"reasoning": {"mode": "pro"}}}}}}, "cost": {"input": 2, """
    r""""output": 10, "cache_read": "0.2", "cache_write": "2.5", "tiers": [{"input": 4, """
    r""""output": 15, "cache_read": "0.4", "cache_write": 5, "tier": {"type": "context", """
    r""""size": 272000}}], "context_over_200k": {"input": 4, "output": 15, "cache_read": """
    r""""0.4", "cache_write": 5}}, "canonical_model_id": "openai/gpt-6-sol"}}}, """
    r""""opencode-go": {"id": "opencode-go", "env": ["OPENCODE_API_KEY"], "npm": """
    r""""@ai-sdk/openai-compatible", "api": "https://opencode.ai/inference/go/openai/v1", """
    r""""name": "OpenCode Go", "doc": "https://opencode.ai/v2/docs/console/go/", "models": """
    r"""{"minimax-m3.1-flash": {"id": "minimax-m3.1-flash", "name": "MiniMax M3.1 Flash", """
    r""""description": "Frontier multimodal coding model with 1M context window and tunable """
    r"""thinking depth", "family": "minimax-m-flash", "attachment": true, "reasoning": true, """
    r""""reasoning_options": [{"type": "effort", "values": ["low", "medium", "high", """
    r""""xhigh", "max"]}], "tool_call": true, "interleaved": {"field": "reasoning_content"}, """
    r""""temperature": true, "release_date": "2026-10-19", "last_updated": "2026-10-19", """
    r""""modalities": {"input": ["text", "image", "video"], "output": ["text"]}, """
    r""""open_weights": true, "limit": {"context": 1000000, "output": 524288}, "provider": """
    r"""{"api": "https://opencode.ai/inference/go/openai/v1"}, "cost": {"input": "0.15", """
    r""""output": "0.6", "cache_read": "0.015"}, "canonical_model_id": """
    r""""minimax/MiniMax-M3.1-Flash"}}}}"""
)


def by_id(reading: Reading, name: str) -> Offer:
    return next(offer for offer in reading.offers if offer.id == name)


def price_at(offer: Offer, what: str, when: When | None = None) -> Price:
    wanted = when or When()
    for found in offer.prices:
        if found.what == what and found.when == wanted:
            return found
    raise AssertionError(f"{offer.id}: no {what} price at {wanted}")


def test_the_source_table_has_one_entry_per_connection_and_keyed_sources_need_a_key() -> None:
    assert [source.connection for source in SOURCES] == [
        "openrouter",
        "opencode-go",
        "opencode-zen",
        "anthropic",
        "openai",
        "google-ai-studio",
        "vercel",
    ]
    assert "models-dev" not in BY_CONNECTION
    assert [source.connection for source in SOURCES if source.needs_key] == [
        "anthropic",
        "openai",
        "google-ai-studio",
    ]
    assert BY_CONNECTION["anthropic"].url == "https://api.anthropic.com/v1/models"
    assert BY_CONNECTION["openai"].url == "https://api.openai.com/v1/models"
    assert (
        BY_CONNECTION["google-ai-studio"].url
        == "https://generativelanguage.googleapis.com/v1beta/models"
    )
    assert BY_CONNECTION["openrouter"].url == "https://openrouter.ai/api/v1/models"
    assert all(source.reader is not None for source in SOURCES)


def test_a_reading_is_frozen_and_holds_tuples() -> None:
    reading = openrouter.read_models(OPENROUTER, READ_AT)
    assert isinstance(reading, Reading)
    assert isinstance(reading.offers, tuple)
    assert isinstance(reading.skipped, tuple)
    with pytest.raises(FrozenInstanceError):
        reading.__setattr__("offers", ())


def test_money_is_decimal_from_text_and_never_from_a_float() -> None:
    assert number("0.0000001") == Decimal("0.0000001")
    assert number(0.1) is None
    assert money(0.1) is None
    assert money("0.0000001", per_token=True) == Decimal("0.1")
    assert money("-1", per_token=True) is None
    assert money("0") == Decimal(0)


def test_openrouter_reads_per_token_dollars_time_and_long_prompt_overrides() -> None:
    reading = openrouter.read_models(OPENROUTER, READ_AT)
    assert len(reading.offers) == 6
    assert reading.skipped == ()
    assert all(offer.not_understood == () for offer in reading.offers)

    haiku = by_id(reading, "anthropic/claude-haiku-5.5")
    assert haiku.maker == "anthropic"
    assert haiku.released == "2026-10-07"
    assert haiku.limits.context == 1_000_000
    assert haiku.limits.output == 128_000
    assert haiku.reads == frozenset({"text", "image", "file"})
    assert haiku.writes == frozenset({"text"})
    assert haiku.can.effort is not None
    assert haiku.can.effort.default == "medium"
    assert "none" in haiku.can.effort.levels
    assert price_at(haiku, "input").usd == Decimal("0.1")
    assert price_at(haiku, "output").usd == Decimal("0.5")
    assert price_at(haiku, "cache_read").usd == Decimal("0.01")
    assert price_at(haiku, "cache_write").usd == Decimal("0.125")
    assert price_at(haiku, "cache_write", When(kept_minutes=60)).usd == Decimal("0.2")
    assert price_at(haiku, "web_search").usd == Decimal("0.01")
    assert price_at(haiku, "web_search").per == "request"
    assert price_at(haiku, "input", When(above_tokens=100_000)).usd == Decimal("0.5")
    assert price_at(haiku, "output", When(above_tokens=100_000)).usd == Decimal("2.5")

    minimax = by_id(reading, "minimax/minimax-m3.1-flash")
    assert price_at(minimax, "input").usd == Decimal("0.075")
    # utc_start 1500 means 15:00, or 900 minutes; utc_end 100 means 01:00.
    assert price_at(minimax, "input", When(hours=(Hours(start=900, end=60),))).usd == Decimal(
        "0.075"
    )
    assert price_at(minimax, "input", When(hours=(Hours(start=60, end=900),))).usd == Decimal(
        "0.15"
    )

    auto = by_id(reading, "openrouter/auto")
    assert auto.kind == "image"
    assert auto.prices == ()
    assert auto.maker == "openrouter"

    latest = by_id(reading, "~google/gemini-helium-latest")
    assert latest.maker == "google"
    assert latest.alias_of == "google/gemini-helium"
    assert price_at(latest, "input").usd == Decimal("1.5")

    sol = by_id(reading, "openai/gpt-5.6-sol")
    assert price_at(sol, "input").usd == Decimal("5.5")
    assert price_at(sol, "input", When(above_tokens=272_000)).usd == Decimal("11")


def test_opencode_go_is_a_monthly_plan_and_multipliers_make_full_price_lines() -> None:
    reading = opencode.read_go(OPENCODE_GO, READ_AT)
    assert len(reading.offers) == 4
    assert reading.skipped == (
        ("text-embedding-3-small", "embedding and reranking models are not supported"),
    )
    assert all(offer.not_understood == () for offer in reading.offers)

    deepseek = by_id(reading, "deepseek-v4.1-flash")
    assert deepseek.paid_by == "plan"
    assert deepseek.allowances == (
        Allowance(plan="go", amount=Decimal("100"), unit="usd", every="month"),
        Allowance(plan="go-plus", amount=Decimal("200"), unit="usd", every="month"),
        Allowance(plan="go-teams", amount=Decimal("105"), unit="usd", every="month"),
    )
    assert deepseek.privacy.trains_on_data == "none"
    assert deepseek.privacy.keeps_data == "none"
    assert deepseek.privacy.regions is None
    assert len(deepseek.prices) == 6
    peak = When(
        hours=(
            Hours(
                days=("mon", "tue", "wed", "thu", "fri"),
                start=60,
                end=240,
            ),
            Hours(
                days=("mon", "tue", "wed", "thu", "fri"),
                start=360,
                end=600,
            ),
        )
    )
    assert price_at(deepseek, "input").usd == Decimal("0.15")
    assert price_at(deepseek, "cache_read").usd == Decimal("0.003")
    assert price_at(deepseek, "output").usd == Decimal("0.6")
    assert price_at(deepseek, "input", peak).usd == Decimal("0.3")
    assert price_at(deepseek, "cache_read", peak).usd == Decimal("0.006")
    assert price_at(deepseek, "output", peak).usd == Decimal("1.2")

    haiku = by_id(reading, "claude-haiku-5-5")
    assert haiku.privacy.trains_on_data == "none"
    assert haiku.privacy.keeps_data == "all"
    assert price_at(haiku, "input", When(above_tokens=100_000)).usd == Decimal("0.5")
    assert price_at(haiku, "cache_write", When(above_tokens=100_000)).usd == Decimal("0.625")
    assert haiku.allowances[0].amount == Decimal("15")

    subq = by_id(reading, "subq-savant-1.5")
    assert subq.stage == "preview"
    assert subq.privacy.regions == ("limited",)
    assert subq.can.caching == "automatic"
    assert subq.can.settings == ("top_p",)

    assert all(offer.id != "text-embedding-3-small" for offer in reading.offers)

    free = by_id(reading, "iceman-contributor-free")
    assert free.maker == "opencode"
    assert free.allowances == ()
    assert free.privacy.trains_on_data == "all"
    assert free.privacy.keeps_data == "all"
    assert all(price.usd == Decimal(0) for price in free.prices)


def test_opencode_zen_multipliers_overrides_unknown_when_and_unknown_unit() -> None:
    reading = opencode.read_zen(OPENCODE_ZEN, READ_AT)
    assert len(reading.offers) == 6
    assert reading.skipped == ()

    haiku = by_id(reading, "claude-haiku-5-5")
    assert haiku.paid_by == "use"
    assert haiku.allowances == ()
    assert haiku.not_understood == ()
    assert haiku.can.caching == "asked_for"
    assert haiku.can.batch is True
    assert price_at(haiku, "input").usd == Decimal("0.1")
    assert price_at(haiku, "input", When(above_tokens=100_000)).usd == Decimal("0.5")
    assert price_at(haiku, "input", When(batch=True)).usd == Decimal("0.05")
    assert price_at(haiku, "input", When(above_tokens=100_000, batch=True)).usd == Decimal("0.25")

    gemini = by_id(reading, "gemini-3.6-flash")
    assert gemini.not_understood == ("cost.multipliers[].when.date",)
    assert price_at(gemini, "input").usd == Decimal("0.75")
    assert price_at(gemini, "input", When(batch=True)).usd == Decimal("0.375")
    assert price_at(gemini, "audio_input", When(batch=True)).usd == Decimal("0.375")
    assert not any(
        price.what == "input" and price.when.batch is None and price.usd == Decimal("1.5")
        for price in gemini.prices
    )

    gpt = by_id(reading, "gpt-5.4")
    assert gpt.not_understood == ()
    assert price_at(gpt, "input", When(tier="priority")).usd == Decimal("5")
    assert price_at(gpt, "input", When(tier="flex")).usd == Decimal("1.25")
    assert price_at(gpt, "input", When(above_tokens=272_000, tier="priority")).usd == Decimal("10")
    assert price_at(gpt, "input", When(above_tokens=272_000, batch=True)).usd == Decimal("2.5")

    voice = by_id(reading, "grok-voice-tts-1.0")
    assert voice.kind == "speech"
    assert voice.not_understood == ("cost.text.input.unit",)
    assert voice.prices == ()

    image = by_id(reading, "gpt-image-2.5-sunburst")
    assert price_at(image, "image_output").usd == Decimal("1")
    assert price_at(image, "image_output").per == "image"
    assert price_at(image, "image_output", When(batch=True)).usd == Decimal("0.5")
    assert price_at(image, "input", When(batch=True)).usd == Decimal("4")

    free = by_id(reading, "big-pickle")
    assert len(free.prices) == 4
    assert all(price.usd == Decimal(0) for price in free.prices)


def test_vercel_reads_per_token_prices_and_conditions() -> None:
    reading = vercel.read_models(VERCEL, READ_AT)
    assert len(reading.offers) == 6
    assert reading.skipped == ()
    assert all(offer.not_understood == () for offer in reading.offers)

    fable = by_id(reading, "anthropic/claude-fable-5.2")
    assert fable.maker == "anthropic"
    assert fable.doors == (
        Door(format="chat_completions", base_url=vercel.BASE_URL),
        Door(format="responses", base_url=vercel.BASE_URL),
    )
    assert all(offer.doors == vercel.DOORS for offer in reading.offers)
    assert fable.privacy.trains_on_data == "none"
    assert fable.privacy.keeps_data == "all"
    assert fable.privacy.regions == ("us",)
    assert price_at(fable, "input").usd == Decimal("8")
    assert price_at(fable, "input", When(tier="fast")).usd == Decimal("16")
    assert price_at(fable, "input", When(region="us")).usd == Decimal("8.8")
    assert price_at(fable, "web_search").usd == Decimal("10")
    assert price_at(fable, "web_search").per == "thousand_searches"

    gemini = by_id(reading, "google/gemini-2.5-flash")
    assert price_at(gemini, "input", When(tier="priority")).usd == Decimal("0.54")
    assert price_at(gemini, "input", When(tier="flex")).usd == Decimal("0.15")
    assert price_at(gemini, "maps_search").per == "thousand_searches"
    assert price_at(gemini, "audio_input").usd == Decimal("1")

    qwen = by_id(reading, "alibaba/qwen3.5-plus")
    assert price_at(qwen, "input").usd == Decimal("0.4")
    assert price_at(qwen, "input", When(above_tokens=256_001)).usd == Decimal("0.5")
    assert qwen.can.effort is not None
    assert (qwen.can.effort.least_tokens, qwen.can.effort.most_tokens) == (1, 81920)

    image = by_id(reading, "bfl/flux-3-image")
    assert price_at(image, "image_output").usd == Decimal("0.048")
    assert price_at(image, "image_output", When(detail="size_768x768")).usd == Decimal("0.041")
    assert price_at(image, "image_output", When(detail="size_768x768")).per == "image"

    transcription = by_id(reading, "deepgram/flux-general-en")
    assert transcription.kind == "transcription"
    keyterm = price_at(
        transcription,
        "transcription_keyterm",
        When(detail="rate_kind_add_on_streaming_true"),
    )
    assert keyterm.usd == Decimal("0.00002167")
    assert keyterm.per == "second"

    video = by_id(reading, "bytedance/seedance-2.0")
    assert video.kind == "video"
    assert price_at(video, "input", When(detail="480p_no_video")).usd == Decimal("7")
    assert price_at(video, "input", When(detail="480p_with_video")).usd == Decimal("4.3")
    assert price_at(video, "input", When(detail="480p_no_video")).per == "million_tokens"


def test_vercel_reads_video_duration_prices() -> None:
    entry = {
        "id": "video/one",
        "name": "Video One",
        "type": "video",
        "pricing": {"video_duration_pricing": [{"resolution": "720p", "cost_per_second": "0.1"}]},
    }
    reading = vercel.read_models({"data": [entry]}, READ_AT)
    (offer,) = reading.offers
    assert price_at(offer, "video_output", When(detail="resolution_720p")).per == "second"
    assert price_at(offer, "video_output", When(detail="resolution_720p")).usd == Decimal("0.1")


def test_models_dev_reads_tiers_context_modes_and_provider_metadata() -> None:
    reading = models_dev.read_models(MODELS_DEV, READ_AT)
    assert len(reading.offers) == 5
    assert reading.skipped == ()
    assert all(offer.not_understood == () for offer in reading.offers)

    haiku = by_id(reading, "anthropic/claude-haiku-5-5")
    assert haiku.maker == "anthropic"
    assert haiku.family == "claude-haiku"
    assert haiku.canonical_id == "anthropic/claude-haiku-5-5"
    assert haiku.released == "2026-10-07"
    assert haiku.knowledge_until == "2026-06"
    assert haiku.reads == frozenset({"text", "image", "file"})
    assert haiku.writes == frozenset({"text"})
    assert (haiku.limits.context, haiku.limits.input, haiku.limits.output) == (
        1_000_000,
        None,
        128_000,
    )
    assert haiku.can.tools is True
    assert haiku.can.structured_output is True
    assert haiku.can.reasoning is True
    assert haiku.can.effort is not None
    assert haiku.can.effort.levels == ("low", "medium", "high", "xhigh", "max")
    assert haiku.can.effort.can_turn_off is True
    assert price_at(haiku, "input").usd == Decimal("0.1")
    assert price_at(haiku, "input", When(above_tokens=100_000)).usd == Decimal("0.5")

    opus = by_id(reading, "anthropic/claude-opus-4-5")
    assert opus.stage == "deprecated"
    assert opus.can.effort is not None
    assert opus.can.effort.least_tokens == 1024
    assert opus.can.settings == ("temperature",)

    gpt54 = by_id(reading, "openai/gpt-5.4-pro")
    assert gpt54.maker == "openai"
    assert (gpt54.limits.context, gpt54.limits.input, gpt54.limits.output) == (
        1_050_000,
        922_000,
        128_000,
    )
    assert price_at(gpt54, "input").usd == Decimal("30")
    assert price_at(gpt54, "input", When(above_tokens=200_000)).usd == Decimal("60")
    assert price_at(gpt54, "input", When(above_tokens=272_000)).usd == Decimal("60")

    gpt6 = by_id(reading, "openai/gpt-6-sol")
    assert price_at(gpt6, "input").usd == Decimal("2")
    assert price_at(gpt6, "input", When(tier="fast")).usd == Decimal("4")
    assert price_at(gpt6, "input", When(tier="flex")).usd == Decimal("1")
    assert price_at(gpt6, "input", When(above_tokens=200_000)).usd == Decimal("4")

    minimax = by_id(reading, "opencode-go/minimax-m3.1-flash")
    assert minimax.maker == "minimax"
    assert minimax.family == "minimax-m-flash"
    assert minimax.can.effort is not None
    assert minimax.can.effort.levels == ("low", "medium", "high", "xhigh", "max")


def test_models_dev_keeps_one_model_id_from_two_providers_apart() -> None:
    one = copy.deepcopy(MODELS_DEV["anthropic"]["models"]["claude-haiku-5-5"])
    two = copy.deepcopy(one)
    data = {
        "anthropic": {"models": {"claude-haiku-5-5": one}},
        "opencode-go": {"models": {"claude-haiku-5-5": two}},
    }
    reading = models_dev.read_models(data, READ_AT)
    assert [(offer.id, offer.name) for offer in reading.offers] == [
        ("anthropic/claude-haiku-5-5", "Claude Haiku 5.5"),
        ("opencode-go/claude-haiku-5-5", "Claude Haiku 5.5"),
    ]


def test_fill_gaps_fills_only_empty_fields_and_names_each_in_sources() -> None:
    entry = MODELS_DEV["anthropic"]["models"]["claude-haiku-5-5"]
    offer = Offer(
        connection="openrouter",
        id="anthropic/claude-haiku-5.5",
        name="Claude",
        kind="chat",
        read_at=READ_AT,
    )
    filled = models_dev.fill_gaps(offer, entry)
    assert filled.disagreements == ()
    assert set(filled.offer.sources) == {
        "maker",
        "family",
        "canonical_id",
        "open_weights",
        "released",
        "knowledge_until",
        "reads",
        "writes",
        "limits.context",
        "limits.output",
        "can.tools",
        "can.structured_output",
        "can.reasoning",
        "can.effort",
    }
    assert set(filled.offer.sources.values()) == {"models.dev"}
    assert filled.offer.maker == "anthropic"
    assert filled.offer.family == "claude-haiku"
    assert filled.offer.open_weights is False
    assert filled.offer.limits.context == 1_000_000
    assert filled.offer.limits.output == 128_000
    assert filled.offer.can.tools is True
    assert filled.offer.can.effort is not None
    # models.dev never sets a price, even in this legacy helper.
    assert filled.offer.prices == ()
    assert "prices" not in filled.offer.sources


def test_fill_gaps_keeps_the_providers_word_and_reports_every_disagreement() -> None:
    entry = MODELS_DEV["anthropic"]["models"]["claude-haiku-5-5"]
    provider_prices = (Price(what="input", usd=Decimal("1")),)
    offer = Offer(
        connection="openrouter",
        id="anthropic/claude-haiku-5.5",
        name="Claude",
        kind="chat",
        read_at=READ_AT,
        family="provider-family",
        limits=Limits(context=12345),
        can=Abilities(tools=False, reasoning=True),
        prices=provider_prices,
    )
    filled = models_dev.fill_gaps(offer, entry)
    assert (
        "family",
        "provider-family",
        "claude-haiku",
    ) in filled.disagreements
    assert ("limits.context", 12345, 1_000_000) in filled.disagreements
    assert ("can.tools", False, True) in filled.disagreements
    assert any(item[0] == "prices" and item[1] == provider_prices for item in filled.disagreements)
    assert filled.offer.family == "provider-family"
    assert filled.offer.limits.context == 12345
    assert filled.offer.can.tools is False
    assert filled.offer.prices == provider_prices
    assert "family" not in filled.offer.sources
    assert "limits.context" not in filled.offer.sources
    assert "limits.output" in filled.offer.sources
    assert "can.reasoning" not in filled.offer.sources
    assert "can.structured_output" in filled.offer.sources


def test_fill_gaps_does_not_call_extra_or_reordered_price_lines_a_disagreement() -> None:
    entry = MODELS_DEV["anthropic"]["models"]["claude-haiku-5-5"]
    extra = (
        Price(what="cache_write", usd=Decimal("8"), when=When(kept_minutes=60)),
        Price(what="cache_read", usd=Decimal("0.01")),
        Price(what="input", usd=Decimal("0.1")),
        Price(what="output", usd=Decimal("0.5")),
        Price(what="web_search", usd=Decimal("0.01"), per="request"),
    )
    offer = Offer(
        connection="openrouter",
        id="anthropic/claude-haiku-5-5",
        name="Claude",
        kind="chat",
        read_at=READ_AT,
        prices=extra,
    )
    filled = models_dev.fill_gaps(offer, entry)
    assert not any(item[0] == "prices" for item in filled.disagreements)
    assert filled.offer.prices == extra


def test_anthropic_reads_the_documented_example() -> None:
    reading = anthropic.read_models(ANTHROPIC, READ_AT)
    assert len(reading.offers) == 1
    assert reading.skipped == ()
    offer = reading.offers[0]
    assert offer.connection == "anthropic"
    assert offer.id == "claude-opus-5-5"
    assert offer.name == "Claude Opus 5.5"
    assert offer.kind == "chat"
    assert offer.maker == "anthropic"
    assert offer.family == "opus"
    assert offer.stage == "active"
    assert offer.released == "2026-09-21"
    assert offer.retires == "2019-12-27"
    assert offer.not_understood == ()
    assert offer.reads == frozenset({"text", "image", "file"})
    assert offer.writes == frozenset({"text"})
    assert offer.limits.input is None
    assert offer.limits.output is None
    assert offer.can.structured_output is True
    assert offer.can.reasoning is True
    assert offer.can.batch is True
    assert offer.can.web_search is True
    assert offer.can.effort is not None
    assert offer.can.effort.levels == ("low", "medium", "high", "xhigh", "max")
    assert offer.can.effort.can_turn_off is True
    assert offer.doors[0].format == "messages"
    assert offer.doors[0].base_url == "https://api.anthropic.com"
    assert offer.paid_by == "use"
    assert offer.prices == ()


def test_anthropic_uses_lifecycle_when_present_and_deprecated_at_otherwise() -> None:
    entry = copy.deepcopy(ANTHROPIC["data"][0])
    entry["lifecycle"] = "deprecated"
    reading = anthropic.read_models({"data": [entry]}, READ_AT)
    assert reading.offers[0].stage == "deprecated"
    del entry["lifecycle"]
    reading = anthropic.read_models({"data": [entry]}, READ_AT)
    assert reading.offers[0].stage == "deprecated"
    entry["deprecated_at"] = None
    reading = anthropic.read_models({"data": [entry]}, READ_AT)
    assert reading.offers[0].stage is None


def test_openai_reads_the_documented_example() -> None:
    reading = openai.read_models(OPENAI, READ_AT)
    assert len(reading.offers) == 4
    assert reading.skipped == (
        ("text-embedding-3-large", "embedding and reranking models are not supported"),
    )
    assert all(offer.not_understood == () for offer in reading.offers)
    by_name = {offer.id: offer for offer in reading.offers}

    gpt = by_name["gpt-6.2-sol"]
    assert (gpt.connection, gpt.name, gpt.kind) == ("openai", "gpt-6.2-sol", "chat")
    assert gpt.maker == "openai"
    assert gpt.released == "2023-06-16"
    assert gpt.retires == "2026-10-23"
    assert gpt.paid_by == "use"
    assert gpt.prices == ()
    assert [(door.format, door.base_url) for door in gpt.doors] == [
        ("chat_completions", "https://api.openai.com/v1"),
        ("responses", "https://api.openai.com/v1"),
    ]
    assert gpt.limits.context is None and gpt.can.tools is None

    assert by_name["gpt-6.3-astra"].retires is None
    assert "text-embedding-3-large" not in by_name
    assert by_name["custom-fine-tune"].kind == "other"
    assert by_name["custom-fine-tune"].maker == "organization-owner"


@pytest.mark.parametrize(
    ("connection", "payload", "reader"),
    [
        ("openrouter", OPENROUTER, openrouter.read_models),
        ("opencode-go", OPENCODE_GO, opencode.read_go),
        ("opencode-zen", OPENCODE_ZEN, opencode.read_zen),
        ("anthropic", ANTHROPIC, anthropic.read_models),
        ("openai", OPENAI, openai.read_models),
        ("vercel", VERCEL, vercel.read_models),
    ],
)
def test_a_made_up_new_field_is_reported_by_every_reader(
    connection: str, payload: dict[str, Any], reader: Any
) -> None:
    data = copy.deepcopy(payload)
    data["data"][0]["a_new_field"] = True
    reading = reader(data, READ_AT)
    assert "a_new_field" in reading.offers[0].not_understood, connection
    data = copy.deepcopy(payload)
    data["a_new_envelope_field"] = True
    reading = reader(data, READ_AT)
    assert "a_new_envelope_field" in reading.offers[0].not_understood, connection


def test_a_made_up_new_field_is_reported_by_models_dev() -> None:
    data = copy.deepcopy(MODELS_DEV)
    data["anthropic"]["models"]["claude-haiku-5-5"]["a_new_field"] = True
    reading = models_dev.read_models(data, READ_AT)
    assert "a_new_field" in reading.offers[0].not_understood
    data = copy.deepcopy(MODELS_DEV)
    data["anthropic"]["a_new_provider_field"] = True
    reading = models_dev.read_models(data, READ_AT)
    assert "provider.a_new_provider_field" in reading.offers[0].not_understood


def test_a_new_nested_field_under_a_known_object_is_reported() -> None:
    data = copy.deepcopy(OPENROUTER)
    data["data"][0]["pricing"]["a_new_kind"] = "1"
    reading = openrouter.read_models(data, READ_AT)
    assert "pricing.a_new_kind" in reading.offers[0].not_understood


def test_bad_entries_are_skipped_and_the_others_are_kept() -> None:
    good = copy.deepcopy(OPENROUTER["data"][1])
    bad_name = copy.deepcopy(OPENROUTER["data"][0])
    del bad_name["name"]
    bad_id = copy.deepcopy(OPENROUTER["data"][0])
    bad_id["id"] = "  "
    reading = openrouter.read_models({"data": [bad_name, bad_id, good]}, READ_AT)
    assert reading.skipped == (
        ("anthropic/claude-haiku-5.5", "missing name"),
        ("<unknown>", "missing id"),
    )
    assert [offer.id for offer in reading.offers] == ["minimax/minimax-m3.1-flash"]

    for reader in (opencode.read_go, opencode.read_zen, vercel.read_models):
        entry = copy.deepcopy(OPENCODE_GO["data"][0])
        del entry["type"]
        found = reader({"data": [entry, copy.deepcopy(OPENCODE_GO["data"][1])]}, READ_AT)
        assert found.skipped == ((entry["id"], "missing kind"),)
        assert len(found.offers) == 1

    bad_anthropic = copy.deepcopy(ANTHROPIC["data"][0])
    bad_anthropic["display_name"] = " "
    found = anthropic.read_models({"data": [bad_anthropic]}, READ_AT)
    assert found.skipped == (("claude-opus-5-5", "missing display_name"),)

    assert models_dev.read_models({"bad": 7}, READ_AT).skipped == (
        ("bad", "provider is not an object"),
    )
    assert models_dev.read_models({"bad": {"models": 7}}, READ_AT).skipped == (
        ("bad", "models is not an object"),
    )
    for reader in (
        openrouter.read_models,
        opencode.read_go,
        anthropic.read_models,
        openai.read_models,
        vercel.read_models,
    ):
        assert reader({"data": {}}, READ_AT).skipped == (("<unknown>", "data is not a list"),)


def test_placeholder_values_stay_unknown_and_a_zero_price_stays_free() -> None:
    entry = copy.deepcopy(ANTHROPIC["data"][0])
    entry["created_at"] = "1970-01-01T00:00:00Z"
    entry["max_input_tokens"] = 0
    entry["max_tokens"] = 0
    reading = anthropic.read_models({"data": [entry]}, READ_AT)
    offer = reading.offers[0]
    assert offer.released is None
    assert offer.limits.input is None
    assert offer.limits.output is None

    openrouter_entry = copy.deepcopy(OPENROUTER["data"][0])
    openrouter_entry["created"] = 0
    openrouter_entry["context_length"] = 0
    openrouter_entry["top_provider"]["context_length"] = 0
    openrouter_entry["top_provider"]["max_completion_tokens"] = 1
    found = openrouter.read_models({"data": [openrouter_entry]}, READ_AT).offers[0]
    assert found.released is None
    assert found.limits.context is None
    assert found.limits.output is None

    free = by_id(opencode.read_zen(OPENCODE_ZEN, READ_AT), "big-pickle")
    assert price_at(free, "input").usd == Decimal(0)


def test_models_dev_keeps_unknown_modalities_apart_from_known_empty_ones() -> None:
    missing = {
        "anthropic": {
            "models": {
                "claude-haiku-5-5": {
                    "id": "claude-haiku-5-5",
                    "name": "Claude Haiku 5.5",
                    "tool_call": True,
                }
            }
        }
    }
    offer = by_id(models_dev.read_models(missing, READ_AT), "anthropic/claude-haiku-5-5")
    assert offer.reads is None and offer.writes is None

    empty = copy.deepcopy(missing)
    empty["anthropic"]["models"]["claude-haiku-5-5"]["modalities"] = {
        "input": [],
        "output": [],
    }
    offer = by_id(models_dev.read_models(empty, READ_AT), "anthropic/claude-haiku-5-5")
    assert offer.reads == frozenset() and offer.writes == frozenset()


def test_models_dev_fill_gaps_does_not_turn_missing_modalities_into_empty_facts() -> None:
    entry = {
        "id": "claude-haiku-5-5",
        "name": "Claude Haiku 5.5",
        "tool_call": True,
    }
    offer = Offer(
        connection="openrouter",
        id="anthropic/claude-haiku-5.5",
        name="Claude",
        kind="chat",
        read_at=READ_AT,
    )
    filled = models_dev.fill_gaps(offer, entry)
    assert filled.offer.reads is None and filled.offer.writes is None
    assert "reads" not in filled.offer.sources and "writes" not in filled.offer.sources
