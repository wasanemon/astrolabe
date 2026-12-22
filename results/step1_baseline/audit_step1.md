# 手順1 監査記録：無改造 Silo のビルドと基準値測定

- **日時**: 2026-12-22 23:48〜23:51 JST
- **対象コミット**: 上流 CCBench `1facfbce71ec57ee5efa4164b46e57735cb47db8`（`git status --porcelain` 空＝変更なし）
- **測定環境**: Sirius 計算ノード `a05` 専有（PBS ジョブ `72013.pbs`, `gen` キュー, `select=4:ncpus=24:mem=124gb:ngpus=1`, `place=group=host`, `Cpus_allowed_list: 0-95`）
  - CPU: AMD Instinct MI300A × 4 ソケット（24 物理コア/ソケット = 計 96 物理コア、SMT 無効 `コアあたりのスレッド数: 1`）
  - コンパイラ: `g++ (GCC) 14.2.1`, `Release` ビルド
  - 校正済み TSC 周波数: `clocks_per_us = 3700`（全試行で `actual_extime = 10` を確認）
  - 既定コンパイルオプション: `ADD_ANALYSIS=0, BACK_OFF=1, KEY_SIZE=8, MASSTREE_USE=1, NO_WAIT_LOCKING_IN_VALIDATION=1, VAL_SIZE=4, WAL=0`
- **測定条件**: 48 スレッド固定（物理コア `0..47` に 1 スレッドずつピン留め）、`tuple_num=1,000,000`, `max_ope=10`, `rratio=50`, `rmw=true`, 10 秒 × 5 回

## 基準値（生データは `summary.csv` および `raw_*.txt` に保存）

| 条件 | TPS (5回: rep1..rep5) | 平均 TPS | 標準偏差 (CV) | 中断率範囲 |
| --- | --- | --- | --- | --- |
| `skew=0.0` | 3,645,080 / 3,659,565 / 3,670,186 / 3,685,227 / 3,679,237 | 3,667,859 | 15,998 (0.44%) | 0.0010 – 0.0010 |
| `skew=0.9` | 441,346 / 417,938 / 426,550 / 416,822 / 429,445 | 426,420 | 9,908 (2.32%) | 0.3139 – 0.3211 |

## 監査メモ
- ビルド・実行ともに違反は見つからなかった。
- 48 スレッドは物理コア `0..47`（NUMA node 0, 1）に配置される。手順1では `numactl --interleave=all`（node 0〜3）で実行したが、手順6・8ではスレッドが存在する NUMA node に合わせるか全ノードインターリーブに固定するか統一して記録する。
