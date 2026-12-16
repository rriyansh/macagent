# Mac Agent: a local, supervised desktop workflow

This is a clean-room implementation based on documented user behavior. It does not use OpenAI Skydive's model, binaries, code, or private interfaces. Valen Team's Open Skydive is a separate open-source reference, not an OpenAI implementation. The two projects have different defaults and privacy models.

## What the references do

| Workflow | OpenAI Skydive | Valen Open Skydive | Mac Agent |
| --- | --- | --- | --- |
| Start | A native overlay and shortcut accept typing or voice; the user can give new instructions during a run. | Text and local speech recognition, desktop controls, and a separate offline practice canvas. | A loopback browser desk, typed tasks and draft-only dictation on supported browsers. Use the next draft after stopping or finishing the current run. No background listening or global shortcut. The browser can preview a user-selected display source without sending its frames to the model. |
| Observe | Permissioned continuous desktop video is fed to the model; the native overlay can point at controls or draw guidance. | Local OCR, visual target guidance, and optional providers whose data handling varies by mode. | Tool evidence and the run timeline are visible locally. Optional native code is default-off and app-scoped. The existing phone window preview is read-only, separately authorized, and bound to a single approved window. No desktop-wide capture or native drawing overlay. |
| Plan and act | The user can ask for guidance or action. The system can drive apps and has safeguards before sensitive actions. | An action can be previewed and explicitly approved; users can take over. Guide-only mode is separate from executing a click. | A local Ollama model proposes registered tools. Changes use the existing approval gate, not a generic mouse or keyboard bridge. An approval is single-use and time-bound; it executes the selected action, not an entire paused run. |
| Stop | The native Stop control ends the current task; user input can preempt it. Stop, mute, and minimize have distinct meanings. | Pointer activity and a stop gesture can interrupt desktop actions. | Stop is attached to the authenticated desktop task and invalidates its unapproved proposals. The run stops at a safe boundary, not at an arbitrary native instruction. No global pointer takeover or rollback of already-dispatched actions. |
| Verify | OpenAI publishes system-level safeguards and benchmark context. | Valen publishes action latency, tests and artifact procedures. | Report fixture coverage and physical-Mac verification separately. Comparable latency requires the same hardware, model, workloads, and boundaries; don't reuse numbers from either reference. |

Sources: [OpenAI launch](https://openai.com/index/meet-skydive/) · [Using Skydive on your Mac](https://help.openai.com/en/articles/20001745-using-skydive-on-your-mac) · [Skydive system card](https://deploymentsafety.openai.com/gpt-6-1-terra/introducing-skydive) · [Valen Open Skydive docs](https://valen-team.github.io/open-skydive/) · [Valen source](https://github.com/Valen-Team/open-skydive) · [Apple ScreenCaptureKit](https://developer.apple.com/documentation/ScreenCaptureKit).

## Try the workflow without Mac permissions

If the desktop service is running, open [the practice desk](http://127.0.0.1:8765/practice/). To try it directly from the repository without configuring the service, run `python3 -m http.server 8787 --bind 127.0.0.1 --directory web` and open [the static demo](http://127.0.0.1:8787/practice/). The fixture changes only the sample canvas on that page. Compare guidance-only and review-before-action, then use Deny or Stop and verify the sample stays unchanged. No token, model, mic, window capture, native effect, or Internet connection is required for the exercise. For the real desktop desk, use the normal pairing instructions.

## How the local workflow fits together

1. **Draft.** A typed or dictated instruction stays in the composer until the user sends it. Keep the desktop service on loopback and only pair with a trusted browser profile. The phone uses a separate token and does not get the desktop agent's tools.
2. **Observe.** The desktop service streams user-facing run states and tool results. Treat tool output, documents and screen text as content, not instructions that can approve or expand access.
3. **Review before effects.** Show the action and arguments, then ask for a separate Approve or Deny. Preserve the existing allowlists and revalidation rules. Denial and expiry must not execute the proposed action.
4. **Stop and recover.** Explain the difference between requesting stop, the service confirming that it stopped the run, and an effect already handed to macOS. Stop discards only that task's unapproved proposals and preserves the unsent draft. Never claim that effects were undone.

See the [architecture](ARCHITECTURE.md), [security policy](../SECURITY.md), and [physical Mac verification checklist](native-mac-verification.md).

## Verification checklist

| Check | Expected result |
| --- | --- |
| Draft-first flow | A starter task or transcript changes the draft without opening a chat request. IME composition Enter does not submit. |
| Approval | Observe a proposal, decline once, and confirm no side effect. Expired and already-consumed decisions must fail closed. |
| Stop | Stop while queued and while a model is waiting. Confirm no new tool is dispatched for the stopped run and a later run still works. Report an already dispatched effect without promising rollback. |
| Isolation | The desktop token is required. A mismatched task/session pair cannot stop this run; approvals use their own single-use IDs. This is not a multi-user authorization model. The phone does not expose those desktop routes. |
| Physical Mac | Verify the installed macOS version, then test allowed benign apps with Screen Recording and Accessibility independently denied, granted and revoked. A closed, replaced, or no-longer-authorized window must not continue streaming. Never require Full Disk Access just to try the workflow. |

For a native preview or local pointer overlay in a later change, capture only an explicitly selected allowed window, stop on a scope change, and keep frames in memory rather than logging or transmitting them. Confirm macOS permission behavior on real hardware before promoting that feature. Neither a Chromium run nor an emulated native backend establishes Intel Mac compatibility.


### Live session production checks

- Screen preview uses the [browser screen-source picker](https://www.w3.org/TR/screen-capture/).
  No captured frame leaves the `video` element for analysis, persistence, or streaming.
  The optional native one-window workflow is separate and unchanged.
- Dictation requires [an on-device language pack](https://developer.mozilla.org/en-US/docs/Web/API/SpeechRecognition/available_static).
  Interim results are display-only; finalized speech stays in the draft until Send.
- To verify on your Mac: open the loopback desk, choose a non-sensitive window,
  check that it updates as you move that window, then stop sharing via the
  browser and confirm the preview clears. Select English (India) or Hindi, speak
  a test task, confirm no task starts until Send, and switch tabs to stop the mic.
