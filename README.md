# Ponte 0.3.0

**Multilingual AI Voice & Call Multitool for macOS (Apple Silicon) — Built by Ternara Studio (`© 2026 Ternara Studio`).**

### What's New in Ponte 0.3.0 (Build 26)
- **Clear 2-Step Language Setup at Top:** Step 1 *«Выберите родной язык»* (interface, reply coach & headphone translation) → Step 2 *«Выберите язык, на котором вы будете отвечать собеседнику»* (outgoing call speech into Google Meet via `BlackHole 2ch`).
- **Original Ponte Dual-Channel Google Meet Routing (`PonteAudio` + `AudioProbe`):** Live Core Audio Process Tap (`CATapDescription` / `AppAudioTapSource`) captures Google Meet / Zoom / browser audio directly into Whisper + LLM + native headphone voice-over (`Milena`/`Yuri` for Russian, `Kokoro-82M` / `Chatterbox V3` for EN/PT-BR/ES), while outgoing speech routes strictly into `BlackHole 2ch` (`48 kHz`) with real-time Meet listener verification (`AudioInputReaders`).
- **Unified Neumorphic Studio (`EN | PT-BR | ES | RU`, Light & Dark Theme):** Tactile Soft-UI desktop window (`WKWebView` + `AppKit`) with automatic background supervisor for local `Ollama` + `Kokoro-82M` / `Chatterbox Multilingual V3 MLX` voice servers, interactive 4-step onboarding guide, and contextual `?` tooltips.
- **Live Video Call Co-Pilot (`BlackHole 2ch`):** Real-time partner greeting, natural human speech translation into Meet / Zoom / Telegram / WhatsApp, rolling conversation essence summary, and 3 one-click contextual reply suggestions.
- **Zero-Shot Personal Voice Cloning (10–15s):** Record 10–15 seconds of your own voice on-device to speak in **your own voice** across Portuguese (`PT-BR`), English (`EN`), Spanish (`ES`), and Russian (`RU`).
- **Places Search & Autonomous Outbound Phone Agent:** Search clinics, hospitals, and businesses (`OpenStreetMap` + curated directory), assign or voice-dictate call tasks, preview in the free interactive IVR/DTMF simulator, or place real outbound calls via `Pipecat` + `Twilio Media Streams` with full recordings and Russian summaries.
- **Publisher Passport:** `app.ponte.translator` · `© 2026 Ternara Studio. All rights reserved.` · [MIT License](./LICENSE).

```bash
# Build Ponte 0.2.0 Studio app + Gatekeeper-safe DMG & ZIP:
./scripts/make_dmg.sh
```

---

## Classic Native Translator & Formal `.t27` Core

A live speech translator between Brazilian Portuguese (or English) and Russian for calls in any app: Zoom, Google Meet or Teams in a browser, Telegram, WhatsApp, FaceTime. It runs on the Mac and needs no account or cloud service.

- **They speak.** Ponte captures the call app's audio, or all Mac audio, without a driver. It shows the Russian translation as live subtitles, in the main window and in a floating panel above the call. A Russian voice-over in your headphones is optional.
- **You speak.** Hold the talk key (right ⌥) and speak Russian. Ponte translates it and speaks Portuguese into the call through a virtual microphone (BlackHole 2ch). You can also type a text and press «Сказать».

Where the sound goes is fixed:
- The Portuguese voice goes only into the call. You do not hear it.
- You hear only the Russian translation. While Ponte listens to the call app, that app is muted on your Mac. «Слышать их» turns the other side's own voices back on.
- The «Звук ▾» menu in the top row picks where you hear everything: headphones, the Mac speakers or another output.
- The Russian voice never plays into the call. If macOS ever makes BlackHole the system output, for example when AirPods drop, Ponte moves the output back to your ears at once.
- Your own voice, if it comes back from the call (say, the other laptop sits next to you), is not translated back to you.
- «Ж | М» picks the female or male voice, separately for Portuguese (for example Felipe) and for Russian (Milena or Yuri).

Recognition, translation and speech run on the device: SpeechAnalyzer, the Translation framework and AVSpeechSynthesizer. Claude (`claude-haiku-5-5`) is an optional translator. It is used only when its key is in the macOS Keychain under the item `ponte-anthropic-key`.

**Russians in the call.** When several Russians each run Ponte in one call, they hear each other's own voices without translation, and the Portuguese side does not hear them. One of them presses «Русские в звонке» → «Создать код» and sends the code to the other Russians, not to the Portuguese side. Everyone enters it and presses «Подключиться». Up to six people fit in one room. A code is for one call: Ponte does not store it, and «Создать код» makes the next one. If the room is full, Ponte tries again every 15 seconds, because the relay may still count a Mac that went to sleep. If the relay counts more connections than Pontes that announced themselves, the panel warns that someone may be listening.

Ponte apps meet through a small relay, `relay/`, which runs on Railway. The code is the only secret; the Meet code is never used, because every participant has it. PBKDF2 derives the room and the AES-GCM key from the code, so the relay forwards only encrypted frames.

Each Ponte also announces when it speaks into the call, so no Ponte translates another Ponte's Portuguese voice back into Russian. With headphones your voice goes to the other Russians whenever you speak; without them, only while you hold the talk key, so they do not hear themselves as an echo. Only speech is sent, not the quiet noise of the room. When another Russian's voice plays on speakers, your microphone stays out of the call for 0.7 s after it, so the Portuguese side does not hear him.

**Camera in Meet.** The Mac's built-in camera gives programs no exposure or white balance, and macOS video effects belong to each program separately. So Ponte changes the picture Meet gets in BrowserOS itself: the Ponte Camera extension (`camera/extension`) wraps the camera track Meet asks for and draws each frame through a small shader. The toolbar button «Камера в Meet» opens the panel: light (brightness, contrast, shadows), colour (warmth, saturation), frame (zoom up to 3×, pan, mirror) and ready-made settings (normal, warm, dark room, vivid). Changes show at once in Meet's own preview of you. Install the extension once: «Папка расширения» in the panel, then in BrowserOS chrome://extensions → «Режим разработчика» → «Загрузить распакованное». Ponte talks to it only on 127.0.0.1:47839 and accepts only the extension's own origin; without Ponte the extension keeps the last settings and connects again by itself when Ponte starts (within about half a minute while Meet is open). The browser lists each refused attempt while Ponte is closed in chrome://extensions; that is expected, and the attempts are spaced out. If a frame cannot be drawn, Meet gets the live camera unprocessed rather than a black picture, the extension tries again by itself (another renderer at once if this one never drew here, then again after 30 s or on new settings), and the panel says «без обработки» with the step and the browser's error instead of «обработанную». A Meet tab that reloads or leaves Meet stops counting at once; one whose page crashed stops counting within about two minutes. A virtual camera for every app would need a paid Apple Developer account with system extensions.

The call analysis is optional too. In Settings → «Анализ звонка» you pick a chat service (Z.ai GLM, DeepSeek, or any OpenAI-compatible one), paste its API key (kept only in the Keychain as `ponte-analysis-<id>`) and check it. During a call an agent sends the new lines (who spoke, original and translation) to that service about every two minutes and keeps notes. After «Стоп», or from the toolbar button «Отчёт по звонку», it writes a report: summary, participants, important data, agreements, tasks, open questions, risks and next steps. «Сохранить в TXT» writes the report and the whole transcript to `~/Documents/Ponte/Ponte-report-YYYY-MM-DD-HHmm.txt`. Nothing is sent until a key is saved. The key is saved for one address and is sent only there: change the address and Ponte asks for the key again. Plain `http://` is allowed only for this Mac (`localhost`, `127.0.0.1`). A reply cut short by the service is never used as notes or as a report. A report you did not save is written to a file before the next call, and also when you quit Ponte; quitting waits up to 10 s for a report still being written.

## Written in t27

Ponte's business rules and policy (thresholds, limits, timers, state machines, recovery, routing choices) are written in [t27](https://github.com/gHashTag/t27), the spec language of the Trinity stack, and compiled to C by `t27c`. Swift and JavaScript collect facts (audio levels, device lists, recognizer results, camera frames, what you clicked), ask a spec, and carry out the answer through the platform APIs, which stay in Swift and JavaScript. The audits up to 0.1.14 were selective (pattern searches and reading of suspect places). The 0.1.15 audit was a full pass over the 70 tracked production files with a registry; two facades were read at every place with logic by the author and whole by the reviewer. Both are reviewers' conclusions, not formal proofs. The `Specs/` folder holds these specs:

| Spec | Decides |
|---|---|
| `audio_rules.t27` | downmix, RMS/peak, dBFS, chunking, resampling capacity, tap lifecycle, mic start |
| `device_rules.t27` | device kinds, echo risk, default mic, headphones and BlackHole picks, call apps, helper → app attribution, app order |
| `segment_rules.t27` | silence meter, when a phrase ends, monologue cuts, hallucination filter, where to split text for speech |
| `context_rules.t27` | conversation context for the translator, engine choice, timeouts, retries and fallback, Claude request constants |
| `voice_rules.t27` | voice ranking, synthesis timeout |
| `lane_rules.t27` | the mic gate and phrase pipeline state machines, push-to-talk, echo guard, speaking rate, replay |
| `ui_rules.t27` | buttons, status lights, latency colours, setup wizard, overlay |
| `transcript_rules.t27` | transcript file names, Markdown escaping |
| `peer_rules.t27` | «Русские в звонке»: the secret code, frames and their freshness, link status and reconnects, presence, when your microphone goes to the other Russians, the jitter buffer, voice windows, and which recognized phrase is a Ponte's voice (another Ponte's, or this Ponte's own TTS echoed back), while a short reply that repeats a word of the TTS is translated |
| `camera_rules.t27` | the camera picture in Meet: settings and presets, the colour matrix and shadow lift, zoom/pan/mirror, the frame pipeline (pass or draw, which renderer, what a failure does, when to try again, what the page reports), when the extension dials Ponte, the link's WebSocket checks and the panel's status; the extension runs the same C as WebAssembly |
| `relay_rules.t27` | the relay of «Русские в звонке»: room paths, who joins, the rate, what is forwarded and to whom, pings, every limit; `relay/server.js` runs it as WebAssembly |
| `analysis_rules.t27` | the call analysis agent: providers and defaults, endpoint, when notes update, request chunks, error classes, retries and backoff, the report and its TXT file name |

The generated C is committed in `Sources/PonteSpecs`, so building the app does not need `t27c`. To regenerate the C and run every spec's own tests:

```bash
T27C=/path/to/t27c Specs/generate.sh
```

`Specs/T27C_PIN` names the compiler release, which is t27c v0.5.1. `Specs/README.md` maps each spec to the Swift that calls it.

The Swift facades `AudioRules`, `SpeechRules`, `AppRules`, `TextRules`, `PeerRules`, `AnalysisRules` and `CameraRules` only pass values to the generated C and back. Swift keeps only what t27 cannot reach: SwiftUI views and their texts, Core Audio, AVFoundation, Speech, Translation, Keychain, URLSession, Unicode text handling, the Claude prompt and JSON, and concurrency. The extension's JavaScript keeps the browser APIs (getUserMedia, WebGL2, VideoFrame, storage, WebSocket) and the relay's keeps Node's HTTP and WebSocket; their decisions come from cm.wasm and rl.wasm. `Specs/README.md` lists what stays native and why; `reports/camera-t27-2026-10-15.md` maps each moved place to its spec function.

## Requirements

- An Apple Silicon Mac with macOS 26 or later, and Xcode 26 or later to build.
- [BlackHole 2ch](https://github.com/ExistentialAudio/BlackHole). Install it with `brew install --cask blackhole-2ch`. In the call app, choose **BlackHole 2ch** as the microphone and your headphones as the speaker.
- Headphones are recommended. With speakers, the microphone also hears the other side, so the voice to the other Russians goes out only while you hold the talk key.

## Build and run

```bash
swift build
swift test
scripts/bundle.sh
open dist/Ponte.app
```

`scripts/bundle.sh` signs the app with your first Apple Development identity. Without one, it falls back to ad hoc signing. On first launch, a wizard walks you through five steps:

1. Grant the microphone, audio recording and speech permissions.
2. Download the speech models.
3. Download the Portuguese and Russian translation languages.
4. Check BlackHole.
5. Play a test phrase into the call.

The command-line probes help with diagnosis: `swift run AudioProbe devices|apps|inputs|tap|mic|play`, `swift run SpeechProbe transcribe|translate|synth|pipeline`, and `swift run PeerProbe --relay wss://…/r/ --secret abcd-efgh-jkmn` (a test "second Russian" for the peer link). `scripts/make-fixtures.sh` creates test phrases with the system voices.

## Status

This is a work in progress. These parts are verified on a Mac:

- Capturing one app's audio by its process.
- Re-attaching after the app restarts.
- Excluding Ponte's own sound.
- On-device recognition of pt-BR and ru-RU, 0.35–0.8 s after the speaker stops.
- Speech synthesis.
- The decisions run in the C generated from the t27 specs (0.1.14: 13 specs, 94 spec test blocks passing). The Swift rules facades only pass values to it; the system APIs (Core Audio, AVFoundation, Speech, the browser's camera and WebGL APIs, Node's network) stay in Swift and JavaScript adapters. The Swift the facades replaced, or a separate plain-Swift version, is kept as a test oracle and compared bit for bit.
- 0.1.14: `swift test` passes 333 tests in 41 suites (0.1.13: 327).
- 0.1.15: a full pass over the app, the extension and the relay moved into the specs the ten decisions still written
  in Swift or JavaScript, each compared with the code it replaced:
  - the headphones list and selectable outputs;
  - key deletion and the settings' reset;
  - the microphone to the other Russians, and whether a peer link frame is taken (not this link's own, and fresh);
  - which camera error is shown, and which tab report a Meet page's pagehide removes;
  - the relay's upgrade refusal and room id.

  What stays native, and why, is in `reports/t27-completion-2026-10-15.md`. Checked locally on 0.1.15:
  - 13 specs, 99 spec test blocks;
  - `swift test`: 341 tests in 42 suites;
  - the WebAssembly equals the native C (157 951 cases), plus 82 cases against the replaced JavaScript;
  - relay: 45 checks;
  - camera e2e (also with Ponte's own link) and the fault checks (SwiftShader).

  Not checked on 0.1.15: the real camera and GPU (the hardware check passed on 0.1.14), and a live Meet call.
- 0.1.16: a lost recognition session is replaced. In a live Meet call on 2026-10-16 the Brazilian's translation
  stopped at 11:18 for the rest of the call: the capture kept delivering his voice, but the one recognition session
  of the incoming lane had stopped, and nothing opened a new one. Now (`lane_rules.t27`):
  - a session that ends by itself while the lane listens is replaced at once, or after 1 s doubling to 30 s when
    sessions keep ending within 30 s;
  - a session given 12 s of voice without a single result, or not started 20 s after it opened, is replaced too;
  - closing a session (key up, pause, «Стоп») waits at most 5 s for its last phrase, then cancels it: the stalled
    session of that call kept «Стоп» at «Остановка…» for good;
  - each case is written to `~/Library/Logs/Ponte/ponte.log` with the recognizer's error.

  Checked locally: 13 specs, 100 spec test blocks; `swift test` 347 tests; `SpeechProbe health` on the real
  pt-BR recognizer (at most 1 s of voice without a result while it works; `cancel()` ends its results in 0.1 s).
- 0.1.17: fixes from the tech-debt audit of 2026-10-17 (F01–F04):
  - «Стоп» and quitting never wait forever. Pending translations, open sessions, the segment consumer and the
    translator timeout now wait with a real deadline and leave stuck work behind. Quitting gives up after
    `UI_QUIT_WAIT_MAX_MS` (60 s, `ui_rules.t27`). Each case is written to `ponte.log`;
  - a tap rebuild that fails halfway is torn down and tried again at the microphone's pace (`rebuildFailuresNext`,
    `restartDelayMs`). Before, it could report capturing with nothing running;
  - the synth's voices and rate are kept under its lock: the settings changed them while the lanes read them;
  - the HAL audio callbacks (app audio and microphone) no longer allocate memory in the downmix. It copies through
    a buffer made before the callback starts (`AudioRules.DownmixScratch`).

  Checked locally: 13 specs, 100 spec test blocks; `swift test` 356 tests.
- 0.1.18: English (`en-US`) call translation (`EN ⇄ RU` alongside `PT-BR ⇄ RU`) and Gatekeeper-clean `.dmg` packaging:
  - specs and generated C: `SG_LANG_EN_US` (`segment_rules.t27`), `VO_LANG_EN_US` with preferred voices `Samantha`/`Evan`/`Alex` (`voice_rules.t27`, `ponte_tables.py`), `ln_valid_call_lang`/`ln_dir_source_for`/`ln_dir_target_for` (`lane_rules.t27`), and `UI_BTN_CALL_LANG` (`ui_rules.t27`);
  - app, translation, and probes: `PT-BR | EN` call-language selector (`MainView`, `AppModel`), wizard `en-US` model and `EN ⇄ RU` pack checks (`SetupWizardView`), `en-US` voice picker and test phrase (`SettingsView`), `en-US` routing in `TranslationLane`, `ClaudeTranslator`, `CallAnalyst`, `TranscriptExporter`, and `SpeechProbe`;
  - distribution: `scripts/make-dmg.sh` builds `dist/Ponte-<version>-macos-arm64.dmg` as an unsigned `.dmg` container holding ad-hoc signed `Ponte.app`, an `Applications` symlink, and `КАК УСТАНОВИТЬ.txt`.

  Checked locally: 13 specs, 100 spec test blocks; `swift test` 360 tests.
- 0.1.19: BlackHole HAL driver reload detection, built-in 1-click installer, and dynamic call-output attach:
  - specs and generated C: `dv_ends_with_row_ci`, `dv_is_blackhole_driver`, `dv_has_blackhole_driver`, and `dv_blackhole_pkg_ok` (`DV_BLACKHOLE_PKG_BYTES = 103021`, `device_rules.t27`, `ponte_tables.py`); `UI_BH_*` states, `UI_BHA_*` actions (`ui_blackhole_action`), and `ui_blackhole_banner_clears` (`ui_rules.t27`);
  - audio and HAL lifecycle (`PonteAudio`, `AudioProbe`): `BlackHoleCheck.isDriverOnDisk()`, SHA-256 + `pkgutil --check-signature` verification (`verifyPackage(at:)`), 1-click `installAndReload()` / `reloadCoreAudio()` (`killall -9 coreaudiod`), and `kAudioHardwarePropertyDevices` / `kAudioHardwarePropertyServiceRestarted` observers in `CoreAudioDeviceCatalog`, `AppAudioTapSource`, and `MicSource`;
  - app and UI (`PonteApp`): `TranslationLane.setPlayer(_:)` attaches BlackHole dynamically during a live call and auto-clears `BAN_NO_BLACKHOLE`; built-in setup button across `SetupWizardView`, `SettingsView`, and `ChecklistView` (plus «Открыть настройки» for Accessibility in the wizard).

  Checked locally: 13 specs, 102 spec test blocks; `swift test` 363 tests.
- 0.1.20: automatic default speech-model & Apple Translation pack preparation, clickable status chips, and banner guard:
  - specs and generated C (`ui_rules.t27`): `UI_MOD_*` status codes, `ui_models_issue`, `ui_models_issue_light`, `ui_models_issue_step`, `ui_auto_prepares_speech`, `ui_auto_downloads_packs`, and `ui_listener_banner_guarded` (prevents `ListenerWarning` from overwriting active error banners such as `BAN_NO_PACKS` after 3 s);
  - app and UI (`PonteApp`): `AppModel` auto-prepares `[callLanguage, .ru]` speech models on launch/language change/wizard close, auto-requests missing Apple Translation packs via SwiftUI `.translationTask` on `MainView` and `SetupWizardView`, adds «Скачать недостающие пакеты» in the wizard and «Скачать сейчас» on `BAN_NO_PACKS`, and makes `StatusChip` clickable for `Модели` and `BlackHole` with clear failure states and 1-click fixes.

  Checked locally: 13 specs, 103 spec test blocks; `swift test` 366 tests.
- 0.1.21: on-device neural voices for `en-US`, `ru-RU`, and `pt-BR` via Supertonic 3 (MIT, 44.1 kHz, 10 voices `F1–F5` / `M1–M5`) and `sherpa-onnx v2.0.3` C API (`dlopen` with background first-launch download and zero-regression `SystemSpeechSynth` fallback):
  - specs, oracles, and differential tests (`voice_rules.t27`, `ui_rules.t27`, `ponte_tables.py`): `VO_QUALITY_NEURAL`, `vo_supertonic_sid`, `vo_is_neural_voice`, `vo_neural_gender`, `vo_supertonic_preferred_index`, `vo_supertonic_threads`, `vo_supertonic_speed_milli`, `vo_use_neural_voice`, `vo_supertonic_archive_ok`, and `ui_auto_downloads_neural_voice`;
  - `PonteSpeech` and `SpeechProbe`: `SupertonicRuntime` (C ABI verified byte-for-byte against `v2.0.3` `c-api.h`), `SupertonicModelStore` (SHA-256 + byte-size verified download into `~/Library/Application Support/Ponte/Voices/supertonic-3-int8`), `PonteSpeechSynth`, and `SpeechProbe` neural `voices`/`synth` support;
  - `PonteApp` and packaging: automatic neural download & voice switching in `AppModel`, status/progress/preview controls in `SettingsView` and `SetupWizardView`, `scripts/fetch-sherpa-onnx.sh`, `com.apple.security.cs.disable-library-validation`, and `Contents/Frameworks/*.dylib` signing in `bundle.sh` / `make-dmg.sh`.

  Checked locally: 13 specs, 105 spec test blocks; `swift test` 370 tests.
- 0.1.22: Zen Design and `t27os` Dark/Light themes (`TH_T27` / `TH_PAPER`):
  - specs, oracles, and differential tests (`ui_rules.t27`, `AppRules`, `AppRulesLegacy`): `UI_THEME_*`, `UI_DEFAULT_THEME`, `UI_ROLE_*`, `UI_ALPHA_*`, `UI_ZEN_*`, `ui_valid_theme_pref`, `ui_resolved_theme`, `ui_next_theme_pref`, `ui_theme_pill_icon`, `ui_theme_rgb`, `ui_theme_alpha_permille`, and `ui_luma` (verified luma contrast >= 125 and accessibility overrides for Reduce Transparency & Increase Contrast);
  - app and views (`ZenTheme`, `AppModel`, `Preferences`, `MainView`, `Components`, `SettingsView`, `SetupWizardView`, `ChecklistView`, `CallReportView`, `CameraPanel`, `PeerPanel`, `SubtitleOverlay`, `PonteMain`): unified matte behind-window glass, crisp 1pt hairlines, quiet Zen ghost/pill toggles, bottom-accent composer focus line, newest-phrase leading indicator cards, toolbar `ThemePill` toggle, menu bar `Вид` controls, and segmented theme picker in Settings (`Тёмная (T27)` / `Светлая (Paper)` / `Как в macOS`).
- The camera extension up to 0.1.13: its WebAssembly equals the native C bit for bit (`node camera/test/wasm-vectors.mjs`), and in a headless Chrome with a fake camera and SwiftShader the shader's colours equal `cm_apply_pixel` (`node camera/test/e2e.mjs`, also with Ponte's own link: `PONTE_LINK=1`). On the owner's Mac (BrowserOS, real camera, Apple GPU) 0.1.13 logged «passing frames unchanged [object DOMException]»; its cause is still not known. 0.1.14 reports the failing step and the error, recovers by itself and never hands Meet a closed frame. Checked locally:
  - the WebAssembly equals the native C (157 845 cases);
  - e2e with the fake camera passes, with Ponte's own link too: the shader equals `cm_apply_pixel` within 0/255;
  - the fault and recovery checks pass (28 checks, 0 closed frames handed over);
  - on the owner's Mac (BrowserOS neo, ANGLE Metal, Apple M4, the real camera) `camera/test/diagnose.mjs` passed: the WebGL2 canvas renderer drew about 30 frames/s, processed, never in trouble.

  A live Meet call has not been tested yet. Details are in `reports/camera-t27-2026-10-15.md`.
- An end-to-end run with test files, one phrase each way, from the end of the phrase to the translation on screen:
  - Ru → Pt took 0.6 s.
  - Pt → Ru took 0.4 s.
  - The first run after a build took 1.5 s and 0.7 s.

Before each call, the sheet «Перед звонком» opens (it can be turned off, and it is in the toolbar and the «Звонок» menu). It shows live, about once a second, whether the call app reads BlackHole 2ch or a real microphone, whether you listen on headphones, and which microphone Ponte uses. `AudioProbe inputs` prints which apps read which input devices.

Next step: a live call test.

Dmitrii Fedorov ([@dmitrii-f-t27](https://github.com/dmitrii-f-t27))
