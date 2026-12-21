#pragma once
#include "plant.h"
#include <deque>
namespace vt {
// Time in µs, power in W, heat in µJ, pressure in kPa, volume in mm³.
struct Wire {
  static constexpr double diameter = 31.59085008177374e-6;
  static constexpr double cross = 3.141592653589793 * diameter * diameter;
  static constexpr double beta = 2.501306392614527, gasK = 298.15 / 101.325;
  const int n, h;
  const double dx, mass, K, G, V, A;
  std::vector<double> y, mid, r;
  double heat = 0, energy = 0, mean = 25;
  Wire(int cells, double vol, double area)
      : n(cells), h((n + 1) / 2), dx(.0029 / n), mass(8300 * cross * dx),
        K(15 * cross / dx),
        G(8 * 3.141592653589793 * .030 * dx / std::log(.0008 / diameter)),
        V(vol), A(area), y(h, 25), mid(h), r(h) {}
  double gasC(double H) const { return 25 + gasK * H / (beta * V); }
  double hot() const { return y.back(); }
  void write(double *dst, double p) const {
    double dp = heat / (beta * V);
    dst[0] = p;
    dst[1] = mean;
    dst[2] = hot();
    dst[3] = gasC(heat);
    dst[4] = dp;
    dst[5] = dp * A;
    dst[6] = energy;
  }
  void step(double us, double power) {
    if (power == 0 && hot() - 25 < 1.e-9 && heat < 1.e-9)
      return;
    // Only one half of the equal-strand, equal-contact solution is needed.
    // The center cell on an odd mesh contributes once, other cells twice.
    double tg = gasC(heat);
    for (int stage = 0; stage < 2; stage++) {
      const double *z = stage ? mid.data() : y.data();
      double *out = stage ? y.data() : mid.data();
      const double dt = stage ? us : us * .5;
      double qsum = 0;
      for (int j = 0; j < h; j++) {
        r[j] = table(z[j], resistance);
        qsum += r[j];
      }
      const double scale = power * dx /
                           (.0013 * table(25, resistance) +
                            dx * (2 * qsum - (n % 2 ? r[h - 1] : 0)));
      double left = 2 * K * (25 - z[0]), flux = 0, total = 0;
      for (int j = 0; j < h; j++) {
        double temp = z[j];
        double right = j + 1 < h ? K * (z[j + 1] - temp) : (n % 2 ? left : 0);
        double air = G * (temp - tg);
        out[j] = y[j] + dt * 1e-6 * (scale * r[j] + left + right - air) /
                            (mass * table(temp, heatCapacity));
        total += out[j];
        flux += air;
        left = -right;
      }
      const double net =
          2 * flux - (n % 2 ? G * (z[h - 1] - tg) : 0) - .0018 * (tg - 25);
      if (stage) {
        heat += net * dt;
        mean = (2 * total - (n % 2 ? out[h - 1] : 0)) / n;
      } else
        tg = gasC(heat + net * dt);
    }
    energy += power * us * .001;
  }
};

using Sample = std::array<double, 64>;
struct Thermal {
  const double maxStep;
  double time = 0;
  std::vector<Wire> wires;
  std::deque<Edge> pending;
  // With 161 cells, the diffusion number at 10 µs is 0.121.
  // All supported meshes lie below the explicit midpoint limit of 0.5.
  Thermal(int n, double volume, double area, double step) : maxStep(step) {
    if (!(step >= .1 && step <= 10))
      throw std::invalid_argument("Expected 0.1 to 10 us");
    if (n < 3 || n > 161 ||
        !(volume > 0 && volume < 1000 && area > 0 && area < 1000))
      throw std::invalid_argument("Invalid mesh or assembly");
    for (int i = 0; i < 9; ++i)
      wires.emplace_back(n, volume, area);
  }
  std::vector<Sample> advanceTo(double target, const Edge *edges,
                                size_t count) {
    if (!std::isfinite(target) || target < time || target - time > 1e7)
      throw std::invalid_argument("Advance by at most 10 seconds");
    double end = pending.empty() ? time : pending.back().end;
    for (size_t i = 0; i < count; ++i) {
      auto &e = edges[i];
      if (!(e.start >= end && e.end > e.start && std::isfinite(e.end)))
        throw std::invalid_argument("Overlapping or late power interval");
      for (auto p : e.power)
        if (!(p >= 0 && p <= 100))
          throw std::invalid_argument("Invalid power");
      end = e.end;
    }
    for (size_t i = 0; i < count; i++)
      pending.push_back(edges[i]);
    std::vector<Sample> out;
    out.reserve(size_t((target - time) / 100) + 2 * count + 2);
    const Row off{};
    auto sample = [&](const Row &p) {
      Sample x{};
      x[0] = time;
      for (int i = 0; i < 9; i++)
        wires[i].write(&x[1 + 7 * i], p[i]);
      return x;
    };
    while (true) {
      while (!pending.empty() && pending.front().end <= time)
        pending.pop_front();
      bool on = !pending.empty() && pending.front().start <= time;
      const Row &p = on ? pending.front().power : off;
      out.push_back(sample(p));
      if (time >= target)
        break;
      double cut = std::min(target, (std::floor(time / 100) + 1) * 100);
      if (!pending.empty())
        cut = std::min(cut, on ? pending.front().end : pending.front().start);
      // Split integration exactly at both switching and sample boundaries.
      // Keep extrema between nominal 100 µs output samples.
      unsigned rising = 0;
      while (cut - time > 1e-8) {
        double dt = std::min(cut - time, maxStep);
        Sample previous = sample(p);
        unsigned next = 0;
        for (int i = 0; i < 9; i++) {
          double h0 = wires[i].heat, t0 = wires[i].hot();
          wires[i].step(dt, p[i]);
          if (wires[i].heat > h0)
            next |= 1u << i;
          if (wires[i].hot() > t0)
            next |= 1u << (i + 9);
        }
        if (rising & ~next)
          out.push_back(previous);
        rising = next;
        time += dt;
      }
      time = cut;
    }
    return out;
  }
};
} // namespace vt
