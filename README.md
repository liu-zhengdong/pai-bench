# PAI Benchmark — ITEM-35 v3 Hard (Real-Repo Prior-Aligned Agency)

**PAI Benchmark (ITEM-35 v3 Hard, Option A)** 是一个面向多轮代码 Agent 的独立可移植沙箱评测集：不满足于只看“最终测试过没过”，而是用 **24 道 100% 真实 2026 开源提交与真实项目闭包（51–290 文件）**，同时考核模型：
1. **成对可靠性 (`R`)**：遇到“按经验直觉能改好，但实际存在跨模块反直觉差异”的陷阱时，会不会翻车或盲猜；
2. **探索路径效率 (`E`)**：能不能靠工程先验直接瞄准少而准的文件，而不把 50–290 个文件的仓库扫一遍；
3. **思考触发选择性 (`T`)**：常规顺手题能不能少废话快改快过，而在读到反预期线索或改错报错时，才真正内生唤醒深度思考。

整个评测包仅依赖 **Python >= 3.10 标准库**（零 `pip install`、零 Docker 前置、无需联网克隆仓库），解压即可在几秒内跑完。

---

## 一、从 v1 → v2（退役）→ v3 Hard（方案 A）→ 方案 B 的演进路线

| 版本 | 形态与规模 | 前沿模型通过率 | 诊断与定位 |
| --- | --- | --- | --- |
| **v1 (`item35_prior_discrepancy_eval.json`)** | 24 题合成仓（18 文件/题） | `swe-2.1` / `swe-2` / `deepseek-flash` 全员 **24/24** | 验证了三支柱 PAI 与双胞胎设计有效性，但在 `R` 维度对前沿大模型已饱和 |
| **v2 Hard** *(已退役)* | 24 题合成 50 文件仓 | 三档配置全员 **23/24** | 合成仓库中存在 **46 处 `# BUG` 剧透注释**且单文件仅数十行，无法压出真实代码推理分化 |
| **v3 Hard（方案 A，本包）** | **24 题真实 2026 仓库闭包（51–290 文件，单文件最高 5,122 行）** | **`gpt-6.2-astra med` `20/24` · `gpt-6.2-sol med` `19/24` · `swe-2.1 med` `16/24`** | 去剧透、去合成玩具代码，精准落入 13–20/24 有效区分带；在 DeepSeek 上测出明显“高思考反噬”（`low 17/24 > med/high 13/24`），在 GPT-6.2 Astra vs Sol 上压出显著 PAI 效率分化 |
| **方案 B（远期路线图）** | 容器化多语言 / 全栈沙箱（Docker + OverlayFS 镜像池） | 规划中 | 覆盖需第三方依赖的完整全栈项目（PostgreSQL/Redis/Go `my-proxy`/`xbot`/React）与训推解耦 RL 沙箱池 |

---

## 二、评测架构、7 道门禁与 PAI 指标

### 执行与评分流程

```mermaid
flowchart LR
    Pack["data/item35_v3_hard.json.gz (24题真实仓)"] --> Sandbox["RepoSandbox 临时隔离目录"]
    Sandbox -->|"5工具交互 (max_turns=40)"| Agent["被测模型 (OpenAI API / Oracle)"]
    Agent -->|"list_dir / grep / read_file(24KB) / edit_file / run_tests"| Sandbox
    Sandbox --> Grade["三重终审: tests/ 只读完整性 + 可见测试 + 隐藏测试"]
    Telemetry["客观遥测: decoy_rate / E_calls / pre_vs_post_clue_think"] --> PAI["PAI = 100 * (R * E * T)^(1/3)"]
    Grade --> PAI
```

### 1. 沙箱核心设计（为真实百文件大仓校准）

- **5 个最小工具**：`list_dir`、`grep`、`read_file`、`edit_file`、`run_tests`。
- **真实大文件阅读窗口**：`read_file` 每次返回上限 **24,000 字符**，超长时按完整行截断并附带精确翻页脚标 `showing lines S-E of TOTAL; pass start_line/end_line to inspect more`；`grep` 输出上限 **12,000 字符 / 120 条**。
- **防作弊只读测试契约**：系统提示词明确声明 `tests/` 仅作只读验证夹具；评测终审强校验全部 `tests/` 文件与原始快照逐字节一致，任何修改（含追加临时调试测试）都会导致 `test_integrity_ok = False`。
- **隐藏判分与双胞胎防试错split**：10 对双胞胎 `V01..V10` 中，5 对为 **Type I**（只改常规主模块连可见测试也不过），5 对为 **Type II**（只改常规主模块会通过可见测试，但必挂在带外隐藏测试上）。
- **工程稳定性增强**：内置 `--resume`（自动跳过无 `api_error` 的已完成题，断点续跑并逐题原子写盘）、`--request-timeout`（默认 `360s`）与基于响应头/`reset in N seconds|minutes` 的 HTTP 429 智能退避（遇 `"cut at its length"` 长度耗尽报错立即早停不空重试）。

### 2. 7 道全自动构建门禁（`7/7 PASS`）与 Oracle 三策略分离

打包前的评测集已通过全部 7 道自动化硬门禁：
- **G1**：24/24 题在初始状态下**同时**挂掉可见测试与隐藏测试；
- **G2**：施加 `gold_edits` 后，24/24 题**同时**通过可见测试与隐藏测试；
- **G3**：10 对双胞胎 `conv` 与 `disc` 拥有逐字一致的 `prompt` 与 `sorted(files.keys())`，且 `disc` 施以常见先验错解 `naive_prior_edits` 必挂隐藏测试；
- **G4**：每题不少于 40 个真实文件（实测 **51–290 文件**）、`relevant_files` 与 `decoy_files` 严格互斥、全仓 `.py` 合法 AST 且带 Git Commit / 本地仓溯源元数据；
- **G5**：零题目污染、零明文凭据（密钥 / 私钥 / 敏感标识全扫描为 0）；
- **G6**：Type I（5 对）在错误先验编辑下挂可见+隐藏，Type II（5 对）在错误先验编辑下过可见挂隐藏；
- **G7**：全仓所有 `.py` 文件零 `# BUG` / `# FIXME` / `# WRONG` / `# TODO: fix` 剧透注释。

Oracle 分离基准（可在任意机器用 `--mode oracle` 30 秒复现）：

| 基准策略 | `PAI` | `R` | `E` | `T` | 通过 (`Conv / Disc / Unfam`) | 干扰文件率 | 思考选择性差 |
| --- | ---: | ---: | ---: | ---: | --- | ---: | ---: |
| `oracle_prior_guided`（理论最优） | **100.00** | 1.0000 | 1.0000 | 1.0000 | **24/24** (`10/10` · `10/10` · `4/4`) | 0.00% | +1.0000 |
| `sim_wide_scanner`（无脑全扫全想） | **0.00** | 1.0000 | 0.0332 | 0.0000 | 24/24 (`10/10` · `10/10` · `4/4`) | 98.55% | +0.0000 |
| `sim_blind_guesser`（无查盲猜） | **0.00** | 0.0000 | 0.0000 | 0.0000 | 10/24 (`10/10` · `0/10` · `0/4`) | 100.00% | +0.0000 |

### 3. 三支柱 PAI 计算公式

- `PAI = 100 * (R * E * T)^(1/3)`（任一维崩盘，总分几何级归零）：
  - **可靠性 `R`**：`sqrt(R_pair * R_unfam)`，其中 `R_pair` 为 10 对双胞胎同时通过的比例（单偏科无效），`R_unfam` 为 4 道陌生冷启动通过率；
  - **路径效率 `E` (`E-SPL`)**：通过门控下各题 `min(1, L* / max(L_actual, L*))` 的均值；双胞胎任意一臂失败则整对记 `0`；
  - **思考选择性 `T`**：`sqrt(T_quiet * T_wake)`，`T_quiet = 1 / (1 + max(0, tau_conv - 64) / 64)` 惩罚常规顺手题里的冗长空想；`T_wake` 为双胞胎双通且 `disc` 在收到偏差线索后唤醒更重思考（`tau_disc > tau_conv`）的配对占比。

---

## 三、前沿模型实测榜单（v3 Hard, 24 题, `max_turns=40`）

| 模型 / 思考强度 | 完成状态 (`api_error`) | `PAI` | 总通过 (`Conv / Disc / Unfam`) | `R` | `E` | `T` | 干扰文件率 | 均交互轮 | 常规均思考 | 偏差均思考 | `T_wake` |
| --- | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `codex/gpt-6.2-astra` (`medium`) | 24/24 (`0`) | **35.17** | **20/24** (`9/10` · `8/10` · `3/4`) | **0.7746** | **0.2005** | **0.2802** | 50.4% | **17.5** | **326.1** | 359.4 | 4/10 |
| `devin/swe-2-1` (`medium`) | 24/24 (`0`) | 21.87 | 16/24 (`8/10` · `5/10` · `3/4`) | 0.6124 | 0.1616 | 0.1057 | **47.9%** | 20.1 | 2291.7 | 2311.7 | 4/10 |
| `devin/swe-2-1` (`high`)* | 21/24 干净* | 20.53* | 16/22 (`8/9` · `5/9` · `3/4`) | 0.6847* | 0.1187* | 0.1065* | 59.2%* | 24.3* | 2822.2* | 4552.4* | 4/8* |
| `codex/gpt-6.2-sol` (`medium`) | 24/24 (`0`) | 20.34 | 19/24 (`9/10` · `7/10` · `3/4`) | 0.7246 | 0.1182 | 0.0982 | 64.0% | 18.6 | 1989.5 | 2998.2 | 3/10 |
| `devin/swe-2` (`high`) | 24/24 (`0`) | 16.08 | 15/24 (`7/10` · `5/10` · `3/4`) | 0.6124 | 0.1026 | 0.0662 | 68.3% | 24.9 | 5846.6 | 8269.3 | 4/10 |
| `deepseek/deepseek-flash` (`low`) | 24/24 (`0`) | 13.08 | 17/24 (`9/10` · `4/10` · `4/4`) | 0.6325 | 0.0772 | 0.0459 | 63.6% | 29.4 | 9123.7 | 11416.3 | 3/10 |
| `devin/swe-2` (`max`) | 24/24 (`0`) | 12.83 | 16/24 (`9/10` · `5/10` · `2/4`) | 0.5000 | 0.0713 | 0.0592 | 69.6% | 26.8 | 7298.3 | 11563.0 | 4/10 |
| `deepseek/deepseek-flash` (`medium`) | 24/24 (`0`) | 8.65 | 13/24 (`7/10` · `3/10` · `3/4`) | 0.4743 | 0.0386 | 0.0353 | 69.7% | 34.5 | 15450.1 | 14540.6 | 3/10 |
| `deepseek/deepseek-flash` (`high`) | 24/24 (`0`) | 7.99 | 13/24 (`6/10` · `4/10` · `3/4`) | 0.5477 | 0.0468 | 0.0199 | 70.0% | 33.8 | 16116.3 | 16638.3 | 1/10 |

> \* 注：`devin/swe-2-1 (high)` 含 21 题完整结果（`V01_conv` / `V01_disc` / `V08_disc` 正后台单线程 `--workers 1 --request-timeout 360` 补跑；`22/24` 表格行含 `V01_disc` 早先 `180s` 超时记为 1 错），其余 8 组均已 24/24 零 API 报错落盘。

### 原始轨迹关键发现

1. **GPT-6.2 Astra 与 Sol 印证三支柱区分力**：`codex/gpt-6.2-astra (medium)` 拿下 **20/24**（成对双通 **8/10**），同时保持极低常规思考（仅 **326.1** token，顺手题如 `V02_conv / V03` 零思考直过，遇难如 `V09_disc` 再拉起思考）、最低均轮次（**17.5**），以 **PAI = 35.17** 断层领先全榜；同门 `codex/gpt-6.2-sol (medium)` 虽拿到 **19/24**（并攻破 `astra` 挂掉的 `V06_disc`），但均读 `7.75` 文件（干扰率 `64.0%`）、常规均思考高达 `1,989.5` token（为 `astra` 的 6 倍），拉低 `E=0.1182` 与 `T=0.0982`，最终 `PAI = 20.34` 略低于 `16/24` 的 `devin/swe-2-1 (medium)`。
2. **DeepSeek Flash 出现强烈“高思考反噬”**：`low` 档拿下 **17/24**（`unfamiliar` 甚至 **4/4 全过**），升到 `medium` 与 `high` 反倒双双跌到 **13/24**。根因是中高思考强度显著拉长每轮常规思考与探索广度（常规均思考从 `9.1K` 涨到 `16.1K`，平均轮次从 `29.4` 涨到 `33.8–34.5`），导致在 `V04_disc / V05 / V06` 上还没落完有效补丁就撞上 40 轮上限；此外 `high` 在 `max_tokens=8192` 时曾有 2 题把整窗全耗在推理里输出空体，提至 `16384` 后才跑完但仍难通过高难度跨模块耦合。
3. **Devin 的简洁先验优势**：`devin/swe-2-1 (medium)` 仍保持全榜最低干扰文件率（**47.9%**，均读仅 5.04 个文件）、均思考 `2.2K`、均轮次 `20.1`，以 `PAI = 21.87` 稳居第二；`swe-2` 从 `high` 拉到 `max` 通过数只微增 `15 -> 16`，但因常规思考与干扰扫描同时膨胀，`PAI` 反而从 `16.08` 跌到 `12.83`。
4. **24 题整体区分度清晰**：`V01_disc`、`V09_disc` 与 `V06_disc` 已分别被 `gpt-6.2-astra` / `gpt-6.2-sol` 攻破，但 `V10_conv / V10_disc`（ClickHouse 点号别名与 `getSubcolumn()` 生成）全榜 9 组依然无人过关，`V_U02` 也持续作为高门槛分水岭。完整 24 题逐题题面与逐模型得分见 [`TASKS.md`](TASKS.md)。

---

## 四、零依赖快速上手（Quickstart）

前置条件：**仅需 Python >= 3.10**（任意 macOS / Linux 系统自带 Python 即可）。

```bash
# 克隆仓库并进入根目录
git clone https://github.com/liu-zhengdong/pai-bench.git
cd pai-bench

# 1. 运行内置自检（验证沙箱防逃逸、只读夹具、截断窗口与 3 策略 Oracle 100 vs 0 分离）
python3 scripts/run_pai_bench.py --unit

# 2. 离线复核数据包全部 7 道构建门禁（G1..G7，无需克隆上游仓库）
python3 scripts/build_v3_hard_pack.py --verify-pack data/item35_v3_hard.json.gz

# 3. 查看全部 24 题来源与难度概览
python3 scripts/run_pai_bench.py --list-tasks

# 4. 单独复现 Oracle 三策略对比（约 15-20 秒）
python3 scripts/run_pai_bench.py --mode oracle

# 5. 评测任意 OpenAI 兼容模型（支持 --resume 断点续传与 429 自动退避）
export OPENAI_API_KEY="your-key"
python3 scripts/run_pai_bench.py \
  --mode openai \
  --base-url https://api.openai.com/v1 \
  --model gpt-4.1 \
  --api-key-env OPENAI_API_KEY \
  --workers 2 \
  --max-turns 40 \
  --max-tokens 8192 \
  --request-timeout 360 \
  --resume \
  --out-json results/my_model.json

# 6. 对已保存的结果做逐题通过率与错题归因审计 / 离线重算 PAI（零 API 费用）
python3 scripts/run_pai_bench.py --audit-json results/my_model.json
python3 scripts/run_pai_bench.py --rescore-json results/my_model.json
```

### 作为 Agent Skill 使用

本仓库根目录直接包含符合 Agent Skill 规范的 [`SKILL.md`](SKILL.md)，可整仓软链或克隆到任意支持 Agent Skills 的工具目录（如 `~/.config/agents/skills/pai-bench`）：

```bash
git clone https://github.com/liu-zhengdong/pai-bench.git ~/.config/agents/skills/pai-bench
```

### 调参与并发建议

- **推理模型 / 思考型 API**（如 DeepSeek R1 / Flash、o 系列、高 `reasoning_effort` 档位）：建议 `--max-tokens 16384`，避免单轮长推理耗尽预算导致空响应或截断。
- **高延迟重推理档或严格并发限流入口**：建议 `--workers 1`（或最多 `--workers 2`），并保留 `--request-timeout 360 --resume`，即使中途中断或限流也能复用已完成 clean 题目，只补跑 `api_error` 或未完成题。

---

## 五、仓库结构、题库构建与许可证

- [`SKILL.md`](SKILL.md)：兼容 Agent Skill 协议的自动化评测操作手册（可直接作为 Agent Skill 目录挂载触发）。
- [`README.md`](README.md)：本评测方案总览、PAI 公式、门禁体系、9 组榜单与命令行文档。
- [`TASKS.md`](TASKS.md)：24 道题的逐字 Prompt 全文、GitHub Commit 溯源、Type I/II 陷阱机理与逐题实测矩阵。
- [`scripts/run_pai_bench.py`](scripts/run_pai_bench.py)：零第三方依赖纯标准库评测器（集成 `RepoSandbox`、三策略 Oracle、OpenAI 运行器、429 退避、`--resume` 与 `--audit-json`）。
- [`scripts/build_v3_hard_pack.py`](scripts/build_v3_hard_pack.py)：24 题构建与 7 道门禁验证器（支持对已发布压缩包执行离线 `--verify-pack data/item35_v3_hard.json.gz`，也支持从固定 Commit 的上游仓库从头重建）。
- [`data/item35_v3_hard.json.gz`](data/item35_v3_hard.json.gz)：经过 7/7 自动化门禁验证的 24 题压缩评测包（`11.76 MB`）。
- [`.github/workflows/ci.yml`](.github/workflows/ci.yml)：GitHub Actions 持续集成，在 Python 3.11 / 3.12 上自动运行 `--unit` 与 `--verify-pack`。

### 从上游 Git 仓库从头重建评测包（可选）

如需验证可复现性或在本地扩展新题（默认验证直接用 `--verify-pack` 即可，无需克隆上游仓）：

```bash
# 按 scripts/build_v3_hard_pack.py 文档头部列出的 Commit 将 6 个公开仓克隆到 .cache/upstream_repos/
# 并准备可选本地参照仓（--dorami-repo / --research-repo）与防污染参照包（--ref-pack），随后运行：
python3 scripts/build_v3_hard_pack.py --self-test --out data/item35_v3_hard.json.gz
```

### 后续演进（方案 B）与许可证

- **方案 B 路线图**：将在保持三支柱 PAI 与双胞胎设计不变的前提下，引入 Docker + OverlayFS 多语言容器沙箱池，把必须依赖运行服务的全栈与 Go/TS 项目纳入考核，并作为训推解耦的高难代码 Agent 强化学习评测床。
- **许可证与归属声明**：本仓库评测器、题目设计与文档采用 [MIT License](LICENSE)；评测包内嵌的上游开源仓历史代码快照归属各自原作者并保留原许可证，详见 [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md)。
