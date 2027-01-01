#!/usr/bin/env python3
"""Thin MCP (stdio) wrapper over the Agent typesetting CLI.

Every MCP tool maps 1:1 to ``tools/agent_typeset.py`` subcommands; the server
only handles JSON-RPC framing, argument validation and launching the CLI with
the repository's QML runtime.  There are no per-host skill/doc generators:
Clients should call ``typeset_guide`` first.

Transport: newline-delimited JSON-RPC 2.0 (also accepts LSP-style
Content-Length framing).  Stdout carries protocol messages only; diagnostics
go to stderr.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
_TOOLS_DIR = Path(__file__).resolve().parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

try:
    from . import agent_runtime
except ImportError:  # pragma: no cover - direct script execution
    import agent_runtime  # type: ignore[no-redef]

try:
    from . import agent_typeset as cli
except ImportError:  # pragma: no cover
    import agent_typeset as cli  # type: ignore[no-redef]

SERVER_NAME = "ballon-agent-typeset"
SERVER_VERSION = "1.0.0"
SUPPORTED_PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL = "2024-11-05"
CLI_TIMEOUT_SECONDS = 600
_COMMAND_TIMEOUTS = {"preprocess": 3600}
_TOOL_PREFIX = "typeset_"

_SERVER_INSTRUCTIONS = (
    "Ballon agent typesetting server (thin wrapper over the same CLI contract). "
    "Call typeset_guide first for the complete protocol, directory layout and "
    "quality gates. Source projects are read-only: work in a private work "
    "directory and apply only to a new review copy. Typical loop: prepare -> "
    "preprocess (images-only skeleton) -> package -> visual review -> "
    "edit/fit -> qa -> inspect -> crop -> review -> propose -> apply. "
    "Tool stdout is compact JSON; large list results are capped by default "
    "(pass --full or read qa.json/inspect/manifest.json/package.json for all). "
    "Temporary monitoring: each work-directory tool call updates "
    "work_dir/run_quality.json and run_quality.md; call typeset_monitor with "
    "summary/rating at handoff to record the runtime agent's assessment. "
    "For large jobs (pages >= 4 or total blocks >= 20), write brief.md, "
    "synopsis.md, glossary.md and questions.md in the work directory, ask the "
    "user about uncertain points, record replies in decisions.md, and wait for "
    "explicit confirmation before formal translation/typesetting/apply. "
    "Environment: the launcher checks the repository-root "
    "ballontrans_pylibs_win/python.exe; if it is missing the tool returns an "
    "actionable prompt to download/extract the matching complete environment."
)


def _schema_type(action: argparse.Action) -> dict[str, Any]:
    if isinstance(action, argparse._StoreTrueAction):
        return {"type": "boolean"}
    if isinstance(action, argparse._StoreFalseAction):
        return {"type": "boolean"}
    if action.choices is not None:
        return {"type": "string", "enum": list(action.choices)}
    if action.type is int:
        return {"type": "integer"}
    if action.type is float:
        return {"type": "number"}
    if isinstance(action, argparse._StoreAction) and action.nargs in ("*", "+"):
        return {"type": "array", "items": {"type": "string"}}
    return {"type": "string"}


def _is_positional(action: argparse.Action) -> bool:
    return not action.option_strings


def _is_required(action: argparse.Action) -> bool:
    if _is_positional(action):
        return action.nargs in (None, "+") or isinstance(action.nargs, int)
    return bool(action.required)


def _build_tool_specs() -> dict[str, dict[str, Any]]:
    parser = cli._build_parser()
    sub_action = next(
        action
        for action in parser._actions
        if isinstance(action, argparse._SubParsersAction)
    )
    specs: dict[str, dict[str, Any]] = {}
    choice_help = {
        getattr(action, "dest", ""): str(getattr(action, "help", "") or "")
        for action in getattr(sub_action, "_choices_actions", [])
    }
    for command, subparser in sub_action.choices.items():
        properties: dict[str, Any] = {}
        required: list[str] = []
        for action in subparser._actions:
            if isinstance(action, argparse._HelpAction) or action.dest in ("help", "==SUPPRESS=="):
                continue
            prop = _schema_type(action)
            help_text = action.help or ""
            if action.option_strings:
                flags = ", ".join(action.option_strings)
                help_text = f"{help_text} (CLI: {flags})".strip()
            if help_text:
                prop["description"] = help_text
            if action.default not in (None, False, argparse.SUPPRESS):
                prop["default"] = action.default
            properties[action.dest] = prop
            if _is_required(action):
                required.append(action.dest)
        if command == "edit":
            properties["patch"] = {
                "description": (
                    "JSON patch object {pages: {page: [{id, field: value}]}} or a "
                    "path to a patch JSON file (CLI positional: patch)."
                ),
                "oneOf": [
                    {"type": "string"},
                    {"type": "object"},
                ],
            }
            if "patch" not in required:
                required.append("patch")
        description = choice_help.get(command, "").strip()
        if not description:
            description = " ".join(
                part
                for part in (subparser.description, subparser.epilog)
                if isinstance(part, str) and part.strip()
            ).strip()
        if not description:
            description = f"Run agent_typeset {command}."
        description = description.splitlines()[0]
        if command == "guide":
            description = (
                "Return the full operating protocol, directory layout, workflow, "
                "review contract and typesetting norms as JSON. Call this first."
            )
        else:
            description = f"{description} Returns one JSON object; see typeset_guide."
        schema: dict[str, Any] = {
            "type": "object",
            "properties": properties,
            "required": required,
            "additionalProperties": False,
        }
        if command == "crop":
            schema["anyOf"] = [{"required": ["items"]}, {"required": ["regions"]}]
        specs[_TOOL_PREFIX + command] = {
            "command": command,
            "description": description,
            "inputSchema": schema,
            "_parser": subparser,
        }
    # Stable, guide-first listing order
    ordered: dict[str, dict[str, Any]] = {}
    guide_key = _TOOL_PREFIX + "guide"
    if guide_key in specs:
        ordered[guide_key] = specs[guide_key]
    for key in sorted(specs):
        if key != guide_key:
            ordered[key] = specs[key]
    return ordered


_TOOL_SPECS = _build_tool_specs()


def list_tools() -> list[dict[str, Any]]:
    return [
        {
            "name": name,
            "description": spec["description"],
            "inputSchema": spec["inputSchema"],
        }
        for name, spec in _TOOL_SPECS.items()
    ]


def _arguments_to_argv(command: str, arguments: dict[str, Any]) -> list[str]:
    subparser = _TOOL_SPECS[_TOOL_PREFIX + command]["_parser"]
    argv: list[str] = [command]
    for action in subparser._actions:
        if isinstance(action, argparse._HelpAction) or action.dest in ("help", "==SUPPRESS=="):
            continue
        dest = action.dest
        if dest not in arguments:
            continue
        value = arguments[dest]
        if action.option_strings:
            flag = next(
                (opt for opt in action.option_strings if opt.startswith("--")),
                action.option_strings[0],
            )
            if isinstance(action, (argparse._StoreTrueAction, argparse._StoreFalseAction)):
                if bool(value) != isinstance(action, argparse._StoreFalseAction):
                    argv.append(flag)
                continue
            if value is None:
                continue
            argv.extend([flag, str(value)])
        else:
            if value is None:
                continue
            if isinstance(value, (list, tuple)):
                argv.extend(str(item) for item in value)
            else:
                argv.append(str(value))
    return argv


def _validate_arguments(spec: dict[str, Any], arguments: dict[str, Any]) -> str | None:
    if not isinstance(arguments, dict):
        return "arguments must be an object"
    properties = spec["inputSchema"]["properties"]
    unknown = sorted(set(arguments) - set(properties))
    if unknown:
        return "unknown argument(s): " + ", ".join(unknown)
    missing = [
        name
        for name in spec["inputSchema"].get("required", [])
        if name not in arguments or arguments[name] is None
    ]
    if missing:
        return "missing required argument(s): " + ", ".join(missing)
    return None


class AgentMcpServer:
    """Protocol handler with injectable repository root (for tests)."""

    def __init__(self, repo_root: str | Path | None = None) -> None:
        self.repo_root = Path(repo_root or ROOT).expanduser().resolve()
        self.cwd = Path.cwd()
        self._runtime: Path | None = None

    def validate_environment(self) -> Path:
        root_python = agent_runtime.root_environment_python(self.repo_root)
        if not root_python.is_file():
            raise agent_runtime.AgentRuntimeError(
                agent_runtime.missing_environment_message(root_python)
            )
        self._runtime = agent_runtime.resolve_runtime_python(self.repo_root)
        return self._runtime

    def _runtime_python(self) -> Path:
        if self._runtime is None:
            self._runtime = agent_runtime.resolve_runtime_python(self.repo_root)
        return self._runtime

    def call_tool(self, name: str, arguments: dict[str, Any] | None) -> dict[str, Any]:
        spec = _TOOL_SPECS.get(name)
        if spec is None:
            return self._error_result(
                "unknown tool: "
                + str(name)
                + " (available: "
                + ", ".join(_TOOL_SPECS)
                + ")"
            )
        args = {} if arguments is None else arguments
        error = _validate_arguments(spec, args)
        if error:
            return self._error_result(error)
        command = spec["command"]
        temp_path: Path | None = None
        try:
            runtime = self._runtime_python()
        except agent_runtime.AgentRuntimeError as exc:
            return self._error_result(str(exc))
        try:
            run_args = dict(args)
            if command == "edit" and isinstance(run_args.get("patch"), (dict, list)):
                handle = tempfile.NamedTemporaryFile(
                    mode="w",
                    suffix=".json",
                    prefix="ballon_patch_",
                    delete=False,
                    encoding="utf-8",
                )
                try:
                    json.dump(run_args["patch"], handle, ensure_ascii=False)
                finally:
                    handle.close()
                temp_path = Path(handle.name)
                run_args["patch"] = str(temp_path)
            argv = _arguments_to_argv(command, run_args)
            cli_path = ROOT / "tools" / "agent_typeset.py"
            timeout = _COMMAND_TIMEOUTS.get(command, CLI_TIMEOUT_SECONDS)
            env = agent_runtime.clean_env()
            env["BT_AGENT_TRANSPORT"] = "mcp"
            proc = subprocess.run(
                [str(runtime), str(cli_path), *argv],
                cwd=str(self.cwd),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return self._error_result(
                f"command timed out after {timeout}s: {command}"
            )
        except OSError as exc:
            return self._error_result(f"failed to start CLI: {exc}")
        finally:
            if temp_path is not None:
                try:
                    temp_path.unlink()
                except OSError:
                    pass
        if proc.returncode == 0:
            text = (proc.stdout or "").strip()
            return {
                "content": [{"type": "text", "text": text or "{}"}],
                "isError": False,
            }
        text = (proc.stderr or "").strip() or (proc.stdout or "").strip()
        if not text:
            text = f"CLI exited with code {proc.returncode}"
        return self._error_result(text)

    @staticmethod
    def _error_result(message: str) -> dict[str, Any]:
        # Keep the CLI's own {"ok": false, "error": "..."} object intact
        # instead of double-encoding it as an escaped string.
        payload: dict[str, Any] = {"ok": False, "error": str(message)}
        if isinstance(message, str):
            try:
                parsed = json.loads(message.strip())
            except Exception:
                parsed = None
            if isinstance(parsed, dict) and parsed.get("ok") is False:
                payload = parsed
        text = json.dumps(payload, ensure_ascii=False)
        return {
            "content": [{"type": "text", "text": text}],
            "isError": True,
        }

    def handle_message(self, message: Any) -> dict[str, Any] | None:
        if not isinstance(message, dict):
            return _jsonrpc_error(None, -32600, "Invalid Request")
        has_id = "id" in message
        request_id = message.get("id")
        if message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
            return _jsonrpc_error(
                request_id if has_id else None, -32600, "Invalid Request"
            )
        method = message["method"]
        params = message.get("params") or {}
        if not isinstance(params, dict):
            params = {}
        if not has_id:
            # Notifications (notifications/initialized, cancelled, ...) need no reply.
            return None
        try:
            if method == "initialize":
                requested = str(params.get("protocolVersion") or "")
                protocol = (
                    requested if requested in SUPPORTED_PROTOCOLS else DEFAULT_PROTOCOL
                )
                result: Any = {
                    "protocolVersion": protocol,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                    "instructions": _SERVER_INSTRUCTIONS,
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": list_tools()}
            elif method == "tools/call":
                tool_name = params.get("name")
                arguments = params.get("arguments") or {}
                result = self.call_tool(str(tool_name or ""), arguments)
            elif method == "logging/setLevel":
                result = {}
            elif method == "resources/list":
                result = {"resources": []}
            elif method == "prompts/list":
                result = {"prompts": []}
            else:
                return _jsonrpc_error(request_id, -32601, f"Method not found: {method}")
        except Exception as exc:  # pragma: no cover - defensive
            return _jsonrpc_error(request_id, -32603, f"Internal error: {exc}")
        return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _jsonrpc_error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {"code": code, "message": message},
    }


class _MessageReader:
    """Incremental JSON-RPC reader supporting line and Content-Length framing.

    When a malformed Content-Length header is encountered, the remaining
    headers/body of that frame are consumed and the next Content-Length line
    is pushed back for the next read.  This prevents residual frame bytes from
    being interpreted as line-delimited requests (which would also change the
    response framing mid-session).
    """

    def __init__(self, stream) -> None:
        self.stream = stream
        self._pending: bytes | None = None

    def _readline(self) -> bytes:
        if self._pending is not None:
            line = self._pending
            self._pending = None
            return line
        return self.stream.readline()

    def read(self) -> tuple[Any, bool, str | None]:
        while True:
            line = self._readline()
            if not line:
                return None, False, None
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.lower().startswith(b"content-length:"):
                try:
                    length = int(stripped.split(b":", 1)[1].strip())
                except ValueError:
                    return self._recover_malformed_header()
                if length < 0:
                    return self._recover_malformed_header()
                while True:
                    header = self._readline()
                    if not header or header in (b"\r\n", b"\n"):
                        break
                body = self.stream.read(length)
                try:
                    return json.loads(body.decode("utf-8")), True, None
                except Exception as exc:
                    return None, True, f"invalid JSON body: {exc}"
            try:
                return json.loads(stripped.decode("utf-8")), False, None
            except Exception as exc:
                return None, False, f"invalid JSON: {exc}"

    def _recover_malformed_header(self) -> tuple[Any, bool, str | None]:
        # Consume the rest of the malformed frame's headers, then scan forward
        # byte-wise for the next Content-Length header (or EOF).  This handles
        # bodies with unknown length and avoids ever treating residual body
        # bytes as a line-delimited request.
        while True:
            header = self._readline()
            if not header or header in (b"\r\n", b"\n"):
                break
        marker = b"content-length:"
        tail = b""
        while True:
            chunk = self.stream.read(1)
            if not chunk:
                return None, True, "invalid Content-Length header"
            tail = (tail + chunk)[-len(marker):]
            if tail.lower() == marker:
                rest = self.stream.readline()
                self._pending = b"Content-Length:" + rest
                return None, True, "invalid Content-Length header"


def _read_message(stream) -> tuple[Any, bool, str | None]:
    """Read one JSON-RPC message; returns (payload, framed, parse_error)."""
    return _MessageReader(stream).read()


def _write_message(stream, payload: dict[str, Any], framed: bool = False) -> None:
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if framed:
        stream.write(f"Content-Length: {len(data)}\r\n\r\n".encode("ascii") + data)
    else:
        stream.write(data + b"\n")
    stream.flush()


def serve(server: AgentMcpServer, stdin=None, stdout=None) -> int:
    in_stream = stdin or sys.stdin.buffer
    out_stream = stdout or sys.stdout.buffer
    reader = _MessageReader(in_stream)
    while True:
        message, framed, parse_error = reader.read()
        if message is None and parse_error is None:
            return 0
        if parse_error is not None:
            _write_message(
                out_stream,
                _jsonrpc_error(None, -32700, f"Parse error: {parse_error}"),
                framed=framed,
            )
            continue
        response = server.handle_message(message)
        if response is not None:
            _write_message(out_stream, response, framed=framed)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MCP stdio server for agent typeset CLI")
    parser.add_argument("--repo-root", default=None, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    server = AgentMcpServer(args.repo_root)
    try:
        server.validate_environment()
    except agent_runtime.AgentRuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    try:
        return serve(server)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
