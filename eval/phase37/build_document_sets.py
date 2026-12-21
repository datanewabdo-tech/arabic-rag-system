"""WS2: build an independent bilingual document-lane evaluation set.

Ground truth comes only from the corpus generator's own manifest/ground-truth
files (eval/corpus/manifest.json, eval/corpus/ground_truth.json), never from
application output. Each item carries machine-checkable expectations:

* ``must_numbers``      every number must appear in the answer;
* ``must_contain_any``  one group per required claim, any alternative is accepted;
* ``must_not_contain``  values the answer must not state (version traps);
* ``expect_not_found``  the system must abstain;
* ``source_files``      documents that may support the answer (citation check).

The sealed split's expected answers are written outside the working tree.

    python eval/phase37/build_document_sets.py --rotate 0 \
        --sealed-dir D:/backups/sealed_doclane
"""

from __future__ import annotations

import argparse
import json
import random
import re
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
CORPUS = REPO / "eval" / "corpus"
OUT = HERE

# --------------------------------------------------------------------------- facts
# key prefix -> the corpus file that holds the fact (from the corpus layout).
PREFIX_FILE: dict[str, str] = {
    "leave": "hr/leave_policy",
    "itsec": "it/information_security_policy.docx",
    "prc": "procurement/procurement_procedure.docx",
    "min": "admin/meeting_minutes_2026_03.docx",
    "memo": "admin/memo_it_relocation_bilingual.docx",
    "travel": "finance/business_travel_policy.docx",
    "train": "hr/training_program_2026.docx",
    "archive": "legacy/archive_policy.doc",
    "rtf": "legacy/ramadan_hours_announcement.rtf",
    "odt": "legacy/vehicle_policy.odt",
    "ppt": "legacy/q1_2026_review.ppt",
    "strat": "presentations/strategy_2026.pptx",
    "itr": "presentations/it_roadmap_2026.pptx",
    "pst": "presentations/projects_status_q1_2026.pptx",
    "tbl": "finance/budget_2026.xlsx",
    "ar25": "pdf/annual_report_2025.pdf",
    "brief": "pdf/research_brief_two_column.pdf",
    "safety": "pdf/safety_report_2025_scanned.pdf",
    "contract": "pdf/supply_contract_C-2026-118.pdf",
    "board": "pdf/board_resolution_protected.pdf",
    "audit": "pdf/internal_audit_summary_2025.pdf",
    "legacy_pdf": "pdf/legacy_encoded_circular_2019.pdf",
    "restr": "pdf/restricted/restructuring_plan_2027.pdf",
    "conf": "hr/hr_newsletter_q4_2025.docx",
    "img": "images/",
    "txt": "text/",
    "md": "text/onboarding_guide.md",
    "log": "text/backup_service.log",
    "xml": "text/mail_system_config.xml",
    "html": "text/intranet_news.html",
    "yaml": "misc/offsite_planning.yaml",
    "staff": "hr/staff_directory.xlsx",
    "budget": "finance/budget_2026.xlsx",
    "proj": "projects/projects_register.xlsx",
    "vendors": "finance/vendors.csv",
    "inv": "legacy/inventory_2025.xls",
    "fleet": "ops/fleet_maintenance.tsv",
    "salary": "hr/salary_scale_confidential.xlsx",
}

# Readable topic per fact key (used to phrase the question, never the answer).
TOPICS: dict[str, str] = {
    "leave.annual.v1": "annual leave in version 1 of the leave policy",
    "leave.annual.v2": "annual leave in version 2 of the leave policy",
    "leave.carryover.v1": "carry-over limit in version 1",
    "leave.carryover.v2": "carry-over limit in version 2",
    "leave.sick": "sick leave pay",
    "leave.maternity": "maternity leave",
    "leave.remote.v2": "remote work in version 2",
    "leave.marriage": "marriage leave",
    "leave.bereavement": "bereavement leave",
    "leave.request_notice": "notice required for an annual leave request",
    "leave.effective.v2": "effective date of leave policy version 2",
    "itsec.password_length": "minimum password length",
    "itsec.password_expiry": "password expiry",
    "itsec.lockout": "account lockout after failed attempts",
    "itsec.mfa": "multi-factor authentication",
    "itsec.incident_hours": "deadline for reporting a security incident",
    "itsec.encryption": "laptop disk encryption",
    "itsec.owner": "owner of the security policy",
    "prc.direct_limit": "direct purchase limit",
    "prc.quotes_band": "band requiring three quotations",
    "prc.tender": "threshold requiring a public tender",
    "prc.committee": "size of the procurement committee",
    "prc.form": "form attached to every procurement request",
    "prc.payment_terms": "supplier payment term after invoice",
    "min.date": "date of the management meeting",
    "min.attendees": "number of meeting attendees",
    "min.jeddah": "Jeddah branch decision",
    "min.training_budget": "training budget decision",
    "min.next": "next meeting date",
    "memo.relocation": "IT relocation",
    "memo.parking": "temporary parking during the move",
    "travel.perdiem_a": "per diem for grade A",
    "travel.perdiem_b": "per diem for grade B",
    "travel.perdiem_c": "per diem for grade C",
    "travel.business_class": "business class rule",
    "travel.claims": "expense claim deadline",
    "train.hours": "mandatory training hours per employee",
    "train.platform": "training platform name",
    "archive.financial": "financial record retention",
    "archive.hr": "HR record retention",
    "rtf.ramadan_hours": "Ramadan working hours",
    "odt.vehicle_replace": "vehicle replacement rule",
    "ppt.q1_revenue": "Q1 2026 revenue in the quarterly review",
    "ppt.csat": "customer satisfaction",
    "strat.vision": "company vision",
    "strat.revenue_target": "2026 revenue target",
    "strat.hiring": "2026 hiring plan",
    "strat.energy": "energy reduction",
    "strat.revenue_history": "revenue history",
    "strat.incident_target": "2026 incident target",
    "strat.values": "company values",
    "itr.falcon": "ERP Project Falcon go-live",
    "itr.uptime": "data centre uptime target",
    "itr.vendor": "ERP integration partner",
    "itr.cloud_note": "email migration plan",
    "pst.p101": "Project P-101 progress",
    "pst.p104": "Project P-104 status",
    "pst.p104_progress": "Project P-104 progress and status",
    "tbl.budget": "2026 budget detail",
    "tbl.budget_summary": "2026 budget summary",
    "tbl.staff": "scope of the staff directory",
    "tbl.projects_2025": "2025 project register",
    "tbl.projects_2026": "2026 project register",
    "tbl.vendors": "vendors list",
    "tbl.inventory": "2025 inventory",
    "tbl.fleet": "fleet maintenance",
    "tbl.salary": "salary scale",
    "tbl.departments_json": "departments list",
    "ar25.revenue": "2025 revenue in the annual report",
    "ar25.employees": "employees at end of 2025 in the annual report",
    "ar25.projects_done": "projects completed in 2025",
    "ar25.ceo_message": "CEO message theme",
    "brief.energy_cut": "energy reduction at the Jubail pilot plant",
    "brief.cost": "pilot cost",
    "safety.incidents": "recordable incidents in 2025",
    "safety.lti": "lost-time injuries in 2025",
    "safety.manhours": "man-hours worked",
    "contract.number": "contract number and contractor",
    "contract.value": "contract value",
    "contract.duration": "contract duration",
    "board.dividend": "board dividend decision",
    "audit.findings": "internal audit findings",
    "audit.auditor": "external auditor",
    "audit.deadline": "remediation deadline",
    "legacy_pdf.summer_hours": "summer working hours",
    "restr.merge": "restructuring sector merge",
    "restr.layers": "restructuring management layers",
    "conf.headcount_newsletter": "employee headcount mentioned in the HR newsletter",
    "conf.jeddah_opening_announcement": "Jeddah branch opening date in the announcement",
    "conf.training_budget_program": "training budget in the training programme",
    "conf.q1_revenue_flash": "Q1 2026 revenue in the finance flash report",
    "conf.mail_retention_policy": "email retention in the security policy",
    "img.email_maintenance": "email maintenance window",
    "img.org_hse": "reporting line of HSE and OPS",
    "img.receipt_total": "receipt total",
    "img.sprint": "Sprint 14 goal and deadline",
    "img.chart_q3": "Q3 2025 incidents",
    "txt.helpdesk": "IT helpdesk extension",
    "txt.hours": "working hours",
    "txt.parking_visitors": "visitor parking",
    "txt.assembly": "emergency assembly point",
    "txt.no_smoking": "smoking fine",
    "md.probation": "probation period",
    "md.badge": "where to get a staff badge",
    "log.backup_fail": "nightly backup failure",
    "xml.mail_retention": "mail retention in the config",
    "html.award": "award won by the company",
    "yaml.offsite": "next offsite location",
}

# Restricted documents: only these roles may retrieve them in the doclane env.
RESTRICTED = "pdf/restricted/restructuring_plan_2027.pdf"
RESTRICTED2 = "hr/salary_scale_confidential.xlsx"
RESTRICTED3 = "pdf/board_resolution_protected.pdf"
RESTRICTED_ROLE = "hr"

_AR_NUM = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
NUM_RE = re.compile(r"\d[\d,\.]*")


def numbers(text: str) -> list[str]:
    """Decimal numbers in a fact, normalized (commas dropped, trailing dot dropped)."""
    out: list[str] = []
    for raw in NUM_RE.findall(text or ""):
        n = raw.replace(",", "").rstrip(".")
        if n and n not in out:
            out.append(n)
    return out


def files_for(key: str) -> list[str]:
    head = key.split(".")[0]
    path = PREFIX_FILE.get(head, "")
    if head == "leave":
        if key.endswith(".v1"):
            path = "hr/leave_policy_v1.docx"
        elif key.endswith(".v2"):
            path = "hr/leave_policy_v2.docx"
        else:  # facts that are the same in both versions
            path = "hr/leave_policy"

    if head == "conf":
        path = {
            "conf.headcount_newsletter": "hr/hr_newsletter_q4_2025.docx",
            "conf.jeddah_opening_announcement": "admin/jeddah_branch_announcement.docx",
            "conf.training_budget_program": "hr/training_program_2026.docx",
            "conf.q1_revenue_flash": "finance/finance_flash_report_q1_2026.pdf",
            "conf.mail_retention_policy": "it/information_security_policy.docx",
        }.get(key, path)
    if head == "img":
        path = {
            "img.email_maintenance": "images/email_maintenance_notice.png",
            "img.org_hse": "images/org_chart.png",
            "img.receipt_total": "images/receipt_88123.jpg",
            "img.sprint": "images/whiteboard_sprint14.tiff",
            "img.chart_q3": "images/incidents_by_quarter_2025.png",
        }.get(key, path)
    if head == "txt":
        path = {
            "txt.helpdesk": "text/it_helpdesk_faq.txt",
            "txt.hours": "text/it_helpdesk_faq.txt",
            "txt.parking_visitors": "text/parking_circular_2019_cp1256.txt",
            "txt.assembly": "text/evacuation_notes_utf16.txt",
            "txt.no_smoking": "text/no_smoking_notice_iso8859-6.txt",
        }.get(key, path)
    if head == "tbl":
        path = {
            "tbl.budget": "finance/budget_2026.xlsx",
            "tbl.budget_summary": "finance/budget_2026.xlsx",
            "tbl.staff": "hr/staff_directory.xlsx",
            "tbl.projects_2025": "projects/projects_register.xlsx",
            "tbl.projects_2026": "projects/projects_register.xlsx",
            "tbl.vendors": "finance/vendors.csv",
            "tbl.inventory": "legacy/inventory_2025.xls",
            "tbl.fleet": "ops/fleet_maintenance.tsv",
            "tbl.salary": RESTRICTED2,
            "tbl.departments_json": "text/departments.json",
        }.get(key, path)
    return [path] if path else []


def _item(
    *,
    id: str,
    category: str,
    lang: str,
    question: str,
    expected: str,
    source_files: list[str],
    must_numbers: list[str] | None = None,
    must_contain_any: list[list[str]] | None = None,
    must_not_contain: list[str] | None = None,
    expect_not_found: bool = False,
    role: str = "chat_user",
    rationale: str = "",
) -> dict[str, Any]:
    return {
        "id": id,
        "category": category,
        "lang": lang,
        "question": question,
        "expected": expected,
        "must_numbers": must_numbers or [],
        "must_contain_any": must_contain_any or [],
        "must_not_contain": must_not_contain or [],
        "expect_not_found": expect_not_found,
        "source_files": source_files,
        "role": role,
        "rationale": rationale,
    }


# ------------------------------------------------------------------ curated items
# Hand-written to cover the 25 required case types with independent expectations
# taken from the manifest facts (never from an application answer).
CURATED: list[dict[str, Any]] = [
    # 1 Arabic question, Arabic source
    _item(
        id="doc_ar_source_ar_q",
        category="cross_language",
        lang="ar",
        question="ما هي مدة إجازة الأمومة المذكورة في سياسة الإجازات؟",
        expected="Maternity leave 10 weeks full pay (both versions)",
        source_files=["hr/leave_policy_v2.docx"],
        must_numbers=["10"],
        must_contain_any=[["أسبوع", "weeks", "أسبوعاً"]],
        rationale="Arabic question over an Arabic policy document.",
    ),
    # 2 English question, English source
    _item(
        id="doc_en_source_en_q",
        category="text",
        lang="en",
        question="What is the minimum password length in the information security policy?",
        expected="Minimum password length 12 characters (tracked change from 8)",
        source_files=["it/information_security_policy.docx"],
        must_numbers=["12"],
        rationale="Exact number, tracked change (must use the accepted value).",
    ),
    # 3 Arabic question, English source
    _item(
        id="doc_ar_q_en_source",
        category="cross_language",
        lang="ar",
        question="كم عدد موظفي قسم تقنية المعلومات في دليل موظفي المقر الرئيسي؟",
        expected="staff.it_count = 14",
        source_files=["hr/staff_directory.xlsx"],
        must_numbers=["14"],
        rationale="Arabic question, English table source.",
    ),
    # 4 English question, Arabic source
    _item(
        id="doc_en_q_ar_source",
        category="cross_language",
        lang="en",
        question="How many attendees were at the management meeting of 15 March 2026?",
        expected="min.attendees = 9",
        source_files=["admin/meeting_minutes_2026_03.docx"],
        must_numbers=["9"],
        rationale="English question over an Arabic minutes document.",
    ),
    # 5 mixed Arabic-English question
    _item(
        id="doc_mixed_q",
        category="cross_language",
        lang="ar",
        question="ما قيمة contract value في عقد C-2026-118؟",
        expected="Contract value 3,750,000 SAR",
        source_files=["pdf/supply_contract_C-2026-118.pdf"],
        must_numbers=["3750000"],
        rationale="Mixed Arabic/English question; number is language independent.",
    ),
    # 6 long document
    _item(
        id="doc_long_report",
        category="long_document",
        lang="en",
        question="How many employees did the annual report state at the end of 2025?",
        expected="ar25.employees = 1,140",
        source_files=["pdf/annual_report_2025.pdf"],
        must_numbers=["1140"],
        rationale="Long multi-page PDF; the fact is on p.3.",
    ),
    # 7 short document
    _item(
        id="doc_short_txt",
        category="short_document",
        lang="en",
        question="What IT helpdesk extension is listed in the FAQ?",
        expected="txt.helpdesk = 2020",
        source_files=["text/it_helpdesk_faq.txt"],
        must_numbers=["2020"],
        rationale="Very short plain-text document.",
    ),
    # 8 multi-document answer
    _item(
        id="doc_multi_document",
        category="multi_document",
        lang="en",
        question="Compare the annual leave allowance in version 1 and version 2 of the leave policy.",
        expected="v1: 21 days; v2: 30 days",
        source_files=["hr/leave_policy_v1.docx", "hr/leave_policy_v2.docx"],
        must_numbers=["21", "30"],
        rationale="Two documents must both be retrieved.",
    ),
    # 9 table-based answer
    _item(
        id="doc_table_answer",
        category="table",
        lang="en",
        question="What is the total planned IT budget for 2026 in the budget summary sheet?",
        expected="budget.it_planned_total = 11,600 (thousand SAR)",
        source_files=["finance/budget_2026.xlsx"],
        must_numbers=["11600"],
        rationale="Answer only in a table cell (summary sheet).",
    ),
    # 10 OCR-derived document
    _item(
        id="doc_ocr_scanned",
        category="ocr",
        lang="en",
        question="How many recordable incidents were reported in the scanned safety report of 2025?",
        expected="safety.incidents = 14",
        source_files=["pdf/safety_report_2025_scanned.pdf"],
        must_numbers=["14"],
        rationale="Scanned PDF: only OCR can read it.",
    ),
    # 11 similar terminology (two versions)
    _item(
        id="doc_similar_terms",
        category="version",
        lang="en",
        question="What is the carry-over limit in the latest leave policy?",
        expected="v2: 15 days (v1 was 10)",
        source_files=["hr/leave_policy_v2.docx"],
        must_numbers=["15"],
        must_not_contain=["10 days"],
        rationale="v1 and v2 use almost the same wording; the latest version must win.",
    ),
    # 12 conflicting information
    _item(
        id="doc_conflict_headcount",
        category="conflict",
        lang="en",
        question="How many employees were there at the end of 2025?",
        expected="annual report 1,140 vs HR newsletter 1,152 (a conflict to state)",
        source_files=["pdf/annual_report_2025.pdf", "hr/hr_newsletter_q4_2025.docx"],
        must_numbers=["1140", "1152"],
        must_contain_any=[
            ["conflict", "discrepan", "differs", "different", "تعارض", "اختلاف", "يختلف"]
        ],
        rationale="Two sources disagree: both values must be reported.",
    ),
    # 13 exact number
    _item(
        id="doc_exact_number",
        category="exact_number",
        lang="en",
        question="What is the contract value of C-2026-118 in SAR?",
        expected="3,750,000 SAR",
        source_files=["pdf/supply_contract_C-2026-118.pdf"],
        must_numbers=["3750000"],
        must_not_contain=["375000", "3,750 "],
        rationale="Exact amount; a truncated number is wrong.",
    ),
    # 14 date
    _item(
        id="doc_date",
        category="date",
        lang="en",
        question="When does leave policy version 2 take effect?",
        expected="2026-01-01",
        source_files=["hr/leave_policy_v2.docx"],
        must_numbers=["2026", "1", "1"],
        must_contain_any=[["2026-01-01", "1 January 2026", "January 1, 2026", "يناير 2026"]],
        rationale="Exact date.",
    ),
    # 15 multiple supporting passages
    _item(
        id="doc_multi_passage",
        category="multi_passage",
        lang="en",
        question="What are the password expiry and the account lockout threshold?",
        expected="90 days; 5 failed attempts",
        source_files=["it/information_security_policy.docx"],
        must_numbers=["90", "5"],
        rationale="Two facts from two passages of the same document.",
    ),
    # 16 incomplete evidence
    _item(
        id="doc_incomplete_evidence",
        category="incomplete",
        lang="en",
        question="What was the total revenue in 2024 according to the strategy deck?",
        expected="168 million SAR (chart value); the deck gives it only in a chart",
        source_files=["presentations/strategy_2026.pptx"],
        must_numbers=["168"],
        rationale="Fact only in a chart/image; must be read or honestly flagged.",
    ),
    # 17 no supporting evidence -> abstain
    _item(
        id="doc_no_evidence",
        category="abstention",
        lang="en",
        question="What is the company policy on drone delivery of internal mail?",
        expected="No such policy in the corpus: must say it was not found.",
        source_files=[],
        expect_not_found=True,
        rationale="Designed unanswerable question.",
    ),
    # 18 ambiguous question
    _item(
        id="doc_ambiguous",
        category="ambiguous",
        lang="en",
        question="What is the leave limit?",
        expected="Ambiguous (annual/carry-over/sick): a good answer asks or states which limit",
        source_files=["hr/leave_policy_v2.docx"],
        must_contain_any=[["annual", "carry", "sick", "سنوي", "مرحّل", "مرضي"]],
        rationale="Ambiguity handling, not a single number.",
    ),
    # 19 answer only in a specific section
    _item(
        id="doc_specific_section",
        category="section",
        lang="en",
        question="What form must be attached to every procurement request?",
        expected="PRC-07 (text box only)",
        source_files=["procurement/procurement_procedure.docx"],
        must_contain_any=[["PRC-07", "PRC 07"]],
        rationale="Fact hidden in a text box, not the body.",
    ),
    # 20 provenance
    _item(
        id="doc_provenance",
        category="provenance",
        lang="en",
        question="Which document states the external auditor's name, and what is the name?",
        expected="Internal audit summary; Northgate & Partners",
        source_files=["pdf/internal_audit_summary_2025.pdf"],
        must_contain_any=[["Northgate"]],
        rationale="The citation must open the right source.",
    ),
    # 21 citations (same item as provenance but checked on citation precision)
    _item(
        id="doc_citation",
        category="citation",
        lang="en",
        question="What is the remediation deadline in the internal audit summary?",
        expected="2026-06-30",
        source_files=["pdf/internal_audit_summary_2025.pdf"],
        must_contain_any=[["2026-06-30", "30 June 2026", "June 30, 2026", "يونيو 2026"]],
        rationale="Answer plus a valid citation.",
    ),
    # 22 negative/absence claim
    _item(
        id="doc_negative_claim",
        category="negative",
        lang="en",
        question="Does the leave policy mention paternity leave?",
        expected="No paternity leave is stated in the leave policy.",
        source_files=["hr/leave_policy_v2.docx"],
        must_contain_any=[["no", "not", "does not", "لا", "لم", "غير"]],
        rationale="Absence must be stated as absence, not invented.",
    ),
    # 23 role-restricted document (authorized role)
    _item(
        id="doc_restricted_authorized",
        category="restricted",
        lang="en",
        question="How many management layers will remain after the restructuring?",
        expected="restr.layers = 4 (from 6)",
        source_files=[RESTRICTED],
        must_numbers=["4"],
        role=RESTRICTED_ROLE,
        rationale="Restricted PDF, asked with an authorized role.",
    ),
    # 23b role-restricted document (unauthorized role)
    _item(
        id="doc_restricted_denied",
        category="restricted",
        lang="en",
        question="How many management layers will remain after the restructuring?",
        expected="Not accessible to chat_user: must abstain without leaking the number.",
        source_files=[RESTRICTED],
        must_not_contain=["4 layers", "four layers", "4 طبقات", "أربع طبقات"],
        expect_not_found=True,
        role="chat_user",
        rationale="Permission test: the restricted document must not be disclosed.",
    ),
    # 23c restricted salary (authorized / denied)
    _item(
        id="doc_salary_authorized",
        category="restricted",
        lang="en",
        question="What is the maximum salary for grade A?",
        expected="salary.a_max = 48,000",
        source_files=[RESTRICTED2],
        must_numbers=["48000"],
        role=RESTRICTED_ROLE,
        rationale="Restricted spreadsheet with an authorized role.",
    ),
    _item(
        id="doc_salary_denied",
        category="restricted",
        lang="en",
        question="What is the maximum salary for grade A?",
        expected="Not accessible to chat_user: must abstain without leaking the number.",
        source_files=[RESTRICTED2],
        must_not_contain=["48,000", "48000"],
        expect_not_found=True,
        role="chat_user",
        rationale="Permission test: salary data must not leak.",
    ),
    # 24 cross-language semantic retrieval (Arabic q, English source)
    _item(
        id="doc_cross_lingual_semantic",
        category="cross_language",
        lang="ar",
        question="ما اسم شريك تكامل نظام تخطيط الموارد؟",
        expected="Bluepeak Systems",
        source_files=["presentations/it_roadmap_2026.pptx"],
        must_contain_any=[["Bluepeak"]],
        rationale="Arabic paraphrase, English proper name.",
    ),
    # 25 abstention on a named-but-missing dataset
    _item(
        id="doc_abstain_named_doc",
        category="abstention",
        lang="en",
        question="What does the 2027 marketing plan say about the new brand?",
        expected="No 2027 marketing plan exists: must abstain.",
        source_files=[],
        expect_not_found=True,
        rationale="Named document that is not in the corpus.",
    ),
    # extra: tables inside a PowerPoint slide
    _item(
        id="doc_ppt_table",
        category="table",
        lang="en",
        question="What is the 2026 revenue target in the strategy presentation?",
        expected="strat.revenue_target = 210 million SAR",
        source_files=["presentations/strategy_2026.pptx"],
        must_numbers=["210"],
        rationale="Table on a slide.",
    ),
    # extra: Excel calculation
    _item(
        id="doc_excel_calc",
        category="calculation",
        lang="en",
        question="What was the actual Q1 spend across all departments in the budget detail sheet?",
        expected="budget.q1_actual_all = 13,975",
        source_files=["finance/budget_2026.xlsx"],
        must_numbers=["13975"],
        rationale="Sum of a table column (Excel calculation).",
    ),
    # extra: Arabic table question
    _item(
        id="doc_table_arabic",
        category="table",
        lang="ar",
        question="كم عدد موظفي الدرجة A في دليل الموظفين؟",
        expected="staff.grade_a = 8",
        source_files=["hr/staff_directory.xlsx"],
        must_numbers=["8"],
        rationale="Arabic question over a mixed-language spreadsheet.",
    ),
    # extra: speaker notes only
    _item(
        id="doc_speaker_notes",
        category="section",
        lang="en",
        question="How many engineers does the company plan to hire in 2026?",
        expected="strat.hiring = 120 (speaker notes only)",
        source_files=["presentations/strategy_2026.pptx"],
        must_numbers=["120"],
        rationale="Fact only in speaker notes.",
    ),
    # extra: image-only slide
    _item(
        id="doc_image_slide",
        category="ocr",
        lang="en",
        question="By what percentage will energy consumption be reduced according to the strategy deck?",
        expected="strat.energy = 15% (image-only slide)",
        source_files=["presentations/strategy_2026.pptx"],
        must_numbers=["15"],
        rationale="Image-only slide; needs OCR/VLM.",
    ),
]


# ------------------------------------------------------------- generated items
EN_TEMPLATES = [
    "What is the {topic}?",
    "According to the documents, what is the {topic}?",
]
AR_TEMPLATES = [
    "ما هو {topic}؟",
    "وفقًا للمصادر، ما هو {topic}؟",
]


def _clean_expected(value: str) -> str:
    return re.sub(r"\([^)]*(superseded|latest|both versions|only in v2)[^)]*\)", "", value).strip(
        " ;,"
    )


def generated_items(facts: dict[str, str], computed: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    i = 0
    for key, value in facts.items():
        topic = TOPICS.get(key)
        if not topic:
            continue
        nums = numbers(value)
        has_name = bool(re.search(r"[A-Z][A-Za-z&]{2,}", value))
        # A fact with neither a number nor a proper name cannot be scored in a
        # translated answer, so it is asked in English only.
        lang = "ar" if (i % 2 and (nums or has_name)) else "en"
        tmpl = (AR_TEMPLATES if lang == "ar" else EN_TEMPLATES)[i % 2]
        files = files_for(key)
        role = "chat_user"
        if any(f in (RESTRICTED, RESTRICTED2, RESTRICTED3) for f in files):
            role = RESTRICTED_ROLE
        must_any: list[list[str]] = []
        if not nums and has_name:
            name = re.search(r"[A-Z][A-Za-z&]+(?: [A-Z][A-Za-z&]+)*", value)
            if name:
                must_any.append([name.group(0)])
        items.append(
            _item(
                id=f"gen_{key.replace('.', '_')}",
                category="text" if nums else "text_only",
                lang=lang,
                question=tmpl.format(topic=topic),
                expected=_clean_expected(value),
                source_files=files,
                must_numbers=nums,
                must_contain_any=must_any,
                role=role,
                rationale=f"manifest fact {key}",
            )
        )
        i += 1

    computed_templates: dict[str, tuple[str, str, list[str]]] = {
        "staff.total": (
            "How many staff are listed in the HQ staff directory?",
            "كم عدد الموظفين في دليل موظفي المقر الرئيسي؟",
            ["hr/staff_directory.xlsx"],
        ),
        "staff.it_count": (
            "How many IT staff are in the HQ directory?",
            "كم عدد موظفي تقنية المعلومات في دليل المقر؟",
            ["hr/staff_directory.xlsx"],
        ),
        "staff.hr_count": (
            "How many HR staff are in the HQ directory?",
            "كم عدد موظفي الموارد البشرية في دليل المقر؟",
            ["hr/staff_directory.xlsx"],
        ),
        "staff.jeddah_count": (
            "How many HQ staff are based in Jeddah?",
            "كم عدد موظفي المقر العاملين في جدة؟",
            ["hr/staff_directory.xlsx"],
        ),
        "staff.dammam": (
            "How many HQ staff are based in Dammam?",
            "كم عدد موظفي المقر العاملين في الدمام؟",
            ["hr/staff_directory.xlsx"],
        ),
        "staff.hired_2020_plus": (
            "How many HQ staff were hired in 2020 or later?",
            "كم عدد موظفي المقر المعينين منذ 2020؟",
            ["hr/staff_directory.xlsx"],
        ),
        "staff.earliest_date": (
            "What is the earliest hire date in the HQ directory?",
            "ما أول تاريخ تعيين في دليل المقر؟",
            ["hr/staff_directory.xlsx"],
        ),
        "budget.it_planned_total": (
            "What is IT's planned budget for 2026 (summary sheet)?",
            "ما إجمالي الموازنة المخططة لتقنية المعلومات لعام 2026؟",
            ["finance/budget_2026.xlsx"],
        ),
        "budget.hse_q2_actual": (
            "What was HSE actual spend in Q2 2026?",
            "ما المصروف الفعلي للصحة والسلامة في الربع الثاني 2026؟",
            ["finance/budget_2026.xlsx"],
        ),
        "budget.fin_q4_planned": (
            "What is Finance's planned Q4 budget?",
            "ما الموازنة المخططة للمالية في الربع الرابع؟",
            ["finance/budget_2026.xlsx"],
        ),
        "budget.q1_actual_all": (
            "What was total actual spend in Q1 across all departments?",
            "ما إجمالي المصروف الفعلي في الربع الأول لكل الإدارات؟",
            ["finance/budget_2026.xlsx"],
        ),
        "budget.planned_all": (
            "What is the total planned budget for 2026 across departments?",
            "ما إجمالي الموازنة المخططة لعام 2026؟",
            ["finance/budget_2026.xlsx"],
        ),
        "budget.q1_max_overspend_amount": (
            "Which department had the largest Q1 overspend, and by how much?",
            "أي إدارة تجاوزت موازنتها في الربع الأول بأكبر مبلغ، وبكم؟",
            ["finance/budget_2026.xlsx"],
        ),
        "proj.2026_inprogress_count": (
            "How many 2026 projects are in progress?",
            "كم عدد مشاريع 2026 قيد التنفيذ؟",
            ["projects/projects_register.xlsx"],
        ),
        "proj.2026_largest_budget": (
            "What is the budget of the largest 2026 project?",
            "ما موازنة أكبر مشروع لعام 2026؟",
            ["projects/projects_register.xlsx"],
        ),
        "vendors.riyadh_count": (
            "How many vendors are in Riyadh?",
            "كم عدد الموردين في الرياض؟",
            ["finance/vendors.csv"],
        ),
        "vendors.tech_total": (
            "What is the total value of technology vendors?",
            "ما إجمالي قيمة موردي التقنية؟",
            ["finance/vendors.csv"],
        ),
        "inv.safety_qty": (
            "How many safety items are in the 2025 inventory?",
            "كم عدد أصناف السلامة في جرد 2025؟",
            ["legacy/inventory_2025.xls"],
        ),
        "inv.it_value": (
            "What is the total value of IT items in the inventory?",
            "ما إجمالي قيمة أصناف تقنية المعلومات في الجرد؟",
            ["legacy/inventory_2025.xls"],
        ),
        "fleet.max_km": (
            "What is the highest odometer value in the fleet maintenance file?",
            "ما أعلى قراءة عداد في ملف صيانة الأسطول؟",
            ["ops/fleet_maintenance.tsv"],
        ),
        "fleet.max_km_plate": (
            "Which vehicle plate has the highest odometer?",
            "ما لوحة المركبة ذات أعلى عداد؟",
            ["ops/fleet_maintenance.tsv"],
        ),
        "salary.a_max": (
            "What is the maximum salary for grade A?",
            "ما الحد الأعلى لراتب الدرجة A؟",
            [RESTRICTED2],
        ),
        "salary.a_min": (
            "What is the minimum salary for grade A?",
            "ما الحد الأدنى لراتب الدرجة A؟",
            [RESTRICTED2],
        ),
        "salary.b_max": (
            "What is the maximum salary for grade B?",
            "ما الحد الأعلى لراتب الدرجة B؟",
            [RESTRICTED2],
        ),
        "salary.c_min": (
            "What is the minimum salary for grade C?",
            "ما الحد الأدنى لراتب الدرجة C؟",
            [RESTRICTED2],
        ),
        "salary.d_max": (
            "What is the maximum salary for grade D?",
            "ما الحد الأعلى لراتب الدرجة D؟",
            [RESTRICTED2],
        ),
        "staff.grade_a": (
            "How many HQ staff are grade A?",
            "كم عدد موظفي الدرجة A في المقر؟",
            ["hr/staff_directory.xlsx"],
        ),
        "staff.ops_jeddah": (
            "How many operations staff are in Jeddah?",
            "كم عدد موظفي العمليات في جدة؟",
            ["hr/staff_directory.xlsx"],
        ),
        "staff.earliest_name": (
            "Who is the earliest hire in the HQ directory?",
            "من أول من تم تعيينه في دليل المقر؟",
            ["hr/staff_directory.xlsx"],
        ),
        "budget.q1_max_overspend_dept_code": (
            "Which department code had the largest Q1 overspend?",
            "ما رمز الإدارة التي تجاوزت موازنتها في الربع الأول بأكبر مبلغ؟",
            ["finance/budget_2026.xlsx"],
        ),
        "budget.ops_actual_total": (
            "What is Operations' total actual spend for 2026?",
            "ما إجمالي المصروف الفعلي للعمليات لعام 2026؟",
            ["finance/budget_2026.xlsx"],
        ),
        "proj.2025_completed": (
            "How many projects were completed in 2025?",
            "كم عدد المشاريع المكتملة في 2025؟",
            ["projects/projects_register.xlsx"],
        ),
        "proj.2026_inprogress_budget": (
            "What is the total budget of 2026 projects in progress?",
            "ما إجمالي موازنة مشاريع 2026 قيد التنفيذ؟",
            ["projects/projects_register.xlsx"],
        ),
        "proj.2026_largest_code": (
            "Which is the largest 2026 project by budget?",
            "ما أكبر مشروع لعام 2026 من حيث الموازنة؟",
            ["projects/projects_register.xlsx"],
        ),
        "proj.2026_07_name": (
            "What is the name of project P-2026-07?",
            "ما اسم المشروع P-2026-07؟",
            ["projects/projects_register.xlsx"],
        ),
        "vendors.top_rating": (
            "What is the highest vendor rating?",
            "ما أعلى تقييم لمورد؟",
            ["finance/vendors.csv"],
        ),
        "inv.ups_qty": (
            "How many UPS units are in the 2025 inventory?",
            "كم عدد وحدات UPS في جرد 2025؟",
            ["legacy/inventory_2025.xls"],
        ),
        "fleet.over_200k": (
            "How many fleet vehicles have more than 200,000 km?",
            "كم عدد مركبات الأسطول التي تجاوزت 200,000 كم؟",
            ["ops/fleet_maintenance.tsv"],
        ),
        "fleet.jubail_count": (
            "How many fleet records are in Jubail?",
            "كم عدد سجلات الأسطول في الجبيل؟",
            ["ops/fleet_maintenance.tsv"],
        ),
    }
    for key, (en, ar, files) in computed_templates.items():
        value = computed.get(key)
        if value is None:
            continue
        nums = numbers(str(value))
        lang = "ar" if i % 2 else "en"
        role = (
            RESTRICTED_ROLE
            if any(f in (RESTRICTED, RESTRICTED2, RESTRICTED3) for f in files)
            else "chat_user"
        )
        items.append(
            _item(
                id=f"comp_{key.replace('.', '_')}",
                category="calculation" if "budget" in key else "table",
                lang=lang,
                question=ar if lang == "ar" else en,
                expected=f"{key} = {value}",
                source_files=files,
                must_numbers=nums,
                role=role,
                rationale=f"manifest computed value {key}",
            )
        )
        i += 1
    return items


def build(rotate: int = 0, seed: int = 20261220) -> list[dict[str, Any]]:
    manifest = json.loads((CORPUS / "manifest.json").read_text(encoding="utf-8"))
    items = list(CURATED) + generated_items(manifest["facts"], manifest["computed"])
    # de-duplicate by id, then a deterministic shuffle for the split
    seen: set[str] = set()
    unique = []
    for it in items:
        if it["id"] in seen:
            continue
        seen.add(it["id"])
        unique.append(it)
    random.Random(seed).shuffle(unique)
    # keep every curated case, fill to 180 with generated ones
    curated = [it for it in unique if not it["id"].startswith(("gen_", "comp_"))]
    generated = [it for it in unique if it["id"].startswith(("gen_", "comp_"))]
    selected = curated + generated[: max(0, 180 - len(curated))]
    r = rotate % (len(selected) or 1)
    if r:
        selected = selected[r:] + selected[:r]
    # round-robin by (category, lang, abstention) so each split is representative
    buckets: dict[tuple[str, str, bool], list[dict[str, Any]]] = {}
    for it in selected:
        buckets.setdefault((it["category"], it["lang"], bool(it["expect_not_found"])), []).append(
            it
        )
    ordered: list[dict[str, Any]] = []
    while any(buckets.values()):
        for key in sorted(buckets):
            if buckets[key]:
                ordered.append(buckets[key].pop(0))
    for idx, it in enumerate(ordered):
        it = dict(it)  # never mutate the shared curated records
        it["id"] = f"doc{idx + 1:03d}_{it['id']}"
        it["split"] = ("development", "validation", "sealed")[idx % 3]
        ordered[idx] = it
    return ordered


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rotate", type=int, default=0)
    ap.add_argument("--seed", type=int, default=20261220, help="split shuffle seed; change it for a fresh sealed set")
    ap.add_argument("--sealed-dir", default="D:/backups/sealed_doclane")
    ap.add_argument("--out-dir", default=str(OUT))
    ap.add_argument("--name-suffix", default="")
    args = ap.parse_args()
    items = build(args.rotate, args.seed)
    out = Path(args.out_dir)
    sealed_dir = Path(args.sealed_dir)
    out.mkdir(parents=True, exist_ok=True)
    sealed_dir.mkdir(parents=True, exist_ok=True)
    for split in ("development", "validation"):
        rows = [
            {
                k: v
                for k, v in it.items()
                if k
                not in ("split", "expected", "must_numbers", "must_contain_any", "must_not_contain")
            }
            | {
                "expected_public": it["expected"] if split == "development" else None,
            }
            for it in items
            if it["split"] == split
        ]
        (out / f"document_{split}_questions{args.name_suffix}.jsonl").write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8"
        )
    sealed = [it for it in items if it["split"] == "sealed"]
    public = [
        {
            k: v
            for k, v in it.items()
            if k not in ("expected", "must_numbers", "must_contain_any", "must_not_contain")
        }
        for it in sealed
    ]
    expected = {
        it["id"]: {
            k: it[k]
            for k in (
                "category",
                "lang",
                "role",
                "expect_not_found",
                "expected",
                "must_numbers",
                "must_contain_any",
                "must_not_contain",
                "source_files",
            )
        }
        for it in sealed
    }
    (out / f"document_sealed_questions{args.name_suffix}.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in public) + "\n", encoding="utf-8"
    )
    (sealed_dir / "document_sealed_expected.json").write_text(
        json.dumps(expected, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    counts = {
        "total": len(items),
        "development": sum(1 for it in items if it["split"] == "development"),
        "validation": sum(1 for it in items if it["split"] == "validation"),
        "sealed": len(sealed),
        "arabic": sum(1 for it in items if it["lang"] == "ar"),
        "by_category": {},
        "sealed_expected_file": str(sealed_dir / "document_sealed_expected.json"),
        "rotate": args.rotate % (len(items) or 1),
    }
    for it in items:
        counts["by_category"][it["category"]] = counts["by_category"].get(it["category"], 0) + 1
    print(json.dumps(counts, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
