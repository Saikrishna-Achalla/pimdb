// Standalone check of the GDDR7_PIM all-bank commands in Ramulator 2.1: push row tiles of PIM commands into one
// channel and report memory cycles.
//   pimtest <config.yaml> <cmd> <W> <rows> [wb]
// Each row tile: W x <cmd> (one 32 B word per bank per command) at row r, columns 0..W-1, then wb x PWB.
// Prerequisite ACTab/PREab commands come from the controller (priority buffer).
#include <cstdio>
#include <cstdlib>
#include <string>

#include <ramulator/base/config.h>
#include <ramulator/base/factory.h>
#include <ramulator/base/request.h>
#include <ramulator/controller/i_controller.h>
#include <ramulator/frontend/i_frontend.h>
#include <ramulator/memory_system/i_memory_system.h>

int main(int argc, char** argv) {
  if (argc < 5) {
    std::fprintf(stderr, "usage: %s config.yaml CMD W rows [wb]\n", argv[0]);
    return 2;
  }
  auto config = Ramulator::Config::parse_config_file(argv[1]);
  auto* fe = Ramulator::Factory::create_frontend(config);
  auto* ms = Ramulator::Factory::create_memory_system(config);
  fe->connect_memory_system(ms);
  ms->connect_frontend(fe);

  // command ids come from the device spec, found through a dummy controller lookup: the YAML lists commands in
  // GDDR7_PIM.commands order; we resolve by name with the spec helper exposed by the factory-built controller.
  const std::string cmd = argv[2];
  const int W = std::atoi(argv[3]), rows = std::atoi(argv[4]), wb = argc > 5 ? std::atoi(argv[5]) : 0;
  const char* names[] = {"ACT", "PREpb", "PREab", "RD", "WR", "RDA", "WRA", "REFab", "REFpb", "RFMab", "RFMpb",
                         "RCKSTRT", "RCKSTOP", "ACTab", "PCMP", "PALU", "PMUL", "PGAG", "PWB", "PRD", "PWGB"};
  auto id = [&](const std::string& n) {
    for (int i = 0; i < (int)(sizeof(names) / sizeof(names[0])); i++)
      if (n == names[i]) return i;
    std::fprintf(stderr, "unknown command %s\n", n.c_str());
    std::exit(2);
  };
  const int c_op = id(cmd), c_wb = id("PWB");

  long sent = 0, done = 0, total = (long)rows * (W + wb);
  long r = 0, k = 0;
  Ramulator::Clk_t clk = 0, last_done = 0;
  while (done < total) {
    while (sent < total && sent - done < 64) {
      int final_cmd = (k < W) ? c_op : c_wb;
      Ramulator::AddrVec_t av = {0, -1, (int)r, (int)(k < W ? k : (W + k) % 64)};
      Ramulator::Request req(av, Ramulator::Request::Cmd, final_cmd);
      req.type_id = 2;
      req.callback = [&](Ramulator::Request&) { done++; last_done = clk; };
      if (!ms->send(req)) break;
      sent++;
      if (++k == W + wb) { k = 0; r++; }
    }
    ms->tick();
    clk++;
  }
  std::printf("cmd=%s W=%d wb=%d rows=%d cycles=%ld per_row=%.2f tCK_ns=%.3f\n", cmd.c_str(), W, wb, rows,
              (long)last_done, (double)last_done / rows, ms->get_tCK());
  fe->finalize();
  ms->finalize();
  return 0;
}
