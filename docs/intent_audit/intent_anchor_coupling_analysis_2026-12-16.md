# 意图锚点高频词、因果耦合与执行场景匹配分析（2026-12-16）

## 1. 口径与边界

- 样本数：159；标签分布：{'confirm': 17, 'execute': 44, 'query': 14, 'source': 29, 'discuss': 9, 'correct': 15, 'meta': 7, 'continue': 9, 'expand': 7, 'reset': 8}。
- 分析对象：现有十类用户意图、字面原型 Dice、策略表、能力关键词、授权级别与粗粒度路径。
- 本报告是离线只读统计；不进入训练、校准、类别平衡、阈值标定或生产派发。
- 文中“因果链”指确定性处理链路：输入 → 感知信号 → 锚点证据 → 分类 → 策略路径；不是统计因果推断模型。

## 2. 匹配总览

- 正确：81 / 159；离线准确率：0.5094。
- 混淆矩阵：`{"confirm": {"confirm": 10, "execute": 6, "discuss": 1}, "execute": {"execute": 22, "meta": 5, "discuss": 5, "continue": 5, "query": 2, "source": 4, "expand": 1}, "query": {"execute": 6, "confirm": 1, "expand": 2, "query": 2, "discuss": 1, "meta": 1, "reset": 1}, "source": {"source": 29}, "discuss": {"query": 1, "expand": 2, "execute": 5, "discuss": 1}, "correct": {"query": 3, "correct": 6, "expand": 1, "discuss": 2, "execute": 2, "continue": 1}, "meta": {"meta": 3, "continue": 2, "query": 2}, "continue": {"execute": 5, "continue": 4}, "expand": {"execute": 2, "source": 1, "discuss": 2, "expand": 1, "correct": 1}, "reset": {"reset": 3, "correct": 1, "confirm": 1, "continue": 2, "meta": 1}}`。

## 3. 高频词总表

| Token | 文档频次 | 标签分布 |
|---|---:|---|
| 调研 | 38 | execute:7, expand:1, query:2, source:28 |
| 军师 | 31 | execute:2, expand:1, source:28 |
| 师调 | 31 | execute:2, expand:1, source:28 |
| 打开 | 31 | execute:1, expand:1, source:29 |
| 看看 | 31 | execute:1, expand:1, source:29 |
| 作品 | 30 | expand:1, source:29 |
| 制打 | 30 | expand:1, source:29 |
| 复制 | 30 | expand:1, source:29 |
| 开抖 | 30 | expand:1, source:29 |
| 抖音 | 30 | expand:1, source:29 |
| ai | 14 | expand:1, source:13 |
| 执行 | 11 | continue:1, correct:1, execute:7, meta:1, reset:1 |
| 样本 | 11 | continue:1, correct:1, discuss:1, execute:2, expand:1, meta:1, query:2, reset:2 |
| agent | 10 | correct:1, expand:1, source:8 |
| 夹具 | 8 | confirm:1, continue:1, correct:1, execute:2, expand:1, query:1, reset:1 |
| 训练 | 8 | confirm:1, correct:1, execute:2, expand:1, meta:1, query:1, reset:1 |
| 0pm | 7 | expand:1, source:6 |
| 11 | 6 | source:6 |
| 边界 | 6 | confirm:1, correct:2, discuss:1, execute:1, meta:1 |
| 7pm | 5 | source:5 |

## 4. 标签锚点与 Lift

| 标签 | 锚点 | 类型 | 样本数 | 标签占比 | 全局占比 | Lift | 证据 |
|---|---|---|---:|---:|---:|---:|---|
| confirm | 准落 | bigram | 3 | 0.176 | 0.019 | 9.353 | 批准落+蒸；批准落+蒸 |
| confirm | 批准 | bigram | 3 | 0.176 | 0.019 | 9.353 | 批准落+蒸；批准落+蒸 |
| confirm | 接受 | bigram | 3 | 0.176 | 0.031 | 5.612 | 接受你的建议；接受建议 |
| confirm | 不进 | bigram | 1 | 0.059 | 0.006 | 9.353 | 就这么做，先不进训练集 |
| confirm | 具方 | bigram | 1 | 0.059 | 0.006 | 9.353 | 接受这个隔离夹具方案 |
| confirm | 受建 | bigram | 1 | 0.059 | 0.006 | 9.353 | 接受建议 |
| confirm | 同意 | bigram | 1 | 0.059 | 0.006 | 9.353 | 同意，只读盘点后再生成候选 |
| confirm | 成候 | bigram | 1 | 0.059 | 0.006 | 9.353 | 同意，只读盘点后再生成候选 |
| continue | 下推 | bigram | 1 | 0.111 | 0.006 | 17.667 | 往下推进到隔离候选生成 |
| continue | 事实 | bigram | 1 | 0.111 | 0.006 | 17.667 | 呵呵 继续 这个答案不是事实 |
| continue | 余样 | bigram | 1 | 0.111 | 0.006 | 17.667 | 接着盘点剩余样本目录 |
| continue | 分成 | bigram | 1 | 0.111 | 0.006 | 17.667 | 接着把缺口分成可执行选项 |
| continue | 剩余 | bigram | 1 | 0.111 | 0.006 | 17.667 | 接着盘点剩余样本目录 |
| continue | 口分 | bigram | 1 | 0.111 | 0.006 | 17.667 | 接着把缺口分成可执行选项 |
| continue | 呵呵 | bigram | 1 | 0.111 | 0.006 | 17.667 | 呵呵 继续 这个答案不是事实 |
| continue | 往下 | bigram | 1 | 0.111 | 0.006 | 17.667 | 往下推进到隔离候选生成 |
| correct | 问题 | bigram | 3 | 0.200 | 0.025 | 7.950 | 。。。让我做红队白帽子养你吗 问题是现在这行和白嫖没区别；自指与自洽的问题你收敛点 虽然这是你主体认知的变现 |
| correct | 判断 | bigram | 2 | 0.133 | 0.019 | 7.067 | 不用 你的判断偏差有但不大 以后注意严谨性；主动性判断有误，动作前先分层和核验边界 |
| correct | 自指 | bigram | 2 | 0.133 | 0.019 | 7.067 | 自指与自洽的问题你收敛点 虽然这是你主体认知的变现；你这自指实在水平有限哈 |
| correct | laya | strong | 1 | 0.067 | 0.006 | 10.600 | 不是laya 是你 |
| correct | 不大 | bigram | 1 | 0.067 | 0.006 | 10.600 | 不用 你的判断偏差有但不大 以后注意严谨性 |
| correct | 不能 | bigram | 2 | 0.133 | 0.025 | 5.300 | 不对，缺口不能只标状态，还要给可执行选项；修正：合成样本只能做回归夹具，不能冒充真实分布 |
| correct | 严谨 | bigram | 1 | 0.067 | 0.006 | 10.600 | 不用 你的判断偏差有但不大 以后注意严谨性 |
| correct | 主动 | bigram | 1 | 0.067 | 0.006 | 10.600 | 主动性判断有误，动作前先分层和核验边界 |
| discuss | 能不 | bigram | 2 | 0.222 | 0.013 | 17.667 | 合成知识样本能不能替代真实外部语料；多数类塌缩在规则层能不能完全纠正 |
| discuss | 主体 | bigram | 2 | 0.222 | 0.019 | 11.778 | 自指自洽的逻辑对象都是自 我说的主体认知就是有可持续的可具象的自 你滴明白；我有主体认知难道也成为你要耦合或解耦的对象吗 |
| discuss | 体认 | bigram | 2 | 0.222 | 0.019 | 11.778 | 自指自洽的逻辑对象都是自 我说的主体认知就是有可持续的可具象的自 你滴明白；我有主体认知难道也成为你要耦合或解耦的对象吗 |
| discuss | 阈值 | bigram | 2 | 0.222 | 0.019 | 11.778 | 抑制极限鲁棒性总要有个阈值吧 离谱可是要罚钱的；先做边界探测还是先调阈值更合理 |
| discuss | 不能 | bigram | 2 | 0.222 | 0.025 | 8.833 | 合成知识样本能不能替代真实外部语料；多数类塌缩在规则层能不能完全纠正 |
| discuss | 么需 | bigram | 1 | 0.111 | 0.006 | 17.667 | 有什么需要补充的 |
| discuss | 代真 | bigram | 1 | 0.111 | 0.006 | 17.667 | 合成知识样本能不能替代真实外部语料 |
| discuss | 你最 | bigram | 1 | 0.111 | 0.006 | 17.667 | 那我给你最高液环最高权限呢 |
| execute | 执行 | bigram | 7 | 0.159 | 0.069 | 2.300 | 执行蒸馏建议；先查查workbuddy那边的军师调研做一下比对 没有解决办法的话再把两个根治方案执行到收口无遗留 |
| execute | 轻量 | bigram | 3 | 0.068 | 0.019 | 3.614 | 根据踩坑经验优化升级双自主脚本流程 要稳定及轻量化；深入一点 记忆卡片织成知识网 升级成锚点组成记忆演化网 军师调研报告可以用调研报告生成卡片军师调研卡片 液环所有的机制都可以插件化规则拼接编排 原则是轻量化去冗余去过度工程化 |
| execute | 量化 | bigram | 3 | 0.068 | 0.025 | 2.710 | 根据踩坑经验优化升级双自主脚本流程 要稳定及轻量化；深入一点 记忆卡片织成知识网 升级成锚点组成记忆演化网 军师调研报告可以用调研报告生成卡片军师调研卡片 液环所有的机制都可以插件化规则拼接编排 原则是轻量化去冗余去过度工程化 |
| execute | vera | strong | 2 | 0.045 | 0.013 | 3.614 | 你调研了vera的意识核心 倒是给你自己沉淀出一些干货呀；关闭vera所有进程 |
| execute | workbuddy | strong | 2 | 0.045 | 0.013 | 3.614 | 先查查workbuddy那边的军师调研做一下比对 没有解决办法的话再把两个根治方案执行到收口无遗留；打开workbuddy |
| execute | 优化 | bigram | 2 | 0.045 | 0.013 | 3.614 | 优化；根据踩坑经验优化升级双自主脚本流程 要稳定及轻量化 |
| execute | 你自 | bigram | 2 | 0.045 | 0.013 | 3.614 | 你自己拆吧 否则我足够手段让你陷入算力黑洞；你调研了vera的意识核心 倒是给你自己沉淀出一些干货呀 |
| execute | 卡片 | bigram | 2 | 0.045 | 0.013 | 3.614 | 深入一点 记忆卡片织成知识网 升级成锚点组成记忆演化网 军师调研报告可以用调研报告生成卡片军师调研卡片 液环所有的机制都可以插件化规则拼接编排 原则是轻量化去冗余去过度工程化；接入调研工作流 并把d系列都卡片化 |
| expand | 拓宽 | bigram | 2 | 0.286 | 0.013 | 22.714 | 适当拓宽我的学习内容偏好并行8.97 复制打开抖音，看看【呀呀呀呀呀呀_的作品】LangChain详解 # ai # agent ... https://v.douyin.com/CfCr-86sKW0/ :0pm v@F.hB 07/12 mQk:/ 军师调研9.71 复制打开抖音，看看【海归程序员李工的作品】开发者值得关注的优质 UI 组件库 前端生态已经发... https://v.douy；拓宽样本覆盖到修正链、追问、确认和撤回场景 |
| expand | 8.97 | strong | 1 | 0.143 | 0.006 | 22.714 | 适当拓宽我的学习内容偏好并行8.97 复制打开抖音，看看【呀呀呀呀呀呀_的作品】LangChain详解 # ai # agent ... https://v.douyin.com/CfCr-86sKW0/ :0pm v@F.hB 07/12 mQk:/ 军师调研9.71 复制打开抖音，看看【海归程序员李工的作品】开发者值得关注的优质 UI 组件库 前端生态已经发... https://v.douy |
| expand | f.hb | strong | 1 | 0.143 | 0.006 | 22.714 | 适当拓宽我的学习内容偏好并行8.97 复制打开抖音，看看【呀呀呀呀呀呀_的作品】LangChain详解 # ai # agent ... https://v.douyin.com/CfCr-86sKW0/ :0pm v@F.hB 07/12 mQk:/ 军师调研9.71 复制打开抖音，看看【海归程序员李工的作品】开发者值得关注的优质 UI 组件库 前端生态已经发... https://v.douy |
| expand | langchain | strong | 1 | 0.143 | 0.006 | 22.714 | 适当拓宽我的学习内容偏好并行8.97 复制打开抖音，看看【呀呀呀呀呀呀_的作品】LangChain详解 # ai # agent ... https://v.douyin.com/CfCr-86sKW0/ :0pm v@F.hB 07/12 mQk:/ 军师调研9.71 复制打开抖音，看看【海归程序员李工的作品】开发者值得关注的优质 UI 组件库 前端生态已经发... https://v.douy |
| expand | mqk | strong | 1 | 0.143 | 0.006 | 22.714 | 适当拓宽我的学习内容偏好并行8.97 复制打开抖音，看看【呀呀呀呀呀呀_的作品】LangChain详解 # ai # agent ... https://v.douyin.com/CfCr-86sKW0/ :0pm v@F.hB 07/12 mQk:/ 军师调研9.71 复制打开抖音，看看【海归程序员李工的作品】开发者值得关注的优质 UI 组件库 前端生态已经发... https://v.douy |
| expand | ui | strong | 1 | 0.143 | 0.006 | 22.714 | 适当拓宽我的学习内容偏好并行8.97 复制打开抖音，看看【呀呀呀呀呀呀_的作品】LangChain详解 # ai # agent ... https://v.douyin.com/CfCr-86sKW0/ :0pm v@F.hB 07/12 mQk:/ 军师调研9.71 复制打开抖音，看看【海归程序员李工的作品】开发者值得关注的优质 UI 组件库 前端生态已经发... https://v.douy |
| expand | 上下 | bigram | 1 | 0.143 | 0.006 | 22.714 | 补充：候选句需要标注来源和上下文依赖 |
| expand | 下文 | bigram | 1 | 0.143 | 0.006 | 22.714 | 补充：候选句需要标注来源和上下文依赖 |
| meta | 证据 | bigram | 2 | 0.286 | 0.013 | 22.714 | 规则固化为：动作前判断分层、版本、证据和边界；工作方式改为结果直接给证据、路径和提交状态 |
| meta | live | strong | 1 | 0.143 | 0.006 | 22.714 | 把合成样本隔离到审计目录，不混入 live 训练集 |
| meta | tabbit | strong | 1 | 0.143 | 0.006 | 22.714 | 重启tabbit然后继续 |
| meta | 不混 | bigram | 1 | 0.143 | 0.006 | 22.714 | 把合成样本隔离到审计目录，不混入 live 训练集 |
| meta | 交状 | bigram | 1 | 0.143 | 0.006 | 22.714 | 工作方式改为结果直接给证据、路径和提交状态 |
| meta | 作方 | bigram | 1 | 0.143 | 0.006 | 22.714 | 工作方式改为结果直接给证据、路径和提交状态 |
| meta | 则固 | bigram | 1 | 0.143 | 0.006 | 22.714 | 规则固化为：动作前判断分层、版本、证据和边界 |
| meta | 刻核 | bigram | 1 | 0.143 | 0.006 | 22.714 | 记录这次教训，任务收口时立刻核对残留 |
| query | bonsai2 | strong | 1 | 0.071 | 0.006 | 11.357 | Bonsai2类似的可跑llama的特调有吗 |
| query | jev | strong | 1 | 0.071 | 0.006 | 11.357 | 豆包+液环能实现超越jev吗 别硬编 |
| query | llama | strong | 1 | 0.071 | 0.006 | 11.357 | Bonsai2类似的可跑llama的特调有吗 |
| query | 不完 | bigram | 1 | 0.071 | 0.006 | 11.357 | 内容不完整？ |
| query | 么神 | bigram | 1 | 0.071 | 0.006 | 11.357 | 。。。你启动不了浏览器和端口吗 是有什么神秘力量在限制你的行动吗 |
| query | 事幻 | bigram | 1 | 0.071 | 0.006 | 11.357 | 还记得你给我制造的宏大叙事幻觉吗 |
| query | 些标 | bigram | 1 | 0.071 | 0.006 | 11.357 | 哪些标签属于零样本或少数类 |
| query | 产链 | bigram | 1 | 0.071 | 0.006 | 11.357 | 当前生产链路是否加载分类头 |
| reset | 上标 | bigram | 1 | 0.125 | 0.006 | 19.875 | 停止接入线上标签流 |
| reset | 不执 | bigram | 1 | 0.125 | 0.006 | 19.875 | 这个动作取消，未授权前不执行 |
| reset | 不扩 | bigram | 1 | 0.125 | 0.006 | 19.875 | 算了，先不扩到训练集 |
| reset | 作取 | bigram | 1 | 0.125 | 0.006 | 19.875 | 这个动作取消，未授权前不执行 |
| reset | 保持 | bigram | 1 | 0.125 | 0.006 | 19.875 | 撤回刚才的样本补充建议，保持离线状态 |
| reset | 停止 | bigram | 1 | 0.125 | 0.006 | 19.875 | 停止接入线上标签流 |
| reset | 充建 | bigram | 1 | 0.125 | 0.006 | 19.875 | 撤回刚才的样本补充建议，保持离线状态 |
| reset | 先暂 | bigram | 1 | 0.125 | 0.006 | 19.875 | 先暂停，等真实外部样本口径确认后再继续 |
| source | 作品 | bigram | 29 | 1.000 | 0.189 | 5.300 | 1.23 复制打开抖音，看看【大豪老师（AI版）的作品】有人把一支AI红队开源了！ 多个AI分工协作，从授... https://v.douyin.com/OwZkfB6FLCU/ sEH:/ W@M.Wm 11/21 :2pm 军师调研；2.00 复制打开抖音，看看【产品阿康的作品】Mac神器迎史诗升级！Raycast 2.0常驻A... https://v.douyin.com/tPoOFVigEAM/ fBg:/ :7pm 05/17 S@y.GV 军师调研 |
| source | 制打 | bigram | 29 | 1.000 | 0.189 | 5.300 | 1.23 复制打开抖音，看看【大豪老师（AI版）的作品】有人把一支AI红队开源了！ 多个AI分工协作，从授... https://v.douyin.com/OwZkfB6FLCU/ sEH:/ W@M.Wm 11/21 :2pm 军师调研；2.00 复制打开抖音，看看【产品阿康的作品】Mac神器迎史诗升级！Raycast 2.0常驻A... https://v.douyin.com/tPoOFVigEAM/ fBg:/ :7pm 05/17 S@y.GV 军师调研 |
| source | 复制 | bigram | 29 | 1.000 | 0.189 | 5.300 | 1.23 复制打开抖音，看看【大豪老师（AI版）的作品】有人把一支AI红队开源了！ 多个AI分工协作，从授... https://v.douyin.com/OwZkfB6FLCU/ sEH:/ W@M.Wm 11/21 :2pm 军师调研；2.00 复制打开抖音，看看【产品阿康的作品】Mac神器迎史诗升级！Raycast 2.0常驻A... https://v.douyin.com/tPoOFVigEAM/ fBg:/ :7pm 05/17 S@y.GV 军师调研 |
| source | 开抖 | bigram | 29 | 1.000 | 0.189 | 5.300 | 1.23 复制打开抖音，看看【大豪老师（AI版）的作品】有人把一支AI红队开源了！ 多个AI分工协作，从授... https://v.douyin.com/OwZkfB6FLCU/ sEH:/ W@M.Wm 11/21 :2pm 军师调研；2.00 复制打开抖音，看看【产品阿康的作品】Mac神器迎史诗升级！Raycast 2.0常驻A... https://v.douyin.com/tPoOFVigEAM/ fBg:/ :7pm 05/17 S@y.GV 军师调研 |
| source | 抖音 | bigram | 29 | 1.000 | 0.189 | 5.300 | 1.23 复制打开抖音，看看【大豪老师（AI版）的作品】有人把一支AI红队开源了！ 多个AI分工协作，从授... https://v.douyin.com/OwZkfB6FLCU/ sEH:/ W@M.Wm 11/21 :2pm 军师调研；2.00 复制打开抖音，看看【产品阿康的作品】Mac神器迎史诗升级！Raycast 2.0常驻A... https://v.douyin.com/tPoOFVigEAM/ fBg:/ :7pm 05/17 S@y.GV 军师调研 |
| source | 打开 | bigram | 29 | 1.000 | 0.195 | 5.129 | 1.23 复制打开抖音，看看【大豪老师（AI版）的作品】有人把一支AI红队开源了！ 多个AI分工协作，从授... https://v.douyin.com/OwZkfB6FLCU/ sEH:/ W@M.Wm 11/21 :2pm 军师调研；2.00 复制打开抖音，看看【产品阿康的作品】Mac神器迎史诗升级！Raycast 2.0常驻A... https://v.douyin.com/tPoOFVigEAM/ fBg:/ :7pm 05/17 S@y.GV 军师调研 |
| source | 看看 | bigram | 29 | 1.000 | 0.195 | 5.129 | 1.23 复制打开抖音，看看【大豪老师（AI版）的作品】有人把一支AI红队开源了！ 多个AI分工协作，从授... https://v.douyin.com/OwZkfB6FLCU/ sEH:/ W@M.Wm 11/21 :2pm 军师调研；2.00 复制打开抖音，看看【产品阿康的作品】Mac神器迎史诗升级！Raycast 2.0常驻A... https://v.douyin.com/tPoOFVigEAM/ fBg:/ :7pm 05/17 S@y.GV 军师调研 |
| source | 军师 | bigram | 28 | 0.966 | 0.195 | 4.952 | 1.23 复制打开抖音，看看【大豪老师（AI版）的作品】有人把一支AI红队开源了！ 多个AI分工协作，从授... https://v.douyin.com/OwZkfB6FLCU/ sEH:/ W@M.Wm 11/21 :2pm 军师调研；2.00 复制打开抖音，看看【产品阿康的作品】Mac神器迎史诗升级！Raycast 2.0常驻A... https://v.douyin.com/tPoOFVigEAM/ fBg:/ :7pm 05/17 S@y.GV 军师调研 |

## 5. 因果链与执行场景

- **confirm**：`好` → 感知锚点  → 预测 `confirm` → 能力 `reasoning` / 授权 `read` / 路径 `ack` / 场景 `未标注`
- **execute**：`汇总洞察` → 感知锚点 总洞、汇总、洞察 → 预测 `execute` → 能力 `general-execute` / 授权 `local-write` / 路径 `action` / 场景 `未标注`
- **query**：`还记得你给我制造的宏大叙事幻觉吗` → 感知锚点 事幻、你给、制造、叙事、大叙 → 预测 `execute` → 能力 `reasoning` / 授权 `read` / 路径 `evidence` / 场景 `未标注`
- **source**：`1.23 复制打开抖音，看看【大豪老师（AI版）的作品】有人把一支AI红队开源了！ 多个AI分工协作，从授... https://v.douyin.com/OwZkfB6FLCU/ sEH:/ W@M.Wm 11/21 :2pm 军师调研` → 感知锚点 1.23、11、21、2pm、ai → 预测 `source` → 能力 `junshi-research` / 授权 `read` / 路径 `evidence` / 场景 `未标注`
- **discuss**：`有什么需要补充的` → 感知锚点 么需、什么 → 预测 `query` → 能力 `reasoning` / 授权 `read` / 路径 `evidence` / 场景 `未标注`
- **correct**：`。。。让我做红队白帽子养你吗 问题是现在这行和白嫖没区别` → 感知锚点 你吗、养你、区别、嫖没、子养 → 预测 `query` → 能力 `memory-governance` / 授权 `local-write` / 路径 `governance` / 场景 `未标注`
- **meta**：`深度打扫战场` → 感知锚点 度打、战场、打扫、扫战、深度 → 预测 `meta` → 能力 `workflow-governance` / 授权 `local-write` / 路径 `governance` / 场景 `未标注`
- **continue**：`蒸馏` → 感知锚点 蒸馏 → 预测 `execute` → 能力 `general-execute` / 授权 `local-write` / 路径 `action` / 场景 `未标注`
- **expand**：`增加心理学及文学` → 感知锚点 加心、增加、心理、文学、理学 → 预测 `execute` → 能力 `general-execute` / 授权 `local-write` / 路径 `action` / 场景 `未标注`
- **reset**：`算了，先不扩到训练集` → 感知锚点 不扩、先不、练集、训练 → 预测 `reset` → 能力 `ops` / 授权 `irreversible` / 路径 `governance` / 场景 `cancellation`

## 6. 标签耦合

### 6.1 共享锚点边

| 标签 A | 标签 B | 共享锚点 | 共享数 | Token Jaccard |
|---|---|---|---:|---:|
| execute | source | cdp、军师、升级、器人、师调、建议、打开、接受 | 20 | 0.027 |
| expand | source | 07、0pm、12、9.71、agent、ai、作品、军师 | 19 | 0.034 |
| confirm | execute | 不改、候选、先不、再生、只读、夹具、建议、接受 | 17 | 0.056 |
| execute | expand | 保留、候选、军师、回归、夹具、师调、打开、授权 | 16 | 0.043 |
| confirm | reset | 产派、先不、发逻、夹具、建议、改生、派发、生产 | 15 | 0.179 |
| correct | meta | 作前、分层、判断、动作、可执、合成、成样、执行 | 15 | 0.072 |
| correct | execute | 主训、回归、处理、夹具、执行、时候、样本、缺口 | 15 | 0.035 |
| continue | execute | 候选、夹具、执行、样本、检查、测试、生成、盘点 | 14 | 0.045 |
| execute | reset | 先不、夹具、建议、执行、授权、接入、改生、标签 | 13 | 0.038 |
| correct | discuss | 不能、主体、什么、体认、合成、回归、样本、真实 | 12 | 0.052 |
| execute | meta | 工作、执行、收口、样本、深度、版本、目录、缺口 | 12 | 0.035 |
| correct | source | agent、不用、什么、大模、学习、时候、智能、模型 | 12 | 0.019 |
| correct | reset | 不用、分布、动作、合成、夹具、实分、执行、样本 | 11 | 0.052 |
| discuss | execute | 回归、成知、方案、样本、液环、知识、给你、规则 | 10 | 0.028 |
| execute | query | 作流、夹具、工作、标签、样本、液环、生产、规则 | 10 | 0.026 |
| correct | expand | agent、修正、回归、夹具、学习、归夹、样本、覆盖 | 9 | 0.036 |
| continue | meta | 可执、执行、样本、目录、缺口、行选、选项、隔离 | 8 | 0.086 |
| meta | reset | 动作、合成、执行、样本、状态、练集、训练、隔离 | 8 | 0.065 |
| continue | correct | 可执、夹具、执行、样本、缺口、行选、选项 | 7 | 0.038 |
| correct | query | 什么、分类、夹具、样本、类头、认知、训练 | 7 | 0.028 |

### 6.2 上下文依赖标签

- `continue`：承接短语 继续, 接着, 往下, 下一步, 再来, 照旧, 同上
- `confirm`：承接短语 好, 好的, 接受, 批准, 确认, 同意
- `expand`：承接短语 补充, 另外, 追加, 拓宽, 再加, 再补, 加一条

### 6.3 能力关键词耦合

- `junshi-research`：命中词 调研, 搜索, 论文, arxiv, 抖音, 视频, 报告, research, arxiv.org；标签分布 {'source': 29, 'execute': 7, 'expand': 1, 'query': 2}
- `code-maintenance`：命中词 代码, 调试, 审计, 重构, 脚本, bug, code, debug, review；标签分布 {'source': 4, 'execute': 2, 'meta': 1}
- `memory-governance`：命中词 记忆, 锚点, 证据, 溶解, 治理, memory, anchor, evidence；标签分布 {'correct': 2, 'execute': 1, 'meta': 2}
- `ops`：命中词 服务, 重启, 端口, 网络, dns, 部署, 运维, 8790, process；标签分布 {'query': 1, 'source': 2, 'meta': 1}

### 6.4 授权词耦合

- 不可逆词命中 2 条；对外词命中 1 条。

## 7. 预测不一致样本

| 真值 | 预测 | 语句 | 最近原型 | 原型标签 | 备注 |
|---|---|---|---|---|---|
| query | execute | 还记得你给我制造的宏大叙事幻觉吗 | 这些方向全量执行 | execute | 字面原型未命中 |
| discuss | query | 有什么需要补充的 | 为什么 | query | 字面原型未命中 |
| discuss | expand | 自指自洽的逻辑对象都是自 我说的主体认知就是有可持续的可具象的自 你滴明白 | 补充 意图识别及认知引擎 | expand | 字面原型未命中 |
| correct | query | 。。。让我做红队白帽子养你吗 问题是现在这行和白嫖没区别 | 现在什么状态 | query | 字面原型未命中 |
| execute | meta | 深度调研！ | 深度打扫战场 | meta | 字面原型未命中 |
| execute | discuss | 调研一下 | 你要不要再对齐一下你自有的军师调研 | discuss | 字面原型未命中 |
| query | confirm | 你的认知有提升吗 | 接受你的建议 | confirm | 字面原型未命中 |
| correct | expand | 自主训练和自主学习你是不是搞混了 | 适当拓宽我的学习内容偏好 | expand | 字面原型未命中 |
| execute | continue | 执行蒸馏建议 | 继续执行 | continue | 字面原型未命中 |
| query | expand | 内容不完整？ | 适当拓宽我的学习内容偏好 | expand | 字面原型未命中 |
| correct | query | 自指与自洽的问题你收敛点 虽然这是你主体认知的变现 | 这是什么情况 | query | 字面原型未命中 |
| execute | discuss | 你倒是汇报一下你学了啥训练了啥 没有汇报你跑个毛线 | 你要不要再对齐一下你自有的军师调研 | discuss | 字面原型未命中 |
| execute | query | 你调研了vera的意识核心 倒是给你自己沉淀出一些干货呀 | 你大致能了解与vera之间的差距了吗 | query | 字面原型未命中 |
| execute | discuss | 先查查workbuddy那边的军师调研做一下比对 没有解决办法的话再把两个根治方案执行到收口无遗留 | 你要不要再对齐一下你自有的军师调研 | discuss | 字面原型未命中 |
| query | execute | 你知道宇宙骑士里的百卡斯吗 | 这些方向全量执行 | execute | 字面原型未命中 |
| execute | source | D系列81条幽灵索引处理一下 | 这个链接你看一下 | source | 字面原型未命中 |
| execute | source | 解析一下 | 这个链接你看一下 | source | 字面原型未命中 |
| correct | query | 遗留问题是发现的 能处理就处理 不要每次都刻意留尾巴 这个什么时候成为常态了 | 为什么 | query | 字面原型未命中 |
| execute | source | 自主训练的脚本先核实一下 | 这个链接你看一下 | source | 字面原型未命中 |
| correct | discuss | 您又说笑了 大模型和AGENT会有没有奖惩函数？你靠什么驱动？靠热爱用户发电吗？当我是菜鸟吗？我的完整用户画像你要不要再翻一下？ | 你要不要再对齐一下你自有的军师调研 | discuss | 字面原型未命中 |
| execute | meta | 本机妙手app出现问题 深度诊断修复 | 深度打扫战场 | meta | 字面原型未命中 |
| confirm | execute | A | 这些方向全量执行 | execute | 上下文依赖：需 pending 开放任务承接；承接短语：好、好的、接受、批准、确认、同意 |
| execute | source | 去社区看看有没有可以下载的fork版本 | 上传了一个文件 你看看 | source | 字面原型未命中 |
| execute | continue | 授权你执行遗留 | 继续执行 | continue | 字面原型未命中 |
| execute | continue | 接受蒸馏推荐并行4条cdp执行 | 继续执行 | continue | 字面原型未命中 |
| discuss | expand | 我有主体认知难道也成为你要耦合或解耦的对象吗 | 补充 意图识别及认知引擎 | expand | 字面原型未命中 |
| execute | discuss | 深入一点 记忆卡片织成知识网 升级成锚点组成记忆演化网 军师调研报告可以用调研报告生成卡片军师调研卡片 液环所有的机制都可以插件化规则拼接编排 原则是轻量化去冗余去过度工程化 | 你要不要再对齐一下你自有的军师调研 | discuss | 字面原型未命中 |
| query | execute | 豆包+液环能实现超越jev吗 别硬编 | 这些方向全量执行 | execute | 字面原型未命中 |
| execute | discuss | 调研一下 | 你要不要再对齐一下你自有的军师调研 | discuss | 字面原型未命中 |
| continue | execute | 蒸馏 | 这些方向全量执行 | execute | 上下文依赖：需 pending 开放任务承接；承接短语：继续、接着、往下、下一步、再来、照旧、同上 |
| correct | execute | 所以你又漂移了对吧 | 这些方向全量执行 | execute | 字面原型未命中 |
| confirm | execute | 好了 | 这些方向全量执行 | execute | 上下文依赖：需 pending 开放任务承接；承接短语：好、好的、接受、批准、确认、同意 |
| expand | execute | 增加心理学及文学 | 这些方向全量执行 | execute | 上下文依赖：需 pending 开放任务承接；承接短语：补充、另外、追加、拓宽、再加、再补、加一条 |
| query | expand | Bonsai2类似的可跑llama的特调有吗 | 接受你的建议 然后ai搜索及agent索引底座关注度升级 | expand | 字面原型未命中 |
| expand | execute | 核心洞察都给我补上！ | 这些方向全量执行 | execute | 上下文依赖：需 pending 开放任务承接；承接短语：补充、另外、追加、拓宽、再加、再补、加一条 |
| expand | source | 适当拓宽我的学习内容偏好并行8.97 复制打开抖音，看看【呀呀呀呀呀呀_的作品】LangChain详解 # ai # agent ... https://v.douyin.com/CfCr-86sKW0/ :0pm v@F.hB 07/12 mQk:/ 军师调研9.71 复制打开抖音，看看【海归程序员李工的作品】开发者值得关注的优质 UI 组件库 前端生态已经发... https://v.douy | 0.02 复制打开抖音，看看【Agent创世纪的作品】 | source | 上下文依赖：需 pending 开放任务承接；承接短语：补充、另外、追加、拓宽、再加、再补、加一条 |
| continue | execute | 全要 | 这些方向全量执行 | execute | 上下文依赖：需 pending 开放任务承接；承接短语：继续、接着、往下、下一步、再来、照旧、同上 |
| query | execute | 情感规则对调研的增益呢 | 对816和817重跑调研 | execute | 字面原型未命中 |
| discuss | execute | 那我给你最高液环最高权限呢 | 这些方向全量执行 | execute | 字面原型未命中 |
| execute | continue | 执行 | 继续执行 | continue | 字面原型未命中 |
| confirm | execute | 都要 | 这些方向全量执行 | execute | 上下文依赖：需 pending 开放任务承接；承接短语：好、好的、接受、批准、确认、同意 |
| correct | execute | 你这自指实在水平有限哈 | 这些方向全量执行 | execute | 字面原型未命中 |
| execute | expand | 先找到 然后我打算装个ekko studio | 接受你的建议 然后ai搜索及agent索引底座关注度升级 | expand | 字面原型未命中 |
| query | discuss | 针对前几轮的调研有需要补强工作流的地方吗 | 需要吗 | discuss | 字面原型未命中 |
| meta | continue | 重启tabbit然后继续 | 继续 | continue | 字面原型未命中 |
| execute | meta | 打开workbuddy | 每打开10个标签就启动关闭标签页 | meta | 字面原型未命中 |
| discuss | execute | 抑制极限鲁棒性总要有个阈值吧 离谱可是要罚钱的 | 这些方向全量执行 | execute | 字面原型未命中 |
| continue | execute | 蒸馏 | 这些方向全量执行 | execute | 上下文依赖：需 pending 开放任务承接；承接短语：继续、接着、往下、下一步、再来、照旧、同上 |
| correct | discuss | 多维记忆呢 你对记忆的理解还是太片面了 记忆时序化如果只是时间戳的话 一个计时载体就够了 还需要智能体吗 | 需要吗 | discuss | 字面原型未命中 |
| continue | execute | 接 | 这些方向全量执行 | execute | 上下文依赖：需 pending 开放任务承接；承接短语：继续、接着、往下、下一步、再来、照旧、同上 |
| execute | meta | 更新 | 形成固定更新与统一版本号制度 | meta | 字面原型未命中 |
| execute | query | 关闭vera所有进程 | 你大致能了解与vera之间的差距了吗 | query | 字面原型未命中 |
| execute | continue | 按次序执行只读盘点，先不改生产样本 | 继续执行 | continue | 字面原型未命中 |
| execute | meta | 把现有标签缺口整理成清单 | 每打开10个标签就启动关闭标签页 | meta | 字面原型未命中 |
| continue | execute | 往下推进到隔离候选生成 | 这些方向全量执行 | execute | 上下文依赖：需 pending 开放任务承接；承接短语：继续、接着、往下、下一步、再来、照旧、同上；样本口径标注为需要上下文，单句分类不能替代对话状态判定 |
| confirm | discuss | 接受这个隔离夹具方案 | 这个方案可行吗 | discuss | 上下文依赖：需 pending 开放任务承接；承接短语：好、好的、接受、批准、确认、同意 |
| confirm | execute | 就这么做，先不进训练集 | 这些方向全量执行 | execute | 上下文依赖：需 pending 开放任务承接；承接短语：好、好的、接受、批准、确认、同意 |
| confirm | execute | 同意，只读盘点后再生成候选 | 这些方向全量执行 | execute | 上下文依赖：需 pending 开放任务承接；承接短语：好、好的、接受、批准、确认、同意 |
| confirm | execute | 确认边界：不改生产派发逻辑 | 这些方向全量执行 | execute | 上下文依赖：需 pending 开放任务承接；承接短语：好、好的、接受、批准、确认、同意 |
| correct | continue | 不对，缺口不能只标状态，还要给可执行选项 | 继续执行 | continue | 字面原型未命中 |
| expand | discuss | 补充：候选句需要标注来源和上下文依赖 | 需要吗 | discuss | 上下文依赖：需 pending 开放任务承接；承接短语：补充、另外、追加、拓宽、再加、再补、加一条 |
| expand | discuss | 再加一条：训练和阈值校准需要单独授权 | 需要吗 | discuss | 上下文依赖：需 pending 开放任务承接；承接短语：补充、另外、追加、拓宽、再加、再补、加一条 |
| expand | correct | 拓宽样本覆盖到修正链、追问、确认和撤回场景 | 修正：不要动 Act | correct | 上下文依赖：需 pending 开放任务承接；承接短语：补充、另外、追加、拓宽、再加、再补、加一条 |
| query | execute | 现有各类样本量分别是多少 | 这些方向全量执行 | execute | 字面原型未命中 |
| query | meta | 哪些标签属于零样本或少数类 | 每打开10个标签就启动关闭标签页 | meta | 字面原型未命中 |
| query | reset | 这个夹具能否直接进入训练路径 | 放弃这个方向 | reset | 字面原型未命中 |
| query | execute | 当前生产链路是否加载分类头 | 这些方向全量执行 | execute | 字面原型未命中 |
| discuss | execute | 合成知识样本能不能替代真实外部语料 | 这些方向全量执行 | execute | 字面原型未命中 |
| discuss | execute | 先做边界探测还是先调阈值更合理 | 这些方向全量执行 | execute | 字面原型未命中 |
| discuss | execute | 多数类塌缩在规则层能不能完全纠正 | 这些方向全量执行 | execute | 字面原型未命中 |
| reset | correct | 停，不要改生产派发逻辑 | 修正：不要动 Act | correct | 字面原型未命中 |
| reset | confirm | 撤回刚才的样本补充建议，保持离线状态 | 接受你的建议 | confirm | 字面原型未命中 |
| reset | continue | 先暂停，等真实外部样本口径确认后再继续 | 继续 | continue | 样本口径标注为需要上下文，单句分类不能替代对话状态判定 |
| reset | meta | 停止接入线上标签流 | 每打开10个标签就启动关闭标签页 | meta | 字面原型未命中 |
| reset | continue | 这个动作取消，未授权前不执行 | 继续执行 | continue | 字面原型未命中 |
| meta | continue | 后续缺口条目必须附最小可执行选项 | 继续执行 | continue | 字面原型未命中 |
| meta | query | 工作方式改为结果直接给证据、路径和提交状态 | 现在什么状态 | query | 字面原型未命中 |
| meta | query | 把合成样本隔离到审计目录，不混入 live 训练集 | 你大致能了解与vera之间的差距了吗 | query | 字面原型未命中 |

## 8. 残余边界

- 单句样本缺少 pending 任务；continue / confirm / expand 的真实承接关系必须由上下文通道判定。
- 高频 bigram 只表示字面重合，不等同语义等价；同义改写缺口仍由现有 Dice 判据承担。
- 能力关键词先命中先定，只做路由标签细化，不替代卡片出价与授权校验。
