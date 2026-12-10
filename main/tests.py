from datetime import date
from decimal import Decimal
from django.test import TestCase
from django.urls import reverse
from .models import User, Admin, Category, Event, Booking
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
