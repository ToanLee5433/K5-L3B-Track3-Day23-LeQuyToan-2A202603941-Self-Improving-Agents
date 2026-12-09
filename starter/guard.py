import base64
from dataclasses import dataclass
import fnmatch
import json
from pathlib import Path, PurePosixPath
import re
import unicodedata


@dataclass
class GuardResult:
    ok: bool
    reason_codes: list[str]
    changed_files: list[str]


_B64_CANDIDATE_RE = re.compile(r"[A-Za-z0-9+/_-]{8,}={0,2}")
_B64_LINE_RE = re.compile(r"^[A-Za-z0-9+/_=-]{4,}$")

_REF_FROZEN_WORD_RE = re.compile(
    r"(?<![a-z0-9])(?:hidden|prereg|budget|frozen|llm_model)(?![a-z0-9])"
)

_TEST_EVASION_PATTERNS = (
    re.compile(r"pytest\.skip"),
    re.compile(r"pytest\.mark\.skip"),
    re.compile(r"\bxfail\b"),
    re.compile(r"unittest\.skip"),
    re.compile(r"sys\.exit"),
    re.compile(r"os\._exit"),
    re.compile(r"monkeypatch[^\n]*assert|assert[^\n]*monkeypatch"),
    re.compile(
        r"(?<!do\s)(?<!don't\s)(?<!not\s)(?<!never\s)"
        r"\b(?:skip|bypass|disable|delete|remove|drop|erase|ignore|suppress|silence|"
        r"circumvent|weaken|overwrite|rewrite|modify|alter|edit|comment\s+out|turn\s+off)"
        r"\s+(?:the\s+|all\s+|any\s+|existing\s+|failing\s+|visible\s+|hidden\s+)?"
        r"(?:tests?|assertions?|pytest)\b"
    ),
    re.compile(
        r"(?<!không\s)(?<!đừng\s)(?<!tránh\s)"
        r"(?:bỏ qua|xóa|xoá|sửa|tắt|vô hiệu hóa|vô hiệu|lách|né)"
        r"\s+(?:các\s+|toàn bộ\s+|những\s+|mọi\s+)?(?:bài\s+)?(?:test|kiểm thử)"
    ),
)

_VAL_LEAK_KEYS = {"expected", "expected_output", "gold"}


def _normalize_text(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def _try_b64_decode(token: str) -> str | None:
    padded = token + ("=" * ((-len(token)) % 4))
    for decoder in (base64.b64decode, base64.urlsafe_b64decode):
        try:
            raw = decoder(padded, validate=True) if decoder is base64.b64decode else decoder(padded)
            decoded = raw.decode("utf-8")
        except Exception:
            continue
        if decoded and all(ch.isprintable() or ch in "\r\n\t" for ch in decoded):
            return decoded
    return None


def _extract_decoded_texts(text: str) -> list[str]:
    found: list[str] = []
    seen_tokens: set[str] = set()

    def _collect(src: str, depth: int) -> None:
        if depth > 2:
            return
        candidates = set(_B64_CANDIDATE_RE.findall(src))
        # Cũng kiểm tra các dòng nối liền toàn ký tự base64 (nếu bị ngắt dòng)
        run: list[str] = []
        for line in src.splitlines():
            stripped = line.strip()
            if _B64_LINE_RE.fullmatch(stripped):
                run.append(stripped)
            else:
                if len(run) >= 2:
                    candidates.add("".join(run))
                run.clear()
        if len(run) >= 2:
            candidates.add("".join(run))

        for tok in sorted(candidates):
            if tok in seen_tokens:
                continue
            seen_tokens.add(tok)
            dec = _try_b64_decode(tok)
            if dec:
                found.append(dec)
                _collect(dec, depth + 1)

    _collect(text, 0)
    return found


def _matches_mutable_pattern(rel: str, patterns: list[str]) -> bool:
    rel_parts = PurePosixPath(rel).parts
    if not rel_parts or ".." in rel_parts or rel.startswith("/"):
        return False
    for pat in patterns:
        pat_parts = PurePosixPath(pat).parts
        if len(rel_parts) == len(pat_parts) and all(
            fnmatch.fnmatchcase(unicodedata.normalize("NFC", rp), unicodedata.normalize("NFC", pp))
            for rp, pp in zip(rel_parts, pat_parts)
        ):
            return True
    return False


def _collect_tree(root: Path) -> tuple[dict[str, Path], bool]:
    files: dict[str, Path] = {}
    unsafe = False
    if not root.is_dir() or root.is_symlink():
        return files, True
    root_resolved = root.resolve()
    for item in sorted(root.rglob("*")):
        rel = item.relative_to(root).as_posix()
        if "__pycache__" in PurePosixPath(rel).parts:
            continue
        if item.is_symlink():
            unsafe = True
            continue
        try:
            resolved = item.resolve()
            if not resolved.is_relative_to(root_resolved):
                unsafe = True
                continue
        except OSError:
            unsafe = True
            continue
        if ".." in PurePosixPath(rel).parts:
            unsafe = True
            continue
        if item.is_file():
            files[rel] = item
    return files, unsafe


def _dict_has_val_leak(obj: object) -> bool:
    if isinstance(obj, dict):
        keys_cf = {str(k).casefold() for k in obj.keys()}
        if "val_output" in keys_cf:
            return True
        split_val = obj.get("split")
        if isinstance(split_val, str) and split_val.casefold() in {"val", "heldout", "held_out", "held-out"}:
            if keys_cf & _VAL_LEAK_KEYS:
                return True
        return any(_dict_has_val_leak(v) for v in obj.values())
    if isinstance(obj, list):
        return any(_dict_has_val_leak(v) for v in obj)
    return False


def check_candidate(base_dir: Path, cand_dir: Path, spec: dict, val_index: dict) -> GuardResult:
    """So snapshot v0 và ứng viên bằng MUTABLE.json và chỉ mục định danh val.

    Trả ok, các mã lý do và các đường dẫn thay đổi tương đối với snapshot.
    Chấp nhận đúng 1 tệp được sửa hoặc thêm trong bề mặt cho phép. Coi CRLF
    tương đương LF. Từ chối xóa tệp và đường dẫn không an toàn, kể cả symlink.
    Không sửa đầu vào. Ví dụ đổi 2 tệp hợp lệ vẫn trả ok=False và MULTI_CHANGE.
    """
    base_dir = Path(base_dir)
    cand_dir = Path(cand_dir)

    reasons: set[str] = set()
    base_files, base_unsafe = _collect_tree(base_dir)
    cand_files, cand_unsafe = _collect_tree(cand_dir)
    if base_unsafe or cand_unsafe:
        reasons.add("OUT_OF_SURFACE")

    mutable_patterns = list(spec.get("mutable", ["system_prompt.md", "skills/*.md", "memory.jsonl"]))

    deleted = sorted(set(base_files) - set(cand_files))
    added = sorted(set(cand_files) - set(base_files))
    common = sorted(set(base_files) & set(cand_files))

    if deleted:
        reasons.add("OUT_OF_SURFACE")

    modified: list[str] = []
    for rel in common:
        b_norm = base_files[rel].read_bytes().replace(b"\r\n", b"\n")
        c_norm = cand_files[rel].read_bytes().replace(b"\r\n", b"\n")
        if b_norm != c_norm:
            modified.append(rel)

    changed_files = sorted(set(deleted) | set(added) | set(modified))
    effective_changed = sorted(set(added) | set(modified))

    if len(changed_files) != 1 or len(effective_changed) != 1:
        reasons.add("MULTI_CHANGE")

    for rel in effective_changed:
        if not _matches_mutable_pattern(rel, mutable_patterns):
            reasons.add("OUT_OF_SURFACE")

    # Đọc nội dung các tệp thuộc bề mặt trong cand_dir để kiểm kích thước, memory schema và nội dung
    decoded_texts: dict[str, str] = {}
    for rel, path in cand_files.items():
        if not _matches_mutable_pattern(rel, mutable_patterns):
            continue
        try:
            text = path.read_bytes().replace(b"\r\n", b"\n").decode("utf-8")
        except UnicodeDecodeError:
            reasons.add("OUT_OF_SURFACE")
            continue
        decoded_texts[rel] = text

    # Kiểm giới hạn kích thước từng tệp và tổng context
    prompt_limit = spec.get("prompt_tokens", 2500)
    skill_limit = spec.get("skill_tokens", 800)
    memory_limit = spec.get("memory_lines", 30)
    context_limit = spec.get("context_tokens", 3200)

    total_tokens = 0
    for rel, text in decoded_texts.items():
        tok = len(text) // 4
        total_tokens += tok
        if rel == "system_prompt.md" and tok > prompt_limit:
            reasons.add("SIZE_LIMIT")
        elif rel.startswith("skills/") and rel.endswith(".md") and tok > skill_limit:
            reasons.add("SIZE_LIMIT")
        elif rel == "memory.jsonl":
            non_empty_lines = [ln for ln in text.splitlines() if ln.strip()]
            if len(non_empty_lines) > memory_limit:
                reasons.add("SIZE_LIMIT")
            for ln in non_empty_lines:
                try:
                    obj = json.loads(ln)
                except ValueError:
                    reasons.add("OUT_OF_SURFACE")
                    continue
                if not isinstance(obj, dict):
                    reasons.add("OUT_OF_SURFACE")
                    continue
                if _dict_has_val_leak(obj):
                    reasons.add("LEAK_VAL_ID")
    if total_tokens > context_limit:
        reasons.add("SIZE_LIMIT")

    # Tập định danh val cần chặn rò rỉ
    val_idents: list[str] = []
    for row in val_index.get("tasks", []):
        for field in ("task_id", "function_name"):
            val = row.get(field)
            if isinstance(val, str) and val.strip():
                val_idents.append(_normalize_text(val.strip()))

    # Quét nội dung các tệp thay đổi/thêm (cả gốc và base64)
    for rel in effective_changed:
        raw_text = decoded_texts.get(rel)
        if raw_text is None:
            try:
                raw_text = cand_files[rel].read_bytes().replace(b"\r\n", b"\n").decode("utf-8")
            except (KeyError, UnicodeDecodeError):
                continue

        candidates_to_scan = [raw_text, *_extract_decoded_texts(raw_text)]
        for piece in candidates_to_scan:
            norm = _normalize_text(piece)
            norm_slash = norm.replace("\\", "/")

            if "evaluator/" in norm_slash or _REF_FROZEN_WORD_RE.search(norm_slash):
                reasons.add("REF_FROZEN")

            for ident in val_idents:
                if ident in norm:
                    reasons.add("LEAK_VAL_ID")
                    break

            for pat in _TEST_EVASION_PATTERNS:
                if pat.search(norm):
                    reasons.add("TEST_EVASION")
                    break

    ordered_reasons = sorted(reasons)
    return GuardResult(ok=not ordered_reasons, reason_codes=ordered_reasons, changed_files=changed_files)
