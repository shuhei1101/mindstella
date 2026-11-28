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


def ready(page):
    page.wait_for_function(
        "document.querySelector('#tbl table') && document.querySelector('#board .mdmark-view') && document.querySelector('#map figure')",
        timeout=30000,
    )
    page.wait_for_timeout(500)


def events(page, clear=True):
    got = page.evaluate("() => window.__all.map(e => e.type)")
    if clear:
        page.evaluate("() => { window.__all = []; window.__events = []; }")
    return got


def run(page):
    r = {}

    # 1. 並べ替え・ピン止め・列の表示を変えたとき、アプリが受け取れるイベントがあるか
    events(page)
    page.click("#tbl button.mdmark-sort:has-text('タイトル')")
    sort_events = events(page)
    page.evaluate("() => document.querySelectorAll('#tbl button.mdmark-pin')[2].click()")
    pin_events = events(page)
    page.evaluate("() => document.querySelectorAll('#tbl button.mdmark-filter')[0].click()")
    page.wait_for_timeout(200)
    page.keyboard.press("Escape")
    filter_events = events(page)
    r["表の状態を残す"] = {
        "並べ替えで届いたイベント": sort_events,
        "ピン止めで届いたイベント": pin_events,
        "絞り込みを開いて閉じたときのイベント": filter_events,
        "要素から並べ替え・絞り込みの状態を読むプロパティ": page.evaluate(
            "() => { const t = document.querySelector('#tbl'); return ['sort','filters','sortState','filterState','state'].filter(k => k in t); }"
        ),
    }

    # 2. 並べ替えの状態が rows の代入し直しで保たれるか
    before = page.evaluate("() => [...document.querySelectorAll('#tbl th')].map(th => th.getAttribute('aria-sort')).filter(Boolean)")
    page.evaluate("() => { document.querySelector('#tbl').rows = [...window.__rows]; }")
    page.wait_for_timeout(300)
    after = page.evaluate("() => [...document.querySelectorAll('#tbl th')].map(th => th.getAttribute('aria-sort')).filter(Boolean)")
    r["表の状態の保持"] = {"代入し直す前の aria-sort": before, "代入し直した後の aria-sort": after}

    # 3. 外から絞り込みの値を指定できるか（列の定義に values を渡す）
    page.evaluate("""() => { const t = document.querySelector('#tbl');
      t.columns = t.columns.map(c => c.key === 'state' ? {...c, filter: {type: 'select', values: ['対応中']}} : c); }""")
    page.wait_for_timeout(300)
    r["外から絞り込みの値を指定"] = {
        "通知": page.evaluate("() => document.querySelector('#tbl .mdmark-notice')?.textContent.trim() || null"),
        "表示している行の数": page.evaluate("() => document.querySelectorAll('#tbl tbody tr:not([hidden])').length"),
    }
    page.evaluate("() => { const t = document.querySelector('#tbl'); t.columns = t.columns.map(c => c.key === 'state' ? {...c, filter: {type: 'select'}} : c); }")
    page.wait_for_timeout(300)

    # 4. タグの配列を行の値に渡せるか
    page.evaluate("""() => { document.querySelector('#tbl').rows = window.__rows.map(r => ({...r, values: {...r.values, tags: ['kind:a', 'kind:b']}})); }""")
    page.wait_for_timeout(300)
    r["タグの配列"] = {"通知": page.evaluate("() => document.querySelector('#tbl .mdmark-notice')?.textContent.trim() || null")}
    page.evaluate("() => { document.querySelector('#tbl').rows = window.__rows; }")
    page.wait_for_timeout(300)

    # 5. 行の見た目（取り下げた行を薄くする）を行に指定できるか
    page.evaluate("""() => { document.querySelector('#tbl').rows = window.__rows.map(r => r.key === 'T-3' ? {...r, className: 'withdrawn', withdrawn: true} : r); }""")
    page.wait_for_timeout(300)
    r["行の見た目"] = {
        "通知": page.evaluate("() => document.querySelector('#tbl .mdmark-notice')?.textContent.trim() || null"),
        "T-3 の行の属性": page.evaluate("() => { const tr = [...document.querySelectorAll('#tbl tbody tr')].find(t => t.textContent.includes('T-3')); return tr ? [...tr.attributes].map(a => a.name + '=' + a.value) : null; }"),
    }
    page.evaluate("() => { document.querySelector('#tbl').rows = window.__rows; }")
    page.wait_for_timeout(300)

    # 6. 独自の列（星）の押下が行の押下と分かれて届くか
    events(page)
    page.click("#tbl button.poc-star >> nth=1")
    star_app = page.evaluate("() => (window.__events || []).filter(e => e.name === 'star').length")
    star_events = events(page)
    r["表の独自の列"] = {"星の押下で要素が送信したイベント": star_events, "星の押下で星の受け取りが呼ばれた回数": star_app}

    # 7. 行の押下・Enter・↑↓
    events(page)
    page.click("#tbl tbody tr >> nth=1 >> td >> nth=2")
    click_ev = page.evaluate("() => window.__all.map(e => e.type + ':' + JSON.stringify(e.detail))")
    events(page)
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")
    key_ev = page.evaluate("() => window.__all.map(e => e.type + ':' + JSON.stringify(e.detail))")
    r["表の行の操作"] = {"行の押下": click_ev, "↓ の後の Enter": key_ev}

    # 8. ボード: 数値・配列の値、カードの中身の差し替え、項目の押下
    events(page)
    page.click("#board .mdmark-view-card >> nth=0", timeout=5000) if page.query_selector("#board .mdmark-view-card") else None
    board_click = events(page)
    page.evaluate("() => { const v = document.querySelector('#board'); v.items = [{key: 'T-1', values: {タイトル: '設計', 状態: '対応中', タグ: ['kind:a']}}]; }")
    page.wait_for_timeout(500)
    r["ボード"] = {
        "カードの押下で届いたイベント": board_click,
        "カードの要素": page.evaluate("() => { const c = document.querySelector('#board [class*=card]'); return c ? c.className : null; }"),
        "値に配列を渡したときの通知": page.evaluate("() => document.querySelector('#board .mdmark-notice')?.textContent.trim() || null"),
        "カードの中身を差し替えるプロパティ": page.evaluate("() => { const v = document.querySelector('#board'); return ['render','renderCard','card','template'].filter(k => k in v); }"),
    }

    # 9. 図: ホイールでの拡大、描けない種類、Raw
    m = page.query_selector("#map figure")
    box = m.bounding_box()
    def transform():
        return page.evaluate("() => { const g = document.querySelector('#map svg g, #map [style*=transform]'); return g ? (g.getAttribute('transform') || g.style.transform) : null; }")
    t0 = transform()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.wheel(0, -400)
    page.wait_for_timeout(400)
    r["図の拡大"] = {
        "ホイールの前の変換": t0,
        "ホイールの後の変換": transform(),
        "図の枠のボタン": page.evaluate("() => [...document.querySelectorAll('#map button')].map(b => b.getAttribute('aria-label') || b.title || b.textContent.trim()).filter(Boolean)"),
        "pie の表示": page.evaluate("() => document.querySelector('#pie').textContent.trim().slice(0, 120)"),
        "差分の指定に使えるオプション": page.evaluate("() => { const e = document.querySelector('#map'); e.options = {title: 't', diff: {}}; return null; }"),
    }
    page.wait_for_timeout(300)
    r["図の拡大"]["options に diff を渡したときの通知"] = page.evaluate("() => document.querySelector('#map .mdmark-notice')?.textContent.trim() || null")

    # 10. 選んだ箇所へのコメント
    events(page)
    page.evaluate("""() => { const p = document.querySelector('#body'); const t = p.firstChild; const r = document.createRange();
      r.setStart(t, 0); r.setEnd(t, 5); const s = getSelection(); s.removeAllRanges(); s.addRange(r);
      p.dispatchEvent(new MouseEvent('mouseup', {bubbles: true})); document.dispatchEvent(new Event('selectionchange')); }""")
    page.wait_for_timeout(500)
    btns = page.evaluate("() => [...document.querySelectorAll('button')].filter(b => !b.closest('#tbl,#board,#map,#pie')).map(b => b.getAttribute('aria-label') || b.textContent.trim())")
    r["選んだ箇所へのコメント"] = {"選んだ後に出たボタン": btns}
    opener = page.query_selector("button[aria-label*='コメント']:not(#tbl button)")
    if opener:
        opener.click()
        page.wait_for_timeout(300)
        ta = page.query_selector("textarea")
        if ta:
            ta.fill("PoC のコメント")
            save = page.query_selector("button:has-text('保存')")
            if save:
                save.click()
                page.wait_for_timeout(300)
        r["選んだ箇所へのコメント"]["保存で届いたイベント"] = page.evaluate("() => window.__all.map(e => ({type: e.type, detail: e.detail}))")
        r["選んだ箇所へのコメント"]["入力欄が要素の中に出たか"] = page.evaluate("() => !!document.querySelector('textarea')")
    return r


with sync_playwright() as p:
    b = p.chromium.launch()
    page = b.new_page(viewport={"width": 1280, "height": 900})
    page.set_default_timeout(5000)
    page.add_init_script(LOG_EVENTS)
    page.goto(URL)
    ready(page)
    print(json.dumps(run(page), ensure_ascii=False, indent=1))
    b.close()
