# Speaky AI Agent Service
## Architecture Specification v3.0 — Product Specification v6.0 alignment

**Редакция:** 2 января 2027 · **Статус:** синхронизация согласованных продуктовых решений v6.0; технические spikes не считаются выполненными.
**Архитектурный baseline:** SP-01 v2.2, ADR-001–010, EF-001–006, F01 v1.1 и CSAR-001–009 в незатронутой части; Product Specification v6.0 и SP-02 v2.0 — действующие источники нового учебного цикла.
**Аудитория:** разработчики Speaky и coding-агенты.  
**Цель редакции:** синхронизировать Agent Service с двумя независимыми форматами обучения: голосовой практикой и UI Learning Tasks с контекстным AI Tutor. Сохранены согласованные инфраструктура, voice lifecycle, память, SDK, надёжность и принципы тестирования. Новые логические контракты уточняются при совместном contract freeze; см. §14.8.

### Как читать документ

Разделы 1–3 дают общую картину и определяют фундаментальные сущности. Разделы 4–8 последовательно раскрывают устройство агента. Раздел 9 объясняет, как его состояние переживает перезапуск. Разделы 10–13 показывают исполнение, надёжность, организацию кода и проверку результата. Раздел 14 фиксирует неизвестное и соответствие исходному baseline.

Термины вводятся в месте первого содержательного использования. Определения, обязанности и ограничения компонента следует читать вместе. Диаграммы — модели архитектуры, а не утверждение о наличии конкретных классов, SDK-методов или реализованных сервисов. Примеры и псевдокод поясняют семантику, а не заменяют контракты задач.

**MUST** — утверждённое требование baseline. **SHOULD** — предложенный способ реализации, который необходимо подтвердить. **TBD** — открытый вопрос, требующий решения. **SPIKE** — эксперимент, от результата которого зависит выбор механизма. Если пример не определяет точный контракт, не превращать его в обязательную реализацию. Сохранять утверждённые решения, изменения согласовывать отдельно. Термин не является основанием для создания одноимённого класса, таблицы или сервиса.

### Содержание

1. [System Overview](#system-overview)
2. [High-Level Architecture](#high-level-architecture)
3. [Conceptual Model](#conceptual-model)
4. [Agent Architecture](#agent-architecture)
5. [Workflow Architecture](#workflow-architecture)
6. [Context & Prompt Architecture](#context-prompt-architecture)
7. [Tool Architecture](#tool-architecture)
8. [Memory Architecture](#memory-architecture)
9. [Data Architecture](#data-architecture)
10. [Execution Architecture](#execution-architecture)
11. [Reliability & Security](#reliability-security)
12. [Implementation Architecture](#implementation-architecture)
13. [Observability & Testing](#observability-testing)
14. [Open Decisions](#open-decisions)

---

<a id="system-overview"></a>
## 1. System Overview

### 1.1. Какую систему мы строим

Speaky — персональный ИИ-репетитор английского языка. Его задача — не просто поддерживать разговор, а помогать конкретному ученику достигать учебной цели с помощью последовательной программы обучения.

Ученик знакомится с репетитором Сашей в Telegram, записывается на пробный урок, созванивается с ним через Mini App и получает персональную Roadmap. Дальше он независимо практикует речь на регулярных голосовых уроках и выполняет Grammar/Vocabulary Learning Tasks в учебном кабинете с контекстным AI Tutor. Саша сохраняет личность, личную память и учебный контекст во всех трёх поверхностях; Telegram остаётся каналом обычного общения.

```mermaid
flowchart LR
    A[Знакомство в Telegram] --> B[Запись на пробный урок]
    B --> C[Диагностический звонок]
    C --> D[Учебная оценка и roadmap]
    D --> E[Регулярные голосовые уроки]
    D --> G[UI Learning Tasks + AI Tutor]
    E --> H[Core: обновление знаний и оценки]
    G --> H
    H --> D
    D --> F[Общение в Telegram]
```

Схема отражает продуктовую идею, а не строгий граф переходов: оценка и roadmap могут обрабатываться асинхронно, обычное общение не обязано ждать их готовности. Детальные условия продукта задаются продуктовой спецификацией.

### 1.2. Почему обычного LLM-чата недостаточно

Если передать модели инструкцию «будь репетитором», она сможет отвечать ученику, но это само по себе не обеспечит запись на реальное занятие, соблюдение структуры урока, восстановление разговора после отключения или сохранение подтверждённого прогресса. Поэтому генерация диалога — только один механизм системы.

Нам необходимо разделить:

| Потребность | Архитектурное решение |
|---|---|
| Управлять расписанием, учениками, оплатой и учебным прогрессом | Бизнес-логика Speaky Core |
| Вести естественный текстовый и голосовой диалог | Сторонний Agent SDK |
| Соблюдать этапы урока и знакомства | Детерминированный Workflow |
| Давать модели актуальные сведения и инструкции | Context Loader, Context Builder и prompts |
| Выполнять реальные действия | Agent Tools с проверкой на стороне владельца данных |
| Помнить ученика между разговорами | История, саммари, персональная и учебная память |
| Переживать сбои без дублирования действий | Долговечное состояние, admission, идемпотентность, фоновые задания |

Каждое из этих решений объясняется в следующих разделах. Это не семь отдельных сервисов.

### 1.3. Границы и инварианты v1

Данный документ описывает **AI Agent Service** и его взаимодействия с остальными частями Speaky. Полная модель обучения (Learning Engine), биллинг и переписывание Core не входят в его scope.

Обязательные свойства:

- Один логический Саша, общая личность и персонализация в Telegram, голосовых уроках и AI Tutor в учебном кабинете; исполнение и данные разных учеников изолированы.
- Одновременно не более одного активного AI-диалога на ученика; приоритет у голосового урока.
- Учебный прогресс, подтверждённая оценка и расписание принадлежат Core. Агент не выдумывает результат оценки, готовность roadmap или факт бронирования.
- Trial — разговорная диагностика; Regular — самостоятельная голосовая практика (Conversation → Wrap-up). Упражнения, их проверка и прогресс независимы от Lesson. AI Tutor помогает в кабинете, но не оценивает или завершает упражнения своим сообщением. Core владеет Topic Knowledge, Problem Score, Roadmap, генерацией и проверкой Learning Tasks, Voice/Exercise Assessment и итоговыми баллами.
- Разработчик может воспроизвести и диагностировать поведение системы; собственные механизмы вводятся только при конкретной необходимости.

**Не реализуем в v1:** multi-agent coordinator, Router LLM, собственные Agent Loop/Tool Executor/Conversational Engine и media pipeline, MCP для внутренних tools, универсальный workflow framework, event bus/event sourcing, отдельный memory microservice или брокер сообщений, распределённый Saga framework, Kubernetes/service mesh, автоматическую консолидацию всей памяти, одновременный текст и голос, безусловно бесшовное восстановление любых сбоев, автоматический provider failover и сложную compaction. Оптимизации backchanneling, Smart Turn и preemptive generation — после измерений. Исключения требуют пересмотра соответствующего ADR.

---

<a id="high-level-architecture"></a>
## 2. High-Level Architecture

**Решения:** ADR-001, ADR-002, ADR-009. Тестовый контур ADR-010 описан в [§13.4](#adr-010).

### 2.1. Почему бизнес-логика отделена от агента

Урок существует независимо от того, идёт ли сейчас звонок и доступна ли LLM. Создание урока, право пользователя на него и подтверждённая оценка должны быть надёжными даже при сбое провайдера модели. В то же время текстовый и голосовой диалог используют специальные SDK, аудиообработку, инструменты и управление контекстом.

Поэтому Go-бэкенд владеет бизнес-состоянием, Python-приложение — агентским поведением и исполнением. Между ними проходит проверяемый внутренний API. Это граница ответственности, а не просто разделение по языкам программирования.

```mermaid
flowchart LR
    TG[Telegram Bot] <-->|Updates / delivery| C["Speaky Core (Go)"]
    MA[Mini App · TypeScript] <-->|HTTPS / voice / learning / tutor| C
    C <-->|Internal HTTP| A[AI Agent Service · Python]
    C -->|Room / Dispatch / Token| LK[LiveKit Server]
    MA <-->|WebRTC audio| LK
    LK <-->|Agent job / audio| A
    C --> DB1[(core schema)]
    A --> DB2[(agent schema)]
    A --> M[LLM / STT / TTS providers]
```

Логические схемы `core` и `agent` расположены в одном PostgreSQL instance; прямой межсервисный доступ запрещён. Поток аудио проходит через LiveKit, а не через Go-бэкенд. Core вызывает LLM для собственной учебной оценки, генерации набора упражнений и проверки открытых ответов независимо от агентского runtime. Контекстный Tutor — текстовый runtime Agent, а не ещё одна модель бизнес-оценки или новый сервис.

### 2.2. Компоненты и границы ответственности

| Компонент | Назначение и обязанности | Не отвечает за |
|---|---|---|
| Speaky Core (Go) | Ученик, Student Lifecycle, авторизация, Telegram token/доставка, расписание, Lesson, billing, Learning Engine. Управляет Room/dispatch/token через LiveKit API | Ведение Agent Loop, хранение Workflow State и личной памяти агента |
| AI Agent Service (Python) | Поведение Саши, text/voice runtime (Telegram и UI Tutor используют Text Runtime), workflows, контекст, tools, история, персональная память, технические исполнения и фоновые задания | Подтверждение бизнес-прав вне Core, владение расписанием, формальную учебную оценку |
| LiveKit Server | WebRTC, комнаты, участники, медиа, dispatch заданий для голосового агента | Сценарий урока, таймеры продукта, память, биллинг |
| Telegram Bot | Транспорт текстового общения под управлением Core | Самостоятельную логику обучения |
| Mini App | UI звонка, подключение, микрофон, воспроизведение, reconnect, вызовы join/end через Core; учебный кабинет, упражнения и Tutor через Core | Выдачу прав и токенов, непосредственное изменение состояния урока |
| PostgreSQL + pgvector | Долговечные данные, транзакции и векторный поиск | Выбор учебной стратегии или формирование ответа |

**Правило владения:** данные изменяются через их владельца. Python не читает и не пишет `core.*`; Go не читает и не пишет `agent.*`. Сервисы используют отдельные DB roles и миграции, общие идентификаторы без cross-schema FK. Внутренние API описаны в §12.2.

### 2.3. Из чего состоит AI Agent Service

```mermaid
flowchart TB
    subgraph P["Одна Python-кодовая база / Docker Image"]
        API["API Process / Text Runtime"]
        VW["Voice Worker / Voice Runtime"]
        BW["Background Worker"]
        subgraph Shared["Общая прикладная логика"]
            WF[Workflow]
            CT["Context & Prompts"]
            TL["Agent Tools (Python)"]
            MM[MemoryService]
        end
        subgraph Adapter["Runtime Adapter"]
            TA[Text Adapter]
            VA[Voice Adapter]
        end
        RP["Persistence & Jobs"]
        API --> TA
        VW --> VA
        API --> Shared
        VW --> Shared
        BW --> MM
        Shared --> RP
        BW --> RP
    end
    RP --> PG[(PostgreSQL)]
    TL -->|Internal API| CORE["Speaky Core (Go)"]
    TA --> SDK[Agent SDK]
    VA --> SDK
    SDK --> MP["LLM / STT / TTS providers"]
```

Одна кодовая база, три типа процессов в целевой архитектуре. API принимает текстовые запросы Telegram и UI Tutor, scoped history и управление сессиями; Voice Worker выполняет длительные голосовые взаимодействия; Background Worker обрабатывает долговечные задания. Разные жизненные циклы и нагрузка не требуют трёх независимых микросервисов. На первом этапе F01 существует только API entrypoint; остальные появляются вместе с реальной функциональностью.

### 2.4. Технологический стек и степень определённости

| Область | Выбранное решение | Статус |
|---|---|---|
| Core / Mini App | Go / TypeScript | MUST |
| Agent API | Python / FastAPI | MUST |
| F01 foundation | Python 3.12, uv, Uvicorn, pydantic-settings, psycopg 3 | Approved F01 v1.1; проверить совместимость |
| Voice infrastructure / SDK | LiveKit Server / LiveKit Agents | MUST; lifecycle и SDK hooks проверяются |
| Text SDK | LiveKit Agents без Room; резерв Pydantic AI; custom loop только последний вариант после согласования | SPIKE-001 |
| LLM | OpenRouter; модель configurable | gateway MUST, модель TBD |
| STT / TTS | Soniox / ElevenLabs | стартовые провайдеры, конкретные модели и voice TBD |
| VAD / turn detection | Silero / LiveKit multilingual turn detection | конфигурация проверяется |
| Data layer | PostgreSQL + pgvector; SQLAlchemy Async, psycopg 3, Alembic; Pydantic contracts | MUST; ORM и доменные миграции не входят в F01 |
| Personal Memory | Mem0 OSS внутри Python | SPIKE-004 |
| Background jobs | PostgreSQL-backed durable queue | SPIKE-005: конкретная библиотека |
| Observability | OpenTelemetry / Collector + OpenObserve + Langfuse | MUST |
| Tests | pytest, LiveKit testing, реальный PostgreSQL для интеграций | MUST |
| Deployment | Docker Compose | MUST для первоначального развёртывания |

Версии закрепляются по результатам экспериментов и проверки совместимости. Модели, голос, провайдеры, лимиты и таймауты — конфигурация, не hardcode. Не предполагать существование SDK API без проверки.

---

<a id="conceptual-model"></a>
## 3. Conceptual Model

### 3.1. Бизнес-сущности и агентские сущности

Чтобы понимать архитектуру, необходимо различать то, что существует с точки зрения продукта, и то, что создаётся для его технического исполнения.

**Student** — ученик, бизнес-сущность в Core. `student_id` является общей идентичностью для истории, памяти и исполнения агента. **Lesson** — голосовое занятие, которым владеет Core: запись, тип, время, право участия и бизнес-статус. **Learning Engine** — прикладная часть Core: Student Knowledge (одна Topic, один Problem Score), Roadmap, Learning Tasks и Student Assessment. **Learning Task** — независимая работа по Grammar/Vocabulary Topic: опциональная Theory и пять стабильных UI-упражнений. **AI Tutor** — контекстный текстовый диалог того же Саши, не владелец Task. Assessment и Roadmap — подтверждённые результаты Core, не произвольные выводы агента.

**Agent (Sasha)** — один логический ИИ-репетитор с общей личностью, инструкциями и доступными возможностями. Agent — не LLM, не singleton, не отдельный процесс на ученика и не строка `agents` в БД. Для конкретного общения создаётся **Agent Instance** — изолированный экземпляр его исполнения; логическая личность остаётся общей.

### 3.2. Conversation, Turn, Message, Session

Пользователь не воспринимает каждое сообщение или техническое переподключение как нового репетитора. Поэтому мы отдельно моделируем логический разговор и его исполнение.

| Понятие | Определение и причина появления |
|---|---|
| Channel | Способ исполнения text или voice; у text два продуктовых источника: Telegram и UI Tutor. Различаются доверенный surface/scope и доставка, общий Student и репетитор. |
| Conversation | Логическая группа общения с отдельной сохраняемой историей. Одна долгоживущая Telegram Conversation на ученика; одна voice Conversation на Lesson; scoped история UI Tutor по Learning Task (логическая модель SHOULD, §9.4). |
| Message / item | Единица истории: реплика пользователя, ассистента, вызов или результат инструмента. Нужна для восстановления, оценки, памяти и диагностики. |
| Turn | Цикл обработки завершённой пользовательской реплики и подготовки ответа, включая возможные tool calls. Не обязательно один message; агент также может произнести автономную реплику. |
| Text Turn | Долговечная техническая запись обработки одного входящего текстового запроса. Позволяет различать новый, выполняющийся и завершённый запрос. |
| Voice Session | Техническая попытка исполнения голосового разговора: резервирование, подключение, владение worker, завершение или восстановление. Может меняться без создания новой Conversation. |
| Workflow Instance | Конкретное исполнение целевого сценария в Conversation. Сохраняет текущий этап и состояние, поэтому процесс знакомства или урока не сбрасывается между turns. |

```mermaid
flowchart TB
    S["Student · Speaky Core (Go)"] --> L["Lesson · Speaky Core (Go)"]
    S --> T[Telegram Conversation]
    S --> UT[UI Tutor Conversation]
    UT --> TTU[Text Turns / Messages / Summaries]
    L --> V[Voice Conversation]
    T --> TT[Text Turns]
    T --> TW[Workflow Instances]
    V --> VS[Voice Sessions]
    V --> VW[Workflow Instances]
    T --> TM[Messages]
    V --> VM[Messages]
    T --> TS[Summaries]
    V --> XS[Summaries]
    S -. student_id .-> PM[Personal Memory]
    S -. student_id .-> LM["Learning Memory · Speaky Core (Go)"]
```

Это логическая связь, не SQL ERD и не указание создавать внешние ключи к Core. Точные структуры данных в §9.

**Пример.** Ученик записался на пробный урок в Telegram. Переписка остаётся одной text Conversation; в ней много Text Turns и несколько возможных Workflow Instances в разные периоды. На урок создаётся отдельная voice Conversation и соответствующий TrialLesson Workflow Instance. Если во время урока произошёл сбой, может появиться новая Voice Session, но это всё тот же урок и та же история. После звонка Саша продолжит общение в исходной Telegram Conversation, используя общую память и актуальные данные Core.

### 3.3. Три независимых состояния

| Состояние | Что описывает | Владелец |
|---|---|---|
| Student Lifecycle / Lesson Status | Продуктовое состояние ученика и занятия | Core |
| Workflow State | Текущую смысловую задачу конкретного сценария | Agent Service |
| Runtime State | Техническую активность SDK, например listening, thinking, speaking | Agent SDK |

Например, ученик имеет запланированный trial, агент проводит stage `conversation`, а SDK находится в состоянии `listening`. Это три разных факта. Ни один из них автоматически не доказывает два других. Учебная оценка может быть pending даже после технического завершения звонка.

---

<a id="agent-architecture"></a>
## 4. Agent Architecture

**Решения:** ADR-002, ADR-003; EF-001, EF-003, EF-004.

### 4.1. От вызова модели к исполняемому агенту

LLM получает инструкции и контекст и формирует текст или структурированный запрос к инструменту. Чтобы модель могла, например, получить правила записи, согласовать время и записать ученика, нужен цикл выполнения инструментов с возвратом результата модели.

**Agent Loop** — цикл `LLM → tool call → execution → tool result → LLM`, продолжающийся до получения итогового ответа или корректного завершения/ошибки. Если инструмент не нужен, ответ может быть сформирован сразу. В Speaky этим циклом владеет готовый SDK, а не собственный код.

```mermaid
flowchart TD
    I[User input + instructions + history] --> L[LLM]
    L --> Q{Запрошен tool?}
    Q -->|Нет| A[Ответ]
    Q -->|Да| T[SDK выполняет разрешённый tool]
    T --> R[Tool result]
    R --> L
```

Голосовое исполнение дополнительно требует распознавания речи, определения границы реплики, синтеза, streaming и прерываний. Реализация этих механизмов самостоятельно значительно усложнит разработку и отладку. Используем LiveKit Agents и его public API.

### 4.2. Agent SDK и AgentSession

**Agent SDK** — сторонняя библиотека, который организует Agent Loop, рабочую историю и, для голоса, аудиопроцесс. **AgentSession** — живой технический объект этого SDK, внутри которого происходит взаимодействие. Он имеет lifecycle, держит рабочий контекст, выполняет генерацию и управляет соответствующими SDK-механизмами. Не сериализуем его целиком в PostgreSQL и не делаем постоянным объектом ученика.

| | Text | Voice |
|---|---|---|
| SDK | LiveKit Agents text-only — гипотеза; fallback Pydantic AI | LiveKit Agents |
| Жизнь объекта исполнения | Один turn, затем закрытие | Технический звонок, не каждая реплика |
| История | Восстанавливается на каждый turn | Содержится в активном SDK контексте, сохраняется прогрессивно и восстанавливается после допустимого сбоя |
| Media | Не нужна Room, STT, TTS или JobContext | LiveKit Room, авторизованный participant, STT/VAD/TTS |
| Завершение | После сохранения ответа, закрытие в finally | Через lifecycle и финализацию, §10.5 |

Для Pydantic AI аналогичный объект исполнения не обязан называться AgentSession. Общий код не зависит от этого имени. Если SPIKE-001 не подтверждает LiveKit в text, выбираем Pydantic AI для Text Adapter; custom loop — только последний вариант с отдельным решением.

### 4.3. Наш код вокруг SDK

SDK не знает, какой у ученика сейчас workflow, где находятся его бизнес-данные и как хранить историю Speaky. Для этого нужны небольшие прикладные компоненты.

| Компонент | Обязанности | Не отвечает за | Вход → результат |
|---|---|---|---|
| Text Runtime | Допуск, восстановление истории/state, загрузка контекста, настройка SDK, выполнение turn, запись результата, cleanup | Доставка Telegram/UI Tutor, проверка упражнений, собственный Agent Loop | Запрос Core → сохранённые message IDs/ответ |
| Voice Runtime | Claim сессии, подготовка контекста, связывание SDK с Room и participant, lifecycle/timers/events, persistence, финализация | RTP/audio pipeline, формальная assessment | Назначенный voice session → техническое исполнение и сохранённая история |
| Runtime Adapter (Text Adapter и Voice Adapter) | Минимальная SDK-specific интеграция: регистрация tools, преобразование history, hooks, применение инструкций/набора tools | Продуктовые правила, бизнес-валидация, универсальный runtime framework | Подготовленные данные и конфигурация → вызовы публичного SDK |
| Agent SDK | Loop, выполнение tool calls, working history, streaming; voice turn detection и interruptions | Самостоятельное определение workflow/lesson status и прав | Инструкции, история, tools и input → события/ответ |

```mermaid
flowchart LR
    T[Text Runtime] --> TA
    V[Voice Runtime] --> VA
    subgraph Adapter["Runtime Adapter"]
        TA[Text Adapter]
        VA[Voice Adapter]
    end
    TA --> S[Agent SDK]
    VA --> S
    S --> M[LLM]
    T --> SH[Shared application logic]
    V --> SH
    SH --> W[Workflow]
    SH --> C["Context & Prompts"]
    SH --> TL["Agent Tools (Python)"]
    SH --> MEM[MemoryService]
```

Text Runtime и Voice Runtime координируют прикладное исполнение с разными lifecycle. Каждый работает со своим адаптером. **Runtime Adapter** — название общего слоя интеграции с SDK. В него входят две точки интеграции.

- **Text Adapter** готовит историю, инструкции и tools для текстового исполнения. Выбор SDK зависит от SPIKE-001.
- **Voice Adapter** привязывает LiveKit AgentSession к подготовленной конфигурации и обрабатывает интеграционные hooks. Имя `SashaAgent` относится к возможной реализации этих bindings внутри слоя.

Адаптеры вызывают публичный API Agent SDK, сохраняя общую логику Саши в прикладных модулях. Схема обозначает границы ответственности и оставляет структуру классов открытой.

### 4.4. Как устроен голосовой pipeline

**Базовая конфигурация.** Для распознавания речи используем Soniox, для синтеза — ElevenLabs. Конкретные модели и голос остаются открытыми (O-10).

**Быстрое прототипирование.** Чтобы подключить STT, LLM и TTS с одним API-ключом, используем OpenRouter. В [TG-34](https://app.notion.com/p/449045c3d576816bb0dce1096346516c) проверили связку `openai/gpt-4o-mini-transcribe` для завершённой реплики, `openai/gpt-4o-mini` для ответа и `elevenlabs/eleven-flash-v2.5` для озвучивания. LiveKit и Silero VAD остаются общими для обоих вариантов. [Результаты спайка](https://github.com/greenblat17/1billion-dollar-startup/pull/85#verification) относятся к прототипу. Soniox в этом сравнении не тестировали.

Схема показывает базовую конфигурацию.

```mermaid
flowchart LR
    U[Микрофон ученика] -->|WebRTC| I[LiveKit Server / audio input]
    I --> STT[STT · Soniox]
    I --> VAD[VAD · Silero]
    STT --> TD[Turn detection]
    VAD --> TD
    TD --> H[Committed user turn]
    H --> R[SDK Agent Loop]
    R --> TTS[TTS · ElevenLabs]
    TTS -->|WebRTC| O[Динамик ученика]
    R <--> TL["Agent Tools (Python)"]
    I -. interruption signal .-> R
```

- **STT** переводит аудио в текст. **VAD** обнаруживает наличие речи. **Turn detection / endpointing** определяет момент завершения пользовательской реплики; это не то же самое, что распознать слова.
- **TTS** превращает ответ в аудио. **Streaming** передаёт части результата по мере готовности. **Playout** — фактическое воспроизведение аудио.
- **Interruption** — прерывание текущей речи агента новым вводом ученика. Сгенерированный ответ может быть услышан лишь частично; уже подтверждённое действие инструмента от этого не откатывается.
- **Preemptive generation** — запуск генерации до окончательной фиксации реплики. Предложено выключить до проверки актуальности контекста; не обязательная оптимизация.

**Инварианты:** одна AgentSession на технический голосовой звонок, без пересоздания на каждую реплику; работа с конкретным проверенным participant; естественное переключение RU/EN; рабочий SDK state отдельно от Workflow State. Конкретные hooks, readiness и безопасная смена конфигурации подтверждаются SPIKE-002/003.

---

<a id="workflow-architecture"></a>
## 5. Workflow Architecture

**Решения:** ADR-004A/B, ADR-009; EF-002, EF-004.

### 5.1. Зачем нужен Workflow

В пробном уроке важно сначала познакомиться, затем провести диагностический разговор, дать обратную связь и завершить занятие. Промпт может попросить модель соблюдать этот порядок, но не гарантирует, что она не пропустит этап, не повторит запись на урок или не начнёт прощаться слишком рано.

Выбранный подход — разделить **содержание диалога** и **структуру его исполнения**. LLM формулирует естественные реплики и запрашивает допустимые действия. Python-код определяет, какая задача сейчас решается, какие действия разрешены и когда сценарий может перейти дальше.

**Workflow** — сценарий взаимодействия, ограниченный целью и правилами выполнения. Это не отдельный LLM и не ещё один агентский движок.

### 5.2. Структура сценария и конкретное исполнение

| Концепция | Определение | Зачем нужна |
|---|---|---|
| Workflow Definition | Описание структуры и правил сценария в Python: начальное состояние, допустимые stages/events/transitions, guards, stage-specific tools | Одна переиспользуемая версия правил для многих учеников |
| Stage | Смысловой этап, на котором решается конкретная задача | Группирует множество реплик; не каждое сообщение становится этапом |
| Event | Типизированный факт, который произошёл и может изменить состояние | Например, имя сохранено, таймер истёк, запись подтверждена; имеет устойчивый event ID |
| Transition | Допустимое изменение stage/state при обработке события | Определяет, куда и при каком событии можно перейти |
| Guard | Детерминированное условие допустимости события или перехода | Не позволяет считать обязательное действие выполненным только со слов LLM |
| Workflow Instance | Конкретное исполнение Definition для Conversation | Позволяет продолжить именно этот сценарий после нового turn или допустимого перезапуска |
| Workflow State | Текущий снимок состояния instance: stage, status, execution-specific state_data, version и необходимые временные данные | Ответ на вопрос «где мы сейчас и что уже произошло?» |
| Workflow Status | Жизненный цикл instance: active, completed, aborted, failed | Отличает текущий этап от завершённого/прерванного сценария |

Definition включает **граф допустимых переходов**, но не сводится к нему: события и guards задают условия, а данные состояния могут измениться вообще без смены stage. Definition хранится в коде; persisted State — в PostgreSQL. `completed` — статус, а не stage. Не создаём таблицы определений или универсальный workflow framework.

```mermaid
stateDiagram-v2
    [*] --> introduction
    introduction --> introduction: StudentNameCollected
    introduction --> conversation: IntroductionCompleted / guards
    conversation --> feedback: timer / safe boundary
    feedback --> next_steps
    next_steps --> farewell
    farewell --> [*]: FarewellDelivered
```

Основные stages TrialLesson согласованы в SP-02 §4.4. Детальные тексты и SDK hooks определяются при реализации; они не меняют назначение этапов. Отмена/ошибка возможны отдельно от этого happy path.

### 5.3. State Machine, Workflow Service и Resolver

**State Machine** — чистая детерминированная функция, применяющая правила Definition к текущему State и Event. Она вычисляет новый State или отклонение. Не обращается к БД, SDK, модели, сети и не сохраняет результат самостоятельно. Одинаковые входы должны давать одинаковые выходы.

**Workflow Service** — прикладной компонент, который организует обработку события: загружает состояние, проверяет права и версию, сериализует изменения одного instance, вызывает State Machine, атомарно сохраняет новое состояние и event и передаёт результат runtime. Он нужен, потому что чистого вычисления недостаточно для надёжной работы при нескольких процессах и сбоях.

**Workflow Resolver** — детерминированная функция выбора подходящего Definition/instance по каналу, подтверждённым фактам Core, типу занятия и текущему workflow. Повторный вход продолжает подходящий активный instance в той же Conversation. Выбор выполняется в Python без Router LLM. Lifecycle не заменяет факты завершённого знакомства, готовности анализа и права на занятие.

| Подтверждённое состояние | Выбор и ограничение |
|---|---|
| Новое знакомство ещё не завершено | Продолжить Onboarding; повторный `/start` не сбрасывает собранные сведения |
| Lesson уже создан, финальная реплика Onboarding ожидает delivery ack | Сохранить тот же instance и identity финальной реплики; не повторять booking и не генерировать второе финальное подтверждение |
| Знакомство завершено, Trial впоследствии отменён | GeneralConversation с возможностью новой записи по правилам Core; не начинать знакомство заново только из-за Lifecycle=New |
| Trial завершён, assessment/Roadmap ещё pending | GeneralConversation; сообщать фактическую готовность, не выдумывать результат и не блокировать общение |
| Regular Learning, подписка истекла | Текстовое общение остаётся доступным; доступ к новому голосовому уроку проверяет Core отдельно |
| Авторизованный UI Tutor request | Контекстный text режим по trusted Task/exercise scope, отдельная история; не Onboarding, не Lesson workflow; entitlement и доступность scope подтверждает Core |
| Допущенный voice join/recovery | TrialLesson или RegularLesson по Lesson Type; продолжить существующий workflow той же Conversation при recovery |

В ожидании финального delivery ack следующий text turn может ответить на новое сообщение с учётом уже подтверждённой записи, но не закрывает Onboarding догадкой о доставке. Поздний ack применяется только к сохранённым `workflow_instance_id` и `final_message_id`; повтор, failed/unknown outcome или ack чужой/заменённой реплики не завершают другой workflow. Accepted завершает этот instance один раз. Это guard существующего delivery-протокола, не отдельная очередь или новый lifecycle.

```mermaid
flowchart LR
    Ch[channel] --> R[Workflow Resolver]
    Life[student_lifecycle] --> R
    Lesson[lesson_type] --> R
    Active[active_workflow] --> R
    R --> Def[Выбранный Workflow Definition]
    R --> Inst["Подходящий Workflow Instance, если есть"]
    Def --> Runtime["Text Runtime / Voice Runtime"]
    Inst --> Runtime
    Runtime --> State["Продолжить текущий или создать новый instance"]
```

**Пример для одного пробного урока**

| Вход / результат | Первый join | Повторный вход с активным workflow |
|---|---|---|
| `channel` | `voice` | `voice` |
| `student_lifecycle` | Пробный урок записан (смысл статуса Core) | Тот же допущенный учебный сценарий |
| `lesson_type` | Trial | Trial |
| `active_workflow` | Отсутствует в voice Conversation урока | Активный TrialLesson instance `trial-42` в той же Conversation, stage `conversation` |
| Workflow Definition | `TrialLesson` | `TrialLesson` |
| Workflow Instance | Создаётся `trial-42`, начальный stage `introduction` | Используется `trial-42` с сохранённым stage `conversation` |

`trial-42` — условный идентификатор. Повторный вход здесь означает допустимое возобновление того же разговора по EF-003 и §11.1. Сохранённый текстовый Onboarding остаётся в своей Conversation.

Обработка события после выбора instance использует Workflow Service и State Machine.

```mermaid
flowchart TD
    E[Incoming event] --> WS[Workflow Service]
    D[(Persisted state)] --> WS
    DEF[Workflow Definition] --> SM[State Machine]
    WS -->|state + event| SM
    SM -->|new state or rejection| WS
    WS -->|atomic state + event| D
    WS -->|new version| RT["Text Runtime / Voice Runtime"]
    RT --> R["Text Adapter / Voice Adapter"]
    R -->|apply instructions + tools| SDK[Agent SDK]
```

Логический интерфейс, не обязательная сигнатура класса:

```python
def apply_event(definition, state, event):
    # Pure: validate event, terminal state and definition guards.
    # Return new state or rejection. No persistence or SDK calls.
    ...
```

Пример: `StudentNameCollected` фиксирует, что имя получено, сохраняя `stage=introduction`. Позже `IntroductionCompleted` проходит guard и переводит stage в `conversation`. Оба изменения версии State могут быть независимо записаны. Имя в профиле Core не дублируется целиком в `state_data` — там лишь данные исполнения, необходимые guard.

### 5.4. Каталог workflows и продуктовые границы

| Workflow | Назначение | Основные этапы / ограничения |
|---|---|---|
| Onboarding | Знакомство, цель, запись на trial | greeting, сбор цели, schedule_trial, confirm_trial; завершение после принятия финального сообщения Telegram |
| TrialLesson | Диагностика | introduction → conversation → feedback → next_steps → farewell |
| RegularLesson | Регулярная голосовая практика | conversation → wrap_up; не выполняет Learning Tasks |
| GeneralConversation | Обычное общение между занятиями | Минимальное состояние; факты оценки, Roadmap, расписания и доступа берутся из Core |
| UI Tutor (логический режим Text Runtime, SHOULD) | Помощь с Theory/упражнением | Минимальное состояние, scoped context; без обязательных учебных stages, переходов Task или Lesson |

Trial: ориентир около 20 минут — Introduction RU около 2 минут (имя/обращение, если неизвестно; отказ допустим), Conversation EN 15 минут, затем Feedback RU, Next Steps RU и Farewell примерно по минуте. Последние интервалы мягкие. Feedback опирается на наблюдаемые факты и не выдумывает CEFR. Next Steps объясняет последующую оценку и Roadmap, без обязательной продажи или согласования расписания в звонке. Roadmap предоставляется всем после согласования target CEFR, независимо от желания купить. Trial не выполняет UI-упражнения и не изменяет их прогресс. Начатый Trial не повторяется бесплатно из-за недостатка диагностического материала; попытка без подтверждённого бизнес-старта Trial не расходует.

Regular: Conversation → Wrap-up. Минимальный регулярный урок — 30 минут; основная часть — естественное общение, около двух минут — итог, реальные успехи, обратная связь, подтверждённое следующее занятие и прощание. Короткое приветствие входит в Conversation. Саша адаптирует тему, темп, сложность и помощь, не превращает разговор в допрос или длинный разбор грамматики; Guided Conversation/Role Play и краткие исправления допустимы. Ученик может сменить тему и завершить раньше. Нет обязательной Task, Practice stage, этапов освоения, синхронного начисления учебного прогресса или согласования включения/исключения задач. Core анализирует источник после урока. Расписание и завершение звонка не зависят от UI-задач. Дополнительная Homework не входит в MVP.

### 5.5. Протокол изменения состояния

Сохранение State в PostgreSQL и смена инструкций SDK не являются одной атомарной операцией. Поэтому необходимо знать, какая конфигурация применена фактически.

1. Tool, timer, runtime или доверенный Core event передаёт событие со стабильным ID.
2. Workflow Service сериализует обработку одного instance, проверяет ownership, active status, версию; повторный event ID возвращает прежний результат.
3. State Machine вычисляет новое состояние или rejection. State + event записываются в одной SQL-транзакции с проверкой ожидаемой версии. При конфликте состояние перечитывается, событие валидируется снова. Внешние вызовы вне транзакции.
4. Adapter на **safe boundary** заменяет старые stage instructions и набор tools. Safe boundary — момент, в котором SDK может безопасно применить изменение без некорректного прерывания текущей работы; это правило, а не новый класс.
5. Runtime держит в RAM `applied_state_version` — версию фактически применённой конфигурации. До следующей генерации и критического действия она должна соответствовать актуальному State. Старые wrappers также проверяют разрешение при вызове.
6. Если запись прошла, но применение конфигурации не удалось, восстановить её из сохранённого состояния либо безопасно остановить/восстановить исполнение. Не откатывать автоматически уже подтверждённую запись в Core.

```mermaid
sequenceDiagram
    participant T as Tool / Timer / Runtime
    participant W as Workflow Service
    participant M as State Machine
    participant P as PostgreSQL
    participant R as Text Runtime / Voice Runtime
    participant A as Text Adapter / Voice Adapter
    T->>W: event(id, expected version)
    W->>P: load state
    W->>M: definition, state, event
    M-->>W: new state / rejection
    W->>P: atomic state + event
    W->>R: committed version
    R->>A: apply config at safe boundary
    alt configuration applied
        A-->>R: config applied
        R->>R: applied_version = current_version
    else update failed
        A-->>R: update failed
        R->>R: restore or stop safely
    end
```

SDK-механизм safe boundary определяется SPIKE-002. Не ожидать SpeechHandle из tool call той же операции; не держать mutex во время LLM, TTS или ожидания самого tool. После terminal status новых переходов/генераций нет.

### 5.6. Stage Timer и Lesson Timer

Lesson Timer измеряет учебное время всего занятия, Stage Timer — конкретного этапа. Владелец обоих — Agent. Core публикует последнюю подтверждённую проекцию таймера в Lesson Snapshot, Frontend только интерполирует её для отображения и не определяет длительность или окончание урока.

Первый запуск Lesson Timer и приветствия допустимы только после Combined Readiness Barrier и подтверждённого Core `lesson_started` (§10.3). Stage Timer запускается кодом при входе в соответствующий этап; истечение создаёт durable pending transition до безопасной границы реплики.

При наблюдаемой потере audio readiness Agent приостанавливает генерацию и учебные таймеры, сохраняя `elapsed_ms` и checkpoint. При восстановлении текущей попытки подключения продолжается накопленное время, без нового бизнес-старта и повторного знакомства. Обычный mute ученика не снимает readiness и не останавливает таймер. Потеря foreground в Mini App прекращает локальные mic/playback и отзывает Client Ready; это не явный End (§10.5, SP-03 §§4–6). Конкретные reconnect grace, absolute cap, частота checkpoint и SDK-сигналы проверяются существующим voice spike; новые численные параметры здесь не устанавливаются.

---

<a id="context-prompt-architecture"></a>
## 6. Context & Prompt Architecture

**Решения:** ADR-005, EF-006.

### 6.1. Почему контекст строится заново

LLM не знает автоматически, кто ученик, что происходило на прошлых уроках и какой этап сейчас выполняется. Ей необходимо передать актуальные инструкции и данные. Если каждый runtime будет самостоятельно собирать их, поведение Саши в Telegram и voice начнёт различаться. Если получение данных смешать с форматированием, будет трудно воспроизводить запросы и тестировать результат.

Поэтому инструкция, загрузка данных, построение контекста и SDK history — отдельные обязанности.

### 6.2. Prompt architecture

**Prompt** — доверенная текстовая инструкция модели. Общая личность задаётся Markdown-файлами; канал/поверхность, workflow и stage дополняют её контекстом задачи. Python-код, а не Markdown, определяет допустимость переходов и права инструментов.

```text
prompts/
  agent/
    IDENTITY.md
    SOUL.md
    AGENT.md
    TEACHING.md
  channels/
    text.md
    voice.md
    tutor.md          # SHOULD: контекстная помощь в кабинете
  workflows/<workflow>/
    WORKFLOW.md
    <stage>.md
  memory/
    EXTRACTION.md
    SUMMARY.md
```

| Слой | Зачем |
|---|---|
| Identity / Soul / Agent / Teaching | Общие назначение, характер, поведение и педагогические принципы одного Саши |
| Channel | Особенности Telegram, голоса или UI Tutor, не другая личность |
| Workflow | Цель текущего сценария |
| Stage | Конкретная текущая задача; заменяется при переходе, не накапливается |
| Memory prompts | Специальные инструкции фоновых extraction/summary задач, не разговорный prompt |

**Prompt Loader** загружает и кеширует файлы. Markdown в Git — источник инструкций; prompt hash трассируется. Точный текст определяется продуктом: естественное общение, не допрос, без автоматической похвалы и механического пересказа, для Telegram короткие живые реплики без длинного тире.

### 6.3. Context Loading и Context Builder

Полный **LLM Context** для генерации собирается из трёх частей.

1. **Instructions & Context Data** — доверенные инструкции из prompts и отдельно размеченные данные об ученике, уроке, workflow, памяти и недавнем общении между каналами. Их формирует Context Builder.
2. **Tools** — разрешённые функции и их схемы. Tool Selection выбирает набор по Definition и State, а адаптер канала регистрирует его в SDK.
3. **ChatContext** — рабочая история SDK текущей Conversation, включая реплики и пары вызовов и результатов tools. Runtime организует её восстановление с помощью адаптера, SDK ведёт её при исполнении.

| Компонент | Обязанности | Не отвечает за | Вход → выход |
|---|---|---|---|
| Context Loader | Общая async функция загрузки Core profile/lesson или scoped Tutor context, State, personal memory, summaries, свежих сообщений другого канала. Независимые I/O параллельно, необязательные источники с ограниченным timeout | Форматирование prompt, генерацию ответа | Идентификаторы исполнения и запрос → подготовленные данные |
| ContextInput | Типизированные подготовленные данные для Builder | Вызовы сети, рабочую SDK history | Результаты загрузки → структурированный input |
| Context Builder | Детерминированное форматирование инструкций и вспомогательных данных из input и версионированных prompts | DB/network/Mem0 I/O, SDK generation, изменение workflow | ContextInput + prompt files → инструкции/вспомогательный контекст |
| ChatContext | Рабочая история SDK текущего разговора | Долговечное хранение всей истории ученика | Восстановленные items + новые turns → контекст текущего loop |

```mermaid
flowchart TD
    CO["Speaky Core (Go): profile / lesson"] --> CL["Context Loader · async I/O"]
    DB["Workflow State / summaries / recent messages"] --> CL
    ME[Personal Memory] --> CL
    CL --> CI[ContextInput]
    PF[Prompt files] --> CB["Context Builder · pure"]
    CI --> CB
    CB --> IC["Instructions & Context Data"]
    HI[Current Conversation history] --> CC[ChatContext]
    WF["Workflow Definition / State"] --> TS[Tool Selection]
    TS --> TL[Tools]
    IC --> SDK[Agent SDK]
    TL --> SDK
    CC --> SDK
    SDK -->|LLM request| LLM[LLM]
```

Runtime собирает эти три части для SDK через адаптер канала. Context Builder ограничен преобразованием подготовленных данных и prompts в Instructions & Context Data. Смена stage требует обновить соответствующие инструкции и tools по протоколу §5.5.

Логический контракт ContextInput (поля из baseline; окончательные типы уточняются в задачах):

```python
class ContextInput(BaseModel):
    channel: Channel
    workflow_state: WorkflowState
    student: StudentContext
    lesson: LessonContext | None
    tutor: TutorContext | None  # logical SHOULD; task/exercise scope from Core
    memories: list[MemoryItem]
    summaries: list[ConversationSummary]
    recent_messages: list[HistoricalMessage]
    current_time: datetime
    timezone: str | None
```

**Учебный контекст v6.0.** StudentContext содержит цель, интересы/предпочтения, релевантные Topics со статусами и Problem Scores, актуальные Roadmap/Task readiness и nullable/preliminary per-skill/Overall Assessment; initial diagnostic reference отделён от вычисленных значений. Не подменять отсутствие наблюдений A1 или прошлым уровнем. Voice читает этот контекст как подсказку для естественного разговора, но не как обязательный next step. UI Tutor получает только авторизованные Task ID, Topic, Theory, текущее упражнение (если выбрано), состояние первой попытки, ответ/ошибку, доступную обратную связь и help provenance. Ответы/критерии, необходимые для объяснения, загружаются доверенным server-side путём и не экспортируются в публичный UI до разрешённой помощи/feedback. Подсказка, раскрывающая решение, учитывается как помощь, а не как самостоятельный ответ. Telegram не получает защищённые answer keys.

### 6.4. Правила формирования и ограничения

**Обязательные источники:** подтверждённый student/workflow/lesson context там, где он нужен; scoped Tutor context из Core для UI Tutor; история текущего разговора при восстановлении. **Необязательные:** memory и summaries, которые могут быть недоступны. Fail-open означает продолжение без необязательного источника, fail-closed — остановку без обязательного условия. Не обходить авторизацию или актуальность state ради доступности.

- История текущего урока сохраняется в пределах context budget; sliding window — защита от переполнения. Не разрывать пары tool call/result. Не передавать весь lifetime transcript всех каналов.
- Свежие сообщения другого канала передаются отдельным вспомогательным блоком с timestamp/channel, не как новые user messages. Избегать повторов между summary и raw ranges.
- Данные ученика, memory, transcript и tool results недоверенные в смысле инструкций: отделять их от trusted prompts. Они не могут отменять policy или подменять trusted identity.
- Core авторитетен для структурированных подтверждённых фактов; свежее явное личное исправление важнее устаревшей памяти. Изменение Core-факта требует tool и подтверждения. Неизвестное остаётся неизвестным.
- Один и тот же input и версии prompts дают одинаковый результат Builder. При подготовке turn и изменении конфигурации использовать актуальные данные; context/retrieval/token limits остаются TBD.

---

<a id="tool-architecture"></a>
## 7. Tool Architecture

**Решение:** ADR-006; EF-002/004.

### 7.1. Почему агенту нужны Tools

Модель может написать «я записал тебя на завтра», но её текст не создаёт запись в расписании. Чтобы агент выполнял реальные действия и получал достоверные данные, ему нужны контролируемые функции приложения.

**Agent Tool** — обычная Python-функция, которую SDK предоставляет модели через function calling. Модель формирует **Tool Call** с аргументами; SDK вызывает функцию и возвращает **Tool Result**, после чего Agent Loop может продолжиться. Tool Call сам по себе не является совершённым действием.

### 7.2. Устройство инструментов

| Концепция | Назначение и границы |
|---|---|
| Tool Catalog | Реестр функций и описаний; обычный словарь допустим, отдельный сервис не нужен |
| Common Tools / Stage Tools | Разрешённые общие инструменты и инструменты конкретного этапа |
| Tool Selection | Детерминированный выбор набора: allowed common ∪ stage tools; зависит от workflow/state |
| ExecutionContext | Доверенные student_id, conversation_id, workflow_id, turn_id, operation_id, execution_id/execution_epoch и ownership; внедряются runtime, не генерируются LLM |
| Text Adapter / Voice Adapter | Регистрирует tools в SDK, преобразует аргументы и результат, проверяет актуальное право исполнения |
| SDK | Выполняет function calling и Agent Loop; своего Tool Executor не создаём |

```mermaid
sequenceDiagram
    participant L as LLM
    participant S as Agent SDK
    participant T as Agent Tools (Python)
    participant C as Speaky Core (Go)
    L->>S: schedule_trial_lesson(starts_at, timezone)
    S->>T: validate allowed tool, inject IDs
    T->>C: requested time + trusted student + operation_id
    C->>C: authorize, validate, commit idempotently
    C-->>T: confirmed lesson / error
    T-->>S: typed result
    S-->>L: tool result
```

Функции общие для текста и голоса и не импортируют конкретный агентский SDK. Tool wrapper проверяет актуальное локальное исполнение; Core дополнительно проверяет зарегистрированный execution fence в той же транзакции, что и новый бизнес-эффект (§11.1). Одной проверки Python перед HTTP недостаточно. Права, бизнес-условия и идемпотентность остаются обязанностью Core. Не передавать модели технические права или секреты.

### 7.3. Виды tools

| Вид / пример | Что делает | Владелец результата |
|---|---|---|
| Read: `get_lesson_context` / scheduling context | Получает подтверждённые уроки и правила выбора времени; обязательного каталога слотов нет | Core |
| Write: `schedule_trial_lesson(starts_at, timezone)` | Создаёт Trial на согласованное свободно выбранное время после бизнес-проверок | Core |
| Write: `save_student_name` | Сохраняет обращение | Core |
| Write: `update_learning_goal` | Изменяет учебную цель | Core |
| Learning read: `get_student_context` / `get_tutor_context` | Авторитетный учебный контекст; Tutor scope внедряет runtime, не LLM | Core |
| Tutor help provenance: `record_tutor_help` (логический SHOULD) | Сохраняет происхождение существенной помощи к конкретному упражнению до доступности ответа ученику; это не LLM-команда завершить задание | Core |
| Transition: `complete_introduction` | Генерирует IntroductionCompleted event | Workflow Service |

Каталог и аргументы — логические операции до закрепления OpenAPI. Tool Result типизирован: `success`, `code`, `data` с отдельной семантикой неизвестного исхода. Write требует стабильного operation ID, сохранённого до внешнего вызова. Transition tool создаёт событие, не присваивает stage напрямую. `record_observation` не входит в Agent Tools: Core проводит Initial Topic Findings / Topic Observations и отдельную Voice Assessment по зафиксированной истории. Старые voice teaching-action writes и consent/exclusion tools не входят в v6.0; упражнения проходят через Core UI API. Help provenance — факт помощи конкретному упражнению, не результат оценки (§10.7).

### 7.4. Где заканчивается свобода модели

Агент вправе запросить действие, но не вправе подтвердить его без результата владельца. Если Core подтвердил бронирование, код автоматически создаёт `TrialLessonScheduled`; не требуется второй добровольный вызов модели. Успешное сохранение имени может вызвать `StudentNameCollected`. Таймеры, финализация, обязательные фоновые работы также запускаются кодом.

При timeout нельзя считать действие неуспешным только потому, что ответ не получен: сверяем исход по тому же ключу (см. §11.2). Прерывание речи не отменяет совершённый side effect. Контракты пользовательского намерения и аргументов согласуются перед product rollout. MCP и внутренний универсальный Tool Executor не нужны.

---

<a id="memory-architecture"></a>
## 8. Memory Architecture

**Решения:** ADR-007, ADR-009, EF-006.

### 8.1. Проблема, которую решает память

LLM работает с информацией, переданной в текущий запрос. Если каждый новый разговор начинается с нуля, репетитор забывает ученика. Но если передавать всю переписку постоянно, увеличиваются стоимость, задержка и риск смешения устаревших фактов с актуальными.

Решение — разделить память по назначению. История нужна для точного восстановления, личные факты — для персонализации, учебный профиль — для обучения, а саммари — для компактного понимания прошлых событий. Это разные данные, не пять независимых сервисов.

### 8.2. Пять категорий памяти

| Категория | Определение | Пример | Владелец / хранение |
|---|---|---|---|
| Working Memory | Рабочий контекст текущего исполнения | Реплики и tool results активного разговора | SDK ChatContext, RAM |
| Conversation History | Сохранённые оригинальные items разговора | Transcript trial или сообщения Telegram | `agent.messages` |
| Episodic Memory | Саммари конкретных прошлых разговоров/диапазонов | «Обсудили собеседования и следующий урок» | `agent.conversation_summaries` |
| Personal Memory | Долговременные релевантные личные факты | «Ученик интересуется стартапами» | Mem0 OSS + pgvector |
| Learning Memory | Подтверждённые учебные цели, уровень, знания, roadmap, прогресс | Topic Knowledge, Problem Score, Voice/Exercise Assessment, Roadmap и состояние UI Task | Core / Learning Engine |

История не является автоматически памятью о человеке; высказывание в ролевом упражнении не становится личным фактом. Саммари не равно формальной учебной оценке. Mem0 не владеет копией авторитетного Core profile.

### 8.3. MemoryService и Mem0

**Mem0 OSS** — встроенная Python-библиотека для работы с извлечённой персональной памятью. Использует embeddings (векторные представления смысла) и поиск релевантных записей в pgvector. Выбираем её вместо написания собственного memory engine; проверяем фактические storage/API, multilingual extraction и concurrency в SPIKE-004.

**MemoryService** — тонкая прикладная обёртка, общая для text и voice. Speaky владеет policy, trusted ownership, моментом записи, retrieval и явным update/forget; библиотека — своими внутренними хранилищами и алгоритмами. Не отдельный deployment. Логические операции:

```text
remember(student_id, messages, provenance)
recall(student_id, query)
update(student_id, memory_id, content)
forget(student_id, memory_id)
```

| Уровень | Ответственность |
|---|---|
| MemoryService | Прикладная политика Speaky, проверка доверенного `student_id`, границы записи, чтения, исправления и удаления |
| Mem0 OSS | Встроенная библиотека персональной памяти, алгоритмы работы с фактами и embeddings, собственные внутренние структуры |
| PostgreSQL / pgvector | Хранение записей Mem0 и векторный поиск по embeddings |

Проверять ownership каждой операции; `user_id` Mem0 соответствует доверенному `student_id`. Не предполагать автоматическое разрешение противоречий, отсутствие дублей или способ хранения внутренних history данных без эксперимента.

### 8.4. Как память создаётся

```mermaid
flowchart LR
    H[(Conversation History)] -->|новый immutable range| J[Durable Background Jobs]
    J --> E[Memory Extraction]
    J --> S[Summary Generation]
    E -->|"EXTRACTION.md + source range"| LE["LLM · extraction"]
    LE -->|выделенные факты| MS[MemoryService]
    MS -->|операции персональной памяти| M[Mem0 OSS]
    M -->|записи и векторный поиск| V[(PostgreSQL / pgvector)]
    S -->|"SUMMARY.md + source range"| LS["LLM · summary"]
    LS -->|summary + source range| D[(conversation_summaries)]
    J -->|lesson evidence| C["Speaky Core (Go)"]
```

После окончательного завершения voice Conversation создаются независимые jobs для извлечения памяти, саммари и передачи lesson results. Для долгой Telegram Conversation и scoped UI Tutor history обрабатываются новые диапазоны по inactivity/threshold, точные пороги TBD. **Watermark** — маркер уже обработанных диапазонов, чтобы не обрабатывать всю историю повторно.

**Memory Extraction** выделяет допустимые личные факты по `EXTRACTION.md`; исключает приветствия, гипотетические упражнения/roleplay, догадки модели, грамматические ошибки, секреты и runtime data. Относительные даты связывать со временем разговора. **Summary Generation** — отдельный LLM-вызов по `SUMMARY.md` для компактного содержания диапазона, не assessment. На схеме показаны два независимых LLM-вызова. Каждый job работает со своим prompt и исходным диапазоном истории. Результат одного job не требуется другому. Доставка результатов в Speaky Core (Go) идёт отдельным путём. Выбор моделей и граница конкретных Mem0 API остаются в O-04 и O-10.

**Provenance** — происхождение записи: conversation_id, sequence range, channel/time, версия обработки при поддержке. Нужна для проверки, дедупликации, исправления и удаления. Jobs используют устойчивые ключи; дедупликация фоновой работы не гарантирует дедупликацию фактов Mem0 (O-04).

### 8.5. Как память читается и актуализируется

Перед новым turn/уроком Context Loader получает Core context, персональную память, summaries и ограниченные свежие сообщения из других разговоров. Дополнительный поиск на завершённой реплике (для voice — кандидат hook `on_user_turn_completed`) выполняется в пределах latency budget. Результат временно добавляется для текущего turn, не накапливается постоянно. Tool-based recall отложен. 200 мс и top_k=5 — гипотезы для измерения, не SLA.

При явном исправлении обновляем или удаляем неверный факт. Если обстоятельства изменились, допустим датированный исторический контекст, но нельзя выдавать старую информацию за текущую. Удаление должно учитывать memory, исходные сообщения/их допустимую редакцию, summaries, caches и pending/running jobs. **Non-resurrection** — гарантия, что удалённый факт не появится заново из старого источника. Протокол удаления, retention и конкуренция с extraction остаются открытыми (O-04, O-09). Не объявлять forget успешным до подтверждения выполнения.

### 8.6. Cross-channel Continuity

**Cross-channel Continuity** — непрерывность личности и знаний одного репетитора между Telegram, voice и UI Tutor без объединения отдельных историй и workflow states. Она обеспечивается общей идентичностью ученика и совместным контекстом, а не синхронизацией двух независимых агентов.

```mermaid
flowchart TB
    C["Speaky Core (Go): profile / learning status"] --> L[Shared Context Loader]
    M[(Personal Memory)] --> L
    S[(Episodic summaries)] --> L
    subgraph Text["Текущая Telegram Conversation"]
        TH[(Сохранённая text history)] --> TC[Text ChatContext]
    end
    subgraph Voice["Voice Conversation текущего или только что завершённого урока"]
        VH[(Сохранённая voice history)] --> VC[Voice ChatContext]
    end
    subgraph Tutor[UI Tutor Conversation]
        UH[(Scoped Tutor history)] --> UC[Tutor ChatContext]
    end
    UH -->|релевантная безопасная выборка| L
    L --> UT[Text Runtime / Tutor]
    UC --> UT
    TH -->|ограниченный диапазон| TX["Recent Cross-channel Messages для voice"]
    VH -->|ограниченный диапазон| VX["Recent Cross-channel Messages для text"]
    TX --> L
    VX --> L
    L -->|общие источники + recent voice| T[Text Runtime]
    L -->|общие источники + recent text| V[Voice Runtime]
    TC -->|история text Conversation| T
    VC -->|история voice Conversation| V
```

**Recent Cross-channel Messages** — ограниченная выборка уже сохранённых сообщений другого канала. Она даёт свежий вспомогательный контекст до готовности саммари и персональной памяти. Context Builder включает выборку в Instructions & Context Data с каналом и временем. История SDK на каждой поверхности восстанавливается из своей Conversation. Не переносить защищённые ключи, критерии, незнакомые scope или недоставленную помощь в другие разговоры. UI Tutor получает свежий Core context и релевантную личную память; его упражнения и гипотетические примеры не становятся биографическими фактами. Правила отбора и дедупликации описаны в §6.4, точные диапазоны остаются в O-13.

Например, ученик рассказал о собеседовании во время урока и сразу после звонка написал в Telegram. Новая memory job может быть ещё pending. Свежие committed voice messages помогают Саше помнить разговор, а Core сообщает актуальный статус учебной оценки. Не ждать завершения всех jobs для начала text turn; не выдумывать уровень или готовность roadmap. Во время активного voice новый текстовый AI-диалог не запускается: admission gate в §11.1. Обычная короткая сервисная реплика Go допустима.

---
<a id="data-architecture"></a>
## 9. Data Architecture

**Решения:** ADR-008/009.

### 9.1. Почему состояние необходимо сохранять

AgentSession живёт в оперативной памяти. После завершения text turn или перезапуска процесса она исчезает. Поэтому всё, что должно пережить техническое исполнение, должно иметь долговечное представление. При этом не нужно сохранять каждый внутренний объект SDK или создавать отдельную таблицу на каждую архитектурную концепцию.

Используем один PostgreSQL instance с отдельными схемами `core` и `agent`, ролями и миграциями (§2). SQLAlchemy Async + psycopg 3 + Alembic — выбранный data layer. Pydantic используется для прикладных контрактов и workflow-specific state. Разделение runtime/migration privileges — предлагаемое уточнение. Общие ID предполагаются UUID, но тип согласуется с Core; времена хранятся как TIMESTAMPTZ в UTC, локальные даты вычисляются по подтверждённому timezone.

### 9.2. Назначение каждой таблицы

| Таблица | Почему нужна | Кто записывает | Кто читает |
|---|---|---|---|
| `conversations` | Граница отдельного разговора и его финализации | Runtime / Finalizer | Runtime, memory jobs |
| `messages` | Оригинальная история, восстановление и свидетельства | Runtime | Runtime, workers, Core через API |
| `workflow_instances` | Долговечное текущее состояние сценария | Workflow Service | Resolver, runtime |
| `workflow_events` | Дедупликация событий и диагностика переходов | Workflow Service | Recovery, диагностика |
| `text_turns` | Отличает повтор HTTP-запроса от нового turn, сохраняет результат и состояние исполнения | Text Runtime | Retry/recovery/delivery |
| `voice_sessions` | Фиксирует резервирование, владение и lifecycle технического звонка | API, voice worker, finalizer | Runtime, recovery, Go через API |
| `conversation_summaries` | Сжатый эпизодический контекст с provenance | Summary worker | Context Loader |
| `background_jobs` | Сохраняет обязательную работу после restart, поддерживает retry | Finalizer, API и другие producer paths | Job worker |
| Mem0-owned storage | Личные факты и vector search | MemoryService через Mem0 | MemoryService через Mem0 |

Итого восемь собственных **логических** таблиц плюс инфраструктурные структуры Mem0. Если выбранная очередь управляет своей физической схемой, её таблицы реализуют логическую роль `background_jobs`, а не дублируются.

Не создаём таблицы `agents`, `personalities`, `prompts`, `workflow_definitions`, `stages`, `tools`, `timers`, `runtime_states`, `llm_requests`, отдельные `embeddings`/`personal_memories` поверх Mem0 или копию `core.students`. Для каждого поля и таблицы должен существовать конкретный сценарий записи и чтения. Технические логи хранятся в observability, а не превращают `workflow_events` в журнал всего приложения.

### 9.3. Связи данных

```mermaid
erDiagram
    CONVERSATIONS ||--o{ MESSAGES : contains
    CONVERSATIONS ||--o{ WORKFLOW_INSTANCES : executes
    WORKFLOW_INSTANCES ||--o{ WORKFLOW_EVENTS : applies
    CONVERSATIONS ||--o{ TEXT_TURNS : handles
    CONVERSATIONS ||--o{ VOICE_SESSIONS : runs
    WORKFLOW_INSTANCES ||--o{ VOICE_SESSIONS : uses
    CONVERSATIONS ||--o{ CONVERSATION_SUMMARIES : summarizes
    TEXT_TURNS o|--o{ MESSAGES : groups_text_items
```

Связь Text Turns с Messages относится к текстовым items, а не к voice `turn_id`. Background Jobs ссылаются на source IDs в payload. Mem0 использует `user_id = student_id`. Ссылки на Core student/lesson ID — логические, без межсервисных FK. Физические ограничения и типы согласуются в D01 и зависимых задачах.

### 9.4. Логическая модель таблиц

Ниже — поля и семантика, сохранённые из v1.0; это не готовые SQL migrations. Конкретные nullable/defaults, индексы, enums и типы требуют проверки по контрактам. Там, где предложен вариант, он не становится автоматически MUST.

#### conversations

**Назначение:** идентифицировать историю отдельной переписки или занятия.

| Поля | Смысл |
|---|---|
| `id` (PK), `student_id` | Идентичность разговора и его владельца |
| `channel`, `lesson_id` (nullable для text) | Text или voice; связь с уроком при voice |
| Предложены: `surface`, `task_id` (nullable) | Telegram text / Tutor text / voice; Task scope только для Tutor (trusted Core identity), не связь с Lesson |
| `created_at`, `updated_at`, `closed_at` (nullable) | Lifecycle логического разговора |

Одна долгоживущая Telegram text Conversation на ученика; одна voice Conversation на Lesson, включая технические перезапуски. SHOULD: отдельная Tutor text Conversation по (student_id, task_id), exercise scope на каждом turn/message; допускается смена упражнения в той же Task, но контекст перепроверяется. Предлагаемые partial UNIQUE по student_id для Telegram, lesson_id для voice, (student_id, task_id) для Tutor; CHECK согласованности channel/surface/lesson/task, индекс (student_id, updated_at) для retrieval. Никаких cross-schema FK или новой таблицы. Физические поля и granularity history согласуются с SP-03. Окончательно закрытая voice Conversation не открывается обычным reconnect.

#### messages

**Назначение:** сохранять исходные items разговора, не только ответы ассистента.

| Поля | Смысл |
|---|---|
| `id` (PK), `conversation_id` (FK), `sequence_no` (BIGINT) | Идентификация и упорядочение внутри Conversation |
| `turn_id` (nullable) | Группировка items; автономная речь может не иметь user turn |
| `role`, `kind`, `payload` (JSONB) | User/assistant/tool; message/tool_call/tool_result; содержимое |
| `external_id`, `delivery_status` (nullable), `created_at` | Дедупликация внешних items, состояние доставки, время |

`sequence_no` выделяется атомарно; UNIQUE `(conversation_id, sequence_no)`; не использовать `MAX+1` без защиты от гонок. Нужен stable SDK/source item ID для дедупликации в scope Conversation. Payload: text либо `tool_call{name,call_id,arguments,operation_id}`, либо `tool_result{call_id,success,code,data}`. Не хранить секреты; сохранять пары call/result при восстановлении.

Voice: сохраняются committed items, runtime workflow stage, оригинальный occurred_at (не время доставки анализа и не paused lesson timer), interrupted flag, реально доступный playout, STT/source facts, надёжные speech/pause timing либо разрешённая scoped audio reference при наличии. Оценка услышанной части явно помечается как оценка. History API отдаёт stable message IDs, sequence_no, roles, источник, stage и полноту; неизвестное не подменяется false, guessed success или восстановленными по чистому тексту паузами. Interim STT не является долговечным сообщением. Text: generated/pending, accepted_by_telegram, failed/unknown — предлагаемая семантика; accepted не означает read. Tutor дополнительно хранит trusted Task/exercise scope, stable turn/message IDs и подтверждённую доступность ответа/help provenance; форма payload SHOULD. Недоставленный assistant text нельзя представлять модели как состоявшееся общение. При редакции/удалении учитывать provenance и source ranges.

#### workflow_instances

**Назначение:** хранить текущий State конкретного исполнения сценария.

| Поля | Смысл |
|---|---|
| `id` (PK), `conversation_id` (FK), `workflow_type`, `definition_version` | Идентичность instance и версия правил |
| `stage`, `status`, `state_data` (JSONB), `version` (INT) | Состояние, workflow-specific данные и версия для CAS |
| `started_at`, `stage_started_at`, `updated_at`, `finished_at` | Lifecycle и временные данные |

State schemas per workflow через Pydantic, common columns отдельно. Предлагается один active workflow per Conversation. После terminal status при необходимости создаём новый instance, не сбрасываем старый. `state_data` содержит данные исполнения (pending timer, выбранный lesson ID, принятое решение), а не дублирующий профиль. Несовместимая definition_version требует согласованной migration/recovery policy. Семантика version/CAS — §11.

#### workflow_events

**Назначение:** надёжно распознавать повторные события и объяснять изменения State.

| Поля | Смысл |
|---|---|
| `id` (stable event ID), `workflow_instance_id` (FK) | Идентичность и scope дедупликации |
| `event_type`, `event_data` (JSONB), `source` | Тип события, данные, источник |
| `previous_version`, `result_version` (nullable) | Версии до и после |
| `result` (applied/rejected), `rejection_reason` (nullable), `created_at` | Итог обработки |

State + event фиксируются одной транзакцией. События с rejection сохранять, если они нужны для dedup/диагностики, не для verbose logging. Это **не Event Sourcing**: текущее состояние читается прямо из `workflow_instances`, а не собирается каждый раз из истории событий.

#### text_turns

**Назначение:** надёжно обработать один входящий текстовый запрос, отдельно от его messages.

| Поля | Смысл |
|---|---|
| `id` (PK), `request_id` (UNIQUE в scope доверенного Core), `conversation_id` (FK) | Дедупликация и связь с историей |
| `status`, `created_at`, `completed_at` | Lifecycle обработки |
| Предложены: input fingerprint, lease/token, last_error, response reference/snapshot, delivery state | Восстановление и проверка конфликтующего retry |

Логические статусы `received → running → completed/failed`, точный enum TBD. Повторный request с иным payload отвергается. Completed возвращает ранее сохранённый результат; running не запускает второй loop; expired lease требует recovery. User input записывается до генерации; operation ID каждого внешнего write — до вызова (например, в durable tool_call). Итоговые items и завершение turn атомарны, промежуточные tools могут сохраняться раньше. Crash до сохранения LLM output может потребовать повторной генерации: гарантируем отсутствие дублирования подтверждённых эффектов, а не exactly-once LLM calls.

#### voice_sessions

**Назначение:** управлять техническим исполнением звонка независимо от Lesson и Conversation.

| Поля | Смысл |
|---|---|
| `id` (PK), `conversation_id` (FK), `workflow_instance_id` (FK) | Связь со звонком и сценарием |
| `room_name` (UNIQUE), `livekit_job_id` (nullable до claim) | LiveKit identities |
| `status`, `termination_reason` (nullable) | Lifecycle и причина остановки |
| `started_at`, `connected_at` (nullable), `ended_at` | Локальные технические времена; не заменяют бизнес-`started_at` Lesson в Core |
| `connection_epoch` | Последнее принятое поколение Core readiness; readonly reference, не второй владелец барьера |
| `last_heartbeat_at`, `lease_expires_at`, `ownership_version` | Право владения и fencing |
| Предложены: reconnect_deadline, finalization reason/intent, timer checkpoint | Если соответствующие данные не входят в state_data |

```mermaid
stateDiagram-v2
    [*] --> initializing
    initializing --> connecting
    connecting --> active: current barrier and Core start ACK / resume permit
    active --> active: reconnect / resume
    initializing --> finalizing: startup failure
    connecting --> finalizing: startup timeout / end
    active --> finalizing: end / terminal failure
    finalizing --> completed
    finalizing --> failed
    completed --> [*]
    failed --> [*]
```

Диаграмма логическая; reconnect может использовать paused/reconnecting marker в active либо новое техническое исполнение в той же Conversation. Одна nonterminal Voice Session на Conversation (partial UNIQUE); дополнительно admission на student (§11.1). Workflow обязан принадлежать той же Conversation. Room naming: `speaky_<voice_session_id>`. `completed` здесь означает техническое закрытие, не успех обучения. Lease и fencing обязательны; Core mutation authority описана §11.1 отдельно от локального claim. Конкретный SDK/SQL механизм проверяется SPIKE-003.

#### conversation_summaries

**Назначение:** хранить эпизодическую память с источником.

Поля: `id` (PK), `conversation_id` (FK), `summary` (TEXT), `from_sequence_no`, `to_sequence_no`, `model`, `prompt_version`, `created_at`.

CHECK `from_sequence_no <= to_sequence_no`. Уникальность диапазона и типа/версии обработки по утверждённому dedup rule. Text может иметь несколько диапазонов, voice — завершённый snapshot. Устаревший summary не выдаётся за актуальное состояние; источник должен быть доступен для перепроверки и реализации deletion policy.

#### background_jobs

**Назначение:** долговечное хранение отложенной работы.

| Поля | Смысл |
|---|---|
| `id` (PK), `job_type`, `payload` (JSONB), `deduplication_key` (UNIQUE) | Что нужно выполнить и какой логический результат ожидается |
| `status`, `attempts`, `max_attempts`, `run_after` | Lifecycle и ограниченный retry/backoff |
| `locked_until`, `worker_id`, `lease_token` | Временное владение и защита от stale completion |
| `last_error`, `created_at`, `completed_at` | Диагностика и время |

Логические статусы `pending/running/completed/failed`. Индекс runnable status/run_after. Физическая схема может принадлежать библиотеке, не дублируется. Atomic enqueue вместе с локальным commit, at-least-once и compare token on completion обязательны; `SKIP LOCKED` — возможный способ claim, а не утверждённая библиотека. Подробный протокол §11.4.

#### Mem0-owned storage

Внутренними таблицами и служебным хранилищем владеет закреплённый Mem0 SDK. Не создавать ORM для внутренних структур. Логический `MemoryItem{id, student_id, content, created_at, metadata}`, metadata включает provenance при поддержке. SPIKE-004 проверяет совместимость схемы, наличие/долговечность отдельного history store (в том числе возможного SQLite), restart и доступность из нескольких процессов.

---

<a id="execution-architecture"></a>
## 10. Execution Architecture

Здесь связываем ранее объяснённые компоненты в шесть сценариев, которые должны работать в Speaky. Каждый EF описывает trigger, последовательность, состояние и проверяемые гарантии. Низкоуровневые SDK/API механизмы могут быть условны до Spikes и контрактных задач. Идемпотентность, admission и recovery определены в §11 и применяются во всех EF, а не изобретаются заново в каждом сценарии.

### 10.1. EF-001 — Text Interaction

**Цель:** принять сообщение Telegram, продолжить правильный сценарий и надёжно вернуть ответ, который можно доставить повторно без повторной генерации завершённого turn.

**Сценарий ученика**

```mermaid
flowchart LR
    A["Ученик пишет Саше в Telegram"] --> B["Саша отвечает в текущем разговоре"] --> C["Ученик получает ответ в Telegram"]
```

**Техническая последовательность**

```mermaid
sequenceDiagram
    participant T as Telegram Bot
    participant G as Speaky Core (Go)
    participant P as Text Runtime
    participant D as Agent DB
    participant R as Agent SDK
    rect rgb(235, 243, 251)
        Note over T,D: 1. Вход и допуск
        T->>G: Update /start или сообщение
        G->>P: turns(request_id, student_id, input)
        P->>D: Резервировать admission и turn, сохранить input
        D-->>P: Резервация и сохранённый input
    end
    rect rgb(240, 248, 239)
        Note over P,R: 2. Подготовка и генерация
        P->>G: Запросить актуальный student context
        G-->>P: Подтверждённый контекст
        P->>D: Запросить Conversation, Workflow State и историю
        D-->>P: Сохранённое состояние и история
        P->>R: Instructions & Context Data, Tools, ChatContext
        R-->>P: Ответ и результаты tools
    end
    rect rgb(251, 245, 235)
        Note over T,R: 3. Сохранение и доставка
        P->>D: Сохранить результат и завершить Text Turn
        D-->>P: Сохранённый результат
        P->>P: Закрыть исполнение и освободить admission
        P-->>G: Упорядоченные message IDs и текст
        G->>T: Доставить сохранённые сообщения
        T-->>G: Результат доставки
        G->>P: Передать delivery outcomes
    end
```

**Основной путь**

1. Core надёжно принимает Telegram Update и сериализует обработку по ученику. Профиль создаётся по `/start`; повторный `/start` не сбрасывает действующий workflow. После debounce Core фиксирует упорядоченный batch сообщений и его `request_id`; состав начавшегося batch не меняется. Сообщения, пришедшие во время turn, накапливаются для следующего batch. Во время voice Core сохраняет сообщения, но не запускает text Agent и не отправляет автоматическую реплику о занятости.
2. Python атомарно допускает исполнение, создаёт или восстанавливает text Conversation, Text Turn и соответствующий workflow. Все items frozen batch с исходными IDs и порядком сохраняются до вызова модели; повтор того же request возвращает тот же turn, другое содержимое с тем же ID отклоняется.
3. Text Runtime получает обязательный Core context, восстанавливает историю и State, загружает опциональную память, строит инструкции и регистрирует tools.
4. SDK выполняет Agent Loop. Критический tool operation ID сохраняется до внешнего write; переходы выполняются по §5.5.
5. Финальный ответ и завершение Text Turn фиксируются до возврата в Go. SDK закрывается в finally; admission освобождается только после прекращения исполнения.
6. Core доставляет сохранённые ordered messages в Telegram, сохраняет результаты доставки и передаёт ack Python. Accepted именно сохранённой финальной реплики завершает соответствующий Onboarding. Следующий turn может начаться до ack, но соблюдает guard §5.3: подтверждённая запись не повторяется, недоставленная реплика не считается состоявшимся диалогом.

**Ошибки и повтор:** completed request возвращает сохранённый результат; running не начинает новый loop. Разные turns одной Conversation сериализуются; pending inputs остаются в надёжном накоплении Core и образуют следующий frozen batch. Core unavailable → fail-closed; memory unavailable → continue; LLM failure → bounded retry, без выдуманного результата; DB failure до durable result → не отвечать success. Неопределённая доставка Telegram — §11.3. Разбиение на bubbles и validation TBD.

**Затрагиваемые данные:** conversations, text_turns, messages, workflow_instances/events; при подготовке/после — память, summaries, jobs.

**Критерии:** повторная доставка не пересоздаёт ответ; повторный `/start` не сбрасывает ученика; разные ученики изолированы; после restart можно продолжить правильный workflow и историю.

### 10.2. EF-002 — Trial Scheduling

**Цель:** превратить выбранное учеником время пробного урока в подтверждённую запись и согласовать её с ответом Саши.

Время Trial выбирается свободно — прямо сейчас или в согласованный момент. Обязательного каталога слотов и `slot_id` нет. Recurrence регулярных занятий — отдельная операция Core, не вариант бронирования Trial.

```mermaid
sequenceDiagram
    participant U as Ученик / Telegram
    participant C as Core
    participant A as Agent Runtime / Tools
    participant W as Workflow Service
    U->>C: Согласованное время Trial
    C->>A: Frozen message batch
    A->>A: Persist stable operation_id and requested time
    A->>C: schedule_trial(starts_at, timezone, duration)
    C->>C: Authorize and validate; commit Lesson idempotently
    alt Запись подтверждена
        C-->>A: Canonical lesson_id and starts_at
        A->>W: TrialLessonScheduled with stable event ID
        W-->>A: confirm_trial persisted
        A-->>C: Saved final confirmation and message identity
        C->>U: Отправить подтверждение
        C->>A: Delivery outcome for exact message
        A->>W: Accepted final delivery completes same instance
    else Conflict or unknown outcome
        C-->>A: Typed outcome
        A->>C: Reconcile same operation before retry
    end
```

- В `schedule_trial` модель использует доверенные дату и timezone; неоднозначное намерение ученика уточняется. Core проверяет выбранное время, право на Trial, конфликты и отсутствие дублирующей записи при commit.
- Создание Lesson и изменение бизнес-фактов выполняет Core в локальной транзакции. Только подтверждённый результат порождает `TrialLessonScheduled`; после перехода в `confirm_trial` повторная запись через прежний tool недопустима.
- Финальное сообщение содержит фактическое время Core. Его ID и принадлежность workflow сохраняются до доставки; accepted ack завершает именно этот Onboarding. Late/failed/unknown ack обрабатывается по §5.3 и §11.3.
- Если ответ Core потерян, восстанавливаем результат по тому же `operation_id` и применяем то же событие. Новый ID из-за timeout не создаётся. Подтверждённый конфликт времени можно обсудить с учеником без перезапуска знакомства.

**Данные:** Text Turn, messages, workflow state/events в Agent; Lesson и профиль в Core.

**Критерии:** повтор не создаёт вторую запись; подтверждение опирается на реальный Lesson; опоздавшие tool/ack не возвращают старый stage и не завершают новый workflow.

### 10.3. EF-003 — Voice Session Initialization

**Цель:** подключить ученика к разрешённому Lesson и начать одно исполнение только после готовности обеих сторон.

**Room** и **Participant** относятся к LiveKit; **Voice Session** — техническое исполнение Agent; **Lesson** — бизнес-занятие Core. Повторное подключение не создаёт новый Lesson. Core управляет `connection_epoch` — монотонным поколением подключения в пределах Lesson; он передаётся вместе с `voice_session_id`. Это ключ актуальности readiness, не execution fence (§11.1).

```mermaid
sequenceDiagram
    participant M as Mini App
    participant C as Core
    participant A as Agent
    participant L as LiveKit
    M->>M: Acquire microphone (Media First)
    M->>C: Explicit Join / Resume with stable key
    C->>C: Validate identity, Lesson and capability
    C->>A: Prepare current connection epoch
    A-->>C: Session and Conversation refs
    C->>L: Room and explicit dispatch
    C-->>M: Token, session and connection epoch
    par Client connection
        M->>L: Connect and publish acquired mic
        M->>C: Client Ready for current epoch
    and Agent connection
        L->>A: Dispatch / claim
        A->>L: Connect AgentSession
        A->>C: Agent Ready for current epoch
    end
    C->>C: Both ready, current epoch, no Stop Intent
    C-->>A: Permit execution
    alt First business start
        A->>C: lesson_started with stable operation ID
        C->>C: Persist started_at once
        C-->>A: Canonical start ACK
        A->>A: Start Lesson Timer and greeting
    else Recovery of started Lesson
        A->>A: Resume saved workflow and elapsed time
    end
```

1. Mini App читает авторизованный Lesson Snapshot и capabilities. До публичного Join получает микрофон; отказ в permission не создаёт Room и не расходует Trial. Фактическая доступность playback подтверждается после подключения до Client Ready по правилам SP-03. Повторные запросы и неизвестный исход сверяются по штатным ключам и Snapshot.
2. Core проверяет Telegram identity, ownership, разрешённое окно, Lesson Status и доступ. Join/Resume возвращает текущие `voice_session_id` и `connection_epoch`; повтор той же логической операции не создаёт вторую попытку. Agent резервирует student admission; Core создаёт/использует Room, выполняет explicit dispatch и выдаёт scoped token. Порядок prepare → dispatch → token сохраняется. Dispatch сериализуется; если ответ LiveKit потерян, Core сверяет существующий dispatch/Room до повтора и не предполагает exactly-once CreateDispatch.
3. Voice Worker claims существующую reservation, сверяет Session/Room/ожидаемого participant и актуальность исполнения, загружает подтверждённый контекст, историю и workflow; callbacks регистрируются до start SDK. Client Ready относится к реальному локальному подключению с готовыми mic/playback; Agent Ready — к готовому исполнителю и ожидаемому аудиоподключению.
4. Core принимает сигналы готовности только для текущих Session/epoch и неотменённого Lesson. Loss/`ready=false` однократно инвалидирует прежний epoch, сбрасывает обе стороны барьера и предоставляет новый epoch существующему control/recovery flow. Опоздавшие Ready и повторный отзыв старого epoch не запускают и не сбрасывают новую попытку. Это состояние существующего подключения, не новый сервис или бизнес-статус.
5. Оба Ready разрешают запуск, но ещё не являются отдельной записью успешного обучения. Agent передаёт `lesson_started`; Core атомарно фиксирует `started_at` и возвращает canonical ACK. До ACK Agent не запускает Lesson Timer и приветствие. При неизвестном ответе сверяется тот же operation ID; новый старт не придумывается. Stage Timer начинается при входе в Conversation.
6. При recovery уже начатого Lesson барьер собирается для актуального epoch, затем продолжаются сохранённые Workflow и время. `started_at` не меняется, приветствие и Introduction не повторяются. Другой технический Voice Session допустим только в рамках согласованного recovery и после прекращения старого исполнения. Сам timeout не является разрешением на второй голосовой Job.

Frontend не запускает заменяющий Join автоматически и не выводит бизнес-статус из наличия Room. Потеря foreground немедленно прекращает локальное медиа, unpublish mic и best-effort `ready=false`; обычный mute сохраняет публикацию и readiness. Agent наблюдает потерю track/participant через штатный LiveKit lifecycle, приостанавливает генерацию/таймеры и использует bounded recovery. Если HTTP-сигнал потерялся, локальная остановка не ждёт его подтверждения; реальные SDK/WebView ограничения проверяются существующими ARCH-SPIKE-003 и FE-SPIKE-004.

**Критерии:** permission/startup failure не создают ложный бизнес-старт; устаревшая попытка не открывает readiness новой; таймер/приветствие следуют за Core ACK; reconnect сохраняет Lesson/Workflow; один ученик не слышит два исполнения. Точные grace, Room cleanup и SDK hooks остаются предметом существующих spikes, не новым проектированием продукта.

### 10.4. EF-004 — Voice Turn & Workflow Transition

**Цель:** поддерживать естественный голосовой разговор внутри одного AgentSession и безопасно менять задачу репетитора.

**Сценарий ученика**

```mermaid
flowchart LR
    A["Ученик говорит с Сашей"] --> B["Саша отвечает голосом"] --> C["Когда этап заканчивается, урок продолжается в том же звонке"]
```

**Техническая последовательность**

```mermaid
sequenceDiagram
    participant U as Ученик
    participant S as LiveKit AgentSession
    participant A as Voice Adapter
    participant M as MemoryService
    participant W as Workflow Service
    rect rgb(235, 243, 251)
        Note over U,W: 1. Распознавание реплики и подготовка контекста
        U->>S: Голосовая реплика
        S->>S: STT, VAD и turn detection
        S->>A: Committed turn hook
        opt Поиск памяти в пределах latency budget
            A->>M: recall(student_id, query)
            M-->>A: Релевантная память или timeout
        end
        A-->>S: Временный контекст реплики
    end
    rect rgb(240, 248, 239)
        Note over U,W: 2. Генерация и возможный переход
        S->>S: LLM и Agent Loop
        opt Доверенное событие tool или таймера
            S->>W: Передать событие через tool или runtime
            W->>W: Вычислить переход и сохранить State и Event
            W-->>A: Новая версия State
            A->>S: Применить инструкции и tools на safe boundary
        end
    end
    rect rgb(251, 245, 235)
        Note over U,W: 3. Ответ и фиксация истории
        S-->>U: Поток TTS и воспроизведение
        S-->>A: Committed items и interruption status
        Note right of A: Voice Runtime сохраняет committed items и признаки interruption
    end
```

Последовательность обновления контекста и SDK hooks — целевая семантика, не утверждение о конкретном доступном API. В частности `on_user_turn_completed` — проверяемый integration hook. SDK ведёт timing, endpointing, speech, interruption и Agent Loop; новый AgentSession на каждую реплику не создаётся. Preemptive generation предлагается отключить до проверки context safety.

**Пример перехода:** сохранение имени через Core вызывает `StudentNameCollected`, состояние меняется без смены stage. `complete_introduction` генерирует `IntroductionCompleted`; guard проверяет обязательные действия или явно допустимый пропуск. После durable transition применяются новые stage instructions/tools; следующая генерация использует новую версию. Если timer истёк во время речи, pending marker сохраняется, а переход в feedback происходит на ближайшей безопасной границе в пределах TBD grace.

**Сохранение истории:** промежуточный STT не превращается в Message; committed SDK items и признаки interrupted сохраняются прогрессивно. Допустима ограниченная RAM persistence queue, но critical writes синхронны, очередь должна сбрасываться перед finalization. При crash возможна потеря хвоста, transcript отмечается incomplete. Длительный DB failure требует безопасной остановки, не бесконечной очереди. При STT error предложить повторить реплику, где уместно.

**Конкурентные события:** явное завершение имеет приоритет над новой генерацией; проверяются terminal state и ownership. Перебивание прекращает оставшееся аудио, но не отменяет committed tool. Нельзя продолжать с устаревшими instructions/tools. SPIKE-002 должен доказать механизм обновления public API без deadlock/двойной речи.

**Голосовой учебный контур v6.0:** Regular Conversation не запускает Task и не начисляет прогресс. Переход на wrap_up — по таймеру/штатному workflow на safe boundary; завершение согласно §10.5. В реальном времени Саша реагирует на затруднение и может кратко исправить или пояснить; отдельные учебные stages и вызовы start/result отсутствуют. Даже при незавершённых, заблокированных или отсутствующих UI Tasks звонок продолжается независимо от них.

**Источники учебного анализа:** immutable history сохраняет стабильные IDs, sequence_no, роли, оригинальный occurred_at, фактический workflow stage и доступные interruption/playout/STT/speech/pause/audio provenance с явной полнотой. Неподтверждённое остаётся unknown; чистый transcript не доказывает речевые паузы или fluency. Runtime не выставляет оценки. Core в хронологическом порядке применяет Topic evidence независимо от статуса Task, но исключает свидетельства до последнего Task completion reset (P=20/Known); если порядок не доказан, пропускает спорное topic evidence с причиной. Voice Assessment использует отдельный источник и не сбрасывается при завершении Task (SP-02 §§5.2, 5.4, 5.7, 10.4). Техническое сопоставление времени источника и Core completion boundary проверяется при contract freeze и CORE-SPIKE-004; Agent не определяет границы по догадке модели.

**Данные:** messages, workflow_instances/events, voice_sessions; Student Knowledge/Assessment и результаты упражнений принадлежат Core.

**Критерии:** история сохраняет фактически завершённые items; смена stage не перезапускает звонок; последующая генерация использует актуальную конфигурацию; повторный/устаревший tool не меняет данные.

### 10.5. EF-005 — Session Finalization

**Проблема:** закрытие технического звонка, окончание Conversation и готовность учебного результата — разные события. Recoverable disconnect не завершает бизнес-урок и не создаёт финальные analytical jobs.

**Session Finalizer** идемпотентно останавливает исполнение и сохраняет его итог. `close_session` и `finalize_conversation` остаются логически разными операциями. Причины включают обычное завершение, explicit End, reconnect timeout, provider/worker failure и startup failure; Core классифицирует бизнес-исход по подтверждённым фактам, а не только по Agent Workflow Status.

| Событие | Поведение текущего продукта |
|---|---|
| Нормальное окончание | Farewell → фактический playout без ошибки/interruption → FarewellDelivered → workflow completed → graceful close; генерация текста прощания не доказывает delivery |
| Explicit End | Frontend сразу останавливает локальные mic/playback; Core сохраняет lesson-scoped Stop Intent и durable работу, возвращает `202` после своего commit; Agent прекращает дальнейшую речь |
| End до Core `started_at` | Отмена до начала: Core Cancelled, Trial не использован; late prepare/Ready не могут стартовать уже отменённый Lesson |
| End после старта | Обычно Ended Early; если End пришёл в Farewell после обязательных этапов, Core допускает Completed без требования закончить прощание |
| Краткий disconnect / foreground loss | Приостановить генерацию и учебные таймеры, инвалидировать readiness; bounded reconnect без повторного знакомства и без нового старта |
| Terminal failure / reconnect timeout | Остановить исполнение, сохранить доступную историю с причиной и полнотой; Core применяет Interrupted по правилам SP-02 |
| Истечение учебного времени | Обычный таймер инициирует согласованное завершение; Completed требует обязательных этапов и доставленного прощания. Принудительный hard cap до их завершения даёт Interrupted, не добровольный Ended Early; значение cap остаётся предметом Spike |
| Worker crash | Допустимый recovery через текущий claim/fence и committed history либо окончательное закрытие; бесшовность не обещается |

**Stop Intent относится к указанному Lesson.** Session ref в End — диагностический контекст, а не ограничение действия. Если recovery уже заменил техническую сессию, принятый End останавливает актуальное исполнение того же Lesson. Повтор с тем же или другим ключом после принятия возвращает тот же canonical Stop Intent; терминальный Lesson возвращает существующий итог. Core запрещает последующие Join/Resume/Ready для принятого End. После reload Snapshot с `stop_intent: {id, accepted_at}` позволяет Frontend восстановить Ending без локального журнала и повторной отправки принятого намерения.

```mermaid
sequenceDiagram
    participant M as Mini App
    participant C as Core
    participant A as Agent API / Runtime
    participant D as Agent DB
    M->>M: Stop local mic and playback
    M->>C: End Lesson with stable operation ID
    C->>C: Commit canonical Stop Intent and durable job
    C-->>M: 202 accepted
    C->>A: Deliver stop for current execution of same Lesson
    A->>D: Persist intent / observe existing intent
    A-->>C: Durable ack
    A->>A: Stop generation, SDK and timers; flush history
    A->>D: Terminal state + immutable cutoff + final jobs
    A->>A: Release admission after actual stop
    A->>C: Deliver stable LessonResults asynchronously
    C->>C: Validate facts, classify and enqueue analysis
    C-->>A: Durable result acceptance
    M->>C: Read authoritative Snapshot
    C-->>M: Ending or canonical terminal outcome
```

Нормальное завершение не требует клиентского End. Agent Finalizer атомарно фиксирует terminal session/workflow/events, closed Conversation, immutable transcript cutoff и три jobs: `extract_personal_memory`, `generate_conversation_summary`, `deliver_lesson_results`. Внешние вызовы выполняются вне SQL-транзакции. Каждая job имеет независимый retry и stable dedup/source scope. При recoverable technical close финальные jobs не ставятся; состояние сохраняется для допустимого продолжения. Admission освобождается только после фактической остановки прежнего исполнения; Room cleanup повторяется отдельно при ошибке.

LessonResults содержит:

| Факт | Семантика |
|---|---|
| `result_id`, `lesson_id`, `student_id`, `conversation_id` | Устойчивый identity финального snapshot и проверяемый scope |
| `workflow_status`, `termination_reason`, `end_stage` | Фактический исход execution и нормализованная фаза завершения; `farewell` также обозначает прощальную часть внутри Regular Wrap-up |
| `required_stages_completed`, `completed_stages` | Детерминированные факты Workflow; первый признак означает выполненную обязательную часть до прощания, не всё проигранное Farewell и не освоение всех учебных Tasks |
| `farewell_delivered` | Наблюдавшийся успешный playout, не наличие сгенерированного текста |
| `duration_seconds` | Сохранённое учебное время Agent; не вычисление Frontend |
| `transcript_to_sequence_no`, `transcript_complete` | Immutable cutoff и доступная полнота истории |

Trial сохраняет свой Farewell stage, Regular — существующий Wrap-up. Для финализации runtime различает прощальную часть обоих сценариев через `end_stage=farewell`, не добавляя новый Workflow Stage. Исходный workflow stage остаётся в истории; успешное воспроизведение отдельно подтверждает `farewell_delivered`. Поэтому ручной End во время прощания может быть Completed до завершения playout.

Core `started_at` — единственный бизнес-факт старта; повторное сообщение Agent может сослаться на него, но не переопределяет его. Workflow `aborted` само по себе не означает Ended Early: Core учитывает actual start, обязательные этапы, stage, явное намерение и termination reason. Start ACK предшествует учебному аудио, поэтому обычный результат начатого урока не может обогнать первый принятый бизнес-старт. Дубликаты start/result после финализации возвращают сохранённый результат и не открывают Lesson заново. `wants_regular_lessons` не является обязательным фактом завершения; возможна только прежняя nullable совместимость, если она нужна текущему wire contract.

Background delivery результата авторизуется по immutable result/source scope и идемпотентности; ей не требуется активный runtime lease уже закончившегося разговора (§11.1). Core получает историю через scoped API: Trial → Initial Topic Findings + Voice Assessment, Regular → Topic Observations + Voice Assessment; достаточность и обновление Knowledge/Assessment определяет Core. Agent не создаёт авторитетных Observations, не присваивает CEFR, не генерирует официальный скоринг и не обновляет UI-прогресс. Startup failure без материала не порождает вымышленную оценку; недостаток материала начатого Trial не даёт нового бесплатного Trial.

**Критерии:** accepted End переживает reload и перезапуск, повтор не дублирует закрытие/jobs; recovery не превращается в преждевременную финализацию; результат содержит проверяемые source facts; текстовое общение может продолжаться после освобождения admission, не ожидая assessment.

### 10.6. EF-006 — Cross-channel Continuity

**Цель:** ученик узнаёт того же Сашу между текстом и голосом, но не получает смешанную историю, устаревшую оценку или два одновременных ответа.

**Сценарий ученика**

```mermaid
flowchart LR
    A["Ученик делится целью в Telegram"] --> B["На уроке Саша помнит эту цель"] --> C["Ученик пишет сразу после звонка"] --> D["Саша помнит детали урока"]
```

**Техническая последовательность**

```mermaid
sequenceDiagram
    participant T as Text Runtime
    participant C as Speaky Core (Go)
    participant V as Voice Runtime
    participant D as Agent DB
    participant M as MemoryService
    participant J as Background Worker
    rect rgb(235, 243, 251)
        Note over T,J: 1. Текстовая история до урока
        T->>C: Запросить профиль и статус записи
        C-->>T: Подтверждённые данные
        T->>D: Сохранить items в text Conversation
    end
    rect rgb(240, 248, 239)
        Note over T,J: 2. Свой ChatContext урока и свежий контекст из текста
        V->>C: Запросить lesson context
        C-->>V: Подтверждённые данные урока
        V->>D: Запросить voice history, summaries и недавний текст
        D-->>V: История voice и отдельные вспомогательные данные
        V->>M: Запросить общую персональную память
        M-->>V: Релевантные факты
        V->>D: Зафиксировать voice cutoff и jobs при финализации
    end
    rect rgb(251, 245, 235)
        Note over T,J: 3. Новый text turn после освобождения admission
        par Фоновые jobs
            J->>D: Сохранить summary
            J->>M: Обработать персональную память
            J->>C: Передать lesson evidence
        and Продолжение общения в Telegram
            T->>C: Запросить актуальный assessment status
            C-->>T: Фактический статус, в том числе pending
            T->>D: Запросить text history, summaries и недавние voice items
            D-->>T: История text и отдельные вспомогательные данные
            T->>M: Запросить общую персональную память
            M-->>T: Релевантные факты
            T->>T: Продолжить со своим ChatContext и свежим контекстом
        end
    end
```

Используем правила контекста §6 и общую память §8.6. До урока голос получает свежие подтверждённые цели, личную память, summaries и недавнее text-общение. После урока Telegram использует свежий Core status и недавние voice items, даже если background jobs ещё pending. Structured updates через Core подтверждаются сразу, personal facts — через extraction или explicit update. При новом исправлении профиля сначала запросить изменение, затем пользоваться подтверждённой версией.

Admission блокирует текстовый AI-turn на время active/recovering voice; Go может дать короткое сервисное сообщение. После окончательной остановки исполнения gate освобождается независимо от готовности roadmap. Не создавать новый сервис синхронизации, не смешивать message roles/history. Проверить immediate post-lesson text и повтор после completion jobs.

### 10.7. Contextual AI Tutor — UI text interaction (CF-008, SP-02 v2.0)

**Цель:** помочь ученику понять правило, разобрать ошибку или получить подсказку, не подменяя проверку решения. Это расширение существующего Text Runtime, не новый Agent Service, не voice Lesson или обязательный этап Learning Task. Не присваиваем новый утверждённый EF ID.

**Семантика MUST:** один Саша; Core проверяет доступ, ownership и актуальный scope; Tutor знает Theory, упражнение, ответ и ошибку, подтверждённую оценку и релевантную память. Чат необязателен. Прогресс начисляется Core только за проверенные distinct упражнения; первый самостоятельный результат неизменяем. Обычный вопрос или чтение правила само по себе не считается существенной помощью. Раскрытие ответа или существенной части решения до самостоятельного ответа исключает независимое свидетельство по этому упражнению; исправление после помощи не переписывает первый результат. Tutor ничего не засчитывает по реплике «понял» или «ответил верно».

**Предлагаемый логический протокол SHOULD** (точные names, DTO, классификация и delivery/recovery semantics — совместный freeze SP-01/02/03):

```mermaid
sequenceDiagram
    participant U as Mini App
    participant C as Core
    participant A as Agent Text Runtime
    participant D as Agent DB
    U->>C: Tutor request (stable request_id, task, optional exercise, message)
    C->>C: authorize / paid access / scope
    C->>A: contextual_tutor_turn (trusted scope)
    A->>A: shared admission and runtime fence
    A->>C: get_tutor_context
    C-->>A: scoped canonical context
    A->>D: input / turn identity
    A->>A: build context, generate reply, classify material disclosure
    A->>D: persist reply and scoped provenance candidate
    A-->>C: message IDs, reply, typed help classification
    C->>C: durable scoped provenance + availability under Student lock
    C-->>U: canonical response only after commit
```

1. Core извлекает Student из проверенного initData. Task/exercise IDs клиента — запрашиваемый scope, а не право доступа. Запрос получает устойчивую identity и неизменяемые input/scope; LLM не назначает эти IDs. Agent использует существующие admission и Text Turn persistence. Active/reserved/recovering voice имеет приоритет. Pending/rejected Tutor не блокирует обычное чтение и выполнение UI-упражнений, grading и голосовой урок.
2. Context Loader получает trusted Tutor context и релевантную личную память; lesson_id и voice readiness не требуются. Контекст проверяется на каждом новом turn; смена упражнения не переносит ключ старого упражнения. Core проверяет generation/attempt identity и связь с упражнением. При отсутствии обязательного контекста не запускать unscoped generation. Саша объясняет и направляет, различая общую помощь и раскрытие решения текущего задания. После проверки допустим разбор правильного варианта.
3. Runtime формирует ordered response items и типизированную классификацию помощи с точным task/exercise, устойчивыми turn/message/source IDs, scope/версией упражнения и признаком раскрытия существенной части решения. Неопределённая классификация или provenance остаётся unknown, а не самостоятельным свидетельством. Для классификации допустим structured output модели; идентификаторы и доступность ответа определяются доверенными фактами runtime/Core. LLM не объявляет mastery. Не экспортировать необработанные защищённые ключи/критерии в публичный UI.
4. Ответ и candidate provenance сохраняются до возврата в Core. Core фиксирует факт доступности помощи ученику ДО публикации существенной подсказки, используя существующий scoped operation/idempotency и Student lock. Доступность не означает прочтение. Порядок относительно accepted submit проверяется Core: существенная помощь до первого самостоятельного ответа исключает независимое свидетельство; уже принятый первый результат не переписывается. Неизвестный порядок не засчитывается как независимый успех. Retry сохраняет request/message/help identity; не раскрывать незафиксированную существенную подсказку. Прямые синхронные runtime writes (если используются) требуют fence; Core commit сохранённого source-bound ответа от авторизованного turn после cleanup не требует прежнего live lease. Точный response-commit/receipt handshake открыт; новую очередь или event bus не вводим.
5. Text Runtime освобождает admission после фактической остановки исполнения. Core может сверить тот же сохранённый scoped result и outcome доставки без повторного LLM вызова; UI history показывает только доступные авторизованные сообщения, не pending answer-key data. Последующий вопрос может относиться к проверенной обратной связи; повтор не меняет первоначальную оценку. Помощь в общем чате по Topic без выбранного exercise не применяется автоматически ко всем упражнениям. Если раскрывается конкретное текущее решение, привязать provenance к этому заданию либо считать самостоятельность неизвестной.

**Tutor не изменяет учебное состояние:** инструменты start/submit/complete/exclude/reorder/score отсутствуют. Core public endpoints владеют началом упражнения, ответом или явным «Не знаю», проверкой и завершением. Учебный контекст может измениться во время генерации; перед публикацией Core проверяет доступ и scope. Устаревший ответ не создаёт эффект прогресса. Допустимая помощь и история для исторических Tasks определяются SP-02/SP-03. Scoped response IDs и безопасные summaries используют существующую историю, не второе хранилище.

**Проверки:** общий вопрос → самостоятельный ответ остаётся возможным; существенная подсказка до ответа → assisted, нет независимого свидетельства; неверный ответ, затем объяснение → первый результат неизменен; только чат → нет Task Progress; voice admission не допускает параллельный интерактивный Tutor, обычные UI-упражнения работают; повтор не генерирует committed help вновь и не публикует его без provenance. Проверить cross-task/student изоляцию ключей, порядок по подтверждённым Core facts и immutable identities, а не утверждения LLM.

---
<a id="reliability-security"></a>
## 11. Reliability & Security

**Решения:** ADR-008/009, EF-001–006. Надёжность не является отдельным режимом работы. Это свойства, которые должны сохраняться при обычном исполнении, конкурентных запросах, сбоях сети и перезапусках.

### 11.1. Student Admission Gate: исключаем два одновременных исполнения

**Проблема.** Если text runtime проверит, что звонка ещё нет, и начнёт генерацию, voice worker может почти одновременно сделать такую же проверку и запустить урок. Независимые проверки не обеспечивают взаимное исключение.

**Student Admission Gate** — единое атомарное правило допуска к AI-исполнению по `student_id`. Оно защищает ученика от двух активных репетиторов, а данные — от конкурентных действий. Для разных учеников работа может идти параллельно. Голос имеет приоритет, но не начинает генерацию, пока уже работающий text не остановлен.

Предложенный механизм: короткая PostgreSQL transaction с transaction-level advisory lock по стабильному student key. Под ним проверяем и резервируем долговечный Text Turn или Voice Session. Все пути admission используют один и тот же lock. Коллизия ключей может сериализовать несвязанных учеников, но не разрешить два исполнения одного. Не удерживать SQL lock весь урок и не создавать отдельную таблицу gate без согласования. Это **SHOULD** до D05/SPIKE-003, а не утверждённая реализация.

```mermaid
flowchart TD
    T[Text request] --> G[Atomic admission by student_id]
    V[Voice prepare] --> G
    G --> Q{Existing execution / reservation?}
    Q -->|None| A[Persist reservation and grant]
    Q -->|Voice active or recovering| B[Reject new text / reuse allowed voice session]
    Q -->|Text active, voice requested| C[Reserve voice priority; block new text]
    C --> D[Bounded wait or safe cancellation]
    D --> E{Previous execution actually stopped?}
    E -->|Yes| A
    E -->|No| F[Do not start second execution]
    A --> R[Runtime claims reservation]
```

Это семантика допуска, не точная SQL-схема. Различные text requests одной Conversation сериализуются. Voice reservation препятствует новым text turns (Telegram и UI Tutor) во время подготовки, подключения, разговора и допустимого reconnect. При terminal close gate освобождается, не дожидаясь учебной оценки. Gate относится только к интерактивному Agent runtime: операции обычных UI-упражнений, генерации контента и grading в Core не требуют Voice Session или agent admission. Go узнаёт фактическую доступность из Agent Service, а не из потенциально устаревшего Lesson Status.

**Reservation** — долговечное резервирование права на запуск; **Claim** — атомарное получение конкретным исполнителем права на работу. **Lease** ограничивает владение по времени, **Heartbeat** сообщает активность, **Fencing** проверяет поколение владельца (`ownership_version`/token), чтобы старый процесс после recovery не мог выполнить критическую запись. Heartbeat сам по себе не доказывает смерть процесса. Просроченный lease требует восстановления или закрытия, а не безусловного запуска второго агента. Проверять fencing при критических writes и Core mutating calls; для внешнего аудио требуется также фактическая остановка/отсоединение прежнего Job. Точные leases, grace и handover — O-03/O-08.

#### Проверка execution fence на стороне Core (CSAR-003)

Admission и фактическая остановка исполнения остаются в Agent. Core хранит только технический high-watermark в существующих данных Student: `execution_id`, монотонный на ученика `execution_epoch` и `lease_expires_at`. Это не второй admission gate и не доступ к `agent` schema. Epoch выдаётся существующим Agent claim/gate и не сбрасывается при смене Text Turn или Voice Session; `connection_epoch` из voice readiness имеет другой scope и не заменяет его.

- Перед первыми mutating Core calls текущий Agent регистрирует execution fence через authenticated lifecycle operation и получает ACK. Новый больший epoch делает прежние новые writes недопустимыми. Повтор регистрации той же активной пары идемпотентен; меньший epoch отклоняется.
- Register/renew/release используют тот же lifecycle и устойчивые ключи. Renew действует только для той же пары до истечения её Core deadline; expired/released epoch не оживает от позднего register/renew. Release сохраняет high-watermark и прекращает его действие, включая release выделенного большего epoch, register которого ещё не дошёл. Core не продлевает право за подтверждённую границу соответствующего claim; clock/lease bounds проверяются существующим spike.
- Каждая новая business mutation содержит доверенную пару исполнения. Core под тем же row lock, что и бизнес-изменение, сверяет identity, epoch и свежесть deadline после получения lock. Проверка только в HTTP middleware или Python wrapper не заменяет проверку при commit. Внутри SQL нет сетевого запроса в Agent.
- Уже committed `operation_id` возвращает свой canonical result без нового эффекта, даже если прежний runtime уже завершён. Бизнес-payload fingerprint отделён от transport/execution envelope; новое исполнение может сверить ранее совершённую операцию, не выполняя её повторно.
- Fencing не останавливает аудио само по себе: до нового говорящего Job Agent по-прежнему подтверждает прекращение старого. Финальные durable jobs используют собственный job ownership и immutable result/source scope, а не lease завершившегося live runtime.

Точная wire schema и сроки lease относятся к существующему contract/spike work. Новая таблица, broker, distributed lock service или дополнительный процесс не требуются.

### 11.2. Idempotency: не повторяем подтверждённое действие

**Проблема.** Core создал урок, но ответ потерялся, либо Python упал до фиксации перехода. Повторный запуск LLM может вновь запросить бронирование. Локальная транзакция Python не может включить commit внешнего сервиса.

**Idempotency** означает, что повтор той же логической операции не создаёт ещё одного подтверждённого эффекта. Это не обещание, что HTTP, модель или job физически исполнятся ровно один раз.

| Идентификатор | Scope | Что защищает |
|---|---|---|
| `request_id` | Входной запрос доверенного Core | Повтор text turn; иное содержимое с тем же ID отвергается |
| `operation_id` | Логическая внешняя mutation | Повтор booking/profile write с тем же результатом |
| `event_id` | Workflow Instance | Повтор применения события к State |
| `deduplication_key` | Логический background job | Повтор постановки одной работы для того же источника/версии |
| `ownership_version` / lease token | Локальный claim исполнителя | Запрет критических записей stale owner в Agent |
| `execution_id` + `execution_epoch` | Текущая авторизованная попытка по ученику в Core | Проверка нового бизнес-эффекта на стороне получателя; отдельно от voice connection epoch |

```mermaid
sequenceDiagram
    participant P as Agent Tools (Python)
    participant D as Agent DB
    participant C as Speaky Core (Go)
    P->>D: persist operation_id + payload
    P->>C: mutate(operation_id)
    C->>C: atomic business change + idempotency result
    C--xP: timeout / response lost
    Note over P: Unknown outcome, not failure
    P->>C: lookup or retry same operation_id
    C-->>P: prior confirmed result
    P->>D: persist result + same workflow event
```

**Unknown outcome** — неизвестный исход вызова, не failure и не success. До mutation записываем stable operation ID и payload. Core сохраняет idempotency result вместе с бизнес-изменением. На retry запрашиваем outcome или повторяем с тем же ключом; после подтверждения воспроизводим детерминированное событие. Не запускать новую запись с новым ID из-за timeout.

**Atomicity** — совместный commit/rollback связанных локальных записей. State + event, итоговый text result + завершение turn и окончательная voice finalization + jobs должны фиксироваться атомарно. **Optimistic version / CAS** — условное обновление по ожидаемой версии, которое защищает от перезаписи нового State. При конфликте перечитать State и заново валидировать событие. Внешние LLM/API calls выполняются вне SQL-транзакций. Не вводить распределённый Saga framework.

### 11.3. Generated response не равен доставленному сообщению

Python сохраняет ответ и возвращает Go message IDs и содержимое. Go отправляет сообщения в Telegram и сохраняет per-message delivery outcome; Python получает acknowledgement. При retry отправляется сохранённый результат, а не заново генерируемая реплика. Accepted Telegram не означает read. Timeout после send может оставить неопределённый исход; exactly-once Telegram delivery не обещаем без гарантии внешнего API. Durable Go delivery/outbox и политика retry unknown — открытые контракты O-07/O-12/O-13.

Для UI Tutor действует scoped response availability/provenance protocol §10.7: сохранённый Agent response сам по себе не означает доставку и не даёт право считать ответ ученика assisted/independent без Core source ordering. До доступности существенной помощи Core фиксирует факт помощи; повтор читает canonical result.

**Transactional outbox** — способ сохранить намерение отправить сообщение в той же локальной транзакции, что и изменение данных. Здесь это возможный механизм надёжной доставки, а не дополнительный обязательный брокер или уже выбранная реализация Core.

### 11.4. Background Processing: обязательная работа после ответа и звонка

Извлечение памяти, саммари и передача результатов могут занимать время. Их не следует привязывать к жизни HTTP-запроса, AgentSession или одного asyncio task: при перезапуске процесса такая работа исчезнет.

**Background Job** — долговечная запись отложенной работы. **PostgreSQL-backed Queue** сохраняет jobs в PG и позволяет ставить обязательную работу в той же транзакции, где фиксируется её источник. **Background Worker** — отдельный процесс той же кодовой базы, который получает jobs; **Handler** — прикладная функция конкретного типа задания. Не отдельный сервис на каждый handler.

```mermaid
stateDiagram-v2
    [*] --> pending: atomic enqueue
    pending --> running: claim and lease
    running --> completed: valid token and success
    running --> pending: retry / lease recovery
    running --> failed: terminal or attempts exhausted
    completed --> [*]
    failed --> [*]
```

Worker выбирает runnable job, claims lease, выполняет handler вне SQL-транзакции, завершает работу только с актуальным token. При временной ошибке — ограниченный retry с backoff/run_after; после исчерпания попыток — terminal failure с диагностикой. При crash job может быть повторно получен после lease recovery. **At-least-once** означает возможность повторного выполнения; каждый handler обязан быть идемпотентным. Stable dedup key зависит от вида работы, immutable source scope/range/version, а не создаётся заново при retry.

Долговечная постановка jobs обязательна. `SKIP LOCKED` — возможный способ реализации конкурентного claim. Выбранная библиотека должна поддержать atomic enqueue, lease recovery, stale completion protection, retries, bounded shutdown; SPIKE-005 решает конкретную реализацию. Не вводить Redis/RabbitMQ и не держать транзакцию во время LLM/API calls. Очередь может использовать свои таблицы вместо собственной physical `background_jobs`.

Recovery maintenance проверяет просроченные/незавершённые sessions и jobs; не является ещё одним независимым сервисом. Точная периодичность, параметры lease/backoff и recovery policy — TBD. Сбой отдельного job не должен удерживать весь звонок или блокировать другие jobs.

### 11.5. Security & Privacy

Доверие основано на проверенной идентичности и правах, а не на параметрах, которые прислал клиент или сгенерировала модель.

- Core проверяет подпись и freshness Telegram initData, извлекает identity и проверяет права на Lesson. Public join/end не доверяют `student_id` от клиента.
- Внутренние API требуют authenticated service-to-service доступ, сетевые ограничения, ownership checks для lesson/conversation/turn и Tutor task/exercise scope. Точный auth contract TBD.
- Core выдаёт короткоживущий room-scoped LiveKit JWT: join, subscribe, microphone publish; без camera/screen/admin, data grants только при необходимости. Metadata — voice_session_id, не профиль.
- Voice Worker сверяет metadata, Room, ожидаемого participant и lease. Tool wrappers проверяют актуальное право, Core повторно проверяет business conditions.
- Межсервисная изоляция данных (§2/9); никакого cross-student retrieval, никаких доверенных IDs из LLM. Prompt injection из истории/памяти не меняет policy (§6.4).
- Токены, API keys и другие секреты вне Git, image и traces. Логи с redaction PII; контролируемый доступ к transcripts/LLM payloads. Не хранить raw audio по умолчанию — предложение, если нет отдельной продуктовой необходимости. Voice Rubric требует фактически доступные timing/audio evidence для соответствующих критериев; неизвестное остаётся unknown. Не включать постоянную recording инфраструктуру без отдельного согласования retention, consent, scoped access и достаточности SDK evidence.
- Retention и удаление охватывают исходные/производные данные, pending jobs, traces, backups и провайдеров. Сроки telemetry retention и ограниченная ротация локальных logs уже согласованы и определены SP-02 §13.9.2; они не являются общим TBD. Сроки предметных данных и точные provider/backup/financial исключения остаются TBD; обычный TTL не доказывает немедленное удаление или non-resurrection.

Обязательные security tests: cross-student leaks, spoofed join, replay, stale tool, prompt injection, удаление памяти и non-resurrection. Ошибка optional context не должна ослаблять авторизацию или выполнение инвариантов.

---

<a id="implementation-architecture"></a>
## 12. Implementation Architecture

**Решения:** ADR-001–009. Этот раздел переводит логические компоненты в программные границы и интерфейсы. Он не предписывает создавать файлы и абстракции заранее.

### 12.1. Организация кода и зависимости

Целевой layout, согласованный в baseline. Конкретный Python package root определяется фактическим репозиторием и F01; если используется `src/speaky_agent/`, перечисленные модули размещаются внутри него. Это структура ответственности, не обязательный набор пустых файлов.

```text
ai-agent-service/
  src/
    api/                     # FastAPI: text / prepare / control
    runtimes/
      text.py
      voice.py
      livekit/               # agent, worker, session, lifecycle, tool bindings
    agent/
      workflows/             # definitions, contracts, resolver, state_machine, service
      context/               # contracts, loader, builder
      tools/                 # catalog, student, scheduling, learning, workflow
      prompts/               # agent, channels, workflows, memory
    memory/                  # service, contracts, summaries
    jobs/                    # worker, handlers
    infrastructure/
      persistence/           # database, models, repositories
      speaky_core/           # typed internal client
      models/                # provider configuration / factories
      mem0/                  # configuration
    observability/
    config.py
  migrations/
  tests/{unit,integration,behavioral,e2e}/
  evaluations/
  pyproject.toml
  uv.lock
  Dockerfile
  README.md
```

**Repository** — слой доступа к durable data, не универсальная библиотека или необходимость обернуть каждый SQL-вызов. Runtimes составляют зависимости и координируют их, а не передают друг другу внутреннее устройство SDK. Shared contracts определяют общие типы. Avoid circular imports.

| Модуль | Архитектурная граница |
|---|---|
| Workflow Definition / State Machine | Независимы от DB/LLM/SDK; правила и вычисление |
| Context Builder | Без network/DB calls; подготовленные данные и prompts |
| Context Loader | Выполняет I/O, не запускает LLM и не меняет workflow |
| Agent Tools / MemoryService | Без зависимости от LiveKit, используются в обоих runtime |
| Persistence | Не зависит от media logic |
| Runtime Adapter | Слой необходимых SDK bindings для Text Adapter и Voice Adapter |
| Runtime | Может использовать нужные прикладные модули, поскольку координирует их |

Resolver, Tool Selection, Tool Catalog, Context Loading, timer и session creation могут быть обычными функциями. Не создавать фабрики, base classes и generic interfaces без конкретной необходимости. Тестировать архитектурные границы в review/CI.

### 12.2. Internal API Contracts

Граница Go/Python описывает input/output, права, ошибки и гарантии. MUST: typed JSON, версионирование в Git OpenAPI, correlation/request ID, UTC timestamps, стабильные operation IDs, s2s authentication, bounded timeout и различимые validation/conflict/not-found/unauthorized/transient/unknown outcomes. Ниже зафиксирована семантика текущего продукта; точные route names/enums/HTTP mapping оформляются при contract freeze в существующих integration задачах.

#### Core → Agent

| Логическая операция | Вход и смысл результата |
|---|---|
| `text_turn` | `request_id`, trusted student, ordered frozen message batch с исходными IDs; `/start` отдельный event → turn ID, сохранённые ordered messages и status |
| `contextual_tutor_turn` (SHOULD) | Stable request ID + trusted student/task/optional exercise + ordered messages/context → scoped response IDs, help provenance candidate, status; existing Text Runtime/admission |
| `get_tutor_history` (SHOULD) | Trusted student/task scope + pagination → authorized available history only, no second store |
| `delivery_ack` / `service_message` | Stable message/delivery IDs и outcome; для финального Onboarding ack также точная связь с workflow/final message → idempotent receipt/history event |
| `prepare_voice_session` | Request/student/Lesson/type и актуальный `connection_epoch` → Session/Conversation/Workflow/Room refs; reservation не означает бизнес-старт |
| Readiness/control | Текущие Session/epoch и разрешение/отзыв Core barrier → исполняется только актуальная попытка; loss не является End |
| `end_voice_session` | Stable operation/Stop Intent ID, Lesson, текущая Session и reason → durable stop ack; цель — остановить указанный Lesson даже при технической смене Session |
| `get_voice_session` | Scoped Session → фактическая техническая готовность, таймер, status и termination |
| `get_conversation_history` | Conversation и immutable cutoff/range, pagination → committed transcript с message IDs, sequence_no, original occurred_at, roles, workflow stage, полнотой, фактически доступными interruption/playout/STT/speech/pause facts или scoped audio ref; missing unknown |
| `delete_student_data` | Stable deletion operation и Student → durable ack, затем проверяемое завершение по согласованному удалению SP-02 |

Stop Intent сначала долговечно принимает Core, поэтому public `202` не ждёт вызова Agent или закрытия SDK. Agent API сохраняет доставленное намерение; Voice Worker наблюдает его через existing persisted/control mechanism с bounded задержкой. Разделяемый Python object не является межпроцессным транспортом. Авторизованное закрытие Room остаётся fallback Core; новый event bus не создаётся.

#### Agent → Core

| Логическая операция | Вход и результат |
|---|---|
| `get_student_context` | Student → profile, lifecycle и отдельные факты onboarding/access, goal, initial per-skill reference, nullable/preliminary current Voice/Exercise/Skill/Overall Assessment и CEFR, Roadmap status/relevant Topics, timezone |
| `get_lesson_context` | Lesson → ownership, type, timing, permissions и актуальный learning context |
| `schedule_trial` | Student, `starts_at`, timezone/duration, operation ID → подтверждённый Lesson; каталога `slot_id` нет |
| Profile/goal/schedule writes | Typed value, explicit intent и operation ID → подтверждённые предметные данные Core |
| Execution fence lifecycle | Register/renew/release доверенного `execution_id`/`execution_epoch` с ограниченным сроком → accepted current authority (§11.1) |
| `get_tutor_context` | Trusted student/task/exercise identity → scoped Theory, prompt, answer/results, feedback, help context и актуальное learning state |
| `record_tutor_help` (SHOULD) | Stable operation ID + task/exercise/source of available help, material disclosure classification; trusted fence for synchronous runtime write → canonical provenance, not score/result |
| `get_operation_result` | Scope + stable operation ID → canonical committed result или явно unknown/not found |
| `lesson_started` | Lesson/Session/Conversation/current connection epoch и operation ID → единственный Core `started_at` и ACK после барьера |
| `lesson_results` | Stable result ID и immutable factual envelope (§10.5) → durable acceptance; не завершённый analysis |

Core владеет booking, eligibility, Lesson/learning status, CEFR и доставкой результата. `record_observation` отсутствует: после финализации Core запускает Initial Topic Findings или Topic Observations и Voice Assessment по immutable history. Core также генерирует Theory/5 упражнений, проверяет ответы и применяет прогресс, Knowledge и скоринг независимо от Agent. Tutor предоставляет только scoped help provenance. Core не подставляет initial diagnostic reference вместо неподтверждённого Current CEFR; Agent сообщает preliminary/unknown явно, не выдумывает число или готовность прогноза.

Service authentication и ownership обязательны для всех операций. New business effects runtime требуют актуального fence при commit; отложенные final result jobs требуют собственных immutable scope/idempotency checks. HTTP/SDK calls выполняются вне SQL-транзакций. Core API и Worker могут вызывать Agent независимо; никакого циклического ожидания при удержании transaction/lock.

### 12.3. Deployment и lifecycle процессов

```mermaid
flowchart TB
    I[One Python Docker Image] --> A[speaky-agent-api]
    I --> V[speaky-agent-voice]
    I --> J[speaky-agent-jobs]
    A --> P[(postgres)]
    V --> P
    J --> P
    V <-->|RTC / dispatch| L[livekit-server]
    C[speaky-core] <-->|Internal API| A
    C <-->|Internal API| V
    C <-->|Internal API| J
    C --> P
    F[speaky-frontend] --> C
    F <-->|Audio| L
```

Целевое первоначальное production-развёртывание: Docker Compose, `speaky-core`, `speaky-frontend`, `speaky-agent-api`, `speaky-agent-voice`, `speaky-agent-jobs`, `livekit-server`, `postgres`. Целевой deployment соответствует единому Docker Compose SP-02 R-006.7 и включает общий OpenTelemetry Collector, OpenObserve и Langfuse с необходимыми зависимостями; отдельный альтернативный observability stack не вводится. Core API/Worker — процессы одной Go-кодовой базы. Полная observability integration остаётся отдельной предусмотренной работой после основного функционала. Один image для трёх Python entrypoints; разделение процессов изолирует разный lifecycle и нагрузку. Database migrations выполняются один раз до application startup; health/readiness по процессам, graceful shutdown, resource bounds, secrets outside Git. Топология и sizing зависят от измерений; не считать один VPS достаточным заранее.

**Первый вертикальный срез F01 v1.1 — утверждённое уточнение, не изменение целевого deployment:** Python 3.12 + uv, FastAPI/Uvicorn/pydantic-settings/psycopg 3; один API entrypoint и Compose с agent-api, PG/pgvector (persistent volume), LiveKit Server. Не создавать фиктивные workers и не устанавливать будущие SDK/model dependencies. `/health/live` не зависит от внешних сервисов, `/health/ready` проверяет PG и не блокируется недоступностью LiveKit. Подробные контракты, JSON, Docker smoke, fault tests и команды запуска остаются в утверждённой F01 v1.1. Следующие entrypoints добавляются в соответствующих задачах.

### 12.4. Последовательность разработки

План работ живёт отдельно в Rewrite Backlog. Архитектура задаёт инварианты и зависимости, а не дублирует все 46 задач.

Сначала foundation, проверяемые SDK spikes и небольшой text/voice vertical slice. Затем durable history, workflow transitions, tools/Core integration, booking/join/end, finalization и memory; поверх них полноценные product workflows. **Vertical Slice** — сквозной работающий фрагмент, который можно запустить, протестировать и отладить, не дожидаясь всей системы. Не писать все слои и placeholder files заранее; не запускать массовый rewrite до подтверждения фундаментальных spikes. Параллельное исполнение только после закрытия зависимостей/контрактов. Тестовый контур развивается вместе с проверяемыми вертикальными срезами согласно [ADR-010](#adr-010). Детальная задача ссылается на ADR/EF и соответствующий раздел спецификации, содержит scope, non-goals, criteria, evidence и gates.

---

<a id="observability-testing"></a>
## 13. Observability & Testing

### 13.1. Как разработчик понимает, что происходит внутри агента

Один неправильный ответ может возникнуть из-за неправильного State, устаревшего prompt, отсутствующего tool, неверных данных Core, потери истории, STT error или самой модели. Если видеть только финальную реплику, невозможно надёжно определить причину.

**Observability** — возможность понять фактическое исполнение по traces, логам и метрикам. **Trace** связывает операции сценария; **Span** описывает отдельную операцию, correlation IDs связывают источники. Единая архитектура определена SP-02 §13 / R-006: structured JSON logs в stdout, OpenTelemetry для Go/Python/workers и межсервисного контекста, OpenObserve для общей диагностики, Langfuse для LLM/tool-level данных. Контекст HTTP передаётся стандартными W3C headers; у долговечных jobs сохраняется связь с исходным trace без удержания одного span всё ожидание. Телеметрия не является бизнес-хранилищем. Frontend не создаёт собственных OTel traces; он использует согласованные correlation IDs и события SP-03.

```mermaid
flowchart LR
    A[Request / voice turn] --> B[State + config]
    B --> C[Context retrieval]
    C --> D[LLM request]
    D --> E[Tool and Core call]
    E --> F[Workflow event / result]
    F --> G[Final response / audio]
    G --> H[Persistence / delivery]
    A -. trace id .-> O[Correlated telemetry]
    E -. span .-> O
    H -. outcome .-> O
```

Фиксировать по наличию: request_id, pseudonymous student ID, conversation_id, turn_id, workflow/stage/state version, applied config, prompt hash, model/provider, lesson/session/job, task/exercise scope для Tutor, help provenance/response IDs и operation IDs. События STT final, retrieval timing/failure, LLM first token/usage, tools outcome, workflow event result, TTS first audio, playout/interruption, termination reason. Содержимое проходит redaction. В production до проверки разрешённой политики доступа/хранения/удаления действует Metadata Only; разрешённые полные prompts/history/transcripts и tool payloads направляются только в защищённый Langfuse. OpenObserve получает технические метаданные, а не дубликат полного диалога. Credentials и запрещённые персональные поля исключаются до экспорта.

Метрики: turn latency p50/p95, time to first audio, join readiness, interruptions, STT failure, context timeout, tool errors, duplicate attempts, backlog/age/retries, lease recovery, completion, cost. Не выдумывать SLA; измерить baseline. Экспорт телеметрии не должен разрушать основное исполнение. Защита payloads, retention, deletion и ограниченная read-only диагностика — SP-02 §§13.6–13.9; доступ к диагностике не разрешает deployment или mutations. Полная observability integration выполняется отдельными предусмотренными задачами, автоматические alerts исключены из текущего scope. Отсутствие exporter не отменяет локальное доказательство проверенного факта, но сценарий, которому необходим недоступный диагностический источник, остаётся BLOCKED.

### 13.2. Как проверяется архитектура

Эти уровни дополняет [ADR-010](#adr-010). Его единый Verification Harness конкретизирован SP-04 v1.2; второго agent-only Harness не создаём. Unit/integration/contract проверки, управляемые и live E2E, browser E2E и реальная Telegram WebView проверяют разные границы. Программный LiveKit participant не подменяет проверки браузера, микрофона и autoplay.

| Уровень | Что проверяем |
|---|---|
| Unit | State Machine/guards/terminal states, resolver, tool allowlist, Context Builder, prompt version, timers, reason mapping |
| Integration | Real PG migrations, constraints, CAS, event dedup; concurrent admission, retries/leases; Core unknown outcome/idempotency; Mem0 isolation/delete; history roundtrip |
| SDK / E2E | Реальный text turn без Room, RTC RU/EN, dynamic tools, interrupted speech, join/reconnect/end/crash, resource cleanup |
| Behavioral Evaluation | Естественный диалог, отсутствие допроса и автопохвалы, правильный stage/language, tool choices, отсутствие выдуманной записи/CEFR, roleplay не в памяти, cross-channel freshness; Regular conversation-only и уместные краткие исправления; Tutor объясняет, различает generic help/material disclosure, не объявляет mastery |
| Failure Injection | Crash после external commit до State, после finalization до delivery, stale owner, repeated end, DB outage, memory deletion race |

Behavioral evaluation оценивает поведение модели, а не заменяет детерминированные tests. Mocks подходят для чистых функций и управляемых ошибок, но не подтверждают фактическую работу RTC, SDK, PG/Mem0 или внешнего провайдера. Разработчик должен уметь воспроизвести turn локально без Telegram и найти его state, инструкции, tools и DB records.

**Дополнение v3.0 к существующему Harness:** contract/integration tests для scoped Tutor context, help-before-availability/submit ordering, retry, admission и отсутствия Task effects от чата/звонка; immutable source history и отсутствующие speech facts, граница Task completion reset проверяются совместно с Core. Core отвечает за AS/VA, Topic evidence, content/grade/scoring e2e; Agent evals оценивают поведение, не пересчитывают баллы. SP-04 должен синхронизировать сценарии, не менять общую инфраструктуру.

Model evaluation: приоритет естественности RU/EN, соблюдения инструкций и tool contracts, latency и стоимости. Исторический ориентир бюджета — до $3 за 1M выходных токенов, актуальное требование уточнить. Bilingual STT/TTS и постоянство голосовой identity проверить перед production. Не выбирать модель только по reasoning benchmarks.

### 13.3. Definition of Done

Задача считается реализованной после доказанного выполнения acceptance criteria, прохождения релевантных tests и regressions, документированных config/migrations, диагностируемых ошибок, соблюдения границ и security, review и интеграции. Не считать отчёт агента доказательством: нужны команды и фактические results. Отсутствие credentials или среды для обязательной проверки — BLOCKED/IN REVIEW, не PASS. Отдельные SPIKE gates должны быть закрыты человеком до зависимой реализации. Для сценариев ADR-010 evidence включает машиночитаемый отчёт с результатами, транскрипциями и Trace IDs.

<a id="adr-010"></a>
### 13.4. ADR-010 — Agent Testing & Evaluation Harness

**Статус** — решение утверждено и конкретизировано SP-04 v1.2. Проверка конкретных SDK/CLI/browser инструментов остаётся открытой; редакция документов не является выполнением Spike.

Coding-агент должен самостоятельно запустить изолированный Speaky, провести текстовый и голосовой диалоги синтетического ученика и проверить технические, бизнес- и продуктовые результаты. Интеграционные тесты подтверждают отдельные контракты, а сквозной сценарий показывает, как они работают вместе и что в итоге получает ученик.

**Testing Harness** входит в тестовый код. Он готовит синтетического ученика и данные в изолированной тестовой среде, запускает нужные компоненты, выполняет сценарий через программный клиент и собирает результаты. Для симуляции и взаимодействия переиспользуем существующие средства LiveKit. Код Speaky отвечает за подготовку среды, сценарии, проверки и отчёты. В production-топологии дополнительного процесса нет.

| Режим | Что выполняется и чем подтверждается |
|---|---|
| Быстрые проверки | Unit и integration проверки, программный текстовый диалог и проверки событий. Покрывают, например, выбор workflow, доступные tools, сохранённый результат и повтор запроса. |
| Полные audio / E2E проверки | Программный голосовой клиент подключается через LiveKit, передаёт и принимает реальное аудио. Проверяется путь от join и readiness через STT, диалог и TTS до воспроизведения и завершения. Текстовая симуляция сама по себе этот путь не проверяет. |

**Scenario Catalog** составляется из продуктовых требований. Сценарий связывает исходные данные, действия ученика, ожидаемые результаты и критерии оценки. Примеры для стартового покрытия — реальная запись на пробный урок с повтором операции, голосовое знакомство и смена stage, продолжение в Telegram сразу после урока. Примеры опираются на EF-002–006 и их действующие контракты.

- **Deterministic Assertions** проверяют технические и бизнес-результаты по наблюдаемым данным. В сценарии записи подтверждение проверяется по фактическому Lesson в Core и отсутствию дубликата после повтора. В голосовом сценарии можно проверять readiness, переход workflow и фиксацию завершения.
- **LLM-as-a-Judge** оценивает качества диалога по продуктовой рубрике, например естественность, уместность ответа и соблюдение учебной задачи. Рубрики и оценки периодически сверяются человеком. Результат оценки диалога не заменяет детерминированные проверки.

Машиночитаемый отчёт содержит сценарий и результат запуска, результаты assertions и оценки диалога, транскрипции и Trace IDs для перехода к связанной телеметрии (§13.1). Правила редактирования чувствительных данных действуют и для тестовых отчётов. Harness и Scenario Catalog развиваются параллельно с реализацией соответствующих сценариев.

<a id="adr-010-spike"></a>
#### Технический Spike для ADR-010

На изолированном self-hosted окружении проверить, какие существующие инструменты LiveKit подходят для автономного запуска текстового сценария и сквозного голосового сценария с реальным двусторонним аудио. Evidence переиспользуется по критериям с TEST-SPIKE-001/002 из SP-04; названия проверок не создают обязательные повторные эксперименты. Зафиксировать версии, требования к инфраструктуре, воспроизводимые команды, результаты проверок и связанные Trace IDs. Результат должен показать, что реально проходит на self-hosted стеке и что требует иной конфигурации или отдельного решения. Выбор конкретных инструментов симуляции и подтверждение их совместимости остаются открытыми до Spike. Требования к evidence и human review описаны в §14.2.

---

<a id="open-decisions"></a>
## 14. Open Decisions

### 14.1. Что утверждено, а что пока нельзя считать известным

Архитектурные принципы согласованы. Но возможность конкретного SDK-механизма, совместимость версий, точные API/DDL и параметры восстановления требуют проверки. **ADR (Architecture Decision Record)** фиксирует решение, причины и ограничения; **EF (Execution Flow)** описывает последовательность взаимодействий; **Architecture Spike** — ограниченный воспроизводимый эксперимент, который закрывает техническую гипотезу до зависимой реализации.

Не смешивать архитектурное решение с предположением о текущих возможностях библиотеки. В этой редакции эксперименты не выполнялись, их фактический статус следует брать из Rewrite Backlog и результатов PR.

### 14.2. Пять Architecture Spikes

| ID | Проверяемая гипотеза | Обязательное evidence | При неуспехе |
|---|---|---|---|
| ARCH-SPIKE-001 / S01 | LiveKit Agents как text-only SDK | Только public APIs, без Room/Server/JobContext; реальный OpenRouter, последовательные multi-tool calls, history roundtrip с call/result, dynamic instructions/tools, финальный ответ, изоляция параллельных учеников, чистое закрытие/no task leak | Проверить Pydantic AI для text; custom loop только последним вариантом после согласования |
| ARCH-SPIKE-002 / S02 | Безопасные динамические переходы workflow | Tool event → persisted State → безопасное обновление instructions/tools; следующая генерация использует новую версию; stale tool denied; история и voice session сохранены; нет deadlock/double generation; timer/interruption и error recovery | Найти проверенный public mechanism либо пересмотреть ADR до product implementation |
| ARCH-SPIKE-003 / S03 | Voice lifecycle и recovery | Реальный RTC, readiness, farewell playout/drain, explicit end, network reconnect, worker crash/recovery, отсутствие двух активных Job/audio, persisted timer/history, lease/fencing, finalizer retry, cleanup и ограниченная длительность отказа | Согласовать упрощённую recovery policy; не обещать seamless behavior |
| ARCH-SPIKE-004 / S04 | Mem0 OSS пригоден для Speaky | PG/pgvector schema, service history storage, multiprocess/restart, RU/EN extraction/roleplay, provenance, isolation, duplicate retries, update/delete/non-resurrection, latency | Подтвердить конфигурацию/версию или пересмотреть memory ADR |
| ARCH-SPIKE-005 / S05 | PostgreSQL job queue обеспечивает нужные гарантии | Сравнить готовые библиотеки, same transaction enqueue, concurrent claim, lease/retry, dedup, crash recovery, idempotent side effects, stale completion и worker shutdown | Выбрать проверенную библиотеку или согласовать минимальный PG-механизм; без нового broker по умолчанию |

Каждый spike — минимальный эксперимент, не полноценный продукт. Фиксировать versions, commands, reproducible scripts, sanitized evidence, PASS/FAIL/BLOCKED по каждому критерию, ограничения и рекомендацию. Окончательный выбор на human review; отсутствие ключа не доказывает несовместимость SDK. Детальные протоколы — S01–S05 в Rewrite Backlog. Проверка средств тестирования и их self-hosted совместимости описана отдельно в [Spike ADR-010](#adr-010-spike).

### 14.3. Реестр открытых решений (ID сохранены из v1.0)

| ID | Что нужно определить | До какой реализации |
|---|---|---|
| O-01 | SDK versions и выбор text runtime | Text production, S01 |
| O-02 | Safe boundary, config update/guards, max pending transition grace | Workflow production, S02/R04/V02 |
| O-03 | SDK/transport реализация согласованных §§5.6, 10.3, 10.5, 11.1: hooks, bounded grace/cap, lease/clock bounds, timer checkpoint и Room cleanup; readiness/start/End семантика уже определена | Voice implementation, S03/D04/G03/V04 |
| O-04 | Реальное Mem0 storage/schema/version, extraction/update/delete/dedup, embeddings, multilingual quality | Memory production, S04/M01/M02 |
| O-05 | Queue library, physical migrations, retry/lease/backoff, atomic enqueue | Job production, S05/Q01 |
| O-06 | Git OpenAPI/DTO, точные wire enums/status/error mapping и s2s auth для согласованных операций §12.2; Observations принадлежат Core, этот ownership закрыт | Integration, C01/C02/G04 |
| O-07 | Физические Text Turn/delivery модели, bounded unknown-delivery retry; frozen batch, порядок и final-message guard уже определены | Text reliability, D03/G01 |
| O-08 | Реализация атомарного Agent admission и фактического voice handover; semantic Core fence §11.1 сохраняется | Cross-channel, D05 |
| O-09 | SQL migrations, indexes/checks, retention/deletion across sources/jobs/summaries/traces | Durable data, D01/D02/M01/M03/E03 |
| O-10 | LLM/STT/TTS/voice, embedding/extraction models, budget, token/latency limits | Model rollout, E01; budget before live experiments |
| O-11 | Тексты и конкретные SDK hooks для уже согласованных Trial/Regular stages; не переоткрывать product flow SP-02 §4.4 | Product implementation, B01 |
| O-12 | Реализация Core-facing DTO и обработчиков по SP-02, совместимость final results/analysis/delivery; бизнес-правила learning/billing/schedule берутся из SP-02 | Product integration, C01/G02/G04/B01/B05 |
| O-13 | Telegram splitting, memory batch thresholds/watermarks, recent context ranges | Text/memory features, G01/M02/M04 |
| O-14 | Deployment sizing, secrets и конкретные retention/provider policies; automatic alerts вне текущего scope по R-006.7 | Release, E03 |

SDK/SQL/wire детали уточняются в соответствующих задачах и существующих spikes. Они не требуют повторного продуктового согласования, пока сохраняют принятые инварианты. Новый продуктовый выбор или изменение архитектурной границы согласуется отдельно. Гипотетические сценарии будущей функциональности не создают условия приёмки текущего MVP.

### 14.4. Decision traceability: ADR и EF

Исходные ADR и EF сохраняют идентификаторы и ссылки из Implementation Backlog. ADR-010 дополняет реестр. Номера разделов соответствуют этой редакции.

| Decision | Согласованная область | Основные разделы v3.0 |
|---|---|---|
| ADR-001 | Go Core/Python Agent/TS client/LiveKit, isolated data, observability | 1–2, 9, 12–13 |
| ADR-002 | One Sasha, isolated instances, shared logic, separate execution/state | 3–8 |
| ADR-003 | Unified SDK conditional on spike, fallback text SDK | 2, 4, 14 |
| ADR-004A | Core lifecycle, Python workflow, deterministic resolver | 3, 5 |
| ADR-004B | Definition/state/events, pure state machine, persisted versioned transitions | 5, 9, 11 |
| ADR-005 | Markdown prompts, pure builder, history and data separation | 6 |
| ADR-006 | Shared tools, SDK execution, events, trusted IDs, Core validation | 7, 11 |
| ADR-007 | Five memory categories, Mem0, background extraction/retrieval, deletion | 8–9, 11 |
| ADR-008 | Schemas, initial data tables, consistency, jobs, data stack | 9, 11–12 |
| ADR-009 | Minimal abstractions, applied version, admission, text_turns, three processes, spikes, DoD | 2, 5, 8–9, 11–14 |
| ADR-010 | Автономный Testing Harness, текстовые и audio/E2E проверки, оценка диалогов | [13.4](#adr-010), [Spike](#adr-010-spike) |
| EF-001 | Text Interaction | 10.1 |
| EF-002 | Trial Scheduling | 10.2 |
| EF-003 | Voice Session Initialization | 10.3 |
| EF-004 | Voice Turn & Workflow Transition | 10.4 |
| EF-005 | Session Finalization | 10.5 |
| EF-006 | Cross-channel Continuity | 8.6, 10.6 |

### 14.5. Миграция ссылок из v1.0

Эта таблица сохраняет навигацию по старым ссылкам в задачах. До утверждения редакции задачи в Notion остаются без изменений; после согласования можно обновить их Baseline references, не изменяя scope.

| v1.0 | v3.0 |
|---|---|
| §0 и расширенное предисловие §0A | Введение + §1–3; специализированные определения в §4–14 |
| §1 Product invariants | §1 |
| §2 System architecture | §2 |
| §3 Runtime & Agent Model | §3–4 |
| §4 Workflow & State | §5 |
| §5 Prompt & Context | §6 |
| §6 Tools | §7 |
| §7 Memory | §8 |
| §8 Data Architecture | §9 |
| §9 Consistency, concurrency & delivery | §11 |
| §10 Internal API | §12.2 |
| §11 Execution Flows | §10 (EF IDs неизменны) |
| §12 Code & deployment | §12.1, §12.3 |
| §13 Observability, tests | §13 |
| §14 Architecture Spikes | §14.2 |
| §15 Sequencing | §12.4 |
| §16 Open decisions | §14.3 |
| §17 Traceability and invariants | §14.4–14.6 |
| §18 Provenance | §14.7 |

### 14.6. Architecture guardrails для coding-агентов

Контрольный набор ключевых инвариантов. Детальные механизмы описаны в соответствующих разделах, здесь не вводятся отдельные новые требования.

- Business write только через Core с authorization/idempotency; никаких доверенных IDs из LLM (§2, §7, §11).
- Workflow transition только через Workflow Service + State Machine; запрет генерации/действия с устаревшей конфигурацией (§5).
- Один активный AI-диалог на ученика; stale owner не совершает критические writes и не продолжает речь (§11.1).
- Ответ считается завершённым после durable persistence; retry не дублирует подтверждённый side effect (§9, §11.2–3).
- Recoverable technical close не ставит final conversation jobs; окончательное закрытие и обязательный enqueue атомарны (§10.5, §11.4).
- Нет cross-student leaks, deleted fact resurrection и воображаемых личных фактов из roleplay (§8, §11.5).
- Не объединять историю каналов; использовать ограниченный context с provenance (§6, §8.6).
- Не выдумывать booking, CEFR, roadmap или delivery status (§1, §7, §10).
- Не воспроизводить SDK internals без пересмотра ADR и не изобретать неподтверждённые SDK capabilities (§4, §14.2).
- Не создавать class/table/process/dependency без конкретного сценария использования (§9, §12).

### 14.7. Статус документа и границы редакции

Исторический baseline v2.2 — SP-01 v2.1 с утверждёнными ADR-001–010, EF-001–006 и F01 v1.1. Синхронизированы явно согласованные SP-02/SP-03/SP-04 изменения; CSAR используется как ссылка на выполненный аудит, а не как пятая архитектурная спецификация. ADR и EF сохраняют идентичность. Для редакционных исправлений отдельные ADR не создаются.

| Изменение | Встроено в текущий текст |
|---|---|
| CSAR-001/002 | Media First, current connection epoch, комбинированная готовность, Core start ACK, authoritative timer, lesson-scoped durable End и factual finalization — §§5.6, 10.3, 10.5, 12.2 |
| CSAR-003/004 | Receiver-side execution fence и immutable source history сохранены — §§7.2, 9.4, 10.4, 11.1, 12.2; teaching-action start/P-K boundary superseded в v3.0 |
| CSAR-005/006 | Ownership learning/CEFR и различие initial reference/current level сохранены; прежние обязательный voice next step и consent/refusal flow superseded — §§5.4, 10.4, 10.7, 12.2 |
| CSAR-007 | Resolver использует подтверждённые факты, final delivery привязан к нужному workflow/message — §§5.3, 10.1–10.2, 11.3 |
| CSAR-008/009 | Свободное время Trial, frozen batch, отсутствие Agent Observations write, текущие Trial/Regular stages, общий Harness и observability/access scope — §§5, 7, 10, 12–13 |

Физические SDK/advisory-lock/queue механизмы, точные DTO и численные параметры остаются проверяемой реализацией в существующих задачах. В рамках этой редакции не запускались SDK, migrations, live tests или provider calls; Pending spikes не объявляются PASS. Синхронизация документации подтверждает согласованность описания, а не техническую работоспособность отсутствующей реализации.

Scope ограничен существующими знакомством, Trial, регулярными голосовыми уроками, контекстным UI Tutor и их штатным восстановлением; бизнес-реализация Learning Engine описана в SP-02. Детальное поведение будущих миграций каталога и других ещё не включённых в продукт сценариев не проектируется и не блокирует текущие задачи. Notion и Implementation Backlog этой редакцией не изменяются.


### 14.8. v3.0 effective decision register — Product Specification v6.0

| Область / прежние решения | Действующее решение v3.0 | Раздел |
|---|---|---|
| ADR-001–003, 007–010, F01, CSAR platform | Сервисы, стек, SDK, память, gate, voice readiness, persistence, observability и Harness сохранены; Tutor переиспользует text runtime | §§2–4, 8–9, 11–14 |
| ADR-004A/B, EF-003/004 | Trial сохраняет пять stages; Regular conversation → wrap_up. Нет обязательного voice learning step. Learning Task независима | §§5, 10.3–4 |
| ADR-005/006, CSAR-004/005/006 | Context Core v6.0; remove legacy teaching-action start/result и problem/task consent. Tutor context + scoped help provenance. Не создавать authority для scoring в Agent | §§6–7, 10.7, 12.2 |
| EF-005/006, CSAR source facts | Независимые jobs и immutable history сохранены; Core Topic evidence + отдельная Voice Assessment; original occurred_at, доступный timing, missing unknown | §§8–10 |
| ADR-008/009, EF-001 | Telegram frozen batch и delivery неизменны; UI Tutor uses Text Turn with separate scoped history and same admission | §§3, 5, 9–11 |
| ADR-010 | Дополнить сценарии Tutor, independence и evidence; SP-04 остается владельцем общего Verification Harness | §13 |

**SUPERSEDED:** обязательный Roadmap Practice, voice Teaching Action start/action result/next step, этапы Learning Plan и Stage Score, раздельный Knowledge Score/P-K phase и voice problem/task consent. Не переносить старые API или permissions в реализацию текущего MVP. Не заменять их новыми инструментами управления UI-упражнениями от имени модели.

**SHOULD / implementation decisions, не новые утверждённые ADR:** точные surface/task/exercise fields для существующих Agent conversation/message/text_turn models; scoped Tutor history по Task; режим и prompts Tutor; typed help classification и publication receipt/ordering; доступность надёжных timing/audio refs, clock correlation/source precision. Зафиксировать wire contract и тесты совместно с Core и Frontend; не вводить новый сервис, очередь или обязательную запись аудио. Открытые O-06/09/11/12/13 распространяются на эти контракты.

**Совместимость:** Product Specification v6.0 — продуктовый источник; SP-02 v2.0 §§5, 9–10 — ownership, Learning Engine, LessonResults и UI APIs. SP-03 v2.0 отражает scoped Tutor history/availability, help-before-publication, отсутствие answer-key leakage и независимость voice/UI. SP-04 v1.2 включает сценарии нового Learning Loop и сохраняет проверочную архитектуру. Точные Tutor DTO и техническая проверка остаются открытыми. SP-00 и backlog синхронизируются отдельно. При конфликте со старым baseline применяется действующее решение v6.0, а не исторические формулировки; другие ADR сохраняются.

**Источники редакции:** Speaky_AI_Agent_Service_Architecture_v2.2(4).md (base), Speaky_Personalized_Learning_v6_0.md, SP-02_Speaky_Core_Architecture_v2.0.md. Product v6.0 включает согласованные модели Student Assessment and Scoring и Voice Assessment Rubric. Реализация, миграции, SDK spikes и live tests не проводились; новая редакция документа не утверждает технический PASS.
