# Third-Party Licenses & Snapshot Provenance

The benchmark harness, evaluation logic, prompts, and documentation in this repository are released under the [MIT License](LICENSE).

The packaged benchmark dataset (`data/item35_v3_hard.json.gz`) bundles sanitized source-code snapshots extracted from pinned commits of the following upstream open-source projects solely for deterministic offline evaluation, in accordance with each project's license terms:

| Upstream Project | Repository URL | Pinned Commit(s) | License | Copyright Notice |
| --- | --- | --- | --- | --- |
| **urllib3** (`V01`) | https://github.com/urllib3/urllib3 | `ed0ed075c6b93f7c515ebd3abe9a7248507ef8c5` | **MIT** | Copyright (c) 2008-2020 Andrey Petrov and contributors |
| **tenacity** (`V02`) | https://github.com/jd/tenacity | `389aab8b2688f7a1df41c2dd7797eeb18c8baff9` | **Apache-2.0** | Copyright 2016-2018 Julien Danjou; Copyright 2013-2017 Ray Holder, Joshua Harlow, Étienne Bersac, Elisey Zanko |
| **lark** (`V03`, `V_U04`) | https://github.com/lark-parser/lark | `b974caecc8fcffa014afa22ee15b1fdb4a24e489`, `fadf3f8fa00997bf4270ad91690c68a883b3b6b6` | **MIT** | Copyright (c) 2017 Erez Shinan |
| **sqlglot** (`V04`, `V05`, `V06`, `V10`, `V_U02`) | https://github.com/tobymao/sqlglot | `7ca4a44abee05c1a9f679fa36313eeaf84c79e9c`, `1f6b51a1b8ac9313a9c4ee68cdc76a93b5686165`, `709b6c0f58b38a5561ae5ebbebbacfa787f480be`, `f95fca8a6a9b34faabc05f31109f6fb10d051f40`, `d1db7a9e8b76b0bf6146087cbea5b460cbcaad83` | **MIT** | Copyright (c) 2026 Toby Mao |
| **packaging** (`V07`) | https://github.com/pypa/packaging | `f1c57155f97329b1723b3c088dd664f9294f3d25` | **Apache-2.0 OR BSD-2-Clause** | Copyright (c) Donald Stufft and individual contributors |
| **networkx** (`V08`, `V09`) | https://github.com/networkx/networkx | `416c3e26da0567c9242aa415810dcffca27d625f`, `083e47255d7087340e97ec13d256e9241ec25e77` | **BSD-3-Clause** | Copyright (c) 2004-2026, NetworkX Developers |

In addition:
- `V_U01` (`podcast_transcript_dedup.py`, from `DoramiSourceArchive` commit `d1d215c`) and `V_U03` (`microsleep_data.py`) are author-contributed pure-stdlib snapshots released under the repository's **MIT License**.
- All test fixtures and hidden verification suites written specifically for this benchmark remain under the **MIT License**.
