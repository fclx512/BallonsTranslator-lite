"""本仓库 ONNX Runtime 会话的统一创建口（LG 模型栈与 PP-OCRv6 共用口径）。

集中两件容易写错的事：

- **CUDA 运行时 DLL 搜索路径**：``onnxruntime-gpu`` 的 CUDA EP 在 Windows 上
  动态链接 ``cublasLt64_12.dll`` / cuDNN 9，这些由 PyTorch 的 ``torch/lib``
  提供；不先 ``os.add_dll_directory``，CUDA EP 会静默退回 CPU。
- **ExecutionProvider 选择**：``device == "cuda"`` 且机器确有
  ``CUDAExecutionProvider`` 才启用 GPU（``cudnn_conv_algo_search=EXHAUSTIVE``，
  否则卷积走慢速通用实现），其余情况一律 CPU；任何非 cuda 设备（xpu/mps/
  directml）也按 CPU 处理，保证不崩。
"""

import os
import os.path as osp
from collections import OrderedDict

from .logger import logger as LOGGER

_DLL_DIR_HANDLE = None


def add_cuda_dll_paths() -> None:
    """把 PyTorch 自带的 CUDA/cuDNN DLL 目录加入进程搜索路径（幂等）。"""
    global _DLL_DIR_HANDLE
    if _DLL_DIR_HANDLE is not None:
        return
    try:
        import torch
    except ImportError:
        return
    lib_dir = osp.join(osp.dirname(torch.__file__), "lib")
    if osp.isdir(lib_dir):
        _DLL_DIR_HANDLE = os.add_dll_directory(lib_dir)


def cuda_provider_available() -> bool:
    try:
        import onnxruntime as ort

        return "CUDAExecutionProvider" in ort.get_available_providers()
    except Exception:
        return False


def create_session(
    model_path: str,
    device: str = "cpu",
    intra_op_threads: int = 4,
    cuda_options: dict = None,
):
    """按设备建 ONNX Runtime 会话并返回 ``InferenceSession``。"""
    import onnxruntime as ort

    use_gpu = device == "cuda"
    if use_gpu and not cuda_provider_available():
        LOGGER.warning(
            "CUDA device selected but onnxruntime CUDA provider is unavailable; "
            "falling back to CPU for %s",
            model_path,
        )
        use_gpu = False
    if use_gpu:
        add_cuda_dll_paths()

    options = ort.SessionOptions()
    options.intra_op_num_threads = max(1, int(intra_op_threads))
    options.inter_op_num_threads = 1
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    options.add_session_config_entry("session.set_denormal_as_zero", "1")

    if use_gpu:
        gpu_options = {"cudnn_conv_algo_search": "EXHAUSTIVE"}
        if cuda_options:
            gpu_options.update(cuda_options)
        providers = [
            ("CUDAExecutionProvider", gpu_options),
            "CPUExecutionProvider",
        ]
    else:
        providers = ["CPUExecutionProvider"]

    return ort.InferenceSession(str(model_path), sess_options=options, providers=providers)
