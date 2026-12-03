"""SAM.gov and USAspending name the same agencies differently. Map them in code, not in a prompt.

SAM.gov notices carry `fullParentPathName`, whose first part is the department in SAM's own
style ("VETERANS AFFAIRS, DEPARTMENT OF"). USAspending filters need its top-tier name
("Department of Veterans Affairs"). Unknown names map to None, which means "all agencies":
less specific evidence, but never another agency's.
"""

SAM_TO_USASPENDING = {
    "AGRICULTURE, DEPARTMENT OF": "Department of Agriculture",
    "COMMERCE, DEPARTMENT OF": "Department of Commerce",
    "DEPT OF DEFENSE": "Department of Defense",
    "EDUCATION, DEPARTMENT OF": "Department of Education",
    "ENERGY, DEPARTMENT OF": "Department of Energy",
    "HEALTH AND HUMAN SERVICES, DEPARTMENT OF": "Department of Health and Human Services",
    "HOMELAND SECURITY, DEPARTMENT OF": "Department of Homeland Security",
    "HOUSING AND URBAN DEVELOPMENT, DEPARTMENT OF": "Department of Housing and Urban Development",
    "INTERIOR, DEPARTMENT OF THE": "Department of the Interior",
    "JUSTICE, DEPARTMENT OF": "Department of Justice",
    "LABOR, DEPARTMENT OF": "Department of Labor",
    "STATE, DEPARTMENT OF": "Department of State",
    "TRANSPORTATION, DEPARTMENT OF": "Department of Transportation",
    "TREASURY, DEPARTMENT OF THE": "Department of the Treasury",
    "VETERANS AFFAIRS, DEPARTMENT OF": "Department of Veterans Affairs",
    "ENVIRONMENTAL PROTECTION AGENCY": "Environmental Protection Agency",
    "FEDERAL DEPOSIT INSURANCE CORPORATION": "Federal Deposit Insurance Corporation",
    "GENERAL SERVICES ADMINISTRATION": "General Services Administration",
    "NATIONAL AERONAUTICS AND SPACE ADMINISTRATION": "National Aeronautics and Space Administration",
    "OFFICE OF PERSONNEL MANAGEMENT": "Office of Personnel Management",
    "SECURITIES AND EXCHANGE COMMISSION": "Securities and Exchange Commission",
    "SMALL BUSINESS ADMINISTRATION": "Small Business Administration",
    "SOCIAL SECURITY ADMINISTRATION": "Social Security Administration",
}


def usaspending_agency(sam_agency: str | None) -> str | None:
    """USAspending top-tier name for a SAM.gov department name, or None if unknown."""
    if not sam_agency:
        return None
    return SAM_TO_USASPENDING.get(sam_agency.strip().upper())
