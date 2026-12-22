# Compaction speed and detail retention

## Automatic retrieval

We compared 0.8 ([`a8e2184`](https://github.com/AQVITUM/ZipVCC/commit/a8e21848957362eb8c3f41673bd5a5c27e9f633b)) with 0.9 (`0.9.0-38968e11216a`) in three paired local replays on macOS 27.3.1, arm64, Python 3.15.3. Each replay ran 448 prompts across 29 synthetic threads per version. Counts were identical across runs. Timings show the median of each run’s corresponding percentile.

| Prompt hook metric | 0.8 | 0.9 |
| --- | ---: | ---: |
| Answer in first excerpt | 240/318 | 316/318 |
| Answer in any of up to three excerpts | 276/318 | 317/318 |
| Unanswerable prompts that received excerpts | 85/130 | 4/130 |
| Excerpts without the reference answer | 603/927 | 65/382 |
| Additional excerpts repeating the answer | 48 | 0 |
| Extra context across 448 prompts | 175,185 bytes | 82,854 bytes |
| Estimated extra tokens | 43,916 | 20,808 |
| Median prompt hook | 1.47 ms | 1.68 ms |
| 95th percentile prompt hook | 2.00 ms | 2.36 ms |

Each temporary home used the actual Python hooks, verified ZIP and SQLite index. We simulated an empty automatic reset and confirmed delivery. Each question started from that same state within its thread. The harness asserts that each reference answer is in the archive and absent from the handoff. A hit requires the answer string inside the returned excerpt. A useful related passage can still count as a miss. Timings include transcript checks and counter updates and exclude interpreter startup. Byte counts include the full injected message. Token estimates round up each message at four bytes per token. No model or network was used.

The [408 generated prompts](benchmark_recall.py) cover 17 categories with recurring templates and distractors. Answer recovery rose from 249/288 to 288/288. The [40 handwritten prompts](benchmark_cases.py) mix topics, corrections, languages, ambiguous questions and code. Recovery rose from 27/30 to 29/30. All four 0.9 false positives came from this smaller set. Both versions missed a question about “reversal instructions” when only “rollback checklist” appeared in history.

Both sets informed tuning, including a change after an early 0.9 candidate recovered only 18/30 handwritten answers. Treat these as regression measurements. They cannot establish accuracy on unseen conversations, model answer quality or billing savings.

### Reproduce the comparison

Run from the 0.9 checkout with Python 3.11+ and SQLite FTS5 trigram support. The script runs both checkouts in isolated processes and prints JSON for each group. Use a trusted baseline.

```sh
baseline=$(mktemp -d)
git archive a8e21848957362eb8c3f41673bd5a5c27e9f633b | tar -xf - -C "$baseline"
python3 -B benchmark_recall.py "$baseline"
```

### Larger archive

A separate synthetic thread per version had one goal and 10,000 matched tool calls with 260-byte repetitive outputs, each containing a unique worker ID. The transcript was 4,628,025 bytes before the simulated reset. Median of 11 prompt submissions per query and execution mode, without a model. The successful lookup targeted the 43rd output. Interpreter startup accounted for much of the elapsed time.

| Query | 0.8 in process | 0.9 in process | 0.8 fresh Python | 0.9 fresh Python |
| --- | ---: | ---: | ---: | ---: |
| Matching worker ID | 24.02 ms | 24.37 ms | 143.74 ms | 145.27 ms |
| Absent worker ID | 22.65 ms | 22.67 ms | 141.76 ms | 144.05 ms |

## Compaction speed

### Live Codex sessions · 99% less compaction time

ZipVCC 0.5 averaged **0.33 s** per manual compaction against **35.44 s** for native Codex. We ran each of two synthetic workloads once per method in fresh sessions, with matching prompts and the same compaction schedule. Both pairs used Codex CLI 0.179.0, GPT-6.3 Astra at ultra reasoning effort and the same ZipVCC 0.5 build.

| Workload | Compactions per method | ZipVCC 0.5 total | Native Codex total | Time saved |
| --- | ---: | ---: | ---: | ---: |
| Log lookup, after each of two 333-row logs | 2 | 0.629 s | 16.948 s | 96.3% |
| Python coding, after every second task | 6 | 2.031 s | 266.546 s | 99.2% |
| **Combined** | **8** | **2.660 s** | **283.494 s** | **99.1%** |

Each compaction counts equally. Divide each combined time by eight to get the means. The reduction is `100 × (1 − 2.660 / 283.494) = 99.06%`, rounded to **99%** in the headline.

We used the duration Codex recorded for each manual compaction turn. This includes the native summary request or the ZipVCC hook. ZipVCC delivers its handoff on the next turn. That turn and later archive searches are outside this timing. Six of eight measurements came from one coding session per method, so the result depends heavily on that workload. The [full coding comparison](#how-much-time-did-a-full-coding-session-take) includes delivery and retrieval.

<details>
<summary>Individual compaction times in milliseconds, in run order</summary>

| Workload | ZipVCC 0.5 | Native Codex |
| --- | --- | --- |
| Log lookup | 317 · 312 | 7,403 · 9,545 |
| Python coding | 305 · 320 · 335 · 345 · 359 · 367 | 24,919 · 30,595 · 42,699 · 48,803 · 55,918 · 63,612 |

</details>

### Compact-Bench replay · 595× ratio of medians

In a separate test on 143 matched Compact-Bench E2 histories, ZipVCC 0.6 built a handoff and a searchable ZIP in a median **42.9 ms**. Native Codex generated a text summary in a median **25.543 s**. Dividing the two medians gives `25,543 ms / 42.9 ms ≈ 595×`. The local step finished sooner on all 143 histories.

| Native Codex mode | Matched histories | ZipVCC 0.6 median | Codex median | Ratio of medians |
| --- | ---: | ---: | ---: | ---: |
| Built-in text summary | 143 | 42.9 ms | 25.543 s | 595× |
| Default remote checkpoint | 22 | 37.25 ms | 11.16 s | 300× |

[Download the per-history timings](docs/compaction-times.csv). Each row identifies a history by its zero-based position in the [pinned E2 dataset](https://huggingface.co/datasets/caijanfeng/compact-bench/tree/ff20521e6a2293ba74317efb076f0c338ca5fb6b/e2). Blank remote cells indicate histories outside that subset. Divide the Codex median by the ZipVCC median for the same rows, using milliseconds throughout.

**What the clocks include.** ZipVCC ran in an already loaded Python process. The timer covered reading the prepared transcript, filtering text, writing the ZIP and building the handoff. The Codex timer ran from the compaction request through turn completion, including the model round trip. Both timers excluded setup and the next request. This replay skips ZipVCC hook startup, so the 595× ratio applies only to these two operations. We kept these timings separate from the live average above.

**Why two Codex modes?** The text path exposes a summary for [retention scoring](#compact-bench-e2). The default remote checkpoint is opaque. For that comparison, we timed live remote compaction on 22 histories selected for a recall test and matched them to the same histories in the local replay. We sampled every sixth history starting at index 2 and excluded two without eligible questions. The two rows overlap. The following quiz response alone took a median 4.10 s with the ZipVCC handoff and 2.91 s with the remote checkpoint.

These are local measurements of pre-distribution builds using Codex CLI 0.179.0, GPT-6.3 Astra at low reasoning effort and Python 3.15.3. Service latency and hardware affect the results. The distributed code includes later privacy and installer changes.

### How much time did a full coding session take?

An earlier **ZipVCC 0.5** trial ran the same 12 Python coding tasks in two fresh Codex sessions, one per method. Both passed 36/36 final coding checks and answered 35/35 recall questions correctly.

| Recorded turn time | ZipVCC 0.5 | Native Codex |
| --- | ---: | ---: |
| Six manual compactions | 2.03 s | 266.55 s |
| Twelve coding turns | 309.09 s | 362.50 s |
| Three recall checks | 25.93 s | 23.26 s |
| **Total after warm-up** | **337.06 s** | **652.31 s** |

Total recorded turn time was **48.3% shorter** in this pair. It includes the next requests and directed archive lookups, and excludes setup, two warm-up prompts and offline scoring. Totals use unrounded durations. Both sessions used Codex CLI 0.179.0 and GPT-6.3 Astra at ultra reasoning effort. Coding and tool latency varied too, so one pair cannot establish a typical session speedup.

## Compact-Bench E2

The evaluation used the [public histories](https://huggingface.co/datasets/caijanfeng/compact-bench/tree/ff20521e6a2293ba74317efb076f0c338ca5fb6b/e2), [E2 transcript preparation](https://github.com/cai-jianfeng/compact-bench/blob/9dd9a3f5a91b2de5acdf56cee2fc0a4d16dcefc5/harness/cb_common.py#L220-L250) and [literal match scorer](https://github.com/cai-jianfeng/compact-bench/blob/9dd9a3f5a91b2de5acdf56cee2fc0a4d16dcefc5/harness/e2_score.py) with custom compactor adapters. The scorer averages the fraction of annotated strings appearing verbatim in each summary, giving each session equal weight. No archive retrieval counts.

| Method | Mean retention | Mean summary characters |
| --- | ---: | ---: |
| Codex built-in text compactor | 9.40% | 3,116 |
| ZipVCC 0.5 | 19.59% | 16,468 |
| ZipVCC 0.6 with the index disabled | 19.85% | 17,558 |
| ZipVCC 0.6 | 28.78% | 17,646 |

The matched set contained 143 histories with 9,091 annotations. Codex declined three inputs, excluded from every row. The same source text was used across methods. ZipVCC received the original role boundaries with generic tool returns. Codex received the serialized transcript as one user item. Codex CLI 0.179.0 used its built-in text path with remote compaction disabled, using `gpt-6.3-astra` at low reasoning effort. Its default remote checkpoint is opaque and could not be scored this way.

The index accounted for most of the improvement. The published transcript caps removed many annotated strings before compaction. Only 4,519 of 9,330 annotated values appeared literally in the full 146-session input set. Both ZipVCC builds used the same maximum budget. Average encoded handoff size across all histories increased from 21,161 to 22,991 bytes. ZipVCC 0.6 kept 1,555 of 1,564 sanitized user rows verbatim, including the latest in every session. Seventeen rows were redaction placeholders.

## Limits

The summaries differ in length and structure. Literal matches can be incidental. A higher score does not establish semantic accuracy, spontaneous archive use or successful repository repairs. The benchmark excludes normal continuation costs. This repository includes synthetic tests for the installation and handoff contract. It does not redistribute benchmark conversations, model outputs or an automated live evaluation.

## Repeated compactions and storage

### What survives a reset?

Both 0.6 (`77cd2fd`) and 0.7 (`0.7.0-f826d8f80834`) passed [100 synthetic hook cycles](test_cycles.py) in a growing thread, including a rollback. Each cycle recorded a matching delivery receipt. At the end, lookup returned the first user instruction and an early tool result that was absent from the final handoff. The rolled-back turn and previous developer handoffs were absent from the archive.

We also ran the same [overflow fixtures](test_recall.py) through both versions of the handoff allocator. These examples test literal inclusion in the quoted body before the transport header. They were designed to exercise the selection rules. They cannot establish general recall or model accuracy.

| Fixture | Encoded body budget | 0.6 | 0.7 |
| --- | ---: | ---: | ---: |
| Older user rules, decisions and pending work among 250 later requests | 48,000 bytes | 2/6 | 6/6 |
| Related user, assistant and tool facts among unrelated results | 16,000 bytes | 1/3 | 3/3 |

### What does another compaction cost?

Medians of three fresh temporary homes per version on macOS 27.3.1, arm64, Python 3.15.3. Each transcript started with a goal and 10,000 matched tool calls returning 260 bytes each, with repeated log text and a unique reference. We simulated an empty reset, confirmed delivery, added one matched call and result, and repeated the cycle. Timings cover in-process hooks and lookups without Python startup or a model. The first transcript measured 4,628,170 bytes.

| Operation | 0.6 | 0.7 |
| --- | ---: | ---: |
| First PreCompact | 2,407 ms | 1,417 ms |
| PreCompact after one more result | 2,397 ms | 78 ms |
| SessionStart after that reset | 1.1 ms | 4.9 ms |
| Literal search near the end | 113 ms | 21 ms |
| Literal search with no match | 109 ms | 22 ms |
| Direct row read | 17.7 ms | 20.1 ms |
| Final archive, index and receipt files | 1.74 MB | 2.92 MB |

The index uses more disk space. Verifying the transcript prefix also adds work to direct reads. A separate 0.7 replay interleaved 979,997 additional usage, developer and context records for **1,000,000 transcript rows** (106,687,892 bytes, still 10,000 eligible tool results). Across three runs the median first preparation took 3.09 s, the next took 129 ms and a late search took 71 ms. A million eligible results would be a different workload. The 20-second hook deadline can still be exceeded.

### How much space do 100 compactions use?

One synthetic 0.7 chat per workload, with a short user request, matched tool calls and one recorded handoff per reset. Short results were 260-byte repetitive logs. Longer results contained 4,000 bytes of generated paths, checks and varying numbers. Figures use decimal units and logical file sizes after delivery. The projection multiplies one chat by 10,000. It excludes temporary staging, filesystem overhead, Codex databases, other app data and any later transcript compression.

| Results per reset | ZIP | Index | Codex transcript | 10,000 chats including transcripts |
| --- | ---: | ---: | ---: | ---: |
| 1 short | 0.03 MB | 0.08 MB | 1.02 MB | 11.3 GB |
| 10 short | 0.19 MB | 0.22 MB | 1.50 MB | 19.0 GB |
| 100 short | 1.75 MB | 1.44 MB | 5.67 MB | 88.6 GB |
| 10 longer | 1.14 MB | 1.47 MB | 5.33 MB | 79.5 GB |

Each chat kept one current archive and index. Large tool results, images in the original transcript and multiple agents can change the totals substantially.
