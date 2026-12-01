"""Pauhu tool-calling client (Python 3.9+, standard library only).

List the tools the Pauhu backend offers, check your arguments against a
tool's input schema before sending, and call it.

  python3 pauhu_tools.py list
  python3 pauhu_tools.py schema <tool>
  python3 pauhu_tools.py call <tool> '<json arguments>'

Needs PAUHU_DEV_KEY. Exit codes: 0 ok; 1 server, network or call error,
unknown tool, or a tool result marked as an error; 2 usage error, arguments
that are not JSON, missing key, or a non-https PAUHU_MCP_URL; 3 arguments do
not match the tool's schema (nothing was sent). The key is removed from
everything this client prints.

The argument check covers a subset of JSON Schema: type, required,
properties, additionalProperties false, enum, items, minimum, maximum,
minLength and maxLength. Other keywords are not checked here; the server
still validates every call.
"""
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Pauhu Ltd
import http.client, json, math, os, sys, threading, urllib.error, urllib.parse, urllib.request

URL = os.environ.get("PAUHU_MCP_URL", "https://mcp.pauhu.ai/mcp")
PROTOCOL = "2025-06-18"
MAX_REPLY = 8 * 1024 * 1024  # bytes
DEADLINE = 120  # seconds per reply
TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool,
         "object": dict, "array": list, "null": type(None)}


def _fits_type(a, value):
    if isinstance(value, bool):
        return a == "boolean"
    if a == "integer":
        return isinstance(value, int) or (isinstance(value, float) and value.is_integer())
    py = TYPES.get(a)
    return py is not None and isinstance(value, py)


def _same(a, b):
    """JSON equality: booleans never equal numbers; containers compare deeply."""
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    return type(a) is type(b) and a == b


def check_args(schema, value, path="arguments"):
    """Return a list of problems; empty means the value fits the checked subset."""
    t = schema.get("type")
    if t:
        allowed = t if isinstance(t, list) else [t]
        if not any(_fits_type(a, value) for a in allowed):
            return [f"{path}: expected {'/'.join(allowed)}, got {type(value).__name__}"]
    errs = []
    if "enum" in schema and not any(_same(value, e) for e in schema["enum"]):
        errs.append(f"{path}: {value!r} is not one of {schema['enum']}")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for k in schema.get("required", []):
            if k not in value:
                errs.append(f"{path}.{k}: required")
        for k, v in value.items():
            if k in props:
                errs += check_args(props[k], v, f"{path}.{k}")
            elif schema.get("additionalProperties") is False:
                errs.append(f"{path}.{k}: not allowed")
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        for i, v in enumerate(value):
            errs += check_args(schema["items"], v, f"{path}[{i}]")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if isinstance(value, float) and not math.isfinite(value):
            errs.append(f"{path}: not a finite number")
        else:
            if "minimum" in schema and value < schema["minimum"]:
                errs.append(f"{path}: below minimum {schema['minimum']}")
            if "maximum" in schema and value > schema["maximum"]:
                errs.append(f"{path}: above maximum {schema['maximum']}")
    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            errs.append(f"{path}: shorter than {schema['minLength']}")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errs.append(f"{path}: longer than {schema['maxLength']}")
    return errs


def parse_reply(text):
    """Return the JSON-RPC messages in a plain JSON or server-sent-events body.
    Raises ValueError on a body that is not JSON."""
    t = text.replace("\r\n", "\n").replace("\r", "\n")
    if any(t.startswith(k) or ("\n" + k) in t for k in ("event:", "data:", "id:", "retry:")):
        parts = ["\n".join(l[6:] if l[5:6] == " " else l[5:] for l in ev.split("\n") if l.startswith("data:"))
                 for ev in t.split("\n\n")]
    else:
        parts = [t]
    out = []
    for p in filter(None, (x.strip() for x in parts)):
        m = json.loads(p)
        out += m if isinstance(m, list) else [m]
    return out


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None  # never follow a redirect, so the key is sent to one origin only


class Client:
    def __init__(self, key, url=URL):
        u = urllib.parse.urlparse(url)
        if u.scheme != "https" and u.hostname not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError("PAUHU_MCP_URL must use https")
        self.key, self.url, self.sid, self.n, self.ready = key, url, None, 0, False
        self.open = urllib.request.build_opener(_NoRedirect).open
        self.h = {"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                  "Accept": "application/json, text/event-stream"}

    def _clean(self, s):
        return s.replace(self.key, "[key]") if self.key else s

    def _exchange(self, body):
        h = dict(self.h)
        if self.sid:
            h["Mcp-Session-Id"] = self.sid
        if self.ready:
            h["MCP-Protocol-Version"] = PROTOCOL
        try:
            r = self.open(urllib.request.Request(self.url, json.dumps(body, allow_nan=False).encode(), h), timeout=60)
        except http.client.HTTPException as e:
            raise RuntimeError(f"the server connection broke off ({type(e).__name__})")
        except urllib.error.HTTPError as e:
            raise RuntimeError(self._clean(f"HTTP {e.code}: {self._read(e, 4096)[:4096].decode(errors='replace')}")[:300])
        self.sid = r.headers.get("Mcp-Session-Id") or self.sid
        if "id" not in body:
            return None
        try:
            msgs = parse_reply(self._read(r).decode(errors="replace"))
        except ValueError:
            raise RuntimeError("the server sent a reply that is not JSON")
        for m in msgs:
            rid = m.get("id") if isinstance(m, dict) else None
            if type(rid) is int and rid == body["id"]:
                if m.get("error"):
                    raise RuntimeError(self._clean(json.dumps(m["error"]))[:300])
                if isinstance(m.get("result"), dict):
                    return m["result"]
        raise RuntimeError("the server sent no result for this request")

    def _read(self, r, cap=MAX_REPLY):
        buf = b""
        try:
            while len(buf) <= cap:
                chunk = r.read(min(65536, cap + 1 - len(buf)))
                if not chunk:
                    break
                buf += chunk
        except (OSError, http.client.HTTPException) as e:
            raise RuntimeError(f"the server reply broke off ({type(e).__name__})")
        if len(buf) > cap and cap == MAX_REPLY:
            raise RuntimeError("the server reply is too large")
        if (getattr(r, "length", None) or 0) > 0 and len(buf) <= cap:
            raise RuntimeError("the server reply broke off (incomplete)")
        return buf[:cap]

    def _post(self, body):
        # One absolute deadline over the whole exchange: connect, headers, body.
        box = {}
        def work():
            try:
                box["ok"] = self._exchange(body)
            except BaseException as e:
                box["err"] = e
        t = threading.Thread(target=work, daemon=True)
        t.start(); t.join(DEADLINE)
        if t.is_alive():
            raise RuntimeError("the server reply took too long")
        if "err" in box:
            raise box["err"]
        return box["ok"]

    def rpc(self, method, params=None):
        self.n += 1
        return self._post({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}})

    def start(self):
        res = self.rpc("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                      "clientInfo": {"name": "pauhu-tools", "version": "0.1.0"}})
        if res.get("protocolVersion") != PROTOCOL:
            raise RuntimeError("the server uses a protocol version this client does not support")
        self.ready = True
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return self

    def tools(self):
        out, cursor = [], None
        for _ in range(50):
            res = self.rpc("tools/list", {"cursor": cursor} if cursor else {})
            out += [t for t in res.get("tools", []) if isinstance(t, dict)]
            cursor = res.get("nextCursor")
            if not cursor:
                return out
        raise RuntimeError("the tool list did not end after 50 pages")

    def call(self, name, args):
        tool = next((t for t in self.tools() if t.get("name") == name), None)
        if tool is None:
            raise LookupError(f"no tool named {name}")
        errs = check_args(tool.get("inputSchema") or {}, args)
        if errs:
            raise ValueError("; ".join(errs))
        return self.rpc("tools/call", {"name": name, "arguments": args})


def _no_nonfinite(c):
    raise ValueError(f"{c} is not allowed")


def _finite(x):
    v = float(x)
    if not math.isfinite(v):
        raise ValueError(f"{x} is out of range")
    return v


def _say(c, text, err=False):
    print(c._clean(text) if c else text, file=sys.stderr if err else sys.stdout)


def main(argv):
    usage = (not argv or argv[0] not in ("list", "schema", "call")
             or (argv[0] == "list" and len(argv) != 1)
             or (argv[0] == "schema" and len(argv) != 2)
             or (argv[0] == "call" and len(argv) != 3))
    if usage:
        print(__doc__.strip()); return 2
    args = None
    if argv[0] == "call":
        try:
            args = json.loads(argv[2], parse_constant=_no_nonfinite, parse_float=_finite)
        except ValueError as e:
            print(f"arguments are not JSON: {e}", file=sys.stderr); return 2
    key = os.environ.get("PAUHU_DEV_KEY")
    if not key:
        print("Set PAUHU_DEV_KEY first. Get a free key by signing in with GitHub at https://api.pauhu.ai/v1/dev/github/start", file=sys.stderr)
        return 2
    c = None
    try:
        c = Client(key)
        c.start()
        if argv[0] == "list":
            for t in c.tools():
                d = c._clean(str(t.get("description") or "")).strip()
                _say(c, f"{t.get('name')}\t{d.splitlines()[0][:100] if d else ''}")
            return 0
        if argv[0] == "schema":
            t = next((t for t in c.tools() if t.get("name") == argv[1]), None)
            if t is None:
                _say(c, f"no tool named {argv[1]}", True); return 1
            _say(c, json.dumps(t.get("inputSchema", {}), indent=2)); return 0
        try:
            res = c.call(argv[1], args)
        except ValueError as e:
            _say(c, f"arguments do not match the schema (nothing was sent): {e}", True); return 3
        _say(c, json.dumps(res, indent=2, ensure_ascii=False))
        return 1 if res.get("isError") else 0
    except ValueError as e:
        _say(c, str(e), True); return 2
    except (RuntimeError, LookupError, OSError) as e:
        _say(c, str(e), True); return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
