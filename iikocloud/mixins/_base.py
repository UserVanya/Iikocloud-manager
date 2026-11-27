"""Базовый класс и учётные данные для всех миксинов IikoCloudApiClientManager."""

import asyncio
import hashlib
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, fields, replace
from typing import TypeVar, cast
from uuid import UUID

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
from iikocloud_client.exceptions import UnauthorizedException

from iikocloud.config_reader import MethodRateLimitsSettings
from iikocloud.menu_windows import MenuWindows
from iikocloud.mixins._generated_limits import ApiMethod as ApiMethod
from iikocloud.mixins._generated_limits import GeneratedRateLimits
from iikocloud.rate_limiter import (
    GlobalRateLimiter,
    RateLimitConfig,
    TokenBucketRateLimiter,
)
from iikocloud.token_manager import TokenManager

logger = logging.getLogger(__name__)

T = TypeVar("T")


def as_uuid(value: str | UUID) -> UUID:
    """Привести идентификатор (organization_id, customer_id, ...) к UUID."""
    if isinstance(value, UUID):
        return value
    return UUID(value)


def _requests_per_second(config: RateLimitConfig) -> float:
    """Скорость лимита в запросах в секунду."""
    return config.max_requests / config.time_window_seconds


def _is_too_many(error: BaseException) -> bool:
    """«Слишком часто» (429) ли это — по ``status`` исключения SDK."""
    return getattr(error, "status", None) == 429


def _is_unauthorized(error: BaseException) -> bool:
    """401 ли это (типизированное исключение SDK или любое со ``status == 401``)."""
    return isinstance(error, UnauthorizedException) or (
        getattr(error, "status", None) == 401
    )


@dataclass
class ApiCredentials:
    """Учётные данные для iikocloud (auth v2).

    Attributes:
        api_key: API-ключ
        app_id: Идентификатор приложения
        client_secret: Секрет клиента
    """

    api_key: str
    app_id: str
    client_secret: str

    @property
    def key_id(self) -> str:
        """Fingerprint api_key:app_id:client_secret для Multitone (не manual field).

        Обязаны участвовать все три секрета: Multitone-кэш (см.
        ``IikoCloudApiClientManager.get_instance`` и ``TokenManager.get_instance``)
        отдаёт закэшированный экземпляр по совпадению key_id, не сверяя переданные
        credentials повторно. Если бы client_secret не входил в отпечаток, вызывающий
        с верными api_key/app_id, но чужим или пустым client_secret, получил бы чужую
        уже авторизованную сессию. Ротация любого из трёх секретов меняет key_id —
        это осознанно: старый экземпляр не переиспользуется, создаётся новый.
        """
        return hashlib.sha1(
            f"{self.api_key}:{self.app_id}:{self.client_secret}".encode()
        ).hexdigest()[:16]


@dataclass
class MethodRateLimits(GeneratedRateLimits):
    """Конфигурация rate limits для каждого метода API."""

    auth: RateLimitConfig
    get_organizations: RateLimitConfig
    get_organization_settings: RateLimitConfig
    create_or_update_customer: RateLimitConfig
    get_customer_info: RateLimitConfig
    delete_customers: RateLimitConfig
    restore_customers: RateLimitConfig
    add_customer_magnet_card: RateLimitConfig
    remove_customer_magnet_card: RateLimitConfig
    add_customer_to_program: RateLimitConfig
    hold_customer_balance: RateLimitConfig
    cancel_customer_balance_hold: RateLimitConfig
    top_up_customer_balance: RateLimitConfig
    withdraw_customer_balance: RateLimitConfig
    get_loyalty_counters: RateLimitConfig
    get_customer_categories: RateLimitConfig
    add_customer_category: RateLimitConfig
    remove_customer_category: RateLimitConfig
    get_terminal_groups: RateLimitConfig
    check_terminal_groups_availability: RateLimitConfig
    get_external_menus: RateLimitConfig
    get_external_menu_by_id: RateLimitConfig
    get_external_menu_v3_by_id: RateLimitConfig
    get_stop_lists: RateLimitConfig
    add_products_to_stop_list: RateLimitConfig
    remove_products_from_stop_list: RateLimitConfig
    clear_stop_list: RateLimitConfig
    check_products_in_stop_list: RateLimitConfig
    get_nomenclature: RateLimitConfig
    get_combos_info: RateLimitConfig
    calculate_combo_price: RateLimitConfig
    get_cancel_causes: RateLimitConfig
    get_delivery_order_types: RateLimitConfig
    get_payment_types: RateLimitConfig
    get_discounts: RateLimitConfig
    get_removal_types: RateLimitConfig
    get_tips_types: RateLimitConfig
    create_delivery_order: RateLimitConfig
    add_delivery_order_items: RateLimitConfig
    add_delivery_order_payments: RateLimitConfig
    cancel_delivery_order: RateLimitConfig
    cancel_delivery_confirmation: RateLimitConfig
    confirm_delivery: RateLimitConfig
    change_delivery_comment: RateLimitConfig
    change_delivery_complete_before: RateLimitConfig
    change_delivery_driver_info: RateLimitConfig
    change_delivery_external_data: RateLimitConfig
    change_delivery_operator: RateLimitConfig
    change_delivery_payments: RateLimitConfig
    change_delivery_point: RateLimitConfig
    change_delivery_service_type: RateLimitConfig
    close_delivery_order: RateLimitConfig
    print_delivery_bill: RateLimitConfig
    print_table_order_bill: RateLimitConfig
    update_delivery_order_problem: RateLimitConfig
    update_delivery_order_status: RateLimitConfig
    update_delivery_tracking_link: RateLimitConfig
    get_deliveries_by_delivery_date_and_phone: RateLimitConfig
    get_deliveries_by_delivery_date_and_status: RateLimitConfig
    get_deliveries_by_id: RateLimitConfig
    get_deliveries_by_revision: RateLimitConfig
    get_delivery_history_by_delivery_date_and_phone: RateLimitConfig
    search_deliveries: RateLimitConfig
    get_allowed_delivery_restrictions: RateLimitConfig
    get_delivery_restrictions: RateLimitConfig
    create_delivery_draft: RateLimitConfig
    save_delivery_draft: RateLimitConfig
    commit_delivery_draft: RateLimitConfig
    delete_delivery_draft: RateLimitConfig
    lock_delivery_draft: RateLimitConfig
    unlock_delivery_draft: RateLimitConfig
    get_delivery_draft_by_id: RateLimitConfig
    get_delivery_drafts_by_filter: RateLimitConfig
    get_cities: RateLimitConfig
    get_regions: RateLimitConfig
    get_streets_by_city: RateLimitConfig
    get_streets_by_id: RateLimitConfig
    calculate_loyalty_checkin: RateLimitConfig
    get_coupon_info: RateLimitConfig
    get_coupon_series: RateLimitConfig
    get_loyalty_manual_conditions: RateLimitConfig
    get_loyalty_programs: RateLimitConfig
    get_non_activated_coupons_by_series: RateLimitConfig
    get_marketing_sources: RateLimitConfig
    get_couriers: RateLimitConfig
    get_couriers_by_role: RateLimitConfig
    get_employee_info: RateLimitConfig
    get_active_courier_locations: RateLimitConfig
    get_active_courier_locations_by_terminal: RateLimitConfig
    get_courier_location_history: RateLimitConfig
    get_personal_session_info: RateLimitConfig
    get_terminal_groups_of_employee: RateLimitConfig
    open_personal_session: RateLimitConfig
    close_personal_session: RateLimitConfig
    get_employee: RateLimitConfig
    list_employees: RateLimitConfig
    create_employee: RateLimitConfig
    update_employee: RateLimitConfig
    fire_employees: RateLimitConfig
    restore_employee: RateLimitConfig
    get_employee_position: RateLimitConfig
    list_employee_positions: RateLimitConfig
    list_employee_attendances: RateLimitConfig
    create_employee_attendance: RateLimitConfig
    update_employee_attendance: RateLimitConfig
    delete_employee_attendance: RateLimitConfig
    list_employee_attendance_types: RateLimitConfig
    check_sms_sending_possibility: RateLimitConfig
    check_sms_status: RateLimitConfig
    send_loyalty_sms: RateLimitConfig
    send_loyalty_email: RateLimitConfig
    send_notification: RateLimitConfig
    get_command_status: RateLimitConfig
    get_customer_transactions_by_date: RateLimitConfig
    get_customer_transactions_by_revision: RateLimitConfig
    get_income_plan: RateLimitConfig
    list_olap_presets: RateLimitConfig
    get_olap_preset_report: RateLimitConfig
    create_nomenclature_assembly_chart_v3: RateLimitConfig
    update_nomenclature_assembly_chart_v3: RateLimitConfig
    delete_nomenclature_assembly_chart_v3: RateLimitConfig
    get_nomenclature_assembly_chart_v3: RateLimitConfig
    list_nomenclature_assembly_charts_v3: RateLimitConfig
    resolve_nomenclature_assembly_chart_v3: RateLimitConfig
    list_nomenclature_discount_types: RateLimitConfig
    get_nomenclature_outer_economic_activity_code: RateLimitConfig
    list_nomenclature_outer_economic_activity_codes: RateLimitConfig
    get_webhook_settings: RateLimitConfig
    update_webhook_settings: RateLimitConfig
    get_reserve_available_organizations: RateLimitConfig
    get_reserve_terminal_groups: RateLimitConfig
    get_reserve_restaurant_sections: RateLimitConfig
    get_reserve_statuses_by_id: RateLimitConfig
    get_restaurant_sections_workload: RateLimitConfig
    create_reserve: RateLimitConfig
    add_banquet_order_items: RateLimitConfig
    add_banquet_order_payments: RateLimitConfig
    cancel_reserve: RateLimitConfig
    change_banquet_order_items: RateLimitConfig
    change_reserve_estimated_start_time: RateLimitConfig
    change_reserve_tables: RateLimitConfig
    create_table_order: RateLimitConfig
    add_customer_to_table_order: RateLimitConfig
    add_items_to_table_order: RateLimitConfig
    add_table_order_payments: RateLimitConfig
    cancel_table_order: RateLimitConfig
    change_table_order_external_data: RateLimitConfig
    change_table_order_payments: RateLimitConfig
    close_table_order: RateLimitConfig
    get_table_orders_by_id: RateLimitConfig
    get_table_orders_by_table: RateLimitConfig
    initialize_table_orders_by_pos_orders: RateLimitConfig
    initialize_table_orders_by_tables: RateLimitConfig

    # Invoice Processing
    # — disassemble_document
    cancel_inventory_disassemble_document: RateLimitConfig
    create_inventory_disassemble_document: RateLimitConfig
    get_inventory_disassemble_document: RateLimitConfig
    list_inventory_disassemble_documents: RateLimitConfig
    post_inventory_disassemble_document: RateLimitConfig
    unpost_inventory_disassemble_document: RateLimitConfig
    update_inventory_disassemble_document: RateLimitConfig
    # — incoming_invoices
    add_inventory_incoming_invoice_payment: RateLimitConfig
    cancel_inventory_incoming_invoice: RateLimitConfig
    create_inventory_incoming_invoice: RateLimitConfig
    get_inventory_incoming_invoice: RateLimitConfig
    list_inventory_incoming_invoices: RateLimitConfig
    post_inventory_incoming_invoice: RateLimitConfig
    set_inventory_incoming_invoice_payment_date: RateLimitConfig
    unpost_inventory_incoming_invoice: RateLimitConfig
    update_inventory_incoming_invoice: RateLimitConfig
    # — incoming_returned_invoice
    cancel_inventory_incoming_returned_invoice: RateLimitConfig
    create_inventory_incoming_returned_invoice: RateLimitConfig
    get_inventory_incoming_returned_invoice: RateLimitConfig
    list_inventory_incoming_returned_invoices: RateLimitConfig
    post_inventory_incoming_returned_invoice: RateLimitConfig
    unpost_inventory_incoming_returned_invoice: RateLimitConfig
    update_inventory_incoming_returned_invoice: RateLimitConfig
    # — internal_transfer
    cancel_inventory_internal_transfer: RateLimitConfig
    create_inventory_internal_transfer: RateLimitConfig
    get_inventory_internal_transfer: RateLimitConfig
    list_inventory_internal_transfers: RateLimitConfig
    post_inventory_internal_transfer: RateLimitConfig
    unpost_inventory_internal_transfer: RateLimitConfig
    update_inventory_internal_transfer: RateLimitConfig
    # — outgoing_invoices
    add_inventory_outgoing_invoice_payment: RateLimitConfig
    calculate_inventory_cost_prices: RateLimitConfig
    cancel_inventory_outgoing_invoice: RateLimitConfig
    create_inventory_outgoing_invoice: RateLimitConfig
    get_inventory_outgoing_invoice: RateLimitConfig
    list_inventory_outgoing_invoices: RateLimitConfig
    post_inventory_outgoing_invoice: RateLimitConfig
    set_inventory_outgoing_invoice_payment_date: RateLimitConfig
    unpost_inventory_outgoing_invoice: RateLimitConfig
    update_inventory_outgoing_invoice: RateLimitConfig
    # — production_document
    cancel_inventory_production_document: RateLimitConfig
    create_inventory_production_document: RateLimitConfig
    get_inventory_production_document: RateLimitConfig
    list_inventory_production_documents: RateLimitConfig
    post_inventory_production_document: RateLimitConfig
    unpost_inventory_production_document: RateLimitConfig
    update_inventory_production_document: RateLimitConfig
    # — returned_invoice
    cancel_inventory_returned_invoice: RateLimitConfig
    create_inventory_returned_invoice: RateLimitConfig
    get_inventory_returned_invoice: RateLimitConfig
    list_inventory_returned_invoices: RateLimitConfig
    post_inventory_returned_invoice: RateLimitConfig
    unpost_inventory_returned_invoice: RateLimitConfig
    update_inventory_returned_invoice: RateLimitConfig
    # — sales_document
    cancel_inventory_sales_document: RateLimitConfig
    create_inventory_sales_document: RateLimitConfig
    get_inventory_sales_document: RateLimitConfig
    list_inventory_sales_documents: RateLimitConfig
    post_inventory_sales_document: RateLimitConfig
    unpost_inventory_sales_document: RateLimitConfig
    update_inventory_sales_document: RateLimitConfig
    # — transformation_document
    cancel_inventory_transformation_document: RateLimitConfig
    create_inventory_transformation_document: RateLimitConfig
    get_inventory_transformation_document: RateLimitConfig
    list_inventory_transformation_documents: RateLimitConfig
    post_inventory_transformation_document: RateLimitConfig
    unpost_inventory_transformation_document: RateLimitConfig
    update_inventory_transformation_document: RateLimitConfig
    # — writeoff_document
    cancel_inventory_writeoff_document: RateLimitConfig
    create_inventory_writeoff_document: RateLimitConfig
    get_inventory_writeoff_document: RateLimitConfig
    list_inventory_writeoff_documents: RateLimitConfig
    post_inventory_writeoff_document: RateLimitConfig
    unpost_inventory_writeoff_document: RateLimitConfig
    update_inventory_writeoff_document: RateLimitConfig
    # — incoming_service
    cancel_finance_incoming_service: RateLimitConfig
    create_finance_incoming_service: RateLimitConfig
    get_finance_incoming_service: RateLimitConfig
    list_finance_incoming_services: RateLimitConfig
    post_finance_incoming_service: RateLimitConfig
    unpost_finance_incoming_service: RateLimitConfig
    update_finance_incoming_service: RateLimitConfig
    # — outgoing_service
    cancel_finance_outgoing_service: RateLimitConfig
    create_finance_outgoing_service: RateLimitConfig
    get_finance_outgoing_service: RateLimitConfig
    list_finance_outgoing_services: RateLimitConfig
    post_finance_outgoing_service: RateLimitConfig
    unpost_finance_outgoing_service: RateLimitConfig
    update_finance_outgoing_service: RateLimitConfig
    # — account_transactions
    list_finance_account_transactions: RateLimitConfig
    # — document_transactions
    list_finance_document_transactions: RateLimitConfig
    # — counteragents
    list_inventory_counteragents: RateLimitConfig
    # — invoice_nomenclature
    update_nomenclature_product_barcodes: RateLimitConfig

    def __post_init__(self) -> None:
        # Неизменяемые значения по умолчанию доступны у класса. В самом экземпляре
        # остаются заданные лимиты, которые переносятся при копировании и записи pickle.
        configured = vars(self)
        for field in fields(GeneratedRateLimits):
            if configured[field.name] is field.default:
                del configured[field.name]

    @classmethod
    def from_settings(cls, settings: MethodRateLimitsSettings) -> "MethodRateLimits":
        """Создать из Pydantic settings (имена полей совпадают 1:1)."""
        return cls(
            **{
                field.name: RateLimitConfig(
                    max_requests=getattr(settings, field.name).max_requests,
                    time_window_seconds=getattr(
                        settings, field.name
                    ).time_window_seconds,
                )
                for field in fields(cls)
                if settings._contributes_to_global_limit(field.name)
            }
        )

    def for_method(self, method: ApiMethod) -> RateLimitConfig:
        """Получить конфигурацию rate limit для метода.

        ``ApiMethod.<X>.value`` совпадает с именем поля (Locked Names),
        поэтому отдельная таблица соответствия не нужна.
        """
        return cast(RateLimitConfig, getattr(self, method.value))

    def compute_global_limit(self) -> RateLimitConfig:
        """Вычислить глобальный лимит как самый свободный (max RPS)."""
        configured = vars(self)
        limits = (
            cast(RateLimitConfig, configured[field.name])
            for field in fields(self)
            if field.name in configured
        )
        return max(limits, key=_requests_per_second)


class _GeneratedLimitDefault:
    """Различает унаследованный лимит и явно выбранное такое же значение."""

    def __init__(self, name: str, default: RateLimitConfig) -> None:
        self.name = name
        self.default = default
        self.explicit_default = replace(default)

    def __get__(
        self, instance: MethodRateLimits | None, owner: type[MethodRateLimits]
    ) -> RateLimitConfig:
        if instance is None:
            return self.explicit_default
        configured = vars(instance)
        if self.name not in configured:
            return self.default
        value = cast(RateLimitConfig, configured[self.name])
        # replace(instance) передаёт в конструктор результат чтения каждого поля.
        return self.explicit_default if value is self.default else value

    def __set__(self, instance: MethodRateLimits, value: RateLimitConfig) -> None:
        vars(instance)[self.name] = value

    def __delete__(self, instance: MethodRateLimits) -> None:
        if vars(instance).pop(self.name, None) is None:
            raise AttributeError(self.name)


for _field in fields(GeneratedRateLimits):
    setattr(
        MethodRateLimits,
        _field.name,
        _GeneratedLimitDefault(_field.name, cast(RateLimitConfig, _field.default)),
    )


def default_method_limits() -> MethodRateLimits:
    """Дефолтные лимиты из MethodRateLimitsSettings defaults."""
    return MethodRateLimits.from_settings(MethodRateLimitsSettings())


class _ManagerBase:
    """Базовый класс для миксинов IikoCloudApiClientManager.

    Объявляет разделяемое состояние и инфраструктуру:
    lazy API-клиенты, ensure_token_manager, execute_with_retry.
    Фактическая инициализация — в IikoCloudApiClientManager.__init__.
    """

    _credentials: ApiCredentials
    _config: Configuration
    _api_client: ApiClient
    _token_manager: TokenManager | None
    _init_lock: asyncio.Lock
    _global_limiter: GlobalRateLimiter
    _method_limits: MethodRateLimits
    _method_limiters: dict[ApiMethod, TokenBucketRateLimiter]
    _menu_windows: MenuWindows

    _authorization_api: AuthorizationApi | None
    _organizations_api: OrganizationsApi | None
    _customers_api: CustomersApi | None
    _customer_categories_api: CustomerCategoriesApi | None
    _terminal_groups_api: TerminalGroupsApi | None
    _menu_api: MenuApi | None
    _dictionaries_api: DictionariesApi | None
    _deliveries_create_and_update_api: DeliveriesCreateAndUpdateApi | None
    _deliveries_retrieve_api: DeliveriesRetrieveApi | None
    _delivery_restrictions_api: DeliveryRestrictionsApi | None
    _drafts_api: DraftsApi | None
    _addresses_api: AddressesApi | None
    _discounts_and_promotions_api: DiscountsAndPromotionsApi | None
    _marketing_sources_api: MarketingSourcesApi | None
    _employees_api: EmployeesApi | None
    _employees_employees_api: EmployeesEmployeesApi | None
    _employees_attendance_api: EmployeesAttendanceApi | None
    _employees_positions_api: EmployeesPositionsApi | None
    _messages_api: MessagesApi | None
    _notifications_api: NotificationsApi | None
    _operations_api: OperationsApi | None
    _report_api: ReportApi | None
    _reporting_income_plan_api: ReportingIncomePlanApi | None
    _reporting_olap_api: ReportingOlapApi | None
    _nomenclature_assembly_chart_api: NomenclatureAssemblyChartApi | None
    _nomenclature_directories_api: NomenclatureDirectoriesApi | None
    _webhooks_api: WebhooksApi | None
    _banquets_reserves_api: BanquetsReservesApi | None
    _orders_api: OrdersApi | None

    # Invoice Processing
    _disassemble_document_api: InventoryDisassembleDocumentApi | None
    _incoming_invoices_api: InventoryIncomingInvoicesApi | None
    _incoming_returned_invoice_api: (
        InventoryIncomingReturnedInvoiceApi | None
    )
    _internal_transfer_api: InventoryInternalTransferApi | None
    _outgoing_invoices_api: InventoryOutgoingInvoicesApi | None
    _production_document_api: InventoryProductionDocumentApi | None
    _returned_invoice_api: InventoryReturnedInvoiceApi | None
    _sales_document_api: InventorySalesDocumentApi | None
    _transformation_document_api: InventoryTransformationDocumentApi | None
    _writeoff_document_api: InventoryWriteoffDocumentApi | None
    _incoming_service_api: FinanceIncomingServiceApi | None
    _outgoing_service_api: FinanceOutgoingServiceApi | None
    _account_transactions_api: FinanceAccountTransactionsApi | None
    _document_transactions_api: FinanceDocumentTransactionsApi | None
    _counteragents_api: InventoryCounteragentsApi | None
    _nomenclature_product_api: NomenclatureNomenclatureProductApi | None

    # ========== Lazy-геттеры API-клиентов ==========

    async def get_authorization_api(self) -> AuthorizationApi:
        """Получить клиент AuthorizationApi."""
        await self._ensure_token_manager()
        if self._authorization_api is None:
            self._authorization_api = AuthorizationApi(api_client=self._api_client)
        return self._authorization_api

    async def get_organizations_api(self) -> OrganizationsApi:
        """Получить клиент OrganizationsApi."""
        await self._ensure_token_manager()
        if self._organizations_api is None:
            self._organizations_api = OrganizationsApi(api_client=self._api_client)
        return self._organizations_api

    async def get_customers_api(self) -> CustomersApi:
        """Получить клиент CustomersApi."""
        await self._ensure_token_manager()
        if self._customers_api is None:
            self._customers_api = CustomersApi(api_client=self._api_client)
        return self._customers_api

    async def get_customer_categories_api(self) -> CustomerCategoriesApi:
        """Получить клиент CustomerCategoriesApi."""
        await self._ensure_token_manager()
        if self._customer_categories_api is None:
            self._customer_categories_api = CustomerCategoriesApi(
                api_client=self._api_client
            )
        return self._customer_categories_api

    async def get_terminal_groups_api(self) -> TerminalGroupsApi:
        """Получить клиент TerminalGroupsApi."""
        await self._ensure_token_manager()
        if self._terminal_groups_api is None:
            self._terminal_groups_api = TerminalGroupsApi(api_client=self._api_client)
        return self._terminal_groups_api

    async def get_menu_api(self) -> MenuApi:
        """Получить клиент MenuApi."""
        await self._ensure_token_manager()
        if self._menu_api is None:
            self._menu_api = MenuApi(api_client=self._api_client)
        return self._menu_api

    async def get_dictionaries_api(self) -> DictionariesApi:
        """Получить клиент DictionariesApi."""
        await self._ensure_token_manager()
        if self._dictionaries_api is None:
            self._dictionaries_api = DictionariesApi(api_client=self._api_client)
        return self._dictionaries_api

    async def get_deliveries_create_and_update_api(
        self,
    ) -> DeliveriesCreateAndUpdateApi:
        """Получить клиент DeliveriesCreateAndUpdateApi."""
        await self._ensure_token_manager()
        if self._deliveries_create_and_update_api is None:
            self._deliveries_create_and_update_api = DeliveriesCreateAndUpdateApi(
                api_client=self._api_client
            )
        return self._deliveries_create_and_update_api

    async def get_deliveries_retrieve_api(self) -> DeliveriesRetrieveApi:
        """Получить клиент DeliveriesRetrieveApi."""
        await self._ensure_token_manager()
        if self._deliveries_retrieve_api is None:
            self._deliveries_retrieve_api = DeliveriesRetrieveApi(
                api_client=self._api_client
            )
        return self._deliveries_retrieve_api

    async def get_delivery_restrictions_api(self) -> DeliveryRestrictionsApi:
        """Получить клиент DeliveryRestrictionsApi."""
        await self._ensure_token_manager()
        if self._delivery_restrictions_api is None:
            self._delivery_restrictions_api = DeliveryRestrictionsApi(
                api_client=self._api_client
            )
        return self._delivery_restrictions_api

    async def get_drafts_api(self) -> DraftsApi:
        """Получить клиент DraftsApi."""
        await self._ensure_token_manager()
        if self._drafts_api is None:
            self._drafts_api = DraftsApi(api_client=self._api_client)
        return self._drafts_api

    async def get_addresses_api(self) -> AddressesApi:
        """Получить клиент AddressesApi."""
        await self._ensure_token_manager()
        if self._addresses_api is None:
            self._addresses_api = AddressesApi(api_client=self._api_client)
        return self._addresses_api

    async def get_discounts_and_promotions_api(self) -> DiscountsAndPromotionsApi:
        """Получить клиент DiscountsAndPromotionsApi."""
        await self._ensure_token_manager()
        if self._discounts_and_promotions_api is None:
            self._discounts_and_promotions_api = DiscountsAndPromotionsApi(
                api_client=self._api_client
            )
        return self._discounts_and_promotions_api

    async def get_marketing_sources_api(self) -> MarketingSourcesApi:
        """Получить клиент MarketingSourcesApi."""
        await self._ensure_token_manager()
        if self._marketing_sources_api is None:
            self._marketing_sources_api = MarketingSourcesApi(
                api_client=self._api_client
            )
        return self._marketing_sources_api

    async def get_employees_api(self) -> EmployeesApi:
        """Получить клиент EmployeesApi."""
        await self._ensure_token_manager()
        if self._employees_api is None:
            self._employees_api = EmployeesApi(api_client=self._api_client)
        return self._employees_api

    async def get_employees_employees_api(self) -> EmployeesEmployeesApi:
        """Получить клиент EmployeesEmployeesApi (справочник сотрудников, v1)."""
        await self._ensure_token_manager()
        if self._employees_employees_api is None:
            self._employees_employees_api = EmployeesEmployeesApi(
                api_client=self._api_client
            )
        return self._employees_employees_api

    async def get_employees_attendance_api(self) -> EmployeesAttendanceApi:
        """Получить клиент EmployeesAttendanceApi (явки, v1)."""
        await self._ensure_token_manager()
        if self._employees_attendance_api is None:
            self._employees_attendance_api = EmployeesAttendanceApi(
                api_client=self._api_client
            )
        return self._employees_attendance_api

    async def get_employees_positions_api(self) -> EmployeesPositionsApi:
        """Получить клиент EmployeesPositionsApi (должности, v1)."""
        await self._ensure_token_manager()
        if self._employees_positions_api is None:
            self._employees_positions_api = EmployeesPositionsApi(
                api_client=self._api_client
            )
        return self._employees_positions_api

    async def get_messages_api(self) -> MessagesApi:
        """Получить клиент MessagesApi."""
        await self._ensure_token_manager()
        if self._messages_api is None:
            self._messages_api = MessagesApi(api_client=self._api_client)
        return self._messages_api

    async def get_notifications_api(self) -> NotificationsApi:
        """Получить клиент NotificationsApi."""
        await self._ensure_token_manager()
        if self._notifications_api is None:
            self._notifications_api = NotificationsApi(api_client=self._api_client)
        return self._notifications_api

    async def get_operations_api(self) -> OperationsApi:
        """Получить клиент OperationsApi."""
        await self._ensure_token_manager()
        if self._operations_api is None:
            self._operations_api = OperationsApi(api_client=self._api_client)
        return self._operations_api

    async def get_report_api(self) -> ReportApi:
        """Получить клиент ReportApi."""
        await self._ensure_token_manager()
        if self._report_api is None:
            self._report_api = ReportApi(api_client=self._api_client)
        return self._report_api

    async def get_reporting_income_plan_api(self) -> ReportingIncomePlanApi:
        """Получить клиент ReportingIncomePlanApi (план выручки)."""
        await self._ensure_token_manager()
        if self._reporting_income_plan_api is None:
            self._reporting_income_plan_api = ReportingIncomePlanApi(
                api_client=self._api_client
            )
        return self._reporting_income_plan_api

    async def get_reporting_olap_api(self) -> ReportingOlapApi:
        """Получить клиент ReportingOlapApi (OLAP-отчёты)."""
        await self._ensure_token_manager()
        if self._reporting_olap_api is None:
            self._reporting_olap_api = ReportingOlapApi(api_client=self._api_client)
        return self._reporting_olap_api

    async def get_nomenclature_assembly_chart_api(self) -> NomenclatureAssemblyChartApi:
        """Получить клиент NomenclatureAssemblyChartApi (техкарты)."""
        await self._ensure_token_manager()
        if self._nomenclature_assembly_chart_api is None:
            self._nomenclature_assembly_chart_api = NomenclatureAssemblyChartApi(
                api_client=self._api_client
            )
        return self._nomenclature_assembly_chart_api

    async def get_nomenclature_directories_api(self) -> NomenclatureDirectoriesApi:
        """Получить клиент NomenclatureDirectoriesApi (справочники номенклатуры)."""
        await self._ensure_token_manager()
        if self._nomenclature_directories_api is None:
            self._nomenclature_directories_api = NomenclatureDirectoriesApi(
                api_client=self._api_client
            )
        return self._nomenclature_directories_api

    async def get_webhooks_api(self) -> WebhooksApi:
        """Получить клиент WebhooksApi."""
        await self._ensure_token_manager()
        if self._webhooks_api is None:
            self._webhooks_api = WebhooksApi(api_client=self._api_client)
        return self._webhooks_api

    async def get_banquets_reserves_api(self) -> BanquetsReservesApi:
        """Получить клиент BanquetsReservesApi."""
        await self._ensure_token_manager()
        if self._banquets_reserves_api is None:
            self._banquets_reserves_api = BanquetsReservesApi(
                api_client=self._api_client
            )
        return self._banquets_reserves_api

    async def get_orders_api(self) -> OrdersApi:
        """Получить клиент OrdersApi."""
        await self._ensure_token_manager()
        if self._orders_api is None:
            self._orders_api = OrdersApi(api_client=self._api_client)
        return self._orders_api

    # ========== Lazy-геттеры Invoice Processing ==========

    async def get_disassemble_document_api(
        self,
    ) -> InventoryDisassembleDocumentApi:
        """Получить клиент InventoryDisassembleDocumentApi."""
        await self._ensure_token_manager()
        if self._disassemble_document_api is None:
            self._disassemble_document_api = (
                InventoryDisassembleDocumentApi(
                    api_client=self._api_client
                )
            )
        return self._disassemble_document_api

    async def get_incoming_invoices_api(
        self,
    ) -> InventoryIncomingInvoicesApi:
        """Получить клиент InventoryIncomingInvoicesApi."""
        await self._ensure_token_manager()
        if self._incoming_invoices_api is None:
            self._incoming_invoices_api = (
                InventoryIncomingInvoicesApi(
                    api_client=self._api_client
                )
            )
        return self._incoming_invoices_api

    async def get_incoming_returned_invoice_api(
        self,
    ) -> InventoryIncomingReturnedInvoiceApi:
        """Получить клиент InventoryIncomingReturnedInvoiceApi."""
        await self._ensure_token_manager()
        if self._incoming_returned_invoice_api is None:
            self._incoming_returned_invoice_api = (
                InventoryIncomingReturnedInvoiceApi(
                    api_client=self._api_client
                )
            )
        return self._incoming_returned_invoice_api

    async def get_internal_transfer_api(
        self,
    ) -> InventoryInternalTransferApi:
        """Получить клиент InventoryInternalTransferApi."""
        await self._ensure_token_manager()
        if self._internal_transfer_api is None:
            self._internal_transfer_api = (
                InventoryInternalTransferApi(
                    api_client=self._api_client
                )
            )
        return self._internal_transfer_api

    async def get_outgoing_invoices_api(
        self,
    ) -> InventoryOutgoingInvoicesApi:
        """Получить клиент InventoryOutgoingInvoicesApi."""
        await self._ensure_token_manager()
        if self._outgoing_invoices_api is None:
            self._outgoing_invoices_api = (
                InventoryOutgoingInvoicesApi(
                    api_client=self._api_client
                )
            )
        return self._outgoing_invoices_api

    async def get_production_document_api(
        self,
    ) -> InventoryProductionDocumentApi:
        """Получить клиент InventoryProductionDocumentApi."""
        await self._ensure_token_manager()
        if self._production_document_api is None:
            self._production_document_api = (
                InventoryProductionDocumentApi(
                    api_client=self._api_client
                )
            )
        return self._production_document_api

    async def get_returned_invoice_api(
        self,
    ) -> InventoryReturnedInvoiceApi:
        """Получить клиент InventoryReturnedInvoiceApi."""
        await self._ensure_token_manager()
        if self._returned_invoice_api is None:
            self._returned_invoice_api = (
                InventoryReturnedInvoiceApi(
                    api_client=self._api_client
                )
            )
        return self._returned_invoice_api

    async def get_sales_document_api(
        self,
    ) -> InventorySalesDocumentApi:
        """Получить клиент InventorySalesDocumentApi."""
        await self._ensure_token_manager()
        if self._sales_document_api is None:
            self._sales_document_api = (
                InventorySalesDocumentApi(
                    api_client=self._api_client
                )
            )
        return self._sales_document_api

    async def get_transformation_document_api(
        self,
    ) -> InventoryTransformationDocumentApi:
        """Получить клиент InventoryTransformationDocumentApi."""
        await self._ensure_token_manager()
        if self._transformation_document_api is None:
            self._transformation_document_api = (
                InventoryTransformationDocumentApi(
                    api_client=self._api_client
                )
            )
        return self._transformation_document_api

    async def get_writeoff_document_api(
        self,
    ) -> InventoryWriteoffDocumentApi:
        """Получить клиент InventoryWriteoffDocumentApi."""
        await self._ensure_token_manager()
        if self._writeoff_document_api is None:
            self._writeoff_document_api = (
                InventoryWriteoffDocumentApi(
                    api_client=self._api_client
                )
            )
        return self._writeoff_document_api

    async def get_incoming_service_api(
        self,
    ) -> FinanceIncomingServiceApi:
        """Получить клиент FinanceIncomingServiceApi."""
        await self._ensure_token_manager()
        if self._incoming_service_api is None:
            self._incoming_service_api = (
                FinanceIncomingServiceApi(
                    api_client=self._api_client
                )
            )
        return self._incoming_service_api

    async def get_outgoing_service_api(
        self,
    ) -> FinanceOutgoingServiceApi:
        """Получить клиент FinanceOutgoingServiceApi."""
        await self._ensure_token_manager()
        if self._outgoing_service_api is None:
            self._outgoing_service_api = (
                FinanceOutgoingServiceApi(
                    api_client=self._api_client
                )
            )
        return self._outgoing_service_api

    async def get_account_transactions_api(
        self,
    ) -> FinanceAccountTransactionsApi:
        """Получить клиент FinanceAccountTransactionsApi."""
        await self._ensure_token_manager()
        if self._account_transactions_api is None:
            self._account_transactions_api = (
                FinanceAccountTransactionsApi(
                    api_client=self._api_client
                )
            )
        return self._account_transactions_api

    async def get_document_transactions_api(
        self,
    ) -> FinanceDocumentTransactionsApi:
        """Получить клиент FinanceDocumentTransactionsApi."""
        await self._ensure_token_manager()
        if self._document_transactions_api is None:
            self._document_transactions_api = (
                FinanceDocumentTransactionsApi(
                    api_client=self._api_client
                )
            )
        return self._document_transactions_api

    async def get_counteragents_api(
        self,
    ) -> InventoryCounteragentsApi:
        """Получить клиент InventoryCounteragentsApi."""
        await self._ensure_token_manager()
        if self._counteragents_api is None:
            self._counteragents_api = (
                InventoryCounteragentsApi(
                    api_client=self._api_client
                )
            )
        return self._counteragents_api

    async def get_nomenclature_product_api(
        self,
    ) -> NomenclatureNomenclatureProductApi:
        """Получить клиент NomenclatureNomenclatureProductApi."""
        await self._ensure_token_manager()
        if self._nomenclature_product_api is None:
            self._nomenclature_product_api = (
                NomenclatureNomenclatureProductApi(
                    api_client=self._api_client
                )
            )
        return self._nomenclature_product_api

    # ========== Инфраструктура ==========

    def _get_method_limiter(self, method: ApiMethod) -> TokenBucketRateLimiter:
        """Получить лимитер для метода API."""
        return self._method_limiters[method]

    async def _acquire_limits(self, method: ApiMethod) -> None:
        """Занять слот в глобальном и per-method rate limits."""
        await self._global_limiter.acquire()
        await self._get_method_limiter(method).acquire()

    async def _ensure_token_manager(self) -> TokenManager:
        """Обеспечить TokenManager с валидным токеном (double-check lock)."""
        if self._token_manager is not None:
            return self._token_manager

        async with self._init_lock:
            if self._token_manager is not None:
                return self._token_manager

            tm = await TokenManager.get_instance(
                api_client=self._api_client,
                api_key=self._credentials.api_key,
                app_id=self._credentials.app_id,
                client_secret=self._credentials.client_secret,
                key_id=self._credentials.key_id,
            )
            await tm.ensure_token_with_limits(
                acquire_global=self._global_limiter.acquire,
                acquire_auth=self._method_limiters[ApiMethod.AUTH].acquire,
            )
            self._token_manager = tm

        return self._token_manager

    async def execute_with_retry(
        self, method: ApiMethod, api_call: Callable[[], Awaitable[T]]
    ) -> T:
        """Выполнить API-вызов с rate limits и одним retry при 401.

        1. ensure token
        2. acquire global + method limits
        3. capture token_version (именно здесь: ожидание лимитера может длиться
           минуты, и версия, снятая до ожидания, устареет — тогда refresh был бы
           ошибочно пропущен как «уже обновлён другой корутиной»)
        4. call
        5. on 401 → refresh_token_if_401(version_before); retry once if refreshed
           — только через глобальный лимит: окно метода вызов уже занял
        6. other errors re-raise
        """
        token_manager = await self._ensure_token_manager()
        logger.debug("Вызов API метода: %s", method.value)

        retried = False
        while True:
            if retried:
                # Повтор после 401 — тот же вызов: окно метода он занял первой попыткой.
                # Вторая очередь метода заставила бы ждать ещё одно окно (меню — до 120 с),
                # и вызывающий бросил бы ждать раньше. Общий предел — как у любого запроса.
                await self._global_limiter.acquire()
            else:
                await self._acquire_limits(method)
            version_before = token_manager.token_version
            try:
                result = await api_call()
            except Exception as exc:
                if not _is_unauthorized(exc):
                    logger.error(
                        "Ошибка API при вызове метода %s: %s",
                        method.value,
                        exc,
                    )
                    raise
                if retried:
                    # Один retry уже был — второй 401 отдаём наверх.
                    raise

                refreshed = await token_manager.refresh_token_if_401(
                    exc,
                    acquire_global=self._global_limiter.acquire,
                    acquire_auth=self._method_limiters[ApiMethod.AUTH].acquire,
                    version_before=version_before,
                )
                if not refreshed:
                    raise
                logger.debug(
                    "Токен обновлён для метода %s, повторяем запрос",
                    method.value,
                )
                retried = True
            else:
                logger.debug("Метод %s выполнен успешно", method.value)
                return result
