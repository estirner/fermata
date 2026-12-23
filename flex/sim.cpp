// The verilated chip behind a small C interface, one clock at a time. The same
// file drives the benches (Python, through ctypes) and the page in the browser.
//
// Pads, as one word (the layout of sim/wirelog.py): [7:0] uo, [15:8] uio as
// seen on the board, [23:16] ui, [27:24] halt requests, [31:28] halted harts.
#include "Vflex_top.h"
#include "Vflex_top___024root.h"
#include "verilated.h"
#include <cstdint>
#include <deque>
#include <vector>

#define MEM(inst) flex_top__DOT__chip__DOT__soc__DOT__##inst##__DOT__i_SRAM_1P_behavioral_bm_bist__DOT__memory

struct Sim {
    VerilatedContext ctx;
    Vflex_top m{&ctx};
    uint64_t cyc = 0;
    uint8_t ui = 0, ext_oe = 0, ext_val = 0, pull = 0xff;   // the board: who drives uio, and its pull-ups
    uint32_t pads = 0;
    uint64_t clashes = 0;                                    // clocks with the chip and the board driving apart
    std::vector<uint64_t> log_t;
    std::vector<uint32_t> log_v;
    std::deque<uint8_t> jq;                                  // JTAG steps: bit 0 TDI, 1 TMS, 2 TCK, 7 sample TDO
    std::vector<uint8_t> jr;
    uint8_t jtag = 0;
    int half = 4, jt = 0;                                    // clocks per JTAG step (7.5 MHz TCK)

    uint8_t board() {
        uint8_t co = m.uio_out, ce = m.uio_oe;
        return (ce & co) | (ext_oe & ~ce & ext_val) | (~ce & ~ext_oe & pull);
    }
    void step() {
        if (!jq.empty() && --jt <= 0) {
            uint8_t c = jq.front();
            jq.pop_front();
            if (c & 0x80) jr.push_back(m.uo >> 7 & 1);
            else { jtag = c & 7; jt = half; }
        }
        // jtag bits TDI, TMS, TCK go to ui[2], ui[1], ui[0]
        uint8_t u = (ui & 0xf8) | (jtag >> 2 & 1) | (jtag & 2) | (jtag & 1) << 2, b = board();
        m.ui = u;
        m.uio_in = b;
        m.clk = 0;
        m.eval();
        m.clk = 1;
        m.eval();
        cyc++;
        b = board();                                         // what the board sees after the edge, like uo
        clashes += (m.uio_oe & ext_oe & (m.uio_out ^ ext_val)) != 0;
        uint32_t p = m.uo | (uint32_t)b << 8 | (uint32_t)u << 16 | (uint32_t)m.req_halt << 24 | (uint32_t)m.halted << 28;
        if (p != pads) { pads = p; log_t.push_back(cyc); log_v.push_back(p); }
    }
};

extern "C" {
Sim *sim_new() {
    Sim *s = new Sim;
    s->m.rst_n = 1; s->m.clk = 0; s->m.ui = 0; s->m.uio_in = 0xff;
    s->m.eval();
    s->m.rst_n = 0;
    s->ui = 0;
    for (int i = 0; i < 20; i++) s->step();
    s->m.rst_n = 1;
    for (int i = 0; i < 20; i++) s->step();
    return s;
}
void sim_free(Sim *s) { delete s; }
// Firmware goes straight into the SRAMs here (the debug port loads it on the chip: sim/run.py spike_gl)
void sim_mem(Sim *s, int which, int word, uint32_t v) {
    auto &r = *s->m.rootp;
    if (which == 0) r.MEM(imem_even)[word] = v;
    else if (which == 1) r.MEM(imem_odd)[word] = v;
    else r.MEM(dmem)[word] = v;
}
uint32_t sim_peek(Sim *s, int word) { return s->m.rootp->MEM(dmem)[word]; }
// Runs to clock `until`, or until a pad in `watch` changes or the JTAG queue empties (if `jtag`)
uint64_t sim_run(Sim *s, uint64_t until, uint32_t watch, int jtag) {
    uint32_t p0 = s->pads;
    while (s->cyc < until) {
        s->step();
        if ((s->pads ^ p0) & watch) break;
        if (jtag && s->jq.empty()) break;
    }
    return s->cyc;
}
uint32_t sim_pads(Sim *s) { return s->pads; }
uint64_t sim_cycle(Sim *s) { return s->cyc; }
uint64_t sim_clashes(Sim *s) { return s->clashes; }
void sim_ui(Sim *s, int v) { s->ui = v; }
void sim_uio(Sim *s, int oe, int val, int pull) { s->ext_oe = oe; s->ext_val = val; s->pull = pull; }
void sim_jtag(Sim *s, const uint8_t *c, int n) { for (int i = 0; i < n; i++) s->jq.push_back(c[i]); if (s->jt < 1) s->jt = 1; }
int sim_jtag_busy(Sim *s) { return !s->jq.empty(); }
int sim_jtag_take(Sim *s, uint8_t *out, int max) {
    int n = s->jr.size() < (size_t)max ? s->jr.size() : max;
    for (int i = 0; i < n; i++) out[i] = s->jr[i];
    s->jr.clear();
    return n;
}
uint64_t sim_log_len(Sim *s) { return s->log_t.size(); }
const uint64_t *sim_log_t(Sim *s) { return s->log_t.data(); }
const uint32_t *sim_log_v(Sim *s) { return s->log_v.data(); }
void sim_log_clear(Sim *s) { s->log_t.clear(); s->log_v.clear(); }
}
double sc_time_stamp() { return 0; }
