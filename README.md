# Iikocloud-manager

Асинхронный клиент для iikocloud API с rate limiting и автоматическим управлением токенами.

## Установка

Требуется Python ≥ 3.12 и [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/UserVanya/Iikocloud-manager.git
cd Iikocloud-manager
uv sync
```

Зависимость `iikocloud-client` подтягивается из git (см. `pyproject.toml`).

## Конфигурация (auth v2)

Скопируйте шаблон и заполните учётные данные:

```bash
cp config.example.yml config.yml
cp .env.example .env
```

Файл `config.yml` (путь задаётся через `IIKOCLOUD_CONFIG` в `.env`):

```yaml
iikocloud:
  api_key: "your_api_key"
  app_id: "your_app_id"
  client_secret: "your_client_secret"
  rate_limits:
    auth:
      max_requests: 1
      time_window_seconds: 5.0
    get_organizations:
      max_requests: 1
      time_window_seconds: 10.0
    # ... остальные методы — см. config.example.yml
```

При переходе с 0.5.0 сохраните существующую секцию `rate_limits`. Новые методы учитываются в общем лимите ключа, когда вы задаёте им лимиты. Для сохранения настроек используйте `config.rate_limits.model_dump_json()` и `MethodRateLimitsSettings.model_validate_json()`. Вызов `dataclasses.asdict()` на объекте `MethodRateLimits` записывает также значения новых методов по умолчанию. При загрузке такого словаря они становятся явными настройками и могут увеличить общий лимит.

Используется только auth v2 (`api_key` + `app_id` + `client_secret`). Legacy `api_login` не поддерживается.

## Быстрый старт

```python
import asyncio

from iikocloud import IikoCloudApiClientManager, get_iikocloud_config


async def main() -> None:
    config = get_iikocloud_config()
    manager = await IikoCloudApiClientManager.from_config(config)
    try:
        orgs = await manager.get_organizations()
        print(len(orgs.organizations))
    finally:
        await IikoCloudApiClientManager.close_all()


asyncio.run(main())
```

Или запустите демо:

```bash
uv run python main.py
```

### Правило `close_all()`

Менеджер — Multitone (один экземпляр на набор credentials). Между циклами `asyncio.run()` или при завершении приложения **обязательно** вызывайте `await IikoCloudApiClientManager.close_all()` — это закрывает HTTP-клиенты, сбрасывает TokenManager и глобальный rate limiter.

### Окна чтения меню (0.3.0)

Меню нового адреса (`get_external_menu_v3_by_id`) читается через окна, а не через ожидающий
лимитер метода: у ключа — общее окно (по умолчанию одно меню в 30 с), у каждой организации
ключа — своё (одно меню в 120 с; несколько меню одной организации делят его окно). Менеджер
**не ждёт** окна: не пора — сразу `MenuTooEarly` с числом секунд (`seconds`) и причиной
(`reason`: `key`, `organization` или `paused`). Ответ iiko «слишком часто» (429) на чтение меню
ставит на паузу чтение меню всего ключа (по умолчанию 5 минут); исключение iiko при этом
пробрасывается как было.

Окна задаются в конфиге (`menu_windows`, см. `config.example.yml`) и правятся на ходу —
`manager.set_menu_limits(per_key_sec=…, per_organization_sec=…, pause_after_429_sec=…)`;
`manager.menu_state()` отдаёт окна и остаток паузы для экрана состояния. Предел метода
`get_external_menu_v3_by_id` в `rate_limits` больше не действует: его заменяет страховка по окну
ключа.

**Смена поведения с 0.2.x:** вызывающий `get_external_menu_v3_by_id` раньше ждал окна до двух
минут, теперь получает `MenuTooEarly` — ловите его и повторяйте через `seconds`.

### Меню вместе с ответом iiko (0.4.0)

Рядом с `get_external_menu_v3_by_id` — `get_external_menu_v3_by_id_with_answer(request)`: то же
чтение меню, но кроме разобранного `MenuV3` отдаётся и тело ответа iiko как есть — например,
чтобы показать сотруднику, что именно прислал iiko. Возвращает `MenuV3Answer`:

- `menu` — меню `MenuV3`, разобранное так же, как в `get_external_menu_v3_by_id`;
- `raw` — тело ответа байт в байт (те же пробелы, порядок полей и кириллица; сжатие передачи
  вроде gzip снимает HTTP-клиент);
- `content_type` — заголовок Content-Type ответа (`None`, если iiko его не прислал).

Один запрос в iiko на попытку: меню разбирается из тех же байт. Окна ключа и организации,
страховка метода по окну ключа, повтор после 401 и пауза после 429 — общие с
`get_external_menu_v3_by_id`: прочитали меню одним методом — другой для той же организации
ответит `MenuTooEarly`. Ошибки iiko (401, 429, 5xx) пробрасываются теми же исключениями SDK.
Если iiko ответил успехом, но тело в `MenuV3` не разбирается, — `MenuAnswerUnreadable`: тело
в `raw`, Content-Type в `content_type`, причина (обычно `ValidationError`) — в `__cause__`.

```python
from iikocloud import MenuAnswerUnreadable, MenuTooEarly

try:
    answer = await manager.get_external_menu_v3_by_id_with_answer(request)
except MenuTooEarly as early:
    ...  # повторить через early.seconds
except MenuAnswerUnreadable as unreadable:
    ...  # показать unreadable.raw — что прислал iiko
else:
    menu, raw = answer.menu, answer.raw
```

### Сотрудники (0.5.0)

Раздел сотрудников собран из трёх частей; все методы — с теми же пределами (свой предел на
метод + общий), повтором после 401 и исключениями SDK, что и прочие разделы. Пределы — в
`rate_limits` (см. `config.example.yml`).

| Что | Метод менеджера | Адрес iiko | Предел |
|---|---|---|---|
| Курьеры организации | `get_couriers`, помощник `list_organization_couriers(org_id)` | `/api/1/employees/couriers` | 1/мин |
| Курьеры с проверкой роли | `get_couriers_by_role` | `/api/1/employees/couriers/by_role` | 1/мин |
| Карточка по id (телефон, cellPhone) | `get_employee_info` | `/api/1/employees/info` | 1/мин |
| Открыть / закрыть личную смену | `open_personal_session`, `close_personal_session` | `/api/1/employees/shift/clockin`, `clockout` | 100/мин |
| Открыта ли смена | `get_personal_session_info`, помощник `is_personal_session_open(emp, org, tg) -> bool` | `/api/1/employees/shift/is_open` | 10/мин |
| Где открыта смена курьера | `get_terminal_groups_of_employee` | `/api/1/employees/shifts/by_courier` | 10/мин |
| Места активных курьеров, история мест | `get_active_courier_locations`, `get_active_courier_locations_by_terminal`, `get_courier_location_history` | `/api/1/employees/couriers/active_location…`, `locations/by_time_offset` | 10/мин |
| Сотрудник по id | `get_employee` | `/api/employees/v1/employee/get` | 10/мин |
| Список сотрудников | `list_employees`, помощник `list_all_employees(filters=…, fields=…)` | `/api/employees/v1/employee/list` | 10/мин |
| Создать, изменить, уволить, вернуть | `create_employee`, `update_employee`, `fire_employees`, `restore_employee` | `/api/employees/v1/employee/*` | 100/мин |
| Должности | `get_employee_position`, `list_employee_positions` | `/api/employees/v1/positions/*` | 10/мин |
| Явки: список | `list_employee_attendances`, помощник `list_all_employee_attendances(org, start, end)` | `/api/employees/v1/attendance/list` | 10/мин |
| Явки: создать, изменить, удалить | `create_employee_attendance`, `update_employee_attendance`, `delete_employee_attendance` | `/api/employees/v1/attendance/*` | 100/мин |
| Типы явок | `list_employee_attendance_types` | `/api/employees/v1/attendance-type/list` | 10/мин |

Что важно знать:

- **Телефон.** В списке сотрудников он есть только если запрошен: без `fields` iiko отдаёт
  лишь `id`, `name`, `code`, `isFired`. `list_all_employees` по умолчанию просит
  `EMPLOYEE_CONTACT_FIELDS` (с `phone`) и обходит все страницы. В карточке
  `get_employee` и в `get_employee_info` телефон приходит всегда (если заполнен в iiko).
- **Явки.** Период — дата и время в ISO 8601 (например `2026-10-13T00:00:00Z`; проверено
  на стенде). iiko создаёт только закрытые явки (`endAt` обязателен); удаление необратимо;
  смена организации в `update_employee_attendance` даёт новую явку с новым id.
- **Смена.** Успешный ответ «открыта ли смена» iiko помечает `error: "NO_ERROR"` —
  `is_personal_session_open` считает его успехом, иное непустое `error` — исключение
  `RuntimeError`.
- **Расписания (графика смен) в облачном API iiko нет** — только явки.

### Номенклатура и отчёты (0.5.0)

- Техкарты v3: `create_…`, `update_…`, `delete_…`, `get_…`, `list_nomenclature_assembly_charts_v3`,
  `resolve_nomenclature_assembly_chart_v3` (вид на дату: `assembled`, `prepared`, `tree`);
  справочники: `list_nomenclature_discount_types`, `get_…`/`list_nomenclature_outer_economic_activity_code(s)`
  (коды ТН ВЭД). Чтение 10/мин, запись 100/мин.
- Отчёты `/api/reporting/v1`: `get_income_plan` (план выручки по дням, 10/мин),
  `list_olap_presets()` (сохранённые пресеты, 10/мин), `get_olap_preset_report` (данные
  пресета за период, 1/мин).

### Смена поведения с 0.4.x (клиент iikocloud 0.3.0, описание iiko 9.8.6.3)

- `list_inventory_incoming_invoices` / `list_inventory_outgoing_invoices` отдают
  `IncomingInvoiceListItem` / `OutgoingInvoiceListItem` (так теперь описан ответ iiko).
- `PayRequest` (оплата приходной накладной): поля `account_id`, `amount`, `payment_date`,
  `cfo_item_id` вместо `account_from`, `account_to`, `date`, `sum`.
- `GetCounteragentsRequest` без `organization_id` (справочник общий для ключа), с отбором
  `is_deleted` и `revision`; у `GetPriceListRequest` обязателен `counteragent_id`.
- Меню V3: `MenuV3OverrideTaxCategory` — поля `UUID | None` вместо строк; у вариантов
  модификатора (`ModifierItem`) все поля, кроме `id`, необязательны — пустое поле берётся из
  `MenuV3.modifiers` с тем же `id`.
- Обязательными стали: `code` у создания/изменения группы и продукта номенклатуры, `name` у
  `EmployeeCreateRequest`, `dateTo` у сохранения техкарт v1/v2, `number` у
  `IncomingInventoryUpdateRequest`.

## Тесты

```bash
# Unit-тесты (без сети)
uv run pytest -m unit -v

# Интеграционные (нужен config.test.yml и IIKOCLOUD_TEST_CONFIG)
uv run pytest -m integration -v

# Только чтение с ключом секции read
uv run pytest -m "integration and not write and not danger_write and not test_server" -v
```

## Линт и типы

Ruff и mypy входят в dev-зависимости (`uv sync` ставит их автоматически).

```bash
uv run ruff check .
uv run mypy iikocloud tests
```

- Ruff: `line-length = 92`, правила `E, F, I, UP, B, SIM` (`pyproject.toml`).
- mypy: `strict = true` для пакета `iikocloud`, плагин `pydantic.mypy`
  (иначе mypy требует camelCase-алиасы SDK в конструкторах моделей).
  Для `tests.*` strict ослаблен: без обязательных аннотаций вложенных
  helper'ов и с отключёнными `method-assign` / `union-attr` /
  `func-returns-value` — эти правила конфликтуют с идиоматикой моков
  (подмена методов менеджера, `await_args.args`, side_effect-заглушки).

Все интеграционные тесты помечены `slow` (каждый ходит в реальный API), поэтому `-m "integration and not slow"` не выберет ничего.

Для интеграционных тестов скопируйте `config.test.example.yml` → `config.test.yml` и задайте секции `read` / `write` с полными v2-тройками credentials. Без файла или env тесты пропускаются через `pytest.skip`.

Секция `read` задаёт рабочую организацию для чтения справочников, документов и других данных. Ей соответствует закрытый профиль SDK с `allow_write = false`. Все проверки заказов, включая поиск, чтение и отмену, используют секцию `write` демостенда и профиль SDK `write-server`. На демо также выполняются все проверки записи. Идентификаторы для каждого сценария берутся из той же организации, в которую отправляется запрос.

Из корня SDK команда `uv run --frozen --offline python -B -m tools.check_production_reads --suite documents` ищет на рабочем сервере складские и финансовые документы за 30 дней и сверяет номер каждой открытой карточки. Для прикладного чтения укажите `--suite applications --with-manager`. Для проверки десяти справочников, графиков и складских операций укажите `--suite catalogs --with-manager`. Публичные методы менеджера получают копии ответов через тестовый транспорт в памяти. Для поиска заказов на демо доступны `--suite orders` и `--suite deliveries`. Команды показывают профиль и шаги до запуска при добавлении `--plan`. Результаты чтения сохраняются в `build/method-verification/production-read/` каталога SDK.

План проверки самовывоза на демо можно посмотреть из SDK командой `uv run --frozen --offline python -B -m tools.check_demo_workflows --workflow pickup --plan`. Для стоп-листа укажите `--workflow stop-list`. Реальный запуск требует явных флагов `--allow-live-write --allow-audit-residue`. В кассе останется история тестового действия.

Готовность касс к этим двум сценариям проверяет `uv run --frozen --offline python -B -m tools.check_production_reads --suite terminals` из каталога SDK. Команда использует демопрофиль и выполняет только чтение. В сводке видно, какие группы вошли в список, для каких iiko вернул статус доступности и стоп-лист. Пустой ответ по группе оставляет её состояние неизвестным.

**Write-секция / customer lifecycle:** credentials для `write` должны иметь доступ к Loyalty/CRM на организации стенда — иначе lifecycle-тесты (create/get/delete/restore) будут `pytest.skip` с пометкой о недоступности CRM.

Для заказа и стоп-листа укажите в закрытой секции `write` поля `organization_id`, `terminal_group_id`, `menu_id` и `product_id`. Можно использовать переменные выделенного профиля SDK `IIKO_WRITE_ORGANIZATION_ID`, `IIKO_WRITE_TERMINAL_GROUP_ID`, `IIKO_WRITE_EXTERNAL_MENU_ID`, `IIKO_WRITE_PRODUCT_ID` или явно передать путь к его файлу окружения через `IIKOCLOUD_WRITE_ENV_FILE`. При запуске тестов значения из окружения сверяются с полями выделенного демостенда в `config.test.yml`. Дополнительный файл, выбранный через `IIKOCLOUD_TEST_CONFIG`, должен указывать на ту же учётную запись и демоорганизацию. Стендовые тесты проверяют доступность меню ключу и цену выделенного товара в организации для видимого размера по умолчанию.

### Новые методы SDK

Менеджер 0.6.0 устанавливает SDK 0.4.0 и добавляет 75 методов для графиков сотрудников, складских документов, закупок, цен и справочников. Имена методов совпадают с SDK. Передайте типизированный запрос как `request`. Для операций с заголовком `Timeout` доступен именованный аргумент `timeout` в секундах. Лимит каждого метода задаётся в `rate_limits` по его имени. До настройки менеджер допускает один запрос в секунду на метод и применяет общий лимит ключа. Менеджер использует действующий токен и прежние правила повторов и обработки ошибок. Адреса запросов и классы SDK перечислены в [сгенерированных обёртках](iikocloud/mixins/_generated.py).

### Переход со снятого запроса номенклатуры

Старая форма `get_nomenclature(NomenclatureRequest(...))` по-прежнему передаёт запрос на `POST /api/1/nomenclature`. SDK выдаёт `DeprecationWarning`, а менеджер передаёт исходное исключение iiko, в том числе HTTP 410. Для чтения опубликованных товаров вызовите `get_external_menus()`, выберите ID меню, затем передайте его и список организаций в `get_external_menu_by_id(MenuRequest(...))`. Развёрнутый ответ находится в `ExternalMenuResponse.actual_instance`. В зависимости от версии формата категории хранятся в `item_categories` или `item_groups`, цены — в размерах товара с привязкой к организации. Этот путь проверен на выделенном стенде. Адрес `/api/2/menu/by_id` также помечен iiko устаревшим.

Для `POST /api/menu/v3/by_id` используйте `get_external_menu_v3_by_id(MenuRequestV3(...))`: запрос принимает одну организацию и возвращает модель `MenuV3`. Метод `get_external_menu_v3_by_id_with_answer` сохраняет также исходные байты ответа. Оба метода делят окна чтения меню. Публикация меню определяет видимые группы, товары, размеры и цены. Через эти запросы нельзя воспроизвести полное дерево номенклатуры и синхронизацию по прежним `start_revision` и `revision`.
