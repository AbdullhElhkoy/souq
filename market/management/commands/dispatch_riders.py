"""Keep every ready order moving towards a rider.

Run it from cron / Task Scheduler every minute or so:

    python manage.py dispatch_riders

It does three things, in order:
  * an offer that ran out of time moves to the next rider;
  * a ready order with nobody on it gets its first offer;
  * a trip that ran through every rider waits out the pause, then asks them
    again, so an order is never silently left without a rider.
"""

from django.core.management.base import BaseCommand

from market import services


class Command(BaseCommand):
    help = "Offer ready orders to riders and move timed-out offers on."

    def handle(self, *args, **options):
        expired = services.expire_delivery_offers()
        started = services.dispatch_ready_orders()
        self.stdout.write(
            self.style.SUCCESS(
                "Offers expired: {expired}, passed on: {offered}, waiting on the "
                "next pass: {waiting}. Trips started: {started}.".format(
                    started=started["started"], **expired
                )
            )
        )
