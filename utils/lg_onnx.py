"""ONNX Runtime helpers shared by the neavo LG vision models.

The three models run on CPU through ONNX Runtime; the vendored weights are
dynamic-shape FP32 graphs.  Sessions are created per owning module so
``unload_model`` releases them with the module instance.
"""

from __future__ import annotations

import os

_VISION_THREADS = 4


def create_session(model_path: str):
    """Create a CPU ONNX Runtime session with the model cards' settings."""
    try:
        import onnxruntime as ort
    except ImportError as error:  # pragma: no cover - dependency guard
        raise ImportError("LG vision models require onnxruntime.") from error
    if not os.path.isfile(model_path):
        raise FileNotFoundError(model_path)
    options = ort.SessionOptions()
    options.intra_op_num_threads = _VISION_THREADS
    options.inter_op_num_threads = 1
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    options.add_session_config_entry("session.set_denormal_as_zero", "1")
    return ort.InferenceSession(
        model_path, sess_options=options, providers=["CPUExecutionProvider"]
    )

