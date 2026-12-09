import frappe

APP_NAME = "Vaniki CRM"
LOGO_URL = "/assets/crm/images/logo.png"
FAVICON_URL = "/assets/crm/images/favicon.png"


def apply_branding():
	"""Show the client's name and logo instead of "Frappe", disable telemetry, and open the CRM after login."""
	frappe.db.set_single_value(
		"System Settings",
		{"app_name": APP_NAME, "default_app": "crm", "enable_telemetry": 0},
	)
	frappe.db.set_single_value(
		"Website Settings",
		{
			"app_name": APP_NAME,
			"app_logo": LOGO_URL,
			"splash_image": LOGO_URL,
			"favicon": FAVICON_URL,
		},
	)
	if frappe.db.exists("DocType", "CRM Dropdown Item"):
		frappe.db.delete(
			"CRM Dropdown Item",
			{"parent": "FCRM Settings", "name1": ["in", ["about", "login_to_fc"]]},
		)
	if frappe.db.exists("OAuth Client", "mcp-gateway"):
		frappe.delete_doc("OAuth Client", "mcp-gateway", ignore_permissions=True)


def hide_framework_apps(bootinfo):
	"""Keep Framework (and Studio/Flow inside it) off the apps screen, so only the CRM shows.
	Admins can still open the Desk directly at /desk."""
	for app in bootinfo.get("app_data") or []:
		if app.get("app_name") == "frappe":
			app["on_apps_screen"] = False
			app["module_icons"] = []
	bootinfo.studio_apps = []
