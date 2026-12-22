# 関連論文一覧（Astrolabe Literature Archive）

[docs/astrolabe.md](../docs/astrolabe.md)（「Astrolabe 研究方針書」）で直接引用されている先行研究を中心に、設計変更パーツの出典プロトコル・評価基盤を含む **全文PDF 36本** を5カテゴリに整理しています（出版社ペイウォールによりオープンアクセスPDFが存在しない3本も末尾に書誌を記録しています）。

- **【方針書引用】**：[docs/astrolabe.md](../docs/astrolabe.md) 本文中で直接言及・線引き・比較対象としている論文（オープンアクセス16本すべて収録済み。方針書で「本文未読」と記載されていた `Polyjuice` と `CCBench` の全文PDFも収録済み）
- **★最初の作業**：方針書の「最初の作業」第1項（`STOv2、HakiCC、Mühlbauer 2023、HyPerf、SysInsight、L2Sの原典を読み、私たちとの違いを1枚にまとめる`）の対象6論文

---

## ★「最初の作業」精読対象6論文へのクイックリンク

1. **STOv2** — [2020_STOv2_Opportunities_for_Optimism_Contended_Multicore.pdf](./02_cc_interactions_and_benchmarks/2020_STOv2_Opportunities_for_Optimism_Contended_Multicore.pdf)
2. **HakiCC** — [2026_HakiCC_LLM_Multi-Agent_CC_Design.pdf](./01_llm_cc_and_evo_synthesis/2026_HakiCC_LLM_Multi-Agent_CC_Design.pdf)
3. **Mühlbauer 2023** — [2023_Muehlbauer_Impact_of_Workloads_Configurable_Systems.pdf](./04_transfer_and_configurable_systems/2023_Muehlbauer_Impact_of_Workloads_Configurable_Systems.pdf)
4. **HyPerf** — [2026_HyPerf_Bayesian_Multi-Level_Performance_Models.pdf](./04_transfer_and_configurable_systems/2026_HyPerf_Bayesian_Multi-Level_Performance_Models.pdf)
5. **SysInsight** — [2026_SysInsight_Code-Driven_LLM_DBMS_Tuning.pdf](./04_transfer_and_configurable_systems/2026_SysInsight_Code-Driven_LLM_DBMS_Tuning.pdf)
6. **L2S** — [2018_L2S_Learning_to_Sample_Configurable_Systems.pdf](./04_transfer_and_configurable_systems/2018_L2S_Learning_to_Sample_Configurable_Systems.pdf)

---

## 1. LLMによるCC合成・知識活用型の進化探索 (`01_llm_cc_and_evo_synthesis/`)

| ファイル | 年・会議 / 出典 | タイトル・著者 | 方針書における位置づけ |
|---|---|---|---|
| [2026_LogPoseCC_Cost-Efficient_CC_Synthesis.pdf](./01_llm_cc_and_evo_synthesis/2026_LogPoseCC_Cost-Efficient_CC_Synthesis.pdf) | 2026 (arXiv:2612.20378) | **LogPoseCC: Cost-Efficient Concurrency Control Synthesis via Early Candidate Selection**<br>Yusuke Miyazaki, Hideyuki Kawashima | **【方針書引用】** 本研究の直接の前身であり最強の転移なし比較対象（1候補約3.4ドルでの設計・50反復選別）。性能上限が主に Stage 1 の初期設計で決まることを示し、Astrolabe の問い（最初にどの設計を選ぶか）の動機を与える。 |
| [2026_HakiCC_LLM_Multi-Agent_CC_Design.pdf](./01_llm_cc_and_evo_synthesis/2026_HakiCC_LLM_Multi-Agent_CC_Design.pdf) | 2026 (arXiv:2610.00889) | **HakiCC: LLM-Driven Multi-Agent Design and Optimization of Concurrency Control Protocols**<br>Farzad Habibi, Juncheng Fang, Faisal Nawab | **【方針書引用 / ★最初の作業】** RQ1（「LLMは環境に合うCCを作れるか」）の前提として引用し、RQ4 の転移なし探索ベースラインとして比較。 |
| [2026_eMemEvo_Adaptive_Cross-Task_Memory_Transfer.pdf](./01_llm_cc_and_evo_synthesis/2026_eMemEvo_Adaptive_Cross-Task_Memory_Transfer.pdf) | 2026 (arXiv:2608.12522) | **$\varepsilon$-MemEvo: Adaptive Cross-Task Memory Transfer for LLM Program Evolution**<br>Aofan Liu, Shiyuan Song, Yiyan Qi | **【方針書引用】** タスク非依存の戦術メモリと適応的注入ゲートでLLMプログラム進化の知識を別タスクへ転移（負の転移抑制を含む）。評価の比較対象「自然言語の知識をLLMに渡す方法（ε-MemEvo型）」の原典。 |
| [2026_AtumAI_Agentic_Generation_Control-Plane_Policies.pdf](./01_llm_cc_and_evo_synthesis/2026_AtumAI_Agentic_Generation_Control-Plane_Policies.pdf) | 2026 (arXiv:2608.02569) | **AtumAI: A Principled Framework for Agentic Generation of Datacenter Control-Plane Policies**<br>Qiushi Lin, Chaojie Zhang, Íñigo Goiri, Aditya Akella, Ricardo Bianchini, Jovan Stojkovic | **【方針書引用】** システム制御ポリシー生成における知識転移および「ML予測＋LLM実装」に近いエージェント構成の先行例（「構成自体は手段として扱い新規性に数えない」とする線引き根拠）。 |
| [2026_ADRS_AI-Driven_Research_for_Databases.pdf](./01_llm_cc_and_evo_synthesis/2026_ADRS_AI-Driven_Research_for_Databases.pdf) | 2026 (arXiv:2604.06566) | **AI-Driven Research for Databases**<br>Audrey Cheng et al. | LogPoseCC・HakiCC 双方が基盤として引用する LLM 駆動の DB アルゴリズム探索研究。 |
| [2025_AlphaEvolve_Coding_Agent_Algorithmic_Discovery.pdf](./01_llm_cc_and_evo_synthesis/2025_AlphaEvolve_Coding_Agent_Algorithmic_Discovery.pdf) | 2025 (arXiv:2506.13131) | **AlphaEvolve: A Coding Agent for Scientific and Algorithmic Discovery**<br>Alexander Novikov et al. | HakiCC / LogPoseCC Stage 2（OpenEvolve）の基盤である進化的コード探索エージェント。 |

---

## 2. CC設計変更の反転・相互作用・性能モデル・測定基盤 (`02_cc_interactions_and_benchmarks/`)

| ファイル | 年・会議 / 出典 | タイトル・著者 | 方針書における位置づけ |
|---|---|---|---|
| [2020_STOv2_Opportunities_for_Optimism_Contended_Multicore.pdf](./02_cc_interactions_and_benchmarks/2020_STOv2_Opportunities_for_Optimism_Contended_Multicore.pdf) | PVLDB 2020 (Vol. 13, No. 5)<br>DOI: 10.14778/3377369.3377373 | **Opportunities for Optimism in Contended Main-Memory Multicore Transactions**<br>Yihe Huang, William Qian, Eddie Kohler, Barbara Liskov, Liuba Shrira | **【方針書引用 / ★最初の作業】** 実際の CC において同一の設計変更の効果がワークロード間で反転（TPC-C 0.62倍 vs YCSB 5.68倍）し、単独では効かない変更の組み合わせで相乗効果（0.95倍→3.38倍）が生じることを示した最重要先行研究。「最初の作業」第2項の分析対象。 |
| [2020_CCBench_Analysis_of_CC_Protocols_In-Memory.pdf](./02_cc_interactions_and_benchmarks/2020_CCBench_Analysis_of_CC_Protocols_In-Memory.pdf) | PVLDB 2020 (Vol. 13, No. 13)<br>DOI: 10.14778/3424573.3424575 | **An Analysis of Concurrency Control Protocols for In-Memory Databases with CCBench**<br>Takayuki Tanabe, Takashi Hoshino, Hideyuki Kawashima, Jun Nemoto, Masahiro Tanaka, Osamu Tatebe | **【方針書引用（全文収録済）】** 段階0「測定基盤」の第一候補。同一基盤上で複数の CC 最適化要素とワークロード競合条件を切り替えて評価・相互作用を分析している。 |
| [1985_Agrawal_CC_Performance_Modeling_Alternatives_Implications_SIGMOD.pdf](./02_cc_interactions_and_benchmarks/1985_Agrawal_CC_Performance_Modeling_Alternatives_Implications_SIGMOD.pdf) | SIGMOD 1985<br>（※1987 ACM TODS 版 `10.1145/32204.32220` の原著会議版） | **Models for Studying Concurrency Control Performance: Alternatives and Implications**<br>Rakesh Agrawal, Michael J. Carey, Miron Livny | **【方針書引用】** 待機（ブロッキング）と再実行（即時アボート）の優劣が計算資源量（マルチプログラミング度・CPU/並列資源）の前提によって逆転することを解明した古典（環境 $W$ にハードウェアとスレッド数を含める根拠）。※1987 TODS 論文は ACM ペイウォールのためオープンアクセス可能な SIGMOD '85 原著版を収録。 |
| [2014_DBx1000_Staring_into_the_Abyss_1000_Cores.pdf](./02_cc_interactions_and_benchmarks/2014_DBx1000_Staring_into_the_Abyss_1000_Cores.pdf) | PVLDB 2014 (Vol. 8, No. 3) | **Staring into the Abyss: An Evaluation of Concurrency Control with One Thousand Cores**<br>Xiangyao Yu, George Bezerra, Andrew Pavlo, Srinivas Devadas, Michael Stonebraker | HakiCC / LogPoseCC のインメモリ CC エンジンのモデルである DBx1000 の原典（CCBench と並ぶ測定基盤比較の参照先）。 |
| [2016_Orthrus_Design_Principles_High_Contention_OLTP.pdf](./02_cc_interactions_and_benchmarks/2016_Orthrus_Design_Principles_High_Contention_OLTP.pdf) | SIGMOD 2016 (arXiv:1512.06168) | **Design Principles for Scaling Multi-core OLTP Under High Contention**<br>Kun Ren, Jose M. Faleiro, Daniel J. Abadi | 高競合 OLTP における性能劣化要因の切り分けと CC 設計原理の分析。 |
| [2013_OLTP-Bench_Extensible_Testbed_AuctionMark.pdf](./02_cc_interactions_and_benchmarks/2013_OLTP-Bench_Extensible_Testbed_AuctionMark.pdf) | PVLDB 2013 (Vol. 7, No. 4) | **OLTP-Bench: An Extensible Testbed for Benchmarking Relational Databases**<br>Djellel Eddine Difallah, Andrew Pavlo, Carlo Curino, Philippe Cudré-Mauroux | 段階2・3で最後まで学習から除外する実ベンチマーク **AuctionMark** を収録した OLTP テストベッド原典。 |

---

## 3. 学習型・適応型・モジュラ並行性制御 (`03_learned_and_modular_cc/`)

| ファイル | 年・会議 / 出典 | タイトル・著者 | 方針書における位置づけ |
|---|---|---|---|
| [2017_ACC_Adaptive_Concurrency_Control.pdf](./03_learned_and_modular_cc/2017_ACC_Adaptive_Concurrency_Control.pdf) | CIDR 2017 | **Adaptive Concurrency Control: Despite the Looking Glass, One Concurrency Control Does Not Fit All**<br>Dixin Tang, Hao Jiang, Aaron J. Elmore | **【方針書引用】** ワークロード特性から既製の CC 方式を選ぶ手法（「既製品の範囲を超えられない」先行例、および評価の比較対象「ACC型」）。 |
| [2021_Polyjuice_Learned_Concurrency_Control.pdf](./03_learned_and_modular_cc/2021_Polyjuice_Learned_Concurrency_Control.pdf) | OSDI 2021 (arXiv:2105.10329) | **Polyjuice: High-Performance Transactions via Learned Concurrency Control**<br>Jiachen Wang et al. | **【方針書引用（全文収録済）】** 細粒度アクションの組み合わせ（相互作用を含むポリシー表）をワークロードごとに進化学習する手法。学んだポリシーはそのワークロード専用になる点の対比対象。 |
| [2026_NeurCC_Concurrency_Control_Learnable_Function.pdf](./03_learned_and_modular_cc/2026_NeurCC_Concurrency_Control_Learnable_Function.pdf) | SIGMOD 2026 (arXiv:2503.10036)<br>DOI: 10.1145/3802088 | **Modeling Concurrency Control as a Learnable Function**<br>Hexiang Pan et al. | **【方針書引用】** CC をルックアップテーブル関数として定式化し、ベイズ最適化＋競合グラフ縮約探索でワークロードごとに学習し直す最新学習型 CC。 |
| [2018_CormCC_Coordination-Free_Mixed_CC.pdf](./03_learned_and_modular_cc/2018_CormCC_Coordination-Free_Mixed_CC.pdf) | USENIX ATC 2018 | **Toward Coordination-free and Reconfigurable Mixed Concurrency Control**<br>Dixin Tang, Aaron J. Elmore | CC を統一的な4フェーズに分解し設計変更を切り替え可能にするアーキテクチャ設計（段階0・段階3のテンプレート実装設計の重要参考資料）。 |
| [2016_MOCC_Mostly-Optimistic_CC.pdf](./03_learned_and_modular_cc/2016_MOCC_Mostly-Optimistic_CC.pdf) | PVLDB 2016 (Vol. 10, No. 2) | **Mostly-Optimistic Concurrency Control for Highly Contended Dynamic Workloads on a Thousand Cores**<br>Tianzheng Wang, Hideaki Kimura | OCC をベースにホットレコードへ選択的ロックを導入するハイブリッド設計（段階1a「先行ロック」等の設計変更実装の参考）。 |
| [2017_Tebaldi_Modular_Concurrency_Control_Next_Level.pdf](./03_learned_and_modular_cc/2017_Tebaldi_Modular_Concurrency_Control_Next_Level.pdf) | SIGMOD 2017 | **Bringing Modular Concurrency Control to the Next Level**<br>Chunzhi Su et al. | 階層的モジュラ CC。 |
| [2015_Callas_Modular_Concurrency_Control.pdf](./03_learned_and_modular_cc/2015_Callas_Modular_Concurrency_Control.pdf) | SOSP 2015 | **High-Performance ACID via Modular Concurrency Control**<br>Chao Xie et al. | Modular CC の基礎理論。 |
| [2025_Rebirth-Retire_Contention-Adaptable_CC.pdf](./03_learned_and_modular_cc/2025_Rebirth-Retire_Contention-Adaptable_CC.pdf) | PVLDB 2025 (Vol. 18, No. 9) | **Rebirth-Retire: A Concurrency Control Protocol Adaptable to Different Levels of Contention**<br>Qian Zhang et al. | 競合強度に応じて振る舞いを変える適応型 CC。 |
| [2025_Hybrid_Deterministic_Nondeterministic_CC.pdf](./03_learned_and_modular_cc/2025_Hybrid_Deterministic_Nondeterministic_CC.pdf) | PVLDB 2025 (Vol. 18, No. 5) | **A Hybrid Approach to Integrating Deterministic and Non-deterministic Concurrency Control in Database Systems**<br>Yinhao Hong et al. | 決定論的・非決定論的 CC の統合ハイブリッド方式。 |
| [2025_TxnSails_Self-Adaptive_Transaction_Scheduling.pdf](./03_learned_and_modular_cc/2025_TxnSails_Self-Adaptive_Transaction_Scheduling.pdf) | PVLDB 2025 (Vol. 18, No. 11) | **TxnSails: Achieving Serializable Transaction Scheduling with Self-Adaptive Isolation Level Selection**<br>Qiyu Zhuang et al. | 学習ベースの自己適応型トランザクションスケジューリング。 |

---

## 4. 設定効果のワークロード依存性と環境間知識転移 (`04_transfer_and_configurable_systems/`)

| ファイル | 年・会議 / 出典 | タイトル・著者 | 方針書における位置づけ |
|---|---|---|---|
| [2017_Jamshidi_Transfer_Learning_Configurable_Systems.pdf](./04_transfer_and_configurable_systems/2017_Jamshidi_Transfer_Learning_Configurable_Systems.pdf) | ASE 2017 (arXiv:1709.02280)<br>DOI: 10.1109/ASE.2017.8115661 | **Transfer Learning for Performance Modeling of Configurable Systems: An Exploratory Analysis**<br>Pooyan Jamshidi, Norbert Siegmund, Miguel Velez, Christian Kästner, Akshay Patel, Yuvraj Agarwal | **【方針書引用】** 設定可能システムの性能効果が環境変化を越えてどこまで保たれるかを分析した先駆的研究（設定オプション対象 vs Astrolabe の CC 構造変更の線引き）。 |
| [2018_L2S_Learning_to_Sample_Configurable_Systems.pdf](./04_transfer_and_configurable_systems/2018_L2S_Learning_to_Sample_Configurable_Systems.pdf) | ESEC/FSE 2018<br>DOI: 10.1145/3236024.3236074 | **Learning to Sample: Exploiting Similarities Across Environments to Learn Performance Models for Configurable Systems**<br>Pooyan Jamshidi, Miguel Velez, Christian Kästner, Norbert Siegmund | **【方針書引用 / ★最初の作業】** 影響の大きい設定や相互作用を別環境へ転移してサンプリング点を選ぶ手法（L2S）。効果の「向き（符号）」まで予測して合成に使う Astrolabe との線引き対象、および評価の比較対象「L2S型」。 |
| [2023_Muehlbauer_Impact_of_Workloads_Configurable_Systems.pdf](./04_transfer_and_configurable_systems/2023_Muehlbauer_Impact_of_Workloads_Configurable_Systems.pdf) | ICSE 2023<br>DOI: 10.1109/ICSE48619.2023.00176 | **Analyzing the Impact of Workloads on Modeling the Performance of Configurable Software Systems**<br>Stefan Mühlbauer, Florian Sattler, Christian Kaltenecker, Johannes Dorn, Sven Apel, Norbert Siegmund | **【方針書引用 / ★最初の作業】** 設定オプションの効果がワークロード間で大きく変動し、H2 データベースではワークロード対の 53.6% で性能関係が単調ですらないことを示した実証研究。 |
| [2026_HyPerf_Bayesian_Multi-Level_Performance_Models.pdf](./04_transfer_and_configurable_systems/2026_HyPerf_Bayesian_Multi-Level_Performance_Models.pdf) | ICSE 2026<br>DOI: 10.1145/3744916.3773131 | **Bayesian Multi-Level Performance Models for Multi-Factor Variability of Configurable Software Systems**<br>Johannes Dorn, Stefan Mühlbauer, Stefan Jahns, Sven Apel, Norbert Siegmund | **【方針書引用 / ★最初の作業】** 設定とワークロードの多因子変動を階層ベイズモデル（HyPerf）で扱い、ワークロード間で共通する効果の割合がシステムごとに 0〜88% と大きく分かれることを示した最新研究。 |
| [2026_SysInsight_Code-Driven_LLM_DBMS_Tuning.pdf](./04_transfer_and_configurable_systems/2026_SysInsight_Code-Driven_LLM_DBMS_Tuning.pdf) | PVLDB 2026 (Vol. 19, No. 6)<br>DOI: 10.14778/3797919.3797940 | **Why Database Manuals Are Not Enough: Efficient and Reliable Configuration Tuning for DBMSs via Code-Driven LLM Agents**<br>Xinyi Zhang et al. | **【方針書引用 / ★最初の作業】** DBMS ソースコード解析と相関ルール抽出により「条件つきの規則」を学んでノブ調整に転移する手法（SysInsight）。現在の CC 設計 $P$ を条件に入れ失敗時の損失も予測する Astrolabe との線引き対象。 |
| [2026_Booster_LLM_Database_Tuning_Prior_History.pdf](./04_transfer_and_configurable_systems/2026_Booster_LLM_Database_Tuning_Prior_History.pdf) | SIGMOD 2026 (arXiv:2510.17748)<br>DOI: 10.1145/3786704 | **This is Going to Sound Crazy, But What If We Used Large Language Models to Boost Automatic Database Tuning Algorithms By Leveraging Prior History?...**<br>William Zhang, Wan Shen Lim, Andrew Pavlo | **【方針書引用】** 過去のチューニング履歴を検索して LLM に渡す環境間転移手法（「やらないこと：過去の事例を検索してLLMに渡すだけの構成にすること（BoosterのCC版と見なされる）」の基準）。 |
| [2017_OtterTune_ML_Database_Tuning.pdf](./04_transfer_and_configurable_systems/2017_OtterTune_ML_Database_Tuning.pdf) | SIGMOD 2017 | **Automatic Database Management System Tuning Through Large-scale Machine Learning**<br>Dana Van Aken, Andrew Pavlo, Geoffrey J. Gordon, Bohan Zhang | Workload Mapping とガウス過程による DB 設定知識転移の古典的基盤。 |
| [2023_OpAdviser_Transfer_Learning_DB_Tuning.pdf](./04_transfer_and_configurable_systems/2023_OpAdviser_Transfer_Learning_DB_Tuning.pdf) | PVLDB 2023 (Vol. 17, No. 3) | **An Efficient Transfer Learning Based Configuration Adviser for Database Tuning**<br>Xinyi Zhang et al. | DB チューニングにおける転移学習と負の転移（Negative Transfer）回避の議論の参考。 |

---

## 5. マルチコアCC主要プロトコル群・設計変更パーツの出典 (`05_cc_protocol_families/`)

段階0〜段階3でベース実装に組み込む設計変更（先行ロック、待機 vs 即時中断、早期検証、バックオフ、早期ロック解放など）の原典プロトコル群です。

| ファイル | 年・会議 / 出典 | タイトル・著者 | 関連する設計要素 |
|---|---|---|---|
| [2013_Silo_Speedy_Transactions_Multicore.pdf](./05_cc_protocol_families/2013_Silo_Speedy_Transactions_Multicore.pdf) | SOSP 2013 | **Speedy Transactions in Multicore In-Memory Databases**<br>Stephen Tu, Wenting Zheng, Eddie Kohler, Barbara Liskov, Samuel Madden | マルチコア OCC の基準設計（STOv2 / CCBench / LogPoseCC の共通ベースライン） |
| [2016_TicToc_Time_Traveling_OCC.pdf](./05_cc_protocol_families/2016_TicToc_Time_Traveling_OCC.pdf) | SIGMOD 2016 | **TicToc: Time Traveling Optimistic Concurrency Control**<br>Xiangyao Yu, Andrew Pavlo, Daniel Sanchez, Srinivas Devadas | データ駆動論理タイムスタンプ検証による偽アボート削減 |
| [2016_IC3_Constrained_Parallel_Execution.pdf](./05_cc_protocol_families/2016_IC3_Constrained_Parallel_Execution.pdf) | SIGMOD 2016 | **Scaling Multicore Databases via Constrained Parallel Execution**<br>Zhaoguo Wang, Shuai Mu, Yang Cui, Han Yi, Haibo Chen, Jinyang Li | 依存追跡と書き込みの段階的早期公開（段階1bで後回し判断とした理由の参照元） |
| [2017_Cicada_Multi-Core_In-Memory_Transactions.pdf](./05_cc_protocol_families/2017_Cicada_Multi-Core_In-Memory_Transactions.pdf) | SIGMOD 2017 | **Cicada: Dependably Fast Multi-Core In-Memory Transactions**<br>Hyeontaek Lim, Michael Kaminsky, David G. Andersen | 競合適応バックオフ・早期検証・多版管理（段階1b候補要素） |
| [2021_Bamboo_Early_Lock_Release_Hotspots.pdf](./05_cc_protocol_families/2021_Bamboo_Early_Lock_Release_Hotspots.pdf) | SIGMOD 2021 (arXiv:2103.09906) | **Releasing Locks As Early As You Can: Reducing Contention of Hotspots by Violating Two-Phase Locking**<br>Zhihan Guo, Kan Wu, Cong Yan, Xiangyao Yu | ホットスポット競合位置に応じた早期ロック解放 |
| [2026_Brook-2PL_High_Contention_Deadlock-Free_2PL.pdf](./05_cc_protocol_families/2026_Brook-2PL_High_Contention_Deadlock-Free_2PL.pdf) | PACMMOD / SIGMOD 2026 (arXiv:2508.18576) | **Brook-2PL: Tolerating High Contention Workloads with A Deadlock-Free Two-Phase Locking Protocol**<br>Farzad Habibi, Juncheng Fang, Tania Lorido-Botran, Faisal Nawab | 静的依存解析に基づく先行ロック順序付け（段階1a候補要素との対比） |

---

## 付録：クローズドアクセス文献（出版社ペイウォールにより公開PDFなし・書誌記録）

以下の3本は [docs/astrolabe.md](../docs/astrolabe.md) でも「本文未読」と明記されている文献であり、オープンアクセス版が存在しないため書誌・DOIのみ記録しています（必要に応じて大学機関アクセスから取得してください）。

| 方針書での呼称 | 年・会議 / 誌名 | タイトル・著者 | DOI |
|---|---|---|---|
| **Gramoli 2015** | NETYS 2015 (Springer LNCS 9466, pp. 278–292) | **Profiling Transactional Applications**<br>Vincent Gramoli, Rachid Guerraoui, Anne-Marie Kermarrec | [10.1007/978-3-319-26850-7_19](https://doi.org/10.1007/978-3-319-26850-7_19) |
| **ProteusTM** | ASPLOS 2016 (pp. 767–781) | **ProteusTM: Abstraction Meets Performance in Transactional Memory**<br>Diego Didona, Nuno Diegues, Rachid Guerraoui, Anne-Marie Kermarrec, Ricardo Neves, Paolo Romano | [10.1145/2872362.2872385](https://doi.org/10.1145/2872362.2872385) |
| **Yu 1993** | Journal of the ACM (JACM), Vol. 40, No. 4, pp. 831–872 (1993) | **On the Analytical Modeling of Database Concurrency Control**<br>Philip S. Yu, Daniel M. Dias, Stephen S. Lavenberg | [10.1145/153724.153733](https://doi.org/10.1145/153724.153733) |
