import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class GatewayContractTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        os.environ["APP_DATA_DIR"] = self.temporary.name
        from gateway import main
        self.main = main
        self.main.DATA_DIR = Path(self.temporary.name)
        self.main.DATABASE = self.main.DATA_DIR / "cockpit.sqlite3"
        self.main.RETRY_BASE_SECONDS = 0
        self.main.initialize_database()

        async def identity_proofread(script, _language):
            return {"script": script, "changed": False, "corrections": []}

        # create_job always proofreads before Turbo; keep contract tests offline by default.
        self._proofread_patch = patch("gateway.visual_specialists.proofread_script", new=identity_proofread)
        self._proofread_patch.start()

    def tearDown(self):
        self._proofread_patch.stop()
        self.temporary.cleanup()

    def test_default_settings_disable_bgm_and_use_edge(self):
        defaults = self.main.default_generation_settings()
        self.assertEqual(defaults["bgm_type"], "")
        self.assertTrue(defaults["subtitle_enabled"])
        self.assertEqual(defaults["subtitle_provider"], "edge")
        # Equilíbrio velocidade/qualidade stock-only: sem transição, voz e clipe neutros.
        self.assertEqual(defaults["video_transition_mode"], "")
        self.assertEqual(defaults["voice_rate"], 1.0)
        self.assertEqual(defaults["video_source"], "pexels")
        self.assertEqual(defaults["video_concat_mode"], "script")

    def test_app_version_is_consistent_across_runtime_surfaces(self):
        import httpx

        canonical = (Path(__file__).resolve().parents[2] / "VERSION").read_text(encoding="utf-8").strip()
        expected = canonical
        self.assertEqual(self.main.APP_VERSION, expected)
        self.assertEqual(self.main.app.version, expected)
        self.assertEqual(asyncio.run(self.main.app_version()), {"name": "MoneyPrinter Cockpit", "version": expected})

        async def request_version():
            transport = httpx.ASGITransport(app=self.main.app)
            async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
                return await client.get("/api/version")

        response = asyncio.run(request_version())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["version"], expected)

    def test_static_files_only_expose_the_ui(self):
        import httpx

        async def fetch(paths):
            transport = httpx.ASGITransport(app=self.main.app)
            async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
                return {path: (await client.get(path)).status_code for path in paths}

        status = asyncio.run(fetch([
            "/", "/index.html", "/Cockpit.html", "/shared/moneyprinter-runtime.js",
            "/runtime/moneyprinter/config.toml", "/.env", "/gateway/main.py", "/setup.ps1", "/compose.yaml",
        ]))
        for path in ("/", "/index.html", "/Cockpit.html", "/shared/moneyprinter-runtime.js"):
            self.assertEqual(status[path], 200, path)
        for path in ("/runtime/moneyprinter/config.toml", "/.env", "/gateway/main.py", "/setup.ps1", "/compose.yaml"):
            self.assertEqual(status[path], 404, path)

    def _chat(self, decision, mode=None, history=(), status="connected"):
        with self.main.database() as db:
            db.execute("INSERT OR IGNORE INTO channels(id, platform, name, status, language, created_at, updated_at) VALUES ('00000000-0000-4000-8000-0000000000c1', 'youtube', 'Dicas', ?, 'pt-BR', ?, ?)",
                       (status, self.main.now(), self.main.now()))
        messages = [{"role": role, "content": content} for role, content in history] + [{"role": "user", "content": "faz um Short sobre conta de luz"}]
        payload = {"messages": messages, "channel_id": "00000000-0000-4000-8000-0000000000c1", **({"mode": mode} if mode else {})}

        async def fake_llm(*_args, **_kwargs):
            return json.dumps(decision)

        with patch.object(self.main, "llm_chat", new=fake_llm):
            return asyncio.run(self.main.assistant_chat(self.main.AssistantChatInput(**payload)))

    def _batches(self):
        with self.main.database() as db:
            return db.execute("SELECT COUNT(*) FROM generation_batches").fetchone()[0]

    def test_chat_auto_mode_creates_one_batch_per_request(self):
        decision = {"action": "create_video", "args": {"channel": "Dicas", "format": "short", "subject": "Conta de luz"}}
        first = self._chat(decision, mode="auto")
        self.assertEqual(first["action"], "create_video")
        self.assertEqual(self._chat(decision, mode="auto")["data"]["batch_id"], first["data"]["batch_id"])
        self.assertEqual(self._batches(), 1)

    def test_chat_asking_for_the_channel_offers_the_connected_channels(self):
        with self.main.database() as db:
            db.execute("INSERT INTO channels(id, platform, name, status, created_at, updated_at) VALUES ('off', 'youtube', 'Desligado', 'disconnected', ?, ?)",
                       (self.main.now(), self.main.now()))
        asked = self._chat({"action": "clarify", "message": "Em qual canal?", "args": {"ask": "channel"}})
        self.assertEqual(asked["choices"], ["Dicas", "Sem canal"])
        self.assertNotIn("choices", self._chat({"action": "clarify", "message": "Qual o tema?"}))
        with self.main.database() as db:
            db.execute("INSERT INTO channels(id, platform, name, status, created_at, updated_at) VALUES ('dicas-2', 'tiktok', 'dicas', 'connected', ?, ?)",
                       (self.main.now(), self.main.now()))
        asked = self._chat({"action": "clarify", "message": "Em qual canal?", "args": {"ask": "channel"}})
        self.assertCountEqual(asked["choices"], ["Dicas (id 00000000-0000-4000-8000-0000000000c1)", "dicas (id dicas-2)", "Sem canal"])
        # The model answers a duplicated name with the id from the button.
        self.assertEqual(self.main._assistant_channel(self.main.list_channels(), None, {"channel": "dicas", "channel_id": "dicas-2"})["id"], "dicas-2")

    def test_chat_plan_mode_requires_a_confirmed_plan(self):
        decision = {"action": "create_video", "args": {"channel": "Dicas", "format": "short", "subject": "Conta de luz"}}
        for mode in ("plan", None):
            planned = self._chat(decision, mode=mode)
            self.assertEqual(planned["action"], "video_plan")
            self.assertEqual(self._batches(), 0)
        confirmed = self._chat(decision, mode="plan", history=[("user", "um Short"), ("assistant", planned["message"])])
        self.assertEqual(confirmed["action"], "create_video")
        self.assertEqual(self._batches(), 1)

    def _send_in_conversation(self, conversation_id, content, decision, fake_llm=None):
        async def default_llm(*_args, **_kwargs):
            return json.dumps(decision)
        with patch.object(self.main, "llm_chat", new=fake_llm or default_llm):
            return asyncio.run(self.main.assistant_chat(self.main.AssistantChatInput(
                messages=[{"role": "user", "content": content}], conversation_id=conversation_id)))

    def test_chat_history_can_be_reopened_renamed_archived_and_deleted(self):
        from uuid import uuid4
        from fastapi import HTTPException
        conversation_id = uuid4()
        self._send_in_conversation(conversation_id, "  Quais   trabalhos estão em andamento? ", {"action": "reply", "message": "Nenhum agora."})
        self._send_in_conversation(conversation_id, "e canais?", {"action": "reply", "message": "Nenhum canal."})
        listed = self.main.list_conversations()
        self.assertEqual([item["title"] for item in listed], ["Quais trabalhos estão em andamento?"])
        opened = self.main.get_conversation(conversation_id)
        self.assertEqual([(item["role"], item["content"]) for item in opened["messages"]], [
            ("user", "  Quais   trabalhos estão em andamento? "), ("assistant", "Nenhum agora."),
            ("user", "e canais?"), ("assistant", "Nenhum canal."),
        ])
        self.assertEqual(opened["messages"][1]["action"], "reply")

        renamed = self.main.patch_conversation(conversation_id, self.main.ConversationPatch(title="  Andamento  "))
        self.assertEqual(renamed["title"], "Andamento")
        with self.assertRaises(ValueError):
            self.main.ConversationPatch(title="   ")
        self.main.patch_conversation(conversation_id, self.main.ConversationPatch(archived=True))
        self.assertEqual(self.main.list_conversations(), [])
        self.assertEqual([item["id"] for item in self.main.list_conversations(archived=True)], [str(conversation_id)])
        # Writing in an archived conversation brings it back to the list.
        self._send_in_conversation(conversation_id, "mais uma", {"action": "reply", "message": "Ok."})
        self.assertEqual([item["title"] for item in self.main.list_conversations()], ["Andamento"])

        self.main.delete_conversation(conversation_id)
        with self.main.database() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM chat_messages").fetchone()[0], 0)
        for call in (lambda: self.main.get_conversation(conversation_id), lambda: self.main.delete_conversation(conversation_id),
                     lambda: self.main.patch_conversation(conversation_id, self.main.ConversationPatch(archived=False))):
            with self.assertRaises(HTTPException) as missing:
                call()
            self.assertEqual(missing.exception.status_code, 404)

    def test_chat_reply_is_not_saved_to_a_conversation_deleted_meanwhile(self):
        from uuid import uuid4
        conversation_id = uuid4()

        async def deleting_llm(*_args, **_kwargs):
            self.main.delete_conversation(conversation_id)
            return json.dumps({"action": "reply", "message": "Tarde demais."})

        reply = self._send_in_conversation(conversation_id, "oi", None, fake_llm=deleting_llm)
        self.assertEqual(reply["message"], "Tarde demais.")
        self.assertEqual(self.main.list_conversations(), [])
        with self.main.database() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM chat_messages").fetchone()[0], 0)

    def test_chat_without_a_conversation_saves_nothing(self):
        self._chat_no_channels({"action": "reply", "message": "Oi."})
        with self.main.database() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM chat_conversations").fetchone()[0], 0)

    def _write_config(self, text):
        config_dir = self.main.DATA_DIR / "moneyprinter"
        config_dir.mkdir(parents=True, exist_ok=True)
        (config_dir / "config.toml").write_text(text, encoding="utf-8")

    def _chat_no_channels(self, decision, mode="auto", content="faz um Short"):
        async def fake_llm(*_args, **_kwargs):
            return json.dumps(decision)
        with patch.object(self.main, "llm_chat", new=fake_llm):
            return asyncio.run(self.main.assistant_chat(self.main.AssistantChatInput(
                messages=[{"role": "user", "content": content}], mode=mode)))

    def test_text_falls_back_to_a_provider_that_has_a_key(self):
        self._write_config('cockpit_llm_provider = "moonshot"\nmoonshot_api_key = ""\nopenrouter_api_key = "sk-or-secret"\n')
        self.assertEqual(self.main.text_provider_status(), ("moonshot", "openrouter"))
        self.assertEqual(self.main.llm_config()[:3], ("openrouter", self.main.OPENROUTER_BASE_URL, "sk-or-secret"))
        self._write_config('cockpit_llm_provider = "moonshot"\nmoonshot_api_key = ""\n')
        self.assertEqual(self.main.text_provider_status(), ("moonshot", "moonshot"))
        self.assertEqual(self.main.llm_config()[2], "")  # nothing to fall back to: llm_chat keeps its 409

    def test_llm_chat_falls_back_to_moonshot_after_openrouter_429(self):
        from unittest.mock import AsyncMock, MagicMock, patch

        self._write_config(
            'cockpit_llm_provider = "openrouter"\n'
            'openrouter_api_key = "sk-or-secret"\nopenrouter_text_model = "acme/free:free"\n'
            'moonshot_api_key = "sk-ms-secret"\nmoonshot_base_url = "https://api.moonshot.ai/v1"\n'
        )
        self.assertEqual(self.main.text_provider_failover_chain("openrouter")[:2], ["openrouter", "moonshot"])
        limited = type("R", (), {"status_code": 429, "json": lambda self: {}})()
        ok = type("R", (), {
            "status_code": 200,
            "json": lambda self: {"choices": [{"message": {"content": "ok moonshot"}, "finish_reason": "stop"}]},
        })()
        mock_client = MagicMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)
        mock_client.request = AsyncMock(side_effect=[limited, ok])
        with patch("httpx.AsyncClient", return_value=mock_client):
            content = asyncio.run(self.main.llm_chat("oi", json_mode=False, max_tokens=16))
        self.assertEqual(content, "ok moonshot")
        self.assertEqual(mock_client.request.call_count, 2)
        self.assertIn("openrouter.ai", mock_client.request.call_args_list[0].args[1])
        self.assertIn("moonshot.ai", mock_client.request.call_args_list[1].args[1])

    def test_llm_chat_falls_back_after_openrouter_401(self):
        from unittest.mock import AsyncMock, MagicMock, patch

        self._write_config(
            'cockpit_llm_provider = "openrouter"\n'
            'openrouter_api_key = "sk-or-bad"\nopenrouter_text_model = "acme/free:free"\n'
            'moonshot_api_key = "sk-ms-secret"\nmoonshot_base_url = "https://api.moonshot.ai/v1"\n'
            'moonshot_model_name = "kimi-k3.1-pro"\n'
        )
        unauthorized = type("R", (), {"status_code": 401, "json": lambda self: {}})()
        ok = type("R", (), {
            "status_code": 200,
            "json": lambda self: {"choices": [{"message": {"content": "ok moonshot"}, "finish_reason": "stop"}]},
        })()
        mock_client = MagicMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)
        mock_client.request = AsyncMock(side_effect=[unauthorized, ok])
        with patch("httpx.AsyncClient", return_value=mock_client):
            content = asyncio.run(self.main.llm_chat("oi", json_mode=False, max_tokens=16))
        self.assertEqual(content, "ok moonshot")

    def test_nvapi_key_is_ignored_for_openrouter(self):
        self._write_config(
            'cockpit_llm_provider = "openrouter"\n'
            'openrouter_api_key = "nvapi-not-openrouter"\n'
            'nvidia_api_key = "nvapi-real"\n'
        )
        self.assertEqual(self.main.text_provider_status(), ("openrouter", "nvidia"))
        self.assertEqual(self.main.llm_config()[0], "nvidia")

    def test_chat_makes_a_video_without_channels_in_the_library(self):
        reply = self._chat_no_channels({"action": "create_video", "args": {"format": "short", "subject": "Café", "source": "stock", "seconds": 60}})
        self.assertEqual(reply["action"], "create_video")
        self.assertIn("Biblioteca", reply["message"])
        with self.main.database() as db:
            item = db.execute("SELECT channel_id FROM generation_batch_items WHERE batch_id=?", (reply["data"]["batch_id"],)).fetchone()
            local = db.execute("SELECT * FROM channels WHERE id=?", (self.main.LOCAL_CHANNEL_ID,)).fetchone()
        self.assertEqual(item["channel_id"], self.main.LOCAL_CHANNEL_ID)
        self.assertNotIn(self.main.LOCAL_CHANNEL_ID, [channel["id"] for channel in self.main.list_channels()])
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as refused:
            asyncio.run(self.main.publish_to_channel("job", local, None, {}, False))
        self.assertEqual(refused.exception.status_code, 409)

    def test_chat_passes_source_and_duration_to_generation(self):
        captured = []

        def fake_batch(project_id, request):
            captured.append(request)
            return {"batch_id": "b-1", "status": "accepted"}
        with patch("gateway.auto_generation.create_auto_batch", new=fake_batch):
            short = self._chat_no_channels({"action": "create_video", "args": {"format": "short", "subject": "Café", "seconds": 90, "source": "stock"}})
            long = self._chat_no_channels({"action": "create_video", "args": {"format": "long", "subject": "Café", "minutes": 15}}, content="longo")
        self.assertEqual((short["action"], long["action"]), ("create_video", "create_video"))
        self.assertEqual(captured[0].settings, {"video_source": "stock", "paragraph_number": 6})
        self.assertEqual(captured[1].settings, {"target_minutes": 15})
        plan = self._chat_no_channels({"action": "video_plan", "args": {"format": "short", "subject": "Café", "seconds": 60, "source": "stock"}}, mode="plan")
        self.assertIn("60 s", plan["message"])
        self.assertIn("banco de filmagens", plan["message"])
        bad_length = self._chat_no_channels({"action": "create_video", "args": {"format": "short", "subject": "Café", "seconds": 45}})
        self.assertEqual(bad_length["action"], "clarify")
        no_video_model = self._chat_no_channels({"action": "create_video", "args": {"format": "short", "subject": "Café", "source": "ai_video"}})
        self.assertEqual(no_video_model["action"], "settings_needed")
        self.assertEqual(len(captured), 2)

    def test_chat_passes_the_ai_rule_only_for_mixed_sources(self):
        captured = []

        def fake_batch(project_id, request):
            captured.append(request)
            return {"batch_id": "b-1", "status": "accepted"}
        args = {"format": "short", "subject": "Café", "seconds": 60}
        with patch("gateway.auto_generation.create_auto_batch", new=fake_batch), patch.object(self.main, "ai_source_ready", return_value=True):
            mixed = self._chat_no_channels({"action": "create_video", "args": {**args, "source": "mixed_images", "ai_rule": "agent"}})
            stock = self._chat_no_channels({"action": "create_video", "args": {**args, "source": "stock", "ai_rule": "ratio"}})
            plan = self._chat_no_channels({"action": "video_plan", "args": {**args, "source": "mixed_video", "ai_rule": "ratio"}}, mode="plan")
            invalid = self._chat_no_channels({"action": "create_video", "args": {**args, "source": "mixed_images", "ai_rule": "always"}})
        self.assertEqual(captured[0].settings, {"video_source": "mixed_images", "ai_mix_rule": "agent", "paragraph_number": 4})
        self.assertIn("IA nas cenas que o agente escolher", mixed["message"])
        self.assertEqual(captured[1].settings, {"video_source": "stock", "paragraph_number": 4})  # no AI in a stock video
        self.assertEqual(plan["data"]["settings"]["ai_mix_rule"], "ratio")
        self.assertIn("proporção fixa", plan["message"])
        self.assertEqual(invalid["action"], "clarify")
        self.assertEqual(len(captured), 2)

    def test_chat_settings_status_tells_the_real_setup_without_keys(self):
        self._write_config('cockpit_llm_provider = "moonshot"\nmoonshot_api_key = ""\nopenrouter_api_key = "sk-or-secret"\nnvidia_api_key = "nv-secret"\n')
        reply = self._chat_no_channels({"action": "settings_status"}, content="o que falta configurar?")
        self.assertEqual(reply["action"], "settings_status")
        for text in ("Texto: OpenRouter", "Imagem: NVIDIA", "Vídeo: desativado", "vídeos de IA"):
            self.assertIn(text, reply["message"])
        self.assertIn("Moonshot", reply["notice"])
        self.assertNotIn("secret", json.dumps(reply))

    def test_chat_reports_disconnected_channel_without_error(self):
        decision = {"action": "create_video", "args": {"channel": "Dicas", "format": "short", "subject": "Conta de luz"}}
        result = self._chat(decision, mode="auto", status="disconnected")
        self.assertEqual(result["action"], "clarify")
        self.assertIn("não está conectado", result["message"])
        self.assertEqual(self._batches(), 0)

    def test_format_presets_balance_speed_and_quality(self):
        short = self.main.FORMAT_PRESETS["short"]
        long = self.main.FORMAT_PRESETS["long"]
        self.assertEqual((short["video_clip_duration"], short["subtitle_position"], short["font_size"]), (4, "center", 64))
        self.assertEqual((long["video_clip_duration"], long["subtitle_position"], long["font_size"]), (6, "bottom", 48))
        self.assertEqual(short["bgm_type"], "")
        self.assertEqual(long["video_transition_mode"], "")

    def test_german_language_has_voice_and_region(self):
        self.assertEqual(self.main.VOICE_BY_LANGUAGE["de"], "de-DE-KatjaNeural")
        self.assertEqual(self.main.REGION_BY_LANGUAGE["de"], "DE")

    def test_turbo_state_mapping_does_not_fake_completion(self):
        self.assertEqual(self.main.map_turbo_state({"state": "queued", "progress": 0})[0], "queued")
        self.assertEqual(self.main.map_turbo_state({"state": "processing", "progress": 42})[0], "running")
        self.assertEqual(self.main.map_turbo_state({"state": "failed", "error": "no key"})[0], "failed")
        self.assertEqual(self.main.map_turbo_state({"state": "done", "videos": ["x.mp4"]})[0], "completed")
        self.assertEqual(self.main.map_turbo_state({"state": 4, "progress": 50})[0], "running")
        self.assertEqual(self.main.map_turbo_state({"state": 1})[0], "completed")
        self.assertEqual(self.main.map_turbo_state({"state": -1})[0], "failed")

    def test_retry_normalization_removes_ai_source_and_unknown_fields(self):
        with self.main.database() as db:
            db.execute("INSERT INTO projects VALUES ('p-retry', 'Projeto', '', 'pt-BR', '', '{}', '{}', ?, ?, NULL)", (self.main.now(), self.main.now()))
            db.execute("INSERT INTO video_jobs(id, project_id, subject, script, request_json, state, progress, created_at, updated_at, format) VALUES ('j-retry', 'p-retry', 'Tema', '', ?, 'interrupted', 50, ?, ?, 'short')",
                       (json.dumps({"video_subject": "Tema", "video_source": "ai_images", "video_aspect": "16:9", "unknown": "drop"}), self.main.now(), self.main.now()))
            job = db.execute("SELECT * FROM video_jobs WHERE id='j-retry'").fetchone()
        payload, warnings = self.main.normalize_retry_payload(job)
        self.assertEqual(payload["video_source"], "pexels")
        self.assertEqual(payload["video_aspect"], "9:16")
        self.assertNotIn("unknown", payload)
        self.assertTrue(warnings)

    def test_rejects_dns_rebinding_hosts_and_foreign_origins(self):
        import httpx

        def call(method, path, base_url="http://localhost:3000", headers=None):
            async def run():
                transport = httpx.ASGITransport(app=self.main.app)
                async with httpx.AsyncClient(transport=transport, base_url=base_url) as client:
                    return await client.request(method, path, headers=headers or {})
            return asyncio.run(run())

        self.assertEqual(call("GET", "/api/runtime/bootstrap", base_url="http://attacker.example:3000").status_code, 403)
        for base in ("http://127.0.0.1:3000", "http://[::1]:3000", "http://localhost"):
            self.assertEqual(call("GET", "/api/runtime/bootstrap", base_url=base).status_code, 200, base)
        token = call("GET", "/api/runtime/bootstrap").json()["csrf_token"]
        foreign = call("POST", "/api/notifications/read-all", headers={"X-CSRF-Token": token, "Origin": "http://attacker.example"})
        self.assertEqual(foreign.status_code, 403)
        local = call("POST", "/api/notifications/read-all", headers={"X-CSRF-Token": token, "Origin": "http://localhost:3000"})
        self.assertNotEqual(local.status_code, 403)

    def test_local_runtime_opens_without_user_login_and_keeps_csrf(self):
        import httpx

        async def scenario():
            transport = httpx.ASGITransport(app=self.main.app)
            async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
                bootstrap = await client.get("/api/runtime/bootstrap")
                projects = await client.get("/api/projects")
                legacy_login = await client.get("/Login.html")
                old_session = await client.get("/api/auth/session")
                token = bootstrap.json()["csrf_token"]
                missing_csrf = await client.post("/api/projects", json={"name": "Sem token"})
                valid_mutation = await client.post(
                    "/api/projects",
                    json={"name": "Projeto local"},
                    headers={"X-CSRF-Token": token},
                )
                removed_login = await client.post(
                    "/api/auth/login",
                    json={"email": "admin@local.invalid", "password": "sem-login"},
                    headers={"X-CSRF-Token": token},
                )
                return bootstrap, projects, legacy_login, old_session, missing_csrf, valid_mutation, removed_login

        bootstrap, projects, legacy_login, old_session, missing_csrf, valid_mutation, removed_login = asyncio.run(scenario())
        self.assertEqual(bootstrap.status_code, 200)
        self.assertEqual(bootstrap.json()["mode"], "local")
        self.assertTrue(bootstrap.json()["csrf_token"])
        self.assertEqual(projects.status_code, 200)
        self.assertEqual(legacy_login.status_code, 302)
        self.assertEqual(legacy_login.headers["location"], "/")
        self.assertEqual(old_session.status_code, 404)
        self.assertEqual(missing_csrf.status_code, 403)
        self.assertEqual(valid_mutation.status_code, 201)
        self.assertIn(removed_login.status_code, {404, 405})

    def test_youtube_callback_rejects_unknown_state(self):
        request = type("Request", (), {})()
        response = self.main.youtube_auth_callback(request, state="unknown-state")
        self.assertEqual(response.status_code, 400)
        self.assertNotIn("unknown-state", self.main.oauth_flows)

    def test_channel_system_prompt_is_migrated_and_returned(self):
        with self.main.database() as db:
            db.execute("INSERT INTO channels(id, platform, name, status, created_at, updated_at) VALUES ('channel-prompt', 'youtube', 'Canal', 'connected', ?, ?)", (self.main.now(), self.main.now()))
        saved = self.main.patch_channel("channel-prompt", self.main.ChannelPatch(system_prompt="Tom investigativo, sem sensacionalismo."))
        self.assertEqual(saved["system_prompt"], "Tom investigativo, sem sensacionalismo.")

    def test_channel_profile_uses_compatible_voice_and_validates_render_settings(self):
        with self.main.database() as db:
            db.execute("INSERT INTO channels(id, platform, name, status, created_at, updated_at) VALUES ('channel-voice', 'youtube', 'Canal', 'connected', ?, ?)", (self.main.now(), self.main.now()))
        saved = self.main.patch_channel("channel-voice", self.main.ChannelPatch(
            language="en-US", voice_name="en-US-GuyNeural", voice_rate=1.2, voice_volume=1.5,
            subtitle_enabled=False, subtitle_position="top", font_size=60,
            text_fore_color="#abcdef", stroke_color="#123456", stroke_width=2.0,
        ))
        self.assertEqual((saved["language"], saved["voice_name"], saved["subtitle_position"]), ("en-US", "en-US-GuyNeural", "top"))
        self.assertFalse(saved["subtitle_enabled"])
        from fastapi import HTTPException
        with self.assertRaises(HTTPException):
            self.main.patch_channel("channel-voice", self.main.ChannelPatch(voice_name="pt-BR-FranciscaNeural"))
        with self.assertRaises(HTTPException):
            self.main.patch_channel("channel-voice", self.main.ChannelPatch(text_fore_color="blue"))

    def test_channel_profile_migration_backfills_voice_for_each_supported_language(self):
        profile_columns = ["voice_name", "voice_rate", "voice_volume", "subtitle_enabled", "subtitle_position", "font_size", "text_fore_color", "stroke_color", "stroke_width"]
        with self.main.database() as db:
            for column in profile_columns:
                db.execute(f"ALTER TABLE channels DROP COLUMN {column}")
            for language in ("pt-BR", "en-US", "es-ES", "de-DE"):
                db.execute("INSERT INTO channels(id, platform, name, status, language, created_at, updated_at) VALUES (?, 'youtube', ?, 'connected', ?, ?, ?)", (language, language, language, self.main.now(), self.main.now()))
        self.main.initialize_database()
        with self.main.database() as db:
            rows = [self.main.row_as_channel(row) for row in db.execute("SELECT * FROM channels")]
        voices = {row["language"]: row["voice_name"] for row in rows}
        self.assertEqual(voices, {"pt-BR": "pt-BR-FranciscaNeural", "en-US": "en-US-JennyNeural", "es-ES": "es-ES-ElviraNeural", "de-DE": "de-DE-KatjaNeural"})
        for row in rows:
            self.assertEqual(row["video_defaults"]["short"]["voice_name"], row["video_defaults"]["long"]["voice_name"])
            self.assertEqual(row["video_defaults"]["short"]["subtitle_position"], row["video_defaults"]["long"]["subtitle_position"])

    def test_channel_video_defaults_migration_snapshots_each_format(self):
        with self.main.database() as db:
            db.execute("ALTER TABLE channels DROP COLUMN video_defaults_json")
            db.execute("INSERT INTO channels(id, platform, name, status, created_at, updated_at) VALUES ('channel-video-migration', 'youtube', 'Canal', 'connected', ?, ?)", (self.main.now(), self.main.now()))
        self.main.put_generation_defaults(self.main.SettingsPatch(value={"video_clip_duration": 7}), "short")
        self.main.put_generation_defaults(self.main.SettingsPatch(value={"video_clip_duration": 9}), "long")
        self.main.initialize_database()
        with self.main.database() as db:
            saved = self.main.row_as_channel(db.execute("SELECT * FROM channels WHERE id='channel-video-migration'").fetchone())
        self.assertEqual((saved["video_defaults"]["short"]["video_clip_duration"], saved["video_defaults"]["long"]["video_clip_duration"]), (7, 9))

    def test_channel_video_defaults_patch_merges_formats_and_validates_values(self):
        with self.main.database() as db:
            db.execute("INSERT INTO channels(id, platform, name, status, created_at, updated_at) VALUES ('channel-video', 'youtube', 'Canal', 'connected', ?, ?)", (self.main.now(), self.main.now()))
        saved = self.main.patch_channel("channel-video", self.main.ChannelPatch(video_defaults={"short": {"video_clip_duration": 9, "video_count": 3}}))
        self.assertEqual((saved["video_defaults"]["short"]["video_clip_duration"], saved["video_defaults"]["short"]["video_count"], saved["video_defaults"]["long"]["target_minutes"]), (9, 3, 8))
        from fastapi import HTTPException
        with self.assertRaises(HTTPException):
            self.main.patch_channel("channel-video", self.main.ChannelPatch(video_defaults={"short": {"video_clip_duration": 31}}))
        with self.assertRaises(HTTPException):
            self.main.patch_channel("channel-video", self.main.ChannelPatch(video_defaults={"long": {"video_count": 2}}))

    def test_database_creates_persistent_default_settings(self):
        db = self.main.connect()
        try:
            row = db.execute("SELECT value_json FROM settings WHERE key='generation-defaults'").fetchone()
        finally:
            db.close()
        self.assertIsNotNone(row)

    def test_observability_events_are_persisted_and_filterable(self):
        self.main.record_observability_event(
            trace_id="tr_test", method="POST", path="/api/jobs/demo", status_code=502,
            duration_ms=42.5, spans=[{"name": "Turbo GET /ping", "service": "moneyprinterturbo", "duration_ms": 40.0, "status_code": 502}],
        )
        result = self.main.list_observability_events(limit=20, q="demo", level="error", service="jobs")
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["items"][0]["trace_id"], "tr_test")
        self.assertEqual(result["items"][0]["spans"][0]["service"], "moneyprinterturbo")
        self.assertIn("jobs", result["services"])

    def test_observability_trace_id_rejects_header_injection(self):
        self.assertEqual(self.main.observability_trace_id("client-trace_1"), "client-trace_1")
        self.assertRegex(self.main.observability_trace_id("bad\r\nheader: value"), r"^tr_[0-9a-f]{12}$")

    def test_partial_generation_defaults_update_preserves_other_fields(self):
        self.main.put_generation_defaults(self.main.SettingsPatch(value={"font_size": 64}))
        merged = self.main.put_generation_defaults(self.main.SettingsPatch(value={"video_aspect": "16:9"}))
        self.assertEqual(merged["font_size"], 64)
        self.assertEqual(merged["video_aspect"], "16:9")

    def test_stale_ai_video_source_falls_back_to_pexels(self):
        self.main.put_generation_defaults(self.main.SettingsPatch(value={"video_source": "ai_images"}))
        self.assertEqual(self.main.generation_defaults()["video_source"], "pexels")
        self.assertEqual(self.main.generation_defaults("short")["video_source"], "pexels")

    def test_thumbnail_path_is_safe_for_legacy_job_ids(self):
        path = self.main.thumbnail_path("../outside")
        self.assertEqual(path.parent, self.main.DATA_DIR / "thumbnails")
        self.assertEqual(len(path.stem), 64)

    def test_nvidia_image_generation_uses_commercial_schnell_parameters(self):
        from unittest.mock import AsyncMock
        config = self.main.DATA_DIR / "moneyprinter" / "config.toml"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text('nvidia_api_key = "test-key"\n', encoding="utf-8")
        response = type("Response", (), {"status_code": 200, "json": lambda _self: {"artifacts": [{"finishReason": "SUCCESS", "base64": "aW1hZ2U="}]}})()
        with patch.object(self.main, "send_with_retry", new=AsyncMock(return_value=response)) as send:
            image = asyncio.run(self.main.generate_image("scene", 1344, 768))
        self.assertEqual(image, b"image")
        self.assertEqual(send.call_args.args[2], "https://ai.api.nvidia.com/v1/genai/black-forest-labs/flux.1-schnell")
        self.assertEqual(send.call_args.kwargs["json"]["steps"], 4)
        self.assertEqual(send.call_args.kwargs["json"]["cfg_scale"], 0)

    def test_validate_provider_key_reports_rejection(self):
        from unittest.mock import AsyncMock, patch
        fake_response = type("FakeResponse", (), {"status_code": 401})()
        with patch("httpx.AsyncClient.get", new=AsyncMock(return_value=fake_response)):
            result = asyncio.run(self.main.validate_provider_key(self.main.ProviderValidation(provider="pexels", api_key="bad-key")))
        self.assertFalse(result["valid"])
        self.assertTrue(result["detail"])

    def test_pexels_validation_distinguishes_rate_limit_and_provider_failure(self):
        from unittest.mock import AsyncMock, patch
        for status in (429, 500, 503):
            with self.subTest(status=status), patch("httpx.AsyncClient.get", new=AsyncMock(return_value=type("R", (), {"status_code": status})())):
                result = asyncio.run(self.main.validate_provider_key(self.main.ProviderValidation(provider="pexels", api_key="test-key")))
                self.assertIsNone(result["valid"])
                self.assertNotIn("rejeitada", result["detail"])

    def test_validate_pixabay_and_coverr_keys(self):
        from unittest.mock import AsyncMock, patch
        ok, bad = (type("R", (), {"status_code": s})() for s in (200, 401))
        with patch("httpx.AsyncClient.get", new=AsyncMock(side_effect=[ok, bad])):
            valid = asyncio.run(self.main.validate_provider_key(self.main.ProviderValidation(provider="pixabay", api_key="k")))
            invalid = asyncio.run(self.main.validate_provider_key(self.main.ProviderValidation(provider="coverr", api_key="k")))
        self.assertTrue(valid["valid"])
        self.assertFalse(invalid["valid"])

    def test_pixabay_and_coverr_outage_is_not_a_rejected_key(self):
        from unittest.mock import AsyncMock, patch
        # The UI refuses to save a key marked valid=False, so only auth answers may say that.
        for provider, status, expected in (("pixabay", 400, False), ("pixabay", 429, None), ("coverr", 503, None), ("coverr", 403, False)):
            with self.subTest(provider=provider, status=status), patch("httpx.AsyncClient.get", new=AsyncMock(return_value=type("R", (), {"status_code": status})())):
                result = asyncio.run(self.main.validate_provider_key(self.main.ProviderValidation(provider=provider, api_key="k")))
                self.assertIs(result["valid"], expected)

    def test_update_providers_refuses_control_characters(self):
        from fastapi import HTTPException
        config = self.main.DATA_DIR / "moneyprinter" / "config.toml"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text('pexels_api_keys = []\n', encoding="utf-8")
        with self.assertRaises(HTTPException) as raised:
            asyncio.run(self.main.update_providers(self.main.ProviderCredentials(pexels_api_key='abc\nopenai_base_url = "http://x"')))
        self.assertEqual(raised.exception.status_code, 422)
        self.assertEqual(config.read_text(encoding="utf-8"), 'pexels_api_keys = []\n')

    def test_provider_readiness_reads_keys_like_the_gateway_uses_them(self):
        config = self.main.DATA_DIR / "moneyprinter" / "config.toml"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text('# nvidia_api_key = "old"\nmoonshot_api_key=""\nupload_post_api_key = "up-key"\n', encoding="utf-8")
        readiness = self.main.provider_readiness()
        self.assertEqual((readiness["nvidia"], readiness["moonshot"], readiness["upload_post"]), (False, False, True))

    def test_health_status_uses_a_short_turbo_ping_timeout(self):
        import httpx
        from unittest.mock import AsyncMock, MagicMock, patch

        # Readiness must not inherit turbo_request's 90s render timeout, or Docker's
        # 10s healthcheck marks the API unhealthy while Turbo is busy rendering.
        response = MagicMock(status_code=200)
        get = AsyncMock(return_value=response)
        client = MagicMock()
        client.get = get
        client.__aenter__ = AsyncMock(return_value=client)
        client.__aexit__ = AsyncMock(return_value=None)
        with patch("httpx.AsyncClient", return_value=client) as async_client:
            state = asyncio.run(self.main.health_status())
        self.assertEqual(state["status"], "ok")
        self.assertTrue(state["turbo"])
        timeout = async_client.call_args.kwargs["timeout"]
        self.assertIsInstance(timeout, httpx.Timeout)
        self.assertEqual(timeout.read, 3.0)
        self.assertLessEqual(timeout.read, 10.0)

    def test_reconcile_skips_turbo_for_terminal_jobs(self):
        from unittest.mock import AsyncMock, patch

        self._completed_job()
        with patch.object(self.main, "turbo_request", new=AsyncMock()) as turbo:
            job = asyncio.run(self.main.reconcile_job("job-1"))
        self.assertEqual(job["state"], "completed")
        turbo.assert_not_called()

    def test_visual_review_with_openrouter_vision_needs_no_nvidia_key(self):
        from fastapi import HTTPException
        self._openrouter_config('vision_provider = "openrouter"\nvision_model = "acme/eyes"\n')
        with self.assertRaises(HTTPException) as raised:
            asyncio.run(self.main.review_job("00000000-0000-0000-0000-000000000000"))
        # Past the key gate: the missing job answers 404, not "Configure a chave NVIDIA".
        self.assertEqual(raised.exception.status_code, 404)

    def test_update_providers_writes_pixabay_and_coverr_keys(self):
        config_dir = self.main.DATA_DIR / "moneyprinter"
        config_dir.mkdir(parents=True, exist_ok=True)
        (config_dir / "config.toml").write_text('pixabay_api_keys = []\ncoverr_api_keys = []\n', encoding="utf-8")
        response = asyncio.run(self.main.update_providers(self.main.ProviderCredentials(pixabay_api_key="pix-secret", coverr_api_key="cov-secret")))
        self.assertTrue(response["pixabay"] and response["coverr"])
        written = (config_dir / "config.toml").read_text(encoding="utf-8")
        self.assertIn('pixabay_api_keys = ["pix-secret"]', written)
        self.assertIn('coverr_api_keys = ["cov-secret"]', written)

    def test_validate_upload_post_key_skips_unverifiable_provider(self):
        result = asyncio.run(self.main.validate_provider_key(self.main.ProviderValidation(provider="upload_post", api_key="whatever")))
        self.assertIsNone(result["valid"])

    def test_update_providers_writes_key_and_never_echoes_it_back(self):
        from unittest.mock import patch
        config_dir = self.main.DATA_DIR / "moneyprinter"
        config_dir.mkdir(parents=True, exist_ok=True)
        # An empty string inside the list is no key, so Pixabay must stay unconfigured.
        (config_dir / "config.toml").write_text('moonshot_api_key = ""\nmoonshot_base_url = ""\npexels_api_keys = []\npixabay_api_keys = [""]\n', encoding="utf-8")
        with patch.object(self.main, "detect_moonshot_region", new=self._async_return("china")):
            response = asyncio.run(self.main.update_providers(self.main.ProviderCredentials(moonshot_api_key="sk-test-secret", pexels_api_key="pex-secret")))
        self.assertEqual({key: value for key, value in response.items() if key not in {"restart_required", "turbo_pending_restart"}}, {
            "moonshot": True, "nvidia": False, "openrouter": False, "openrouter_text_model": self.main.OPENROUTER_DEFAULT_TEXT_MODEL,
            "pexels": True, "pixabay": False, "coverr": False, "upload_post": False,
            "edge_tts": True, "moonshot_model": "", "llm_provider": "moonshot",
            "nvidia_text_model": self.main.NVIDIA_DEFAULT_TEXT_MODEL,
            "nvidia_vision_model": self.main.NVIDIA_DEFAULT_VISION_MODEL,
            "nvidia_image_model": self.main.NVIDIA_DEFAULT_IMAGE_MODEL,
            # Nothing chosen yet: vision follows the text model, image keeps NVIDIA FLUX, video is off.
            "functions": {"vision": {"provider": "", "model": ""},
                          "image": {"provider": "nvidia", "model": self.main.NVIDIA_DEFAULT_IMAGE_MODEL},
                          "video": {"provider": "", "model": ""}},
        })
        self.assertTrue(response["restart_required"])
        self.assertTrue(response["turbo_pending_restart"])
        self.assertNotIn("sk-test-secret", str(response))
        written = (config_dir / "config.toml").read_text(encoding="utf-8")
        self.assertIn('moonshot_api_key = "sk-test-secret"', written)
        self.assertIn('pexels_api_keys = ["pex-secret"]', written)

    def test_update_providers_sets_global_base_url_for_global_key(self):
        from unittest.mock import patch
        config_dir = self.main.DATA_DIR / "moneyprinter"
        config_dir.mkdir(parents=True, exist_ok=True)
        (config_dir / "config.toml").write_text('moonshot_api_key = ""\nmoonshot_base_url = ""\n', encoding="utf-8")
        with patch.object(self.main, "detect_moonshot_region", new=self._async_return("global")):
            asyncio.run(self.main.update_providers(self.main.ProviderCredentials(moonshot_api_key="sk-global-secret")))
        written = (config_dir / "config.toml").read_text(encoding="utf-8")
        self.assertIn(f'moonshot_base_url = "{self.main.MOONSHOT_ENDPOINTS["global"]}"', written)

    def test_update_providers_keeps_base_url_when_region_undetected(self):
        from unittest.mock import patch
        config_dir = self.main.DATA_DIR / "moneyprinter"
        config_dir.mkdir(parents=True, exist_ok=True)
        global_url = self.main.MOONSHOT_ENDPOINTS["global"]
        (config_dir / "config.toml").write_text(f'moonshot_api_key = "old"\nmoonshot_base_url = "{global_url}"\n', encoding="utf-8")
        with patch.object(self.main, "detect_moonshot_region", new=self._async_return(None)):
            asyncio.run(self.main.update_providers(self.main.ProviderCredentials(moonshot_api_key="sk-new")))
        self.assertIn(f'moonshot_base_url = "{global_url}"', (config_dir / "config.toml").read_text(encoding="utf-8"))

    @staticmethod
    def _async_return(value):
        async def _inner(*_args, **_kwargs):
            return value
        return _inner

    def test_update_providers_sets_moonshot_model_name(self):
        config_dir = self.main.DATA_DIR / "moneyprinter"
        config_dir.mkdir(parents=True, exist_ok=True)
        (config_dir / "config.toml").write_text('moonshot_api_key = "existing"\nmoonshot_model_name = ""\n', encoding="utf-8")
        asyncio.run(self.main.update_providers(self.main.ProviderCredentials(moonshot_model_name="kimi-k2.6")))
        written = (config_dir / "config.toml").read_text(encoding="utf-8")
        self.assertIn('moonshot_model_name = "kimi-k2.6"', written)

    def test_validate_nvidia_key_reports_rejection(self):
        from unittest.mock import AsyncMock, patch
        fake_response = type("FakeResponse", (), {"status_code": 401})()
        with patch("httpx.AsyncClient.post", new=AsyncMock(return_value=fake_response)):
            result = asyncio.run(self.main.validate_provider_key(self.main.ProviderValidation(provider="nvidia", api_key="bad-key")))
        self.assertFalse(result["valid"])

    def test_validate_nvidia_key_uses_probe_timeout_instead_of_blaming_the_key(self):
        import httpx
        from unittest.mock import AsyncMock, patch
        with patch("httpx.AsyncClient.post", new=AsyncMock(side_effect=httpx.ReadTimeout("timed out"))):
            result = asyncio.run(self.main.validate_provider_key(self.main.ProviderValidation(provider="nvidia", api_key="slow-key")))
        self.assertIsNone(result["valid"])
        self.assertIn(str(self.main.NVIDIA_PROBE_TIMEOUT_SECONDS), result["detail"])
        self.assertNotIn("rejeitada", result["detail"])

    def test_validate_nvidia_key_does_not_blame_key_for_retired_model(self):
        from unittest.mock import AsyncMock, patch
        for status, expected in ((200, True), (403, False), (410, None), (404, None), (500, None)):
            fake_response = type("FakeResponse", (), {"status_code": status})()
            with patch("httpx.AsyncClient.post", new=AsyncMock(return_value=fake_response)):
                result = asyncio.run(self.main.validate_provider_key(self.main.ProviderValidation(provider="nvidia", api_key="key")))
            self.assertIs(result["valid"], expected, status)
            if expected is None:
                self.assertNotIn("rejeitada", result["detail"])
        self.assertIn(self.main.NVIDIA_DEFAULT_TEXT_MODEL, self.main.NVIDIA_MODEL_IDS)
        self.assertIn(self.main.NVIDIA_DEFAULT_VISION_MODEL, self.main.NVIDIA_MODEL_IDS)

    def _openrouter_listing(self, data):
        from unittest.mock import AsyncMock, patch
        response = type("R", (), {"status_code": 200, "json": lambda self: {"data": data}})()
        return patch("httpx.AsyncClient.get", new=AsyncMock(return_value=response))

    def test_openrouter_catalog_lists_live_text_models_every_time(self):
        self.addCleanup(self.main._openrouter_catalog_cache.clear)
        data = [
            {"id": "vendor/vision", "name": "Vendor Vision", "pricing": {"prompt": "0.000001", "completion": "0.000002"},
             "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["text"]}},
            {"id": "vendor/painter", "name": "Painter", "architecture": {"input_modalities": ["text"], "output_modalities": ["image"]}},
            {"id": "openrouter/auto", "name": "Auto Router", "pricing": {"prompt": "-1", "completion": "-1"},
             "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["text", "image"]}},
            {"id": "acme/plain", "name": "Acme Plain", "pricing": {"prompt": "0.0000001", "completion": "0.0000002"},
             "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]}},
            {"id": "openrouter/free", "name": "Free Models Router", "pricing": {"prompt": "0", "completion": "0"},
             "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["text"]}},
            {"id": "acme/small:free", "name": "Acme Small", "pricing": {"prompt": "0", "completion": "0"},
             "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]}},
        ]
        with self._openrouter_listing(data) as get:
            first = asyncio.run(self.main.openrouter_model_catalog())
            data.pop(0)  # OpenRouter retires a model
            second = asyncio.run(self.main.openrouter_model_catalog())
        self.assertEqual(get.await_count, 2)
        self.assertNotIn("headers", get.await_args.kwargs)
        # Image-only output is left out; the free router first, then free, then cheapest, unpriced last.
        self.assertEqual([model["id"] for model in first["models"]],
                         ["openrouter/free", "acme/small:free", "acme/plain", "vendor/vision", "openrouter/auto"])
        self.assertEqual([model["capabilities"]["image"] for model in first["models"]], [True, False, False, True, True])
        self.assertEqual([model["label"] for model in first["models"][1:4]],
                         ["Acme Small · grátis", "Acme Plain · US$ 0.30/M tokens", "Vendor Vision · US$ 3.00/M tokens"])
        self.assertEqual([model["id"] for model in second["models"]], ["openrouter/free", "acme/small:free", "acme/plain", "openrouter/auto"])
        self.assertTrue(second["selected_available"])

    def test_validate_openrouter_key_uses_the_key_endpoint(self):
        from unittest.mock import AsyncMock, patch
        for status, expected in ((200, True), (401, False), (500, None)):
            with patch("httpx.AsyncClient.get", new=AsyncMock(return_value=type("R", (), {"status_code": status})())) as get:
                result = asyncio.run(self.main.validate_provider_key(self.main.ProviderValidation(provider="openrouter", api_key="sk-or-key")))
            self.assertIs(result["valid"], expected, status)
            self.assertTrue(get.await_args.args[0].endswith("/key"))

    def test_switching_to_openrouter_points_gateway_turbo_and_curation_at_it(self):
        from fastapi import HTTPException
        self.addCleanup(self.main._openrouter_catalog_cache.clear)
        config_dir = self.main.DATA_DIR / "moneyprinter"
        config_dir.mkdir(parents=True, exist_ok=True)
        (config_dir / "config.toml").write_text('llm_provider = "moonshot"\n', encoding="utf-8")
        with self.assertRaises(HTTPException) as missing_key:
            asyncio.run(self.main.update_providers(self.main.ProviderCredentials(llm_provider="openrouter")))
        self.assertEqual(missing_key.exception.status_code, 409)
        with self._openrouter_listing([
            {"id": "acme/plain", "name": "Acme", "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]}},
        ]):
            asyncio.run(self.main.openrouter_model_catalog())
        with self.assertRaises(HTTPException) as unlisted:
            asyncio.run(self.main.update_providers(self.main.ProviderCredentials(openrouter_text_model="gone/model")))
        self.assertEqual(unlisted.exception.status_code, 422)
        response = asyncio.run(self.main.update_providers(self.main.ProviderCredentials(
            llm_provider="openrouter", openrouter_api_key="sk-or-secret", openrouter_text_model="acme/plain",
        )))
        written = (config_dir / "config.toml").read_text(encoding="utf-8")
        for line in ('llm_provider = "openai"', 'openai_api_key = "sk-or-secret"', f'openai_base_url = "{self.main.OPENROUTER_BASE_URL}"',
                     'openai_model_name = "acme/plain"', 'openrouter_vision = "false"'):
            self.assertIn(line, written)
        self.assertTrue(response["openrouter"])
        self.assertNotIn("sk-or-secret", json.dumps(response))
        self.assertEqual(self.main.llm_config(), ("openrouter", self.main.OPENROUTER_BASE_URL, "sk-or-secret", "acme/plain"))
        from gateway import visual_specialists
        with self.assertRaises(HTTPException) as no_vision:
            visual_specialists.vision_model()
        self.assertEqual(no_vision.exception.status_code, 409)

    def _openrouter_catalogs(self):
        """Fake OpenRouter catalogs: /models (text+vision), /images/models and /videos/models."""
        import httpx
        from unittest.mock import AsyncMock, patch
        listings = {
            "/models": [
                {"id": "acme/writer", "name": "Writer", "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]}},
                {"id": "acme/eyes", "name": "Eyes", "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["text"]}},
            ],
            "/images/models": [{"id": "acme/painter", "name": "Painter"}],
            "/videos/models": [{"id": "acme/director", "name": "Director", "supported_durations": [4, 8],
                                "supported_aspect_ratios": ["9:16", "16:9"], "supported_resolutions": ["720p", "1080p"]}],
        }

        async def get(url, *args, **kwargs):
            path = url.split("/api/v1", 1)[1]
            return httpx.Response(200, json={"data": listings[path]})
        return patch("httpx.AsyncClient.get", new=AsyncMock(side_effect=get))

    def _openrouter_config(self, extra=""):
        config_dir = self.main.DATA_DIR / "moneyprinter"
        config_dir.mkdir(parents=True, exist_ok=True)
        (config_dir / "config.toml").write_text('openrouter_api_key = "sk-or-secret"\nllm_provider = "moonshot"\n' + extra, encoding="utf-8")
        self.addCleanup(self.main._openrouter_catalog_cache.clear)
        return config_dir / "config.toml"

    def test_function_catalogs_list_only_models_that_serve_each_function(self):
        self._openrouter_config()
        with self._openrouter_catalogs():
            catalogs = {function: asyncio.run(self.main.model_catalog("openrouter", function)) for function in ("text", "vision", "image", "video")}
        self.assertEqual({function: [model["id"] for model in catalog["models"]] for function, catalog in catalogs.items()}, {
            "text": ["acme/eyes", "acme/writer"], "vision": ["acme/eyes"], "image": ["acme/painter"], "video": ["acme/director"],
        })
        self.assertEqual(catalogs["video"]["models"][0]["supported_durations"], [4, 8])
        from fastapi import HTTPException
        with self.assertRaises(HTTPException):
            asyncio.run(self.main.model_catalog("nvidia", "video"))

    def test_one_openrouter_key_serves_four_functions_with_four_models(self):
        import base64
        import httpx
        from unittest.mock import AsyncMock, patch
        config = self._openrouter_config()
        with self._openrouter_catalogs():
            for function in ("text", "vision", "image", "video"):
                asyncio.run(self.main.model_catalog("openrouter", function))
        asyncio.run(self.main.update_providers(self.main.ProviderCredentials(
            llm_provider="openrouter", openrouter_text_model="acme/writer",
            vision_provider="openrouter", vision_model="acme/eyes",
            image_provider="openrouter", image_model="acme/painter",
            video_provider="openrouter", video_model="acme/director",
        )))
        self.assertEqual({function: self.main.function_config(function)[3] for function in ("text", "vision", "image", "video")},
                         {"text": "acme/writer", "vision": "acme/eyes", "image": "acme/painter", "video": "acme/director"})
        self.assertTrue(all(self.main.function_config(function)[2] == "sk-or-secret" for function in ("text", "vision", "image", "video")))
        self.assertIn('openai_model_name = "acme/writer"', config.read_text(encoding="utf-8"))
        readiness = self.main.provider_readiness()
        self.assertEqual(readiness["functions"]["video"], {"provider": "openrouter", "model": "acme/director"})
        self.assertNotIn("sk-or-secret", json.dumps(readiness))
        # Curation judges frames with the Visão model, not the text model.
        from gateway import visual_specialists
        self.assertEqual(visual_specialists.vision_model(), (self.main.OPENROUTER_BASE_URL, "sk-or-secret", "acme/eyes"))
        # Imagem goes to OpenRouter's image API with the scene's aspect ratio.
        image = httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(b"jpeg-bytes").decode()}]})
        with patch.object(self.main, "send_with_retry", new=AsyncMock(return_value=image)) as sent:
            self.assertEqual(asyncio.run(self.main.generate_image("a cat", 768, 1344)), b"jpeg-bytes")
        self.assertTrue(sent.await_args.args[2].endswith("/images"))
        self.assertEqual((sent.await_args.kwargs["json"]["model"], sent.await_args.kwargs["json"]["aspect_ratio"]), ("acme/painter", "9:16"))
        self.assertTrue(self.main.ai_source_ready("ai_images") and self.main.ai_source_ready("ai_video"))

    def test_generate_video_submits_polls_and_downloads(self):
        import httpx
        from unittest.mock import AsyncMock, patch
        from gateway.services import visuals
        self._openrouter_config('video_provider = "openrouter"\nvideo_model = "acme/director"\n')
        states = iter(["pending", "in_progress", "completed"])
        catalog = {"data": [{"id": "acme/director", "supported_durations": [4, 8], "supported_aspect_ratios": ["9:16"], "supported_resolutions": ["720p"]}]}

        async def get(url, *args, **kwargs):
            if url.endswith("/videos/models"):
                return httpx.Response(200, json=catalog)
            if url.endswith("/content"):
                return httpx.Response(200, content=b"mp4-bytes")
            return httpx.Response(200, json={"status": next(states)})
        post = AsyncMock(return_value=httpx.Response(202, json={"id": "job-1", "status": "pending"}))
        with patch("httpx.AsyncClient.get", new=AsyncMock(side_effect=get)), patch("httpx.AsyncClient.post", new=post), \
             patch.object(visuals.asyncio, "sleep", new=AsyncMock()) as slept:
            self.assertEqual(asyncio.run(visuals.generate_video("waves", 5.2, "9:16")), b"mp4-bytes")
        self.assertEqual(post.await_args.kwargs["json"], {"model": "acme/director", "prompt": "waves", "duration": 4, "aspect_ratio": "9:16", "resolution": "720p"})
        self.assertEqual(slept.await_count, 2)

    def test_generate_video_reports_failure_and_timeout(self):
        import httpx
        from fastapi import HTTPException
        from unittest.mock import AsyncMock, patch
        from gateway.services import visuals
        self._openrouter_config('video_provider = "openrouter"\nvideo_model = "acme/director"\n')
        for state, code in (("failed", 502), ("pending", 504)):
            async def get(url, *args, state=state, **kwargs):
                return httpx.Response(200, json={"data": []} if url.endswith("/videos/models") else {"status": state, "error": "quota"})
            with patch("httpx.AsyncClient.get", new=AsyncMock(side_effect=get)), \
                 patch("httpx.AsyncClient.post", new=AsyncMock(return_value=httpx.Response(202, json={"id": "job-1"}))), \
                 patch.object(visuals.asyncio, "sleep", new=AsyncMock()), patch.object(visuals, "VIDEO_TIMEOUT_SECONDS", 20):
                with self.assertRaises(HTTPException) as failed:
                    asyncio.run(visuals.generate_video("waves", 4, "9:16"))
            self.assertEqual(failed.exception.status_code, code, state)

    def test_extract_frames_stops_after_first_ffmpeg_timeout(self):
        import subprocess
        from unittest.mock import patch
        from gateway.services import visuals
        with patch.object(visuals, "run_ffmpeg", side_effect=subprocess.TimeoutExpired(cmd="ffmpeg", timeout=60)) as run:
            frames = visuals._extract_frames(self.main.DATA_DIR / "video.mp4", 10.0, self.main.DATA_DIR)
        self.assertEqual(frames, [])
        run.assert_called_once()

    def test_functions_reject_models_their_catalog_does_not_list(self):
        from fastapi import HTTPException
        self._openrouter_config()
        with self._openrouter_catalogs():
            for function in ("vision", "image", "video"):
                asyncio.run(self.main.model_catalog("openrouter", function))
        for credentials in ({"vision_provider": "openrouter", "vision_model": "acme/writer"},  # text-only model is not a vision model
                            {"image_provider": "openrouter", "image_model": "acme/director"},
                            {"video_model": "acme/director"}):  # a model without a provider
            with self.assertRaises(HTTPException) as rejected:
                asyncio.run(self.main.update_providers(self.main.ProviderCredentials(**credentials)))
            self.assertEqual(rejected.exception.status_code, 422, credentials)

    def test_unset_functions_keep_the_previous_behavior(self):
        self._openrouter_config('cockpit_llm_provider = "openrouter"\nopenrouter_text_model = "acme/writer"\n')
        self.assertEqual(self.main.function_config("vision"), self.main.llm_config())
        self.assertEqual(self.main.function_config("image")[::3], ("nvidia", self.main.NVIDIA_DEFAULT_IMAGE_MODEL))
        self.assertEqual(self.main.function_config("video"), ("", "", "", ""))
        self.assertFalse(self.main.ai_source_ready("ai_video"))

    def test_update_providers_switches_llm_provider_to_nvidia_and_back(self):
        config_dir = self.main.DATA_DIR / "moneyprinter"
        config_dir.mkdir(parents=True, exist_ok=True)
        (config_dir / "config.toml").write_text('llm_provider = "moonshot"\n', encoding="utf-8")
        response = asyncio.run(self.main.update_providers(self.main.ProviderCredentials(
            llm_provider="nvidia", nvidia_api_key="nv-secret", nvidia_text_model="moonshotai/kimi-k3.1-pro",
        )))
        self.assertEqual(response["llm_provider"], "nvidia")
        self.assertNotIn("nv-secret", str(response))
        written = (config_dir / "config.toml").read_text(encoding="utf-8")
        self.assertIn('llm_provider = "openai"', written)
        self.assertIn('openai_api_key = "nv-secret"', written)
        self.assertIn(f'openai_base_url = "{self.main.NVIDIA_BASE_URL}"', written)
        self.assertIn('openai_model_name = "moonshotai/kimi-k3.1-pro"', written)
        self.assertTrue(response["restart_required"])
        self.assertTrue(response["turbo_pending_restart"])

        back = asyncio.run(self.main.update_providers(self.main.ProviderCredentials(llm_provider="moonshot")))
        self.assertEqual(back["llm_provider"], "moonshot")
        self.assertIn('llm_provider = "moonshot"', (config_dir / "config.toml").read_text(encoding="utf-8"))

    def test_update_nvidia_model_syncs_turbo_without_reselecting_provider(self):
        config_dir = self.main.DATA_DIR / "moneyprinter"
        config_dir.mkdir(parents=True, exist_ok=True)
        (config_dir / "config.toml").write_text(
            'cockpit_llm_provider = "nvidia"\nllm_provider = "openai"\nnvidia_api_key = "nv-secret"\n'
            'nvidia_text_model = "z-ai/glm-5.3"\nopenai_model_name = "z-ai/glm-5.3"\n', encoding="utf-8",
        )
        response = asyncio.run(self.main.update_providers(self.main.ProviderCredentials(nvidia_text_model="moonshotai/kimi-k3.1-pro")))
        written = (config_dir / "config.toml").read_text(encoding="utf-8")
        self.assertIn('nvidia_text_model = "moonshotai/kimi-k3.1-pro"', written)
        self.assertIn('openai_model_name = "moonshotai/kimi-k3.1-pro"', written)
        self.assertTrue(response["turbo_pending_restart"])

    def test_update_nvidia_model_accepts_only_models_the_provider_lists(self):
        from fastapi import HTTPException
        config_dir = self.main.DATA_DIR / "moneyprinter"
        config_dir.mkdir(parents=True, exist_ok=True)
        (config_dir / "config.toml").write_text('nvidia_api_key = "nv-secret"\n', encoding="utf-8")
        self.addCleanup(self.main._nvidia_catalog_cache.clear)
        self.main._nvidia_catalog_cache.update({"value": {"models": [{"id": "new/live-model", "available": True}, {"id": "old/retired", "available": False}]}})
        asyncio.run(self.main.update_providers(self.main.ProviderCredentials(nvidia_text_model="new/live-model")))
        for model in ("other/model", "old/retired", "bad model!"):
            with self.assertRaises(HTTPException) as blocked:
                asyncio.run(self.main.update_providers(self.main.ProviderCredentials(nvidia_text_model=model)))
            self.assertEqual(blocked.exception.status_code, 422, model)
        # Without a fetched catalog (e.g. the generation worker process) a well-formed saved id is trusted.
        self.main._nvidia_catalog_cache.clear()
        self.assertEqual(self.main.nvidia_model_or_422("new/live-model"), "new/live-model")

    def test_preselecting_nvidia_model_does_not_request_turbo_restart_while_moonshot_is_active(self):
        config_dir = self.main.DATA_DIR / "moneyprinter"
        config_dir.mkdir(parents=True, exist_ok=True)
        (config_dir / "config.toml").write_text(
            'cockpit_llm_provider = "moonshot"\nllm_provider = "moonshot"\nnvidia_api_key = "nv-secret"\n', encoding="utf-8",
        )
        response = asyncio.run(self.main.update_providers(self.main.ProviderCredentials(nvidia_text_model="moonshotai/kimi-k3.1-pro")))
        self.assertFalse(response["restart_required"])
        self.assertFalse(response["turbo_pending_restart"])

    def test_nvidia_catalog_asks_the_provider_every_time(self):
        from unittest.mock import AsyncMock, patch
        config_dir = self.main.DATA_DIR / "moneyprinter"
        config_dir.mkdir(parents=True, exist_ok=True)
        (config_dir / "config.toml").write_text('nvidia_api_key = "nv-secret"\nnvidia_text_model = "moonshotai/kimi-k3.1-pro"\n', encoding="utf-8")
        self.addCleanup(self.main._nvidia_catalog_cache.clear)
        listing = {"data": [{"id": "unrelated/model"}, {"id": "moonshotai/kimi-k3.1-pro"}]}
        response = type("R", (), {"status_code": 200, "json": lambda self: listing})()
        with patch("httpx.AsyncClient.get", new=AsyncMock(return_value=response)) as get:
            first = asyncio.run(self.main.nvidia_model_catalog())
            listing["data"] = [{"id": "unrelated/model"}]  # the provider retires the selected model
            second = asyncio.run(self.main.nvidia_model_catalog())
        self.assertEqual(get.await_count, 2)
        # Curated models first (with their description), then everything else the provider lists.
        self.assertEqual([model["id"] for model in first["models"]], ["moonshotai/kimi-k3.1-pro", "unrelated/model"])
        self.assertTrue(first["models"][0]["description"])
        self.assertEqual(first["models"][1]["label"], "model")
        self.assertTrue(first["selected_available"])
        # A retired model is not offered, not even the saved one; the UI is told so it can warn.
        self.assertEqual([model["id"] for model in second["models"]], ["unrelated/model"])
        self.assertEqual((second["selected_model"], second["selected_available"]), ("moonshotai/kimi-k3.1-pro", False))

    def test_nvidia_catalog_offers_nothing_when_the_provider_cannot_be_reached(self):
        import httpx
        from unittest.mock import AsyncMock, patch
        self.addCleanup(self.main._nvidia_catalog_cache.clear)
        with patch("httpx.AsyncClient.get", new=AsyncMock(side_effect=httpx.ConnectError("offline"))) as get:
            catalog = asyncio.run(self.main.nvidia_model_catalog())
        self.assertEqual(get.await_args.kwargs["headers"], {})
        self.assertEqual((catalog["catalog_status"], catalog["models"]), ("unavailable", []))

    def test_moonshot_catalog_lists_provider_models(self):
        from unittest.mock import AsyncMock, patch
        config_dir = self.main.DATA_DIR / "moneyprinter"
        config_dir.mkdir(parents=True, exist_ok=True)
        (config_dir / "config.toml").write_text(
            'moonshot_api_key = "mk"\nmoonshot_base_url = "https://api.moonshot.ai/v1"\nmoonshot_model_name = "kimi-k2.5"\n',
            encoding="utf-8",
        )
        response = type("R", (), {"status_code": 200, "json": lambda self: {"data": [{"id": "kimi-k2.5"}, {"id": "moonshot-v1-128k"}]}})()
        with patch("httpx.AsyncClient.get", new=AsyncMock(return_value=response)):
            catalog = asyncio.run(self.main.moonshot_model_catalog())
        self.assertEqual(catalog["catalog_status"], "available")
        self.assertEqual([model["id"] for model in catalog["models"]], ["kimi-k2.5", "moonshot-v1-128k"])
        self.assertEqual(catalog["selected_model"], "kimi-k2.5")

    def test_nvidia_profiles_and_test_request_are_model_specific(self):
        kimi = self.main.nvidia_chat_body("moonshotai/kimi-k3.1-pro", "oi", "json")
        nemotron = self.main.nvidia_chat_body("nvidia/nemotron-3.5-lightning-30b-a3b", "oi", "script")
        glm = self.main.nvidia_chat_body("z-ai/glm-5.3-flash", "oi", "outline")
        self.assertEqual((kimi["temperature"], kimi["reasoning_effort"], kimi["max_tokens"]), (1, "max", 2048))
        self.assertEqual(nemotron["chat_template_kwargs"], {"enable_thinking": True})
        self.assertEqual(nemotron["reasoning_budget"], 8192)
        self.assertEqual((glm["temperature"], glm["top_p"], glm["max_tokens"]), (0.5, 1, 4096))
        self.assertFalse(kimi["stream"])
        fast_kimi = self.main.nvidia_chat_body("moonshotai/kimi-k3.1-pro", "oi", "script", max_tokens=1200, fast_script=True)
        fast_nemotron = self.main.nvidia_chat_body("nvidia/nemotron-3.5-lightning-30b-a3b", "oi", "script", max_tokens=1200, fast_script=True)
        diffusiongemma = self.main.nvidia_chat_body("google/diffusiongemma-26b-a4b-it", "oi", "script")
        diffusiongemma_json = self.main.nvidia_chat_body("google/diffusiongemma-26b-a4b-it", "oi", "json")
        self.assertEqual((fast_kimi["reasoning_effort"], fast_kimi["max_tokens"]), ("medium", 1200))
        self.assertEqual(fast_nemotron["reasoning_budget"], 1200)
        self.assertEqual(diffusiongemma["chat_template_kwargs"], {"enable_thinking": True})
        self.assertEqual(diffusiongemma_json["chat_template_kwargs"], {"enable_thinking": False})

    def test_nvidia_test_model_returns_sanitized_success(self):
        from unittest.mock import AsyncMock, patch
        config_dir = self.main.DATA_DIR / "moneyprinter"
        config_dir.mkdir(parents=True, exist_ok=True)
        (config_dir / "config.toml").write_text('nvidia_api_key = "nv-secret"\n', encoding="utf-8")
        response = type("R", (), {"status_code": 200})()
        with patch("httpx.AsyncClient.post", new=AsyncMock(return_value=response)) as post:
            result = asyncio.run(self.main.test_nvidia_model(self.main.NvidiaModelTest(model="moonshotai/kimi-k3.1-pro")))
        self.assertTrue(result["ok"])
        self.assertNotIn("nv-secret", str(result))
        self.assertEqual(post.call_args.kwargs["json"]["max_tokens"], 16)
        self.assertNotIn("reasoning_effort", post.call_args.kwargs["json"])

    def test_nvidia_test_model_reports_a_bounded_timeout(self):
        from unittest.mock import AsyncMock, patch
        config_dir = self.main.DATA_DIR / "moneyprinter"
        config_dir.mkdir(parents=True, exist_ok=True)
        (config_dir / "config.toml").write_text('nvidia_api_key = "nv-secret"\n', encoding="utf-8")
        with patch("httpx.AsyncClient.post", new=AsyncMock(side_effect=asyncio.TimeoutError)):
            result = asyncio.run(self.main.test_nvidia_model(self.main.NvidiaModelTest(model="moonshotai/kimi-k3.1-pro")))
        self.assertFalse(result["ok"])
        self.assertIn("90 segundos", result["detail"])

    def test_update_providers_requires_nvidia_key_before_switching(self):
        from fastapi import HTTPException
        config_dir = self.main.DATA_DIR / "moneyprinter"
        config_dir.mkdir(parents=True, exist_ok=True)
        (config_dir / "config.toml").write_text('llm_provider = "moonshot"\n', encoding="utf-8")
        with self.assertRaises(HTTPException) as blocked:
            asyncio.run(self.main.update_providers(self.main.ProviderCredentials(llm_provider="nvidia")))
        self.assertEqual(blocked.exception.status_code, 409)

    def test_llm_chat_sends_json_response_format_only_for_moonshot(self):
        from unittest.mock import AsyncMock, patch
        config_dir = self.main.DATA_DIR / "moneyprinter"
        config_dir.mkdir(parents=True, exist_ok=True)
        fake_response = type("R", (), {"status_code": 200, "json": lambda self: {"choices": [{"message": {"content": "ok"}}]}})()

        (config_dir / "config.toml").write_text('moonshot_api_key = "mk"\n', encoding="utf-8")
        with patch.object(self.main, "send_with_retry", new=AsyncMock(return_value=fake_response)) as send:
            asyncio.run(self.main.llm_chat("prompt", json_mode=True))
        self.assertIn("response_format", send.call_args.kwargs["json"])

        (config_dir / "config.toml").write_text('cockpit_llm_provider = "nvidia"\nnvidia_api_key = "nk"\n', encoding="utf-8")
        with patch.object(self.main, "send_with_retry", new=AsyncMock(return_value=fake_response)) as send:
            asyncio.run(self.main.llm_chat("prompt", json_mode=True))
        self.assertNotIn("response_format", send.call_args.kwargs["json"])
        self.assertEqual(send.call_args.args[2], f"{self.main.NVIDIA_BASE_URL}/chat/completions")

    def test_build_turbo_payload_passes_video_params_and_drops_the_rest(self):
        payload = self.main.build_turbo_payload(" tema ", "", {
            "video_concat_mode": "sequential", "voice_rate": 1.2, "bgm_type": "random",
            "video_transition_mode": "", "video_terms": "", "subtitle_provider": "edge", "n_threads": 4,
            "paragraph_number": 20, "video_clip_duration": 0, "video_count": "2",
        })
        self.assertEqual(payload["n_threads"], 4)
        self.assertEqual(payload["paragraph_number"], 10)
        self.assertEqual(payload["video_clip_duration"], 1)
        self.assertEqual(payload["video_count"], 2)
        self.assertEqual(payload["video_subject"], "tema")
        self.assertEqual(payload["font_name"], "Arial.ttf")
        self.assertEqual(payload["video_concat_mode"], "sequential")
        self.assertEqual(payload["voice_rate"], 1.2)
        self.assertNotIn("video_transition_mode", payload)
        self.assertNotIn("video_terms", payload)
        self.assertNotIn("subtitle_provider", payload)

    def test_sse_message_uses_real_line_breaks(self):
        self.assertEqual(self.main.sse_message("job.updated", '{"a":1}'), 'event: job.updated\ndata: {"a":1}\n\n')

    def test_turbo_relative_path_strips_tasks_uri_wrapping(self):
        self.assertEqual(self.main.turbo_relative_path("/tasks/abc123/final-1.mp4"), "abc123/final-1.mp4")
        self.assertEqual(self.main.turbo_relative_path("http://127.0.0.1:8080/tasks/abc123/final-1.mp4"), "abc123/final-1.mp4")
        self.assertEqual(self.main.turbo_relative_path("abc123/final-1.mp4"), "abc123/final-1.mp4")

    def test_stale_running_job_marked_interrupted_when_turbo_unreachable(self):
        self.main.TURBO_BASE_URL = "http://127.0.0.1:1"  # nothing listens here
        with self.main.database() as db:
            db.execute(
                "INSERT INTO projects VALUES ('p1', 'Projeto', '', 'pt-BR', '', '{}', '{}', ?, ?, NULL)",
                (self.main.now(), self.main.now()),
            )
            db.execute(
                "INSERT INTO video_jobs(id, project_id, turbo_task_id, subject, request_json, state, progress, created_at, updated_at) VALUES (?, 'p1', 'task-1', 'assunto', '{}', 'running', 10, ?, ?)",
                ("job-1", self.main.now(), self.main.now()),
            )
        asyncio.run(self.main.reconcile_stale_jobs())
        with self.main.database() as db:
            row = db.execute("SELECT state, error FROM video_jobs WHERE id='job-1'").fetchone()
        self.assertEqual(row["state"], "interrupted")
        self.assertTrue(row["error"])

    def test_cancel_job_stops_only_active_jobs(self):
        from unittest.mock import AsyncMock, patch
        from fastapi import HTTPException
        with self.main.database() as db:
            db.execute("INSERT INTO projects VALUES ('p1', 'Projeto', '', 'pt-BR', '', '{}', '{}', ?, ?, NULL)", (self.main.now(), self.main.now()))
            db.execute(
                "INSERT INTO video_jobs(id, project_id, turbo_task_id, subject, request_json, state, progress, created_at, updated_at) VALUES ('job-1', 'p1', 'task-1', 'assunto', '{}', 'running', 40, ?, ?)",
                (self.main.now(), self.main.now()),
            )
        fake_response = type("FakeResponse", (), {"status_code": 200, "json": lambda self: {}, "text": ""})()
        with patch("httpx.AsyncClient.send", new=AsyncMock(return_value=fake_response)):
            result = asyncio.run(self.main.cancel_job("job-1"))
        self.assertEqual(result["state"], "interrupted")
        self.assertEqual(result["error"], "Cancelado pelo usuário")
        # already interrupted (or any non-active state) can't be cancelled again
        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(self.main.cancel_job("job-1"))
        self.assertEqual(ctx.exception.status_code, 409)

    def test_youtube_metadata_is_cleaned_and_validated(self):
        value, errors, warnings = self.main.normalize_youtube_metadata({
            "title": "<b>" + "x" * 150, "description": "linha 1\nlinha 2\x00", "tags": ["#ia", "IA", "fatos curtos", "", "ciência"],
        })
        self.assertEqual(errors, [])
        self.assertEqual(len(value["title"]), 100)
        self.assertNotIn("<", value["title"])
        self.assertEqual(value["description"], "linha 1\nlinha 2")
        self.assertEqual(value["tags"], ["ia", "fatos curtos", "ciência"])
        self.assertEqual(warnings, [])
        _, errors, _ = self.main.normalize_youtube_metadata({"title": "  ", "language": "Português"})
        self.assertEqual(len(errors), 2)
        tags, _, _ = self.main.normalize_youtube_metadata({"title": "t", "tags": ",".join(f"tag{i:03d}" for i in range(100))})
        self.assertEqual(len(tags["tags"]), 30)

    def test_retry_never_repeats_a_request_that_may_have_been_processed(self):
        import httpx
        request = httpx.Request("POST", "http://turbo")
        self.assertTrue(self.main.is_retryable("POST", exc=httpx.ConnectError("down", request=request)))
        self.assertFalse(self.main.is_retryable("POST", exc=httpx.ReadTimeout("slow", request=request)))
        self.assertTrue(self.main.is_retryable("GET", exc=httpx.ReadTimeout("slow", request=request)))
        self.assertFalse(self.main.is_retryable("POST", status=503))
        self.assertTrue(self.main.is_retryable("POST", status=429))
        self.assertTrue(self.main.is_retryable("GET", status=503))
        self.assertFalse(self.main.is_retryable("GET", status=404))

    def _completed_job(self, channel_id=None):
        with self.main.database() as db:
            db.execute("INSERT INTO projects VALUES ('p1', 'Projeto', '', 'pt-BR', '', '{}', '{}', ?, ?, NULL)", (self.main.now(), self.main.now()))
            db.execute(
                "INSERT INTO video_jobs(id, project_id, turbo_task_id, subject, request_json, state, progress, created_at, updated_at, channel_id) VALUES ('job-1', 'p1', 'task-1', 'assunto', '{}', 'completed', 100, ?, ?, ?)",
                (self.main.now(), self.main.now(), channel_id),
            )
            db.execute("INSERT INTO artifacts VALUES ('a1', 'job-1', 'video', 'task-1/final-1.mp4', 'final-1.mp4', ?)", (self.main.now(),))
            if channel_id:  # same pending target create_job records for a channel picked at generation time
                db.execute(
                    "INSERT INTO publications(id, job_id, platform, channel_id, state, created_at, updated_at) SELECT 'pub-' || id, 'job-1', platform, id, 'pending', ?, ? FROM channels WHERE id=?",
                    (self.main.now(), self.main.now(), channel_id),
                )

    def test_approval_requires_valid_metadata(self):
        from fastapi import HTTPException
        self._completed_job()
        with self.assertRaises(HTTPException) as blocked:
            self.main.approve_job("job-1")
        self.assertEqual(blocked.exception.status_code, 409)
        self.main.put_metadata("job-1", self.main.MetadataInput(title="Título", description="d", tags="a,b,c"))
        self.assertEqual(self.main.approve_job("job-1")["state"], "approved")

    def test_thumbnail_generation_uses_associated_channel_and_persists_artifact(self):
        from unittest.mock import AsyncMock
        channel_id = self._channel()
        self._completed_job(channel_id)
        with self.main.database() as db:
            db.execute("UPDATE channels SET visual_style='cinematic blue', thumbnail_prompt='Close-up' WHERE id=?", (channel_id,))
        with patch.object(self.main, "generate_image", new=AsyncMock(return_value=b"jpeg-bytes")) as generate:
            job = asyncio.run(self.main.create_thumbnail("job-1", self.main.ThumbnailInput(channel_id=channel_id)))
        self.assertIsNotNone(job["thumbnail_updated_at"])
        self.assertTrue(self.main.thumbnail_path("job-1").is_file())
        prompt = generate.await_args.args[0]
        self.assertIn("Close-up", prompt)
        self.assertIn("cinematic blue", prompt)

    def test_thumbnail_scene_is_written_from_the_topic_title_and_script(self):
        channel_id = self._channel()
        self._completed_job(channel_id)
        self.main.put_metadata("job-1", self.main.MetadataInput(title="Polvos são gênios", description="d", tags="a,b,c"))
        with self.main.database() as db:
            db.execute("UPDATE video_jobs SET script='O polvo tem nove cérebros.'")
        asked = []

        async def fake_chat(prompt, json_mode=False):
            asked.append(prompt)
            return '  "an octopus\nsolving a puzzle"  '

        with patch.object(self.main, "llm_chat", new=fake_chat):
            scene = asyncio.run(self.main.thumbnail_scene("assunto", "Polvos são gênios", "O polvo tem nove cérebros."))
        self.assertEqual(scene, "an octopus solving a puzzle")  # quotes and line breaks cleaned
        self.assertTrue(all(part in asked[0] for part in ("assunto", "Polvos são gênios", "nove cérebros")))

    def test_thumbnail_falls_back_to_the_title_when_the_scene_llm_fails(self):
        from unittest.mock import AsyncMock
        from fastapi import HTTPException
        channel_id = self._channel()
        self._completed_job(channel_id)
        self.main.put_metadata("job-1", self.main.MetadataInput(title="Meu Título", description="d", tags="a,b,c"))

        async def broken_chat(prompt, json_mode=False):
            raise HTTPException(status_code=502, detail="LLM fora do ar")

        with patch.object(self.main, "generate_image", new=AsyncMock(return_value=b"jpeg-bytes")) as generate, \
                patch.object(self.main, "llm_chat", new=broken_chat):
            asyncio.run(self.main.create_thumbnail("job-1", self.main.ThumbnailInput(channel_id=channel_id)))
        self.assertTrue(generate.await_args.args[0].endswith("about: Meu Título"))  # the thumbnail still comes out

    def _running_job_that_turbo_finished(self, channel_id=None):
        self._completed_job(channel_id)
        with self.main.database() as db:
            db.execute("UPDATE video_jobs SET state='running', script='roteiro do vídeo'")

        async def fake_turbo(method, path, **kwargs):
            return type("Response", (), {"json": lambda self: {"data": {"state": "done", "videos": ["/tasks/task-1/final-1.mp4"]}}})()

        return fake_turbo

    def _reconcile_twice(self, fake_turbo, generate_image, configured=True):
        from unittest.mock import patch as _patch
        if configured:
            self._write_config('nvidia_api_key = "nv-secret"\n')

        async def go():
            first = await self.main.reconcile_job("job-1")
            await self.main.reconcile_job("job-1")  # a second look at the same finished job (the SSE polls repeatedly)
            await asyncio.gather(*self.main.background_tasks)
            return first

        with _patch.object(self.main, "turbo_request", new=fake_turbo), _patch.object(self.main, "generate_image", new=generate_image), \
                _patch.object(self.main, "llm_chat", new=self._async_return("a scene")):
            return asyncio.run(go())

    def test_completion_generates_exactly_one_thumbnail_automatically(self):
        from unittest.mock import AsyncMock
        calls = []

        async def fake_image(prompt, *size):
            calls.append(prompt)
            return b"jpeg"

        job = self._reconcile_twice(self._running_job_that_turbo_finished(), fake_image)
        self.assertEqual(job["state"], "completed")
        self.assertEqual(len(calls), 1)
        with self.main.database() as db:
            self.assertEqual(db.execute("SELECT thumbnail_state FROM video_jobs").fetchone()["thumbnail_state"], "done")
        self.assertEqual(self.main.thumbnail_path("job-1").read_bytes(), b"jpeg")

    def test_no_automatic_thumbnail_without_a_configured_image_provider(self):
        calls = []

        async def fake_image(prompt, *size):
            calls.append(prompt)
            return b"jpeg"

        self._reconcile_twice(self._running_job_that_turbo_finished(), fake_image, configured=False)
        self.assertEqual(calls, [])
        self.assertFalse(self.main.thumbnail_path("job-1").exists())

    def test_finished_videos_get_no_retroactive_thumbnail(self):
        self._completed_job()  # already completed before this reconcile
        calls = []

        async def fake_image(prompt, *size):
            calls.append(prompt)
            return b"jpeg"

        async def fake_turbo(method, path, **kwargs):
            return type("Response", (), {"json": lambda self: {"data": {"state": "done", "videos": ["/tasks/task-1/final-1.mp4"]}}})()

        self._reconcile_twice(fake_turbo, fake_image)
        self.assertEqual(calls, [])

    def test_failed_automatic_thumbnail_is_recorded_and_never_fails_the_video(self):
        from fastapi import HTTPException

        async def broken_image(prompt, *size):
            raise HTTPException(status_code=502, detail="NVIDIA respondeu 500")

        job = self._reconcile_twice(self._running_job_that_turbo_finished(), broken_image)
        self.assertEqual(job["state"], "completed")
        with self.main.database() as db:
            row = db.execute("SELECT state, thumbnail_state, thumbnail_error FROM video_jobs").fetchone()
        self.assertEqual((row["state"], row["thumbnail_state"]), ("completed", "failed"))
        self.assertIn("NVIDIA respondeu 500", row["thumbnail_error"])

    def test_concurrent_automatic_runs_claim_the_thumbnail_once(self):
        channel_id = self._channel()
        self._completed_job(channel_id)
        calls = []

        async def slow_image(prompt, *size):
            calls.append(prompt)
            await asyncio.sleep(0.05)
            return b"jpeg"

        async def both():
            await asyncio.gather(self.main.auto_thumbnail("job-1"), self.main.auto_thumbnail("job-1"))

        with patch.object(self.main, "generate_image", new=slow_image), patch.object(self.main, "llm_chat", new=self._async_return("a scene")):
            asyncio.run(both())
        self.assertEqual(len(calls), 1)

    def test_job_language_follows_the_youtube_channel_not_the_stale_column(self):
        # Regression: video_jobs.channel_id is never written by create_job (only by the
        # pre-multi-channel migration backfill), so job_language must resolve the channel
        # via publications, not that column.
        channel_id = self._channel()
        with self.main.database() as db:
            db.execute("UPDATE channels SET language='en-US' WHERE id=?", (channel_id,))
        self._completed_job()  # as create_job leaves it: video_jobs.channel_id stays NULL
        with self.main.database() as db:
            db.execute(
                "INSERT INTO publications(id, job_id, platform, channel_id, state, created_at, updated_at) VALUES ('pub-1', 'job-1', 'youtube', ?, 'pending', ?, ?)",
                (channel_id, self.main.now(), self.main.now()),
            )
        with self.main.database() as db:
            job = self.main.job_row_or_404(db, "job-1")
            self.assertIsNone(job["channel_id"])
            self.assertEqual(self.main.job_language(db, job), "en-US")

    def test_job_language_falls_back_to_the_project_when_no_channel_was_picked(self):
        self._completed_job()  # no channel picked at all: falls back to the project's language
        with self.main.database() as db:
            job = self.main.job_row_or_404(db, "job-1")
            self.assertEqual(self.main.job_language(db, job), "pt-BR")

    def _channel(self, platform="youtube", status="connected", external_id="UC1"):
        with self.main.database() as db:
            db.execute(
                "INSERT INTO channels(id, platform, name, external_id, status, created_at, updated_at) VALUES ('ch-1', ?, 'Canal', ?, ?, ?, ?)",
                (platform, external_id, status, self.main.now(), self.main.now()),
            )
        token = self.main.youtube_token_file("ch-1")
        token.parent.mkdir(parents=True, exist_ok=True)
        token.write_text("{}", encoding="utf-8")
        return "ch-1"

    def _approved_job(self, channel_id=None):
        self._completed_job(channel_id)
        self.main.put_metadata("job-1", self.main.MetadataInput(title="Título", description="d", tags="a,b,c"))
        self.main.approve_job("job-1")

    def _publication(self):
        with self.main.database() as db:
            return db.execute("SELECT * FROM publications WHERE job_id='job-1'").fetchone()

    def test_publish_uploads_once_and_blocks_after_unknown_outcome(self):
        from unittest.mock import patch
        from fastapi import HTTPException
        self._approved_job(self._channel())

        with patch.object(self.main, "download_turbo_file", new=self._async_return(None)), \
                patch.object(self.main, "youtube_credentials", return_value=object()), \
                patch.object(self.main, "youtube_upload", side_effect=ConnectionResetError("reset")):
            with self.assertRaises(HTTPException):
                asyncio.run(self.main.publish_job("job-1"))
        self.assertEqual(self._publication()["state"], "reconciliation_required")

        with self.assertRaises(HTTPException) as blocked:
            asyncio.run(self.main.publish_job("job-1"))
        self.assertEqual(blocked.exception.status_code, 409)

        with patch.object(self.main, "download_turbo_file", new=self._async_return(None)), \
                patch.object(self.main, "youtube_credentials", return_value=object()) as credentials, \
                patch.object(self.main, "youtube_upload", return_value="yt123") as upload:
            job = asyncio.run(self.main.publish_job("job-1", self.main.PublishInput(confirm_not_uploaded=True)))
        self.assertEqual(credentials.call_args.args[0], "ch-1")
        self.assertEqual(upload.call_args.args[2]["title"], "Título")
        self.assertEqual(upload.call_args.args[5], self.main.thumbnail_path("job-1"))
        self.assertEqual(job["publications"][0]["external_id"], "yt123")
        self.assertEqual(self._publication()["state"], "published")
        self.assertEqual(self._publication()["attempts"], 2)

    def test_publish_needs_a_connected_channel(self):
        from fastapi import HTTPException
        self._approved_job()
        with self.assertRaises(HTTPException) as missing:
            asyncio.run(self.main.publish_job("job-1"))
        self.assertIn("canal", missing.exception.detail)
        self._channel(status="expired")
        with self.assertRaises(HTTPException) as expired:
            asyncio.run(self.main.publish_job("job-1", self.main.PublishInput(channel_ids=["ch-1"])))
        self.assertEqual(expired.exception.status_code, 409)
        self.assertIsNone(self._publication())

    def test_create_job_rejects_expired_channel_before_rendering(self):
        from unittest.mock import patch
        from fastapi import HTTPException
        self._completed_job()
        self._channel(status="expired")
        with patch.object(self.main, "turbo_request") as turbo, self.assertRaises(HTTPException) as rejected:
            asyncio.run(self.main.create_job("p1", self.main.JobCreate(subject="tema", channel_ids=["ch-1"])))
        self.assertEqual(rejected.exception.status_code, 409)
        turbo.assert_not_called()

    def test_reconnecting_a_youtube_channel_updates_instead_of_duplicating(self):
        info = {"external_id": "UC9", "name": "Meu Canal", "handle": "@meucanal", "stats": {"followers": 10, "videos": 2, "views": 99}}
        first = self.main.save_youtube_channel(info, {"niche": "fatos", "language": "pt-BR"})
        second = self.main.save_youtube_channel({**info, "name": "Novo Nome"}, {"niche": "", "language": "en-US"})
        channels = self.main.list_channels()
        self.assertEqual(first, second)
        self.assertEqual(len(channels), 1)
        self.assertEqual((channels[0]["name"], channels[0]["niche"], channels[0]["language"]), ("Novo Nome", "fatos", "pt-BR"))
        asyncio.run(self.main.delete_channel(first))
        self.assertNotEqual(self.main.save_youtube_channel(info, {}), first)  # a deleted channel can be connected again

    def test_youtube_channel_creation_keeps_personalization(self):
        info = {"external_id": "UC-persona", "name": "Canal", "handle": "@canal", "stats": {}}
        channel_id = self.main.save_youtube_channel(info, {
            "persona": "Narrador direto", "visual_style": "cinematic blue", "image_source": "ai_images",
            "thumbnail_prompt": "Close-up e alto contraste",
        })
        with self.main.database() as db:
            channel = self.main.row_as_channel(db.execute("SELECT * FROM channels WHERE id=?", (channel_id,)).fetchone())
        self.assertEqual((channel["persona"], channel["visual_style"], channel["image_source"], channel["thumbnail_prompt"]),
                         ("Narrador direto", "cinematic blue", "ai_images", "Close-up e alto contraste"))

    def test_tiktok_channel_creation_keeps_personalization(self):
        with patch.object(self.main, "upload_post_request", new=self._async_return({})), \
                patch.object(self.main, "upload_post_connect_link", new=self._async_return("https://upload.example.test/login")):
            result = asyncio.run(self.main.tiktok_connect(self.main.ChannelConnect(
                persona="Narrador direto", visual_style="cinematic blue", image_source="stock", thumbnail_prompt="Close-up",
            )))
        self.assertEqual((result["channel"]["persona"], result["channel"]["visual_style"], result["channel"]["image_source"], result["channel"]["thumbnail_prompt"]),
                         ("Narrador direto", "cinematic blue", "stock", "Close-up"))

    def test_tiktok_publish_waits_for_upload_post_then_completes(self):
        from unittest.mock import patch
        self._approved_job(self._channel(platform="tiktok", external_id="mp-abc"))
        with patch.object(self.main, "download_turbo_file", new=self._async_return(None)), \
                patch.object(self.main, "tiktok_upload", new=self._async_return(("req-1", "processing"))):
            asyncio.run(self.main.publish_job("job-1"))
        self.assertEqual((self._publication()["platform"], self._publication()["state"], self._publication()["external_id"]), ("tiktok", "processing", "req-1"))
        done = {"status": "completed", "results": [{"platform": "tiktok", "success": True, "post_url": "https://tiktok.com/@x/video/1"}]}
        with patch.object(self.main, "upload_post_request", new=self._async_return(done)):
            asyncio.run(self.main.reconcile_publications("job-1"))
        self.assertEqual((self._publication()["state"], self._publication()["external_id"]), ("published", "https://tiktok.com/@x/video/1"))
        self.assertEqual(self.main.map_upload_post_status({"status": "failed", "message": "banido"})[:3:2], ("failed", "banido"))
        self.assertEqual(self.main.map_upload_post_status({"status": "in_progress", "results": [{"platform": "tiktok", "success": False}]})[0], "processing")

    def _connected(self, *channels):
        with self.main.database() as db:
            for channel_id, platform in channels:
                db.execute(
                    "INSERT INTO channels(id, platform, name, external_id, status, created_at, updated_at) VALUES (?, ?, ?, ?, 'connected', ?, ?)",
                    (channel_id, platform, channel_id, channel_id, self.main.now(), self.main.now()),
                )

    def test_create_job_locks_the_format_and_records_channel_targets(self):
        from unittest.mock import patch
        from fastapi import HTTPException
        self._completed_job()
        self._connected(("yt", "youtube"), ("tt", "tiktok"), ("yt2", "youtube"))
        sent = []

        async def fake_turbo(method, path, **kwargs):
            if path == "/api/v1/scripts":
                return type("Response", (), {"json": lambda self: {"data": {"video_script": " ".join(["narracao"] * 225)}}})()
            sent.append(kwargs["json"])
            return type("Response", (), {"json": lambda self: {"data": {"task_id": f"t{len(sent)}"}}})()

        with patch.object(self.main, "turbo_request", new=fake_turbo):
            short = asyncio.run(self.main.create_job("p1", self.main.JobCreate(subject="s", format="short", channel_ids=["yt", "tt"], settings={"video_aspect": "16:9", "video_terms": "term"})))
            long = asyncio.run(self.main.create_job("p1", self.main.JobCreate(subject="l", format="long", settings={"video_count": 3})))
            for format, channel_ids in (("long", ["tt"]), ("short", ["yt", "yt2"])):
                with self.assertRaises(HTTPException) as rejected:
                    asyncio.run(self.main.create_job("p1", self.main.JobCreate(subject="x", format=format, channel_ids=channel_ids)))
                self.assertEqual(rejected.exception.status_code, 409)
        self.assertEqual(len(sent), 2)  # rejected picks never reach Turbo
        self.assertEqual((sent[0]["video_aspect"], sent[1]["video_aspect"], sent[1]["video_count"]), ("9:16", "16:9", 1))
        self.assertEqual(sent[0]["subtitle_position"], "bottom")
        self.assertEqual((short["format"], long["format"]), ("short", "long"))
        self.assertEqual(sorted((p["platform"], p["state"]) for p in short["publications"]), [("tiktok", "pending"), ("youtube", "pending")])

    def test_channel_profile_overrides_project_but_job_settings_can_override_it(self):
        from unittest.mock import patch
        self._completed_job()
        self._connected(("yt", "youtube"))
        self.main.patch_channel("yt", self.main.ChannelPatch(voice_name="pt-BR-AntonioNeural", subtitle_enabled=False, font_size=62))
        async def fake_turbo(_method, _path, **kwargs):
            if _path == "/api/v1/scripts":
                return type("Response", (), {"json": lambda self: {"data": {"video_script": " " .join(["narracao"] * 225)}}})()
            return type("Response", (), {"json": lambda self: {"data": {"task_id": "profile-job"}}})()
        with patch.object(self.main, "turbo_request", new=fake_turbo):
            job = asyncio.run(self.main.create_job("p1", self.main.JobCreate(
                subject="tema", format="short", channel_ids=["yt"],
                settings={"voice_name": "pt-BR-FranciscaNeural", "font_size": 70, "video_terms": "term"},
            )))
        with self.main.database() as db:
            payload = json.loads(db.execute("SELECT request_json FROM video_jobs WHERE id=?", (job["id"],)).fetchone()["request_json"])
        self.assertEqual(payload["voice_name"], "pt-BR-FranciscaNeural")
        self.assertFalse(payload["subtitle_enabled"])
        self.assertEqual(payload["font_size"], 70)

    def test_channel_voice_and_caption_profiles_are_independent_by_format(self):
        from unittest.mock import patch
        self._completed_job()
        self._connected(("yt", "youtube"))
        saved = self.main.patch_channel("yt", self.main.ChannelPatch(video_defaults={
            "short": {"voice_name": "pt-BR-AntonioNeural", "voice_rate": 1.2, "voice_volume": 1.5,
                      "subtitle_enabled": False, "subtitle_position": "center", "font_size": 64},
            "long": {"voice_name": "pt-BR-FranciscaNeural", "voice_rate": 0.8, "voice_volume": 0.6,
                     "subtitle_enabled": True, "subtitle_position": "bottom", "font_size": 48},
        }))
        self.assertEqual((saved["video_defaults"]["short"]["voice_name"], saved["video_defaults"]["long"]["voice_name"]),
                         ("pt-BR-AntonioNeural", "pt-BR-FranciscaNeural"))
        self.assertEqual((saved["video_defaults"]["short"]["subtitle_enabled"], saved["video_defaults"]["long"]["subtitle_enabled"]),
                         (False, True))
        sent = []

        async def fake_turbo(_method, path, **kwargs):
            if path == "/api/v1/videos":
                sent.append(kwargs["json"])
                return type("Response", (), {"json": lambda self: {"data": {"task_id": f"profile-{len(sent)}"}}})()
            return type("Response", (), {"json": lambda self: {"data": {"video_script": " " .join(["narracao"] * 225)}}})()

        with patch.object(self.main, "turbo_request", new=fake_turbo):
            asyncio.run(self.main.create_job("p1", self.main.JobCreate(subject="short", format="short", channel_ids=["yt"], settings={"video_terms": "term"})))
            asyncio.run(self.main.create_job("p1", self.main.JobCreate(subject="long", format="long", channel_ids=["yt"])))
        self.assertEqual([(item["voice_name"], item["voice_rate"], item["subtitle_enabled"], item["subtitle_position"], item["font_size"]) for item in sent], [
            ("pt-BR-AntonioNeural", 1.2, False, "center", 64),
            ("pt-BR-FranciscaNeural", 0.8, True, "bottom", 48),
        ])

    def test_channel_video_profile_overrides_project_but_job_settings_can_override_it(self):
        from unittest.mock import patch
        self._completed_job()
        self._connected(("yt", "youtube"))
        self.main.patch_channel("yt", self.main.ChannelPatch(video_defaults={"short": {
            "paragraph_number": 6, "video_clip_duration": 8, "video_count": 3, "video_concat_mode": "random",
            "video_transition_mode": "FadeIn", "video_clip_speed": 1.2, "bgm_type": "random", "bgm_volume": 0.4,
        }}))
        sent = []

        async def fake_turbo(_method, _path, **kwargs):
            sent.append(kwargs["json"])
            return type("Response", (), {"json": lambda self: {"data": {"task_id": "video-profile-job"}}})()

        with patch.object(self.main, "turbo_request", new=fake_turbo):
            asyncio.run(self.main.create_job("p1", self.main.JobCreate(
                subject="tema", format="short", channel_ids=["yt"],
                settings={"video_clip_duration": 5, "bgm_volume": 0.6},
            )))
        self.assertEqual((sent[0]["video_clip_duration"], sent[0]["video_count"], sent[0]["video_clip_speed"], sent[0]["bgm_volume"]), (5, 3, 1.2, 0.6))
        self.assertEqual(sent[0]["video_aspect"], "9:16")

    def test_multiple_channels_with_different_video_profiles_are_rejected_before_turbo(self):
        from unittest.mock import patch
        from fastapi import HTTPException
        self._completed_job()
        self._connected(("yt", "youtube"), ("tt", "tiktok"))
        self.main.patch_channel("tt", self.main.ChannelPatch(video_defaults={"short": {"video_clip_duration": 8}}))
        with patch.object(self.main, "turbo_request") as turbo, self.assertRaises(HTTPException) as rejected:
            asyncio.run(self.main.create_job("p1", self.main.JobCreate(subject="tema", format="short", channel_ids=["yt", "tt"])))
        self.assertEqual(rejected.exception.status_code, 409)
        self.assertIn("duração do clipe", rejected.exception.detail)
        turbo.assert_not_called()

    def test_multiple_channels_with_different_profiles_are_rejected_before_turbo(self):
        from unittest.mock import patch
        from fastapi import HTTPException
        self._completed_job()
        self._connected(("yt", "youtube"), ("tt", "tiktok"))
        self.main.patch_channel("tt", self.main.ChannelPatch(voice_name="pt-BR-AntonioNeural"))
        with patch.object(self.main, "turbo_request") as turbo, self.assertRaises(HTTPException) as rejected:
            asyncio.run(self.main.create_job("p1", self.main.JobCreate(subject="tema", format="short", channel_ids=["yt", "tt"])))
        self.assertEqual(rejected.exception.status_code, 409)
        self.assertIn("perfis de voz", rejected.exception.detail)
        turbo.assert_not_called()

    def test_migration_backfills_format_and_pending_targets(self):
        now = self.main.now()
        with self.main.database() as db:  # rebuild the pre-split shape: no video_jobs.format, no publications.channel_id
            db.execute("ALTER TABLE video_jobs DROP COLUMN format")
            db.executescript(
                "DROP TABLE publications; CREATE TABLE publications (id TEXT PRIMARY KEY, job_id TEXT NOT NULL, platform TEXT NOT NULL, state TEXT NOT NULL, "
                "attempts INTEGER NOT NULL DEFAULT 0, external_id TEXT, error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, UNIQUE(job_id, platform));"
            )
        self._connected(("ch-1", "youtube"))
        with self.main.database() as db:
            db.execute("INSERT INTO projects VALUES ('p1', 'Projeto', '', 'pt-BR', '', '{}', '{}', ?, ?, NULL)", (now, now))
            for job_id, aspect, channel_id in (("wide", "16:9", "ch-1"), ("tall", "9:16", None)):
                db.execute(
                    "INSERT INTO video_jobs(id, project_id, subject, request_json, state, created_at, updated_at, channel_id) VALUES (?, 'p1', 'x', ?, 'completed', ?, ?, ?)",
                    (job_id, json.dumps({"video_aspect": aspect}), now, now, channel_id),
                )
        self.main.initialize_database()
        with self.main.database() as db:
            formats = {row["id"]: row["format"] for row in db.execute("SELECT id, format FROM video_jobs")}
            targets = [tuple(row) for row in db.execute("SELECT job_id, channel_id, state FROM publications")]
        self.assertEqual(formats, {"wide": "long", "tall": "short"})
        self.assertEqual(targets, [("wide", "ch-1", "pending")])

    def test_common_long_script_uses_one_fast_completion(self):
        from unittest.mock import patch
        prompts = []

        async def fake_chat(prompt, json_mode=False, **kwargs):
            prompts.append(prompt)
            self.assertTrue(json_mode)
            self.assertEqual(kwargs["task"], "script")
            self.assertTrue(kwargs["fast_script"])
            self.assertLessEqual(kwargs["max_tokens"], 4096)
            return json.dumps({"title": "T", "script": "## Título\n- parte com **texto** " + "narração " * 688})

        with patch.object(self.main, "llm_chat", new=fake_chat):
            result = asyncio.run(self.main.long_script(self.main.LongScriptInput(subject="oceano", minutes=5)))
        self.assertEqual(len(prompts), 1)
        self.assertNotIn("#", result["script"])
        self.assertNotIn("*", result["script"])
        self.assertNotIn("terms", result)
        self.assertEqual(result["sections"], ["Roteiro completo"])

    def test_long_script_keeps_sections_and_continuity_after_eight_minutes(self):
        from unittest.mock import patch
        outline = json.dumps({"title": "T", "sections": [{"heading": f"S{i}", "points": ["p"]} for i in range(6)]})
        prompts, calls = [], []

        async def fake_chat(prompt, json_mode=False, **kwargs):
            prompts.append(prompt)
            calls.append(kwargs)
            return outline if json_mode else f"parte {len(prompts) - 1} " + "narração " * 210

        with patch.object(self.main, "llm_chat", new=fake_chat):
            result = asyncio.run(self.main.long_script(self.main.LongScriptInput(subject="oceano", minutes=9)))
        self.assertEqual(len(prompts), 7)  # planning plus six sequential sections
        self.assertIn("Final da seção anterior", prompts[2])
        self.assertIn("narração", prompts[2])
        self.assertEqual(calls[0]["task"], "outline")
        self.assertTrue(all(call["fast_script"] for call in calls))
        self.assertTrue(all(call["max_tokens"] <= 1536 for call in calls))
        self.assertEqual(result["sections"], [f"S{i}" for i in range(6)])

    def test_long_script_stream_reports_progress_then_completion(self):
        from unittest.mock import patch

        class ConnectedRequest:
            async def is_disconnected(self):
                return False

        async def fake_chat(prompt, json_mode=False, **kwargs):
            return json.dumps({"title": "T", "script": "narração " * 1110})

        async def collect():
            response = await self.main.long_script_stream(self.main.LongScriptInput(subject="oceano", minutes=8), ConnectedRequest())
            return [chunk async for chunk in response.body_iterator]

        with patch.object(self.main, "llm_chat", new=fake_chat):
            chunks = asyncio.run(collect())
        stream = "".join(chunk.decode() if isinstance(chunk, bytes) else chunk for chunk in chunks)
        self.assertIn("event: progress", stream)
        self.assertIn("event: completed", stream)
        self.assertIn('"script": "narração', stream)

    def test_long_script_stream_sanitizes_provider_error(self):
        from unittest.mock import patch

        class ConnectedRequest:
            async def is_disconnected(self):
                return False

        async def failed_chat(prompt, json_mode=False, **kwargs):
            raise self.main.HTTPException(status_code=504, detail="tempo esgotado")

        async def collect():
            response = await self.main.long_script_stream(self.main.LongScriptInput(subject="oceano", minutes=8), ConnectedRequest())
            return [chunk async for chunk in response.body_iterator]

        with patch.object(self.main, "llm_chat", new=failed_chat):
            chunks = asyncio.run(collect())
        stream = "".join(chunk.decode() if isinstance(chunk, bytes) else chunk for chunk in chunks)
        self.assertIn("event: error", stream)
        self.assertIn("tempo esgotado", stream)

    def test_long_script_honors_custom_requirements_throughout(self):
        from unittest.mock import patch
        prompts = []

        async def fake_chat(prompt, json_mode=False, **kwargs):
            prompts.append(prompt)
            return json.dumps({"title": "T", "script": "narração " * 690})

        with patch.object(self.main, "llm_chat", new=fake_chat):
            asyncio.run(self.main.long_script(self.main.LongScriptInput(subject="oceano", minutes=5, requirements="tom leve, estilo TikTok")))
        self.assertTrue(all("tom leve, estilo TikTok" in prompt for prompt in prompts))

    def test_long_script_folds_system_prompt_into_every_call(self):
        from unittest.mock import patch
        prompts = []

        async def fake_chat(prompt, json_mode=False, **kwargs):
            prompts.append(prompt)
            return json.dumps({"title": "T", "script": "narração " * 690})

        with patch.object(self.main, "llm_chat", new=fake_chat):
            asyncio.run(self.main.long_script(self.main.LongScriptInput(subject="oceano", minutes=5, system_prompt="nunca use a palavra incrível")))
        self.assertTrue(all("nunca use a palavra incrível" in prompt for prompt in prompts))

    def test_short_publishes_to_youtube_and_tiktok_with_one_download(self):
        from unittest.mock import AsyncMock, patch
        self._connected(("tt", "tiktok"))
        self._approved_job(self._channel())
        with self.main.database() as db:
            db.execute("INSERT INTO publications(id, job_id, platform, channel_id, state, created_at, updated_at) VALUES ('p-tt', 'job-1', 'tiktok', 'tt', 'pending', ?, ?)", (self.main.now(), self.main.now()))
            db.execute("UPDATE video_jobs SET format='short' WHERE id='job-1'")
        download = AsyncMock()
        with patch.object(self.main, "download_turbo_file", new=download), \
                patch.object(self.main, "youtube_credentials", return_value=object()), \
                patch.object(self.main, "youtube_upload", side_effect=ConnectionResetError("reset")) as upload, \
                patch.object(self.main, "tiktok_upload", new=self._async_return(("req-1", "processing"))):
            job = asyncio.run(self.main.publish_job("job-1"))
        self.assertEqual({p["platform"]: p["state"] for p in job["publications"]}, {"youtube": "reconciliation_required", "tiktok": "processing"})
        self.assertEqual(download.await_count, 1)
        self.assertEqual([error["channel_id"] for error in job["errors"]], ["ch-1"])
        self.assertEqual(upload.call_args.args[2]["format"], "short")
        self.assertEqual(self.main.youtube_description({"description": "oi", "format": "short"}), "oi\n\n#Shorts")
        self.assertEqual(self.main.youtube_description({"description": "oi", "format": "long"}), "oi")

    def test_analytics_score_is_relative_to_the_channel_median(self):
        metrics = {"views": 200, "averageViewPercentage": 50, "likes": 10, "comments": 0}
        self.assertEqual(self.main.analytics_score(metrics, 100), 80)  # 200 views is a hit on a 100-view channel
        self.assertEqual(self.main.analytics_score(metrics, 10000), 50)  # and weak on a 10k-view one
        self.assertEqual(self.main.analytics_score({"views": 0}, 0), 0)

    def test_analytics_platform_overview_aggregates_only_real_rows(self):
        channel_id = self._channel()
        with self.main.database() as db:
            db.execute("UPDATE channels SET stats_json=? WHERE id=?", (json.dumps({"followers": 100, "videos": 3, "views": 1000}), channel_id))
        self._completed_job(channel_id)
        with self.main.database() as db:
            db.execute("UPDATE publications SET state='published', external_id='vid-1' WHERE job_id='job-1'")
            db.execute(
                "INSERT INTO video_analytics(publication_id, captured_at, metrics_json, score) VALUES ('pub-ch-1', ?, ?, 80)",
                (self.main.now(), json.dumps({"views": 200, "likes": 10, "comments": 2, "averageViewPercentage": 50})),
            )
        overview = self.main.analytics_platform_overview()
        self.assertEqual(overview["jobs"]["total"], 1)
        self.assertEqual(overview["jobs"]["completed"], 1)
        self.assertEqual(overview["followers_total"], 100)
        self.assertEqual(overview["youtube"]["total_views"], 200)
        self.assertEqual(overview["youtube"]["videos_measured"], 1)
        self.assertNotIn("revenue", overview)
        self.assertNotIn("revenue", json.dumps(overview))

    def test_analytics_platform_overview_empty_database_has_no_hardcoded_totals(self):
        overview = self.main.analytics_platform_overview()
        self.assertEqual((overview["jobs"]["total"], overview["followers_total"], overview["youtube"]["total_views"]), (0, 0, 0))
        self.assertEqual((overview["channels"], overview["youtube"]["top"]), ([], []))

    def test_scheduled_publish_waits_for_the_agent_loop(self):
        from datetime import UTC, datetime, timedelta
        from unittest.mock import AsyncMock, patch
        from fastapi import HTTPException
        self._approved_job(self._channel())
        def schedule(delta):
            return self.main.PublishInput(publish_at=datetime.now(UTC) + delta)
        download = AsyncMock()
        with patch.object(self.main, "download_turbo_file", new=download):
            with self.assertRaises(HTTPException):
                asyncio.run(self.main.publish_job("job-1", schedule(timedelta(minutes=-1))))
            job = asyncio.run(self.main.publish_job("job-1", schedule(timedelta(hours=1))))
            self.assertEqual(job["publications"][0]["state"], "scheduled")
            self.assertEqual(self.main.cancel_schedule("job-1")["publications"][0]["state"], "pending")
            asyncio.run(self.main.publish_job("job-1", schedule(timedelta(hours=1))))
            asyncio.run(self.main.publish_due_schedules())  # not due yet
        download.assert_not_awaited()
        self.assertEqual((len(self.main.list_schedule()), self._publication()["state"]), (1, "scheduled"))
        with self.main.database() as db:
            db.execute("UPDATE publications SET scheduled_at=?", ((datetime.now(UTC) - timedelta(minutes=1)).isoformat(),))
        with patch.object(self.main, "download_turbo_file", new=download), \
                patch.object(self.main, "youtube_credentials", return_value=object()), \
                patch.object(self.main, "youtube_upload", return_value="yt9"):
            asyncio.run(self.main.publish_due_schedules())
        self.assertEqual((self._publication()["state"], self._publication()["external_id"]), ("published", "yt9"))

    def test_operator_starts_one_video_then_skips_while_it_renders(self):
        from datetime import UTC, datetime
        channel_id = self._channel()
        self.main.patch_channel(channel_id, self.main.ChannelPatch(
            voice_name="pt-BR-AntonioNeural", voice_rate=1.2, voice_volume=1.5,
            subtitle_enabled=False, subtitle_position="top", font_size=64,
            text_fore_color="#ABCDEF", stroke_color="#123456", stroke_width=2.0,
            video_defaults={"short": {"video_clip_duration": 8, "video_count": 3, "video_concat_mode": "random", "video_transition_mode": "FadeIn", "video_clip_speed": 1.2, "bgm_type": "random", "bgm_volume": 0.4}},
        ))
        self.main.put_operator(channel_id, self.main.OperatorInput(enabled=True, format="short", cadence_hours=24))
        first = asyncio.run(self.main.run_operator(channel_id))
        second = asyncio.run(self.main.run_operator(channel_id))
        self.assertIsNone(first["error"])
        self.assertTrue(first["batch_id"])
        self.assertIn("Pulado", second["error"])
        with self.main.database() as db:
            item = db.execute("SELECT context_json, state FROM generation_batch_items WHERE batch_id=?", (first["batch_id"],)).fetchone()
            operator = db.execute("SELECT next_run_at FROM operators").fetchone()
        settings = json.loads(item["context_json"])["settings"]
        self.assertEqual(item["state"], "queued")
        self.assertEqual((settings["voice_name"], settings["voice_rate"], settings["voice_volume"]), ("pt-BR-AntonioNeural", 1.2, 1.5))
        self.assertEqual((settings["subtitle_enabled"], settings["subtitle_position"], settings["font_size"]), (False, "top", 64))
        self.assertEqual((settings["video_clip_duration"], settings["video_count"], settings["video_clip_speed"], settings["bgm_volume"]), (8, 3, 1.2, 0.4))
        self.assertGreater(operator["next_run_at"], datetime.now(UTC).isoformat())
        listing = self.main.list_operators()
        self.assertTrue(listing["operators"][0]["enabled"])
        self.assertEqual(listing["operators"][0]["last_run"]["batch_id"], first["batch_id"])

    def test_strategy_uses_trends_and_drops_subjects_already_made(self):
        from unittest.mock import patch
        channel_id = self._channel()
        self._completed_job(channel_id)  # subject "assunto", targeted at this channel
        prompts = []

        async def fake_chat(prompt, json_mode=False):
            prompts.append(prompt)
            return json.dumps({"topics": [{"topic": "Assunto"}, {"topic": "Tema novo", "angle": "a", "rationale": "r"}]})

        with patch.object(self.main, "youtube_trends", return_value=["Vídeo em alta"]), patch.object(self.main, "llm_chat", new=fake_chat):
            result = asyncio.run(self.main.strategy(self.main.StrategyInput(channel_id=channel_id)))
        self.assertEqual([topic["topic"] for topic in result["topics"]], ["Tema novo"])
        self.assertIn("Vídeo em alta", prompts[0])
        self.assertIn("assunto", prompts[0])

    def test_loop_writes_metadata_for_operator_videos_but_never_approves(self):
        from unittest.mock import patch
        self._completed_job()
        with self.main.database() as db:
            db.execute("UPDATE video_jobs SET created_by='operator'")

        async def fake_chat(prompt, json_mode=False):
            return json.dumps({"title": "Título IA", "description": "desc", "tags": ["a", "b", "c"]})

        with patch.object(self.main, "reconcile_job", new=self._async_return({"state": "completed"})), patch.object(self.main, "llm_chat", new=fake_chat):
            asyncio.run(self.main.agent_tick())
        with self.main.database() as db:
            state = db.execute("SELECT state FROM video_jobs").fetchone()["state"]
            metadata = json.loads(db.execute("SELECT value_json FROM job_metadata").fetchone()["value_json"])
        self.assertEqual((state, metadata["title"]), ("completed", "Título IA"))

    def test_split_script_preserves_every_word_in_order(self):
        script = " ".join(f"palavra{i}" for i in range(10))
        chunks = self.main.split_script(script, 3)
        self.assertEqual(len(chunks), 3)
        self.assertEqual(" ".join(chunks).split(), script.split())  # nothing lost, nothing reordered
        self.assertEqual(self.main.split_script("", 5), [])
        self.assertEqual(self.main.split_script("uma palavra", 1), ["uma palavra"])

    def test_visual_terms_align_one_per_chunk_and_dedupe(self):
        from unittest.mock import patch
        script = " ".join(f"palavra{i}" for i in range(60))  # ~24s of narration at 150 wpm

        async def fake_chat(prompt, json_mode=False, **kwargs):
            self.assertIn("Trechos numerados", prompt)
            return json.dumps({"terms": ["ocean waves", "ocean waves", "coral reef"]})  # a duplicate the model repeated

        with patch.object(self.main, "llm_chat", new=fake_chat):
            terms, clip_seconds = asyncio.run(self.main.visual_terms("oceano", script, clip_seconds=5))
        self.assertEqual(clip_seconds, 5)
        self.assertEqual(len(terms), 5)  # one per ~5s chunk of the 24s narration
        self.assertEqual(len(set(terms)), len(terms))  # the repeated "ocean waves" got deduped, then padded back out distinctly

    def test_visual_terms_retries_invalid_json_with_same_model(self):
        from unittest.mock import patch
        responses = iter(["", '```json\n{"terms": ["sunrise"]}\n```'])
        calls = []

        async def fake_chat(prompt, **kwargs):
            calls.append((prompt, kwargs))
            return next(responses)

        with patch.object(self.main, "llm_chat", new=fake_chat):
            terms, _ = asyncio.run(self.main.visual_terms("sol da manhã", "sunrise", clip_seconds=5))
        self.assertEqual(terms, ["sunrise"])
        self.assertEqual(len(calls), 2)
        self.assertIn("JSON inválido", calls[1][0])
        self.assertTrue(all(call[1]["json_mode"] for call in calls))
        self.assertEqual(self.main.parse_json_object('prefixo {inválido} e {"terms": ["sunrise"]}'), {"terms": ["sunrise"]})

    def test_visual_terms_rejects_search_count_above_limit_without_changing_clip_length(self):
        from unittest.mock import patch
        script = " ".join(f"palavra{i}" for i in range(4000))  # far more than MAX_VISUAL_TERMS slots at 1s clips

        async def fake_chat(prompt, json_mode=False):
            return json.dumps({"terms": ["ocean"]})

        from fastapi import HTTPException
        with patch.object(self.main, "llm_chat", new=fake_chat), self.assertRaises(HTTPException) as raised:
            asyncio.run(self.main.visual_terms("oceano", script, clip_seconds=1))
        self.assertEqual(raised.exception.status_code, 422)
        self.assertIn("Aumente a duração de cada clipe", raised.exception.detail)

    def test_create_job_script_mode_aligns_terms_and_locks_sequential(self):
        from unittest.mock import patch
        self._completed_job()
        self._connected(("yt", "youtube"))
        sent = {}

        async def fake_turbo(method, path, **kwargs):
            if path == "/api/v1/videos":
                sent["video"] = kwargs["json"]
                return type("Response", (), {"json": lambda self: {"data": {"task_id": "t1"}}})()
            return type("Response", (), {"json": lambda self: {"data": {"video_script": " ".join(["narracao"] * 225)}}})()

        async def fake_visual_terms(subject, script, clip_seconds, voice_rate=1.0):
            sent["visual_terms_args"] = (subject, script, clip_seconds)
            return ["term one", "term two"], 4.0

        with patch.object(self.main, "turbo_request", new=fake_turbo), patch.object(self.main, "visual_terms", new=fake_visual_terms):
            job = asyncio.run(self.main.create_job("p1", self.main.JobCreate(subject="tema", format="short", channel_ids=["yt"])))
        self.assertEqual(sent["video"]["match_materials_to_script"], True)
        self.assertEqual(sent["video"]["video_concat_mode"], "sequential")
        self.assertEqual(sent["video"]["video_terms"], "term one, term two")
        self.assertEqual(sent["video"]["video_clip_duration"], 4)
        self.assertEqual(sent["visual_terms_args"][1], job["script"])
        self.assertLessEqual(len(job["script"].split()), self.main.script_duration_budget("short", 5)["maximum_words"])

    def test_create_job_random_mode_skips_alignment(self):
        from unittest.mock import patch
        self._completed_job()
        self._connected(("yt", "youtube"))
        sent = {}

        async def fake_turbo(method, path, **kwargs):
            sent["video"] = kwargs["json"]
            return type("Response", (), {"json": lambda self: {"data": {"task_id": "t1"}}})()

        with patch.object(self.main, "turbo_request", new=fake_turbo), patch.object(self.main, "visual_terms") as terms_mock:
            asyncio.run(self.main.create_job("p1", self.main.JobCreate(subject="tema", format="short", channel_ids=["yt"], settings={"video_concat_mode": "random"})))
        terms_mock.assert_not_called()
        self.assertEqual(sent["video"]["video_concat_mode"], "random")
        self.assertNotIn("match_materials_to_script", sent["video"])

    def test_trim_to_words_cuts_at_the_last_full_sentence(self):
        script = "Primeira frase aqui. Segunda frase aqui. Terceira frase que não deveria caber."
        self.assertEqual(self.main.trim_to_words(script, 100), script)  # already fits, untouched
        self.assertEqual(self.main.trim_to_words(script, 6), "Primeira frase aqui. Segunda frase aqui.")
        self.assertEqual(self.main.trim_to_words("sem pontuacao nenhuma aqui de jeito nenhum", 3), "sem pontuacao nenhuma")

    def test_short_script_max_words_maps_paragraph_number_to_seconds(self):
        self.assertEqual(self.main.short_script_max_words(4), round(66 * 150 / 60))
        self.assertEqual(self.main.short_script_max_words(6), round(90 * 150 / 60))
        self.assertEqual(self.main.short_script_max_words(99), self.main.short_script_max_words(6))  # unmapped value falls back to the longest Short
        for paragraph_number, low, high in ((4, 60, 66), (5, 67.5, 82.5), (6, 81, 90)):
            budget = self.main.script_duration_budget("short", paragraph_number)
            self.assertEqual((budget["minimum_seconds"], budget["maximum_seconds"]), (low, high))
        jenny = self.main.script_duration_budget("short", 4, 1, "en-US-JennyNeural")
        self.assertEqual((jenny["minimum_words"], jenny["maximum_words"]), (170, 187))
        for minutes in (5, 8, 10, 15):
            for rate in (0.8, 1.2):
                budget = self.main.script_duration_budget("long", minutes, rate, "pt-BR-FranciscaNeural")
                self.assertEqual(budget["minimum_seconds"], minutes * 60 * 0.85)
                self.assertEqual(budget["maximum_seconds"], minutes * 60)
                estimated = self.main.narration_seconds("word " * budget["target_words"], rate, "pt-BR-FranciscaNeural")
                self.assertLessEqual(budget["minimum_seconds"], estimated)
                self.assertLessEqual(estimated, budget["maximum_seconds"])

    def test_short_script_endpoint_trims_an_oversized_turbo_response(self):
        from fastapi import HTTPException
        from unittest.mock import patch
        long_script_text = " ".join(f"palavra{i}." for i in range(500))

        async def fake_turbo(method, path, **kwargs):
            return type("Response", (), {"json": lambda self: {"data": {"video_script": long_script_text}}})()

        with patch.object(self.main, "turbo_request", new=fake_turbo):
            result = asyncio.run(self.main.short_script(self.main.ShortScriptInput(subject="tema", paragraph_number=5)))
        self.assertTrue(result["trimmed"])
        self.assertLessEqual(result["words"], self.main.short_script_max_words(5))

        async def fake_turbo_short(method, path, **kwargs):
            return type("Response", (), {"json": lambda self: {"data": {"video_script": "uma frase curta."}}})()

        with patch.object(self.main, "turbo_request", new=fake_turbo_short):
            with self.assertRaises(HTTPException) as raised:
                asyncio.run(self.main.short_script(self.main.ShortScriptInput(subject="tema", paragraph_number=5)))
        self.assertIn("faixa selecionada", str(raised.exception.detail))

    def test_short_script_sends_word_range_and_flags_a_short_result(self):
        from unittest.mock import patch
        in_range = " ".join(f"palavra{i}." for i in range(170))  # 75 s target: 150–188 words
        too_short = " ".join(f"palavra{i}." for i in range(139))  # the reported case: ≈ 56 s
        sent = {}
        calls = 0

        async def fake_turbo(method, path, **kwargs):
            nonlocal calls
            calls += 1
            sent.update(kwargs["json"])
            script = too_short if calls == 2 else in_range
            return type("Response", (), {"json": lambda self: {"data": {"video_script": script}}})()

        with patch.object(self.main, "turbo_request", new=fake_turbo):
            ok = asyncio.run(self.main.short_script(self.main.ShortScriptInput(subject="tema", paragraph_number=5)))
        self.assertIn(str(self.main.short_script_min_words(5)), sent["video_script_prompt"])
        self.assertIn(str(self.main.short_script_max_words(5)), sent["video_script_prompt"])
        self.assertFalse(ok["too_short"])

        with patch.object(self.main, "turbo_request", new=fake_turbo):
            short = asyncio.run(self.main.short_script(self.main.ShortScriptInput(subject="tema", paragraph_number=5, script_prompt="tom leve")))
        self.assertFalse(short["too_short"])
        self.assertEqual(short["min_words"], self.main.short_script_min_words(5))
        self.assertEqual(short["words"], len(in_range.split()))
        self.assertIn("tom leve", sent["video_script_prompt"])  # custom requirements are kept
        self.assertIn(str(self.main.short_script_min_words(5)), sent["video_script_prompt"])

    def test_short_script_repairs_57_seconds_for_selected_jenny_voice(self):
        from unittest.mock import patch
        sent = []

        async def fake_turbo(_method, _path, **kwargs):
            sent.append(kwargs["json"])
            count = 161 if len(sent) == 1 else 178
            text = " ".join(["word"] * count)
            return type("Response", (), {"json": lambda self: {"data": {"video_script": text}}})()

        with patch.object(self.main, "turbo_request", new=fake_turbo):
            result = asyncio.run(self.main.short_script(self.main.ShortScriptInput(
                subject="topic", paragraph_number=4, voice_rate=1, voice_name="en-US-JennyNeural",
            )))
        self.assertEqual(len(sent), 2)
        self.assertIn("56.8 segundos", sent[1]["video_script_prompt"])
        self.assertEqual(result["words"], 178)
        self.assertEqual(result["estimated_seconds"], 63)

    def test_long_script_repairs_to_duration_and_voice_rate(self):
        from unittest.mock import patch
        prompts = []

        async def fake_chat(prompt, json_mode=False, **_kwargs):
            prompts.append(prompt)
            count = 700 if len(prompts) == 1 else 840
            return json.dumps({"title": "História", "script": " ".join(["narracao"] * count)})

        with patch.object(self.main, "llm_chat", new=fake_chat):
            result = asyncio.run(self.main.long_script(self.main.LongScriptInput(
                subject="oceano", minutes=5, voice_rate=1.2, voice_name="pt-BR-FranciscaNeural",
            )))
        self.assertEqual(len(prompts), 2)
        self.assertIn("cerca de 832 palavras", prompts[0])
        self.assertIn("233.3 s", prompts[1])
        self.assertEqual(result["words"], 840)
        self.assertEqual(result["estimated_minutes"], 4.7)

    def test_create_job_trims_an_oversized_auto_generated_short_script(self):
        from unittest.mock import patch
        self._completed_job()
        self._connected(("yt", "youtube"))
        long_script_text = " ".join(f"palavra{i}." for i in range(500))
        sent = {}

        async def fake_turbo(method, path, **kwargs):
            if path == "/api/v1/videos":
                sent["video"] = kwargs["json"]
                return type("Response", (), {"json": lambda self: {"data": {"task_id": "t1"}}})()
            return type("Response", (), {"json": lambda self: {"data": {"video_script": long_script_text}}})()

        with patch.object(self.main, "turbo_request", new=fake_turbo), patch.object(self.main, "visual_terms", new=self._async_return((["term"], 5.0))):
            job = asyncio.run(self.main.create_job("p1", self.main.JobCreate(subject="tema", format="short", channel_ids=["yt"])))
        self.assertLess(len(job["script"].split()), 500)
        self.assertLessEqual(len(job["script"].split()), self.main.short_script_max_words(5))
        self.assertEqual(sent["video"]["video_script"], job["script"])

    def test_create_job_trims_a_pasted_script_to_the_chosen_duration(self):
        from unittest.mock import patch
        self._completed_job()
        self._connected(("yt", "youtube"))
        oversized = " ".join(f"palavra{i}." for i in range(600))
        sent = {}

        async def fake_turbo(method, path, **kwargs):
            if path == "/api/v1/videos":
                sent["video"] = kwargs["json"]
                return type("Response", (), {"json": lambda self: {"data": {"task_id": "t1"}}})()
            return type("Response", (), {"json": lambda self: {"data": {"video_script": ""}}})()

        with patch.object(self.main, "turbo_request", new=fake_turbo), patch.object(self.main, "visual_terms", new=self._async_return((["term"], 5.0))):
            short = asyncio.run(self.main.create_job("p1", self.main.JobCreate(subject="tema", script=oversized, format="short", channel_ids=["yt"], settings={"paragraph_number": 4, "video_concat_mode": "random"})))  # the cap applies in every clip mode
            long = asyncio.run(self.main.create_job("p1", self.main.JobCreate(subject="tema", script=oversized, format="long", channel_ids=["yt"], settings={"target_minutes": 2})))
        self.assertLessEqual(len(short["script"].split()), self.main.short_script_max_words(4))  # 60 s Short
        self.assertLessEqual(len(long["script"].split()), 2 * self.main.WORDS_PER_MINUTE)
        self.assertEqual(sent["video"]["video_script"], long["script"])
        self.assertNotIn("target_minutes", sent["video"])  # Cockpit-only setting, never sent to Turbo

    def test_create_job_proofreads_script_before_turbo(self):
        from unittest.mock import patch
        self._completed_job()
        self._connected(("yt", "youtube"))
        sent = {}

        async def fake_turbo(method, path, **kwargs):
            if path == "/api/v1/videos":
                sent["video"] = kwargs["json"]
                return type("Response", (), {"json": lambda self: {"data": {"task_id": "proof-job"}}})()
            return type("Response", (), {"json": lambda self: {"data": {"video_script": ""}}})()

        async def fake_proofread(script, language):
            sent["proofread"] = (script, language)
            return {"script": "Texto corrigido para narração.", "changed": True, "corrections": ["acento"]}

        self._proofread_patch.stop()
        try:
            with patch.object(self.main, "turbo_request", new=fake_turbo), \
                    patch("gateway.visual_specialists.proofread_script", new=fake_proofread):
                job = asyncio.run(self.main.create_job("p1", self.main.JobCreate(
                    subject="tema", script="Texto errado pra narração.", format="short",
                    channel_ids=["yt"], settings={"video_concat_mode": "random", "video_terms": "plant"},
                )))
        finally:
            self._proofread_patch.start()
        self.assertEqual(sent["proofread"][1], "pt-BR")
        self.assertEqual(job["script"], "Texto corrigido para narração.")
        self.assertEqual(sent["video"]["video_script"], "Texto corrigido para narração.")

    def test_long_script_never_exceeds_the_chosen_minutes(self):
        from unittest.mock import patch
        outline = json.dumps({"title": "T", "sections": [{"heading": f"S{i}", "points": ["p"]} for i in range(4)]})
        oversized_section = " ".join(f"palavra{i}." for i in range(400))  # way more than 5 min / 4 sections calls for

        async def fake_chat(prompt, json_mode=False, **kwargs):
            return outline if json_mode else oversized_section

        with patch.object(self.main, "llm_chat", new=fake_chat):
            result = asyncio.run(self.main.long_script(self.main.LongScriptInput(subject="oceano", minutes=9)))
        self.assertTrue(result["trimmed"])
        self.assertLessEqual(len(result["script"].split()), 9 * self.main.WORDS_PER_MINUTE)

    def test_review_copy_uses_the_local_final_when_turbo_lost_the_task(self):
        item = "433365dc-c13c-4629-a369-21b2e57cfd98"
        folder = self.main.DATA_DIR / "curated_materials" / item
        folder.mkdir(parents=True)
        video = folder / "final-review-0.mp4"
        video.write_bytes(b"mp4")
        with self.main.database() as db:
            db.execute("INSERT INTO projects(id, name, created_at, updated_at) VALUES ('p', 'P', 't', 't')")
            db.execute(
                "INSERT INTO video_jobs(id, project_id, subject, request_json, state, created_at, updated_at, generation_item_id) VALUES ('j', 'p', 's', '{}', 'completed', 't', 't', ?)",
                (item,),
            )
            db.execute("INSERT INTO artifacts(id, job_id, kind, remote_path, filename, created_at) VALUES ('a', 'j', 'video', 'task/final-1.mp4', 'final-1.mp4', 't')")
            artifact = db.execute("SELECT * FROM artifacts WHERE id='a'").fetchone()
        self.assertEqual(self.main.review_copy_for_artifact("j", artifact), video.resolve())
        outside = self.main.DATA_DIR / "outside"
        outside.mkdir()
        (outside / "final-review-0.mp4").write_bytes(b"no")
        with self.main.database() as db:
            db.execute("UPDATE video_jobs SET generation_item_id=? WHERE id='j'", ("../outside",))
            escaped = db.execute("SELECT * FROM artifacts WHERE id='a'").fetchone()
        self.assertIsNone(self.main.review_copy_for_artifact("j", escaped))

    def test_proposal_requires_angle_questions_and_brief(self):
        with self.assertRaises(self.main.HTTPException):
            self.main.normalize_proposal({"angle": "", "audience_questions": ["uma"], "brief": "curto"})
        proposal = self.main.normalize_proposal({
            "angle": "Gancho concreto", "audience_questions": ["Por que agora?", "O que muda?"],
            "references": ["rotina matinal"], "brief": "Abra com uma cena e feche com um passo.",
        })
        self.assertEqual(proposal["angle"], "Gancho concreto")

    def test_reference_structure_uses_pace_not_source_content(self):
        from unittest.mock import patch
        path = self.main.DATA_DIR / "clip.mp4"
        path.write_bytes(b"mp4")
        with patch("gateway.visual_specialists.probe", return_value={"duration": 30, "width": 1080, "height": 1920, "audio": True}), \
             patch("subprocess.run", return_value=type("Result", (), {"stderr": "\n".join(f"pts_time:{index}" for index in range(12)), "returncode": 0})()):
            result = self.main.reference_structure(path)
        self.assertEqual(result["pace"], "rápido")
        self.assertIn("Não copie", result["brief"])

    def test_reference_structure_reports_ffmpeg_timeout_as_upstream_failure(self):
        import subprocess
        from unittest.mock import patch
        path = self.main.DATA_DIR / "clip.mp4"
        path.write_bytes(b"mp4")
        with patch("gateway.visual_specialists.probe", return_value={"duration": 30, "width": 1080, "height": 1920, "audio": True}), \
             patch("subprocess.run", side_effect=subprocess.TimeoutExpired(cmd="ffmpeg", timeout=120)):
            with self.assertRaises(self.main.HTTPException) as ctx:
                self.main.reference_structure(path)
        self.assertEqual(ctx.exception.status_code, 502)

    def test_long_video_can_queue_derived_shorts(self):
        from unittest.mock import patch
        timestamp = self.main.now()
        with self.main.database() as db:
            db.execute("INSERT INTO projects(id, name, created_at, updated_at) VALUES ('p', 'P', ?, ?)", (timestamp, timestamp))
            db.execute("INSERT INTO channels(id, platform, name, status, created_at, updated_at) VALUES ('yt', 'youtube', 'Canal', 'connected', ?, ?)", (timestamp, timestamp))
            db.execute(
                "INSERT INTO video_jobs(id, project_id, subject, request_json, state, format, channel_id, created_at, updated_at, completed_at) "
                "VALUES ('long', 'p', 'Documentário', '{}', 'approved', 'long', 'yt', ?, ?, ?)",
                (timestamp, timestamp, timestamp),
            )
            db.execute("INSERT INTO artifacts(id, job_id, kind, remote_path, filename, created_at) VALUES ('art', 'long', 'video', 'tasks/final.mp4', 'final.mp4', ?)", (timestamp,))

        async def download(_remote, target):
            target.write_bytes(b"source")

        def ffmpeg(args, **_kwargs):
            Path(args[-1]).write_bytes(b"short")
            return type("Result", (), {"returncode": 0, "stderr": ""})()

        with patch.object(self.main, "download_turbo_file", new=download), \
             patch("gateway.visual_specialists.probe", return_value={"duration": 120, "width": 1920, "height": 1080, "audio": True}), \
             patch("subprocess.run", side_effect=ffmpeg):
            result = asyncio.run(self.main.derive_shorts("long"))
        self.assertEqual(result["created"], 3)
        with self.main.database() as db:
            shorts = db.execute("SELECT id, format, state FROM video_jobs WHERE created_by='derived'").fetchall()
            queued = db.execute("SELECT count(*) FROM publications WHERE state='pending' AND job_id!=?", ("long",)).fetchone()[0]
        self.assertEqual(len(shorts), 3)
        self.assertTrue(all(row["format"] == "short" and row["state"] == "completed" for row in shorts))
        self.assertEqual(queued, 3)
