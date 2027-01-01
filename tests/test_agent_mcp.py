"""MCP thin wrapper and runtime-environment launcher contract."""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP_ROOT))
os.chdir(APP_ROOT)

sys.path.insert(0, str(APP_ROOT / "tools"))
import agent_mcp  # noqa: E402
import agent_runtime  # noqa: E402


class RuntimeEnvironmentPromptTest(unittest.TestCase):
    def test_missing_root_environment_prompts_download(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            with self.assertRaises(agent_runtime.AgentRuntimeError) as ctx:
                agent_runtime.resolve_runtime_python(repo, env={})
            message = str(ctx.exception)
            self.assertIn("ballontrans_pylibs_win", message)
            self.assertIn("下载", message)
            self.assertIn("Download", message)

    def test_incomplete_root_environment_prompts_download(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            env_dir = repo / "ballontrans_pylibs_win"
            env_dir.mkdir()
            fake_python = env_dir / ("python.exe" if os.name == "nt" else "bin/python")
            if os.name != "nt":
                fake_python.parent.mkdir(parents=True)
            fake_python.write_text("not an interpreter", encoding="utf-8")
            with self.assertRaises(agent_runtime.AgentRuntimeError) as ctx:
                agent_runtime.resolve_runtime_python(repo, env={})
            message = str(ctx.exception)
            self.assertIn("PySide6", message)
            self.assertIn("下载", message)

    def test_explicit_override_must_exist(self) -> None:
        with self.assertRaises(agent_runtime.AgentRuntimeError):
            agent_runtime.resolve_runtime_python(
                APP_ROOT, env={"BALLONTRANS_AGENT_PYTHON": "Z:/definitely/missing/python.exe"}
            )

    def test_cli_runtime_requires_root_environment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(agent_runtime.AgentRuntimeError):
                agent_runtime.ensure_cli_runtime(
                    APP_ROOT / "tools" / "agent_typeset.py", [], repo_root=tmp
                )


class McpProtocolTest(unittest.TestCase):
    def test_tools_cover_cli_and_edit_accepts_object(self) -> None:
        names = set(agent_mcp._TOOL_SPECS)
        for command in (
            "guide", "prepare", "preprocess", "package", "show", "edit", "fit",
            "render", "crop", "qa", "inspect", "review", "propose", "apply",
            "fields", "monitor",
        ):
            self.assertIn(f"typeset_{command}", names)
        edit_schema = agent_mcp._TOOL_SPECS["typeset_edit"]["inputSchema"]
        self.assertIn("patch", edit_schema["properties"])
        self.assertIn("object", str(edit_schema["properties"]["patch"]))
        crop_schema = agent_mcp._TOOL_SPECS["typeset_crop"]["inputSchema"]
        self.assertEqual(len(crop_schema["anyOf"]), 2)

    def test_argv_mapping_preserves_cli_contract(self) -> None:
        self.assertEqual(
            agent_mcp._arguments_to_argv(
                "prepare",
                {
                    "source_dir": "D:/src",
                    "workspace": "D:/ws",
                    "name": "book",
                    "copy_originals": True,
                },
            ),
            [
                "prepare", "D:/src", "--workspace", "D:/ws",
                "--name", "book", "--copy-originals",
            ],
        )
        self.assertEqual(
            agent_mcp._arguments_to_argv(
                "crop", {"work": "D:/w", "items": "0:0", "source_sheet": True}
            ),
            ["crop", "--work", "D:/w", "--items", "0:0", "--source-sheet"],
        )
        self.assertEqual(
            agent_mcp._arguments_to_argv(
                "fields", {"names": ["font_size", "translation"]}
            ),
            ["fields", "font_size", "translation"],
        )

    def test_unknown_tool_and_argument_return_error_result(self) -> None:
        server = agent_mcp.AgentMcpServer()
        missing = server.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "typeset_nope", "arguments": {}},
            }
        )
        self.assertTrue(missing["result"]["isError"])
        missing_payload = json.loads(missing["result"]["content"][0]["text"])
        self.assertIsInstance(missing_payload["error"], str)
        bad_arg = server.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "typeset_guide",
                    "arguments": {"unexpected": True},
                },
            }
        )
        self.assertTrue(bad_arg["result"]["isError"])
        payload = json.loads(bad_arg["result"]["content"][0]["text"])
        self.assertIsInstance(payload["error"], str)
        self.assertNotIn('"ok": false', payload["error"])

    def test_error_result_preserves_cli_json_without_double_encoding(self) -> None:
        cli_error = json.dumps({"ok": False, "error": "Target already exists"}, ensure_ascii=False)
        result = agent_mcp.AgentMcpServer._error_result(cli_error)
        self.assertTrue(result["isError"])
        payload = json.loads(result["content"][0]["text"])
        self.assertEqual(payload["error"], "Target already exists")
        self.assertIsInstance(payload["error"], str)

    def test_cli_argument_error_keeps_json_contract(self) -> None:
        import contextlib
        import io

        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            code = agent_mcp.cli.main(["package"])
        self.assertEqual(code, 1)
        payload = json.loads(stderr.getvalue())
        self.assertFalse(payload["ok"])
        self.assertIn("package", payload["error"])

    def test_malformed_content_length_recovers_with_framed_response(self) -> None:
        server = agent_mcp.AgentMcpServer()
        crlf = bytes([13, 10])

        def frame(payload: dict) -> bytes:
            data = json.dumps(payload).encode("utf-8")
            return (
                ("Content-Length: " + str(len(data))).encode("ascii")
                + crlf + crlf + data
            )

        init = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
        ping = {"jsonrpc": "2.0", "id": 3, "method": "ping"}
        raw = (
            frame(init)
            + b"Content-Length: abc" + crlf + crlf + b"{}"
            + frame(ping)
        )
        stdout = io.BytesIO()
        self.assertEqual(agent_mcp.serve(server, stdin=io.BytesIO(raw), stdout=stdout), 0)
        output = stdout.getvalue()
        messages = []
        offset = 0
        while offset < len(output):
            header_end = output.index(crlf + crlf, offset)
            header = output[offset:header_end]
            self.assertTrue(header.startswith(b"Content-Length:"))
            length = int(header.split(b":", 1)[1])
            body = output[header_end + 4:header_end + 4 + length]
            self.assertEqual(len(body), length)
            messages.append(json.loads(body.decode("utf-8")))
            offset = header_end + 4 + length
        self.assertEqual([m.get("id") for m in messages], [1, None, 3])
        self.assertEqual(messages[1]["error"]["code"], -32700)
        self.assertEqual(messages[2]["result"], {})


def _runtime_available() -> bool:
    try:
        agent_mcp.AgentMcpServer().validate_environment()
        return True
    except agent_runtime.AgentRuntimeError:
        return False


HAS_RUNTIME = _runtime_available()


@unittest.skipUnless(HAS_RUNTIME, "repository QML runtime environment required")
class McpToolCallTest(unittest.TestCase):
    def test_guide_tool_returns_contract(self) -> None:
        server = agent_mcp.AgentMcpServer()
        response = server.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 7,
                "method": "tools/call",
                "params": {"name": "typeset_guide", "arguments": {}},
            }
        )
        self.assertFalse(response["result"]["isError"])
        guide = json.loads(response["result"]["content"][0]["text"])
        self.assertTrue(guide["ok"])
        self.assertIn("mcp", guide["access"])
        self.assertIn("ballontrans_pylibs_win", guide["access"]["environment"])


if __name__ == "__main__":
    unittest.main()
