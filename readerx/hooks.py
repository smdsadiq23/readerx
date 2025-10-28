app_name = "readerx"
app_title = "ReaderX"
app_publisher = "CognitionX Logic India Privte Limited"
app_description = "Parsing PDF documents and Extracting Data"
app_email = "support@cognitionx.tech"
app_license = "mit"

# Apps
# ------------------

# required_apps = []

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "readerx",
# 		"logo": "/assets/readerx/logo.png",
# 		"title": "ReaderX",
# 		"route": "/readerx",
# 		"has_permission": "readerx.api.permission.has_app_permission"
# 	}
# ]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/readerx/css/readerx.css"
# app_include_js = "/assets/readerx/js/readerx.js"

# include js, css files in header of web template
# web_include_css = "/assets/readerx/css/readerx.css"
# web_include_js = "/assets/readerx/js/readerx.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "readerx/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "readerx/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "readerx.utils.jinja_methods",
# 	"filters": "readerx.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "readerx.install.before_install"
# after_install = "readerx.install.after_install"

# Uninstallation
# ------------

# before_uninstall = "readerx.uninstall.before_uninstall"
# after_uninstall = "readerx.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "readerx.utils.before_app_install"
# after_app_install = "readerx.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "readerx.utils.before_app_uninstall"
# after_app_uninstall = "readerx.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "readerx.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# DocType Class
# ---------------
# Override standard doctype classes

# override_doctype_class = {
# 	"ToDo": "custom_app.overrides.CustomToDo"
# }

# Document Events
# ---------------
# Hook on document methods and events

# doc_events = {
# 	"*": {
# 		"on_update": "method",
# 		"on_cancel": "method",
# 		"on_trash": "method"
# 	}
# }

# Scheduled Tasks
# ---------------

# scheduler_events = {
# 	"all": [
# 		"readerx.tasks.all"
# 	],
# 	"daily": [
# 		"readerx.tasks.daily"
# 	],
# 	"hourly": [
# 		"readerx.tasks.hourly"
# 	],
# 	"weekly": [
# 		"readerx.tasks.weekly"
# 	],
# 	"monthly": [
# 		"readerx.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "readerx.install.before_tests"

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "readerx.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "readerx.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["readerx.utils.before_request"]
# after_request = ["readerx.utils.after_request"]

# Job Events
# ----------
# before_job = ["readerx.utils.before_job"]
# after_job = ["readerx.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"readerx.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

fixtures = [
    # --- ReaderX master config ---
    # Document kinds you actually use (SO, etc.)
    {"dt": "RX Document Kind", "filters": [["doc_kind_code", "in", ["SO", "item"]]]},

    # Parsing Config for this format (child rows come along automatically)
    {"dt": "RX Parsing Config", "filters": [["name", "in", ["SO-Format-brand-1", "ITEM-Format-brand-1"]]]},

    # Taxonomy Mapping for this format (with all child rows)
    # (company and doc kind are in the record; we still filter by name to be precise)
    {"dt": "RX Taxonomy Mapping", "filters": [["name", "in", ["SO-GENERIC-brand-1", "ITEM-GENERIC-brand-1"]]]},
]