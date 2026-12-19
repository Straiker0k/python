# Сервис заказа товаров для розничных сетей (backend)

Бэкенд для сервиса, где менеджер торговой сети закупает товары у нескольких поставщиков.
Написан на Django + DRF, всё общение с клиентом и поставщиком идёт через JSON API.

Как это работает:

- покупатель регистрируется, подтверждает email по ссылке из письма и логинится;
- смотрит каталог (товары разных магазинов лежат в одном каталоге, у одного товара может быть
  несколько предложений — по одному от магазина), добавляет нужное в корзину;
- оформляет заказ с адресом доставки — себе и администратору уходят письма, клиенту
  с подтверждением, админу с накладной;
- смотрит свои заказы, статус заказа меняется в админке, и при каждой смене статуса
  клиенту опять уходит письмо.

Поставщик через API говорит сервису, что пора перечитать прайс (YAML по ссылке),
может включать/выключать приём заказов и забирать список своих заказов.

## Что внутри

- Django 6.1, DRF 3.18, drf-spectacular (Swagger/ReDoc)
- SQLite локально, PostgreSQL в Docker
- Celery + Redis для писем и импорта. Если Redis не настроен, задачи выполняются синхронно
  в том же процессе — так удобно запускать локально, ничего дополнительно поднимать не надо
- PyYAML для импорта прайсов
- python-dotenv — настройки читаются из окружения, локально можно положить в `.env`

## Где что лежит

```
backend/
├── backend/              # settings, celery, корневые urls
├── shop/
│   ├── models.py         # User, Shop, Category, Product, ProductInfo, Parameter,
│   │                     # ProductParameter, Contact, Order, OrderItem
│   ├── views.py          # все API-вьюхи
│   ├── serializers.py
│   ├── urls.py           # маршруты /api/v1/
│   ├── admin.py          # админка: склады, каталог, заказы, импорт
│   ├── forms.py          # форма импорта и смены статуса для админки
│   ├── tasks.py          # send_email, do_import
│   ├── signals.py        # письмо клиенту при смене статуса заказа
│   ├── services/         # импорт, корзина, оформление заказа, тексты писем
│   ├── management/commands/import_products.py
│   ├── templates/admin/shop/   # страница импорта в админке
│   ├── tests.py
│   └── migrations/
├── data/shop1.yaml       # пример прайса («Связной»)
├── docker/entrypoint.sh
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
└── .env.example
```

## Запуск локально

Нужен Python 3.12+, у меня всё проверено на 3.14.

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate          # Linux/macOS: source .venv/bin/activate

pip install -r requirements.txt

python manage.py migrate
python manage.py import_products data/shop1.yaml
python manage.py createsuperuser       # логин — email, не username
python manage.py runserver
```

Если ничего не настраивать, всё заведётся на дефолтах: SQLite (`db.sqlite3`), письма
печатаются в консоль runserver'а, Celery работает в eager-режиме. Для реальной почты,
Postgres и Redis скопируйте `.env.example` в `.env` и раскомментируйте нужное.

Куда зайти после старта:

- http://localhost:8000/api/docs/ — Swagger, можно тыкать запросы прямо оттуда
- http://localhost:8000/api/redoc/ — то же самое в ReDoc
- http://localhost:8000/api/schema/ — OpenAPI-схема
- http://localhost:8000/admin/ — админка

Если хочется с настоящим Celery (например, чтобы письма и импорт уходили в отдельный
процесс), поднимите Redis, пропишите `REDIS_URL=redis://localhost:6379/0` в `.env` и в
отдельном терминале запустите:

```bash
celery -A backend worker -l info
```

## Тесты

```bash
python manage.py test shop
```

Сейчас там 32 теста: импорт и его повторный запуск, регистрация с подтверждением email,
вход, сброс пароля, фильтры каталога, корзина с товарами из двух магазинов, оформление
заказа и письма, API поставщика, админка и смена статуса заказа.

## Docker

Образ собирал, но запускать на этой машине не смог — Docker тут не установлен, так что
если что-то поведёт себя не так, первым делом смотрите лог контейнера.

Сборка:

```bash
cd backend
docker build -t shop-backend:latest .
```

Запуск одного контейнера (SQLite, почта в консоль, задачи синхронно):

```bash
docker run --rm -p 8000:8000 ^
  -e DJANGO_SECRET_KEY=super-secret-key ^
  -e DJANGO_DEBUG=0 ^
  -e DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1 ^
  --name shop-backend ^
  shop-backend:latest
```

(на Linux/macOS `^` замените на `\`).

С Postgres и Redis:

```bash
docker run --rm -p 8000:8000 \
  -e DJANGO_SECRET_KEY=super-secret-key \
  -e DJANGO_DEBUG=0 \
  -e DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1 \
  -e POSTGRES_DB=shop -e POSTGRES_USER=shop -e POSTGRES_PASSWORD=shop \
  -e POSTGRES_HOST=host.docker.internal \
  -e REDIS_URL=redis://host.docker.internal:6379/0 \
  -e CELERY_TASK_ALWAYS_EAGER=0 \
  shop-backend:latest
```

При старте `docker/entrypoint.sh` ждёт базу, делает `migrate` и импортирует `data/shop1.yaml`.

Обычно удобнее поднять всё разом через compose:

```bash
cd backend
docker compose up --build
docker compose exec web python manage.py createsuperuser
```

Поднимутся `db` (Postgres 16), `redis`, `web` (gunicorn на 8000) и `worker` (Celery).
Воркер нужен именно для `send_email` и `do_import`.

## Импорт товаров

Файл выглядит так (полный пример — `data/shop1.yaml`):

```yaml
shop: Связной
categories:
  - id: 224
    name: Смартфоны
goods:
  - id: 4216292
    category: 224
    model: apple/iphone/xs-max
    name: Смартфон Apple iPhone XS Max 512GB (золотистый)
    price: 110000
    price_rrc: 116990
    quantity: 14
    parameters:
      "Диагональ (дюйм)": 6.5
      "Цвет": золотистый
```

Повторный импорт того же файла ничего не дублирует, а просто обновляет цены, остатки и
характеристики. Если в разных магазинах есть товар с одинаковым названием и категорией,
это одна карточка `Product`, а предложения магазинов лежат в `ProductInfo`.

Команды:

```bash
python manage.py import_products                    # пройтись по всем магазинам (их filename/url)
python manage.py import_products data/shop1.yaml    # конкретный файл
python manage.py import_products --shop "Связной" --url https://partner-site.ru/files/price.yaml
python manage.py import_products --shop-id 1 --filename shop1.yaml
```

Откуда ещё можно запустить импорт:

- админка → «Магазины» → «Импортировать товары» (или кнопка в карточке магазина) — ставит задачу `do_import`;
- `POST /api/v1/admin/import/` (для staff);
- `POST /api/v1/partner/update` от поставщика — `do_import` с его url.

## API

Все пути ниже относительно `/api/v1/`. Авторизация — заголовок `Authorization: Token <token>`,
токен отдаёт `/login/`. Сессии тоже работают, это для Swagger и браузерного API.

### Регистрация и вход

| Метод | Путь | Что делает |
|---|---|---|
| POST | `/register/` | регистрация, на почту уходит письмо с подтверждением |
| GET/POST | `/register/confirm/?token=...` | подтверждение email по ссылке из письма |
| POST | `/login/` | вход, возвращает `token` и данные пользователя |
| POST | `/logout/` | выход, токен удаляется |
| GET | `/profile/` | профиль текущего пользователя |
| POST | `/password-reset/` | запрос письма для сброса пароля |
| POST | `/password-reset/confirm/` | новый пароль по токену из письма |

Пока email не подтверждён, `/login/` отвечает 403.

### Каталог, корзина, контакты

| Метод | Путь | Что делает |
|---|---|---|
| GET | `/categories/` | категории, можно отфильтровать `?shop=id` |
| GET | `/shops/` | список магазинов |
| GET | `/products/` | каталог (см. фильтры ниже) |
| GET | `/products/<id>/` | карточка товара: магазины, цены, остатки, характеристики |
| GET/POST/DELETE | `/cart/` | показать / добавить `{product_info_id, quantity}` / очистить |
| PATCH/DELETE | `/cart/<product_info_id>/` | поменять количество `{quantity}` / убрать позицию |
| GET/POST | `/contacts/` | сохранённые контакты: телефон один, адресов до пяти |
| GET/PUT/PATCH/DELETE | `/contacts/<id>/` | один контакт |

Фильтры `/products/`: `shop` (id магазина или через запятую `1,2`), `category`, `search`,
`min_price`, `max_price`, `in_stock=1`, `ordering` (`name`, `-name`, `price`, `-price`),
плюс пагинация `page` и `page_size`.

Корзина живёт в сессии. Доставка считается по числу магазинов в заказе: 500 ₽ за первый
и по 200 ₽ за каждый следующий (`DELIVERY_BASE_COST` и `DELIVERY_EXTRA_SHOP_COST` в настройках).

### Заказы

| Метод | Путь | Что делает |
|---|---|---|
| POST | `/order/confirm/` | оформить заказ из корзины, письма клиенту и админу |
| GET | `/order/thanks/<id>/` | страница «Спасибо за заказ» |
| GET | `/orders/` | история заказов: номер, дата, сумма, статус |
| GET | `/orders/<id>/` | детали заказа |

Тело `/order/confirm/`:

```json
{
  "last_name": "Петров", "first_name": "Пётр", "patronymic": "Петрович",
  "email": "client@example.com", "phone": "+7 999 123-45-67",
  "address": {"city": "Москва", "street": "Тверская", "house": "10",
              "building": "2", "structure": "", "apartment": "15"}
}
```

Вместо `address` можно передать `address_id` уже сохранённого адреса.

### API поставщиков

Пути без слеша на конце — так они описаны в спецификации.

| Метод | Путь | Что делает |
|---|---|---|
| POST | `/partner/update` | `{token, url}` — «перечитай прайс», запускает `do_import` |
| GET | `/partner/state?token=...` | текущий статус: `{"state": "on"}` |
| POST | `/partner/state` | `{token, state: "on"|"off"}` — включить/выключить заказы |
| GET | `/partner/order?token=...` | заказы с товарами поставщика: `{"orders": {"124": "2019-02-25 14:50:15"}}` |
| GET | `/partner/order/<id>/?token=...` | состав заказа — только позиции этого поставщика, `total` — их сумма |

Токен магазина создаётся сам, посмотреть его можно в админке в карточке магазина.

### API для админки (только staff)

| Метод | Путь | Что делает |
|---|---|---|
| GET | `/admin/orders/?status=...` | все заказы, можно отфильтровать по статусу |
| GET | `/admin/orders/<id>/` | детали заказа |
| PATCH | `/admin/orders/<id>/` | `{status}` — сменить статус, клиенту уйдёт письмо |
| POST | `/admin/import/` | `{shop_id, path|url}` — поставить задачу `do_import` |

### Пример прохода по сценарию через curl

```bash
BASE=http://localhost:8000/api/v1

# регистрация
curl -X POST $BASE/register/ -H "Content-Type: application/json" -d '{
  "last_name":"Петров","first_name":"Пётр","patronymic":"Петрович",
  "email":"client@example.com","password":"secret123","password_confirm":"secret123",
  "company":"Сеть","position":"Закупщик"}'

# токен из письма (локально письмо печатается в консоль runserver)
curl "$BASE/register/confirm/?token=<TOKEN_ИЗ_ПИСЬМА>"

# вход, из ответа забираем token
curl -X POST $BASE/login/ -H "Content-Type: application/json" \
  -d '{"email":"client@example.com","password":"secret123"}'

# каталог: iPhone у Связного, по возрастанию цены
curl "$BASE/products/?shop=1&search=iPhone&ordering=price"

# в корзину два товара из разных магазинов
curl -X POST $BASE/cart/ -H "Authorization: Token <TOKEN>" \
  -H "Content-Type: application/json" -d '{"product_info_id":1,"quantity":1}'
curl -X POST $BASE/cart/ -H "Authorization: Token <TOKEN>" \
  -H "Content-Type: application/json" -d '{"product_info_id":5,"quantity":2}'
curl $BASE/cart/ -H "Authorization: Token <TOKEN>"

# оформляем заказ
curl -X POST $BASE/order/confirm/ -H "Authorization: Token <TOKEN>" \
  -H "Content-Type: application/json" -d '{
    "last_name":"Петров","first_name":"Пётр","email":"client@example.com",
    "phone":"+79991234567",
    "address":{"city":"Москва","street":"Тверская","house":"10","apartment":"15"}}'

# смотрим
curl $BASE/order/thanks/1/ -H "Authorization: Token <TOKEN>"
curl $BASE/orders/ -H "Authorization: Token <TOKEN>"
curl $BASE/orders/1/ -H "Authorization: Token <TOKEN>"
```

## Админка

- **Магазины** — реквизиты, статус приёма заказов, токен для API, кнопка «Импортировать товары»
  (запускает задачу `do_import`).
- **Категории, товары, предложения, характеристики** — обычный CRUD. Цену и остаток у
  `ProductInfo` можно менять прямо в списке.
- **Заказы** — список с суммами и фильтром по статусу. Статус меняется в карточке заказа
  или массовыми действиями («Подтверждён», «Собран», «Отправлен», «Доставлен», «Отменён»).
  Как только статус поменялся, `post_save` ставит задачу `send_email`, и клиент получает письмо.
- **Пользователи, контакты** — просто чтобы было под рукой.

## Задачи Celery

- `shop.tasks.send_email(subject, message, recipient_list)` — все письма через неё:
  регистрация, сброс пароля, подтверждение заказа, накладная админу, смена статуса.
  При ошибке SMTP делает до трёх повторов.
- `shop.tasks.do_import(shop_id=None, path=None, url=None)` — импорт YAML: конкретный
  магазин, файл, url или все магазины сразу.

## Настройки через окружение

Всё необязательное, дефолты годятся для локального запуска. Полный список с комментариями —
в `.env.example`.

| Переменная | По умолчанию | Зачем |
|---|---|---|
| `DJANGO_SECRET_KEY` | dev-ключ | секретный ключ Django |
| `DJANGO_DEBUG` | `1` | режим отладки |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1,...` | разрешённые хосты |
| `SITE_URL` | `http://localhost:8000` | адрес для ссылок в письмах |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT` | — | включить PostgreSQL (достаточно задать `POSTGRES_DB`) |
| `EMAIL_BACKEND`, `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_USE_SSL`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `DEFAULT_FROM_EMAIL` | почта в консоль | SMTP для писем |
| `ADMIN_ORDER_EMAIL` | `admin@shop-service.local` | кому уходят накладные, можно несколько через запятую |
| `REDIS_URL` | — | брокер Celery, без него задачи идут синхронно |
| `CELERY_TASK_ALWAYS_EAGER` | авто | принудительно включить синхронный режим |
| `DELIVERY_BASE_COST`, `DELIVERY_EXTRA_SHOP_COST` | `500`, `200` | стоимость доставки |
