from rest_framework import generics, status, viewsets
from rest_framework.authentication import SessionAuthentication
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response

from events.services.holds import booking_today, cancel_hold, release_holds_on_date

from events.models import EventBooking, BlockedDate, EventConfig, TimeSlot
from events.serializers.admin_booking import (
    AdminBookingListSerializer,
    AdminBookingDetailSerializer,
    AdminBookingStatusSerializer,
    AdminBlockedDateSerializer,
    AdminEventConfigSerializer,
    AdminTimeSlotSerializer,
)


class AdminBookingViewSet(viewsets.ModelViewSet):
    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAdminUser]
    queryset = EventBooking.objects.order_by("-created_at")
    http_method_names = ["get", "patch"]
    filterset_fields = ["status", "date"]
    search_fields = ["customer_name", "customer_email", "customer_phone", "location_address"]

    def get_serializer_class(self):
        if self.action == "list":
            return AdminBookingListSerializer
        if self.action == "partial_update":
            return AdminBookingStatusSerializer
        return AdminBookingDetailSerializer

    def partial_update(self, request, *args, **kwargs):
        booking = self.get_object()
        if booking.status == EventBooking.Status.CANCELLED:
            return Response(
                {"error": "Cannot change status of a refunded/cancelled booking."},
                status=409,
            )
        new_status = request.data.get("status", booking.status)
        if new_status == booking.status:
            return super().partial_update(request, *args, **kwargs)

        Status = EventBooking.Status
        if new_status == Status.HELD:
            return Response({"error": "A booking can't be put back on hold."}, status=400)
        if booking.status == Status.CONFIRMED and new_status == Status.CANCELLED:
            # A paid booking is cancelled by refunding it, never by hand.
            return Response({"error": "To cancel a paid booking, issue a refund."}, status=400)
        if booking.status == Status.HELD and new_status == Status.CANCELLED:
            # Close the customer's Stripe session first so it can't be paid.
            outcome = cancel_hold(booking)
            if outcome == "paid":
                return Response(
                    {"error": "The customer has just paid; the booking is now confirmed."},
                    status=409,
                )
            if outcome == "kept":
                return Response({"error": "Stripe could not be reached. Try again."}, status=502)
            booking.refresh_from_db()
            return Response(AdminBookingDetailSerializer(booking).data)
        # held -> confirmed: a booking settled outside Stripe.
        return super().partial_update(request, *args, **kwargs)


class AdminBlockedDateViewSet(viewsets.ModelViewSet):
    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAdminUser]
    serializer_class = AdminBlockedDateSerializer
    queryset = BlockedDate.objects.order_by("date")

    def create(self, request, *args, **kwargs):
        """Block a date. Holds on it are released at once (their Stripe
        sessions expired, so nobody can pay for a blocked day); paid
        bookings are kept and counted so the admin can contact them."""
        response = super().create(request, *args, **kwargs)
        blocked_date = response.data.get("date")
        if response.status_code == status.HTTP_201_CREATED and blocked_date:
            outcomes = release_holds_on_date(blocked_date)
            response.data["released_holds"] = outcomes["released"]
            response.data["confirmed_bookings"] = EventBooking.objects.filter(
                date=blocked_date,
                status=EventBooking.Status.CONFIRMED,
            ).count()
        return response


class AdminEventConfigView(generics.RetrieveUpdateAPIView):
    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAdminUser]
    serializer_class = AdminEventConfigSerializer

    def get_object(self):
        return EventConfig.load()


class AdminTimeSlotViewSet(viewsets.ModelViewSet):
    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAdminUser]
    serializer_class = AdminTimeSlotSerializer
    queryset = TimeSlot.objects.order_by("order", "start_time")

    def destroy(self, request, *args, **kwargs):
        slot = self.get_object()
        upcoming = EventBooking.objects.filter(
            time_slot=slot,
            date__gte=booking_today(),
            status__in=[EventBooking.Status.HELD, EventBooking.Status.CONFIRMED],
        ).count()
        if upcoming:
            # Deleting would detach those bookings from their times (the
            # foreign key is SET_NULL) and free the slot for double booking.
            return Response(
                {"error": f"This slot has {upcoming} upcoming booking(s). Turn it off instead of deleting it."},
                status=409,
            )
        return super().destroy(request, *args, **kwargs)
