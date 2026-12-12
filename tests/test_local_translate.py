"""Local translation transport, resume and exact-label write regression checks."""

import argparse
import copy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from game_loc_kit import local_translate as local
from game_loc_kit import translation_review as review


class LocalTranslateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.relative = "Example_USen/example.msbt.json"
        self.source = "{TAG:0000}Press \ue0a0 to continue."
        review.write(self.root / review.CONTRACT, "fixture translation rules")
        self.data = {
            "entries": [
                {"label": "one", "src": self.source, "dst": ""},
                {"label": "two", "src": "Hello!", "dst": "Chào!"},
            ]
        }
        review.write(self.root / "raw" / self.relative, self.data)
        review.write(self.root / "translated" / self.relative, self.data)
        self.calls = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                self.respond(
                    {
                        "models": [
                            {
                                "name": local.DEFAULT_MODEL,
                                "digest": "test-digest",
                                "size": 1024,
                            }
                        ]
                    }
                    if self.path == "/api/tags"
                    else {"version": "fixture-1"}
                )

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path == "/api/show":
                    self.respond({"model_info": {"general.architecture": "fixture"}})
                    return
                owner.calls.append(body)
                payload = json.loads(body["messages"][1]["content"])
                rows = []
                for row in payload["entries"]:
                    parts = (
                        {"s1": "Nhấn", "s2": "để tiếp tục."}
                        if row["label"] == "one"
                        else {"s0": "Xin chào!"}
                    )
                    rows.append(
                        dict(
                            label=row["label"],
                            parts=parts,
                            status="translated",
                            speaker="system",
                            listener="player",
                            situation="UI hint",
                            context_evidence="source describes a control",
                            notes="fixture response",
                        )
                    )
                reply = owner.modify_reply({"entries": rows})
                self.respond(
                    {
                        "message": {"content": json.dumps(reply)},
                        "done": True,
                        "done_reason": "stop",
                        "prompt_eval_count": 200,
                    }
                )

            def respond(self, data):
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(data).encode())

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.close_server)
        self.client = local.Ollama(
            f"http://127.0.0.1:{self.server.server_port}", timeout=2
        )
        self.modify_reply = lambda response: response
        self.args = argparse.Namespace(
            out=self.root / "run",
            model=local.DEFAULT_MODEL,
            scope="Example_USen",
            mode="all",
            limit=20,
            batch_size=1,
            window=1,
            num_ctx=32768,
            num_predict=4096,
            retries=1,
            label=None,
            project_name="Fixture Game",
        )

    def close_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def current(self):
        return review.read(self.root / "translated" / self.relative)

    def draft_path(self):
        manifest = review.read(self.args.out / "run.json")
        return self.args.out / manifest["drafts"][0]

    def test_real_http_generation_resume_and_apply_no_ledger(self):
        before = self.current()
        self.assertEqual(local.run(self.root, self.args, self.client), 0)
        self.assertEqual(self.current(), before)
        self.assertEqual(len(self.calls), 2)
        local.run(self.root, self.args, self.client)
        self.assertEqual(len(self.calls), 2, "resume must reuse valid cached inference")
        self.assertFalse(self.calls[0]["stream"])
        self.assertFalse(self.calls[0]["think"])
        local.apply_run(self.root, self.args.out)
        self.assertEqual(
            self.current()["entries"][0]["dst"], "{TAG:0000}Nhấn \ue0a0 để tiếp tục."
        )
        self.assertEqual(review.read(self.args.out / "backups" / self.relative), before)
        self.assertFalse(
            (self.root / "docs/quality/translation_review_ledger.json").exists()
        )
        with self.assertRaisesRegex(ValueError, "Stale"):
            local.apply_run(self.root, self.args.out)

    def test_shield_and_assembly_preserve_controls_and_reject_injected_markers(self):
        masked, protected = local.shield(self.source)
        self.assertNotIn("\ue0a0", masked)
        self.assertEqual(
            local.assemble_parts(local.PROTECTED.split(self.source), protected),
            self.source,
        )
        astral_src = "Press \U000f0001 now."
        astral_masked, astral_protected = local.shield(astral_src)
        self.assertNotIn("\U000f0001", astral_masked)
        self.assertEqual(
            local.assemble_parts(["Nhấn", "ngay."], astral_protected, ["Press", "now."]),
            "Nhấn \U000f0001 ngay.",
        )
        for invalid in (
            [],
            ["Nhấn để tiếp tục."],
            ["", "[[KEEP_0000]]", ""],
            ["", "\ue0a1", ""],
            ["", "{TAG:0000}", ""],
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                local.assemble_parts(invalid, protected)
        with self.assertRaisesRegex(ValueError, "PUA glyphs"):
            local.check_translation(self.source, "{TAG:0000}Nhấn \ue0a1.")

    def test_changed_context_or_contract_blocks_apply(self):
        local.run(self.root, self.args, self.client)
        data = self.current()
        data["entries"][1]["dst"] = "Changed neighbor"
        review.write(self.root / "translated" / self.relative, data)
        with self.assertRaisesRegex(ValueError, "Stale"):
            local.apply_run(self.root, self.args.out)
        self.assertEqual(self.current()["entries"][0]["dst"], "")
        (self.root / review.CONTRACT).write_text("different contract", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Contract"):
            local.apply_run(self.root, self.args.out)

    def test_resume_blocks_changed_model_or_inputs(self):
        local.run(self.root, self.args, self.client)
        self.args.num_ctx = 65536
        with self.assertRaisesRegex(ValueError, "changed"):
            local.run(self.root, self.args, self.client)
        self.assertEqual(len(self.calls), 2)

    def test_failed_response_is_not_cached_or_applied(self):
        self.modify_reply = lambda response: {"entries": []}
        self.assertEqual(local.run(self.root, self.args, self.client), 2)
        self.assertEqual(len(self.calls), 4, "one retry per batch")
        self.assertEqual(list((self.args.out / "cache").glob("*.json")), [])
        with self.assertRaisesRegex(ValueError, "No valid"):
            local.apply_run(self.root, self.args.out)
        self.assertEqual(self.current(), self.data)

    def test_needs_context_is_retained_but_not_written(self):
        def change(response):
            for row in response["entries"]:
                row.update(
                    status="needs_context", parts={}, notes="Need runtime speaker evidence"
                )
            return response

        self.modify_reply = change
        self.assertEqual(local.run(self.root, self.args, self.client), 0)
        draft = review.read(self.draft_path())
        self.assertEqual(draft["entries"][0]["status"], "needs_context")
        self.assertFalse(draft["entries"][0]["approved"])
        with self.assertRaisesRegex(ValueError, "No valid"):
            local.apply_run(self.root, self.args.out)

    def test_apply_exact_selected_label_preserves_other_entries(self):
        local.run(self.root, self.args, self.client)
        local.apply_run(self.root, self.args.out, ["one"])
        self.assertEqual(self.current()["entries"][1], self.data["entries"][1])

    def test_duplicate_reply_labels_rejected(self):
        packet = review.packet(self.root, self.relative, ["one"], 1)
        _, protected = local.make_request(packet, local.DEFAULT_MODEL, 32768, 4096)
        row = dict(
            label="one",
            status="translated",
            parts={"s1": "Nhấn", "s2": "."},
            speaker="system",
            listener="player",
            situation="hint",
            context_evidence="source",
            notes="",
        )
        with self.assertRaisesRegex(ValueError, "duplicate"):
            local.decode_reply({"entries": [row, row]}, packet, protected)

    def test_scope_missing_only_and_path_escape(self):
        jobs = local.select_jobs(self.root, "Example_USen", "missing", 20)
        self.assertEqual(jobs[0]["labels"], ["one"])
        with self.assertRaises(ValueError):
            local.select_jobs(self.root, "../raw", "all", 20)
        with self.assertRaises(ValueError):
            local.select_jobs(self.root, self.relative, "all", 20, ["bad-label"])

    def test_local_transport_rejects_remote_endpoint_and_cloud_models(self):
        for endpoint in (
            "https://127.0.0.1:11434",
            "http://ollama.com",
            "http://10.0.0.1:11434",
            "http://127.0.0.1:11434/foo",
            "http://user@127.0.0.1:11434",
        ):
            with self.subTest(endpoint=endpoint), self.assertRaises(ValueError):
                local.Ollama(endpoint)
        with self.assertRaisesRegex(ValueError, "Cloud"):
            self.client.model_info("qwen3:cloud")
        original = self.client.call
        self.client.call = lambda path, body=None: (
            {"remote_host": "ollama.com", "model_info": {}}
            if path == "/api/show"
            else original(path, body)
        )
        with self.assertRaisesRegex(ValueError, "Remote-backed"):
            self.client.model_info(local.DEFAULT_MODEL)

    def test_invalid_draft_blocks_all_files_before_write(self):
        local.run(self.root, self.args, self.client)
        draft = review.read(self.draft_path())
        draft["entries"][1]["proposal"] = "Added glyph \ue0a0"
        review.write(self.draft_path(), draft)
        with self.assertRaisesRegex(ValueError, "PUA glyphs"):
            local.apply_run(self.root, self.args.out)
        self.assertEqual(self.current(), self.data)

    def test_outside_planned_label_rejected(self):
        self.args.limit = 1
        local.run(self.root, self.args, self.client)
        draft = review.read(self.draft_path())
        new = copy.deepcopy(draft["entries"][0])
        new.update(label="two", src="Hello!", before="Chào!", proposal="Chào bạn!")
        draft["entries"].append(new)
        review.write(self.draft_path(), draft)
        with self.assertRaisesRegex(ValueError, "outside planned"):
            local.apply_run(self.root, self.args.out)
        self.assertEqual(self.current(), self.data)

    def test_http_proxy_cannot_redirect_local_requests(self):
        with patch.dict(
            "os.environ",
            {
                "HTTP_PROXY": "http://127.0.0.1:1",
                "http_proxy": "http://127.0.0.1:1",
                "NO_PROXY": "",
            },
        ):
            client = local.Ollama(self.client.endpoint, timeout=2)
            self.assertEqual(
                client.model_info(local.DEFAULT_MODEL)["digest"], "test-digest"
            )

    def test_truncated_model_output_is_rejected(self):
        self.client.call = lambda *args: {
            "message": {"content": '{"entries":[]}'},
            "done": True,
            "done_reason": "length",
        }
        with self.assertRaisesRegex(ValueError, "finish normally"):
            self.client.translate({"options": {"num_ctx": 32768}})
        self.client.call = lambda *args: {
            "message": {"content": '{"entries":[]}'},
            "done": True,
            "done_reason": "stop",
            "prompt_eval_count": 32760,
        }
        with self.assertRaisesRegex(ValueError, "truncated"):
            self.client.translate({"options": {"num_ctx": 32768}})

    def test_every_file_is_checked_before_any_write(self):
        other = "Example_USen/second.msbt.json"
        review.write(self.root / "raw" / other, self.data)
        review.write(self.root / "translated" / other, self.data)
        local.run(self.root, self.args, self.client)
        changed = copy.deepcopy(self.data)
        changed["entries"][1]["dst"] = "Concurrent change"
        review.write(self.root / "translated" / other, changed)
        with self.assertRaisesRegex(ValueError, "Stale"):
            local.apply_run(self.root, self.args.out)
        self.assertEqual(self.current(), self.data)
        self.assertFalse((self.args.out / "backups" / self.relative).exists())

    def test_write_to_corpus_as_output_is_blocked(self):
        self.args.out = self.root / "translated/generated"
        with self.assertRaisesRegex(ValueError, "--out"):
            local.run(self.root, self.args, self.client)
        self.assertEqual(len(self.calls), 0)

    def test_redirect_does_not_contact_remote_server(self):
        with self.assertRaisesRegex(ValueError, "redirect"):
            local.NoRedirect().redirect_request(
                None, None, 302, "", {}, "https://ollama.com"
            )

    def test_raw_binary_controls_and_broken_unicode_are_blocked(self):
        for text in ("Chào\x0e", "Chào\x0f", "Chào\ud800"):
            with self.subTest(text=repr(text)), self.assertRaisesRegex(
                ValueError, "control character"
            ):
                local.check_translation("Hello", text)

    def test_spacing_and_empty_slots_around_controls_are_preserved(self):
        source = "Rotate \ue227"
        _, values = local.shield(source)
        self.assertEqual(
            local.assemble_parts(["Xoay", ""], values, ["Rotate", ""]),
            "Xoay \ue227",
        )
        with self.assertRaisesRegex(ValueError, "Empty source parts"):
            local.assemble_parts(["Xoay", "thêm ý"], values, ["Rotate", ""])
        with self.assertRaisesRegex(ValueError, "must not be dropped"):
            local.assemble_parts(["", ""], values, ["Rotate", ""])

    def test_control_only_labels_do_not_spend_inference(self):
        data = self.current()
        data["entries"][0]["src"] = "{TAG:0000}\ue0a0"
        review.write(self.root / "raw" / self.relative, data)
        review.write(self.root / "translated" / self.relative, data)
        jobs = local.select_jobs(self.root, "Example_USen", "all", 0)
        self.assertEqual(jobs[0]["labels"], ["two"])


if __name__ == "__main__":
    unittest.main()
