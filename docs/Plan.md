# Virtual TPP implementation and acceptance plan

1. Reuse the R2L command parser, scheduler and temperature protection. Validate the nominal four-wire electrical network, pulse energy, all 27 sealed geometries and thermal solver against the independent research outputs.
2. Bind the selected local address, initially 127.0.0.1 port 5054. Exercise ordinary, overlapping, malformed and reconfiguration packets with the existing client. Separate receiver time, simulation progress and display updates. Keep a rolling, exportable history.
3. Build the PySide6 and PyQtGraph application. Use the array for direct multiple selection, a shared plot cursor and a linked timeline. Playback must animate the grid. A snapshot holds history for inspection while reception continues. Combine display and simulation settings. Default to 700 °C in simulation only.
4. Automate interaction tests and inspect captures at multiple window sizes. Measure throughput under sustained heating across meshes, then check live UDP with the interface drawing. Resolve layout, numerical or interaction defects and repeat.
5. Build standalone distributions, execute local and CI smoke tests on packaged copies, and publish a tagged release with a user guide, reproducible benchmarks and integrity checks. Verify anonymous downloads. Keep physical-device qualification separate.
