"""技术同义归一：给语义层补上 24M 模型不具备的领域知识。

为什么需要这一层：
  C16 两侧「staging / 预发布」「tag / 标记版本」「用例 / 测试」「发布 / 上线」是同一套东西
  的两种叫法。bge-small（24M）没有这类技术词典知识，只能给 0.7130，判不出来。
  这不是算法问题，是知识问题——只能靠词表注入，靠换更大模型是浪费算力。

实现要点：必须**单遍**替换。若按词条逐个 sub，「预发布环境」会先变「预发布」，
再被「预发」二次命中成「预发布布」。用一次 alternation + 长串优先即可杜绝。

设计边界：
  只收技术语境里确实等价的写法，不收近义词。词表错一组，就会把两条不同规则判成
  同一条并覆盖掉，代价不可逆。宁可少收。「报告 / 文书」这类不等价的故意不收。
"""

from __future__ import annotations

import re

SYNONYMS: dict[str, list[str]] = {
    "发布": ["上线", "上线流程", "发版", "release"],
    "预发布": ["staging", "stage", "预发布环境", "暂存环境", "预发"],
    "标记版本": ["打 tag", "打tag", "tag", "标签版本"],
    "测试": ["用例", "测试用例", "全量测试", "完整用例"],
    "重试": ["retry", "重新尝试"],
    "回滚": ["rollback", "回退事务"],
    "超时": ["timeout"],
    "进程": ["process"],
    "服务": ["service", "daemon", "守护进程"],
    "备份": ["backup"],
    "校验": ["验证", "check"],
    "配置": ["config"],
    "日志": ["log", "运行日志"],
    "接口": ["api"],
    "依赖": ["deps", "dependency"],
    "仓库": ["repo", "repository", "代码仓库"],
    "提交": ["commit"],
    "分支": ["branch"],
    "合并": ["merge"],
    "构建": ["build"],
    "部署": ["deploy", "deployment"],
    "目录": ["folder", "文件夹"],
    "删除": ["rm", "移除"],
    "内存": ["RAM"],
    "磁盘": ["disk", "硬盘"],
    "消息": ["message", "msg"],
}

# form(lower) -> canonical
_FORMS: dict[str, str] = {}
for _canon, _lst in SYNONYMS.items():
    _FORMS[_canon.lower()] = _canon
    for _f in _lst:
        _FORMS[_f.lower()] = _canon

# 长串优先，保证「预发布环境」先于「预发布」「预发」被匹配
_KEYS = sorted(_FORMS, key=len, reverse=True)
_PAT = re.compile("|".join(re.escape(k) for k in _KEYS), re.I)


def normalize(text: str) -> str:
    """把同义写法收敛到规范词。幂等：单遍替换，结果不会被二次命中。"""
    return _PAT.sub(lambda m: _FORMS[m.group(0).lower()], text)


if __name__ == "__main__":
    samples = [
        "发布前必须先在 staging 跑一遍完整用例，全部通过才允许打 tag",
        "上线流程：先在预发布环境跑全量测试，通过后才允许标记版本",
        "数据库连接超时是 5 秒，超时直接回滚事务",
        "HTTP 客户端超时是 5 秒，超时直接重试一次",
    ]
    for s in samples:
        n = normalize(s)
        print(f"{s}\n  → {n}")
        assert normalize(n) == n, "不幂等"
    print("幂等性 OK")