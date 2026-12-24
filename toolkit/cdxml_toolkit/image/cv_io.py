"""Read and write image files with OpenCV on any path.

``cv2.imread`` and ``cv2.imwrite`` take the path through the system's narrow character API, so on Windows
a path that holds a character the active code page does not have (Chinese, Japanese, an accent) is not
found and not written, and both say so only by returning nothing. The bytes go through Python here, which
has no such limit.

``engines/worker.py`` runs in an engine's own environment and imports nothing from this package, so it
carries the same two functions itself.
"""

from __future__ import annotations

import os
from typing import Any


def read_image(path: str, flags: Any = None) -> Any:
    """The image at ``path``, or None when it is no image, as ``cv2.imread`` returns it."""
    import cv2
    import numpy as np

    try:
        data = np.fromfile(path, dtype=np.uint8)
    except OSError:
        return None
    if data.size == 0:
        return None
    return cv2.imdecode(data, cv2.IMREAD_COLOR if flags is None else flags)


def write_image(path: str, image: Any) -> None:
    """Write ``image`` to ``path``, making its folder. ValueError when it cannot be encoded or written."""
    import cv2

    suffix = os.path.splitext(str(path))[1] or '.png'
    try:
        ok, buffer = cv2.imencode(suffix, image)
    except cv2.error as exc:  # an empty or malformed array
        raise ValueError(f'the image could not be encoded as {suffix}: {path} ({exc})') from exc
    if not ok:
        raise ValueError(f'the image could not be encoded as {suffix}: {path}')
    folder = os.path.dirname(str(path))
    if folder:
        os.makedirs(folder, exist_ok=True)
    try:
        buffer.tofile(str(path))
    except OSError as exc:
        raise ValueError(f'the image could not be written: {path} ({exc})') from exc
