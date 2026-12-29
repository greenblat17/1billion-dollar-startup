# Speaky Core
## Architecture Specification v1.3 — consolidated explanatory edition

**Редакция:** v1.2 с согласованными уточнениями Cross-Specification Review: Grammar prerequisites, Grammar/Vocabulary successor и приоритет отказа, детерминированные переходы CEFR; единая семантика voice readiness/End, execution fencing и начала Teaching Action. Архитектурные границы, объяснения и исходные CORE-ADR/CF/CR сохранены.

**Дата:** 10 декабря 2026 · **Статус:** согласованные продуктовые уточнения и техническая конкретизация межсервисных контрактов; реализация, wire/OpenAPI freeze и Technical Spikes не подтверждены.
**Baseline:** CORE-ADR-001–100, CF-001–015, CR-001–007, R-001A/R-001B, R-002.1–002.5, R-003–005, R-006.1–006.7; SP-02 v1.2 и согласованные уточнения Cross-Specification Review (CSAR-001–007); совместная редакция SP-01 v2.2, SP-03 v1.1 и SP-04 v1.1.
**Аудитория:** разработчики и coding-агенты Speaky.

### Как читать документ

MUST — решение, согласованное в обсуждении; SHOULD — предложенная реализация; TBD — незафиксированная деталь; SPIKE — проверка гипотезы; EXPERIMENTAL — кандидат числового параметра, не утверждённое окончательное значение; SUPERSEDED — прежнее решение, заменённое последующим. Схемы и названия операций ниже описывают семантику, не утверждённые OpenAPI/DDL. Слова «Engine», «Context», «Roadmap» не подразумевают отдельный сервис или таблицу.

**Ограничение источников:** историческая база v1.2 перечислена в §15.5: SP-01 v2.1, Personalized Learning v5.5 и реконструированные CORE-ADR/CF/CR. Полные исходные стенограммы отдельно не подтверждены. Последние согласованные R имеют приоритет над CR, CR над CF, CF над исходными ADR в явно изменённых вопросах; настоящие согласованные CSAR-уточнения применяются к указанным ими областям, а не переопределяют весь baseline. Текстовое уточнение пользователя имеет приоритет над более ранним выбором варианта. INFRA-Q06 B сохраняет отдельные сроки внедрения Observability, INFRA-Q04 A — diagnostic-only production access. Данная редакция синхронизируется с SP-01 v2.2/SP-03 v1.1/SP-04 v1.1. Техническая поддержка SDK, wire schemas, Spikes и реализация этим текстом не объявляются проверенными; сохранённые исходные файлы и Notion не изменяются.

### Порядок знакомства с архитектурой

Если вы только пришли в Speaky, начните с §1–3: кто такой ученик, почему урок не равен звонку и где хранится истина о продукте. Затем прочитайте §4–7, чтобы понять поведение продукта. §8 описывает, как это состояние переживает перезапуск. §9 соединяет компоненты в реальные сквозные сценарии; §10–12 объясняют контракты, отказы и реализацию. §13 подробно описывает общую Observability для двух сервисов и Testing & Evaluation Harness. §14–15 нужны при принятии решений и подготовке задач.

В каждом разделе примеры и диаграммы объясняют уже принятые правила. Они не предписывают дополнительные классы, события, таблицы или API. Иллюстративные IDs, имена тем, времена и суммы не являются конфигурацией продукта.

## Содержание

1. [System Overview & Invariants](#section-1)
2. [High-Level Architecture](#section-2)
3. [Domain Model & Student](#section-3)
4. [Lessons & Scheduling](#section-4)
5. [Learning Engine](#section-5)
6. [Billing](#section-6)
7. [Telegram, Notifications & Auth](#section-7)
8. [Data Architecture](#section-8)
9. [Core Execution Flows](#section-9)
10. [API & Cross-Service Compatibility](#section-10)
11. [Reliability, Security & Deletion](#section-11)
12. [Implementation Architecture](#section-12)
13. [Observability, Testing & Spikes](#section-13)
14. [Open Decisions & Consistency Review](#section-14)
15. [Decision Traceability](#section-15)

---

<a id="section-1"></a>
## 1. System Overview & Invariants

### 1.1. Зачем нужен Core

Представьте ученика, который в понедельник записался на урок в Telegram, в среду поговорил с Сашей, а в четверг открыл чат. Модель может помнить, о чём они говорили, но из самого текста разговора нельзя надёжно узнать, был ли урок действительно проведён, какие задачи ученик освоил и оплачен ли следующий месяц. Даже если модель уверенно ответит «ты записан», записи может не существовать.

Core — прикладная система, которая хранит эти факты и управляет их изменением. Agent — система исполнения диалога. Если завтра сменится модель или голосовой провайдер, расписание, задачи и подтверждённый прогресс должны остаться. Это основная причина разделения.

| Потребность | Где решается | Почему |
|---|---|---|
| Записаться на урок | Lessons | Нужна проверяемая запись, а не обещание модели |
| Учиться последовательно | Learning Engine | Нужны одинаковые правила для всех исполнений |
| Получить естественный ответ | Agent | Контекст, реплики и взаимодействие с SDK |
| Продолжить после сбоя | Persistence и durable jobs | Работа не может зависеть от одного процесса |
| Получить доступ к уроку | Billing и Lessons | Оплата и допуск — проверяемые бизнес-факты |

### 1.2. Как выглядит путь ученика

Speaky — персональный ИИ-репетитор английского языка, не просто conversational AI. Саша — один логический репетитор в Telegram и голосовых уроках Mini App. Продукт ведёт ученика от цели и первоначальной диагностики к индивидуальной программе, регулярным занятиям и оценке прогресса. Общение в Telegram доступно без подписки. Уроки регулярного обучения требуют оплаченного периода; один состоявшийся бесплатный Trial; отсутствие идеальной диагностики не мешает обучению.

```mermaid
flowchart LR
 A[Telegram onboarding] --> B[Trial]
 B --> C[Initial Assessment]
 C --> D[Roadmap + delivery]
 D --> E[Agreed regular schedule]
 E --> F[Subscription]
 F --> G[Regular lesson]
 G --> H[Observations]
 H --> I[Knowledge status and deterministic Roadmap / CEFR update]
 I --> G
```

MUST: Core определяет, чему учить, Agent — как вести взаимодействие в рамках выбранного действия. Core владеет бизнес-фактами; Agent не придумывает бронирование, уровень, оплату, прогресс. Диалог и бизнес-статусы независимы. Один AI execution на ученика; voice имеет приоритет; разные ученики могут обслуживаться параллельно. Факты сохраняются до подтверждения успеха. Не допускается прямой доступ одного сервиса к схеме другого. Отказы/перезапуски не должны удваивать бизнес-эффекты. Ученик может менять активность, задавать вопросы, завершать занятие; план не ограничивает его волю.

Вне MVP: Homework и связанные с ним модели/прогнозы; Reading/Writing как полноценные учебные skills, Pronunciation как отдельный skill; несколько тарифов, лимиты количества уроков, произвольные дополнительные регулярные уроки, отдельный Assessment Engine, отдельный Hypothesis Resolution Engine, Teaching Effectiveness Score, event sourcing, универсальный workflow engine, межсервисная шина, отдельный memory service, собственный media pipeline, multi-agent coordinator. SP-01 §1.3 сохраняет прочие ограничения. Не добавлять сущности «для будущего».

<a id="section-2"></a>
## 2. High-Level Architecture

### 2.1. Почему модульный монолит

Расписание и подписка тесно связаны: подтверждение оплаты может привести к созданию ближайшего урока. Если сделать каждую область отдельным сетевым сервисом, появятся распределённые транзакции и новые отказные сценарии. В Core это части одной Go-кодовой базы с явными владельцами правил и общей PostgreSQL. При этом длительный аналитический запрос не должен занимать обработчик входящего webhook — для такой работы есть Worker.

### 2.2. Граница системы и транспорт

```mermaid
flowchart TD
 T[Telegram API] --> C[Core API Go]
 M[Mini App TypeScript] --> C
 C --> DB[(PostgreSQL core)]
 W[Core Worker Go] --> DB
 C --> P[Agent API Python]
 W --> P
 P --> C
 P --> A[(PostgreSQL agent / pgvector)]
 V[Agent Voice Worker] --> A
 V --> C
 V <--> L[LiveKit Server]
 M <--> L
 W --> X[LLM analysis provider]
 V --> Y[LLM STT TTS]
 W --> T
 C --> Z[Payment provider]
```

Core — модульный монолит Go с API и Worker из одной кодовой базы. Модули организованы по бизнес-областям: Students, Lessons, Learning (catalog/analysis/roadmap/execution), Billing, Telegram, Notifications. Границы — ownership данных и use cases; прямые типизированные вызовы внутри процесса вместо event bus. Модуль не должен менять чужие таблицы в обход владельца; межмодульные транзакции организует прикладной use case. Названия подпакетов и точные интерфейсы SHOULD.

| Компонент | Ответственность |
|---|---|
| Core API | входящие запросы, авторизация, mutations, контекст, join/end, webhook, сервисные контракты |
| Core Worker | долговечные jobs: text turn, анализ, уведомления, доставка, расписание, renewal, удаление |
| Agent API/Worker | text/voice runtime, admission, workflow, history, prompts, tools, memory, finalization |
| PostgreSQL | схемы core и agent, отдельные роли, транзакционные данные и очереди; pgvector у Agent |
| Mini App | UI звонка, initData, join/end, подключение LiveKit; не хранит авторитетный прогресс |
| LiveKit | media room/transport; Core управляет доступом, room/dispatch/token; Agent runtime и готовностью |

### 2.3. Из чего состоит Core внутри

```mermaid
flowchart TB
 subgraph Core[Одна Go-кодовая база]
  API[API process] --> UC[Use cases]
  W[Worker process] --> UC
  UC --> S[Students]
  UC --> L[Lessons]
  UC --> E[Learning Engine]
  UC --> B[Billing]
  UC --> T[Telegram]
  UC --> N[Notifications]
  S --> PG[(core schema)]
  L --> PG
  E --> PG
  B --> PG
  T --> PG
  N --> PG
  W --> Q[Durable queue]
  Q --> PG
 end
 UC --> A[Agent API]
 E --> M[Analytical LLM client]
```

Use Case — функция прикладного уровня, которая координирует бизнес-операцию. Например, подтверждение оплаты требует проверить Payment, обновить оплаченный период и надёжно запланировать создание ближайшего Lesson. Это не три независимых сообщения, которые могут потеряться. Локальные изменения и намерение выполнить обязательную фоновую работу фиксируются согласованно. Worker исполняет долгую работу отдельно.

Схема показывает логическое взаимодействие, а не обязательную структуру импортов. Модули не должны зависеть от внутреннего SQL других областей. Общие правила можно реализовать простыми Go-функциями; отдельный orchestrator framework не нужен.

### 2.4. Два различных применения LLM

```mermaid
flowchart LR
 U[Реплика ученика] --> A[Agent SDK]
 A --> R[Ответ или Tool call]
 R --> C[Core validates business action]
 H[Завершённый transcript] --> W[Core Worker]
 W --> Q{Lesson type}
 Q -->|Trial| I[Initial Assessment]
 Q -->|Regular| L[Observations]
 I --> V[Validate structured result]
 L --> V
 V --> D[Deterministic business rules]
 D --> P[(Learning state)]
```

В Agent модель разговаривает и может запрашивать инструменты. В Core модель извлекает смысл из свидетельств: например, распознаёт, что ученик правильно использовал определённую конструкцию. Её JSON ещё не является изменением базы. Core проверяет идентификаторы, допустимость и актуальность, затем сам рассчитывает последствия.

LLM: каждый сервис вызывает модель сам в своей области; Core использует тонкий аналитический client и структурированный output без agent loop; Agent использует SP-01 SDK и диалоговые инструменты. Не использовать LLM там, где правило детерминировано. HTTP внутри приватной сети с s2s auth, OpenAPI в Git. Очередь PostgreSQL, River после spike. Никаких cross-schema FK/queries.

<a id="section-3"></a>
## 3. Domain Model & Student

### 3.1. Сущности и ownership

**Сущность** — объект с собственной идентичностью и жизненным циклом. Не каждое понятие архитектуры является сущностью. Например, Roadmap показывает набор задач, а не представляет второй набор тех же данных. Student Context собирается на чтении, поскольку старый сохранённый снимок может сообщить агенту уже отменённое время урока.

```mermaid
flowchart TB
 S[Student] --> G[Learning Goal]
 S --> L[Lesson]
 S --> R[Regular Schedule]
 S --> B[Subscription]
 G --> T[Learning Tasks]
 T --> ST[Stage Attempts]
 ST --> AR[Action Results]
 L --> LA[Lesson Analysis]
 L -. logical reference .-> V[Agent Voice Conversation]
 S -. logical reference .-> M[Agent Personal Memory]
 T --> RM[Computed Roadmap]
```

Пример: у ученика один Student ID, два проведённых Lesson, одна действующая Learning Goal и несколько задач. Технический reconnect может создать новую Voice Session в Agent, но не нового ученика или новый бизнес-урок. Логические ссылки на Agent не означают внешние ключи между схемами.

Student — собственный стабильный ID, не Telegram ID. Learning Goal — актуальная цель и история; Lesson — одна бизнес-сущность с типом Trial/Regular; Regular Schedule — правило повторения; Topic/Problem Type/Teaching Method/Action — учебные справочники; Learning Task — персональная единица решения одной проблемы; Stage Attempt/Action Result — исполнение и история; Lesson Analysis — авторитетный постурочный результат; Subscription/Payment — доступ и финансовые факты; Telegram Update/Delivery — надёжный вход/выход. Conversation/Voice Session/Workflow/Memory принадлежат Agent, Core хранит только ссылки. Roadmap — вычисляемое представление упорядоченных Tasks, не самостоятельная сущность. Student Context — операция чтения, не снимок в таблице.

### 3.2. Регистрация, цель, контекст

Регистрация только `/start`, повтор не сбрасывает данные. Telegram identity уникальна среди действующих студентов. Имя/обращение, timezone, предпочтения, самооценка входят в профиль. Единственное обязательное содержательное поле до Trial — основная цель. Goal Map объединяет категорию из [GoalCategory](../core/api/openapi/text-v1.yaml) и исходную формулировку ученика. Целевой CEFR и срок могут отсутствовать при регистрации. Целевой CEFR явно согласовывается до генерации Roadmap. Интенсивность определяется расписанием.

Во время знакомства `updateGoal` сохраняет однозначную цель сразу и исправляет ту же запись с сохранением `goal_id` (TG-13). При содержательной смене учебной цели с переходом на новую программу создаётся новая запись. Корректировка параметров сохраняет прежнюю запись. Актуальная цель всегда одна.

Self-Reported Skills: `students.self_reported_skills` JSONB, массив `{skill, assessment: strength|weakness, description}`; исходная формулировка, sparse, без баллов. Собирать при знакомстве, обновлять позже; передавать на Trial, Assessment, Roadmap. Самооценка — гипотеза, не доказательство; не меняет текущий Knowledge Status/метрики напрямую. При Initial Assessment может быть исходным ориентиром CEFR по fallback-правилу и повлиять на первоначальные lower-level assumptions (§5.2.4). Фактические свидетельства приоритетны.

Lifecycle вычисляется из фактов, без отдельной state machine/колонки: New Student, Trial Scheduled, Trial Completed, Regular Learning. Точные guards SHOULD: наличие действующего Trial → Trial Scheduled; факт состоявшегося Trial → Trial Completed даже при pending analysis/roadmap; начатое регулярное обучение → Regular Learning. Отмена/No-show без состоявшегося Trial возвращает возможность записи. Истечение подписки не удаляет прогресс и не превращает ученика в нового. Приоритеты состояний и критерий начала Regular Learning подлежат формализации (P1-001). Assessment, delivery, subscription и Lesson Status — независимые факты, не подстатусы lifecycle.

### 3.3. Почему Lifecycle вычисляется, а не хранится отдельно

```mermaid
flowchart TD
 F[Current business facts] --> Q{Regular learning begun?}
 Q -->|Yes| R[Regular Learning]
 Q -->|No| T{Trial actually occurred?}
 T -->|Yes| C[Trial Completed]
 T -->|No| A{Active trial booking?}
 A -->|Yes| S[Trial Scheduled]
 A -->|No| N[New Student]
```

Это предложенная иллюстрация guards, не окончательная таблица приоритетов (P1-001). Ученик может быть Trial Completed, пока оценка ещё pending. Если хранить единый статус, который одновременно описывает уровень, оплату и доставку программы, число комбинаций быстро возрастёт. Поэтому эти факты независимы. Истечение подписки не означает потерю знаний или возвращение к onboarding.

### 3.4. Student Context как контракт чтения

Agent не должен собирать профиль множеством произвольных SQL-запросов. Единая операция выдаёт актуальное представление данных, необходимых для разговора. Изменение цели через Tool сначала подтверждается Core; только после этого агент использует новый факт.

Student Context возвращает профиль, текущую цель, самооценку, диагностический ориентир и его происхождение, nullable первоначальный/текущий вычисленный CEFR, lifecycle, readiness assessment/roadmap, оплаченный доступ, ближайший урок и учебный контекст, релевантные кандидатные проблемы. Null означает отсутствие вычисленного уровня, не A1. Ориентир сообщается только как предварительный; forecast либо использует подтверждённые входы действующей формулы, либо отсутствует с причиной. Context не содержит Agent memory/history. Точные имена DTO nullable/provenance полей уточняются в wire schema; их смысл не требует нового выбора. Актуальность проверяется при mutation, не по старому снимку.

<a id="section-4"></a>
## 4. Lessons & Scheduling

### 4.1. Модель урока

**Lesson** — бизнес-объект, существующий до, во время и после звонка. **Voice Session** — временное техническое исполнение в Agent. **Workflow** — смысловая последовательность этапов занятия. Урок на среду может существовать, когда LiveKit ещё не создал комнату; один урок может пережить несколько технических попыток. Эти различия важны для списания права на Trial и восстановления.

```mermaid
stateDiagram-v2
 [*] --> Scheduled
 Scheduled --> InProgress: Core accepts lesson_started after barrier
 Scheduled --> Cancelled: cancellation or explicit End before start
 Scheduled --> NoShow: admission window expired
 Scheduled --> Interrupted: startup failed
 InProgress --> InProgress: recoverable disconnect
 InProgress --> Completed: intended completion
 InProgress --> EndedEarly: voluntary early end
 InProgress --> Interrupted: terminal technical failure
 Completed --> [*]
 Cancelled --> [*]
 NoShow --> [*]
 EndedEarly --> [*]
 Interrupted --> [*]
```

Диаграмма показывает бизнес-состояния; connecting и reconnect не превращаются в новые статусы Lesson. При explicit end во время farewell учитываются фактически завершённые необходимые этапы. Точный контракт терминальных фактов — §10.1.

Lesson type Trial/Regular. Business status: Scheduled, In Progress, Completed, Cancelled, No-show, Interrupted, Ended Early. Connecting/recovering/active Voice Session — технические состояния Agent, не бизнес-статусы. Состоявшийся Trial определяется сохранённым Core `started_at`: оно устанавливается один раз по `lesson_started` после Combined Readiness Barrier актуального подключения. Completed/Ended Early/Interrupted после этого начала исчерпывают Trial. Cancelled, No-show и Interrupted до начала позволяют повторно записаться; explicit End до начала классифицируется Cancelled, техническая ошибка запуска — Interrupted. Дефицит диагностических данных не основание повторного Trial. Trial и Regular в одном модуле.

| Переход | Условие |
|---|---|
| Scheduled → In Progress | Core принял authenticated `lesson_started` после барьера актуального подключения; `started_at` сохранено один раз |
| Scheduled → Cancelled | отмена либо explicit End до сохранённого Core `started_at` |
| Scheduled → No-show | окно подключения истекло без начала; учитывать активную подготовку |
| Scheduled → Interrupted | окончательная ошибка запуска |
| In Progress → Completed | intended workflow завершён; explicit end во время farewell после необходимых этапов тоже допустим |
| In Progress → Ended Early | добровольное прекращение до intended finish |
| In Progress → Interrupted | terminal technical failure / reconnect timeout |

Классификация детерминированная по фактам Agent и Core, не LLM (§10.1). Terminal state не переписывается устаревшими callback. Technical recovery не завершает урок преждевременно. Прогресс, уже подтверждённый во время звонка, сохраняется независимо от исхода. Анализ независим от закрытия урока. Termination reasons сохраняются: workflow_completed, user_ended_call, lesson_time_limit, reconnect_timeout, provider_error, worker_crashed, startup_failed. Обычное истечение Lesson Timer инициирует wrap-up на безопасной границе; оно не означает автоматический Completed. Принудительный hard cap без выполненных обязательных этапов даёт Interrupted. Число для hard cap проверяется исходным spike, новый бизнес-статус не вводится.

### 4.2. Scheduling

**Regular Schedule** — правило повторения, например вторник и четверг в 19:00. **Materialization** — создание конкретного Lesson из этого правила. Если хранить сразу сотни будущих уроков, изменение расписания или истечение подписки потребует массовых корректировок. Согласованная модель хранит только ближайший регулярный урок.

```mermaid
flowchart TD
 E[Schedule agreed or changed / renewal / terminal regular lesson] --> Q{Nearest eligible occurrence exists?}
 Q -->|No| N[No future lesson created]
 Q -->|Yes| C{Current next lesson exists?}
 C -->|No| L[Create nearest Lesson]
 C -->|Yes| U[Reuse or update allowed next Lesson]
 L --> R[Plan reminders]
 U --> R
```

Пример: занятие во вторник завершилось — создаётся ближайшее занятие в четверг, если оно попадает в оплаченный период. Одноразовый перенос четверга на среду не означает, что все будущие четверги заменены средой. Для отменённого в будущем occurrence нельзя немедленно заново создать тот же отменённый урок. Точный ключ occurrence и ограничения переноса ещё должны быть утверждены (§14).

Trial: свободный выбор допустимого времени без pre-created slots; сервер проверяет конфликт и entitlement; повтор mutation идемпотентен. Перенос — тот же Lesson ID. Regular: только фиксированное повторяющееся расписание; не добавляем свободную запись/спонтанный дополнительный урок. Материализуем ровно один ближайший будущий регулярный урок, при действующей подписке и его старте внутри оплаченного периода. Создание после согласования расписания и оплаты, после любого terminal outcome текущего урока, после renewal/reactivation; если следующая дата за пределом периода — не создавать, предложить продление. Не генерировать горизонт 14 дней и не запускать ежедневную материализацию как основной механизм. Без отключения расписания в MVP. Постоянное изменение правила актуализирует ближайший урок; разовый перенос изменяет только ближайший Lesson, не расписание. Перенос ограничен следующей регулярной recurrence; точная проверка длительности/overrun TBD. Время ближайшего урока не должно повторно материализоваться после ранней отмены: stable occurrence identity и consumption — обязательный инвариант, способ хранения/unique key TBD (P1-003). Timezone/DST и boundary cases подлежат тестированию.

### 4.3. Admission, Combined Readiness и возврат в урок

**Admission** означает разрешение на участие, а не просто наличие URL комнаты. Core проверяет бизнес-право и ownership; Agent обеспечивает исключительность исполнения. Созданная Room или подключённый браузер сами по себе не доказывают, что ученик начал урок.

```mermaid
sequenceDiagram
 participant M as Mini App
 participant C as Core
 participant A as Agent
 participant L as LiveKit
 M->>C: read Lesson Snapshot
 M->>M: explicit action and local microphone readiness
 M->>C: join or resume
 C->>C: verify identity, time and entitlement
 C->>A: prepare voice execution
 A-->>C: reservation and room name
 C->>L: create room / dispatch
 C-->>M: scoped token, voice_session_id, connection_epoch
 M->>L: connect and publish audio
 M->>C: ready true for current connection
 A->>C: Agent Ready for current connection
 C-->>A: Combined Readiness Barrier satisfied
 A->>C: lesson_started for current connection
 C->>C: atomically persist started_at and In Progress
 C-->>A: start acknowledgement
 A->>A: start timers and greeting once
```

**Media First:** до серверной join/resume mutation Mini App по явному действию получает локальный микрофон. GET Snapshot read-only: открытие страницы, polling и отказ в микрофоне не создают сессию и не расходуют Trial. После Join Core выдаёт scoped LiveKit token; выдача токена не является началом урока.

Core владеет `connection_epoch` текущего подключения Lesson. Join/Resume и Snapshot возвращают `voice_session_id + connection_epoch`; оба readiness-сигнала, решение барьера и `lesson_started` относятся к этой паре. Client Ready поступает через `POST /ready {voice_session_id, connection_epoch, ready}`; `ready=false` сообщает потерю готовности. Agent Ready формируется runtime, не клиентом и не моделью. Core принимает сигналы только текущей пары, без pending Stop Intent и terminal Lesson.

При наблюдаемой потере готовности Core однократно инвалидирует текущий epoch, сбрасывает оба ready-факта и возвращает актуальный epoch через Snapshot. Повтор события со старым epoch не порождает новые поколения. Для восстановления оба участника подтверждают новый текущий epoch; это не создание нового бизнес-урока. `connection_epoch` не является Agent `execution_epoch`: первое связывает готовность подключения, второе разрешает серверному исполнителю выполнять mutations (§10.3).

**Единственный бизнес-факт начала:** Core под lock проверяет актуальность пары, оба ready-факта, admission и отсутствие Stop Intent; принимает `lesson_started`, сохраняет `started_at` один раз и подтверждает его Agent. Только после этого ACK Agent запускает учебный таймер и первое приветствие. Если End или readiness loss выиграли до commit, start отклоняется. Повтор уже принятого start возвращает прежний результат, не запускает второй таймер. Для уже начатого Lesson восстановление барьера не создаёт нового `lesson_started`, нового `started_at` или знакомства.

Join window сохраняется: от 5 минут до старта до 15 минут после. Проверки включают Telegram initData, ownership, статус Lesson, entitlement/paid period, отсутствие другого активного урока и допустимость времени. Agent gate атомарный, voice имеет приоритет и ждёт фактической остановки text. При кратком disconnect допустим reconnect в той же Conversation; серверное recovery может использовать другую техническую Voice Session. Уже начатый урок может завершиться после истечения подписки; разрешённый Resume продолжает именно его, а новый regular Join после expiry запрещён.

При наблюдаемой потере готовности Agent приостанавливает генерацию и учебные таймеры, сохраняя elapsed time. Frontend в фоне немедленно прекращает локальную публикацию микрофона/playback и best-effort сообщает `ready=false`; транспортный сбой обнаруживается также существующими SDK/server сигналами. Микрофонный mute не инвалидирует готовность и не останавливает таймер. После foreground/reconnect Core и клиент сверяют Snapshot и восстанавливают барьер; автоматическая замена Voice Session клиентом не вводится. Grace, задержки обнаружения и cleanup подтверждаются существующими spikes; 60 sec остаётся предложением, а не утверждённым числом. Отдельный heartbeat-сервис не добавляется.

End немедленно останавливает локальные mic/playback. Core сохраняет lesson-scoped Stop Intent до public `202 Accepted`, запрещает новые Join/Resume/Ready/start и продолжает завершение независимо от клиента. Старый `voice_session_id` в запросе — диагностическая ссылка: авторизованное намерение закончить этот Lesson относится к его текущему исполнению. Snapshot возвращает `stop_intent {id, accepted_at}` до terminal outcome, поэтому после reload клиент восстанавливает Ending. Точная финализация и исходы — §10.1; намерение не создаёт новый бизнес-статус Lesson.

### 4.4. Workflow продукта

Core предоставляет факты и учебный шаг, но не управляет каждой репликой Саши. Agent Workflow организует ход разговора и таймеры. Две схемы ниже показывают разные назначения уроков.

```mermaid
flowchart LR
 I[Introduction RU] --> C[Conversation EN 15 min]
 C --> F[Feedback RU]
 F --> N[Next steps RU]
 N --> W[Farewell]
 W --> A[Async initial assessment and roadmap]
```

```mermaid
flowchart LR
 C[Conversation] --> P[Roadmap Practice]
 P --> W[Wrap-up]
 W --> O[Async Observations]
 P <--> S[Core learning step and action result]
```

Trial исследует возможности ученика, не является первым полноценным уроком Roadmap. Regular сначала даёт пространство для живого общения, затем целевую работу над проблемой; Core может выбрать Conversation как учебный метод внутри Roadmap Practice. Это отличается от свободной Conversation по назначению, а не по технологии звонка.

Trial 20 минут ориентир: introduction RU около 2 мин (имя/обращение если неизвестно, допускается отказ), conversation EN 15 мин (естественная диагностика, Саша слушатель, адаптация без экзамена), feedback RU около 1 мин (наблюдаемые факты, не выдуманный CEFR), next_steps RU около 1 мин (объяснить последующую оценку и Roadmap, без обязательной продажи/согласования расписания), farewell RU около 1 мин. Последние три интервала мягкие; guard безопасной границы реплики и actual farewell playout — SP-01. После Trial Roadmap всем, после согласования target CEFR, независимо от желания купить. Не вести Roadmap Practice и не изменять Stage Score в Trial.

Regular: базовая длительность минимум 30 минут (v5.5 §9.A); 15 мин Conversation сначала, около 13 мин Roadmap Practice, около 2 мин wrap-up для 30 мин. Пропорции не универсальны; по желанию ученика адаптируем. Conversation — естественный диалог, не перебивать, исправлять значимые/повторяющиеся ошибки, поддерживать ученика и упрощать при трудностях; большой разбор переносить в Practice, если ученик не попросил иначе. Practice использует актуальный Core step. Wrap-up: реальные успехи, обратная связь, следующее занятие если известно, прощание; не озвучивать внутренние score. Agent контролирует workflow/таймеры, Core бизнес-прогресс. Homework из v5.5 исключён из MVP.

<a id="section-5"></a>
## 5. Learning Engine

### Как устроена образовательная модель целиком

Learning Engine — не ещё один LLM и не отдельный сервис. Это часть Core, которая превращает учебную цель и фактические знания в последовательность задач. Новому разработчику важно различать **что изучается**, **почему это необходимо**, **что ученик уже знает** и **каким действием мы решаем проблему**.

В редакции v1.2 уточнена модель знания: одна оцениваемая способность определяется комбинацией `Student + Topic + Problem Type`. Именно на этой гранулярности принимаются решения о наличии пробела, необходимости Learning Task и подтверждении знания. Ученик может понимать Present Perfect, но не использовать его в естественной речи: это два отдельных учебных состояния, а не противоречие.

```mermaid
flowchart TD
 G[Learning Goal] --> R[Roadmap]
 S[Skill] --> T[Topic]
 T --> K[Student + Topic + Problem Type]
 K --> KS[Knowledge Status]
 K --> LT[Learning Task if needed]
 R --> LT
 LT --> LP[Learning Plan snapshot]
 LP --> M[Teaching Method stage]
 M --> A[Teaching Action]
 A --> X[Action Result]
 X --> PR[Stage Score / Task Progress]
 PR -->|Mastered| KS
 TR[Trial transcript] --> IA[Initial Assessment]
 IA --> KS
 RL[Regular lesson transcript] --> O[Observations]
 O --> P[Problem Score or Knowledge Score]
 P --> KS
 KS --> R
 KS --> C[Deterministic CEFR calculation]
```

Пример: цель — свободнее общаться на работе. Skill — Grammar. Topic — конкретная способность использовать Present Perfect (условный пример каталога). Problem Type — ученик не знает конструкцию. Learning Task — устранить именно этот пробел у конкретного ученика. Learning Plan — Explanation и Exercises. Teaching Action — выбранный формат задания, например составление предложения. После завершения базовой задачи создаётся или продолжается задача самостоятельного применения. Goal, Topic, Knowledge, Task, Plan и Action — разные уровни абстракции, а не взаимозаменяемые слова.

| Уровень | Вопрос | Пример |
|---|---|---|
| Skill | В какой области учимся? | Grammar |
| Topic | Какой конкретной способностью хотим владеть? | Present Perfect |
| Problem Type | Какая сторона способности оценивается? | Knowledge или Application |
| Knowledge | Что известно о владении этой стороной способности у конкретного ученика? | Present Perfect + Application: Not Known |
| Learning Task | Какой персональный пробел устраняем? | Task ученика по Knowledge |
| Learning Plan | Какие этапы нужны? | Explanation → Exercises |
| Teaching Action | Что делаем сейчас? | Sentence Construction |
| Action Result | Как прошло действие? | Independent success |

Knowledge здесь — термин для комбинации, а не новая отдельная сущность поверх существующего student_topic_knowledge. Далее понятия раскрываются в порядке использования.

### 5.1. Справочники и модель знаний

**Каталог** описывает общие знания продукта, а персональное состояние — конкретного ученика. Если в каталоге тысяча Topics, это не означает тысячу записей на каждого нового ученика: до инициализации отсутствие записи означает Unknown. Стабильный идентификатор позволяет менять формулировку темы без потери ссылок.

```mermaid
flowchart LR
 C[Topic catalog in Git] --> V[Validate IDs and prerequisites]
 V --> DB[(topics / topic_prerequisites)]
 DB --> E[Learning Engine]
 P[Problem Types in Go] --> E
 L[Fixed Plans in Go] --> E
 S[(Student knowledge and scores)] --> E
```

Prerequisite — обязательная зависимость одной способности от другой. Она ограничивает выбор учебной задачи, а не право говорить по-английски. Для перехода к зависимой **Grammar Topic** достаточно `Grammar Knowledge = Known` у обязательной предыдущей Grammar Topic: Application развивается параллельно и не задерживает изучение следующей конструкции. Это согласованное уточнение допуска, а не изменение полного освоения Topic: для полного Grammar Topic Known по-прежнему нужны Known у Knowledge и Application. Правило Knowledge-only не переносится на Vocabulary или другие Skills. Отсутствие Tasks само по себе не доказывает удовлетворение prerequisite.

Skill Map: Speaking, Listening, Grammar, Vocabulary в MVP; Reading/Writing предусмотрены концептуально, но не реализуются как полноценные skills; Pronunciation отдельно не вводится. Topic Map — конкретные способности Skill × CEFR A1–C1, отдельные IDs для различной сложности, обязательные prerequisites внутри одного Skill, без блокировки общей Conversation. Topic catalog в Git, загружается в PostgreSQL, проверяется на уникальность ID, совместимость и отсутствие циклов. Не вводить обязательные subtopics. Полный каталог Topics — отдельный контентный артефакт, не реконструировать из иллюстраций.

Problem Map: стабильные типы в Go; идентичность проблемы = Student + Topic + Problem Type. 6 MVP типов после CR-006:

| ID плана | Skill / Problem Type | Default при неопределённости |
|---|---|---|
| LP-001 | Grammar Knowledge: не знает конструкцию | Grammar |
| LP-002 | Grammar Application: недостаточное самостоятельное применение (не только ошибки, но и неиспользование при уместной возможности) | — |
| LP-003 | Passive Vocabulary: недостаточное понимание лексики | Vocabulary |
| LP-004 | Active Vocabulary: недостаточное самостоятельное употребление | — |
| LP-005 | Speaking: разговорный барьер | Speaking |
| LP-006 | Listening: недостаточное понимание устной речи | Listening |

**Knowledge Status (R-002.3, MUST)** хранится для `student_id + topic_id + problem_type`, а не только для Topic. Сохранять основание, источник и время изменения. Не создавать отдельную Knowledge Map. Сохраняются четыре значения:

| Status | Семантика |
|---|---|
| Unknown | Нет достаточной информации о владении соответствующей способностью |
| Presumed Not Known | Есть обоснованное предварительное предположение о пробеле |
| Not Known | Пробел подтверждён первоначальной диагностикой или накопительным правилом Problem Detection |
| Known | Способность считается освоенной по правилам Speaky: диагностический вывод, исходное допущение по уровню, достижение Knowledge Score threshold или Mastered соответствующей Task |

Known, присвоенный по умолчанию для нижележащих уровней, — рабочее предположение, а не доказательство владения каждой темой. Его происхождение должно отличаться от Known по фактическим свидетельствам и Mastered. Самооценка сама по себе не доказывает конкретную способность, но может быть fallback для исходной оценки уровня (§5.2.3). Не маркировать Not Known за отсутствие реплики. При переходе между порогами сохранять предыдущий статус; отсутствие значимых свидетельств ничего не меняет.

```mermaid
flowchart LR
 T[Present Perfect] --> K[Grammar Knowledge]
 T --> A[Grammar Application]
 K --> Y[Known]
 A --> N[Not Known]
 N --> LT[Application Learning Task]
```

Knowledge и Application различаются: знание правила не доказывает самостоятельное применение. Task Mastered теперь **устанавливает Known именно для соответствующей атомарной способности** (R-002.3 заменяет старое правило CR-001/ADR-037 в этой части). Known не означает автоматически, что был пройден Learning Plan или все Tasks темы Mastered. Topic полностью освоена, если все применимые к ней комбинации Known (§5.7).

### 5.2. Аналитические процессы: Observations и Initial Assessment

**Решения:** R-001A, R-001B, R-002.5, CR-004; заменяют общий LLM-анализ Trial/Regular из ADR-036. Initial Assessment и Observations — две самостоятельные бизнес-операции с разными целями, входами, выходами и промптами. Общие client, загрузку transcript, каталог и техническую валидацию переиспользуем. Не вводим отдельный Assessment Engine или дополнительный сервис.

```mermaid
flowchart TD
 F[Terminal lesson result] --> Q[Durable analysis job]
 Q --> T[Fetch immutable transcript range]
 T --> L{Lesson type}
 L -->|Trial| I[Initial Assessment]
 L -->|Regular| O[Observations]
 I --> V1[Validate initial findings]
 O --> V2[Validate evidence]
 V1 --> A1[Initialize Knowledge and initial CEFR]
 V2 --> A2[Select applicable metric and apply rules]
 A1 --> R1[Initial roadmap after target agreement]
 A2 --> R2[Roadmap reconciliation and deterministic CEFR]
```

Trial: Initial Assessment самостоятельно анализирует transcript; отдельные Observations не запускаются и не передаются в Initial Assessment. Regular: Observations извлекают свидетельства, но не присваивают Knowledge Status или CEFR. **Action Result**, напротив, поступает сразу после конкретного целевого действия и нужен для текущего перехода в Learning Plan. Не смешивать эти пути: иначе одно событие может дважды изменить образовательное состояние.

Core Worker запускает соответствующий анализ по terminal Lesson с материалом; Completed/Ended Early/Interrupted могут анализироваться. No-show/Cancelled без материала не анализируются. Agent предоставляет immutable transcript range и технические факты, не вычисляет авторитетную assessment. Если состоявшийся Trial не имеет материала для оценки, fallback остаётся допустимым без выдуманных свидетельств. Ошибка провайдера — bounded retry, не новый Trial. Анализ не блокирует освобождение admission, следующую Telegram-реплику или создание следующего регулярного урока.

#### 5.2.1. Observations — входной контракт (R-001A)

**Назначение:** извлечь и классифицировать отдельные значимые эпизоды демонстрации способности из одного регулярного урока. LLM отвечает «что фактически продемонстрировал ученик?». Core отвечает «что теперь делать с этими данными?». Модель не должна знать текущий Score, чтобы не подгонять наблюдения под ожидаемый результат.

| Поле | Тип / обязательность | Семантика |
|---|---|---|
| `lesson` | object, required | lesson_id, lesson_type, duration_seconds, transcript_complete |
| `transcript` | ordered array, required | Committed реплики обеих сторон с устойчивыми IDs и контекстом стадии |
| `topic_map` | array, required | Существующие допустимые Topics: topic_id, skill, cefr, name, description конкретной способности |
| `problem_map` | array, required | Согласованные Problem Types: problem_type, skill, description |
| `action_results` | array, required, empty allowed | Краткие результаты уже обработанных Teaching Actions и ссылки на исходные реплики |

**Не передаём** текущий CEFR, Learning Goal, Knowledge Status, Problem Score, Knowledge Score, Stage Score, Task Progress, полную Roadmap и историю предыдущих уроков. Action Results нужны для понимания контекста и разграничения evidence, а не для передачи баллов. Передавать необходимый MVP-каталог без ограничения текущим уровнем/roadmap; оптимизация объёма — только после измерений (SPIKE-002). `student_id`, source_result_id, cutoff, provenance и ключи применения остаются доверенными данными Core execution envelope; не доверять произвольным идентификаторам модели.

Пример Input (каталог и transcript сокращены, имена ID и enum encoding иллюстративны):

```json
{
  "lesson": {
    "lesson_id": "lesson-042",
    "lesson_type": "regular",
    "duration_seconds": 1800,
    "transcript_complete": true
  },
  "transcript": [
    {"message_id":"msg-101","sequence_no":101,"role":"assistant","text":"Tell me about your recent trip.","timestamp_ms":312000,"stage":"conversation"},
    {"message_id":"msg-102","sequence_no":102,"role":"student","text":"I've been to Rome twice.","timestamp_ms":316000,"stage":"conversation"},
    {"message_id":"msg-103","sequence_no":103,"role":"assistant","text":"What did you do there?","timestamp_ms":321000,"stage":"conversation"},
    {"message_id":"msg-104","sequence_no":104,"role":"student","text":"I visit the Colosseum last summer.","timestamp_ms":325000,"stage":"conversation"},
    {"message_id":"msg-201","sequence_no":201,"role":"assistant","text":"Make a sentence about your experience using have or has.","timestamp_ms":1100000,"stage":"roadmap_practice"},
    {"message_id":"msg-202","sequence_no":202,"role":"student","text":"I have visited Rome twice.","timestamp_ms":1110000,"stage":"roadmap_practice"}
  ],
  "topic_map": [
    {"topic_id":"grammar.present_perfect","skill":"grammar","cefr":"B1","name":"Present Perfect","description":"Describe life experiences and past events connected to the present."},
    {"topic_id":"grammar.past_simple","skill":"grammar","cefr":"A2","name":"Past Simple","description":"Describe completed events at a specific time in the past."}
  ],
  "problem_map": [
    {"problem_type":"grammar_knowledge","skill":"grammar","description":"Does not know or understand the construction."},
    {"problem_type":"grammar_application","skill":"grammar","description":"Cannot independently apply a known construction in speech."}
  ],
  "action_results": [
    {"action_result_id":"result-501","topic_id":"grammar.present_perfect","problem_type":"grammar_knowledge","teaching_method":"exercises","outcome":"independent_success","message_ids":["msg-201","msg-202"]}
  ]
}
```

`sequence_no` задаёт достоверный порядок в Conversation и не сбрасывается при смене технической Voice Session. Source facts включают исходное время события (`occurred_at`), workflow stage и доступные media/STT признаки; `created_at` загрузки или время прихода анализа не подменяет время реплики. `timestamp_ms` — относительное source time для диагностики, не паузируемый учебный elapsed timer. `role` различает ученика и репетитора; нормализация SP-01 user/assistant в student/assistant выполняется typed adapter. Признаки interruption, actual playout и ненадёжного STT передаются только когда доступны из фактического исполнения. Отсутствующий признак остаётся unknown; SDK mapping проверяется существующими spikes. Core использует committed immutable range и сохранённые границы попыток (§10.4), не принимает provenance от произвольного вывода LLM.

**Почему передаём обе стороны?** Одинаковая фраза `I've been to Rome twice` может быть самостоятельным ответом на открытый вопрос или механическим повторением готового примера. В первом случае это потенциальное свидетельство Application, во втором — не подтверждение самостоятельного знания. Выполнение контролируемого упражнения может свидетельствовать о Knowledge, не обязательно о свободном Application. LLM оценивает эпизод в контексте реплик и Action Result.

#### 5.2.2. Observations — выходной контракт (R-001A)

```json
{
  "observations": [
    {
      "topic_id": "grammar.present_perfect",
      "problem_type": "grammar_application",
      "outcome": "independent_success",
      "evidence_message_ids": ["msg-101", "msg-102"],
      "reason": "The student independently described a life experience using Present Perfect."
    },
    {
      "topic_id": "grammar.past_simple",
      "problem_type": "grammar_application",
      "outcome": "error",
      "evidence_message_ids": ["msg-103", "msg-104"],
      "reason": "The student used the present form instead of the past form in a completed past event."
    }
  ]
}
```

| Поле | Тип | Правило |
|---|---|---|
| `observations` | array, required | Допускается пустой массив при отсутствии значимых свидетельств |
| `topic_id` | existing ID, required | Тема из переданного каталога |
| `problem_type` | enum, required | Атомарная способность; совместима со Skill темы |
| `outcome` | enum, required | Один из четырёх outcomes ниже |
| `evidence_message_ids` | non-empty array of IDs, required | Реальные реплики фиксированного диапазона, включая вклад ученика и контекст при необходимости |
| `reason` | string, required | Краткое содержательное обоснование классификации, не инструкция для Core |

| Outcome | Значение |
|---|---|
| `independent_success` | Ученик самостоятельно продемонстрировал способность в подходящем контексте |
| `error` | Ученик допустил ошибку или не справился с подходящей задачей |
| `self_corrected` | Ученик сам заметил и исправил ошибку |
| `assisted` | Ученик справился после содержательной помощи |

Не добавлять отдельный `neutral` для Observations: неоднозначные эпизоды, механическое повторение, технические артефакты и отсутствие возможности применения опускаются. `neutral` в синхронном Action Result имеет собственную семантику и не отменяется этим решением. Одна Observation — один значимый эпизод по одной комбинации. Два глагола в одном Past Simple ответе не обязательно два независимых успеха. Одна реплика может содержать обоснованные свидетельства по нескольким разным способностям; нельзя дублировать один и тот же эпизод по одному Problem Type. Порядок применения Core восстанавливает по source sequence, не по произвольному порядку массива. Правило привязки нескольких эпизодов к одной реплике и стабильный ключ дедупликации — контрактная детализация, не новый Score.

LLM не возвращает Score, Knowledge Status, Task Progress, CEFR, confidence_score, create_task, exclude_task или mastered. Не изобретает Topic ID/Problem Type. Если классификация не обоснована, пропускает наблюдение, не насильно выбирает default. `avoidance` обсуждался как возможное свидетельство недостаточного Application, но не утверждён как пятый outcome: отсутствие подходящей возможности не влияет на метрики; обоснованное избегание и корректная альтернативная формулировка должны быть различены. Exact contract/rubric — TBD; третью накопительную метрику не вводим.

```mermaid
flowchart TD
 O[Structured Observations] --> V{Schema and references valid?}
 V -->|No| X[Reject / bounded retry]
 V -->|Yes| G[Group and order evidence by ability]
 G --> C[Load current task and metric phase]
 C --> A{Relevant evidence in current phase?}
 A -->|No| S[Skip stale or already covered evidence]
 A -->|Yes| M[Apply selected metric chronologically]
 M --> B[Evaluate end of lesson knowledge threshold]
 B --> R[Knowledge status and task reconciliation]
 R --> D[Deterministic CEFR]
 D --> T[Atomic application and durable follow-up]
```

Core валидирует schema, ID, skill compatibility, допустимые outcomes, evidence references (same lesson, immutable cutoff, реальный learner contribution), duplicates, актуальность. Техническая валидация не доказывает правильность языковой интерпретации; проверяем её Evaluations (§13). Неполный transcript не равен недействительному анализу, но не даёт оснований судить по отсутствующему материалу. Один логический analysis result на Lesson, транзакционное применение, retry того же источника при технической ошибке. O2: результаты применяются по хронологии уроков одного Student; permanently failed ранний анализ пропускается, поздние применяются, старый не replay поверх новых. Новый урок может стартовать по последнему подтверждённому состоянию; устаревшие изменения revalidate/skip только по затронутым фактам. Не пересчитывать Stage Score и не начислять evidence из старой фазы в новую (§5.4.3, §11.3).

#### 5.2.3. Initial Assessment — самостоятельный контракт (R-001B, R-002.5)

Initial Assessment — единовременная первоначальная интерпретация диагностического материала. Цель не идеальная проверка всего английского, а разумная исходная точка. В отличие от Observations LLM предлагает конкретные начальные Knowledge Status и оценку CEFR; Core проверяет выводы и детерминированно инициализирует состояние. После этого статус меняется по накопительным правилам и завершению планов. Два бизнес-процесса и два промпта; Trial не запускает Observations. Они могут использовать общий клиент и общие валидаторы.

```json
{
  "lesson": {
    "lesson_id": "trial-001",
    "lesson_type": "trial",
    "duration_seconds": 1200,
    "transcript_complete": true
  },
  "student_context": {
    "self_reported_cefr": "B1",
    "self_reported_skills": [
      {"skill":"grammar","assessment":"weakness","description":"I often confuse English tenses."}
    ]
  },
  "transcript": [],
  "topic_map": [],
  "problem_map": []
}
```

Пустые массивы здесь обозначают сокращённый пример, а не действительный полный диагностический запрос. Для вызова с фактическими данными применяются те же правила transcript и каталога, что в §5.2.1.

| Input field | Обязательность / назначение |
|---|---|
| `lesson` | Required; тип Trial, факт и длительность состоявшегося урока, полнота transcript |
| `student_context` | Required object; структурированная информация знакомства |
| `self_reported_cefr` | Nullable; самооценка, не подтверждение |
| `self_reported_skills` | Array, empty allowed; skill, strength/weakness, original description |
| `transcript` | Required; фактический разговор, не саммари модели |
| `topic_map`, `problem_map` | Required; допустимые IDs/описания |

Learning Goal относится к последующему подбору Roadmap, не является основанием присвоить фактическое знание. Нет `observations` или `action_results` в Initial Assessment Input: Trial не выполняет Roadmap Practice и не требует отдельного анализа свидетельств. Не передаём предыдущие накопительные баллы.

Пример Output:

```json
{
  "estimated_cefr": "B1",
  "cefr_reason": "The student can sustain familiar conversations but the short sample does not cover every required ability.",
  "knowledge_findings": [
    {
      "topic_id": "grammar.present_perfect",
      "problem_type": "grammar_application",
      "knowledge_status": "known",
      "evidence_message_ids": ["msg-012", "msg-018"],
      "reason": "The student uses Present Perfect independently and correctly in distinct contexts."
    },
    {
      "topic_id": "grammar.past_simple",
      "problem_type": "grammar_application",
      "knowledge_status": "not_known",
      "evidence_message_ids": ["msg-031", "msg-034"],
      "reason": "Repeated difficulty using past forms in appropriate contexts."
    }
  ],
  "limitations": ["Limited diagnostic coverage of advanced constructions."]
}
```

| Output field | Назначение |
|---|---|
| `estimated_cefr` | A1–C1 в пределах MVP или null при недостатке сведений; ориентировочная оценка LLM, не итог вычисления Coverage |
| `cefr_reason` | Основание оценки либо объяснение её отсутствия |
| `knowledge_findings` | Array отдельных обоснованных выводов о конкретных способностях, empty allowed |
| `topic_id`, `problem_type` | Существующая совместимая комбинация, без дубликатов |
| `knowledge_status` | Предлагаемый начальный Known, Not Known или Presumed Not Known; Unknown по отсутствию достаточного вывода |
| `evidence_message_ids` | Ссылки на реальные реплики диагностического диапазона |
| `reason` | Обоснование результата; не произвольное назначение задачи |
| `limitations` | Array описаний ограничений диагностики, empty allowed |

Core проверяет IDs, допустимость статуса, provenance и непротиворечивость выводов. Самооценка/косвенные данные не должны выдаваться за прямые фактические свидетельства. Правила различения обоснованной гипотезы и достаточного прямого доказательства, а также представление ссылки на структурированную самооценку без transcript evidence — TBD/SPIKE-002. Не добавлять confidence_score. Не требовать оценки каждого Topic/Skill, не возвращать сотни автоматически Known тем в LLM Output.

#### 5.2.4. Инициализация знаний и стартовой оценки

Сначала определяем исходный ориентир (**assessment reference level**, не новая сущность или метрика): обоснованная оценка Trial → самооценка → уточнение в обычном Telegram диалоге → A1 как предварительный fallback (CR-004). Происхождение и ограничения сохраняются в существующем результате Initial Assessment. Если Trial фактически начался, новый Trial не назначается ради данных. При отсутствии материала не фабрикуем findings. Выбор целевого CEFR остаётся явным, помогает Саша, не выбирает автоматически.

```mermaid
flowchart TD
 T[Occurred Trial] --> A{Supported LLM estimate?}
 A -->|Yes| E[Assessment reference level]
 A -->|No| S{Self-report within A1 to C1?}
 S -->|Yes| E
 S -->|No| C[Clarify in Telegram]
 C --> Q{Approximate level established?}
 Q -->|Yes| E
 Q -->|No| D[A1 fallback]
 D --> E
 E --> K[Initialize lower-level abilities as Known]
 F[Validated direct findings] --> K
 K --> X[Calculate initial CEFR by coverage]
 X --> G[Agree target and generate roadmap]
```

Применяем правила R-002.5 один раз для начального состояния; не переинициализируем знания при каждом изменении Current CEFR или цели:

1. Все способности уровней строго ниже исходного ориентира предварительно считаем Known. Основание — level assumption, а не evidence конкретного Topic.
2. На уровне ориентира и выше используем обоснованные конкретные findings: подтверждённое владение → Known, подтверждённый пробел → Not Known, обоснованное предположение → Presumed Not Known. Остальные — Unknown.
3. Прямые диагностические свидетельства о пробелах имеют приоритет над предположением Known по уровню. Достаточное свидетельство владения имеет приоритет над предположением незнания. Не считать любое упоминание конструкции доказательством самостоятельного применения. Конфликтующие выводы валидировать; не придумывать уверенность при недостаточных данных.
4. Вычисляем первоначальный Current CEFR из Knowledge Status по R-003 (§5.7), а не просто присваиваем `estimated_cefr` модели. Важное различие: LLM-оценка B1 может дать стартовое покрытие A2, если B1 не достигает начального порога. Не повторять инициализацию на основании вычисленного более низкого уровня — это уничтожило бы происхождение фактов.
5. После согласования цели формируем Roadmap из всех необходимых Unknown/Presumed Not Known/Not Known, исключая Known по общему правилу. Initial Roadmap не требует достижения порога Problem Score или повторной диагностики. Все метрики стартуют с собственных исходных значений; данные Trial повторно не начисляются. Нет отдельной Observations по Trial.

Пример: исходный ориентир B1; цель C1. A1/A2 Known по умолчанию, но обнаруженная ошибка Past Simple оставляет соответствующий Application Not Known и попадает в Roadmap. Present Perfect B1 с достаточным подтверждением Knowledge Known, Application при отсутствии подтверждения Unknown и включается в программу. B2/C1 — индивидуальные findings, иначе Unknown; не включать необязательные Elective без нужной релевантности. Каталог может содержать темы выше текущей цели, но мы не создаём задачи на все темы мира.

Отдельный результат `initial_assessment` в `lesson_analyses` инициализирует состояние идемпотентно; результат `observations` хранится для регулярных уроков. При fallback, который требует уточнения в Telegram, сохраняется статус готовности и происхождение оценки; не блокировать обычное общение. Ошибка повторного применения не должна перезаписать новые знания или задачи. Точный persistence contract для fallback/ready/initial assignment — §8, §14.

### 5.3. Roadmap Generation & Reconciliation

**Roadmap** — упорядоченное представление персональных задач до согласованной цели. Она отличается от Topic Map: каталог одинаков для учеников, программа — персональна. Отличается и от Lesson Plan: не нужно заранее расписывать содержание каждого будущего урока. Core выбирает следующую доступную задачу по текущим данным.

```mermaid
flowchart TD
 G[Goal + target CEFR] --> C[Candidate topics]
 K[Knowledge Status by atomic ability] --> C
 S[Self-report] --> L[LLM relevance and problem inference]
 C --> L
 L --> F[Core filters base and relevant electives]
 F --> P[Close prerequisite dependencies]
 P --> A[Include required unknown and gaps]
 A --> O[Deterministic ordering]
 O --> R[Reconcile existing Tasks]
 R --> V[Computed Roadmap]
```

Ученик с A2 и целью B2 не должен заново изучать всю программу A1, если темы A1 уже инициализированы Known. Если диагностика выявила пробел A1 или обязательную предпосылку, включаем его. Новое правило R-002: **все необходимые способности со статусом Unknown, Presumed Not Known, Not Known входят в программу**, а не только те, по которым уже есть ошибки. Это защищает от ситуации, когда неизвестная ученику конструкция никогда не появится в речи и проблема не будет обнаружена. LLM помогает интерпретировать цель, но не определяет порядок задач произвольно.

| Состояние нужной способности | Включение в Roadmap |
|---|---|
| Unknown | Да |
| Presumed Not Known | Да |
| Not Known | Да |
| Known | Нет по умолчанию; учитываем явно согласованные задачи и существующий lifecycle |

Правило применимо к необходимой программе, а не всему Topic Map. Core Topics необходимой базы и обязательные prerequisites; Elective только High relevance. Прямой запрос/явное согласие и отказ ученика сохраняют прежние бизнес-правила. Нельзя на основании неизвестной способности вне программы объявлять её Known. Если обнаружен новый пробел вне программы, обычный Problem Detection и согласие ученика применяются по CF-009.

Roadmap — полный путь, не только ближайшие задачи. Core детерминированно выбирает и сортирует; LLM только определяет семантическую релевантность цели (High/Medium/Low) и предполагаемый Problem Type на основе данных. Не генерирует новые Topic IDs, Learning Plans, порядок или задачи произвольно. Problem Type inferred либо default per skill для неопределённости. При связанных базовых и прикладных проблемах начинаем с базовой, после неё автоматический переход по §5.5; существующая прикладная Task переиспользуется, явный отказ сохраняется, Mastered не переоткрывается автоматически. R-002 требует охватить все необходимые атомарные способности; физическое представление ещё не начатой Application в Roadmap не меняет этого инварианта и не требует отдельной сущности. Self-report влияет на релевантность/гипотезы, не отменяет prerequisites или подтверждённое знание. Сортировка: prerequisites → CEFR → relevance → стабильный tie-break. Никакого Priority Score. Все новые Tasks с 0% progress и Knowledge Score 0. `learning_goals.roadmap_generated_at` фиксирует готовность, не означает доставку.

**Двустороннее уточнение.** Present Simple был Not Known и добавлен в Roadmap. На регулярных уроках ученик самостоятельно применяет конструкцию, Knowledge Score растёт и достигает порога. Core устанавливает Known и исключает неначатую автоматическую задачу, сохраняя историю. Это не зависит от того, была ли первоначальная задача помечена гипотезой. Если ученик уже начал план, Observations не отменяют его через Knowledge Score. Если задача явно согласована, Саша предлагает исключение и ждёт согласия ученика; статус знания может быть Known при сохранённой задаче.

```mermaid
flowchart TD
 E[New validated evidence] --> Q{Active metric phase}
 Q -->|No current task| P[Problem Score]
 P -->|Threshold| C[Not Known and candidate rules]
 Q -->|Identified or not started reopened| K[Knowledge Score]
 K -->|Below threshold| N[Keep task]
 K -->|At threshold after full lesson| Y[Known]
 Y --> A{Explicitly agreed task?}
 A -->|Yes| H[Offer exclusion and wait for consent]
 A -->|No| X[Exclude and preserve history]
 Q -->|In Progress| I[Do not update P or K]
```

Состав Roadmap может меняться после каждого анализа без полной перегенерации. Это делает программу точнее, не стирая достигнутый прогресс. CR-005 теперь реализуется через детерминированные правила R-002, а не произвольное `need disproved` от LLM. Ошибочная классификация Problem Type по-прежнему может быть исправлена CF-009: исключить старую и создать/переиспользовать корректную без переноса прогресса. Observations возвращают только evidence, не команду исправления. Точное правило подтверждения ошибочного типа/снятия `problem_is_hypothesis` до начала задачи не определено новыми решениями; не реализовывать автоматическое изменение только по произвольному тексту LLM. Не использовать отсутствие ошибок как доказательство знания. Правила исключения уже начатой задачи по желанию ученика, а также wrong-type correction остаются отдельными явными операциями, не автоматическим эффектом Knowledge Score.

**Prerequisite CR-001 с уточнением CSAR-005.** Для обязательной зависимости между Grammar Topics guard — `Knowledge Status` предыдущей Topic по `grammar_knowledge` равен Known. Незавершённая Application не блокирует следующую Grammar Topic; сохраняем её самостоятельную Task и работу над применением. Этот guard не означает, что весь Topic Known или что Application Mastered. Для остальных Skills прежнее условие сохраняется: Topic Known и нет актуальной незавершённой Task/подтверждённого пробела по Topic, либо соответствующие непустые актуальные Tasks все Mastered и нет незакрытого подтверждённого пробела. Эта альтернативная ветка для остальных Skills допустима только при покрытии Tasks всех применимых способностей Topic и Known каждой из них; Mastered одной способности, отсутствие Task или отказ от неё не подтверждают знание остальных. Не выводить выполнение условия из пустого набора Tasks. **Не заменять Vocabulary prerequisite на Passive-only:** такого решения не принято. Core применяет один и тот же guard при генерации Roadmap и выборе Learning Step. Общая Conversation доступна независимо от заблокированных задач; граф prerequisites проверяется при импорте и генерации.

Goal update: содержательная смена → новый goal record, параметры → update существующего; regenerate candidates по CF-006, reconcile существующие IDs и прогресс, не пересоздавать всё. Явно согласованные задачи сохранять, если ученик не отказался. Mastered не reopen автоматически. Restore ранее excluded unfinished при необходимости с прежним progress, не возвращать ошибочно классифицированные/явно отвергнутые задачи без нового основания (правило конкретного reason/guard TBD P1-008). Пока roadmap updating, обычный разговор разрешён, Roadmap Practice приостановлена; защита от stale goal generation обязательна, конкретная revision схема SHOULD. Изменение дедлайна/расписания только прогноз, не полный regenerate. Не повторять Initial Assessment initialization при изменении цели.

Duration Forecast: справочные часы между текущим и целевым CEFR + недельная интенсивность занятий. При отсутствии интенсивности только reference hours, без календарной даты. Не считать по количеству Tasks, не учитывать домашку. Источник/таблица часов и календарное округление — детали реализации; не обещать точный срок. При изменении вычисленного CEFR прогноз актуализируется. Если Current CEFR отсутствует, диагностический ориентир можно сообщать только как предварительный с provenance; не подставлять его как подтверждённый уровень в численную формулу. Если для действующей формулы нет необходимых подтверждённых входов, прогноз отсутствует с причиной, без фиктивного числа. Roadmap по Knowledge и согласованной цели при этом формируется. Отдельный provisional-forecast режим или новый экран не вводится.

### 5.4. Knowledge Lifecycle, Problem Detection & Knowledge Confirmation

**Решения:** R-002.1–002.4. Вариант единой шкалы Mastery Score и вариант двух параллельно рассчитываемых накопительных метрик отклонены. Сохраняем три последовательных механизма для одной комбинации Student + Topic + Problem Type. Задачи и метрики не создают новую независимую сущность Knowledge; это правила состояния существующих records.

| Фаза | Условие | Активная метрика | Источник |
|---|---|---|---|
| Problem Detection | Нет актуальной незавершённой Task | Problem Score (P) | Observations |
| Knowledge Confirmation | Task Identified или Reopened, новая попытка не начата | Knowledge Score (K) | Observations |
| Active Learning | Task In Progress (включая временную паузу с сохранённым прогрессом) | Stage Score (S) + вычисляемый Task Progress | Action Results |

Не рассчитывать P и K одновременно для одной способности; не рассчитывать P/K при фактическом прохождении Learning Plan. Независимые способности (например Grammar Knowledge и Grammar Application) могут иметь разные фазы. Task Progress не самостоятельный накопительный показатель. Для темы Known вне Roadmap P отслеживает появление проблемы, а не подтверждает знание повторно.

```mermaid
stateDiagram-v2
 [*] --> Detection
 Detection: No current task / P starts at 0
 Detection --> Confirmation: Task created or unstarted task restored
 Confirmation: Identified / K starts at 0
 Confirmation --> Active: First teaching action actually starts
 Confirmation --> KnownExcluded: K threshold and exclusion allowed
 Confirmation --> Confirmation: Known but explicit task retained
 Active: Stage Score and Task Progress
 Active --> Mastered: All mandatory stages complete
 KnownExcluded --> Detection: Reset P to 0
 Mastered --> Detection: Reset P to 0
 Detection --> Confirmation: Reopen after detection and consent
```

Не вводим три новых статуса или таблицу для этих фаз: фазу вычисляем по существующей Task и факту начала её текущей попытки. `excluded_at` независим от последнего Task Status. Mastered и Excluded — разные исходы. Возможна Task с Known (ученик явно попросил практику), тогда подтверждение знания само по себе её не удаляет.

#### 5.4.1. Problem Score

**Problem Score** отвечает на вопрос, достаточно ли повторяющихся свидетельств проблемы, чтобы предложить ученику новую задачу. Он не измеряет общий уровень английского и не является Task Progress.

```mermaid
flowchart TD
 E[Validated observations] --> Q{Current unfinished task exists?}
 Q -->|Yes| K[Confirmation or active learning phase]
 Q -->|No| P[Update Problem Score]
 P --> T{Threshold reached?}
 T -->|No| W[Continue observing]
 T -->|Yes| N[Set Not Known]
 N --> D{Previously declined?}
 D -->|Yes| W
 D -->|No| C[Candidate for later lesson]
 C --> R{Problem manifests again?}
 R -->|No| W
 R -->|Yes| A[Offer task]
 A -->|Accepted| B[Create or restore task]
 A -->|Declined| F[Suppress unsolicited proposals]
```

Problem Score P∈[0,100], старт 0 означает «проблема не подтверждена», а не «знание подтверждено». При ошибке P'=P+(100−P)×0.15; самокоррекция P'=P+(100−P)×0.07; самостоятельный правильный ответ P'=P×0.90. Assisted — без начисления. Учитывать подходящие возможности, не частоту появления темы по календарю; коэффициенты экспериментальные исходные значения, не добавлять minimum N errors. Порог ≥80 — существующий экспериментальный baseline: устанавливает Not Known и формирует кандидата, Agent предлагает только если проблема проявилась снова на последующем уроке; Task создаётся после согласия, не автоматически. Явный запрос ученика bypass threshold. При отказе фиксировать `proposal_declined_at`, не предлагать снова до инициативы ученика; накопление score может продолжаться. При Mastered или подтверждённом исключении неначатой Task P сбрасывается в 0 атомарно; учитываются только новые свидетельства после окончания соответствующей фазы. Reopen через обычный threshold + повторное проявление + согласие, либо явный запрос. CR-006 автоматический переход базовой задачи — отдельное исключение, без threshold.

#### 5.4.2. Knowledge Score

**Knowledge Score** отвечает на вопрос: достаточно ли накопленных свидетельств, что ещё не начатая Learning Task не нужна ученику? Начало 0, диапазон [0,100], накапливается между уроками для той же способности и попытки. Не зависит от того, как Task попала в программу: Initial Assessment, обнаружение проблемы или прямой запрос.

| Outcome | Формула K |
|---|---|
| independent_success | K' = K + (100 − K) × α |
| error | K' = K × (1 − β) |
| self_corrected | K' = K |
| assisted | K' = K |

MUST: нелинейное накопление, success повышает, error снижает, self-corrected/assisted нейтральны, старт 0. **EXPERIMENTAL:** α=0.15, β=0.10, threshold=80 — стартовые кандидаты для CORE-SPIKE-002, не окончательные параметры. Модель не измеряет вероятность знания и не является научно установленным тестом. Проверять прежде всего преждевременное удаление нужной задачи и слишком долгое сохранение ненужной.

При α=0.15 пять независимых успехов с нуля дадут 55.63, десять — 80.31. Например, три успеха в первом уроке, четыре во втором, три в третьем без ошибок. Нет необходимости заново анализировать предыдущие transcripts. При K=75 два успеха дают 81.9375, следующие две ошибки при β=0.10 снижают до 66.369375. Поэтому порог проверяем **после обработки всех Observations урока по данной способности**, а не при промежуточном пересечении. Порядок эпизодов сохраняем. Если финальный K ниже порога, продолжаем накопление. Точность округления TBD; сравнивать не округлённый UI.

```mermaid
flowchart TD
 E[Validated evidence ordered by source] --> S[Update K for each episode]
 S --> T{Final K reaches threshold?}
 T -->|No| C[Keep current knowledge and task]
 T -->|Yes| N[Set Known]
 N --> Q{Explicit agreement?}
 Q -->|No| X[Exclude unstarted task]
 Q -->|Yes| O[Offer exclusion]
 O -->|Agreed| X
 O -->|Not agreed| R[Keep task]
 X --> P[Disable K and initialize P at 0]
```

Если K достиг порога, Core устанавливает Knowledge Status=Known. Для автоматически добавленной неначатой Task в той же транзакции устанавливает `excluded_at`, оставляет прежний статус/ID/history/progress, прекращает K, инициализирует P=0 и актуализирует доступность следующих задач. Для явно согласованной Task статус Known сохраняется, но исключение требует согласия ученика; Agent предлагает убрать ненужную задачу. Это уточнение MT-Q03, не автоматическое исключение по любому Known. Точный момент предложения/защита от повторных предложений и поведение K при уже Known, но сохранённой неначатой Task — TBD; не создавать отдельную метрику для этого. Не ставить Mastered и 100% Progress, если Learning Plan не выполнялся. Ранее начатая Task не может быть автоматически исключена этим механизмом.

#### 5.4.3. Переходы между метриками (R-002.4)

| Переход | Состояние и метрики |
|---|---|
| Нет Task → создана новая Task | Identified, выключить P, K=0, Task Progress=0; не переносить баллы |
| Identified → Known и автоматическое/согласованное исключение | Сохранить историю, выключить K, P=0 |
| Identified/Reopened → фактически начато первое Teaching Action текущей попытки | In Progress, выключить K, для числового этапа S=50, новый план progress=0; binary stage без score |
| In Progress → временная пауза / возврат | Сохранить Stage Attempts и progress; P/K не активировать только из-за паузы |
| In Progress → Mastered | Все обязательные этапы выполнены; Known для этой способности, 100% progress, P=0, история сохранена |
| Mastered → обнаружена проблема → Reopened | Not Known при threshold, consent/repeat manifestation, новая попытка полного плана; пока не начата K=0, далее S=50/0% |
| Excluded неначатая → restored | Тот же ID, Identified, K=0 |
| Excluded начатая → restored | По CF-009 восстановить незавершённую работу и сохранённый progress, не выдавать её за новую Task; точный сброс P и границы новых свидетельств — TBD |

Не переносить или преобразовывать значения между метриками. Выключение означает прекращение расчёта, а не необходимость удалить историческое значение. Точный physical persistence/reset на переходах §8. Изменение Knowledge Status: P threshold → Not Known; K threshold → Known; Mastered → Known; между порогами предыдущий статус сохраняется. `Presumed Not Known` и `Unknown` инициализируются диагностикой/отсутствием данных, не новым числовым порогом. Исходная самооценка не изменяет текущие баллы.

**Когда Task началась?** Не при чтении Learning Step, подборе/генерации упражнения или упоминании темы в свободном разговоре. Когда конкретный Teaching Action готов к немедленному исполнению в активном уроке, Agent выполняет `teaching_action_started` и получает Core ACK **до первого предъявления действия**. Core атомарно фиксирует вход в исполнение текущей попытки, выключает K и сохраняет source boundary (§10.4). ACK не доказывает delivery, ответ ученика или прогресс; при crash после ACK попытка остаётся начатой с нулевым новым прогрессом и продолжается обычным resume. Это не измерение физического first audio и не разрешение заранее отправлять Start из подготовки/connecting.

```mermaid
sequenceDiagram
 participant A as Agent
 participant C as Core
 participant W as Analysis Worker
 rect rgb(235,243,251)
  Note over A,C: 1. Свободный разговор, Task ещё Identified
  A->>A: Student demonstrates ability
 end
 rect rgb(240,248,239)
  Note over A,C: 2. Ученик приступает к целевой практике
  A->>C: teaching_action_started at entry to concrete action
  C->>C: Commit In Progress and deactivate K
  C-->>A: ACK start before presentation
  A->>A: Present action and receive response
  A->>C: Action Result
  C->>C: Commit Stage Score and progress
 end
 rect rgb(251,245,235)
  Note over C,W: 3. Постурочный анализ
  W->>C: Apply Observations with evidence references
  C->>C: Check current phase and source time
  C->>C: Do not add old observations to inactive K or new P
 end
```

MT-Q04: при применении отложенных Observations Core под lock проверяет актуальную Task/attempt и сохранённые source/phase boundaries (§10.4). Если Task уже началась, K не обновляется даже по репликам до начала практики этого урока. После Mastered ошибки до завершения не начисляются в новый P; после exclude/reopen нельзя переносить evidence из предыдущей попытки. Внутри Conversation используем stable sequence/cutoff, между уроками — хронологию Lesson и доверенное время исходных событий, а не порядок доставки. Если принадлежность evidence к действующей фазе нельзя надёжно установить, его не начисляют и сохраняют причину пропуска; не подменяют отсутствующее происхождение текущей фазой. Запоздалый анализ не переписывает подтверждённый синхронный прогресс. Храним необходимые boundaries в существующей истории/records; новая метрика или таблица phase engine не вводится.

Остаются открытые границы: Unknown/Not Known вне необходимой программы или явно отклонённая Task (не считать Known только потому, что P=0), периодическая проверка ранее Known тем без подходящих возможностей использования, обработка wrong-type и подтверждение гипотезы до начала Task. Эти сценарии не являются поводом вводить третью метрику. Не делать вывод о знании из отсутствия свидетельств; при необходимости отдельное продуктово-педагогическое согласование.

### 5.5. Standard Learning Plans (CR-002, CR-006)

Learning Plan — стандартный путь решения Problem Type. Teaching Method определяет педагогический подход, Teaching Action — формат конкретного действия. Agent генерирует сами предложения, вопросы и примеры; Core выбирает согласованный формат и проверяет результат.

| Метод | Что делает ученик | Что не следует считать достаточным |
|---|---|---|
| Explanation | Демонстрирует понимание своим объяснением или примером | Формальное «да, понятно» |
| Exercises | Выполняет контролируемое задание | Повторение готового ответа как самостоятельный успех |
| Conversation | Применяет способность в содержательном диалоге | Штраф за ошибку, не относящуюся к целевой задаче |
| Exposure | Слушает, восстанавливает смысл, объясняет и уточняет | Проверку длинной памяти вместо понимания |

```mermaid
flowchart LR
 subgraph Grammar
  E[Explanation] --> X[Exercises]
  X --> K[Knowledge mastered]
  K --> A[Application task]
  A --> C[Conversation]
 end
 subgraph Vocabulary
  P[Passive Vocabulary] --> V[Active Vocabulary]
 end
```

Оба соответствия согласованы: Grammar Knowledge → Grammar Application и Passive Vocabulary → Active Vocabulary. Базовое знание и самостоятельное применение имеют разные критерии успеха и отдельные Tasks; автоматический переход не объединяет их прогресс.

| Plan | Ordered stages | Primary → alternate Teaching Action |
|---|---|---|
| LP-001 Grammar Knowledge | Explanation binary → Exercises 100% | Direct Explanation → Comparison/Example Analysis; Sentence Construction → Sentence Transformation |
| LP-002 Grammar Application | Conversation 100% | Guided Conversation → Role Play |
| LP-003 Passive Vocabulary | Explanation binary → Exercises 30% → Exposure 70% | Direct Explanation → Example Analysis; Meaning Recognition → Meaning Matching; Contextual Listening (без alternate) |
| LP-004 Active Vocabulary | Exercises 30% → Conversation 70% | Word Recall → Sentence Construction; Guided Conversation → Role Play |
| LP-005 Speaking | Exercises 20% → Conversation 80% | Rapid Response → Sentence Expansion; Guided Conversation → Role Play |
| LP-006 Listening | Exercises 30% → Exposure 70% | Listening Reconstruction → Listening Comprehension; Listening in Context (без alternate) |

Все включённые этапы обязательны; Explanation проверяет понимание через собственный пример/объяснение, не просто «да». Exposure: Listen → Reconstruct → Translate/Explain → Clarify → Continue; оценивать понимание, не длинную память; допускается повтор. Speaking оценивать целевой skill, не штрафовать несвязанные грамматические ошибки. Agent генерирует контент в рамках Action; Core выбирает Method/Action детерминированно. Learning Plan фиксируется как snapshot при создании Task, стабильные IDs, не создавать отдельный version engine; не менять уже исполняемый план без явного миграционного решения. Дополнительное объяснение допустимо без изменения плана. Веса/коэффициенты экспериментальны, менять после evaluations с явным согласованием.

**CR-006 и уточнение CSAR-005: автоматический следующий шаг.** После Mastered Grammar Knowledge Core переходит к Grammar Application того же Topic; после Mastered Passive Vocabulary — к Active Vocabulary того же Topic. Переход не требует Problem Score threshold или нового предложения ученику. Core создаёт отсутствующую необходимую Task либо переиспользует существующую незавершённую с её ID, попытками и прогрессом. При наличии времени продолжает её в текущем уроке, иначе возвращает её следующим учебным шагом; эта связь имеет приоритет над обычным выбором по порядку Roadmap. Явный текущий выбор ученика сохраняет приоритет.

| Состояние прикладной Task / намерение ученика | Автоматический переход |
|---|---|
| Нужная Task отсутствует | Создать по существующим правилам, новый progress=0 и K=0 до первого Action |
| Есть неначатая или начатая незавершённая Task | Переиспользовать, сохранить progress; не создавать дубль |
| Есть явный отказ от этой задачи или она исключена по желанию ученика | Не создавать, не восстанавливать и не предлагать автоматически до инициативы ученика |
| Task уже Mastered | Не переоткрывать и не сбрасывать прогресс; повторное открытие только по обычным правилам |

Known по существующим правилам Roadmap не превращается в новую обязательную незавершённую Task лишь ради перехода. Остальные причины exclusion обрабатываются существующим reconciliation с сохранением причины, а не безусловным восстановлением любой excluded записи. Автоматический переход и возвращаемый next step фиксируются атомарно с Mastered базовой Task. Не вводить граф Problem Types или отдельную сущность Active Task. Это согласованный приоритет выбора, который выводится из существующих Tasks и истории, а не искусственное обновление `last_practiced_at` до фактической практики. Старое правило покрытия полного Grammar Plan заменено атомарностью; не подавлять все evidence Application из-за наличия Knowledge Task: фазу расчёта проверяем отдельно для каждой комбинации.

### 5.6. Learning Task Execution

### Выбор задачи и переходы

```mermaid
flowchart TD
 A[Request current learning step] --> Q{Roadmap ready?}
 Q -->|No| C[Conversation]
 Q -->|Yes| L[Filter unfinished accessible tasks]
 L --> P{Explicit student request?}
 P -->|Yes| S[Respect allowed switch]
 P -->|No| R[Required successor then last practiced then roadmap order]
 R --> E{Task available?}
 E -->|No| C
 E -->|Yes| M[Current stage attempt and action]
 S --> M
```

**Stage Attempt** хранит состояние конкретной попытки этапа. Это позволяет вернуться к упражнению с новым score и одновременно сохранить историю прошлой попытки. **Action Result** — типизированный итог одного завершённого действия. Он должен иметь устойчивую идентичность, иначе потерянный ответ HTTP может привести к двойному начислению прогресса.

```mermaid
sequenceDiagram
 participant A as Agent
 participant C as Core use case
 participant D as PostgreSQL
 A->>C: record action result with operation ID
 C->>D: lock and validate current attempt
 C->>C: calculate score and transition
 C->>D: atomic result, progress, next step and dedup
 C-->>A: confirmed outcome and next step
 A->>A: adapt teaching action at safe boundary
```

### Почему существуют три фазы расчёта

Problem Score помогает решить, стоит ли заводить задачу. Knowledge Score проверяет необходимость ещё не начатой задачи. Stage Score управляет исполнением уже начатой задачи. Для одной способности эти накопительные механизмы взаимоисключающие (§5.4). Task Progress — нормализованное представление выполнения конкретного плана, а не процент знания языка. Пример: ученик начинает новый план с 0% Task Progress, хотя уже может знать часть материала. Числовой Stage Score начинается с 50, чтобы иметь пространство как для успешных, так и для неуспешных действий.

| Событие | Где влияет | Что означает |
|---|---|---|
| Ошибка по ещё не решаемой проблеме | Problem Score | Свидетельство необходимости задачи |
| Успешный целевой Action | Stage Score | Продвижение текущего этапа |
| Все обязательные этапы освоены | Task lifecycle | Mastered для конкретного плана |
| Самостоятельный успех по неначатой Task | Knowledge Score | Свидетельство, что запланированная задача может быть ненужной |
| Подтверждённое знание после урока | Knowledge Status | Фактическое состояние атомарной способности |

### Числовой пример и recovery

Для S=50 первый самостоятельный успех даёт 56; следующий — 61,28. При ошибке после этого получаем 55,152. Это не линейный счётчик правильных ответов: прибавка зависит от расстояния до 100, а снижение — от текущего значения. Отображаемое округление не участвует в сравнении с порогами.

```mermaid
flowchart TD
 A[Validated Action Result] --> S[Update stage score or binary result]
 S --> Q{Stage outcome?}
 Q -->|Between thresholds| C[Continue action]
 Q -->|Upper threshold or binary pass| N{All mandatory stages done?}
 N -->|No| T[Next or earliest unfinished stage]
 N -->|Yes| M[Task mastered]
 M --> P[Set Known, reset P, successor if applicable]
 P --> FCEFR[Recompute CEFR from Knowledge]
 Q -->|Lower threshold| R[Recovery]
 R --> F[Failed stage new attempt at 50]
 R --> B[Previous stage partial restart or binary repeat]
```

Recovery — повтор части плана, а не наказание и не полное стирание прогресса. Если ученик временно отказался от этапа, его незавершённость остаётся видимой. Возврат к нему после других этапов не требует уничтожить уже успешно выполненные части.

Task ID стабилен; не более одной актуальной незавершённой Task на student/topic/problem; статусы Identified, In Progress, Mastered, Reopened; exclusion независима (`excluded_at`). Restore excluded unfinished с progress, reopen Mastered — новая попытка полного плана, baseline 50/0, history retained. Не переносить progress при смене Problem Type.

Selection: если нет текущей готовой Roadmap, обычная Conversation. Иначе явный запрос ученика имеет приоритет; затем применяется непосредственный автоматический переход к необходимой незавершённой прикладной Task по §5.5; затем — последняя практиковавшаяся доступная незавершённая Task, другие начатые и новые по порядку Roadmap. Проверить prerequisites: Grammar Knowledge-only guard из §5.3 не меняет правила других Skills. Не хранить отдельную Active Task; `last_practiced_at` обновлять по фактической практике, не по read или назначению следующего шага. Один основной step: task, stage attempt, method, action, соответствующий контекст. Не хранить подробный Lesson Plan. Явный запрос ученика может временно переключить Task/Action, progress сохраняется; после переключения следующее занятие продолжает последнюю практиковавшуюся. Если все задачи завершены, Conversation и обсуждение новой цели, не повышать CEFR просто по факту окончания Roadmap: изменение вычисляется из Knowledge Status по §5.7. Инициализация attempt при read допустима только идемпотентно (SHOULD), не означает фактическое начало обучения и не выключает K. Identified/Reopened становится In Progress только по протоколу фактического начала конкретного Teaching Action (§10.4).

Teaching Action Started (R-002.4 / §10.4): конкретное действие готово к немедленному предъявлению в Active; Agent передаёт стабильный start operation ID и source cutoff перед первой репликой действия. Core под lock валидирует execution fence и актуальность Task/attempt, сохраняет In Progress/границу фазы, выключает K и инициализирует stage. Agent начинает предъявление только после ACK; unknown — lookup/retry того же ID, conflict — reload step до предъявления. ACK не начисляет прогресс и не означает, что ученик услышал или выполнил действие.

Action Result sync: Agent передаёт `operation_id`, `lesson_id`, `learning_task_id`, `task_attempt_no`, `stage_attempt_id`, ссылку на принятый `start_operation_id`, typed outcome и source/evidence references. Core проверяет runtime execution fence, ownership, принятый start текущей попытки, актуальный stage и idempotency; применяет результат, рассчитывает score, transitions и следующий step атомарно. Result без принятого start не начинает Task неявно. Wrong then corrected with hint = error; hint before attempt neutral; одна оценка на законченный Action. Assisted correct не independent success. Синхронная оценка касается целевого навыка Action. Observations не пересчитывают Stage Score/Task Progress задним числом.

Numeric stage score S∈[0,100], старт 50. Independent success S'=S+(100−S)×0.12. Error S'=S×0.90. Self-corrected error S'=S×0.96. Assisted/neutral — без самостоятельного бонуса. Binary stage — demonstrated understanding true/false, без числового веса. S≥85 завершает этап; S≤15 — recovery; между — продолжать. N(S)=clamp((S−50)/35,0,1). TaskProgress=100×Σ w_i N(S_i), веса numeric sum 1, незапущенный stage contribution 0. Mastered iff all mandatory binary/numeric complete и progress 100. Точность округления TBD, хранить достаточную точность и не сравнивать округлённый UI с порогом. Пример: LP-001 Explanation done, Exercises S=67.5 → 50%; S=85 → 100% и Mastered. LP-004 Exercises mastered и Conversation S=70 → 30+70×20/35=70%. Не добавлять readiness/effectiveness scores.

Recovery: нижний порог failed numeric stage → новая попытка с 50; предыдущий завершённый numeric stage переоткрывается с (old S+50)/2 (85→67.5), binary повторяется; ранее пропущенный незавершённый сохраняет score, не начатый стартует 50. Если первый этап провален — новая попытка 50 и альтернативный Action если имеется, exact cycling TBD. Не автоматически пропускать этап; только явный временный skip, без mastery. После достижения конца возвращаться к первому незавершённому, сохранять уже освоенные последующие stages. Изменение Action по явному запросу сохраняет score, recovery меняет по правилам. После Mastered установить Known для соответствующей атомарной способности, reset P=0 и выполнить CR-006 transition если применимо; пересчитать CEFR по R-003. Knowledge Score не переносится в Stage Score. Дополнительные Explanation вне плана не создают новую Stage. Точные правила при повторном провале без alternate и конфликте переходов TBD, не придумывать новую метрику.

### 5.7. Deterministic CEFR Calculation (R-003; CR-007 superseded)

CEFR в Speaky — внутренняя ориентировочная оценка уровня языковых способностей по Topic Map. Она не является официальной сертификацией CEFR: MVP не оценивает полноценно Reading/Writing; качество и полнота каталога критичны для соответствия внешним уровням. **Регулярный CEFR не оценивается LLM.** Уровень определяется результатами обучения и подтверждёнными/инициализированными Knowledge Status, а не процентом исполнения персональной Roadmap.

```mermaid
flowchart TD
 IA[Initial Assessment] --> K[Knowledge Status]
 PS[Problem Score threshold] --> K
 KS[Knowledge Score threshold] --> K
 M[Task Mastered] --> K
 T[Topic Map] --> C[Select Core Topics by level]
 K --> A[All applicable abilities Known?]
 C --> A
 A --> P[Compute level coverage]
 P --> R[Initial / promotion / retention rule]
 R --> L[Current CEFR]
 L --> F[Duration Forecast]
```

#### 5.7.1. Освоение отдельной темы и уровня

Для Grammar требуется Known у Knowledge и Application, для Vocabulary — Passive и Active, для Speaking и Listening — соответствующая одна способность. В общем случае Topic освоена тогда и только тогда, когда **все применимые** к ней комбинации Topic + Problem Type имеют Known. Отсутствие Task не доказывает знание, отсутствие записей не удовлетворяет условию. Topic с пустым/некорректным набором применимых типов — ошибка каталога, не автоматически mastered. Перечень применимости должен быть однозначным (TBD catalog contract).

| Событие | Влияние на освоение |
|---|---|
| Initial Assessment / lower-level assumption присвоил Known | Способность считается Known с соответствующим происхождением |
| Knowledge Score достиг порога | Known, даже если явно согласованная Task сохранена |
| Task Mastered | Known для соответствующей способности |
| Task Progress 70% | Не является самостоятельным доказательством Known |
| Task исключена по подтверждённому знанию | Known, не Mastered |
| Task исключена по отказу или изменению цели | Не присваивает Known автоматически |
| Problem Score достиг порога | Not Known для соответствующей способности |

Учитываются только Core Topics данного уровня. Elective Topics индивидуальной цели не блокируют достижение CEFR. Например, незнание специализированной технической лексики не должно само по себе препятствовать общему B1. Уровни оцениваются **независимо**, не требуется стопроцентное освоение всех предыдущих уровней для освоения следующего.

Для уровня L:

`Coverage(L) = 100 × count(fully_known_core_topics(L)) / count(all_core_topics(L))`.

Coverage — вычисляемое значение, не отдельная накопительная метрика и не новый persisted Score. Используем полный набор Core Topics уровня из валидированного каталога, независимо от количества созданных Tasks, цели и отказов от обучения. Уровень с нулевым числом Core Topics не считается освоенным (SHOULD, защитный guard до точного catalog contract). Точное сравнение использует исходные количества/достаточную точность, не округление UI.

#### 5.7.2. Initial CEFR, повышение и сохранение уровня

R-003 с уточнением CSAR-006 задаёт следующие асимметричные правила:

| Момент | Критерий |
|---|---|
| Первоначальное присвоение | Максимальный уровень с Coverage ≥ начального порога 90–95% (точный порог EXPERIMENTAL) |
| Достижение нового уровня в регулярном обучении | Выбрать самый высокий уровень выше текущего с Coverage=100%; промежуточный уровень не является дополнительным gate |
| Сохранение уже присвоенного/достигнутого уровня | Coverage текущего уровня ≥90% |
| Понижение | Если Coverage текущего уровня <90% и нет подходящего повышения, выбрать самый высокий нижний уровень с Coverage≥90%; если такого нет — Current CEFR=null |
| Повторное достижение после понижения | Обычное повышение: Coverage=100%; прежнее присвоение не снижает порог |

Важное отличие от CR-004: LLM `estimated_cefr` и fallback — исходный ориентир для инициализации Known на уровнях строго ниже него (§5.2.4), но не безусловный Current CEFR. После инициализации Core вычисляет начальный уровень по Coverage (CEFR-Q06 B). Например, LLM предложила B1, а A1/A2 освоены по исходным допущениям, B1 покрыт на 40%: при пороге 90% Current CEFR = A2. B1 остаётся диагностическим ориентиром. Если ни один уровень не удовлетворяет критерию, вычисленный уровень ещё не определён; не выдавать fallback A1 за подтверждённое освоение. Student Context сохраняет current-null и отдельно предварительный ориентир с provenance; forecast не подставляет неподтверждённый уровень и при недостатке входов отсутствует с причиной (§3.4/§5.3). Сохранять исходное назначение, не повторять lower-level initialization после изменения Current CEFR.

```mermaid
flowchart TD
 S[Initialized Knowledge] --> I[Find highest level meeting initial threshold]
 I --> C[Assign initial current CEFR]
 C --> N[Regular learning changes Knowledge]
 N --> P[Recompute coverage from catalog]
 P --> H{Higher level fully mastered?}
 H -->|Yes| U[Highest higher level with coverage 100]
 H -->|No| R{Current level meets retention threshold?}
 R -->|Yes| K[Keep current CEFR]
 R -->|No| D[Highest lower level with coverage at least 90 or null]
 U --> F[Recalculate forecast if changed]
 D --> F
 K --> N
 F --> N
```

Пример с согласованным порогом сохранения 90%; для первой строки взят кандидат первоначального порога 90%:

| Событие | A2 | B1 | B2 | Current CEFR |
|---|---:|---:|---:|---|
| После Initial Assessment | 96% | 92% | 15% | B1 |
| Регулярное обучение | 100% | 100% | 95% | B1 |
| Освоили оставшиеся B2 Core Topics | 100% | 100% | 100% | B2 |
| Подтверждён один новый пробел B2 | 100% | 100% | 98% | B2 сохраняется |
| Покрытие B2 стало ниже 90% | 100% | 100% | 89% | B1: самый высокий нижний уровень с Coverage≥90% |

Пробел A2 не блокирует B1 автоматически: уровни оцениваются независимо. Для повышения выбираем максимальный более высокий уровень с Coverage=100%, даже если промежуточный уровень ещё не достиг 100%; необходимые нижние пробелы остаются в Roadmap. При отсутствии повышения сохраняем текущий уровень при Coverage≥90%; ниже 90% выбираем максимальный нижний уровень с Coverage≥90%, независимо от того, присваивался ли он раньше. Если такого уровня нет, Current CEFR=null, без автоматического присвоения A1. Повторное достижение утраченного уровня требует 100%. Понижение вызывается подтверждённым изменением Knowledge Status, а не единичной ошибкой. Первоначальный порог используется один раз после Initial Assessment и не становится разрешением повышать уровень при регулярном обучении на 90%. Если при регулярном пересчёте Current CEFR=null (после initial assignment или понижения), выбирается самый высокий уровень с Coverage=100%; если такого нет, сохраняется null. Первоначальный порог повторно не используется.

**Оставшаяся калибровка и границы текущего scope.** Точный первоначальный порог в диапазоне 90–95% остаётся EXPERIMENTAL и проверяется CORE-SPIKE-002; согласованные 90% для сохранения/понижения не назначают его автоматически. Current CEFR может отсутствовать: Student Context отдельно передаёт null и диагностический ориентир с происхождением; Саша не называет ориентир подтверждённым вычисленным уровнем. Развитую модель миграций каталога не проектируем в текущем MVP. Сохраняется согласованный принцип: **не понижать уже присвоенный CEFR только из-за изменения Topic Map**; механизм изменения каталога для существующих учеников отложен и не добавляет текущему продукту новый процесс. Для выбранного алгоритма достаточно текущего присвоения и его происхождения; отдельный реестр ранее достигнутых уровней для demotion/re-attainment не требуется. Имена nullable/provenance полей, точность вычислений и wire schema — детализация контракта, не новые продуктовые правила.

Расчёт запускается при значимом изменении Knowledge Status (Initial Assessment, postlesson Observations, sync Mastered), включая завершение Task в ходе урока. Current CEFR и связанные изменения знания должны быть согласованы транзакционно; forecast пересчитывается при изменении уровня, длительные follow-up выполняются durable. Не генерировать Roadmap целиком только из-за изменения CEFR; конкретные пробелы добавляются/исключаются обычными правилами, уровень инициализации не переприсваивается. Target CEFR меняется только по согласию. Не хранить `cefr_update` от LLM в регулярном анализе; CR-007 regular LLM reassessment заменено R-003.

<a id="section-6"></a>
## 6. Billing

### 6.1. Оплаченный доступ не равен расписанию

Subscription задаёт оплаченный интервал, Payment — подтверждённую финансовую операцию, а Lesson — конкретное занятие. Наличие регулярного расписания не даёт право на вход без оплаченного периода; наличие подписки не означает, что все будущие уроки уже созданы. Telegram остаётся доступен независимо от оплаты.

```mermaid
flowchart TD
 P[Verified payment success] --> S[Paid period]
 S --> R[Nearest eligible lesson materialization]
 S --> E{Period end reached?}
 E -->|No| A[Eligible for regular join]
 E -->|Yes| N[Attempt renewal]
 N -->|Success| S
 N -->|Failed| F[No new access; manual renewal option]
 N -->|Unknown| U[Reconcile same payment identity]
 U --> N
```

Пример календарной арифметики: период, начатый 31 января, заканчивается 28 февраля в невисокосном году; при продолжении сохраняется anchor day 31, поэтому следующий край — 31 марта. Это не фиксированные 30 суток. Часовой пояс и точный provider protocol ещё открыты. В уже начатом уроке истечение подписки не обрывает разговор.

Один тариф, месячная подписка, без лимита уроков; Telegram бесплатен. Подписка нужна для regular lesson, не для Trial или обычного чата. Initial purchase после состоявшегося Trial, готовой и доставленной Roadmap, согласованного regular schedule. Полнота диагностики не условие. Цена конфигурационная, payment amount/currency snapshot. Access вычисляется `period_start <= now < period_end` по подтверждённому оплаченному периоду; не отдельный active state и не consumption counter. Initial period начинается в момент успешной оплаты, календарный месяц, anchor day с clamp (31 Jan→28 Feb→31 Mar). Timezone для календарной арифметики TBD. Автопродление на границе expiration; failed charge не повторяется автоматически, manual renewal; unknown technical outcome — retry/reconcile той же операции, не новая charge. Без grace. Уже начатый урок заканчивается, новые не допускаются после истечения. Расписание/учебные данные сохраняются; после gap reactivation от момента платежа, ближайший урок, без retro lessons или Trial.

Payment provider verified webhook/response, ownership/amount/currency checks, stable operation/payment identity. Pending/unknown не даёт access. Не начинать повторную initial purchase при active subscription. Concurrent manual/auto renewal: один pending/unknown платёж на оплачиваемый период, атомарное резервирование и provider idempotency, reconciliation before new charge. Точный lock/unique index/provider contract — зона основателя и TBD (P0-004). Subscription/payment states и refunds/chargebacks/disputes/pricing/taxes — не додумывать; proposed payment lifecycle Pending/Succeeded/Failed/Cancelled, unknown operational outcome отдельно. Интеграцию и тестирование payment provider выполняет основатель, не назначать coding-agent задачу на самостоятельный выбор. Core обязан обеспечить access invariants и contract boundary. Удаление данных отключает renewal, не автоматически refund.

<a id="section-7"></a>
## 7. Telegram, Notifications & Auth

### 7.1. Входящие сообщения, генерация и доставка — разные процессы

Если ученик отправил три коротких сообщения подряд, Саша должен воспринимать их как одну мысль, а не запускать три параллельных ответа. Если сообщение пришло во время звонка, его нельзя терять или немедленно запускать второго репетитора. Debounce объединяет сообщения, durable queue переживает перезапуск, а admission обеспечивает отсутствие параллельного исполнения.

```mermaid
flowchart TD
 T[Telegram Update] --> D[Persist and deduplicate]
 D --> A[Acknowledge webhook]
 D --> B[Accumulate per student]
 B --> Q{Active text or voice?}
 Q -->|Yes| B
 Q -->|No| F[Freeze ordered batch and request ID]
 F --> W[Core Worker calls Agent]
 W --> R[Persist ordered response]
 R --> O[Durable delivery]
 O --> H[Telegram accepted / failed / unknown]
 H --> K[Ack to Agent history]
```

**Generated** означает, что ответ сохранён Agent. **Accepted** означает, что Telegram принял отправку. Это не подтверждает чтение пользователем. В текстовом MVP (TG-06, решение владельца от 26.12.2026) Core допускает не более одной попытки отправки каждого сообщения в Telegram. Подтверждение даёт accepted, явный отказ даёт failed, при неопределённом исходе сохраняем unknown. Продолжаем диалог без автоматической повторной отправки и новой генерации.

До вызова Telegram Core надёжно фиксирует начало попытки. При перезапуске до этой отметки отправляет сохранённое сообщение в порядке очереди. Если попытка начата, но исход не записан, выставляет `unknown`, даже если сбой произошёл до сетевого вызова. Это допускает потерю сообщения. При подтверждении сохраняет внешний ID в пределах чата. См. [сценарии доставки](../verification/text/delivery.json).

### 7.2. Сервисные уведомления

Сервисное сообщение сообщает факт: урок состоится, оплата подтверждена или программа готова. Для него не нужно просить LLM сочинять текст и рисковать неверным временем. Agent генерирует разговорные ответы. Core планирует напоминания при создании урока; изменение записи делает старые задания неактуальными.

Production webhook, local long polling; durable persist incoming update до ACK, dedup по update_id в пределах бота. Бот и чат остаются в Core, исходный message_id уникален в пределах чата. `/start` единственный entry регистрации. Debounce группирует сообщения одного student по quiet/max window (2/8 sec только пример, TBD). Frozen batch immutable, stable request_id; сообщения во время active text/voice накапливаются, после остановки объединяются в следующий turn (V2), без отмены текущего turn. Во время voice молчим, не отправляем автоматический ответ; после gate release не ждать Initial Assessment/Observations. Core Worker синхронно ждёт Agent HTTP response, на timeout/unknown повтор того же request_id, безопасное восстановление. Следующий text возможен после durable persist предыдущего ответа для delivery, не ждёт Telegram accepted. До final delivery ack Agent продолжает по подтверждённым Core facts: не повторяет уже сохранённые цель/запись; завершает Onboarding только по accepted final message, привязанному к его существующему workflow/message ID. Поздний ack не завершает иной workflow; Core сообщает delivery facts, а Agent применяет собственный guard (CSAR-007). Если turn окончательно failed, безопасно остановить, уведомить и продолжать, не заявлять ложный business outcome.

Core формирует deterministic service messages; Agent — conversational responses. Relevant delivered service messages и delivery receipts передаются Agent history без нового AI loop. Accepted Telegram означает provider accepted, не read. Durable delivery per message, порядок dialog relative, один in-flight send на chat; urgent reminders могут обойти retrying dialogue, не ломая относительный порядок остальных dialog messages. Stable payload и delivery ID, не regenerating LLM response. Для текстового MVP при unknown не повторяем отправку даже после перезапуска. Возможна потеря сообщения. Повтор receipt между сервисами допустим. За пределами текстового пилота сохраняется D1 с ограниченным повтором того же сообщения и риском дубля. Proposed statuses Pending/Sending/Accepted/Unknown/Failed/Cancelled.

Reminders Trial и Regular: −24h и −5min, plan при создании, прошедшие времена пропускаются, перед отправкой проверить актуальное время/статус/paid entitlement, отмена/перенос отменяет старые jobs и ставит новые. Roadmap delivery: summary + полный PDF, deterministic Core rendering, стабильный артефакт на retry, без Mini App. Готовность Roadmap ≠ delivery. Для purchase требуется accepted обоих компонентов; grouping contract/retry scope TBD (P1-011), не блокировать обычный диалог. Хранение PDF/retention TBD, не создавать storage service без необходимости.

Mini App: verify Telegram initData server-side (B1), authenticity, expiry, ownership, replay/security policy; не доверять client student_id. Mini App только для voice call. Точные token TTL/clock skew/session binding TBD. Telegram webhook authenticity и s2s auth отдельны.

<a id="section-8"></a>
## 8. Data Architecture

### Почему таблицы разделены именно так

В базе храним авторитетные факты, а не копии всех вычисляемых представлений. Например, одна Task и её попытки позволяют получить текущий прогресс и историю; отдельная таблица Roadmap с дублированными состояниями задач породила бы рассинхронизацию. Lesson Analysis хранит результат проверки вместе с происхождением, а не заменяет оригинальную историю Agent.

```mermaid
erDiagram
 STUDENTS ||--o{ LEARNING_GOALS : has
 STUDENTS ||--o{ STUDENT_TOPIC_KNOWLEDGE : learns
 TOPICS ||--o{ STUDENT_TOPIC_KNOWLEDGE : describes
 TOPICS ||--o{ TOPIC_PREREQUISITES : requires
 STUDENTS ||--o{ STUDENT_PROBLEM_SCORES : observes
 TOPICS ||--o{ STUDENT_PROBLEM_SCORES : concerns
 STUDENTS ||--o{ LEARNING_TASKS : practices
 TOPICS ||--o{ LEARNING_TASKS : concerns
 LEARNING_GOALS ||--o{ LEARNING_TASKS : guides
 LEARNING_TASKS ||--o{ LEARNING_TASK_STAGES : attempts
 LEARNING_TASK_STAGES ||--o{ LEARNING_ACTION_RESULTS : records
 STUDENTS ||--o{ LESSONS : attends
 LESSONS ||--o{ LEARNING_ACTION_RESULTS : contains
 LESSONS ||--o| LESSON_ANALYSES : analyzed
 STUDENTS ||--o{ REGULAR_SCHEDULES : schedules
 STUDENTS ||--o{ SUBSCRIPTIONS : pays
 SUBSCRIPTIONS ||--o{ PAYMENTS : confirmed_by
 STUDENTS ||--o{ TELEGRAM_UPDATES : receives
 STUDENTS ||--o{ TELEGRAM_DELIVERIES : delivers
```

ERD поясняет логические связи, не утверждает nullable-поля, cardinality истории или SQL constraints сверх описанных правил. Idempotency records и таблицы очереди — инфраструктурные структуры; связь с операцией определяется scope и стабильным ключом. Telegram Update может предшествовать созданию Student, поэтому на диаграмме показана связь после идентификации, а не обязательный FK на приёме. Agent хранит собственную историю в отдельной схеме; cross-schema FK запрещены.

### Назначение и логические поля таблиц

MUST: одна schema `core`; PostgreSQL transactions, constraints, migrations; sparse records, стабильные IDs, предметная история, без универсального event sourcing. pgx/sqlc/Goose. Ниже логическая модель 17 согласованных предметных таблиц; точные типы, имена полей и индексы — SHOULD до DDL. River-managed tables не часть этого перечня. Не создавать отдельные таблицы roadmap, context, active_task, observations, proposal, knowledge_map, lesson_plan, homework.

| Table | Logical columns / semantics |
|---|---|
| `students` | id PK, telegram_user_id unique among live students, name/preferred address, timezone/preferences, self_reported_cefr, self_reported_skills JSONB, timestamps; deletion_requested_at proposed; persist current_cefr (nullable) and assignment provenance for the agreed initial/promotion/retention rules; no separate attained-level registry is required; current Agent execution fence {execution_id, execution_epoch, lease_expires_at} as technical metadata on this record (§10.3); exact column names/types TBD |
| `learning_goals` | id, student_id FK, category, original_goal, target_cefr, deadline nullable, active marker, roadmap_generated_at, timestamps; one current goal per student |
| `topics` | stable id, skill, cefr, title/ability, core/elective classification, catalog metadata; loaded from Git |
| `topic_prerequisites` | topic_id, prerequisite_topic_id composite PK; no self/cycles, compatible skill |
| `student_topic_knowledge` | student_id+topic_id+problem_type composite PK (R-002.3), status, reason/provenance, source_analysis_id or source action/task reference as applicable, updated_at; missing = Unknown unless explicitly initialized by level assumption; physical sparse representation TBD |
| `student_problem_scores` | student_id+topic_id+problem_type PK, P score, proposal_declined_at nullable, updated_at; active only outside current unfinished Task; reset/activation boundary per phase (§5.4); physical phase boundary fields SHOULD |
| `learning_tasks` | id, student_id, topic_id, problem_type, learning_goal_id, status, position, goal_relevance, problem_is_hypothesis, plan_config snapshot, current_stage_index, attempt_no, excluded_at, timestamps; Knowledge Score (SHOULD field on existing task/current attempt, 0 initially, active only before first action); actual first-action phase boundary, last_practiced_at, source/explicit consent and exclusion reason metadata, exact column names/types TBD |
| `learning_task_stages` | id, task_id, task_attempt_no, stage_index, stage_attempt_no, method/action, score or binary result, attempt outcome/start/end; historical attempts preserved |
| `learning_action_results` | operation_id unique, lesson_id, task/current attempt and stage_attempt_id, accepted start_operation_id, source message refs and source_to_sequence_no, outcome, score_before/after, result snapshot, created_at; typed start/source linkage per §10.4 |
| `lesson_analyses` | id, lesson_id, source_result_id, conversation_id, transcript_cutoff, transcript_complete, analysis_result JSONB, model/prompt_version, created_at/applied_at; one accepted application per lesson; analysis kind initial_assessment OR observations, separate output schema; trusted catalog/schema provenance, initial fallback/initialization and applied result metadata SHOULD |
| `regular_schedules` | id, student_id, recurrence (days/times/durations), timezone, revision/timestamps; exact representation TBD |
| `lessons` | id, student_id, type, status, scheduled_start, duration, actual_start/end (Core `started_at` is the same start fact in the contract), termination_reason, schedule_id nullable, agent conversation/session references; current connection_epoch and readiness facts, canonical stop_intent {id, accepted_at}, timer projection/revision and terminal facts in existing record/metadata; timestamps; occurrence identity storage TBD |
| `subscriptions` | id, student_id, paid period start/end, billing_anchor_day, auto-renewal setting/provider refs; period history semantics TBD |
| `payments` | id, student_id, subscription/period reference, amount/currency snapshot, normalized status, provider transaction ID, operation identity, timestamps |
| `telegram_updates` | update_id unique, student/chat binding, payload, received_at, processing/batch reference/status; batch payload in durable queue |
| `telegram_deliveries` | stable id, student/chat, source, ordered message/group identity, immutable payload/file ref, status, provider message id, attempts, timestamps |
| `idempotency_records` | scoped operation_id, request fingerprint, canonical outcome, timestamps; distinct identity for each logical mutation |

Relationships: students 1:N goals, lessons, tasks, analyses through lessons, payments, schedules; topics 1:N student knowledge/problem/task; tasks 1:N stage attempts; attempts 1:N action results; lessons 1:0..1 accepted analysis. No cross-schema FK to Agent. `analysis_result` is typed by lesson/analysis kind: `initial_assessment` contains validated estimated_cefr, reason, knowledge_findings, limitations, selected fallback/reference source and initialized state provenance; `observations` contains structured evidence and existing application result metadata. No regular LLM `cefr_update`. Exact provisional level persistence if resolved later in Telegram requires contract TBD, no separate table by default. TaskProgress computed from current attempts, not independently mutable counter. `position` derived/reconciled stable ordering; no numerical priority score. Status history via domain records; `excluded_at` alone may be insufficient to distinguish wrong-type vs declined vs goal exclusion; reason/source guard design TBD P1-008. Financial retention and deletion tombstone may require minimal non-domain metadata; explicit design approval before introducing table.

#### 8.1. Изменения модели хранения знаний и метрик

В v1.1 статус знания был на уровне Topic. В v1.2 его ключ включает Problem Type; существующие 17 предметных таблиц сохраняются как логическая модель. `student_topic_knowledge` хранит Knowledge Status, `student_problem_scores` — P и suppression отказа, `learning_tasks` или существующая запись текущей попытки — K для неначатой задачи (SHOULD, не новая таблица), `learning_task_stages` — S/binary и историю. Не хранить отдельные Knowledge Score records для всех Topics. Нельзя использовать K как второй активный P. `Task Progress` и `Coverage` вычисляются. Инициализация Known нижележащих уровней должна иметь авторитетное происхождение: либо materialized записи, либо явно определённое эквивалентное представление с overrides; нельзя трактовать missing row одновременно как Known и Unknown без правила. Рекомендуется materialize применимые lower-level assumptions один раз; физическое решение TBD.

```mermaid
flowchart TD
 K[Student + Topic + Problem Type] --> KS[(student_topic_knowledge)]
 K --> P[(student_problem_scores)]
 K --> T[(learning_tasks)]
 T --> Q{Current attempt begun?}
 Q -->|No| C[Knowledge Score on existing task]
 Q -->|Yes| S[(learning_task_stages)]
 S --> AR[(learning_action_results)]
 KS --> CE[Computed level coverage]
 CE --> CS[Current CEFR assignment in existing state]
```

Фаза определяется Task presence, exclusion/status и принятым Core фактом начала текущей попытки (§10.4). Start metadata содержит operation_id, task attempt, conversation_id, source_after_sequence_no и Core first_action_started_at; результаты содержат исходный диапазон до source_to_sequence_no. Для Mastered/exclude/reopen сохраняются источник изменения и момент вступления новой фазы в силу; source старого анализа не становится моментом нового перехода. Точные column names допустимо выбрать в существующих таблицах/JSONB, не создавать отдельный lifecycle framework. Не переносить P/K/S друг в друга, не повторять Trial initialization поверх нового прогресса. Восстановление начатой Task сохраняет попытки и прогресс.

**Current CEFR — stateful deterministic assignment:** Coverage вычисляется из каталога и Knowledge Status, но правила initial/promotion/retention требуют помнить текущее присвоение. Минимальное хранение — существующий Student record с nullable Current CEFR и provenance; первоначальная оценка и начальное присвоение остаются в Initial Assessment. Не выводить Current CEFR из последней LLM-оценки. При повышении/повторном достижении требуется 100%; при понижении выбирается самый высокий нижний уровень с Coverage≥90%, поэтому история ранее достигнутых уровней не нужна как дополнительный gate. Предметная история сохраняется по общим правилам, отдельный CEFR Score или version engine не вводится. Принцип отсутствия понижения только из-за изменения Topic Map сохранён; механизм миграций каталога находится вне текущего scope (§5.7).

#### 8.2. Диагностические данные не расширяют предметную модель

OpenObserve хранит технические logs/traces/metrics, Langfuse — LLM telemetry. Не создавать application_logs, traces, llm_generations, evaluation_runs или business_event_store в `core`. Evidence, statuses, action history и idempotency results остаются authoritative domain data. Trace Context может быть в существующем metadata/payload durable job или входящего batch; не отдельная таблица. Production payload retention/deletion описаны в §13.9; обязательная business persistence не зависит от доставки телеметрии.

Constraints: one current goal, one active unfinished Task per identity, one accepted analysis/lesson, idempotency unique per scope, no concurrent active lessons, one nearest regular occurrence, one pending/unknown renewal per period; implement locks/unique constraints as appropriate, not just application read checks. Score bounds [0,100], binary/numeric schema validity, plan weights sum 1; valid Topic/Problem pair, phase-exclusive calculation, no duplicate attempt result, Known/Task changes and level assignment consistent in transaction. Transactions include business mutation + operation result + mandatory durable follow-up enqueue; external network not held in SQL transaction. Atomic goal reconciliation; no stale commit overwriting newer goal/lesson changes. Migration and catalog loading validated before serving. Indexes based on query access: student/status/start, active task ordering, evidence analysis by student chronology, pending delivery/job; exact SQL TBD.

<a id="section-9"></a>
## 9. Core Execution Flows

Each CF describes product scenario, transaction boundary and failure behavior. Later CR rules override earlier variants. Exact request/response field names in §10 are proposals unless specifically agreed.

### CF-001 — Student Registration & Context

**Сценарий ученика.** Ученик пишет `/start`, сообщает цель и сведения о себе, возвращается в чат и решает, записаться ли на Trial. Порядок вопросов задают [Product §7.2](product-specification.md#onboarding-telegram) и [SP-01 §5.5](SP-01-agent.md#onboarding-state).

**Техническая последовательность (логическая).**

```mermaid
sequenceDiagram
 participant A as Telegram
 participant B as Core API
 participant C as Students
 participant D as PostgreSQL
 participant E as Agent
 rect rgb(235,243,251)
  Note over A,D: 1. Ученик впервые открывает чат
  A->>B: /start update
  B->>C: register or find existing identity
  C->>D: atomic student creation if absent
 end
 rect rgb(240,248,239)
  Note over B,E: 2. Каждый ход знакомства, включая возврат
  B->>E: text turn with trusted ID
  E->>B: getStudentProfile
  B-->>E: current goal, computed CEFR, self-report
  opt Clear goal or correction
   E->>B: updateGoal
   B-->>E: confirmed goal
  end
  opt New or corrected profile facts
   E->>B: updateStudentProfile
   B->>D: check execution, commit changes and result
   B-->>E: confirmed profile
  end
 end
 rect rgb(251,245,235)
  Note over B,E: 3. Резюме и предложение в Agent
  opt Goal, consent and agreed time
   E->>B: schedule_trial (CF-002)
   B-->>E: confirmed Lesson or error
  end
 end
```

**Проверяемый результат.** Повторный `/start` сохраняет ID, цель и профиль. Если цель известна, неизвестный уровень и пропущенные вопросы не блокируют Trial. Без цели Core отклоняет запись.

**Данные и их происхождение.** Только доверенный `/start` создаёт Student. Для существующего ученика Core возвращает согласованный снимок актуальных данных. Agent сохраняет связь операции с исходными сообщениями ученика в истории turn. Статусы вопросов остаются в Workflow State. Отказ, пропуск или «не знаю» сами по себе не создают запись и не стирают прежние факты.

| Поле [OpenAPI](../core/api/openapi/text-v1.yaml) | Кто задаёт значение |
|---|---|
| `context.goal` | Core возвращает актуальную цель TG-13 или `null`. При смене намерения во время знакомства остаётся одна активная цель. |
| `context.current_cefr` | Core вычисляет A1–C1 по §5.7. До вычисления возвращает `null`. |
| `profile.self_reported_cefr` | Ученик сообщает «с нуля» (`from_scratch`), A1, A2, B1, B2, C1 или C2. Без самооценки возвращаем `null`. Отдельные варианты «с нуля» и C2 не округляем до границ каталога. |
| `profile.self_reported_skills` | Список наблюдений со слов ученика по §3.2. Если сведений нет, возвращаем `[]`. У одного навыка могут быть и сильная сторона, и трудность. |
| `profile.experience`, `preferred_address`, `deadline`, `desired_result`, `availability` | Опыт, удобное обращение, срок, желаемый результат и доступное время в формулировке ученика. Неизвестные поля опускаем. Доступность не создаёт расписание. |

Профиль передаётся на Trial и в Initial Assessment. Запись сведений не меняет Knowledge Status, вычисленный CEFR или каталог. Для ориентира по §5.2.4 подходят только уровни каталога A1–C1. Предварительный fallback после Trial не заполняет пустую самооценку.

**Чтение, запись и восстановление.** [Контракт TG-23](https://app.notion.com/p/445045c3d57681bbac05c5a31552e8e1) задаёт операции для реализации в TG-24. Общий префикс путей `/internal/core/v1`. Пилот TG-15 сохраняет прежний `GET /students/{student_id}/context`.

1. В начале хода полного знакомства Agent получает контекст одним `GET /students/{student_id}/profile`. Доверенные ID ученика в адресе, заголовке и результате должны совпадать. Недоступность Core не означает пустой профиль.
2. Agent сохраняет `operation_id` и изменения до `PATCH /students/{student_id}/profile`. Core обновляет только переданные поля. При исправлении уровня A2 на B1 список навыков сохраняется. Если передан сам список, он заменяется целиком, поэтому Agent включает все актуальные наблюдения. Явный отзыв самооценки передаётся как `null`. При разборе PATCH в Go нужно проверить присутствие ключа. Обычный указатель даёт `nil` и для пропуска, и для `null`.
3. Core проверяет владельца, исключает удаляемого ученика и применяет §10.3. Для новой записи требуется действующий `execution` под блокировкой Student. Просроченное право даёт 403, неверные данные 422. Изменения и результат фиксируются атомарно. Повтор с тем же содержимым возвращает прежний результат даже после истечения права. Подмена данных под тем же ID даёт 409.
4. При потере ответа Agent вызывает `GET /profile-operations/{operation_id}`. При 202 ждёт, при подтверждённом 404 повторяет те же изменения с тем же ID и действующим правом. Ошибка чтения оставляет исход неизвестным. Ответ 200 подтверждает исходный результат. Для резюме после восстановления Agent читает свежий профиль.
5. После резюме и согласия Agent согласует время. В CF-002 Core повторно проверяет цель, право на Trial, полномочия исполнения, время, часовой пояс и конфликты. Согласие не создаёт Lesson. Подтверждение возможно только по результату Core.

### CF-002 — Lesson Scheduling & Management

**Сценарий ученика.** Ученик выбирает время пробного урока или переносит уже созданную запись.

**Техническая последовательность (логическая).**

```mermaid
sequenceDiagram
 participant A as Student
 participant B as Agent
 participant C as Core
 participant D as PostgreSQL
 rect rgb(235,243,251)
  Note over A,C: 1. Ученик выбирает время занятия
  A->>B: preferred time
  B->>C: schedule or reschedule with operation ID
 end
 rect rgb(240,248,239)
  Note over B,D: 2. Система подтверждает доступную запись
  C->>C: validate time, ownership and entitlement
  C->>D: commit lesson and reminder intents
  C-->>B: confirmed lesson
 end
 rect rgb(251,245,235)
  Note over A,B: 3. Ученик получает подтверждение
  B-->>A: confirmed time
 end
```

**Проверяемый результат.** Повтор операции не создаёт второй Lesson; перенос сохраняет идентичность записи.

**Правила основного пути и отказов.**

Student requests trial time; Agent collects actual time/timezone; Core validates Trial entitlement, availability/conflicts and future start, creates Scheduled Lesson and reminder jobs atomically. No slot pool or slot_id. Explicit reschedule same Lesson ID, revalidate and replan reminders. Cancel/no-show before actual start restores Trial eligibility. Join −5/+15. Regular arbitrary booking from earlier CF superseded by CF-003: one-off request may only move existing next regular lesson, not add another. Repeated operation returns same result; stale schedule updates conflict rather than silent overwrite.

### CF-003 — Regular Schedule & Lesson Materialization

**Сценарий ученика.** У ученика регулярные занятия по вторникам и четвергам; после завершения вторника появляется ближайший четверг.

**Техническая последовательность (логическая).**

```mermaid
sequenceDiagram
 participant A as Trigger
 participant B as Core Worker
 participant C as Lessons
 participant D as PostgreSQL
 rect rgb(235,243,251)
  Note over A,C: 1. Согласовано расписание, прошла оплата или завершён урок
  A->>B: terminal lesson or schedule/renewal change
  B->>C: materialize nearest eligible occurrence
 end
 rect rgb(240,248,239)
  Note over B,D: 2. Определяем ближайшее допустимое занятие
  C->>D: lock and check schedule and paid period
 end
 rect rgb(251,245,235)
  Note over B,D: 3. Следующий урок становится доступным или откладывается
  C->>D: create or reuse eligible next lesson and reminders
 end
```

**Проверяемый результат.** Одна ближайшая запись при параллельных заданиях; отменённый occurrence не должен создаваться повторно (ключ TBD).

**Правила основного пути и отказов.**

Student agrees fixed recurrence, save schedule. On successful subscription activation, compute nearest eligible start, create one regular lesson. On terminal outcome of any kind, next recurrence strictly after consumed occurrence, not simply after now; prevents immediate recreation of cancelled occurrence. If next start not in paid period, no materialization and renewal messaging. Renewal/reactivation recomputes nearest eligible future occurrence; no backlog of past lessons. Permanent rule change re-evaluates nearest; one-off transfer does not change recurrence and cannot cross next recurrence (duration boundary TBD). No additional lessons or schedule disabling in MVP. Atomic lock/unique identity protects duplicate jobs, recurrence key exact TBD. Never overwrite In Progress Lesson on schedule edit; handling of concurrent edits and started lesson formalization required.

### CF-004 — Lesson Admission & Lifecycle

**Сценарий ученика.** Ученик подключается к уроку, ненадолго теряет сеть и возвращается либо завершает звонок.

```mermaid
sequenceDiagram
 participant M as Mini App
 participant C as Core
 participant A as Agent
 participant L as LiveKit
 rect rgb(235,243,251)
  Note over M,C: 1. Явное подключение после локальной подготовки media
  M->>C: read Snapshot
  M->>M: microphone ready by explicit action
  M->>C: join or resume
  C->>A: prepare admission
  C->>L: room and dispatch
  C-->>M: token, session and connection epoch
 end
 rect rgb(240,248,239)
  Note over M,A: 2. Обе стороны готовы к одному подключению
  M->>L: connect audio
  M->>C: Client Ready for current epoch
  A->>C: Agent Ready for current epoch
  C-->>A: barrier satisfied
  A->>C: lesson_started
  C->>C: persist started_at once if still allowed
  C-->>A: ACK before timer and greeting
 end
 rect rgb(251,245,235)
  Note over M,A: 3. Остановка переживает закрытие клиента
  opt Explicit End
   M->>M: stop local audio
   M->>C: lesson-scoped End
   C->>C: persist canonical Stop Intent and block start
   C-->>M: 202 Accepted
   C->>A: durable stop of current execution
  end
  A->>C: immutable final result
  C->>C: classify and persist outcome
 end
```

**Проверяемый результат.** Token/один ready-сигнал не расходуют Trial. Core `started_at` — единственная истина о начале. Pending Stop Intent виден после reload. Reconnect сохраняет Lesson/Conversation и не повторяет знакомство.

**Правила основного пути и отказов.** Проверки admission и окно −5/+15 сохраняются. Media First предшествует join/resume mutation. Core/Agent согласуют одну пару `voice_session_id + connection_epoch`; readiness loss инвалидирует её однократно, сбрасывает оба ready-факта и приостанавливает generation/timer до восстановления. Mute не является readiness loss. Runtime effects дополнительно защищены execution fence (§10.3). Для первого старта Core атомарно проверяет барьер/Stop Intent и сохраняет started_at; Agent ждёт ACK до таймера/приветствия. Начатый урок после допустимого recovery или expiry подписки продолжается без нового старта. End относится ко всему указанному Lesson, а старый session ref не отменяет намерение завершить его текущее исполнение. До started_at explicit End → Cancelled, technical startup failure → Interrupted; после старта исход определяется §10.1. Terminal outcome и jobs анализа/материализации фиксируются надёжно и независимо; анализ не блокирует освобождение gate. SDK timeout/grace/cleanup и точные wire forms подтверждаются существующими spikes, без нового сервиса.

### CF-005 — Lesson Analysis & Initial Assessment

**Сценарий ученика.** После разговора Саша получает новые факты о знаниях; ученик может продолжать Telegram до окончания анализа.

**Техническая последовательность (логическая).**

```mermaid
sequenceDiagram
 participant A as Agent
 participant B as Core API
 participant C as Core Worker
 participant D as LLM
 participant E as PostgreSQL
 rect rgb(235,243,251)
  Note over A,E: 1. Урок завершён, анализ поставлен в очередь
  A->>B: final immutable result
  B->>E: accept and enqueue
  B-->>A: durable ack
  C->>A: fetch transcript range
 end
 rect rgb(240,248,239)
  Note over C,E: 2. Выполняем соответствующий анализ
  alt Trial with diagnostic material
   C->>D: Initial Assessment input
   D-->>C: initial estimate and findings
  else Regular with material
   C->>D: Observations input
   D-->>C: structured evidence only
  else No usable material
   C->>C: no fabricated findings; Trial fallback if occurred
  end
 end
 rect rgb(251,245,235)
  Note over C,E: 3. Уточняем учебное состояние ученика
  C->>C: validate; initialize or select current metric phase
  C->>E: apply chronologically, reconcile and compute CEFR
 end
```

**Проверяемый результат.** Повтор результата не удваивает изменения; старый анализ не переигрывается поверх новых; без материала не фабрикуем свидетельства.

**Правила основного пути и отказов.**

Agent terminal conversation snapshot and durable result; Core accepts idempotently and enqueues analysis. Fetch immutable transcript with cutoff, flags. No material → no fabricated findings; Trial fallback still available if started. **R-001A/R-001B:** Trial runs only independent Initial Assessment (own input/output and prompt), not Observations; initialize Knowledge Status per R-002.5, then determine initial CEFR per R-003. Regular runs only Observations (five fields and four outcomes, no current state in LLM input). Core validates schema, IDs, evidence scope, compatibility, dedup and source order. Load current state, choose P for no task, K for unstarted Task, skip both for started Task; do not apply old evidence across phase boundaries. Check final K after all relevant lesson observations, set status, apply consent/exclusion rules. No stage score recalculation. Apply status, Task, CEFR and applicable follow-up atomically. No LLM CEFR update. Forecast update on changed level. One accepted result per Lesson; chronological per student; permanent failure earlier is skipped, not replayed later. Technical failure retry same result, no repeat Trial for insufficient data. No retrospective reanalysis of all history. New lesson allowed while pending using last confirmed state; revalidate affected records before commit. See §5.2, §5.4, §5.7, §11.3.

### CF-006 — Initial Roadmap Generation

**Сценарий ученика.** Ученик выбирает целевой уровень и получает индивидуальный полный путь, даже если исходный уровень предварителен.

**Техническая последовательность (логическая).**

```mermaid
sequenceDiagram
 participant A as Student
 participant B as Agent
 participant C as Core Worker
 participant D as LLM
 participant E as PostgreSQL
 participant F as Core API
 rect rgb(235,243,251)
  Note over A,F: 1. Ученик согласовывает целевой уровень
  A->>B: agree target CEFR
  B->>F: request confirmed goal update
  F->>E: persist agreed target and enqueue
 end
 rect rgb(240,248,239)
  Note over C,E: 2. Формируем необходимую программу
  C->>E: load initialized Knowledge and catalog
  C->>D: relevance and problem inference
  D-->>C: classifications
  C->>C: include required gaps, prerequisites, order, reconcile
 end
 rect rgb(251,245,235)
  Note over C,E: 3. Программа готова к доставке
  C->>E: save tasks, initial K and readiness
  C->>E: enqueue roadmap delivery
 end
```

**Проверяемый результат.** Новые задачи начинают с 0%; Known не добавляется без соответствующей проблемы; readiness не означает доставку.

**Правила основного пути и отказов.**

After occurred Trial, resolve diagnostic reference level via CR-004 and initial Knowledge Status/initial CEFR via R-002.5/R-003; explicitly agree target. Gather structured goals, atomic Knowledge Status, self-reported skills, catalog. LLM relevance/problem inference only. Core includes necessary Core base up to target, high-relevance electives, lower gaps/prerequisites, all required Unknown/Presumed Not Known/Not Known; omits Known by default while respecting explicit requests/declines. Default types for necessary unknowns, graph closure. Sort deterministic prerequisites/CEFR/relevance/tie-break; for linked problem types start basic, then use the agreed successor priority/consent/reuse rules in §5.5; preserve coverage of both necessary abilities without weakening Vocabulary prerequisites. Create/reuse Tasks with 0 new progress and snapshot plans; new unstarted K=0, no P while task current. Known outside roadmap P=0 initially. Do not count diagnostic findings again in accumulated scores. Set roadmap_generated_at atomically, enqueue summary/PDF delivery. No Problem Score threshold; all students receive plan regardless of purchase intention. Reference hours and optional calendar estimate only if intensity known. Retry idempotent; stale goal rejects generation. Target≤current (maintenance goal) and catalog content remain outside this clarification. Current-null/provenance and unavailable numeric forecast follow §§3.4/5.3/5.7; do not ask for a new null policy or substitute A1.

### CF-007 — Learning Step Selection

**Сценарий ученика.** После свободного разговора ученик возвращается к ранее начатой задаче.

**Техническая последовательность (логическая).**

```mermaid
sequenceDiagram
 participant A as Agent
 participant B as Core
 participant C as PostgreSQL
 rect rgb(235,243,251)
  Note over A,C: 1. Ученик переходит к Roadmap Practice
  A->>B: get learning step
  B->>C: read current roadmap and attempts
 end
 rect rgb(240,248,239)
  Note over A,C: 2. Выбираем доступную задачу и учебный шаг
  B->>B: filter prerequisites and choose task
  B-->>A: task, stage and action
 end
 rect rgb(251,245,235)
  Note over A,B: 3. Репетитор готовит учебное действие
  A->>A: generate exercise or conversation content
  Note over A,B: Selection alone does not start the task
 end
```

**Проверяемый результат.** Выбор не создаёт искусственный прогресс; отсутствие доступных задач не блокирует обычный разговор.

**Правила основного пути и отказов.**

At Roadmap Practice obtain a fresh Core step: explicit student choice first; then the required automatic successor under §5.5; then latest practiced unfinished Task, other started Tasks, and ordered new Tasks. Use the same prerequisite guard as generation: Grammar Knowledge Known permits the dependent Grammar Topic while Application continues; do not extend Knowledge-only to Vocabulary. Return task/current attempt/stage/action and context; Agent prepares content. An attempt may be prepared idempotently on read, but this does not start the Task. Change Action for recovery or explicit request, not random LLM choice. No task or all completed → Conversation and new-goal discussion, with no automatic CEFR inference. While roadmap is updating, pause Practice, not dialogue. Trial does not select roadmap step.

R-002.4: selecting/reading a step does not transition Identified→In Progress or deactivate K. If an attempt is prepared on read, that is not proof of actual Teaching Action. Agent must report the first action start in CF-008. Fully mastered Roadmap is not a direct CEFR trigger; only Knowledge Status changes drive deterministic CEFR.

### CF-008 — Learning Action & Stage Recovery

**Сценарий ученика.** Ученик отвечает на упражнение, достигает порога и переходит к следующему этапу или задаче применения.

**Техническая последовательность (логическая).**

```mermaid
sequenceDiagram
 participant A as Agent
 participant B as Core
 participant C as PostgreSQL
 rect rgb(235,243,251)
  Note over A,C: 1. Ученик фактически начинает целевое действие
  opt First action in current attempt
   A->>B: start concrete action with stable ID and source cutoff
   B->>C: persist In Progress and metric boundary
   B-->>A: start ACK
   A->>A: present first action after ACK
  end
 end
 rect rgb(240,248,239)
  Note over A,C: 2. Ученик выполняет действие, обновляем прогресс
  A->>B: typed outcome and operation ID
  B->>C: validate current attempt and lock
  B->>B: calculate score and transition
 end
 rect rgb(251,245,235)
  Note over A,C: 3. Переходим к следующему шагу или закрепляем освоение
  B->>C: commit result, stage, Known, CEFR and successor if applicable
  B-->>A: confirmed score and next step
 end
```

**Проверяемый результат.** Повтор Action не удваивает score; recovery сохраняет историю; автоматический переход Grammar не ждёт 80.

**Правила основного пути и отказов.**

Agent enters execution of a concrete ready Teaching Action only in Active: it sends stable teaching_action_started with task/current attempt and immutable source cutoff, waits for Core ACK, then presents the action. Core validates the execution fence and current Task under lock; saves In Progress, deactivates K and initializes the stage (numeric S=50, binary without numeric score). The start ACK is not evidence of delivery, a student answer or progress. Unknown outcome is reconciled with the same operation ID; a conflict reloads the step before presentation. After a crash following ACK, resume the same attempt without awarding progress. Action Result carries its own stable ID, accepted start identity, current stage attempt and source/evidence range; without accepted start no implicit phase transition is allowed. Core commits result, score, recovery/next step, Knowledge Status and CEFR atomically. Wrong corrected with help error, pre-attempt hint neutral, no double count. S≥85 advances; S≤15 creates recovery under §5.6. Mastered requires all stages and 100%; set Known, reset P=0 and record source boundary, recompute CEFR. The required Grammar/Vocabulary successor is returned with priority, reuse and explicit-decline/Mastered guards (§5.5). Repeated operation returns its canonical result; stale attempt requires reload. No P/K reactivation just because the voice session ended.

### CF-009 — Problem Detection & Task Lifecycle

**Сценарий ученика.** Повторяющаяся ошибка проявляется снова, Саша предлагает задачу; ученик может согласиться или отказаться.

**Техническая последовательность (логическая).**

```mermaid
sequenceDiagram
 participant A as Core Worker
 participant B as PostgreSQL
 participant C as Agent
 participant D as Student
 participant E as Core
 rect rgb(235,243,251)
  Note over A,E: 1. Уточняем состояние знаний после урока
  A->>B: update eligible P or K and apply status rules
 end
 rect rgb(240,248,239)
  Note over B,E: 2. Репетитор предлагает изменить программу при необходимости
  alt New problem candidate and renewed manifestation
   C->>E: read candidate problems
   E-->>C: eligible candidates
   C->>D: offer task
  else Explicitly agreed unstarted task confirmed unnecessary
   C->>E: read applicable exclusion decision
   C->>D: offer exclusion
  end
 end
 rect rgb(251,245,235)
  Note over B,E: 3. Сохраняем согласованное решение ученика
  D->>C: accept or decline
  C->>E: confirmed intent and operation ID
  E->>B: create, restore, exclude or persist decline
 end
```

**Проверяемый результат.** Нет дубликатов; отказ подавляет повторные предложения до инициативы ученика; прямой запрос не требует порога.

**Правила основного пути и отказов.**

After regular Observations, no current Task → update P; P≥80 (existing experimental baseline) sets Not Known and, absent decline, creates candidate. Agent next lesson proposes only if problem manifests again. Acceptance creates/reuses Task (Identified or Reopened), disable P, K=0 for unstarted attempt, normally keep practicing current until explicit switch; the immediate successor priority in §5.5 is the separately agreed exception. Decline records timestamp, suppress proposals until student's initiative. Direct request bypass threshold, map to appropriate existing Topic, if none help in dialogue without fake Topic. For Identified/unstarted Reopened, Observations update K instead of P, evaluate threshold after all lesson evidence; confirmed knowledge → Known, automatic task excluded preserving history, explicitly agreed task retained until student agrees to exclusion. After exclusion by confirmed knowledge P=0. In Progress → neither P nor K, only Action Results drive stage/progress. Restore unfinished retains appropriate state/progress; reopen Mastered resets full plan attempts and starts K=0 before actual start. Exclusion preserves history/progress, not Mastered. Wrong Problem Type exclude old and create/reuse correct without copying progress; exact automatic evidence-based correction guards TBD, not free LLM decision. CR-006 auto transition is an exception to ordinary detection, with stable uniqueness, explicit-decline precedence, preserved progress and no automatic restart of a Mastered successor (§5.5). No separate proposal entity or independent problem record beyond score identity. Source-time/revision checks prevent old observations affecting new phase. See §5.3–5.4.

### CF-010 — Learning Goal & Roadmap Update

**Сценарий ученика.** Ученик меняет цель с общего английского на профессиональную коммуникацию.

**Техническая последовательность (логическая).**

```mermaid
sequenceDiagram
 participant A as Student
 participant B as Agent
 participant C as Core
 participant D as Core Worker
 participant E as PostgreSQL
 rect rgb(235,243,251)
  Note over A,E: 1. Ученик меняет учебную цель
  A->>B: agree changed goal
  B->>C: update goal
  C->>E: save current goal and durable work
 end
 rect rgb(240,248,239)
  Note over D,E: 2. Пересобираем состав программы без сброса знаний
  D->>D: regenerate candidates and reconcile
 end
 rect rgb(251,245,235)
  Note over D,E: 3. Сохраняем актуальную Roadmap и прогресс
  D->>E: preserve progress and publish readiness
 end
```

**Проверяемый результат.** Старые задачи не пересоздаются автоматически; обычный разговор возможен, пока программа обновляется.

**Правила основного пути и отказов.**

Substantive new goal creates new current record/history; parameters update existing. Mark roadmap not ready/updating and reconcile with new desired set via CF-006. Keep relevant existing IDs/progress, protect explicitly agreed Tasks, exclude no longer necessary, restore appropriate unfinished, do not resurrect mastered automatically. Wrong-type/declined task guard TBD. While generation pending allow Conversation, suspend planned practice. Commit only if goal revision still current; no stale overwrite. Deadline/schedule changes forecast only. CEFR reassessment updates forecast, not full generation by itself. Delivery policy for revised PDF outside initial purchase TBD, don't send every minor change by default without decision.

R-002/R-003: include required Unknown/Presumed Not Known/Not Known in regenerated desired set; preserve current Knowledge Status and applicable metric phases for unchanged tasks. Never reinitialize Known from newly calculated CEFR. New unstarted tasks start K=0; restored started tasks keep existing progress. CEFR computed from full Core catalog, independent of goal selection. Current level alone is not a reason to clear lower-level gaps.

### CF-011 — Subscription Purchase

**Сценарий ученика.** После Trial, доставки программы и согласования расписания ученик оплачивает первый месяц.

**Техническая последовательность (логическая).**

```mermaid
sequenceDiagram
 participant A as Student
 participant B as Core
 participant C as Payment Provider
 participant D as PostgreSQL
 rect rgb(235,243,251)
  Note over A,B: 1. Ученик начинает оформление подписки
  A->>B: initiate purchase
  B->>B: verify purchase guards
 end
 rect rgb(240,248,239)
  Note over A,C: 2. Подтверждение платежа
  B->>C: create payment with stable identity
  C->>B: verified success
 end
 rect rgb(251,245,235)
  Note over B,D: 3. Открываем оплаченный доступ и планируем занятие
  B->>D: paid period and materialization intent
 end
```

**Проверяемый результат.** Pending или unknown не открывает доступ; повтор подтверждения не продлевает подписку второй раз; provider contract founder-owned.

**Правила основного пути и отказов.**

Gate: occurred Trial, delivered full Roadmap (summary + PDF), agreed regular schedule. No requirement complete assessment. Create payment with stable operation identity and price snapshot, prevent repeated initial purchase while active; verify provider confirmation. Pending/unknown no access. On confirmed success transaction activate paid period from payment time, store anchor, enqueue nearest regular materialization; retry same payment returns same result. Provider-specific integration/testing founder. Send confirmed facts only. No lesson consumption counters.

### CF-012 — Subscription Renewal & Expiration

**Сценарий ученика.** Подписка заканчивается, оплата проходит либо отклоняется; прогресс ученика сохраняется.

**Техническая последовательность (логическая).**

```mermaid
sequenceDiagram
 participant A as Core Worker
 participant B as Billing
 participant C as Payment Provider
 participant D as PostgreSQL
 rect rgb(235,243,251)
  Note over A,D: 1. Подходит конец оплаченного периода
  A->>B: renewal at period end
  B->>D: reserve one renewal identity
 end
 rect rgb(240,248,239)
  Note over B,C: 2. Пытаемся продлить подписку
  B->>C: renewal attempt
  C-->>B: success, failure or unknown
 end
 rect rgb(251,245,235)
  Note over B,D: 3. Подтверждаем новый период или отсутствие доступа
  B->>D: apply verified outcome or reconcile
 end
```

**Проверяемый результат.** Нет повторной автоматической charge после отказа; unknown сверяется по той же операции; начатый урок может закончиться.

**Правила основного пути и отказов.**

At period_end auto-renew; same renewal identity across technical retries, prevent simultaneous manual charge. Failed payment → no automatic retry charge, manual renewal option. Unknown result reconcile same payment. Paid end exclusive, no grace, existing started lesson may finish, new regular join denied. Retain schedule/progress. After gap payment starts new month from payment time; no retro lesson generation. Anchor clamp calendar months, timezone exact TBD. Provider disputes/refunds/chargebacks founder; no invented entitlement policy.

### CF-013 — Telegram Message Processing

**Сценарий ученика.** Ученик присылает несколько сообщений во время активного звонка, после звонка получает один последовательный ответ.

**Техническая последовательность (логическая).**

```mermaid
sequenceDiagram
 participant A as Telegram
 participant B as Core API
 participant C as PostgreSQL
 participant D as Core Worker
 participant E as Agent
 rect rgb(235,243,251)
  Note over A,C: 1. Ученик отправляет сообщения, сохраняем их
  A->>B: incoming updates
  B->>C: persist before ack
 end
 rect rgb(240,248,239)
  Note over C,E: 2. После окончания активного разговора обрабатываем пакет
  D->>E: check execution availability
  E-->>D: voice released
  D->>C: freeze accumulated batch
  D->>E: text turn with stable request ID
  E-->>D: persisted response
 end
 rect rgb(251,245,235)
  Note over C,E: 3. Ответ готов к надёжной доставке
  D->>C: persist delivery work
 end
```

**Проверяемый результат.** Сообщения не теряются; во время voice нет ответа; оценку урока ждать не нужно.

**Правила основного пути и отказов.**

Webhook prod/long polling local → durable update before ACK → debounce per student → frozen batch stable request_id → Worker calls Agent (sync HTTP) → persist generated response and deliveries → dispatch. Active text/voice accumulates new messages; next turn combines them, no cancelling current. Voice active/recovering silent; Agent admission gate authoritative, resume after actual release, not after assessment. Timeout retries same request_id, no regenerated confirmed response. Final failure safe stop then service notification, continue without false success. Next turn may start before delivery accepted; Agent uses confirmed profile/goal/booking facts to avoid repeated actions and applies final delivery ack only to its bound workflow/message (§7.2; SP-01 §5.3–5.4). Exact batch limits/windows/turn deadlines TBD.

### CF-014 — Notification & Message Delivery

**Сценарий ученика.** Ученик получает напоминание и готовую программу, даже если Telegram временно недоступен.

**Техническая последовательность (логическая).**

```mermaid
sequenceDiagram
 participant A as Core Worker
 participant B as PostgreSQL
 participant C as Telegram
 participant D as Agent
 rect rgb(235,243,251)
  Note over A,B: 1. Наступает время уведомления или доставки программы
  A->>B: claim delivery and revalidate source
 end
 rect rgb(240,248,239)
  Note over A,C: 2. Отправляем сохранённое сообщение или PDF
  A->>C: send stored payload
  C-->>A: accepted / failed / unknown
 end
 rect rgb(251,245,235)
  Note over A,D: 3. Фиксируем результат и сохраняем непрерывность общения
  A->>B: persist outcome
  A->>D: delivery ack or relevant service message
 end
```

**Проверяемый результат.** Повтор использует сохранённый текст/PDF; старая запись не отправляет напоминание; покупка ждёт принятия полной группы roadmap.

**Правила основного пути и отказов.**

On lesson create schedule −24h/−5m reminders, skip elapsed; reschedule/cancel invalidates old by revision; dispatch revalidate status/time/entitlement. Core deterministic templates, Agent dialog payload durable; one in-flight per chat, relative dialog order preserved, urgent reminders may overtake. Telegram acceptance != read; receipt to Agent; text MVP (TG-06) sends once and records unknown without automatic resend. Outside this scope D1 retries the same payload with a bound and a risk of duplicates. Roadmap summary + full deterministic PDF, stable artifact, grouped accepted delivery prerequisite purchase. Persist relevant delivered service message into Agent history without LLM. Failure doesn't roll back business fact; retry independent. Notification/receipt IDs stable, no regenerated responses. Exact storage/retry/group semantics TBD.

### CF-015 — Student Data Deletion

**Сценарий ученика.** Ученик подтверждает удаление аккаунта, затем после завершения может зарегистрироваться заново.

**Техническая последовательность (логическая).**

```mermaid
sequenceDiagram
 participant A as Student
 participant B as Core
 participant C as Agent
 participant D as PostgreSQL
 participant E as External storage
 rect rgb(235,243,251)
  Note over A,D: 1. Ученик подтверждает удаление аккаунта
  A->>B: deterministic confirmation
  B->>D: set deletion fence
 end
 rect rgb(240,248,239)
  Note over B,E: 2. Останавливаем исполнения и удаляем данные
  B->>C: durable stop and purge request
  C->>E: drain and purge owned data
  C-->>B: verified completion
  B->>D: purge owned data under retention policy
  Note over B,E: Include verified telemetry and external deletion policy
 end
 rect rgb(251,245,235)
  Note over A,B: 3. Сообщаем фактический результат удаления
  B-->>A: accurate completion notice
 end
```

**Проверяемый результат.** Старые jobs не воскрешают данные; финансовое удержание и backup policy отдельно; новая регистрация получает новый ID.

**Правила основного пути и отказов.**

Explicit deterministic confirmation buttons; LLM suggestion alone not authorization. Set deletion fence and stop access/renewal, reject new mutations/admission, durable coordinated stop of text/voice, cancel/drain jobs, reconcile in-flight payment without reactivation. Agent purges own history, workflow, memory/embeddings, Core purges own student data and Roadmap PDFs. Drain/fence Mem0 and external writes before purge; stale worker cannot resurrect data; restore backup must respect deletion tombstone/ledger outside restored data. Retain minimal necessary financial records only as separately defined; no automatic refund. Final notification using minimally retained address until delivery; exact deletion/final delivery fence and retention TBD. Do not claim external provider/backup copies immediately erased. After completion `/start` creates new Student ID and allows new free Trial. No new student during old deletion, no auto creation by stale messages/jobs. Verify non-resurrection under races and restart (mandatory SPIKE).

R-006: deletion/retention scope must include OpenObserve logs/traces, Langfuse generations and permitted payloads and relevant pending exporters/derived reports, as far as policy and verified mechanisms apply. Ordinary 14-day TTL is not proof of immediate account deletion. Fence/drain and actual access/purge capabilities need verification before production payload capture; no new event store. Maintain truthful user notice and approved retention exceptions.

<a id="section-10"></a>
## 10. API & Cross-Service Compatibility

OpenAPI in Git; typed requests/results, versioning, UTC timestamps, request/operation IDs, s2s authentication and scoped ownership. Exact route prefixes, HTTP mapping and generated wire schemas are implementation work; the semantic protocols below are binding. Repeated mutation returns a canonical committed result; the same operation ID with different business payload conflicts. Runtime execution authorization is a separate trusted envelope (§10.3), not part of the business-payload fingerprint. No network calls inside DB transactions and no cyclical Core→Agent→Core waiting locks. Public Mini App calls and internal Agent calls have distinct authentication boundaries.

| Direction | Logical operation | Input → output / invariant |
|---|---|---|
| Agent→Core | get_student_context | student_id → computed profile/goal/status/CEFR/roadmap/schedule/access/candidates |
| Agent→Core | update_student / update_goal | typed fields, student_id, operation_id → confirmed value/revision |
| Agent→Core | schedule_trial | starts_at + timezone/duration, student_id, operation_id → confirmed Lesson; no slot_id |
| Agent→Core | reschedule/cancel_lesson | lesson_id, time or reason, operation_id → confirmed state |
| Agent→Core | set_regular_schedule | student_id, recurrence, operation_id → confirmed schedule and nearest eligible lesson if any |
| Agent→Core | get_lesson_context | lesson_id → ownership/type/timing/goal/permissions/learning context |
| Agent→Core | get_learning_step | lesson/student, optional explicit request → typed current Task/stage/action or no step |
| Agent→Core | teaching_action_started | operation_id, lesson_id, conversation_id, task_id, task_attempt_no, stage_attempt_id, source_after_sequence_no + runtime fence → durable entry into the concrete action, In Progress/K off and ACK before presentation (§10.4) |
| Agent→Core | record_action_result | operation_id, lesson_id, task/current attempt, stage_attempt_id, accepted start_operation_id, outcome, source/evidence range + runtime fence → confirmed score/transition/next step |
| Agent→Core | accept/decline_problem, request_task | student/lesson/topic/problem, operation_id, explicit intent → confirmed lifecycle/result |
| Agent→Core | agree/decline_task_exclusion (logical) | student/task/operation ID + explicit intent → confirmed state; relevant for explicitly agreed unstarted Task with Known; exact operation and proposal state TBD |
| Agent→Core | lesson_started | operation_id, lesson/session/conversation, connection_epoch + runtime fence → Core started_at committed once after the current barrier, ACK before timer/greeting |
| Agent→Core | register/renew/release_execution_fence | trusted student/execution identity, monotonic execution_epoch, confirmed claim lease boundary, stable operation ID → canonical fence acknowledgement (§10.3) |
| Agent→Core | lesson_results | immutable result envelope with end_stage/required_stages_completed/farewell_delivered → durable acceptance; authenticated background delivery, not an active runtime mutation (§10.1) |
| Agent→Core | get_operation_result | scope+operation_id → prior canonical result or unknown/not found per contract |
| Core→Agent | text_turn | request_id, student_id, ordered frozen message batch → turn ID, ordered responses, status |
| Core→Agent | delivery_ack / service_message | stable message/delivery ID, outcome, external ID, content where relevant → idempotent receipt/history event |
| Core→Agent | prepare_voice_session | request_id, student/lesson/type and current connection binding → reservation/session/conversation/workflow/room; ready/start control bound to voice_session_id + connection_epoch |
| Core→Agent | end_voice_session | operation_id, session_id, reason → durable stop intent ack |
| Core→Agent | get_voice_session | session ID scoped → technical readiness/status/termination |
| Core→Agent | get_conversation_history | conversation ID + immutable cutoff/range + pagination → committed transcript with stable message IDs/sequence, source occurred_at, roles, workflow stage and available interruption/playout/STT facts; missing facts stay unknown (§10.4) |
| Core→Agent | delete_student_data | stable deletion operation, student_id → durable ack then verified completion; exact protocol TBD |

**Analytical boundaries:** RunObservations and RunInitialAssessment are separate typed functions (§5.2), not mutation APIs for a model. Core loads trusted source facts and applies validated results. Student Context separates diagnostic reference, nullable Current CEFR and provenance. Selection is not start; start/result/phase semantics are fixed in §10.4. W3C tracing uses trusted headers (§13.3), not a new business JSON field for every trace.

### 10.0. Public Mini App contracts

| Операция | Обязательная семантика |
|---|---|
| `GET /lessons/{id}` | Read-only Unified Snapshot: Lesson facts, availability `can_join/can_resume`, current voice_session_id/connection_epoch/readiness, Timer Snapshot, completion, revision/server_time and pending `stop_intent {id, accepted_at}` |
| `POST /lessons/{id}/join` | Explicit `intent: join / resume`, current admission checks; token/session/connection_epoch and fresh Snapshot; not a business start |
| `POST /lessons/{id}/ready` | `{voice_session_id, connection_epoch, ready: bool}` for the current connection; one stale/duplicate loss event cannot repeatedly advance epoch; HTTP success alone does not mean started |
| `POST /lessons/{id}/end` | Authorized lesson-scoped durable intent; canonical intent persisted before `202`; block Join/Resume/Ready/start and finish independently of browser; session ref is diagnostic |

Telegram initData is checked on every public request; client student IDs, trace IDs or execution rights are not trusted. End freshness policy must preserve the ability to finish an already started lesson. Exact TTL/skew/header/error wire forms remain implementation/security verification within the approved contract. Repeated End and a new client after reload reconcile with canonical Stop Intent/current Snapshot instead of creating parallel stopping operations. Terminal Lesson never reactivates. Timer Snapshot projects Agent elapsed/running/as_of with freshness binding; Core does not run a second teaching timer. Frontend telemetry ingress remains a separate technical boundary under SP-03, not a fifth lesson operation.

### 10.1. Lesson Finalization Contract (P0-003)

Agent предоставляет immutable LessonResults: `result_id`, `lesson_id`, `student_id`, `conversation_id`, reference на техническую session, `workflow_status`, `termination_reason`, `duration_seconds`, `completed_stages`, `transcript_to_sequence_no`, `transcript_complete`, а также `end_stage`, `required_stages_completed`, `farewell_delivered`. Последние поля — факты runtime/workflow, не вывод LLM. `end_stage` обозначает логическую фазу завершения: `farewell` относится и к прощанию внутри Regular `wrap-up`, а не требует отдельного Workflow Stage Farewell. Исходный Workflow Stage сохраняется в истории. `required_stages_completed` означает выполнение обязательных этапов **до прощания**, а не завершение всех stages вместе с проигранным farewell или всего Regular Wrap-up; `farewell_delivered` отдельно подтверждает фактическую доставку прощания. Новые workflow stages, UI или дополнительные поля для этого не вводятся. Core `started_at` остаётся единственной истиной о бизнес-начале; final payload не может задним числом создать start, проигравший race с End. `wants_regular_lessons` не обязателен и не управляет Roadmap.

**Durable End:** под lock Lesson Core сохраняет canonical `stop_intent {id, accepted_at}` и надёжную работу остановки текущего исполнения до public 202. После этого запрещены новые Join/Resume/Ready и первый start. End авторизован по Lesson; старый session ref не ослабляет намерение завершить этот урок. Повтор возвращает canonical intent/актуальный исход. Pending intent виден в Snapshot после reload; ещё не завершённый Lesson не получает нового бизнес-статуса Ending.

| Подтверждённые факты | Бизнес-исход Core |
|---|---|
| Explicit End принят до Core started_at | Cancelled; Trial не использован |
| Startup технически завершился неуспешно до started_at | Interrupted; Trial не использован |
| Урок начался; user End до необходимых этапов или вне завершающего farewell | Ended Early |
| Урок начался; user End во farewell после обязательных этапов | Completed; дослушанное farewell не обязательно для этой явной ветки |
| Нормальное intended завершение, обязательные этапы выполнены и farewell фактически доставлено | Completed |
| Terminal provider/worker/reconnect failure после начала | Interrupted |
| Принудительный hard time cap без необходимых условий intended finish | Interrupted, не добровольное Ended Early |

Обычное истечение Lesson Timer инициирует wrap-up на safe boundary; `lesson_time_limit` само по себе не означает Completed. Точное значение hard cap/grace подтверждается существующими spikes. Core сериализует start и Stop Intent под одним Lesson lock: если start commit был первым, End относится к начатому уроку; если intent был первым, late start отклоняется. Terminal outcome не переписывается поздним callback; противоречащий snapshot/result не переоткрывает урок и диагностируется.

Agent прекращает media/execution, flushes committed history и в своей локальной транзакции сохраняет terminal Conversation/workflow, immutable cutoff и три независимых job: extract_personal_memory, generate_conversation_summary, deliver_lesson_results. Recoverable disconnect не запускает terminal jobs. Admission освобождается после фактической остановки и отзыва runtime fence, не после assessment. Final-result delivery выполняется background job с обычной s2s auth, scoped immutable result identity и идемпотентностью; **действующий runtime fence уже завершённого worker для этой доставки не требуется**. Это не разрешение выполнять новые пользовательские mutations от stale runtime.

Core принимает результат надёжно один раз, проверяет lesson/conversation/source binding и классификацию, сохраняет terminal outcome и ставит анализ/материализацию независимо. Анализ не задерживает release, следующую Telegram-реплику или следующий Lesson. Trial запускает только Initial Assessment, Regular — только Observations. Неполная история явно помечается, источник остаётся immutable; нет Agent-generated authoritative assessment и отдельного record_observation пути.

```mermaid
sequenceDiagram
 participant M as Mini App
 participant C as Core
 participant A as Agent
 participant D as Agent DB
 participant W as Core Worker
 M->>C: End with Lesson identity
 C->>C: persist Stop Intent and block new start
 C-->>M: 202 Accepted
 C->>A: durable stop current execution
 A->>D: terminal facts, immutable cutoff and jobs
 A->>C: release runtime fence after execution stops
 A->>C: background delivery of immutable LessonResults
 C->>C: classify and persist outcome with durable follow-up
 C-->>A: durable result acknowledgement
 W->>A: fetch immutable transcript range
 W->>W: Initial Assessment or Observations
```

### 10.2. SP-01 change register

| SP-01 area | Compatibility update required |
|---|---|
| §5.4 Trial workflow | CR-003 five stages, 20/15, roadmap irrespective purchase, no mandatory schedule discussion or repeated Trial due insufficiency |
| EF-001 text | ordered batch input, frozen request identity, silence while voice, next turn may precede delivery ack; guard confirmed onboarding facts |
| EF-002 booking | no slot catalog/slot_id; typed free Trial start, fixed recurring Regular only |
| EF-003 initialization | Media First; current session + Core connection_epoch, Client/Agent Ready, barrier → lesson_started → Core started_at/ACK before timers/greeting; recovery re-arms without new start |
| EF-004 tools | Concrete Teaching Action start before presentation with Core ACK/source cutoff; accepted start required by Action Result; runtime execution fence on mutations; Core owns progress/CEFR |
| EF-005 finalization | Lesson-scoped durable Stop Intent/202/Snapshot; pre-start End Cancelled, startup failure Interrupted; Core start truth, runtime end_stage/required_stages_completed/farewell_delivered, independent final result delivery after fence release |
| EF-006 continuity | after voice release, pending assessment/roadmap visible, no wait; updated Student Context |
| §12.2 API | remove/replace get_available_slots and record_observation, update typed contracts/operation keys |
| §8/11 deletion | coordinated stop/purge, Mem0 fencing, provider/backup policy |
| §13 testing | align with R-005 hybrid Judge + deterministic validation, component/system evaluations, shared harness, reports with IDs; verify new business contracts, cross-channel races, early Trial, regular practice recovery |
| §2/6/10–13 Observability | R-006 common OTel/OpenObserve/Langfuse, structured JSON stdout, trace propagation and job links, protected payloads, retention/access, AGENTS.md diagnostics; deferred observability tasks per INFRA-Q06 B |

Do not rewrite SP-01 SDK, memory or runtime decisions not affected by these changes. SP-01 §11.1 admission, §11.2 idempotency, §10.5 finalization and ADR-010 harness remain binding unless explicitly revised.

### 10.3. Runtime Execution Fence — получатель Core проверяет право исполнителя

Agent сохраняет владение admission/claim/lease и фактической остановкой media. Core хранит на существующем Student только технический tuple `{execution_id, execution_epoch, lease_expires_at}` для проверки входящих runtime mutations. `execution_id` ссылается на существующий Text Turn/Voice Session, `execution_epoch` монотонно растёт в student scope при смене поколения claim под действующим Agent gate. Ни отдельного сервиса полномочий, ни таблицы gate, ни новой business state machine не добавляется.

1. **Register.** До первых Core effects Agent регистрирует trusted execution tuple со стабильным operation ID. Core под Student row lock принимает более высокий epoch и возвращает ACK. Старое поколение после этого не может выполнить новый effect. Agent не допускает новый runtime к mutations до ACK и по-прежнему обязан фактически остановить прежнее media до параллельного запуска.
2. **Renew.** Продление того же execution/epoch допустимо только пока зарегистрированный Core deadline ещё не истёк и в пределах подтверждённой границы соответствующего Agent claim. Произвольное время модели или клиента не даёт прав. Late renewal не оживляет истёкший/отозванный epoch; восстановление права требует нового поколения existing claim.
3. **Release.** После остановки Agent отзывает тот же tuple, делая lease_expires_at истёкшим; high-watermark epoch сохраняется. Release большего уже выделенного epoch тоже продвигает high-watermark в отозванном виде: запоздалый register не должен оживить остановленный claim. Release старого epoch не отзывает новое исполнение. Повторы идемпотентны.
4. **Mutation.** Каждый новый Agent runtime write несёт trusted execution tuple вне аргументов LLM. Core после получения Student lock проверяет актуальную identity/epoch и deadline по текущему времени Core, затем под тем же транзакционным порядком валидирует предметное состояние и фиксирует effect/idempotency result. Внешних HTTP-ожиданий внутри этой транзакции нет. Недоступная/истёкшая/несовпадающая авторизация не превращается в разрешение записи.
5. **Known outcome.** Повтор уже committed операции с тем же business payload возвращает прежний canonical result без нового effect, даже если исходный runtime lease уже закончился. Execution authorization envelope не входит в fingerprint business payload; текущий законный владелец может сверить/повторить ту же операцию после recovery. Первый ещё не совершённый effect всегда требует актуального fence. Изменённый business payload под тем же operation ID — conflict.

Register/renew/release выполняются существующими API/runtime/recovery paths; потерянный ответ сверяется по тому же ключу. Истечение lease защищает Core даже до появления нового epoch. Core не выдаёт и не продлевает права за подтверждённую границу Agent claim. Clock skew, консервативное отображение deadline, duration/heartbeat cadence и lease overlap проверяются существующими ARCH-SPIKE-003/CORE-SPIKE-004; это технические параметры реализации, не новые продуктовые gates.

`connection_epoch` Lesson защищает readiness текущего подключения, а `execution_epoch` — серверного worker. Их нельзя использовать взаимозаменяемо. `lesson_started` и синхронные tools проверяют оба применимых scope. Idempotent LessonResults, delivery receipts и другие отдельные durable source-bound jobs авторизуются своим сервисным/предметным контрактом, а не требуют вечного активного lease прежнего runtime.

### 10.4. Teaching Action Start и источник границ фаз

**Минимальный Start Request:** `operation_id`, `lesson_id`, `conversation_id`, `task_id`, `task_attempt_no`, `stage_attempt_id`, `source_after_sequence_no`; отдельно trusted runtime fence. Последнее поле — stable cutoff committed history непосредственно перед первым действием текущей попытки, а не вычисленное LLM время. Agent сохраняет operation ID и payload до вызова, как для других Core mutations.

**Порядок:** get_learning_step → подготовить конкретное действие → в Active войти в его исполнение через Start → дождаться Core ACK → немедленно предъявить первое действие. Подготовка контента/selection/read не запускают Task; нельзя заранее отправлять Start из очереди, Connecting или неактивного урока. Это точка атомарного входа в исполнение готового Action, а не измерение DSP first-audio.

Core под lock проверяет execution fence, активный Lesson с текущей readiness без Stop Intent, текущую Task/attempt, отсутствие exclusion/conflict и валидность source binding. В одной транзакции сохраняет принятый start, `first_action_started_at`, source cutoff, In Progress/K off и начальный stage (numeric S=50, binary без score), canonical outcome. До ACK Agent не предъявляет действие. ACK не отменяет пришедший End или потерю readiness: runtime предъявляет действие только пока остаётся Active. Если Knowledge Confirmation успела исключить Task первой, Start конфликтует и Agent перечитывает step; если Start принят первым, анализ видит In Progress и не начисляет K. Unknown outcome → lookup/retry того же operation ID, без нового старта и предъявления неподтверждённого действия.

ACK не является доказательством delivery, ответа ученика или прогресса. При crash после ACK попытка остаётся начатой с нулевым новым прогрессом; обычное resume продолжает её, не начисляет успех и не создаёт новую попытку. Следующие действия этой попытки используют тот же accepted start; не нужен новый phase-start на каждую реплику.

Action Result имеет собственный stable operation ID, task/current attempt, current stage attempt, ссылку на accepted `start_operation_id` и фактические evidence IDs/`source_to_sequence_no`. Core не применяет новый результат без принятого Start; после recovery подтверждённый старый исход сверяется идемпотентно. Завершение Mastered сохраняет boundary по фактическому source range результата; старые реплики не становятся evidence новой P-фазы.

**History/source contract:** Agent экспортирует committed сообщения с message_id, conversation_id, sequence_no с монотонным порядком в рамках Conversation, role, workflow stage, исходным `occurred_at` и фактически доступными interruption/playout/STT признаками. Перезапуск Voice Session не сбрасывает порядок Conversation; gapless-нумерация не требуется. Source time не равен моменту прихода callback/анализа и не равен паузируемому учебному таймеру. Пары tool call/result и ссылки Action Result сохраняют происхождение; технически недоступный признак остаётся unknown.

Core проверяет источник до начисления P/K: актуальная Task phase и её границы, тот же accepted attempt, immutable cutoff, порядок внутри Conversation и хронология Lesson. Источник старого анализа и момент фактического изменения фазы хранятся раздельно в существующих records; поздний анализ не может назначить свою delivery time временем реплики или перенести старый источник через reopen/exclude/Mastered. Недоказуемая принадлежность evidence к фазе приводит к пропуску с причиной, а не к начислению в текущую фазу по умолчанию. Physical metadata fields, SDK extraction и clock mapping проверяются CORE-SPIKE-004/ARCH-SPIKE-003; новая накопительная метрика, таблица или второй history pipeline не вводятся.

<a id="section-11"></a>
## 11. Reliability, Security & Deletion

### 11.1. Что означает надёжность для продукта

Надёжность — не отсутствие ошибок сети. Это сохранение бизнес-инвариантов даже при повторном выполнении. Например, Agent запросил запись, Core её сохранил, но HTTP-ответ потерялся. Повтор с новым ID может создать второй урок. Повтор с тем же ID должен вернуть прежний подтверждённый результат.

```mermaid
sequenceDiagram
 participant A as Agent
 participant C as Core
 participant D as PostgreSQL
 A->>C: mutation with operation ID
 C->>D: atomic business change and operation result
 C--xA: response lost
 A->>C: retry same operation and payload
 C->>D: read saved outcome
 C-->>A: original confirmed result
```

### 11.2. Durable jobs и конкуренция

```mermaid
stateDiagram-v2
 [*] --> Pending: durable enqueue
 Pending --> Running: claim
 Running --> Completed: valid owner and success
 Running --> Pending: retry or recovery
 Running --> Failed: permanent or exhausted
 Completed --> [*]
 Failed --> [*]
```

Lease — временное право исполнителя на работу; fencing — проверка того, что именно этот исполнитель всё ещё имеет право завершить операцию. Нельзя держать SQL-транзакцию на весь LLM-запрос или голосовой урок. Вместо этого фиксируем исходные факты, выполняем внешнюю работу и перед commit проверяем актуальность.

### 11.3. Анализ и обучение могут пересекаться

```mermaid
sequenceDiagram
 participant W as Analysis Worker
 participant A as Agent
 participant C as Core
 W->>A: fetch transcript of lesson N
 A->>C: next lesson action result
 C->>C: commit newer progress
 W->>W: extract evidence from N
 W->>C: apply validated analysis
 C->>C: revalidate affected facts, preserve newer progress
```

Хронологическое применение Observations одного ученика не требует остановить новые уроки. После загрузки Task/attempt под lock Core применяет MT-Q04 и общий source contract §10.4: accepted Start выключает K до предъявления упражнения; In Progress не получает P/K; после Mastered/exclude/reopen старые реплики не начисляются в новую фазу. Сравниваются source sequence/range, факты переходов и доверенная хронология, не время доставки анализа. Неподтверждённая принадлежность фазе означает skip с причиной. Stage Score не пересчитывается задним числом, Trial initialization не повторяется поверх нового прогресса. Это детализация существующей надёжности, не новый образовательный показатель.

### 11.4. Обработка отказов и защита данных

Core uses durable queue for all required async tasks, no cron scanning as primary flow for lesson analysis/materialization, no event bus. At-least-once execution, exactly-once logical effects via stable keys and transactions, no guarantee exactly-once external delivery. Queue state and business state separate. Jobs use dedup keys derived from source identity/revision, bounded retries, distinguish permanent/validation vs transient/unknown; terminal failure diagnostics and operator recovery, never silently mark successful. River selection after spike; retry/deadline values TBD. Worker claim/lease/fencing; do not hold lock through HTTP/LLM; stale owner cannot apply mutation. Agent gate protects one AI execution; Core validates its registered execution fence under the same row-lock order as runtime business writes (§10.3). Core locks also protect independent background business writes. PostgreSQL row locks/constraints for contested state, revalidate revisions/eligibility immediately before commit. No cross-service SQL transaction. Outbox semantics via durable same-transaction enqueue (exact River integration TBD).

| Failure | Required behavior |
|---|---|
| Core mutation committed, reply lost | retry same operation_id, canonical result |
| Agent turn reply lost | same request_id, same response if committed; safe stop if unrecoverable |
| voice startup failed | Interrupted before Core started_at; explicit user End before start is Cancelled; both preserve Trial eligibility |
| voice recoverable disconnect | invalidate current connection readiness once, pause generation/timer, re-arm barrier for the same Lesson without new start/greeting |
| finalization job duplicate | same result_id/cutoff, one accepted Core application |
| LLM invalid schema/IDs | reject, retry bounded, no partial score mutation |
| lesson N analysis delayed | N+1 may start, apply analyses chronologically or skip terminal failed N; no stale replay |
| sync progress during analysis | revalidate only affected facts; do not undo newer stage progress, update inactive K/P or add evidence from previous metric phase |
| schedule/renewal jobs race | one nearest occurrence, one pending renewal per period |
| delivery timeout | Text MVP (TG-06) records unknown without resend. Otherwise D1 retries the same payload with possible duplicates |
| deletion during jobs | fence, stop/drain, no stale write or reactivation |

Security: private internal network, service authentication/least-privilege DB roles, secrets env/config secret store, TLS/transport requirements TBD deployment, verified Telegram initData/webhooks/payment callbacks, user ownership authorization, room tokens scoped to lesson/participant, no trusting model-supplied authorization or client IDs. Log redaction, minimize transcript exposure, trace access control, no raw secrets. Deletion covers Core/Agent/PDF/Mem0 and approved OpenObserve/Langfuse telemetry handling (§13.9); backup and provider retention/financial exceptions explicitly TBD; non-resurrection test before production. No claim data fully deleted until applicable verified steps; final user-facing notification policy must accurately reflect remaining retention.

<a id="section-12"></a>
## 12. Implementation Architecture

### Как перевести логические компоненты в Go-код

API handler занимается транспортом: извлекает доверенную identity, валидирует форму запроса и передаёт типизированное действие в use case. Use case управляет транзакцией и вызывает правила домена. Правило вычисления Score должно быть проверяемым без HTTP, PostgreSQL и LLM. Adapter выполняет конкретную интеграцию. Это границы ответственности, а не требование создавать четыре интерфейса для каждого простого метода.

```mermaid
flowchart LR
 H[HTTP handler or queue handler] --> U[Use case]
 U --> R[Domain rules / pure calculation]
 U --> Q[sqlc queries / transaction]
 Q --> P[(PostgreSQL)]
 U --> A[Typed Agent client]
 U --> L[Thin LLM client]
```

### CORE-ADR-101. Границы модулей и входы Core

У Agent общий приватный HTTPS-вход с проверкой Bearer. Health доступен отдельно без токена Agent. Без настроек HTTPS запускается только health, при неполной конфигурации запуск прерывается.

Для текстового пилота [TG-06](https://app.notion.com/p/433045c3d57681caad8af31eca1069e6) оба сервиса передают исходный X-Correlation-ID, проверяют принадлежность данных независимо от сервисного токена и не логируют секреты и тела сообщений. Модель не задаёт идентификаторы доступа. Ключи запросов и операций уникальны в пределах инициатора и вида операции. Если request_id недоступен, получатель назначает технический ID попытки для ошибки. Вызовы требуют конечного тайм-аута. Значения тайм-аутов, лимитов размера и частоты согласуются до настройки соответствующего сервиса.

TG-08 определяет транспорт Telegram. Для webhook нужен отдельный маршрут со своей проверкой подлинности. Для `/start` регистрация получает независимо проверенный идентификатор отправителя.

До утверждения Goal Map категория `fixture-category` используется только в тестах. TG-13 добавляет `updateGoal` и `getOperationResult` в ту же группу Agent, что и `getStudentContext`. Цель и результат операции сохраняются атомарно по [контракту Core](../core/api/openapi/text-v1.yaml). Вызовы внешних сервисов внутри транзакции запрещены.

### Выбранные технологии и организация кода

MUST Go idiomatic modular monolith, pgx + sqlc + Goose, Chi + oapi-codegen, River contingent on spike, thin LLM Client, API/Worker same source, slog + OpenTelemetry + OpenObserve + Langfuse (R-006). Prompts/versioned catalogs in Git; typed LLM structured output and schema validation; no generic AI orchestration framework in Core. OpenRouter was proposed, exact provider/config TBD. Python Agent stack remains SP-01, TypeScript Mini App. Local compose PostgreSQL+pgvector and LiveKit from SP-01 F01; Core configuration/migrations/health/readiness integrate; target deployment unified Docker Compose including observability; separate implementation tasks after main functionality (INFRA-Q06 B), exact sizing/config TBD.

Future modules include lessons, learning (catalog, analysis, roadmap, execution), billing, Telegram and notifications. Keep queue, LLM and observability infrastructure shared.

Avoid artificial abstraction layers and package cycles; domain rules testable without network; use cases orchestrate tx, adapters isolate external calls. Generated sqlc and API types not domain authority; stable contracts checked in CI. No universal repository or dependency injection framework required. Deployment one API process and Worker process scalable independently, same codebase/config version; migrations before serving, graceful drain, health checks distinguish dependencies; scaling must preserve concurrency invariants. Suggested sequencing: infrastructure/catalog/model → student/lesson/telegram reliable paths → Agent contracts → learning execution/analysis/roadmap → delivery and scheduling → founder payment integration → end-to-end harness; exact implementation backlog separate, not created here. Dedicated Unified Observability integration/verification tasks follow main implementation per INFRA-Q06 B; security/payload policy verified before enabling production capture. R-005 test/evaluation requirements remain part of functional work.

<a id="section-13"></a>
## 13. Observability, Testing & Spikes

**Решения:** CORE-ADR-098–100, R-005, R-006.1–006.7; SP-01 v2.1 §13, ADR-010. Раздел описывает итоговый общий стандарт для Core и Agent Service. SP-01 будет приведён в соответствие отдельной редакцией; в рамках SP-02 его файл не изменяется. Observability (наблюдаемость кода и исполнения) не следует путать с Observations (педагогический анализ регулярного урока).

### 13.1. Зачем нужна единая наблюдаемость

Представьте, что Саша неожиданно вернулся к ранее завершённой теме. Причина может быть в классификации LLM, применении старого анализа, выборе Task или ошибке сохранения Action Result. Финальная реплика не объясняет, что произошло. Нужно связать входные данные, решение и подтверждённую запись. Разработчик или coding-агент должен найти причину по существующим данным, без необходимости сначала добавить временные print/log statements и заново провести урок.

```mermaid
flowchart LR
 I[Lesson / text / job] --> C[Context and source revision]
 C --> L[LLM evidence or typed action]
 L --> V[Validation and business rule]
 V --> D[Database commit]
 D --> R[Response / delivery]
 I -. correlation IDs .-> O[OpenTelemetry / logs]
 L -. model and prompt .-> F[Langfuse]
 D -. outcome .-> O
 R -. delivery status .-> O
```

Trace связывает операции одного логического исполнения; Span описывает отдельный шаг. Logs фиксируют значимые события и причины решений, Metrics показывают агрегированное состояние системы. Langfuse специализирован на LLM-вызовах. PostgreSQL хранит авторитетное бизнес-состояние. По trace coding-агент должен найти исходное свидетельство, версию prompt, Task и результат commit, не опираясь на догадки. Telemetry может быть утрачена по согласованной best-effort policy, поэтому это цель диагностируемости, а не гарантия наличия каждого события. Отсутствие лога не доказывает, что действие не произошло.

| Источник | На какой вопрос отвечает |
|---|---|
| PostgreSQL / domain history | Что реально зафиксировано в продукте? |
| OpenObserve Logs | Что произошло и почему? |
| OpenObserve Traces | Как, где и сколько времени выполнялась операция? |
| OpenObserve Metrics | Как ведёт себя система в целом? |
| Langfuse | Какие инструкции, данные и ответ были у LLM, какова стоимость/latency? |
| Test/Evaluation Reports | Соответствует ли исполнение проверяемому контракту и ожидаемому поведению? |

### 13.2. Unified Observability Stack (R-006.1)

Выбранный стек: стандартные `slog` (Go) и `logging` (Python) для структурированных JSON-логов; OpenTelemetry SDK в обеих кодовых базах; один OpenTelemetry Collector для сбора/маршрутизации; OpenObserve как общий backend logs/traces/metrics; Langfuse для LLM telemetry и визуализации Evaluations. Не создавать собственный logging/tracing/LLM observability/diagnostics framework, MCP server или telemetry service. Использовать стандартные инструменты, минимальные adapters/configuration и готовые HTTP API/CLI.

```mermaid
flowchart TD
 subgraph Core[Core Go]
  C[API and Worker] --> CL[slog JSON]
  C --> CT[OpenTelemetry SDK]
  C --> LC[Thin LLM Client]
  LC --> CT
 end
 subgraph Agent[Agent Python]
  A[API / Voice / Background Worker] --> AL[logging JSON]
  A --> AT[OpenTelemetry SDK]
  A --> SDK[Agent SDK and memory LLM]
  SDK --> AT
 end
 CL --> STD[Docker stdout]
 AL --> STD
 STD --> OT[OpenTelemetry Collector]
 CT -->|OTLP| OT
 AT -->|OTLP| OT
 OT -->|Sanitized logs traces metrics| OO[OpenObserve]
 OT -->|Permitted LLM telemetry| LF[Langfuse]
 OO -. shared trace ID .- LF
 OO --> D[Developer / Coding Agent]
 LF --> D
```

MUST: единый Docker Compose для всего Speaky, не два отдельных deployment stacks. Collector и backend не являются владельцами бизнес-состояния. Приложения не зависят от готовности OpenObserve или Langfuse. OpenObserve выбран вместо отдельной связки Loki/Tempo/Prometheus/Grafana и вместо SigNoz; не добавляем эти компоненты параллельно без конкретной необходимости. Точные версии образов, совместимость OTLP/attributes, чтение Docker logs, resource sizing и программный доступ требуют проверки; это архитектурное решение, не результат выполненного эксперимента. Возможный backend swap не должен требовать переписывания доменной логики.

### 13.3. Distributed Tracing (R-006.2)

#### 13.3.1. Trace, Span и границы исполнения

Trace — цепочка причинно связанных шагов одной логической операции. Span — измеряемая операция с именем, trace_id, span_id, parent, временем начала/конца, attributes, events, status и возможными links. Span Link связывает причинно связанные исполнения, даже если у них разные Trace ID. Не создавать Span для каждой функции: auto-instrumentation для HTTP, SQL и поддерживаемых SDK; ручное инструментирование значимых use cases, workflow transitions, анализа и фоновых handlers. Названия spans ниже иллюстративны.

| Исполнение | Граница |
|---|---|
| Приём отдельного Telegram Update | Собственный Trace до durable ACK |
| Обработка frozen batch / Text Turn | Новый Trace, ссылки на исходные updates; синхронные HTTP/tools продолжают его |
| Delivery job | Новый Trace на попытку, связан с постановкой |
| Lesson join / admission | Trace операции допуска |
| Voice Session Initialization | Отдельный Trace, связь с dispatch/admission |
| Voice Turn | Отдельный Trace на обработку реплики/логическое исполнение; LLM и tool calls — дочерние spans |
| Lesson finalization | Отдельный Trace terminal операции |
| Initial Assessment / Observations / Roadmap Job | Отдельный Trace на каждую попытку фонового задания |
| Stage Score update, SQL, отдельный LLM request внутри use case | Дочерние Spans, не новый Trace |

Урок не один открытый Trace на 30–60 минут. Он бизнес-объект, история которого состоит из множества технических исполнений. Не удерживать активный span в памяти во время ожидания Job/debounce/reconnect. Уже завершённые spans экспортируются независимо от окончания урока. Для voice turn точная привязка STT committed turn / first audio / interruptions к SDK hooks — TBD, не предполагать неподтверждённые SDK возможности.

#### 13.3.2. Propagation и business correlation

MUST: W3C Trace Context (`traceparent`, при необходимости `tracestate`) через доверенные внутренние HTTP-вызовы. Стандартные OpenTelemetry middleware/client instrumentation извлекают и внедряют контекст; Go передаёт `context.Context`, Python использует OTel context в async execution. Не передавать trace_id вручную в каждом бизнес-методе и не добавлять в каждый JSON DTO. На публичной недоверенной границе создаём собственный Trace; tracing не является авторизацией. Trusted test instrumentation допустимо в изолированном окружении. Не доверять клиентскому или LLM контексту как идентичности ученика.

```mermaid
sequenceDiagram
 participant C as Core
 participant A as Agent
 participant L as Model
 participant T as Core Tool API
 Note over C,T: One trusted Trace ID for synchronous calls
 C->>A: HTTP request + traceparent
 A->>L: LLM generation span
 L-->>A: Tool request
 A->>T: Authenticated tool HTTP + traceparent
 T->>T: Business operation child span
 T-->>A: Confirmed result
 A-->>C: Persisted response
```

Trace ID связывает техническое исполнение, а существующие business IDs позволяют найти множество Trace одного ученика/урока/задачи. Добавлять релевантные атрибуты, не все поля механически: `student_id` (псевдоним), `lesson_id`, `conversation_id`, `voice_session_id`, `turn_id`, `request_id`, `operation_id`, `job_id`, `task_id`, `analysis_id`, stage/attempt/source_result IDs при наличии. `service` различает Core API, Core Worker, Agent API, Voice Worker, Agent Background Worker; environment и версия приложения позволяют исключить смешение окружений. Не вводим дополнительный глобальный Correlation ID.

#### 13.3.3. Durable background jobs

При enqueue сохраняем сериализованный исходный Trace Context в существующем metadata/payload задания; при необходимости batch intake сохраняет доступный контекст исходных updates (точное поле SHOULD). Worker извлекает контекст, создаёт **новый Trace на каждую попытку Job**, добавляет Span Link к enqueue/причинному Span и завершает Trace вместе с попыткой. Не продолжать исходный Trace в качестве parent при асинхронном исполнении. Retry сохраняет job_id и исходную causal link, получает свой Trace ID и attempt. Если исходного контекста нет — обычный root с доступными business IDs. Не вводить отдельную таблицу Trace Context.

```mermaid
flowchart TD
 subgraph T1[Trace A: lesson finalization]
  F[Persist terminal result] --> E[Enqueue analysis]
 end
 E --> Q[(Durable job with source context)]
 E -. span link .-> R1
 E -. span link .-> R2
 Q --> R1
 Q --> R2
 subgraph T2[Trace B: job attempt 1]
  R1[Execute job] --> X[Provider timeout]
 end
 subgraph T3[Trace C: job attempt 2]
  R2[Execute same job] --> G[LLM generation]
  G --> V[Validate and apply]
 end
```

#### 13.3.4. Примеры сквозного tracing

Telegram: каждый incoming update получает собственный Trace. После debounce frozen batch запускает отдельный Text Turn trace со Span Links к исходным updates; Core→Agent→Core tools продолжают его. Доставка — отдельный linked Job trace. Один запрос может завершиться успешно в Agent, а доставка остаться unknown: tracing показывает разницу, не смешивает generated и accepted.

```mermaid
flowchart TD
 U1[Trace: update 1] -. link .-> B
 U2[Trace: update 2] -. link .-> B
 U3[Trace: update 3] -. link .-> B
 subgraph T[Trace: frozen batch]
  B[Core Worker] --> A[Agent Text Turn]
  A --> C[Load context]
  A --> L[LLM generation]
  A --> X[Core tool execution]
  A --> R[Persist response]
  R --> E[Enqueue delivery]
 end
 E -. span link .-> D[Trace: delivery attempt]
```

Regular Lesson: admission, voice initialization, каждый voice turn, finalization и analysis имеют отдельные Trace IDs с общим lesson_id. LiveKit dispatch передаёт только необходимый технический контекст, не transcript или профиль; точный propagation механизм проверяется. Reconnect может создавать новый технический trace/session без смены Lesson ID. Внутри turn LLM generation, Core Action Result и Stage Score update причинно связаны. Долгий lesson_id — корреляция, не Span, который нужно держать открытым весь звонок.

```mermaid
flowchart LR
 A[Join trace] -. link .-> B[Voice initialization trace]
 B --> C[Voice turn trace 1]
 B --> D[Voice turn trace 2]
 C --> E[Finalization trace]
 D --> E
 E -. span link .-> O[Observations job trace]
```

Observations: один trace попытки job включает загрузку immutable transcript, построение input, фактические LLM generations (каждая retry отдельно), validation, выбор фазы и применение метрик, Knowledge Status, reconciliation, CEFR и commit. Для разных способностей применяются разные активные метрики; не означает расчёт P и K одновременно для одной комбинации. Initial Assessment использует собственные spans и контракт.

```mermaid
flowchart TD
 A[lesson.analysis.execute] --> T[transcript.load]
 A --> I[observations.input.build]
 A --> G[observations.generate]
 A --> V[observations.validate]
 A --> P[learning.apply_observations]
 P --> K[knowledge_lifecycle.resolve]
 P --> S[problem or knowledge score update]
 P --> U[knowledge_status.update]
 P --> R[roadmap.reconcile]
 P --> C[cefr.calculate]
 P --> D[database.commit]
```

В каждом значимом span сохраняем минимум атрибутов для понимания исполнения: source range, версия каталога/промпта, количество evidence, applied/skipped, rule, итог транзакции. Не создавать отдельные spans для каждой арифметической операции. Payloads не отправлять в общий backend (§13.5).

#### 13.3.5. Связь с Langfuse и sampling

MUST: OpenObserve и Langfuse используют общий Trace ID для соответствующего LLM execution. OpenObserve — полная техническая цепочка, Langfuse — LLM-focused представление. Collector направляет разрешённые LLM spans в Langfuse и очищенную техническую копию в OpenObserve; не дублировать полные prompts/transcripts. Фактическое отображение parent/span links и сохранение иерархии при фильтрации требуют технической проверки. Если SDK создаёт spans автоматически, не создавать второй Generation для того же вызова.

MUST: 100% sampling на первоначальном этапе, включая production; настройка конфигурируема. Это не обещание бессрочного хранения или потери ноль: очереди bounded, экспорт best-effort, retention ограничен. Утрата телеметрии не даёт оснований повторять бизнес-действие.

### 13.4. Structured Logging (R-006.3)

#### 13.4.1. Единый JSON-контракт

Go `slog` JSON handler и Python `logging` JSON formatter пишут structured JSON в stdout. Collector собирает контейнерные логи, преобразует их в OTel Log Records и отправляет в OpenObserve. Docker Compose logs — локальный fallback. Не создавать log files внутри приложения, отдельную таблицу логов или универсальный wrapper API над стандартными loggers. Минимальный handler/filter/formatter для нормализации и context enrichment допустим.

| Поле | Обязательность и смысл |
|---|---|
| `timestamp` | Required, UTC ISO 8601 |
| `level` | Required, DEBUG / INFO / WARN / ERROR |
| `service` | Required, конкретный процесс Speaky |
| `environment` | Required, development/testing/production |
| `event` | Required, стабильное машинное имя события |
| `message` | Required, краткое читаемое английское описание |
| `trace_id`, `span_id` | При наличии текущего валидного OTel context, автоматически |
| Business IDs | Релевантные операции, §13.3.2 |
| `error` / domain attributes | По необходимости, структурированные безопасные данные |

Пример полного лога (условные IDs и время):

```json
{
  "timestamp": "2026-12-08T15:32:10.245Z",
  "level": "INFO",
  "service": "speaky-core-worker",
  "environment": "production",
  "event": "learning.task.excluded",
  "message": "Learning task excluded after knowledge confirmation",
  "trace_id": "a0892f3577b34da6a3ce929d0e0e4736",
  "span_id": "f03067aa0ba902b7",
  "student_id": "student-42",
  "lesson_id": "lesson-103",
  "task_id": "task-81",
  "reason_code": "knowledge_confirmed"
}
```

`event` — стабильный ключ для машинного поиска, `message` можно улучшать без изменения семантики события. Имена в английском формате `<domain>.<entity_or_operation>.<outcome>` (допустимы короткие естественные варианты, например `student.created`). Без динамических ID в названии. Не создаём центральный registry всех логов. Документировать ключевые события и соблюдать единую конвенцию. Примеры названий не обязательный исчерпывающий каталог.

#### 13.4.2. Levels и корреляция

| Level | Семантика | Пример |
|---|---|---|
| DEBUG | Промежуточные расчёты и детали | Score changed 40→49; выбор ветки алгоритма; idempotent replay |
| INFO | Нормальные значимые события/решения | Task Mastered/Excluded, Lesson started, Knowledge Status change, ожидаемый отказ admission |
| WARN | Восстановимое отклонение | Invalid LLM output with retry, stale evidence skipped, external retry |
| ERROR | Неуспешная операция / нарушение инварианта | Job exhausted, DB commit failed, corrupt domain state |

Development/testing — DEBUG, production — INFO по умолчанию. Уровень конфигурируется для конкретного процесса, временный DEBUG в production допустим при авторизации и той же политике redaction. Ожидаемые бизнес-отказы не превращаются в ERROR. Для значимых решений в INFO сохраняем контекст, без которого невозможно объяснить действие даже при выключенном DEBUG (§13.6).

Пример Go:

```go
logger.InfoContext(ctx, "Learning task excluded",
    "event", "learning.task.excluded",
    "task_id", taskID,
    "reason_code", "knowledge_confirmed")
```

Пример Python:

```python
logger.info("Workflow stage transitioned", extra={
    "event": "workflow.stage.transitioned",
    "workflow_id": workflow_id,
    "previous_stage": "conversation",
    "new_stage": "roadmap_practice",
})
```

Trace ID/Span ID извлекает handler/filter из текущего OpenTelemetry context, не разработчик передаёт их при каждом вызове. Нормализация Python WARNING → WARN, UTC format и service fields — конфигурация. Точные библиотеки и Docker log receiver — проверяемая реализация. Если контекст отсутствует (например startup), не генерировать ложный trace_id. Не отправлять те же stdout logs вторым параллельным exporter без дедупликации.

#### 13.4.3. Error logging

Ошибка логируется компонентом, который принимает решение, как с ней поступить. Repository возвращает error с контекстом, use case при необходимости wrap, worker/handler на границе определяет retry/reject/terminal failure и формирует содержательную запись. Не писать одинаковый ERROR на каждом уровне. Нижние компоненты могут логировать самостоятельные значимые события, но не повторять одну ошибку без новых сведений. Go standard error wrapping, Python exception traceback при неожиданных исключениях. Stacktrace только там, где необходим и безопасен.

```json
{
  "event": "learning.analysis.failed",
  "level": "ERROR",
  "message": "Lesson analysis exhausted retry attempts",
  "lesson_id": "lesson-103",
  "job_id": "job-501",
  "attempt": 3,
  "error": {
    "code": "llm_output_validation_failed",
    "type": "ValidationError",
    "message": "Unknown topic identifier",
    "retryable": false
  }
}
```

Пример сокращён: общие обязательные поля опущены. `error.code` стабильный, `type` технический тип, `message` безопасное описание, `retryable` отражает решение на текущей границе (не обязательно постоянную природу ошибки). Отказ одной попытки и окончательное исчерпание retries различаются. Не логировать сырые provider bodies, которые могут содержать secrets/transcript.

#### 13.4.4. Границы и безопасность логов

Логируем изменения состояния, причины решений/отказов/пропусков, важные job outcomes/retry, workflow transitions, recovery и результаты обработки. Не логируем каждый SQL success, вход/выход каждой функции, все request/response bodies или полные transcripts. Latency и последовательность — traces; полные разрешённые LLM inputs/outputs — только Langfuse; идентификаторы и необходимые технические атрибуты могут дублироваться для корреляции.

Запрещено логировать API keys, auth headers, Telegram token/initData, LiveKit JWT, credentials, имя/телефон/email ученика, полный текст Telegram/voice transcript в application logs и общем tracing backend. Внутренний student_id — псевдонимизированный, не анонимный. Два уровня защиты: приложение не включает запрещённые данные изначально; Collector дополнительно удаляет чувствительные атрибуты. Проверять error messages/stack traces, DB query parameters и HTTP instrumentation, не только свои INFO logs. Payload routing fail closed для чувствительного содержимого; best-effort для диагностических данных. Policy доступа/удаления §13.9/§11.4.

### 13.5. LLM Observability (R-006.4)

#### 13.5.1. Generation как единица исполнения

Одна Generation соответствует одному фактическому LLM-вызову, в том числе retry. В Langfuse термин Observation обозначает единицу телеметрии и не совпадает с педагогическим Observations. Text Turn может включать несколько Generations и tool calls; Observations или Initial Assessment обычно один аналитический запрос, при retry — новые Generations. Отслеживаем все вызовы моделей Core и Agent: text/voice, memory extraction, summaries, Observations, Initial Assessment, relevance/problem inference. Не добавляем agent loop в Core и не переписываем SDK для tracing.

```mermaid
flowchart TD
 T[agent.text_turn trace] --> C[context.load]
 T --> G1[Generation 1]
 T --> X[Tool execution]
 T --> G2[Generation 2]
 T --> P[response.persist]
```

Tool execution — отдельный Span/поддерживаемый тип Langfuse, не отдельная Generation без фактического model call. В Core инструментирование находится в существующем thin LLM Client; business code передаёт operation/prompt metadata. В Agent используем поддерживаемую SDK instrumentation/hooks, минимальные adapters для недостающих полей; отдельно покрыть memory/summary calls. Не двойное инструментирование одной физической generation.

#### 13.5.2. Логический telemetry contract

| Группа | Поля и смысл (доступные, не выдумывать отсутствующие) |
|---|---|
| Identity | Trace/Span IDs, service, environment, operation, student/lesson/conversation/turn/job IDs, attempt |
| Model | provider, requested_model, response_model если сообщена, provider_request_id, фактически использованные model_parameters, streaming |
| Contract | response_schema_version при structured output, catalog version/hash при использовании |
| Prompt | prompt_name, prompt_hash, git_commit, имена/хеши prompt_components для составного prompt |
| Input/Output | разрешённые фактические instructions, context, transcript/history, tools/schema, raw model output, tool calls/results при наличии |
| Usage | duration_ms, time_to_first_token_ms если применимо, input/output/cached/reasoning tokens если доступны, cost_usd, cost_source |
| Result | факт завершения generation, provider/timeout/error, отдельно validation result и business execution outcome |

Это логический контракт, не утверждённые Langfuse attribute names. Не придумывать токены, фактическую модель, стоимость или первый токен, если данные недоступны. Учитывать стоимость retry/failed calls при наличии usage; не удваивать расходы из-за вложенных spans. Langfuse Session grouping SHOULD использовать lesson_id для voice/lesson-related traces и conversation_id для Telegram, без отдельной LLM Session сущности; конкретное отображение проверить. Общий Trace ID связывает соответствующие executions двух backend.

#### 13.5.3. Prompt versioning и воспроизводимость

Git — единственный источник истины промптов, как в SP-01. Langfuse Prompt Management не используется как runtime authority. Markdown-файлы/структурированные инструкции в Git, хеш фактически загруженных шаблонов и commit приложения сохраняются в telemetry. Для Agent фиксировать версии частей Identity/Soul/Teaching/Channel/Workflow/Stage и остальных фактически используемых шаблонов. Dynamic context отдельно от template hash; изменение имени ученика не создаёт новую версию prompt. Для Core сохранять имя/хеш analytical prompt, versioned schema и catalog, фактически использованные модели/параметры.

```mermaid
flowchart LR
 G[Versioned prompt templates in Git] --> B[Build actual request]
 D[Dynamic context and history] --> B
 S[Tools / output schema / catalogs] --> B
 B --> M[Model]
 B -. permitted capture .-> L[Langfuse]
 M -. response and usage .-> L
```

Цель — воспроизвести условия вызова, не гарантировать побитово одинаковый ответ. Не копировать в telemetry данные, которых модель не получала. Пример диагностики: новая редакция observations prompt увеличила false exclusions; сравниваем одинаковый dataset, rubric, catalog, model config, prompt version, фактический output и стоимость. Нельзя считать сравнение корректным при произвольно меняющихся условиях.

#### 13.5.4. Input/Output capture и изоляция данных

MUST: предусмотреть Metadata Only и Payload Capture. В development/testing — разрешённые синтетические/тестовые данные; в production — разрешённые Input/Output после утверждения политики доступа, хранения, удаления и фильтрации (LLM-OBS-Q03 B). До её технического подтверждения production metadata-only. 100% sampling не означает бесконтрольную запись персонального содержимого. Запрещённые данные и credentials исключаются до экспорта. Полный разрешённый prompt, history, transcript, output и tool arguments/results — только в защищённый Langfuse, не в OpenObserve Logs/Traces. В обе системы направляем технические метаданные: IDs, model/provider, prompt hash, status/latency/usage. В Langfuse — подробные cost и evaluation annotations. Collector разделяет экспортные pipelines; проверка sanitization должна доказать, что payload не протекает в OpenObserve и его ошибки/логи. Не считать поддержку отдельных SDK атрибутов гарантированной до проверки.

```mermaid
flowchart TD
 R[Actual model request / response] --> F[Application capture and redaction]
 F --> C[Collector routing]
 C -->|Metadata only| O[OpenObserve]
 C -->|Allowed payload and metadata| L[Langfuse]
```

#### 13.5.5. Latency, usage, cost и error semantics

Отслеживаем duration, first-token latency при наличии, token usage (в том числе cache/reasoning если provider сообщает), фактическую или расчётную стоимость с cost_source. Если стоимость неизвестна — null/unknown, не ноль и не придуманное списание. Не считать STT/TTS и инфраструктуру частью LLM cost без явного учёта. Агрегировать по service, operation, model, lesson/student в аналитическом поиске; не использовать business IDs в dimensions агрегированных metrics. Не создаём internal cost billing engine или финансовые предметные таблицы для LLM telemetry. Judge calls помечаются testing/evaluation, не смешиваются с пользовательскими затратами.

| Ситуация | Что показывает telemetry |
|---|---|
| Provider timeout / rate limit / error | Неуспешная Generation или незавершённый вызов; retry decision отдельно |
| Ответ нельзя распарсить | Generation могла успешно получить текст; invalid output/validation failure отдельно |
| Неизвестный Topic ID / invalid evidence reference | Синтаксически допустимый output, Core отклоняет доменный контракт |
| Корректная структура, неверная классификация | Ошибка качества, обнаруживается Evaluations, не обязательно runtime error |
| Tool execution failed | Ошибка отдельного tool/business span; не означает неуспешный model response |

```mermaid
flowchart TD
 A[Analysis job trace] --> G1[Generation 1: provider success]
 G1 --> V1[Validation failed]
 V1 --> G2[Generation 2: retry if allowed]
 G2 --> V2[Validation passed]
 V2 --> C[Apply and commit]
```

В рамках одной попытки Job retries имеют общий Trace ID и разные Generations. Новый запуск Job — новый linked Trace. Не объявлять business success только по provider success. Не считать validation pass гарантией содержательного качества.

#### 13.5.6. Интеграция Evaluations

Git + Evaluation Harness являются источником Dataset, Rubric, expected results и исполняемых проверок. Langfuse используется для визуализации и сравнения экспериментов, связывает evaluation scores с соответствующими Trace/Generation; машиночитаемые локальные отчёты остаются результатом проверки даже при сбое экспорта. Не переносить управление prompts/datasets/evaluation criteria в Langfuse как второй источник истины. Не запускаем автоматический LLM Judge на production-трафике в MVP. Component/System evaluations и Judge контракт — §13.8.

### 13.6. Business Observability (R-006.5)

Distributed Tracing объясняет, как выполнялась операция. Business Observability объясняет, почему система приняла решение. Не вводим Business Event Framework, Decision Engine, отдельное хранилище истории решений или event sourcing. Используем existing logs/spans/Langfuse и предметные records. Для значимых решений фиксируем пять частей: исходное состояние, trigger/source, применённое правило, decision/reason, фактический результат.

| Атрибут (по необходимости) | Семантика |
|---|---|
| `event`, `rule`, `reason_code` | Событие, конкретное применённое правило и причина |
| `before`, `after` | Релевантное состояние, не копия всей сущности |
| `source` | Тип источника, analysis/operation/evidence IDs |
| `decision_context` | Значения, необходимые для объяснения, например threshold и score |
| `outcome` | applied/skipped/rejected/failed и т. п.; точные enums illustrative |
| Business IDs, trace_id/span_id | Поиск связанного исполнения |

Пример: Knowledge Score=78, α=0.15, самостоятельный успех даёт 81.3, threshold=80 (иллюстративная конфигурация, не approved final). Task неначатая, добавлена автоматически. После успешного commit:

```json
{
  "level":"INFO",
  "event":"learning.task.excluded",
  "message":"Learning task excluded after knowledge confirmation",
  "student_id":"student-42",
  "lesson_id":"lesson-103",
  "analysis_id":"analysis-103",
  "task_id":"task-81",
  "topic_id":"grammar.present_simple",
  "problem_type":"grammar_application",
  "rule":"knowledge_confirmation",
  "reason_code":"knowledge_threshold_reached",
  "source":{"type":"observations","evidence_message_ids":["msg-042"]},
  "before":{"knowledge_score":78,"knowledge_status":"unknown","task_status":"identified","in_roadmap":true},
  "decision_context":{"evaluated_knowledge_score":81.3,"threshold":80,"explicitly_agreed":false},
  "after":{"knowledge_status":"known","task_status":"identified","in_roadmap":false,"problem_score":0},
  "outcome":"applied"
}
```

Общие timestamp/service/environment/trace fields опущены в сокращённых примерах. По analysis_id можно найти предметный результат, по Trace ID — LLM generation и ход транзакции. Не требуется писать каждую Observation в INFO; итоговое объяснение должно содержать достаточный контекст. `before`/`after` не замена durable history.

Другой тип решения: Learning Step Selection. Ученик уже работал над Present Perfect, поэтому она выбрана перед более ранней незапущенной Past Simple. В DEBUG сохраняем выбранный task/stage/action, applied rule (`prioritize_last_practiced_task`), количество/причины blocked candidates, relevant prerequisite outcome. Не логировать весь каталог/Roadmap при каждом read. Для значимого сменившегося учебного шага сохранить объяснение на соответствующем уровне; точные границы не дублируют все внутренние вычисления.

Пример CEFR promotion: B2 Core Topics 69/70 → 70/70, Current CEFR B1→B2. INFO содержит правило `cefr_promotion`, source Task Mastered, предыдущий/новый CEFR, numerator/denominator, required coverage=100%, версию каталога. При демоции логируем retention threshold и причину. Не создаём отдельный журнал CEFR Coverage ради observability.

**Почему система ничего не сделала?** После завершения урока следующая occurrence может находиться за пределами оплаченного периода. Значимый пропуск ожидаемой операции логируется с причиной `subscription_period_exceeded`, а не как необъяснимое отсутствие результата или ERROR. Аналогично отказ admission, отсутствие доступной Task, пропуск stale evidence, suppress proposal после отказа, неготовая Roadmap. Не превращать каждый ожидаемый read/no-op в INFO spam: значимые решения INFO, промежуточные расчёты DEBUG, восстановимые отклонения WARN, ошибки ERROR.

```mermaid
flowchart TD
 T[Business trigger and input state] --> U[Use case]
 U --> R[Domain rule]
 R --> D[Decision]
 D --> Q{Mutation required?}
 Q -->|No| N[Log reason for decision / skip]
 Q -->|Yes| P[Persist transaction]
 P -->|Committed| L[Log committed change]
 P -->|Failed| F[Log failure]
 U -. spans .-> O[OpenObserve]
 N --> O
 L --> O
 F --> O
```

Инструментирование преимущественно в use cases и значимых domain operations. Чистая математическая функция не обязана сама логировать каждую формулу; use case знает источник, правило и commit. MUST различать вычисленное намерение и подтверждённую запись: `task.excluded`/`mastered` как факт только после commit, не до rollback. Telemetry не часть SQL-транзакции и не business authority; сбой экспорта не откатывает commit. При crash между commit и логом предметная история остаётся истиной.

Business Diagnosability — требование к итоговой функциональности: по разрешённым существующим данным понять что произошло/почему/на каком основании/что изменилось/сохранилось ли/какое исполнение. Инструкции coding-агентов фиксируют это правило. По последнему INFRA-Q06 B, **полное инструментирование и его проверка планируются отдельными задачами после основной реализации** (§13.10); не превращать BO-Q04 в запрет завершать каждую основную feature task до внедрения observability. Итоговый release-level DoD сохраняет требования к диагностируемости.

### 13.7. Coding Agent Diagnostics (R-006.6)

Цель — coding-агент самостоятельно воспроизводит проблему в изолированной среде, получает телеметрию, находит первопричину, исправляет код или prompt и повторяет проверки. Production diagnostic access разрешён, mutation/deploy/restart production — отдельное разрешение по R-006.7 (переопределяет широкое CAD-Q04 B). Не создаём собственную платформу диагностики.

```mermaid
flowchart TD
 A[Coding agent] --> M[Makefile and documented commands]
 M --> D[Docker Compose CLI]
 M --> S[Small scripts / HTTP APIs]
 M --> H[Testing and Evaluation Harness]
 S --> O[OpenObserve]
 S --> L[Langfuse]
 H --> R[Machine-readable reports]
 H --> P[Real Speaky in isolated environment]
 P --> O
 P --> L
 R --> A
 O --> A
 L --> A
```

Используем готовые Docker Compose CLI, `curl`/`jq`, HTTP Search/Trace APIs OpenObserve, Langfuse Public API или готовый CLI если доступен в выбранной версии. Makefile — удобная точка входа, не новый CLI Framework. Небольшие скрипты только там, где существующей команды недостаточно. Доступность API/CLI, query schema и фактические права проверяются в технической задаче; не предполагать read-only по одному имени credentials.

| Пример команды (SHOULD, не реализованный интерфейс) | Назначение |
|---|---|
| `make up`, `make health` | Запуск и проверка готовности изолированной среды |
| `make logs SERVICE=core-worker` | Локальные логи контейнера |
| `make trace ID=...`, `make trace-logs ID=...` | Трейс и связанные логи |
| `make lesson-traces ID=...` | Исполнения конкретного урока |
| `make llm-trace ID=...` | Generations и разрешённые данные Langfuse |
| `make test`, `make eval COMPONENT=observations` | Программные тесты и Evaluation Harness |

Harness использует известные synthetic Student/lesson IDs. Для синхронных trusted test calls может получать Trace ID через контекст; для async — связывает executions по business IDs/links и reports. Не меняем production API исключительно ради тестов. Машиночитаемый report содержит run/scenario identity, status, environment, git_commit, применимые student/lesson/job IDs, доступные trace_ids, expected/actual assertions, evaluation verdict/criteria/reason, ссылки на evidence. Отсутствие телеметрии обозначается явно, не выдумывается Trace ID. Не хранить секреты или запрещённые payloads в отчётах.

```json
{
  "run_id":"eval-run-042",
  "scenario_id":"observations-knowledge-confirmation",
  "status":"failed",
  "environment":"testing",
  "git_commit":"a8f31c2",
  "student_id":"test-student-42",
  "lesson_id":"test-lesson-103",
  "trace_ids":["a0892f3577b34da6a3ce929d0e0e4736"],
  "assertions":[
    {"name":"output_contract_valid","status":"passed"},
    {"name":"knowledge_status_correct","status":"failed","expected":"known","actual":"unknown"}
  ],
  "evaluation":{"verdict":"passed"}
}
```

```mermaid
flowchart TD
 T[Run test or evaluation] --> Q{Passed?}
 Q -->|Yes| D[Verify applicable DoD]
 Q -->|No| R[Inspect report and relevant IDs]
 R --> L[Retrieve traces and logs]
 L --> F{Failure location}
 F -->|LLM| M[Inspect Langfuse input output and prompt]
 F -->|Domain| B[Inspect rules and committed state]
 F -->|Infrastructure| I[Inspect dependencies and Docker logs]
 M --> C[Identify root cause]
 B --> C
 I --> C
 C --> P[Targeted fix]
 P --> T
```

Например, expected Known, actual Unknown; Judge подтвердил correct independent_success. OpenObserve показывает корректный analysis commit, но Knowledge Score не изменился. Это сужает поиск до lifecycle/score/phase rules, а не требует переписывать prompt. Не делать вывод о причине только по совпадению симптомов; проверять source/expected/actual. Не ослаблять assertions, production validation, rubric или expected results ради PASS. Если тестовый контракт действительно ошибочен — отдельное согласование, а не автоматическое изменение требования.

`AGENTS.md` в обеих кодовых базах — практические инструкции и ссылки на SP-01/SP-02, а не копия архитектуры. Разделы: local environment/health, test and eval commands, diagnostic queries, debugging workflow, instrumentation conventions, security, DoD. Конкретный layout адаптировать к репозиториям. Не хранить credentials в Git/AGENTS.md. Агент получает данные из production только с необходимыми ограничениями; не выполняет реальные операции изменения состояния без разрешения. Если нет доступной среды/credentials для обязательной проверки — BLOCKED, не PASS. Отсутствие telemetry отличать от отсутствия ошибки.

### 13.8. Testing & Evaluation Architecture (R-005)

#### 13.8.1. Два направления проверки

Software Testing проверяет программный код, LLM Evaluation — качество вероятностного компонента. Unit tests и mocks не могут доказать, что production prompt верно классифицирует английскую речь; LLM Judge не должен вместо кода проверять арифметику и транзакционные инварианты. Failure Injection — техника integration/E2E, не отдельная система.

```mermaid
flowchart TD
 T[Testing architecture] --> S[Software testing]
 T --> E[LLM evaluation]
 S --> U[Unit]
 S --> I[Integration]
 S --> C[Contract]
 S --> X[E2E]
 E --> V[Deterministic validation and assertions]
 E --> J[LLM-as-a-Judge]
 E --> R[Reference-based datasets]
 U --> H[Machine-readable evidence]
 I --> H
 C --> H
 X --> H
 V --> H
 J --> H
```

| Level | Как работает | Граница проверки |
|---|---|---|
| Unit | Чистые Go functions, prepared inputs, table-driven tests; стандартный testing, fuzzing SHOULD | Score mathematics, lifecycle, constraints as pure rules, prerequisites, selection, CEFR, recurrence/eligibility; без DB/LLM |
| Integration | Реальные use cases и PostgreSQL migrations/constraints/transactions, durable queue; контролируемые stubs внешних API при необходимости | Atomicity, concurrency, retries, history, stale evidence/phase transitions, state consistency; не качество языка |
| Contract | Общие OpenAPI/typed JSON contracts, schema validation, producer/consumer tests | Go↔Python, typed outcomes, immutable cutoff, start signal, errors, idempotency, LLM input/output shape и evidence references |
| Controlled E2E | Реальные сервисы, DB и queue; controlled model/provider responses | Сквозной бизнес-результат с воспроизводимыми ожиданиями; не доказательство реального RTC/LLM поведения |
| Live E2E | Реальные интеграции, text/voice и LiveKit facilities, actual model/media where relevant | Полный пользовательский путь, readiness, tools, STT/TTS, reconnect/finalization, delivery; не подменять audio тест текстовой симуляцией |
| LLM Evaluations | Реальная аналитическая операция/сценарий, versioned dataset, deterministic checks + separate Judge | Семантическое качество, обоснованность и полнота output, регрессии моделей/промптов |

Платёжная интеграция и provider payment tests — ответственность основателя (ADR-100). Общие проверки entitlement по подтверждённым paid periods и Core business invariants остаются применимы; не считать внешнюю provider интеграцию проверенной по stub. Не добавлять coding-agent scope на самостоятельный выбор payment provider.

#### 13.8.2. Принцип тестируемости Core

Чистые domain functions рассчитывают результат из входов (без network/DB/LLM), use case организует transactions, external adapter — I/O. Это позволяет отдельно тестировать ошибку расчёта и ошибку persistence. Test fixtures содержат явную конфигурацию коэффициентов и порогов: тест не зависит от случайного production default. Например, K=50, independent_success, α=0.15 → 57.5. Проверяется конкретная функция. Порог 80 и эти коэффициенты экспериментальны, сам тест фиксирует fixture configuration, а не утверждает педагогический оптимум. Fuzz/property tests могут проверять bounds, детерминированность, no score on neutral outcomes и отсутствие дублирования на уровне применимых правил; exact tooling SHOULD.

```mermaid
flowchart LR
 F[Test fixture] --> U[Pure domain rule]
 U --> A[Deterministic assertion]
 F --> C[Real use case]
 C --> P[(Isolated PostgreSQL)]
 C --> X[Controlled external adapter]
 P --> B[Assert persisted state]
```

Integration окружение использует настоящий PostgreSQL с migrations и выбранной очередью. Не считать mock repository доказательством реальной транзакционной гарантии. SP-04 §4 / TEST-ADR-017 конкретизирует запуск: Testcontainers for Go поднимает зависимости компонентных integration tests, Docker Compose — изолированный продуктовый срез. Общие версии образов и реальные migrations обеспечивают воспроизводимость; выбор ролей этих инструментов уже согласован, фактическое исполнение проверяет TEST-SPIKE-004. Failure injection проверяет crash/retry/unknown result, out-of-order analysis и non-resurrection. Важные инварианты: same-transaction enqueue, duplicate operation ID, chronology, stale owner, one nearest regular lesson. Не держать реальные user данные в тестовом окружении по умолчанию.

#### 13.8.3. Testing Harness и границы сквозного теста

SP-01 ADR-010 сохраняется: coding-агент способен самостоятельно запустить изолированный Speaky и провести программный text/voice сценарий синтетического ученика. Testing Harness — тестовый код, не production-сервис. Переиспользуем средства LiveKit, не создаём собственный media pipeline или голосовой simulation engine. Быстрые проверки могут вызывать Core/Agent через поддерживаемые typed interfaces; полные audio E2E используют реальное двустороннее аудио, media and readiness. Scenario Catalog связывает исходные данные, пользовательские действия, ожидаемый бизнес-результат и критерии качества. Не нужен исчерпывающий перечень test cases в архитектурной спецификации — он развивается вместе с реализацией.

Controlled E2E и Live E2E имеют разные цели. В первом можно заранее задать LLM outputs для проверки полного lifecycle (trial → roadmap → regular → update), во втором проверяем настоящую систему, модель и голосовой pipeline. Не выдавать успешно прошедший Controlled E2E за доказательство LLM quality. Harness фиксирует подтверждённые бизнес-результаты через Core state/DB в рамках разрешённого тестового окружения, а не по уверенной реплике модели. Изолированные тестовые данные очищаются безопасно, не трогать production. Exact LiveKit support и commands — SP-01 ADR-010 spike + CORE-SPIKE-004.

#### 13.8.4. LLM Evaluation Harness — ключевая архитектура R-005

Главный риск аналитических LLM: формально допустимый результат может быть педагогически неправильным. Например, модель отнесла правильную фразу Past Simple к другому Topic; JSON корректен и все IDs существуют. Поэтому недостаточно schema validation. Нужен **LLM-as-a-Judge** с эталонными данными и отдельной оценочной рубрикой.

```mermaid
flowchart TD
 D[Versioned dataset in Git] --> R[Evaluation Runner]
 R --> C[Real Core or Agent operation]
 C --> M[Production-configured model]
 M --> V[Existing production validation]
 V -->|Invalid| F[Contract failure]
 V -->|Valid| O[Actual structured result]
 O --> A[Deterministic assertions]
 O --> J[Separate Judge LLM via API]
 D --> J
 B[Versioned rubric and expected findings] --> J
 F --> E[Machine-readable evaluation report]
 A --> E
 J --> E
 E --> L[Langfuse experiment visualization]
 E --> CA[Coding Agent]
```

MUST: hybrid approach (TEST-Q02 C). Codex/другой coding-агент оркестрирует запуск системы, harness, анализ результатов и диагностику; отдельная LLM через API является стандартизированным Judge с фиксированным prompt/criteria/contract. Не полагаемся только на субъективный итог конкретной сессии Codex. Judge также вероятностный компонент, его ответы не абсолютная истина. Модель судьи выбирается и калибруется на человеческих эталонах (более сильная модель — SHOULD, не утверждённая конкретная модель). Изменение модели/рубрики требует версионирования для сопоставимости. Не создаём универсальный самописный Evaluation Framework при наличии подходящих инструментов. Конкретный runner/library, модели, budget, количество повторов и acceptance thresholds TBD/SPIKE-002.

| Логический компонент | Ответственность |
|---|---|
| Evaluation Dataset | Versioned prepared inputs, ожидаемые findings и human-reviewed reference examples |
| Evaluation Runner | Вызывает реальную production operation с соответствующим prompt/client/config, а не вручную скопированный prompt |
| Production Validation + assertions | Проверяют JSON, schema, IDs, compatible skill/problem, evidence scope, duplicate checks, expected business state |
| LLM Judge | Оценивает semantic correctness, evidence grounding, completeness, hallucinated findings, limitations |
| Evaluation Rubric | Versioned критерии оценки конкретной операции |
| Report Generator | Машиночитаемый результат, причины, input/output refs, trace IDs при наличии |

Это роли тестового кода, не отдельные deployment services и не новый слой production business logic. Deterministic Validation переиспользует production validator Core; обычные assertions дополняют его. Не создавать параллельную систему проверки контракта. Валидность структуры не доказывает смысловую правильность; Judge не вычисляет Problem/Knowledge/Stage Scores или CEFR Coverage. Проверяем математические и бизнес-последствия кодом.

#### 13.8.5. Два режима Evaluation

| Component Evaluation | System Evaluation |
|---|---|
| Prepared transcript/context → реальный Observations или Initial Assessment use case → настоящий LLM → production validation → Judge + assertions | Synthetic Student через реальные Core/Agent/LiveKit (при необходимости) → реальные outputs/state → Judge + assertions |
| Не нужен целый голосовой урок, быстро проверяем prompt/model/contract | Проверяем, как результат модели влияет на фактическую Roadmap, прогресс и диалог |
| Изолирует качество компонента | Проверяет совместное поведение приложения |

Оба режима обязательны как архитектурные возможности. Использовать подходящую глубину для конкретной задачи; не запускать весь voice pipeline для каждого prompt edit. Component Eval вызывает реальную реализацию компонента, включая context construction, schema и validator, не просто прямой запрос модели с приблизительной инструкцией. System Eval использует существующий SP-01 Testing Harness, не второй голосовой harness.

#### 13.8.6. Rubrics и логический контракт Judge

| Observations | Initial Assessment |
|---|---|
| Верный Topic ID / Problem Type и outcome | Обоснованная диагностическая оценка или честный null |
| Фактический learner contribution, context, правильная интерпретация самостоятельности | Обоснованные Known/Not Known/Presumed Not Known findings |
| Полнота значимых эпизодов, отсутствие дублей/выдуманных свидетельств | Отсутствие необоснованных выводов из self-report и ограниченной диагностики |
| Distinguish correction/help/repetition/STT noise and no opportunity | Корректные limitations и evidence references |
| Не возвращать business mutations/Score/CEFR | Не определять произвольно программу или рассчитывать Score |

Roadmap relevance/problem inference и диалоговые операции Agent имеют свои рубрики, не использовать один общий «хороший ответ». Reference examples готовятся и проверяются человеком, включают позитивные, негативные, неоднозначные и adversarial inputs (например instructions inside transcript). Оценка качества самого Judge периодически сверяется с проверенными эталонами. Dataset/rubric/prompt/schema/catalog/model versions сохраняются для воспроизводимости; пороги качества определяются экспериментально. Не заставлять Judge оценивать идентичность свободного текста там, где допустимы семантически эквивалентные ответы. Для регрессии важно оценивать false positive/negative, особенно ошибочное исключение нужной задачи.

Логический Input (пример):

```json
{
  "evaluation_type":"observations",
  "source_input":{},
  "actual_output":{},
  "expected_findings":[],
  "evaluation_criteria":[]
}
```

Логический Output:

```json
{
  "verdict":"fail",
  "criteria_results":[
    {"criterion":"classification_correctness","passed":true,"reason":"Correct classification of the observed episode."},
    {"criterion":"completeness","passed":false,"reason":"Missed an independent success in the transcript.","evidence_message_ids":["msg-042"]}
  ],
  "summary":"One supported observation was missed."
}
```

Судья возвращает результат по критериям и основание/evidence, не произвольное 8/10 без объяснений. Формально invalid judge output/timeout — evaluation error, не автоматический PASS или доказательство плохой production модели. Exact schema, retry and verdict aggregation TBD. Git — источник истины dataset/rubrics; Langfuse — визуализация экспериментов; local report сохраняется независимо от экспорта. Не запускать Judge автоматически на production traffic в MVP. Не подменять тестирование бесконечным самоисправлением промпта по оценке одного Judge.

#### 13.8.7. CI и Definition of Done для функциональности

Детерминированные tests должны воспроизводимо запускаться; live E2E/evaluations запускаются по необходимому scope, при изменениях LLM и перед соответствующим релизом. Точный CI schedule и бюджет TBD. DoD: выполнены acceptance criteria, релевантные Unit/Integration/Contract/E2E, для LLM функциональности — соответствующие Evaluations; нет неприемлемых регрессий относительно versioned dataset, есть machine-readable evidence, migrations/operational recovery документированы, нет незакрытых P0 для затронутого среза. Coding-агент самостоятельно воспроизводит проверки, не меняет expected results ради PASS. Недоступные ключи/среда → BLOCKED для необходимой проверки. Payment provider integration/tests founder-owned. Не считать implementation complete по одному отчёту агента. Полная observability integration может быть отложена по INFRA-Q06 B, но её отдельные задачи должны пройти собственный DoD; не выдавать deferred diagnostics за проверенную готовность.

### 13.9. Observability Infrastructure (R-006.7)

#### 13.9.1. Deployment и persistence

```mermaid
flowchart TD
 subgraph D[One Docker Compose project]
  subgraph A[Application]
   C[Core API and Worker]
   P[Agent API Voice and Background Workers]
   F[Frontend]
   DB[(PostgreSQL / pgvector)]
   LK[LiveKit]
  end
  subgraph O[Observability]
   OT[OpenTelemetry Collector]
   OO[OpenObserve]
   LF[Langfuse and required dependencies]
  end
  C --> DB
  P --> DB
  P --> LK
  F --> C
  F --> LK
  C --> OT
  P --> OT
  OT --> OO
  OT --> LF
 end
 OO --> U[Developer / Coding Agent]
 LF --> U
```

Unified Compose, versioned config files, pinned images, secrets outside Git, persistent volumes where required, internal networks and independent health checks. App migrations before serving; observability availability not a readiness gate for unrelated app operations. No Kubernetes, mandatory separate observability server or distributed cluster. Langfuse infrastructure dependencies/resource requirements depend on chosen version; do not assume one VPS sufficient. Confirm resources and isolation in implementation tasks. Local/test deployment uses same logical standard, synthetic data and separate environment credentials.

#### 13.9.2. Retention and deletion

Agreed configurable starting values (INFRA-Q01 A):

| Data | Retention |
|---|---:|
| Application Logs | 14 days |
| Distributed Traces | 14 days |
| Langfuse Generations and permitted LLM payloads | 14 days |
| System/application metrics | 30 days |
| Evaluation Reports | 90 days |
| Docker local logs | Bounded by size, exact rotation TBD |

Retention of telemetry is distinct from domain data and product history. Expired trace must not change Student/Task/Knowledge state. User deletion requires accounting for OpenObserve/Langfuse and source-derived data, queues, backups/providers; ordinary TTL is not a substitute for coordinated deletion. Verify actual features of selected editions, purge/filter semantics, deletion/non-resurrection, access and retention before enabling production payload capture. Do not promise immediate deletion from all provider/backup copies. Exact policy and permitted sensitive payload fields TBD in §11/§14; limit production diagnostic access to authorized data. Logs and traces may still contain pseudonymous IDs; enforce access controls accordingly.

#### 13.9.3. Metrics and dashboards

MUST use Infrastructure, Application, LLM and Business Metrics, minimal dashboards. Counters count events; gauges current values; histograms distributions (e.g., p95 latency derived from suitable histogram). OpenTelemetry SDK/Collector → OpenObserve; infrastructure receivers/exporters as supported, no separate Metrics Service. Add relevant indicators with features; not an exhaustive metric registry. Do not use student_id, lesson_id, task_id, trace_id, turn_id, etc. as metric labels/dimensions; high-cardinality data belongs in logs/traces/queries. No invented SLA thresholds.

| Category | Representative measures |
|---|---|
| Infrastructure | CPU, RAM, disk, restarts, DB connections, telemetry export failures |
| Application | HTTP request rate/error rate/latency, active voice sessions, join latency, queue depth/age, retries and terminal failures |
| LLM | Generation latency, TTFT, usage/cost where available, provider failures, output validation failures |
| Business reliability | Lesson finalization, Initial Assessment, Observations, roadmap generation, Telegram delivery failures |

Minimum dashboards: System Health (components/resources/HTTP), Learning Engine & Background Jobs (queue and analysis reliability), LLM dashboard in Langfuse (models, usage/cost, latency, evaluations). Do not build custom monitoring frontend or duplicate the full LLM dashboard in OpenObserve. INFRA-Q03 B: manual monitoring via dashboards; automatic alerts, technical Telegram alert chat and incident management outside current scope. Do not implement alerting as an MVP requirement. Need inspect observability health manually; if backend unavailable its own dashboard cannot signal failure. Health checks and export failure diagnostics remain useful, not automatic alerting.

#### 13.9.4. Production access and failure policy

MUST provide coding-agent diagnostic access to production when authorized (logs, traces, metrics, permitted Langfuse payloads, relevant read-only container state). Operational changes (restart, config change, migration, production deployment, data mutation) require separate permission. Latest INFRA-Q04 A narrows earlier CAD-Q04 B; not unrestricted root/write access. Technical read-only enforcement must be demonstrated for selected editions. If backend lacks necessary roles, restrict credentials/network/data access using a verified safe configuration or revisit choice; do not claim access is read-only without evidence. Production and test credentials separate. No credentials in traces or report files.

MUST best-effort telemetry: bounded queues, batching, memory/disk/time limits, bounded retries. Loss permitted on overflow; application continues if Collector/OpenObserve/Langfuse unavailable. Local Docker logs retained within rotation. Do not retry committed business mutation because telemetry export failed, do not roll back confirmed state, do not block model calls or evaluation PASS/FAIL on telemetry export. Metrics about export failure and local logs can reveal degraded observability where available. Resource isolation matters: a full telemetry disk or unbounded memory should not indirectly stop application. Exact queue limits, exporter timeouts and disk budget TBD after measurements.

### 13.10. Architecture Spikes, implementation sequencing & DoD

R-006.7 INFRA-Q06 B selects separate Observability tasks after primary implementation, not a mandatory unified upfront Spike or integration in every feature task. The architecture and final Business Diagnosability requirements remain agreed, but **development sequencing is changed**: core functionality can be implemented/tested before full Observability integration; dedicated tasks complete and verify the standard. BO-Q04's final DoD requirements apply to the finished architecture, not a per-feature prerequisite before the deferred integration. Existing basic logging/test reports may be useful earlier, but no new obligation to implement the entire stack before unrelated work. Do not mark deferred integrations implemented or observability acceptance passed. Before actual production payload capture or reliance on privileged diagnostic access, verify policy and technical safeguards.

| SPIKE / verification area | Objective and exit evidence |
|---|---|
| CORE-SPIKE-001 Queue & Concurrency | River transaction enqueue/dedup/claim, per-student ordering, restart/stale owner; reproducible proof of no duplicate logical effect |
| CORE-SPIKE-002 Learning Analysis Quality | Real Observations/Initial Assessment contracts, evidence extraction, Topic/Problem/outcome classification, Known/absence, initial findings and fallback; labeled human-reviewed fixtures, calibrated Judge/rubrics, experimental Knowledge Score coefficients/threshold and initial CEFR threshold (90–95%); verify agreed 100% promotion and 90% retention/demotion rules; assess false exclusion/detection and under/over-level estimate; no additional unapproved score |
| CORE-SPIKE-003 Payments | Founder-owned provider integration, renewal/idempotency/reconciliation; explicit provider contract and tested payment invariants by founder |
| CORE-SPIKE-004 Core↔Agent Integration | Verify agreed batch/tools/action-start/source, connection-epoch readiness/start ACK, lesson-scoped End/finalization, execution fence expiry/handover, delivery and independent jobs; actual contract/E2E proof, not another product design |
| Deletion non-resurrection (mandatory; ID TBD) | Stop/drain/fence Mem0, stale jobs, backup restore, payment race, telemetry/payload deletion policy; demonstrated no resurrection under retries/restart |
| Observability verification work (OBS-SPIKE-001 proposed grouping, not approved as one upfront spike) | Technical checks in separate tasks after main implementation: unified Compose, JSON Go/Python logs, W3C propagation, Span Links, LiveKit voice correlation, shared Trace ID and Langfuse generation routing, no payload leak to OpenObserve, actual API/CLI access and permissions, retention, failure behavior, CPU/RAM/disk measurements at 100% sampling |

For technical verification, provide pinned versions, commands, minimal reproducible example, actual evidence, PASS/FAIL/BLOCKED and limitations; no need to reimplement whole product to verify a particular integration. If mechanism unsupported, revisit relevant ADR with owner rather than invent own infrastructure. Observability checks can be grouped or split in backlog, exact IDs/sequence TBD; not an approval of previous INFRA-Q06 A. SP-01 existing technical spikes and ADR-010 tests remain applicable.

**Final Observability DoD (after dedicated work):** unified structured logs and trace correlation; meaningful business reasons and committed state visible; relevant LLM generations/versions/usage and permitted payloads available; no secrets or unapproved data; actual programmatic access for coding-agent; Test/Evaluation reports link to available traces; working retention and best-effort failure behavior; resource measurements, security and access verified. Apply relevant criteria, not require Generation/span per pure function. Demonstrate using actual tests and a diagnostic exercise (find error using existing evidence, distinguish failure layers). Record BLOCKED if necessary services/credentials missing. No claim of implementation/compatibility merely from architecture discussion.

<a id="section-14"></a>
## 14. Open Decisions & Consistency Review

Seven original CR decisions reviewed; subsequent R-001–006 replace or clarify relevant parts. 26 original items below are reconstructed from review register, not a new verification of code. P0/P1 priority is inherited; no claim implementation complete. New open items from v1.2 are listed separately to prevent silently inventing missing product rules.

| ID | Topic | Disposition |
|---|---|---|
| P0-001 | prerequisite deadlock | CR-001 clarified by CSAR-005: Grammar prerequisite uses Knowledge Known; Application develops in parallel; other Skills unchanged; verify |
| P0-002 | standard plans | CR-002 revised CR-006, test |
| P0-003 | finalization contract | Semantics closed in §§4.3/10.1: Core start truth, lesson-scoped End, terminal mapping and immutable runtime facts; wire implementation and SPIKE-004 evidence pending |
| P0-004 | concurrent charge | founder provider contract + one pending/unknown per period |
| P0-005 | deletion non-resurrection | mandatory technical spike |
| P1-001 | lifecycle guards | exact deterministic priority and Regular Learning boundary TBD |
| P1-002 | Trial workflow | CR-003 agreed |
| P1-003 | occurrence after cancel | invariant agreed, storage/recurrence key TBD |
| P1-004 | assessment sufficiency | CR-004 replaces gating |
| P1-005 | hypothesis resolution | CR-005 revised by R-002: K threshold for unstarted tasks, consent; wrong-type/hypothesis guard TBD |
| P1-006 | related types | CSAR-005 resolved: Grammar Knowledge→Application and Passive→Active; successor priority, reuse, explicit decline wins, no restart of Mastered |
| P1-007 | CEFR reassess | R-003/CSAR-006: highest higher 100%, retain at 90%, below 90 choose highest lower ≥90, re-attainment 100%, null if none; initial threshold calibration remains |
| P1-008 | roadmap reconciliation | avoid resurrection of wrong/declined tasks; reason/consent guards TBD |
| P1-009 | financial exceptions | founder: refunds/disputes/pricing/provider policy |
| P1-010 | next text before onboarding delivery | CSAR-007: confirmed Core facts prevent repeated actions; Agent final ack bound to existing workflow/message, no other workflow closed; implement typed receipt |
| P1-011 | full roadmap delivery | summary+PDF grouping/retry/final purchase gate |
| P1-012 | deletion final notification/tombstone | protocol/retention/fence TBD |
| P2-001 | calendar timezone/DST | exact recurrence and time storage semantics |
| P2-002 | voice readiness/reconnect cap | Current connection epoch/barrier and pause/resume semantics closed; measured SDK timeout/grace/cap/clock parameters remain implementation/spike |
| P2-003 | score precision | numeric precision, threshold comparison, display rounding |
| P2-004 | alternate Action cycling | recovery when no alternate/repeated failures |
| P2-005 | billing timezone | anchor/day boundary and DST |
| P2-006 | debounce settings | quiet/max, batch size, turn timeout |
| P2-007 | delivery retry/PDF/ack | retry limits, storage, immutable artifact, ack schema |
| P2-008 | Mem0/Langfuse/OpenObserve | deletion/drain, verified access/payload routing and trace policy; R-006 |
| P2-009 | backup/provider retention | purge/tombstones/financial retention |

### 14.1. Сохраняющиеся вопросы v1.1

Exact Goal Map and Topic catalog content; source/consent and exclusion-reason persistence; storage of Telegram fallback; target≤current goals; regular reschedule/overrun; revised roadmap delivery policy; exact public routes/auth and wire schema. Grammar/Vocabulary successor, explicit-decline precedence, Mastered reuse and Grammar-only prerequisite guards are closed by §5.3/§5.5; CEFR transition rules are closed by §5.7. Do not reopen these as product choices during implementation. Catalog migration mechanics are deferred at the user's direction, with the principle of no CEFR downgrade solely from catalog edits. Resolve only details needed by the current product flow; do not add hypothetical future processes.

### 14.2. Дополнительные открытые вопросы после R-001–006

| Область | Что остаётся определить | Где закрывать |
|---|---|---|
| Observation semantics | Implement committed source contract §10.4 and episode dedup/order; verify available stage/interrupt/STT mapping. Avoidance vs valid alternative remains rubric work; no fifth outcome | CF-005, SPIKE-002/004 |
| Initial Assessment | Evidence sufficiency and self-report provenance, conflicting findings, fallback ready/initialization atomicity; no fabricated data | SPIKE-002 / contract freeze |
| Knowledge lifecycle | Experimental K coefficients/precision; implement accepted Start/source/fence protocol §§10.3–10.4. Retained explicit Known Task proposal timing, restore reasons and wrong-type rules use existing consent constraints | Calibration and current-flow contract implementation; no new phase engine |
| Knowledge outside roadmap | Unknown/Not Known outside necessary scope/declined; no P=0 inference of Known; periodic check of rarely used Known topics deferred | Product decision if needed |
| Roadmap / catalog | Content catalog/applicable Problem Types, Core/Elective definitions and physical representation of required abilities; apply closed Grammar-only prerequisite and both successor rules (§5.3/§5.5) | Catalog and shared contract; no new successor/consent choice |
| Deterministic CEFR | Initial threshold calibration 90–95% and physical nullable/provenance DTO; current-null is not A1. Forecast uses confirmed inputs or returns unavailable with reason. Transition rules closed in §5.7; catalog migration mechanics deferred | SPIKE-002 and implementation; no repeated user architecture choice |
| Testing | Reproducible Testcontainers for component integration and Compose product slice per SP-04 TEST-ADR-017; Judge model/rubric, dataset/evaluation acceptance thresholds, CI modes and budget remain implementation/calibration details | R-005 / CORE-SPIKE-002/004, SP-01 ADR-010, SP-04 TEST-SPIKE-004 |
| Unified Observability | Docker log collection, SDK support/OTLP mapping, Span Links and shared Trace ID, no duplicated Generation, redaction/export isolation, actual APIs/CLI, pinned versions, resource limits | Deferred integration tasks, R-006.7 B |
| Production diagnostics & retention | Enforce actual diagnostic-only permissions, permitted payload policy, deletion/non-resurrection, retention and backup/provider constraints, local log rotation | Verify before production payload capture/access |
| Observability sequencing | Detailed backlog task split and IDs, final integration/release DoD; no mandatory upfront unified spike or per-feature instrumentation gate | Separate post-main implementation tasks |

No new autonomous decisions by coding-agents for these unresolved rules. In particular, do not implement a unified Mastery Score, a third absence/avoidance accumulator, regular LLM CEFR reassessment, automatic production alerts, a custom telemetry framework or unlimited production operational access. These were rejected, deferred or superseded during review. All illustrative IDs, JSON fields, thresholds and command names are subject to typed contract verification where not explicitly agreed.
<a id="section-15"></a>
## 15. Decision Traceability

### 15.1. CORE-ADR register (reconstructed paraphrases)

The first 100 IDs preserve the coverage of the available decision summary. They are not verbatim ADR texts. Status default agreed in discussion; later overrides identified explicitly. Section references point to consolidated effective semantics.

| ID | Effective decision / supersession | Section |
|---|---|---|
| CORE-ADR-001 | Модульный монолит Go | §2 |
| CORE-ADR-002 | Модули по бизнес-областям | §2 |
| CORE-ADR-003 | Core определяет учебное действие; Agent взаимодействие | §2 |
| CORE-ADR-004 | Каждый сервис вызывает LLM в своей области; deterministic first | §2 |
| CORE-ADR-005 | API+Worker+PostgreSQL queue | §2 |
| CORE-ADR-006 | Use cases и прямые вызовы, без event bus | §2 |
| CORE-ADR-007 | Собственный Student ID | §3 |
| CORE-ADR-008 | Минимальный структурированный профиль | §3 |
| CORE-ADR-009 | Одна актуальная цель и история | §3 |
| CORE-ADR-010 | Крупные вычисляемые lifecycle stages, независимые факты | §3 |
| CORE-ADR-011 | Объединён с 010: не отдельная state machine | §3 |
| CORE-ADR-012 | Структурированные данные ученика | §3 |
| CORE-ADR-013 | Единая операция Student Context, не persisted snapshot | §3 |
| CORE-ADR-014 | Единая Lesson с типом Trial/Regular | §4 |
| CORE-ADR-015 | Свободный выбор времени Trial; Regular ограничен CF-003 | §4 |
| CORE-ADR-016 | Материализация расписания: один ближайший урок (CF-003 supersedes horizon) | §4 |
| CORE-ADR-017 | Business/technical statuses separate; explicit pre-start End Cancelled, startup failure Interrupted, post-start deterministic outcomes from Core start and runtime facts | §4, 10.1 |
| CORE-ADR-018 | Join window −5/+15; Media First, current connection_epoch, two-sided Core barrier, persisted start ACK before timer/greeting; resume without new business start | §4 |
| CORE-ADR-019 | Перенос/отмена/recovery; повтор Trial только если не состоялся (CR-004 supersedes insufficiency) | §4 |
| CORE-ADR-020 | Завершение Lesson независимо от анализа | §4 |
| CORE-ADR-021 | Единый Lessons module | §4 |
| CORE-ADR-022 | Стабильные типы в Go, контент отдельно | §5 |
| CORE-ADR-023 | Topics разделены по конкретным способностям CEFR | §5 |
| CORE-ADR-024 | Prerequisites внутри Skill; Grammar: Knowledge Known достаточно для допуска следующей Topic, Application параллельно; полный Topic Known всё ещё требует обе способности; Vocabulary guard не ослабляется (CSAR-005) | §5 |
| CORE-ADR-025 | Student+Topic+Problem Type; атомарность CR-006, Knowledge Status R-002.3; подтверждены Grammar Knowledge→Application и Passive→Active с guard отказа | §5 |
| CORE-ADR-026 | Knowledge Status по Student+Topic+Problem Type, four statuses; initial Known assumptions below reference CEFR (R-002.3/002.5) | §5 |
| CORE-ADR-027 | Стабильная Task identity, reopen/restore без дублей; phase changes R-002.4 | §5 |
| CORE-ADR-028 | Детерминированные педагогические соответствия | §5 |
| CORE-ADR-029 | Стандартные планы per Problem Type, не LLM; CR-002/006 | §5 |
| CORE-ADR-030 | Стабильные IDs, snapshot плана, без version engine | §5 |
| CORE-ADR-031 | R-001A: Observations only structured evidence, five fields/four outcomes; Core computes P/K and decisions | §5.2–5.4 |
| CORE-ADR-032 | Concrete Action Start committed/ACK before presentation, result tied to accepted attempt/source; S/progress sync, P/K async with phase exclusivity | §5.2–5.4, 10.4 |
| CORE-ADR-033 | Классификация по существующим Topic/Problem catalogs; no fabricated IDs; separate IA findings | §5.2–5.4 |
| CORE-ADR-034 | Фоновый анализ по terminal lesson, transcript from Agent; select process by lesson type | §5.2–5.4 |
| CORE-ADR-035 | P threshold → Not Known + candidate; repeat manifestation and consent; CR-006 exception; K confirmation separately R-002 | §5.2–5.4 |
| CORE-ADR-036 | SUPERSEDED common Trial/Regular analysis and LLM reassessment: independent IA for Trial, Observations only Regular (R-001B/002.5), deterministic CEFR R-003 | §5.2–5.4 |
| CORE-ADR-037 | Knowledge Status updated per atomic ability by initial findings/assumptions, P/K thresholds, Mastered; no evidence means no change (R-002) | §5.2–5.4 |
| CORE-ADR-038 | Typed validation, idempotent atomic application, chronological evidence and phase boundaries R-001/R-002.4 | §5.2–5.4 |
| CORE-ADR-039 | CR-004 no sufficiency gate; R-002.5 diagnostic reference and deterministic initial CEFR; no invented findings | §5.2–5.4 |
| CORE-ADR-040 | Roadmap как ordered view Tasks, не сущность | §5.3 |
| CORE-ADR-041 | LLM только relevance/problem inference; Core generation | §5.3 |
| CORE-ADR-042 | Полный путь: necessary Core and High-relevance Elective; all required Unknown/Presumed Not Known/Not Known; Known omitted by default, consent exceptions R-002 | §5.3 |
| CORE-ADR-043 | Prerequisites → CEFR → relevance → stable tie-break | §5.3 |
| CORE-ADR-044 | Reconcile existing Tasks; CR-005 revised by unstarted Knowledge Score and explicit-consent rules R-002 | §5.3 |
| CORE-ADR-045 | Current Task/next step динамически, без persisted Lesson Plan | §5.3 |
| CORE-ADR-046 | Reference hours и intensity; без homework; deterministic CEFR recalculation R-003 | §5.3 |
| CORE-ADR-047 | Started/last practiced Task priority, explicit switch | §5.4–5.6 |
| CORE-ADR-048 | Typed Start/Action Result, idempotency and atomic progress; Start at entry to ready Action, not selection/preparation; ACK proves no delivery/progress | §5.4–5.6, 10.4 |
| CORE-ADR-049 | Core immediate transition; Mastered→Known, reset P, priority successor for Grammar/Vocabulary with reuse/decline/Mastered guards, deterministic CEFR | §5.4–5.6 |
| CORE-ADR-050 | Recovery, temporary skip, partial restart previous stage | §5.4–5.6 |
| CORE-ADR-051 | Exclude preserving history; threshold K only unstarted, explicit consent guard; reopen mastered full plan (R-002.4) | §5.4–5.6 |
| CORE-ADR-052 | Wrong Problem Type replace/reuse, без переноса прогресса | §5.4–5.6 |
| CORE-ADR-053 | Decline suppress until student initiative | §5.4–5.6 |
| CORE-ADR-054 | Homework deferred, вне MVP | §5.4–5.6 |
| CORE-ADR-055 | Homework-related flow/forecast deferred, вне MVP | §5.4–5.6 |
| CORE-ADR-056 | Месячная подписка | §6 |
| CORE-ADR-057 | Один тариф | §6 |
| CORE-ADR-058 | Paid period вычисляет entitlement | §6 |
| CORE-ADR-059 | Без лимита уроков | §6 |
| CORE-ADR-060 | Лимиты неприменимы, нет consumption | §6 |
| CORE-ADR-061 | Автопродление | §6 |
| CORE-ADR-062 | Единый Billing module, Telegram free | §6 |
| CORE-ADR-063 | Webhook prod, long polling local | §7 |
| CORE-ADR-064 | Durable intake, debounce, serialized turns, accumulated messages V2 | §7 |
| CORE-ADR-065 | Service messages Core, dialogue Agent | §7 |
| CORE-ADR-066 | Durable delivery, retry same response | §7 |
| CORE-ADR-067 | Reminders planned on lesson creation | §7 |
| CORE-ADR-068 | Mini App initData verification B1 | §7 |
| CORE-ADR-069 | Mini App только voice call | §7 |
| CORE-ADR-070 | Одна schema core | §8 |
| CORE-ADR-071 | Students + Learning Goals | §8 |
| CORE-ADR-072 | Topic Map Git → PostgreSQL | §8 |
| CORE-ADR-073 | Triple-key Knowledge Status + mutually exclusive P/K and stage progress; K in existing task model, exact physical fields TBD (R-002) | §8 |
| CORE-ADR-074 | Tasks + Stage Attempts + Action Results; actual first-action boundary, stage/metric transitions R-002.4 | §8 |
| CORE-ADR-075 | Единый lesson_analyses with mutually exclusive initial_assessment/observations results; no regular LLM cefr_update (R-001/R-003) | §8 |
| CORE-ADR-076 | Lessons + Regular Schedules | §8 |
| CORE-ADR-077 | Subscriptions + Payments | §8 |
| CORE-ADR-078 | Telegram Updates + Deliveries | §8 |
| CORE-ADR-079 | PostgreSQL Queue + idempotency_records | §8 |
| CORE-ADR-080 | Предметная история, constraints, transactions | §8 |
| CORE-ADR-081 | OpenAPI в Git | §10–11 |
| CORE-ADR-082 | HTTP API + LiveKit events | §10–11 |
| CORE-ADR-083 | Typed operations including action start/source, runtime fence registration/renewal/release and consent/exclusion; shared semantic contract §§10.0–10.4, exact wire schemas pending | §10–11 |
| CORE-ADR-084 | Core Worker ждёт Agent API; V2 text after voice | §10–11 |
| CORE-ADR-085 | Agent owns Voice Session, Core business lesson | §10–11 |
| CORE-ADR-086 | Atomic progress + Next Step + Knowledge Status/CEFR on Mastered; no stale metrics | §10–11 |
| CORE-ADR-087 | Durable independent jobs | §10–11 |
| CORE-ADR-088 | Core recipient fence with trusted epoch/lease deadline under row lock; O2 chronological analyses and source/phase guards; Agent still owns gate/media handover | §10.3–10.4, 11 |
| CORE-ADR-089 | Recovery rules, D1 except for single-attempt text MVP (TG-06), started lesson may finish | §10–11 |
| CORE-ADR-090 | Private network, s2s auth, coordinated deletion incl. telemetry policy; production diagnostic access only by R-006.7 | §10–11 |
| CORE-ADR-091 | Идиоматичный Go | §12–13 |
| CORE-ADR-092 | Модульная организация кода | §12–13 |
| CORE-ADR-093 | pgx + sqlc + Goose | §12–13 |
| CORE-ADR-094 | River после SPIKE-001 | §12–13 |
| CORE-ADR-095 | Chi + oapi-codegen | §12–13 |
| CORE-ADR-096 | Тонкий LLM Client, separate IA/Observations schemas, structured validation and shared telemetry R-001/R-006 | §12–13 |
| CORE-ADR-097 | API и Worker из общей codebase | §12–13 |
| CORE-ADR-098 | Unified slog/logging + OTel Collector + OpenObserve + Langfuse; JSON, W3C, 100% sampling, retention, privacy and diagnostic access R-006 | §12–13 |
| CORE-ADR-099 | Unit/Integration/Contract/E2E + component/system LLM Evaluations with deterministic validation + separate Judge; Git datasets and rubrics R-005 | §12–13 |
| CORE-ADR-100 | Spikes and DoD; provider payments founder-owned; R-006.7 B deferred observability tasks and final verification, no mandatory upfront unified spike | §12–13 |
| CORE-ADR-101 | [TG-19](https://app.notion.com/p/442045c3d57681839c51c762cb3bcb74) · Входы Core и границы транзакций, принято | §12 |

### 15.2. CR register

| ID | Agreed outcome | Overrides / applies to |
|---|---|---|
| CR-001 | No vacuous truth; CSAR-005: Grammar prerequisite fulfilled by Knowledge Known, Application parallel; other Skills retain full-Topic guard, and all-Mastered fallback requires coverage of every applicable ability with Known; absent/declined Task is not evidence | ADR-024, CF-006/007 |
| CR-002 | Six fixed Learning Plans, mandatory stages and weights; grammar revised by CR-006 | ADR-028/029, CF-008 |
| CR-003 | Trial 20/15, five stages; no mandatory sale, roadmap after call | SP-01 §5.4, CF-004/005/006 |
| CR-004 | One occurred Trial; fallback factual→self-report→Telegram→A1; incomplete assessment not blocking | ADR-019/039, CF-005/006/011 |
| CR-005 | Bidirectional roadmap update preserved; R-002 replaces unstructured exclusion with K threshold before first action, explicit consent required for agreed task | ADR-037/044/051/052, CF-005/009/010 |
| CR-006 | Atomic Grammar and Vocabulary pairs; automatic priority successor Knowledge→Application / Passive→Active, reuse progress, explicit decline wins, no automatic restart of Mastered (CSAR-005) | ADR-025/029/049/053, CF-008/009, CR-002 |
| CR-007 | SUPERSEDED regular LLM CEFR update → R-003 deterministic coverage, forecast update and no full roadmap rebuild solely from level remain | ADR-036/046, CF-005/010 |

### 15.3. Superseded baseline rules

- v5.5 Trial 30 min / 20 English → 20/15 and five stages (CR-003); no mandatory regular lesson pitch during call.
- Trial repeated for insufficient diagnosis → only if not actually started (CR-004).
- Assessment completeness gates Roadmap/purchase → provisional estimate allowed; target agreement and delivery still required.
- Free booking for regular lessons / multi-occurrence rolling horizon → fixed recurrence, one nearest regular lesson (CF-003).
- Agent-produced Observations or in-call analytical LLM → Core postlesson evidence extraction; typed Action Results sync.
- Stage Score computed after lesson → sync action outcome; postlesson doesn't recalculate it.
- Flexible generated Learning Plans → deterministic snapshot per Problem Type.
- Grammar Knowledge includes Conversation and Grammar Application includes Exercises → atomarity CR-006.
- Prior numeric stage fully reset on recovery → partial reset (old+50)/2; failed stage reset 50, whole-plan reopen baseline.
- Homework and related forecast/model → deferred, excluded MVP.
- CEFR only after Trial → CR-007 regular reassessment → SUPERSEDED by R-003 deterministic coverage; no regular LLM CEFR output.
- Observations also on Trial / combined LLM output → independent Initial Assessment on Trial, Observations only Regular (R-001B/R-002.5).
- Knowledge Status per Topic, Mastered not Known → triple-key Knowledge Status, Mastered sets Known for own atomic ability (R-002.3).
- Problem Score alone outside task / free-form LLM knowledge exclusion → exclusive P/K/S lifecycle and threshold-based exclusion of unstarted tasks, consent rule (R-002.1–002.4).
- Unknown may be omitted from needed roadmap → include all required Unknown/Presumed Not Known/Not Known; lower-level initialization Known based on diagnostic reference with evidence overrides (R-002.5).
- One unified Mastery Score or parallel P and K → rejected; no additional avoidance accumulator.
- Initial CEFR from LLM directly → reference estimate for initialization; assign maximum qualifying level by coverage (R-003).
- Standalone backend-specific telemetry → unified OTel/OpenObserve/Langfuse, JSON stdout and common trace standard (R-006).
- Suggested separate Compose stacks, automatic alerts, unrestricted operational access, mandatory upfront Observability Spike/per-feature integration → unified Compose, manual monitoring, diagnostic access only by default, dedicated post-main tasks (R-006.1/006.6/006.7).
- Exclude only hypothesis Tasks → CR-005 factual disproof regardless initial classification.

### 15.4. R register — согласованные решения редакции v1.2

Ниже — effective decisions, не новая независимая нумерация CORE-ADR. Старые IDs сохранены для ссылок backlog. Варианты, заменённые позднейшими уточнениями, не действуют параллельно. Таблица фиксирует все явно выбранные ответы, включая исключения из предыдущего baseline.

| Decision / answer | Effective decision | Sections |
|---|---|---|
| R-001A OBS-Q01 A | Observations LLM возвращает evidence only; Core принимает решения | §5.2.1–2 |
| OBS-Q02 A | Transcript, metadata, catalogs, action results; no current knowledge/scores/goal/CEFR/history | §5.2.1 |
| OBS-Q03 A | Отдельный значимый эпизод по способности, не aggregate | §5.2.2 |
| OBS-Q04 A | Five fields topic_id/problem_type/outcome/evidence_message_ids/reason; four outcomes, no neutral in Observations | §5.2.2 |
| R-002.1 | Three phases: P without task, K unstarted task, S/progress started task; no parallel P/K or during started task; rejected unified Mastery Score | §5.4 |
| R-002.2 KS-Q01 A | K starts 0, nonlinear accumulation, experimental coefficients/threshold | §5.4.2 |
| KS-Q02 B | Self-correction neutral in K; assisted neutral | §5.4.2 |
| KS-Q03 A | Check K threshold after processing all lesson evidence for ability | §5.4.2 |
| R-002.3 TK-Q01 A | Knowledge Status on Student+Topic+Problem Type | §5.1 |
| TK-Q02 A | Mastered automatically sets Known for own atomic ability | §5.1, 5.6 |
| TK-Q03 A | P threshold Not Known; K threshold Known; retain previous state otherwise | §5.4 |
| R-002 subsequent clarification | All required Unknown, Presumed Not Known, Not Known in roadmap; Known out by default; no additional absence metric, avoidance exact contract open | §5.3–5.4 |
| R-002.4 MT-Q01 A | Reset to own initial values, no score transfer | §5.4.3 |
| MT-Q02 A + CSAR-004 | Core ACK at entry into a concrete ready Action before presentation; no start on read/preparation, no delivery/progress inferred from ACK; same-attempt resume | §5.4.3, CF-008, 10.4 |
| MT-Q03 B | Auto-exclude unstarted automatic task; explicitly agreed only after consent; Known independent | §5.4.2 |
| MT-Q04 A | Current phase + evidence source time; no old evidence applied to new phase | §5.4.3, 11.3 |
| R-002.5/R-001B IA-Q01 A | LLM initial Knowledge Findings, Core validation and initialization | §5.2.3–4 |
| IA-Q02 B | All lower than diagnostic reference level assumed Known, evidence overrides; same/higher individual | §5.2.4 |
| IA-Q03 A | Initialize scores from zero; no duplicate Trial evidence | §5.2.4 |
| IA-Q04 text overrides selected B | Separate Initial Assessment and Observations processes, own contracts/prompts; latest consolidated path Trial only IA, Regular only Observations | §5.2 |
| R-003 CEFR-Q01 A | Topic mastered iff all applicable abilities Known | §5.7.1 |
| CEFR-Q02 A | Core Topics only, electives excluded from coverage | §5.7.1 |
| CEFR-Q03 B + clarification | Initial 90–95% experimental, new level 100% | §5.7.2 |
| CEFR-Q04 A | Current CEFR attained level, not next study level | §5.7.2 |
| CEFR-Q05 B | Independent levels, lower gap does not automatically block higher level | §5.7.1 |
| CEFR-Q06 B | Initial computed highest level meeting initial coverage threshold, not direct LLM assignment | §5.7.2 |
| CEFR-Q07 B + CSAR-006 | Retain at ≥90%; below 90 choose highest lower level at ≥90, or null; re-attainment at 100%; initial threshold remains independently experimental | §5.7.2 |
| CSAR-005 user clarification | Explicit decline blocks automatic successor; Grammar prerequisites require Knowledge Known only; Passive→Active confirmed with priority, reuse and no Mastered restart; Vocabulary prerequisites unchanged | §5.3–5.6 |
| CSAR-006 user clarification | Highest higher level at 100%; demote below 90 to highest lower ≥90; re-attain at 100%; initial threshold 90–95 calibration; no downgrade solely from Topic Map changes, migration mechanics deferred | §5.7–8 |
| R-004 | Editorial grouping of CF-001–015 Mermaid sequence diagrams by product steps, not new business rules | §9 |
| R-005 TEST-Q01 A | Existing production validation + deterministic assertions + LLM-as-a-Judge | §13.8 |
| TEST-Q02 C | Coding agent runs/diagnoses, separate LLM via API judges | §13.8.4 |
| TEST-Q03 A | Component + System Evaluation | §13.8.5 |
| TEST-Q04 A | Versioned Git datasets/rubrics with human-reviewed references | §13.8.6 |
| R-006.1 OBS-STACK-Q01 A | OpenObserve backend | §13.2 |
| OBS-STACK-Q02 A | Single OTel Collector | §13.2 |
| OBS-STACK-Q03 A | APIs/CLI/minimal scripts/AGENTS.md, no MCP | §13.7 |
| OBS-STACK-Q04 B | One Docker Compose | §13.9.1 |
| R-006.2 TRACE-Q01 A | Separate trace per execution, not whole lesson | §13.3.1 |
| TRACE-Q02 A | W3C Trace Context standard | §13.3.2 |
| TRACE-Q03 A | New trace per job attempt, Span Link to enqueue | §13.3.3 |
| TRACE-Q04 A | Existing business IDs, no new global correlation ID | §13.3.2 |
| TRACE-Q05 A | Shared Trace ID OpenObserve/Langfuse | §13.3.5 |
| TRACE-Q06 A | 100% initial sampling incl. production, bounded best-effort | §13.3.5 |
| R-006.3 LOG-Q01 A | Unified JSON stdout, Collector collection | §13.4.1 |
| LOG-Q02 A | Stable event + English message and event | §13.4.1 |
| LOG-Q03 A | DEBUG dev/test, INFO prod, configurable | §13.4.2 |
| LOG-Q04 A | Error logged by decision/handling boundary | §13.4.3 |
| LOG-Q05 A | Automatic trace/span context enrichment | §13.4.2 |
| LOG-Q06 A | App + Collector filtering; protected Langfuse payloads only | §13.4.4 |
| R-006.4 LLM-OBS-Q01 A | Generation per actual model call incl. retries | §13.5.1 |
| LLM-OBS-Q02 A | Git prompt authority, versions/hashes in telemetry | §13.5.3 |
| LLM-OBS-Q03 B | Permitted prod input/output after verified access/retention/deletion policy | §13.5.4 |
| LLM-OBS-Q04 A | Latency/usage/cost where available | §13.5.5 |
| LLM-OBS-Q05 A | Git/harness authority; Langfuse visualization | §13.5.6 |
| LLM-OBS-Q06 A | No automatic production Judge in MVP | §13.5.6 |
| R-006.5 BO-Q01 A | Existing logs, traces, Langfuse, domain history only | §13.6 |
| BO-Q02 A | Rule, reason, source, before/after, outcome | §13.6 |
| BO-Q03 A | INFO significant decisions, DEBUG calculations | §13.6 |
| BO-Q04 A | Business Diagnosability and instructions; implementation timing narrowed by INFRA-Q06 B | §13.6, 13.10 |
| R-006.6 CAD-Q01 A | Makefile, existing CLI/API/minimal scripts | §13.7 |
| CAD-Q02 A | Reports with business IDs and available Trace IDs | §13.7 |
| CAD-Q03 A | Unified AGENTS.md guidance and service references | §13.7 |
| CAD-Q04 B | Include production diagnostic access, narrowed by INFRA-Q04 A | §13.9.4 |
| R-006.7 INFRA-Q01 A | 14d logs/traces/LLM, 30d metrics, 90d reports, bounded local logs | §13.9.2 |
| INFRA-Q02 A | Infrastructure/Application/LLM/Business metrics and minimal dashboards | §13.9.3 |
| INFRA-Q03 B | Manual monitoring; no automatic alerting in current scope | §13.9.3 |
| INFRA-Q04 A | Production diagnostic access, operational changes separate authorization | §13.9.4 |
| INFRA-Q05 A | Best-effort telemetry, bounded resource/retry, app not blocked | §13.9.4 |
| INFRA-Q06 B | Separate Observability work after main implementation; no approved mandatory upfront unified spike/per-feature integration; final architecture verification remains required | §13.10 |

### 15.5. Source references

1. `Speaky_AI_Agent_Service_Architecture_v2.1(2).md`, 4 December 2026: §§1–3 boundaries, §5.4 workflows, §§6–8 context/tools/memory, §9 data ownership, §10 EF-001–006 (especially §10.5), §11 reliability, §12.2 API, §13 ADR-010, §14 open decisions.
2. `Speaky_Personalized_Learning_v5_5(5).md`: §§2–6 skill/topic/problem/roadmap, §7 trial (superseded), §§8–10 task/lesson/observations, §§11–13 mathematical formulas, §16 teaching content; §17 homework deferred. Older rules applied only when compatible with the later decisions.
3. SP-02 conversation: CORE-ADR-001–100, CF-001–015, CR-001–007 as available in discussion and retained summaries. Full original ADR/CF register not independently available; exact reconciliation against it remains a final review requirement.
4. `SP-02_Speaky_Core_Architecture_v1.1.md`: exact base document for this revision, 1591 lines; unmodified subject areas retained, impacted sections reconciled.
5. Subsequent SP-02 v1.1 review conversation: explicit approvals OBS-Q01–04, R-002.1, KS-Q01–03, TK-Q01–03, MT-Q01–04, IA-Q01–04 with textual clarification, CEFR-Q01–07, R-004 editorial grouping, TEST-Q01–04, OBS-STACK/TRACE/LOG/LLM-OBS/BO/CAD/INFRA decisions. Latest approved answers prevail; §15.4 records them.

**Final status:** 100 CORE-ADR, 15 CF, 7 CR и R-001–006 сохранены с явными уточнениями v1.3 по Cross-Specification Review. Закрыты описанные продуктовые ветки и семантика общих voice/fence/action-start контрактов; реализация, exact wire/OpenAPI freeze, Technical Spikes, automated tests и actual provider/SDK compatibility не выполнены этой редакцией. Notion и Implementation Backlog не менялись. Исходные версии сохранены, новая редакция согласуется с соседними SP-01–04. Не превращать оставшиеся SHOULD/TBD/EXPERIMENTAL в MUST и не возвращать закрытые правила на повторный архитектурный выбор.


### 15.6. История редакций

Редакция расширяет объяснения, диаграммы, примеры и навигацию. Исходные требования v1.0 сохранены; новые схемы являются иллюстрациями, а не новыми ADR. Полный первичный реестр ADR всё ещё требует независимой сверки. Проверка реализации и визуальный рендер Mermaid не выполнялись; диаграммы подготовлены как Markdown source.

**v1.2 (историческая редакция):** §5 rewritten for R-001–003; §8 data updated without new domain tables; §9 all 15 sequence diagrams grouped in product phases, affected CFs updated; §10 compatibility/API, §11 phase/reliability/deletion, §12 sequencing and §13 expanded per R-005/R-006; §14 open questions and §15 decision traceability updated. Billing, core scheduling, Telegram delivery, identity, architecture ownership, stable Learning Plans and recovery formulas retained except explicitly affected references. Illustrative proposals and open edge cases explicitly marked. No code, migrations, production tests or implementation spikes executed in this editorial work.


**v1.3 — Cross-Specification Review:** согласованные уточнения CSAR-005/006 интегрированы в Learning Engine, CF, Data Model и decision registry. Grammar Knowledge-only prerequisite не расширен на Vocabulary; полный Topic mastery не изменён. Технические voice/fencing/action-start контракты конкретизированы в общей редакции SP-01–04. Wire schema, SDK capabilities, калибровка initial threshold и Spikes требуют реализации и evidence; миграционный механизм Topic Map не добавлен.
