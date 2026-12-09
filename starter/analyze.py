from dataclasses import dataclass
import json
from pathlib import Path


class SplitError(ValueError):
    pass


@dataclass
class Cluster:
    key: str
    task_ids: list[str]
    evidence: list[dict]
    hypothesis: str = ""
    split: str = "dev"


def load_dev_trace(path: str) -> list[dict]:
    """Đọc tệp UTF-8 JSONL tại path, trả danh sách object theo thứ tự tệp.

    Bỏ dòng trắng, tệp rỗng cho danh sách rỗng. Một dòng thiếu split hoặc
    có split khác dev làm hỏng cả lượt đọc và gây SplitError. Tệp thiếu gây
    OSError, JSON lỗi gây ValueError. Ví dụ 2 dòng dev và 1 dòng trắng cho 2 row.

    Xem docs/GUIDE.md § CP1, docs/CONTRACTS.md § Tác vụ và trace.
    """
    text = Path(path).read_text(encoding="utf-8")
    rows: list[dict] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        obj = json.loads(line)
        if not isinstance(obj, dict):
            raise ValueError("Mỗi dòng trace phải là một object JSON")
        if obj.get("split") != "dev":
            raise SplitError("Trace chỉ được phép chứa dữ liệu split='dev'")
        rows.append(obj)
    return rows


def cluster_failures(rows: list[dict], min_size: int = 3) -> list[Cluster]:
    """Nhận trace dev và kích thước cụm tối thiểu, trả các Cluster tất định.

    Cụm dùng khóa family:tag đầu tiên, chỉ gồm tác vụ trượt, tính task_id
    duy nhất. Evidence lưu tối thiểu 2 event test_result thật dưới dạng
    {task_id, split, event}. hypothesis ban đầu rỗng. Loại cụm nhỏ hoặc
    thiếu evidence. Từ chối split khác dev bằng SplitError và min_size < 1
    bằng ValueError. Ví dụ 3 tác vụ cùng họ và tag đủ evidence tạo 1 cụm
    với min_size=3, còn 2 tác vụ tạo 0 cụm.

    Xem docs/GUIDE.md § CP1, docs/CONTRACTS.md § Hàm học viên.
    """
    if type(min_size) is not int or min_size < 1:
        raise ValueError("min_size phải là số nguyên >= 1")
    if not isinstance(rows, list):
        raise ValueError("rows phải là danh sách")

    for row in rows:
        if not isinstance(row, dict) or row.get("split") != "dev":
            raise SplitError("Mọi dòng trace đầu vào đều phải thuộc split='dev'")

    grouped_tasks: dict[str, dict[str, list[dict]]] = {}
    for row in rows:
        if row.get("passed"):
            continue
        family = row.get("family")
        task_id = row.get("task_id")
        if not isinstance(family, str) or not family or not isinstance(task_id, str) or not task_id:
            continue

        tags = row.get("failed_tags") or []
        events = row.get("events") or []
        first_tag = tags[0] if isinstance(tags, list) and tags else None
        if not first_tag:
            for ev in events:
                if isinstance(ev, dict) and ev.get("type") == "test_result" and ev.get("failed_tags"):
                    first_tag = ev["failed_tags"][0]
                    break
        if not isinstance(first_tag, str) or not first_tag:
            continue

        key = f"{family}:{first_tag}"
        task_map = grouped_tasks.setdefault(key, {})
        ev_list = task_map.setdefault(task_id, [])
        for ev in events:
            if isinstance(ev, dict) and ev.get("type") == "test_result":
                ev_list.append(dict(ev))

    clusters: list[Cluster] = []
    for key in sorted(grouped_tasks.keys()):
        task_map = grouped_tasks[key]
        task_ids = sorted(task_map.keys())
        if len(task_ids) < min_size:
            continue
        evidence: list[dict] = []
        for task_id in task_ids:
            # Ưu tiên event thất bại trước, sau đó giữ tối đa event test_result thật theo thứ tự xác định.
            task_events = task_map[task_id]
            ordered = sorted(task_events, key=lambda e: (bool(e.get("passed", True)), str(e.get("suite", ""))))
            for ev in ordered:
                evidence.append({"task_id": task_id, "split": "dev", "event": ev})
        if len(evidence) < 2:
            continue
        clusters.append(Cluster(key=key, task_ids=task_ids, evidence=evidence, hypothesis="", split="dev"))

    clusters.sort(key=lambda c: (-len(c.task_ids), c.key))
    return clusters
