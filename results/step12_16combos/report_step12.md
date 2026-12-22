# 手順12 監査・検査報告書（4改造・16通り）

## 1. 4つの独立な設計変更とコンパイル時フラグ対応

コミット: `astrolabe-main` @ `937d5b07d35bf9a05ffa85fb7cf3f0c1110413f1`（差分: `diff_step12_early_val.patch`）

| 記号 | 設計変更 | オフ（元の Silo 側） | オン |
|---|---|---|---|
| **A** | 先行ロック（ホット行書込時に初回アクセスでロック） | `-DCCBENCH_SILO_EARLY_LOCK_HOT=0` | `-DCCBENCH_SILO_EARLY_LOCK_HOT=1` |
| **B** | 待機（書込ロック競合時に中断せず待機、A・コミット時共通） | `-DCCBENCH_NO_WAIT_LOCKING_IN_VALIDATION=1` | `-DCCBENCH_NO_WAIT_LOCKING_IN_VALIDATION=0` |
| **C** | バックオフ（中断時の指数バックオフ、CCBench 既存機能） | `-DCCBENCH_BACK_OFF=0` | `-DCCBENCH_BACK_OFF=1` |
| **D** | 早期検証（操作が半分終わった時点で1回、`read_set_` の版変化で即中断） | `-DCCBENCH_SILO_EARLY_VALIDATION=0` | `-DCCBENCH_SILO_EARLY_VALIDATION=1` |

## 2. コード差分監査（変更 D および A・B・C との相互作用）

1. **実行タイミング**: `include/ycsb.hh` の `YcsbWorkload::runHot` 内（`#if defined(SILO_EARLY_VALIDATION) && SILO_EARLY_VALIDATION`）にて、`tx.pro_set_.size() >= 2 && i + 1 == tx.pro_set_.size() / 2` の操作完了直後に 1 試行あたり 1 回のみ `tx.earlyValidation()` を呼ぶ。`SILO_EARLY_VALIDATION=0` のときはプリプロセッサで完全に除去される。
2. **検証条件**: `cc/silo/transaction.cc` の `TxExecutor::earlyValidation()` は `read_set_` を走査し、`epoch` または `tid` が読取時点と異なる場合のみ `status_ = TransactionStatus::aborted` として `false` を返す。
   - `check.lock` ビットは検査せず、他者がロック中というだけでは中断しない。
   - `#if SILO_EARLY_LOCK_HOT` 有効時、`holdsEarlyLock(re.rcdptr_)` が真の行（自分が先行ロックした行）はスキップし、変化と見なさない。
3. **中断時クリーンアップ（A×C×D 相互作用）**: 早期検証失敗時は `aborted = true; break;` により既存の `tx.abort()` パスへ合流し、`TxExecutor::abort()` の先頭で `releaseEarlyLocks()` が呼ばれた**後**に `#if BACK_OFF` の `Backoff::backoff()` が実行されるため、先行ロックを保持したままバックオフに入ることはない。
4. **実トレースでの発火確認**（`audit_16combos.log` 末尾、`pos=head, max_ope=32, hot_num=1, ronly=50%`）:
   - `D=0`（`none`, `A`）では操作数 16 時点の中断は `0` 件。
   - `D=1` では `D` で `41,605` 件、`AD` で `1,436` 件の操作数 16（ちょうど半分）時点での早期中断が記録された。
5. **測定用バイナリの分離確認**（`CCBENCH_TRACE=0`）:
   - `nm -C` によりトレース関連シンボル（`YcsbTrace|writeTrace|ycsb_trace_dir`）が `0` 件であることを確認。

## 3. 16通りすべての検査器（`checker/check_trace`）実行結果

全ログ: `audit_16combos.log`

- `Release` ビルド（`VAL_SIZE=8, CCBENCH_TRACE=1`）で `(A, B, C, D) ∈ {0, 1}^4` の **全16通り**（`none, A, B, C, D, AB, AC, AD, BC, BD, CD, ABC, ABD, ACD, BCD, ABCD`）を個別にビルドし、高競合条件（`max_ope=8, hot_num=1, ronly=50%, tuple_num=200, 8スレッド, 1秒`）の `pos=head` と `pos=tail` の計 **32 トレース**を検査器 `checker/check_trace` にかけた結果、**32/32 すべてで `[CHECK PASS]`（依存グラフの循環・+1加算合計不一致等の違反は見つからなかった）**。
- さらに `ABCD`（4改造すべて有効）を `Debug + AddressSanitizer` でビルドして `pos=head`・`pos=tail` を実行・検査した結果も、メモリエラーおよび検査器違反ともに **違反は見つからなかった**。
