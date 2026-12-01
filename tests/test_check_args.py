# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Pauhu Ltd
"""Offline tests: python3 tests/test_check_args.py (exits 1 on any failure).
Uses a local stand-in server on 127.0.0.1; no key or network needed."""
import time, io, json, os, sys, threading
from contextlib import redirect_stdout, redirect_stderr
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer as HTTPServer
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pauhu_tools
from pauhu_tools import check_args, parse_reply, main, Client

S = {"type": "object", "required": ["q"], "additionalProperties": False,
     "properties": {"q": {"type": "string", "minLength": 1},
                    "n": {"type": "integer", "minimum": 1, "maximum": 10},
                    "x": {"type": "number", "maximum": 5},
                    "flag": {"enum": [1, "a", [1]]},
                    "lang": {"enum": ["en", "fi", "sv"]},
                    "tags": {"type": "array", "items": {"type": "string"}}}}
cases = [
    ("valid", {"q": "x", "n": 3, "lang": "fi", "tags": ["a"]}, True),
    ("integral float is integer", {"q": "x", "n": 3.0}, True),
    ("missing required", {"n": 3}, False),
    ("wrong type", {"q": 5}, False),
    ("bool is not integer", {"q": "x", "n": True}, False),
    ("bool is not enum 1", {"q": "x", "flag": True}, False),
    ("nested bool not enum [1]", {"q": "x", "flag": [True]}, False),
    ("nested enum match", {"q": "x", "flag": [1]}, True),
    ("NaN rejected", {"q": "x", "x": float("nan")}, False),
    ("below minimum", {"q": "x", "n": 0}, False),
    ("not in enum", {"q": "x", "lang": "de"}, False),
    ("extra field", {"q": "x", "zz": 1}, False),
    ("bad array item", {"q": "x", "tags": [1]}, False),
    ("empty string", {"q": ""}, False),
]
bad = 0
def fail(m):
    global bad; bad += 1; print("FAIL " + m)
for name, val, ok in cases:
    if (not check_args(S, val)) != ok:
        fail(f"{name}: {check_args(S, val)}")
if parse_reply('event: message\ndata: {"id":1,"result":{"ok":1}}\n\n') != [{"id": 1, "result": {"ok": 1}}]:
    fail("sse parse")

KEY = "k-secret-123"
MODE = {"m": "ok"}
TOOL = {"name": "echo", "inputSchema": {"type": "object", "required": ["q"], "properties": {"q": {"type": "string"}}}}
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        m, rid = body.get("method"), body.get("id")
        if rid is None:
            self.send_response(202); self.end_headers(); return
        if MODE["m"] == "bool-id" and m == "initialize":
            rid = True; res = {"protocolVersion": "2025-06-18"}
        elif m == "initialize":
            res = {"protocolVersion": "1999-01-01" if MODE["m"] == "bad-proto" else "2025-06-18"}
        elif m == "tools/list":
            t = dict(TOOL, description="x" * 94 + KEY) if MODE["m"] == "desc-key" else TOOL
            res = {"tools": [t]}
        elif MODE["m"] == "trickle":
            self.send_response(200); self.send_header("Content-Length", "100"); self.end_headers()
            for _ in range(200):
                self.wfile.write(b" "); self.wfile.flush(); time.sleep(0.1)
            return
        elif MODE["m"] == "late-eof":
            out = json.dumps({"jsonrpc": "2.0", "id": rid, "result": {"content": []}}).encode()
            self.send_response(200); self.end_headers(); self.wfile.write(out); self.wfile.flush()
            time.sleep(6); self.close_connection = True; return
        elif MODE["m"] == "short-json":
            out = json.dumps({"jsonrpc": "2.0", "id": rid, "result": {"content": []}}).encode()
            self.send_response(200); self.send_header("Content-Length", str(len(out) + 10)); self.end_headers()
            self.wfile.write(out); self.close_connection = True; return
        elif MODE["m"] == "chunk-trickle":
            self.protocol_version = "HTTP/1.1"
            self.send_response(200); self.send_header("Transfer-Encoding", "chunked"); self.end_headers()
            self.wfile.write(b"64\r\n"); self.wfile.flush()
            for _ in range(60):
                self.wfile.write(b" "); self.wfile.flush(); time.sleep(0.1)
            return
        elif MODE["m"] == "slow-error":
            self.send_response(500); self.end_headers(); self.wfile.flush()
            time.sleep(6); self.wfile.write(b"e")
            return
        elif MODE["m"] == "short":
            self.send_response(200); self.send_header("Content-Length", "100"); self.end_headers(); self.wfile.write(b"{"); return
        elif MODE["m"] == "huge":
            res = {"content": [{"type": "text", "text": "y" * (9 * 1024 * 1024)}]}
        elif MODE["m"] == "echo-key":
            self.send_response(401); self.end_headers(); self.wfile.write(self.headers["Authorization"].encode()); return
        elif MODE["m"] == "echo-key-long":
            self.send_response(401); self.end_headers(); self.wfile.write(b"x" * 290 + KEY.encode()); return
        elif MODE["m"] == "key-in-result":
            res = {"content": [{"type": "text", "text": "you sent " + KEY}]}
        elif MODE["m"] == "wrong-id":
            rid = 999; res = {"content": []}
        elif MODE["m"] == "is-error":
            res = {"isError": True, "content": [{"type": "text", "text": "tool failed"}]}
        elif MODE["m"] == "not-json":
            self.send_response(200); self.end_headers(); self.wfile.write(b"<html>"); return
        else:
            res = {"content": [{"type": "text", "text": "ok"}]}
        out = json.dumps({"jsonrpc": "2.0", "id": rid, "result": res}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Mcp-Session-Id", "s1"); self.end_headers(); self.wfile.write(out)
srv = HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
os.environ["PAUHU_DEV_KEY"] = KEY
pauhu_tools.URL = f"http://127.0.0.1:{srv.server_port}/mcp"
Client.__init__.__defaults__ = (pauhu_tools.URL,)

def run(argv):
    o, e = io.StringIO(), io.StringIO()
    with redirect_stdout(o), redirect_stderr(e):
        rc = main(argv)
    return rc, o.getvalue() + e.getvalue()
pauhu_tools.DEADLINE = 1
for mode, argv, want in [("ok", ["call", "echo", '{"q":"hi"}'], 0),
                         ("ok", ["call", "echo", '{}'], 3),
                         ("ok", ["call", "nope", '{}'], 1),
                         ("wrong-id", ["call", "echo", '{"q":"hi"}'], 1),
                         ("is-error", ["call", "echo", '{"q":"hi"}'], 1),
                         ("not-json", ["call", "echo", '{"q":"hi"}'], 1),
                         ("echo-key", ["call", "echo", '{"q":"hi"}'], 1),
                         ("echo-key-long", ["call", "echo", '{"q":"hi"}'], 1),
                         ("key-in-result", ["call", "echo", '{"q":"hi"}'], 0),
                         ("ok", ["schema"], 2),
                         ("desc-key", ["list"], 0),
                         ("bad-proto", ["list"], 1),
                         ("huge", ["call", "echo", '{"q":"hi"}'], 1),
                         ("ok", ["call", "echo", '{"q":"hi","z":NaN}'], 2),
                         ("ok", ["call", "echo", '{"q":"hi","z":[Infinity]}'], 2),
                         ("ok", ["call", "echo", '{"q":"hi","z":1e400}'], 2),
                         ("short", ["call", "echo", '{"q":"hi"}'], 1),
                         ("trickle", ["call", "echo", '{"q":"hi"}'], 1),
                         ("late-eof", ["call", "echo", '{"q":"hi"}'], 1),
                         ("short-json", ["call", "echo", '{"q":"hi"}'], 1),
                         ("chunk-trickle", ["call", "echo", '{"q":"hi"}'], 1),
                         ("slow-error", ["call", "echo", '{"q":"hi"}'], 1),
                         ("ok", ["list", "extra"], 2)]:
    MODE["m"] = mode
    t0 = time.monotonic()
    rc, out = run(argv)
    if mode in ("trickle", "late-eof", "chunk-trickle", "slow-error") and time.monotonic() - t0 > 2:
        fail(f"{mode}: deadline not enforced ({time.monotonic() - t0:.1f}s)")
    if rc != want:
        fail(f"{mode} {argv[:2]} rc={rc} want {want}: {out[:120]}")
    if KEY in out or KEY[:6] in out:
        fail(f"{mode}: key printed")
MODE["m"] = "bool-id"
try:
    Client(KEY).start(); fail("reply id true accepted for request id 1")
except RuntimeError:
    pass
try:
    Client(KEY, "http://example.com/mcp"); fail("plain http to a remote host accepted")
except ValueError:
    pass
os.environ.pop("PAUHU_DEV_KEY")
if run(["list"])[0] != 2:
    fail("no key must exit 2")
srv.shutdown()
print("PASS" if not bad else f"{bad} failed"); sys.exit(1 if bad else 0)
