"""Project-owned analysis artifacts, with historical package reads."""
from pathlib import Path


def artifact_dir(legacy: str, default: str, section: str, project=None) -> str:
    if legacy != default:
        return legacy
    from fayaaeditor.projects.store import work_dir
    return str(work_dir(Path(project) if project is not None else Path.cwd()) / section)


def read_path(path: str, legacy: str) -> str:
    return path if Path(path).is_file() else legacy


def project_context(value):
    """Logical IDs are not project directories."""
    if not value or not Path(value).is_dir():
        return None
    path = Path(value).resolve()
    if (Path(value).is_absolute() or "/" in str(value) or str(value) in (".", "..")
            or (path / "project.json").is_file()
            or ((path / "index.html").is_file()
                and any((p / "project.json").is_file() for p in path.parents))):
        return value
    return None


def check_output(path, project):
    """Keep managed artifacts in output, without changing standalone --out paths."""
    from fayaaeditor.projects.store import work_dir
    context = Path(project).resolve()
    output = work_dir(context).resolve()
    target = Path(path).resolve()
    managed = (output.parent / "project.json").is_file()
    if managed and not target.is_relative_to(output):
        raise ValueError("analysis output must stay under %s" % output)
    if not managed and target.is_relative_to(context) and not target.is_relative_to(output):
        raise ValueError("analysis output inside a project must stay under its output directory")
    return str(target)
