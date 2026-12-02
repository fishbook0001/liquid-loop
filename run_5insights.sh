#!/bin/bash
# 液环 5insights API 隔离启动器
# 根因(2026-11-02): launchd KeepAlive + Python daemon 线程冲突→PID 漂移→exit 1
# 修复: 去掉 KeepAlive, RunAtLoad=true 单发启动
# 历史: 解释器硬约束 Python>=3.10 (storage.py PEP 604), 锁 3.14.5 与 8790 同版本

export PYTHONPATH=/Users/feixubuke/liquid-loop
export PYTHONUNBUFFERED=1
cd /Users/feixubuke/liquid-loop

exec /opt/homebrew/bin/python3.14 \
    /Users/feixubuke/liquid-loop/liquid_loop_5insights_api.py \
    --host 127.0.0.1 --port 8791
