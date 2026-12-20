import argparse
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from fayaaeditor import cli
from fayaaeditor.projects import store


class InteractiveTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        for target in (cli, store):
            self.enterContext(patch.object(target, "ROOT", self.root))
        self.enterContext(patch.object(store.create, "__defaults__", (self.root,)))
        self.enterContext(patch.object(store.resolve, "__defaults__", (self.root,)))
        self.output = self.enterContext(redirect_stdout(io.StringIO()))
        self.error = self.enterContext(patch("sys.stderr", new_callable=io.StringIO))
        self.run = self.enterContext(patch.object(cli, "run"))

    def snapshot(self, project):
        self.output.seek(0)
        self.output.truncate()
        self.assertEqual(cli.main(["status", str(project), "--json"]), 0)
        return json.loads(self.output.getvalue())

    def test_bare_init_requires_a_terminal_without_creating_projects(self):
        with patch("sys.stdin.isatty", return_value=False):
            self.assertEqual(cli.main(["init"]), 1)
        self.assertIn("use tiktok init NAME", self.error.getvalue())
        self.assertFalse((self.root / "projects").exists())
        self.run.assert_not_called()

    def test_interactive_init_passes_runtime_and_preserves_caller_directory(self):
        with patch("sys.stdin.isatty", return_value=True), \
                patch("sys.stdout.isatty", return_value=True), \
                patch.object(cli.shutil, "which", return_value="/bin/bun"), \
                patch.object(cli.subprocess, "run") as child:
            self.assertEqual(cli.main(["init"]), 0)
        self.assertEqual(child.call_args.args[0],
                         ["bun", str(self.root / "src/fayaaeditor/interactive/index.tsx")])
        self.assertEqual(child.call_args.kwargs["env"]["TIKTOK_PYTHON"], sys.executable)
        self.assertEqual(child.call_args.kwargs["env"]["TIKTOK_ROOT"], str(self.root))
        self.assertNotIn("cwd", child.call_args.kwargs)

    def test_interactive_init_reports_missing_bun_and_child_failure(self):
        with patch("sys.stdin.isatty", return_value=True), \
                patch("sys.stdout.isatty", return_value=True):
            with patch.object(cli.shutil, "which", return_value=None):
                self.assertEqual(cli.main(["init"]), 1)
            self.assertIn("requires Bun", self.error.getvalue())
            with patch.object(cli.shutil, "which", return_value="/bin/bun"), \
                    patch.object(cli.subprocess, "run", side_effect=subprocess.CalledProcessError(2, ["bun"])):
                self.assertEqual(cli.main(["init"]), 1)
        self.assertFalse((self.root / "projects").exists())

    def test_list_json_and_empty_project_status_are_read_only(self):
        project = store.create("kinetic", "kinetic-typography")
        before = (project / "project.json").read_bytes()
        self.assertEqual(cli.main(["list", "--json"]), 0)
        self.assertEqual(json.loads(self.output.getvalue()), [
            {"name": "kinetic", "workflow": "kinetic-typography", "project": str(project)}])
        snapshot = self.snapshot(project)
        self.assertEqual(snapshot["stages"], {})
        for name in ("source", "composition", "captions", "review", "final"):
            self.assertIsNone(snapshot[name])
        self.assertEqual((project / "project.json").read_bytes(), before)

    def test_save_and_update_preferences_without_media(self):
        project = store.create("recording", "recording")
        self.assertEqual(cli.main([
            "settings", str(project), "--audio", "clean", "--editing", "preserve",
            "--motion-style", "subtle", "--brief", "Highlight the Save button"]), 0)
        self.run.assert_not_called()
        expected = {"audio": "clean", "editing": "preserve", "motion": "subtle",
                    "brief": "Highlight the Save button"}
        self.assertEqual(self.snapshot(project)["settings"]["wizard"], expected)
        self.assertEqual(cli.main(["settings", str(project), "--brief", "Change the emphasis"]), 0)
        self.assertEqual(self.snapshot(project)["settings"]["wizard"],
                         {**expected, "brief": "Change the emphasis"})

    def test_save_does_not_switch_started_workflow_or_accept_invalid_preferences(self):
        project = store.create("recording", "recording")
        data = store.load(project)
        data["composition"] = "output/motion"
        store.save(project / "project.json", data)
        before = (project / "project.json").read_bytes()
        self.assertEqual(cli.main(["settings", str(project), "--workflow", "kinetic-typography"]), 1)
        with self.assertRaisesRegex(ValueError, "Invalid audio"):
            cli.settings(argparse.Namespace(project=str(project), audio="invalid"))
        self.assertEqual((project / "project.json").read_bytes(), before)
        self.run.assert_not_called()

    def test_agent_can_select_kdenlive_before_processing_without_opening_it(self):
        project = store.create("native", "recording")
        self.assertEqual(cli.main([
            "settings", str(project), "--workflow", "kdenlive", "--brief", "Edit two clips"]), 0)
        snapshot = self.snapshot(project)
        self.assertEqual(snapshot["workflow"], "kdenlive")
        self.assertEqual(snapshot["settings"]["wizard"]["brief"], "Edit two clips")
        self.assertEqual(cli.main(["settings", str(project), "--workflow", "recording"]), 1)
        self.run.assert_not_called()

    def test_status_distinguishes_valid_stage_from_altered_or_outdated_review_copy(self):
        project = store.create("review", "recording")
        source = project / "source/video.mp4"
        source.write_bytes(b"original")
        store.add_source(project, source)
        data = store.load(project)
        directory = store.begin(project, data, "subtitles", [source])
        media = directory / "captioned.mp4"
        media.write_bytes(b"captioned video")
        store.finish(project, data, "subtitles", [media], media)
        review = project / "output/review.mp4"
        cli.publish_file(media, review)
        snapshot = self.snapshot(project)
        self.assertEqual(snapshot["review"], {"path": str(review), "current": True,
                                            "sha256": store.sha256_file(str(media))})
        self.assertEqual(snapshot["stages"]["subtitles"], "complete")
        review.write_bytes(b"user changed this copy")
        snapshot = self.snapshot(project)
        self.assertFalse(snapshot["review"]["current"])
        self.assertEqual(snapshot["stages"]["subtitles"], "complete")
        cli.publish_file(media, review)
        source.write_bytes(b"timeline changed")
        snapshot = self.snapshot(project)
        self.assertFalse(snapshot["review"]["current"])
        self.assertEqual(snapshot["stages"]["subtitles"], "outdated")

    def test_audio_preserve_does_not_process_source(self):
        project = store.create("audio", "recording")
        source = project / "source/video.mp4"
        source.write_bytes(b"original")
        store.add_source(project, source)
        self.assertEqual(cli.main(["settings", str(project), "--audio", "preserve"]), 0)
        self.assertEqual(cli.main(["audio", str(project)]), 0)
        self.assertEqual(store.load(project)["stages"], {})
        self.run.assert_not_called()

    def test_audio_only_defaults_to_silence_cuts_and_allows_overrides(self):
        project = store.create("audio", "recording")
        source = project / "source/narration.wav"
        source.write_bytes(b"original")
        store.add_source(project, source)
        measurement = json.dumps({"input_i": -15, "input_tp": -3, "input_lra": 2,
                                  "input_thresh": -25, "target_offset": 0})

        def processed(*args, **kwargs):
            Path(args[-1]).write_bytes(b"processed")

        with patch.object(cli, "probe", return_value={"streams": [{"codec_type": "audio"}]}), \
                patch.object(cli.subprocess, "run",
                             return_value=subprocess.CompletedProcess([], 0, stderr=measurement)):
            self.run.side_effect = processed
            self.assertEqual(cli.main(["audio", str(project)]), 0)
            self.assertEqual([call.args[0] for call in self.run.call_args_list], ["ffmpeg", "auto-editor"])
            self.assertTrue(store.load(project)["stages"]["audio"]["settings"]["cut_silence"])
            self.run.reset_mock()
            self.assertEqual(cli.main(["settings", str(project), "--audio", "clean"]), 0)
            self.assertEqual(cli.main(["audio", str(project)]), 0)
            self.assertEqual([call.args[0] for call in self.run.call_args_list], ["ffmpeg"])
            settings = store.load(project)["stages"]["audio"]["settings"]
            self.assertFalse(settings["cut_silence"])
            self.assertEqual(settings["lufs"], -12)
            self.assertEqual(source.read_bytes(), b"original")
            self.run.reset_mock()
            self.assertEqual(cli.main(["audio", str(project), "--cut-silence"]), 0)
            self.assertEqual([call.args[0] for call in self.run.call_args_list], ["ffmpeg", "auto-editor"])
            self.assertTrue(store.load(project)["stages"]["audio"]["settings"]["cut_silence"])
            self.run.reset_mock()
            self.assertEqual(cli.main(["settings", str(project), "--audio", "preserve"]), 0)
            self.assertEqual(cli.main(["audio", str(project), "--lufs", "-16"]), 0)
            self.assertEqual([call.args[0] for call in self.run.call_args_list], ["ffmpeg"])
            settings = store.load(project)["stages"]["audio"]["settings"]
            self.assertFalse(settings["cut_silence"])
            self.assertEqual(settings["lufs"], -16)


if __name__ == "__main__":
    unittest.main()
