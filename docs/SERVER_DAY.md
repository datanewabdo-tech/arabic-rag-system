# Server day: one-page checklist

What to do on the GPU server, in order, from `git clone` to the first admin login. The
details behind each step are in [INSTALL.md](INSTALL.md). If a step fails, see
[TROUBLESHOOTING.md](TROUBLESHOOTING.md), and run `make support-bundle` to get one file
you can safely share.

Time needed: about 2 hours of work, plus about 1 unattended hour per model tested.

Replace `rag.example.local` with your DNS name.

## 1. Check the machine

```bash
nvidia-smi
```

The first line must show **Driver Version 580 or newer**, which the CUDA 13.2 image needs.
If it is older, upgrade the driver first (TROUBLESHOOTING #1).

```bash
docker run --rm --gpus all nvidia/cuda:13.0.1-base-ubuntu24.04 nvidia-smi
```

It must print the same GPU. If it does not, see TROUBLESHOOTING #2.

## 2. Code, models, images (internet needed; 1–2 h, mostly downloads)

```bash
sudo mkdir -p /opt/rag && sudo chown "$USER" /opt/rag && git clone <repository-url> /opt/rag && cd /opt/rag
```

```bash
make install && make models && make corpus
```

```bash
scripts/download_models.sh --only none --llm Qwen/Qwen3-8B-AWQ --llm Qwen/Qwen3-14B-AWQ
```

```bash
make images
```

`make corpus` writes the synthetic evaluation documents that `make benchmark-one` uses.

## 3. Configure

```bash
scripts/setup_server.sh --profile 12gb --server-name rag.example.local
```

Copy your organisation's certificate and key over `data/tls/cert.pem` and
`data/tls/key.pem` (certificate first, then the intermediates).

## 4. Test each candidate model: `make benchmark-one` (about 1 h each, unattended)

The production stack must be stopped while you test, because both use the GPU. The test
runs in a separate, throw-away stack (`rag-bench`) with synthetic documents.

For each candidate in the table:

1. Put the candidate's lines into `.env`, replacing the existing ones.
2. Run the test:

   ```bash
   make benchmark-one 2>&1 | tee -a data/benchmark.log
   ```

3. When it ends, read the new row in `eval/reports/server_models.md`.

| Candidate | `.env` lines |
|---|---|
| Qwen3-8B AWQ (start here) | `LLM_DIR=Qwen3-8B-AWQ`, `LLM_MODEL=qwen3-8b-awq`, `ENRICH_MODEL=qwen3-8b-awq`, `LLM_QUANTIZATION_LABEL=AWQ-int4`, `VLLM_MAX_NUM_SEQS=32`, `LLM_DISABLE_THINKING=true` |
| Qwen3-14B AWQ | `LLM_DIR=Qwen3-14B-AWQ`, `LLM_MODEL=qwen3-14b-awq`, `ENRICH_MODEL=qwen3-14b-awq`, `LLM_QUANTIZATION_LABEL=AWQ-int4`, `VLLM_MAX_NUM_SEQS=16`, `LLM_DISABLE_THINKING=true` |

Keep `VLLM_GPU_MEMORY_UTILIZATION=0.85` and `VLLM_MAX_MODEL_LEN=8192` from the 12 GB
profile.

Each row records:
- accuracy, language match, correct "not found", citations and leaks;
- p50 and p95 at 50 users, and the error rate;
- peak VRAM and the KV cache size;
- ✓ or ✗ for each of the three #19 gates.

If a gate fails, the reason is written under the row as an HTML comment. Open the `.md`
file in a text editor to see it.

## 5. Decide, using the #19 pass rules

| Gate | Passes when |
|---|---|
| **R1 quality** | accuracy ≥ 93.6 %, language ≥ 98 %, correct not found ≥ 93 %, citations ≥ 95 %, 0 leaks |
| **R2 latency** | p95 < 30 s at 50 users, errors ≤ 1 % |
| **R3 fit** | no out-of-memory, KV cache ≥ 48,000 tokens |

| Your rows show | Decision |
|---|---|
| One or more models with ✓ ✓ ✓ | **12 GB is enough.** Take the passing model with the highest accuracy; on a tie, the lower p95. Put its lines in `.env`, and set `CONCURRENCY_CHAT_MAX_INFLIGHT` to the measured sustainable concurrency (2 here: the KV cache holds ~3.6 full 8k sequences and latency doubles by 8 concurrent requests). vLLM's "Maximum concurrency" is the server batch limit, not what this GPU's KV cache can hold. |
| A model passes R1 but fails R2 or R3 | **A 24 GB GPU is needed** for that model. Do not go live on 12 GB with a model that fails R2/R3. |
| No model passes R1 | **A larger model on a 24 GB GPU is needed.** Do not go live. Send `eval/reports/server_models.md` (it holds no secrets). |

Write the decision into GPU_REMEASURE.md #19 ("Recommendation to record"). Then remove the
test stack:

```bash
docker compose -p rag-bench -f docker-compose.prod.yml down -v
```

## 6. Start and check

```bash
docker compose -f docker-compose.prod.yml up -d && make doctor
```

Every line must be `OK`. The `gpu` line shows the driver version and whether it is
compatible. The `egress` line becomes OK after step 9.

## 7. First administrator and first login

```bash
docker compose -f docker-compose.prod.yml exec api python -m app.cli create-user admin --roles super_admin
```

Open `https://rag.example.local`, sign in as `admin` and set a new password. Then:
1. upload 10–20 real documents;
2. ask a question about one of them;
3. open the citation.

## 8. Load test on the real stack: `make load-test` (20 min)

This confirms the step-4 latency end to end, through nginx and TLS, on your documents.

1. Write about 20 questions about the uploaded documents into
   `loadtest/my_questions.jsonl`, one `{"question": "…"}` per line. With the default
   synthetic questions, most answers would be "not found" and the timing would look too
   good.
2. Create the load-test user. Give it the roles of those documents if they are
   restricted.

   ```bash
   docker compose -f docker-compose.prod.yml exec api python -m app.cli create-user loadtest --roles chat_user
   ```

3. Run the test:

   ```bash
   LOADTEST_USERNAME=loadtest LOADTEST_PASSWORD='<the password>' LOADTEST_INSECURE=1 LOADTEST_QUESTIONS=loadtest/my_questions.jsonl make load-test HOST=https://rag.example.local
   ```

| Result | Do this |
|---|---|
| **PASS** (p95 < 30 s, errors ≤ 1 %) | Write p50/p95 into GPU_REMEASURE.md #20, and deactivate `loadtest` (Admin → Users). |
| **FAIL**, and the queue wait is most of the time | The GPU is saturated. Lower `CONCURRENCY_CHAT_MAX_INFLIGHT` only if errors appear; otherwise use the next passing model from step 5, or move to 24 GB (TROUBLESHOOTING #8). |
| **FAIL** with errors | Run `make doctor`, then `docker compose -f docker-compose.prod.yml logs --tail 200 api`, then TROUBLESHOOTING #4 and #6. |

## 9. Close the network

```bash
sudo scripts/firewall_ufw.sh --users 10.20.0.0/16 --admins 10.20.5.0/24
```

Use your own networks. Then run `make doctor`: `egress` must be OK. Finally,
`curl -m 5 https://pypi.org` must fail.

## Afterwards

- Add the nightly backup cron job (INSTALL §8).
- Keep `eval/reports/server_models.md` and the load-test summary with the acceptance
  papers.
