"""FreeHand 本地化轻量运行时：照源码语义重写的单文件版本，非整包 vendoring。

## 输入 / 输出槽位
- ``LocalSession`` 跑 ReAct 循环；``OpenAIChatClient`` 为唯一后端；模型可自行编辑 transcript；每轮追加一行状态，计量复用 turn_meter.TurnMeter。

## 现行判定条件
- 只留四件：ReAct 循环、bash 工具（超时按次给；默认拒绝，显式 allowlist 或审批回调放行）、模型可编辑 transcript（外部改动采纳前先校验 JSON 与消息结构，坏了用上一份好版本并在下一轮告知模型）、每轮状态行；不搬 TUI 动画、桌面端、Web、图标、多 provider 鉴权、MCP、快照、导出；只用标准库。
- bash 策略只是命令级缓解：allowlist 基于粗粒度 argv/原文匹配，不能替代 OS 沙箱、低权限账户或文件系统隔离；shell 解析差异、命令自身危险参数和 allowlisted 程序的副作用仍需运行环境兜底。
- 只实现 OpenAI 兼容 /chat/completions 一种后端；不做压缩阈值、reasoning items、图片附件；默认不联网，client=None 直接抛错，测试走注入假 transport。

## 历史与边界依据
- 军师 20261205_FreeHand，源码 a60d2bf 本地化集成；上游 microsoft/FreeHand（MIT）；上游 186 个 .py / 24 MB，本机只取主干。
"""
from __future__ import annotations

import json
import os
import re
import shlex
import signal
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

try:                                   # 包内用相对导入；裸 spec 加载（接活判据）用绝对/兜底
    from .turn_meter import TurnMeter
except ImportError:                    # pragma: no cover
    import sys

    _d = str(Path(__file__).resolve().parent)
    if _d not in sys.path:
        sys.path.insert(0, _d)
    from turn_meter import TurnMeter

# 上游 src/freehand/prompt.md 原文（MIT），只替换了两个占位符
PROMPT = """You are a coding agent. You run inside a minimal framework: one loop that sends this conversation to you, executes the tools you call, and appends their results. Nothing else is decided for you. How you approach the task, how you use your context, and so on are all yours to manage. We do not restrict how you complete the task; your goal is to complete it as efficiently and accurately as possible, giving it your best effort.

Tool: bash.

Your editable context is stored in {transcript_path}. The framework writes it after every turn. You can edit it to remove, shorten or reorganize anything; if the file changes, your version is what gets sent next. Good context management should reduce overhead and remove irrelevant information from the context so you can stay more focused and do better work.

After each turn the framework appends one line with the turn number, the current context size, tokens and cost so far, and elapsed time. When the task is done, reply without calling a tool: that reply ends the task, so say what was produced and where."""

DEFAULT_CONFIG = {
    "model": "gpt-5",
    "base_url": "",
    "workdir": ".",
    "bash_timeout_s": 120,
    "bash_allowlist": [],
    "bash_approval_mode": "deny",
    "tool_output_max_chars": 40000,
    "status_line": True,
    "max_turns": 1000,
    "max_cost_usd": None,
    "context_window": 0,
    "model_tier": "frontier",
}


def bash_tool_spec() -> dict:
    """与上游 _tool_specs() 的 bash 定义同构（字段名、必填、additionalProperties）。"""
    return {
        "type": "function",
        "function": {
            "name": "bash",
            "description": (
                "Run a bash command (bash -lc) in the workdir. Commands are blocked before execution unless "
                "they match the configured bash_allowlist or an injected approval callback approves them. "
                "Returns combined stdout+stderr and the exit code; the process group is killed after timeout_s "
                "seconds (default from config). For a job that should keep running, start it detached and log "
                "to a file: nohup CMD > LOG 2>&1 &  then read LOG later."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string"},
                    "timeout_s": {"type": "integer", "description": "seconds before the command is killed"},
                },
                "required": ["command"],
                "additionalProperties": False,
            },
        },
    }


def normalize_bash_allowlist(value) -> tuple[str, ...]:
    """Normalize configured allowlist entries.

    JSON configs use a list; a comma-separated string is accepted as a convenience
    for manually edited config files. Entries are argv prefixes for simple commands,
    while entries containing shell syntax are matched as exact raw commands.
    """
    if value is None:
        return ()
    if isinstance(value, str):
        raw_items = value.split(",")
    elif isinstance(value, (list, tuple, set)):
        raw_items = value
    else:
        raise TypeError("bash_allowlist must be a list, tuple, set, or comma-separated string")

    items = []
    for item in raw_items:
        if not isinstance(item, str):
            raise TypeError("bash_allowlist entries must be strings")
        item = item.strip()
        if item:
            items.append(item)
    return tuple(items)


def _has_unquoted_shell_syntax(command: str) -> bool:
    """Detect coarse shell chaining/expansion syntax outside single-quoted words.

    This is intentionally not a shell parser or injection defense. It only prevents
    an argv-prefix rule from being used to authorize an obvious compound command.
    """
    quote: str | None = None
    escaped = False
    for ch in command:
        if escaped:
            escaped = False
            continue
        if quote == "'":
            if ch == "'":
                quote = None
            continue
        if quote == '"':
            if ch == '"':
                quote = None
            elif ch == "\\" and ch not in ("'",):
                escaped = True
            elif ch in "$`":
                return True
            continue
        if ch == "\\":
            escaped = True
        elif ch in ("'", '"'):
            quote = ch
        elif ch in ";&|<>":
            return True
        elif ch in "$`\n":
            return True
    return False


def _split_bash_argv(command: str) -> list[str] | None:
    try:
        tokens = shlex.split(command, comments=False, posix=True)
    except ValueError:
        return None
    return tokens or None


def _executable_matches(actual: str, expected: str) -> bool:
    if actual == expected:
        return True
    # A rule naming ``echo`` should also match ``/bin/echo``; a path-shaped rule
    # must match the exact path and is not reduced to its basename.
    return "/" not in expected and os.path.basename(actual) == expected


def command_matches_bash_allowlist(command: str, allowlist: tuple[str, ...]) -> bool:
    """Return whether a command is explicitly permitted by the coarse policy."""
    stripped = command.strip()
    if not stripped:
        return False

    for rule in allowlist:
        if _has_unquoted_shell_syntax(rule):
            # Explicitly configured compound/redirect rules are exact raw-command
            # grants. They still do not make the runtime a sandbox.
            if stripped == rule.strip():
                return True
            continue

        if _has_unquoted_shell_syntax(stripped):
            continue
        tokens = _split_bash_argv(stripped)
        rule_tokens = _split_bash_argv(rule)
        if not tokens or not rule_tokens or len(tokens) < len(rule_tokens):
            continue
        if not _executable_matches(tokens[0], rule_tokens[0]):
            continue
        if tokens[1:len(rule_tokens)] == rule_tokens[1:]:
            return True
    return False


def classify_bash_risk(command: str) -> str:
    """Return a coarse, human-readable risk category for an approval prompt.

    This is informational only. It is not a parser, classifier guarantee, or
    security boundary; command-level allowlisting and OS isolation remain separate.
    """
    text = command.strip()
    low = text.lower()
    if re.search(r"(^|\s)(sudo|doas)\b", low):
        return "privilege-escalation"
    if (
        re.search(r"\b(mkfs|dd)\b", low)
        or re.search(r"\brm\b.*(?:-\S*r\S*f|-\S*f\S*r|--recursive|--force)", low)
        or re.search(r">\s*/dev/(sd|disk|zero)\b", low)
    ):
        return "destructive-filesystem"
    if re.search(r"\b(curl|wget)\b.*\|\s*(sudo\s+)?(bash|sh|zsh|python[0-9.]*)\b", low):
        return "remote-code-execution"
    if re.search(r"\b(shutdown|reboot|halt|poweroff)\b", low):
        return "system-power"
    if re.search(r"\b(kill|pkill|killall)\b", low):
        return "process-signal"
    if re.search(r"\b(chmod|chown|chgrp)\b", low):
        return "permission-change"
    if re.search(
        r"\b(apt|apt-get|dnf|yum|brew|npm|pnpm|pip|pipx|uv)\b.*"
        r"\b(install|remove|uninstall|update|upgrade|add)\b",
        low,
    ):
        return "package-mutation"
    if re.search(r"\bgit\b.*\b(push|reset|clean|checkout\s+\.)\b", low):
        return "vcs-mutation"
    if re.search(r"\b(touch|mkdir|rm|mv|cp|ln|tee|truncate)\b", low) or re.search(
        r">{1,2}\s*\S", low
    ):
        return "filesystem-write"
    if re.search(r"\b(ssh|scp|rsync|nc|netcat)\b", low):
        return "network-transfer"
    return "shell-command"


def truncate_middle(text: str, limit: int, where: str = "") -> str:
    """超长输出掐中间留两头（上游同款策略，防止一次 ls -R 把上下文冲掉）。"""
    if limit <= 0 or len(text) <= limit:
        return text
    head = limit // 2
    tail = limit - head
    omitted = len(text) - limit
    mark = f"\n…[{omitted} chars omitted; full output: {where}]…\n" if where else f"\n…[{omitted} chars omitted]…\n"
    return text[:head] + mark + text[-tail:]


class LocalSession:
    """一个会话目录 = 上游的 session 结构，砍到四件：prompt / config / transcript / log。"""

    def __init__(
        self,
        root: str | os.PathLike,
        *,
        bash_allowlist=None,
        approval_callback=None,
        bash_approval_callback=None,
        bash_approval_mode=None,
        **config_overrides,
    ) -> None:
        if bash_allowlist is not None:
            config_overrides["bash_allowlist"] = bash_allowlist
        if bash_approval_mode is not None:
            config_overrides["bash_approval_mode"] = bash_approval_mode
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.transcript_path = self.root / "transcript.json"
        self.log_path = self.root / "journal.jsonl"
        self.result_path = self.root / "result.md"
        self.cfg = dict(DEFAULT_CONFIG)
        self.cfg.update({k: v for k, v in config_overrides.items() if v is not None})
        self.approval_callback = approval_callback or bash_approval_callback
        if self.approval_callback is not None and not callable(self.approval_callback):
            raise TypeError("approval_callback must be callable or None")
        self._last_good: list[dict] | None = None
        self.intent_sidecar: dict | None = None
        self._load_or_init()
        self.bash_allowlist = normalize_bash_allowlist(self.cfg.get("bash_allowlist"))
        self.bash_approval_mode = str(self.cfg.get("bash_approval_mode") or "deny")

    # ---- 会话文件 ------------------------------------------------------------
    def _load_or_init(self) -> None:
        cfg_path = self.root / "config.json"
        if cfg_path.exists():
            try:
                self.cfg.update(json.loads(cfg_path.read_text(encoding="utf-8")))
            except json.JSONDecodeError:
                pass
        self.cfg["bash_allowlist"] = list(
            normalize_bash_allowlist(self.cfg.get("bash_allowlist"))
        )
        if self.cfg.get("bash_approval_mode") not in {"deny", "prompt", "allowlist"}:
            self.cfg["bash_approval_mode"] = "deny"
        cfg_path.write_text(json.dumps(self.cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        (self.root / "prompt.md").write_text(
            PROMPT.replace("{transcript_path}", str(self.transcript_path)), encoding="utf-8")

    def system_prompt(self) -> str:
        """上游把 prompt.md 作为 system 注入；占位符换成真实 transcript 路径。"""
        return PROMPT.replace("{transcript_path}", str(self.transcript_path))

    def _transcript_message_ok(self, message: dict) -> bool:
        role = message.get("role")
        content = message.get("content")
        if not isinstance(role, str) or not isinstance(content, str):
            return False
        if role == "system" and content != self.system_prompt():
            return False
        return True

    def load_transcript(self) -> list[dict]:
        """外部编辑采纳：文件时间戳变了就重读；解析失败或结构不对 → 退回上一份好版本。"""
        if not self.transcript_path.exists():
            return self._last_good or []
        try:
            data = json.loads(self.transcript_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as e:
            self.journal("transcript_rejected", error=str(e)[:300])
            return self._last_good or []
        if not isinstance(data, list) or not all(self._transcript_message_ok(m) for m in data):
            self.journal("transcript_rejected", error="not a message list")
            return self._last_good or []
        self._last_good = data
        return data

    @staticmethod
    def tool_pairing_ok(messages: list[dict]) -> bool:
        """每个 assistant tool_calls 都必须有对得上的 tool 结果，否则下一次调用会被 API 拒。

        上游是「先发给 API，被拒了再回滚」（`transcript.last_good.json`）；本机省掉一次失败的
        远端调用，直接在本地判掉。
        """
        want: list[str] = []
        for m in messages:
            role = m.get("role")
            if role == "assistant":
                for c in m.get("tool_calls") or []:
                    want.append(str(c.get("id") or c.get("call_id") or ""))
            elif role == "tool":
                cid = str(m.get("tool_call_id") or "")
                if cid in want:
                    want.remove(cid)
        return not want

    def save_transcript(self, messages: list[dict]) -> None:
        self._last_good = messages
        tmp = self.transcript_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(messages, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.transcript_path)

    def journal(self, kind: str, **fields) -> None:
        rec = {"ts": round(time.time(), 3), "kind": kind, **fields}
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def _observe_intent(self, task: str) -> dict | None:
        """只读侧车：记录本轮任务的意图判定；导入或分类失败时返回 None，不阻断循环。"""
        try:
            from .intent import sidecar
        except ImportError:
            return None
        return sidecar.observe_turn(task)

    # ---- bash ---------------------------------------------------------------
    def _authorize_bash(
        self, command: str, timeout_s: int, workdir: Path
    ) -> tuple[bool, str, dict]:
        """Return whether a bash invocation may reach subprocess execution."""
        risk = classify_bash_risk(command)
        if command_matches_bash_allowlist(command, self.bash_allowlist):
            return True, "", {"reason": "allowlist_match", "risk": risk}

        if not callable(self.approval_callback):
            return (
                False,
                "bash: command blocked by bash policy: no matching bash_allowlist rule "
                "and no approval callback is available; nothing was run",
                {"reason": "no_approval_callback", "risk": risk},
            )

        context = {
            "tool": "bash",
            "command": command,
            "timeout_s": timeout_s,
            "workdir": str(workdir),
            "risk": risk,
        }
        try:
            decision = self.approval_callback("bash", context)
        except Exception as exc:  # fail closed: a broken approver must not authorize execution
            return (
                False,
                f"bash: command blocked by bash policy: approval callback failed "
                f"({type(exc).__name__}); nothing was run",
                {"reason": "approval_callback_error", "risk": risk},
            )

        if isinstance(decision, dict):
            approved = decision.get("approved") is True
            fallback = "user_approved" if approved else "approval_denied"
            user_detail = str(decision.get("reason") or fallback)
            journal_reason = str(decision.get("code") or user_detail)
        else:
            approved = bool(decision)
            user_detail = "user approved" if approved else "approval denied"
            journal_reason = "user_approved" if approved else "approval_denied"
        if approved:
            return True, "", {"reason": journal_reason, "risk": risk}
        if journal_reason in {"approval_denied", "user_denied"}:
            user_detail = "approval denied"
        return (
            False,
            f"bash: command blocked by bash policy: {user_detail}; nothing was run",
            {"reason": journal_reason, "risk": risk},
        )

    def run_bash(self, args: dict) -> str:
        """上游 _bash 的同构实现：参数校验 → 策略授权 → 起进程组 → 超时杀组 → 中间截断 → 尾部状态。"""
        from .result_isolation import strip_invisible

        cmd = str(args.get("command") or "")
        raw_timeout = args.get("timeout_s")
        if raw_timeout is None:
            raw_timeout = self.cfg.get("bash_timeout_s") or 120
        try:
            timeout = int(float(raw_timeout))
        except (TypeError, ValueError):
            return f"bash: timeout_s must be a number of seconds, got {json.dumps(raw_timeout)[:200]}; nothing was run"
        if timeout < 1 or timeout > 86400:
            return f"bash: timeout_s must be between 1 and 86400 seconds, got {timeout}; nothing was run"
        if not cmd.strip():
            return "bash: empty command; nothing was run"

        workdir = Path(self.cfg.get("workdir") or ".").expanduser().resolve()
        authorized, denial, auth_meta = self._authorize_bash(cmd.strip(), timeout, workdir)
        if not authorized:
            self.journal(
                "tool_blocked",
                tool="bash",
                reason=auth_meta.get("reason", "bash_policy_denied"),
                risk=auth_meta.get("risk"),
                approval_mode=self.bash_approval_mode,
            )
            return denial

        workdir.mkdir(parents=True, exist_ok=True)
        outdir = self.root / "log" / "outputs"
        outdir.mkdir(parents=True, exist_ok=True)
        outfile = outdir / f"bash_{int(time.time() * 1000)}.log"

        t0 = time.time()
        killed = False
        with open(outfile, "wb") as f:
            f.write(f"$ {cmd}\n".encode())
            f.flush()
            proc = subprocess.Popen(
                ["bash", "-lc", cmd], cwd=str(workdir), stdout=f,
                stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True,
            )
            try:
                rc = proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                killed = True
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
                rc = proc.wait()
        dur = time.time() - t0
        text = outfile.read_text(encoding="utf-8", errors="replace")
        if text.startswith("$ " + cmd):
            text = text.split("\n", 1)[1] if "\n" in text else ""
        shown = strip_invisible(
            truncate_middle(text, int(self.cfg.get("tool_output_max_chars") or 40000), str(outfile))
        )
        tail = f"[killed after {timeout}s timeout]" if killed else f"[exit {rc}, {dur:.1f}s]"
        self.journal("tool_result", tool="bash", exit_code=rc, killed=killed,
                     duration_s=round(dur, 2), chars=len(text))
        return (shown.rstrip("\n") + "\n" if shown.strip() else "") + tail

    # ---- 主循环 --------------------------------------------------------------
    def run(self, task: str, client, meter: TurnMeter | None = None, on_turn=None) -> dict:
        """一轮一调用；模型不调工具即收尾。返回 {status, reply, turns, cost, transcript_path}。"""
        from .guard import scan_inbound
        from .output_privacy import scrub_text

        meter = meter or TurnMeter(
            window_tokens=int(self.cfg.get("context_window") or 0),
            max_cost_usd=self.cfg.get("max_cost_usd"),
            max_turns=self.cfg.get("max_turns"),
            model_tier=str(self.cfg.get("model_tier") or "frontier"),
        )
        messages = self.load_transcript()
        if messages and messages[0].get("role") == "user" and messages[0].get("content") == "$resume$":
            messages = messages[1:]
        if not messages:
            messages = [{"role": "user", "content": task}]
        if messages[0].get("role") != "system":          # 上游 prompt.md → system
            messages.insert(0, {"role": "system", "content": self.system_prompt()})
        # L1 入模前扫描：命中语法噪音或 Persona Lock 强信号即终止，不送入模型。
        inbound = scan_inbound(task)
        if not inbound["ok"]:
            self.journal("input_blocked", stage=inbound["stage"], reason=inbound["reason"])
            return self._finish("blocked:input", inbound["reason"] or "input rejected", meter)
        self.intent_sidecar = self._observe_intent(task)
        if self.intent_sidecar is not None:
            self.journal("intent_sidecar", **self.intent_sidecar)
        last = ""
        while True:
            stop, why = meter.should_stop()
            if stop:
                self.journal("stop", reason=why)
                return self._finish("stopped:" + why, last, meter)
            msgs = self.load_transcript() if meter.snap.turn else messages   # 采纳外部编辑
            if not msgs or not self.tool_pairing_ok(msgs):
                if msgs:
                    self.journal("transcript_rejected", error="tool_calls without matching results")
                msgs = messages
            resp = client.complete(msgs, tools=[bash_tool_spec()])
            reply = resp.get("content") or ""
            calls = resp.get("tool_calls") or []
            assistant = {"role": "assistant", "content": reply}
            if calls:
                assistant["tool_calls"] = calls
            msgs.append(assistant)
            if not calls:
                last = reply
                clean_reply, hits = scrub_text(last)
                if hits:
                    self.journal("output_redacted", kinds=hits)
                self.save_transcript(msgs)
                meter.observe(context_tokens=int(resp.get("context_tokens") or 0),
                              input_tokens=int(resp.get("input_tokens") or 0),
                              cached_tokens=int(resp.get("cached_tokens") or 0),
                              output_tokens=int(resp.get("output_tokens") or 0),
                              cost_usd=resp.get("cost_usd"))
                self.journal("turn", turn=meter.snap.turn, calls=0, status=meter.status_line())
                return self._finish("done", clean_reply, meter)

            for call in calls:
                name = (call.get("function") or {}).get("name") or call.get("name") or ""
                raw_args = (call.get("function") or {}).get("arguments") or call.get("arguments") or "{}"
                try:
                    args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                except json.JSONDecodeError as e:
                    args, bad = {}, f"bad arguments JSON: {e}"
                else:
                    bad = ""
                if name != "bash":
                    result = f"{name or 'tool'}: unknown tool; nothing was run"
                elif bad:
                    result = f"bash: {bad}; nothing was run"
                else:
                    result = self.run_bash(args)
                msgs.append({"role": "tool", "tool_call_id": call.get("id") or call.get("call_id") or "",
                             "content": result})
            meter.observe(context_tokens=int(resp.get("context_tokens") or 0),
                          input_tokens=int(resp.get("input_tokens") or 0),
                          cached_tokens=int(resp.get("cached_tokens") or 0),
                          output_tokens=int(resp.get("output_tokens") or 0),
                          cost_usd=resp.get("cost_usd"))
            if self.cfg.get("status_line", True):
                msgs.append({"role": "user", "content": meter.status_line()})
            self.save_transcript(msgs)
            messages = msgs
            self.journal("turn", turn=meter.snap.turn, calls=len(calls), status=meter.status_line())
            if on_turn:
                on_turn(meter.snap)

    def _finish(self, status: str, reply: str, meter: TurnMeter) -> dict:
        self.result_path.write_text(f"# {status}\n\n{reply}\n", encoding="utf-8")
        return {"status": status, "reply": reply, "turns": meter.snap.turn,
                "cost_usd": meter.snap.cost_usd, "transcript_path": str(self.transcript_path)}


class OpenAIChatClient:
    """OpenAI `/chat/completions` 的最小客户端（stdlib urllib，无第三方 SDK）。"""

    def __init__(self, base_url: str, api_key: str = "", model: str = "",
                 timeout: float = 300.0, transport=None) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY", "")
        self.model = model
        self.timeout = timeout
        self.transport = transport        # 测试注入：callable(url, payload, headers) -> dict

    def _post(self, url: str, payload: dict, headers: dict) -> dict:
        if self.transport:
            return self.transport(url, payload, headers)
        req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"HTTP {e.code}: {e.read()[:500]!r}") from e

    def complete(self, messages: list[dict], tools: list[dict]) -> dict:
        payload = {"model": self.model, "messages": messages, "tools": tools, "stream": False}
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        data = self._post(f"{self.base_url}/chat/completions", payload, headers)
        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        usage = data.get("usage") or {}
        cached = ((usage.get("prompt_tokens_details") or {}).get("cached_tokens")) or 0
        return {
            "content": msg.get("content") or "",
            "tool_calls": msg.get("tool_calls") or [],
            "input_tokens": usage.get("prompt_tokens") or 0,
            "cached_tokens": cached,
            "output_tokens": usage.get("completion_tokens") or 0,
            "context_tokens": usage.get("prompt_tokens") or 0,
            "cost_usd": usage.get("cost_usd"),
        }
