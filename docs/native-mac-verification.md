# Native Mac verification checklist

**Unverified on real Mac.** Linux CI uses injected fixtures to check the
backend interface, authorization, audit redaction and SSE. It does not
confirm that Apple framework calls or Tailscale work on a physical device.

## Enable locally

1. Use macOS 14 or later and your existing Python 3.12 environment:

   ```sh
   .venv/bin/python -m pip install pyobjc-framework-ApplicationServices pyobjc-framework-Cocoa pyobjc-framework-Quartz pyobjc-framework-ScreenCaptureKit
   ```

2. In **System Settings → Privacy & Security**, grant Accessibility and
   Screen & System Audio Recording only to the launcher that will run
   MacAgent, then restart it. Do not grant Full Disk Access for F24.
3. Configure the local, gitignored `.env`:

   ```dotenv
   NATIVE_ENABLED=true
   NATIVE_BACKEND=auto
   NATIVE_APPS_ALLOW=com.apple.finder,com.apple.TextEdit
   NATIVE_TAILSCALE_ORIGIN=https://<your-existing-serve-host>.ts.net:8443
   NATIVE_TAILSCALE_USER=<your-Tailscale-login>
   ```

   Use the **exact** HTTPS origin from your existing private Tailscale Serve
   URL, including any non-default port. The phone's existing `PHONE_APPS`
   must also include the exact bundle you want to preview. Do not replace
   the phone pairing token. Do not use Funnel, a public relay, a new port,
   or a token in the URL. Restart the desktop and phone launchers. Keep
   the desktop API on loopback.

## Verify desktop actions first

- Open a non-sensitive Finder window. In **desktop** chat, ask for a native
  Finder snapshot. Confirm roles and opaque refs are returned without field
  values, document text, or arbitrary labels. Counts vary by window.
- Ask to open Finder's View menu using the native ref; reject first and
  confirm it does not open. Repeat and approve exactly that action. Reusing
  a consumed or stale ref must fail.
- In a throwaway TextEdit document, put the caret in the text area, request
  a native snapshot and then ask to insert `hello`. Approve on the desktop
  and switch back to that TextEdit document within five seconds. Existing content
  must not be replaced, and no phone-generated keys should be accepted.
  If macOS refuses the AX selection update, record the failure; do not
  enable keystroke injection as a workaround.

## Verify phone view and fail-closed behavior

1. Open exactly one small, non-sensitive Finder window. On the Mac terminal:

   ```sh
   .venv/bin/python -m app.native.share Finder
   ```

   The command displays the selected window ID and requires typing
   `SHARE` locally. Bring Finder to the foreground. From the paired
   iPhone on your private tailnet, open **Live App View → Finder → Start
   preview**. Expect two JPEG frames after changing the view on the Mac.
2. Confirm no other window or the full desktop appears. Switch to another
   app, close the selected window, or open an additional Finder window.
   Confirm capture pauses/stops, the image clears, and reopening requires a
   new local approval. Secure or unreadable AX trees must not send frames.
   No Safari login or phone typing is supported.
3. Confirm `.venv/bin/python -m app.native.share stop` revokes the local
   lease. Leases expire after 45 seconds; one stream can run at most
   35 seconds. Without Tailscale Serve identity, the API returns 403.
   Without a local lease, it returns 409; with the flag off, it returns 503
   to already-paired callers.
4. In the private audit JSONL, verify `backend`, `app`, `run_id` and salted
   `args_hash` / `ref_hash` for local tool executions, never typed content,
   pixels, or credential values. Do not post raw screenshots or auth tokens
   as evidence.

If any real-Mac test fails, keep `NATIVE_ENABLED=false`.

Optional catalog check: the paired private companion exposes read-only
`GET /api/native/apps` and `POST /api/native/apps/refresh`. They reuse the
bounded Mac app catalog and its existing in-memory refresh window. The
response omits local paths. `native_eligible` only marks the intersection
of the two existing allowlists; it does not grant access or approve a
window. Spotlight hits outside the trusted app roots are not included.
