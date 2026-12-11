"""Small helpers so the tests read like the business, not like fixtures."""

from decimal import Decimal

from market.models import Address, City, Product, Store, User


def make_city(slug="shebin", name="Shebin El Kom"):
    return City.objects.create(name=name, slug=slug)


def make_user(phone, role, name="", city=None):
    return User.objects.create_user(phone=phone, role=role, full_name=name, city=city)


def make_store(owner, city, name):
    return Store.objects.create(owner=owner, city=city, name=name)


def make_product(store, name, price):
    return Product.objects.create(store=store, name=name, price=Decimal(price))


def make_address(user, city, line1="1 Main Street"):
    return Address.objects.create(user=user, city=city, line1=line1, label="Home")
