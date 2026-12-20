"""Real-tool smoke test with disposable synthetic inputs, never user media."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import wave
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from fayaaeditor.rendering import faceless, faceless_render, production as P  # noqa: E402


def run(*args):
    result = subprocess.run([str(x) for x in args], text=True, capture_output=True)
    if result.returncode:
        raise RuntimeError("%s\n%s\n%s" % (args, result.stdout, result.stderr))
    return result.stdout


def png(path, alternate=False):
    width, height = 1080, 1920
    rows = []
    for y in range(height):
        row = bytearray()
        for x in range(width):
            stripe = (x // 120 + y // 160) % 2
            color = ((40, 130, 210) if stripe else (230, 195, 80)) if alternate else \
                ((170, 65, 65) if stripe else (240, 225, 195))
            row.extend(color)
        rows.append(b"\0" + row)

    def chunk(name, data):
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))

    path.write_bytes(b"\x89PNG\r\n\x1a\n" +
                     chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) +
                     chunk(b"IDAT", zlib.compress(b"".join(rows))) + chunk(b"IEND", b""))


def main():
    parent = Path(sys.argv[1]).resolve()
    parent.mkdir(parents=True, exist_ok=True)
    workspace = Path(tempfile.mkdtemp(prefix="faceless-smoke-", dir=parent))
    inputs = workspace / "inputs"
    inputs.mkdir()
    for name, alternate in (("first.png", False), ("second.png", True)):
        png(inputs / name, alternate)
    voice = inputs / "tone.wav"
    with wave.open(str(voice), "wb") as audio:
        audio.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
        audio.writeframes(b"".join(struct.pack("<h", int(4000 * math.sin(2 * math.pi * 440 * n / 48000)))
                                   for n in range(96000)))
    transcript = inputs / "tone.srt"
    transcript.write_text("1\n00:00:00,000 --> 00:00:01,000\nSynthetic test tone, first image\n\n"
                          "2\n00:00:01,000 --> 00:00:02,000\nSynthetic test tone, second image\n")
    originals = {p.name: P._sha(str(p)) for p in inputs.iterdir()}
    project = workspace / "video"
    plan = faceless.initialize(str(project), str(voice),
                              [str(inputs / "first.png"), str(inputs / "second.png")],
                              format="portrait", transcript=str(transcript))
    for image in plan["images"]:
        image["description"] = "Synthetic colored checkerboard for engineering verification"
        image["source_note"] = "Created by this smoke test; no external media"
    plan["shots"] = [{
        "id": "shot-%03d" % (i + 1), "start_s": i, "end_s": i + 1,
        "image_id": image["id"], "speech": "Synthetic test tone, %s image" % ("first" if i == 0 else "second"),
        "purpose": "Verify %s picture, framing and narration-track plumbing" % image["id"],
        "camera": {"from": {"x": .5, "y": .5, "scale": 1},
                   "to": {"x": .5, "y": .5, "scale": 1.04}},
    } for i, image in enumerate(plan["images"])]
    shot_path = project / "shot-plan.json"

    def save():
        shot_path.write_text(json.dumps(plan, indent=2) + "\n")

    save()
    faceless_render.build(str(project))
    faceless_render.check_current(str(project))
    run(sys.executable, ROOT / "src/fayaaeditor/design/cli.py", "preflight", project)
    log = run(sys.executable, ROOT / "src/fayaaeditor/rendering/cli.py", "production", project)
    (workspace / "production.log").write_text(log)
    print(log)
    meta = json.loads((project / "meta.json").read_text())
    output = project / meta["production"]["delivery"]["file"]
    output_sha = P._sha(str(output))
    probe = json.loads(run("ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", output))
    video = next(s for s in probe["streams"] if s["codec_type"] == "video")
    audio = next(s for s in probe["streams"] if s["codec_type"] == "audio")
    assert (video["width"], video["height"], video["nb_frames"]) == (1080, 1920, "60"), video
    assert video["r_frame_rate"] == "30/1" and video["codec_name"] == "h264", video
    assert audio["codec_name"] == "aac", audio
    assert abs(float(probe["format"]["duration"]) - 2) < .1, probe
    brief, _ = P.load_brief(str(project))
    ctx = P.context(str(project), brief, None)
    audio_status, audio_findings = P.audio_qa(str(output), brief, ctx)
    assert audio_status != P.FAIL, audio_findings
    assert any(f["code"] == "loudness_measured" for f in audio_findings), audio_findings
    decoded = []
    for i, at in enumerate((.25, 1.25)):
        frame = workspace / ("decoded-%d.png" % i)
        run("ffmpeg", "-v", "error", "-ss", at, "-i", output, "-frames:v", 1, frame)
        decoded.append(P._sha(str(frame)))
    assert decoded[0] != decoded[1], "Distinct source pictures must produce distinct encoded frames"
    seek_times = [1.25, .25, 0, 1.75, 1.25, 1.25]
    captures = P.snapshot(str(project), seek_times, str(workspace / "runtime-seeks"))
    assert captures["ok"], captures
    seek_hashes = [P._sha(path) for path in captures["files"]]
    assert seek_hashes[0] == seek_hashes[4] == seek_hashes[5], "Repeated seeks differ"
    assert seek_hashes[0] != seek_hashes[1] and seek_hashes[0] != seek_hashes[3], "Distinct states must differ"
    for path in captures["files"]:
        gray = P.pixels.gray_frame(path, 0, 36, 64)
        assert gray is not None and P.pixels.frame_stats(gray)["content_coverage"] >= .01, "Empty seek frame"
    captured_index_sha = P._sha(str(project / "index.html"))
    plan["shots"][0]["purpose"] += "; edited revision"
    save()
    brief, _ = P.load_brief(str(project))
    assert any(f["code"] == "faceless_build_stale" for f in P.check_build(str(project), brief))
    faceless_render.build(str(project))
    new_meta = json.loads((project / "meta.json").read_text())
    assert new_meta["production"]["delivery"]["file"] != meta["production"]["delivery"]["file"]
    assert P._sha(str(output)) == output_sha, "Rebuild must preserve the previous export"
    assert originals == {p.name: P._sha(str(p)) for p in inputs.iterdir()}
    faceless_render.check_current(str(project))
    plan["shots"][1]["start_s"] = 1.1
    save()
    try:
        faceless.load_plan(str(project), require_shots=True)
    except faceless.FacelessError:
        pass
    else:
        raise AssertionError("A gap in the shot plan must fail")
    plan["shots"][1]["start_s"] = 1
    save()
    faceless_render.check_current(str(project))
    evidence = {"output": str(output), "sha256": output_sha, "decoded_frame_hashes": decoded,
                "captured_index_sha256": captured_index_sha,
                "non_monotonic_seek_times": seek_times, "seek_frame_hashes": seek_hashes,
                "non_monotonic_seek_verified": True,
                "source_preserved": True, "previous_render_preserved": True,
                "stale_build_rejected": True, "gap_rejected": True,
                "creative_pilot": False, "listened_to": False,
                "note": "Synthetic tone/pictures only; see production.log for browser/trace status."}
    (workspace / "smoke-evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")
    print("Smoke test passed; evidence: %s" % (workspace / "smoke-evidence.json"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
