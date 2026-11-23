# Phone line

A caller dials a phone number and talks to the same voice agent as the browser page. The gateway lives in
`src/voxcare/telephony/`; it is a second client of the voice session, not a second agent: every call runs the
`/ws/sessions` protocol (`docs/VOICE_PROTOCOL.md`) in-process, through the same `VoiceConnection` code the browser
uses, so turn control, language detection, policy answers and the trace behave identically.

```
caller ── PSTN ── Twilio ──(wss, 8 kHz μ-law)──► /telephony/twilio/media ──► CallBridge ──► VoiceConnection
                     ▲                                                          │  (16 kHz PCM16, server-side VAD)
                     └──── POST /telephony/twilio/voice ◄── "a call is ringing"  ▼
                           answers <Connect><Stream>                       session boundary, planner, TTS
```

## Pointing a number at VoxCare (Twilio)

1. Make the app reachable over HTTPS from the internet: the production compose stack behind its reverse proxy, or a
   tunnel to a local run (`ngrok http 8000`, `cloudflared tunnel`). WebSockets must pass through (the proxy needs
   `Upgrade`/`Connection` headers forwarded on `/telephony/twilio/media`).
2. In `.env`, set `TWILIO_AUTH_TOKEN` to the account's auth token (Twilio Console → Account → API keys & tokens) and,
   when a proxy or tunnel sits in front of the app, `VOXCARE_TELEPHONY_PUBLIC_URL` to the public base URL
   (`https://voice.example.com`, no trailing path). Restart the app. Without the token the webhook answers 503 and no
   call is taken.
3. Buy or pick a voice-capable number (Twilio Console → Phone Numbers → Manage → Active numbers), open it, and under
   **Voice configuration → A call comes in** choose **Webhook**, URL
   `https://voice.example.com/telephony/twilio/voice`, method **HTTP POST**. Save.
4. Call the number. The assistant greets, then listens; say "Xin chào…" or "Hello…" and it carries on in that language.

The webhook returns TwiML with no `<Say>` and no `<Gather>`: there is no IVR and no language menu. The media stream
starts at once; the greeting is the agent's own (`VOXCARE_VOICE_GREETING`), and the language is chosen from the
caller's first words by the session's recognizers (`docs/LANGUAGES.md`), exactly as on the web page.

## Security

- **Webhook signature.** Every `POST /telephony/twilio/voice` must carry a valid `X-Twilio-Signature`
  (HMAC-SHA1 of the requested URL plus the sorted form fields, keyed by the auth token). An unsigned or forged
  request gets 403. Twilio signs the URL *it* called, so behind a proxy the check uses
  `VOXCARE_TELEPHONY_PUBLIC_URL` + the request path; if that is wrong, every call is refused with 403 (the log says
  "bad Twilio signature").
- **Media socket.** The TwiML hands Twilio a short-lived token (2 minutes, HMAC bound to the `CallSid`) as a stream
  `<Parameter>`. The media socket accepts the `start` event only with a token for that call; anything else is closed
  with 1008 before a session exists. A random client cannot open a voice session over the phone path.
- The caller's number is never echoed into TwiML or logs by the gateway. The token is never logged. A keypad press
  is noted in the trace (`telephony_dtmf`) without its digit, since it may be a PIN.

## What the gateway does on a call

- **Audio.** Twilio sends 20 ms frames of 8 kHz G.711 μ-law. The gateway decodes and resamples them to 16 kHz PCM16
  for the recognizers; the reply audio (16 kHz PCM16 from TTS) is low-pass filtered, decimated to 8 kHz and μ-law
  encoded on the way back. Both converters are streaming and stateful (`telephony/codec.py`, pure Python).
- **Voice activity.** The browser runs its VAD in the page; a phone has none, so the gateway runs the same detector
  server-side on the carrier media clock (`telephony/vad.py`, same defaults as `static/vad.js`: adaptive floor,
  110 ms onset hold, 650 ms quiet, a raised gate and a 350 ms hold-off while the assistant is audible to ride out
  line echo). It sends `vad_speech_start` / `vad_quiet` to the session as the page would.
- **Playback tracking.** Each reply is bracketed by Twilio `mark`s. When the start mark comes back the reply is
  actually playing; the gateway reports `playback_started` (`clock_name: carrier_media`, never an acoustic claim).
- **Barge-in.** When the caller speaks over the assistant, the gateway sends Twilio `clear` (the carrier drops the
  queued reply audio at once) and drops any further audio of that reply; the session then retires it as it does for
  the browser. With `VOXCARE_BARGE_IN=semantic` the gateway leaves playback to the server's `interrupt`.
  `VOXCARE_TELEPHONY_HALF_DUPLEX=on` turns barge-in off on this line (speech while the assistant talks is treated as
  echo) for trunks with bad echo cancellation.
- **Recovery.** A phone has no buttons, so a `recovery_required` prompt is answered automatically: with a transcript,
  the gateway asks the session to finish the turn (`manual_finish`); without one, it asks the caller to repeat
  (`caller_retry`).
- **Hang-up.** Twilio `stop` or a dropped socket closes the session: the recognizers are closed, in-flight reply,
  evaluation and deadline tasks are cancelled and awaited, and `telephony_call_ended` is recorded with the reason and
  the call's media duration.
- **Capacity.** `VOXCARE_TELEPHONY_MAX_CALLS` (default 20) per process; above it the webhook answers
  `<Reject reason="busy"/>`.
- **Identity.** `VOXCARE_TELEPHONY_CALLER_VERIFIED` (default true) mirrors the web page's verified demo customer; set
  it false to run calls as unverified (Scenario 2). Caller ID is not mapped to a customer yet.

| Key | Meaning |
| --- | --- |
| `TWILIO_AUTH_TOKEN` | Twilio auth token; empty turns the phone line off |
| `VOXCARE_TELEPHONY_PUBLIC_URL` | public base URL Twilio calls, when a proxy or tunnel is in front |
| `VOXCARE_TELEPHONY_CALLER_VERIFIED` | callers are the verified demo customer (default true) |
| `VOXCARE_TELEPHONY_HALF_DUPLEX` | ignore caller speech while the assistant talks (default off) |
| `VOXCARE_TELEPHONY_MAX_CALLS` | concurrent calls per process (default 20) |

## Other carriers (SIP)

`CallBridge` only needs a `CarrierLink` (`send_audio(ulaw)`, `send_mark(name)`, `clear()`) and the carrier's frames
fed to `on_caller_audio` / `on_mark`. A SIP trunk can reach it through Asterisk (`AudioSocket`) or FreeSWITCH
(`mod_audio_stream`) with a small adapter in the shape of `telephony/twilio.py`; carriers without playback marks can
call `on_mark` when their own buffer drains. No such adapter ships yet.

## Limits

- A session accepts at most 24 MiB of caller audio (`MAX_SESSION_AUDIO_BYTES`), about 13 minutes of 16 kHz speech;
  a longer call is ended with reason `session_audio_limit`.
- The session's channel is still recorded as `VoiceWebRTC`; phone calls are told apart by the
  `telephony_call_started` / `telephony_call_ended` trace events.
- The agent does not hang up by itself after a goodbye; the caller does.
- One process holds the calls it answered (sessions are in-process); scale out with several app instances behind
  the same webhook URL.

## Tests

`tests/test_telephony.py` runs without a network or provider keys: μ-law round trip and resampler quality, the VAD,
Twilio's published signature example, the stream token, the webhook over the app (TwiML, 403, 503, busy), whole calls
through the bridge with a fake carrier (keyword planner, scripted recognizers that hear the decoded audio, a tone
voice): English, Vietnamese picked from the first words, barge-in clearing the carrier buffer, half-duplex, hang-up
mid-reply leaving no task running, and a Twilio Media Streams call end to end over the WebSocket route.
