"""PoC の成功条件ごとに mdmark の要素を操作し、結果を JSON で出す。

python check.py {検証ページの URL} > result.json
"""
import json
import sys

from playwright.sync_api import sync_playwright

URL = sys.argv[1]
# 要素が送信する CustomEvent を、型定義に無い名前も含めて全て記録する
LOG_EVENTS = """
window.__all = [];
const orig = EventTarget.prototype.dispatchEvent;
EventTarget.prototype.dispatchEvent = function (e) {
  if (e instanceof CustomEvent && e.type.startsWith('mdmark')) window.__all.push({type: e.type, detail: e.detail});
  return orig.call(this, e);
};
"""
VISIBLE_KEYS = "() => [...document.querySelectorAll('#tbl tbody tr[data-key]')].filter(r => !r.hidden && r.offsetParent).map(r => r.dataset.key)"


def ready(page):
    page.wait_for_function(
        "document.querySelector('#tbl table') && document.querySelector('#board .mdmark-view') && document.querySelector('#map figure') && document.querySelector('#pie figure')",
        timeout=30000,
    )
    page.wait_for_timeout(800)


def events(page, clear=True):
    got = page.evaluate("() => window.__all.map(e => ({type: e.type, detail: e.detail}))")
    if clear:
        page.evaluate("() => { window.__all = []; window.__events = []; }")
    return got


def types(evs):
    return [e["type"] for e in evs]


def run(page):
    r = {}

    # 表の状態を残す: 操作のたびに mdmark-table-state が届き、state で読めるか
    events(page)
    page.click("#tbl button.mdmark-sort:has-text('タイトル')")
    sort_ev = events(page)
    page.evaluate("() => document.querySelectorAll('#tbl button.mdmark-pin')[2].click()")
    pin_ev = events(page)
    r["表の状態を残す"] = {
        "並べ替えで届いたイベント": [e for e in sort_ev if e["type"] == "mdmark-table-state"][:1],
        "ピン止めで届いたイベントの種類": types(pin_ev),
        "state の読み取り": page.evaluate("() => document.querySelector('#tbl').state"),
    }

    # 表の状態の保持: rows の代入し直しで保たれ、外から state で絞り込みを指定できるか
    before = page.evaluate("() => document.querySelector('#tbl').state.sort")
    page.evaluate("() => { document.querySelector('#tbl').rows = [...window.__rows]; }")
    page.wait_for_timeout(300)
    after = page.evaluate("() => document.querySelector('#tbl').state.sort")
    page.evaluate("() => { const t = document.querySelector('#tbl'); t.state = {...t.state, filters: {state: ['対応中']}}; }")
    page.wait_for_timeout(300)
    r["表の状態の保持"] = {
        "代入し直す前の sort": before,
        "代入し直した後の sort": after,
        "state で絞り込み state=[対応中] を指定した後の行": page.evaluate(VISIBLE_KEYS),
    }
    page.evaluate("() => { const t = document.querySelector('#tbl'); t.state = {...t.state, filters: {}}; }")
    page.wait_for_timeout(300)

    # タグと条件のチップ: 配列の値をチップで描き、どれかを含む・全てを含むで絞れるか
    page.evaluate("() => { const t = document.querySelector('#tbl'); t.state = {...t.state, filters: {tags: {values: ['kind:a', 'topic:x'], match: 'any'}}}; }")
    page.wait_for_timeout(300)
    any_rows = page.evaluate(VISIBLE_KEYS)
    page.evaluate("() => { const t = document.querySelector('#tbl'); t.state = {...t.state, filters: {tags: {values: ['kind:a', 'topic:x'], match: 'all'}}}; }")
    page.wait_for_timeout(300)
    all_rows = page.evaluate(VISIBLE_KEYS)
    r["タグと条件のチップ"] = {
        "T-1 のタグのセル": page.evaluate("() => document.querySelector('#tbl tr[data-key=\"T-1\"] td:last-child').innerHTML"),
        "kind:a か topic:x を含む行": any_rows,
        "kind:a と topic:x を全て含む行": all_rows,
        "通知": page.evaluate("() => document.querySelector('#tbl .mdmark-notice')?.textContent.trim() || null"),
    }
    page.evaluate("() => { const t = document.querySelector('#tbl'); t.state = {...t.state, filters: {}}; }")
    page.wait_for_timeout(300)

    # 行の見た目: rows[].className が tr に付くか
    r["行の見た目"] = {
        "行の class": page.evaluate("() => Object.fromEntries([...document.querySelectorAll('#tbl tbody tr[data-key]')].map(t => [t.dataset.key, t.className]))"),
        "T-3 のセルの取り消し線": page.evaluate("() => getComputedStyle(document.querySelector('#tbl tr[data-key=T-3] td')).textDecorationLine"),
    }

    # 表の独自の列: 星の押下が行の押下と分かれて届くか
    events(page)
    page.click("#tbl tr[data-key='T-2'] button.poc-star")
    star_app = page.evaluate("() => (window.__events || []).filter(e => e.name === 'star').length")
    r["表の独自の列"] = {"星の押下で要素が送信したイベント": types(events(page)), "星の押下で星の受け取りが呼ばれた回数": star_app}

    # 表の行の操作: 押下・↑・Enter・focusRow
    events(page)
    page.click("#tbl tr[data-key='T-2'] td >> nth=2")
    click_ev = [e for e in events(page) if e["type"] == "mdmark-row-click"]
    order = page.evaluate(VISIBLE_KEYS)
    focus_after_click = page.evaluate("() => document.activeElement?.closest('tr')?.dataset.key || document.activeElement?.tagName")
    page.keyboard.press("ArrowUp")
    focus_after_up = page.evaluate("() => document.activeElement?.closest('tr')?.dataset.key || document.activeElement?.tagName")
    page.keyboard.press("Enter")
    key_ev = [e for e in events(page) if e["type"] == "mdmark-row-click"]
    page.evaluate("() => document.querySelector('#tbl').focusRow('T-1')")
    r["表の行の操作"] = {
        "行の並び": order,
        "押下の後のフォーカス": focus_after_click,
        "↑ の後のフォーカス": focus_after_up,
        "行の押下": click_ev,
        "↑ の後の Enter": key_ev,
        "focusRow('T-1') の後のフォーカス": page.evaluate("() => document.activeElement?.dataset?.key || document.activeElement?.closest('tr')?.dataset.key || null"),
    }

    # ボード: カードの中身の差し替え・選択中の表示・項目の押下
    events(page)
    page.click("#board .mdmark-view-card[data-key='T-2']")
    board_click = [e for e in events(page) if e["type"] == "mdmark-item-click"]
    page.evaluate("() => { document.querySelector('#board').selected = 'T-2'; }")
    page.wait_for_timeout(300)
    r["ボード"] = {
        "カードの押下": board_click,
        "差し替えたカードの中身": page.evaluate("() => document.querySelector('#board .mdmark-view-card[data-key=\"T-1\"] .poc-card')?.textContent"),
        "selected='T-2' の後の aria-current": page.evaluate("() => [...document.querySelectorAll('#board .mdmark-view-card[aria-current=\"true\"]')].map(c => c.dataset.key)"),
    }

    # 図の拡大: ホイール・Raw・差分・描かない種類
    def scale():
        return page.evaluate("() => { const g = document.querySelector('#map [style*=transform]'); return g ? g.style.transform : null; }")
    box = page.query_selector("#map figure").bounding_box()
    s0 = scale()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.wheel(0, -400)
    page.wait_for_timeout(500)
    s1 = scale()
    page.evaluate("() => [...document.querySelectorAll('#map button')].find(b => (b.getAttribute('aria-label') || b.textContent).trim().startsWith('Raw')).click()")
    page.wait_for_timeout(300)
    raw = page.evaluate("() => { const b = [...document.querySelectorAll('#map button')].find(b => (b.getAttribute('aria-label') || b.textContent).trim().startsWith('Raw')); const pre = document.querySelector('#map pre, #map code'); return {pressed: b.getAttribute('aria-pressed'), text: pre ? pre.textContent.slice(0, 80) : null}; }")
    page.evaluate("() => [...document.querySelectorAll('#map button')].find(b => (b.getAttribute('aria-label') || b.textContent).trim().startsWith('Raw')).click()")
    r["図の拡大"] = {
        "ホイールの前の変換": s0,
        "ホイールの後の変換": s1,
        "Raw を押した後": raw,
        "差分の凡例": page.evaluate("() => [...document.querySelectorAll('#map .mdmark-diagram-legend li, #map [class*=legend] li')].map(l => l.textContent.trim())"),
        "pie（unsupported: mermaid）": page.evaluate("() => ({svg: !!document.querySelector('#pie svg'), notice: document.querySelector('#pie .mdmark-notice')?.textContent.trim() || null, title: document.querySelector('#pie .mdmark-diagram-title')?.textContent})"),
    }

    # 選んだ箇所へのコメント: 選んだ文字・前後の文字・本文が保存のイベントで届くか
    events(page)
    page.locator("#body").scroll_into_view_if_needed()
    bx = page.locator("#body").bounding_box()
    page.mouse.move(bx["x"] + 2, bx["y"] + bx["height"] / 2)
    page.mouse.down()
    page.mouse.move(bx["x"] + 120, bx["y"] + bx["height"] / 2, steps=5)
    page.mouse.up()
    page.wait_for_timeout(500)
    opener = page.locator("#cmt button.mdmark-comment-add")
    has_opener = opener.count() > 0
    saved = None
    if has_opener:
        opener.first.click()
        page.locator("textarea").first.fill("PoC のコメント")
        page.locator(".mdmark-comment-form button[type=submit]").first.click()
        page.wait_for_timeout(500)
        saved = [e for e in events(page) if e["type"] == "mdmark-comment-save"]
    r["選んだ箇所へのコメント"] = {"選んだ後のボタン": opener.first.text_content() if has_opener else None, "保存で届いたイベント": saved}
    # レビュー中のコメントの一覧: 文書ごとのまとまり・選択・操作・箇所への移動・削除がイベントで届くか
    events(page)
    page.locator("#clist").scroll_into_view_if_needed()
    groups = page.evaluate("() => [...document.querySelectorAll('#clist h3, #clist [class*=group-head], #clist [class*=doc-title]')].map(e => e.textContent.trim())")
    boxes = page.locator("#clist input[type=checkbox]")
    if boxes.count() > 1:
        boxes.nth(1).check()
    sel_ev = [e for e in events(page) if e["type"] == "mdmark-comments-select" or "select" in e["type"]]
    act = page.locator("#clist button:has-text('まとめて送信')")
    if act.count():
        act.first.click()
    act_ev = [e for e in events(page) if "action" in e["type"]]
    r["レビュー中のコメントの一覧"] = {
        "文書のまとまり": groups,
        "ボタン": page.evaluate("() => [...document.querySelectorAll('#clist button')].map(b => b.getAttribute('aria-label') || b.textContent.trim())"),
        "選択で届いたイベント": sel_ev,
        "操作で届いたイベント": act_ev,
    }
    return r


def narrow(p):
    b = p.chromium.launch()
    page = b.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    page.add_init_script(LOG_EVENTS)
    page.goto(URL)
    ready(page)
    out = page.evaluate("""() => ({
      ページの横スクロール: document.documentElement.scrollWidth > document.documentElement.clientWidth,
      はみ出した要素: [...document.querySelectorAll('#tbl,#board,#map,#pie,#cmt')].filter(e => e.getBoundingClientRect().right > innerWidth + 1).map(e => e.id),
      表の横スクロールの枠: !!document.querySelector('#tbl .mdmark-table-scroll'),
    })""")
    b.close()
    return out


with sync_playwright() as p:
    b = p.chromium.launch()
    page = b.new_page(viewport={"width": 1280, "height": 900})
    page.set_default_timeout(5000)
    page.add_init_script(LOG_EVENTS)
    external = []
    page.on("request", lambda q: external.append(q.url) if "localhost" not in q.url else None)
    page.goto(URL)
    ready(page)
    result = run(page)
    result["配る書き出し（外部への要求）"] = sorted({u.split("/dist/")[0] for u in external})
    b.close()
    result["狭い幅（390x844）"] = narrow(p)
    print(json.dumps(result, ensure_ascii=False, indent=1))
