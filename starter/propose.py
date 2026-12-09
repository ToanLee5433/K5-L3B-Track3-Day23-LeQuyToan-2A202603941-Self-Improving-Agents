import json
from pathlib import Path, PurePosixPath
import re
import shutil

# Cho sẵn trong harness/proposals.py: schema Proposal, bộ đọc JSON nghiêm ngặt và
# hàm ghi diff cùng metadata. Nên đọc trước khi viết hai hàm bên dưới.
from harness.proposals import Proposal, parse_proposal, write_candidate_record

_SKILL_NAME_RE = re.compile(r"skills/[\w.-]+\.md", re.UNICODE)


def _mutable_config_map(config_dir: Path) -> dict[str, str]:
    config_dir = Path(config_dir)
    if not config_dir.is_dir():
        raise ValueError("Thư mục cấu hình không tồn tại")
    config: dict[str, str] = {}
    for item in sorted(config_dir.rglob("*")):
        if not item.is_file() or "__pycache__" in item.parts:
            continue
        rel = item.relative_to(config_dir).as_posix()
        parts = PurePosixPath(rel).parts
        if rel in {"system_prompt.md", "memory.jsonl"} or (
            len(parts) == 2 and parts[0] == "skills" and rel.endswith(".md")
        ):
            config[rel] = item.read_text(encoding="utf-8")
    return config


def build_reflection_prompt(clusters: list[dict], config_dir: Path, max_cards: int = 3) -> list[dict]:
    """Nhận các cụm dev và snapshot v0, trả messages chứa role và content.

    Message cuối có content là chuỗi JSON với 3 khóa split ("dev"), cards và
    config. Card lấy từ các cụm đầu danh sách theo đúng thứ tự nhận vào, tối
    đa min(3, max_cards) và không âm. Mỗi card có key, count (len task_ids) và
    events tóm tắt từ dev (chỉ giữ suite, passed, attempt, failed_tags).
    config ánh xạ đường dẫn tương đối (system_prompt.md, skills/*.md,
    memory.jsonl) sang nội dung của snapshot. Không gửi nội dung test hoặc
    metadata riêng của evaluator. Từ chối cụm ngoài dev
    bằng ValueError. Ví dụ 5 cụm dev với max_cards=9 cho tối đa 3 card.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    if type(max_cards) is not int or max_cards < 0:
        raise ValueError("max_cards phải là số nguyên không âm")
    if not isinstance(clusters, list):
        raise ValueError("clusters phải là danh sách")

    for cluster in clusters:
        if not isinstance(cluster, dict) or cluster.get("split") != "dev":
            raise ValueError("Proposer chỉ được nhận cụm thuộc split='dev'")
        for ev_item in cluster.get("evidence", []):
            if isinstance(ev_item, dict) and ev_item.get("split", "dev") != "dev":
                raise ValueError("Evidence trong cụm phải thuộc split='dev'")

    limit = min(3, max_cards)
    cards: list[dict] = []
    for cluster in clusters[:limit]:
        summary_events: list[dict] = []
        for ev_item in cluster.get("evidence", []):
            raw_ev = ev_item.get("event", {}) if isinstance(ev_item, dict) else {}
            if not isinstance(raw_ev, dict):
                continue
            summary_events.append(
                {
                    key: raw_ev[key]
                    for key in ("suite", "passed", "attempt", "failed_tags")
                    if key in raw_ev
                }
            )
        cards.append(
            {
                "key": str(cluster["key"]),
                "count": len(cluster.get("task_ids", [])),
                "events": summary_events,
            }
        )

    payload = {
        "split": "dev",
        "cards": cards,
        "config": _mutable_config_map(Path(config_dir)),
    }
    return [
        {
            "role": "system",
            "content": (
                "Analyze repeated dev failures and propose one targeted configuration change "
                "as a valid Proposal JSON object."
            ),
        },
        {
            "role": "user",
            "content": json.dumps(payload, ensure_ascii=False, sort_keys=True),
        },
    ]


def make_candidate(proposal: Proposal, base_dir: Path, out_dir: Path) -> Path:
    """Áp Proposal lên bản sao snapshot base_dir và trả đường dẫn out_dir.

    Tạo đúng 1 thay đổi cấu hình, rồi gọi write_candidate_record(out_dir,
    proposal, before, after) với nội dung trước và sau của target_file để ghi
    diff cạnh out_dir và results/candidate.json. edit_prompt và add_skill thay
    hoặc tạo cả tệp, add_memory nối vào cuối memory.jsonl. Không sửa
    state.json: checksum memory do bước release tính lại, sửa ở đây sẽ thành
    tệp đổi thứ hai và bị guard từ chối. Giữ nguyên các tệp khác. Từ chối ghi đè thư mục
    ứng viên, skill trùng và thay đổi rỗng bằng ValueError. Lỗi đọc hoặc ghi
    có thể gây OSError. Ví dụ nối 3 dòng memory chỉ đổi 1 tệp và sinh 1 diff.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    base_dir = Path(base_dir)
    out_dir = Path(out_dir)

    if not base_dir.is_dir():
        raise ValueError("Thư mục snapshot gốc không tồn tại")
    if out_dir.exists():
        raise ValueError("Thư mục ứng viên đã tồn tại, từ chối ghi đè")

    kind = proposal.change_type
    target_rel = proposal.target_file
    target_parts = PurePosixPath(target_rel).parts
    if not target_rel or ".." in target_parts or target_rel.startswith("/"):
        raise ValueError("Đường dẫn target_file không hợp lệ")

    if kind == "edit_prompt":
        if target_rel != "system_prompt.md":
            raise ValueError("edit_prompt chỉ được sửa system_prompt.md")
    elif kind == "add_skill":
        if len(target_parts) != 2 or not _SKILL_NAME_RE.fullmatch(target_rel):
            raise ValueError("add_skill chỉ được tạo skills/<tên>.md")
    elif kind == "add_memory":
        if target_rel != "memory.jsonl":
            raise ValueError("add_memory chỉ được nối vào memory.jsonl")
    else:
        raise ValueError(f"change_type không hợp lệ: {kind!r}")

    target_in_base = base_dir / target_rel
    if kind == "add_skill":
        if target_in_base.exists():
            raise ValueError(f"Skill đã tồn tại: {target_rel}")
        before = ""
        after = proposal.content
        if not after.strip():
            raise ValueError("Nội dung skill không được rỗng")
    elif kind == "edit_prompt":
        before = target_in_base.read_text(encoding="utf-8") if target_in_base.is_file() else ""
        after = proposal.content
        if not after.strip() or after.replace("\r\n", "\n") == before.replace("\r\n", "\n"):
            raise ValueError("Thay đổi prompt không được rỗng hoặc giống hệt bản gốc")
    else:
        before = target_in_base.read_text(encoding="utf-8") if target_in_base.is_file() else ""
        new_lines = [ln.strip() for ln in proposal.content.splitlines() if ln.strip()]
        if not (1 <= len(new_lines) <= 5):
            raise ValueError("add_memory phải nối từ 1 đến 5 dòng JSONL")
        normalized_lines: list[str] = []
        for ln in new_lines:
            obj = json.loads(ln)
            if not isinstance(obj, dict):
                raise ValueError("Mỗi dòng memory phải là một object JSON")
            normalized_lines.append(json.dumps(obj, ensure_ascii=False))
        prefix = before if (not before or before.endswith("\n")) else before + "\n"
        after = prefix + "\n".join(normalized_lines) + "\n"
        if after.replace("\r\n", "\n") == before.replace("\r\n", "\n"):
            raise ValueError("Thay đổi memory không được rỗng")

    shutil.copytree(base_dir, out_dir, ignore=shutil.ignore_patterns("__pycache__"))
    dest_file = out_dir / target_rel
    dest_file.parent.mkdir(parents=True, exist_ok=True)
    with dest_file.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(after)

    write_candidate_record(out_dir, proposal, before, after)
    return out_dir
