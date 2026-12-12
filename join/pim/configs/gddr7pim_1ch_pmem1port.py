# One RTX 5070-class GDDR7 channel (GDDR7_PIM = GDDR7 + all-bank PIM commands; unused commands change nothing) for Vortex (S2: 2 cores = 1/24 of the 5070 = 1 of its 24 channels).
# Ramulator 2.1 (v2.1.0) GDDR7 model with its own presets left unchanged: GDDR7_16Gb_x8 (16 banks, 2 KB rows)
# and GDDR7_28000_PAM3 (28 Gb/s, tCK 571 ps). Controller settings follow Ramulator's own GDDR7
# latency-throughput test (FRFCFSRowHit, 64-entry buffers). All-bank refresh (Ramulator's AllBank manager): lockstep
# all-bank PIM commands need every bank, and it is the manager that meets the stream calibration bar (85.7 % of peak;
# PerBank 82 %, no refresh 93.7 %; runs_g7/diag).
# Export: PYTHONPATH=sim/ramulator21/python python3 -m ramulator export <this file> -o gddr7_1ch.yaml
import ramulator

frontend = ramulator.frontend.External(clock_ratio=1)
dram = ramulator.dram.GDDR7_PIM(org_preset="GDDR7_16Gb_x8", timing_preset="GDDR7_28000_PAM3", nPMEM=15, nPMEMLAT=16)
ctrl = ramulator.controller.GDDR7(
    dram=dram,
    scheduler=ramulator.scheduler.FRFCFSRowHit(),
    refresh_manager=ramulator.refresh_manager.AllBank(scope="Channel"),  # GDDR7 default scope, named explicitly
    row_policy=ramulator.row_policy.Open(),
    addr_mapper=ramulator.addr_mapper.RoBaRaCoCh(),
    read_buffer_size=64,
    write_buffer_size=64,
)
mem = ramulator.memory_system.GenericDRAM(
    clock_ratio=1,
    controllers=[ctrl],
    channel_mapper=ramulator.channel_mapper.CacheLineInterleave(),
)
sim = ramulator.Simulation(frontend, mem)
