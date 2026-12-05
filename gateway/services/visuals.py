"""NVIDIA image generation and advisory visual review for completed video jobs."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import math
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
from fastapi import HTTPException

from gateway import main as m
from gateway.visual_specialists import run_ffmpeg

REVIEW_FRAMES = 5
logger = logging.getLogger("cockpit.visuals")
PROVIDER_LABELS = {"nvidia": "NVIDIA", "openrouter": "OpenRouter", "moonshot": "Moonshot/Kimi"}
VIDEO_POLL_SECONDS = 10
VIDEO_TIMEOUT_SECONDS = 600
MAX_VIDEO_BYTES = 200 * 1024 * 1024


def thumbnail_path(job_id: str) -> Path:
    try:
        safe_id = str(UUID(job_id))
    except ValueError:
        safe_id = hashlib.sha256(job_id.encode("utf-8")).hexdigest()
    return m.DATA_DIR / "thumbnails" / f"{safe_id}.jpg"


def set_thumbnail_state(job_id: str, state: str, error: str | None = None) -> None:
    with m.database() as db:
        db.execute("UPDATE video_jobs SET thumbnail_state=?, thumbnail_error=? WHERE id=?", (state, error, job_id))


async def thumbnail_scene(subject: str, title: str | None, script: str) -> str:
    """One English sentence describing the cover, written from what the video is actually about (the
    image model ignores raw Portuguese titles). Empty when the LLM is unavailable: the thumbnail then
    falls back to the plain title instead of failing."""
    try:
        text = await m.llm_chat(
            "Você cria a capa (thumbnail) de um vídeo do YouTube.\n"
            f"Tema: {subject}\nTítulo: {title or subject}\nRoteiro (início): {script[:1500]}\n"
            "Descreva em INGLÊS, em uma única frase de até 40 palavras, UMA cena de capa que represente o assunto "
            "(sujeito principal, ação ou emoção, enquadramento), sem texto, letras nem logotipos. Responda apenas a frase."
        )
    except Exception as exc:
        logger.warning("Cena da thumbnail indisponível, usando o título: %s", getattr(exc, "detail", exc))
        return ""
    return re.sub(r"\s+", " ", text).strip(" \"'")[:300]


_render_locks: dict[str, asyncio.Lock] = {}


def _render_lock(job_id: str) -> asyncio.Lock:
    # One lock per job, created on first use; a manual click and the automatic run on the same
    # job must never write thumbnail_path() at the same time (last write wins on disk).
    lock = _render_locks.get(job_id)
    if lock is None:
        lock = _render_locks[job_id] = asyncio.Lock()
    return lock


async def render_thumbnail(job_id: str, channel_id: str | None = None, idea: str = "") -> None:
    """Writes runtime/thumbnails/<job>.jpg. Shared by the manual button and the automatic run at completion;
    serialized per job so a manual click during an automatic render waits instead of racing it."""
    async with _render_lock(job_id):
        with m.database() as db:
            job = m.job_row_or_404(db, job_id)
            target_ids = {row["channel_id"] for row in db.execute(
                "SELECT channel_id FROM publications WHERE job_id=? AND platform='youtube' AND channel_id IS NOT NULL", (job_id,)
            )}
            channel_id = channel_id or next(iter(target_ids), None)
            if channel_id and channel_id not in target_ids:
                raise HTTPException(status_code=409, detail="Escolha um canal do YouTube associado a este vídeo.")
            channel = m.channel_row_or_404(db, channel_id) if channel_id else None
            metadata = db.execute("SELECT value_json FROM job_metadata WHERE job_id=?", (job_id,)).fetchone()
        title = json.loads(metadata["value_json"]).get("title") if metadata else None
        standing = str(channel["thumbnail_prompt"] or "") if channel else ""
        visual_style = str(channel["visual_style"] or "") if channel else ""
        # Capped well under generate_image's prompt limit so the channel's own (up to ~2000-char)
        # rules can never crowd out the scene appended after them.
        head = " ".join(part for part in (standing, f"Visual style: {visual_style}." if visual_style else "") if part)[:1000]
        if idea:
            body = idea
        else:
            scene = await thumbnail_scene(job["subject"], title, job["script"] or "")
            wording = "bold clear composition, cinematic lighting, no text or letters"
            body = f"{wording}: {scene}" if scene else f"YouTube thumbnail, {wording}, about: {title or job['subject']}"
        prompt = f"{head} {body}".strip()
        image = await m.generate_image(prompt, 1344, 768)
        path = thumbnail_path(job_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f"{path.stem}.{uuid4().hex}.tmp")
        try:
            temporary.write_bytes(image)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def recover_abandoned_thumbnails() -> None:
    """A thumbnail left 'generating' when the gateway last stopped has no task still rendering it (the
    in-memory claim and lock do not survive a restart); clear it at startup so auto_thumbnail can claim
    it again and the UI stops reporting a render that is not actually running."""
    with m.database() as db:
        db.execute("UPDATE video_jobs SET thumbnail_state='' WHERE thumbnail_state='generating'")


async def auto_thumbnail(job_id: str) -> None:
    """Runs once per video, right after it completes. A failure (e.g. the image provider down) is
    recorded and never retried by itself: the Thumbnail tab shows it and offers the manual button."""
    with m.database() as db:
        claimed = db.execute(
            "UPDATE video_jobs SET thumbnail_state='generating', thumbnail_error=NULL WHERE id=? AND thumbnail_state=''",
            (job_id,),
        ).rowcount
    if claimed != 1:  # another reconcile got here first
        return
    try:
        await render_thumbnail(job_id)
        set_thumbnail_state(job_id, "done")
    except Exception as exc:
        logger.warning("Thumbnail automática do trabalho %s falhou: %s", job_id, getattr(exc, "detail", exc))
        set_thumbnail_state(job_id, "failed", str(getattr(exc, "detail", exc))[:500])


async def generate_image(prompt: str, width: int, height: int) -> bytes:
    """Uses the Imagem function's provider and model."""
    provider, _, key, model = m.function_config("image")
    label = PROVIDER_LABELS.get(provider, provider)
    if not key or not model:
        raise HTTPException(status_code=409, detail=f"Configure a chave {label} e o modelo da função Imagem em Configurações para gerar imagens.")
    if provider == "openrouter":
        return await _openrouter_image(key, model, prompt, width, height)
    schnell = model.endswith("flux.1-schnell")
    try:
        async with httpx.AsyncClient(verify=m.SSL_CONTEXT, timeout=httpx.Timeout(30, read=120)) as client:
            response = await m.send_with_retry(
                client, "POST", f"{m.NVIDIA_GENAI_BASE_URL}/{model}",
                headers={"Authorization": f"Bearer {key}"},
                json={"prompt": prompt[:8000], "width": width, "height": height, "steps": 4 if schnell else 30, "cfg_scale": 0 if schnell else 3.5},
            )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail=f"NVIDIA indisponível: {exc}") from exc
    if response.status_code >= 400:
        raise HTTPException(status_code=502, detail=f"NVIDIA respondeu com erro {response.status_code}.")
    try:
        artifact = response.json()["artifacts"][0]
        if artifact.get("finishReason") != "SUCCESS":
            raise HTTPException(status_code=502, detail=f"A NVIDIA recusou a imagem: {artifact.get('finishReason')}.")
        image = base64.b64decode(artifact["base64"], validate=True)
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise HTTPException(status_code=502, detail="A NVIDIA devolveu uma imagem inválida.") from exc
    if not image or len(image) > 20 * 1024 * 1024:
        raise HTTPException(status_code=502, detail="A NVIDIA devolveu uma imagem vazia ou acima de 20 MB.")
    return image


def _aspect(width: int, height: int) -> str:
    return "9:16" if height > width else "16:9" if width > height else "1:1"


async def _openrouter_image(key: str, model: str, prompt: str, width: int, height: int) -> bytes:
    body = {"model": model, "prompt": prompt[:8000], "aspect_ratio": _aspect(width, height), "response_format": "b64_json"}
    try:
        async with httpx.AsyncClient(verify=m.SSL_CONTEXT, timeout=httpx.Timeout(30, read=180)) as client:
            response = await m.send_with_retry(client, "POST", f"{m.OPENROUTER_BASE_URL}/images", headers={"Authorization": f"Bearer {key}"}, json=body)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail=f"OpenRouter indisponível: {exc}") from exc
    if response.status_code >= 400:
        raise HTTPException(status_code=502, detail=f"OpenRouter respondeu com erro {response.status_code} ao gerar a imagem.")
    try:
        image = base64.b64decode(response.json()["data"][0]["b64_json"], validate=True)
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise HTTPException(status_code=502, detail="O OpenRouter devolveu uma imagem inválida.") from exc
    if not image or len(image) > 20 * 1024 * 1024:
        raise HTTPException(status_code=502, detail="O OpenRouter devolveu uma imagem vazia ou acima de 20 MB.")
    return image


def _closest(options: list[Any] | None, wanted: Any) -> Any:
    return min(options, key=lambda option: abs(float(option) - float(wanted))) if options else wanted


async def generate_video(prompt: str, seconds: float, aspect: str) -> bytes:
    """Uses the Vídeo function's model on OpenRouter: submit, poll until done, download the MP4."""
    provider, _, key, model = m.function_config("video")
    if provider != "openrouter" or not key or not model:
        raise HTTPException(status_code=409, detail=m.ai_source_missing_detail("ai_video"))
    headers = {"Authorization": f"Bearer {key}"}
    try:
        async with httpx.AsyncClient(verify=m.SSL_CONTEXT, timeout=httpx.Timeout(30, read=300)) as client:
            spec: dict[str, Any] = {}
            catalog = await client.get(f"{m.OPENROUTER_BASE_URL}/videos/models")
            if catalog.status_code == 200:
                spec = next((item for item in catalog.json().get("data", []) if isinstance(item, dict) and item.get("id") == model), {})
            body: dict[str, Any] = {"model": model, "prompt": prompt[:4000],
                                    "duration": int(_closest(spec.get("supported_durations"), max(1, round(seconds))))}
            if aspect in (spec.get("supported_aspect_ratios") or [aspect]):
                body["aspect_ratio"] = aspect
            resolutions = spec.get("supported_resolutions") or ["720p"]
            body["resolution"] = "720p" if "720p" in resolutions else resolutions[0]
            submitted = await client.post(f"{m.OPENROUTER_BASE_URL}/videos", headers=headers, json=body)
            if submitted.status_code >= 400:
                raise HTTPException(status_code=502, detail=f"OpenRouter recusou o vídeo (erro {submitted.status_code}).")
            job_id = str(submitted.json()["id"])
            waited = 0
            while True:
                status = await client.get(f"{m.OPENROUTER_BASE_URL}/videos/{job_id}", headers=headers)
                state = str(status.json().get("status") or "") if status.status_code == 200 else ""
                if state == "completed":
                    break
                if state in {"failed", "cancelled", "expired"}:
                    error = str(status.json().get("error") or state)[:200]
                    raise HTTPException(status_code=502, detail=f"O OpenRouter não gerou o vídeo: {error}.")
                if waited >= VIDEO_TIMEOUT_SECONDS:
                    raise HTTPException(status_code=504, detail=f"O OpenRouter não terminou o vídeo em {VIDEO_TIMEOUT_SECONDS // 60} minutos.")
                await asyncio.sleep(VIDEO_POLL_SECONDS)
                waited += VIDEO_POLL_SECONDS
            content = await client.get(f"{m.OPENROUTER_BASE_URL}/videos/{job_id}/content", params={"index": 0}, headers=headers)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail=f"OpenRouter indisponível: {exc}") from exc
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(status_code=502, detail="O OpenRouter devolveu uma resposta de vídeo inválida.") from exc
    if content.status_code >= 400 or not content.content or len(content.content) > MAX_VIDEO_BYTES:
        raise HTTPException(status_code=502, detail="O OpenRouter não entregou o arquivo do vídeo.")
    return content.content


async def ai_image_materials(subject: str, script: str, format: str, clip_seconds: float, voice_rate: float, visual_style: str,
                             video: bool = False) -> tuple[list[dict[str, Any]], int]:
    """One generated scene per script chunk, uploaded to Turbo as local material: an image from the
    Imagem function, or with video=True a clip from the Vídeo function."""
    seconds = m.narration_seconds(script, voice_rate)
    count = max(1, min(math.ceil(seconds / max(clip_seconds, 1)), m.MAX_VISUAL_TERMS))
    clip = max(1, math.ceil(seconds / count))
    chunks = m.split_script(script, count) or [subject]
    numbered = "\n".join(f"{index + 1}. {chunk}" for index, chunk in enumerate(chunks))
    result = await m.llm_json_object(
        f"Tema: {subject}\nTrechos da narração, em ordem:\n{numbered}\n"
        "Defina estilo visual único em inglês e uma cena concreta em inglês para cada trecho. "
        "Sem texto, letras ou marcas na imagem. "
        + (f"Estilo obrigatório do canal: {visual_style[:1000]}. " if visual_style else "")
        + f'Responda JSON: {{"style":"...","scenes":[...]}}, com exatamente {len(chunks)} cenas na mesma ordem.',
        label="as cenas das imagens de IA",
    )
    style = str(result.get("style") or "cinematic digital illustration, rich colors")[:500]
    raw_scenes = result.get("scenes")
    if not isinstance(raw_scenes, list) or len(raw_scenes) != len(chunks) or any(not isinstance(scene, str) or not scene.strip() for scene in raw_scenes):
        raise HTTPException(status_code=502, detail="A IA não devolveu cenas válidas para as imagens.")
    scenes = [scene.strip()[:1000] for scene in raw_scenes]
    width, height = (768, 1344) if format == "short" else (1344, 768)
    batch_id = uuid4().hex
    # Video clips are slow and billed per second: fewer at a time and no automatic retry.
    semaphore = asyncio.Semaphore(2 if video else 4)

    async def render(index: int, scene: str) -> str | None:
        async with semaphore:
            for _ in range(1 if video else 2):
                try:
                    prompt = f"{style}. {scene}. No text, no letters."
                    if video:
                        data, name, mime = await generate_video(prompt, clip, _aspect(width, height)), f"{batch_id}-{index:03}.mp4", "video/mp4"
                    else:
                        data, name, mime = await generate_image(prompt, width, height), f"{batch_id}-{index:03}.jpg", "image/jpeg"
                    response = await m.turbo_request("POST", "/api/v1/video_materials", files={"file": (name, data, mime)})
                    file = m.unwrap(response.json())
                    if isinstance(file, dict) and file.get("file"):
                        return str(file["file"])
                except (HTTPException, ValueError, TypeError) as exc:
                    m.logger.warning("%s de IA %s falhou: %s", "Vídeo" if video else "Imagem", index, getattr(exc, "detail", type(exc).__name__))
            return None

    files = await asyncio.gather(*(render(index, scene) for index, scene in enumerate(scenes)))
    good = [index for index, item in enumerate(files) if item]
    if not good:
        nothing = "Nenhum vídeo pôde ser gerado" if video else "Nenhuma imagem pôde ser gerada"
        raise HTTPException(status_code=502, detail=f"{nothing}. Tente de novo ou escolha filmagens de banco.")
    filled = [files[index] or files[min(good, key=lambda candidate: abs(candidate - index))] for index in range(len(files))]
    return ([{"provider": "local", "url": item, "duration": clip} for item in filled], clip)


async def vision_chat(content: list[dict[str, Any]]) -> str:
    """The Visão function's model; before that function is chosen, the old NVIDIA vision model."""
    if m.config_value("vision_provider"):
        provider, base_url, key, model = m.function_config("vision")
    else:
        provider, base_url, key, model = "nvidia", m.NVIDIA_BASE_URL, m.config_value("nvidia_api_key"), m.config_value("nvidia_vision_model") or m.NVIDIA_DEFAULT_VISION_MODEL
    label = PROVIDER_LABELS.get(provider, provider)
    if not key or not model:
        raise HTTPException(status_code=409, detail=f"Configure a chave {label} e o modelo da função Visão em Configurações para revisar imagens.")
    body: dict[str, Any] = {"model": model, "messages": [{"role": "user", "content": content}], "max_tokens": 2048}
    if provider == "nvidia":
        body["chat_template_kwargs"] = {"enable_thinking": False}
    try:
        async with httpx.AsyncClient(verify=m.SSL_CONTEXT, timeout=httpx.Timeout(30, read=180)) as client:
            response = await m.send_with_retry(client, "POST", f"{base_url}/chat/completions", headers={"Authorization": f"Bearer {key}"}, json=body)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail=f"{label} indisponível para revisão visual.") from exc
    if response.status_code >= 400:
        raise HTTPException(status_code=502, detail=f"{label} respondeu com erro {response.status_code}.")
    try:
        return str(response.json()["choices"][0]["message"].get("content") or "")
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise HTTPException(status_code=502, detail=f"O {label} devolveu uma resposta inválida.") from exc


def _extract_frames(video_path: Path, duration: float, folder: Path) -> list[Path]:
    frames = []
    for index in range(REVIEW_FRAMES):
        frame = folder / f"frame-{index}.jpg"
        timestamp = duration * (index + 1) / (REVIEW_FRAMES + 1)
        try:
            result = run_ffmpeg(
                ["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{timestamp:.2f}", "-i", str(video_path), "-frames:v", "1", "-vf", "scale=512:-2", "-y", str(frame)],
                timeout=60, check=False,
            )
        except subprocess.SubprocessError as exc:
            # A timeout/missing-binary means ffmpeg itself is broken for this run, not just this
            # timestamp: stop instead of paying the same timeout again for every remaining frame.
            logger.warning("ffmpeg falhou ao extrair quadro %d de %s: %s", index, video_path, exc)
            break
        if result.returncode == 0 and frame.is_file() and frame.stat().st_size:
            frames.append(frame)
    return frames


async def review_job(job_id: str) -> dict[str, Any]:
    # Only the legacy path (Visão not chosen) is NVIDIA-only; vision_chat checks the chosen provider's key.
    if not m.config_value("vision_provider") and not m.config_value("nvidia_api_key"):
        raise HTTPException(status_code=409, detail="Configure a chave NVIDIA em Configurações para revisar imagens.")
    with m.database() as db:
        job = m.job_row_or_404(db, job_id)
        artifact = db.execute("SELECT * FROM artifacts WHERE job_id=? AND kind='video' ORDER BY created_at LIMIT 1", (job_id,)).fetchone()
    if job["state"] not in m.METADATA_STATES or not artifact:
        raise HTTPException(status_code=409, detail="A revisão visual exige um vídeo concluído.")
    turbo = json.loads(job["turbo_payload_json"])
    script = str(job["script"] or turbo.get("video_script") or "")
    duration = max(1, float(turbo.get("audio_duration") or m.narration_seconds(script)))
    with tempfile.TemporaryDirectory() as folder:
        temp = Path(folder)
        video = temp / "video.mp4"
        await m.download_turbo_file(artifact["remote_path"], video)
        frames = await asyncio.to_thread(_extract_frames, video, duration, temp)
        if not frames:
            raise HTTPException(status_code=502, detail="Não foi possível extrair imagens do vídeo para revisão.")
        chunks = m.split_script(script, len(frames)) if script.strip() else []
        content: list[dict[str, Any]] = [{"type": "text", "text": 'Compare cada quadro ao trecho narrado e responda apenas JSON: {"frames":[{"index":0,"matches":true,"reason":"..."}],"summary":"..."}.'}]
        for index, frame in enumerate(frames):
            content.extend([
                {"type": "text", "text": f"Quadro {index}; narração: {chunks[index]}" if index < len(chunks) else f"Quadro {index}"},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{base64.b64encode(frame.read_bytes()).decode('ascii')}"}},
            ])
        parsed = m.parse_json_object(await vision_chat(content))
    normalized = []
    for item in parsed.get("frames", []):
        if isinstance(item, dict) and isinstance(item.get("index"), int) and 0 <= item["index"] < len(frames):
            normalized.append({"index": item["index"], "matches": bool(item.get("matches")), "reason": str(item.get("reason") or "")[:300]})
    value = {"frames": normalized, "summary": str(parsed.get("summary") or "")[:1000]}
    with m.database() as db:
        db.execute("INSERT INTO job_reviews(job_id,value_json,created_at) VALUES (?,?,?) ON CONFLICT(job_id) DO UPDATE SET value_json=excluded.value_json,created_at=excluded.created_at", (job_id, json.dumps(value), m.now()))
        return m.row_as_job(m.job_row_or_404(db, job_id), db)
