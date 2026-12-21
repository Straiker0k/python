Сервис заказа товаров для розничных сетей, backend на Django.

Что умеет сервис

Покупатель регистрируется, подтверждает email по ссылке из письма и логинится. Дальше смотрит каталог, где товары разных магазинов лежат вместе, у одного товара может быть несколько предложений от разных поставщиков. Добавляет товары в корзину, оформляет заказ с адресом доставки. После оформления клиенту уходит письмо с подтверждением, администратору уходит накладная. Клиент видит историю заказов и статус каждого заказа.

Поставщик через API сообщает сервису новый адрес прайса в YAML, включает и выключает приём заказов, получает свои заказы и их состав.

Статус заказа меняется в админке, при смене статуса клиенту автоматически уходит письмо.

Стек

Django 6.1 и Django REST Framework
drf-spectacular для Swagger и ReDoc
SQLite локально, PostgreSQL в Docker
Celery и Redis для писем и импорта, без Redis задачи выполняются сразу
PyYAML для импорта прайсов

Структура

backend это настройки проекта, celery и корневые urls
shop это приложение: models, views, serializers, urls, admin, forms, tasks, signals, services, management команда импорта, templates и tests
data это пример прайса shop1.yaml
Dockerfile, docker-compose.yml и папка docker с entrypoint скриптом
requirements.txt и .env.example

Этап 8. Docker файл для приложения

Для сборки приложения написан Dockerfile в папке backend. Образ собирается на python 3.14 slim. В образ ставятся зависимости из requirements.txt, копируется код проекта и каталог data с прайсом магазина.

При старте контейнер запускает docker entrypoint.sh. Скрипт ждёт, пока поднимется PostgreSQL, потом применяет миграции и импортирует товары из data/shop1.yaml. После этого стартует gunicorn на порту 8000.

Для полного стека есть docker-compose.yml. В нём четыре сервиса: db с PostgreSQL 16, redis, web с gunicorn и worker с Celery. Воркер нужен для задач send_email и do_import, через него уходят письма и выполняется импорт прайсов. Письма при локальном запуске compose печатаются в лог контейнера, для настоящей почты нужно задать SMTP настройки в .env.

Сборка образа

```
cd backend
docker build -t shop-backend:latest .
```

Запуск контейнера на SQLite, почта в консоль, задачи без Redis

```
docker run --rm -p 8000:8000 -e DJANGO_SECRET_KEY=super-secret-key -e DJANGO_DEBUG=0 -e DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1 --name shop-backend shop-backend:latest
```

Запуск контейнера с PostgreSQL и Redis

```
docker run --rm -p 8000:8000 -e DJANGO_SECRET_KEY=super-secret-key -e DJANGO_DEBUG=0 -e DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1 -e POSTGRES_DB=shop -e POSTGRES_USER=shop -e POSTGRES_PASSWORD=shop -e POSTGRES_HOST=host.docker.internal -e REDIS_URL=redis://host.docker.internal:6379/0 -e CELERY_TASK_ALWAYS_EAGER=0 shop-backend:latest
```

Запуск всего стека через compose

```
cd backend
docker compose up --build
docker compose exec web python manage.py createsuperuser
```

После запуска сервис доступен на localhost:8000, админка на localhost:8000/admin, Swagger на localhost:8000/api/docs.

Важно: на моей машине Docker не установлен, поэтому образ и compose я не запускал. Dockerfile и compose написаны, но не проверены в работе. Если контейнер не поднимется, первым делом смотрите его лог.

Локальный запуск без Docker

Нужен Python 3.12 или новее, я проверял на 3.14.

```
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py import_products data/shop1.yaml
python manage.py createsuperuser
python manage.py runserver
```

Логин у суперпользователя это email, не username. Если ничего не настраивать, проект работает на SQLite, письма печатаются в консоль, Celery выполняет задачи сразу. Чтобы включить почту, PostgreSQL или Redis, скопируйте .env.example в .env и поменяйте нужное.

Тесты

```
python manage.py test shop
```

Сейчас 32 теста: импорт и повторный импорт, регистрация с подтверждением email, вход, сброс пароля, фильтры каталога, корзина с товарами из двух магазинов, оформление заказа и письма, API поставщика, админка и смена статуса заказа.

Импорт товаров

Файл YAML выглядит так

```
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

Повторный импорт не создаёт дублей, цены, остатки и характеристики просто обновляются. Товар с одинаковым названием и категорией из разных магазинов это одна карточка Product, предложения магазинов лежат в ProductInfo.

Команды импорта

```
python manage.py import_products
python manage.py import_products data/shop1.yaml
python manage.py import_products --shop "Связной" --url https://partner-site.ru/files/price.yaml
python manage.py import_products --shop-id 1 --filename shop1.yaml
```

Ещё импорт запускается из админки кнопкой Импортировать товары у магазина, через POST api/v1/admin/import для staff и через POST api/v1/partner/update от поставщика.

API

Все пути ниже от api/v1. Авторизация через заголовок Authorization: Token и токен из login. Сессии тоже работают, это для Swagger.

Регистрация и вход

POST register, регистрация, письмо с подтверждением приходит на почту
GET register/confirm?token=..., подтверждение email по ссылке из письма
POST login, вход, возвращает токен и данные пользователя
POST logout, выход и удаление токена
GET profile, профиль текущего пользователя
POST password-reset, запрос письма для сброса пароля
POST password-reset/confirm, новый пароль по токену из письма

Пока email не подтверждён, login отвечает 403.

Каталог, корзина, контакты

GET categories, категории, можно с параметром shop
GET shops, список магазинов
GET products, каталог
GET products/id, карточка товара с магазинами, ценами, остатками и характеристиками
GET POST DELETE cart, показать корзину, добавить товар, очистить корзину
PATCH DELETE cart/product_info_id, поменять количество или убрать позицию
GET POST contacts, сохранённые контакты, телефон один, адресов до пяти
GET PUT PATCH DELETE contacts/id, один контакт

Фильтры products: shop (id магазина или несколько через запятую), category, search, min_price, max_price, in_stock=1, ordering (name, -name, price, -price), пагинация page и page_size.

Корзина хранится в сессии. Доставка зависит от числа магазинов в заказе: 500 за первый и по 200 за каждый следующий, суммы задаются в настройках.

Заказы

POST order/confirm, оформить заказ из корзины, письма клиенту и админу
GET order/thanks/id, страница Спасибо за заказ
GET orders, история заказов
GET orders/id, детали заказа

Тело запроса order/confirm

last_name, first_name, patronymic, email, phone и address с полями city, street, house, building, structure, apartment. Вместо address можно передать address_id сохранённого адреса.

API поставщиков, пути без слеша на конце как в спецификации

POST partner/update, тело token и url, сигнал перечитать прайс, запускает do_import
GET partner/state?token=..., текущий статус, например state on
POST partner/state, тело token и state on или off, включает или выключает приём заказов
GET partner/order?token=..., заказы с товарами поставщика
GET partner/order/id/?token=..., состав заказа, только позиции этого поставщика, total это их сумма

Токен магазина создаётся сам, его видно в админке в карточке магазина.

API для админки, только staff

GET admin/orders, все заказы, можно с фильтром status
GET admin/orders/id, детали заказа
PATCH admin/orders/id, тело status, смена статуса, клиенту уходит письмо
POST admin/import, тело shop_id и path или url, ставит задачу do_import

Пример сценария в консоли

```
BASE=http://localhost:8000/api/v1

curl -X POST $BASE/register/ -H "Content-Type: application/json" -d '{"last_name":"Петров","first_name":"Пётр","email":"client@example.com","password":"secret123","password_confirm":"secret123","company":"Сеть","position":"Закупщик"}'

curl "$BASE/register/confirm/?token=ТОКЕН_ИЗ_ПИСЬМА"

curl -X POST $BASE/login/ -H "Content-Type: application/json" -d '{"email":"client@example.com","password":"secret123"}'

curl "$BASE/products/?shop=1&search=iPhone&ordering=price"

curl -X POST $BASE/cart/ -H "Authorization: Token ТОКЕН" -H "Content-Type: application/json" -d '{"product_info_id":1,"quantity":1}'

curl -X POST $BASE/order/confirm/ -H "Authorization: Token ТОКЕН" -H "Content-Type: application/json" -d '{"last_name":"Петров","first_name":"Пётр","email":"client@example.com","phone":"+79991234567","address":{"city":"Москва","street":"Тверская","house":"10","apartment":"15"}}'

curl $BASE/orders/ -H "Authorization: Token ТОКЕН"
```

Админка

В разделе Магазины хранятся реквизиты, статус приёма заказов, токен для API и кнопка Импортировать товары, она ставит задачу do_import. Категории, товары, предложения и характеристики это обычный CRUD, цену и остаток у ProductInfo можно менять прямо в списке. В разделе Заказы статус меняется в карточке или массовыми действиями, после смены статуса клиенту уходит письмо. Пользователи и контакты тоже доступны.

Задачи Celery

send_email отправляет все письма: регистрацию, сброс пароля, подтверждение заказа, накладную админу, смену статуса. При ошибке SMTP делает до трёх повторов.
do_import импортирует YAML: конкретный магазин, файл, url или все магазины сразу.

Настройки через окружение

Все переменные необязательные, дефолты годятся для локального запуска, полный список с комментариями в .env.example.

DJANGO_SECRET_KEY секретный ключ Django
DJANGO_DEBUG режим отладки
DJANGO_ALLOWED_HOSTS разрешённые хосты
SITE_URL адрес для ссылок в письмах
POSTGRES_DB, POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_HOST, POSTGRES_PORT включает PostgreSQL, достаточно задать POSTGRES_DB
EMAIL_BACKEND, EMAIL_HOST, EMAIL_PORT, EMAIL_USE_SSL, EMAIL_HOST_USER, EMAIL_HOST_PASSWORD, DEFAULT_FROM_EMAIL настройки SMTP
ADMIN_ORDER_EMAIL кому уходят накладные, можно несколько через запятую
REDIS_URL брокер Celery, без него задачи идут синхронно
CELERY_TASK_ALWAYS_EAGER принудительно включает синхронный режим
DELIVERY_BASE_COST и DELIVERY_EXTRA_SHOP_COST стоимость доставки
