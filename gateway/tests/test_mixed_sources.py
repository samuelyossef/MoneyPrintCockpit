"""Stock + AI scene sources: the mixed curator, its rules, the AI video cap and the curator's HTTP clients."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import HTTPException

from gateway import auto_generation, main, visual_specialists as specialists
from gateway.services import visuals

ITEM = "00000000-0000-0000-0000-0000000000a1"


def stock(identifier):
    return {"id": identifier, "provider": "pexels", "kind": "image", "url": "https://images.pexels.com/a.jpg",
            "preview": "https://images.pexels.com/a-small.jpg", "source_page": "https://pexels.com/a", "asset_id": identifier,
            "width": 900, "height": 1600, "duration": 5, "query": "coffee"}


class MixedCuratorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        main.DATA_DIR = Path(self.temp.name)
        main.DATABASE = main.DATA_DIR / "cockpit.sqlite3"
        main.initialize_database()
        self.searches = []
        self.generated = []
        self._patch(specialists, "probe", lambda _path: {"width": 900, "height": 1600, "duration": 5, "audio": True})
        self._patch(specialists, "sample_frame", lambda *_args: b"frame")
        self._patch(specialists, "fetch_preview", AsyncMock(return_value=b"thumb"))
        self._patch(main, "function_config", lambda kind: ("openrouter", "", "key", f"acme/{kind}"))
        self._patch(main, "llm_json_object", AsyncMock(return_value={"query": ""}))  # no alternative stock search
        self._patch(visuals, "generate_image", self._generate)
        self._patch(visuals, "generate_video", self._generate_video)
        self.ai_verdict = {"approved": True, "score": 88, "reason": "Mostra a narração"}

    def tearDown(self):
        self.temp.cleanup()

    def _patch(self, target, name, value):
        patcher = patch.object(target, name, new=value)
        patcher.start()
        self.addCleanup(patcher.stop)

    async def _generate(self, prompt, width, height):
        self.generated.append(("image", prompt))
        return b"jpeg"

    async def _generate_video(self, prompt, seconds, aspect):
        self.generated.append(("video", prompt))
        return b"mp4"

    async def _search(self, query, *_rest):
        self.searches.append(query)
        return [stock(f"stock-{len(self.searches)}")]

    async def _judge(self, _frame, prompt):
        if "gerad" in prompt:  # the AI judge prompt; stock prompts say "material de banco"
            return self.ai_verdict
        return {"approved": False, "score": 10, "reason": "Outro assunto"}

    def context(self, source, **extra):
        return {"settings": {"video_aspect": "9:16", "video_clip_duration": 5, "video_source": source},
                "channel": {"niche": "Café"}, "visual_guide": "", "subject": "Café", **extra}

    def curate(self, context, index=0):
        with patch.object(specialists, "search_stock", new=self._search), patch.object(specialists, "judge_frame", new=self._judge):
            return asyncio.run(specialists.curate_scene(ITEM, index, "o café esfria", "coffee cup", context))

    def test_fallback_generates_only_after_the_banks_bring_nothing_approved(self):
        scene = self.curate(self.context("mixed_images"))
        self.assertEqual(self.searches, ["coffee cup"])
        self.assertEqual([kind for kind, _ in self.generated], ["image"])
        chosen = next(candidate for candidate in scene["candidates"] if candidate["id"] == scene["selected"])
        self.assertTrue(chosen["generated"])
        self.assertIn("coffee cup", self.generated[0][1])  # the keyword agent's search guides the prompt
        self.assertIn("gerado por IA", scene["selection_reason"])
        self.assertEqual(specialists.approved_materials(ITEM, [scene])[0]["url"], specialists.turbo_material_url(ITEM, chosen["filename"]))

    def test_stock_only_never_calls_the_ai(self):
        scene = self.curate(self.context("pexels"))
        self.assertIsNone(scene["selected"])
        self.assertEqual(self.generated, [])

    def test_ai_first_scene_skips_the_banks_when_approved(self):
        scene = self.curate(self.context("mixed_images", ai_first_scenes=[0]))
        self.assertEqual(self.searches, [])
        self.assertTrue(scene["ai_first"] and scene["selected"])

    def test_rejected_ai_first_scene_falls_back_to_the_banks_without_a_second_ai_round(self):
        self.ai_verdict = {"approved": False, "score": 20, "reason": "Mãos deformadas"}
        scene = self.curate(self.context("mixed_images", ai_first_scenes=[0]))
        self.assertEqual(self.searches, ["coffee cup"])
        self.assertEqual(len(self.generated), 2)  # an image gets one retry ...
        self.assertIn("Mãos deformadas", self.generated[1][1])  # ... that carries the judge's objection
        self.assertIsNone(scene["selected"])

    def test_video_budget_is_shared_and_never_overspent(self):
        context = self.context("mixed_video", ai_budget={"video": 1})
        first = self.curate(context, index=0)
        second = self.curate(context, index=1)
        self.assertEqual([kind for kind, _ in self.generated], ["video"])
        self.assertTrue(first["selected"])
        self.assertIsNone(second["selected"])
        self.assertIn("limite", second["ai_skipped"])

    def test_missing_bank_key_still_lets_the_mixed_source_use_the_ai(self):
        async def no_keys(*_args):
            raise HTTPException(status_code=409, detail="Configure uma chave de Pexels")
        with patch.object(specialists, "search_stock", new=no_keys), patch.object(specialists, "judge_frame", new=self._judge):
            scene = asyncio.run(specialists.curate_scene(ITEM, 0, "o café esfria", "coffee cup", self.context("mixed_images")))
        self.assertTrue(scene["selected"])
        self.assertIn("Configure uma chave de Pexels", scene["search_errors"][0])

    def test_final_review_accepts_a_generated_scene(self):
        scene = self.curate(self.context("mixed_images"))
        settings = {"video_aspect": "9:16", "voice_rate": 1.0, "voice_name": ""}
        with patch.object(specialists, "detect_black_segments", return_value=[]), \
             patch.object(specialists, "inspect_audio", return_value={"audible": True, "continuous": True}), \
             patch.object(specialists, "judge_frame", new=AsyncMock(return_value={"approved": True, "score": 90, "reason": "ok"})) as judge:
            report = asyncio.run(specialists.inspect_final_video(Path("final.mp4"), [scene], settings, "o café esfria", (1, 60)))
        self.assertTrue(report["approved"])
        self.assertIn("openrouter", judge.await_args.args[1])


class CuratorClientTests(unittest.TestCase):
    def test_stock_search_client_is_built(self):
        # The curator's HTTP helpers once referenced a name that did not exist in this module.
        response = httpx.Response(200, json={"videos": []}, request=httpx.Request("GET", "https://api.pexels.com/v1/videos/search"))
        with patch("httpx.AsyncClient.get", new=AsyncMock(return_value=response)):
            self.assertEqual(asyncio.run(specialists._get_json("https://api.pexels.com/v1/videos/search", params={})), {"videos": []})
            self.assertEqual(asyncio.run(specialists.fetch_preview("https://images.pexels.com/a.jpg")), b"")


class AiFirstScenesTests(unittest.TestCase):
    def context(self, rule, ratio=30):
        return {"settings": {"ai_mix_rule": rule, "ai_mix_ratio": ratio}, "visual_guide": ""}

    def pick(self, rule, count, **kwargs):
        chunks = [f"trecho {index}" for index in range(count)]
        return asyncio.run(auto_generation._ai_first_scenes(chunks, [f"term {index}" for index in range(count)], self.context(rule, **kwargs), "Tema"))

    def test_fallback_marks_no_scene(self):
        self.assertEqual(self.pick("fallback", 10), [])

    def test_ratio_spreads_scenes_from_the_opening(self):
        self.assertEqual(self.pick("ratio", 10), [0, 3, 6])
        self.assertEqual(self.pick("ratio", 1), [0])
        self.assertEqual(self.pick("ratio", 4, ratio=90), [0, 1, 2, 3])

    def test_agent_keeps_only_valid_scene_numbers(self):
        with patch.object(main, "llm_json_object", new=AsyncMock(return_value={"scenes": [2, 9, "3", 2, True]})):
            self.assertEqual(self.pick("agent", 5), [1])

    def test_agent_failure_leaves_every_scene_to_the_banks_first(self):
        with patch.object(main, "llm_json_object", new=AsyncMock(side_effect=HTTPException(status_code=502, detail="x"))):
            self.assertEqual(self.pick("agent", 5), [])


class MixedSourceContextTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        main.DATA_DIR = Path(self.temp.name)
        main.DATABASE = main.DATA_DIR / "cockpit.sqlite3"
        main.initialize_database()
        with main.database() as db:
            db.execute("INSERT INTO projects(id, name, niche, language, prompt_base, defaults_json, publish_json, created_at, updated_at) "
                       "VALUES ('project', 'Projeto', 'Ciência', 'pt-BR', '', '{}', '{}', ?, ?)", (main.now(), main.now()))
            profiles = main.default_channel_video_defaults("pt-BR")
            profiles["short"]["paragraph_number"] = 4
            profiles["short"]["video_clip_duration"] = 5
            db.execute("INSERT INTO channels(id, platform, name, status, niche, language, voice_name, video_defaults_json, created_at, updated_at) "
                       "VALUES ('yt', 'youtube', 'Canal', 'connected', 'Café', 'pt-BR', ?, ?, ?, ?)",
                       (main.default_voice_for_language("pt-BR"), json.dumps(profiles), main.now(), main.now()))
        patcher = patch.object(main, "ai_source_ready", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.temp.cleanup()

    def context(self, request_id, **settings):
        batch = auto_generation.create_auto_batch("project", auto_generation.AutoGenerationInput(
            format="short", channel_ids=["yt"], client_request_id=request_id, settings=settings))
        with main.database() as db:
            row = db.execute("SELECT context_json FROM generation_batch_items WHERE batch_id=?", (batch["batch_id"],)).fetchone()
        return json.loads(row["context_json"])["settings"]

    def test_rule_comes_from_the_screen_then_the_channel_then_configuracoes(self):
        self.assertEqual(self.context("request-0001", video_source="mixed_images")["ai_mix_rule"], "fallback")
        with main.database() as db:
            db.execute("UPDATE channels SET ai_mix_rule='agent' WHERE id='yt'")
        self.assertEqual(self.context("request-0002", video_source="mixed_images")["ai_mix_rule"], "agent")
        settings = self.context("request-0003", video_source="mixed_video", ai_mix_rule="ratio")
        self.assertEqual((settings["video_source"], settings["ai_mix_rule"], settings["ai_mix_ratio"]), ("mixed_video", "ratio", 30))
        with self.assertRaises(HTTPException) as invalid:
            self.context("request-0004", video_source="mixed_images", ai_mix_rule="always")
        self.assertEqual(invalid.exception.status_code, 422)

    def test_channel_mixed_source_is_used_when_the_screen_does_not_choose(self):
        with main.database() as db:
            db.execute("UPDATE channels SET image_source='mixed_video' WHERE id='yt'")
        self.assertEqual(self.context("request-0005")["video_source"], "mixed_video")

    def test_ai_only_video_above_the_cap_is_refused_before_spending(self):
        self.assertEqual(self.context("request-0006", video_source="ai_video")["ai_video_max_scenes"], 20)
        main.put_generation_defaults(main.SettingsPatch(value={"ai_video_max_scenes": 5}))
        with self.assertRaises(HTTPException) as capped:
            self.context("request-0007", video_source="ai_video")
        self.assertEqual(capped.exception.status_code, 422)
        self.assertIn("limite de 5", capped.exception.detail)
        # The mixed source is not refused: the cap only stops generating once reached.
        self.assertEqual(self.context("request-0008", video_source="mixed_video")["ai_video_max_scenes"], 5)


if __name__ == "__main__":
    unittest.main()
