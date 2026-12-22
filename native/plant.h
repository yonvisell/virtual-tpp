// Nominal four-strand R2L fixture. Time is in microseconds throughout.
// Electrical values from analysis/input/electrical.json, revision 4a23a85.
#pragma once
#include <algorithm>
#include <array>
#include <cmath>
#include <stdexcept>
#include <vector>
#ifdef _MSC_VER
inline int tpp_bit_count(unsigned x) {
  int n = 0;
  while (x) {
    x &= x - 1;
    ++n;
  }
  return n;
}
#define __builtin_popcount tpp_bit_count
#endif
#include "osc.h"

namespace vt {
using namespace tpp;
using Row = std::array<double, 9>;
struct Edge {
  double start, end;
  Row power;
};
constexpr double fraction = 2.9 / 4.2;
constexpr double r20 = 2.8935470183307044 / 2;
constexpr double rail = 5.8;
constexpr double resistance[] = {1,     1.006, 1.015, 1.028, 1.045,
                                 1.065, 1.068, 1.057, 1.051, 1.052,
                                 1.062, 1.071, 1.08};
constexpr double heatCapacity[] = {460, 460, 480, 500, 520, 540,
                                   560, 600, 630, 650, 670, 700};
template <size_t N> inline double table(double x, const double (&a)[N]) {
  int i = std::clamp(int(x * .01), 0, int(N) - 2);
  const double f = i ? x * .01 - i : (x - 20) * .0125;
  return a[i] + (a[i + 1] - a[i]) * f;
}

struct Plant {
  // A virtual actuator supplies the firmware with quantized ADC samples.
  uint64_t time = 0;
  Row wire, support;
  std::vector<Edge> edges;
  Plant() {
    wire.fill(25);
    support.fill(25);
  }
  void advancePlant(unsigned long long us, const Row &powers) {
    if (!us)
      return;
    time += us;
    if (us > 15000000) {
      wire.fill(25);
      support.fill(25);
      return;
    }
    int n = int((us + 999) / 1000);
    double dt = us * 1e-6 / n;
    for (int k = 0; k < 9; ++k) {
      if (powers[k] == 0 && wire[k] == 25 && support[k] == 25)
        continue;
      double t = wire[k], s = support[k];
      for (int i = 0; i < n; ++i) {
        double a = t, b = s;
        for (int j = 0; j < 2; j++) {
          double q = fraction * table(a, resistance);
          double part = q / (q + (1 - fraction) * table(b, resistance));
          double dw =
              (part * powers[k] - .0004 * (a - b)) /
              (50.27565209012049e-6 * fraction * table(a, heatCapacity) / 460);
          double ds =
              4 * (a - b) - 6 * (b - 25) + (1 - part) * powers[k] / .0001;
          double h = dt * (j ? 1 : .5);
          a = t + h * dw;
          b = s + h * ds;
        }
        t = a;
        s = b;
      }
      wire[k] = t;
      support[k] = s;
    }
  }
  void waitUntil(uint64_t target) {
    if (target > time)
      advancePlant(target - time, {});
  }
  uint64_t now() const { return time; }
  float voltage() const { return float(rail); }
  bool readIdle() const { return true; }

  struct Circuit {
    Row power;
    double bus, volts[10];
  };
  Circuit solve(Pins pins) const {
    // Equal strands give identical node potentials. Merge the four
    // parallel paths, retaining divider loads, contacts and common supply.
    constexpr int taps[] = {0, 1, 2, 3, 6, 5, 4, 3, 6, 7, 8, 9};
    constexpr double copper[] = {
        .0044368181818181815, .012238581818181818, .01723674545454545,
        .02416990909090909,   .005016145454545454, .012617763636363636,
        .018294545454545452,  .02405732727272727,  .005835490909090909,
        .013380036363636362,  .017971654545454545, .026273};
    constexpr double sw[] = {.001,    .071005, .068821, .065643, .070916,
                             .068846, .065637, .070054, .070181, .066046};
    constexpr int bus = 32;
    double g[33][34] = {};
    auto link = [&](int i, int j, double r) {
      double a = 1 / r;
      g[i][i] += a;
      if (j >= 0) {
        g[j][j] += a;
        g[i][j] -= a;
        g[j][i] -= a;
      }
    };
    for (int i = 0; i < 10; i++) {
      link(i, 10 + i, .044);
      link(i, -1, 30000);
      if (i == 0)
        link(i, -1, sw[i]);
      else if (pins.en & (1u << (i - 1)))
        link(i, (pins.hi & (1u << (i - 1))) ? bus : -1, sw[i]);
    }
    Row ohms;
    for (int b = 0; b < 12; b++) {
      link(10 + taps[b], 20 + b, copper[b] + .01 / 4);
      if (b % 4) {
        int k = 3 * (b / 4) + b % 4 - 1;
        ohms[k] = r20 * (fraction * table(wire[k], resistance) +
                         (1 - fraction) * table(support[k], resistance));
        link(19 + b, 20 + b, ohms[k]);
      }
    }
    g[bus][bus] += 1 / .0288841;
    g[bus][33] = rail / .0288841;
    // Passive, grounded network, hence positive definite.
    for (int i = 0; i <= bus; i++)
      for (int j = i + 1; j <= bus; j++)
        if (g[j][i]) {
          double f = g[j][i] / g[i][i];
          for (int l = i + 1; l < 34; l++)
            g[j][l] -= f * g[i][l];
        }
    double v[33];
    for (int i = bus; i >= 0; i--) {
      double x = g[i][33];
      for (int j = i + 1; j <= bus; j++)
        x -= g[i][j] * v[j];
      v[i] = x / g[i][i];
    }
    Circuit out{};
    for (int k = 0; k < 9; k++) {
      int j = 20 + k + k / 3;
      double u = v[j] - v[j + 1];
      out.power[k] = u * u / ohms[k];
    }
    out.bus = (rail - v[bus]) / .0288841;
    std::copy_n(v, 10, out.volts);
    return out;
  }
  Reading fire(Pins pins, unsigned us, int site, uint64_t deadline,
               uint64_t startBy = UINT64_MAX, unsigned minimum = MinSlot) {
    Reading r;
    if (minimum)
      waitUntil(time + 18 + (site >= 0 && us < 80 ? 14 : 0));
    if (time >= startBy) {
      r.expired = r.stale = true;
      return r;
    }
    if (time + us + 20 > deadline) {
      if (site >= 0 || time + minimum + 20 > deadline) {
        r.expired = true;
        return r;
      }
      us = unsigned(deadline - time - 20);
    }
    r.onUs = us;
    r.started = true;
    Edge e{double(time), double(time + us), {}};
    auto pre = solve(pins);
    r.sampleUs = site >= 0 ? (us < 80 ? 15 : 29) : std::min(22u, us / 2);
    advancePlant(r.sampleUs, pre.power);
    auto sample = solve(pins);
    advancePlant(us - r.sampleUs, sample.power);
    for (int k = 0; k < 9; k++)
      e.power[k] =
          (pre.power[k] * r.sampleUs + sample.power[k] * (us - r.sampleUs)) /
          us;
    edges.push_back(e);
    r.end = time;
    r.ok = true;
    constexpr double dv = 7.5 / 4096, di = 12.5 / 4096;
    if (site >= 0 || us >= CompactProbeUs)
      r.i = float(std::nearbyint(sample.bus / di) * di);
    if (site >= 0) {
      int j = edge(site);
      double upper = std::nearbyint(sample.volts[j] / dv) * dv;
      r.v = float(upper - std::nearbyint(sample.volts[j - 1] / dv) * dv);
      r.i = float(r.i - (10 - j) * upper / 30000);
    }
    if (minimum)
      waitUntil(time + 8);
    return r;
  }
};

struct Board : Plant {
  Reading emit(Pins p, unsigned us, int site) {
    return fire(p, us, site, UINT64_MAX, UINT64_MAX, 0);
  }
  Reading sample(Pins p, unsigned us, int site) {
    Plant preview;
    preview.wire = wire;
    preview.support = support;
    return preview.fire(p, us, site, UINT64_MAX, UINT64_MAX, 0);
  }
  Reading play(Pins p, Pulse &wave, Feedback &fb) {
    return replay(*this, p, wave, fb);
  }
  Server server;
  State state;
  struct Checkpoint {
    uint64_t at;
    State state;
    TrainProgress progress;
  };
  std::vector<Checkpoint> history;
  explicit Board(int unit, double limit, bool synchronous) {
    if (unit < 1 || !(limit >= 100 && limit <= 750))
      throw std::invalid_argument("Invalid unit or temperature limit");
    server.reset(unit);
    server.limit = float(limit);
    server.mode = synchronous ? Synchronous : Interleave;
    state.wires = 4;
    state.cal.r20 = wireRef(4);
    // Cold calibration from the reference numerical commissioning fixture.
    const float series[] = {.1102399603f, .1170234978f, .1308192015f,
                            .1095955223f, .1226173043f, .1337810755f,
                            .111793533f,  .1241393462f, .1362596601f};
    std::copy_n(series, 9, state.cal.series);
    state.cal.switchOhm = .07163723558f;
    state.initializeThermal(0);
    state.calibrated = state.armed = true;
  }
  void checkpoint() { history.push_back({time, state, server.progress}); }
  Outcome service() {
    if (history.empty() ||
        history.back().progress.completed != server.progress.completed)
      checkpoint();
    return state.armed ? Done : Unarmed;
  }
  void note(const State &, unsigned, unsigned, int, const Reading &,
            const Power &) {
    checkpoint();
  }
  struct Reply {
    uint8_t bytes[512]{};
    unsigned size = 0;
    std::string result = "invalid";
    bool drove = false;
  };
  Reply receive(uint64_t at, const std::string &msg) {
    Reply out;
    if (msg.empty() || msg.size() > 256 || msg.size() % 4)
      return out;
    auto data = reinterpret_cast<const uint8_t *>(msg.data());
    auto len = unsigned(msg.size());
    Request r;
    r.mode = server.mode;
    auto code = parseMessage({data, len}, server.addr, r);
    bool drive = r.op == Operation::Pulse || r.op == Operation::Train;
    if (drive && code != Done) {
      out.result = outcomeName(code);
      return out;
    }
    if (drive) {
      if (at < time) {
        out.result = "busy";
        return out;
      }
      waitUntil(at);
      edges.clear();
      history.clear();
      state.mode = server.mode;
      state.ceiling = server.limit;
      if (r.train)
        server.progress = {r.pulses, 0, "playing"};
      checkpoint();
      out.drove = true;
      code = r.train ? runTrain(state, *this, r, server.progress)
                     : runPass(state, *this, r);
      out.result = outcomeName(code);
      if (r.train)
        server.progress.result = outcomeName(code);
      return out;
    }
    // The electrical schedule is computed ahead. Management requests
    // during a pulse see only state available at their reception time.
    const uint64_t saved = time;
    const bool playing = at < time;
    auto complete = server.progress;
    State snapshot = state;
    if (playing && !history.empty()) {
      auto it = std::upper_bound(
          history.begin(), history.end(), at,
          [](uint64_t t, const Checkpoint &c) { return t < c.at; });
      if (it != history.begin())
        --it;
      snapshot = it->state;
      server.progress = it->progress;
      // A query mid-pulse must include the ON time already delivered,
      // without leaking a future temperature or a future train count.
      if (r.op == Operation::TemperatureQuery) {
        for (const auto &edge : edges) {
          if (edge.end <= it->at)
            continue;
          if (edge.start >= at)
            break;
          for (int k = 0; k < 9; ++k) {
            if (!edge.power[k])
              continue;
            auto &c = snapshot.cell[k];
            advance(c, snapshot.cal.ambient, uint64_t(edge.start), 0,
                    snapshot.tuning, snapshot.wires);
            heat(c, snapshot, std::min(at, uint64_t(edge.end)),
                 float(edge.power[k]));
          }
        }
      }
    }
    time = at;
    bool ignored = false;
    out.size =
        server.handle(data, len, out.bytes, snapshot, *this, ignored, playing);
    time = saved;
    server.progress = complete;
    if (code == Done)
      out.result = (r.op == Operation::SetLimit || r.op == Operation::SetMode)
                       ? "configured"
                       : "query";
    return out;
  }
};
} // namespace vt
