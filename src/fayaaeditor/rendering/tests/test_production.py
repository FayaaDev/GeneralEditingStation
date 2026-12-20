"""Production pipeline: brief/state/gates/critics/QA, and the numeric trace path.

Browser tests run only when node and the pinned tracer are installed
(`python3 src/fayaaeditor/rendering/cli.py trace <project> --install`); everything else is offline.
"""

from __future__ import annotations

import argparse
import glob
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(_ROOT))

from fayaaeditor.rendering import prerender, production as P, production_cli as C, trace as T  # noqa: E402

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "trace_project")

LEGACY_HTML = """<!doctype html><html><head><style>
.t { font-family: sans-serif; }
</style></head><body>
<div id="root" data-composition-id="main" data-width="320" data-height="180" data-duration="2">
  <section id="s1" class="clip" data-start="0" data-duration="1" data-track-index="0"><h1>Hello</h1>%s</section>
  <section id="s2" class="clip" data-start="1" data-duration="1" data-track-index="0"><h1>World</h1></section>
</div></body></html>"""


def quiet(fn, *a, **k):
    with redirect_stdout(io.StringIO()):
        return fn(*a, **k)


class ProjectBase(unittest.TestCase):
    extra_html = ""
    meta = {"name": "legacy", "brand": "generic", "audio": {"requested": False},
            "outputs": {"master": {"resolution": "320x180"}}}  # the fixture declares its own format

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ms-prod-")
        self.p = os.path.join(self.tmp, "proj")
        os.makedirs(os.path.join(self.p, "assets"))
        self.write("index.html", LEGACY_HTML % self.extra_html)
        self.write("meta.json", json.dumps(self.meta))
        self.write("package.json", '{"scripts": {"render": "bunx --bun hyperframes@0.0.1 render"}}')

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def write(self, name, text):
        with open(os.path.join(self.p, name), "w", encoding="utf-8") as fh:
            fh.write(text)


class TestProductionHash(ProjectBase):
    def test_production_reuses_only_the_requested_delivery(self):
        meta = dict(self.meta, production={"delivery": {"file": "renders/first.mp4"},
                                          "policy": {"require_review": True}})
        self.write("meta.json", json.dumps(meta))
        phash = P.production_hash(self.p)
        for stage in P.PRE_RENDER:
            P.record(self.p, stage, P.PASS, "approved", phash=phash)
        os.makedirs(os.path.join(self.p, "renders"))
        self.write("renders/first.mp4", "approved render")
        first = os.path.join(self.p, "renders/first.mp4")
        P.record(self.p, "render", P.PASS, "rendered", phash=phash,
                 details={"output": first, "sha256": P._sha(first)})
        parser = argparse.ArgumentParser()
        C.register_subcommands(parser.add_subparsers())
        args = parser.parse_args(["production", self.p, "--no-trace", "--no-check"])

        def fake_render(cmd, **kwargs):
            with open(cmd[cmd.index("-o") + 1], "w") as stream:
                stream.write("new render")
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with mock.patch.object(P, "_bunx_hf", return_value=["bunx", "--bun", "hyperframes"]), \
                mock.patch.object(P.subprocess, "run", side_effect=fake_render) as render, \
                mock.patch.object(C, "run_validation") as validation, \
                mock.patch.object(C, "run_stills") as stills, \
                mock.patch.object(C, "run_critic_packs") as critics, \
                mock.patch.object(C, "run_qa", return_value=P.PASS):
            self.assertEqual(quiet(C.cmd_production, args), C.EXIT_OK)
            render.assert_not_called()
            meta["production"]["delivery"]["file"] = "renders/retry.mp4"
            self.write("meta.json", json.dumps(meta))
            self.assertEqual(quiet(C.cmd_production, args), C.EXIT_OK)
            render.assert_called_once()
            retry = os.path.join(self.p, "renders/retry.mp4")
            self.assertTrue(os.path.isfile(retry))
            self.assertEqual(P.load_state(self.p)["stages"]["render"]["details"]["output"], retry)
            self.assertEqual(P.production_hash(self.p), phash)
            self.assertEqual(quiet(C.cmd_production, args), C.EXIT_OK)
            render.assert_called_once()
            validation.assert_not_called()
            stills.assert_not_called()
            critics.assert_not_called()

    def test_delivery_filename_retry_preserves_strict_approval(self):
        meta = dict(self.meta, production={"delivery": {"file": "renders/first.mp4", "codec": "h264"},
                                          "policy": {"require_review": True}})
        self.write("meta.json", json.dumps(meta))
        phash = P.production_hash(self.p)
        composition = T.composition_hash(self.p)
        for stage in P.PRE_RENDER:
            P.record(self.p, stage, P.PASS, "approved", phash=phash)

        meta["production"]["delivery"]["file"] = "renders/retry.mp4"
        self.write("meta.json", json.dumps(meta, indent=2))
        retry_hash = P.production_hash(self.p)
        self.assertEqual(T.composition_hash(self.p), composition)
        self.assertEqual(retry_hash, phash)
        brief, _ = P.load_brief(self.p)
        self.assertEqual(brief["delivery"]["file"], "renders/retry.mp4")
        self.assertEqual(P.stage_status(P.load_state(self.p), "motion_critic", retry_hash), P.PASS)
        self.assertEqual(P.gate_reasons(self.p, retry_hash, brief, True), [])

    def test_content_and_other_settings_invalidate_approval(self):
        meta = dict(self.meta, production={"delivery": {"file": "renders/first.mp4", "codec": "h264"},
                                          "policy": {"require_review": True}})
        self.write("meta.json", json.dumps(meta))
        phash = P.production_hash(self.p)
        P.record(self.p, "motion_critic", P.PASS, "approved", phash=phash)
        for name, content in (
            ("meta.json", json.dumps(dict(meta, brand="changed"))),
            ("meta.json", json.dumps(dict(meta, production={"delivery": {
                "file": "renders/first.mp4", "codec": "hevc"}, "policy": {"require_review": True}}))),
            ("meta.json", json.dumps(dict(meta, production={"delivery": meta["production"]["delivery"],
                                                           "policy": {"require_review": False}}))),
            ("spec.json", '{"scenes": [{"id": "changed"}]}'),
            ("index.html", LEGACY_HTML % "<p>changed</p>"),
        ):
            with self.subTest(file=name, content=content):
                self.write(name, content)
                changed = P.production_hash(self.p)
                self.assertNotEqual(changed, phash)
                self.assertEqual(P.stage_status(P.load_state(self.p), "motion_critic", changed), "STALE")
                self.write("meta.json", json.dumps(meta))
                self.write("index.html", LEGACY_HTML % "")
                if name == "spec.json":
                    os.remove(os.path.join(self.p, name))

    def test_malformed_metadata_is_not_discarded_or_repaired(self):
        phash = P.production_hash(self.p)
        for content in ('{"production":', '["invalid"]', '{"production": ["invalid"]}',
                        '{"production": {"delivery": ["invalid"]}}'):
            with self.subTest(content=content):
                self.write("meta.json", content)
                self.assertNotEqual(P.production_hash(self.p), phash)
                with self.assertRaises((ValueError, AttributeError)):
                    P.load_brief(self.p)
        hashes = set()
        for filename in ([], {}, 123, None, "renders/valid.mp4"):
            self.write("meta.json", json.dumps(dict(self.meta, production={"delivery": {"file": filename}})))
            hashes.add(P.production_hash(self.p))
        self.assertEqual(len(hashes), 5, "malformed filename values must remain part of the identity")


class TestBriefAndCompatibility(ProjectBase):
    def test_hyperframes_forces_bun_despite_node_shebang(self):
        with mock.patch.object(P.shutil, "which", return_value="/bin/bunx"):
            self.assertEqual(P._bunx_hf(self.p), ["/bin/bunx", "--bun", "hyperframes@0.0.1"])

    def test_existing_project_remains_compatible(self):
        brief, bf = P.load_brief(self.p)
        self.assertEqual((brief["fps"], brief["resolution"], brief["audio"]), (30, "320x180", "none"))
        self.assertEqual(brief["sources"]["resolution"], "meta.outputs")
        self.assertFalse([f for f in bf if f["severity"] == prerender.ERROR])
        spec, sf = P.load_spec(self.p)
        self.assertIsNone(spec)
        self.assertEqual(sf, [])
        with mock.patch.object(T, "availability", return_value={"available": False, "reason": "no tracer"}):
            self.assertIsNone(quiet(C.run_brief_spec_build, self.p))
            st = quiet(C.run_validation, self.p, True, False, False)
        self.assertIn(st, (P.PASS, P.WARN))
        self.assertEqual(sorted(os.listdir(self.p)), ["assets", "index.html", "meta.json", "output",
                                                      "package.json"], "only output/ is added")

    def test_brief_block_overrides_and_validates(self):
        meta = dict(self.meta, production={"audio": "music+sfx", "fps": 30, "required_text": ["Hello"],
                                           "policy": {"warnings_block": True}})
        self.write("meta.json", json.dumps(meta))
        brief, bf = P.load_brief(self.p)
        self.assertEqual((brief["audio"], brief["policy"]["warnings_block"]), ("music+sfx", True))
        self.write("meta.json", json.dumps(dict(self.meta, production={"audio": "loud", "resolution": "1x1"})))
        _, bf = P.load_brief(self.p)
        self.assertEqual(sorted(f["code"] for f in bf if f["severity"] == prerender.ERROR),
                         ["bad_audio_policy", "resolution_mismatch"])

    def test_required_and_forbidden_text(self):
        self.write("meta.json", json.dumps(dict(self.meta, production={"required_text": ["Missing words"],
                                                                         "forbidden_text": ["World"]})))
        brief, _ = P.load_brief(self.p)
        self.assertEqual(sorted(f["code"] for f in P.check_build(self.p, brief) if f["severity"] == "ERROR"),
                          ["forbidden_text_present", "required_text_missing"])

    def test_supplied_narration_is_an_explicit_audio_policy(self):
        self.write("meta.json", json.dumps(dict(self.meta, production={"audio": "narration"})))
        brief, findings = P.load_brief(self.p)
        self.assertEqual(brief["audio"], "narration")
        self.assertFalse([f for f in findings if f["severity"] == prerender.ERROR])

    def test_faceless_stale_build_is_rechecked_at_render_gate(self):
        from fayaaeditor.rendering import faceless, faceless_render
        self.write("shot-plan.json", "{}")
        brief, _ = P.load_brief(self.p)
        with mock.patch.object(faceless_render, "check_current", side_effect=faceless.FacelessError("rebuild")):
            findings = P.check_build(self.p, brief)
            reasons = P.gate_reasons(self.p, P.production_hash(self.p), brief, False)
        self.assertIn("faceless_build_stale", [f["code"] for f in findings])
        self.assertTrue(any("rebuild" in reason for reason in reasons))


class TestProductionOutputPaths(ProjectBase):
    def managed(self):
        Path(self.tmp, "project.json").write_text("{}")
        return Path(self.tmp, "output").resolve()

    def test_nested_managed_composition_outputs_and_hash(self):
        output = self.managed()
        before = P.production_hash(self.p)
        brief, _ = P.load_brief(self.p)
        self.assertEqual(P.prod_dir(self.p), str(output / "production"))
        self.assertEqual(T.trace_path(self.p), str(output / "production/trace.json"))
        self.assertEqual(P.delivery_path(self.p, brief), str(output / "renders/video.mp4"))
        quiet(C.run_brief_spec_build, self.p)
        quiet(C.run_validation, self.p, False, False, False)
        P.report(self.p)
        self.assertTrue((output / "production/state.json").is_file())
        self.assertTrue((output / "production/validation.json").is_file())
        self.assertTrue((output / "production/report.md").is_file())
        self.assertFalse(Path(self.p, "production").exists())
        self.assertEqual(P.production_hash(self.p), before)

    def test_managed_explicit_delivery_stays_under_output(self):
        output = self.managed()
        for file, expected in (
            ("renders/custom.mp4", output / "renders/custom.mp4"),
            (str(output / "selected.mp4"), output / "selected.mp4"),
            (str(Path(self.tmp, "outside.mp4")), output / "outside.mp4"),
            ("../../escape.mp4", output / "escape.mp4"),
        ):
            with self.subTest(file=file):
                self.assertEqual(P.delivery_path(self.p, {"delivery": {"file": file}}), str(expected))

    def test_legacy_approval_survives_first_new_record(self):
        output = self.managed()
        phash = P.production_hash(self.p)
        legacy = Path(self.p, "production/state.json")
        legacy.parent.mkdir()
        state = {"schema": P.SCHEMA, "stages": {"motion_critic": {
            "status": P.PASS, "hash": phash, "summary": "saved verdict"}}, "history": []}
        legacy.write_text(json.dumps(state))
        self.assertEqual(P.stage_status(P.load_state(self.p), "motion_critic", phash), P.PASS)
        P.record(self.p, "build", P.PASS, "checked", phash=phash)
        self.assertEqual(json.loads(legacy.read_text()), state)
        self.assertEqual(P.stage_status(P.load_state(self.p), "motion_critic", phash), P.PASS)
        self.assertTrue((output / "production/state.json").is_file())
        self.write("index.html", LEGACY_HTML % "<p>changed</p>")
        self.assertEqual(P.stage_status(P.load_state(self.p), "motion_critic",
                                       P.production_hash(self.p)), "STALE")

    def test_new_state_and_trace_take_precedence_even_if_malformed(self):
        self.managed()
        legacy = Path(self.p, "production")
        legacy.mkdir()
        (legacy / "state.json").write_text('{"stages":{"old":{}},"history":[]}')
        (legacy / "trace.json").write_text(json.dumps({"schema": T.SCHEMA, "cache_key": "old"}))
        self.assertIsNotNone(T.load_cached(self.p, "old"))
        output = Path(P.prod_dir(self.p))
        output.mkdir(parents=True)
        (output / "state.json").write_text("{")
        (output / "trace.json").write_text("{")
        self.assertEqual(P.load_state(self.p)["stages"], {})
        self.assertIsNone(T.load_cached(self.p, "old"))

    def test_legacy_validation_and_trace_are_read_without_moving(self):
        self.managed()
        legacy = Path(self.p, "production")
        legacy.mkdir()
        phash = P.production_hash(self.p)
        validation = {"hash": phash, "findings": []}
        (legacy / "validation.json").write_text(json.dumps(validation))
        (legacy / "trace.json").write_text(json.dumps({"schema": T.SCHEMA, "cache_key": "saved"}))
        self.assertEqual(C._load_validation(self.p, phash), validation)
        self.assertIsNotNone(T.load_cached(self.p, "saved"))
        self.assertIsNone(T.load_cached(self.p, "stale"))
        self.assertFalse(Path(P.prod_dir(self.p)).exists())

    def test_generated_local_scripts_are_not_composition_inputs(self):
        output = Path(self.p, "output")
        output.mkdir()
        (output / "production").mkdir()
        script = output / "production/generated.js"
        script.write_text("first")
        self.write("index.html", LEGACY_HTML % '<script src="output/production/generated.js"></script>')
        before = T.composition_hash(self.p)
        script.write_text("second")
        self.assertEqual(T.composition_hash(self.p), before)

    def test_legacy_composition_hashes_referenced_output_scripts(self):
        output = self.managed()
        output.mkdir()
        script = output / "shared.js"
        script.write_text("first")
        self.write("index.html", LEGACY_HTML % '<script src="../output/shared.js"></script>')
        before = T.composition_hash(self.p)
        script.write_text("second")
        self.assertNotEqual(T.composition_hash(self.p), before)

    def test_composition_inside_output_still_invalidates_saved_approval(self):
        output = self.managed()
        nested = output / "motion-001"
        shutil.copytree(self.p, nested)
        before = P.production_hash(str(nested))
        P.record(str(nested), "motion_critic", P.PASS, "saved verdict", phash=before)
        self.assertEqual(P.production_hash(str(nested)), before)
        (nested / "index.html").write_text(LEGACY_HTML % "<p>changed</p>")
        after = P.production_hash(str(nested))
        self.assertNotEqual(after, before)
        self.assertEqual(P.stage_status(P.load_state(str(nested)), "motion_critic", after), "STALE")

    def test_snapshot_default_is_owning_output(self):
        output = self.managed()
        with mock.patch.object(P, "_bunx_hf", return_value=["bunx", "--bun", "hyperframes"]), \
                mock.patch.object(P.subprocess, "run",
                                  return_value=subprocess.CompletedProcess([], 0, "", "")) as run:
            P.snapshot(self.p, [])
        args = run.call_args.args[0]
        self.assertEqual(args[args.index("-o") + 1], str(output / "snapshots"))


class TestHandlePlaceholder(ProjectBase):
    """The template placeholder @your_handle must never reach a render."""

    def codes(self, footer):
        self.write("index.html", LEGACY_HTML % footer)
        brief, _ = P.load_brief(self.p)
        return [f["code"] for f in P.check_build(self.p, brief) if f["severity"] == prerender.ERROR]

    def test_unresolved_placeholder_blocks_the_build(self):
        self.assertEqual(self.codes('<span class="t-handle">@your_handle</span>'), ["handle_placeholder"])
        self.assertEqual(quiet(C.run_brief_spec_build, self.p), "build", "blocked before validation and render")

    def test_real_handle_is_accepted(self):
        self.assertEqual(self.codes('<span class="t-handle">@example_studio</span>'), [])

    def test_no_handle_is_accepted(self):
        self.assertEqual(self.codes(""), [])
        self.assertEqual(self.codes("<!-- footer handle: @your_handle (removed on purpose) -->"), [])


class TestTemplatesAreRunnable(unittest.TestCase):
    """Every shipped project directory pins the known-good runtime and has one root composition."""
    projects = sorted(os.path.dirname(p) for p in glob.glob(
        os.path.join(str(__import__("pathlib").Path(__file__).resolve().parents[4]), "templates", "**", "hyperframes.json"), recursive=True))

    def test_every_template_pins_the_known_good_hyperframes(self):
        self.assertTrue(self.projects)
        for project in self.projects:
            self.assertEqual(T.pinned_version(project), T.HYPERFRAMES_VERSION, project)

    def test_documentation_names_only_the_known_good_hyperframes(self):
        repo = str(__import__("pathlib").Path(__file__).resolve().parents[4])
        for path in glob.glob(os.path.join(repo, "**", "*.md"), recursive=True):
            with open(path, encoding="utf-8") as fh:
                versions = set(re.findall(r"hyperframes@(\d+\.\d+\.\d+)", fh.read()))
            self.assertLessEqual(versions, {T.HYPERFRAMES_VERSION}, os.path.relpath(path, repo))

    def test_one_root_composition_per_project_directory(self):
        for project in self.projects:
            roots = []
            for path in glob.glob(os.path.join(project, "*.html")):
                with open(path, encoding="utf-8") as fh:
                    if "data-composition-id" in fh.read():
                        roots.append(os.path.basename(path))
            self.assertEqual(roots, ["index.html"], project)


class TestExpectedFormat(ProjectBase):
    """The expected format is declared (default 1920x1080), never read from the composition."""
    bare = {"name": "legacy", "brand": "generic", "audio": {"requested": False}}

    def errors(self):
        brief, bf = P.load_brief(self.p)
        return brief, [f["code"] for f in bf if f["severity"] == prerender.ERROR]

    def html(self, w, h):
        self.write("index.html", (LEGACY_HTML % "").replace('data-width="320" data-height="180"',
                                                           'data-width="%d" data-height="%d"' % (w, h)))

    def test_default_standard_output_is_1920x1080(self):
        self.write("meta.json", json.dumps(self.bare))
        self.html(1920, 1080)
        brief, errs = self.errors()
        self.assertEqual((brief["resolution"], brief["sources"]["resolution"], errs),
                         ("1920x1080", "default", []))

    def test_undeclared_portrait_composition_is_an_error(self):
        self.write("meta.json", json.dumps(self.bare))
        self.html(1080, 1920)
        brief, errs = self.errors()
        self.assertEqual((brief["resolution"], errs), ("1920x1080", ["resolution_mismatch"]))

    def test_explicit_portrait_override(self):
        self.write("meta.json", json.dumps(dict(self.bare, format="portrait")))
        self.html(1080, 1920)
        brief, errs = self.errors()
        self.assertEqual((brief["resolution"], brief["sources"]["resolution"], errs),
                         ("1080x1920", "meta.format", []))
        self.html(1920, 1080)
        self.assertEqual(self.errors()[1], ["resolution_mismatch"], "portrait declared, landscape built")


class TestRequiredFont(ProjectBase):
    def test_wrong_primary_family_is_a_build_error(self):
        os.makedirs(os.path.join(self.p, "lib"))
        self.write("lib/type-scale.json", '{"font": {"family": "Alexandria"}}')
        brief, _ = P.load_brief(self.p)
        codes = [f["code"] for f in P.check_build(self.p, brief) if f["severity"] == prerender.ERROR]
        self.assertEqual(codes, ["font_required_mismatch"])  # LEGACY_HTML declares no Alexandria


class TestVisualFirst(ProjectBase):
    def codes(self):
        brief, _ = P.load_brief(self.p)
        return sorted({f["code"] for f in P.check_build(self.p, brief) if f["severity"] == prerender.ERROR})

    def test_storyboard_without_the_visual_story_block_blocks_the_build(self):
        self.assertEqual(self.codes(), [], "legacy project without a storyboard: warned, not blocked")
        self.write("storyboard.md", "# Storyboard\n\n1. headline\n2. list\n")
        self.assertEqual(self.codes(), ["visual_role_missing", "visual_story_missing"])
        self.write("meta.json", json.dumps(dict(self.meta, production={"policy": {"visual_story": False}})))
        self.assertEqual(self.codes(), [], "explicit opt-out for a legacy project")


class TestGates(ProjectBase):
    extra_html = '<img src="assets/logo.png">'

    def gate(self, **kw):
        brief, _ = P.load_brief(self.p)
        ctx = P.context(self.p, brief, None)
        with mock.patch.object(P.subprocess, "run") as run:
            r = P.render(self.p, brief, ctx, P.production_hash(self.p), **kw)
        return r, run

    def record_pre(self, validation=P.PASS):
        h = P.production_hash(self.p)
        for s in ("brief", "spec", "build"):
            P.record(self.p, s, P.PASS, "ok", phash=h)
        P.record(self.p, "validation", validation, "x", phash=h)

    def test_missing_required_asset_blocks_render(self):
        self.record_pre()
        r, run = self.gate()
        self.assertTrue(r["blocked"])
        self.assertTrue(any("assets/logo.png" in x for x in r["reasons"]))
        run.assert_not_called()

    def test_faceless_rerender_preserves_previous_export_without_overwrite(self):
        self.write("faceless-build.json", "{}")
        os.makedirs(os.path.join(self.p, "output", "renders"))
        self.write("output/renders/video.mp4", "previous approved export")
        output = os.path.join(self.p, "output/renders/video.mp4")
        P.record(self.p, "render", P.PASS, "previous render", phash=P.production_hash(self.p),
                 details={"sha256": P._sha(output), "output": output})
        with mock.patch.object(P, "gate_reasons", return_value=[]):
            result, run = self.gate()
        self.assertTrue(result["blocked"])
        run.assert_not_called()
        with open(output) as stream:
            self.assertEqual(stream.read(), "previous approved export")

    def test_blocking_validation_prevents_render(self):
        self.write("assets/logo.png", "png")
        self.record_pre(P.FAIL)
        r, run = self.gate()
        self.assertTrue(r["blocked"])
        self.assertTrue(any(x.startswith("validation: FAIL") for x in r["reasons"]))
        run.assert_not_called()

    def test_validation_not_run_or_stale_blocks_render(self):
        self.write("assets/logo.png", "png")
        r, run = self.gate()
        self.assertTrue(any("validation: NOT RUN" in x for x in r["reasons"]))
        self.record_pre()
        self.write("index.html", LEGACY_HTML % "<p>edited</p>")  # builder edits after validation
        r, run = self.gate()
        self.assertTrue(any("validation: STALE" in x for x in r["reasons"]))
        run.assert_not_called()

    def test_warnings_do_not_block_render_by_default(self):
        self.write("assets/logo.png", "png")
        self.record_pre(P.WARN)
        brief, _ = P.load_brief(self.p)
        self.assertEqual(P.gate_reasons(self.p, P.production_hash(self.p), brief, False), [])
        brief["policy"]["warnings_block"] = True
        self.assertTrue(P.gate_reasons(self.p, P.production_hash(self.p), brief, False))

    def test_review_required_blocks_until_critics_pass(self):
        self.write("assets/logo.png", "png")
        self.record_pre()
        brief, _ = P.load_brief(self.p)
        reasons = P.gate_reasons(self.p, P.production_hash(self.p), brief, True)
        self.assertTrue(any(r.startswith("motion_critic") for r in reasons))

    def test_critics_are_advisory_unless_review_required(self):
        self.write("assets/logo.png", "png")
        self.record_pre()
        brief, _ = P.load_brief(self.p)
        h = P.production_hash(self.p)
        self.assertEqual(P.gate_reasons(self.p, h, brief, False), [], "no review started: render allowed")
        P.record(self.p, "motion_critic", P.PENDING, "awaiting", phash=h)
        self.assertEqual(P.gate_reasons(self.p, h, brief, False), [], "optional critic never blocks")
        P.record(self.p, "motion_critic", P.FAIL, "8 findings", phash=h)
        self.assertEqual(P.gate_reasons(self.p, h, brief, False), [], "optional critic never blocks")
        self.assertTrue(any(r.startswith("motion_critic: FAIL") for r in P.gate_reasons(self.p, h, brief, True)),
                        "strict mode still gates on the critic")

    def test_override_is_visible(self):
        self.record_pre(P.FAIL)
        brief, _ = P.load_brief(self.p)
        ctx = P.context(self.p, brief, None)
        out = os.path.join(self.p, "output", "renders", "video.mp4")

        def fake_render(cmd, **kw):
            os.makedirs(os.path.dirname(out), exist_ok=True)
            open(out, "w").close()
            return subprocess.CompletedProcess(cmd, 0, "", "")
        with mock.patch.object(P.subprocess, "run", side_effect=fake_render), \
                mock.patch.object(P, "_bunx_hf", return_value=["bunx", "--bun", "hyperframes"]):
            r = P.render(self.p, brief, ctx, P.production_hash(self.p), override="client deadline")
        self.assertEqual(r["status"], P.PASS)
        self.assertIn("OVERRIDE: client deadline", r["summary"])
        self.assertTrue(r["bypassed"])

    def test_render_fps_arguments_preserve_integer_and_fractional_rates(self):
        self.write("assets/logo.png", "png")
        self.record_pre()
        brief, _ = P.load_brief(self.p)
        ctx = P.context(self.p, brief, None)
        for fps, expected in ((24.0, "24"), (30, "30"), (25.0, "25"),
                              (30000 / 1001, "30000/1001"),
                              (24000 / 1001, "24000/1001"),
                              (60000 / 1001, "60000/1001"), (29.97, "2997/100"),
                              (29.1234567890123, "291234567890123/10000000000000")):
            with self.subTest(fps=fps):
                ctx["fps"] = fps
                with mock.patch.object(P, "_bunx_hf", return_value=["bunx", "--bun", "hyperframes"]), \
                        mock.patch.object(P.subprocess, "run",
                                          return_value=subprocess.CompletedProcess([], 1, "", "synthetic stop")) as run:
                    result = P.render(self.p, brief, ctx, P.production_hash(self.p))
                self.assertFalse(result["blocked"], result)
                args = run.call_args.args[0]
                self.assertEqual(args[args.index("-f") + 1], expected)
                self.assertEqual(float(P.Fraction(expected)), fps)

    def test_refuses_to_overwrite_foreign_render(self):
        self.write("assets/logo.png", "png")
        self.record_pre()
        os.makedirs(os.path.join(self.p, "output", "renders"))
        self.write("output/renders/video.mp4", "someone else's master")
        r, run = self.gate()
        self.assertTrue(r["blocked"])
        run.assert_not_called()


class TestCritics(ProjectBase):
    def verdict(self, **kw):
        doc = {"critic": "motion", "reviewer": "motion-critic", "pack": "abc", "verdict": "PASS",
               "findings": []}
        doc.update(kw)
        return P.validate_critic_record(doc, "motion", "abc")

    def finding(self, sev):
        return {"severity": sev, "scene": "s1", "frame": 3, "issue": "i", "evidence": "e", "correction": "c"}

    def test_builder_cannot_judge(self):
        _, errs = self.verdict(reviewer="builder")
        self.assertTrue(any("builder ≠ judge" in e for e in errs))

    def test_stale_pack_refused(self):
        _, errs = self.verdict(pack="old")
        self.assertTrue(any("stale" in e for e in errs))

    def test_findings_need_location_and_correction(self):
        _, errs = self.verdict(findings=[{"severity": "MINOR", "issue": "x"}])
        self.assertEqual(len(errs), 3)

    def test_stricter_verdict_wins(self):
        rec, _ = self.verdict(verdict="PASS", findings=[self.finding("BLOCKING")])
        self.assertEqual(rec["verdict"], P.FAIL)
        rec, _ = self.verdict(verdict="PASS", findings=[self.finding("MAJOR")])
        self.assertEqual(rec["verdict"], P.WARN)
        rec, _ = self.verdict(verdict="PASS", findings=[self.finding("MINOR")])
        self.assertEqual(rec["verdict"], P.WARN)
        rec, _ = self.verdict(verdict="FAIL", findings=[])
        self.assertEqual(rec["verdict"], P.FAIL)

    def test_fix_loop_escalates(self):
        state = {"stages": {}, "history": [
            {"stage": "motion_critic", "status": P.FAIL, "hash": h} for h in ("a", "b", "b", "c")]}
        self.assertEqual(P.fix_iterations(state), 3)


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg required")
class TestQA(ProjectBase):
    def media(self, audio):
        out = os.path.join(self.tmp, "v.mp4")
        cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=30:duration=2"]
        if audio:
            cmd += ["-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-shortest"]
        subprocess.run(cmd + ["-c:v", "libx264", "-pix_fmt", "yuv420p", out], check=True)
        return out

    def test_silent_project_skips_audio_and_verifies_no_stream(self):
        brief, _ = P.load_brief(self.p)
        ctx = P.context(self.p, brief, None)
        path = self.media(audio=False)
        self.assertEqual([f for f in P.qa(path, brief, ctx) if f["severity"] == prerender.ERROR], [])
        status, _ = P.audio_qa(path, brief, ctx)
        self.assertEqual(status, P.SKIPPED)
        noisy = self.media(audio=True)
        self.assertIn("unexpected_audio", [f["code"] for f in P.qa(noisy, brief, ctx)])

    def test_render_at_the_wrong_size_fails_qa(self):
        brief, _ = P.load_brief(self.p)
        ctx = P.context(self.p, brief, None)
        wrong = dict(brief, resolution="1920x1080")  # declared format differs from the 320x180 render
        self.assertIn("resolution", [f["code"] for f in P.qa(self.media(audio=False), wrong, ctx)
                                     if f["severity"] == prerender.ERROR])

    def test_qa_detects_spec_mismatch_and_missing_audio(self):
        self.write("meta.json", json.dumps(dict(self.meta, production={"audio": "sfx", "fps": 25})))
        brief, _ = P.load_brief(self.p)
        ctx = P.context(self.p, brief, None)
        path = self.media(audio=False)
        self.assertIn("fps", [f["code"] for f in P.qa(path, brief, ctx)])
        status, f = P.audio_qa(path, brief, ctx)
        self.assertEqual((status, f[0]["code"]), (P.FAIL, "missing_audio"))
        status, f = P.audio_qa(self.media(audio=True), brief, ctx)
        self.assertIn("loudness_measured", [x["code"] for x in f])
        self.assertNotEqual(status, P.FAIL)


class TestTraceCacheAndFailure(unittest.TestCase):
    """Trace path without a browser: the adapter is replaced by a recorded trace."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ms-trace-")
        self.p = os.path.join(self.tmp, "fx")
        shutil.copytree(FIXTURE, self.p)
        brief, _ = P.load_brief(self.p)
        self.ctx = P.context(self.p, brief, None)
        frames = self.ctx["frames"]
        y = [0.0] * frames
        y[15] = 120.0
        self.raw = {"ok": True, "duration": 3, "fps": 30, "frames": frames, "width": 320, "height": 180,
                    "elements": [{"key": "glitch", "reason": "animated", "scene": "s1"}], "truncated": 0,
                    "tracks": {"glitch.y": y, "glitch.alpha": [1] * frames}, "stage_visible": [1] * frames,
                    "reseek_mismatches": [], "timing_ms": {}}

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def patched(self, run):
        return mock.patch.multiple(T, availability=mock.Mock(return_value={"available": True, "version": "x"}),
                                   run_trace=run)

    def test_trace_cache_invalidates_after_composition_change(self):
        run = mock.Mock(return_value=self.raw)
        with self.patched(run):
            self.assertEqual(T.get_trace(self.p, self.ctx)["status"], "traced")
            self.assertEqual(T.get_trace(self.p, self.ctx)["status"], "cached")
            self.assertEqual(run.call_count, 1)
            with open(os.path.join(self.p, "index.html"), "a", encoding="utf-8") as fh:
                fh.write("<!-- edit -->\n")
            self.assertEqual(T.get_trace(self.p, self.ctx)["status"], "traced")
            self.assertEqual(run.call_count, 2)
        doc = T.load_cached(self.p, T.cache_key(self.p, self.ctx, {}))
        self.assertEqual(doc["composition_hash"], T.composition_hash(self.p))

    def test_stale_trace_is_never_used_when_tracer_missing(self):
        with self.patched(mock.Mock(return_value=self.raw)):
            T.get_trace(self.p, self.ctx)
        with open(os.path.join(self.p, "index.html"), "a", encoding="utf-8") as fh:
            fh.write("<!-- edit -->\n")
        with mock.patch.object(T, "availability", return_value={"available": False, "reason": "gone"}):
            self.assertEqual(T.get_trace(self.p, self.ctx)["status"], "unavailable")

    def test_recorded_runtime_spike_is_detected(self):
        with self.patched(mock.Mock(return_value=self.raw)):
            f, info = P.numeric_validation(self.p, self.ctx, None, P.DEFAULT_POLICY)
        self.assertEqual(info["status"], P.FAIL)
        self.assertIn(("one_frame_outlier", 15, "glitch.y"),
                      [(x["code"], x["frame"], x["property"]) for x in f])

    def test_trace_failure_cannot_be_reported_as_pass(self):
        for avail, run in (({"available": False, "reason": "browser trace unavailable: node not found"}, None),
                           ({"available": True, "version": "x"}, {"ok": False, "error": "Chrome crashed"})):
            with mock.patch.object(T, "availability", return_value=avail), \
                    mock.patch.object(T, "run_trace", return_value=run):
                f, info = P.numeric_validation(self.p, self.ctx, None, P.DEFAULT_POLICY)
                self.assertEqual(info["status"], P.SKIPPED)
                self.assertTrue(info["reason"])
                f, info = P.numeric_validation(self.p, self.ctx, None,
                                               dict(P.DEFAULT_POLICY, require_numeric_validation=True))
                self.assertEqual(info["status"], P.FAIL)
                self.assertIn("numeric_validation_required", [x["code"] for x in f])

    def test_report_states_skip_reason(self):
        with mock.patch.object(T, "availability", return_value={"available": False, "reason": "browser trace "
                                                                "unavailable: tracer not installed"}):
            quiet(C.run_brief_spec_build, self.p)
            quiet(C.run_validation, self.p, True, False, False)
        text = P.report(self.p)
        self.assertIn("Numeric trace: SKIPPED — reason: browser trace unavailable", text)


def _tracer_ready():
    v = T.pinned_version(FIXTURE)
    return bool(shutil.which("node")) and bool(v) and T.tracer_installed(v)


@unittest.skipUnless(_tracer_ready(), "browser tracer not installed (src/fayaaeditor/rendering/cli.py trace <p> --install)")
class TestBrowserTrace(unittest.TestCase):
    """Real runtime trace of the CSS-animated fixture (no render)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="ms-btrace-")
        cls.p = os.path.join(cls.tmp, "fx")
        shutil.copytree(FIXTURE, cls.p)
        brief, _ = P.load_brief(cls.p)
        cls.ctx = P.context(cls.p, brief, None)
        cls.first = T.get_trace(cls.p, cls.ctx, refresh=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def validate(self, spec=None):
        f, info = P.numeric_validation(self.p, self.ctx, spec, P.DEFAULT_POLICY)
        return [(x["severity"], x["code"], x["frame"], x["property"]) for x in f], info

    def test_deterministic_trace_identical_twice(self):
        self.assertEqual(self.first["status"], "traced", self.first.get("reason"))
        second = T.get_trace(self.p, self.ctx, refresh=True)
        self.assertEqual(second["trace"]["tracks"], self.first["trace"]["tracks"])
        self.assertEqual(second["trace"]["stage_visible"], self.first["trace"]["stage_visible"])
        self.assertEqual(self.first["trace"]["reseek_mismatches"], [])

    def test_runtime_transform_spike_detected(self):
        got, info = self.validate()
        self.assertIn(("ERROR", "one_frame_outlier", 15, "glitch.y"), got)
        self.assertEqual(info["status"], P.FAIL)

    def test_runtime_opacity_spike_detected(self):
        got, _ = self.validate()
        self.assertIn(("ERROR", "one_frame_outlier", 60, "flash.opacity"), got)

    def test_intentional_runtime_jump_accepted(self):
        got, _ = self.validate()
        self.assertIn(("WARNING", "suspicious_jump", 30, "jumper.x"), got)
        got, _ = self.validate({"discontinuities": [{"kind": "intentional_jump", "frame": 30,
                                                     "property": "jumper.*"}]})
        self.assertNotIn(("WARNING", "suspicious_jump", 30, "jumper.x"), got)
        self.assertIn(("INFO", "jump_accepted", 30, "jumper.x"), got)

    def test_camera_whip_annotation_prevents_false_positive(self):
        got, _ = self.validate()
        self.assertTrue([g for g in got if g[3] == "camera.x" and g[0] == "WARNING"])
        got, _ = self.validate({"discontinuities": [{"kind": "whip", "frames": [70, 78], "property": "camera.*"}]})
        self.assertFalse([g for g in got if g[3].startswith("camera.") and g[0] != "INFO"])

    def test_smooth_motion_is_clean(self):
        got, _ = self.validate()
        self.assertFalse([g for g in got if g[3] and g[3].startswith("pan.") and g[0] != "INFO"])

    def test_spec_tracks_are_authoritative_and_compared(self):
        spec = {"tracks": {"pan.x": [[0, 0], [89, 200]]}}
        got, info = self.validate(spec)
        self.assertEqual(info["sources"], ["spec", "trace"])
        self.assertIn(("WARNING", "runtime_differs_from_spec"), [g[:2] for g in got])


if __name__ == "__main__":
    unittest.main()
