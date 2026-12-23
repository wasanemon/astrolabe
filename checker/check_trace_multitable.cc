// Specification-based black-box multi-table serializability (WW/WR/RW +
// range-scan phantom DSG cycle), version-chain, YCSB (+1 per-op & global
// conservation), and TPC-C consistency invariant checker for Astrolabe Stage 2.
//
// Written by the Auditor purely from the trace_v2 format specification,
// incorporating Checkpoint 1 audit strengthenings (rejecting reads of deleted
// versions, per-op read/write/final value matching, and insert+delete phantom
// checks). Independent of all Silo / CCBench headers.

#include <algorithm>
#include <cerrno>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <map>
#include <queue>
#include <set>
#include <sstream>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

namespace fs = std::filesystem;

namespace {

enum class OpKind : std::uint8_t {
  Read,
  Update,
  Insert,
  Delete,
};

enum class EdgeKind : std::uint8_t {
  WW,
  WR,
  RW,
  PhantomRW,
  PhantomWR,
};

const char* edgeKindName(EdgeKind k) {
  switch (k) {
    case EdgeKind::WW:
      return "WW";
    case EdgeKind::WR:
      return "WR";
    case EdgeKind::RW:
      return "RW";
    case EdgeKind::PhantomRW:
      return "PHANTOM_RW";
    case EdgeKind::PhantomWR:
      return "PHANTOM_WR";
  }
  return "?";
}

struct StorageKey {
  std::uint32_t storage;
  std::string raw_key; // decoded raw bytes (unsigned lexicographical order)

  bool operator==(const StorageKey& o) const {
    return storage == o.storage && raw_key == o.raw_key;
  }
  bool operator<(const StorageKey& o) const {
    if (storage != o.storage) return storage < o.storage;
    return raw_key < o.raw_key;
  }
};

struct StorageKeyHash {
  std::size_t operator()(const StorageKey& k) const noexcept {
    std::size_t h = std::hash<std::uint32_t>{}(k.storage);
    std::size_t hk = std::hash<std::string>{}(k.raw_key);
    return h ^ (hk + 0x9e3779b97f4a7c15ULL + (h << 6) + (h >> 2));
  }
};

std::string toHex(const std::string& raw) {
  static constexpr char kHex[] = "0123456789abcdef";
  std::string out;
  out.reserve(raw.size() * 2);
  for (unsigned char c : raw) {
    out.push_back(kHex[c >> 4]);
    out.push_back(kHex[c & 0x0f]);
  }
  return out;
}

bool fromHex(const std::string& hex, std::string& raw_out) {
  raw_out.clear();
  if (hex == "-") return true;
  if (hex.size() % 2 != 0) return false;
  raw_out.reserve(hex.size() / 2);
  auto hexVal = [](char c) -> int {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return 10 + (c - 'a');
    if (c >= 'A' && c <= 'F') return 10 + (c - 'A');
    return -1;
  };
  for (std::size_t i = 0; i < hex.size(); i += 2) {
    int hi = hexVal(hex[i]);
    int lo = hexVal(hex[i + 1]);
    if (hi < 0 || lo < 0) return false;
    raw_out.push_back(static_cast<char>((hi << 4) | lo));
  }
  return true;
}

struct TraceOp {
  OpKind kind;
  StorageKey skey;
  std::uint64_t read_writer_id;
  std::uint64_t read_ver;
  std::uint64_t write_ver;
  std::uint64_t read_val;
  std::uint64_t write_val;
};

struct TraceScan {
  std::uint32_t storage;
  std::string left_raw;
  bool has_left;
  bool l_excl;
  std::string right_raw;
  bool has_right;
  bool r_excl;
  std::int64_t limit;
  std::vector<std::string> returned_keys;
};

struct TraceTx {
  std::uint64_t tx_id;
  char status; // 'C', 'A', 'U'
  std::uint32_t thid;
  std::vector<TraceOp> ops;
  std::vector<TraceScan> scans;
};

struct VersionStep {
  std::uint64_t prev_writer_id;
  std::uint64_t prev_ver;
  std::uint64_t writer_id;
  std::uint64_t ver;
  OpKind kind; // Insert, Update, Delete
  std::uint64_t read_val;
  std::uint64_t write_val;
};

struct Edge {
  std::uint32_t to;
  EdgeKind kind;
  std::uint32_t storage;
  std::string raw_key;
};

bool splitTabs(const std::string& line, std::vector<std::string>& fields) {
  fields.clear();
  std::size_t start = 0;
  for (;;) {
    std::size_t pos = line.find('\t', start);
    if (pos == std::string::npos) {
      fields.emplace_back(line.substr(start));
      break;
    }
    fields.emplace_back(line.substr(start, pos - start));
    start = pos + 1;
  }
  return !fields.empty();
}

bool parseU64(const std::string& s, std::uint64_t& out) {
  if (s.empty()) return false;
  char* end = nullptr;
  errno = 0;
  unsigned long long v = std::strtoull(s.c_str(), &end, 10);
  if (errno != 0 || end == s.c_str() || *end != '\0') return false;
  out = static_cast<std::uint64_t>(v);
  return true;
}

bool parseI64(const std::string& s, std::int64_t& out) {
  if (s.empty()) return false;
  char* end = nullptr;
  errno = 0;
  long long v = std::strtoll(s.c_str(), &end, 10);
  if (errno != 0 || end == s.c_str() || *end != '\0') return false;
  out = static_cast<std::int64_t>(v);
  return true;
}

int failViolation(const std::string& category, const std::string& detail) {
  std::cerr << "[VIOLATION:" << category << "] " << detail << std::endl;
  return 1;
}

int failFormat(const std::string& detail) {
  std::cerr << "[FORMAT_ERROR] " << detail << std::endl;
  return 2;
}

bool inRange(const std::string& key, const std::string& low, bool has_low,
             bool l_excl, const std::string& high, bool has_high,
             bool r_excl) {
  if (has_low) {
    if (l_excl) {
      if (!(key > low)) return false;
    } else {
      if (!(key >= low)) return false;
    }
  }
  if (has_high) {
    if (r_excl) {
      if (!(key < high)) return false;
    } else {
      if (!(key <= high)) return false;
    }
  }
  return true;
}

} // namespace

int main(int argc, char* argv[]) {
  if (argc != 2) {
    std::cerr << "Usage: " << argv[0] << " <trace_dir>" << std::endl;
    return 2;
  }

  const fs::path dir(argv[1]);
  if (!fs::is_directory(dir)) {
    return failFormat("trace_dir is not a directory: " + dir.string());
  }

  // 1. Parse meta.tsv
  std::unordered_map<std::string, std::string> meta;
  {
    std::ifstream ifs(dir / "meta.tsv");
    if (!ifs) return failFormat("missing meta.tsv");
    std::string line;
    std::vector<std::string> f;
    while (std::getline(ifs, line)) {
      if (line.empty()) continue;
      if (!splitTabs(line, f) || f.size() != 2) {
        return failFormat("malformed meta.tsv line: " + line);
      }
      meta[f[0]] = f[1];
    }
  }
  if (meta["format"] != "trace_v2") {
    return failFormat("expected format=trace_v2 in meta.tsv");
  }
  std::uint64_t thread_num = 0;
  if (!parseU64(meta["thread_num"], thread_num) || thread_num == 0) {
    return failFormat("invalid thread_num in meta.tsv");
  }
  const std::string workload = meta["workload"];
  const bool check_plus_one = (meta["check_plus_one"] == "1");

  // 2. Parse init_db.tsv
  std::unordered_map<StorageKey, std::uint64_t, StorageKeyHash> init_db;
  {
    std::ifstream ifs(dir / "init_db.tsv");
    if (!ifs) return failFormat("missing init_db.tsv");
    std::string line;
    std::vector<std::string> f;
    while (std::getline(ifs, line)) {
      if (line.empty()) continue;
      if (!splitTabs(line, f) || f.size() != 3) {
        return failFormat("malformed init_db.tsv line: " + line);
      }
      std::uint64_t st = 0, val = 0;
      std::string raw;
      if (!parseU64(f[0], st) || !fromHex(f[1], raw) || raw.empty() ||
          !parseU64(f[2], val)) {
        return failFormat("invalid field in init_db.tsv: " + line);
      }
      StorageKey sk{static_cast<std::uint32_t>(st), std::move(raw)};
      if (!init_db.emplace(std::move(sk), val).second) {
        return failFormat("duplicate key in init_db.tsv: " + f[1]);
      }
    }
  }

  // 3. Parse thread_<thid>.tsv
  std::vector<TraceTx> txs;
  std::unordered_map<std::uint64_t, std::size_t> tx_index_by_id;
  for (std::uint64_t th = 0; th < thread_num; ++th) {
    const fs::path p = dir / ("thread_" + std::to_string(th) + ".tsv");
    std::ifstream ifs(p);
    if (!ifs) return failFormat("missing " + p.string());
    std::string line;
    std::vector<std::string> f;
    while (std::getline(ifs, line)) {
      if (line.empty()) continue;
      if (!splitTabs(line, f) || f[0] != "TX" || f.size() != 4) {
        return failFormat("expected TX header in " + p.string() + ": " + line);
      }
      std::uint64_t tx_id = 0, rec_cnt = 0;
      if (!parseU64(f[1], tx_id) || tx_id == 0 || f[2].size() != 1 ||
          (f[2][0] != 'C' && f[2][0] != 'A' && f[2][0] != 'U') ||
          !parseU64(f[3], rec_cnt)) {
        return failFormat("invalid TX header in " + p.string() + ": " + line);
      }
      if (tx_index_by_id.count(tx_id)) {
        return failFormat("duplicate tx_id: " + std::to_string(tx_id));
      }
      TraceTx tx;
      tx.tx_id = tx_id;
      tx.status = f[2][0];
      tx.thid = static_cast<std::uint32_t>(th);

      for (std::uint64_t i = 0; i < rec_cnt; ++i) {
        if (!std::getline(ifs, line)) {
          return failFormat("truncated TX body in " + p.string());
        }
        if (!splitTabs(line, f)) {
          return failFormat("empty record in " + p.string());
        }
        if (f[0] == "OP") {
          if (f.size() != 9 || f[1].size() != 1) {
            return failFormat("malformed OP line: " + line);
          }
          TraceOp op{};
          switch (f[1][0]) {
            case 'R':
              op.kind = OpKind::Read;
              break;
            case 'U':
              op.kind = OpKind::Update;
              break;
            case 'I':
              op.kind = OpKind::Insert;
              break;
            case 'D':
              op.kind = OpKind::Delete;
              break;
            default:
              return failFormat("unknown OP kind: " + f[1]);
          }
          std::uint64_t st = 0;
          if (!parseU64(f[2], st) || !fromHex(f[3], op.skey.raw_key) ||
              op.skey.raw_key.empty() || !parseU64(f[4], op.read_writer_id) ||
              !parseU64(f[5], op.read_ver) || !parseU64(f[6], op.write_ver) ||
              !parseU64(f[7], op.read_val) || !parseU64(f[8], op.write_val)) {
            return failFormat("invalid OP fields: " + line);
          }
          op.skey.storage = static_cast<std::uint32_t>(st);
          tx.ops.push_back(std::move(op));
        } else if (f[0] == "SCAN") {
          if (f.size() != 8) {
            return failFormat("malformed SCAN line: " + line);
          }
          TraceScan sc{};
          std::uint64_t st = 0, le = 0, re = 0;
          if (!parseU64(f[1], st) || !fromHex(f[2], sc.left_raw) ||
              !parseU64(f[3], le) || !fromHex(f[4], sc.right_raw) ||
              !parseU64(f[5], re) || !parseI64(f[6], sc.limit)) {
            return failFormat("invalid SCAN fields: " + line);
          }
          sc.storage = static_cast<std::uint32_t>(st);
          sc.has_left = (f[2] != "-");
          sc.l_excl = (le != 0);
          sc.has_right = (f[4] != "-");
          sc.r_excl = (re != 0);
          if (f[7] != "-" && !f[7].empty()) {
            std::size_t pos = 0;
            for (;;) {
              std::size_t comma = f[7].find(',', pos);
              std::string tok = (comma == std::string::npos)
                                    ? f[7].substr(pos)
                                    : f[7].substr(pos, comma - pos);
              std::string rk;
              if (!fromHex(tok, rk) || rk.empty()) {
                return failFormat("invalid SCAN key hex: " + tok);
              }
              sc.returned_keys.push_back(std::move(rk));
              if (comma == std::string::npos) break;
              pos = comma + 1;
            }
          }
          tx.scans.push_back(std::move(sc));
        } else {
          return failFormat("unknown TX record tag: " + f[0]);
        }
      }
      tx_index_by_id[tx_id] = txs.size();
      txs.push_back(std::move(tx));
    }
  }

  // 4. Parse final_db.tsv
  struct FinalEntry {
    std::uint64_t writer_id;
    std::uint64_t ver;
    std::uint64_t val;
  };
  std::unordered_map<StorageKey, FinalEntry, StorageKeyHash> final_db;
  {
    std::ifstream ifs(dir / "final_db.tsv");
    if (!ifs) return failFormat("missing final_db.tsv");
    std::string line;
    std::vector<std::string> f;
    while (std::getline(ifs, line)) {
      if (line.empty()) continue;
      if (!splitTabs(line, f) || f.size() != 5) {
        return failFormat("malformed final_db.tsv line: " + line);
      }
      std::uint64_t st = 0;
      FinalEntry fe{};
      std::string raw;
      if (!parseU64(f[0], st) || !fromHex(f[1], raw) || raw.empty() ||
          !parseU64(f[2], fe.writer_id) || !parseU64(f[3], fe.ver) ||
          !parseU64(f[4], fe.val)) {
        return failFormat("invalid final_db.tsv fields: " + line);
      }
      StorageKey sk{static_cast<std::uint32_t>(st), std::move(raw)};
      if (!final_db.emplace(std::move(sk), fe).second) {
        return failFormat("duplicate key in final_db.tsv: " + f[1]);
      }
    }
  }

  // Map committed tx_ids to dense node indices [0, num_committed)
  std::vector<std::size_t> committed_tx_indices;
  std::unordered_map<std::uint64_t, std::uint32_t> node_of_tx;
  std::unordered_set<std::uint64_t> aborted_tx_ids;
  for (std::size_t i = 0; i < txs.size(); ++i) {
    if (txs[i].status == 'C') {
      node_of_tx[txs[i].tx_id] =
          static_cast<std::uint32_t>(committed_tx_indices.size());
      committed_tx_indices.push_back(i);
    } else {
      aborted_tx_ids.insert(txs[i].tx_id);
    }
  }

  // 5. Intra-transaction read-before-update consistency & collect committed
  // version steps
  struct FirstReadInfo {
    std::uint64_t writer_id;
    std::uint64_t ver;
    std::uint64_t val;
  };
  std::unordered_map<StorageKey, std::vector<VersionStep>, StorageKeyHash>
      writes_by_key;
  std::uint64_t committed_rmw_count = 0;

  for (std::size_t ti : committed_tx_indices) {
    const TraceTx& tx = txs[ti];
    std::unordered_map<StorageKey, FirstReadInfo, StorageKeyHash>
        first_read_in_tx;

    for (const TraceOp& op : tx.ops) {
      if (op.read_writer_id != 0 && op.read_writer_id != tx.tx_id) {
        if (aborted_tx_ids.count(op.read_writer_id)) {
          return failViolation(
              "DIRTY_READ",
              "Committed tx " + std::to_string(tx.tx_id) +
                  " read from aborted tx " +
                  std::to_string(op.read_writer_id) + " on storage=" +
                  std::to_string(op.skey.storage) +
                  " key=" + toHex(op.skey.raw_key));
        }
        if (!node_of_tx.count(op.read_writer_id)) {
          return failViolation("UNKNOWN_WRITER",
                               "Committed tx " + std::to_string(tx.tx_id) +
                                   " read from unknown writer " +
                                   std::to_string(op.read_writer_id));
        }
      }

      if (op.kind == OpKind::Read) {
        auto it = first_read_in_tx.find(op.skey);
        if (it == first_read_in_tx.end()) {
          first_read_in_tx.emplace(
              op.skey,
              FirstReadInfo{op.read_writer_id, op.read_ver, op.read_val});
        } else if (op.read_writer_id != tx.tx_id &&
                   (it->second.writer_id != op.read_writer_id ||
                    it->second.ver != op.read_ver ||
                    (check_plus_one && it->second.val != op.read_val))) {
          return failViolation("NON_REPEATABLE_READ",
                               "Committed tx " + std::to_string(tx.tx_id) +
                                   " observed two versions/values of key=" +
                                   toHex(op.skey.raw_key));
        }
      } else {
        if (op.write_ver != op.read_ver + 1) {
          return failViolation(
              "BAD_VERSION_STEP",
              "Committed tx " + std::to_string(tx.tx_id) +
                  " wrote ver=" + std::to_string(op.write_ver) +
                  " from prev_ver=" + std::to_string(op.read_ver));
        }
        if (op.kind == OpKind::Update) {
          auto it = first_read_in_tx.find(op.skey);
          if (it != first_read_in_tx.end()) {
            if (it->second.writer_id != op.read_writer_id ||
                it->second.ver != op.read_ver) {
              return failViolation(
                  "LOST_UPDATE_READ_MISMATCH",
                  "Committed tx " + std::to_string(tx.tx_id) + " read (" +
                      std::to_string(it->second.writer_id) + ", v" +
                      std::to_string(it->second.ver) + ") but overwrote (" +
                      std::to_string(op.read_writer_id) + ", v" +
                      std::to_string(op.read_ver) + ") on key=" +
                      toHex(op.skey.raw_key));
            }
            if (check_plus_one) {
              if (it->second.val != op.read_val ||
                  op.write_val != op.read_val + 1) {
                return failViolation(
                    "BAD_RMW_INCREMENT",
                    "Committed tx " + std::to_string(tx.tx_id) +
                        " first_read_val=" + std::to_string(it->second.val) +
                        " read_val=" + std::to_string(op.read_val) +
                        " write_val=" + std::to_string(op.write_val));
              }
              ++committed_rmw_count;
            }
          } else if (check_plus_one) {
            return failViolation(
                "BLIND_UPDATE_IN_PLUS_ONE_WORKLOAD",
                "Committed tx " + std::to_string(tx.tx_id) +
                    " updated without prior read in check_plus_one workload");
          }
        }
        writes_by_key[op.skey].push_back({op.read_writer_id, op.read_ver,
                                          tx.tx_id, op.write_ver, op.kind,
                                          op.read_val, op.write_val});
      }
    }
  }

  for (const auto& [skey, fe] : final_db) {
    if (fe.writer_id != 0) {
      if (aborted_tx_ids.count(fe.writer_id) || !node_of_tx.count(fe.writer_id)) {
        return failViolation("DIRTY_FINAL_DB",
                             "final_db key=" + toHex(skey.raw_key) +
                                 " has non-committed writer " +
                                 std::to_string(fe.writer_id));
      }
    }
  }

  // 6. Reconstruct exact per-key linear version chain, verify step-to-step
  // values when check_plus_one == 1, and build WW edges
  struct KeyChain {
    bool existed_initially = false;
    std::uint64_t init_val = 0;
    std::vector<VersionStep> ordered;
    std::map<std::pair<std::uint64_t, std::uint64_t>, int> pos_of;
  };
  std::unordered_map<StorageKey, KeyChain, StorageKeyHash> chains;

  std::unordered_set<StorageKey, StorageKeyHash> all_keys;
  for (const auto& [k, _] : init_db) all_keys.insert(k);
  for (const auto& [k, _] : final_db) all_keys.insert(k);
  for (const auto& [k, _] : writes_by_key) all_keys.insert(k);

  std::vector<std::vector<Edge>> adj(committed_tx_indices.size());
  auto addEdge = [&](std::uint64_t from_tx, std::uint64_t to_tx, EdgeKind kind,
                     const StorageKey& sk) {
    if (from_tx == 0 || to_tx == 0 || from_tx == to_tx) return;
    const std::uint32_t u = node_of_tx.at(from_tx);
    const std::uint32_t v = node_of_tx.at(to_tx);
    adj[u].push_back({v, kind, sk.storage, sk.raw_key});
  };

  for (const StorageKey& sk : all_keys) {
    KeyChain kc;
    auto iit = init_db.find(sk);
    kc.existed_initially = (iit != init_db.end());
    if (kc.existed_initially) {
      kc.init_val = iit->second;
      kc.pos_of[{0, 0}] = -1;
    }

    auto wit = writes_by_key.find(sk);
    if (wit == writes_by_key.end()) {
      auto fit = final_db.find(sk);
      if (kc.existed_initially) {
        if (fit == final_db.end()) {
          return failViolation("MISSING_FINAL_KEY",
                               "Unmodified initial key disappeared: storage=" +
                                   std::to_string(sk.storage) +
                                   " key=" + toHex(sk.raw_key));
        }
        if (fit->second.writer_id != 0 || fit->second.ver != 0) {
          return failViolation("UNEXPLAINED_FINAL_VERSION",
                               "Key has no committed writes but final writer=" +
                                   std::to_string(fit->second.writer_id));
        }
        if (check_plus_one && fit->second.val != kc.init_val) {
          return failViolation("UNEXPLAINED_FINAL_VALUE_CHANGE",
                               "Unmodified key changed value from " +
                                   std::to_string(kc.init_val) + " to " +
                                   std::to_string(fit->second.val));
        }
      } else if (fit != final_db.end()) {
        return failViolation("GHOST_FINAL_KEY",
                             "Key not in init_db and never inserted exists in "
                             "final_db: " +
                                 toHex(sk.raw_key));
      }
      chains.emplace(sk, std::move(kc));
      continue;
    }

    std::map<std::pair<std::uint64_t, std::uint64_t>, VersionStep> next_map;
    for (const VersionStep& st : wit->second) {
      auto key_prev = std::make_pair(st.prev_writer_id, st.prev_ver);
      if (!next_map.emplace(key_prev, st).second) {
        return failViolation(
            "LOST_UPDATE_FORK",
            "Two committed writes overwrote the same version (" +
                std::to_string(st.prev_writer_id) + ", v" +
                std::to_string(st.prev_ver) + ") on storage=" +
                std::to_string(sk.storage) + " key=" + toHex(sk.raw_key));
      }
    }

    std::uint64_t cur_w = 0;
    std::uint64_t cur_v = 0;
    std::uint64_t cur_val = kc.init_val;
    bool currently_live = kc.existed_initially;
    kc.ordered.reserve(wit->second.size());

    for (std::size_t step_i = 0; step_i < wit->second.size(); ++step_i) {
      auto it = next_map.find({cur_w, cur_v});
      if (it == next_map.end()) {
        return failViolation("BROKEN_VERSION_CHAIN",
                             "Disconnected version chain on storage=" +
                                 std::to_string(sk.storage) +
                                 " key=" + toHex(sk.raw_key) + " after (" +
                                 std::to_string(cur_w) + ", v" +
                                 std::to_string(cur_v) + ")");
      }
      const VersionStep& st = it->second;
      if (st.kind == OpKind::Insert) {
        if (currently_live) {
          return failViolation("DOUBLE_INSERT_LIVE_KEY",
                               "INSERT on already-live key=" +
                                   toHex(sk.raw_key));
        }
        currently_live = true;
        cur_val = st.write_val;
      } else if (st.kind == OpKind::Update) {
        if (!currently_live) {
          return failViolation("UPDATE_ABSENT_KEY",
                               "UPDATE on absent/deleted key=" +
                                   toHex(sk.raw_key));
        }
        if (check_plus_one && st.read_val != cur_val) {
          return failViolation(
              "CHAIN_VALUE_MISMATCH",
              "Update on key=" + toHex(sk.raw_key) +
                  " saw read_val=" + std::to_string(st.read_val) +
                  " != chain cur_val=" + std::to_string(cur_val));
        }
        cur_val = st.write_val;
      } else if (st.kind == OpKind::Delete) {
        if (!currently_live) {
          return failViolation("DOUBLE_DELETE_KEY",
                               "DELETE on absent/deleted key=" +
                                   toHex(sk.raw_key));
        }
        currently_live = false;
      }

      if (cur_w != 0) {
        addEdge(cur_w, st.writer_id, EdgeKind::WW, sk);
      }
      kc.pos_of[{st.writer_id, st.ver}] = static_cast<int>(kc.ordered.size());
      kc.ordered.push_back(st);
      cur_w = st.writer_id;
      cur_v = st.ver;
    }

    auto fit = final_db.find(sk);
    if (currently_live) {
      if (fit == final_db.end()) {
        return failViolation("MISSING_LIVE_FINAL_KEY",
                             "Live key missing from final_db: storage=" +
                                 std::to_string(sk.storage) +
                                 " key=" + toHex(sk.raw_key));
      }
      if (fit->second.writer_id != cur_w || fit->second.ver != cur_v) {
        return failViolation(
            "FINAL_VERSION_MISMATCH",
            "final_db has (" + std::to_string(fit->second.writer_id) + ", v" +
                std::to_string(fit->second.ver) + ") != chain tail (" +
                std::to_string(cur_w) + ", v" + std::to_string(cur_v) +
                ") on key=" + toHex(sk.raw_key));
      }
      if (check_plus_one && fit->second.val != cur_val) {
        return failViolation(
            "FINAL_VALUE_MISMATCH",
            "final_db val=" + std::to_string(fit->second.val) +
                " != chain tail val=" + std::to_string(cur_val) +
                " on key=" + toHex(sk.raw_key));
      }
    } else {
      if (fit != final_db.end()) {
        return failViolation("DELETED_KEY_IN_FINAL_DB",
                             "Deleted key still present in final_db: " +
                                 toHex(sk.raw_key));
      }
    }

    chains.emplace(sk, std::move(kc));
  }

  // 7. YCSB (+1) global conservation check when check_plus_one == 1
  if (check_plus_one) {
    std::uint64_t total_delta = 0;
    for (const auto& [sk, init_val] : init_db) {
      auto fit = final_db.find(sk);
      if (fit == final_db.end()) {
        return failViolation("YCSB_KEY_DELETED",
                             "Initial YCSB key missing in final_db");
      }
      if (fit->second.val < init_val) {
        return failViolation("YCSB_COUNTER_DECREASED",
                             "Final counter < initial counter");
      }
      total_delta += (fit->second.val - init_val);
    }
    if (total_delta != committed_rmw_count) {
      return failViolation(
          "SUM_MISMATCH",
          "sum(final_val - init_val)=" + std::to_string(total_delta) +
              " != committed_rmw_count=" + std::to_string(committed_rmw_count));
    }
  }

  // 8. Build WR and RW edges for all committed point & scan reads, rejecting
  // reads of deleted tombstones and checking exact read_val when check_plus_one
  for (std::size_t ti : committed_tx_indices) {
    const TraceTx& tx = txs[ti];
    for (const TraceOp& op : tx.ops) {
      if (op.kind != OpKind::Read) continue;
      if (op.read_writer_id == tx.tx_id) continue;

      auto cit = chains.find(op.skey);
      if (cit == chains.end()) {
        return failViolation("READ_NONEXISTENT_KEY",
                             "Committed tx " + std::to_string(tx.tx_id) +
                                 " read unknown key=" + toHex(op.skey.raw_key));
      }
      const KeyChain& kc = cit->second;
      auto pit = kc.pos_of.find({op.read_writer_id, op.read_ver});
      if (pit == kc.pos_of.end()) {
        return failViolation(
            "READ_INVALID_VERSION",
            "Committed tx " + std::to_string(tx.tx_id) +
                " read non-existent version (" +
                std::to_string(op.read_writer_id) + ", v" +
                std::to_string(op.read_ver) + ") on key=" +
                toHex(op.skey.raw_key));
      }
      if (pit->second >= 0 && kc.ordered[pit->second].kind == OpKind::Delete) {
        return failViolation(
            "READ_DELETED_VERSION",
            "Committed tx " + std::to_string(tx.tx_id) +
                " read deleted tombstone version (" +
                std::to_string(op.read_writer_id) + ", v" +
                std::to_string(op.read_ver) + ") on key=" +
                toHex(op.skey.raw_key));
      }
      if (check_plus_one) {
        const std::uint64_t expected_val =
            (pit->second < 0) ? kc.init_val
                              : kc.ordered[pit->second].write_val;
        if (op.read_val != expected_val) {
          return failViolation(
              "READ_VALUE_MISMATCH",
              "Committed tx " + std::to_string(tx.tx_id) +
                  " read val=" + std::to_string(op.read_val) +
                  " != committed val=" + std::to_string(expected_val) +
                  " on key=" + toHex(op.skey.raw_key));
        }
      }

      if (op.read_writer_id != 0) {
        addEdge(op.read_writer_id, tx.tx_id, EdgeKind::WR, op.skey);
      }
      const int next_idx = pit->second + 1;
      if (next_idx >= 0 &&
          static_cast<std::size_t>(next_idx) < kc.ordered.size()) {
        const std::uint64_t next_writer = kc.ordered[next_idx].writer_id;
        if (next_writer != tx.tx_id) {
          addEdge(tx.tx_id, next_writer, EdgeKind::RW, op.skey);
        }
      }
    }
  }

  // 9. Range-scan phantom dependency edges
  // Covers monotone births (unique_inserter), monotone deaths (unique_deleter),
  // and records multi-transition (insert+delete) intervals to cross-check
  // against the resulting topological serialization order in Step 10b.
  struct LiveInterval {
    std::uint64_t birth_tx; // 0 if existed_initially
    std::uint64_t death_tx; // 0 if still live in final_db
  };
  struct KeyLifecycle {
    std::string raw_key;
    bool existed_initially;
    std::uint64_t unique_inserter;
    std::uint64_t unique_deleter;
    std::vector<LiveInterval> intervals;
  };
  std::unordered_map<std::uint32_t, std::vector<KeyLifecycle>>
      storage_keys_sorted;
  for (const auto& [sk, kc] : chains) {
    KeyLifecycle kl{sk.raw_key, kc.existed_initially, 0, 0, {}};
    std::uint32_t ins_cnt = 0, del_cnt = 0;
    std::uint64_t last_ins = 0, last_del = 0;
    bool live = kc.existed_initially;
    std::uint64_t cur_birth = 0;
    for (const VersionStep& st : kc.ordered) {
      if (st.kind == OpKind::Insert) {
        ++ins_cnt;
        last_ins = st.writer_id;
        live = true;
        cur_birth = st.writer_id;
      } else if (st.kind == OpKind::Delete) {
        ++del_cnt;
        last_del = st.writer_id;
        kl.intervals.push_back({cur_birth, st.writer_id});
        live = false;
      }
    }
    if (live) {
      kl.intervals.push_back({cur_birth, 0});
    }
    if (!kc.existed_initially && ins_cnt == 1 && del_cnt == 0) {
      kl.unique_inserter = last_ins;
    } else if (kc.existed_initially && ins_cnt == 0 && del_cnt == 1) {
      kl.unique_deleter = last_del;
    }
    storage_keys_sorted[sk.storage].push_back(std::move(kl));
  }
  for (auto& [_, vec] : storage_keys_sorted) {
    std::sort(vec.begin(), vec.end(),
              [](const KeyLifecycle& a, const KeyLifecycle& b) {
                return a.raw_key < b.raw_key;
              });
  }

  struct DeferredPhantomCheck {
    std::uint64_t scan_tx;
    StorageKey skey;
    std::vector<LiveInterval> intervals;
  };
  std::vector<DeferredPhantomCheck> deferred_checks;

  for (std::size_t ti : committed_tx_indices) {
    const TraceTx& tx = txs[ti];
    if (tx.scans.empty()) continue;

    std::unordered_set<StorageKey, StorageKeyHash> self_deleted;
    for (const TraceOp& op : tx.ops) {
      if (op.kind == OpKind::Delete) self_deleted.insert(op.skey);
    }

    for (const TraceScan& sc : tx.scans) {
      std::string eff_right = sc.right_raw;
      bool eff_has_right = sc.has_right;
      bool eff_r_excl = sc.r_excl;
      if (sc.limit >= 0 &&
          static_cast<std::int64_t>(sc.returned_keys.size()) >= sc.limit) {
        if (sc.returned_keys.empty()) continue;
        eff_right = sc.returned_keys.back();
        eff_has_right = true;
        eff_r_excl = false;
      }

      std::unordered_set<std::string> seen(sc.returned_keys.begin(),
                                           sc.returned_keys.end());
      for (const std::string& rk : sc.returned_keys) {
        if (!inRange(rk, sc.left_raw, sc.has_left, sc.l_excl, sc.right_raw,
                     sc.has_right, sc.r_excl)) {
          return failViolation("SCAN_OUT_OF_RANGE_KEY",
                               "Tx " + std::to_string(tx.tx_id) +
                                   " scan returned out-of-range key=" +
                                   toHex(rk));
        }
      }

      auto sit = storage_keys_sorted.find(sc.storage);
      if (sit == storage_keys_sorted.end()) continue;
      const auto& vec = sit->second;

      auto it = sc.has_left
                    ? std::lower_bound(
                          vec.begin(), vec.end(), sc.left_raw,
                          [](const KeyLifecycle& a, const std::string& b) {
                            return a.raw_key < b;
                          })
                    : vec.begin();

      for (; it != vec.end(); ++it) {
        if (eff_has_right) {
          if (eff_r_excl ? !(it->raw_key < eff_right)
                         : (it->raw_key > eff_right)) {
            break;
          }
        }
        if (!inRange(it->raw_key, sc.left_raw, sc.has_left, sc.l_excl,
                     eff_right, eff_has_right, eff_r_excl)) {
          continue;
        }
        if (seen.count(it->raw_key)) continue;

        StorageKey sk{sc.storage, it->raw_key};
        if (self_deleted.count(sk)) continue;

        if (it->existed_initially && it->unique_deleter == 0 &&
            it->intervals.size() == 1 && it->intervals[0].death_tx == 0) {
          return failViolation("SCAN_MISSED_PERMANENT_KEY",
                               "Tx " + std::to_string(tx.tx_id) +
                                   " scan missed permanent key=" +
                                   toHex(it->raw_key));
        }
        if (it->unique_inserter != 0 && it->unique_inserter != tx.tx_id) {
          addEdge(tx.tx_id, it->unique_inserter, EdgeKind::PhantomRW, sk);
        } else if (it->unique_deleter != 0 && it->unique_deleter != tx.tx_id) {
          addEdge(it->unique_deleter, tx.tx_id, EdgeKind::PhantomWR, sk);
        } else {
          deferred_checks.push_back({tx.tx_id, sk, it->intervals});
        }
      }
    }
  }

  // 10a. Resolve multi-transition (insert+delete) unseen-key constraints via
  // iterative reachability closure & topological sort: if an interval [B, D]
  // already forces B ->* scan_tx in the DSG, then D (if != 0) MUST precede
  // scan_tx (D -> scan_tx); symmetrically if scan_tx ->* D, and no earlier
  // death precedes scan_tx when birth==0, etc. For single-interval [B, D]
  // (e.g. inserted once by B, deleted once by D):
  // 10a. Resolve multi-transition (insert+delete, including multi-interval
  // re-insertions) unseen-key constraints via fixed-point reachability closure:
  // For ANY life interval [B, D] of an unseen key (with B != 0, B != scan_tx),
  // if B ->* scan_tx holds in the DSG, then in every topological order
  // extending the DSG we have B < scan_tx; since scan_tx missed the key, it
  // cannot fall inside [B, D], so D == 0 is an immediate PHANTOM_WR violation
  // and D != 0 forces D < scan_tx (edge D -> scan_tx).
  std::size_t multi_interval_deferred = 0;
  for (const auto& dc : deferred_checks) {
    if (dc.intervals.size() > 1) ++multi_interval_deferred;
  }
  if (!deferred_checks.empty()) {
    struct ScanBirthTarget {
      std::size_t dc_idx;
      std::uint32_t birth_node;
      std::uint64_t death_tx;
      bool fired = false;
    };
    std::unordered_map<std::uint32_t, std::vector<ScanBirthTarget>> by_scan;
    for (std::size_t idx = 0; idx < deferred_checks.size(); ++idx) {
      const auto& dc = deferred_checks[idx];
      const std::uint32_t s_node = node_of_tx.at(dc.scan_tx);
      for (const auto& iv : dc.intervals) {
        if (iv.birth_tx != 0 && iv.birth_tx != dc.scan_tx) {
          by_scan[s_node].push_back(
              {idx, node_of_tx.at(iv.birth_tx), iv.death_tx, false});
        }
      }
    }

    const std::size_t n_committed = committed_tx_indices.size();
    std::vector<std::vector<std::uint32_t>> rev_adj(n_committed);
    for (std::size_t u = 0; u < n_committed; ++u) {
      for (const Edge& e : adj[u]) {
        rev_adj[e.to].push_back(static_cast<std::uint32_t>(u));
      }
    }

    std::vector<std::uint32_t> vis_stamp(n_committed, 0);
    std::uint32_t cur_stamp = 0;
    std::queue<std::uint32_t> bfs;

    for (int iter = 0; iter < 4; ++iter) {
      bool added_any = false;
      for (auto& [s_node, targets] : by_scan) {
        bool has_unfired = false;
        for (const auto& bt : targets) {
          if (!bt.fired) {
            has_unfired = true;
            break;
          }
        }
        if (!has_unfired) continue;

        ++cur_stamp;
        vis_stamp[s_node] = cur_stamp;
        bfs.push(s_node);
        while (!bfs.empty()) {
          std::uint32_t u = bfs.front();
          bfs.pop();
          for (std::uint32_t pred : rev_adj[u]) {
            if (vis_stamp[pred] != cur_stamp) {
              vis_stamp[pred] = cur_stamp;
              bfs.push(pred);
            }
          }
        }
        for (auto& bt : targets) {
          if (!bt.fired && vis_stamp[bt.birth_node] == cur_stamp) {
            bt.fired = true;
            const auto& dc = deferred_checks[bt.dc_idx];
            if (bt.death_tx == 0) {
              return failViolation(
                  "PHANTOM_WR",
                  "Scan tx" + std::to_string(dc.scan_tx) +
                      " depends on inserter of non-deleted interval on key=" +
                      toHex(dc.skey.raw_key));
            }
            if (bt.death_tx != dc.scan_tx) {
              addEdge(bt.death_tx, dc.scan_tx, EdgeKind::PhantomWR, dc.skey);
              rev_adj[s_node].push_back(node_of_tx.at(bt.death_tx));
              added_any = true;
            }
          }
        }
      }
      if (!added_any) break;
    }
  }

  // 10b. Kahn's algorithm for DSG cycle detection
  const std::size_t n_nodes = committed_tx_indices.size();
  std::vector<std::uint32_t> indeg(n_nodes, 0);
  for (std::size_t u = 0; u < n_nodes; ++u) {
    for (const Edge& e : adj[u]) { ++indeg[e.to]; }
  }
  std::queue<std::uint32_t> q;
  for (std::size_t u = 0; u < n_nodes; ++u) {
    if (indeg[u] == 0) q.push(static_cast<std::uint32_t>(u));
  }
  std::vector<std::uint32_t> topo;
  topo.reserve(n_nodes);
  while (!q.empty()) {
    std::uint32_t u = q.front();
    q.pop();
    topo.push_back(u);
    for (const Edge& e : adj[u]) {
      if (--indeg[e.to] == 0) q.push(e.to);
    }
  }

  if (topo.size() != n_nodes) {
    std::vector<std::uint8_t> color(n_nodes, 0);
    std::vector<std::uint32_t> parent(n_nodes, UINT32_MAX);
    std::vector<Edge> parent_edge(n_nodes);
    std::uint32_t cyc_start = UINT32_MAX, cyc_end = UINT32_MAX;
    Edge close_edge{};

    auto dfs = [&](auto& self, std::uint32_t u) -> bool {
      color[u] = 1;
      for (const Edge& e : adj[u]) {
        if (color[e.to] == 0) {
          parent[e.to] = u;
          parent_edge[e.to] = e;
          if (self(self, e.to)) return true;
        } else if (color[e.to] == 1) {
          cyc_start = e.to;
          cyc_end = u;
          close_edge = e;
          return true;
        }
      }
      color[u] = 2;
      return false;
    };
    for (std::uint32_t u = 0; u < n_nodes; ++u) {
      if (color[u] == 0 && indeg[u] > 0) {
        if (dfs(dfs, u)) break;
      }
    }
    std::ostringstream oss;
    oss << "DSG cycle among " << (n_nodes - topo.size()) << " committed txs";
    if (cyc_start != UINT32_MAX) {
      std::vector<std::uint32_t> path;
      for (std::uint32_t cur = cyc_end; cur != cyc_start; cur = parent[cur]) {
        path.push_back(cur);
      }
      path.push_back(cyc_start);
      std::reverse(path.begin(), path.end());
      oss << ": ";
      for (std::size_t i = 0; i < path.size(); ++i) {
        const std::uint64_t tid = txs[committed_tx_indices[path[i]]].tx_id;
        const Edge& ed =
            (i + 1 < path.size()) ? parent_edge[path[i + 1]] : close_edge;
        oss << "tx" << tid << " -[" << edgeKindName(ed.kind) << " s"
            << ed.storage << ":" << toHex(ed.raw_key) << "]-> ";
      }
      oss << "tx" << txs[committed_tx_indices[cyc_start]].tx_id;
    }
    return failViolation("DSG_CYCLE", oss.str());
  }

  // 11. TPC-C post-run database consistency invariants when workload == "tpcc"
  if (workload == "tpcc") {
    const fs::path inv_path = dir / "tpcc_invariants.tsv";
    std::ifstream ifs(inv_path);
    if (!ifs) {
      return failFormat("missing tpcc_invariants.tsv for workload=tpcc");
    }
    std::string line;
    std::vector<std::string> f;
    std::size_t wh_checked = 0, dist_checked = 0;
    while (std::getline(ifs, line)) {
      if (line.empty()) continue;
      if (!splitTabs(line, f)) continue;
      if (f[0] == "WAREHOUSE") {
        if (f.size() != 4) {
          return failFormat("malformed WAREHOUSE invariant line: " + line);
        }
        std::int64_t w_id = 0, w_ytd_cents = 0, sum_d_ytd_cents = 0;
        if (!parseI64(f[1], w_id) || !parseI64(f[2], w_ytd_cents) ||
            !parseI64(f[3], sum_d_ytd_cents)) {
          return failFormat("invalid WAREHOUSE numbers: " + line);
        }
        // Allow <= 2 cents floating-point rounding tolerance across 10 districts
        if (std::llabs(w_ytd_cents - sum_d_ytd_cents) > 2) {
          return failViolation(
              "TPCC_W_YTD_MISMATCH",
              "w_id=" + std::to_string(w_id) +
                  " w_ytd_cents=" + std::to_string(w_ytd_cents) +
                  " != sum_d_ytd_cents=" + std::to_string(sum_d_ytd_cents));
        }
        ++wh_checked;
      } else if (f[0] == "DISTRICT") {
        if (f.size() != 11) {
          return failFormat("malformed DISTRICT invariant line: " + line);
        }
        std::int64_t w_id = 0, d_id = 0, d_next_o_id = 0, max_o_id = 0,
                     no_cnt = 0, undeliv_cnt = 0, min_no = 0, max_no = 0,
                     sum_ol_cnt = 0, ol_rows = 0;
        if (!parseI64(f[1], w_id) || !parseI64(f[2], d_id) ||
            !parseI64(f[3], d_next_o_id) || !parseI64(f[4], max_o_id) ||
            !parseI64(f[5], no_cnt) || !parseI64(f[6], undeliv_cnt) ||
            !parseI64(f[7], min_no) || !parseI64(f[8], max_no) ||
            !parseI64(f[9], sum_ol_cnt) || !parseI64(f[10], ol_rows)) {
          return failFormat("invalid DISTRICT numbers: " + line);
        }
        const std::string tag =
            "w=" + std::to_string(w_id) + ",d=" + std::to_string(d_id);
        if (d_next_o_id - 1 != max_o_id) {
          return failViolation("TPCC_D_NEXT_O_ID_MISMATCH",
                               tag + " d_next_o_id-1=" +
                                   std::to_string(d_next_o_id - 1) +
                                   " != max_o_id=" + std::to_string(max_o_id));
        }
        if (no_cnt != undeliv_cnt) {
          return failViolation("TPCC_NEWORDER_UNDELIVERED_MISMATCH",
                               tag + " no_cnt=" + std::to_string(no_cnt) +
                                   " != undelivered_o_cnt=" +
                                   std::to_string(undeliv_cnt));
        }
        if (no_cnt > 0) {
          if (max_no != max_o_id || (max_no - min_no + 1) != no_cnt) {
            return failViolation(
                "TPCC_NEWORDER_GAP",
                tag + " min_no=" + std::to_string(min_no) +
                    " max_no=" + std::to_string(max_no) +
                    " no_cnt=" + std::to_string(no_cnt) +
                    " max_o_id=" + std::to_string(max_o_id));
          }
        }
        if (sum_ol_cnt != ol_rows) {
          return failViolation("TPCC_ORDERLINE_COUNT_MISMATCH",
                               tag + " sum_o_ol_cnt=" +
                                   std::to_string(sum_ol_cnt) +
                                   " != ol_row_count=" +
                                   std::to_string(ol_rows));
        }
        ++dist_checked;
      }
    }
    if (wh_checked == 0 || dist_checked == 0) {
      return failFormat("tpcc_invariants.tsv had 0 warehouses or districts");
    }
  }

  std::size_t edge_count = 0;
  for (const auto& v : adj) edge_count += v.size();

  std::cout << "[OK] check_trace_multitable passed (" << workload
            << "): committed_txs=" << n_nodes
            << " aborted_txs=" << aborted_tx_ids.size()
            << " keys=" << chains.size() << " dsg_edges=" << edge_count
            << " multi_interval_checks=" << multi_interval_deferred
            << std::endl;
  return 0;
}
