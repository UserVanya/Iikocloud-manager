"""Фасад iikocloud API: Multitone + rate-limited execute_with_retry."""

import asyncio
import logging
from typing import Any

from iikocloud_client import (
    AddressesApi,
    ApiClient,
    AuthorizationApi,
    BanquetsReservesApi,
    Configuration,
    CustomerCategoriesApi,
    CustomersApi,
    DeliveriesCreateAndUpdateApi,
    DeliveriesRetrieveApi,
    DeliveryRestrictionsApi,
    DictionariesApi,
    DiscountsAndPromotionsApi,
    DraftsApi,
    EmployeesApi,
    EmployeesAttendanceApi,
    EmployeesEmployeesApi,
    EmployeesPositionsApi,
    # Invoice Processing
    FinanceAccountTransactionsApi,
    FinanceDocumentTransactionsApi,
    FinanceIncomingServiceApi,
    FinanceOutgoingServiceApi,
    InventoryCounteragentsApi,
    InventoryDisassembleDocumentApi,
    InventoryIncomingInvoicesApi,
    InventoryIncomingReturnedInvoiceApi,
    InventoryInternalTransferApi,
    InventoryOutgoingInvoicesApi,
    InventoryProductionDocumentApi,
    InventoryReturnedInvoiceApi,
    InventorySalesDocumentApi,
    InventoryTransformationDocumentApi,
    InventoryWriteoffDocumentApi,
    MarketingSourcesApi,
    MenuApi,
    MessagesApi,
    NomenclatureAssemblyChartApi,
    NomenclatureDirectoriesApi,
    NomenclatureNomenclatureProductApi,
    NotificationsApi,
    OperationsApi,
    OrdersApi,
    OrganizationsApi,
    ReportApi,
    ReportingIncomePlanApi,
    ReportingOlapApi,
    TerminalGroupsApi,
    WebhooksApi,
)

from iikocloud.config_reader import IikoCloudConfig, MenuWindowsSettings
from iikocloud.menu_windows import MenuWindows
from iikocloud.mixins._base import (
    ApiCredentials,
    ApiMethod,
    MethodRateLimits,
    _ManagerBase,
    default_method_limits,
)
from iikocloud.mixins._generated import GeneratedMethodsMixin
from iikocloud.mixins.addresses.helpers import AddressesHelpersMixin
from iikocloud.mixins.banquets.helpers import BanquetsHelpersMixin
from iikocloud.mixins.customer_categories.helpers import CustomerCategoriesHelpersMixin
from iikocloud.mixins.customers.helpers import CustomersHelpersMixin
from iikocloud.mixins.deliveries.helpers import DeliveriesHelpersMixin
from iikocloud.mixins.deliveries_retrieve.helpers import DeliveriesRetrieveHelpersMixin
from iikocloud.mixins.delivery_restrictions.helpers import (
    DeliveryRestrictionsHelpersMixin,
)
from iikocloud.mixins.dictionaries.helpers import DictionariesHelpersMixin
from iikocloud.mixins.discounts.helpers import DiscountsHelpersMixin
from iikocloud.mixins.drafts.helpers import DraftsHelpersMixin
from iikocloud.mixins.employees.helpers import EmployeesHelpersMixin
from iikocloud.mixins.invoice_processing import (
    # Invoice Processing: единая точка входа блока — helpers-миксин,
    # наследующий все 16 core-миксинов домена.
    InvoiceProcessingHelpersMixin,
)
from iikocloud.mixins.marketing_sources.helpers import MarketingSourcesHelpersMixin
from iikocloud.mixins.menu.helpers import MenuHelpersMixin
from iikocloud.mixins.messages.helpers import MessagesHelpersMixin
from iikocloud.mixins.nomenclature.helpers import NomenclatureHelpersMixin
from iikocloud.mixins.notifications.helpers import NotificationsHelpersMixin
from iikocloud.mixins.operations.helpers import OperationsHelpersMixin
from iikocloud.mixins.orders.helpers import OrdersHelpersMixin
from iikocloud.mixins.organizations.helpers import OrganizationsHelpersMixin
from iikocloud.mixins.report.helpers import ReportHelpersMixin
from iikocloud.mixins.reporting.helpers import ReportingHelpersMixin
from iikocloud.mixins.terminal_groups.helpers import TerminalGroupsHelpersMixin
from iikocloud.mixins.webhooks.helpers import WebhooksHelpersMixin
from iikocloud.rate_limiter import (
    GlobalRateLimiter,
    RateLimitConfig,
    TokenBucketRateLimiter,
)
from iikocloud.token_manager import TokenManager

logger = logging.getLogger(__name__)

# Re-export for callers that import credentials / enums from this module.
__all__ = [
    "ApiCredentials",
    "ApiMethod",
    "IikoCloudApiClientManager",
    "MethodRateLimits",
]




class IikoCloudApiClientManager(
    GeneratedMethodsMixin,
    DeliveriesHelpersMixin,
    DeliveriesRetrieveHelpersMixin,
    DeliveryRestrictionsHelpersMixin,
    DraftsHelpersMixin,
    CustomersHelpersMixin,
    CustomerCategoriesHelpersMixin,
    DictionariesHelpersMixin,
    MenuHelpersMixin,
    OrganizationsHelpersMixin,
    TerminalGroupsHelpersMixin,
    AddressesHelpersMixin,
    DiscountsHelpersMixin,
    MarketingSourcesHelpersMixin,
    EmployeesHelpersMixin,
    MessagesHelpersMixin,
    NotificationsHelpersMixin,
    OperationsHelpersMixin,
    ReportHelpersMixin,
    ReportingHelpersMixin,
    NomenclatureHelpersMixin,
    WebhooksHelpersMixin,
    BanquetsHelpersMixin,
    OrdersHelpersMixin,
    InvoiceProcessingHelpersMixin,
    _ManagerBase,
):
    """Multitone-фасад для работы с iikocloud API.

    Содержит: ApiClient, TokenManager, глобальный лимитер, лимитеры по методам.
    Domain-методы — через mixins: organizations, customers, customer_categories,
    terminal_groups, menu, dictionaries, deliveries, deliveries_retrieve,
    delivery_restrictions, drafts, addresses, discounts, marketing_sources,
    employees (курьеры, смены, справочник сотрудников и должностей, явки), messages,
    notifications, operations, report, reporting (план выручки, OLAP-пресеты),
    nomenclature (техкарты v3, типы скидок, коды ТН ВЭД), webhooks, banquets,
    orders, invoice_processing (все 16 сущностей домена через
    InvoiceProcessingHelpersMixin).

    Конкурентность:
        Экземпляр безопасен для параллельных вызовов из нескольких задач
        ОДНОГО event loop. Между разными asyncio.run / новым loop —
        обязательно close_all().
    """

    _instances: dict[str, "IikoCloudApiClientManager"] = {}
    _lock: asyncio.Lock | None = None

    def __init__(
        self,
        credentials: ApiCredentials,
        global_limiter: GlobalRateLimiter,
        method_limits: MethodRateLimits,
        menu_windows: MenuWindowsSettings | None = None,
    ) -> None:
        """Инициализация менеджера (внутренний метод).

        Используйте get_instance() / from_config() для получения экземпляра.
        """
        self._credentials = credentials
        self._global_limiter = global_limiter
        self._method_limits = method_limits

        # Per-method token buckets
        self._method_limiters: dict[ApiMethod, TokenBucketRateLimiter] = {
            method: TokenBucketRateLimiter(method_limits.for_method(method))
            for method in ApiMethod
        }

        # Окна чтения меню (выпуск 0.3.0): не ждут, а отвечают «через сколько». Лимитер
        # метода меню — только страховка по окну ключа: блокирующий «раз в 120 с на ключ»
        # заставлял бы второй вопрос ждать, хотя окно его организации свободно.
        windows = menu_windows or MenuWindowsSettings()
        self._menu_windows = MenuWindows(
            per_key_sec=windows.per_key_sec,
            per_organization_sec=windows.per_organization_sec,
            pause_sec=windows.pause_after_429_sec,
        )
        self._menu_backstop(windows.per_key_sec)

        # SDK default host (https://api-ru.iiko.services) — no host override
        self._config = Configuration()
        self._api_client = ApiClient(configuration=self._config)

        self._token_manager: TokenManager | None = None
        self._init_lock = asyncio.Lock()

        # Lazy API client caches
        self._authorization_api: AuthorizationApi | None = None
        self._organizations_api: OrganizationsApi | None = None
        self._customers_api: CustomersApi | None = None
        self._customer_categories_api: CustomerCategoriesApi | None = None
        self._terminal_groups_api: TerminalGroupsApi | None = None
        self._menu_api: MenuApi | None = None
        self._dictionaries_api: DictionariesApi | None = None
        self._deliveries_create_and_update_api: DeliveriesCreateAndUpdateApi | None = (
            None
        )
        self._deliveries_retrieve_api: DeliveriesRetrieveApi | None = None
        self._delivery_restrictions_api: DeliveryRestrictionsApi | None = None
        self._drafts_api: DraftsApi | None = None
        self._addresses_api: AddressesApi | None = None
        self._discounts_and_promotions_api: DiscountsAndPromotionsApi | None = None
        self._marketing_sources_api: MarketingSourcesApi | None = None
        self._employees_api: EmployeesApi | None = None
        self._employees_employees_api: EmployeesEmployeesApi | None = None
        self._employees_attendance_api: EmployeesAttendanceApi | None = None
        self._employees_positions_api: EmployeesPositionsApi | None = None
        self._messages_api: MessagesApi | None = None
        self._notifications_api: NotificationsApi | None = None
        self._operations_api: OperationsApi | None = None
        self._report_api: ReportApi | None = None
        self._reporting_income_plan_api: ReportingIncomePlanApi | None = None
        self._reporting_olap_api: ReportingOlapApi | None = None
        self._nomenclature_assembly_chart_api: NomenclatureAssemblyChartApi | None = None
        self._nomenclature_directories_api: NomenclatureDirectoriesApi | None = None
        self._webhooks_api: WebhooksApi | None = None
        self._banquets_reserves_api: BanquetsReservesApi | None = None
        self._orders_api: OrdersApi | None = None

        # Invoice Processing
        self._disassemble_document_api: (
            InventoryDisassembleDocumentApi | None
        ) = None
        self._incoming_invoices_api: (
            InventoryIncomingInvoicesApi | None
        ) = None
        self._incoming_returned_invoice_api: (
            InventoryIncomingReturnedInvoiceApi | None
        ) = None
        self._internal_transfer_api: (
            InventoryInternalTransferApi | None
        ) = None
        self._outgoing_invoices_api: (
            InventoryOutgoingInvoicesApi | None
        ) = None
        self._production_document_api: (
            InventoryProductionDocumentApi | None
        ) = None
        self._returned_invoice_api: (
            InventoryReturnedInvoiceApi | None
        ) = None
        self._sales_document_api: (
            InventorySalesDocumentApi | None
        ) = None
        self._transformation_document_api: (
            InventoryTransformationDocumentApi | None
        ) = None
        self._writeoff_document_api: (
            InventoryWriteoffDocumentApi | None
        ) = None
        self._incoming_service_api: (
            FinanceIncomingServiceApi | None
        ) = None
        self._outgoing_service_api: (
            FinanceOutgoingServiceApi | None
        ) = None
        self._account_transactions_api: (
            FinanceAccountTransactionsApi | None
        ) = None
        self._document_transactions_api: (
            FinanceDocumentTransactionsApi | None
        ) = None
        self._counteragents_api: (
            InventoryCounteragentsApi | None
        ) = None
        self._nomenclature_product_api: (
            NomenclatureNomenclatureProductApi | None
        ) = None

        logger.debug(
            "Создан экземпляр IikoCloudApiClientManager для key_id=%s",
            credentials.key_id,
        )

    def _menu_backstop(self, per_key_sec: float) -> None:
        """Лимитер метода меню — по окну ключа: окна отвечают «рано» раньше, чем он
        заставит ждать."""
        limiter = TokenBucketRateLimiter(
            RateLimitConfig(max_requests=1, time_window_seconds=per_key_sec)
        )
        self._method_limiters[ApiMethod.GET_EXTERNAL_MENU_V3_BY_ID] = limiter

    def set_menu_limits(
        self,
        *,
        per_key_sec: float | None = None,
        per_organization_sec: float | None = None,
        pause_after_429_sec: float | None = None,
    ) -> None:
        """Окна чтения меню на ходу, без пересоздания менеджера (выпуск 0.3.0)."""
        self._menu_windows.resize(
            per_key_sec=per_key_sec,
            per_organization_sec=per_organization_sec,
            pause_sec=pause_after_429_sec,
        )
        if per_key_sec is not None:
            self._menu_backstop(per_key_sec)

    def menu_state(self) -> dict[str, Any]:
        """Окна чтения меню ключа и пауза после 429 — для экрана состояния."""
        return self._menu_windows.state()

    @classmethod
    async def get_instance(
        cls,
        credentials: ApiCredentials,
        method_limits: MethodRateLimits | None = None,
        menu_windows: MenuWindowsSettings | None = None,
    ) -> "IikoCloudApiClientManager":
        """Получить или создать экземпляр менеджера для credentials.key_id.

        Окна меню (`menu_windows`) берутся при создании; у существующего —
        `set_menu_limits`.
        """
        if cls._lock is None:
            cls._lock = asyncio.Lock()

        async with cls._lock:
            key = credentials.key_id
            if key not in cls._instances:
                if method_limits is None:
                    method_limits = default_method_limits()

                global_config = method_limits.compute_global_limit()
                global_rl = await GlobalRateLimiter.get_instance(global_config)

                cls._instances[key] = cls(
                    credentials=credentials,
                    global_limiter=global_rl,
                    method_limits=method_limits,
                    menu_windows=menu_windows,
                )
            return cls._instances[key]

    @classmethod
    async def from_config(cls, config: IikoCloudConfig) -> "IikoCloudApiClientManager":
        """Создать экземпляр из IikoCloudConfig (auth v2 + rate limits)."""
        creds = ApiCredentials(
            api_key=config.api_key.get_secret_value(),
            app_id=config.app_id,
            client_secret=config.client_secret.get_secret_value(),
        )
        limits = MethodRateLimits.from_settings(config.rate_limits)
        return await cls.get_instance(creds, limits, config.menu_windows)

    @classmethod
    async def close_all(cls) -> None:
        """Закрыть все соединения и сбросить Multitone / limiters / tokens.

        Также сбрасывает классовый lock (привязан к event loop).
        """
        instance_count = len(cls._instances)

        # Сбрасываем токены до закрытия сессий, пока они ещё живы
        await TokenManager.close_all()

        try:
            for manager in cls._instances.values():
                try:
                    await manager._api_client.close()  # type: ignore[no-untyped-call]
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Не удалось закрыть ApiClient: %s", exc)
        finally:
            # Реестр сбрасывается всегда: иначе get_instance() вернёт менеджер
            # с уже закрытым HTTP-клиентом.
            cls._instances.clear()
            cls._lock = None
            GlobalRateLimiter.reset_instance()

        logger.debug("Закрыты все соединения (%d экземпляров)", instance_count)
