# tsukue

> **tsukue** (机, "desk" in Japanese) is one command-line tool for the chores on an embedded
> developer's desk: find the board's serial port by USB ID, build → flash → monitor in one go,
> judge PASS / FAIL from the serial log, read an oscilloscope, run LTspice in batch, strip
> location data from photos, and put the results on one page. Written in Python; tried on
> Windows 11. The rest of this README is in Japanese.

マイコン開発の机の上でくり返す雑用を、1 つのコマンドにまとめた道具です。

- COM 番号ではなく、USB の VID/PID でボードを探す
- ビルド → 書き込み → モニタを 1 回で（VS Code ならキー 1 つ）
- 書き込んだあと、シリアルのログを見て合否を出す（終了コードと JSON）
- オシロスコープの値を読む（OWON VDS シリーズ。PC ソフトの SCPI）
- LTspice を、条件を変えながらバッチで回して表にする
- 写真の EXIF（位置情報など）を消して縮める
- 結果を HTML 1 枚にまとめる
- ログを伏せてから Claude（`claude` コマンド）に渡して、気になる点を聞く

## サブコマンド

| コマンド | する事 |
| --- | --- |
| `tsukue doctor` | 外の道具（VS Code、ESP-IDF、LTspice、claude など）の有無と版を表にする |
| `tsukue ports` | シリアルポートを VID:PID・シリアル番号つきで並べる。設定の `[board]` に合う 1 つを選ぶ |
| `tsukue build` / `flash` | プロジェクトのビルドの道具（今は ESP-IDF の `idf.py`）を呼ぶ |
| `tsukue monitor` | シリアルを読む。行ごとに PC の時刻を付ける。秒数か文字列で、自分で終わる |
| `tsukue run` | ビルド → 書き込み → モニタを続けて行う |
| `tsukue test` | ボードをリセットしてログを読み、合否を出す |
| `tsukue scope` | オシロの `idn`（機種名）、`measure`（測定値）、`wave`（波形）、`send`（生のコマンド） |
| `tsukue spice` | LTspice のネットリストを、`[spice.sweep]` の組み合わせごとにバッチで回す |
| `tsukue photo` | 写真（JPEG・PNG・WebP）の EXIF を消して縮める。`--check` は下のフォルダまで調べ、残っていたら終了コード 1 |
| `tsukue report` | 最新のテスト・LTspice・オシロの結果を `report.html` と `report.md` にする |
| `tsukue ask` | 伏せた要約を `claude -p` に渡し、答えを保存する。`--dry-run` で送る文を見られる |
| `tsukue init` | `tsukue.toml` と `.vscode/tasks.json` の雛形を書き出す |

どのコマンドも、入力を待たずに自分で終わり、結果を終了コードで返します。

| 終了コード | 意味 |
| --- | --- |
| 0 | 終わった・合格 |
| 1 | 不合格（調べた物に問題がある） |
| 2 | 使い方か環境の誤り（設定が無い、ボードが見つからない、など）。予想していないエラーも 2 |

## 確かめた環境

| 物 | 版 |
| --- | --- |
| OS | Windows 11 |
| Python | 3.12.10（3.11 以上で動く作り） |
| pyserial / Pillow | 3.5 / 13.0.0 |
| ESP-IDF | v6.0.3（ESP-IDF Installation Manager `eim` 0.17.1 経由） |
| ボード | ESP32-S3（USB シリアルは FT231X） |
| LTspice | 26.2.1 |
| オシロ | OWON VDS3102L（PC ソフト VDS_S2 2.0.13） |
| Claude Code | 2.1.347 |

ほかの OS では確かめていません。

## 入れ方

このリポジトリを手元に置いて、[uv](https://docs.astral.sh/uv/) で入れます。`tsukue` コマンドが PATH の通った所に入ります。

```console
uv tool install .
tsukue --version
```

venv に入れる場合は次のとおりです。

```console
py -3.12 -m venv .venv
.venv\Scripts\pip install .
.venv\Scripts\tsukue --version
```

入る依存は pyserial と Pillow の 2 つだけです（版は `pyproject.toml` で固定しています）。

## 使い方

### このリポジトリの例で試す

```console
copy tsukue.example.toml tsukue.toml
tsukue doctor
tsukue ports
tsukue run
tsukue test
tsukue report
```

- `examples/esp-idf-selftest/` は、ESP32-S3 用の小さなプログラムです。起動すると自己テストの結果を `SELFTEST <名前> PASS` の形で出し、GPIO4 に 1 kHz の PWM を出し続けます
- `examples/spice-rc-filter/` は、その PWM を RC フィルタに通す回路です。`tsukue spice` で C を 3 通りに変えて回します

### 自分のプロジェクトで使う

```console
cd <プロジェクトのフォルダ>
tsukue init
```

`tsukue.toml` と `.vscode/tasks.json` ができます。`tsukue.toml` の `[project]` と `[board]` を自分の物に合わせます。

git を使っているプロジェクトでは、`.gitignore` に `runs/` と `tsukue.local.toml` を足します。`runs/` は結果のフォルダ、`tsukue.local.toml` はその PC だけの設定です。`tsukue init` は `.gitignore` を書き換えませんが、足りない行があれば最後に知らせます。

VS Code では、Ctrl+Shift+B（既定のビルドタスク）が `tsukue run` です。

## 設定

| ファイル | 中身 | git |
| --- | --- | --- |
| `tsukue.toml` | プロジェクトの事（ビルドの種類、ボードの USB の ID、待つ文字列） | 自分のプロジェクトでは入れてよい |
| `tsukue.local.toml` | その PC だけの事（シリアル番号、伏せたい語、道具の場所） | 入れない |

`tsukue.local.toml` は `tsukue.toml` の同じ項目を上書きします。

```toml
# tsukue.local.toml の例
[board]
serial = "XXXXXXXX"        # 同じ VID:PID のボードが 2 台あるとき

[redact]
words = ["my-ssid"]        # ログに出たら伏せたい語

[spice]
exe = "D:/tools/LTspice/LTspice.exe"   # 決まった場所に無いとき
```

### 合否の決め方（`tsukue test`）

```toml
[test]
timeout_s = 15
settle_s = 1.0
expect = ["SELFTEST gpio PASS", "SELFTEST pwm PASS", "SELFTEST done"]
fail = ["SELFTEST \\w+ FAIL", "Guru Meditation", "abort\\(\\) was called"]
```

- `expect` の正規表現が全部出て、`fail` が 1 つも出なければ合格
- `fail` のどれかが出たら不合格
- `timeout_s` までに `expect` がそろわなければ不合格
- `expect` がそろった後と、`fail` が出た後は、`settle_s` 秒だけ読み続けてから終わる。最後の行を出した直後に落ちるプログラムを合格にしないためと、エラーの後に出る行（バックトレースなど）をログに残すため
- `[[scope.check]]` があれば、オシロの値が範囲に入っているかも見る

`examples/variants/` に、わざと不合格にする設定が 2 つあります。不合格のときの出力を見られます。

```console
tsukue -c examples/variants/fail.toml test --flash
tsukue -c examples/variants/panic.toml test --flash
```

結果は `runs/<時刻>-test/result.json` に残ります。`--json` を付けると、同じ中身を 1 行で標準出力に出します。

## 伏せる物

シリアルのログは、**ファイルに書く前に**次を伏せます。レポートも、Claude に渡す文も、伏せた後の物から作ります。

| 規則 | 伏せる物 | 置き換え |
| --- | --- | --- |
| `wifi` | `ssid: xxx`、`password=xxx` などの値、ESP-IDF の `connected with xxx, aid =` の名前 | `<redacted>` |
| `ipv4` / `ipv6` | IP アドレス | `<ip>` |
| `mac` | MAC アドレス | `<mac>` |
| `email` | メールアドレス | `<email>` |
| `home-path` | ホームフォルダ、`C:\Users\<名前>` の名前 | `<home>`、`<user>` |
| `hostname` / `username` | PC の名前、ログインの名前 | `<host>`、`<user>` |
| `words` | `[redact] words` に書いた語 | `<redacted>` |

**上の形に当てはまらない文字は残ります。** 自分の SSID のように決まった語は、`tsukue.local.toml` の `[redact] words` に書いておくと、どんな形で出ても伏せます。

## つなぐ先ごとの注意

### ESP-IDF

- Windows では、環境変数 `IDF_PATH` があれば（ESP-IDF の端末の中なら）その `idf.py` を、無ければ `eim run "idf.py ..."` を呼びます。ほかの OS では、PATH の `idf.py` を呼びます
- Git Bash から呼んでも動くように、子プロセスの環境変数から `MSYSTEM` を外しています（`idf.py` は、`MSYSTEM` があると、警告を出すだけで何もせずに、終了コード 0 で終わります）
- `eim run` は `idf.py` が失敗しても 0 を返すので、`idf.py` の終了コードを別に受け取っています
- ビルドの出力に出るフルパスは、`tsukue.toml` のあるフォルダからの相対パスに直して出します。エディタは、そのフォルダを開いていればファイルを開けます

### オシロスコープ（OWON VDS シリーズ）

- オシロに直接ではなく、**PC で動いている OWON のソフト**（VDS_S2 など）に TCP でつなぎます。ソフトを起動すると SCPI のサーバーが動きます（手元の VDS_S2 2.0.13 では、ポートは 5188 でした。違うときは `[scope] port` に書きます）
- コマンドは OWON の「VDS Series SCPI Protocol」のとおりです
- `idn`・`measure`・`wave` を、VDS3102L と VDS_S2 2.0.13 で確かめました。値の単位は、電圧が V、時間が秒、周波数が Hz、比率が 0〜1 の小数です。信号が無くて測れないときは `?` が返り、終了コードは 1 です
- オシロが止まっている（Stop の）間も、ソフトは、止めた時の波形の値を返します。`measure`・`wave` は、その事を 1 行知らせます。`[[scope.check]]` は、止まっていたら不合格にします
- `[[scope.check]]` を使うときは、トリガを Auto にしておきます。Normal では、信号が無くなっても前の波形が画面に残ります

### LTspice

- ネットリスト（`.cir`、`.net`）を `LTspice.exe -b` で回します
- 変える値は、ネットリストに `.param C1=1u` の形で書いておきます。`[spice.sweep]` の名前と同じ行を書き換えます
- 結果は `.meas` で取ります。`.log` の `名前: 式=値` の行を読みます
- `.include`・`.lib` で別のファイルを読むときは、フルパスで書きます。ネットリストは `runs/` の下に写してから回すので、相対パスでは見つからず、結果なし（終了コード 1）で終わります
- `runs/` に残すファイルは、LTspice が終わった後で（時間切れや Ctrl+C のときも）、相対パスに直し、伏せてから書き直します。ネットリストの写し、LTspice が書く `.log`、`.savebias` のファイルなど、文字のファイルの全部です。回路図から書き出したネットリストには、回路図やライブラリのフルパスが入っています
- 伏せた後のネットリストの写しは、パスが `<home>` などに変わっているので、そのままでは LTspice で回し直せない事があります。回し直すときは、元のネットリストを使います
- 波形のファイル（`.raw`、`.op.raw`）にもフルパスが入るので、既定では残しません。残すときは `[spice] keep_raw = true` にします（中のパスはそのままです）

### 写真

- 扱うのは JPEG（`.jpg`・`.jpeg`・`.jpe`・`.jfif`）・PNG・WebP です。HEIC、TIFF、カメラの RAW などの画像と、動画（`.mp4`・`.mov`）は `SKIP` と表示し、終了コードを 1 にします。見ていない物を「残っていない」とは言いません
- 調べるのは、EXIF（GPS を含む）、XMP、IPTC（JPEG に入る、地名や撮影者の名前など）、PNG のテキストと JPEG のコメントです
- `--check` は、フォルダの下のフォルダまで調べます。消すほう（`--check` なし）は、渡したフォルダの直下だけを扱い、下のフォルダは `SKIP` と表示します

### Claude

- `tsukue ask` だけが `claude` コマンドを使います。無くても、ほかのコマンドは動きます
- 送る物は、合否・チェックの一覧・伏せたログの終わりの部分だけです。設定ファイル、画像、PC のパスは送りません
- `claude -p` には道具を持たせません（`--tools ""`）。渡した文だけを読みます
- `tsukue ask --dry-run` で、送る文をそのまま見られます
- モデルは `[claude] model` で選べます（空なら `claude` コマンドの既定）

## テスト

実機が無くても動く部分のテストです。

```console
.venv\Scripts\pip install -e ".[dev]"
.venv\Scripts\python -m pytest
```

## ライセンス

MIT License（[LICENSE](LICENSE)）
