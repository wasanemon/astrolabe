# Astrolabe

**Astrolabe: Learning Transferable Design Principles for Workload-Specific Concurrency Control Synthesis**  
（並行性制御の設計変更の効き方が反転する条件を競合の仕組みから説明し、未知のワークロードと未知の設計の組み合わせで予測・合成する研究）

---

## ディレクトリ構成

```text
astrolabe/
├── README.md                                        # プロジェクト概要・ディレクトリ案内
├── docs/                                            # 研究方針・RQ整理ドキュメント
│   ├── astrolabe.md                                 # Astrolabe 研究方針書（メイン設計文書）
│   └── RQ.md                                        # 研究ゴールと初回実験RQの整理（初期構想メモ）
└── papers/                                          # 関連論文アーカイブ（全文PDF 36本・5カテゴリ分類）
    ├── README.md                                    # 全論文の書誌情報・方針書での位置づけ・優先精読リスト
    ├── 01_llm_cc_and_evo_synthesis/                 # 1. LLMによるCC合成・知識活用型の進化探索（6本）
    ├── 02_cc_interactions_and_benchmarks/           # 2. CC設計変更の反転・相互作用・性能モデル・測定基盤（6本）
    ├── 03_learned_and_modular_cc/                   # 3. 学習型・適応型・モジュラ並行性制御（10本）
    ├── 04_transfer_and_configurable_systems/        # 4. 設定効果のワークロード依存性と環境間知識転移（8本）
    └── 05_cc_protocol_families/                     # 5. マルチコアCC主要プロトコル群（設計変更の出典）（6本）
```

---

## 主要ドキュメント

- **[docs/astrolabe.md](./docs/astrolabe.md)**  
  Astrolabe 研究方針書。並行性制御（CC）の設計変更の効果 $\Delta(P, d, W)$ が反転する条件の説明と未知条件での予測、既存研究との線引き、予備実験の結果に応じた3通りの論文設計（A / B / C）、評価設計、意思決定事項、および最初の作業リスト。
- **[docs/RQ.md](./docs/RQ.md)**  
  初期構想時点での研究全体のゴールと初回実験RQの整理。
- **[papers/README.md](./papers/README.md)**  
  収集済み関連論文 **36本**（＋クローズドアクセス書誌3本）の書誌情報と、[docs/astrolabe.md](./docs/astrolabe.md) における各論文の位置づけ・優先精読リンク一覧。
