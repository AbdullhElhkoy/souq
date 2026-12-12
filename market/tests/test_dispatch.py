"""Dispatch: who gets asked, one store at a time, and what happens when a
rider says no, runs out of time, or has to hand the trip over.

The rules under test:
  * only a verified, available rider in the order's city is asked;
  * best rating first, then the rider with fewer live trips;
  * offers go out one at a time and a timeout moves the trip on;
  * an order never sits with nobody asked;
  * each store's slice moves to `with_driver` on its own pickup;
  * a handover moves the fee with the trip and leaves the ledger clean.
"""

from datetime import timedelta
from decimal import Decimal

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from market import services
from market.models import (
    Delivery,
    DeliveryHandover,
    DeliveryOffer,
    Order,
    Rating,
    SubOrder,
    Transaction,
    User,
)
from market.tests.factories import (
    make_address,
    make_city,
    make_product,
    make_store,
    make_user,
)


class DispatchBase(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.city = make_city()
        self.elsewhere = make_city(slug="tanta", name="Tanta")
        self.buyer = make_user("+201111111111", User.Role.BUYER, "Buyer", self.city)
        self.seller_a = make_user("+201111111112", User.Role.SELLER, "Seller A", self.city)
        self.seller_b = make_user("+201111111113", User.Role.SELLER, "Seller B", self.city)
        self.admin = make_user("+201111111119", User.Role.ADMIN, "Admin", self.city)
        self.admin.is_staff = True
        self.admin.save()
        self.store_a = make_store(self.seller_a, self.city, "Store A")
        self.store_b = make_store(self.seller_b, self.city, "Store B")
        self.tomato = make_product(self.store_a, "Tomato", "25.00")
        self.bread = make_product(self.store_b, "Bread", "10.00")
        self.address = make_address(self.buyer, self.city, "١٢ شارع الجمهورية")

    # -- helpers ----------------------------------------------------------

    def as_user(self, user):
        self.client.force_authenticate(user=user)
        return self.client

    def rider(self, phone, name="Rider", city=None, verified=True, available=True):
        user = make_user(phone, User.Role.DRIVER, name, city or self.city, verified=verified)
        if not available:
            profile = user.driver_profile
            profile.is_available = False
            profile.save(update_fields=["is_available"])
        return user

    def rate(self, rider, score):
        """One buyer rating for a rider, on its own order (one per pair)."""
        order = services.create_order(
            buyer=self.buyer,
            city=self.city,
            lines=[{"product": self.tomato, "quantity": 1}],
            address=self.address,
        )
        return Rating.objects.create(
            order=order, rater=self.buyer, ratee=rider, driver=rider, score=score
        )

    def ready_order(self, stores=1):
        lines = [{"product": self.tomato, "quantity": 2}]
        if stores > 1:
            lines.append({"product": self.bread, "quantity": 3})
        order = services.create_order(
            buyer=self.buyer, city=self.city, lines=lines, address=self.address
        )
        services.mark_order_paid(order)
        for sub in order.sub_orders.all():
            services.advance_sub_order(sub, SubOrder.Status.ACCEPTED)
            services.advance_sub_order(sub, SubOrder.Status.READY)
        order.refresh_from_db()
        return order

    def give_live_trip(self, rider):
        order = self.ready_order()
        return services.assign_driver(order, rider)

    def offer_to(self, order):
        delivery = services.start_dispatch(order)
        return delivery, services.live_offer_for(delivery)


class RankingTests(DispatchBase):
    def test_only_verified_available_riders_in_the_order_city_are_offered(self):
        good = self.rider("+201000000001", "Good")
        self.rider("+201000000002", "Unverified", verified=False)
        self.rider("+201000000003", "Away", available=False)
        self.rider("+201000000004", "Tanta", city=self.elsewhere)

        order = self.ready_order()
        ids = [row["driver_id"] for row in services.ranked_riders(order)]
        self.assertEqual(ids, [good.id])

    def test_best_rating_first(self):
        low = self.rider("+201000000011", "Low")
        high = self.rider("+201000000012", "High")
        self.rate(low, 3)
        self.rate(high, 5)

        order = self.ready_order()
        ids = [row["driver_id"] for row in services.ranked_riders(order)]
        self.assertEqual(ids, [high.id, low.id])

    def test_a_rider_with_no_trips_is_preferred_over_a_busy_one_at_the_same_rating(self):
        busy = self.rider("+201000000021", "Busy")
        free = self.rider("+201000000022", "Free")
        self.give_live_trip(busy)

        order = self.ready_order()
        rows = services.ranked_riders(order)
        self.assertEqual([row["driver_id"] for row in rows], [free.id, busy.id])
        self.assertEqual(rows[0]["live_deliveries"], 0)
        self.assertEqual(rows[1]["live_deliveries"], 1)

    def test_a_new_rider_is_not_put_last_for_having_no_ratings(self):
        rated_low = self.rider("+201000000031", "Rated low")
        new = self.rider("+201000000032", "New")
        self.rate(rated_low, 2)

        order = self.ready_order()
        rows = services.ranked_riders(order)
        self.assertEqual(rows[0]["driver_id"], new.id)
        self.assertEqual(Decimal(rows[0]["rating"]), Decimal("4.00"))

    def test_the_ranking_carries_rating_photo_and_vehicle(self):
        rider = self.rider("+201000000041", "Photo rider")
        self.rate(rider, 4)

        order = self.ready_order()
        row = services.ranked_riders(order)[0]
        self.assertEqual(row["driver_id"], rider.id)
        self.assertEqual(row["vehicle"], "موتوسيكل")
        self.assertEqual(row["photo_url"], f"/api/riders/{rider.id}/photo/")
        self.assertEqual(Decimal(row["rating"]), Decimal("4.00"))
        self.assertEqual(row["rating_count"], 1)


class OfferTests(DispatchBase):
    def test_dispatch_asks_the_best_rider_and_leaves_the_slices_alone(self):
        best = self.rider("+201000000101", "Best")
        self.rider("+201000000102", "Second")
        self.rate(best, 5)

        order = self.ready_order()
        delivery, offer = self.offer_to(order)

        self.assertEqual(delivery.status, Delivery.Status.PENDING)
        self.assertEqual(Decimal(delivery.fee), Decimal("30.00"))
        self.assertIsNone(delivery.driver_id)
        self.assertFalse(delivery.needs_attention)
        self.assertEqual(offer.driver_id, best.id)
        self.assertEqual(offer.status, DeliveryOffer.Status.OFFERED)
        self.assertGreater(offer.expires_at, timezone.now())
        # nothing has been collected yet
        self.assertEqual(order.sub_orders.get().status, SubOrder.Status.READY)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.READY)

    def test_accepting_makes_the_trip_theirs(self):
        rider = self.rider("+201000000111", "Rider")
        order = self.ready_order()
        delivery, offer = self.offer_to(order)

        delivery = services.accept_offer(offer, rider)
        delivery.refresh_from_db()
        offer.refresh_from_db()
        self.assertEqual(delivery.driver_id, rider.id)
        self.assertEqual(delivery.status, Delivery.Status.ASSIGNED)
        self.assertEqual(offer.status, DeliveryOffer.Status.ACCEPTED)
        self.assertIsNotNone(offer.responded_at)
        # the goods are still at the shop until the rider collects them
        self.assertEqual(order.sub_orders.get().status, SubOrder.Status.READY)

    def test_declining_passes_it_straight_to_the_next_rider(self):
        first = self.rider("+201000000121", "First")
        second = self.rider("+201000000122", "Second")
        self.rate(first, 5)

        order = self.ready_order()
        delivery, offer = self.offer_to(order)
        self.assertEqual(offer.driver_id, first.id)

        next_offer = services.decline_offer(offer, first, "بعيد عني")
        offer.refresh_from_db()
        self.assertEqual(offer.status, DeliveryOffer.Status.DECLINED)
        self.assertEqual(offer.note, "بعيد عني")
        self.assertIsNotNone(next_offer)
        self.assertEqual(next_offer.driver_id, second.id)
        self.assertEqual(next_offer.round, 1)
        self.assertEqual(next_offer.rank, 2)

    def test_a_timed_out_offer_moves_to_the_next_rider(self):
        first = self.rider("+201000000131", "First")
        second = self.rider("+201000000132", "Second")
        self.rate(first, 5)

        order = self.ready_order()
        delivery, offer = self.offer_to(order)
        offer.expires_at = timezone.now() - timedelta(seconds=1)
        offer.save(update_fields=["expires_at"])

        counts = services.expire_delivery_offers()
        offer.refresh_from_db()
        self.assertEqual(offer.status, DeliveryOffer.Status.EXPIRED)
        self.assertEqual(counts["expired"], 1)
        self.assertEqual(counts["offered"], 1)
        live = services.live_offer_for(delivery)
        self.assertEqual(live.driver_id, second.id)

    def test_an_expired_offer_cannot_be_accepted(self):
        rider = self.rider("+201000000141", "Rider")
        order = self.ready_order()
        delivery, offer = self.offer_to(order)
        offer.expires_at = timezone.now() - timedelta(seconds=1)
        offer.save(update_fields=["expires_at"])

        with self.assertRaisesMessage(Exception, ""):
            services.accept_offer(offer, rider)
        offer.refresh_from_db()
        delivery.refresh_from_db()
        self.assertEqual(offer.status, DeliveryOffer.Status.EXPIRED)
        self.assertIsNone(delivery.driver_id)

    def test_only_the_offered_rider_can_take_it(self):
        asked = self.rider("+201000000151", "Asked")
        other = self.rider("+201000000152", "Other")
        order = self.ready_order()
        delivery, offer = self.offer_to(order)

        with self.assertRaisesMessage(Exception, ""):
            services.accept_offer(offer, other)
        offer.refresh_from_db()
        delivery.refresh_from_db()
        self.assertEqual(offer.status, DeliveryOffer.Status.OFFERED)
        self.assertIsNone(delivery.driver_id)
        self.assertEqual(offer.driver_id, asked.id)

    @override_settings(RIDER_OFFER_RETRY_SECONDS=0)
    def test_when_everyone_says_no_the_order_is_asked_again_not_dropped(self):
        first = self.rider("+201000000161", "First")
        second = self.rider("+201000000162", "Second")
        self.rate(first, 5)

        order = self.ready_order()
        delivery, offer = self.offer_to(order)
        next_offer = services.decline_offer(offer, first)
        self.assertEqual(next_offer.driver_id, second.id)

        spent = services.decline_offer(next_offer, second)
        self.assertIsNone(spent)
        delivery.refresh_from_db()
        self.assertTrue(delivery.needs_attention)
        self.assertEqual(delivery.offer_round, 2)
        self.assertIsNotNone(delivery.next_offer_at)
        self.assertIsNone(services.live_offer_for(delivery))

        # the scheduler comes back after the pause and asks the best rider again
        started = services.dispatch_ready_orders()
        self.assertEqual(started["started"], 1)
        live = services.live_offer_for(delivery)
        self.assertIsNotNone(live)
        self.assertEqual(live.round, 2)
        self.assertEqual(live.driver_id, first.id)
        delivery.refresh_from_db()
        self.assertFalse(delivery.needs_attention)

    def test_dispatch_waits_for_every_store(self):
        self.rider("+201000000171", "Rider")
        order = self.ready_order()
        other = order.sub_orders.exclude(status=SubOrder.Status.READY).first()
        self.assertIsNone(other)
        sub = order.sub_orders.get()
        # take one slice back a step: the trip cannot start yet
        SubOrder.objects.filter(pk=sub.pk).update(status=SubOrder.Status.ACCEPTED)
        with self.assertRaisesMessage(Exception, ""):
            services.start_dispatch(order)


class PerStorePickupTests(DispatchBase):
    def setUp(self):
        super().setUp()
        self.rider_one = self.rider("+201000000201", "Rider one")
        self.order = self.ready_order(stores=2)
        self.delivery = services.assign_driver(self.order, self.rider_one)
        self.sub_a = self.order.sub_orders.get(store=self.store_a)
        self.sub_b = self.order.sub_orders.get(store=self.store_b)

    def test_each_store_is_picked_up_on_its_own(self):
        services.mark_delivery_picked_up(self.delivery, self.sub_a)
        self.sub_a.refresh_from_db()
        self.sub_b.refresh_from_db()
        self.delivery.refresh_from_db()
        self.order.refresh_from_db()

        self.assertEqual(self.sub_a.status, SubOrder.Status.WITH_DRIVER)
        self.assertIsNotNone(self.sub_a.picked_up_at)
        self.assertEqual(self.sub_b.status, SubOrder.Status.READY)
        self.assertEqual(self.delivery.status, Delivery.Status.ASSIGNED)
        self.assertIsNone(self.delivery.picked_up_at)
        # the buyer still sees "ready": one shop has not handed it over yet
        self.assertEqual(self.order.status, Order.Status.READY)

        services.mark_delivery_picked_up(self.delivery, self.sub_b)
        self.delivery.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(self.delivery.status, Delivery.Status.PICKED_UP)
        self.assertEqual(self.order.status, Order.Status.WITH_DRIVER)

    def test_pickup_with_no_store_takes_everything_that_is_ready(self):
        services.mark_delivery_picked_up(self.delivery)
        self.delivery.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(self.delivery.status, Delivery.Status.PICKED_UP)
        self.assertEqual(self.order.status, Order.Status.WITH_DRIVER)

    def test_a_slice_that_is_not_ready_cannot_be_collected(self):
        SubOrder.objects.filter(pk=self.sub_b.pk).update(status=SubOrder.Status.ACCEPTED)
        self.sub_b.refresh_from_db()
        with self.assertRaisesMessage(Exception, ""):
            services.mark_delivery_picked_up(self.delivery, self.sub_b)
        self.sub_b.refresh_from_db()
        self.assertEqual(self.sub_b.status, SubOrder.Status.ACCEPTED)

    def test_the_money_lands_once_everything_is_collected_and_delivered(self):
        services.mark_delivery_picked_up(self.delivery, self.sub_a)
        services.mark_delivery_picked_up(self.delivery, self.sub_b)
        services.mark_delivery_delivered(self.delivery)

        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.DELIVERED)
        self.assertEqual(services.wallet_for(self.rider_one).balance, Decimal("30.00"))
        self.assertEqual(services.wallet_for(self.seller_a).balance, Decimal("50.00"))
        self.assertEqual(services.wallet_for(self.seller_b).balance, Decimal("30.00"))


class ReassignmentTests(DispatchBase):
    def setUp(self):
        super().setUp()
        self.first = self.rider("+201000000301", "First")
        self.second = self.rider("+201000000302", "Second")
        self.order = self.ready_order(stores=2)

    def test_a_handover_before_pickup_moves_the_fee_with_the_trip(self):
        delivery = services.assign_driver(self.order, self.first)
        services.reassign_delivery(delivery, self.second, by=self.admin, reason="الراكب عطل")

        delivery.refresh_from_db()
        self.assertEqual(delivery.driver_id, self.second.id)
        self.assertIsNotNone(delivery.reassigned_at)
        handover = DeliveryHandover.objects.get(delivery=delivery)
        self.assertEqual(handover.from_driver_id, self.first.id)
        self.assertEqual(handover.to_driver_id, self.second.id)
        self.assertFalse(handover.was_picked_up)

        services.mark_delivery_picked_up(delivery)
        services.mark_delivery_delivered(delivery)

        self.assertEqual(services.wallet_for(self.first).balance, Decimal("0.00"))
        self.assertEqual(services.wallet_for(self.second).balance, Decimal("30.00"))
        self.assertEqual(
            Transaction.objects.filter(wallet__user=self.first).count(), 0
        )
        self.assertEqual(
            Transaction.objects.filter(
                wallet__user=self.second, kind=Transaction.Kind.RIDER_EARNING
            ).count(),
            1,
        )

    def test_a_handover_after_pickup_keeps_the_goods_moving(self):
        delivery = services.assign_driver(self.order, self.first)
        services.mark_delivery_picked_up(delivery)
        delivery.refresh_from_db()
        self.assertEqual(delivery.status, Delivery.Status.PICKED_UP)

        services.reassign_delivery(delivery, self.second, by=self.admin, reason="عطل في الموتوسيكل")
        delivery.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(delivery.driver_id, self.second.id)
        self.assertEqual(delivery.status, Delivery.Status.PICKED_UP)
        self.assertEqual(self.order.status, Order.Status.WITH_DRIVER)
        handover = DeliveryHandover.objects.get(delivery=delivery)
        self.assertTrue(handover.was_picked_up)

        services.mark_delivery_delivered(delivery)
        self.assertEqual(services.wallet_for(self.first).balance, Decimal("0.00"))
        self.assertEqual(services.wallet_for(self.second).balance, Decimal("30.00"))

    def test_an_accepted_offer_is_marked_taken_back(self):
        rider = self.rider("+201000000303", "Offered")
        self.rate(rider, 5)
        delivery, offer = self.offer_to(self.order)
        delivery = services.accept_offer(offer, rider)

        services.reassign_delivery(delivery, self.second, by=self.admin)
        offer.refresh_from_db()
        self.assertEqual(offer.status, DeliveryOffer.Status.REASSIGNED)

    def test_a_delivered_trip_cannot_be_handed_over(self):
        delivery = services.assign_driver(self.order, self.first)
        services.mark_delivery_picked_up(delivery)
        services.mark_delivery_delivered(delivery)
        with self.assertRaisesMessage(Exception, ""):
            services.reassign_delivery(delivery, self.second, by=self.admin)

    def test_a_rider_cannot_hand_over_their_own_trip_through_the_api(self):
        delivery = services.assign_driver(self.order, self.first)
        response = self.as_user(self.first).post(
            f"/api/deliveries/{delivery.id}/reassign/",
            {"driver": self.second.id},
            format="json",
        )
        self.assertEqual(response.status_code, 403)
        delivery.refresh_from_db()
        self.assertEqual(delivery.driver_id, self.first.id)


class DispatchApiTests(DispatchBase):
    def test_the_platform_sees_the_ranked_list_with_rating_photo_and_vehicle(self):
        best = self.rider("+201000000401", "Best")
        self.rider("+201000000402", "Other")
        self.rate(best, 5)
        order = self.ready_order()

        body = self.as_user(self.admin).get(f"/api/orders/{order.id}/riders/").json()
        self.assertEqual(len(body["candidates"]), 2)
        self.assertEqual(body["candidates"][0]["driver_id"], best.id)
        self.assertEqual(body["candidates"][0]["vehicle"], "موتوسيكل")
        self.assertEqual(body["candidates"][0]["photo_url"], f"/api/riders/{best.id}/photo/")
        self.assertEqual(Decimal(body["candidates"][0]["rating"]), Decimal("5.00"))
        self.assertIsNone(body["live_offer"])

        self.assertEqual(
            self.as_user(self.buyer).get(f"/api/orders/{order.id}/riders/").status_code,
            403,
        )

    def test_dispatch_endpoint_asks_the_best_rider(self):
        best = self.rider("+201000000411", "Best")
        order = self.ready_order()
        response = self.as_user(self.admin).post(f"/api/orders/{order.id}/dispatch/")
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(body["offer"]["driver"], best.id)
        self.assertEqual(body["delivery"]["status"], "pending")
        self.assertEqual(
            self.as_user(self.buyer).post(f"/api/orders/{order.id}/dispatch/").status_code,
            403,
        )

    def test_a_rider_sees_their_offer_and_accepts_it(self):
        rider = self.rider("+201000000421", "Rider")
        other = self.rider("+201000000422", "Other")
        order = self.ready_order()
        delivery, offer = self.offer_to(order)

        mine = self.as_user(rider).get("/api/rider/offers/").json()
        self.assertEqual(len(mine["offers"]), 1)
        self.assertEqual(mine["offers"][0]["order_id"], order.id)
        self.assertEqual(Decimal(mine["offers"][0]["fee"]), Decimal("30.00"))
        self.assertGreater(mine["offers"][0]["seconds_left"], 0)
        self.assertEqual(
            self.as_user(other).get("/api/rider/offers/").json()["offers"], []
        )

        accepted = self.as_user(rider).post(f"/api/rider/offers/{offer.id}/accept/")
        self.assertEqual(accepted.status_code, 200, accepted.content)
        self.assertEqual(accepted.json()["delivery"]["status"], "assigned")
        delivery.refresh_from_db()
        self.assertEqual(delivery.driver_id, rider.id)

    def test_declining_over_the_api_says_who_gets_it_next(self):
        first = self.rider("+201000000431", "First")
        second = self.rider("+201000000432", "Second")
        self.rate(first, 5)
        order = self.ready_order()
        delivery, offer = self.offer_to(order)

        response = self.as_user(first).post(
            f"/api/rider/offers/{offer.id}/decline/", {"reason": "مشغول"}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(response.json()["declined"])
        self.assertTrue(response.json()["next_offer_sent"])
        self.assertEqual(response.json()["next_driver"], second.id)

    def test_the_availability_switch_stops_new_offers(self):
        rider = self.rider("+201000000441", "Rider")
        order = self.ready_order()

        off = self.as_user(rider).post(
            "/api/rider/availability/", {"is_available": False}, format="json"
        )
        self.assertEqual(off.status_code, 200, off.content)
        self.assertFalse(off.json()["is_available"])
        self.assertEqual(services.ranked_riders(order), [])

        on = self.as_user(rider).post(
            "/api/rider/availability/", {"is_available": True}, format="json"
        )
        self.assertTrue(on.json()["is_available"])
        self.assertEqual([row["driver_id"] for row in services.ranked_riders(order)], [rider.id])

    def test_the_platform_reassigns_over_the_api_and_sees_the_handover(self):
        first = self.rider("+201000000451", "First")
        second = self.rider("+201000000452", "Second")
        order = self.ready_order()
        delivery = services.assign_driver(order, first)

        response = self.as_user(self.admin).post(
            f"/api/deliveries/{delivery.id}/reassign/",
            {"driver": second.id, "reason": "الراكب مشي"},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(body["delivery"]["driver"], second.id)
        self.assertEqual(len(body["handovers"]), 1)
        self.assertEqual(body["handovers"][0]["from_driver"], first.id)
        self.assertEqual(body["handovers"][0]["reason"], "الراكب مشي")

    def test_the_platform_sees_trips_nobody_is_running(self):
        first = self.rider("+201000000461", "First")
        order = self.ready_order()
        delivery, offer = self.offer_to(order)
        services.decline_offer(offer, first)

        body = self.as_user(self.admin).get("/api/admin/deliveries/").json()
        self.assertEqual(body["count"], 1)
        row = body["deliveries"][0]
        self.assertEqual(row["delivery"]["id"], delivery.id)
        self.assertTrue(row["needs_attention"])
        self.assertEqual(row["offer_round"], 2)
        self.assertEqual(
            self.as_user(self.buyer).get("/api/admin/deliveries/").status_code, 403
        )

    def test_pickup_over_the_api_takes_one_store_at_a_time(self):
        rider = self.rider("+201000000471", "Rider")
        order = self.ready_order(stores=2)
        delivery = services.assign_driver(order, rider)
        sub_a = order.sub_orders.get(store=self.store_a)
        sub_b = order.sub_orders.get(store=self.store_b)

        first = self.as_user(rider).post(
            f"/api/deliveries/{delivery.id}/pickup/", {"sub_order": sub_a.id}, format="json"
        )
        self.assertEqual(first.status_code, 200, first.content)
        self.assertEqual(first.json()["order"]["status"], "ready")
        self.assertEqual(first.json()["delivery"]["status"], "assigned")
        stores = {s["name"]: s for s in first.json()["delivery"]["stores"]}
        self.assertTrue(stores["Store A"]["picked_up"])
        self.assertFalse(stores["Store B"]["picked_up"])

        second = self.as_user(rider).post(
            f"/api/deliveries/{delivery.id}/pickup/", {"sub_order": sub_b.id}, format="json"
        )
        self.assertEqual(second.status_code, 200, second.content)
        self.assertEqual(second.json()["order"]["status"], "with_driver")
        self.assertEqual(second.json()["delivery"]["status"], "picked_up")

    def test_a_store_from_another_order_cannot_be_collected(self):
        rider = self.rider("+201000000481", "Rider")
        order = self.ready_order()
        delivery = services.assign_driver(order, rider)
        other_order = self.ready_order()
        other_sub = other_order.sub_orders.get()

        response = self.as_user(rider).post(
            f"/api/deliveries/{delivery.id}/pickup/",
            {"sub_order": other_sub.id},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        other_sub.refresh_from_db()
        self.assertEqual(other_sub.status, SubOrder.Status.READY)
