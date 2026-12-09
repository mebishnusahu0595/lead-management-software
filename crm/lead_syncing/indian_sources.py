"""IndiaMART and JustDial leads, saved into CRM Lead the same way Facebook leads are.

IndiaMART is pulled on the Lead Sync Source schedule (Pull API v2).
JustDial pushes each lead to the `justdial` webhook below.
"""

import hmac
from datetime import timedelta
from zoneinfo import ZoneInfo

import frappe
from frappe.integrations.utils import make_get_request
from frappe.utils import escape_html, get_datetime, get_system_timezone, now_datetime
from frappe.utils.password import get_decrypted_password

INDIAMART_URL = "https://mapi.indiamart.com/wservce/crm/crmListing/v2/"
IST = ZoneInfo("Asia/Kolkata")
# IndiaMART: at most 7 days per call; each run re-reads 5 minutes before the last one
# (their recommended strategy), and UNIQUE_QUERY_ID skips leads already imported.
INDIAMART_MAX_WINDOW = timedelta(days=7)
INDIAMART_OVERLAP = timedelta(minutes=5)
INDIAMART_NO_LEADS = 204


def save_lead(source_name, source_type, external_id, lead, note=None, raw=None, raise_exception=False):
	"""Create one CRM Lead, skip one already imported, and log failures like the Facebook sync."""
	key = f"{source_type}:{external_id}"
	if frappe.db.exists("CRM Lead", {"external_lead_id": key}):
		return

	if not frappe.db.exists("CRM Lead Source", source_type):
		frappe.get_doc({"doctype": "CRM Lead Source", "source_name": source_type}).insert(ignore_permissions=True)

	try:
		doc = frappe.get_doc(
			{"doctype": "CRM Lead", **lead, "source": source_type, "external_lead_id": key}
		).insert(ignore_permissions=True)
		if note:
			frappe.get_doc(
				{
					"doctype": "FCRM Note",
					"title": f"{source_type} enquiry",
					"content": note,
					"reference_doctype": "CRM Lead",
					"reference_docname": doc.name,
				}
			).insert(ignore_permissions=True)
		return doc
	except Exception as e:
		frappe.get_doc(
			{
				"doctype": "Failed Lead Sync Log",
				"type": "Duplicate" if isinstance(e, frappe.UniqueValidationError) else "Failure",
				"lead_data": frappe.as_json(raw),
				"source": source_name,
				"traceback": frappe.get_traceback(with_context=True),
			}
		).insert(ignore_permissions=True)
		if raise_exception:
			raise


def split_name(full_name, fallback):
	first, _, last = (full_name or "").strip().partition(" ")
	return first or fallback, last.strip()


def clean_phone(value):
	"""IndiaMART sends "+91-9876543210"."""
	return (value or "").replace("-", "").replace(" ", "") or None


def note_html(pairs):
	return "".join(f"<p><b>{label}:</b> {escape_html(str(value))}</p>" for label, value in pairs if value)


# ---------------------------------------------------------------- IndiaMART


def indiamart_lead(r):
	mobile = clean_phone(r.get("SENDER_MOBILE"))
	first, last = split_name(r.get("SENDER_NAME"), mobile or "IndiaMART Buyer")
	return {
		"first_name": first,
		"last_name": last,
		"email": r.get("SENDER_EMAIL") or None,
		"mobile_no": mobile,
		"phone": clean_phone(r.get("SENDER_PHONE")),
		"organization": r.get("SENDER_COMPANY") or None,
	}


def indiamart_note(r):
	place = ", ".join(
		x for x in (r.get("SENDER_ADDRESS"), r.get("SENDER_CITY"), r.get("SENDER_STATE"), r.get("SENDER_PINCODE")) if x
	)
	return note_html(
		[
			("Product", r.get("QUERY_PRODUCT_NAME")),
			("Category", r.get("QUERY_MCAT_NAME")),
			("Subject", r.get("SUBJECT")),
			("Message", r.get("QUERY_MESSAGE")),
			("Address", place),
			("Other mobile", r.get("SENDER_MOBILE_ALT")),
			("Other email", r.get("SENDER_EMAIL_ALT")),
			("Enquiry type", r.get("QUERY_TYPE")),
			("Enquiry time", r.get("QUERY_TIME")),
		]
	)


def indiamart_external_id(r):
	return r.get("UNIQUE_QUERY_ID") or f"{r.get('SENDER_MOBILE')}-{r.get('QUERY_TIME')}"


def indiamart_time(value):
	"""Site time -> IndiaMART's IST format, e.g. 01-Jan-202209:00:00 (no space)."""
	local = get_datetime(value).replace(tzinfo=ZoneInfo(get_system_timezone()))
	return local.astimezone(IST).strftime("%d-%b-%Y%H:%M:%S")


def sync_indiamart(source):
	started_at = now_datetime()
	start = started_at - timedelta(days=1)
	if source.last_synced_at:
		start = get_datetime(source.last_synced_at) - INDIAMART_OVERLAP
	start = max(start, started_at - INDIAMART_MAX_WINDOW)

	response = make_get_request(
		INDIAMART_URL,
		params={
			"glusr_crm_key": source.get_password("access_token"),
			"start_time": indiamart_time(start),
			"end_time": indiamart_time(started_at),
		},
	)
	code = response.get("CODE")
	if code not in (200, INDIAMART_NO_LEADS):
		frappe.throw(frappe._("IndiaMART: {0}").format(response.get("MESSAGE") or code))

	for r in response.get("RESPONSE") or []:
		save_lead(source.name, "IndiaMART", indiamart_external_id(r), indiamart_lead(r), indiamart_note(r), r)

	frappe.db.set_value("Lead Sync Source", source.name, "last_synced_at", started_at)


# ---------------------------------------------------------------- JustDial

# JustDial doesn't publish its push format; these are the names CRMs commonly receive.
# Anything else it sends still lands in the note, so nothing is lost.
JUSTDIAL_KNOWN = {"leadid", "name", "prefix", "mobile", "phone", "email", "company"}


def justdial_lead(d):
	mobile = clean_phone(d.get("mobile"))
	first, last = split_name(d.get("name"), mobile or "JustDial Lead")
	return {
		"first_name": first,
		"last_name": last,
		"email": d.get("email") or None,
		"mobile_no": mobile,
		"phone": clean_phone(d.get("phone")),
		"organization": d.get("company") or None,
	}


def justdial_note(d):
	return note_html([(k.replace("_", " ").title(), v) for k, v in d.items() if k not in JUSTDIAL_KNOWN])


def justdial_external_id(d):
	return d.get("leadid") or f"{d.get('mobile')}-{d.get('date')}-{d.get('time')}"


def find_justdial_source(key):
	for name in frappe.get_all("Lead Sync Source", {"type": "JustDial", "enabled": 1}, pluck="name"):
		secret = get_decrypted_password("Lead Sync Source", name, "access_token", raise_exception=False)
		if secret and key and hmac.compare_digest(secret, key):
			return name


@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
def justdial(key: str | None = None, **data):
	"""Webhook JustDial calls for every lead: /api/method/crm.lead_syncing.indian_sources.justdial?key=..."""
	source = find_justdial_source(key)
	if not source:
		raise frappe.PermissionError

	data.pop("cmd", None)
	frappe.set_user("Administrator")
	save_lead(source, "JustDial", justdial_external_id(data), justdial_lead(data), justdial_note(data), data)
	frappe.db.set_value("Lead Sync Source", source, "last_synced_at", now_datetime())
	# JustDial calls with GET, and Frappe rolls back GET requests unless we commit
	frappe.db.commit()  # nosemgrep
	return "RECEIVED"


def retry(source, lead_data):
	"""Re-import one lead from a Failed Lead Sync Log."""
	if source.type == "IndiaMART":
		args = (indiamart_external_id(lead_data), indiamart_lead(lead_data), indiamart_note(lead_data))
	else:
		args = (justdial_external_id(lead_data), justdial_lead(lead_data), justdial_note(lead_data))
	return save_lead(source.name, source.type, *args, raw=lead_data, raise_exception=True)
