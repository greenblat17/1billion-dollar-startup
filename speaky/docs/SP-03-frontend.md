# SP-03 — Speaky Frontend Architecture & UI Specification v2.0

**Дата:** 2 января 2027 · **Статус:** архитектурный baseline, синхронизированный с Product Specification v6.0 и SP-02 v2.0. Новые технические уточнения обозначены SHOULD/BASELINE; точные wire schemas, технические эксперименты и приёмка реализации открыты.

**Источники:** Product Specification v6.0 (включая Student Assessment & Scoring Model и Voice Assessment Rubric), SP-02 *Speaky Core Architecture* v2.0, SP-03 v1.1 и [«Планирование архитектуры Frontend»](https://chatgpt.com/c/6b182754-9404-83eb-b64b-56f6647c57f2). SP-01 v2.2 и SP-04 v1.1 являются историческим baseline для сохранённых голосовых контрактов; действующие синхронизированные документы — SP-01 v3.0 и SP-04 v1.2. FE-ADR-001–095 сохраняются в приложении A как исходные решения, изменения к ним — в приложении C. История межсервисных изменений — §10.

**Как читать.** **MUST** обозначает согласованное правило. **BASELINE** обозначает отправную точку для проверки или конкретизации. **SHOULD** обозначает предлагаемое техническое оформление согласованного поведения, не новый утверждённый продуктовый контракт. **TBD** обозначает вопрос, ожидающий решения. **SPIKE** обозначает проверяемую гипотезу. **DEFERRED** обозначает перенос в другую спецификацию. Диаграммы и логические поля показывают согласованную семантику. Протоколы readiness и End определены в §§5–6; точное wire-оформление OpenAPI и механизмы SDK требуют реализации и проверки.

## 1. Product scope и границы

Speaky открывает Telegram Mini App в двух независимых сценариях: учебный кабинет (Roadmap, Grammar/Vocabulary exercises, AI Tutor, Student Assessment) и конкретный пробный или регулярный голосовой урок. Для голосового сценария: Вход осуществляется из подтверждения записи, сообщения о переносе или напоминания за 24 часа или 5 минут. URL содержит `lesson_id`. Учебный кабинет доступен отдельно от ссылки на звонок. SHOULD: отдельная постоянная кнопка в боте и ссылка из результата Trial; точное оформление входа остаётся TBD. Открытие кабинета не открывает урок и не запрашивает микрофон. Устаревшая ссылка сохраняет привязку к исходному уроку. Открытие страницы запрашивает контекст и оставляет микрофон выключенным до явного действия. Знакомство, бронирование, расписание, предложение подписки, оплата и обычный текстовый диалог остаются в Telegram; Roadmap доставляется после Trial и доступна также в кабинете. Homework и Listening отложены после MVP. Регулярные уроки по-прежнему проходят по расписанию, без спонтанных звонков. Голосовая практика не блокируется прогрессом упражнений. Roadmap доступна бесплатно после выдачи; выполнение упражнений и учебный чат по подписке. Core проверяет доступ при каждой защищённой операции.

**MUST.** Frontend ведёт интерфейс, локальный голосовой lifecycle и UI выполнения учебных задач. Core владеет Roadmap, Knowledge Status, Problem Score, составом и порядком Tasks, проверенными результатами, правами доступа и Student Assessment. Agent генерирует педагогический ответ в контекстном чате в рамках контракта Core; не управляет Roadmap и не выставляет итоговые баллы. Frontend ничего из этого не рассчитывает как бизнес-истину. Core определяет допуск, статус, исход и права на Join/Resume. Agent Service владеет учебным Workflow, состоянием агента и учебным таймером. LiveKit передаёт аудио и управляет техническим соединением. Trial и Regular имеют общий голосовой интерфейс, а тип и плановая продолжительность берутся из Core. Этапы, оценки, задачи, субтитры, транскрипция и учебный прогресс во время разговора скрыты.

Целевые платформы MVP — Telegram на iOS, Android, macOS, Windows и Linux. Реальная совместимость подлежит проверке. Telegram Web вне обязательного scope, самостоятельный браузер используется в development и testing.

## 2. UI/UX Specification

### 2.1. Навигация и экраны

Для конкретного урока сохраняется существующая точка входа. React выбирает голосовой экран по подтверждённому снимку и клиентскому lifecycle. Внутри voice flow маршрутизатор, отдельные URL для экранов и Telegram BackButton не требуются. Перезагрузка заново читает Core. Действие «Вернуться в чат» закрывает Mini App. Навигация кабинета описана в §2.4.

| Экран | Композиция и действия | Состояния |
|---|---|---|
| Preparation | Вертикальный центр. Статичный портрет, «Саша», указание «ИИ-репетитор», тип и плановая длительность текстом, статус доступности. Основная кнопка внизу | Начало и продолжение доступны по `can_join` и `can_resume`. Для слишком раннего входа показывается countdown с отключённой кнопкой. На `00:00` запрашивается снимок. Кнопку разрешает актуальный ответ Core. Отдельной аудиопроверки, выбора устройств и настроек нет. |
| Call | Постоянные зоны Lesson Header, Tutor Area и Call Controls. Вверху тип и elapsed timer. В центре крупный портрет, имя, текстовый статус и кольцо. Внизу круглые кнопки микрофона и завершения | Connecting и Reconnecting сохраняют композицию и заменяют устаревший статус агента. В Active показывается актуальный Agent State. Mute сохраняет приём звука и ход урока. Управление устройствами остаётся у ОС. |
| Completion | Символ исхода, крупный заголовок, подтверждённая фактическая длительность, следующий шаг и нижняя кнопка «Вернуться в чат» | Различает нормальное завершение, досрочное завершение и техническое прерывание. Если итог неизвестен, отображается состояние остановленного звонка без подтверждённого результата. Возврат доступен без ожидания постурочного анализа. |

Preparation показывает причину недоступности до допуска, в том числе отмену и закрытое окно. Completion показывает подтверждённый итог завершённого или окончательно технически прерванного урока. Серверный терминальный статус блокирует подключение и переводит lifecycle в `Ended`. Вид экрана для отмены и закрытого окна сохраняет согласованную UX-семантику недоступности. Таким образом, клиентский `Ended` и оформление Completion не образуют соответствие один к одному. Точная привязка кодов Core и результата к presentation остаётся предметом OpenAPI и Error Registry.

Ручной End требует подтверждения. Пока диалог открыт, звонок продолжается. После подтверждения микрофон и воспроизведение останавливаются сразу, включая End во время Connecting/Recovery. End означает завершение указанного Lesson. Если Core ещё не подтвердил фактический старт, это отмена до начала с итогом Cancelled без расхода Trial; применяется существующее отображение недоступности, новый экран не вводится. Естественное завершение агентом показывается по Core Snapshot без диалога. Системное предупреждение о закрытии включается во время звонка там, где Telegram его поддерживает. Подтверждённое закрытие звонка выражает Stop Intent. Возможность зафиксировать его при закрытии зависит от WebView. Потеря WebView сама по себе служит сигналом для серверного восстановления, поскольку доставка End при закрытии может быть неизвестна. При открытом диалоге подтверждения отмена сохраняет звонок. Закрытие Preparation до попытки Join не меняет урок.

**BASELINE для сообщения об исходе.** После завершённого Trial сообщаем о дальнейших шагах по подготовке Roadmap в Telegram. После завершённого Regular сообщаем об обработке результатов и возможности продолжить общение в чате; актуальная оценка и Roadmap доступны в кабинете после обработки Core. Не обещаем немедленного изменения оценки и не блокируем выход из звонка. При досрочном завершении явно обозначаем исход, при техническом прерывании объясняем причину и направляем в чат. Конкретные формулировки зависят от подтверждённого Core результата и финального UI copy.

### 2.2. Визуальная система

**MUST.** Premium Minimalism, единая тёмная тема независимо от Telegram, преимущественно монохромная палитра и функциональный цвет. Саша представлен одним реалистичным статичным портретом во всех каналах. Анимация лица, видео, lip-sync и выбор персонажа вне MVP. Сан-Франциско используется как системный шрифт на iOS/macOS. На Android/Windows/Linux используется поставляемый с приложением Inter. Файлы SF Pro и внешний font CDN в сборку не входят. Для таймера используются табличные цифры. Иконки — Lucide.

| Design tokens | BASELINE |
|---|---|
| Цвет | Background `#111111`, Surface `#242424`, Border `#404040`, Primary Text `#F5F5F5`, Secondary Text `#A3A3A3`, Destructive `#DC3838`, Success `#22C55E`, Warning `#F59E0B` |
| Типографика, размер × вес | Таймер 40 × 500, имя 28 × 600, заголовок 24 × 600, кнопка 16 × 600, основной текст 16 × 400, вторичный 14 × 400, вспомогательный 12 × 400 |
| Отступы | Шаг 4 px. Шкала 4, 8, 12, 16, 24, 32, 48, 64 px. Горизонтальные поля 24 px |
| Радиусы | 8 px для вторичных элементов, 16 px для основных кнопок, 24 px для диалогов, full (999 px) для круглых элементов |
| Размеры | Аватар 120 px на Preparation и 160 px на Call. Символ результата 96 px. Call control 64 × 64 px, иконка 28 px, высота основной кнопки 56 px. Любая интерактивная зона минимум 44 × 44 px |
| Motion | Нажатие 100 мс, цвет микрофона и fade текста 150 мс, fade экрана и fade/scale диалога 200 мс, цикл подключения/восстановления 1 500 мс |

Токены централизованы в CSS Custom Properties. Анимации реализуются CSS и не задерживают действия или остановку аудио. Listening — статичное кольцо, Thinking — плавный цикл, Speaking — пульсация по уровню удалённого трека Саши, Connecting/Reconnecting — индикатор соответствующей операции. Без достоверного Agent State кольцо нейтральное. При отсутствии уровня аудио используется нейтральное кольцо с подтверждённым текстовым статусом. В Ending анимация прекращается. **BASELINE** для кольца — до 30 FPS, масштаб 1.00–1.16, прозрачность 40–100%, сглаживание 100 мс. Таймер статичен между обновлениями. Для `prefers-reduced-motion` предусмотрена статичная индикация.

Адаптивность голосового интерфейса — одна мобильная вертикальная композиция до 480 px шириной, portrait и landscape. Кабинет наследует токены и accessibility, но поддерживает широкую композицию с учебным чатом (§2.4–2.6). Учитываются safe areas и доступная высота. При недостатке места уменьшаются отступы и портрет, сохраняя зоны нажатия. При запуске запрашивается fullscreen, при отсутствии поддержки используется Expanded Mode. Оболочка Telegram тёмная, ориентация свободная. Во время звонка вертикальные жесты сворачивания отключаются там, где это возможно. Размер окна и fullscreen не перезапускают Room или таймер. Базовая доступность включает текстовые статусы, разборчивые размеры, контраст и поддержку reduced motion. Проверка цветов, шрифтов, устройств, финального портрета, символов и текстов остаётся открытой.

### 2.3. Ошибки и пользовательское восстановление

Используются Inline Error, Recovery State и Blocking Error. Ошибки остаются в контексте экрана. Toast, отдельный маршрут ошибки, HTTP-код и stack trace не используются для объяснения результата ученику.

| Сценарий | BASELINE отображения и действие |
|---|---|
| Отсутствует или невалиден ID | «Не удалось открыть урок» → вернуться в чат |
| Недействительная или истёкшая авторизация | Открыть урок заново из чата с Сашей |
| Нет доступа или запись отсутствует | Одинаковое «Этот урок недоступен» → вернуться в чат |
| Ошибка сети, таймаут, Core недоступен, некорректный ответ при входе | «Не удалось загрузить урок» → ручной повтор |
| Рано, Join, Resume | Countdown, «Начать урок» или «Продолжить урок» по данным Core |
| Закрытое окно, отмена, нет подписки, недоступен Trial или Resume | Причина на Preparation → вернуться в чат |
| Временная недоступность | «Сейчас не удаётся подключиться» → повторить, если допустимо |
| Микрофон отклонён, заблокирован, не найден или недоступен | Указать причину и предложить повтор. При подтверждённой блокировке указать настройки устройства или Telegram. Если причина неразличима, использовать нейтральный текст |
| Ошибка Join, LiveKit, публикации, запуска агента, readiness или autoplay | Указать этап или причину на Preparation, освободить ресурсы, после отправленного Join свериться с Core. Повтор только вручную и по разрешению Core |
| Потеря связи в Active | Recovery State на Call для штатного LiveKit Reconnect. Невосстановимая существенная ошибка → остановка локального аудио, cleanup и сверка |
| End выполняется, принят, не подтверждён | «Завершаем урок…» при ожидании. При неизвестном результате — «Звонок остановлен» и возможность повторить допустимый End с прежним ключом. После подтверждённого принятия — возможность выйти без повторного End |
| Критическое падение приложения | Общий аварийный экран, Emergency Cleanup и диагностика. Бизнес-End из-за исключения не инициируется |

### 2.4. Учебный кабинет: entry points, навигация и Roadmap

**MUST.** Один продукт и одна персона Саши; два независимых сценария Mini App. Кабинет не является Preparation звонка и не меняет его статус. Deep link с lesson_id сохраняет существующую семантику; вход в кабинет не требует lesson_id. SHOULD: явный launch mode (lesson/cabinet) или отсутствие lesson_id в отдельной канонической ссылке на кабинет; невалидный lesson link никогда не интерпретировать как кабинет. Точный формат launch URL согласовать с Core/Telegram. Новый router/framework не требуется: состояние экрана кабинета и scoped task_id достаточно для MVP, навигационные детали — BASELINE.

| Экран / область | Содержание и действия | Состояния |
|---|---|---|
| Learning Home / Roadmap | Текущая цель, целевой уровень, Overall при наличии, три Skill Scores, рекомендованная следующая доступная задача; полный упорядоченный путь до цели, история; ближайший урок или переход в Telegram для расписания | Loading, Not Ready (Trial/генерация Roadmap), Ready, Partial Update, Empty, Error; права на упражнения отдельно |
| Roadmap task row | Название Topic, Skill, CEFR, причина включения (новый материал / выявленная проблема / оба), статус, число пройденных из 5 | Available, blocked по prerequisite, completed, excluded, paid access required; не вычислять доступность из CEFR |
| Task / Theory | Topic, опциональный материал и примеры, CTA «Начать упражнения»/«Продолжить» | Content pending/ready/failed; заблокировано/исключено/история, сохранённый набор |
| Exercise | Промпт, компонент формата, поле ответа или варианты, «Проверить», «Не знаю», ход 1–5, AI Tutor | Answering, Checking, Feedback, failure, stale/access changed; результат с сервера |
| Task Result / History | Завершение, точность самостоятельных ответов при наличии, список ошибок и добровольное повторение, следующий рекомендованный шаг / Roadmap | Completed или Excluded (не равнозначны), read-only history |
| Assessment | Overall Score и CEFR, Grammar, Vocabulary, Speaking, пояснение вклада голосовой практики и упражнений | Full, Preliminary, Insufficient Evidence, processing/retry; без выдуманных чисел |

Roadmap отображает порядок Core (prerequisites → CEFR → подтверждённые проблемы того же уровня → релевантность → стабильный порядок). Не перестраивает его по клиентской оценке. Рекомендация одна, но можно открывать любую доступную Learning Task. Неизвестная тема curriculum-driven не называется ошибкой. Обязательные prerequisites только внутри Skill; при возврате проблемы зависимые Tasks могут блокироваться с сохранением прогресса. Объяснить, какую доступную предпосылку нужно пройти. Не блокировать звонок, не требовать регулярного чередования. Когда все необходимые задачи выполнены/исключены, показать отсутствие текущих заданий и возможность продолжать разговорную практику через расписание, не автоматически присваивать цель.

**Доступ.** Бесплатно показать выданную Roadmap и сохранённый учебный результат; при отсутствующей подписке показать предложение продолжить через Telegram, не отправлять open/start/submit/tutor автоматически. Точная детализация read-only history и доступ к ранее выданному материалу — по capabilities Core; не раскрывать приватные ответы. При истечении подписки в ходе упражнений остановить новые защищённые операции и сохранить подтверждённый прогресс. Уже начатый голосовой урок по существующим правилам продолжается. Статус оплаты только из Core; никакого отдельного checkout в кабинете.

**BASELINE UX.** На мобильном — один основной столбец, прокручиваемая Roadmap, компактный заголовок, возврат к списку без потери серверного прогресса. На широком экране — учебная область и контекстная панель Саши справа, на узком — открываемая панель/отдельный слой чата; закрытие чата не закрывает задачу. Порог ширины определить по фактической доступной ширине WebView и проверке читаемости; не задавать новый дизайн-токен без проверки. Safe areas, экранная клавиатура и landscape не скрывают поля/feedback. Существующий call UI остаётся отдельным полноэкранным flow; закрытие кабинета не создаёт Stop Intent. Не открывать голосовой Room при навигации кабинета. Если требуется перейти к активному уроку, использовать существующий разрешённый lesson entry/resume, не обходить readiness/End. Не добавлять отдельный web dashboard вне Telegram.

### 2.5. Learning Task Execution: контракт интерфейса

Одна Learning Task на Grammar/Vocabulary Topic; ровно пять упражнений, опциональная Theory, общий AI Tutor. Content создаётся целиком при первом открытии (явная мутация), не при чтении Roadmap и не по одному на каждый шаг. Пока ожидается генерация — экран загрузки с возможностью вернуться; ошибка — контекстный повтор, без частичного набора. Канонический набор сохраняет идентичность, порядок и содержание на протяжении задачи. Opening/reading Theory не начинает Task и не начисляет прогресс.

| Format (Product §16.2) | UI / способ ответа |
|---|---|
| Grammar: Multiple Choice | выбор одного допустимого варианта; проверка после явного submit |
| Grammar/Vocabulary: Fill in the Blank | ввод формы/слова в предусмотренные позиции или выбор согласно схеме |
| Grammar: Sentence Correction | исправленная фраза текстом |
| Grammar: Sentence Construction | самостоятельное предложение по prompt |
| Grammar: Translation | текстовый перевод с целевой конструкцией |
| Vocabulary: Meaning Recognition | выбрать значение из вариантов |
| Vocabulary: Word Recall | вспомнить и ввести слово/выражение |
| Vocabulary: Contextual Use | употребить слово в собственном высказывании |

Форматы — фиксированные UI-компоненты и типизированный input schema, а не произвольный HTML/JS от LLM. Конкретный состав и progression recognition → independent use определяет Core при generation, нет жёсткого соответствия «позиция → формат». SHOULD: реестр renderer по discriminator; незнакомый формат или невалидный input schema — безопасная ошибка с повторным чтением, не подмена задания. Grammar/Vocabulary могут использовать общие primitives. Listening, Speaking exercises, gamification и старые Teaching Stages не входят в MVP.

1. Ученик открывает доступную Task, получает неизменяемый Exercise Set и Theory; может сразу начать первое/следующее непройденное упражнение.
2. При фактическом старте — отдельная команда start (или предусмотренный Core атомарный старт при ответе). Только просмотр не считается стартом. In Progress после подтверждения Core.
3. Пользователь вводит ответ или нажимает «Не знаю». Закрытие без ответа не означает ошибку. Пока проверка pending, не переходить к следующему как к пройденному, отключить повторный submit этой операции; draft и состояние ожидания локальны.
4. Core проверяет закрытый ответ детерминированно, открытый — с LLM по критериям целевой способности. UI принимает канонический verdict, не проверяет совпадение строк локально. При ошибке — исходный ответ, допустимый правильный вариант и объяснение; при успехе — короткое подтверждение. Равнозначные ответы должны приниматься; ошибку вне целевого умения не считать автоматически ошибкой задания.
5. После сохранённого checked result доступны «Далее», AI Tutor и возврат в Roadmap. Ошибка не блокирует следующий шаг. Показатель прохождения — число уникальных проверенных из пяти, а не балл знания. После пятого Core атомарно устанавливает Completed, Known и P=20, независимо от точности, обновляет Roadmap и пересчитывает фактический Exercise Bonus.
6. Result даёт возможность добровольно повторить ошибки; исходный независимый результат и завершение неизменны. Повтор того же задания не создаёт независимого свидетельства. Если тема позже снова требует работы, новая Task имеет другой ID и новый набор.

| Результат | Пройдено | Вклад в Exercise Assessment |
|---|---|---|
| Первый самостоятельный успех | да | 1 |
| Первая самостоятельная ошибка / «Не знаю» до помощи | да | 0 |
| Ответ после раскрытия решения, без самостоятельной попытки | да | нет самостоятельного свидетельства |
| Исправление после feedback / повтор | не увеличивает счётчик повторно | прежний первый самостоятельный результат |
| Уход без checked result / failed grade | нет | нет |

**BASELINE presentation:** индикатор «2 из 5» или 40%; не смешивать с accuracy, Knowledge Status и Overall Score. Result показывает, например, «Пройдено 5 из 5; самостоятельно правильно 3 из 4» (одно выполнено с помощью); если независимых ответов нет, точность не определена, не 0% и не 100%. Core отдаёт канонические counts/flags. Если Task исключена во время работы, показать объяснение и возврат к плану; не отправлять оставшиеся ответы, не засчитывать Completed локально. При prerequisite block показать причину, при отменённой блокировке продолжить существующую Task. Если goal change восстанавливает прежнюю незавершённую задачу, использовать прежний набор и прогресс; knowledge-based exclusion или Completed при возврате проблемы → новая Task.

### 2.6. AI Tutor и Student Assessment

**AI Tutor.** Тот же Саша, общая личная/учебная память, контекст текущей Task/Topic/Exercise, Theory, ответ и feedback, Knowledge и Assessment, получаемый и ограничиваемый сервером. Помощь по правилу, примеры, подсказки, объяснение ошибки; не может менять программу, генерировать новые обязательные задания, завершать задачи или выставлять баллы. Обычный вопрос/теория не лишает самостоятельности. Только материальная помощь, раскрывающая ответ или существенную часть решения конкретного задания, учитывается как assistance. Core записывает подтверждённую помощь до предоставления ответа ученику; UI не определяет independence по факту открытия чата. Если проверка и подсказка пересекаются, серверное упорядочение определяет результат, ранее подтверждённая попытка не переписывается. SHOULD: при pending turn, относящемся к текущему exercise, не разрешать неоднозначную параллельную отправку до reconciliation. История scoped по Task, не второй отдельный репетитор. Не логировать текст. При занятом Agent (голос имеет приоритет) объяснить временную недоступность чата; обычные submit работают независимо. Чат не обязательный этап; без него доступно всё упражнение и feedback.

**Student Assessment.** Frontend читает готовые значения Core (Product §13, SP-02 §5.7), не реализует Voice Assessment Rubric, EMA, Problem Score или Exercise Bonus. В кабинете показываем Overall и Grammar/Vocabulary/Speaking с CEFR и score /100; Listening не имитируем. Voice Score — основа; Exercise Bonus только Grammar/Vocabulary, до +6 на навык, максимум +3 в Overall. Overall = 25% Grammar + 25% Vocabulary + 50% Speaking; Core сглаживает каждый Voice criterion 70/30, Overall повторно не сглаживается. При росте Voice Score бонус может уменьшиться, это не потеря пройденного материала. Completed при любой accuracy не означает повышение CEFR. Problem Score служит внутренней логике задач, не процент знания; SHOULD: не показывать его как пользовательскую оценку.

| Score display | CEFR label из Core |
|---|---|
| [0,10) | Pre-A1 |
| [10,25) | A1 |
| [25,40) | A2 |
| [40,60) | B1 |
| [60,80) | B2 |
| [80,90) | C1 |
| [90,100] | C2 |

Границы — внутреннее калибруемое соответствие Speaky, не официальный сертификат. Округление только presentation; не определять CEFR по округлённому числу. Если Core обозначил Preliminary, явно отметить предварительность; если skill не определён — «Пока недостаточно данных» без фиктивной шкалы/0; Overall неизвестен при отсутствии хотя бы одного Skill Score, предварителен при неполных критериях. Не подставлять preliminary CEFR в подтверждённый прогноз. Не обещать дату достижения цели без подтверждённых данных об уровне и интенсивности; справочные часы/прогноз/причина отсутствия — из Core. После урока отдельно показать обработку результатов, старый подтверждённый snapshot можно отобразить как последний доступный. Refresh при возвращении из звонка/Telegram, в foreground и после канонического результата. Не делать optimistic score increments.

### 2.7. Ошибки учебного кабинета

Используем существующие Inline/Recovery/Blocking patterns (§2.3), без новых toast/router error page.

| Причина | Поведение |
|---|---|
| Roadmap ещё не готова / частичное обновление | понятный статус; доступная подтверждённая часть видна, не показывать фиктивный пустой план; повтор чтения |
| Generation pending/failed | ожидание или возможность вернуться; повтор через canonical operation, не создать новый набор |
| Answer pending/unknown/failed | сохранить текущий контекст; запросить outcome и task snapshot; ручной допустимый повтор с прежним ключом, никогда не помечать pending как неверно |
| Excluded / prerequisite no longer Known | обновить Roadmap, объяснить причину, сохранить checked историю; не разрешать новый submit |
| Subscription expired / unauthorized | объяснить недоступность, перейти в Telegram; не терять подтверждённый прогресс, не раскрывать чужие ресурсы |
| Tutor unavailable / pending | контекстный индикатор и ручной повтор по canonical operation; не блокировать упражнения навсегда |
| Некорректный формат / DTO / stale revision | нейтральная ошибка, повтор чтения Core; не применять неподтверждённое состояние |


## 3. Архитектура компонентов

```mermaid
flowchart LR
    TG["Telegram"] --> TA["Telegram adapter"]
    UI["React screens and components"] --> H["Application hooks and selectors"]
    H --> LC["Lesson Coordinator"]
    H --> LS["LessonStore · Zustand"]
    LC --> SM["Typed State Machine"]
    SM -->|transition result| LC
    LC --> LS
    LC --> TA
    LC --> API["Core API adapter"]
    LC --> VC["VoiceClient"]
    VC -->|existing Room| RP["RoomContext.Provider · RoomAudioRenderer"]
    RP --> H
    VC <-->|media and SDK signals| LK["LiveKit"]
    API <-->|public HTTPS| CORE["Core"]
    CORE <-->|internal orchestration| AG["Agent Service"]
    CORE -->|Room and dispatch| LK
    AG <-->|voice pipeline| LK
    LC --> TEL["Telemetry adapter"]
    TEL --> IN["Protected Telemetry Ingress"]
    IN --> OO["OpenTelemetry · OpenObserve"]
```

| Область | Ответственность и контракт |
|---|---|
| `app/`, `config/env.ts` | Bootstrap, провайдеры, глобальная аварийная граница. Типизированная build-time Vite конфигурация проверяется при старте. Development, Testing, Production. |
| `screens/`, `components/` и `components/ui/`, `styles/` | Три голосовых экрана, экраны кабинета и базовые UI primitives. Компоненты получают props и callbacks, локальные состояния диалогов остаются в React. Прямых HTTP-запросов и владения Room в UI нет. |
| `lesson/` | Один независимый от React Lesson Coordinator на экземпляр приложения. Он выполняет initialization, join, resume, recovery, end и cleanup через адаптеры. Чистая State Machine принимает типизированные события, Zustand LessonStore хранит результат и валидный серверный снимок, hooks и selectors вычисляют представление. |
| `integrations/telegram/` | Однократная инициализация `@tma.js/sdk` и `@tma.js/sdk-react`, launch context, raw initData, feature detection и события оболочки. Эмуляция только в dev/test. |
| `integrations/core/` | OpenAPI в Git, `openapi-typescript` для генерации типов и `openapi-fetch` для транспорта. Нормализация ошибок и runtime validation на границе. Сгенерированные типы обновляются генератором, их актуальность проверяет CI. |
| `integrations/livekit/` | VoiceClient один владеет Room и локальным треком. `livekit-client` ведёт соединение и медиа. `@livekit/components-react` использует тот же Room через Provider, hooks и RoomAudioRenderer. Компоненты не меняют lifecycle Room при монтировании. |
| `observability/` | Типизированное структурированное логирование, best-effort доставка и read-only диагностика в dev/test. Отказ телеметрии не влияет на lesson lifecycle. |

Стек — React, strict TypeScript, Vite, Node.js LTS и pnpm. Client-side SPA, shadcn/ui + Base UI + Tailwind CSS, только нужные исходники UI в проекте. Согласованные границы и лёгкая модульная организация допускают развитие по мере появления функциональности. Не нужны Redux, XState, TanStack Query, Axios, отдельный BFF, Event Bus, универсальный orchestration framework или отдельная библиотека дизайн-системы. Версии фиксируются в `pnpm-lock.yaml` после проверки совместимости. CI устанавливает зависимости воспроизводимо. Существенные runtime-зависимости требуют согласования и проверки коммерческих лицензий.

### 3.1. Расширение компонентной архитектуры для Learning

SHOULD: лёгкий модуль `learning/`, а не отдельное приложение/сервис. Существующий Lesson Coordinator и VoiceClient не управляют задачами. Learning Coordinator (или эквивалентные application hooks/controller), LearningStore на Zustand, typed selectors и Core API adapter используют действующие технологические решения. Экраны презентационные. Новые зависимости не нужны; точные имена файлов BASELINE.

```mermaid
flowchart LR
  TG[Telegram launch] --> APP[App bootstrap / mode]
  APP --> VOICE[Existing lesson flow]
  APP --> LEARN[Learning screens]
  LEARN --> HOOK[Learning hooks / selectors]
  HOOK --> LC[Learning coordinator]
  LC --> LS[LearningStore]
  LC --> API[Existing Core API adapter]
  VOICE --> API
  API --> CORE[Core]
  CORE --> AG[Agent Tutor]
  LC --> TEL[Existing telemetry]
```

| Область (SHOULD) | Назначение |
|---|---|
| `learning/roadmap` | Read model, доступность, рекомендация и история; selectors без бизнес-сортировки |
| `learning/task` | open/start/submit, canonical outcome, resume/reconcile; generation/grade state отдельно от Task Status |
| `learning/exercises` | Renderers фиксированных formats, typed answer inputs, feedback, result и practice mode |
| `learning/tutor` | Scoped thread, history, turn operations; отображение серверного assistance, без хранения секретов/ответов для проверки |
| `learning/assessment` | read DTO и presentation, null/preliminary, refresh после учебных событий |
| `integrations/core/` | Те же сгенерированные OpenAPI types, auth и error normalization для voice и learning |

Не передавать frontend приватные expected answers/LLM criteria до допустимого feedback/help. Не использовать прямые Agent API/LiveKit для UI Tutor, не создавать отдельную клиентскую память или BFF. Модуль voice не зависит от learning; учебный кабинет не создаёт Room и не меняет voice lifecycle.


## 4. State Machine и синхронизация

| Домен | Источник истины | Примеры |
|---|---|---|
| Server State | Core | Lesson Status, availability, актуальная Voice Session, revision, подтверждённый результат |
| Media State | LiveKit SDK | соединение, опубликованный трек, фактическое состояние mute/playback |
| Agent State | Agent Runtime через LiveKit | Listening, Thinking, Speaking |
| Client Application State | Frontend | восемь состояний lifecycle, текущая операция и снимок |
| Local UI State | React | диалог, локальное состояние компонента |

Selectors чистые, без эффектов и отдельного сохранения производных данных. Приоритет представления **BASELINE** — подтверждённый итог Core, Ending, критическая ошибка, Reconnecting, Connecting, Active, Preparing, Initializing. Ограничения доступа могут показаться в Preparation. Актуальный Agent State показывается только при готовом Active. Громкость, mute и UI ticks не дают глобальных переходов. Высокочастотные обновления кольца и таймера локальны.

```mermaid
stateDiagram-v2
    [*] --> Initializing
    Initializing --> Preparing: valid nonterminal snapshot without stop intent
    Initializing --> Ending: accepted stop intent without terminal outcome
    Initializing --> Ended: terminal Core snapshot
    Initializing --> Error: initialization failed
    Preparing --> Connecting: allowed explicit Join or Resume
    Connecting --> Active: combined readiness confirmed
    Connecting --> Preparing: recoverable connection failure
    Connecting --> Error: blocking connection failure
    Active --> Reconnecting: connection or current readiness lost
    Reconnecting --> Active: readiness restored and snapshot reconciled
    Reconnecting --> Error: recovery exhausted or fatal error
    Connecting --> Ending: End confirmed
    Active --> Ending: End confirmed
    Reconnecting --> Ending: End confirmed
    Ending --> Ending: accepted pending or unknown
    Ending --> Ended: terminal Core snapshot
    Error --> Initializing: retry initialization where allowed
    note right of Ended
        Current terminal Core outcome has priority.
        Accepted Stop Intent restores Ending.
        Late events cannot reactivate the lesson.
    end note
```

| Из | Событие | В / guard |
|---|---|---|
| Initializing | `INITIALIZATION_SUCCEEDED` / `INITIALIZATION_FAILED` | Сначала Ended по терминальному snapshot, иначе Ending при принятом Stop Intent, иначе Preparing по валидному снимку; Error при сбое |
| Preparing | `JOIN_REQUESTED` / `RESUME_REQUESTED` | Connecting по соответствующему разрешению Core и явному действию |
| Connecting | `CALL_READY` / `JOIN_FAILED` | Active при готовности актуального подключения без End. При сбое cleanup и Preparing либо Error по контексту |
| Active | `CONNECTION_LOST` / потеря текущей readiness | Reconnecting в рамках LiveKit policy и повторного барьера |
| Reconnecting | `RECOVERY_SUCCEEDED` / `RECOVERY_FAILED` | Active при восстановленной готовности и актуальном снимке. При исчерпанной или критической ошибке Error со сверкой, пока LiveKit восстанавливается — Reconnecting |
| Connecting, Active, Reconnecting | `END_CONFIRMED` | Ending с немедленной локальной остановкой |
| Ending | `END_OUTCOME_UNKNOWN`, принятие Stop Intent или допустимый ручной повтор | Ending. Отличаем accepted от unknown без нового глобального состояния |
| Любое нетерминальное | Принятый Stop Intent в актуальном snapshot | Ending с local cleanup; терминальный исход имеет приоритет. Новый End для уже принятого намерения не отправляется |
| Error | `RETRY_REQUESTED` | Контекстный вход в соответствующую допустимую операцию после сверки, например повтор инициализации |
| Любое нетерминальное | `LESSON_TERMINATED` | Ended только по актуальному подтверждению Core, с cleanup |
| Ended | Запоздалое событие | Ended |

Функция перехода чистая, не вызывает HTTP и SDK. Coordinator обеспечивает single flight, отмену ненужных запросов через AbortController, Operation Generation для устаревших результатов и guards. End опережает Join/Recovery/Ready, подтверждённый терминальный снимок имеет наивысший приоритет. Отмена запроса не отменяет серверную мутацию. Невалидный или устаревший ответ не заменяет последний валидный снимок. Серверную revision, `connection_epoch` и актуальность Timer Snapshot проверяем отдельно от поколения локальной операции: revision упорядочивает снимки, epoch привязывает readiness к подключению, Operation Generation защищает локальные эффекты.

Память приложения эфемерна. Снимок, ключи мутаций, initData и LiveKit JWT остаются в оперативной памяти. Room и SDK-объекты находятся у интеграции, вне Zustand. Нет offline mode и browser persistence. На новом запуске восстанавливаем понимание предыдущих операций из Core: терминальный результат ведёт в Ended, принятый `stop_intent` без результата — в Ending; отсутствие локального ключа не разрешает Resume или повтор принятого End.

**BASELINE polling** одного Lesson Snapshot под управлением Coordinator. Preparing — 15 с, Connecting — 1 с, Active — 15 с, Reconnecting — 3 с, Ending — 1 с, Ended — выключен. Первичное чтение выполняется при запуске. Дополнительная синхронизация следует за значимыми событиями, включая `00:00` countdown, возврат на передний план, reconnect и события завершения. Дублирующие GET выполняются single flight. В фоне polling приостанавливается. Ending ограничен окном ожидания из §5. Механика фонового перехода и возврата уточняется по SPIKE.

### 4.1. Learning state: отдельный lifecycle

| Домен | Источник истины |
|---|---|
| Roadmap + Task facts, status, availability, progress, generation version | Core snapshot |
| Exercise checked result / first-independent outcome / help provenance | Core |
| Assessment, goal, entitlement, forecast | Core |
| Open/submit/tutor pending operation | canonical Core operation; локальное ожидание только presentation |
| Черновик ответа, открытая панель, текущий экран и локальный operation generation | Frontend RAM |

```mermaid
stateDiagram-v2
  [*] --> Loading
  Loading --> Identified: snapshot / no checked start
  Loading --> InProgress: server started
  Loading --> Completed: server complete
  Loading --> Excluded: server excluded
  Identified --> Identified: open / content pending or ready
  Identified --> InProgress: accepted actual exercise start
  InProgress --> InProgress: checked result < 5
  InProgress --> Completed: canonical fifth checked result
  Identified --> Excluded: reconcile
  InProgress --> Excluded: reconcile
  Excluded --> Identified: eligible goal restore / not begun
  Excluded --> InProgress: eligible goal restore / begun
```

Это проекция Core Task lifecycle, не новая клиентская бизнес State Machine. Blocked prerequisite / paywall — вычисленная возможность, не Task Status. Loading — локальное состояние. Completed terminal для данного ID; recurrence создаёт новый ID; Excluded восстанавливается лишь по разрешённому Core goal restore, не после подтверждения знания. Practice mode не открывает Completed заново.

Локальные состояния content pending/failed/ready и answer editing/checking/feedback/unknown независимы от lifecycle. Coordinator использует существующие single flight, AbortController и operation generation, связывает каждый ответ с task_id, exercise_id, identity операции и версией контента. Не применять поздний ответ к другому экрану. При смене цели/подписки/знания или stale update читать актуальный снимок: подтверждённая история сохраняется, локальный draft не считается checked. При наличии серверной revision сравнивать в пределах соответствующего ресурса; точное revision/wire оформление TBD. Не требовать сохранения локального ключа после reload: читать snapshot/канонический outcome, Core предоставляет текущую pending/committed identity для восстановления (SHOULD). Отмена HTTP не отменяет серверную мутацию. Никаких offline записей, localStorage или оптимистического завершения.

SHOULD: отдельные read-only refresh при входе/возврате в foreground, после open/start/submit/tutor outcome и при доступном завершении voice analysis; pending operation читать с ограниченным polling, остановить при уходе/terminal, при timeout оставить неизвестный исход и ручной reconciliation. Интервалы/лимиты learning polling TBD, существующие lesson polling интервалы не переносить автоматически. Core обрабатывает поздний voice analysis по source chronology, включая completion reset; UI не упорядочивает его по времени доставки и не пересчитывает P/CEFR.


## 5. Public API, авторизация и контракты

**MUST.** Core сохраняет четыре защищённых lesson endpoints; отдельные Learning APIs описаны в §5.1. GET read-only. Мутации идемпотентны. Публичный Telemetry Ingress является отдельной технической точкой приёма.

| Endpoint | Вход и смысл результата |
|---|---|
| `GET /lessons/{id}` | Unified Lesson Snapshot для разрешённого ученика. Бизнес-данные, capabilities и причина недоступности, актуальные Voice Session/`connection_epoch`/readiness, `started_at`, принятый `stop_intent`, Timer Snapshot, итог, серверное время и revision. |
| `POST /lessons/{id}/join` | Явный `intent: "join" \| "resume"`. Core проверяет право и оркестрирует сессию. Ответ содержит `voice_session_id`, `connection_epoch`, параметры LiveKit и Lesson Snapshot. Повтор логической операции не создаёт ещё одну попытку. Выдача токена не подтверждает начало. |
| `POST /lessons/{id}/ready` | `{voice_session_id, connection_epoch, ready: true \| false}` сообщает готовность или её потерю. Core принимает сигнал только для актуальной попытки и объединяет его с readiness агента. Успешный HTTP-ответ сам по себе не подтверждает начало урока. |
| `POST /lessons/{id}/end` | Намерение завершить указанный Lesson. `202 Accepted` означает, что Stop Intent сохранён в Core. Завершение асинхронно и независимо от приложения. После принятия блокируются Join, Resume и Ready; итог читается из Snapshot. Session reference, если передан для диагностики, не ограничивает намерение прежней технической сессией. |

**Логические поля.** Snapshot включает `lesson_id`, `type`, `status`, `scheduled_at`, `duration_minutes`, `availability` с `can_join`, `can_resume`, кодом причины и серверными моментами окна. `voice_session` содержит актуальные `voice_session_id`, `connection_epoch`, `client_ready`, `agent_ready`; связанные данные — `timer`, `completion`, `revision`, `server_time`. `started_at` устанавливает Core один раз при подтверждённом старте; до него значение `null`. `stop_intent` имеет форму `null` либо `{id, accepted_at}` с каноническими данными принятого намерения, доступными и после перезапуска клиента. Принятое намерение запрещает новые попытки независимо от ещё нетерминального Lesson Status. Stop Intent не добавляет бизнес-статус Lesson.

**BASELINE wire-оформления.** Timer Snapshot — `elapsed_ms`, `running`, `as_of` для актуальной сессии с сохранённым временем всего Lesson. Join Response — `voice_session_id`, `connection_epoch`, `connection.server_url`, `connection.participant_token`, `lesson`. End Response — `stop_intent_id` и снимок. Точные схемы остальных nullable-полей, status codes помимо `202`, HTTP-префикс, auth header и форма передачи idempotency key фиксируются в OpenAPI. Они не меняют определённую здесь семантику.

**Текущая попытка readiness.** `connection_epoch` — монотонный номер Core в рамках Lesson. Он связывает публичный `/ready`, агентский сигнал и разрешение исполнения с одной попыткой подключения; это не ownership/fencing серверного worker. Новая разрешённая попытка получает следующий epoch. Повтор Join/Resume с тем же ключом сохраняет идентичность операции, а актуальность полученной попытки проверяется по Snapshot. При первой потере readiness текущий epoch отзывается, оба флага сбрасываются, Core публикует следующий epoch для восстановления. Повторные сигналы той же потери и запоздалые сигналы прежнего epoch ничего не активируют и не создают новую попытку. Agent получает актуальный epoch через существующие prepare/control операции. Новая readiness после восстановления относится к новому epoch даже при сохранении той же Room/Voice Session.

Core открывает барьер только для двух актуальных сигналов при отсутствии Stop Intent. При первом старте Agent передаёт `lesson_started`; Core атомарно фиксирует `started_at` и возвращает подтверждение. Только после этого Agent запускает учебный таймер и приветствие. При восстановлении уже начавшегося Lesson барьер разрешает продолжение сохранённого Workflow и времени: новый факт старта и повторное приветствие не создаются. Старое разрешение или callback не возрождают отозванную попытку либо терминальный урок.

**End и исход урока.** Намерение относится ко всему указанному Lesson, включая его актуальное восстановленное исполнение. Повтор End при уже принятом намерении возвращает тот же канонический Stop Intent; терминальный урок сохраняет подтверждённый итог. Изменение payload под тем же idempotency key остаётся конфликтом. Для завершения Core использует собственный факт старта и детерминированные факты Agent Workflow, а не текст ответа LLM.

| Подтверждённые факты | Бизнес-исход Core |
|---|---|
| Явный End принят до `started_at` | Cancelled: отмена до начала, Trial не использован; pending preparation останавливается |
| Окончательная техническая ошибка запуска до `started_at` | Interrupted до начала; Trial не использован |
| Явный End после старта до завершения обязательных этапов | Ended Early |
| Явный End во время прощальной части Trial или Regular после обязательных этапов | Completed; доставленное прощание для этого исключения не требуется |
| Естественное завершение Workflow с подтверждённым прощанием | Completed |
| Окончательный технический отказ начавшегося урока | Interrupted по существующим правилам Core |

Agent передаёт в итоговом envelope `end_stage`, `required_stages_completed` и `farewell_delivered` вместе с существующими reason, workflow status, duration, completed stages и immutable transcript cutoff. `end_stage` — нормализованная фаза финализации: прощальная часть Regular может находиться внутри Wrap-up, без отдельного Workflow Stage. `required_stages_completed` означает обязательную часть до прощания; `farewell_delivered` — подтверждённый actual playout. Факты происходят из исполнения, а Frontend их не классифицирует. Core сам выбирает исход; `workflow_status=aborted` не означает автоматически Ended Early. Принятый Core `started_at` не заменяется другим значением из позднего result. Итог доставляет существующий durable job после остановки исполнения; он не требует активного worker fence. Если техническое исполнение было создано, окончательный исход публикуется после подтверждённой остановки/финализации; до этого Snapshot показывает принятое намерение. Frontend получает только подтверждённый результат из Snapshot. Численные grace/absolute cap и их техническая проверка остаются в существующих spikes.

Core проверяет оригинальный Telegram initData в каждом запросе, его подлинность и срок действия, ownership и право на операцию. Launch URL несёт идентификатор, предоставленный Core, без credentials. Собственная frontend auth-сессия, access/refresh tokens и регистрация ученика при открытии Mini App не предусмотрены. HTTPS/WSS, токен LiveKit с минимальными правами на выданную Room, секреты на сервере. Telegram initData и LiveKit JWT независимы. Freshness и replay policy должны сохранять возможность закончить начатый урок. Для звонков действуют [сроки и привязка входа TG-35](voice-contract.md). Списки origin, CSP и Permissions Policy из обсуждения требуют конкретизации на уровне deployment.

**Ошибки.** Типизированная граница использует категорию HTTP и машинный Error Code, нормализует сетевые, Telegram и LiveKit ошибки в Application Error Model. Пример минимального ответа — `code` и `request_id`. Кандидаты включают `AUTH_INVALID`, `AUTH_EXPIRED`, `LESSON_NOT_FOUND`, `JOIN_TOO_EARLY`, `JOIN_WINDOW_EXPIRED`, `SESSION_ALREADY_ACTIVE`, `RESUME_UNAVAILABLE`, `STALE_VOICE_SESSION`, `LESSON_ENDING`, `LESSON_TERMINATED`, `RATE_LIMIT_EXCEEDED`, `SERVICE_UNAVAILABLE`. Окончательный реестр с Core остаётся TBD. Неизвестный код получает безопасное нейтральное представление. Проверяются вход запуска и критичные внешние ответы, включая snapshot и параметры подключения. UI использует локальные тексты по машинной причине.

**Повторы и неизвестный исход.** Каждый HTTP-вызов выполняется однократно. Тот же логический повтор использует прежний ключ в рамках текущего приложения. При неизвестном результате перед новой мутацией выполняется reconciliation с Core. После перезагрузки клиент читает Core без локального журнала. Polling создаёт отдельные read-only запросы. LiveKit Reconnect восстанавливает медиа через SDK. End по **BASELINE** имеет HTTP timeout 5 с, ожидание терминального статуса после принятия 15 с и polling 1 с. При таймауте намерение может быть принято. Допустимый повтор возможен только при неподтверждённом Stop Intent. Принятое намерение не отправляется повторно, пользователь всегда может выйти. Аудио после подтверждённого пользователем End не возобновляется.

### 5.1. Public Learning APIs

Соответствует SP-02 v2.0 §10.0.1 и §10.4. Имена/routes и логические поля ниже **SHOULD**, точная wire schema фиксируется Core OpenAPI; не объявляем новый утверждённый контракт. Все операции проходят Telegram initData + server-resolved Student, ownership и актуальные права. GET read-only; не генерирует набор и не запускает Task. Paid entitlement для open/start/submit/tutor и явной practice операции проверяется на Core. Learning не требует lesson_id, voice_session_id, connection_epoch или readiness. Не передавать client student ID как полномочие.

| Операция | Вход → логический результат / use |
|---|---|
| `GET /learning/roadmap` | goal, ordered tasks/status/origins/progress, availability/blocked prerequisite IDs, recommended next, history/readiness/forecast; бесплатная выданная Roadmap |
| `GET /learning/assessment` | Voice Score/Bonus/final Skill Score, Overall, CEFR, null/preliminary flags; только отображение |
| `GET /learning/tasks/{id}` | snapshot, стабильный набор если готов, Theory, help state, exercise projection и допустимый feedback; без private answers |
| `POST /learning/tasks/{id}/open` | stable operation_id; ensure canonical generation intent, ready set / pending / failure; не In Progress |
| `POST /learning/tasks/{id}/exercises/{exercise_id}/start` | explicit actual practice, stable operation_id, серверное подтверждение start без checked progress |
| `POST /learning/tasks/{id}/exercises/{exercise_id}/submit` | stable operation_id, typed answer либо explicit_unknown; проверенный результат/feedback, progress/status, assessment или pending; Core определяет attempt independence и repetition |
| `GET /learning/operations/{id}` | scoped pending/committed/failed outcome для восстановления, без мутации |
| `POST /learning/tasks/{id}/tutor/turn` | stable request_id + optional exercise scope, message(s) → committed Agent reply или operation status; помощь записана до доступности ответа |
| `GET /learning/tasks/{id}/tutor/history` | собственная scoped история от Core/Agent, не отдельное клиентское хранилище |

Logical DTO requirements: stable Topic/Task/Exercise IDs, CEFR/skill, статус и reason, canonical availability и препятствия, checked count/total=5, независимые counts (nullable accuracy), Exercise Set identity/version, ordinal/format/prompt/learner-visible schema, feedback для разрешённых результатов, current operation identity/status where applicable, canonical assessment flags. Task DTO не выдаёт критерии оценивания и правильные варианты до допустимого feedback/help; клиент не принимает от LLM исполняемый контент. Ссылки Task ID не доказывают ownership. DTO runtime validation и неизвестные значения обрабатываются как §5.

SHOULD: при unknown submit/open/tutor исходе reconciliation через operations+snapshot; same operation → canonical result, изменение payload под прежним ключом → конфликт. Новая попытка только после актуального разрешения Core; intentional repetition отличим от retry. После reload восстанавливаем из текущего серверного состояния; если операция уже принята, не создаём параллельную. Pending open-grade failure не считается ответом. При изменении доступа уже committed результат не теряется; не начинать новый effect после exclusion/blocked/expiry. Exact pending operation discovery, practice semantics, read-only history and error mapping требуют совместной фиксации в OpenAPI. Tutor должен сообщать Core scoped material help provenance до публикации ответа; client не задаёт себе признак самостоятельности. Окончательный протокол согласовать с SP-01.

### 5.2. Learning execution flows

```mermaid
sequenceDiagram
    actor U as Student
    participant FE as Mini App
    participant C as Core
    U->>FE: Open cabinet
    FE->>C: GET roadmap / assessment
    C-->>FE: Current ordered snapshot + capabilities
    U->>FE: Open available task
    FE->>C: GET task / POST open (operation_id)
    C-->>FE: Ready or pending canonical set
    opt pending
        FE->>C: GET operation / task
        C-->>FE: Ready or failed
    end
    U->>FE: Skip theory / start actual exercise
    FE->>C: POST start
    C-->>FE: Current task status
    U->>FE: Answer / Don't know
    FE->>C: POST submit (operation_id)
    C-->>FE: Checked feedback or pending
    opt pending grade
        FE->>C: GET operation / task
        C-->>FE: Canonical result
    end
    FE-->>U: Feedback, progress, next
    Note over C: Fifth distinct checked result commits Completed, Known, PS=20
    FE->>C: Refresh roadmap / assessment
    C-->>FE: New recommendation and scores
```

```mermaid
sequenceDiagram
    actor U as Student
    participant FE as Mini App
    participant C as Core
    participant A as Agent Service
    U->>FE: Ask Sasha about current exercise
    FE->>C: Tutor turn with task/exercise scope
    C->>A: Authorized scoped context
    A-->>C: Response + help classification
    C->>C: Commit delivered help provenance
    C-->>FE: Canonical response
    FE-->>U: Explanation or hint
    U->>FE: Submit answer
    FE->>C: Submit canonical exercise identity
    C-->>FE: Checked result + independence as determined by Core
```

Voice flow §6 remains unchanged. If voice review excludes a current Task, next learning snapshot/action result moves UI to Excluded and preserves committed checked history. A late prior lesson result cannot locally revert Task completion or knowledge; Core owns chronology. Tutor availability respects existing voice-priority Agent execution policy; no voice session is created for Tutor.


## 6. Voice lifecycle и Mermaid execution flows

### 6.1. Открытие и доступность

```mermaid
flowchart TD
    Open["Контекстная кнопка Telegram"] --> Init["Инициализация SDK, lesson_id и raw initData"]
    Init -->|valid| Fetch["GET Lesson Snapshot"]
    Init -->|invalid launch| Error["Ошибка открытия"]
    Fetch -->|unavailable or not yet open| Prepare["Preparation с причиной или countdown"]
    Prepare -->|countdown 00:00 or foreground polling| Fetch
    Fetch -->|can_join or can_resume| Action["Явный Join или Resume"]
    Fetch -->|confirmed outcome presented as Completion| Completion["Completion"]
    Fetch -->|accepted stop intent without outcome| Ending["Ending и ожидание итога"]
    Fetch -->|technical or auth error| Error
    Error -->|manual retry where allowed| Fetch
```

Preparation использует серверное время для отсчёта до окна. Повторный запуск всегда читает состояние исходного урока. Подтверждённый итог имеет приоритет; при принятом Stop Intent без итога клиент восстанавливает Ending и не предлагает Resume. При допустимом Resume кнопка запускает явное восстановление. Core может выбрать допустимое техническое исполнение в рамках того же Lesson и Conversation. Frontend не выбирает новый урок и не подменяет Join и Resume.

### 6.2. Media First → Core Readiness Barrier → Active

```mermaid
sequenceDiagram
    actor U as Ученик
    participant F as Mini App
    participant C as Core
    participant L as LiveKit
    participant A as Agent Service
    U->>F: Явно начать или продолжить урок
    F->>F: Запросить микрофон и захватить трек
    alt Микрофон недоступен
        F->>F: Cleanup и контекстная ошибка
    else Микрофон доступен
        F->>C: POST join с явным intent
        C->>C: Проверить identity, ownership, admission и intent
        C->>A: Prepare voice execution with current connection_epoch
        A-->>C: Reservation и room
        C->>L: Room и explicit dispatch
        C-->>F: Scoped token, session ID, connection_epoch и snapshot
        par Готовность клиента
            F->>L: Подключиться и опубликовать имеющийся трек
            F->>F: Проверить доступность autoplay
            F->>C: POST ready true для текущих session и epoch
        and Готовность агента
            L->>A: Dispatch
            A->>C: Подтвердить готовность voice pipeline для epoch
        end
        C->>C: Проверить оба сигнала текущего epoch и отсутствие Stop Intent
        C-->>A: Разрешить исполнение текущего epoch
        A->>C: lesson_started для первого фактического старта
        C->>C: Однократно сохранить started_at
        C-->>A: Подтвердить сохранённый старт
        par Аудио нового урока
            A->>A: Запустить учебный таймер
            A->>L: Воспроизвести приветствие
            L-->>F: Аудио
        and Синхронизация интерфейса
            F->>C: GET Lesson Snapshot
            C-->>F: Подтверждённое начало и readiness
            F->>F: Active по актуальным локальным и серверным сигналам
        end
    end
```

VoiceClient использует `createLocalAudioTrack()` и публикует уже захваченный трек. Baseline аудиозахвата — системный input по умолчанию, mono, echo cancellation, noise suppression и automatic gain control. При отказе микрофона Join не отправляется. После захвата любой отказ или отмена освобождает аудиоресурсы. RoomAudioRenderer воспроизводит удалённый голос автоматически. Заблокированный autoplay означает сбой подключения без дополнительной кнопки активации звука. Поддержка такого поведения проверяется на Telegram WebView.

Active требует подключённой Room, опубликованного микрофона при первичном подключении, доступного playback, подтверждённого Core старта и обоих readiness-сигналов текущих session/`connection_epoch`, а также отсутствия End. Неудача до фактического старта не расходует Trial. При отзыве readiness Coordinator перестаёт считать соединение Active. Схема показывает новый старт; повторный барьер после reconnect разрешает продолжение без нового `lesson_started`, сброса учебного прогресса или приветствия. Захват микрофона до публичного Join не меняет серверный порядок admission → Agent prepare → Room/dispatch → scoped token. Конкретные SDK hooks и обработка отказов проверяются существующими spikes.

### 6.3. Active, reconnect и возвращение из фона

```mermaid
flowchart TD
    Active["Active"] -->|connection lost| Reconnect["LiveKit reconnect в текущей Room"]
    Reconnect -->|technical connection restored| Sync["Сверка текущего epoch, статуса и таймера с Core"]
    Reconnect -->|exhausted or fatal error| Fail["Остановить локальное аудио, cleanup, сверка с Core"]
    Active -->|background| Background["Прекратить локальное аудио и polling"]
    Background -->|foreground| Sync
    Sync -->|current connection can recover| Ready["Восстановить медиа и readiness текущего epoch"]
    Ready -->|Core barrier confirmed without Stop Intent| Active
    Ready -->|local recovery failed| Fail
    Sync -->|confirmed terminal outcome| Done["Ended"]
    Sync -->|accepted stop intent without outcome| Ending["Ending и local cleanup"]
    Sync -->|cannot continue current connection| Fail
    Fail -->|eligible manual re-entry| Resume["Preparation и явный Resume по данным Core"]
    Fail -->|confirmed terminal outcome| Done
```

Штатный SDK reconnect использует существующую Room и сохраняет mute. Потеря readiness отзывает текущий epoch по §5. После восстановления клиент читает Snapshot, подтверждает фактически восстановленное медиа для актуального epoch и ждёт повторного барьера. Это новый сигнал готовности, а не автоматический повтор неизвестной HTTP-мутации. После исчерпания восстановления клиент останавливает локальное аудио, сверяется с Core и не присваивает `Interrupted` самостоятельно. Ручной Resume после перезагрузки или повторного открытия получает новый локальный микрофон во включённом состоянии. Автоматическая замена Voice Session клиентом вне MVP; допустимую серверную замену в том же Lesson/Conversation определяют Core и Agent.

**Foreground Only.** При уходе в фон VoiceClient немедленно прекращает playback и захват, снимает публикацию микрофона, Coordinator приостанавливает polling и однократно best-effort сообщает `ready:false` для текущих session/epoch. Остановка аудио не ждёт HTTP-ответа. Agent наблюдает потерю требуемого трека/participant через существующий LiveKit lifecycle, приостанавливает генерацию и учебные таймеры по наблюдаемой потере readiness и сообщает её Core. Обычный mute оставляет трек опубликованным и не отзывает readiness. При недоставленном клиентском сообщении остаются существующие bounded reconnect/startup/lease timeout и reconciliation; надёжная доставка события из закрывающегося WebView не предполагается. Новый heartbeat или канал событий не вводится.

При foreground клиент сначала читает Core. Если существующее соединение можно восстановить, он восстанавливает медиа с сохранённым mute и подтверждает актуальный epoch. Если соединение восстановить нельзя, используется Preparation и явный Resume по `can_resume`; при Stop Intent либо terminal outcome действуют их приоритеты. Конкретные платформенные hooks, переиспользование/повторный захват трека и bounded grace подтверждаются FE-SPIKE-003/007/008/009. Дополнительного экрана или нового глобального состояния нет.

Agent State приходит через штатный механизм LiveKit. Уровень удалённого аудио используется только в UI кольца. LiveKit SDK владеет фактическим mute/unmute опубликованного трека. Mute сохраняет публикацию, приём аудио, ход Workflow и таймера. Авторитетное elapsed time принадлежит Agent: при наблюдаемой потере readiness учебные таймеры приостанавливаются, после разрешённого восстановления продолжаются с сохранённого значения. Core проецирует это время в Snapshot. Во foreground фронтенд интерполирует отображение по `performance.now()` и обновляет его раз в секунду, сверяя snapshot каждые 15 с в Active. При reconnect интерполяция замораживается до актуального snapshot; локальная заморозка не подменяет серверную паузу. Окончание урока по клиентскому таймеру не инициируется. Свежесть snapshot, численные grace и absolute cap проверяются отдельно.

### 6.4. Ручное и естественное завершение

```mermaid
sequenceDiagram
    actor U as Ученик
    participant F as Mini App
    participant C as Core
    participant A as Agent Service
    alt Явное завершение
        U->>F: Подтвердить End
        F->>F: Остановить mic и playback, отменить Join и Recovery, cleanup
        F->>C: POST end для Lesson со стабильным ключом
        alt Core сохранил намерение
            C-->>F: 202 и canonical stop_intent
            C->>A: Асинхронно завершить актуальное исполнение
        else Результат запроса неизвестен
            F->>C: GET и reconciliation
            Note over F,C: Ручной повтор с прежним ключом только если допустим и принятие не подтверждено
        end
    else Естественное завершение
        A->>A: Завершить Workflow
    end
    opt Сервер подтвердил остановку или отсутствие исполнения
        opt Исполнение Agent было создано
            A->>C: Доставить durable результат и факты Workflow/farewell
        end
        C->>C: Зафиксировать итог и при применимости отдельно поставить анализ
        F->>C: GET Lesson Snapshot
        C-->>F: Подтверждённый итог и длительность
        F->>F: Cleanup и отображение исхода по правилам экрана
    end
    U->>F: Вернуться в чат
```

Технический disconnect, Stop Intent и терминальный результат — три отдельные операции. Cleanup останавливает захват и playback, освобождает трек, Room и связанные подписки. Core упорядочивает принятие Stop Intent и первого `lesson_started`: если намерение принято до старта, новый старт не подтверждается и применяется Cancelled без расхода Trial; если старт уже подтверждён, действует матрица §5. End относится к Lesson и после допустимой серверной смены технической сессии. Поздние prepare/ready/start не могут обойти принятое намерение. При неизвестном результате клиент сначала сверяется; принятый `stop_intent` в Snapshot восстанавливает Ending, в том числе после reload, без повторного End.

Onboarding и постурочный Learning Engine остаются вне этого flow. Истечение ожидания даёт возможность вернуться в чат, а сохранённый сервером Stop Intent доводится до результата без Mini App. Если WebView закрылся до надёжного подтверждения, действуют существующие recovery-правила. Глобальный React Error Boundary и обработчики `error` / `unhandledrejection` обеспечивают диагностику критических сбоев. Emergency Cleanup работает независимо от React, без автоперезапуска или бизнес-End.

## 7. Observability

Frontend пишет типизированные события и базовые метрики в общую платформу OpenTelemetry + OpenObserve. Поздний FE-ADR-082 уточняет FE-ADR-080. Для Frontend предусмотрена корреляция по `lesson_id`, `voice_session_id`, `operation_id`, `request_id`. Клиентские traces/spans, trace headers в Core, Span Links и клиентский sampling исключены. SP-02 §13.3 сохраняет серверные traces и создаёт собственный trace на публичной недоверенной границе.

Event Registry — единый интерфейс структурированных событий со стабильными типизированными атрибутами. Уровни DEBUG, INFO, WARN, ERROR. Default в development — DEBUG, в production — INFO. **BASELINE** реестра FE-ADR-081 приведён в приложении B. Имена и общие поля подлежат синхронизации с Core и Agent. В OpenObserve из событий вычисляются прикладные метрики и перцентили P50/P95 для измерений времени. **BASELINE** для активного урока — Voice Quality Snapshot каждые 15 с. Поля включают Connection Quality, RTT, Packet Loss, Jitter, Reconnect Count и Reconnect Duration при наличии. Реестр не хранит необработанные WebRTC stats, значения чувствительных атрибутов и высокочастотный Audio Level.

Immediate best effort. Клиент отправляет только разрешённые атрибуты через защищённый публичный Ingress. Ошибка доставки ведёт к отбрасыванию события. Буферизация, batch, browser storage и retry не предусмотрены. Ingress принимает клиентские данные как недоверенные, не блокирует урок. Авторизационные данные, raw audio, текст диалогов и транскрипты не попадают в клиентскую телеметрию. Конкретный SDK/exporter и защита ingress проверяются отдельно. Sentry, session replay, сторонняя аналитика и отдельный observability backend вне baseline.

В development/test предусмотрены Mock Telegram Adapter, детерминированные Core fixtures, read-only snapshot и ограниченная история переходов и локальная диагностика через OpenObserve. Доступ к credentials из debug interface исключён. Debug и mocks отсутствуют в production build. Контракт интерфейса и тестовая авторизация остаются TBD.

### 7.1. Learning observability

Сохраняем тот же Ingress, typed registry и no-client-traces. SHOULD: добавить scoped `task_id`, `exercise_id` к allowlist, если применимо; correlation через существующие operation_id/request_id. Lesson/voice IDs не заполнять вымышленными значениями. Новые события в приложении B — BASELINE для синхронизации, не бизнес-источник. Измерять latency генерации/проверки/чата, ошибки, unknown outcomes и успешность загрузки; не логировать ответы, вопросы, Theory, prompts, feedback или sensitive student data. Debug fixtures включают канонические read/operation snapshots, partial score и access states; dev/test only.


## 8. Testing baseline, deployment и реализация

### 8.1. Согласованный testing baseline и связь с SP-04

FE-ADR-086–090 сохраняют обязательства уровня архитектуры. Четыре слоя — Unit, Integration, Contract и E2E. Покрытие ориентировано на сценарии, инварианты и регрессии. Vitest для unit/integration, React Testing Library + jsdom для компонентов, OpenAPI tooling для контрактов, Playwright для браузерных E2E. Unit рядом с кодом, Integration/Contract/E2E в `tests/`. Стандартизированные команды запуска. Tests подменяют только внешние интеграции через FakeCoreApi, FakeVoiceClient, Mock Telegram Adapter и управляемое время, сохраняя реальные Coordinator, State Machine, Store и Selectors. Переиспользуемые fixtures сверяются с OpenAPI. Выбор HTTP mocking остаётся открытым.

**BASELINE Testing Registry (29 сценариев):**

| Область | Сценарии |
|---|---|
| Initialization / Preparation (5) | Открытие урока, невалидный Lesson ID, ошибка auth, ожидание Join Window, изменение доступности |
| Voice Connection (6) | Trial Join, Regular Join, mic denied, Join Request failure, Readiness Timeout, Autoplay Blocked |
| Active Lesson (6) | Mute/unmute, timer sync, reconnect, failed reconnect, background, manual Resume |
| Termination (6) | Manual End, natural End, End во время Connecting, End во время Reconnecting, Unknown End Outcome, повтор End с тем же ключом |
| Reliability (6) | Двойной Join, stale response, гонка Join/End, невалидный ответ, аварийный cleanup, отказ Observability |

Voice E2E использует Playwright и реальные Core, Agent Service и LiveKit с синтетическим аудиовходом и изоляцией test Student/Lesson/Voice Session. Проверяется реальный двусторонний сигнал с детерминированными assertions без оценки формулировок LLM. **BASELINE VE2E-001–007** по порядку — полный Trial, полный Regular, mute/unmute с медиа-проверкой, естественное завершение (все P0), LiveKit Reconnect, ручной Resume и остановка до readiness (все P1). Способ подачи синтетики и измерения сигнала требует эксперимента в SP-04.

Visual Regression — screenshot assertions. **BASELINE** viewport 320×568, 390×844, 430×932, 768×1024, 1280×800 и 844×390. Real Telegram Smoke до первого production release и после существенных изменений voice integration, P0 iOS/Android, P1 macOS/Windows/Linux. Smoke проходит контекстный запуск и launch data, fullscreen/expand и safe areas, активацию mic после действия, звук в обе стороны без отдельного включения playback, mute, background и foreground, поддерживаемое предупреждение закрытия, ручной End, освобождение микрофона и возврат в чат. Автоматизация нативного Telegram и отдельная Device Farm вне MVP.

**FE-ADR-091 — раскрыт в SP-04.** Автономная verification coding-агентов, программные text/voice drivers, браузерный media path, evidence и тестовые эксперименты определены в SP-04 v1.2. Отдельная глобальная политика Quality Gates и отдельный workflow coding-агентов вне её scope. Это не отменяет FE-ADR-086–090, существующий CI, Feature DoD и Frontend Release DoD. Общий Verification Harness работает только в изолированных development/testing окружениях.

**Learning verification extension (BASELINE, синхронизированный с SP-04 v1.2):** существующие 29 voice scenarios и VE2E не заменяются. Проверять UI и contracts, а не дублировать формулы Core и качество рубрик Agent.

| ID | Проверяемый путь |
|---|---|
| LE-FE-01 | Cabinet entry без lesson ID; lesson link сохраняет прежний flow; без mic capture |
| LE-FE-02 | Roadmap бесплатно после Trial; loading/partial/empty/error; нет фиктивного плана |
| LE-FE-03 | Core order, recommended next, иной доступный Task, prerequisites и объяснение блокировки |
| LE-FE-04 | Paid gate, expiry, history visibility; голосовой допуск не зависит от упражнений |
| LE-FE-05 | Open generates five once; pending/failure, reload с тем же набором; GET не мутирует |
| LE-FE-06 | Theory optional; start отдельный от open; все supported format renderers, неизвестный формат |
| LE-FE-07 | Closed/open answer, correct/incorrect, «Не знаю», feedback, равнозначный ответ, уход без checked result |
| LE-FE-08 | Pending/unknown submit, duplicate/retry/reload; canonical result, нет двойного прогресса |
| LE-FE-09 | Tutor scoped history/help/ordinary question, assisted outcome из Core; busy voice priority |
| LE-FE-10 | Пять проверенных ответов → Completed даже при 0 правильных; accuracy отдельно; repeat не меняет историю |
| LE-FE-11 | Exclusion/blocked при новом snapshot, stale result и восстановление по goal change; recurrence новый ID |
| LE-FE-12 | Null/preliminary/full Assessment, отображение серверного CEFR независимо от округления, бонус может уменьшиться |
| LE-FE-13 | После voice analysis refresh Roadmap/Assessment; старые события не переписывают текущие |
| LE-FE-14 | Desktop side panel / mobile drawer, keyboard, safe areas, accessible feedback и возврат без потери прогресса |
| LE-FE-15 | Телеметрия не содержит ответов/чатов/credentials, отказ Ingress не блокирует обучение |

Unit: selectors, renderer dispatch, presentation errors, state guards. Integration: реальные learning hooks/coordinator/store + FakeCoreApi/Telegram; contract: generated DTO, operation identity, forbidden private answer key, partial assessment, capability errors. Browser E2E: free roadmap → paid fixture → open → пять упражнений → result → repeat/next; отдельный сценарий исключения после voice review. AI Tutor и открытая проверка с детерминированными fixtures для UI, реальные LLM evaluations в SP-04. Voice regression выполняется прежним harness; на реальных Telegram клиентах дополнительно проверить cabinet navigation, keyboard, scroll и desktop/mobile chat. Распределение по слоям согласовано в SP-04 v1.2 §§5–7; точные suites и порядок запусков определяются по scope задачи и действующему DoD.


### 8.2. Deployment и Definition of Done

Multi-stage Docker Build использует Node.js/pnpm/Vite для сборки. Production — статические файлы на Nginx в отдельном Docker Compose контейнере за существующим TLS reverse proxy. CI проверяет код и контракт, строит и публикует image с Git SHA. Разработчик инициирует автоматизированное production deployment без сборки на production. Coding-агенты не получают credentials для production deployment, изменения конфигурации, перезапуска сервисов или записи/удаления production-данных. Отдельно разрешённая read-only диагностика с ограниченными правами подчиняется SP-02 R-006.7/§13.9; она не даёт прав управления production и не переносит Verification Harness в production. Rollback на предыдущий совместимый image. Версия frontend развёртывается независимо в пределах совместимого API. Kubernetes, SSR и постоянный Node.js runtime вне MVP.

**Foundation First + Vertical Slices.** Минимальный фундамент включает стек, tokens, границы интеграций, State Machine/Coordinator, API types и observability interface. Затем идут Preparation (auth и snapshot), Voice Connection (join, dispatch, readiness), Active (agent state и timer), Termination (durable intent и итог), Recovery (reconnect и availability), Learning Cabinet (roadmap/assessment and access), Learning Task (content/open/start/submit/result), Contextual Tutor (help provenance and history), Production Readiness (телеметрия, deployment, платформенная совместимость и release checks). P0 SPIKE блокирует только зависимую функциональность. Независимые задачи можно вести параллельно с согласованными fixtures. Декомпозиция и зависимости задач переходят в Rewrite Backlog.

**Feature DoD.** Сценарий и ADR соблюдены, границы сохранены, пограничные ситуации отработаны, медиа освобождается, нужные события добавлены, typecheck/lint/build и профильные проверки выполнены. Документация отражает изменения контрактов и использования.

**Frontend Release DoD.** Покрыт согласованный scope, разрешены критичные SPIKES, API совместим, Trial и Regular проходят полный голосовой цикл, кабинет проходит read/access, exercise execution, tutor и assessment scenarios, подтверждены cleanup и платформы, работает observability, production build исключает dev-only инструменты, rollout и rollback воспроизводимы, применимые проверки SP-04 выполнены. Это действующий frontend DoD, а не новая глобальная политика Quality Gates. Coding-агенты привязывают задачи к ADR и выносят обнаруженные коллизии на согласование.

## 9. Technical Spike Registry

Все записи имеют статус **Pending**, Evidence и Conclusion ожидаются. Гипотезы и связи взяты из FE-ADR-094. Эксперименты и критерии ниже операционализируют их для проверки. P0 выполняются до зависимой реализации, P1 при реализации модуля. Основная зависимость — 001 перед 002 и 003, результаты 002 и 003 важны для 004. По каждому эксперименту фиксируются платформы и версии, наблюдения, вывод и Architecture Impact. Итог может быть Validated, Conditional или потребовать пересмотра ADR. Изменения архитектуры согласуются. Тестовые инфраструктурные spikes SP-04 в эти 12 записей не входят.

| Spike / приоритет | Название и связанные FE-ADR | Гипотеза, эксперимент и критерий |
|---|---|---|
| FE-SPIKE-001 / P0 | Telegram WebView & LiveKit · 007, 038, 039, 053 | Минимальная Telegram Mini App с реальной Room на целевых клиентах. Оба участника передают и получают аудио, запуск и mic работают в WebView. |
| FE-SPIKE-002 / P0 | Autoplay Only · 054, 056 | Тот же реальный media path после одного явного Join, включая асинхронное подключение. На целевых клиентах удалённое аудио стартует без дополнительного действия. При неуспехе вынести на решение autoplay или поддержку платформы. |
| FE-SPIKE-003 / P0 | Foreground Only · 061 | Свернуть, переключить и вернуть Mini App на целевых клиентах. Локальные захват/playback останавливаются, mic снимается с публикации, best-effort ready=false не задерживает local stop. Проверить наблюдение потери readiness Agent и возврат через Core Snapshot без обещания доставки события из закрывающегося WebView. |
| FE-SPIKE-004 / P0 | Combined Readiness Handshake · 054, 068 | Скоординированный эксперимент Frontend/Core/Agent для текущих session/connection_epoch, отзыва готовности, End и reconnect. Старый/одиночный сигнал не открывает барьер; Core start ack предшествует таймеру/приветствию; восстановление не создаёт новый факт старта; End имеет приоритет. |
| FE-SPIKE-005 / P0 | Telegram initData Authentication · 063, 073 | Проверить валидность, давность, повторное использование, чужой урок и начатый урок при истечении данных. Политика отвергает недопустимые операции и сохраняет согласованную возможность завершения. |
| FE-SPIKE-006 / P1 | LiveKit Room Ownership · 039, 048 | Ручной VoiceClient плюс Provider/hooks/renderer. Все используют одну Room, пересоздание UI не меняет соединение, cleanup повторяем. |
| FE-SPIKE-007 / P1 | Microphone Lifecycle · 053, 055, 062 | Захват до Join, публикация того же трека, mute/unmute, отказ, отмена и повторная очистка. Проверить состояние соединения и реальные индикаторы микрофона. |
| FE-SPIKE-008 / P1 | LiveKit Reconnect · 060 | Краткий и окончательный разрыв в реальной Room. Успешный reconnect сохраняет Room и mute, readiness и timer синхронизируются, повтора старта нет, исчерпание ведёт к сверке. |
| FE-SPIKE-009 / P1 | Telegram Lifecycle & Fullscreen · 012, 030 | Fullscreen/Expand, safe areas, закрытие, системные предупреждения, жесты. Проверить сохранение media при resize и наблюдаемые ограничения фиксации намерения при закрытии. |
| FE-SPIKE-010 / P1 | Agent State & Audio Visualization · 057, 058 | Получить нативный state и уровень удалённого трека в текущих SDK. Проверить корректность отображения и освобождение подписок, включая пропажу или устаревание сигнала. |
| FE-SPIKE-011 / P1 | Frontend Observability · 080–085 | Доставить разрешённые события до OpenObserve, сверить корреляцию, измерить доступность voice quality и отсутствие влияния отказа доставки на урок. |
| FE-SPIKE-012 / P1 | Emergency Resource Cleanup · 079 | Индуцировать критический сбой при активном аудио. Cleanup освобождает микрофон и playback независимо от React. Диагностика и аварийный экран доступны без автоматического End. |

## 10. Compatibility Change Register

В v1.0 реестр описывал изменения к SP-01 v2.1 и SP-02 v1.2. В v1.1 их семантика интегрирована в согласованный комплект SP-01 v2.2 / SP-02 v1.3 / SP-03 v1.1 / SP-04 v1.1. Таблица сохраняет происхождение изменений и отдельно указывает оставшуюся реализацию/проверку; Pending spikes не объявляются закрытыми.

| Область | Связанные разделы | Интегрированная семантика и остаточная проверка |
|---|---|---|
| Media First | SP-01 EF-003 (§10.3), SP-02 §4.3 / CF-004 | Захват микрофона до публичного Join. Серверный порядок admission → Agent prepare → Room/dispatch → scoped token сохраняется; публикация после допуска и подключения. |
| Combined Readiness | SP-01 EF-003/O-03, SP-02 §§4.1, 4.3 / CF-004 | Client Ready через `POST /ready` и Agent Ready относятся к актуальным session/connection_epoch. Потеря отзывает попытку один раз; старые сигналы не активируют её. Неподтверждённый старт не расходует Trial. |
| Readiness Barrier | SP-01 EF-003 и §5.6, SP-02 §4.3 / CF-004 | Core gate разрешает исполнение; первый lesson_started подтверждается до таймера/приветствия. Приоритет Stop Intent, после recovery — продолжение без нового бизнес-старта. SDK-механизм проверяется существующими spikes. |
| Lesson Snapshot | SP-02 §§4, 7, 10 и CF-004 | Единый публичный read-only контракт содержит started_at, readiness текущей попытки и принятый stop_intent; reload восстанавливает Ending либо подтверждённый исход. Wire schema фиксируется в OpenAPI. |
| Computed Availability | SP-02 §§4, 6, 7 | Join/Resume capabilities, причины и время вычисляет Core. Принятый Stop Intent запрещает обе возможности независимо от нетерминального Lesson Status. |
| Explicit Join Intent | SP-02 §4.3 / CF-004 | Единый Join endpoint с раздельными intent; при допустимом ручном Resume сервер может сменить Voice Session, сохраняя Lesson/Conversation и учебный прогресс. |
| Timer Snapshot | SP-01 §5.6, EF-003/004/005; SP-02 §4.3 / CF-004 | Проекция авторитетного Agent timer. Наблюдаемая потеря readiness приостанавливает учебное время; mute его сохраняет; восстановление продолжает elapsed time. Checkpoint/freshness и численные пределы проверяются отдельно. |
| Server Revision | SP-02 §4.1, CF-004, §10.1 | Revision упорядочивает публичные снимки; connection_epoch связывает readiness; локальная Operation Generation защищает frontend effects. Независимая свежесть Timer Snapshot входит в OpenAPI/реализацию. |
| Durable Stop Intent | SP-01 EF-005/§12.2, SP-02 §§4.3, 10.1 и CF-004 | `202` после записи в Core, блокировка новых попыток и итог через Snapshot. End относится к Lesson; pre-start End → Cancelled без расхода Trial. Имеющаяся асинхронная финализация сохраняется, факты farewell уточняют классификацию. |
| Foreground Only | SP-01 EF-003/005 и O-03, SP-02 §4.3 / CF-004 | Local stop и unpublish в фоне, один best-effort ready=false, reconciliation при возврате. Agent паузит время по наблюдаемой потере readiness; конкретные hooks/grace и пределы доставки WebView требуют платформенного evidence. |
| Idempotency | SP-02 §11 и CF-004, SP-01 §11.2 | Ключи относятся к логическим Join/Ready/End. Принятый End восстанавливается из Snapshot, повтор возвращает canonical intent. Frontend без automatic HTTP retry совместим с внутренней durable доставкой Core/Agent. |
| Authentication | SP-02 §7.2 и §11.4 | Raw initData на запрос сохраняется; freshness/replay/TTL/clock skew конкретизируются с сохранением допустимого окончания начатого урока. Это остаётся O-05 и FE-SPIKE-005. |
| Observability и доступ | SP-02 §§13.2–13.4, 13.7 и 13.9, SP-01 §13 | Защищённый клиентский Ingress и корреляция четырьмя IDs без client traces; внутренний W3C Trace Context сохраняется. Read-only диагностика по R-006.7 отделена от запрещённых production deploy/config/restart/data-write credentials. |
| Verification scope | SP-04 §§5, 12; FE-ADR-086–095 | Автономная часть FE-ADR-091 раскрыта единым test-only Harness. Отдельная глобальная Quality Gates policy вне scope; existing frontend CI/DoD и 29/VE2E/screenshot baseline сохранены. |

### 10.1. Compatibility extension v2.0

| Область | Источник | Интегрированная семантика / остаётся проверить |
|---|---|---|
| Entry / scope | Product §§2,7; Core §10.0.1 | Независимый кабинет + сохранённые lesson links, exact launch routing TBD |
| Roadmap / prerequisites | Product §§6,8,11; Core §§5.3–5.4 | Один Topic/task, порядок и eligibility Core; не блокировать Voice |
| Content lifecycle | Product §§12,16; Core §5.5 | Lazy immutable set of five + optional theory; explicit open/start, read-only GET |
| Execution | Product §12; Core §§5.6,10.4 | checked result / independent assessment отдельно; canonical retry, completion, recurrence |
| Tutor | Product §12.3; Core §§5.6.2,10.0.1,10.4 | Scoped consultative Agent, material help provenance before visibility; exact protocol с SP-01 TBD |
| Assessment | Product §13 + Appendix B; Core §5.7 | Core calculates criteria/bonuses/CEFR, FE renders null/preliminary and confirmed views |
| Access | Product §7.7; Core §§6,10.0.1 | Free delivered roadmap, paid execution/tutor, unchanged voice schedule/admission |
| Verification | SP-04 v1.2 §§5–7 | Voice suite preserved; learning scenarios §8.1 synchronized; no new global gates |

Старые stage/Teaching Action voice-driven API не используются в кабинете; не переиспользовать lesson readiness для упражнений. Regular workflow теперь разговорный, без Roadmap Practice; классификация исхода остаётся Core по актуальным обязательным этапам Agent, Frontend не интерпретирует их.


## 11. Open Questions и отложенные решения

| ID | Открытый вопрос | Связь |
|---|---|---|
| O-01 | Зафиксировать публичный OpenAPI: wire shapes и enum Snapshot/Completion/Availability/Error, префикс маршрутов, runtime validation и типизацию незнакомых значений. Семантика start/stop/readiness определена в §§5–6; Cancelled использует существующее presentation недоступности. | FE-ADR-016, 040, 065–072 |
| O-02 | Конкретизировать оформление и срок хранения idempotency keys, HTTP mapping canonical/conflict/unknown результатов и численные request/startup timeouts. Lesson-scoped End, pre-start Cancelled и восстановление accepted Stop Intent после reload определены в §5. | FE-ADR-049, 068–072, 078, SP-02 §10.1 |
| O-03 | Реализовать и подтвердить на SDK барьер текущего connection_epoch, однократный отзыв, Core start ack, recovery без нового старта, приоритет End и cleanup. Определить конкретные hooks и bounded deadlines, сохраняя протокол §§5–6. | FE-SPIKE-001–004, 007–009, SP-01 EF-003/O-03/S03, SP-02 §4.3 |
| O-04 | Подтвердить сохранение elapsed time, Timer Snapshot freshness/revision, платформенные foreground/reconnect hooks, численные grace/absolute cap и порог недоступности Core для Fail Fast. Пауза по наблюдаемой потере readiness и продолжение после барьера определены; это не открытый выбор владельца часов. | FE-ADR-054, 059–061, 069, 077 |
| O-05 | Для звонков сроки и заголовки утверждены в [TG-35](voice-contract.md). Проверить повторное использование, привязку и End после истечения срока входа. | FE-ADR-063, 073, FE-SPIKE-005 |
| O-06 | Проверить SDK и платформы, fullscreen/safe areas/закрытие, причины ошибок микрофона, hooks Agent State и Audio Level, воспроизведение и освобождение ресурсов. Закрепить версии и ограничения по итогам. | FE-SPIKE-001–003, 006–010, 012 |
| O-07 | Финализировать портрет Саши, иконки исходов, copy, контраст, компоновку и шрифты на реальных клиентах. | FE-ADR-017–031, 075–076, 090 |
| O-08 | Согласовать Ingress и экспортёр, безопасные атрибуты, сопоставление имён событий с Core/Agent, доступность voice diagnostics, debug interface и dev/test auth. | FE-ADR-080–085, FE-SPIKE-011 |
| O-09 | Конкретизировать конфигурацию Nginx, домены, кэширование, Vite параметры, CI/CD provider и registry. Сформировать Rewrite Backlog. | FE-ADR-041, 092–095 |
| O-10 · раскрыт в SP-04 | Автономная verification и synthetic media path определены SP-04; их реализация и spikes открыты. Отдельная глобальная политика Quality Gates вне scope, FE-ADR-086–090 и действующие CI/Feature/Release DoD сохраняются. | FE-ADR-086–091, 093, 095; SP-04 §§5, 12 |

Дополнительные вопросы v2.0 (не блокируют согласованную продуктовую семантику):

| ID | Открытый технический вопрос | Связь |
|---|---|---|
| O-11 | Cabinet entry URL/menu/deep link, локальная навигация/back, responsive threshold и итоговая UI copy | §§1,2.4–2.7 |
| O-12 | Learning OpenAPI DTO/enum/error code, operation recovery/discovery/revision, async polling/deadlines, historical practice/read access capabilities | §§4.1,5.1; Core §10.0.1 |
| O-13 | Typed renderer input schemas, validation и accepted answers privacy; fixtures согласовать с Core | §§2.5,3.1,5.1 |
| O-14 | Tutor help-provenance classification и порядок commit/delivery/submit, chat busy and history contract, совместная фиксация SP-01/Core | §§2.6,5.1–5.2 |
| O-15 | Learning telemetry allowlist, event names и verification allocation в SP-04 | §§7.1,8.1 |
| O-16 | Отображение forecast, score rounding/preliminary labels и actual learner calibration — не изменение формул | §2.6; Core §5.7 |


## 12. Проверка полноты и непротиворечивости

| Проверка | Результат |
|---|---|
| Полнота ADR | Сохранены 95 уникальных записей в десяти блоках и исходные выбранные варианты. FE-ADR-091, ранее Deferred, раскрыт ссылкой на SP-04 без новой глобальной Quality Gates policy. |
| Полнота зависимостей | 12 оригинальных FE-SPIKE, 5 P0 и 7 P1, все Pending. 14 строк Compatibility Change Register сохраняют происхождение изменений и связь с комплектом SP-01 v2.2/SP-02 v1.3/SP-04 v1.1. Feature/Release DoD, testing baseline, четыре endpoints и восемь клиентских состояний сохранены. |
| Закрытие, фон и recovery | FE-ADR-061 уточняет FE-ADR-012. Фон прекращает локальное аудио/unpublish и отзывает readiness, не выражая End. FE-ADR-060 сохраняет SDK reconnect, повторный барьер текущего epoch и ручной Resume при невозможности восстановить соединение. |
| Факт начала и время | Media First относится к захвату микрофона до Join; серверный prepare остаётся до token. Core один раз подтверждает started_at до таймера/приветствия. Agent паузит учебное время по наблюдаемой потере readiness и продолжает его после восстановления; FE лишь отображает Snapshot. |
| Остановка и гонки | End относится к Lesson; pre-start End даёт Cancelled без расхода Trial. Accepted Stop Intent хранится в Snapshot и восстанавливает Ending после reload; stale Ready не открывает барьер, terminal outcome имеет приоритет. HTTP retry, polling и LiveKit reconnect имеют независимые условия. |
| Ошибка и итог | FE-ADR-051/075/077 сохраняют приоритет актуального терминального факта Core и различают штатное восстановление, существенный отказ и некритичный сбой визуализации или наблюдаемости. |
| Observability и Testing | FE-ADR-082 исключает frontend traces при сохранении структурированных событий и серверной трассировки. Разрешённая read-only диагностика отделена от production management credentials. FE-ADR-086–090/093/095 сохраняются; FE-ADR-091 раскрыт test-only Harness SP-04. |

Редакция синхронизирует архитектурную семантику и собственные таблицы/диаграммы; она не подтверждает работоспособность SDK или платформ. Результаты экспериментов, зафиксированный OpenAPI и фактическая приёмка требуются отдельно. Новые production-сервисы и голосовые состояния не добавлены; кабинет и учебные экраны расширяют scope v2.0. Новые технические детали SHOULD/BASELINE требуют реализации и проверки.

### 12.1. Проверка v2.0

- Voice flow (§6), его четыре endpoints, readiness, stop intent, таймер, Resume и cleanup сохраняются.
- Кабинет не создаёт Room, не требует Lesson ID и не блокирует голосовой допуск из-за незавершённых задач.
- Core read model единственный источник порядка, eligibility, Knowledge, Problem Score и Assessment; нет client-side P/K/S, Stage Score, старого CEFR по покрытию Known или optimistic scoring.
- Пять проверенных упражнений дают Completed независимо от accuracy; повторение не изменяет first independent outcome. Excluded не равен Completed.
- Open/start/submit/tutor разделены, private answers не отправляются до разрешённой помощи/feedback; pending не checked.
- История 95 FE-ADR и 12 исходных spikes сохранена; изменения scope помечены приложением C. Тестовые и межсервисные дополнения не считаются выполненной реализацией.


## Приложение A. ADR Registry

Диапазон FE-ADR-001–095 закрыт решениями по десяти блокам. Статус Approved относится к исходному архитектурному выбору v1.x. Для затронутых ADR действует supersession/extension в приложении C; исходные строки сохранены дословно и не являются альтернативной текущей спецификацией. Уточнения и проверки отмечены в соответствующих разделах. Номера вариантов сохранены из исходного обсуждения.


### Блок 01 — Product Scope & Frontend Boundaries

Подробности: §1, §2.

| ADR | Статус | Выбранный вариант | Семантика |
|---|---|---|---|
| FE-ADR-001 · Product Scope | Approved | A — Voice Call Only | Голосовые Trial и Regular в Mini App. Остальные сценарии в Telegram. |
| FE-ADR-002 · Lesson Entry Point | Approved | B — Manual Join | Join только после действия ученика. |
| FE-ADR-003 · Lesson Identification | Approved | A — Explicit Lesson ID | Ссылка на конкретный Lesson, ownership проверяет Core. |
| FE-ADR-004 · Telegram Entry Points | Approved | A — Contextual Entry Points Only | Кнопки в подтверждениях, переносах и напоминаниях. |
| FE-ADR-005 · Frontend Responsibility & State Ownership | Approved | A — Thin Client | Границы Frontend, Core, Agent Service и LiveKit. |
| FE-ADR-006 · Trial & Regular Lesson Interface | Approved | A — Unified Interface | Один voice-first интерфейс для Trial и Regular. |
| FE-ADR-007 · Supported Platforms | Approved | B — Mobile First, Cross-Platform | iOS, Android, macOS, Windows, Linux. Mobile First. |

### Блок 02 — User Flows & Navigation

Подробности: §2, §4, §6.

| ADR | Статус | Выбранный вариант | Семантика |
|---|---|---|---|
| FE-ADR-008 · Screen Architecture | Approved | B — Separate Screens, Single Flow | Preparation, Call, Completion в едином flow. |
| FE-ADR-009 · Preparation Screen Functionality | Approved | A — Minimal Preparation | Аватар, данные урока, доступность и CTA. |
| FE-ADR-010 · Lesson Availability UX | Approved | B — Dynamic Availability | Countdown и серверное подтверждение допуска. |
| FE-ADR-011 · Call Termination UX | Approved | B — Always Confirm | Подтверждение ручного End, немедленный local stop. |
| FE-ADR-012 · Mini App Closing & Minimization | Approved | A — Closing Ends Lesson | Подтверждённое закрытие выражает Stop Intent. Фон уточнён ADR-061. |
| FE-ADR-013 · Completion Screen Functionality | Approved | B — Contextual Completion | Итог из Core, длительность и следующий шаг. |
| FE-ADR-014 · Re-entry & Session Resumption | Approved | B — Manual Resume | Локальный SDK reconnect, явный Resume при повторном входе. |
| FE-ADR-015 · Navigation Architecture | Approved | A — State-Driven Navigation | Экран определяется lifecycle. Возврат закрывает Mini App. |
| FE-ADR-016 · Entry State Resolution | Approved | B — Preparation Screen with Availability States | Причины недоступности в Preparation. Lesson outcome в Completion. |

### Блок 03 — UI/UX & Visual Design System

Подробности: §2, §6.

| ADR | Статус | Выбранный вариант | Семантика |
|---|---|---|---|
| FE-ADR-017 · Visual Identity | Approved | A — Premium Minimalism | Премиальный минимализм и личность Саши. |
| FE-ADR-018 · Color System & Theme | Approved | A — Dark Only | Единая тёмная тема. |
| FE-ADR-019 · Tutor Representation | Approved | A — Photorealistic Human Avatar | Общий статичный реалистичный портрет ИИ-репетитора. |
| FE-ADR-020 · Preparation Screen Design | Approved | A — Centered Minimalism | Центральная композиция и нижний CTA. |
| FE-ADR-021 · Call Screen Design | Approved | A — Classic Voice Call | Lesson Header, Tutor Area и Call Controls. |
| FE-ADR-022 · Call Controls | Approved | A — Essential Controls | Mute/unmute и End. |
| FE-ADR-023 · Voice Activity Visualization | Approved | B — Animated Avatar Ring | Кольцо и текстовый статус агента. |
| FE-ADR-024 · Lesson Timer | Approved | A — Elapsed Time | Прошедшее учебное время, подтверждённая итоговая длительность. |
| FE-ADR-025 · Completion Screen Design | Approved | B — Result-Centered Completion | Символ, итог, фактическое время, возврат в чат. |
| FE-ADR-026 · Typography | Approved | D — San Francisco + Inter | Системный SF на Apple, локальный Inter на других платформах. |
| FE-ADR-027 · Spacing, Shapes & Design Tokens | Approved | A — Soft Minimalism + Design Tokens | CSS tokens, шкала 4 px и мягкие скругления. |
| FE-ADR-028 · Animations & Transitions | Approved | B — Subtle Motion Design | Нативный CSS motion и reduced motion. |
| FE-ADR-029 · Responsive Design | Approved | A — Constrained Layout | Один layout до 480 px, safe areas, portrait/landscape. |
| FE-ADR-030 · Telegram Viewport & Fullscreen | Approved | B — Fullscreen Always + Fallback | Fullscreen с Expand fallback и безопасным закрытием. |
| FE-ADR-031 · Accessibility | Approved | A — Basic Accessibility | Базовый контраст, текстовые статусы и цели 44 × 44. |

### Блок 04 — Frontend Technical Architecture

Подробности: §3, §5.

| ADR | Статус | Выбранный вариант | Семантика |
|---|---|---|---|
| FE-ADR-032 · Frontend Framework | Approved | A — React + TypeScript | React UI, строгая типизация. |
| FE-ADR-033 · Build Tool & Package Management | Approved | A — Vite + Node.js + pnpm | Vite, Node LTS и pnpm, статическая SPA. |
| FE-ADR-034 · Styling Architecture | Approved | C — UI Component Library | Адаптированные primitives и собственный call UI. |
| FE-ADR-035 · UI Component Library | Approved | A — shadcn/ui + Base UI + Tailwind CSS | shadcn/ui, Base UI и Tailwind CSS. |
| FE-ADR-036 · Code Organization & Module Boundaries | Approved | B — Lightweight Modular Architecture | Границы UI, lesson и integrations. |
| FE-ADR-037 · Component Architecture | Approved | B — Presentational Components + Application Hooks | Props и application hooks. Room вне жизненного цикла UI. |
| FE-ADR-038 · Telegram SDK Integration | Approved | B — @tma.js/sdk + React Bindings | Однократная интеграция SDK и dev/test mock. |
| FE-ADR-039 · LiveKit SDK Integration | Approved | C — Hybrid Integration | LiveKit client, React hooks/renderer, одна Room. |
| FE-ADR-040 · API Client Architecture | Approved | B — openapi-typescript + openapi-fetch | OpenAPI, openapi-typescript и openapi-fetch. |
| FE-ADR-041 · Configuration & Environment | Approved | A — Build-Time Configuration | Типизированный build-time env, секреты на сервере. |
| FE-ADR-042 · Dependency Policy | Approved | B — Pragmatic Dependencies | Lockfile и согласование значимых зависимостей. |

### Блок 05 — Frontend State Management

Подробности: §3, §4.

| ADR | Статус | Выбранный вариант | Семантика |
|---|---|---|---|
| FE-ADR-043 · State Model & Ownership | Approved | B — Independent State Domains + Derived Presentation State | Пять независимых доменов, производный UI. |
| FE-ADR-044 · State Management Library | Approved | B — Zustand + детерминированная State Machine | Один LessonStore и чистая State Machine. |
| FE-ADR-045 · Lesson Lifecycle State Machine | Approved | B — Explicit Lifecycle State Machine | Восемь lifecycle-состояний. |
| FE-ADR-046 · State Transitions & Events | Approved | B — Typed Events + Deterministic Transitions + Guards | Типизированные события, guards и терминальный приоритет. |
| FE-ADR-047 · Side Effects & Lifecycle Coordination | Approved | B — Lesson Coordinator | Один независимый от React Lesson Coordinator. |
| FE-ADR-048 · LiveKit Room Ownership | Approved | C — Dedicated VoiceClient Ownership | VoiceClient владеет Room, React получает её через Provider. |
| FE-ADR-049 · Concurrency & Race Conditions | Approved | B — Controlled Concurrency | Single flight, AbortController, Operation Generation; readiness текущего connection_epoch и приоритет End. |
| FE-ADR-050 · State Persistence & Restoration | Approved | A — Stateless Frontend | Только RAM; новый запуск читает Core, принятый Stop Intent восстанавливает Ending. |
| FE-ADR-051 · Derived State & UI Synchronization | Approved | B — Centralized Presentation Selectors | Чистые selectors и приоритеты представления. |

### Блок 06 — LiveKit & Voice Interaction

Подробности: §5, §6, §10.

| ADR | Статус | Выбранный вариант | Семантика |
|---|---|---|---|
| FE-ADR-052 · Voice Connection Flow | Approved | B — Media First | Микрофон до Join, публикация после допуска. |
| FE-ADR-053 · Microphone Permission & Audio Initialization | Approved | B — LiveKit Native Audio Initialization | LiveKit capture, системный input и жизненный цикл трека. |
| FE-ADR-054 · Audio Readiness | Approved | C — Combined Readiness | Client+Agent Ready текущего epoch в Core Barrier; Core start ack до таймера/приветствия. |
| FE-ADR-055 · Microphone Management | Approved | A — Track Mute / Unmute | Mute опубликованного трека и сохранение при reconnect. |
| FE-ADR-056 · Audio Playback & Autoplay | Approved | A — Autoplay Only | Только autoplay, блокировка означает ошибку подключения. |
| FE-ADR-057 · Agent State Synchronization | Approved | A — Native LiveKit Agent State | Нативный Agent State в LiveKit. |
| FE-ADR-058 · Audio Activity Visualization | Approved | B — LiveKit Audio Level + CSS | Уровень трека Саши и локальное CSS-кольцо. |
| FE-ADR-059 · Lesson Timer Synchronization | Approved | C — Server-Authoritative Timer + Local Interpolation | Agent timer с паузой по наблюдаемой потере readiness, Core Snapshot и локальная интерполяция. |
| FE-ADR-060 · Reconnect & Session Recovery | Approved | A — LiveKit Reconnect Only | SDK reconnect в той же Room, повторный барьер без нового старта; ручной Resume по допуску. |
| FE-ADR-061 · Background & Foreground Behavior | Approved | B — Foreground Only | Local stop/unpublish и один best-effort ready=false в фоне, сверка и актуальная readiness при возврате. |
| FE-ADR-062 · Voice Termination & Resource Cleanup | Approved | B — Local Stop First + Server Reconciliation | Local stop, идемпотентный cleanup, подтверждение Core. |

### Блок 07 — Core API Integration & Security

Подробности: §4, §5, §10.

| ADR | Статус | Выбранный вариант | Семантика |
|---|---|---|---|
| FE-ADR-063 · Authentication Architecture | Approved | A — Direct Telegram initData Authentication | Raw Telegram initData в запросах Core. |
| FE-ADR-064 · Lesson ID & Launch Parameters | Approved | A — URL Query Parameter | lesson_id в URL, initData через SDK. |
| FE-ADR-065 · Public API Surface | Approved | A — Minimal Resource-Oriented API | Четыре публичных lesson endpoints. |
| FE-ADR-066 · Lesson Context & Availability Contract | Approved | B — Business Data + Computed Capabilities | Core вычисляет can_join, can_resume и причину. |
| FE-ADR-067 · Join & Resume Contract | Approved | B — Explicit Join Intent | Явные join/resume intent, ответ с сессией и токеном. |
| FE-ADR-068 · Audio Readiness Handshake | Approved | B — Core-Coordinated Readiness | Client/Agent Ready текущих session/connection_epoch сходятся в Core Barrier; потеря отзывает попытку. |
| FE-ADR-069 · Lesson Status & Timer Synchronization | Approved | B — Lifecycle-Aware Polling | Polling по фазам, revision и защита от stale responses. |
| FE-ADR-070 · End & Stop Intent Contract | Approved | B — Asynchronous Durable Stop Intent | Lesson-scoped durable Stop Intent, 202 и асинхронный исход; pre-start End → Cancelled без расхода Trial. |
| FE-ADR-071 · Idempotency, Retry & Timeouts | Approved | A — No Automatic Retry | Повтор вручную с тем же ключом после сверки. |
| FE-ADR-072 · API Error Contract & Runtime Validation | Approved | B — Typed Error Contract + Boundary Validation | Типизированные ошибки и проверка критичных ответов. |
| FE-ADR-073 · Security & Privacy | Approved | A — Basic Security | HTTPS/WSS, ownership и scoped LiveKit credentials. |

### Блок 08 — Error Handling & Recovery UX

Подробности: §2.3, §5, §6.

| ADR | Статус | Выбранный вариант | Семантика |
|---|---|---|---|
| FE-ADR-074 · Error Presentation Architecture | Approved | B — Contextual Error Presentation | Inline, Recovery и Blocking ошибки. |
| FE-ADR-075 · Initialization & Availability Errors | Approved | B — Reason-Specific Presentation & Recovery | Отдельные бизнес-причины и техническое восстановление. |
| FE-ADR-076 · Microphone & Connection Errors | Approved | B — Reason-Specific Error + Manual Recovery | Причина аудиосбоя, cleanup и явный повтор. |
| FE-ADR-077 · Active Lesson & Recovery Errors | Approved | A — Fail Fast | Локальная остановка при существенной ошибке, штатный SDK reconnect сохраняется. |
| FE-ADR-078 · Termination & Unknown Outcome | Approved | B — Bounded Waiting + Manual Recovery | Ограниченное ожидание и допустимый ручной повтор End. |
| FE-ADR-079 · Global Error Boundary | Approved | A — Single Global Error Boundary | Одна аварийная граница и Emergency Cleanup. |

### Блок 09 — Frontend Observability

Подробности: §7, §10, B.

| ADR | Статус | Выбранный вариант | Семантика |
|---|---|---|---|
| FE-ADR-080 · Frontend Observability Architecture | Approved | B — Unified OpenTelemetry Integration | Unified OTel/OpenObserve. Клиентские traces исключены ADR-082. |
| FE-ADR-081 · Structured Logging & Event Registry | Approved | B — Typed Event Registry | Централизованный типизированный Event Registry. |
| FE-ADR-082 · Distributed Tracing & Correlation | Approved | A — Business Identifiers Only | Корреляция по четырём IDs без client traces. |
| FE-ADR-083 · Metrics & Voice Quality Diagnostics | Approved | B — Event-Derived Metrics + Basic Voice Diagnostics | Метрики из событий и базовая диагностика связи. |
| FE-ADR-084 · Telemetry Privacy & Reliability | Approved | A — Immediate Best-Effort Delivery | Немедленная best-effort доставка разрешённых событий. |
| FE-ADR-085 · Local Development & Agent Debugging | Approved | B — Agent-Friendly Development Environment | Dev/test debug snapshot, mocks и fixtures. |

### Блок 10 — Testing, Deployment & Implementation

Подробности: §8, §9, §11.

| ADR | Статус | Выбранный вариант | Семантика |
|---|---|---|---|
| FE-ADR-086 · Testing Architecture | Approved | B — Layered Testing Architecture | Unit, Integration, Contract, E2E, 29 сценариев. |
| FE-ADR-087 · Testing Tools & Frameworks | Approved | A — Vitest + React Testing Library + Playwright | Vitest, RTL/jsdom, Playwright и OpenAPI tooling. |
| FE-ADR-088 · Mocking & Test Fixtures | Approved | B — Integration Boundary Mocking + Shared Fixtures | Подмены внешних зависимостей и общие fixtures. |
| FE-ADR-089 · End-to-End Voice Testing | Approved | B — Full Voice E2E with Synthetic Audio | Реальные сервисы и синтетический двусторонний аудиоцикл. |
| FE-ADR-090 · UI & Platform Compatibility Testing | Approved | B — Automated Browser Testing + Manual Platform Smoke Tests | Playwright, visual regression и реальный Telegram smoke. |
| FE-ADR-091 · Autonomous Coding-Agent Testing | Раскрыт в SP-04 | DEFERRED → SP-04 | Автономная verification раскрыта единым test-only Harness. Отдельная глобальная Quality Gates policy вне scope; existing frontend CI/DoD сохранены. |
| FE-ADR-092 · Build & Deployment Architecture | Approved | A — Docker + Nginx | Статический образ Nginx через Docker Compose. |
| FE-ADR-093 · CI/CD & Quality Gates | Approved | B — Automated CI + Manual Production Deployment | Автоматический CI и ручной запуск production deployment. Coding-агентам запрещены prod deploy/config/restart/data-write credentials; разрешённая read-only диагностика — по R-006.7. |
| FE-ADR-094 · Technical Spike Registry | Approved | B — Risk-Based Technical Spikes | 12 spikes, 5 P0 и 7 P1, все Pending. |
| FE-ADR-095 · Implementation Strategy & Definition of Done | Approved | C — Foundation First + Vertical Slices | Минимальный фундамент, вертикальные сценарии и два уровня DoD. |

## Приложение B. Event Registry baseline

42 исходных события FE-ADR-081. Уровни и имена приведены для синхронизации с Core и Agent Service. События описывают наблюдаемые этапы. Бизнес-состояние поступает из Core.

| Группа | События и уровни |
|---|---|
| Application & Telegram | `app.initialized` (INFO), `app.initialization.failed` (ERROR), `app.foreground.entered` (INFO), `app.background.entered` (INFO), `telegram.initialization.failed` (ERROR), `app.unhandled_error` (ERROR) |
| Core API | `api.request.started` (DEBUG), `api.request.completed` (DEBUG), `api.request.failed` (WARN), `api.request.timeout` (WARN), `api.response.invalid` (ERROR) |
| Lesson Lifecycle | `lesson.context.loaded` (INFO), `lesson.state.changed` (INFO), `lesson.join.requested` (INFO), `lesson.join.succeeded` (INFO), `lesson.join.failed` (ERROR), `lesson.resume.requested` (INFO) |
| Microphone | `microphone.capture.requested` (INFO), `microphone.capture.succeeded` (INFO), `microphone.capture.failed` (WARN), `microphone.track.published` (INFO), `microphone.mute.changed` (INFO), `microphone.mute.failed` (WARN) |
| LiveKit & Readiness | `voice.room.connecting` (INFO), `voice.room.connected` (INFO), `voice.room.connection_failed` (ERROR), `voice.room.disconnected` (INFO), `audio.playback.blocked` (WARN), `voice.readiness.requested` (INFO), `voice.readiness.confirmed` (INFO), `voice.readiness.timeout` (ERROR) |
| Reconnect & Timer | `voice.reconnect.started` (WARN), `voice.reconnect.succeeded` (INFO), `voice.reconnect.failed` (ERROR), `lesson.timer.synchronized` (DEBUG), `lesson.timer.sync_failed` (WARN) |
| Termination & Cleanup | `lesson.end.requested` (INFO), `lesson.end.accepted` (INFO), `lesson.end.outcome_unknown` (WARN), `lesson.terminal.confirmed` (INFO), `voice.cleanup.completed` (INFO), `voice.cleanup.failed` (ERROR) |


### Learning Event Registry extension (BASELINE / SHOULD)

| Группа | Кандидаты событий |
|---|---|
| Cabinet | `learning.roadmap.loaded` INFO, `learning.roadmap.load_failed` WARN, `learning.assessment.loaded` INFO |
| Content | `learning.task.open_requested` INFO, `learning.content.ready` INFO, `learning.content.failed` WARN |
| Execution | `learning.exercise.start_requested` INFO, `learning.exercise.submit_requested` INFO, `learning.exercise.result_received` INFO, `learning.operation.outcome_unknown` WARN, `learning.task.snapshot_reconciled` DEBUG |
| Tutor | `learning.tutor.turn_requested` INFO, `learning.tutor.turn_received` INFO, `learning.tutor.turn_failed` WARN |

Только разрешённые IDs, технический status/reason и duration. События не являются источником учебных фактов. Имена и точные атрибуты согласовать с Core/Agent; исходный voice registry сохраняется.

## Приложение C. Decision Traceability — v2.0

Применяется поверх исторических FE-ADR-001–095. Все остальные решения v1.1 остаются действующими без изменения. Статусы ниже описывают согласованные продуктовые изменения, **SHOULD** — техническое предложение для реализации, не новый отдельно принятый ADR.

| ID | Статус | Исходные ADR | Решение v2.0 |
|---|---|---|---|
| FE-V2-001 | Supersedes in part | 001,004 | Voice-only заменён на voice + learning cabinet; отдельный вход в кабинет; contextual lesson links сохранены |
| FE-V2-002 | Extends | 005,008,013,015,016,029,030 | Thin client, voice screens без изменения; кабинет, responsive exercise/tutor, assessment, reload из Core |
| FE-V2-003 | Extends | 036,037,043,044,047,049–051 | Отдельный learning state и lightweight coordinator/store по SHOULD, Core truth, no optimistic completion, RAM only |
| FE-V2-004 | Extends | 063–065,071–073 | Четыре voice endpoints остаются; девять logical Learning APIs, auth, recovery и private answers; launch/DTO freeze pending |
| FE-V2-005 | Product v6.0 | 001,005 | Roadmap + entitlement, prerequisites, и независимость voice; five exercises + optional theory; no Stage Score/Problem Types |
| FE-V2-006 | Product v6.0 | 001,005 | Tutor consultative and scoped; material help provenance in Core; no task mutation by chat |
| FE-V2-007 | Product v6.0 | 001,005,051 | Core Assessment: 3 skills, scores/CEFR/preliminary, no fake values, no frontend calculation |
| FE-V2-008 | Extends | 074,075,079–088,090,095 | Contextual learning errors, extension of existing telemetry, verification, release scope; voice registry and spikes preserved |

### Change history

- v1.0: начальная архитектура, FE-ADR-001–095.
- v1.1: Cross-Specification Review — readiness, End, recovery, observability/verification.
- v2.0: Product v6.0 / Core v2.0 — два независимых формата обучения, кабинет, UI Tasks, AI Tutor, Student Assessment; обновлены границы, API, состояния и проверочные сценарии. Не меняет согласованный voice protocol, платформы, дизайн-токены, стек, auth, deployment и исходные реестры. Cross-spec audit completed at specification level; exact schemas, technical verification and implementation remain pending.
