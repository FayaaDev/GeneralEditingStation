"""Live unified render/export verification using only disposable synthetic media."""
from argparse import Namespace
from contextlib import redirect_stderr, redirect_stdout
from fractions import Fraction
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import traceback

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from fayaaeditor import cli
from fayaaeditor.projects import store
from fayaaeditor.rendering import native, trace


def main():
    base = ROOT / ".cache/verification"
    base.mkdir(parents=True, exist_ok=True)
    workspace = Path(tempfile.mkdtemp(prefix="unified-render-", dir=base))
    print(f"Evidence workspace: {workspace}", flush=True)
    tone = workspace / "tone.wav"
    recording = workspace / "recording.mp4"
    cli.run("ffmpeg", "-v", "error", "-nostdin", "-n", "-f", "lavfi", "-i",
            "sine=frequency=440:sample_rate=48000:duration=2", "-c:a", "pcm_s16le", tone)
    cli.run("ffmpeg", "-v", "error", "-nostdin", "-n", "-f", "lavfi", "-i",
            "testsrc2=size=360x640:rate=24:duration=2", "-i", tone,
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", recording)
    results = {}
    for workflow, source in (("recording", recording), ("kinetic-typography", tone)):
        log = workspace / f"{workflow}.log"
        try:
            with log.open("w") as handle, redirect_stdout(handle), redirect_stderr(handle):
                project = store.create(workflow, workflow, workspace)
                store.add_source(project, source)
                cli.motion(Namespace(project=str(project), rebind=False))
                directory = project / store.load(project)["composition"]
                page = directory / "index.html"
                text = page.read_text()
                if workflow == "kinetic-typography":
                    assert native.DRAFT in text
                    text = text.replace(native.DRAFT, "English Fixture 123")
                    text = text.replace(
                        "tl.from('#draft-text', {opacity:0, y:40, duration:Math.min(0.7, 2.0)}, 0);",
                        "tl.fromTo('#draft-text', {x:48}, {x:0,duration:0.7,ease:'power2.out'}, 0);")
                    assert "tl.fromTo('#draft-text'" in text
                    (directory / "storyboard.md").write_text(
                        "# Synthetic verification storyboard\n\n## Source assets\n"
                        "Generated two-second 440 Hz tone; neutral system font.\n"
                        "No speech, private footage, or human playback approval.\n\n"
                        "## Beat 1: 0–2 seconds\n"
                        "- SEE: English Fixture 123 in the native text scene.\n"
                        "- DOES: Text enters from the right; the lower accent fills across two seconds.\n"
                        "- READ: English Fixture 123\n")
                else:
                    # Only the recording is visible at the opening; a video clip must count as content.
                    text = text.replace("</style>", "#fixture{position:absolute;left:40px;top:200px;width:64px;height:64px;background:#173f39}</style>")
                    text = text.replace("</div>\n<script", '<section id="fixture-scene" class="clip" data-start="0" data-duration="2" data-track-index="1"><div id="fixture"></div></section></div>\n<script')
                    text = text.replace("window.__timelines.main.to({},{duration:2.0});",
                                        "window.__timelines.main.fromTo('#fixture',{x:-120},{x:100,duration:1.4,ease:'none'},0.6);")
                    assert "fromTo('#fixture'" in text
                page.write_text(text)
                meta = json.loads((directory / "meta.json").read_text())
                meta["production"]["objective"] = "Verify synthetic native motion and supplied tone survive the unified render and export pipeline"
                meta["production"]["core_message"] = "Engineering fixture: deterministic motion, readable text, and source audio preservation"
                store.save(directory / "meta.json", meta)
                version = trace.pinned_version(str(directory))
                assert version == "0.8.35", version
                if not trace.tracer_installed(version):
                    subprocess.run([sys.executable, "-m", "fayaaeditor.rendering.cli",
                                    "trace", str(directory), "--install"],
                                   stdout=handle, stderr=handle, check=True)
                # Keep subprocess output in the workflow log without replacing production calls.
                original_run = cli.run
                def logged_run(*args, cwd=None):
                    print("COMMAND:", *args, flush=True)
                    subprocess.run([str(arg) for arg in args], cwd=cwd, check=True,
                                   stdout=handle, stderr=handle)
                cli.run = logged_run
                try:
                    cli.export(Namespace(project=str(project)))
                finally:
                    cli.run = original_run
                data = store.load(project)
                assert store.stage_valid(project, data, "render"), "Rendered stage is immediately stale"
                assert store.stage_valid(project, data, "export"), "Exported stage is immediately stale"
                output = project / data["stages"]["export"]["media"]
                metadata = cli.probe(output)
                video = next(s for s in metadata["streams"] if s["codec_type"] == "video")
                audio = next(s for s in metadata["streams"] if s["codec_type"] == "audio")
                expected = (360, 640, 24) if workflow == "recording" else (1080, 1920, 30)
                assert (video["width"], video["height"], Fraction(video["avg_frame_rate"])) == expected
                assert video["codec_name"] == "h264" and audio["codec_name"] == "aac"
                assert abs(float(metadata["format"]["duration"]) - 2) < .1
                assert int(video["nb_frames"]) == 2 * expected[2]
                assert all(store.intact(project, item) for item in data["sources"])
                assert data["layout"] == "simple"
                assert directory == project / "output/motion"
                assert output.is_relative_to(project / ".tiktok/attempts")
                assert (project / "output/final.mp4").read_bytes() == output.read_bytes()
                assert {path.name for path in (project / "output").iterdir()} <= {
                    "edit", "motion", "review.mp4", "final.mp4"}
                assert not (project / ".tiktok/revisions").exists()
                assert not (project / "edit").exists()
                for path in project.rglob("*"):
                    if path.is_file() and path.name not in {"project.json", "AGENTS.md"}:
                        assert any(path.is_relative_to(project / folder)
                                   for folder in ("output", "source", ".tiktok")), path
                results[workflow] = {"status": "passed", "output": str(output), "probe": metadata}
        except Exception as error:
            with log.open("a") as handle:
                traceback.print_exc(file=handle)
            results[workflow] = {"status": "failed", "error": str(error)}
        results[workflow]["log"] = str(log)
        print(f"{workflow}: {results[workflow]['status']}; {log}", flush=True)
    results["human_playback"] = "pending; synthetic fixture only, no narration or ASR accuracy verification"
    store.save(workspace / "evidence.json", results)
    return int(any(results[name]["status"] != "passed" for name in ("recording", "kinetic-typography")))


if __name__ == "__main__":
    raise SystemExit(main())
