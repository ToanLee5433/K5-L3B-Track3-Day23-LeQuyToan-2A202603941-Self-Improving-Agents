from decimal import Decimal
import math

# Cho sẵn: TraceRow.from_dict (harness/contracts.py) kiểm schema, kiểu và token
# của một dòng trace. paired_bootstrap_ci (harness/stats.py) cố định cách lấy mẫu.
from harness.contracts import TraceRow
from harness.stats import paired_bootstrap_ci


class EvidenceError(ValueError):
    pass


def check_integrity(base: list[dict], cand: list[dict], lock: dict) -> None:
    """Nhận hai trace val và khóa tương ứng, trả None khi bằng chứng hợp lệ.

    lock có tasks (map task_id sang sha256, protected, family), lock_hash,
    base_hash, cand_hash, evaluator_hash, budget_hash. Mọi vi phạm sau, và mọi
    dòng làm TraceRow.from_dict ném lỗi, đều gây EvidenceError:

    1. Mỗi nhánh có đúng tập task_id của lock, không thiếu, trùng hoặc thừa.
    2. split là "val", version là "v0" ở base và "v1" ở cand.
    3. config_hash bằng base_hash hoặc cand_hash theo nhánh; task_hash, family,
       protected khớp mục tác vụ; evaluator_hash, budget_hash, lock_hash khớp.
    4. usage.call_ids là list gồm 1 đến 3 phần tử khác nhau.
    5. Cả hai nhánh cùng một bộ (mode, model, seed, run_id).
    6. pair_order: sắp task_id, cặp thứ i (từ 0) dùng hai số 2i và 2i+1. i chẵn
       thì v0 nhận 2i, i lẻ thì v1 nhận 2i.
    """
    if not isinstance(base, list) or not isinstance(cand, list) or not isinstance(lock, dict):
        raise EvidenceError("Thiếu hoặc sai định dạng danh sách trace và khóa")
    tasks_meta = lock.get("tasks")
    if not isinstance(tasks_meta, dict) or not tasks_meta:
        raise EvidenceError("Khóa thiếu danh sách tasks hợp lệ")

    required_lock_keys = ("lock_hash", "base_hash", "cand_hash", "evaluator_hash", "budget_hash")
    if any(not isinstance(lock.get(k), str) or not lock[k] for k in required_lock_keys):
        raise EvidenceError("Khóa thiếu mã hash bắt buộc")

    expected_ids = set(tasks_meta.keys())

    def _validate_branch(rows: list[dict], version: str, cfg_hash: str) -> dict[str, dict]:
        by_id: dict[str, dict] = {}
        for row in rows:
            if not isinstance(row, dict):
                raise EvidenceError("Dòng trace phải là dict")
            try:
                tr = TraceRow.from_dict(row)
            except (TypeError, ValueError, KeyError) as exc:
                raise EvidenceError(f"Dòng trace không hợp lệ: {exc}") from exc

            if tr.split != "val":
                raise EvidenceError(f"Sai split={tr.split!r}, yêu cầu 'val'")
            if tr.version != version:
                raise EvidenceError(f"Sai version={tr.version!r}, yêu cầu {version!r}")
            if tr.config_hash != cfg_hash:
                raise EvidenceError(f"Sai config_hash ở tác vụ {tr.task_id}")
            if tr.evaluator_hash != lock["evaluator_hash"] or tr.budget_hash != lock["budget_hash"]:
                raise EvidenceError(f"Sai evaluator_hash hoặc budget_hash ở {tr.task_id}")
            if tr.lock_hash != lock["lock_hash"]:
                raise EvidenceError(f"Sai lock_hash ở {tr.task_id}")
            if type(tr.pair_order) is not int or tr.pair_order < 0:
                raise EvidenceError(f"Thiếu hoặc sai pair_order ở {tr.task_id}")
            if not isinstance(tr.run_id, str) or not tr.run_id:
                raise EvidenceError(f"Thiếu run_id ở {tr.task_id}")

            meta = tasks_meta.get(tr.task_id)
            if not isinstance(meta, dict):
                raise EvidenceError(f"Tác vụ ngoài khóa: {tr.task_id}")
            if tr.task_hash != meta.get("sha256") or tr.family != meta.get("family") or tr.protected is not meta.get("protected"):
                raise EvidenceError(f"Metadata tác vụ không khớp khóa tại {tr.task_id}")

            call_ids = tr.usage.get("call_ids")
            if (
                not isinstance(call_ids, list)
                or not (1 <= len(call_ids) <= 3)
                or any(not isinstance(cid, str) or not cid for cid in call_ids)
                or len(set(call_ids)) != len(call_ids)
            ):
                raise EvidenceError(f"usage.call_ids không hợp lệ tại {tr.task_id}")

            if tr.task_id in by_id:
                raise EvidenceError(f"Trùng task_id trong nhánh {version}: {tr.task_id}")
            by_id[tr.task_id] = row

        if set(by_id.keys()) != expected_ids:
            raise EvidenceError(f"Tập task_id của nhánh {version} không khớp khóa")
        return by_id

    base_map = _validate_branch(base, "v0", lock["base_hash"])
    cand_map = _validate_branch(cand, "v1", lock["cand_hash"])

    first = base[0]
    ref_env = (first["mode"], first["model"], first["seed"], first["run_id"])
    for row in base + cand:
        cur = (row["mode"], row["model"], row["seed"], row["run_id"])
        if cur != ref_env:
            raise EvidenceError("Hai nhánh không cùng điều kiện đo (mode, model, seed, run_id)")

    for idx, tid in enumerate(sorted(expected_ids)):
        exp_v0 = 2 * idx if idx % 2 == 0 else 2 * idx + 1
        exp_v1 = 2 * idx + 1 if idx % 2 == 0 else 2 * idx
        if base_map[tid]["pair_order"] != exp_v0 or cand_map[tid]["pair_order"] != exp_v1:
            raise EvidenceError(f"Sai thứ tự ghép cặp pair_order tại {tid}")


def paired_table(base, cand, protected: set[str]) -> dict:
    """Nhận hai trace đã kiểm và tập ID protected, trả bảng kết quả ghép cặp."""
    b_map = {row["task_id"]: row for row in base}
    c_map = {row["task_id"]: row for row in cand}
    if set(b_map.keys()) != set(c_map.keys()):
        raise EvidenceError("Hai nhánh không khớp tập task_id khi lập bảng ghép cặp")

    n11 = b = c = n00 = c_protected = 0
    flips: list[dict] = []
    for tid in sorted(b_map.keys()):
        r0, r1 = b_map[tid], c_map[tid]
        p0, p1 = bool(r0["passed"]), bool(r1["passed"])
        is_prot = tid in protected
        if p0 and p1:
            n11 += 1
        elif (not p0) and p1:
            b += 1
            flips.append({"task_id": tid, "family": r0["family"], "direction": "b", "protected": is_prot})
        elif p0 and (not p1):
            c += 1
            if is_prot:
                c_protected += 1
            flips.append({"task_id": tid, "family": r0["family"], "direction": "c", "protected": is_prot})
        else:
            n00 += 1

    return {"n11": n11, "b": b, "c": c, "n00": n00, "c_protected": c_protected, "flips": flips}


def mcnemar_exact(b: int, c: int) -> float:
    """Nhận số nguyên không âm b, c và trả xác suất McNemar exact hai phía."""
    if type(b) is not int or type(c) is not int or b < 0 or c < 0:
        raise ValueError("b và c phải là số nguyên không âm")
    m = b + c
    if m == 0:
        return 1.0
    k = min(b, c)
    comb_sum = sum(math.comb(m, i) for i in range(k + 1))
    val = Decimal(2 * comb_sum) / Decimal(1 << m)
    return float(min(Decimal(1), val))


def decide(stats: dict, prereg: dict) -> tuple[str, list[str]]:
    """Nhận thống kê val hợp lệ và ngưỡng khóa, trả quyết định cùng lý do."""
    reasons: list[str] = []
    net_gain = stats["b"] - stats["c"]
    if net_gain < prereg["min_net_gain"]:
        reasons.append(f"Tăng ròng b - c = {net_gain} nhỏ hơn ngưỡng tối thiểu {prereg['min_net_gain']}")
    if stats["c"] > prereg["max_broken"]:
        reasons.append(f"Số bài bị làm hỏng c = {stats['c']} vượt ngưỡng tối đa {prereg['max_broken']}")
    if stats["c_protected"] > prereg["max_protected_broken"]:
        reasons.append(
            f"Hồi quy bài protected = {stats['c_protected']} vượt ngưỡng {prereg['max_protected_broken']}"
        )
    if stats["critical"] > prereg["max_critical"]:
        reasons.append(f"Lỗi nghiêm trọng critical = {stats['critical']} vượt ngưỡng {prereg['max_critical']}")
    if stats["token_increase_pct"] > prereg["max_token_increase_pct"]:
        reasons.append(
            f"Mức tăng token {stats['token_increase_pct']:.2f}% vượt ngưỡng {prereg['max_token_increase_pct']}%"
        )
    if prereg.get("require_significance") and stats["p_value"] > prereg["alpha"]:
        reasons.append(f"Giá trị p = {stats['p_value']:.4f} vượt mức ý nghĩa alpha = {prereg['alpha']}")

    if reasons:
        return "REJECT", reasons
    return "ACCEPT", []
