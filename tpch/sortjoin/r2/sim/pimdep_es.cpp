// pimdep_es (tpch/sortjoin/r2): tpch/sortjoin/sim/pimdep.cpp (per-command data dependencies) + the explicit PREA /
// ACTAB lines of tpch/levels/pimtrace_es.cpp ("PREA", id 2, all-bank precharge; "ACTAB <row>", id 13, all-bank
// activate), so a trace can schedule the row switch itself (early row switch). Otherwise unchanged.
// pimdep: copy of join/pim_stream/pimtrace.cpp with data dependencies (tpch/sortjoin). Replay a GDDR7_PIM command file (pim_filter_plan.py / sim/pim21 format) into one Ramulator 2.1 channel and report
// the memory cycles until the last command has issued. Commands are all-bank (bank = -1) direct DRAM commands that
// go through the controller's in-order priority buffer; the controller adds the ACTab/PREab prerequisites and
// refresh. At most 64 commands are in flight, which leaves the priority buffer room for refresh.
//   pimdep <config.yaml> <file.pim> [trace_out]
// Line format: as pimtrace, plus an optional dependency at the end of a line: "@ <back> <lat>": the first command of
// the line may not be sent before the command <back> commands earlier has issued and <lat> cycles have passed (used
// for: a PWGB's data reaches the global buffer nWL + nBL after the command, so the command that reads that buffer
// word waits). Commands issue in order, so everything behind it waits as well (an in-order PIM command queue).
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <sstream>
#include <string>
#include <vector>

#include <ramulator/base/config.h>
#include <ramulator/base/factory.h>
#include <ramulator/base/request.h>
#include <ramulator/frontend/i_frontend.h>
#include <ramulator/memory_system/i_memory_system.h>

// Command ids follow GDDR7_PIM.commands (python/ramulator/dram/gddr7_pim.py): GDDR7's 13 commands, then ACTab,
// PCMP, PALU, PMUL, PGAG, PWB, PRD, PWGB, PMEM (join: membership lookup, sim/patches/ramulator21/0002-pmem.patch).
static int cmd_id(const std::string& n) {
  if (n == "PREA") return 2;
  if (n == "ACTAB") return 13;
  static const char* names[] = {"PCMP", "PALU", "PMUL", "PGAG", "PWB", "PRD", "PWGB", "PMEM"};
  for (int i = 0; i < 8; ++i)
    if (n == names[i]) return 14 + i;
  std::fprintf(stderr, "unknown command %s\n", n.c_str());
  std::exit(2);
}

int main(int argc, char** argv) {
  if (argc < 3) {
    std::fprintf(stderr, "usage: %s config.yaml file.pim [trace_out]\n", argv[0]);
    return 2;
  }
  struct C {
    int cmd, row, col;
    long dep, lat;   // index of the producer (-1: none), cycles after its issue
  };
  std::vector<C> cmds;
  std::ifstream in(argv[2]);
  std::string line;
  while (std::getline(in, line)) {
    if (line.empty() || line[0] == '#') continue;
    std::istringstream ss(line);
    std::string name;
    ss >> name;
    long row = 0, col = 0, n = 0;
    if (name == "PREA") {
      n = 1;
    } else if (name == "ACTAB") {
      ss >> row;
      n = 1;
    } else if (name == "PWGB" || name == "PRD") {
      ss >> n;
    } else {
      ss >> row >> col >> n;
    }
    std::string at;
    long back = 0, lat = 0;
    if (ss >> at && at == "@") ss >> back >> lat;
    for (long i = 0; i < n; ++i) {
      long idx = (long)cmds.size();
      long dep = (i == 0 && back > 0) ? idx - back : -1;
      cmds.push_back({cmd_id(name), (int)row, (int)((col + i) % 64), dep, lat});
    }
  }

  auto config = Ramulator::Config::parse_config_file(argv[1]);
  auto* fe = Ramulator::Factory::create_frontend(config);
  auto* ms = Ramulator::Factory::create_memory_system(config);
  fe->connect_memory_system(ms);
  ms->connect_frontend(fe);

  std::vector<long> issue(cmds.size(), -1);
  size_t next = 0;
  long inflight = 0;
  Ramulator::Clk_t clk = 0, last = 0;
  while (next < cmds.size() || inflight > 0) {
    while (next < cmds.size() && inflight < 64) {
      const C& c = cmds[next];
      if (c.dep >= 0 && (issue[c.dep] < 0 || (long)clk < issue[c.dep] + c.lat)) break;
      Ramulator::AddrVec_t av = {0, -1, cmds[next].row, cmds[next].col};
      Ramulator::Request req(av, Ramulator::Request::Cmd, cmds[next].cmd);
      req.type_id = 2;
      size_t id = next;
      req.callback = [&, id](Ramulator::Request&) {
        --inflight;
        last = clk;
        issue[id] = (long)clk;
      };
      if (!ms->send(req)) break;
      ++inflight;
      ++next;
    }
    ms->tick();
    ++clk;
  }
  const double tck = ms->get_tCK();
  std::printf("file=%s cmds=%zu cycles=%ld tCK_ns=%.3f time_us=%.3f\n", argv[2], cmds.size(), (long)last, tck,
              last * tck / 1000.0);
  fe->finalize();
  ms->finalize();
  if (argc > 3) {
    std::ofstream tr(argv[3]);
    for (size_t i = 0; i < cmds.size(); ++i) tr << issue[i] << '\n';
  }
  return 0;
}
