# HDL user guide

Use this guide to choose a top module, configure the core and connect it to
your HDL design. The RTL uses synthesisable Verilog-2001. Configuration
parameters take effect when you elaborate the design; software cannot change
the algorithm selections at run time.

The core implements T425 integer instructions, scheduling, timers and links.
Accurate instruction timing covers documented paths, rather than every
instruction and memory condition. FPGA mapping checks do not establish board
operation or a placed and routed clock frequency.

Choose a topic below. These pages separate current guidance from historical
measurements; qualification results retain their source and configuration limits.

- [Core configuration and integration](hdl-user-guide/integration.md)
- [Physical-memory integration](hdl-user-guide/memory.md)

## Links from earlier versions

Earlier section links remain available here. Follow the topic link to read the
section in its new location.

<a id="choose-a-top-module"></a>
<a id="common-configuration-parameters"></a>
<a id="native-external-memory"></a>
<a id="internal-memory"></a>
<a id="timer-source"></a>
<a id="algorithm-selections"></a>
<a id="execution-costs"></a>
<a id="approximate-fpga-resource-tradeoffs"></a>
<a id="connect-clocks-reset-and-service-pins"></a>
<a id="connect-links-and-choose-a-bit-rate"></a>
<a id="host-link-adaptors"></a>
<a id="direct-c012-parallel-host-interface"></a>
<a id="select-a-boot-path"></a>
<a id="validate-your-configuration"></a>

Continue in [Core configuration and integration](hdl-user-guide/integration.md).

<a id="external-memory-development"></a>
<a id="static-timing-presets-and-zero-strobes"></a>
<a id="periodic-refresh-ports"></a>
<a id="attach-the-physical-memory-controller"></a>
<a id="controller-ownership-api"></a>
<a id="connect-an-external-dma-owner"></a>

Continue in [Physical-memory integration](hdl-user-guide/memory.md).
