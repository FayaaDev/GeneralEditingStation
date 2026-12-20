"""Renderer tests use temporary owned media and mock only FFprobe inspection."""

import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fayaaeditor.design import context_scope, visual_story
from fayaaeditor.review import htmlmodel
from fayaaeditor.rendering import faceless, faceless_render as renderer, production, trace


class Tags(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.tags = []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


class FacelessRenderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "project"
        self.root.mkdir()
        self.audio = self.asset("assets/audio/voice.wav", b"owned narration")
        self.image = self.asset("assets/images/one.png", b"owned still")
        self.plan = {
            "schema_version": 1, "format": "portrait", "fps": 30, "duration_s": 4,
            "audio": dict(self.audio, duration_s=4), "images": [dict(self.image,
                id="image-001", width=1920, height=1920, description="A user supplied scene", source_note="User owns this image")],
            "transcript": None,
            "shots": [self.shot("shot-001", 0, 2), self.shot("shot-002", 2, 4)],
        }
        self.save_plan()
        self.inspect_audio = patch.object(faceless, "inspect_audio", return_value=4).start()
        self.inspect_image = patch.object(faceless, "inspect_image", return_value=(1920, 1920)).start()
        self.addCleanup(patch.stopall)
        brand = Path(self.temp.name) / "brand"
        for src in renderer.BRAND_ASSETS.values():
            asset = brand / src
            asset.parent.mkdir(parents=True, exist_ok=True)
            asset.write_bytes(("supplied ManFath asset: " + src).encode())
        patch.object(renderer, "MANFATH_ASSETS", brand).start()

    def asset(self, name, data):
        target = self.root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return {"src": name, "sha256": hashlib.sha256(data).hexdigest()}

    def shot(self, ident, start, end):
        return {"id": ident, "start_s": start, "end_s": end, "image_id": "image-001",
                "speech": "The spoken span", "purpose": "A concrete viewer takeaway",
                "camera": {"from": {"x": 0.2, "y": 0.4, "scale": 1},
                           "to": {"x": 0.8, "y": 0.6, "scale": 1.05}}}

    def save_plan(self):
        (self.root / "shot-plan.json").write_text(json.dumps(self.plan), encoding="utf-8")

    def text(self, name="index.html"):
        return (self.root / name).read_text(encoding="utf-8")

    def snapshot(self):
        return {str(p.relative_to(self.root)): (p.read_bytes(), p.stat().st_mtime_ns)
                for p in self.root.rglob("*") if p.is_file()}

    def test_rebuild_is_read_only_and_delivery_stays_the_same(self):
        first = renderer.build(self.root)
        before = self.snapshot()
        again = renderer.build(str(self.root))
        self.assertFalse(first["reused"])
        self.assertTrue(again["reused"])
        self.assertEqual(first["delivery"], again["delivery"])
        self.assertEqual(before, self.snapshot())
        manifest = renderer.check_current(self.root)
        self.assertEqual(set(manifest["outputs"]), set(renderer.OUTPUTS))
        self.assertEqual(manifest["outputs"]["meta.json"], hashlib.sha256((self.root / "meta.json").read_bytes()).hexdigest())

    def test_build_and_current_check_probe_each_asset_once(self):
        second = self.asset("assets/images/two.png", b"another owned still")
        self.plan["images"].append(dict(self.plan["images"][0], **second, id="image-002"))
        self.save_plan()
        for operation in (renderer.build, renderer.check_current, renderer.build):
            with self.subTest(operation=operation.__name__):
                self.inspect_audio.reset_mock()
                self.inspect_image.reset_mock()
                operation(self.root)
                self.inspect_audio.assert_called_once_with(self.root.resolve() / self.audio["src"])
                self.assertEqual(self.inspect_image.call_count, 2)
                self.assertEqual(
                    [call.args[0] for call in self.inspect_image.call_args_list],
                    [self.root.resolve() / image["src"] for image in self.plan["images"]],
                )

    def test_build_and_current_check_require_image_provenance(self):
        renderer.build(self.root)
        for key in ("description", "source_note"):
            with self.subTest(key=key):
                original = self.plan["images"][0][key]
                self.plan["images"][0][key] = " "
                self.save_plan()
                self.assertEqual(faceless.load_plan(self.root.resolve()), self.plan)
                before = self.snapshot()
                for operation in (renderer.build, renderer.check_current):
                    with self.assertRaisesRegex(faceless.FacelessError, "nonempty description and source_note"):
                        operation(self.root)
                    self.assertEqual(self.snapshot(), before)
                self.plan["images"][0][key] = original

    def test_timing_camera_frame_zero_and_no_extra_audio_or_text(self):
        renderer.build(self.root)
        text = self.text()
        tags = Tags(text).tags
        sections = [a for tag, a in tags if tag == "section"]
        self.assertEqual([(a["id"], a["data-start"], a["data-duration"]) for a in sections],
                         [("shot-001", "0", "2"), ("shot-002", "2", "2")])
        self.assertEqual(sections[0]["style"], "opacity:1")
        self.assertEqual(sections[1]["style"], "opacity:0")
        self.assertIn("object-position:20.0% 40.0%;transform:scale(1)", text)
        self.assertIn('"objectPosition": "80.0% 60.0%"', text)
        self.assertIn('"immediateRender": false', text)
        self.assertEqual(text.count("gsap.timeline("), 1)
        self.assertEqual(text.count('window.__timelines["main"] = tl'), 1)
        self.assertIn("{paused:true}", text)
        self.assertNotIn('tl.set("#shot-002", {opacity:0}, 4)', text)
        self.assertIn("object-fit:cover", text)
        self.assertNotIn("filter:", text)
        self.assertNotIn("The spoken span", text)
        self.assertEqual(len([a for tag, a in tags if tag == "audio"]), 1)
        self.assertFalse(any(tag in {"h1", "p", "span", "video"} for tag, _ in tags))
        model = htmlmodel.parse(str(self.root))
        self.assertEqual((model.width, model.height, model.fps, model.duration), (1080, 1920, 30, 4))
        self.assertEqual([(s.id, s.start, s.end) for s in model.scenes], [("shot-001", 0, 2), ("shot-002", 2, 4)])

    def test_design_storyboard_and_production_contract(self):
        renderer.build(self.root)
        self.assertTrue(context_scope.preflight(str(self.root))["ok"])
        self.assertEqual(visual_story.check(str(self.root))["errors"], [])
        brief, findings = production.load_brief(str(self.root))
        self.assertEqual(brief["audio"], "narration")
        self.assertFalse([f for f in findings if f["severity"] == "ERROR"])
        self.assertFalse([f for f in production.check_build(str(self.root), brief) if f["severity"] == "ERROR"])
        self.assertIn("Purpose: A concrete viewer takeaway", self.text("storyboard.md"))
        self.assertIn("READ: No on-screen text. Narration: The spoken span", self.text("storyboard.md"))
        for name in ("BRIEF.md", "DESIGN.md", "storyboard.md"):
            self.assertIn("assets/images/one.png", self.text(name))
            self.assertIn("User owns this image", self.text(name))
        self.assertIn("hyperframes@" + trace.HYPERFRAMES_VERSION, self.text("package.json"))
        self.assertNotIn("latest", self.text("package.json"))
        scripts = json.loads(self.text("package.json"))["scripts"]
        self.assertEqual(scripts["preview"], "bunx --bun hyperframes@%s preview" % trace.HYPERFRAMES_VERSION)
        self.assertNotIn("render", scripts)
        self.assertIn("pending human pilot/export approval", self.text("BRIEF.md"))
        self.assertIn("pending human pilot/export approval", brief["objective"])
        self.assertNotIn("approved shot plan", brief["objective"])

    def test_landscape_is_declared_and_sized(self):
        self.plan["format"] = "landscape"
        self.save_plan()
        renderer.build(self.root)
        self.assertEqual(json.loads(self.text("meta.json"))["format"], "landscape")
        self.assertIn('data-width="1920" data-height="1080"', self.text())

    def test_owned_source_ledger_records_supplied_provenance_without_clearing_rights(self):
        self.plan["audio"]["original_path"] = "/user/supplied/narration.wav"
        self.save_plan()
        renderer.build(self.root)
        ledger = self.text("sources.md")
        for value in ("/user/supplied/narration.wav", self.audio["src"], self.audio["sha256"],
                      self.image["src"], self.image["sha256"], "User owns this image"):
            self.assertIn(value, ledger)
        self.assertIn("Rights are not cleared", ledger)
        self.assertIn("User confirmation required", ledger)
        self.assertNotIn("https://", ledger)
        self.assertIn("sources.md", renderer.check_current(self.root)["outputs"])

    def test_html_injection_in_description_is_inert(self):
        attack = '\"><script>alert("x")</script><img src="evil" onerror="alert(1)">'
        self.plan["images"][0]["description"] = attack
        self.plan["shots"][0]["speech"] = "</script><script>evil()</script>"
        self.save_plan()
        renderer.build(self.root)
        tags = Tags(self.text()).tags
        self.assertEqual(len([a for t, a in tags if t == "script"]), 2)
        self.assertEqual(len([a for t, a in tags if t == "img"]), 3)
        self.assertEqual([a for t, a in tags if t == "img"][0]["alt"], attack)
        self.assertNotIn("evil()", self.text())
        self.assertFalse(any("onerror" in a for _, a in tags))

    def test_manfath_identity_and_exact_static_font_contract(self):
        renderer.build(self.root)
        text = self.text()
        for value in ('#fafbf9', '#172421', '#173f39', 'unicode-range:U+0030-0039',
                      'font-weight:600', 'font-weight:700',
                      '--font-ar:"ManFath Digits","ManFath Text"', 'object-fit:contain'):
            self.assertIn(value, text)
        for forbidden in ('Alexandria', 'Arial', 'sans-serif', '100 900'):
            self.assertNotIn(forbidden, text)
        meta = json.loads(self.text("meta.json"))
        self.assertEqual(meta["brand"], "manfath")
        self.assertEqual(meta["production"]["typography"]["text"]["weight"], 600)
        self.assertEqual(meta["production"]["typography"]["digits"]["weight"], 700)
        for dest, src in renderer.BRAND_ASSETS.items():
            self.assertEqual((self.root / dest).read_bytes(), (renderer.MANFATH_ASSETS / src).read_bytes())

    def test_brand_assets_are_required_and_replacement_invalidates_build(self):
        result = renderer.build(self.root)
        source = renderer.MANFATH_ASSETS / "logos/manfath-logo.png"
        source.write_bytes(b"revised official logo")
        with self.assertRaises(faceless.FacelessError):
            renderer.check_current(self.root)
        revised = renderer.build(self.root)
        self.assertNotEqual(result["inputs_sha256"], revised["inputs_sha256"])
        source.unlink()
        with self.assertRaisesRegex(faceless.FacelessError, "ManFath assets missing"):
            renderer.build(self.root)

    def test_brand_dom_ids_cannot_be_used_for_shots(self):
        for ident in ("manfath-brand", "manfath-logo", "manfath-accent"):
            self.plan["shots"][0]["id"] = ident
            self.save_plan()
            with self.assertRaises(faceless.FacelessError):
                renderer.build(self.root)
        self.assertFalse((self.root / "index.html").exists())

    def test_explicit_rebuild_brands_legacy_project_without_replacing_export(self):
        outputs = {}
        for name in renderer.LEGACY_OUTPUTS:
            outputs[name] = self.asset(name, b"previous generated file")["sha256"]
        self.asset("renders/faceless-v1.mp4", b"previous export")
        manifest = {"schema_version": 1, "owner": renderer.OWNER, "version": 1,
                    "inputs_sha256": "previous-inputs", "delivery": "renders/faceless-v1.mp4",
                    "outputs": outputs}
        (self.root / renderer.MANIFEST).write_text(json.dumps(manifest))
        result = renderer.build(self.root)
        self.assertEqual(result["delivery"], "renders/faceless-v2.mp4")
        self.assertEqual((self.root / "renders/faceless-v1.mp4").read_bytes(), b"previous export")
        self.assertIn("ManFath Text", self.text())
        renderer.check_current(self.root)

    def test_legacy_rebranding_does_not_replace_unowned_brand_asset(self):
        outputs = {name: self.asset(name, b"previous generated file")["sha256"]
                   for name in renderer.LEGACY_OUTPUTS}
        (self.root / renderer.MANIFEST).write_text(json.dumps({
            "schema_version": 1, "owner": renderer.OWNER, "version": 1,
            "inputs_sha256": "previous-inputs", "delivery": "renders/faceless-v1.mp4", "outputs": outputs,
        }))
        self.asset("assets/brand/manfath-logo.png", b"user artwork")
        with self.assertRaisesRegex(faceless.FacelessError, "unowned file"):
            renderer.build(self.root)
        self.assertEqual((self.root / "assets/brand/manfath-logo.png").read_bytes(), b"user artwork")

    def test_plan_edits_invalidate_current_build_and_allocate_new_delivery(self):
        first = renderer.build(self.root)
        old_hash = production.production_hash(str(self.root))
        preserved = {"renders/faceless-v1.mp4": b"previous approved video", "snapshots/frame.png": b"previous still"}
        for name, data in preserved.items():
            self.asset(name, data)
        self.plan["shots"][0]["camera"]["to"]["x"] = 0.7
        self.save_plan()
        with self.assertRaises(faceless.FacelessError):
            renderer.check_current(self.root)
        second = renderer.build(self.root)
        self.assertEqual(second["delivery"], "renders/faceless-v2.mp4")
        self.assertNotEqual(first["inputs_sha256"], second["inputs_sha256"])
        self.assertNotEqual(old_hash, production.production_hash(str(self.root)))
        for name, data in preserved.items():
            self.assertEqual((self.root / name).read_bytes(), data)

    def test_replaced_source_requires_deliberate_hash_update(self):
        renderer.build(self.root)
        (self.root / self.image["src"]).write_bytes(b"replacement pixels")
        with self.assertRaises(faceless.FacelessError):
            renderer.check_current(self.root)
        with self.assertRaises(faceless.FacelessError):
            renderer.build(self.root)
        self.plan["images"][0]["sha256"] = hashlib.sha256(b"replacement pixels").hexdigest()
        self.save_plan()
        result = renderer.build(self.root)
        self.assertEqual(result["delivery"], "renders/faceless-v2.mp4")
        renderer.check_current(self.root)

    def test_transcript_edits_are_detected(self):
        transcript = {"timing_level": "segment", "segments": [
            {"start_s": 0, "end_s": 4, "text": "The spoken span"}]}
        self.plan["transcript"] = self.asset("transcript.json", json.dumps(transcript).encode())
        self.save_plan()
        renderer.build(self.root)
        (self.root / "transcript.json").write_text("{}")
        with self.assertRaises(faceless.FacelessError):
            renderer.check_current(self.root)

    def test_rebuild_replaces_hardlinked_outputs_without_changing_originals(self):
        renderer.build(self.root)
        originals = Path(self.temp.name) / "originals"
        originals.mkdir()
        names = ("index.html", "meta.json", renderer.MANIFEST)
        before = {}
        for name in names:
            source = originals / name
            os.link(self.root / name, source)
            before[name] = source.read_bytes()
        self.plan["shots"][0]["camera"]["to"]["x"] = 0.7
        self.save_plan()
        renderer.build(self.root)
        for name in names:
            self.assertEqual((originals / name).read_bytes(), before[name])
            self.assertNotEqual((self.root / name).stat().st_ino, (originals / name).stat().st_ino)
        renderer.check_current(self.root)
        self.assertEqual(list(self.root.rglob(".faceless-*")), [])

    def test_unowned_outputs_and_authored_edits_are_not_overwritten(self):
        for name in renderer.OUTPUTS:
            with self.subTest(name=name):
                path = self.root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"authored content")
                with self.assertRaises(faceless.FacelessError):
                    renderer.build(self.root)
                self.assertEqual(path.read_bytes(), b"authored content")
                path.unlink()
        renderer.build(self.root)
        (self.root / "index.html").write_text("authored revision")
        for call in (renderer.check_current, renderer.build):
            with self.assertRaises(faceless.FacelessError):
                call(self.root)
        self.assertEqual(self.text(), "authored revision")

    def test_missing_outputs_and_foreign_manifest_are_refused(self):
        (self.root / renderer.MANIFEST).write_text('{"owner":"someone else"}')
        with self.assertRaises(faceless.FacelessError):
            renderer.build(self.root)
        (self.root / renderer.MANIFEST).unlink()
        renderer.build(self.root)
        (self.root / "meta.json").unlink()
        with self.assertRaises(faceless.FacelessError):
            renderer.check_current(self.root)

    def test_symlinked_output_parent_and_source_escape_are_refused(self):
        outside = Path(self.temp.name) / "outside"
        outside.mkdir()
        (self.root / "lib").symlink_to(outside, target_is_directory=True)
        with self.assertRaises(faceless.FacelessError):
            renderer.build(self.root)
        self.assertEqual(list(outside.iterdir()), [])
        (self.root / "lib").unlink()
        self.plan["images"][0]["src"] = "../outside/picture.png"
        self.save_plan()
        with self.assertRaises(faceless.FacelessError):
            renderer.build(self.root)

    def test_empty_shots_and_invalid_camera_are_rejected_before_writes(self):
        for change in (lambda: self.plan.update(shots=[]),
                       lambda: self.plan["shots"][0]["camera"]["to"].update(scale=0.5)):
            with self.subTest(change=change):
                shots = self.plan["shots"]
                change()
                self.save_plan()
                with self.assertRaises(faceless.FacelessError):
                    renderer.build(self.root)
                self.assertFalse((self.root / "index.html").exists())
                self.plan["shots"] = shots


if __name__ == "__main__":
    unittest.main()
