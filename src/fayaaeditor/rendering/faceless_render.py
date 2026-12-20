"""Deterministic image/narration composition builder; rendering stays behind production gates."""

from __future__ import annotations

import hashlib
import html
import json
import os
from pathlib import Path
import re
import tempfile

from fayaaeditor.rendering import faceless, trace

OWNER = "fayaaeditor/faceless-render-v1"
MANIFEST = "faceless-build.json"
TEMPLATE = Path(__file__).resolve().parents[3] / "templates" / "neutral"
MANFATH_ASSETS = Path(os.environ.get("MANFATH_ASSET_DIR") or TEMPLATE.parents[1] / "assets" / "manfath")
BRAND_ASSETS = {
    "assets/fonts/Arsenica-Arabic-Antiqua-Demibold.ttf": "fonts/Arsenica-Arabic-Antiqua-Demibold.ttf",
    "assets/fonts/thmanyahsans-Bold.woff2": "fonts/thmanyahsans-Bold.woff2",
    "assets/brand/manfath-logo.png": "logos/manfath-logo.png",
}
SUPPORT = ("lib/type-scale.json", *BRAND_ASSETS)
OUTPUTS = ("index.html", "meta.json", "package.json", "hyperframes.json",
            "BRIEF.md", "DESIGN.md", "storyboard.md", "sources.md") + SUPPORT
LEGACY_OUTPUTS = set(OUTPUTS) - set(BRAND_ASSETS) | {
    "assets/fonts/Alexandria-arabic.woff2", "assets/fonts/Alexandria-latin.woff2",
    "assets/fonts/OFL-Alexandria.txt",
}


def _json(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2,
                       allow_nan=False) + "\n").encode("utf-8")


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _write(path, data):
    # Replace the directory entry, never mutate another file through a hardlink.
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".faceless-", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _path(root, name):
    """Reject traversal and symlinked outputs, including symlinked parents."""
    path = Path(name)
    if path.is_absolute() or not path.parts or any(p in (".", "..") for p in path.parts):
        raise faceless.FacelessError("unsafe project path: %s" % name)
    target = root / path
    for parent in (target,) + tuple(target.parents):
        if parent == root:
            break
        if parent.is_symlink():
            raise faceless.FacelessError("symlinked project path: %s" % name)
    if not target.resolve().is_relative_to(root):
        raise faceless.FacelessError("path escapes project: %s" % name)
    return target


def _inputs(root):
    plan = faceless.load_plan(root, require_shots=True)
    media = {}
    for item in [plan["audio"], *plan["images"], *([plan["transcript"]] if plan.get("transcript") else [])]:
        path = _path(root, item["src"])
        digest = _sha(path.read_bytes())
        if digest != item["sha256"]:
            raise faceless.FacelessError("source hash mismatch: %s; deliberately update the plan before rebuilding" % item["src"])
        media[item["src"]] = digest
    # Include raw plan bytes: even a source record edit must invalidate the build.
    try:
        branding = {name: _sha((MANFATH_ASSETS / src).read_bytes()) for name, src in BRAND_ASSETS.items()}
    except OSError as exc:
        raise faceless.FacelessError("ManFath assets missing: install the official fonts/logo under assets/manfath "
                                    "or set MANFATH_ASSET_DIR; see FACELESS_WORKFLOW.md") from exc
    digest = _sha(_json({"plan": _sha(_path(root, "shot-plan.json").read_bytes()), "media": media,
                        "manfath": branding}))
    return plan, digest


def _existing(root):
    path = _path(root, MANIFEST)
    if not path.exists():
        return None
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
        if manifest.get("owner") != OWNER or manifest.get("schema_version") != 1:
            raise ValueError("unrecognized owner")
        if set(manifest["outputs"]) not in (set(OUTPUTS), LEGACY_OUTPUTS):
            raise ValueError("unexpected generated file list")
        for name, digest in manifest["outputs"].items():
            if _sha(_path(root, name).read_bytes()) != digest:
                raise ValueError("generated file was edited: %s" % name)
        if not isinstance(manifest["version"], int) or manifest["version"] < 1:
            raise ValueError("invalid build version")
        return manifest
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        raise faceless.FacelessError("cannot reuse owned build: %s" % exc) from exc


def validate_current(project):
    """Raise FacelessError for stale inputs or altered outputs; never write files."""
    root = Path(project).resolve()
    try:
        _, digest = _inputs(root)
        manifest = _existing(root)
        if manifest is None or manifest["inputs_sha256"] != digest:
            raise faceless.FacelessError("faceless build is missing or stale; run faceless build")
        return manifest
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise faceless.FacelessError("faceless build verification failed: %s" % exc) from exc


check_current = validate_current


def _position(state):
    return "%s%% %s%%" % (state["x"] * 100, state["y"] * 100)


def _composition(plan):
    width, height = (1080, 1920) if plan["format"] == "portrait" else (1920, 1080)
    images = {image["id"]: image for image in plan["images"]}
    sections, motion = [], []
    for i, shot in enumerate(plan["shots"]):
        sid = shot["id"]
        # IDs are selectors as well as HTML attributes; never interpolate arbitrary selectors.
        if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]*", sid):
            raise faceless.FacelessError("unsafe shot id: %s" % sid)
        image = images[shot["image_id"]]
        start, end = shot["start_s"], shot["end_s"]
        a, b = shot["camera"]["from"], shot["camera"]["to"]
        sections.append(
            '<section id="%s" class="clip" data-start="%s" data-duration="%s" '
            'data-track-index="%s" data-visual="source-image" style="opacity:%s">'
            '<img id="%s-image" src="%s" alt="%s" data-layout-allow-overflow '
            'style="object-position:%s;transform:scale(%s)" /></section>' %
            (sid, start, end - start, i + 1, 1 if i == 0 else 0, sid,
             html.escape(image["src"], quote=True), html.escape(image["description"], quote=True),
             _position(a), a["scale"]))
        if i:
            motion.append('tl.set("#%s", {opacity:1}, %s);' % (sid, start))
        if i < len(plan["shots"]) - 1:
            motion.append('tl.set("#%s", {opacity:0}, %s);' % (sid, end))
        motion.append('tl.fromTo("#%s-image", %s, %s, %s);' % (
            sid, json.dumps({"objectPosition": _position(a), "scale": a["scale"], "transformOrigin": "50% 50%"}),
            json.dumps({"objectPosition": _position(b), "scale": b["scale"], "duration": end - start,
                        "ease": "none", "immediateRender": False}), start))
    return '''<!doctype html>
<!-- Generated by %s; shot-plan.json is authoritative. -->
<html lang="ar"><head><meta charset="utf-8" />
<title>Faceless image sequence</title>
<script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
<style>
@font-face{font-family:"ManFath Digits";src:url("assets/fonts/thmanyahsans-Bold.woff2") format("woff2");font-weight:700;font-style:normal;font-display:block;unicode-range:U+0030-0039}
@font-face{font-family:"ManFath Text";src:url("assets/fonts/Arsenica-Arabic-Antiqua-Demibold.ttf") format("truetype");font-weight:600;font-style:normal;font-display:block}
:root{--font-ar:"ManFath Digits","ManFath Text";--ms-font:"ManFath Digits","ManFath Text";--mf-canvas:#fafbf9;--mf-ink:#172421;--mf-accent:#173f39}
*{box-sizing:border-box;margin:0;padding:0}
html,body,#root{width:%spx;height:%spx;overflow:hidden;background:var(--mf-canvas);color:var(--mf-ink);font-family:var(--font-ar);font-weight:600;font-synthesis:none}
#root{position:relative}.clip{position:absolute;inset:0;overflow:hidden}
.clip img{display:block;width:100%%;height:100%%;object-fit:cover;transform-origin:50%% 50%%}
#manfath-brand{position:absolute;top:72px;right:72px;width:224px;padding:14px 20px;background:var(--mf-canvas);z-index:1000;pointer-events:none}
#manfath-logo{display:block;width:100%%;height:auto;object-fit:contain}
#manfath-accent{position:absolute;left:72px;right:72px;bottom:72px;height:4px;background:var(--mf-accent);z-index:1000;pointer-events:none}
</style></head><body>
<div id="root" data-composition-id="main" data-format="%s" data-start="0" data-duration="%s" data-fps="%s" data-width="%s" data-height="%s">
%s
<div id="manfath-brand"><img id="manfath-logo" src="assets/brand/manfath-logo.png" alt="ManFath" /></div>
<div id="manfath-accent" aria-hidden="true"></div>
<audio id="narration" src="%s" data-start="0" data-duration="%s" data-track-index="100" data-volume="1"></audio>
</div><script>
const tl = gsap.timeline({paused:true});
%s
window.__timelines = window.__timelines || {};
window.__timelines["main"] = tl;
</script></body></html>
''' % (OWNER, width, height, plan["format"], plan["duration_s"], plan["fps"], width, height,
       "\n".join(sections), html.escape(plan["audio"]["src"], quote=True), plan["duration_s"], "\n".join(motion))


def _files(plan, digest, delivery):
    assets = [plan["audio"], *plan["images"]]
    records = "\n".join("- %s — %s" % (a["src"], a.get("source_note", "User-supplied narration")) for a in assets)
    sources = ["# Source ledger", "", "Local user-supplied media only. Rights are not cleared by this build;",
               "the user must provide provenance and permission/license notes before publication.",
               "No source URLs or licenses have been inferred.", "", "## Narration",
               "- Local source: %s" % plan["audio"].get("original_path", "Not recorded; user note required"),
               "- Project asset: %s" % plan["audio"]["src"],
               "- SHA-256: %s" % plan["audio"]["sha256"],
                "- Rights/license note: User confirmation required."]
    sources.extend(["", "## ManFath identity", "Official supplied wordmark and exact supplied font files, copied unchanged.",
                    "Arsenica is a supplied trial font; confirm production/redistribution rights before publication.",
                    "No third-party font license or public redistribution permission is inferred."])
    for image in plan["images"]:
        sources.extend(["", "## %s" % image["id"],
                        "- Local source: User-supplied image.",
                        "- Project asset: %s" % image["src"],
                        "- SHA-256: %s" % image["sha256"],
                        "- User source note: %s" % image["source_note"],
                        "- Rights/license note: User confirmation required; the source note is not a rights verification."])
    story = ["# Storyboard", "", "Source assets:", records]
    images = {a["id"]: a for a in plan["images"]}
    for shot in plan["shots"]:
        story.extend(["", "## %s (%s–%ss)" % (shot["id"], shot["start_s"], shot["end_s"]),
                      "SEE: %s — %s" % (images[shot["image_id"]]["src"], images[shot["image_id"]]["description"]),
                      "DOES: Cover-fit image; linear camera %s to %s; hard cut at the shot boundary." %
                      (json.dumps(shot["camera"]["from"]), json.dumps(shot["camera"]["to"])),
                      "READ: No on-screen text. Narration: %s" % shot["speech"],
                      "Purpose: %s" % shot["purpose"]])
    meta = {
        "name": "ManFath faceless image sequence", "brand": "manfath", "format": plan["format"],
        "faceless": {"owner": OWNER, "inputs_sha256": digest, "plan": "shot-plan.json"},
        "audio": {"requested": True, "narration": True, "music": False, "sfx": False},
        "design_manifest": {
            "brand": {"subject": "ManFath image-led video", "product": "ManFath", "source": "User-requested ManFath identity",
                      "identity_mode": "user-reference", "reference_scope": "project-only",
                      "composition_language": "foundation", "inherited_from": None, "inheritance_authorized": False},
            "user_identity": {"show_handle": False, "x_handle": None},
            "visual_reference": {"supplied": True, "scope": "project-only", "promoted_to_template": False}},
        "production": {"objective": "Animate the authored shot plan using supplied images and narration only; pending human pilot/export approval.",
                       "duration_s": plan["duration_s"], "fps": plan["fps"],
                       "typography": {"family": "ManFath Digits", "stack": ["ManFath Digits", "ManFath Text"],
                                      "text": {"family": "ManFath Text", "weight": 600},
                                      "digits": {"family": "ManFath Digits", "weight": 700, "unicode_range": "U+0030-0039"}},
                       "audio": "narration", "audio_content": "narration only; no sound effects or music",
                       "assets": [a["src"] for a in assets], "required_text": [],
                       "delivery": {"file": delivery, "codec": "h264"}}}
    brief = "# Brief\n\nAuthored shot-plan.json is authoritative; pending human pilot/export approval. User-supplied images and narration, with the requested ManFath branding.\nNo captions, titles, handle, music, SFX, filters or generated assets.\nFormat: %s; %s fps; %ss.\n\nSource assets:\n%s\n" % (plan["format"], plan["fps"], plan["duration_s"], records)
    design = "# Design\n\nManFath image-led foundation: off-white #fafbf9, ink #172421, deep teal #173f39.\nOfficial proportional wordmark on a small off-white top-right plate and a thin teal lower accent; keep focal subjects clear.\nFull-bleed cover-fit images, centered transform origin, normalized object-position camera,\nlinear scale 1–2, hard cuts. First image visible at frame zero. Photos retain their original colors.\nArsenica text at static 600; Thmanyah Western digits only at static 700, first in the stack; no Arial or generic fallback.\nNo captions or titles. Narration only.\n\nSource assets:\n%s\n" % records
    files = {"index.html": _composition(plan).encode("utf-8"), "meta.json": _json(meta),
             "BRIEF.md": brief.encode("utf-8"), "DESIGN.md": design.encode("utf-8"),
             "storyboard.md": ("\n".join(story) + "\n").encode("utf-8"),
             "sources.md": ("\n".join(sources) + "\n").encode("utf-8"),
             "package.json": _json({"private": True, "scripts": {
                 "check": "bunx --bun hyperframes@%s check" % trace.HYPERFRAMES_VERSION,
                 "preview": "bunx --bun hyperframes@%s preview" % trace.HYPERFRAMES_VERSION}}),
             "hyperframes.json": (TEMPLATE / "hyperframes.json").read_bytes()}
    scale = json.loads((TEMPLATE / "lib/type-scale.json").read_text())
    scale["font"] = {"family": "ManFath Digits", "text_family": "ManFath Text",
                     "files": {"text": "assets/fonts/Arsenica-Arabic-Antiqua-Demibold.ttf",
                               "digits": "assets/fonts/thmanyahsans-Bold.woff2"},
                     "notes": "Thmanyah 700 for U+0030-0039 only, Arsenica 600 for text. User-supplied fonts; verify license."}
    files["lib/type-scale.json"] = _json(scale)
    files.update({name: (MANFATH_ASSETS / src).read_bytes() for name, src in BRAND_ASSETS.items()})
    return files


def build(project):
    """Build owned composition files, preserving media, prior renders and snapshots."""
    root = Path(project).resolve()
    try:
        plan, digest = _inputs(root)
        old = _existing(root)
        if old and old["inputs_sha256"] == digest:
            return {"path": str(root / "index.html"), "delivery": old["delivery"], "reused": True,
                    "inputs_sha256": digest}
        for name in OUTPUTS:
            target = _path(root, name)
            if target.exists() and (not old or name not in old["outputs"]):
                raise faceless.FacelessError("refusing to overwrite unowned file: %s" % name)
        version = old["version"] + 1 if old else 1
        while _path(root, "renders/faceless-v%d.mp4" % version).exists():
            version += 1
        delivery = "renders/faceless-v%d.mp4" % version
        files = _files(plan, digest, delivery)
        manifest = {"schema_version": 1, "owner": OWNER, "version": version,
                    "inputs_sha256": digest, "delivery": delivery,
                    "outputs": {name: _sha(data) for name, data in files.items()}}
        for name, data in files.items():
            target = _path(root, name)
            target.parent.mkdir(parents=True, exist_ok=True)
            _write(target, data)
        _write(_path(root, MANIFEST), _json(manifest))
        return {"path": str(root / "index.html"), "delivery": delivery, "reused": False,
                "inputs_sha256": digest}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise faceless.FacelessError("faceless build failed: %s" % exc) from exc
