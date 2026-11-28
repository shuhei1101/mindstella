"""PoC の検証ページを開き、mdmark の要素が描いた DOM のボタン・属性を書き出す。"""
import json
import sys
from playwright.sync_api import sync_playwright

URL = sys.argv[1]
with sync_playwright() as p:
    b = p.chromium.launch()
    page = b.new_page(viewport={"width": 1280, "height": 900})
    page.goto(URL)
    page.wait_for_function("document.querySelector('#tbl table') && document.querySelector('#board .mdmark') && document.querySelector('#map figure')", timeout=30000)
    page.wait_for_timeout(1500)
    info = page.evaluate("""() => {
      const pick = (sel) => [...document.querySelectorAll(sel)].map(e => ({tag: e.tagName, cls: e.className && e.className.baseVal === undefined ? e.className : '', label: e.getAttribute('aria-label') || e.title || e.textContent.trim().slice(0,30)}));
      return {
        tblButtons: pick('#tbl button'),
        tblRowAttrs: [...document.querySelectorAll('#tbl tbody tr')].map(r => [...r.attributes].map(a => a.name+'='+a.value).join(' ')),
        boardButtons: pick('#board button').slice(0,20),
        boardCards: [...document.querySelectorAll('#board [class*=card], #board li')].slice(0,4).map(e=>e.outerHTML.slice(0,300)),
        mapButtons: pick('#map button'),
        pie: document.querySelector('#pie').textContent.trim().slice(0,200),
        notices: [...document.querySelectorAll('.mdmark-notice')].map(n=>n.textContent.trim().slice(0,200)),
      };
    }""")
    print(json.dumps(info, ensure_ascii=False, indent=1))
    b.close()
