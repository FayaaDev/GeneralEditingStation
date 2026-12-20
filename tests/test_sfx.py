from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from fayaaeditor import cli, sfx
from fayaaeditor.projects import store


class SfxTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.enterContext(patch.object(store, "ROOT", self.root))
        self.library = self.root / "assets/audio/sfx"
        self.library.mkdir(parents=True)
        (self.library / "key.wav").write_bytes(b"synthetic key")
        (self.library / "marker.wav").write_bytes(b"synthetic marker")
        self.sounds = [
            {"id": "keyboard.KeyA", "file": "key.wav", "duration": .1,
             "category": "keyboard", "source": "synthetic", "license": "CC0"},
            {"id": "marker.highlighter", "file": "marker.wav", "duration": .5,
             "category": "marker", "source": "synthetic", "license": "CC0"},
        ]
        self.save_catalog()
        self.project = store.create("demo", "recording", self.root)
        source = self.root / "source.mp4"
        source.write_bytes(b"synthetic source")
        self.source = store.add_source(self.project, source)
        self.directory = self.project / "output/motion"
        self.directory.mkdir(parents=True)
        self.index = self.directory / "index.html"
        self.original = """<!doctype html>
<html><body><div id="root" data-composition-id="main" data-duration="2">
<span id="label">Saved text &amp; typography</span></div>
<script>window.__timelines={main:gsap.timeline({paused:true})};</script>
</body></html>"""
        self.index.write_text(self.original)
        self.meta = {"audio": {"requested": False}, "production": {"audio": "none"},
                     "creative": {"preserve": True}}
        store.save(self.directory / "meta.json", self.meta)
        data = store.load(self.project)
        data["composition"] = str(self.directory.relative_to(self.project))
        data["motion_input"] = store.record(self.project, self.source)
        data["motion_dependency"] = None
        data["motion_attempt"] = None
        store.save(self.project / "project.json", data)

    def save_catalog(self):
        store.save(self.library / "catalog.json", {"version": 1, "sounds": self.sounds})

    def legacy_composition(self):
        legacy = self.project / "revisions/r001/imported"
        legacy.parent.mkdir(parents=True)
        self.directory.rename(legacy)
        self.directory = legacy
        self.index = legacy / "index.html"
        data = store.load(self.project)
        data["composition"] = str(legacy.relative_to(self.project))
        store.save(self.project / "project.json", data)
        return legacy

    def test_legacy_composition_is_copied_rebased_and_preserved(self):
        legacy = self.legacy_composition()
        shared = legacy.parent / "shared.svg"
        shared.write_text("<svg/>")
        dependency = legacy / "node_modules/local"
        dependency.mkdir(parents=True)
        (dependency / "runtime.js").write_text("window.localRuntime = true;")
        self.index.write_text(self.original.replace(
            "</div>", '<img src="../shared.svg"><style>.art{background:url(../shared.svg)}</style></div>'))
        before = {path.relative_to(legacy): path.read_bytes()
                  for path in legacy.rglob("*") if path.is_file()}
        cue = sfx.add("demo", "marker.highlighter", .5, target="label")
        composition = Path(cue["composition"])
        self.assertEqual(composition, self.project / "output/motion/index.html")
        self.assertEqual(store.load(self.project)["composition"], "output/motion")
        self.assertEqual({path.relative_to(legacy): path.read_bytes()
                          for path in legacy.rglob("*") if path.is_file()}, before)
        relative = os.path.relpath(shared, composition.parent)
        text = composition.read_text()
        self.assertIn(f'src="{relative}"', text)
        self.assertIn(f"url({relative})", text)
        self.assertIn('data-sfx-target="label"', text)
        self.assertIn('class="clip"', text)
        self.assertEqual((composition.parent / "node_modules/local/runtime.js").read_text(),
                         "window.localRuntime = true;")
        self.assertTrue((composition.parent / cue["src"]).is_file())
        self.assertTrue((composition.parent / (cue["src"] + ".json")).is_file())
        self.assertEqual(shared.read_text(), "<svg/>")
        self.assertEqual(Path(cue["backup"]), self.project / ".tiktok/attempts/sfx-001")
        self.assertEqual(json.loads((Path(cue["backup"]) / "restore.json").read_text()),
                          {"composition": "output/motion"})

    def test_invalid_legacy_request_does_not_copy_or_rebind_composition(self):
        legacy = self.legacy_composition()
        before = (self.project / "project.json").read_bytes()
        for identifier, at, target in (("keyboard.KeyA", 2, None),
                                       ("marker.highlighter", 0, "missing")):
            with self.subTest(identifier=identifier), self.assertRaises(ValueError):
                sfx.add("demo", identifier, at, target=target)
        self.assertEqual((self.project / "project.json").read_bytes(), before)
        self.assertEqual(list((self.project / "output").iterdir()), [])
        self.assertEqual((legacy / "index.html").read_text(), self.original)

    def test_project_root_composition_copies_without_recursion_or_nested_ownership(self):
        index = self.project / "index.html"
        original = self.original.replace(
            "</div>", '<iframe src="output/motion/index.html"></iframe></div>')
        index.write_text(original)
        store.save(self.project / "meta.json", self.meta)
        data = store.load(self.project)
        data["composition"] = "."
        store.save(self.project / "project.json", data)
        source_bytes = self.source.read_bytes()
        cue = sfx.add("demo", "keyboard.KeyA", .2)
        directory = Path(cue["composition"]).parent
        self.assertEqual(directory, self.project / ".tiktok/attempts/motion-001")
        self.assertEqual(store.output_dir(directory), self.project / "output")
        self.assertEqual(store.load(self.project)["composition"], ".tiktok/attempts/motion-001")
        self.assertEqual(index.read_text(), original)
        self.assertEqual(self.source.read_bytes(), source_bytes)
        self.assertEqual(json.loads((self.project / "meta.json").read_text()), self.meta)
        self.assertEqual((directory / "output/motion/index.html").read_text(), self.original)
        self.assertFalse((directory / ".tiktok/attempts/motion-001").exists())
        self.assertFalse((directory / "project.json").exists())
        self.assertFalse((directory / ".tiktok").exists())
        self.assertTrue((directory / cue["src"]).is_file())
        self.assertIn('class="clip"', (directory / "index.html").read_text())

    def test_failed_legacy_sfx_write_does_not_rebind_or_modify_original(self):
        legacy = self.legacy_composition()
        before = (self.project / "project.json").read_bytes()
        with patch.object(sfx, "_copy", side_effect=OSError("copy failed")):
            with self.assertRaisesRegex(OSError, "copy failed"):
                sfx.add("demo", "keyboard.KeyA", 0)
        self.assertEqual((self.project / "project.json").read_bytes(), before)
        self.assertEqual((legacy / "index.html").read_text(), self.original)
        self.assertEqual(json.loads((legacy / "meta.json").read_text()), self.meta)
        self.assertFalse((legacy / "assets").exists())

    def test_cli_list_filter_preserves_html(self):
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.main(["sfx", "list", "--category", "keyboard"]), 0)
        self.assertEqual([item["id"] for item in json.loads(output.getvalue())], ["keyboard.KeyA"])
        self.assertEqual(self.index.read_text(), self.original)
        self.assertEqual(json.loads((self.directory / "meta.json").read_text()), self.meta)

    def test_add_backs_up_preserves_and_updates_audio(self):
        old = store.record(self.project, self.index)
        with redirect_stdout(io.StringIO()) as output, patch.object(cli, "run") as run:
            self.assertEqual(cli.main(["sfx", "add", "demo", "keyboard.KeyA", "--at", ".2", "--volume", ".4"]), 0)
        run.assert_not_called()
        cue = json.loads(output.getvalue())
        backup = Path(cue["backup"])
        self.assertEqual(backup, self.project / ".tiktok/attempts/sfx-001")
        self.assertFalse((self.project / "backups").exists())
        self.assertEqual((backup / "index.html").read_text(), self.original)
        self.assertEqual(json.loads((backup / "meta.json").read_text()), self.meta)
        text = self.index.read_text()
        self.assertIn('class="clip"', text)
        self.assertIn('data-start="0.2" data-duration="0.1" data-volume="0.4"', text)
        start = text.index("\n<audio")
        end = text.index("</audio>\n", start) + len("</audio>\n")
        self.assertEqual(text[:start] + text[end:], self.original)
        self.assertFalse(store.intact(self.project, old))
        meta = json.loads((self.directory / "meta.json").read_text())
        self.assertTrue(meta["creative"]["preserve"])
        self.assertTrue(meta["audio"]["sfx"])
        self.assertEqual(meta["production"]["audio"], "sfx")
        self.assertIn(self.directory / cue["src"], store.composition_inputs(self.directory))
        provenance = json.loads((self.directory / (cue["src"] + ".json")).read_text())
        self.assertEqual(provenance["license"], "CC0")
        self.assertEqual(provenance["source"], "synthetic")
        self.assertEqual(provenance["id"], "keyboard.KeyA")

    def test_repeated_key_events_have_distinct_ids_and_shared_asset(self):
        first = sfx.add("demo", "keyboard.KeyA", 0)
        second = sfx.add("demo", "keyboard.KeyA", .2)
        self.assertEqual(Path(second["backup"]), self.project / ".tiktok/attempts/sfx-002")
        self.assertNotEqual(first["cue_id"], second["cue_id"])
        self.assertEqual(first["src"], second["src"])
        self.assertEqual(self.index.read_text().count('class="clip"'), 2)
        self.assertIn(first["cue_id"], (Path(second["backup"]) / "index.html").read_text())

    def test_hidden_imported_composition_stays_in_place_with_provenance(self):
        imported = self.project / ".tiktok/attempts/import-001"
        imported.parent.mkdir(parents=True)
        self.directory.rename(imported)
        data = store.load(self.project)
        data["composition"] = str(imported.relative_to(self.project))
        store.save(self.project / "project.json", data)
        cue = sfx.add("demo", "keyboard.KeyA", .2)
        self.assertEqual(Path(cue["composition"]), imported / "index.html")
        self.assertEqual(store.load(self.project)["composition"], ".tiktok/attempts/import-001")
        self.assertTrue((imported / cue["src"]).is_file())
        self.assertEqual((Path(cue["backup"]) / "index.html").read_text(), self.original)
        self.assertEqual(list((self.project / "output").iterdir()), [])

    def test_generated_mp3_can_be_added_with_provider_provenance(self):
        generated = self.library / "generated"
        generated.mkdir()
        (generated / "whoosh.mp3").write_bytes(b"synthetic MP3")
        self.sounds.append({"id": "whoosh", "file": "generated/whoosh.mp3", "duration": .7,
                            "category": "transition", "source": "ElevenLabs",
                            "license": "ElevenLabs terms; rights depend on subscription",
                            "model_id": "eleven_text_to_sound_v2", "prompt": "A whoosh"})
        self.save_catalog()
        cue = sfx.add("demo", "whoosh", .2)
        self.assertTrue(cue["src"].endswith(".mp3"))
        provenance = json.loads((self.directory / (cue["src"] + ".json")).read_text())
        self.assertEqual(provenance["source"], "ElevenLabs")
        self.assertEqual(provenance["prompt"], "A whoosh")

    def test_rejects_invalid_timing_volume_and_unknown_id_without_edits(self):
        for identifier, at, volume in [
            ("keyboard.KeyA", -.1, 1), ("keyboard.KeyA", float("nan"), 1),
            ("keyboard.KeyA", float("inf"), 1), ("keyboard.KeyA", 1.95, 1),
            ("keyboard.KeyA", 0, float("nan")), ("keyboard.KeyA", 0, 1.1),
            ("keyboard.KeyA", 0, -1), ("../key", 0, 1),
        ]:
            with self.subTest(identifier=identifier, at=at, volume=volume), self.assertRaises(ValueError):
                sfx.add("demo", identifier, at, volume)
        self.assertEqual(self.index.read_text(), self.original)
        self.assertFalse((self.directory / "assets").exists())
        sfx.add("demo", "keyboard.KeyA", 1.9)

    def test_rejects_catalog_traversal_absolute_and_symlink_escape(self):
        outside = self.root / "outside.wav"
        outside.write_bytes(b"outside")
        (self.library / "escape.wav").symlink_to(outside)
        for filename in ["../../../outside.wav", str(outside), "escape.wav"]:
            self.sounds[0]["file"] = filename
            self.save_catalog()
            with self.subTest(filename=filename), self.assertRaisesRegex(ValueError, "escapes"):
                sfx.catalog()

    def test_rejects_invalid_catalog_duration_and_duplicate_id(self):
        for duration in [0, -1, float("nan"), "0.2", True]:
            self.sounds[0]["duration"] = duration
            self.save_catalog()
            with self.subTest(duration=duration), self.assertRaises(ValueError):
                sfx.catalog()
        self.sounds[0]["duration"] = .1
        self.sounds[1]["id"] = self.sounds[0]["id"]
        self.save_catalog()
        with self.assertRaisesRegex(ValueError, "duplicate"):
            sfx.catalog()

    def test_destination_symlink_cannot_escape_composition(self):
        (self.directory / "assets").symlink_to(self.root, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "escapes"):
            sfx.add("demo", "keyboard.KeyA", 0)
        self.assertEqual(self.index.read_text(), self.original)

    def test_marker_pairs_target_on_registered_timeline(self):
        cue = sfx.add("demo", "marker.highlighter", .5, target="label")
        text = self.index.read_text()
        self.assertIn('#label:dir(rtl)::after', text)
        self.assertIn('window.__timelines["main"].fromTo(target', text)
        self.assertIn('duration:0.5,ease:"none"},0.5)', text)
        self.assertGreater(text.index(".fromTo"), text.index("gsap.timeline"))
        self.assertEqual(cue["target"], "label")
        with self.assertRaisesRegex(ValueError, "already"):
            sfx.add("demo", "marker.highlighter", 1, target="label")

    def test_marker_rejects_missing_unsafe_duplicate_outside_or_nonmarker_targets(self):
        for identifier, target, text in [
            ("keyboard.KeyA", "label", self.original),
            ("marker.highlighter", "absent", self.original),
            ("marker.highlighter", "label);alert(1)", self.original),
            ("marker.highlighter", "label", self.original.replace("</div>", '<span id="label"></span></div>')),
            ("marker.highlighter", "outside", self.original.replace("</body>", '<span id="outside"></span></body>')),
            ("marker.highlighter", "label", self.original.replace("gsap.timeline", "other")),
            ("marker.highlighter", "label", self.original.replace("{main:", "{different:")),
        ]:
            self.index.write_text(text)
            with self.subTest(identifier=identifier, target=target), self.assertRaises(ValueError):
                sfx.add("demo", identifier, 0, target=target)
            self.assertEqual(self.index.read_text(), text)

    def test_marker_audio_alone_does_not_require_gsap(self):
        self.index.write_text(self.original.replace("gsap.timeline", "other"))
        sfx.add("demo", "marker.highlighter", 0)
        self.assertNotIn("--hf-highlight-scale", self.index.read_text())

    def test_marker_runtime_waits_for_fonts_and_preserves_position(self):
        for asynchronous in (False, True):
            for position in ("static", "absolute", "relative", "fixed", "sticky"):
                with self.subTest(asynchronous=asynchronous, position=position):
                    original_script = "window.__timelines={main:gsap.timeline({paused:true})};"
                    registration = original_script
                    if asynchronous:
                        registration = "document.fonts.ready.then(function () {" + registration + "});"
                    self.index.write_text(self.original.replace(original_script, registration))
                    sfx.add("demo", "marker.highlighter", .5, target="label")
                    text = self.index.read_text()
                    self.assertNotIn("position:relative", text)
                    scripts = re.findall(r"<script>(.*?)</script>", text, re.S)
                    harness = """
import assert from "node:assert/strict";
const calls = [];
const target = {style:{position:POSITION, left:"120px", top:"75px"}};
globalThis.window = {};
let ready;
globalThis.document = {
  fonts: {ready:new Promise(resolve => {ready=resolve})},
  getElementById: id => {assert.equal(id, "label"); return target}
};
globalThis.getComputedStyle = element => ({position:element.style.position});
globalThis.gsap = {timeline: () => ({fromTo:(...args) => calls.push(args)})};
SCRIPTS
assert.equal(calls.length, 0);
ready();
await document.fonts.ready;
assert.equal(calls.length, 1);
assert.equal(calls[0][0], target);
assert.deepEqual(calls[0].slice(1), [
  {"--hf-highlight-scale":0}, {"--hf-highlight-scale":1,duration:.5,ease:"none"}, .5
]);
assert.equal(target.style.position, POSITION === "static" ? "relative" : POSITION);
assert.equal(target.style.left, "120px");
assert.equal(target.style.top, "75px");
"""
                    harness = harness.replace("POSITION", json.dumps(position)).replace("SCRIPTS", "\n".join(scripts))
                    result = subprocess.run(["bun", "--eval", harness], capture_output=True, text=True)
                    self.assertEqual(result.returncode, 0, result.stderr)

    def test_template_contents_are_not_marker_targets_or_live_duplicates(self):
        self.index.write_text(self.original.replace(
            "</div>", '<template><span id="inert">Hidden</span><span id="label">Copy</span></template></div>'))
        with self.assertRaisesRegex(ValueError, "unique simple element ID"):
            sfx.add("demo", "marker.highlighter", 0, target="inert")
        sfx.add("demo", "marker.highlighter", 0, target="label")

    def test_stale_motion_bindings_are_rejected_before_mutation(self):
        data = store.load(self.project)
        attempt = store.begin(self.project, data, "edit", [self.source])
        edited = attempt / "master.mp4"
        edited.write_bytes(b"edited source")
        store.finish(self.project, data, "edit", [edited], edited)
        data["motion_input"] = store.record(self.project, edited)
        data["motion_dependency"] = "edit"
        data["motion_attempt"] = data["stages"]["edit"]["attempt"]
        for changes in [
            {"motion_input": store.record(self.project, self.source)},
            {"motion_dependency": None},
            {"motion_attempt": "revisions/r001/edit/a000"},
            {"motion_input": {**data["motion_input"], "sha256": "old"}},
        ]:
            with self.subTest(changes=changes):
                store.save(self.project / "project.json", {**data, **changes})
                with self.assertRaisesRegex(ValueError, "older edit"):
                    sfx.add("demo", "keyboard.KeyA", 0)
                self.assertEqual(self.index.read_text(), self.original)
                self.assertFalse((self.directory / "assets").exists())
                self.assertFalse((self.project / "backups").exists())
        store.save(self.project / "project.json", data)
        sfx.add("demo", "keyboard.KeyA", 0)

if __name__ == "__main__":
    unittest.main()
