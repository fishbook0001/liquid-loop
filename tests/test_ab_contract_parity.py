"""投喂闸门与核心判据的一致性守卫。

feed_junshi.py 保持零依赖，内联了一份符号检验的镜像；核心 ab_adaptive 是权威。
本测试钉住两者对同一组 deltas 给出同一判决，防止镜像漂移。
junshi 仓不在同机时自动跳过（core 可独立部署）。
"""

import importlib.util
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from liquid_loop.ab_adaptive import adaptive_judge   # noqa: E402

FEED = Path(__file__).resolve().parents[2] / "junshi" / "feed_junshi.py"

CASES = [
    [1, 1, 1, 1, 1],
    [1, 1, 1, 1, -1],
    [0, 0, 0, 0, 0],
    [-1, -1, -1, -1, -1],
    [1, 0, 1, -1, 1],
    [1] * 30 + [-1] * 10,
    [1, 1, 1, 1, 1, 1, 1, -1, -1],
]


@pytest.mark.skipif(not FEED.exists(), reason="junshi 仓不在同机")
def test_feed_mirror_matches_core():
    spec = importlib.util.spec_from_file_location("feed_junshi_parity", FEED)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    for deltas in CASES:
        core = adaptive_judge(deltas)["decision"]
        feed = mod._adaptive_ab_verdict(deltas)[0]
        assert core == feed, f"判决漂移: {deltas} core={core} feed={feed}"
