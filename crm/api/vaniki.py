"""Vaniki Crop Science lead ingestion, deduplication, and Meta Lead Ads webhook."""

import json
import re

import frappe
import requests
from frappe import _
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.utils import escape_html, flt

VANIKI_LEAD_SOURCES = [
	"Vaniki Website (Enquiry/Contact)",
	"Vaniki Website Signup",
	"Vaniki Website Order",
	"Vaniki Customer App Signup",
	"Vaniki Customer App Order",
	"Vaniki Dealer App Signup",
	"Vaniki Dealer App Order",
	"Vaniki Dealer Portal Order",
	"Vaniki WhatsApp Bot",
	"Meta Lead Ads (Facebook/Instagram)",
	"Meta Pixel Web (UTM/fbclid)",
]

VANIKI_CUSTOM_FIELDS = {
	"CRM Lead": [
		{
			"fieldname": "custom_vaniki_section",
			"fieldtype": "Section Break",
			"label": "Vaniki & Tracking Details",
			"insert_after": "source",
			"collapsible": 1,
		},
		{"fieldname": "custom_platform", "fieldtype": "Data", "label": "Platform", "insert_after": "custom_vaniki_section"},
		{"fieldname": "custom_lead_category", "fieldtype": "Data", "label": "Lead Category", "insert_after": "custom_platform"},
		{"fieldname": "custom_city", "fieldtype": "Data", "label": "City", "insert_after": "custom_lead_category"},
		{"fieldname": "custom_state", "fieldtype": "Data", "label": "State", "insert_after": "custom_city"},
		{"fieldname": "custom_pincode", "fieldtype": "Data", "label": "Pincode", "insert_after": "custom_state"},
		{"fieldname": "custom_gstin", "fieldtype": "Data", "label": "GSTIN", "insert_after": "custom_pincode"},
		{"fieldname": "custom_vaniki_col", "fieldtype": "Column Break", "insert_after": "custom_gstin"},
		{"fieldname": "custom_utm_source", "fieldtype": "Data", "label": "UTM Source", "insert_after": "custom_vaniki_col"},
		{"fieldname": "custom_utm_medium", "fieldtype": "Data", "label": "UTM Medium", "insert_after": "custom_utm_source"},
		{"fieldname": "custom_utm_campaign", "fieldtype": "Data", "label": "UTM Campaign", "insert_after": "custom_utm_medium"},
		{"fieldname": "custom_fbclid", "fieldtype": "Data", "label": "FBCLID", "insert_after": "custom_utm_campaign"},
		{"fieldname": "custom_last_order_id", "fieldtype": "Data", "label": "Last Order ID", "insert_after": "custom_fbclid"},
		{"fieldname": "custom_last_order_amount", "fieldtype": "Currency", "label": "Last Order Amount", "insert_after": "custom_last_order_id"},
		{"fieldname": "custom_total_orders_count", "fieldtype": "Int", "label": "Total Orders Count", "default": "0", "insert_after": "custom_last_order_amount"},
		{"fieldname": "custom_total_order_value", "fieldtype": "Currency", "label": "Total Order Value", "default": "0", "insert_after": "custom_total_orders_count"},
	]
}


def setup_vaniki_crm():
	"""Seed Vaniki Lead Sources and ensure custom fields exist on CRM Lead."""
	for src in VANIKI_LEAD_SOURCES:
		if not frappe.db.exists("CRM Lead Source", src):
			frappe.get_doc({"doctype": "CRM Lead Source", "source_name": src}).insert(ignore_permissions=True)

	if frappe.db.exists("DocType", "CRM Lead"):
		create_custom_fields(VANIKI_CUSTOM_FIELDS, update=True)


def _normalize_indian_phone(phone: str | None) -> tuple[str | None, list[str]]:
	"""Return (+91XXXXXXXXXX, candidate formats for deduplication)."""
	if not phone:
		return None, []
	digits = re.sub(r"\D", "", str(phone))
	if len(digits) == 12 and digits.startswith("91"):
		ten = digits[2:]
	elif len(digits) == 11 and digits.startswith("0"):
		ten = digits[1:]
	elif len(digits) == 10:
		ten = digits
	else:
		cleaned = str(phone).strip()
		return cleaned or None, [cleaned] if cleaned else []

	canonical = f"+91{ten}"
	candidates = [canonical, ten, f"91{ten}", f"0{ten}", f"+91-{ten}", f"+91 {ten}"]
	return canonical, candidates


def _ensure_source(source: str | None) -> str | None:
	if not source:
		return None
	if not frappe.db.exists("CRM Lead Source", source):
		frappe.get_doc({"doctype": "CRM Lead Source", "source_name": source}).insert(ignore_permissions=True)
	return source


def _format_note_html(payload: dict, order: dict, address: dict, utm: dict, enquiry: dict) -> str:
	sections = []

	meta_rows = [
		("Platform", payload.get("platform")),
		("Category", payload.get("lead_category")),
		("Source", payload.get("source")),
	]
	if any(v for _, v in meta_rows):
		sections.append(
			"".join(f"<p><b>{escape_html(k)}:</b> {escape_html(str(v))}</p>" for k, v in meta_rows if v)
		)

	if enquiry:
		enq_rows = [
			("Subject", enquiry.get("subject")),
			("Category / Crop Interest", enquiry.get("category") or enquiry.get("crop_interest")),
			("Message", enquiry.get("message")),
		]
		if any(v for _, v in enq_rows):
			sections.append(
				"<p><b><u>Enquiry Details</u></b></p>"
				+ "".join(f"<p><b>{escape_html(k)}:</b> {escape_html(str(v))}</p>" for k, v in enq_rows if v)
			)

	if address:
		addr_rows = [
			("Address", address.get("line1")),
			("City", address.get("city")),
			("State", address.get("state")),
			("Pincode", address.get("pincode")),
			("GSTIN", address.get("gstin")),
		]
		if any(v for _, v in addr_rows):
			sections.append(
				"<p><b><u>Address / Business</u></b></p>"
				+ "".join(f"<p><b>{escape_html(k)}:</b> {escape_html(str(v))}</p>" for k, v in addr_rows if v)
			)

	if order:
		ord_rows = [
			("Order ID", order.get("order_id")),
			("Order Type", order.get("order_type")),
			("Subtotal", order.get("subtotal")),
			("Discount", order.get("discount_amount")),
			("GST", order.get("gst_amount")),
			("Grand Total", order.get("grand_total")),
			("Payment Method", order.get("payment_method")),
			("Payment Status", order.get("payment_status")),
		]
		items_html = ""
		items = order.get("items") or []
		if items:
			li = "".join(
				f"<li>{escape_html(str(it.get('name', 'Item')))} "
				f"({escape_html(str(it.get('pack_size', '')))}) × {escape_html(str(it.get('qty', 1)))} "
				f"— ₹{escape_html(str(it.get('total', it.get('rate', ''))))}</li>"
				for it in items
			)
			items_html = f"<p><b>Items:</b></p><ul>{li}</ul>"
		sections.append(
			"<p><b><u>Order Details</u></b></p>"
			+ "".join(f"<p><b>{escape_html(k)}:</b> {escape_html(str(v))}</p>" for k, v in ord_rows if v not in (None, ""))
			+ items_html
		)

	if utm:
		utm_rows = [
			("UTM Source", utm.get("utm_source")),
			("UTM Medium", utm.get("utm_medium")),
			("UTM Campaign", utm.get("utm_campaign")),
			("UTM Content", utm.get("utm_content")),
			("FBCLID", utm.get("fbclid")),
			("Page URL", utm.get("page_url")),
			("IP Address", utm.get("ip_address")),
		]
		if any(v for _, v in utm_rows):
			sections.append(
				"<p><b><u>Attribution & Tracking</u></b></p>"
				+ "".join(f"<p><b>{escape_html(k)}:</b> {escape_html(str(v))}</p>" for k, v in utm_rows if v)
			)

	return "<hr/>".join(sections)


def _ingest_payload(data: dict) -> dict:
	address = data.get("address") or {}
	utm = data.get("utm") or {}
	order = data.get("order") or {}
	enquiry = data.get("enquiry") or {}

	canonical_mobile, mobile_candidates = _normalize_indian_phone(data.get("mobile_no"))
	email = (data.get("email") or "").strip() or None
	source = _ensure_source((data.get("source") or "").strip() or None)

	existing_name = None
	if mobile_candidates:
		existing_name = frappe.db.get_value(
			"CRM Lead", {"mobile_no": ["in", mobile_candidates]}, "name"
		) or frappe.db.get_value("CRM Lead", {"phone": ["in", mobile_candidates]}, "name")
	if not existing_name and email:
		existing_name = frappe.db.get_value("CRM Lead", {"email": email}, "name")

	first_name = (data.get("first_name") or "").strip()
	last_name = (data.get("last_name") or "").strip()
	if not first_name:
		first_name = (data.get("organization") or canonical_mobile or email or "Vaniki Lead").strip()

	custom_updates = {
		"custom_platform": data.get("platform"),
		"custom_lead_category": data.get("lead_category"),
		"custom_city": address.get("city"),
		"custom_state": address.get("state"),
		"custom_pincode": address.get("pincode"),
		"custom_gstin": address.get("gstin"),
		"custom_utm_source": utm.get("utm_source"),
		"custom_utm_medium": utm.get("utm_medium"),
		"custom_utm_campaign": utm.get("utm_campaign"),
		"custom_fbclid": utm.get("fbclid"),
	}

	if existing_name:
		doc = frappe.get_doc("CRM Lead", existing_name)
		for field, val in {
			"first_name": first_name,
			"last_name": last_name,
			"email": email,
			"mobile_no": canonical_mobile,
			"organization": data.get("organization"),
			"source": source,
		}.items():
			if val and not doc.get(field):
				doc.set(field, val)

		for field, val in custom_updates.items():
			if val:
				doc.set(field, val)

		if order:
			amount = flt(order.get("grand_total"))
			doc.custom_last_order_id = order.get("order_id") or doc.get("custom_last_order_id")
			doc.custom_last_order_amount = amount
			doc.custom_total_orders_count = (doc.get("custom_total_orders_count") or 0) + 1
			doc.custom_total_order_value = flt(doc.get("custom_total_order_value")) + amount

		doc.save(ignore_permissions=True)
		action = "updated"
	else:
		lead_dict = {
			"doctype": "CRM Lead",
			"first_name": first_name,
			"last_name": last_name,
			"email": email,
			"mobile_no": canonical_mobile,
			"organization": data.get("organization"),
			"source": source,
		}
		for field, val in custom_updates.items():
			if val:
				lead_dict[field] = val

		if order:
			amount = flt(order.get("grand_total"))
			lead_dict["custom_last_order_id"] = order.get("order_id")
			lead_dict["custom_last_order_amount"] = amount
			lead_dict["custom_total_orders_count"] = 1
			lead_dict["custom_total_order_value"] = amount

		doc = frappe.get_doc(lead_dict).insert(ignore_permissions=True)
		action = "created"

	note_content = _format_note_html(data, order, address, utm, enquiry)
	if note_content:
		note_title = data.get("lead_category") or data.get("source") or "Vaniki Activity"
		if order.get("order_id"):
			note_title = f"{note_title} ({order['order_id']})"
		frappe.get_doc(
			{
				"doctype": "FCRM Note",
				"title": note_title[:140],
				"content": note_content,
				"reference_doctype": "CRM Lead",
				"reference_docname": doc.name,
			}
		).insert(ignore_permissions=True)

	return {"lead_name": doc.name, "action": action}


@frappe.whitelist(methods=["POST"])
def ingest_vaniki_lead() -> dict:
	"""Upsert a Vaniki lead (enquiry, signup, order, WhatsApp, Meta) with deduplication & note."""
	raw = frappe.request.get_data(as_text=True) if getattr(frappe, "request", None) else ""
	data = json.loads(raw) if raw else dict(frappe.form_dict)
	return _ingest_payload(data)


@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])  # nosemgrep: guest-whitelisted-method
def meta_webhook():
	"""Meta (Facebook/Instagram) Lead Ads webhook verification (GET) and leadgen ingestion (POST)."""
	if frappe.request.method == "GET":
		mode = frappe.form_dict.get("hub.mode")
		token = frappe.form_dict.get("hub.verify_token")
		challenge = frappe.form_dict.get("hub.challenge")
		expected = frappe.conf.get("meta_verify_token") or ""
		if mode == "subscribe" and expected and token == expected:
			frappe.local.response["type"] = "page"
			frappe.local.response["http_status_code"] = 200
			return challenge
		frappe.throw(_("Invalid Meta verify token"), frappe.PermissionError)

	raw = frappe.request.get_data(as_text=True) or "{}"
	body = json.loads(raw)
	access_token = frappe.conf.get("meta_page_access_token")
	if not access_token:
		frappe.throw(_("meta_page_access_token is not configured in site_config.json"))

	results = []
	for entry in body.get("entry") or []:
		for change in entry.get("changes") or []:
			if change.get("field") != "leadgen":
				continue
			val = change.get("value") or {}
			leadgen_id = val.get("leadgen_id")
			if not leadgen_id:
				continue

			resp = requests.get(
				f"https://graph.facebook.com/v21.0/{leadgen_id}",
				params={"access_token": access_token, "fields": "field_data,ad_name,campaign_name,form_id"},
				timeout=10,
			)
			resp.raise_for_status()
			lead_json = resp.json()

			fields = {
				item["name"].lower(): (item.get("values") or [""])[0]
				for item in lead_json.get("field_data") or []
			}
			full_name = fields.get("full_name") or fields.get("name") or ""
			first, _, last = full_name.strip().partition(" ")
			payload = {
				"first_name": first or fields.get("first_name") or "Meta Lead",
				"last_name": last or fields.get("last_name") or "",
				"email": fields.get("email"),
				"mobile_no": fields.get("phone_number") or fields.get("phone"),
				"source": "Meta Lead Ads (Facebook/Instagram)",
				"platform": "Meta",
				"lead_category": "Meta Lead Ad",
				"address": {"city": fields.get("city"), "state": fields.get("state")},
				"utm": {
					"utm_source": "meta",
					"utm_campaign": lead_json.get("campaign_name"),
					"utm_content": lead_json.get("ad_name"),
				},
				"enquiry": {
					"subject": f"Meta Lead Form {val.get('form_id') or ''}".strip(),
					"message": json.dumps(fields, ensure_ascii=False),
				},
			}
			results.append(_ingest_payload(payload))

	return {"status": "ok", "processed": results}
