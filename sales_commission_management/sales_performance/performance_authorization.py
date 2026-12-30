"""Centralized authorization policy for Sales Performance (B2.4.2.1)."""

from __future__ import annotations

import frappe
from frappe import _


FULL_ROLES = {"System Manager"}
READ_ROLES = {"System Manager", "Sales Performance Manager", "Sales Performance User",
              "Commission Manager", "Accounts Manager"}
PORTFOLIO_ROLES = {"Commission Manager", "Accounts Manager"}
MIGRATION_ROLES = {"System Manager"}


def user_roles(user=None):
    user = user or frappe.session.user
    return set(frappe.get_roles(user))


def is_full(user=None):
    return bool(user_roles(user) & FULL_ROLES)


def is_portfolio(user=None):
    return bool(user_roles(user) & PORTFOLIO_ROLES)


def can_read(user=None):
    return bool(user_roles(user) & READ_ROLES)


def can_create_snapshot(user=None):
    return bool(user_roles(user) & {"System Manager", "Sales Performance Manager"})


def can_review_snapshot(user=None):
    return bool(user_roles(user) & {"System Manager", "Sales Performance Manager"})


def can_submit_snapshot(user=None, doc=None):
    roles = user_roles(user)
    if not (roles & {"System Manager", "Sales Performance Manager"}):
        return False
    if doc is not None and getattr(doc, "reviewed_by", None) == (user or frappe.session.user):
        return False
    return True


def can_cancel_snapshot(user=None):
    return bool(user_roles(user) & {"System Manager", "Sales Performance Manager"})


def can_revoke_snapshot(user=None):
    return bool(user_roles(user) & {"System Manager", "Sales Performance Manager"})


def can_migrate(user=None):
    return bool(user_roles(user) & MIGRATION_ROLES)


def can_rebuild_projection(user=None):
    return bool(user_roles(user) & {"System Manager", "Sales Performance Manager"})


def can_measure(user=None):
    return bool(user_roles(user) & READ_ROLES)


def assert_read(user=None):
    if not can_read(user):
        frappe.throw(_("Not permitted to read Sales Performance data."), frappe.PermissionError)


def assert_create_snapshot(user=None):
    if not can_create_snapshot(user):
        frappe.throw(_("Not permitted to create Performance Achievement Snapshots."), frappe.PermissionError)


def assert_review_snapshot(user=None):
    if not can_review_snapshot(user):
        frappe.throw(_("Not permitted to review Performance Achievement Snapshots."), frappe.PermissionError)


def assert_submit_snapshot(user=None, doc=None):
    if not can_submit_snapshot(user, doc):
        if doc is not None and getattr(doc, "reviewed_by", None) == (user or frappe.session.user):
            frappe.throw(_("The reviewer cannot submit their own Performance Achievement Snapshot."), frappe.PermissionError)
        frappe.throw(_("Not permitted to submit Performance Achievement Snapshots."), frappe.PermissionError)


def assert_cancel_snapshot(user=None):
    if not can_cancel_snapshot(user):
        frappe.throw(_("Not permitted to cancel Performance Achievement Snapshots."), frappe.PermissionError)


def assert_revoke_snapshot(user=None):
    if not can_revoke_snapshot(user):
        frappe.throw(_("Not permitted to revoke Performance Achievement Snapshots."), frappe.PermissionError)


def assert_migrate(user=None):
    if not can_migrate(user):
        frappe.throw(_("Not permitted to run Performance Achievement migrations."), frappe.PermissionError)


def assert_rebuild(user=None):
    if not can_rebuild_projection(user):
        frappe.throw(_("Not permitted to rebuild Performance Achievements."), frappe.PermissionError)


def assert_measure(user=None):
    if not can_measure(user):
        frappe.throw(_("Not permitted to measure Performance Targets."), frappe.PermissionError)


def _portfolio_companies(user):
    """Derive companies a portfolio user may access from User Permission records.

    Returns a set of company names.  Empty set means no access (fail-closed).
    Never returns None.
    """
    user = user or frappe.session.user
    rows = frappe.get_all(
        "User Permission",
        filters={"user": user, "allow": "Company"},
        fields=["for_value", "apply_to_all_doctypes", "applicable_for"],
    )
    companies = set()
    for r in rows:
        applies = r.get("apply_to_all_doctypes") or (r.get("applicable_for") in (None, "", "Performance Target"))
        if applies:
            companies.add(r.get("for_value"))
    return companies


def _manager_scope(user):
    """Resolve Sales Performance Manager's scope as set of (company, sales_person).

    Returns a set of (company, sales_person) tuples.  Empty set means no access.
    """
    try:
        from sales_commission_management.sales_commission_management.permissions import get_visible_scope
        scope = get_visible_scope(user)
    except Exception:
        return set()
    result = set()
    own = scope.get("own")
    if own:
        # own is a sales person name; resolve company from targets
        result.add(("__any__", own))
    for (company, owner) in (scope.get("team") or set()):
        result.add((company, owner))
    return result


def authorized_targets(user=None, company=None):
    """Return the list of Performance Target names the user may access.

    Uses frappe.get_list (permission-aware).  Portfolio roles are scoped.
    Deny (empty list) when no authorized scope can be established.
    """
    user = user or frappe.session.user
    roles = user_roles(user)

    if user == "Administrator" or "System Manager" in roles:
        filters = {}
        if company:
            filters["company"] = company
        return frappe.get_list("Performance Target", filters=filters, pluck="name")

    if "Sales Performance Manager" in roles:
        scope = _manager_scope(user)
        if not scope:
            return []
        # Build target filters from scope.
        # Scope contains (company, sales_person) pairs.  Filter targets whose
        # (company, target_owner) matches one of the authorized pairs.
        all_targets = frappe.get_list(
            "Performance Target",
            filters={"owner_type": "Sales Person"} if True else {},
            fields=["name", "company", "target_owner"],
            limit_page_length=0,
        )
        allowed = set()
        for t in all_targets:
            tcompany = t.get("company") if isinstance(t, dict) else getattr(t, "company", None)
            towner = t.get("target_owner") if isinstance(t, dict) else getattr(t, "target_owner", None)
            for (sc, so) in scope:
                if sc == "__any__" or sc == tcompany:
                    if so == towner:
                        allowed.add(t.get("name") if isinstance(t, dict) else getattr(t, "name", None))
        # Company filter: deny if the requested company is not authorized.
        authorized_companies = {s[0] for s in scope if s[0] != "__any__"}
        has_any = "__any__" in {s[0] for s in scope}
        if company and not has_any and company not in authorized_companies:
            return []
        # Filter allowed targets by company if requested.
        if company:
            company_allowed = set()
            for t in all_targets:
                tname = t.get("name") if isinstance(t, dict) else getattr(t, "name", None)
                tcompany = t.get("company") if isinstance(t, dict) else getattr(t, "company", None)
                if tname in allowed and tcompany == company:
                    company_allowed.add(tname)
            return list(company_allowed)
        return list(allowed)

    if "Sales Performance User" in roles:
        from sales_commission_management.sales_commission_management.permissions import get_user_sales_person
        own = get_user_sales_person(user)
        if not own:
            return []
        filters = {"owner_type": "Sales Person", "target_owner": own}
        if company:
            filters["company"] = company
        return frappe.get_list("Performance Target", filters=filters, pluck="name")

    if roles & PORTFOLIO_ROLES:
        permitted_companies = _portfolio_companies(user)
        if not permitted_companies:
            return []
        if company and company not in permitted_companies:
            return []
        filters = {"company": ["in", list(permitted_companies)]}
        if company:
            filters = {"company": company}
        return frappe.get_list("Performance Target", filters=filters, pluck="name")

    return []


def assert_target_access(user, target_name, ptype="read"):
    """Enforce document-level access to a Performance Target."""
    if user == "Administrator" or "System Manager" in user_roles(user):
        return
    allowed = authorized_targets(user)
    if target_name not in allowed:
        frappe.throw(_("Not permitted to access Performance Target {0}.").format(target_name), frappe.PermissionError)


# ---------------------------------------------------------------------------
# Row-level permission helpers for Performance DocTypes.
# ---------------------------------------------------------------------------


def _escape_list(values):
    return ", ".join(frappe.db.escape(v) for v in (values or []))


def performance_target_query_conditions(user=None):
    """SQL condition for Performance Target list access (fail-closed)."""
    user = user or frappe.session.user
    roles = user_roles(user)
    if user == "Administrator" or "System Manager" in roles:
        return ""
    if "Sales Performance Manager" in roles:
        scope = _manager_scope(user)
        if not scope:
            return "1=0"
        parts = []
        for (company, owner) in scope:
            if company == "__any__":
                parts.append("`tabPerformance Target`.`target_owner` = %s" % frappe.db.escape(owner))
            else:
                parts.append(
                    "(`tabPerformance Target`.`company` = %s AND `tabPerformance Target`.`target_owner` = %s)"
                    % (frappe.db.escape(company), frappe.db.escape(owner))
                )
        # Company user permissions for portfolio roles are handled below; managers
        # also get their portfolio companies if applicable.
        if roles & PORTFOLIO_ROLES:
            companies = _portfolio_companies(user)
            if companies:
                parts.append("`tabPerformance Target`.`company` IN (%s)" % _escape_list(companies))
        if not parts:
            return "1=0"
        return "(" + " OR ".join(parts) + ")"
    if "Sales Performance User" in roles:
        own = None
        try:
            from sales_commission_management.sales_commission_management.permissions import get_user_sales_person
            own = get_user_sales_person(user)
        except Exception:
            own = None
        if not own:
            return "1=0"
        return "`tabPerformance Target`.`target_owner` = %s" % frappe.db.escape(own)
    if roles & PORTFOLIO_ROLES:
        companies = _portfolio_companies(user)
        if not companies:
            return "1=0"
        return "`tabPerformance Target`.`company` IN (%s)" % _escape_list(companies)
    return "1=0"


def _performance_target_scope_allows(user, doc):
    """Pure scope predicate for a Performance Target document.

    Does not call frappe.has_permission or query Performance Target, so it is
    safe to invoke from the Performance Target has_permission hook without
    recursion.
    """
    user = user or frappe.session.user
    roles = user_roles(user)
    if user == "Administrator" or "System Manager" in roles:
        return True
    company = doc.get("company") if hasattr(doc, "get") else None
    owner = doc.get("target_owner") if hasattr(doc, "get") else None
    owner_type = doc.get("owner_type") if hasattr(doc, "get") else None
    if "Sales Performance User" in roles:
        own = None
        try:
            from sales_commission_management.sales_commission_management.permissions import get_user_sales_person
            own = get_user_sales_person(user)
        except Exception:
            own = None
        if not own:
            return False
        return owner_type == "Sales Person" and owner == own
    if "Sales Performance Manager" in roles:
        scope = _manager_scope(user)
        if not scope:
            return False
        for (sc, so) in scope:
            if sc == "__any__" or sc == company:
                if so == owner:
                    return True
        # Portfolio companies also count for managers holding them.
        if roles & PORTFOLIO_ROLES:
            companies = _portfolio_companies(user)
            if company and company in companies:
                return True
        return False
    if roles & PORTFOLIO_ROLES:
        companies = _portfolio_companies(user)
        if not companies:
            return False
        return bool(company and company in companies)
    return False


def performance_target_has_permission(doc, ptype="read", user=None):
    user = user or frappe.session.user
    roles = user_roles(user)
    if user == "Administrator" or "System Manager" in roles:
        return True
    # Pure scope check (no frappe.has_permission / no Performance Target query)
    # to avoid recursion through the registered has_permission hook.
    return _performance_target_scope_allows(user, doc)


def _authorized_target_names_for_user(user):
    """Return authorized Performance Target names without recursion concerns.

    Uses authorized_targets() (queries Performance Target, but with our query
    conditions applied; safe because this is called from has_permission of
    *other* doctypes, not Performance Target itself).
    """
    try:
        return set(authorized_targets(user))
    except Exception:
        return set()


def performance_achievement_query_conditions(user=None):
    user = user or frappe.session.user
    roles = user_roles(user)
    if user == "Administrator" or "System Manager" in roles:
        return ""
    allowed = _authorized_target_names_for_user(user)
    if not allowed:
        return "1=0"
    return "`tabPerformance Achievement`.`performance_target` IN (%s)" % _escape_list(allowed)


def performance_achievement_has_permission(doc, ptype="read", user=None):
    user = user or frappe.session.user
    roles = user_roles(user)
    if user == "Administrator" or "System Manager" in roles:
        return True
    target = doc.get("performance_target") if hasattr(doc, "get") else None
    if not target:
        return False
    try:
        assert_target_access(user, target, ptype)
        return True
    except frappe.PermissionError:
        return False


def performance_snapshot_query_conditions(user=None):
    user = user or frappe.session.user
    roles = user_roles(user)
    if user == "Administrator" or "System Manager" in roles:
        return ""
    allowed = _authorized_target_names_for_user(user)
    if not allowed:
        return "1=0"
    return "`tabPerformance Achievement Snapshot`.`performance_target` IN (%s)" % _escape_list(allowed)


def performance_snapshot_has_permission(doc, ptype="read", user=None):
    user = user or frappe.session.user
    roles = user_roles(user)
    if user == "Administrator" or "System Manager" in roles:
        return True
    target = doc.get("performance_target") if hasattr(doc, "get") else None
    if not target:
        return False
    try:
        assert_target_access(user, target, ptype)
        return True
    except frappe.PermissionError:
        return False


def performance_progress_event_query_conditions(user=None):
    user = user or frappe.session.user
    roles = user_roles(user)
    if user == "Administrator" or "System Manager" in roles:
        return ""
    allowed = _authorized_target_names_for_user(user)
    if not allowed:
        return "1=0"
    return "`tabPerformance Target Progress Event`.`performance_target` IN (%s)" % _escape_list(allowed)


def performance_progress_event_has_permission(doc, ptype="read", user=None):
    user = user or frappe.session.user
    roles = user_roles(user)
    if user == "Administrator" or "System Manager" in roles:
        return True
    target = doc.get("performance_target") if hasattr(doc, "get") else None
    if not target:
        return False
    try:
        assert_target_access(user, target, ptype)
        return True
    except frappe.PermissionError:
        return False


def performance_plan_query_conditions(user=None):
    user = user or frappe.session.user
    roles = user_roles(user)
    if user == "Administrator" or "System Manager" in roles:
        return ""
    if roles & PORTFOLIO_ROLES:
        companies = _portfolio_companies(user)
        if not companies:
            return "1=0"
        return "`tabPerformance Plan`.`company` IN (%s)" % _escape_list(companies)
    # Restricted seller/manager roles see only their company's plans.
    own_company = None
    try:
        own_company = frappe.db.get_value("User", user, "default_company") or None
    except Exception:
        own_company = None
    if not own_company:
        # Fall back to all companies the user can read.
        return "1=0"
    return "`tabPerformance Plan`.`company` = %s" % frappe.db.escape(own_company)


def performance_plan_has_permission(doc, ptype="read", user=None):
    user = user or frappe.session.user
    roles = user_roles(user)
    if user == "Administrator" or "System Manager" in roles:
        return True
    if roles & PORTFOLIO_ROLES:
        companies = _portfolio_companies(user)
        company = doc.get("company") if hasattr(doc, "get") else None
        return bool(company and company in companies)
    # Restricted roles: allow only their default company.
    own_company = None
    try:
        own_company = frappe.db.get_value("User", user, "default_company") or None
    except Exception:
        own_company = None
    company = doc.get("company") if hasattr(doc, "get") else None
    return bool(company and own_company and company == own_company)


def performance_plan_version_query_conditions(user=None):
    user = user or frappe.session.user
    roles = user_roles(user)
    if user == "Administrator" or "System Manager" in roles:
        return ""
    # Plan Version links to Performance Plan; filter by plan's company.
    if roles & PORTFOLIO_ROLES:
        companies = _portfolio_companies(user)
        if not companies:
            return "1=0"
        return ("`tabPerformance Plan Version`.`plan` IN ("
                "SELECT name FROM `tabPerformance Plan` WHERE company IN (%s))" % _escape_list(companies))
    own_company = None
    try:
        own_company = frappe.db.get_value("User", user, "default_company") or None
    except Exception:
        own_company = None
    if not own_company:
        return "1=0"
    return ("`tabPerformance Plan Version`.`plan` IN ("
            "SELECT name FROM `tabPerformance Plan` WHERE company = %s)" % frappe.db.escape(own_company))


def performance_plan_version_has_permission(doc, ptype="read", user=None):
    user = user or frappe.session.user
    roles = user_roles(user)
    if user == "Administrator" or "System Manager" in roles:
        return True
    plan = doc.get("plan") if hasattr(doc, "get") else None
    if not plan:
        return False
    try:
        plan_company = frappe.db.get_value("Performance Plan", plan, "company")
    except Exception:
        return False
    if roles & PORTFOLIO_ROLES:
        return plan_company in (_portfolio_companies(user) or set())
    own_company = None
    try:
        own_company = frappe.db.get_value("User", user, "default_company") or None
    except Exception:
        own_company = None
    return bool(plan_company and own_company and plan_company == own_company)


def quota_distribution_query_conditions(user=None):
    user = user or frappe.session.user
    roles = user_roles(user)
    if user == "Administrator" or "System Manager" in roles:
        return ""
    allowed = _authorized_target_names_for_user(user)
    if allowed:
        return "`tabQuota Distribution`.`parent_target` IN (%s)" % _escape_list(allowed)
    if roles & PORTFOLIO_ROLES:
        companies = _portfolio_companies(user)
        if not companies:
            return "1=0"
        return "`tabQuota Distribution`.`company` IN (%s)" % _escape_list(companies)
    return "1=0"


def quota_distribution_has_permission(doc, ptype="read", user=None):
    user = user or frappe.session.user
    roles = user_roles(user)
    if user == "Administrator" or "System Manager" in roles:
        return True
    parent_target = doc.get("parent_target") if hasattr(doc, "get") else None
    if parent_target:
        try:
            assert_target_access(user, parent_target, ptype)
            return True
        except frappe.PermissionError:
            return False
    company = doc.get("company") if hasattr(doc, "get") else None
    if company and roles & PORTFOLIO_ROLES:
        return company in (_portfolio_companies(user) or set())
    return False


def performance_measurement_run_query_conditions(user=None):
    user = user or frappe.session.user
    roles = user_roles(user)
    if user == "Administrator" or "System Manager" in roles:
        return ""
    if roles & PORTFOLIO_ROLES:
        companies = _portfolio_companies(user)
        if not companies:
            return "1=0"
        return "`tabPerformance Measurement Run`.`company` IN (%s)" % _escape_list(companies)
    own_company = None
    try:
        own_company = frappe.db.get_value("User", user, "default_company") or None
    except Exception:
        own_company = None
    if not own_company:
        return "1=0"
    return "`tabPerformance Measurement Run`.`company` = %s" % frappe.db.escape(own_company)


def performance_measurement_run_has_permission(doc, ptype="read", user=None):
    user = user or frappe.session.user
    roles = user_roles(user)
    if user == "Administrator" or "System Manager" in roles:
        return True
    company = doc.get("company") if hasattr(doc, "get") else None
    if not company:
        return False
    if roles & PORTFOLIO_ROLES:
        return company in (_portfolio_companies(user) or set())
    own_company = None
    try:
        own_company = frappe.db.get_value("User", user, "default_company") or None
    except Exception:
        own_company = None
    return bool(own_company and company == own_company)
