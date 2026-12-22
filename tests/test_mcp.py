"""Self-checks for the MCP server: handshake, tool list, a read and an edit through tools/call, errors, settings an AI may
change, long jobs beside quick ones, the HTTP transport with its key and local-only guard, and handing a file to the open
window. Run: py -3.14 -m unittest tests.test_mcp (from the app folder)."""
import http.client
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

_data = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ.setdefault("AUTOCAPTION_DATA", _data.name)       # before autocaption is imported: never the user's settings

from autocaption import __version__, config, mcpserver as S, options, tidy, transcript as T


def call(name, **args):
    r = S.handle({"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": name, "arguments": args}})
    res = r["result"]
    return res.get("isError", False), (res["content"][0]["text"] if res.get("isError") else json.loads(res["content"][0]["text"]))


class Mcp(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.media = Path(self.dir.name) / "v.mp4"
        self.media.write_bytes(b"")
        ws = [["Hello", 0.0, 0.4, 0.95], ["wrld.", 0.5, 0.9, 0.2], ["Bye.", 2.0, 2.4, 0.9]]
        lines, ids = T.build_lines(ws, [0, 0, 1])
        T.save(self.media, T.new(self.media, lines, ids, {"duration": 3, "language": "en", "model": "m", "options": {}}))

    def tearDown(self):
        self.dir.cleanup()

    def test_handshake_and_list(self):
        r = S.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}})
        self.assertEqual(r["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(r["result"]["serverInfo"]["version"], __version__)
        self.assertIsNone(S.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        tools = S.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
        self.assertIn("transcribe", [t["name"] for t in tools])
        self.assertTrue(all(t["inputSchema"]["type"] == "object" for t in tools))
        props = next(t for t in tools if t["name"] == "transcribe")["inputSchema"]["properties"]
        self.assertLessEqual(options.DEFAULTS.keys(), props.keys())
        self.assertEqual(props["track"]["type"], "integer")

    def test_read_and_edit(self):
        err, data = call("get_transcript", media=str(self.media))
        self.assertFalse(err)
        self.assertEqual([x["text"] for x in data["items"]], ["Hello wrld.", "Bye."])
        self.assertTrue(data["items"][0]["marked"])
        err, line = call("edit_line", media=str(self.media), line="L1", text="Hello world.")
        self.assertFalse(err)
        self.assertEqual((line["text"], line["marked"], line["as_heard"]), ("Hello world.", False, "Hello wrld."))
        self.assertTrue((Path(self.dir.name) / "v.captions.json").exists())     # every edit refreshes it

    def test_edits_at_the_same_time_are_all_kept(self):
        ts = [threading.Thread(target=call, args=("assign_speaker",),
                               kwargs=dict(media=str(self.media), lines=["L1"], speaker="new")) for _ in range(8)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(len(T.load(self.media)["speakers"]), 2 + 8)

    def test_a_jobs_warnings_reach_the_ai(self):
        def run(*a, on_event=None, **k):
            on_event("stage", "Tidying")
            on_event("warning", "1 of 3 parts failed")
            return []
        with mock.patch.object(S.tidy, "run", run):
            self.assertEqual(call("tidy_up", media=str(self.media))[1], {"suggestions": [], "warnings": ["1 of 3 parts failed"]})

    def test_errors(self):
        err, text = call("edit_line", media=str(self.media), line="L99", text="x")
        self.assertTrue(err)
        self.assertIn("L99", text)
        err, text = call("transcribe", media=str(self.media))
        self.assertTrue(err)
        self.assertIn("replace=true", text)
        err, text = call("split_line", media=str(self.media), line="L1", at="3")    # a string where a number goes
        self.assertTrue(err)
        for text, code in (("{", -32700), ("[]", -32600), ('"hi"', -32600), ("null", -32600), ('{"id": 4}', -32600),
                           ('{"id": 4, "method": "ping", "params": [1]}', -32600), ('{"id": 4, "method": "nope"}', -32601),
                           ('{"id": 4, "method": "tools/call", "params": {"name": ["x"]}}', -32603), ("[" * 100_000, -32700)):
            self.assertEqual(S.answer(text)["error"]["code"], code, text[:80])
        ok, bad = S.answer('[{"id": 1, "method": "ping"}, {"method": "notifications/x"}, 5]')
        self.assertEqual((ok["result"], bad["error"]["code"]), ({}, -32600))

    def test_settings(self):
        self.addCleanup(config.save, config.load())
        S.make_key()
        for k in ("ffmpeg", "models", "extra_models", "profiles", "mcp_port", "mcp_key", "after_effects", "nope"):
            err, text = call("set_settings", values={k: "x"})
            self.assertTrue(err and k in text, text)
        for values in ({"captions": {}}, {"captions.nope": 1}, {"captions.max_chars": "many"}, {"theme": "pink"},
                       {"style": "nope"}, {"whisper_model": r"\\evil\share"}, {"unsure": 0.5, "llm_model": "C:/x.gguf"}):
            self.assertTrue(call("set_settings", values=values)[0], values)
        self.assertEqual(config.load()["unsure"], 0.6)         # all of the values are changed, or none
        err, s = call("set_settings", values={"captions.max_chars": 37, "export.srt": False, "theme": "dark", "unsure": 0.5})
        self.assertFalse(err)
        self.assertEqual((s["captions"]["max_chars"], s["export"]["srt"], s["theme"]), (37, False, "dark"))
        self.assertNotIn("mcp_key", s)
        self.assertNotIn("mcp_key", call("get_settings")[1])
        self.assertTrue(config.load()["mcp_key"])               # hidden, not lost

    def test_stdio_answers_while_a_long_job_runs(self):
        code = ("import threading\nfrom autocaption import mcpserver as S\ngo = threading.Event()\n"
                "S.TOOLS['export'] = (lambda a, n: go.wait(20), '', {})\n"
                "S.TOOLS['list_styles'] = (lambda a, n: go.set() or 'quick', '', {})\nS.serve_stdio()")
        calls = "".join(json.dumps({"id": i, "method": "tools/call", "params": {"name": n}}) + "\n"
                        for i, n in enumerate(("export", "list_styles")))
        p = subprocess.run([sys.executable, "-c", code], input=calls, capture_output=True, text=True, cwd=config.APP, timeout=60)
        out = [json.loads(x) for x in p.stdout.splitlines()]
        self.assertEqual([(r["id"], r["result"]["content"][0]["text"]) for r in out], [(1, '"quick"'), (0, "true")], p.stderr)

    def test_a_client_that_leaves_loses_no_job(self):
        saved = Path(self.dir.name) / "saved"
        code = ("import pathlib, sys, threading\nfrom autocaption import mcpserver as S\nleft = threading.Event()\n"
                "def job(a, notify):\n    left.wait(20)\n    notify(0.5, 'Listening')\n    pathlib.Path(sys.argv[1]).touch()\n"
                "S.TOOLS['export'] = (job, '', {})\nS.serve_stdio()\nleft.set()")
        p = subprocess.Popen([sys.executable, "-c", code, str(saved)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, text=True, cwd=config.APP)
        p.stdout.close()
        p.stdin.write(json.dumps({"id": 1, "method": "tools/call", "params": {"name": "export", "_meta": {"progressToken": 1}}}) + "\n")
        p.stdin.close()
        p.wait(60)
        self.assertTrue(saved.exists())

    def _serve(self):
        self.addCleanup(config.save, config.load())
        srv = S.Server(0)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return srv, srv.server_address[1], S.make_key()

    def test_http(self):
        srv, port, key = self._serve()

        def ask(path="/mcp", body=None, method="POST", **headers):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            self.addCleanup(c.close)
            body = body if isinstance(body, (bytes, type(None))) else json.dumps(body).encode()
            c.request(method, path, body, headers)
            r = c.getresponse()
            return r.status, r.read().decode()
        ping, bearer = {"jsonrpc": "2.0", "id": 1, "method": "ping"}, {"Authorization": f"Bearer {key}"}
        for path, headers in ((f"/mcp?key={key}", {}), ("/mcp", bearer)):
            status, body = ask(path, ping, Origin="http://127.0.0.1:8080", **headers)
            self.assertEqual((status, json.loads(body)["result"]), (200, {}))
        self.assertEqual(ask("/mcp", {"method": "notifications/initialized"}, **bearer), (202, ""))
        self.assertEqual(json.loads(ask("/mcp", b"{", **bearer)[1])["error"]["code"], -32700)
        for path, headers in (("/mcp", {}), ("/mcp?key=wrong", {}), ("/mcp", {"Authorization": "Bearer ž".encode()})):
            status, body = ask(path, ping, **headers)
            self.assertEqual((status, len(body.splitlines())), (401, 1))
            self.assertNotIn(key, body)
        self.assertEqual(ask("/mcp", None, "GET")[0], 401)
        self.assertEqual(ask("/mcp", None, "GET", **bearer)[0], 405)
        self.assertEqual(ask("/mcp", None, "OPTIONS", Origin="http://localhost:1")[0], 204)
        self.assertEqual(ask("/.well-known/oauth-protected-resource", None, "GET")[0], 404)
        status, body = ask("/", None, "GET")                        # the how-to-connect page
        self.assertEqual(status, 200)
        self.assertIn(S.address(port, "KEY"), body)
        self.assertNotIn(key, body)
        for headers in ({"Origin": "https://evil.example"}, {"Host": "evil.example"}):
            self.assertEqual(ask("/mcp", ping, **bearer, **headers)[0], 403)
        self.assertEqual(ask("/mcp", b" " * (S.MAX_BODY + 1), **bearer)[0], 413)
        for size in ("many", "-1"):
            self.assertEqual(ask("/mcp", None, **bearer, **{"Content-Length": size})[0], 400)
        self.assertEqual(ask("/app/open", {"path": "x"}, **bearer)[0], 404)       # no window here
        with self.assertRaises(OSError):
            S.Server(port)              # a second server on the port fails instead of sharing it

    def test_hand_over(self):
        srv, port, key = self._serve()
        s = config.load()
        s["mcp_port"] = port
        config.save(s)
        self.assertFalse(S.hand_over("C:/v.mp4"))                   # an MCP server without a window
        got = []
        srv.open_handler = got.append
        self.assertTrue(S.hand_over("C:/čas.mp4"))
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        self.addCleanup(c.close)
        c.request("POST", "/app/open", b'{"path": "C:/evil.mp4"}')
        self.assertEqual(c.getresponse().status, 401)
        srv.shutdown()
        srv.server_close()
        for port in (port, 70000, "abc", None):         # nobody there, and settings that aren't ports
            config.save({**config.load(), "mcp_port": port})
            self.assertFalse(S.hand_over("C:/v.mp4"))
        self.assertRaises(config.Problem, S.serve_http, 70000)
        self.assertTrue(tidy._port(70000))
        self.assertEqual(got, ["C:/čas.mp4"])


if __name__ == "__main__":
    unittest.main()
