"""Performance Metric Policy: a version-specific measurement policy row.

This is not a reusable global metric master. Each row belongs to one
Performance Plan Version and is frozen with that version's hash.
"""

from frappe.model.document import Document


class PerformanceMetricPolicy(Document):
    pass
