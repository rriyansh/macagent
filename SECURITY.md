# Security policy: Mac Agent

## Supported versions

The current `main` branch receives security fixes. Historical tags and forks are not maintained under this policy.

## Reporting a vulnerability

Use [GitHub's private vulnerability reporting form](https://github.com/rriyansh/skydive-macagent/security/advisories/new) if it is available. If it is unavailable, [email the maintainer privately](mailto:riyanshs@proton.me) with the repository name in the subject. Do not disclose the vulnerability in a public issue, pull request, or discussion.

Include the affected version or commit, expected and observed behavior, impact, and the minimum sanitized information needed to investigate. Never include credentials, personal records, or proprietary data. Please coordinate publication with the maintainer so a fix can be prepared first.

## Response targets

We aim to acknowledge a private report within 72 hours. For confirmed, actionable issues, the target is a mitigation or fix within 30 days. If a fix requires more time, we will share the status and any immediate mitigation through the private report. Please coordinate public disclosure with the maintainer.

## Deployment checklist

- Bind both services to loopback. Never expose the desktop API through
  Tailscale Serve, a public tunnel, router forwarding, or a shared reverse
  proxy. If using remote phone access, serve only the phone port through
  private Tailscale Serve and restrict it to the intended identities.
- Generate separate random `APP_TOKEN` and `PHONE_TOKEN` values in the
  gitignored `.env`. Keep that file private and never attach it to public
  issues or screenshots. The desktop browser stores its token locally;
  the phone does not store its token in browser storage or in the URL.
- Use a dedicated workspace, protect both the workspace and private audit
  directory, and configure only the data, apps and integrations you intend
  to use. A catalog entry is not permission to control the app.
- Keep clipboard transfers, MCP and native capture disabled unless needed.
  Keep native capture off until the
  [real-Mac verification checklist](docs/native-mac-verification.md) passes.
  Review a single non-sensitive window on the Mac before sharing.
- When testing a suspected issue, use synthetic data, temporary
  directories, and non-production tokens. Report details privately
  and do not include captured window contents.

## What the guardrails do and do not cover

- **Approval and audit:** State-changing desktop tools require a single-use,
  expiring approval. The current audit JSONL stores metadata and salted hashes;
  it does not store raw tool arguments, frame bytes or clipboard contents.
  Native tool mutations check that the audit is writable before acting.
  The log is bounded; monitor its availability instead of assuming it
  rotates. Historical logs and macOS's own logs may have different behavior.
- **Native preview:** It is not remote desktop. Preview stops on an expired,
  changed, or superseded window approval and refuses known secure or
  unreadable Accessibility trees. These checks are not a general-purpose
  secret detector. Never approve a window containing credentials or
  personal records. Phone input and sign-in relay are not implemented.
- **Model and connector trust:** Hostile content can appear inside web pages,
  files, MCP responses, or model output. Untrusted-data wrapping and
  interactive approval reduce risk but do not establish isolation from
  hostile local software. Opting into NVIDIA sends the phone conversation
  to that provider. Only configure MCP servers you trust.
- **Verification:** Linux CI exercises policy, call accounting, mock-native
  paths, and CodeQL. It does not certify Apple permissions, actual capture
  behavior, external servers, or the user's Tailscale configuration.
