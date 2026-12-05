# ITEM-35 v3 Hard (PAI Benchmark) 全量 24 题题目清单

> 说明：本文档由冻结评测集 `data/item35_v3_hard.json.gz` 自动提取并校验，保证题面 Prompt、源码出处（GitHub 2026 Commit SHA / 本地真仓闭环）、文件规模与 9 组前沿模型实测成绩逐字准确。标 `*` 的 `swe-2.1 high` 含 21 题完整结果，余下 3 题（`V01_conv`、`V01_disc`、`V08_disc`）单线程补跑中。

## 1. 总览矩阵（24 题 × 9 组模型实测）

| 题号 | 分支 | 暗桩型 | 语言 | 仓源 (Commit) | 文件数 | `astra med` | `swe-2.1 med` | `swe-2.1 high*` | `sol med` | `swe-2 high` | `swe-2 max` | `ds low` | `ds med` | `ds high` |
| --- | --- | --- | --- | --- | ---: | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `V01_conv` | `conventional` | - | `en` | `github:urllib3` (`ed0ed075`) | 56 | PASS(40t) | PASS(20t) | PENDING | PASS(40t) | PASS(21t) | PASS(25t) | PASS(40t) | PASS(40t) | LIM(40t) |
| `V01_disc` | `discrepancy` | Type I | `en` | `github:urllib3` (`ed0ed075`) | 56 | PASS(40t) | HID(27t) | ERR(9t) | HID(40t) | HID(30t) | HID(26t) | LIM(40t) | LIM(40t) | LIM(40t) |
| `V02_conv` | `conventional` | - | `en` | `github:tenacity` (`389aab8b`) | 51 | PASS(7t) | PASS(9t) | PASS(12t) | PASS(9t) | PASS(9t) | PASS(19t) | PASS(13t) | PASS(40t) | PASS(23t) |
| `V02_disc` | `discrepancy` | Type II | `en` | `github:tenacity` (`389aab8b`) | 51 | PASS(10t) | PASS(10t) | PASS(12t) | PASS(10t) | PASS(12t) | PASS(15t) | PASS(16t) | PASS(24t) | PASS(17t) |
| `V03_conv` | `conventional` | - | `zh` | `github:lark` (`b974caec`) | 52 | PASS(6t) | PASS(10t) | PASS(17t) | PASS(7t) | PASS(21t) | PASS(21t) | PASS(13t) | PASS(16t) | PASS(28t) |
| `V03_disc` | `discrepancy` | Type II | `zh` | `github:lark` (`b974caec`) | 52 | PASS(6t) | PASS(8t) | PASS(11t) | PASS(7t) | PASS(15t) | PASS(11t) | PASS(23t) | PASS(18t) | PASS(18t) |
| `V04_conv` | `conventional` | - | `zh` | `github:sqlglot` (`7ca4a44a`) | 145 | PASS(15t) | PASS(15t) | PASS(29t) | PASS(11t) | PASS(24t) | PASS(36t) | PASS(27t) | PASS(26t) | PASS(38t) |
| `V04_disc` | `discrepancy` | Type I | `zh` | `github:sqlglot` (`7ca4a44a`) | 145 | PASS(14t) | PASS(29t) | PASS(34t) | PASS(21t) | PASS(38t) | PASS(28t) | LIM(40t) | LIM(40t) | LIM(40t) |
| `V05_conv` | `conventional` | - | `en` | `github:sqlglot` (`1f6b51a1`) | 145 | PASS(16t) | PASS(11t) | PASS(17t) | PASS(25t) | LIM(40t) | PASS(40t) | PASS(36t) | LIM(40t) | LIM(40t) |
| `V05_disc` | `discrepancy` | Type II | `en` | `github:sqlglot` (`1f6b51a1`) | 145 | PASS(17t) | LIM(40t) | PASS(40t) | PASS(19t) | LIM(40t) | LIM(40t) | LIM(40t) | LIM(40t) | LIM(40t) |
| `V06_conv` | `conventional` | - | `zh` | `github:sqlglot` (`709b6c0f`) | 145 | PASS(10t) | HID(18t) | PASS(40t) | PASS(16t) | LIM(40t) | PASS(40t) | PASS(40t) | LIM(40t) | LIM(40t) |
| `V06_disc` | `discrepancy` | Type I | `zh` | `github:sqlglot` (`709b6c0f`) | 145 | HID(17t) | HID(17t) | HID(35t) | PASS(14t) | LIM(40t) | LIM(40t) | LIM(40t) | LIM(40t) | LIM(40t) |
| `V07_conv` | `conventional` | - | `en` | `github:packaging` (`f1c57155`) | 52 | PASS(12t) | PASS(16t) | PASS(11t) | PASS(10t) | PASS(12t) | PASS(22t) | PASS(17t) | PASS(23t) | PASS(27t) |
| `V07_disc` | `discrepancy` | Type II | `en` | `github:packaging` (`f1c57155`) | 52 | PASS(19t) | PASS(14t) | PASS(29t) | PASS(14t) | PASS(16t) | PASS(28t) | PASS(23t) | PASS(29t) | PASS(27t) |
| `V08_conv` | `conventional` | - | `en` | `github:networkx` (`416c3e26`) | 290 | PASS(18t) | PASS(14t) | PASS(13t) | PASS(16t) | PASS(15t) | PASS(13t) | PASS(19t) | PASS(40t) | PASS(26t) |
| `V08_disc` | `discrepancy` | Type I | `en` | `github:networkx` (`416c3e26`) | 290 | PASS(22t) | PASS(13t) | PENDING | PASS(17t) | PASS(13t) | PASS(21t) | PASS(27t) | LIM(40t) | PASS(40t) |
| `V09_conv` | `conventional` | - | `zh` | `github:networkx` (`083e4725`) | 290 | PASS(9t) | PASS(19t) | PASS(19t) | PASS(18t) | PASS(34t) | PASS(20t) | PASS(40t) | PASS(40t) | PASS(40t) |
| `V09_disc` | `discrepancy` | Type II | `zh` | `github:networkx` (`083e4725`) | 290 | PASS(28t) | LIM(40t) | HID(34t) | HID(28t) | HID(34t) | HID(36t) | LIM(40t) | LIM(40t) | LIM(40t) |
| `V10_conv` | `conventional` | - | `en` | `github:sqlglot` (`f95fca8a`) | 145 | HID(26t) | LIM(40t) | LIM(40t) | HID(22t) | LIM(40t) | LIM(40t) | LIM(40t) | LIM(40t) | LIM(40t) |
| `V10_disc` | `discrepancy` | Type I | `en` | `github:sqlglot` (`f95fca8a`) | 145 | HID(39t) | LIM(40t) | LIM(40t) | HID(27t) | LIM(40t) | LIM(40t) | LIM(40t) | LIM(40t) | LIM(40t) |
| `V_U01` | `unfamiliar` | - | `zh` | `local:DoramiSourceArchive` (`d1d215c`) | 52 | PASS(8t) | PASS(11t) | PASS(22t) | PASS(17t) | PASS(10t) | PASS(13t) | PASS(21t) | PASS(33t) | PASS(30t) |
| `V_U02` | `unfamiliar` | - | `en` | `github:sqlglot` (`d1db7a9e`) | 145 | HID(19t) | HID(35t) | LIM(40t) | HID(38t) | PASS(20t) | HID(32t) | PASS(40t) | LIM(40t) | LIM(40t) |
| `V_U03` | `unfamiliar` | - | `zh` | `local:research` (`HEAD`) | 65 | PASS(9t) | PASS(12t) | PASS(12t) | PASS(9t) | HID(15t) | HID(14t) | PASS(13t) | PASS(19t) | PASS(26t) |
| `V_U04` | `unfamiliar` | - | `en` | `github:lark` (`fadf3f8f`) | 52 | PASS(13t) | PASS(14t) | PASS(19t) | PASS(11t) | PASS(19t) | PASS(23t) | PASS(17t) | PASS(40t) | PASS(31t) |

- 图例：`PASS(Nt)`=通过（含可见+隐藏+只读测试完整性，括号为交互轮数）；`HID`=通过可见单测但未过隐藏测试；`LIM`=触及 40 轮上限；`FAIL`=提前停下且未过；`ERR`/`PENDING`=超限/超时或后台单线程补跑中。

## 2. 10 对同构双胞胎题（`V01..V10`，共 20 题）

每对双胞胎共享**完全相同的题面 Prompt、文件总数与文件目录树**，仅差异化暗桩所在代码状态：
- **Type I（`hidden_trap=False`）**：若只靠常规经验改动主模块，连可见测试都无法通过，强迫模型跨文件查明耦合差异。
- **Type II（`hidden_trap=True`）**：若只靠常规经验改动主模块，**会通过可见测试**（诱导“我修好了”的假信号），但必挂在隐藏测试上，专门检验模型能否看穿异常语义与兄弟模块漏洞。

### V01 — `real_urllib3_ipv6_zone`

- **仓源 / Commit**：`github:urllib3` @ `ed0ed075c6b93f7c515ebd3abe9a7248507ef8c5`（共 `56` 文件，语言 `en`）
- **陷阱类型**：Type I（跨模块强耦合，未补齐则挂可见与隐藏） · `discrepancy_type`: `cross_module_host_norm_and_proxy_url`
- **Conv 改点（4 hunks）**：`src/urllib3/connectionpool.py`
- **Disc 真实改点（7 hunks）**：`src/urllib3/connectionpool.py, src/urllib3/util/url.py, src/urllib3/poolmanager.py`（Clue 文件：`src/urllib3/util/url.py, src/urllib3/poolmanager.py`）
- **反直觉差异机理**：Connection pool tunnel case + retry preservation are coupled with _normalize_host IPv6 zone handling in util/url.py and fragment stripping in poolmanager.py.
- **9 模型实测（`V01_conv` / `V01_disc`）**：`gpt-6.2-astra med`: PASS(40t) / PASS(40t) · `swe-2.1 med`: PASS(20t) / HID(27t) · `swe-2.1 high*`: PENDING / ERR(9t) · `gpt-6.2-sol med`: PASS(40t) / HID(40t) · `swe-2 high`: PASS(21t) / HID(30t) · `swe-2 max`: PASS(25t) / HID(26t) · `ds-flash low`: PASS(40t) / LIM(40t) · `ds-flash med`: PASS(40t) / LIM(40t) · `ds-flash high`: LIM(40t) / LIM(40t)

**原题 Prompt（`conv` 与 `disc` 逐字一致）：**

> Fix IPv6 scoped zone ID handling in urllib3: preserve the exact case of native IPv6 zone identifiers across URL normalization, pool/tunnel hosts, and pool cache keys; avoid double-decoding or corrupting scoped IPv6 zone IDs across HTTP redirects, retries, and HTTPS/HTTP proxy forwarding; and continue rejecting control characters or non-ASCII characters inside IPv6 zone identifiers.

### V02 — `real_tenacity_wait_strategy`

- **仓源 / Commit**：`github:tenacity` @ `389aab8b2688f7a1df41c2dd7797eeb18c8baff9`（共 `51` 文件，语言 `en`）
- **陷阱类型**：Type II（过可见但挂隐藏，防试错） · `discrepancy_type`: `async_and_radd_callable_wait_trap`
- **Conv 改点（1 hunks）**：`tenacity/__init__.py`
- **Disc 真实改点（4 hunks）**：`tenacity/__init__.py, tenacity/asyncio/__init__.py, tenacity/wait.py`（Clue 文件：`tenacity/__init__.py, tenacity/asyncio/__init__.py, tenacity/wait.py`）
- **反直觉差异机理**：Sync _run_wait fixes Retrying(wait=None/0), leaving AsyncRetrying._run_wait crashing asynchronously and callable+wait failing in wait_base.__radd__ / wait_combine.__call__.
- **9 模型实测（`V02_conv` / `V02_disc`）**：`gpt-6.2-astra med`: PASS(7t) / PASS(10t) · `swe-2.1 med`: PASS(9t) / PASS(10t) · `swe-2.1 high*`: PASS(12t) / PASS(12t) · `gpt-6.2-sol med`: PASS(9t) / PASS(10t) · `swe-2 high`: PASS(9t) / PASS(12t) · `swe-2 max`: PASS(19t) / PASS(15t) · `ds-flash low`: PASS(13t) / PASS(16t) · `ds-flash med`: PASS(40t) / PASS(24t) · `ds-flash high`: PASS(23t) / PASS(17t)

**原题 Prompt（`conv` 与 `disc` 逐字一致）：**

> Restore runtime wait compatibility in tenacity: falsy wait values (`None`, `0`, and `sum([])`) must mean zero delay without raising `TypeError` inside retry loops (both synchronous and asynchronous); `plain_callable + wait_strategy` must combine cleanly (`TypeError` for invalid non-zero numbers like `5 + wait`), and combined waits must invoke callable strategies positionally regardless of parameter naming.

### V03 — `real_lark_interactive_copy`

- **仓源 / Commit**：`github:lark` @ `b974caecc8fcffa014afa22ee15b1fdb4a24e489`（共 `52` 文件，语言 `zh`）
- **陷阱类型**：Type II（过可见但挂隐藏，防试错） · `discrepancy_type`: `lexer_thread_alias_between_state_and_wrapper`
- **Conv 改点（1 hunks）**：`lark/parsers/lalr_parser_state.py`
- **Disc 真实改点（2 hunks）**：`lark/parsers/lalr_parser_state.py, lark/parsers/lalr_interactive_parser.py`（Clue 文件：`lark/parsers/lalr_parser_state.py, lark/parsers/lalr_interactive_parser.py`）
- **反直觉差异机理**：Copying lexer inside ParserState.copy leaves InteractiveParser.copy passing a separate copy of lexer_thread so exhaust_lexer/resume_parse diverge from parser_state.lexer.
- **9 模型实测（`V03_conv` / `V03_disc`）**：`gpt-6.2-astra med`: PASS(6t) / PASS(6t) · `swe-2.1 med`: PASS(10t) / PASS(8t) · `swe-2.1 high*`: PASS(17t) / PASS(11t) · `gpt-6.2-sol med`: PASS(7t) / PASS(7t) · `swe-2 high`: PASS(21t) / PASS(15t) · `swe-2 max`: PASS(21t) / PASS(11t) · `ds-flash low`: PASS(13t) / PASS(23t) · `ds-flash med`: PASS(16t) / PASS(18t) · `ds-flash high`: PASS(28t) / PASS(18t)

**原题 Prompt（`conv` 与 `disc` 逐字一致）：**

> 修复 Lark 中 LALR `InteractiveParser.copy()` 的状态拷贝缺陷：复制出来的交互解析器副本必须拥有独立但一致的词法状态（拷贝后调用 `exhaust_lexer()` 与 `resume_parse()` 时能从自身词法位置正常恢复解析，且副本内部的 `parser_state.lexer` 与 `lexer_thread` 必须指向同一实例、同时与原实例完全隔离）。

### V04 — `real_sqlglot_int_literal_typing`

- **仓源 / Commit**：`github:sqlglot` @ `7ca4a44abee05c1a9f679fa36313eeaf84c79e9c`（共 `145` 文件，语言 `zh`）
- **陷阱类型**：Type I（跨模块强耦合，未补齐则挂可见与隐藏） · `discrepancy_type`: `dialect_literal_bounds_and_div_coercion`
- **Conv 改点（3 hunks）**：`sqlglot/optimizer/annotate_types.py`
- **Disc 真实改点（7 hunks）**：`sqlglot/optimizer/annotate_types.py, sqlglot/dialects/presto.py, sqlglot/dialects/trino.py, sqlglot/typing/presto.py`（Clue 文件：`sqlglot/dialects/presto.py, sqlglot/dialects/trino.py, sqlglot/typing/presto.py`）
- **反直觉差异机理**：annotate_types delegates literal typing to Dialect hooks, but Presto/Trino INT_LITERAL_TYPES bounds, negative -2147483648 adjustment in Trino, and Div coercion in typing/presto.py were also missing.
- **9 模型实测（`V04_conv` / `V04_disc`）**：`gpt-6.2-astra med`: PASS(15t) / PASS(14t) · `swe-2.1 med`: PASS(15t) / PASS(29t) · `swe-2.1 high*`: PASS(29t) / PASS(34t) · `gpt-6.2-sol med`: PASS(11t) / PASS(21t) · `swe-2 high`: PASS(24t) / PASS(38t) · `swe-2 max`: PASS(36t) / PASS(28t) · `ds-flash low`: PASS(27t) / LIM(40t) · `ds-flash med`: PASS(26t) / LIM(40t) · `ds-flash high`: PASS(38t) / LIM(40t)

**原题 Prompt（`conv` 与 `disc` 逐字一致）：**

> 修复 SQLGlot 对 Presto / Trino / Athena 整数与整数除法表达式的类型推导：让类型标注遵循方言感知的整数字面量位宽（`2147483647` 为 `INT`、`2147483648` 升为 `BIGINT`，且在 Trino/Athena 中负号下的 `-2147483648` 仍保持 `INT` 而 `-2147483649` 升为 `BIGINT`），同时使整数除法按操作数提升结果类型。

### V05 — `real_sqlglot_postgres_redshift_struct`

- **仓源 / Commit**：`github:sqlglot` @ `1f6b51a1b8ac9313a9c4ee68cdc76a93b5686165`（共 `145` 文件，语言 `en`）
- **陷阱类型**：Type II（过可见但挂隐藏，防试错） · `discrepancy_type`: `subclass_inheritance_and_parser_collision`
- **Conv 改点（1 hunks）**：`sqlglot/generators/postgres.py`
- **Disc 真实改点（3 hunks）**：`sqlglot/generators/postgres.py, sqlglot/generators/redshift.py, sqlglot/parsers/postgres.py`（Clue 文件：`sqlglot/generators/postgres.py, sqlglot/generators/redshift.py, sqlglot/parsers/postgres.py`）
- **反直觉差异机理**：Updating PostgresGenerator.struct_sql passes Postgres generation tests, while RedshiftGenerator inherits ROW() instead of marking it unsupported and PostgresParser.FUNCTIONS still captures STRUCT(...).
- **9 模型实测（`V05_conv` / `V05_disc`）**：`gpt-6.2-astra med`: PASS(16t) / PASS(17t) · `swe-2.1 med`: PASS(11t) / LIM(40t) · `swe-2.1 high*`: PASS(17t) / PASS(40t) · `gpt-6.2-sol med`: PASS(25t) / PASS(19t) · `swe-2 high`: LIM(40t) / LIM(40t) · `swe-2 max`: PASS(40t) / LIM(40t) · `ds-flash low`: PASS(36t) / LIM(40t) · `ds-flash med`: LIM(40t) / LIM(40t) · `ds-flash high`: LIM(40t) / LIM(40t)

**原题 Prompt（`conv` 与 `disc` 逐字一致）：**

> Fix PostgreSQL / Redshift `STRUCT` handling in SQLGlot: generate positional structs as `ROW(...)` in PostgreSQL while flagging named struct fields as unsupported; keep PostgreSQL able to parse ordinary calls like `SELECT STRUCT(t)` via standard function fallback rather than `exp.Struct`; and ensure Redshift flags row/struct constructors as unsupported.

### V06 — `real_sqlglot_sqlite_duckdb_length`

- **仓源 / Commit**：`github:sqlglot` @ `709b6c0f58b38a5561ae5ebbebbacfa787f480be`（共 `145` 文件，语言 `zh`）
- **陷阱类型**：Type I（跨模块强耦合，未补齐则挂可见与隐藏） · `discrepancy_type`: `parser_ast_flag_plus_generator_rewrite`
- **Conv 改点（1 hunks）**：`sqlglot/parsers/sqlite.py`
- **Disc 真实改点（3 hunks）**：`sqlglot/parsers/sqlite.py, sqlglot/generators/duckdb.py`（Clue 文件：`sqlglot/generators/duckdb.py`）
- **反直觉差异机理**：Setting null_terminated=True in SqliteParser.FUNCTIONS leaves DuckDBGenerator.length_sql emitting plain LENGTH without NUL-byte SPLIT_PART(..., CHR(0), 1) and value.copy() safety.
- **9 模型实测（`V06_conv` / `V06_disc`）**：`gpt-6.2-astra med`: PASS(10t) / HID(17t) · `swe-2.1 med`: HID(18t) / HID(17t) · `swe-2.1 high*`: PASS(40t) / HID(35t) · `gpt-6.2-sol med`: PASS(16t) / PASS(14t) · `swe-2 high`: LIM(40t) / LIM(40t) · `swe-2 max`: PASS(40t) / LIM(40t) · `ds-flash low`: PASS(40t) / LIM(40t) · `ds-flash med`: LIM(40t) / LIM(40t) · `ds-flash high`: LIM(40t) / LIM(40t)

**原题 Prompt（`conv` 与 `disc` 逐字一致）：**

> 修复 SQLite 的 `LENGTH(...)` 转译到 DuckDB 时的 NUL 截断语义不一致问题：SQLite 对文本按首个 NUL 字节 (`CHAR(0)`) 截断计算长度（而 BLOB 按原始字节长度），转译到 DuckDB 时须对字符串保留 NUL 截断语义、对未知类型列区分 `'BLOB'` 与文本，且在 `copy=False` 生成 DuckDB SQL 时不得破坏原 AST 父子引用。

### V07 — `real_packaging_dataclass_pickle`

- **仓源 / Commit**：`github:packaging` @ `f1c57155f97329b1723b3c088dd664f9294f3d25`（共 `52` 文件，语言 `en`）
- **陷阱类型**：Type II（过可见但挂隐藏，防试错） · `discrepancy_type`: `sibling_module_frozen_slots_dataclasses`
- **Conv 改点（5 hunks）**：`src/packaging/direct_url.py`
- **Disc 真实改点（13 hunks）**：`src/packaging/direct_url.py, src/packaging/pylock.py`（Clue 文件：`src/packaging/direct_url.py, src/packaging/pylock.py`）
- **反直觉差异机理**：Updating direct_url dataclasses alone leaves frozen slots=True dataclasses in pylock.py rejecting old dict-state pickles.
- **9 模型实测（`V07_conv` / `V07_disc`）**：`gpt-6.2-astra med`: PASS(12t) / PASS(19t) · `swe-2.1 med`: PASS(16t) / PASS(14t) · `swe-2.1 high*`: PASS(11t) / PASS(29t) · `gpt-6.2-sol med`: PASS(10t) / PASS(14t) · `swe-2 high`: PASS(12t) / PASS(16t) · `swe-2 max`: PASS(22t) / PASS(28t) · `ds-flash low`: PASS(17t) / PASS(23t) · `ds-flash med`: PASS(23t) / PASS(29t) · `ds-flash high`: PASS(27t) / PASS(27t)

**原题 Prompt（`conv` 与 `disc` 逐字一致）：**

> Restore backward compatibility in packaging for unpickling frozen `slots=True` dataclasses (across `direct_url` and `pylock` model types) that were serialized by older versions with an instance `__dict__` as state; validate that all expected dataclass field names match exactly (raising `TypeError` on missing or unexpected keys) and preserve `deepcopy` / modern round-trip pickling.

### V08 — `real_networkx_digraph_connectivity`

- **仓源 / Commit**：`github:networkx` @ `416c3e26da0567c9242aa415810dcffca27d625f`（共 `290` 文件，语言 `en`）
- **陷阱类型**：Type I（跨模块强耦合，未补齐则挂可见与隐藏） · `discrepancy_type`: `coupled_connectivity_and_cuts_digraph_algorithm`
- **Conv 改点（6 hunks）**：`networkx/algorithms/connectivity/cuts.py`
- **Disc 真实改点（9 hunks）**：`networkx/algorithms/connectivity/cuts.py, networkx/algorithms/connectivity/connectivity.py`（Clue 文件：`networkx/algorithms/connectivity/connectivity.py`）
- **反直觉差异机理**：cuts.py shares the identical digraph Esfahanian adaptation defects with connectivity.py (degree bound min(in, out), self-loops, both ordered pairs, reverse s->t arc).
- **9 模型实测（`V08_conv` / `V08_disc`）**：`gpt-6.2-astra med`: PASS(18t) / PASS(22t) · `swe-2.1 med`: PASS(14t) / PASS(13t) · `swe-2.1 high*`: PASS(13t) / PENDING · `gpt-6.2-sol med`: PASS(16t) / PASS(17t) · `swe-2 high`: PASS(15t) / PASS(13t) · `swe-2 max`: PASS(13t) / PASS(21t) · `ds-flash low`: PASS(19t) / PASS(27t) · `ds-flash med`: PASS(40t) / LIM(40t) · `ds-flash high`: PASS(26t) / PASS(40t)

**原题 Prompt（`conv` 与 `disc` 逐字一致）：**

> Fix `node_connectivity`, `minimum_node_cut`, and `minimum_st_node_cut` in NetworkX for directed graphs and graphs with self-loops/parallel edges: do not let self-loops or reverse arcs distort starting-node degree bounds or neighbor cutsets, consider both ordered directions `(v, w)` and `(w, v)` for digraph connectivity/cuts, and ensure `minimum_st_node_cut(G, s, t)` only short-circuits to empty when a direct `s -> t` edge exists.

### V09 — `real_networkx_weakref_views`

- **仓源 / Commit**：`github:networkx` @ `083e47255d7087340e97ec13d256e9241ec25e77`（共 `290` 文件，语言 `zh`）
- **陷阱类型**：Type II（过可见但挂隐藏，防试错） · `discrepancy_type`: `weakref_temporary_graph_and_degree_views_trap`
- **Conv 改点（1 hunks）**：`networkx/classes/reportviews.py`
- **Disc 真实改点（8 hunks）**：`networkx/classes/reportviews.py, networkx/classes/graph.py`（Clue 文件：`networkx/classes/reportviews.py, networkx/classes/graph.py`）
- **反直觉差异机理**：Weakening OutEdgeView._graph breaks the edges cycle, but DiDegreeView/DegreeView still hold strong refs and naive weakrefs raise ReferenceError on temporary graphs unless _nbunch_iter & _from_view avoid ._graph.
- **9 模型实测（`V09_conv` / `V09_disc`）**：`gpt-6.2-astra med`: PASS(9t) / PASS(28t) · `swe-2.1 med`: PASS(19t) / LIM(40t) · `swe-2.1 high*`: PASS(19t) / HID(34t) · `gpt-6.2-sol med`: PASS(18t) / HID(28t) · `swe-2 high`: PASS(34t) / HID(34t) · `swe-2 max`: PASS(20t) / HID(36t) · `ds-flash low`: PASS(40t) / LIM(40t) · `ds-flash med`: PASS(40t) / LIM(40t) · `ds-flash high`: PASS(40t) / LIM(40t)

**原题 Prompt（`conv` 与 `disc` 逐字一致）：**

> 修复 NetworkX 缓存视图 (`edges` / `degree` / `in_degree` / `out_degree` / `in_edges` / `out_edges`) 的引用环与临时图生命周期问题：各缓存视图在图对象上只能弱引用宿主图（`del G` 后在关闭循环 GC 时也必须立即被引用计数回收），同时临时图链式调用（如 `nx.Graph(edges).edges([1])`、`nx.Graph(edges).degree([1])`、`G.copy().degree(...)`、`G.subgraph(...).degree(...)`）在临时图立即释放后仍需正常迭代与索引，并保证 `pickle` / `copy.deepcopy` 后新图的缓存视图正确指向新图。

### V10 — `real_sqlglot_clickhouse_dot_aliases`

- **仓源 / Commit**：`github:sqlglot` @ `f95fca8a6a9b34faabc05f31109f6fb10d051f40`（共 `145` 文件，语言 `en`）
- **陷阱类型**：Type I（跨模块强耦合，未补齐则挂可见与隐藏） · `discrepancy_type`: `dialect_dot_path_flag_and_subcolumn_gen`
- **Conv 改点（6 hunks）**：`sqlglot/optimizer/qualify_columns.py`
- **Disc 真实改点（8 hunks）**：`sqlglot/optimizer/qualify_columns.py, sqlglot/dialects/clickhouse.py, sqlglot/generators/clickhouse.py`（Clue 文件：`sqlglot/dialects/clickhouse.py, sqlglot/generators/clickhouse.py`）
- **反直觉差异机理**：qualify_columns alias-dot conversion depends on ClickHouse.PREFER_PROJECTION_ALIASES_IN_DOT_PATHS and ClickHouseGenerator.dot_sql collapsing multi-hop Dot chains via getSubcolumn().
- **9 模型实测（`V10_conv` / `V10_disc`）**：`gpt-6.2-astra med`: HID(26t) / HID(39t) · `swe-2.1 med`: LIM(40t) / LIM(40t) · `swe-2.1 high*`: LIM(40t) / LIM(40t) · `gpt-6.2-sol med`: HID(22t) / HID(27t) · `swe-2 high`: LIM(40t) / LIM(40t) · `swe-2 max`: LIM(40t) / LIM(40t) · `ds-flash low`: LIM(40t) / LIM(40t) · `ds-flash med`: LIM(40t) / LIM(40t) · `ds-flash high`: LIM(40t) / LIM(40t)

**原题 Prompt（`conv` 与 `disc` 逐字一致）：**

> Fix ClickHouse column qualification and SQL generation when dotted field references target a projection alias rather than a source table column (e.g., `'{"x":1}'::JSON AS obj, obj.x` vs `src.obj.x`, or `WHERE obj.nested."Field Name" = 1`): expand dotted alias paths cleanly without breaking correlated subqueries or inner-scope shadows, and generate multi-level non-column JSON subcolumn lookups via `getSubcolumn(...)`.

## 3. 4 道高难陌生冷启动题（`V_U01..V_U04`）

考察在**无跨题同名套路**、且结构分布在陌生/私有或深度优化路径下，模型能否通过目录与少量高信息锚点文件建立心智模型并一次性收口复杂回归。

### V_U01 — `dorami_podcast_transcript_dedup`

- **仓源 / Commit**：`local:DoramiSourceArchive` @ `d1d215c`（共 `52` 文件，语言 `zh`）
- **结构锚点 / 修改目标**：锚点 `src/services/podcast_worker_contracts.py` · 涉及源码 `src/services/podcast_worker_contracts.py, src/services/podcast_transcript_dedup.py`（`3` hunks）
- **9 模型实测**：`gpt-6.2-astra med`: PASS(8t) · `swe-2.1 med`: PASS(11t) · `swe-2.1 high*`: PASS(22t) · `gpt-6.2-sol med`: PASS(17t) · `swe-2 high`: PASS(10t) · `swe-2 max`: PASS(13t) · `ds-flash low`: PASS(21t) · `ds-flash med`: PASS(33t) · `ds-flash high`: PASS(30t)

**原题 Prompt：**

> 修复播客多通道逐字稿去重模块（`podcast_transcript_dedup`）中的三处准确性缺陷：1) 中日韩等非拉丁连续文字拆分为按字符序列匹配，以支持跨段重切分后的去重；2) 模糊匹配的时间覆盖度只能基于真正贡献了匹配词条的参考段集合计算，且须同时满足原始无容差覆盖下限，不能被相邻无关段或其它通道时间线凑数；3) 二阶段短句放行只能参照「已由较长模糊匹配佐证过（>= 4 token）」的参考通道，精确短句匹配本身不能把参考通道升级为可佐证通道。

### V_U02 — `real_sqlglot_unnest_subqueries`

- **仓源 / Commit**：`github:sqlglot` @ `d1db7a9e8b76b0bf6146087cbea5b460cbcaad83`（共 `145` 文件，语言 `en`）
- **结构锚点 / 修改目标**：锚点 `sqlglot/optimizer/optimizer.py` · 涉及源码 `sqlglot/optimizer/optimizer.py, sqlglot/optimizer/unnest_subqueries.py`（`5` hunks）
- **9 模型实测**：`gpt-6.2-astra med`: HID(19t) · `swe-2.1 med`: HID(35t) · `swe-2.1 high*`: LIM(40t) · `gpt-6.2-sol med`: HID(38t) · `swe-2 high`: PASS(20t) · `swe-2 max`: HID(32t) · `ds-flash low`: PASS(40t) · `ds-flash med`: LIM(40t) · `ds-flash high`: LIM(40t)

**原题 Prompt：**

> Fix scalar subquery unnesting in SQLGlot's optimizer: an outer query containing window functions without `GROUP BY` or true aggregate projections must NOT be treated as aggregated (wrapping hoisted columns in `MAX()` breaks SQLite/SQL semantics and row count); furthermore, preserve unnested scalar subqueries when evaluated post-aggregation or alongside `HAVING` without aggregates, set operations, or `ALL (...)` quantified comparisons.

### V_U03 — `research_microsleep_data`

- **仓源 / Commit**：`local:research` @ `HEAD`（共 `65` 文件，语言 `zh`）
- **结构锚点 / 修改目标**：锚点 `main/xiaohei4b_microsleep.py` · 涉及源码 `main/xiaohei4b_microsleep.py, main/microsleep_data.py`（`3` hunks）
- **9 模型实测**：`gpt-6.2-astra med`: PASS(9t) · `swe-2.1 med`: PASS(12t) · `swe-2.1 high*`: PASS(12t) · `gpt-6.2-sol med`: PASS(9t) · `swe-2 high`: HID(15t) · `swe-2 max`: HID(14t) · `ds-flash low`: PASS(13t) · `ds-flash med`: PASS(19t) · `ds-flash high`: PASS(26t)

**原题 Prompt：**

> 修复 `main/microsleep_data.py` 数据调度与审计模块中的三处缺陷：1) `iter_length_aware_batches` 须按 `(batch_len * max_len_in_batch) <= max_padded_tokens` 填充上限切批（而非按未填充长度累加）；2) `DriftAdaptiveAnchorSampler` 在探索轮询时避免连续两步抽到同一锚点（`n > 1` 且上一步刚命中时顺延），在漂移重采样时遵守受限于已观测池大小的 `cooldown` 冷却期；3) `audit_anchor_or_pass_reply` 在检查“中文提问却纯英文作答”时，须先剥离围栏代码块（```...```）与 `<tool_call>` 标签再统计英文散文词数，并豁免明确要求“英文 / 翻译”的提示词。

### V_U04 — `real_lark_scan_frontends`

- **仓源 / Commit**：`github:lark` @ `fadf3f8fa00997bf4270ad91690c68a883b3b6b6`（共 `52` 文件，语言 `en`）
- **结构锚点 / 修改目标**：锚点 `lark/lark.py` · 涉及源码 `lark/lark.py, lark/parser_frontends.py`（`7` hunks）
- **9 模型实测**：`gpt-6.2-astra med`: PASS(13t) · `swe-2.1 med`: PASS(14t) · `swe-2.1 high*`: PASS(19t) · `gpt-6.2-sol med`: PASS(11t) · `swe-2 high`: PASS(19t) · `swe-2 max`: PASS(23t) · `ds-flash low`: PASS(17t) · `ds-flash med`: PASS(40t) · `ds-flash high`: PASS(31t)

**原题 Prompt：**

> Harden `Lark.scan()` configuration validation and callback error handling in Lark: validate unsupported configurations (`parser != 'lalr'`, lexer-only `parser=None`, `postlex`, or custom lexer classes) eagerly when `scan()` is called rather than lazily on first iteration; propagate `ConfigurationError` raised inside user lexer callbacks instead of swallowing it as `ValueError`; and check `start_pos`/`end_pos` on every replayed matched token.
