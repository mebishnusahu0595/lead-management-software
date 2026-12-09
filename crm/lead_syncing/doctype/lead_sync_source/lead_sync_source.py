# Copyright (c) 2025, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from crm.lead_syncing.doctype.lead_sync_source.facebook import (
	FacebookSyncSource,
	fetch_and_store_pages_from_facebook,
)
from crm.lead_syncing.indian_sources import sync_indiamart


class LeadSyncSource(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		access_token: DF.Password
		background_sync_frequency: DF.Literal[
			"Every 5 Minutes", "Every 10 Minutes", "Every 15 Minutes", "Hourly", "Daily", "Monthly"
		]
		enabled: DF.Check
		facebook_lead_form: DF.Link | None
		facebook_page: DF.Link | None
		last_synced_at: DF.Datetime | None
		type: DF.Literal["Facebook", "IndiaMART", "JustDial"]
	# end: auto-generated types

	def validate(self):
		self.validate_access_token()
		self.validate_same_fb_form_active()

	def validate_access_token(self):
		if self.type == "JustDial" and not self.access_token:
			# the secret JustDial puts in the webhook URL
			self.access_token = frappe.generate_hash(length=32)
		if not self.access_token:
			label = _("API Key") if self.type == "IndiaMART" else _("Access Token")
			frappe.throw(_("{0} is required for {1}").format(label, self.type))

	def validate_same_fb_form_active(self):
		if not self.enabled:
			return

		if not self.facebook_lead_form:
			return

		already_active = frappe.db.exists(
			"Lead Sync Source",
			{"enabled": 1, "facebook_lead_form": self.facebook_lead_form, "name": ["!=", self.name]},
		)

		if already_active:
			frappe.throw(frappe._("A lead sync source is already enabled for this Facebook Lead Form!"))

	def before_insert(self):
		if self.type == "Facebook" and self.access_token:
			fetch_and_store_pages_from_facebook(self.access_token)
		# rest of the source types can be added here

	@frappe.whitelist()
	def get_webhook_url(self):
		"""The URL to give JustDial; it carries this source's secret key."""
		if self.type != "JustDial":
			return None
		key = self.get_password("access_token")
		return frappe.utils.get_url(f"/api/method/crm.lead_syncing.indian_sources.justdial?key={key}")

	@frappe.whitelist()
	def sync_leads(self):
		if self.type == "JustDial":
			frappe.throw(_("JustDial sends leads to the webhook URL by itself; there is nothing to sync."))

		if frappe.conf.developer_mode:
			self._sync_leads()
			return

		frappe.enqueue_doc(self.doctype, self.name, "_sync_leads", queue="long")

	def _sync_leads(self):
		if self.type == "Facebook" and self.access_token:
			if not self.facebook_lead_form:
				frappe.throw(frappe._("Please select a lead gen form before syncing!"))

			FacebookSyncSource(self.get_password("access_token"), self.facebook_lead_form).sync()
		elif self.type == "IndiaMART":
			sync_indiamart(self)
