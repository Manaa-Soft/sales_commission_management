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
    if not frappe.has_permission("Performance Target", ptype, target_name):
        frappe.throw(_("Not permitted to access Performance Target {0}.").format(target_name), frappe.PermissionError)
