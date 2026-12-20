"""Create a manual native-motion draft, never a slideshow or a rebuild."""

import html
import json
import math
from pathlib import Path
import shutil

from fayaaeditor.rendering import faceless


ROOT = Path(__file__).resolve().parents[3]
TEMPLATE = ROOT / "templates/neutral"
SUPPORT_ROOT = TEMPLATE
SUPPORT = ()
DRAFT = "DRAFT: AUTHOR NATIVE SCENES"


def initialize(project, audio, images=(), format="portrait", transcript=None, *, text_led=False):
    project = faceless.authoring_destination(project)
    if project.exists() or project.is_symlink():
        raise ValueError("Project already exists; choose a new directory (manual edits are never overwritten)")
    if any(parent.is_symlink() for parent in project.parents):
        raise ValueError("Project parents cannot be symlinks")
    if format != "portrait":
        raise ValueError("Native motion supports portrait only")
    audio = faceless._file(audio)
    audio_duration = faceless.inspect_audio(audio)
    duration = math.ceil(audio_duration * 30) / 30
    inputs = [(audio, "assets/audio/voice" + audio.suffix.lower(), "narration")]
    if transcript is not None:
        transcript = faceless._file(transcript)
        inputs.append((transcript, "assets/transcript/original" + transcript.suffix.lower(), "transcript"))
    for index, image in enumerate(images, 1):
        image = faceless._file(image)
        faceless.inspect_image(image)
        inputs.append((image, f"assets/references/ref-{index:03d}{image.suffix.lower()}", "reference"))
    # Check bundled resources before creating the destination; never follow asset symlinks.
    support = [(faceless._file(SUPPORT_ROOT / name), name, "style-resource") for name in SUPPORT]
    template_files = [faceless._file(TEMPLATE / name) for name in ("index.html", "package.json", "hyperframes.json")]
    records = [{"src": target, "original_path": str(source), "sha256": faceless.sha256(source),
                "role": role, "license": "User-supplied; confirm usage rights before publishing"}
               for source, target, role in inputs + support]
    composition = template_files[0].read_text(encoding="utf-8")
    composition = composition.replace("__DURATION__", str(duration)).replace(
        "__AUDIO_DURATION__", str(audio_duration)).replace("__AUDIO__", html.escape(inputs[0][1], quote=True))
    manifest = {
        "brand": {"subject": "AUTHORING REQUIRED", "product": "Neutral",
                  "source": "Neutral starter",
                  "identity_mode": "neutral", "reference_scope": "project-only",
                  "composition_language": "foundation", "inherited_from": None,
                  "inheritance_authorized": False},
        "user_identity": {"show_handle": False, "x_handle": None},
        "visual_reference": {"supplied": False, "scope": "project-only", "promoted_to_template": False},
    }
    meta = {"name": project.name, "format": "portrait", "brand": "neutral",
            "status": "draft", "production_ready": False,
            "audio": {"requested": True, "narration": True, "music": False, "sfx": False},
            "design_manifest": manifest,
            "production": {"objective": "AUTHORING REQUIRED: native subject-specific scenes and speech synchronization",
                           "duration_s": duration, "fps": 30, "audio": "narration",
                           "typography": {"family": "sans-serif", "stack": ["sans-serif"],
                                           "text": {"family": "sans-serif", "weight": 600},
                                           "digits": {"family": "sans-serif", "weight": 700, "unicode_range": "U+0030-0039"}},
                           "assets": [record["src"] for record in records], "forbidden_text": [DRAFT],
                           "delivery": {"file": "renders/video.mp4", "codec": "h264"}}}
    project.mkdir(parents=True, exist_ok=False)
    for source, target, _ in inputs + support:
        destination = project / target
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
    for source in template_files[1:]:
        shutil.copyfile(source, project / source.name)
    (project / "index.html").write_text(composition, encoding="utf-8")
    for name, value in (("meta.json", meta), ("native-inputs.json", {
            "schema_version": 1, "style": "neutral", "status": "draft",
            "starter_composition": str(TEMPLATE / "index.html"),
            "audio_duration_s": audio_duration, "assets": records})):
        (project / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    documents = {
        "BRIEF.md": "# Native motion draft\n\nNOT PRODUCTION READY. Authoring and human approval required.\n"
                    f"\nFormat: portrait 1080x1920, 30 fps. Duration: {duration}s.\n"
                    "Audio cue: supplied narration only; no music or SFX.\n"
                    "\nTODO: subject, audience, claim sources, content approval and final objective.\n",
        "DESIGN.md": "# Native motion authoring\n\nNeutral foundation. Native DOM objects and paused GSAP timelines.\n"
                     "References are not slideshow frames. No inherited token facts or diagrams.\n"
                     "No handle. Typography: system sans-serif.\n"
                     "\nTODO: subject-specific visual concepts and design approval.\n\n```json\n" +
                     json.dumps(manifest, ensure_ascii=False, indent=2) + "\n```\n",
        "storyboard.md": "# Draft storyboard — NOT PRODUCTION READY\n\n"
                         f"## Beat 1: 0–{duration}s\n- SEE: TODO — subject-specific native objects\n"
                         "- DOES: TODO — meaningful synchronized motion\n- READ: TODO — approved on-screen copy\n"
                         "\nSplit into authored scenes after reviewing the narration; the single draft scene is not final.\n",
        "script.md": "# Draft script\n\nTODO: review supplied narration/transcript, verify claims, and author concise on-screen copy.\n",
        "sources.md": "# Sources and provenance\n\nExact supplied bytes and SHA-256 hashes: native-inputs.json.\n"
                      "The neutral starter uses system fonts. Check font availability before rendering.\n"
                      "GSAP: CDN dependency, version 3.14.2; HyperFrames: 0.8.35.\n"
                      "References are authoring material only, never automatically placed in scenes.\n"
                      "TODO: claim sources, asset licenses and publication permissions.\n",
    }
    if text_led:
        guidance = (
            "# Kinetic Typography — voiceover-driven motion graphics\n\n"
            "Explicitly text-led: animated words and phrases drive the storytelling; graphics support the text.\n"
            "Preserve supplied voiceover and pacing; no cleanup or cuts unless requested.\n"
            "Review and correct the transcript. Verify real word/phrase onsets against playback; "
            "never invent timings or evenly distribute words. Use the transcript of the selected final audio only.\n"
            "If supplied, assets/transcript/original.json contains the current transcribe-stage words.json "
            "(start_ms/end_ms are milliseconds). Otherwise transcribe the current audio before authoring.\n"
            "Use native editable text and supporting shapes/SVG, not tutorial slides "
            "or subtitle-only animation. Preserve Arabic shaping, RTL flow and readable phrase grouping.\n"
            "Prepare a short narrated pilot and STOP for actual human playback approval before full production.\n"
            "Replace the draft through real authoring; do not disable production validation. "
            "Stop at captioned review; export only on explicit request.\n\n"
        )
        documents["BRIEF.md"] = guidance + documents["BRIEF.md"]
        documents["DESIGN.md"] = guidance + documents["DESIGN.md"]
    for name, text in documents.items():
        (project / name).write_text(text, encoding="utf-8")
    return meta
