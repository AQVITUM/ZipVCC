# What the retention numbers measure

These results come from a local comparison of the pre-distribution ZipVCC builds. The distributed code adds installer, path handling and cleanup changes. The figures describe the earlier tested builds. They are neither an official leaderboard result nor a prediction of savings.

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
