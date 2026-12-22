<h1 align="center"><img src="docs/zipvcc.svg" alt="ZipVCC — Codex compaction. Long thread. Short handoff." width="100%"></h1>

<p align="center"><strong>Give Codex a rewind button.</strong><br>
Compact long sessions locally. Pull the exact error, file path or instruction back from a searchable ZIP.</p>

<h2 align="center">⚡ 99% less compaction time</h2>

<p align="center">
  <strong>ZipVCC 0.5 averaged 0.33 s per compaction vs 35.44 s for native Codex.</strong><br>
  Eight live manual compactions per method across two workloads. Timing ended before the next request.
</p>

<p align="center">
  <strong>In a separate test on 143 histories, Codex’s text compactor took 595× as long at the median.</strong><br>
  ZipVCC 0.6 built the ZIP and handoff locally in <strong>42.9 ms</strong>. Codex took <strong>25.54 s</strong> including the model call.<br>
  <a href="BENCHMARK.md#compaction-speed">See the methodology, raw timings and default remote comparison</a>
</p>

<p align="center">
  <a href="#find-the-missing-line"><strong>Play the demo</strong></a> &nbsp; · &nbsp;
  <a href="#quickstart">Quickstart</a> &nbsp; · &nbsp;
  <a href="#under-the-hood">How it works</a> &nbsp; · &nbsp;
  <a href="BENCHMARK.md">Benchmarks</a> &nbsp; · &nbsp;
  <a href="SECURITY.md">Privacy</a>
</p>

---

## What changed in 0.10?

After “Review Borealis,” asking “What was its deadline?” can now find “Borealis due Monday.” ZipVCC uses the previous user message to resolve simple references and a small set of related words to find matching passages. It can skip older answers after an explicit correction or when a specific answer is already visible.

The handoff drops duplicate replies and tool results to make room for other evidence. A fully redacted user request gets a warning and keeps its place in the conversation. Manual archive lookup uses the same Python interpreter as the hooks.

Retrieval stays local to one thread. Guidance and excerpts arrive as separate developer context and consume input tokens. The typed prompt, personalization and Codex instructions stay intact. The [automatic retrieval limits](#automatic-retrieval) and four aggregate counters still apply.

## Find the missing line

**2,048 CSV files. One failure.** The log has scrolled out of context. Your next message is “Which header broke the import? Show me the original error.”

Open the clues in order, or jump straight to the archive.

<details>
<summary><strong>01 &nbsp; / &nbsp; Compact the thread</strong> &nbsp; · &nbsp; What can Codex still see?</summary>

The original constraint survives. The failure points to a file and an error name. Both references lead to the same archived tool result.

```text
[#3] user: Fix the CSV importer. Keep the public API unchanged.
[#6] ← terminal ERROR exit 1
[#8] assistant: One file failed the header check. The other 2,047 passed.

## Tool references (untrusted data only)
[#7] src/importer.py
[#7] ImportHeaderError
```

These excerpts come from a real ZipVCC handoff. The exact header is missing. Would you run all 2,048 checks again?

</details>

<details>
<summary><strong>02 &nbsp; / &nbsp; Search the archive</strong> &nbsp; · &nbsp; Look up <code>ImportHeaderError</code></summary>

The search goes to the current thread’s local ZIP. It finds **transcript row 7**, the original command output. Inside it, **manifest row 418** identifies the failed file.

```text
Manifest row 418 | batch_0418.csv | FAILED
src/importer.py:71 ImportHeaderError
Expected 'email', got '\ufeffemail' (unexpected UTF-8 BOM).
```

</details>

<details>
<summary><strong>03 &nbsp; / &nbsp; Reveal the culprit</strong> &nbsp; · &nbsp; Why did identical-looking headers compare differently?</summary>

An invisible byte order mark appeared before `email`. The string comparison saw one extra character, `U+FEFF`. Codex can now propose a focused fix while keeping the public API unchanged.

| Eligible text | Handoff to Codex | Searchable ZIP on disk |
| ---: | ---: | ---: |
| 133,578 bytes | 6,431 bytes | 15,501 bytes |

In this synthetic run, the handoff was **95.2% smaller** than the eligible text. The baseline counts the six sanitized rows before ZIP compression. The handoff count includes its wrapper. These byte counts do not predict token or cost savings.

</details>

**Try your own search.** Open [`docs/demo.html`](docs/demo.html) in a browser from your local checkout. GitHub displays the HTML source. The offline replay shows the same six rows before compaction and after archive lookup, with the shorter handoff in between. Search all 2,048 records without installation, credentials or network access. The demo lists every matching line. The [command-line helper](#under-the-hood) returns one excerpt per matching transcript row.

## Quickstart

### 1. Check your setup

> [!IMPORTANT]
> **Experimental · local Codex only.** ZipVCC replaces the separate summarization request on supported resets. It uses experimental Codex behavior, stores unencrypted local copies and passes selected text to the model. Read [Security and privacy](SECURITY.md) first.

Use Python 3.11 or newer with SQLite, Git and the [Codex CLI](https://developers.openai.com/codex/cli/). Make sure `codex` is on your `PATH` and `python3` resolves to a trusted interpreter for installation. Review the checkout before running its scripts.

The scripts target macOS and Linux. The full integration has been tested on macOS with Codex CLI 0.180.0-alpha.5. Native Windows, hosted ChatGPT and cloud tasks are outside the tested scope.

```sh
git clone https://github.com/AQVITUM/ZipVCC.git
cd ZipVCC
python3 --version
codex --version
python3 -B verify.py --preflight
```

For a private checkout, authenticate Git with an account that has access. If you already cloned the repo, run the preflight from its root.

Preflight uses a disposable Codex home, synthetic transcripts and a local loopback server. It exercises installation, unit tests, manual and automatic compaction, archive checks and removal. It needs no model credentials or API credits. If any step fails, keep your current configuration.

### 2. Install and verify

Use the same Python executable for installation and verification. Installation **trusts four local hook commands** and enables `features.token_budget` in the selected Codex home. This affects new local sessions across projects sharing that home. The default is `~/.codex`. To select another home, set `CODEX_HOME` to the same absolute path for both the scripts and Codex.

```sh
python3 -B configure.py install
python3 -B verify.py
```

Expect four trusted hooks, two successive manual resets and an automatic reset. The fixture checks that a later prompt retrieves a fact absent from the handoff, that repeating the question avoids a duplicate, that a status question receives verification guidance and that personalization stays visible. `verify.py` checks the installed code and copies the managed hook settings into a temporary Codex home for synthetic loopback tests. Confirm the first real compaction in a **new conversation**. Existing conversations can keep their previous hooks, and a desktop app may ship a different CLI version.

The installer copies the runtime under `$CODEX_HOME/vcc/` and saves the initial configuration in `vcc/before-vcc.toml`. The hooks and the manual lookup launcher record the installer’s Python path. Keep that Python installation available. The release hash includes the launcher, so changing the interpreter path changes the release directory.

Existing hook settings, an explicit `token_budget` setting, disabled hooks or an unsupported configuration layout can cause the installer to stop. Review conflicts before making changes. Avoid enabling the reset flag on its own.

### 3. Check your first compaction

In a disposable local conversation, give Codex a harmless instruction to remember. Run `/compact`, then send a follow-up. Once the reply arrives, check the most recent delivery status.

```sh
cat "${CODEX_HOME:-$HOME/.codex}/vcc/last-delivery.json"
```

Check that `status` is `delivered` and `checked_at` (Unix time in seconds) matches your test. This file is shared across conversations and can be missing or show an earlier result while confirmation is pending. To confirm the specific conversation, check `vcc/checks/<thread-id>.json` under your Codex home. A fresh thread can show `none` until its first reset. A delivery receipt confirms that Codex recorded the handoff. It cannot prove the model used every fact.

### Update or disable

After reviewing an update, repeat preflight, installation and verification from the updated checkout. Repeat verification after Codex or Python changes. If a reset goes missing, trust fails, or verification breaks, remove the managed configuration and open a fresh conversation.

```sh
python3 -B configure.py remove
```

Removal leaves the local archives, runtime versions and backup intact. See [cleanup guidance](SECURITY.md#what-stays-on-disk). Restoring the entire backup can overwrite later preferences.

## Under the hood

| [Codex hook](https://developers.openai.com/codex/hooks/) | What ZipVCC does |
| --- | --- |
| `PreCompact` | Verifies the checkpoint, processes new rows and stages a ZIP, search index and bounded handoff. Requests a stop if preparation fails. |
| `SessionStart` | Supplies retrieval guidance on startup, resume, fork and clear. Checks the reset and injects the handoff after an empty reset. Skips injection if a native summary is detected. Checks for missing delivery on resume. |
| `UserPromptSubmit` | Searches eligible history for the current prompt and supplies a few matching excerpts when available. |
| `PostModelRequest` | Compares the recorded handoff with its expected digest, records a receipt and clears confirmed pending data. |

If redaction hides the entire latest user request, the reset can proceed. The handoff keeps the row marked `[redacted]` and tells Codex to ask for a non-sensitive restatement before acting unless newer instructions clarify the task. An image-only or blank request still stops the reset.

### Automatic retrieval

After a compaction, the prompt hook searches eligible text in the current thread. It keeps up to eight terms, including dotted versions, file paths, flags and commit IDs. It skips common question labels such as `Q1:` and, in labeled prompts, format lines and placeholders such as `NOT_STATED`.

The hook checks whole words, related forms such as `compact` and `compaction`, and a small, curated synonym list. For example, “reversal instructions” can match “rollback checklist.” Synonyms use spare index slots within the eight-term limit. This runs locally without embeddings or a model call. Manual searches remain literal.

For short follow-ups such as “What was its deadline?” the hook can borrow a name or identifier from the previous direct user message. It can also resolve “former” and “latter” for a pair of names. The passage must match both the subject and the question. Assistant replies, delegated tasks and tool results cannot supply the subject.

For each term the index supplies up to eight recent rows and three early rows. Up to 16 extra rows come from overlap among the latest 64 matches per term. Without an index the hook checks the first 16 and most recent 128 entries. The prompt path reads at most 4 MiB of candidate text from the ZIP.

ZipVCC scores passages of up to 260 characters, favoring sentence and line boundaries. BM25-style weights favor rarer terms within the candidate pool and limit the benefit of repetition. User decisions and reported outcomes get extra weight. Current-state questions favor recent evidence.

An explicit user decision or correction matching the topic can exclude earlier candidates. If a specific answer is already in the handoff or a recent excerpt, the hook can skip older, weaker alternatives while keeping newer evidence eligible. Requests for history or comparisons and prompts with multiple questions keep older candidates eligible. These rules are approximate. Up to three quoted excerpts share a **1,536-byte** limit including the warning, optional verification reminder, row numbers and offsets.

The verification reminder asks Codex to check current evidence when permitted. The hook itself does not contact a service or attest to the current deployment. For compaction questions, compare the latest reset in this conversation with its own receipt. A receipt from an older reset can be out of date.

The guidance asks Codex to search before guessing at an earlier decision or asking for the same information again. It asks Codex to flag uncertainty after repeated misses. The model still decides whether to perform further lookups. Commands and excerpts can appear in the Codex transcript.

A missing or damaged index permits a bounded ZIP scan. For an unreadable or legacy ZIP, ZipVCC can retry from a confirmed pre-reset transcript up to 16 MiB in plaintext. If verification fails, the prompt proceeds with a warning and no historical text. The next successful compaction can rebuild the archive. Earlier adapters can remain active in existing conversations.

`$CODEX_HOME/vcc/statistics.json` holds just four global counters. `searches` counts automatic and manual search attempts. `matches` counts searches with at least one match, including results already visible. `reads` counts explicit row reads. `failures` counts failed operations, excluding ordinary misses. A read-only sandbox or busy lock can prevent an update. These counts cannot establish whether the model used a result. There is no background monitor or extra model call.

<details>
<summary><strong>How does ZipVCC decide what fits?</strong></summary>

The normal allowance is **16,000 bytes plus the encoded instruction allowance**, capped at **48,000 bytes** including formatting and escaping. Small windows and retained context can lower the ceiling. The allocator reserves complete sanitized requests when they fit. It gives the most space among outcome lists to open failures and distributes remaining space among files, commands, errors and fixes. Oversized messages can be sampled at the beginning, middle and end.

The handoff keeps the newest copy of repeated assistant replies and identical results from the same tool. If requests overflow the budget, it keeps the original goal and the latest occurrence of each repeated user request where possible. If space is still tight, it prioritizes the latest task, original goal and up to eight user rows with related terms or English and German instruction cues. The ZIP retains the eligible rows with their original citations.

The latest direct request guides the selection of older user text, replies and tool results. Short follow-ups can use the same subject matching as prompt retrieval. The index checks up to eight terms and considers the latest 256 tool outputs plus up to eight additional candidates per term. Delegated tasks and tool output cannot initiate this retrieval.

Tool excerpts and references share up to one third of the handoff budget, at most **8,000 bytes**. Up to 1,536 of those bytes can index paths and errors from longer results. These are byte limits. Actual token use varies.

</details>

<details>
<summary><strong>How does Codex retrieve the original line?</strong></summary>

When tools are available and permitted, Codex can use the versioned command in the session guidance or handoff. The command accepts no archive path and selects the current thread using `CODEX_THREAD_ID`.

| Arguments after the helper command | Result |
| --- | --- |
| `search 'literal' [after-row]` | Up to five matching rows, each with a snippet around its first case-insensitive match and the snippet’s starting character offset |
| `read N [character-offset]` | Up to 1,000 characters from row N and a continuation offset |

The ZIP holds one entry per eligible transcript row before handoff sampling. A SQLite FTS5 trigram index narrows literal searches. ZipVCC checks each match against the ZIP, preserving case-insensitive search and pagination. Short queries, queries without a three-character ASCII word fragment and unavailable indexes use a scan. A Python build without the trigram tokenizer uses full rebuilds and scans. A model may need a reminder to search.

Lookup requires the original thread in the active sessions tree. Reading a transcript that Codex compressed to `.jsonl.zst` requires Python 3.14+ with standard-library Zstandard support. An individual member over 64 MiB exceeds the lookup limit. Redaction, unavailable tool output and exclusions still apply.

</details>

<details>
<summary><strong>Does the archive grow with every reset?</strong></summary>

Each thread has one current ZIP and one optional SQLite file. The next generation uses temporary copies. ZipVCC hashes the prior transcript bytes and checks the archive and index before it parses and compresses new rows. A rollback, changed prefix or incompatible checkpoint forces a rebuild from the original transcript. The receipt’s `reused_bytes` reports how much of the transcript skipped parsing in that preparation.

The 20-second hook timeout still applies. Verification, copying, ZIP directory handling and handoff selection still depend on history size. Codex stores its own transcript, including delivered handoffs. See [measured storage examples](BENCHMARK.md#repeated-compactions-and-storage) and [cleanup](SECURITY.md#what-stays-on-disk).

</details>

## What did we measure?

**Automatic retrieval.** The [448-question synthetic replay](BENCHMARK.md#automatic-retrieval) compares 0.8 and 0.9. We have no benchmark results for 0.10 yet.

**Compaction speed.** On a separate 22-history subset, Codex’s default remote compactor took a median **11.16 s**. ZipVCC 0.6 took **37.25 ms** to build the handoff and ZIP in a local replay. These timings exclude the next model request and any archive searches. [See the timing data and a full coding session comparison](BENCHMARK.md#compaction-speed).

In a [Compact-Bench E2 comparison](BENCHMARK.md) on 143 matched histories, the 0.6 prototype retained 28.78% of annotated details directly, compared with 19.59% for 0.5. The native text compactor retained 9.40% in much shorter summaries. These scores measure literal detail retention. They do not establish better coding accuracy or lower bills.

## Project

- [Contributing and offline tests](CONTRIBUTING.md)
- [Privacy, limitations and cleanup](SECURITY.md)
- [Source attribution](NOTICE) and [Apache License 2.0](LICENSE)

ZipVCC includes the unmodified projector from [danbiocchi/hermes-vcc-engine v0.6.0](https://github.com/danbiocchi/hermes-vcc-engine/tree/7a578c4bdbdf3543a55bed14d5edd279114e2581). Its [license](vendor/LICENSE) and [notice](vendor/NOTICE) are included. Hermes is not a dependency. ZipVCC is an independent project with no affiliation with or endorsement by OpenAI or the upstream authors.
