# Security Policy

BugBench runs untrusted code. Its Docker sandbox reduces risk (no network, resource limits, read-only
filesystem, dropped capabilities, non-root user) but is **not** a hardened sandbox: containers share the host
kernel. The local fallback executor provides **no** isolation and is used only for the benchmark's own trusted
code unless an operator explicitly opts in with `BUGBENCH_ALLOW_UNSAFE_LOCAL=true`.

Do not expose the API or dashboard to untrusted networks: there is no authentication.

For adversarial or large-scale workloads use stronger isolation (gVisor, Kata Containers, Firecracker, or
dedicated VMs). See [docs/SECURITY.md](docs/SECURITY.md) and [docs/LIMITATIONS.md](docs/LIMITATIONS.md).

## Reporting a vulnerability

Please report vulnerabilities privately to the repository maintainers (e.g. via GitHub private vulnerability
reporting once the repository is published) rather than opening a public issue. Include reproduction steps and
the affected version.
