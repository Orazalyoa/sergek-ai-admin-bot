# 🤖 Sergek AI — AI-администратор для бизнеса в Telegram

[![CI](https://github.com/Orazalyoa/sergek-ai-admin-bot/actions/workflows/ci.yml/badge.svg)](https://github.com/Orazalyoa/sergek-ai-admin-bot/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.12-blue)
![aiogram](https://img.shields.io/badge/aiogram-3.x-2CA5E0)
![mypy](https://img.shields.io/badge/mypy-strict-success)
![ruff](https://img.shields.io/badge/lint-ruff-orange)
![License](https://img.shields.io/badge/license-MIT-green)

Telegram-бот, который работает как администратор агентства **[Sergek AI](https://sergek-ai.netlify.app/)** 24/7. Он отвечает клиентам на вопросы об услугах и ценах, записывает на бесплатный разбор задачи и передаёт сложные вопросы живому менеджеру.

Бот полностью работает **без платной нейросети** (меню, запись, FAQ). Когда вы добавите API-ключ, он сам переключится в режим AI-агента: начнёт понимать свободный текст и вызывать функции записи.

## ✨ Возможности

| Клиенту | Администратору |
|---|---|
| 💼 Услуги и цены из базы знаний | 🆕 Уведомления о новых записях и отменах |
| 📅 Пошаговая запись на созвон со свободными слотами | 🙋 Передача диалога: менеджер отвечает реплаем, клиент получает ответ |
| 🗓 Просмотр и отмена своих записей | 📋 Записи на 7 дней, 📊 статистика, расход токенов |
| 👤 Связь с живым менеджером | 📣 Рассылка с предпросмотром и соблюдением лимитов Telegram |
| 🧠 AI-диалог (Claude / OpenAI / любой OpenAI-совместимый API) | |
| 🗑 `/delete_me`: удаление всех своих данных | |

## 🏗 Архитектура

```mermaid
flowchart LR
    U[Клиент в Telegram] --> MW[Middleware<br/>rate limit · очередь на пользователя<br/>только личные чаты]
    MW --> R{Роутеры}
    R --> M[Меню и FAQ]
    R --> F[Анкета записи FSM]
    R --> H[Передача менеджеру]
    R --> A[Админ-панель<br/>ADMIN_IDS]
    R --> C[Свободный текст]
    C -->|LLM подключён| L[LLM-провайдер<br/>Claude / OpenAI]
    C -->|без LLM| K[FAQ по ключевым словам]
    L -->|белый список функций| T[Tools<br/>слоты · запись · отмена · менеджер]
    F --> S[BookingService]
    T --> S
    S --> DB[(SQLite<br/>уникальный индекс слота)]
    S --> N[Уведомления админам]
```

**Ключевая идея:** вся логика записи (проверка слотов, лимиты, валидация телефона, права на отмену) живёт в `BookingService`. Её используют и кнопочная анкета, и нейросеть, так что модель не может обойти правила.

## 🚀 Быстрый старт

1. Создайте бота у [@BotFather](https://t.me/BotFather) и узнайте свой ID у [@userinfobot](https://t.me/userinfobot).
2. Склонируйте репозиторий и настройте окружение:

```bash
cp .env.example .env        # впишите BOT_TOKEN и ADMIN_IDS
```

**Через Docker (рекомендуется):**
```bash
docker compose up -d --build
```

**Локально:**
```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[anthropic,openai]"
python -m admin_bot
```

Бот работает через long polling, открытый порт и домен не нужны.

## 🧠 Подключение нейросети

| Провайдер | `.env` |
|---|---|
| Без нейросети (по умолчанию) | `LLM_PROVIDER=none` |
| Claude | `LLM_PROVIDER=anthropic`, `ANTHROPIC_API_KEY=...` |
| OpenAI | `LLM_PROVIDER=openai`, `OPENAI_API_KEY=...` |
| Groq / OpenRouter / Gemini и др. (есть бесплатные лимиты) | `LLM_PROVIDER=openai`, `OPENAI_BASE_URL=...`, `OPENAI_API_KEY=...`, `LLM_MODEL=...` |

Чтобы расходы не вышли из-под контроля, есть дневной лимит токенов (`LLM_DAILY_TOKEN_BUDGET`). Когда он исчерпан, бот сам переходит в режим без нейросети.

## 📝 База знаний

Услуги, цены, FAQ, сферы клиентов и график созвонов хранятся в [`business.yaml`](business.yaml). Файл можно править без изменения кода: он проверяется при старте, и ошибка в нём не даст запустить бота с некорректными данными.

## 🔒 Безопасность

| Угроза | Защита |
|---|---|
| Утечка ключей в git | `.env` в `.gitignore`, gitleaks в CI и pre-commit, `SecretStr` в конфиге, токены маскируются в логах |
| Prompt injection | LLM вызывает только функции из белого списка. `user_id` подставляется из Telegram, а не из ответа модели, поэтому чужие записи недоступны. Аргументы проверяются через pydantic |
| HTML-инъекции | Пользовательский ввод экранируется, ответы LLM отправляются как обычный текст |
| Персональные данные | Согласие перед записью, `/delete_me` удаляет всё каскадно, телефоны маскируются в логах |
| Спам и перерасход | Rate limit на пользователя, лимит длины сообщения, дневной бюджет токенов, обрезка истории |
| Двойная запись и гонки | Частичный уникальный индекс в БД, последовательная обработка сообщений одного пользователя |
| Доступ в админку | Фильтр `ADMIN_IDS` на весь админ-роутер |
| Компрометация контейнера | Non-root пользователь, `read_only`, `cap_drop: ALL`, `no-new-privileges` |
| Уязвимые зависимости | `pip-audit` в CI, Dependabot |

Подробнее в [SECURITY.md](SECURITY.md).

## 🧪 Качество

```bash
pip install -e ".[dev,anthropic,openai]"
ruff check src tests && mypy src && pytest -q
```

Есть unit-тесты (слоты, часовые пояса, запись, гонки, изоляция пользователей в tools) и **сквозные тесты**, которые прогоняют реальные апдейты Telegram через весь диспетчер с фейковым API.

## 📁 Структура

```
src/admin_bot/
├── __main__.py        # запуск, DI, обработчик ошибок
├── config.py          # настройки (.env) с валидацией
├── business.py        # модель базы знаний
├── db/                # ORM-модели, сессии SQLite
├── services/          # слоты, запись, пользователи, тексты и промпт
├── llm/               # провайдеры Claude/OpenAI, белый список tools
└── bot/               # клавиатуры, middleware, хендлеры
```

## 📄 Лицензия

[MIT](LICENSE) © Sergek AI
