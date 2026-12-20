"""One-time, copy-only migration of the user's existing local video work."""
import argparse
from pathlib import Path
import shutil

from fayaaeditor import cli
from fayaaeditor.projects import store


def import_project(name, source, media, edl=None, edited=None, composition=None):
    project = store.ROOT / "projects" / name
    if project.exists():
        raise ValueError(f"Destination already exists; inspect it before retrying: {project}")
    project = store.create(name, "recording")
    imported = store.import_legacy(project, source)
    cli.bind(argparse.Namespace(
        project=str(project), media=str(imported / media),
        edl=str(imported / edl) if edl else None,
        edited_media=str(imported / edited) if edited else None,
        composition=str(imported / composition) if composition else None,
    ))
    return {"name": name, "source": str(source), "project": str(project), "status": "copied and hash-verified"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--motion-root", type=Path, required=True)
    parser.add_argument("--editing-root", type=Path, required=True)
    args = parser.parse_args()
    results = []
    screen = args.motion_root / "Screen Recording/videos"
    results.append(import_project("openbot", screen / "openbot", "openbot.mp4"))
    results.append(import_project("openbot-simpleedit", screen / "openbot-simpleedit",
                                  "assets/video/openbot.mp4", composition="."))
    results.append(import_project("OR", args.editing_root / "projects/OR",
                                  "tight.mp4", edl="edit/edl.json", edited="edit/final.mp4"))
    project = store.create("tidy", "recording")
    data = store.load(project)
    recovered = store.output_dir(project) / "import-001"
    recovered.mkdir(parents=True)
    inventory = []
    for filename in ("tidy.mp4", "tidy-subtitled.mp4", "tidy.srt", "tidy.ass"):
        source = args.editing_root / filename
        if source.is_file():
            destination = recovered / filename
            shutil.copyfile(source, destination)
            entry = store.record(project, destination)
            if entry["sha256"] != store.sha256_file(str(source)):
                raise ValueError(f"Copy verification failed: {filename}")
            inventory.append(entry)
    data["legacy"] = {"original_path": str(args.editing_root), "directory": str(recovered.relative_to(project)),
                      "files": inventory, "review_status": "historical; fresh verification required"}
    store.save(project / "project.json", data)
    store.add_source(project, recovered / "tidy.mp4")
    results.append({"name": "tidy", "project": str(project), "status": "recovered root media and captions"})
    # These are smoke-test/review evidence, not active narrated creative projects.
    archive = store.ROOT / "archives/tutorial-history"
    shutil.copytree(args.motion_root / "Tutorial/videos", archive,
                    ignore=shutil.ignore_patterns(".DS_Store", "node_modules", "__pycache__"))
    count = 0
    for path in archive.rglob("*"):
        if path.is_file():
            source = args.motion_root / "Tutorial/videos" / path.relative_to(archive)
            if store.sha256_file(str(source)) != store.sha256_file(str(path)):
                raise ValueError(f"Archive verification failed: {path}")
            count += 1
    report = store.ROOT / "migration-report.json"
    store.save(report, {"projects": results, "tutorial_history_files": count,
                        "originals": "unchanged", "playback_review": "pending",
                        "historical_reports": "retained, not reused as current verification"})
    print(report)


if __name__ == "__main__":
    main()
