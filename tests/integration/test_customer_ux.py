import asyncio
import unittest
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlencode, urlsplit

from test_admin import main, request


class SearchHTML(HTMLParser):
    def __init__(self, body):
        super().__init__()
        self.filters = {}
        self.clear = None
        self.cards = []
        self.inputs = {}
        self.selected = None
        self.in_search = False
        self.in_sort = False
        self.in_h2 = False
        self.feed(body)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self.in_search = a.get("id") == "search-form"
        if tag == "h2":
            self.in_h2 = True
        if tag == "a":
            if "data-filter" in a:
                self.filters[a["data-filter"]] = a["href"]
            if a.get("data-clear-filters") is not None:
                self.clear = a["href"]
            if self.in_h2 and a.get("href", "").startswith("/cars/"):
                self.cards.append(int(a["href"].split("/")[-1]))
        if self.in_search and tag == "input" and a.get("name"):
            self.inputs[a["name"]] = a.get("value", "")
        if self.in_search and tag == "select":
            self.in_sort = a.get("name") == "sort"
        if self.in_sort and tag == "option" and "selected" in a:
            self.selected = a["value"]

    def handle_endtag(self, tag):
        if tag == "form":
            self.in_search = False
        if tag == "select":
            self.in_sort = False
        if tag == "h2":
            self.in_h2 = False


class CustomerUXTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with main.db() as c:
            c.execute(
                "INSERT INTO users(name,email,password_hash) VALUES(?,?,?)",
                ("Buyer", "buyer@example.invalid", main.password_hash("example-password")),
            )
            c.execute(
                "INSERT INTO cars(user_id,brand,model,trim,year,mileage,price) VALUES(1,'Toyota','Corolla Altis','1.6 G',2021,60000,450000)"
            )

    def call(self, *args, **kwargs):
        return asyncio.run(request(*args, user=None, **kwargs))

    def test_search(self):
        for query in ["Toyota Altis", "Corolla Altis", "Altis"]:
            status, body = self.call("/?" + urlencode({"q": query, "max_price": ""}))
            self.assertEqual(status, 200)
            self.assertIn("450,000", body)
        status, body = self.call("/?max_price=400000&q=Altis")
        self.assertNotIn("450,000", body)
        for value in ["-1", "abc", "1.5", "100000001"]:
            status, body = self.call("/?max_price=" + value)
            self.assertEqual(status, 200)
            self.assertIn('role="alert"', body)
        self.assertEqual(self.call("/search/google?max_price=", return_headers=True)[0], 303)

    def test_filter_removal_preserves_other_values(self):
        values = dict(q='รถ & + % "', brand="Toyota", max_price="500000", sort="price_asc")
        status, body = self.call("/?" + urlencode(values))
        self.assertEqual(status, 200)
        html = SearchHTML(body)
        self.assertEqual(set(html.filters), {"q", "brand", "max_price"})
        for key, url in html.filters.items():
            expected = {k: [v] for k, v in values.items() if k != key}
            self.assertEqual(parse_qs(urlsplit(url).query), expected)
            self.assertEqual(self.call(url)[0], 200)
        self.assertNotIn('value="รถ & + % ""', body)

    def test_clear_filters_and_invalid_budget(self):
        for budget in ["", "0", "abc"]:
            with self.subTest(budget=budget):
                status, body = self.call(
                    "/?"
                    + urlencode(dict(q="Altis", brand="Toyota", max_price=budget, sort="price_asc"))
                )
                self.assertEqual(status, 200)
                html = SearchHTML(body)
                self.assertEqual(
                    parse_qs(urlsplit(html.clear or "").query), {"sort": ["price_asc"]}
                )
                if budget == "abc":
                    self.assertIn('role="alert"', body)
                    self.assertEqual(
                        parse_qs(urlsplit(html.filters["max_price"]).query),
                        {"q": ["Altis"], "brand": ["Toyota"], "sort": ["price_asc"]},
                    )
                    self.assertIn("450,000", self.call(html.filters["max_price"])[1])
                else:
                    self.assertNotIn("max_price", html.filters)

    def add_sort_car(self, model, price, year=2021, mileage=50000, user_id=1, is_visible=1):
        with main.db() as c:
            cursor = c.execute(
                "INSERT INTO cars(user_id,brand,model,year,mileage,price,is_visible) VALUES(?,?,?,?,?,?,?)",
                (user_id, "Toyota", model, year, mileage, price, is_visible),
            )
            car_id = cursor.lastrowid

        def cleanup():
            with main.db() as c:
                c.execute("DELETE FROM cars WHERE id=?", (car_id,))

        self.addCleanup(cleanup)
        return car_id

    def test_search_sort_order(self):
        a = self.add_sort_car("SortOrder", 400000, 2020, 90000)
        b = self.add_sort_car("SortOrder", 300000, 2022, 30000)
        c = self.add_sort_car("SortOrder", 300000, 2021, 60000)
        for sort, expected in [
            ("", [c, b, a]),
            ("newest", [c, b, a]),
            ("price_asc", [c, b, a]),
            ("price_desc", [a, c, b]),
            ("year_desc", [b, c, a]),
            ("mileage_asc", [b, c, a]),
        ]:
            with self.subTest(sort=sort):
                status, body = self.call("/?" + urlencode(dict(q="SortOrder", sort=sort)))
                self.assertEqual(status, 200)
                self.assertEqual(SearchHTML(body).cards, expected)

    def test_unknown_sort_falls_back(self):
        a = self.add_sort_car("SortUnknown", 300000)
        b = self.add_sort_car("SortUnknown", 400000)
        status, body = self.call(
            "/?" + urlencode(dict(q="SortUnknown", sort="price; DROP TABLE cars"))
        )
        self.assertEqual(status, 200)
        html = SearchHTML(body)
        self.assertEqual(html.cards, [b, a])
        self.assertEqual(html.selected, "newest")
        with main.db() as c:
            self.assertGreater(c.execute("SELECT COUNT(*) FROM cars").fetchone()[0], 0)

    def test_sort_before_limit_and_visibility(self):
        first = self.add_sort_car("SortLimit", 1000)
        for i in range(100):
            self.add_sort_car("SortLimit", 200000 + i)
        status, body = self.call("/?q=SortLimit&sort=price_asc")
        self.assertEqual(status, 200)
        html = SearchHTML(body)
        self.assertEqual(len(html.cards), 100)
        self.assertEqual(html.cards[0], first)
        visible = self.add_sort_car("SortVisibility", 400000)
        self.add_sort_car("SortVisibility", 1000, is_visible=0)
        with main.db() as c:
            uid = c.execute(
                "INSERT INTO users(name,email,password_hash,is_active) VALUES('Inactive','inactive@example.invalid','unused',0)"
            ).lastrowid

        def cleanup_user():
            with main.db() as c:
                c.execute("DELETE FROM users WHERE id=?", (uid,))

        self.addCleanup(cleanup_user)
        self.add_sort_car("SortVisibility", 1000, user_id=uid)
        for sort in ["newest", "price_asc", "price_desc", "year_desc", "mileage_asc"]:
            status, body = self.call("/?q=SortVisibility&sort=" + sort)
            self.assertEqual(status, 200)
            self.assertEqual(SearchHTML(body).cards, [visible])

    def test_sort_form_keeps_filters(self):
        cheap = self.add_sort_car("SortForm", 300000)
        expensive = self.add_sort_car("SortForm", 400000)
        self.add_sort_car("SortForm", 600000)
        values = dict(q="SortForm", brand="Toyota", max_price="500000", sort="price_desc")
        status, body = self.call("/?" + urlencode(values))
        self.assertEqual(status, 200)
        html = SearchHTML(body)
        self.assertEqual(html.selected, "price_desc")
        submitted = {k: html.inputs[k] for k in ["q", "brand", "max_price"]}
        submitted["sort"] = html.selected
        self.assertEqual(submitted, values)
        self.assertEqual(
            SearchHTML(self.call("/?" + urlencode(submitted))[1]).cards, [expensive, cheap]
        )

    def test_favorites_login_return(self):
        status, body, headers = self.call("/favorites", return_headers=True)
        self.assertEqual(status, 303)
        self.assertIn(b"/login?next=%2Ffavorites", dict(headers)[b"location"])
        for target, expected in [
            ("/favorites", "/favorites"),
            ("//evil.example", "/dashboard"),
            ("/cars/1", "/cars/1"),
        ]:
            status, body, headers = self.call(
                "/login",
                "POST",
                dict(
                    email="buyer@example.invalid",
                    password="example-password",
                    csrf="a" * 64,
                    next=target,
                ),
                return_headers=True,
            )
            self.assertEqual(status, 303)
            self.assertEqual(dict(headers)[b"location"].decode(), expected)
        status, body = self.call(
            "/login",
            "POST",
            dict(
                email="buyer@example.invalid",
                password="wrong-pass",
                csrf="a" * 64,
                next="/favorites",
            ),
        )
        self.assertIn('value="/favorites"', body)
        self.assertIn('value="buyer@example.invalid"', body)

    def test_detail_and_finance(self):
        status, body = self.call("/cars/1")
        self.assertEqual(status, 200)
        self.assertNotIn("<model-viewer", body)
        self.assertNotIn("empty-view", body)
        self.assertIn("mailto:buyer%40example.invalid", body)
        self.assertLess(body.index("ภาพถ่ายรถ"), body.index("<h2>รายละเอียดรถ"))
        status, body = self.call("/finance")
        self.assertEqual(status, 200)
        self.assertIn('id="finance-budget" class="panel" hidden disabled', body)
        self.assertNotIn('value="18000"', body)
        self.assertEqual(self.call("/estimate")[0], 200)


if __name__ == "__main__":
    unittest.main()
