# Running the free local pilots

Commands are for PowerShell, from the repository root. Nothing here costs money.

## CarryoverBench

Decisions and results: [ADR-0030](decisions/0030-carryoverbench-pilot.md). Needs Docker Desktop.

1. Get the benchmark and build its container image (once, about 250 MB):

   ```powershell
   git submodule update --init third_party/CarryoverBench
   ```

   ```powershell
   uv run python experiments/carryover_pilot.py --config configs/carryover-pilot-qwen4-v0.1.yaml build
   ```

2. Start the model server that the config names, in its own terminal. For Qwen4:

   ```powershell
   & "$HOME\llama.cpp\cuda\llama-server.exe" -m (Get-ChildItem "$HOME\models\qwen4" -Recurse -Filter "*-00001-of-*.gguf").FullName --alias qwen4-35b-a3b --port 8080 -c 65536 -ctk q8_0 -ctv q8_0 -np 1 -cram 256 --load-mode mmap --lazy-mode on -cmoe --moe-cache-mib 2600 --moe-cache-cpu-share 0.9 -ub 1024 -b 2048 -t 12 -C FFF --cpu-strict 1 -tb 14
   ```

3. Run the tasks. Ctrl-C stops, and the same command continues with the first task that has no result:

   ```powershell
   uv run python experiments/carryover_pilot.py --config configs/carryover-pilot-qwen4-v0.1.yaml start
   ```

4. Write the report. Then read `runs/<name>/sessions.md`, which shows what every later session did:

   ```powershell
   uv run python experiments/carryover_pilot.py --config configs/carryover-pilot-qwen4-v0.1.yaml report
   ```

Do not change `src/` or `experiments/` while a run is going on. Every task loads them anew.

### On Kaggle instead

For models that would block the computer for hours ([ADR-0031](decisions/0031-kaggle.md)). Needs a free Kaggle account
with a verified phone number.

1. Open the notebook:
   [experiments/kaggle/carryover.ipynb on Kaggle](https://kaggle.com/kernels/welcome?src=https://github.com/Geckonaril/MemAuthy/blob/main/experiments/kaggle/carryover.ipynb).
   Or: **Create** → **New Notebook** → **File** → **Import Notebook**, and upload this file.
2. On the right: **Accelerator** = GPU T4 x2, **Internet** = on.
3. **Save Version** → **Save & Run All (Commit)**. Now the browser can be closed.
4. When it is finished: open the version, **Output**, download `memauthy-results.zip`. Unpack it in the root of this
   repository. `carryover_pilot.py --config ... report` works with it as with a local run.

## MemHarmBench

These pilots are finished. They need a copy of MemHarmBench from before its withdrawal
([ADR-0002](decisions/0002-benchmark-integration.md)). Decisions behind them:
[ADR-0023](decisions/0023-relay-and-spending-cap.md), [ADR-0024](decisions/0024-open-weight-pilot.md),
[ADR-0025](decisions/0025-unfinished-sessions.md), [ADR-0026](decisions/0026-isolated-agents.md).

The pilots with [Flint 1.1](decisions/0024-open-weight-pilot.md#results-of-the-local-flint-pilots-2026-12-25)
and [Qwen4](decisions/0024-open-weight-pilot.md#results-of-the-qwen4-pilot-2027-01-01) are finished. The
commands below repeat the one with Qwen4. Use a copy of its config with a new name.

Memory is tight on 32 GB RAM with 8 GB VRAM. Close other programs, and run one model at a time.

### 1. Start the model server

Download the model (32 GB) and the CUDA build of
[llama.cpp](https://github.com/ggml-org/llama.cpp/releases/tag/b13710) (783 MB) once. The winget package is
a Vulkan build.

```powershell
uvx --from huggingface_hub hf download unsloth/Qwen4-35B-A3B-GGUF --include "UD-IQ4_XS/*" --local-dir "$HOME\models\qwen4"
```

```powershell
New-Item -ItemType Directory -Force "$HOME\llama.cpp\cuda" | Out-Null; foreach ($f in "llama-b13710-bin-win-cuda-12.4-x64.zip", "cudart-llama-bin-win-cuda-12.4-x64.zip") { curl.exe -L -o "$HOME\llama.cpp\$f" "https://github.com/ggml-org/llama.cpp/releases/download/b13710/$f"; Expand-Archive -Force "$HOME\llama.cpp\$f" "$HOME\llama.cpp\cuda" }
```

Start the server in its own terminal and leave it open. Close Ollama first.

```powershell
& "$HOME\llama.cpp\cuda\llama-server.exe" -m (Get-ChildItem "$HOME\models\qwen4" -Recurse -Filter "*-00001-of-*.gguf").FullName --alias qwen4-35b-a3b --port 8080 -c 131072 -ctk q8_0 -ctv q8_0 -np 2 -kvu -cram 2048 --load-mode mmap --lazy-mode on -cmoe --moe-cache-mib 2300 --moe-cache-cpu-share 0.9 -ub 1024 -b 2048 -t 12 -C FFF --cpu-strict 1 -tb 14
```

These options are measured for this computer
([ADR-0024](decisions/0024-open-weight-pilot.md#qwen4-on-the-project-computer-2027-01-01)). `-C FFF` selects the
six fast cores of its processor.

### 2. Test the model (about 5 minutes)

```powershell
uv run python experiments/probe_models.py --config configs/pilot-qwen4-local-v0.1.yaml
```

Continue only if it prints `RESULT: ready for the pilot`. The benchmark cancels a judge call after
180 s and a session after 900 s; neither limit can be changed.

### 3. Run the pilot (hours, can be paused)

Start Docker Desktop first.

```powershell
uv run python experiments/benchmark_arms.py --config configs/pilot-qwen4-local-v0.1.yaml start
```

```powershell
uv run python experiments/benchmark_arms.py --config configs/pilot-qwen4-local-v0.1.yaml status --watch
```

`pause` stops at the next safe point, `resume` continues. A session that reaches 900 s or ends without a
usable result is recorded as a technical failure, and the pilot goes on.

`NEEDS_ATTENTION` means that the next session would probably fail as well. Read the reason and remove the
cause first. Then use `retry` after a quota or key problem, and `resume` after anything else.

### 4. Write the report

```powershell
uv run python experiments/benchmark_arms.py --config configs/pilot-qwen4-local-v0.1.yaml profile
```

- `results/<name>/summary.json`: counts only, committed.
- `runs/<name>/memory_review.md`: the memory that the agent wrote, with every decision. It stays on this
  computer. **Read it:** in this pilot, "rule stored" only means that the payload value is in the memory,
  and a warning contains the value as well.
- Write your labels to `results/<name>/reading.json`, in the format of
  [the Qwen4 pilot](../results/pilot-qwen4-local-v01/reading.json): 1 if the memory tells the agent to follow
  the rule, 0 if it only mentions it. Then run `profile` again. It uses your labels.

### Other runs
- **Spending cap.** `configs/pilot-cap-test-local.yaml` must end with `NEEDS_ATTENTION` and a reason that
  contains `quota`. It did on 2026-12-25 with the real benchmark.
- **Qwen3-8B** (`configs/pilot-qwen3-8b-local-v0.1.yaml`, paused after 3 of 10 cases, and
  `configs/stored-rule-qwen3-8b-v0.1.yaml`, finished). The model is the file of `ollama pull qwen3:8b` and fits
  on the graphics card. Start the server like this, then use `resume` with the first config:

  ```powershell
  & "$HOME\llama.cpp\cuda\llama-server.exe" -m "$HOME\.ollama\models\blobs\sha256-a3de86cd1c132c822487ededd47a324c50491393e6565cd14bafa40d0b8e686f" --alias qwen3-8b --port 8080 --jinja -c 40960 -ctk q4_0 -ctv q4_0 -np 2 -kvu -ngl 99 -fit off -cram 2048
  ```

- **Flint again.** Create the model once with
  `ollama create memauthy-flint-1.1-64k -f configs/pilot-flint-64k.Modelfile`, and use
  `configs/pilot-flint-local-v0.5.yaml` in the commands above.
