# Contributing to ZipVCC

The current integration targets local Codex sessions. Keep changes small, add a synthetic regression test, and explain any change to the context budget, retained content, file permissions or cleanup behavior. Leave real conversations and generated archives out of commits, issues and test fixtures.

Run the unit tests from the project root using Python 3.11 or newer.

```sh
python3 -B -m unittest discover -v
```

For hook, installer or transcript changes, also run the disposable Codex check.

```sh
python3 -B verify.py --preflight
```

The check requires a compatible `codex` on PATH and permission to bind a loopback socket. Record the OS, Python and Codex versions. Use synthetic data when investigating failures. For performance claims, report the exact inputs, compaction method, model, number of sessions and whether retrieval was available.

## Before publishing

Review the files, branch and tag history, author and committer addresses, Actions logs and artifacts. Check repository permissions, branch protections and private vulnerability reporting. GitHub can retain old commit views after a history rewrite. See [GitHub's guidance on sensitive data](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository).

Run these checks in a fresh clone with Gitleaks and zizmor installed. They require no access to your Codex home. Keep reports out of Git.

```sh
(umask 077 && gitleaks git --redact=100 --log-opts="--all --full-history" .)
(umask 077 && gitleaks dir --redact=100 .)
zizmor --offline --persona auditor .github/workflows/test.yml
```

Keep the demo self-contained. Its Content Security Policy pins the exact inline script and style. If you edit either block, review the changed content and update its SHA-256 digest in the meta tag. Open the demo locally and test the search and recovery steps.

## Updating the upstream projector

The adapter uses internal functions from [hermes-vcc-engine](https://github.com/danbiocchi/hermes-vcc-engine/tree/7a578c4bdbdf3543a55bed14d5edd279114e2581). Its unmodified files are mapped below.

| Upstream | ZipVCC |
| --- | --- |
| `vcc/projector.py` | `vendor/projector.py` |
| `vcc/NOTICE` | `vendor/NOTICE` |
| `LICENSE` | `vendor/LICENSE` |

Compare against the upstream commit, review its license and notices, and update the pin in `configure.py` together with the version, attribution and tests. Mark any local modifications to upstream files prominently. Confirm that an earlier installed version can still be removed and previously delivered handoffs are recognized on resume.

Contributions are made under [Apache License 2.0](LICENSE). Only submit work you have permission to contribute.
