"""On-demand, project-local sound cues for saved HyperFrames compositions."""
from __future__ import annotations

import html
from html.parser import HTMLParser
import json
import math
from pathlib import Path
import re
import shutil
import uuid

from fayaaeditor.projects import store


def catalog(category=None):
    directory = store.ROOT / "assets/audio/sfx"
    value = json.loads((directory / "catalog.json").read_text())
    if value.get("version") != 1 or not isinstance(value.get("sounds"), list):
        raise ValueError("Unsupported SFX catalog")
    sounds = value["sounds"]
    seen = set()
    for sound in sounds:
        identifier = sound.get("id", "")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", identifier) or identifier in seen:
            raise ValueError("Invalid or duplicate SFX ID")
        seen.add(identifier)
        filename = Path(sound["file"])
        source = (directory / filename).resolve()
        if filename.is_absolute() or ".." in filename.parts or not source.is_relative_to(directory.resolve()):
            raise ValueError("SFX file escapes catalog directory")
        duration = sound.get("duration")
        if type(duration) not in (int, float) or not math.isfinite(duration) or duration <= 0:
            raise ValueError("SFX duration must be finite and positive")
        if not source.is_file():
            raise ValueError(f"SFX file is missing: {identifier}")
    return [sound for sound in sounds if category is None or sound["category"] == category]


class Composition(HTMLParser):
    def __init__(self, text):
        super().__init__(convert_charrefs=False)
        self.text = text
        self.offsets = [0]
        for line in text.splitlines(keepends=True):
            self.offsets.append(self.offsets[-1] + len(line))
        self.stack = []
        self.root = None
        self.ids = {}
        self.body_end = None
        self.feed(text)

    def position(self):
        line, column = self.getpos()
        return self.offsets[line - 1] + column

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        inside = any(item[1] for item in self.stack)
        inert = any(item[0] == "template" for item in self.stack)
        if "data-composition-id" in attrs and not inside and not inert:
            if self.root is not None:
                raise ValueError("SFX requires one root composition")
            self.root = (attrs, self.position() + len(self.get_starttag_text()))
            inside = True
        if attrs.get("id") and not inert:
            self.ids.setdefault(attrs["id"], []).append(inside)
        if tag not in {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}:
            self.stack.append((tag, inside))

    def handle_endtag(self, tag):
        if tag == "body":
            self.body_end = self.position()
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                del self.stack[index:]
                break

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)


def _copy(directory, sound):
    source = (store.ROOT / "assets/audio/sfx" / sound["file"]).resolve()
    digest = store.sha256_file(str(source))
    relative = Path("assets/sfx") / f"{sound['id']}-{digest[:16]}{source.suffix}"
    destination = store.local(directory, str(relative))
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        if store.sha256_file(str(destination)) != digest:
            raise ValueError(f"Existing SFX asset differs: {destination}")
    else:
        with destination.open("xb") as output, source.open("rb") as input_file:
            shutil.copyfileobj(input_file, output)
    provenance = store.local(directory, str(relative) + ".json")
    metadata = {**sound, "file": destination.name, "sha256": digest}
    if provenance.exists():
        if json.loads(provenance.read_text()) != metadata:
            raise ValueError(f"Existing SFX provenance differs: {provenance}")
    else:
        store.save(provenance, metadata)
    return {**sound, "src": relative.as_posix()}


def _directory(project):
    from fayaaeditor.cli import composition

    directory = composition(project, store.load(project))
    if not (directory / "index.html").is_file():
        raise ValueError("Saved composition is missing")
    return directory


def add(project, identifier, at, volume=1, target=None):
    if not math.isfinite(at) or at < 0:
        raise ValueError("SFX start must be finite and nonnegative")
    if not math.isfinite(volume) or not 0 <= volume <= 1:
        raise ValueError("SFX volume must be finite and between 0 and 1")
    sound = next((item for item in catalog() if item["id"] == identifier), None)
    if sound is None:
        raise ValueError(f"Unknown SFX ID: {identifier}")
    project = store.resolve(project, workspace=store.ROOT)
    with store.locked(project):
        directory = _directory(project)
        index = store.local(directory, "index.html")
        text = index.read_bytes().decode("utf-8")
        document = Composition(text)
        if document.root is None:
            raise ValueError("Saved HTML has no root composition")
        root, insertion = document.root
        try:
            duration = float(root["data-duration"])
        except (KeyError, ValueError):
            raise ValueError("Root composition requires a numeric data-duration") from None
        if not math.isfinite(duration) or duration <= 0 or at + sound["duration"] > duration + 1e-9:
            raise ValueError("SFX cue must fit within the root timeline")
        marker = ""
        if target is not None:
            if sound["category"] != "marker":
                raise ValueError("--target is only supported for marker sounds")
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", target) or document.ids.get(target) != [True]:
                raise ValueError("Marker target must be a unique simple element ID inside the root")
            key = re.escape(root["data-composition-id"])
            registration = (
                rf"__timelines\s*(?:\.\s*{key}|\[\s*['\"]{key}['\"]\s*\])\s*="
                rf"|__timelines\s*=\s*\{{[^}}]*?(?:['\"]{key}['\"]|{key})\s*:"
            )
            if (document.body_end is None or "gsap.timeline" not in text
                    or not re.search(registration, text[:document.body_end])):
                raise ValueError("Marker pairing requires an existing registered GSAP root timeline")
            if f'data-sfx-target="{target}"' in text:
                raise ValueError("Marker target already has a paired effect")
            # HyperFrames 0.8.35 inline-highlight: scale a text target's ::after.
            timeline = json.dumps(root["data-composition-id"]).replace("<", "\\u003c")
            marker = f"""
<style data-sfx-target="{target}">
#{target}{{--hf-highlight-scale:0;isolation:isolate}}
#{target}::after{{content:'';position:absolute;left:-.08em;right:-.08em;bottom:.05em;height:.62em;background:#fff06a;transform:scaleX(var(--hf-highlight-scale));transform-origin:left center;z-index:-1;pointer-events:none}}
#{target}:dir(rtl)::after{{transform-origin:right center}}
</style>
<script>document.fonts.ready.then(function () {{
const target = document.getElementById({json.dumps(target)});
if (getComputedStyle(target).position === "static") target.style.position = "relative";
window.__timelines[{timeline}].fromTo(target,
{{"--hf-highlight-scale":0}},{{"--hf-highlight-scale":1,duration:{sound["duration"]},ease:"none"}},{at});
}});</script>
"""
        meta_path = store.local(directory, "meta.json")
        meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
        meta.setdefault("audio", {}).update(requested=True, sfx=True)
        production = meta.setdefault("production", {})
        if production.get("audio") in (None, "none"):
            production["audio"] = "sfx"
        elif production["audio"] == "music":
            production["audio"] = "music+sfx"
        relocated = not directory.is_relative_to(store.output_dir(project))
        if directory.is_relative_to(store.work_dir(project)):
            relocated = False
        if relocated:
            from fayaaeditor.review.apply_proposal import _rebase_external_references

            saved = directory
            directory = store.next_output_dir(project, "motion")
            # Keep dependencies and saved assets intact; the original remains authoritative until success.
            excluded = {directory}
            if saved == project:
                excluded.update({project / "project.json", project / ".tiktok"})

            def ignore(folder, names):
                return [name for name in names if Path(folder) / name in excluded]

            shutil.copytree(saved, directory, ignore=ignore)
            _rebase_external_references(str(saved), str(directory))
            index = store.local(directory, "index.html")
            meta_path = store.local(directory, "meta.json")
            text = index.read_bytes().decode("utf-8")
            document = Composition(text)
            _, insertion = document.root
        cue = _copy(directory, sound)
        cue_id = f"sfx-{uuid.uuid4().hex}"
        while cue_id in document.ids:
            cue_id = f"sfx-{uuid.uuid4().hex}"
        tag = (f'\n<audio id="{cue_id}" class="clip" src="{html.escape(cue["src"], quote=True)}" '
               f'data-start="{at}" data-duration="{sound["duration"]}" data-volume="{volume}"></audio>\n')
        if marker:
            text = text[:document.body_end] + marker + text[document.body_end:]
        text = text[:insertion] + tag + text[insertion:]
        backup = store.next_output_dir(project, "sfx")
        backup.mkdir()
        shutil.copyfile(index, backup / "index.html")
        if meta_path.exists():
            shutil.copyfile(meta_path, backup / "meta.json")
        store.save(backup / "restore.json", {"composition": str(directory.relative_to(project))})
        temporary = directory / f".sfx-{uuid.uuid4().hex}.html"
        try:
            temporary.write_bytes(text.encode("utf-8"))
            store.save(meta_path, meta)
            temporary.replace(index)
        finally:
            temporary.unlink(missing_ok=True)
        if relocated:
            data = store.load(project)
            data["composition"] = str(directory.relative_to(project))
            store.save(project / "project.json", data)
        return {**cue, "cue_id": cue_id, "at": at, "volume": volume,
                "target": target, "composition": str(index), "backup": str(backup)}


def command(args):
    if args.sfx_command == "list":
        result = catalog(args.category)
    else:
        result = add(args.project, args.id, args.at, args.volume, args.target)
    print(json.dumps(result, ensure_ascii=False, indent=2))
