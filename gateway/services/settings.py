"""Generation defaults, provider config and LLM plumbing."""
from __future__ import annotations

import json
import re
from typing import Any, AsyncIterator, Literal
import httpx
from fastapi import FastAPI, HTTPException, Request, Response

from gateway import main as m


def default_generation_settings() -> dict[str, Any]:
    """Base compartilhada com Pexels como origem padrão; os perfis podem escolher NVIDIA."""
    return {
        "video_language": "pt-BR",
        "video_aspect": "9:16",
        "video_source": "pexels",
        # Cockpit-only (never sent to Turbo): when the mixed sources call the AI, and the cost cap.
        "ai_mix_rule": "fallback",
        "ai_mix_ratio": 30,
        "ai_video_max_scenes": 20,
        "voice_name": "pt-BR-FranciscaNeural",
        "voice_rate": 1.0,
        "voice_volume": 1.0,
        "video_clip_speed": 1.0,
        "subtitle_enabled": True,
        "subtitle_provider": "edge",
        "stroke_width": 1.5,
        "bgm_type": "",
        "bgm_volume": 0.2,
        "video_transition_mode": "",
        "video_count": 1,
        "video_clip_duration": 5,
        "video_concat_mode": "script",
        "paragraph_number": 5,
        "font_size": 56,
        "text_fore_color": "#FFFFFF",
        "stroke_color": "#000000",
    }


def settings_key(format: str | None) -> str:
    return f"generation-defaults:{format}" if format else "generation-defaults"


def _toml_escape(value: str) -> str:
    # A newline would end the TOML string and leave config.toml unreadable for Turbo.
    if re.search(r"[\x00-\x1f\x7f]", value):
        raise HTTPException(status_code=422, detail="Chaves e nomes não podem ter quebra de linha nem caracteres de controle.")
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _toml_set(text: str, key: str, rendered_value: str) -> str:
    line = f"{key} = {rendered_value}"
    pattern = re.compile(rf"^{re.escape(key)}\s*=.*$", re.MULTILINE)
    return pattern.sub(line, text, count=1) if pattern.search(text) else text.rstrip("\n") + "\n" + line + "\n"


async def detect_moonshot_region(client: httpx.AsyncClient, api_key: str) -> str | None:
    """Moonshot/Kimi keys are platform-specific: a key from the China platform
    (platform.kimi.com) only works against api.moonshot.cn, a Global-platform key
    (platform.kimi.ai) only against api.moonshot.ai. Turbo defaults to the China
    endpoint when moonshot_base_url is blank, so a Global key looks "wrong" unless
    we detect it and point moonshot_base_url there ourselves."""
    for region, base_url in m.MOONSHOT_ENDPOINTS.items():
        try:
            response = await client.get(f"{base_url}/models", headers={"Authorization": f"Bearer {api_key}"})
        except httpx.HTTPError:
            continue
        if response.status_code == 200:
            return region
    return None


def nvidia_model_or_422(model: str) -> str:
    # Once this process has read NVIDIA's live catalog, only its models are accepted. Worker
    # processes never fetch it, so there a well-formed id saved by the API is trusted.
    live = {item["id"] for item in m._nvidia_catalog_cache.get("value", {}).get("models", []) if item.get("available")}
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,199}", model or "") or (live and model not in live):
        raise HTTPException(status_code=422, detail="Escolha um dos modelos NVIDIA disponíveis no Cockpit.")
    return model


async def nvidia_model_catalog() -> dict[str, Any]:
    """Asks NVIDIA on every call and returns only the models it lists right now, so a model the
    provider retires disappears at once. Never exposes NVIDIA credentials."""
    config_path = m.DATA_DIR / "moneyprinter" / "config.toml"
    config = config_path.read_text(encoding="utf-8") if config_path.exists() else ""
    key = m._config_string(config, "nvidia_api_key")
    selected = m._config_string(config, "nvidia_text_model") or m.NVIDIA_DEFAULT_TEXT_MODEL
    checked_at = m.now()
    available_ids: list[str] = []
    catalog_status = "unavailable"
    try:
        # /v1/models answers without a key, so the full provider catalog shows even before setup.
        async with httpx.AsyncClient(verify=m.SSL_CONTEXT, timeout=httpx.Timeout(10)) as client:
            response = await client.get(f"{m.NVIDIA_BASE_URL}/models", headers={"Authorization": f"Bearer {key}"} if key else {})
        if response.status_code == 200:
            data = response.json().get("data", [])
            available_ids = sorted({str(item.get("id")) for item in data if isinstance(item, dict) and item.get("id")})
            catalog_status = "available"
        elif response.status_code in {401, 403}:
            catalog_status = "unauthorized"
    except (httpx.HTTPError, ValueError, TypeError):
        # Deliberately do not put transport/provider details into a browser response.
        catalog_status = "unavailable"

    curated = {model["id"]: model for model in m.NVIDIA_MODELS}
    # The ones the Cockpit has tuned come first, with their descriptions; the rest keep the provider's names.
    ordered = [model_id for model_id in curated if model_id in available_ids] + [model_id for model_id in available_ids if model_id not in curated]
    models = [{**curated[model_id], "capabilities": dict(curated[model_id]["capabilities"]), "available": True} if model_id in curated
              else {"id": model_id, "label": model_id.split("/")[-1], "provider": model_id.split("/")[0], "description": "", "capabilities": {}, "available": True}
              for model_id in ordered]
    value = {"models": models, "catalog_status": catalog_status, "checked_at": checked_at}
    if catalog_status == "available":
        # Last good list, used by nvidia_model_or_422 to accept only models the provider still offers.
        m._nvidia_catalog_cache.clear()
        m._nvidia_catalog_cache["value"] = value
    return {**value, "selected_model": selected, "selected_available": selected in available_ids}


def _openrouter_price(pricing: Any) -> float | None:
    """Input plus output price in US$ per million tokens; None when OpenRouter gives no fixed price."""
    try:
        prompt, completion = float(pricing["prompt"]), float(pricing["completion"])
    except (TypeError, KeyError, ValueError):
        return None
    return None if prompt < 0 or completion < 0 else round((prompt + completion) * 1_000_000, 2)


OPENROUTER_CATALOG_PATHS ={"text": "/models", "vision": "/models", "image": "/images/models", "video": "/videos/models"}


async def openrouter_model_catalog(function: str = "text") -> dict[str, Any]:
    """Asks OpenRouter on every call and returns only the models that serve `function`, so retired
    models disappear at once. The catalogs are public, so lists show even before a key is saved."""
    selected = m.function_model(function, "openrouter")
    models: list[dict[str, Any]] = []
    catalog_status = "unavailable"
    try:
        async with httpx.AsyncClient(verify=m.SSL_CONTEXT, timeout=httpx.Timeout(15)) as client:
            response = await client.get(f"{m.OPENROUTER_BASE_URL}{OPENROUTER_CATALOG_PATHS[function]}")
        if response.status_code == 200:
            for item in response.json().get("data", []):
                if not isinstance(item, dict) or not item.get("id"):
                    continue
                architecture = item.get("architecture") or {}
                takes_image = "image" in (architecture.get("input_modalities") or [])
                if function in {"text", "vision"} and "text" not in (architecture.get("output_modalities") or ["text"]):
                    continue
                if function == "vision" and not takes_image:
                    continue
                model_id = str(item["id"])
                price = _openrouter_price(item.get("pricing"))
                label = str(item.get("name") or model_id)
                if price is not None:
                    label += " · grátis" if price == 0 else f" · US$ {price:.2f}/M tokens"
                entry = {"id": model_id, "label": label, "provider": model_id.split("/")[0],
                         "description": str(item.get("description") or "")[:240], "price_per_million": price,
                         "capabilities": {"text": function in {"text", "vision"}, "image": takes_image}, "available": True}
                if function == "video":
                    entry.update({key: item.get(key) for key in ("supported_durations", "supported_aspect_ratios", "supported_resolutions")})
                models.append(entry)
            # The free router first, then free models, then the cheapest; unpriced ones last.
            models.sort(key=lambda model: (model["id"] != m.OPENROUTER_DEFAULT_TEXT_MODEL, model["price_per_million"] is None,
                                           model["price_per_million"] or 0, model["label"].lower()))
            catalog_status = "available"
    except (httpx.HTTPError, ValueError, TypeError, AttributeError):
        catalog_status = "unavailable"
    value = {"models": models, "catalog_status": catalog_status, "checked_at": m.now()}
    if catalog_status == "available":
        m._openrouter_catalog_cache[function] = value
    return {**value, "selected_model": selected, "selected_available": any(model["id"] == selected for model in models)}


def openrouter_model_or_422(model: str, function: str = "text") -> dict[str, Any]:
    """Accepts only a model OpenRouter listed for `function` on the last check; returns its catalog entry."""
    listed = {item["id"]: item for item in m._openrouter_catalog_cache.get(function, {}).get("models", [])}
    if not re.fullmatch(r"[A-Za-z0-9~][A-Za-z0-9._:/~-]{0,199}", model or "") or (listed and model not in listed):
        raise HTTPException(status_code=422, detail="Escolha um dos modelos disponíveis no OpenRouter para esta função.")
    return listed.get(model) or {"id": model, "capabilities": {}}


async def model_catalog(provider: str, function: str) -> dict[str, Any]:
    if provider == "openrouter":
        return await openrouter_model_catalog(function)
    if provider == "nvidia" and function in {"text", "vision"}:
        catalog = await nvidia_model_catalog()
        if function == "text":
            return catalog
        models = [model for model in catalog["models"] if model["capabilities"].get("image")]
        selected = m.function_model("vision", "nvidia")
        m._nvidia_vision_ids.clear()
        m._nvidia_vision_ids.update(model["id"] for model in models)
        return {**catalog, "models": models, "selected_model": selected, "selected_available": any(model["id"] == selected for model in models)}
    if provider == "nvidia" and function == "image":
        # shortcut: NVIDIA's genai image endpoint has no catalog, so only the FLUX model the Cockpit is tuned for is offered; list more when NVIDIA publishes one.
        model = {"id": m.NVIDIA_DEFAULT_IMAGE_MODEL, "label": "FLUX.1 Schnell", "provider": "black-forest-labs",
                 "description": "Imagem rápida pela NVIDIA.", "capabilities": {"image": True}, "available": True}
        return {"models": [model], "catalog_status": "available", "checked_at": m.now(),
                "selected_model": m.function_model("image", "nvidia"), "selected_available": m.function_model("image", "nvidia") == model["id"]}
    raise HTTPException(status_code=422, detail="Este provedor não oferece modelos para esta função.")


def function_model_or_422(provider: str, function: str, model: str) -> dict[str, Any]:
    if provider == "openrouter":
        return openrouter_model_or_422(model, function)
    if provider == "nvidia" and function == "vision":
        if m._nvidia_vision_ids and model not in m._nvidia_vision_ids:
            raise HTTPException(status_code=422, detail="Escolha um modelo NVIDIA que aceite imagens.")
        return {"id": m.nvidia_model_or_422(model)}
    if provider == "nvidia" and function == "image" and model == m.NVIDIA_DEFAULT_IMAGE_MODEL:
        return {"id": model}
    raise HTTPException(status_code=422, detail="Este provedor não oferece esse modelo para esta função.")


def function_model(function: str, provider: str) -> str:
    """The model `function` uses on `provider` ('' when the function runs on another provider)."""
    if function == "text":
        return m.config_value(f"{provider}_text_model") or {"nvidia": m.NVIDIA_DEFAULT_TEXT_MODEL, "openrouter": m.OPENROUTER_DEFAULT_TEXT_MODEL}.get(provider, "")
    active, _, _, model = function_config(function)
    return model if active == provider else ""


AI_SOURCES = {"ai_images": "image", "ai_video": "video"}
# Stock first, with the AI function filling the scenes chosen by ai_mix_rule.
MIXED_SOURCES = {"mixed_images": "image", "mixed_video": "video"}
# fallback: AI only where the banks bring nothing approved; agent: the text model also picks scenes stock can't show;
# ratio: a fixed share of scenes. The fallback applies in all three.
AI_MIX_RULES = ("fallback", "agent", "ratio")


def ai_source_ready(source: str) -> bool:
    """Whether a source that generates scenes (AI or mixed) has a provider key and a model."""
    _, _, key, model = function_config({**AI_SOURCES, **MIXED_SOURCES}[source])
    return bool(key and model)


def ai_source_missing_detail(source: str) -> str:
    return ("Escolha o provedor e o modelo de Imagem em Configurações e configure a chave dele para gerar imagens de IA."
            if {**AI_SOURCES, **MIXED_SOURCES}.get(source) == "image" else
            "Escolha o provedor e o modelo de Vídeo em Configurações e configure a chave dele para gerar vídeos de IA.")


def function_config(function: str) -> tuple[str, str, str, str]:
    """(provider, base_url, key, model) for one function. The only place that decides which model
    each function uses. Text keeps its own setting; an unset function falls back to how the app
    behaved before functions existed (vision = text model, image = NVIDIA FLUX, video = none)."""
    if function == "text":
        return m.llm_config()
    provider = m.config_value(f"{function}_provider")
    model = m.config_value(f"{function}_model")
    if not provider:
        if function == "vision":
            return m.llm_config()
        if function == "image":
            provider, model = "nvidia", m.config_value("nvidia_image_model") or m.NVIDIA_DEFAULT_IMAGE_MODEL
        else:
            return "", "", "", ""
    defaults = {("vision", "nvidia"): m.NVIDIA_DEFAULT_VISION_MODEL, ("vision", "openrouter"): m.OPENROUTER_DEFAULT_TEXT_MODEL,
                ("image", "nvidia"): m.NVIDIA_DEFAULT_IMAGE_MODEL}
    base_url = {"nvidia": m.NVIDIA_BASE_URL, "openrouter": m.OPENROUTER_BASE_URL}.get(provider, "")
    return provider, base_url, m.config_value(f"{provider}_api_key"), model or defaults.get((function, provider), "")


async def moonshot_model_catalog() -> dict[str, Any]:
    """Lists models from the configured Moonshot/Kimi endpoint when a key exists."""
    key, base_url, selected = m.moonshot_config()
    catalog_status = "not_configured" if not key else "unavailable"
    models: list[dict[str, Any]] = []
    checked_at = m.now()
    if key:
        try:
            async with httpx.AsyncClient(verify=m.SSL_CONTEXT, timeout=httpx.Timeout(10)) as client:
                response = await client.get(f"{base_url}/models", headers={"Authorization": f"Bearer {key}"})
            if response.status_code == 200:
                data = response.json().get("data", [])
                ids = [str(item.get("id")) for item in data if isinstance(item, dict) and item.get("id")]
                if selected and selected not in ids:
                    ids.insert(0, selected)
                models = [{"id": mid, "label": mid, "provider": "Moonshot", "description": "", "capabilities": {"text": True}, "available": True} for mid in ids]
                catalog_status = "available"
            elif response.status_code in {401, 403}:
                catalog_status = "unauthorized"
        except (httpx.HTTPError, ValueError, TypeError):
            catalog_status = "unavailable"
    if selected and not any(model["id"] == selected for model in models):
        models.insert(0, {"id": selected, "label": selected, "provider": "Moonshot", "description": "", "capabilities": {"text": True}, "available": None})
    return {"models": models, "catalog_status": catalog_status, "checked_at": checked_at, "selected_model": selected, "base_url": base_url}


def nvidia_chat_body(
    model: str,
    prompt: str,
    task: Literal["json", "outline", "script", "test"] = "json",
    *,
    max_tokens: int | None = None,
    fast_script: bool = False,
) -> dict[str, Any]:
    """Chat body for any routed NVIDIA model; known ids get tuned params."""
    model = m.nvidia_model_or_422(model)
    body: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens if max_tokens is not None else m.NVIDIA_TASK_TOKEN_LIMITS[task],
        "stream": False,
    }
    if model == "moonshotai/kimi-k3.1-pro":
        body.update({"temperature": 1, "reasoning_effort": "medium" if fast_script else "max"})
    elif model == "minimaxai/minimax-m3.1-flash":
        # Always thinks unless told not to; left alone it burns the whole max_tokens budget on hidden
        # reasoning and returns no content for quick JSON decisions. "none" skips thinking entirely.
        body.update({"reasoning_effort": "none" if task == "json" else "low"})
    elif model in {"z-ai/glm-5.3", "z-ai/glm-5.3-flash"}:
        # GLM can't disable thinking (no "none"); defaults to "max" effort and, left alone,
        # burns the whole max_tokens budget reasoning on longer tasks like a script.
        body.update({"temperature": 0.5, "top_p": 1, "reasoning_effort": "low"})
    elif model == "nvidia/nemotron-3.5-lightning-30b-a3b":
        body.update({"temperature": 1, "top_p": 0.95, "chat_template_kwargs": {"enable_thinking": True},
                     "reasoning_budget": body["max_tokens"]})
    elif model == "meta/muse-glimmer-30b":
        body.update({"temperature": 1, "top_p": 0.95})
    elif model == "google/diffusiongemma-26b-a4b-it":
        # Structured outputs (visual terms, metadata and outlines) need the
        # final JSON within a bounded response.  DiffusionGemma can spend that
        # entire budget in private thinking, leaving content=null and causing a
        # misleading 502.  Keep thinking for narration, where it improves the
        # prose, but turn it off for JSON contracts.
        body.update({"temperature": 1, "top_p": 0.95,
                     "chat_template_kwargs": {"enable_thinking": task != "json"}})
    else:
        # ponytail: generic OpenAI-compatible defaults; per-model tuning if a profile fails in prod
        body.update({"temperature": 0.7})
    return body


def _config_string(text: str, key: str) -> str:
    match = re.search(rf'^{key}\s*=\s*"([^"]*)"', text, re.MULTILINE)
    return match.group(1) if match else ""


def config_value(key: str) -> str:
    config = m.DATA_DIR / "moneyprinter" / "config.toml"
    text = config.read_text(encoding="utf-8") if config.exists() else ""
    return m._config_string(text, key)


def moonshot_config() -> tuple[str, str, str]:
    # Blank base_url means the China endpoint, same default Turbo applies.
    # Global (api.moonshot.ai) dropped moonshot-v1-*; kimi-k3.1-pro is on both catalogs we see.
    base_url = (m.config_value("moonshot_base_url") or m.MOONSHOT_ENDPOINTS["china"]).rstrip("/")
    return m.config_value("moonshot_api_key"), base_url, m.config_value("moonshot_model_name") or "kimi-k3.1-pro"


def _text_provider_config(provider: str) -> tuple[str, str, str, str]:
    if provider == "nvidia":
        return "nvidia", m.NVIDIA_BASE_URL, m.config_value("nvidia_api_key"), m.config_value("nvidia_text_model") or m.NVIDIA_DEFAULT_TEXT_MODEL
    if provider == "openrouter":
        key = m.config_value("openrouter_api_key")
        # NVIDIA NIM keys (nvapi-…) look like secrets but OpenRouter always 401s them.
        if key.startswith("nvapi-"):
            key = ""
        return "openrouter", m.OPENROUTER_BASE_URL, key, m.config_value("openrouter_text_model") or m.OPENROUTER_DEFAULT_TEXT_MODEL
    key, base_url, model = m.moonshot_config()
    return "moonshot", base_url, key, model


def text_provider_status() -> tuple[str, str]:
    """(chosen, in use): the Texto provider picked in Configurações, and the one actually used -
    the first provider with a key when the chosen one has none."""
    chosen = m.config_value("cockpit_llm_provider") or "moonshot"
    for provider in (chosen, "openrouter", "nvidia", "moonshot"):
        if _text_provider_config(provider)[2]:
            return chosen, provider
    return chosen, chosen


def text_provider_failover_chain(primary: str) -> list[str]:
    """Primary first, then other text providers that already have a key (429 / outage escape hatch)."""
    order = [primary, "moonshot", "nvidia", "openrouter"]
    seen: set[str] = set()
    chain: list[str] = []
    for provider in order:
        if provider in seen:
            continue
        seen.add(provider)
        if _text_provider_config(provider)[2]:
            chain.append(provider)
    return chain or [primary]


PROVIDER_NAMES = {"moonshot": "Kimi (Moonshot)", "nvidia": "NVIDIA", "openrouter": "OpenRouter"}


def app_status_summary() -> dict[str, Any]:
    """What the assistant may say about the app's setup: provider and model per function, which
    keys exist and which AI scene sources are ready. Never includes a key."""
    chosen, used = text_provider_status()
    summary: dict[str, Any] = {"texto": {"provedor": PROVIDER_NAMES.get(used, used), "modelo": llm_config()[3], "tem_chave": bool(llm_config()[2])}}
    if chosen != used:
        summary["texto"]["observacao"] = f"{PROVIDER_NAMES.get(chosen, chosen)} foi escolhido, mas não tem chave"
    for function, name in (("vision", "visao"), ("image", "imagem"), ("video", "video")):
        provider, _, key, model = function_config(function)
        explicit = bool(m.config_value(f"{function}_provider")) or function == "image"
        summary[name] = ({"provedor": PROVIDER_NAMES.get(provider, provider), "modelo": model, "tem_chave": bool(key)} if explicit and provider
                         else {"provedor": "mesmo do texto" if function == "vision" else "desativado"})
    summary["chaves"] = {PROVIDER_NAMES[provider]: bool(_text_provider_config(provider)[2]) for provider in PROVIDER_NAMES}
    summary["origens_ia_prontas"] = {"imagens": ai_source_ready("ai_images"), "videos": ai_source_ready("ai_video")}
    return summary


def llm_config() -> tuple[str, str, str, str]:
    """Which provider/base_url/key/model backs the gateway's own text calls (scripts, metadata,
    strategy, chat). Automatic generation hands Turbo a finished script, so this covers it too."""
    return _text_provider_config(text_provider_status()[1])


def llm_task(prompt: str, json_mode: bool) -> Literal["json", "outline", "script"]:
    """Keep existing call sites stable while enforcing task-sized output limits."""
    if "Planeje um vídeo de YouTube" in prompt:
        return "outline"
    if "Escreva a narração da seção" in prompt:
        return "script"
    return "json" if json_mode else "script"


OPENROUTER_REASONING_HEADROOM = 4096


def _thought_without_answer(response: httpx.Response) -> bool:
    try:
        choice = response.json()["choices"][0]
        return not choice["message"].get("content") and choice.get("finish_reason") == "length"
    except (ValueError, KeyError, IndexError, TypeError):
        return False


async def llm_chat(
    prompt: str,
    json_mode: bool = False,
    *,
    task: Literal["json", "outline", "script", "test"] | None = None,
    max_tokens: int | None = None,
    fast_script: bool = False,
) -> str:
    primary_cfg = m.llm_config()
    primary = primary_cfg[0]
    chain = text_provider_failover_chain(primary)
    # Prefer llm_config() for the primary row so patches/tests (and the chosen keyed
    # provider from text_provider_status) stay authoritative over a fresh settings read.
    configs = {provider: _text_provider_config(provider) for provider in chain}
    configs[primary] = primary_cfg
    if not any(cfg[2] for cfg in configs.values()):
        label = {"moonshot": "Moonshot/Kimi", "nvidia": "NVIDIA", "openrouter": "OpenRouter"}[primary]
        raise HTTPException(status_code=409, detail=f"Configure a chave {label} em Configurações.")
    rate_limited: list[str] = []
    last_error: HTTPException | None = None
    for index, provider_id in enumerate(chain):
        provider, base_url, key, model = configs[provider_id]
        label = {"moonshot": "Moonshot/Kimi", "nvidia": "NVIDIA", "openrouter": "OpenRouter"}[provider]
        if not key:
            continue
        body: dict[str, Any] = {"model": model, "messages": [{"role": "user", "content": prompt}]}
        # response_format support varies across NIM models; the prompts already ask for plain JSON
        # and parse_json_object() tolerates prose or a code fence around it.
        if json_mode and provider == "moonshot":
            body["response_format"] = {"type": "json_object"}
        if provider == "nvidia":
            body = m.nvidia_chat_body(model, prompt, task or m.llm_task(prompt, json_mode), max_tokens=max_tokens, fast_script=fast_script)
        elif max_tokens is not None:
            body["max_tokens"] = max_tokens
        if provider == "openrouter":
            # Reasoning tokens count against max_tokens, so auto-routed reasoning models could spend
            # the whole answer budget thinking. Keep thinking short and leave it headroom; only used tokens are billed.
            body["reasoning"] = {"effort": "low"}
            if max_tokens is not None:
                body["max_tokens"] = max_tokens + OPENROUTER_REASONING_HEADROOM
        read_timeout = m.NVIDIA_GENERATION_READ_TIMEOUT_SECONDS if provider == "nvidia" else 180
        # When another keyed provider can take over, do not burn send_with_retry's 429
        # loops on the same free OpenRouter model — fail over instead.
        provider_retries = 0 if index + 1 < len(chain) else 2
        try:
            async with httpx.AsyncClient(verify=m.SSL_CONTEXT, timeout=httpx.Timeout(30, read=read_timeout)) as client:
                response = await m.send_with_retry(
                    client, "POST", f"{base_url}/chat/completions", retries=provider_retries,
                    headers={"Authorization": f"Bearer {key}"}, json=body,
                )
                if provider == "openrouter" and "max_tokens" in body and _thought_without_answer(response):
                    # Routed models differ in how much they think; one retry with a much larger budget.
                    body["max_tokens"] += OPENROUTER_REASONING_HEADROOM * 3
                    response = await m.send_with_retry(
                        client, "POST", f"{base_url}/chat/completions", retries=provider_retries,
                        headers={"Authorization": f"Bearer {key}"}, json=body,
                    )
        except httpx.ReadTimeout as exc:
            if provider == "nvidia":
                last_error = HTTPException(
                    status_code=504,
                    detail=(
                        "A NVIDIA não concluiu esta etapa do roteiro em 5 minutos. "
                        "A conexão básica está disponível; tente novamente ou escolha "
                        "GLM 5.3 Flash em Configurações para roteiros mais rápidos."
                    ),
                )
                last_error.__cause__ = exc
                if index + 1 < len(chain):
                    continue
                raise last_error from exc
            raise HTTPException(status_code=504, detail=f"{label} demorou demais para responder.") from exc
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=503, detail=f"{label} indisponível: {exc}") from exc
        if response.status_code >= 400:
            # Auth / missing model / rate limit / upstream blip — try the next keyed provider.
            if response.status_code == 429:
                rate_limited.append(label)
            last_error = HTTPException(status_code=502, detail=f"{label} respondeu com erro {response.status_code}.")
            if index + 1 < len(chain):
                continue
            if rate_limited:
                break
            raise last_error
        try:
            choice = response.json()["choices"][0]
            message = choice["message"]
            # NVIDIA reasoning models may send their private chain-of-thought in a
            # separate field.  The Cockpit keeps only the final content for scripts
            # and metadata; reasoning is intentionally neither persisted nor shown.
            content = message.get("content")
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise HTTPException(status_code=502, detail=f"O {label} devolveu uma resposta inesperada") from exc
        if not content and choice.get("finish_reason") == "length":
            # Same model rarely helps; another provider in the chain might.
            last_error = HTTPException(
                status_code=502,
                detail=f"O modelo {model} ({label}) gastou todo o limite de resposta raciocinando e não escreveu a resposta. "
                       "Escolha um modelo mais rápido para a função Texto em Configurações.",
            )
            if index + 1 < len(chain):
                continue
            raise last_error
        return str(content) if content is not None else ""
    if rate_limited:
        names = ", ".join(rate_limited)
        raise HTTPException(
            status_code=502,
            detail=(
                f"{names} atingiram o limite de requisições (429). "
                "Aguarde um minuto ou escolha outro provedor de Texto em Configurações."
            ),
        )
    if last_error is not None:
        raise last_error
    label = {"moonshot": "Moonshot/Kimi", "nvidia": "NVIDIA", "openrouter": "OpenRouter"}[primary]
    raise HTTPException(status_code=409, detail=f"Configure a chave {label} em Configurações.")


def parse_json_object(content: str) -> dict[str, Any]:
    """Find a complete JSON object even when the model adds prose or code fences."""
    decoder = json.JSONDecoder()
    for match in re.finditer(r"\{", content or ""):
        try:
            parsed, _ = decoder.raw_decode(content, match.start())
        except ValueError:
            continue
        if isinstance(parsed, dict):
            return parsed
    raise HTTPException(status_code=502, detail="A IA não devolveu JSON válido")


async def llm_json_object(
    prompt: str,
    *,
    task: Literal["json", "outline", "script", "test"] = "json",
    max_tokens: int | None = None,
    fast_script: bool = False,
    label: str = "esta etapa",
) -> dict[str, Any]:
    """Retry malformed structured output with the selected provider and model."""
    for attempt in range(3):
        retry_prompt = prompt
        if attempt:
            retry_prompt += (
                "\nA resposta anterior veio vazia ou com JSON inválido. "
                "Responda somente com um objeto JSON completo, sem markdown, comentários ou texto adicional."
            )
        content = await m.llm_chat(
            retry_prompt, json_mode=True, task=task,
            max_tokens=(max_tokens or m.NVIDIA_TASK_TOKEN_LIMITS[task]) + attempt * 512,
            fast_script=fast_script,
        )
        try:
            return m.parse_json_object(content)
        except HTTPException as exc:
            if exc.detail != "A IA não devolveu JSON válido":
                raise
    raise HTTPException(
        status_code=502,
        detail=f"A IA não devolveu JSON válido para {label} após 3 tentativas. Repita este canal ou escolha outro modelo no provedor configurado.",
    )
