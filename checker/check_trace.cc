// Specification-based black-box serializability (DSG cycle) & RMW (+1 sum)
// checker for Astrolabe Step 3.
//
// Written purely from the transaction & trace format specification before
// protocol changes A and B exist. Does not depend on any Silo internals.

#include <algorithm>
#include <cstdint>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <queue>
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
  Rmw,
};

enum class EdgeKind : std::uint8_t {
  WW,
  WR,
  RW,
};

const char* edgeKindName(EdgeKind k) {
  switch (k) {
    case EdgeKind::WW:
      return "WW";
    case EdgeKind::WR:
      return "WR";
    case EdgeKind::RW:
      return "RW";
  }
  return "?";
}

struct TraceOp {
  OpKind kind;
  std::uint64_t key;
  std::uint64_t read_val;
  std::uint64_t read_writer_id;
  std::uint64_t write_val;
  std::uint64_t write_writer_id;
};

struct TraceTx {
  std::uint64_t tx_id;
  bool committed;
  std::uint32_t thid;
  std::vector<TraceOp> ops;
};

struct Edge {
  std::uint32_t to;
  std::uint64_t key;
  EdgeKind kind;
};

struct Meta {
  std::uint64_t tuple_num = 0;
  std::uint64_t thread_num = 0;
  std::uint64_t max_ope = 0;
  bool has_tuple_num = false;
  bool has_thread_num = false;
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

int failViolation(const std::string& category, const std::string& detail) {
  std::cerr << "[VIOLATION:" << category << "] " << detail << std::endl;
  return 1;
}

int failFormat(const std::string& detail) {
  std::cerr << "[FORMAT_ERROR] " << detail << std::endl;
  return 2;
}

} // namespace

int main(int argc, char* argv[]) {
  if (argc != 2) {
    std::cerr << "Usage: " << argv[0] << " <trace_dir>" << std::endl;
    return 2;
  }

  const fs::path trace_dir(argv[1]);
  if (!fs::is_directory(trace_dir)) {
    return failFormat("Trace directory does not exist: " + trace_dir.string());
  }

  // 1. Parse meta.tsv
  Meta meta;
  {
    const fs::path meta_path = trace_dir / "meta.tsv";
    std::ifstream ifs(meta_path);
    if (!ifs) {
      return failFormat("Cannot open " + meta_path.string());
    }
    std::string line;
    std::vector<std::string> f;
    while (std::getline(ifs, line)) {
      if (line.empty()) continue;
      splitTabs(line, f);
      if (f.size() != 2) {
        return failFormat("Malformed line in meta.tsv: " + line);
      }
      if (f[0] == "tuple_num") {
        if (!parseU64(f[1], meta.tuple_num) || meta.tuple_num == 0) {
          return failFormat("Invalid tuple_num in meta.tsv");
        }
        meta.has_tuple_num = true;
      } else if (f[0] == "thread_num") {
        if (!parseU64(f[1], meta.thread_num) || meta.thread_num == 0) {
          return failFormat("Invalid thread_num in meta.tsv");
        }
        meta.has_thread_num = true;
      } else if (f[0] == "max_ope") {
        if (!parseU64(f[1], meta.max_ope)) {
          return failFormat("Invalid max_ope in meta.tsv");
        }
      }
    }
    if (!meta.has_tuple_num || !meta.has_thread_num) {
      return failFormat("meta.tsv missing tuple_num or thread_num");
    }
  }

  // 2. Parse final_db.tsv
  std::vector<std::uint64_t> final_val(meta.tuple_num, 0);
  std::vector<std::uint64_t> final_writer(meta.tuple_num, 0);
  std::vector<bool> seen_db_key(meta.tuple_num, false);
  {
    const fs::path db_path = trace_dir / "final_db.tsv";
    std::ifstream ifs(db_path);
    if (!ifs) {
      return failFormat("Cannot open " + db_path.string());
    }
    std::string line;
    std::vector<std::string> f;
    std::uint64_t row_cnt = 0;
    while (std::getline(ifs, line)) {
      if (line.empty()) continue;
      splitTabs(line, f);
      if (f.size() != 3) {
        return failFormat("Malformed line in final_db.tsv: " + line);
      }
      std::uint64_t k = 0, v = 0, w = 0;
      if (!parseU64(f[0], k) || !parseU64(f[1], v) || !parseU64(f[2], w)) {
        return failFormat("Non-integer field in final_db.tsv: " + line);
      }
      if (k >= meta.tuple_num) {
        return failFormat("Key out of range in final_db.tsv: " +
                          std::to_string(k));
      }
      if (seen_db_key[k]) {
        return failFormat("Duplicate key in final_db.tsv: " +
                          std::to_string(k));
      }
      seen_db_key[k] = true;
      final_val[k] = v;
      final_writer[k] = w;
      ++row_cnt;
    }
    if (row_cnt != meta.tuple_num) {
      return failFormat("final_db.tsv row count (" + std::to_string(row_cnt) +
                        ") != tuple_num (" + std::to_string(meta.tuple_num) +
                        ")");
    }
  }

  // 3. Parse thread_<thid>.tsv for all threads
  std::vector<TraceTx> committed_txs;
  std::unordered_map<std::uint64_t, std::uint32_t> txid_to_idx;
  std::unordered_set<std::uint64_t> aborted_ids;
  std::uint64_t total_aborted_attempts = 0;

  for (std::uint64_t thid = 0; thid < meta.thread_num; ++thid) {
    const fs::path th_path =
        trace_dir / ("thread_" + std::to_string(thid) + ".tsv");
    std::ifstream ifs(th_path);
    if (!ifs) {
      return failFormat("Cannot open " + th_path.string());
    }
    std::string line;
    std::vector<std::string> f;
    std::uint64_t line_no = 0;
    while (std::getline(ifs, line)) {
      ++line_no;
      if (line.empty()) continue;
      splitTabs(line, f);
      if (f.size() != 4 || f[0] != "TX") {
        return failFormat(th_path.string() + ":" + std::to_string(line_no) +
                          " expected TX header, got: " + line);
      }
      std::uint64_t tx_id = 0, op_count = 0;
      if (!parseU64(f[1], tx_id) || tx_id == 0 || !parseU64(f[3], op_count)) {
        return failFormat(th_path.string() + ":" + std::to_string(line_no) +
                          " invalid TX header fields: " + line);
      }
      if (f[2] != "C" && f[2] != "A") {
        return failFormat(th_path.string() + ":" + std::to_string(line_no) +
                          " invalid TX status: " + f[2]);
      }
      const bool is_commit = (f[2] == "C");
      if (txid_to_idx.count(tx_id) || aborted_ids.count(tx_id)) {
        return failViolation("DUPLICATE_TX_ID",
                             "Attempt ID reused: " + std::to_string(tx_id));
      }

      TraceTx tx;
      tx.tx_id = tx_id;
      tx.committed = is_commit;
      tx.thid = static_cast<std::uint32_t>(thid);
      tx.ops.reserve(op_count);

      for (std::uint64_t oi = 0; oi < op_count; ++oi) {
        if (!std::getline(ifs, line)) {
          return failFormat(th_path.string() + " truncated inside TX " +
                            std::to_string(tx_id));
        }
        ++line_no;
        splitTabs(line, f);
        if (f.size() != 7 || f[0] != "OP") {
          return failFormat(th_path.string() + ":" + std::to_string(line_no) +
                            " expected OP line, got: " + line);
        }
        TraceOp op{};
        if (f[1] == "R") {
          op.kind = OpKind::Read;
        } else if (f[1] == "W") {
          op.kind = OpKind::Rmw;
        } else {
          return failFormat(th_path.string() + ":" + std::to_string(line_no) +
                            " unknown OP kind: " + f[1]);
        }
        if (!parseU64(f[2], op.key) || !parseU64(f[3], op.read_val) ||
            !parseU64(f[4], op.read_writer_id) ||
            !parseU64(f[5], op.write_val) ||
            !parseU64(f[6], op.write_writer_id)) {
          return failFormat(th_path.string() + ":" + std::to_string(line_no) +
                            " invalid OP integers: " + line);
        }
        if (op.key >= meta.tuple_num) {
          return failViolation("KEY_OUT_OF_RANGE",
                               "Key " + std::to_string(op.key) + " in TX " +
                                   std::to_string(tx_id));
        }
        tx.ops.push_back(op);
      }

      if (is_commit) {
        if (op_count == 0 || (meta.max_ope > 0 && op_count != meta.max_ope)) {
          return failViolation(
              "INCOMPLETE_COMMIT",
              "Committed TX " + std::to_string(tx_id) + " has op_count=" +
                  std::to_string(op_count) +
                  " (expected " + std::to_string(meta.max_ope) + ")");
        }
        const auto idx = static_cast<std::uint32_t>(committed_txs.size());
        txid_to_idx.emplace(tx_id, idx);
        committed_txs.push_back(std::move(tx));
      } else {
        aborted_ids.insert(tx_id);
        ++total_aborted_attempts;
      }
    }
  }

  if (committed_txs.empty()) {
    return failViolation("ZERO_COMMITS",
                         "Trace contains zero committed transactions");
  }

  // 4. Per-transaction internal invariants & collect committed writes per key
  struct KeyWriteInfo {
    std::uint32_t writer_idx;
    std::uint64_t read_val;
    std::uint64_t read_writer_id;
    std::uint64_t write_val;
  };
  std::unordered_map<std::uint64_t, std::vector<KeyWriteInfo>> writes_by_key;
  // Map (writer_tx_id, key) -> written value for O(1) read-from verification
  struct WriterKey {
    std::uint64_t tx_id;
    std::uint64_t key;
    bool operator==(const WriterKey& o) const {
      return tx_id == o.tx_id && key == o.key;
    }
  };
  struct WriterKeyHash {
    std::size_t operator()(const WriterKey& wk) const noexcept {
      return std::hash<std::uint64_t>{}(wk.tx_id) ^
             (std::hash<std::uint64_t>{}(wk.key) * 0x9e3779b97f4a7c15ULL);
    }
  };
  std::unordered_map<WriterKey, std::uint64_t, WriterKeyHash>
      committed_write_val;

  std::uint64_t total_committed_writes = 0;

  for (std::uint32_t idx = 0; idx < committed_txs.size(); ++idx) {
    const auto& tx = committed_txs[idx];
    std::unordered_set<std::uint64_t> seen_keys_in_tx;
    for (const auto& op : tx.ops) {
      if (!seen_keys_in_tx.insert(op.key).second) {
        return failViolation("DUPLICATE_KEY_IN_TX",
                             "Committed TX " + std::to_string(tx.tx_id) +
                                 " accessed key " + std::to_string(op.key) +
                                 " multiple times");
      }
      if (op.kind == OpKind::Rmw) {
        if (op.write_val != op.read_val + 1) {
          return failViolation(
              "RMW_INCREMENT_MISMATCH",
              "Committed TX " + std::to_string(tx.tx_id) + " on key " +
                  std::to_string(op.key) + " read " +
                  std::to_string(op.read_val) + " but wrote " +
                  std::to_string(op.write_val));
        }
        if (op.write_writer_id != tx.tx_id) {
          return failViolation(
              "WRITER_ID_MISMATCH",
              "Committed TX " + std::to_string(tx.tx_id) +
                  " recorded write_writer_id=" +
                  std::to_string(op.write_writer_id));
        }
        writes_by_key[op.key].push_back(
            {idx, op.read_val, op.read_writer_id, op.write_val});
        committed_write_val.emplace(WriterKey{tx.tx_id, op.key}, op.write_val);
        ++total_committed_writes;
      } else {
        if (op.write_val != 0 || op.write_writer_id != 0) {
          return failFormat("Read OP has non-zero write fields in TX " +
                            std::to_string(tx.tx_id));
        }
      }
    }
  }

  // 5. Dirty / Aborted / Torn Read check across all committed reads and final DB
  for (const auto& tx : committed_txs) {
    for (const auto& op : tx.ops) {
      if (op.read_writer_id == 0) {
        if (op.read_val != 0) {
          return failViolation(
              "TORN_OR_CORRUPT_INITIAL_READ",
              "Committed TX " + std::to_string(tx.tx_id) + " on key " +
                  std::to_string(op.key) +
                  " saw writer_id=0 with non-zero val=" +
                  std::to_string(op.read_val));
        }
      } else {
        if (aborted_ids.count(op.read_writer_id)) {
          return failViolation(
              "DIRTY_READ_FROM_ABORTED_TX",
              "Committed TX " + std::to_string(tx.tx_id) + " on key " +
                  std::to_string(op.key) + " read value written by ABORTED TX " +
                  std::to_string(op.read_writer_id));
        }
        auto it = txid_to_idx.find(op.read_writer_id);
        if (it == txid_to_idx.end()) {
          return failViolation(
              "DIRTY_READ_FROM_UNCOMMITTED_TX",
              "Committed TX " + std::to_string(tx.tx_id) + " on key " +
                  std::to_string(op.key) +
                  " read value from uncommitted/unknown TX " +
                  std::to_string(op.read_writer_id));
        }
        auto wit = committed_write_val.find(
            WriterKey{op.read_writer_id, op.key});
        if (wit == committed_write_val.end() || wit->second != op.read_val) {
          return failViolation(
              "TORN_READ_VALUE_MISMATCH",
              "Committed TX " + std::to_string(tx.tx_id) + " on key " +
                  std::to_string(op.key) + " read val=" +
                  std::to_string(op.read_val) + " attributed to TX " +
                  std::to_string(op.read_writer_id) +
                  ", which did not write that value to that key");
        }
      }
    }
  }

  // 6. Sum check ("読んで1足す": total DB increment == total committed writes)
  //    AND per-key version chain integrity (detects lost updates)
  std::uint64_t total_db_increase = 0;
  for (std::uint64_t k = 0; k < meta.tuple_num; ++k) {
    total_db_increase += final_val[k];
  }
  if (total_db_increase != total_committed_writes) {
    return failViolation(
        "SUM_MISMATCH",
        "Total DB value increase (" + std::to_string(total_db_increase) +
            ") != total committed writes (" +
            std::to_string(total_committed_writes) + ")");
  }

  // Per-key total order of committed writes: version v in 1..m_k -> writer_idx
  // Only populated for keys with >= 1 committed write.
  std::unordered_map<std::uint64_t, std::vector<std::uint32_t>>
      key_version_writer;
  key_version_writer.reserve(writes_by_key.size());

  for (std::uint64_t k = 0; k < meta.tuple_num; ++k) {
    auto it = writes_by_key.find(k);
    const std::uint64_t m_k = (it == writes_by_key.end()) ? 0 : it->second.size();
    if (final_val[k] != m_k) {
      return failViolation(
          "PER_KEY_COUNT_MISMATCH",
          "Key " + std::to_string(k) + " final_val=" +
              std::to_string(final_val[k]) + " != committed_writes=" +
              std::to_string(m_k));
    }
    if (m_k == 0) {
      if (final_writer[k] != 0) {
        return failViolation(
            "FINAL_DB_WRITER_MISMATCH",
            "Key " + std::to_string(k) +
                " has 0 committed writes but final_writer=" +
                std::to_string(final_writer[k]));
      }
      continue;
    }

    // Build version table 1..m_k (1-indexed; slot 0 unused)
    std::vector<std::uint32_t> ver_to_writer(m_k + 1, UINT32_MAX);
    for (const auto& wi : it->second) {
      if (wi.write_val < 1 || wi.write_val > m_k) {
        return failViolation(
            "LOST_UPDATE_OR_VERSION_GAP",
            "Key " + std::to_string(k) + " TX " +
                std::to_string(committed_txs[wi.writer_idx].tx_id) +
                " wrote out-of-chain version " + std::to_string(wi.write_val) +
                " (m_k=" + std::to_string(m_k) + ")");
      }
      if (ver_to_writer[wi.write_val] != UINT32_MAX) {
        const auto other_idx = ver_to_writer[wi.write_val];
        return failViolation(
            "LOST_UPDATE",
            "Key " + std::to_string(k) + " version " +
                std::to_string(wi.write_val) + " written by TWO committed TXs: " +
                std::to_string(committed_txs[other_idx].tx_id) + " and " +
                std::to_string(committed_txs[wi.writer_idx].tx_id));
      }
      ver_to_writer[wi.write_val] = wi.writer_idx;
    }

    // Verify exact chain linkage: version v must have read from version v-1's writer
    for (const auto& wi : it->second) {
      const std::uint64_t expected_prev_writer =
          (wi.read_val == 0)
              ? 0ULL
              : committed_txs[ver_to_writer[wi.read_val]].tx_id;
      if (wi.read_writer_id != expected_prev_writer) {
        return failViolation(
            "CHAIN_WRITER_MISMATCH",
            "Key " + std::to_string(k) + " TX " +
                std::to_string(committed_txs[wi.writer_idx].tx_id) +
                " read_val=" + std::to_string(wi.read_val) +
                " from writer " + std::to_string(wi.read_writer_id) +
                " instead of " + std::to_string(expected_prev_writer));
      }
    }

    const std::uint64_t last_writer_txid =
        committed_txs[ver_to_writer[m_k]].tx_id;
    if (final_writer[k] != last_writer_txid) {
      return failViolation(
          "FINAL_DB_LAST_WRITER_MISMATCH",
          "Key " + std::to_string(k) + " final_writer=" +
              std::to_string(final_writer[k]) + " != chain tail TX " +
              std::to_string(last_writer_txid));
    }

    key_version_writer.emplace(k, std::move(ver_to_writer));
  }

  // 7. Build Direct Serialization Graph (Adya DSG: WW, WR, RW edges)
  const std::uint32_t num_vertices =
      static_cast<std::uint32_t>(committed_txs.size());
  std::vector<std::vector<Edge>> adj(num_vertices);
  std::vector<std::uint32_t> indeg(num_vertices, 0);
  std::uint64_t num_ww_edges = 0;
  std::uint64_t num_wr_edges = 0;
  std::uint64_t num_rw_edges = 0;

  auto add_edge = [&](std::uint32_t u, std::uint32_t v, std::uint64_t key,
                      EdgeKind kind) {
    if (u == v) {
      // A self-dependency edge should never arise for distinct keys per tx,
      // and if it ever did, it is an immediate cycle of length 1.
      adj[u].push_back({v, key, kind});
      ++indeg[v];
      return;
    }
    adj[u].push_back({v, key, kind});
    ++indeg[v];
  };

  // 7a. WW edges along each key's total write chain
  for (const auto& [k, ver_to_writer] : key_version_writer) {
    const std::size_t m_k = ver_to_writer.size() - 1;
    for (std::size_t v = 1; v < m_k; ++v) {
      add_edge(ver_to_writer[v], ver_to_writer[v + 1], k, EdgeKind::WW);
      ++num_ww_edges;
    }
  }

  // 7b. WR (read-from) and RW (anti-dependency) edges for every read & RMW
  for (std::uint32_t t_idx = 0; t_idx < num_vertices; ++t_idx) {
    const auto& tx = committed_txs[t_idx];
    for (const auto& op : tx.ops) {
      auto kw_it = key_version_writer.find(op.key);
      const std::uint64_t m_k =
          (kw_it == key_version_writer.end()) ? 0 : (kw_it->second.size() - 1);

      if (op.read_val > m_k) {
        return failViolation(
            "READ_FUTURE_OR_PHANTOM_VERSION",
            "Committed TX " + std::to_string(tx.tx_id) + " read version " +
                std::to_string(op.read_val) + " on key " +
                std::to_string(op.key) + " > m_k=" + std::to_string(m_k));
      }

      // WR edge: W_{k, read_val} -> T (when read_val >= 1)
      if (op.read_val >= 1) {
        const std::uint32_t w_idx = kw_it->second[op.read_val];
        add_edge(w_idx, t_idx, op.key, EdgeKind::WR);
        ++num_wr_edges;
      }

      // RW anti-dependency edge: T -> W_{k, read_val + 1}
      // whenever version read_val was later overwritten by W_{k, read_val + 1}
      // and T itself is not W_{k, read_val + 1}.
      if (op.read_val < m_k) {
        const std::uint32_t next_w_idx = kw_it->second[op.read_val + 1];
        if (next_w_idx != t_idx) {
          add_edge(t_idx, next_w_idx, op.key, EdgeKind::RW);
          ++num_rw_edges;
        }
      }
    }
  }

  // 8. Cycle check via Kahn's algorithm + explicit cycle extraction on failure
  std::queue<std::uint32_t> q;
  for (std::uint32_t u = 0; u < num_vertices; ++u) {
    if (indeg[u] == 0) q.push(u);
  }

  std::uint32_t visited = 0;
  while (!q.empty()) {
    const std::uint32_t u = q.front();
    q.pop();
    ++visited;
    for (const auto& e : adj[u]) {
      if (--indeg[e.to] == 0) {
        q.push(e.to);
      }
    }
  }

  if (visited != num_vertices) {
    // Extract an explicit cycle inside the remaining subgraph (indeg[u] > 0)
    // using 3-color DFS (0=unvisited, 1=on_stack, 2=done).
    std::vector<std::uint8_t> color(num_vertices, 0);
    std::vector<std::uint32_t> parent_v(num_vertices, UINT32_MAX);
    std::vector<Edge> parent_edge(num_vertices);

    std::uint32_t cycle_start = UINT32_MAX;
    std::uint32_t cycle_end = UINT32_MAX;
    Edge closing_edge{};

    struct Frame {
      std::uint32_t u;
      std::size_t edge_idx;
    };

    for (std::uint32_t root = 0;
         root < num_vertices && cycle_start == UINT32_MAX; ++root) {
      if (indeg[root] == 0 || color[root] != 0) continue;

      std::vector<Frame> st;
      color[root] = 1;
      st.push_back({root, 0});

      while (!st.empty() && cycle_start == UINT32_MAX) {
        auto& top = st.back();
        const std::uint32_t u = top.u;
        if (top.edge_idx >= adj[u].size()) {
          color[u] = 2;
          st.pop_back();
          continue;
        }
        const Edge e = adj[u][top.edge_idx++];
        if (indeg[e.to] == 0) continue;
        if (color[e.to] == 1) {
          cycle_start = e.to;
          cycle_end = u;
          closing_edge = e;
          break;
        }
        if (color[e.to] == 0) {
          color[e.to] = 1;
          parent_v[e.to] = u;
          parent_edge[e.to] = e;
          st.push_back({e.to, 0});
        }
      }
    }

    std::ostringstream oss;
    oss << (num_vertices - visited) << " committed TXs involved in DSG cycle. ";
    if (cycle_start != UINT32_MAX) {
      std::vector<std::pair<std::uint32_t, Edge>> chain;
      std::uint32_t cur = cycle_end;
      while (cur != cycle_start) {
        chain.push_back({parent_v[cur], parent_edge[cur]});
        cur = parent_v[cur];
      }
      std::reverse(chain.begin(), chain.end());
      chain.push_back({cycle_end, closing_edge});

      oss << "Example cycle: TX " << committed_txs[cycle_start].tx_id;
      for (const auto& [from_u, ed] : chain) {
        (void) from_u;
        oss << " --[" << edgeKindName(ed.kind) << " key=" << ed.key
            << "]--> TX " << committed_txs[ed.to].tx_id;
      }
    }
    return failViolation("SERIALIZABILITY_CYCLE", oss.str());
  }

  std::cout << "[CHECK PASS] No violations found. "
            << "committed_txs=" << committed_txs.size()
            << " aborted_attempts=" << total_aborted_attempts
            << " committed_writes=" << total_committed_writes
            << " total_db_increase=" << total_db_increase
            << " dsg_edges=(WW:" << num_ww_edges << ",WR:" << num_wr_edges
            << ",RW:" << num_rw_edges << ")" << std::endl;
  return 0;
}
