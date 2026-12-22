# Compaction speed and detail retention

## Compaction speed

ZipVCC 0.6 built a handoff and a searchable ZIP in a median **42.9 ms** across 143 Compact-Bench E2 histories. Native Codex took **25.54 s** to generate a text summary. The local step finished sooner on all 143 histories.

| Native Codex mode | Matched histories | ZipVCC 0.6 median | Codex median | Ratio of medians |
| --- | ---: | ---: | ---: | ---: |
| Built-in text summary | 143 | 42.9 ms | 25.543 s | 595× |
| Default remote checkpoint | 22 | 37.25 ms | 11.16 s | 300× |

[Download the per-history timings](docs/compaction-times.csv). Each row identifies a history by its zero-based position in the [pinned E2 dataset](https://huggingface.co/datasets/caijanfeng/compact-bench/tree/ff20521e6a2293ba74317efb076f0c338ca5fb6b/e2). Blank remote cells indicate histories outside that subset. Divide the Codex median by the ZipVCC median for the same rows, using milliseconds throughout.

**What the clocks include.** ZipVCC ran in an already loaded Python process. The timer covered reading the prepared transcript, filtering text, writing the ZIP and building the handoff. The Codex timer ran from the compaction request through turn completion, including the model round trip. Both timers excluded setup and the next request. The ratios describe these two operations. Hook startup, handoff delivery and later archive searches also take time in a live session.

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
