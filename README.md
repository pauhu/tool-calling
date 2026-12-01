# Pauhu Tool Calling

Tool calling for AI models: your model calls tools that run on your device, following tool plans from the Pauhu demo backend. Signing and limits on each plan are proposed and described in AGENTS.md as they are built.

**Reading this repository is free. Using the Pauhu demo backend needs a free Pauhu developer key.** Get a free Pauhu developer key by signing in with GitHub at https://api.pauhu.ai/v1/dev/github/start (terms: https://pauhu.dev/developer-terms/) (valid 90 days, 50 requests a day reset 00:00 UTC, at most 5 a minute). Requests go to the Pauhu demo backend; without a key it returns no result.

- AI assistants: read [AGENTS.md](AGENTS.md).
- MCP clients: [server.json](server.json) (remote, header `Authorization: Bearer <key>`).

Status: v0.1.0. Licence: Apache-2.0.

Copyright © 2026 Pauhu Ltd. Written and maintained by Pauhu Ltd.


## Client

`pauhu_tools.py` (Python 3.9+, standard library only) lists the tools, shows a tool's input schema, and checks your arguments against that schema before it sends anything.

```sh
export PAUHU_DEV_KEY=...            # free developer key
python3 pauhu_tools.py list
python3 pauhu_tools.py schema ask
python3 pauhu_tools.py call ask '{"question":"What is the EU AI Act?"}'
python3 tests/test_check_args.py    # offline tests, no key needed
```

Exit codes: 0 ok, 1 server or call error, 2 usage or missing key, 3 arguments do not match the schema (nothing was sent).

## Quickstart

1. Get a free Pauhu developer key by signing in with GitHub at https://api.pauhu.ai/v1/dev/github/start (terms: https://pauhu.dev/developer-terms/)
2. Set it in your own shell: `export PAUHU_DEV_KEY=...` (never commit it).
3. Run one of `bash examples/quickstart.sh`, `node examples/quickstart.mjs` or `python3 examples/quickstart.py`. Each lists the tools the backend offers you.
4. Connect your AI coding tool with [examples/mcp-config.json](examples/mcp-config.json) or [server.json](server.json).

Without a key the examples stop with a message and the backend returns no answers.

## What It Does

For developers connecting local language models to external tools. It provides examples of calling Pauhu tools through MCP. Developers can inspect available tools and submit requests. Automatic tool selection and local execution are proposed.

## Backend Tools It Uses

- `ask`: General question and answer calls.
- `pauhu_search`: Knowledge search calls.
- `fetch`: Source retrieval calls.

## Example

What information must a model supply when calling a translation tool?

```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "method": "tools/call",
  "params": {
    "name": "ask",
    "arguments": {
      "question": "What information must a model supply when calling a translation tool?"
    }
  }
}
```

Arguments are illustrative; run quickstart to see each tool's schema.

## Limits

- Free developer key: 50 requests a day.
- Available tools are defined by the backend.
- Does not run a language model locally.
- Does not execute arbitrary local functions.
- Automatic tool selection and local execution are proposed.

## The Pauhu Menu

This repository is one item on [the Pauhu Menu](https://github.com/pauhu), which lists every Pauhu repository and the developer key terms in one place.

## Build Your Own Expansion Pack

Fork this base pack and add your own tools; see [EXTENDING.md](EXTENDING.md). Keep the LICENSE and NOTICE files.
