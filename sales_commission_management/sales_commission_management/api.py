import frappe
from frappe import _
from frappe.utils import flt, getdate


MAX_PAGE_LENGTH = 200


def _validate_string_param(name, value):
    if value is not None and not isinstance(value, str):
        frappe.throw(_("Invalid value for {0}.").format(name))


def _validate_date_param(name, value):
    if value is None:
        return None
    if not isinstance(value, str):
        frappe.throw(_("Invalid value for {0}.").format(name))
    try:
        return getdate(value)
    except Exception:
        frappe.throw(_("Invalid date for {0}: {1}").format(name, value))


def _validate_date_range(from_date, to_date):
    from_dt = _validate_date_param("from_date", from_date)
    to_dt = _validate_date_param("to_date", to_date)
    if from_dt and to_dt and from_dt > to_dt:
        frappe.throw(_("from_date cannot be later than to_date."))
    return from_dt, to_dt


def _validate_pagination(limit_start, limit_page_length):
    try:
        start = int(limit_start) if limit_start is not None else 0
    except (TypeError, ValueError):
        frappe.throw(_("Invalid value for limit_start."))
    if start < 0:
        frappe.throw(_("limit_start must be non-negative."))

    try:
        page_length = int(limit_page_length) if limit_page_length is not None else 20
    except (TypeError, ValueError):
        frappe.throw(_("Invalid value for limit_page_length."))
    if page_length <= 0:
        frappe.throw(_("limit_page_length must be greater than zero."))
    if page_length > MAX_PAGE_LENGTH:
        frappe.throw(
            _("limit_page_length cannot exceed {0}.").format(MAX_PAGE_LENGTH)
        )

    return start, page_length


def _resolve_sales_person_scope(sales_person):
    """Resolve Sales Person scope for the current user.

    Privileged roles may query any (or all) Sales Persons. Other users are
    restricted to their linked Sales Person. Returns (scoped_sales_person, allowed).
    """
    privileged = {"System Manager", "Accounts Manager", "Sales Manager"}
    user_roles = set(frappe.get_roles(frappe.session.user))
    if privileged & user_roles:
        return sales_person, True

    # Resolve the session user to its User record name, since User autoname may
    # not equal the login email on all sites.
    session_user = frappe.session.user
    user_name = frappe.db.get_value("User", {"email": session_user}, "name") or session_user

    sp_meta = frappe.get_meta("Sales Person")
    if sp_meta.has_field("user"):
        linked = frappe.db.get_value(
            "Sales Person", {"user": user_name}, "name"
        )
        if not linked:
            linked = frappe.db.get_value(
                "Sales Person", {"user": session_user}, "name"
            )
        if linked:
            return linked, True

    if sp_meta.has_field("employee"):
        linked_emp = frappe.db.get_value(
            "Employee", {"user_id": user_name}, "name"
        )
        if not linked_emp:
            linked_emp = frappe.db.get_value(
                "Employee", {"user_id": session_user}, "name"
            )
        if linked_emp:
            linked = frappe.db.get_value(
                "Sales Person", {"employee": linked_emp}, "name"
            )
            if linked:
                return linked, True

    # No linked Sales Person for this user: deny rather than returning all rows.
    return None, False


@frappe.whitelist(methods=["GET"])
def get_commission_summary(
    sales_person: str | None = None,
    from_date: str | None = None,
    to_date: str | None = None,
    status: str | None = None,
    company: str | None = None,
    limit_start: int | str | None = None,
    limit_page_length: int | str | None = None,
):
    for param_name, param_value in (
        ("sales_person", sales_person),
        ("from_date", from_date),
        ("to_date", to_date),
        ("status", status),
        ("company", company),
    ):
        _validate_string_param(param_name, param_value)

    from_dt, to_dt = _validate_date_range(from_date, to_date)
    start, page_length = _validate_pagination(limit_start, limit_page_length)

    sales_person, allowed = _resolve_sales_person_scope(sales_person)
    if not allowed:
        return []

    filters = {}
    if sales_person:
        filters["sales_person"] = sales_person
    if company:
        filters["company"] = company
    if status:
        filters["status"] = status
    if from_dt and to_dt:
        filters["posting_date"] = ["between", [str(from_dt), str(to_dt)]]
    elif from_dt:
        filters["posting_date"] = [">=", str(from_dt)]
    elif to_dt:
        filters["posting_date"] = ["<=", str(to_dt)]

    rows = frappe.get_list(
        "Commission Entry",
        filters=filters,
        fields=[
            "name",
            "sales_invoice",
            "posting_date",
            "company",
            "beneficiary_type",
            "sales_person",
            "sales_partner",
            "item_code",
            "commission_basis",
            "commission_basis_amount",
            "earned_commission",
            "payable_amount",
            "paid_amount",
            "outstanding_amount",
            "status",
            "transaction_currency",
            "company_currency",
            "exchange_rate",
        ],
        order_by="posting_date desc",
        offset=start,
        limit=page_length,
    )

    # Return list for backward compatibility with existing API contract.
    # Pagination metadata can be added in a future contract revision.
    return rows


@frappe.whitelist(methods=["GET"])
def get_commission_totals(
    sales_person: str | None = None,
    from_date: str | None = None,
    to_date: str | None = None,
    company: str | None = None,
):
    for param_name, param_value in (
        ("sales_person", sales_person),
        ("from_date", from_date),
        ("to_date", to_date),
        ("company", company),
    ):
        _validate_string_param(param_name, param_value)

    from_dt, to_dt = _validate_date_range(from_date, to_date)

    sales_person, allowed = _resolve_sales_person_scope(sales_person)
    if not allowed:
        return {"earned": 0.0, "paid": 0.0, "outstanding": 0.0, "count": 0}

    filters = {}
    if sales_person:
        filters["sales_person"] = sales_person
    if company:
        filters["company"] = company
    if from_dt and to_dt:
        filters["posting_date"] = ["between", [str(from_dt), str(to_dt)]]
    elif from_dt:
        filters["posting_date"] = [">=", str(from_dt)]
    elif to_dt:
        filters["posting_date"] = ["<=", str(to_dt)]

    rows = frappe.get_list(
        "Commission Entry",
        filters=filters,
        fields=[
            {"SUM": "earned_commission", "as": "earned"},
            {"SUM": "paid_amount", "as": "paid"},
            {"SUM": "outstanding_amount", "as": "outstanding"},
            {"COUNT": "name", "as": "count"},
        ],
        limit=1,
    )

    if not rows:
        return {"earned": 0.0, "paid": 0.0, "outstanding": 0.0, "count": 0}

    row = rows[0]
    return {
        "earned": flt(row.get("earned") if isinstance(row, dict) else row.earned),
        "paid": flt(row.get("paid") if isinstance(row, dict) else row.paid),
        "outstanding": flt(
            row.get("outstanding") if isinstance(row, dict) else row.outstanding
        ),
        "count": int(row.get("count") if isinstance(row, dict) else row.count or 0),
    }
