"""Small, file-backed project records. Media and editor saves stay authoritative."""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

from fayaaeditor.rendering.artifacts import sha256_file

ROOT = Path(__file__).resolve().parents[3]
MEDIA = {".mp4", ".mov", ".mkv", ".webm", ".wav", ".mp3", ".m4a", ".aac", ".flac"}
WORKFLOWS = ("recording", "kinetic-typography", "kdenlive")


def save(path: Path, value: dict) -> None:
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     prefix=".state-", delete=False) as handle:
        temporary = Path(handle.name)
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def create(name: str, workflow: str, workspace: Path = ROOT) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", name):
        raise ValueError("Project name must use letters, numbers, hyphens or underscores")
    if workflow not in WORKFLOWS:
        raise ValueError(f"Workflow must be one of: {', '.join(WORKFLOWS)}")
    project = (workspace / "projects" / name).resolve()
    project.mkdir(parents=True, exist_ok=False)
    for folder in ("source", "output", ".tiktok"):
        (project / folder).mkdir(parents=True, exist_ok=True)
    (project / "AGENTS.md").write_text(
        "# Video authoring\n\n"
        "- Never include generic on-screen labels such as \"رسم توضيحي\" or \"مثال\".\n"
        "- Always include genuine, subject-specific examples; avoid generic or AI-sounding statements.\n"
        "- Any on-screen text must convey actual video content.\n"
        "- Kinetic Typography is explicitly text-led: animated words and phrases drive the storytelling, "
        "synchronized to voiceover; graphics support the text.\n"
        "- For TikTok edits, follow the safe-zone bounds and preview check in the workspace's "
        "docs/EDITING.md#tiktok-safe-zone.\n",
        encoding="utf-8",
    )
    save(project / "project.json", {
        "schema_version": 2, "layout": "simple", "name": name, "workflow": workflow, "brand": "neutral",
        "revision": "r001", "sources": [], "stages": {},
        "settings": {"loudness_lufs": -12, "silence_cuts": True},
    })
    return project


def resolve(value: str | Path, workspace: Path = ROOT) -> Path:
    candidate = Path(value).expanduser()
    if not (candidate / "project.json").is_file():
        candidate = workspace / "projects" / candidate
    candidate = candidate.resolve()
    load(candidate)
    return candidate


def load(project: Path) -> dict:
    data = json.loads((project / "project.json").read_text())
    if data.get("schema_version") not in (1, 2) or data.get("workflow") not in (*WORKFLOWS, "tutorial"):
        raise ValueError("Unsupported project manifest")
    if not re.fullmatch(r"r[0-9]+", data.get("revision", "")):
        raise ValueError("Invalid project revision")
    return data


def source_dir(project: Path, data: dict) -> Path:
    return project / ("source" if data["schema_version"] == 2 else "sources")


def intake_dir(project: Path, data: dict) -> Path:
    return source_dir(project, data) if data["schema_version"] == 2 else project / "record"


def revision_dir(project: Path, data: dict) -> Path:
    root = project / ".tiktok" if data["schema_version"] == 2 else project
    return root / "revisions" / data["revision"]


def edit_dir(project: Path, data: dict) -> Path:
    return output_dir(project) / "edit"


def output_dir(path: Path) -> Path:
    """Find the owning managed project's outputs, or use a standalone path's output."""
    path = path.resolve()
    owner = next((parent for parent in (path, *path.parents)
                  if (parent / "project.json").is_file()), path)
    return owner / "output"


def work_dir(path: Path) -> Path:
    """Keep new-project processing private without changing existing saved layouts."""
    output = output_dir(path)
    manifest = output.parent / "project.json"
    if manifest.is_file():
        data = json.loads(manifest.read_text())
        if data.get("schema_version") == 2 and data.get("layout") == "simple":
            return output.parent / ".tiktok"
    return output


def saved_edit(project: Path, data: dict, filename: str) -> Path:
    """Reuse a saved file in place; missing files belong in the output editing area."""
    canonical = edit_dir(project, data) / filename
    legacy = (project / "edit" if data["schema_version"] == 2
              else revision_dir(project, data) / "edit") / filename
    return canonical if canonical.exists() or not legacy.exists() else legacy


def next_output_dir(project: Path, stage: str) -> Path:
    """Choose an unused output attempt; callers create it while holding the project lock."""
    if not re.fullmatch(r"[a-z][a-z0-9-]*", stage):
        raise ValueError("Invalid output stage")
    root = work_dir(project)
    if root != output_dir(project):
        motion = output_dir(project) / "motion"
        if stage == "motion" and not motion.exists() and not motion.is_symlink():
            return motion
        root = root / "attempts"
    root.mkdir(parents=True, exist_ok=True)
    index = 1
    while (root / f"{stage}-{index:03}").exists() or (root / f"{stage}-{index:03}").is_symlink():
        index += 1
    return root / f"{stage}-{index:03}"


def local(project: Path, relative: str) -> Path:
    path = (project / relative).resolve()
    if not path.is_relative_to(project.resolve()):
        raise ValueError("Project asset escapes the project directory")
    return path


def record(project: Path, path: Path) -> dict:
    path = path.resolve()
    if not path.is_file() or not path.is_relative_to(project.resolve()):
        raise ValueError("Project records require a local regular file")
    return {"path": str(path.relative_to(project.resolve())), "sha256": sha256_file(str(path))}


def intact(project: Path, item: dict, *, hashes: dict | None = None) -> bool:
    try:
        path = local(project, item["path"])
        if not path.is_file():
            return False
        if hashes is None:
            return sha256_file(str(path)) == item["sha256"]
        if path not in hashes:
            hashes[path] = sha256_file(str(path))
        return hashes[path] == item["sha256"]
    except (ValueError, OSError, KeyError):
        return False


@contextmanager
def locked(project: Path):
    lock = project / ".tiktok/lock" if load(project)["schema_version"] == 2 else project / ".tiktok.lock"
    try:
        descriptor = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise ValueError(f"Project is busy: {lock}. Inspect the running job before removing a stale lock.") from None
    try:
        os.write(descriptor, str(os.getpid()).encode())
        os.close(descriptor)
        yield
    finally:
        lock.unlink()


def adopt_source(project: Path, source: Path, data: dict) -> Path:
    """Copy verified source bytes and update an in-memory manifest under the caller's lock."""
    source = source.expanduser().resolve(strict=True)
    if not source.is_file() or source.suffix.lower() not in MEDIA:
        raise ValueError("Choose a supported video or narration file")
    destination = source_dir(project, data) / source.name
    digest = sha256_file(str(source))
    if destination.exists():
        if sha256_file(str(destination)) != digest:
            raise ValueError(f"A different source already uses {source.name}")
    else:
        with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".import-", delete=False) as handle:
            temporary = Path(handle.name)
        try:
            shutil.copyfile(source, temporary)
            if sha256_file(str(temporary)) != digest:
                raise ValueError("Source changed during import; retry with a stable file")
            os.link(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)
    entry = record(project, destination)
    entry["original_path"] = str(source)
    if not any(item["path"] == entry["path"] for item in data["sources"]):
        data["sources"].append(entry)
    data["selected_source"] = entry["path"]
    return destination


def add_source(project: Path, source: Path) -> Path:
    with locked(project):
        data = load(project)
        destination = adopt_source(project, source, data)
        save(project / "project.json", data)
    return destination


def composition_inputs(directory: Path) -> list[Path]:
    return [path for path in directory.rglob("*") if path.is_file()
            and not set(path.relative_to(directory).parts) & {"output", ".tiktok", "renders", "production", "node_modules", ".git"}]


def stage_valid(project: Path, data: dict, name: str, visiting=None, *, hashes: dict | None = None) -> bool:
    visiting = set() if visiting is None else visiting
    if name in visiting:
        return False
    stage = data["stages"].get(name)
    if not stage or stage.get("status") != "complete":
        return False
    if stage.get("source") != data.get("selected_source"):
        return False
    if name == "render" and stage.get("composition") != data.get("composition"):
        return False
    if name == "render" and data.get("composition"):
        try:
            directory = local(project, data["composition"])
            recorded_inputs = {local(project, item["path"]) for item in stage["inputs"]}
            if any(path.resolve() not in recorded_inputs for path in composition_inputs(directory)):
                return False
        except (ValueError, OSError, KeyError):
            return False
    order = ["audio", "edit", "render", "subtitles", "export"]
    position = order.index(name) if name in order else 2
    predecessor = next((key for key in reversed(order[:position]) if key in data["stages"]), None)
    recorded = next(iter(stage.get("dependencies", {})), None)
    if predecessor != recorded:
        return False
    visiting = visiting | {name}
    for dependency, attempt in stage.get("dependencies", {}).items():
        current = data["stages"].get(dependency, {})
        if current.get("attempt") != attempt or not stage_valid(project, data, dependency, visiting, hashes=hashes):
            return False
    return all(intact(project, item, hashes=hashes) for item in stage["inputs"] + stage["outputs"])


def selected_media(project: Path, data: dict, before: str = "export") -> tuple[Path, str | None]:
    stages = ["audio", "edit", "render", "subtitles", "export"]
    for name in reversed(stages[:stages.index(before)] if before in stages else stages):
        if stage_valid(project, data, name):
            return local(project, data["stages"][name]["media"]), name
        if name in data["stages"]:
            raise ValueError(f"The {name} stage is failed or outdated; rerun it before continuing")
    selected = data.get("selected_source")
    if not selected:
        raise ValueError(f"Place footage or narration in {intake_dir(project, data)}, then run tiktok bind {project.name} FILE")
    source = next(item for item in data["sources"] if item["path"] == selected)
    if not intact(project, source):
        raise ValueError("Original source changed; import it as a new source rather than reusing its old timeline")
    return local(project, selected), None


def begin(project: Path, data: dict, stage: str, inputs: list[Path], dependencies=(), persist=True) -> Path:
    attempt = next_output_dir(project, stage)
    attempt.mkdir()
    previous = data["stages"].get(stage)
    if previous:
        data.setdefault("history", []).append({"stage": stage, **previous})
    data["stages"][stage] = {
        "status": "running", "attempt": str(attempt.relative_to(project)),
        "source": data.get("selected_source"),
        "inputs": [record(project, path) for path in inputs], "outputs": [],
        "dependencies": {name: data["stages"][name]["attempt"] for name in dependencies if name},
    }
    if stage == "render":
        data["stages"][stage]["composition"] = data.get("composition")
    if persist:
        save(project / "project.json", data)
    return attempt


def finish(project: Path, data: dict, stage: str, outputs: list[Path], media: Path | None = None, persist=True) -> None:
    current = data["stages"][stage]
    if not all(intact(project, item) for item in current["inputs"]):
        raise ValueError("Stage inputs changed while processing; output has not been accepted")
    current["outputs"] = [record(project, path) for path in outputs]
    current["status"] = "complete"
    if media:
        current["media"] = str(media.relative_to(project))
    if persist:
        save(project / "project.json", data)


def fail(project: Path, data: dict, stage: str, message: str) -> None:
    if stage in data["stages"]:
        data["stages"][stage].update(status="failed", error=message)
        save(project / "project.json", data)


def import_legacy(project: Path, source: Path) -> Path:
    """Copy complete editing work, including ignored files, without rewriting saves."""
    source = source.expanduser().resolve(strict=True)
    if not source.is_dir() or project.resolve().is_relative_to(source):
        raise ValueError("Legacy import needs an independent project directory")
    with locked(project):
        data = load(project)
        if data.get("legacy") or (revision_dir(project, data) / "imported").exists():
            raise ValueError("This revision already contains an imported project")
        destination = next_output_dir(project, "import")
        # Resolve media symlinks by copying their bytes; refuse credential/dependency trees.
        def ignore(folder, names):
            return [name for name in names if name in {
                ".git", ".venv", "node_modules", "__pycache__", ".DS_Store", ".ssh", "secrets"
            } or name == ".env" or name.startswith(".env.")]
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(source, destination, symlinks=False, ignore=ignore)
        inventory = []
        for path in sorted(destination.rglob("*")):
            if path.is_file():
                original = source / path.relative_to(destination)
                item = record(project, path)
                if sha256_file(str(original)) != item["sha256"]:
                    raise ValueError(f"Import verification failed: {path.name}")
                inventory.append(item)
        data["legacy"] = {"original_path": str(source), "directory": str(destination.relative_to(project)),
                          "files": inventory, "review_status": "historical; fresh verification required"}
        compositions = list(destination.rglob("index.html"))
        root_composition = destination / "index.html"
        if root_composition.is_file():
            data["composition"] = str(root_composition.parent.relative_to(project))
        elif len(compositions) == 1:
            data["composition"] = str(compositions[0].parent.relative_to(project))
        save(project / "project.json", data)
    return destination
