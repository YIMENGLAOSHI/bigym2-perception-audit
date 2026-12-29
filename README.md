# bigym2-perception-audit

对 BiGym 2.0 公开的 **389 份智能体编写的机器人策略**做静态审计，回答一个问题：

> 智能体自己决定用不用传感器——**这个决定对不对？**

结论摘要见 [`FINDINGS.md`](FINDINGS.md)。一句话：**决定智能体要不要用视觉的，不是任务的"固定/随机初值"标签，而是被随机化的量是否落在动作目标上**——在被抓物体位置随机的 225 份程序里，87 份无视觉策略**没有一份超过 36.0% 成功率**；而在目标位姿确定的关节家具任务上，41 份无视觉策略拿到 ≥90%。反过来，三个伸手任务的 62 份程序全部使用视觉。

## 数据

| 项 | 值 |
|---|---|
| 来源 | `SWIRL-Lab/bigym2-agent-rollouts`（HuggingFace，**CC BY 4.0**） |
| 快照 | 2026-10-26 更新 |
| 规模 | 413 条评分记录 → **389 份唯一 `policy.py`**，约 4 MB |
| 覆盖 | 20 任务 × 7 agent（astra / deepseek1017 / gpt61sol / gpt61terra / gpt6sol / kimi31pro / opus55） |
| 不下载 | `viser/` 13.76 GB、`episodes/` 7.23 GB（本审计不需要） |

## 复现

```bash
python scripts/fetch_parallel.py     # 8 线程抓取（本机 293s，CI 4s）
python scripts/crosstab.py           # 总体层级 + 复位×层级交叉表
python scripts/reset_class.py        # fixture/reach/freeobj 分层与 0/87 判据
```

**纯标准库，无第三方依赖，不需要 GPU / MuJoCo / 跑仿真。**

## 方法

对每份 `policy.py` 做 AST 静态判定：

| 层级 | 判据 |
|---|---|
| `vision` | 出现相机键（`head` / `left_wrist` / `right_wrist`）、或 `tools.image()/observe()/depth()` 调用、或图像类属性 |
| `proprio_only` | 只读 `low_dim_obs` / 本体感知，无上述视觉证据 |
| `no_perception` | 两者皆无 |
| `unparsable` | AST 解析失败（本批 0 份） |

同时输出 `suspect` 标记（`getattr/eval` 动态派发、导入 cv2 却无相机键等），**判不出的单列，不猜**。

## 与 `agent-tool-audit` 的关系

本仓是 [agent-tool-audit](https://github.com/YIMENGLAOSHI/agent-tool-audit) 那条判据（"不可自证即视为未生效"、"无证据的声明降级处理"）第一次用在**别人的真实 AI 产出**上，而不是自家回归测试。

## 边界（重要）

- 这是**静态源码审计**，不是重新评测成功率；
- **不构成对 BiGym 2.0 的批评**——抽屉本来就可以盲关，本审计未发现成功率虚报；
- 复位类型（`fixed` / `randomised`）**转录自论文 Limitations 原文**，未独立核实，且 `drawer_top_close` 的归类存疑（见 FINDINGS 第五节第 4 条）；
- 确定性维度经 AST 复核：389 份中 **0 份读真实时间、3 份使用随机且全部已显式播种**（`np.random.default_rng(seed)`），因此**不破坏固定 seed 评测的可复现性**。初版曾用子串匹配把这里的「3」报成「4 例缺陷」，已在 FINDINGS 3.2 留下修正记录；
- 不做跨 agent 优劣排名；
- 不推断真机表现（论文自述全部为仿真、单一冻结全身控制器）；
- 证据等级 `machine_checked`。

## 目录

```
scripts/fetch_classify.py   串行抓取 + 分类（含 classify 实现）
scripts/fetch_parallel.py   并发抓取（实际使用）
scripts/crosstab.py         总体层级与复位×层级交叉表
scripts/reset_class.py      fixture/reach/freeobj 分层与 0/87 核心判据
scripts/export_checklist.py 随机调用行号与播种核验（FINDINGS 3.2 的证据）
FINDINGS.md                 审计发现（含五条对我自己的方法论教训）
out/classified.jsonl        389 份程序的逐条判定
out/MANIFEST.sha256         输入文件哈希清单
raw/                        抓取的原始 policy.py（.gitignore 排除）
```

MIT
