"""Natural-language assistant chat route."""
from __future__ import annotations

import hashlib
import json
import os
from typing import Any, AsyncIterator, Literal
from uuid import UUID, uuid4
from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, ValidationError
from gateway.growth.api import store as growth_store
from gateway.growth.api import OpportunityScoreRequest, PlanningWorkflowRequest, YPPGoalRequest
from gateway.growth.api import evaluate_goal, score_opportunity, start_planning_workflow
from gateway.growth.store import GrowthStoreUnavailable

from gateway import main as m

router = APIRouter()
PLAN_PREFIX = "Plano do vídeo:"
FORMAT_LABELS = {"short": "Short (vertical)", "long": "vídeo longo (horizontal)"}
SOURCE_LABELS = {"": "padrão do canal ou das Configurações", "stock": "banco de filmagens (Pexels, Pixabay, Coverr)",
                 "ai_images": "imagens geradas por IA", "ai_video": "vídeos gerados por IA",
                 "mixed_images": "banco de filmagens + imagens de IA", "mixed_video": "banco de filmagens + vídeos de IA"}
MIX_RULE_LABELS = {"fallback": "IA só nas cenas que o banco não cobrir", "agent": "IA nas cenas que o agente escolher",
                   "ratio": "IA numa proporção fixa das cenas, definida em Configurações"}
SHORT_SECONDS = {60: 4, 75: 5, 90: 6}  # paragraph_number that gives each Short length
LONG_MINUTES = {5, 8, 10, 15}
NO_CHANNEL_WORDS = {"sem canal", "biblioteca", "nenhum", "nenhum canal", "local"}


def _number(value: Any) -> int | None:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _video_options(format: str, args: dict[str, Any]) -> tuple[dict[str, Any], str, str] | dict[str, Any]:
    """Turns chat args into generation settings: (settings, source label, duration label), or a reply."""
    source = str(args.get("source") or "").strip().lower()
    if source not in SOURCE_LABELS:
        return {"action": "clarify", "message": "As cenas vêm do banco de filmagens, de imagens geradas por IA ou de vídeos gerados por IA?"}
    if (source in m.AI_SOURCES or source in m.MIXED_SOURCES) and not m.ai_source_ready(source):
        return {"action": "settings_needed", "message": m.ai_source_missing_detail(source)}
    settings: dict[str, Any] = {"video_source": source} if source else {}
    label = SOURCE_LABELS[source]
    rule = str(args.get("ai_rule") or "").strip().lower()
    if rule and rule not in MIX_RULE_LABELS:
        return {"action": "clarify", "message": "A IA entra só nas cenas que o banco não cobrir, nas cenas que o agente escolher ou numa proporção fixa?"}
    if rule and source in m.MIXED_SOURCES:  # the rule only matters when stock and AI share the video
        settings["ai_mix_rule"] = rule
        label += f" ({MIX_RULE_LABELS[rule]})"
    if format == "short":
        seconds = _number(args.get("seconds")) or 75
        if seconds not in SHORT_SECONDS:
            return {"action": "clarify", "message": "O Short pode ter 60, 75 ou 90 segundos. Qual prefere?"}
        settings["paragraph_number"] = SHORT_SECONDS[seconds]
        duration = f"{seconds} s"
    else:
        minutes = _number(args.get("minutes")) or 8
        if minutes not in LONG_MINUTES:
            return {"action": "clarify", "message": "O vídeo longo pode ter 5, 8, 10 ou 15 minutos. Qual prefere?"}
        settings["target_minutes"] = minutes
        duration = f"{minutes} min"
    return settings, label, duration


def _channel_choices(channels: list[dict[str, Any]]) -> list[str]:
    """Quick replies for "which channel?": the connected channels, plus the Library.
    A name shared by two channels carries the id, which the model sends back as args.channel_id."""
    connected = [item for item in channels if item.get("status") == "connected" and item.get("name")]
    names = [str(item["name"]).casefold() for item in connected]
    return [str(item["name"]) if names.count(str(item["name"]).casefold()) == 1 else f"{item['name']} (id {item['id']})"
            for item in connected] + ["Sem canal"]


async def _video_action(action: str, input: Any, channel: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    format = str(args.get("format") or "").strip().lower()
    subject = str(args.get("subject") or "").strip()[:500]
    if format not in FORMAT_LABELS:
        return {"action": "clarify", "message": "Quer um Short (vertical) ou um vídeo longo (horizontal)?"}
    if not subject:
        return {"action": "clarify", "message": "Qual é o tema do vídeo?"}
    options = _video_options(format, args)
    if isinstance(options, dict):
        return options
    settings, source_label, duration = options
    local = channel.get("platform") == "local"
    destination = "Biblioteca (sem canal; fica guardado, sem publicar)" if local else channel.get("name")
    last_assistant = next((item.content for item in reversed(input.messages) if item.role == "assistant"), "")
    # Server-side guard: in plan mode the LLM cannot skip the plan step.
    if action == "video_plan" or (input.mode == "plan" and not last_assistant.startswith(PLAN_PREFIX)):
        return {"action": "video_plan", "data": {"channel_id": channel["id"], "format": format, "subject": subject, "settings": settings}, "message": (
            f"{PLAN_PREFIX}\n- Destino: {destination}\n- Formato: {FORMAT_LABELS[format]}, {duration}\n"
            f"- Cenas: {source_label}\n- Tema: {subject}\n\n"
            "Posso colocar na fila? Responda “pode fazer” ou diga o que mudar."
        )}
    if channel.get("status") != "connected":
        return {"action": "clarify", "message": "O canal não está conectado. Reconecte em Canais."}
    from gateway.auto_generation import AutoGenerationInput, create_auto_batch
    # The plan is part of the key: a resent turn reuses its batch, a differently planned one is a new video.
    history = json.dumps([[[item.role, item.content] for item in input.messages], format, channel["id"], subject, settings],
                         ensure_ascii=False, sort_keys=True)
    request_id = hashlib.sha256(history.encode("utf-8")).hexdigest()[:32]
    try:
        project = m.get_or_create_project(m.PROJECT_NAMES[format], str(channel.get("language") or "pt-BR"))
        batch = await run_in_threadpool(create_auto_batch, project["id"], AutoGenerationInput(
            format=format, channel_ids=[channel["id"]], subject=subject, client_request_id=request_id, settings=settings,
        ))
    except HTTPException as exc:
        return {"action": "clarify", "message": str(exc.detail)}
    return {"action": "create_video", "data": {"batch_id": batch["batch_id"]}, "message": (
        f"Vídeo na fila: {FORMAT_LABELS[format]} de {duration} sobre “{subject}”, com {source_label}, para {destination}. "
        "Acompanhe o andamento aqui. Ele passa pela revisão normal; nada é publicado pelo chat."
    )}


def _settings_status_message() -> str:
    status = m.app_status_summary()
    names = {"texto": "Texto", "visao": "Visão", "imagem": "Imagem", "video": "Vídeo"}
    lines = []
    for key, label in names.items():
        item = status[key]
        if "modelo" in item:
            line = f"- {label}: {item['provedor']} · {item['modelo']}" + ("" if item.get("tem_chave") else " (sem chave)")
        else:
            line = f"- {label}: {item['provedor']}"
        if item.get("observacao"):
            line += f" — {item['observacao']}"
        lines.append(line)
    keys = ", ".join(f"{name} {'✓' if ok else '✗'}" for name, ok in status["chaves"].items())
    ready = status["origens_ia_prontas"]
    missing = [label for label, ok in (("imagens de IA", ready["imagens"]), ("vídeos de IA", ready["videos"])) if not ok]
    return ("Configuração atual dos modelos:\n" + "\n".join(lines) + f"\n\nChaves: {keys}."
            + (f"\nPara usar {' e '.join(missing)}, escolha o provedor e o modelo da função em Configurações." if missing else ""))


def _save_message(conversation_id: str, role: str, content: str, meta: dict[str, Any]) -> None:
    timestamp = m.now()
    with m.database() as db:
        if role == "user":
            # A message starts the conversation, or brings an archived one back to the list.
            title = " ".join(content.split())
            db.execute("INSERT OR IGNORE INTO chat_conversations(id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
                       (conversation_id, title[:60] + ("…" if len(title) > 60 else ""), timestamp, timestamp))
            db.execute("UPDATE chat_conversations SET archived_at=NULL WHERE id=?", (conversation_id,))
        elif not db.execute("SELECT 1 FROM chat_conversations WHERE id=?", (conversation_id,)).fetchone():
            return  # deleted while the reply was being written
        db.execute("INSERT INTO chat_messages(conversation_id, role, content, meta_json, created_at) VALUES (?, ?, ?, ?, ?)",
                   (conversation_id, role, content, json.dumps(meta, ensure_ascii=False), timestamp))
        db.execute("UPDATE chat_conversations SET updated_at=? WHERE id=?", (timestamp, conversation_id))


@router.post("/api/assistant/chat")
async def assistant_chat(input: m.AssistantChatInput) -> dict[str, Any]:
    conversation_id = str(input.conversation_id) if input.conversation_id else None
    if conversation_id and input.messages[-1].role == "user":
        _save_message(conversation_id, "user", input.messages[-1].content, {})
    try:
        result = await _assistant_reply(input)
    except HTTPException as exc:
        if conversation_id:  # the chat shows the same text, so a reopened conversation matches
            _save_message(conversation_id, "assistant", f"Não consegui concluir: {exc.detail}", {"error": True})
        raise
    chosen, used = m.text_provider_status()
    if chosen != used:
        result["notice"] = (f"Usando {m.PROVIDER_NAMES.get(used, used)} para o Texto, porque "
                            f"{m.PROVIDER_NAMES.get(chosen, chosen)} está escolhido mas não tem chave. Ajuste em Configurações.")
    if conversation_id:
        meta = {"action": result.get("action"), "notice": result.get("notice", ""), "choices": result.get("choices", [])}
        if result.get("action") == "create_video":
            meta["batch_id"] = (result.get("data") or {}).get("batch_id")
        _save_message(conversation_id, "assistant", result["message"], meta)
    return result


def _conversation_or_404(db: Any, conversation_id: UUID) -> dict[str, Any]:
    row = db.execute("SELECT id, title, created_at, updated_at, archived_at FROM chat_conversations WHERE id=?",
                     (str(conversation_id),)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Conversa não encontrada.")
    return dict(row)


@router.get("/api/assistant/conversations")
def list_conversations(archived: bool = False) -> list[dict[str, Any]]:
    with m.database() as db:
        return [dict(row) for row in db.execute(
            "SELECT id, title, created_at, updated_at, archived_at FROM chat_conversations "
            "WHERE (archived_at IS NOT NULL) = ? ORDER BY updated_at DESC LIMIT 200", (archived,))]


@router.get("/api/assistant/conversations/{conversation_id}")
def get_conversation(conversation_id: UUID) -> dict[str, Any]:
    with m.database() as db:
        conversation = _conversation_or_404(db, conversation_id)
        conversation["messages"] = [
            {"role": row["role"], "content": row["content"], **json.loads(row["meta_json"])}
            for row in db.execute("SELECT role, content, meta_json FROM chat_messages WHERE conversation_id=? ORDER BY id",
                                  (str(conversation_id),))
        ]
    return conversation


@router.patch("/api/assistant/conversations/{conversation_id}")
def patch_conversation(conversation_id: UUID, input: m.ConversationPatch) -> dict[str, Any]:
    with m.database() as db:
        _conversation_or_404(db, conversation_id)
        if input.title is not None:
            db.execute("UPDATE chat_conversations SET title=? WHERE id=?", (input.title.strip(), str(conversation_id)))
        if input.archived is not None:
            db.execute("UPDATE chat_conversations SET archived_at=? WHERE id=?",
                       (m.now() if input.archived else None, str(conversation_id)))
        return _conversation_or_404(db, conversation_id)


@router.delete("/api/assistant/conversations/{conversation_id}", status_code=204, response_model=None)
def delete_conversation(conversation_id: UUID) -> None:
    with m.database() as db:
        _conversation_or_404(db, conversation_id)
        db.execute("DELETE FROM chat_conversations WHERE id=?", (str(conversation_id),))


async def _assistant_reply(input: Any) -> dict[str, Any]:
    channels = m.list_channels()
    channel_context = [
        {key: channel.get(key) for key in ("id", "name", "platform", "niche", "language", "status")}
        for channel in channels
    ]
    transcript = [{"role": item.role, "content": item.content} for item in input.messages[-12:]]
    prompt = (
        "Você é a assistente conversacional do MoneyPrinter Cockpit. Responda em português brasileiro, "
        "de modo direto e natural. Entenda o histórico e escolha uma ação somente quando o usuário a pedir "
        "ou quando ela for necessária para responder. Nunca invente métricas do canal. "
        "Ações disponíveis: reply (conversa e explicações), clarify (perguntar os dados que faltam), "
        "growth_goal (calcular metas YPP), growth_score (pontuar uma oportunidade de tema), "
        "growth_plan (criar um plano durável; só quando pedido explicitamente), script_proposal "
        "(propor ângulo antes de escrever; use quando pedirem um roteiro e ainda não houver proposta confirmada), "
        "short_script (gerar um roteiro de Short somente depois que o usuário confirmar a proposta em args.proposal), "
        "channels (listar canais), "
        "jobs (listar trabalhos recentes), workflow_status (consultar um workflow) e system_status "
        "(verificar a saúde do sistema). Não publique nem aprove conteúdo. Planos ficam em revisão humana. "
        "Para growth_goal, forneça args.metrics com subscribers, subscriber_target, qualified_watch_hours, "
        "watch_hour_target, qualified_shorts_views, shorts_view_target, days_remaining e, se conhecido, "
        "average_view_duration_minutes. Se faltar algum dado obrigatório, escolha clarify sem adivinhar. "
        "Para growth_score, forneça topic e dimensions com 12 notas de 0 a 100: demand, audience_fit, "
        "historical_retention, subscriber_conversion, expected_avd, evergreen, trend_velocity, monetization, "
        "stock_availability, competition, production_cost e saturation. Se estimar notas com a IA, marque "
        "args.estimated=true. Para growth_plan, forneça topic, ypp_goal (mesmas métricas) e opportunity "
        "(as 12 notas); nunca defina publicação automática. Para script_proposal, forneça subject. "
        "Para short_script, forneça subject e proposal com o texto confirmado pelo usuário. "
        "Para workflow_status, forneça workflow_id. Para ações que dependem de canal, use o canal selecionado, "
        "um nome que corresponda exatamente à lista ou, se o usuário citar o id, args.channel_id. "
        "Para fazer um vídeo use video_plan (mostrar o plano sem criar nada) ou create_video (colocar o vídeo na fila), "
        "ambos com args.format (short ou long), args.subject e, quando o usuário disser, args.channel (nome do canal ou \"sem canal\"), "
        "args.source (stock, ai_images, ai_video, mixed_images ou mixed_video; mixed = banco de filmagens e IA no mesmo vídeo), "
        "args.ai_rule (só com mixed: fallback = IA só nas cenas que o banco não cobrir, agent = o agente escolhe as cenas difíceis "
        "para o banco, ratio = uma proporção fixa das cenas), args.seconds (Short: 60, 75 ou 90) e args.minutes (longo: 5, 8, 10 ou 15). "
        "Não pergunte origem, critério da IA nem duração se o usuário não falar deles: o padrão é o do canal e 75 s ou 8 min. "
        "Sem canais conectados, o vídeo vai para a Biblioteca, sem publicar. Se faltar formato ou tema, use clarify. "
        "Ao perguntar qual canal usar, use clarify com args.ask=\"channel\"; o chat mostra os canais como botões. "
        "No modo auto, use create_video assim que tiver formato e tema. No modo plan, use video_plan primeiro "
        "e create_video somente quando o usuário confirmar o último plano. "
        "Use settings_status quando perguntarem sobre modelos, provedores, chaves ou o que falta configurar. "
        "Responda perguntas sobre o app usando o estado abaixo; não invente configurações. "
        "Responda somente com um objeto JSON neste formato: "
        '{"action":"reply|clarify|growth_goal|growth_score|growth_plan|script_proposal|short_script|video_plan|create_video|settings_status|channels|jobs|workflow_status|system_status","message":"texto curto","args":{}}'
        + "\nModo: " + input.mode
        + "\nEstado do app: " + json.dumps(m.app_status_summary(), ensure_ascii=False)
        + "\nCanal selecionado: " + json.dumps(input.channel_id, ensure_ascii=False)
        + "\nCanais disponíveis: " + json.dumps(channel_context, ensure_ascii=False)
        + "\nHistórico: " + json.dumps(transcript, ensure_ascii=False)
    )
    decision = m.parse_json_object(await m.llm_chat(prompt, json_mode=True, task="json", max_tokens=1600))
    action = str(decision.get("action") or "reply")
    message = str(decision.get("message") or "").strip()
    args = decision.get("args") if isinstance(decision.get("args"), dict) else {}

    if action in {"reply", "clarify"}:
        result = {"action": action, "message": message or "Pode me contar um pouco mais sobre o que você precisa?"}
        if action == "clarify" and (args.get("ask") == "channel" or "canal" in message.casefold()):
            result["choices"] = _channel_choices(channels)
        return result
    if action == "settings_status":
        return {"action": action, "message": _settings_status_message(), "data": m.app_status_summary()}
    if action == "channels":
        if not channels:
            return {"action": action, "message": "Ainda não há canais cadastrados. Conecte um canal na área Canais."}
        lines = [f"- {item.get('name')} ({item.get('platform')}) · {item.get('status')}" for item in channels]
        return {"action": action, "message": "Seus canais cadastrados:\n" + "\n".join(lines), "data": channel_context}
    if action == "jobs":
        with m.database() as db:
            jobs = [dict(row) for row in db.execute(
                "SELECT id, subject, state, progress, created_at FROM video_jobs "
                "WHERE deleted_at IS NULL ORDER BY created_at DESC LIMIT 8"
            )]
        if not jobs:
            return {"action": action, "message": "Ainda não há vídeos em processamento ou no histórico."}
        lines = [f"- {item['subject']} · {item['state']} · {item['progress']}%" for item in jobs]
        return {"action": action, "message": "Trabalhos recentes:\n" + "\n".join(lines), "data": jobs}
    if action == "system_status":
        status = await m.health_status()
        return {"action": action, "message": (
            f"Estado do sistema: {status.get('status', 'indisponível')}. "
            f"Banco de dados: {'conectado' if status.get('database') else 'indisponível'}; "
            f"MoneyPrinter Turbo: {'conectado' if status.get('turbo') else 'indisponível'}. "
            f"Texto em uso: {m.PROVIDER_NAMES.get(m.text_provider_status()[1], '')} ({m.llm_config()[3]})."
        ), "data": status}
    if action == "workflow_status":
        try:
            workflow_id = UUID(str(args.get("workflow_id") or ""))
            workflow = growth_store.workflow(workflow_id)
        except (ValueError, GrowthStoreUnavailable) as exc:
            raise HTTPException(status_code=400 if isinstance(exc, ValueError) else 503, detail="Não foi possível consultar esse workflow.") from exc
        if not workflow:
            raise HTTPException(status_code=404, detail="Workflow não encontrado.")
        return {"action": action, "message": (
            f"Plano {workflow_id}: estado {workflow.get('state')} · etapa {workflow.get('current_step') or '—'}."
        ), "data": workflow}

    channel = m._assistant_channel(channels, input.channel_id, args)
    wants_library = str(args.get("channel") or "").strip().casefold() in NO_CHANNEL_WORDS
    if action in {"video_plan", "create_video"} and (wants_library or (not channel and not channels)):
        channel = m.local_channel()
    if not channel:
        if not channels:
            return {"action": "clarify", "message": "Conecte um canal antes de continuar."}
        return {"action": "clarify", "message": "Selecione um canal ou diga o nome exato dele.", "choices": _channel_choices(channels)}

    try:
        channel_id = UUID(str(channel["id"]))
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=409, detail="O canal selecionado tem um identificador inválido.") from exc

    if action in {"video_plan", "create_video"}:
        return await _video_action(action, input, channel, args)
    if action == "growth_goal":
        try:
            goal_input = YPPGoalRequest(channel_id=channel_id, metrics=args.get("metrics") or {})
        except ValidationError:
            return {"action": "clarify", "message": "Para calcular seu gap, me passe os valores atuais e as metas de inscritos, horas qualificadas e visualizações de Shorts, além de quantos dias faltam. Pode escrever tudo em uma única frase."}
        result = evaluate_goal(goal_input)
        values = result["result"].model_dump(mode="json")
        return {"action": action, "data": values, "message": (
            f"Para {channel.get('name')}, faltam {values['subscribers']['gap']:,.0f} inscritos "
            f"({values['subscribers']['required_daily_velocity']:,.2f}/dia), "
            f"{values['watch_hours']['gap']:,.0f} horas qualificadas "
            f"({values['watch_hours']['required_daily_velocity']:,.2f}/dia) e "
            f"{values['shorts_views']['gap']:,.0f} visualizações qualificadas de Shorts. "
            "O cálculo considera apenas métricas orgânicas qualificadas."
        )}
    if action == "growth_score":
        try:
            score_input = OpportunityScoreRequest(
                channel_id=channel_id, topic=str(args.get("topic") or ""), dimensions=args.get("dimensions") or {},
            )
        except ValidationError:
            return {"action": "clarify", "message": "Me diga o tema da oportunidade. Posso estimar as dimensões para iniciar a avaliação e identificar claramente o resultado como estimativa."}
        result = score_opportunity(score_input)
        values = result["result"].model_dump(mode="json")
        estimate = " Esta é uma estimativa da IA, não uma medição de dados externos." if args.get("estimated") else ""
        return {"action": action, "data": values, "message": (
            f"O tema “{score_input.topic}” recebeu {values['score']}/100 "
            f"(versão {values['version']}).{estimate}"
        )}
    if action == "growth_plan":
        try:
            plan_input = PlanningWorkflowRequest(
                channel_id=channel_id, topic=str(args.get("topic") or ""),
                ypp_goal=args.get("ypp_goal") or {}, opportunity=args.get("opportunity") or {},
                production_target=args.get("production_target") or {"long": 1, "shorts": 3},
                publish_mode="review",
            )
        except ValidationError:
            return {"action": "clarify", "message": "Para montar o plano, preciso do tema, dos números atuais e das metas YPP e do prazo. Posso coletar esses dados com você, um passo de cada vez."}
        started = await start_planning_workflow(plan_input)
        return {"action": action, "data": started, "message": (
            f"Iniciei o plano para “{plan_input.topic}” no canal {channel.get('name')}. "
            f"Ele ficará em revisão humana. ID do workflow: {started['id']}."
        )}
    if action == "script_proposal":
        subject = str(args.get("subject") or "").strip()
        if not subject:
            return {"action": "clarify", "message": "Qual é o tema do vídeo?"}
        proposal = await m.script_proposal(m.ScriptProposalInput(
            subject=subject, format="short", language=str(channel.get("language") or "pt-BR"),
            channel_context=str(channel.get("niche") or ""),
        ))
        questions = "\n".join(f"- {item}" for item in proposal["audience_questions"])
        return {"action": action, "data": proposal, "message": (
            f"Proposta para “{subject}”:\n{proposal['brief']}\n\nPerguntas da audiência:\n{questions}\n\n"
            "Confirme este ângulo, ou diga o que mudar, para eu escrever o roteiro."
        )}
    if action == "short_script":
        subject = str(args.get("subject") or "").strip()
        proposal = str(args.get("proposal") or "").strip()
        if not subject:
            return {"action": "clarify", "message": "Qual é o tema do roteiro?"}
        if not proposal:
            return {"action": "clarify", "message": "Antes do roteiro, confirme o ângulo da proposta. Posso montar essa proposta agora."}
        result = await m.short_script(m.ShortScriptInput(
            subject=subject, language=str(channel.get("language") or "pt-BR"),
            voice_rate=float(channel.get("voice_rate") or 1.0), voice_name=str(channel.get("voice_name") or ""),
            script_prompt=str(args.get("style") or "")[:2000],
            system_prompt=str(channel.get("system_prompt") or "")[:4000],
            proposal=proposal,
            reference_brief=str(args.get("reference_brief") or "")[:1000],
        ))
        script = result["script"]
        return {"action": action, "data": result, "message": (
            f"Roteiro de Short sobre “{subject}” ({result['words']} palavras):\n\n{script}"
        )}
    return {"action": "reply", "message": message or "Ainda não consigo executar esse pedido pela conversa. Posso consultar canais e jobs, calcular metas e oportunidades, criar um plano de crescimento ou gerar um roteiro de Short."}
