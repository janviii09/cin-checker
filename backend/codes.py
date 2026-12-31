"""Lookup tables for CIN state and company-class codes.

These tables are NOT exhaustive. A missing code must produce a warning, never a
rejection, because MCA adds codes over time.

Source for both tables, checked 2026-12-31 (a secondary source, not MCA itself):
https://www.falconebiz.com/blogs/cin-number-meaning-format-and-state-codes-explained.html
"""

STATE_CODES: dict[str, str] = {
    "AN": "Andaman and Nicobar Islands",
    "AP": "Andhra Pradesh",
    "AR": "Arunachal Pradesh",
    "AS": "Assam",
    "BR": "Bihar",
    "CH": "Chandigarh",
    "CT": "Chhattisgarh",
    "DN": "Dadra and Nagar Haveli",
    "DD": "Daman and Diu",
    "DL": "Delhi",
    "DC": "Delhi",  # ROC Delhi-II, from 2026-02-16
    "GA": "Goa",
    "GJ": "Gujarat",
    "HR": "Haryana",
    "HP": "Himachal Pradesh",
    "JK": "Jammu and Kashmir",
    "JH": "Jharkhand",
    "KA": "Karnataka",
    "KL": "Kerala",
    "LH": "Ladakh",
    "LD": "Lakshadweep",
    "MP": "Madhya Pradesh",
    "MH": "Maharashtra",
    "PN": "Maharashtra",  # ROC Pune
    "MR": "Maharashtra",  # ROC Mumbai-II, from 2026-02-16
    "ME": "Maharashtra",  # ROC Nagpur, from 2026-02-16
    "MN": "Manipur",
    "ML": "Meghalaya",
    "MZ": "Mizoram",
    "NL": "Nagaland",
    "OD": "Odisha",
    "OR": "Odisha",  # older companies
    "PY": "Puducherry",
    "PB": "Punjab",
    "RJ": "Rajasthan",
    "SK": "Sikkim",
    "TN": "Tamil Nadu",
    "TZ": "Tamil Nadu",  # ROC Coimbatore
    "TS": "Telangana",
    "TG": "Telangana",  # older companies
    "TR": "Tripura",
    "UP": "Uttar Pradesh",
    "UW": "Uttar Pradesh",  # ROC Uttar Pradesh-II, from 2026-02-16
    "UT": "Uttarakhand",
    "UR": "Uttarakhand",  # older companies
    "WB": "West Bengal",
    "WR": "West Bengal",  # ROC Kolkata-II, from 2026-02-16
}

COMPANY_CLASSES: dict[str, str] = {
    "PTC": "Private limited company",
    "PLC": "Public limited company",
    "OPC": "One Person Company",
    "NPL": "Not-for-profit company (Section 8)",
    "FTC": "Private company, subsidiary of a foreign company",
    # Sources disagree on FLC: "subsidiary of a foreign company" or "financial
    # lease company". Both agree that it is public, so the label says only that.
    "FLC": "Public limited company (FLC)",
    "GOI": "Company owned by the Government of India",
    "SGC": "Company owned by a State Government",
    "GAP": "Public company limited by guarantee",
    "GAT": "Private company limited by guarantee",
    "ULL": "Public company with unlimited liability",
    "ULT": "Private company with unlimited liability",
}
