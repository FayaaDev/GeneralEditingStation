"""Output-owned timing caches, with read-only fallback to legacy voice siblings."""

from __future__ import annotations

import json
import os
import hashlib
from pathlib import Path
from typing import Dict, Optional

from . import schema
from fayaaeditor.projects.store import work_dir

SUFFIX = ".word-timings.json"


def timing_path_for(voice_path: str) -> str:
    voice = Path(voice_path).resolve()
    destination = work_dir(voice.parent)
    if (destination.parent / "project.json").is_file():
        source = voice.relative_to(destination.parent).as_posix()
        key = hashlib.sha256(source.encode()).hexdigest()[:16]
        return str(destination / (key + "-" + voice.stem + SUFFIX))
    return str(destination / (voice.stem + SUFFIX))


def exists(voice_path: str) -> bool:
    return any(os.path.isfile(path) for path in
               (timing_path_for(voice_path), os.path.splitext(voice_path)[0] + SUFFIX))


def load(path: str) -> Dict:
    with open(path, "r", encoding="utf-8") as fh:
        return schema.validate(json.load(fh))


def load_cached(voice_path: str) -> Optional[Dict]:
    path = timing_path_for(voice_path)
    if not os.path.isfile(path):
        path = os.path.splitext(voice_path)[0] + SUFFIX
        if not os.path.isfile(path):
            return None
    return load(path)


def write(path: str, doc: Dict, overwrite: bool = False) -> str:
    schema.validate(doc)
    if os.path.exists(path) and not overwrite:
        raise FileExistsError("timing cache already exists: %s" % path)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    return path


def write_for_voice(voice_path: str, doc: Dict, overwrite: bool = False) -> str:
    return write(timing_path_for(voice_path), doc, overwrite=overwrite)
