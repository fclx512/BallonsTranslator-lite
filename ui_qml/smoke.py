"""Smoke test for the QML settings window.

Renders the four built-in theme variants, checks the window background reacts
to the theme bridge, verifies controller -> pcfg wiring and representative
QML bindings for every settings page, and fails on any QML loading/binding
warning.

    .venv/Scripts/python.exe -m ui_qml.smoke --out-dir tmp/qml_spike
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import http.server
import io
import json
import os
import os.path as osp
import sys
import tempfile
import threading
import time
import types
import zipfile
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QEventLoop, QObject, QTimer


def _wait(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


@contextlib.contextmanager
def _local_http(routes: dict[str, bytes], *, bearer: str | None = None):
    """Tiny loopback HTTP fixture; never touches external networks."""
    seen: list[tuple[str, str]] = []

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            auth = self.headers.get("Authorization", "")
            seen.append((self.path, auth))
            if bearer is not None and auth != f"Bearer {bearer}":
                data = b"unauthorized"
                self.send_response(401)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            data = routes.get(self.path)
            if data is None:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_args):
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        yield base, seen
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2.0)


PAGES = (
    ("interface", "interfacePage"),
    ("project", "projectPage"),
    ("typesetting", "typesettingPage"),
    ("config_mgmt", "appPage"),
    ("workbench_temp", "workbenchPage"),
    ("models", "modelsPage"),
    ("pipeline", "pipelinePage"),
    ("llm_profile", "llmProfilePage"),
    ("shortcuts", "shortcutsPage"),
    ("quick_menus", "quickMenusPage"),
)


def _require(condition: bool, message: str) -> bool:
    if not condition:
        print(message, file=sys.stderr)
        return False
    return True


def _pump_until(predicate, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if predicate():
            return True
        _wait(10)
    QCoreApplication.processEvents()
    return bool(predicate())


def _section_models(ctx) -> str:
    import os.path as osp

    from PySide6.QtGui import QDesktopServices

    from utils.config import pcfg
    import ui_qml.settings_models as sm

    models = ctx.models
    assert models is not None

    # Host boundary: unload request is emitted only when a host is connected.
    unload_calls = []

    def on_unload() -> None:
        unload_calls.append(True)

    models._set_status("")
    models.unloadAllModels()
    assert not unload_calls, "unload emitted without a receiver"
    assert models.operationStatus, "unload without host must report status"
    models.unloadModelsRequested.connect(on_unload)
    try:
        models.unloadAllModels()
        assert unload_calls == [True], "unload request not emitted"
        assert models.operationStatus
        models.reportUnloadResult(True, "host-unloaded-ok")
        assert models.operationStatus == "host-unloaded-ok"
    finally:
        models.unloadModelsRequested.disconnect(on_unload)

    # release memory goes through utils.memory_release.release_memory with the
    # optional synchronous host unload callback and reports all three outcomes.
    class _GoodReport:
        before_mb = 120.0
        after_mb = 30.0
        unloaded = True
        working_set_returned = True

    class _BadReport:
        before_mb = 50.0
        after_mb = 40.0
        unloaded = False
        working_set_returned = True

    seen = []
    callback = lambda: True  # noqa: E731
    models.setUnloadCallback(callback)
    models._release_fn = lambda unload: (seen.append(unload), _GoodReport())[1]
    try:
        models.releaseMemory()
        assert seen == [callback], "releaseMemory did not pass the unload callback"
        assert "120" in models.operationStatus and "30" in models.operationStatus
    finally:
        models._release_fn = None
        models.setUnloadCallback(None)
    models._release_fn = lambda unload: _BadReport()
    try:
        models.releaseMemory()
        assert "50" in models.operationStatus and "40" in models.operationStatus
    finally:
        models._release_fn = None

    tmpdir = tempfile.TemporaryDirectory(prefix="btl_qml_smoke_models_")
    orig_collect = sm._collect_packages
    orig_install = sm._install_package
    orig_download = sm._ModelDownloadWorker._download_one
    orig_trash = sm.model_files.trash_available
    orig_opener = models._url_opener
    tmp = tmpdir.name
    target = osp.join(tmp, "downloaded.bin")
    existing = osp.join(tmp, "existing.bin")
    Path(existing).write_bytes(b"x")
    state = {"installed": False}

    def fake_collect():
        missing = [] if osp.exists(target) else [target]
        missing_packages = [] if state["installed"] else ["fake-dependency>=1"]
        return [
            {
                "module_type": "ocr",
                "key": "smoke_model",
                "display_name": "Smoke Model",
                "package_dir": tmp,
                "size_hint": None,
                "size_bytes": 1,
                "missing": missing,
                "files": [target, existing],
                "missing_packages": missing_packages,
                "requires_gpu": False,
                "download_file_list": [
                    {
                        "url": "https://example.invalid/smoke/",
                        "files": [target],
                        "save_files": [target],
                    }
                ],
            }
        ]

    # Default _install_package path calls utils.package_installer.install with
    # --no-deps only for declared NO_DEPS_PACKAGES (no real pip/network).
    import utils.package_installer as pkg_installer

    orig_pkg_install = pkg_installer.install
    installer_calls = []

    def fake_pkg_install(**kwargs):
        installer_calls.append(kwargs)
        return types.SimpleNamespace(ok=True, error="")

    pkg_installer.install = fake_pkg_install
    try:
        sm._install_package("onnxocr>=1")
        sm._install_package("demo-package>=1")
        assert installer_calls[0]["requirements"] == ["onnxocr>=1"]
        assert installer_calls[0]["extra_args"] == "--no-deps"
        assert installer_calls[0]["verify_imports"] is True
        assert installer_calls[1]["requirements"] == ["demo-package>=1"]
        assert installer_calls[1]["extra_args"] == ""
    finally:
        pkg_installer.install = orig_pkg_install

    events = []
    dropped = []

    def fake_install(requirement):
        events.append(("install", requirement))
        state["installed"] = True
        return types.SimpleNamespace(ok=True, error="")

    def fake_download(self, url, save_path, sha):
        events.append(("download", url, save_path))
        full = sm._abs_path(save_path)
        os.makedirs(osp.dirname(full), exist_ok=True)
        Path(full).write_bytes(b"payload")
        return True

    stage_signals = []
    model_files_changed = []

    def on_stage(stage: str) -> None:
        stage_signals.append(stage)

    def on_files_changed() -> None:
        model_files_changed.append(True)

    models.unloadStageRequested.connect(on_stage)
    models.modelFilesChanged.connect(on_files_changed)
    try:
        sm._collect_packages = fake_collect
        models._checked.clear()
        models.refreshFiles()
        row = models.filesModel.row_values(0)
        assert row["key"] == "smoke_model" and row["tone"] == "warning"
        assert "fake-dependency>=1" in row["tooltip"]
        missing = sm._missing_packages(["definitely-not-installed-btl>=1"])
        assert "definitely-not-installed-btl>=1" in missing
        assert sm._missing_packages(
            ["definitely-not-installed-btl>=1; python_version < '3'"]
        ) == []

        models.setFileChecked("ocr", "smoke_model", True)
        assert models.canDownload and models.canDelete and models.canOpenFolder

        opened = []
        models._url_opener = lambda url: opened.append(url.toLocalFile())
        models.openSelectedFolder()
        assert opened and osp.normcase(opened[0]) == osp.normcase(tmp)

        def bad_open(url):
            raise OSError("open-boom")

        models._url_opener = bad_open
        models.openSelectedFolder()
        assert "open-boom" in models.operationStatus
        models._url_opener = lambda url: opened.append(url.toLocalFile())

        # Direct worker: dependency install -> download -> progress/done.
        sm._install_package = fake_install
        sm._ModelDownloadWorker._download_one = fake_download
        worker = sm._ModelDownloadWorker(fake_collect()[0], threading.Event())
        statuses = []
        progresses = []
        dones = []
        worker.status.connect(lambda stage, key, text: statuses.append(text))
        worker.progress.connect(
            lambda stage, key, done, total: progresses.append((done, total))
        )
        worker.done.connect(
            lambda stage, key, ok, cancelled: dones.append((ok, cancelled))
        )
        worker.run()
        assert events and events[0] == ("install", "fake-dependency>=1")
        assert events[1][0] == "download"
        assert progresses and progresses[0] == (0, 1) and progresses[-1] == (1, 1)
        assert dones == [(True, False)]
        assert len(statuses) >= 2
        assert osp.exists(target)

        # Worker cancel mid-download is reported as cancelled, not failure.
        cancel_event = threading.Event()

        def cancel_download(self, url, save_path, sha):
            cancel_event.set()
            return False

        sm._ModelDownloadWorker._download_one = cancel_download
        cancelled_worker = sm._ModelDownloadWorker(
            fake_collect()[0], cancel_event
        )
        cancelled_done = []
        cancelled_worker.done.connect(
            lambda stage, key, ok, cancelled: cancelled_done.append((ok, cancelled))
        )
        cancelled_worker.run()
        assert cancelled_done == [(False, True)]

        # Worker failure on package install never downloads files.
        state["installed"] = False
        if osp.exists(target):
            os.remove(target)
        before_downloads = sum(1 for e in events if e[0] == "download")

        def failing_install(requirement):
            events.append(("install-fail", requirement))
            return types.SimpleNamespace(ok=False, error="pip exploded")

        sm._install_package = failing_install
        failed_worker = sm._ModelDownloadWorker(
            fake_collect()[0], threading.Event()
        )
        failed_done = []
        failed_worker.done.connect(
            lambda stage, key, ok, cancelled: failed_done.append((ok, cancelled))
        )
        failed_worker.run()
        assert failed_done == [(False, False)]
        assert "pip exploded" in failed_worker.error
        assert sum(1 for e in events if e[0] == "download") == before_downloads

        # Controller thread: success state flow.
        state["installed"] = False
        if osp.exists(target):
            os.remove(target)
        sm._install_package = fake_install
        sm._ModelDownloadWorker._download_one = fake_download
        models.refreshFiles()
        models.setFileChecked("ocr", "smoke_model", True)
        assert models.canDownload
        models.downloadSelected()
        assert _pump_until(lambda: not models._tasks, 5.0), "download did not finish"
        _wait(50)
        assert osp.exists(target)
        row = models.filesModel.row_values(0)
        assert row["tone"] == "muted", row
        assert not models.canDownload

        # Dependency-only repair: only declared missing packages are installed,
        # no weight download runs, and the row badge/tooltip refresh to Ready.
        state["installed"] = False
        Path(target).write_bytes(b"already-present")
        dep_calls = []
        dep_downloads = []

        def dep_install(requirement):
            dep_calls.append(requirement)
            state["installed"] = True
            return types.SimpleNamespace(ok=True, error="")

        def dep_download(self, url, save_path, sha):
            dep_downloads.append(url)
            return False

        def dep_collect():
            return [
                {
                    "module_type": "ocr",
                    "key": "dep_model",
                    "display_name": "Dependency Model",
                    "package_dir": tmp,
                    "size_hint": None,
                    "size_bytes": 1,
                    "missing": [],
                    "files": [target],
                    "missing_packages": []
                    if state["installed"]
                    else ["dep-one>=1", "dep-two>=2"],
                    "requires_gpu": False,
                    "download_file_list": [],
                }
            ]

        sm._collect_packages = dep_collect
        sm._install_package = dep_install
        sm._ModelDownloadWorker._download_one = dep_download
        models._checked.clear()
        models.refreshFiles()
        models._set_status("")
        dep_row = models.filesModel.row_values(0)
        assert dep_row["tone"] == "warning", dep_row
        assert "dep-one>=1" in dep_row["tooltip"], dep_row
        models.setFileChecked("ocr", "dep_model", True)
        assert models.canDownload
        models.downloadSelected()
        assert _pump_until(
            lambda: not models._tasks, 5.0
        ), "dependency-only install did not finish"
        _wait(50)
        assert dep_calls == ["dep-one>=1", "dep-two>=2"], dep_calls
        assert dep_downloads == [], dep_downloads
        dep_row = models.filesModel.row_values(0)
        assert dep_row["tone"] == "muted", dep_row
        assert dep_row["badge"] == QCoreApplication.translate(
            "ModelFilesSection", "Ready"
        ), dep_row
        assert "dep-one>=1" not in dep_row["tooltip"], dep_row
        assert not models.canDownload
        assert Path(target).read_bytes() == b"already-present"

        # Controller dependency-install failure: readable status, row stays
        # missing-package, and no weight file download is attempted.
        state["installed"] = False
        if osp.exists(target):
            os.remove(target)
        ctrl_fail_calls = []
        ctrl_downloads = []

        def ctrl_fail_install(requirement):
            ctrl_fail_calls.append(requirement)
            return types.SimpleNamespace(ok=False, error="pip exploded detail")

        def ctrl_fail_download(self, url, save_path, sha):
            ctrl_downloads.append(url)
            return False

        sm._collect_packages = fake_collect
        sm._install_package = ctrl_fail_install
        sm._ModelDownloadWorker._download_one = ctrl_fail_download
        models._checked.clear()
        models.refreshFiles()
        models._set_status("")
        models.setFileChecked("ocr", "smoke_model", True)
        assert models.canDownload
        models.downloadSelected()
        assert _pump_until(
            lambda: not models._tasks, 5.0
        ), "dependency failure did not finish"
        _wait(50)
        assert ctrl_fail_calls == ["fake-dependency>=1"], ctrl_fail_calls
        assert ctrl_downloads == [], ctrl_downloads
        assert "smoke_model" in models.operationStatus
        assert "pip exploded detail" in models.operationStatus
        fail_row = models.filesModel.row_values(0)
        assert fail_row["tone"] == "warning", fail_row
        assert "fake-dependency>=1" in fail_row["tooltip"], fail_row
        assert models.canDownload

        # Controller thread: cancel state flow.
        state["installed"] = True
        sm._collect_packages = fake_collect
        sm._install_package = fake_install
        sm._ModelDownloadWorker._download_one = fake_download
        if osp.exists(target):
            os.remove(target)
        started = threading.Event()

        def blocking_download(self, url, save_path, sha):
            started.set()
            for _ in range(500):
                if self.cancel_event.is_set():
                    return False
                time.sleep(0.01)
            return False

        sm._ModelDownloadWorker._download_one = blocking_download
        models.refreshFiles()
        models.setFileChecked("ocr", "smoke_model", True)
        models.downloadSelected()
        assert _pump_until(lambda: started.is_set(), 3.0), "blocking download did not start"
        assert models.canCancel
        models.cancelSelected()
        assert _pump_until(lambda: not models._tasks, 5.0), "cancel did not finish"
        _wait(50)
        assert "smoke_model" in models.operationStatus
        assert not models.canCancel

        # Controller thread: failure state flow.
        def failing_download(self, url, save_path, sha):
            events.append(("fail-download", url))
            return False

        sm._ModelDownloadWorker._download_one = failing_download
        models.refreshFiles()
        models.setFileChecked("ocr", "smoke_model", True)
        models.downloadSelected()
        assert _pump_until(lambda: not models._tasks, 5.0), "failing download did not finish"
        _wait(50)
        assert "smoke_model" in models.operationStatus
        assert any(e[0] == "fail-download" for e in events)

        # Zip archive extraction (local file, no network).
        zip_src = osp.join(tmp, "bundle.zip")
        with zipfile.ZipFile(zip_src, "w") as zf:
            zf.writestr("nested/a.txt", b"AAA")
            zf.writestr("b.txt", b"BBB")

        def copy_zip(self, url, save_path, sha):
            Path(save_path).write_bytes(Path(zip_src).read_bytes())
            return True

        sm._ModelDownloadWorker._download_one = copy_zip
        zinfo = fake_collect()[0]
        zinfo["download_file_list"] = []
        zw = sm._ModelDownloadWorker(zinfo, threading.Event())
        out_a = osp.join(tmp, "unz", "a.txt")
        out_b = osp.join(tmp, "unz", "b.txt")
        ok = zw._handle_archive(
            "https://example.invalid/", 0, "bundle.zip",
            ["nested/a.txt", "b.txt"], [out_a, out_b], [None, None], None,
        )
        assert ok and Path(out_a).read_text() == "AAA" and Path(out_b).read_text() == "BBB"
        zw2 = sm._ModelDownloadWorker(zinfo, threading.Event())
        assert not zw2._handle_archive(
            "u", 0, "bundle.zip", ["missing.txt"],
            [osp.join(tmp, "unz", "missing.txt")], [None], None,
        )
        assert zw2.error

        # Delete flow: confirm text, cancel, unload stage signal, file removal.
        Path(target).write_bytes(b"1234")
        Path(existing).write_bytes(b"56")
        sm.model_files.trash_available = lambda: False
        models.refreshFiles()
        models.setFileChecked("ocr", "smoke_model", True)
        models.deleteSelected()
        assert models.deleteConfirmText and "downloaded.bin" in models.deleteConfirmText
        models.cancelDeleteSelected()
        assert models.deleteConfirmText == ""
        models.deleteSelected()
        models.confirmDeleteSelected()
        assert not osp.exists(target) and not osp.exists(existing)
        assert stage_signals == ["ocr"], stage_signals
        assert model_files_changed, "modelFilesChanged was not emitted"
        assert models.deleteConfirmText == ""
        assert not models.canDelete
    finally:
        try:
            models.unloadStageRequested.disconnect(on_stage)
            models.modelFilesChanged.disconnect(on_files_changed)
        except Exception:
            pass
        sm.model_files.trash_available = orig_trash
        sm._collect_packages = orig_collect
        sm._install_package = orig_install
        sm._ModelDownloadWorker._download_one = orig_download
        models._url_opener = orig_opener
        models._checked.clear()
        models.refreshFiles()
        tmpdir.cleanup()

    # End-to-end local HTTP download -> zip/7z extract -> row state -> safe
    # delete/recycle; all files live under an isolated temp program root.
    tmp_http = tempfile.TemporaryDirectory(prefix="btl_qml_smoke_models_http_")
    old_program_http = sm.model_files.shared.PROGRAM_PATH
    orig_trash_avail_http = sm.model_files.trash_available
    orig_trash_win_http = sm.model_files._trash_windows
    orig_collect_http = sm._collect_packages
    try:
        root = Path(tmp_http.name)
        models_dir = root / "data" / "models"
        (models_dir / "ppocrv6_onnx").mkdir(parents=True)
        tracked_rel = "data/models/ppocrv6_onnx/ppocrv6_dict_proper.txt"
        tracked_file = root / tracked_rel
        tracked_file.write_text("dict", encoding="utf-8")
        (root / "config").mkdir()
        outside = root / "config" / "secret.bin"
        outside.write_bytes(b"keep")
        pkg_dir = models_dir / "http_pkg"
        pkg_dir.mkdir()
        neighbor = pkg_dir / "neighbor.bin"
        neighbor.write_bytes(b"keep-neighbor")

        payload = b"MODELDATA-HTTP"
        payload_sha = hashlib.sha256(payload).hexdigest()
        zip_buf = io.BytesIO()
        with zipfile.ZipFile(zip_buf, "w") as zf:
            zf.writestr("nested/a.txt", b"AAA")
            zf.writestr("b.txt", b"BBB")
        zip_bytes = zip_buf.getvalue()
        zip_sha = hashlib.sha256(zip_bytes).hexdigest()
        import py7zr

        arc_root = Path(tmp_http.name) / "_arc_src"
        (arc_root / "nested").mkdir(parents=True)
        (arc_root / "nested" / "a.txt").write_bytes(b"AAA")
        arc_path = Path(tmp_http.name) / "bundle.7z"
        with py7zr.SevenZipFile(arc_path, "w") as zf:
            zf.writeall(arc_root, arcname="nested")
        arc_bytes = arc_path.read_bytes()
        arc_sha = hashlib.sha256(arc_bytes).hexdigest()
        routes = {
            "/model.bin": payload,
            "/bundle.zip": zip_bytes,
            "/bundle.7z": arc_bytes,
        }
        with _local_http(routes) as (base, seen_requests):
            sm.model_files.shared.PROGRAM_PATH = str(root)
            info = {
                "module_type": "ocr",
                "key": "http_model",
                "display_name": "HTTP Model",
                "package_dir": "data/models/http_pkg",
                "size_hint": None,
                "size_bytes": 0,
                "missing": [
                    "data/models/http_pkg/model.bin",
                    "data/models/http_pkg/a.txt",
                    "data/models/http_pkg/b.txt",
                ],
                "files": [
                    "data/models/http_pkg/model.bin",
                    "data/models/http_pkg/a.txt",
                    "data/models/http_pkg/b.txt",
                ],
                "missing_packages": [],
                "requires_gpu": False,
                "download_file_list": [
                    {
                        "url": base + "/model.bin",
                        "files": ["data/models/http_pkg/model.bin"],
                        "save_files": ["data/models/http_pkg/model.bin"],
                        "sha256_pre_calculated": [payload_sha],
                    },
                    {
                        "url": base + "/bundle.zip",
                        "files": ["nested/a.txt", "b.txt"],
                        "save_files": [
                            "data/models/http_pkg/a.txt",
                            "data/models/http_pkg/b.txt",
                        ],
                        "sha256_pre_calculated": [
                            hashlib.sha256(b"AAA").hexdigest(),
                            hashlib.sha256(b"BBB").hexdigest(),
                        ],
                        "archived_files": ["bundle.zip"],
                        "archive_sha256_pre_calculated": zip_sha,
                    },
                ],
            }

            def fake_collect_http():
                missing = [
                    rel
                    for rel in info["files"]
                    if not (root / rel).exists()
                ]
                return [dict(info, missing=missing)]

            sm._collect_packages = fake_collect_http
            try:
                models._checked.clear()
                models.refreshFiles()
                row = models.filesModel.row_values(0)
                assert row["key"] == "http_model" and row["tone"] == "warning"
                models.setFileChecked("ocr", "http_model", True)
                assert models.canDownload
                models.downloadSelected()
                assert _pump_until(lambda: not models._tasks, 10.0), (
                    "local HTTP model download did not finish"
                )
                _wait(40)
                row = models.filesModel.row_values(0)
                assert row["badge"] == QCoreApplication.translate(
                    "ModelFilesSection", "Ready"
                ), row
                assert row["tone"] == "muted"
                assert not models.canDownload and models.canDelete
                assert (root / "data/models/http_pkg/model.bin").read_bytes() == payload
                assert (root / "data/models/http_pkg/a.txt").read_bytes() == b"AAA"
                assert (root / "data/models/http_pkg/b.txt").read_bytes() == b"BBB"
                assert any(path == "/model.bin" for path, _ in seen_requests)
                assert any(path == "/bundle.zip" for path, _ in seen_requests)

                # Only declared files inside allowed roots are deletable.
                bad_info = {
                    "files": [
                        tracked_rel,
                        "data/models",
                        str(outside),
                        "data/models/http_pkg/model.bin",
                    ],
                    "package_dir": None,
                }
                assert models._files_on_disk(bad_info) == [
                    "data/models/http_pkg/model.bin"
                ]

                # SHA mismatch is a failure and leaves no partial file.
                mismatch_worker = sm._ModelDownloadWorker(info, threading.Event())
                bad_target = str(root / "data/models/http_pkg/bad_sha.bin")
                assert not mismatch_worker._download_one(
                    base + "/model.bin", bad_target, "0" * 64
                )
                assert "sha256 mismatch" in mismatch_worker.error
                assert not osp.exists(bad_target)
                assert not list(pkg_dir.glob("*.part"))

                # Recycle-bin delete: declared files only, tracked dict and
                # neighbour untouched.
                trash_calls = []

                def fake_trash(paths):
                    for path in paths:
                        trash_calls.append(path)
                        os.remove(path)
                    return True, "fake recycle"

                sm.model_files.trash_available = lambda: True
                sm.model_files._trash_windows = fake_trash
                models.deleteSelected()
                confirm = models.deleteConfirmText
                assert "model.bin" in confirm and "neighbor.bin" not in confirm
                assert QCoreApplication.translate(
                    "ModelFilesSection",
                    "They are moved to the recycle bin and can be restored.",
                ) in confirm
                models.confirmDeleteSelected()
                assert len(trash_calls) == 3, trash_calls
                assert not (root / "data/models/http_pkg/model.bin").exists()
                assert neighbor.exists() and tracked_file.exists()
                assert models_dir.is_dir() and outside.exists()
                assert models.operationStatus == QCoreApplication.translate(
                    "ModelFilesSection", "Removed %1 file(s)."
                ).replace("%1", "3")

                # 7z fixture via local server, then simulate missing py7zr.
                z7_worker = sm._ModelDownloadWorker(
                    {"module_type": "ocr", "key": "z7", "download_file_list": []},
                    threading.Event(),
                )
                z7_out = str(root / "data/models/z7/a.txt")
                assert z7_worker._handle_archive(
                    base + "/bundle.7z",
                    0,
                    "bundle.7z",
                    ["nested/a.txt"],
                    [z7_out],
                    [hashlib.sha256(b"AAA").hexdigest()],
                    arc_sha,
                )
                assert Path(z7_out).read_bytes() == b"AAA"

                orig_import_py7zr = sm._import_py7zr

                def missing_py7zr():
                    raise ImportError("no py7zr")

                sm._import_py7zr = missing_py7zr
                try:
                    no7z_worker = sm._ModelDownloadWorker(
                        {"module_type": "ocr", "key": "z7", "download_file_list": []},
                        threading.Event(),
                    )
                    assert not no7z_worker._handle_archive(
                        base + "/bundle.7z",
                        0,
                        "bundle.7z",
                        ["nested/a.txt"],
                        [str(root / "data/models/z7/no7z.txt")],
                        [None],
                        None,
                    )
                    assert no7z_worker.error == QCoreApplication.translate(
                        "ModelFilesSection",
                        "7z archive extraction requires the py7zr package. Install py7zr and try again.",
                    )
                finally:
                    sm._import_py7zr = orig_import_py7zr
            finally:
                sm._collect_packages = orig_collect_http
                sm.model_files.shared.PROGRAM_PATH = old_program_http
                sm.model_files.trash_available = orig_trash_avail_http
                sm.model_files._trash_windows = orig_trash_win_http
                models._checked.clear()
                models.refreshFiles()
    finally:
        tmp_http.cleanup()

    # Network dialog state -> pcfg.mirror round trip (no real network).
    old_mirror = (
        pcfg.mirror.github_mirror,
        pcfg.mirror.pip_index_url,
        pcfg.mirror.pip_extra_index_url,
        pcfg.mirror.hf_endpoint,
    )
    env_keys = ("INDEX_URL", "UV_EXTRA_INDEX_URL", "GITHUB_MIRROR", "HF_ENDPOINT")
    old_env = {key: os.environ.get(key) for key in env_keys}
    try:
        models.prepareNetworkDialog()
        models.resetNetworkDefaults()
        assert models.networkGithubPreset == 0 and models.networkPipPreset == 0
        models.quickSetupChina()
        assert models.networkHfEndpoint == "https://hf-mirror.com"
        assert models.networkAdvanced
        models.saveNetworkSettings()
        assert pcfg.mirror.github_mirror == "https://gitclone.com"
        assert pcfg.mirror.hf_endpoint == "https://hf-mirror.com"
        assert pcfg.mirror.pip_index_url.startswith("https://pypi.tuna.tsinghua.edu.cn")
    finally:
        (
            pcfg.mirror.github_mirror,
            pcfg.mirror.pip_index_url,
            pcfg.mirror.pip_extra_index_url,
            pcfg.mirror.hf_endpoint,
        ) = old_mirror
        for key, value in old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        models.prepareNetworkDialog()

    return "models: host boundary, package install, download/cancel/fail, zip, delete, open folder OK"


def _section_pipeline(ctx) -> str:
    import copy

    from utils.config import pcfg

    pipeline = ctx.pipeline
    assert pipeline is not None
    old_td_module = pcfg.module.textdetector
    old_td_params = copy.deepcopy(pcfg.module.textdetector_params)
    old_inp_module = pcfg.module.inpainter
    old_inp_params = copy.deepcopy(pcfg.module.inpainter_params)
    action_signals = []
    flush_signals = []

    def on_action(stage: str, key: str, module: str) -> None:
        action_signals.append((stage, key, module))

    def on_flush(stage: str, key: str, module: str) -> None:
        flush_signals.append((stage, key, module))

    try:
        td = pipeline._stages["textdetector"]
        module = td.module
        # Module combos group skip -> separator -> normal/deps like legacy.
        for state in pipeline._stages.values():
            keys = list(state.keys)
            skip = [k for k in keys if k.lower().startswith("none")]
            assert keys[: len(skip)] == skip
            assert len(state.module_tooltips) == len(keys)
            rest_tips = [
                bool(state.module_tooltips[idx])
                for idx in range(len(skip), len(keys))
            ]
            assert rest_tips == sorted(rest_tips), (state.stage, keys, rest_tips)
            expected_sep = len(skip) if len(skip) < len(keys) else -1
            assert state.module_separator_index == expected_sep, state.stage
        assert any(pipeline._stages["textdetector"].module_tooltips)
        assert not any(pipeline._stages["translator"].module_tooltips)
        rows = {row["key"]: row for row in td.params_model.rows()}
        assert "merge text lines" in rows and rows["merge text lines"]["kind"] == "bool"
        assert rows["confidence threshold"]["kind"] == "line"
        assert rows["model path"]["kind"] == "path"

        old_bool = rows["merge text lines"]["boolValue"]
        pipeline.setParamBool("textdetector", "merge text lines", not old_bool)
        assert td.params["merge text lines"]["value"] is (not old_bool)
        assert pcfg.module.textdetector_params[module]["merge text lines"]["value"] is (not old_bool)
        pipeline.setParamBool("textdetector", "merge text lines", old_bool)

        pipeline.setParamText("textdetector", "confidence threshold", "0.45")
        assert td.params["confidence threshold"]["value"] == 0.45
        assert pcfg.module.textdetector_params[module]["confidence threshold"]["value"] == 0.45
        pipeline.setParamText("textdetector", "confidence threshold", "not-a-number")
        assert td.params["confidence threshold"]["value"] == 0.45

        device = td.params.get("device")
        if isinstance(device, dict) and len(device.get("options") or []) > 1:
            options = list(device["options"])
            old_index = options.index(device["value"]) if device["value"] in options else 0
            new_index = 0 if old_index != 0 else 1
            pipeline.setParamOption("textdetector", "device", new_index)
            assert td.params["device"]["value"] == options[new_index]
            assert pcfg.module.textdetector_params[module]["device"]["value"] == options[new_index]
            pipeline.setParamOption("textdetector", "device", old_index)
            assert td.params["device"]["value"] == options[old_index]

        group = td.params.get("label")
        if isinstance(group, dict) and isinstance(group.get("value"), dict) and group["value"]:
            group_key = next(iter(group["value"]))
            old_group = group["value"][group_key]
            pipeline.setParamGroup("textdetector", "label", group_key, not old_group)
            assert td.params["label"]["value"][group_key] is (not old_group)
            assert pcfg.module.textdetector_params[module]["label"]["value"][group_key] is (not old_group)
            pipeline.setParamGroup("textdetector", "label", group_key, old_group)

        old_path = td.params["model path"]["value"]
        pipeline.setParamText("textdetector", "model path", "data/models/smoke.pt")
        assert td.params["model path"]["value"] == "data/models/smoke.pt"
        assert pcfg.module.textdetector_params[module]["model path"]["value"] == "data/models/smoke.pt"

        # No host: a non-pushbtn trigger still fails honestly; a real flush
        # rescans data/models and updates the QML option list.
        pipeline.triggerParamButton("textdetector", "model path")
        expected_action_status = QCoreApplication.translate(
            "ModuleConfigParseWidget",
            "This action requires the running pipeline module; open it from the main window.",
        )
        assert pipeline.paramStatus == expected_action_status
        assert not pipeline.actionRunning

        import utils.shared as shared_mod

        tmp_models = tempfile.TemporaryDirectory(prefix="btl_qml_smoke_pipe_")
        old_program_path = shared_mod.PROGRAM_PATH
        try:
            model_dir = Path(tmp_models.name) / "data" / "models"
            model_dir.mkdir(parents=True)
            (model_dir / "ysgyolo_smoke_dyn.pt").write_bytes(b"w")
            shared_mod.PROGRAM_PATH = tmp_models.name
            pipeline.flushParam("textdetector", "model path")
            assert not pipeline.actionRunning
            assert pipeline.actionError == ""
            assert pipeline.paramStatus == QCoreApplication.translate(
                "ModuleConfigParseWidget", "Options refreshed."
            )
            options = td.params["model path"]["options"]
            assert "ysgyolo_yolo26_2.0.pt" in options
            assert "ysgyolo_smoke_dyn.pt" in options, options
            path_rows = {row["key"]: row for row in td.params_model.rows()}
            path_row = path_rows["model path"]
            assert path_row["optionsModel"] is not None
            assert path_row["optionsModel"].values() == list(options)
            assert not flush_signals

            # A host that reports failure must not make flush fail forever:
            # the built-in refresh still runs and updates the options.
            host_failures = []

            def on_flush_fail(stage, key, active_module):
                host_failures.append((stage, key, active_module))
                pipeline.reportParamActionResult(
                    stage, key, False, "host refresh failed"
                )

            (model_dir / "ysgyolo_smoke_second.pt").write_bytes(b"w")
            pipeline.moduleFlushRequested.connect(on_flush_fail)
            try:
                pipeline.flushParam("textdetector", "model path")
            finally:
                pipeline.moduleFlushRequested.disconnect(on_flush_fail)
            assert host_failures == [("textdetector", "model path", module)]
            assert pipeline.paramStatus == QCoreApplication.translate(
                "ModuleConfigParseWidget", "Options refreshed."
            )
            assert "ysgyolo_smoke_second.pt" in td.params["model path"]["options"]
            assert not pipeline.actionRunning and pipeline.actionError == ""
        finally:
            shared_mod.PROGRAM_PATH = old_program_path
            tmp_models.cleanup()

        pipeline.moduleActionRequested.connect(on_action)
        pipeline.moduleFlushRequested.connect(on_flush)
        try:
            pipeline.triggerParamButton("textdetector", "model path")
            assert action_signals == [("textdetector", "model path", module)]
            pipeline.reportParamActionResult(
                "textdetector", "model path", True, "host action done"
            )
            assert pipeline.paramStatus == "host action done"
            assert not pipeline.actionRunning
            pipeline.flushParam("textdetector", "model path")
            assert flush_signals == [("textdetector", "model path", module)]
            pipeline.applyFlushedOptions(
                "textdetector", "model path", ["smoke_a.pt", "smoke_b.pt"]
            )
            assert td.params["model path"]["options"] == ["smoke_a.pt", "smoke_b.pt"]
            assert pcfg.module.textdetector_params[module]["model path"]["options"] == [
                "smoke_a.pt",
                "smoke_b.pt",
            ]
        finally:
            pipeline.moduleActionRequested.disconnect(on_action)
            pipeline.moduleFlushRequested.disconnect(on_flush)

        # Synthetic pushbtn param uses the same host boundary.
        td.params["__smoke_push"] = {
            "type": "pushbtn",
            "value": "",
            "display_name": "Smoke Push",
        }
        pipeline._rebuild_stage(td)
        pipeline.moduleActionRequested.connect(on_action)
        try:
            pipeline.triggerParamButton("textdetector", "__smoke_push")
            assert action_signals[-1] == ("textdetector", "__smoke_push", module)
            assert pipeline.actionRunning
            assert pipeline.paramStatus == QCoreApplication.translate(
                "ModuleConfigParseWidget",
                "Action requested from the main window: %1",
            ).replace("%1", "__smoke_push")
            pipeline.reportParamActionResult(
                "textdetector", "__smoke_push", True, "host push done"
            )
            assert pipeline.paramStatus == "host push done"
            assert not pipeline.actionRunning
        finally:
            pipeline.moduleActionRequested.disconnect(on_action)
            td.params.pop("__smoke_push", None)
            pipeline._rebuild_stage(td)

        # Real pushbtn action: generic subprocess bridge loads the legacy
        # module instance and calls updateParam(key, "").
        entry = td.params["confidence threshold"]
        old_entry_type = entry.get("type")
        entry["type"] = "pushbtn"
        pipeline._rebuild_stage(td)
        finished_events = []

        def on_action_finished(*args):
            finished_events.append(args)

        pipeline.actionFinished.connect(on_action_finished)
        try:
            pipeline.triggerParamButton("textdetector", "confidence threshold")
            assert pipeline.actionRunning and pipeline.actionKind == "pushbtn"
            assert pipeline.paramStatus == QCoreApplication.translate(
                "ModuleConfigParseWidget", "Running module action…"
            )
            # Duplicate triggers are rejected while one action is running.
            pipeline.flushParam("textdetector", "model path")
            assert pipeline.paramStatus == QCoreApplication.translate(
                "ModuleConfigParseWidget",
                "Another module action is still running. Please wait.",
            )
            assert pipeline.actionRunning
            assert _pump_until(lambda: not pipeline.actionRunning, 30.0), (
                "generic pushbtn worker did not finish"
            )
            assert finished_events and finished_events[-1][:4] == (
                "pushbtn",
                "textdetector",
                "confidence threshold",
                True,
            ), finished_events
            assert pipeline.actionError == ""
            assert pipeline.paramStatus == QCoreApplication.translate(
                "ModuleConfigParseWidget", "Action completed."
            )
        finally:
            pipeline.actionFinished.disconnect(on_action_finished)
            entry["type"] = old_entry_type if old_entry_type is not None else "line_editor"
            pipeline._rebuild_stage(td)

        # Unknown pushbtn parameter fails honestly (no fake success).
        td.params["__smoke_push"] = {
            "type": "pushbtn",
            "value": "",
            "display_name": "Smoke Push",
        }
        pipeline._rebuild_stage(td)
        finished_events.clear()
        missing_events = []
        pipeline.actionFinished.connect(on_action_finished)
        try:
            pipeline.triggerParamButton("textdetector", "__smoke_push")
            assert pipeline.actionRunning
            assert _pump_until(lambda: not pipeline.actionRunning, 30.0), (
                "missing-param worker did not finish"
            )
            assert finished_events and finished_events[-1][3] is False
            assert pipeline.actionError
            assert pipeline.paramStatus == pipeline.actionError
        finally:
            pipeline.actionFinished.disconnect(on_action_finished)
            td.params.pop("__smoke_push", None)
            pipeline._rebuild_stage(td)

        # Worker timeout is surfaced as a clear failure state.
        from .module_action_bridge import ModuleActionBridge

        original_bridge = pipeline._action_bridge
        timeout_bridge = ModuleActionBridge(
            pipeline,
            timeout_ms=150,
            command_override=lambda request_path, request: (
                [sys.executable, "-c", "import time; time.sleep(5)"],
                None,
            ),
        )
        pipeline.setActionBridge(timeout_bridge)
        td.params["__smoke_push"] = {
            "type": "pushbtn",
            "value": "",
            "display_name": "Smoke Push",
        }
        pipeline._rebuild_stage(td)
        timeout_events = []

        def on_timeout_finished(*args):
            timeout_events.append(args)

        pipeline.actionFinished.connect(on_timeout_finished)
        try:
            pipeline.triggerParamButton("textdetector", "__smoke_push")
            assert pipeline.actionRunning
            assert _pump_until(lambda: not pipeline.actionRunning, 5.0), (
                "timeout action did not finish"
            )
            assert timeout_events and timeout_events[-1][3] is False
            expected_timeout = QCoreApplication.translate(
                "ModuleConfigParseWidget", "Module action timed out."
            )
            assert pipeline.actionError == expected_timeout
            assert pipeline.paramStatus == expected_timeout
        finally:
            pipeline.actionFinished.disconnect(on_timeout_finished)
            pipeline.setActionBridge(original_bridge)
            td.params.pop("__smoke_push", None)
            pipeline._rebuild_stage(td)

        # Editor and int_slider validation through a real module (Qwen).
        inp = pipeline._stages["inpainter"]
        if "qwen-image-2-1-turbo" in inp.keys:
            pipeline.setModule("inpainter", inp.keys.index("qwen-image-2-1-turbo"))
            inp = pipeline._stages["inpainter"]
            inp_rows = {row["key"]: row for row in inp.params_model.rows()}
            assert inp_rows["prompt"]["kind"] == "editor"
            assert inp_rows["gpu blocks"]["kind"] == "int_slider"
            pipeline.setParamText("inpainter", "prompt", "smoke prompt")
            assert (
                pcfg.module.inpainter_params["qwen-image-2-1-turbo"]["prompt"]["value"]
                == "smoke prompt"
            )
            low = inp_rows["gpu blocks"]["minValue"]
            high = inp_rows["gpu blocks"]["maxValue"]
            pipeline.setParamIntSlider("inpainter", "gpu blocks", high + 50)
            assert inp.params["gpu blocks"]["value"] == high
            pipeline.setParamIntSlider("inpainter", "gpu blocks", low - 50)
            assert inp.params["gpu blocks"]["value"] == low

        # Koharu exposes the upstream extra mask dilation as a clamped int slider.
        td = pipeline._stages["textdetector"]
        if "koharu" in td.keys:
            pipeline.setModule("textdetector", td.keys.index("koharu"))
            td = pipeline._stages["textdetector"]
            td_rows = {row["key"]: row for row in td.params_model.rows()}
            dilation = td_rows["extra mask dilation"]
            assert dilation["kind"] == "int_slider"
            assert dilation["minValue"] == 0
            assert dilation["maxValue"] == 100
            assert dilation["textValue"] == "0"
            assert dilation["label"] == QCoreApplication.translate(
                "ParamWidget", "Mask dilation"
            )
            pipeline.setParamIntSlider("textdetector", "extra mask dilation", 150)
            assert td.params["extra mask dilation"]["value"] == 100
            pipeline.setParamIntSlider("textdetector", "extra mask dilation", -5)
            assert td.params["extra mask dilation"]["value"] == 0
    finally:
        pcfg.module.textdetector = old_td_module
        pcfg.module.textdetector_params = old_td_params
        pcfg.module.inpainter = old_inp_module
        pcfg.module.inpainter_params = old_inp_params
        for stage in ("textdetector", "inpainter"):
            pipeline._select_module(pipeline._stages[stage], initial=True)

    return "pipeline: bool/selector/path/line/editor/check_group/int_slider + host boundary OK"


def _section_llm(ctx) -> str:
    import copy

    from utils.config import pcfg

    llm = ctx.llm
    assert llm is not None
    old_raw = pcfg.module.model_profiles
    old_default = pcfg.module.default_profile
    old_profiles = copy.deepcopy(llm._profiles)
    old_loaded_raw = llm._loaded_raw
    rows = llm.profileModel.rows()
    assert rows, "LLM profile list is empty"
    name = "OpenAI" if any(r.get("name") == "OpenAI" for r in rows) else rows[0]["name"]
    models_payload = json.dumps(
        {"data": [{"id": "zeta"}, {"id": "alpha"}]}
    ).encode("utf-8")
    try:
        with _local_http({"/v1/models": models_payload}, bearer="good-key") as (
            base,
            seen,
        ):
            url = base + "/v1"
            llm.setFieldText(name, "api_host", url)
            llm.setFieldText(name, "api_key", "good-key")

            llm.closeMessage()
            llm.testConnection(name)
            assert name in llm._busy
            assert _pump_until(
                lambda: name not in llm._busy and bool(llm.messageText), 8.0
            ), "LLM connection test did not finish"
            assert llm.messageTitle == QCoreApplication.translate(
                "LLMProfileCardWidget", "Connection Successful"
            ), llm.messageTitle
            assert llm.messageText == QCoreApplication.translate(
                "LLMProfileCardWidget",
                "Connected! API is reachable and credentials are valid.",
            ), llm.messageText
            llm.closeMessage()

            llm.fetchModels(name)
            assert _pump_until(
                lambda: llm.pickerVisible or bool(llm.messageText), 8.0
            ), "LLM model fetch did not finish"
            assert llm.pickerVisible, llm.messageText
            assert sorted(llm.pickerModel.values()) == ["alpha", "zeta"]
            llm.confirmPicker()
            row = llm.profileModel.row_for(name)
            assert row is not None
            assert row["modelOptionsModel"].values() == ["gpt-4o", "alpha", "zeta"] or "alpha" in row[
                "modelOptionsModel"
            ].values()
            profile = llm._find(name)
            assert profile and profile.get("model") == "alpha"
            assert "alpha" in json.loads(pcfg.module.model_profiles)[0].get(
                "model_options", []
            ) or any(
                p.get("name") == name and "alpha" in (p.get("model_options") or [])
                for p in json.loads(pcfg.module.model_profiles)
            )

            # Failure path: HTTP 401 becomes a translated dialog message.
            llm.setFieldText(name, "api_key", "bad-key")
            llm.closeMessage()
            llm.testConnection(name)
            assert _pump_until(
                lambda: name not in llm._busy and bool(llm.messageText), 8.0
            ), "LLM failure test did not finish"
            assert llm.messageTitle == QCoreApplication.translate(
                "LLMProfileCardWidget", "Connection Failed"
            ), llm.messageTitle
            assert "401" in llm.messageText
            llm.closeMessage()

            # Image endpoint test/fetch reuses the same local fixture.
            llm.setFieldText(name, "api_key", "good-key")
            llm.setFieldText(name, "image_base_url", url)
            if not (llm._find(name) or {}).get("image_support"):
                llm.toggleImage(name)
            llm.testImageConnection(name)
            assert _pump_until(
                lambda: name not in llm._busy and bool(llm.messageText), 8.0
            ), "LLM image connection test did not finish"
            assert llm.messageTitle == QCoreApplication.translate(
                "LLMProfileCardWidget", "Connection Successful"
            ), llm.messageText
            llm.closeMessage()
            llm.fetchImageModels(name)
            assert _pump_until(
                lambda: llm.pickerVisible or bool(llm.messageText), 8.0
            ), "LLM image model fetch did not finish"
            assert llm.pickerVisible, llm.messageText
            assert sorted(llm.pickerModel.values()) == ["alpha", "zeta"]
            llm.setPickerChecked("zeta", False)
            llm.setPickerChecked("alpha", True)
            llm.confirmPicker()
            profile = llm._find(name)
            assert profile and profile.get("image_model") == "alpha"
            assert "alpha" in (profile.get("image_model_options") or [])
            assert any(auth == "Bearer good-key" for _path, auth in seen)
    finally:
        llm._profiles = old_profiles
        llm._loaded_raw = old_loaded_raw
        pcfg.module.model_profiles = old_raw
        pcfg.module.default_profile = old_default
        llm._rebuild()
    return "llm: local HTTP connection test/fetch (text + image) and failure message OK"


def _section_app(ctx) -> str:
    import copy
    import json

    from utils.config import pcfg

    app = ctx.app_settings
    assert app is not None

    # Default _UpdateCheckWorker path uses utils.updater (stubbed here).
    import ui_qml.settings_app as sa
    import utils.updater as updater_mod

    orig_latest = updater_mod.BallonsTranslatorUpdater.check_latest_release
    default_calls = []

    def fake_latest_release(self):
        default_calls.append(True)
        return types.SimpleNamespace(
            status="up_to_date",
            latest_version="0.0.0",
            current_version=app.currentVersion,
            release_info=None,
        )

    updater_mod.BallonsTranslatorUpdater.check_latest_release = fake_latest_release
    try:
        worker = sa._UpdateCheckWorker()
        got = []
        worker.checked.connect(lambda result: got.append(result))
        worker.run()
        _pump_until(lambda: bool(got), 1.0)
        assert default_calls == [True]
        assert got and got[0].latest_version == "0.0.0"
    finally:
        updater_mod.BallonsTranslatorUpdater.check_latest_release = orig_latest

    # Update check worker with injected runner (no network).
    orig_runner = app._update_runner
    try:
        app._update_runner = lambda: types.SimpleNamespace(
            status="available",
            latest_version="9.9.9",
            current_version=app.currentVersion,
            release_info=None,
        )
        app.checkUpdate()
        assert _pump_until(lambda: not app.updateChecking, 5.0), "update check timeout"
        _wait(30)
        assert app.latestVersion == "9.9.9"
        assert app.updateAvailable
        assert app.statusMessage

        def offline():
            raise RuntimeError("smoke-offline")

        app._update_runner = offline
        app.checkUpdate()
        assert _pump_until(lambda: not app.updateChecking, 5.0), "failed check timeout"
        _wait(30)
        assert not app.updateAvailable
        assert "smoke-offline" in app.statusMessage
    finally:
        app._update_runner = orig_runner

    # Developer-channel git check / apply / failure with a fake runner.
    orig_git_runner = app._git_runner
    tmpdir = tempfile.TemporaryDirectory(prefix="btl_qml_smoke_app_")
    try:
        git_calls = []
        git_state = {"mode": "uptodate"}

        def fake_git(git_path, repo_path, args, timeout):
            args = list(args)
            git_calls.append((git_path, repo_path, args, timeout))
            if args == ["--version"]:
                return 0, "git version 2.30", ""
            if args[:2] == ["fetch", "origin"]:
                if git_state["mode"] == "fetchfail":
                    return 1, "", "network down"
                return 0, "", ""
            if args == ["rev-parse", "HEAD"]:
                head = "3333333333333333" if git_state["mode"] == "uptodate" else "1111111111111111"
                return 0, head, ""
            if args == ["rev-parse", "origin/main"]:
                head = "3333333333333333" if git_state["mode"] == "uptodate" else "2222222222222222"
                return 0, head, ""
            if args[:1] == ["log"]:
                return 0, "22222222 smoke commit", ""
            return 0, "", ""

        # Missing git executable path is reported as a command failure, not a
        # crash (covers run_git_command's FileNotFoundError branch).
        rc_bad, _out_bad, _err_bad = sa.run_git_command(
            os.path.join(tmpdir.name, "no-such-git"),
            tmpdir.name,
            ["--version"],
            5,
        )
        assert rc_bad == -1
        app._git_runner = fake_git
        app.configureCommitUpdate("fake-git", "main", tmpdir.name)
        app.checkCommitUpdates()
        assert _pump_until(
            lambda: not app.commitChecking and bool(app.commitStatus), 5.0
        ), "commit check timeout"
        _wait(30)
        assert not app.commitUpdateAvailable
        assert app.commitCurrentCommit == "33333333"
        assert app.commitLatestCommit == "33333333"
        assert any(
            call[0] == "fake-git"
            and call[1] == tmpdir.name
            and call[2] == ["fetch", "origin", "main"]
            for call in git_calls
        )

        git_state["mode"] = "available"
        app.checkCommitUpdates()
        assert _pump_until(
            lambda: not app.commitChecking and app.commitUpdateAvailable, 5.0
        ), "commit update detection timeout"
        _wait(30)
        assert app.commitCurrentCommit == "11111111"
        assert app.commitLatestCommit == "22222222"
        assert "smoke commit" in app.commitChangelog
        app.applyCommitUpdate()
        assert _pump_until(
            lambda: not app.commitChecking and app.commitRestartRequired, 5.0
        ), "commit apply timeout"
        _wait(30)
        assert app.commitRestartRequired and not app.commitUpdateAvailable
        restarted = []

        def on_restart() -> None:
            restarted.append(True)

        app.restartRequested.connect(on_restart)
        try:
            app.requestRestart()
            assert restarted == [True]
        finally:
            app.restartRequested.disconnect(on_restart)
        app.requestRestart()
        assert app.commitStatus

        git_state["mode"] = "fetchfail"
        app.checkCommitUpdates()
        assert _pump_until(
            lambda: not app.commitChecking
            and not app.commitUpdateAvailable
            and "network down" in app.commitStatus,
            5.0,
        ), "commit failure status timeout"
        _wait(30)
    finally:
        app._git_runner = orig_git_runner
        tmpdir.cleanup()

    # Export/import: exclude API keys flag, suffix handling, failure paths, and
    # persist=False must not write config/config.json.
    old_profiles = pcfg.module.model_profiles
    old_max = pcfg.max_font_size
    old_exclude = app.exportExcludeApiKeys
    config_path = Path(__file__).resolve().parent.parent / "config" / "config.json"
    config_before = config_path.read_bytes() if config_path.exists() else None
    tmpdir = tempfile.TemporaryDirectory(prefix="btl_qml_smoke_cfg_")
    try:
        pcfg.module.model_profiles = json.dumps(
            [
                {
                    "name": "smoke-profile",
                    "api_key": "secret-key",
                    "proxy": "http://proxy",
                    "model": "smoke-model",
                }
            ]
        )
        app.setExportExcludeApiKeys(False)
        raw_path = os.path.join(tmpdir.name, "raw.json")
        app.exportConfig(raw_path)
        raw = json.loads(Path(raw_path).read_text(encoding="utf-8"))
        assert "secret-key" in raw["module"]["model_profiles"]
        assert "http://proxy" in raw["module"]["model_profiles"]
        assert app.exportExcludeApiKeys is False

        app.setExportExcludeApiKeys(True)
        export_base = os.path.join(tmpdir.name, "clean")
        app.exportConfig(export_base)
        clean_path = export_base + ".json"
        assert os.path.exists(clean_path), "missing .json suffix was not added"
        clean_text = Path(clean_path).read_text(encoding="utf-8")
        clean = json.loads(clean_text)
        assert clean["_export_meta"]["excluded"]
        assert "secret-key" not in clean_text
        assert "http://proxy" not in clean["module"]["model_profiles"]
        assert "smoke-profile" in clean["module"]["model_profiles"]

        clean["max_font_size"] = 234
        Path(clean_path).write_text(
            json.dumps(clean, ensure_ascii=False), encoding="utf-8"
        )
        app.importConfig(clean_path)
        assert pcfg.max_font_size == 234
        assert app.statusMessage
        config_after = config_path.read_bytes() if config_path.exists() else None
        assert config_after == config_before, "persist=False import wrote config.json"

        bad_path = os.path.join(tmpdir.name, "bad.json")
        Path(bad_path).write_text("{not json", encoding="utf-8")
        app.importConfig(bad_path)
        assert app.statusMessage
        app.exportConfig(os.path.join(tmpdir.name, "missing_dir", "x.json"))
        assert app.statusMessage
    finally:
        app.setExportExcludeApiKeys(old_exclude)
        pcfg.max_font_size = old_max
        pcfg.module.model_profiles = old_profiles
        tmpdir.cleanup()

    return "app: update check, commit check/apply/restart, export/import OK"


def _section_typesetting(ctx) -> str:
    import copy

    from utils.config import pcfg
    import utils.shared as shared_mod
    from ui_qml.settings_typesetting import FontExclusionController

    ts = ctx.typesetting
    assert ts is not None
    old_presets = (
        list(pcfg.font_size_presets),
        list(pcfg.line_spacing_presets),
        list(pcfg.letter_spacing_presets),
        list(pcfg.opacity_presets),
    )
    try:
        ts.setFontSizePresets("10, 20, 30.5")
        assert list(pcfg.font_size_presets) == [10.0, 20.0, 30.5]
        ts.setFontSizePresets("not a number")
        assert list(pcfg.font_size_presets) == [10.0, 20.0, 30.5]
        ts.setFontSizePresets("nan, inf")
        assert list(pcfg.font_size_presets) == [10.0, 20.0, 30.5]
        ts.setLineSpacingPresets("1, 1.5")
        assert list(pcfg.line_spacing_presets) == [1.0, 1.5]
    finally:
        (
            pcfg.font_size_presets,
            pcfg.line_spacing_presets,
            pcfg.letter_spacing_presets,
            pcfg.opacity_presets,
        ) = old_presets

    tcy_calls = []
    ts._set_apply_status("")
    ts.applyAutoTateChuYoko()
    assert not tcy_calls and ts.applyStatus

    def on_tcy() -> None:
        tcy_calls.append(True)

    ts.autoTateChuYokoRequested.connect(on_tcy)
    try:
        ts.applyAutoTateChuYoko()
        assert tcy_calls == [True]
        assert ts.applyStatus
        ts.reportApplyResult(True, "host tcy done")
        assert ts.applyStatus == "host tcy done"
    finally:
        ts.autoTateChuYokoRequested.disconnect(on_tcy)
        ts._set_apply_status("")

    old_fonts = shared_mod.ALL_FONT_FAMILIES
    old_styles = shared_mod.FONT_STYLES
    old_alias = shared_mod.FONT_FAMILY_ALIAS
    old_ps = shared_mod.FONT_PS_NAMES
    old_excluded = list(pcfg.excluded_fonts)
    old_simplified = dict(pcfg.simplified_font_map)

    def model_names(model):
        return [
            model.data(model.index(i, 0), model.NameRole)
            for i in range(model.rowCount())
        ]

    try:
        shared_mod.ALL_FONT_FAMILIES = ["Smoke Font A", "Smoke Font B"]
        shared_mod.FONT_STYLES = {}
        shared_mod.FONT_FAMILY_ALIAS = {}
        shared_mod.FONT_PS_NAMES = {}
        pcfg.excluded_fonts = ["Smoke Font B"]
        pcfg.simplified_font_map = {}
        fonts = FontExclusionController(persist=False)
        fonts.prepareDialog()
        assert "Smoke Font A" in model_names(fonts.availableModel)
        assert "Smoke Font B" not in model_names(fonts.availableModel)
        assert "Smoke Font B" in model_names(fonts.excludedModel)
        fonts.setAvailableChecked("Smoke Font A", True)
        fonts.hideSelected()
        assert "Smoke Font A" not in model_names(fonts.availableModel)
        assert "Smoke Font A" in model_names(fonts.excludedModel)
        exclusion_signals: list[bool] = []
        fonts.fontExclusionChanged.connect(lambda: exclusion_signals.append(True))
        fonts.acceptDialog()
        assert "Smoke Font A" in pcfg.excluded_fonts
        assert exclusion_signals == [True]
        fonts.setExcludedChecked("Smoke Font A", True)
        fonts.showSelected()
        assert "Smoke Font A" in model_names(fonts.availableModel)
        fonts.acceptDialog()
        assert "Smoke Font A" not in pcfg.excluded_fonts
    finally:
        shared_mod.ALL_FONT_FAMILIES = old_fonts
        shared_mod.FONT_STYLES = old_styles
        shared_mod.FONT_FAMILY_ALIAS = old_alias
        shared_mod.FONT_PS_NAMES = old_ps
        pcfg.excluded_fonts = old_excluded
        pcfg.simplified_font_map = old_simplified

    # Quick Menus "Reset to Defaults" restores the built-in menu layout.
    old_menus = copy.deepcopy(pcfg.pie_menus)
    try:
        ctx.quick_menus.setStyleIndex(1)
        assert pcfg.pie_menus[0]["layout"] == "list"
        ctx.quick_menus.resetDefaults()
        assert pcfg.pie_menus and pcfg.pie_menus[0]["layout"] == "ring"
    finally:
        pcfg.pie_menus = old_menus
        ctx.quick_menus._reload()

    return "typesetting: presets, tcy host boundary, font exclusion, quick menu reset OK"


def _section_quick_menus(ctx) -> str:
    import copy

    from ui_qml.settings_quickmenus import QuickMenusController, _normalize_menu
    from utils.config import pcfg

    qm = ctx.quick_menus
    assert qm is not None
    old_menus = copy.deepcopy(pcfg.pie_menus)
    try:
        qm.setCurrentIndex(0)
        qm.setStyleIndex(0)
        qm.setDirectionIndex(1)
        old_trigger = pcfg.pie_menus[0].get("trigger")
        assert pcfg.pie_menus[0]["slots"][4] == []

        # Drop/slot API: add one command, reject duplicates, cap at 3.
        qm.addCommand(4, 99, "delete_mask", -1, -1)
        menu = pcfg.pie_menus[0]
        assert menu["slots"][4] == ["delete_mask"]
        assert menu["direction"] == "left" and menu["trigger"] == old_trigger
        qm.addCommand(4, 99, "delete_mask", -1, -1)
        menu = pcfg.pie_menus[0]
        assert menu["slots"][4] == ["delete_mask"]
        assert any(
            row["cmdId"] == "delete_mask"
            for row in qm._slot_model._rows[4]["commands"]
        )
        qm.addCommand(4, 99, "translate", -1, -1)
        qm.addCommand(4, 99, "inpaint", -1, -1)
        qm.addCommand(4, 99, "ocr", -1, -1)
        menu = pcfg.pie_menus[0]
        assert menu["slots"][4] == ["delete_mask", "translate", "inpaint"]

        # Moving an existing slot card preserves order and frees the source.
        qm.addCommand(7, 0, "delete_mask", 4, 0)
        menu = pcfg.pie_menus[0]
        assert menu["slots"][7] == ["delete_mask"]
        assert menu["slots"][4] == ["translate", "inpaint"]
        assert menu["direction"] == "left" and menu["trigger"] == old_trigger

        # Reorder inside one slot, reject a move into a full slot, and remove
        # via the drag-back path (same removeCommand slot as palette drops).
        qm.addCommand(4, 1, "translate", 4, 0)
        menu = pcfg.pie_menus[0]
        assert menu["slots"][4] == ["inpaint", "translate"]
        qm.addCommand(5, 99, "reset_angle", -1, -1)
        assert pcfg.pie_menus[0]["slots"][5] == [
            "drag_decorations",
            "snap_alignment",
            "reset_angle",
        ]
        qm.addCommand(5, 0, "inpaint", 4, 0)
        menu = pcfg.pie_menus[0]
        assert menu["slots"][4] == ["inpaint", "translate"]
        assert len(menu["slots"][5]) == 3
        qm.addCommand(6, 0, "reset_angle", -1, -1)
        assert pcfg.pie_menus[0]["slots"][6] == []
        qm.addCommand(6, 0, "translate", 4, 1)
        assert pcfg.pie_menus[0]["slots"][6] == ["translate"]
        assert pcfg.pie_menus[0]["slots"][4] == ["inpaint"]
        qm.removeCommand(6, 0)
        assert pcfg.pie_menus[0]["slots"][6] == []
        qm.addCommand(4, 99, "translate", -1, -1)
        assert pcfg.pie_menus[0]["slots"][4] == ["inpaint", "translate"]

        # List layout is independent; pcfg shape reloads through a new controller.
        qm.setStyleIndex(1)
        qm.addCommand(0, 99, "translate", -1, -1)
        assert "translate" in pcfg.pie_menus[0]["panels"][0]
        clone = QuickMenusController(persist=False)
        assert "translate" in clone._menus[0]["panels"][0]
        assert "translate" in clone._menus[0]["slots"][4]

        # List reorder/move guards and drag-back removal.
        panels_before = [list(p) for p in pcfg.pie_menus[0]["panels"]]
        assert panels_before[0] == ["copy", "copy_src", "translate"]
        qm.addCommand(0, 0, "translate", 0, 2)
        panels = pcfg.pie_menus[0]["panels"]
        assert panels[0] == ["translate", "copy", "copy_src"]
        qm.addCommand(0, 0, "paste", 1, 0)
        panels = pcfg.pie_menus[0]["panels"]
        assert panels[0] == ["translate", "copy", "copy_src"]
        assert panels[1] == ["paste", "paste_src"]
        qm.addCommand(1, 0, "copy", 0, 1)
        panels = pcfg.pie_menus[0]["panels"]
        assert panels[0] == ["translate", "copy_src"]
        assert panels[1] == ["copy", "paste", "paste_src"]
        qm.removeCommand(1, 0)
        assert pcfg.pie_menus[0]["panels"][1] == ["paste", "paste_src"]

        # Sector count change keeps trigger/direction and existing state.
        qm.setDirectionIndex(0)
        qm.setSectorsIndex(1)
        assert len(pcfg.pie_menus[0]["slots"]) == 6
        assert pcfg.pie_menus[0]["trigger"] == old_trigger
    finally:
        pcfg.pie_menus = old_menus
        qm._menus = [_normalize_menu(m) for m in old_menus]
        qm._current = 0
        qm._reload()
    return "quick menus: slot add/cap/reorder/move/remove, list panels, guards, persistence, state preserved OK"


def _section_translation_prep(ctx) -> str:
    import json
    import tempfile
    from pathlib import Path

    from ui_qml import workbench_extra

    with tempfile.TemporaryDirectory(prefix="btl_qml_smoke_prep_") as tmp:
        root = Path(tmp)
        path = root / "glossary.json"
        rows = [
            {"src": "你好", "dst": "Hello", "info": "greeting"},
            {"src": "再见", "dst": "Bye", "info": ""},
        ]
        workbench_extra.save_glossary_rows(path, rows)
        assert workbench_extra.load_glossary_rows(path) == rows
        workbench_extra.save_glossary_rows(
            path, rows + [{"src": "你好", "dst": "Hi", "info": "dup"}]
        )
        loaded = workbench_extra.load_glossary_rows(path)
        assert len(loaded) == 2 and loaded[0]["dst"] == "Hello"

        tsv = root / "g.tsv"
        tsv.write_text("A\t甲\tnote\nB\t乙\n", encoding="utf-8")
        assert workbench_extra.load_glossary_rows(tsv) == [
            {"src": "A", "dst": "甲", "info": "note"},
            {"src": "B", "dst": "乙", "info": ""},
        ]
        txt = root / "g.txt"
        txt.write_text("A->甲 # note\n", encoding="utf-8")
        assert workbench_extra.load_glossary_rows(txt) == [
            {"src": "A", "dst": "甲", "info": "note"}
        ]
        bad = root / "bad.json"
        bad.write_text("{", encoding="utf-8")
        try:
            workbench_extra.load_glossary_rows(bad)
            raise AssertionError("invalid glossary JSON was accepted")
        except workbench_extra.GlossaryFormatError:
            pass

        class _Blk:
            def __init__(self, source, translation):
                self.source_lines = [source]
                self.translation = translation

        freq = workbench_extra.extract_frequency_rows(
            {
                "p1": [_Blk("Hero", "英雄"), _Blk("Other", "其他")],
                "p2": [_Blk("Hero", "英雄")],
            }
        )
        assert freq == [{"src": "Hero", "dst": "英雄", "info": ""}]

        project = {
            "pages": {"p1.png": [], "p2.png": []},
            "image_info": {"p1.png": {"width": 10}},
            "keep": 1,
        }
        synopsis, summaries = workbench_extra.load_story_from_project(project)
        assert synopsis == "" and summaries == {}
        count = workbench_extra.apply_story_to_project(
            project,
            ["p1.png", "p2.png"],
            "Story so far",
            {"p1.png": "Page one", "p2.png": ""},
        )
        assert count == 1 and project["keep"] == 1
        assert project["llm_compact_memory"]["text"] == "Story so far"
        assert project["image_info"]["p1.png"]["llm_visual_summary"] == "Page one"
        assert "llm_visual_summary" not in project["image_info"].get("p2.png", {})
        synopsis, summaries = workbench_extra.load_story_from_project(project)
        assert synopsis == "Story so far" and summaries == {"p1.png": "Page one"}
        workbench_extra.apply_story_to_project(project, ["p1.png", "p2.png"], "", {})
        assert "llm_compact_memory" not in project
        assert "llm_visual_summary" not in project["image_info"]["p1.png"]
        assert project["image_info"]["p1.png"]["width"] == 10

        entries, seq = workbench_extra.parse_palette_from_project(
            {"fg_palette": [[1, 2, 3], [4, 5, 6]]}
        )
        assert [e["role"] for e in entries] == ["A", "B"] and seq == 2
        assert workbench_extra.speaker_display_name("A") == "Speaker A"
        assert workbench_extra.normalize_role_input("Speaker B") == "B"
        target = {}
        workbench_extra.sync_palette_to_project(
            target, [{"rgb": [1, 2, 3], "role": "Alice", "extra": 5}], 3
        )
        assert target["fg_palette"] == [
            {"rgb": [1, 2, 3], "role": "Alice", "extra": 5}
        ]
        assert target["fg_palette_seq"] == 3
        assert workbench_extra.parse_hex_color("#112233") == [17, 34, 51]
        assert json.loads(json.dumps(target))["fg_palette_seq"] == 3
    return "translation prep: glossary/story/palette read-write helpers OK"




def main(argv: list[str] | None = None) -> int:
    if "QT_QPA_PLATFORM" not in os.environ:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        os.environ.setdefault("QT_QUICK_BACKEND", "software")
    if os.name == "nt":
        os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out-dir",
        default=str(Path("tmp") / "qml_spike"),
        help="Where to write rendered PNGs",
    )
    args = parser.parse_args(argv)

    from .app import create_qml_app
    from utils.config import pcfg

    ctx = create_qml_app(["--lang", "zh_CN"], persist=False)
    for banned in ("qtpy", "PyQt6", "PySide6.QtWidgets"):
        if not _require(
            banned not in sys.modules,
            f"QML process must not import {banned}",
        ):
            return 1
    live_modules = [
        name
        for name in sys.modules
        if name == "modules" or name.startswith("modules.")
    ]
    if not _require(
        not live_modules,
        f"QML process imported live module code: {live_modules[:5]}",
    ):
        return 1
    window = ctx.window
    if window is None:
        print("no QML window root object", file=sys.stderr)
        return 1
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if not _require(
        ctx.project is not None
        and ctx.typesetting is not None
        and ctx.fonts is not None
        and ctx.app_settings is not None
        and ctx.workbench is not None
        and ctx.models is not None
        and ctx.pipeline is not None
        and ctx.llm is not None
        and ctx.shortcuts is not None
        and ctx.quick_menus is not None,
        "one or more page controllers were not created",
    ):
        return 1

    # ── Controller -> pcfg wiring (persist disabled) ───────────────
    old_fit = pcfg.open_image_fit_window
    ctx.controller.setFitWindow(not old_fit)
    assert pcfg.open_image_fit_window == (not old_fit)
    ctx.controller.setFitWindow(old_fit)

    old_undo = pcfg.undo_steps_limit
    ctx.controller.setUndoStepsLimit(42)
    assert pcfg.undo_steps_limit == 42
    ctx.controller.setUndoStepsLimit(old_undo)

    old_format = pcfg.imgsave_ext
    old_auto = pcfg.imgsave_auto_format
    ctx.project.setImgsaveFormat(1)
    assert pcfg.imgsave_ext == ".jpg"
    ctx.project.setImgsaveAutoFormat(True)
    assert pcfg.imgsave_auto_format is True
    ctx.project.setImgsaveAutoFormat(old_auto)
    desired_format = old_format.replace(".", "").upper()
    fmt_index = {"PNG": 0, "JPG": 1, "WEBP": 2, "JXL": 3}.get(desired_format, 0)
    ctx.project.setImgsaveFormat(fmt_index)

    old_max_font = pcfg.max_font_size
    ctx.typesetting.setMaxFontSize(321)
    assert pcfg.max_font_size == 321
    ctx.typesetting.setMaxFontSize(old_max_font)

    old_threshold = pcfg.workbench_merge_oversize_ratio
    ctx.workbench.setMergeOversizePercent(70)
    assert abs(pcfg.workbench_merge_oversize_ratio - 0.70) < 1e-6
    ctx.workbench.setMergeOversizePercent(int(round(old_threshold * 100)))

    old_ps = pcfg.drawpanel.photoshop_path
    ctx.app_settings.setPhotoshopPath("/tmp/photoshop.exe")
    assert pcfg.drawpanel.photoshop_path == "/tmp/photoshop.exe"
    ctx.app_settings.setPhotoshopPath(old_ps)

    old_load = pcfg.module.load_model_on_demand
    ctx.models.setLoadModelOnDemand(not old_load)
    assert pcfg.module.load_model_on_demand == (not old_load)
    ctx.models.setLoadModelOnDemand(old_load)

    detect_state = ctx.pipeline._stages["textdetector"]
    original_detect = pcfg.module.textdetector
    original_detect_index = detect_state.module_index
    if detect_state.keys:
        target_index = 0 if original_detect_index != 0 else 1
        if target_index < len(detect_state.keys):
            ctx.pipeline.setModule("textdetector", target_index)
            assert pcfg.module.textdetector == detect_state.keys[target_index]
            ctx.pipeline.setModule("textdetector", original_detect_index)
            assert pcfg.module.textdetector == original_detect

    old_raw = pcfg.module.model_profiles
    old_default = pcfg.module.default_profile
    profile_name = ctx.llm.profileModel.rows()[0]["name"]
    vision_before = ctx.llm.profileModel.rows()[0]["visionSupport"]
    ctx.llm.toggleVision(profile_name)
    assert pcfg.module.model_profiles != old_raw
    ctx.llm.toggleVision(profile_name)
    pcfg.module.model_profiles = old_raw
    pcfg.module.default_profile = old_default

    old_shortcuts = dict(pcfg.shortcuts or {})
    ctx.shortcuts.clearAction("prev_page")
    assert pcfg.shortcuts["prev_page"] == []
    ctx.shortcuts.resetAction("prev_page")
    assert "A" in ctx.shortcuts._get_keys("prev_page")
    pcfg.shortcuts = old_shortcuts
    ctx.shortcuts._rebuild()

    old_menus = list(pcfg.pie_menus or [])
    ctx.quick_menus.setStyleIndex(1)
    assert pcfg.pie_menus[0]["layout"] == "list"
    ctx.quick_menus.setStyleIndex(0)
    ctx.quick_menus.setDirectionIndex(1)
    assert pcfg.pie_menus[0]["direction"] == "left"
    ctx.quick_menus.setDirectionIndex(0)
    pcfg.pie_menus = old_menus

    # ── Settings actions: host boundaries & non-network state flows ──
    results = []
    for section in (
        _section_models,
        _section_pipeline,
        _section_llm,
        _section_app,
        _section_typesetting,
        _section_quick_menus,
        _section_translation_prep,
    ):
        try:
            results.append(section(ctx))
        except AssertionError as exc:
            print(f"{section.__name__} failed: {exc}", file=sys.stderr)
            return 1

    # ── Controller -> QML binding checks ───────────────────────────
    sub_row = window.findChild(QObject, "fitWindowPageSwitchRow")
    if sub_row is None:
        print("fitWindowPageSwitchRow not found", file=sys.stderr)
        return 1
    ctx.controller.setFitWindow(True)
    _wait(100)
    if not bool(sub_row.property("visible")):
        print("sub-option row did not become visible", file=sys.stderr)
        return 1
    ctx.controller.setFitWindow(False)
    _wait(100)
    if bool(sub_row.property("visible")):
        print("sub-option row did not hide", file=sys.stderr)
        return 1

    # Project quality editability follows the output format / auto-format.
    quality = window.findChild(QObject, "qualityField")
    if quality is None:
        print("qualityField not found", file=sys.stderr)
        return 1
    ctx.project.setImgsaveAutoFormat(False)
    ctx.project.setImgsaveFormat(0)
    _wait(80)
    if bool(quality.property("enabled")):
        print("quality field should be disabled for PNG", file=sys.stderr)
        return 1
    ctx.project.setImgsaveFormat(1)
    _wait(80)
    if not bool(quality.property("enabled")):
        print("quality field should be enabled for JPG", file=sys.stderr)
        return 1
    ctx.project.setImgsaveFormat(fmt_index)
    ctx.project.setImgsaveAutoFormat(old_auto)

    # ── Theme rendering ─────────────────────────────────────────────
    # Animations do not tick when the window is driven by a bare QEventLoop
    # without a continuous frame loop, so turn them off for deterministic
    # theme assertions / screenshots and restore afterwards.
    old_anim_mode = ctx.controller.animationMode
    ctx.controller.setAnimationMode(3)
    _wait(120)

    for label, family, dark in (
        ("antheia-light", 0, False),
        ("antheia-dark", 0, True),
        ("eva-light", 1, False),
        ("eva-dark", 1, True),
    ):
        ctx.controller.setThemeFamily(family)
        ctx.controller.setDarkMode(dark)
        _wait(250)
        image = window.grabWindow()
        if image.isNull():
            print(f"{label}: grabWindow returned null", file=sys.stderr)
            return 1
        target = out_dir / f"{label}.png"
        if not image.save(str(target)):
            print(f"{label}: failed to save {target}", file=sys.stderr)
            return 1
        # The sidebar occupies the left column; check the rendered corner color.
        corner = image.pixelColor(4, image.height() - 4).name()
        expected = ctx.theme.bgSidebar.name()
        if corner != expected:
            print(f"{label}: sidebar color {corner} != {expected}", file=sys.stderr)
            return 1
        results.append(f"{label}: {image.width()}x{image.height()} sidebar={corner}")

    # ── Render every page in light and dark and ensure it is visible ──
    for key, object_name in PAGES:
        window.setProperty("currentPage", key)
        _wait(120)
        page_obj = window.findChild(QObject, object_name)
        if page_obj is None:
            print(f"page {key}: {object_name} not found", file=sys.stderr)
            return 1
        if not bool(page_obj.property("visible")):
            print(f"page {key}: {object_name} is not visible", file=sys.stderr)
            return 1
        for theme_label, family, dark in (
            ("light", 0, False),
            ("dark", 0, True),
        ):
            ctx.controller.setThemeFamily(family)
            ctx.controller.setDarkMode(dark)
            _wait(120)
            image = window.grabWindow()
            if image.isNull():
                print(f"page {key} ({theme_label}): grabWindow returned null", file=sys.stderr)
                return 1
            target = out_dir / f"page-{key}-{theme_label}.png"
            if not image.save(str(target)):
                print(f"page {key}: failed to save {target}", file=sys.stderr)
                return 1
        results.append(f"page {key}: rendered light+dark")

    ctx.controller.setAnimationMode(old_anim_mode)
    ctx.controller.setThemeFamily(0)
    ctx.controller.setDarkMode(False)

    if ctx.warnings:
        print("QML warnings:\n" + "\n".join(ctx.warnings), file=sys.stderr)
        return 1
    print("\n".join(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
