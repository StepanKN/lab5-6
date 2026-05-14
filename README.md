# Лабораторные работы №5 и №6

## Структура

```
lab5-6/
├── .github/
│   └── workflows/
│       └── ci.yml          # GitHub Actions CI/CD
├── backend/
│   ├── main.py             # FastAPI + WebSocket
│   ├── requirements.txt
│   └── Dockerfile
├── frontend/
│   ├── index.html          # HTML/JS + WebSocket client
│   ├── nginx.conf
│   └── Dockerfile
└── README.md
```

## Лаба 5 — WebSocket

При любом изменении задачи (create/update/delete) backend рассылает всем подключённым клиентам WebSocket-событие. Фронтенд обновляет таблицу без перезагрузки страницы.

События: `task_created`, `task_updated`, `task_deleted`

Как демонстрировать: открыть http://localhost:3000 в двух окнах браузера. В одном добавить/изменить/удалить задачу — в другом обновится автоматически.

## Запуск (без docker compose)

```bash
docker network create lab5-net

docker build -t todo-backend ./backend
docker build -t todo-frontend ./frontend

docker run -d --name todo-backend --network lab5-net -p 8000:8000 \
  -e SMTP_USER=ВАШ_USER -e SMTP_PASS=ВАШ_PASS todo-backend

docker run -d --name todo-frontend --network lab5-net -p 3000:80 todo-frontend
```

Открыть: http://localhost:3000

## Лаба 6 — GitHub Actions

### Настройка

1. Создать репозиторий на GitHub
2. Положить файлы lab5-6 в корень репозитория
3. Зайти в Settings → Secrets and variables → Actions
4. Добавить два секрета:
   - `DOCKERHUB_USERNAME` — твой username на Docker Hub
   - `DOCKERHUB_TOKEN` — Access Token из Docker Hub (Account Settings → Security → New Access Token)

### Что делает CI/CD

1. Собирает Docker-образы backend и frontend
2. Поднимает контейнеры
3. Проверяет работоспособность через curl
4. Останавливает и удаляет контейнеры
5. Пушит образы на Docker Hub (только при push в main)

Запускается автоматически при каждом push в ветку main.
