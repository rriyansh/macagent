# Changelog

## Unreleased

### Desktop and security

- Bound agent runs by turns, tool proposals, token budget, and elapsed time.
  Escape tool observations as untrusted data and require single-use approval
  for state changes.
- Use one queue permit per command, skip cancelled queued requests, and
  distinguish failed, pending-approval, and completed command outcomes.
- Enforce resolved workspace boundaries, stop deletion when backup fails,
  and recheck that the delete target is the object reviewed for approval.
- Add desktop MCP multi-server routing with exact tool filters, loopback
  HTTP session binding, and a separate opt-in read-only macOS app provider.

### Phone and native preview

- Resume a paused Health stream when the same paired tab becomes visible again.

- Match all app search words across the display name and bundle ID, ignoring case and accents.

- Ship a monochrome UI and the Mac Agent name. Add an app catalog with
  native icons, quick actions, and optional owner-approved clipboard,
  Shortcuts, health updates, and app-event relay.
- Add default-off native Accessibility tools and single-window preview.
  Expose a read-only native catalog without widening either app allowlist.
  Bind a stream to its local approval and release the preview slot on
  transport failure. Native mutations require writable audit storage.
- Linux fixture tests cover policy and streaming. Real Apple Accessibility,
  ScreenCaptureKit, iPhone and Tailscale verification are still pending.

### Documentation

- Replace the architecture illustration with a monochrome animated loop and
  a static alternative. Refresh setup, deployment, security, and
  verification docs to match the shipped code.
- Document private security-reporting targets. Run CodeQL weekly and include
  GitHub Actions in its analysis matrix.
