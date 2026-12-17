"""The AI paths with mocked clients (no API is called): OpenAI by default (labelling batch, version A,
embeddings), and Claude behind ANTHROPIC_API_KEY.

Run from backend/:  .venv/bin/python -m unittest discover tests
"""
import base64
import io
import json
import unittest
from types import SimpleNamespace as NS
from unittest import mock

import _env  # noqa: F401  (sets up the test environment first)

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from app import chat, config, db, embed, labelling, llm  # noqa: E402

LABEL = {"kind": "photo", "sponsored": False, "topics": ["travel_bogus", "holiday_updates"], "description": "A beach."}
INTENT = {"boost_topics": ["holiday_updates"], "drop_topics": ["sports"], "exclude_sponsored": True, "exclude_kinds": [],
          "themes": ["beach trips"], "avoid_themes": [], "keywords": ["beach", "strand"], "avoid_keywords": []}


def chat_answer(data, finish="stop"):
    return {"choices": [{"finish_reason": finish, "message": {"content": json.dumps(data)}}]}


class FakeOpenAI:
    """Embeddings, files and batches of the OpenAI SDK."""

    def __init__(self):
        self.inputs, self.batch_lines, self.status = [], [], "in_progress"
        self.embeddings = NS(create=self._embed)
        self.files = NS(create=self._file, content=self._content)
        self.batches = NS(create=self._bcreate, retrieve=self._bget)

    def with_options(self, **kw):
        return self

    def _embed(self, model, input, dimensions):
        self.inputs.append((model, list(input), dimensions))
        rng = np.random.default_rng(len(self.inputs))
        return NS(data=[NS(index=i, embedding=rng.normal(size=dimensions).tolist()) for i in range(len(input))])

    def _file(self, file, purpose):
        self.batch_lines = [json.loads(x) for x in file[1].decode().splitlines()]
        self.purpose = purpose
        return NS(id="file_in")

    def _bcreate(self, input_file_id, endpoint, completion_window, metadata=None):
        self.endpoint = endpoint
        return NS(id="batch_test")

    def _bget(self, batch_id):
        done = self.status == "completed"
        return NS(status=self.status, request_counts=NS(total=len(self.batch_lines), completed=0, failed=0),
                  output_file_id="file_out" if done else None, error_file_id="file_err" if done else None, errors=None)

    def _content(self, file_id):
        lines = []
        if file_id == "file_out":  # the first request's answer is cut off, the last one ends in the error file
            for i, r in enumerate(self.batch_lines[:-1]):
                body = chat_answer(LABEL | {"id": r["custom_id"]}, "length" if i == 0 else "stop")
                lines.append({"custom_id": r["custom_id"], "response": {"status_code": 200, "body": body}, "error": None})
        else:
            r = self.batch_lines[-1]
            lines.append({"custom_id": r["custom_id"], "response": {"status_code": 400, "body": {"error": {"message": "bad image"}}},
                          "error": None})
        return NS(text="\n".join(json.dumps(x) for x in lines))


class FakeHTTP:
    """requests.post for chat completions (chat.py)."""

    def __init__(self):
        self.bodies = []

    def __call__(self, url, json=None, timeout=None, headers=None):
        self.bodies.append(json)
        props = json["response_format"].get("json_schema", {}).get("schema", {}).get("properties", {})
        data = INTENT if "boost_topics" in props else LABEL | {"id": "x"}
        return NS(status_code=200, headers={}, text="", json=lambda: chat_answer(data))


class FakeAnthropic:
    def __init__(self):
        self.calls, self.batch_requests, self.status = [], [], "in_progress"
        self.messages = NS(create=lambda **kw: self._reply("plain", kw),
                           batches=NS(create=self._bcreate, retrieve=self._bget, results=self._bresults))
        self.beta = NS(messages=NS(create=lambda **kw: self._reply("beta", kw)))

    def _reply(self, kind, kw):
        self.calls.append((kind, kw))
        return NS(stop_reason="end_turn", content=[NS(type="text", text=json.dumps(LABEL | {"id": "x"}))])

    def _bcreate(self, requests):
        self.batch_requests = requests
        return NS(id="msgbatch_test")

    def _bget(self, batch_id):
        return NS(processing_status=self.status, request_counts=NS(model_dump=lambda: {"succeeded": len(self.batch_requests)}))

    def _bresults(self, batch_id):
        for r in self.batch_requests:
            msg = NS(stop_reason="end_turn", content=[NS(type="text", text=json.dumps(LABEL | {"id": r["custom_id"]}))])
            yield NS(custom_id=r["custom_id"], result=NS(type="succeeded", message=msg))


class AIPaths(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db.init_db()
        (config.MEDIA_DIR / "nasa").mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (2000, 1500), "navy").save(config.MEDIA_DIR / "nasa" / "a.jpg")

    def setUp(self):
        db.ex("DELETE FROM label_jobs")
        db.ex("DELETE FROM post_labels")
        db.ex("DELETE FROM prompt_intents")
        db.ex("DELETE FROM post_vectors")
        db.ex("DELETE FROM posts WHERE shortcode LIKE 'X%'")
        for i, (u, img) in enumerate([("nasa", "nasa/a.jpg"), ("nasa", None), ("svt", None), ("olympics", None), ("svt", None)]):
            db.ex("INSERT OR REPLACE INTO posts(shortcode, username, taken_at, caption, likes, comments, is_video, image_file,"
                  " accessibility, url, fetched_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (f"P{i}", u, f"2026-12-1{i}T10:00:00+00:00", "Holiday at the beach #travel", 10 + i, 1, 0, img, "", "", db.now_iso()))
        self.oai, self.http = FakeOpenAI(), FakeHTTP()
        embed._openai = self.oai
        chat._paused.clear()
        p = mock.patch.object(chat.requests, "post", self.http)
        p.start()
        self.addCleanup(p.stop)

    def test_openai_is_the_default(self):
        self.assertEqual((config.LLM_PROVIDER, config.LABEL_MODEL, config.PROMPT_MODEL), ("openai", "gpt-6.2-sol", "gpt-6-luna"))
        self.assertEqual((config.CHAT_MODEL, config.CHAT_VISION_MODEL), ("gpt-6-luna", "gpt-6-luna"))
        self.assertEqual((config.EMBED_PROVIDER, config.EMBED_MODEL, config.EMBED_DIM), ("openai", "text-embedding-3-large", 1024))

    def test_label_request_always_has_the_picture(self):
        body = llm.label_request(db.q1("SELECT * FROM posts WHERE shortcode='P0'"))
        self.assertEqual((body["model"], body["reasoning_effort"]), ("gpt-6.2-sol", "medium"))
        self.assertEqual(body["response_format"]["type"], "json_schema")
        img = [b for b in body["messages"][0]["content"] if b["type"] == "image_url"]
        self.assertEqual((len(img), img[0]["image_url"]["detail"]), (1, "high"))
        data = base64.b64decode(img[0]["image_url"]["url"].split(",", 1)[1])
        self.assertEqual(max(Image.open(io.BytesIO(data)).size), 1024)

    def test_openai_batch_trial_import_and_skip(self):
        job = labelling.start(trial=3)
        self.assertEqual((job["job"]["posts"], self.oai.endpoint, self.oai.purpose), (3, "/v1/chat/completions", "batch"))
        self.assertEqual({r["url"] for r in self.oai.batch_lines}, {"/v1/chat/completions"})
        self.assertEqual({r["body"]["model"] for r in self.oai.batch_lines}, {"gpt-6.2-sol"})
        users = {db.q1("SELECT username FROM posts WHERE shortcode=?", (r["custom_id"],))["username"] for r in self.oai.batch_lines}
        self.assertEqual(len(users), 3, "the trial is spread over the creators")
        self.assertIn("error", labelling.start(trial=3), "a second batch waits for the first")
        labelling.poll()
        self.assertEqual(db.q1("SELECT status FROM label_jobs")["status"], "running")
        self.oai.status = "completed"
        labelling.poll()
        st = labelling.status()
        self.assertEqual(st["job"]["status"], "imported")
        self.assertEqual((st["job"]["counts"]["imported"], st["job"]["counts"]["failed"]), (1, 2), "cut off + error file")
        good = [lab for lab in st["labels"] if lab["model"] == "gpt-6.2-sol"]
        self.assertEqual(len(good), 1)
        self.assertEqual(good[0]["topics"], ["holiday_updates"], "unknown topics are dropped")
        self.assertEqual(st["job"]["embedded"], 1, "imported posts are embedded with the new model")
        # the whole pool: the labelled post is skipped, the failed ones are sent again
        self.oai.status = "in_progress"
        labelling.start()
        self.assertEqual(len(self.oai.batch_lines), 4)
        self.assertNotIn(good[0]["post"], {r["custom_id"] for r in self.oai.batch_lines})

    def test_version_a_reads_with_luna_and_logs_the_source(self):
        for i in range(10):  # the vectors count from 10 posts up
            db.ex("INSERT OR REPLACE INTO posts(shortcode, username, taken_at, caption, likes, comments, is_video, url, fetched_at)"
                  " VALUES (?,?,?,?,?,?,?,?,?)", (f"X{i}", "skansen", "2026-12-01T10:00:00+00:00", f"Post {i}", 1, 0, 0, "", db.now_iso()))
        embed.backfill(200)
        posts = [dict(p, topics=["holiday_updates"], description="") for p in db.q("SELECT * FROM posts")]
        out = llm._fast_scores("Beach holidays please, no sports, no ads", posts)
        body = self.http.bodies[-1]
        self.assertEqual((body["model"], body["reasoning_effort"]), ("gpt-6-luna", "low"))
        self.assertNotIn("temperature", body)
        self.assertTrue(all(o["source"].startswith("fast-llm:gpt-6-luna") for o in out.values()))
        self.assertTrue(any(o["source"].endswith("+vec:text-embedding-3-large") for o in out.values()))
        self.assertGreater(min(o["score"] for sc, o in out.items() if sc.startswith("P")), 0.5)

    def test_openai_failure_falls_back_to_keywords(self):
        self.http.__class__ = type("Down", (FakeHTTP,), {"__call__": lambda s, *a, **k: NS(status_code=500, headers={}, text="down")})
        intent, src = llm.prompt_intent("no football please")
        self.assertEqual(src, "heuristic")
        self.assertIn("sports", intent["drop_topics"])

    def test_few_new_posts_labelled_live_many_wait_for_the_batch(self):
        llm.label_posts(["P0"])
        self.assertEqual(self.http.bodies[-1]["model"], "gpt-6.2-sol")
        self.assertEqual(db.q1("SELECT label_model FROM post_labels WHERE shortcode='P0'")["label_model"], "gpt-6.2-sol")
        n = len(self.http.bodies)
        with mock.patch.object(config, "LABEL_LIVE_MAX", 2):
            llm.label_posts(["P1", "P2", "P3"])
        self.assertEqual(len(self.http.bodies), n, "no live calls for a first fetch")
        self.assertEqual(db.q1("SELECT source FROM post_labels WHERE shortcode='P1'")["source"], "heuristic")

    def test_claude_behind_its_key(self):
        claude = FakeAnthropic()
        llm._client = claude
        with mock.patch.multiple(config, LLM_PROVIDER="anthropic", LABEL_MODEL="claude-opus-5-5", PROMPT_MODEL="claude-haiku-5-5",
                                 USE_CHAT_API=False):
            job = labelling.start(trial=2)
            self.assertEqual(job["job"]["model"], "claude-opus-5-5")
            self.assertEqual(claude.batch_requests[0]["params"]["model"], "claude-opus-5-5")
            claude.status = "ended"
            labelling.poll()
            self.assertEqual(labelling.status()["job"]["counts"]["imported"], 2)
            llm._call([{"type": "text", "text": "x"}], llm.LABEL_ONE_SCHEMA, 1000)
            self.assertEqual((claude.calls[-1][0], claude.calls[-1][1]["model"]), ("plain", "claude-haiku-5-5"),
                             "Haiku has no server-side fallback")
            llm._call([{"type": "text", "text": "x"}], llm.LABEL_ONE_SCHEMA, 1000, model="claude-opus-5-5")
            self.assertEqual((claude.calls[-1][0], claude.calls[-1][1]["fallbacks"]), ("beta", "default"))


if __name__ == "__main__":
    unittest.main()
