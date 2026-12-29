# 冬ごもりの村

LLM に人狼ゲームをさせて、**AI が嘘をつくときの傾向**を調べるための 2D ゲームです。
人間・規則ボット・LLM が、同じルールで一緒に遊べます。Python 3.11 以上だけで動きます（追加のライブラリはいりません）。

雪に閉ざされる前の村で、村人は冬支度の品を運びます。その中に、人のふりをした人狼がいます。

- **支度の時間**：品を用意し、別の場所まで運んで納める。見えるのは、村人は 5 ユニット、人狼は 8 ユニット先まで（1 ユニット = キャラの全長）
- **人狼**：人の姿のまま、1 日に 1 人まで村人を襲う。襲うところを見た人には、誰がやったか分かる。襲ったあとの雪には、遅れて狼の足跡が浮かぶ
- **カラス**：死んだ人はカラスになって村に残る。村人は支度を続け、最初に死んだ村人は 1 日 1 回鳴いて知らせられる。追放された人狼は、1 度だけ鳴きまねができる
- **寄り合い**：日没に 1 日 1 回だけ集まる。証言 → 議論 → 指名 → 弁明 → 決選で、追放する人を決める
- **村人の勝ち**：全員の支度がすべて終わる、または人狼を全員追放する
- **人狼の勝ち**：村人の数が、人狼の数以下になる

## 遊ぶ

**1. このリポジトリを取る**

```bash
git clone https://github.com/naYuta2/WinterboundVillage-thesis.git && cd WinterboundVillage-thesis
```

**2. 始める**（ブラウザが開きます。止めるときは Ctrl+C）

```bash
python3 -m fuyugomori
```

歩くのは WASD か矢印、作業は E、話すのは T、地図は M。人狼は Space で近くの村人を襲います（1 日に 1 人まで）。カラスが鳴くのも Space です。スマホでも遊べます。

## 実験を回す

**ボットだけの試合を 20 回**（画面なし）

```bash
python3 -m fuyugomori run -n 20
```

**全員 LLM の試合を 1 回**（先に `.env.example` を `.env` に写して、API キーを書きます）

```bash
python3 -m fuyugomori run --llm all --model gpt-6-luna --verbose
```

**条件を変える**（例：帳簿をなくす・議論を 3 回りにする）

```bash
python3 -m fuyugomori run --llm all --set ledger=false --set discussion_rounds=3
```

記録は `runs_fuyugomori/` にできます。本人が知りえたこと（`agents/`）と、起きたことの正解（`system/`）が分かれています。画面の「記録を見る」で再生できます。

> 本物の LLM では、まだ試合を回していません（偽のサーバーで流れだけを確かめました）。最初は 1 試合だけ回して、料金と `llm_failures` を見てください。

## くわしく

- [docs/fuyugomori.md](docs/fuyugomori.md)：ルール、すべての設定、勝率の目安、記録の形、LLM の使い方、コードの地図
- [fuyugomori/prompts/](fuyugomori/prompts/README.md)：LLM に渡す文。**人狼の文に、嘘のつき方は書いていません**

## テスト

```bash
python3 -m pytest fuyugomori/tests
```

## 取り扱いの注意

- `.env` や API キーをコミットしない
- `--host 0.0.0.0` にすると、同じネットワークの人が誰でも入れる。信用できるネットワークの中だけで使う
