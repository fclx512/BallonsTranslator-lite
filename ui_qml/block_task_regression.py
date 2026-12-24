"""Selected-block pipeline regression (QML context/pie menu → worker → undo).

Run from the repo root:

    QT_QPA_PLATFORM=windows ../BallonsTranslator-lite-qml-env/Scripts/python.exe \
        -m ui_qml.block_task_regression
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.test_config_sandbox import install_config_sandbox

install_config_sandbox()

os.environ.setdefault("QT_QPA_PLATFORM", "windows")

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

from utils.config import pcfg  # noqa: E402

from .main_window_controller import MainWindowController  # noqa: E402
from .pipeline_bridge import PipelineBridge, PipelineJob  # noqa: E402
from .theme_bridge import ThemeBridge  # noqa: E402

CHECKS: list[tuple[str, bool]] = []


def _check(name: str, ok: bool, detail: str = "") -> None:
    CHECKS.append((name, bool(ok)))
    print(f"{'PASS' if ok else 'FAIL'} {name}{(': ' + detail) if detail else ''}")


def _wait(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def _wait_until(predicate, timeout_ms: int = 60000) -> bool:
    deadline = time.monotonic() + timeout_ms / 1000.0
    while not predicate():
        if time.monotonic() >= deadline:
            return False
        _wait(40)
    return True


def _make_project(root: Path) -> Path:
    project = root / "block_task_proj"
    (project / "mask").mkdir(parents=True)
    (project / "inpainted").mkdir(parents=True)
    Image.fromarray(np.full((60, 80, 3), 200, dtype=np.uint8)).save(
        project / "p1.png"
    )
    mask = np.zeros((60, 80), dtype=np.uint8)
    mask[15:35, 20:50] = 255
    Image.fromarray(mask, mode="L").save(project / "mask" / "p1.png")
    payload = {
        "directory": str(project),
        "current_img": "p1.png",
        "pages": {
            "p1.png": [
                {
                    "xyxy": [10, 10, 60, 40],
                    "text": ["源文本"],
                    "translation": "旧译文",
                    "rich_text": "<p>旧富文本</p>",
                    "angle": 0,
                    "lines": [[[10, 10], [60, 10], [60, 40], [10, 40]]],
                    "src_is_vertical": False,
                    "fontformat": {
                        "font_family": "Microsoft YaHei UI",
                        "font_size": 24.0,
                    },
                }
            ]
        },
        "image_info": {"p1.png": {"finish_code": 0}},
        "base_styles": [],
    }
    (project / f"imgtrans_{project.name}.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )
    return project


def main() -> int:
    app = QGuiApplication.instance() or QGuiApplication([])
    root = Path(tempfile.mkdtemp(prefix="bt_block_regression_"))
    try:
        project = _make_project(root)
        pcfg.module.ocr = "none_ocr"
        pcfg.module.translator = "None"
        pcfg.module.inpainter = "none"
        pcfg.drawpanel.rectool_method = 2  # existing mask
        pcfg.drawpanel.rectool_dilate_ksize = 0

        controller = MainWindowController(ThemeBridge(), persist=False)
        loaded = controller.loadProject(str(project))
        _wait(120)
        controller.setTextEditMode(True)
        controller.selectPage(0)
        controller.selectBlockOnly(0)
        blk = controller.current_blocks()[0]
        target = project / "inpainted" / "p1.png"

        # 1. Combined OCR + translate + inpaint (mode 2) in one undo step.
        started = bool(controller._start_block_task(2))
        finished = started and _wait_until(lambda: controller._pending_block_task is None)
        blk = controller.current_blocks()[0]
        combined_ok = (
            loaded
            and finished
            and blk.rich_text == ""
            and target.is_file()
            and controller.maskPixelValue(25, 25) == 255
        )
        _check(
            "block task ocr+translate+inpaint runs worker and applies text/layer",
            combined_ok,
            f"started={started} finished={finished} rich={blk.rich_text!r} "
            f"file={target.is_file()} status={controller.statusMessage!r}",
        )
        controller.undo()
        blk_undo = controller.current_blocks()[0]
        undo_ok = blk_undo.rich_text == "<p>旧富文本</p>" and not target.exists()
        controller.redo()
        redo_ok = controller.current_blocks()[0].rich_text == "" and target.is_file()
        _check(
            "block task combined undo/redo restores text and inpaint layer together",
            undo_ok and redo_ok,
            f"undo={undo_ok} redo={redo_ok}",
        )

        # 2. Inpaint-only (mode 3) leaves text/rich text untouched.
        if target.exists():
            target.unlink()
        controller.loadProject(str(project))
        _wait(120)
        controller.setTextEditMode(True)
        controller.selectPage(0)
        controller.selectBlockOnly(0)
        blk = controller.current_blocks()[0]
        blk.rich_text = "<p>保留</p>"
        blk.translation = "保留译文"
        before_text = (blk.translation, blk.rich_text, list(blk.source_lines))
        started3 = bool(controller._start_block_task(3))
        finished3 = started3 and _wait_until(lambda: controller._pending_block_task is None)
        blk3 = controller.current_blocks()[0]
        inpaint_only_ok = (
            finished3
            and target.is_file()
            and (blk3.translation, blk3.rich_text, list(blk3.source_lines))
            == before_text
        )
        _check(
            "block task inpaint-only keeps text fields and writes layer",
            inpaint_only_ok,
            f"started={started3} finished={finished3} file={target.is_file()} "
            f"status={controller.statusMessage!r}",
        )
        controller.undo()
        _check(
            "block task inpaint-only undo removes written layer",
            not target.exists(),
            f"exists={target.exists()}",
        )

        # 3. Stale result is rejected when the selected block is edited mid-task.
        if target.exists():
            target.unlink()
        controller.loadProject(str(project))
        _wait(120)
        controller.setTextEditMode(True)
        controller.selectPage(0)
        controller.selectBlockOnly(0)
        started_stale = bool(controller._start_block_task(3))
        controller.current_blocks()[0].translation = "运行中修改"
        stale_finished = started_stale and _wait_until(
            lambda: controller._pending_block_task is None
        )
        _check(
            "block task rejects stale result after concurrent edit",
            stale_finished and not target.exists(),
            f"started={started_stale} finished={stale_finished} file={target.exists()}",
        )

        # 4. Bridge + worker payload contract for source/translation results.
        import base64
        import io

        patch_image = Image.new("RGBA", (10, 10), (255, 0, 0, 255))
        image_buffer = io.BytesIO()
        patch_image.save(image_buffer, format="PNG")
        patch_b64 = base64.b64encode(image_buffer.getvalue()).decode("ascii")
        summary: dict = {}
        bridge = PipelineBridge(controller, repo_root=ROOT)
        bridge.finished.connect(lambda data: summary.update(data if isinstance(data, dict) else {}))
        failed: list[str] = []
        bridge.failed.connect(lambda message: failed.append(str(message)))
        job = PipelineJob(
            project_dir=str(project),
            config_data={},
            project_json=str(project / f"imgtrans_{project.name}.json"),
            task_mode="block",
            payload={
                "mode": 1,
                "page": "p1.png",
                "request_id": 42,
                "blocks": [
                    {
                        "id": 7,
                        "block": {
                            "xyxy": [10, 10, 60, 40],
                            "lines": [[[10, 10], [60, 10], [60, 40], [10, 40]]],
                            "text": ["源"],
                            "translation": "旧",
                        },
                    }
                ],
                "selected_ids": [7],
                "fake_block_task": {
                    "request_id": 42,
                    "page": "p1.png",
                    "mode": 1,
                    "blocks": [
                        {
                            "id": 7,
                            "source_lines": ["新原文"],
                            "translation": "新译文",
                            "clear_rich_text": True,
                        }
                    ],
                    "inpaint_patches": [
                        {
                            "id": 7,
                            "rect": [10, 10, 20, 20],
                            "image_png_b64": patch_b64,
                            "mask_png_b64": patch_b64,
                        }
                    ],
                },
            },
        )
        bridge.start(job)
        done = _wait_until(lambda: bool(summary) or bool(failed), timeout_ms=60000)
        result_ok = (
            done
            and not failed
            and summary.get("request_id") == 42
            and summary.get("blocks", [{}])[0].get("source_lines") == ["新原文"]
            and summary.get("blocks", [{}])[0].get("translation") == "新译文"
            and summary.get("inpaint_patches", [{}])[0].get("rect") == [10, 10, 20, 20]
        )
        _check(
            "block task bridge/worker payload contract round-trips",
            result_ok,
            f"done={done} failed={failed} summary={summary}",
        )
    finally:
        shutil.rmtree(root, ignore_errors=True)

    failed_checks = [name for name, ok in CHECKS if not ok]
    if failed_checks:
        print(f"FAILED: {len(failed_checks)} checks: {failed_checks}", file=sys.stderr)
        return 1
    print(f"block_task_regression: {len(CHECKS)}/{len(CHECKS)} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
