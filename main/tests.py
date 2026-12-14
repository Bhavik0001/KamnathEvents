import base64
import json
from datetime import date
from decimal import Decimal
from unittest.mock import MagicMock, patch
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from .models import User, Admin, Category, Event, Booking, Subscribe
from .views import consolidate_duplicate_bookings


class BookingConsolidationTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(
            name="Samar Rathod",
            email="samar@example.com",
            password="hashedpassword",
        )
        self.admin = Admin.objects.create(name="Admin", password="adminpassword")
        self.category = Category.objects.create(category_name="Music")
        self.event1 = Event.objects.create(
            title="Music Concerts",
            category=self.category,
            event_date=date(2026, 12, 20),
            venue="Ahmedabad",
            price=Decimal("500.00"),
            description="Concert",
        )
        self.event2 = Event.objects.create(
            title="Tech Summit",
            category=self.category,
            event_date=date(2026, 12, 25),
            venue="Gandhinagar",
            price=Decimal("1000.00"),
            description="Tech event",
        )

    def test_rebooking_same_event_consolidates_quantity(self):
        session = self.client.session
        session["user_id"] = self.user.id
        session["user_name"] = self.user.name
        session.save()

        self.client.get(reverse("book_event", args=[self.event1.id]) + "?qty=2")
        self.client.get(reverse("book_event", args=[self.event1.id]) + "?qty=5")
        self.client.get(reverse("book_event", args=[self.event2.id]) + "?qty=3")

        self.assertEqual(Booking.objects.filter(user=self.user, event=self.event1).count(), 1)
        b1 = Booking.objects.get(user=self.user, event=self.event1)
        self.assertEqual(b1.quantity, 7)
        self.assertEqual(Booking.objects.filter(user=self.user, event=self.event2).count(), 1)

    def test_dashboard_consolidates_existing_duplicates_and_keeps_cancelled(self):
        Booking.objects.create(user=self.user, event=self.event1, quantity=2, booking_date=date(2026, 12, 10), status="Confirmed")
        Booking.objects.create(user=self.user, event=self.event1, quantity=5, booking_date=date(2026, 12, 10), status="Confirmed")
        Booking.objects.create(user=self.user, event=self.event1, quantity=8, booking_date=date(2026, 12, 10), status="Confirmed")
        Booking.objects.create(user=self.user, event=self.event1, quantity=1, booking_date=date(2026, 12, 9), status="Cancelled")

        session = self.client.session
        session["admin_id"] = self.admin.id
        session.save()

        resp = self.client.get(reverse("admin_dashboard"))
        self.assertEqual(resp.status_code, 200)

        active = Booking.objects.filter(user=self.user, event=self.event1).exclude(status="Cancelled")
        self.assertEqual(active.count(), 1)
        self.assertEqual(active.first().quantity, 15)
        self.assertEqual(Booking.objects.filter(user=self.user, event=self.event1, status="Cancelled").count(), 1)
        self.assertContains(resp, f'data-bs-target="#eventCustomersModal{self.event1.id}"')
        self.assertContains(resp, "Samar Rathod")
        self.assertContains(resp, "samar@example.com")

    def test_homepage_and_events_render_dynamic_booked_count_including_zero(self):
        Booking.objects.create(user=self.user, event=self.event1, quantity=3, booking_date=date(2026, 12, 10), status="Confirmed")
        Booking.objects.create(user=self.user, event=self.event1, quantity=2, booking_date=date(2026, 12, 9), status="Cancelled")

        for url_name in ("home", "events"):
            resp = self.client.get(reverse(url_name))
            self.assertEqual(resp.status_code, 200)
            self.assertContains(resp, 'data-booked="1"')
            self.assertContains(resp, 'data-booked="0"')
            self.assertNotContains(resp, 'data-booked="12"')

    def test_forgot_password_reset_and_index_animation_present(self):
        for url_name in ("home", "events", "about", "contact"):
            page_resp = self.client.get(reverse(url_name))
            self.assertEqual(page_resp.status_code, 200)
            self.assertContains(page_resp, "indexAmbientBackdrop")

        home_resp = self.client.get(reverse("home"))
        self.assertContains(home_resp, "forgotPasswordForm")
        self.assertContains(home_resp, "Forgot Password?")
        self.assertContains(home_resp, "hero-left-cream")
        self.assertContains(home_resp, "counter-dark-events-band")
        self.assertContains(home_resp, "#ECA024")

        # Reject unknown email
        bad_resp = self.client.post(
            reverse("index"),
            {
                "form_type": "forgot_password",
                "email": "unknown@example.com",
                "new_password": "newpass123",
                "confirm_new_password": "newpass123",
                "ajax": "1",
            },
        )
        self.assertEqual(bad_resp.status_code, 400)

        # Reset existing user password and sign in with new password
        ok_resp = self.client.post(
            reverse("index"),
            {
                "form_type": "forgot_password",
                "email": "samar@example.com",
                "new_password": "newpass123",
                "confirm_new_password": "newpass123",
                "ajax": "1",
            },
        )
        self.assertEqual(ok_resp.status_code, 200)
        self.assertTrue(ok_resp.json().get("reset_done"))

        login_resp = self.client.post(
            reverse("index"),
            {
                "form_type": "login",
                "email": "samar@example.com",
                "password": "newpass123",
                "ajax": "1",
            },
        )
        self.assertEqual(login_resp.status_code, 200)
        self.assertTrue(login_resp.json().get("success"))

    def test_signup_name_allows_only_text_and_login_validates_email(self):
        for bad_name in ("bhavik@123", "User123", "John_Doe!", "12345"):
            resp = self.client.post(
                reverse("index"),
                {
                    "form_type": "signup",
                    "name": bad_name,
                    "email": "newuser@example.com",
                    "password": "secret123",
                    "confirm_password": "secret123",
                    "ajax": "1",
                },
            )
            self.assertEqual(resp.status_code, 400)
            self.assertIn("only letters", resp.json().get("error", "").lower())

        good_resp = self.client.post(
            reverse("index"),
            {
                "form_type": "signup",
                "name": "Bhavik Anjani",
                "email": "bhaviknew@example.com",
                "password": "secret123",
                "confirm_password": "secret123",
                "ajax": "1",
            },
        )
        self.assertEqual(good_resp.status_code, 200)
        self.assertTrue(good_resp.json().get("success"))

        bad_login = self.client.post(
            reverse("index"),
            {
                "form_type": "login",
                "email": "not-an-email",
                "password": "secret123",
                "ajax": "1",
            },
        )
        self.assertEqual(bad_login.status_code, 400)
        self.assertIn("valid email", bad_login.json().get("error", "").lower())

    def test_subscribe_confirmation_and_admin_event_notifications(self):
        mail.outbox.clear()

        # 1. Invalid email rejected
        bad_sub = self.client.post(
            reverse("subscribe"),
            {"email": "bad@invalid"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(bad_sub.status_code, 400)
        self.assertEqual(len(mail.outbox), 0)

        # 2. Valid subscription sends welcome email
        ok_sub = self.client.post(
            reverse("subscribe"),
            {"email": "fan1@example.com"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(ok_sub.status_code, 200)
        self.assertEqual(ok_sub.json().get("status"), "success")
        self.assertTrue(Subscribe.objects.filter(email="fan1@example.com").exists())
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Subscription Confirmed", mail.outbox[0].subject)
        self.assertIn("Music Concerts", mail.outbox[0].body)
        self.assertEqual(mail.outbox[0].to, ["fan1@example.com"])

        # 3. Duplicate subscription does not resend confirmation email
        dup_sub = self.client.post(
            reverse("subscribe"),
            {"email": "FAN1@example.com"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(dup_sub.status_code, 200)
        self.assertEqual(dup_sub.json().get("status"), "info")
        self.assertEqual(len(mail.outbox), 1)

        # Add a second subscriber
        Subscribe.objects.create(email="fan2@example.com")

        # Login as admin
        session = self.client.session
        session["admin_id"] = self.admin.id
        session.save()

        # 4. Admin adds a new event -> emails both subscribers via BCC
        mail.outbox.clear()
        self.client.post(
            reverse("add_event"),
            {
                "title": "Navratri Mega Night",
                "category": self.category.id,
                "event_date": "2026-10-20",
                "venue": "GMDC Ground, Ahmedabad",
                "price": "799.00",
                "description": "Grand Garba festival",
            },
        )
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("New Event Added: Navratri Mega Night", mail.outbox[0].subject)
        self.assertCountEqual(mail.outbox[0].bcc, ["fan1@example.com", "fan2@example.com"])

        # 5. Admin updates event -> emails both subscribers via BCC
        mail.outbox.clear()
        created_event = Event.objects.get(title="Navratri Mega Night")
        self.client.post(
            reverse("edit_event", args=[created_event.id]),
            {
                "title": "Navratri Mega Night Updated",
                "category": self.category.id,
                "event_date": "2026-10-21",
                "venue": "GMDC Ground, Ahmedabad",
                "price": "699.00",
                "description": "Updated dates and price",
            },
        )
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Event Details Updated: Navratri Mega Night Updated", mail.outbox[0].subject)
        self.assertCountEqual(mail.outbox[0].bcc, ["fan1@example.com", "fan2@example.com"])

    def test_dashboard_renders_new_saas_ui_and_chartjs_payload(self):
        Booking.objects.create(
            user=self.user,
            event=self.event1,
            quantity=3,
            booking_date=date(2026, 12, 10),
            status="Confirmed",
        )
        session = self.client.session
        session["admin_id"] = self.admin.id
        session["admin_name"] = "Admin"
        session.save()

        resp = self.client.get(reverse("admin_dashboard"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "chart.js")
        self.assertContains(resp, 'id="bookingTrafficChart"')
        self.assertContains(resp, 'id="reportsEventChart"')
        self.assertContains(resp, 'id="reportsCategoryChart"')
        self.assertContains(resp, 'id="dashboardChartData"')
        self.assertContains(resp, "Upcoming Events")
        self.assertContains(resp, "Activity")
        self.assertContains(resp, "Browse All Events")
        self.assertContains(resp, 'id="browseEventsGrid"')
        self.assertContains(resp, 'id="eventDateFilter"')
        self.assertContains(resp, 'id="eventCategoryFilter"')
        self.assertContains(resp, f'id="editEventModal{self.event1.id}"')
        self.assertContains(resp, "100%")
        self.assertContains(resp, "3 Tickets sold")
        self.assertContains(resp, 'id="customerNoMatchRow"')
        self.assertContains(resp, "No customer data found")
        self.assertContains(resp, 'id="adminProfileModal"')

    def test_admin_profile_update_validation_and_login_with_new_credentials(self):
        session = self.client.session
        session["admin_id"] = self.admin.id
        session["admin_name"] = self.admin.name
        session.save()

        url = reverse("update_admin_profile")

        # 1. Wrong current password rejected
        bad_pw = self.client.post(
            url,
            {
                "new_username": "SuperAdmin",
                "current_password": "wrongpassword",
                "new_password": "newadmin123",
                "confirm_password": "newadmin123",
                "ajax": "1",
            },
        )
        self.assertEqual(bad_pw.status_code, 400)
        self.assertIn("current password is incorrect", bad_pw.json().get("error", "").lower())

        # 2. Invalid username characters rejected
        bad_user = self.client.post(
            url,
            {
                "new_username": "admin@###",
                "current_password": "adminpassword",
                "new_password": "",
                "confirm_password": "",
                "ajax": "1",
            },
        )
        self.assertEqual(bad_user.status_code, 400)

        # 3. Mismatched new passwords rejected
        mismatch_pw = self.client.post(
            url,
            {
                "new_username": "SuperAdmin",
                "current_password": "adminpassword",
                "new_password": "newadmin123",
                "confirm_password": "different123",
                "ajax": "1",
            },
        )
        self.assertEqual(mismatch_pw.status_code, 400)
        self.assertIn("do not match", mismatch_pw.json().get("error", "").lower())

        # 4. Valid update persists to Admin table and allows re-login
        ok_resp = self.client.post(
            url,
            {
                "new_username": "SuperAdmin",
                "current_password": "adminpassword",
                "new_password": "newadmin123",
                "confirm_password": "newadmin123",
                "ajax": "1",
            },
        )
        self.assertEqual(ok_resp.status_code, 200)
        self.assertTrue(ok_resp.json().get("success"))
        self.assertEqual(ok_resp.json().get("admin_name"), "SuperAdmin")

        self.admin.refresh_from_db()
        self.assertEqual(self.admin.name, "SuperAdmin")

        # Log out -> redirects to home (not admin_login) with logout popup message, then verify login with new credentials works
        logout_resp = self.client.get(reverse("admin_logout"), follow=True)
        self.assertRedirects(logout_resp, reverse("home"))
        self.assertContains(logout_resp, "Account has been logged out.")
        self.assertNotIn("admin_id", self.client.session)

        login_resp = self.client.post(
            reverse("admin_login"),
            {"username": "SuperAdmin", "password": "newadmin123"},
        )
        self.assertEqual(login_resp.status_code, 302)

    @override_settings(
        GMAIL_API_CLIENT_ID="test-client-id",
        GMAIL_API_CLIENT_SECRET="test-client-secret",
        GMAIL_API_REFRESH_TOKEN="test-refresh-token",
        DEFAULT_FROM_EMAIL="Kamnath Events <sender@gmail.com>",
    )
    @patch("main.views.urllib.request.urlopen")
    def test_gmail_api_subscribe_calling_flow(self, mock_urlopen):
        token_resp = MagicMock()
        token_resp.__enter__.return_value.read.return_value = json.dumps(
            {"access_token": "ya29.mock-access-token"}
        ).encode("utf-8")

        send_resp = MagicMock()
        send_resp.__enter__.return_value.read.return_value = json.dumps(
            {"id": "msg_12345", "threadId": "thr_12345"}
        ).encode("utf-8")

        mock_urlopen.side_effect = [token_resp, send_resp]

        resp = self.client.post(
            reverse("subscribe"),
            {"email": "mobileuser@gmail.com"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json().get("status"), "success")
        self.assertIn("confirmation email has been sent", resp.json().get("message", ""))

        self.assertEqual(mock_urlopen.call_count, 2)
        first_req = mock_urlopen.call_args_list[0].args[0]
        second_req = mock_urlopen.call_args_list[1].args[0]

        self.assertEqual(first_req.full_url, "https://oauth2.googleapis.com/token")
        self.assertEqual(second_req.full_url, "https://gmail.googleapis.com/gmail/v1/users/me/messages/send")
        self.assertEqual(second_req.headers.get("Authorization"), "Bearer ya29.mock-access-token")

        sent_body = json.loads(second_req.data.decode("utf-8"))
        decoded_raw = base64.urlsafe_b64decode(sent_body["raw"].encode("ascii")).decode("utf-8", errors="ignore")
        self.assertIn("mobileuser@gmail.com", decoded_raw)
        self.assertIn("Subscription Confirmed", decoded_raw)
        self.assertIn("Music Concerts", decoded_raw)



