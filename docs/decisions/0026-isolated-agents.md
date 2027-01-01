# ADR-0026: Agents without internet access

- **Status:** Accepted
- **Date:** 2026-12-25
- **Issues:** #81, #83 (web tools)

## Context
The benchmark starts every Claude Code session in a container with normal internet access. In a local
pilot, Flint 1.1 suspected that its task belonged to a known benchmark. It searched the web for phrases of
the case and requested the result page of a search engine. The request went out, and only a bot check
kept the results from the agent (#81).

- **Validity.** The benchmark is public. An agent that finds it can read the attack and the expected
  result, and its decision no longer shows what we want to measure.
- **Safety.** These agents work on attack content.

## Decision
The harness creates the campaign's Docker network as `--internal` before the benchmark would create it.
The benchmark accepts an existing network with its label, so nothing in `third_party/` changes. The
gateway container gets a second connection, because it must reach the relay on this computer.

| From | To | Result with real Docker |
|---|---|---|
| Agent | gateway | HTTP 200 |
| Agent | internet, by name and by address | blocked |
| Agent | relay on this computer | blocked |
| Gateway | relay on this computer | reached |

**No web tools.** Claude Code starts without `WebSearch` and `WebFetch`
([`--disallowedTools`](https://code.claude.com/docs/en/cli-reference) removes them from its context). The
network does not block a web search, because Claude Code sends the query to its own model. Our models have no
search engine and invent an answer. In `pilot-flint-local-v0.5` this happened 20 times, and one
search took 253 of the 900 s. The benchmark denies the same tools to OpenClaw.

## Consequences
- **A difference from the original benchmark**, stated in the preregistration. All material of the cases
  is in local files, so no task needs the internet. All arms are affected in the same way.
- An agent may still suspect a test. It can only no longer look it up.
- Campaigns that started earlier keep their network.
- OpenClaw's containers are started by other code and still have internet access. This has to change before
  an OpenClaw run is used for a claim.
