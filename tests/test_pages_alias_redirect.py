import importlib.util
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "ensure-pagesdev-alias-redirect.py"
SPEC = importlib.util.spec_from_file_location("pages_alias_redirect", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class PagesAliasRedirectContractTests(unittest.TestCase):
    def test_redirect_targets_canonical_www_host(self):
        self.assertEqual(MODULE.SOURCE_URL, "noetfield-www.pages.dev/")
        self.assertEqual(MODULE.TARGET_URL, "https://www.noetfield.com/")
        self.assertEqual(MODULE.REDIRECT["status_code"], 301)

    def test_redirect_preserves_path_and_query(self):
        self.assertIs(MODULE.REDIRECT["subpath_matching"], True)
        self.assertIs(MODULE.REDIRECT["preserve_path_suffix"], True)
        self.assertIs(MODULE.REDIRECT["preserve_query_string"], True)

    def test_redirect_is_limited_to_exact_pages_alias_host(self):
        self.assertIs(MODULE.REDIRECT["include_subdomains"], False)
        self.assertEqual(
            MODULE.RULE["action_parameters"]["from_list"]["name"],
            MODULE.LIST_NAME,
        )
        self.assertEqual(
            MODULE.RULE["action_parameters"]["from_list"]["key"],
            "http.request.full_uri",
        )

    def test_rule_is_a_bulk_redirect_rule(self):
        self.assertEqual(MODULE.RULE["action"], "redirect")
        self.assertEqual(
            MODULE.RULE["expression"],
            "http.request.full_uri in $" + MODULE.LIST_NAME,
        )
        self.assertTrue(MODULE.RULE["enabled"])


if __name__ == "__main__":
    unittest.main()
