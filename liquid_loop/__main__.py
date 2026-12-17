"""liquid CLI 入口：转发到 cli.main。

## 输入 / 输出槽位
- 执行 ``python3 -m liquid_loop`` 时调用 ``cli.main()``。

## 现行判定条件
- 仅入口转发，无独立判定逻辑。

## 历史与边界依据
- CLI 命令实现位于 liquid_loop/cli.py。
"""
from .cli import main

if __name__ == "__main__":
    main()
