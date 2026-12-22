#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <set>
#include <string>
#include <vector>

#define GLOBAL_VALUE_DEFINE
#include "cc/silo/include/common.hh"
#include "include/ycsb.hh"

namespace {

void fail(const std::string& msg) {
  std::cerr << "[AUDIT FAIL] " << msg << std::endl;
  std::exit(1);
}

} // namespace

int main() {
  const std::vector<std::string> positions = {"head", "tail"};
  const std::vector<std::uint64_t> op_counts = {4, 32};
  const std::vector<std::uint64_t> hot_nums = {1, 8, 64};
  const std::vector<std::uint64_t> hot_ratios = {0, 50, 90};

  constexpr std::uint64_t kTupleNum = 1000000;
  constexpr std::size_t kTrialsPerCond = 50000;

  FLAGS_ycsb_hot_workload = true;
  FLAGS_ycsb_tuple_num = kTupleNum;

  Xoroshiro128Plus rnd;
  rnd.s[0] = 0x123456789abcdef0ULL;
  rnd.s[1] = rnd.splitMix64(rnd.s[0]);

  std::size_t cond_idx = 0;
  std::vector<Procedure> pro;

  for (const auto& pos : positions) {
    for (auto K : op_counts) {
      for (auto H : hot_nums) {
        for (auto ratio : hot_ratios) {
          ++cond_idx;
          FLAGS_ycsb_hot_pos = pos;
          FLAGS_ycsb_max_ope = K;
          FLAGS_ycsb_hot_num = H;
          FLAGS_ycsb_hot_ronly_ratio = ratio;

          YcsbWorkload::validateHotWorkloadParameter();
          const bool hot_at_tail = (pos == "tail");
          const std::size_t expected_hot_idx = hot_at_tail ? (K - 1) : 0;
          const std::uint64_t cold_space = kTupleNum - H;

          std::vector<std::uint64_t> hot_key_hist(H, 0);
          std::vector<std::uint64_t> cold_bucket_hist(10, 0);
          std::uint64_t hot_read_count = 0;
          std::uint64_t cold_read_count = 0;
          std::uint64_t cold_total_count = 0;

          for (std::size_t t = 0; t < kTrialsPerCond; ++t) {
            TxType tx_type = makeHotProcedure(pro, rnd, hot_at_tail);

            if (pro.size() != K) {
              fail("pro.size() != K");
            }

            std::set<std::uint64_t> seen_keys;
            bool all_read = true;
            std::size_t hot_found_count = 0;

            for (std::size_t i = 0; i < K; ++i) {
              const auto key = pro[i].key_;
              const auto ope = pro[i].ope_;

              if (ope != Ope::READ && ope != Ope::READ_MODIFY_WRITE) {
                fail("Unexpected operation (blind WRITE is forbidden)");
              }
              if (ope != Ope::READ) {
                all_read = false;
              }
              if (!seen_keys.insert(key).second) {
                fail("Duplicate key within single transaction");
              }

              if (key < H) {
                ++hot_found_count;
                if (i != expected_hot_idx) {
                  fail("Hot key appeared at wrong position");
                }
                ++hot_key_hist[key];
                if (ope == Ope::READ) {
                  if (tx_type != TxType::HotRead) {
                    fail("TxType mismatch for hot READ");
                  }
                  ++hot_read_count;
                } else {
                  if (tx_type != TxType::HotWrite) {
                    fail("TxType mismatch for hot RMW");
                  }
                }
              } else {
                if (key >= kTupleNum) {
                  fail("Cold key out of [H, tuple_num) range");
                }
                if (i == expected_hot_idx) {
                  fail("Cold key appeared at hot position");
                }
                std::size_t b =
                    static_cast<std::size_t>(((key - H) * 10) / cold_space);
                if (b >= 10) b = 9;
                ++cold_bucket_hist[b];
                ++cold_total_count;
                if (ope == Ope::READ) {
                  ++cold_read_count;
                }
              }
            }

            if (hot_found_count != 1) {
              fail("Transaction did not contain exactly 1 hot key");
            }
            if (pro.front().ronly_ != all_read) {
              fail("pro.front().ronly_ flag mismatch");
            }
          }

          // Check hot read-only ratio
          if (ratio == 0) {
            if (hot_read_count != 0) {
              fail("Expected 0 hot_read_count when ratio == 0");
            }
          } else {
            const double p = static_cast<double>(ratio) / 100.0;
            const double obs =
                static_cast<double>(hot_read_count) / kTrialsPerCond;
            const double sigma =
                std::sqrt(p * (1.0 - p) / static_cast<double>(kTrialsPerCond));
            if (std::abs(obs - p) > 4.5 * sigma) {
              fail("Hot read ratio outside 4.5-sigma bound: obs=" +
                   std::to_string(obs) + " exp=" + std::to_string(p));
            }
          }

          // Check cold read-only ratio == 0.5
          {
            const double obs =
                static_cast<double>(cold_read_count) / cold_total_count;
            const double sigma =
                std::sqrt(0.25 / static_cast<double>(cold_total_count));
            if (std::abs(obs - 0.5) > 4.5 * sigma) {
              fail("Cold read ratio outside 4.5-sigma bound: obs=" +
                   std::to_string(obs));
            }
          }

          // Check hot key uniformity across [0, H)
          if (H > 1) {
            const double p = 1.0 / static_cast<double>(H);
            const double exp_cnt = kTrialsPerCond * p;
            const double sigma =
                std::sqrt(kTrialsPerCond * p * (1.0 - p));
            for (std::uint64_t hk = 0; hk < H; ++hk) {
              if (std::abs(static_cast<double>(hot_key_hist[hk]) - exp_cnt) >
                  4.5 * sigma) {
                fail("Hot key uniformity outside 4.5-sigma bound");
              }
            }
          }

          // Check cold key uniformity across 10 deciles of [H, N)
          {
            const double p = 0.1;
            const double exp_cnt = cold_total_count * p;
            const double sigma =
                std::sqrt(cold_total_count * p * (1.0 - p));
            for (std::size_t b = 0; b < 10; ++b) {
              if (std::abs(static_cast<double>(cold_bucket_hist[b]) - exp_cnt) >
                  4.5 * sigma) {
                fail("Cold key decile uniformity outside 4.5-sigma bound");
              }
            }
          }
        }
      }
    }
  }

  // Test ycsbIncrementValue on 8-byte buffer
  {
    char buf_a[8] = {};
    char buf_b[8] = {};
    for (std::uint64_t step = 1; step <= 1000; ++step) {
      ycsbIncrementValue(buf_b, buf_a);
      std::uint64_t v = 0;
      std::memcpy(&v, buf_b, sizeof(v));
      if (v != step) fail("ycsbIncrementValue mismatch");
      std::memcpy(buf_a, buf_b, sizeof(buf_a));
    }
  }

  std::cout << "[AUDIT PASS] Verified all " << cond_idx
            << " conditions x " << kTrialsPerCond
            << " transactions = " << (cond_idx * kTrialsPerCond)
            << " generated transactions with zero violations." << std::endl;
  return 0;
}
