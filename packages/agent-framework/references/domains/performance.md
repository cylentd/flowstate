# Performance library and reference shelf

Verified: 2026-12-03. Measure before changing code. A fast change without a recorded baseline and bottleneck profile is guesswork.

## Profiling, benchmarking, and load tools

| Repo | What it is for | Reach for it when |
| --- | --- | --- |
| [sharkdp/hyperfine](https://github.com/sharkdp/hyperfine) | Statistical CLI benchmarking with warmups and JSON export | Comparing command, build, or script runtimes honestly across multiple runs |
| [benfred/py-spy](https://github.com/benfred/py-spy) | Low-overhead sampling profiler and flame graphs for Python | Finding CPU hotspots in Python apps or tests without modifying code |
| [plasma-umass/scalene](https://github.com/plasma-umass/scalene) | Line-level CPU, Python-vs-C, and memory leak profiler for Python | Separating Python overhead from native C/NumPy time and finding memory growth |
| [tinylibs/tinybench](https://github.com/tinylibs/tinybench) | Lightweight JS/TS micro-benchmarking library | Measuring hot pure functions in Node or browser with statistical summaries |
| [clinicjs/node-clinic](https://github.com/clinicjs/node-clinic) | Node.js event-loop, flame-graph, and async-I/O diagnostics | Diagnosing blocked event loops, GC pauses, or async waterfalls in Node servers |
| [GoogleChrome/lighthouse](https://github.com/GoogleChrome/lighthouse) | Core Web Vitals (LCP, INP, CLS), bundle, and render audits | Auditing browser page-load and interaction responsiveness |
| [grafana/k6](https://github.com/grafana/k6) | Scriptable HTTP/WebSocket load testing with latency thresholds | Measuring p50/p95/p99 latency and throughput under concurrency |

## Skills and canonical references

| Repo | What it is for | Reach for it when |
| --- | --- | --- |
| [vercel-labs/agent-skills](https://github.com/vercel-labs/agent-skills) | `skills/react-best-practices`: async waterfalls, bundle size, SSR, re-renders | Auditing React/Next.js frontend and server-rendering bottlenecks |
| [igrigorik/hpbn.co](https://github.com/igrigorik/hpbn.co) | *High Performance Browser Networking* (TCP, TLS, HTTP/2-3, WebSockets) | Fixing network latency, connection reuse, payload sizing, or streaming overhead |
| [dendibakh/perf-book](https://github.com/dendibakh/perf-book) | *Performance Analysis and Tuning on Modern CPUs* | Low-level CPU cache, branch prediction, vectorization, and hardware-counter tuning |
| [brendangregg/perf-tools](https://github.com/brendangregg/perf-tools) | Systems performance tools, USE method, and flame-graph methodology | Root-causing OS, disk, memory, or CPU saturation in Linux/server workloads |

## Rules

- **Baseline first:** record wall time, p50/p95/p99 latency, and peak memory on realistic data sizes before touching code; re-measure under the same conditions after.
- **Fix the biggest tier first:** eliminate network/DB waterfalls and O(n^2) algorithms before micro-optimizing inner syntax.
- **Test under realistic load and throttling:** measure web UI under 4x CPU throttling (CDP `Emulation.setCPUThrottlingRate`) and backend endpoints with production-shaped row counts.
- **Keep a regression budget:** once a hot path is fixed, guard it with a benchmark or budget test (`pytest_limits`, k6 threshold, or bundle-size cap) rather than assuming it stays fast.
