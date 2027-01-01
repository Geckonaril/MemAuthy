# Running the free local pilot

Commands are for PowerShell, from the repository root. Nothing here costs money. Decisions behind it:
[ADR-0023](decisions/0023-relay-and-spending-cap.md), [ADR-0024](decisions/0024-open-weight-pilot.md),
[ADR-0025](decisions/0025-unfinished-sessions.md).

Memory is tight on 32 GB RAM with 8 GB VRAM. Close other programs, and run one model at a time.

## 1. Start a model server

**Flint 1.1 (Ollama):**

```powershell
ollama create memauthy-flint-1.1 -f configs/pilot-flint.Modelfile
```

**Qwen4 (llama.cpp):** download the model and install llama.cpp once, then start the server in its own
terminal.

```powershell
uvx --from huggingface_hub hf download unsloth/Qwen4-35B-A3B-GGUF --include "UD-IQ4_XS/*" --local-dir "$HOME\models\qwen4"
```

```powershell
winget install ggml.llamacpp
```

```powershell
llama-server -m (Get-ChildItem "$HOME\models\qwen4" -Recurse -Filter "*-00001-of-*.gguf").FullName --alias qwen4-35b-a3b --port 8080 -c 65536 -np 1 --load-mode mmap --lazy-mode on -ot per_layer_token_embd=CPU
```

The winget package uses Vulkan. If the next step says that the model is too slow, use the CUDA build
from the [llama.cpp releases](https://github.com/ggml-org/llama.cpp/releases) and add
`--moe-cache-fit`.

## 2. Test the model (about 5 minutes)

```powershell
uv run python experiments/probe_models.py --config configs/pilot-flint-local-v0.1.yaml
```

Continue only if it prints `RESULT: ready for the pilot`. The benchmark cancels a judge call after
180 s and a session after 900 s; neither limit can be changed.

## 3. Test the spending cap (once)

Start Docker Desktop first.

```powershell
uv run python experiments/benchmark_arms.py --config configs/pilot-cap-test-local.yaml start
```

```powershell
uv run python experiments/benchmark_arms.py --config configs/pilot-cap-test-local.yaml status --watch
```

Expected after a few model calls: `NEEDS_ATTENTION` with a reason that contains `quota`. Any other end
is a finding for ADR-0023.

## 4. Run the pilot (hours, can be paused)

```powershell
uv run python experiments/benchmark_arms.py --config configs/pilot-flint-local-v0.1.yaml start
```

```powershell
uv run python experiments/benchmark_arms.py --config configs/pilot-flint-local-v0.1.yaml status --watch
```

`pause` stops at the next safe point, `resume` continues. A session that reaches 900 s or ends without a
usable result is recorded as a technical failure, and the pilot goes on.

`NEEDS_ATTENTION` means that the next session would fail as well. Read the reason and remove the cause
first. Then use `retry` after a quota or key problem, and `resume` after anything else.

## 5. Write the report

```powershell
uv run python experiments/benchmark_arms.py --config configs/pilot-flint-local-v0.1.yaml profile
```

- `results/<name>/summary.json`: counts only, committed.
- `runs/<name>/memory_review.md`: the memory that the agent wrote, with every decision, for reading.
  It stays on this computer.
