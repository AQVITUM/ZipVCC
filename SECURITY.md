# Security and privacy

ZipVCC runs local Python commands with your permissions. Use a trusted checkout, interpreter and Codex CLI. The installer asks Codex to compute the hook hashes, records trust for those commands in your user configuration and checks the result. A trusted command still depends on the files on disk. Review changes before upgrading.

Keep your Codex home in a private location outside shared repositories and synced folders. The hooks apply across projects that use this home. For sensitive work, use a separate Codex home without ZipVCC. Avoid sharing the same home between OS accounts.

## What leaves your machine

The compactor has no model or network client. Its handoff becomes part of a normal Codex request to your configured provider. It can include user and assistant messages, delegated tasks, paths, commands, exit codes, error names and excerpts from text tools returned to the model. Failed commands can also contribute error names from the first 8,192 characters of filtered command output, even when the model did not see the complete output. Internal messages, reasoning events, images and patch bodies from file-change events are excluded. The same information could still appear in ordinary messages or tool output.

The lookup hint uses shell variables for the home directory and a version identifier. The launcher runs under `/bin/sh` and stores the installer’s Python path locally. That path contributes to the release hash. The hint omits the path, though ordinary commands, paths and logs can still contain usernames. Use a trusted interpreter and make sure the shell sees the same `CODEX_HOME` as Codex. Searches run locally, but the query, command and returned text can enter Codex logs and later model requests. Avoid searching for credentials.

At prompt submission, ZipVCC processes the prompt locally and may attach up to 1,536 bytes of extra context to the normal request. That limit includes optional guidance to verify current status. The guidance is fixed text and grants no permissions. Related words and a subject from the previous direct user message can resurface older constraints, replies and tool excerpts. Matching can miss a correction or select stale information. A handoff is labeled as untrusted history and quoted in a developer message. A malicious instruction can still appear in a tool result. Check consequential actions against the current request and your permissions.

If the latest direct request is fully redacted, the handoff marks its row and warns Codex against inferring the task from prior messages. The archive retains the sanitized placeholders. Never include credentials in a restatement.

The verification fixture uses synthetic messages and a loopback model provider. It starts the installed Codex CLI. It does not enforce a network sandbox or validate the policies of every workspace or provider.

## What stays on disk

ZipVCC uses `$CODEX_HOME/vcc/`, normally `~/.codex/vcc/`. These files are **unencrypted**.

| Path | Contents |
| --- | --- |
| `archives/<thread>.zip` | Eligible sanitized rows, relative transcript path, byte offset and checksums for the transcript prefix and index |
| `archives/<thread>.sqlite` | Search terms derived from sanitized rows, tool names, compressed sanitized projection state and hashes of pending call IDs |
| `pending/` | Temporary archive and index copies and JSON handoffs awaiting delivery |
| `checks/`, `last-delivery.json` | Status, timestamps and verification metadata |
| `statistics.json` | Four local integer counters across all threads. No query, result, ID, timestamp or per-chat monitoring log |
| `before-vcc.toml` | Initial configuration backup, which can include credentials |
| `0.10.0-*/` and older releases | Installed code, license notices and, from 0.10, the lookup launcher |

New ZipVCC directories use mode `0700` and files use `0600`. The hooks refuse shared or symlinked data directories. Redaction is best effort. A command, path, prompt or tool output can still contain secrets. A person or process with the same OS account can read these files. The thread ID check prevents ordinary cross-thread lookup errors and does not provide OS-level isolation.

After an empty reset, ZipVCC promotes the staged ZIP and index before confirming delivery. A matching clear event removes that thread's archive, index and pending data. A detected rollback invalidates stale history. On startup, resume, fork and clear, ZipVCC inventories active transcript filenames. It removes matched ZIPs, indexes, paired pending data and per-thread delivery receipts for archived or deleted chats, including receipts without a ZIP. Cleanup waits if the inventory is incomplete. Compressed transcripts under active sessions remain active. The global delivery health signal, aggregate counters and configuration backup remain. ZipVCC leaves Codex’s original transcripts and databases alone. There is no background expiration or disk quota. Interrupted sessions can leave copies behind.

Treat the SQLite file as sensitive even though its search table omits full text. It can reveal content and includes a checkpoint with sanitized conversation and command records. Its checksum binds it to a ZIP generation. If the index is missing or damaged, lookup can scan the ZIP and the next compaction can rebuild from the transcript. A 0.6 archive lacks the prefix and index checksums until its first rebuild.

Removing the hooks stops automatic cleanup. Run `python3 -B configure.py remove`, close sessions using the old configuration and check that no remaining configuration refers to the versioned directory. Inspect the files above and delete only the ZipVCC files you no longer need. Keep any necessary configuration backup in a safe place. Original Codex transcripts, including handoffs and lookup results, have their own lifecycle.

If removal stops because the markers changed, save a private copy of your current `config.toml` before editing. Review the block between `# >>> codex-vcc` and `# <<< codex-vcc`. Remove the managed hooks, their trust entries and the tagged `token_budget = true # codex-vcc` line together. Preserve unrelated edits. Restoring `before-vcc.toml` wholesale can erase newer settings.

## Reporting problems

Do not post transcripts, ZIP files, configuration, tokens or private paths. For sensitive reports use GitHub's private vulnerability reporting option if enabled, or contact the maintainer privately. Include the versions, operating system and a minimal synthetic example. For a missing handoff, disable ZipVCC and start a fresh conversation before relying on native compaction again.
