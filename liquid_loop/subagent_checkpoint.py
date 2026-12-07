"""子 Agent 断点续跑机制（LC-20261105-26 落地）

来源：Claude sleep 操作调研——子 Agent 失败恢复（449 个被杀，438 个从头重做）
核心洞察：单步化落盘 + 外部状态文件 + 幂等写 = 失败重跑比例从 97% → 2%

设计原则：
  - 单步化落盘：每完成一步立即写状态文件
  - 外部状态文件：独立于子 Agent 生命周期
  - 幂等写：写入前检查状态，避免重复写入
  - 恢复协议：失败后从最后一步继续，不从头重做
"""
from __future__ import annotations

import json
import fcntl
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional


@dataclass
class Checkpoint:
    """检查点：单步化落盘"""
    task_id: str
    step: int
    status: str  # pending / running / completed / failed
    input_data: Dict = field(default_factory=dict)
    output_data: Dict = field(default_factory=dict)
    error: Optional[str] = None


class CheckpointManager:
    """检查点管理器：外部状态文件 + 幂等写 + 恢复协议"""

    def __init__(self, state_dir: str = ".liquid/checkpoints"):
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)

    def _state_file(self, task_id: str) -> Path:
        return self.state_dir / f"{task_id}.json"

    def save(self, checkpoint: Checkpoint) -> bool:
        """单步化落盘（幂等写：已完成的步骤不重复写）"""
        state_file = self._state_file(checkpoint.task_id)

        # 幂等检查：如果已完成，不重复写
        if state_file.exists():
            try:
                existing = json.loads(state_file.read_text())
                if existing.get("status") == "completed" and checkpoint.status == "completed":
                    return False  # 幂等：跳过重复写入
            except Exception as e:
                import sys
                sys.stderr.write(f"[subagent_checkpoint] 幂等读取失败: {type(e).__name__}: {e}\n")

        # 写入状态文件（fcntl 锁）
        try:
            with open(state_file, "w") as f:
                fcntl.flock(f, fcntl.LOCK_EX)
                json.dump({
                    "task_id": checkpoint.task_id,
                    "step": checkpoint.step,
                    "status": checkpoint.status,
                    "input_data": checkpoint.input_data,
                    "output_data": checkpoint.output_data,
                    "error": checkpoint.error,
                }, f, ensure_ascii=False, indent=2)
                fcntl.flock(f, fcntl.LOCK_UN)
            return True
        except Exception:
            # 写入失败不抛异常——fail-open
            return False

    def load(self, task_id: str) -> Optional[Checkpoint]:
        """加载检查点（恢复用）"""
        state_file = self._state_file(task_id)
        if not state_file.exists():
            return None

        try:
            data = json.loads(state_file.read_text())
            return Checkpoint(
                task_id=data["task_id"],
                step=data["step"],
                status=data["status"],
                input_data=data.get("input_data", {}),
                output_data=data.get("output_data", {}),
                error=data.get("error"),
            )
        except Exception:
            return None

    def resume(self, task_id: str, steps: List[Callable]) -> Checkpoint:
        """断点续跑：从最后一步继续，不从头重做"""
        checkpoint = self.load(task_id)
        if checkpoint is None:
            # 从头开始
            checkpoint = Checkpoint(task_id=task_id, step=0, status="pending")
            self.save(checkpoint)

        # 从上次失败的步骤继续
        start_step = checkpoint.step
        for i, step_func in enumerate(steps[start_step:], start=start_step):
            checkpoint.step = i
            checkpoint.status = "running"
            self.save(checkpoint)

            try:
                result = step_func()
                checkpoint.status = "completed"
                checkpoint.output_data = {"result": result}
                self.save(checkpoint)
            except Exception as e:
                checkpoint.status = "failed"
                checkpoint.error = str(e)
                self.save(checkpoint)
                return checkpoint

        return checkpoint

    def clear(self, task_id: str) -> None:
        """清理检查点（任务完成后）"""
        state_file = self._state_file(task_id)
        if state_file.exists():
            # 只动不删：mv 到归档
            archive_dir = self.state_dir / "archive"
            archive_dir.mkdir(exist_ok=True)
            state_file.rename(archive_dir / f"{task_id}.json")


# 全局单例
_manager = CheckpointManager()


def get_manager() -> CheckpointManager:
    return _manager
