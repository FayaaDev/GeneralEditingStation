import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fayaaeditor.projects import store


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.project = store.create("demo", "recording", self.root)
        self.source = self.root / "source.mp4"
        self.source.write_bytes(b"synthetic-media")
        self.imported = store.add_source(self.project, self.source)

    def complete(self, name, dependency=None):
        data = store.load(self.project)
        directory = store.begin(self.project, data, name, [self.imported], [dependency] if dependency else [])
        output = directory / "output.mp4"
        output.write_bytes(b"output")
        store.finish(self.project, data, name, [output], output)
        return data, output

    def test_new_project_has_exact_schema_two_layout(self):
        data = store.load(self.project)
        self.assertEqual(data["schema_version"], 2)
        self.assertEqual(data["layout"], "simple")
        self.assertEqual({path.name for path in self.project.iterdir()},
                         {"source", "output", ".tiktok", "project.json", "AGENTS.md"})
        instructions = (self.project / "AGENTS.md").read_text()
        for phrase in ("رسم توضيحي", "مثال", "subject-specific examples",
                       "AI-sounding statements", "on-screen text must convey actual video content",
                       "Kinetic Typography is explicitly text-led",
                       "synchronized to voiceover; graphics support the text"):
            self.assertIn(phrase, instructions)
        self.assertEqual(data["brand"], "neutral")
        self.assertNotIn("Favor illustrations and imagery over text", instructions)
        self.assertEqual(store.source_dir(self.project, data), self.project / "source")
        self.assertEqual(store.intake_dir(self.project, data), self.project / "source")
        self.assertEqual(store.edit_dir(self.project, data), self.project / "output/edit")
        self.assertEqual(store.revision_dir(self.project, data), self.project / ".tiktok/revisions/r001")
        self.assertEqual(self.imported, self.project / "source/source.mp4")
        self.assertEqual(self.source.read_bytes(), self.imported.read_bytes())

    def test_schema_two_attempts_preserve_previous_outputs_on_failure(self):
        data, previous = self.complete("audio")
        self.assertEqual(previous.parent, self.project / ".tiktok/attempts/audio-001")
        directory = store.begin(self.project, data, "audio", [self.imported])
        self.assertEqual(directory, self.project / ".tiktok/attempts/audio-002")
        store.fail(self.project, data, "audio", "interrupted")
        self.assertEqual(previous.read_bytes(), b"output")
        self.assertFalse(store.stage_valid(self.project, store.load(self.project), "audio"))
        self.assertEqual({path.name for path in self.project.iterdir()},
                          {"source", "output", ".tiktok", "project.json", "AGENTS.md"})

    def test_tutorial_is_loadable_but_cannot_be_created(self):
        with self.assertRaisesRegex(ValueError, "Workflow must be one of: recording, kinetic-typography, kdenlive"):
            store.create("retired", "tutorial", self.root)
        self.assertFalse((self.root / "projects/retired").exists())
        data = store.load(self.project)
        data["workflow"] = "tutorial"
        store.save(self.project / "project.json", data)
        self.assertEqual(store.load(self.project)["workflow"], "tutorial")

    def test_schema_one_source_attempt_and_lock_paths_remain_supported(self):
        project = store.create("legacy", "recording", self.root)
        data = store.load(project)
        data["schema_version"] = 1
        store.save(project / "project.json", data)
        for folder in ("record", "sources", "brief", "recording", "revisions/r001"):
            (project / folder).mkdir(parents=True, exist_ok=True)
        self.assertEqual(store.source_dir(project, data), project / "sources")
        self.assertEqual(store.intake_dir(project, data), project / "record")
        self.assertEqual(store.revision_dir(project, data), project / "revisions/r001")
        self.assertEqual(store.edit_dir(project, data), project / "output/edit")
        imported = store.add_source(project, self.source)
        self.assertEqual(imported, project / "sources/source.mp4")
        with store.locked(project):
            self.assertTrue((project / ".tiktok.lock").is_file())
            self.assertFalse((project / ".tiktok/lock").exists())
        attempt = store.begin(project, data, "audio", [imported])
        self.assertEqual(attempt, project / "output/audio-001")
        output = attempt / "output.mp4"
        output.write_bytes(b"legacy output")
        store.finish(project, data, "audio", [output], output)
        self.assertTrue(store.stage_valid(project, store.load(project), "audio"))
        self.assertEqual(store.load(project)["schema_version"], 1)
        self.assertFalse((project / ".tiktok.lock").exists())

    def test_both_schemas_preserve_legacy_outputs_and_saved_edit_files(self):
        for schema in (1, 2):
            with self.subTest(schema=schema):
                project = store.create(f"preserved-{schema}", "recording", self.root)
                data = store.load(project)
                data["schema_version"] = schema
                data.pop("layout")
                store.save(project / "project.json", data)
                legacy = (project / "edit" if schema == 2
                          else store.revision_dir(project, data) / "edit")
                legacy.mkdir(parents=True)
                for filename in ("edl.json", "captions.srt"):
                    (legacy / filename).write_text("saved creative work")
                    self.assertEqual(store.saved_edit(project, data, filename), legacy / filename)
                self.assertEqual(store.saved_edit(project, data, "missing.json"),
                                 project / "output/edit/missing.json")
                old_attempt = store.revision_dir(project, data) / "audio/a001"
                old_attempt.mkdir(parents=True)
                old_media = old_attempt / "clean.mp4"
                old_media.write_bytes(b"previous output")
                data["stages"]["audio"] = {
                    "status": "complete", "attempt": str(old_attempt.relative_to(project)),
                    "source": None, "inputs": [], "outputs": [store.record(project, old_media)],
                    "dependencies": {}, "media": str(old_media.relative_to(project)),
                }
                self.assertTrue(store.stage_valid(project, data, "audio"))
                fresh = store.begin(project, data, "audio", [])
                self.assertEqual(fresh, project / "output/audio-001")
                self.assertEqual(old_media.read_bytes(), b"previous output")
                self.assertEqual(data["history"][-1]["attempt"], str(old_attempt.relative_to(project)))
                for filename in ("edl.json", "captions.srt"):
                    self.assertEqual((legacy / filename).read_text(), "saved creative work")

    def test_output_attempts_skip_existing_files_and_directories(self):
        root = self.project / ".tiktok/attempts"
        root.mkdir()
        (root / "audio-001").write_bytes(b"user saved file")
        (root / "audio-002").mkdir()
        data = store.load(self.project)
        attempt = store.begin(self.project, data, "audio", [self.imported])
        self.assertEqual(attempt, root / "audio-003")
        self.assertEqual((root / "audio-001").read_bytes(), b"user saved file")

    def test_motion_uses_stable_directory_without_overwriting_saved_work(self):
        motion = store.next_output_dir(self.project, "motion")
        self.assertEqual(motion, self.project / "output/motion")
        motion.mkdir()
        saved = motion / "index.html"
        saved.write_text("saved motion")
        alternative = store.next_output_dir(self.project, "motion")
        self.assertEqual(alternative, self.project / ".tiktok/attempts/motion-001")
        alternative.mkdir()
        self.assertEqual(store.next_output_dir(self.project, "motion"),
                         self.project / ".tiktok/attempts/motion-002")
        self.assertEqual(saved.read_text(), "saved motion")

    def test_unmarked_schema_two_keeps_visible_numbered_layout(self):
        data = store.load(self.project)
        data.pop("layout")
        store.save(self.project / "project.json", data)
        self.assertEqual(store.work_dir(self.project), self.project / "output")
        for stage in ("audio", "transcribe", "motion", "import"):
            self.assertEqual(store.next_output_dir(self.project, stage),
                             self.project / f"output/{stage}-001")

    def test_output_dir_finds_nearest_managed_owner_without_creating_directories(self):
        composition = self.project / "legacy/composition"
        expected = self.project / "output"
        self.assertEqual(store.output_dir(composition), expected)
        self.assertEqual(store.work_dir(composition), self.project / ".tiktok")
        self.assertEqual(store.output_dir(composition / "assets/media.wav"), expected)
        standalone = self.root / "standalone"
        self.assertEqual(store.output_dir(standalone), standalone.resolve() / "output")
        self.assertEqual(store.work_dir(standalone), standalone.resolve() / "output")
        self.assertFalse(standalone.exists())
        nested = self.project / "nested"
        nested.mkdir()
        (nested / "project.json").write_text("{}")
        self.assertEqual(store.output_dir(nested / "composition"), nested / "output")
        self.assertFalse((nested / "output").exists())

    def test_changed_media_and_new_upstream_attempt_invalidate_downstream(self):
        self.complete("audio")
        data, output = self.complete("edit", "audio")
        self.assertTrue(store.stage_valid(self.project, data, "edit"))
        self.complete("audio")
        self.assertFalse(store.stage_valid(self.project, store.load(self.project), "edit"))
        self.assertEqual(output.read_bytes(), b"output")
        self.imported.write_bytes(b"changed")
        self.assertFalse(store.stage_valid(self.project, store.load(self.project), "audio"))

    def test_source_switch_and_conflict_are_explicit(self):
        self.complete("audio")
        other = self.root / "other.mp4"
        other.write_bytes(b"another")
        store.add_source(self.project, other)
        self.assertFalse(store.stage_valid(self.project, store.load(self.project), "audio"))
        self.source.write_bytes(b"conflicting")
        with self.assertRaises(ValueError):
            store.add_source(self.project, self.source)

    def test_inserting_predecessor_invalidates_existing_work(self):
        self.complete("edit")
        self.complete("subtitles", "edit")
        self.assertTrue(store.stage_valid(self.project, store.load(self.project), "subtitles"))
        self.complete("render", "edit")
        self.assertFalse(store.stage_valid(self.project, store.load(self.project), "subtitles"))
        self.complete("audio")
        self.assertFalse(store.stage_valid(self.project, store.load(self.project), "edit"))

    def test_switching_composition_invalidates_render_and_captions(self):
        data = store.load(self.project)
        data["composition"] = "composition-a"
        store.save(self.project / "project.json", data)
        self.complete("render")
        self.complete("subtitles", "render")
        data = store.load(self.project)
        data["composition"] = "composition-b"
        self.assertFalse(store.stage_valid(self.project, data, "render"))
        self.assertFalse(store.stage_valid(self.project, data, "subtitles"))

    def test_legacy_import_preserves_saved_html_and_ignored_media(self):
        legacy = self.root / "legacy"
        legacy.mkdir()
        (legacy / "index.html").write_text("<p>saved edit</p>")
        (legacy / "voice.wav").write_bytes(b"voice")
        (legacy / ".env").write_text("private")
        copied = store.import_legacy(self.project, legacy)
        self.assertEqual(copied, self.project / ".tiktok/attempts/import-001")
        self.assertEqual((copied / "index.html").read_bytes(), (legacy / "index.html").read_bytes())
        self.assertTrue((copied / "voice.wav").is_file())
        self.assertFalse((copied / ".env").exists())
        self.assertEqual(store.load(self.project)["composition"], str(copied.relative_to(self.project)))
        with self.assertRaisesRegex(ValueError, "already contains an imported project"):
            store.import_legacy(self.project, legacy)
        self.assertFalse((self.project / ".tiktok/attempts/import-002").exists())

    def test_added_composition_spec_invalidates_render_and_downstream(self):
        data = store.load(self.project)
        directory = self.project / "composition"
        directory.mkdir()
        html = directory / "index.html"
        html.write_text("<p>saved edit</p>")
        data["composition"] = "composition"
        attempt = store.begin(self.project, data, "render", [html, self.imported])
        output = attempt / "output.mp4"
        output.write_bytes(b"render")
        store.finish(self.project, data, "render", [output], output)
        self.complete("subtitles", "render")
        data = store.load(self.project)
        for excluded in ("output", ".tiktok", "renders", "production", "node_modules", ".git"):
            generated = directory / excluded
            generated.mkdir()
            (generated / "generated.json").write_text("{}")
        self.assertTrue(store.stage_valid(self.project, data, "render"))
        spec = directory / "spec.json"
        spec.write_text("{}")
        self.assertFalse(store.stage_valid(self.project, data, "render"))
        self.assertFalse(store.stage_valid(self.project, data, "subtitles"))
        spec.unlink()
        self.assertTrue(store.stage_valid(self.project, data, "render"))
        html.write_text("<p>changed edit</p>")
        self.assertFalse(store.stage_valid(self.project, data, "render"))

    def test_lock_rejects_concurrent_writer_and_cleans_up(self):
        with store.locked(self.project):
            self.assertTrue((self.project / ".tiktok/lock").is_file())
            self.assertFalse((self.project / ".tiktok.lock").exists())
            with self.assertRaises(ValueError):
                with store.locked(self.project):
                    pass
        self.assertFalse((self.project / ".tiktok/lock").exists())

    def test_project_paths_cannot_escape(self):
        with self.assertRaises(ValueError):
            store.local(self.project, "../secret")
        with self.assertRaises(ValueError):
            store.create("../escape", "recording", self.root)

    def test_interrupted_copy_does_not_publish_partial_source(self):
        source = self.root / "new.mp4"
        source.write_bytes(b"complete")
        def interrupted(_, destination):
            Path(destination).write_bytes(b"partial")
            raise OSError("disk full")
        before = (self.project / "project.json").read_bytes()
        with patch.object(store.shutil, "copyfile", side_effect=interrupted):
            with self.assertRaises(OSError):
                store.add_source(self.project, source)
        self.assertFalse((self.project / "source/new.mp4").exists())
        self.assertEqual((self.project / "project.json").read_bytes(), before)
        self.assertEqual(store.add_source(self.project, source).read_bytes(), b"complete")


if __name__ == "__main__":
    unittest.main()
