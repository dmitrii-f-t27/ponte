# Ponte — своё приложение: живой переводчик PT-BR ⇄ RU для любых звонков

Владелец: Дмитрий Фёдоров. Дата постановки: 2026-10-11. Платформа: только этот Мак
(MacBook M4, macOS 26.7.1, Xcode 27, Swift 6.4). Код — Swift Package, режим языка Swift 5.

## Зачем

Звонки с бразильцами. Дмитрий говорит по-русски, они — на бразильском португальском.
Ponte — **собственное приложение владельца**, а не функция Zoom. Оно не привязано к одной звонилке:
источник звука — любая программа (Zoom, Google Meet/Teams в браузере, Telegram, WhatsApp, FaceTime)
или весь звук Мака. Zoom — только первый пример.

1. **Входящий канал.** Звук собеседников из выбранной программы сразу попадает в Ponte.
   Ponte показывает русский перевод субтитрами. По желанию озвучивает его в наушники.
2. **Исходящий канал.** Дмитрий говорит в микрофон по-русски. Ponte распознаёт речь,
   переводит на pt-BR и синтезирует голос. Голос уходит в звонилку через виртуальный микрофон.
   Собеседники слышат португальский.
3. **Режим «вживую»** (вторая очередь). Разговор без звонка, за одним столом:
   один микрофон, Ponte сам определяет язык фразы (ru или pt-BR) и озвучивает перевод в динамик.

## Проверено на этом Маке 2026-10-11 (проба `SpeechTranscriber`/`LanguageAvailability`)

| Что | Результат |
|---|---|
| `SpeechTranscriber.supportedLocales` | pt-BR, pt-PT (ru нет) |
| `DictationTranscriber.supportedLocales` | pt-BR, ru-RU, pt-PT |
| `SpeechTranscriber.installedLocales` | пусто, модели надо скачать (`AssetInventory`) |
| Translation framework ru→pt-BR и pt-BR→ru | `supported` (языковые пакеты ещё не скачаны) |
| Голоса AVSpeech | ru-RU Milena; pt-BR Luciana, Eddy, Flo, Reed, Sandy, Shelley и др. (все compact) |
| Аудиоустройства | MacBook Pro Microphone, MacBook Pro Speakers, S6-L. **BlackHole не установлен** |
| Ключи облачных ИИ | ключа Anthropic/OpenAI в связке ключей нет |

Вывод: базовый конвейер полностью на устройстве и бесплатный.
Облачный LLM-перевод — опция. Он включается, только если владелец добавит ключ.

## Архитектура

```
ВХОДЯЩИЙ  Любая программа (Zoom, браузер, Telegram…) ─process tap─▶ Transcriber pt-BR ─final─▶ Translator pt→ru ─▶ субтитры
                                                                                     └─▶ (опц.) SpeechSynth ru ─▶ AudioPlayer(наушники)
ИСХОДЯЩИЙ Микрофон ─▶ Transcriber ru-RU ─final─▶ Translator ru→pt ─▶ SpeechSynth pt-BR ─▶ AudioPlayer(BlackHole 2ch)
                                                                       в звонилке: микрофон = BlackHole 2ch
```

- Захват звука собеседников: Core Audio process tap (`CATapDescription` + `AudioHardwareCreateProcessTap`
  + приватный aggregate device + IOProc). Драйвер не нужен. Нужен `NSAudioCaptureUsageDescription`.
  Источник выбирается в UI: список программ, которые сейчас выводят звук (по bundle ID, со всеми
  их процессами — у браузеров звук идёт из helper-процессов), или «Весь звук Мака, кроме Ponte».
  Известные звонилки помечаются: `us.zoom.xos`, `com.google.Chrome`, `com.apple.Safari`,
  `com.browseros.BrowserClaw` (Meet в BrowserOS), `ru.keepcoder.Telegram`, `org.telegram.desktop`,
  `net.whatsapp.WhatsApp`, `com.apple.FaceTime`, `com.microsoft.teams2`.
  Если программа закрылась и открылась снова — переподключиться самому.
- Виртуальный микрофон: BlackHole 2ch. Ставит владелец: `brew install --cask blackhole-2ch`
  (нужен пароль администратора). В любой звонилке: «Микрофон» = BlackHole 2ch, «Динамик» = наушники.
- Распознавание: `SpeechAnalyzer`. pt-BR — `SpeechTranscriber` (лучше качество, есть volatile-результаты).
  ru-RU — `DictationTranscriber`. Модели скачиваются через `AssetInventory`.
- Перевод по умолчанию: Translation framework на устройстве (`TranslationSession`).
  Языковые пакеты скачиваются один раз через SwiftUI `.translationTask` / `prepareTranslation()`.
  Опционально: LLM-переводчик (Anthropic Messages API, модель `claude-haiku-5-5`)
  с контекстом последних фраз и глоссарием. Ключ — только из связки ключей, элемент `ponte-anthropic-key`.
  Без ключа опция скрыта. Ключи из других проектов не брать.
- Синтез: `AVSpeechSynthesizer.write(_:toBufferCallback:)` → PCM → `AudioPlayer` на нужное устройство.
  Голос выбирается в настройках. Если есть enhanced/premium-голос, брать его.
- Эхо: собеседники не слышат свой голос обратно, потому что звонилка не возвращает наш микрофон.
  Но если Дмитрий без наушников, микрофон слышит динамики. Тогда Ponte предупреждает и просит наушники.

## Логика на t27 (указание владельца 2026-10-11)

Приложение пишется на t27 по образцу DiskBloom. Каждое решение Ponte — спека `Specs/*.t27` →
C через `t27c gen-c`. Swift собирает факты, спрашивает спеку и выполняет ответ.
В Swift остаются только: окна SwiftUI и русские тексты, системные API
(Core Audio, AVFoundation, SpeechAnalyzer, Translation, AVSpeechSynthesizer, Keychain, URLSession),
конкурентность и JSON. Спека возвращает коды, Swift превращает их в текст и действия.

- Компилятор: релиз t27c v0.5.1 (`~/Documents/t27-v051/target/release/t27c`, коммит 579bc55aa), записан в `Specs/T27C_PIN`.
  Он уже собирает спеки DiskBloom. Массивы `[N]f32` работают (в C — `float x[static N]`).
- `Specs/generate.sh` (как в DiskBloom): `t27c check` → `t27c gen-c` → собственные тесты спеки
  через `clang -std=c11 -ffp-contract=off -Wall -Wshorten-64-to-32 -Werror -DT27_TEST_MAIN` →
  `Sources/PonteSpecs/<spec>.h` (полный C) и `Sources/PonteSpecs/include/<spec>.api.h` (константы и прототипы для Swift).
  Сгенерированный C коммитится: сборка приложения не требует t27c.
- Только ASCII в спеках. Ловушки компилятора: см. `~/Brain/claude/t27-spec-authoring-traps.md`
  (массив из одного элемента ломает gen-c; без `switch`; булевы через `and`/`or`/`== false`; тест с литералом массива — проверить C).

Спеки (префикс функций):

| Спека | Решает |
|---|---|
| `audio_rules.t27` (`au_`) | даунмикс в моно, RMS/пик блока, dBFS, сглаживание индикатора уровня, усиление с ограничением, размер чанка 100 мс по частоте, детектор речи с гистерезисом (`au_vad_step`) |
| `segment_rules.t27` (`sg_`) | когда закрыть фразу: пауза, длина, знак препинания, флаг анализатора, отпускание push-to-talk → код действия; где резать длинный монолог (байтовый индекс последнего `. ! ? ,` в UTF-8); слишком короткая фраза не переводится |
| `lane_rules.t27` (`ln_`) | конечный автомат канала: состояния и события → следующее состояние и действие (перевести, синтезировать, в очередь, только показать, отбросить); push-to-talk; пауза голоса; защита от эха; темп речи по длине очереди; «повторить последнюю» |
| `context_rules.t27` (`cx_`) | сколько прошлых фраз идёт в контекст (4, не больше N байт); выбор переводчика Apple/Claude, таймаут, откат на Apple при ошибке |
| `device_rules.t27` (`dv_`) | тип устройства по имени/UID (BlackHole, встроенные динамики → предупреждение «наушники», Bluetooth/USB); выбор по умолчанию; порядок звонилок; helper-процесс → родительское приложение по префиксам bundle ID (таблицы байтов) |
| `voice_rules.t27` (`vo_`) | ранжирование голосов (premium > enhanced > default, предпочтения Luciana / Milena) |
| `ui_rules.t27` (`ui_`) | индикаторы состояния (ок/внимание/ошибка/выкл), доступность кнопок, порядок и готовность шагов мастера, цвет задержки, сколько строк в оверлее |
| `transcript_rules.t27` (`tr_`) | имя файла стенограммы из компонентов даты, экранирование Markdown по байтам, коды направлений |
| `analysis_rules.t27` (`an_`) | анализ звонка ИИ: сервисы (Z.ai GLM, DeepSeek, свой OpenAI-совместимый), их адреса и модели по умолчанию (таблицы байтов), endpoint `<base>/chat/completions`, проверка адреса и ключа, когда обновлять заметки (раз в 120 с при ≥ 4 новых репликах), сколько реплик в одном запросе (≤ 40 000 байт), классы ошибок HTTP, повторы и пауза, когда строить отчёт, имя файла `Ponte-report-YYYY-MM-DD-HHmm.txt` |
| `text_rules.t27` (`tx_`) | поле «Сказать» в «Я → по-португальски»: когда кнопка доступна и почему нет, предел 4000 байт, как вставленный текст делится на фразы (по концам предложений), какие куски произносятся, кому достаётся ⌘↩, значок клавиатуры у напечатанной строки |
| `peer_rules.t27` (`pe_`) | «Русские в звонке»: секретный код, комната и ключ, кадры и их свежесть, статус связи и переподключения, когда микрофон уходит другим русским, буфер, окна голоса, какая распознанная фраза — голос Ponte |
| `camera_rules.t27` (`cm_`) | камера в Meet: настройки и пресеты, цветовая матрица и подъём теней, кадр (зум, сдвиг, зеркало); конвейер кадров в странице (пропустить или нарисовать, какой рендерер, что делает сбой, когда пробовать снова, что сообщает страница, какую ошибку показать), аренда отчёта вкладки, когда расширение звонит Ponte, проверки WebSocket и статус панели |
| `relay_rules.t27` (`rl_`) | релей `relay/`: путь комнаты, путь и методы проверки здоровья, кто входит, частота, что и кому пересылается, пинги, все лимиты |

Направление перевода (что слышит и на что переводит входящий и исходящий канал) — `ln_dir_source`/`ln_dir_target`
в `lane_rules.t27`; `Direction.source/.target` в `PonteCore` только переводят код в `Lang` (с 0.1.14).

0.1.15 (2026-10-15): все 70 production-файлов приложения, расширения и релея прочитаны по реестру, сверенному с
`git ls-files`. 68 автор прочитал целиком; в фасадах `AudioRules.swift` и `SpeechRules.swift` автор просмотрел все
места с логикой, проверяющий прочитал их целиком. Это вывод проверяющих, не формальное доказательство. Десять решений, которые ещё
принимались в Swift и JavaScript, перенесены в спеки (`dv_is_headphones_choice`, `dv_is_selectable_output`, `an_key_delete_ok`,
`an_offers_reset`, `pe_mic_sends`, `pe_frame_accepted` — приём кадра в `PeerLink.open`, `cm_report_error_takes`,
`cm_page_gone_forgets`,
`rl_upgrade_refusal`, `rl_room_id_start`; ещё два места теперь вызывают готовые `dv_is_regular_app` и `dv_is_output`).
Реестр файлов, карта переноса и границы, которые остаются нативными, — `reports/t27-completion-2026-10-15.md`.
Там же локальные проверки 0.1.15:

- 99 тестовых блоков спек;
- `swift test`: 341 тест;
- WebAssembly совпадает с нативным C;
- релей: 45 проверок;
- e2e и faults камеры под SwiftShader.

На настоящей камере и GPU проверялась только 0.1.14; живой звонок Meet не проверялся.

0.1.16 (2026-10-16): потерянная сессия распознавания заменяется новой. В живом звонке 2026-10-16 перевод бразильца
прекратился в 11:18 до конца звонка: захват звука работал, но единственная сессия распознавания входящей полосы
остановилась, а новую никто не открывал. В `lane_rules.t27`: событие гейта `LN_GEV_SESSION_LOST` и действие
`LN_GACT_REOPEN_SEGMENT`; `ln_session_stalled` (12 с голоса без единого результата или 20 с без старта),
`ln_session_failures_after` и `ln_session_retry_ms` (сразу после здоровой сессии, иначе 1 с с удвоением до 30 с);
`LN_SESSION_FINISH_WAIT_MS` — закрытие сессии (кнопка отпущена, пауза, «Стоп») ждёт последнюю фразу не дольше 5 с,
потом сессия отменяется: зависшая сессия того звонка держала «Стоп» на «Остановка…» без конца.
Каждый случай пишется в `ponte.log` с ошибкой распознавателя.

0.1.17 (2026-10-17): исправления по аудиту техдолга 2026-10-17 (F01–F04). «Стоп» и выход больше не ждут без конца:
ожидание переводов, открытых сессий, потребителя сегмента и таймаут переводчика имеют настоящий предел и оставляют
зависшую работу позади; выход сдаётся через `UI_QUIT_WAIT_MAX_MS` (60 с, `ui_rules.t27`). Каждый случай пишется
в `ponte.log`. Сборка tap, упавшая на полпути, разбирается и повторяется в темпе микрофона (`rebuildFailuresNext`,
`restartDelayMs`). Голоса и скорость синтеза хранятся под его lock. Downmix в HAL-колбэках (звук приложений
и микрофон) не выделяет память: копирует через буфер, созданный до запуска колбэка (`AudioRules.DownmixScratch`).

0.1.18 (2026-11-28): перевод звонков на английском языке (`EN ⇄ RU` наравне с `PT-BR ⇄ RU`) и сборка `.dmg` без
предупреждения Gatekeeper на контейнере образа. В `segment_rules.t27` добавлен `SG_LANG_EN_US` (`en-US` через
`SpeechTranscriber`), в `voice_rules.t27` и `Specs/tables/ponte_tables.py` — `VO_LANG_EN_US` с приоритетными голосами
`Samantha`/`Evan`/`Alex`, в `lane_rules.t27` — `ln_dir_source_for`/`ln_dir_target_for` (`LN_LANG_EN_US`), в
`ui_rules.t27` — `UI_BTN_CALL_LANG`. В интерфейсе и конвейере добавлены переключатель языка звонка `PT-BR | EN`,
проверка модели `en-US` и языковых пар `EN ⇄ RU` в мастере настройки, выбор голоса `en-US` и тестовая фраза в
настройках, а также поддержка `en-US` в `TranslationLane`, `ClaudeTranslator`, `CallAnalyst`, `TranscriptExporter` и
`SpeechProbe`. Скрипт `scripts/make-dmg.sh` собирает неподписанный контейнер `.dmg` с ad-hoc подписанным `Ponte.app`,
симлинком `Applications` и памяткой `КАК УСТАНОВИТЬ.txt`.

0.1.19 (2026-11-29): распознавание установленного драйвера BlackHole до перезапуска `coreaudiod`, встроенная
установка/перезапуск звуковой службы macOS в один клик и динамическое подключение вывода во время звонка. В
`device_rules.t27` добавлены `dv_ends_with_row_ci`, `dv_is_blackhole_driver`, `dv_has_blackhole_driver` и проверка
официального пакета `dv_blackhole_pkg_ok` (`DV_BLACKHOLE_PKG_BYTES = 103021`); в `ui_rules.t27` — состояния
`UI_BH_MISSING` / `UI_BH_NEEDS_RELOAD` / `UI_BH_READY`, действия `UI_BHA_*` (`ui_blackhole_action`) и автоскрытие
предупреждения `ui_blackhole_banner_clears`. В `PonteAudio`: `BlackHoleCheck.isDriverOnDisk()`, `verifyPackage(at:)`,
`installAndReload()`, `reloadCoreAudio()`, наблюдение `kAudioHardwarePropertyDevices` и
`kAudioHardwarePropertyServiceRestarted` в `CoreAudioDeviceCatalog`, `AppAudioTapSource` и `MicSource`. В `PonteApp`:
`TranslationLane.setPlayer(_:)` подхватывает появившийся BlackHole на лету и снимает баннер `BAN_NO_BLACKHOLE`; в мастере,
настройках и «Перед звонком» добавлена встроенная кнопка установки/перезапуска звука (плюс «Открыть настройки» для
Универсального доступа).

0.1.20 (2026-11-29): автоматическая подготовка моделей речи и языковых пакетов Apple по умолчанию, кликабельный чип
«Модели» с понятной причиной и защитой баннера отсутствующих пакетов. В `ui_rules.t27`: коды состояния `UI_MOD_*`,
`ui_models_issue`, `ui_models_issue_light`, `ui_models_issue_step`, `ui_auto_prepares_speech`, `ui_auto_downloads_packs`
и `ui_listener_banner_guarded` (не перетирает активный баннер ошибки через 3 с после «Старта»). В `PonteApp`:
автоматическая подготовка активных моделей речи (`[callLanguage, .ru]`) при запуске, смене языка и закрытии мастера,
автоматический запрос недостающих языковых пакетов Apple через `.translationTask` в `MainView` и `SetupWizardView`
(плюс кнопка «Скачать недостающие пакеты» и «Скачать сейчас» на баннере `BAN_NO_PACKS`), кликабельный `StatusChip`
для «Модели» и «BlackHole» с прямым переходом к исправлению.

0.1.21 (2026-11-29): нейросетевая озвучка Supertonic 3 (MIT, 44,1 кГц, 10 голосов `F1–F5` / `M1–M5`) для `en-US`, `ru-RU`
и `pt-BR` через `sherpa-onnx v2.0.3` C API (`dlopen` с автоскачиванием ~123 МБ при первом запуске и полным fallback
на `SystemSpeechSynth`). В `voice_rules.t27`: `VO_QUALITY_NEURAL`, `vo_supertonic_sid`, `vo_is_neural_voice`,
`vo_neural_gender`, `vo_supertonic_preferred_index`, `vo_supertonic_threads`, `vo_supertonic_speed_milli`,
`vo_use_neural_voice` и `vo_supertonic_archive_ok`; в `ui_rules.t27`: `ui_auto_downloads_neural_voice`. В `PonteSpeech`:
`SupertonicRuntime`, `SupertonicModelStore`, `PonteSpeechSynth` и обновление `SpeechProbe`; в `PonteApp`: интеграция в
`AppModel`, статус/загрузка/прослушивание голосов в `SettingsView` и неблокирующий статус в `SetupWizardView`. В сборке:
`scripts/fetch-sherpa-onnx.sh`, `com.apple.security.cs.disable-library-validation` и подпись `Frameworks/*.dylib` в
`bundle.sh` / `make-dmg.sh`.

0.1.22 (2026-11-29): оформление Zen Design и светлая/тёмная темы из `t27os` (`TH_T27` / `TH_PAPER`). В `ui_rules.t27`
перенесены состояния темы, роли RGB-палитры, прозрачность стёкол с доступностью (Reduce Transparency / Increase
Contrast), геометрические токены Zen и проверка контраста `ui_luma` (`ui_valid_theme_pref`, `ui_resolved_theme`,
`ui_next_theme_pref`, `ui_theme_pill_icon`, `ui_theme_rgb`, `ui_theme_alpha_permille`, `ui_luma`). В `PonteApp` добавлены
`ZenTheme.swift` (`ZenPalette`, `ZenWindowBackground`, `ZenHairline`, `ZenActionButtonStyle`, `ZenGhostButtonStyle`,
`ZenPillToggleStyle`, `ZenThemePillButton`), сохранение `PrefKey.theme`, наблюдение за системной темой и опциями
доступности macOS в `AppModel`, переключатель темы на панели инструментов и в меню «Вид», выбор темы в настройках и
единый Zen-стиль всех окон, листов и плавающих субтитров.

Swift-фасады: в каждом модуле один файл правил (`PonteAudio/AudioRules.swift`, `PonteSpeech/SpeechRules.swift`,
`PonteApp/AppRules.swift`). Пока C не готов, фасад содержит чистый Swift. При сведении тела фасадов
заменяются вызовами C из `PonteSpecs`, а Swift-версии уходят в тесты как оракул для сравнительных тестов (как в DiskBloom).

## Владение модулями (параллельная работа)

| Папка | Владелец | Что внутри |
|---|---|---|
| `Specs/`, `Sources/PonteSpecs`, `Tests/PonteTests/SpecsTests.swift` | агент «t27» | спеки, generate.sh, сгенерированный C, тесты спек |
| `Sources/PonteCore` | ведущий | контракты (`Contracts.swift`). Агенты не правят, а предлагают изменения в отчёте |
| `Sources/PonteAudio` + `Sources/AudioProbe` | агент «audio» | каталог устройств, `AppAudioTapSource` (по bundle ID / весь звук), `AudioAppCatalog` (кто сейчас звучит), `MicSource`, `FileSource`, `DeviceAudioPlayer`, `BlackHoleCheck` |
| `Sources/PonteSpeech` + `Sources/SpeechProbe` | агент «speech» | `AppleTranscriber`, `AppleTranslator`, `ClaudeTranslator`, `SystemSpeechSynth` |
| `Sources/PonteApp`, `Resources/`, `scripts/` | агент «app» | SwiftUI-приложение, конвейер `TranslationLane`, мастер настройки, оверлей субтитров, сборка .app |
| `Tests/PonteTests` | каждый — свой файл `<Module>Tests.swift` | |
| `Package.swift` | ведущий | правку не делать; нужна зависимость → написать в отчёте |

Правила для всех агентов:
- Собирать только со своим каталогом сборки: `swift build --scratch-path .build-<agent>`.
  Общий `.build` одновременно блокирует SwiftPM.
- Не трогать чужие папки. Не делать `git commit`. Ведущий коммитит сам.
- Секреты не печатать и не записывать в файлы.
- TCC (микрофон, запись звука, распознавание): если macOS показала запрос или отказала —
  сообщить, что именно нужно разрешить, и не повторять запуск в цикле.
- В конце отчёт: что сделано, команды проверки и их вывод, что не проверено, какие правки контрактов нужны.

## Публичный API модулей (агент app пишет против него сразу, до готовности модулей)

PonteAudio:
- `public final class CoreAudioDeviceCatalog: AudioDeviceCatalog { public init() }`
- `public final class RunningAudioAppCatalog: AudioAppCatalog { public init() }`
- `public final class AppAudioTapSource: AudioSource { public init(target: CaptureTarget) }`
  — после закрытия и нового запуска программы переподключается сама.
- `public final class MicSource: AudioSource { public init(device: AudioDevice?) }` (nil = системный по умолчанию)
- `public final class FileSource: AudioSource { public init(url: URL, realtime: Bool) }` — для тестов и демо
- `public final class DeviceAudioPlayer: AudioPlayer { public init(device: AudioDevice?) }`
- `public enum BlackHoleCheck { public static func find(in catalog: AudioDeviceCatalog) -> AudioDevice? }`

PonteSpeech:
- `public final class AppleTranscriber: Transcriber { public init(language: Lang) }`
  (pt-BR → SpeechTranscriber, ru-RU → DictationTranscriber)
- `public final class AppleTranslator: Translator { public init() }` — если языковой пакет не скачан,
  `prepare` бросает `PonteSpeechError.translationAssetsMissing(from:to:)`; скачивание делает UI через `.translationTask`.
- `public final class ClaudeTranslator: Translator { public init?(keychainItem: String = "ponte-anthropic-key", model: String = "claude-haiku-5-5") }`
  — nil, если ключа нет.
- `public final class SystemSpeechSynth: SpeechSynth { public init(voiceIdentifiers: [Lang: String] = [:]) }`
  и `public static func voices(for lang: Lang) -> [SpeechVoice]` (`SpeechVoice`: id, name, quality).
- `public enum PonteSpeechError: Error`.

Если реальная реализация требует другой сигнатуры — агент модуля пишет это в отчёте, ведущий согласует.

## Приложение (UX)

- Главное окно, две колонки:
  - Сверху выбор источника: «Zoom», «Chrome (Meet)», «Telegram»… или «Весь звук Мака».
  - «Они → по-русски»: крупный русский перевод, под ним серым оригинал pt-BR, живой volatile-текст.
  - «Я → по-португальски»: распознанный русский и pt-BR перевод; индикатор «говорит в звонок».
    Внизу поле для текста (владелец, 2026-10-13): вставить или написать по-русски, «Сказать» (⌘↩; ↩ — новая строка).
    Текст идёт тем же путём, что сказанная фраза (перевод с контекстом → голос → BlackHole), без клавиши push-to-talk;
    на паузе голоса перевод только показывается. Строка помечена значком клавиатуры; «Сказать заново» повторяет и её.
- Верхняя строка состояния: звук источника ✓/✗, микрофон ✓/✗, BlackHole ✓/✗, модели ✓/✗, задержка последней фразы.
- Кнопки: Старт/Стоп, «Пауза голоса в звонок» (пауза исходящего), «Сказать заново» последнюю фразу.
- Режим исходящего: «Авто» (фраза закончилась → перевод → голос) и «Push-to-talk»
  (удерживать клавишу; глобальная горячая клавиша по умолчанию Right Option).
- Настройки: устройства (мой микрофон, мои наушники, вывод в звонок = BlackHole), голос pt-BR, голос ru,
  озвучка русского в наушники (выкл. по умолчанию), переводчик (Apple / Claude), глоссарий (имена, термины).
- Плавающая панель субтитров поверх окна звонка (`NSPanel`, всегда сверху, полупрозрачная).
- Мастер первого запуска: разрешения, скачивание моделей и языковых пакетов, проверка BlackHole,
  инструкция «как выбрать микрофон BlackHole» для Zoom, Meet, Telegram, WhatsApp, тестовая фраза в BlackHole.
- «Перед звонком» (владелец, 2026-10-13): лист при каждом запуске (галочка «Показывать при запуске»; кнопка
  на панели и пункт меню «Звонок»). Живые статусы раз в секунду: слушает ли звонилка BlackHole 2ch или настоящий
  микрофон (объекты процессов Core Audio, входная область), включённый микрофон в Meet и расширения-переводчики
  (напоминания), наушники, микрофон Ponte («Автоматически»: гарнитура, если звук идёт в неё, иначе микрофон
  MacBook). Во время звонка красный статус «Meet слушает BlackHole» повторяется красным баннером.
- После звонка: экспорт стенограммы Markdown (время, направление, оригинал, перевод)
  в `~/Documents/Ponte/YYYY-MM-DD-HHMM.md`.
- Анализ звонка ИИ (владелец, 2026-10-13). Настройки → «Анализ звонка»: сервис (Z.ai GLM, DeepSeek или свой
  OpenAI-совместимый), базовый URL и модель (по умолчанию из спеки), API-ключ только в связке ключей
  (`ponte-analysis-<id>`), «Проверить», переключатель «Анализировать звонок» (включается сам, когда ключ сохранён).
  Во время звонка агент раз в 2 минуты отправляет новые реплики (кто говорил, оригинал, перевод) и ведёт заметки;
  ошибки видны тихой строкой, без окон. После «Стоп» и по кнопке «Отчёт по звонку» — отчёт: кратко, участники,
  важные данные, договорённости, задачи, открытые вопросы, риски, следующие шаги. «Сохранить в TXT» →
  `~/Documents/Ponte/Ponte-report-YYYY-MM-DD-HHmm.txt` (шапка, отчёт, вся стенограмма).
  Ключ привязан к адресу и уходит только туда; http:// только для этого Мака; оборванный ответ сервиса не берётся;
  несохранённый отчёт пишется в файл перед новым звонком и при выходе, выход ждёт отчёт в работе до 10 с.
- Русские в звонке (владелец, 2026-10-13). Кнопка «Русские в звонке»: «Создать код» (12 знаков, только для русских,
  на один звонок, не хранится), «Подключиться». Русские слышат друг друга своими голосами без перевода, португалец нет:
  голос идёт мимо звонка через сервер связи `relay/` (Railway), зашифрован AES-GCM ключом из кода (PBKDF2).
  До 6 человек; полная комната — повтор каждые 15 с. С наушниками голос уходит русским, когда владелец говорит
  (детектор голоса, не шум комнаты); без наушников — только с зажатой клавишей. Каждый Ponte объявляет, когда говорит
  в звонок, и другие Ponte не переводят этот голос обратно; времена считаются по своим часам. Если сервер видит больше
  подключений, чем объявившихся Ponte, панель предупреждает.

- Камера в Meet (владелец, 2026-10-15). Кнопка «Камера в Meet»: свет (яркость, контраст, тени), цвет (оттенок,
  насыщенность), кадр (приближение до 3×, сдвиг, зеркало), готовые настройки. Встроенная камера не даёт программам
  экспозицию и баланс белого, эффекты macOS действуют отдельно для каждой программы, поэтому картинку меняет расширение
  Ponte Camera для BrowserOS: подменяет видеодорожку getUserMedia в Meet и рисует кадр шейдером. Все числа — из
  camera_rules.t27 (тот же C, собранный в WebAssembly). Связь с Ponte только через 127.0.0.1:47839 и только с Origin
  расширения. Установка один раз: «Папка расширения» → chrome://extensions → «Загрузить распакованное».
  0.1.14 (2026-10-15, после ошибок расширения у владельца): кадр, который не удалось нарисовать, уходит в Meet живым
  и необработанным (не чёрным); исходный кадр закрывается только после готовой копии и никогда не отдаётся закрытым;
  рендереры по очереди (WebGL2 с холста — финальная проверка на M4/Metal и SwiftShader → WebGL2 через ImageBitmap
  (запасной: на обоих VideoFrame из него не создаётся) → 2D только для кадра без цвета; рендерер, ещё не рисовавший
  на странице, получает одну попытку, новая дорожка начинает с последнего рисовавшего), повторы и отказ на 30 с — по
  camera_rules.t27; статус «обработанная» только после нарисованного кадра, иначе «как есть» или «без обработки» с
  этапом и ошибкой браузера; без Ponte последние настройки работают, связь восстанавливается сама (с открытым Meet —
  до 30 с). Вкладка Meet, которая перезагрузилась или ушла с Meet, сразу перестаёт считаться (pagehide); упавшая —
  когда истечёт аренда её отчёта (90 с, отчёт повторяется каждые 20 с). Решения релея (`relay/`) — в relay_rules.t27
  (WebAssembly), протокол, методы HTTP и лимиты прежние. На камере владельца (BrowserOS neo, M4) 0.1.14 проверена diagnose (PASS);
  в живом звонке Meet ещё не проверена.

## Критерии готовности

1. `swift build` и `swift test` зелёные; `scripts/bundle.sh` собирает `dist/Ponte.app`,
   подписанную стабильной подписью «Apple Development» (иначе ad-hoc), чтобы разрешения TCC не слетали.
2. Офлайн-тест входящего канала: фраза pt-BR из `fixtures/` (сгенерирована `say -v Luciana`)
   через `FileSource` → русский текст за ≤ 2 с после конца фразы.
3. Офлайн-тест исходящего канала: русская фраза (`say -v Milena`) → pt-BR голос в WAV-файл и/или в BlackHole.
4. Живой тест захвата: `afplay` играет pt-BR фразу, process tap ловит именно этот процесс, русский текст появляется.
   Отдельно: звук из браузера (helper-процессы Chrome/Safari) ловится по bundle ID родителя.
5. Живой тест со звонком (с владельцем; Zoom или любая звонилка): собеседник говорит → русские субтитры;
   владелец говорит → собеседник слышит pt-BR.
6. Задержка (конец фразы → перевод на экране) записывается в лог и видна в UI.
