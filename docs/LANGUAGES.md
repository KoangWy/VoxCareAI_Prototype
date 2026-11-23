# Call languages: Vietnamese and English

VoxCare answers a phone line. A phone line has no language menu, so the caller's **first words** choose the
language and the whole call stays in it:

| Caller opens with | Call language | First reply starts |
|---|---|---|
| "Xin chào", "alô, cho hỏi đơn hàng…" | Vietnamese (`vi-VN`) | "Đơn hàng ORD-1002 đang được vận chuyển…" |
| "Hello", "Hi, where is my order…" | English (`en-US`) | "Order ORD-1002 is in transit…" |
| a cough, "alô" alone, silence | `VOXCARE_DEFAULT_LOCALE` (default `vi-VN`) | — |

The greeting plays in both languages ("Xin chào… / Hello…") because the language is not known yet when the call
is answered. After the decision the server sends `server.language_detected` (see [VOICE_PROTOCOL.md](VOICE_PROTOCOL.md))
and every later line — answers, confirmations, policy clauses, repair questions, handoff, goodbye — is in that
language. A caller who switches language mid-call is still answered in the first one (the transcript keeps their
words as spoken).

## How the decision is made

- **Speech** (`providers/asr.py`, `LanguageDetectingAsr`). Until the first final transcript the caller's audio goes
  to *both* recognizers (the English and the Vietnamese model). `locales.decide` scores each transcript against a
  small lexicon of greeting and support words ("xin chào", "đơn hàng", "bảo hành" / "hello", "order", "warranty")
  plus Vietnamese diacritics; the language with evidence wins, otherwise the default. From then on only the chosen
  recognizer hears the caller, and the matching TTS voice speaks.
- **An unclear opening waits for more words.** A wrong lock fails the whole call, so the first utterance fixes the
  language only when one side clearly leads (`locales.is_confident`: at least 0.25 more evidence and twice the
  runner-up's). A short, hesitant opening often does not: Piper "Let me think." is "let me think" to the English
  model and, depending on the synthesis, "là suy suyển" to the Vietnamese one, 1/3 each, a tie that used to lock the
  default (`vi-VN`). Such an utterance is held back (nothing reaches the transcript), both recognizers keep
  listening, and the next final decides on everything each has heard ("let me think what is the return window for
  my TV" is plainly English). A caller who says nothing more for 4 s gets the best reading so far (the default on a
  tie); at most two utterances are deferred.
- **Typed text** (the web page's text box, the test bench): the first message is scored the same way
  (`locales.detect_text_locale`).
- **Fixed language**: `VOXCARE_CALL_LOCALE=vi-VN` or `en-US` skips detection for every call (a single-language
  hotline). The default is `auto`.

## What a Vietnamese turn goes through

1. The caller's words are kept as spoken for the transcript, the history and the language model.
2. A Vietnamese gloss (`session/vi_gloss.py`) gives the rule layer and the offline keyword planner the English
   reading ("đơn hàng một không không hai giao chưa" → "order ORD-1002 deliver"; spoken order codes become
   `ORD-1002`). A hesitation such as "ờ ờ" is never read as "yes".
3. Tools and policy retrieval run in English (the language model is told to pass English tool arguments).
4. The reply is rendered from tool results with the Vietnamese wording in `domain/copy_vi.py` (the same names and
   slots as `domain/copy.py`; `copy` switches by the call language). Policy answers quote the Vietnamese text of the
   same clause from `domain/data/policies_vi.json`; every number in it matches the English clause (tested).
5. The voice form reads codes, amounts and dates in Vietnamese: "ô rờ đê một không không hai",
   "mười một triệu bốn trăm chín mươi nghìn đồng", "điều ba chấm một" (`session/speech.py`).

## Configuration

| Setting | Purpose |
|---|---|
| `VOXCARE_CALL_LOCALE` | `auto` (default) or a fixed `vi-VN` / `en-US` |
| `VOXCARE_DEFAULT_LOCALE` | language when the first words give no evidence (default `vi-VN`) |
| `VOXCARE_VOSK_MODEL_VI` | offline Vietnamese ASR (`models/vosk-model-vn-0.4`) |
| `VOXCARE_PIPER_MODEL_VI`, `VOXCARE_PIPER_SPEAKER_VI`, `VOXCARE_PIPER_LENGTH_SCALE_VI` | only with `VOXCARE_TTS_PROVIDER_VI=piper`: a Vietnamese Piper voice, its speaker and pace (none ships with the demo) |
| `VOXCARE_DEEPGRAM_MODEL_VI`, `ELEVENLABS_VOICE_ID_VI` | the same for the cloud providers |
| `VOXCARE_TTS_PROVIDER_VI` | a voice provider for Vietnamese replies only: `vieneu`, `piper` or `elevenlabs` (blank: `VOXCARE_TTS_PROVIDER`) |
| `VOXCARE_VIENEU_MODEL_DIR`, `VOXCARE_VIENEU_VOICE` | VieNeu model folder and preset voice name (accents and case are ignored: `Truc Ly`) |
| `VOXCARE_VIENEU_STEPS`, `VOXCARE_VIENEU_SPEED` | VieNeu sampling steps (default 16; 8 is about 2x faster and measured as clear) and pace (above 1 is faster) |

Without the Vietnamese models the line runs in English only (detection needs a recognizer per language).
`python scripts/fetch_demo_models.py --lang vi` downloads the Vietnamese recognizer; the voice folder is described
below. `scripts/make_local_env.py --voice-from ...` writes both into `deploy/.env.local` when they are present in
`models/`.

### VieNeu-TTS v3 Nano (current Vietnamese voice)

The Vietnamese voice is
[VieNeu-TTS v3 Nano](https://huggingface.co/pnnbao-ump/VieNeu-TTS-v3-Nano) (Apache-2.0, offline, CPU, 24 kHz),
preset **Trúc Ly** (northern female, natural style): `VOXCARE_TTS_PROVIDER_VI=vieneu`,
`VOXCARE_VIENEU_MODEL_DIR=models/vieneu-v3-nano`, `VOXCARE_VIENEU_VOICE=Truc Ly`, `VOXCARE_VIENEU_STEPS=8`. English
keeps `VOXCARE_TTS_PROVIDER`.

The folder `models/vieneu-v3-nano/` holds `text_encoder.onnx`, `duration_predictor.onnx`, `vector_estimator.onnx`,
`codec_decoder.onnx`, `config.json`, `constants.npz` (about 280 MB, from the Hugging Face repository) and
`voices_v3_nano.json`, the preset voice table shipped in the `vieneu` package
([VieNeu-TTS](https://github.com/pnnbao97/VieNeu-TTS), `vieneu/assets/`). The app does not depend on the `vieneu`
package: `src/voxcare/providers/vieneu.py` runs the four graphs with onnxruntime, following the SDK's sampler, and
text normalization and phonemization come from [sea-g2p](https://pypi.org/project/sea-g2p/) (Apache-2.0, `demo`
group). Speech is synthesized per sentence (at most 140 characters), edge silence is trimmed, a 0.42 s pause joins
sentences, and the 24 kHz output is low-pass filtered before it is resampled to 16 kHz.

Measured on eight VoxCom replies (2026-11-20) through the app's adapter: Vosk read-back word error 0.20 (the
earlier Piper voices 0.30-0.39), noise floor -92 dB (Piper CSA -27 dB), median pitch 229 Hz, 3.5 syllables/s. On a 4-thread CPU
the first audio of a reply arrives in about 0.6-2 s and synthesis runs at about 0.3x real time; loading the graphs
takes about 3 s once per process (`warm()` does it when a call starts). With 8 steps the same replies scored WER
0.17 and a -105 dB noise floor at about 0.18x real time; in the Docker container the first audio arrived after
0.4-1 s (16 steps: 1.2-2.1 s), so the local stack uses 8. The process peaks at about 610 MB with the voice loaded.
Other female presets in the table: Mỹ Duyên, Ái Hân, Mai Anh, Xuân Tiên.

The earlier Piper Vietnamese voices (`vi_VN-vais1000-medium`, the CSA v3 speakers) were removed from `models/` on
2026-11-20; `VOXCARE_TTS_PROVIDER_VI=piper` still works with any Vietnamese Piper voice.

### Brand and product names in Vietnamese calls

The Vietnamese voice reads carrier names in full ("Giao Hàng Tiết Kiệm", not "GHTK") and English brand and
product words with a Vietnamese spelling of their English sound ("Panasonic", "Inverter", "Soundbar", "OLED"),
in `session/speech.py`; product labels name the kind in Vietnamese first (`copy_vi.product_voice_label`).
English calls are unchanged. On the way in, Deepgram's Vietnamese stream is given the English brand names as
keywords (`providers/asr.py`, `DEEPGRAM_KEYWORDS_VI`), and `session/vi_gloss.py` maps common mishearings after a
product word ("máy giặt Panda", "tủ lạnh pa nic") to the brand.

## Phone deployment

The browser page is a test client. On a phone number the same voice session sits behind the telephony gateway
(`src/voxcare/telephony/`, [TELEPHONY.md](TELEPHONY.md)): Twilio Media Streams (8 kHz μ-law, resampled to 16 kHz
PCM16 for the recognizers and back for the voice). Nothing in the language handling depends on the browser: the
webhook answers with no `<Gather>` or language menu, the gateway only streams audio, and the caller's first words
pick Vietnamese or English as on the web page (`tests/test_telephony.py` places a call opened in Vietnamese).

## Tests

`tests/test_languages.py`: the decision on measured recognizer output, typed detection, the gloss, parity of every
Vietnamese line with its English slots, Vietnamese voice readings, policy number parity, and whole calls opened with
"Xin chào" and with "Hello" through the session boundary. `scripts/offline_voice_e2e.py` plays both openings through
Piper → Vosk end to end.
