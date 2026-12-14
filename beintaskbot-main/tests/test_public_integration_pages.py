"""Public marketplace localization must not require authentication."""

import ast
from pathlib import Path
import unittest
from types import SimpleNamespace

from aiohttp import web

from public_integration_pages import localized_page


ROOT = Path(__file__).resolve().parents[1]


def public_request(language=None):
    return SimpleNamespace(query={} if language is None else {"lang": language})


class PublicIntegrationPagesTests(unittest.TestCase):
    def test_primary_product_landings_link_each_other_and_offer_three_languages(self):
        crm = (ROOT / "docs" / "landing.html").read_text(encoding="utf-8")
        connector = (ROOT / "docs" / "connector-landing.html").read_text(encoding="utf-8")

        for language in ("az", "ru", "en"):
            self.assertIn(f'data-language="{language}"', connector)
        self.assertIn('data-language="ru"', connector)
        self.assertIn('data-language="en"', connector)
        self.assertIn('href="#integrations"', crm)
        self.assertIn('data-i18n="crmFooter"', connector)
        self.assertIn('href="/support?lang=en" data-public-page="support"', crm)
        self.assertIn('data-site-language="en"', crm)
        self.assertIn('data-site-language="az"', crm)
        self.assertIn('data-site-language="ru"', crm)
        self.assertIn('/assets/landing-language.js', crm)
        self.assertIn("link.href='/?site_lang='+lang", connector)

    def test_localized_site_routes_use_the_current_product_landing(self):
        for language in ("en", "ru", "az"):
            response = localized_page(public_request(language), "site")
            self.assertEqual(response._path, ROOT / "docs" / "landing.html")
            html = response._path.read_text(encoding="utf-8")
            self.assertIn('href="/app/favicon.ico?v=beinone"', html)
            self.assertIn("BeinSystems", html)
            self.assertNotIn("BeinSystems Operator", html)

    def test_crm_landing_language_script_defaults_to_english_and_persists_choice(self):
        script = (ROOT / "docs" / "landing-language.js").read_text(encoding="utf-8")
        self.assertIn("|| 'en'", script)
        self.assertIn("crm.site.language", script)
        self.assertIn("site_language=${language}", script)
        self.assertIn("const languages = ['en', 'az', 'ru']", script)

    def test_explicit_languages_map_to_existing_pages(self):
        for kind, language, filename in (
            ("site", "az", "landing.html"),
            ("site", "en", "landing.html"),
            ("site", "ru", "landing.html"),
            ("privacy", "az", "privacy-policy-az.html"),
            ("privacy", "en", "privacy-policy-en.html"),
            ("support", "en", "support.html"),
            ("privacy", "ru", "privacy-policy.html"),
        ):
            with self.subTest(kind=kind, language=language):
                response = localized_page(public_request(language), kind)
                self.assertIsInstance(response, web.FileResponse)
                self.assertEqual(response._path, ROOT / "docs" / filename)
                self.assertTrue(response._path.is_file())
                self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")

    def test_no_language_keeps_original_site_and_policy(self):
        for kind in ("site", "privacy"):
            self.assertIsNone(localized_page(public_request(), kind))

    def test_retired_tour_query_keeps_the_current_localized_landing(self):
        response = localized_page(SimpleNamespace(query={"lang": "en", "tour": "chat"}), "site")
        self.assertEqual(response._path, ROOT / "docs" / "landing.html")
        response = localized_page(SimpleNamespace(query={"lang": "ru", "tour": "../../bot.py"}), "site")
        self.assertEqual(response._path, ROOT / "docs" / "landing.html")

    def test_current_landing_has_localized_mobile_navigation_and_correct_integrations(self):
        html = (ROOT / "docs" / "landing.html").read_text(encoding="utf-8")
        script = (ROOT / "docs" / "landing-language.js").read_text(encoding="utf-8")
        self.assertIn('class="mobile-nav"', html)
        self.assertIn('.mobile-nav-panel [lang]', html)
        self.assertNotIn('href="/news"', html)
        self.assertNotIn('href="/nece-baslamaq"', html)
        self.assertIn('<h3>WhatsApp</h3>', html)
        self.assertNotIn('WhatsApp · WeCall', html)
        self.assertIn('<h3>BeinSystems ERP</h3>', html)
        self.assertIn('Warehouse accounting', html)
        self.assertIn('Anbar uçotu', html)
        self.assertIn('Складской учёт', html)
        self.assertNotIn('BeinSystems Operator', html)
        self.assertNotIn("'News'", script)

    def test_query_cannot_choose_arbitrary_files(self):
        for language in ("../../bot.py", "tr", "EN", "ru/../../bot.py"):
            self.assertIsNone(localized_page(public_request(language), "site"))
        self.assertIsNone(localized_page(public_request("en"), "secrets"))

    def test_removed_public_pages_are_gone_and_not_linked(self):
        landing = (ROOT / "docs" / "landing.html").read_text(encoding="utf-8")
        self.assertNotIn('href="/news"', landing)
        self.assertNotIn('href="/nece-baslamaq"', landing)
        self.assertFalse((ROOT / "docs" / "news.html").exists())
        self.assertFalse((ROOT / "docs" / "nece-baslamaq.html").exists())
        tree = ast.parse((ROOT / "bot.py").read_text(encoding="utf-8"))
        retired_routes = {
            node.args[0].value: node.args[1].id
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "add_get"
            and len(node.args) >= 2
            and isinstance(node.args[0], ast.Constant)
            and node.args[0].value in {"/news", "/nece-baslamaq"}
            and isinstance(node.args[1], ast.Name)
        }
        self.assertEqual(retired_routes, {"/news": "serve_news_page", "/nece-baslamaq": "serve_getting_started_page"})

    def test_russian_public_pages_have_no_other_crm_brand(self):
        policy = (ROOT / "docs" / "privacy-policy.html").read_text(encoding="utf-8")
        self.assertIn('lang="ru"', policy)
        self.assertIn("n.qasimov@bein.az", policy)
        self.assertNotIn("<script", policy.lower())
        script = (ROOT / "docs" / "landing-language.js").read_text(encoding="utf-8")
        self.assertIn("const languages = ['en', 'az', 'ru']", script)
        landing = (ROOT / "docs" / "landing.html").read_text(encoding="utf-8")
        self.assertIn('lang="ru">Как это работает</span>', landing)

    def test_handlers_return_localized_response_before_legacy_fallback(self):
        tree = ast.parse((ROOT / "bot.py").read_text(encoding="utf-8"))
        for name, kind in (("serve_landing_page", "site"), ("serve_privacy_policy", "privacy")):
            function = next(node for node in tree.body if isinstance(node, ast.AsyncFunctionDef) and node.name == name)
            calls = [node for node in ast.walk(function) if isinstance(node, ast.Call)
                     and isinstance(node.func, ast.Name) and node.func.id == "localized_page"]
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0].args[1].value, kind)
            early_return = next(node for node in function.body if isinstance(node, ast.If))
            self.assertIsInstance(early_return.body[0], ast.Return)
            self.assertEqual(early_return.body[0].value.id, "localized")


if __name__ == "__main__":
    unittest.main()

