"""Every page loads the helpers its scripts depend on, and every asset it references exists."""
import re
import unittest
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / 'app' / 'static'
DEFINES_DOLLAR = re.compile(r'(?:^|[;\s])(?:const|let|var)\s+\$\s*=|function\s+\$\s*\(|window\.\$\s*=', re.M)
USES_DOLLAR = re.compile(r'(?<![\w$.])\$\(')


class StaticPageTests(unittest.TestCase):
    def pages(self):
        for page in sorted(STATIC.glob('*.html')):
            html = page.read_text(encoding='utf-8')
            yield page, html, re.findall(r'<script[^>]+src="/([^"?]+)"', html)

    def test_scripts_only_use_dollar_helper_when_page_defines_it(self):
        for page, _, scripts in self.pages():
            sources = {name: (STATIC / name).read_text(encoding='utf-8') for name in scripts if (STATIC / name).exists()}
            defined = any(DEFINES_DOLLAR.search(text) for text in sources.values())
            for name, text in sources.items():
                if USES_DOLLAR.search(text) and not DEFINES_DOLLAR.search(text):
                    self.assertTrue(defined, f'{page.name} loads {name}, which calls $() but no loaded script defines it')

    def test_referenced_local_assets_exist(self):
        for page, html, scripts in self.pages():
            styles = re.findall(r'<link[^>]+href="/([^"?]+\.css)"', html)
            for name in scripts + styles:
                self.assertTrue((STATIC / name).exists(), f'{page.name} references missing /{name}')

    def test_every_page_with_the_zoho_card_has_the_recipient_panel(self):
        for page, html, scripts in self.pages():
            if 'cloud-connections.js' in scripts and 'data-provider="zoho"' in html:
                self.assertIn('id="zoho-recipients"', html, page.name + ' shows the Zoho card without its recipient panel')


if __name__ == '__main__':
    unittest.main()
