"""نقطة دخول Python على أندرويد: بيستدعيها MainActivity (Chaquopy)."""
import os
import sys

_handle = None


def start(src_dir: str, data_dir: str, llama_server: str) -> str:
    """src_dir: مجلد كود Ryn (منسوخ من assets). بيرجّع عنوان السيرفر المحلي."""
    global _handle
    if src_dir not in sys.path:
        sys.path.insert(0, src_dir)
    os.chdir(src_dir)
    import ryn_app
    _handle = ryn_app.start(data_dir, llama_server=llama_server)
    return _handle.url


def stop() -> None:
    global _handle
    if _handle is not None:
        _handle.stop()
        _handle = None
