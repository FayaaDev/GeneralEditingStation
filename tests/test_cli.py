import argparse
from contextlib import redirect_stdout
from fractions import Fraction
import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from fayaaeditor import cli
from fayaaeditor.projects import store


class CommandTests(unittest.TestCase):
    def test_bare_command_is_help_without_side_effects(self):
        with patch.object(cli, "run") as run, redirect_stdout(io.StringIO()) as text:
            self.assertEqual(cli.main([]), 0)
        run.assert_not_called()
        self.assertIn("record", text.getvalue())
        self.assertIn("Run tiktok init to create or reopen a project in the editing chat.", text.getvalue())
        self.assertNotIn("    proceed ", text.getvalue())

    def test_record_dispatch_is_explicit(self):
        with patch.object(cli, "run") as run:
            self.assertEqual(cli.main(["record"]), 0)
        self.assertEqual(run.call_args.args[0], "bun")
        self.assertEqual(run.call_args.args[1].name, "prepare.js")

    def test_batch_subtitles_dispatches_each_project(self):
        with patch.object(cli, "subtitles") as action:
            self.assertEqual(cli.main(["subtitles", "first", "second", "--font-scale", "3"]), 0)
        self.assertEqual([call.args[0].project for call in action.call_args_list], ["first", "second"])
        self.assertEqual([call.args[0].font_scale for call in action.call_args_list], [3, 3])

    def test_advanced_stage_aliases_preserve_legacy_stage_arguments(self):
        for command, arguments in (
                ("audio", ["fixture", "--no-cut-silence"]),
                ("transcribe", ["fixture", "--transcript", "words.json"]),
                ("edit", ["fixture", "--edl", "cuts.json"]),
                ("motion", ["fixture", "--rebind"]),
                ("subtitles", ["fixture", "--srt", "corrected.srt"]),
                ("inspect", ["fixture"]),
                ("bind", ["fixture", "prepared.mp4"])):
            with self.subTest(command=command), patch.object(cli, command) as action:
                self.assertEqual(cli.main(["advanced", command, *arguments]), 0)
                self.assertEqual(action.call_args.args[0].project, "fixture")

    def test_removed_commands_are_rejected_without_running_tools(self):
        commands = ("audio", "transcribe", "edit", "subtitles", "inspect", "export")
        with patch("sys.stderr", new_callable=io.StringIO), patch.object(cli, "run") as run:
            for argv in (["kid"], ["proceed", "fixture"], ["settings"], ["settings", "fixture", "--save-only"],
                         ["edit", "fixture", "--model", "model"],
                         *([command, "--single", "clip.mp4"] for command in commands)):
                with self.subTest(argv=argv), self.assertRaises(SystemExit) as error:
                    cli.main(argv)
                self.assertEqual(error.exception.code, 2)
        run.assert_not_called()


class ProjectCommandTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        for target in (cli, store):
            self.enterContext(patch.object(target, "ROOT", self.root))
        # These functions bind ROOT at definition time.
        self.enterContext(patch.object(store.create, "__defaults__", (self.root,)))
        self.enterContext(patch.object(store.resolve, "__defaults__", (self.root,)))
        self.run = self.enterContext(patch.object(cli, "run"))
        self.enterContext(redirect_stdout(io.StringIO()))
        self.error = self.enterContext(patch("sys.stderr", new_callable=io.StringIO))

    def test_transcribe_infers_current_project(self):
        project = store.create("fixture", "recording")
        with patch.object(cli.Path, "cwd", return_value=project), \
                patch.object(cli, "transcribe") as action:
            self.assertEqual(cli.main(["transcribe"]), 0)
        self.assertEqual(action.call_args.args[0].project, str(project))

    def test_kdenlive_creates_and_resumes_native_timeline_without_agent(self):
        self.assertEqual(cli.main(["init", "fixture", "--workflow", "kdenlive"]), 0)
        project = self.root / "projects" / "fixture"
        self.assertEqual(store.load(project)["workflow"], "kdenlive")
        timeline = project / "output" / "edit" / "fixture.kdenlive"
        self.assertEqual(cli.main(["preview", str(project)]), 0)
        self.run.assert_called_once_with("open", "-a", cli.KDENLIVE_APP)
        self.assertTrue(timeline.parent.is_dir())
        self.assertFalse(timeline.exists())
        timeline.write_text("<mlt/>")
        self.run.reset_mock()
        self.assertEqual(cli.main(["preview", str(project)]), 0)
        self.run.assert_called_once_with("open", "-a", cli.KDENLIVE_APP, timeline)
        self.assertEqual(timeline.read_text(), "<mlt/>")
        with redirect_stdout(io.StringIO()) as text:
            self.assertEqual(cli.main(["status", str(project), "--json"]), 0)
        self.assertEqual(json.loads(text.getvalue())["kdenlive"], str(timeline))
        self.run.reset_mock()
        self.assertEqual(cli.main(["export", str(project)]), 1)
        self.assertIn("Render in Kdenlive", self.error.getvalue())
        self.run.assert_not_called()

    def test_transcribe_detects_audio_before_video_and_writes_transcript(self):
        project = store.create("fixture", "recording")
        source = project / "source" / "narration.M4A"
        source.write_bytes(b"narration")
        (project / "source" / "recording.mp4").write_bytes(b"video")
        (project / "source" / ".DS_Store").write_bytes(b"metadata")
        model = self.root / "whisper.bin"
        model.write_bytes(b"model")

        def module(name, *args):
            if name == "transcription.transcribe_chunks":
                args[-1].write_text(json.dumps({"source": source.name, "segments": []}))
            elif name == "transcription.import_transcript":
                directory = args[-1] / "transcripts"
                directory.mkdir()
                (directory / f"{source.stem}.json").write_text("{}")
            elif name == "transcription.pack_transcripts":
                (args[-1] / "takes_packed.md").write_text("Transcribed narration")

        with patch.object(cli, "module", side_effect=module):
            self.assertEqual(cli.main(["transcribe", "fixture", "--model", str(model)]), 0)
        data = store.load(project)
        self.assertEqual(data["selected_source"], "source/narration.M4A")
        self.assertTrue(store.stage_valid(project, data, "transcribe"))
        self.assertEqual(set(data["stages"]), {"transcribe"})
        self.assertEqual(source.read_bytes(), b"narration")
        self.assertEqual(data["stages"]["transcribe"]["attempt"], ".tiktok/attempts/transcribe-001")
        decode = self.run.call_args.args[-1]
        self.assertEqual(decode.name, "speech.wav")
        self.assertFalse(decode.is_relative_to(project))
        self.assertFalse(decode.parent.exists())

    def test_transcribe_intake_empty_ambiguous_and_video_fallback(self):
        for index, (filenames, expected) in enumerate((
                ([], "Place audio or video"),
                (["one.wav", "two.mp3", "video.mp4"], "Multiple audio files"),
                (["one.mp4", "two.mov"], "Multiple media files"),
                (["one.mp4"], None))):
            with self.subTest(filenames=filenames):
                project = store.create(f"fixture{index}", "recording")
                for filename in filenames:
                    (project / "source" / filename).write_bytes(b"media")
                with patch.object(cli, "model_path", side_effect=ValueError("model needed")):
                    self.assertEqual(cli.main(["transcribe", str(project)]), 1)
                data = store.load(project)
                if expected:
                    self.assertIn(expected, self.error.getvalue())
                    self.assertNotIn("selected_source", data)
                else:
                    self.assertEqual(data["selected_source"], "source/one.mp4")
                self.assertEqual(data["stages"], {})

    def test_transcribe_preserves_existing_source_selection(self):
        project = store.create("fixture", "recording")
        video = project / "source" / "recording.mp4"
        video.write_bytes(b"video")
        store.add_source(project, video)
        (project / "source" / "other.wav").write_bytes(b"other narration")
        with patch.object(cli, "model_path", side_effect=ValueError("model needed")):
            self.assertEqual(cli.main(["transcribe", "fixture"]), 1)
        self.assertEqual(store.load(project)["selected_source"], "source/recording.mp4")

    def test_audio_zero_padding_defaults_and_overrides_reach_engine_and_settings(self):
        project = store.create("fixture", "recording")
        source = self.root / "source.mp4"
        source.write_bytes(b"source footage")
        store.add_source(project, source)
        measured = json.dumps(dict.fromkeys(
            ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset"), "0"))
        for options, margin, smooth, threshold, cut in (
                ([], "0", "0", "audio:threshold=0.006", True),
                (["--cut-silence"], "0", "0", "audio:threshold=0.006", True),
                (["--margin", "0.2s", "--smooth", "0.2s,0.1s", "--threshold", "audio:threshold=0.04"],
                 "0.2s", "0.2s,0.1s", "audio:threshold=0.04", True),
                (["--no-cut-silence"], "0", "0", "audio:threshold=0.006", False),
                (None, "0", "0", "audio:threshold=0.006", True)):
            with self.subTest(options=options):
                self.run.reset_mock()
                args = cli.build_parser().parse_args(["audio", "fixture", *(options or [])])
                if options is None:
                    del args.smooth
                with patch.object(cli, "probe", return_value={"streams": [{"codec_type": "video"}]}), \
                        patch.object(cli.subprocess, "run", return_value=subprocess.CompletedProcess(
                            [], 0, stderr=measured)), patch.object(store, "finish") as finish:
                    cli.audio(args)
                settings = finish.call_args.args[1]["stages"]["audio"]["settings"]
                self.assertEqual(settings["cut_silence"], cut)
                self.assertEqual(settings["margin"], margin)
                self.assertEqual(settings["smooth"], smooth)
                self.assertEqual(settings["threshold"], threshold)
                cuts = [call.args for call in self.run.call_args_list if call.args[0] == "auto-editor"]
                self.assertEqual(len(cuts), int(cut))
                if cut:
                    command = cuts[0]
                    self.assertEqual(command[command.index("--smooth") + 1], smooth)
                    self.assertEqual(command[command.index("--margin") + 1], margin)
                    self.assertEqual(command[command.index("--edit") + 1], threshold)

    def test_init_creates_empty_source_under_workspace_not_cwd(self):
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        with patch.object(Path, "cwd", return_value=elsewhere):
            self.assertEqual(cli.main(["init", "fresh"]), 0)
        project = self.root / "projects/fresh"
        self.assertTrue((project / "source").is_dir())
        self.assertEqual(list((project / "source").iterdir()), [])
        self.assertEqual({path.name for path in project.iterdir()},
                         {"source", "output", ".tiktok", "project.json", "AGENTS.md"})
        data = store.load(project)
        self.assertEqual(data["schema_version"], 2)
        self.assertEqual(data["workflow"], "recording")
        self.assertEqual(data["sources"], [])
        self.assertEqual(data["stages"], {})
        self.assertFalse((elsewhere / "projects").exists())
        self.run.assert_not_called()

    def test_status_hashes_each_file_once_and_refreshes_next_invocation(self):
        project = store.create("status", "recording", self.root)
        source = self.root / "source.mp4"
        source.write_bytes(b"source")
        media = store.add_source(project, source)
        data = store.load(project)
        dependency = None
        for name in ("audio", "edit", "render", "subtitles", "export"):
            attempt = store.begin(project, data, name, [media], [dependency])
            media = attempt / "output.mp4"
            media.write_bytes(name.encode())
            store.finish(project, data, name, [media], media)
            dependency = name
        with patch.object(store, "sha256_file", wraps=store.sha256_file) as digest:
            self.assertEqual(cli.main(["status", "status"]), 0)
        paths = [call.args[0] for call in digest.call_args_list]
        self.assertEqual(len(paths), 6)
        self.assertEqual(len(set(paths)), 6)
        imported = store.local(project, data["selected_source"])
        imported.write_bytes(b"edited")
        with redirect_stdout(io.StringIO()) as text:
            self.assertEqual(cli.main(["status", "status"]), 0)
        self.assertIn("audio: outdated", text.getvalue())
        self.assertIn("export: outdated", text.getvalue())
        with self.assertRaisesRegex(ValueError, "inputs changed"):
            store.finish(project, data, "audio", [])

    def test_render_captures_composition_inventory_and_updated_delivery_metadata(self):
        project = store.create("render", "recording", self.root)
        source = self.root / "source.mp4"
        source.write_bytes(b"source")
        store.add_source(project, source)
        directory = project / "composition"
        directory.mkdir()
        (directory / "index.html").write_text("<p>saved edit</p>")
        store.save(directory / "meta.json", {})
        data = store.load(project)
        data["composition"] = "composition"
        store.save(project / "project.json", data)

        def production(*args):
            meta = json.loads((directory / "meta.json").read_text())
            output = directory / meta["production"]["delivery"]["file"]
            output.parent.mkdir(exist_ok=True)
            output.write_bytes(b"render")
            reports = directory / "production"
            reports.mkdir(exist_ok=True)
            (reports / "report.json").write_text("{}")
            (directory / "spec.json").write_text("{}")

        with patch.object(cli, "module", side_effect=production):
            cli.render(project)
        data = store.load(project)
        self.assertTrue(store.stage_valid(project, data, "render"))
        self.assertEqual(data["stages"]["render"]["media"],
                          ".tiktok/attempts/render-001/master.mp4")
        paths = {item["path"] for item in data["stages"]["render"]["inputs"]}
        self.assertEqual(paths, {"composition/index.html", "composition/meta.json",
                                "composition/spec.json", "source/source.mp4"})
        (directory / "spec.json").write_text('{"changed": true}')
        self.assertFalse(store.stage_valid(project, data, "render"))

        def changed_input(*args):
            production(*args)
            (directory / "index.html").write_text("<p>unrelated edit during production</p>")

        with patch.object(cli, "module", side_effect=changed_input):
            with self.assertRaisesRegex(ValueError, "inputs changed"):
                cli.render(project)

    def test_legacy_render_uses_output_attempt_and_preserves_saved_html(self):
        project = store.create("legacy-render", "recording")
        data = store.load(project)
        data["schema_version"] = 1
        (project / "sources").mkdir()
        store.save(project / "project.json", data)
        source = self.root / "original.mp4"
        source.write_bytes(b"original")
        store.add_source(project, source)
        directory = project / "revisions/r001/imported"
        directory.mkdir(parents=True)
        (directory / "index.html").write_text("user saved HTML")
        store.save(directory / "meta.json", {})
        data = store.load(project)
        data["composition"] = str(directory.relative_to(project))
        store.save(project / "project.json", data)

        def production(*args):
            meta = json.loads((directory / "meta.json").read_text())
            output = directory / meta["production"]["delivery"]["file"]
            output.write_bytes(b"render")

        with patch.object(cli, "module", side_effect=production):
            output = cli.render(project)
        self.assertEqual(output, project / "output/render-001/master.mp4")
        self.assertEqual((directory / "index.html").read_text(), "user saved HTML")
        self.assertFalse((directory / "renders").exists())
        self.assertTrue(store.stage_valid(project, store.load(project), "render"))

    def test_inspect_timeline_routes_new_images_to_output_without_overwrite(self):
        project = store.create("timeline", "recording")
        source = project / "source/video.mp4"
        source.write_bytes(b"original")
        store.add_source(project, source)
        with patch.object(cli, "probe", return_value={}), patch.object(cli, "module") as module:
            self.assertEqual(cli.main(["inspect", "timeline", "--timeline", "0", "1"]), 0)
            self.assertEqual(module.call_args.args[-1], project / ".tiktok/attempts/inspect-001/timeline.png")
            explicit = project / "output/custom.png"
            self.assertEqual(cli.main(["inspect", "timeline", "--timeline", "0", "1",
                                       f"--output={explicit}"]), 0)
            self.assertEqual(module.call_args.args[-1], explicit)
            explicit.write_bytes(b"saved image")
            self.assertEqual(cli.main(["inspect", "timeline", "--timeline", "0", "1",
                                       "-o", str(explicit)]), 1)
            self.assertEqual(explicit.read_bytes(), b"saved image")
            outside = project / "source/unsafe.png"
            self.assertEqual(cli.main(["inspect", "timeline", "--timeline", "0", "1",
                                       "-o", str(outside)]), 1)
            self.assertFalse(outside.exists())

    def test_legacy_corrected_captions_are_reused_without_changing_saved_file(self):
        for schema in (1, 2):
            with self.subTest(schema=schema):
                project = store.create(f"captions-{schema}", "recording")
                data = store.load(project)
                data["schema_version"] = schema
                data.pop("layout")
                store.save(project / "project.json", data)
                store.source_dir(project, data).mkdir(exist_ok=True)
                source = self.root / "captioned-source.mp4"
                source.write_bytes(b"original")
                store.add_source(project, source)
                saved = (project / "edit" if schema == 2
                         else store.revision_dir(project, data) / "edit") / "captions.srt"
                saved.parent.mkdir(parents=True)
                saved.write_text("1\n00:00:00,000 --> 00:00:01,000\nCorrected caption\n")
                before = saved.read_bytes()

                def burn(_name, _flag, media, *options):
                    media.with_name("master-subtitled.mp4").write_bytes(b"captioned")

                with patch.object(cli, "model_path", side_effect=AssertionError("No ASR")), \
                        patch.object(cli, "module", side_effect=burn):
                    cli.subtitles(argparse.Namespace(project=str(project), srt=None, model=None))
                self.assertEqual(saved.read_bytes(), before)
                self.assertEqual((project / "output/edit/captions.srt").read_bytes(), before)
                self.assertEqual(store.load(project)["stages"]["subtitles"]["attempt"],
                                   "output/subtitles-001")

    def test_saved_legacy_edl_is_read_in_place_for_both_schemas(self):
        for schema in (1, 2):
            with self.subTest(schema=schema):
                project = store.create(f"edl-{schema}", "recording")
                data = store.load(project)
                data["schema_version"] = schema
                data.pop("layout")
                store.save(project / "project.json", data)
                store.source_dir(project, data).mkdir(exist_ok=True)
                source = self.root / "edited-source.mp4"
                source.write_bytes(b"original")
                media = store.add_source(project, source)
                saved = (project / "edit" if schema == 2
                         else store.revision_dir(project, data) / "edit") / "edl.json"
                saved.parent.mkdir(parents=True)
                saved.write_text(json.dumps({"sources": {"clip": str(media)},
                                             "ranges": [{"source": "clip", "start": 0, "end": 1}]}))
                before = saved.read_bytes()

                def render(_name, _edl, _flag, output, *options):
                    output.write_bytes(b"edited")

                with patch.object(cli, "probe", return_value={"format": {"duration": "2"}, "streams": []}), \
                        patch.object(cli, "module", side_effect=render):
                    cli.edit(argparse.Namespace(project=str(project), edl=None))
                self.assertEqual(saved.read_bytes(), before)
                self.assertFalse((project / "output/edit/edl.json").exists())
                data = store.load(project)
                self.assertEqual(data["stages"]["edit"]["attempt"], "output/edit-001")
                self.assertTrue(store.stage_valid(project, data, "edit"))

    def test_bind_preserves_legacy_edl_and_writes_only_new_output_edit_copy(self):
        project = store.create("bound", "recording")
        media = project / "source/video.mp4"
        media.write_bytes(b"original")
        saved = project / "edit/edl.json"
        saved.parent.mkdir()
        value = {"sources": {"clip": "../source/video.mp4"},
                 "ranges": [{"source": "clip", "start": 0, "end": 1}]}
        saved.write_text(json.dumps(value))
        before = saved.read_bytes()
        supplied = self.root / "supplied.json"
        different = {"sources": {"clip": str(media)},
                     "ranges": [{"source": "clip", "start": 0, "end": 2}]}
        supplied.write_text(json.dumps(different))
        args = argparse.Namespace(project=str(project), media=str(media), edl=str(supplied),
                                  edited_media=None, composition=None)
        with patch.object(cli, "probe", return_value={"format": {"duration": "3"}}):
            with self.assertRaisesRegex(ValueError, "different saved EDL"):
                cli.bind(args)
            self.assertFalse((project / "output/edit/edl.json").exists())
            args.edl = str(saved)
            cli.bind(args)
        self.assertEqual(saved.read_bytes(), before)
        canonical = project / "output/edit/edl.json"
        self.assertTrue(canonical.is_file())
        self.assertEqual(json.loads(canonical.read_text())["sources"],
                         {"clip": "../../source/video.mp4"})

    def test_init_does_not_overwrite_existing_directory(self):
        project = self.root / "projects/existing"
        project.mkdir(parents=True)
        saved = project / "saved.txt"
        saved.write_bytes(b"creative work")
        self.assertEqual(cli.main(["init", "existing"]), 1)
        self.assertEqual(saved.read_bytes(), b"creative work")
        self.assertEqual(list(project.iterdir()), [saved])
        self.run.assert_not_called()

    def test_init_accepts_kinetic_typography_without_legacy_directories(self):
        self.assertEqual(cli.main(["init", "kinetic", "--workflow", "kinetic-typography"]), 0)
        project = self.root / "projects/kinetic"
        self.assertEqual(store.load(project)["workflow"], "kinetic-typography")
        self.assertEqual({path.name for path in project.iterdir()},
                          {"source", "output", ".tiktok", "project.json", "AGENTS.md"})

    def test_init_rejects_retired_tutorial_workflow(self):
        with self.assertRaises(SystemExit) as error:
            cli.main(["init", "retired", "--workflow", "tutorial"])
        self.assertEqual(error.exception.code, 2)
        self.assertFalse((self.root / "projects/retired").exists())
        self.run.assert_not_called()

    def test_settings_changes_workflow_without_adopting_source(self):
        project = store.create("fixture", "recording")
        source = project / "source/narration.MP4"
        source.write_bytes(b"original narration")
        self.assertEqual(cli.main(["settings", "fixture", "--workflow", "kinetic-typography"]), 0)
        data = store.load(project)
        self.assertEqual(data["workflow"], "kinetic-typography")
        self.assertNotIn("selected_source", data)
        self.assertEqual(source.read_bytes(), b"original narration")
        self.run.assert_not_called()

    def test_edit_requires_saved_or_supplied_edl_without_transcribing(self):
        project = store.create("fixture", "recording")
        source = project / "source/clip.mp4"
        source.write_bytes(b"original")
        store.add_source(project, source)
        before = (project / "project.json").read_bytes()
        with patch.object(cli, "transcribe") as transcribe:
            self.assertEqual(cli.main(["edit", "fixture"]), 1)
        self.assertIn("--edl", self.error.getvalue())
        self.assertIn(str(project / "output/edit/edl.json"), self.error.getvalue())
        self.assertFalse((project / "output/edit").exists())
        self.assertEqual((project / "project.json").read_bytes(), before)
        transcribe.assert_not_called()
        self.run.assert_not_called()

    def test_saved_legacy_tutorial_resumes_without_conversion(self):
        project = store.create("legacy", "recording")
        source = project / "source/narration.wav"
        source.write_bytes(b"original narration")
        store.add_source(project, source)
        composition = project / "output/motion-001"
        composition.mkdir()
        page = composition / "index.html"
        page.write_bytes(b"saved tutorial composition")
        data = store.load(project)
        data.pop("layout")
        data.update(workflow="tutorial", composition="output/motion-001")
        store.save(project / "project.json", data)
        before = (project / "project.json").read_bytes()
        self.assertEqual(cli.main(["settings", "legacy", "--workflow", "recording"]), 1)
        self.run.assert_not_called()
        self.assertEqual((project / "project.json").read_bytes(), before)
        cli.motion(argparse.Namespace(project=str(project), rebind=False))
        self.assertEqual(page.read_bytes(), b"saved tutorial composition")
        self.assertEqual(store.load(project)["composition"], "output/motion-001")

    def test_kinetic_motion_passes_only_current_valid_transcript(self):
        for state in ("current", "outdated", "other-timeline", "missing"):
            with self.subTest(state=state):
                project = store.create(state, "kinetic-typography")
                source = project / "source/narration.wav"
                source.write_bytes(b"narration")
                store.add_source(project, source)
                data = store.load(project)
                transcript = None
                if state != "missing":
                    attempt = store.begin(project, data, "transcribe", [source])
                    transcript = attempt / "words.json"
                    transcript.write_text('{"segments": []}')
                    data["stages"]["transcribe"]["media"] = "source/narration.wav"
                    store.finish(project, data, "transcribe", [transcript])
                    if state == "outdated":
                        transcript.write_text('{"segments": ["changed"]}')
                    elif state == "other-timeline":
                        data["stages"]["transcribe"]["media"] = "source/other.wav"
                        store.save(project / "project.json", data)
                with patch("fayaaeditor.rendering.native.initialize") as initialize:
                    cli.motion(argparse.Namespace(project=str(project), rebind=False))
                initialize.assert_called_once_with(
                    project / "output/motion", source,
                    transcript=transcript if state == "current" else None, text_led=True)

    def test_legacy_tutorial_still_uses_original_native_starter(self):
        project = store.create("legacy", "recording")
        source = project / "source/narration.wav"
        source.write_bytes(b"narration")
        store.add_source(project, source)
        data = store.load(project)
        data.pop("layout")
        data["workflow"] = "tutorial"
        store.save(project / "project.json", data)
        with patch("fayaaeditor.rendering.native.initialize") as initialize:
            cli.motion(argparse.Namespace(project=str(project), rebind=False))
        initialize.assert_called_once_with(project / "output/motion-001", source)

    def test_workflow_switch_after_stages_or_composition_is_rejected(self):
        for name, state in (
                ("processed", {"stages": {"audio": {"status": "failed"}}}),
                 ("authored", {"composition": "edit/motion"})):
            with self.subTest(state=state):
                project = store.create(name, "recording")
                source = project / "source/source.mp4"
                source.write_bytes(b"source")
                data = store.load(project)
                data.update(state)
                store.save(project / "project.json", data)
                before = (project / "project.json").read_bytes()
                self.assertEqual(cli.main(["settings", name, "--workflow", "kinetic-typography"]), 1)
                self.assertEqual((project / "project.json").read_bytes(), before)
                self.assertNotIn("selected_source", store.load(project))
                self.assertEqual(source.read_bytes(), b"source")
        self.assertIn("Cannot change workflow", self.error.getvalue())
        self.run.assert_not_called()

    def test_removed_new_and_import_commands_are_rejected(self):
        for arguments in (["new", "fixture"], ["import", "fixture", "source.mp4"]):
            with self.subTest(arguments=arguments), self.assertRaises(SystemExit) as error:
                cli.main(arguments)
            self.assertEqual(error.exception.code, 2)
        self.assertFalse((self.root / "projects").exists())
        self.run.assert_not_called()

    def test_export_accepts_command_first_and_legacy_project_first(self):
        for arguments in (["fixture", "export"], ["export", "fixture"]):
            with self.subTest(arguments=arguments), patch.object(cli, "export") as export:
                self.assertEqual(cli.main(arguments), 0)
                export.assert_called_once()
                self.assertEqual(export.call_args.args[0].project, "fixture")
        self.run.assert_not_called()

    def test_daily_commands_default_to_current_project_in_parser_and_dispatch(self):
        project = store.create("cwd", "recording")
        for command in ("preview", "status", "export"):
            with self.subTest(command=command), patch.object(Path, "cwd", return_value=project):
                args = cli.build_parser().parse_args([command])
                expected = str(project)
                self.assertEqual(args.project, expected)
                if command == "preview":
                    with patch.object(cli, "composition", return_value=project / "edit/motion"):
                        self.assertEqual(cli.main([command]), 0)
                    self.assertEqual(self.run.call_args.kwargs["cwd"], project / "edit/motion")
                    continue
                with patch.object(cli, args.function.__name__) as action:
                    self.assertEqual(cli.main([command]), 0)
                self.assertEqual(action.call_args.args[0].project, expected)

    def test_schema_one_bind_uses_legacy_intake(self):
        project = store.create("legacy-intake", "recording")
        data = store.load(project)
        data["schema_version"] = 1
        store.save(project / "project.json", data)
        for folder in ("record", "sources", "brief", "recording", "revisions/r001"):
            (project / folder).mkdir(parents=True, exist_ok=True)
        source = project / "record/source.mp4"
        source.write_bytes(b"legacy footage")
        with patch.object(Path, "cwd", return_value=project):
            self.assertEqual(cli.main(["bind", "legacy-intake", "record/source.mp4"]), 0)
        data = store.load(project)
        self.assertEqual(data["schema_version"], 1)
        self.assertEqual(data["selected_source"], "sources/source.mp4")
        self.assertEqual(source.read_bytes(), (project / data["selected_source"]).read_bytes())

    def test_export_project_name_does_not_override_existing_commands(self):
        self.assertEqual(cli.main(["init", "export"]), 0)
        self.assertTrue((self.root / "projects/export/project.json").is_file())
        with patch.object(cli, "settings") as settings:
            self.assertEqual(cli.main(["settings", "export"]), 0)
        self.assertEqual(settings.call_args.args[0].project, "export")
        self.run.assert_not_called()

    def test_command_name_project_export_never_processes_wrong_project(self):
        store.create("audio", "recording")
        store.create("export", "recording")
        with patch.object(cli, "audio") as audio, patch.object(cli, "export") as export:
            with self.assertRaises(SystemExit) as error:
                cli.main(["audio", "export"])
            self.assertEqual(error.exception.code, 2)
            self.assertIn("tiktok export audio", self.error.getvalue())
            audio.assert_not_called()
            export.assert_not_called()
            self.assertEqual(cli.main(["export", "audio"]), 0)
            self.assertEqual(export.call_args.args[0].project, "audio")

    def test_render_command_uses_existing_renderer_without_export(self):
        project = store.create("fixture", "recording")
        with patch.object(cli, "render", return_value=project / "review.mp4") as render, \
                patch.object(cli, "export") as export:
            self.assertEqual(cli.main(["render", "fixture"]), 0)
        render.assert_called_once_with(project)
        export.assert_not_called()
        self.run.assert_not_called()


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class AudioRepairTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.project = store.create("repair", "kinetic-typography", self.root)
        source = self.root / "source.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "sine=frequency=440:sample_rate=44100:duration=2", str(source)], check=True)
        self.source = store.add_source(self.project, source)
        data = store.load(self.project)
        directory = store.begin(self.project, data, "audio", [self.source])
        self.previous = directory / "tight.m4a"
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(self.source), "-t", "1.137",
                        "-c:a", "aac", str(self.previous)], check=True)
        self.settings = {"cut_silence": True, "margin": "0", "smooth": "0"}
        data["stages"]["audio"]["settings"] = self.settings.copy()
        store.finish(self.project, data, "audio", [self.previous], self.previous)
        self.before = store.load(self.project)
        self.enterContext(redirect_stdout(io.StringIO()))

    def repair(self, filters="highpass=f=75,afftdn=nr=12:nf=-35:tn=1", source=None):
        cli.audio(cli.build_parser().parse_args(
            ["audio", str(self.project), "--repair-filter", filters,
             *(["--repair-from", str(source)] if source else [])]))

    def effective_samples(self, media):
        stream = next(s for s in cli.probe(media)["streams"] if s["codec_type"] == "audio")
        return round(Fraction(stream["duration_ts"]) * Fraction(stream["time_base"]) * int(stream["sample_rate"]))

    def decoded_samples(self, media):
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(media), "-map", "0:a:0",
                              "-c:a", "pcm_s32le", "-f", "s32le", "-"],
                             capture_output=True, check=True).stdout
        return len(raw) // 4

    def test_repair_current_aac_preserves_samples_lineage_and_invalidates_downstream(self):
        data = store.load(self.project)
        composition = self.project / "composition"
        composition.mkdir()
        html = composition / "index.html"
        html.write_text('<audio src="../revisions/r001/audio/a001/tight.m4a"></audio>')
        saved_html = html.read_bytes()
        data["composition"] = "composition"
        directory = store.begin(self.project, data, "render", [self.previous, html], ["audio"])
        rendered = directory / "review.mp4"
        rendered.write_bytes(b"prior review")
        store.finish(self.project, data, "render", [rendered], rendered)
        self.assertTrue(store.stage_valid(self.project, data, "render"))
        original = self.source.read_bytes()
        previous_bytes = self.previous.read_bytes()
        samples = self.effective_samples(self.previous)
        begin = store.begin

        def locked_begin(project, data, name, inputs, *args, **kwargs):
            self.assertTrue((project / ".tiktok/lock").exists())
            self.assertEqual(inputs, [self.previous])
            self.assertEqual(data["stages"]["audio"], self.before["stages"]["audio"])
            return begin(project, data, name, inputs, *args, **kwargs)

        with patch.object(store, "begin", side_effect=locked_begin), \
                patch.object(cli, "run", wraps=cli.run) as run, \
                patch.object(cli, "media_for", side_effect=AssertionError("No source fallback")):
            self.repair()
        command = run.call_args.args
        self.assertEqual(command[command.index("-af") + 1], "highpass=f=75,afftdn=nr=12:nf=-35:tn=1")
        self.assertEqual(run.call_count, 1)
        data = store.load(self.project)
        audio = data["stages"]["audio"]
        output = store.local(self.project, audio["media"])
        self.assertEqual(output.suffix, ".wav")
        stream, = cli.probe(output)["streams"]
        self.assertEqual((stream["codec_name"], stream["sample_rate"]), ("pcm_s24le", "44100"))
        self.assertEqual(self.decoded_samples(output), samples)
        self.assertEqual(audio["dependencies"], {})
        self.assertEqual(audio["inputs"], [store.record(self.project, self.previous)])
        self.assertEqual(audio["settings"]["previous_attempt"], self.before["stages"]["audio"]["attempt"])
        self.assertEqual(audio["settings"]["previous_settings"], self.settings)
        self.assertEqual(audio["settings"]["timeline_samples"], samples)
        self.assertEqual(data["history"][-1], {"stage": "audio", **self.before["stages"]["audio"]})
        self.assertTrue(store.stage_valid(self.project, data, "audio"))
        self.assertFalse(store.stage_valid(self.project, data, "render"))
        self.assertEqual(data["selected_source"], self.before["selected_source"])
        self.assertEqual(self.source.read_bytes(), original)
        self.assertEqual(self.previous.read_bytes(), previous_bytes)
        self.assertEqual(html.read_bytes(), saved_html)
        self.assertEqual(store.selected_media(self.project, data, "edit"), (output, "audio"))
        self.repair("anull")
        data = store.load(self.project)
        self.assertTrue(store.stage_valid(self.project, data, "audio"))
        self.assertEqual(data["stages"]["audio"]["settings"]["previous_attempt"], audio["attempt"])
        self.assertEqual(self.decoded_samples(store.local(self.project, data["stages"]["audio"]["media"])), samples)

    def test_invalid_current_stage_never_falls_back_to_original(self):
        for status in ("missing", "failed", "stale"):
            with self.subTest(status=status):
                data = json.loads(json.dumps(self.before))
                if status == "missing":
                    data["stages"].pop("audio")
                elif status == "failed":
                    data["stages"]["audio"]["status"] = "failed"
                else:
                    data["stages"]["audio"]["outputs"][0]["sha256"] = "changed"
                store.save(self.project / "project.json", data)
                before = (self.project / "project.json").read_bytes()
                with self.assertRaisesRegex(ValueError, "valid.*audio"), patch.object(cli, "run") as run:
                    self.repair()
                run.assert_not_called()
                self.assertEqual((self.project / "project.json").read_bytes(), before)

    def test_edit_stage_and_empty_filter_rejected_without_attempt(self):
        for filters, edit in (("", False), ("   ", False), ("anull", True)):
            with self.subTest(filters=filters, edit=edit):
                data = json.loads(json.dumps(self.before))
                if edit:
                    data["stages"]["edit"] = {"status": "failed"}
                store.save(self.project / "project.json", data)
                before = (self.project / "project.json").read_bytes()
                with self.assertRaisesRegex(ValueError, "empty|edit stage"):
                    self.repair(filters)
                self.assertEqual((self.project / "project.json").read_bytes(), before)

    def test_video_current_media_rejected_without_attempt(self):
        before = (self.project / "project.json").read_bytes()
        with patch.object(cli, "probe", return_value={"streams": [
                {"codec_type": "video"}, {"codec_type": "audio"}]}):
            with self.assertRaisesRegex(ValueError, "audio-only"):
                self.repair()
        self.assertEqual((self.project / "project.json").read_bytes(), before)

    def test_duration_changing_or_broken_filter_fails_without_selecting_output(self):
        for filters in ("atempo=2", "atempo=0.5", "atrim=end=0.2", "not_a_filter"):
            with self.subTest(filters=filters):
                store.save(self.project / "project.json", json.loads(json.dumps(self.before)))
                with self.assertRaises((ValueError, subprocess.CalledProcessError)):
                    self.repair(filters)
                data = store.load(self.project)
                self.assertEqual(data["stages"]["audio"]["status"], "failed")
                self.assertNotIn("media", data["stages"]["audio"])
                self.assertEqual(data["stages"]["audio"]["outputs"], [])
                self.assertFalse(store.stage_valid(self.project, data, "audio"))
                self.assertEqual(data["selected_source"], self.before["selected_source"])
                self.assertTrue(self.previous.is_file())
                with self.assertRaisesRegex(ValueError, "failed or outdated"):
                    store.selected_media(self.project, data, "edit")

    def test_reconstructed_source_records_both_inputs_and_accepts_exact_timeline(self):
        rebuilt = self.project / "reconstructed.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(self.previous),
                        "-af", f"atrim=end_sample={self.effective_samples(self.previous)}",
                        "-c:a", "pcm_s24le", str(rebuilt)], check=True)
        self.repair("anull", rebuilt.relative_to(self.project))
        data = store.load(self.project)
        audio = data["stages"]["audio"]
        self.assertEqual(audio["inputs"], [store.record(self.project, self.previous),
                                          store.record(self.project, rebuilt)])
        self.assertEqual(audio["settings"]["repair_from"], "reconstructed.wav")
        self.assertTrue(store.stage_valid(self.project, data, "audio"))
        output = store.local(self.project, audio["media"])
        self.assertEqual(self.decoded_samples(output), self.effective_samples(self.previous))
        rebuilt.write_bytes(b"changed reconstruction")
        self.assertFalse(store.stage_valid(self.project, store.load(self.project), "audio"))

    def test_repair_from_rejects_escape_missing_and_different_timeline_without_attempt(self):
        wrong = self.project / "wrong.wav"
        shutil.copyfile(self.source, wrong)
        wrong_rate = self.project / "wrong-rate.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(self.previous),
                        "-ar", "48000", str(wrong_rate)], check=True)
        symlink = self.project / "outside.wav"
        symlink.symlink_to(self.root / "source.wav")
        for source in (self.root / "source.wav", symlink, self.project / "missing.wav",
                       self.project, wrong, wrong_rate):
            with self.subTest(source=source):
                before = (self.project / "project.json").read_bytes()
                with self.assertRaises((ValueError, FileNotFoundError)):
                    self.repair("anull", source)
                self.assertEqual((self.project / "project.json").read_bytes(), before)
        with self.assertRaisesRegex(ValueError, "--repair-filter"):
            cli.audio(cli.build_parser().parse_args(
                ["audio", str(self.project), "--repair-from", str(wrong)]))

    def test_same_repair_from_deduplicates_reference_input(self):
        self.repair("anull", self.previous)
        audio = store.load(self.project)["stages"]["audio"]
        self.assertEqual(audio["inputs"], [store.record(self.project, self.previous)])

    def test_declared_timeline_excludes_decoder_trailing_padding(self):
        metadata = cli.probe(self.previous)
        stream = next(s for s in metadata["streams"] if s["codec_type"] == "audio")
        samples = self.effective_samples(self.previous)
        # Reproduce a demuxer exposing padding beyond the declared playback endpoint.
        stream["duration_ts"] -= 73
        probe = cli.probe
        with patch.object(cli, "probe", side_effect=lambda path: metadata if path == self.previous else probe(path)):
            self.repair("anull")
        audio = store.load(self.project)["stages"]["audio"]
        self.assertEqual(audio["settings"]["timeline_samples"], samples - 73)
        self.assertEqual(self.decoded_samples(store.local(self.project, audio["media"])), samples - 73)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.project = store.create("fixture", "recording", self.root)
        self.source = self.root / "source.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=320x240:r=30",
                        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
                        "-t", "2", "-c:v", "libx264", "-c:a", "aac", "-shortest", str(self.source)], check=True)
        self.imported = store.add_source(self.project, self.source)

    def test_audio_adds_noise_reduction_after_existing_cleanup(self):
        original = self.imported.read_bytes()
        with patch.object(cli, "run", wraps=cli.run) as run:
            cli.audio(argparse.Namespace(project=str(self.project), lufs=None, cut_silence=False,
                                         threshold="audio:threshold=0.04", margin="0.2s"))
        command = run.call_args.args
        filters = command[command.index("-af") + 1]
        self.assertTrue(filters.startswith("agate="))
        self.assertIn(",loudnorm=I=-12:", filters)
        self.assertTrue(filters.endswith(",highpass=f=75,afftdn=nr=12:nf=-35:tn=1"))
        self.assertEqual(command[command.index("-c:v") + 1], "copy")
        data = store.load(self.project)
        self.assertTrue(store.stage_valid(self.project, data, "audio"))
        output = store.local(self.project, data["stages"]["audio"]["media"])
        self.assertAlmostEqual(float(cli.probe(output)["format"]["duration"]), 2, delta=0.1)
        self.assertEqual(self.imported.read_bytes(), original)

    def test_recording_edit_captions_and_export_preserve_source(self):
        original = self.source.read_bytes()
        cli.audio(argparse.Namespace(project=str(self.project), lufs=None, cut_silence=False,
                                     threshold="audio:threshold=0.04", margin="0.2s"))
        data = store.load(self.project)
        media, _ = store.selected_media(self.project, data, "edit")
        edl = self.root / "edl.json"
        edl.write_text(json.dumps({"sources": {"source": str(media)},
                                  "ranges": [{"source": "source", "start": 0, "end": 1.5}]}))
        cli.edit(argparse.Namespace(project=str(self.project), edl=str(edl)))
        self.assertTrue((self.project / "output/edit/edl.json").is_file())
        edited, _ = store.selected_media(self.project, store.load(self.project), "render")
        stream = next(s for s in cli.probe(edited)["streams"] if s["codec_type"] == "video")
        self.assertEqual((stream["width"], stream["height"]), (320, 240))
        self.assertEqual(stream["avg_frame_rate"], "30/1")
        srt = self.root / "corrected.srt"
        srt.write_text("1\n00:00:00,100 --> 00:00:01,200\nDemo 123\n")
        cli.subtitles(argparse.Namespace(project=str(self.project), srt=str(srt), model=None, font_scale=3))
        canonical = self.project / "output/edit/captions.srt"
        self.assertEqual(canonical.read_bytes(), srt.read_bytes())
        captioned = store.load(self.project)["stages"]["subtitles"]
        first_srt = store.local(self.project, captioned["attempt"]) / "master.srt"
        first_srt_bytes = first_srt.read_bytes()
        review = self.project / "output/review.mp4"
        self.assertEqual(review.read_bytes(), store.local(self.project, captioned["media"]).read_bytes())
        cli.export(argparse.Namespace(project=str(self.project)))
        data = store.load(self.project)
        self.assertTrue(store.stage_valid(self.project, data, "export"))
        self.assertEqual(data["stages"]["subtitles"]["settings"]["font_scale"], 3)
        self.assertEqual(self.source.read_bytes(), original)
        self.assertEqual(self.imported.read_bytes(), original)
        final = self.project / "output/final.mp4"
        self.assertEqual(final.read_bytes(), store.local(self.project, data["stages"]["export"]["media"]).read_bytes())
        previous_final = final.read_bytes()
        self.assertEqual({path.name for path in self.project.iterdir()},
                         {"source", "output", ".tiktok", "project.json", "AGENTS.md"})
        report = store.local(self.project, data["stages"]["export"]["attempt"]) / "verification.json"
        self.assertEqual(json.loads(report.read_text())["human_playback"], "pending")
        # Editing corrected captions invalidates delivery instead of silently exporting an older master.
        canonical.write_text(canonical.read_text().replace("Demo", "Changed"))
        self.assertFalse(store.stage_valid(self.project, store.load(self.project), "subtitles"))
        self.assertFalse(store.stage_valid(self.project, store.load(self.project), "export"))
        with self.assertRaises(ValueError):
            cli.export(argparse.Namespace(project=str(self.project)))
        self.assertEqual(final.read_bytes(), previous_final)
        self.assertEqual(first_srt.read_bytes(), first_srt_bytes)
        with patch.object(cli, "model_path", side_effect=AssertionError("Canonical SRT must skip ASR")):
            cli.subtitles(argparse.Namespace(project=str(self.project), srt=None, model=None, font_scale=3))
        data = store.load(self.project)
        self.assertTrue(store.stage_valid(self.project, data, "subtitles"))
        latest_srt = store.local(self.project, data["stages"]["subtitles"]["attempt"]) / "master.srt"
        self.assertEqual(latest_srt.read_bytes(), canonical.read_bytes())
        self.assertNotEqual(latest_srt, first_srt)
        self.assertEqual(first_srt.read_bytes(), first_srt_bytes)
        previous_review = review.read_bytes()
        with patch.object(cli, "module", side_effect=RuntimeError("burn failed")):
            with self.assertRaisesRegex(RuntimeError, "burn failed"):
                cli.subtitles(argparse.Namespace(project=str(self.project), srt=None, model=None, font_scale=3))
        self.assertEqual(review.read_bytes(), previous_review)
        self.assertEqual(final.read_bytes(), previous_final)
        self.assertEqual(latest_srt.read_bytes(), canonical.read_bytes())
        self.assertEqual({path.name for path in self.project.iterdir()},
                         {"source", "output", ".tiktok", "project.json", "AGENTS.md"})

    def test_motion_init_preserves_saved_html_on_second_call(self):
        args = argparse.Namespace(project=str(self.project))
        cli.motion(args)
        data = store.load(self.project)
        self.assertEqual(data["composition"], "output/motion")
        html = store.local(self.project, data["composition"]) / "index.html"
        html.write_text(html.read_text() + "\n<!-- saved edit -->")
        before = html.read_bytes()
        cli.motion(args)
        self.assertEqual(html.read_bytes(), before)
        self.assertEqual(store.load(self.project)["composition"], "output/motion")
        self.assertFalse((self.project / "output/motion-002").exists())

    def test_generated_captions_are_saved_canonically_and_reused_without_asr(self):
        generated = "1\n00:00:00,100 --> 00:00:01,200\nGenerated 123\n"

        def subtitle_module(_name, *args):
            media = Path(args[1] if args[0] == "--srt" else args[0])
            if args[0] != "--srt":
                media.with_suffix(".srt").write_text(generated)
            shutil.copyfile(media, media.with_name("master-subtitled.mp4"))

        args = argparse.Namespace(project=str(self.project), srt=None, model=None, font_scale=1)
        with patch.object(cli, "model_path", return_value=self.root / "model.bin"), \
                patch.object(cli, "run") as run, \
                patch.object(cli, "module", side_effect=subtitle_module):
            cli.subtitles(args)
        self.assertTrue(any(call.args[0] == "whisper-cli" for call in run.call_args_list))
        canonical = self.project / "output/edit/captions.srt"
        self.assertEqual(canonical.read_text(), generated)
        with patch.object(cli, "model_path", side_effect=AssertionError("No second ASR")), \
                patch.object(cli, "run") as run, \
                patch.object(cli, "module", side_effect=subtitle_module):
            cli.subtitles(args)
        run.assert_not_called()
        data = store.load(self.project)
        self.assertTrue(store.stage_valid(self.project, data, "subtitles"))
        self.assertEqual(canonical.read_text(), generated)
        self.assertEqual({path.name for path in self.project.iterdir()},
                         {"source", "output", ".tiktok", "project.json", "AGENTS.md"})

    def test_schema_one_motion_keeps_legacy_attempt_composition(self):
        project = store.create("legacy-motion", "recording", self.root)
        data = store.load(project)
        data["schema_version"] = 1
        store.save(project / "project.json", data)
        for folder in ("record", "sources", "brief", "recording", "revisions/r001"):
            (project / folder).mkdir(parents=True, exist_ok=True)
        store.add_source(project, self.source)
        args = argparse.Namespace(project=str(project))
        cli.motion(args)
        self.assertEqual(store.load(project)["composition"], "output/motion-001")
        html = project / "output/motion-001/index.html"
        html.write_text(html.read_text() + "\n<!-- legacy saved edit -->")
        before = html.read_bytes()
        cli.motion(args)
        self.assertEqual(html.read_bytes(), before)
        self.assertEqual(store.load(project)["schema_version"], 1)

    def test_partial_motion_init_can_retry_without_deleting_attempt(self):
        args = argparse.Namespace(project=str(self.project))
        def interrupted(directory, *_):
            directory.mkdir()
            (directory / "saved.txt").write_text("partial")
            raise ValueError("interrupted extraction")
        with patch.object(cli, "recording_composition", side_effect=interrupted):
            with self.assertRaises(ValueError):
                cli.motion(args)
        cli.motion(args)
        self.assertEqual((self.project / "output/motion/saved.txt").read_text(), "partial")
        self.assertEqual(store.load(self.project)["composition"], ".tiktok/attempts/motion-001")
        self.assertTrue((self.project / ".tiktok/attempts/motion-001/index.html").is_file())
        self.assertEqual({path.name for path in self.project.iterdir()},
                         {"source", "output", ".tiktok", "project.json", "AGENTS.md"})

    def test_legacy_bind_adopts_edl_and_saved_composition(self):
        project = store.create("legacy-resume", "recording", self.root)
        data = store.load(project)
        data["schema_version"] = 1
        store.save(project / "project.json", data)
        for folder in ("record", "sources", "brief", "recording", "revisions/r001"):
            (project / folder).mkdir(parents=True, exist_ok=True)
        legacy = self.root / "legacy"
        legacy.mkdir()
        shutil.copyfile(self.source, legacy / "tight.mp4")
        shutil.copyfile(self.source, legacy / "final.mp4")
        (legacy / "index.html").write_text("saved composition")
        (legacy / "edl.json").write_text(json.dumps({
            "sources": {"tight": "tight.mp4"}, "ranges": [{"source": "tight", "start": 0, "end": 1}]}))
        imported = store.import_legacy(project, legacy)
        cli.bind(argparse.Namespace(project=str(project), media=str(imported / "tight.mp4"),
                                   edl=str(imported / "edl.json"), edited_media=str(imported / "final.mp4"),
                                   composition=str(imported)))
        data = store.load(project)
        self.assertTrue(store.stage_valid(project, data, "edit"))
        self.assertEqual(cli.composition(project, data), imported)
        self.assertEqual((imported / "index.html").read_text(), "saved composition")
        self.assertTrue((project / "output/edit/edl.json").exists())

    def test_motion_rebind_updates_provenance_without_changing_html(self):
        cli.motion(argparse.Namespace(project=str(self.project), rebind=False))
        cli.audio(argparse.Namespace(project=str(self.project), lufs=None, cut_silence=False,
                                     threshold="audio:threshold=0.04", margin="0.2s"))
        data = store.load(self.project)
        path = store.local(self.project, data["composition"]) / "index.html"
        before = path.read_bytes()
        with self.assertRaises(ValueError):
            cli.composition(self.project, data)
        cli.motion(argparse.Namespace(project=str(self.project), rebind=True))
        self.assertEqual(cli.composition(self.project, store.load(self.project)), path.parent)
        self.assertEqual(path.read_bytes(), before)

    def test_failed_binding_keeps_selection_and_allows_corrected_retry(self):
        legacy = self.project / ".tiktok/revisions/r001/imported"
        legacy.mkdir(parents=True)
        shutil.copyfile(self.source, legacy / "prepared.mp4")
        (legacy / "edl.json").write_text(json.dumps({
            "sources": {"clip": "prepared.mp4"}, "ranges": [{"source": "clip", "start": 0, "end": 1}]}))
        args = argparse.Namespace(project=str(self.project), media=str(legacy / "prepared.mp4"),
                                  edl=str(legacy / "edl.json"), edited_media=str(legacy / "missing.mp4"),
                                  composition=None)
        before = (self.project / "project.json").read_bytes()
        with self.assertRaises(FileNotFoundError):
            cli.bind(args)
        self.assertEqual((self.project / "project.json").read_bytes(), before)
        self.assertFalse((self.project / "output/edit/edl.json").exists())
        args.edited_media = str(legacy / "prepared.mp4")
        cli.bind(args)
        cli.bind(args)
        self.assertTrue(store.stage_valid(self.project, store.load(self.project), "edit"))

    def test_bind_rejects_stale_stage_before_changing_selection(self):
        cli.motion(argparse.Namespace(project=str(self.project), rebind=False))
        cli.audio(argparse.Namespace(project=str(self.project), lufs=None, cut_silence=False,
                                     threshold="audio:threshold=0.04", margin="0.2s"))
        other = self.root / "other.mp4"
        shutil.copyfile(self.source, other)
        before = (self.project / "project.json").read_bytes()
        with self.assertRaises(ValueError):
            cli.bind(argparse.Namespace(project=str(self.project), media=str(other),
                                       edl=None, edited_media=None, composition=None))
        self.assertEqual((self.project / "project.json").read_bytes(), before)

    def test_bind_imported_edit_rejects_existing_audio_pipeline_before_publication(self):
        cli.audio(argparse.Namespace(project=str(self.project), lufs=None, cut_silence=False,
                                     threshold="audio:threshold=0.04", margin="0.2s"))
        edl = self.root / "existing.json"
        edl.write_text(json.dumps({"sources": {"clip": str(self.imported)},
                                  "ranges": [{"source": "clip", "start": 0, "end": 1}]}))
        before = (self.project / "project.json").read_bytes()
        with self.assertRaises(ValueError):
            cli.bind(argparse.Namespace(project=str(self.project), media=str(self.imported),
                                       edl=str(edl), edited_media=str(self.imported), composition=None))
        self.assertEqual((self.project / "project.json").read_bytes(), before)
        self.assertFalse((self.project / "output/edit/edl.json").exists())

    def test_invalid_supplied_edl_is_not_adopted(self):
        edl = self.root / "bad.json"
        value = {"sources": {"clip": str(self.imported)}, "ranges": [{"source": "clip", "start": 0, "end": 100}]}
        edl.write_text(json.dumps(value))
        args = argparse.Namespace(project=str(self.project), edl=str(edl))
        with self.assertRaises(ValueError):
            cli.edit(args)
        self.assertFalse((self.project / "output/edit/edl.json").exists())
        value["ranges"][0]["end"] = 1
        edl.write_text(json.dumps(value))
        cli.edit(args)
        self.assertTrue(store.stage_valid(self.project, store.load(self.project), "edit"))

    def test_rotated_recording_uses_display_geometry(self):
        rotated = self.root / "rotated.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-display_rotation", "90",
                        "-i", str(self.source), "-c", "copy", str(rotated)], check=True)
        store.add_source(self.project, rotated)
        cli.motion(argparse.Namespace(project=str(self.project), rebind=False))
        data = store.load(self.project)
        meta = json.loads((store.local(self.project, data["composition"]) / "meta.json").read_text())
        self.assertEqual(meta["production"]["resolution"], "240x320")

    def test_kinetic_typography_initializes_a_neutral_composition(self):
        project = store.create("kinetic", "kinetic-typography", self.root)
        narration = self.root / "narration.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(self.source), "-vn", str(narration)], check=True)
        store.add_source(project, narration)
        cli.motion(argparse.Namespace(project=str(project)))
        data = store.load(project)
        composition = store.local(project, data["composition"])
        from fayaaeditor.design.typography import static_font_report

        self.assertEqual("generic", static_font_report(str(composition))["status"])
        self.assertTrue((composition / "assets/audio/voice.wav").is_file())
        self.assertIn("DRAFT: AUTHOR NATIVE SCENES", (composition / "index.html").read_text())
        self.assertIn("Explicitly text-led", (composition / "DESIGN.md").read_text())


if __name__ == "__main__":
    unittest.main()
