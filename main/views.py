from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.models import User as DjangoAuthUser
from django.contrib.auth.hashers import make_password, check_password
from django.utils import timezone
from django.http import HttpResponse, JsonResponse
from django.conf import settings
from reportlab.pdfgen import canvas
from reportlab.lib.colors import HexColor
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from django.core.mail import EmailMultiAlternatives
from django.utils.html import escape
import textwrap
import os
import io
import re
import json
import base64
import logging
import urllib.parse
import urllib.request

logger = logging.getLogger(__name__)
from .models import User
from .models import Contact
from .models import Admin
from .models import Subscribe
from .models import Event
from .models import Category
from .models import Booking
from django.db import transaction
from django.db.models import Count, Sum, F, Prefetch, Q
from django.db.models.functions import Coalesce


def consolidate_duplicate_bookings():
    """Merge duplicate active (non-cancelled) bookings for the same user and event into one record."""
    active_bookings = list(
        Booking.objects.exclude(status="Cancelled").order_by("id")
    )
    grouped = {}
    for b in active_bookings:
        key = (getattr(b, "user_id", None), getattr(b, "event_id", None))
        grouped.setdefault(key, []).append(b)

    if not any(len(items) > 1 for items in grouped.values()):
        return

    with transaction.atomic():
        for items in grouped.values():
            if len(items) <= 1:
                continue
            primary = items[0]
            total_qty = sum(int(getattr(item, "quantity", 1) or 1) for item in items)
            dates = [item.booking_date for item in items if item.booking_date]
            any_confirmed = any((item.status or "") == "Confirmed" for item in items)

            primary.quantity = total_qty
            if dates:
                primary.booking_date = max(dates)
            if any_confirmed:
                primary.status = "Confirmed"
            primary.save(update_fields=["quantity", "booking_date", "status"])

            duplicate_ids = [item.id for item in items[1:]]
            Booking.objects.filter(id__in=duplicate_ids).delete()


def is_admin_authenticated(request):
    """Verify whether current session or user is an authenticated administrator."""
    user = getattr(request, "user", None)
    return bool(
        request.session.get("admin_id")
        or (user and getattr(user, "is_authenticated", False) and (getattr(user, "is_staff", False) or getattr(user, "is_superuser", False)))
    )


def ensure_default_events():
    """Ensure essential events and categories exist on fresh database install so ticket booking never fails."""
    if Event.objects.exists() or Category.objects.exists():
        return
    try:
        from datetime import date
        cat_map = {}
        for c_name in ["Fashion", "Music", "Comedy", "Technology", "Sports", "Workshop", "Business", "Art"]:
            c, _ = Category.objects.get_or_create(category_name=c_name)
            cat_map[c_name.lower()] = c

        events_defs = [
            (1, "Gujarat Fashion Week 2026", cat_map.get("fashion", cat_map.get("art")), "Grand Ballroom, Ahmedabad", 5999.00, date(2026, 10, 25), "events/fashion.jpg", "Experience the latest fashion trends, creative collections and stylish designs presented by talented designers."),
            (2, "Ahmedabad Music Festival", cat_map.get("music"), "GIFT City Arena, Gandhinagar", 999.00, date(2026, 10, 15), "events/music.jpg", "Live concert featuring regional indie bands, acoustics, and electric performances with high-energy production."),
            (3, "Mumbai Standup Comedy Showcase", cat_map.get("comedy", cat_map.get("standup")), "Bandra Auditorium, Mumbai", 499.00, date(2026, 10, 18), "events/comedy.jpg", "An evening of hilarious punchlines and standup routines with top comedians delivering non-stop laughs."),
            (4, "Bengaluru Tech Summit 2026", cat_map.get("technology", cat_map.get("business")), "Whitefield Convention, Bengaluru", 1499.00, date(2026, 10, 24), "events/tech.jpg", "Annual conference covering product engineering, startup growth, and infrastructure with leading innovators."),
            (5, "Inter-City Football Championship", cat_map.get("sports"), "Sardar Patel Stadium, Ahmedabad", 299.00, date(2026, 11, 5), "events/footballl.jpg", "High-octane knockout football tournament featuring premier regional squads competing for the championship cup."),
            (6, "Creative Hands Art & Craft Workshop", cat_map.get("workshop", cat_map.get("art")), "Kanoria Centre for Arts, Ahmedabad", 799.00, date(2026, 11, 12), "events/business.jpg", "Interactive weekend hands-on masterclass focusing on pottery, canvas painting, and modern resin craft.")
        ]
        for e_id, title, cat, venue, price, e_date, img, desc in events_defs:
            if not Event.objects.filter(id=e_id).exists():
                Event.objects.create(
                    id=e_id,
                    title=title,
                    category=cat,
                    venue=venue,
                    price=price,
                    event_date=e_date,
                    image=img,
                    description=desc
                )
    except Exception:
        pass


def events(request):
    ensure_default_events()
    events = Event.objects.all().select_related("category").annotate(
        total_bookings=Count("booking", filter=~Q(booking__status="Cancelled"))
    ).order_by("event_date")
    categories = Category.objects.annotate(
        event_count=Count("event")
    ).order_by("category_name")

    booking_success = request.session.pop(
        "booking_success",
        None
    )
    auth_success = request.session.pop("auth_success", None)
    ticket_id = request.session.get("ticket_id")
    booking_confirmed = request.session.get("booking_confirmed", True)

    return render(
        request,
        "events.html",
        {
            "events": events,
            "categories": categories,
            "booking_success": booking_success,
            "auth_success": auth_success,
            "ticket_id": ticket_id,
            "booking_confirmed": booking_confirmed,
        }
    )


def about(request):
    return render(request, 'about.html')


# ==========================
# ADMIN DASHBOARD
# ==========================

def dashboard(request):
    if not is_admin_authenticated(request):
        return redirect("admin_login")

    consolidate_duplicate_bookings()

    today = timezone.localdate()

    events = list(
        Event.objects.select_related("category")
        .annotate(
            active_bookings_count=Count("booking", filter=~Q(booking__status="Cancelled")),
            passes_sold=Coalesce(Sum("booking__quantity", filter=~Q(booking__status="Cancelled")), 0),
        )
        .order_by("event_date", "id")
    )
    total_active_event_passes = sum(int(ev.passes_sold or 0) for ev in events)
    event_month_map = {}
    for ev in events:
        passes = int(ev.passes_sold or 0)
        ev.sold_share_pct = round((passes / total_active_event_passes) * 100) if total_active_event_passes > 0 else 0
        ev.is_upcoming = ev.event_date >= today
        if ev.event_date:
            em_key = ev.event_date.strftime("%Y-%m")
            event_month_map[em_key] = ev.event_date.strftime("%b, %Y")
    event_months = [
        {"key": k, "label": event_month_map[k]}
        for k in sorted(event_month_map.keys())
    ]
    categories = Category.objects.annotate(
        event_count=Count("event")
    ).order_by("category_name")
    contacts = Contact.objects.all().order_by("-id")

    bookings = Booking.objects.select_related(
        "user",
        "event",
        "event__category",
    ).order_by("id")

    recent_bookings = Booking.objects.select_related(
        "user",
        "event",
        "event__category",
    ).order_by("-id")

    users = User.objects.annotate(
        total_bookings=Count("booking")
    ).order_by("id")

    subscribers = Subscribe.objects.all().order_by("id")

    # ==========================
    # DASHBOARD COUNTS
    # ==========================

    total_events = len(events)
    total_bookings = bookings.count()
    total_customers = users.count()
    new_inquiries = contacts.count()
    total_subscribers = subscribers.count()
    confirmed_bookings_count = Booking.objects.filter(status="Confirmed").count()
    total_passes_sold = (
        Booking.objects.exclude(status="Cancelled").aggregate(total=Sum("quantity"))["total"]
        or 0
    )
    confirmed_rate = round((confirmed_bookings_count / total_bookings) * 100) if total_bookings else 0

    # ==========================
    # REPORTS & UPCOMING EVENTS
    # ==========================

    # Total booking value
    total_booking_value = Booking.objects.aggregate(
        total=Sum(F("event__price") * F("quantity"))
    )["total"] or 0

    # Event performance (with prefetched bookings & customers for View modal)
    event_performance = Event.objects.annotate(
        total_bookings=Count("booking")
    ).select_related(
        "category"
    ).prefetch_related(
        Prefetch(
            "booking_set",
            queryset=Booking.objects.select_related("user").order_by("id")
        )
    ).order_by("-total_bookings")

    # Upcoming events (nearest future dates first, fallback to recent events)
    upcoming_list = list(
        Event.objects.filter(event_date__gte=today)
        .select_related("category")
        .annotate(total_bookings=Count("booking"))
        .order_by("event_date", "id")[:8]
    )
    if not upcoming_list:
        upcoming_list = list(
            Event.objects.select_related("category")
            .annotate(total_bookings=Count("booking"))
            .order_by("-event_date", "id")[:8]
        )

    for ev in upcoming_list:
        ev.days_left = (ev.event_date - today).days
        ev.is_upcoming = ev.days_left >= 0

    # ==========================
    # CHART.JS & FILTER PAYLOAD
    # ==========================

    bookings_analytics = []
    month_map = {}
    booking_years = set()
    for b in bookings:
        b_date = b.booking_date or today
        m_key = b_date.strftime("%Y-%m")
        m_label = b_date.strftime("%b, %Y")
        month_map[m_key] = m_label
        booking_years.add(b_date.year)
        bookings_analytics.append({
            "id": b.id,
            "status": b.status,
            "quantity": int(b.quantity or 1),
            "revenue": float(b.total_price),
            "date": b_date.isoformat(),
            "monthKey": m_key,
            "monthLabel": m_label,
            "eventTitle": b.event.title,
        })

    available_months = [
        {"key": k, "label": month_map[k]}
        for k in sorted(month_map.keys(), reverse=True)
    ]

    dashboard_chart_data = {
        "defaultYear": max(booking_years) if booking_years else today.year,
        "bookings": bookings_analytics,
        "availableMonths": available_months,
        "categories": [
            {"name": c.category_name, "count": int(c.event_count or 0)}
            for c in categories
        ],
        "eventsPerformance": [
            {
                "title": ev.title,
                "bookings": int(ev.total_bookings or 0),
                "category": ev.category.category_name if ev.category else "General",
            }
            for ev in event_performance[:8]
        ],
    }

    # ==========================
    # ACTIVE SECTION
    # ==========================

    active_section = request.GET.get(
        "section",
        "dashboard"
    )

    return render(request, "dashboard.html", {
        "events": events,
        "categories": categories,
        "contacts": contacts,
        "bookings": bookings,
        "recent_bookings": recent_bookings,
        "upcoming_events": upcoming_list,
        "event_months": event_months,
        "users": users,
        "subscribers": subscribers,

        # Dashboard
        "total_events": total_events,
        "total_bookings": total_bookings,
        "total_customers": total_customers,
        "new_inquiries": new_inquiries,
        "total_subscribers": total_subscribers,
        "confirmed_bookings_count": confirmed_bookings_count,
        "confirmed_rate": confirmed_rate,
        "total_passes_sold": total_passes_sold,
        "available_months": available_months,
        "current_period_label": available_months[0]["label"] if available_months else today.strftime("%b, %Y"),

        # Reports & Charts
        "total_booking_value": total_booking_value,
        "event_performance": event_performance,
        "dashboard_chart_data": dashboard_chart_data,

        "active_section": active_section,
    })


# ==========================
# LOGOUT
# ==========================

def admin_logout(request):
    logout(request)
    request.session.pop("admin_id", None)
    request.session.pop("admin_name", None)
    request.session["auth_success"] = "Account has been logged out."
    return redirect("home")


def update_admin_profile(request):
    """Validate and update the logged-in admin's username and/or password."""
    is_ajax = (
        request.headers.get("X-Requested-With") == "XMLHttpRequest"
        or request.POST.get("ajax") == "1"
    )

    if not is_admin_authenticated(request):
        if is_ajax:
            return JsonResponse({"success": False, "error": "Admin authentication required."}, status=403)
        return redirect("admin_login")

    if request.method != "POST":
        if is_ajax:
            return JsonResponse({"success": False, "error": "Invalid request method."}, status=405)
        return redirect("admin_dashboard")

    current_password = request.POST.get("current_password", "").strip()
    new_username = request.POST.get("new_username", "").strip()
    new_password = request.POST.get("new_password", "").strip()
    confirm_password = request.POST.get("confirm_password", "").strip()

    if not current_password:
        return JsonResponse({"success": False, "error": "Please enter your current password to confirm changes."}, status=400)

    if not new_username or len(new_username) < 3 or len(new_username) > 50:
        return JsonResponse({"success": False, "error": "Admin username must be between 3 and 50 characters."}, status=400)

    if not re.match(r"^[A-Za-z0-9_. -]+$", new_username) or not re.search(r"[A-Za-z0-9]", new_username):
        return JsonResponse({"success": False, "error": "Username can only contain letters, numbers, spaces, dots, hyphens, or underscores."}, status=400)

    if new_password or confirm_password:
        if len(new_password) < 6:
            return JsonResponse({"success": False, "error": "New password must be at least 6 characters long."}, status=400)
        if new_password != confirm_password:
            return JsonResponse({"success": False, "error": "New password and confirm password do not match."}, status=400)

    django_user = getattr(request, "user", None)
    if django_user and django_user.is_authenticated and (django_user.is_staff or django_user.is_superuser):
        if not django_user.check_password(current_password):
            return JsonResponse({"success": False, "error": "Current password is incorrect."}, status=400)

        old_username = django_user.username
        if new_username == old_username and not new_password:
            return JsonResponse({"success": False, "error": "No changes detected. Update the username or enter a new password."}, status=400)

        if (
            new_username.lower() != old_username.lower()
            and DjangoAuthUser.objects.filter(username__iexact=new_username).exclude(id=django_user.id).exists()
        ):
            return JsonResponse({"success": False, "error": "That admin username is already in use."}, status=400)

        django_user.username = new_username
        if new_password:
            django_user.set_password(new_password)
        django_user.save()
        if new_password:
            update_session_auth_hash(request, django_user)

        # Keep mirrored custom Admin row in sync if one exists with the same name
        mirrored_admin = Admin.objects.filter(name__iexact=old_username).first()
        if mirrored_admin:
            mirrored_admin.name = new_username
            if new_password:
                mirrored_admin.password = make_password(new_password)
            mirrored_admin.save()

        request.session["admin_name"] = django_user.get_full_name() or django_user.username
        return JsonResponse({
            "success": True,
            "message": "Admin credentials updated successfully.",
            "admin_name": request.session["admin_name"],
        })

    admin_id = request.session.get("admin_id")
    admin_obj = Admin.objects.filter(id=admin_id).first() if admin_id else None
    if not admin_obj:
        return JsonResponse({"success": False, "error": "Admin account record could not be found."}, status=404)

    password_ok = check_password(current_password, admin_obj.password) or (admin_obj.password == current_password)
    if not password_ok:
        return JsonResponse({"success": False, "error": "Current password is incorrect."}, status=400)

    if new_username == admin_obj.name and not new_password:
        return JsonResponse({"success": False, "error": "No changes detected. Update the username or enter a new password."}, status=400)

    if (
        new_username.lower() != admin_obj.name.lower()
        and Admin.objects.filter(name__iexact=new_username).exclude(id=admin_obj.id).exists()
    ):
        return JsonResponse({"success": False, "error": "That admin username is already taken."}, status=400)

    admin_obj.name = new_username
    if new_password:
        admin_obj.password = make_password(new_password)
    admin_obj.save()

    request.session["admin_name"] = admin_obj.name
    return JsonResponse({
        "success": True,
        "message": "Admin credentials updated successfully.",
        "admin_name": admin_obj.name,
    })


# ==========================
# USER SIGNUP AND LOGIN
# ==========================

def index(request):
    error = None
    success = None

    auth_error = request.session.pop("auth_error", None)
    auth_success = request.session.pop("auth_success", None)
    auth_tab = request.session.pop("auth_tab", "login")

    if request.method == "POST":
        is_ajax = (
            request.headers.get("x-requested-with") == "XMLHttpRequest" or
            request.POST.get("ajax") == "1" or
            "application/json" in request.headers.get("Accept", "")
        )
        form_type = request.POST.get("form_type")
        next_url = request.POST.get("next") or request.META.get("HTTP_REFERER") or "/events/"

        # =====================
        # SIGNUP
        # =====================
        if form_type == "signup":
            name = re.sub(r"\s+", " ", request.POST.get("name", "").strip())
            email = request.POST.get("email", "").strip()
            password = request.POST.get("password", "").strip()
            confirm_password = request.POST.get("confirm_password", "").strip()

            email_valid = True
            if email:
                try:
                    validate_email(email)
                except ValidationError:
                    email_valid = False

            if not name or not email or not password:
                error = "Please fill in all required fields."
            elif not re.fullmatch(r"[A-Za-z]+(?:\s+[A-Za-z]+)*", name):
                error = "Full Name must contain only letters and spaces (no @, numbers, or special characters)."
            elif not email_valid:
                error = "Please enter a valid email address."
            elif len(password) < 6:
                error = "Password must be at least 6 characters long."
            elif password != confirm_password:
                error = "Passwords do not match. Please verify."
            elif User.objects.filter(email__iexact=email).exists():
                error = "An account with this email address already exists. Please sign in."
            else:
                user = User.objects.create(
                    name=name,
                    email=email,
                    password=make_password(password)
                )
                request.session["user_id"] = user.id
                request.session["user_name"] = user.name
                request.session["user_email"] = user.email

                success_message = f"You have signed up successfully! Welcome, {user.name}."

                if is_ajax:
                    return JsonResponse({
                        "success": True,
                        "message": success_message,
                        "user_name": user.name,
                        "user_email": user.email,
                        "redirect_url": next_url
                    })
                request.session["auth_success"] = success_message
                return redirect(next_url)

            if is_ajax:
                return JsonResponse({"success": False, "error": error}, status=400)
            request.session["auth_error"] = error
            request.session["auth_tab"] = "signup"
            return redirect(next_url)

        # =====================
        # LOGIN
        # =====================
        elif form_type == "login":
            email = request.POST.get("email", "").strip()
            password = request.POST.get("password", "").strip()

            email_valid = True
            if email:
                try:
                    validate_email(email)
                except ValidationError:
                    email_valid = False

            if not email or not password:
                error = "Please enter both your email address and password."
            elif not email_valid:
                error = "Please enter a valid email address."
            else:
                user = User.objects.filter(email__iexact=email).first()

                pwd_valid = False
                if user:
                    if check_password(password, user.password):
                        pwd_valid = True
                    elif user.password == password:
                        # Seamlessly authenticate legacy plaintext password and upgrade to PBKDF2 hash
                        pwd_valid = True
                        user.password = make_password(password)
                        user.save(update_fields=["password"])

                if user and pwd_valid:
                    request.session["user_id"] = user.id
                    request.session["user_name"] = user.name
                    request.session["user_email"] = user.email

                    if is_ajax:
                        return JsonResponse({
                            "success": True,
                            "message": f"Welcome back, {user.name}!",
                            "user_name": user.name,
                            "user_email": user.email,
                            "redirect_url": next_url
                        })
                    return redirect(next_url)
                else:
                    error = "Invalid email or password. Please verify your credentials."

            if is_ajax:
                return JsonResponse({"success": False, "error": error}, status=400)
            request.session["auth_error"] = error
            request.session["auth_tab"] = "login"
            return redirect(next_url)

        # =====================
        # FORGOT / RESET PASSWORD
        # =====================
        elif form_type == "forgot_password":
            email = request.POST.get("email", "").strip()
            new_password = request.POST.get("new_password", "").strip()
            confirm_new_password = request.POST.get("confirm_new_password", "").strip()

            if not email or not new_password or not confirm_new_password:
                error = "Please enter your registered email and new password."
            elif len(new_password) < 6:
                error = "New password must be at least 6 characters long."
            elif new_password != confirm_new_password:
                error = "New passwords do not match. Please verify."
            else:
                user = User.objects.filter(email__iexact=email).first()
                if not user:
                    error = "No account found with this email address. Please sign up first."
                else:
                    user.password = make_password(new_password)
                    user.save(update_fields=["password"])
                    success_message = "Password reset successfully! You can now sign in with your new password."
                    if is_ajax:
                        return JsonResponse({
                            "success": True,
                            "reset_done": True,
                            "email": user.email,
                            "message": success_message,
                        })
                    request.session["auth_success"] = success_message
                    request.session["auth_tab"] = "login"
                    return redirect(next_url)

            if is_ajax:
                return JsonResponse({"success": False, "error": error}, status=400)
            request.session["auth_error"] = error
            request.session["auth_tab"] = "forgot"
            return redirect(next_url)

    ensure_default_events()
    events = Event.objects.all().select_related("category").annotate(
        total_bookings=Count("booking", filter=~Q(booking__status="Cancelled"))
    ).order_by("-total_bookings", "-id")[:6]
    spotlight_events = events[:4]
    categories = Category.objects.annotate(
        event_count=Count("event")
    ).order_by("category_name")

    booking_success = request.session.pop("booking_success", None)
    ticket_id = request.session.get("ticket_id")
    booking_confirmed = request.session.get("booking_confirmed", True)

    return render(
        request,
        "index.html",
        {
            "error": error or auth_error,
            "auth_error": auth_error,
            "auth_success": auth_success,
            "auth_tab": auth_tab,
            "success": success,
            "events": events,
            "spotlight_events": spotlight_events,
            "categories": categories,
            "booking_success": booking_success,
            "ticket_id": ticket_id,
            "booking_confirmed": booking_confirmed,
        }
    )


# ==========================
# CONTACT FORM
# ==========================

def contact(request):
    success = None

    if request.method == "POST":
        name = request.POST.get("name", "").strip()
        email = request.POST.get("email", "").strip()
        message = request.POST.get("message", "").strip()

        if name and email and message:
            Contact.objects.create(
                name=name,
                email=email,
                message=message
            )
            success = f"Thank you, {name}! Your message has been sent successfully. We will get back to you shortly."

    return render(
        request,
        "contact.html",
        {
            "success": success
        }
    )


# ==========================
# ADMIN LOGIN
# ==========================

def admin(request):
    error = None

    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        password = request.POST.get("password", "").strip()

        # Check 1: Custom Admin model table
        admin_user = Admin.objects.filter(name__iexact=username).first()
        admin_valid = False
        if admin_user:
            if check_password(password, admin_user.password):
                admin_valid = True
            elif admin_user.password == password:
                # Upgrade legacy plaintext admin password to PBKDF2 hash
                admin_valid = True
                admin_user.password = make_password(password)
                admin_user.save(update_fields=["password"])

        # Check 2: Django built-in auth user (superuser / staff)
        django_auth_user = None
        if not admin_valid:
            django_auth_user = authenticate(request, username=username, password=password)

        if admin_user and admin_valid:
            request.session["admin_id"] = admin_user.id
            request.session["admin_name"] = admin_user.name
            return redirect("admin_dashboard")
        elif django_auth_user is not None and (django_auth_user.is_staff or django_auth_user.is_superuser):
            login(request, django_auth_user)
            request.session["admin_id"] = django_auth_user.id
            request.session["admin_name"] = django_auth_user.get_full_name() or django_auth_user.username
            return redirect("admin_dashboard")
        else:
            error = "Invalid username or password."

    return render(
        request,
        "adminlogin.html",
        {
            "error": error
        }
    )


def _build_site_events_url(request=None):
    """Build an absolute URL to the events catalog when a request is available."""
    if request is not None:
        try:
            return request.build_absolute_uri("/events/")
        except Exception:
            pass
    return "/events/"


def _is_gmail_api_configured():
    """Return True when Google Gmail REST API v1 OAuth2 credentials are configured."""
    return bool(
        getattr(settings, "GMAIL_API_CLIENT_ID", "")
        and getattr(settings, "GMAIL_API_CLIENT_SECRET", "")
        and getattr(settings, "GMAIL_API_REFRESH_TOKEN", "")
    )


def _get_gmail_api_access_token(client_id, client_secret, refresh_token):
    """Exchange a Google OAuth 2.0 refresh token for a short-lived Gmail access token."""
    token_payload = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        }
    ).encode("utf-8")

    token_req = urllib.request.Request(
        "https://oauth2.googleapis.com/token",
        data=token_payload,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urllib.request.urlopen(token_req, timeout=15) as resp:
        token_data = json.loads(resp.read().decode("utf-8"))

    access_token = token_data.get("access_token")
    if not access_token:
        raise ValueError("Google OAuth token response did not include an access_token.")
    return access_token


def _send_via_gmail_api(msg):
    """Send a Django EmailMultiAlternatives message over Google Gmail REST API v1 (HTTPS)."""
    access_token = _get_gmail_api_access_token(
        settings.GMAIL_API_CLIENT_ID,
        settings.GMAIL_API_CLIENT_SECRET,
        settings.GMAIL_API_REFRESH_TOKEN,
    )

    # Build RFC 2822 MIME email bytes and encode as base64url for Gmail `Message.raw`
    raw_bytes = msg.message().as_bytes()
    raw_b64 = base64.urlsafe_b64encode(raw_bytes).decode("ascii")
    payload = json.dumps({"raw": raw_b64}).encode("utf-8")

    api_req = urllib.request.Request(
        "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
        data=payload,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(api_req, timeout=15) as resp:
        api_data = json.loads(resp.read().decode("utf-8"))
    return bool(api_data.get("id"))


def _send_email_safe(subject, text_body, html_body, to_list, bcc_list=None):
    """Dispatch multipart text/HTML email via Gmail REST API v1 or Django EmailBackend."""
    try:
        msg = EmailMultiAlternatives(
            subject=subject,
            body=text_body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=to_list,
            bcc=bcc_list or [],
        )
        msg.attach_alternative(html_body, "text/html")

        if _is_gmail_api_configured():
            return _send_via_gmail_api(msg)

        msg.send(fail_silently=False)
        return True
    except Exception as exc:
        logger.warning("Email notification skipped/failed: %s", exc)
        return False


def send_subscription_confirmation_email(subscriber_email, request=None):
    """Send welcome confirmation email with upcoming event details when a user subscribes."""
    events_url = _build_site_events_url(request)
    today = timezone.localdate()
    upcoming = list(
        Event.objects.filter(event_date__gte=today)
        .select_related("category")
        .order_by("event_date", "id")[:5]
    )
    if not upcoming:
        upcoming = list(
            Event.objects.select_related("category")
            .order_by("-event_date", "-id")[:5]
        )

    subject = "Subscription Confirmed & Upcoming Events | Kamnath Events"

    event_lines_text = []
    event_rows_html = []
    for ev in upcoming:
        ev_date = ev.event_date.strftime("%d %b %Y") if hasattr(ev.event_date, "strftime") else str(ev.event_date)
        cat_name = ev.category.category_name if getattr(ev, "category", None) else "Live Event"
        price_str = f"{ev.price:.0f}" if hasattr(ev, "price") else str(ev.price)
        event_lines_text.append(f"- {ev.title} ({cat_name}) | {ev_date} | {ev.venue} | Rs. {price_str}")
        event_rows_html.append(
            f"<tr>"
            f"<td style='padding:8px 10px;border-bottom:1px solid #e2e8f0;color:#151B2B;font-weight:600;'>{escape(ev.title)}</td>"
            f"<td style='padding:8px 10px;border-bottom:1px solid #e2e8f0;color:#475569;'>{escape(ev_date)}</td>"
            f"<td style='padding:8px 10px;border-bottom:1px solid #e2e8f0;color:#475569;'>{escape(ev.venue)}</td>"
            f"<td style='padding:8px 10px;border-bottom:1px solid #e2e8f0;color:#B47209;font-weight:700;'>₹{escape(price_str)}</td>"
            f"</tr>"
        )

    events_text_block = "\n".join(event_lines_text) if event_lines_text else "Check our Events page for the latest schedule."
    events_html_block = (
        f"<table style='width:100%;border-collapse:collapse;background:#ffffff;border:1px solid #e2e8f0;border-radius:8px;font-size:13px;margin:14px 0;'>"
        f"<thead><tr style='background:#FAF2E6;text-align:left;'>"
        f"<th style='padding:8px 10px;color:#151B2B;'>Event</th>"
        f"<th style='padding:8px 10px;color:#151B2B;'>Date</th>"
        f"<th style='padding:8px 10px;color:#151B2B;'>Venue</th>"
        f"<th style='padding:8px 10px;color:#151B2B;'>Price</th>"
        f"</tr></thead><tbody>{''.join(event_rows_html)}</tbody></table>"
        if event_rows_html
        else ""
    )

    text_body = (
        f"Hi there,\n\n"
        f"Thank you for subscribing to Kamnath Events with {subscriber_email}!\n"
        f"You have successfully subscribed to our newsletter.\n\n"
        f"Upcoming Events Details:\n"
        f"{events_text_block}\n\n"
        f"Whenever an organizer adds a new live event or updates event details, "
        f"you will receive an email alert right away.\n\n"
        f"Explore upcoming events: {events_url}\n\n"
        f"Warm regards,\nKamnath Events Team"
    )
    safe_email = escape(subscriber_email)
    safe_url = escape(events_url)
    html_body = f"""
    <div style="font-family:Arial,sans-serif;max-width:600px;margin:0 auto;padding:24px;background:#f8fafc;border-radius:12px;border:1px solid #e2e8f0;">
      <h2 style="color:#151B2B;margin-top:0;">Welcome to Kamnath <span style="color:#ECA024;">Events</span>!</h2>
      <p style="color:#1e293b;font-size:15px;line-height:1.6;">
        You have <strong>subscribed successfully</strong> with <strong>{safe_email}</strong>.
      </p>
      <p style="color:#475569;font-size:14px;line-height:1.6;">
        Here are our upcoming event details. You will also get instant email alerts whenever our team adds or updates an event:
      </p>
      {events_html_block}
      <a href="{safe_url}" style="display:inline-block;margin-top:10px;padding:10px 20px;background:#ECA024;color:#151B2B;text-decoration:none;border-radius:8px;font-weight:bold;">
        Browse Upcoming Events
      </a>
      <p style="color:#64748b;font-size:12px;margin-top:24px;">Kamnath Events • Official Live Entertainment &amp; Ticketing</p>
    </div>
    """
    return _send_email_safe(subject, text_body, html_body, [subscriber_email])


def notify_subscribers_about_event(event, action_type="created", request=None):
    """Email all newsletter subscribers via BCC when an event is added or updated."""
    recipient_list = list(Subscribe.objects.values_list("email", flat=True).distinct())
    if not recipient_list:
        return 0

    events_url = _build_site_events_url(request)
    is_new = action_type == "created"
    action_label = "New Event Added" if is_new else "Event Details Updated"
    subject = f"{action_label}: {event.title} | Kamnath Events"

    date_val = getattr(event, "event_date", "")
    date_display = date_val.strftime("%d %b %Y") if hasattr(date_val, "strftime") else str(date_val)
    cat_obj = getattr(event, "category", None)
    cat_name = getattr(cat_obj, "category_name", "Live Event") if cat_obj else "Live Event"
    venue_display = str(getattr(event, "venue", "") or "")
    price_display = str(getattr(event, "price", "0"))
    desc_display = str(getattr(event, "description", "") or "")

    text_body = (
        f"Hello Subscriber,\n\n"
        f"{'A brand new event has just been added' if is_new else 'An upcoming event has been updated'} on Kamnath Events:\n\n"
        f"Event: {event.title}\n"
        f"Category: {cat_name}\n"
        f"Date: {date_display}\n"
        f"Venue: {venue_display}\n"
        f"Ticket Price: Rs. {price_display}\n\n"
        f"Details: {desc_display}\n\n"
        f"Book your passes now: {events_url}\n\n"
        f"— Kamnath Events Team"
    )
    html_body = f"""
    <div style="font-family:Arial,sans-serif;max-width:600px;margin:0 auto;padding:24px;background:#f8fafc;border-radius:12px;border:1px solid #e2e8f0;">
      <span style="display:inline-block;padding:4px 10px;background:#FAF2E6;color:#B47209;border-radius:20px;font-size:12px;font-weight:bold;text-transform:uppercase;">
        {escape(action_label)}
      </span>
      <h2 style="color:#151B2B;margin:12px 0 8px 0;">{escape(event.title)}</h2>
      <p style="color:#475569;font-size:14px;line-height:1.5;margin-bottom:16px;">{escape(desc_display)}</p>
      <table style="width:100%;border-collapse:collapse;background:#ffffff;border:1px solid #e2e8f0;border-radius:8px;font-size:13px;">
        <tr><td style="padding:8px 12px;color:#64748b;font-weight:bold;">Category</td><td style="padding:8px 12px;color:#0f172a;">{escape(cat_name)}</td></tr>
        <tr><td style="padding:8px 12px;color:#64748b;font-weight:bold;">Date</td><td style="padding:8px 12px;color:#0f172a;">{escape(date_display)}</td></tr>
        <tr><td style="padding:8px 12px;color:#64748b;font-weight:bold;">Venue</td><td style="padding:8px 12px;color:#0f172a;">{escape(venue_display)}</td></tr>
        <tr><td style="padding:8px 12px;color:#64748b;font-weight:bold;">Ticket Price</td><td style="padding:8px 12px;color:#B47209;font-weight:bold;">₹{escape(price_display)}</td></tr>
      </table>
      <a href="{escape(events_url)}" style="display:inline-block;margin-top:18px;padding:10px 22px;background:#ECA024;color:#151B2B;text-decoration:none;border-radius:8px;font-weight:bold;">
        View Event &amp; Book Passes
      </a>
    </div>
    """
    sent = _send_email_safe(subject, text_body, html_body, [settings.DEFAULT_FROM_EMAIL], bcc_list=recipient_list)
    return len(recipient_list) if sent else 0


# ==========================
# SUBSSCRIBE FORM
# ==========================

def subscribe(request):
    if request.method == "POST":
        email = request.POST.get("email", "").strip()
        is_ajax = (
            request.headers.get("x-requested-with") == "XMLHttpRequest"
            or "application/json" in request.headers.get("Accept", "")
            or request.content_type == "application/json"
        )

        email_valid = bool(email)
        if email_valid:
            try:
                validate_email(email)
            except ValidationError:
                email_valid = False

        if not email_valid:
            if is_ajax:
                return JsonResponse(
                    {
                        "status": "error",
                        "message": "Please enter a valid email address.",
                    },
                    status=400,
                )
            request.session["subscribe_error"] = "Please enter a valid email address."
            return redirect(request.META.get("HTTP_REFERER", "index"))

        if not Subscribe.objects.filter(email__iexact=email).exists():
            Subscribe.objects.create(email=email)
            email_sent = send_subscription_confirmation_email(email, request=request)
            if email_sent:
                if (
                    not _is_gmail_api_configured()
                    and getattr(settings, "EMAIL_BACKEND", "") == "django.core.mail.backends.console.EmailBackend"
                ):
                    message = (
                        f"Subscribed with {email}! (Add Gmail API or SMTP credentials in .env to send to Gmail inbox.)"
                    )
                else:
                    message = f"You have subscribed successfully! A confirmation email has been sent to {email}."
            else:
                message = (
                    f"Subscribed with {email}, but Gmail delivery failed. Check your .env Gmail API / SMTP credentials."
                )
            if is_ajax:
                return JsonResponse(
                    {
                        "status": "success",
                        "message": message,
                    }
                )
            request.session["subscribe_success"] = message
        else:
            message = "You are already subscribed to our newsletter."
            if is_ajax:
                return JsonResponse(
                    {
                        "status": "info",
                        "message": message,
                    }
                )
            request.session["subscribe_error"] = message

    if request.headers.get("x-requested-with") == "XMLHttpRequest":
        return JsonResponse(
            {"status": "error", "message": "Invalid request method."},
            status=405,
        )

    return redirect(request.META.get("HTTP_REFERER", "index"))


# ==========================
# ADD NEW EVENT
# ==========================

def add_event(request):
    if not is_admin_authenticated(request):
        return redirect("admin_login")

    if request.method == "POST":
        title = request.POST.get("title")
        category_id = request.POST.get("category")
        event_date = request.POST.get("event_date")
        venue = request.POST.get("venue")
        price = request.POST.get("price")
        image = request.FILES.get("image")
        description = request.POST.get("description")

        category = get_object_or_404(Category, id=category_id)

        new_event = Event.objects.create(
            title=title,
            category=category,
            event_date=event_date,
            venue=venue,
            price=price,
            image=image,
            description=description
        )
        notify_subscribers_about_event(new_event, action_type="created", request=request)

        return redirect("/dashboard/?section=events")

    return redirect("/dashboard/?section=events")


# ==========================
# EDIT EVENT
# ==========================

def edit_event(request, id):
    if not is_admin_authenticated(request):
        return redirect("admin_login")

    event = get_object_or_404(Event, id=id)

    if request.method == "POST":
        event.title = request.POST.get("title")

        category_id = request.POST.get("category")
        event.category = get_object_or_404(Category, id=category_id)

        event.event_date = request.POST.get("event_date")
        event.venue = request.POST.get("venue")
        event.price = request.POST.get("price")

        # Image update only if new image selected
        if request.FILES.get("image"):
            event.image = request.FILES.get("image")

        event.description = request.POST.get("description")

        event.save()
        notify_subscribers_about_event(event, action_type="updated", request=request)

        return redirect("/dashboard/?section=events")

    return redirect("/dashboard/?section=events")


# ==========================
# DELETE EVENT
# ==========================

def delete_event(request, id):
    if not is_admin_authenticated(request):
        return redirect("admin_login")

    event = get_object_or_404(Event, id=id)
    event.delete()
    return redirect("/dashboard/?section=events")


# ==========================
# ADD CATEGORY
# ==========================

def add_category(request):
    if not is_admin_authenticated(request):
        return redirect("admin_login")

    if request.method == "POST":
        category_name = request.POST.get("category_name", "").strip()

        if category_name:
            existing = Category.objects.filter(category_name__iexact=category_name).first()
            if not existing:
                Category.objects.create(category_name=category_name)

    return redirect("/dashboard/?section=categories")


# ==========================
# EDIT CATEGORY
# ==========================

def edit_category(request, id):
    if not is_admin_authenticated(request):
        return redirect("admin_login")

    category = get_object_or_404(Category, id=id)

    if request.method == "POST":
        category_name = request.POST.get("category_name", "").strip()

        if category_name:
            category.category_name = category_name
            category.save()

    return redirect("/dashboard/?section=categories")


# ==========================
# DELETE CATEGORY
# ==========================

def delete_category(request, id):
    if not is_admin_authenticated(request):
        return redirect("admin_login")

    category = Category.objects.filter(id=id).first()
    if category:
        try:
            category.delete()
        except Exception:
            try:
                Event.objects.filter(category=category).delete()
                category.delete()
            except Exception:
                pass

    return redirect("/dashboard/?section=categories")


def delete_subscriber(request, id):
    if not is_admin_authenticated(request):
        return redirect("admin_login")

    subscriber = Subscribe.objects.filter(id=id).first()
    if subscriber:
        subscriber.delete()

    return redirect("/dashboard/?section=subscribers")


# ==========================
# BOOK EVENT
# ==========================

def book_event(request, event_id):
    if "user_id" not in request.session:
        if request.user.is_authenticated:
            user = User.objects.filter(email=request.user.email).first()
            if not user:
                user = User.objects.create(
                    name=request.user.username or "Customer",
                    email=request.user.email or f"user_{request.user.id}@example.com",
                    password=""
                )
            request.session["user_id"] = user.id
            request.session["user_name"] = user.name
        else:
            return redirect(f"/index/?next=/book-event/{event_id}/")

    user_id = request.session.get("user_id")
    user = User.objects.filter(id=user_id).first()
    if not user:
        request.session.flush()
        return redirect("index")

    # Ensure events table is seeded
    ensure_default_events()

    # Locate the target event
    event = Event.objects.filter(id=event_id).first()
    if not event:
        # Graceful fallback mapping for demo or placeholder IDs (e.g. 101, 102, 103, 1, 2)
        fallback_titles = {
            1: "Gujarat Fashion Week",
            2: "Ahmedabad Music Festival",
            3: "Mumbai Standup Comedy Showcase",
            4: "Bengaluru Tech Summit",
            5: "Inter-City Football Championship",
            6: "Art & Craft Workshop",
            101: "Ahmedabad Music Festival",
            102: "Mumbai Standup Comedy Showcase",
            103: "Bengaluru Tech Summit",
            104: "Gujarat Tech & Startup Summit",
            105: "Inter-City Football Championship",
            106: "Art & Craft Workshop",
        }
        numeric_id = int(event_id) if str(event_id).isdigit() else 0
        target_keyword = fallback_titles.get(numeric_id)
        if target_keyword:
            event = Event.objects.filter(title__icontains=target_keyword).first()

        # If still not found, pick the earliest upcoming event as safe fallback
        if not event:
            event = Event.objects.first()

        # If database has absolutely no events
        if not event:
            request.session["auth_error"] = "No events are currently open for booking. Please check back soon!"
            return redirect("events")

    # Support multiple passes if specified in checkout
    try:
        qty = int(request.GET.get("qty", 1))
        qty = max(1, min(qty, 10))
    except (ValueError, TypeError):
        qty = 1

    # Consolidate with an existing active booking if the same user books the same event again
    existing_booking = (
        Booking.objects.filter(user=user, event=event)
        .exclude(status="Cancelled")
        .order_by("id")
        .first()
    )

    if existing_booking:
        existing_booking.quantity = int(getattr(existing_booking, "quantity", 1) or 1) + qty
        existing_booking.booking_date = timezone.now().date()
        existing_booking.status = "Confirmed"
        existing_booking.save(update_fields=["quantity", "booking_date", "status"])
        booking = existing_booking
        request.session["booking_success"] = (
            f"Added {qty} more pass{'es' if qty > 1 else ''} to your existing booking for "
            f"{event.title}! Total: {booking.quantity} passes."
        )
    else:
        # Create a single consolidated booking with quantity
        booking = Booking.objects.create(
            user=user,
            event=event,
            quantity=qty,
            booking_date=timezone.now().date(),
            status="Confirmed"
        )
        qty_text = f" ({qty} passes)" if qty > 1 else ""
        request.session["booking_success"] = f"Booking Confirmed for {event.title}{qty_text}! Your official pass is ready."

    # Save primary ticket ID in session for download
    request.session["ticket_id"] = booking.id
    request.session["booking_confirmed"] = True

    # Immediate redirect to user's tickets page
    return redirect("my_bookings")


# ==========================
# CONFIRM BOOKING
# ==========================

def confirm_booking(request, booking_id):
    if "user_id" not in request.session:
        return redirect("index")

    user_id = request.session.get("user_id")

    booking = Booking.objects.filter(
        id=booking_id,
        user_id=user_id
    ).first()

    if not booking:
        return redirect("my_bookings")

    # CONFIRM BOOKING
    booking.status = "Confirmed"
    booking.save()

    # KEEP SAME BOOKING ID
    request.session["ticket_id"] = booking.id
    request.session["booking_confirmed"] = True
    request.session["booking_success"] = f"Booking Confirmed for {booking.event.title}! Your ticket is ready."

    return redirect("my_bookings")


# ==========================
# USER CANCEL BOOKING
# ==========================

def user_cancel_booking(request, booking_id):
    if "user_id" not in request.session:
        return redirect("index")

    user_id = request.session.get("user_id")

    booking = Booking.objects.filter(
        id=booking_id,
        user_id=user_id
    ).first()

    if not booking:
        return redirect("my_bookings")

    # CANCEL BOOKING
    booking.status = "Cancelled"
    booking.save()

    # KEEP BOOKING ID
    request.session["ticket_id"] = booking.id
    request.session["booking_confirmed"] = False
    request.session["booking_success"] = f"Ticket #{booking.id} Booking has been cancelled."

    return redirect("my_bookings")


# ==========================
# MY BOOKINGS & TICKETS
# ==========================

def my_bookings(request):
    if "user_id" not in request.session:
        return redirect("index")

    consolidate_duplicate_bookings()

    user_id = request.session.get("user_id")
    user_bookings = Booking.objects.filter(
        user_id=user_id
    ).select_related("event", "event__category").order_by("-id")

    booking_success = request.session.pop("booking_success", None)
    ticket_id = request.session.get("ticket_id")
    booking_confirmed = request.session.get("booking_confirmed", True)

    return render(
        request,
        "my_bookings.html",
        {
            "bookings": user_bookings,
            "booking_success": booking_success,
            "ticket_id": ticket_id,
            "booking_confirmed": booking_confirmed,
        }
    )


# ==========================
# USER LOGOUT
# ==========================

def user_logout(request):
    request.session.flush()
    request.session["auth_success"] = "Account has been logged out."
    return redirect("events")


# ==========================
# APPROVE BOOKING
# ==========================

def approve_booking(request, booking_id):
    if not is_admin_authenticated(request):
        return redirect("admin_login")

    if request.method == "POST":
        booking = get_object_or_404(Booking, id=booking_id)
        booking.status = "Confirmed"
        booking.save()

    return redirect("/dashboard/?section=bookings")


# ==========================
# CANCEL BOOKING
# ==========================

def cancel_booking(request, booking_id):
    if not is_admin_authenticated(request):
        return redirect("admin_login")

    if request.method == "POST":
        booking = get_object_or_404(Booking, id=booking_id)
        booking.status = "Cancelled"
        booking.save()

    return redirect("/dashboard/?section=bookings")


# ==========================
# DOWNLOAD TICKET
# ==========================


def download_ticket(request, booking_id):
    booking = get_object_or_404(Booking, id=booking_id)

    # Security check: User must own the booking or be an authenticated administrator
    user_id = request.session.get("user_id")
    is_admin = is_admin_authenticated(request)
    if not is_admin and (not user_id or booking.user_id != user_id):
        return redirect("my_bookings" if user_id else "index")

    qty = getattr(booking, "quantity", 1) or 1

    # Standard A4 Dimensions in points
    page_w = 595.27
    page_h = 841.89
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(page_w, page_h))

    # Helper function for hex color support
    def set_fill(color):
        pdf.setFillColor(HexColor(color) if isinstance(color, str) else color)

    def set_stroke(color):
        pdf.setStrokeColor(HexColor(color) if isinstance(color, str) else color)

    # Page Background (Clean slate-50 canvas matching website body)
    set_fill("#f8fafc")
    pdf.rect(0, 0, page_w, page_h, fill=1, stroke=0)

    # Card Dimensions (Centered on A4)
    card_w = 480
    card_h = 494
    card_x = (page_w - card_w) / 2
    card_y = (page_h - card_h) / 2
    card_top = card_y + card_h

    # Card Outer Box (Pure white surface with clean border, matching website cards)
    set_fill("#ffffff")
    set_stroke("#cbd5e1")
    pdf.setLineWidth(1)
    pdf.roundRect(card_x, card_y, card_w, card_h, 8, fill=1, stroke=1)

    # Top Brand Accent Strip (BookMyShow Crimson #e11d48)
    set_fill("#e11d48")
    pdf.roundRect(card_x, card_top - 5, card_w, 5, 4, fill=1, stroke=0)
    pdf.rect(card_x, card_top - 5, card_w, 2, fill=1, stroke=0)

    # =====================================================
    # HEADER BAR (Clean White matching Website Navbar)
    # =====================================================
    header_h = 50
    header_bottom_y = card_top - header_h

    # Brand Icon (Crimson square with rounded corners)
    icon_size = 28
    icon_x = card_x + 20
    icon_y = header_bottom_y + 11
    set_fill("#e11d48")
    pdf.roundRect(icon_x, icon_y, icon_size, icon_size, 4, fill=1, stroke=0)
    set_fill("#ffffff")
    pdf.setFont("Helvetica-Bold", 14)
    pdf.drawCentredString(icon_x + (icon_size / 2), icon_y + 8, "K")

    # Brand Name (Kamnath in dark slate, Events in crimson)
    brand_text_x = icon_x + icon_size + 10
    set_fill("#0f172a")
    pdf.setFont("Helvetica-Bold", 15)
    pdf.drawString(brand_text_x, icon_y + 13, "Kamnath")
    kw = pdf.stringWidth("Kamnath", "Helvetica-Bold", 15)
    set_fill("#e11d48")
    pdf.drawString(brand_text_x + kw + 2, icon_y + 13, "Events")

    set_fill("#64748b")
    pdf.setFont("Helvetica-Bold", 6.5)
    pdf.drawString(brand_text_x, icon_y + 2, "OFFICIAL EVENT PASS • KAMNATHEVENTS.COM")

    # Header Badges (Right side)
    # Booking Reference Badge
    ref_text = f"PASS #BK-{booking.id:04d} • {qty} PASSES" if qty > 1 else f"PASS #BK-{booking.id:04d}"
    ref_w = pdf.stringWidth(ref_text, "Helvetica-Bold", 7.5) + 14
    ref_x = card_x + card_w - 20 - ref_w
    ref_y = icon_y + 6
    set_fill("#f1f5f9")
    set_stroke("#cbd5e1")
    pdf.roundRect(ref_x, ref_y, ref_w, 18, 3, fill=1, stroke=1)
    set_fill("#334155")
    pdf.setFont("Helvetica-Bold", 7.5)
    pdf.drawCentredString(ref_x + (ref_w / 2), ref_y + 5, ref_text)

    # Status Pill
    status_raw = (booking.status or "CONFIRMED").upper()
    if status_raw == "CONFIRMED":
        stat_bg, stat_border, stat_text_col, stat_label = "#ecfdf5", "#a7f3d0", "#047857", "● Confirmed"
    elif status_raw == "PENDING":
        stat_bg, stat_border, stat_text_col, stat_label = "#fffbeb", "#fde68a", "#b45309", "● Pending"
    else:
        stat_bg, stat_border, stat_text_col, stat_label = "#fef2f2", "#fecaca", "#b91c1c", "● Cancelled"

    stat_w = pdf.stringWidth(stat_label, "Helvetica-Bold", 7.5) + 14
    stat_x = ref_x - stat_w - 8
    set_fill(stat_bg)
    set_stroke(stat_border)
    pdf.roundRect(stat_x, ref_y, stat_w, 18, 3, fill=1, stroke=1)
    set_fill(stat_text_col)
    pdf.setFont("Helvetica-Bold", 7.5)
    pdf.drawCentredString(stat_x + (stat_w / 2), ref_y + 5, stat_label)

    # Header Divider
    set_stroke("#e2e8f0")
    pdf.setLineWidth(1)
    pdf.line(card_x, header_bottom_y, card_x + card_w, header_bottom_y)

    # =====================================================
    # HERO EVENT SHOWCASE (Thumbnail + Title + Details)
    # =====================================================
    hero_top = header_bottom_y - 14
    thumb_w = 84
    thumb_h = 72
    thumb_x = card_x + 20
    thumb_y = hero_top - thumb_h

    # Check for event thumbnail image
    poster_path = None
    try:
        if booking.event.image and hasattr(booking.event.image, "path") and os.path.exists(booking.event.image.path):
            poster_path = booking.event.image.path
    except Exception:
        poster_path = None

    if not poster_path:
        cat_name = (booking.event.category.category_name if booking.event.category else "").lower()
        static_img_dir = os.path.join(settings.BASE_DIR, "main", "static", "images")
        for candidate in [f"{cat_name}.jpg", "music.jpg", "event.jpg"]:
            candidate_full = os.path.join(static_img_dir, candidate)
            if os.path.exists(candidate_full):
                poster_path = candidate_full
                break

    cat_title = (booking.event.category.category_name if booking.event.category else "EVENT").upper()

    image_drawn = False
    if poster_path and os.path.exists(poster_path):
        try:
            pdf.drawImage(
                poster_path,
                thumb_x,
                thumb_y,
                width=thumb_w,
                height=thumb_h,
                preserveAspectRatio=True,
                anchor="c"
            )
            image_drawn = True
        except Exception:
            image_drawn = False

    if not image_drawn:
        set_fill("#fff1f2")
        pdf.roundRect(thumb_x, thumb_y, thumb_w, thumb_h, 4, fill=1, stroke=0)
        set_fill("#e11d48")
        pdf.setFont("Helvetica-Bold", 10)
        pdf.drawCentredString(thumb_x + (thumb_w / 2), thumb_y + (thumb_h / 2) - 4, cat_title[:10])

    set_stroke("#e2e8f0")
    pdf.setLineWidth(1)
    pdf.roundRect(thumb_x, thumb_y, thumb_w, thumb_h, 4, fill=0, stroke=1)

    # Hero Content on the right of thumbnail
    content_x = card_x + 116

    # Category Pill
    cat_badge_w = pdf.stringWidth(cat_title, "Helvetica-Bold", 6.5) + 12
    set_fill("#fff1f2")
    set_stroke("#fecdd3")
    pdf.roundRect(content_x, hero_top - 12, cat_badge_w, 14, 3, fill=1, stroke=1)
    set_fill("#e11d48")
    pdf.setFont("Helvetica-Bold", 6.5)
    pdf.drawCentredString(content_x + (cat_badge_w / 2), hero_top - 8, cat_title)

    # Multi-pass badge if multiple passes booked
    if qty > 1:
        multi_badge_text = f"★ {qty} PASSES BOOKED (CONSOLIDATED)"
        multi_badge_w = pdf.stringWidth(multi_badge_text, "Helvetica-Bold", 6.5) + 14
        multi_badge_x = content_x + cat_badge_w + 6
        set_fill("#eff6ff")
        set_stroke("#bfdbfe")
        pdf.roundRect(multi_badge_x, hero_top - 12, multi_badge_w, 14, 3, fill=1, stroke=1)
        set_fill("#1d4ed8")
        pdf.setFont("Helvetica-Bold", 6.5)
        pdf.drawCentredString(multi_badge_x + (multi_badge_w / 2), hero_top - 8, multi_badge_text)

    # Event Title
    event_title = (booking.event.title or "Event Name").strip()
    if len(event_title) > 36:
        event_title = event_title[:34] + "..."
    set_fill("#0f172a")
    pdf.setFont("Helvetica-Bold", 14)
    pdf.drawString(content_x, hero_top - 31, event_title)

    # Event Date
    event_date_str = booking.event.event_date.strftime("%A, %d %B %Y")
    set_fill("#334155")
    pdf.setFont("Helvetica-Bold", 8.5)
    pdf.drawString(content_x, hero_top - 48, f"DATE:  {event_date_str}")

    # Venue Location
    venue_str = (booking.event.venue or "Venue Address").strip()
    if len(venue_str) > 38:
        venue_str = venue_str[:36] + "..."
    set_fill("#64748b")
    pdf.setFont("Helvetica", 8)
    pdf.drawString(content_x, hero_top - 62, f"VENUE:  {venue_str}")

    # =====================================================
    # ATTENDEE & BOOKING DETAILS GRID (Subtle Card Surface)
    # =====================================================
    details_box_top = thumb_y - 12
    details_box_h = 78
    details_box_y = details_box_top - details_box_h

    set_fill("#f8fafc")
    set_stroke("#e2e8f0")
    pdf.setLineWidth(1)
    pdf.roundRect(card_x + 20, details_box_y, card_w - 40, details_box_h, 6, fill=1, stroke=1)

    # Col 1: Attendee Name & Email
    c1_x = card_x + 34
    r1_y = details_box_top - 15
    set_fill("#64748b")
    pdf.setFont("Helvetica-Bold", 6.5)
    pdf.drawString(c1_x, r1_y, "ATTENDEE NAME")

    set_fill("#0f172a")
    pdf.setFont("Helvetica-Bold", 9.5)
    pdf.drawString(c1_x, r1_y - 13, str(booking.user.name))

    r2_y = details_box_top - 46
    set_fill("#64748b")
    pdf.setFont("Helvetica-Bold", 6.5)
    pdf.drawString(c1_x, r2_y, "REGISTERED EMAIL")

    set_fill("#334155")
    pdf.setFont("Helvetica", 8.5)
    pdf.drawString(c1_x, r2_y - 13, str(booking.user.email))

    # Col 2: Booking Date & Ticket Tier
    c2_x = card_x + 192
    set_fill("#64748b")
    pdf.setFont("Helvetica-Bold", 6.5)
    pdf.drawString(c2_x, r1_y, "BOOKING DATE")

    set_fill("#0f172a")
    pdf.setFont("Helvetica-Bold", 9.5)
    pdf.drawString(c2_x, r1_y - 13, booking.booking_date.strftime("%d %b %Y"))

    set_fill("#64748b")
    pdf.setFont("Helvetica-Bold", 6.5)
    pdf.drawString(c2_x, r2_y, "ADMISSION TIER")

    set_fill("#334155")
    pdf.setFont("Helvetica", 8.5)
    if qty > 1:
        pdf.drawString(c2_x, r2_y - 13, f"Group Entry ({qty} Passes)")
    else:
        pdf.drawString(c2_x, r2_y - 13, "General Admission (1 Pass)")

    # Col 3: Highlight Amount Card
    price_card_x = card_x + 346
    price_card_w = 100
    price_card_h = details_box_h - 16
    price_card_y = details_box_y + 8

    set_fill("#ffffff")
    set_stroke("#cbd5e1")
    pdf.roundRect(price_card_x, price_card_y, price_card_w, price_card_h, 4, fill=1, stroke=1)

    set_fill("#64748b")
    pdf.setFont("Helvetica-Bold", 6.5)
    pdf.drawCentredString(price_card_x + (price_card_w / 2), price_card_y + price_card_h - 13, "TOTAL PAID")

    try:
        unit_price = float(booking.event.price)
        total_price = unit_price * qty
        price_str = f"Rs. {total_price:,.2f}"
    except (ValueError, TypeError):
        price_str = f"Rs. {booking.event.price}"
        unit_price = 0

    set_fill("#e11d48")
    pdf.setFont("Helvetica-Bold", 10.5 if len(price_str) > 11 else 12)
    pdf.drawCentredString(price_card_x + (price_card_w / 2), price_card_y + 24, price_str)

    if qty > 1:
        set_fill("#0f172a")
        pdf.setFont("Helvetica-Bold", 6)
        pdf.drawCentredString(price_card_x + (price_card_w / 2), price_card_y + 13, f"({qty} Passes × Rs. {unit_price:,.0f})")
        set_fill("#047857")
        pdf.setFont("Helvetica-Bold", 5.5)
        pdf.drawCentredString(price_card_x + (price_card_w / 2), price_card_y + 4, "Payment Confirmed")
    else:
        set_fill("#047857")
        pdf.setFont("Helvetica-Bold", 6.5)
        pdf.drawCentredString(price_card_x + (price_card_w / 2), price_card_y + 11, "Payment Confirmed")

    # =====================================================
    # EVENT DESCRIPTION BOX
    # =====================================================
    desc_top = details_box_y - 8
    desc_h = 42
    desc_y = desc_top - desc_h

    set_fill("#ffffff")
    set_stroke("#e2e8f0")
    pdf.roundRect(card_x + 20, desc_y, card_w - 40, desc_h, 4, fill=1, stroke=1)

    set_fill("#64748b")
    pdf.setFont("Helvetica-Bold", 6.5)
    if qty > 1:
        pdf.drawString(card_x + 30, desc_top - 11, f"EVENT SUMMARY • CONSOLIDATED PASS ({qty} ATTENDEES)")
    else:
        pdf.drawString(card_x + 30, desc_top - 11, "ABOUT THIS EVENT")

    raw_desc = (booking.event.description or "Official event ticketing admission pass.").strip()
    if qty > 1:
        full_text = f"Consolidated official e-ticket pass admitting {qty} persons together. {raw_desc}"
    else:
        full_text = raw_desc
    wrapped = textwrap.wrap(full_text, width=82)[:2]
    set_fill("#334155")
    pdf.setFont("Helvetica", 7.5)
    line_y = desc_top - 23
    for wline in wrapped:
        pdf.drawString(card_x + 30, line_y, wline)
        line_y -= 11

    # =====================================================
    # PERFORATED TICKET TEAR LINE
    # =====================================================
    tear_y = desc_y - 10
    set_stroke("#cbd5e1")
    pdf.setLineWidth(1)
    pdf.setDash([4, 4])
    pdf.line(card_x + 10, tear_y, card_x + card_w - 10, tear_y)
    pdf.setDash([])

    # Semicircular Cutouts on Left & Right Margins
    set_fill("#f8fafc")
    set_stroke("#cbd5e1")
    pdf.circle(card_x, tear_y, 6, fill=1, stroke=1)
    pdf.circle(card_x + card_w, tear_y, 6, fill=1, stroke=1)

    # =====================================================
    # GATE ENTRY & BARCODE SECTION
    # =====================================================
    gate_top = tear_y - 10
    gate_h = 60
    gate_y = gate_top - gate_h

    set_fill("#ffffff")
    set_stroke("#e2e8f0")
    pdf.roundRect(card_x + 20, gate_y, card_w - 40, gate_h, 5, fill=1, stroke=1)

    # Vector Barcode
    bx = card_x + 30
    by = gate_y + 19
    bh = 26
    pattern = [2, 1, 3, 1, 1, 2, 4, 1, 2, 1, 3, 2, 1, 1, 2, 3, 1, 2, 4, 1, 1, 3, 2, 1, 2, 1, 3, 1, 2, 1, 4, 1, 2, 1]
    set_fill("#0f172a")
    for i, bar_w in enumerate(pattern):
        if i % 2 == 0:
            pdf.rect(bx, by, bar_w, bh, fill=1, stroke=0)
        bx += bar_w + 1.2

    set_fill("#64748b")
    pdf.setFont("Helvetica-Bold", 6.5)
    barcode_label = f"* KMN-PASS-{booking.id:06d}-QTY{qty:02d} *" if qty > 1 else f"* KMN-PASS-{booking.id:06d}-SEC *"
    pdf.drawString(card_x + 30, by - 8, barcode_label)

    # Divider between barcode and guidelines
    set_stroke("#e2e8f0")
    pdf.line(card_x + 215, gate_y + 6, card_x + 215, gate_y + gate_h - 6)

    # Venue Entry Guidelines
    gx = card_x + 228
    set_fill("#0f172a")
    pdf.setFont("Helvetica-Bold", 7)
    pdf.drawString(gx, gate_top - 12, f"VENUE ENTRY GUIDELINES ({qty} PASSES)" if qty > 1 else "VENUE ENTRY GUIDELINES")

    set_fill("#475569")
    pdf.setFont("Helvetica", 6.5)
    if qty > 1:
        pdf.drawString(gx, gate_top - 23, f"• This single e-ticket admits all {qty} attendees together at gate entry.")
        pdf.drawString(gx, gate_top - 34, f"• Government-issued photo ID matching attendee name ({booking.user.name}) required.")
        pdf.drawString(gx, gate_top - 45, "• Gates open 45 minutes prior to scheduled start time.")
    else:
        pdf.drawString(gx, gate_top - 23, "• Present this e-ticket on your mobile or printed paper at gate entry.")
        pdf.drawString(gx, gate_top - 34, "• Government-issued photo ID matching attendee name is required.")
        pdf.drawString(gx, gate_top - 45, "• Gates open 45 minutes prior to scheduled start time.")

    # =====================================================
    # BOTTOM SECURITY STRIP
    # =====================================================
    sec_top = gate_y - 8
    sec_h = 22
    sec_y = sec_top - sec_h

    set_fill("#f8fafc")
    set_stroke("#e2e8f0")
    pdf.roundRect(card_x + 20, sec_y, card_w - 40, sec_h, 4, fill=1, stroke=1)

    set_fill("#64748b")
    pdf.setFont("Helvetica-Bold", 6.5)
    strip_title = f"KAMNATH EVENTS SECURE PASS • {qty} PASSES CONSOLIDATED" if qty > 1 else "KAMNATH EVENTS SECURE PASS • NON-TRANSFERABLE ADMISSION"
    pdf.drawString(card_x + 30, sec_y + 7, strip_title)

    set_fill("#047857")
    pdf.setFont("Helvetica-Bold", 7)
    sec_label = f"✓ VERIFIED GROUP PASS ({qty} PERSONS)" if qty > 1 else "✓ VERIFIED DIGITAL TICKET"
    pdf.drawRightString(card_x + card_w - 30, sec_y + 7, sec_label)

    # =====================================================
    # PAGE FOOTER
    # =====================================================
    set_fill("#94a3b8")
    pdf.setFont("Helvetica", 7)
    pdf.drawCentredString(
        page_w / 2,
        card_y - 18,
        "Kamnath Events • Online Ticketing Platform • www.kamnathevents.com • Need assistance? support@kamnathevents.com"
    )

    pdf.save()
    buffer.seek(0)
    response = HttpResponse(buffer.getvalue(), content_type="application/pdf")
    filename = f"Kamnath_Event_Ticket_{booking.id}_{qty}Passes.pdf" if qty > 1 else f"Kamnath_Event_Ticket_{booking.id}.pdf"
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


# ==========================
# PROJECT DOCUMENTATION PDF
# ==========================


def download_project_docs(request):
    from generate_project_pdf import build_pdf
    pdf_path = os.path.join(settings.BASE_DIR, "Kamnath_Events_Project_Documentation.pdf")
    if not os.path.exists(pdf_path):
        build_pdf(pdf_path)

    with open(pdf_path, "rb") as f:
        pdf_data = f.read()

    response = HttpResponse(pdf_data, content_type="application/pdf")
    response["Content-Disposition"] = 'inline; filename="Kamnath_Events_Project_Documentation.pdf"'
    return response

