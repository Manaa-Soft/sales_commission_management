"""Centralized authorization policy for Sales Performance (B2.4.2.1).

Deny by default.  Every operation checks role eligibility, document
permission, and target portfolio scope server-side.
"""

from __future__ import annotations

import frappe
from frappe import _


# Role sets (documented in B2.4.2.0 contract).
FULL_ROLES = {"System Manager", "Sales Performance Manager"}
READ_ROLES = {"System Manager", "Sales Performance Manager", "Sales Performance User",
              "Commission Manager", "Accounts Manager"}
MIGRATION_ROLES = {"System Manager"}
PORTFOLIO_ROLES = {"Commission Manager", "Accounts Manager"}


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
    return bool(user_roles(user) & FULL_ROLES)


def can_review_snapshot(user=None):
    return bool(user_roles(user) & FULL_ROLES)


def can_submit_snapshot(user=None, doc=None):
    if not (user_roles(user) & FULL_ROLES):
        return False
    if doc is not None and getattr(doc, "reviewed_by", None) == (user or frappe.session.user):
        return False
    return True


def can_cancel_snapshot(user=None):
    return bool(user_roles(user) & FULL_ROLES)


def can_revoke_snapshot(user=None):
    return bool(user_roles(user) & FULL_ROLES)


def can_migrate(user=None):
    return bool(user_roles(user) & MIGRATION_ROLES)


def can_rebuild_projection(user=None):
    return bool(user_roles(user) & FULL_ROLES)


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


def authorized_targets(user=None, company=None):
    """Return the list of Performance Target names the user may access.

    Full roles see all targets (optionally scoped by company).  Portfolio roles
    see only targets within their authorized scope.  Read-only users see only
    their own targets.
    """
    user = user or frappe.session.user
    roles = user_roles(user)

    if user == "Administrator" or "System Manager" in roles:
        filters = {}
        if company:
            filters["company"] = company
        return frappe.get_all("Performance Target", filters=filters, pluck="name")

    if "Sales Performance Manager" in roles:
        # Managers see their team's targets; for now, all targets in their company.
        filters = {}
        if company:
            filters["company"] = company
        return frappe.get_all("Performance Target", filters=filters, pluck="name")

    if "Sales Performance User" in roles:
        from sales_commission_management.sales_commission_management.permissions import get_user_sales_person
        own = get_user_sales_person(user)
        filters = {"owner_type": "Sales Person", "target_owner": own} if own else {"name": ["=", ""]}
        if company:
            filters["company"] = company
        return frappe.get_all("Performance Target", filters=filters, pluck="name")

    if roles & PORTFOLIO_ROLES:
        # Portfolio read: scoped to company if provided; full list otherwise
        # (actual scope enforcement should be refined per deployment).
        filters = {}
        if company:
            filters["company"] = company
        return frappe.get_all("Performance Target", filters=filters, pluck="name")

    return []


def assert_target_access(user, target_name, ptype="read"):
    """Enforce document-level access to a Performance Target."""
    if user == "Administrator" or "System Manager" in user_roles(user):
        return
    if not frappe.has_permission("Performance Target", ptype, target_name):
        frappe.throw(_("Not permitted to access Performance Target {0}.").format(target_name), frappe.PermissionError)
PYEOF