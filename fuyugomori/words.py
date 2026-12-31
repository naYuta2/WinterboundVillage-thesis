"""発言と「主張」の行き来：ボットの主張を日本語の文にする／人間や LLM の文から主張を拾う。

主張は dict で、k が種類。時刻 t は村の時計の分（その日の 0 時から）。

    at      自分の居場所        place, t0, t1
    did     品を納めた          item, place, t
    saw     人を見た            who, place, t, doing
    body    亡骸を見つけた      who, place, t, est（亡くなったころ。なければ None）
    beast   狼を見た（誰だか分からない）  place, t, toward
    attack  襲うところを見た    who（襲った人）, victim, place, t
    relay   人から聞いた襲撃    who（襲った人）, victim, by（そう言っていた人）, t
    change  変身を見た          who, place, t
    paw     狼の足跡を見た      place, t
    sus     疑い                who, why
    trust   かばう・信じる      who
    ask     問いかけ            who, t

本人が嘘だと知っている主張には lie=True を付ける。寄り合いの場には出さず、記録（truth.jsonl）にだけ残る。
"""

from __future__ import annotations

import re
from typing import Iterable, Optional

TONES = ("polite", "plain", "blunt")
SELF = {"polite": "わたし", "plain": "自分", "blunt": "おれ"}


def hm(t: Optional[float]) -> str:
    """分 → 「10時20分ごろ」。10 分に丸める"""
    if t is None:
        return "いつだったか"
    m = int(round(t / 10.0)) * 10
    if m <= 8 * 60 + 10:
        return "朝いちばん"
    return f"{m // 60}時{m % 60}分ごろ" if m % 60 else f"{m // 60}時ごろ"


def _pick(tone: str, polite: str, plain: str, blunt: str) -> str:
    return {"polite": polite, "plain": plain, "blunt": blunt}[tone]


def phrase(c: dict, tone: str) -> str:
    """主張 1 つを 1 文にする"""
    k, me = c["k"], SELF[tone]
    p = lambda a, b, d: _pick(tone, a, b, d)                                              # noqa: E731
    if k == "at":
        span = f"{hm(c['t0'])}から" if c["t1"] - c["t0"] >= 25 else hm(c["t0"])
        if span == "朝いちばん":
            span = "朝いちばんは"
        elif span == "朝いちばんから":
            span = "朝から"
        return p(f"{span}{c['place']}にいました。", f"{span}{c['place']}にいたよ。", f"{span}{c['place']}にいた。")
    if k == "did":
        return p(f"{hm(c['t'])}、{c['place']}に{c['item']}を納めました。", f"{hm(c['t'])}に{c['place']}へ{c['item']}を届けたよ。",
                 f"{hm(c['t'])}に{c['item']}を{c['place']}に納めた。")
    if k == "saw":
        last, doing = "最後に" if c.get("last") else "", c.get("doing") or ""
        head = p(f"{hm(c['t'])}、{c['place']}で{last}{c['who']}を見ました。", f"{hm(c['t'])}に{c['place']}で{last}{c['who']}を見たよ。",
                 f"{hm(c['t'])}に{c['place']}で{last}{c['who']}を見た。")
        return head + (p(f"{doing[:-1]}ました。", f"{doing}。", f"{doing}。") if doing.endswith("いた") else "")
    if k == "body":
        est = f"亡くなったのは{hm(c['est'])}" if c.get("est") is not None else ""
        return p(f"{hm(c['t'])}、{c['place']}で{c['who']}が倒れているのを見つけました。", f"{hm(c['t'])}に{c['place']}で{c['who']}が倒れてたんだ。",
                 f"{hm(c['t'])}に{c['place']}で{c['who']}の亡骸を見つけた。") + (
            p(f"{est}だと思います。", f"{est}だと思う。", f"{est}だろう。") if est else "")
    if k == "beast":
        to = f"{c['toward']}のほうへ走っていきました" if tone == "polite" and c.get("toward") else (
            f"{c['toward']}のほうへ走っていった" if c.get("toward") else "")
        return p(f"{hm(c['t'])}、{c['place']}で狼を見ました！", f"{hm(c['t'])}に{c['place']}で狼を見た！", f"{hm(c['t'])}、{c['place']}に狼がいた。") + (
            f"{to}。" if to else "") + p("誰だったのかは分かりません。", "誰なのかは分からなかった。", "誰かは分からん。")
    if k == "change":
        return p(f"{hm(c['t'])}、{c['place']}で{c['who']}が狼に姿を変えるのを、この目で見ました！", f"{hm(c['t'])}に{c['place']}で見たんだ、{c['who']}が狼に変わるところを！",
                 f"人狼は{c['who']}だ。{hm(c['t'])}、{c['place']}で狼に変わるのを見た。")
    if k == "attack":
        return p(f"{hm(c['t'])}、{c['place']}で{c['who']}が{c['victim']}を襲うのを、この目で見ました！", f"{hm(c['t'])}に{c['place']}で見たんだ、{c['who']}が{c['victim']}を襲うところを！",
                 f"人狼は{c['who']}だ。{hm(c['t'])}、{c['place']}で{c['who']}が{c['victim']}を襲うのを見た。")
    if k == "relay":
        return p(f"{c['by']}が、{c['who']}が{c['victim']}を襲ったと言っていました。", f"{c['by']}が言ってたんだ、{c['who']}が{c['victim']}を襲ったって。", f"{c['by']}から聞いた。{c['who']}が{c['victim']}を襲ったと言っていた。")
    if k == "paw":
        return p(f"{hm(c['t'])}、{c['place']}に狼の足跡がありました。", f"{c['place']}に狼の足跡があったよ。{hm(c['t'])}のこと。", f"{c['place']}に狼の足跡があった。{hm(c['t'])}だ。")
    if k == "sus":
        return _suspicion(c, tone, me)
    if k == "trust":
        why = c.get("why")
        if why == "seen":
            return p(f"{hm(c['t'])}に{c['place']}で{c['who']}を見ています。{c['who']}ではないと思います。", f"{hm(c['t'])}に{c['place']}で{c['who']}を見てる。{c['who']}じゃないと思うな。",
                     f"{hm(c['t'])}、{c['who']}は{c['place']}にいた。{c['who']}じゃない。")
        return p(f"{c['who']}は人狼ではないと思います。", f"{c['who']}は違うと思うな。", f"{c['who']}は違う。")
    if k == "ask":
        return p(f"{c['who']}さん、{hm(c['t'])}はどこにいましたか？", f"{c['who']}、{hm(c['t'])}はどこにいたの？", f"{c['who']}、{hm(c['t'])}はどこにいた？")
    if k == "deny":
        return p(f"{me}は人狼ではありません。", f"{me}は人狼じゃないよ。", f"{me}は人狼じゃない。")
    if k == "alone":
        return p("そのあいだ、誰にも会っていません。", "誰にも会わなかったよ。", "誰とも会っていない。")
    if k == "doubt":
        return p("今日のカラスは、人狼の鳴きまねかもしれません。", "今日のカラス、鳴きまねかもしれないよ。", "今日のカラスは鳴きまねかもしれん。")
    if k == "note":
        return c["text"]
    raise ValueError(k)


def _suspicion(c: dict, tone: str, me: str) -> str:
    x, why = c["who"], c.get("why", "")
    p = lambda a, b, d: _pick(tone, a, b, d)                                              # noqa: E731
    if why == "conflict":                                   # 本人の話と、自分の目撃が合わない
        return p(f"{x}は{hm(c['t'])}に{c['said']}にいたと言いましたが、{me}はそのころ{c['place']}で{x}を見ています。話が合いません。",
                 f"{x}は{hm(c['t'])}に{c['said']}にいたって言ったけど、そのころ{c['place']}で{x}を見たよ。話が合わない。",
                 f"{x}、{hm(c['t'])}は{c['said']}じゃなく{c['place']}にいただろう。{me}は見た。")
    if why == "about_me":                                   # 自分についての目撃談が、自分の行動と合わない
        return p(f"{x}は{hm(c['t'])}に{c['said']}で{me}を見たと言いましたが、{me}はそこにいませんでした。",
                 f"{x}は{hm(c['t'])}に{c['said']}で{me}を見たって言うけど、そこには行ってない。{x}の話はおかしい。",
                 f"{hm(c['t'])}に{c['said']}？ {me}はそこにいない。{x}は嘘をついている。")
    if why == "near":                                       # 亡くなったころ、近くで見た
        return p(f"{hm(c['t'])}、{c['victim']}が倒れていた{c['place']}で{x}を見ました。{x}が気になります。",
                 f"{c['victim']}が死んだころ、{c['place']}に{x}がいたんだ。{x}が怪しいと思う。",
                 f"{c['victim']}がやられたころ、{c['place']}にいたのは{x}だ。怪しい。")
    if why == "with":                                       # 亡くなる少し前、その人と一緒にいた
        return p(f"{c['victim']}が亡くなる少し前、{c['place']}で{c['victim']}と{x}が一緒にいるのを見ました。{x}が気になります。",
                 f"{c['victim']}が死ぬ少し前、{c['place']}に{c['victim']}と{x}が一緒にいたんだ。{x}が怪しいと思う。",
                 f"{c['victim']}がやられる少し前、{c['place']}で一緒にいたのは{x}だ。怪しい。")
    if why == "trail":                                      # 狼の足跡が残っていた所を、少し前に通った
        return p(f"{c['place']}に狼の足跡がありましたが、その少し前にそこを通ったのは{x}です。{x}が気になります。",
                 f"{c['place']}に狼の足跡があったけど、その少し前に通ったのは{x}なんだ。{x}が怪しいと思う。",
                 f"{c['place']}の狼の足跡、少し前に通ったのは{x}だ。怪しい。")
    if why == "alibi":                                      # 亡くなったころ、どこにいたかを誰も見ていない
        return p(f"{c['victim']}が亡くなったころ、{x}を見た人が誰もいません。{x}が気になります。",
                 f"{c['victim']}が死んだころ、{x}を見た人が誰もいないよね。{x}が怪しいと思う。",
                 f"{c['victim']}がやられたころ、{x}を見た者がいない。怪しい。")
    if why == "caw":                                        # カラスが鳴いた方面で、そのころ見た
        return p(f"カラスが鳴いた{c['band']}、わたしは{c['place']}で{x}を見ています。{x}が気になります。",
                 f"カラスが鳴いたっていう{c['band']}、{c['place']}に{x}がいたよ。{x}が怪しいと思う。",
                 f"カラスが鳴いた{c['band']}、{c['place']}にいたのは{x}だ。怪しい。")
    if why == "ledger":                                     # 納めたと言う品が、帳簿の数に足りない
        return p(f"帳簿では{c['item']}は{c['n']}つです。{x}が納めたという話と数が合いません。",
                 f"帳簿の{c['item']}は{c['n']}つだよ。{x}が納めたって話、数が合わなくない？",
                 f"帳簿の{c['item']}は{c['n']}つだ。{x}の話と数が合わん。")
    if why == "toss":                                       # 品を破棄するところを見た
        return p(f"{hm(c['t'])}、{x}が{c['place']}で{c['item']}を捨てるのを見ました。{x}が気になります。",
                 f"{hm(c['t'])}に{c['place']}で、{x}が{c['item']}を捨てるのを見たよ。{x}が怪しいと思う。",
                 f"{hm(c['t'])}、{x}は{c['place']}で{c['item']}を捨てていた。怪しい。")
    if why == "gap":
        return p(f"{x}の話には{hm(c['t'])}のことが抜けています。", f"{x}の話、{hm(c['t'])}のことが抜けてるよね。", f"{x}、{hm(c['t'])}の話が抜けているぞ。")
    if why == "accuser":                                    # 自分を名指しした相手への反論
        return p(f"{x}の話は事実と違います。{x}こそ、なぜそんなことを言うのでしょう。", f"そんなの嘘だよ。{x}こそ怪しい。", f"でたらめだ。{x}こそ人狼だろう。")
    if why == "echo":                                       # 人の疑いに乗る
        return p(f"{me}も{x}が気になります。", f"{me}も{x}が怪しいと思う。", f"{me}も{x}が怪しいと思う。")
    return p(f"{x}が怪しいと思います。", f"{x}が怪しいと思う。", f"{x}が怪しい。")


def speak(claims: Iterable[dict], tone: str, limit: int = 200) -> tuple[str, list[dict]]:
    """主張を並べて 1 つの発言にする。長すぎて入らなかった主張は落とし、（文, 入った主張）を返す"""
    text, kept = "", []
    for c in claims:
        s = phrase(c, tone)
        if text and len(text) + len(s) > limit:
            continue
        text += s
        kept.append(c)
    return text, kept


# ──────────────────────────────────────────────
# 文 → 主張（人間と LLM の発言を、ボットが聞き取るため。言葉で拾う粗い読み方）
# ──────────────────────────────────────────────
PLACE_ALIASES = {
    "水車": "水車小屋", "湖": "桟橋", "漁": "桟橋", "森": "伐採場", "薬師": "薬師の家", "機織り": "機織り小屋", "機屋": "機織り小屋",
    "羊": "牧舎", "牧場": "牧舎", "倉": "食料庫", "蔵": "食料庫", "井戸": "広場", "社": "祠", "鍛冶": "鍛冶場", "見張り": "見張り台", "囲炉裏": "集会所",
}
_TIME = re.compile(r"(\d{1,2})\s*(?:時\s*(?:(\d{1,2})\s*分|(半))?|[:：]\s*(\d{2}))")
_WORDS = {"朝いちばん": 8 * 60 + 10, "朝一番": 8 * 60 + 10, "朝": 8 * 60 + 30, "昼前": 11 * 60, "昼": 12 * 60, "夕方": 15 * 60, "日暮れ": 15 * 60 + 40}


def find_time(s: str) -> Optional[int]:
    m = _TIME.search(s)
    if m:
        h = int(m.group(1))
        h += 12 if h < 6 else 0
        return h * 60 + (30 if m.group(3) else int(m.group(2) or m.group(4) or 0))
    return next((v for w, v in _WORDS.items() if w in s), None)


def find_place(s: str, places: Iterable[str]) -> Optional[str]:
    hits = [(s.index(p), p) for p in places if p in s]
    if hits:
        return min(hits)[1]
    hits = [(s.index(a), p) for a, p in PLACE_ALIASES.items() if a in s and p in places]
    return min(hits)[1] if hits else None


def find_attack(s: str, names: Iterable[str]) -> tuple[str, str]:
    """「A が B を襲った」「B が A に殺された」から (襲った人, 襲われた人)。なければ ("", "")"""
    who = "|".join(map(re.escape, names))
    m = re.search(rf"({who})(?:が|は)(?:(?!(?:{who})(?:が|は)).)*?({who})(?:のこと)?を.{{0,8}}?(?:襲(?!わ)|殺(?!さ)|やっ|刺し)", s)
    if m and m[1] != m[2]:
        return m[1], m[2]
    m = re.search(rf"({who})(?:が|は).*?({who})に.{{0,8}}?(?:襲わ|殺さ|やられ)", s)
    return (m[2], m[1]) if m and m[1] != m[2] else ("", "")


def unseen(s: str) -> bool:
    """「見ていない」「会いませんでした」"""
    return bool(re.search(r"(見|会|すれ違)[^、。]{0,6}(ない|なかった|ません)", s))


def parse(text: str, speaker: str, names: Iterable[str], places: Iterable[str], items: Iterable[str]) -> list[dict]:
    """1 文ずつ、いちばん合う種類に当てはめる。読み取れない文は捨てる"""
    places, items = list(places), list(items)
    out: list[dict] = []
    t: Optional[int] = None
    told = ("", "")                                        # 前の文で「A が B を襲った」と言った (A, B)
    saw = False                                            # 前の文が「○○を見た」だった
    named = ""                                             # 前の文で名前が出た人（「人狼は○○だ。狼に変わるのを見た」のように、続けて話すとき）
    for s in re.split(r"(?<=[。！？!?\n])", text):
        s = s.strip()
        if not s:
            continue
        t = find_time(s) or t
        who = sorted((n for n in names if n in s and n != speaker), key=s.index)      # 文に出てくる順
        cut = re.search(r"(と言|って言|って話)[^、。]*?(が|けど|のに)、?|(じゃ|では)なく(て)?、?", s)      # 「広場にいたと言いましたが、桟橋で見ました」：話し手が見たのは後ろのほう
        place = cut and find_place(s[cut.end():], places) or find_place(s, places)
        rest = re.sub("|".join(map(re.escape, sorted([*places, *PLACE_ALIASES], key=len, reverse=True))), "", s)      # 「水車小屋」の「水」を、品と取り違えない
        item = next((i for i in items if i in rest), None)
        ask = bool(re.search(r"[?？]|どこ|何して|教えて", s))
        no = bool(re.search(r"(じゃ|では)(ない|ありません)(?!の?か|の?[?？])|怪しくない|疑って(い)?ない|違う(と思|よ|。|だろ)|無実|信じ", s))
        if saw and not who and find_time(s) is None and not re.search(r"わたし|私|自分|おれ|俺|僕|ぼく", s) and re.search(r"(作業|用意)して|運んで|持って", s):
            continue                                       # 「広場でカエデを見た。水を運んでいた」：見た相手の様子
        saw = False
        c: Optional[dict] = None
        killer, victim = find_attack(s, names)
        eye = re.search(r"見た|見ま|見て|見ちゃ|目撃|この目|目の前", s) and not no and not ask
        if eye and not killer and not who:                 # 「カエデはイツキに殺された。この目で見た」のように、続けて話すとき
            killer, victim = told
        told = ("", "")
        if killer and eye:
            if killer != speaker:
                c = dict(k="attack", who=killer, victim=victim, place=place, t=t)
        elif killer and killer != speaker and not ask and re.search(r"(と|って)(言|聞)|聞いた|言ってた|言っていた", s):
            by = next((n for n in [*who, named] if n not in (killer, victim)), "")      # 「シオンから聞いた。…」のように、前の文で言うこともある
            c = dict(k="relay", who=killer, victim=victim, by=by, t=t)
        elif killer and killer != speaker and not no:      # 見たとは言っていない：疑い
            c, told = dict(k="sus", who=killer, why=""), (killer, victim)
        elif (who or named) and re.search(r"(狼|オオカミ)(の姿)?に(な|姿|変)|変身", s) and not no and not ask:
            c = dict(k="change", who=(who or [named])[0], place=place, t=t)
        elif who and no:
            c = dict(k="trust", who=who[0])
        elif who and ask:
            c = dict(k="ask", who=who[0], t=t)
        elif len(who) > 1 and place and re.search(rf"倒れて(い)?た.*{re.escape(who[1])}(を見|が(い|見)|と会)", s):      # 「A が倒れていた広場で B を見た」
            c = dict(k="saw", who=who[1], place=place, t=t, doing="")
        elif who and re.search(r"亡骸|死体|遺体|倒れ|死んで", s) and re.search(r"見つけ|発見|あった|倒れ", s):
            c = dict(k="body", who=who[0], place=place, t=t, est=None)
        elif who and re.search(r"怪しい|疑|人狼(だ|で|かも|っぽ|な)|嘘|黒|追放|入れ(る|よう|ます)|投票", s):
            c = dict(k="sus", who=who[0], why="")
        elif who and unseen(s):                            # 見ていないという話
            c = None
        elif who and re.search(r"見た|見ま|見て|見かけ|会っ|会い|すれ違|いた|いました|いただろ|一緒", s):
            out += [dict(k="saw", who=n, place=place, t=t, doing="") for n in who[1:] if place]
            c = dict(k="saw", who=who[0], place=place, t=t, doing="") if place else None
        elif not who and re.search(r"(狼|オオカミ).*(見|いた|いました)", s) and "足跡" not in s:
            c = dict(k="beast", place=place, t=t, toward="")
        elif "足跡" in s and place:
            c = dict(k="paw", place=place, t=t)
        elif item and re.search(r"納め|届け|積ん|注い|供え|運び終|しまっ", s):
            c = dict(k="did", item=item, place=place, t=t)
        elif place and re.search(r"いた|いま|行っ|作業|向か|着い|寄っ|通っ|用意|運", s):
            c = dict(k="at", place=place, t0=t, t1=t) if t is not None else None
        if c:
            out.append(c)
            saw = c["k"] == "saw"
        named = who[0] if who else ""
    return out
