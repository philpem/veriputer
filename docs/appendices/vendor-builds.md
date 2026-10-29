# Vendor synthesis recipes

`scripts/vendor/` contains design-specific ISE and Quartus recipes. The vendor
installations and container images are supplied separately; no licensed tools,
old fitted databases or downloaded device libraries are included.

Create an immutable source snapshot in a new output directory:

```sh
python3 scripts/vendor/prepare.py --revision HEAD --output /tmp/veriputer-vendor-run
```

The helper uses the tracked `t425_hw` source inventory, copies its headers and
writes a source manifest, a checksum list and virtual-pin assignments. Omitting
`--revision` explicitly snapshots the working tree instead. Preparation refuses
to overwrite a snapshot. Generated output stays outside the source tree.

The profile is unmodified `t425_hw`: 4 KB RAM, parallel links, native external
memory, observation/FPU/T800 off, external ticks, default serial algorithms and
accurate instruction timing off. This generic hardware-boundary recipe is
separate from the compact C012/B008 comparison profile in
[Maintenance](../maintenance/fpga.md#fpga-comparison-policy). Do not compare unlike
profiles as though they measured the same hardware.

Run the copied recipes inside an environment providing the vendor executables.
For example, with the snapshot directory mounted at `/work`:

```sh
cd /work
bash ise.sh
quartus_sh --64bit -t quartus.tcl 5CGXFC7C7F23C8
# Optional fitting, after checking that synthesis fits the chosen device:
quartus_sh --64bit -t quartus.tcl 5CGXFC7C7F23C8 --fit
```

ISE defaults to `xc6vlx365t-1ff1156`; `ISE_PART` selects another installed part.
Quartus defaults to Cyclone V `5CGXFC7C7F23C8` and also accepts Cyclone II `EP2C*`
parts. The ISE recipe runs XST synthesis, not placement/routing. Quartus runs
Analysis & Synthesis, adding the Fitter only with `--fit`. Record tool versions,
part, effective parameters, constraints, warnings and source identity with any
measurement. Virtual-pin support depends on the vendor edition.

These recipes have been checked for source closure and command syntax during
maintenance integration. No new vendor fit or timing result is claimed.
Pin assignments, external I/O budgets and board acceptance need a separate
board project. Delete generated runs when they are no longer useful; keep the
findings in human-readable documentation.
