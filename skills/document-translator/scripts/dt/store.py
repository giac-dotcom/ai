"""Files of the work folder: atomic writes, JSON, states (§4.2–§4.5)."""

import hashlib
import json
import os
import tempfile
from pathlib import Path

from .output import Stop


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_bytes_atomic(path: Path, data: bytes):
    """Write to a temporary file in the same folder, then rename (§4.5)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


def write_text_atomic(path: Path, text: str):
    write_bytes_atomic(path, text.encode("utf-8"))


def dump_json(data) -> str:
    """Byte-stable JSON: sorted keys, fixed indentation, trailing newline."""
    return json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def write_json(path: Path, data):
    write_text_atomic(path, dump_json(data))


def read_json(path: Path, default=None):
    path = Path(path)
    if not path.exists():
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class WorkFolder:
    """WF = CACHE/<fingerprint>/ (§4.2)."""

    def __init__(self, path):
        self.path = Path(path).resolve()

    # files of the root
    @property
    def state_path(self):
        return self.path / "state.json"

    @property
    def work_html(self):
        return self.path / "work.html"

    @property
    def media(self):
        return self.path / "media"

    @property
    def split_json(self):
        return self.path / "split.json"

    @property
    def id_map(self):
        return self.path / "id-map.json"

    @property
    def chapters(self):
        return self.path / "chapters"

    def chapter(self, cid):
        return self.chapters / f"{cid}.html"

    @property
    def lock(self):
        """Lock of the root: extraction and confirmation 1 (§4.6)."""
        return self.path / "lock"

    def variant(self, vid):
        return Variant(self, vid)

    def variants(self):
        base = self.path / "variants"
        if not base.is_dir():
            return []
        return [self.variant(p.name) for p in sorted(base.iterdir())
                if (p / "state.json").exists()]

    def load_state(self):
        state = read_json(self.state_path)
        if state is None:
            raise Stop(f"no work folder state in {self.path}",
                       "run status --source F with the source document, then follow its next: line")
        return state

    def save_state(self, state):
        write_json(self.state_path, state)


class Variant:
    """VAR = WF/variants/<variant id>/ (§4.2)."""

    def __init__(self, wf: WorkFolder, vid: str):
        self.wf = wf
        self.id = vid
        self.path = wf.path / "variants" / vid

    @property
    def state_path(self):
        return self.path / "state.json"

    @property
    def processed(self):
        return self.path / "processed"

    def processed_html(self, cid):
        return self.processed / f"{cid}.html"

    def notes(self, cid):
        return self.processed / f"{cid}.notes.json"

    def report(self, cid):
        return self.processed / f"{cid}.report.json"

    def report_prev(self, cid):
        """Report of the failure before a redistribution (§4.5)."""
        return self.processed / f"{cid}.report.prev.json"

    @property
    def lock(self):
        """Lock of the variant: the execution (§4.6)."""
        return self.path / "lock"

    @property
    def candidates(self):
        return self.path / "candidates.json"

    @property
    def lexicon_draft(self):
        return self.path / "lexicon.draft.json"

    @property
    def lexicon(self):
        return self.path / "lexicon.json"

    @property
    def lexicon_excluded(self):
        return self.path / "lexicon-excluded.json"

    @property
    def strings_draft(self):
        return self.path / "strings.draft.json"

    @property
    def strings(self):
        return self.path / "strings.json"

    @property
    def harmonize_backup(self):
        return self.path / "harmonize-backup"

    @property
    def assembled(self):
        return self.path / "assembled.html"

    @property
    def quality_report(self):
        return self.path / "quality-report.md"

    def exists(self):
        return self.state_path.exists()

    def load_state(self):
        state = read_json(self.state_path)
        if state is None:
            raise Stop(f"variant {self.id} does not exist in {self.wf.path}",
                       f"run status --source F and follow its next: line")
        return state

    def save_state(self, state):
        write_json(self.state_path, state)

    def chapter_done(self, cid):
        """A chapter is done when its HTML exists and its report says ok without defects (§4.5)."""
        if not self.processed_html(cid).exists():
            return False
        report = read_json(self.report(cid))
        if not isinstance(report, dict):
            return False
        checks = report.get("checks") or {}
        return report.get("status") == "ok" and checks.get("outcome") != "defects"


def folder_size(path: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += (Path(root) / name).stat().st_size
            except OSError:
                pass
    return total


def human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"
