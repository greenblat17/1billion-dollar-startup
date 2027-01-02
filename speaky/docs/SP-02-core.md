# Speaky Core
## Architecture Specification v2.0 — Product Specification v6.0 alignment

**Редакция:** v1.3 с согласованным перепроектированием Learning Engine по Product Specification v6.0. Voice Lessons — независимая разговорная практика; Grammar/Vocabulary — UI Learning Tasks. Сохраняются незатронутые CORE-ADR, CF, технические контракты voice readiness/End, execution fencing, надёжность, биллинг и инфраструктура.

**Дата:** 2 января 2027 · **Статус:** согласованные продуктовые правила и архитектурное отображение в Core; wire/OpenAPI/DDL, миграция и Technical Spikes подлежат проверке.
**Baseline:** SP-02 v1.3, Product Specification v6.0, Student Assessment & Scoring Model v1.0, Voice Assessment Rubric v1.0; CORE-ADR-001–100, CF-001–015, CR-001–007, R-001–006, CSAR-001–007 в незаменённой части. SP-01 v3.0, SP-03 v2.0 и SP-04 v1.2 синхронизированы с Product v6.0 и этим документом; точные контракты и техническая проверка остаются открытыми.
**Аудитория:** разработчики и coding-агенты Speaky.

### Как читать документ

MUST — решение, согласованное в обсуждении; SHOULD — предложенная реализация; TBD — незафиксированная деталь; SPIKE — проверка гипотезы; EXPERIMENTAL — кандидат числового параметра, не утверждённое окончательное значение; SUPERSEDED — прежнее решение, заменённое последующим. Схемы и названия операций ниже описывают семантику, не утверждённые OpenAPI/DDL. Слова «Engine», «Context», «Roadmap» не подразумевают отдельный сервис или таблицу.

**Приоритет источников:** Product Specification v6.0 и явно согласованные в ней изменения имеют приоритет над прежними Learning Engine решениями. Остальные ADR/CR/CF/R/CSAR остаются в силе. §15 сохраняет исторические формулировки и указывает, какие перестали действовать. MUST обозначает согласованное правило, SHOULD — предлагаемое архитектурное отображение; конкретные wire schemas/DDL не заморожены. Реализация, миграция и Spikes не объявляются проверенными.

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

Speaky — персональный ИИ-репетитор английского языка. Саша — одна логическая персона в Telegram, голосовом звонке и контекстном чате учебного кабинета Mini App. Обычная переписка бесплатна; один состоявшийся бесплатный Trial; регулярные звонки и упражнения требуют оплаченного доступа. Недостаточная диагностика не препятствует выдаче программы.

```mermaid
flowchart LR
 A[Telegram onboarding] --> B[Trial]
 B --> C[Initial observations and voice rubric]
 C --> D[Roadmap + delivery]
 D --> E[Agreed regular schedule + subscription]
 E --> F[Voice lesson]
 E --> U[UI tasks]
 F --> O[Topic observations + voice assessment]
 U --> R[Exercise results]
 O --> K[Student Knowledge and Roadmap]
 R --> K
 O --> S[Student Assessment]
 R --> S
 K --> U
```

MUST: Core определяет авторитетные учебные факты, программу, доступность и вычисления; Agent ведёт живое взаимодействие. Core владеет бизнес-фактами; Agent не придумывает бронирование, уровень, оплату, прогресс. Диалог и бизнес-статусы независимы. Один интерактивный Agent execution на ученика; voice имеет приоритет; разные ученики обслуживаются параллельно. Независимые фоновые аналитические и контентные jobs Core не являются интерактивным Agent execution; их commit проверяет актуальность. Факты сохраняются до подтверждения успеха. Нет cross-schema access; повтор/сбой не удваивает effects. Ученик выбирает любую доступную UI Task либо только разговор; Voice Lessons не блокируются Roadmap, прогрессом или prerequisites.

Вне MVP: расширенный Homework, Listening как отдельный развиваемый и оцениваемый Skill, Reading/Writing, Pronunciation как отдельный skill; несколько тарифов, лимиты количества уроков, произвольные дополнительные регулярные уроки, отдельный Assessment Engine/service, Hypothesis Resolution Engine, Teaching Effectiveness Score, event sourcing, универсальный workflow engine, межсервисная шина, отдельный memory service, собственный media pipeline, multi-agent coordinator. SP-01 сохраняет прочие ограничения. Не добавлять сущности «для будущего».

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

Core — модульный монолит Go с API и Worker из одной кодовой базы. Модули организованы по бизнес-областям: Students, Lessons, Learning (catalog/analysis/knowledge/roadmap/execution/assessment), Billing, Telegram, Notifications. Границы — ownership данных и use cases; прямые типизированные вызовы внутри процесса вместо event bus. Модуль не должен менять чужие таблицы в обход владельца; межмодульные транзакции организует прикладной use case. Названия подпакетов и точные интерфейсы SHOULD.

| Компонент | Ответственность |
|---|---|
| Core API | входящие запросы, авторизация, mutations, контекст, join/end, webhook, сервисные контракты |
| Core Worker | долговечные jobs: text turn, контент UI, проверка открытых ответов, анализ речи, уведомления, доставка, расписание, renewal, удаление |
| Agent API/Worker | text/voice/contextual tutor runtime, admission, workflow, history, prompts, tools, memory, finalization |
| PostgreSQL | схемы core и agent, отдельные роли, транзакционные данные и очереди; pgvector у Agent |
| Mini App | UI звонка и учебного кабинета, initData, join/end, LiveKit, Roadmap/Exercises/Tutor; не хранит авторитетный прогресс |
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
 U[Telegram / Voice / UI Tutor] --> A[Agent SDK]
 A --> R[Response or tool call]
 R --> C[Core validates business action]
 H[Completed transcript] --> W[Core Worker]
 T[Task first open / open answer] --> W
 W --> I[Topic evidence / Voice Rubric / content or answer judgement]
 I --> V[Validate structured result]
 V --> D[Deterministic business rules]
 D --> P[(Learning state)]
```

Agent отвечает за диалог и допустимые tools, Core за структурированную аналитику, подбор релевантности, контент UI и проверку ответов. JSON LLM — ещё не изменение базы. Core проверяет каталоги, источники, схему, принадлежность, допустимость и актуальность, затем сам рассчитывает последствия. Закрытые упражнения проверяются без LLM. Цифры, порядок, статусы и доступность не поручаются модели.

LLM: каждый сервис вызывает модель сам в своей области; Core использует тонкий client и structured output без agent loop; Agent использует SP-01 SDK и диалоговые инструменты. Размещение structured Content Generation и open-answer grading в Core Worker — SHOULD, конкретизация существующего разделения, а не новый отдельный сервис. HTTP в приватной сети с s2s auth, OpenAPI в Git. Очередь PostgreSQL, River после spike. Никаких cross-schema FK/queries.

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
 T --> ST[Exercise Set: five fixed exercises]
 ST --> AR[Exercise Results]
 S --> K[Student Topic Knowledge / Problem Score]
 S --> Q[Criterion Voice Scores]
 AR --> SA[Computed Student Assessment]
 Q --> SA
 L --> LA[Lesson Analysis]
 L -. logical reference .-> V[Agent Voice Conversation]
 S -. logical reference .-> M[Agent Personal Memory]
 T --> RM[Computed Roadmap]
```

Пример: у ученика один Student ID, два проведённых Lesson, одна действующая Learning Goal и несколько задач. Технический reconnect может создать новую Voice Session в Agent, но не нового ученика или новый бизнес-урок. Логические ссылки на Agent не означают внешние ключи между схемами.

Student — собственный стабильный ID, не Telegram ID. Learning Goal — актуальная цель и история; Lesson — одна бизнес-сущность с типом Trial/Regular; Regular Schedule — правило повторения; Topic и форматы упражнения — учебные справочники; Learning Task — работа по одной Grammar/Vocabulary Topic; Exercise Set/Exercise Result — неизменяемый набор и история исполнения; Lesson Analysis — авторитетный валидированный результат постурочной обработки; Student Knowledge — локальный статус/P, Student Assessment — оценка владения на основании критериев речи и самостоятельных результатов; Subscription/Payment — доступ и финансовые факты; Telegram Update/Delivery — надёжный вход/выход. Conversation/Voice Session/Workflow/Memory принадлежат Agent, Core хранит только ссылки. Roadmap, Skill Scores и Overall — вычисляемые представления, не самостоятельные сущности. Student Context — операция чтения, не снимок в таблице.

### 3.2. Регистрация, цель, контекст

Регистрация только `/start`, повтор не сбрасывает данные. Telegram identity уникальна среди действующих студентов. Имя/обращение, timezone, предпочтения, самооценка — структурированные данные, минимальный профиль. Единственное обязательное содержательное поле до Trial — основная цель. Goal Map: стабильная категория из согласованного каталога плюс оригинальная формулировка ученика. Точный каталог категорий в источниках этой консолидации не восстановлен; не придумывать. Target CEFR и deadline могут отсутствовать при регистрации, но целевой CEFR явно согласовывается до генерации Roadmap; интенсивность определяется расписанием. Сохранять цель сразу, уточнять ту же запись при onboarding, новую запись создавать при содержательном изменении цели; параметры корректировать в существующей. Только одна актуальная цель.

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

Student Context возвращает профиль, текущую цель, самооценку, per-skill диагностические ориентиры с источником (nullable), актуальные Criterion/Skill/Overall Scores и CEFR с preliminary/absent признаками, lifecycle, readiness assessment/roadmap, оплаченный доступ, ближайший урок и релевантный учебный контекст: Topic statuses, актуальные Tasks и их прогресс, рекомендуемый доступный Task. Null не A1. Forecast использует подтверждённые входы действующей формулы либо отсутствует с причиной. Context не содержит Agent memory/history. Для UI Tutor отдельная ограниченная проекция Task/Exercise/Theory/result/error/help (§10); Agent добавляет свою память. Актуальность проверяется при mutation, не по старому снимку.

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

Классификация детерминированная по фактам Agent и Core, не LLM (§10.1). Terminal state не переписывается устаревшими callback. Technical recovery не завершает урок преждевременно. Подтверждённые голосовые исходные факты сохраняются независимо от исхода; независимый UI-прогресс не зависит от Lesson. Анализ независим от закрытия урока. Termination reasons сохраняются: workflow_completed, user_ended_call, lesson_time_limit, reconnect_timeout, provider_error, worker_crashed, startup_failed. Обычное истечение Lesson Timer инициирует wrap-up на безопасной границе; оно не означает автоматический Completed. Принудительный hard cap без выполненных обязательных этапов даёт Interrupted. Число для hard cap проверяется исходным spike, новый бизнес-статус не вводится.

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

При наблюдаемой потере готовности Agent приостанавливает генерацию и учебные таймеры, сохраняя elapsed time. Frontend в фоне немедленно прекращает локальную публикацию микрофона/playback и best-effort сообщает `ready=false`; транспортный сбой обнаруживается также существующими SDK/server сигналами. Микрофонный mute не инвалидирует готовность и не останавливает таймер. После foreground/reconnect Core и клиент сверяют Snapshot и восстанавливают барьер; автоматическая замена Voice Session клиентом не вводится. По решению владельца от 02.01.2027 окно восстановления в MVP составляет 60 секунд с первой зафиксированной потери готовности. Повторные события не продлевают окно. Mute его не запускает. Учебный таймер остаётся на паузе, пока обе стороны не восстановят готовность. Проверка на реальном устройстве обязательна и пока не выполнена. Задержки обнаружения и cleanup требуют проверки. Отдельный heartbeat-сервис не добавляется.

End немедленно останавливает локальные mic/playback. Core сохраняет lesson-scoped Stop Intent до public `202 Accepted`, запрещает новые Join/Resume/Ready/start и продолжает завершение независимо от клиента. Старый `voice_session_id` в запросе — диагностическая ссылка: авторизованное намерение закончить этот Lesson относится к его текущему исполнению. Snapshot возвращает `stop_intent {id, accepted_at}` до terminal outcome, поэтому после reload клиент восстанавливает Ending. Точная финализация и исходы — §10.1; намерение не создаёт новый бизнес-статус Lesson.

### 4.4. Workflow продукта

Core предоставляет факты и релевантный учебный контекст, но не обязательный учебный шаг в звонке. Agent Workflow организует естественный разговор и таймеры.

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
 C[Conversation] --> W[Wrap-up]
 W --> O[Async Topic Observations + Voice Assessment]
```

Trial исследует возможности ученика, не является первым полноценным уроком Roadmap. Regular — естественный разговор с адаптацией темы, языка, сложности и темпа. Контекст изученных Topics возможен, но обязательной проверки или Roadmap Practice нет.

Trial 20 минут ориентир: introduction RU около 2 мин (имя/обращение если неизвестно, допускается отказ), conversation EN 15 мин (естественная диагностика, Саша слушатель, адаптация без экзамена), feedback RU около 1 мин (наблюдаемые факты, не выдуманный CEFR), next_steps RU около 1 мин (объяснить последующую оценку и Roadmap, без обязательной продажи/согласования расписания), farewell RU около 1 мин. Последние три интервала мягкие; guard безопасной границы реплики и actual farewell playout — SP-01. После Trial Roadmap всем, после согласования target CEFR, независимо от желания купить. Не проводить UI-упражнения либо обязательную целевую практику в Trial.

Regular: базовая длительность минимум 30 минут (Product v6.0 §9.A). Почти всё время — Conversation, около 2 минут Wrap-up для 30-минутного занятия. Conversation — естественный диалог, не перебивать, исправлять значимые/повторяющиеся ошибки, поддерживать ученика и упрощать при трудностях; краткий разбор помогает продолжать общение, объёмный можно вынести в UI Tutor. Wrap-up: реальные успехи, обратная связь, следующее занятие если известно, прощание; не выдумывать внутренние score. Agent контролирует workflow/таймеры, Core обрабатывает voice evidence после урока. UI Learning Task не является этапом урока; упражнения доступны независимо от звонка. Расширенный Homework — после MVP.

<a id="section-5"></a>
## 5. Learning Engine

### Как устроена образовательная модель целиком

В v6.0 два независимых входа в учебный цикл. Voice Lessons — главный источник свидетельств реального владения языком. UI Exercises помогают целенаправленно работать над Grammar/Vocabulary Topics.

| Представление | Уровень | Что означает |
|---|---|---|
| Student Knowledge | Student × Topic | Knowledge Status и Problem Score |
| Task Progress | Learning Task | Сколько из 5 фиксированных упражнений пройдено |
| Student Assessment | Student × Criterion / Skill / Overall | Оценка речи + ограниченная прибавка за UI-упражнения |

```mermaid
flowchart TD
 G[Goal + catalog] --> R[Roadmap]
 R --> T[Grammar/Vocabulary Task]
 T --> U[Fixed exercise set + tutor]
 U --> E[Exercise results]
 E --> P[Task progress]
 P -->|5 of 5| K[Known / P=20]
 E --> B[Exercise Bonus]
 V[Voice lesson] --> O[Topic Observations]
 O --> K
 K --> R
 V --> A[Voice Assessment Rubric]
 A --> Q[Smoothed Criterion Voice Scores]
 Q --> S[Skill / Overall / CEFR]
 B --> S
```

Нет отдельных Problem Types, K, Stage Score, обязательных Learning Plans, этапов recovery или successor Grammar Knowledge→Application / Passive→Active. Эти решения SUPERSEDED. Core не оценивает уровень из процента освоения каталога. Speaking не имеет Topic Tasks в MVP, Listening/Reading/Writing — после MVP.

### 5.1. Справочники и модель знаний

| Справочник | Правила |
|---|---|
| Skill Map | Grammar, Vocabulary, Speaking в оценке; остальные навыки — целевая концепция |
| Topic Map | Stable Topic ID, skill, CEFR, title, description/ability, Core/Elective, stable order; активный каталог из Git с версией. Для Tasks только Grammar/Vocabulary |
| Prerequisites | Обязательные связи внутри одного Skill, без циклов/self links, validate catalog at load; guard = Knowledge Status Known |
| Goal Map | Сохранённые категории целей и оригинальная формулировка ученика |
| Exercise formats | Grammar: Multiple Choice, Fill in the Blank, Sentence Correction, Sentence Construction, Translation; Vocabulary: Meaning Recognition, Word Recall, Fill in the Blank, Contextual Use |
| Voice Assessment Rubric | Versioned normative 10 criteria × 7 levels × 3 mastery degrees, Product v6.0 Appendix A; в Git, согласованная версия целиком; не создавать отдельный score pronunciation |

Ключ Student Knowledge — (student_id, topic_id). Одна Topic, один status, один P; нет разных способностей-сущностей для знания/применения и passive/active. Начальные значения Known 20, Unknown 50, Presumed Not Known 65, Not Known 80. Sparse representation допустима, если отсутствующая запись однозначно означает Unknown/P=50 и не затирает инициализацию. Храним основание (initial finding, diagnostic assumption, voice evidence, task completion), source identity, timestamp, boundary последнего завершения. Known после Task Completion — рабочая гипотеза, не доказанная речь.

### 5.2. Аналитические процессы: Topic Observations и Voice Assessment

Core после состоявшихся Trial и Regular получает один immutable LessonResults + source cutoff (§10.1). На Trial Initial Assessment состоит из Topic Findings и Voice Assessment; на Regular — Topic Observations и Voice Assessment. Это отдельные типизированные семантические контракты и prompts, один логический accepted analysis на Lesson, никаких дополнительных начислений при retry. Не анализируем материал несостоявшегося урока; при непригодных данных возвращаем пустые observations/Insufficient Evidence. Не блокируем release Agent, следующий урок, чат или построение Roadmap из известных данных.

#### 5.2.1. Observations — входной контракт

| Поле | Тип / семантика |
|---|---|
| lesson | lesson_id, lesson_type, duration_seconds, transcript_complete, immutable source_result_id/cutoff |
| transcript | ordered committed messages обоих участников: message_id, conversation_id, sequence_no, role, text, occurred_at, workflow stage, доступные interruption/playout/STT признаки |
| topic_map | Допустимые Grammar/Vocabulary Topics из версионированного каталога: id, skill, CEFR, name, description |

Не передаём текущие оценки, статусы, Roadmap, Task Progress, цели и прошлые выводы в evidence extraction: они не должны подталкивать модель к ожидаемому результату. Наличие задачи не меняет интерпретацию речи. Повторение готового образца не является независимым успехом; естественный вопрос собеседника не является подсказкой.

#### 5.2.2. Observations — выходной контракт

```json
{
  "observations": [
    {
      "topic_id": "grammar.present_perfect",
      "outcome": "independent_success",
      "evidence_message_ids": ["msg-101", "msg-102"],
      "reason": "The student independently described a life experience."
    },
    {
      "topic_id": "grammar.past_simple",
      "outcome": "error",
      "evidence_message_ids": ["msg-103", "msg-104"],
      "reason": "Present tense used for a completed past event."
    }
  ]
}
```

| Outcome | Значение |
|---|---|
| independent_success | Самостоятельное корректное применение в подходящем контексте |
| error | Значимая ошибка без самостоятельного исправления |
| self_corrected | Ученик самостоятельно заметил и исправил ошибку |
| assisted | Ответ после содержательной поддержки |

Один значимый эпизод по Topic — одно наблюдение; ошибку и последующий исправленный ответ не считать дважды. Отсутствие возможности, неоднозначность, технические артефакты и нерелевантные эпизоды опускаются, neutral не нужен. Сам факт отсутствия конструкции не ошибка; допустимая другая формулировка не является неуспехом. Core проверяет schema, ID, outcome, learner contribution, реальные evidence references внутри immutable cutoff, порядок, duplicates. Logical identity SHOULD derive from lesson/source range + topic, а не произвольного id модели. Дубликаты одной попытки не начисляются повторно; конфликтующие классификации требуют bounded retry/validation. LLM не возвращает P, изменение Knowledge Status, Task/CEFR mutations.

#### 5.2.3. Initial Assessment — Topic Findings и Voice Assessment

Initial Topic Findings — независимый структурированный вывод по конкретным Grammar/Vocabulary Topics, с source evidence/reason; permitted status Known, Not Known, Presumed Not Known, Unknown (если информации недостаточно). Не объявлять весь каталог проверенным, не выдумывать evidence или уровень. Self-report может быть обозначенным предположением, прямое наблюдение речи приоритетнее. Вход: immutable Trial transcript, каталог, ограничения диагностики, отдельно обозначенная самооценка и контекст исходной цели при необходимости. Оценка Voice использует тот же нормативный rubric и текущие свидетельства, что Regular, не self-reported CEFR и не предыдущие scores. Voice rubric contract — §5.7.

```json
{
  "knowledge_findings": [
    {
      "topic_id": "grammar.past_simple",
      "status": "not_known",
      "evidence_message_ids": ["msg-104", "msg-109"],
      "reason": "Repeated tense errors in appropriate contexts."
    }
  ],
  "limitations": ["limited_sample"]
}
```

LLM не присваивает численный CEFR или Topic score. Core принимает validated findings и категории 10 критериев, вычисляет per-skill reference и initial scores. При пустых findings и отсутствии criterion evidence Trial считаем состоявшимся, если сохранён start, но диагностику не выдумываем. Self-report не заменяет Voice Score. Не подставлять A1 по умолчанию и не создавать blanket Known по Overall.

#### 5.2.4. Инициализация знаний и стартовой оценки

1. Определить первоначальные Criterion Voice Scores по первому валидному результату (§5.7); возможны частичные или отсутствующие Skill/Overall оценки.
2. Для Grammar и Vocabulary отдельно вывести диагностический ориентир из доступного initial Voice Skill Score; preliminary при неполном наборе. Ориентир nullable. Он фиксирует исходную диагностику, а не меняется при росте scores. Не использовать Exercise Bonus, Speaking или Overall для предположения обо всём каталоге.
3. Только Topics строго ниже соответствующего per-skill reference считать Known по assumption, если finding не говорит иначе. На уровне ориентира и выше — findings либо Unknown. При отсутствии skill reference — findings либо Unknown везде. Сохранять provenance.
4. Инициализировать P по статусу (20/50/65/80); те же Trial свидетельства не применять второй раз к P после инициализации. Не перезаписывать более поздние изменения; one-time initialization per Student source.
5. Согласовать target CEFR; построить и доставить Roadmap даже при недостающих диагностических входах. Forecast отсутствует при недостатке необходимых данных.

Техническая ошибка анализа → retry по стабильной identity, без блокировки продукта и фиктивной диагностики. После исчерпания попыток фиксируется причина недостающих результатов; можно инициализировать из фактически доступного материала, при отсутствии — Unknown. Позднее пригодное наблюдение меняет знания обычным образом, не производит повторную инициализацию.

### 5.3. Roadmap Generation & Reconciliation

Roadmap — единый упорядоченный список необходимых Learning Tasks, а не отдельная таблица; выводит ожидаемый путь, рекомендуемую следующую доступную работу, причины, статус, прогресс и историю. Не является сценарием Voice Lesson.

```mermaid
flowchart TD
 G[Goal + target CEFR] --> C[Core Topics up to target]
 G --> L[LLM relevance of existing Electives]
 K[Knowledge and P] --> P[New P ≥ 80 and retained problem-driven tasks until Completed or P ≤ 20]
 C --> U[Union required Topics]
 L --> U
 P --> U
 U --> D[Close prerequisite dependencies]
 D --> F[Filter Known / reconcile]
 F --> O[Stable prerequisite-aware ordering]
 O --> R[Roadmap]
```

1. **Согласуем цель и целевой CEFR.** Для Grammar и Vocabulary выбираем необходимую общую базу до цели. Speaking развивается через независимые Voice Lessons. Неполная диагностика позволяет построить Roadmap на обозначенных допущениях, не подставляя произвольно A1.
2. **Учитываем практическую цель.** Включаем Core Topics до целевого уровня включительно, Elective Topics высокой релевантности цели и обязательные prerequisites. LLM определяет релевантность существующих тем цели, а не создаёт произвольные Topic IDs или порядок маршрута.
3. **Проверяем каждую необходимую Topic.** Unknown, Presumed Not Known и Not Known входят в программу независимо от порога 80; Known по умолчанию пропускаем. Неизвестная тема не объявляется подтверждённой ошибкой. Не ждём, пока ученик применит конструкцию, о которой ещё не знает.
4. **Учитываем нижележащие пробелы.** Пробел более раннего уровня или необходимая предпосылка остаётся в программе даже при более высоком общем CEFR. Изменение CEFR само по себе не стирает задачу.
5. **Первоначальные предположения.** Строго ниже диагностического уровня соответствующего навыка (Grammar или Vocabulary, не Overall) темы считаются Known по исходному допущению; фактические findings имеют приоритет. На уровне ориентира и выше используем обоснованные выводы или Unknown. При отсутствии диагностического ориентира не объявляем нижние уровни Known. Это однократное определение исходной точки, не повторная инициализация при росте CEFR или изменении цели.
6. **Два основания включения.** Curriculum-driven — материал необходим для цели; Problem-driven — фактически выявленная проблема (PS≥80). Оба основания могут относиться к одной Task. Если задача уже актуальна, обновляем её основание и приоритет, не создавая дубль. При проблеме вне первоначальной программы создаём нужную задачу и её обязательные предпосылки, не добавляя автоматически весь следующий уровень. Полнота пути ограничена реально наполненным каталогом: отсутствие материала не маскируем новым вымышленным Topic.

Prerequisites: внутри одного Skill, guard Known. Не вводим искусственных связей, если ранее Known предпосылка стала Not Known, зависимые Tasks временно недоступны; прогресс сохраняется. Отсутствие Task не доказывает знание, Voice Lesson никогда не блокируется. Сортировка: prerequisites → CEFR asc → подтверждённый пробел перед неизвестным того же уровня → relevance desc → stable catalog order (стабильный tie-break ID). SHOULD stable topological sort с этим comparator в ready set. Не вводить числовой Priority Score или автоматически предпочитать последнюю практику.

Reconcile: один актуальный незавершённый Task на Student+Topic. Union curriculum и problem основания, existing Task update, не дубль. P≥80 — только порог создания Problem-driven Task. Существующая актуальная Problem-driven Task при 20 < P < 80 остаётся в required union с прежним problem-driven основанием, прогрессом и необходимыми prerequisites до Completed или P≤20. Пересчёт curriculum основания (включая goal change) не снимает problem-driven основание. При содержательной смене цели новый goal record, актуальные нужные Task сохранять, нерелевантные curriculum-only Task исключать по причине goal change; восстановить прежнюю незавершённую с тем же прогрессом, если снова требуется и не была исключена по подтверждённому знанию. При возврате подтверждённого пробела после Completed/knowledge-based Excluded — новая задача с новым набором. Изменение CEFR само по себе не стирает Tasks/Knowledge; изменение срока/расписания меняет прогноз, не инициализирует каталог. LLM relevance only: High/Medium/Low существующих ID. При сбое relevance сохранить достоверную часть Core/confirmed problems и пометить незавершённое обновление, не выдавать вымышленную релевантность. Initial readiness/delivery и retry сохраняют согласованные purchase gates.

Duration Forecast: справочные часы между текущим и целевым CEFR + недельная интенсивность занятий. При отсутствии интенсивности только reference hours, без календарной даты. Не считать по количеству Tasks, не учитывать домашку или дополнительный коэффициент UI. Источник/таблица часов и календарное округление — детали реализации; не обещать точный срок. При изменении вычисленного CEFR прогноз актуализируется. Если Overall CEFR отсутствует или предварителен, диагностический ориентир можно сообщать только как предварительный с provenance; не подставлять его как подтверждённый уровень в численную формулу. Если нет необходимых подтверждённых входов, прогноз отсутствует с причиной, без фиктивного числа. Roadmap по Knowledge и согласованной цели при этом формируется. Отдельный provisional-forecast режим или новый экран не вводится.

### 5.4. Knowledge Lifecycle & Problem Detection

**Problem Score (P) — единая двунаправленная шкала 0–100 для Student + Topic.** Она заменяет прежние Problem Score и Knowledge Score на уровне Problem Type; рассчитывается по голосовым свидетельствам независимо от наличия и состояния Learning Task. Не является вероятностью знания, процентом Task Progress или общей оценкой уровня.

| Начальный Knowledge Status после Trial | P |
|---|---:|
| Known | 20 |
| Unknown | 50 |
| Presumed Not Known | 65 |
| Not Known | 80 |

#### 5.4.1. Обновление по наблюдениям

| Результат | Правило |
|---|---|
| Ошибка без самостоятельного исправления | P_new = P + (100 − P) × 0.15 |
| Ошибка с самостоятельной коррекцией | P_new = P + (100 − P) × 0.07 |
| Самостоятельное правильное применение | P_new = P × 0.85 |
| Выполнение с помощью | P не меняется |

Учитываем подходящие возможности применения, не количество упоминаний темы. По одной попытке не начисляем ошибку и последующий успех после подсказки. Отсутствие подходящей возможности не меняет P. Обновления по голосовым наблюдениям действуют и для Identified/In Progress Tasks, не отключаются с началом упражнений. Индивидуальные ответы в UI непосредственно P не меняют.

#### 5.4.2. Пороги и изменение Knowledge Status

| Итог после обработки урока | Поведение |
|---|---|
| P ≥ 80 | Not Known; автоматически создать Learning Task, если актуальной нет, без согласия или повторного проявления в будущем уроке |
| 20 < P < 80 | Продолжаем наблюдать, актуальную задачу сохраняем; Known/Not Known сохраняются до противоположного порога |
| P ≤ 20 | Known; исключить актуальную незавершённую задачу, включая начатую, с сохранением фактического прогресса |

В промежуточном диапазоне предыдущий статус сохраняется; Unknown может стать Presumed Not Known при P≥65 на основе наблюдаемых ошибок. Снижение P ниже 80 не удаляет актуальное problem-driven основание при reconciliation (§5.3). Одно превышение промежуточного порога внутри урока не запускает действие: применяем все относящиеся к Topic наблюдения в их порядке, затем проверяем итог.

Curriculum-driven Task создаётся по необходимости программы и Knowledge Status, даже если P<80. Если по уже актуальной задаче P достигает 80, обновляются основание, статус и приоритет; дубль не создаётся.

#### 5.4.3. Завершение задачи, исключение и возвращение проблемы

После прохождения всех пяти предусмотренных упражнений независимо от ошибок Learning Task становится Completed, Topic получает Known и P=20. Это рабочее предположение, не доказательство самостоятельного владения. Voice Lesson после завершения может доказать обратное. Exercise Bonus определяется качеством ответов, а не переходом Completed. Предыдущий P не переносится в Task Progress.

Если P≤20 по Voice Observations, незавершённая задача исключается, её история и реально выполненные упражнения остаются; она не переводится в Completed с вымышленным 100%. При повторном достижении 80 после Completed или исключения по подтверждённому знанию создаётся новая Task с новым Exercise Set и 0% прогресса.

```mermaid
flowchart TD
    O["Voice Observations по Topic"] --> P["Обновить единый P по всем наблюдениям урока"]
    P --> H{"Итог P"}
    H -->|>=80| N["Not Known: создать Task, если актуальной нет"]
    H -->|20<P<80| W["Сохранить актуальную Task, наблюдать"]
    H -->|<=20| K["Known: исключить незавершённую Task"]
    T["Learning Task: 5 упражнений пройдены"] --> C["Completed: Known и P=20"]
    C --> O
    N --> T
```

#### 5.4.4. Численный пример

После прохождения темы P=20. Девять последовательных ошибок без самостоятельного исправления (без промежуточных успехов) дают P≈81.47; задача снова создаётся при проверке итогового значения. В обратную сторону из P=80 девять независимых успехов дают P≈18.53 и позволяют исключить ненужную работу. Не требуем отдельного фиксированного числа ошибок или действий: порог основан на накопительной двунаправленной модели.

Коэффициенты являются согласованными стартовыми настройками MVP, не психометрически валидированной вероятностью знания.


**Core application:** обработка по Topic внутри Student lock, stable source identity/cutoff и order, один порог после всех допустимых наблюдений урока. UI completion reset атомарен с checked count; pre-completion voice evidence не переигрывается после reset. Применяется только evidence после completion boundary, если принадлежность доказуема; §10.4/11.3. История сохраняется, Problem Score не входит в Student Assessment.

### 5.5. Learning Task Generation & Content

Learning Task хранит Student, Topic, provenance (curriculum/problem/both + goal), status, актуальный immutable Exercise Set (после generation), timestamps. Статусы Identified, In Progress, Completed, Excluded. Task возникает из §5.3/5.4; 0% до проверенного упражнения. Excluded хранит reason, completed/excluded history видна.

**Lazy content materialization:** при первом открытии доступной Task создаётся Theory (опциональна для чтения) и ровно пять различных упражнений. На повторный open/reload тот же набор, не перегенерировать из-за ошибки, изменения порядка или паузы. Только новая Task после возврата проблемы даёт новый набор. Генерация не является началом выполнения. Состояние генерации (pending/ready/failure) — техническая проекция job, не Task Status.

SHOULD: Core фиксирует одно generation intent с stable task_id+content_revision, immutable input/catalog/prompt version, ставит durable job. LLM получает Topic, целевой уровень материала, релевантные interests/context/observations и подходящие форматы; не решает состав Roadmap. Core валидирует ровно 5 разных, соответствие Topic/skill, допустимый format, достаточные данные для проверки, progression recognition→independent application, отсутствие произвольных IDs и некорректного содержимого. При ошибке bounded retry, пока нет канонического набора — не выдавать частичный или случайно иной. Один atomic commit для набора, race с exclusion/access/deletion проверяется, повтор возвращает уже committed set. Точный schema generation — freeze при реализации.

**Recurrence content novelty (MUST):** при генерации новой Task после возврата проблемы учитывать ранее использованные упражнения данного Student+Topic в generation input; проверять точные дубликаты по содержанию, а не только exercise_id, как внутри набора, так и относительно ранее использованных упражнений. Точный дубликат — invalid generation с действующим bounded retry; сохранять канонический набор только после проверки. Качество новизны проверяется в Exercise Generation Evaluation. Не вводить отдельный семантический дедупликатор; точное представление сравниваемого содержимого фиксируется при реализации схемы.

| Logical object | Поля |
|---|---|
| Theory | краткое понятное explanation, examples, comparison/clarification as applicable |
| Exercise | stable exercise_id (Core assigned), ordinal 1–5, format, prompt, learner-visible options / input schema, private expected answer or open evaluation criteria |
| Exercise Set | task_id, generation identity, catalog/prompt version, Theory, 5 Exercise definitions, generated_at; immutable after acceptance |

Варианты ответа и критерии должны допускать эквивалентные формулировки; closed exercise проверяется deterministic, open — структурированным LLM judgment target ability. Не отдавать answer key в read DTO до feedback/относящейся к ответу помощи. Exercise Set принадлежит Core; Agent Tutor получает scoped context, не создаёт новый обязательный набор и не изменяет критерии. Генерация/проверка — отдельные use cases в Learning, без нового сервиса.

### 5.6. Learning Task Execution

```mermaid
stateDiagram-v2
 [*] --> Identified
 Identified --> InProgress: actual exercise started
 InProgress --> Completed: 5 checked exercises
 Identified --> Excluded: knowledge-based P ≤ 20 / curriculum-only goal change
 InProgress --> Excluded: knowledge-based P ≤ 20 / curriculum-only goal change
 Excluded --> Identified: eligible unfinished goal restore only
 Excluded --> InProgress: eligible begun goal restore only
 Completed --> [*]
```

Восстановление Excluded по изменению цели не сбрасывает факт начала; после knowledge-based exclusion или Completed при возврате проблемы создаётся новый Task ID, не transition старого. Opening Theory/Exercise Set не запускает Task. Начало фактического выполнения конкретного упражнения фиксируется при действии ученика (SHOULD typed start operation при фактическом переходе к упражнению/ответу, не на read; submitted answer тоже может атомарно засвидетельствовать start). Start не начисляет прогресс или Knowledge. Prerequisite/entitlement/ownership и актуальная Task проверяются при start/submit; stale UI не может создать новый эффект. История read-only доступна по scope.

#### 5.6.1. Выполнение и проверка

```mermaid
flowchart TD
    A["Предъявить упражнение"] --> B["Ответ или Не знаю"]
    B --> V["Проверить ответ"]
    V -->|правильно| C["Подтвердить"]
    V -->|неправильно| D["Показать правильный вариант и объяснение"]
    C --> E["Упражнение пройдено"]
    D --> E
    E --> F{"Все 5 пройдены?"}
    F -->|нет| A
    F -->|да| G["Completed; Known; PS=20"]
    G --> R["Добровольно повторить ошибки или перейти к следующей задаче"]
```

Закрытые задания с однозначным ответом проверяются детерминированно; открытые — LLM по критериям целевой способности. Принимаются равнозначные правильные ответы. Ошибка, не относящаяся к целевой способности, не должна автоматически превращать корректное решение в некорректное.

При ошибке показываем её, допустимый правильный вариант и краткое понятное объяснение. Саша доступен для подробного разбора. Правильный ответ получает обратную связь. При явном «Не знаю» задачу считаем пройденной с неправильным результатом; показываем разбор. Если ученик покидает упражнение без полученного результата, оно остаётся непройденным, без штрафа.

#### 5.6.2. AI Tutor внутри кабинета

Контекстный чат использует ту же персону Саши и общую персональную/учебную память. Он знает текущую Learning Task, конкретное упражнение, Theory, ответ и ошибку, Student Knowledge, Student Assessment и релевантные интересы. Может пояснить правило иначе, разобрать ошибку глубже, дать пример, ответить на вопрос или подсказку. На широком экране чат справа от упражнения; на мобильном может открываться отдельной выдвижной панелью. Чат не обязательный этап; одно только общение в нём не завершает упражнения и не начисляет прогресс.

Обычный вопрос или чтение правила сами по себе не лишают ответ самостоятельности. Подсказка, раскрывающая ответ или существенную часть решения конкретного задания, исключает самостоятельный результат. Если первая попытка уже была ошибочной, исправление после помощи не переписывает её. Упражнение с проверенным ответом может быть пройдено с помощью, но не даёт независимого правильного результата для Exercise Bonus.

#### 5.6.3. Task Progress и завершение

```
Task Progress = 100 × число пройденных упражнений / 5
```

Одно пройденное упражнение увеличивает прогресс на 20% независимо от правильности. Одна и та же позиция не засчитывается повторно; пропуск/закрытие без результата не меняет прогресс.

| Результат | Прохождение | Exercise Assessment |
|---|---|---|
| Самостоятельный правильный ответ | 1 пройденное упражнение | 1 |
| Самостоятельный неправильный ответ / явное «Не знаю» до помощи | 1 пройденное упражнение | 0 |
| Исправление после подсказки | Уже пройденное упражнение; не засчитывать дважды | Сохраняется первая самостоятельная оценка |
| Ответ после раскрытия решения до самостоятельного ответа | 1 пройденное упражнение | Нет самостоятельного свидетельства |
| Пропуск без ответа / закрытие | Не пройдено | Без изменений |

После прохождения всех пяти задача Completed, Topic Known, Problem Score=20 независимо от количества неправильных ответов. Качество упражнений учитывается отдельно по §5.7; сам факт Completed не даёт бонуса. Ученик видит завершение, точность самостоятельных ответов и ошибки, может добровольно повторить ошибочные упражнения без сброса Task Progress и замены исходного результата. Повтор того же задания не даёт нового независимого свидетельства. Новая задача после подтверждённого возврата проблемы содержит новые упражнения.

#### 5.6.4. Выбор доступной задачи и независимость звонка

Speaky рекомендует следующую доступную Task по Roadmap. Ученик свободно открывает другую доступную задачу, пропускает Theory или прекращает упражнение; непройденное не засчитывается, прогресс сохраняется. Обязательные prerequisites ограничивают доступность зависимых задач. Voice Lessons не блокируются ничем из перечисленного. Если в голосовом уроке P снизился до 20, незавершённая Task исключается с сохранением выполненной работы; не нужно заставлять ученика заканчивать ненужные задания.

**Submit (SHOULD logical protocol):** stable operation_id, Task/Exercise identity, typed answer или explicit_unknown; server derives ownership, canonical exercise, check semantics and independence. For open evaluation: freeze input/answer/criteria and accepted attempt identity; durable bounded work; pending/failed не checked. Core lock and revalidate before first result commit; duplicate same operation returns canonical result, different payload conflict. Concurrent submits for same exercise serialize accepted first attempt (single pending first submission); later intentional repetition marked practice. If Task excluded/blocked, unfinished new result must not produce new progress; preserve already committed history and return current snapshot. Exact pending race/wire polling error semantics are contract implementation decisions; no silently lost committed answer.

**UI Tutor protocol:** Core must know assistance provenance for specific exercise, not trust client self-declaration. SHOULD Agent produce typed help classification bound to task/exercise and actual committed delivered help, with Core durable recording before marking response available; coordinate ordered help/submit, unknown independent provenance cannot be counted as independent success. Exact classification protocol and cross-channel source delivery to freeze in SP-01/SP-03, with tests. Tutor text itself never completes exercise or grants bonus. Voice and UI stay independent; admission for interactive Agent chat follows existing single-execution voice-priority invariant, not an exercise-progress gate (ordinary closed/open submissions use separate Core work).

**Completion transaction:** five distinct checked exercises → Completed once, reset P=20/Known, trusted completion boundary, reconcile Roadmap + availability, recompute Exercise Assessment from eligible outcomes. No bonus for Completed itself. Learner may practice any accessible Task, pause, skip Theory or the exercise; next recommendation uses §5.3, not compulsory stage/successor.

### 5.7. Student Assessment & Scoring (deterministic Core)

Full normative rubric in Product v6.0 Appendix A / Voice Assessment Rubric v1.0; use exact version in Git, no free-form numeric score from LLM. Core owns all mappings, weights, EMA and calculations.

#### 5.7.1. Voice Assessment integration contract

Input: immutable conversation with both roles, lesson metadata/cutoff, versioned Voice Rubric, available authentic audio or reliable utterance/pause timings for Fluency. Do not feed previous scores as anchors; no fabricated acoustic facts. No audio/timing → S-01 Insufficient Evidence.

Output exactly 10 unique criterion entries, typed discriminated union (shortened example):

```json
{
  "rubric_version": "1.0",
  "criteria": [
    {
      "criterion_id": "G-01",
      "status": "assessed",
      "level": "B1",
      "degree": "developing",
      "evidence_message_ids": ["msg-102", "msg-104"],
      "reason": "Repeated independent use with limited tense errors.",
      "limitations": []
    },
    {
      "criterion_id": "S-01",
      "status": "insufficient_evidence",
      "reason": "No reliable audio or speech timing data."
    }
  ]
}
```

Core checks schema, 10 unique IDs, enums, sources, fluency data availability and rubric version; retries malformed outputs, never silently zero or invent criterion; legitimately insufficient not validation failure. Assessed requires evidence and reason; Insufficient requires reason, no categorical or numerical score. Core archives canonical assessment input and validated output provenance, not another transcript store.

#### 5.7.2. Термины и общая шкала

| Термин | Значение |
|---|---|
| Criterion Assessment | Категориальная оценка отдельного критерия на конкретном уроке и числовой результат после преобразования в Core |
| Lesson Skill Assessment | Взвешенная оценка навыка на конкретном уроке (при полном наборе оценок) |
| Criterion Voice Score | Актуальная сглаженная оценка конкретного критерия |
| Skill Voice Score | Актуальная взвешенная оценка практического владения навыком |
| Exercise Assessment | Оценка качества выполнения упражнений по Skill и конкретному CEFR |
| Exercise Bonus | Актуальная прибавка к Grammar или Vocabulary Voice Score за теоретическое освоение материала |
| Skill Score | Итоговая оценка навыка: Skill Voice Score плюс применимый бонус |
| Overall Score | Взвешенная совокупность итоговых Skill Scores |

Все числовые оценки выражаются на общей абсолютной шкале 0–100; Exercise Bonus — ограниченная прибавка в тех же баллах. Это внутренняя шкала Speaky, а не официальная числовая шкала CEFR.

| CEFR | Нижняя включённая граница | Верхняя граница (исключая, кроме C2) | Целочисленный диапазон |
|---|---:|---:|---:|
| Pre-A1 | 0 | 10 | 0–9 |
| A1 | 10 | 25 | 10–24 |
| A2 | 25 | 40 | 25–39 |
| B1 | 40 | 60 | 40–59 |
| B2 | 60 | 80 | 60–79 |
| C1 | 80 | 90 | 80–89 |
| C2 | 90 | 100 (включая) | 90–100 |

CEFR определяется по неокруглённому значению Skill Score или Overall Score: 59.99 относится к B1, 60 — к B2. Округление применяется только при отображении, не при вычислении. Нельзя смешивать отсутствие оценки с нулевым результатом. Прогресс внутри уровня — изменение актуального Score; при необходимости расстояние до следующего уровня = его нижняя граница минус текущий Score (для C2 не применяется).

#### 5.7.3. Voice Assessment

##### 5.7.3.1. Критерии и веса

| ID | Skill | Критерий | Вес внутри Skill |
|---|---|---|---:|
| G-01 | Grammar | Accuracy | 40% |
| G-02 | Grammar | Range | 35% |
| G-03 | Grammar | Complexity | 25% |
| V-01 | Vocabulary | Range | 40% |
| V-02 | Vocabulary | Accuracy | 35% |
| V-03 | Vocabulary | Complexity | 25% |
| S-01 | Speaking | Fluency | 35% |
| S-02 | Speaking | Coherence | 25% |
| S-03 | Speaking | Interaction | 25% |
| S-04 | Speaking | Independence | 15% |

Полные описания критериев, 210 дескрипторов (10 критериев × 7 уровней × 3 степени) и правила учёта свидетельств находятся в Приложении A, которое является частью данной спецификации.

##### 5.7.3.2. Результат оценки конкретного критерия

LLM не выставляет числовой балл. Она возвращает для каждого Criterion ID:

- Assessed: CEFR Level + Mastery Degree, наблюдаемые свидетельства, краткое обоснование и релевантные ограничения;
- Insufficient Evidence: конкретную причину, почему критерий невозможно оценить по этому уроку.

Mastery Degree характеризует проявление способности **на данном уроке**, не является историческим статусом Student Knowledge и не требует подтверждения на нескольких занятиях.

| Степень | Определение |
|---|---|
| Emerging | Признак уровня содержательно проявляется, но ограниченно, эпизодически или с заметными трудностями. Один заученный или случайный удачный пример не достаточен. |
| Developing | Способность неоднократно проявляется в самостоятельной речи, но ещё заметны ограничения, непоследовательность или отдельные затруднения. |
| Established | Способность устойчиво проявляется в достаточно содержательном материале текущего урока; возможны несущественные оговорки. |

Выбор производится по рубрике: выделить самостоятельные высказывания, определить предоставленные коммуникативные возможности, найти высший уровень с достаточными содержательными свидетельствами, сопоставить степень со всей картиной, зафиксировать контрпримеры и результат. Предыдущий уровень ученика не влияет на оценку данного урока.

Если возможностей для демонстрации способности не было либо данные непригодны (например, сбой распознавания), возвращается Insufficient Evidence. Если возможности были предоставлены, но ученик не справлялся, это валидное свидетельство ограниченного владения. Речь после готовой языковой подсказки не засчитывается как самостоятельный успех. Нормальные вопросы и реакции собеседника не считаются языковой подсказкой.

Для Fluency необходимы аудио или достоверные данные о речи и паузах. Без них возвращается Insufficient Evidence, поскольку очищенный текст не позволяет надёжно оценить речевой поток. Остальные критерии можно оценивать независимо при наличии пригодного материала.

##### 5.7.3.3. Перевод категорий в баллы

| CEFR | Emerging | Developing | Established |
|---|---:|---:|---:|
| Pre-A1 | 2 | 5 | 8 |
| A1 | 12 | 17 | 22 |
| A2 | 27 | 32 | 37 |
| B1 | 43 | 50 | 57 |
| B2 | 63 | 70 | 77 |
| C1 | 81 | 85 | 88 |
| C2 | 91 | 95 | 100 |

Таким образом, B1 Developing для G-01 всегда преобразуется в 50, а B1 Established — в 57. Число выбирает Core по таблице, а не LLM.

##### 5.7.3.4. Lesson Skill Assessment

Для полностью оценённых критериев навыка:

```
A_G = 0.40 × A_G01 + 0.35 × A_G02 + 0.25 × A_G03
A_V = 0.40 × A_V01 + 0.35 × A_V02 + 0.25 × A_V03
A_S = 0.35 × A_S01 + 0.25 × A_S02 + 0.25 × A_S03 + 0.15 × A_S04
```

Например, Grammar получило 57 за Accuracy, 50 за Range, 43 за Complexity. Lesson Grammar Assessment = 57 × 0.40 + 50 × 0.35 + 43 × 0.25 = 51.05.

При частичной оценке урока нельзя выдавать неполный Lesson Skill Assessment за полный или подставлять нулевые значения. Для обновления актуального Voice Score используются оценённые критерии по правилам следующего раздела.

#### 5.7.4. Voice Score: накопительное обновление

##### 5.7.4.1. Математическая модель

После каждого завершённого Voice Lesson:

```
VoiceScore_new = 0.7 × VoiceScore_old + 0.3 × Assessment
```

Старое значение учитывает предыдущие занятия; новое наблюдение имеет вес 30%. Система не требует повторного подтверждения нового уровня и не ограничивает изменение оценки отдельного урока.

Чтобы при частичных данных не изменять отсутствующий критерий, обновление выполняется на уровне Criterion Voice Scores:

```
если Assessed и старое значение существует:
    Q_c_new = 0.7 × Q_c_old + 0.3 × A_c
если Assessed и старого значения нет:
    Q_c_new = A_c
если Insufficient Evidence:
    Q_c_new = Q_c_old (если отсутствовало — остаётся отсутствующим)
```

Для Skill Voice Score при наличии всех критериев:

```
V_G = 0.40 × Q_G01 + 0.35 × Q_G02 + 0.25 × Q_G03
V_V = 0.40 × Q_V01 + 0.35 × Q_V02 + 0.25 × Q_V03
V_S = 0.35 × Q_S01 + 0.25 × Q_S02 + 0.25 × Q_S03 + 0.15 × Q_S04
```

При полных данных обновление на уровне критериев математически эквивалентно обновлению Voice Score навыка по формуле 70/30 (сумма весов равна единице). Отдельно повторно сглаживать Skill Voice Score не нужно.

##### 5.7.4.2. Инициализация на Trial Lesson

Результат первого валидного наблюдения по каждому критерию становится начальным Criterion Voice Score. Предыдущих значений нет; коэффициент 0.3 не применяется к нулевой оценке.

На полноценном Trial все десять критериев получают начальные оценки и формируют первоначальные Skill Scores и Overall Score. Если какая-либо оценка отсутствует:

- при наличии части критериев навыка доступен предварительный Skill Voice Score: взвешенная сумма известных значений, делённая на сумму весов известных критериев;
- при отсутствии всех критериев навыка Skill Voice Score не определён;
- при отсутствии хотя бы одного Skill Score Overall Score не определён;
- если все Skill Scores определены, но хотя бы один является предварительным, Overall Score также предварительный;
- последующие валидные наблюдения инициализируют отсутствующие критерии; после появления всех обязательных оценок Score становится полным.

Предварительная оценка не является нулевой оценкой. Правила 70/30 для уже существующих значений сохраняются.

##### 5.7.4.3. Пример сглаживания

| Событие | Оценка урока | Grammar Voice Score |
|---|---:|---:|
| Trial | 55 | 55.00000 |
| Урок 1 | 70 | 59.50000 |
| Урок 2 | 45 | 55.15000 |
| Урок 3 | 75 | 61.10500 |
| Урок 4 | 70 | 63.77350 |
| Урок 5 | 75 | 67.14145 |

Один плохой урок влияет на значение, но не заменяет весь накопленный результат. Последовательные улучшения закономерно повышают Voice Score.

##### 5.7.4.4. Частичная оценка

До занятия оценки G-01 = 50, G-02 = 50, G-03 = 60. На уроке G-01 получает 57, G-02 — 50, G-03 — Insufficient Evidence.

Новые оценки: G-01 = 52.1, G-02 = 50, G-03 = 60. Grammar Voice Score = 0.4 × 52.1 + 0.35 × 50 + 0.25 × 60 = 53.34 (ранее 52.5). Отсутствие результата G-03 не привело к его снижению.

#### 5.7.5. Exercise Assessment

##### 5.7.5.1. Принцип

Exercises оценивают способность самостоятельно решать задания по грамматике и лексике. Они дают ограниченное свидетельство владения материалом в контролируемых условиях, а не заменяют его применение в разговоре.

Упражнения не оценивают Speaking. Выполнение, частота посещений, затраченное время, количество попыток или завершение Learning Task сами по себе не начисляют баллов.

##### 5.7.5.2. Связь результата с материалом

Каждое оцениваемое задание связано с одним целевым Topic, Skill (Grammar или Vocabulary) и CEFR уровня Topic. Результат оценивается по корректности ответа относительно цели задания; допустимые равнозначные формулировки должны признаваться правильными.

Примеры: работа с базовыми утверждениями в Present Simple — Grammar/A1; Third Conditional — Grammar/B2; лексика сложных переговоров — Vocabulary/B2. Это иллюстрации; нормативный CEFR конкретной темы берётся из согласованной Knowledge Model, а не определяется заново после каждого ответа.

##### 5.7.5.3. Самостоятельные результаты

Для Exercise Assessment засчитываются первые самостоятельные попытки на разных заданиях:

- самостоятельно правильно выполненное задание = 1;
- самостоятельная неправильная попытка = 0;
- ответ, исправленный после предъявления подсказки/образца, не превращает исходную ошибку в 1;
- попытка, при которой корректный ответ или его существенная часть были даны до самостоятельного ответа, не является самостоятельным свидетельством;
- пропуск упражнения не является ошибкой;
- повтор того же задания не создаёт независимый новый результат, включая фактически идентичное по содержанию упражнение в новой Task с другим exercise_id; только новое по содержанию задание может создать новое свидетельство. Для MVP достаточно контекста прежних упражнений и проверки точных дубликатов (§5.5).

Таким образом, система поощряет реальное освоение, не создавая накопительных баллов за механическое повторение. Результаты отдельных упражнений не меняют Problem Score напрямую.

##### 5.7.5.4. Качество выполнения Topic

Для Topic берутся до пяти последних самостоятельных результатов по различным заданиям. Чтобы тема участвовала в Exercise Assessment, необходимы как минимум три таких результата (включая неправильные).

```
q_topic = число правильных самостоятельных ответов
          / число учитываемых самостоятельных ответов
```

Например: результаты 1, 0, 1, 1, 1 → q_topic = 0.8. Повтор первого задания не добавляет новый результат. Новое отличающееся задание может заменить самое старое в окне последних пяти результатов.

##### 5.7.5.5. Качество выполнения на уровне CEFR

Для каждого Skill и CEFR L отдельно:

- N_L — количество различных Topic данного Skill и уровня L, имеющих достаточные самостоятельные результаты (§5.7.5.4);
- q_L — среднее арифметическое q_topic всех N_L тем.

```
q_L = (q_topic_1 + ... + q_topic_N) / N_L
```

Все темы имеют равный вес, независимо от количества выполненных в них упражнений. Темы с достаточными, но плохими результатами не исключаются из среднего. Темы без достаточного материала не считаются нулевыми.

Если N_L = 0, Exercise Assessment данного уровня отсутствует. Для допуска уровня к Exercise Bonus минимальное качество q_L ≥ 0.70. При меньшем качестве этот уровень не даёт бонуса; сами результаты сохраняются для последующих пересчётов.

##### 5.7.5.6. Числовая оценка Exercise Assessment

Для допущенного уровня L:

```
E_L = L_min + (L_max - L_min) × q_L
```

Здесь L_min и L_max — нижний и верхний целочисленные баллы уровня по таблице §5.7.2 (например B2: 60 и 79). Для C2 — 90 и 100.

Пример: q_B2 = 0.75 → E_B2 = 60 + (79 − 60) × 0.75 = 74.25.

Exercise Assessment не равен Skill Score и не получает собственного самостоятельного CEFR ученика. Он является входом в расчёт ограниченного бонуса.

#### 5.7.6. Exercise Bonus

##### 5.7.6.1. Формула

Для каждого навыка отдельно (Grammar и Vocabulary), при наличии Voice Score V:

```
C_L = min(1, N_L / 5)

B_L = C_L × min(6, 0.3 × max(0, E_L - V))

B = max(B_L по всем допущенным CEFR L)
```

Если ни одного допущенного уровня нет, B = 0. Если Voice Score навыка не определён, бонус пока не рассчитывается: результаты упражнений сохраняются и могут быть учтены после появления Voice Score. Для предварительного Voice Score применим предварительный бонус, итог остаётся предварительным.

| Параметр | Значение |
|---|---:|
| Максимальный Exercise Bonus на навык | 6 баллов |
| Коэффициент вклада разницы Exercise/Voice | 0.30 |
| Минимальное качество выполнения на уровне | 70% |
| Полный коэффициент охвата | 5 различных тем уровня |
| Учитываемые результаты на Topic | до 5 разных заданий; минимум 3 |
| Объединение бонусов уровней | максимум, не сумма |

C_L характеризует охват материала только в упражнениях, не является дополнительным механизмом подтверждения Voice Assessment.

##### 5.7.6.2. Поведение формулы

- Каждый бонус неотрицателен и не превышает 6.
- Если E_L ≤ V, данный уровень не даёт бонус. Изучение более простого материала не повышает уже продемонстрированную практическую оценку.
- При одинаковом качестве больший охват тематического материала усиливает потенциальный бонус.
- Бонусы разных уровней не суммируются; берётся наибольшая актуальная величина.
- Бонус может уменьшиться при ухудшении качества упражнений или увеличении Voice Score.
- Упражнения не снижают Skill Score ниже Voice Score.
- Бонус не является накопительной суммой за все когда-либо выполненные упражнения.
- Упражнения могут обеспечить переход через соседнюю границу CEFR, если итоговый Skill Score или Overall Score достигает порога; дополнительного требования к Voice CEFR нет.
- Нет временного обнуления или автоматического снижения за пропуск упражнений. При появлении новых свидетельств окно результатов обновляется.

##### 5.7.6.3. Пример охвата

Grammar Voice Score = 52; E_B2 = 74.25; качество 75% (не меняется в примере).

| N_B2 | C_B2 | B_B2 | Grammar Score |
|---:|---:|---:|---:|
| 1 | 0.2 | 1.2 | 53.2 |
| 2 | 0.4 | 2.4 | 54.4 |
| 3 | 0.6 | 3.6 | 55.6 |
| 4 | 0.8 | 4.8 | 56.8 |
| 5 | 1.0 | 6.0 | 58.0 |

В этом примере разница E_B2 − V = 22.25, умножение на 0.3 даёт 6.675, поэтому внутренняя величина ограничивается шестью до применения коэффициента охвата.

##### 5.7.6.4. Замещение бонуса практическим владением

Пусть актуальный Exercise Assessment = 70, C = 1 и остальные уровни не дают более высокий бонус:

| Состояние | Voice Score | Exercise Bonus | Skill Score |
|---|---:|---:|---:|
| До упражнений | 50 | 0 | 50 |
| Изучил материал | 50 | 6 | 56 |
| Начал применять изученное | 55 | 4.5 | 59.5 |
| Уверенно применяет изученное | 65 | 1.5 | 66.5 |
| Практический уровень сравнялся с оценкой упражнений | 70 | 0 | 70 |

Бонус постепенно заменяется реальным Voice Score. Одни и те же знания не сохраняют отдельную постоянную надбавку после подтверждения в практике.

#### 5.7.7. Итоговые Skill Scores и Overall Score

##### 5.7.7.1. Skill Scores

```
Grammar Score    G = min(100, V_G + B_G)
Vocabulary Score V = min(100, V_V + B_V)
Speaking Score   S = V_S
```

При отсутствии упражнений B_G = B_V = 0, поэтому все три навыка могут свободно развиваться через Voice Lessons. CEFR каждого навыка определяется по его итоговому Skill Score.

##### 5.7.7.2. Overall Score

| Skill | Вес |
|---|---:|
| Grammar | 25% |
| Vocabulary | 25% |
| Speaking | 50% |

```
Overall Score = 0.25 × G + 0.25 × V + 0.50 × S
```

Overall CEFR определяется по текущему Overall Score, без дополнительного сглаживания, требований к слабейшему навыку, ограничения уровнем Speaking или порогов подтверждения на серии уроков.

Максимальный вклад упражнений в Overall Score составляет 0.25 × 6 + 0.25 × 6 = 3 балла (до возможного ограничения Skill Scores значением 100). Вес Speaking — 50%; упражнения не влияют на Speaking напрямую.

Пример: G = 70 (B2), V = 70 (B2), S = 30 (A2). Overall Score = 17.5 + 17.5 + 15 = 50 (B1). Это валидный неоднородный профиль, а не основание принудительно ограничить Overall уровнем A2.





#### 5.7.8. Implementation invariants

Persist per-criterion latest Q and accepted per-lesson assessment in existing Learning domain. Lesson Skill Assessment is diagnostic, not second EMA. Skill/Overall/CEFR derived from current Q and exercise evidence; no separate mutable attained-level state. Recompute transactionally after accepted voice assessment or a new independent result. Do not reapply a lesson or duplicate exercise on retries. Exact content duplication within Student+Topic must not create another independent result even when exercise_id differs; preserve checked/progress facts and the original evidence, not a second bonus-bearing result. Topic+CEFR anchors are catalog metadata; all eligible exercise history included independent of task/goal status. Source order and reset semantics §10.4/11.3. Numerical precision and calibration TBD; comparison to thresholds uses unrounded values, display rounding only. AS-01–23 and VA-01–16 in Product v6.0 Appendix B normative for evaluation. Configuration versioned; CEFR is internal reference, not certification.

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

Один тариф, месячная подписка, без лимита уроков; Telegram бесплатен. Подписка нужна для regular lesson и UI Learning Tasks / contextual Tutor, не для Trial, выданной после него Roadmap или обычного Telegram-чата. Initial purchase после состоявшегося Trial, готовой и доставленной Roadmap, согласованного regular schedule. Полнота диагностики не условие. Цена конфигурационная, payment amount/currency snapshot. Access вычисляется `period_start <= now < period_end` по подтверждённому оплаченному периоду; не отдельный active state и не consumption counter. Initial period начинается в момент успешной оплаты, календарный месяц, anchor day с clamp (31 Jan→28 Feb→31 Mar). Timezone для календарной арифметики TBD. Автопродление на границе expiration; failed charge не повторяется автоматически, manual renewal; unknown technical outcome — retry/reconcile той же операции, не новая charge. Без grace. Уже начатый урок заканчивается, новые не допускаются после истечения. Расписание/учебные данные сохраняются; после gap reactivation от момента платежа, ближайший урок, без retro lessons или Trial.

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
 B --> Q{Active Agent text / tutor / voice?}
 Q -->|Yes| B
 Q -->|No| F[Freeze ordered batch and request ID]
 F --> W[Core Worker calls Agent]
 W --> R[Persist ordered response]
 R --> O[Durable delivery]
 O --> H[Telegram accepted / failed / unknown]
 H --> K[Ack to Agent history]
```

**Generated** означает, что ответ сохранён Agent. **Accepted** означает, что Telegram принял отправку. Это не подтверждает чтение пользователем. Если Telegram не ответил на запрос, нельзя узнать из одного timeout, была ли доставка; повторяем тот же payload по согласованной D1 policy. Новую реплику модели ради повторной доставки не создаём.

### 7.2. Сервисные уведомления

Сервисное сообщение сообщает факт: урок состоится, оплата подтверждена или программа готова. Для него не нужно просить LLM сочинять текст и рисковать неверным временем. Agent генерирует разговорные ответы. Core планирует напоминания при создании урока; изменение записи делает старые задания неактуальными.

Production webhook, local long polling; durable persist incoming update до ACK, dedup по update_id. `/start` единственный entry регистрации. Debounce группирует сообщения одного student по quiet/max window (2/8 sec только пример, TBD). Frozen batch immutable, stable request_id; сообщения во время active text/tutor/voice накапливаются, после остановки объединяются в следующий turn (V2), без отмены текущего turn. Во время voice молчим, не отправляем автоматический ответ; после gate release не ждать Initial Assessment/Observations. Core Worker синхронно ждёт Agent HTTP response, на timeout/unknown повтор того же request_id, безопасное восстановление. Следующий text возможен после durable persist предыдущего ответа для delivery, не ждёт Telegram accepted. До final delivery ack Agent продолжает по подтверждённым Core facts: не повторяет уже сохранённые цель/запись; завершает Onboarding только по accepted final message, привязанному к его существующему workflow/message ID. Поздний ack не завершает иной workflow; Core сообщает delivery facts, а Agent применяет собственный guard (CSAR-007). Если turn окончательно failed, безопасно остановить, уведомить и продолжать, не заявлять ложный business outcome.

Core формирует deterministic service messages; Agent — conversational responses. Relevant delivered service messages и delivery receipts передаются Agent history без нового AI loop. Accepted Telegram означает provider accepted, не read. Durable delivery per message, порядок dialog relative, один in-flight send на chat; urgent reminders могут обойти retrying dialogue, не ломая относительный порядок остальных dialog messages. Stable payload и delivery ID, не regenerating LLM response. Unknown outcome D1: bounded retry того же сообщения; Telegram может физически доставить дубликаты, не обещать exactly-once. Retry/backoff/dead-letter handling TBD. Proposed statuses Pending/Sending/Accepted/Unknown/Failed/Cancelled.

Reminders Trial и Regular: −24h и −5min, plan при создании, прошедшие времена пропускаются, перед отправкой проверить актуальное время/статус/paid entitlement, отмена/перенос отменяет старые jobs и ставит новые. Roadmap delivery: summary + полный PDF, deterministic Core rendering, стабильный артефакт на retry, без необходимости открывать Mini App. Готовность Roadmap ≠ delivery. Для purchase требуется accepted обоих компонентов; grouping contract/retry scope TBD (P1-011), не блокировать обычный диалог. Хранение PDF/retention TBD, не создавать storage service без необходимости.

Mini App: verify Telegram initData server-side (B1), authenticity, expiry, ownership, replay/security policy; не доверять client student_id. Mini App для voice call и учебного кабинета; public Learning APIs проверяют ownership и paid entitlement. Для голосового урока сроки и привязку входа определяет [TG-35](voice-contract.md). Telegram webhook authenticity и s2s auth отдельны.

<a id="section-8"></a>
## 8. Data Architecture

### Почему таблицы разделены именно так

Храним авторитетные факты, а не копии вычисляемых представлений. Task, неизменяемый набор и результаты позволяют восстановить прогресс и историю. Lesson Analysis хранит допустимый output и provenance, Student Knowledge и Criterion Scores — актуальные накопительные состояния. Не создаём таблицу Roadmap или отдельный Assessment service.

```mermaid
erDiagram
 STUDENTS ||--o{ LEARNING_GOALS : has
 STUDENTS ||--o{ STUDENT_TOPIC_KNOWLEDGE : learns
 TOPICS ||--o{ STUDENT_TOPIC_KNOWLEDGE : describes
 TOPICS ||--o{ TOPIC_PREREQUISITES : requires
 STUDENTS ||--o{ LEARNING_TASKS : practices
 TOPICS ||--o{ LEARNING_TASKS : concerns
 LEARNING_GOALS ||--o{ LEARNING_TASKS : guides
 LEARNING_TASKS ||--o{ LEARNING_EXERCISES : contains
 LEARNING_EXERCISES ||--o{ LEARNING_EXERCISE_RESULTS : records
 STUDENTS ||--o{ STUDENT_CRITERION_VOICE_SCORES : has
 STUDENTS ||--o{ LESSONS : attends
 LESSONS ||--o| LESSON_ANALYSES : analyzed
 STUDENTS ||--o{ REGULAR_SCHEDULES : schedules
 STUDENTS ||--o{ SUBSCRIPTIONS : pays
 SUBSCRIPTIONS ||--o{ PAYMENTS : confirmed_by
 STUDENTS ||--o{ TELEGRAM_UPDATES : receives
 STUDENTS ||--o{ TELEGRAM_DELIVERIES : delivers
```

ERD поясняет логические связи, не утверждает DDL. Agent хранит собственную историю в отдельной схеме; cross-schema FK запрещены. Telegram Update может предшествовать Student. Queue и idempotency infrastructure сохраняются.

### Назначение и логические поля таблиц

MUST: одна schema core; PostgreSQL transactions, constraints, migrations; sparse records, стабильные IDs, предметная история, без универсального event sourcing. pgx/sqlc/Goose. Имена новых/заменяемых таблиц, точные типы и индексы — SHOULD до DDL. Можно сохранить раздельное физическое хранение status/P под тем же составным ключом, если выполняются атомарность и инварианты; ниже рекомендовано объединить их. Не создавать отдельные таблицы roadmap/context/active_task/lesson_plan/homework.

| Table | Logical columns / semantics |
|---|---|
| students | id PK, telegram_user_id unique among live students, name/preferred address, timezone/preferences, self_reported_cefr, self_reported_skills JSONB, timestamps; deletion_requested_at proposed; initial diagnostic per-skill reference nullable, source and initialization marker; execution fence tuple per §10.3. Current CEFR derived from Assessment, not stateful attained level |
| `learning_goals` | id, student_id FK, category, original_goal, target_cefr, deadline nullable, active marker, roadmap_generated_at, timestamps; one current goal per student |
| `topics` | stable id, skill, cefr, title/ability, core/elective classification, catalog metadata; loaded from Git |
| `topic_prerequisites` | topic_id, prerequisite_topic_id composite PK; no self/cycles, compatible skill |
| student_topic_knowledge | student_id+topic_id PK, status, problem_score, reason/provenance, source_analysis_id / task_id, updated_at, last_completion boundary with stable ordering provenance; default missing Unknown/P=50 unless initialized explicitly; status + P update atomically |
| learning_tasks | id, student_id, topic_id, learning_goal_id nullable/source association, curriculum/problem flags, relevance, status, position or derived order, start/completion/exclusion times & reason, generation identity/version/status, immutable theory, generated_at; one current unfinished per Student+Topic, no problem_type or stage state |
| learning_exercises | id PK, task_id FK, ordinal 1–5, stable immutable generated definition (type, user prompt/options/input, protected grading criteria/answer, provenance); unique task+ordinal; semantic distinctness; exactly five when generation accepted; separate mutable assistance/attempt metadata or append-only scoped provenance associated with exercise, not changes to immutable definition |
| learning_exercise_results | id, operation_id, exercise_id, task_id reference derived, attempt kind/ordinal, answer or explicit_unknown, correct/incorrect, independent_value nullable/0/1, help provenance, checked_at, feedback, source/assessment version, canonical outcome. Durable first accepted attempt + result identity; checked distinct count, one immutable first independent outcome per exercise. Practice retries distinguish from first assessment; protected answer payload |
| student_criterion_voice_scores | student_id+criterion_id PK, value 0–100 nullable/absent, source_analysis_id, rubric/config version, updated_at; criteria absent until assessed |
| lesson_analyses | id, lesson_id, source_result_id, conversation_id, immutable cutoff, transcript_complete, analysis_result JSONB typed Trial findings/Regular observations plus 10 criteria, rubric/catalog/prompt/model versions, accepted/applied timestamps, application provenance per observation and assessment; one accepted application per lesson |
| `regular_schedules` | id, student_id, recurrence (days/times/durations), timezone, revision/timestamps; exact representation TBD |
| `lessons` | id, student_id, type, status, scheduled_start, duration, actual_start/end (Core `started_at` is the same start fact in the contract), termination_reason, schedule_id nullable, agent conversation/session references; current connection_epoch and readiness facts, canonical stop_intent {id, accepted_at}, timer projection/revision and terminal facts in existing record/metadata; timestamps; occurrence identity storage TBD |
| `subscriptions` | id, student_id, paid period start/end, billing_anchor_day, auto-renewal setting/provider refs; period history semantics TBD |
| `payments` | id, student_id, subscription/period reference, amount/currency snapshot, normalized status, provider transaction ID, operation identity, timestamps |
| `telegram_updates` | update_id unique, student/chat binding, payload, received_at, processing/batch reference/status; batch payload in durable queue |
| `telegram_deliveries` | stable id, student/chat, source, ordered message/group identity, immutable payload/file ref, status, provider message id, attempts, timestamps |
| `idempotency_records` | scoped operation_id, request fingerprint, canonical outcome, timestamps; distinct identity for each logical mutation |


### 8.1. Constraints, derivations and historical transition

One current goal; one active unfinished Task per Student+Topic; one accepted analysis/lesson; idempotency unique per scope; no concurrent active lessons; one nearest regular occurrence; one pending/unknown renewal per period. Generated set accepted all 5 atomically; duplicate task/ordinal not allowed. Unique first result semantics and one checked flag per exercise (can derive from immutable results rather than extra column). Task Progress = distinct checked / 5 × 100. Exercise Assessment per latest distinct independent results by Topic; compute Skill/Overall from current Q and eligible evidence. No separate current_cefr state machine or accumulated Bonus counter. Application projections may be cached only as transactionally consistent derived values. Preserve source evidence and historic outcomes even after exclusion/recurrence/goal change.

**Migration boundary:** previous triple-key status/P records, stage/action results and old achieved CEFR are legacy facts, not direct equivalents of v6.0. Keep historical data/provenance; do not convert scores by arbitrary average, invent five exercise completions, or infer Voice Scores from coverage. Migration of live learners, catalog/version mapping, legacy task projection, and backfill/re-diagnosis policy require explicit migration plan; no destructive DDL or silent reclassification in this spec. New model must work for new Students without legacy dependencies. Earlier physical tables may be retained read-only during migration; no active P/K/S logic. Original v1.3 unchanged.

#### 8.2. Диагностические данные не расширяют предметную модель

OpenObserve хранит технические logs/traces/metrics, Langfuse — LLM telemetry. Не создавать application_logs, traces, llm_generations, evaluation_runs или business_event_store в `core`. Evidence, statuses, action history и idempotency results остаются authoritative domain data. Trace Context может быть в существующем metadata/payload durable job или входящего batch; не отдельная таблица. Production payload retention/deletion описаны в §13.9; обязательная business persistence не зависит от доставки телеметрии.


Не хранить полные копии Agent history или media по умолчанию. При необходимости S-01 evidence — scoped доступ к доступным данным Agent, provenance/cutoff/limitations в analysis. Deletion covers new exercise content/results, help/criterion state and accepted analyses; current source-bound jobs fenced. Точный retention и DDL подлежат проверке.

<a id="section-9"></a>
## 9. Core Execution Flows

Each CF describes product scenario, transaction boundary and failure behavior. Later CR rules override earlier variants. Exact request/response field names in §10 are proposals unless specifically agreed.

### CF-001 — Student Registration & Context

**Сценарий ученика.** Ученик впервые пишет /start, сообщает цель и позже возвращается в чат.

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
  Note over B,E: 2. Знакомство с Сашей и сохранение цели
  B->>E: text turn with trusted ID
  E->>B: save agreed goal
  B->>D: persist goal
 end
 rect rgb(251,245,235)
  Note over B,E: 3. Продолжение общения с актуальным контекстом
  E->>B: read student context
  B-->>E: confirmed context
 end
```

**Проверяемый результат.** Повторный /start сохраняет ID и цель; отсутствие цели не позволяет подтвердить запись на Trial.

**Правила основного пути и отказов.**

1. Receive durable `/start` and verify external identity; transaction get-or-create Student; repeat returns existing Student, never reset.
2. Load computed Student Context, Agent onboarding starts/continues. Save main goal as soon as expressed, optional name/timezone/skills/CEFR as learned; use typed idempotent updates. Only main goal required for Trial, not all profile fields.
3. Goal refinement updates same current goal during onboarding. Self-Reported Skills structured JSONB, no score. Return confirmed facts to Agent; context is freshly calculated on each new turn/lesson.
4. If mutation timeout, query/retry same operation. No creation by arbitrary message, stale worker or deletion-in-progress identity. Agent personal memory is not substitute for structured profile. Lifecycle computed from independent facts.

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

**Правила основного пути и отказов.** Проверки admission и окно −5/+15 сохраняются. Media First предшествует join/resume mutation. Core/Agent согласуют одну пару `voice_session_id + connection_epoch`; readiness loss инвалидирует её однократно, сбрасывает оба ready-факта и приостанавливает generation/timer до восстановления. Mute не является readiness loss. Runtime effects дополнительно защищены execution fence (§10.3). Для первого старта Core атомарно проверяет барьер/Stop Intent и сохраняет started_at; Agent ждёт ACK до таймера/приветствия. Начатый урок после допустимого recovery или expiry подписки продолжается без нового старта. End относится ко всему указанному Lesson, а старый session ref не отменяет намерение завершить его текущее исполнение. До started_at explicit End → Cancelled, technical startup failure → Interrupted; после старта исход определяется §10.1. Terminal outcome и jobs анализа/материализации фиксируются надёжно и независимо; анализ не блокирует освобождение gate. Окно восстановления определено в §4.3. SDK timeout, cleanup и точные wire forms требуют проверки, без нового сервиса.

### CF-005 — Lesson Analysis & Initial Assessment / Voice Assessment

**Сценарий:** после разговора обновляются локальные знания и оценка речи, независимо от UI.

```mermaid
sequenceDiagram
 participant A as Agent
 participant C as Core API
 participant W as Core Worker
 participant D as LLM
 participant P as PostgreSQL
 A->>C: immutable LessonResults
 C->>P: accept once and enqueue
 C-->>A: durable acknowledgement
 W->>A: fetch history + available timing evidence
 alt Trial
  W->>D: Initial Topic Findings and Voice rubric
 else Regular
  W->>D: Topic Observations and Voice rubric
 end
 D-->>W: typed evidence, categories or insufficient
 W->>W: validate schema / provenance
 W->>P: lock student, apply in source order, reconcile, recalculate
```

No material → no fabricated findings; occurred Trial still allows Roadmap. Same lesson/result does not apply twice. Analysis and delivery independent of runtime gate. Per-topic source boundary prevents older lesson undoing newer UI completion; criterion EMA chronological and independent of P. §5.2, §5.4, §5.7, §11.3.

### CF-006 — Initial Roadmap Generation

**Сценарий:** ученик согласует target, получает полный путь даже при неполной диагностике.

```mermaid
sequenceDiagram
 participant S as Student
 participant A as Agent
 participant C as Core API
 participant W as Worker
 participant D as LLM
 participant P as PostgreSQL
 S->>A: agree goal and target
 A->>C: confirmed goal update
 C->>P: save and enqueue
 W->>P: load initial Knowledge and catalog
 W->>D: classify elective relevance
 D-->>W: classifications of existing IDs
 W->>W: union curriculum and problem topics, close dependencies
 W->>P: reconcile and save readiness + delivery job
```

Core initializes once, includes required Unknown/Presumed/NotKnown independently of P≥80; excludes Known by default. LLM relevance only. Stable order and guard §5.3. Task starts 0%, set generated on first available open. Roadmap summary + PDF accepted delivery required as before.

### CF-007 — Roadmap Read, Task Selection & Generation

**Сценарий:** ученик открывает доступную Task в Mini App, не начиная звонок.

```mermaid
sequenceDiagram
 participant M as Mini App
 participant C as Core
 participant W as Worker
 participant D as LLM
 participant P as PostgreSQL
 M->>C: get Roadmap
 C->>P: read states and prerequisites
 C-->>M: ordered tasks and recommended next
 M->>C: open chosen task with operation ID
 C->>P: check access; get/create generation intent
 alt Existing set
  C-->>M: canonical exercise set
 else New set
  C-->>M: pending
  W->>D: generation input
  D-->>W: theory + 5 definitions
  W->>P: validate and persist once
  M->>C: read task snapshot
  C-->>M: same canonical set on future opens
 end
```

No reading/selection/generation declares Task started. Any accessible Task allowed; unavailable dependency returns reason. Voice Lesson independent. Lost response/reload uses same generation identity. No regenerate on pause/error; no old stage/action selector.

### CF-008 — UI Exercise Execution & Tutor

**Сценарий:** ученик решает упражнение, просит помощь или откладывает, затем продолжает.

```mermaid
sequenceDiagram
 participant M as Mini App
 participant C as Core API
 participant A as Agent Tutor
 participant W as Worker
 participant P as PostgreSQL
 M->>C: actual start (stable op)
 C->>P: check entitlement, prerequisite and task
 opt Contextual help request before answer
  M->>C: tutor turn scoped to exercise
  C->>A: context + turn identity
  A-->>C: response + scoped help evidence
  C->>P: persist help provenance before response made available
  C-->>M: tutor reply
 end
 M->>C: submit answer or explicit unknown (stable op)
 C->>P: reserve accepted first attempt or practice retry
 alt Closed or explicit unknown
  C->>C: deterministic check
 else Open
  C->>P: enqueue immutable answer and criteria
  W->>W: typed LLM verdict then validate
 end
 C->>P: atomic accepted result / completion / score update
 C-->>M: canonical feedback and updated snapshot
```

Diagram illustrates separate calls; help is optional before or after any checked response. First independent result immutable, assisted pre-answer no independent evidence, progress distinct checked; skip no effect. If async judge, response pending and subsequent current snapshot; retry same operation. On 5 checked Task Completed/P=20/Known, reconcile; no Completion Bonus. Repetition voluntary no duplicate evidence. Use cases §5.6/§10.4 with transactional boundary independent from Lesson.

### CF-009 — Problem Detection & Task Lifecycle

```mermaid
sequenceDiagram
 participant W as Core Worker
 participant P as PostgreSQL
 participant M as Mini App
 participant C as Core API
 W->>P: lock student and read Topic / completion boundary
 W->>W: order and apply eligible topic evidence
 alt P >= 80
  W->>P: Not Known; add or reuse current task
 else P <= 20
  W->>P: Known; exclude current unfinished task
 else Intermediate
  W->>P: retain status or Unknown to Presumed
 end
 W->>P: reconcile prerequisites and ordering, preserve history
 M->>C: read updated Roadmap
 C->>P: load authoritative projection
 C-->>M: snapshot
```

No consent/proposal gate. P updates during In Progress too. New Task ID and set on recurrence after Completed/knowledge-based exclusion. Threshold after all observations, not each one. Goal-based exclusion/restore distinction. Source order prevents stale evidence from crossing the completion reset.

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
Substantive new goal creates new current record/history; parameters update existing. Mark roadmap updating and reconcile by CF-006; preserve relevant IDs/progress, exclude only no longer necessary (problem-driven confirmed gaps retained), restore appropriate unfinished goal-excluded Tasks without resetting. New confirmed problems after Completed/knowledge-based Excluded generate new Tasks. Never reinitialize Known from changed CEFR/goal. Schedule/deadline only update forecast.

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

On lesson create schedule −24h/−5m reminders, skip elapsed; reschedule/cancel invalidates old by revision; dispatch revalidate status/time/entitlement. Core deterministic templates, Agent dialog payload durable; one in-flight per chat, relative dialog order preserved, urgent reminders may overtake. Telegram acceptance != read; receipt to Agent; D1 retry unknown bounded same payload, duplicate possible. Roadmap summary + full deterministic PDF, stable artifact, grouped accepted delivery prerequisite purchase. Persist relevant delivered service message into Agent history without LLM. Failure doesn't roll back business fact; retry independent. Notification/receipt IDs stable, no regenerated responses. Exact storage/retry/group semantics TBD.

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
| Agent→Core | get_student_context | student_id → profile/goal/lifecycle, per-skill reference, nullable/preliminary Assessment, roadmap/schedule/access/relevant Topics |
| Agent→Core | update_student / update_goal | typed fields, student_id, operation_id → confirmed value/revision |
| Agent→Core | schedule_trial | starts_at + timezone/duration, student_id, operation_id → confirmed Lesson; no slot_id |
| Agent→Core | reschedule/cancel_lesson | lesson_id, time or reason, operation_id → confirmed state |
| Agent→Core | set_regular_schedule | student_id, recurrence, operation_id → confirmed schedule and nearest eligible lesson if any |
| Agent→Core | get_lesson_context | lesson_id → ownership/type/timing/goal/permissions/learning context |
| Agent→Core | get_tutor_context | trusted student/task/exercise identity → scoped Theory, prompt, answer/results, feedback, help context and relevant learning state; no arbitrary foreign student access |
| Agent→Core | record_tutor_help (logical SHOULD) | stable operation ID, scope and source of delivered/available help, material disclosure classification, trusted runtime fence when sync → canonical provenance; not an exercise result or score |
| Agent→Core | lesson_started | operation_id, lesson/session/conversation, connection_epoch + runtime fence → Core started_at committed once after the current barrier, ACK before timer/greeting |
| Agent→Core | register/renew/release_execution_fence | trusted student/execution identity, monotonic execution_epoch, confirmed claim lease boundary, stable operation ID → canonical fence acknowledgement (§10.3) |
| Agent→Core | lesson_results | immutable result envelope with end_stage/required_stages_completed/farewell_delivered → durable acceptance; authenticated background delivery, not an active runtime mutation (§10.1) |
| Agent→Core | get_operation_result | scope+operation_id → prior canonical result or unknown/not found per contract |
| Core→Agent | text_turn | request_id, student_id, ordered frozen message batch → turn ID, ordered responses, status |
| Core→Agent | contextual_tutor_turn (logical SHOULD) | stable request_id, student/task/exercise scope, ordered learner messages and canonical context → scoped responses and help provenance, same Sasha/memory, admission fence |
| Core→Agent | delivery_ack / service_message | stable message/delivery ID, outcome, external ID, content where relevant → idempotent receipt/history event |
| Core→Agent | prepare_voice_session | request_id, student/lesson/type and current connection binding → reservation/session/conversation/workflow/room; ready/start control bound to voice_session_id + connection_epoch |
| Core→Agent | end_voice_session | operation_id, session_id, reason → durable stop intent ack |
| Core→Agent | get_voice_session | session ID scoped → technical readiness/status/termination |
| Core→Agent | get_conversation_history | conversation ID + immutable cutoff/range + pagination → committed transcript with stable message IDs/sequence, source occurred_at, roles, workflow stage and available interruption/playout/STT and reliable speech/pause timing or scoped audio reference; missing facts stay unknown (§10.4) |
| Core→Agent | delete_student_data | stable deletion operation, student_id → durable ack then verified completion; exact protocol TBD |

**Analytical boundaries:** RunTopicObservations, RunInitialAssessment, RunVoiceAssessment, GenerateExerciseSet and EvaluateOpenAnswer are typed Learning functions (§5), not mutation APIs for a model. Core loads trusted source facts and applies validated results. Student Context separates initial diagnostic references from current computed scores. UI start, result and voice evidence semantics §10.4. W3C tracing uses trusted headers (§13.3), not a new business JSON field for every trace.

### 10.0. Public Mini App contracts

| Операция | Обязательная семантика |
|---|---|
| `GET /lessons/{id}` | Read-only Unified Snapshot: Lesson facts, availability `can_join/can_resume`, current voice_session_id/connection_epoch/readiness, Timer Snapshot, completion, revision/server_time and pending `stop_intent {id, accepted_at}` |
| `POST /lessons/{id}/join` | Explicit `intent: join / resume`, current admission checks; token/session/connection_epoch and fresh Snapshot; not a business start |
| `POST /lessons/{id}/ready` | `{voice_session_id, connection_epoch, ready: bool}` for the current connection; one stale/duplicate loss event cannot repeatedly advance epoch; HTTP success alone does not mean started |
| `POST /lessons/{id}/end` | Authorized lesson-scoped durable intent; canonical intent persisted before `202`; block Join/Resume/Ready/start and finish independently of browser; session ref is diagnostic |

Telegram initData is checked on every public request; client student IDs, trace IDs or execution rights are not trusted. End freshness policy must preserve the ability to finish an already started lesson. Exact TTL/skew/header/error wire forms remain implementation/security verification within the approved contract. Repeated End and a new client after reload reconcile with canonical Stop Intent/current Snapshot instead of creating parallel stopping operations. Terminal Lesson never reactivates. Timer Snapshot projects Agent elapsed/running/as_of with freshness binding; Core does not run a second teaching timer. Frontend telemetry ingress remains a separate technical boundary under SP-03, not a fifth lesson operation.

### 10.0.1. Public Learning APIs (logical names/routes SHOULD)

All calls authenticate Telegram initData + server-resolved student; verify ownership, paid period for exercise execution/Tutor, and current task readiness where applicable. Issued initial Roadmap remains available independent of purchase. Do not mix voice readiness/session identity with UI exercise identity. Exact HTTP status codes, schema and route naming to be frozen with SP-03. Existing voice endpoints above unchanged.

| Operation | Input → output / invariant |
|---|---|
| GET /learning/roadmap | current goal, ordered tasks with reason/status/progress, availability/blocked prerequisite IDs, recommended next, history/readiness/forecast; read-only |
| GET /learning/assessment | per-skill Voice Score, Bonus, final score, Overall/CEFR, nullable/preliminary flags; no fabricated numbers |
| GET /learning/tasks/{id} | task snapshot, stable set if ready, theory, help state, exercise projection and permitted feedback; read-only, no generation as GET side effect |
| POST /learning/tasks/{id}/open | operation_id, paid access/availability; ensure canonical generation intent, return ready set or pending/failure; does not start Task |
| POST /learning/tasks/{id}/exercises/{exercise_id}/start | explicit actual practice, stable operation_id; Task start once, no checked progress |
| POST /learning/tasks/{id}/exercises/{exercise_id}/submit | operation_id + typed answer or explicit_unknown, attempt semantics derived/validated in Core; canonical result, feedback, progress/status and current assessment or pending |
| GET /learning/operations/{id} | scoped committed/pending/failed outcome for recovery, no mutation |
| POST /learning/tasks/{id}/tutor/turn | stable request_id + optional exercise scope, learner message(s) → Agent response/operation status; Core tracks material help provenance before making help visible; not checked result |
| GET /learning/tasks/{id}/tutor/history | own scoped context/history via Agent; not a new Core conversation store |

A new correct answer after feedback is repetition, not a new independent result. Intentional practice of completed/excluded historical exercises is read/practice only, no progress/bonus effects; exact availability within paid access/UI rules coordinated with SP-03. User can pause/back without mutation. Pending open-submit/grade recovery returns same identity. Never expose private answer key before appropriate feedback/help. Contract fields above logical, not independently approved API wire freeze.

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

Обычное истечение Lesson Timer инициирует wrap-up на safe boundary; `lesson_time_limit` само по себе не означает Completed. Окно восстановления определено в §4.3. Hard cap требует отдельной проверки. Core сериализует start и Stop Intent под одним Lesson lock: если start commit был первым, End относится к начатому уроку; если intent был первым, late start отклоняется. Terminal outcome не переписывается поздним callback; противоречащий snapshot/result не переоткрывает урок и диагностируется.

Agent прекращает media/execution, flushes committed history и в своей локальной транзакции сохраняет terminal Conversation/workflow, immutable cutoff и три независимых job: extract_personal_memory, generate_conversation_summary, deliver_lesson_results. Recoverable disconnect не запускает terminal jobs. Admission освобождается после фактической остановки и отзыва runtime fence, не после assessment. Final-result delivery выполняется background job с обычной s2s auth, scoped immutable result identity и идемпотентностью; **действующий runtime fence уже завершённого worker для этой доставки не требуется**. Это не разрешение выполнять новые пользовательские mutations от stale runtime.

Core принимает результат надёжно один раз, проверяет lesson/conversation/source binding и классификацию, сохраняет terminal outcome и ставит анализ/материализацию независимо. Анализ не задерживает release, следующую Telegram-реплику или следующий Lesson. Trial запускает Initial Topic Findings + Voice Assessment, Regular — Topic Observations + Voice Assessment. Неполная история явно помечается, источник остаётся immutable; нет Agent-generated authoritative assessment и отдельного record_observation пути.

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
 W->>W: Topic analysis + Voice Assessment
```

### 10.2. Cross-specification change register

SP-01 v3.0, SP-03 v2.0 and SP-04 v1.2 are aligned with the following logical contracts. Exact wire DTOs and integration tests remain to be implemented and verified.

| Area | Compatibility update required |
|---|---|
| SP-01 Trial workflow | CR-003 five stages, 20/15, Roadmap irrespective purchase; no mandatory sales pitch/repeated Trial due insufficient data; return immutable history and available timing evidence |
| SP-01 Regular | Conversation → Wrap-up; no Roadmap Practice/Teaching Action start or stage transitions; voice history/available media provenance for topic and rubric analysis |
| SP-01 context/tools | Student Context uses current Skill/Overall and local knowledge; remove old step, stage/action/result, accept/decline problem/exclusion commands; add scoped UI Tutor context + help provenance contract |
| SP-01 Telegram/Agent admission | Preserve frozen ordered batch, voice priority, response delivery receipts, one interactive execution; shared persona and memory for Tutor |
| SP-01 voice reliability | Retain Media First, connection_epoch readiness/start ACK, execution fence, lesson-scoped durable End, independent finalization jobs and immutable source |
| SP-03 | Existing voice snapshot/join/ready/end unchanged; paid UI Roadmap, assessment, 5 exercises, Theory, feedback and tutor; stable operation recovery; null/preliminary and blocked task states, no answer-key leaks |
| SP-04 | New contracts, calculations, source-order races, independence/idempotency/reconciliation, grading/content/Voice Rubric evaluations, retain infrastructure and unaffected voice/Telegram/payment cases |

The compatibility register is not authorization to change previously agreed voice security, SDK/media or billing mechanics. Exact routes/API/SDK verification remain open.

### 10.3. Runtime Execution Fence — получатель Core проверяет право исполнителя

Agent сохраняет владение admission/claim/lease и фактической остановкой media. Core хранит на существующем Student только технический tuple `{execution_id, execution_epoch, lease_expires_at}` для проверки входящих runtime mutations. `execution_id` ссылается на существующий Text Turn/Voice Session, `execution_epoch` монотонно растёт в student scope при смене поколения claim под действующим Agent gate. Ни отдельного сервиса полномочий, ни таблицы gate, ни новой business state machine не добавляется.

1. **Register.** До первых Core effects Agent регистрирует trusted execution tuple со стабильным operation ID. Core под Student row lock принимает более высокий epoch и возвращает ACK. Старое поколение после этого не может выполнить новый effect. Agent не допускает новый runtime к mutations до ACK и по-прежнему обязан фактически остановить прежнее media до параллельного запуска.
2. **Renew.** Продление того же execution/epoch допустимо только пока зарегистрированный Core deadline ещё не истёк и в пределах подтверждённой границы соответствующего Agent claim. Произвольное время модели или клиента не даёт прав. Late renewal не оживляет истёкший/отозванный epoch; восстановление права требует нового поколения existing claim.
3. **Release.** После остановки Agent отзывает тот же tuple, делая lease_expires_at истёкшим; high-watermark epoch сохраняется. Release большего уже выделенного epoch тоже продвигает high-watermark в отозванном виде: запоздалый register не должен оживить остановленный claim. Release старого epoch не отзывает новое исполнение. Повторы идемпотентны.
4. **Mutation.** Каждый новый Agent runtime write несёт trusted execution tuple вне аргументов LLM. Core после получения Student lock проверяет актуальную identity/epoch и deadline по текущему времени Core, затем под тем же транзакционным порядком валидирует предметное состояние и фиксирует effect/idempotency result. Внешних HTTP-ожиданий внутри этой транзакции нет. Недоступная/истёкшая/несовпадающая авторизация не превращается в разрешение записи.
5. **Known outcome.** Повтор уже committed операции с тем же business payload возвращает прежний canonical result без нового effect, даже если исходный runtime lease уже закончился. Execution authorization envelope не входит в fingerprint business payload; текущий законный владелец может сверить/повторить ту же операцию после recovery. Первый ещё не совершённый effect всегда требует актуального fence. Изменённый business payload под тем же operation ID — conflict.

Register/renew/release выполняются существующими API/runtime/recovery paths; потерянный ответ сверяется по тому же ключу. Истечение lease защищает Core даже до появления нового epoch. Core не выдаёт и не продлевает права за подтверждённую границу Agent claim. Clock skew, консервативное отображение deadline, duration/heartbeat cadence и lease overlap проверяются существующими ARCH-SPIKE-003/CORE-SPIKE-004; это технические параметры реализации, не новые продуктовые gates.

`connection_epoch` Lesson защищает readiness текущего подключения, а `execution_epoch` — серверного worker. Их нельзя использовать взаимозаменяемо. `lesson_started` и синхронные tools проверяют оба применимых scope. Idempotent LessonResults, delivery receipts и другие отдельные durable source-bound jobs авторизуются своим сервисным/предметным контрактом, а не требуют вечного активного lease прежнего runtime.

### 10.4. UI exercise provenance and authoritative source ordering

The previous Teaching Action Start protocol (lesson-scoped start with stage attempt and P/K/S cutoff) is SUPERSEDED for learning. Voice history still requires reliable source sequence and immutable cutoff; runtime fence and readiness continue for voice mutations.

**UI operations:** explicit start distinct from read/open; operation identity retained before mutation, actual exercise start fact is idempotently persisted. Result scope student+task+exercise; Core validates current ownership, paid access, prerequisite, generation version, accepted attempt and independence facts. Immutable first independent result separate from checked fact; checking another response or repetition doesn't create another distinct result. Protected expected answer/criteria loaded server side. Async open evaluation bound to the exact accepted answer and criteria. Never hold transaction over LLM. Under Student lock revalidate before commit, so concurrent completion/exclusion/entitlement changes cannot double-increment or resurrect. Already committed operation reconciles even after access/Task state changes; new effect must be legitimate. Record help facts by exact task/exercise/source delivery, first wrong cannot be replaced by assisted correction. No Lesson ID, Voice Session or readiness precondition for exercise operation.

**History/source contract:** Agent exports committed messages with message_id, conversation_id, monotonic sequence_no within Conversation, roles, workflow stage, original occurred_at, actual available interruption/playout/STT and audio/timing evidence, missing remains unknown. Technical reconnect doesn't reset Conversation order; no gapless requirement. Source time != callback delivery time or paused lesson timer. No timing inference from clean transcript for Fluency. Preserve reliable ordering across lessons based on business/source chronology; verify mapping across services in SPIKE-004.

**Completion boundary:** fifth checked result commits Task Completed + P=20/Known under Student lock, store server authoritative completion event time and identity. During topic evidence apply skip observations from before that reset, even if analysed later; if lesson spans reset use only eligible newer source episodes. If order cannot be established reliably, skip topic observation with reason, not apply stale evidence. Voice Criterion EMA unaffected by topic reset; chronological per-student lesson order and one accepted analysis. No second history pipeline or event-sourcing framework. Exact event clock correlation/precision, dedup and source cutoff fields SHOULD be verified, not trusted to LLM or client time.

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
 participant M as Mini App
 participant C as Core
 W->>W: fetch and classify lesson N
 M->>C: submit final exercise
 C->>C: commit completion & P=20 boundary
 W->>C: apply validated lesson N
 C->>C: validate topic source vs reset; preserve newer facts
 C->>C: ordered Voice EMA; recompute scores & roadmap
```

Use per-student ordering for accepted lesson analyses, without stopping new lessons. Individual LLM requests may run concurrently, but apply each valid analysis chronologically once (wait earlier pending or mark terminal failure per existing policy, no stale replay after later accepted analysis). Under Student lock re-read Topic, completion boundary and task state; filter pre-reset observations, update P once in source order then thresholds. A voice lesson may span UI completion; compare source occurrence vs durable boundary, not job arrival time. Topic reset does not skip Voice Assessment; criterion scores update using chronological lesson source. No double application by retry, no repeated Trial initialization over newer progress. Serialize UI result/help and completion/exclusion effects under same Student locking discipline; no transaction spans remote judge. Keep frozen content and confirmed checked outcomes even if generation/judge fails or task becomes unavailable; uncommitted results require current guard before new effect. Precise clocks/same-time and pending result recovery are integration verification, not new scoring semantics.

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
| sync progress during analysis | revalidate only affected facts; do not undo newer checked progress or apply pre-completion topic evidence after reset; ordered independent Voice EMA |
| schedule/renewal jobs race | one nearest occurrence, one pending renewal per period |
| delivery timeout | D1 retry same payload, possible duplicate external message |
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

### Выбранные технологии и организация кода

MUST Go idiomatic modular monolith, pgx + sqlc + Goose, Chi + oapi-codegen, River contingent on spike, thin LLM Client, API/Worker same source, slog + OpenTelemetry + OpenObserve + Langfuse (R-006). Prompts/versioned catalogs in Git; typed LLM structured output and schema validation; no generic AI orchestration framework in Core. OpenRouter was proposed, exact provider/config TBD. Python Agent stack remains SP-01, TypeScript Mini App. Local compose PostgreSQL+pgvector and LiveKit from SP-01 F01; Core configuration/migrations/health/readiness integrate; target deployment unified Docker Compose including observability; separate implementation tasks after main functionality (INFRA-Q06 B), exact sizing/config TBD. Example organization SHOULD:

```text
core/
  cmd/api/
  cmd/worker/
  internal/students/
  internal/lessons/
  internal/learning/{catalog,analysis,roadmap,execution}/
  internal/billing/
  internal/telegram/
  internal/notifications/
  internal/platform/{db,queue,llm,auth,observability}/
  api/openapi/
  migrations/
  catalogs/
  prompts/
  tests/
```

Avoid artificial abstraction layers and package cycles; domain rules testable without network; use cases orchestrate tx, adapters isolate external calls. Generated sqlc and API types not domain authority; stable contracts checked in CI. No universal repository or dependency injection framework required. Deployment one API process and Worker process scalable independently, same codebase/config version; migrations before serving, graceful drain, health checks distinguish dependencies; scaling must preserve concurrency invariants. Suggested sequencing: infrastructure/catalog/model → student/lesson/telegram reliable paths → Agent contracts → learning execution/analysis/roadmap → delivery and scheduling → founder payment integration → end-to-end harness; exact implementation backlog separate, not created here. Dedicated Unified Observability integration/verification tasks follow main implementation per INFRA-Q06 B; security/payload policy verified before enabling production capture. R-005 test/evaluation requirements remain part of functional work.

<a id="section-13"></a>
## 13. Observability, Testing & Spikes

**Решения:** CORE-ADR-098–100, R-005, R-006.1–006.7; SP-01 v3.0 §13, ADR-010. Раздел описывает итоговый общий стандарт для Core и Agent Service, синхронизированный на уровне спецификаций. Observability (наблюдаемость кода и исполнения) не следует путать с Observations (педагогический анализ регулярного урока).

### 13.1. Зачем нужна единая наблюдаемость

Представьте, что Саша неожиданно вернулся к ранее завершённой теме. Причина может быть в классификации LLM, применении старого анализа, выборе Task или ошибке сохранения Exercise Result. Финальная реплика не объясняет, что произошло. Нужно связать входные данные, решение и подтверждённую запись. Разработчик или coding-агент должен найти причину по существующим данным, без необходимости сначала добавить временные print/log statements и заново провести урок.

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
| Problem Score / Criterion Voice Score / Exercise Result update, SQL, отдельный LLM request внутри use case | Дочерние Spans, не новый Trace |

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

Regular Lesson: admission, voice initialization, каждый voice turn, finalization и analysis имеют отдельные Trace IDs с общим lesson_id. LiveKit dispatch передаёт только необходимый технический контекст, не transcript или профиль; точный propagation механизм проверяется. Reconnect может создавать новый технический trace/session без смены Lesson ID. Внутри turn LLM generation и Core tools причинно связаны; postlesson Topic/Voice updates имеют собственный job Trace, а UI result — отдельную correlated execution. Долгий lesson_id — корреляция, не Span, который нужно держать открытым весь звонок.

```mermaid
flowchart LR
 A[Join trace] -. link .-> B[Voice initialization trace]
 B --> C[Voice turn trace 1]
 B --> D[Voice turn trace 2]
 C --> E[Finalization trace]
 D --> E
 E -. span link .-> O[Observations job trace]
```

Topic Observations / Voice Assessment: один trace попытки job включает immutable transcript, доступные timing/audio references, input, LLM generations (retry отдельные), validation, source-bound application of Problem Score and criterion EMA, Knowledge Status, reconciliation, Skill/Overall/CEFR and commit. Exercise content and open grading jobs each have their own trace and links to intake, with task_id/exercise_id and operation identity.

```mermaid
flowchart TD
 A[lesson.analysis.execute] --> T[transcript.load]
 A --> I[observations.input.build]
 A --> G[observations.generate]
 A --> V[observations.validate]
 A --> P[learning.apply_observations]
 P --> K[knowledge_lifecycle.resolve]
 P --> S[problem score update with source boundary]
 P --> VQ[criterion voice score update]
 P --> U[knowledge_status.update]
 P --> R[roadmap.reconcile]
 P --> C[skill overall and cefr calculate]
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
| INFO | Нормальные значимые события/решения | Task Completed/Excluded, Lesson started, Knowledge Status change, ожидаемый отказ admission |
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

Одна Generation соответствует одному фактическому LLM-вызову, в том числе retry. В Langfuse термин Observation обозначает единицу телеметрии и не совпадает с педагогическим Observations. Text Turn может включать несколько Generations и tool calls; Topic Observations, Initial Assessment и Voice Assessment используют структурированный аналитический запрос, при retry — новые Generations. Отслеживаем все вызовы моделей Core и Agent: text/voice, memory extraction, summaries, Observations, Initial Assessment, relevance/problem inference. Не добавляем agent loop в Core и не переписываем SDK для tracing.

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

Пример: P=22, самостоятельный успех P_new=22×0.85=18.7. После всех observations итог ≤20; актуальная начатая Task исключается, история сохраняется.

```json
{
  "level":"INFO",
  "event":"learning.task.excluded",
  "message":"Learning task excluded after confirmed voice evidence",
  "student_id":"student-42",
  "lesson_id":"lesson-103",
  "analysis_id":"analysis-103",
  "task_id":"task-81",
  "topic_id":"grammar.present_simple",
  "rule":"problem_score_known_threshold",
  "reason_code":"voice_knowledge_confirmation",
  "source":{"type":"observations","evidence_message_ids":["msg-042"]},
  "before":{"problem_score":22,"knowledge_status":"not_known","task_status":"in_progress","task_progress":40},
  "decision_context":{"evaluated_problem_score":18.7,"threshold":20},
  "after":{"knowledge_status":"known","task_status":"excluded","task_progress":40,"problem_score":18.7},
  "outcome":"applied"
}
```

Общие timestamp/service/environment/trace fields опущены. По analysis_id можно найти предметный результат, по Trace ID — LLM generation, validator, rule and commit. Не записывать raw content/PII в общие логи.

Другой тип решения: Roadmap Selection. В DEBUG сохраняем выбранный task, prerequisite guard, comparator (CEFR, confirmed problem, relevance, catalog order) и skip reason. Exercise check logs operation_id/exercise_id, first/assisted/repeat semantics, checked count, independent outcome and commit; no answer text in ordinary logs. Assessment INFO records meaningful change incl. previous/new Skill/Overall/CEFR, known criterion coverage, source/rubric/config version; DEBUG EMA and bonus input/coverage/threshold without exposing raw student answer. Insufficient Evidence/old Topic observations skipped with reason, not converted to failure. Recalculation doesn't duplicate bonus effect. Example G-01 prior 50, lesson 57, new 52.1; not a CEFR promotion based on catalog coverage.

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

Инструментирование преимущественно в use cases и значимых domain operations. Чистая математическая функция не обязана сама логировать каждую формулу; use case знает источник, правило и commit. MUST различать вычисленное намерение и подтверждённую запись: `task.excluded`/`task.completed` как факт только после commit, не до rollback. Telemetry не часть SQL-транзакции и не business authority; сбой экспорта не откатывает commit. При crash между commit и логом предметная история остаётся истиной.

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

Например, expected Known, actual Not Known; Judge подтвердил correct independent_success. OpenObserve показывает корректный analysis commit, но P не изменился. Это сужает поиск до source-boundary/score/threshold rules, а не требует переписывать prompt. Или Voice criterion expected 52.1 actual 50: проверить insufficient/chronology/schema guard и EMA.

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

| Evaluated component | Human-reviewed rubric |
|---|---|
| Topic Observations | Correct existing Topic ID, outcome, actual learner evidence, distinction correction/help/repetition/no opportunity/STT noise; no duplicate, fabricated or business decisions |
| Initial Topic Findings | Justified status and provenance; no fabricated lower-level knowledge or self-report transformed to measured ability |
| Voice Assessment | Exact Product v6.0 Appendix A 10 × 7 × 3 descriptors; distinction insufficient vs low, valid evidence, assistance, separate reliable audio/timing requirement Fluency; compare criterion categories to human labels, not arbitrary 0–100 choices |
| Roadmap relevance | Existing Topic IDs, aligned High/Medium/Low judgment, no invented IDs/order or scores |
| Exercise generation | Five distinct tasks, correct Topic/level, progression, format and grading-key correctness, personalization without answer leakage or irrelevant difficulty; recurrence content novelty with prior Topic exercises in context |
| Open grading and contextual Tutor | Accept valid equivalents, target ability not irrelevant minor errors, explain mistakes, materially disclosed answer recognized, no unauthorized result/state mutations |

Reference examples are prepared and reviewed by humans; Judge is separate from production model. No unified "good response" rubric. Product v6.0 Appendix B AS and VA cases are acceptance fixtures; add deterministic assertions for exact formulas, topology, score null/preliminary, exercise result/independence and concurrency cases.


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



**Learning Engine v6.0 test matrix (MUST business invariants):**

| Layer | Scenarios |
|---|---|
| Unit | P initialization and all four outcomes, final-of-lesson threshold/hysteresis; 20→81.47 recurrence, 80→18.53 exclusion; per-skill trial assumptions and missing reference; topological ordering/availability, auto-add out-of-program confirmed problem + prerequisites; retain problem-driven task and prerequisites on 80→68 and goal change until Completed or P≤20; checked distinct/5 and no separate completion bonus; all anchors and weights, criterion EMA first/insufficient, partial/null, exercise window and q≥0.7, C=min(1,N/5), max bonus, AS-18 defensive clamp with synthetic V=98/B=6 and separate real V=98/E=100/C=1 → B=0.6/G=98.6, unrounded CEFR, no decay |
| Integration | Idempotent immutable set generated once, duplicate open/submit/reload, generation invalid/race, recurrence generation uses prior Topic exercises and rejects exact duplicates, no extra independent evidence for duplicate content under new exercise_id, first wrong then assisted correction; pre-answer help not independent, explicit unknown, skip, repeated practice; five checked exactly once with P reset; started exclusion preserves progress; goal-based restore vs fresh recurrence; blocked child on prerequisite regression; source ordering before/after completion, delayed result/retry, concurrent word/grade/reset, one analysis per lesson, deletion fences |
| Contract | Core↔Agent immutable source and audio/timing limitations, typed categories/observations and help provenance; Core↔UI nullable/preliminary states, paid/ownership guard, canonical pending/retry/snapshot, no correct-answer leakage; existing voice fixation/End/admission unchanged |
| System | Trial → initial incomplete or full diagnostics → free Roadmap delivery → paid voice-only path and independent UI path → evidence-driven updates; no Tasks/blocked prerequisites or skipped exercises never gate voice; tutor shares persona with voice/Telegram, not a second concurrent interactive runtime |
| Evaluation | All AS-01–23 and VA-01–16 from Product v6.0 Appendix B; human-reviewed real/synthetic audio/transcript cases; rubric calibration; generation and grading quality including equivalence; Judge and deterministic assertions separately reported |

Do not create a new testing infrastructure for these cases; extend existing R-005 component/system harness and SP-04 update. Cases are target requirements, not claim of executed tests.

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
| Business reliability | Lesson finalization, Initial Assessment, Topic Observations, Voice Assessment, roadmap generation, exercise set/grade, Tutor delivery and Telegram delivery failures |

Minimum dashboards: System Health (components/resources/HTTP), Learning Engine & Background Jobs (queue and analysis reliability), LLM dashboard in Langfuse (models, usage/cost, latency, evaluations). Do not build custom monitoring frontend or duplicate the full LLM dashboard in OpenObserve. INFRA-Q03 B: manual monitoring via dashboards; automatic alerts, technical Telegram alert chat and incident management outside current scope. Do not implement alerting as an MVP requirement. Need inspect observability health manually; if backend unavailable its own dashboard cannot signal failure. Health checks and export failure diagnostics remain useful, not automatic alerting.

#### 13.9.4. Production access and failure policy

MUST provide coding-agent diagnostic access to production when authorized (logs, traces, metrics, permitted Langfuse payloads, relevant read-only container state). Operational changes (restart, config change, migration, production deployment, data mutation) require separate permission. Latest INFRA-Q04 A narrows earlier CAD-Q04 B; not unrestricted root/write access. Technical read-only enforcement must be demonstrated for selected editions. If backend lacks necessary roles, restrict credentials/network/data access using a verified safe configuration or revisit choice; do not claim access is read-only without evidence. Production and test credentials separate. No credentials in traces or report files.

MUST best-effort telemetry: bounded queues, batching, memory/disk/time limits, bounded retries. Loss permitted on overflow; application continues if Collector/OpenObserve/Langfuse unavailable. Local Docker logs retained within rotation. Do not retry committed business mutation because telemetry export failed, do not roll back confirmed state, do not block model calls or evaluation PASS/FAIL on telemetry export. Metrics about export failure and local logs can reveal degraded observability where available. Resource isolation matters: a full telemetry disk or unbounded memory should not indirectly stop application. Exact queue limits, exporter timeouts and disk budget TBD after measurements.

### 13.10. Architecture Spikes, implementation sequencing & DoD

R-006.7 INFRA-Q06 B selects separate Observability tasks after primary implementation, not a mandatory unified upfront Spike or integration in every feature task. The architecture and final Business Diagnosability requirements remain agreed, but **development sequencing is changed**: core functionality can be implemented/tested before full Observability integration; dedicated tasks complete and verify the standard. BO-Q04's final DoD requirements apply to the finished architecture, not a per-feature prerequisite before the deferred integration. Existing basic logging/test reports may be useful earlier, but no new obligation to implement the entire stack before unrelated work. Do not mark deferred integrations implemented or observability acceptance passed. Before actual production payload capture or reliance on privileged diagnostic access, verify policy and technical safeguards.

| SPIKE / verification area | Objective and exit evidence |
|---|---|
| CORE-SPIKE-001 Queue & Concurrency | River transaction enqueue/dedup/claim, per-student ordering, restart/stale owner; reproducible proof of no duplicate logical effect |
| CORE-SPIKE-002 Learning Analysis Quality | Real Topic Findings/Observations/Voice Rubric contracts, evidence extraction, Topic/outcome classification, Insufficient vs low, reliable Fluency input, content/answer judgement, labeled human-reviewed fixtures; calibrate agreed starting parameters, no autonomous formula changes |
| CORE-SPIKE-003 Payments | Founder-owned provider integration, renewal/idempotency/reconciliation; explicit provider contract and tested payment invariants by founder |
| CORE-SPIKE-004 Core↔Agent Integration | Verify agreed batch/tools, UI Tutor scope and help/source chronology, reliable Fluency timing/audio availability, connection-epoch readiness/start ACK, lesson-scoped End/finalization, execution fence expiry/handover, delivery and independent jobs; actual contracts tested |
| Deletion non-resurrection (mandatory; ID TBD) | Stop/drain/fence Mem0, stale jobs, backup restore, payment race, telemetry/payload deletion policy; demonstrated no resurrection under retries/restart |
| Observability verification work (OBS-SPIKE-001 proposed grouping, not approved as one upfront spike) | Technical checks in separate tasks after main implementation: unified Compose, JSON Go/Python logs, W3C propagation, Span Links, LiveKit voice correlation, shared Trace ID and Langfuse generation routing, no payload leak to OpenObserve, actual API/CLI access and permissions, retention, failure behavior, CPU/RAM/disk measurements at 100% sampling |

For technical verification, provide pinned versions, commands, minimal reproducible example, actual evidence, PASS/FAIL/BLOCKED and limitations; no need to reimplement whole product to verify a particular integration. If mechanism unsupported, revisit relevant ADR with owner rather than invent own infrastructure. Observability checks can be grouped or split in backlog, exact IDs/sequence TBD; not an approval of previous INFRA-Q06 A. SP-01 existing technical spikes and ADR-010 tests remain applicable.

**Final Observability DoD (after dedicated work):** unified structured logs and trace correlation; meaningful business reasons and committed state visible; relevant LLM generations/versions/usage and permitted payloads available; no secrets or unapproved data; actual programmatic access for coding-agent; Test/Evaluation reports link to available traces; working retention and best-effort failure behavior; resource measurements, security and access verified. Apply relevant criteria, not require Generation/span per pure function. Demonstrate using actual tests and a diagnostic exercise (find error using existing evidence, distinguish failure layers). Record BLOCKED if necessary services/credentials missing. No claim of implementation/compatibility merely from architecture discussion.

<a id="section-14"></a>
## 14. Open Decisions & Consistency Review

Historical issues below retain IDs and priority; disposition updated for v6.0. This is specification review, not verification of implementation. P0/P1 priority is inherited; no new coding backlog generated.

| ID | Topic | Disposition |
|---|---|---|
| P0-001 | prerequisite deadlock | v6.0 single Topic Known guard within skill, topology/cycles validation, dependent UI temporarily blocked on regression, never Voice |
| P0-002 | standard plans | SUPERSEDED: five fixed UI exercises, optional Theory, no staged plans |
| P0-003 | finalization contract | Semantics closed in §§4.3/10.1: Core start truth, lesson-scoped End, terminal mapping and immutable runtime facts; wire implementation and SPIKE-004 evidence pending |
| P0-004 | concurrent charge | founder provider contract + one pending/unknown per period |
| P0-005 | deletion non-resurrection | mandatory technical spike |
| P1-001 | lifecycle guards | exact deterministic priority and Regular Learning boundary TBD |
| P1-002 | Trial workflow | CR-003 agreed |
| P1-003 | occurrence after cancel | invariant agreed, storage/recurrence key TBD |
| P1-004 | assessment sufficiency | No diagnostic sufficiency gate; null/preliminary/missing references, no A1 fallback as measurement |
| P1-005 | hypothesis resolution | SUPERSEDED K consent; one P per Topic, automatic exclude at <=20 regardless of start |
| P1-006 | related types | SUPERSEDED separate Problem Types/successors; single Grammar/Vocabulary Topic |
| P1-007 | CEFR reassess | SUPERSEDED coverage; criterion EMA + Exercise Bonus and unrounded Overall mapping §5.7 |
| P1-008 | roadmap reconciliation | reason-based history/restore; new Task on confirmed recurrence after knowledge exclusion/completion; unique unfinished identity |
| P1-009 | financial exceptions | founder: refunds/disputes/pricing/provider policy |
| P1-010 | next text before onboarding delivery | CSAR-007: confirmed Core facts prevent repeated actions; Agent final ack bound to existing workflow/message, no other workflow closed; implement typed receipt |
| P1-011 | full roadmap delivery | summary+PDF grouping/retry/final purchase gate |
| P1-012 | deletion final notification/tombstone | protocol/retention/fence TBD |
| P2-001 | calendar timezone/DST | exact recurrence and time storage semantics |
| P2-002 | voice readiness/reconnect cap | Current connection epoch/barrier and pause/resume semantics closed; 60-second recovery window per §4.3 requires device verification. SDK timeout/cap/clock parameters remain implementation/spike |
| P2-003 | score precision | numeric precision, threshold comparison, display rounding |
| P2-004 | alternate Action cycling | SUPERSEDED: no stage recovery; fixed five exercises, optional repetition |
| P2-005 | billing timezone | anchor/day boundary and DST |
| P2-006 | debounce settings | quiet/max, batch size, turn timeout |
| P2-007 | delivery retry/PDF/ack | retry limits, storage, immutable artifact, ack schema |
| P2-008 | Mem0/Langfuse/OpenObserve | deletion/drain, verified access/payload routing and trace policy; R-006 |
| P2-009 | backup/provider retention | purge/tombstones/financial retention |

### 14.1. Сохраняющиеся вопросы

Exact Goal Map and Topic catalog content; source/exclusion-reason persistence; target≤current goals; regular reschedule/overrun; revised roadmap delivery policy; exact public routes/auth and wire schema. Existing billing, delivery, scheduling, lifecycle and security open items retain disposition above. Catalog migration mechanics need explicit migration plan (§8). Do not reopen agreed v6.0 scoring/task/prerequisite decisions.

### 14.2. Дополнительные открытые вопросы v2.0

| Область | Что остаётся определить | Где закрывать |
|---|---|---|
| Observation semantics / source | Committed history, episode dedup/order, known source time vs UI completion; available timing for Fluency and real audio access | CF-005, SPIKE-002/004 |
| Initial diagnostics | Evidence sufficiency, conflicting findings, nullable per-skill reference and atomic one-time initialization; no fabricated fallback | SPIKE-002 / contract freeze |
| Knowledge / scoring | Precision, parameter and descriptor calibration against labeled cases; no arbitrary threshold changes | Product v6.0 §§11–13, SPIKE-002 |
| UI content and grading | Wire schema for generation/answer, equivalent responses, immutable set checks, retry/pending/operation response; context scoping and answer visibility | SP-01 v3.0 / SP-03 v2.0; wire freeze and implementation |
| Tutor help and concurrency | Authoritative disclosure evidence with delivered/visible ordering vs submit; reused single interactive Agent gate, voice priority; exact help classification wire and recovery | SP-01/SP-03/CORE-SPIKE-004 |
| Roadmap / catalog | Topic catalog content, stable order, skill compatibility, exact relevance input; no new problem type | Catalog and shared contract |
| Migration | Current legacy students/task/history, no unsupported scores, mapping and transition/rollback | Separate migration plan |
| Testing | Reproducible Testcontainers for component integration and Compose product slice per SP-04 TEST-ADR-017; Judge model/rubric, dataset/evaluation acceptance thresholds, CI modes and budget remain implementation/calibration details | R-005 / CORE-SPIKE-002/004, SP-01 ADR-010, SP-04 TEST-SPIKE-004 |
| Unified Observability | Docker log collection, SDK support/OTLP mapping, Span Links and shared Trace ID, no duplicated Generation, redaction/export isolation, actual APIs/CLI, pinned versions, resource limits | Deferred integration tasks, R-006.7 B |
| Production diagnostics & retention | Enforce actual diagnostic-only permissions, permitted payload policy, deletion/non-resurrection, retention and backup/provider constraints, local log rotation | Verify before production payload capture/access |
| Observability sequencing | Detailed backlog task split and IDs, final integration/release DoD; no mandatory upfront unified spike or per-feature instrumentation gate | Separate post-main implementation tasks |

No new autonomous decisions by coding-agents for unresolved rules. Do not revive P/K/S, separate Problem Types, mandatory Roadmap Practice or coverage CEFR. No extra mastery/avoidance accumulator, automatic production alerts, custom telemetry framework or unlimited production operational access. Wire schemas, migration and technical spikes not yet verified.

<a id="section-15"></a>

## 15. Decision Traceability

### 15.1. CORE-ADR register (reconstructed paraphrases)

The following 100 IDs preserve the coverage of the available decision summary. They are not verbatim ADR texts. Status default agreed in discussion; later overrides identified explicitly. Section references point to consolidated effective semantics. **Исторический реестр v1.3.** Формулировки и IDs ниже сохраняются для traceability. При расхождении действует §15.7 v2.0, §§1–14 и Product v6.0; старые ссылки на секции относятся к редакции v1.3. Это не параллельные обязательные правила.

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
| CORE-ADR-089 | Recovery rules, D1 unknown Telegram, started lesson may finish | §10–11 |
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

### 15.7. v2.0 effective decision register — Product Specification v6.0

Prior CORE-ADR/CF/CR/R/CSAR records above are historical; unaffected decisions remain binding. The identifiers in this table refer to the existing register, not new approved ADR numbering.

| Area / prior IDs | Effective v2.0 decision | Location |
|---|---|---|
| CORE-ADR-003/013, 045, CF-007 | Context/recommendation, not mandatory voice step; UI selection/read/generation not start | §§2–5, 10 |
| CORE-ADR-023–030, 033, CR-001/002/006, CSAR-005 | One Topic per skill, Knowledge key Student+Topic, no Problem Types or mandatory plans/successors; same-skill prerequisites require Known; five fixed exercises | §§5.1, 5.3, 5.5–6 |
| CORE-ADR-031–039, CR-004/005, R-001A/B, R-002.1–002.5 | Structured Topic evidence + 10 voice criterion categories; initial per-skill reference only, no A1 fallback; one bidirectional P with hysteresis; evidence even in progress; no K/S; no duplicate Trial evidence; boundary at Task completion | §§5.2, 5.4, 5.7, 10.4 |
| CORE-ADR-040–046, CF-006/010 | Full curriculum-driven + problem-driven, auto-reconcile; prerequisites/CEFR/confirmed problem/relevance/catalog order; forecast retained, no task count | §5.3 |
| CORE-ADR-047–053, CF-007/008/009, R-002.4 and CSAR-004 | UI Exercise set, optional theory, start actual practice, progress 5 checked, independent results and feedback, new Task upon recurrence; no voice action start/consent/recovery | §§5.5–6, 9–11 |
| CR-007 / R-003 / CSAR-006, CORE-ADR-036/039/046 | SUPERSEDED coverage assignment/retention; deterministic Criterion EMA 70/30, weighted skills, capped Exercise Bonus and Overall 25/25/50, CEFR intervals; missing/preliminary | §5.7 |
| CORE-ADR-058/069/073–075/083 | Paid UI access; voice reliability retained; new logical data/API model and source provenance, remove legacy action start ops | §§6–10 |
| CORE-ADR-054/055 | Additional Homework still deferred; ordinary UI Exercises in MVP | §§1, 5, 6 |
| CORE-ADR-098–100/R-005 | Reuse existing harness, add AS/VA, evidence/grade/generation and data races scenarios | §13.8 |
| R-006, CSAR voice readiness/End/fence/delivery | Unchanged platform standards, update learning-specific traces/examples only; no new service | §§4, 10–13 |

**Architecture concretizations (SHOULD, not new confirmed product choices):** generation and open-answer grading in existing Core Worker; logical table and HTTP operation names, immutable first-result/pending identities, stable topological ordering implementation, scoped Agent Tutor/help provenance protocol. These proposals make the v6.0 rules implementable and are subject to cross-specification review and typed contract freeze; no new technology stack or additional service.

**v2.0:** Product v6.0 aligned Core; replace Learning Engine end to end, data, CF-005–010, Learning APIs and affected reliability/evaluation rules. Kept historical register, architectural platform, scheduling, start/end/readiness, runtime fence, payments, reminders, deletion, observability and testing architecture in unaffected parts. SP-01 v3.0 / SP-03 v2.0 / SP-04 v1.2 synchronized at specification level; SP-00 after final revisions. This document does not assert implementation or a finalized migration plan.

Sources used for this revision: SP-02_Speaky_Core_Architecture_v1.3.md (base); Speaky_Personalized_Learning_v6_0.md (normative product); Speaky_Student_Assessment_and_Scoring_Model_v1.0.md and Speaky_Voice_Assessment_Rubric_v1.0.md (incorporated in Product v6.0). The initial SP-02 v2.0 revision left other specification files unchanged; the subsequent cross-specification audit aligned the current five-document set. CA-001–004 are targeted clarifications, not a new architecture or a change to the scoring formulas.
