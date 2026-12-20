"""Native motion authoring entry point; rendering stays in production."""

from fayaaeditor.rendering import native


def _run(args):
    try:
        project = native.faceless.authoring_destination(args.project)
        native.initialize(args.project, args.audio, args.images,
                          format=args.format, transcript=args.transcript)
        print("Created neutral native authoring starter in %s. NOT production ready. "
              "Author scenes and timings in index.html; references are not slides. "
              "No automatic generation or rebuild command." % project)
        return 0
    except (OSError, ValueError) as exc:
        print("ERROR: %s" % exc)
        return 1


def register_subcommands(sub):
    parser = sub.add_parser("faceless-init", help="start native portrait authoring from supplied narration")
    parser.add_argument("project")
    parser.add_argument("--audio", required=True)
    parser.add_argument("--images", nargs="+", default=[], help="optional visual references, never slideshow frames")
    parser.add_argument("--format", choices=("portrait",), default="portrait")
    parser.add_argument("--transcript", help="optional transcript copied unchanged for manual authoring")
    parser.set_defaults(func=_run)
