import pytest

from marketplace import listing_fields, normalize


def test_normalize():
    assert normalize("ดีแม็กซ์") == normalize("D-Max")


def test_contact_fields():
    with pytest.raises(ValueError):
        listing_fields("เชียงใหม่", "bad phone", "", "private", "available")
