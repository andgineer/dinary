"""Stands in for the `codex` and `claude` programs: started as a real process, it follows
the scenario in FAKE_CLI and calls the chat's tools over HTTP as they do."""

import json
import os
import pathlib
import subprocess
import sys
import time
import urllib.error
import urllib.request

SCENARIO = json.loads(os.environ.get("FAKE_CLI", "{}"))
ARGS = sys.argv[1:]
IS_CODEX = "exec" in ARGS or "login" in ARGS


def _tool_server() -> tuple[str, str]:
    token = os.environ["DINARY_CHAT_TOOLS_TOKEN"]
    if IS_CODEX:
        prefix = "mcp_servers.dinary.url="
        return next(arg for arg in ARGS if arg.startswith(prefix)).removeprefix(prefix), token
    path = next(arg for arg in ARGS if arg.startswith("--mcp-config=")).split("=", 1)[1]
    return json.loads(pathlib.Path(path).read_text("utf-8"))["mcpServers"]["dinary"]["url"], token


def call_tool(url: str, token: str, name: str, arguments: dict) -> str:
    request = urllib.request.Request(
        url,
        data=json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            },
        ).encode(),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        },
    )
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request) as answer:
        lines = answer.read().decode().splitlines()
    data = next(line for line in lines if line.startswith("data: {"))
    return json.loads(data.removeprefix("data: "))["result"]["content"][0]["text"]


def _record(**facts: object) -> None:
    if path := SCENARIO.get("record"):
        with open(path, "a", encoding="utf-8") as file:
            file.write(json.dumps(facts) + "\n")


def _log_in() -> None:
    signed_in = SCENARIO.get("signed_in", True)
    if IS_CODEX:
        print("Logged in using ChatGPT" if signed_in else "Not logged in", file=sys.stderr)
        return
    status = {"loggedIn": signed_in, "authMethod": "claude.ai", "subscriptionType": "pro"}
    print(json.dumps(status))


def _finish(prompt: str, answer: str, error: str) -> None:
    if IS_CODEX:
        # As the real one does, whatever the prompt's lines look like.
        sys.stderr.buffer.write(f"user\n{prompt}\n".encode())
        sys.stderr.flush()
        if error:
            print(f"ERROR: {error}", file=sys.stderr)
        else:
            path = ARGS[ARGS.index("--output-last-message") + 1]
            pathlib.Path(path).write_text(answer, "utf-8")
    else:
        envelope = {"subtype": "success", "is_error": bool(error), "result": error or answer}
        print(json.dumps(envelope))
    sys.exit(1 if error else 0)


def _answer() -> None:
    prompt = sys.stdin.buffer.read().decode("utf-8")
    _record(
        args=ARGS,
        env=dict(os.environ),
        folder=os.getcwd(),
        files=os.listdir(),
        stdin=prompt,
        pid=os.getpid(),
    )
    print("x" * SCENARIO.get("noise", 0), file=sys.stderr, flush=True)
    url, token = _tool_server()
    results = [call_tool(url, token, *call) for call in SCENARIO.get("calls", [])]
    if SCENARIO.get("hang"):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        _record(child=child.pid)
        time.sleep(60)
    answer = " ".join([SCENARIO.get("answer", "the answer"), *results])
    _finish(prompt, answer, SCENARIO.get("error", ""))


if __name__ == "__main__":
    if "login" in ARGS or "auth" in ARGS:
        _log_in()
    else:
        _answer()
