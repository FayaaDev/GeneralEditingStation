import argparse
import io
from contextlib import redirect_stdout
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fayaaeditor import cli
from fayaaeditor.projects import store


class LayoutTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.project = store.create("demo", "recording", self.root)
        self.media = self.project / "source/footage.mp4"
        self.media.write_bytes(b"original video")
        store.add_source(self.project, self.media)
        self.args = argparse.Namespace(project=str(self.project), srt=None, model=None)
        self.captions = self.project / "output/edit/captions.srt"
        self.captions.parent.mkdir(parents=True, exist_ok=True)
        self.captions.write_text("1\n00:00:00,000 --> 00:00:01,000\nCorrected\n")
        self.enterContext(redirect_stdout(io.StringIO()))

    def burn(self, *args):
        copied = Path(args[2])
        copied.with_name("master-subtitled.mp4").write_bytes(b"captioned video")

    def test_corrected_captions_are_reused_and_old_outputs_preserved(self):
        with patch.object(cli, "module", side_effect=self.burn), patch.object(cli, "model_path") as model:
            cli.subtitles(self.args)
            first = store.load(self.project)["stages"]["subtitles"]
            self.captions.write_text(self.captions.read_text().replace("Corrected", "Revised"))
            cli.subtitles(self.args)
        model.assert_not_called()
        data = store.load(self.project)
        self.assertTrue(store.stage_valid(self.project, data, "subtitles"))
        self.assertEqual((self.project / "output/review.mp4").read_bytes(), b"captioned video")
        self.assertIn("Corrected", (self.project / first["attempt"] / "master.srt").read_text())
        self.assertIn("Revised", self.captions.read_text())
        self.assertEqual({p.name for p in self.project.iterdir()},
                          {"source", "output", "project.json", "AGENTS.md", ".tiktok"})
        self.assertEqual(first["attempt"], ".tiktok/attempts/subtitles-001")
        self.assertEqual(data["stages"]["subtitles"]["attempt"], ".tiktok/attempts/subtitles-002")
        self.assertEqual({p.name for p in (self.project / "output").iterdir()}, {"edit", "review.mp4"})

    def test_changed_timeline_requires_explicit_reconciled_captions(self):
        with patch.object(cli, "module", side_effect=self.burn):
            cli.subtitles(self.args)
        replacement = self.root / "replacement.mp4"
        replacement.write_bytes(b"different timeline")
        store.add_source(self.project, replacement)
        with patch.object(cli, "module") as engine:
            with self.assertRaisesRegex(ValueError, "different timeline"):
                cli.subtitles(self.args)
        engine.assert_not_called()
        self.assertEqual((self.project / "output/review.mp4").read_bytes(), b"captioned video")
        self.args.srt = str(self.captions)
        with patch.object(cli, "module", side_effect=self.burn):
            cli.subtitles(self.args)
        self.assertTrue(store.stage_valid(self.project, store.load(self.project), "subtitles"))

    def test_failed_burn_preserves_captions_and_latest_review(self):
        with patch.object(cli, "module", side_effect=self.burn):
            cli.subtitles(self.args)
        previous = self.project / store.load(self.project)["stages"]["subtitles"]["attempt"]
        corrected = self.root / "new.srt"
        corrected.write_text("New captions")
        self.args.srt = str(corrected)
        before = self.captions.read_bytes()
        with patch.object(cli, "module", side_effect=ValueError("burn failed")):
            with self.assertRaisesRegex(ValueError, "burn failed"):
                cli.subtitles(self.args)
        self.assertEqual(self.captions.read_bytes(), before)
        self.assertTrue((previous / "master-subtitled.mp4").exists())
        self.assertEqual((self.project / "output/review.mp4").read_bytes(), b"captioned video")
        self.assertEqual(store.load(self.project)["stages"]["subtitles"]["status"], "failed")

    def test_failed_replacement_does_not_rebind_old_captions_to_new_timeline(self):
        with patch.object(cli, "module", side_effect=self.burn):
            cli.subtitles(self.args)
        replacement = self.root / "replacement.mp4"
        replacement.write_bytes(b"different timeline")
        store.add_source(self.project, replacement)
        reconciled = self.root / "reconciled.srt"
        reconciled.write_text(self.captions.read_text().replace("Corrected", "Reconciled"))
        self.args.srt = str(reconciled)
        with patch.object(cli, "module", side_effect=ValueError("burn failed")):
            with self.assertRaisesRegex(ValueError, "burn failed"):
                cli.subtitles(self.args)
        self.args.srt = None
        with patch.object(cli, "module") as engine:
            with self.assertRaisesRegex(ValueError, "different timeline"):
                cli.subtitles(self.args)
        engine.assert_not_called()
        self.assertIn("Corrected", self.captions.read_text())
        self.args.srt = str(reconciled)
        with patch.object(cli, "module", side_effect=self.burn):
            cli.subtitles(self.args)
            self.args.srt = None
            cli.subtitles(self.args)
        self.assertIn("Reconciled", self.captions.read_text())

    def test_convenience_copy_failure_does_not_replace_previous_file(self):
        destination = self.project / "output/final.mp4"
        destination.write_bytes(b"previous approved export")
        previous = set(destination.parent.iterdir())

        def interrupted(source, target):
            Path(target).write_bytes(b"incomplete")
            raise OSError("disk full")

        with patch.object(cli.shutil, "copyfile", side_effect=interrupted):
            with self.assertRaisesRegex(OSError, "disk full"):
                cli.publish_file(self.media, destination)
        self.assertEqual(destination.read_bytes(), b"previous approved export")
        self.assertEqual(set(destination.parent.iterdir()), previous)

    def test_internal_artifacts_and_run_registry_follow_simple_owner(self):
        from fayaaeditor.rendering import manifest, production, trace
        from fayaaeditor.review import paths
        from fayaaeditor.timing import cache

        composition = self.project / "output/motion"
        composition.mkdir()
        (composition / "index.html").write_text("<html></html>")
        internal = self.project / ".tiktok"
        self.assertEqual(Path(production.prod_dir(str(composition))), internal / "production")
        self.assertEqual(Path(trace.trace_path(str(composition))), internal / "production/trace.json")
        brief = {"delivery": {"file": "renders/video.mp4"}}
        self.assertEqual(Path(production.delivery_path(str(composition), brief)),
                         internal / "renders/video.mp4")
        self.assertEqual(paths.artifact_dir("review", "review", "review", str(composition)),
                         str(internal / "review"))
        self.assertTrue(Path(cache.timing_path_for(str(self.media))).is_relative_to(internal))
        digest = trace.composition_hash(str(composition))
        evidence = internal / "production/trace.json"
        evidence.parent.mkdir()
        evidence.write_text("{}")
        self.assertEqual(trace.composition_hash(str(composition)), digest)
        manifest.register_project(str(self.root), "different-id", str(composition))
        manifest.create_run(str(self.root), "different-id", "run-1", "r001", str(composition))
        self.assertTrue(Path(manifest.project_path(str(self.root), "different-id")).is_relative_to(
            internal / "runs"))
        self.assertEqual(len(manifest.list_runs(str(self.root))), 1)
        self.assertEqual({p.name for p in (self.project / "output").iterdir()}, {"edit", "motion"})

    def test_unmarked_manifest_keeps_internal_artifacts_in_output(self):
        from fayaaeditor.rendering import production, trace
        data = store.load(self.project)
        data.pop("layout")
        store.save(self.project / "project.json", data)
        self.assertEqual(Path(production.prod_dir(str(self.project))), self.project / "output/production")
        self.assertEqual(Path(trace.trace_path(str(self.project))), self.project / "output/production/trace.json")

    def test_normal_help_hides_stage_commands_but_advanced_dispatch_works(self):
        text = cli.build_parser().format_help()
        self.assertNotIn("    transcribe ", text)
        for name in ("audio", "transcribe", "edit", "motion", "subtitles", "inspect", "bind"):
            with self.subTest(name=name), patch.object(cli, name) as action:
                arguments = ["advanced", name, str(self.project)]
                if name == "bind":
                    arguments.append(str(self.media))
                self.assertEqual(cli.main(arguments), 0)
                action.assert_called_once()


if __name__ == "__main__":
    unittest.main()
