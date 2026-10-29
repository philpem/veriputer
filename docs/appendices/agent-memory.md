# Optional agent memory

Hindsight is optional tooling for development sessions. It is not needed to
build, simulate or validate the processor.

The stable bank name is `projects::transputer::veriputer`. On the project's existing
server this is a primary alias of `coding-agent::transputer`. The earlier
`coding-agent::veriputer` alias also remains valid. All three names reach the
same bank and history. No memories were copied, deleted or reseeded.
A different Hindsight server needs its own bank or equivalent alias.

The coding-agent plugin reads user configuration from
`~/.hindsight/coding-agent.json`; it deliberately does not activate configuration
from a cloned repository. To opt this checkout into your installed plugin, run:

```sh
python3 scripts/configure_hindsight.py
```

This explicitly merges the checkout's absolute path and stable bank name into
`mapPathToBank`, preserving other projects and connection settings. To select a
self-hosted server at the same time:

```sh
python3 scripts/configure_hindsight.py --api-url https://your-hindsight-server.example
```

Authentication belongs in your private user configuration or the plugin's
supported credential environment. No server credentials are distributed here.
The configure script writes the user configuration with owner-only permissions.
Restart the agent session after changing bank routing. Repeat the mapping
command if you move or clone the checkout to another path.

Use the installed `hindsight-coding-agent` skill for plugin installation and
diagnostics. Keep unresolved defects on GitHub and durable engineering guidance
in the repository even when memory is enabled.
