"""PR 1.16 — 8.1 UX and Accessibility core logic, WCAG contrast checks, and HTML auditor."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from html.parser import HTMLParser
import re
from typing import Any


@dataclass(frozen=True)
class NavItem:
    id: str
    label: str
    path: str
    task_group: str
    description: str
    roles: tuple[str, ...]


@dataclass(frozen=True)
class TerminologyEntry:
    term: str
    definition: str
    avoid: tuple[str, ...]


@dataclass(frozen=True)
class ContrastCheck:
    pair: str
    foreground: str
    background: str
    ratio: float
    min_required: float
    passes_aa: bool


@dataclass(frozen=True)
class UIStateContract:
    state: str
    label: str
    aria_role: str
    aria_live: str
    preserve_form_state: bool
    guidance: str


@dataclass(frozen=True)
class ViewportProfile:
    name: str
    width_px: int
    height_px: int
    device_class: str


@dataclass
class HtmlAuditResult:
    passed: bool
    score: int
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


PANTRY_NAV_ITEMS: tuple[NavItem, ...] = (
    NavItem(
        id="intake",
        label="Household & Intake",
        path="/ui",
        task_group="Front Desk",
        description="Submit public assistance requests, register households, and check duplicates.",
        roles=("public", "staff", "coordinator", "director"),
    ),
    NavItem(
        id="cases",
        label="Case Review & Queue",
        path="/ui/cases",
        task_group="Front Desk",
        description="Assess requests, manage assignments, and track case lifecycle transitions.",
        roles=("staff", "coordinator", "director"),
    ),
    NavItem(
        id="inventory",
        label="Inventory Ledger",
        path="/ui/inventory",
        task_group="Warehouse & Supply",
        description="Review on-hand, reserved, and available stock balances and ledger reconciliation.",
        roles=("staff", "coordinator", "director"),
    ),
    NavItem(
        id="food_safety",
        label="Food Safety & Lots",
        path="/ui/food-safety",
        task_group="Warehouse & Supply",
        description="Track lot expirations, quarantine holds, temperature logs, and recalls.",
        roles=("staff", "coordinator", "director"),
    ),
    NavItem(
        id="donations",
        label="Donations & Purchasing",
        path="/ui/donations",
        task_group="Warehouse & Supply",
        description="Receive in-kind donations, inspect items, and review authorized purchase orders.",
        roles=("staff", "coordinator", "director"),
    ),
    NavItem(
        id="distribution",
        label="Distribution & Manifests",
        path="/ui/distribution",
        task_group="Distribution Day",
        description="Manage distribution sessions, package allocations, check-ins, and printable manifests.",
        roles=("staff", "coordinator", "director"),
    ),
    NavItem(
        id="volunteers",
        label="Volunteer Roster",
        path="/ui/volunteers",
        task_group="People & Partners",
        description="Schedule volunteer shifts, monitor staffing gaps, and log attendance hours.",
        roles=("coordinator", "director"),
    ),
    NavItem(
        id="referrals",
        label="Partner Referrals",
        path="/ui/referrals",
        task_group="People & Partners",
        description="Coordinate partner services and distinguish referrals sent from service received.",
        roles=("staff", "coordinator", "director"),
    ),
    NavItem(
        id="communications",
        label="Communications & Consent",
        path="/ui/communications",
        task_group="People & Partners",
        description="Verify channel consent, opt-outs, approved templates, and delivery status.",
        roles=("staff", "coordinator", "director"),
    ),
    NavItem(
        id="ux_accessibility",
        label="UX & Accessibility",
        path="/ui/ux-accessibility",
        task_group="Operations Quality",
        description="Inspect navigation, WCAG 2.1 AA contrast, UI state contracts, and page accessibility.",
        roles=("staff", "coordinator", "director"),
    ),
)


PANTRY_TERMINOLOGY: tuple[TerminologyEntry, ...] = (
    TerminologyEntry(
        term="Household",
        definition="A privacy-minimized group of people receiving food assistance together.",
        avoid=("Client Entity", "Beneficiary Account", "Lead"),
    ),
    TerminologyEntry(
        term="Assistance Request",
        definition="A specific request for food support submitted by a community member or staff.",
        avoid=("Ticket", "Order", "Claim"),
    ),
    TerminologyEntry(
        term="Distribution Session",
        definition="A scheduled time window with bounded capacity for appointments or walk-in pickup.",
        avoid=("Batch Run", "Fulfillment Job"),
    ),
    TerminologyEntry(
        term="Food Package",
        definition="A staff-approved set of pantry items allocated to a household.",
        avoid=("SKU Bundle", "Cart"),
    ),
    TerminologyEntry(
        term="Stock Ledger",
        definition="The server-authoritative record of on-hand, reserved, and available inventory.",
        avoid=("Cache", "Local Balance"),
    ),
    TerminologyEntry(
        term="Partner Referral",
        definition="A consented introduction to an external community partner; distinct from confirmed service received.",
        avoid=("Handoff", "Conversion"),
    ),
)


SUPPORTED_UI_STATES: tuple[UIStateContract, ...] = (
    UIStateContract(
        state="loading",
        label="Loading",
        aria_role="status",
        aria_live="polite",
        preserve_form_state=True,
        guidance="Disable duplicate submit clicks and announce progress without claiming success.",
    ),
    UIStateContract(
        state="empty",
        label="Empty State",
        aria_role="status",
        aria_live="polite",
        preserve_form_state=True,
        guidance="Explain clearly why no records appear and provide the next valid pantry action.",
    ),
    UIStateContract(
        state="validation_error",
        label="Validation Error",
        aria_role="alert",
        aria_live="assertive",
        preserve_form_state=True,
        guidance="Highlight the specific field with plain-language guidance and preserve all entered values.",
    ),
    UIStateContract(
        state="success",
        label="Server-Confirmed Success",
        aria_role="status",
        aria_live="polite",
        preserve_form_state=False,
        guidance="Display success only after server commit; include reference ID or updated totals.",
    ),
    UIStateContract(
        state="permission_denied",
        label="Permission Restricted",
        aria_role="alert",
        aria_live="assertive",
        preserve_form_state=True,
        guidance="State which pantry role is required without exposing restricted records.",
    ),
    UIStateContract(
        state="failure",
        label="Recoverable Failure",
        aria_role="alert",
        aria_live="assertive",
        preserve_form_state=True,
        guidance="Preserve form state, explain that nothing was lost, and offer a safe retry action.",
    ),
)


RESPONSIVE_VIEWPORTS: tuple[ViewportProfile, ...] = (
    ViewportProfile(name="mobile_staff", width_px=375, height_px=812, device_class="mobile"),
    ViewportProfile(name="tablet_checkin", width_px=768, height_px=1024, device_class="tablet"),
    ViewportProfile(name="desktop_desk", width_px=1280, height_px=800, device_class="desktop"),
)


DESIGN_TOKEN_PAIRS: tuple[tuple[str, str, str, float], ...] = (
    ("Primary text on canvas (--text / --bg)", "#1c241e", "#f6f7f5", 4.5),
    ("Primary text on card (--text / --surface)", "#1c241e", "#ffffff", 4.5),
    ("Muted label on card (--muted / --surface)", "#526157", "#ffffff", 4.5),
    ("White text on pine accent (#ffffff / --accent)", "#ffffff", "#1f5c3a", 4.5),
    ("Pine accent text on soft callout (--accent / --accent-soft)", "#1f5c3a", "#e6f2eb", 4.5),
    ("Warning text on warning banner (--warn / --warn-soft)", "#8a4f00", "#fff5e5", 4.5),
    ("Focus ring on card surface (--focus / --surface)", "#0b57d0", "#ffffff", 3.0),
)


def _hex_to_rgb(hex_color: str) -> tuple[float, float, float]:
    cleaned = hex_color.strip().lstrip("#")
    if len(cleaned) == 3:
        cleaned = "".join(ch * 2 for ch in cleaned)
    if len(cleaned) != 6:
        raise ValueError(f"Invalid hex color: {hex_color}")
    r = int(cleaned[0:2], 16) / 255.0
    g = int(cleaned[2:4], 16) / 255.0
    b = int(cleaned[4:6], 16) / 255.0
    return (r, g, b)


def relative_luminance(hex_color: str) -> float:
    """Compute WCAG 2.1 relative luminance for a hex sRGB color."""
    r, g, b = _hex_to_rgb(hex_color)

    def _channel(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * _channel(r) + 0.7152 * _channel(g) + 0.0722 * _channel(b)


def contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    """Compute WCAG 2.1 contrast ratio between foreground and background hex colors."""
    l1 = relative_luminance(fg_hex)
    l2 = relative_luminance(bg_hex)
    lighter = max(l1, l2)
    darker = min(l1, l2)
    return round((lighter + 0.05) / (darker + 0.05), 2)


def evaluate_design_tokens_contrast() -> list[ContrastCheck]:
    """Evaluate all Harborlight DESIGN.md color pairs against WCAG 2.1 AA thresholds."""
    results: list[ContrastCheck] = []
    for pair_name, fg, bg, min_req in DESIGN_TOKEN_PAIRS:
        ratio = contrast_ratio(fg, bg)
        results.append(
            ContrastCheck(
                pair=pair_name,
                foreground=fg,
                background=bg,
                ratio=ratio,
                min_required=min_req,
                passes_aa=ratio >= min_req,
            )
        )
    return results


class _A11yHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.html_lang: str | None = None
        self.has_viewport_meta = False
        self.title_text = ""
        self._in_title = False
        self.h1_count = 0
        self.landmarks: set[str] = set()
        self.skip_link_found = False
        self.live_region_count = 0
        self.dead_controls: list[str] = []
        self.unlabeled_controls: list[str] = []
        self.empty_buttons: int = 0
        self._label_depth = 0
        self._label_for_ids: set[str] = set()
        self._controls: list[dict[str, Any]] = []
        self._in_button = False
        self._button_text = ""
        self._button_aria = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        t = tag.lower()

        if t == "html":
            self.html_lang = attr_map.get("lang", "").strip() or None
        elif t == "meta" and attr_map.get("name", "").lower() == "viewport":
            if "width=device-width" in attr_map.get("content", "").lower():
                self.has_viewport_meta = True
        elif t == "title":
            self._in_title = True
        elif t == "h1":
            self.h1_count += 1
        elif t in {"header", "nav", "main", "footer"}:
            self.landmarks.add(t)

        if "aria-live" in attr_map or attr_map.get("role", "").lower() in {"alert", "status"}:
            self.live_region_count += 1

        if t == "a":
            href = attr_map.get("href", "").strip()
            if href in {"#", "javascript:void(0)", "javascript:;", ""}:
                self.dead_controls.append(f"anchor with dead href='{href}'")
            if href.startswith("#main") or "skip" in attr_map.get("class", "").lower():
                self.skip_link_found = True

        if "onclick" in attr_map and attr_map["onclick"].strip() in {"", "return false;", "void(0)"}:
            self.dead_controls.append(f"<{t}> with empty/no-op onclick")

        if t == "label":
            self._label_depth += 1
            if attr_map.get("for"):
                self._label_for_ids.add(attr_map["for"])

        if t in {"input", "select", "textarea"}:
            input_type = attr_map.get("type", "text").lower()
            is_honeypot = attr_map.get("tabindex") == "-1"
            if input_type not in {"hidden", "submit", "button"} and not is_honeypot:
                self._controls.append(
                    {
                        "tag": t,
                        "id": attr_map.get("id", ""),
                        "name": attr_map.get("name", ""),
                        "wrapped_in_label": self._label_depth > 0,
                        "has_aria": bool(attr_map.get("aria-label") or attr_map.get("aria-labelledby")),
                    }
                )

        if t == "button":
            self._in_button = True
            self._button_text = ""
            self._button_aria = attr_map.get("aria-label", "").strip()

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "title":
            self._in_title = False
        elif t == "label" and self._label_depth > 0:
            self._label_depth -= 1
        elif t == "button" and self._in_button:
            if not self._button_text.strip() and not self._button_aria:
                self.empty_buttons += 1
            self._in_button = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_text += data
        if self._in_button:
            self._button_text += data

    def finalize(self) -> None:
        for ctrl in self._controls:
            has_for_label = bool(ctrl["id"] and ctrl["id"] in self._label_for_ids)
            if not (ctrl["wrapped_in_label"] or has_for_label or ctrl["has_aria"]):
                ident = ctrl["name"] or ctrl["id"] or ctrl["tag"]
                self.unlabeled_controls.append(f"<{ctrl['tag']} name='{ident}'> missing label")


_PLACEHOLDER_PATTERNS = (
    re.compile(r"\bTODO\b", re.IGNORECASE),
    re.compile(r"\bcoming soon\b", re.IGNORECASE),
    re.compile(r"\bplaceholder action\b", re.IGNORECASE),
)


def audit_html_document(html: str, *, require_strict: bool = False) -> HtmlAuditResult:
    """Audit an HTML document for WCAG 2.1 AA fundamentals and dead/placeholder UX controls."""
    parser = _A11yHTMLParser()
    parser.feed(html)
    parser.finalize()

    errors: list[str] = []
    warnings: list[str] = []

    if not parser.html_lang:
        errors.append("Missing lang attribute on <html> element.")
    if not parser.title_text.strip():
        errors.append("Missing or empty <title> element.")
    if parser.h1_count == 0:
        errors.append("Missing primary <h1> heading.")
    elif parser.h1_count > 1:
        warnings.append(f"Multiple <h1> headings found ({parser.h1_count}); prefer a single primary heading.")

    if not parser.has_viewport_meta:
        if require_strict:
            errors.append("Missing responsive <meta name='viewport' content='width=device-width, ...'> tag.")
        else:
            warnings.append("Missing responsive viewport meta tag.")

    if "main" not in parser.landmarks:
        if require_strict:
            errors.append("Missing semantic <main> landmark.")
        else:
            warnings.append("Missing semantic <main> landmark.")

    for dead in parser.dead_controls:
        errors.append(f"Dead control detected: {dead}")

    for unlabeled in parser.unlabeled_controls:
        errors.append(f"Inaccessible form control: {unlabeled}")

    if parser.empty_buttons > 0:
        errors.append(f"{parser.empty_buttons} button(s) missing accessible text or aria-label.")

    for pat in _PLACEHOLDER_PATTERNS:
        if pat.search(html):
            errors.append(f"Placeholder text detected matching /{pat.pattern}/.")

    has_focus_style = ":focus-visible" in html or ":focus" in html
    if require_strict and not has_focus_style:
        errors.append("Missing visible keyboard focus indicator (:focus-visible or :focus).")
    elif not has_focus_style:
        warnings.append("No explicit :focus-visible style detected.")

    if require_strict and not parser.skip_link_found:
        warnings.append("No skip-to-main-content link detected.")

    score = max(0, 100 - len(errors) * 15 - len(warnings) * 5)
    return HtmlAuditResult(
        passed=len(errors) == 0,
        score=score,
        errors=errors,
        warnings=warnings,
        stats={
            "html_lang": parser.html_lang,
            "has_viewport_meta": parser.has_viewport_meta,
            "h1_count": parser.h1_count,
            "landmarks": sorted(parser.landmarks),
            "skip_link_found": parser.skip_link_found,
            "live_region_count": parser.live_region_count,
            "has_focus_style": has_focus_style,
        },
    )
