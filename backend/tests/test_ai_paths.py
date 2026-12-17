"""The Claude (labelling, version A) and OpenAI (embeddings) paths, with mocked clients: no API is called.

Run from backend/:  .venv/bin/python -m unittest discover tests
"""
import json
import unittest
from types import SimpleNamespace as NS
from unittest import mock

import _env  # noqa: F401  (sets up the test environment first)

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from app import config, db, embed, labelling, llm  # noqa: E402

LABEL = {"kind": "photo", "sponsored": False, "topics": ["travel_bogus", "holiday_updates"], "description": "A beach."}


def answer(data, stop="end_turn"):
    return NS(stop_reason=stop, content=[NS(type="thinking", thinking=""), NS(type="text", text=json.dumps(data))])


class FakeAnthropic:
    def __init__(self):
        self.calls, self.batch_requests = [], []
        self.status = "in_progress"
        self.messages = NS(create=self._create, batches=NS(create=self._bcreate, retrieve=self._bget, results=self._bresults))
        self.beta = NS(messages=NS(create=self._beta_create))

    def _create(self, **kw):
        self.calls.append(("plain", kw))
        return self.reply(kw)

    def _beta_create(self, **kw):
        self.calls.append(("beta", kw))
        return self.reply(kw)

    def reply(self, kw):
        schema = kw["output_config"]["format"]["schema"]
        if "boost_topics" in schema["properties"]:
            return answer({"boost_topics": ["holiday_updates"], "drop_topics": ["sports"], "exclude_sponsored": True,
                           "exclude_kinds": [], "themes": ["beach trips"], "avoid_themes": [], "keywords": ["beach", "strand"],
                           "avoid_keywords": []})
        return answer(LABEL | {"id": "x"})

    def _bcreate(self, requests):
        self.batch_requests = requests
        return NS(id="msgbatch_test", processing_status="in_progress")

    def _bget(self, batch_id):
        return NS(processing_status=self.status, request_counts=NS(model_dump=lambda: {"processing": 0, "succeeded": len(self.batch_requests)}))

    def _bresults(self, batch_id):
        for i, r in enumerate(self.batch_requests):
            if i == 0:  # one refusal, to see it counted as failed
                yield NS(custom_id=r["custom_id"], result=NS(type="succeeded", message=answer({}, "refusal")))
            else:
                yield NS(custom_id=r["custom_id"], result=NS(type="succeeded", message=answer(LABEL | {"id": r["custom_id"]})))


class FakeOpenAI:
    def __init__(self):
        self.inputs = []
        self.embeddings = NS(create=self._create)

    def with_options(self, **kw):
        return self

    def _create(self, model, input, dimensions):
        self.inputs.append((model, list(input), dimensions))
        rng = np.random.default_rng(len(self.inputs))
        return NS(data=[NS(index=i, embedding=rng.normal(size=dimensions).tolist()) for i in range(len(input))])


class AIPaths(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db.init_db()
        (config.MEDIA_DIR / "nasa").mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (2000, 1500), "navy").save(config.MEDIA_DIR / "nasa" / "a.jpg")
        for i, (u, img) in enumerate([("nasa", "nasa/a.jpg"), ("nasa", None), ("svt", None), ("olympics", None), ("svt", None)]):
            db.ex("INSERT OR REPLACE INTO posts(shortcode, username, taken_at, caption, likes, comments, is_video, image_file,"
                  " accessibility, url, fetched_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (f"P{i}", u, f"2026-12-1{i}T10:00:00+00:00", "Holiday at the beach #travel", 10 + i, 1, 0, img, "", "", db.now_iso()))

    def setUp(self):
        self.claude, self.oai = FakeAnthropic(), FakeOpenAI()
        llm._client, embed._openai = self.claude, self.oai

    def test_config_defaults(self):
        self.assertEqual((config.LLM_PROVIDER, config.LABEL_MODEL, config.PROMPT_MODEL), ("anthropic", "claude-opus-5-5", "claude-haiku-5-5"))
        self.assertEqual((config.EMBED_PROVIDER, config.EMBED_MODEL, config.EMBED_DIM), ("openai", "text-embedding-3-large", 1024))
        self.assertFalse(config.USE_CHAT_API)

    def test_label_request_always_has_the_picture(self):
        p = db.q1("SELECT * FROM posts WHERE shortcode='P0'")
        r = llm.label_request(p)
        self.assertEqual((r["model"], r["output_config"]["effort"]), ("claude-opus-5-5", "medium"))
        img = [b for b in r["messages"][0]["content"] if b["type"] == "image"]
        self.assertEqual(len(img), 1)
        import base64, io
        self.assertEqual(max(Image.open(io.BytesIO(base64.b64decode(img[0]["source"]["data"]))).size), 1024)

    def test_batch_trial_then_import_then_skip(self):
        job = labelling.start(trial=3)
        self.assertEqual(job["job"]["posts"], 3)
        self.assertEqual(len({db.q1("SELECT username FROM posts WHERE shortcode=?", (r["custom_id"],))["username"]
                              for r in self.claude.batch_requests}), 3, "trial is spread over the creators")
        self.assertIn("error", labelling.start(trial=3), "a second batch waits for the first")
        labelling.poll()  # still running: nothing imported
        self.assertEqual(db.q1("SELECT status FROM label_jobs")["status"], "running")
        self.claude.status = "ended"
        st = (labelling.poll(), labelling.status())[1]
        self.assertEqual(st["job"]["status"], "imported")
        self.assertEqual((st["job"]["counts"]["imported"], st["job"]["counts"]["failed"]), (2, 1))
        good = [l for l in st["labels"] if l["model"] == "claude-opus-5-5"]
        self.assertEqual(len(good), 2)
        self.assertEqual(good[0]["topics"], ["holiday_updates"], "unknown topics are dropped")
        self.assertEqual(st["job"]["embedded"], 2, "imported posts are embedded with the new model")
        self.assertEqual(self.oai.inputs[-1][0], "text-embedding-3-large")
        # the whole pool now: the two labelled posts are skipped, the refused one is sent again
        self.claude.status = "in_progress"
        job = labelling.start()
        sent = {r["custom_id"] for r in self.claude.batch_requests}
        self.assertEqual(len(sent), 3)
        self.assertFalse(sent & {l["post"] for l in good})

    def test_version_a_reads_with_haiku_and_logs_the_source(self):
        embed.backfill(200)  # every post gets an OpenAI vector
        db.ex("DELETE FROM prompt_intents")
        posts = [dict(p, topics=["holiday_updates"], description="") for p in db.q("SELECT * FROM posts")]
        out = llm._fast_scores("Beach holidays please, no sports, no ads", posts)
        kind, kw = self.claude.calls[-1]
        self.assertEqual((kind, kw["model"], kw["output_config"]["effort"]), ("plain", "claude-haiku-5-5", "low"),
                         "Haiku has no server-side fallback: no beta call")
        self.assertTrue(all(o["source"].startswith("fast-llm:claude-haiku-5-5") for o in out.values()))
        self.assertGreater(min(o["score"] for o in out.values()), 0.5)

    def test_claude_failure_falls_back_to_keywords(self):
        import anthropic
        self.claude.messages.create = mock.Mock(side_effect=anthropic.APIConnectionError(request=mock.MagicMock()))
        db.ex("DELETE FROM prompt_intents")
        intent, src = llm.prompt_intent("no football please")
        self.assertEqual(src, "heuristic")
        self.assertIn("sports", intent["drop_topics"])

    def test_opus_gets_fallbacks(self):
        llm._call([{"type": "text", "text": "x"}], llm.LABEL_ONE_SCHEMA, 1000, model="claude-opus-5-5")
        kind, kw = self.claude.calls[-1]
        self.assertEqual((kind, kw["fallbacks"]), ("beta", "default"))


if __name__ == "__main__":
    unittest.main()
