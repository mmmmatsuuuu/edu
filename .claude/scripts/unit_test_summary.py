"""単元テスト（集計済みCSV）を読み、評価まとめ用の集計を Markdown で出力する。

使い方:
    python3 -I .claude/scripts/unit_test_summary.py <単元テストCSV>

入力CSV（Google Forms の集計を整形したもの。個人データは含めない）:
    1行目  No.,1,2,...
    問題文 [知]/[思] 付きの問題文。並べ替え・分類は「問題文 [項目]」で1項目1列
    観点   [知] / [思]
    正解
    正答率 0〜1
    （空行）
    観点,満点,平均,中央値,最高,最低  の表（知識・技能／思考・判断・表現／主体性／合計）
"""

import csv
import re
import statistics as st
import sys
from fractions import Fraction

NEG = re.compile(r"含まれない|不適切|適切でない|誤っている|正しくない|当てはまらない")
SUB = re.compile(r"^(.*?)\s*\[([^\[\]]+)\]\s*$", re.S)


def clean(text):
    return re.sub(r"\s+", " ", text.replace("*", "")).strip()


def guess_n(p, lo=5, hi=400):
    """正答率から回答者数を推定（分母が lo〜hi で最も小さく割り切れるもの）。"""
    if p in (0, 1):
        return None
    f = Fraction(p).limit_denominator(hi)
    if abs(float(f) - p) > 1e-6:
        return None
    n = f.denominator
    while n < lo:
        n *= 2
    # 実際の受験者数に近い倍数を返すため、全設問の最大分母と合わせて後で補正する
    return n


def load(path):
    rows = list(csv.reader(open(path, encoding="utf-8-sig")))
    head = {}
    for r in rows:
        if r and r[0] and r[0] not in head:  # 「観点」は得点表の見出しにも出るため最初の行を使う
            head[r[0]] = r
    texts, views, answers, rates = (head[k][1:] for k in ("問題文", "観点", "正解", "正答率"))
    items = []
    for i, (t, v, a, p) in enumerate(zip(texts, views, answers, rates), 1):
        if not t.strip() or not p.strip():
            continue
        items.append(dict(no=i, text=clean(t), view=v.strip(), answer=clean(a), rate=float(p)))
    summary = {}
    start = next(i for i, r in enumerate(rows) if r and r[0] == "観点" and len(r) > 1 and r[1] == "満点")
    for r in rows[start + 1:]:
        if r and r[0].strip():
            summary[r[0].strip()] = [float(x) for x in r[1:6]]
    return items, summary


def group(items):
    """並べ替え・分類の小問（同じ問題文＋[項目]）を1問にまとめる。"""
    groups = []
    for it in items:
        m = SUB.match(it["text"])
        stem = m.group(1) if m else it["text"]
        if m and groups and groups[-1]["stem"] == stem:
            groups[-1]["items"].append(it)
        else:
            groups.append(dict(stem=stem, items=[it], sub=bool(m)))
    for g in groups:
        rs = [x["rate"] for x in g["items"]]
        g.update(rate=st.mean(rs), lo=min(rs), hi=max(rs), view=g["items"][0]["view"],
                 nos=[x["no"] for x in g["items"]])
    return groups


def pct(x):
    return f"{x * 100:.0f}%"


def label(g, width=48):
    s = re.sub(r"^\[(知|思)\]\s*", "", g["stem"])
    s = re.sub(r"（正しい順番を選択してください）", "", s).strip()
    return s if len(s) <= width else s[:width] + "…"


def main(path):
    items, summary = load(path)
    groups = group(items)
    out = []
    w = out.append

    # 受験者数の推定
    ns = [n for n in (guess_n(x["rate"]) for x in items) if n]
    nmax = max(ns) if ns else None
    w("## 得点の概要\n")
    w(f"- 推定受験者数: 約{nmax}名（設問ごとの回答数は分母から推定。未回答があると設問により前後する）\n" if nmax else "- 受験者数: 推定不可\n")
    w("| 観点 | 満点 | 平均 | 得点率 | 中央値 | 最高 | 最低 | 平均−中央値 |")
    w("|---|---|---|---|---|---|---|---|")
    for k, (full, mean, med, mx, mn) in summary.items():
        if full == 0:
            w(f"| {k} | 0 | − | − | − | − | − | （テストでは評価せず） |")
            continue
        w(f"| {k} | {full:g} | {mean:.1f} | {mean / full * 100:.0f}% | {med:g} | {mx:g} | {mn:g}（{mn / full * 100:.0f}%） | {mean - med:+.1f} |")
    w("")

    over = [x for x in items if x["rate"] > 1]
    if over:
        w(f"> **注意**：正答率が100%を超える設問が{len(over)}問ある（No.{', '.join(str(x['no']) for x in over)}）。"
          "正答率の分母が実際の受験者数より少ない可能性がある。設問別の正答率は高めに出ているものとして読み、"
          "到達度は得点の概要（平均・中央値）を主な根拠にする。\n")

    # 満点と設問数の整合
    w("## 満点と設問数の照合\n")
    for v, name in (("[知]", "知識・技能"), ("[思]", "思考・判断・表現")):
        cnt = sum(1 for x in items if x["view"] == v)
        full = summary.get(name, [0])[0]
        avg_items = sum(x["rate"] for x in items if x["view"] == v)
        mean = summary.get(name, [0, 0])[1]
        note = "一致" if cnt == full else f"**不一致（差 {full - cnt:+g}）**：CSVにない設問または配点の違いがある可能性"
        w(f"- {name}: CSVの設問（小問）数 {cnt} / 満点 {full:g} → {note}。設問正答率の合計 {avg_items:.1f} 点 / 平均 {mean:.1f} 点")
    w("")

    # 観点別の設問正答率
    w("## 観点別の設問正答率（小問単位）\n")
    for v in ("[知]", "[思]"):
        rs = [x["rate"] for x in items if x["view"] == v]
        if rs:
            w(f"- {v}: 平均 {pct(st.mean(rs))}（{len(rs)}小問、最低 {pct(min(rs))}・最高 {pct(max(rs))}）")
    w("")

    # 設問一覧
    w("## 設問一覧（並べ替え・分類は1問にまとめ、小問の範囲を併記）\n")
    w("| No. | 観点 | 正答率 | 設問 |")
    w("|---|---|---|---|")
    for g in groups:
        no = f"{g['nos'][0]}" if len(g["nos"]) == 1 else f"{g['nos'][0]}–{g['nos'][-1]}"
        r = pct(g["rate"]) if len(g["items"]) == 1 else f"{pct(g['rate'])}（{pct(g['lo'])}〜{pct(g['hi'])}）"
        w(f"| {no} | {g['view']} | {r} | {label(g)} |")
    w("")

    # 低い設問・高い設問
    low = sorted(groups, key=lambda g: g["rate"])[:8]
    w("## 正答率の低い設問（下位8）\n")
    for g in low:
        w(f"- No.{g['nos'][0]} {g['view']} {pct(g['rate'])}：{label(g, 70)}（正解：{g['items'][0]['answer'][:40]}）")
    w("")
    ceil = [g for g in groups if g["rate"] >= 0.95]
    w(f"## 95%以上の設問（識別力が低い候補）: {len(ceil)}問\n")
    for g in ceil:
        w(f"- No.{g['nos'][0]} {pct(g['rate'])}：{label(g, 60)}")
    w("")

    # 否定形
    neg = [g for g in groups if NEG.search(g["stem"])]
    if neg:
        others = [g["rate"] for g in groups if g not in neg]
        w(f"## 否定形の設問: {len(neg)}問 平均 {pct(st.mean(g['rate'] for g in neg))}（その他 {pct(st.mean(others))}）\n")
        for g in neg:
            w(f"- No.{g['nos'][0]} {pct(g['rate'])}：{label(g, 60)}")
        w("")

    # 形式別
    seq = [g for g in groups if g["sub"]]
    if seq:
        w(f"## 並べ替え・分類: {len(seq)}問 平均 {pct(st.mean(g['rate'] for g in seq))}（単独設問 {pct(st.mean(g['rate'] for g in groups if not g['sub']))}）\n")

    print("\n".join(out))


if __name__ == "__main__":
    main(sys.argv[1])
