"""功能：维护 TC260 已产题素材的跨批次去重索引。
实现：在独立文件锁内重读、合并并原子替换旧版 JSON，避免多实例相互覆盖。
输入：索引路径、批次 ID 和已保存题目对应的素材哈希。输出：哈希与首次使用批次的映射。
"""
from collections.abc import Iterable
import json
from pathlib import Path

import storage


def _read_index(path: Path) -> dict:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except ValueError as error:
        raise ValueError(f"素材去重索引无法解析，请检查 {path}") from error
    if not isinstance(payload, dict) or not isinstance(payload.get("index"), dict):
        raise ValueError(f"素材去重索引格式错误，请检查 {path}")
    return payload["index"]


def load_index(path: Path) -> dict:
    """在锁内读取，避免 Windows 读句柄阻止其他实例替换索引。"""
    with storage.file_lock(path.with_suffix(".lock")):
        return _read_index(path)


def commit_hashes(path: Path, batch_id: str, hashes: Iterable[str]) -> None:
    """仅收录已成功保存题目的素材，重复提交同一素材时保留首次使用记录。"""
    pending = {digest for digest in hashes if digest}
    if not pending:
        return
    with storage.file_lock(path.with_suffix(".lock")):
        index = _read_index(path)
        new_hashes = pending.difference(index)
        if new_hashes:
            index.update({digest: {"batchId": batch_id} for digest in sorted(new_hashes)})
            storage.write_json_atomic(path, {"formatVersion": 1, "index": index})
