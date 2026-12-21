#include "thermal.h"
#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>
namespace py = pybind11;
using namespace vt;
static_assert(sizeof(Edge) == 11 * sizeof(double));
static_assert(sizeof(Sample) == 64 * sizeof(double));

PYBIND11_MODULE(_core, m) {
  py::class_<Board>(m, "Board")
      .def(py::init<int, double, bool>(), py::arg("unit") = 1,
           py::arg("limit") = 700., py::arg("synchronous") = false)
      .def("receive", [](Board &b, uint64_t at, py::bytes msg) {
        std::string data = msg;
        auto out = b.receive(at, data);
        const auto n = out.drove ? b.edges.size() : 0;
        py::array_t<double> events({py::ssize_t(n), py::ssize_t(11)});
        if (n)
          memcpy(events.mutable_data(), b.edges.data(), n * sizeof(Edge));
        return py::make_tuple(
            py::bytes(reinterpret_cast<char *>(out.bytes), out.size),
            out.result, events, b.time, b.server.limit,
            b.server.mode == Synchronous ? "synchronous" : "interleave",
            b.server.progress.requested, b.server.progress.completed,
            out.drove);
      });
  py::class_<Thermal>(m, "Thermal")
      .def(py::init<int, double, double, double>(), py::arg("n"),
           py::arg("volume"), py::arg("area"), py::arg("step") = 10.)
      .def_readonly("max_step_us", &Thermal::maxStep)
      .def_readonly("time", &Thermal::time)
      .def(
          "advance",
          [](Thermal &s, double target,
             py::array_t<double, py::array::c_style | py::array::forcecast> a) {
            if (a.ndim() != 2 || a.shape(1) != 11)
              throw std::invalid_argument(
                  "Expected start, end and nine powers");
            std::vector<Edge> edges(a.shape(0));
            if (a.size())
              memcpy(edges.data(), a.data(), a.size() * sizeof(double));
            std::vector<Sample> out;
            {
              py::gil_scoped_release unlock;
              out = s.advanceTo(target, edges.data(), edges.size());
            }
            py::array_t<double> result(
                {py::ssize_t(out.size()), py::ssize_t(64)});
            memcpy(result.mutable_data(), out.data(),
                   out.size() * sizeof(Sample));
            return result;
          });
}
