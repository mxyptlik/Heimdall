"""Keeping offers up to date: one reading, the change log, and the rules around them."""

import asyncio
from collections.abc import AsyncIterator, Callable, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest

from heimdall_api import db
from heimdall_api.offer import Limits, Offer, Price
from heimdall_api.offer_store import OfferStore, RefreshResult
from heimdall_api.refresh import (
    MAX_BYTES,
    TIMEOUT_S,
    FetchError,
    Reading,
    Refresher,
    download,
)

from .conftest import new_database

OPENROUTER_EXCERPT = (
    '{"total_count":489,"links":{"next":null},"data":[{"id":"~google/gemini-helium-latest","canon'
    'ical_slug":"~google/gemini-helium-latest","alias_target":{"slug":"google/gemini-helium","nam'
    'e":"Google: Gemini Helium"},"hugging_face_id":null,"is_open_weight":false,"name":"Google: Ge'
    'mini Helium Latest","created":1797612338,"description":"This model always redirects to the l'
    'atest model in the Gemini Helium family.","context_length":1048576,"architecture":{"modality'
    '":"text+image+file+audio+video->text","input_modalities":["audio","file","image","text","vid'
    'eo"],"output_modalities":["text"],"tokenizer":"Router","instruct_type":null},"pricing":{"pro'
    'mpt":"0.0000015","completion":"0.0000075","image":"0.0000015","audio":"0.0000015","input_aud'
    'io_cache":"0.000000075","web_search":"0.014","internal_reasoning":"0.0000075","input_cache_r'
    'ead":"0.000000075"},"top_provider":{"context_length":1048576,"max_completion_tokens":65536,"'
    'is_moderated":false},"per_request_limits":null,"supported_parameters":["include_reasoning","'
    'max_tokens","reasoning","reasoning_effort","response_format","seed","stop","structured_outpu'
    'ts","temperature","tool_choice","tools","top_p"],"default_parameters":{"temperature":null,"t'
    'op_p":null,"top_k":null,"frequency_penalty":null,"presence_penalty":null,"repetition_penalty'
    '":null},"supported_voices":null,"knowledge_cutoff":null,"expiration_date":null,"links":{"det'
    'ails":"/api/v1/models/~google/gemini-helium-latest/endpoints"},"endpoints":["/api/v1/chat/co'
    'mpletions","/api/v1/completions","/api/v1/messages","/api/v1/responses"],"reasoning":{"manda'
    'tory":true,"supported_efforts":["xhigh","high","medium","low","minimal"],"default_effort":"m'
    'edium"}},{"id":"~unbiased/pareto-latest","canonical_slug":"~unbiased/pareto-latest","alias_t'
    'arget":{"name":"Pareto 26.10","slug":"unbiased/pareto-26.10"},"hugging_face_id":null,"is_ope'
    'n_weight":false,"name":"Pareto Latest","created":1791933050,"description":"This model always'
    ' redirects to the latest model in the Pareto family.","context_length":262144,"architecture"'
    ':{"modality":"text+image->text","input_modalities":["text","image"],"output_modalities":["te'
    'xt"],"tokenizer":"Router","instruct_type":null},"pricing":{"prompt":"-1","completion":"-1"},'
    '"top_provider":{"context_length":null,"max_completion_tokens":null,"is_moderated":false},"pe'
    'r_request_limits":null,"supported_parameters":[],"default_parameters":{},"supported_voices":'
    'null,"knowledge_cutoff":null,"expiration_date":null,"links":{"details":"/api/v1/models/~unbi'
    'ased/pareto-latest/endpoints"},"endpoints":["/api/v1/chat/completions","/api/v1/completions"'
    ',"/api/v1/messages","/api/v1/responses"]},{"id":"anthropic/claude-opus-5.6","canonical_slug"'
    ':"anthropic/claude-opus-5.6-20261221","hugging_face_id":null,"is_open_weight":false,"name":"'
    'Anthropic: Claude Opus 5.6","created":1797877359,"description":"Claude Opus 5.6 is Anthropic'
    "'s flagship model for demanding reasoning, coding, and long-horizon agentic work, succeeding"
    ' Claude Opus 5.5 at the same price. Anthropic reports a large jump in coding,...","context_l'
    'ength":1000000,"architecture":{"modality":"text+image+file->text","input_modalities":["text"'
    ',"image","file"],"output_modalities":["text"],"tokenizer":"Claude","instruct_type":null},"pr'
    'icing":{"prompt":"0.000004","completion":"0.00002","web_search":"0.01","input_cache_read":"0'
    '.0000002","input_cache_write":"0.000005","input_cache_write_1h":"0.000008"},"top_provider":{'
    '"context_length":1000000,"max_completion_tokens":128000,"is_moderated":true},"per_request_li'
    'mits":null,"supported_parameters":["include_reasoning","max_completion_tokens","max_tokens",'
    '"reasoning","reasoning_effort","response_format","stop","structured_outputs","tool_choice","'
    'tools","verbosity"],"default_parameters":{},"supported_voices":null,"knowledge_cutoff":null,'
    '"expiration_date":null,"links":{"details":"/api/v1/models/anthropic/claude-opus-5.6-20261221'
    '/endpoints"},"endpoints":["/api/v1/chat/completions","/api/v1/completions","/api/v1/messages'
    '","/api/v1/responses"],"benchmarks":{"design_arena":[{"arena":"models","category":"3d","elo"'
    ':1515,"win_rate":70.7,"rank":2},{"arena":"models","category":"codecategories","elo":1539,"wi'
    'n_rate":69.1,"rank":2},{"arena":"models","category":"gamedev","elo":1520,"win_rate":73.3,"ra'
    'nk":2}],"artificial_analysis":{"intelligence_index":65,"coding_index":null,"agentic_index":n'
    'ull,"finance_and_accounting_index":70,"strategy_and_ops_index":74,"legal_index":69,"healthca'
    're_and_medical_index":70,"engineering_index":70,"economics_index":69,"cyber_index":null,"ope'
    'nness_index":null,"multilingual_index":null,"decision_index":null,"coding_agent_index":60}},'
    '"reasoning":{"mandatory":true,"supported_efforts":["max","xhigh","high","medium","low"],"def'
    'ault_effort":"medium"}}]}'
)
OPENCODE_GO_EXCERPT = (
    '{"object":"list","data":[{"id":"subq-savant-1.4","object":"model","created":1798146315,"owne'
    'd_by":"opencode","name":"SubQ Savant 1.4","canonical_id":"subquadratic/subq-savant-1.4","typ'
    'e":"chat","description":"Subquadratic\'s long-context reasoning model that reads up to 4M to'
    'kens in one request, with tool calling, structured outputs, and image and PDF input","family'
    '":"subq-savant","open_weights":false,"release_date":"2026-12-22","last_updated":"2026-12-22"'
    ',"status":"beta","modalities":{"input":["text","image/png","image/jpeg","image/webp","applic'
    'ation/pdf"],"output":["text"]},"capabilities":{"tools":{"supported":true},"reasoning":{"supp'
    'orted":true,"default":{"type":"effort","value":"high"},"effort":["low","high","max"]},"cache'
    '":{"implicit":true},"structured_output":true,"temperature":false,"top_p":true,"top_k":false,'
    '"system_updates":false,"effort_updates":false},"limit":{"context":4194304,"output":4194304},'
    '"cost":{"text":{"input":{"price":0.1,"cache":{"read":0.01}},"output":{"price":0.5}}},"api":{'
    '"responses":{"base_url":"https://opencode.ai/inference/go/openai/v1","sdk":{"aisdk":"@ai-sdk'
    '/openai","opencodeai":"@opencode/ai/providers/openai-compatible/responses"},"capabilities":{'
    '"tools":{"choice":["auto","none"],"updates":[],"async":false}}}},"recommended_api":"response'
    's","go":{"monthly_usage":{"go":30,"go-plus":120,"go-teams":35},"training":false,"zdr":false,'
    '"limited_regions":true,"featured":false}},{"id":"deepseek-v4.1-flash","object":"model","crea'
    'ted":1798146315,"owned_by":"opencode","name":"DeepSeek V4.1 Flash 1214","canonical_id":"deep'
    'seek/deepseek-v4.1-flash-1214","type":"chat","description":"December 14 update of DeepSeek V'
    '4.1 Flash with improved long-horizon agentic tasks, computer use, and project building","fam'
    'ily":"deepseek-flash","open_weights":true,"knowledge":"2025-05","release_date":"2026-12-14",'
    '"last_updated":"2026-12-14","modalities":{"input":["text","image/jpeg","image/png","image/gi'
    'f","image/webp"],"output":["text"]},"capabilities":{"tools":{"supported":true},"reasoning":{'
    '"supported":true,"effort":["low","high","max"]},"structured_output":true,"temperature":true,'
    '"top_p":true,"top_k":true,"system_updates":true,"effort_updates":false},"limit":{"context":1'
    '000000,"output":384000},"cost":{"text":{"input":{"price":0.15,"cache":{"read":0.003}},"outpu'
    't":{"price":0.6}},"multipliers":[{"when":{"utc_days":{"in":["mon","tue","wed","thu","fri"]},'
    '"any":[{"all":[{"utc_hours":{"gte":"01:00"}},{"utc_hours":{"lt":"04:00"}}]},{"all":[{"utc_ho'
    'urs":{"gte":"06:00"}},{"utc_hours":{"lt":"10:00"}}]}]},"factor":2}]},"api":{"chat-completion'
    's":{"base_url":"https://opencode.ai/inference/go/openai/v1","sdk":{"aisdk":"@ai-sdk/openai-c'
    'ompatible","opencodeai":"@opencode/ai/providers/openai-compatible"},"compatibility":{"reason'
    'ing_field":"reasoning_content"},"capabilities":{"system_updates":true,"tools":{"choice":["au'
    'to","none","required","tool"],"updates":[],"async":false}}}},"recommended_api":"chat-complet'
    'ions","go":{"monthly_usage":{"go":100,"go-plus":200,"go-teams":105},"training":false,"zdr":t'
    'rue,"limited_regions":false,"featured":true}},{"id":"iceman-contributor-free","object":"mode'
    'l","created":1798146315,"owned_by":"opencode","name":"Iceman Contributor Free","type":"chat"'
    ',"description":"Stealth model, free for a limited time","open_weights":false,"release_date":'
    '"2026-10-24","last_updated":"2026-10-24","modalities":{"input":["text"],"output":["text"]},"'
    'capabilities":{"tools":{"supported":true},"reasoning":{"supported":true},"system_updates":fa'
    'lse,"effort_updates":false},"limit":{"context":1048576,"input":917504,"output":131072},"cost'
    '":{"text":{"input":{"price":0,"cache":{"read":0}},"output":{"price":0}}},"api":{"chat-comple'
    'tions":{"base_url":"https://opencode.ai/inference/go/openai/v1","sdk":{"aisdk":"@ai-sdk/open'
    'ai-compatible","opencodeai":"@opencode/ai/providers/openai-compatible"},"compatibility":{"re'
    'asoning_field":"reasoning_details"},"capabilities":{"tools":{"updates":[],"async":false}}}},'
    '"recommended_api":"chat-completions","go":{"monthly_usage":null,"training":true,"zdr":false,'
    '"limited_regions":false,"featured":false}},{"id":"text-embedding-3-small","object":"model","'
    'created":1798146315,"owned_by":"opencode","name":"text-embedding-3-small","type":"embedding"'
    ',"canonical_id":"openai/text-embedding-3-small","description":"Small, efficient OpenAI text '
    'embedding model","family":"text-embedding","open_weights":false,"release_date":"2024-01-25",'
    '"last_updated":"2024-01-25","modalities":{"input":["text"],"output":["embedding"]},"capabili'
    'ties":{"tools":{"supported":false},"reasoning":{"supported":false},"temperature":false,"top_'
    'p":false,"top_k":false,"system_updates":false,"effort_updates":false},"limit":{"context":819'
    '2,"output":0},"cost":{"text":{"input":{"price":0.02},"output":{"price":0}}},"api":{"embeddin'
    'gs":{"base_url":"https://opencode.ai/inference/go/openai/v1","sdk":{"aisdk":"@ai-sdk/openai"'
    ',"opencodeai":"@opencode/ai/providers/openai/embeddings"}}},"recommended_api":"embeddings","'
    'go":{"monthly_usage":{"go":10,"go-plus":40,"go-teams":15},"training":false,"zdr":false,"limi'
    'ted_regions":true,"featured":false}}]}'
)
ZEN_EXCERPT = (
    '{"object":"list","data":[{"id":"big-pickle","object":"model","created":1798146945,"owned_by"'
    ':"opencode","name":"Big Pickle","type":"chat","description":"Reasoning model for deliberate '
    'analysis, multi-step problem solving, and tool use","family":"big-pickle","open_weights":fal'
    'se,"knowledge":"2025-01","release_date":"2025-10-17","last_updated":"2025-10-17","modalities'
    '":{"input":["text"],"output":["text"]},"capabilities":{"tools":{"supported":true},"reasoning'
    '":{"supported":true},"structured_output":true,"temperature":true,"system_updates":false,"eff'
    'ort_updates":false},"limit":{"context":200000,"input":160000,"output":32000},"cost":{"text":'
    '{"input":{"price":0,"cache":{"read":0,"write":0}},"output":{"price":0}}},"api":{"chat-comple'
    'tions":{"base_url":"https://opencode.ai/inference/openai/v1","sdk":{"aisdk":"@ai-sdk/openai-'
    'compatible","opencodeai":"@opencode/ai/providers/openai-compatible"},"compatibility":{"reaso'
    'ning_field":"reasoning_content"},"capabilities":{"tools":{"updates":[],"async":false}}}},"re'
    'commended_api":"chat-completions"},{"id":"gpt-live-1","object":"model","created":1798146945,'
    '"owned_by":"opencode","name":"GPT-Live 1","canonical_id":"openai/gpt-live-1","type":"realtim'
    'e","description":"Full-duplex voice model for natural conversations that delegates reasoning'
    ' and tools to a backend agent","family":"gpt-live","open_weights":false,"knowledge":"2025-07'
    '-31","release_date":"2026-09-10","last_updated":"2026-09-10","modalities":{"input":["text","'
    'audio/pcm","audio/pcmu","audio/pcma"],"output":["text","audio/pcm","audio/pcmu","audio/pcma"'
    ']},"capabilities":{"tools":{"supported":true},"reasoning":{"supported":false},"temperature":'
    'false,"top_p":false,"top_k":false,"system_updates":false,"effort_updates":false},"limit":{"c'
    'ontext":0,"output":0},"cost":{"audio":{"input":{"unit":"minute","price":0.05}}},"api":{"live'
    '":{"base_url":"https://opencode.ai/inference/openai/v1","sdk":{},"capabilities":{"tools":{"u'
    'pdates":[],"async":false}}}},"recommended_api":"live"},{"id":"jev-1.13-free","object":"model'
    '","created":1798146945,"owned_by":"opencode","name":"Jev 1.13 Free","type":"decision","canon'
    'ical_id":"typesafe/jev-1.13.0","description":"System One model for fast, typed probabilistic'
    ' decisions over text or structured state","family":"jev-free","open_weights":false,"release_'
    'date":"2026-09-15","last_updated":"2026-09-15","modalities":{"input":["text","image/png","im'
    'age/jpeg"],"output":["decision"]},"capabilities":{"tools":{"supported":false},"reasoning":{"'
    'supported":false},"structured_output":true,"temperature":false,"top_p":false,"top_k":false,"'
    'system_updates":false,"effort_updates":false},"limit":{"context":64000},"cost":{"text":{"inp'
    'ut":{"price":0},"output":{"price":0}}},"api":{"systemone":{"base_url":"https://opencode.ai/i'
    'nference/systemone/v1","sdk":{"aisdk":"@ai-sdk/typesafe-ai","opencodeai":"@opencode/ai/provi'
    'ders/opencode/decisions"}}},"recommended_api":"systemone"},{"id":"text-embedding-3-small","o'
    'bject":"model","created":1798146945,"owned_by":"opencode","name":"text-embedding-3-small","t'
    'ype":"embedding","canonical_id":"openai/text-embedding-3-small","description":"Small, effici'
    'ent OpenAI text embedding model","family":"text-embedding","open_weights":false,"release_dat'
    'e":"2024-01-25","last_updated":"2024-01-25","modalities":{"input":["text"],"output":["embedd'
    'ing"]},"capabilities":{"tools":{"supported":false},"reasoning":{"supported":false},"temperat'
    'ure":false,"top_p":false,"top_k":false,"system_updates":false,"effort_updates":false},"limit'
    '":{"context":8192,"output":0},"cost":{"text":{"input":{"price":0.02},"output":{"price":0}}},'
    '"api":{"embeddings":{"base_url":"https://opencode.ai/inference/openai/v1","sdk":{"aisdk":"@a'
    'i-sdk/openai","opencodeai":"@opencode/ai/providers/openai/embeddings"}}},"recommended_api":"'
    'embeddings"}]}'
)
VERCEL_EXCERPT = (
    '{"object":"list","data":[{"id":"vercel/auto","object":"model","created":1795564800,"owned_by'
    '":"vercel","name":"Auto","description":"Vercel\'s auto router. A decision model rates each r'
    'equest, and the router picks the member that fits it best.","type":"language","models":["goo'
    'gle/gemini-4-neon","openai/gpt-6.2-sol","google/gemini-helium"],"kind":"router","context_win'
    'dow":872000,"max_tokens":128000,"modalities":{"input":["text","image","pdf"],"output":["text'
    '"]},"supported_parameters":["max_tokens","stop","tools","tool_choice","reasoning","include_r'
    'easoning","response_format","structured_outputs"],"tags":["reasoning","file-input","vision",'
    '"tool-use","web-search","implicit-caching","structured-output"]},{"id":"baseten/bison-1","ob'
    'ject":"model","created":1755815280,"released":1795132800,"owned_by":"baseten","name":"Bison-'
    '1","description":"Bison-1 is a 31B decision model from Baseten\'s Base Labs, post-trained fr'
    "om Gemma 4 31B for classification, routing, and scoring. It answers choice, yes/no, and orde"
    "red scoring questions about text and images with probabilities over predefined options rathe"
    'r than generated text, with a 131,072-token context window.","context_window":131072,"max_to'
    'kens":0,"type":"evaluation","zdr":"all","audited_zdr":"all","strict_audited_zdr":"all","no_t'
    'raining":"all","tags":["vision","open-weights"],"regions":["us"],"supported_specifications":'
    '["v4"],"modalities":{"input":["text","image"],"output":["text"]},"pricing":{"input":"0.00000'
    '01","output":"0","regional":{"us":{"input":"0.0000001"}}}},{"id":"assemblyai/stt-3.7","objec'
    't":"model","created":1755815280,"released":1795737600,"owned_by":"assemblyai","name":"STT-3.'
    '7","description":"AssemblyAI\'s flagship pre-recorded speech-to-text model. Transcribes audi'
    'o in 32 languages and returns the transcript, its duration, and word-level timestamps.","typ'
    'e":"transcription","zdr":"none","audited_zdr":"none","strict_audited_zdr":"none","no_trainin'
    'g":"none","supported_specifications":["v3","v4"],"modalities":{"input":["audio"],"output":["'
    'text"]},"pricing":{"input":"0","transcription_duration_cost_per_second":"0.00005834"}},{"id"'
    ':"fish-audio/s1","object":"model","created":1755815280,"released":1760918400,"owned_by":"fis'
    'h-audio","name":"S1","description":"Fish Audio S1 is trained on over 2 million hours of audi'
    "o with online RLHF (GRPO). It achieves 0.8% WER and 0.4% CER on Seed TTS Eval. S1 supports o"
    'pen-domain emotion, tone, and special effect markers.","type":"speech","zdr":"none","audited'
    '_zdr":"none","strict_audited_zdr":"none","no_training":"none","supported_specifications":["v'
    '3","v4"],"modalities":{"input":["text"],"output":["audio"]},"deprecated_at":1798675200000,"p'
    'ricing":{"input":"0.000015","speech_input_character_cost":"0.000015"}},{"id":"alibaba/happyw'
    'an","object":"model","created":1755815280,"released":1796601600,"owned_by":"alibaba","name":'
    '"HappyWan","description":"HappyWan is Alibaba\'s all-in-one reference video generation model'
    ". It supports text-to-video, first/last-frame image-to-video, reference-to-video from image,"
    " video, and audio references, video editing, and video extension, with 480P, 720P, and 1080P"
    ' output, optional synchronized audio, and clips of 2 to 45 seconds.","context_window":0,"max'
    '_tokens":0,"type":"video","zdr":"none","audited_zdr":"none","strict_audited_zdr":"none","no_'
    'training":"none","tags":["vision","video-input","audio-input"],"supported_specifications":["'
    'v3","v4"],"modalities":{"input":["text","audio","image","video"],"output":["video"]},"video_'
    'capabilities":{"supported_operations":["text-to-video","image-to-video","first-last-frame","'
    'reference-to-video"],"supported_resolutions":["480p","720p","1080p"],"supported_aspect_ratio'
    's":["16:9","4:3","1:1","3:4","9:16","adaptive","21:9"],"supported_durations_seconds":[2,3,4,'
    "5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31,32,33,34,35,36,3"
    '7,38,39,40,41,42,43,44,45],"generate_audio":true,"supported_fps":[24],"max_sample_count":1,"'
    'input_limits":{"text":{"max_chars":25000},"image":{"max_count":50,"max_file_size_mb":30,"sup'
    'ported_formats":["jpeg","jpg","png","bmp","webp","heic","heif","tiff","gif"],"supported_sour'
    'ces":["url","base64"],"min_dimension_pixels":240,"max_dimension_pixels":8000,"min_aspect_rat'
    'io":"1:8","max_aspect_ratio":"8:1"},"video":{"max_count":10,"max_file_size_mb":200,"supporte'
    'd_formats":["mp4","mov"],"supported_sources":["url"],"min_duration_seconds":2,"max_duration_'
    'seconds":45,"min_dimension_pixels":240,"max_dimension_pixels":4096},"audio":{"max_file_size_'
    'mb":15,"supported_formats":["wav","mp3"],"supported_sources":["url","base64"],"min_duration_'
    'seconds":2,"max_duration_seconds":45},"max_total_inputs":70}},"pricing":{"video_duration_pri'
    'cing":[{"resolution":"480p","cost_per_second":"0.05"},{"resolution":"720p","cost_per_second"'
    ':"0.1"},{"resolution":"1080p","cost_per_second":"0.2"},{"cost_per_second":"0.2"}]}}]}'
)
REQUESTY_EXCERPT = (
    '{"object":"list","data":[{"api":"chat","id":"typesafe/jev-1.16.0","object":"model","created"'
    ':1797379200,"updated":1797461290,"owned_by":"system","input_price":4.2e-08,"output_price":0,'
    '"pricing":[{"prompt_tokens_threshold":0,"input_price":4.2e-08,"output_price":0}],"pricing_ad'
    'justments":[{"type":"schedule","multiplier":0.5,"when":[{"date_before":"2027-01-01T00:00:00Z'
    '"}]}],"max_output_tokens":1024,"context_window":64000,"supports_caching":false,"supports_vis'
    'ion":false,"supports_vision_inline":false,"supports_vision_url":false,"supports_audio":false'
    ',"supports_audio_inline":false,"supports_computer_use":false,"supports_reasoning":false,"sup'
    'ports_image_generation":false,"supports_tool_calling":false,"supports_role_developer":false,'
    '"supports_web_search":false,"supports_system_mid_conversation":false,"supports_output_json_o'
    'bject":false,"supports_output_json_schema":false,"supports_output_questions":true,"supports_'
    'output_text":false,"description":"Jev 1.16 is TypeSafe\'s first long-term-support System One'
    ' model, with improved image and long-context handling.","data_retention":true,"data_retentio'
    'n_days":0,"data_used_for_training":false,"privacy_comments":"Data retention period is not sp'
    'ecified","geolocation":"global","open_weights":false,"model_lab":"typesafe","model_canonical'
    '_name":"jev"},{"api":"chat","id":"deepinfra/deepseek-v4.1-flash-1017","object":"model","crea'
    'ted":1792195200,"updated":1792266280,"owned_by":"system","input_price":9.8e-08,"cached_price'
    '":2.94e-09,"output_price":2.94e-07,"discount_percentage":51,"pricing":[{"prompt_tokens_thres'
    'hold":0,"input_price":9.8e-08,"cached_price":2.94e-09,"output_price":2.94e-07}],"max_output_'
    'tokens":0,"context_window":1048576,"supports_caching":true,"supports_vision":true,"supports_'
    'vision_inline":true,"supports_vision_url":true,"supports_audio":false,"supports_audio_inline'
    '":false,"supports_computer_use":false,"supports_reasoning":true,"reasoning":{"supported_effo'
    'rts":["none","low","medium","high","xhigh","max"]},"supports_image_generation":false,"suppor'
    'ts_tool_calling":true,"supports_role_developer":false,"supports_web_search":false,"supports_'
    'system_mid_conversation":true,"supports_output_json_object":true,"supports_output_json_schem'
    'a":true,"supports_output_questions":false,"supports_output_text":true,"description":"DeepSee'
    "k V4.1 Flash 1017 is a minor update to DeepSeek V4.1 Flash with substantial gains in reasoni"
    "ng, coding, agentic tasks and visual benchmarks, plus shorter outputs and faster task comple"
    "tion. 552B parameter Mixture of Experts with native vision, 1M token context, thinking and n"
    "on thinking modes, tool calling, structured JSON output and prompt caching. Served on DeepIn"
    'fra in FP8 with zero retention. Open weights on Hugging Face.","data_retention":false,"data_'
    'retention_days":0,"data_used_for_training":false,"privacy_comments":"N/A","geolocation":"glo'
    'bal","quantization":"fp8","hugging_face_id":"deepseek-ai/DeepSeek-V4.1-Flash-1017","open_wei'
    'ghts":true,"model_lab":"deepseek","model_canonical_name":"deepseek-v4.1-flash-1017"},{"api":'
    '"chat","id":"azure/gpt-6.1-terra@eastus","object":"model","created":1793038618,"updated":179'
    '6057854,"owned_by":"system","input_price":1e-06,"caching_price":1.25e-06,"cached_price":5e-0'
    '8,"output_price":5e-06,"pricing":[{"prompt_tokens_threshold":0,"input_price":1e-06,"caching_'
    'price":1.25e-06,"cached_price":5e-08,"output_price":5e-06},{"prompt_tokens_threshold":272000'
    ',"input_price":2e-06,"caching_price":2.5e-06,"cached_price":1e-07,"output_price":7.5e-06}],"'
    'max_output_tokens":128000,"context_window":1050000,"supports_caching":true,"supports_vision"'
    ':true,"supports_vision_inline":true,"supports_vision_url":true,"supports_audio":false,"suppo'
    'rts_audio_inline":false,"supports_computer_use":false,"supports_reasoning":true,"reasoning":'
    '{"supported_efforts":["none","low","medium","high","xhigh","max"]},"supports_image_generatio'
    'n":false,"supports_tool_calling":true,"supports_role_developer":true,"supports_web_search":f'
    'alse,"supports_system_mid_conversation":true,"supports_output_json_object":true,"supports_ou'
    'tput_json_schema":true,"supports_output_questions":false,"supports_output_text":true,"descri'
    'ption":"GPT-6.1 Terra, a fast, efficient model that combines detailed visual reasoning and p'
    "recise computer use alongside clearer, more natural writing. A significant step up from GPT‑"
    "5.6 Terra, it excels at the communication and computer-based tasks that fill the workday, fr"
    "om drafting proposals and interpreting technical drawings to filling out forms and editing v"
    'ideos.","data_retention":false,"data_retention_days":0,"data_used_for_training":false,"priva'
    'cy_comments":"N/A","geolocation":"us","open_weights":false,"model_lab":"openai","model_canon'
    'ical_name":"gpt-6.1-terra","retires":1824508800}]}'
)
DEEPINFRA_EXCERPT = (
    '{"object":"list","data":[{"id":"Qwen/Qwen3-ASR-1.7B","object":"model","created":0,"owned_by"'
    ':"deepinfra","root":"Qwen/Qwen3-ASR-1.7B","parent":null,"metadata":{"description":"Qwen3-ASR'
    "-1.7B is the flagship model of the Qwen3-ASR family: multilingual language identification an"
    "d speech recognition across 30 languages and 22 Chinese dialects, built on Qwen3-Omni. It re"
    "aches state-of-the-art accuracy among open-source ASR models (competitive with strong commer"
    "cial APIs), with unified streaming/offline inference and segment- and word-level timestamps."
    '","context_length":null,"max_tokens":null,"pricing":{"input_seconds":7.5e-06},"discount":nul'
    'l,"tags":["stt"],"default_width":null,"default_height":null,"default_iterations":null}},{"id'
    '":"Qwen/Qwen3-ASR-0.6B","object":"model","created":0,"owned_by":"deepinfra","root":"Qwen/Qwe'
    'n3-ASR-0.6B","parent":null,"metadata":{"description":"Qwen3-ASR-0.6B is the compact model of'
    " the Qwen3-ASR family: multilingual language identification and speech recognition across 30"
    " languages and 22 Chinese dialects, built on Qwen3-Omni. It targets an accuracy-efficiency t"
    "rade-off with very high throughput, unified streaming/offline inference, and segment- and wo"
    'rd-level timestamps.","context_length":null,"max_tokens":null,"pricing":{"input_seconds":3.3'
    '300000000000003e-06},"discount":null,"tags":["stt"],"default_width":null,"default_height":nu'
    'll,"default_iterations":null}},{"id":"black-forest-labs/FLUX-2-klein-9b","object":"model","c'
    'reated":0,"owned_by":"deepinfra","root":"black-forest-labs/FLUX-2-klein-9b","parent":null,"m'
    'etadata":{"description":"The best quality-to-latency ratio, production apps model of the Flu'
    "x 2 family. Frontier visual intelligence — state-of-the-art image generation and editing fro"
    'm Black Forest Labs","context_length":null,"max_tokens":null,"pricing":{"per_image_unit":0.0'
    '15},"discount":null,"tags":["image-gen"],"default_width":1024,"default_height":1024,"default'
    '_iterations":0}}]}'
)
MODELS_DEV_EXCERPT = (
    '{"anthropic":{"id":"anthropic","env":["ANTHROPIC_API_KEY"],"npm":"@ai-sdk/anthropic","name":'
    '"Anthropic","doc":"https://docs.anthropic.com/en/docs/about-claude/models","models":{"claude'
    '-haiku-5-5":{"id":"claude-haiku-5-5","name":"Claude Haiku 5.5","description":"Fast Claude mo'
    'del for responsive assistance, classification, and lightweight agents","family":"claude-haik'
    'u","attachment":true,"reasoning":true,"reasoning_options":[{"type":"toggle"},{"type":"effort'
    '","values":["low","medium","high","xhigh","max"]}],"tool_call":true,"structured_output":true'
    ',"temperature":false,"knowledge":"2026-06","release_date":"2026-10-07","last_updated":"2026-'
    '10-07","modalities":{"input":["text","image","pdf"],"output":["text"]},"open_weights":false,'
    '"limit":{"context":1000000,"output":128000},"cost":{"input":0.1,"output":0.5,"cache_read":0.'
    '01,"cache_write":0.125,"tiers":[{"input":0.5,"output":2.5,"cache_read":0.05,"cache_write":0.'
    '625,"tier":{"type":"context","size":100000}}]},"canonical_model_id":"anthropic/claude-haiku-'
    '5-5"}}},"openai":{"id":"openai","env":["OPENAI_API_KEY"],"npm":"@ai-sdk/openai","name":"Open'
    'AI","doc":"https://platform.openai.com/docs/models","models":{"gpt-6-astra-healthcare":{"id"'
    ':"gpt-6-astra-healthcare","name":"GPT-6 Astra Healthcare","description":"GPT-6 Astra paired '
    "with a harness tailored to clinical questions; its web search uses a dedicated index of medi"
    'cal sources.","family":"gpt-astra","attachment":true,"reasoning":true,"reasoning_options":[{'
    '"type":"effort","values":["low","medium","high","xhigh","max"]}],"tool_call":true,"structure'
    'd_output":true,"temperature":false,"knowledge":"2026-04-30","release_date":"2026-11-24","las'
    't_updated":"2026-11-24","modalities":{"input":["text","image","pdf"],"output":["text"]},"ope'
    'n_weights":false,"limit":{"context":1050000,"input":922000,"output":128000},"experimental":{'
    '"modes":{"fast":{"cost":{"input":20,"output":100,"cache_read":2},"provider":{"body":{"servic'
    'e_tier":"priority"}}}}},"cost":{"input":10,"output":50,"cache_read":1,"tiers":[{"input":20,"'
    'output":75,"cache_read":2,"tier":{"type":"context","size":272000}}],"context_over_200k":{"in'
    'put":20,"output":75,"cache_read":2}},"canonical_model_id":"openai/gpt-6-astra-healthcare"}}}'
    ',"opencode-go":{"id":"opencode-go","env":["OPENCODE_API_KEY"],"npm":"@ai-sdk/openai-compatib'
    'le","api":"https://opencode.ai/inference/go/openai/v1","name":"OpenCode Go","doc":"https://o'
    'pencode.ai/v2/docs/console/go/","models":{"minimax-m3.1-flash":{"id":"minimax-m3.1-flash","n'
    'ame":"MiniMax M3.1 Flash","description":"Frontier multimodal coding model with 1M context wi'
    'ndow and tunable thinking depth","family":"minimax-m-flash","attachment":true,"reasoning":tr'
    'ue,"reasoning_options":[{"type":"effort","values":["low","medium","high","xhigh","max"]}],"t'
    'ool_call":true,"interleaved":{"field":"reasoning_content"},"temperature":true,"release_date"'
    ':"2026-10-19","last_updated":"2026-10-19","modalities":{"input":["text","image","video"],"ou'
    'tput":["text"]},"open_weights":true,"limit":{"context":1000000,"output":524288},"provider":{'
    '"api":"https://opencode.ai/inference/go/openai/v1"},"cost":{"input":0.15,"output":0.6,"cache'
    '_read":0.015},"canonical_model_id":"minimax/MiniMax-M3.1-Flash"}}},"openrouter":{"id":"openr'
    'outer","env":["OPENROUTER_API_KEY"],"npm":"@openrouter/ai-sdk-provider","api":"https://openr'
    'outer.ai/api/v1","name":"OpenRouter","doc":"https://openrouter.ai/models","models":{"ibm-gra'
    'nite/granite-4.2-8b":{"id":"ibm-granite/granite-4.2-8b","name":"Granite 4.2 8B","description'
    '":"Reasoning model for deliberate analysis, multi-step problem solving, and tool use","famil'
    'y":"granite","attachment":false,"reasoning":true,"reasoning_options":[{"type":"effort","valu'
    'es":["none","low","high"]}],"tool_call":true,"structured_output":true,"temperature":true,"re'
    'lease_date":"2026-08-25","last_updated":"2026-08-25","modalities":{"input":["text"],"output"'
    ':["text"]},"open_weights":true,"limit":{"context":131072,"output":117964},"cost":{"input":0.'
    '06,"output":0.15,"cache_read":0.015},"canonical_model_id":"ibm/granite-4.2-8b"}}}}'
)
EXCERPTS: dict[str, str] = {
    "openrouter": OPENROUTER_EXCERPT,
    "opencode-go": OPENCODE_GO_EXCERPT,
    "zen": ZEN_EXCERPT,
    "vercel": VERCEL_EXCERPT,
    "requesty": REQUESTY_EXCERPT,
    "deepinfra": DEEPINFRA_EXCERPT,
    "models-dev": MODELS_DEV_EXCERPT,
}


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, delta: timedelta) -> None:
        self.now += delta


class FakeSource:
    connection: str
    url: str
    calls: int
    answer: Callable[[object, datetime], Reading]

    def __init__(self, connection: str = "test", url: str = "https://offers.test/models") -> None:
        self.connection = connection
        self.url = url
        self.calls = 0
        self.answer = lambda reply, at: Reading(())

    def read(self, reply: object, read_at: datetime) -> Reading:
        self.calls += 1
        return self.answer(reply, read_at)


class Chunks(httpx.AsyncByteStream):
    def __init__(self, size: int, count: int) -> None:
        self._size = size
        self._count = count

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for _ in range(self._count):
            yield b" " * self._size

    async def aclose(self) -> None:
        return None


class Blocked(httpx.AsyncByteStream):
    """Sets `started` when the body is read, then waits until the test lets it finish."""

    def __init__(self, started: asyncio.Event, release: asyncio.Event) -> None:
        self._started = started
        self._release = release

    async def __aiter__(self) -> AsyncIterator[bytes]:
        self._started.set()
        await self._release.wait()
        yield b'{"data": []}'

    async def aclose(self) -> None:
        return None


class Sleepy(httpx.AsyncByteStream):
    def __init__(self, seconds: float) -> None:
        self._seconds = seconds

    async def __aiter__(self) -> AsyncIterator[bytes]:
        await asyncio.sleep(self._seconds)
        yield b"{}"

    async def aclose(self) -> None:
        return None


def make_offer(
    model_id: str,
    read_at: datetime,
    *,
    connection: str = "test",
    name: str | None = None,
    **changes: Any,
) -> Offer:
    return Offer(
        connection=connection,
        id=model_id,
        name=name or model_id.title(),
        kind=changes.pop("kind", "chat"),
        read_at=read_at,
        **changes,
    )


def listed(offers: Callable[[datetime], Sequence[Offer]]) -> Callable[[object, datetime], Reading]:
    def read(reply: object, at: datetime) -> Reading:
        return Reading(tuple(offers(at)))

    return read


def client_for(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def empty_reply(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"data": []})


@pytest.fixture(scope="module")
async def pool() -> AsyncIterator[db.Database]:
    async with new_database() as found:
        pool = await db.connect(found.url)
        await db.migrate(pool)
        yield pool
        await pool.close()


@pytest.fixture(autouse=True)
async def clean(pool: db.Database) -> None:
    await pool.execute(
        "TRUNCATE core.offer_changes, core.offers, core.offer_readings RESTART IDENTITY"
    )


def no_floats(value: object) -> None:
    assert not isinstance(value, float), value
    if isinstance(value, dict):
        for item in value.values():
            no_floats(item)
    elif isinstance(value, list):
        for item in value:
            no_floats(item)


# --- One reading and the change log ------------------------------------------------------


async def test_first_reading_is_silent(pool: db.Database) -> None:
    clock = Clock()
    source = FakeSource()
    source.answer = listed(lambda at: [make_offer(name, at) for name in ("a", "b", "c")])
    async with client_for(empty_reply) as client:
        refresher = Refresher(pool, [source], client, clock=clock, random_fraction=lambda: 0.5)
        result = await refresher.refresh("test")

    assert result.ok and result.offers == 3
    assert (result.new, result.changed, result.gone, result.back) == (0, 0, 0, 0)
    store = OfferStore(pool)
    assert await store.changes() == []
    assert len(await store.present("test")) == 3
    [state] = await store.readings()
    assert (state.last_try, state.last_success, state.last_error) == (clock.now, clock.now, None)
    assert (state.offer_count, state.failures) == (3, 0)
    assert state.next_due == clock.now + timedelta(hours=1)
    rows = await pool.fetch("SELECT content_hash, first_seen, last_seen FROM core.offers")
    assert all(len(row["content_hash"]) == 32 for row in rows)
    assert all(row["first_seen"] == row["last_seen"] == clock.now for row in rows)


async def test_a_new_offer_is_logged_after_the_first_reading(pool: db.Database) -> None:
    clock = Clock()
    source = FakeSource()
    source.answer = listed(lambda at: [make_offer("a", at)])
    async with client_for(empty_reply) as client:
        refresher = Refresher(pool, [source], client, clock=clock)
        await refresher.refresh("test")
        clock.advance(timedelta(hours=1))
        source.answer = listed(lambda at: [make_offer("a", at), make_offer("b", at)])
        result = await refresher.refresh("test")

    assert result.ok and (result.new, result.changed) == (1, 0)
    store = OfferStore(pool)
    changes = await store.changes("test")
    assert [(c.offer_id, c.what, c.fields) for c in changes] == [("b", "new", {})]
    found = {offer.id: offer for offer in await store.present("test")}
    assert set(found) == {"a", "b"}
    state = await store.state("test")
    assert state is not None and state.offer_count == 2


async def test_changed_offer_logs_exactly_its_changed_fields(pool: db.Database) -> None:
    clock = Clock()
    source = FakeSource()
    one = make_offer(
        "a",
        clock.now,
        name="A",
        limits=Limits(context=1000),
        reads=frozenset({"text"}),
        sources={"a": "x", "b": "y"},
    )
    source.answer = listed(lambda at: [one])
    async with client_for(empty_reply) as client:
        refresher = Refresher(pool, [source], client, clock=clock)
        await refresher.refresh("test")
        before = await pool.fetchrow("SELECT content_hash FROM core.offers WHERE id = 'a'")
        clock.advance(timedelta(hours=1))
        two = make_offer(
            "a",
            clock.now,
            name="A2",
            limits=Limits(context=2000),
            reads=frozenset({"image", "text"}),
            sources={"b": "y", "a": "x"},
        )
        source.answer = listed(lambda at: [two])
        result = await refresher.refresh("test")

    assert result.ok and result.changed == 1
    store = OfferStore(pool)
    [change] = await store.changes("test")
    assert change.what == "changed"
    assert change.fields == {
        "limits.context": {"old": 1000, "new": 2000},
        "name": {"old": "A", "new": "A2"},
        "reads": {"old": ["text"], "new": ["image", "text"]},
    }
    after = await pool.fetchrow(
        "SELECT content_hash, first_seen, last_seen FROM core.offers WHERE id = 'a'"
    )
    assert before is not None and after is not None
    assert after["content_hash"] != before["content_hash"]
    assert after["first_seen"] == clock.now - timedelta(hours=1)
    assert after["last_seen"] == clock.now
    stored = await store.one("test", "a")
    assert stored is not None and stored.name == "A2"
    assert stored.limits.context == 2000
    assert stored.reads == frozenset({"image", "text"})


async def test_hash_leaves_out_read_at_and_ignores_order(pool: db.Database) -> None:
    clock = Clock()
    source = FakeSource()
    first = make_offer(
        "a",
        clock.now,
        reads=frozenset({"text", "image"}),
        sources={"a": "x", "b": "y"},
    )
    source.answer = listed(lambda at: [first])
    async with client_for(empty_reply) as client:
        refresher = Refresher(pool, [source], client, clock=clock)
        await refresher.refresh("test")
        before = await pool.fetchrow("SELECT content_hash FROM core.offers WHERE id = 'a'")
        clock.advance(timedelta(hours=1))
        again = make_offer(
            "a",
            clock.now,
            reads=frozenset({"image", "text"}),
            sources={"b": "y", "a": "x"},
        )
        source.answer = listed(lambda at: [again])
        result = await refresher.refresh("test")

    assert result.ok and (result.changed, result.new, result.gone, result.back) == (0, 0, 0, 0)
    store = OfferStore(pool)
    assert await store.changes("test") == []
    after = await pool.fetchrow("SELECT content_hash, last_seen FROM core.offers WHERE id = 'a'")
    assert before is not None and after is not None
    assert after["content_hash"] == before["content_hash"]
    assert after["last_seen"] == clock.now


async def test_an_offer_is_gone_after_two_missing_readings(pool: db.Database) -> None:
    clock = Clock()
    source = FakeSource()
    source.answer = listed(lambda at: [make_offer(name, at) for name in ("a", "b", "c", "d")])
    async with client_for(empty_reply) as client:
        refresher = Refresher(pool, [source], client, clock=clock)
        await refresher.refresh("test")
        store = OfferStore(pool)

        clock.advance(timedelta(hours=1))
        source.answer = listed(lambda at: [make_offer(name, at) for name in ("a", "b", "c")])
        first_miss = await refresher.refresh("test")
        assert first_miss.ok and first_miss.gone == 0
        assert {o.id for o in await store.present("test")} == {"a", "b", "c", "d"}
        row = await pool.fetchrow("SELECT missed, gone_at FROM core.offers WHERE id = 'd'")
        assert row is not None and (row["missed"], row["gone_at"]) == (1, None)

        clock.advance(timedelta(hours=1))
        second_miss = await refresher.refresh("test")

    assert second_miss.ok and second_miss.gone == 1
    assert {o.id for o in await store.present("test")} == {"a", "b", "c"}
    row = await pool.fetchrow("SELECT missed, gone_at FROM core.offers WHERE id = 'd'")
    assert row is not None and row["missed"] == 2 and row["gone_at"] == clock.now
    [change] = await store.changes("test")
    assert (change.offer_id, change.what, change.fields) == ("d", "gone", {})
    assert await store.one("test", "d") is not None


async def test_a_gone_offer_is_back_when_seen_again(pool: db.Database) -> None:
    clock = Clock()
    source = FakeSource()
    source.answer = listed(lambda at: [make_offer(name, at) for name in ("a", "b")])
    async with client_for(empty_reply) as client:
        refresher = Refresher(pool, [source], client, clock=clock)
        await refresher.refresh("test")
        for _ in range(2):
            clock.advance(timedelta(hours=1))
            source.answer = listed(lambda at: [make_offer("a", at)])
            await refresher.refresh("test")
        store = OfferStore(pool)
        assert {o.id for o in await store.present("test")} == {"a"}
        clock.advance(timedelta(hours=1))
        source.answer = listed(lambda at: [make_offer("a", at), make_offer("b", at)])
        result = await refresher.refresh("test")

    assert result.ok and (result.back, result.changed, result.gone) == (1, 0, 0)
    assert {o.id for o in await store.present("test")} == {"a", "b"}
    row = await pool.fetchrow("SELECT missed, gone_at FROM core.offers WHERE id = 'b'")
    assert row is not None and (row["missed"], row["gone_at"]) == (0, None)
    changes = await store.changes("test")
    assert [(c.offer_id, c.what) for c in changes] == [
        ("b", "back"),
        ("b", "gone"),
    ]


# --- Broken lists and failed readings -----------------------------------------------------


async def test_a_broken_list_is_refused_until_seen_three_times(pool: db.Database) -> None:
    clock = Clock()
    source = FakeSource()
    source.answer = listed(lambda at: [make_offer(name, at) for name in ("a", "b", "c", "d")])
    async with client_for(empty_reply) as client:
        refresher = Refresher(pool, [source], client, clock=clock)
        await refresher.refresh("test")
        store = OfferStore(pool)
        source.answer = listed(lambda at: [make_offer("a", at)])

        refused: list[RefreshResult] = []
        for _ in range(2):
            clock.advance(timedelta(hours=1))
            refused.append(await refresher.refresh("test"))

        clock.advance(timedelta(hours=1))
        third = await refresher.refresh("test")
        assert third.ok and third.gone == 0
        state = await store.state("test")
        assert state is not None and state.offer_count == 4
        missed = await pool.fetch("SELECT id, missed, gone_at FROM core.offers ORDER BY id")
        assert [(r["id"], r["missed"], r["gone_at"]) for r in missed] == [
            ("a", 0, None),
            ("b", 1, None),
            ("c", 1, None),
            ("d", 1, None),
        ]

        clock.advance(timedelta(hours=1))
        fourth = await refresher.refresh("test")

    assert [[r.ok, r.error] for r in refused] == [
        [False, refused[0].error],
        [False, refused[1].error],
    ]
    assert all("lost more than half" in (r.error or "") for r in refused)
    assert await pool.fetchval("SELECT count(*) FROM core.offer_changes") == 3
    assert fourth.ok and fourth.gone == 3
    assert {o.id for o in await store.present("test")} == {"a"}


async def test_a_failed_reading_changes_nothing(pool: db.Database) -> None:
    clock = Clock()
    source = FakeSource()
    source.answer = listed(lambda at: [make_offer("a", at), make_offer("b", at)])
    replies: list[httpx.Response | Exception] = [
        httpx.Response(200, content=b"{}"),
        httpx.Response(500, text="down"),
        httpx.Response(200, content=b'{"data": ['),
        httpx.Response(200, content=b"\xff\xfe"),
        httpx.Response(200, content=b'{"data": [NaN]}'),
        httpx.Response(200, content=("[" * 3000 + "]" * 3000).encode()),
        httpx.ConnectError("no route"),
        httpx.Response(200, content=b"{}"),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        item = replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    async with client_for(handler) as client:
        refresher = Refresher(pool, [source], client, clock=clock)
        await refresher.refresh("test")
        store = OfferStore(pool)
        before = await pool.fetch(
            "SELECT id, offer::text AS offer, content_hash, first_seen, last_seen, missed,"
            " gone_at FROM core.offers ORDER BY id"
        )
        first_success = clock.now
        failures = 0
        for expected in (
            "status 500",
            "not valid JSON",
            "not valid UTF-8",
            "not a finite number",
            "nested too deeply",
            "could not be reached",
        ):
            clock.advance(timedelta(hours=1))
            result = await refresher.refresh("test")
            failures += 1
            assert not result.ok
            assert expected in (result.error or "")
            state = await store.state("test")
            assert state is not None
            assert state.last_success == first_success
            assert state.last_error == result.error
            assert state.failures == failures
            assert state.offer_count == 2
        source.answer = lambda reply, at: (_ for _ in ()).throw(ValueError("missing name"))
        clock.advance(timedelta(hours=1))
        result = await refresher.refresh("test")
        failures += 1
        assert not result.ok and "missing name" in (result.error or "")
        state = await store.state("test")
        assert state is not None
        assert (state.failures, state.offer_count) == (failures, 2)
        assert state.last_error == result.error
        after = await pool.fetch(
            "SELECT id, offer::text AS offer, content_hash, first_seen, last_seen, missed,"
            " gone_at FROM core.offers ORDER BY id"
        )

    assert [tuple(row) for row in after] == [tuple(row) for row in before]
    assert await pool.fetchval("SELECT count(*) FROM core.offer_changes") == 0


async def test_a_reply_larger_than_32_mb_is_refused(pool: db.Database) -> None:
    assert MAX_BYTES == 32 * 1024 * 1024
    clock = Clock()
    source = FakeSource()
    source.answer = listed(lambda at: [make_offer("a", at)])
    chunks = MAX_BYTES // (1024 * 1024) + 1

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=Chunks(1024 * 1024, chunks))

    async with client_for(handler) as client:
        refresher = Refresher(pool, [source], client, clock=clock)
        result = await refresher.refresh("test")

    assert not result.ok
    assert "larger than 32 MB" in (result.error or "")
    assert await pool.fetchval("SELECT count(*) FROM core.offers") == 0
    assert await pool.fetchval("SELECT count(*) FROM core.offer_changes") == 0
    state = await OfferStore(pool).state("test")
    assert state is not None and state.failures == 1 and state.offer_count == 0


async def test_redirects_to_another_host_are_refused(pool: db.Database) -> None:
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        return httpx.Response(302, headers={"location": "https://other.test/models"})

    source = FakeSource()
    source.answer = listed(lambda at: [make_offer("a", at)])
    async with client_for(handler) as client:
        refresher = Refresher(pool, [source], client, clock=Clock())
        result = await refresher.refresh("test")

    assert not result.ok and "another host" in (result.error or "")
    assert asked == ["https://offers.test/models"]
    assert await pool.fetchval("SELECT count(*) FROM core.offers") == 0


async def test_a_redirect_on_the_same_host_is_followed() -> None:
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        if str(request.url) == "https://offers.test/models":
            return httpx.Response(301, headers={"location": "/v2/models"})
        return httpx.Response(200, content=b'{"data": [{"id": "a"}]}')

    async with client_for(handler) as client:
        reply = await download(client, "https://offers.test/models")

    assert asked == ["https://offers.test/models", "https://offers.test/v2/models"]
    assert reply == {"data": [{"id": "a"}]}


async def test_only_https_is_fetched() -> None:
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        return httpx.Response(200, json={})

    async with client_for(handler) as client:
        with pytest.raises(FetchError, match="https://"):
            await download(client, "http://offers.test/models")
    assert asked == []


async def test_a_slow_reply_times_out() -> None:
    assert TIMEOUT_S == 30.0

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=Sleepy(0.2))

    async with client_for(handler) as client:
        with pytest.raises(FetchError, match="took longer"):
            await download(client, "https://offers.test/models", timeout_s=0.05)


# --- At once, a button, a crash, and no lock during the download --------------------------


async def test_two_refreshers_at_once_make_one_request(pool: db.Database) -> None:
    clock = Clock()
    started = asyncio.Event()
    release = asyncio.Event()
    requests = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        return httpx.Response(200, stream=Blocked(started, release))

    first_source = FakeSource()
    first_source.answer = listed(lambda at: [make_offer("a", at)])
    second_source = FakeSource()
    second_source.answer = listed(lambda at: [make_offer("a", at)])
    async with client_for(handler) as client:
        first = Refresher(pool, [first_source], client, clock=clock, random_fraction=lambda: 0.5)
        second = Refresher(pool, [second_source], client, clock=clock, random_fraction=lambda: 0.5)
        one = asyncio.create_task(first.refresh("test"))
        await started.wait()
        two = asyncio.create_task(second.refresh("test"))
        await asyncio.sleep(0.05)
        assert not two.done()
        release.set()
        result_one, result_two = await asyncio.gather(one, two)

    assert requests == 1
    assert first_source.calls + second_source.calls == 1
    assert result_one == result_two
    assert result_one.ok and result_one.offers == 1


async def test_a_second_button_press_within_a_minute_returns_the_last_result(
    pool: db.Database,
) -> None:
    clock = Clock()
    requests = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        return httpx.Response(200, json={"data": []})

    source = FakeSource()
    source.answer = listed(lambda at: [make_offer("a", at)])
    async with client_for(handler) as client:
        refresher = Refresher(pool, [source], client, clock=clock)
        first = await refresher.refresh("test")
        clock.advance(timedelta(seconds=30))
        second = await refresher.refresh("test")
        clock.advance(timedelta(seconds=31))
        third = await refresher.refresh("test")

    assert first == second
    assert third.at == first.at + timedelta(seconds=61)
    assert requests == 2
    assert source.calls == 2


async def test_a_crash_during_a_reading_is_taken_over_later(pool: db.Database) -> None:
    clock = Clock()
    requests = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        return httpx.Response(200, json={"data": []})

    source = FakeSource()

    def crash(reply: object, at: datetime) -> Reading:
        raise asyncio.CancelledError

    source.answer = crash
    async with client_for(handler) as client:
        refresher = Refresher(pool, [source], client, clock=clock)
        with pytest.raises(asyncio.CancelledError):
            await refresher.refresh("test")
        held = await pool.fetchrow(
            "SELECT last_try, lease_until, lease_token FROM core.offer_readings"
            " WHERE connection = 'test'"
        )
        assert held is not None
        assert held["last_try"] is None and held["lease_until"] is not None
        assert held["lease_token"] is not None
        assert await refresher.run_due() == []
        assert requests == 1

        source.answer = listed(lambda at: [make_offer("a", at)])
        clock.advance(timedelta(seconds=61))
        result = await refresher.refresh("test")

    assert result.ok and result.offers == 1
    assert requests == 2
    state = await OfferStore(pool).state("test")
    assert state is not None and state.last_success == clock.now


async def test_the_reading_row_is_not_locked_during_the_download(pool: db.Database) -> None:
    clock = Clock()
    started = asyncio.Event()
    release = asyncio.Event()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=Blocked(started, release))

    source = FakeSource()
    source.answer = listed(lambda at: [make_offer("a", at)])
    async with client_for(handler) as client:
        refresher = Refresher(pool, [source], client, clock=clock)
        task = asyncio.create_task(refresher.refresh("test"))
        await started.wait()
        async with pool.acquire() as conn, conn.transaction():
            row = await conn.fetchrow(
                "SELECT connection FROM core.offer_readings WHERE connection = $1"
                " FOR UPDATE NOWAIT",
                "test",
            )
        assert row is not None and row["connection"] == "test"
        release.set()
        result = await task

    assert result.ok


# --- When to read again --------------------------------------------------------------------


async def test_failures_wait_longer_up_to_six_hours(pool: db.Database) -> None:
    clock = Clock()
    source = FakeSource()
    source.answer = listed(lambda at: [make_offer("a", at)])
    fail = [True]

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500 if fail[0] else 200, json={"data": []})

    async with client_for(handler) as client:
        refresher = Refresher(pool, [source], client, clock=clock, random_fraction=lambda: 0.0)
        store = OfferStore(pool)
        waits = [
            timedelta(hours=1),
            timedelta(hours=2),
            timedelta(hours=4),
            timedelta(hours=6),
            timedelta(hours=6),
        ]
        for wait in waits:
            result = await refresher.refresh("test")
            assert not result.ok
            state = await store.state("test")
            assert state is not None and state.next_due is not None
            assert state.next_due - state.last_try == wait  # type: ignore[operator]
            clock.now = state.next_due
        fail[0] = False
        result = await refresher.refresh("test")

    assert result.ok
    state = await store.state("test")
    assert state is not None and state.failures == 0 and state.last_error is None
    assert state.next_due - state.last_try == timedelta(minutes=54)  # type: ignore[operator]


async def test_run_due_reads_only_due_connections(pool: db.Database) -> None:
    clock = Clock()
    requests = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        return httpx.Response(200, json={"data": []})

    one = FakeSource("one", "https://one.test/models")
    one.answer = listed(lambda at: [make_offer("a", at, connection="one")])
    two = FakeSource("two", "https://two.test/models")
    two.answer = listed(lambda at: [make_offer("b", at, connection="two")])
    async with client_for(handler) as client:
        refresher = Refresher(pool, [one, two], client, clock=clock, random_fraction=lambda: 0.0)
        first = await refresher.run_due()
        assert [r.connection for r in first] == ["one", "two"]
        assert requests == 2

        clock.advance(timedelta(minutes=30))
        assert await refresher.run_due() == []
        assert requests == 2

        clock.advance(timedelta(minutes=24))
        later = await pool.fetchval("SELECT now() + interval '1 hour'")
        await pool.execute(
            "UPDATE core.offer_readings SET next_due = $1 WHERE connection = 'two'", later
        )
        due = await refresher.run_due()

    assert [r.connection for r in due] == ["one"]
    assert requests == 3


# --- Reads for the app ---------------------------------------------------------------------


async def test_store_reads_for_the_app(pool: db.Database) -> None:
    clock = Clock()
    source = FakeSource()
    source.answer = listed(lambda at: [make_offer(name, at) for name in ("a", "b", "c")])
    async with client_for(empty_reply) as client:
        refresher = Refresher(pool, [source], client, clock=clock, random_fraction=lambda: 0.5)
        await refresher.refresh("test")
        clock.advance(timedelta(hours=1))
        source.answer = listed(
            lambda at: [
                make_offer("a", at, name="A changed"),
                make_offer("b", at),
                make_offer("c", at),
                make_offer("d", at),
            ]
        )
        result = await refresher.refresh("test")

    store = OfferStore(pool)
    present = await store.present("test")
    assert [o.id for o in present] == ["a", "b", "c", "d"]
    found = await store.one("test", "a")
    assert found is not None and found.name == "A changed"
    assert await store.one("test", "missing") is None
    newest = await store.changes(limit=1)
    assert len(newest) == 1 and newest[0].offer_id == "d"
    both = await store.changes("test", limit=10)
    assert [(c.offer_id, c.what) for c in both] == [("d", "new"), ("a", "changed")]
    [state] = await store.readings()
    assert state.connection == "test"
    assert state.offer_count == 4 and state.last_error is None
    assert state.last_result == result


# --- Real saved replies --------------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(EXCERPTS))
async def test_real_replies_parse_with_exact_decimals(name: str) -> None:
    raw = EXCERPTS[name].encode("utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=raw)

    async with client_for(handler) as client:
        reply = await download(client, "https://offers.test/models")

    no_floats(reply)
    assert isinstance(reply, dict)
    if name == "requesty":
        data = reply["data"]
        assert data[0]["input_price"] == Decimal("0.000000042")
        assert data[1]["discount_percentage"] == 51
        assert data[2]["pricing"][1]["input_price"] == Decimal("0.000002")
    elif name == "deepinfra":
        data = reply["data"]
        assert data[0]["metadata"]["pricing"]["input_seconds"] == Decimal("0.0000075")
        assert data[1]["metadata"]["pricing"]["input_seconds"] == Decimal(
            "0.0000033300000000000003"
        )
        assert data[2]["metadata"]["pricing"]["per_image_unit"] == Decimal("0.015")
    elif name == "zen":
        data = reply["data"]
        assert data[0]["cost"]["text"]["input"]["price"] == 0
        assert data[1]["cost"]["audio"]["input"]["price"] == Decimal("0.05")
    elif name == "opencode-go":
        data = reply["data"]
        assert data[0]["cost"]["text"]["input"]["price"] == Decimal("0.1")
        assert data[2]["cost"]["text"]["input"]["price"] == 0
    elif name == "openrouter":
        data = reply["data"]
        assert data[0]["pricing"]["prompt"] == "0.0000015"
        assert data[1]["pricing"]["prompt"] == "-1"
        assert data[2]["benchmarks"]["artificial_analysis"]["intelligence_index"] == 65
    elif name == "vercel":
        data = reply["data"]
        assert data[0]["type"] == "language" and data[0]["kind"] == "router"
        assert data[1]["type"] == "evaluation"
        assert data[3]["deprecated_at"] == 1798675200000
        assert data[4]["video_capabilities"]["generate_audio"] is True
    elif name == "models-dev":
        assert reply["anthropic"]["models"]["claude-haiku-5-5"]["cost"]["input"] == Decimal("0.1")
        assert reply["openai"]["models"]["gpt-6-astra-healthcare"]["cost"]["input"] == 10
        assert reply["opencode-go"]["models"]["minimax-m3.1-flash"]["cost"]["output"] == Decimal(
            "0.6"
        )
        assert "ibm-granite/granite-4.2-8b" in reply["openrouter"]["models"]


async def test_a_real_openrouter_excerpt_round_trips_through_the_store(pool: db.Database) -> None:
    clock = Clock()
    source = FakeSource("openrouter", "https://openrouter.ai/api/v1/models")

    def read(reply: object, at: datetime) -> Reading:
        assert isinstance(reply, dict)
        data = reply["data"]
        assert isinstance(data, list)
        offers: list[Offer] = []
        for entry in data:
            assert isinstance(entry, dict)
            pricing = entry["pricing"]
            assert isinstance(pricing, dict)
            prompt = pricing["prompt"]
            assert isinstance(prompt, str)
            prices: tuple[Price, ...] = ()
            if prompt != "-1":
                prices = (Price(what="input", usd=Decimal(prompt) * 1_000_000),)
            offers.append(
                make_offer(
                    entry["id"],
                    at,
                    connection="openrouter",
                    name=entry["name"],
                    prices=prices,
                )
            )
        return Reading(tuple(offers))

    source.answer = read

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=OPENROUTER_EXCERPT.encode("utf-8"))

    async with client_for(handler) as client:
        refresher = Refresher(pool, [source], client, clock=clock)
        result = await refresher.refresh("openrouter")

    assert result.ok and result.offers == 3 and result.new == 0
    found = {offer.id: offer for offer in await OfferStore(pool).present("openrouter")}
    assert found["anthropic/claude-opus-5.6"].prices[0].usd == Decimal("4")
    assert found["~unbiased/pareto-latest"].prices == ()
    assert found["~google/gemini-helium-latest"].prices[0].usd == Decimal("1.5")
