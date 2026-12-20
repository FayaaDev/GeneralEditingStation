"""Analysis writes belong to output; historical evidence stays readable."""
import json
import io
import os
from contextlib import redirect_stdout
from pathlib import Path
import tempfile
import unittest
from unittest import mock
from types import SimpleNamespace

from fayaaeditor.costgate import gate
from fayaaeditor.narration import plan
from fayaaeditor.reference import analyzer as reference
from fayaaeditor.reference import cli as reference_cli
from fayaaeditor.review import analyzer, cli, ffmpeg_skill, inputs, paths, revision, vision


class OutputPathsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.project = self.root / "managed"
        self.composition = self.project / "edit" / "motion"
        self.composition.mkdir(parents=True)
        (self.project / "project.json").write_text("{}")
        self.output = self.project / "output"
        self.cwd = Path.cwd()
        self.addCleanup(os.chdir, self.cwd)
        os.chdir(self.composition)

    def test_managed_cwd_owns_logical_gate_and_reference(self):
        (self.composition / "logical").mkdir()
        self.assertIsNone(paths.project_context("logical"))
        doc = gate.build_gate({"items": []}, {"prices": {}}, "logical", "2026-01-01")
        state, report = gate.save_gate(doc)
        self.assertTrue(Path(state).is_relative_to(self.output))
        self.assertTrue(Path(report).is_relative_to(self.output))
        self.assertEqual(doc, gate.load_gate(doc["gate_id"]))
        profile = reference.analyze(manual={"observed": {}}, reference_id="logical")
        saved = reference.save_profile(profile)
        self.assertTrue(Path(saved).is_relative_to(self.output))
        self.assertEqual(profile, reference.load_profile("logical"))

    def test_explicit_project_owns_artifacts_from_other_cwd(self):
        os.chdir(self.root)
        project = str(self.composition)
        for path in (cli._proposals_path("key", 1, project),
                     cli._reports_base("key", 1, project),
                     vision.inputs_dir(project),
                     ffmpeg_skill.evidence_path(project),
                     ffmpeg_skill.look_evidence_path(project)):
            self.assertTrue(Path(path).is_relative_to(self.output), path)
        revision.get_or_init_state(project)
        self.assertTrue((self.output / "review/state").is_dir())
        doc = gate.build_gate({"items": []}, {"prices": {}}, project, "2026-01-01")
        self.assertTrue(Path(gate.save_gate(doc)[0]).is_relative_to(self.output))
        self.assertEqual(doc, gate.load_gate(doc["gate_id"], project))

    def test_read_only_inspection_creates_no_outputs(self):
        revision.load_state_view(str(self.composition))
        reference.load_profile("missing")
        gate.load_gate("missing")
        cli._load_latest_proposals("missing", str(self.composition))
        self.assertFalse(self.output.exists())

    def test_managed_explicit_output_cannot_escape(self):
        project = str(self.composition)
        self.assertEqual(str(self.output / "critic"),
                         paths.check_output(self.output / "critic", project))
        with self.assertRaises(ValueError):
            paths.check_output(self.root / "elsewhere", project)
        self.assertFalse(self.output.exists())

    def test_render_readers_find_owned_output_and_keep_old_fallback(self):
        legacy = self.composition / "renders" / "video.mp4"
        legacy.parent.mkdir()
        legacy.touch()
        self.assertEqual(str(legacy), inputs.discover_render(str(self.composition)))
        self.output.mkdir()
        rendered = self.output / "review.mp4"
        rendered.touch()
        self.assertEqual(str(rendered), inputs.discover_render(str(self.composition)))
        self.assertEqual(str(rendered), plan._render_path(str(self.composition)))

    def test_historical_global_reads_do_not_migrate_or_write(self):
        legacy = self.root / "old-state"
        legacy.mkdir()
        project = str(self.composition)
        key = revision.state_key(project)
        old = {"project_dir": project, "revision": 7, "content_hash": "saved", "history": []}
        (legacy / (key + ".json")).write_text(json.dumps(old))
        # Simulate the old package default without writing into the checkout.
        with mock.patch.multiple(revision, _STATE_DIR=str(legacy), _DEFAULT_STATE_DIR=str(legacy)):
            self.assertEqual(old, revision.load_state_view(project))
            self.assertFalse(self.output.exists())
            revision.record_audit(project, {"action": "test"})
            self.assertEqual(old, json.loads((legacy / (key + ".json")).read_text()))
            self.assertTrue((self.output / "review/state" / (key + ".json")).is_file())

    def test_historical_gate_and_reference_are_read_fallbacks(self):
        legacy = self.root / "old-data"
        legacy.mkdir()
        doc = gate.build_gate({"items": []}, {"prices": {}}, "logical", "2026-01-01")
        (legacy / (doc["gate_id"] + ".json")).write_text(json.dumps(doc))
        profile = reference.analyze(manual={"observed": {}}, reference_id="style")
        (legacy / "style.json").write_text(json.dumps(profile))
        with mock.patch.multiple(gate, _STATE_DIR=str(legacy), _DEFAULT_STATE_DIR=str(legacy)):
            self.assertEqual(doc, gate.load_gate(doc["gate_id"]))
        with mock.patch.multiple(reference, _PROFILE_DIR=str(legacy), _DEFAULT_PROFILE_DIR=str(legacy)):
            self.assertEqual(profile, reference.load_profile("style"))
        self.assertFalse(self.output.exists())

    def test_timing_readers_prefer_owner_output_and_keep_legacy(self):
        project = str(self.composition)
        timing = {"schema_version": 1, "provider": "elevenlabs", "audio_duration_ms": 1000,
                  "words": [{"word": "hello", "start_ms": 0, "end_ms": 500,
                             "confidence": None}]}
        old = self.composition / "word-timings.json"
        old.write_text(json.dumps(timing))
        self.assertEqual(str(old), inputs.discover_timings(project))
        self.output.mkdir()
        current = self.output / "word-timings.json"
        current.write_text(json.dumps(timing))
        captions = [{"start_ms": 0, "end_ms": 500, "text": "hello"}]
        (self.output / "captions.json").write_text(json.dumps({"captions": captions}))
        (self.output / "narration.mp3").touch()
        doc, path, error = analyzer._load_word_timings(project)
        self.assertEqual(timing, doc)
        self.assertEqual(str(current), path)
        self.assertIsNone(error)
        self.assertEqual(str(current), inputs.discover_timings(project))
        self.assertEqual(captions, analyzer._load_captions(project, SimpleNamespace(html=""))[0])
        self.assertEqual(str(self.output / "narration.mp3"), plan._narration_audio(project))

    def test_approval_of_legacy_proposal_writes_only_owned_copy(self):
        legacy = self.root / "old-proposals"
        legacy.mkdir()
        project = str(self.composition)
        key = revision.state_key(project)
        data = {"revision": 1, "proposals": [{"id": "p", "status": "pending"}]}
        saved = legacy / (key + "-rev1.json")
        saved.write_text(json.dumps(data))
        with mock.patch.multiple(cli, _PROPOSALS=str(legacy), _DEFAULT_PROPOSALS=str(legacy)):
            self.assertEqual(0, cli._decide(SimpleNamespace(project=project, proposal=["p"], index=[]),
                                             "approved"))
        self.assertEqual(data, json.loads(saved.read_text()))
        owned = self.output / "review/proposals" / saved.name
        self.assertEqual("approved", json.loads(owned.read_text())["proposals"][0]["status"])

    def test_bare_composition_input_and_bare_managed_cost_input(self):
        os.chdir(self.project)
        bare = self.project / "composition"
        bare.mkdir()
        (bare / "index.html").touch()
        self.assertTrue(Path(cli._reports_base("key", 1, "composition")).is_relative_to(self.output))
        self.assertEqual("composition", paths.project_context("composition"))
        os.chdir(self.root)
        doc = gate.build_gate({"items": []}, {"prices": {}}, "managed", "2026-01-01")
        self.assertTrue(Path(gate.save_gate(doc)[0]).is_relative_to(self.output))

    def test_root_logical_id_does_not_invent_a_project_path(self):
        os.chdir(self.root)
        doc = gate.build_gate({"items": []}, {"prices": {}}, "logical", "2026-01-01")
        saved, _ = gate.save_gate(doc)
        self.assertTrue(Path(saved).is_relative_to(self.root / "output"))
        self.assertFalse((self.root / "logical").exists())

    def test_reference_show_and_list_accept_explicit_owner_from_workspace(self):
        manual = self.project / "source" / "notes.json"
        manual.parent.mkdir()
        manual.write_text(json.dumps({"observed": {}}))
        os.chdir(self.root)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(0, reference_cli.main(["analyze", "--manual", str(manual), "--id", "style"]))
        self.assertTrue((self.output / "reference/profiles/style.json").is_file())
        text = io.StringIO()
        with redirect_stdout(text):
            self.assertEqual(0, reference_cli.main(["show", "style", "--project", str(self.project)]))
            self.assertEqual(0, reference_cli.main(["list", "--project", str(self.project)]))
        self.assertIn("Reference: style", text.getvalue())
        self.assertIn("\nstyle\n", text.getvalue())
        elsewhere = self.root / "manual.json"
        elsewhere.write_text(json.dumps({"observed": {}}))
        with redirect_stdout(io.StringIO()):
            self.assertEqual(0, reference_cli.main(["analyze", "--manual", str(elsewhere), "--id", "explicit",
                                                   "--project", str(self.project)]))
        self.assertTrue((self.output / "reference/profiles/explicit.json").is_file())
        self.assertFalse((self.root / "output").exists())


if __name__ == "__main__":
    unittest.main()
