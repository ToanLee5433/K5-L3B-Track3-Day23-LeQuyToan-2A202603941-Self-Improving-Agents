from pathlib import Path
import shutil
import tempfile

# Giữ nguyên tên smoke ở mức module: test thay hàm này bằng bản giả.
# Cho sẵn thêm: harness.registry_ops.snapshot(registry_dir, version) kiểm schema
# state, checksum memory và manifest <version>.sha256.json; harness.contracts có
# file_hash, tree_hash, write_json, atomic_text; tools.lock có verify.
from harness.contracts import atomic_text, file_hash, read_json, tree_hash, write_json
from harness.registry_ops import ReleaseBlocked, smoke, smoke_label, snapshot
from tools import lock as lock_tools, prereg as prereg_tools


def release(version: str, gate_report: Path, lock: Path, approve: bool) -> dict:
    """Nhận phiên bản v1, đường dẫn biên bản gate, lock và phê duyệt tường minh."""
    if approve is not True or version != "v1":
        raise ReleaseBlocked("Cần phê duyệt tường minh (approve=True) và đúng phiên bản 'v1'")

    gate_report = Path(gate_report)
    lock = Path(lock)
    try:
        gate = read_json(gate_report)
        workspace = lock.resolve().parent.parent
        locked = lock_tools.verify(workspace, lock)
        thresholds = prereg_tools.verify(workspace)
        lock_hash = file_hash(lock)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ReleaseBlocked(f"Không xác minh được khóa hoặc biên bản gate: {exc}") from exc

    if gate.get("decision") != "ACCEPT" or gate.get("exit_code") != 0:
        raise ReleaseBlocked("Gate chưa ACCEPT, không được phép phát hành v1")
    if (
        gate.get("lock_hash") != lock_hash
        or gate.get("cand_hash") != locked.get("cand_hash")
        or gate.get("prereg_hash") != locked.get("prereg_hash")
    ):
        raise ReleaseBlocked("Biên bản gate không khớp hash đã khóa")

    cand_src = lock_tools.candidate_path(workspace, locked["candidate"])
    if not cand_src.is_dir():
        raise ReleaseBlocked("Thiếu thư mục ứng viên trong workspace")

    registry_dir = workspace / "versions"
    required_smoke = thresholds.get("smoke_required", 3)

    with tempfile.TemporaryDirectory(dir=workspace) as tmp_root:
        staged = Path(tmp_root) / "v1"
        shutil.copytree(cand_src, staged, ignore=shutil.ignore_patterns("__pycache__"))
        try:
            state = read_json(staged / "state.json")
            if state.get("state_schema") != 1 or state.get("trace_schema") != 1:
                raise ReleaseBlocked("Schema state của ứng viên không tương thích")
            state["memory_sha256"] = file_hash(staged / "memory.jsonl")
            write_json(staged / "state.json", state)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            if isinstance(exc, ReleaseBlocked):
                raise
            raise ReleaseBlocked(f"Không cập nhật được state ứng viên: {exc}") from exc

        smoke_res = smoke(staged, workspace)
        if smoke_res.get("passed") != required_smoke or smoke_res.get("total") != required_smoke:
            raise ReleaseBlocked(f"Smoke không đạt {required_smoke}/{required_smoke}")

        snap_hash = tree_hash(staged)
        dest = registry_dir / "v1"
        manifest_path = registry_dir / "v1.sha256.json"
        if dest.exists():
            if tree_hash(dest) != snap_hash:
                raise ReleaseBlocked("versions/v1 đã tồn tại với nội dung khác")
        else:
            shutil.copytree(staged, dest)
        write_json(manifest_path, {"snapshot_hash": snap_hash})
        atomic_text(registry_dir / "ACTIVE", "v1\n")

    return {
        "active": "v1",
        "smoke": smoke_label(smoke_res),
        "snapshot_hash": snap_hash,
    }


def rollback(to: str, registry_dir: Path) -> dict:
    """Nhận phiên bản đích và thư mục registry, trả biên bản khôi phục."""
    registry_dir = Path(registry_dir)
    path, state = snapshot(registry_dir, to)
    smoke_res = smoke(path)
    if smoke_res.get("passed") != 3 or smoke_res.get("total") != 3:
        raise ReleaseBlocked("Smoke bản đích khi rollback không đạt 3/3")

    active_path = registry_dir / "ACTIVE"
    current_active = active_path.read_text(encoding="utf-8").strip() if active_path.is_file() else None
    if current_active != to:
        atomic_text(active_path, f"{to}\n")

    return {
        "active": to,
        "smoke": smoke_label(smoke_res),
        "state_restored": True,
        "state_sha256": file_hash(path / "state.json"),
        "memory_sha256": state["memory_sha256"],
    }
