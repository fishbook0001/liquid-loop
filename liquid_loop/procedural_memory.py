"""程序性记忆层：技能 / 配方（行动处方）作为独立记忆类型，与声明式记忆正交。

## 输入 / 输出槽位
- 输入：任务标签、行动处方、成功证据、契约（inputs/outputs）；准入经三道验证门。
- 输出：``ProceduralMemory`` 条目；``gate_status`` 状态 pending → shadow → canary → active，
  或 rejected；可召回条件：``active`` / ``canary``。
- 持久化：sidecar ``.liquid/procedural.json``，独立 fcntl 锁；不触碰 WorkspaceState 序列化。

## 现行判定条件
- 路由：结构化 tag 精确 / 子串匹配；不使用 cosine / embedding。
- 准入：确定性规则、零 LLM；任何异常返回安全默认（空列表 / 降级状态），不阻断主流程。
- 晋级：回归成功率 ≥ ``REGRESSION_EPS(0.6)``；出 shadow 需使用次数 ≥ ``MIN_USES_SHADOW(3)``；
  进 active 需 ≥ ``MIN_USES_ACTIVE``（= 2 × shadow 阈值）；功能门不过 → rejected；
  被拒 / 降级条目保留，可审计、可解冻。
- 不可逆技能晋级到 canary 后需人工放行（↔ ops_gate）。

## 历史与边界依据
- 调研蒸馏来源：PlugMem(#124/#170) 第二信源、Skill1(#169) 三类信用（选择 / 利用 / 蒸馏）、
  EvoC2F(#172) 验证门控 + 分阶段部署、RE-TRAC(#165) 笔记三组分 {answer, evidence, open}。
- 与声明式 Memory（结晶自 ≥2 一致证据）正交：本模块记录「怎么做」，不记录「是什么」。
"""
from __future__ import annotations

import fcntl
import json
import os
import re
from dataclasses import dataclass, field, fields
from pathlib import Path

from .context_compress import structured_note
from .workspace import now


# ── 阈值（环境变量可覆写；缺省值来自规则需要与实测，非人为压低）─────────────
def _env_float(name: str, default: float) -> float:
    try:
        v = float(os.environ.get(name, default))
        return v
    except (TypeError, ValueError):
        return default


REGRESSION_EPS = _env_float("LIQUID_PROCMEM_REGRESSION_EPS", 0.6)  # 回归门：成功率≥此值才晋级
MIN_USES_SHADOW = max(1, int(_env_float("LIQUID_PROCMEM_MIN_USES", 3)))  # 出 shadow 最少使用次数(≥1)
MIN_USES_ACTIVE = MIN_USES_SHADOW * 2                               # 出 canary 进 active 所需使用次数

_ACTION_VERB = re.compile(
    r"(?i)\b(run|exec|invoke|call|use|apply|send|start|build|deploy|install|"
    r"query|fetch|write|read|patch|create|delete|test|verify|extract)\b"
)


@dataclass
class ProceduralMemory:
    """一条程序性记忆（行动处方）。

    与声明式 Memory(结晶自≥2一致证据) 正交：这是「怎么做」而非「是什么」。
    """

    skill_id: str = ""
    task_tags: list = field(default_factory=list)        # 结构化任务标签(非向量)；选择信用匹配键
    invocation: str = ""                                 # 行动处方(how-to/命令/配方)
    evidence: str = ""                                   # 成功证据/来源
    note: dict = field(default_factory=lambda: {"answer": [], "evidence": [], "open": []})  # RE-TRAC 三组分
    gate_status: str = "pending"                         # pending→shadow→canary→active | rejected
    admit_score: float = 0.0                             # EvoC2F 三门前综合分(0~1)
    use_count: int = 0
    success_count: int = 0
    contract: dict = field(default_factory=dict)         # {inputs, outputs} 契约(门2 校验依据)
    relations: list = field(default_factory=list)        # [{to, kind}] 状态转移/依赖边；经验图用
    irreversible: bool = False                           # 不可逆操作→交人工(↔ ops_gate)
    requires_human: bool = False                         # 不可逆技能晋级到 canary 后需人工放行
    created_at: str = field(default_factory=now)
    last_used_at: str = ""

    # ── 派生指标 ──
    @property
    def success_rate(self) -> float:
        if self.use_count == 0:
            return 0.0
        return self.success_count / self.use_count

    @property
    def structure_profile(self) -> dict:
        """派生只读结构画像：位次、合力、利益与维持成本。

        不参与功能/契约/回归门、晋级状态或召回排序；只把既有标签、关系、
        契约、证据和使用记录整理成可审计视图。
        """
        outputs = list(self.contract.get("outputs", []) or []) if isinstance(self.contract, dict) else []
        covered = sum(1 for output in outputs if output and output in (self.evidence or ""))
        return {
            "position": {
                "layer": "procedural_memory",
                "skill_id": self.skill_id,
                "status": self.gate_status,
            },
            "force": {
                "tag_count": len(self.task_tags),
                "relation_count": len(self.relations),
                "contract_outputs": outputs,
            },
            "interest": {
                "evidence_present": bool(self.evidence),
                "use_count": self.use_count,
                "success_rate": round(self.success_rate, 3),
            },
            "cost": {
                "contract_output_count": len(outputs),
                "contract_output_gap": max(0, len(outputs) - covered),
            },
            "notes": {
                "classification": "derived_read_only",
                "mutates_gates": False,
                "mutates_recall": False,
            },
        }

    @property
    def usable(self) -> bool:
        """是否可被任务召回（降级/待审不可召回）。"""
        return self.gate_status in ("active", "canary")

    def as_dict(self) -> dict:
        return {
            "skill_id": self.skill_id,
            "task_tags": list(self.task_tags),
            "invocation": self.invocation,
            "evidence": self.evidence,
            "note": self.note,
            "gate_status": self.gate_status,
            "admit_score": round(self.admit_score, 3),
            "use_count": self.use_count,
            "success_count": self.success_count,
            "success_rate": round(self.success_rate, 3),
            "contract": self.contract,
            "relations": [dict(r) for r in self.relations if isinstance(r, dict)],
            "structure_profile": self.structure_profile,
            "irreversible": self.irreversible,
            "requires_human": self.requires_human,
            "created_at": self.created_at,
            "last_used_at": self.last_used_at,
        }


class ProceduralRegistry:
    """程序性记忆注册表：验证门控准入 + 分阶段部署 + 任务路由召回。

    fail-open：load/save/admit/recall 任意异常均返回安全默认，不抛出。
    独立 sidecar 持久化，不依赖 WorkspaceState。
    """

    STORE_NAME = "procedural.json"

    def __init__(self, workspace_root: Path):
        self.root = Path(workspace_root)
        self.path = self.root / ".liquid" / self.STORE_NAME
        self._items: dict = {}
        self._load()

    # ── 持久化（fcntl 排他锁，与 storage.py 同风格）─────────────────────
    def _load(self) -> None:
        try:
            if self.path.exists():
                with open(self.path, encoding="utf-8") as f:
                    data = json.load(f)
                _fields = {f.name for f in fields(ProceduralMemory)}
                self._items = {
                    sid: ProceduralMemory(**{k: v for k, v in it.items() if k in _fields})
                    for sid, it in data.get("skills", {}).items()
                }
        except Exception:
            self._items = {}

    def _save(self) -> bool:
        """原子写 sidecar；返回是否成功（失败不阻断，但调用方可感知）。"""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            data = {"skills": {sid: it.as_dict() for sid, it in self._items.items()}}
            tmp = self.path.with_suffix(".tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
            return True
        except Exception:
            return False  # fail-open：持久化失败不阻断，但结果带 warning

    def _with_lock(self, fn):
        """对 sidecar 加排他锁后执行 fn，保证 load→modify→save 原子。

        非阻塞锁 + fail-open：锁被占用（竞争 / 陈旧进程）时立即返回错误，不等待调用方；
        锁竞争不阻断主流程，避免拖垮 HTTP 端点。
        """
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            # 锁句柄跨整段 load→fn→save 持有，由下方 finally 手动 LOCK_UN+close；
            # 不能用 with（with 会在块尾提前释放锁，失去原子语义）。
            lk = open(self.path.with_suffix(".lock"), "w")  # noqa: SIM115
            try:
                fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return {"ok": False, "error": "lock busy (fail-open, 重试)"}
            try:
                self._load()
                out = fn()
                saved = self._save()
                if isinstance(out, dict) and out.get("ok") and not saved:
                    out = {**out, "warning": "持久化失败(内存已更新，未落盘)"}
                return out
            finally:
                fcntl.flock(lk, fcntl.LOCK_UN)
                lk.close()
        except Exception as e:
            return {"ok": False, "error": f"fail-open: {e}"}

    # ── EvoC2F 三关准入 ──────────────────────────────────────────────
    def _gate_functional(self, invocation: str) -> tuple:
        """门1 功能测试(本地代理)：行动处方非空且含可行动词/足够长度。"""
        if not invocation or len(invocation.strip()) < 8:
            return 0.0, "invocation 过短或为空"
        has_verb = bool(_ACTION_VERB.search(invocation))
        return (0.7 if has_verb else 0.4), ("含可行动词" if has_verb else "缺可行动词(弱)")

    def _gate_contract(self, evidence: str, contract) -> tuple:
        """门2 契约验证(本地代理)：若提供契约，校验证据涵盖声明输出键。"""
        if not isinstance(contract, dict) or not contract:
            return 1.0, "无契约声明→直接通过"
        outs = contract.get("outputs", [])
        if not outs:
            return 1.0, "契约无输出声明"
        if not evidence:
            return 0.0, "有契约但缺证据可校验"
        hit = sum(1 for o in outs if o and o in evidence)
        frac = hit / len(outs)
        ok = frac >= 0.5
        return (frac, f"证据涵盖 {hit}/{len(outs)} 输出键" + ("" if ok else "→不足"))

    def _gate_regression(self, use_count: int, success_rate: float) -> tuple:
        """门3 回归评估(本地代理)：无使用数据前不可定级，置 shadow。"""
        if use_count == 0:
            return 0.0, "尚无使用数据→置 shadow 观察"
        ok = success_rate >= REGRESSION_EPS
        return (success_rate, f"成功率 {success_rate:.2f} " + ("≥阈值" if ok else "<阈值"))

    def admit(self, skill_id: str, task_tags: list, invocation: str,
              evidence: str = "", contract: dict | None = None,
              irreversible: bool = False) -> dict:
        """准入一条程序性记忆，跑 EvoC2F 三关 + 分阶段部署。

        返回 {ok, skill_id, gates, gate_status, admit_score}。fail-open。
        已 active/canary 的 skill 重准入时**保留晋级进度与复用历史**（仅更新内容字段），
        不把已验证技能降回 shadow；shadow/rejected 重准入视为新尝试。
        """
        def _do():
            if contract is not None and not isinstance(contract, dict):
                return {"ok": False, "error": "contract 必须是 dict 对象"}
            existing = self._items.get(skill_id)
            f_s, f_msg = self._gate_functional(invocation)
            c_s, c_msg = self._gate_contract(evidence, contract or {})
            r_s, r_msg = self._gate_regression(0, 0.0)
            # 三关加权：功能 0.4 / 契约 0.3 / 回归(初始 0) 0.3 → 初始分由功能+契约决定
            admit_score = round(0.4 * f_s + 0.3 * c_s + 0.3 * 0.0, 3)
            # 功能不过 → 直接 rejected（脏技能污染防护，↔ Voyager 脏技能）
            status = "rejected" if f_s < 0.4 else "shadow"
            # 已验证技能(active/canary)重准入 → 保留晋级进度与历史
            preserved = bool(existing and existing.gate_status in ("active", "canary"))
            if preserved:
                status = existing.gate_status
            note = structured_note([evidence]) if evidence else {"answer": [], "evidence": [], "open": []}
            pm = ProceduralMemory(
                skill_id=skill_id,
                task_tags=list(task_tags or []),
                invocation=invocation,
                evidence=evidence,
                note=note,
                gate_status=status,
                admit_score=admit_score,
                use_count=existing.use_count if preserved else 0,
                success_count=existing.success_count if preserved else 0,
                contract=dict(contract or {}),
                relations=list(existing.relations) if preserved else [],
                irreversible=bool(irreversible),
                requires_human=bool(irreversible) or bool(existing and existing.requires_human),
                created_at=existing.created_at if existing else now(),
                last_used_at=existing.last_used_at if preserved else "",
            )
            self._items[skill_id] = pm
            return {
                "ok": True,
                "skill_id": skill_id,
                "gates": {
                    "functional": {"score": round(f_s, 3), "msg": f_msg},
                    "contract": {"score": round(c_s, 3), "msg": c_msg},
                    "regression": {"score": round(r_s, 3), "msg": r_msg},
                },
                "gate_status": status,
                "admit_score": admit_score,
            }
        return self._with_lock(_do)

    # ── 经验图联合编辑（蒸馏 EmbodiEvo 20261204_02）───────────────
    @staticmethod
    def _edges_of(pm: ProceduralMemory, kind: str | None = None) -> list[dict]:
        out = []
        for r in pm.relations:
            if not isinstance(r, dict) or not r.get("to"):
                continue
            if kind is not None and r.get("kind", "requires") != kind:
                continue
            out.append({"to": str(r["to"]), "kind": str(r.get("kind", "requires"))})
        return out

    @staticmethod
    def _has_requires_cycle(rel_map: dict[str, list[str]]) -> bool:
        color: dict[str, int] = {}

        def dfs(node: str) -> bool:
            color[node] = 1
            for nxt in rel_map.get(node, []):
                state = color.get(nxt, 0)
                if state == 1:
                    return True
                if state == 0 and dfs(nxt):
                    return True
            color[node] = 2
            return False

        return any(color.get(n, 0) == 0 and dfs(n) for n in rel_map)

    def apply_joint_edits(self, node_edits: dict | None = None,
                          edge_edits: list | None = None) -> dict:
        """联合编辑经验图：节点内容与 requires 边在同一事务内改。

        契约:
          in : node_edits={skill_id: {task_tags|invocation|evidence|contract|note}},
               edge_edits=[{from,to,kind,op(add|remove)}]
          out: {ok, nodes_applied, edges_applied, conflicts, graph}
          edge: 未知节点 / 未知 kind / requires 环 → 整次拒绝，不落半改。

        只允许改已准入技能，不在这里创建新技能；新技能仍走 admit 三门。
        fail-open 之外，本方法对图结构错误返回 ok=False，不静默吞掉。
        """
        def _do():
            n_edits = {} if node_edits is None else node_edits
            e_edits = [] if edge_edits is None else edge_edits
            if not isinstance(n_edits, dict):
                return {"ok": False, "error": "node_edits 必须是 dict"}
            if not isinstance(e_edits, list):
                return {"ok": False, "error": "edge_edits 必须是 list"}

            allowed = {"task_tags", "invocation", "evidence", "contract", "note"}
            conflicts: list[str] = []
            ids = set(self._items)
            for sid, patch in n_edits.items():
                if sid not in self._items:
                    conflicts.append(f"unknown_node:{sid}")
                    continue
                if not isinstance(patch, dict):
                    conflicts.append(f"bad_node_patch:{sid}")
                    continue
                bad = set(patch) - allowed
                if bad:
                    conflicts.append(f"bad_fields:{sid}:{sorted(bad)}")

            valid_edges = []
            for e in e_edits:
                if not isinstance(e, dict):
                    conflicts.append("bad_edge:not_dict")
                    continue
                src = str(e.get("from") or "")
                dst = str(e.get("to") or "")
                kind = str(e.get("kind") or "requires")
                op = str(e.get("op") or "add")
                if src not in ids or dst not in ids:
                    conflicts.append(f"unknown_edge_node:{src}->{dst}")
                    continue
                if kind not in ("requires", "enables", "conflicts", "related"):
                    conflicts.append(f"unknown_edge_kind:{kind}")
                    continue
                if op not in ("add", "remove"):
                    conflicts.append(f"unknown_edge_op:{op}")
                    continue
                valid_edges.append({"from": src, "to": dst, "kind": kind, "op": op})

            rel_map = {
                sid: [r["to"] for r in self._edges_of(pm, "requires")]
                for sid, pm in self._items.items()
            }
            for e in valid_edges:
                if e["kind"] != "requires":
                    continue
                if e["op"] == "add":
                    rel_map.setdefault(e["from"], []).append(e["to"])
                else:
                    rel_map[e["from"]] = [x for x in rel_map.get(e["from"], []) if x != e["to"]]

            if self._has_requires_cycle(rel_map):
                conflicts.append("requires_cycle")
            if conflicts:
                return {"ok": False, "conflicts": conflicts, "nodes_applied": 0,
                        "edges_applied": 0, "graph": {"nodes": sorted(ids), "edges": []}}

            for sid, patch in n_edits.items():
                pm = self._items[sid]
                for key, value in patch.items():
                    setattr(pm, key, list(value) if key == "task_tags" else value)

            applied = 0
            for e in valid_edges:
                pm = self._items[e["from"]]
                rels = [r for r in pm.relations if isinstance(r, dict)]
                target = {"to": e["to"], "kind": e["kind"]}
                if e["op"] == "add":
                    if not any(r.get("to") == e["to"] and r.get("kind", "requires") == e["kind"]
                               for r in rels):
                        rels.append(target)
                        applied += 1
                else:
                    before = len(rels)
                    rels = [r for r in rels
                            if not (r.get("to") == e["to"] and r.get("kind", "requires") == e["kind"])]
                    applied += before - len(rels)
                pm.relations = rels

            graph = {
                "nodes": sorted(self._items),
                "edges": [
                    {"from": sid, **edge}
                    for sid, pm in self._items.items()
                    for edge in self._edges_of(pm)
                ],
            }
            return {"ok": True, "nodes_applied": len(n_edits),
                    "edges_applied": applied, "conflicts": [], "graph": graph}
        return self._with_lock(_do)

    # ── 晋级/回退（EvoC2F 分阶段部署 + 回归门控）────────────────────
    def _recompute_stage(self, pm: ProceduralMemory) -> None:
        if pm.gate_status in ("pending", "rejected"):
            return
        if pm.gate_status == "shadow" and pm.use_count >= MIN_USES_SHADOW:
            if pm.success_rate >= REGRESSION_EPS:
                pm.gate_status = "canary"  # 不可逆也到 canary（封顶，需人工放行）
            else:
                pm.gate_status = "rejected"  # 回归不达标→拒绝(脏技能防护)
        elif pm.gate_status == "canary" and pm.use_count >= MIN_USES_ACTIVE:
            if pm.success_rate >= REGRESSION_EPS:
                if not pm.irreversible:
                    pm.gate_status = "active"
            else:
                pm.gate_status = "rejected"  # canary 后期回归→拒绝(防已放行技能劣化)

    def record_use(self, skill_id: str, success: bool) -> dict:
        """记录一次复用结果，自动触发晋级判定。fail-open。"""
        def _do():
            pm = self._items.get(skill_id)
            if pm is None:
                return {"ok": False, "error": "unknown skill_id"}
            pm.use_count += 1
            if success:
                pm.success_count += 1
            pm.last_used_at = now()
            self._recompute_stage(pm)
            return {"ok": True, "skill_id": skill_id,
                    "gate_status": pm.gate_status,
                    "success_rate": round(pm.success_rate, 3),
                    "requires_human": pm.requires_human}
        return self._with_lock(_do)

    def promote(self, skill_id: str, by: str = "human") -> dict:
        """人工放行晋级（不可逆技能封顶 canary 后由 ops_gate 同构的人工确认）。"""
        def _do():
            pm = self._items.get(skill_id)
            if pm is None:
                return {"ok": False, "error": "unknown skill_id"}
            if pm.irreversible and pm.gate_status == "canary":
                pm.requires_human = False
                pm.gate_status = "active"
                return {"ok": True, "skill_id": skill_id,
                        "gate_status": "active", "promoted_by": by}
            return {"ok": False, "error": f"不可晋级(irreversible={pm.irreversible},status={pm.gate_status})"}
        return self._with_lock(_do)

    # ── Skill1 任务路由召回（禁向量：结构化 tag 匹配 + 三信用排序）──
    @staticmethod
    def _tag_match(task_query: str, tags: list) -> float:
        """结构化匹配：task_query 子串命中多少 tag（非向量）。"""
        if not task_query or not tags:
            return 0.0
        q = task_query.lower()
        hit = sum(1 for t in tags if t and t.lower() in q)
        return hit / len(tags)

    def recall_for_task(self, task_query: str, top_k: int = 3) -> list:
        """按任务召回可复用程序性记忆。

        候选=usable 技能(active/canary)；排序分 = 选择信用(tag匹配)*0.5
        + 利用信用(成功率×时效)*0.5。禁向量，确定性。fail-open 返回 []。
        """
        try:
            cands = [pm for pm in self._items.values() if pm.usable]
            scored = []
            for pm in cands:
                sel = self._tag_match(task_query, pm.task_tags)        # 选择信用
                recency = 1.0 if not pm.last_used_at else 0.8          # 简化时效因子
                util = pm.success_rate * recency                        # 利用信用
                score = 0.5 * sel + 0.5 * util
                if sel <= 0 and util <= 0:
                    continue  # 既不匹配也无复用记录→不召回(避免噪声)
                scored.append((score, pm))
            scored.sort(key=lambda x: (-x[0], -x[1].success_rate, x[1].skill_id))
            return [pm.as_dict() | {"match_score": round(s, 3)} for s, pm in scored[:top_k]]
        except Exception:
            return []

    def list_all(self, include_rejected: bool = False) -> list:
        try:
            items = self._items.values()
            if not include_rejected:
                items = [p for p in items if p.gate_status != "rejected"]
            return [p.as_dict() for p in items]
        except Exception:
            return []


# ── 便捷函数（供 server / CLI 直接调用）────────────────────────────────
def procmem_recall(workspace_root: Path, task_query: str, top_k: int = 3) -> list:
    """薄封装：按任务查询召回过程记忆。"""
    return ProceduralRegistry(workspace_root).recall_for_task(task_query, top_k)


def procmem_admit(workspace_root: Path, skill_id: str, task_tags: list,
                  invocation: str, evidence: str = "", contract: dict | None = None,
                  irreversible: bool = False) -> dict:
    """薄封装：登记一条过程记忆技能。"""
    return ProceduralRegistry(workspace_root).admit(
        skill_id, task_tags, invocation, evidence, contract, irreversible)
