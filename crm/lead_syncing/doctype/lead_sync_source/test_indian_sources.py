from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from crm.lead_syncing import indian_sources
from crm.lead_syncing.indian_sources import indiamart_time, justdial

IM_LEAD = {
	"UNIQUE_QUERY_ID": "2911234567",
	"QUERY_TYPE": "W",
	"QUERY_TIME": "2026-12-02 10:15:00",
	"SENDER_NAME": "Ramesh Kumar Gupta",
	"SENDER_MOBILE": "+91-9876543210",
	"SENDER_EMAIL": "ramesh.test@example.com",
	"SENDER_COMPANY": "Gupta Traders",
	"SENDER_CITY": "Indore",
	"QUERY_PRODUCT_NAME": "Organic Fertilizer",
	"QUERY_MESSAGE": "Need 500 kg <b>price</b>",
}


def get_lead(key):
	return frappe.get_doc("CRM Lead", {"external_lead_id": key})


class IntegrationTestIndianSources(IntegrationTestCase):
	def make_source(self, type, **kw):
		return frappe.get_doc(
			{"doctype": "Lead Sync Source", "__newname": f"Test {type} {frappe.generate_hash(length=6)}", "type": type, **kw}
		).insert(ignore_permissions=True)

	def test_indiamart_sync_creates_lead_once(self):
		source = self.make_source("IndiaMART", access_token="test-key")
		response = {"CODE": 200, "STATUS": "SUCCESS", "RESPONSE": [IM_LEAD]}
		with patch.object(indian_sources, "make_get_request", return_value=response) as request:
			source._sync_leads()
			source.reload()
			source._sync_leads()  # same lead again must not duplicate

		self.assertEqual(request.call_args.kwargs["params"]["glusr_crm_key"], "test-key")
		lead = get_lead("IndiaMART:2911234567")
		self.assertEqual((lead.first_name, lead.last_name), ("Ramesh", "Kumar Gupta"))
		self.assertEqual(lead.mobile_no, "+919876543210")
		self.assertEqual((lead.source, lead.organization), ("IndiaMART", "Gupta Traders"))
		self.assertEqual(frappe.db.count("CRM Lead", {"external_lead_id": "IndiaMART:2911234567"}), 1)

		note = frappe.get_value("FCRM Note", {"reference_docname": lead.name}, "content")
		self.assertIn("Organic Fertilizer", note)
		self.assertIn("&lt;b&gt;price", note)  # buyer text is escaped, not rendered as HTML

	def test_indiamart_error_is_raised(self):
		source = self.make_source("IndiaMART", access_token="bad-key")
		bad = {"CODE": 401, "STATUS": "FAILURE", "MESSAGE": "Pull API Key is incorrect"}
		with patch.object(indian_sources, "make_get_request", return_value=bad):
			self.assertRaises(frappe.ValidationError, source._sync_leads)

	def test_indiamart_time_format(self):
		# IndiaMART wants IST, month name, no space between date and time
		with patch.object(indian_sources, "get_system_timezone", return_value="UTC"):
			self.assertEqual(indiamart_time("2026-01-05 03:30:00"), "05-Jan-202609:00:00")

	def test_justdial_webhook(self):
		source = self.make_source("JustDial")
		self.assertTrue(source.access_token)  # key generated automatically
		key = source.get_password("access_token")
		self.assertIn(f"?key={key}", source.get_webhook_url())

		with self.assertRaises(frappe.PermissionError):
			justdial(key="wrong", leadid="JD1", name="X")

		user = frappe.session.user
		try:
			with patch.object(frappe.db, "commit") as commit:  # keep test data inside the test transaction
				self.assertEqual(
					justdial(key=key, leadid="JD1", name="Sunita Sharma", mobile="9811111111", category="Seeds"),
					"RECEIVED",
				)
			commit.assert_called_once()  # GET webhooks are rolled back without it
		finally:
			frappe.set_user(user)
		lead = get_lead("JustDial:JD1")
		self.assertEqual((lead.first_name, lead.mobile_no, lead.source), ("Sunita", "9811111111", "JustDial"))
