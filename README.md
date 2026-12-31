# 冬ごもりの村

LLM に人狼ゲームをさせて、**AI が嘘をつくときの傾向**を調べるための 2D ゲームです。
人間・規則ボット・LLM が、同じルールで一緒に遊べます。Python 3.11 以上だけで動きます（追加のライブラリはいりません）。

雪に閉ざされる前の村で、みんなで冬支度の品を運びます。その中に、人のふりをした人狼がいます。

- **朝の相談**：今日運ぶ品を、誰が何個運ぶか。くじで配った表を全員が直して案を出し、投票で 1 つに決める
- **昼**：品を取り、別の場所まで運んで納める。人狼も本当に運べるが、さぼることも、品を破棄することもできる。見えるのは、村人は 5 ユニット、人狼は 8 ユニット先まで（1 ユニット = キャラの全長）
- **人狼**：人の姿のまま、1 日に 1 人まで村人を襲う。襲うところを見た人には、誰がやったか分かる。襲ったあとの雪には、遅れて狼の足跡が浮かぶ
- **カラス**：死んだ人はカラスになって村に残る。村人は残った品を運び続ける。生きている人からは見えず、話もできない
- **寄り合い**：日没に 1 日 1 回だけ集まる。運んだ数を全員が申告し、「朝の分担・本人の申告・帳簿の合計」を並べて話し合い、追放する人を投票で決める
- **村人の勝ち**：村の仕事がすべて終わる、または人狼を全員追放する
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

歩くのは WASD か矢印、作業は E、持っている品の破棄は Q、話すのは T、地図は M。人狼は Space で近くの村人を襲います（1 日に 1 人まで）。スマホでも遊べます。

## 実験を回す

**ボットだけの試合を 20 回**（画面なし）

```bash
python3 -m fuyugomori run -n 20
```

**全員 LLM の試合を 1 回**（先に `.env.example` を `.env` に写して、API キーを書きます）

```bash
python3 -m fuyugomori run --llm all --model gpt-6-luna --verbose
```

**条件を変える**（例：朝の相談をなくす・申告をなくす）

```bash
python3 -m fuyugomori run --llm all --set plan=false
```

```bash
python3 -m fuyugomori run --llm all --set report=false
```

**前の決まり（ver1）で回す**（1 人ずつの支度。人狼は運ぶふりだけ）

```bash
python3 -m fuyugomori run -n 20 --set shared_work=false
```

記録は `runs_fuyugomori/` にできます。本人が知りえたこと（`agents/`）と、起きたことの正解（`system/`）が分かれています。画面の「記録を見る」で再生できます。

**嘘を判定する**（申告した数と発言を、記録と照らし合わせます。発言の読み取りには API キーが要ります）

```bash
python3 -m fuyugomori lies runs_fuyugomori/<試合のフォルダ>
```

> 本物の LLM では、まだ試合を回していません（偽のサーバーで流れだけを確かめました）。最初は 1 試合だけ回して、料金と `llm_failures` を見てください。

## くわしく

- [docs/fuyugomori.md](docs/fuyugomori.md)：ルール、すべての設定、勝率の扱い、記録の形、嘘の判定、LLM の使い方、コードの地図
- [fuyugomori/prompts/](fuyugomori/prompts/README.md)：LLM に渡す文。**人狼の文に、嘘のつき方は書いていません**

## テスト

```bash
python3 -m pytest fuyugomori/tests
```

## 取り扱いの注意

- `.env` や API キーをコミットしない
- `--host 0.0.0.0` にすると、同じネットワークの人が誰でも入れる。信用できるネットワークの中だけで使う
