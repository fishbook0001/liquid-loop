#!/bin/bash
# liquid_auto.sh — 液环主动巡检(路线A:cron+阈值,零LLM零依赖)
set -e
export PATH="/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/usr/bin:/bin:$PATH"
export PYTHONPATH="/Users/feixubuke/liquid-loop:$PYTHONPATH"

LOG_DIR="$HOME/.liquidloop/logs"
mkdir -p "$LOG_DIR"
TS=$(date +%Y-%m-%d_%H%M)
LOG_FILE="$LOG_DIR/auto_$TS.log"
STATE="$HOME/.liquidloop/memory"

echo "━━━ 液环主动巡检 $TS ━━━" >> "$LOG_FILE"

# ── 规则1: CPE>15 → 推送简报 ── [2026-10-28 已关闭简报推送，仅保留统计]
CPE_RAW=$(cd "$STATE" && python3 -m liquid_loop cpe-status 2>/dev/null | grep "活跃侵蚀告警" | grep -oE '[0-9]+' | head -1 || echo "0")
CPE_COUNT=$(echo "$CPE_RAW" | tr -d '[:space:]')
echo "[规则1] CPE=${CPE_COUNT}条(原始=${CPE_RAW}) [简报推送已关闭]" >> "$LOG_FILE"
# 推送已按用户要求关闭(2026-10-28)，不再生成桌面液环简报
# if [ "${CPE_COUNT:-0}" -gt 15 ] 2>/dev/null; then
#     (cd "$STATE" && python3 -m liquid_loop proactive-briefing --deliver >> "$LOG_FILE" 2>&1 && echo "[规则1] 推送OK" >> "$LOG_FILE" || echo "[规则1] 推送FAIL" >> "$LOG_FILE")
# else
#     echo "[规则1] CPE<15,跳过" >> "$LOG_FILE"
# fi

# ── 规则2: 空陈旧锚点→归档 ──
python3 -c "
import sys; sys.path.insert(0, '/Users/feixubuke/liquid-loop')
from liquid_loop.storage import load, save
s = load('$STATE')
n = 0
for a in s.anchors:
    ev_ct = sum(1 for e in s.evidences if e.anchor_id == a.id)
    if a.staleness_score > 0.7 and ev_ct == 0:
        a.staleness_score = 0.0; a.cognitive_stage = 'crystallized'; a.value_density = 'low'; n += 1
if n: save(s, '$STATE'); print(f'[规则2] 归档{n}个空旧锚')
" >> "$LOG_FILE" 2>&1 || true

# ── 规则3: 快照 ──
(cd "$STATE" && python3 -m liquid_loop snapshot >> "$LOG_FILE" 2>&1 || true)

# ── 规则4: 三动作面 manifest 自检（蒸馏 RoboAgentLab，军师 #03）──
python3 - "$LOG_FILE" <<'PY' >> "$LOG_FILE" 2>&1 || true
import json, sys, urllib.request
from pathlib import Path
log = sys.argv[1]
try:
    with urllib.request.urlopen("http://127.0.0.1:8790/manifest", timeout=5) as r:
        d = json.load(r)
    eq = d["equiv"]
    print(f"[规则4] surface_equiv={eq['ok']} tools={eq['total']} mismatches={eq['mismatches']}")
    Path.home().joinpath(".liquidloop/agentic_manifest.json").write_text(
        json.dumps(d["manifest"], ensure_ascii=False, indent=2))
    if not eq["ok"]:
        with open(Path.home() / ".liquidloop/agentic_alerts.log", "a") as f:
            f.write(f"surface-equivalence FAIL: {eq['mismatches']}\n")
except Exception as e:
    print(f"[规则4] manifest 自检跳过（服务不可达或异常）: {type(e).__name__}: {e}")
PY

# ── 清理 ──
ls -t "$LOG_DIR"/auto_*.log 2>/dev/null | tail -n +21 | xargs rm -f 2>/dev/null || true
echo "[完成] $(date '+%Y-%m-%d %H:%M')" >> "$LOG_FILE"
